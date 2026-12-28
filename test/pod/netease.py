"""NetEase Cloud Music direct module (docs/modules/netease.md): registry/quality, QR, API/parsers, login page, playback bridge/queue refresh/hook 51, browse UI and shared UI isolation."""
import json
import os
import re
import struct
import urllib.parse
from harness import *   # noqa: F401,F403  (test/patch.py initialises the harness before loading a module)
import awtk_ui
import pod
from awtk_text import Ttf, StbText


def registry_tests(ctx):
    """Pages, actions, menu item, quality picker and persistence."""
    expect = ctx.expect
    P = pod_pages
    expect((getattr(P, 'ACT_NEMUSIC', None), getattr(P, 'ACT_NEQUAL', None), getattr(P, 'ACT_NEQUALSET', None)) == (230, 231, 232)
           and (P.ACT_NECACHE, P.ACT_NECACHESET) == (233, 234),
           'NetEase actions are the next five ids')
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
    expect(P.PAGE_ORDER[-5:] == ['m1plus_nemusic', 'm1plus_nelogin', 'm1plus_netquality', 'm1plus_necache', 'm1plus_neset']
           and P.PAGES[P.NEMUSIC_PAGE_INDEX] is P.NEMUSIC_PAGE and P.PAGES[P.NELOGIN_PAGE_INDEX] is P.NELOGIN_PAGE
           and P.PAGES[P.NEQUAL_PAGE_INDEX] is P.NEQUAL_PAGE and P.PAGES[P.NECACHE_PAGE_INDEX] is P.NECACHE_PAGE
           and P.PAGES[P.NESET_PAGE_INDEX] is P.NESET_PAGE,
           'the five pages are appended at the end of PAGE_ORDER')
    expect((P.NEMUSIC_PAGE.kind, P.NELOGIN_PAGE.kind, P.NEQUAL_PAGE.kind, P.NECACHE_PAGE.kind, P.NESET_PAGE.kind) == ('nemusic', 'nelogin', 'cards', 'cards', 'cards')
           and P.NESET_PAGE.title == 'Settings'
           and [r.label for r in P.NESET_PAGE.rows] == ['Audio Quality', 'Cache']
           and [(r.action, r.arg) for r in P.NESET_PAGE.rows] == [(P.ACT_NEQUAL, P.NEQUAL_PAGE_INDEX), (P.ACT_NECACHE, P.NECACHE_PAGE_INDEX)]
           and [P.row_kind(r) for r in P.NESET_PAGE.rows] == ['value', 'value']
           and [n.text for n in P.NESET_PAGE.layout if isinstance(n, P.Note)] == ['Caches played songs on the card, up to 8 GB.']
           and [r.label for r in P.NEQUAL_PAGE.rows] == ['Standard', 'Higher', 'Very High', 'Lossless', 'Hi-Res', 'Master']
           and [P.row_kind(r) for r in P.NEQUAL_PAGE.rows] == ['check'] * 6
           and [r.label for r in P.NECACHE_PAGE.rows] == ['While Playing', 'Off']
           and [P.row_kind(r) for r in P.NECACHE_PAGE.rows] == ['check'] * 2,
           'NetEase and Sign In are custom pages; Settings is a cards page with Audio Quality and Cache value rows; the two pickers are standard cards checks')
    raw = os.path.join(WORK, 'rootfs/release/assets/default/raw/ui')
    for page in (P.NEMUSIC_PAGE, P.NELOGIN_PAGE, P.NEQUAL_PAGE, P.NESET_PAGE):
        path = os.path.join(raw, page.key + '.bin')
        expect(os.path.exists(path), f'{page.key} asset is built')
        if os.path.exists(path):
            tree = awtk_ui.parse(open(path, 'rb').read())
            expect(tree.name == page.name and tree.find('label_title') is not None, f'{page.key}: window name and navbar title')
    expect('netease-quality' in P.SETTING_FILES and 'netease-cache' in P.SETTING_FILES and P.INFO_SFOLD == P.INFO_SF + 80 and P.INFO_DUR == P.INFO_SFOLD + 1,
           'the quality and cache setting files are listed and the Settings Files rows still fit')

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


NE_ROW_SONG, NE_ROW_PLAYLIST, NE_ROW_PODCAST, NE_ROW_PROGRAM, NE_ROW_ALBUM, NE_ROW_ARTIST = 1, 2, 3, 4, 5, 6
NE_BADGE_VIP, NE_BADGE_TRIAL, NE_BADGE_PLAYING = 1, 2, 4
NE_ROW_LIKED, NE_ROW_OWNED, NE_ROW_SUBSCRIBED = 8, 16, 32
NE_SCOPE_PERSONALIZED, NE_SCOPE_RECOMMEND, NE_SCOPE_PLAYLISTS, NE_SCOPE_PLAYLIST_TRACKS = 1, 2, 3, 4
NE_SCOPE_RECENT, NE_SCOPE_ALBUMS, NE_SCOPE_ALBUM_TRACKS, NE_SCOPE_DJ_SUB = 5, 6, 7, 8
NE_SCOPE_DJ_HOT, NE_SCOPE_DJ_PROGRAMS, NE_SCOPE_SONG_DETAILS = 9, 10, 11
NE_SCOPE_TOPLIST = 12
NE_SCOPE_ARTISTS, NE_SCOPE_ARTIST_SONGS, NE_SCOPE_ARTIST_ALBUMS, NE_SCOPE_SEARCH = 13, 14, 15, 16
NE_SCOPE_SEARCH_PLAYLISTS, NE_SCOPE_SEARCH_ALBUMS, NE_SCOPE_SEARCH_ARTISTS = 17, 18, 19
ROW_SIZE, URL_SIZE, ROWS_SIZE = 692, 588, 20
O_KIND, O_FLAGS, O_ID, O_TITLE, O_SUB, O_ALBUM, O_ART, O_DUR, O_PLAY, O_TRACKS, O_YEAR = 0, 1, 2, 34, 162, 290, 418, 676, 680, 684, 688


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
            'dur': int.from_bytes(raw[O_DUR:O_DUR + 4], 'little'),
            'plays': int.from_bytes(raw[O_PLAY:O_PLAY + 4], 'little'),
            'tracks': int.from_bytes(raw[O_TRACKS:O_TRACKS + 4], 'little'),
            'year': int.from_bytes(raw[O_YEAR:O_YEAR + 4], 'little')}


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


def _rows_meta(m, out):
    return _s32(m.word(out + 12)), m.word(out + 16)


# --------------------------------------------------------------------------- Task 3: pure JSON/cookie helpers and POST
SONG_A = '{"id":1001,"name":"Song A","ar":[{"name":"Artist 1"},{"name":"Artist 2"}],"al":{"name":"Album A","picUrl":"https://p1.music.126.net/a"},"dt":234000,"fee":1,"freeTrialInfo":{"start":0,"end":30}}'
SONG_B = '{"id":"1002","name":"Song B","artists":[{"name":"Solo"}],"album":{"name":"Album B","picUrl":"https://p1.music.126.net/b"},"duration":12345,"fee":0}'
SONG_C = '{"id":1003,"name":"Song C","ar":[],"al":{"name":"Album C","picUrl":"https://p1.music.126.net/c"},"dt":1000,"fee":4}'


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
    r, rows, trunc, out, p = _rows(m, scope('PERSONALIZED'), '{"code":200,"result":[{"id":10,"name":"Daily 推荐","copywriter":"编辑","trackCount":12,"picUrl":"https://p1.music.126.net/p1"},{"id":11,"name":"No Copywrite","trackCount":7,"picUrl":"https://p1.music.126.net/p2"}]}')
    expect(r == 1 and len(rows) == 2 and rows[0]['kind'] == NE_ROW_PLAYLIST and rows[0]['id'] == '10' and rows[0]['title'] == 'Daily 推荐' and rows[0]['sub'] == '编辑' and rows[0]['art'] == 'https://p1.music.126.net/p1'
           and rows[1]['sub'] == '7', 'personalized playlists: name, copywriter (or track count), artwork and playlist rows')
    m.call(PSYMS['ne_rows_free'], a0=out, count=1_000_000)
    expect(m.word(out) == 0 and m.word(out + 4) == 0 and m.word(out + 8) == 0, 'ne_rows_free releases and zeroes the vector')

    # daily recommendations
    j = '{"code":200,"data":{"dailySongs":[' + SONG_A + ',' + SONG_B + ']}}'
    r, rows, trunc, out, p = _rows(m, scope('RECOMMEND'), j)
    expect(r == 1 and len(rows) == 2 and rows[0]['kind'] == NE_ROW_SONG and rows[0]['id'] == '1001' and rows[0]['title'] == 'Song A' and rows[0]['sub'] == 'Artist 1, Artist 2'
           and rows[0]['album'] == 'Album A' and rows[0]['art'] == 'https://p1.music.126.net/a' and rows[0]['dur'] == 234000 and rows[0]['flags'] & (NE_BADGE_VIP | NE_BADGE_TRIAL) == (NE_BADGE_VIP | NE_BADGE_TRIAL)
           and rows[1]['id'] == '1002' and rows[1]['sub'] == 'Solo' and rows[1]['album'] == 'Album B' and rows[1]['dur'] == 12345 and rows[1]['flags'] & (NE_BADGE_VIP | NE_BADGE_TRIAL) == 0,
           'daily songs: artists joined, album/art/duration, VIP+TRIAL flags from fee/freeTrialInfo, old artists/album/duration names too')
    m.call(PSYMS['ne_rows_free'], a0=out, count=1_000_000)

    # user playlists: specialType 5 first, created vs subscribed flags
    j = '{"code":200,"playlist":[{"id":1,"name":"Created 2","userId":42,"subscribed":false,"specialType":0,"trackCount":3,"picUrl":"https://p1.music.126.net/c2"},{"id":9,"name":"Liked","userId":42,"subscribed":false,"specialType":5,"trackCount":69,"picUrl":"https://p1.music.126.net/liked"},{"id":10,"name":"Fav","userId":7,"subscribed":true,"specialType":100,"trackCount":5,"picUrl":"https://p1.music.126.net/fav"}]}'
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

    # list metadata: track/play counts and album release year, bounded defaults
    r, rows, trunc, out, p = _rows(m, scope('PLAYLISTS'), '{"code":200,"playlist":[{"id":1,"name":"Meta","userId":42,"subscribed":false,"specialType":0,"trackCount":12,"playCount":345,"picUrl":"https://p1.music.126.net/m"}]}')
    expect(r == 1 and len(rows) == 1 and rows[0]['tracks'] == 12 and rows[0]['plays'] == 345,
           f'playlist rows keep trackCount and playCount ({rows})')
    m.call(PSYMS['ne_rows_free'], a0=out, count=1_000_000)
    r, rows, trunc, out, p = _rows(m, scope('SEARCH_PLAYLISTS'), '{"code":200,"result":{"playlists":[{"id":2,"name":"Found","trackCount":7,"playCount":88,"creator":{"nickname":"C"}}]}}')
    expect(r == 1 and len(rows) == 1 and rows[0]['tracks'] == 7 and rows[0]['plays'] == 88,
           f'search playlist rows keep trackCount and playCount ({rows})')
    m.call(PSYMS['ne_rows_free'], a0=out, count=1_000_000)
    r, rows, trunc, out, p = _rows(m, scope('PLAYLISTS'), '{"code":200,"playlist":[{"id":3,"name":"Bad","userId":42,"subscribed":false,"trackCount":-5,"playCount":"x","picUrl":"https://p1.music.126.net/m"},{"id":4,"name":"Huge","userId":42,"subscribed":false,"trackCount":99999999999999999999,"playCount":4294967296,"picUrl":"https://p1.music.126.net/m"}]}')
    expect(r == 1 and [(x['tracks'], x['plays']) for x in rows] == [(0, 0), (0, 0)],
           f'missing, negative and overflowing playlist counts become 0 ({rows})')
    m.call(PSYMS['ne_rows_free'], a0=out, count=1_000_000)

    # albums, album tracks
    r, rows, trunc, out, p = _rows(m, scope('ALBUMS'), '{"code":200,"data":[{"id":77,"name":"Album X","artist":{"name":"Artist X"},"picUrl":"https://p1.music.126.net/alb/x","publishTime":1577836800000,"playCount":9}]}')
    expect(r == 1 and len(rows) == 1 and rows[0]['kind'] == NE_ROW_ALBUM and rows[0]['id'] == '77' and rows[0]['title'] == 'Album X' and rows[0]['sub'] == 'Artist X' and rows[0]['art'] == 'https://p1.music.126.net/alb/x'
           and rows[0]['year'] == 2020 and rows[0]['plays'] == 9,
           'album sublist rows: name, artist, cover, year and playCount')
    m.call(PSYMS['ne_rows_free'], a0=out, count=1_000_000)
    r, rows, trunc, out, p = _rows(m, scope('ALBUMS'), '{"code":200,"data":[{"id":78,"name":"Future","artist":{"name":"A"},"publishTime":32503680000000,"playCount":1}]}')
    expect(r == 1 and rows[0]['year'] == 0, 'album publishTime outside 1000..2999 becomes year 0')
    m.call(PSYMS['ne_rows_free'], a0=out, count=1_000_000)
    r, rows, trunc, out, p = _rows(m, scope('ALBUM_TRACKS'), '{"code":200,"album":{"id":77},"songs":[' + SONG_A + ',' + SONG_B + ']}')
    expect(r == 1 and [x['title'] for x in rows] == ['Song A', 'Song B'], 'album details parse their songs into song rows')
    m.call(PSYMS['ne_rows_free'], a0=out, count=1_000_000)

    # podcasts: subscription/hot lists and programs (mainTrackId as the song id)
    for sc, extra in (('DJ_SUB', '{"code":200,"djRadios":['), ('DJ_HOT', '{"code":200,"djRadios":[')):
        r, rows, trunc, out, p = _rows(m, scope(sc), extra + '{"id":88,"name":"Podcast X","dj":{"nickname":"DJ X"},"picUrl":"https://p1.music.126.net/pod/x"}]}')
        expect(r == 1 and len(rows) == 1 and rows[0]['kind'] == NE_ROW_PODCAST and rows[0]['id'] == '88' and rows[0]['title'] == 'Podcast X' and rows[0]['sub'] == 'DJ X' and rows[0]['art'] == 'https://p1.music.126.net/pod/x', f'{sc} podcasts parse')
        m.call(PSYMS['ne_rows_free'], a0=out, count=1_000_000)
    j = '{"code":200,"programs":[{"id":9001,"name":"Ep 1","mainTrackId":1001,"duration":180000,"coverUrl":"https://p1.music.126.net/ep/1","radio":{"name":"Podcast X","picUrl":"https://p1.music.126.net/r/x"},"dj":{"nickname":"DJ X"}},{"id":9002,"name":"Ep 2","mainSong":{"id":1002},"duration":90000,"radio":{"name":"Podcast Y","picUrl":"https://p1.music.126.net/r/y"}}]}'
    r, rows, trunc, out, p = _rows(m, scope('DJ_PROGRAMS'), j)
    expect(r == 1 and len(rows) == 2 and rows[0]['kind'] == NE_ROW_PROGRAM and rows[0]['id'] == '1001' and rows[0]['title'] == 'Ep 1' and rows[0]['sub'] == 'Podcast X' and rows[0]['art'] == 'https://p1.music.126.net/ep/1' and rows[0]['dur'] == 180000
           and rows[1]['id'] == '1002' and rows[1]['sub'] == 'Podcast Y' and rows[1]['art'] == 'https://p1.music.126.net/r/y' and rows[1]['dur'] == 90000,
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

    # chart lists: top-level list[] only, bounded cover validation and 1000-row cap
    j = ('{"code":200,"list":[{"id":1001,"name":"Chart A","updateFrequency":"Daily","coverImgUrl":"https://p1.music.126.net/a","picUrl":"https://wrong/a"},'
         '{"id":"2002","name":"Chart B","updateFrequency":"Weekly","coverImgUrl":"https://p1.music.126.net/b"},'
         '{"id":3003,"name":"No Freq","coverImgUrl":"https://p1.music.126.net/c"}],"artistToplist":{"id":1,"name":"Singer Chart"}}')
    r, rows, trunc, out, p = _rows(m, scope('TOPLIST'), j)
    expect(r == 1 and len(rows) == 3 and [x['id'] for x in rows] == ['1001', '2002', '3003']
           and all(x['kind'] == NE_ROW_PLAYLIST for x in rows)
           and [(x['title'], x['sub'], x['art']) for x in rows] == [('Chart A', 'Daily', 'https://p1.music.126.net/a'), ('Chart B', 'Weekly', 'https://p1.music.126.net/b'), ('No Freq', '', 'https://p1.music.126.net/c')]
           and _rows_meta(m, out) == (-1, 0),
           'toplist list[] maps id/name/updateFrequency/coverImgUrl to playlist rows and ignores artistToplist')
    m.call(PSYMS['ne_rows_free'], a0=out, count=1_000_000)
    j = ('{"code":200,"list":[{"name":"No Id"},{"id":2},{"id":3,"name":""},'
         '{"id":4,"name":"FTP","coverImgUrl":"ftp://p1.music.126.net/x","picUrl":"https://pic/x"},'
         '{"id":5,"name":"Long","coverImgUrl":"https://p1.music.126.net/' + 'x' * 250 + '"},'
         '{"id":"6","name":"Good","updateFrequency":"","coverImgUrl":"https://p1.music.126.net/good"},'
         '{"id":7,"name":"Evil","coverImgUrl":"https://evil.example/x"},'
         '{"id":8,"name":"User","coverImgUrl":"https://m7.music.126.net@evil.example/x"},'
         '{"id":9,"name":"Ctrl","coverImgUrl":"https://p1.music.126.net/a\\u0001b"}]}')
    r, rows, trunc, out, p = _rows(m, scope('TOPLIST'), j)
    expect(r == 1 and [x['id'] for x in rows] == ['4', '5', '6', '7', '8', '9'] and all(x['art'] == '' for i, x in enumerate(rows) if i != 2)
           and rows[2]['art'] == 'https://p1.music.126.net/good',
           f'chart rows skip missing id/name and keep invalid, foreign-host, userinfo, control or over-long coverImgUrl as empty art ({rows})')
    m.call(PSYMS['ne_rows_free'], a0=out, count=1_000_000)
    j = '{"code":200,"list":[' + ','.join('{"id":%d,"name":"C%d","updateFrequency":"Daily","coverImgUrl":"https://p1.music.126.net/%d"}' % (i, i, i) for i in range(1001)) + ']}'
    r, rows, trunc, out, p = _rows(m, scope('TOPLIST'), j, count=100_000_000)
    expect(r == 1 and len(rows) == 1000 and trunc == 1 and _rows_meta(m, out) == (-1, 0), 'toplist caps at 1000 rows and marks truncation')
    m.call(PSYMS['ne_rows_free'], a0=out, count=1_000_000)
    expect(_rows(m, scope('TOPLIST'), '{"code":200,"list":[]}')[:3] == (1, [], 0)
           and _rows(m, scope('TOPLIST'), '{"code":200}')[:3] == (0, [], 0)
           and _rows(m, scope('TOPLIST'), '{"code":200,"list":[{"id":1')[:3] == (0, [], 0),
           'toplist allows an empty list and rejects missing or malformed list answers')

    # paged scopes: more/hasMore metadata and raw element count
    for label, sc, j, want in (
            ('playlist more', 'PLAYLISTS', '{"code":200,"more":true,"playlist":[{"id":9,"name":"Liked","specialType":5,"userId":42,"subscribed":false,"trackCount":1,"picUrl":"https://p1.music.126.net/l"},{"id":1,"name":"Own","specialType":0,"userId":42,"subscribed":false,"trackCount":2,"picUrl":"https://p1.music.126.net/o"}]}', (1, 2)),
            ('playlist no flag', 'PLAYLISTS', '{"code":200,"playlist":[{"id":9,"name":"Liked","specialType":5,"userId":42,"subscribed":false},{"id":1,"name":"Own","specialType":0,"userId":42,"subscribed":false}]}', (-1, 2)),
            ('albums hasMore', 'ALBUMS', '{"code":200,"hasMore":true,"data":[{"id":77,"name":"Album X","artist":{"name":"Artist X"},"picUrl":"https://p1.music.126.net/alb/x"}]}', (1, 1)),
            ('albums last', 'ALBUMS', '{"code":200,"hasMore":false,"data":[{"id":77,"name":"Album X","artist":{"name":"Artist X"},"picUrl":"https://p1.music.126.net/alb/x"}]}', (0, 1)),
            ('hot hasMore', 'DJ_HOT', '{"code":200,"hasMore":true,"djRadios":[{"id":88,"name":"Podcast X","dj":{"nickname":"DJ X"},"picUrl":"https://p1.music.126.net/pod/x"}]}', (1, 1)),
            ('non-paged', 'RECOMMEND', '{"code":200,"data":{"dailySongs":[' + SONG_A + ']}}', (-1, 0))):
        r, rows, trunc, out, p = _rows(m, scope(sc), j)
        expect(r == 1 and _rows_meta(m, out) == want, f'{label}: parser paging metadata is {want} (got {_rows_meta(m, out)})')
        m.call(PSYMS['ne_rows_free'], a0=out, count=1_000_000)
    r, rows, trunc, out, p = _rows(m, scope('PLAYLISTS'), '{"code":200,"more":true,"playlist":[{"id":9,"name":"Liked","specialType":5,"userId":42}]}')
    m.call(PSYMS['ne_rows_free'], a0=out, count=1_000_000)
    expect(m.word(out) == 0 and m.word(out + 4) == 0 and m.word(out + 8) == 0 and _rows_meta(m, out) == (-1, 0),
           f'ne_rows_free clears paging metadata too ({_rows_meta(m, out)})')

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
RES_SIZE = 284
K_KEY, K_POLL, K_VERIFY, K_IMPORT, K_LOGOUT, K_ACCOUNT, K_ROWS, K_URLS, K_LIKE, K_SCROBBLE, K_ACCOUNT_LOGIN, K_LYRIC = 1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11, 12
K_LIKES = 16
NE_OK, NE_ERR, NE_NOWIFI, NE_NOCLOCK, NE_NOCERT, NE_CERT, NE_AUTH, NE_BLOCKED, NE_NOLYRICS = 0, 1, 2, 3, 4, 5, 6, 7, 8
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


def api_m(answers=None, jar=None, cls=Machine):
    """A machine with the CA bundle, a deterministic /dev/urandom, a clock and the scripted NetEase server."""
    m = cls()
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
    more, raw_n = _s32(m.word(out + 224)), m.word(out + 228)
    rows = [_row(m, p + i * ROW_SIZE) for i in range(n)] if p else []
    up, un = m.word(out + 232), m.word(out + 236)
    urls = [_url(m, up + i * URL_SIZE) for i in range(un)] if up else []
    lp, ln = m.word(out + 276), m.word(out + 280)
    likes = list(struct.unpack(f'<{ln}Q', m.u.mem_read(lp, 8 * ln))) if lp and ln else []
    res = {'kind': _s32(m.word(out)), 'gen': m.word(out + 4), 'code': _s32(m.word(out + 8)), 'login_code': _s32(m.word(out + 12)),
           'vip': _s32(m.word(out + 16)), 'unikey': code(out + 20), 'uid': code(out + 84), 'nick': code(out + 116),
           'song_id': code(out + 240), 'next_offset': m.word(out + 272), 'rows': rows, 'truncated': trunc, 'more': more, 'raw_n': raw_n, 'urls': urls,
           'likes': likes}
    m.call(PSYMS['ne_result_free'], a0=out, count=2_000_000)
    res['nlikes'] = ln
    res['freed'] = m.word(out + 212) == 0 and m.word(out + 232) == 0 and m.word(out + 276) == 0 and m.word(out + 280) == 0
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
    def rows_case(scope, ident, answers, check_rows=None, check_req=None, offset=0):
        mm = api_m(answers, jar=JAR)
        rr, st, res = run_job(mm, PSYMS['ne_api_rows'], scope, mm.cstr(ident) if ident is not None else 0, offset, 9)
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
                       lambda req, allr: expect(req['url'].endswith('/api/user/playlist') and form_dict(req) == {'uid': '42', 'limit': '50', 'offset': '0'}, 'playlists request'))
    _, res = rows_case(NE_SCOPE_RECENT, None, [body({'code': 200, 'data': {'list': [{'data': json.loads(SONG_A)}, {'data': json.loads(SONG_C)}]}})],
                       lambda r, m: expect([x['id'] for x in r['rows']] == ['1001', '1003'], 'recent rows'),
                       lambda req, allr: expect(req['url'].endswith('/api/play-record/song/list') and form_dict(req).get('limit') == '1000', 'recent request'))
    _, res = rows_case(NE_SCOPE_ALBUMS, None, [body({'code': 200, 'data': [{'id': 77, 'name': 'A', 'artist': {'name': 'Art'}, 'picUrl': 'https://p1.music.126.net/a'}]})],
                       lambda r, m: expect(r['rows'][0]['kind'] == NE_ROW_ALBUM and r['rows'][0]['sub'] == 'Art', 'albums rows'),
                       lambda req, allr: expect(req['url'].endswith('/api/album/sublist') and form_dict(req) == {'limit': '50', 'offset': '0'}, 'albums request'))
    _, res = rows_case(NE_SCOPE_ALBUM_TRACKS, '77', [body({'code': 200, 'album': {'id': 77}, 'songs': [json.loads(SONG_A)]})],
                       lambda r, m: expect([x['id'] for x in r['rows']] == ['1001'], 'album tracks rows'),
                       lambda req, allr: expect(req['url'].endswith('/api/v1/album/77') and req['form'] == [], 'album tracks request'))
    for sc, scope, lim in (('sub', NE_SCOPE_DJ_SUB, '50'), ('hot', NE_SCOPE_DJ_HOT, '30')):
        rows_case(scope, None, [body({'code': 200, 'djRadios': [{'id': 88, 'name': 'Pod', 'dj': {'nickname': 'DJ'}, 'picUrl': 'https://p'}]})],
                  lambda r, m: expect(r['rows'][0]['kind'] == NE_ROW_PODCAST and r['rows'][0]['sub'] == 'DJ', f'{sc} rows'),
                  lambda req, allr, sc=sc, lim=lim: expect(req['url'].endswith('/api/djradio/get/subed' if sc == 'sub' else '/api/djradio/hot/v1')
                                                           and form_dict(req) == {'limit': lim, 'offset': '0'}, f'{sc} request'))
    rows_case(NE_SCOPE_DJ_PROGRAMS, '88', [body({'code': 200, 'programs': [{'name': 'Ep', 'mainTrackId': 1001, 'duration': 5000, 'radio': {'name': 'Pod', 'picUrl': 'https://p'}}]})],
              lambda r, m: expect(r['rows'][0]['kind'] == NE_ROW_PROGRAM and r['rows'][0]['id'] == '1001', 'program rows'),
              lambda req, allr: expect(req['url'].endswith('/api/dj/program/byradio') and form_dict(req) == {'radioId': '88', 'limit': '50', 'offset': '0'}, 'programs request'))
    plrow = lambda i, extra='': '{"id":' + str(i) + ',"name":"P' + str(i) + '","userId":42,"subscribed":false,"specialType":0' + extra + '}'
    rows_case(NE_SCOPE_PLAYLISTS, '42', [body({'code': 200, 'more': True, 'playlist': [json.loads(plrow(1)), json.loads(plrow(2))]})],
              lambda r, m: expect(r['more'] == 1 and r['raw_n'] == 2 and r['next_offset'] == 52, f'playlists offset 50 metadata ({r["more"]}, {r["raw_n"]}, {r["next_offset"]})'),
              lambda req, allr: expect(form_dict(req) == {'uid': '42', 'limit': '50', 'offset': '50'}, f'playlists offset 50 form ({req["form"]})'), offset=50)
    rows_case(NE_SCOPE_PLAYLISTS, '42', [body({'code': 200, 'more': True, 'playlist': [{'id': 9, 'name': 'Liked', 'userId': 42, 'subscribed': False, 'specialType': 5}, json.loads(plrow(1)), json.loads(plrow(2))]})],
              lambda r, m: expect([x['id'] for x in r['rows']] == ['9', '1', '2'] and r['more'] == 1 and r['raw_n'] == 3 and r['next_offset'] == 2,
                                  f'playlist liked extra does not advance offset ({r["next_offset"]})'))
    rows_case(NE_SCOPE_DJ_HOT, None, [body({'code': 200, 'hasMore': True, 'djRadios': [{'id': 88, 'name': 'Pod', 'dj': {'nickname': 'DJ'}, 'picUrl': 'https://p'}]})],
              lambda r, m: expect(r['more'] == 1 and r['raw_n'] == 1 and r['next_offset'] == 26, f'hot short page keeps hasMore ({r["more"]}, {r["next_offset"]})'),
              lambda req, allr: expect(form_dict(req) == {'limit': '30', 'offset': '25'}, f'hot offset form ({req["form"]})'), offset=25)
    rows_case(NE_SCOPE_ALBUMS, None, [body({'code': 200, 'data': [{'id': 77, 'name': 'A', 'artist': {'name': 'Art'}, 'picUrl': 'https://p1.music.126.net/a'}]})],
              lambda r, m: expect(r['more'] == 0 and r['raw_n'] == 1 and r['next_offset'] == 1, 'albums short page without metadata ends'))
    rows_case(NE_SCOPE_DJ_SUB, None, [body({'code': 200, 'djRadios': [{'id': 88, 'name': 'Pod', 'dj': {'nickname': 'DJ'}, 'picUrl': 'https://p'}]})],
              lambda r, m: expect(r['more'] == 0 and r['raw_n'] == 1 and r['next_offset'] == 1, 'dj sub short page without metadata ends'))
    rows_case(NE_SCOPE_DJ_PROGRAMS, '88', [body({'code': 200, 'more': True, 'programs': [{'name': 'Ep', 'mainTrackId': 1001, 'duration': 5000, 'radio': {'name': 'Pod', 'picUrl': 'https://p'}}]})],
              lambda r, m: expect(r['more'] == 1 and r['raw_n'] == 1 and r['next_offset'] == 1, 'programs more metadata'),
              lambda req, allr: expect(form_dict(req) == {'radioId': '88', 'limit': '50', 'offset': '0'}, 'programs offset form'))
    rows_case(NE_SCOPE_PLAYLISTS, '42', [body({'code': 200, 'more': True, 'playlist': [{'name': 'No id'}, json.loads(plrow(5))]})],
              lambda r, m: expect(len(r['rows']) == 1 and r['raw_n'] == 2 and r['next_offset'] == 2, 'raw count includes invalid elements in next_offset'))
    # charts: one non-paged /api/toplist request with no form fields
    chart_list = [{'id': 19723756, 'name': '飙升榜', 'updateFrequency': '每天更新', 'coverImgUrl': 'https://p1.music.126.net/up'},
                  {'id': 100, 'name': 'Other Chart', 'coverImgUrl': 'https://p1.music.126.net/other'},
                  {'id': 3779629, 'name': '新歌榜', 'updateFrequency': '每天更新', 'coverImgUrl': 'https://p1.music.126.net/new'}]
    _, res = rows_case(NE_SCOPE_TOPLIST, None, [body({'code': 200, 'list': chart_list, 'artistToplist': {'id': 1, 'name': '云音乐歌手榜'}})],
                       lambda r, m: expect([x['id'] for x in r['rows']] == ['19723756', '100', '3779629']
                                           and r['rows'][0]['title'] == '飙升榜' and r['rows'][0]['sub'] == '每天更新'
                                           and r['rows'][0]['art'] == 'https://p1.music.126.net/up' and r['rows'][1]['sub'] == ''
                                           and r['more'] == 0 and r['raw_n'] == 0 and r['next_offset'] == 0,
                                           f'toplist rows keep API order and non-paged metadata ({r})'),
                       lambda req, allr: expect(req['url'] == 'https://interface.music.163.com/api/toplist' and req['url'].startswith('https://')
                                                   and req['form'] == [] and form_dict(req) == {} and cookie_in(req).get('MUSIC_U') == 'token'
                                                   and hdr(req, 'Referer') == 'https://music.163.com',
                                                   f'toplist is an empty-form POST with the session cookie ({req["url"]}, {req["form"]})'))
    for label, payload, want in (('auth 301', b'{"code":301}', NE_AUTH), ('missing list', b'{"code":200}', NE_ERR)):
        mm = api_m([{'rc': 0, 'code': 200, 'body': payload}], jar=JAR)
        rr = s32(mm.call(PSYMS['ne_api_rows'], a0=NE_SCOPE_TOPLIST, a1=0, a2=0, a3=9, count=2_000_000))
        expect(rr == NE_OK and mm.call(PSYMS['ne_api_step'], count=120_000_000) == 1, f'toplist {label} job runs')
        res = api_take(mm)
        expect(res['kind'] == K_ROWS and res['gen'] == 9 and res['code'] == want and res['rows'] == [] and res['raw_n'] == 0 and res['next_offset'] == 0 and res['freed'],
               f'toplist {label} yields code {want} and frees rows ({res})')

    # playlist detail with missing tracks: two song-detail batches (32 + 1), reordered by requested trackIds
    ids = [1000 + i for i in range(33)]
    detail1 = {'code': 200, 'playlist': {'trackCount': 33, 'trackIds': [{'id': i} for i in ids], 'tracks': []}}
    songs1 = [{'id': i, 'name': f'Song {i}', 'ar': [{'name': 'A'}], 'al': {'name': 'Al', 'picUrl': 'https://p1.music.126.net/a'}, 'dt': 1000} for i in reversed(ids[:32])]
    songs2 = [{'id': 1032, 'name': 'Song 1032', 'ar': [{'name': 'A'}], 'al': {'name': 'Al', 'picUrl': 'https://p1.music.126.net/a'}, 'dt': 1000}]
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

    # 32 maximum-length safe ids fit the URL form without truncation
    long_ids = [f'{i:02d}' + 'x' * 29 for i in range(32)]
    mm = api_m([body({'code': 200, 'data': [{'id': sid, 'code': 200, 'url': f'https://m7.music.126.net/{sid}.flac',
                                             'level': 'lossless', 'type': 'flac', 'size': 10, 'expi': 600} for sid in long_ids]})], jar=JAR)
    ptrs = [mm.cstr(sid) for sid in long_ids]; arr = mm.alloc(len(ptrs) * 4)
    for i, p in enumerate(ptrs): mm.setword(arr + 4 * i, p)
    rr = s32(mm.call(PSYMS['ne_api_urls'], a0=arr, a1=32, a2=3, a3=13, count=2_000_000))
    expect(rr == NE_OK and mm.call(PSYMS['ne_api_step'], count=120_000_000) == 1, '32 maximum-length ids queue and run')
    res = api_take(mm); fd = form_dict(mm.site.reqs[0])
    expect(res and res['code'] == NE_OK and len(res['urls']) == 32 and all(u['valid'] == 1 for u in res['urls'])
           and len(fd.get('ids', '')) == len('[' + ','.join(long_ids) + ']'),
           'the URL form holds all 32 maximum-length ids without truncation')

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


def artist_tests(ctx):
    """NetEase artist rows and scopes (patch/neparse.c, patch/neapi.c): aliases, HTTPS-upgraded avatars, hot songs/albums and /api/artist endpoints."""
    expect = ctx.expect
    expect((NE_ROW_ARTIST, NE_SCOPE_ARTISTS, NE_SCOPE_ARTIST_SONGS, NE_SCOPE_ARTIST_ALBUMS) == (6, 13, 14, 15),
           'artist row kind and scopes follow the existing enum values')
    m = Machine()
    scope = lambda name: globals()['NE_SCOPE_' + name]

    # artists: alias join, img1v1Url then picUrl, HTTP upgrade, bounds and malformed rows
    j = ('{"code":200,"more":true,"artists":['
         '{"id":3684,"name":"林俊杰","alias":["JJ Lin","Wayne Lim"],"img1v1Url":"http://p2.music.126.net/a.jpg","picUrl":"https://wrong/a.jpg"},'
         '{"id":"3685","name":"Pic Only","alias":["A\\u0026B"],"picUrl":"http://p2.music.126.net/b.jpg"},'
         '{"name":"No Id"},'
         '"bad",'
         '{"id":3686,"name":"Bad Img","img1v1Url":"ftp://p2.music.126.net/x.jpg","picUrl":"http://p2.music.126.net/c.jpg"},'
         '{"id":3687,"name":"Long Img","img1v1Url":"http://p2.music.126.net/' + 'x' * 300 + '.jpg"},'
         '{"id":3688,"name":"Huge Img","img1v1Url":"http://p2.music.126.net/' + 'y' * 600 + '.jpg"}]}')
    r, rows, trunc, out, p = _rows(m, scope('ARTISTS'), j)
    expect(r == 1 and [x['id'] for x in rows] == ['3684', '3685', '3686', '3687', '3688']
           and all(x['kind'] == NE_ROW_ARTIST for x in rows)
           and rows[0]['title'] == '林俊杰' and rows[0]['sub'] == 'JJ Lin, Wayne Lim'
           and rows[0]['art'] == 'https://p2.music.126.net/a.jpg'
           and rows[1]['sub'] == 'A&B' and rows[1]['art'] == 'https://p2.music.126.net/b.jpg'
           and rows[2]['art'] == 'https://p2.music.126.net/c.jpg' and rows[3]['art'] == '' and rows[4]['art'] == '',
           f'artist rows join aliases, upgrade images, enforce bounds and skip malformed entries ({rows})')
    expect(_rows_meta(m, out) == (1, 7), f'artist paging metadata carries more and raw element count ({_rows_meta(m, out)})')
    m.call(PSYMS['ne_rows_free'], a0=out, count=1_000_000)
    r, rows, trunc, out, p = _rows(m, scope('ARTISTS'), '{"code":200,"more":false,"artists":[]}')
    expect(r == 1 and rows == [] and _rows_meta(m, out) == (0, 0), 'an empty artist list parses with more=false')
    m.call(PSYMS['ne_rows_free'], a0=out, count=1_000_000)
    expect(_rows(m, scope('ARTISTS'), '{"code":200}')[:3] == (0, [], 0), 'artist rows require the artists array')

    # hotSongs reuse the existing song row parser
    j = ('{"code":200,"hotSongs":['
         '{"id":2001,"name":"Hot A","artists":[{"name":"Artist X"},{"name":"Artist Y"}],'
         '"album":{"name":"Album Y","picUrl":"https://p1.music.126.net/hot"},"duration":180000,"fee":1,"freeTrialInfo":{"start":0,"end":30}},'
         '{"id":"2002","name":"Hot B","ar":[{"name":"Solo"}],"al":{"name":"Album Z","picUrl":"https://p1.music.126.net/b"},"dt":12000,"fee":0}]}')
    r, rows, trunc, out, p = _rows(m, scope('ARTIST_SONGS'), j)
    expect(r == 1 and [x['id'] for x in rows] == ['2001', '2002'] and all(x['kind'] == NE_ROW_SONG for x in rows)
           and rows[0]['title'] == 'Hot A' and rows[0]['sub'] == 'Artist X, Artist Y' and rows[0]['album'] == 'Album Y'
           and rows[0]['art'] == 'https://p1.music.126.net/hot' and rows[0]['dur'] == 180000
           and rows[0]['flags'] & (NE_BADGE_VIP | NE_BADGE_TRIAL) == (NE_BADGE_VIP | NE_BADGE_TRIAL)
           and rows[1]['title'] == 'Hot B' and rows[1]['sub'] == 'Solo' and rows[1]['album'] == 'Album Z' and rows[1]['dur'] == 12000
           and rows[1]['flags'] & (NE_BADGE_VIP | NE_BADGE_TRIAL) == 0,
           f'artist hotSongs parse as existing song rows with badges ({rows})')
    expect(_rows_meta(m, out) == (-1, 0), 'artist hot songs are non-paged metadata')
    m.call(PSYMS['ne_rows_free'], a0=out, count=1_000_000)
    expect(_rows(m, scope('ARTIST_SONGS'), '{"code":200}')[:3] == (0, [], 0), 'artist hot songs require hotSongs array')

    # hotAlbums reuse the existing album row parser and are paged
    j = ('{"code":200,"more":true,"hotAlbums":['
         '{"id":501,"name":"Album 1","picUrl":"https://p3.music.126.net/a.jpg","publishTime":1577836800000,"artist":{"name":"Ignored Artist"}},'
         '{"id":"502","name":"Album 2","picUrl":"https://p3.music.126.net/b.jpg","publishTime":1609459200000}]}')
    r, rows, trunc, out, p = _rows(m, scope('ARTIST_ALBUMS'), j)
    expect(r == 1 and [x['id'] for x in rows] == ['501', '502'] and all(x['kind'] == NE_ROW_ALBUM for x in rows)
           and rows[0]['title'] == 'Album 1' and rows[0]['art'] == 'https://p3.music.126.net/a.jpg' and rows[0]['sub'] == '2020'
           and rows[1]['title'] == 'Album 2' and rows[1]['art'] == 'https://p3.music.126.net/b.jpg' and rows[1]['sub'] == '2021',
           f'artist hotAlbums parse as existing album rows with the release year in sub ({rows})')
    expect(_rows_meta(m, out) == (1, 2), f'artist album paging metadata carries more and raw count ({_rows_meta(m, out)})')
    m.call(PSYMS['ne_rows_free'], a0=out, count=1_000_000)
    j = ('{"code":200,"more":false,"hotAlbums":['
         '{"id":501,"name":"No Time","picUrl":"https://p3.music.126.net/a.jpg"},'
         '{"id":502,"name":"Bad String","picUrl":"https://p3.music.126.net/b.jpg","publishTime":"2020-01-01"},'
         '{"id":503,"name":"Null","picUrl":"https://p3.music.126.net/c.jpg","publishTime":null},'
         '{"id":504,"name":"Negative","picUrl":"https://p3.music.126.net/d.jpg","publishTime":-1},'
         '{"id":505,"name":"Zero","picUrl":"https://p3.music.126.net/e.jpg","publishTime":0},'
         '{"id":506,"name":"Fraction","picUrl":"https://p3.music.126.net/f.jpg","publishTime":1577836800000.5},'
         '{"id":507,"name":"Too Big","picUrl":"https://p3.music.126.net/g.jpg","publishTime":99999999999999999},'
         '{"id":508,"name":"Year 3000","picUrl":"https://p3.music.126.net/h.jpg","publishTime":32503680000000}]}')
    r, rows, trunc, out, p = _rows(m, scope('ARTIST_ALBUMS'), j)
    expect(r == 1 and [x['id'] for x in rows] == ['501', '502', '503', '504', '505', '506', '507', '508']
           and all(x['kind'] == NE_ROW_ALBUM and x['sub'] == '' and x['art'].startswith('https://p3.music.126.net/') for x in rows)
           and [x['title'] for x in rows] == ['No Time', 'Bad String', 'Null', 'Negative', 'Zero', 'Fraction', 'Too Big', 'Year 3000']
           and _rows_meta(m, out) == (0, 8),
           f'artist albums leave sub empty for absent/invalid/out-of-range publishTime and keep other fields ({rows})')
    m.call(PSYMS['ne_rows_free'], a0=out, count=1_000_000)
    r, rows, trunc, out, p = _rows(m, scope('ARTIST_ALBUMS'), '{"code":200,"more":false,"hotAlbums":[{"id":501,"name":"Album 1","picUrl":"https://p1.music.126.net/a"}]}')
    expect(r == 1 and len(rows) == 1 and rows[0]['sub'] == '' and _rows_meta(m, out) == (0, 1), 'artist album more=false ends the list with empty sub when no publishTime')
    m.call(PSYMS['ne_rows_free'], a0=out, count=1_000_000)
    expect(_rows(m, scope('ARTIST_ALBUMS'), '{"code":200}')[:3] == (0, [], 0), 'artist hot albums require hotAlbums array')

    JAR = 'MUSIC_U=token; __csrf=csrf'
    def body(x): return {'rc': 0, 'code': 200, 'body': json.dumps(x, ensure_ascii=False).encode()}
    def call5(mm, fn, a0, a1, a2, a3, s0, count=2_000_000):
        mm.u.mem_write(STACK + 16, struct.pack('<I', s0 & 0xffffffff))
        return mm.call(fn, a0=a0, a1=a1, a2=a2, a3=a3, count=count)

    def run_job(mm, fn, *args, count=120_000_000):
        if len(args) > 4:
            mm.u.mem_write(STACK + 16, struct.pack('<%dI' % (len(args) - 4), *[a & 0xffffffff for a in args[4:]]))
        rr = s32(mm.call(fn, count=2_000_000, **{f'a{i}': v for i, v in enumerate(args[:4])}))
        return rr, mm.call(PSYMS['ne_api_step'], count=count), api_take(mm)

    def rows_case(sc, ident, answers, check_rows=None, check_req=None, offset=0):
        mm = api_m(answers, jar=JAR)
        rr, st, res = run_job(mm, PSYMS['ne_api_rows'], sc, mm.cstr(ident) if ident is not None else 0, offset, 9)
        expect(rr == NE_OK and st == 1 and res is not None and res['kind'] == K_ROWS and res['gen'] == 9 and res['code'] == NE_OK and res['freed'],
               f'{sc}: rows result ({res})')
        if check_rows: check_rows(res, mm)
        if check_req: check_req(mm.site.reqs[0], mm.site.reqs)
        return mm, res

    # artist list POST form order and variants
    ar = {'code': 200, 'more': True, 'artists': [{'id': 3684, 'name': '林俊杰', 'alias': ['JJ Lin'],
                                                  'img1v1Url': 'http://p2.music.126.net/a.jpg'}]}
    mm = api_m([body(ar)], jar=JAR)
    rr, st, res = run_job(mm, PSYMS['ne_api_artists'], 7, -1, -1, 0, 9)
    expect(rr == NE_OK and st == 1 and res is not None and res['kind'] == K_ROWS and res['gen'] == 9 and res['code'] == NE_OK and res['freed']
           and len(res['rows']) == 1 and res['rows'][0]['kind'] == NE_ROW_ARTIST and res['rows'][0]['id'] == '3684'
           and res['rows'][0]['art'] == 'https://p2.music.126.net/a.jpg'
           and res['more'] == 1 and res['raw_n'] == 1 and res['next_offset'] == 1,
           f'ne_api_artists returns parsed artist rows with paging metadata ({res})')
    req = mm.site.reqs[0]
    expect(req['url'] == 'https://interface.music.163.com/api/v1/artist/list'
           and req['body'] == b'type=-1&area=7&initial=-1&limit=30&offset=0'
           and req['form'] == [('type', '-1'), ('area', '7'), ('initial', '-1'), ('limit', '30'), ('offset', '0')]
           and hdr(req, 'Content-Type') == 'application/x-www-form-urlencoded' and cookie_in(req).get('MUSIC_U') == 'token',
           f'ne_api_artists POSTs type, area, initial, limit and offset in order ({req["body"]}, {req["form"]})')
    for area, typ, initial, off, want_body, nxt in (
            (-1, -1, -1, 0, b'type=-1&area=-1&initial=-1&limit=30&offset=0', 0),
            (7, 1, 65, 0, b'type=1&area=7&initial=65&limit=30&offset=0', 0),
            (7, 1, 90, 30, b'type=1&area=7&initial=90&limit=30&offset=30', 1),
            (7, 1, 0, 60, b'type=1&area=7&initial=0&limit=30&offset=60', 1),
            (96, 1, -1, 30, b'type=1&area=96&initial=-1&limit=30&offset=30', 1),
            (0, 3, 65, 60, b'type=3&area=0&initial=65&limit=30&offset=60', 1)):
        two = {'code': 200, 'more': True, 'artists': [{'id': 1, 'name': 'A'}, {'id': 2, 'name': 'B'}]} if nxt else ar
        want_rows = (2 if nxt else 1)
        mm = api_m([body(two)], jar=JAR)
        rr, st, res = run_job(mm, PSYMS['ne_api_artists'], area, typ, initial, off, 10)
        req = mm.site.reqs[0]
        expect(rr == NE_OK and st == 1 and res and res['rows'] and len(res['rows']) == want_rows
               and req['body'] == want_body and res['next_offset'] == off + want_rows,
               f'ne_api_artists variant area={area} type={typ} initial={initial} offset={off} ({req["body"]}, {res})')
    mm = api_m([], jar=JAR)
    for area, typ, initial, off in ((5, -1, -1, 0), (-2, -1, -1, 0), (-1, 4, -1, 0), (-1, 0, -1, 0),
                                    (7, -1, -1, -1), (7, -1, -1, 1_000_001),
                                    (7, -1, -2, 0), (7, -1, 1, 0), (7, -1, 64, 0), (7, -1, 91, 0), (7, -1, 256, 0)):
        expect(s32(call5(mm, PSYMS['ne_api_artists'], area, typ, initial, off, 1)) == NE_ERR,
               f'ne_api_artists refuses invalid params area={area} type={typ} initial={initial} offset={off}')
    expect(mm.call(PSYMS['ne_api_step'], count=1_000_000) == 0 and not mm.site.reqs, 'rejected artist jobs are not queued')
    mm = api_m([], jar=JAR); mm.wifi = -1
    expect(s32(call5(mm, PSYMS['ne_api_artists'], -1, -1, -1, 0, 1)) == NE_NOWIFI
           and mm.call(PSYMS['ne_api_step'], count=1_000_000) == 0 and not mm.site.reqs,
           'ne_api_artists applies the guard before queueing')

    # artist hot songs and albums use the row API and their own endpoints/forms
    _, res = rows_case(NE_SCOPE_ARTIST_SONGS, '3684', [body({'code': 200, 'hotSongs': [
        {'id': 2001, 'name': 'Hot A', 'artists': [{'name': 'Artist X'}], 'album': {'name': 'Album Y', 'picUrl': 'https://p1.music.126.net/a'},
         'duration': 180000, 'fee': 1, 'freeTrialInfo': {'start': 0, 'end': 30}}]})],
        lambda r, m: expect(len(r['rows']) == 1 and r['rows'][0]['kind'] == NE_ROW_SONG and r['rows'][0]['id'] == '2001'
                           and r['rows'][0]['title'] == 'Hot A' and r['rows'][0]['sub'] == 'Artist X' and r['rows'][0]['album'] == 'Album Y'
                           and r['rows'][0]['art'] == 'https://p1.music.126.net/a' and r['rows'][0]['dur'] == 180000
                           and r['rows'][0]['flags'] & (NE_BADGE_VIP | NE_BADGE_TRIAL) == (NE_BADGE_VIP | NE_BADGE_TRIAL)
                           and r['more'] == 0 and r['raw_n'] == 0 and r['next_offset'] == 0, f'artist hot song rows ({r["rows"]})'),
        lambda req, allr: expect(req['url'] == 'https://interface.music.163.com/api/artist/3684' and req['form'] == [] and req['body'] == b'',
                                 f'artist hot songs path is a POST with no form ({req["url"]}, {req["body"]})'))
    _, res = rows_case(NE_SCOPE_ARTIST_ALBUMS, '3684', [body({'code': 200, 'more': True, 'hotAlbums': [
        {'id': 501, 'name': 'Album 1', 'picUrl': 'https://p3.music.126.net/a.jpg', 'publishTime': 1577836800000},
        {'id': 502, 'name': 'Album 2', 'picUrl': 'https://p3.music.126.net/b.jpg', 'publishTime': 1609459200000}]})],
        lambda r, m: expect([x['id'] for x in r['rows']] == ['501', '502'] and all(x['kind'] == NE_ROW_ALBUM for x in r['rows'])
                           and r['rows'][0]['title'] == 'Album 1' and r['rows'][0]['art'] == 'https://p3.music.126.net/a.jpg' and r['rows'][0]['sub'] == '2020'
                           and r['rows'][1]['sub'] == '2021' and r['more'] == 1 and r['raw_n'] == 2 and r['next_offset'] == 2, f'artist album rows and paging ({r})'),
        lambda req, allr: expect(req['url'] == 'https://interface.music.163.com/api/artist/albums/3684'
                                and req['body'] == b'limit=30&offset=0' and req['form'] == [('limit', '30'), ('offset', '0')],
                                f'artist albums POSTs limit 30 and offset ({req["url"]}, {req["form"]})'))
    _, res = rows_case(NE_SCOPE_ARTIST_ALBUMS, '3684', [body({'code': 200, 'more': True, 'hotAlbums': [
        {'id': 503, 'name': 'Album 3', 'picUrl': 'https://p3.music.126.net/c.jpg'}]})],
        lambda r, m: expect(r['rows'][0]['id'] == '503' and r['more'] == 1 and r['raw_n'] == 1 and r['next_offset'] == 31,
                           f'artist album offset 30 advances by the returned count ({r})'),
        lambda req, allr: expect(req['url'] == 'https://interface.music.163.com/api/artist/albums/3684'
                                and req['body'] == b'limit=30&offset=30' and req['form'] == [('limit', '30'), ('offset', '30')],
                                f'artist album path pages at offset 30 ({req["url"]}, {req["form"]})'),
        offset=30)
    mm = api_m([], jar=JAR)
    for bad in ('', '3684/88', '../77', 'a b', 'x' * 32, 'x' * 600, '1\\u0001'):
        expect(s32(mm.call(PSYMS['ne_api_rows'], a0=NE_SCOPE_ARTIST_SONGS, a1=mm.cstr(bad), a2=0, a3=1, count=2_000_000)) == NE_ERR,
               f'ne_api_rows refuses unsafe/overlong artist id {bad[:12]!r}')
    for bad in ('', '1,', ',1', '1, 2', '1,' * 32 + '1', 'a/b'):
        expect(s32(mm.call(PSYMS['ne_api_rows'], a0=NE_SCOPE_SONG_DETAILS, a1=mm.cstr(bad), a2=0, a3=1, count=2_000_000)) == NE_ERR,
               f'ne_api_rows refuses malformed or over-32 song detail id list {bad[:12]!r}')
    expect(s32(mm.call(PSYMS['ne_api_like'], a0=mm.cstr('12/3'), a1=1, a2=1, count=2_000_000)) == NE_ERR
           and s32(mm.call(PSYMS['ne_api_lyric'], a0=mm.cstr('1 2'), a1=1, count=2_000_000)) == NE_ERR
           and s32(mm.call(PSYMS['ne_api_scrobble'], a0=mm.cstr('x' * 32), a1=1, count=2_000_000)) == NE_ERR
           and mm.call(PSYMS['ne_api_step'], count=1_000_000) == 0 and not mm.site.reqs,
           'invalid ids are refused before queueing for rows, URLs, like, lyric and scrobble')
    rows_case(NE_SCOPE_ARTIST_ALBUMS, '3684', [body({'code': 200, 'hotAlbums': [
        {'id': 501, 'name': 'Album 1', 'picUrl': 'https://p3.music.126.net/a.jpg'}]})],
        lambda r, m: expect(r['more'] == 0 and r['raw_n'] == 1 and r['next_offset'] == 1,
                            f'artist albums short page without metadata ends ({r["more"]}, {r["next_offset"]})'))


def likes_api_tests(ctx):
    """Liked-songs API: `/api/song/like/get` job, result freeing and the bounded ids parser."""
    expect = ctx.expect
    JAR = 'MUSIC_U=token; __csrf=csrf'
    m = Machine(); buf = m.alloc(8 * 8)

    def parse(j, max_=8):
        if max_ > 0: m.u.mem_write(buf, bytes(8 * max_))
        r = _s32(m.call(PSYMS['ne_parse_likes'], a0=m.cstr(j), a1=len(j.encode()), a2=buf, a3=max_, count=20_000_000))
        ids = list(struct.unpack(f'<{r}Q', m.u.mem_read(buf, 8 * r))) if r > 0 else []
        return r, ids

    expect(parse('{"code":200,"ids":[1001,"1002",1234567890123]}') == (3, [1001, 1002, 1234567890123]), 'numeric and string ids')
    expect(parse('{"code":200,"ids":[]}') == (0, []), 'empty ids array succeeds')
    expect(parse('{"code":200,"ids":[0,-5,12.5,"7x","",null,true,"0008",1e3]}') == (1, [8]), 'invalid ids skipped, leading-zero digits accepted')
    expect(parse('{"code":200,"ids":[1,2,3,4,5]}', 3)[0] == 3, 'parser stops storing at max')
    expect(all(parse(j)[0] == -1 for j in ('{"code":200}', '{"code":200,"ids":{}}', 'not json', '{"ids":[1')), 'missing/malformed ids array fails')
    expect(parse('{"code":200,"ids":[18446744073709551616,-0,"18x"]}') == (0, []), 'overflow and malformed tokens are skipped')
    expect(parse('{"code":200,"ids":[1001,"1001",1002,1001]}') == (2, [1001, 1002]), 'duplicate ids are stored once')
    expect(parse('{"code":200,"ids":[18446744073709551615,5]}') == (1, [5]), 'the UINT64_MAX tombstone value is skipped')
    one = '{"ids":[1]}'
    expect(_s32(m.call(PSYMS['ne_parse_likes'], a0=m.cstr(one), a1=len(one), a2=0, a3=8, count=5_000_000)) == -1
           and _s32(m.call(PSYMS['ne_parse_likes'], a0=m.cstr(one), a1=len(one), a2=buf, a3=-1, count=5_000_000)) == -1,
           'NULL output and negative max are refused')

    m = api_m([_body({'code': 200, 'ids': [1001, '1002']})], jar=JAR)
    rr = s32(m.call(PSYMS['ne_api_likes'], a0=m.cstr('42'), a1=7, count=2_000_000))
    expect(rr == NE_OK and m.call(PSYMS['ne_api_step'], count=100_000_000) == 1, 'likes job runs')
    res = api_take(m); req = m.site.reqs[0]
    expect(res['kind'] == K_LIKES and res['gen'] == 7 and res['code'] == NE_OK and res['likes'] == [1001, 1002] and res['nlikes'] == 2 and res['freed'],
           f'likes result carries numeric and string ids and frees them ({res})')
    expect(req['url'] == 'https://interface.music.163.com/api/song/like/get' and form_dict(req) == {'uid': '42'}
           and cookie_in(req).get('MUSIC_U') == 'token' and hdr(req, 'Referer') == 'https://music.163.com',
           f'likes request shape ({req["url"]}, {req["form"]})')

    for bad in ('', '1/2', '77?x', 'x' * 32):
        mm = api_m([], jar=JAR)
        expect(s32(mm.call(PSYMS['ne_api_likes'], a0=mm.cstr(bad), a1=7, count=2_000_000)) == NE_ERR and not mm.site.reqs
               and 'pthread_create' not in [c[0] for c in mm.calls], f'likes refuses unsafe uid {bad[:12]!r} before queueing')
    mm = api_m([_body({'code': 200, 'ids': [1]})], jar=JAR); mm.wifi = -1
    expect(s32(mm.call(PSYMS['ne_api_likes'], a0=mm.cstr('42'), a1=7, count=2_000_000)) == NE_NOWIFI and not mm.site.reqs,
           'likes needs Wi-Fi before queueing')

    for label, ans, want, likes in (
            ('auth 301', _body({'code': 301}), NE_AUTH, []),
            ('blocked -462', _body({'code': -462}), NE_BLOCKED, []),
            ('missing ids', _body({'code': 200}), NE_ERR, []),
            ('HTTP 500', {'rc': 0, 'code': 500, 'body': b''}, NE_ERR, []),
            ('empty ids', _body({'code': 200, 'ids': []}), NE_OK, [])):
        mm = api_m([ans], jar=JAR)
        rr = s32(mm.call(PSYMS['ne_api_likes'], a0=mm.cstr('42'), a1=7, count=2_000_000))
        expect(rr == NE_OK and mm.call(PSYMS['ne_api_step'], count=100_000_000) == 1, f'likes {label} job runs')
        res = api_take(mm)
        expect(res is not None and res['kind'] == K_LIKES and res['gen'] == 7 and res['code'] == want and res['likes'] == likes and res['freed'],
               f'likes {label}: code {want} and freed ({res})')


def likes_state_tests(ctx):
    """Liked-songs state in neplay: fetch/retry/stale/rollback, slot initialization and auth reset."""
    expect = ctx.expect
    JAR = 'MUSIC_U=token; __csrf=csrf'

    def liked(m, sid):
        return _s32(m.call(PSYMS['ne_liked'], a0=m.cstr(sid), count=1_000_000))

    def need(m, uid='42'):
        m.call(PSYMS['ne_likes_need'], a0=m.cstr(uid), count=5_000_000)

    def step(m, now=1000):
        m.call(PSYMS['ne_play_step'], a0=now, count=80_000_000)

    m = api_m([_body({'code': 200, 'ids': [1001, '1002']})], jar=JAR)
    need(m)
    expect(liked(m, '1001') == 0, 'likes are unliked before the fetch result is consumed')
    expect(m.call(PSYMS['ne_likes_ready'], count=1_000_000) == 0, 'likes are not ready before the fetch result is consumed')
    expect(m.call(PSYMS['ne_api_step'], count=100_000_000) == 1, 'the likes fetch runs')
    step(m)
    expect(liked(m, '1001') == 1 and liked(m, '1002') == 1 and liked(m, '1003') == 0 and liked(m, 'abc') == 0
           and m.call(PSYMS['ne_likes_ready'], count=1_000_000) == 1,
           'the consumed likes fetch fills the set (unknown and non-numeric ids are unliked)')
    expect(len(m.site.reqs) == 1, 'one likes request was sent')
    need(m)
    expect(m.call(PSYMS['ne_api_step'], count=1_000_000) == 0 and len(m.site.reqs) == 1,
           'a loaded likes set queues no second request')

    # failed fetch: back off 30 s before retrying
    m = api_m([{'rc': 0, 'code': 500, 'body': b''}, _body({'code': 200, 'ids': [1001]})], jar=JAR)
    need(m)
    expect(m.call(PSYMS['ne_api_step'], count=100_000_000) == 1, 'the failing likes fetch runs')
    step(m)
    expect(liked(m, '1001') == 0, 'a failed fetch leaves the set empty')
    m.clock += 29999
    need(m)
    expect(m.call(PSYMS['ne_api_step'], count=1_000_000) == 0 and len(m.site.reqs) == 1,
           'a failed fetch is not retried before NE_LIKES_RETRY_MS')
    m.clock += 1
    need(m)
    expect(m.call(PSYMS['ne_api_step'], count=100_000_000) == 1 and len(m.site.reqs) == 2, 'the fetch retries at 30 s')
    step(m)
    expect(liked(m, '1001') == 1, 'the retried fetch fills the set')

    m = api_m([_body({'code': 200, 'ids': [1001]})], jar=JAR)
    need(m)
    m.present.add('/mnt/mmc/m1plus-off')
    expect(m.call(PSYMS['ne_api_step'], count=100_000_000) == 0 and not m.site.reqs,
           'the kill switch drops the queued likes job without a result')
    m.present.discard('/mnt/mmc/m1plus-off')
    need(m)
    expect(m.call(PSYMS['ne_api_step'], count=1_000_000) == 0 and not m.site.reqs,
           'a dropped likes request stays pending until its timeout')
    m.clock += 60001
    need(m)
    expect(m.call(PSYMS['ne_api_step'], count=100_000_000) == 1 and len(m.site.reqs) == 1,
           'a dropped likes request times out and retries after 60 s')
    step(m, m.clock)
    expect(liked(m, '1001') == 1, 'the retried request after a dropped job fills the set')

    # a stale fetch must not overwrite an optimistic toggle made while it was in flight
    m = api_m([_body({'code': 200, 'ids': [1001]}), _body({'code': 200}), _body({'code': 200, 'ids': [1001, 1003]})], jar=JAR)
    need(m)
    expect(m.call(PSYMS['ne_api_step'], count=100_000_000) == 1, 'the first likes fetch runs')
    like_rec = m.record(rid=0x7e000000, name='1003')
    expect(_s32(m.call(PSYMS['ne_like_toggle'], a0=like_rec, count=5_000_000)) == 1, 'a like starts before the stale fetch is consumed')
    step(m, 1000)
    expect(liked(m, '1001') == 0 and liked(m, '1003') == 1,
           'the stale fetch is discarded and the optimistic like stays')
    expect(m.call(PSYMS['ne_api_step'], count=100_000_000) == 1, 'the like job runs')
    step(m, 1100)
    need(m)
    expect(m.call(PSYMS['ne_api_step'], count=100_000_000) == 1, 'the replacement likes fetch runs')
    step(m, 1200)
    expect(liked(m, '1001') == 1 and liked(m, '1003') == 1, 'the replacement fetch loads the new set')

    # failed unlike rolls the set back and toasts
    m = api_m([_body({'code': 200, 'ids': [1001]}), {'rc': 0, 'code': 500, 'body': b''}], jar=JAR)
    need(m)
    m.call(PSYMS['ne_api_step'], count=100_000_000)
    step(m)
    rec = m.record(rid=0x7e000000, name='1001')
    expect(liked(m, '1001') == 1 and m.call(PSYMS['ne_rec_liked'], a0=rec, count=1_000_000) == 1,
           'a loaded like is visible on a browse record')
    expect(_s32(m.call(PSYMS['ne_like_toggle'], a0=rec, count=5_000_000)) == 0, 'unlike is optimistic')
    expect(liked(m, '1001') == 0 and m.call(PSYMS['ne_rec_liked'], a0=rec, count=1_000_000) == 0, 'unlike clears the optimistic state')
    m.call(PSYMS['ne_api_step'], count=100_000_000)
    step(m, 1100)
    tt = toasts(m)
    lk, rl = liked(m, '1001'), m.call(PSYMS['ne_rec_liked'], a0=rec, count=1_000_000)
    expect(lk == 1 and rl == 1 and 'Try Again' in tt,
           f'a failed unlike restores the set and browse state and toasts ({lk}, {rl}, {tt})')

    # playback slots initialize their liked flag from the loaded set
    m = play_m([_body({'code': 200, 'ids': [1001]}), _url_answer(['1001', '1002'])], jar=JAR)
    need(m)
    m.call(PSYMS['ne_api_step'], count=100_000_000)
    step(m)
    rows = _rows_buf(m, _specs([1001, 1002]))
    expect(_s32(m.call(PSYMS['ne_play_start'], a0=rows, a1=2, a2=0, a3=0, count=20_000_000)) == 0, 'the session starts')
    expect(_prep_run(m, 1000) and m.played is not None, 'the session prepares')
    recs, _ = m.played
    expect(m.call(PSYMS['ne_rec_liked'], a0=recs[0], count=1_000_000) == 1
           and m.call(PSYMS['ne_rec_liked'], a0=recs[1], count=1_000_000) == 0,
           'slots initialize liked from the loaded set')
    m.site.answers = [_body({'code': 200})]
    expect(_s32(m.call(PSYMS['ne_like_toggle'], a0=recs[1], count=5_000_000)) == 1
           and liked(m, '1002') == 1 and m.call(PSYMS['ne_rec_liked'], a0=recs[1], count=1_000_000) == 1,
           'toggling a slot updates the set and the slot')

    # logout/auth generation change clears the set; a new account does not inherit it
    m = api_m([_body({'code': 200, 'ids': [1001]})], jar=JAR)
    need(m)
    m.call(PSYMS['ne_api_step'], count=100_000_000)
    step(m)
    expect(liked(m, '1001') == 1, 'likes loaded before logout')
    m.site.answers = [{'rc': 0, 'code': 200, 'body': b'{"code":200}'}]
    m.call(PSYMS['ne_api_logout'], a0=50, count=2_000_000)
    expect(m.call(PSYMS['ne_api_step'], count=100_000_000) == 1, 'logout runs')
    step(m, 1500)
    expect(liked(m, '1001') == 0, 'auth reset clears the liked set')
    m.site.answers = [_body({'code': 200, 'ids': [2001]})]
    need(m, '77')
    expect(m.call(PSYMS['ne_api_step'], count=100_000_000) == 1, 'the new account likes fetch runs')
    step(m, 1600)
    expect(liked(m, '1001') == 0 and liked(m, '2001') == 1, 'a new account does not inherit the old liked set')

    # an old account's failed unlike result must not roll back the new account's set/slots after an auth reset
    m = play_m([_body({'code': 200, 'ids': [1001, 1002]}), _url_answer(['1001', '1002'])], jar=JAR)
    need(m)
    m.call(PSYMS['ne_api_step'], count=100_000_000)
    step(m)
    rows = _rows_buf(m, _specs([1001, 1002]))
    expect(_s32(m.call(PSYMS['ne_play_start'], a0=rows, a1=2, a2=0, a3=0, count=20_000_000)) == 0, 'the likes session starts')
    expect(_prep_run(m, 1000) and m.played is not None, 'the likes session prepares')
    recs, _ = m.played
    m.play(recs, 0); m.play_status = 2
    expect(m.call(PSYMS['ne_rec_liked'], a0=recs[0], count=1_000_000) == 1
           and m.call(PSYMS['ne_rec_liked'], a0=recs[1], count=1_000_000) == 1, 'both slots start liked')
    m.site.answers = [{'rc': 0, 'code': 500, 'body': b''}]
    expect(_s32(m.call(PSYMS['ne_like_toggle'], a0=recs[0], count=5_000_000)) == 0, 'slot unlike is optimistic')
    expect(m.call(PSYMS['ne_api_step'], count=100_000_000) == 1, 'the failing unlike result is queued')
    m.site.answers = [{'rc': 0, 'code': 200, 'body': b'{"code":200}'}]
    m.call(PSYMS['ne_api_logout'], a0=50, count=2_000_000)
    expect(m.call(PSYMS['ne_api_step'], count=100_000_000) == 1, 'logout runs before the old like result is consumed')
    step(m, 1500)
    expect(liked(m, '1001') == 0 and liked(m, '1002') == 0
           and m.call(PSYMS['ne_rec_liked'], a0=recs[0], count=1_000_000) == 0
           and m.call(PSYMS['ne_rec_liked'], a0=recs[1], count=1_000_000) == 0,
           'auth reset clears slot liked flags and drops old pending likes; the old failure result cannot roll back the new account')
    m.site.answers = [_body({'code': 200, 'ids': [1002]})]
    need(m, '43')
    expect(m.call(PSYMS['ne_api_step'], count=100_000_000) == 1, 'the new account likes fetch is not blocked')
    step(m, 1600)
    expect(liked(m, '1002') == 1 and liked(m, '1001') == 0, 'the new account loads its own liked set')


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
    m.present.add(CA); m.present.add('/mnt/mmc/m1plus-off')
    expect(s32(m.call(PSYMS['ne_api_guard'], count=2_000_000)) == NE_ERR
           and s32(m.call(PSYMS['ne_api_account'], a0=1, count=2_000_000)) == NE_ERR
           and s32(m.call(PSYMS['ne_api_logout'], a0=1, count=2_000_000)) == NE_ERR and m.thread is None,
           'guard and enqueue refuse every NetEase request while the kill switch exists')
    m.present.discard('/mnt/mmc/m1plus-off')
    m.wifi = 0
    before_thread = m.thread
    expect(s32(m.call(PSYMS['ne_api_key'], a0=1, count=2_000_000)) == NE_NOWIFI and m.thread is before_thread and 'pthread_create' not in m.names(),
           'a guard failure refuses the command before starting a thread')
    mk = api_m([], jar=JAR)
    expect(s32(mk.call(PSYMS['ne_api_key'], a0=1, count=2_000_000)) == NE_OK, 'a queued request is accepted while the kill switch is absent')
    mk.present.add('/mnt/mmc/m1plus-off')
    expect(mk.call(PSYMS['ne_api_step'], count=1_000_000) == 0 and not mk.site.reqs,
           'the worker drops queued jobs instead of sending when the kill switch appears')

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

    # login timer stops in background and pauses QR polling on a dark screen until it is lit again
    m = login_m([{'rc': 0, 'code': 200, 'body': b'{"code":200,"unikey":"kc"}'}])
    rr, tick = login_open(m); login_step(m); login_tick(m, tick)
    expect((m.win, O['EVT_WINDOW_TO_BG']) in m.bound and (m.win, O['EVT_WINDOW_TO_FG']) in m.bound,
           'the sign-in page binds EVT_WINDOW_TO_BG and EVT_WINDOW_TO_FG')
    bfn, bctx = m.bound[(m.win, O['EVT_WINDOW_TO_BG'])]
    m.calls = []; m.call(bfn, a0=bctx, a1=0, count=10_000_000)
    expect(any(c[0] == 'timer_remove' for c in m.calls), 'backgrounding the sign-in page removes its timer')
    ffn, fctx = m.bound[(m.win, O['EVT_WINDOW_TO_FG'])]
    m.calls = []; m.call(ffn, a0=fctx, a1=0, count=20_000_000)
    added = [c for c in m.calls if c[0] == 'timer_add' and c[2] == 250]
    expect(added, 'foregrounding the sign-in page re-arms its 250 ms timer')
    tick3 = added[0][1]
    reqs = len(m.site.reqs); m.clock += 3000; m.screen(0); m.calls = []
    login_tick(m, tick3)
    expect(any(c[0] == 'timer_modify' and c[2] == 1000 for c in m.calls)
           and m.call(PSYMS['ne_api_step'], count=20_000_000) == 0 and len(m.site.reqs) == reqs,
           'a dark sign-in tick slows the timer and queues no QR poll')
    m.screen(1); m.calls = []; login_tick(m, tick3)
    expect(any(c[0] == 'timer_modify' and c[2] == 250 for c in m.calls)
           and login_step(m) == 1 and len(m.site.reqs) == reqs + 1,
           'waking the sign-in page restores 250 ms and resumes QR polling')




def _rows_buf(m, specs):
    base = m.alloc(len(specs) * ROW_SIZE)
    for i, s in enumerate(specs):
        m.u.mem_write(base + i * ROW_SIZE, bytes(ROW_SIZE))
        m.u.mem_write(base + i * ROW_SIZE + O_KIND, bytes([NE_ROW_SONG]))
        for off, cap, val in ((O_ID, 32, s['id']), (O_TITLE, 128, s.get('title', '')), (O_SUB, 128, s.get('sub', '')),
                              (O_ALBUM, 128, s.get('album', '')), (O_ART, 256, s.get('art', ''))):
            b = val.encode()[:cap - 1]
            m.u.mem_write(base + i * ROW_SIZE + off, b + b'\0' * (cap - len(b)))
        m.setword(base + i * ROW_SIZE + O_DUR, s.get('dur', 0))
    return base


def _url_answer(ids, urls=None, extra=None, reverse=False, host='m7.music.126.net'):
    """The URL/v1 answer for `ids` in the requested order (or the subset `urls`, reversed if asked); extra maps id to field overrides."""
    if urls is None: urls = list(ids)
    data = []
    for i, sid in enumerate(urls):
        sid = str(sid)
        u = {'id': sid, 'code': 200, 'url': f'https://{host}/{sid}.flac', 'level': 'lossless', 'type': 'flac',
             'br': 999000, 'sr': 44100, 'size': 500 + (int(sid) % 500 if sid.isdigit() else i), 'expi': 600}
        if extra and sid in extra: u.update(extra[sid])
        data.append(u)
    if reverse: data.reverse()
    return {'rc': 0, 'code': 200, 'body': json.dumps({'code': 200, 'data': data}).encode()}


def _url_ids(req):
    return [str(x) for x in json.loads(form_dict(req)['ids'])]


class PlayMachine(ListMachine):
    """The stock deque's copy and destroy (stSongInfo strings at +4..+2c), the playing_page copy, plus a controllable Radio running flag.
    Unless a subclass opts into synced-lyrics integration (LyricMachine), ne_lyric_step is skipped so scripted URL/like answers are not consumed by a lyric request."""
    lyrics = False

    def _hook(self, u, address, size, _):
        name = self.handlers.get(address, '')
        if name == 'ne_lyric_step' and not self.lyrics:
            u.reg_write(UC_MIPS_REG_V0, 0); u.reg_write(UC_MIPS_REG_PC, u.reg_read(UC_MIPS_REG_RA)); return
        if name == 'ne_api_scrobble':
            if getattr(self, 'skip_scrobble', True):
                u.reg_write(UC_MIPS_REG_V0, 2); u.reg_write(UC_MIPS_REG_PC, u.reg_read(UC_MIPS_REG_RA))
            return
        if name == 'rd_running':
            self.calls.append(('rd_running',))
            u.reg_write(UC_MIPS_REG_V0, getattr(self, 'radio', 0) & 0xffffffff); u.reg_write(UC_MIPS_REG_PC, u.reg_read(UC_MIPS_REG_RA)); return
        if name == 'mclGetPlayType':
            self.calls.append(('mclGetPlayType',))
            u.reg_write(UC_MIPS_REG_V0, getattr(self, 'ptype', 0) & 0xffffffff); u.reg_write(UC_MIPS_REG_PC, u.reg_read(UC_MIPS_REG_RA)); return
        if name == '_deque_push_back':
            a0, a1 = u.reg_read(UC_MIPS_REG_A0), u.reg_read(UC_MIPS_REG_A1)
            rec = bytearray(bytes(u.mem_read(a1, REC_SIZE)))
            for off in range(4, 0x30, 4):
                p = struct.unpack_from('<I', rec, off)[0]
                if p:
                    s = self.read_cstr(p).encode('latin-1'); a = self.malloc(len(s) + 1)
                    u.mem_write(a, s + b'\0'); struct.pack_into('<I', rec, off, a)
            c = self.malloc(REC_SIZE); u.mem_write(c, bytes(rec))
            self.deques.setdefault(a0, []).append(c); self.calls.append(('_deque_push_back', a0, c))
            u.reg_write(UC_MIPS_REG_V0, 0); u.reg_write(UC_MIPS_REG_PC, u.reg_read(UC_MIPS_REG_RA)); return
        if name == 'deque_destroy':
            a0 = u.reg_read(UC_MIPS_REG_A0)
            for rec in self.deques.pop(a0, []):
                for off in range(4, 0x30, 4):
                    p = self.word(rec + off)
                    if p: self.calls.append(('free', p))
            self.calls.append(('deque_destroy', a0))
            u.reg_write(UC_MIPS_REG_V0, 0); u.reg_write(UC_MIPS_REG_PC, u.reg_read(UC_MIPS_REG_RA)); return
        if name == 'navigator_to_with_context' and self.read_cstr(u.reg_read(UC_MIPS_REG_A0)) == 'playing_page':
            a1 = u.reg_read(UC_MIPS_REG_A1)
            recs = []
            for r in self.deques.get(self.word(a1), []):
                rec = bytearray(bytes(self.u.mem_read(r, REC_SIZE)))
                for off in range(4, 0x30, 4):
                    p = struct.unpack_from('<I', rec, off)[0]
                    if p:
                        s = self.read_cstr(p).encode('latin-1'); a = self.malloc(len(s) + 1)
                        self.u.mem_write(a, s + b'\0'); struct.pack_into('<I', rec, off, a)
                c = self.malloc(REC_SIZE); self.u.mem_write(c, bytes(rec)); recs.append(c)
            self.calls.append(('navigator_to_with_context', 'playing_page', self.word(a1 + 4), self.word(a1 + 8), self.word(a1 + 12)))
            self.played = (recs, self.word(a1 + 4))
            u.reg_write(UC_MIPS_REG_V0, 0); u.reg_write(UC_MIPS_REG_PC, u.reg_read(UC_MIPS_REG_RA)); return
        return super()._hook(u, address, size, _)


def play_m(answers=None, jar=None, cls=PlayMachine):
    m = api_m(answers, jar=jar, cls=cls)
    m.install_libcstl()
    if 'rd_running' in PSYMS: m.handlers[PSYMS['rd_running']] = 'rd_running'
    if not getattr(m, 'lyrics', False): m.handlers[PSYMS['ne_lyric_step']] = 'ne_lyric_step'
    if 'ne_api_scrobble' in PSYMS: m.handlers[PSYMS['ne_api_scrobble']] = 'ne_api_scrobble'
    return m


class QueueMachine(PlayMachine):
    """PlayMachine plus mclGetPlayType, which ne_queue_refusal reads while a queue is playing."""
    ptype = 0

    def _hook(self, u, address, size, _):
        name = self.handlers.get(address, '')
        if name == 'mclGetPlayType':
            self.calls.append(('mclGetPlayType',))
            u.reg_write(UC_MIPS_REG_V0, getattr(self, 'ptype', 0) & 0xffffffff)
            u.reg_write(UC_MIPS_REG_PC, u.reg_read(UC_MIPS_REG_RA))
            return
        return super()._hook(u, address, size, _)


class LyricMachine(PlayMachine):
    """PlayMachine with the stock lyric reload and the lyrics engine invalidation observed instead of executed."""
    lyrics = True

    def _hook(self, u, address, size, _):
        name = self.handlers.get(address, '')
        if name in ('mclLoadExLyric', 'ly_reload'):
            self.calls.append((name,))
            u.reg_write(UC_MIPS_REG_PC, u.reg_read(UC_MIPS_REG_RA))
            return
        return super()._hook(u, address, size, _)


class PageMachine(PlayMachine):
    """The page machine: captures widget texts and lets a test watch payload calls."""

    def __init__(self):
        super().__init__()
        self.wtext = {}
        self.traps = {}
        self.trap_log = []

    def _hook(self, u, address, size, _):
        if address in self.traps:
            self.trap_log.append((self.traps[address],) + tuple(u.reg_read(r) for r in (UC_MIPS_REG_A0, UC_MIPS_REG_A1, UC_MIPS_REG_A2, UC_MIPS_REG_A3)))
            u.reg_write(UC_MIPS_REG_V0, 0); u.reg_write(UC_MIPS_REG_PC, u.reg_read(UC_MIPS_REG_RA))
            return
        name = self.handlers.get(address, '')
        if name in ('widget_set_text_utf8', 'widget_set_tr_text'):
            super()._hook(u, address, size, _)
            a0 = u.reg_read(UC_MIPS_REG_A0)
            t = self.wtext.get(a0)
            if t is not None: self.wtext[a0] = t.encode('latin-1').decode('utf-8', 'replace')
            return
        if name == 'widget_get_text':
            a0 = u.reg_read(UC_MIPS_REG_A0)
            t = self.wtext.get(a0)
            if t is not None:
                ret = self.alloc(4 * len(t) + 4)
                self.u.mem_write(ret, struct.pack(f'<{len(t) + 1}I', *map(ord, t), 0))
                u.reg_write(UC_MIPS_REG_V0, ret); u.reg_write(UC_MIPS_REG_PC, u.reg_read(UC_MIPS_REG_RA))
                return
        return super()._hook(u, address, size, _)


PAGE_NAMES = ('nemusic_listview', 'nemusic_scrollview', 'nemusic_view', 'label_status', 'ne_spin', 'label_title', 'nemusic_title', 'img_nb_fade',
              'label_row_title', 'label_row_sub', 'label_badge', 'label_chip_on', 'label_chip_off', 'label_quality_value', 'label_search_text', 'label_search_hint', 'label_search_chip', 'label_search_chip_on', 'ne_play', 'ne_shuffle', 'btn_more', 'ne_scan', 'ne_import',
              'btn_selall', 'ne_bar', 'ne_dl', 'ne_next', 'ne_after', 'ne_pladd', 'ne_pldel', 'ne_select', 'label_grid_title', 'label_grid_sub',
              'sg_rail', 'sg_bubble', 'sg_bubble_letter', 'label_hdr', 'label_rail', 'label_rail_on',
              'ne_sfield', 'ne_sfield_text', 'ne_sfield_hint', 'ne_sfield_clear',
              'btn_return', 'btn_backtoplayer', 'rm_scrim', 'rm_card', 'rp_scrim', 'rp_card',
              'vs_scrim', 'vs_card', 'vs_hair', 'vs_glyph4', 'vs_glyph5', 'vs_glyph6', 'vs_glyph7')
PAGE_NAMES += tuple(f'vs_item{i}' for i in range(8)) + tuple(f'vs_label{i}' for i in range(8)) + tuple(f'vs_tick{i}' for i in range(6)) + tuple(f'vs_sub{i}' for i in range(4))
PAGE_NAMES += tuple(f'rm_item{i}' for i in range(6)) + tuple(f'rm_label{i}' for i in range(6)) + tuple(f'rm_icon{i}' for i in range(6)) + ('rm_hair0', 'rm_hair1')
PAGE_NAMES += tuple(f'rp_item{i}' for i in range(5)) + tuple(f'rp_label{i}' for i in range(5)) + tuple(f'rp_icon{i}' for i in range(5)) + ('rp_hair0', 'rp_hair1')
NE_ICON_NAMES = ('pod_ic_netease', 'pod_ic_lsstats', 'pod_ic_artists', 'pod_ic_podcasts', 'pod_ic_fav', 'pod_ic_eq', 'pod_ic_playlists', 'pod_ic_search',
                 'pod_ic_recentadd', 'pod_ic_rd_browser', 'pod_ic_recent', 'pod_ic_albums', 'pod_ic_songs', 'pod_ic_vssettings')


def page_m(answers=None, logged=False):
    m = PageMachine()
    m.wall = 1800000000
    m.present.add(CA)
    m.fs['/dev/urandom'] = bytes(range(128))
    if logged: m.fs[NE_COOKIE] = b'MUSIC_U=token; __csrf=csrf'
    m.site = ApiSite(m, [answers] if callable(answers) else answers); m.curl_site = m.site
    m.install_libcstl()
    if 'rd_running' in PSYMS: m.handlers[PSYMS['rd_running']] = 'rd_running'
    m.load_image = 0
    for n in NE_ICON_NAMES: m.images[n] = (24, 24, bytes((0xee, 0xee, 0xee, 255)) * (24 * 24))
    for n in ('qk_mag', 'qk_clear'): m.images[n] = (16, 16, bytes((0xaa, 0xaa, 0xaa, 255)) * (16 * 16))
    m.images['se_close'] = (36, 36, bytes((0xbb, 0xbb, 0xbb, 255)) * (36 * 36))
    for n in PAGE_NAMES:
        w = m.alloc(0x180); m.u.mem_write(w, bytes(0x180)); m.widgets[n] = w   # (scroll_view and view structs are larger than 0x80: the view's y must not overlap the scroll_view)
    m.view, m.sv = m.widgets['nemusic_view'], m.widgets['nemusic_scrollview']
    m.canvas = m.alloc(0x80)
    m.live_scroll = {m.sv}
    m.wtext[m.widgets['ne_play']] = m.tr('Play')
    m.wtext[m.widgets['ne_shuffle']] = m.tr('Shuffle')
    m.wtext[m.widgets['ne_sfield_text']] = ''
    m.wtext[m.widgets['ne_sfield_hint']] = ''
    return m


def page_open(m):
    m.calls = []
    return _s32(m.call(PSYMS['nemusic_open'], count=120_000_000))


def page_tick(m):
    return m.call(m.timers[-1][0], a0=0, count=120_000_000)


def _drain_likes(m):
    """Run the likes fetch queued after a logged account result (one worker step + one page tick)."""
    if m.call(PSYMS['ne_api_step'], count=200_000_000) == 1:
        page_tick(m)


def page_paint(m, off=0):
    m.setword(m.sv + O['SC_YOFF'], off & 0xffffffff)
    m.setword(m.view + 4, (-off) & 0xffffffff)   # widget_to_local includes the scroll offset (the content view sits at -off)
    ev = m.paint_event()
    m.setword(m.canvas + O['CANVAS_OY'], (-off) & 0xffffffff)
    fn, ctx = m.bound[(m.view, O['EVT_AFTER_PAINT'])]
    m.blits.clear(); m.texts.clear(); m.text_styles.clear(); m.fills.clear()
    m.call(fn, a0=ctx, a1=ev, count=200_000_000)
    return list(m.texts), list(m.text_styles), list(m.blits), list(m.fills)


def _install_star(m):
    """Install the 10 px grey star bitmap (mod_icons sg_star) for the liked-row star tests."""
    import mod_icons
    fs = O['FS_STAR']
    cov = mod_icons.songs_images()['sg_star'].getchannel('A').tobytes()
    m.images['sg_star'] = (fs, fs, b''.join(struct.pack('<4B', c, c, c, 255) for c in cov))


def page_touch(m, events, x=100, off=0):
    """Pointer events on the content view in order: (EVT_POINTER_* name, y)."""
    m.setword(m.sv + O['SC_YOFF'], off & 0xffffffff)
    m.setword(m.view + 4, (-off) & 0xffffffff)
    t = 1000
    for name, y in events:
        e = m.alloc(0x30); m.u.mem_write(e, bytes(0x30)); m.setword(e, 0xff if name == 'EVT_POINTER_DOWN' else 0x103)
        m.setword(e + 8, t); m.setword(e + 0x18, x); m.setword(e + 0x1c, y); t += 40
        fn, ctx = m.bound[(m.view, O[name])]
        m.call(fn, a0=ctx, a1=e, count=80_000_000)


def page_tap(m, y, x=100, dx=0, dy=0, off=0):
    m.setword(m.sv + O['SC_YOFF'], off & 0xffffffff)
    m.setword(m.view + 4, (-off) & 0xffffffff)
    e = m.alloc(0x30); m.u.mem_write(e, bytes(0x30)); m.setword(e, 0xff); m.setword(e + 8, 1000); m.setword(e + 0x18, x); m.setword(e + 0x1c, y)
    fn, ctx = m.bound[(m.view, O['EVT_POINTER_DOWN'])]
    m.call(fn, a0=ctx, a1=e, count=60_000_000)
    e2 = m.alloc(0x30); m.u.mem_write(e2, bytes(0x30)); m.setword(e2, 0x103); m.setword(e2 + 8, 1080); m.setword(e2 + 0x18, x + dx); m.setword(e2 + 0x1c, y + dy)
    fn, ctx = m.bound[(m.view, O['EVT_POINTER_UP'])]
    m.call(fn, a0=ctx, a1=e2, count=80_000_000)


def page_click(m, name, count=120_000_000):
    w = m.widgets[name]
    fn, ctx = m.bound[(w, O['EVT_CLICK'])]
    return m.call(fn, a0=ctx, a1=0, count=count)


def page_field_tap(m, count=40_000_000):
    w = m.widgets['ne_sfield']
    fn, ctx = m.bound[(w, O['EVT_POINTER_UP'])]
    return m.call(fn, a0=ctx, a1=0, count=count)


def paint_text(m, off=0):
    texts, _, _, _ = page_paint(m, off)
    return [t for t, _ in texts]


def text_y(m, needle, off=0):
    texts, _, _, _ = page_paint(m, off)
    for t, (x, y, w, h) in texts:
        if needle in t: return y + h // 2
    raise AssertionError(f'no painted text {needle!r} in {[t for t, _ in texts]}')


def _body(x):
    return {'rc': 0, 'code': 200, 'body': json.dumps(x, ensure_ascii=False).encode()}


def _profile(nick='Long昵称', vip=3, uid='42'):
    return _body({'code': 200, 'profile': {'userId': uid, 'nickname': nick, 'vipType': vip}, 'account': {'id': uid}})


def _prep_run(m, now=1000, limit=40):
    """Run the API job and UI step until Now Playing starts (or the prep ends)."""
    for _ in range(limit):
        if m.call(PSYMS['ne_api_step'], count=200_000_000) == 0: return m.played is not None
        m.call(PSYMS['ne_play_step'], a0=now, count=80_000_000)
        if m.played is not None: return True
    return False


def _specs(ids, **kw):
    return [{'id': str(i), 'title': kw.get('title', f'Song {i}'), 'sub': kw.get('sub', 'Artist'),
             'album': kw.get('album', 'Album'), 'art': kw.get('art') or f'https://p1.music.126.net/{i}.jpg', 'dur': kw.get('dur', 1000)} for i in ids]


def _session(ids=None, extra=None, now=1000, art=None):
    ids = ids or [1000, 1001, 1002]
    specs = _specs(ids, art=art)
    m = play_m([_url_answer([str(i) for i in ids], extra=extra)])
    rows = _rows_buf(m, specs)
    r = _s32(m.call(PSYMS['ne_play_start'], a0=rows, a1=len(specs), a2=0, a3=0, count=20_000_000))
    assert r == 0
    assert _prep_run(m, now)
    recs, _ = m.played
    m.play(recs, 0)
    m.play_status = 2
    return m, specs, recs


def _record_strings(m, rec):
    return [m.word(rec + off) for off in range(4, 0x30, 4)]


# --------------------------------------------------------------------------- Task 6: cover cache, queue helpers, playback bridge
def cover_tests(ctx):
    """Cover cache (patch/necover.c): hash/name, no Cookie/Referer, ?param size, caps/html reject, card requirement, queue cap and 32 MiB trim."""
    expect = ctx.expect
    m = api_m([{'rc': 0, 'code': 200, 'body': b'\xff\xd8\xff\xe0' + b'x' * 100, 'ctype': 'image/jpeg'}])
    path = m.alloc(128)
    u = 'https://p1.music.126.net/a.jpg'
    h = m.call(PSYMS['ne_cover_hash'], a0=m.cstr(u), count=2_000_000)
    r = _s32(m.call(PSYMS['ne_cover_get'], a0=m.cstr(u), a1=0, a2=path, a3=128, count=2_000_000))
    expect(r == 0 and m.read_cstr(path) == f'/mnt/mmc/.m1plus/ne-art/{h:08x}-250.jpg' and m.thread is not None,
           f'a missing cover is queued under <hash8>-250.jpg ({m.read_cstr(path)})')
    expect(_s32(m.call(PSYMS['ne_cover_get'], a0=m.cstr(u), a1=0, a2=path, a3=128, count=2_000_000)) == 0, 'the same cover already queued is not queued again')
    m.call(m.thread[0], a0=m.thread[1], count=1 << 30)
    req = m.site.reqs[0]; o = req['o']
    expect(req['url'] == u + '?param=250y250' and 10015 not in o and hdr(req, 'Cookie') is None and hdr(req, 'Referer') is None
           and o.get(181) == 2 and o.get(182) == 2 and o.get(52) != 0 and m.read_cstr(path) in m.fs,
           'the cover download is HTTPS only, no Cookie/Referer, 250x250 parameter, saved on the card')
    expect(_s32(m.call(PSYMS['ne_cover_get'], a0=m.cstr(u), a1=0, a2=path, a3=128, count=2_000_000)) == 1, 'the cached file answers 1')
    expect(_s32(m.call(PSYMS['ne_cover_get'], a0=m.cstr(u), a1=1, a2=path, a3=128, count=2_000_000)) == 0 and m.read_cstr(path).endswith('-500.jpg'),
           'the big cover is requested separately as -500.jpg')

    # existing query gets &param; worker queue is bounded to 8 and serial
    mq = api_m([{'rc': 0, 'code': 200, 'body': b'\xff\xd8\xff\xe0' + b'y' * 64, 'ctype': 'image/jpeg'}])
    paths = [mq.alloc(128) for _ in range(9)]
    urls = [f'https://p1.music.126.net/q{i}.jpg?x=1' for i in range(9)]
    for i in range(9):
        expect(_s32(mq.call(PSYMS['ne_cover_get'], a0=mq.cstr(urls[i]), a1=0, a2=paths[i], a3=128, count=2_000_000)) == (0 if i < 8 else -2),
               f'cover {i} queued or busy when the queue is full')
    expect(mq.thread is not None and not mq.site.reqs, 'the worker is detached and nothing is fetched before it runs')
    mq.call(mq.thread[0], a0=mq.thread[1], count=1 << 30)
    expect(len(mq.site.reqs) == 8 and all(q['url'].endswith('?x=1&param=250y250') for q in mq.site.reqs)
           and not any('q8.jpg' in q['url'] for q in mq.site.reqs) and all(mq.read_cstr(p) in mq.fs for p in paths[:8]) and mq.read_cstr(paths[8]) not in mq.fs,
           f'the serial worker fetches at most 8 queued covers and keeps an existing query ({len(mq.site.reqs)})')

    # html content type and oversized bodies are refused; big cap is 2 MiB
    for label, ans, cap_path in (
        ('html', {'rc': 0, 'code': 200, 'body': b'<html>no</html>', 'ctype': 'TEXT/HTML; charset=utf-8'}, None),
        ('thumb too big', {'rc': 0, 'code': 200, 'body': b'\xff\xd8' + b'z' * (512 * 1024 - 1), 'ctype': 'image/jpeg'}, None),
        ('big too big', {'rc': 0, 'code': 200, 'body': b'\xff\xd8' + b'z' * (2 * 1024 * 1024 - 1), 'ctype': 'image/jpeg'}, 1)):
        mm = api_m([ans]); pp = mm.alloc(128)
        mm.call(PSYMS['ne_cover_get'], a0=mm.cstr('https://p1.music.126.net/cap.jpg'), a1=cap_path or 0, a2=pp, a3=128, count=2_000_000)
        mm.call(mm.thread[0], a0=mm.thread[1], count=1 << 30)
        expect(mm.read_cstr(pp) not in mm.fs, f'{label}: not saved')
    mp = api_m([{'rc': 0, 'code': 200, 'body': b'\xff\xd8' + b'z' * (2 * 1024 * 1024 - 2), 'ctype': 'image/jpeg'}]); pp = mp.alloc(128)
    mp.call(PSYMS['ne_cover_get'], a0=mp.cstr('https://p1.music.126.net/big.jpg'), a1=1, a2=pp, a3=128, count=2_000_000)
    mp.call(mp.thread[0], a0=mp.thread[1], count=1 << 30)
    expect(mp.read_cstr(pp).endswith('-500.jpg') and mp.read_cstr(pp) in mp.fs and len(mp.fs[mp.read_cstr(pp)]) == 2 * 1024 * 1024, 'a big cover at the 2 MiB cap is saved')

    m2 = api_m([]); m2.card_mounted = False
    expect(_s32(m2.call(PSYMS['ne_cover_get'], a0=m2.cstr(u), a1=0, a2=m2.alloc(128), a3=128, count=2_000_000)) == -1
           and _s32(m2.call(PSYMS['ne_cover_get'], a0=0, a1=0, a2=m2.alloc(128), a3=128, count=2_000_000)) == -1
           and _s32(m2.call(PSYMS['ne_cover_get'], a0=m2.cstr(u), a1=0, a2=m2.alloc(2), a3=2, count=2_000_000)) == -1,
           'no card, no URL or a path buffer that cannot hold the name is -1')

    # trim: over 32 MiB the oldest half is removed (by mtime)
    mt = api_m([])
    d = '/mnt/mmc/.m1plus/ne-art'
    names = ['old1.jpg', 'old2.jpg', 'new1.jpg', 'new2.jpg']
    listings = [(nm, 8) for nm in names]
    mt.listing[d] = list(listings)
    for i, nm in enumerate(names):
        p = f'{d}/{nm}'; mt.db[p] = [100 + i, 0, 9 << 20]
    mt.call(PSYMS['ne_cover_trim'], count=10_000_000)
    unlinked = [c[1] for c in mt.calls if c[0] == 'unlink']
    expect(unlinked == [f'{d}/{names[0]}'], f'trim removes only the oldest cover needed to get under 32 MiB ({unlinked})')
    mt.listing[d] = list(listings); mt.db = {f'{d}/{nm}': [100 + i, 0, 1 << 20] for i, nm in enumerate(names)}
    mt.call(PSYMS['ne_cover_trim'], count=10_000_000)
    expect(not [c for c in mt.calls if c[0] == 'unlink'], 'under 32 MiB trim removes nothing')
    mt.card_mounted = False
    mt.listing[d] = list(listings)
    mt.call(PSYMS['ne_cover_trim'], count=10_000_000)
    expect(not [c for c in mt.calls if c[0] in ('opendir', 'unlink')], 'trim does nothing without the card')

    # cached song covers: separate ne-cache-art folder, one 500 px file per URL, general covers independent
    mc = api_m([{'rc': 0, 'code': 200, 'body': b'\xff\xd8\xff\xe0' + b'c' * 100, 'ctype': 'image/jpeg'}])
    cu = 'https://p1.music.126.net/cached.jpg'
    ch = mc.call(PSYMS['ne_cover_hash'], a0=mc.cstr(cu), count=2_000_000)
    cpath = mc.alloc(128)
    r = _s32(mc.call(PSYMS['ne_cached_cover_get'], a0=mc.cstr(cu), a1=cpath, a2=128, count=2_000_000))
    expect(r == 0 and mc.read_cstr(cpath) == f'/mnt/mmc/.m1plus/ne-cache-art/{ch:08x}.jpg' and mc.thread is not None,
           f'a missing cached cover queues into ne-cache-art/<hash8>.jpg ({r}, {mc.read_cstr(cpath)})')
    expect(_s32(mc.call(PSYMS['ne_cached_cover_get'], a0=mc.cstr(cu), a1=cpath, a2=128, count=2_000_000)) == 0,
           'the same cached cover already queued is not queued again')
    c250, c500 = mc.alloc(128), mc.alloc(128)
    expect(_s32(mc.call(PSYMS['ne_cover_get'], a0=mc.cstr(cu), a1=0, a2=c250, a3=128, count=2_000_000)) == 0
           and _s32(mc.call(PSYMS['ne_cover_get'], a0=mc.cstr(cu), a1=1, a2=c500, a3=128, count=2_000_000)) == 0
           and mc.read_cstr(c250) == f'/mnt/mmc/.m1plus/ne-art/{ch:08x}-250.jpg'
           and mc.read_cstr(c500) == f'/mnt/mmc/.m1plus/ne-art/{ch:08x}-500.jpg',
           'general 250/500 covers for the same URL queue independently of the cached cover')
    mc.call(mc.thread[0], a0=mc.thread[1], count=1 << 30)
    req = mc.site.reqs[0]; o = req['o']
    expect(req['url'] == cu + '?param=500y500' and 10015 not in o and hdr(req, 'Cookie') is None and hdr(req, 'Referer') is None
           and o.get(181) == 2 and o.get(182) == 2 and o.get(52) != 0
           and mc.read_cstr(cpath) in mc.fs and mc.read_cstr(cpath).startswith('/mnt/mmc/.m1plus/ne-cache-art/')
           and f'/mnt/mmc/.m1plus/ne-art/{ch:08x}.jpg' not in mc.fs,
           'the cached cover is a 500x500 HTTPS fetch with no Cookie/Referer saved in ne-cache-art')
    expect(len(mc.site.reqs) == 3 and [q['url'] for q in mc.site.reqs[1:]] == [cu + '?param=250y250', cu + '?param=500y500']
           and mc.read_cstr(c250) in mc.fs and mc.read_cstr(c500) in mc.fs,
           'the general 250/500 covers for the same URL are fetched and saved alongside the cached cover')
    expect(_s32(mc.call(PSYMS['ne_cached_cover_get'], a0=mc.cstr(cu), a1=cpath, a2=128, count=2_000_000)) == 1,
           'a cached cover on the card answers 1')
    mc.call(PSYMS['ne_cached_cover_remove'], a0=mc.cstr(cu), count=2_000_000)
    expect(mc.read_cstr(cpath) not in mc.fs and any(c[0] == 'unlink' and c[1] == mc.read_cstr(cpath) for c in mc.calls),
           'ne_cached_cover_remove unlinks the cached cover')

    # prune keeps referenced hashes, removes orphans/temp files, ignores other names
    pr = api_m([])
    pcache = '/mnt/mmc/.m1plus/ne-cache-art'
    ku1, ku2 = 'https://p1.music.126.net/keep1.jpg', 'https://p1.music.126.net/keep2.jpg'
    h1 = pr.call(PSYMS['ne_cover_hash'], a0=pr.cstr(ku1), count=2_000_000)
    h2 = pr.call(PSYMS['ne_cover_hash'], a0=pr.cstr(ku2), count=2_000_000)
    he = pr.call(PSYMS['ne_cover_hash'], a0=pr.cstr(''), count=2_000_000)
    ho = pr.call(PSYMS['ne_cover_hash'], a0=pr.cstr('https://p1.music.126.net/orphan.jpg'), count=2_000_000)
    pnames = [f'{h1:08x}.jpg', f'{h2:08x}.jpg', f'{ho:08x}.jpg', f'{h1:08x}.jpg.tmp', f'{he:08x}.jpg',
              'orphan.jpg.tmp', 'not-a-hash.jpg', 'keep.txt']
    pr.listing[pcache] = [(nm, 8) for nm in pnames]
    pr.fs.update({f'{pcache}/{nm}': b'x' for nm in pnames})
    urls = pr.alloc(4 * 3)
    pr.setword(urls, pr.cstr(ku1)); pr.setword(urls + 4, pr.cstr('')); pr.setword(urls + 8, pr.cstr(ku2))
    pr.call(PSYMS['ne_cached_cover_prune'], a0=urls, a1=3, count=50_000_000)
    gone = sorted(c[1] for c in pr.calls if c[0] == 'unlink')
    want_gone = sorted(f'{pcache}/{nm}' for nm in (f'{ho:08x}.jpg', f'{h1:08x}.jpg.tmp', f'{he:08x}.jpg', 'orphan.jpg.tmp'))
    left = sorted(nm for nm, _ in pr.listing[pcache])
    expect(gone == want_gone and left == sorted([f'{h1:08x}.jpg', f'{h2:08x}.jpg', 'not-a-hash.jpg', 'keep.txt']),
           f'cached cover prune removes unreferenced .jpg and leftover .jpg.tmp only ({gone}, {left})')
    pr.calls = []; pr.listing[pcache] = [(f'{h1:08x}.jpg', 8), (f'{ho:08x}.jpg.tmp', 8)]; pr.card_mounted = False
    pr.call(PSYMS['ne_cached_cover_prune'], a0=urls, a1=3, count=50_000_000)
    pr.call(PSYMS['ne_cached_cover_remove'], a0=pr.cstr(ku1), count=2_000_000)
    expect(not [c for c in pr.calls if c[0] in ('opendir', 'unlink')], 'prune and remove do nothing without the card')

    # removal cancels queued/in-flight cached-target jobs only
    jpeg = {'rc': 0, 'code': 200, 'body': b'\xff\xd8\xff\xe0' + b'c' * 100, 'ctype': 'image/jpeg'}
    m = api_m([jpeg])
    uq = 'https://p1.music.126.net/queued-cancel.jpg'
    pthq = m.alloc(128)
    hq = m.call(PSYMS['ne_cover_hash'], a0=m.cstr(uq), count=2_000_000)
    cqpath = f'/mnt/mmc/.m1plus/ne-cache-art/{hq:08x}.jpg'
    expect(_s32(m.call(PSYMS['ne_cached_cover_get'], a0=m.cstr(uq), a1=pthq, a2=128, count=2_000_000)) == 0
           and m.thread is not None, 'a missing cached cover is queued before removal')
    m.call(PSYMS['ne_cached_cover_remove'], a0=m.cstr(uq), count=2_000_000)
    m.call(m.thread[0], a0=m.thread[1], count=1 << 30)
    expect(not m.site.reqs and cqpath not in m.fs,
           'removing a cached URL cancels its queued cached cover before the worker requests or writes')
    expect(_s32(m.call(PSYMS['ne_cached_cover_get'], a0=m.cstr(uq), a1=pthq, a2=128, count=2_000_000)) == 0
           and m.thread is not None, 'after cancellation a new cached cover request queues again')
    m.call(m.thread[0], a0=m.thread[1], count=1 << 30)
    expect(len(m.site.reqs) == 1 and cqpath in m.fs, 'the fresh cached cover after removal can download')

    m = api_m([jpeg])
    gen_u, other_u = 'https://p1.music.126.net/cancel-mixed.jpg', 'https://p1.music.126.net/cancel-other.jpg'
    gp, cpp, op = m.alloc(128), m.alloc(128), m.alloc(128)
    hg = m.call(PSYMS['ne_cover_hash'], a0=m.cstr(gen_u), count=2_000_000)
    cpath = f'/mnt/mmc/.m1plus/ne-cache-art/{hg:08x}.jpg'
    expect(_s32(m.call(PSYMS['ne_cover_get'], a0=m.cstr(gen_u), a1=0, a2=gp, a3=128, count=2_000_000)) == 0
           and _s32(m.call(PSYMS['ne_cached_cover_get'], a0=m.cstr(other_u), a1=op, a2=128, count=2_000_000)) == 0
           and _s32(m.call(PSYMS['ne_cached_cover_get'], a0=m.cstr(gen_u), a1=cpp, a2=128, count=2_000_000)) == 0,
           'general, other cached and target cached covers queue together')
    m.call(PSYMS['ne_cached_cover_remove'], a0=m.cstr(gen_u), count=2_000_000)
    m.call(m.thread[0], a0=m.thread[1], count=1 << 31)
    urls = sorted(q['url'] for q in m.site.reqs)
    expect(urls == sorted([gen_u + '?param=250y250', other_u + '?param=500y500'])
           and m.read_cstr(gp) in m.fs and m.read_cstr(op) in m.fs and cpath not in m.fs,
           f'cached removal leaves the same URL general cover and other cached covers intact ({urls})')

    m = api_m([jpeg])
    ui = 'https://p1.music.126.net/inflight-cancel.jpg'
    pi = m.alloc(128)
    hi = m.call(PSYMS['ne_cover_hash'], a0=m.cstr(ui), count=2_000_000)
    ipath = f'/mnt/mmc/.m1plus/ne-cache-art/{hi:08x}.jpg'
    expect(_s32(m.call(PSYMS['ne_cached_cover_get'], a0=m.cstr(ui), a1=pi, a2=128, count=2_000_000)) == 0
           and m.thread is not None, 'an in-flight cached cover starts its worker')
    url_arg = m.cstr(ui)
    orig_site = m.site
    fired = {'n': 0}

    def inflight_site(url, o):
        if url == ui + '?param=500y500' and not fired['n']:
            fired['n'] += 1
            m.nested(PSYMS['ne_cached_cover_remove'], url_arg)
        return orig_site(url, o)

    m.curl_site = inflight_site
    worker = m.thread
    m.call(worker[0], a0=worker[1], count=1 << 30)
    expect(fired['n'] == 1 and len(m.site.reqs) == 1 and ipath not in m.fs,
           'removing during an in-flight cached cover download prevents the worker committing it')
    expect(_s32(m.call(PSYMS['ne_cached_cover_get'], a0=m.cstr(ui), a1=pi, a2=128, count=2_000_000)) == 0
           and m.thread is not None, 'a canceled in-flight cached cover does not enter failure backoff')

    # an existing general 500 px cover seeds the cached song cover without a network request
    jpeg = {'rc': 0, 'code': 200, 'body': b'\xff\xd8\xff\xe0' + b'r' * 96, 'ctype': 'image/jpeg'}
    mr = api_m([jpeg])
    ru = 'https://p1.music.126.net/reuse-cover.jpg'
    rh = mr.call(PSYMS['ne_cover_hash'], a0=mr.cstr(ru), count=2_000_000)
    rg = f'/mnt/mmc/.m1plus/ne-art/{rh:08x}-500.jpg'
    rcpath = f'/mnt/mmc/.m1plus/ne-cache-art/{rh:08x}.jpg'
    rdata = b'\xff\xd8\xff\xe0' + b'u' * 48
    mr.fs[rg] = rdata; mr.present.add(rg); mr.calls = []
    rp = mr.alloc(128)
    rr = _s32(mr.call(PSYMS['ne_cached_cover_get'], a0=mr.cstr(ru), a1=rp, a2=128, count=5_000_000))
    expect(rr == 1 and mr.read_cstr(rp) == rcpath and mr.fs.get(rcpath) == rdata
           and mr.thread is None and not mr.site.reqs,
           'an existing general 500 px cover is copied into ne-cache-art with no download')
    # and an existing cached cover seeds the general big cover without a download
    mr2 = api_m([jpeg])
    mr2.fs[rcpath] = rdata; mr2.present.add(rcpath)
    gp = mr2.alloc(128)
    rr2 = _s32(mr2.call(PSYMS['ne_cover_get'], a0=mr2.cstr(ru), a1=1, a2=gp, a3=128, count=5_000_000))
    expect(rr2 == 1 and mr2.read_cstr(gp) == rg and mr2.fs.get(rg) == rdata
           and mr2.thread is None and not mr2.site.reqs,
           'an existing cached cover is copied into the general 500 px cover with no download')
    expect(_s32(mr2.call(PSYMS['ne_cover_get'], a0=mr2.cstr(ru), a1=0, a2=mr2.alloc(128), a3=128, count=2_000_000)) == 0,
           'the 250 px thumbnail still downloads independently from a cached 500 px cover')

    # general cover trim leaves ne-cache-art intact
    tr = api_m([])
    td, tcd = '/mnt/mmc/.m1plus/ne-art', '/mnt/mmc/.m1plus/ne-cache-art'
    tr.listing[td] = [('old.jpg', 8)]
    tr.listing[tcd] = [(f'{h1:08x}.jpg', 8), (f'{h1:08x}.jpg.tmp', 8)]
    tr.db = {f'{td}/old.jpg': [1, 0, 40 << 20], f'{tcd}/{h1:08x}.jpg': [2, 0, 40 << 20], f'{tcd}/{h1:08x}.jpg.tmp': [1, 0, 1]}
    tr.call(PSYMS['ne_cover_trim'], count=10_000_000)
    expect([c[1] for c in tr.calls if c[0] == 'unlink'] == [f'{td}/old.jpg']
           and not any(c[0] == 'opendir' and c[1] == tcd for c in tr.calls),
           'ne_cover_trim only trims ne-art and leaves ne-cache-art intact')

    # cover stores scan once per boot and skip directory scans under the 32 MiB limit
    jpeg = {'rc': 0, 'code': 200, 'body': b'\xff\xd8\xff\xe0' + b'q' * 80, 'ctype': 'image/jpeg'}
    ms = api_m([jpeg, jpeg])
    ms.listing[td] = [('old.jpg', 8)]
    ms.db = {f'{td}/old.jpg': [1, 0, 1 << 20]}
    ps = [ms.alloc(128), ms.alloc(128)]
    for i in range(2):
        expect(_s32(ms.call(PSYMS['ne_cover_get'], a0=ms.cstr(f'https://p1.music.126.net/lazy{i}.jpg'), a1=0, a2=ps[i], a3=128, count=2_000_000)) == 0,
               f'cover {i} queued for the lazy trim test')
    ms.call(ms.thread[0], a0=ms.thread[1], count=1 << 30)
    scans = [c for c in ms.calls if c[0] == 'opendir' and c[1] == td]
    expect(len(scans) == 1 and all(ms.read_cstr(p) in ms.fs for p in ps),
           f'two stored covers under 32 MiB scan the cover directory only once ({len(scans)})')

    # more than 1024 tiny covers still trim to the scan cap instead of rescanning on every store
    many = api_m([])
    names = [f'{i:05x}-250.jpg' for i in range(1025)]
    many.listing[td] = [(nm, 8) for nm in names]
    many.db = {f'{td}/{nm}': [100 + i, 0, 1024] for i, nm in enumerate(names)}
    many.call(PSYMS['ne_cover_trim'], count=50_000_000)
    unlinked = [c[1] for c in many.calls if c[0] == 'unlink']
    expect(len(unlinked) == len(names) - 513 and len(many.listing[td]) == 513
           and len(many.listing[td]) <= 1024,
           f'over 1024 cover files under 32 MiB trims the oldest half to the scan cap ({len(unlinked)}, {len(many.listing[td])})')

    # leaving the page cancels queued general covers but keeps queued cached-song covers
    mq = api_m([jpeg])
    gurl, curl = 'https://p1.music.126.net/cancel-general.jpg', 'https://p1.music.126.net/cancel-cached.jpg'
    pg, pc = mq.alloc(128), mq.alloc(128)
    expect(_s32(mq.call(PSYMS['ne_cover_get'], a0=mq.cstr(gurl), a1=0, a2=pg, a3=128, count=2_000_000)) == 0
           and _s32(mq.call(PSYMS['ne_cached_cover_get'], a0=mq.cstr(curl), a1=pc, a2=128, count=2_000_000)) == 0,
           'a general cover and a cached cover are queued together')
    mq.call(PSYMS['ne_cover_cancel_queued'], count=2_000_000)
    mq.call(mq.thread[0], a0=mq.thread[1], count=1 << 30)
    expect(len(mq.site.reqs) == 1 and mq.site.reqs[0]['url'] == curl + '?param=500y500'
           and mq.read_cstr(pg) not in mq.fs and mq.read_cstr(pc) in mq.fs,
           'ne_cover_cancel_queued drops unstarted general covers and keeps cached covers')


def queue_tests(ctx):
    """Playback bridge (patch/neplay.c): guards, window/REC_ID strings, batching, filtering, cancellation, worker purity, cover mapping."""
    expect = ctx.expect
    specs = _specs([1000, 1001, 1002, 1003, 1004])

    # guards / kill switch / card / Wi-Fi
    m = play_m([]); rows = _rows_buf(m, specs)
    m.card_mounted = False
    expect(_s32(m.call(PSYMS['ne_play_start'], a0=rows, a1=len(specs), a2=0, a3=0, count=20_000_000)) == -1 and toasts(m) == ['msg_nottf']
           and m.played is None, 'no card refuses starting and says so')
    m.card_mounted = True; m.wifi = 0
    expect(_s32(m.call(PSYMS['ne_play_start'], a0=rows, a1=len(specs), a2=0, a3=0, count=20_000_000)) == -1 and toasts(m) == ['Connect to Wi-Fi first']
           and m.played is None, 'no Wi-Fi refuses starting and says so')
    m.wifi = 4; m.present.add('/mnt/mmc/m1plus-off')
    expect(_s32(m.call(PSYMS['ne_play_start'], a0=rows, a1=len(specs), a2=0, a3=0, count=20_000_000)) == -1 and m.played is None,
           'the kill switch refuses starting')
    m.present.discard('/mnt/mmc/m1plus-off')

    # start: rotation window (clicked row first, wrapping), worker does no stock calls, no Now Playing before UI step
    m = play_m([_url_answer([str(1000 + i) for i in range(5)], reverse=True, extra={'1003': {'size': 777, 'type': 'flac'}})])
    rows = _rows_buf(m, specs)
    r = _s32(m.call(PSYMS['ne_play_start'], a0=rows, a1=5, a2=3, a3=0, count=20_000_000))
    expect(r == 0 and m.played is None and m.thread is not None and any(c[0] == 'timer_add' and c[2] == 500 for c in m.calls),
           'ne_play_start queues preparation, starts the API worker and arms the 500 ms session timer')
    expect(m.call(PSYMS['ne_api_step'], count=200_000_000) == 1, 'the URL batch runs')
    bad_worker = [n for n in m.names() if n in ('_create_deque', '_deque_push_back', 'deque_at', 'deque_size', 'mclGetPlayPos', 'mclSetPlayPos', 'navigator_to_with_context', 'start_playqueue')]
    expect(not bad_worker and m.played is None, f'the worker calls no stock queue/player function and does not start Now Playing ({bad_worker})')
    m.call(PSYMS['ne_play_step'], a0=1000, count=80_000_000)
    expect(m.played is not None and len(m.played[0]) == 5 and m.played[1] == 0, f'Now Playing starts after the UI applies the prepared queue ({m.played and (len(m.played[0]), m.played[1])})')
    recs = m.played[0]
    expect(all(m.read_cstr(m.word(r + O['REC_PATH'])).endswith(f'/{(3 + i) % 5 + 1000}.flac') for i, r in enumerate(recs)),
           'the clicked row starts the queue and wraps around to fill the window')
    ids = [m.word(r) for r in recs]
    expect(all(0x60000000 <= x < 0x68000000 for x in ids) and len(set(ids)) == len(ids) and all(x > 1000 for x in ids),
           f'REC_IDs are positive high-range synthetic ids distinct from local and Subsonic ids ({ids})')
    expect(all(all(m.word(r + off) for off in range(4, 0x30, 4)) for r in recs), 'every stSongInfo string pointer (+4..+2c) is non-NULL')
    expect(all(m.read_cstr(m.word(r + O['REC_NAME'])).endswith('.flac') and m.read_cstr(m.word(r + O['REC_TITLE'])).startswith('Song ')
               and m.read_cstr(m.word(r + O['REC_ARTIST'])) == 'Artist' and m.read_cstr(m.word(r + O['REC_ALBUM'])) == 'Album'
               and m.word(r + O['REC_TYPE']) == 8 and m.word(r + O['REC_CLASS']) == 0 and m.word(r + O['REC_YEAR']) == 0
               and m.word(r + O['REC_TRACK']) == 0 and m.word(r + O['REC_DISC']) == 0 for r in recs),
           'record metadata is real (name with response extension, title/artist/album, type 8, class 0, zero numbers)')
    expect(m.call(PSYMS['ne_rec_ours'], a0=recs[0], count=1_000_000) == 1 and m.call(PSYMS['ne_rec_ours'], a0=0, count=1_000_000) == 0
           and m.call(PSYMS['ne_rec_ours'], a0=m.record(rid=5), count=1_000_000) == 0, 'ownership maps by REC_ID, never by path or a local id')
    expect(m.call(PSYMS['ne_rec_size'], a0=recs[0], count=1_000_000) == 777, 'the response size is kept for Now Playing Info')
    expect(m.call(PSYMS['ne_playing_ours'], count=1_000_000) == 0, 'ne_playing_ours reads the live PLAY_QUEUE, not m.played')
    m.play(recs, 0)
    expect(m.call(PSYMS['ne_playing_ours'], count=1_000_000) == 1, 'ne_playing_ours is 1 once the queue holds our record at pos')

    # cover mapping through the slot art URL
    m.site.answers = [{'rc': 0, 'code': 200, 'body': b'\xff\xd8\xff\xe0' + b'k' * 32, 'ctype': 'image/jpeg'}]
    pth = m.alloc(128)
    expect(_s32(m.call(PSYMS['ne_rec_thumb'], a0=recs[0], a1=pth, a2=128, count=2_000_000)) == 0 and m.read_cstr(pth).endswith('-250.jpg'),
           'ne_rec_thumb maps the slot art URL to the 250 cover')
    m.call(m.thread[0], a0=m.thread[1], count=1 << 30)
    expect(m.read_cstr(pth) in m.fs, 'the mapped cover worker saves the thumbnail')
    pth2 = m.alloc(128)
    expect(_s32(m.call(PSYMS['ne_rec_cover'], a0=recs[0], a1=pth2, a2=128, count=2_000_000)) == 0 and m.read_cstr(pth2).endswith('-500.jpg'),
           'ne_rec_cover maps to the big cover')

    # 32-id batching across two batches, alignment of out-of-order answers
    ids40 = list(range(3000, 3040))
    def ans40(req):
        return _url_answer(_url_ids(req), reverse=True)
    m40 = play_m([ans40])
    specs40 = _specs(ids40)
    rows40 = _rows_buf(m40, specs40)
    expect(_s32(m40.call(PSYMS['ne_play_start'], a0=rows40, a1=40, a2=0, a3=0, count=20_000_000)) == 0 and _prep_run(m40, 1000)
           and len(m40.played[0]) == 40 and len(m40.site.reqs) == 1
           and _url_ids(m40.site.reqs[0]) == [str(i) for i in ids40[:8]]
           and all(m40.read_cstr(m40.word(m40.played[0][i] + O['REC_PATH'])).endswith(f'/{ids40[i]}.flac') for i in range(8))
           and all(m40.read_cstr(m40.word(m40.played[0][i] + O['REC_PATH'])) == '' for i in range(8, 40)),
           'preparation prefetches only the first 8-row window and keeps later rows as pending queue entries')
    m40.play(m40.played[0], 0); m40.play_status = 2
    m40.site.reqs.clear(); m40.site.answers = [lambda req: _url_answer(_url_ids(req), host='soon.music.126.net')]
    m40.call(PSYMS['ne_play_step'], a0=3000, count=80_000_000)
    expect(m40.call(PSYMS['ne_api_step'], count=200_000_000) == 1
           and len(m40.site.reqs) == 1 and _url_ids(m40.site.reqs[0]) == [str(ids40[8])],
           f'the first playback refresh fills only the next in-window row ({m40.site.reqs and _url_ids(m40.site.reqs[0])})')
    m40.call(PSYMS['ne_play_step'], a0=3000, count=80_000_000)
    expect(m40.read_cstr(m40.word(m40.played[0][8] + O['REC_PATH'])) == f'https://soon.music.126.net/{ids40[8]}.flac'
           and m40.read_cstr(m40.word(m40.played[0][8] + O['REC_NAME'])) == 'Song 3008.flac',
           'the pending queue row gets its URL and the matching .flac record name')

    # trial/invalid filtering, skipped target fallback, all filtered toast
    bad = {'2002': {'freeTrialInfo': {'start': 0, 'end': 30}}, '2003': {'url': 'https://m7.music.126.net/bad|url.flac'}}
    mf = play_m([_url_answer(['2001', '2002', '2003', '2004'], extra=bad)])
    sf = _specs([2001, 2002, 2003, 2004]); rf = _rows_buf(mf, sf)
    expect(_s32(mf.call(PSYMS['ne_play_start'], a0=rf, a1=4, a2=0, a3=0, count=20_000_000)) == 0 and _prep_run(mf, 1000)
           and [mf.read_cstr(mf.word(r + O['REC_PATH'])).rsplit('/', 1)[1] for r in mf.played[0]] == ['2001.flac', '2004.flac']
           and mf.played[1] == 0, 'trial and invalid URLs are dropped before building stSongInfo')
    mf2 = play_m([_url_answer(['2001', '2002', '2003', '2004'], extra=bad)])
    rf2 = _rows_buf(mf2, sf)
    expect(_s32(mf2.call(PSYMS['ne_play_start'], a0=rf2, a1=4, a2=2, a3=0, count=20_000_000)) == 0 and _prep_run(mf2, 1000)
           and [mf2.read_cstr(mf2.word(r + O['REC_PATH'])).rsplit('/', 1)[1] for r in mf2.played[0]] == ['2004.flac', '2001.flac'] and mf2.played[1] == 0,
           'a filtered-out clicked target starts at the first playable row of the rotated window')
    ma = play_m([_url_answer(['2002'], [])])
    sa = _specs([2002]); ra = _rows_buf(ma, sa)
    expect(_s32(ma.call(PSYMS['ne_play_start'], a0=ra, a1=1, a2=0, a3=0, count=20_000_000)) == 0
           and ma.call(PSYMS['ne_api_step'], count=200_000_000) == 1, 'an unplayable-only start queues and runs')
    ma.call(PSYMS['ne_play_step'], a0=1000, count=80_000_000)
    expect(ma.played is None and toasts(ma) == ['Could not prepare stream queue'], f'all filtered: toast and no Now Playing jump ({toasts(ma)})')

    # cancel before result, and a new start replaces the old request
    mc = play_m([_url_answer(['1001', '1002'])])
    sc = _specs([1001, 1002]); rc = _rows_buf(mc, sc)
    expect(_s32(mc.call(PSYMS['ne_play_start'], a0=rc, a1=2, a2=0, a3=0, count=20_000_000)) == 0, 'prep starts before cancel')
    mc.call(PSYMS['ne_play_stop'], count=2_000_000)
    mc.call(PSYMS['ne_api_step'], count=200_000_000)
    mc.call(PSYMS['ne_play_step'], a0=1000, count=80_000_000)
    expect(mc.played is None, 'a stopped preparation does not start Now Playing when its result arrives')
    mn = play_m([_url_answer(['1001', '1002']), _url_answer(['1001', '1002'], host='new.music.126.net')])
    rn = _rows_buf(mn, sc)
    mn.call(PSYMS['ne_play_start'], a0=rn, a1=2, a2=0, a3=0, count=20_000_000)
    rn2 = _rows_buf(mn, sc)
    expect(_s32(mn.call(PSYMS['ne_play_start'], a0=rn2, a1=2, a2=0, a3=0, count=20_000_000)) == 0, 'a second start replaces the preparation')
    expect(_prep_run(mn, 1000) and mn.played is not None and all('new.music.126.net' in mn.read_cstr(mn.word(r + O['REC_PATH'])) for r in mn.played[0]),
           'only the newer start is used; the stale result is ignored')

    # Shuffle sets the flag before the stock load (target kept by the load's position)
    msh = play_m([_url_answer(['4001', '4002', '4003'])])
    ssh = _specs([4001, 4002, 4003]); rsh = _rows_buf(msh, ssh)
    expect(_s32(msh.call(PSYMS['ne_play_start'], a0=rsh, a1=3, a2=1, a3=1, count=20_000_000)) == 0 and _prep_run(msh, 1000)
           and msh.fs.get('/mnt/data/m1plus/playback-shuffle') == b'1\n' and msh.played[1] == 0
           and msh.read_cstr(msh.word(msh.played[0][0] + O['REC_PATH'])).endswith('/4002.flac'),
           'Shuffle marks the shuffle flag before pod_start_player with the clicked track at target index 0')
    mino = play_m([_url_answer(['4001', '4002'])])
    rino = _rows_buf(mino, _specs([4001, 4002]))
    mino.fs['/mnt/data/m1plus/playback-shuffle'] = b'1\n'
    expect(_s32(mino.call(PSYMS['ne_play_start'], a0=rino, a1=2, a2=0, a3=0, count=20_000_000)) == 0 and _prep_run(mino, 1000)
           and mino.fs.get('/mnt/data/m1plus/playback-shuffle') == b'0\n', 'Play clears the Shuffle flag before the stock load')


def refresh_tests(ctx):
    """URL keep-alive and queue edits: freshness/backoff/auth, nearest-first, max 4/tick, REC_ID replacement, removal and Hook 51."""
    expect = ctx.expect

    # fresh URLs: no request before 1.5 s or before the half-life; session starts at now=1000
    m, specs, recs = _session([1000, 1001, 1002], now=1000)
    m.site.reqs.clear(); m.site.answers = [lambda req: _url_answer(_url_ids(req), host='fresh.music.126.net')]
    m.call(PSYMS['ne_play_step'], a0=1100, count=80_000_000)
    m.call(PSYMS['ne_play_step'], a0=3000, count=80_000_000)
    expect(not m.site.reqs and m.call(PSYMS['ne_api_step'], count=20_000_000) == 0, 'fresh URLs are not requested again')
    # only the row whose expi half-life ended is refreshed
    m2, _, recs2 = _session([1100, 1101, 1102], extra={'1101': {'expi': 60}}, now=1000)
    m2.site.reqs.clear(); m2.site.answers = [lambda req: _url_answer(_url_ids(req), host='fresh.music.126.net')]
    m2.call(PSYMS['ne_play_step'], a0=31000, count=80_000_000)
    expect(m2.call(PSYMS['ne_api_step'], count=200_000_000) == 1 and len(m2.site.reqs) == 1 and _url_ids(m2.site.reqs[0]) == ['1101'],
           f'only the row past half its expi is refreshed ({m2.site.reqs and _url_ids(m2.site.reqs[0])})')
    m2.call(PSYMS['ne_play_step'], a0=31000, count=80_000_000)
    expect(m2.read_cstr(m2.word(recs2[1] + O['REC_PATH'])).endswith('fresh.music.126.net/1101.flac'), 'the refreshed URL replaces the row by REC_ID')

    # reorder + request + reorder again before applying: replacement follows live REC_ID
    m3, _, recs3 = _session([1200, 1201, 1202, 1203], now=1000)
    m3.play([recs3[0], recs3[2], recs3[3], recs3[1]], 0)
    m3.site.reqs.clear(); m3.site.answers = [lambda req: _url_answer(_url_ids(req), host='fresh.music.126.net')]
    m3.call(PSYMS['ne_play_step'], a0=700000, count=80_000_000)
    m3.call(PSYMS['ne_api_step'], count=200_000_000)
    expect(len(m3.site.reqs) == 1 and _url_ids(m3.site.reqs[0]) == ['1202', '1203', '1201'], 'refresh asks nearest-to-pos future rows first')
    # dark playback prefetches only the next two queue URLs
    md, _, _ = _session([1205, 1206, 1207, 1208, 1209], now=1000)
    md.screen(0); md.clock = 700000
    md.site.reqs.clear(); md.site.answers = [lambda req: _url_answer(_url_ids(req), host='fresh.music.126.net')]
    md.call(PSYMS['ne_play_step'], a0=700000, count=80_000_000)
    md.call(PSYMS['ne_api_step'], count=200_000_000)
    expect(len(md.site.reqs) == 1 and _url_ids(md.site.reqs[0]) == ['1206', '1207'],
           f'dark playback prefetches only the next two queue URLs ({md.site.reqs and _url_ids(md.site.reqs[0])})')
    m3.play([recs3[0], recs3[1], recs3[3], recs3[2]], 0)
    m3.call(PSYMS['ne_play_step'], a0=700000, count=80_000_000)
    expect(m3.read_cstr(m3.word(recs3[2] + O['REC_PATH'])) == 'https://fresh.music.126.net/1202.flac'
           and m3.read_cstr(m3.word(recs3[3] + O['REC_PATH'])) == 'https://fresh.music.126.net/1203.flac'
           and m3.read_cstr(m3.word(recs3[1] + O['REC_PATH'])) == 'https://fresh.music.126.net/1201.flac',
           'replaced paths go to the right records after a queue reorder')

    # at most 4 pending replacements per tick
    m4, _, recs4 = _session([1300, 1301, 1302, 1303, 1304, 1305], now=1000)
    m4.site.reqs.clear(); m4.site.answers = [lambda req: _url_answer(_url_ids(req), host='fresh.music.126.net')]
    m4.call(PSYMS['ne_play_step'], a0=700000, count=80_000_000)
    m4.call(PSYMS['ne_api_step'], count=200_000_000)
    m4.call(PSYMS['ne_play_step'], a0=700000, count=80_000_000)
    fresh_count = lambda mm, rr: sum('fresh.music.126.net' in mm.read_cstr(mm.word(r + O['REC_PATH'])) for r in rr)
    expect(fresh_count(m4, recs4) == 4, f'one tick applies at most 4 pending URLs ({fresh_count(m4, recs4)})')
    m4.call(PSYMS['ne_play_step'], a0=700500, count=80_000_000)
    expect(fresh_count(m4, recs4) == 5, 'the remaining pending URL applies on the next tick')

    # failure backoff 3 / 8 / 20 / 60 s
    mb, _, _ = _session([1400, 1401], now=1000)
    fail = {'rc': 0, 'code': 500, 'body': b''}
    mb.site.reqs.clear(); mb.site.answers = [fail] * 12
    t = 700000
    mb.call(PSYMS['ne_play_step'], a0=t, count=80_000_000)
    mb.call(PSYMS['ne_api_step'], count=200_000_000)
    expect(len(mb.site.reqs) == 1, 'first failing refresh request')
    mb.call(PSYMS['ne_play_step'], a0=t, count=80_000_000)
    last = t; issued = 1
    for wait in (3000, 8000, 20000, 60000):
        mb.call(PSYMS['ne_play_step'], a0=last + wait - 1, count=80_000_000)
        expect(len(mb.site.reqs) == issued, f'no refresh before the {wait} ms backoff')
        mb.call(PSYMS['ne_play_step'], a0=last + wait, count=80_000_000)
        expect(mb.call(PSYMS['ne_api_step'], count=200_000_000) == 1 and len(mb.site.reqs) == issued + 1, f'refresh retried after {wait} ms')
        issued += 1
        mb.call(PSYMS['ne_play_step'], a0=last + wait, count=80_000_000)
        last += wait

    # 301 stops the loop and notifies, no more requests
    ma, _, _ = _session([1500, 1501], now=1000)
    ma.site.reqs.clear(); ma.site.answers = [{'rc': 0, 'code': 200, 'body': b'{"code":301}'}]
    ta = 700000
    ma.call(PSYMS['ne_play_step'], a0=ta, count=80_000_000)
    ma.call(PSYMS['ne_api_step'], count=200_000_000)
    ma.call(PSYMS['ne_play_step'], a0=ta, count=80_000_000)
    expect(len(ma.site.reqs) == 1 and 'Could not sign in' in toasts(ma), f'a 301 stops refresh with a toast ({toasts(ma)})')
    for dt in (10_000, 60_000, 600_000):
        ma.call(PSYMS['ne_play_step'], a0=ta + dt, count=80_000_000)
        expect(ma.call(PSYMS['ne_api_step'], count=20_000_000) == 0 and len(ma.site.reqs) == 1, 'no request after a 301')

    # Wi-Fi loss suspends and backs off; restoring it resumes
    mw, _, _ = _session([1600, 1601], now=1000)
    mw.site.reqs.clear(); mw.site.answers = [lambda req: _url_answer(_url_ids(req))]; mw.wifi = -1
    tw = 700000
    mw.call(PSYMS['ne_play_step'], a0=tw, count=80_000_000)
    expect(not mw.site.reqs and mw.call(PSYMS['ne_api_step'], count=20_000_000) == 0, 'no API job is started without Wi-Fi')
    mw.wifi = 4
    mw.call(PSYMS['ne_play_step'], a0=tw + 2999, count=80_000_000)
    expect(not mw.site.reqs, 'the Wi-Fi failure backs off 3 s')
    mw.call(PSYMS['ne_play_step'], a0=tw + 3000, count=80_000_000)
    expect(mw.call(PSYMS['ne_api_step'], count=200_000_000) == 1 and len(mw.site.reqs) == 1, 'refresh resumes after Wi-Fi returns')

    # invalid refresh result removes a future row
    mr, _, recsr = _session([1700, 1701, 1702], now=1000)
    id0, id1, id2 = (mr.word(r) for r in recsr)
    mr.site.reqs.clear(); mr.site.answers = [lambda req: _url_answer(_url_ids(req), extra={'1701': {'url': 'https://m7.music.126.net/x|y.flac'}}, host='fresh.music.126.net')]
    mr.call(PSYMS['ne_play_step'], a0=700000, count=80_000_000)
    mr.call(PSYMS['ne_api_step'], count=200_000_000)
    mr.call(PSYMS['ne_play_step'], a0=700000, count=80_000_000)
    q = mr.deques[mr.word(pod.DATA['PLAY_QUEUE'][0])]
    qids = [mr.word(x) for x in q]
    expect(len(q) == 2 and qids == [id0, id2]
           and mr.read_cstr(mr.word(q[1] + O['REC_PATH'])).startswith('https://fresh.music.126.net/'),
           f'a future row whose refreshed URL is invalid is removed from the queue ({qids})')

    # pod_queue_replace_path / remove / id_at direct rules
    mq, _, recsq = _session([1800, 1801, 1802, 1803], now=1000)
    mq.play(recsq, 0)
    rid = lambda i: mq.word(recsq[i])
    expect(_s32(mq.call(PSYMS['pod_queue_id_at'], a0=2, count=1_000_000)) == rid(2)
           and mq.call(PSYMS['pod_queue_id_at'], a0=99, count=1_000_000) == 0, 'pod_queue_id_at reads the live queue id')
    oldp = mq.word(recsq[2] + O['REC_PATH']); oldtitle = mq.word(recsq[2] + O['REC_TITLE'])
    mq.setword(pod.DATA['MCL_PRELOAD'][0], 1); mq.setword(pod.DATA['MCL_PRELOAD_NEXT'][0], 1)
    expect(_s32(mq.call(PSYMS['pod_queue_replace_path'], a0=rid(2), a1=mq.cstr('https://new.example/1802.flac'), count=5_000_000)) == 0
           and mq.read_cstr(mq.word(recsq[2] + O['REC_PATH'])) == 'https://new.example/1802.flac'
           and mq.read_cstr(mq.word(recsq[2] + O['REC_TITLE'])) == 'Song 1802'
           and ('free', oldp) in mq.calls and ('free', oldtitle) in mq.calls
           and mq.word(pod.DATA['MCL_PRELOAD_NEXT'][0]) == 1, 'replace swaps the path only, frees the old strings and leaves a non-next preload alone')
    expect(_s32(mq.call(PSYMS['pod_queue_replace_path'], a0=rid(0), a1=mq.cstr('https://new.example/x.flac'), count=2_000_000)) == -1
           and _s32(mq.call(PSYMS['pod_queue_replace_path'], a0=999, a1=mq.cstr('https://new.example/x.flac'), count=2_000_000)) == -1
           and _s32(mq.call(PSYMS['pod_queue_replace_path'], a0=rid(1), a1=mq.cstr(''), count=2_000_000)) == -1,
           'replace refuses the playing row, a missing id and an empty path')
    mq.setword(pod.DATA['MCL_PRELOAD'][0], 1); mq.setword(pod.DATA['MCL_PRELOAD_NEXT'][0], 1)
    mq.calls = []
    expect(_s32(mq.call(PSYMS['pod_queue_replace_path'], a0=rid(1), a1=mq.cstr('https://new.example/1801.flac'), count=5_000_000)) == 0
           and mq.word(pod.DATA['MCL_PRELOAD_NEXT'][0]) == 0xffffffff and mq.word(pod.DATA['MCL_PRELOAD'][0]) == 0xffffffff
           and 'closegapless' in mq.names(), 'replacing pos+1 cancels the gapless preload and clears the preload target')
    mq.setword(pod.DATA['DMR_SERVERFLAG'][0], 1)
    expect(_s32(mq.call(PSYMS['pod_queue_replace_path'], a0=rid(2), a1=mq.cstr('https://new.example/y.flac'), count=2_000_000)) == -1, 'replace is refused while DLNA runs')
    mq.setword(pod.DATA['DMR_SERVERFLAG'][0], 0)
    mq.present.add('/mnt/mmc/m1plus-off')
    expect(_s32(mq.call(PSYMS['pod_queue_replace_path'], a0=rid(2), a1=mq.cstr('https://new.example/y.flac'), count=2_000_000)) == -1, 'replace is refused under the kill switch')
    mq.present.discard('/mnt/mmc/m1plus-off')
    # remove: pos/history/missing refused; a future row is removed; pos+1 cancels preload
    mq.play(recsq, 1)
    expect(_s32(mq.call(PSYMS['pod_queue_remove_netease'], a0=rid(0), count=5_000_000)) == -1
           and _s32(mq.call(PSYMS['pod_queue_remove_netease'], a0=rid(1), count=5_000_000)) == -1
           and _s32(mq.call(PSYMS['pod_queue_remove_netease'], a0=rid(3), count=5_000_000)) == 0
           and len(mq.deques[mq.word(pod.DATA['PLAY_QUEUE'][0])]) == 3, 'remove refuses pos and history, removes a future NetEase row')
    qh = mq.deques[mq.word(pod.DATA['PLAY_QUEUE'][0])]
    expect(recsq[0] in qh and recsq[1] in qh and recsq[2] in qh and recsq[3] not in qh, 'playing and history rows stay untouched')
    mq.setword(pod.DATA['MCL_PRELOAD'][0], 1); mq.setword(pod.DATA['MCL_PRELOAD_NEXT'][0], 2)
    expect(_s32(mq.call(PSYMS['pod_queue_remove_netease'], a0=rid(2), count=5_000_000)) == 0
           and mq.word(pod.DATA['MCL_PRELOAD_NEXT'][0]) == 0xffffffff and 'closegapless' in mq.names(),
           'removing pos+1 cancels preload and forgets the target')

    # Hook 51: fast paths, stale asynchronous refresh, recheck by REC_ID, queue page helper, 5 s timeout
    mh, _, recsh = _session([1900, 1901, 1902], now=1000)
    mh.play(recsh, 0); mh.clock = 1000
    expect(_s32(mh.call(PSYMS['ne_start_playqueue'], a0=1, count=5_000_000)) == 1 and ('start_playqueue', 1) in mh.calls,
           'a fresh NetEase row goes straight through the trampoline')
    mloc = mh.record(rid=5, path='/mnt/mmc/local.flac')
    mh.play([recsh[0], mloc], 0); mh.calls = []
    expect(_s32(mh.call(PSYMS['ne_start_playqueue'], a0=1, count=5_000_000)) == 1 and ('start_playqueue', 1) in mh.calls,
           'a non-NetEase row goes straight through the trampoline')
    mh.present.add('/mnt/mmc/m1plus-off'); mh.play(recsh, 0); mh.calls = []
    expect(_s32(mh.call(PSYMS['ne_start_playqueue'], a0=1, count=5_000_000)) == 1 and ('start_playqueue', 1) in mh.calls,
           'the kill switch falls back to stock')
    mh.present.discard('/mnt/mmc/m1plus-off')

    mh2, _, recsh2 = _session([1910, 1911, 1912], now=1000)
    mh2.play(recsh2, 0); mh2.clock = 700000
    mh2.site.reqs.clear(); mh2.site.answers = [lambda req: _url_answer(_url_ids(req), host='fresh.music.126.net')]
    mh2.watch[PSYMS['queuepage_netease_jump_complete']] = 'qp_jump_complete'
    expect(_s32(mh2.call(PSYMS['ne_start_playqueue'], a0=2, count=5_000_000)) == 1 and 'start_playqueue' not in mh2.names(),
           f'a stale NetEase row defers without calling stock ({mh2.names()})')
    mh2.call(PSYMS['ne_play_step'], a0=700000, count=80_000_000)
    mh2.call(PSYMS['ne_api_step'], count=200_000_000)
    expect(len(mh2.site.reqs) == 1 and _url_ids(mh2.site.reqs[0])[0] == '1912', f'Hook 51 asks for the target first ({mh2.site.reqs and _url_ids(mh2.site.reqs[0])})')
    mh2.play([recsh2[0], recsh2[2], recsh2[1]], 0)
    mh2.calls = []; mh2.call(PSYMS['ne_play_step'], a0=700000, count=80_000_000)
    expect(('start_playqueue', 1) in mh2.calls and any(c[0] == 'qp_jump_complete' for c in mh2.calls) and mh2.play_pos == 1,
           f'the deferred jump re-checks the live REC_ID index and refreshes the Queue page ({mh2.calls})')

    mh3, _, recsh3 = _session([1920, 1921, 1922], now=1000)
    mh3.play(recsh3, 0); mh3.clock = 700000
    mh3.site.reqs.clear(); mh3.site.answers = [lambda req: _url_answer(_url_ids(req), host='fresh.music.126.net')]
    expect(_s32(mh3.call(PSYMS['ne_start_playqueue'], a0=2, count=5_000_000)) == 1 and 'start_playqueue' not in mh3.names(), 'stale hook waits')
    mh3.call(PSYMS['ne_play_step'], a0=704999, count=80_000_000)
    expect('Try Again' not in toasts(mh3) and mh3.play_pos == 0, 'before 5 s the hook keeps waiting')
    mh3.call(PSYMS['ne_play_step'], a0=705000, count=80_000_000)
    expect(toasts(mh3) == ['Try Again'] and 'start_playqueue' not in mh3.names(), 'after 5 s Hook 51 gives up with a toast and the current song continues')

    # paused playback still refreshes a stale Hook 51 target (on-demand only)
    mp, _, recsp = _session([1930, 1931, 1932], now=1000)
    mp.play(recsp, 0); mp.play_status = 3; mp.clock = 700000
    mp.site.reqs.clear(); mp.site.answers = [lambda req: _url_answer(_url_ids(req), host='fresh.music.126.net')]
    expect(_s32(mp.call(PSYMS['ne_start_playqueue'], a0=2, count=5_000_000)) == 1, 'Hook 51 on a stale row while paused defers')
    mp.call(PSYMS['ne_play_step'], a0=700000, count=80_000_000)
    expect(mp.call(PSYMS['ne_api_step'], count=200_000_000) == 1 and len(mp.site.reqs) == 1
           and _url_ids(mp.site.reqs[0]) == ['1932'],
           'a paused Hook 51 refresh asks only for its target row')

    # Hook 51 skips an invalid/trial target immediately to the next playable row
    msk, _, recsk = _session([1940, 1941, 1942, 1943], extra={'1942': {'expi': 60}}, now=1000)
    msk.play(recsk, 0); msk.clock = 40000
    msk.site.reqs.clear()
    msk.site.answers = [lambda req: _url_answer(_url_ids(req), extra={'1942': {'url': 'https://m7.music.126.net/bad|flac'}}, host='fresh.music.126.net')]
    expect(_s32(msk.call(PSYMS['ne_start_playqueue'], a0=2, count=5_000_000)) == 1 and 'start_playqueue' not in msk.names(),
           'a stale Hook 51 target waits for its URL')
    msk.call(PSYMS['ne_play_step'], a0=40000, count=80_000_000)
    expect(msk.call(PSYMS['ne_api_step'], count=200_000_000) == 1, 'the invalid Hook 51 target URL request runs')
    msk.calls = []; msk.play_pos = 0
    msk.call(PSYMS['ne_play_step'], a0=40000, count=80_000_000)
    expect(toasts(msk) == [] and ('start_playqueue', 2) in msk.calls and msk.play_pos == 2
           and len(msk.deques[msk.word(pod.DATA['PLAY_QUEUE'][0])]) == 3,
           f'an invalid Hook 51 target is removed and playback jumps to the next row without a 5 s stall ({msk.calls})')


def lifecycle_tests(ctx):
    """Session lifetime: pause/stop keepalive, external queue/Radio/stop deactivate, prep steal, scrobble, likes, timer removal."""
    expect = ctx.expect

    # pause/stop keep the mapping, snapshot and timer alive but do not refresh future URLs
    m, specs, recs = _session([2000, 2001, 2002], now=1000)
    m.play_status = 3
    m.call(PSYMS['ne_play_step'], a0=2000, count=80_000_000)
    expect(m.call(PSYMS['ne_rec_ours'], a0=recs[1], count=1_000_000) == 1 and not any(c[0] == 'timer_remove' for c in m.calls),
           'paused playback keeps the session mapping and timer')
    m.site.reqs.clear(); m.site.answers = [lambda req: _url_answer(_url_ids(req))]
    m.call(PSYMS['ne_play_step'], a0=700000, count=80_000_000)
    expect(m.call(PSYMS['ne_api_step'], count=200_000_000) == 0 and not m.site.reqs,
           'paused playback does not refresh future URLs')
    m.play_status = 1
    m.call(PSYMS['ne_play_step'], a0=700500, count=80_000_000)
    expect(m.call(PSYMS['ne_api_step'], count=200_000_000) == 0 and not m.site.reqs
           and m.call(PSYMS['ne_rec_ours'], a0=recs[2], count=1_000_000) == 1 and not any(c[0] == 'timer_remove' for c in m.calls),
           'stopped playback keeps the session while its rows remain in the queue and refreshes nothing')
    m.play_status = 2
    m.call(PSYMS['ne_play_step'], a0=701000, count=80_000_000)
    expect(m.call(PSYMS['ne_api_step'], count=200_000_000) == 1 and len(m.site.reqs) == 1,
           'resuming playback refreshes future URLs again')
    m.call(PSYMS['ne_play_step'], a0=701500, count=80_000_000)

    # external queue replacement deactivates without writing the new queue
    loc = m.record(rid=5, path='/mnt/mmc/local.flac', title='Local')
    m.play([loc], 0); m.play_status = 2
    m.call(PSYMS['ne_play_step'], a0=702000, count=80_000_000)
    removed = any(c[0] == 'timer_remove' for c in m.calls)
    expect(m.call(PSYMS['ne_rec_ours'], a0=recs[0], count=1_000_000) == 0 and m.call(PSYMS['ne_playing_ours'], count=1_000_000) == 0
           and removed
           and m.read_cstr(m.word(loc + O['REC_PATH'])) == '/mnt/mmc/local.flac', 'an external queue ends the session and the timer, leaving the queue alone')
    m.calls = []; m.call(PSYMS['ne_play_step'], a0=703000, count=80_000_000)
    expect(not any(c[0] == 'timer_add' for c in m.calls), 'the deactivated session stays quiet')

    # all our rows deleted (even leaving the queue empty) ends it
    md, _, recsd = _session([2100, 2101], now=1000)
    md.call(PSYMS['ne_play_step'], a0=1500, count=80_000_000)
    md.play([], 0)
    md.call(PSYMS['ne_play_step'], a0=1600, count=80_000_000)
    removed = any(c[0] == 'timer_remove' for c in md.calls)
    expect(md.call(PSYMS['ne_rec_ours'], a0=recsd[0], count=1_000_000) == 0 and removed,
           'an emptied queue ends the session')

    # Radio start ends the session even while the old PLAY_QUEUE still holds our rows
    mr, _, recsr = _session([2200, 2201], now=1000)
    mr.play(recsr, 0); mr.radio = 1
    mr.call(PSYMS['ne_play_step'], a0=1500, count=80_000_000)
    removed = any(c[0] == 'timer_remove' for c in mr.calls); left = len(mr.deques[mr.word(pod.DATA['PLAY_QUEUE'][0])])
    expect(mr.call(PSYMS['ne_rec_ours'], a0=recsr[0], count=1_000_000) == 0 and removed and left == 2,
           'Radio start deactivates the session without touching the old queue')

    # explicit stop clears and removes the timer; queue untouched
    ms, _, recss = _session([2300, 2301], now=1000)
    # session timer slows when paused or dark and returns to 500 ms for playing or Hook 51
    mt, _, _ = _session([2700], now=1000)
    mt.calls = []; mt.call(PSYMS['ne_play_step'], a0=1000, count=80_000_000)
    expect(any(c[0] == 'timer_modify' and c[2] == 500 for c in mt.calls) and mt.timers[-1][1] == 500,
           'the active session timer uses 500 ms while playing')
    mt.play_status = 3; mt.calls = []
    mt.call(PSYMS['ne_play_step'], a0=2000, count=80_000_000)
    expect(any(c[0] == 'timer_modify' and c[2] == 1000 for c in mt.calls), 'a paused session slows its timer to 1 s')
    mt.play_status = 2; mt.calls = []
    mt.call(PSYMS['ne_play_step'], a0=2500, count=80_000_000)
    expect(any(c[0] == 'timer_modify' and c[2] == 500 for c in mt.calls), 'resuming playback restores the 500 ms timer')
    mt.screen(0); mt.calls = []
    mt.call(PSYMS['ne_play_step'], a0=3000, count=80_000_000)
    expect(any(c[0] == 'timer_modify' and c[2] == 5000 for c in mt.calls), 'a dark screen slows the session timer to 5 s')
    mt.clock = 700000; mt.calls = []
    expect(_s32(mt.call(PSYMS['ne_start_playqueue'], a0=0, count=5_000_000)) == 1
           and any(c[0] == 'timer_modify' and c[2] == 500 for c in mt.calls),
           'a Hook 51 wait restores the 500 ms timer even on a dark paused session')
    mt.call(PSYMS['ne_play_stop'], count=2_000_000)

    ms.play(recss, 0); g0 = ms.call(PSYMS['ne_play_gen'], count=1_000_000)
    ms.call(PSYMS['ne_play_stop'], count=2_000_000)
    removed = any(c[0] == 'timer_remove' for c in ms.calls)
    expect(ms.call(PSYMS['ne_rec_ours'], a0=recss[0], count=1_000_000) == 0 and ms.call(PSYMS['ne_play_gen'], count=1_000_000) != g0
           and removed
           and ms.read_cstr(ms.word(recss[1] + O['REC_PATH'])).startswith('https://m7.music.126.net/'), 'explicit stop drops the session, timer and generation, not the queue')

    # another source starting during preparation discards the pending start
    mp = play_m([_url_answer(['2400', '2401'])])
    sp = _specs([2400, 2401]); rp = _rows_buf(mp, sp)
    mp.play([mp.record(rid=7, path='/mnt/mmc/a.flac')], 0)
    expect(_s32(mp.call(PSYMS['ne_play_start'], a0=rp, a1=2, a2=0, a3=0, count=20_000_000)) == 0, 'prep starts while local music plays')
    mp.play([mp.record(rid=8, path='/mnt/mmc/b.flac')], 0); mp.play_status = 2
    mp.call(PSYMS['ne_api_step'], count=200_000_000)
    mp.call(PSYMS['ne_play_step'], a0=1000, count=80_000_000)
    expect(mp.played is None and not toasts(mp) and any(c[0] == 'timer_remove' for c in mp.calls),
           'a source started during preparation wins; the pending NetEase start is dropped silently')

    # scrobble after 30 s continuously playing, once per song; drained silently
    mc, _, recsc = _session([2500, 2501], now=1000)
    mc.skip_scrobble = False
    mc.play(recsc, 0); mc.play_status = 2
    mc.site.reqs.clear(); mc.site.answers = [{'rc': 0, 'code': 200, 'body': b'{"code":200}'}]
    mc.call(PSYMS['ne_play_step'], a0=1000, count=80_000_000)
    mc.call(PSYMS['ne_play_step'], a0=30999, count=80_000_000)
    expect(mc.call(PSYMS['ne_api_step'], count=20_000_000) == 0, 'nothing is scrobbled before 30 s')
    mc.call(PSYMS['ne_play_step'], a0=31000, count=80_000_000)
    expect(mc.call(PSYMS['ne_api_step'], count=100_000_000) == 1 and len(mc.site.reqs) == 2
           and all(q['url'].endswith('/api/feedback/weblog') for q in mc.site.reqs)
           and all(str(json.loads(form_dict(q)['logs'])[0]['json']['id']) == '2500' for q in mc.site.reqs),
           '30 s of continuous playing queues startplay then play for the current song')
    mc.call(PSYMS['ne_play_step'], a0=61000, count=80_000_000)
    expect(mc.call(PSYMS['ne_api_step'], count=20_000_000) == 0, 'the same song is reported once')
    mc.play(recsc, 1)
    mc.call(PSYMS['ne_play_step'], a0=61000, count=80_000_000)
    mc.call(PSYMS['ne_play_step'], a0=91000, count=80_000_000)
    expect(mc.call(PSYMS['ne_api_step'], count=100_000_000) == 1 and len(mc.site.reqs) == 4
           and all(str(json.loads(form_dict(q)['logs'])[0]['json']['id']) == '2501' for q in mc.site.reqs[2:]),
           'switching songs accumulates and scrobbles the new song')
    # pause breaks the continuous play timer
    mc.play(recsc, 0); mc.play_status = 3
    mc.call(PSYMS['ne_play_step'], a0=95000, count=80_000_000)
    mc.play_status = 2
    mc.call(PSYMS['ne_play_step'], a0=96000, count=80_000_000)
    mc.call(PSYMS['ne_play_step'], a0=125000, count=80_000_000)
    expect(mc.call(PSYMS['ne_api_step'], count=20_000_000) == 0, 'a pause resets the accumulated play time')

    # likes: optimistic, result consumed, rollback + toast on failure, immediate guard failure
    ml, _, recsl = _session([2600, 2601], now=1000)
    ml.play(recsl, 0)
    ml.site.reqs.clear(); ml.site.answers = [{'rc': 0, 'code': 200, 'body': b'{"code":200}'}]
    expect(_s32(ml.call(PSYMS['ne_like_toggle'], a0=recsl[0], count=5_000_000)) == 1 and ml.call(PSYMS['ne_rec_liked'], a0=recsl[0], count=1_000_000) == 1,
           'like toggles optimistically to liked')
    expect(ml.call(PSYMS['ne_api_step'], count=100_000_000) == 1 and len(ml.site.reqs) == 1
           and ml.site.reqs[0]['url'].endswith('/api/radio/like') and form_dict(ml.site.reqs[0]).get('like') == 'true', 'the like request carries like=true')
    ml.call(PSYMS['ne_play_step'], a0=2000, count=80_000_000)
    expect(ml.call(PSYMS['ne_rec_liked'], a0=recsl[0], count=1_000_000) == 1, 'successful like stays')
    ml.site.answers = [{'rc': 0, 'code': 500, 'body': b''}]
    expect(_s32(ml.call(PSYMS['ne_like_toggle'], a0=recsl[0], count=5_000_000)) == 0, 'unlike is optimistic')
    ml.call(PSYMS['ne_api_step'], count=100_000_000)
    ml.call(PSYMS['ne_play_step'], a0=2500, count=80_000_000)
    failed_toasts = toasts(ml)
    expect(ml.call(PSYMS['ne_rec_liked'], a0=recsl[0], count=1_000_000) == 1 and failed_toasts == ['Try Again'],
           'a failed unlike rolls back to liked and toasts')
    ml.wifi = 0
    expect(_s32(ml.call(PSYMS['ne_like_toggle'], a0=recsl[0], count=5_000_000)) == -1 and toasts(ml) == ['Try Again'], 'a guard failure refuses and toasts')
    ml.wifi = 4
    expect(_s32(ml.call(PSYMS['ne_like_toggle'], a0=ml.record(rid=5), count=5_000_000)) == -1, 'a non-NetEase record cannot be liked')



def _page_route(state=None):
    """A scripted NetEase server for the browse UI tests."""
    state = state if state is not None else {}
    def ans(req):
        url = req['url']
        form = form_dict(req)
        if url.endswith('/api/radio/like'):
            if state.get('like_fail'):
                return {'rc': 0, 'code': 500, 'body': b''}
            return _body({'code': 200})
        if url.endswith('/api/song/like/get'):
            return _body({'code': 200, 'ids': state.get('likes', [])})
        if url.endswith('/api/nuser/account/get'):
            return _profile()
        if url.endswith('/api/personalized/playlist'):
            return _body({'code': 200, 'result': [{'id': 10, 'name': 'Daily 推荐', 'copywriter': '编辑', 'trackCount': 12, 'picUrl': 'https://p1.music.126.net/p1'},
                                                  {'id': 11, 'name': 'Second List', 'trackCount': 7, 'picUrl': 'https://p1.music.126.net/p2'}]})
        if url.endswith('/api/v3/discovery/recommend/songs'):
            return _body({'code': 200, 'data': {'dailySongs': [json.loads(SONG_A), json.loads(SONG_B)]}})
        if url.endswith('/api/user/playlist'):
            return _body({'code': 200, 'playlist': [{'id': 1, 'name': 'Created 2', 'userId': 42, 'subscribed': False, 'specialType': 0, 'trackCount': 3, 'picUrl': 'https://p1.music.126.net/c'},
                                                    {'id': 9, 'name': 'Liked', 'userId': 42, 'subscribed': False, 'specialType': 5, 'trackCount': 69, 'picUrl': 'https://p1.music.126.net/l'},
                                                    {'id': 10, 'name': 'Fav', 'userId': 7, 'subscribed': True, 'specialType': 100, 'trackCount': 5, 'picUrl': 'https://p1.music.126.net/s'}]})
        if url.endswith('/api/v6/playlist/detail'):
            pid = str(form.get('id', ''))
            if pid == '100':
                return _body({'code': 200, 'playlist': {'trackCount': 1005, 'trackIds': [], 'tracks': [json.loads(SONG_A)]}})
            return _body({'code': 200, 'playlist': {'trackCount': 2, 'trackIds': [], 'tracks': [json.loads(SONG_A), json.loads(SONG_B)]}})
        if url.endswith('/api/play-record/song/list'):
            return _body({'code': 200, 'data': {'list': [{'data': json.loads(SONG_A)}, {'data': json.loads(SONG_A)}, {'data': json.loads(SONG_C)}]}})
        if url.endswith('/api/album/sublist'):
            return _body({'code': 200, 'data': [{'id': 77, 'name': 'Album X', 'artist': {'name': 'Artist X'}, 'picUrl': 'https://p1.music.126.net/a'}]})
        if '/api/v1/album/' in url:
            return _body({'code': 200, 'album': {'id': 77}, 'songs': [json.loads(SONG_A), json.loads(SONG_B)]})
        if url.endswith('/api/djradio/get/subed'):
            return _body({'code': 200, 'djRadios': [{'id': 88, 'name': 'Podcast X', 'dj': {'nickname': 'DJ X'}, 'picUrl': 'https://p1.music.126.net/pod'}]})
        if url.endswith('/api/djradio/hot/v1'):
            return _body({'code': 200, 'djRadios': [{'id': 89, 'name': 'Hot Pod', 'dj': {'nickname': 'Hot DJ'}, 'picUrl': 'https://p1.music.126.net/hot'}]})
        if url.endswith('/api/dj/program/byradio'):
            return _body({'code': 200, 'programs': [{'name': 'Ep 1', 'mainTrackId': 1001, 'duration': 180000, 'coverUrl': 'https://p1.music.126.net/ep/1', 'radio': {'name': 'Podcast X', 'picUrl': 'https://p1.music.126.net/r/x'}, 'dj': {'nickname': 'DJ X'}},
                                                    {'name': 'Ep 2', 'mainSong': {'id': 1002}, 'duration': 90000, 'radio': {'name': 'Podcast Y', 'picUrl': 'https://p1.music.126.net/r/y'}}]})
        return _body({'code': 200})
    return ans


CHART_ROWS = [
    {'id': 3778678, 'name': '热歌榜', 'updateFrequency': '每天更新', 'coverImgUrl': 'https://p1.music.126.net/hot'},
    {'id': 100, 'name': '民谣榜', 'updateFrequency': '每周更新', 'coverImgUrl': 'https://p1.music.126.net/folk'},
    {'id': 19723756, 'name': '飙升榜', 'updateFrequency': '每天更新', 'coverImgUrl': 'https://p1.music.126.net/up'},
    {'id': 101, 'name': '说唱榜', 'coverImgUrl': 'https://p1.music.126.net/rap'},
    {'id': 2884035, 'name': '原创榜', 'updateFrequency': '每周更新', 'coverImgUrl': 'https://p1.music.126.net/orig'},
    {'id': 200, 'name': '电音榜', 'updateFrequency': '每月更新', 'coverImgUrl': 'https://p1.music.126.net/elec'},
    {'id': 3779629, 'name': '新歌榜', 'updateFrequency': '每天更新', 'coverImgUrl': 'https://p1.music.126.net/new'},
]
OFFICIAL_CHART_NAMES = ('飙升榜', '新歌榜', '原创榜', '热歌榜')
OTHER_CHART_NAMES = ('民谣榜', '说唱榜', '电音榜')


def _charts_route(state=None):
    """The browse route plus /api/toplist with scrambleable chart fixtures and error overrides."""
    state = state if state is not None else {}
    base = _page_route(state)

    def ans(req):
        if req['url'].endswith('/api/toplist'):
            state['toplist_requests'] = state.get('toplist_requests', 0) + 1
            if 'toplist_answer' in state:
                v = state['toplist_answer']
                return v(req) if callable(v) else v
            charts = state.get('charts', CHART_ROWS)
            return _body({'code': 200, 'list': charts, 'artistToplist': {'id': 9, 'name': '云音乐歌手榜'}})
        return base(req)
    return ans


def _open_logged(answers=None):
    ans = answers if answers is not None else _page_route()
    m = page_m([ans] if callable(ans) else ans, logged=True)
    assert page_open(m) == 0
    assert m.call(PSYMS['ne_api_step'], count=200_000_000) == 1
    page_tick(m)
    _drain_likes(m)
    return m


def favorites_ui_tests(ctx):
    """NetEase liked stars on song rows (patch/nepage.c): Daily Recommendations, Like/rollback, Cached Songs, search, long/badge titles."""
    expect = ctx.expect
    FS, GAP, ROOM, DOWN = (O[k] for k in ('FS_STAR', 'FS_STAR_GAP', 'FS_STAR_ROOM', 'FS_STAR_DY'))
    width = lambda text: sum(16 if ord(c) >= 0x2e80 or c == '…' else 8 for c in text)
    cut = lambda text, room: text if width(text) <= room else next(text[:k] + '…' for k in range(len(text), -1, -1) if width(text[:k] + '…') <= room)

    def rows(m):
        texts, styles, blits, _ = page_paint(m)
        stars = [b for b in blits if tuple(b[2][2:]) == (FS, FS) and tuple(b[1]) == (0, 0, FS, FS)]
        out = {}
        for (t, rc), st in zip(texts, styles):
            if st != 'label_row_title': continue
            mine = [b for b in stars if rc[1] <= b[2][1] < rc[1] + rc[3] and b[2][0] >= rc[0]]
            out[t] = (rc, mine)
        return out, stars, texts

    def star_at(rc, title):
        return (rc[0] + width(title) + GAP, rc[1] + O['LIST_TITLE_H'] // 2 - FS // 2 + DOWN, FS, FS)

    def open_daily(state):
        m = _open_logged(_page_route(state))
        _install_star(m)
        page_tap(m, text_y(m, 'Recommendations'))
        page_tap(m, text_y(m, 'Daily Recommendations'))
        expect(m.call(PSYMS['ne_api_step'], count=200_000_000) == 1, 'the daily recommendations request runs')
        page_tick(m)
        return m

    # Daily Recommendations: the liked Song A has a 10 px star and gives up 16 px of its title room; Song B none
    m = open_daily({'likes': ['1001']})
    got, stars, texts = rows(m)
    a, b = got.get('Song A'), got.get('Song B')
    expect(a and b and len(a[1]) == 1 and not b[1] and len(stars) == 1,
           f'a liked Song A row has one star, unliked Song B none ({a}, {b}, stars={len(stars)})')
    base = b[0][2]                  # the unliked Song B row's whole title room
    room_a = base - (30 + 42 + 4)   # VIP + TRIAL badges and the 4 px gap
    expect(b[0][2] == base and a[0][2] == room_a - ROOM and a[0][2] + ROOM == room_a,
           f'the liked title rect is {ROOM} px narrower than its unliked room ({a[0]}, {b[0]}, base {base})')
    expect(tuple(a[1][0][2]) == star_at(a[0], 'Song A'), f'the star follows the drawn title ({a[1][0][2]}, want {star_at(a[0], "Song A")})')

    # Like Song B from its row sheet: both rows then have stars
    page_tap(m, text_y(m, 'Song B'), x=300)
    page_click(m, 'rm_item1')
    expect(m.call(PSYMS['ne_api_step'], count=200_000_000) == 1, 'the like request runs')
    page_tick(m)
    got, stars, texts = rows(m)
    a, b = got.get('Song A'), got.get('Song B')
    expect(a and b and len(a[1]) == 1 and len(b[1]) == 1 and len(stars) == 2
           and b[0][2] == base - ROOM and tuple(b[1][0][2]) == star_at(b[0], 'Song B'),
           f'after liking Song B both rows have stars and Song B is {ROOM} px narrower ({a}, {b}, stars={len(stars)})')

    # a failing Like rolls the optimistic star back
    m = open_daily({'likes': ['1001'], 'like_fail': True})
    page_tap(m, text_y(m, 'Song B'), x=300)
    page_click(m, 'rm_item1')
    expect(m.call(PSYMS['ne_api_step'], count=200_000_000) == 1, 'the failing like request runs')
    page_tick(m)
    tt = toasts(m)
    got, stars, texts = rows(m)
    b = got.get('Song B')
    expect(b and not b[1] and b[0][2] == base and 'Try Again' in tt,
           f'a failed like rolls the star back and toasts ({b}, {tt}, stars={len(stars)})')

    # Cached Songs: a cached liked song row shows the star
    m = page_m([_page_route({'likes': ['7501']})], logged=True)
    _cache_file(m, '7501', 'flac', b'fLaC' + b'c' * 40)
    _cache_index(m, [{'id': '7501', 'title': 'Offline Cover', 'sub': 'Artist', 'album': 'Album',
                      'art': 'https://p1.music.126.net/ui-cached-cover', 'size': 44, 'dur': 1000, 'last': 1, 'saved': 1}])
    _install_star(m)
    expect(page_open(m) == 0 and m.call(PSYMS['ne_api_step'], count=200_000_000) == 1, 'the logged page opens')
    page_tick(m)
    expect(m.call(PSYMS['ne_api_step'], count=200_000_000) == 1, 'the likes fetch runs')
    page_tick(m)
    page_tap(m, text_y(m, 'Cached Songs'))
    page_tap(m, text_y(m, 'Artist'))
    page_tap(m, text_y(m, 'Album'))
    got, stars, texts = rows(m)
    row = got.get('Offline Cover')
    expect(row and len(row[1]) == 1, f'a cached liked song row shows the star ({got})')

    # search Songs results: the liked song row shows the star
    state = {'likes': ['8801']}
    base_route = _page_route(state)
    def search_route(req):
        if req['url'].endswith('/api/search/get'):
            return _body({'code': 200, 'result': {'songs': [
                {'id': 8801, 'name': 'Liked Hit', 'ar': [{'name': 'Artist'}], 'al': {'name': 'Album', 'picUrl': 'https://p1.music.126.net/s'}, 'dt': 1000, 'fee': 0},
                {'id': 8802, 'name': 'Plain Hit', 'ar': [{'name': 'Artist'}], 'al': {'name': 'Other', 'picUrl': 'https://p1.music.126.net/o'}, 'dt': 1000, 'fee': 0}],
                'hasMore': False}})
        return base_route(req)
    m = page_m(search_route, logged=True)
    _install_star(m)
    expect(page_open(m) == 0 and m.call(PSYMS['ne_api_step'], count=200_000_000) == 1, 'the logged page opens for search')
    page_tick(m)
    expect(m.call(PSYMS['ne_api_step'], count=200_000_000) == 1, 'the likes fetch runs for search')
    page_tick(m)
    m.traps[PSYMS['keyboard_open']] = 'kb'; m.handlers[PSYMS['keyboard_open']] = 'kb_trap'; m.trap_log = []
    page_tap(m, text_y(m, 'Search'))
    kb = m.trap_log[-1]
    m.call(kb[4], a0=m.cstr('liked'), count=80_000_000)
    sx, sy, sw, sh = next(r for t, r in page_paint(m)[0] if t == 'Songs' and r[3] == 26)
    page_tap(m, sy + sh // 2, x=sx + sw // 2)
    expect(m.call(PSYMS['ne_api_step'], count=200_000_000) == 1, 'the search request runs')
    page_tick(m)
    got, stars, texts = rows(m)
    expect(got.get('Liked Hit') and len(got['Liked Hit'][1]) == 1 and got.get('Plain Hit') and not got['Plain Hit'][1],
           f'a liked search Songs result has the star and an unliked one none ({got})')

    # long UTF-8 title with VIP/TRIAL badges and the ... zone: cut to the smaller room, the star after it and left of the badges/zone
    long_name = '长标题' + 'x' * 30
    base_route = _page_route({'likes': ['1001']})
    def long_route(req):
        if req['url'].endswith('/api/v3/discovery/recommend/songs'):
            return _body({'code': 200, 'data': {'dailySongs': [
                {'id': 1001, 'name': long_name, 'ar': [{'name': 'Artist'}], 'al': {'name': 'Album', 'picUrl': 'https://p1.music.126.net/a'},
                 'dt': 1000, 'fee': 1, 'freeTrialInfo': {'start': 0, 'end': 30}},
                {'id': 1002, 'name': 'Plain', 'ar': [{'name': 'Solo'}], 'al': {'name': 'Album', 'picUrl': 'https://p1.music.126.net/b'},
                 'dt': 1000, 'fee': 0}]}})
        return base_route(req)
    m = _open_logged(long_route)
    _install_star(m)
    page_tap(m, text_y(m, 'Recommendations'))
    page_tap(m, text_y(m, 'Daily Recommendations'))
    expect(m.call(PSYMS['ne_api_step'], count=200_000_000) == 1, 'the daily recommendations request runs')
    page_tick(m)
    got, stars, texts = rows(m)
    labels = [t for t, _ in texts]
    expect('VIP' in labels and 'TRIAL' in labels, f'the long row keeps its VIP and TRIAL badges ({labels})')
    plain = got.get('Plain')
    base_plain = plain[0][2] if plain else 0
    room_long = base_plain - (30 + 42 + 4)
    title = cut(long_name, room_long - ROOM)
    row = got.get(title)
    expect(row and plain and len(row[1]) == 1 and not plain[1] and row[0][2] == room_long - ROOM and plain[0][2] == base_plain
           and title.endswith('…'),
           f'the long liked title is cut to {room_long - ROOM} px with the star after it; the plain row keeps {base_plain} px ({got})')
    vip_x = next((rc[0] for t, rc in texts if t == 'VIP'), O['RM_MORE_RIGHT'])
    st = row[1][0][2]
    expect(tuple(st) == star_at(row[0], title) and st[0] + st[2] <= vip_x
           and st[0] >= row[0][0] + width(title) + GAP,
           f'the star is after the cut title and left of the badges and ... zone ({st}, badges at {vip_x})')

    # My Music -> Favorites: resolve the liked playlist from /api/user/playlist page 0, then load its tracks; no row stars on Favorites
    state = {'likes': ['1001']}
    m = _open_logged(_page_route(state))
    _install_star(m)
    page_tap(m, text_y(m, 'My Music'))
    labels = [t for t in paint_text(m) if t in ('Favorites', 'Recently Played', 'Created Playlists', 'Subscribed Playlists', 'Albums')]
    expect(labels == ['Favorites', 'Recently Played', 'Created Playlists', 'Subscribed Playlists', 'Albums'],
           f'My Music lists Favorites first with its four existing rows ({labels})')
    page_tap(m, text_y(m, 'Favorites'))
    expect(m.props.get((m.widgets['label_status'], 'visible')) == 1 and m.wtext.get(m.widgets['label_status']) == 'Loading…'
           and m.props.get((m.widgets['ne_spin'], 'visible')) == 1, 'Favorites shows loading while resolving the liked playlist')
    expect(m.call(PSYMS['ne_api_step'], count=200_000_000) == 1, 'the Favorites resolution request runs')
    req = m.site.reqs[-1]
    expect(req['url'].endswith('/api/user/playlist') and form_dict(req) == {'uid': '42', 'limit': '50', 'offset': '0'},
           f'Favorites resolves the liked playlist from page 0 of /api/user/playlist ({req["form"]})')
    page_tick(m)
    expect(m.call(PSYMS['ne_api_step'], count=200_000_000) == 1, 'the resolved playlist tracks request runs')
    detail = m.site.reqs[-1]
    expect(detail['url'].endswith('/api/v6/playlist/detail') and form_dict(detail).get('id') == '9',
           f'the flagged liked playlist id opens the usual playlist tracks flow ({detail["url"]}, {detail["form"]})')
    page_tick(m)
    texts = paint_text(m)
    expect('Song A' in texts and 'Song B' in texts
           and m.wtext.get(m.widgets['label_title']) == 'Favorites' and m.wtext.get(m.widgets['nemusic_title']) == 'Favorites',
           f'Favorites paints the liked playlist tracks under the Favorites title ({texts})')
    _, _, blits, _ = page_paint(m)
    expect(not [b for b in blits if b[2][2:] == (FS, FS)], 'the Favorites list itself paints no row star blits')

    # unliking a song in Favorites removes it once the like request succeeds; a failed unlike keeps it
    m = _open_logged(_page_route({'likes': ['1001', '1002']}))
    page_tap(m, text_y(m, 'My Music'))
    page_tap(m, text_y(m, 'Favorites'))
    expect(m.call(PSYMS['ne_api_step'], count=200_000_000) == 1, 'the Favorites resolution runs')
    page_tick(m)
    expect(m.call(PSYMS['ne_api_step'], count=200_000_000) == 1, 'the liked playlist tracks load')
    page_tick(m)
    expect('Song A' in paint_text(m) and 'Song B' in paint_text(m), 'both liked tracks start in Favorites')
    page_tap(m, text_y(m, 'Song A'), x=300)
    expect(m.wtext.get(m.widgets['rm_label1']) == 'Unlike', 'the Favorites track sheet offers Unlike')
    page_click(m, 'rm_item1')
    expect(m.call(PSYMS['ne_api_step'], count=200_000_000) == 1, 'the unlike request runs')
    page_tick(m)
    texts = paint_text(m)
    expect('Song A' not in texts and 'Song B' in texts,
           f'unliking a song in Favorites removes the row without a manual refresh ({texts})')
    # closing and reopening Favorites from the cached playlist list still hides the unliked row
    page_click(m, 'btn_return')
    page_tap(m, text_y(m, 'Favorites'))
    page_tick(m)
    texts = paint_text(m)
    expect('Song A' not in texts and 'Song B' in texts,
           f'reopening Favorites from cache keeps the unliked row pruned ({texts})')

    m = _open_logged(_page_route({'likes': ['1001', '1002'], 'like_fail': True}))
    page_tap(m, text_y(m, 'My Music'))
    page_tap(m, text_y(m, 'Favorites'))
    expect(m.call(PSYMS['ne_api_step'], count=200_000_000) == 1, 'the failing-unlike Favorites resolution runs')
    page_tick(m)
    expect(m.call(PSYMS['ne_api_step'], count=200_000_000) == 1, 'the failing-unlike playlist tracks load')
    page_tick(m)
    page_tap(m, text_y(m, 'Song A'), x=300)
    page_click(m, 'rm_item1')
    expect(m.call(PSYMS['ne_api_step'], count=200_000_000) == 1, 'the failing unlike request runs')
    page_tick(m)
    tt = toasts(m)
    texts = paint_text(m)
    expect('Song A' in texts and 'Song B' in texts and 'Try Again' in tt,
           f'a failed unlike keeps the Favorites row and toasts Try Again ({texts}, {tt})')

    # a like change from outside the page (e.g. Now Playing) also prunes the open Favorites list
    m = _open_logged(_page_route({'likes': ['1001', '1002']}))
    page_tap(m, text_y(m, 'My Music'))
    page_tap(m, text_y(m, 'Favorites'))
    m.call(PSYMS['ne_api_step'], count=200_000_000); page_tick(m)
    m.call(PSYMS['ne_api_step'], count=200_000_000); page_tick(m)
    rec = m.record(rid=0x7e000000, name='1002')
    expect(_s32(m.call(PSYMS['ne_like_toggle'], a0=rec, count=5_000_000)) == 0, 'an external unlike starts')
    expect(m.call(PSYMS['ne_api_step'], count=200_000_000) == 1, 'the external unlike request runs')
    page_tick(m)
    texts = paint_text(m)
    expect('Song B' not in texts and 'Song A' in texts,
           f'an external unlike prunes the open Favorites list on the next tick ({texts})')

    # the playlist id captured from Created Playlists avoids another /api/user/playlist request
    m = _open_logged(_page_route({'likes': ['1001', '1002']}))
    page_tap(m, text_y(m, 'My Music'))
    page_tap(m, text_y(m, 'Created Playlists'))
    expect(m.call(PSYMS['ne_api_step'], count=200_000_000) == 1 and m.site.reqs[-1]['url'].endswith('/api/user/playlist'),
           'Created Playlists fetches /api/user/playlist')
    page_tick(m)
    expect('Liked' in paint_text(m), 'Created Playlists lists the liked playlist row')
    listed = len([q for q in m.site.reqs if q['url'].endswith('/api/user/playlist')])
    page_click(m, 'btn_return')
    page_tap(m, text_y(m, 'Favorites'))
    expect(m.call(PSYMS['ne_api_step'], count=200_000_000) == 1, 'the known liked playlist opens directly')
    detail = m.site.reqs[-1]
    expect(detail['url'].endswith('/api/v6/playlist/detail') and form_dict(detail).get('id') == '9'
           and len([q for q in m.site.reqs if q['url'].endswith('/api/user/playlist')]) == listed,
           'Favorites reuses the playlist id captured from Created Playlists without another /api/user/playlist request')
    page_tick(m)
    expect('Song A' in paint_text(m), 'the cached liked playlist id opens its tracks')

    # a failed resolution shows Can't connect; tapping the status retries and loads the tracks
    state = {'likes': ['1001', '1002'], 'fail_playlist': True}
    base_route = _page_route(state)
    def fail_route(req):
        if req['url'].endswith('/api/user/playlist') and state.get('fail_playlist'):
            return {'rc': 0, 'code': 500, 'body': b''}
        return base_route(req)
    m = _open_logged(fail_route)
    page_tap(m, text_y(m, 'My Music'))
    page_tap(m, text_y(m, 'Favorites'))
    expect(m.call(PSYMS['ne_api_step'], count=200_000_000) == 1, 'the failing playlist resolution runs')
    page_tick(m)
    expect(m.props.get((m.widgets['label_status'], 'visible')) == 1 and m.wtext.get(m.widgets['label_status']) == "Can't connect"
           and 'Song A' not in paint_text(m),
           f'a failed Favorites resolution shows Can\'t connect ({m.wtext.get(m.widgets["label_status"])})')
    state['fail_playlist'] = False
    page_click(m, 'label_status')
    expect(m.wtext.get(m.widgets['label_status']) == 'Loading…'
           and m.call(PSYMS['ne_api_step'], count=200_000_000) == 1
           and m.site.reqs[-1]['url'].endswith('/api/user/playlist'),
           'tapping the error retries the liked playlist resolution')
    page_tick(m)
    expect(m.call(PSYMS['ne_api_step'], count=200_000_000) == 1
           and m.site.reqs[-1]['url'].endswith('/api/v6/playlist/detail')
           and form_dict(m.site.reqs[-1]).get('id') == '9', 'the retried resolution opens the liked playlist tracks')
    page_tick(m)
    expect('Song A' in paint_text(m), 'the retried Favorites resolves and loads tracks')

    # no flagged row: No Results and no playlist detail request
    base_route = _page_route({})
    def empty_route(req):
        if req['url'].endswith('/api/user/playlist'):
            return _body({'code': 200, 'playlist': [{'id': 1, 'name': 'Mine', 'userId': 42, 'subscribed': False,
                                                     'specialType': 0, 'trackCount': 1, 'picUrl': 'https://p1.music.126.net/c'}]})
        return base_route(req)
    m = _open_logged(empty_route)
    page_tap(m, text_y(m, 'My Music'))
    page_tap(m, text_y(m, 'Favorites'))
    expect(m.call(PSYMS['ne_api_step'], count=200_000_000) == 1, 'the Favorites resolution request runs without a flagged row')
    page_tick(m)
    expect(m.props.get((m.widgets['label_status'], 'visible')) == 1 and m.wtext.get(m.widgets['label_status']) == 'No Results'
           and m.call(PSYMS['ne_api_step'], count=1_000_000) == 0
           and not [q for q in m.site.reqs if q['url'].endswith('/api/v6/playlist/detail')],
           'a missing liked playlist row shows No Results and sends no playlist detail request')

    # an auth reset clears the resolved liked playlist id; the next account resolves Favorites again
    acct = {'uid': '42'}
    base_route = _page_route({'likes': []})
    def acct_route(req):
        if req['url'].endswith('/api/nuser/account/get'):
            return _profile(uid=acct['uid'])
        if req['url'].endswith('/api/user/playlist'):
            return _body({'code': 200, 'playlist': [{'id': 9 if acct['uid'] == '42' else 19, 'name': 'Liked',
                                                     'userId': int(acct['uid']), 'subscribed': False, 'specialType': 5,
                                                     'trackCount': 2, 'picUrl': 'https://p1.music.126.net/l'}]})
        return base_route(req)
    m = _open_logged(acct_route)
    page_tap(m, text_y(m, 'My Music'))
    page_tap(m, text_y(m, 'Favorites'))
    expect(m.call(PSYMS['ne_api_step'], count=200_000_000) == 1 and m.site.reqs[-1]['url'].endswith('/api/user/playlist'),
           'account 42 resolves Favorites')
    page_tick(m)
    expect(m.call(PSYMS['ne_api_step'], count=200_000_000) == 1 and form_dict(m.site.reqs[-1]).get('id') == '9',
           'account 42 opens its liked playlist')
    page_tick(m)
    resolved42 = len([q for q in m.site.reqs if q['url'].endswith('/api/user/playlist')])
    m.fs[NE_IMPORT] = b'Cookie: MUSIC_U=imported; __csrf=ic\r\n'
    acct['uid'] = '43'
    _list_sync_dir(m)
    expect(_s32(m.call(PSYMS['ne_api_import'], a0=11, count=2_000_000)) == NE_OK
           and m.call(PSYMS['ne_api_step'], count=200_000_000) == 1, 'importing another account while on Favorites runs')
    page_tick(m)
    expect(m.call(PSYMS['ne_api_step'], count=200_000_000) == 1, 'the new account request runs after import')
    page_tick(m)
    _drain_likes(m)
    page_tap(m, text_y(m, 'My Music'))
    page_tap(m, text_y(m, 'Favorites'))
    expect(m.call(PSYMS['ne_api_step'], count=200_000_000) == 1, 'the new account resolves Favorites again')
    req = m.site.reqs[-1]
    expect(req['url'].endswith('/api/user/playlist') and form_dict(req).get('uid') == '43'
           and len([q for q in m.site.reqs if q['url'].endswith('/api/user/playlist')]) == resolved42 + 1,
           f'an auth reset clears the resolved liked playlist id and resolves it for the new account ({req["form"]})')
    page_tick(m)
    expect(m.call(PSYMS['ne_api_step'], count=200_000_000) == 1
           and m.site.reqs[-1]['url'].endswith('/api/v6/playlist/detail')
           and form_dict(m.site.reqs[-1]).get('id') == '19',
           'the new account opens its own liked playlist tracks')
    page_tick(m)
    expect('Song A' in paint_text(m), 'the new account Favorites tracks load')

    # Favorites waits for the account when uid is not resolved yet, then resolves automatically
    m = page_m([_page_route({'likes': ['1001', '1002']})], logged=True)
    expect(page_open(m) == 0, 'the page opens with an account request pending')
    page_tap(m, text_y(m, 'My Music'))
    page_tap(m, text_y(m, 'Favorites'))
    expect(m.props.get((m.widgets['label_status'], 'visible')) == 1 and m.wtext.get(m.widgets['label_status']) == 'Loading…',
           f'Favorites shows Loading while the account uid is not resolved yet ({m.wtext.get(m.widgets["label_status"])})')
    expect(m.call(PSYMS['ne_api_step'], count=200_000_000) == 1, 'the pending account request runs')
    page_tick(m)
    _drain_likes(m)
    expect(m.call(PSYMS['ne_api_step'], count=200_000_000) == 1, 'Favorites resolves after the account arrives')
    expect(m.site.reqs[-1]['url'].endswith('/api/user/playlist') and form_dict(m.site.reqs[-1]).get('uid') == '42',
           'Favorites requests the liked playlist once the account uid arrives')
    page_tick(m)
    expect(m.call(PSYMS['ne_api_step'], count=200_000_000) == 1
           and m.site.reqs[-1]['url'].endswith('/api/v6/playlist/detail')
           and form_dict(m.site.reqs[-1]).get('id') == '9', 'Favorites then opens the flagged playlist tracks')
    page_tick(m)
    expect('Song A' in paint_text(m), 'Favorites loads after the delayed account result')

    # a failed initial account request shows the error; tapping the status retries the account and resolves Favorites
    state = {'account_fail': True}
    base_route = _page_route(state)
    def account_fail_route(req):
        if req['url'].endswith('/api/nuser/account/get') and state.get('account_fail'):
            return {'rc': 0, 'code': 500, 'body': b''}
        return base_route(req)
    m = page_m(account_fail_route, logged=True)
    expect(page_open(m) == 0, 'the failing account page opens')
    page_tap(m, text_y(m, 'My Music'))
    page_tap(m, text_y(m, 'Favorites'))
    expect(m.call(PSYMS['ne_api_step'], count=200_000_000) == 1, 'the failing account request runs')
    page_tick(m)
    expect(m.props.get((m.widgets['label_status'], 'visible')) == 1 and m.wtext.get(m.widgets['label_status']) == "Can't connect",
           f'Favorites shows the account failure ({m.wtext.get(m.widgets["label_status"])})')
    state['account_fail'] = False
    page_click(m, 'label_status')
    expect(m.wtext.get(m.widgets['label_status']) == 'Loading…'
           and m.call(PSYMS['ne_api_step'], count=200_000_000) == 1
           and m.site.reqs[-1]['url'].endswith('/api/nuser/account/get'),
           'tapping the error retries the account request for Favorites')
    page_tick(m)
    _drain_likes(m)
    expect(m.call(PSYMS['ne_api_step'], count=200_000_000) == 1
           and m.site.reqs[-1]['url'].endswith('/api/user/playlist'),
           'after the account succeeds Favorites resolves the liked playlist')
    page_tick(m)
    expect(m.call(PSYMS['ne_api_step'], count=200_000_000) == 1
           and form_dict(m.site.reqs[-1]).get('id') == '9', 'the retried account resolves the flagged playlist')
    page_tick(m)
    expect('Song A' in paint_text(m), 'the retried Favorites loads tracks')

    # Favorites reuses the cached /api/user/playlist liked row after reopening the page
    m = _open_logged(_page_route({'likes': ['1001', '1002']}))
    page_tap(m, text_y(m, 'My Music'))
    page_tap(m, text_y(m, 'Created Playlists'))
    expect(m.call(PSYMS['ne_api_step'], count=200_000_000) == 1, 'Created Playlists fetches its list')
    page_tick(m)
    expect(_list_files(m), 'Created Playlists saves the playlist list cache')
    d = m.bound[(m.window, O['EVT_DESTROY'])]
    m.calls = []
    m.call(d[0], a0=d[1], a1=0, count=10_000_000)
    expect(page_open(m) == 0 and m.call(PSYMS['ne_api_step'], count=200_000_000) == 1, 'the page reopens and requests the account')
    page_tick(m)
    _drain_likes(m)
    base_reqs = len(m.site.reqs)
    page_tap(m, text_y(m, 'My Music'))
    page_tap(m, text_y(m, 'Favorites'))
    expect(m.call(PSYMS['ne_api_step'], count=200_000_000) == 1, 'the cached playlist id opens Favorites directly')
    req = m.site.reqs[-1]
    expect(req['url'].endswith('/api/v6/playlist/detail') and form_dict(req).get('id') == '9'
           and not [q for q in m.site.reqs[base_reqs:] if q['url'].endswith('/api/user/playlist')],
           f'Favorites reuses the cached playlist liked row without a new resolver request ({req["url"]}, {req["form"]})')
    page_tick(m)
    expect('Song A' in paint_text(m), 'Favorites opens the liked playlist from the cache-resolved id')


def ui_tests(ctx):
    """NetEase main window asset, root states, levels/scroll/back, section mapping, row actions, likes, loading/empty/error and cleanup."""
    expect = ctx.expect
    tree = awtk_ui.parse(open(os.path.join(WORK, 'rootfs/release/assets/default/raw/ui/m1plus_nemusic.bin'), 'rb').read())
    f = tree.find
    expect(tree.name == 'm1plus_nemusic_page' and all(f(n) is not None for n in (
        'btn_return', 'btn_backtoplayer', 'label_title', 'nemusic_title', 'nemusic_listview', 'nemusic_scrollview', 'nemusic_view',
        'label_status', 'ne_spin', 'label_row_title', 'label_row_sub', 'label_badge', 'label_chip_on', 'label_chip_off', 'label_quality_value', 'ne_play', 'ne_shuffle', 'btn_more',
        'btn_selall', 'ne_bar', 'ne_dl', 'ne_next', 'ne_after', 'ne_pladd', 'ne_pldel', 'ne_select', 'label_grid_title', 'label_grid_sub',
        'sg_rail', 'sg_bubble', 'sg_bubble_letter', 'label_hdr', 'label_rail', 'label_rail_on',
        'vs_scrim', 'vs_card', 'vs_hair', 'vs_glyph4', 'vs_glyph5', 'vs_glyph6', 'vs_glyph7',
        'ne_sfield', 'ne_sfield_mag', 'ne_sfield_hint', 'ne_sfield_text', 'ne_sfield_clear',
        'ne_scan', 'ne_import', 'rm_scrim', 'rm_card', 'rp_scrim', 'rp_card')), 'the main asset has the navbar, list, labels, pills, popup, sheet and list-management controls')
    expect(f('btn_sort') is None and all(f(n) is not None for n in tuple(f'vs_item{i}' for i in range(8)) + tuple(f'vs_label{i}' for i in range(8)) + tuple(f'vs_tick{i}' for i in range(6)) + tuple(f'vs_sub{i}' for i in range(4)))
           and f('vs_item8') is None and f('vs_label8') is None,
           'the NetEase view-sort card has two action slots (Select, Add/Remove My Albums), no dedicated sort button and no Download slot')
    sa, bar, dl = f('btn_selall'), f('ne_bar'), f('ne_dl')
    expect((sa.get('visible'), sa.get('sensitive')) == ('false', 'false') and (bar.get('visible'), bar.get('sensitive')) == ('false', 'false')
           and dl.get('style:normal:icon') == 'sg_bar_dl' and f('ne_next').get('style:normal:icon') == 'sg_bar_next'
           and f('ne_after').get('style:normal:icon') == 'sg_bar_after' and f('ne_pladd').get('style:normal:icon') == 'sg_bar_pladd'
           and f('ne_pldel').get('style:normal:icon') == 'sg_bar_pldel' and f('ne_select').get('visible') == 'false'
           and bar.w == 300 and [c.x for c in bar.children] == [0, 60, 120, 180, 240]
           and f('vs_scrim').get('visible') == 'false' and f('vs_card').get('visible') == 'false'
           and f('vs_sub0').get('visible') == 'false' and f('vs_label0').get('tr_text') == 'Default'
           and [f(f'vs_label{i}').get('tr_text') for i in range(4)] == ['Default', 'Title', 'Tracks', 'Plays']
           and [f(f'vs_label{i}').get('tr_text') for i in (6, 7)] == ['Select', 'Add to My Albums']
           and 'ne_like' not in [w.name for w in tree.walk()]
           and f('sg_rail').get('visible') == 'false' and f('sg_bubble').get('visible') == 'false'
           and f('label_hdr').get('visible') == 'false' and f('label_rail').get('visible') == 'false' and f('label_rail_on').get('visible') == 'false'
           and f('label_grid_title').get('style:normal:font_size') == '18' and f('label_grid_title').get('style:normal:text_color') == '#FFFFFF'
           and f('label_grid_sub').get('style:normal:font_size') == '15' and f('label_grid_sub').get('style:normal:text_color') == '#AAAAAA'
           and all(os.path.isfile(os.path.join(WORK, 'rootfs/release/assets/default/raw/images/xx', n + '.png'))
                   for n in ('sg_bar_dl', 'sg_bar_next', 'sg_bar_after', 'sg_bar_pladd', 'sg_bar_pldel', 'pod_ic_vsadd', 'pod_ic_vstrash', 'pod_ic_vsselect'))
           and not any(os.path.exists(os.path.join(WORK, 'rootfs/release/assets/default/raw/images/xx', n + '.png'))
                       for n in ('sg_bar_like', 'pod_nav_sort', 'pod_nav_sort_down')),
           'the NetEase asset holds the view-sort card without Download, a five-slot select bar (Download, Play Next, Play After, Add/Remove Playlist) without Like, and no sort-button icons')
    sf, sh, st, sc = f('ne_sfield'), f('ne_sfield_hint'), f('ne_sfield_text'), f('ne_sfield_clear')
    expect(f('label_title').w == 156 and f('nemusic_title').w == 296 and f('btn_search') is None
           and f('btn_more').x == 214 and f('btn_more').get('style:normal:icon') == 'pod_nav_more'
           and f('btn_more').get('style:pressed:icon') == 'pod_nav_more_down',
           'the small title ends at "..." (156 px), the large title keeps 296 px and there is no navbar Search button')
    expect((sf.x, sf.y, sf.w, sf.h) == (59, 7, 201, 36) and sf.get('style:normal:round_radius') == '18' and sf.get('style:normal:bg_color') == '#1C1C1E'
           and sf.get('visible') == 'false' and sf.get('sensitive') == 'false'
           and sf.x - 50 == 269 - (sf.x + sf.w) == 9
           and [c.name for c in sf.children] == ['ne_sfield_mag', 'ne_sfield_hint', 'ne_sfield_text']
           and (f('ne_sfield_mag').x, f('ne_sfield_mag').y) == (12, 10)
           and (sh.x, sh.w, st.x, st.w) == (36, 129, 36, 129)
           and (sc.x, sc.y, sc.w, sc.h) == (224, 7, 36, 36) and sc.get('visible') == 'false'
           and 'ne_search_close' not in [w.name for w in tree.walk()],
           'the hidden NetEase search field is the largest m1plus Search capsule centered between Back (50) and the standalone Now Playing disc (269), 9 px clear on both sides, with an inner clear button and no exterior X')
    expect(f('label_chip_on').get('style:normal:text_color') == '#FFFFFF' and f('label_chip_on').get('style:normal:font_size') == '16'
           and f('label_chip_on').get('style:normal:text_align_h') == 'center' and f('label_chip_on').get('visible') == 'false'
           and f('label_chip_on').get('sensitive') == 'false',
           'the hidden 16 px white selected-chip style label is in the asset')
    expect(f('label_chip_off').get('style:normal:text_color') == '#AAAAAA' and f('label_chip_off').get('style:normal:font_size') == '16'
           and f('label_chip_off').get('style:normal:text_align_h') == 'center' and f('label_chip_off').get('visible') == 'false'
           and f('label_chip_off').get('sensitive') == 'false',
           'the hidden 16 px grey unselected-chip style label is in the asset')
    expect(f('label_badge').get('style:normal:font_size') == '12', 'the badge style stays 12 px for VIP/TRIAL row badges')
    expect(f('ne_play').get('visible') == 'false' and f('ne_shuffle').get('visible') == 'false' and f('label_status').get('visible') == 'false'
           and f('ne_spin').get('visible') == 'false' and f('ne_scan').get('visible') == 'false' and f('ne_import').get('visible') == 'false',
           'the conditional controls start hidden and insensitive')
    kids = [c.name for c in tree.children]
    expect(kids[-4:] == ['rm_scrim', 'rm_card', 'rp_scrim', 'rp_card'] and 'btn_more' in [c.name for c in f('navigationbar_view').children], 'the sheet and popup are last, under the navbar "..."')

    # unlogged root: sign-in prompt, two pills, Cached Songs; both pills open the sign-in page
    m = page_m([], logged=False)
    rc = page_open(m)
    opened_calls = list(m.calls)
    expect(rc == 0 and m.call(PSYMS['nemusic_active'], count=200_000) == 1
           and ('window_open', 'm1plus_nemusic') in opened_calls and not m.site.reqs, 'nemusic_open opens its window without an API request when logged out')
    t = paint_text(m)
    expect('Sign in to NetEase Cloud Music' in t and 'Cached Songs' in t and 'Search' not in t and 'Audio Quality' not in t and 'Lossless' not in t,
           f'the unlogged root paints the prompt and Cached Songs without Search or Audio Quality ({t})')
    expect(m.props.get((m.widgets['ne_scan'], 'visible')) == 1 and m.props.get((m.widgets['ne_import'], 'visible')) == 1
           and m.props.get((m.widgets['ne_play'], 'visible')) == 0, 'the unlogged root shows Scan and Import, not the track pills')
    ms = page_m([], logged=False); page_open(ms)
    page_click(ms, 'ne_scan')
    expect(('window_open', 'm1plus_nelogin') in ms.calls, 'Scan opens the sign-in page')
    mi = page_m([], logged=False); page_open(mi)
    page_click(mi, 'ne_import')
    expect(('window_open', 'm1plus_nelogin') in mi.calls, 'Import opens the sign-in page')
    mu = page_m([], logged=False); page_open(mu)
    page_click(mu, 'btn_more')
    expect(mu.props.get((mu.widgets['rp_card'], 'visible')) == 1 and mu.wtext.get(mu.widgets['rp_label0']) == 'Scan with NetEase Cloud Music'
           and mu.wtext.get(mu.widgets['rp_label1']) == 'Settings'
           and mu.props.get((mu.widgets['rp_icon1'], 'image')) == 'pod_ic_vssettings',
           'the unlogged root ... popup offers Scan with NetEase Cloud Music and Settings with the sliders glyph')
    page_click(mu, 'rp_item0')
    expect(('window_open', 'm1plus_nelogin') in mu.calls, 'the unlogged popup row opens the sign-in page')
    mst = page_m([], logged=False); page_open(mst)
    mst.traps[PSYMS['pod_open_neset']] = 'settings'; mst.handlers[PSYMS['pod_open_neset']] = 'settings_trap'; mst.trap_log = []
    page_click(mst, 'btn_more'); page_click(mst, 'rp_item1')
    expect(mst.trap_log and mst.trap_log[0][0] == 'settings', 'the unlogged popup Settings row opens the NetEase Settings page')

    # a long language title is cut with an ellipsis to the small navbar room (156 px, ending at "..."), the large room 296 px
    mt = _open_logged()
    mt.strings['NetEase Cloud Music'] = 'X' * 80
    mt.measure = lambda t: 8 * len(t)
    mt.call(PSYMS['nemusic_open'], count=120_000_000)   # (reuse: restacks, the title is already set: reload through the popup)
    page_click(mt, 'btn_more'); page_click(mt, 'rp_item1')
    expect(mt.wtext.get(mt.widgets['label_title']) == 'X' * 16 + '...' and mt.wtext.get(mt.widgets['nemusic_title']) == 'X' * 34 + '...',
           f'a long page title is cut to the small / large navbar rooms with dots ({mt.wtext.get(mt.widgets["label_title"])!r}, {mt.wtext.get(mt.widgets["nemusic_title"])!r})')

    # logged root: account request/result, nickname/member, rows, popup actions
    m = _open_logged()
    texts = paint_text(m)
    root_rows = ('Recommendations', 'Charts', 'Artists', 'Search', 'Podcasts', 'My Music', 'Cached Songs')
    expect('Long昵称' in texts and 'VIP member' in texts and all(k in texts for k in root_rows)
           and [texts.index(k) for k in root_rows] == sorted(texts.index(k) for k in root_rows)
           and 'Audio Quality' not in texts and 'Lossless' not in texts,
           f'the logged root paints the account line and seven ordered rows without Audio Quality ({texts})')
    _, _, blits, _ = page_paint(m)
    icons = [b[2] for b in blits if b[2][2:] == (24, 24)]
    iy = sorted(b[1] for b in icons)
    expect(len(icons) == 6 and all(b[0] == 16 for b in icons) and [b - iy[0] for b in iy] == [i * 52 for i in range(6)]
           and m.props.get((m.sv, 'virtual_h'), 0) >= 80 + 7 * 52
           and not [b for b in blits if b[2][2:] == (40, 40)] and 'pod_ic_artists' in m.loads and 'pod_ic_search' in m.loads,
           f'root menu icons use the shared 24 px size at x 16 on the 52 px pitch and the seven-row list scrolls ({[b[2] for b in blits]})')
    page_tap(m, text_y(m, 'Artists'))
    expect(m.props.get((m.widgets['label_status'], 'visible')) == 1 and m.wtext.get(m.widgets['label_status']) == 'Loading…'
           and m.call(PSYMS['ne_api_step'], count=200_000_000) == 1,
           'the Artists root row opens the artist browser with a loading list')
    m = _open_logged()
    expect(m.props.get((m.widgets['ne_scan'], 'visible')) == 0 and m.props.get((m.widgets['ne_import'], 'visible')) == 0
           and m.props.get((m.widgets['ne_play'], 'visible')) == 0, 'logged in hides the sign-in pills and root has no Play / Shuffle pills')
    mp = _open_logged()
    page_click(mp, 'btn_more')
    expect(mp.props.get((mp.widgets['rp_card'], 'visible')) == 1 and mp.wtext.get(mp.widgets['rp_label0']) == 'Account'
           and mp.wtext.get(mp.widgets['rp_label1']) == 'Refresh Data' and mp.wtext.get(mp.widgets['rp_label2']) == 'Settings'
           and mp.props.get((mp.widgets['rp_icon2'], 'image')) == 'pod_ic_vssettings',
           f'the ... popup offers Account, Refresh Data and Settings with the sliders glyph ({mp.wtext.get(mp.widgets["rp_label0"])}, {mp.wtext.get(mp.widgets["rp_label1"])}, {mp.wtext.get(mp.widgets["rp_label2"])})')
    page_click(mp, 'rp_item0')
    expect(('window_open', 'm1plus_nelogin') in mp.calls, 'the popup Account row opens the sign-in/account page')
    mps = _open_logged()
    mps.traps[PSYMS['pod_open_neset']] = 'settings'; mps.handlers[PSYMS['pod_open_neset']] = 'settings_trap'; mps.trap_log = []
    page_click(mps, 'btn_more'); page_click(mps, 'rp_item2')
    expect(mps.trap_log and mps.trap_log[0][0] == 'settings', 'the logged popup Settings row opens the NetEase Settings page')
    mr = _open_logged()
    before = len(mr.site.reqs)
    page_click(mr, 'btn_more')
    page_click(mr, 'rp_item1')
    expect(mr.props.get((mr.widgets['rp_card'], 'visible')) == 0, 'Refresh Data closes the popup')
    mr.call(PSYMS['ne_api_step'], count=200_000_000); page_tick(mr)
    expect(any(q['url'].endswith('/api/nuser/account/get') for q in mr.site.reqs[before:]), 'Refresh Data reloads the root account')

    # root navigation and Back
    m = _open_logged()
    y = text_y(m, 'Recommendations')
    page_tap(m, y)
    expect([x for x in paint_text(m) if x in ('Recommended Playlists', 'Daily Recommendations')] == ['Recommended Playlists', 'Daily Recommendations'],
           f'Recommendations opens its L1 menu ({paint_text(m)})')
    page_click(m, 'btn_return')
    expect('Recommendations' in paint_text(m), 'Back returns to the root')
    page_tap(m, text_y(m, 'My Music'))
    texts = paint_text(m)
    expect(all(k in texts for k in ('Favorites', 'Recently Played', 'Created Playlists', 'Subscribed Playlists', 'Albums'))
           and [texts.index(k) for k in ('Favorites', 'Recently Played', 'Created Playlists', 'Subscribed Playlists', 'Albums')]
           == sorted(texts.index(k) for k in ('Favorites', 'Recently Played', 'Created Playlists', 'Subscribed Playlists', 'Albums')),
           f'My Music L1 lists Favorites first with its four existing sections ({texts})')
    _, _, blits, _ = page_paint(m)
    icons = [b[2] for b in blits if b[2][2:] == (24, 24)]
    expect(len(icons) == 5 and all(b[0] == 16 for b in icons) and not [b for b in blits if b[2][2:] == (40, 40)],
           f'My Music L1 uses the shared 24 px menu icons at x 16 ({[b[2] for b in blits]})')
    m.setword(m.sv + O['SC_YOFF'], 40)
    page_tap(m, text_y(m, 'Recently Played', off=40), off=40)
    expect(m.props.get((m.sv, 'yoffset')) == 0 and paint_text(m) == [], 'a row push starts the next level at the top')
    page_click(m, 'btn_return')
    expect(m.props.get((m.sv, 'yoffset')) == 0,
           f'Back clamps an oversized saved scroll offset on a short level ({m.props.get((m.sv, "yoffset"))})')

    # personalized playlists -> playlist tracks, VIP/TRIAL badges, Play/Shuffle and row tap, row sheet Play Now
    m = _open_logged(_page_route())
    page_tap(m, text_y(m, 'Recommendations'))
    page_tap(m, text_y(m, 'Recommended Playlists'))
    expect(m.props.get((m.widgets['label_status'], 'visible')) == 1 and m.wtext.get(m.widgets['label_status']) == 'Loading…'
           and m.props.get((m.widgets['ne_spin'], 'visible')) == 1, 'an API list shows Loading… and the spinner while its request is pending')
    m.call(PSYMS['ne_api_step'], count=200_000_000); page_tick(m)
    expect(m.props.get((m.widgets['label_status'], 'visible')) == 0 and m.props.get((m.widgets['label_status'], 'sensitive')) == 0
           and m.props.get((m.widgets['ne_spin'], 'visible')) == 0, 'a finished list hides the loading line (insensitive) and the spinner')
    texts = paint_text(m)
    expect('Daily 推荐' in texts and '12 tracks' in texts and 'Second List' in texts and '7 tracks' in texts, f'the recommendations grid paints title/count ({texts})')
    page_tap(m, text_y(m, 'Daily 推荐'))
    expect(m.props.get((m.widgets['label_status'], 'visible')) == 1 and m.wtext.get(m.widgets['label_status']) == 'Loading…', 'the playlist tracks request starts loading')
    m.call(PSYMS['ne_api_step'], count=200_000_000); page_tick(m)
    texts = paint_text(m)
    expect('Song A' in texts and any(x.startswith('Artist 1') for x in texts) and 'Song B' in texts and 'Solo' in texts and 'VIP' in texts and 'TRIAL' in texts,
           f'the playlist tracks paint titles, artists and VIP/TRIAL badges ({texts})')
    expect(m.props.get((m.widgets['ne_play'], 'visible')) == 1 and m.props.get((m.widgets['ne_shuffle'], 'visible')) == 1, 'track lists show Play and Shuffle pills')
    m.traps[PSYMS['ne_play_start']] = 'play'; m.handlers[PSYMS['ne_play_start']] = 'play_trap'; m.trap_log = []
    page_tap(m, text_y(m, 'Song B'))
    expect(len(m.trap_log) == 1 and m.trap_log[0][0] == 'play' and m.trap_log[0][2:] == (2, 1, 0), f'a track row starts playback at that row ({m.trap_log})')
    m.trap_log = []
    page_click(m, 'ne_play')
    expect(m.trap_log and m.trap_log[0][2:] == (2, 0, 0), 'the Play pill starts at the first track in order')
    m.trap_log = []
    page_click(m, 'ne_shuffle')
    expect(m.trap_log and m.trap_log[0][2:] == (2, 0, 1), 'the Shuffle pill starts at the first track with shuffle on')
    # row "..." opens the two-row sheet; Play Now starts the row; Like sends the browse like and toggles the label
    page_tap(m, text_y(m, 'Song A'), x=300)
    expect(m.props.get((m.widgets['rm_card'], 'visible')) == 1 and m.wtext.get(m.widgets['rm_label0']) == 'Play Now'
           and m.wtext.get(m.widgets['rm_label1']) == 'Like', f'the track row ... opens Play Now / Like ({m.wtext.get(m.widgets["rm_label0"])}, {m.wtext.get(m.widgets["rm_label1"])})')
    m.trap_log = []
    page_click(m, 'rm_item0')
    expect(m.trap_log and m.trap_log[0][2:] == (2, 0, 0), 'Play Now calls ne_play_start for that row')
    page_tap(m, text_y(m, 'Song A'), x=300)
    page_click(m, 'rm_item1')
    expect(m.call(PSYMS['ne_api_step'], count=100_000_000) == 1 and any(q['url'].endswith('/api/radio/like') and form_dict(q).get('like') == 'true' for q in m.site.reqs),
           'Like queues a like=true request for the browse row')
    page_tick(m)
    page_tap(m, text_y(m, 'Song A'), x=300)
    expect(m.wtext.get(m.widgets['rm_label1']) == 'Unlike', 'a successful Like switches the row sheet to Unlike')

    # rollback path with a failing like endpoint
    st = {'like_fail': True}
    mr = _open_logged(_page_route(st))
    page_tap(mr, text_y(mr, 'Recommendations')); page_tap(mr, text_y(mr, 'Daily Recommendations'))
    mr.call(PSYMS['ne_api_step'], count=200_000_000); page_tick(mr)
    page_tap(mr, text_y(mr, 'Song A'), x=300)
    page_click(mr, 'rm_item1')
    mr.call(PSYMS['ne_api_step'], count=100_000_000)
    page_tick(mr)
    expect('Try Again' in toasts(mr), f'a failed browse like shows Try Again and rolls back ({toasts(mr)})')
    page_tap(mr, text_y(mr, 'Song A'), x=300)
    expect(mr.wtext.get(mr.widgets['rm_label1']) == 'Like', 'the failed Like rolls the sheet back to Like')

    # daily recommendations, empty, error, guard and retry
    m = _open_logged(_page_route())
    page_tap(m, text_y(m, 'Recommendations')); page_tap(m, text_y(m, 'Daily Recommendations'))
    m.call(PSYMS['ne_api_step'], count=200_000_000); page_tick(m)
    expect('Song A' in paint_text(m) and 'Song B' in paint_text(m), 'Daily Recommendations shows its song list')
    e = page_m(lambda req: _body({'code': 200, 'result': []}), logged=True)
    page_open(e); e.call(PSYMS['ne_api_step'], count=200_000_000); page_tick(e)
    page_tap(e, text_y(e, 'Recommendations')); page_tap(e, text_y(e, 'Recommended Playlists'))
    e.call(PSYMS['ne_api_step'], count=200_000_000); page_tick(e)
    expect(e.props.get((e.widgets['label_status'], 'visible')) == 1 and e.wtext.get(e.widgets['label_status']) == 'No Results', 'an empty list shows No Results')
    f2 = page_m(lambda req: {'rc': 0, 'code': 500, 'body': b''}, logged=True)
    page_open(f2); f2.call(PSYMS['ne_api_step'], count=200_000_000); page_tick(f2)
    page_tap(f2, text_y(f2, 'Recommendations')); page_tap(f2, text_y(f2, 'Recommended Playlists'))
    f2.call(PSYMS['ne_api_step'], count=200_000_000); page_tick(f2)
    expect(f2.props.get((f2.widgets['label_status'], 'visible')) == 1 and f2.wtext.get(f2.widgets['label_status']) == "Can't connect", 'a failed list shows the reason')
    page_click(f2, 'label_status')
    expect(f2.wtext.get(f2.widgets['label_status']) == 'Loading…' and f2.props.get((f2.widgets['ne_spin'], 'visible')) == 1, 'tapping the failure line retries the list')

    # truncation caption and program mainTrackId; section splitting; recent dedupe
    m = _open_logged(_page_route())
    page_tap(m, text_y(m, 'Recommendations')); page_tap(m, text_y(m, 'Recommended Playlists'))
    m.call(PSYMS['ne_api_step'], count=200_000_000); page_tick(m)
    # navigate to playlist id 100 via a playlist row? Script returns id10 for first row; use a second page route id override on request
    # direct album list -> album tracks truncation is not set; test the playlist detail route through the page's own request
    page_tap(m, text_y(m, 'Daily 推荐')); m.call(PSYMS['ne_api_step'], count=200_000_000); page_tick(m)
    expect('Song A' in paint_text(m), 'playlist tracks loaded')
    # playlists split: Created shows Liked then Mine; Subscribed shows Fav only
    m = _open_logged(_page_route())
    page_tap(m, text_y(m, 'My Music'))
    page_tap(m, text_y(m, 'Created Playlists'))
    m.call(PSYMS['ne_api_step'], count=200_000_000); page_tick(m)
    t = paint_text(m)
    expect('Liked' in t and 'Mine' not in t and 'Created 2' in t and 'Fav' not in t and t.index('Liked') < t.index('Created 2'),
           f'Created playlists keep owned rows with specialType 5 first and drop subscribed rows ({t})')
    page_click(m, 'btn_return')
    page_tap(m, text_y(m, 'Subscribed Playlists'))
    m.call(PSYMS['ne_api_step'], count=200_000_000); page_tick(m)
    t = paint_text(m)
    expect('Fav' in t and 'Liked' not in t and 'Created 2' not in t, f'Subscribed playlists keep subscribed rows not owned by the user ({t})')
    page_click(m, 'btn_return'); page_tap(m, text_y(m, 'Recently Played'))
    m.call(PSYMS['ne_api_step'], count=200_000_000); page_tick(m)
    t = paint_text(m)
    expect('Song A' in t and 'Song C' in t and t.count('Song A') == 1, f'Recently Played deduplicates by id in order ({t})')
    page_click(m, 'btn_return'); page_tap(m, text_y(m, 'Albums'))
    m.call(PSYMS['ne_api_step'], count=200_000_000); page_tick(m)
    expect('Album X' in paint_text(m) and 'Artist X' in paint_text(m), 'Albums lists the subscribed albums')
    page_tap(m, text_y(m, 'Album X')); m.call(PSYMS['ne_api_step'], count=200_000_000); page_tick(m)
    expect('Song A' in paint_text(m) and 'Song B' in paint_text(m), 'an album opens its songs')
    # a playlist claiming more than 1000 tracks marks the caption
    def trunc_route(req):
        if req['url'].endswith('/api/v6/playlist/detail'):
            return _body({'code': 200, 'playlist': {'trackCount': 1005, 'trackIds': [], 'tracks': [json.loads(SONG_A)]}})
        return _page_route()(req)
    m = _open_logged(trunc_route)
    page_tap(m, text_y(m, 'Recommendations')); page_tap(m, text_y(m, 'Recommended Playlists'))
    m.call(PSYMS['ne_api_step'], count=200_000_000); page_tick(m)
    page_tap(m, text_y(m, 'Daily 推荐'))
    m.call(PSYMS['ne_api_step'], count=200_000_000); page_tick(m)
    t = paint_text(m)
    expect('Showing first 1000 tracks' in t and 'Song A' in t and m.props.get((m.widgets['ne_play'], 'visible')) == 1,
           f'a playlist longer than 1000 tracks shows the truncation caption ({t})')
    # podcasts: subscription -> programs (mainTrackId is the playable id)
    m = _open_logged(_page_route())
    page_tap(m, text_y(m, 'Podcasts')); page_tap(m, text_y(m, 'My Subscriptions'))
    m.call(PSYMS['ne_api_step'], count=200_000_000); page_tick(m)
    expect('Podcast X' in paint_text(m) and 'DJ X' in paint_text(m), 'Podcast subscriptions list shows name and DJ')
    page_tap(m, text_y(m, 'Podcast X')); m.call(PSYMS['ne_api_step'], count=200_000_000); page_tick(m)
    t = paint_text(m)
    expect('Ep 1' in t and 'Ep 2' in t and 'Podcast X' in t, f'podcast programs show episode rows ({t})')
    m.traps[PSYMS['ne_play_start']] = 'play'; m.handlers[PSYMS['ne_play_start']] = 'play_trap'; m.trap_log = []
    page_tap(m, text_y(m, 'Ep 2'))
    expect(m.trap_log and m.trap_log[0][2:] == (2, 1, 0), 'a podcast program row plays with its mainTrackId')

    # cached songs page tiles resolve cached cover files offline
    m = page_m([], logged=False)
    _cache_file(m, '7501', 'flac', b'fLaC' + b'c' * 40)
    _cache_index(m, [{'id': '7501', 'title': 'Offline Cover', 'sub': 'Artist', 'album': 'Album',
                      'art': 'https://p1.music.126.net/ui-cached-cover', 'size': 44, 'dur': 1000, 'last': 1, 'saved': 1}])
    cp = _add_cache_cover(m, 'https://p1.music.126.net/ui-cached-cover')
    m.wifi = -1
    page_open(m); page_tap(m, text_y(m, 'Cached Songs'))
    page_tap(m, text_y(m, 'Artist')); page_tap(m, text_y(m, 'Album'))
    m.loads = []; m.site.reqs.clear()
    expect('Offline Cover' in paint_text(m) and 'file://' + cp in m.loads and not m.site.reqs and m.thread is None,
           f'Cached Songs tiles use cached cover files offline in the page UI ({m.loads})')

    # page timer is removed in background, slowed while the screen is dark, re-armed on foreground
    m = page_m([], logged=False)
    page_open(m)
    expect((m.window, O['EVT_WINDOW_TO_BG']) in m.bound and (m.window, O['EVT_WINDOW_TO_FG']) in m.bound,
           'the NetEase page binds EVT_WINDOW_TO_BG and EVT_WINDOW_TO_FG')
    bfn, bctx = m.bound[(m.window, O['EVT_WINDOW_TO_BG'])]
    m.calls = []; m.call(bfn, a0=bctx, a1=0, count=10_000_000)
    expect(any(c[0] == 'timer_remove' for c in m.calls), 'going to the background removes the page timer')
    ffn, fctx = m.bound[(m.window, O['EVT_WINDOW_TO_FG'])]
    m.calls = []; m.call(ffn, a0=fctx, a1=0, count=120_000_000)
    expect(any(c[0] == 'timer_add' and c[2] == 250 for c in m.calls), 'returning to the foreground re-arms the 250 ms page timer')
    m.screen(0); m.calls = []
    page_tick(m)
    expect(any(c[0] == 'timer_modify' and c[2] == 1000 for c in m.calls)
           and not any(c[0].startswith('widget_') for c in m.calls),
           'a dark-screen tick slows the page timer to 1 s and does no UI work')
    m.screen(1); m.calls = []
    page_tick(m)
    expect(any(c[0] == 'timer_modify' and c[2] == 250 for c in m.calls), 'a lit tick restores the 250 ms page timer')

    # one ne_play_step driver: the page timer yields to the 500 ms session timer
    md = page_m([], logged=False)
    _cache_file(md, '7201', 'flac', b'fLaC' + b'x' * 40)
    _cache_index(md, [{'id': '7201', 'title': 'Drive One', 'size': 44, 'last': 1, 'saved': 1}])
    md.wifi = -1
    page_open(md)
    ptick = md.timers[-1][0]
    rowsd = _rows_buf(md, _specs([7201]))
    expect(_s32(md.call(PSYMS['ne_play_start'], a0=rowsd, a1=1, a2=0, a3=0, count=20_000_000)) == 0
           and md.played is not None and md.call(PSYMS['ne_play_timer_active'], count=1_000_000) == 1,
           'a cached Off-mode session starts and arms its own 500 ms timer')
    md.play(md.played[0], 0); md.play_status = 2
    md.watch[PSYMS['ne_play_step']] = 'ne_play_step'
    md.calls = []; md.call(ptick, a0=0, count=120_000_000)
    expect(not any(c[0] == 'ne_play_step' for c in md.calls),
           'the page timer does not call ne_play_step while the session timer is active')
    md.call(PSYMS['ne_play_stop'], count=2_000_000)
    expect(md.call(PSYMS['ne_play_timer_active'], count=1_000_000) == 0, 'stopping the session drops its timer')
    md.calls = []; md.call(ptick, a0=0, count=120_000_000)
    expect(any(c[0] == 'ne_play_step' for c in md.calls),
           'without a session timer the page timer again drives ne_play_step (browse likes/scrobble)')

    # close cleans the timer and ignores late results; Reopen uses a fresh generation
    m = page_m(_page_route(), logged=True)
    page_open(m); m.call(PSYMS['ne_api_step'], count=200_000_000)
    d = m.bound[(m.window, O['EVT_DESTROY'])]
    m.calls = []
    m.call(d[0], a0=d[1], a1=0, count=10_000_000)
    removed = any(c[0] == 'timer_remove' for c in m.calls)
    expect(m.call(PSYMS['nemusic_active'], count=200_000) == 0 and removed, 'destroy removes the page timer and clears active')
    m.calls = []
    page_tick(m)
    expect(not any(c[0].startswith('widget_') for c in m.calls), 'a late tick after close writes no widget')
    m.site = ApiSite(m, [_page_route()]); m.curl_site = m.site
    expect(page_open(m) == 0 and m.call(PSYMS['ne_api_step'], count=200_000_000) == 1, 'the page can be opened again after close')
    page_tick(m)
    expect('Long昵称' in paint_text(m), 'the reopened page loads the root account')


def favorites_queue_tests(ctx):
    """Queue page liked stars (patch/queuepage.c qp_star_w): NetEase Up Next rows use ne_rec_liked, local rows keep fs_has_rec, no stock myfav."""
    expect = ctx.expect
    qpmod = sibling('queuepage')
    import mod_icons
    FS, GAP, DOWN = (O[k] for k in ('FS_STAR', 'FS_STAR_GAP', 'FS_STAR_DY'))
    cov = mod_icons.songs_images()['sg_star'].getchannel('A').tobytes()
    star_image = (FS, FS, b''.join(struct.pack('<4B', c, c, c, 255) for c in cov))
    width = lambda text: sum(16 if ord(c) >= 0x2e80 or c == '…' else 8 for c in text)

    def rid_of(m, p):
        v = m.word(p + O['REC_ID'])
        return v - (1 << 32) if v >= 1 << 31 else v

    def rows_of(frame):
        blits, texts, _ = frame
        stars = [b for b in blits if tuple(b[2][2:]) == (FS, FS) and tuple(b[1]) == (0, 0, FS, FS)]
        out = {}
        for (t, rc), st in texts:
            if st == 'label_row_title':
                mine = [b for b in stars if rc[1] <= b[2][1] < rc[1] + rc[3] and b[2][0] >= rc[0]]
                out[t] = (rc, mine)
        return out, stars

    # NetEase Up Next rows get the star from ne_rec_liked; the playing track's header gets none; no stock myfav
    m = qpmod.queue_machine(n=3, pos=0)
    ids = [0x60000040 + i for i in range(3)]
    for i, r in enumerate(m.songs):
        m.setword(r + O['REC_ID'], ids[i])
        m.setword(r + O['REC_PATH'], m.cstr(f'https://m7.music.126.net/q{i}.flac'))
    m.ptype = O['CLASS_ARTISTS']; m.top_main = m.window
    m.images['sg_star'] = star_image
    iso = _Iso(m)
    state = {'liked': 1}
    calls = {'liked': []}
    idset = set(ids)
    iso.add('ne_rec_ours', lambda mm, a0, a1, a2, a3: int(bool(a0) and rid_of(mm, a0) in idset))
    iso.add('ne_rec_liked', lambda mm, a0, a1, a2, a3: (calls['liked'].append(rid_of(mm, a0)), state['liked'])[1])
    iso.add('ne_rec_thumb', lambda mm, a0, a1, a2, a3: -1)
    r, _ = qpmod.open_queue(m)
    expect(r == 0, f'the Queue page opens on a NetEase queue ({r})')
    rows, stars = rows_of(qpmod.paint(m))
    first, second = qpmod.NAMES[1], qpmod.NAMES[2]
    expect(first in rows and second in rows and len(stars) == 2
           and len(rows[first][1]) == 1 and len(rows[second][1]) == 1,
           f'liked NetEase Up Next rows paint one star each ({rows}, stars={len(stars)})')
    expect(set(calls['liked']) == {ids[1], ids[2]} and ids[0] not in calls['liked'],
           f'only the Up Next NetEase rows ask ne_rec_liked; the playing header does not ({calls["liked"]})')
    for label in (first, second):
        rc, mine = rows[label]
        blit = mine[0][2]
        want = (rc[0] + width(label) + GAP, rc[1] + O['LIST_TITLE_H'] // 2 - FS // 2 + DOWN, FS, FS)
        expect(tuple(blit) == want, f'the NetEase queue star follows the drawn title ({blit}, want {want})')
    expect(not [c for c in m.calls if c[0] in ('checkFavExist', 'addMyFav', 'deleteMusicFromFav')],
           'NetEase queue stars call no stock myfav')
    state['liked'] = 0
    rows, stars = rows_of(qpmod.paint(m))
    expect(not stars and not rows[first][1] and not rows[second][1],
           'unliked NetEase queue rows paint no star')
    expect(not [c for c in m.calls if c[0] in ('checkFavExist', 'addMyFav', 'deleteMusicFromFav')],
           'unliked NetEase queue rows call no stock myfav')
    qpmod.destroy(m)

    # a local queue row (no ne_rec_ours) still takes its star from the existing fs_has_rec favourite set
    m = qpmod.queue_machine(n=3, pos=0)
    m.ptype = O['CLASS_ARTISTS']; m.top_main = m.window
    m.images['sg_star'] = star_image
    m.fav_rows = [('1.flac', '/mnt/mmc/m/1.flac', '')]
    iso = _Iso(m)
    lcalls = {'liked': []}
    iso.add('ne_rec_ours', lambda mm, a0, a1, a2, a3: 0)
    iso.add('ne_rec_liked', lambda mm, a0, a1, a2, a3: (lcalls['liked'].append(rid_of(mm, a0)), 1)[1])
    r, _ = qpmod.open_queue(m)
    expect(r == 0, f'the Queue page opens on a local queue ({r})')
    rows, stars = rows_of(qpmod.paint(m))
    expect(len(stars) == 1 and len(rows[qpmod.NAMES[1]][1]) == 1 and not rows[qpmod.NAMES[2]][1] and not lcalls['liked'],
           f'local queue rows keep the fs_has_rec favourite star and never ask ne_rec_liked ({rows}, stars={len(stars)})')
    qpmod.destroy(m)

    # a NetEase likes change while the Queue page is open invalidates the list on the next tick
    m = qpmod.queue_machine(n=3, pos=0)
    ids = [0x60000040 + i for i in range(3)]
    for i, r in enumerate(m.songs):
        m.setword(r + O['REC_ID'], ids[i])
        m.setword(r + O['REC_PATH'], m.cstr(f'https://m7.music.126.net/q{i}.flac'))
    m.ptype = O['CLASS_ARTISTS']; m.top_main = m.window
    lg = {'v': 1}
    iso = _Iso(m)
    idset = set(ids)
    iso.add('ne_rec_ours', lambda mm, a0, a1, a2, a3: int(bool(a0) and rid_of(mm, a0) in idset))
    iso.add('ne_rec_liked', lambda mm, a0, a1, a2, a3: 1)
    iso.add('ne_rec_thumb', lambda mm, a0, a1, a2, a3: -1)
    iso.add('ne_likes_gen', lambda mm, a0, a1, a2, a3: lg['v'])
    expect(qpmod.open_queue(m)[0] == 0, 'the NetEase queue page opens for the likes refresh test')
    qpmod.paint(m)
    m.calls = []; qpmod.tick(m)
    expect(any(c[0] == 'widget_invalidate_force' and c[1] == m.sv for c in m.calls),
           'the first tick agrees the likes version and redraws once')
    m.calls = []; qpmod.tick(m)
    expect(not [c for c in m.calls if c[0] == 'widget_invalidate_force' and c[1] == m.sv],
           'a tick with an unchanged likes version does not redraw')
    lg['v'] = 2
    m.calls = []; qpmod.tick(m)
    expect(any(c[0] == 'widget_invalidate_force' and c[1] == m.sv for c in m.calls),
           'a likes version change repaints the Queue list from the tick')
    qpmod.destroy(m)


def menu_integration_tests(ctx):
    """Menu/page wiring: NetEase is the 26th menu row, ACT_NEMUSIC opens m1plus_nemusic, and the page entry points are exported."""
    expect = ctx.expect
    expect(pod_pages.ITEMS[-1].action == pod_pages.ACT_NEMUSIC and pod_pages.ITEMS[-1].label == 'NetEase Cloud Music'
           and pod_pages.NEMUSIC_PAGE.kind == 'nemusic' and pod_pages.NELOGIN_PAGE.kind == 'nelogin', 'the menu and page registry carry NetEase')
    m = page_m([], logged=False)
    expect(_s32(m.call(PSYMS['pod_open_nemusic'], count=120_000_000)) == 0 and ('window_open', 'm1plus_nemusic') in m.calls,
           'pod_open_nemusic opens the main page')
    m = page_m([], logged=False)
    rows = PSYMS['pod_rows_0']; idx = next(i for i, r in enumerate(pod_pages.ITEMS) if r.action == pod_pages.ACT_NEMUSIC)
    m.call(PSYMS['on_row'], a0=rows + 12 * idx, count=120_000_000)
    expect(('window_open', 'm1plus_nemusic') in m.calls, 'the menu row ACT_NEMUSIC opens m1plus_nemusic through on_row')



class _Iso:
    """Install test stubs over a harness machine (the payload/stock addresses are hooked and answered here first)."""

    def __init__(self, m):
        self.m = m
        self.old = m._hook
        self.stubs = {}
        self.log = []
        m._hook = self._hook

    def add(self, sym, fn):
        self.add_addr(PSYMS[sym], sym, fn)

    def add_addr(self, addr, sym, fn):
        self.m.handlers[addr] = sym
        self.stubs[addr] = (sym, fn)

    def _hook(self, u, address, size, _):
        st = self.stubs.get(address)
        if not st:
            return self.old(u, address, size, _)
        sym, fn = st
        a0, a1, a2, a3 = (u.reg_read(r) for r in (UC_MIPS_REG_A0, UC_MIPS_REG_A1, UC_MIPS_REG_A2, UC_MIPS_REG_A3))
        ret = fn(self.m, a0, a1, a2, a3)
        u.reg_write(UC_MIPS_REG_V0, (ret or 0) & 0xffffffff)
        u.reg_write(UC_MIPS_REG_PC, u.reg_read(UC_MIPS_REG_RA))


def isolation_tests(ctx):
    """Task 8: NetEase records through the shared playback UI (ownership, star, Info, covers, Control Center, More, Online Art, scrobble) never touch local/Subsonic data."""
    expect = ctx.expect
    from pod import FUNCTIONS
    npmod, bcmod, qpmod, ptmod, pmmod, oamod, scmod, rcmod = (sibling(n) for n in ('nowplaying', 'bigcover', 'queuepage', 'pdtiles', 'playmore', 'onlineartpage', 'scrobble', 'recent'))

    def rid_of(m, p):
        if not p: return 0
        v = m.word(p + O['REC_ID'])
        return v - (1 << 32) if v >= 1 << 31 else v

    def ne_stubs(m, ids, cover=None, thumb=None, liked=0, size=0, sid='424242', level=''):
        iso = _Iso(m)
        idset = set(ids)
        state = {'liked': liked, 'size': size, 'sid': sid, 'level': level, 'cover': cover, 'thumb': thumb}
        calls = {'cover': [], 'thumb': [], 'like': [], 'liked': [], 'size': [], 'sid': [], 'level': [],
                 'sba_track': [], 'sba_cover': []}

        def ours(mm, a0, a1, a2, a3):
            return int(bool(a0) and rid_of(mm, a0) in idset)

        def corr(cv, rid, default):
            if callable(cv): r, path = cv(rid)
            elif isinstance(cv, tuple): r, path = cv
            else: r, path = cv, None
            return r, path or default

        def cover_fn(mm, a0, a1, a2, a3):
            calls['cover'].append(rid_of(mm, a0))
            r, path = corr(state['cover'], rid_of(mm, a0), '/mnt/mmc/.m1plus/ne-art/c.jpg')
            if r == 1:
                mm.u.mem_write(a1, path.encode() + b'\0')
            return r

        def thumb_fn(mm, a0, a1, a2, a3):
            calls['thumb'].append(rid_of(mm, a0))
            r, path = corr(state['thumb'], rid_of(mm, a0), '/mnt/mmc/.m1plus/ne-art/t.jpg')
            if r == 1:
                mm.u.mem_write(a1, path.encode() + b'\0')
            return r

        iso.add('ne_rec_ours', ours)
        iso.add('ne_rec_cover', cover_fn)
        iso.add('ne_rec_thumb', thumb_fn)
        iso.add('ne_rec_liked', lambda mm, a0, a1, a2, a3: (calls['liked'].append(rid_of(mm, a0)), state['liked'])[1])
        iso.add('ne_like_toggle', lambda mm, a0, a1, a2, a3: (calls['like'].append(rid_of(mm, a0)), state.__setitem__('liked', 1 - state['liked']), state['liked'])[2])
        iso.add('ne_rec_size', lambda mm, a0, a1, a2, a3: (calls['size'].append(rid_of(mm, a0)), state['size'])[1])

        def sid_fn(mm, a0, a1, a2, a3):
            calls['sid'].append(rid_of(mm, a0))
            if not state['sid']: return 0
            mm.u.mem_write(a1, state['sid'].encode() + b'\0')
            return 1

        iso.add('ne_rec_song_id', sid_fn)
        def level_fn(mm, a0, a1, a2, a3):
            calls['level'].append(rid_of(mm, a0))
            if not state['level']: return 0
            mm.u.mem_write(a1, state['level'].encode() + b'\0')
            return 1
        iso.add('ne_rec_level', level_fn)
        def sba_track(mm, a0, a1, a2, a3):
            rid = a0 - (1 << 32) if a0 >= 1 << 31 else a0
            calls['sba_track'].append(rid)
            return mm.cstr(state.get('sba_id', 't5') if state.get('subsonic') and rid == state.get('sba_rec') else '')

        def sba_cover(mm, a0, a1, a2, a3):
            calls['sba_cover'].append(rid_of(mm, a0))
            r, path = state.get('sba_cover', (-1, None))
            if r == 1: mm.u.mem_write(a1, path.encode() + b'\0')
            return r

        iso.add('sba_rec_track', sba_track)
        iso.add('sba_rec_cover', sba_cover)
        return iso, state, calls

    # -- 1. ownership and libsrc: NetEase first, Subsonic unchanged, no fallback
    m = Machine(); ne_id, sb_id, loc_id = 0x60000001, -5, 5
    ne = m.record(path='https://m7.music.126.net/1.flac', rid=ne_id, album='NE', artist='NEA', title='NET')
    sb = m.record(path='nd://t5', rid=sb_id, album='SB', artist='SBA', title='SBT')
    loc = m.record(path='/mnt/mmc/Music/a.flac', rid=loc_id, album='Loc', artist='L', title='LT')
    iso, state, calls = ne_stubs(m, {ne_id}, cover=(1, '/mnt/mmc/.m1plus/ne-art/ne-500.jpg'))

    state['subsonic'] = True; state['sba_rec'] = sb_id; state['sba_id'] = 't5'
    state['sba_cover'] = (1, '/mnt/mmc/.m1plus/subsonic/covers/sb-168.jpg')
    expect(m.call(PSYMS['ls_rec_server'], a0=ne, count=2_000_000) == 1 and m.call(PSYMS['ls_rec_server'], a0=sb, count=2_000_000) == 1
           and m.call(PSYMS['ls_rec_server'], a0=loc, count=2_000_000) == 0
           and calls['sba_track'] == [sb_id, loc_id], 'ls_rec_server: NetEase is server before Subsonic (sba not asked), Subsonic still server, local no')
    url, srv = m.alloc(160), m.alloc(4)
    calls['sba_cover'].clear()
    r = _s32(m.call(PSYMS['ls_rec_cover'], a0=ne, a1=url, a2=160, a3=srv, count=4_000_000))
    expect(r == 1 and m.read_cstr(url) == 'file:///mnt/mmc/.m1plus/ne-art/ne-500.jpg' and _s32(m.word(srv)) == 1
           and calls['sba_cover'] == [], 'ls_rec_cover: NetEase uses ne_rec_cover, *server=1, no Subsonic fallback')
    r = _s32(m.call(PSYMS['ls_rec_cover'], a0=sb, a1=url, a2=160, a3=srv, count=4_000_000))
    expect(r == 1 and m.read_cstr(url) == 'file:///mnt/mmc/.m1plus/subsonic/covers/sb-168.jpg' and calls['sba_cover'] == [sb_id],
           'ls_rec_cover: Subsonic still uses sba_rec_cover')
    calls['sba_cover'].clear()
    expect(_s32(m.call(PSYMS['ls_rec_cover'], a0=loc, a1=url, a2=160, a3=srv, count=2_000_000)) == -1 and _s32(m.word(srv)) == 0
           and calls['sba_cover'] == [], 'ls_rec_cover: a local track is -1 and no server')
    # sbs_playing_stream keeps its HTTP + class/stream-type rule: a NetEase HTTP row is protected without changing it
    iso.add_addr(FUNCTIONS['mclGetPlayType'][2], 'mclGetPlayType', lambda mm, a0, a1, a2, a3: 0xf001)
    m.play([ne], 0)
    expect(m.call(PSYMS['sbs_playing_stream'], count=4_000_000) == 1, 'sbs_playing_stream: NetEase HTTP under a library class (0xf001) is a stream')
    iso.stubs[FUNCTIONS['mclGetPlayType'][2]] = ('mclGetPlayType', lambda mm, a0, a1, a2, a3: 0)
    expect(m.call(PSYMS['sbs_playing_stream'], count=4_000_000) == 1, 'a NetEase session row under no class is still a server track (never a local file)')
    m.play([m.record(path=f'{NE_AUDIO_DIR}/4242.flac', rid=0x60000082)], 0)
    expect(m.call(PSYMS['sbs_playing_stream'], count=4_000_000) == 1, 'a local NetEase cache path is also a server track for the stream check')

    # -- 2. Now Playing: NetEase big cover, prefetch, fav, Info
    SV = '/mnt/mmc/.m1plus/ne-art/big-500.jpg'
    np_id = 0x60000020
    m = npmod.NowMachine(); m.page(); m.src(2); iso, state, calls = ne_stubs(m, {np_id}, cover=(1, SV), liked=0)
    nrec = m.record(path='https://m7.music.126.net/20.flac', rid=np_id, album='NE Album', artist='NE Artist', title='NE Title')
    m.play([nrec], 0)
    m.jpeg(SV, size=(168, 168), pix=bytes((10, 200, 90, 255)) * (168 * 168))
    busy = m.alloc(4)
    p = m.call(PSYMS['np_cover_file'], a0=busy, count=8_000_000) & 0xffffffff
    expect(p != 0 and m.read_cstr(p) == SV and _s32(m.word(busy)) == 0,
           f'np_cover_file: a NetEase record returns its cached cover, busy 0, never stock /tmp/coverpic.jpg ({m.read_cstr(p) if p else None})')
    state['cover'] = (0, None)
    p = m.call(PSYMS['np_cover_file'], a0=busy, count=8_000_000) & 0xffffffff
    expect(p == 0, 'np_cover_file: a pending NetEase cover is NULL (not a stale stock file)')

    # np_server_art (with np_prefetch) / np_on_art_paint: a NetEase cover is decoded into the big art and drawn over stock's
    m = npmod.NowMachine(); m.page(); m.src(2); iso, state, calls = ne_stubs(m, {np_id, np_id + 1}, cover=(1, SV))
    m.play([m.record(path='https://m7.music.126.net/20.flac', rid=np_id, album='NE Album', artist='NE Artist', title='NE Title'),
            m.record(path='https://m7.music.126.net/21.flac', rid=np_id + 1, album='NE Album', artist='NE Artist', title='NE Title 2')], 0)
    m.jpeg(SV, size=(168, 168), pix=bytes((10, 200, 90, 255)) * (168 * 168))
    m.init(); allcalls = list(m.calls); m.calls = []; m.tick(); allcalls += m.calls
    expect(np_id in calls['cover'] and calls['cover'].count(np_id + 1) == 1,
           f'the NetEase art asks its cover and prefetches the next row once ({calls["cover"]})')
    m.tick()
    expect(calls['cover'].count(np_id + 1) == 1, f'the next NetEase row is prefetched once, not every tick ({calls["cover"]})')
    expect(('bitmap_create_ex', 264, 264) in allcalls and ('widget_load_image', 'file://' + SV) in allcalls,
           f'the NetEase cover is decoded into the 264 px art bitmap ({[c for c in allcalls if c[0] in ("bitmap_create_ex", "widget_load_image")]})')
    expect(not [c for c in allcalls if c[0] == 'sba_now_cover'] and not [c for c in allcalls if c[0] == 'widget_load_image' and c[1] != 'file://' + SV],
           'the NetEase art never asks Subsonic or opens a local album cache file')
    ev = m.alloc(0x40); m.u.mem_write(ev, bytes(0x40)); m.setword(ev + O['EVENT_PAINT_CANVAS'], 0x7000a000)
    m.blits = []; m.call(PSYMS['np_on_art_paint'], a0=0, a1=ev, count=4_000_000)
    expect(len([b for b in m.blits if b[1] == (0, 0, 264, 264)]) == 1,
           f'np_on_art_paint draws the NetEase bitmap for its positive REC_ID ({m.blits[:2]})')
    m.play([m.record(path='/mnt/mmc/Music/a.flac', rid=5)], 0)
    m.blits = []; m.call(PSYMS['np_on_art_paint'], a0=0, a1=ev, count=2_000_000)
    expect(not [b for b in m.blits if b[1] == (0, 0, 264, 264)], 'a local track does not draw the NetEase bitmap')

    # NetEase heart: ne_rec_liked drives the star, np_on_fav calls ne_like_toggle and RET_STOP (no myfav/ls_favorite)
    np2_id = 0x60000023
    m = npmod.NowMachine(); m.page(art=False); m.src(0); iso, state, calls = ne_stubs(m, {np2_id}, liked=0)
    fav = m.widget('btn_fav')
    m.setword(fav + O['WIDGET_STYLE'], m.cstr('btn_imgfav_style')); m.props[(fav, 'style')] = 'btn_imgfav_style'
    m.play([m.record(path='https://m7.music.126.net/23.flac', rid=np2_id, title='T', artist='A')], 0)
    m.init()
    m.calls = []
    m.call(PSYMS['np_fav_sync'], count=6_000_000)
    expect([c for c in m.calls if c[0] == 'widget_use_style'] == [('widget_use_style', fav, 'btn_imgunfav_style')]
           and m.props.get((fav, 'style:pressed:icon')) == 'np_unfav_down', 'np_fav_sync: an unliked NetEase row shows the outline star (pressed icon np_unfav_down)')
    expect(not [c for c in m.calls if c[0] in ('checkFavExist', 'addMyFav', 'deleteMusicFromFav', 'ls_favorite', 'nd_row', 'sba_gen')],
           'np_fav_sync: no stock myfav or Subsonic favourite call')
    state['liked'] = 1
    m.setword(fav + O['WIDGET_STYLE'], m.cstr('btn_imgunfav_style'))
    m.calls = []
    m.call(PSYMS['np_fav_sync'], count=6_000_000)
    expect([c for c in m.calls if c[0] == 'widget_use_style'] == [('widget_use_style', fav, 'btn_imgfav_style')], 'np_fav_sync: a liked NetEase row fills the star')
    state['subsonic'] = True; state['sba_rec'] = -6; state['sba_id'] = 't5'
    expect(m.call(PSYMS['np_is_server'], a0=m.record(path='https://x', rid=np2_id, album='A'), count=1_000_000) == 0
           and m.call(PSYMS['np_is_server'], a0=m.record(path='https://x', rid=-6, album='A'), count=1_000_000) == 1,
           'np_is_server stays Subsonic (not NetEase)')
    state['liked'] = 0
    m.setword(fav + O['WIDGET_STYLE'], m.cstr('btn_imgunfav_style'))
    m.calls = []; calls['like'].clear(); calls['liked'].clear()
    r = m.call(PSYMS['np_on_fav'], a0=0, a1=0, count=6_000_000)
    expect(_s32(r) == O['RET_STOP'] and calls['like'] == [np2_id] and calls['liked'] and state['liked'] == 1
           and [c for c in m.calls if c[0] == 'widget_use_style'] == [('widget_use_style', fav, 'btn_imgfav_style')]
           and not [c for c in m.calls if c[0] in ('checkFavExist', 'addMyFav', 'deleteMusicFromFav', 'ls_favorite')],
           f'np_on_fav: RET_STOP, ne_like_toggle, star refreshed, zero stock myfav/ls_favorite calls ({m.calls[:8]}, {calls})')

    # Info lines (np_stream_text): size from ne_rec_size, location "NetEase Cloud Music (song id)", no URL/token
    m = Machine(); iso, state, calls = ne_stubs(m, {np2_id}, size=1572864, sid='424242')
    m.play([m.record(path='https://m7.music.126.net/23.flac?token=MUSIC_U-secret', rid=np2_id, title='T', artist='A')], 0)
    out = m.alloc(256)
    r = m.call(PSYMS['np_stream_text'], a0=4, a1=m.cstr('File Size: 12.3MB'), a2=out, a3=256, count=4_000_000)
    expect(r == 1 and m.read_cstr(out) == 'File Size: 1.50 MB', f'Info file size: kept stock label, ne_rec_size formatted ({m.read_cstr(out)})')
    r = m.call(PSYMS['np_stream_text'], a0=5, a1=m.cstr('Location: https://m7.music.126.net/23.flac?token=MUSIC_U-secret'), a2=out, a3=256, count=4_000_000)
    txt = m.read_cstr(out)
    expect(r == 1 and txt == 'Location: NetEase Cloud Music (424242)' and 'http' not in txt and 'MUSIC_U' not in txt,
           f'Info location: NetEase Cloud Music + short song id, no URL/token ({txt})')
    state['level'] = 'jyeffect'
    m.call(PSYMS['np_stream_text'], a0=5, a1=m.cstr('Location: x'), a2=out, a3=256, count=4_000_000); txt = m.read_cstr(out)
    expect(txt == 'Location: NetEase Cloud Music (424242, HD Effect)', f'Info location includes the returned NetEase level ({txt})')
    state['size'] = 0; state['sid'] = ''; state['level'] = ''
    m.call(PSYMS['np_stream_text'], a0=4, a1=m.cstr('File Size: 1MB'), a2=out, a3=256, count=4_000_000); txt = m.read_cstr(out)
    expect(txt == 'File Size: Unknown', f'unknown size stays Unknown without a URL ({txt})')
    m.call(PSYMS['np_stream_text'], a0=5, a1=m.cstr('Location: x'), a2=out, a3=256, count=4_000_000); txt = m.read_cstr(out)
    expect(txt == 'Location: NetEase Cloud Music', f'missing song id still names the service only ({txt})')
    m.play([m.record(path='/mnt/mmc/Music/a.flac', rid=5)], 0)
    expect(m.call(PSYMS['np_stream_text'], a0=4, a1=m.cstr('File Size: 1MB'), a2=out, a3=256, count=2_000_000) == 0,
           'a local track keeps stock Info lines')

    # -- 3. bigcover: NetEase cover through ne_rec_cover, no sba/local fallback
    SV = '/mnt/mmc/.m1plus/ne-art/big-500.jpg'
    bcid = 0x60000030
    m = bcmod.BC(tracks=('https://m7.music.126.net/30.flac',), src=0)
    m.setword(m.recs[0] + O['REC_ID'], bcid)
    iso, state, calls = ne_stubs(m, {bcid}, cover=(1, SV))
    m.present.add(SV); m.images['file://' + SV] = (168, 168, bcmod.rgba(168, 168, lambda x, y: (10, 200, 90))); m.load_image = 0
    m.open()
    b = m.bmp()
    expect(b is not None and set(m.pixels(b)) == {bcmod.word_of((10, 200, 90))} and m.paint()
           and not [c for c in m.calls if c[0] == 'sba_rec_cover'] and not [c for c in m.calls if c[0] == 'cc_build_open'],
           'bigcover: a NetEase row shows its ne_rec_cover file, no worker job, no Subsonic fallback')
    m = bcmod.BC(tracks=('https://m7.music.126.net/31.flac',), src=0); m.setword(m.recs[0] + O['REC_ID'], bcid)
    iso, state, calls = ne_stubs(m, {bcid}, cover=(0, None)); m.open()
    expect(m.bmp() is None and not m.paint(), 'bigcover: a waiting NetEase cover shows stock\'s page')
    for _ in range(3): m.tick()
    expect(len(calls['cover']) >= 4, 'bigcover: the pending NetEase cover is asked again each tick')
    state['cover'] = (1, SV); m.present.add(SV); m.images['file://' + SV] = (168, 168, bcmod.rgba(168, 168, lambda x, y: (20, 200, 90))); m.load_image = 0
    m.tick()
    expect(m.bmp() is not None and set(m.pixels(m.bmp())) == {bcmod.word_of((20, 200, 90))}, 'bigcover: the cover lands and is fitted')
    m = bcmod.BC(tracks=('https://m7.music.126.net/32.flac',), src=0); m.setword(m.recs[0] + O['REC_ID'], bcid)
    iso, state, calls = ne_stubs(m, {bcid}, cover=(-1, None)); m.open()
    n = len(calls['cover']); m.tick(); m.tick(10000)
    expect(m.bmp() is None and len(calls['cover']) == n and not [c for c in m.calls if c[0] == 'cc_build_open'],
           'bigcover: a NetEase track with no cover gives up without touching the worker')

    # -- 4. queuepage: NetEase rows/header use ne_rec_thumb, never the library album cache file
    NT = '/mnt/mmc/.m1plus/ne-art/qq-250.jpg'
    qid = 0x60000040
    m = qpmod.queue_machine(n=3, pos=0)
    ids3 = [qid + i for i in range(3)]
    for i, r in enumerate(m.songs):
        m.setword(r + O['REC_ID'], ids3[i]); m.setword(r + O['REC_PATH'], m.cstr(f'https://m7.music.126.net/q{i}.flac'))
    m.ptype = O['CLASS_ARTISTS']; m.top_main = m.window
    iso, state, calls = ne_stubs(m, set(ids3), thumb=(1, NT))
    m.present.add(NT); m.images['file://' + NT] = (8, 8, bytes((40, 80, 120, 255)) * 64); m.load_image = 0
    r, ocalls = qpmod.open_queue(m)
    expect(r == 0, f'queue page opens on a NetEase queue ({r})')
    m.calls = []; qpmod.paint(m); qpmod.finish_loading(m); qpmod.tick(m)
    loaded = [u for u in m.loads if u.startswith('file://')]
    expect(loaded and 'file://' + NT in loaded and ('file://' + m.cover_paths[0]) not in loaded
           and not [c for c in m.calls if c[0] == 'sba_rec_cover'] and calls['thumb'],
           f'queuepage: NetEase covers come from ne_rec_thumb, never the library album cache ({sorted(set(loaded))}, {calls["thumb"][:3]})')
    qpmod.destroy(m)
    # pending thumb stays placeholder then loads
    m = qpmod.queue_machine(n=3, pos=0)
    for i, r in enumerate(m.songs):
        m.setword(r + O['REC_ID'], ids3[i]); m.setword(r + O['REC_PATH'], m.cstr(f'https://m7.music.126.net/q{i}.flac'))
    m.ptype = O['CLASS_ARTISTS']; m.top_main = m.window
    iso, state, calls = ne_stubs(m, set(ids3), thumb=(0, None))
    r, _ = qpmod.open_queue(m); assert r == 0
    m.loads = []; m.calls = []; qpmod.paint(m); qpmod.finish_loading(m); qpmod.tick(m)
    expect(not [u for u in m.loads if u.startswith('file://')], 'queuepage: a pending NetEase thumb loads no library file (placeholder)')
    state['thumb'] = (1, NT); m.present.add(NT); m.images['file://' + NT] = (8, 8, bytes((40, 80, 120, 255)) * 64); m.load_image = 0
    n0 = len(calls['thumb']); m.calls = []; qpmod.tick(m); qpmod.paint(m); qpmod.finish_loading(m)
    expect('file://' + NT in m.loads and len(calls['thumb']) > n0, 'queuepage: the tick asks ne_rec_thumb again and decodes it once it lands')
    qpmod.destroy(m)

    # -- 5. Control Center: NetEase hides the star and never writes myfav
    ccid = 0x60000050
    m = ptmod.CC(); iso, state, calls = ne_stubs(m, {ccid}, cover=(-1, None))
    m.open(); t = m.record(title='A', artist='B', path='https://m7.music.126.net/50.flac', rid=ccid); m.play([t], 0); m.play_status = 2
    m.calls = []; m.swipe_to(1)
    expect(m.hidden('pod_cc2_fav') and m.cimg('pod_cc2_fav') == 'drop_cc_fav_off'
           and not [c for c in m.calls if c[0] in ('checkFavExist', 'addMyFav', 'deleteMusicFromFav')],
           'Control Center: a NetEase row hides the star and asks no myfav')
    m.calls = []; m.fire('pod_cc2_fav')
    expect(not m.fav_rows, 'Control Center: a tap on the hidden star writes no favourite')

    # -- 6. More sheet: NetEase disables Find Cover & Lyrics, Add to playlist and Delete
    pmid = 0x60000060
    m = pmmod.PM(); iso, state, calls = ne_stubs(m, {pmid})
    m.play([m.record(path='https://m7.music.126.net/60.flac', title='T', artist='A', rid=pmid)], 0)
    m.open(); m.calls = []; m.click_more()
    dim = [c for c in m.calls if c[0] == 'widget_set_opacity' and c[1] in (m.rows[pmmod.ART], m.rows[pmmod.ADD], m.rows[pmmod.DELETE]) and c[2] == 100]
    expect(not m.live(pmmod.ART) and not m.live(pmmod.ADD) and not m.live(pmmod.DELETE) and len(dim) >= 3,
           f'More: NetEase dims and disables Find Cover & Lyrics, Add to playlist and Delete ({dim})')
    m.calls = []; m.call(PSYMS['pm_on_art'], a0=m.dialog, a1=0, count=2_000_000)
    expect('onlineart_open' not in [c[0] for c in m.calls] and ('window_close', m.dialog) not in m.calls, 'More: Find Cover & Lyrics opens nothing for NetEase')
    m.calls = []; r = _s32(m.call(PSYMS['pm_on_addpl'], a0=m.dialog, a1=0, count=4_000_000))
    expect(r == O['RET_STOP'] and not [c for c in m.calls if c[0] in ('player_addplayList', 'picker_open_rec', 'window_close')], 'More: Add to playlist is refused for a NetEase stream')
    m.calls = []; r = _s32(m.call(PSYMS['pm_on_delete'], a0=m.dialog, a1=0, count=4_000_000))
    expect(r == O['RET_STOP'] and not [c for c in m.calls if c[0] in ('delete_playqueue_file', 'confirm')], 'More: Delete is refused for a NetEase stream')

    # -- 7. Online Art refuses NetEase and generic HTTP stream paths
    oaid = 0x60000070
    m = oamod.AM(oamod.OA.Site()); iso, state, calls = ne_stubs(m, {oaid})
    m.play([m.record(path='https://m7.music.126.net/70.flac', title='T', artist='A', rid=oaid)], 0)
    expect(m.call(PSYMS['onlineart_can'], count=2_000_000) == 0 and _s32(m.call(PSYMS['onlineart_open'], count=4_000_000)) == -1
           and not [c for c in m.calls if c[0] == 'window_open'], 'Online Art refuses a NetEase track (no local file)')
    m2 = oamod.AM(oamod.OA.Site()); iso2, st2, cl2 = ne_stubs(m2, set())
    m2.play([m2.record(path='https://example.com/stream.mp3', title='T', artist='A', rid=5)], 0)
    expect(m2.call(PSYMS['onlineart_can'], count=2_000_000) == 0 and _s32(m2.call(PSYMS['onlineart_open'], count=4_000_000)) == -1,
           'Online Art refuses any HTTP stream path, not a local folder')

    # -- 8. hook 28 (play history): a NetEase stream writes no recent/often row, a local file does
    m = Machine(); iso = _Iso(m); pr = []
    iso.add_addr(FUNCTIONS['add_playrecord'][2], 'add_playrecord', lambda mm, a0, a1, a2, a3: (pr.append(1), 7)[1])
    m.play([m.record(path='https://m7.music.126.net/80.flac', rid=0x60000080)], 0)
    expect(m.call(PSYMS['sbs_play_record'], count=4_000_000) == 0 and not pr, 'hook 28 writes nothing for a NetEase HTTP row')
    m.play([m.record(path=f'{NE_AUDIO_DIR}/1040.flac', rid=0x60000081)], 0)
    expect(m.call(PSYMS['sbs_play_record'], count=4_000_000) == 0 and not pr, 'hook 28 writes nothing for a local NetEase cache path')
    m.play([m.record(path='/mnt/mmc/Music/a.flac', rid=8)], 0)
    expect(m.call(PSYMS['sbs_play_record'], count=4_000_000) == 7 and pr == [1], 'hook 28 still writes a local track')

    # -- 9. scrobble: record tags in the log line, no URL/token; no local listening history or Queue History
    scid = 0x60000090
    url = 'https://m7.music.126.net/90.flac?token=MUSIC_U-secret'
    m = scmod.machine(history=True)
    r = m.record(album='NE Album', artist='NE Artist', path=url, title='NE Title', name='NE Title.flac', rid=scid)
    m.setword(r + O['REC_TRACK'], 7); m.play([r], 0)
    scmod.note(m, r, 0, 300); scmod.play(m, r, 1, 150, 300)
    lines = scmod.lines(m)
    expect(len(lines) == 1 and lines[0].startswith('NE Artist\tNE Album\tNE Title\t7\t300\tL\t')
           and 'http' not in lines[0] and 'MUSIC_U' not in lines[0] and '\t' not in lines[0].split('\t')[-2],
           f'scrobble: record tags only, no URL/MUSIC_U in the log line ({lines})')
    hist = [p for p in m.fs if p.startswith('/mnt/mmc/.m1plus/listens/')]
    expect(not hist and '/mnt/mmc/.m1plus/queue-history' not in m.fs,
           f'scrobble: sc.local=0 writes neither local listening history nor Queue History ({hist})')
    # cached local NetEase audio is not local history either: no scrobble log, listens, Queue History or Recent shelf
    mc = scmod.machine(history=True)
    rc = mc.record(album='NE Album', artist='NE Artist', path=f'{NE_AUDIO_DIR}/90.flac', title='NE Cached', name='90.flac', rid=scid + 1)
    mc.play([rc], 0); mc.calls = []
    scmod.note(mc, rc, 0, 300); scmod.play(mc, rc, 1, 160, 300)
    expect(scmod.LOG not in mc.fs and not [p for p in mc.fs if p.startswith('/mnt/mmc/.m1plus/listens/')]
           and '/mnt/mmc/.m1plus/queue-history' not in mc.fs and 'get_playtimeandlength' not in mc.names(),
           'a cached NetEase local path writes no scrobble log, listening history or Queue History (and the player is not asked)')
    mr = rcmod.plain_machine()
    tr = mr.record(album='NE Album', artist='NE Artist', path=f'{NE_AUDIO_DIR}/91.flac', title='NE Cached', name='91.flac')
    mr.calls = []
    r = mr.call(PSYMS['recent_note'], a0=tr, count=3_000_000)
    card_io = [c for c in mr.calls if c[0] in ('open', 'write', 'rename', 'mkdir', 'fsync', 'unlink') and not {rcmod.SCROBBLE_SET, rcmod.HISTORY_SET} & set(c[1:2])]
    expect(r == 0 and rcmod.RECENT not in mr.fs and not card_io,
           f'a cached NetEase local path is not recorded on the Recently Played shelf ({card_io})')

    # -- 10. lifecycle stays: local/Subsonic/Radio new starts deactivate the NetEase queue
    m, specs, recs = _session([3200, 3201], now=1000); m.play(recs, 0); m.play_status = 2
    m.play([m.record(rid=91, path='/mnt/mmc/local.flac', title='Local')], 0)
    m.call(PSYMS['ne_play_step'], a0=1500, count=80_000_000)
    removed = any(c[0] == 'timer_remove' for c in m.calls)
    expect(m.call(PSYMS['ne_rec_ours'], a0=recs[0], count=1_000_000) == 0 and removed,
           'a local start replaces the NetEase queue and deactivates it')
    ms, _, recss = _session([3202, 3203], now=1000); ms.play(recss, 0); ms.play_status = 2
    ms.play([ms.record(rid=-5, path='http://nd.example/stream', title='SB')], 0)
    ms.call(PSYMS['ne_play_step'], a0=1500, count=80_000_000)
    removed = any(c[0] == 'timer_remove' for c in ms.calls)
    expect(ms.call(PSYMS['ne_rec_ours'], a0=recss[0], count=1_000_000) == 0 and removed,
           'a Subsonic start replaces the NetEase queue and deactivates it')
    mr, _, recsr = _session([3204, 3205], now=1000); mr.play(recsr, 0); mr.radio = 1
    mr.call(PSYMS['ne_play_step'], a0=1500, count=80_000_000)
    removed = any(c[0] == 'timer_remove' for c in mr.calls)
    expect(mr.call(PSYMS['ne_rec_ours'], a0=recsr[0], count=1_000_000) == 0 and removed,
           'Radio start deactivates the NetEase queue')


def review_fix_tests(ctx):
    """Regression tests for the code review findings: result ownership, login safety, failed covers, browse likes, returned level and parser bounds."""
    expect = ctx.expect
    K_ACCOUNT_LOGIN = 11
    prof = _body({'code': 200, 'profile': {'userId': '42', 'nickname': 'Nick', 'vipType': 3}, 'account': {'id': 42}})
    JAR = 'MUSIC_U=old; __csrf=oldc'

    def take_match(m, kind, gen):
        out = m.alloc(RES_SIZE); m.u.mem_write(out, bytes(RES_SIZE))
        if m.call(PSYMS['ne_api_take_match'], a0=kind, a1=gen, a2=out, count=5_000_000) != 1: return None
        r = (m.word(out), m.word(out + 4), _s32(m.word(out + 8)))
        m.call(PSYMS['ne_result_free'], a0=out, count=2_000_000)
        return r

    # 1. the result ring evicts the oldest result instead of dropping the newest; match/drop preserve order and ownership
    m = api_m([prof] * 8)
    for g in range(1, 8): expect(s32(m.call(PSYMS['ne_api_account'], a0=g, count=2_000_000)) == NE_OK, f'account job {g} queues')
    for _ in range(7): expect(m.call(PSYMS['ne_api_step'], count=200_000_000) == 1, 'account job runs')
    expect(s32(m.call(PSYMS['ne_api_account'], a0=8, count=2_000_000)) == NE_OK and m.call(PSYMS['ne_api_step'], count=200_000_000) == 1,
           'the eighth result is produced when the ring is full')
    expect(take_match(m, K_ACCOUNT, 1) is None, 'the oldest result is evicted when the ring is full')
    expect(take_match(m, K_ACCOUNT, 8) == (K_ACCOUNT, 8, NE_OK), 'the newest result is kept even after filling the ring')
    rest = [api_take(m) for _ in range(6)]
    expect([r['gen'] for r in rest if r] == [2, 3, 4, 5, 6, 7], f'the remaining results stay in order ({[r["gen"] for r in rest if r]})')

    m = api_m([prof, prof, prof])
    m.call(PSYMS['ne_api_account'], a0=20, count=2_000_000); m.call(PSYMS['ne_api_account'], a0=21, count=2_000_000)
    m.call(PSYMS['ne_api_account'], a0=22, count=2_000_000)
    for _ in range(3): m.call(PSYMS['ne_api_step'], count=200_000_000)
    m.call(PSYMS['ne_api_drop'], a0=K_ACCOUNT, a1=20, count=1_000_000)
    r = take_match(m, K_ACCOUNT, 22)
    expect(r == (K_ACCOUNT, 22, NE_OK), 'match takes the requested generation without consuming earlier ones')
    r2 = api_take(m)
    expect(r2 and r2['gen'] == 21, f'another consumer result was not discarded ({r2})')

    # queued and in-flight jobs are cancelled by drop, not just their results
    m = api_m([prof, prof])
    m.call(PSYMS['ne_api_account'], a0=30, count=2_000_000); m.call(PSYMS['ne_api_account'], a0=31, count=2_000_000)
    m.call(PSYMS['ne_api_drop'], a0=K_ACCOUNT, a1=30, count=1_000_000)
    expect(m.call(PSYMS['ne_api_step'], count=200_000_000) == 1 and len(m.site.reqs) == 1
           and api_take(m)['gen'] == 31 and m.call(PSYMS['ne_api_step'], count=1_000_000) == 0,
           'drop removes the matching queued job before it reaches the network')
    m = api_m([])
    fired = {'n': 0}
    def cancelling_answer(req):
        def xfer(url, sent, total):
            if not fired['n']:
                fired['n'] = 1
                m.nested(PSYMS['ne_api_drop'], K_ACCOUNT, 40)
        return {'rc': 0, 'code': 200, 'body': prof['body'], 'xfer': xfer}
    m.site.answers = [cancelling_answer]
    m.call(PSYMS['ne_api_account'], a0=40, count=2_000_000)
    expect(m.call(PSYMS['ne_api_step'], count=200_000_000) == 1 and fired['n'] == 1
           and api_take(m) is None and len(m.site.reqs) == 1,
           'drop cancels an in-flight request through the transfer callback and discards its result')

    # 2. browse account and login account have distinct result kinds, and same-kind different-gen matching is exact
    m = api_m([prof, prof])
    m.call(PSYMS['ne_api_account'], a0=5, count=2_000_000); m.call(PSYMS['ne_api_account_login'], a0=5, count=2_000_000)
    for _ in range(2): m.call(PSYMS['ne_api_step'], count=200_000_000)
    expect(take_match(m, K_ACCOUNT_LOGIN, 5) == (K_ACCOUNT_LOGIN, 5, NE_OK)
           and take_match(m, K_ACCOUNT, 5) == (K_ACCOUNT, 5, NE_OK),
           'browse and login account results are delivered to their own consumers')

    # 3. login key/poll requests omit saved login cookies but keep device cookies
    for fn, ans, args in (('ne_api_key', {'rc': 0, 'code': 200, 'body': b'{"code":200,"unikey":"kc"}'}, (4,)),
                          ('ne_api_poll_qr', {'rc': 0, 'code': 200, 'body': b'{"code":801}'}, None)):
        mm = api_m([ans], jar=JAR)
        if fn == 'ne_api_key':
            mm.call(PSYMS[fn], a0=4, count=2_000_000)
        else:
            mm.call(PSYMS[fn], a0=mm.cstr('kc'), a1=4, count=2_000_000)
        mm.call(PSYMS['ne_api_step'], count=100_000_000)
        ck = cookie_in(mm.site.reqs[0])
        expect('MUSIC_U' not in ck and '__csrf' not in ck and ck.get('_ntes_nuid'), f'{fn}: login cookies omitted, device cookies kept ({sorted(ck)})')
        expect(api_take(mm) is not None, f'{fn}: result still delivered on a first login flow')

    # 4. a stale poll cannot commit a late 803 after a new key flow starts
    ok803 = {'rc': 0, 'code': 200, 'body': b'{"code":803}', 'head': ['Set-Cookie: MUSIC_U=secret-u; Path=/']}
    m = api_m([ok803, {'rc': 0, 'code': 200, 'body': b'{"code":200,"unikey":"new"}'}], jar=JAR)
    g0 = m.call(PSYMS['ne_auth_gen'], count=100000)
    m.call(PSYMS['ne_api_poll_qr'], a0=m.cstr('old'), a1=1, count=2_000_000)
    m.call(PSYMS['ne_api_key'], a0=2, count=2_000_000)
    m.call(PSYMS['ne_api_step'], count=100_000_000)
    expect(m.fs.get(NE_COOKIE) == JAR.encode() and m.call(PSYMS['ne_api_logged_in'], count=1_000_000) == 1
           and m.call(PSYMS['ne_auth_gen'], count=100000) == g0, 'a stale poll result is ignored with no cookie/auth generation change')
    m.call(PSYMS['ne_api_step'], count=100_000_000)
    r = api_take(m)
    expect(r and r['kind'] == K_KEY and r['gen'] == 2, f'the new key result still arrives ({r})')

    # 5. a failed cookie save leaves the old jar/gen in memory and on the card
    m = api_m([ok803], jar=JAR); g0 = m.call(PSYMS['ne_auth_gen'], count=100000)
    m.fail.add(('write', NE_COOKIE + '.tmp'))
    m.call(PSYMS['ne_api_poll_qr'], a0=m.cstr('kc'), a1=2, count=2_000_000); m.call(PSYMS['ne_api_step'], count=100_000_000)
    r = api_take(m)
    expect(r and r['code'] == NE_ERR and m.fs.get(NE_COOKIE) == JAR.encode()
           and m.call(PSYMS['ne_api_logged_in'], count=1_000_000) == 1
           and m.call(PSYMS['ne_auth_gen'], count=100000) == g0,
           f'a failed 803 save keeps the old cookie in memory and on the card ({r})')
    m = api_m([prof], jar=JAR); m.fs[NE_IMPORT] = b'Cookie: MUSIC_U=imported-u; __csrf=ic\r\n'
    g0 = m.call(PSYMS['ne_auth_gen'], count=100000); m.fail.add(('write', NE_COOKIE + '.tmp'))
    m.call(PSYMS['ne_api_import'], a0=3, count=2_000_000); m.call(PSYMS['ne_api_step'], count=100_000_000)
    r = api_take(m)
    expect(r and r['code'] == NE_ERR and m.fs.get(NE_COOKIE) == JAR.encode() and NE_IMPORT in m.fs
           and m.call(PSYMS['ne_api_logged_in'], count=1_000_000) == 1
           and m.call(PSYMS['ne_auth_gen'], count=100000) == g0,
           f'a failed import save keeps the source file and old session ({r})')

    # 6. the logged account view surfaces guard failures
    m = login_m([], jar=JAR); m.wifi = -1
    rr, tick = login_open(m)
    expect(rr == 0 and m.call(PSYMS['nelogin_state'], count=100000) == NL_ERROR and status_now(m) == 'No Wi-Fi'
           and shows(m, 'ne_login_status') and shows(m, 'ne_login_retry') and shows(m, 'ne_login_import')
           and not shows(m, 'ne_login_nick') and not shows(m, 'ne_login_logout'),
           f'a guard failure while opening the account view shows the reason ({status_now(m)})')

    # 7. failed covers and non-HTTPS cover URLs are not retried forever
    m = api_m([{'rc': 0, 'code': 500, 'body': b''}])
    pth = m.alloc(128)
    u = 'https://p1.music.126.net/fail-cover.jpg'
    expect(_s32(m.call(PSYMS['ne_cover_get'], a0=m.cstr(u), a1=0, a2=pth, a3=128, count=2_000_000)) == 0, 'a missing cover queues once')
    m.call(m.thread[0], a0=m.thread[1], count=1 << 30)
    expect(_s32(m.call(PSYMS['ne_cover_get'], a0=m.cstr(u), a1=0, a2=pth, a3=128, count=2_000_000)) == -2
           and len(m.site.reqs) == 1, 'a failed cover reports busy (-2) and is not queued again')
    m = api_m([]); pth = m.alloc(128)
    expect(_s32(m.call(PSYMS['ne_cover_get'], a0=m.cstr('http://p1.music.126.net/a.jpg'), a1=0, a2=pth, a3=128, count=2_000_000)) == -1
           and m.thread is None and not m.site.reqs, 'a non-HTTPS cover URL is refused before queueing')

    # cached and general bad-cover backoff entries are independent
    m = api_m([{'rc': 0, 'code': 500, 'body': b''},
               {'rc': 0, 'code': 200, 'body': b'\xff\xd8\xff\xe0' + b'g' * 32, 'ctype': 'image/jpeg'}])
    pc, pg = m.alloc(128), m.alloc(128)
    u = 'https://p1.music.126.net/fail-cached.jpg'
    expect(_s32(m.call(PSYMS['ne_cached_cover_get'], a0=m.cstr(u), a1=pc, a2=128, count=2_000_000)) == 0, 'a missing cached cover queues once')
    m.call(m.thread[0], a0=m.thread[1], count=1 << 30)
    expect(_s32(m.call(PSYMS['ne_cached_cover_get'], a0=m.cstr(u), a1=pc, a2=128, count=2_000_000)) == -2 and len(m.site.reqs) == 1,
           'a failed cached cover backs off busy and is not queued again')
    expect(_s32(m.call(PSYMS['ne_cover_get'], a0=m.cstr(u), a1=0, a2=pg, a3=128, count=2_000_000)) == 0,
           'a failed cached cover does not suppress the general cover backoff')
    m.call(m.thread[0], a0=m.thread[1], count=1 << 30)
    expect(m.read_cstr(pg) in m.fs and len(m.site.reqs) == 2, 'the general cover downloads after the cached cover failure')
    m = api_m([{'rc': 0, 'code': 500, 'body': b''},
               {'rc': 0, 'code': 200, 'body': b'\xff\xd8\xff\xe0' + b'h' * 32, 'ctype': 'image/jpeg'}])
    pc, pg = m.alloc(128), m.alloc(128)
    v = 'https://p1.music.126.net/fail-general.jpg'
    expect(_s32(m.call(PSYMS['ne_cover_get'], a0=m.cstr(v), a1=0, a2=pg, a3=128, count=2_000_000)) == 0, 'a missing general cover queues once')
    m.call(m.thread[0], a0=m.thread[1], count=1 << 30)
    expect(_s32(m.call(PSYMS['ne_cover_get'], a0=m.cstr(v), a1=0, a2=pg, a3=128, count=2_000_000)) == -2 and len(m.site.reqs) == 1,
           'a failed general cover backs off busy and is not queued again')
    expect(_s32(m.call(PSYMS['ne_cached_cover_get'], a0=m.cstr(v), a1=pc, a2=128, count=2_000_000)) == 0,
           'a failed general cover does not suppress the cached cover backoff')
    m.call(m.thread[0], a0=m.thread[1], count=1 << 30)
    expect(m.read_cstr(pc) in m.fs and len(m.site.reqs) == 2, 'the cached cover downloads after the general cover failure')

    # 8. browse like pending rollback survives a session end; browse state clears on auth changes
    m, specs, recs = _session([2700], now=1000)
    like_rec = m.record(rid=0x7e000000, name='browse-song-1')
    m.site.answers = [{'rc': 0, 'code': 500, 'body': b''}]; m.site.reqs.clear()
    expect(_s32(m.call(PSYMS['ne_like_toggle'], a0=like_rec, count=5_000_000)) == 1, 'browse like is optimistic')
    m.call(PSYMS['ne_api_step'], count=100_000_000)
    m.call(PSYMS['ne_play_stop'], count=2_000_000)
    m.call(PSYMS['ne_play_step'], a0=1500, count=80_000_000)
    failed_toasts = toasts(m); liked = m.call(PSYMS['ne_rec_liked'], a0=like_rec, count=1_000_000)
    expect(liked == 0 and 'Try Again' in failed_toasts,
           f'a failed browse like rolls back and toasts even after the playback session ended ({failed_toasts})')
    m, specs, recs = _session([2701], now=1000)
    like_rec = m.record(rid=0x7e000000, name='browse-song-2')
    m.site.answers = [{'rc': 0, 'code': 200, 'body': b'{"code":200}'}]
    expect(_s32(m.call(PSYMS['ne_like_toggle'], a0=like_rec, count=5_000_000)) == 1, 'browse like starts before logout')
    m.call(PSYMS['ne_api_step'], count=100_000_000); m.call(PSYMS['ne_play_step'], a0=1200, count=80_000_000)
    expect(m.call(PSYMS['ne_rec_liked'], a0=like_rec, count=1_000_000) == 1, 'browse like state exists for the current account')
    m.site.answers = [{'rc': 0, 'code': 200, 'body': b'{"code":200}'}]
    m.call(PSYMS['ne_api_logout'], a0=50, count=2_000_000); m.call(PSYMS['ne_api_step'], count=100_000_000)
    m.call(PSYMS['ne_play_step'], a0=1600, count=80_000_000)
    expect(m.call(PSYMS['ne_rec_liked'], a0=like_rec, count=1_000_000) == 0,
           'browse liked state is cleared after logout/auth generation change')

    # 9. an active session whose queue is empty right after preparation does not leak its timer
    m = play_m([_url_answer(['2800'])]); rows = _rows_buf(m, _specs([2800]))
    expect(_s32(m.call(PSYMS['ne_play_start'], a0=rows, a1=1, a2=0, a3=0, count=20_000_000)) == 0, 'prep starts')
    expect(_prep_run(m, 1000) and m.played is not None, 'prep finishes')
    m.calls = []
    m.call(PSYMS['ne_play_step'], a0=1500, count=80_000_000)
    removed = any(c[0] == 'timer_remove' for c in m.calls)
    expect(m.call(PSYMS['ne_rec_ours'], a0=m.played[0][0], count=1_000_000) == 0 and removed,
           'an empty live queue deactivates the session and timer on the first tick')

    # 10. returned level accessor and parser hardening
    m, specs, recs = _session([2900], extra={'2900': {'level': 'jyeffect'}}, now=1000)
    buf = m.alloc(16)
    expect(m.call(PSYMS['ne_rec_level'], a0=recs[0], a1=buf, a2=16, count=2_000_000) == 1 and m.read_cstr(buf) == 'jyeffect',
           'the prepared queue slot exposes the actual returned level')
    m0 = Machine()
    expect(_s32(m0.call(PSYMS['ne_parse_login_code'], a0=m0.cstr('{"code":999999999999999999999999}'), a1=35, count=10_000_000)) == 2147483647
           and _s32(m0.call(PSYMS['ne_parse_login_code'], a0=m0.cstr('{"code":"999999999999999999999999"}'), a1=37, count=10_000_000)) == 2147483647,
           'huge signed numeric codes saturate instead of overflowing')
    m = api_m([_body({'code': 200, 'playlist': [
        {'id': 1, 'name': 'OwnSub', 'userId': 42, 'subscribed': True, 'specialType': 0},
        {'id': 2, 'name': 'Fav', 'userId': 7, 'subscribed': True, 'specialType': 0}]})])
    m.call(PSYMS['ne_api_rows'], a0=NE_SCOPE_PLAYLISTS, a1=m.cstr('42'), a2=0, a3=1, count=2_000_000)
    m.call(PSYMS['ne_api_step'], count=200_000_000)
    r = api_take(m)
    expect([(x['title'], bool(x['flags'] & NE_ROW_OWNED), bool(x['flags'] & NE_ROW_SUBSCRIBED)) for x in r['rows']]
           == [('OwnSub', True, False), ('Fav', False, True)],
           f'playlist owned/subscribed classification uses the account uid ({[(x["title"], x["flags"]) for x in r["rows"]]})')
    m = api_m([_body({'code': 200, 'songs': []})])
    expect(s32(m.call(PSYMS['ne_api_rows'], a0=NE_SCOPE_ALBUM_TRACKS, a1=m.cstr('77/88'), a2=0, a3=1, count=2_000_000)) == NE_ERR
           and m.call(PSYMS['ne_api_step'], count=1_000_000) == 0 and not m.site.reqs,
           'an unsafe album id is refused before queueing')
    expect(s32(m.call(PSYMS['ne_api_rows'], a0=NE_SCOPE_ALBUM_TRACKS, a1=m.cstr('77'), a2=0, a3=1, count=2_000_000)) == NE_OK
           and m.call(PSYMS['ne_api_step'], count=200_000_000) == 1 and m.site.reqs[0]['url'].endswith('/api/v1/album/77'),
           f'a valid album id requests /api/v1/album/77 ({m.site.reqs[0]["url"]})')


def lyric_tests(ctx):
    """NetEase synced lyrics: response parsing, async fetch/cache, retry, hook 49 access and reload of stock rows."""
    expect = ctx.expect

    def lyric_session(ids, answers=None, label='a lyric session starts'):
        mm = play_m([_url_answer([str(i) for i in ids])], cls=LyricMachine)
        mm.handlers[pod.FUNCTIONS['mclLoadExLyric'][2]] = 'mclLoadExLyric'
        mm.handlers[PSYMS['ly_reload']] = 'ly_reload'
        rows = _rows_buf(mm, _specs(ids))
        ok = _s32(mm.call(PSYMS['ne_play_start'], a0=rows, a1=len(ids), a2=0, a3=0, count=20_000_000)) == 0 and _prep_run(mm, 1000) and mm.played is not None
        expect(ok, label)
        recs = list(mm.played[0]) if mm.played else []
        if recs:
            mm.play(recs, 0)
            mm.call(PSYMS['ne_lyric_request_current'], count=5_000_000)
        mm.site.reqs.clear(); mm.site.answers = answers
        return mm, recs

    def ask(mm):
        return mm.call(PSYMS['ne_lyric_request_current'], count=5_000_000)

    # pure parser: lrc.lyric JSON string decoded, empty/absent text is no lyrics
    m = Machine()
    out = m.alloc(256)
    j = '{"code":200,"lrc":{"version":1,"lyric":"[00:00.00] Hello\\r\\n[00:02.50] \\u4f60\\u597d \\ud83c\\udfb5\\u000d\\u000a[00:03.00] by"}}'
    r = _s32(m.call(PSYMS['ne_parse_lyric'], a0=m.cstr(j), a1=len(j.encode()), a2=out, a3=256, count=10_000_000))
    expect(r > 0 and _utf8(m, out) == '[00:00.00] Hello\n[00:02.50] 你好 🎵\n[00:03.00] by',
           f'lrc.lyric is JSON-decoded into UTF-8 with line feeds kept ({_utf8(m, out)!r})')
    for empty in ('{"code":200,"lrc":{"version":0,"lyric":""}}', '{"code":200}', '{"code":200,"lrc":{}}', '{"code":200,"lrc":null}', '{"code":200,"lrc":{"lyric":" \\n\\t "}}'):
        expect(_s32(m.call(PSYMS['ne_parse_lyric'], a0=m.cstr(empty), a1=len(empty), a2=out, a3=256, count=10_000_000)) == 0,
               f'no lyric text is 0 ({empty})')
    j = '{"code":200,"lrc":{"lyric":"ab\\ud83c\\udfb5cd"}}'
    r = _s32(m.call(PSYMS['ne_parse_lyric'], a0=m.cstr(j), a1=len(j), a2=out, a3=5, count=10_000_000))
    expect(r == 2 and m.read_cstr(out) == 'ab', f'a small cap cuts on a character boundary ({r}, {m.read_cstr(out)!r})')
    j = '{"code":200,"lrc":{"lyric":"[00:00.00]AAAAAAAA\\n[00:01.00]BBBB\\n"}}'
    r = _s32(m.call(PSYMS['ne_parse_lyric'], a0=m.cstr(j), a1=len(j), a2=out, a3=25, count=10_000_000))
    expect(r == 19 and m.read_cstr(out) == '[00:00.00]AAAAAAAA\n', f'a cut keeps whole lines ({r}, {m.read_cstr(out)!r})')
    for bad in ('<html>', '{"code":200', '{}', '{"code":200,"lrc":123}', '{"code":200,"lrc":{"lyric":123}}', '{"code":200,"lrc":{"lyric":"x"}'):
        expect(_s32(m.call(PSYMS['ne_parse_lyric'], a0=m.cstr(bad), a1=len(bad), a2=out, a3=256, count=10_000_000)) == -1,
               f'a malformed answer is -1 ({bad!r})')

    # worker: request shape, cached file with BOM, result song id; empty lyric is NE_NOLYRICS and writes no file
    lrc = '[00:00.00] First line\n[00:02.50] 第二句\n'
    body = _body({'code': 200, 'lrc': {'version': 1, 'lyric': lrc}})
    m = api_m([body])
    rr = _s32(m.call(PSYMS['ne_api_lyric'], a0=m.cstr('186016'), a1=7, count=2_000_000))
    expect(rr == NE_OK and m.call(PSYMS['ne_api_step'], count=120_000_000) == 1, 'the lyric job runs')
    res = api_take(m)
    req = m.site.reqs[0]
    expect(res['kind'] == K_LYRIC and res['gen'] == 7 and res['code'] == NE_OK and res['song_id'] == '186016',
           f'lyric result carries the song id and generation ({res})')
    expect(req['url'] == 'https://interface.music.163.com/api/song/lyric' and form_dict(req) == {'id': '186016', 'lv': '1', 'kv': '1', 'tv': '-1'},
           f'lyric request is the form POST /api/song/lyric ({req["url"]}, {req["form"]})')
    pth = m.alloc(96)
    m.call(PSYMS['ne_lyric_cache_path'], a0=m.cstr('186016'), a1=pth, a2=96, count=2_000_000)
    expect(m.read_cstr(pth).startswith('/mnt/mmc/.m1plus/ne-lyrics/') and m.read_cstr(pth).endswith('.lrc'),
           f'cache path is CARD_DIR/ne-lyrics/<hash>.lrc ({m.read_cstr(pth)})')
    path = m.read_cstr(pth)
    expect(path in m.fs and m.fs[path] == b'\xef\xbb\xbf' + lrc.encode() and m.call(PSYMS['ne_lyric_cache_exists'], a0=m.cstr('186016'), count=2_000_000) == 1,
           'the fetched LRC is cached atomically as UTF-8 with a BOM')
    m2 = api_m([_body({'code': 200, 'lrc': {'version': 0, 'lyric': ''}})])
    m2.call(PSYMS['ne_api_lyric'], a0=m2.cstr('186017'), a1=8, count=2_000_000); m2.call(PSYMS['ne_api_step'], count=120_000_000)
    r2 = api_take(m2)
    p2 = m2.alloc(96); m2.call(PSYMS['ne_lyric_cache_path'], a0=m2.cstr('186017'), a1=p2, a2=96, count=2_000_000)
    expect(r2['code'] == NE_NOLYRICS and r2['song_id'] == '186017' and m2.read_cstr(p2) not in m2.fs,
           f'an empty lyric answer is NE_NOLYRICS with its song id and writes no cache file ({r2})')

    # worker failures and auth errors still carry the song id; malformed and card-write failures are errors, not no-lyrics
    for i, (label, ans, want) in enumerate((
            ('HTTP 500', {'rc': 0, 'code': 500, 'body': b''}, NE_ERR),
            ('malformed lrc', {'rc': 0, 'code': 200, 'body': b'{"code":200,"lrc":123}'}, NE_ERR),
            ('expired login', _body({'code': 301}), NE_AUTH),
            ('blocked', _body({'code': -462}), NE_BLOCKED))):
        sid = f'1870{i}'
        mm = api_m([ans])
        pth = mm.alloc(96); mm.call(PSYMS['ne_lyric_cache_path'], a0=mm.cstr(sid), a1=pth, a2=96, count=2_000_000)
        rr = _s32(mm.call(PSYMS['ne_api_lyric'], a0=mm.cstr(sid), a1=9, count=2_000_000))
        mm.call(PSYMS['ne_api_step'], count=120_000_000)
        res = api_take(mm)
        expect(rr == NE_OK and res and res['kind'] == K_LYRIC and res['gen'] == 9 and res['code'] == want
               and res['song_id'] == sid and mm.read_cstr(pth) not in mm.fs,
               f'{label}: the result keeps the song id and code {want}, with no cache file ({res})')
    mm = api_m([body]); sid = '18709'
    pth = mm.alloc(96); mm.call(PSYMS['ne_lyric_cache_path'], a0=mm.cstr(sid), a1=pth, a2=96, count=2_000_000)
    mm.fail.add(('write', mm.read_cstr(pth) + '.tmp'))
    mm.call(PSYMS['ne_api_lyric'], a0=mm.cstr(sid), a1=10, count=2_000_000); mm.call(PSYMS['ne_api_step'], count=120_000_000)
    res = api_take(mm)
    expect(res and res['code'] == NE_ERR and res['song_id'] == sid and mm.read_cstr(pth) not in mm.fs,
           f'a failed cache write is NE_ERR with the song id and leaves no file ({res})')

    # UI: starts a fetch for the playing NetEase track, retries while offline, reloads stock rows when the cache lands
    m = play_m([_url_answer(['4000'])], cls=LyricMachine)
    m.handlers[pod.FUNCTIONS['mclLoadExLyric'][2]] = 'mclLoadExLyric'
    m.handlers[PSYMS['ly_reload']] = 'ly_reload'
    specs = _specs([4000])
    rows = _rows_buf(m, specs)
    expect(_s32(m.call(PSYMS['ne_play_start'], a0=rows, a1=1, a2=0, a3=0, count=20_000_000)) == 0 and _prep_run(m, 1000) and m.played is not None,
           'a NetEase playback session starts')
    rec = m.played[0][0]
    m.play([rec], 0)
    m.site.answers = [_body({'code': 200, 'lrc': {'version': 1, 'lyric': lrc}})]
    m.site.reqs.clear()
    m.call(PSYMS['ne_play_step'], a0=1400, count=80_000_000)
    expect(m.call(PSYMS['ne_api_step'], count=120_000_000) == 0 and not m.site.reqs,
           'plain playback queues no lyric request before the lyrics page or stock access asks')
    ask(m); m.screen(0)
    m.call(PSYMS['ne_play_step'], a0=1450, count=80_000_000)
    expect(m.call(PSYMS['ne_api_step'], count=120_000_000) == 1
           and any(q['url'].endswith('/api/song/lyric') and form_dict(q)['id'] == '4000' for q in m.site.reqs),
           'wanted lyrics still fetch while the screen is off')
    m.calls = []
    m.call(PSYMS['ne_play_step'], a0=1500, count=80_000_000)
    calls = list(m.calls)
    expect(('mclLoadExLyric',) in calls and ('ly_reload',) in calls and m.u.mem_read(pod.DATA['FORCE_REFRESH'][0], 1)[0] == 1,
           f'when lyrics arrive the playing track is reloaded and the engine invalidated ({calls})')
    p = m.alloc(96); m.call(PSYMS['ne_lyric_cache_path'], a0=m.cstr('4000'), a1=p, a2=96, count=2_000_000)
    cache = m.read_cstr(p)
    expect(cache in m.fs and m.fs[cache].startswith(b'\xef\xbb\xbf[00:00.00] First line'), 'the cache file holds the synced LRC')

    # hook 49 serves the cached file to the stock local .lrc reader; without a cache it leaves stock's result
    buf = m.alloc(0x400); m.u.mem_write(buf, b'/mnt/mmc/stream.LRC\0')
    r = _s32(m.call(PSYMS['ly_lrc_access'], a0=buf, a1=4, count=200_000_000))
    expect(r == 0 and m.read_cstr(buf) == cache, f'hook 49 points the stock reader at the cached NetEase LRC ({r}, {m.read_cstr(buf)})')
    f = m.call(PSYMS['ly_lrc_open'], a0=m.cstr(cache), a1=m.cstr('r'), count=20_000_000)
    expect(f != 0 and cache in m.fs and not any(c[0] == 'unlink' and c[1] == cache for c in m.calls), 'hook 43 opens the cache file directly and leaves it on the card')
    m.fs.pop(cache)
    m.u.mem_write(buf, b'/mnt/mmc/stream.LRC\0')
    expect(_s32(m.call(PSYMS['ly_lrc_access'], a0=buf, a1=4, count=200_000_000)) == -1, 'without cached lyrics hook 49 falls back to stock access')

    # offline: no request until retry time; when Wi-Fi is back a later tick retries; a cached song is not fetched again
    m = play_m([_url_answer(['4001'])], cls=LyricMachine)
    m.handlers[pod.FUNCTIONS['mclLoadExLyric'][2]] = 'mclLoadExLyric'; m.handlers[PSYMS['ly_reload']] = 'ly_reload'
    specs = _specs([4001]); rows = _rows_buf(m, specs)
    expect(_s32(m.call(PSYMS['ne_play_start'], a0=rows, a1=1, a2=0, a3=0, count=20_000_000)) == 0 and _prep_run(m, 1000) and m.played is not None,
           'a second session starts')
    m.play([m.played[0][0]], 0); ask(m); m.site.reqs.clear(); m.site.answers = [_body({'code': 200, 'lrc': {'version': 1, 'lyric': lrc}})]
    m.wifi = -1
    m.call(PSYMS['ne_play_step'], a0=1500, count=80_000_000)
    m.wifi = 4
    m.call(PSYMS['ne_play_step'], a0=6499, count=80_000_000)
    expect(not m.site.reqs, 'a guard failure does not request lyrics before the retry time')
    m.call(PSYMS['ne_play_step'], a0=6500, count=80_000_000)
    expect(m.call(PSYMS['ne_api_step'], count=120_000_000) == 1, 'the retry after five seconds queues the lyric worker when online')
    expect(any(q['url'].endswith('/api/song/lyric') and form_dict(q)['id'] == '4001' for q in m.site.reqs),
           'the retry after five seconds asks again when online')
    m.call(PSYMS['ne_play_step'], a0=7000, count=80_000_000)
    p = m.alloc(96); m.call(PSYMS['ne_lyric_cache_path'], a0=m.cstr('4001'), a1=p, a2=96, count=2_000_000)
    cache = m.read_cstr(p)
    expect(cache in m.fs, 'the retried lyric is cached')
    nreq = len(m.site.reqs)
    m.call(PSYMS['ne_play_step'], a0=7500, count=80_000_000)
    m.call(PSYMS['ne_play_step'], a0=8000, count=80_000_000)
    expect(len(m.site.reqs) == nreq and m.call(PSYMS['ne_api_step'], count=120_000_000) == 0, 'a song with cached lyrics is not requested again')

    # track switch: the queued old lyric job is cancelled; the new song's job runs and reloads the new song
    m = play_m([_url_answer(['4100', '4101'])], cls=LyricMachine)
    m.handlers[pod.FUNCTIONS['mclLoadExLyric'][2]] = 'mclLoadExLyric'; m.handlers[PSYMS['ly_reload']] = 'ly_reload'
    specs = _specs([4100, 4101]); rows = _rows_buf(m, specs)
    expect(_s32(m.call(PSYMS['ne_play_start'], a0=rows, a1=2, a2=0, a3=0, count=20_000_000)) == 0 and _prep_run(m, 1000) and m.played is not None,
           'a two-track session starts')
    recs = m.played[0]; m.play(recs, 0); ask(m); m.site.reqs.clear()
    lrc2 = '[00:00.00] Second song\n[00:03.00] line two\n'
    m.site.answers = [_body({'code': 200, 'lrc': {'version': 1, 'lyric': lrc2}})]
    m.call(PSYMS['ne_play_step'], a0=1500, count=80_000_000)   # queues song 4100
    m.play(recs, 1); ask(m)                                     # switch to 4101 before the worker runs
    m.call(PSYMS['ne_play_step'], a0=2000, count=80_000_000)   # queues 4101 and cancels 4100's queued job
    expect(m.call(PSYMS['ne_api_step'], count=120_000_000) == 1, 'the current track lyric job runs')
    m.calls = []
    m.call(PSYMS['ne_play_step'], a0=2500, count=80_000_000)
    calls = list(m.calls)
    p0 = m.alloc(96); m.call(PSYMS['ne_lyric_cache_path'], a0=m.cstr('4100'), a1=p0, a2=96, count=2_000_000)
    p1 = m.alloc(96); m.call(PSYMS['ne_lyric_cache_path'], a0=m.cstr('4101'), a1=p1, a2=96, count=2_000_000)
    c0, c1 = m.read_cstr(p0), m.read_cstr(p1)
    expect(('mclLoadExLyric',) in calls and ('ly_reload',) in calls and c0 not in m.fs and c1 in m.fs
           and m.fs[c1] == b'\xef\xbb\xbf' + lrc2.encode(),
           f'the current track reloads once its lyrics land and the cancelled old song is never requested ({calls})')
    expect([form_dict(q)['id'] for q in m.site.reqs] == ['4101'], 'only the current track lyric request ran')
    m.call(PSYMS['ne_play_step'], a0=3500, count=80_000_000)
    expect(m.call(PSYMS['ne_api_step'], count=120_000_000) == 0 and len(m.site.reqs) == 1, 'the request ran once and no more')

    # no lyrics: stock's no-lyrics path stays, no cache is written and no retry is queued for the song
    m = play_m([_url_answer(['4200'])], cls=LyricMachine)
    m.handlers[pod.FUNCTIONS['mclLoadExLyric'][2]] = 'mclLoadExLyric'; m.handlers[PSYMS['ly_reload']] = 'ly_reload'
    rows = _rows_buf(m, _specs([4200]))
    expect(_s32(m.call(PSYMS['ne_play_start'], a0=rows, a1=1, a2=0, a3=0, count=20_000_000)) == 0 and _prep_run(m, 1000) and m.played is not None,
           'a session for a song without lyrics starts')
    m.play([m.played[0][0]], 0); ask(m); m.site.reqs.clear(); m.site.answers = [_body({'code': 200, 'lrc': {'version': 0, 'lyric': ''}})]
    m.call(PSYMS['ne_play_step'], a0=1500, count=80_000_000)
    expect(m.call(PSYMS['ne_api_step'], count=120_000_000) == 1, 'the no-lyrics answer is fetched')
    m.calls = []
    m.call(PSYMS['ne_play_step'], a0=2000, count=80_000_000)
    p = m.alloc(96); m.call(PSYMS['ne_lyric_cache_path'], a0=m.cstr('4200'), a1=p, a2=96, count=2_000_000)
    no_cache = m.read_cstr(p)
    expect(('mclLoadExLyric',) not in m.calls and ('ly_reload',) not in m.calls and no_cache not in m.fs,
           'no lyrics: no reload and no cache file')
    m.call(PSYMS['ne_play_step'], a0=2500, count=80_000_000)
    expect(m.call(PSYMS['ne_api_step'], count=120_000_000) == 0 and len(m.site.reqs) == 1,
           'no lyrics: the song is not requested again on later ticks')
    buf = m.alloc(0x400); m.u.mem_write(buf, b'/mnt/mmc/stream.LRC\0')
    expect(_s32(m.call(PSYMS['ly_lrc_access'], a0=buf, a1=4, count=200_000_000)) == -1,
           'no lyrics: hook 49 leaves stock\'s failure (the no-lyrics message)')

    # kill switch: cached lyric is not served when /mnt/mmc/m1plus-off exists
    m = play_m([_url_answer(['4300'])], cls=LyricMachine)
    m.handlers[pod.FUNCTIONS['mclLoadExLyric'][2]] = 'mclLoadExLyric'; m.handlers[PSYMS['ly_reload']] = 'ly_reload'
    rows = _rows_buf(m, _specs([4300]))
    expect(_s32(m.call(PSYMS['ne_play_start'], a0=rows, a1=1, a2=0, a3=0, count=20_000_000)) == 0 and _prep_run(m, 1000) and m.played is not None,
           'a session for the kill-switch check starts')
    # hook 49 asking for a missing NetEase lyric marks it wanted and queues the download
    mh = play_m([_url_answer(['4310'])], cls=LyricMachine)
    mh.handlers[pod.FUNCTIONS['mclLoadExLyric'][2]] = 'mclLoadExLyric'; mh.handlers[PSYMS['ly_reload']] = 'ly_reload'
    rowh = _rows_buf(mh, _specs([4310]))
    expect(_s32(mh.call(PSYMS['ne_play_start'], a0=rowh, a1=1, a2=0, a3=0, count=20_000_000)) == 0 and _prep_run(mh, 1000) and mh.played is not None,
           'a session for the hook-49 lyric trigger starts')
    mh.play([mh.played[0][0]], 0); mh.site.reqs.clear(); mh.site.answers = [_body({'code': 200, 'lrc': {'version': 1, 'lyric': lrc}})]
    mh.call(PSYMS['ne_play_step'], a0=1500, count=80_000_000)
    expect(mh.call(PSYMS['ne_api_step'], count=100_000_000) == 0 and not mh.site.reqs,
           'hook 49 is not asked yet: no lyric request starts on its own')
    hbuf = mh.alloc(0x400); mh.u.mem_write(hbuf, b'/mnt/mmc/missing.LRC\0')
    expect(_s32(mh.call(PSYMS['ly_lrc_access'], a0=hbuf, a1=4, count=200_000_000)) == -1, 'hook 49 falls back on a cache miss')
    mh.call(PSYMS['ne_play_step'], a0=1600, count=80_000_000)
    expect(mh.call(PSYMS['ne_api_step'], count=120_000_000) == 1
           and any(form_dict(q).get('id') == '4310' for q in mh.site.reqs),
           'the hook-49 miss marks the lyric wanted and the next tick fetches it')

    m.play([m.played[0][0]], 0); ask(m); m.site.reqs.clear(); m.site.answers = [_body({'code': 200, 'lrc': {'version': 1, 'lyric': lrc}})]
    m.call(PSYMS['ne_play_step'], a0=1500, count=80_000_000); m.call(PSYMS['ne_api_step'], count=120_000_000); m.call(PSYMS['ne_play_step'], a0=2000, count=80_000_000)
    buf = m.alloc(0x400); m.u.mem_write(buf, b'/mnt/mmc/stream.LRC\0')
    expect(_s32(m.call(PSYMS['ly_lrc_access'], a0=buf, a1=4, count=200_000_000)) == 0 and m.read_cstr(buf) != '/mnt/mmc/stream.LRC',
           'the cached file is served normally')
    m.present.add('/mnt/mmc/m1plus-off')
    m.u.mem_write(buf, b'/mnt/mmc/stream.LRC\0')
    expect(_s32(m.call(PSYMS['ly_lrc_access'], a0=buf, a1=4, count=200_000_000)) == -1 and m.read_cstr(buf) == '/mnt/mmc/stream.LRC',
           'the kill switch makes hook 49 leave stock\'s answer')
    m.present.discard('/mnt/mmc/m1plus-off'); m.present.add('/mnt/data/m1plus-off')
    m.u.mem_write(buf, b'/mnt/mmc/stream.LRC\0'); m.calls = []
    expect(_s32(m.call(PSYMS['ly_lrc_access'], a0=buf, a1=4, count=200_000_000)) == -1 and m.read_cstr(buf) == '/mnt/mmc/stream.LRC'
           and not any(c[0] == 'lt_read' for c in m.calls),
           'the data kill switch also keeps hook 49 from reading a stream record as tag lyrics')

    # async worker failures retry at 5 s, 15 s and 60 s
    m, _ = lyric_session(['4400'], [{'rc': 0, 'code': 500, 'body': b''}], 'an error-retry session starts')
    m.call(PSYMS['ne_play_step'], a0=1500, count=80_000_000)
    expect(m.call(PSYMS['ne_api_step'], count=120_000_000) == 1 and len(m.site.reqs) == 1, 'the failing lyric job runs')
    m.call(PSYMS['ne_play_step'], a0=2000, count=80_000_000)
    m.call(PSYMS['ne_play_step'], a0=6999, count=80_000_000)
    expect(m.call(PSYMS['ne_api_step'], count=120_000_000) == 0, 'a worker error waits 5 s before retrying')
    m.call(PSYMS['ne_play_step'], a0=7000, count=80_000_000)
    expect(m.call(PSYMS['ne_api_step'], count=120_000_000) == 1 and len(m.site.reqs) == 2, 'the first retry after 5 s runs')
    m.call(PSYMS['ne_play_step'], a0=7500, count=80_000_000)
    m.call(PSYMS['ne_play_step'], a0=22499, count=80_000_000)
    expect(m.call(PSYMS['ne_api_step'], count=120_000_000) == 0, 'the second worker error waits 15 s before retrying')
    m.call(PSYMS['ne_play_step'], a0=22500, count=80_000_000)
    expect(m.call(PSYMS['ne_api_step'], count=120_000_000) == 1 and len(m.site.reqs) == 3, 'the retry after 15 s runs')
    m.call(PSYMS['ne_play_step'], a0=23000, count=80_000_000)
    m.call(PSYMS['ne_play_step'], a0=82999, count=80_000_000)
    expect(m.call(PSYMS['ne_api_step'], count=120_000_000) == 0, 'the third worker error waits 60 s before retrying')
    m.call(PSYMS['ne_play_step'], a0=83000, count=80_000_000)
    expect(m.call(PSYMS['ne_api_step'], count=120_000_000) == 1 and len(m.site.reqs) == 4, 'the retry after 60 s runs')

    # auth/blocked answers mark the song done without retrying
    for i, (label, biz) in enumerate((('expired login', {'code': 301}), ('blocked', {'code': -462}))):
        sid = str(4410 + i)
        m, _ = lyric_session([sid], [_body(biz)], f'{label} session starts')
        m.call(PSYMS['ne_play_step'], a0=1500, count=80_000_000)
        expect(m.call(PSYMS['ne_api_step'], count=120_000_000) == 1, f'{label}: the lyric job runs')
        m.calls = []; m.call(PSYMS['ne_play_step'], a0=2000, count=80_000_000)
        p = m.alloc(96); m.call(PSYMS['ne_lyric_cache_path'], a0=m.cstr(sid), a1=p, a2=96, count=2_000_000)
        m.call(PSYMS['ne_play_step'], a0=7000, count=80_000_000)
        expect(m.call(PSYMS['ne_api_step'], count=120_000_000) == 0 and len(m.site.reqs) == 1
               and ('mclLoadExLyric',) not in m.calls and m.read_cstr(p) not in m.fs,
               f'{label}: no retry, reload or cache file')

    # A -> B -> A: leaving each song cancels its queued lyric job, so only the live A request runs
    m, recs = lyric_session(['4500', '4501'], None, 'a skip-back session starts')
    m.site.answers = [_body({'code': 200, 'lrc': {'version': 1, 'lyric': lrc2}})]
    m.call(PSYMS['ne_play_step'], a0=1500, count=80_000_000)
    m.play(recs, 1)
    m.call(PSYMS['ne_play_step'], a0=2000, count=80_000_000)
    m.play(recs, 0)
    m.call(PSYMS['ne_play_step'], a0=2500, count=80_000_000)
    expect(m.call(PSYMS['ne_api_step'], count=120_000_000) == 1, 'the live A lyric job runs')
    m.calls = []; m.call(PSYMS['ne_play_step'], a0=3000, count=80_000_000)
    expect(('mclLoadExLyric',) in m.calls and ('ly_reload',) in m.calls,
           'after A -> B -> A the live A result reloads the current track')
    expect([form_dict(q)['id'] for q in m.site.reqs] == ['4500'], 'skip-back requested only the live A song, not cancelled B')
    expect(m.call(PSYMS['ne_api_step'], count=120_000_000) == 0, 'no old lyric job remained queued')

    # non-NetEase sources, Radio, the kill switch and an unmounted card queue no lyric job
    for i, (label, make_rec) in enumerate((('local', lambda mm: mm.record(rid=5, path='/mnt/mmc/Music/a.flac', title='Local')),
                                           ('Subsonic', lambda mm: mm.record(rid=-5, path='nd://t5', title='Subsonic')))):
        m, recs = lyric_session([str(4600 + i)], None, f'{label} isolation session starts')
        m.play([make_rec(m)], 0)
        m.calls = []; m.site.reqs.clear()
        m.call(PSYMS['ne_play_step'], a0=1500, count=80_000_000)
        expect(m.call(PSYMS['ne_api_step'], count=120_000_000) == 0 and not m.site.reqs
               and ('mclLoadExLyric',) not in m.calls and m.call(PSYMS['ne_rec_ours'], a0=recs[0], count=1_000_000) == 0,
               f'{label}: the lyric step queues no request and reloads nothing')
    m, recs = lyric_session(['4620'], None, 'Radio isolation session starts')
    m.radio = 1; m.calls = []; m.site.reqs.clear()
    m.call(PSYMS['ne_play_step'], a0=1500, count=80_000_000)
    expect(m.call(PSYMS['ne_api_step'], count=120_000_000) == 0 and not m.site.reqs
           and ('mclLoadExLyric',) not in m.calls and m.call(PSYMS['ne_rec_ours'], a0=recs[0], count=1_000_000) == 0,
           'Radio: the lyric step queues no request and reloads nothing')
    m, recs = lyric_session(['4630'], None, 'kill-switch isolation session starts')
    m.present.add('/mnt/mmc/m1plus-off'); m.calls = []; m.site.reqs.clear()
    m.call(PSYMS['ne_play_step'], a0=1500, count=80_000_000)
    expect(m.call(PSYMS['ne_api_step'], count=120_000_000) == 0 and not m.site.reqs and ('mclLoadExLyric',) not in m.calls,
           'the kill switch: the lyric step queues no request and reloads nothing')
    m, _ = lyric_session(['4640'], [_body({'code': 200, 'lrc': {'version': 1, 'lyric': lrc}})], 'unmounted-card session starts')
    m.card_mounted = False; m.calls = []
    m.call(PSYMS['ne_play_step'], a0=1500, count=80_000_000)
    expect(m.call(PSYMS['ne_api_step'], count=120_000_000) == 0 and not m.site.reqs and ('mclLoadExLyric',) not in m.calls,
           'no card: the lyric step schedules a retry without queueing a job')
    m.card_mounted = True
    m.call(PSYMS['ne_play_step'], a0=6499, count=80_000_000)
    expect(m.call(PSYMS['ne_api_step'], count=120_000_000) == 0 and not m.site.reqs, 'no card: the retry waits 5 s')
    m.call(PSYMS['ne_play_step'], a0=6500, count=80_000_000)
    expect(m.call(PSYMS['ne_api_step'], count=120_000_000) == 1 and any(form_dict(q).get('id') == '4640' for q in m.site.reqs),
           'the card back: the retry queues the lyric job')

    # leaving the lyrics UI clears wanted state and stops retries until requested again
    m, _ = lyric_session(['4650'], [{'rc': 0, 'code': 500, 'body': b''}], 'a clear-want retry session starts')
    m.call(PSYMS['ne_play_step'], a0=1500, count=80_000_000)
    expect(m.call(PSYMS['ne_api_step'], count=120_000_000) == 1 and len(m.site.reqs) == 1, 'the first lyric failure runs')
    m.call(PSYMS['ne_play_step'], a0=2000, count=80_000_000)
    m.call(PSYMS['ne_lyric_clear_want'], count=2_000_000)
    m.call(PSYMS['ne_play_step'], a0=7000, count=80_000_000)
    expect(m.call(PSYMS['ne_api_step'], count=120_000_000) == 0 and len(m.site.reqs) == 1,
           'clearing the wanted state stops lyric retries after leaving the page')
    ask(m)
    m.call(PSYMS['ne_play_step'], a0=7000, count=80_000_000)
    expect(m.call(PSYMS['ne_api_step'], count=120_000_000) == 1 and len(m.site.reqs) == 2,
           're-requesting lyrics resumes the retry')

    # trim: over 2048 files or 128 MiB the oldest half is removed; no card does nothing
    mt = api_m([])
    d = '/mnt/mmc/.m1plus/ne-lyrics'
    names = ['old1.lrc', 'old2.lrc', 'new1.lrc', 'new2.lrc']
    listings = [(nm, 8) for nm in names]
    mt.listing[d] = list(listings)
    for i, nm in enumerate(names):
        p = f'{d}/{nm}'; mt.db[p] = [100 + i, 0, 40 << 20]
    mt.call(PSYMS['ne_lyric_trim'], count=10_000_000)
    unlinked = [c[1] for c in mt.calls if c[0] == 'unlink']
    expect(sorted(unlinked) == sorted(f'{d}/{n}' for n in names[:2]), f'lyric trim removes the oldest half over 128 MiB ({unlinked})')
    mt.calls = []; mt.listing[d] = list(listings); mt.db = {f'{d}/{nm}': [100 + i, 0, 30 << 20] for i, nm in enumerate(names)}
    mt.call(PSYMS['ne_lyric_trim'], count=10_000_000)
    expect(not [c for c in mt.calls if c[0] == 'unlink'], 'under 128 MiB lyric trim removes nothing')
    full = [(f'{i:04x}.lrc', 8) for i in range(2048)]
    mf = api_m([]); mf.listing[d] = list(full)
    mf.db = {f'{d}/{nm}': [100 + i, 0, 20] for i, (nm, _) in enumerate(full)}
    mf.call(PSYMS['ne_lyric_trim'], count=200_000_000)
    expect(not [c for c in mf.calls if c[0] == 'unlink'], '2048 lyric files fit the cache (same count as the audio cache)')
    many = [(f'{i:04x}.lrc', 8) for i in range(2049)]
    mg = api_m([]); mg.listing[d] = list(many)
    mg.db = {f'{d}/{nm}': [100 + i, 0, 20] for i, (nm, _) in enumerate(many)}
    mg.call(PSYMS['ne_lyric_trim'], count=2_000_000_000)
    unlinked = [c[1] for c in mg.calls if c[0] == 'unlink']
    expect(len(unlinked) == 1024 and sorted(unlinked) == sorted(f'{d}/{nm}' for nm, _ in many[:1024]) and len(mg.listing[d]) == 1025,
           f'over 2048 lyric files the oldest half goes ({len(unlinked)}, {len(mg.listing[d])})')
    mt.calls = []; mt.listing[d] = list(listings)
    mt.db = {f'{d}/{nm}': [100 + i, 0, 70 << 20] for i, nm in enumerate(names)}
    mt.call(PSYMS['ne_lyric_trim_keep'], a0=mt.cstr(f'{d}/old1.lrc'), count=10_000_000)
    unlinked = sorted(c[1] for c in mt.calls if c[0] == 'unlink')
    expect(unlinked == sorted(f'{d}/{n}' for n in ('old2.lrc', 'new1.lrc', 'new2.lrc')),
           f'trim never deletes the kept just-written file ({unlinked})')
    mt.calls = []; mt.card_mounted = False; mt.listing[d] = list(many)
    mt.call(PSYMS['ne_lyric_trim'], count=10_000_000)
    expect(not [c for c in mt.calls if c[0] in ('opendir', 'unlink')], 'lyric trim does nothing without the card')

def paging_tests(ctx):
    """NetEase paginated lists: scroll-triggered offset requests, incremental append, filtering, footer retry, stale results and the 1000-row cap."""
    expect = ctx.expect

    def pl(i, owned=True, special=0):
        return {'id': i, 'name': f'PL {i}', 'userId': 42 if owned else 7, 'subscribed': not owned, 'specialType': special,
                'trackCount': 1, 'picUrl': f'https://p1.music.126.net/{i}'}

    def pl_body(rows, more):
        return _body({'code': 200, 'more': more, 'playlist': rows})

    def album(i):
        return {'id': i, 'name': f'Album {i}', 'artist': {'name': 'Art'}, 'picUrl': f'https://p1.music.126.net/alb/{i}'}

    def album_body(rows, more):
        return _body({'code': 200, 'hasMore': more, 'data': rows})

    def pod(i):
        return {'id': 800 + i, 'name': f'Pod {i}', 'dj': {'nickname': 'DJ'}, 'picUrl': f'https://p1.music.126.net/pod/{i}'}

    def pod_body(rows, more):
        return _body({'code': 200, 'hasMore': more, 'djRadios': rows})

    def prog(i):
        return {'id': 9000 + i, 'name': f'Ep {i}', 'mainTrackId': 1000 + i, 'duration': 60000, 'coverUrl': f'https://p1.music.126.net/ep/{i}',
                'radio': {'name': 'Podcast X', 'picUrl': 'https://p1.music.126.net/r/x'}, 'dj': {'nickname': 'DJ X'}}

    def prog_body(rows, more):
        return _body({'code': 200, 'more': more, 'programs': rows})

    def make_route(pages=None, default=None):
        calls = []

        def ans(req):
            url, form = req['url'], form_dict(req)
            if url.endswith('/api/nuser/account/get'): return _profile()
            tag = ('playlists' if url.endswith('/api/user/playlist') else 'albums' if url.endswith('/api/album/sublist') else
                   'sub' if url.endswith('/api/djradio/get/subed') else 'hot' if url.endswith('/api/djradio/hot/v1') else
                   'programs' if url.endswith('/api/dj/program/byradio') else None)
            if tag:
                off = int(form.get('offset', '0'))
                calls.append((tag, off, form))
                v = pages.get((tag, off)) if pages else None
                if v is None and default: v = default(tag, off, form)
                if v is None:
                    return _body({'code': 200, 'playlist': [], 'data': [], 'djRadios': [], 'programs': [], 'more': False, 'hasMore': False})
                return v(req) if callable(v) else v
            return _body({'code': 200})

        return ans, calls

    def enter(m, l1, row):
        page_tap(m, text_y(m, l1))
        page_tap(m, text_y(m, row))

    def first_page(m):
        expect(m.call(PSYMS['ne_api_step'], count=200_000_000) == 1, 'the first page request runs')
        page_tick(m)

    def scroll_bottom(m, margin=40):
        h = m.props.get((m.sv, 'virtual_h'), O['GRID_VIEW_H'])
        off = max(0, h - O['GRID_VIEW_H'] - margin)
        m.props[(m.sv, 'yoffset')] = off
        scroll_to(m, off)
        return off

    # initial page at top: no automatic second request; scroll near bottom loads and appends; duplicate id is skipped; more=false ends
    route, calls = make_route({('playlists', 0): pl_body([pl(i) for i in range(1, 51)], True),
                               ('playlists', 50): pl_body([pl(50), pl(51)], False)})
    m = _open_logged(route)
    enter(m, 'My Music', 'Created Playlists')
    first_page(m)
    h1 = m.props.get((m.sv, 'virtual_h'), 0)
    expect(len(calls) == 1 and calls[0][2].get('limit') == '50' and calls[0][2].get('offset') == '0' and 'PL 1' in paint_text(m),
           f'initial paged request sends limit=50 offset=0 ({calls})')
    page_tick(m); expect(m.call(PSYMS['ne_api_step'], count=200_000_000) == 0, 'top of a full page does not request the next page')
    off = scroll_bottom(m); m.calls = []; page_tick(m)
    expect(len(calls) == 1, 'scroll queues the page without sending the network request synchronously')
    expect('Loading…' in paint_text(m, off), f'while the next page is pending the footer paints Loading… ({paint_text(m, off)})')
    expect(m.call(PSYMS['ne_api_step'], count=200_000_000) == 1 and len(calls) == 2 and calls[1][2].get('offset') == '50',
           'the next page request uses offset 50')
    page_tick(m)
    h2 = m.props.get((m.sv, 'virtual_h'), 0)
    expect(h2 > h1 and m.props.get((m.sv, 'yoffset')) == off, f'appending grows virtual_h without moving the scroll offset ({h1} -> {h2}, {m.props.get((m.sv, "yoffset"))})')
    bottom = paint_text(m, max(0, h2 - O['GRID_VIEW_H']))
    expect(bottom.count('PL 50') == 1 and 'PL 51' in bottom and 'Loading…' not in bottom,
           f'appended rows keep the first page and skip the duplicate id ({bottom})')
    page_tick(m)
    expect(m.call(PSYMS['ne_api_step'], count=200_000_000) == 0 and len(calls) == 2, 'more=false stops further page requests')

    # a short page with hasMore/more true keeps paging to the next offset
    route, calls = make_route({('playlists', 0): pl_body([pl(i) for i in range(1, 51)], True),
                               ('playlists', 50): pl_body([pl(51)], True),
                               ('playlists', 51): pl_body([pl(52)], False)})
    m = _open_logged(route)
    enter(m, 'My Music', 'Created Playlists'); first_page(m)
    scroll_bottom(m); page_tick(m)
    expect(m.call(PSYMS['ne_api_step'], count=200_000_000) == 1, 'the short-page request runs')
    page_tick(m); page_tick(m)
    expect(m.call(PSYMS['ne_api_step'], count=200_000_000) == 1 and [c[1] for c in calls] == [0, 50, 51],
           f'a short page with more=true requests the next offset ({[c[1] for c in calls]})')
    page_tick(m)

    # filtering can yield no rows from a page; it auto-advances and does not show No Results; both views filter by flags
    for label, view, rows0, rows2, shown in (
            ('Created', 'Created Playlists', [pl(i, owned=False) for i in range(1, 3)], [pl(3, owned=True)], 'PL 3'),
            ('Subscribed', 'Subscribed Playlists', [pl(i, owned=True) for i in range(1, 3)], [pl(9, owned=False)], 'PL 9')):
        route, calls = make_route({('playlists', 0): pl_body(rows0, True), ('playlists', 2): pl_body(rows2, False)})
        m = _open_logged(route)
        enter(m, 'My Music', view); first_page(m)
        expect(not (m.props.get((m.widgets['label_status'], 'visible')) == 1 and m.wtext.get(m.widgets['label_status']) == 'No Results'),
               f'{label}: an empty filtered page with more does not show No Results')
        expect(m.call(PSYMS['ne_api_step'], count=200_000_000) == 1 and [c[1] for c in calls] == [0, 2],
               f'{label}: filtering advances to the next raw offset ({[c[1] for c in calls]})')
        page_touch(m, [('EVT_POINTER_DOWN', 5), ('EVT_POINTER_UP', 5)])
        expect(m.call(PSYMS['ne_api_step'], count=200_000_000) == 0 and [c[1] for c in calls] == [0, 2],
               f'{label}: a touch while a filtered page is pending does not reload from offset 0')
        page_tick(m)
        expect(shown in paint_text(m), f'{label}: the later owned/subscribed rows paint ({paint_text(m)})')

    # an all-filtered list that ends shows No Results and a view touch does not reload it
    route, calls = make_route({('playlists', 0): pl_body([pl(i, owned=False) for i in range(1, 3)], False)})
    m = _open_logged(route)
    enter(m, 'My Music', 'Created Playlists'); first_page(m)
    expect(len(calls) == 1 and m.props.get((m.widgets['label_status'], 'visible')) == 1 and m.wtext.get(m.widgets['label_status']) == 'No Results',
           'a filtered page with more=false ends and shows No Results')
    page_touch(m, [('EVT_POINTER_DOWN', 5), ('EVT_POINTER_UP', 5)])
    expect(m.call(PSYMS['ne_api_step'], count=200_000_000) == 0 and len(calls) == 1,
           'a finished No Results list does not reload on a view touch')

    # synchronous guard failure on a miss-loaded list shows an actionable footer (not silent)
    route, calls = make_route({('playlists', 0): pl_body([pl(i) for i in range(1, 51)], True),
                               ('playlists', 50): pl_body([pl(51)], False)})
    mg = _open_logged(route)
    enter(mg, 'My Music', 'Created Playlists'); first_page(mg)
    mg.wifi = -1
    off = scroll_bottom(mg); mg.calls = []; page_tick(mg)
    h = mg.props.get((mg.sv, 'virtual_h'), 0); footer = max(0, h - O['GRID_VIEW_H'])
    expect('No Wi-Fi' in paint_text(mg, footer) and mg.call(PSYMS['ne_api_step'], count=20_000_000) == 0,
           f'a miss-loaded list paging guard failure shows a retry footer ({paint_text(mg, footer)})')
    mg.wifi = 4
    page_tap(mg, text_y(mg, 'No Wi-Fi', off=footer), off=footer)
    expect(mg.call(PSYMS['ne_api_step'], count=200_000_000) == 1 and calls[-1][1] == 50,
           'tapping the guard-error footer retries the next page')
    page_tick(mg)
    h = mg.props.get((mg.sv, 'virtual_h'), 0)
    expect('PL 51' in paint_text(mg, max(0, h - O['GRID_VIEW_H'])), 'the retried guarded page appends')

    # a failed next page keeps rows and scroll; footer retries the same offset
    failed = {'n': 0}
    def page50(req):
        failed['n'] += 1
        return {'rc': 0, 'code': 500, 'body': b''} if failed['n'] == 1 else pl_body([pl(52)], False)
    route, calls = make_route({('playlists', 0): pl_body([pl(i) for i in range(1, 51)], True), ('playlists', 50): page50})
    m = _open_logged(route)
    enter(m, 'My Music', 'Created Playlists'); first_page(m)
    off = scroll_bottom(m); page_tick(m)
    expect(m.call(PSYMS['ne_api_step'], count=200_000_000) == 1, 'the failing next-page job runs')
    page_tick(m)
    expect('PL 1' in paint_text(m) and m.props.get((m.sv, 'yoffset')) == off, 'a failed next page keeps loaded rows and scroll offset')
    err_y = text_y(m, "Can't connect", off=off)
    page_tick(m)
    expect(m.call(PSYMS['ne_api_step'], count=200_000_000) == 0 and len(calls) == 2, 'a failed next page is not retried every tick')
    page_touch(m, [('EVT_POINTER_DOWN', 20), ('EVT_POINTER_UP', 20)], off=0)
    expect(m.call(PSYMS['ne_api_step'], count=200_000_000) == 0 and len(calls) == 2,
           'a tap outside the error footer does not retry the failed page')
    page_touch(m, [('EVT_POINTER_DOWN', err_y), ('EVT_POINTER_ABORT', err_y), ('EVT_POINTER_UP', err_y)], off=off)
    expect(m.call(PSYMS['ne_api_step'], count=200_000_000) == 0 and len(calls) == 2,
           'a scroll-drag release over the error footer does not retry the failed page')
    page_tap(m, err_y, off=off)
    expect(m.call(PSYMS['ne_api_step'], count=200_000_000) == 1 and len(calls) == 3 and calls[2][1] == 50,
           'tapping the error footer retries the same offset')
    page_tick(m)
    h = m.props.get((m.sv, 'virtual_h'), 0)
    expect('PL 52' in paint_text(m, max(0, h - O['GRID_VIEW_H'])) and "Can't connect" not in paint_text(m, off),
           'the retried page appends and clears the error footer')

    # Back while a next page is in flight: the late result neither paints nor replaces the parent level
    route, calls = make_route({('playlists', 0): pl_body([pl(i) for i in range(1, 51)], True),
                               ('playlists', 50): pl_body([pl(51)], False)})
    m = _open_logged(route)
    enter(m, 'My Music', 'Created Playlists'); first_page(m)
    scroll_bottom(m); page_tick(m)
    page_click(m, 'btn_return')
    expect(m.call(PSYMS['ne_api_step'], count=200_000_000) == 0, 'Back cancels the queued old-page job')
    page_tick(m)
    t = paint_text(m)
    expect('Recently Played' in t and 'Created Playlists' in t and all('PL ' not in x for x in t),
           f'the cancelled page result does not touch the restored parent level ({t})')

    # albums use the same paging path with their own endpoint
    route, calls = make_route({('albums', 0): album_body([album(i) for i in range(1, 51)], True),
                               ('albums', 50): album_body([album(51)], False)})
    m = _open_logged(route)
    enter(m, 'My Music', 'Albums'); first_page(m)
    expect(calls and calls[0][2] == {'limit': '50', 'offset': '0'}, f'albums request limit=50 offset=0 ({calls})')
    scroll_bottom(m); page_tick(m)
    expect(m.call(PSYMS['ne_api_step'], count=200_000_000) == 1 and calls[-1][1] == 50, 'albums scroll requests offset 50')
    page_tick(m)
    h = m.props.get((m.sv, 'virtual_h'), 0)
    expect('Album 51' in paint_text(m, max(0, h - O['GRID_VIEW_H'])), 'album page 2 appends its row')

    # cap: 20 pages of 50 reach 1000 rows; the 21st request is not queued and the truncation caption shows
    def cap_default(tag, off, form):
        return pl_body([pl(off + i) for i in range(1, 51)], True)
    route, calls = make_route(default=cap_default)
    m = _open_logged(route)
    enter(m, 'My Music', 'Created Playlists'); first_page(m)
    for want_off in range(50, 1000, 50):
        scroll_bottom(m); page_tick(m)
        expect(m.call(PSYMS['ne_api_step'], count=200_000_000) == 1, f'cap page at offset {want_off} runs')
        page_tick(m)
    h = m.props.get((m.sv, 'virtual_h'), 0)
    expect([c[1] for c in calls] == list(range(0, 1000, 50)), f'exactly 20 pages are requested ({len(calls)})')
    expect('Showing first 1000 tracks' in paint_text(m, max(0, h - O['GRID_VIEW_H'])), 'the 1000-row cap paints the truncation caption')
    scroll_bottom(m); page_tick(m)
    expect(m.call(PSYMS['ne_api_step'], count=200_000_000) == 0 and len(calls) == 20, 'the cap stops further page requests')

    # exact 1000 rows with no more data is a complete list, not truncated
    route, calls = make_route({('playlists', 0): pl_body([pl(i) for i in range(1, 1001)], False)})
    m = _open_logged(route)
    enter(m, 'My Music', 'Created Playlists'); first_page(m)
    h = m.props.get((m.sv, 'virtual_h'), 0)
    t = paint_text(m, max(0, h - O['GRID_VIEW_H']))
    expect('PL 1000' in t and 'Showing first 1000 tracks' not in t,
           f'an exact 1000-row list with more=false paints no truncation caption ({t})')

    # Back to a deep scroll restores cached pages; a failed catch-up clamps the offset so the loaded rows and error footer stay on screen
    def back_default(tag, off, form):
        if tag == 'playlists' and off == 0: return pl_body([pl(i) for i in range(1, 51)], True)
        if tag == 'playlists' and off == 50: return pl_body([pl(i) for i in range(51, 101)], True)
        if tag == 'playlists' and off == 100: return {'rc': 0, 'code': 500, 'body': b''}
        return pl_body([], False)
    route, calls = make_route(default=back_default)
    m = _open_logged(route)
    enter(m, 'My Music', 'Created Playlists'); first_page(m)
    scroll_bottom(m); page_tick(m)
    expect(m.call(PSYMS['ne_api_step'], count=200_000_000) == 1, 'the second page loads before the deep Back')
    page_tick(m)
    m.props[(m.sv, 'yoffset')] = 4500; m.setword(m.sv + O['SC_YOFF'], 4500)
    visible = [x for x in paint_text(m, 4500) if x.startswith('PL ')]
    page_tap(m, text_y(m, visible[0], off=4500), off=4500)
    m.wall += NE_LIST_TTL_S + 1
    page_click(m, 'btn_return')
    expect(m.props.get((m.sv, 'yoffset')) == 4500 and any(x.startswith('PL ') for x in paint_text(m, 4500)),
           'Back to the deep scroll shows the cached pages immediately')
    expect(m.call(PSYMS['ne_api_step'], count=200_000_000) == 1 and calls[-1][1] == 0,
           'the cancelled child job is skipped and the parent background first-page refresh runs after Back')
    expect(m.call(PSYMS['ne_api_step'], count=200_000_000) == 0, 'no child job remained queued')
    page_tick(m)
    expect(m.props.get((m.sv, 'yoffset')) == 4500 and any(x.startswith('PL ') for x in paint_text(m, 4500)),
           'an equal Back refresh keeps the cached pages and deep scroll')
    m.props[(m.sv, 'yoffset')] = 99999; m.setword(m.sv + O['SC_YOFF'], 99999)
    page_tick(m)
    expect(m.call(PSYMS['ne_api_step'], count=200_000_000) == 1 and calls[-1][1] == 100,
           'Back catch-up requests the next page from the cached offset 100')
    page_tick(m)
    h = m.props.get((m.sv, 'virtual_h'), 0); want = max(0, h - O['GRID_VIEW_H'])
    expect(m.props.get((m.sv, 'yoffset')) == want,
           f'a failed Back catch-up clamps the offset to the loaded content ({m.props.get((m.sv, "yoffset"))} -> {want})')
    t = paint_text(m, want)
    expect("Can't connect" in t and any(x.startswith('PL ') for x in t),
           f'the clamped failed Back still paints rows and an on-screen error footer ({t})')

    # Discover Podcasts pages with limit=30; podcast programs are track rows that append on scroll
    route, calls = make_route({('hot', 0): pod_body([pod(i) for i in range(1, 31)], True),
                               ('hot', 30): pod_body([pod(31)], False)})
    m = _open_logged(route)
    enter(m, 'Podcasts', 'Discover Podcasts'); first_page(m)
    expect(calls and calls[0][2] == {'limit': '30', 'offset': '0'}, f'discover podcasts request limit=30 offset=0 ({calls})')
    scroll_bottom(m); page_tick(m)
    expect(m.call(PSYMS['ne_api_step'], count=200_000_000) == 1 and calls[-1][1] == 30,
           'discover podcasts scroll requests offset 30')
    page_tick(m)
    h = m.props.get((m.sv, 'virtual_h'), 0)
    expect('Pod 31' in paint_text(m, max(0, h - O['GRID_VIEW_H'])), 'discover podcasts append the next podcast')

    route, calls = make_route({('sub', 0): pod_body([{'id': 88, 'name': 'Podcast X', 'dj': {'nickname': 'DJ X'}, 'picUrl': 'https://p1.music.126.net/pod/x'}], False),
                               ('programs', 0): prog_body([prog(i) for i in range(1, 51)], True),
                               ('programs', 50): prog_body([prog(51)], False)})
    m = _open_logged(route)
    enter(m, 'Podcasts', 'My Subscriptions'); first_page(m)
    page_tap(m, text_y(m, 'Podcast X'))
    expect(m.call(PSYMS['ne_api_step'], count=200_000_000) == 1, 'the podcast programs first page runs')
    page_tick(m)
    expect(calls[-1][0] == 'programs' and calls[-1][2] == {'radioId': '88', 'limit': '50', 'offset': '0'}
           and m.props.get((m.widgets['ne_play'], 'visible')) == 1, f'podcast programs request limit=50 offset=0 with track pills ({calls[-1]})')
    scroll_bottom(m); page_tick(m)
    expect(m.call(PSYMS['ne_api_step'], count=200_000_000) == 1 and calls[-1][1] == 50, 'podcast programs scroll requests offset 50')
    page_tick(m)
    h = m.props.get((m.sv, 'virtual_h'), 0)
    expect('Ep 51' in paint_text(m, max(0, h - O['GRID_VIEW_H'])), 'podcast programs append the next episode')

    # negative and absurd offsets are refused before a job is queued
    mm = api_m([], jar='MUSIC_U=token; __csrf=csrf')
    expect(mm.call(PSYMS['ne_api_rows'], a0=NE_SCOPE_PLAYLISTS, a1=mm.cstr('42'), a2=-1, a3=1, count=2_000_000) == NE_ERR
           and mm.call(PSYMS['ne_api_rows'], a0=NE_SCOPE_PLAYLISTS, a1=mm.cstr('42'), a2=1_000_001, a3=1, count=2_000_000) == NE_ERR
           and mm.call(PSYMS['ne_api_step'], count=1_000_000) == 0 and not mm.site.reqs,
           'ne_api_rows refuses negative and out-of-range offsets')

    # non-paged lists never issue a second offset request
    m = _open_logged(_page_route())
    enter(m, 'Recommendations', 'Daily Recommendations'); first_page(m)
    page_tick(m)
    rec_reqs = [q for q in m.site.reqs if q['url'].endswith('/api/v3/discovery/recommend/songs')]
    expect(len(rec_reqs) == 1 and m.call(PSYMS['ne_api_step'], count=200_000_000) == 0, 'Daily Recommendations does not page')


def charts_tests(ctx):
    """NetEase chart pages: root entry, static categories, fixed official order, other-list order, chart songs, Back and errors."""
    expect = ctx.expect

    def enter(m, l1, row):
        page_tap(m, text_y(m, l1))
        page_tap(m, text_y(m, row))

    def first_page(m):
        expect(m.call(PSYMS['ne_api_step'], count=200_000_000) == 1, 'the chart list request runs')
        page_tick(m)

    # logged-in root order adds Charts and Search; the unlogged root is unchanged
    m = _open_logged(_charts_route())
    texts = paint_text(m)
    root_names = ('Recommendations', 'Charts', 'Artists', 'Search', 'Podcasts', 'My Music', 'Cached Songs')
    ys = [text_y(m, k) for k in root_names]
    expect(all(k in texts for k in root_names) and ys == sorted(ys) and len(set(ys)) == 7
           and 'Audio Quality' not in texts,
           f'the logged-in root paints seven ordered rows including Charts, Search and Cached Songs ({ys})')
    mu = page_m([], logged=False)
    page_open(mu)
    tu = paint_text(mu)
    expect('Sign in to NetEase Cloud Music' in tu and 'Cached Songs' in tu and 'Search' not in tu and 'Audio Quality' not in tu and 'Charts' not in tu,
           'the unlogged root has Cached Songs and no Search or Charts row')

    # chart rows use cover tiles (40 px at x 8) and not the 24 px menu icon size
    m = _open_logged(_charts_route())
    enter(m, 'Charts', 'Official Charts')
    first_page(m)
    paint_text(m)
    p = f'/mnt/mmc/.m1plus/ne-art/{m.call(PSYMS["ne_cover_hash"], a0=m.cstr("https://p1.music.126.net/up"), count=2_000_000):08x}-250.jpg'
    m.present.add(p); m.fs[p] = b'\xff\xd8\xff\xe0' + b'x' * 16
    m.images['file://' + p] = (8, 8, bytes((90, 90, 90, 255)) * 64)
    page_tick(m)
    _, _, blits, _ = page_paint(m)
    covers = [b[2] for b in blits if b[2][2:] == (40, 40)]
    expect(covers and all(b[0] == 8 for b in covers) and not [b for b in blits if b[2][2:] == (24, 24)],
           f'chart cover tiles keep 40 px at x 8, not the 24 px menu icon size ({[b[2] for b in blits]})')

    # category page is static; opening a category starts a loading list job without sending it synchronously
    state = {}
    m = _open_logged(_charts_route(state))
    before = len(m.site.reqs)
    page_tap(m, text_y(m, 'Charts'))
    texts = paint_text(m)
    ys = [text_y(m, 'Official Charts'), text_y(m, 'Other Charts')]
    expect('Official Charts' in texts and 'Other Charts' in texts and ys == sorted(ys)
           and len(m.site.reqs) == before and m.call(PSYMS['ne_api_step'], count=200_000_000) == 0,
           f'the static category page makes no request and lists both categories ({texts})')
    _, _, blits, _ = page_paint(m)
    icons = [b[2] for b in blits if b[2][2:] == (24, 24)]
    expect(len(icons) == 2 and all(b[0] == 16 for b in icons),
           f'the chart category page uses the shared 24 px menu icons at x 16 ({[b[2] for b in blits]})')
    page_tap(m, text_y(m, 'Official Charts'))
    expect(m.props.get((m.widgets['label_status'], 'visible')) == 1 and m.wtext.get(m.widgets['label_status']) == 'Loading…'
           and m.props.get((m.widgets['ne_spin'], 'visible')) == 1 and state.get('toplist_requests', 0) == 0,
           'a chart list shows Loading… and the spinner before its request is sent')

    # official main list: fixed four-ID order despite scrambled API input; no artist chart, no pills, no paging
    m.calls = []; m.thread = None
    first_page(m)
    texts = paint_text(m)
    ys = [text_y(m, n) for n in OFFICIAL_CHART_NAMES]
    expect(ys == sorted(ys) and all(n not in texts for n in OTHER_CHART_NAMES + ('云音乐歌手榜',))
           and '每天更新' in texts and '每周更新' in texts,
           f'Official Charts shows just the four fixed charts in order with update frequencies ({texts})')
    expect(m.props.get((m.widgets['label_status'], 'visible')) == 0 and m.props.get((m.widgets['label_status'], 'sensitive')) == 0
           and m.props.get((m.widgets['ne_spin'], 'visible')) == 0,
           'a loaded chart list hides the status line and spinner')
    expect(m.props.get((m.widgets['ne_play'], 'visible')) == 0 and m.props.get((m.widgets['ne_shuffle'], 'visible')) == 0
           and m.props.get((m.widgets['rm_card'], 'visible')) == 0,
           'chart list rows are not track rows: no Play/Shuffle pills or row sheet')
    top = [q for q in m.site.reqs if q['url'].endswith('/api/toplist')]
    expect(len(top) == 1 and top[0]['url'] == 'https://interface.music.163.com/api/toplist' and top[0]['form'] == []
           and form_dict(top[0]) == {} and 'limit' not in form_dict(top[0]) and 'offset' not in form_dict(top[0]),
           f'the chart list sends one empty-form /api/toplist POST ({top[0]["form"] if top else None})')
    page_tick(m)
    expect(m.call(PSYMS['ne_api_step'], count=200_000_000) == 0 and len(top) == 1 and 'Loading…' not in paint_text(m),
           'a chart list queues no second request or footer')
    expect(m.thread is not None, 'chart cover URLs enter the existing cover worker')
    m.call(m.thread[0], a0=m.thread[1], count=1 << 30)
    cover_reqs = [q for q in m.site.reqs if 'param=250y250' in q['url']]
    expect(any(q['url'] == 'https://p1.music.126.net/up?param=250y250' for q in cover_reqs),
           f'chart covers are fetched through the existing 250 cover path ({[q["url"] for q in cover_reqs]})')

    # other charts: API order without the four official charts, missing frequency fine, scrollable but never paged
    extra = [{'id': 300 + i, 'name': f'更多榜单 {i}', 'updateFrequency': '每日更新', 'coverImgUrl': f'https://p1.music.126.net/more{i}'} for i in range(10)]
    state = {'charts': CHART_ROWS + extra}
    m = _open_logged(_charts_route(state))
    enter(m, 'Charts', 'Official Charts')
    first_page(m)
    page_click(m, 'btn_return')
    page_tap(m, text_y(m, 'Other Charts'))
    expect(m.props.get((m.widgets['label_status'], 'visible')) == 1 and m.wtext.get(m.widgets['label_status']) == 'Loading…',
           'Other Charts starts its own loading list')
    first_page(m)
    texts = paint_text(m)
    ys = [text_y(m, n) for n in OTHER_CHART_NAMES]
    expect(ys == sorted(ys) and all(n not in texts for n in OFFICIAL_CHART_NAMES + ('云音乐歌手榜',)),
           f'Other Charts keeps API order and excludes the four official charts ({texts})')
    expect(m.props.get((m.widgets['label_status'], 'visible')) == 0, 'a missing update frequency paints no error or status')
    top = [q for q in m.site.reqs if q['url'].endswith('/api/toplist')]
    expect(len(top) == 2 and all(form_dict(q) == {} for q in top), 'each chart-list entry requests /api/toplist once')
    h = m.props.get((m.sv, 'virtual_h'), 0)
    off = max(0, h - O['GRID_VIEW_H'] - 40)
    m.props[(m.sv, 'yoffset')] = off
    scroll_to(m, off)
    page_tick(m)
    bottom = paint_text(m, off)
    expect(m.call(PSYMS['ne_api_step'], count=200_000_000) == 0 and len(top) == 2
           and 'Loading…' not in bottom and "Can't connect" not in bottom and 'Showing first 1000 tracks' not in bottom
           and 'Showing first 1000 charts' not in bottom,
           'scrolling a chart list queues no page request or footer')

    # over 1000 API entries: Other Charts is cut with the chart caption; Official Charts keeps four rows and no caption
    many = CHART_ROWS + [{'id': 1000 + i, 'name': f'更多榜单 {i}', 'coverImgUrl': f'https://p1.music.126.net/m{i}'} for i in range(1000)]
    m = _open_logged(_charts_route({'charts': many}))
    enter(m, 'Charts', 'Official Charts')
    first_page(m)
    texts = paint_text(m)
    expect(all(n in texts for n in OFFICIAL_CHART_NAMES) and '更多榜单 0' not in texts
           and 'Showing first 1000 tracks' not in texts and 'Showing first 1000 charts' not in texts,
           f'the filtered Official Charts list paints four rows and no truncation caption ({texts})')
    page_click(m, 'btn_return')
    page_tap(m, text_y(m, 'Other Charts'))
    first_page(m)
    h = m.props.get((m.sv, 'virtual_h'), 0)
    off = max(0, h - O['GRID_VIEW_H'])
    m.props[(m.sv, 'yoffset')] = off
    scroll_to(m, off)
    page_tick(m)
    bottom = paint_text(m, off)
    expect('Showing first 1000 charts' in bottom and 'Showing first 1000 tracks' not in bottom,
           f'a truncated chart list paints the chart truncation caption ({bottom[:12]})')

    # a chart opens the existing playlist tracks page; its songs keep playback, row menu and Like
    m = _open_logged(_charts_route())
    enter(m, 'Charts', 'Official Charts')
    first_page(m)
    page_tap(m, text_y(m, '飙升榜'))
    expect(m.props.get((m.widgets['label_status'], 'visible')) == 1 and m.wtext.get(m.widgets['label_status']) == 'Loading…'
           and m.props.get((m.widgets['ne_spin'], 'visible')) == 1,
           'tapping a chart starts the playlist tracks request')
    expect(m.call(PSYMS['ne_api_step'], count=200_000_000) == 1, 'the chart songs job runs')
    page_tick(m)
    detail = [q for q in m.site.reqs if q['url'].endswith('/api/v6/playlist/detail')]
    expect(len(detail) == 1 and form_dict(detail[0]).get('id') == '19723756' and form_dict(detail[0]).get('n') == '1000',
           f'a chart songs page requests playlist detail id=<chart>&n=1000 ({detail[0]["form"] if detail else None})')
    texts = paint_text(m)
    expect('Song A' in texts and 'Song B' in texts and m.props.get((m.widgets['ne_play'], 'visible')) == 1
           and m.props.get((m.widgets['ne_shuffle'], 'visible')) == 1,
           f'a chart songs page paints song rows and Play/Shuffle pills ({texts})')
    m.traps[PSYMS['ne_play_start']] = 'play'
    m.handlers[PSYMS['ne_play_start']] = 'play_trap'
    m.trap_log = []
    page_tap(m, text_y(m, 'Song B'))
    expect(len(m.trap_log) == 1 and m.trap_log[0][0] == 'play' and m.trap_log[0][2:] == (2, 1, 0),
           f'a chart song row starts playback at that row ({m.trap_log})')
    page_tap(m, text_y(m, 'Song A'), x=300)
    expect(m.props.get((m.widgets['rm_card'], 'visible')) == 1 and m.wtext.get(m.widgets['rm_label1']) == 'Like',
           'chart songs keep the row ... sheet')
    page_click(m, 'rm_item1')
    expect(m.call(PSYMS['ne_api_step'], count=200_000_000) == 1
           and any(q['url'].endswith('/api/radio/like') and form_dict(q).get('trackId') == '1001' and form_dict(q).get('like') == 'true'
                   for q in m.site.reqs),
           'Like works for a chart songs row')
    page_tick(m)
    page_tap(m, text_y(m, 'Song A'), x=300)
    expect(m.wtext.get(m.widgets['rm_label1']) == 'Unlike', 'a successful chart-song Like switches the sheet to Unlike')

    # Back from songs reloads the chart list, restores its offset and then returns through category to root with no stale rows
    charts = CHART_ROWS + [{'id': 300 + i, 'name': f'更多榜单 {i}', 'updateFrequency': '每日更新', 'coverImgUrl': f'https://p1.music.126.net/more{i}'} for i in range(20)]
    chart_ids = {f'更多榜单 {i}': 300 + i for i in range(20)}
    m = _open_logged(_charts_route({'charts': charts}))
    enter(m, 'Charts', 'Other Charts')
    first_page(m)
    off = 260
    m.props[(m.sv, 'yoffset')] = off
    scroll_to(m, off)
    shown = [n for n in chart_ids if n in paint_text(m, off)]
    expect(shown, f'a scrolled Other Charts list shows non-official rows ({paint_text(m, off)})')
    name = shown[0]
    page_tap(m, text_y(m, name, off=off), off=off)
    expect(m.call(PSYMS['ne_api_step'], count=200_000_000) == 1, 'the scrolled chart songs job runs')
    page_tick(m)
    detail = [q for q in m.site.reqs if q['url'].endswith('/api/v6/playlist/detail')]
    expect(detail and form_dict(detail[-1]).get('id') == str(chart_ids[name]), 'the tapped visible chart opens its own songs')
    expect('Song A' in paint_text(m), 'the chart songs page paints after scrolling into a chart')
    page_click(m, 'btn_return')
    expect(m.props.get((m.sv, 'yoffset')) == off
           and m.props.get((m.widgets['label_status'], 'visible')) == 0
           and m.props.get((m.widgets['ne_spin'], 'visible')) == 0,
           'Back to the fresh chart list restores its offset from cache without Loading')
    expect(m.call(PSYMS['ne_api_step'], count=200_000_000) == 0, 'the fresh chart cache queues no reload after Back')
    page_tick(m)
    texts = paint_text(m, off)
    top = [q for q in m.site.reqs if q['url'].endswith('/api/toplist')]
    expect(name in texts and 'Song A' not in texts and m.props.get((m.sv, 'yoffset')) == off and len(top) == 1,
           f'Back restores the chart list rows at the saved offset without song rows ({texts}, {len(top)})')
    page_click(m, 'btn_return')
    texts = paint_text(m)
    expect('Official Charts' in texts and 'Other Charts' in texts and 'Song A' not in texts and name not in texts
           and m.call(PSYMS['ne_api_step'], count=200_000_000) == 0,
           f'Back returns to the static category page with no stale rows ({texts})')
    page_click(m, 'btn_return')
    texts = paint_text(m)
    expect('Recommendations' in texts and 'Charts' in texts and 'Audio Quality' not in texts
           and 'Official Charts' not in texts and name not in texts,
           f'Back returns to the root with no stale chart rows ({texts})')

    # an empty /api/toplist list shows No Results and never pages
    m = _open_logged(_charts_route({'charts': []}))
    enter(m, 'Charts', 'Official Charts')
    first_page(m)
    texts = paint_text(m)
    top = [q for q in m.site.reqs if q['url'].endswith('/api/toplist')]
    expect(m.props.get((m.widgets['label_status'], 'visible')) == 1 and m.wtext.get(m.widgets['label_status']) == 'No Results'
           and texts == [], f'an empty chart list shows No Results with no painted rows ({texts})')
    page_tick(m)
    expect(m.call(PSYMS['ne_api_step'], count=200_000_000) == 0 and len(top) == 1, 'an empty chart list does not page')

    # auth failure maps to Could not sign in; tapping the status line queues a fresh request and a success replaces it
    calls = {'n': 0}

    def flaky(req):
        calls['n'] += 1
        return _body({'code': 301}) if calls['n'] == 1 else _body({'code': 200, 'list': CHART_ROWS})
    m = _open_logged(_charts_route({'toplist_answer': flaky}))
    enter(m, 'Charts', 'Official Charts')
    first_page(m)
    texts = paint_text(m)
    expect(m.props.get((m.widgets['label_status'], 'visible')) == 1 and m.wtext.get(m.widgets['label_status']) == 'Could not sign in'
           and texts == [], f'an auth failure shows Could not sign in with no painted rows ({texts})')
    page_click(m, 'label_status')
    expect(m.wtext.get(m.widgets['label_status']) == 'Loading…' and m.props.get((m.widgets['ne_spin'], 'visible')) == 1
           and calls['n'] == 1, 'tapping the error status line starts a fresh chart list request')
    expect(m.call(PSYMS['ne_api_step'], count=200_000_000) == 1, 'the retried chart list job runs')
    page_tick(m)
    texts = paint_text(m)
    expect('飙升榜' in texts and 'Could not sign in' not in texts and calls['n'] == 2
           and m.props.get((m.widgets['label_status'], 'visible')) == 0,
           f'a successful chart list retry replaces the error with rows ({texts})')

    # missing or malformed list answers map to Can't connect
    for label, payload in (('missing list', b'{"code":200}'), ('malformed list', b'{"code":200,"list":[{"id":1')):
        m = _open_logged(_charts_route({'toplist_answer': {'rc': 0, 'code': 200, 'body': payload}}))
        enter(m, 'Charts', 'Official Charts')
        first_page(m)
        expect(m.props.get((m.widgets['label_status'], 'visible')) == 1 and m.wtext.get(m.widgets['label_status']) == "Can't connect",
               f'a {label} toplist answer paints Can\'t connect')

    # a result for a chart list left via Back is cancelled and cannot paint into the category page
    m = _open_logged(_charts_route())
    enter(m, 'Charts', 'Official Charts')
    page_click(m, 'btn_return')
    expect(m.call(PSYMS['ne_api_step'], count=200_000_000) == 0, 'Back cancels the queued chart list job')
    page_tick(m)
    texts = paint_text(m)
    expect('Official Charts' in texts and 'Other Charts' in texts
           and all(n not in texts for n in OFFICIAL_CHART_NAMES + OTHER_CHART_NAMES),
           f'a cancelled chart result does not paint into the category page ({texts})')

    # logout while a chart list is open resets to the unlogged root with no Charts entry
    m = _open_logged(_charts_route())
    enter(m, 'Charts', 'Official Charts')
    first_page(m)
    expect('飙升榜' in paint_text(m), 'the chart list paints before logout')
    rr = _s32(m.call(PSYMS['ne_api_logout'], a0=77, count=2_000_000))
    expect(rr == NE_OK and m.call(PSYMS['ne_api_step'], count=200_000_000) == 1, 'logout queues and runs its result')
    page_tick(m)
    texts = paint_text(m)
    expect('Sign in to NetEase Cloud Music' in texts and 'Cached Songs' in texts and 'Audio Quality' not in texts and 'Charts' not in texts
           and 'Official Charts' not in texts and all(n not in texts for n in OFFICIAL_CHART_NAMES),
           f'logout resets a chart page to the unlogged root with no Charts row ({texts})')


ART_AREA_Y, ART_TYPE_Y, ART_CHIP_H = 54, 82, 26


def _artist_route(state=None):
    """The browse route plus the NetEase artist list / hot songs / albums pages."""
    state = state if state is not None else {}
    base = _page_route(state)

    def ans(req):
        url, form = req['url'], form_dict(req)
        if url.endswith('/api/v1/artist/list'):
            state.setdefault('artist_calls', []).append(form)
            if 'artist_list' in state:
                v = state['artist_list']
                return v(req, form) if callable(v) else v
            pages = state.get('artist_pages') or {}
            off = int(form.get('offset', '0'))
            if off in pages:
                v = pages[off]
                return v(req, form) if callable(v) else v
            return _body({'code': 200, 'more': False, 'artists': []})
        if '/api/artist/albums/' in url:
            state.setdefault('album_calls', []).append((url, form))
            if 'artist_albums' in state:
                v = state['artist_albums']
                return v(req, form) if callable(v) else v
            pages = state.get('artist_album_pages') or {}
            off = int(form.get('offset', '0'))
            if off in pages:
                v = pages[off]
                return v(req, form) if callable(v) else v
            return _body({'code': 200, 'more': False, 'hotAlbums': []})
        if '/api/artist/' in url:
            state.setdefault('song_calls', []).append((url, form))
            if 'artist_songs' in state:
                v = state['artist_songs']
                return v(req, form) if callable(v) else v
            return _body({'code': 200, 'hotSongs': []})
        return base(req)

    return ans


def _add_ne_cover(m, url):
    h = m.call(PSYMS['ne_cover_hash'], a0=m.cstr(url), count=2_000_000)
    p = f'/mnt/mmc/.m1plus/ne-art/{h:08x}-250.jpg'
    if p not in m.present:
        m.present.add(p)
        m.fs[p] = b'\xff\xd8\xff\xe0' + b'x' * 16
        m.images['file://' + p] = (40, 40, bytes((90, 90, 90, 255)) * (40 * 40))
    return p


def _artist_row(i, name=None, alias=None):
    return {'id': 3000 + i, 'name': name or f'Artist {i}', 'alias': [alias or f'Alias {i}'],
            'img1v1Url': f'https://p2.music.126.net/ar{i}.jpg'}


def _artist_list_body(rows, more):
    return _body({'code': 200, 'more': more, 'artists': rows})


def _artist_album(i, year=2020):
    return {'id': 5000 + i, 'name': f'Album {i}', 'picUrl': f'https://p1.music.126.net/al{i}.jpg',
            'publishTime': {2019: 1546300800000, 2020: 1577836800000, 2021: 1609459200000}.get(year, 1577836800000)}


def _artist_album_body(rows, more):
    return _body({'code': 200, 'more': more, 'hotAlbums': rows})


def artist_ui_tests(ctx):
    """NetEase artist browse UI (patch/nepage.c): root Artists, filter bars, vertical artist list, artist L1, hot songs, albums, paging, Back and errors."""
    expect = ctx.expect

    def chip(m, label, row, off=0):
        texts, _, _, _ = page_paint(m, off)
        for t, (x, y, w, h) in texts:
            ay = y + off
            if t == label and ((row == 0 and ay < 81) or (row == 1 and 81 <= ay < 110) or (row == 2 and ay >= 110)):
                return x, y, w, h
        raise AssertionError(f'no {label!r} filter chip in row {row}: {[t for t, _ in texts]}')

    def tap_chip(m, label, row, off=0):
        x, y, w, h = chip(m, label, row, off)
        page_tap(m, y + h // 2, x=x + w // 2, off=off)

    def selected_pill(m, label, row, off=0):
        x, y, w, h = chip(m, label, row, off)
        _, _, _, fills = page_paint(m, off)
        return (0xff2e2c2c, x + 1, (y + 1) & 0xffffffff, w - 2, h - 2) in fills

    font = Ttf(os.path.join(WORK, 'rootfs/release/assets/default/raw/fonts/default.ttf'))

    def open_artists(state):
        m = page_m(_artist_route(state), logged=True)
        chip_on, chip_off = m.widgets['label_chip_on'], m.widgets['label_chip_off']
        m.measure_w = lambda w, t: StbText(font, 16).layout(t)[1] if w in (chip_on, chip_off) else len(t) * 8
        page_open(m)
        m.call(PSYMS['ne_api_step'], count=200_000_000)
        page_tick(m)
        _drain_likes(m)
        page_tap(m, text_y(m, 'Artists'))
        return m

    def scroll_bottom(m, margin=40):
        h = m.props.get((m.sv, 'virtual_h'), O['GRID_VIEW_H'])
        off = max(0, h - O['GRID_VIEW_H'] - margin)
        m.props[(m.sv, 'yoffset')] = off
        scroll_to(m, off)
        return off

    # root row order/icons are covered in ui_tests; the logged-out root stays one row
    mu = page_m(_artist_route(), logged=False)
    page_open(mu)
    tu = paint_text(mu)
    expect('Cached Songs' in tu and 'Artists' not in tu and 'Charts' not in tu and not mu.site.reqs,
           f'the logged-out root still offers only Cached Songs with no artists row ({tu})')

    # filter bars paint at the top of the artist page, selected All/Popular pills highlighted
    state = {}
    m = open_artists(state)
    expect(m.props.get((m.widgets['label_status'], 'visible')) == 1 and m.wtext.get(m.widgets['label_status']) == 'Loading…'
           and m.props.get((m.widgets['ne_spin'], 'visible')) == 1, 'opening Artists shows Loading… and the spinner while its list request is queued')
    texts = paint_text(m)
    area = ('All', 'Chinese', 'Western', 'Japanese', 'Korean', 'Other')
    types = ('All', 'Male', 'Female', 'Group')
    init_labels = ('Popular',) + tuple(chr(c) for c in range(65, 91)) + ('#',)
    expect(all(k in texts for k in area + types + init_labels) and texts.count('All') == 2,
           f'the artist page paints the area, type and all 28 initial filter chips ({texts})')
    expect(chip(m, 'All', 0)[1] < chip(m, 'All', 1)[1]
           and max(chip(m, k, 0)[1] for k in area) < min(chip(m, k, 1)[1] for k in types)
           and max(chip(m, k, 1)[1] for k in types) < min(chip(m, k, 2)[1] for k in init_labels),
           'the area and type filter rows sit above the wrapped initial filter rows')
    expect(selected_pill(m, 'All', 0) and selected_pill(m, 'All', 1) and selected_pill(m, 'Popular', 2)
           and not selected_pill(m, 'Chinese', 0) and not selected_pill(m, 'Male', 1) and not selected_pill(m, 'A', 2),
           'the selected All area/type and Popular initial chips paint their highlight pills')
    ptexts, _, _, _ = page_paint(m)
    rects = {t: r for t, r in ptexts if t in init_labels and r[1] >= 110}
    expect(set(rects) == set(init_labels), f'all 28 initial filter labels paint in row 2 ({sorted(rects)})')
    expect(all(x >= 5 and x + w <= 315 and w <= 310 and h == 26 and y >= 110 for x, y, w, h in rects.values()),
           f'all 28 initial chips paint inside x 5..315 at the 310 px cap with 26 px height ({rects})')
    overlaps = [(a, b) for a in init_labels for b in init_labels if a < b
                and rects[a][0] < rects[b][0] + rects[b][2] and rects[b][0] < rects[a][0] + rects[a][2]
                and rects[a][1] < rects[b][1] + rects[b][3] and rects[b][1] < rects[a][1] + rects[a][3]]
    expect(not overlaps, f'wrapped initial chips never overlap ({overlaps[:4]})')
    expect(len({rects[k][1] for k in init_labels[1:-1]}) >= 2,
           f'the 28 initial chips wrap onto multiple y lines ({sorted({rects[k][1] for k in init_labels})})')
    for labels, y0, y1, ey, name in ((area, 0, 81, 54, 'area'), (types, 81, 110, 82, 'type')):
        rows = {}
        for t, r in ptexts:
            if t in labels and y0 <= r[1] < y1:
                rows.setdefault(r[1], {})[t] = r
        expect(set(rows) == {ey} and set(rows[ey]) == set(labels),
               f'the {name} filter chips paint on one line at y {ey} ({rows})')
        ordered = sorted(rows[ey].values(), key=lambda r: r[0])
        expect(all(r[3] == 26 for r in ordered) and ordered[0][0] == 5
               and all(ordered[i + 1][0] - (ordered[i][0] + ordered[i][2]) == 2 for i in range(len(ordered) - 1))
               and ordered[-1][0] + ordered[-1][2] == 315,
               f'the {name} filter line starts at x 5, keeps 2 px gaps and fills to x 315 ({ordered})')
    m.styled = []
    ptexts, pstyles, _, _ = page_paint(m)
    filter_labels = set(area + types + init_labels)
    chip_styles = [(t, s) for (t, _), s in zip(ptexts, pstyles) if t in filter_labels]
    expect([t for t, s in chip_styles if s == 'label_chip_on'] == ['All', 'All', 'Popular']
           and all(s == 'label_chip_off' for t, s in chip_styles if s != 'label_chip_on')
           and len(chip_styles) == len(area) + len(types) + len(init_labels)
           and not m.styled and not any(c[0] in ('widget_set_style', 'value_set_uint32') for c in m.calls),
           f'selected filter chips paint the hidden white label_chip_on style, unselected chips label_chip_off, with no style mutation or invalidation during paint ({chip_styles}, {m.calls})')
    step_ok = m.call(PSYMS['ne_api_step'], count=200_000_000)
    expect(step_ok == 1 and len(state.get('artist_calls', [])) == 1,
           'the first artist list request is queued for the worker')
    req = m.site.reqs[-1]
    expect(req['url'] == 'https://interface.music.163.com/api/v1/artist/list'
           and form_dict(req) == {'type': '-1', 'area': '-1', 'initial': '-1', 'limit': '30', 'offset': '0'},
           f'the first artist list request uses All / All / Popular and offset 0 ({req["form"]})')
    page_tick(m)

    # empty artist list: No Results, unlogged-like status, filters still paint
    me = open_artists({'artist_list': _artist_list_body([], False)})
    me.call(PSYMS['ne_api_step'], count=200_000_000); page_tick(me)
    expect(me.props.get((me.widgets['label_status'], 'visible')) == 1 and me.wtext.get(me.widgets['label_status']) == 'No Results'
           and 'Chinese' in paint_text(me) and 'Other' in paint_text(me),
           'an empty artist list paints No Results and keeps the filter bars')

    # error: Can't connect, tapping status retries the same filter
    tries = {'n': 0}

    def flaky(req, form):
        tries['n'] += 1
        return _artist_list_body([_artist_row(1)], False) if tries['n'] > 1 else {'rc': 0, 'code': 500, 'body': b''}

    mf = open_artists({'artist_list': flaky})
    mf.call(PSYMS['ne_api_step'], count=200_000_000); page_tick(mf)
    expect(mf.props.get((mf.widgets['label_status'], 'visible')) == 1 and mf.wtext.get(mf.widgets['label_status']) == "Can't connect"
           and 'Artist 1' not in paint_text(mf), 'a failed artist list shows Can\'t connect')
    page_click(mf, 'label_status')
    expect(mf.wtext.get(mf.widgets['label_status']) == 'Loading…' and mf.props.get((mf.widgets['ne_spin'], 'visible')) == 1,
           'tapping the artist list error line retries it')
    mf.call(PSYMS['ne_api_step'], count=200_000_000); page_tick(mf)
    expect('Artist 1' in paint_text(mf), 'the retried artist list paints its rows')

    # artist rows: 40 px covers at x8, title x56, chevron, 52 px single-line pitch (no alias sub line)
    state = {'artist_list': _artist_list_body([_artist_row(1, alias='JJ Lin'), _artist_row(2)], True)}
    m = open_artists(state)
    _add_ne_cover(m, 'https://p2.music.126.net/ar1.jpg'); _add_ne_cover(m, 'https://p2.music.126.net/ar2.jpg')
    m.call(PSYMS['ne_api_step'], count=200_000_000); page_tick(m)
    texts = paint_text(m)
    expect('Artist 1' in texts and 'Artist 2' in texts and 'JJ Lin' not in texts,
           f'artist rows paint the name only, not the alias sub line ({texts})')
    title1 = next(r for t, r in m.texts if t == 'Artist 1')
    title2 = next(r for t, r in m.texts if t == 'Artist 2')
    expect(title1[0] == 56 and title2[0] == 56 and title2[1] - title1[1] == 52,
           f'artist titles sit at x 56 on a single-line 52 px pitch ({title1}, {title2})')
    _, _, blits, _ = page_paint(m)
    covers = [b[2] for b in blits if b[2][2:] == (40, 40)]
    chevs = [b[2] for b in blits if b[2][2:] == (10, 16)]
    expect(len(covers) >= 2 and all(c[0] == 8 for c in covers) and covers[1][1] - covers[0][1] == 52
           and len(chevs) >= 2 and all(c[0] == 288 for c in chevs),
           f'artist rows use 40 px covers at x 8 and the shared chevron ({covers}, {chevs})')
    expect(not [b for b in blits if b[2][2:] == (24, 24)] and 'pod_ic_netease' in m.loads,
           'artist rows do not use 24 px menu icons; a missing cover uses the stock placeholder')

    # filter changes reset offset 0, cancel stale generations and request the selected area/type
    calls = []

    def list_by_form(req, form):
        area, typ, off = form.get('area'), form.get('type'), form.get('offset')
        calls.append((area, typ, off))
        if area == '7' and typ == '1':
            rows = [_artist_row(20 + i, f'CN Male {i}') for i in range(30)]
        elif area == '7':
            rows = [_artist_row(10 + i, f'CN Artist {i}') for i in range(30)]
        else:
            rows = [_artist_row(1 + i, f'All Artist {1 + i}') for i in range(30)]
        return _artist_list_body(rows, True)

    state = {'artist_list': list_by_form}
    m = open_artists(state)
    m.call(PSYMS['ne_api_step'], count=200_000_000); page_tick(m)
    expect('All Artist 1' in paint_text(m) and calls == [('-1', '-1', '0')], 'the unfiltered artist list paints rows')
    ptexts, _, _, _ = page_paint(m)
    init_rects = [r for t, r in ptexts if t in init_labels and r[1] >= 110]
    init_lines = len({r[1] for r in init_rects})
    area_lines = len({r[1] for t, r in ptexts if t in area and t != 'All' and r[1] < 110})
    type_lines = len({r[1] for t, r in ptexts if t in types and t != 'All' and r[1] < 110})
    filter_bottom = max(r[1] + r[3] for r in init_rects)
    artist_top = 54 + (area_lines + type_lines + init_lines) * 28 + 2
    title1 = next(r for t, r in m.texts if t == 'All Artist 1')
    content_h = m.props.get((m.sv, 'virtual_h'), 0)
    expect(init_lines >= 2 and area_lines == 1 and type_lines == 1 and artist_top > filter_bottom
           and title1[1] == artist_top + 14 and content_h == artist_top + 30 * 52 + 24,
           f'the first artist row and content height follow the wrapped filter ({area_lines}, {type_lines}, {init_lines}, {filter_bottom}, {artist_top}, {title1}, {content_h})')
    page_tick(m)
    expect(calls == [('-1', '-1', '0')], 'no second page at the top')
    scroll_bottom(m); page_tick(m)
    expect(calls == [('-1', '-1', '0')], 'scrolling near the bottom queues offset 30 without sending it synchronously')
    # while offset 30 is queued the user changes the area to Chinese: offset 0, type stays All
    tap_chip(m, 'Chinese', 0)
    expect(m.wtext.get(m.widgets['label_status']) == 'Loading…' and m.props.get((m.widgets['ne_spin'], 'visible')) == 1
           and not selected_pill(m, 'All', 0) and selected_pill(m, 'Chinese', 0) and selected_pill(m, 'All', 1),
           'tapping Chinese resets the list and moves the area highlight while keeping All types')
    expect('All Artist 1' not in paint_text(m), 'a filter change clears the old artist rows at once')
    expect(m.call(PSYMS['ne_api_step'], count=200_000_000) == 1, 'the cancelled offset 30 job is skipped and the Chinese offset 0 request runs')
    page_tick(m)
    expect(calls == [('-1', '-1', '0'), ('7', '-1', '0')]
           and 'CN Artist 0' in paint_text(m) and 'All Artist 1' not in paint_text(m),
           f'the Chinese artist list paints after its request without the cancelled page ({calls})')
    tap_chip(m, 'Male', 1)
    m.call(PSYMS['ne_api_step'], count=200_000_000); page_tick(m)
    expect(calls[-1] == ('7', '1', '0') and 'CN Male 0' in paint_text(m)
           and selected_pill(m, 'Chinese', 0) and selected_pill(m, 'Male', 1),
           f'tapping Male requests area 7 type 1 offset 0 and keeps Chinese selected ({calls})')
    n_before = len(calls)
    tap_chip(m, 'Male', 1)
    expect(len(calls) == n_before and m.call(PSYMS['ne_api_step'], count=200_000_000) == 0,
           'tapping the already selected filter does not reload')

    # initial filter row: C/A/#/Popular send initial while keeping area/type, clear the list and discard stale pages
    init_calls = []

    def list_by_initial(req, form):
        key = (form.get('area'), form.get('type'), form.get('initial'), form.get('offset'))
        init_calls.append(key)
        tag = f'{key[0]}/{key[1]}/{key[2]}/{key[3]}'
        base = 1000 + int(key[3])
        return _artist_list_body([_artist_row(base + i, f'Init {tag} {i}') for i in range(30)], True)

    m = open_artists({'artist_list': list_by_initial})
    m.call(PSYMS['ne_api_step'], count=200_000_000); page_tick(m)
    expect(init_calls == [('-1', '-1', '-1', '0')] and 'Init -1/-1/-1/0 0' in paint_text(m)
           and selected_pill(m, 'Popular', 2),
           f'the default Popular artist list requests initial -1 ({init_calls})')
    tap_chip(m, 'Chinese', 0)
    m.call(PSYMS['ne_api_step'], count=200_000_000); page_tick(m)
    tap_chip(m, 'Male', 1)
    m.call(PSYMS['ne_api_step'], count=200_000_000); page_tick(m)
    expect(init_calls[-1] == ('7', '1', '-1', '0') and selected_pill(m, 'Popular', 2),
           f'area/type filters keep initial -1 before a letter is chosen ({init_calls})')
    scroll_bottom(m); page_tick(m)
    expect(init_calls[-1] == ('7', '1', '-1', '0'),
           'scrolling near the bottom queues the next initial page without sending it')
    tap_chip(m, 'C', 2)
    expect(m.wtext.get(m.widgets['label_status']) == 'Loading…' and not selected_pill(m, 'Popular', 2)
           and selected_pill(m, 'C', 2) and selected_pill(m, 'Chinese', 0) and selected_pill(m, 'Male', 1)
           and 'Init 7/1/-1/0 0' not in paint_text(m),
           'tapping C selects the letter, keeps area/type and clears the old artist list at once')
    expect(m.call(PSYMS['ne_api_step'], count=200_000_000) == 1,
           'the cancelled offset 30 page for Popular is skipped and initial 67 offset 0 runs')
    page_tick(m)
    req = m.site.reqs[-1]
    expect(init_calls[-1] == ('7', '1', '67', '0') and 'Init 7/1/67/0 0' in paint_text(m)
           and 'Init 7/1/-1/30 0' not in paint_text(m)
           and form_dict(req) == {'type': '1', 'area': '7', 'initial': '67', 'limit': '30', 'offset': '0'},
           f'tapping C requests initial 67 offset 0 keeping area/type without the cancelled page ({init_calls[-1]}, {req["form"]})')
    tap_chip(m, 'A', 2)
    m.call(PSYMS['ne_api_step'], count=200_000_000); page_tick(m)
    expect(init_calls[-1] == ('7', '1', '65', '0') and selected_pill(m, 'A', 2)
           and 'Init 7/1/65/0 0' in paint_text(m),
           f'tapping A requests initial 65 offset 0 ({init_calls[-1]})')
    tap_chip(m, '#', 2)
    m.call(PSYMS['ne_api_step'], count=200_000_000); page_tick(m)
    expect(init_calls[-1] == ('7', '1', '0', '0') and selected_pill(m, '#', 2)
           and 'Init 7/1/0/0 0' in paint_text(m),
           f'tapping # requests initial 0 ({init_calls[-1]})')
    m.wall += NE_LIST_TTL_S + 1
    tap_chip(m, 'Popular', 2)
    m.call(PSYMS['ne_api_step'], count=200_000_000); page_tick(m)
    expect(init_calls[-1] == ('7', '1', '-1', '0') and selected_pill(m, 'Popular', 2),
           f'tapping Popular requests initial -1 once its cache expired ({init_calls[-1]})')
    n_before = len(init_calls)
    tap_chip(m, 'Popular', 2)
    expect(len(init_calls) == n_before and m.call(PSYMS['ne_api_step'], count=200_000_000) == 0,
           'tapping the already selected initial chip does not reload')

    # a selected letter carries through paging and area/type changes
    m.wall += NE_LIST_TTL_S + 1
    tap_chip(m, 'C', 2)
    m.call(PSYMS['ne_api_step'], count=200_000_000); page_tick(m)
    scroll_bottom(m); page_tick(m)
    expect(init_calls[-1] == ('7', '1', '67', '0'),
           'a selected letter keeps the next page request unsent until the worker runs')
    m.call(PSYMS['ne_api_step'], count=200_000_000)
    expect(init_calls[-1] == ('7', '1', '67', '30') and m.site.reqs[-1]['form'] == [
               ('type', '1'), ('area', '7'), ('initial', '67'), ('limit', '30'), ('offset', '30')],
           f'the next page carries the selected initial ({init_calls[-1]}, {m.site.reqs[-1]["form"]})')
    page_tick(m)
    tap_chip(m, 'Western', 0)
    m.call(PSYMS['ne_api_step'], count=200_000_000); page_tick(m)
    expect(init_calls[-1] == ('96', '1', '67', '0') and selected_pill(m, 'C', 2) and selected_pill(m, 'Western', 0),
           f'changing area keeps the selected initial ({init_calls[-1]})')
    tap_chip(m, 'Female', 1)
    m.call(PSYMS['ne_api_step'], count=200_000_000); page_tick(m)
    expect(init_calls[-1] == ('96', '2', '67', '0') and selected_pill(m, 'C', 2) and selected_pill(m, 'Female', 1),
           f'changing type keeps the selected initial ({init_calls[-1]})')

    # paging near bottom appends a page without duplicating ids or leaving a stale row
    reqs = []
    pages = {
        0: lambda req, form: (reqs.append(form), _artist_list_body([_artist_row(i) for i in range(1, 31)], True))[1],
        30: lambda req, form: (reqs.append(form), _artist_list_body([_artist_row(30), _artist_row(31)], False))[1],
    }
    m = open_artists({'artist_pages': pages})
    m.call(PSYMS['ne_api_step'], count=200_000_000); page_tick(m)
    expect([f.get('offset') for f in reqs] == ['0'] and 'Artist 1' in paint_text(m), 'artist page 1 loads at offset 0')
    off = scroll_bottom(m); page_tick(m)
    expect([f.get('offset') for f in reqs] == ['0'] and 'Loading…' in paint_text(m, off),
           f'while the next artist page is queued the footer paints Loading… ({reqs})')
    m.call(PSYMS['ne_api_step'], count=200_000_000)
    expect([f.get('offset') for f in reqs] == ['0', '30'] and reqs[-1].get('limit') == '30',
           f'scrolling near the bottom sends offset 30 with limit 30 ({reqs})')
    page_tick(m)
    h = m.props.get((m.sv, 'virtual_h'), 0)
    bottom = paint_text(m, max(0, h - O['GRID_VIEW_H']))
    expect('Artist 31' in bottom and bottom.count('Artist 30') <= 1 and 'Loading…' not in bottom,
           f'the second artist page appends once and skips duplicate ids ({bottom})')
    page_tick(m)
    expect([f.get('offset') for f in reqs] == ['0', '30'], 'more=false ends artist paging')

    # a failed next page paints the footer error and retries the same offset
    fails = {'n': 0}
    pages = {
        0: _artist_list_body([_artist_row(i) for i in range(1, 31)], True),
        30: lambda req, form: (fails.__setitem__('n', fails['n'] + 1), {'rc': 0, 'code': 500, 'body': b''} if fails['n'] == 1
                               else _artist_list_body([_artist_row(31)], False))[1],
    }
    m = open_artists({'artist_pages': pages})
    m.call(PSYMS['ne_api_step'], count=200_000_000); page_tick(m)
    off = scroll_bottom(m); page_tick(m)
    m.call(PSYMS['ne_api_step'], count=200_000_000); page_tick(m)
    h = m.props.get((m.sv, 'virtual_h'), 0)
    footer = max(0, h - O['GRID_VIEW_H'])
    expect("Can't connect" in paint_text(m, footer), 'a failed artist page paints its retry footer')
    err_y = text_y(m, "Can't connect", off=footer)
    page_tap(m, err_y, off=footer)
    m.call(PSYMS['ne_api_step'], count=200_000_000); page_tick(m)
    h = m.props.get((m.sv, 'virtual_h'), 0)
    expect(fails['n'] == 2 and 'Artist 31' in paint_text(m, max(0, h - O['GRID_VIEW_H'])),
           'tapping the failed artist footer retries offset 30 and appends page 2')

    # artist L1 menu, hot songs (Play/Shuffle/menu/like/play) and albums (paging/album page/play/Back)
    state = {
        'artist_list': _artist_list_body([_artist_row(1, '林俊杰', alias='JJ Lin'), _artist_row(2, 'Second')], False),
        'artist_songs': _body({'code': 200, 'hotSongs': [json.loads(SONG_A), json.loads(SONG_B)]}),
        'artist_album_pages': {
            0: _artist_album_body([_artist_album(i, 2020 if i % 2 else 2021) for i in range(1, 31)], True),
            30: _artist_album_body([_artist_album(31, 2020)], False),
        },
    }
    m = open_artists(state)
    m.call(PSYMS['ne_api_step'], count=200_000_000); page_tick(m)
    expect('林俊杰' in paint_text(m), 'the artist list paints the artist name')
    page_tap(m, text_y(m, '林俊杰'))
    expect(m.wtext.get(m.widgets['label_title']) == '林俊杰' and m.wtext.get(m.widgets['nemusic_title']) == '林俊杰',
           f'the artist L1 page title is the artist name ({m.wtext.get(m.widgets["label_title"])!r})')
    m.loads = []
    texts = paint_text(m)
    expect('Hot Songs' in texts and 'Albums' in texts and m.call(PSYMS['ne_api_step'], count=200_000_000) == 0,
           f'the artist L1 menu is static with Hot Songs and Albums ({texts})')
    _, _, blits, _ = page_paint(m)
    icons = [b[2] for b in blits if b[2][2:] == (24, 24)]
    expect(len(icons) == 2 and all(b[0] == 16 for b in icons) and sorted(b[1] for b in icons)[1] - sorted(b[1] for b in icons)[0] == 52
           and 'pod_ic_songs' in m.loads and 'pod_ic_albums' in m.loads and not [b for b in blits if b[2][2:] == (40, 40)],
           f'the artist L1 uses 24 px menu icons at x 16 on a 52 px pitch ({blits}, {m.loads})')

    page_tap(m, text_y(m, 'Hot Songs'))
    expect(m.wtext.get(m.widgets['label_status']) == 'Loading…' and m.props.get((m.widgets['ne_spin'], 'visible')) == 1,
           'Hot Songs starts a loading track list')
    m.call(PSYMS['ne_api_step'], count=200_000_000); page_tick(m)
    hot_req = m.site.reqs[-1]
    expect(hot_req['url'] == 'https://interface.music.163.com/api/artist/3001' and hot_req['body'] == b'' and hot_req['form'] == [],
           f'Hot Songs requests /api/artist/<id> with an empty POST ({hot_req["url"]}, {hot_req["body"]})')
    texts = paint_text(m)
    expect('Song A' in texts and 'Song B' in texts and 'VIP' in texts and 'TRIAL' in texts
           and m.props.get((m.widgets['ne_play'], 'visible')) == 1 and m.props.get((m.widgets['ne_shuffle'], 'visible')) == 1,
           f'Hot Songs paints parsed song rows, badges and Play/Shuffle pills ({texts})')
    m.traps[PSYMS['ne_play_start']] = 'play'; m.handlers[PSYMS['ne_play_start']] = 'play_trap'; m.trap_log = []
    page_tap(m, text_y(m, 'Song B'))
    expect(len(m.trap_log) == 1 and m.trap_log[0][0] == 'play' and m.trap_log[0][2:] == (2, 1, 0),
           f'a hot song row starts playback at that row ({m.trap_log})')
    m.trap_log = []
    page_click(m, 'ne_play')
    expect(m.trap_log and m.trap_log[0][2:] == (2, 0, 0), 'Hot Songs Play starts at the first row')
    m.trap_log = []
    page_click(m, 'ne_shuffle')
    expect(m.trap_log and m.trap_log[0][2:] == (2, 0, 1), 'Hot Songs Shuffle starts at the first row shuffled')
    m.trap_log = []
    page_tap(m, text_y(m, 'Song A'), x=300)
    expect(m.props.get((m.widgets['rm_card'], 'visible')) == 1 and m.wtext.get(m.widgets['rm_label0']) == 'Play Now'
           and m.wtext.get(m.widgets['rm_label1']) == 'Like', 'a hot song row ... sheet offers Play Now and Like')
    page_click(m, 'rm_item0')
    expect(m.trap_log and m.trap_log[0][2:] == (2, 0, 0), 'the hot-song row sheet Play Now starts that row')
    page_tap(m, text_y(m, 'Song A'), x=300)
    page_click(m, 'rm_item1')
    expect(m.call(PSYMS['ne_api_step'], count=100_000_000) == 1
           and any(q['url'].endswith('/api/radio/like') and form_dict(q).get('trackId') == '1001' and form_dict(q).get('like') == 'true'
                   for q in m.site.reqs), 'Like queues a like=true request for the hot song row')
    page_tick(m)
    page_tap(m, text_y(m, 'Song A'), x=300)
    expect(m.wtext.get(m.widgets['rm_label1']) == 'Unlike', 'a successful hot-song Like switches the row sheet to Unlike')

    # Back to the artist L1, then Albums: paged list, 64 px two-line rows, album page and Back chain
    page_click(m, 'btn_return')   # closes the open row sheet first
    page_click(m, 'btn_return')
    expect(m.wtext.get(m.widgets['label_title']) == '林俊杰' and 'Hot Songs' in paint_text(m) and 'Song A' not in paint_text(m),
           'Back from Hot Songs restores the static artist L1 page')
    page_tap(m, text_y(m, 'Albums'))
    m.call(PSYMS['ne_api_step'], count=200_000_000); page_tick(m)
    album_req = m.site.reqs[-1]
    expect('/api/artist/albums/3001' in album_req['url'] and form_dict(album_req) == {'limit': '30', 'offset': '0'},
           f'Albums requests /api/artist/albums/<id> at offset 0 ({album_req["url"]}, album_req["form"])')
    texts = paint_text(m)
    expect('Album 1' in texts and '2021' in texts and 'Album 2' in texts and '2020' in texts,
           f'the artist album list paints names and release years ({texts})')
    m.click('btn_more'); m.click('vs_item5'); m.click('vs_scrim')   # the list view geometry and paging below
    paint_text(m)
    a1 = next(r for t, r in m.texts if t == 'Album 1')
    a2 = next(r for t, r in m.texts if t == 'Album 2')
    y1 = next(r for t, r in m.texts if t == '2020')
    expect(a1[0] == 56 and a1[1] == 69 and y1[0] == 56 and y1[1] == 95 and a2[1] - a1[1] == 64,
           f'artist album rows keep the two-line 64 px geometry ({a1}, {y1}, {a2})')
    _, _, blits, _ = page_paint(m)
    covers = [b[2] for b in blits if b[2][2:] == (40, 40)]
    expect(covers and all(c[0] == 8 for c in covers), 'artist album rows use 40 px covers at x 8')
    scroll_bottom(m); page_tick(m)
    expect(len(state.get('album_calls', [])) == 1, 'scrolling the album list queues the next page')
    m.call(PSYMS['ne_api_step'], count=200_000_000); page_tick(m)
    expect(form_dict(m.site.reqs[-1]) == {'limit': '30', 'offset': '30'}
           and 'Album 31' in paint_text(m, max(0, m.props.get((m.sv, 'virtual_h'), 0) - O['GRID_VIEW_H'])),
           'the next artist album page requests offset 30 and appends Album 31')
    page_tap(m, text_y(m, 'Album 31', off=max(0, m.props.get((m.sv, 'virtual_h'), 0) - O['GRID_VIEW_H'])),
             off=max(0, m.props.get((m.sv, 'virtual_h'), 0) - O['GRID_VIEW_H']))
    m.call(PSYMS['ne_api_step'], count=200_000_000); page_tick(m)
    expect(m.site.reqs[-1]['url'].endswith('/api/v1/album/5031') and form_dict(m.site.reqs[-1]) == {}
           and 'Song A' in paint_text(m) and m.props.get((m.widgets['ne_play'], 'visible')) == 1,
           f'tapping an artist album opens the existing album songs page with playback ({m.site.reqs[-1]["url"]})')
    m.traps[PSYMS['ne_play_start']] = 'play'; m.handlers[PSYMS['ne_play_start']] = 'play_trap'; m.trap_log = []
    page_tap(m, text_y(m, 'Song A'))
    expect(m.trap_log and m.trap_log[0][2:] == (2, 0, 0), 'an artist album song plays through ne_play_start')
    m.wall += NE_LIST_TTL_S + 1
    page_click(m, 'btn_return')
    bottom = max(0, m.props.get((m.sv, 'virtual_h'), 0) - O['GRID_VIEW_H'])
    expect(m.wtext.get(m.widgets['label_title']) == 'Albums'
           and m.props.get((m.widgets['label_status'], 'visible')) == 0
           and m.props.get((m.widgets['ne_spin'], 'visible')) == 0
           and 'Album 31' in paint_text(m, bottom),
           'Back from an album restores cached artist Albums immediately with no Loading')
    expect(m.call(PSYMS['ne_api_step'], count=200_000_000) == 1, 'Back queues the artist Albums background refresh')
    page_tick(m)
    expect('Album 31' in paint_text(m, max(0, m.props.get((m.sv, 'virtual_h'), 0) - O['GRID_VIEW_H'])),
           'an equal artist Albums refresh keeps the cached second page')
    page_click(m, 'btn_return')
    expect(m.wtext.get(m.widgets['label_title']) == '林俊杰' and 'Album 1' not in paint_text(m), 'Back restores the artist L1 with no stale album rows')
    page_click(m, 'btn_return')
    expect(m.wtext.get(m.widgets['label_title']) == 'Artists'
           and m.props.get((m.widgets['label_status'], 'visible')) == 0
           and m.props.get((m.widgets['ne_spin'], 'visible')) == 0
           and '林俊杰' in paint_text(m),
           'Back restores the cached Artists list immediately with no Loading')
    expect(m.call(PSYMS['ne_api_step'], count=200_000_000) == 1, 'Back queues the Artists background refresh')
    page_tick(m)
    expect('林俊杰' in paint_text(m), 'the restored Artists list paints its rows')

    # Back restores the filter selection and scroll offset of the artist list
    def back_list(req, form):
        area, typ, initial = form.get('area'), form.get('type'), form.get('initial')
        if area == '7' and typ == '1' and initial == '67':
            return _artist_list_body([_artist_row(40 + i, f'CN Male {i}') for i in range(30)], False)
        return _artist_list_body([_artist_row(1), _artist_row(2)], False)

    state = {'artist_list': back_list}
    m = open_artists(state)
    m.call(PSYMS['ne_api_step'], count=200_000_000); page_tick(m)
    tap_chip(m, 'Chinese', 0)
    m.call(PSYMS['ne_api_step'], count=200_000_000); page_tick(m)
    tap_chip(m, 'Male', 1)
    m.call(PSYMS['ne_api_step'], count=200_000_000); page_tick(m)
    tap_chip(m, 'C', 2)
    m.call(PSYMS['ne_api_step'], count=200_000_000); page_tick(m)
    off = 300
    m.props[(m.sv, 'yoffset')] = off; scroll_to(m, off)
    page_tick(m)
    page_tap(m, text_y(m, 'CN Male 7', off=off), off=off)
    expect(m.wtext.get(m.widgets['label_title']) == 'CN Male 7' and m.call(PSYMS['ne_api_step'], count=200_000_000) == 0,
           'an artist row at a scrolled offset opens its L1 page without a request')
    page_tap(m, text_y(m, 'Albums'))
    m.call(PSYMS['ne_api_step'], count=200_000_000); page_tick(m)
    page_click(m, 'btn_return')
    expect(m.wtext.get(m.widgets['label_title']) == 'CN Male 7', 'Back from Albums restores the artist L1')
    m.wall += NE_LIST_TTL_S + 1
    page_click(m, 'btn_return')
    expect(m.wtext.get(m.widgets['label_title']) == 'Artists'
           and m.props.get((m.widgets['label_status'], 'visible')) == 0
           and m.props.get((m.widgets['ne_spin'], 'visible')) == 0
           and m.props.get((m.sv, 'yoffset')) == off and m.word(m.sv + O['SC_YOFF']) == off
           and selected_pill(m, 'Chinese', 0, off=off) and selected_pill(m, 'Male', 1, off=off)
           and selected_pill(m, 'C', 2, off=off) and not selected_pill(m, 'All', 0, off=off)
           and not selected_pill(m, 'Popular', 2, off=off) and 'CN Male 7' in paint_text(m, off),
           'Back restores the cached filtered artist list, pills and scroll offset with no Loading')
    expect(m.call(PSYMS['ne_api_step'], count=200_000_000) == 1, 'Back queues the filtered artist list background refresh')
    page_tick(m)
    expect(form_dict(m.site.reqs[-1]) == {'type': '1', 'area': '7', 'initial': '67', 'limit': '30', 'offset': '0'},
           'Back requests the artist list with the selected area, type and initial')
    expect(m.props.get((m.sv, 'yoffset')) == off and 'CN Male 7' in paint_text(m, off),
           f'Back keeps the filtered artist list scroll and rows after an equal refresh ({m.props.get((m.sv, "yoffset"))})')

    # logout from an artist page resets to the unlogged root with no Artists row
    state = {'artist_list': _artist_list_body([_artist_row(1)], False)}
    m = open_artists(state)
    m.call(PSYMS['ne_api_step'], count=200_000_000); page_tick(m)
    tap_chip(m, 'C', 2)
    m.call(PSYMS['ne_api_step'], count=200_000_000); page_tick(m)
    page_tap(m, text_y(m, 'Artist 1'))
    rr = _s32(m.call(PSYMS['ne_api_logout'], a0=77, count=2_000_000))
    expect(rr == NE_OK and m.call(PSYMS['ne_api_step'], count=200_000_000) == 1, 'logout queues and runs its result')
    page_tick(m)
    texts = paint_text(m)
    expect('Sign in to NetEase Cloud Music' in texts and 'Cached Songs' in texts and 'Artists' not in texts
           and 'Hot Songs' not in texts, 'logout resets an artist page to the unlogged root')


def search_tests(ctx):
    """NetEase song search: API scope/parser, keyboard entry, category chips/results/navigation/cache, playback and cached query."""
    expect = ctx.expect
    songs = [
        {'id': 8801, 'name': '周杰伦 Song', 'ar': [{'name': 'Artist'}], 'al': {'name': 'Album', 'picUrl': 'https://p1.music.126.net/s'},
         'dt': 240000, 'fee': 1, 'freeTrialInfo': {'start': 0, 'end': 30}},
        {'id': 8802, 'name': 'Second Hit', 'ar': [{'name': 'Solo'}], 'al': {'name': 'Other', 'picUrl': 'https://p1.music.126.net/o'},
         'dt': 180000, 'fee': 0},
    ]
    mm = api_m([_body({'code': 200, 'result': {'songs': songs, 'hasMore': True}})])
    rr = _s32(mm.call(PSYMS['ne_api_rows'], a0=NE_SCOPE_SEARCH, a1=mm.cstr('周 杰伦'), a2=50, a3=9, count=2_000_000))
    expect(rr == NE_OK and mm.call(PSYMS['ne_api_step'], count=200_000_000) == 1, 'search rows request queues and runs')
    res = api_take(mm)
    expect(res and res['kind'] == K_ROWS and res['code'] == NE_OK and res['more'] == 1 and res['raw_n'] == 2 and res['next_offset'] == 52
           and [x['id'] for x in res['rows']] == ['8801', '8802'] and res['rows'][0]['title'] == '周杰伦 Song'
           and res['rows'][0]['flags'] & (NE_BADGE_VIP | NE_BADGE_TRIAL) == (NE_BADGE_VIP | NE_BADGE_TRIAL)
           and res['rows'][1]['art'] == 'https://p1.music.126.net/o',
           f'search parses result.songs and paging metadata ({res})')
    req = mm.site.reqs[0]
    expect(req['url'] == 'https://interface.music.163.com/api/search/get'
           and form_dict(req) == {'s': '周 杰伦', 'type': '1', 'limit': '50', 'offset': '50'},
           f'search is a form POST with s/type/limit/offset ({req["url"]}, {req["form"]})')
    m0 = Machine(); out = m0.alloc(ROWS_SIZE)
    expect(_s32(m0.call(PSYMS['ne_parse_rows'], a0=NE_SCOPE_SEARCH, a1=m0.cstr('{"code":200}'), a2=12, a3=out, count=5_000_000)) == 0
           and _s32(m0.call(PSYMS['ne_parse_rows'], a0=NE_SCOPE_SEARCH, a1=m0.cstr('{"code":200,"result":{"songs":[]}}'), a2=36, a3=out, count=5_000_000)) == 1,
           'search requires result.songs and allows an empty song list')

    # search categories: request type, result array, row fields and paging metadata
    pl_payload = {'code': 200, 'result': {'playlists': [
        {'id': 501, 'name': 'Road Trip', 'coverImgUrl': 'http://p1.music.126.net/pl.jpg', 'trackCount': 42, 'creator': {'nickname': 'Alice'}},
        {'id': '502', 'name': 'No Cover', 'picUrl': 'https://p1.music.126.net/pl2.jpg', 'trackCount': 7},
        {'name': 'bad'}], 'hasMore': True}}
    mm = api_m([_body(pl_payload)])
    rr = _s32(mm.call(PSYMS['ne_api_rows'], a0=NE_SCOPE_SEARCH_PLAYLISTS, a1=mm.cstr('周 杰伦'), a2=50, a3=9, count=2_000_000))
    expect(rr == NE_OK and mm.call(PSYMS['ne_api_step'], count=200_000_000) == 1, 'search playlist rows request queues and runs')
    res = api_take(mm)
    expect(res and res['kind'] == K_ROWS and res['code'] == NE_OK and res['more'] == 1 and res['raw_n'] == 3 and res['next_offset'] == 53
           and [x['kind'] for x in res['rows']] == [NE_ROW_PLAYLIST, NE_ROW_PLAYLIST]
           and [x['id'] for x in res['rows']] == ['501', '502'] and res['rows'][0]['title'] == 'Road Trip'
           and res['rows'][0]['sub'] == 'Alice' and res['rows'][1]['sub'] == '7'
           and res['rows'][0]['art'] == 'https://p1.music.126.net/pl.jpg' and res['rows'][1]['art'] == 'https://p1.music.126.net/pl2.jpg'
           and res['rows'][0]['flags'] == 0,
           f'search Playlists parses coverImgUrl, creator/trackCount sub and skips invalid rows ({res})')
    req = mm.site.reqs[0]
    expect(req['url'] == 'https://interface.music.163.com/api/search/get'
           and form_dict(req) == {'s': '周 杰伦', 'type': '1000', 'limit': '50', 'offset': '50'},
           f'search Playlists is a form POST with type 1000 ({req["form"]})')

    album_payload = {'code': 200, 'result': {'albums': [
        {'id': 601, 'name': 'Album A', 'coverImgUrl': 'http://p1.music.126.net/al.jpg', 'artist': {'name': 'Artist A'}},
        {'id': 602, 'name': 'Album B', 'picUrl': 'https://p1.music.126.net/al2.jpg', 'artists': [{'name': 'Artist B'}]},
        {'name': 'bad'}], 'more': True}}
    mm = api_m([_body(album_payload)])
    rr = _s32(mm.call(PSYMS['ne_api_rows'], a0=NE_SCOPE_SEARCH_ALBUMS, a1=mm.cstr('周 杰伦'), a2=0, a3=9, count=2_000_000))
    expect(rr == NE_OK and mm.call(PSYMS['ne_api_step'], count=200_000_000) == 1, 'search album rows request queues and runs')
    res = api_take(mm)
    expect(res and res['kind'] == K_ROWS and res['code'] == NE_OK and res['more'] == 1 and res['raw_n'] == 3 and res['next_offset'] == 3
           and [x['kind'] for x in res['rows']] == [NE_ROW_ALBUM, NE_ROW_ALBUM]
           and [x['id'] for x in res['rows']] == ['601', '602'] and [x['title'] for x in res['rows']] == ['Album A', 'Album B']
           and [x['sub'] for x in res['rows']] == ['Artist A', 'Artist B']
           and res['rows'][0]['art'] == 'https://p1.music.126.net/al.jpg' and res['rows'][1]['art'] == 'https://p1.music.126.net/al2.jpg',
           f'search Albums parses coverImgUrl/picUrl, artist and paging metadata ({res})')
    req = mm.site.reqs[0]
    expect(form_dict(req) == {'s': '周 杰伦', 'type': '10', 'limit': '50', 'offset': '0'},
           f'search Albums is a form POST with type 10 ({req["form"]})')

    artist_payload = {'code': 200, 'result': {'artists': [
        {'id': 701, 'name': 'Artist A', 'alias': ['Alias A', 'AA'], 'img1v1Url': 'http://p2.music.126.net/ar.jpg'},
        {'id': 702, 'name': 'Artist B', 'picUrl': 'https://p1.music.126.net/ar2.jpg'},
        {'name': 'bad'}], 'hasMore': False}}
    mm = api_m([_body(artist_payload)])
    rr = _s32(mm.call(PSYMS['ne_api_rows'], a0=NE_SCOPE_SEARCH_ARTISTS, a1=mm.cstr('周 杰伦'), a2=0, a3=9, count=2_000_000))
    expect(rr == NE_OK and mm.call(PSYMS['ne_api_step'], count=200_000_000) == 1, 'search artist rows request queues and runs')
    res = api_take(mm)
    expect(res and res['kind'] == K_ROWS and res['code'] == NE_OK and res['more'] == 0 and res['raw_n'] == 3 and res['next_offset'] == 3
           and [x['kind'] for x in res['rows']] == [NE_ROW_ARTIST, NE_ROW_ARTIST]
           and [x['id'] for x in res['rows']] == ['701', '702'] and [x['title'] for x in res['rows']] == ['Artist A', 'Artist B']
           and res['rows'][0]['sub'] == 'Alias A, AA' and res['rows'][1]['sub'] == ''
           and res['rows'][0]['art'] == 'https://p2.music.126.net/ar.jpg' and res['rows'][1]['art'] == 'https://p1.music.126.net/ar2.jpg',
           f'search Artists parses alias, artwork and paging metadata ({res})')
    req = mm.site.reqs[0]
    expect(form_dict(req) == {'s': '周 杰伦', 'type': '100', 'limit': '50', 'offset': '0'},
           f'search Artists is a form POST with type 100 ({req["form"]})')

    for scope, key in ((NE_SCOPE_SEARCH, 'songs'), (NE_SCOPE_SEARCH_PLAYLISTS, 'playlists'),
                       (NE_SCOPE_SEARCH_ALBUMS, 'albums'), (NE_SCOPE_SEARCH_ARTISTS, 'artists')):
        p = Machine(); out = p.alloc(ROWS_SIZE)
        missing, empty = '{"code":200}', '{"code":200,"result":{"%s":[]}}' % key
        expect(_s32(p.call(PSYMS['ne_parse_rows'], a0=scope, a1=p.cstr(missing), a2=len(missing), a3=out, count=5_000_000)) == 0
               and _s32(p.call(PSYMS['ne_parse_rows'], a0=scope, a1=p.cstr(empty), a2=len(empty), a3=out, count=5_000_000)) == 1,
               f'search scope {scope} requires result.{key} and allows an empty list')

    def route(req):
        if req['url'].endswith('/api/search/get'):
            form = form_dict(req)
            off = int(form.get('offset', '0'))
            rows = [dict(songs[0] if i == 0 else songs[1], id=8801 + off + i, name=f'{form.get("s")} {i}') for i in range(2)]
            return _body({'code': 200, 'result': {'songs': rows, 'hasMore': False}})
        return _page_route()(req)

    m = _open_logged(route)
    m.traps[PSYMS['keyboard_open']] = 'kb'; m.handlers[PSYMS['keyboard_open']] = 'kb_trap'; m.trap_log = []
    roots = paint_text(m)
    expect(all(x in roots for x in ('Artists', 'Search', 'Podcasts'))
           and roots.index('Artists') < roots.index('Search') < roots.index('Podcasts')
           and 'btn_search' not in m.widgets,
           f'the logged-in root has Search between Artists and Podcasts and no navbar Search button ({roots})')
    page_tap(m, text_y(m, 'Search'))
    kb = m.trap_log[-1] if m.trap_log else ()
    expect(len(kb) == 5 and m.read_cstr(kb[1]) == 'Search' and m.read_cstr(kb[2]) == 'Search' and kb[3] == 0 and kb[4] != 0,
           f'the Root Search row opens keyboard_open(Search, Search, empty, done, cancel=0) ({kb})')
    done_fn = kb[4]
    m.trap_log = []
    reqs_before_done = len(m.site.reqs)
    m.call(done_fn, a0=m.cstr('周杰伦'), count=80_000_000)
    expect(m.wtext.get(m.widgets['label_title']) == '周杰伦' and m.wtext.get(m.widgets['nemusic_title']) == '周杰伦'
           and m.wtext.get(m.widgets['label_status']) == 'Loading…' and len(m.site.reqs) == reqs_before_done
           and shows(m, 'ne_sfield') and m.wtext.get(m.widgets['ne_sfield_text']) == '周杰伦'
           and shows(m, 'ne_sfield_text') and not shows(m, 'ne_sfield_hint') and shows(m, 'ne_sfield_clear')
           and not shows(m, 'btn_more') and not shows(m, 'label_title')
           and m.props.get((m.widgets['btn_backtoplayer'], 'style:normal:icon')) == 'ah_nav_np',
           'the keyboard callback opens the search results level: the field sits in the navbar between Back and the standalone Now Playing disc, the title and ... hide, and the inner clear shows')
    sx, sy, sw, sh = next(r for t, r in page_paint(m)[0] if t == 'Songs' and r[3] == 26)
    page_tap(m, sy + sh // 2, x=sx + sw // 2)
    expect(m.call(PSYMS['ne_api_step'], count=200_000_000) == 1, 'the search request runs')
    page_tick(m)
    texts = paint_text(m)
    req = m.site.reqs[-1]
    expect('周杰伦 0' in texts and 'Second Hit' not in texts and '周杰伦 1' in texts
           and form_dict(req) == {'s': '周杰伦', 'type': '1', 'limit': '50', 'offset': '0'}
           and m.props.get((m.widgets['ne_play'], 'visible')) == 1 and m.props.get((m.widgets['ne_shuffle'], 'visible')) == 1,
           f'the search results paint track rows, Play/Shuffle and request s/type/limit/offset ({texts}, {req["form"]})')
    files = _list_files(m)
    expect(len(files) == 1 and 'id=search-' in _list_cache_info(m, files[0])['key']
           and '周杰伦 0'.encode() in _list_cache_info(m, files[0])['raw'],
           f'the search result is saved under a hashed search cache key ({files})')
    m.traps[PSYMS['ne_play_start']] = 'play'; m.handlers[PSYMS['ne_play_start']] = 'play_trap'; m.trap_log = []
    page_tap(m, text_y(m, '周杰伦 0'), x=300)
    expect(m.props.get((m.widgets['rm_card'], 'visible')) == 1
           and [m.wtext.get(m.widgets[f'rm_label{i}']) for i in range(2)] == ['Play Now', 'Like'],
           'a search result row opens Play Now / Like in its sheet')
    page_click(m, 'rm_item0')
    expect(m.trap_log and m.trap_log[0][2:] == (2, 0, 0), 'Play Now starts the search result through ne_play_start')
    m.trap_log = []
    page_tap(m, text_y(m, '周杰伦 1'))
    expect(m.trap_log and m.trap_log[0][2:] == (2, 1, 0), 'tapping a search result starts playback at that row')
    page_click(m, 'btn_return')
    expect('Cached Songs' in paint_text(m) and not shows(m, 'ne_sfield') and shows(m, 'btn_more')
           and m.props.get((m.widgets['btn_backtoplayer'], 'style:normal:icon')) == 'ah_nav_play',
           'Back returns from search results to the root and restores ... and the capsule Now Playing')
    m.trap_log = []
    page_tap(m, text_y(m, 'Search'))
    kb2 = m.trap_log[-1] if m.trap_log else ()
    expect(len(kb2) == 5 and kb2[3] != 0 and _utf8(m, kb2[3]) == '周杰伦',
           f'reopening Search pre-fills the last query ({_utf8(m, kb2[3]) if len(kb2) == 5 and kb2[3] else None})')

    # search categories: chips, per-type requests, row navigation, cache keys, play pills and popup actions
    def cat_route(state):
        base = _page_route(state)
        def ans(req):
            form = form_dict(req)
            if req['url'].endswith('/api/search/get'):
                q, typ, off = form.get('s'), form.get('type'), int(form.get('offset', '0'))
                state.setdefault('search_calls', []).append((q, typ, off))
                fail = state.get('search_fail')
                if fail and fail.get('type') == typ and fail.get('offset', 0) == off and (fail.get('once') is None or fail.get('once', 0) > 0):
                    if fail.get('once'):
                        fail['once'] -= 1
                    return {'rc': 0, 'code': 500, 'body': b''}
                if typ == '1':
                    rows = [dict(songs[0] if i == 0 else songs[1], id=8801 + off + i, name=f'{q} Song {off + i}') for i in range(2)]
                    return _body({'code': 200, 'result': {'songs': rows, 'hasMore': False}})
                if typ == '1000':
                    if state.get('more_playlists'):
                        if off == 0:
                            rows = [{'id': 501, 'name': 'Playlist A', 'coverImgUrl': 'https://p1.music.126.net/pa', 'trackCount': 10, 'creator': {'nickname': 'Alice'}},
                                    {'id': 502, 'name': 'Playlist B', 'picUrl': 'https://p1.music.126.net/pb', 'trackCount': 7, 'creator': {'nickname': 'Bob'}}]
                            return _body({'code': 200, 'result': {'playlists': rows, 'hasMore': True}})
                        rows = [{'id': 502, 'name': 'Playlist B', 'picUrl': 'https://p1.music.126.net/pb', 'trackCount': 7, 'creator': {'nickname': 'Bob'}},
                                {'id': 503, 'name': 'Playlist C', 'coverImgUrl': 'https://p1.music.126.net/pc', 'trackCount': 3, 'creator': {'nickname': 'Cara'}}]
                        return _body({'code': 200, 'result': {'playlists': rows, 'hasMore': False}})
                    rows = [{'id': 501, 'name': 'Playlist A', 'coverImgUrl': 'https://p1.music.126.net/pa', 'trackCount': 10, 'creator': {'nickname': 'Alice'}},
                            {'id': 502, 'name': 'Playlist B', 'picUrl': 'https://p1.music.126.net/pb', 'trackCount': 7, 'creator': {'nickname': 'Bob'}}]
                    return _body({'code': 200, 'result': {'playlists': rows, 'hasMore': False}})
                if typ == '10':
                    rows = [{'id': 601, 'name': 'Album A', 'coverImgUrl': 'https://p1.music.126.net/aa', 'artist': {'name': 'Artist A'}},
                            {'id': 602, 'name': 'Album B', 'picUrl': 'https://p1.music.126.net/ab', 'artists': [{'name': 'Artist B'}]}]
                    return _body({'code': 200, 'result': {'albums': rows, 'hasMore': False}})
                if typ == '100':
                    if state.get('empty_artists'):
                        return _body({'code': 200, 'result': {'artists': [], 'hasMore': False}})
                    rows = [{'id': 701, 'name': 'Artist A', 'alias': ['Alias A'], 'img1v1Url': 'https://p2.music.126.net/ar1'},
                            {'id': 702, 'name': 'Artist B', 'picUrl': 'https://p1.music.126.net/ar2'}]
                    return _body({'code': 200, 'result': {'artists': rows, 'hasMore': False}})
            return base(req)
        return ans

    def chip_rect(m, label, off=0):
        texts, _, _, _ = page_paint(m, off)
        for t, (x, y, w, h) in texts:
            if t == label and h == 26:
                return x, y, w, h
        raise AssertionError(f'no search chip {label!r}: {[(t, r) for t, r in texts if r[3] == 26]}')

    def tap_chip(m, label, off=0):
        x, y, w, h = chip_rect(m, label, off)
        page_tap(m, y + h // 2, x=x + w // 2, off=off)

    def selected_chip(m, label, off=0):
        texts, styles, _, _ = page_paint(m, off)
        return any(t == label and r[3] == 26 and s == 'label_search_chip_on' for (t, r), s in zip(texts, styles))

    def open_query(m, query='Jay', cat=None):
        m.traps[PSYMS['keyboard_open']] = 'kb'; m.handlers[PSYMS['keyboard_open']] = 'kb_trap'
        m.traps[PSYMS['keyboard_set_categories']] = 'cats'; m.handlers[PSYMS['keyboard_set_categories']] = 'cats_trap'
        m.trap_log = []
        page_tap(m, text_y(m, 'Search'))
        kb = next(t for t in m.trap_log if t[0] == 'kb')
        cats = next(t for t in m.trap_log if t[0] == 'cats')
        if cat is not None: m.call(cats[2], a0=cat, count=20_000_000)
        m.call(kb[4], a0=m.cstr(query), count=80_000_000)
        return kb, cats

    # the search keyboard carries the category chips before any query: default Artists, selectable first
    state = {}
    ms = _open_logged(cat_route(state))
    open_query(ms, 'Jay', cat=3)
    expect(ms.call(PSYMS['ne_api_step'], count=200_000_000) == 1, 'the pre-selected Playlists search request runs')
    page_tick(ms)
    expect(state['search_calls'] == [('Jay', '1000', 0)] and 'Playlist A' in paint_text(ms) and selected_chip(ms, 'Playlists'),
           f'a category chosen on the search keyboard before Search is used for the first search ({state["search_calls"]})')

    state = {}
    m = _open_logged(cat_route(state))
    _, cats = open_query(m)
    expect(cats[1] == 0 and cats[2] != 0
           and m.props.get((m.widgets['label_status'], 'visible')) == 1 and m.wtext.get(m.widgets['label_status']) == 'Loading…'
           and m.props.get((m.widgets['ne_spin'], 'visible')) == 1,
           'the search keyboard receives the default Artists category before the first search')
    names = ('Artists', 'Albums', 'Songs', 'Playlists')
    rects = {n: chip_rect(m, n) for n in names}
    expect(all(rects[n][3] == 26 for n in names) and len({rects[n][1] for n in names}) == 1
           and rects['Artists'][1] == 0 and rects['Artists'][0] == 12
           and [rects[n][0] for n in names] == sorted(rects[n][0] for n in names)
           and all(rects[names[i + 1]][0] - (rects[names[i]][0] + rects[names[i]][2]) == 6 for i in range(3))
           and all(rects[n][2] == len(n) * 8 + 24 for n in names)
           and selected_chip(m, 'Artists') and not any(selected_chip(m, n) for n in names if n != 'Artists'),
           f'the search results paint m1plus Search-style content-width pills in one row in Artists/Albums/Songs/Playlists order with Artists selected ({rects})')
    base_reqs = len(m.site.reqs)
    tap_chip(m, 'Playlists')
    expect(m.wtext.get(m.widgets['label_status']) == 'Loading…' and int(m.props.get((m.widgets['ne_spin'], 'visible'))) == 1
           and len(m.site.reqs) == base_reqs,
           'switching category clears the old rows, drops the queued search and shows Loading')
    expect(m.call(PSYMS['ne_api_step'], count=200_000_000) == 1, 'the Playlists search request runs')
    page_tick(m)
    texts = paint_text(m)
    expect(state['search_calls'][0] == ('Jay', '1000', 0) and 'Playlist A' in texts and 'Alice' in texts and 'Playlist B' in texts
           and selected_chip(m, 'Playlists') and not selected_chip(m, 'Songs')
           and m.props.get((m.widgets['ne_play'], 'visible')) == 0 and m.props.get((m.widgets['ne_shuffle'], 'visible')) == 0,
           f'Playlists requests type 1000, paints playlist rows, selects its chip and hides Play/Shuffle ({texts}, {state["search_calls"]})')
    expect(not shows(m, 'btn_more') and m.props.get((m.widgets['rp_card'], 'visible')) == 0
           and shows(m, 'ne_sfield') and m.wtext.get(m.widgets['ne_sfield_text']) == 'Jay',
           'the search results hide the ... button and show the query field in the navbar between Back and Now Playing')
    page_tap(m, text_y(m, 'Playlist A'))
    expect(m.wtext.get(m.widgets['label_title']) == 'Playlist A' and m.wtext.get(m.widgets['label_status']) == 'Loading…'
           and shows(m, 'btn_more') and not shows(m, 'ne_sfield')
           and m.props.get((m.widgets['btn_backtoplayer'], 'style:normal:icon')) == 'ah_nav_play',
           'tapping a Playlists result opens its playlist tracks page with ... and the capsule Now Playing restored')
    expect(m.call(PSYMS['ne_api_step'], count=200_000_000) == 1, 'the playlist tracks request runs')
    page_tick(m)
    expect('Song A' in paint_text(m), 'the playlist tracks page paints its songs')
    reqs = len(m.site.reqs)
    calls = len(state['search_calls'])
    page_click(m, 'btn_return')
    texts = paint_text(m)
    expect(m.wtext.get(m.widgets['label_title']) == 'Jay' and 'Playlist A' in texts and selected_chip(m, 'Playlists')
           and len(m.site.reqs) == reqs and len(state['search_calls']) == calls
           and m.props.get((m.widgets['ne_play'], 'visible')) == 0
           and shows(m, 'ne_sfield') and m.wtext.get(m.widgets['ne_sfield_text']) == 'Jay' and not shows(m, 'btn_more'),
           f'Back restores the Playlists search category from cache with no new request and the navbar search field ({texts}, title={m.wtext.get(m.widgets["label_title"])!r}, reqs={len(m.site.reqs)}/{reqs})')

    tap_chip(m, 'Albums')
    expect(m.call(PSYMS['ne_api_step'], count=200_000_000) == 1, 'the Albums search request runs')
    page_tick(m)
    expect('Album A' in paint_text(m) and 'Artist A' in paint_text(m) and selected_chip(m, 'Albums')
           and m.props.get((m.widgets['ne_play'], 'visible')) == 0,
           'Albums requests type 10 and paints album rows without Play/Shuffle')
    page_tap(m, text_y(m, 'Album A'))
    expect(m.wtext.get(m.widgets['label_title']) == 'Album A' and m.wtext.get(m.widgets['label_status']) == 'Loading…',
           'tapping an Albums result opens its album tracks page')
    expect(m.call(PSYMS['ne_api_step'], count=200_000_000) == 1 and m.site.reqs[-1]['url'].endswith('/api/v1/album/601'),
           'the album tracks request uses the result id')
    page_tick(m)
    page_click(m, 'btn_return')
    expect('Album A' in paint_text(m) and selected_chip(m, 'Albums'), 'Back restores the Albums search category')

    tap_chip(m, 'Artists')
    expect(m.call(PSYMS['ne_api_step'], count=200_000_000) == 1, 'the Artists search request runs')
    page_tick(m)
    expect('Artist A' in paint_text(m) and 'Artist B' in paint_text(m) and selected_chip(m, 'Artists')
           and m.props.get((m.widgets['ne_play'], 'visible')) == 0,
           'Artists requests type 100 and paints artist rows without Play/Shuffle')
    page_tap(m, text_y(m, 'Artist A'))
    expect(m.wtext.get(m.widgets['label_title']) == 'Artist A' and all(x in paint_text(m) for x in ('Hot Songs', 'Albums')),
           'tapping an Artists result opens the existing Artist L1 page')
    page_click(m, 'btn_return')
    expect('Artist A' in paint_text(m) and selected_chip(m, 'Artists'), 'Back restores the Artists search category')

    tap_chip(m, 'Songs')
    expect(m.call(PSYMS['ne_api_step'], count=200_000_000) == 1, 'the Songs search request runs')
    page_tick(m)
    rx, ry, rw, rh = chip_rect(m, 'Songs')
    expect(selected_chip(m, 'Songs') and m.props.get((m.widgets['ne_play'], 'visible')) == 1
           and m.props.get((m.widgets['ne_shuffle'], 'visible')) == 1 and 'Jay Song 0' in paint_text(m)
           and ry == 0 and m.props.get((m.widgets['ne_play'], 'y')) == 42
           and m.props.get((m.widgets['ne_shuffle'], 'y')) == 42
           and text_y(m, 'Jay Song 0') > m.props.get((m.widgets['ne_play'], 'y')) + 40,
           'Songs keeps its Play/Shuffle pills below the chip row and above the results')
    keys = [_list_cache_info(m, p)['key'] for p in _list_files(m) if 'id=search-' in _list_cache_info(m, p)['key']]
    expect(len(keys) == 4 and all(';uid=' not in k for k in keys)
           and sorted(k.split('id=')[1].split(';')[0].rsplit('-', 1)[0] for k in keys) == sorted(f'search-{n.lower()}' for n in names),
           f'each search category saves a distinct public cache key ({keys})')
    calls_before = len(state['search_calls'])
    reqs = len(m.site.reqs)
    tap_chip(m, 'Playlists')
    expect('Playlist A' in paint_text(m) and len(state['search_calls']) == calls_before and len(m.site.reqs) == reqs
           and m.props.get((m.widgets['label_status'], 'visible')) == 0,
           'revisiting a fresh search category restores its cache without a request')
    expect([c for c in state['search_calls'] if c[1] == '1'][-1][2] == 0 and [c for c in state['search_calls'] if c[1] == '1000'][-1][2] == 0,
           f'the per-category requests use offset 0 ({state["search_calls"]})')
    off = 160
    ptexts, _, _, pfills = page_paint(m, off)
    expect(chip_rect(m, 'Artists', off)[1] == 0 and selected_chip(m, 'Playlists', off)
           and chip_rect(m, 'Playlists', off)[1] == chip_rect(m, 'Artists', off)[1]
           and shows(m, 'ne_sfield') and m.wtext.get(m.widgets['ne_sfield_text']) == 'Jay' and shows(m, 'ne_sfield_clear')
           and any(f[0] == 0xffeae5e5 for f in pfills) and any(f[0] == 0xff1e1c1c for f in pfills),
           f'the top-navbar search field (with its query and inner clear) and the category pills stay fixed above the scrolled list ({ptexts})')
    calls_before = len(state['search_calls'])
    reqs = len(m.site.reqs)
    tap_chip(m, 'Songs', off=off)
    expect(selected_chip(m, 'Songs', off) and 'Jay Song 1' in paint_text(m, off)
           and len(state['search_calls']) == calls_before and len(m.site.reqs) == reqs,
           f'a fixed category chip switches to the cached Songs category while scrolled ({chip_rect(m, "Songs", off)}, {paint_text(m, off)})')
    m.trap_log = []
    page_field_tap(m)
    kb_box = next(t for t in m.trap_log if t[0] == 'kb')
    expect(kb_box[3] != 0 and _utf8(m, kb_box[3]) == 'Jay',
           'tapping the fixed search field opens the keyboard with the current query')
    calls_before = len(state['search_calls'])
    reqs = len(m.site.reqs)
    m.trap_log = []
    page_click(m, 'ne_sfield_clear')
    kb_clear = next(t for t in m.trap_log if t[0] == 'kb')
    expect(kb_clear[3] == 0 and chip_rect(m, 'Songs', off)[1] == 0
           and m.wtext.get(m.widgets['ne_sfield_text']) == '' and shows(m, 'ne_sfield_hint')
           and not shows(m, 'ne_sfield_clear') and shows(m, 'ne_sfield')
           and 'Jay Song 0' not in paint_text(m, off)
           and len(state['search_calls']) == calls_before and len(m.site.reqs) == reqs,
           'the inner clear disc empties the search field, hides itself, keeps the fixed categories, and opens the empty keyboard without a request')
    m.call(kb_clear[4], a0=m.cstr('New'), count=80_000_000)
    expect(m.call(PSYMS['ne_api_step'], count=200_000_000) == 1, 'the new query request runs')
    page_tick(m)
    expect(state['search_calls'][-1] == ('New', '1', 0) and 'New Song 1' in paint_text(m, off)
           and selected_chip(m, 'Songs', off) and m.wtext.get(m.widgets['label_title']) == 'New'
           and m.wtext.get(m.widgets['ne_sfield_text']) == 'New' and shows(m, 'ne_sfield_clear'),
           f'the cleared search field accepts a new query in the same search category ({state["search_calls"][-1]}, {paint_text(m, off)}, {m.wtext.get(m.widgets["ne_sfield_text"])!r}, {shows(m, "ne_sfield_clear")}, {m.wtext.get(m.widgets["label_title"])!r})')

    # per-category paging appends and skips duplicate rows
    state = {'more_playlists': True}
    mp = _open_logged(cat_route(state))
    open_query(mp)
    tap_chip(mp, 'Playlists')
    expect(mp.call(PSYMS['ne_api_step'], count=200_000_000) == 1, 'paged Playlists page 0 runs')
    page_tick(mp)
    expect(any(c == ('Jay', '1000', 0) for c in state['search_calls'])
           and mp.call(PSYMS['ne_api_step'], count=200_000_000) == 1, 'the short Playlists page 0 queues page 1')
    page_tick(mp)
    texts = paint_text(mp)
    expect('Playlist A' in texts and 'Playlist B' in texts and 'Playlist C' in texts
           and state['search_calls'].count(('Jay', '1000', 0)) == 1 and ('Jay', '1000', 2) in state['search_calls']
           and texts.count('Playlist B') == 1,
           f'Playlists paging requests the next offset with type 1000 and appends deduplicated rows ({state["search_calls"]}, {texts})')

    # category errors show the mapped status and retry the same type/offset
    state = {'search_fail': {'type': '10', 'offset': 0, 'once': 1}}
    me = _open_logged(cat_route(state))
    open_query(me)
    tap_chip(me, 'Albums')
    me.call(PSYMS['ne_api_step'], count=200_000_000); page_tick(me)
    expect(me.wtext.get(me.widgets['label_status']) == "Can't connect" and selected_chip(me, 'Albums')
           and me.props.get((me.widgets['ne_play'], 'visible')) == 0,
           'a failed Albums search shows the mapped error and keeps its category selected')
    page_click(me, 'label_status')
    expect(me.wtext.get(me.widgets['label_status']) == 'Loading…' and me.props.get((me.widgets['ne_spin'], 'visible')) == 1,
           'tapping the category error retries it')
    me.call(PSYMS['ne_api_step'], count=200_000_000); page_tick(me)
    expect('Album A' in paint_text(me) and state['search_calls'].count(('Jay', '10', 0)) == 2,
           f'the retried category request repeats type 10 offset 0 ({state["search_calls"]}, {paint_text(me)}, status={me.wtext.get(me.widgets["label_status"])!r})')

    # empty category shows No Results while keeping the chips
    state = {'empty_artists': True}
    ma = _open_logged(cat_route(state))
    open_query(ma)
    ma.call(PSYMS['ne_api_step'], count=200_000_000); page_tick(ma)
    expect(ma.wtext.get(ma.widgets['label_status']) == 'No Results' and all(chip_rect(ma, n) for n in names)
           and selected_chip(ma, 'Artists') and ma.props.get((ma.widgets['ne_play'], 'visible')) == 0,
           'the default Artists search shows No Results and keeps the category chips')

    # long localized category labels stay in one horizontally scrolling row, as m1plus Search
    mw = page_m(cat_route({}), logged=True)
    font = Ttf(os.path.join(WORK, 'rootfs/release/assets/default/raw/fonts/default.ttf'))
    mw.strings['Playlists'] = 'Long Playlist Category Name'
    mw.measure_w = lambda w, t: StbText(font, 16).layout(t)[1] if w in (
        mw.widgets['label_search_chip'], mw.widgets['label_search_chip_on']) else len(t) * 8
    expect(page_open(mw) == 0 and mw.call(PSYMS['ne_api_step'], count=200_000_000) == 1, 'the long-chip page opens')
    page_tick(mw); _drain_likes(mw)
    open_query(mw)
    ptexts, styles, _, _ = page_paint(mw)
    long_rect = next(r for t, r in ptexts if t == 'Long Playlist Category Name')
    expect(all(r[1] == 0 and r[3] == 26 for t, r in ptexts if t in names or t == 'Long Playlist Category Name')
           and long_rect[0] > 200 and selected_chip(mw, 'Artists'),
           f'long category labels keep the m1plus pill row single-height and overflow to the right ({long_rect})')
    # drag the chip row left: the row scrolls and the long Playlists chip becomes visible
    def touch(evt, x, y):
        mw.setword(mw.sv + O['SC_YOFF'], 0); mw.setword(mw.view + 4, 0)
        e = mw.alloc(0x30); mw.u.mem_write(e, bytes(0x30)); mw.setword(e, O[evt]); mw.setword(e + 8, 1000)
        mw.setword(e + 0x18, x); mw.setword(e + 0x1c, y)
        fn, ctx = mw.bound[(mw.view, O[evt])]
        mw.call(fn, a0=ctx, a1=e, count=80_000_000)
    touch('EVT_POINTER_DOWN', 280, 13)
    touch('EVT_POINTER_MOVE', 80, 13)
    touch('EVT_POINTER_UP', 80, 13)
    ptexts, styles, _, _ = page_paint(mw)
    moved = next(r for t, r in ptexts if t == 'Long Playlist Category Name')
    expect(moved[0] < long_rect[0] - 100 and moved[1] == 0 and selected_chip(mw, 'Artists')
           and styles[[t for t, _ in ptexts].index('Long Playlist Category Name')] == 'label_search_chip',
           f'dragging the chip row left scrolls the long chip into view ({moved})')


NE_AUDIO_DIR = '/mnt/mmc/.m1plus/ne-audio'
NE_AUDIO_INDEX = NE_AUDIO_DIR + '/index'
NE_ART_DIR = '/mnt/mmc/.m1plus/ne-art'
NE_CACHE_ART_DIR = '/mnt/mmc/.m1plus/ne-cache-art'
NE_CACHE_SET = '/mnt/data/m1plus/netease-cache'
NE_DL_DIR = '/mnt/mmc/.m1plus/ne-dl'
NE_DL_INDEX = NE_DL_DIR + '/index'
NE_DL_QUEUED, NE_DL_ACTIVE, NE_DL_PAUSED, NE_DL_FAILED = 1, 2, 3, 4
ENT_SIZE = 876


def _cache_ent(m, song_id, title='Song', sub='Artist', album='Album', art='https://p1.music.126.net/a', level='lossless', type_='flac', size=1000, dur=1000, plays=0):
    b = m.alloc(ENT_SIZE); data = bytearray(ENT_SIZE)
    for off, cap, s in ((0, 32, song_id), (32, 128, title), (160, 128, sub), (288, 128, album), (416, 256, art),
                        (736, 16, level), (752, 8, type_)):
        raw = s.encode()[:cap - 1]; data[off:off + len(raw)] = raw
    struct.pack_into('<IIIII', data, 856, size, dur, 0, 0, plays)
    m.u.mem_write(b, bytes(data))
    return b


def _cache_ent_read(m, addr):
    data = bytes(m.u.mem_read(addr, ENT_SIZE))
    out = lambda off, cap: data[off:off + cap].split(b'\0')[0].decode('utf-8', 'replace')
    size, dur, last, saved, plays = struct.unpack_from('<IIIII', data, 856)
    return {'song_id': out(0, 32), 'title': out(32, 128), 'sub': out(160, 128), 'album': out(288, 128), 'art': out(416, 256),
            'file': out(672, 64), 'level': out(736, 16), 'type': out(752, 8), 'path': out(760, 96),
            'size': size, 'dur': dur, 'last': last, 'saved': saved, 'plays': plays}


def _cache_index(m, entries, next_seq=100, version='M1NA2'):
    lines = [f'{version} {next_seq}\n']
    for e in entries:
        fields = [e.get('last', 1), e.get('saved', 1), e.get('size', 1000), e.get('dur', 1000),
                  e['id'], e.get('title', 'Song'), e.get('sub', 'Artist'), e.get('album', 'Album'),
                  e.get('art', 'https://p1.music.126.net/a'), e.get('level', 'lossless'), e.get('type', 'flac')]
        if version != 'M1NA1': fields.append(e.get('plays', 0))
        lines.append('\t'.join(str(x) for x in fields) + '\n')
        path = f"{NE_AUDIO_DIR}/{e['id']}.{e.get('type', 'flac')}"
        if path in m.fs:
            m.db[path] = [0, 0, e.get('size', 1000)]
    m.fs[NE_AUDIO_INDEX] = ''.join(lines).encode()
    m.present.add(NE_AUDIO_INDEX)


def _cache_file(m, song_id, typ='flac', data=b'x', present=True):
    path = f'{NE_AUDIO_DIR}/{song_id}.{typ}'
    m.fs[path] = data
    if present: m.present.add(path)
    return path


def _cache_fill(m, total, start_id, last=20, saved=1):
    """Index entries and files summing to total, each at most NE_AUDIO_FILE_MAX (the 8 GiB cache uses many files)."""
    entries = []
    i = start_id
    while total > 0:
        sz = min(total, 512 << 20)
        sid = str(i)
        entries.append({'id': sid, 'title': f'Filler {i}', 'size': sz, 'last': last + len(entries), 'saved': saved})
        _cache_file(m, sid)
        total -= sz
        i += 1
    return entries


def _cache_protect_ids(m, ids):
    arr = m.alloc(4 * len(ids))
    for i, sid in enumerate(ids):
        m.setword(arr + 4 * i, m.cstr(sid))
    return _s32(m.call(PSYMS['ne_cache_protect_set'], a0=0, a1=arr, a2=len(ids), count=1_000_000))


def _cache_cover_path(m, url):
    h = m.call(PSYMS['ne_cover_hash'], a0=m.cstr(url), count=2_000_000)
    return f'{NE_CACHE_ART_DIR}/{h:08x}.jpg'


def _add_cache_cover(m, url, side=40):
    p = _cache_cover_path(m, url)
    if p not in m.present:
        m.present.add(p)
        m.fs[p] = b'\xff\xd8\xff\xe0' + b'c' * 16
        m.images['file://' + p] = (side, side, bytes((80, 130, 180, 255)) * (side * side))
    return p


def _ne_cache_m(answers=None, cls=Machine):
    m = cls()
    m.wall = 1800000000
    m.present.add(CA)
    m.fs['/dev/urandom'] = bytes(range(128))
    m.site = ApiSite(m, answers if answers is not None else [{'rc': 0, 'code': 200, 'body': b'x' * 32, 'ctype': 'audio/flac'}])
    m.curl_site = m.site
    return m


def _cache_adopt(m, meta, url, data=b'fLaC' + b'a' * 40, gen=7):
    part, done_path = _stream_paths(url, gen)
    _stream_put(m, part, data)
    _stream_put(m, done_path, b'done')
    done = _stream_done(m, url, gen, len(data))
    return _adopt_stream(m, meta, url, done, part, done_path)


def _cache_play_route(state):
    state = state if state is not None else {}
    def ans(req):
        url = req['url']
        if url.startswith('https://m7.') or url.startswith('https://cdn.'):
            state['cdn'] = state.get('cdn', 0) + 1
            if state.get('cdn_fail'):
                return {'rc': 0, 'code': 500, 'body': b'err'}
            return {'rc': 0, 'code': 200, 'body': state.get('audio', b'fLaC' + b'z' * 48), 'ctype': 'audio/flac'}
        form = form_dict(req)
        if url.endswith('/api/song/enhance/player/url/v1'):
            ids = json.loads(form.get('ids', '[]'))
            extra = {str(x): {'url': f'http://m7.music.126.net/{x}.flac'} for x in ids} if state.get('http_urls') else {}
            if 'audio' in state:
                for x in ids: extra.setdefault(str(x), {})['size'] = len(state['audio'])
            return _url_answer(ids, extra=extra or None)
        return _body({'code': 200})
    return ans


def _call5(m, fn, a0, a1, a2, a3, a4):
    m.setword(STACK + 16, a4)
    return m.call(fn, a0=a0, a1=a1, a2=a2, a3=a3, count=50_000_000)


def cache_tests(ctx):
    """NetEase offline audio cache: mode setting, paths, index, rows, eviction, adoption and Cached Songs page."""
    expect = ctx.expect
    P = pod_pages

    # saved mode and labels
    m = _ne_cache_m()
    expect(s32(m.call(PSYMS['ne_cache_mode'], count=1_000_000)) == 1 and m.read_cstr(m.call(PSYMS['ne_cache_mode_key'], a0=1, count=1_000_000)) == 'While Playing',
           'cache mode defaults to While Playing')
    expect(s32(m.call(PSYMS['ne_cache_set'], a0=2, count=2_000_000)) == -1
           and s32(m.call(PSYMS['ne_cache_set'], a0=1, count=2_000_000)) == 1 and m.fs.get(NE_CACHE_SET) == b'1\n'
           and s32(m.call(PSYMS['ne_cache_set'], a0=0, count=2_000_000)) == 0 and m.fs.get(NE_CACHE_SET) == b'0\n'
           and s32(m.call(PSYMS['ne_cache_set'], a0=3, count=2_000_000)) == -1
           and m.read_cstr(m.call(PSYMS['ne_cache_mode_key'], a0=0, count=1_000_000)) == 'Off'
           and m.read_cstr(m.call(PSYMS['ne_cache_mode_key'], a0=1, count=1_000_000)) == 'While Playing',
           'the two modes save their digits, Before Play is refused and invalid modes are refused')
    m.fs[NE_CACHE_SET] = b'2\n'
    expect(s32(m.call(PSYMS['ne_cache_mode'], count=1_000_000)) == 1
           and m.read_cstr(m.call(PSYMS['ne_cache_mode_key'], a0=1, count=1_000_000)) == 'While Playing',
           'a released Before Play setting (2) reads as While Playing')
    m.fs[NE_CACHE_SET] = b'x'
    expect(s32(m.call(PSYMS['ne_cache_mode'], count=1_000_000)) == 1, 'an invalid setting reads as the default')

    # path validation and owned paths
    m = _ne_cache_m()
    out = m.alloc(128)
    for sid, typ, want in (('1001', 'flac', f'{NE_AUDIO_DIR}/1001.flac'), ('abc-1', 'MP3', f'{NE_AUDIO_DIR}/abc-1.mp3'),
                           ('1002', '../?', f'{NE_AUDIO_DIR}/1002.mp3'), ('x', 'a' * 30, f'{NE_AUDIO_DIR}/x.aaaaaaa')):
        m.u.mem_write(out, bytes(128))
        r = s32(m.call(PSYMS['ne_cache_path_for'], a0=m.cstr(sid), a1=m.cstr(typ), a2=out, a3=128, count=2_000_000))
        expect(r == 1 and m.read_cstr(out) == want, f'cache path {sid}/{typ} is a safe file under ne-audio ({m.read_cstr(out)})')
    for sid, typ in (('../x', 'flac'), ('', 'flac'), ('a/b', 'flac'), ('x' * 40, 'flac')):
        expect(s32(m.call(PSYMS['ne_cache_path_for'], a0=m.cstr(sid), a1=m.cstr(typ), a2=out, a3=128, count=2_000_000)) == 0,
               f'bad song id {sid!r} has no cache path')
    expect(m.call(PSYMS['ne_cache_path_ours'], a0=m.cstr(f'{NE_AUDIO_DIR}/1001.flac'), count=1_000_000) == 1
           and m.call(PSYMS['ne_cache_path_ours'], a0=m.cstr(NE_AUDIO_INDEX), count=1_000_000) == 0
           and m.call(PSYMS['ne_cache_path_ours'], a0=m.cstr('/mnt/mmc/Music/1001.flac'), count=1_000_000) == 0,
           'only direct ne-audio files are cache-owned paths')

    # index lookup, rows order, touch and missing files
    m = _ne_cache_m()
    buf = m.alloc(ENT_SIZE); rows_out = m.alloc(ROWS_SIZE)
    _cache_file(m, '1001', 'flac'); _cache_file(m, '1002', 'mp3')
    _cache_index(m, [{'id': '1001', 'title': 'First', 'sub': 'A', 'size': 1200, 'last': 10, 'saved': 1, 'type': 'flac'},
                     {'id': '1002', 'title': 'Second', 'sub': 'B', 'size': 1500, 'last': 20, 'saved': 2, 'type': 'mp3'}], next_seq=30)
    m.u.mem_write(buf, bytes(ENT_SIZE))
    r = s32(m.call(PSYMS['ne_cache_lookup'], a0=m.cstr('1002'), a1=buf, count=5_000_000))
    e = _cache_ent_read(m, buf)
    expect(r == 1 and e['song_id'] == '1002' and e['title'] == 'Second' and e['size'] == 1500 and e['path'] == f'{NE_AUDIO_DIR}/1002.mp3',
           f'lookup fills the cached entry ({e})')
    rows_out = m.alloc(ROWS_SIZE); m.u.mem_write(rows_out, bytes(ROWS_SIZE))
    n = s32(m.call(PSYMS['ne_cache_rows'], a0=rows_out, count=5_000_000))
    rows = [_row(m, m.word(rows_out) + i * ROW_SIZE) for i in range(n)]
    expect(n == 2 and [x['title'] for x in rows] == ['Second', 'First'] and all(x['kind'] == NE_ROW_SONG for x in rows),
           f'cache rows are song rows ordered most recently used first ({rows})')
    m.call(PSYMS['ne_rows_free'], a0=rows_out, count=1_000_000)
    expect(s32(m.call(PSYMS['ne_cache_touch'], a0=m.cstr('1001'), count=5_000_000)) == 1
           and s32(m.call(PSYMS['ne_cache_lookup'], a0=m.cstr('1001'), a1=buf, count=5_000_000)) == 1
           and _cache_ent_read(m, buf)['last'] >= 30,
           'touch advances the persistent access sequence')
    m.u.mem_write(rows_out, bytes(ROWS_SIZE))
    n = s32(m.call(PSYMS['ne_cache_rows'], a0=rows_out, count=5_000_000))
    rows = [_row(m, m.word(rows_out) + i * ROW_SIZE) for i in range(n)]
    expect(n == 2 and rows[0]['title'] == 'First', 'touched song moves to the front of the cached list')
    m.call(PSYMS['ne_rows_free'], a0=rows_out, count=1_000_000)
    m.fs.pop(f'{NE_AUDIO_DIR}/1002.mp3'); m.present.discard(f'{NE_AUDIO_DIR}/1002.mp3')
    m.u.mem_write(rows_out, bytes(ROWS_SIZE))
    n = s32(m.call(PSYMS['ne_cache_rows'], a0=rows_out, count=5_000_000))
    expect(n == 1 and '1002' not in bytes(m.u.mem_read(m.word(rows_out), ROW_SIZE)).decode('latin-1', 'replace'),
           'a missing cached file is dropped from the list')
    m.call(PSYMS['ne_rows_free'], a0=rows_out, count=1_000_000)
    expect(s32(m.call(PSYMS['ne_cache_remove'], a0=m.cstr('1001'), count=3_000_000)) == 1
           and f'{NE_AUDIO_DIR}/1001.flac' not in m.fs
           and s32(m.call(PSYMS['ne_cache_lookup'], a0=m.cstr('1001'), a1=0, count=3_000_000)) == 0
           and m.call(PSYMS['ne_cache_total'], count=2_000_000) == 0,
           'ne_cache_remove deletes the file, drops the entry and updates the total')

    # lazy LRU touch coalesces index writes; flush is throttled and forced mode writes immediately
    m = _ne_cache_m()
    _cache_file(m, '1001', 'flac', b'fLaC'); _cache_file(m, '1002', 'mp3', b'ID3')
    _cache_index(m, [{'id': '1001', 'title': 'First', 'size': 4, 'last': 1, 'saved': 1, 'type': 'flac'},
                     {'id': '1002', 'title': 'Second', 'size': 3, 'last': 2, 'saved': 2, 'type': 'mp3'}], next_seq=10)
    idx0 = bytes(m.fs[NE_AUDIO_INDEX])
    expect(s32(m.call(PSYMS['ne_cache_touch_lazy'], a0=m.cstr('1001'), count=5_000_000)) == 1
           and m.fs.get(NE_AUDIO_INDEX) == idx0,
           'a lazy touch advances the in-memory LRU without an index write')
    buf = m.alloc(ENT_SIZE)
    expect(s32(m.call(PSYMS['ne_cache_lookup'], a0=m.cstr('1001'), a1=buf, count=5_000_000)) == 1
           and _cache_ent_read(m, buf)['last'] >= 10,
           'the lazy touch is visible in lookup before the flush')
    m.call(PSYMS['ne_cache_flush'], a0=1000, a1=0, count=5_000_000)
    idx1 = bytes(m.fs[NE_AUDIO_INDEX])
    expect(idx1 != idx0 and b'1001' in idx1, 'the first flush saves the lazy touch')
    expect(s32(m.call(PSYMS['ne_cache_touch_lazy'], a0=m.cstr('1002'), count=5_000_000)) == 1, 'second lazy touch is accepted')
    m.call(PSYMS['ne_cache_flush'], a0=3000, a1=0, count=5_000_000)
    expect(m.fs.get(NE_AUDIO_INDEX) == idx1, 'a second flush inside 60 s is throttled')
    m.call(PSYMS['ne_cache_flush'], a0=60999, a1=0, count=5_000_000)
    expect(m.fs.get(NE_AUDIO_INDEX) == idx1, 'the throttle still holds just before 60 s')
    m.call(PSYMS['ne_cache_flush'], a0=61000, a1=0, count=5_000_000)
    idx2 = bytes(m.fs[NE_AUDIO_INDEX])
    expect(idx2 != idx1, 'the next flush after 60 s writes the new LRU')
    expect(s32(m.call(PSYMS['ne_cache_touch_lazy'], a0=m.cstr('1001'), count=5_000_000)) == 1, 'third lazy touch is accepted')
    m.call(PSYMS['ne_cache_flush'], a0=32000, a1=1, count=5_000_000)
    expect(m.fs.get(NE_AUDIO_INDEX) != idx2, 'force flush writes immediately')
    expect(s32(m.call(PSYMS['ne_cache_touch'], a0=m.cstr('1001'), count=5_000_000)) == 1, 'direct touch still saves at once')

    # play counts: lazy playback touch increments count, flush persists M1NA2; old M1NA1 migrates with zero counts
    m = _ne_cache_m()
    _cache_file(m, '1001', 'flac', b'fLaC'); _cache_file(m, '1002', 'mp3', b'ID3')
    _cache_index(m, [{'id': '1001', 'title': 'First', 'plays': 2, 'size': 4, 'last': 1, 'saved': 1, 'type': 'flac'},
                     {'id': '1002', 'title': 'Second', 'size': 3, 'last': 2, 'saved': 2, 'type': 'mp3'}], next_seq=10)
    buf = m.alloc(ENT_SIZE); rows_out = m.alloc(ROWS_SIZE)
    expect(s32(m.call(PSYMS['ne_cache_touch_lazy'], a0=m.cstr('1001'), count=5_000_000)) == 1
           and s32(m.call(PSYMS['ne_cache_lookup'], a0=m.cstr('1001'), a1=buf, count=5_000_000)) == 1
           and _cache_ent_read(m, buf)['plays'] == 3,
           'a lazy playback touch increments play_count in memory')
    m.call(PSYMS['ne_cache_flush'], a0=1000, a1=1, count=5_000_000)
    expect(m.fs.get(NE_AUDIO_INDEX, b'').startswith(b'M1NA2 ') and b'\t3\n' in m.fs.get(NE_AUDIO_INDEX, b''),
           'the flushed M1NA2 index persists play_count')
    m.u.mem_write(rows_out, bytes(ROWS_SIZE))
    n = s32(m.call(PSYMS['ne_cache_rows'], a0=rows_out, count=5_000_000))
    rows = [_row(m, m.word(rows_out) + i * ROW_SIZE) for i in range(n)]
    m.call(PSYMS['ne_rows_free'], a0=rows_out, count=1_000_000)
    expect(n == 2 and {x['id']: x['plays'] for x in rows} == {'1001': 3, '1002': 0},
           f'cache rows carry play counts ({rows})')
    m = _ne_cache_m()
    _cache_file(m, '1001', 'flac', b'fLaC')
    _cache_index(m, [{'id': '1001', 'title': 'Kept', 'sub': 'Artist', 'album': 'Album', 'size': 4, 'last': 7, 'saved': 1}], next_seq=9, version='M1NA1')
    rows_out = m.alloc(ROWS_SIZE); m.u.mem_write(rows_out, bytes(ROWS_SIZE))
    n = s32(m.call(PSYMS['ne_cache_rows'], a0=rows_out, count=5_000_000))
    rows = [_row(m, m.word(rows_out) + i * ROW_SIZE) for i in range(n)]
    buf = m.alloc(ENT_SIZE)
    expect(n == 1 and rows[0]['title'] == 'Kept' and rows[0]['sub'] == 'Artist' and rows[0]['plays'] == 0
           and m.fs.get(NE_AUDIO_INDEX, b'').startswith(b'M1NA2 ') and f'{NE_AUDIO_DIR}/1001.flac' in m.fs
           and s32(m.call(PSYMS['ne_cache_lookup'], a0=m.cstr('1001'), a1=buf, count=5_000_000)) == 1
           and _cache_ent_read(m, buf)['last'] == 7,
           f'old M1NA1 index entries migrate to zero-play M1NA2 ({rows})')
    m.call(PSYMS['ne_rows_free'], a0=rows_out, count=1_000_000)

    # play counts increment once per playback start, including when async prep replaces an active cached song
    m = play_m([_cache_play_route({})])
    _cache_file(m, '1301', 'flac', b'fLaC' + b'1' * 40)
    _cache_index(m, [{'id': '1301', 'title': 'One', 'sub': 'A', 'album': 'B', 'size': 44, 'last': 1, 'saved': 1, 'plays': 5}], next_seq=10)
    rows = _rows_buf(m, _specs([1301]))
    expect(_s32(m.call(PSYMS['ne_play_start'], a0=rows, a1=1, a2=0, a3=0, count=20_000_000)) == 0 and m.played is not None,
           'play count test starts a cached song')
    recs = m.played[0]; m.play(recs, 0); m.play_status = 2
    m.call(PSYMS['ne_play_step'], a0=1000, count=80_000_000)
    buf = m.alloc(ENT_SIZE)
    def plays_out():
        return _cache_ent_read(m, buf)['plays'] if s32(m.call(PSYMS['ne_cache_lookup'], a0=m.cstr('1301'), a1=buf, count=5_000_000)) == 1 else -1
    expect(plays_out() == 6, f'a cached playback start increments play_count once ({plays_out()})')
    rows2 = _rows_buf(m, _specs([1302]))
    expect(_s32(m.call(PSYMS['ne_play_start'], a0=rows2, a1=1, a2=0, a3=0, count=20_000_000)) == 0,
           'a new async uncached prep starts while the cached song still plays')
    m.call(PSYMS['ne_play_step'], a0=1100, count=80_000_000)
    expect(plays_out() == 6, f'the old cached song is not counted again during async prep ({plays_out()})')

    # a failed lazy LRU flush keeps dirty and retries after a short cooldown
    m = _ne_cache_m()
    _cache_file(m, '1001', 'flac', b'fLaC'); _cache_file(m, '1002', 'mp3', b'ID3')
    _cache_index(m, [{'id': '1001', 'title': 'First', 'size': 4, 'last': 1, 'saved': 1, 'type': 'flac'},
                     {'id': '1002', 'title': 'Second', 'size': 3, 'last': 2, 'saved': 2, 'type': 'mp3'}], next_seq=10)
    ifail = bytes(m.fs[NE_AUDIO_INDEX])
    expect(s32(m.call(PSYMS['ne_cache_touch_lazy'], a0=m.cstr('1001'), count=5_000_000)) == 1, 'lazy touch before a failed flush')
    m.fail.add(('write', NE_AUDIO_INDEX + '.tmp'))
    m.call(PSYMS['ne_cache_flush'], a0=1000, a1=0, count=5_000_000)
    expect(m.fs.get(NE_AUDIO_INDEX) == ifail, 'a failed index flush leaves the old index')
    m.fail.discard(('write', NE_AUDIO_INDEX + '.tmp'))
    m.call(PSYMS['ne_cache_flush'], a0=1000, a1=0, count=5_000_000)
    expect(m.fs.get(NE_AUDIO_INDEX) == ifail, 'a failed flush keeps a short retry cooldown')
    m.call(PSYMS['ne_cache_flush'], a0=6000, a1=0, count=5_000_000)
    expect(m.fs.get(NE_AUDIO_INDEX) != ifail, 'the dirty LRU retries and saves after the cooldown')

    # clear removes every cached file and cached cover, leaving a valid empty index
    m = _ne_cache_m([]); mcov = 'https://p1.music.126.net/clear-cover'
    _cache_file(m, '7001', 'flac', b'fLaC'); _cache_file(m, '7002', 'mp3', b'ID3')
    _cache_index(m, [{'id': '7001', 'title': 'One', 'art': mcov, 'size': 4, 'last': 1, 'saved': 1, 'type': 'flac'},
                     {'id': '7002', 'title': 'Two', 'art': mcov, 'size': 3, 'last': 2, 'saved': 2, 'type': 'mp3'}])
    cov = _add_cache_cover(m, mcov)
    rows_out = m.alloc(ROWS_SIZE); m.u.mem_write(rows_out, bytes(ROWS_SIZE))
    n_before = s32(m.call(PSYMS['ne_cache_rows'], a0=rows_out, count=5_000_000))
    m.call(PSYMS['ne_rows_free'], a0=rows_out, count=1_000_000)
    expect(n_before == 2, f'clear test starts with two valid cached rows ({n_before})')
    cleared = s32(m.call(PSYMS['ne_cache_clear'], count=10_000_000))
    total_after = m.call(PSYMS['ne_cache_total'], count=2_000_000)
    expect(cleared == 2
           and f'{NE_AUDIO_DIR}/7001.flac' not in m.fs and f'{NE_AUDIO_DIR}/7002.mp3' not in m.fs and cov not in m.fs
           and m.fs.get(NE_AUDIO_INDEX, b'').startswith(b'M1NA2 ') and total_after == 0,
           f'ne_cache_clear unlinks every audio file and cached cover and saves an empty valid index ({cleared}, {total_after}, {cov in m.fs}, {m.fs.get(NE_AUDIO_INDEX)!r})')
    expect(s32(m.call(PSYMS['ne_cache_clear'], count=5_000_000)) == 0, 'clearing an empty cache reports zero removed')
    m.card_mounted = False
    expect(s32(m.call(PSYMS['ne_cache_clear'], count=2_000_000)) == -1, 'clear is refused without the card')

    # corrupt index and orphan cleanup
    m = _ne_cache_m()
    rows_out = m.alloc(ROWS_SIZE)
    _cache_file(m, '1001')
    orphan = f'{NE_AUDIO_DIR}/999.flac'; part = f'{NE_AUDIO_DIR}/1001.flac.part'
    m.fs[orphan] = b'orphan'; m.present.add(orphan)
    m.fs[part] = b'partial'; m.present.add(part)
    m.fs[NE_AUDIO_INDEX] = b'broken index\n'; m.present.add(NE_AUDIO_INDEX)
    m.listing[NE_AUDIO_DIR] = [('1001.flac', 8), ('999.flac', 8), ('1001.flac.part', 8), ('index', 8)]
    m.u.mem_write(rows_out, bytes(ROWS_SIZE))
    n = s32(m.call(PSYMS['ne_cache_rows'], a0=rows_out, count=5_000_000))
    expect(n == 0 and f'{NE_AUDIO_DIR}/1001.flac' not in m.fs and orphan not in m.fs and part not in m.fs,
           'a corrupt index reads empty and removes orphan complete files and .part files')
    m.call(PSYMS['ne_rows_free'], a0=rows_out, count=1_000_000)
    # valid index keeps referenced files and removes only orphan files and leftover .part files
    m = _ne_cache_m(); rows_out = m.alloc(ROWS_SIZE)
    kept = _cache_file(m, '1001', 'flac', b'fLaC')
    _cache_index(m, [{'id': '1001', 'title': 'Kept', 'size': 4, 'last': 1, 'saved': 1}])
    orphan = f'{NE_AUDIO_DIR}/999.flac'; part = f'{NE_AUDIO_DIR}/1001.flac.part'
    m.fs[orphan] = b'orphan'; m.present.add(orphan)
    m.fs[part] = b'partial'; m.present.add(part)
    m.listing[NE_AUDIO_DIR] = [('1001.flac', 8), ('999.flac', 8), ('1001.flac.part', 8), ('index', 8)]
    m.u.mem_write(rows_out, bytes(ROWS_SIZE))
    n = s32(m.call(PSYMS['ne_cache_rows'], a0=rows_out, count=5_000_000))
    expect(n == 1 and kept in m.fs and orphan not in m.fs and part not in m.fs,
           'a valid index keeps its complete file and removes orphan complete files and .part files on load')
    m.call(PSYMS['ne_rows_free'], a0=rows_out, count=1_000_000)
    # a valid index is read without rewriting it on load
    m = _ne_cache_m(); rows_out = m.alloc(ROWS_SIZE)
    _cache_file(m, '1001', 'flac', b'fLaC')
    _cache_index(m, [{'id': '1001', 'title': 'Kept', 'size': 4, 'last': 1, 'saved': 1}])
    before_idx = bytes(m.fs[NE_AUDIO_INDEX]); m.calls = []
    m.u.mem_write(rows_out, bytes(ROWS_SIZE))
    n = s32(m.call(PSYMS['ne_cache_rows'], a0=rows_out, count=5_000_000))
    expect(n == 1 and m.fs.get(NE_AUDIO_INDEX) == before_idx
           and not any(c[0] == 'write' and c[1] == NE_AUDIO_INDEX + '.tmp' for c in m.calls),
           'a valid cache index is read without an unnecessary load-time rewrite')
    m.call(PSYMS['ne_rows_free'], a0=rows_out, count=1_000_000)
    # a bad header and an oversized index both read empty (and clean up)
    for label, raw in (('bad header', b'M1NA1 x\n1\t1\t4\t0\t1001\tKept\tA\tB\thttps://a\tlossless\tflac\n'),
                       ('oversized', b'M1NA1 1\n1\t1\t4\t0\t1001\tKept\tA\tB\thttps://a\tlossless\tflac\n' + b'x' * ((2 << 20) + 16))):
        mm = _ne_cache_m(); out = mm.alloc(ROWS_SIZE)
        path = _cache_file(mm, '1001', 'flac', b'fLaC')
        mm.fs[NE_AUDIO_INDEX] = raw; mm.present.add(NE_AUDIO_INDEX)
        mm.listing[NE_AUDIO_DIR] = [('1001.flac', 8), ('index', 8)]
        mm.u.mem_write(out, bytes(ROWS_SIZE))
        n = s32(mm.call(PSYMS['ne_cache_rows'], a0=out, count=5_000_000))
        expect(n == 0 and path not in mm.fs and mm.fs.get(NE_AUDIO_INDEX, b'').startswith(b'M1NA2 ') and len(mm.fs[NE_AUDIO_INDEX]) < 64,
               f'{label}: the index reads empty, orphan audio is removed and a valid empty index is written')
        mm.call(PSYMS['ne_rows_free'], a0=out, count=1_000_000)
    # no card: cache reads as empty and neither drops entries in memory nor deletes files
    m = _ne_cache_m(); rows_out = m.alloc(ROWS_SIZE)
    path = _cache_file(m, '1001', 'flac', b'fLaC')
    _cache_index(m, [{'id': '1001', 'title': 'Kept', 'size': 4, 'last': 1, 'saved': 1}])
    m.card_mounted = False
    expect(s32(m.call(PSYMS['ne_cache_lookup'], a0=m.cstr('1001'), a1=0, count=2_000_000)) == 0
           and m.call(PSYMS['ne_cache_total'], count=2_000_000) == 0
           and s32(m.call(PSYMS['ne_cache_rows'], a0=rows_out, count=2_000_000)) == 0 and path in m.fs,
           'an unmounted card reads no cache and removes no file')
    m.card_mounted = True; m.u.mem_write(rows_out, bytes(ROWS_SIZE))
    expect(s32(m.call(PSYMS['ne_cache_rows'], a0=rows_out, count=5_000_000)) == 1,
           'when the card is mounted again the indexed song is still listed')
    m.call(PSYMS['ne_rows_free'], a0=rows_out, count=1_000_000)

    # Background mode: stream first with the stream tap, adopt the completed stream, then play from cache offline
    state = {'audio': b'fLaC' + bytes(range(64))}
    m = play_m([_cache_play_route(state)])
    rows = _rows_buf(m, _specs([1101]))
    expect(_s32(m.call(PSYMS['ne_play_start'], a0=rows, a1=1, a2=0, a3=0, count=20_000_000)) == 0
           and m.call(PSYMS['ne_api_step'], count=200_000_000) == 1, 'Background: preparation queues its URL request')
    m.thread = None
    m.call(PSYMS['ne_play_step'], a0=1000, count=80_000_000)
    url = m.read_cstr(m.word(m.played[0][0] + O['REC_PATH']))
    gen = m.call(PSYMS['ne_stream_gen'], count=1_000_000)
    expect(m.played is not None and url.startswith('https://m7.') and NE_STREAM_CTL in m.fs and gen != 0
           and m.thread is None and state.get('cdn') is None,
           'Background: first play uses the remote stream URL with the stream tap enabled and no background download')
    m.play(m.played[0], 0); m.play_status = 2
    m.call(PSYMS['ne_play_step'], a0=1500, count=80_000_000)
    expect(m.thread is None and state.get('cdn') is None, 'Background: playing queues no cache download')
    part, done_path = _stream_paths(url, gen)
    _stream_put(m, part, state['audio'])
    _stream_put(m, done_path, _stream_done_raw(url, gen, len(state['audio'])))
    m.call(PSYMS['ne_play_step'], a0=2000, count=80_000_000)
    expect(NE_AUDIO_INDEX in m.fs and m.fs.get(f'{NE_AUDIO_DIR}/1101.flac') == state['audio']
           and part not in m.fs and done_path not in m.fs and state.get('cdn') is None,
           'Background: the completed stream is adopted into the cache with no CDN request')
    m.thread = None; m.site.reqs.clear(); m.played = None; m.wifi = -1
    expect(_s32(m.call(PSYMS['ne_play_start'], a0=rows, a1=1, a2=0, a3=0, count=20_000_000)) == 0 and m.played is not None,
           'Background: a cached song starts offline')
    rec = m.played[0][0]
    expect(m.read_cstr(m.word(rec + O['REC_PATH'])) == f'{NE_AUDIO_DIR}/1101.flac'
           and m.call(PSYMS['ne_rec_size'], a0=rec, count=1_000_000) == len(state['audio'])
           and not [q for q in m.site.reqs if '/player/url' in q['url']],
           'Background: cached playback uses the local file, cached size, and no URL request')

    # Background: after the current song's stream completes, its live queue row switches to the local file for replays and jumps
    state = {'audio': b'fLaC' + bytes(range(48))}
    m = play_m([_cache_play_route(state)])
    rows = _rows_buf(m, _specs([1130, 1131]))
    expect(_s32(m.call(PSYMS['ne_play_start'], a0=rows, a1=2, a2=0, a3=0, count=20_000_000)) == 0
           and m.call(PSYMS['ne_api_step'], count=200_000_000) == 1, 'Background queue: URLs are prepared')
    m.thread = None
    m.call(PSYMS['ne_play_step'], a0=1000, count=80_000_000)
    recs = m.played[0]
    gen = m.call(PSYMS['ne_stream_gen'], count=1_000_000)
    expect(len(recs) == 2 and all(m.read_cstr(m.word(r + O['REC_PATH'])).startswith('https://m7.') for r in recs),
           'Background queue: both rows start with remote URLs')
    m.play(recs, 0); m.play_status = 2
    m.call(PSYMS['ne_play_step'], a0=1300, count=80_000_000)
    url0 = m.read_cstr(m.word(recs[0] + O['REC_PATH']))
    part0, done0 = _stream_paths(url0, gen)
    _stream_put(m, part0, state['audio'])
    _stream_put(m, done0, _stream_done_raw(url0, gen, len(state['audio'])))
    m.call(PSYMS['ne_play_step'], a0=1400, count=80_000_000)
    lvl = m.alloc(32)
    expect(m.read_cstr(m.word(recs[0] + O['REC_PATH'])) == f'{NE_AUDIO_DIR}/1130.flac'
           and m.read_cstr(m.word(recs[1] + O['REC_PATH'])).startswith('https://m7.')
           and s32(m.call(PSYMS['ne_rec_size'], a0=recs[0], count=1_000_000)) == len(state['audio'])
           and s32(m.call(PSYMS['ne_rec_level'], a0=recs[0], a1=lvl, a2=32, count=1_000_000)) == 1 and m.read_cstr(lvl) == 'lossless',
           'Background queue: the completed stream rewrites the live queue row and slot metadata to the local file; future rows stay remote')
    m.calls = []
    expect(_s32(m.call(PSYMS['ne_start_playqueue'], a0=0, count=5_000_000)) == 1 and ('start_playqueue', 0) in m.calls
           and m.read_cstr(m.word(recs[0] + O['REC_PATH'])) == f'{NE_AUDIO_DIR}/1130.flac',
           'Background queue: replaying/jumping to the cached row goes straight to stock with the local path')
    m.play_pos = 1; m.play_status = 2
    m.call(PSYMS['ne_play_step'], a0=1500, count=80_000_000)
    url1 = m.read_cstr(m.word(recs[1] + O['REC_PATH']))
    part1, done1 = _stream_paths(url1, gen)
    _stream_put(m, part1, state['audio'])
    _stream_put(m, done1, _stream_done_raw(url1, gen, len(state['audio'])))
    m.call(PSYMS['ne_play_step'], a0=1600, count=80_000_000)
    expect(m.read_cstr(m.word(recs[1] + O['REC_PATH'])) == f'{NE_AUDIO_DIR}/1131.flac',
           'Background queue: the next song completed during playback also rewrites its live queue row to local')
    m.calls = []
    expect(_s32(m.call(PSYMS['ne_start_playqueue'], a0=0, count=5_000_000)) == 1 and ('start_playqueue', 0) in m.calls
           and m.read_cstr(m.word(recs[0] + O['REC_PATH'])) == f'{NE_AUDIO_DIR}/1130.flac',
           'Background queue: jumping back to an earlier cached row uses its local path')

    # Off mode: no background download and normal playback stays remote
    state = {}
    m = play_m([_cache_play_route(state)])
    m.fs[NE_CACHE_SET] = b'0\n'
    rows = _rows_buf(m, _specs([1108]))
    _s32(m.call(PSYMS['ne_play_start'], a0=rows, a1=1, a2=0, a3=0, count=20_000_000))
    m.call(PSYMS['ne_api_step'], count=200_000_000)
    m.call(PSYMS['ne_play_step'], a0=1000, count=80_000_000)
    recs = m.played[0]
    expect(m.read_cstr(m.word(recs[0] + O['REC_PATH'])).startswith('https://m7.'), 'Off mode streams the remote URL')
    m.play(recs, 0); m.play_status = 2
    m.call(PSYMS['ne_play_step'], a0=1500, count=80_000_000)
    expect(state.get('cdn') is None and NE_AUDIO_INDEX not in m.fs, 'Off mode queues no cache download and writes no index')

    # Off mode still uses already cached songs in normal lists, without tapping new streams
    state = {}
    m = play_m([_cache_play_route(state)])
    m.fs[NE_CACHE_SET] = b'0\n'
    _cache_file(m, '1108', 'flac', b'fLaC' + b'o' * 48)
    _cache_index(m, [{'id': '1108', 'title': 'Cached Off', 'sub': 'Artist', 'album': 'Album', 'size': 52, 'last': 1, 'saved': 1}], next_seq=9)
    rows = _rows_buf(m, _specs([1108]))
    m.wifi = -1
    expect(_s32(m.call(PSYMS['ne_play_start'], a0=rows, a1=1, a2=0, a3=0, count=20_000_000)) == 0 and m.played is not None,
           'Off mode starts an existing cached song in a normal list offline')
    rec = m.played[0][0]
    expect(m.read_cstr(m.word(rec + O['REC_PATH'])) == f'{NE_AUDIO_DIR}/1108.flac'
           and not any('/player/url' in q['url'] for q in m.site.reqs) and NE_STREAM_CTL not in m.fs,
           'Off mode normal-list cached playback uses the local file and enables no stream tap')
    m.play([rec], 0); m.play_status = 2
    m.call(PSYMS['ne_play_step'], a0=1000, count=80_000_000)
    buf = m.alloc(ENT_SIZE)
    expect(s32(m.call(PSYMS['ne_cache_lookup'], a0=m.cstr('1108'), a1=buf, count=5_000_000)) == 1
           and _cache_ent_read(m, buf)['last'] >= 9 and state.get('cdn') is None,
           'Off mode playing a cached song advances its LRU but downloads nothing')

    # track changes do not force an index write; the 60 s timer coalesces LRU updates and stop flushes
    m = play_m([_cache_play_route({})])
    m.fs[NE_CACHE_SET] = b'0\n'
    _cache_file(m, '1201', 'flac', b'fLaC' + b'1' * 40); _cache_file(m, '1202', 'mp3', b'ID3' + b'2' * 40)
    _cache_index(m, [{'id': '1201', 'title': 'One', 'size': 44, 'last': 1, 'saved': 1, 'type': 'flac'},
                     {'id': '1202', 'title': 'Two', 'size': 43, 'last': 2, 'saved': 2, 'type': 'mp3'}], next_seq=5)
    rows = _rows_buf(m, _specs([1201, 1202])); m.wifi = -1
    expect(_s32(m.call(PSYMS['ne_play_start'], a0=rows, a1=2, a2=0, a3=0, count=20_000_000)) == 0 and m.played is not None,
           'a two-song cached session starts offline for the LRU flush test')
    recs = m.played[0]; m.play(recs, 0); m.play_status = 2
    m.call(PSYMS['ne_play_step'], a0=1000, count=80_000_000)
    idx0 = bytes(m.fs[NE_AUDIO_INDEX])
    expect(s32(m.call(PSYMS['ne_cache_touch_lazy'], a0=m.cstr('1201'), count=5_000_000)) == 1
           and m.fs.get(NE_AUDIO_INDEX) == idx0, 'a lazy LRU touch stays memory-only after the first save')
    m.play(recs, 1)
    m.call(PSYMS['ne_play_step'], a0=2000, count=80_000_000)
    expect(m.fs.get(NE_AUDIO_INDEX) == idx0, 'a track change does not force an index write')
    m.call(PSYMS['ne_play_step'], a0=60999, count=80_000_000)
    expect(m.fs.get(NE_AUDIO_INDEX) == idx0, 'the coalesced LRU waits for the 60 s flush interval')
    m.call(PSYMS['ne_play_step'], a0=61000, count=80_000_000)
    idx1 = bytes(m.fs[NE_AUDIO_INDEX])
    expect(idx1 != idx0, 'the 60 s timer saves the coalesced LRU touches once')
    expect(s32(m.call(PSYMS['ne_cache_touch_lazy'], a0=m.cstr('1202'), count=5_000_000)) == 1,
           'a lazy LRU touch after the 60 s flush stays in memory')
    m.call(PSYMS['ne_play_stop'], count=2_000_000)
    expect(m.fs.get(NE_AUDIO_INDEX) != idx1, 'stopping the session force-flushes the last lazy touch')

    # Background mode: a mode switch, the kill switch and stop cancel an unfinished stream and clear its files
    for label, action in (('mode switch', lambda mm: s32(mm.call(PSYMS['ne_cache_set'], a0=0, count=2_000_000))),
                          ('kill switch', lambda mm: mm.fs.__setitem__('/mnt/mmc/m1plus-off', b'')),
                          ('stop', lambda mm: mm.call(PSYMS['ne_play_stop'], count=5_000_000))):
        state = {'audio': b'fLaC' + b'z' * 48}
        mm = play_m([_cache_play_route(state)])
        rows = _rows_buf(mm, _specs([1110]))
        _s32(mm.call(PSYMS['ne_play_start'], a0=rows, a1=1, a2=0, a3=0, count=20_000_000))
        mm.call(PSYMS['ne_api_step'], count=200_000_000)
        mm.thread = None
        mm.call(PSYMS['ne_play_step'], a0=1000, count=80_000_000)
        recs = mm.played[0]
        mm.play(recs, 0); mm.play_status = 2
        mm.call(PSYMS['ne_play_step'], a0=1300, count=80_000_000)
        gen = mm.call(PSYMS['ne_stream_gen'], count=1_000_000)
        url = mm.read_cstr(mm.word(recs[0] + O['REC_PATH']))
        part, done_path = _stream_paths(url, gen)
        _stream_put(mm, part, state['audio'])
        _stream_put(mm, done_path, _stream_done_raw(url, gen, len(state['audio'])))
        expect(gen != 0 and NE_STREAM_CTL in mm.fs and part in mm.fs, f'Background {label}: an active stream exists before cancellation')
        action(mm)
        if label == 'kill switch':
            mm.call(PSYMS['ne_play_step'], a0=1800, count=80_000_000)
        mm.call(PSYMS['ne_play_step'], a0=2000, count=80_000_000)
        expect(f'{NE_AUDIO_DIR}/1110.flac' not in mm.fs and part not in mm.fs and done_path not in mm.fs
               and NE_STREAM_CTL not in mm.fs and mm.call(PSYMS['ne_stream_gen'], count=1_000_000) == 0
               and NE_AUDIO_INDEX not in mm.fs,
               f'Background {label}: the unfinished stream cancels, clears its files and is not indexed ({[k for k in mm.fs if "1110" in k]}, cdn {state})')

    # settings picker asset, two-way picker behaviour and setting file
    raw_ui = os.path.join(WORK, 'rootfs/release/assets/default/raw/ui')
    tree = awtk_ui.parse(open(os.path.join(raw_ui, 'm1plus_necache.bin'), 'rb').read())
    expect(tree.name == 'm1plus_necache_page' and tree.find('pod_row0') is not None and tree.find('pod_row1') is not None
           and tree.find('pod_check0') is not None and tree.find('pod_check1') is not None and tree.find('pod_check2') is None,
           'the NetEase Cache picker asset has two check rows')
    def open_pick(saved=None):
        mm = Machine()
        mm.widgets = {n: 0x30000000 + 0x100 * i for i, n in enumerate(
            ['btn_return', 'btn_backtoplayer'] + [f'pod_row{i}' for i in range(2)] + [f'pod_check{i}' for i in range(2)])}
        if saved is not None: mm.fs[NE_CACHE_SET] = saved
        row = mm.alloc(12)
        mm.setword(row, mm.cstr('pod_row16')); mm.setword(row + 4, P.ACT_NECACHE); mm.setword(row + 8, P.NECACHE_PAGE_INDEX)
        mm.call(PSYMS['on_row'], a0=row, count=6_000_000)
        return mm
    def checks(mm):
        out = []
        for i in range(2):
            v = [c[2] for c in mm.calls if c[0] == 'widget_set_visible' and c[1] == mm.widgets[f'pod_check{i}']]
            out.append(v[-1] if v else None)
        return out
    def open_neset_row(action, arg, label):
        mm = Machine()
        mm.widgets = {n: 0x30000000 + 0x100 * i for i, n in enumerate(
            ['btn_return', 'btn_backtoplayer', 'pod_row0', 'pod_row1', 'pod_label0', 'pod_label1', 'pod_value0', 'pod_value1'])}
        row = mm.alloc(12)
        mm.setword(row, mm.cstr(label)); mm.setword(row + 4, action); mm.setword(row + 8, arg)
        mm.call(PSYMS['on_row'], a0=row, count=6_000_000)
        return mm
    def shown_value(mm, i):
        v = [c[2] for c in mm.calls if c[0] == 'widget_set_text_utf8' and c[1] == mm.widgets[f'pod_value{i}']]
        return v[-1] if v else None
    msq, msc = open_neset_row(P.ACT_NEQUAL, P.NEQUAL_PAGE_INDEX, 'pod_row0'), open_neset_row(P.ACT_NECACHE, P.NECACHE_PAGE_INDEX, 'pod_row1')
    expect(('window_open', P.NEQUAL_PAGE.key) in msq.calls and ('window_open', P.NECACHE_PAGE.key) in msc.calls,
           'the NetEase Settings Audio Quality and Cache rows open their pickers')
    mns = Machine()
    mns.widgets = {n: 0x30000000 + 0x100 * i for i, n in enumerate(
        ['btn_return', 'btn_backtoplayer', 'pod_row0', 'pod_row1', 'pod_label0', 'pod_label1', 'pod_value0', 'pod_value1'])}
    mns.call(PSYMS['pod_open_neset'], count=6_000_000)
    expect(('window_open', P.NESET_PAGE.key) in mns.calls and shown_value(mns, 0) == 'Lossless' and shown_value(mns, 1) == 'While Playing',
           'the NetEase Settings page shows the saved Audio Quality and Cache values')
    mp = open_pick()
    expect(('window_open', P.NECACHE_PAGE.key) in mp.calls and checks(mp) == [1, 0] and NE_CACHE_SET not in mp.fs,
           'the NetEase Cache picker opens on While Playing without saving')
    for data, want in ((b'2\n', [1, 0]), (b'0\n', [0, 1]), (b'1\n', [1, 0]), (b'', [1, 0]), (b'x', [1, 0])):
        expect(checks(open_pick(data)) == want, f'NetEase Cache saved {data!r}: checks {want}')
    mp = open_pick()
    mp.click('pod_row1')
    expect(mp.fs.get(NE_CACHE_SET) == b'0\n' and ('rename', NE_CACHE_SET + '.tmp', NE_CACHE_SET) in mp.calls
           and ('fsync', '/mnt/data/m1plus') in mp.calls and checks(mp) == [0, 1]
           and s32(mp.call(PSYMS['ne_cache_mode'], count=1_000_000)) == 0,
           'tapping Off saves "0" atomically and moves the check')
    mp.click('pod_row0')
    expect(mp.fs.get(NE_CACHE_SET) == b'1\n' and checks(mp) == [1, 0] and s32(mp.call(PSYMS['ne_cache_mode'], count=1_000_000)) == 1,
           'tapping While Playing saves "1" and moves the check')
    mp = open_pick(b'1\n'); mp.fail.add(('write', NE_CACHE_SET + '.tmp')); mp.calls = []
    mp.click('pod_row1')
    expect(mp.fs.get(NE_CACHE_SET) == b'1\n' and NE_CACHE_SET + '.tmp' not in mp.fs
           and not [c for c in mp.calls if c[0] == 'widget_set_visible' and c[1] in {mp.widgets[f'pod_check{i}'] for i in range(2)}],
           'a failed mode save keeps the old file and check')

    # cached page/root/settings UI are covered after the settings and browse pages build
    mu = page_m([], logged=False); page_open(mu)
    tu = paint_text(mu)
    expect('Cached Songs' in tu and 'Audio Quality' not in tu and 'Lossless' not in tu
           and not mu.site.reqs, f'the unlogged root offers Cached Songs without Audio Quality and no request ({tu})')
    m = _open_logged(_page_route())
    texts = paint_text(m)
    want_rows = ['Recommendations', 'Charts', 'Artists', 'Search', 'Podcasts', 'My Music', 'Cached Songs']
    expect(all(x in texts for x in want_rows) and [texts.index(x) for x in want_rows] == sorted(texts.index(x) for x in want_rows)
           and 'Audio Quality' not in texts,
           f'the logged root ends with Cached Songs and has no Audio Quality ({texts})')
    reqs = len(m.site.reqs)
    page_tap(m, text_y(m, 'Cached Songs'))
    expect(paint_text(m) == [] and m.wtext.get(m.widgets['label_status']) == 'No Results'
           and len(m.site.reqs) == reqs,
           'an empty cache page shows No Results with no API request')
    page_click(m, 'btn_return')
    expect('Cached Songs' in paint_text(m), 'Back from Cached Songs returns to the root')

    # cached page rows and offline local playback
    mc = page_m([], logged=False)
    mc.wall = 1800000000; mc.fs['/dev/urandom'] = bytes(range(128)); mc.site = ApiSite(mc, []); mc.curl_site = mc.site
    _cache_file(mc, '7001', 'flac', b'fLaC' + b'a' * 40); _cache_file(mc, '7002', 'mp3', b'ID3' + b'b' * 40)
    _cache_index(mc, [{'id': '7001', 'title': 'Cached A', 'sub': 'Artist A', 'album': 'Album A', 'size': 44, 'dur': 1000, 'last': 2, 'saved': 1, 'type': 'flac'},
                      {'id': '7002', 'title': 'Cached B', 'sub': 'Artist A', 'album': 'Album A', 'size': 43, 'dur': 2000, 'last': 1, 'saved': 2, 'type': 'mp3'}])
    mc.fs[NE_CACHE_SET] = b'0\n'
    page_open(mc)
    page_tap(mc, text_y(mc, 'Cached Songs'))
    t = paint_text(mc)
    expect('Artist A' in t and any(x.startswith('1 Album') for x in t) and any(x.startswith('2 songs') and '1 MB' in x for x in t),
           f'the Cached Songs page groups cache entries by artist with counts and usage ({t})')
    page_tap(mc, text_y(mc, 'Artist A')); page_tap(mc, text_y(mc, 'Album A'))
    t = paint_text(mc)
    expect('Cached A' in t and 'Cached B' in t and mc.props.get((mc.widgets['ne_play'], 'visible')) == 1
           and mc.props.get((mc.widgets['ne_shuffle'], 'visible')) == 1,
           f'the album songs page lists cache entries with Play and Shuffle pills ({t})')
    mc.wifi = -1
    page_tap(mc, text_y(mc, 'Cached A'))
    expect(mc.played is not None and mc.played[1] == 0, 'tapping a cached song plays it offline from the local cache')
    recs = mc.played[0]; mc.play(recs, 0)
    lvl = mc.alloc(32)
    expect(recs and mc.read_cstr(mc.word(recs[0] + O['REC_PATH'])) == f'{NE_AUDIO_DIR}/7001.flac'
           and mc.read_cstr(mc.word(recs[0] + O['REC_TITLE'])) == 'Cached A'
           and s32(mc.call(PSYMS['ne_rec_size'], a0=recs[0], count=1_000_000)) == 44
           and s32(mc.call(PSYMS['ne_rec_level'], a0=recs[0], a1=lvl, a2=32, count=1_000_000)) == 1 and mc.read_cstr(lvl) == 'lossless',
           'the offline queue record points at the local cache file with its cached metadata')
    mc.call(mc.timers[-1][0], a0=0, count=120_000_000)
    page_tap(mc, text_y(mc, 'Cached B'))
    recs2 = mc.played[0]
    paths2 = [mc.read_cstr(mc.word(r + O['REC_PATH'])) for r in recs2] if recs2 else []
    expect(mc.played[1] == 0 and len(recs2) == 2 and paths2 == [f'{NE_AUDIO_DIR}/7002.mp3', f'{NE_AUDIO_DIR}/7001.flac'],
           f'tapping a later cached row starts there and wraps the local queue, all offline and in Off mode ({paths2})')
    page_click(mc, 'btn_return'); page_click(mc, 'btn_return')
    expect(mc.wtext.get(mc.widgets['label_title']) == 'Cached Songs', 'Back returns from cached songs to the artist root')

    # Cached Songs management: usage footer, row Remove and Clear All (confirmed)
    mc = page_m([], logged=False)
    _cache_file(mc, '7101', 'flac', b'fLaC' + b'a' * 40); _cache_file(mc, '7102', 'mp3', b'ID3' + b'b' * 40)
    _cache_index(mc, [{'id': '7101', 'title': 'Remove A', 'sub': 'Artist A', 'size': 44, 'dur': 1000, 'last': 2, 'saved': 1, 'type': 'flac'},
                      {'id': '7102', 'title': 'Remove B', 'sub': 'Artist B', 'size': 43, 'dur': 2000, 'last': 1, 'saved': 2, 'type': 'mp3'}])
    page_open(mc); page_tap(mc, text_y(mc, 'Cached Songs'))
    t = paint_text(mc)
    expect(any(x.startswith('2 songs') and '1 MB' in x for x in t), f'the Cached Songs footer shows the entry count and total size ({t})')
    page_tap(mc, text_y(mc, 'Artist A')); page_tap(mc, text_y(mc, 'Album'))
    page_tap(mc, text_y(mc, 'Remove A'), x=300)
    expect(mc.props.get((mc.widgets['rm_card'], 'visible')) == 1 and mc.wtext.get(mc.widgets['rm_label4']) == 'Remove'
           and mc.props.get((mc.widgets['rm_icon4'], 'image')) == 'pod_ic_remove_red',
           'a cached row sheet adds Remove with the destructive glyph')
    page_click(mc, 'rm_item4')
    t = paint_text(mc)
    expect('Remove A' not in t and f'{NE_AUDIO_DIR}/7101.flac' not in mc.fs
           and mc.wtext.get(mc.widgets['label_status']) == 'No Results',
           f'Remove deletes that cached file and drops the row ({t})')
    page_click(mc, 'btn_return'); page_click(mc, 'btn_return')
    t = paint_text(mc)
    expect('Artist B' in t and 'Artist A' not in t and any(x.startswith('1 song') for x in t),
           f'Back returns to the artist root and refreshes the usage ({t})')
    page_click(mc, 'btn_more')
    labels = [mc.wtext.get(mc.widgets[f'rp_label{i}']) for i in range(5)]
    expect(mc.props.get((mc.widgets['rp_card'], 'visible')) == 1 and labels == ['Settings', 'Clear All', 'Recent', 'Most Played', 'A–Z'],
           f'the Cached Songs popup separates Settings, Clear All and sorting ({labels})')
    mc.confirm_yes = False; page_click(mc, 'rp_item1')
    expect('Artist B' in paint_text(mc) and f'{NE_AUDIO_DIR}/7102.mp3' in mc.fs,
           'Clear All cancel keeps the cached songs')
    page_click(mc, 'btn_more'); mc.confirm_yes = True; page_click(mc, 'rp_item1')
    expect(f'{NE_AUDIO_DIR}/7102.mp3' not in mc.fs and paint_text(mc) == []
           and mc.wtext.get(mc.widgets['label_status']) == 'No Results',
           'Clear All after confirmation removes the remaining cached file and shows the empty state')
    page_click(mc, 'btn_more')
    labels = [mc.wtext.get(mc.widgets[f'rp_label{i}']) for i in range(4)]
    expect(labels == ['Settings', 'Recent', 'Most Played', 'A–Z']
           and mc.props.get((mc.widgets['rp_item4'], 'visible')) == 0,
           f'the empty Cached Songs popup keeps Settings above sorting ({labels})')
    mc.confirm_yes = True

    # Task 2: a successful audio save requests one 500 px cover in ne-cache-art
    m = _ne_cache_m([{'rc': 0, 'code': 200, 'body': b'\xff\xd8\xff\xe0' + b'j' * 40, 'ctype': 'image/jpeg'}])
    art = 'https://p1.music.126.net/cached-save'
    meta = _cache_ent(m, '6300', 'Covered Save', 'Artist', 'Album', art, 'lossless', 'flac', 0, 1000)
    data = b'fLaC' + b'r' * 40
    expect(_cache_adopt(m, meta, 'https://m7.music.126.net/6300.flac', data) == 1
           and f'{NE_AUDIO_DIR}/6300.flac' in m.fs and NE_AUDIO_INDEX in m.fs and len(m.site.reqs) == 0
           and m.thread is not None,
           'a successful audio adoption requests its cached cover after saving and indexing the audio')
    cover_worker = m.thread
    m.call(cover_worker[0], a0=cover_worker[1], count=1 << 31)
    cp = _cache_cover_path(m, art)
    expect(len(m.site.reqs) == 1 and m.site.reqs[0]['url'] == art + '?param=500y500' and cp in m.fs
           and hdr(m.site.reqs[0], 'Cookie') is None and hdr(m.site.reqs[0], 'Referer') is None
           and not any(k.startswith(NE_ART_DIR + '/') for k in m.fs),
           'the save cover request is a 500 px download saved into ne-cache-art')

    # Fix: dropping the last cache entry cancels its queued cached cover download
    m = _ne_cache_m([{'rc': 0, 'code': 200, 'body': b'\xff\xd8\xff\xe0' + b'q' * 40, 'ctype': 'image/jpeg'}])
    drop_art = 'https://p1.music.126.net/drop-queued-cover'
    meta = _cache_ent(m, '6320', 'Drop Queued', 'Artist', 'Album', drop_art, 'lossless', 'flac', 0, 1000)
    expect(_cache_adopt(m, meta, 'https://m7.music.126.net/6320.flac', b'fLaC' + b'd' * 40) == 1,
           'drop queued: audio adoption starts')
    drop_cp = _cache_cover_path(m, drop_art)
    expect(m.thread is not None and drop_cp not in m.fs,
           'drop queued: the saved audio entry queues its cached cover')
    cover_worker = m.thread
    expect(s32(m.call(PSYMS['ne_cache_remove'], a0=m.cstr('6320'), count=3_000_000)) == 1,
           'drop queued: the cached entry is removed')
    m.call(cover_worker[0], a0=cover_worker[1], count=1 << 31)
    expect(len(m.site.reqs) == 0 and drop_cp not in m.fs
           and not any(k.startswith(NE_CACHE_ART_DIR + '/') for k in m.fs),
           'removing the last cache entry cancels its queued cached cover before the worker requests or writes')

    # Task 2: empty/non-HTTPS/invalid art or a failed cover fetch never blocks the audio entry
    bad_body = b'fLaC' + b'b' * 40
    for label, art, fail in (('empty art', '', False), ('non-HTTPS art', 'http://img/plain', False),
                             ('invalid art', 'not-a-url', False), ('failed cover fetch', 'https://p1.music.126.net/fail-cover', True)):
        answers = [{'rc': 0, 'code': 500, 'body': b''}] if fail else []
        mm = _ne_cache_m(answers)
        meta = _cache_ent(mm, '6310', label, 'Artist', 'Album', art, 'lossless', 'flac', 0, 1000)
        expect(_cache_adopt(mm, meta, 'https://m7.music.126.net/6310.flac', bad_body) == 1,
               f'{label}: audio adoption starts')
        if fail:
            expect(mm.thread is not None, f'{label}: the cover worker starts')
            mm.call(mm.thread[0], a0=mm.thread[1], count=1 << 31)
            expect(len(mm.site.reqs) == 1 and mm.site.reqs[0]['url'] == art + '?param=500y500',
                   f'{label}: the cover fetch ran for the valid HTTPS art')
        else:
            expect(mm.thread is None, f'{label}: no cover worker is queued')
        buf = mm.alloc(ENT_SIZE)
        r = s32(mm.call(PSYMS['ne_cache_lookup'], a0=mm.cstr('6310'), a1=buf, count=5_000_000))
        ent = _cache_ent_read(mm, buf) if r == 1 else {}
        expect(f'{NE_AUDIO_DIR}/6310.flac' in mm.fs and NE_AUDIO_INDEX in mm.fs and r == 1
               and ent.get('art') == art and not any(k.startswith(NE_CACHE_ART_DIR + '/') for k in mm.fs),
               f'{label}: audio cache still saves/looks up and no fake cached cover is written')

    # Task 2: Cached Songs list paints cached cover files offline; missing covers queue via the cached target
    art_a, art_b = 'https://p1.music.126.net/list-cached', 'https://p1.music.126.net/list-missing'
    mc = page_m([], logged=False)
    _cache_file(mc, '8301', 'flac', b'fLaC' + b'a' * 40)
    _cache_index(mc, [{'id': '8301', 'title': 'List Cover', 'sub': 'Artist', 'album': 'Album', 'art': art_a,
                       'size': 44, 'dur': 1000, 'last': 1, 'saved': 1}])
    pa = _add_cache_cover(mc, art_a)
    mc.wifi = -1
    page_open(mc)
    page_tap(mc, text_y(mc, 'Cached Songs')); page_tap(mc, text_y(mc, 'Artist')); page_tap(mc, text_y(mc, 'Album'))
    mc.calls = []; mc.loads = []
    expect('List Cover' in paint_text(mc) and 'file://' + pa in mc.loads and not mc.site.reqs and mc.thread is None,
           f'Cached Songs paints cached cover files offline with no network or worker ({mc.loads})')
    _, _, blits, _ = page_paint(mc)
    expect(any(b[2][2:] == (40, 40) for b in blits), 'Cached Songs uses the 40 px tile cover from ne-cache-art')
    mc = page_m([{'rc': 0, 'code': 200, 'body': b'\xff\xd8\xff\xe0' + b'm' * 32, 'ctype': 'image/jpeg'}], logged=False)
    _cache_file(mc, '8302', 'flac', b'fLaC' + b'b' * 40)
    _cache_index(mc, [{'id': '8302', 'title': 'List Missing', 'sub': 'Artist', 'album': 'Album', 'art': art_b,
                       'size': 44, 'dur': 1000, 'last': 1, 'saved': 1}])
    page_open(mc)
    page_tap(mc, text_y(mc, 'Cached Songs')); page_tap(mc, text_y(mc, 'Artist'))
    mc.calls = []; mc.loads = []; mc.thread = None
    paint_text(mc)
    expect(mc.thread is not None and not mc.site.reqs,
           'a missing Cached Songs cover queues the cached cover worker')
    cw = mc.thread
    mc.call(cw[0], a0=cw[1], count=1 << 31)
    pb = _cache_cover_path(mc, art_b)
    expect(len(mc.site.reqs) == 1 and mc.site.reqs[0]['url'] == art_b + '?param=500y500' and pb in mc.fs,
           'the missing Cached Songs cover is fetched once into ne-cache-art at 500 px')
    page_tap(mc, text_y(mc, 'Album'))
    mc.loads = []; page_tick(mc)
    expect('List Missing' in paint_text(mc) and 'file://' + pb in mc.loads and not any('param=250y250' in q['url'] for q in mc.site.reqs),
           'the landed cached cover is painted by the list and no general ne-art cover is requested')

    # Task 2: cached playback resolves the shared cached cover offline; non-cached keeps ne-art
    for fn in ('ne_play_start_cached', 'ne_play_start'):
        art = 'https://p1.music.126.net/play-cover'
        m = play_m([])
        _cache_file(m, '6401', 'flac', b'fLaC' + b'p' * 40)
        _cache_index(m, [{'id': '6401', 'title': 'Play Cover', 'sub': 'Artist', 'album': 'Album', 'art': art,
                          'size': 44, 'dur': 1000, 'last': 5, 'saved': 1}])
        cp = _add_cache_cover(m, art)
        m.wifi = -1
        rows = _rows_buf(m, _specs([6401], art=art))
        r = _s32(m.call(PSYMS[fn], a0=rows, a1=1, a2=0, a3=0, count=20_000_000))
        if m.played is None:
            m.call(PSYMS['ne_play_step'], a0=1000, count=80_000_000)
        expect(r == 0 and m.played is not None, f'{fn}: cached playback starts offline')
        rec = m.played[0][0]
        p1, p2 = m.alloc(128), m.alloc(128)
        r1 = _s32(m.call(PSYMS['ne_rec_cover'], a0=rec, a1=p1, a2=128, count=2_000_000))
        r2 = _s32(m.call(PSYMS['ne_rec_thumb'], a0=rec, a1=p2, a2=128, count=2_000_000))
        expect(r1 == 1 and r2 == 1 and m.read_cstr(p1) == cp and m.read_cstr(p2) == cp
               and not any(k.startswith(NE_ART_DIR + '/') for k in m.fs),
               f'{fn}: ne_rec_cover and ne_rec_thumb share the cached 500 px cover offline')
    m = play_m([_url_answer(['6501']),
                {'rc': 0, 'code': 200, 'body': b'\xff\xd8\xff\xe0' + b'g' * 32, 'ctype': 'image/jpeg'}])
    rows = _rows_buf(m, _specs([6501], art='https://p1.music.126.net/general-play'))
    r = _s32(m.call(PSYMS['ne_play_start'], a0=rows, a1=1, a2=0, a3=0, count=20_000_000))
    expect(r == 0 and _prep_run(m, 1000), 'non-cached playback starts normally')
    rec = m.played[0][0]
    p = m.alloc(128)
    gh = m.call(PSYMS['ne_cover_hash'], a0=m.cstr('https://p1.music.126.net/general-play'), count=2_000_000)
    expect(_s32(m.call(PSYMS['ne_rec_thumb'], a0=rec, a1=p, a2=128, count=2_000_000)) == 0
           and m.read_cstr(p) == f'{NE_ART_DIR}/{gh:08x}-250.jpg',
           'non-cached playback keeps the general ne-art 250 thumb path')

    # Task 2: drop/missing/evict remove cached covers only after the last art reference goes
    shared, solo = 'https://p1.music.126.net/shared-cover', 'https://p1.music.126.net/solo-cover'
    m = _ne_cache_m([])
    _cache_file(m, '8001'); _cache_file(m, '8002'); _cache_file(m, '8003')
    _cache_index(m, [{'id': '8001', 'title': 'One', 'art': shared, 'size': 1, 'last': 1, 'saved': 1},
                     {'id': '8002', 'title': 'Two', 'art': shared, 'size': 1, 'last': 2, 'saved': 2},
                     {'id': '8003', 'title': 'Three', 'art': solo, 'size': 1, 'last': 3, 'saved': 3}])
    shared_p = _add_cache_cover(m, shared)
    solo_p = _add_cache_cover(m, solo)
    expect(s32(m.call(PSYMS['ne_cache_remove'], a0=m.cstr('8001'), count=3_000_000)) == 1
           and f'{NE_AUDIO_DIR}/8001.flac' not in m.fs and shared_p in m.fs and solo_p in m.fs,
           'removing one of two cached songs sharing art keeps the cached cover')
    m.fs.pop(f'{NE_AUDIO_DIR}/8002.flac'); m.present.discard(f'{NE_AUDIO_DIR}/8002.flac')
    rows_out = m.alloc(ROWS_SIZE); m.u.mem_write(rows_out, bytes(ROWS_SIZE))
    n = s32(m.call(PSYMS['ne_cache_rows'], a0=rows_out, count=5_000_000))
    last_title = _row(m, m.word(rows_out))['title'] if n == 1 else None
    m.call(PSYMS['ne_rows_free'], a0=rows_out, count=1_000_000)
    expect(n == 1 and last_title == 'Three' and shared_p not in m.fs and solo_p in m.fs,
           'missing audio drops the last shared reference and deletes its cached cover')
    expect(s32(m.call(PSYMS['ne_cache_remove'], a0=m.cstr('8003'), count=3_000_000)) == 1
           and solo_p not in m.fs and shared_p not in m.fs,
           'removing the last cached song drops its cached cover too')
    m = _ne_cache_m([])
    old_p = _cache_file(m, '8101'); keep_p = _cache_file(m, '8102')
    old_art, keep_art = 'https://p1.music.126.net/evict-cover', 'https://p1.music.126.net/keep-evict'
    _cache_index(m, [{'id': '8101', 'title': 'Old', 'art': old_art, 'size': 100, 'last': 1, 'saved': 1},
                     {'id': '8102', 'title': 'Keep', 'art': keep_art, 'size': 100, 'last': 5, 'saved': 2}] +
                 _cache_fill(m, (8 << 30) - 200, 8110, last=20, saved=3), next_seq=100)
    oc = _add_cache_cover(m, old_art); kc = _add_cache_cover(m, keep_art)
    meta = _cache_ent(m, '8103', 'New', 'Artist', 'Album', 'https://p1.music.126.net/new-art', 'lossless', 'flac', 0, 1000)
    expect(_cache_adopt(m, meta, 'https://m7.music.126.net/8103.flac', b'fLaC' + b'n' * 96) == 1
           and old_p not in m.fs and keep_p in m.fs and oc not in m.fs and kc in m.fs,
           'LRU eviction removes the evicted entry cached cover and keeps the surviving entry cover')
    m.call(PSYMS['ne_cache_cancel'], count=1_000_000)

    # Task 2: cache load prunes unreferenced cached covers and leftover temp files
    m = _ne_cache_m([])
    _cache_file(m, '8201'); _cache_file(m, '8202')
    keep_art = 'https://p1.music.126.net/keep-cover'
    _cache_index(m, [{'id': '8201', 'title': 'Keep', 'art': keep_art, 'size': 1},
                     {'id': '8202', 'title': 'Empty', 'art': '', 'size': 1}])
    kp = _add_cache_cover(m, keep_art)
    dp = _cache_cover_path(m, 'https://p1.music.126.net/drop-cover')
    ep = _cache_cover_path(m, '')
    hp, op = kp + '.tmp', dp + '.tmp'
    for p in (kp, dp, ep, hp, op):
        m.fs[p] = b'x'; m.present.add(p)
    m.listing[NE_CACHE_ART_DIR] = [(p.rsplit('/', 1)[1], 8) for p in (kp, dp, ep, hp, op)]
    rows_out = m.alloc(ROWS_SIZE); m.u.mem_write(rows_out, bytes(ROWS_SIZE))
    n = s32(m.call(PSYMS['ne_cache_rows'], a0=rows_out, count=5_000_000))
    m.call(PSYMS['ne_rows_free'], a0=rows_out, count=1_000_000)
    expect(n == 2 and kp in m.fs and dp not in m.fs and ep not in m.fs and hp not in m.fs and op not in m.fs,
           'cache_load prunes unreferenced cached covers and temp files while keeping referenced covers')


NE_LIST_DIR = '/mnt/mmc/.m1plus/ne-lists'
NE_LIST_OWNER = NE_LIST_DIR + '/owner'
NE_LIST_FILE_MAX = 1 << 20
NE_LIST_MAX_ENTRIES = 256
NE_LIST_MAX_TOTAL = 16 << 20
LIST_SIZE = 44
NE_LIST_TTL_S = 300


def _fnv1a(s):
    h = 2166136261
    for b in s.encode('utf-8'):
        h = ((h ^ b) * 16777619) & 0xffffffff
    return h


def _list_file(key):
    return f'{NE_LIST_DIR}/{_fnv1a(key):08x}.lst'


def _list_header(first_n=0, first_more=0, more=0, offset=0, truncated=0, row_count=0, key='k', magic='M1NL3', saved=1800000000):
    return f'{magic}\t{first_n}\t{first_more}\t{more}\t{offset}\t{truncated}\t{row_count}\t{saved}\t{key}\n'.encode()


def _list_line(row):
    if isinstance(row, bytes):
        return row
    return '\t'.join(str(row.get(k, '')) for k in ('kind', 'flags', 'dur', 'plays', 'tracks', 'year', 'id', 'title', 'sub', 'album', 'art')).encode() + b'\n'


def _list_row_bytes(row):
    out = bytearray(ROW_SIZE)
    out[O_KIND] = row.get('kind', NE_ROW_SONG)
    out[O_FLAGS] = row.get('flags', 0)
    for off, cap, name in ((O_ID, 32, 'id'), (O_TITLE, 128, 'title'), (O_SUB, 128, 'sub'),
                           (O_ALBUM, 128, 'album'), (O_ART, 256, 'art')):
        val = row.get(name, '')
        b = val.encode('utf-8') if isinstance(val, str) else bytes(val)
        out[off:off + len(b)] = b
    out[O_DUR:O_DUR + 4] = struct.pack('<I', row.get('dur', 0) & 0xffffffff)
    out[O_PLAY:O_PLAY + 4] = struct.pack('<I', row.get('plays', 0) & 0xffffffff)
    out[O_TRACKS:O_TRACKS + 4] = struct.pack('<I', row.get('tracks', 0) & 0xffffffff)
    out[O_YEAR:O_YEAR + 4] = struct.pack('<I', row.get('year', 0) & 0xffffffff)
    return bytes(out)


def _list_write(m, rows, more=0, offset=0, truncated=0, first_n=0, first_more=0, saved=1800000000):
    base = m.alloc(max(1, len(rows)) * ROW_SIZE)
    for i, r in enumerate(rows):
        m.u.mem_write(base + i * ROW_SIZE, _list_row_bytes(r))
    st = m.alloc(LIST_SIZE)
    m.u.mem_write(st, bytes(LIST_SIZE))
    m.setword(st + 0, base if rows else 0)
    m.setword(st + 4, len(rows))
    m.setword(st + 8, 1 if truncated else 0)
    m.setword(st + 12, more)
    m.setword(st + 16, len(rows))
    m.setword(st + 20, more)
    m.setword(st + 24, offset)
    m.setword(st + 28, truncated)
    m.setword(st + 32, first_n)
    m.setword(st + 36, first_more)
    m.setword(st + 40, saved)
    return st


def _list_read(m, st):
    def si(off):
        v = m.word(st + off)
        return v - (1 << 32) if v & 0x80000000 else v
    ptr, n = m.word(st), m.word(st + 4)
    rows = [_row(m, ptr + i * ROW_SIZE) for i in range(n)] if ptr and n else []
    return {'rows': rows, 'rows_n': n, 'rows_ptr': ptr, 'rows_more': si(12), 'rows_truncated': si(8),
            'rows_raw_n': m.word(st + 16), 'more': si(20), 'offset': si(24), 'truncated': si(28),
            'first_n': si(32), 'first_more': si(36), 'saved': m.word(st + 40)}


def _list_out(m, fill=0):
    st = m.alloc(LIST_SIZE)
    m.u.mem_write(st, bytes([fill]) * LIST_SIZE)
    return st


def _list_save(m, key, st):
    return s32(m.call(PSYMS['ne_list_save'], a0=m.cstr(key), a1=st, count=50_000_000))


def _list_load(m, key, st):
    return s32(m.call(PSYMS['ne_list_load'], a0=m.cstr(key), a1=st, count=50_000_000))


def _list_owner_get(m, cap=32):
    buf = m.alloc(cap)
    m.u.mem_write(buf, b'x' * cap)
    r = s32(m.call(PSYMS['ne_list_owner_get'], a0=buf, a1=cap, count=20_000_000))
    return r, m.read_cstr(buf)


def _list_owner_set(m, uid):
    return s32(m.call(PSYMS['ne_list_owner_set'], a0=m.cstr(uid), count=20_000_000))


def _list_clear(m):
    m.call(PSYMS['ne_list_clear'], count=200_000_000)


def list_cache_tests(ctx):
    """NetEase list cache storage (patch/nelist.c): atomic text round-trip, key/corruption checks, owner, trim and clear."""
    expect = ctx.expect

    # round-trip: UTF-8, control/tab/newline sanitization, metadata, flags/kinds/durations
    m = Machine()
    key = 'list:songs:42:all'
    dirty_title = '你好\tWorld\nLine\r\x01End\x7f'
    clean_title = '你好 World Line  End '
    rows = [
        {'kind': NE_ROW_SONG, 'flags': NE_BADGE_VIP | NE_ROW_LIKED, 'dur': 234567, 'plays': 345, 'tracks': 12, 'year': 2020, 'id': '1001',
         'title': dirty_title, 'sub': '歌手', 'album': '专辑', 'art': 'https://p1.music.126.net/封面?a=1&b=2'},
        {'kind': NE_ROW_PLAYLIST, 'flags': NE_ROW_SUBSCRIBED, 'dur': 0, 'id': 'p/2',
         'title': '', 'sub': '', 'album': '', 'art': ''},
        {'kind': NE_ROW_ARTIST, 'flags': 0, 'dur': 987654321, 'id': 'artist-3',
         'title': 'Artist 3', 'sub': 'sub', 'album': 'album', 'art': 'https://p1.music.126.net/art3'},
    ]
    st = _list_write(m, rows, more=-1, offset=50, truncated=1, first_n=2, first_more=1)
    expect(_list_save(m, key, st) == 0, 'ne_list_save writes a nonempty list cache')
    path = _list_file(key)
    content = m.fs.get(path, b'')
    expect(path in m.fs and content.startswith(b'M1NL3\t2\t1\t-1\t50\t1\t3\t' + str(m.wall).encode() + b'\t' + key.encode() + b'\n'),
           f'cache path is the key hash and the header carries metadata, saved time and the exact key ({content[:100]!r})')
    expect(clean_title.encode() in content
           and content.split(b'\n')[1].split(b'\t')[7] == clean_title.encode()
           and content.split(b'\n')[1].split(b'\t')[3:6] == [b'345', b'12', b'2020'],
           f'saved strings replace controls with spaces, keep UTF-8 and carry play/track/year fields ({content.splitlines()[1]!r})')
    out = _list_out(m, 0xaa)
    expect(_list_load(m, key, out) == 1, 'ne_list_load reads the cache back')
    got = _list_read(m, out)
    expect(got['rows_n'] == 3 and got['more'] == -1 and got['offset'] == 50 and got['truncated'] == 1
           and got['first_n'] == 2 and got['first_more'] == 1 and got['saved'] == m.wall
           and got['rows'][0]['title'] == clean_title
           and got['rows'][0]['sub'] == '歌手' and got['rows'][0]['album'] == '专辑'
           and got['rows'][0]['art'] == 'https://p1.music.126.net/封面?a=1&b=2' and got['rows'][0]['flags'] == NE_BADGE_VIP | NE_ROW_LIKED
           and got['rows'][0]['kind'] == NE_ROW_SONG and got['rows'][0]['dur'] == 234567
           and got['rows'][0]['plays'] == 345 and got['rows'][0]['tracks'] == 12 and got['rows'][0]['year'] == 2020
           and got['rows'][1] == {'kind': NE_ROW_PLAYLIST, 'flags': NE_ROW_SUBSCRIBED, 'id': 'p/2', 'title': '',
                                  'sub': '', 'album': '', 'art': '', 'dur': 0, 'plays': 0, 'tracks': 0, 'year': 0}
           and got['rows'][2]['kind'] == NE_ROW_ARTIST and got['rows'][2]['dur'] == 987654321,
           f'loaded rows and pagination metadata match exactly after sanitization ({got})')
    ptr = got['rows_ptr']
    m.call(PSYMS['ne_list_free'], a0=out, count=2_000_000)
    expect(any(c[0] == 'free' and c[1] == ptr for c in m.calls)
           and bytes(m.u.mem_read(out, LIST_SIZE)) == bytes(LIST_SIZE),
           'ne_list_free frees the row array and zeroes the cache struct')

    # metadata variants first_more -1/0/1 and an empty row list is still a valid cache hit
    for i, first_more in enumerate((-1, 0, 1)):
        kk = f'defaults:{i}'
        st = _list_write(m, [{'id': '1', 'title': 'T'}], more=0, offset=0, truncated=0, first_n=1, first_more=first_more)
        expect(_list_save(m, kk, st) == 0, f'first_more={first_more}: save succeeds')
        out = _list_out(m, 0xaa)
        expect(_list_load(m, kk, out) == 1 and _list_read(m, out)['first_more'] == first_more,
               f'first_more={first_more}: load returns the exact metadata')
        m.call(PSYMS['ne_list_free'], a0=out, count=2_000_000)
    empty_st = _list_write(m, [], more=0, offset=0, truncated=0, first_n=0, first_more=-1)
    expect(_list_save(m, 'empty-list', empty_st) == 0 and _list_file('empty-list') in m.fs, 'an empty row list is saved')
    out = _list_out(m, 0xaa)
    expect(_list_load(m, 'empty-list', out) == 1 and _list_read(m, out)['rows_n'] == 0
           and _list_read(m, out)['rows_ptr'] == 0 and _list_read(m, out)['first_more'] == -1,
           'an empty cached list loads as a cache hit with no rows')
    m.call(PSYMS['ne_list_free'], a0=out, count=2_000_000)

    # key separation and header key mismatch
    m = Machine()
    sa = _list_write(m, [{'id': 'a', 'title': 'A'}], first_n=1, first_more=0)
    sb = _list_write(m, [{'id': 'b', 'title': 'B'}], first_n=1, first_more=0)
    expect(_list_save(m, 'key:a', sa) == 0 and _list_save(m, 'key:b', sb) == 0
           and _list_file('key:a') != _list_file('key:b') and _list_file('key:a') in m.fs and _list_file('key:b') in m.fs,
           'different keys produce distinct cache files')
    outa, outb = _list_out(m), _list_out(m)
    expect(_list_load(m, 'key:a', outa) == 1 and _list_load(m, 'key:b', outb) == 1
           and _list_read(m, outa)['rows'][0]['title'] == 'A' and _list_read(m, outb)['rows'][0]['title'] == 'B',
           'each key loads its own cached list')
    m.call(PSYMS['ne_list_free'], a0=outa, count=2_000_000)
    m.call(PSYMS['ne_list_free'], a0=outb, count=2_000_000)
    m.fs[_list_file('key:a')] = m.fs[_list_file('key:b')]
    out = _list_out(m, 0xaa)
    expect(_list_load(m, 'key:a', out) == 0 and bytes(m.u.mem_read(out, LIST_SIZE)) == bytes(LIST_SIZE)
           and _list_file('key:a') not in m.fs and _list_file('key:b') in m.fs,
           'a header key mismatch is rejected and only that corrupt file is removed')

    # corrupt/malformed files and invalid requested keys
    m = Machine()
    good_row = {'id': '7', 'title': 'ok', 'sub': 's', 'album': 'a', 'art': 'u'}
    valid = _list_header(first_n=1, first_more=0, more=0, offset=0, truncated=0, row_count=1, key='bad') + _list_line(good_row)
    bad_files = [
        ('empty', b''),
        ('wrong magic', _list_header(key='bad', magic='M1NL2') + _list_line(good_row)),
        ('missing newline', _list_header(row_count=0, key='bad')[:-1]),
        ('missing fields', b'M1NL3\t0\t0\t0\n'),
        ('key mismatch', valid.replace(b'bad\n', b'other\n', 1)),
        ('row count too small', _list_header(row_count=0, key='bad') + _list_line(good_row)),
        ('row count too large', _list_header(row_count=1, key='bad')),
        ('bad kind', _list_header(first_n=1, row_count=1, key='bad') + _list_line({**good_row, 'kind': 0})),
        ('bad kind high', _list_header(first_n=1, row_count=1, key='bad') + _list_line({**good_row, 'kind': 7})),
        ('bad flags', _list_header(first_n=1, row_count=1, key='bad') + _list_line({**good_row, 'flags': 0x40})),
        ('negative duration', _list_header(first_n=1, row_count=1, key='bad') + _list_line(b'1\t0\t-1\t0\t0\t0\t7\tok\ts\ta\tu\n')),
        ('overflow duration', _list_header(first_n=1, row_count=1, key='bad') + _list_line(b'1\t0\t4294967296\t0\t0\t0\t7\tok\ts\ta\tu\n')),
        ('overflow plays', _list_header(first_n=1, row_count=1, key='bad') + _list_line(b'1\t0\t0\t4294967296\t0\t0\t7\tok\ts\ta\tu\n')),
        ('negative tracks', _list_header(first_n=1, row_count=1, key='bad') + _list_line(b'1\t0\t0\t0\t-1\t0\t7\tok\ts\ta\tu\n')),
        ('overflow year', _list_header(first_n=1, row_count=1, key='bad') + _list_line(b'1\t0\t0\t0\t0\t4294967296\t7\tok\ts\ta\tu\n')),
        ('overlong title', _list_header(first_n=1, row_count=1, key='bad') + _list_line(b'1\t0\t0\t0\t0\t0\t7\t' + b'x' * 128 + b'\ts\ta\tu\n')),
        ('overlong art', _list_header(first_n=1, row_count=1, key='bad') + _list_line(b'1\t0\t0\t0\t0\t0\t7\tok\ts\ta\t' + b'x' * 256 + b'\n')),
        ('control in row', _list_header(first_n=1, row_count=1, key='bad') + _list_line(b'1\t0\t0\t0\t0\t0\t7\tok\x01\ts\ta\tu\n')),
        ('cr in row', _list_header(first_n=1, row_count=1, key='bad') + _list_line(b'1\t0\t0\t0\t0\t0\t7\tok\rs\ta\tu\n')),
        ('bad first_n', _list_header(first_n=2, row_count=1, key='bad') + _list_line(good_row)),
        ('bad first_more', _list_header(first_n=1, first_more=2, row_count=1, key='bad') + _list_line(good_row)),
        ('bad more', _list_header(first_n=1, more=-2, row_count=1, key='bad') + _list_line(good_row)),
        ('bad offset', _list_header(first_n=1, offset=1000001, row_count=1, key='bad') + _list_line(good_row)),
        ('bad truncated', _list_header(first_n=1, truncated=2, row_count=1, key='bad') + _list_line(good_row)),
        ('bad row count', _list_header(row_count=1001, key='bad')),
        ('extra line', valid + b'\n'),
        ('oversized', _list_header(key='bad') + b'x' * NE_LIST_FILE_MAX),
    ]
    pbad = _list_file('bad')
    for label, raw in bad_files:
        m.fs[pbad] = raw
        out = _list_out(m, 0xaa)
        r = _list_load(m, 'bad', out)
        expect(r == 0 and bytes(m.u.mem_read(out, LIST_SIZE)) == bytes(LIST_SIZE) and pbad not in m.fs,
               f'{label}: rejected as a miss, out zeroed and the corrupt file unlinked')
    m.fs.pop(pbad, None)
    out = _list_out(m, 0xaa)
    expect(_list_load(m, 'missing', out) == 0 and bytes(m.u.mem_read(out, LIST_SIZE)) == bytes(LIST_SIZE),
           'a missing cache file is a zeroed miss')
    # invalid keys: load and save reject them without touching files
    before = dict(m.fs)
    for bad_key in ('', 'a\tb', 'a\nb', 'a\rb', 'a\x01b', 'a\x7fb', 'k' * 200, '键'):
        out = _list_out(m, 0xaa)
        st = _list_write(m, [], first_n=0, first_more=0)
        expect(_list_load(m, bad_key, out) == 0 and bytes(m.u.mem_read(out, LIST_SIZE)) == bytes(LIST_SIZE)
               and _list_save(m, bad_key, st) == -1, f'non-printable/empty/unbounded key {bad_key[:8]!r} is refused')
    expect(m.fs == before, 'invalid keys write or unlink no files')

    # save validation: invalid metadata/rows/over-cap inputs fail and leave no partial/temp file
    m = Machine()
    good = _list_write(m, [{'id': '1', 'title': 'ok'}], first_n=1, first_more=0)
    bad_inputs = [
        ('first_n above rows', lambda mm: _list_write(mm, [{'id': '1'}], first_n=2)),
        ('negative first_n', lambda mm: _list_write(mm, [{'id': '1'}], first_n=-1)),
        ('bad first_more', lambda mm: _list_write(mm, [{'id': '1'}], first_n=1, first_more=2)),
        ('bad more', lambda mm: _list_write(mm, [{'id': '1'}], first_n=1, more=-2)),
        ('negative offset', lambda mm: _list_write(mm, [{'id': '1'}], first_n=1, offset=-1)),
        ('huge offset', lambda mm: _list_write(mm, [{'id': '1'}], first_n=1, offset=1000001)),
        ('bad truncated', lambda mm: _list_write(mm, [{'id': '1'}], first_n=1, truncated=2)),
        ('kind 0', lambda mm: _list_write(mm, [{'id': '1', 'kind': 0}], first_n=1)),
        ('kind 7', lambda mm: _list_write(mm, [{'id': '1', 'kind': 7}], first_n=1)),
        ('flags high', lambda mm: _list_write(mm, [{'id': '1', 'flags': 0x40}], first_n=1)),
    ]
    for label, make in bad_inputs:
        st = make(m)
        expect(_list_save(m, 'reject', st) == -1 and _list_file('reject') not in m.fs
               and (_list_file('reject') + '.tmp') not in m.fs,
               f'{label}: save refuses invalid metadata/row and leaves no file')
    # overlong unterminated string field and null row pointer
    st = _list_write(m, [{'id': 'x' * 32, 'title': 't'}], first_n=1)
    m.u.mem_write(m.word(st), bytes(ROW_SIZE))
    m.u.mem_write(m.word(st) + O_ID, b'x' * 32)
    expect(_list_save(m, 'reject', st) == -1 and _list_file('reject') not in m.fs,
           'an unterminated overlong field is refused on save')
    st = _list_write(m, [{'id': '1'}], first_n=1)
    m.setword(st, 0)
    expect(_list_save(m, 'reject', st) == -1, 'rows with n>0 but NULL pointer are refused')
    st = _list_write(m, [{'id': '1'}], first_n=1)
    m.setword(st + 4, 1001)
    expect(_list_save(m, 'reject', st) == -1 and _list_file('reject') not in m.fs,
           'row count over the list cap is refused')
    expect(s32(m.call(PSYMS['ne_list_save'], a0=0, a1=good, count=2_000_000)) == -1
           and s32(m.call(PSYMS['ne_list_save'], a0=m.cstr('reject'), a1=0, count=2_000_000)) == -1,
           'NULL key/cache pointers are refused')
    # write failure leaves no partial or temp file
    st = _list_write(m, [{'id': '1', 'title': 'ok'}], first_n=1)
    rp = _list_file('write-fail')
    m.fail.discard(('write', rp + '.tmp'))
    m.fail.add(('write', rp + '.tmp'))
    expect(_list_save(m, 'write-fail', st) == -1 and rp not in m.fs and (rp + '.tmp') not in m.fs,
           'a failed write returns -1 and leaves no final or temp file')
    m.fail.discard(('write', rp + '.tmp'))

    # no card: load/save/owner/clear are safe and touch nothing
    m = Machine()
    st = _list_write(m, [{'id': '1', 'title': 'cached'}], first_n=1)
    expect(_list_save(m, 'card-key', st) == 0, 'cache saved while mounted')
    cp = _list_file('card-key')
    m.card_mounted = False
    out = _list_out(m, 0xaa)
    expect(_list_load(m, 'card-key', out) == 0 and bytes(m.u.mem_read(out, LIST_SIZE)) == bytes(LIST_SIZE) and cp in m.fs,
           'without a card load is a zeroed miss and unlinks nothing')
    st2 = _list_write(m, [], first_n=0)
    expect(_list_save(m, 'new-key', st2) == -1 and _list_file('new-key') not in m.fs,
           'without a card save fails and writes no file')
    r, uid = _list_owner_get(m)
    expect(r == 0 and uid == '', 'without a card owner_get returns 0 and empties the buffer')
    expect(_list_owner_set(m, '42') == -1 and NE_LIST_OWNER not in m.fs, 'without a card owner_set fails')
    nfs = dict(m.fs)
    _list_clear(m)
    expect(m.fs == nfs and cp in m.fs, 'without a card clear is a no-op')

    # owner persistence, validation, same owner no rewrite, change clears old cache
    m = Machine()
    r, uid = _list_owner_get(m)
    expect(r == 0 and uid == '', 'missing owner reads as 0 with an empty buffer')
    for bad_uid in ('', ' ', '4 2', '42\n', 'a\tb', '1' * 32, '键'):
        expect(_list_owner_set(m, bad_uid) == -1 and NE_LIST_OWNER not in m.fs, f'invalid owner {bad_uid!r} is refused')
    expect(s32(m.call(PSYMS['ne_list_owner_set'], a0=0, count=2_000_000)) == -1, 'NULL owner is refused')
    expect(_list_owner_set(m, '42') == 0 and m.fs.get(NE_LIST_OWNER) == b'42\n', 'owner_set writes the uid atomically')
    r, uid = _list_owner_get(m)
    expect(r == 1 and uid == '42', 'owner_get reads the persisted uid')
    small = m.alloc(2); m.u.mem_write(small, b'xx')
    r = s32(m.call(PSYMS['ne_list_owner_get'], a0=small, a1=2, count=2_000_000))
    expect(r == 0 and m.read_cstr(small) == '', 'owner_get refuses a buffer too small for the uid')
    m.fail.add(('write', NE_LIST_OWNER + '.tmp'))
    expect(_list_owner_set(m, '42') == 0, 'setting the same owner does not rewrite the file')
    m.fail.discard(('write', NE_LIST_OWNER + '.tmp'))
    for k in ('own:a', 'own:b'):
        expect(_list_save(m, k, _list_write(m, [{'id': k, 'title': k}], first_n=1)) == 0, f'{k}: saved before owner change')
    tmp = NE_LIST_DIR + '/dead.lst.tmp'
    m.fs[tmp] = b'tmp'; m.present.add(tmp)
    m.listing[NE_LIST_DIR] = [(p.rsplit('/', 1)[1], 8) for p in m.fs if p.startswith(NE_LIST_DIR + '/')]
    expect(_list_owner_set(m, '99') == 0 and m.fs.get(NE_LIST_OWNER) == b'99\n',
           'changing the owner writes the new uid')
    expect(_list_file('own:a') not in m.fs and _list_file('own:b') not in m.fs and tmp not in m.fs
           and _list_owner_get(m) == (1, '99'),
           'changing the owner clears old list files and temp files before writing the new owner')
    m.fs[NE_LIST_OWNER] = b'\x01\n'
    r, uid = _list_owner_get(m)
    expect(r == 0 and uid == '', 'a corrupt owner file reads as absent')
    expect(_list_owner_set(m, '7') == 0 and _list_owner_get(m) == (1, '7'),
           'owner_set replaces a corrupt owner with a valid uid')
    m.fs.pop(NE_LIST_OWNER)
    m.fail.add(('write', NE_LIST_OWNER + '.tmp'))
    expect(_list_owner_set(m, '55') == -1 and NE_LIST_OWNER not in m.fs, 'owner write failure returns -1 and leaves no file')

    # trim: >256 entries removes oldest by mtime, keeps owner/newest, removes .lst.tmp
    m = Machine()
    old_names = [f'{i:08x}.lst' for i in range(260)]
    new_key = 'trim:new'
    new_path = _list_file(new_key)
    new_name = new_path.rsplit('/', 1)[1]
    leftover = 'feedface.lst.tmp'
    m.listing[NE_LIST_DIR] = [(nm, 8) for nm in old_names] + [(new_name, 8), ('owner', 8), (leftover, 8)]
    for i, nm in enumerate(old_names):
        p = f'{NE_LIST_DIR}/{nm}'
        m.db[p] = [10 + i, 0, 100]
    m.db[new_path] = [1000, 0, 100]
    m.db[f'{NE_LIST_DIR}/owner'] = [5, 0, 3]
    m.fs[f'{NE_LIST_DIR}/{leftover}'] = b'tmp'; m.present.add(f'{NE_LIST_DIR}/{leftover}')
    st = _list_write(m, [{'id': '1', 'title': 'new'}], first_n=1)
    expect(_list_save(m, new_key, st) == 0, 'saving triggers the entry-count trim')
    remaining = {nm for nm, _ in m.listing[NE_LIST_DIR]}
    unlinked = [c[1] for c in m.calls if c[0] == 'unlink']
    removed_old = [f'{NE_LIST_DIR}/{nm}' for nm in old_names[:5]]
    expect(len([nm for nm in remaining if nm.endswith('.lst')]) == NE_LIST_MAX_ENTRIES
           and sorted(unlinked) == sorted(removed_old + [f'{NE_LIST_DIR}/{leftover}'])
           and not any(p in m.fs for p in removed_old)
           and new_name in remaining and 'owner' in remaining and leftover not in remaining
           and new_path in m.fs,
           f'over 256 entries evicts the oldest files, keeps owner and the new file, and removes .lst.tmp ({len(remaining)})')

    # trim: >16 MiB total removes oldest until under the byte limit
    m = Machine()
    old_names = [f'{i:08x}.lst' for i in range(1, 18)]
    new_key = 'trim:bytes'
    new_path = _list_file(new_key)
    new_name = new_path.rsplit('/', 1)[1]
    m.listing[NE_LIST_DIR] = [(nm, 8) for nm in old_names] + [(new_name, 8), ('owner', 8)]
    for i, nm in enumerate(old_names):
        m.db[f'{NE_LIST_DIR}/{nm}'] = [100 + i, 0, 1 << 20]
    m.db[new_path] = [1000, 0, 200]
    m.db[f'{NE_LIST_DIR}/owner'] = [1, 0, 2]
    st = _list_write(m, [{'id': '1', 'title': 'new'}], first_n=1)
    expect(_list_save(m, new_key, st) == 0, 'saving triggers the total-size trim')
    remaining = {nm for nm, _ in m.listing[NE_LIST_DIR]}
    unlinked = [c[1] for c in m.calls if c[0] == 'unlink']
    expect(len([nm for nm in remaining if nm.endswith('.lst')]) == 16
           and sorted(unlinked) == sorted([f'{NE_LIST_DIR}/{old_names[0]}', f'{NE_LIST_DIR}/{old_names[1]}'])
           and old_names[2] in remaining and new_name in remaining and 'owner' in remaining,
           f'over 16 MiB evicts oldest entries until under the limit ({len(remaining)})')
    # under limits: no .lst is evicted, leftover tmp still removed
    m = Machine()
    keep_key = 'trim:small'
    keep_path = _list_file(keep_key)
    keep_name = keep_path.rsplit('/', 1)[1]
    stay = '00000001.lst'
    m.listing[NE_LIST_DIR] = [(stay, 8), (keep_name, 8), ('aaa.lst.tmp', 8), ('owner', 8)]
    m.db[f'{NE_LIST_DIR}/{stay}'] = [10, 0, 100]
    m.db[keep_path] = [20, 0, 100]
    m.db[f'{NE_LIST_DIR}/owner'] = [1, 0, 2]
    m.fs[f'{NE_LIST_DIR}/aaa.lst.tmp'] = b'tmp'; m.present.add(f'{NE_LIST_DIR}/aaa.lst.tmp')
    r = _list_save(m, keep_key, _list_write(m, [], first_n=0, first_more=0))
    unlinked = [c[1] for c in m.calls if c[0] == 'unlink']
    expect(r == 0 and unlinked == [f'{NE_LIST_DIR}/aaa.lst.tmp']
           and stay in {nm for nm, _ in m.listing[NE_LIST_DIR]}
           and 'owner' in {nm for nm, _ in m.listing[NE_LIST_DIR]},
           'under the limits no list file is deleted while leftover temp files are removed')

    # clear removes every file (list files, owner, temp); unmounted is a no-op
    m = Machine()
    _list_save(m, 'clear:a', _list_write(m, [{'id': '1'}], first_n=1))
    _list_save(m, 'clear:b', _list_write(m, [], first_n=0, first_more=0))
    _list_owner_set(m, '123')
    stray = NE_LIST_DIR + '/stray.lst.tmp'
    m.fs[stray] = b'x'; m.present.add(stray)
    names = [p.rsplit('/', 1)[1] for p in list(m.fs) if p.startswith(NE_LIST_DIR + '/')]
    m.listing[NE_LIST_DIR] = [(nm, 8) for nm in names]
    _list_clear(m)
    left = [p for p in m.fs if p.startswith(NE_LIST_DIR + '/')]
    expect(not left and not m.listing[NE_LIST_DIR],
           f'ne_list_clear removes list files, owner and temp files ({left})')
    m.fs[NE_LIST_DIR + '/x.lst'] = b'x'; m.present.add(NE_LIST_DIR + '/x.lst')
    m.listing[NE_LIST_DIR] = [('x.lst', 8)]
    m.card_mounted = False
    _list_clear(m)
    expect(NE_LIST_DIR + '/x.lst' in m.fs and not any(c[0] in ('opendir', 'unlink') for c in m.calls),
           'ne_list_clear is a no-op without the card')

    # owner-aware saves: old account keys cannot be recreated after owner change/clear; new owner and public keys still save
    m = Machine()
    expect(_list_owner_set(m, '42') == 0, 'owner 42 is written before owner-aware save checks')
    st = _list_write(m, [{'id': '1', 'title': 'Old'}], first_n=1)
    old_key = 'kind=1;scope=1;id=;area=-1;type=-1;init=-1;uid=42'
    new_key = 'kind=1;scope=1;id=;area=-1;type=-1;init=-1;uid=99'
    pub_key = 'kind=16;scope=12;id=;area=-1;type=-1;init=-1'
    expect(_list_save(m, old_key, st) == 0 and _list_file(old_key) in m.fs, 'an account key matching the current owner saves')
    _list_sync_dir(m)
    expect(_list_owner_set(m, '99') == 0 and _list_file(old_key) not in m.fs, 'changing the owner clears the old account file')
    expect(_list_save(m, old_key, st) == -1 and _list_file(old_key) not in m.fs,
           'a save for the old uid key is refused after an owner change and creates no file')
    expect(_list_save(m, new_key, st) == 0 and _list_file(new_key) in m.fs, 'a save for the new owner key succeeds')
    expect(_list_save(m, pub_key, st) == 0 and _list_file(pub_key) in m.fs, 'a public key without uid still saves')
    _list_sync_dir(m)
    _list_clear(m)
    expect(not _list_files(m) and NE_LIST_OWNER not in m.fs, 'clear removes list files and owner')
    expect(_list_save(m, new_key, st) == -1 and _list_file(new_key) not in m.fs,
           'an account key save is refused after clear with no owner and creates no file')
    expect(_list_save(m, old_key, st) == -1 and _list_file(old_key) not in m.fs,
           'an old account key save is refused after clear')
    expect(_list_save(m, pub_key, st) == 0 and _list_file(pub_key) in m.fs, 'a public key still saves after clear')

    # owner-aware loads: an account key from a different or missing owner is a miss even if clearing failed
    m = Machine()
    expect(_list_owner_set(m, '42') == 0, 'owner 42 is written before owner-aware load checks')
    st = _list_write(m, [{'id': '1', 'title': 'Old'}], first_n=1)
    old_key = 'kind=1;scope=1;id=;area=-1;type=-1;init=-1;uid=42'
    pub_key = 'kind=16;scope=12;id=;area=-1;type=-1;init=-1'
    expect(_list_save(m, old_key, st) == 0 and _list_save(m, pub_key, st) == 0, 'owner 42 saves account and public lists')
    old_path = _list_file(old_key)
    m.fs[NE_LIST_OWNER] = b'99\n'
    out = _list_out(m, 0xaa)
    expect(_list_load(m, old_key, out) == 0 and bytes(m.u.mem_read(out, LIST_SIZE)) == bytes(LIST_SIZE) and old_path in m.fs,
           'an account key whose uid differs from the persisted owner is a zeroed miss and its file is left alone')
    out = _list_out(m, 0xaa)
    expect(_list_load(m, pub_key, out) == 1 and _list_read(m, out)['rows_n'] == 1, 'a public key still loads regardless of owner')
    m.call(PSYMS['ne_list_free'], a0=out, count=2_000_000)
    m.fs.pop(NE_LIST_OWNER, None)
    out = _list_out(m, 0xaa)
    expect(_list_load(m, old_key, out) == 0 and bytes(m.u.mem_read(out, LIST_SIZE)) == bytes(LIST_SIZE),
           'an account key without a persisted owner is a miss')

    list_cache_ui_tests(ctx)


def _list_files(m):
    return sorted(p for p in m.fs if p.startswith(NE_LIST_DIR + '/') and p.endswith('.lst'))


def _list_cache_info(m, path):
    raw = bytes(m.fs[path])
    head = raw.split(b'\n', 1)[0].decode('latin-1').split('\t')
    assert len(head) == 9 and head[0] == 'M1NL3', f'bad list cache header in {path}: {head}'
    return {'raw': raw, 'first_n': int(head[1]), 'first_more': int(head[2]), 'more': int(head[3]),
            'offset': int(head[4]), 'truncated': int(head[5]), 'row_count': int(head[6]), 'saved': int(head[7]), 'key': head[8]}


def _list_sync_dir(m):
    m.listing[NE_LIST_DIR] = [(p.rsplit('/', 1)[1], 8) for p in m.fs if p.startswith(NE_LIST_DIR + '/')]


def list_cache_ui_tests(ctx):
    """NetEase browse page list cache integration (patch/nepage.c + patch/neapi.c): cache-first rendering, refresh, paging, owner and logout."""
    expect = ctx.expect

    def step_job(m):
        return _s32(m.call(PSYMS['ne_api_step'], count=200_000_000))

    def enter(m, l1, row):
        page_tap(m, text_y(m, l1))
        page_tap(m, text_y(m, row))

    def quiet(m, off=0, label=''):
        t = paint_text(m, off)
        expect(m.props.get((m.widgets['label_status'], 'visible')) == 0
               and m.props.get((m.widgets['ne_spin'], 'visible')) == 0
               and 'Loading…' not in t and "Can't connect" not in t and 'No Wi-Fi' not in t,
               f'{label}: cached list is quiet without loading/error/spinner ({m.wtext.get(m.widgets["label_status"])}, {t[:8]})')

    def scroll_bottom(m, margin=40):
        h = m.props.get((m.sv, 'virtual_h'), O['GRID_VIEW_H'])
        off = max(0, h - O['GRID_VIEW_H'] - margin)
        m.props[(m.sv, 'yoffset')] = off
        scroll_to(m, off)
        return off

    # ---- online miss saves cache; reopen is cache-first; equal keeps rows/scroll/bytes; different replaces + updates cache
    rows_a = [{'id': 100 + i, 'name': f'Rec {i}', 'copywriter': f'By {i}', 'picUrl': f'https://p1.music.126.net/{i}'} for i in range(30)]
    state = {'rec': rows_a}
    base = _page_route(state)

    def rec_route(req):
        if req['url'].endswith('/api/personalized/playlist'):
            return _body({'code': 200, 'result': state['rec']})
        return base(req)

    m = _open_logged(rec_route)
    expect(m.fs.get(NE_LIST_OWNER) == b'42\n', 'successful account response persists the owner uid')
    enter(m, 'Recommendations', 'Recommended Playlists')
    expect(m.props.get((m.widgets['label_status'], 'visible')) == 1 and m.wtext.get(m.widgets['label_status']) == 'Loading…'
           and m.props.get((m.widgets['ne_spin'], 'visible')) == 1 and not _list_files(m),
           'a cache miss keeps the existing Loading/spinner flow with no cache file')
    expect(step_job(m) == 1, 'the cache-miss list request runs')
    page_tick(m)
    t = paint_text(m)
    expect('Rec 0' in t and sum(x.startswith('Rec ') for x in t) >= 4, f'the first response paints its rows ({t[:8]})')
    files = _list_files(m)
    expect(len(files) == 1, f'the first list response writes one cache file ({files})')
    p1 = files[0]
    h1 = _list_cache_info(m, p1)
    expect(h1['first_n'] == 30 and h1['first_more'] == 0 and h1['more'] == 0 and h1['offset'] == 0
           and h1['truncated'] == 0 and h1['row_count'] == 30 and 'uid=42' in h1['key']
           and b'Rec 0' in h1['raw'] and b'Rec 29' in h1['raw'],
           f'the saved cache carries rows and first-page metadata with the account uid ({h1})')
    raw1 = h1['raw']

    page_click(m, 'btn_return')
    expect('Recommended Playlists' in paint_text(m), 'Back returns to the Recommendations menu')
    reqs_before = len(m.site.reqs)
    page_tap(m, text_y(m, 'Recommended Playlists'))
    expect('Rec 0' in paint_text(m), 'reopening paints cached rows immediately')
    quiet(m, label='online cache hit')
    off = 400
    m.props[(m.sv, 'yoffset')] = off
    scroll_to(m, off)
    expect(step_job(m) == 0 and len(m.site.reqs) == reqs_before,
           'a cache hit within the TTL queues no background refresh')
    page_click(m, 'btn_more')
    expect(vis(m, 'vs_card') == (1, 1) and vis(m, 'rp_card') == (0, 0)
           and step_job(m) == 0 and len(m.site.reqs) == reqs_before,
           'a sortable list "..." opens the sort card, not the account popup, and keeps its cache hit quiet within the TTL')
    page_click(m, 'vs_scrim')
    expect(vis(m, 'vs_card') == (0, 0), 'the scrim closes the list card')
    m.props[(m.sv, 'yoffset')] = off
    scroll_to(m, off)
    page_tick(m)
    expect(m.fs[p1] == raw1 and not any(NE_LIST_DIR in str(c) for c in m.calls),
           'an equal background result does not rewrite the cache file')
    expect(m.props.get((m.sv, 'yoffset')) == off and any(x.startswith('Rec ') for x in paint_text(m, off)),
           f'an equal refresh keeps cached rows and scroll offset ({m.props.get((m.sv, "yoffset"))})')
    quiet(m, off, 'equal refresh')

    page_click(m, 'btn_return')
    rows_b = [{'id': 200 + i, 'name': f'Fresh {i}', 'copywriter': f'New {i}', 'picUrl': f'https://p1.music.126.net/n{i}'} for i in range(10)]
    state['rec'] = rows_b
    m.wall += NE_LIST_TTL_S + 1   # expire the cache TTL
    page_tap(m, text_y(m, 'Recommended Playlists'))
    expect('Rec 0' in paint_text(m), 'the expired cache still shows cached rows before the refresh lands')
    m.props[(m.sv, 'yoffset')] = off
    scroll_to(m, off)
    expect(step_job(m) == 1, 'the changed background request runs after the TTL')
    page_tick(m)
    t = paint_text(m)
    expect('Fresh 0' in t and 'Rec 0' not in t and sum(x.startswith('Fresh ') for x in t) >= 4,
           f'a different refresh replaces the rows ({t[:8]})')
    h2 = _list_cache_info(m, p1)
    expect(h2['raw'] != raw1 and h2['first_n'] == 10 and h2['first_more'] == 0 and h2['row_count'] == 10
           and b'Fresh 0' in h2['raw'] and b'Fresh 9' in h2['raw'] and b'Rec 0' not in h2['raw'],
           f'a different refresh rewrites the cache ({h2["first_n"]}, {h2["row_count"]})')
    h = m.props.get((m.sv, 'virtual_h'), 0)
    want = max(0, h - O['GRID_VIEW_H'])
    expect(want > 0 and m.props.get((m.sv, 'yoffset')) == min(off, want),
           f'the different refresh clamps the old scroll offset instead of forcing top ({m.props.get((m.sv, "yoffset"))} -> {min(off, want)})')
    quiet(m, label='different refresh')

    # ---- artist filter keys, chart list keys and My Created/Subscribed filter keys stay separate
    def artist_rows(i, prefix):
        return {'id': 3000 + i, 'name': f'{prefix} {i}', 'alias': [f'Alias {i}'], 'img1v1Url': f'https://p2.music.126.net/ar{i}.jpg'}

    def artist_route(req, form):
        area = form.get('area', '-1')
        prefix = 'CN Artist' if area == '7' else 'All Artist'
        return _body({'code': 200, 'more': False, 'artists': [artist_rows(i, prefix) for i in range(10)]})

    font = Ttf(os.path.join(WORK, 'rootfs/release/assets/default/raw/fonts/default.ttf'))

    def open_artists(state_):
        mm = page_m(_artist_route(state_), logged=True)
        chip_on, chip_off = mm.widgets['label_chip_on'], mm.widgets['label_chip_off']
        mm.measure_w = lambda w, tt: StbText(font, 16).layout(tt)[1] if w in (chip_on, chip_off) else len(tt) * 8
        page_open(mm)
        expect(step_job(mm) == 1, 'the artist test account request runs')
        page_tick(mm)
        _drain_likes(mm)
        page_tap(mm, text_y(mm, 'Artists'))
        return mm

    def tap_artist_chip(mm, label, row):
        texts, _, _, _ = page_paint(mm)
        for tt, (x, y, w, hh) in texts:
            if tt == label and ((row == 0 and y < 81) or (row == 1 and 81 <= y < 110) or (row == 2 and y >= 110)):
                page_tap(mm, y + hh // 2, x=x + w // 2)
                return
        raise AssertionError(f'no artist chip {label!r} in row {row}')

    ma = open_artists({'artist_list': artist_route})
    expect(step_job(ma) == 1, 'the All artists request runs')
    page_tick(ma)
    expect('All Artist 0' in paint_text(ma) and len(_list_files(ma)) == 1, 'the All artist list saves its cache')
    all_file = _list_files(ma)[0]
    all_info = _list_cache_info(ma, all_file)
    expect('uid=' not in all_info['key'], 'public artist keys omit the account uid')
    tap_artist_chip(ma, 'Chinese', 0)
    expect(step_job(ma) == 1, 'the Chinese artist request runs')
    page_tick(ma)
    expect('CN Artist 0' in paint_text(ma) and len(_list_files(ma)) == 2, 'a different artist filter writes a separate cache file')
    cn_file = next(p for p in _list_files(ma) if p != all_file)
    cn_info = _list_cache_info(ma, cn_file)
    expect(cn_info['key'] != all_info['key'] and 'uid=' not in cn_info['key']
           and b'All Artist 0' in all_info['raw'] and b'CN Artist 0' in cn_info['raw'],
           'artist filter caches have distinct public keys and their filtered rows')
    ma.wifi = 0
    art_reqs = len(ma.site.reqs)
    page_tap(ma, text_y(ma, 'CN Artist 0'))
    page_click(ma, 'btn_return')
    expect('CN Artist 0' in paint_text(ma), 'Back to the Chinese artist list paints its cached rows offline')
    quiet(ma, label='artist filter offline cache')
    expect(step_job(ma) == 0 and len(ma.site.reqs) == art_reqs, 'the offline artist cache hit queues no network request')

    mc = _open_logged(_charts_route())
    enter(mc, 'Charts', 'Official Charts')
    expect(step_job(mc) == 1, 'the Official Charts request runs')
    page_tick(mc)
    page_click(mc, 'btn_return')
    page_tap(mc, text_y(mc, 'Other Charts'))
    expect(step_job(mc) == 1, 'the Other Charts request runs')
    page_tick(mc)
    cfiles = _list_files(mc)
    expect(len(cfiles) == 2, f'Official and Other Charts save separate cache files ({cfiles})')
    cinfo = [_list_cache_info(mc, p) for p in cfiles]
    expect(cinfo[0]['key'] != cinfo[1]['key'] and all('uid=' not in c['key'] for c in cinfo)
           and any('飙升榜'.encode() in c['raw'] and '民谣榜'.encode() not in c['raw'] for c in cinfo)
           and any('民谣榜'.encode() in c['raw'] and '飙升榜'.encode() not in c['raw'] for c in cinfo),
           'chart main and other keys separate their filtered lists without a uid')

    mm = _open_logged(_page_route())
    enter(mm, 'My Music', 'Created Playlists')
    expect(step_job(mm) == 1, 'the Created Playlists request runs')
    page_tick(mm)
    created_file = _list_files(mm)[0]
    created_info = _list_cache_info(mm, created_file)
    expect(b'Created 2' in created_info['raw'] and b'Liked' in created_info['raw'] and b'Fav' not in created_info['raw']
           and 'uid=42' in created_info['key'],
           'Created Playlists caches its owned rows under an account key')
    page_click(mm, 'btn_return')
    page_tap(mm, text_y(mm, 'Subscribed Playlists'))
    expect(step_job(mm) == 1, 'the Subscribed Playlists request runs')
    page_tick(mm)
    sfiles = _list_files(mm)
    expect(len(sfiles) == 2, 'Created and Subscribed Playlists use separate cache files')
    sub_file = next(p for p in sfiles if p != created_file)
    sub_info = _list_cache_info(mm, sub_file)
    expect(sub_info['key'] != created_info['key'] and b'Fav' in sub_info['raw']
           and b'Created 2' not in sub_info['raw'] and 'uid=42' in sub_info['key'],
           'Subscribed Playlists caches its subscribed rows under a distinct account key')

    # ---- offline hit is quiet and blocks paging; offline miss keeps the error path; refresh failure keeps cache
    mo = _open_logged(_charts_route())
    enter(mo, 'Charts', 'Official Charts')
    expect(step_job(mo) == 1, 'the chart list loads before going offline')
    page_tick(mo)
    pchart = _list_files(mo)[0]
    chart_raw = bytes(mo.fs[pchart])
    net_before = len(mo.site.reqs)
    mo.wifi = 0
    page_click(mo, 'btn_return')
    page_tap(mo, text_y(mo, 'Official Charts'))
    expect('飙升榜' in paint_text(mo), 'offline cache hit paints the chart rows immediately')
    quiet(mo, label='offline chart hit')
    expect(step_job(mo) == 0 and len(mo.site.reqs) == net_before and mo.fs[pchart] == chart_raw,
           'offline guard failure keeps the cache quietly with no network or rewrite')
    page_tick(mo)
    expect('飙升榜' in paint_text(mo) and 'Loading…' not in paint_text(mo), 'an offline stale tick keeps rows with no loading/footer')
    page_click(mo, 'btn_return')
    page_tap(mo, text_y(mo, 'Other Charts'))
    expect(mo.props.get((mo.widgets['label_status'], 'visible')) == 1 and mo.wtext.get(mo.widgets['label_status']) == 'No Wi-Fi'
           and not any(x in paint_text(mo) for x in OTHER_CHART_NAMES) and len(_list_files(mo)) == 1,
           'an offline cache miss keeps the existing No Wi-Fi error and writes no cache')

    # refresh failure with a cached list keeps rows with no error/status and no cache change
    offstate = {}
    mf = _open_logged(_charts_route(offstate))
    enter(mf, 'Charts', 'Official Charts')
    expect(step_job(mf) == 1, 'the refresh-failure chart list loads online')
    page_tick(mf)
    pfail = _list_files(mf)[0]
    rawfail = bytes(mf.fs[pfail])
    offstate['toplist_answer'] = {'rc': 0, 'code': 500, 'body': b''}
    page_click(mf, 'btn_return')
    mf.wall += NE_LIST_TTL_S + 1
    page_tap(mf, text_y(mf, 'Official Charts'))
    expect('飙升榜' in paint_text(mf), 'the cached chart shows before its failing refresh')
    quiet(mf, label='before refresh failure')
    expect(step_job(mf) == 1, 'the failing refresh request runs')
    page_tick(mf)
    expect('飙升榜' in paint_text(mf) and mf.fs[pfail] == rawfail,
           'a failed background refresh keeps cached rows and the cache bytes')
    quiet(mf, label='after refresh failure')

    # ---- paged list: accumulated cache/offline, stale paging suppression, equal resume, append update, different reset
    def pl(i, prefix='PL'):
        return {'id': i, 'name': f'{prefix} {i}', 'userId': 42, 'subscribed': False, 'specialType': 0,
                'trackCount': 1, 'picUrl': f'https://p1.music.126.net/{i}'}

    def pl_page(rows, more):
        return _body({'code': 200, 'more': more, 'playlist': rows})

    pages = {0: pl_page([pl(i) for i in range(1, 51)], True),
             50: pl_page([pl(51), pl(52)], True)}
    pcalls = []
    pstate = {}

    def pl_route(req):
        url, form = req['url'], form_dict(req)
        if url.endswith('/api/user/playlist'):
            off = int(form.get('offset', '0'))
            pcalls.append((off, form))
            v = pages.get(off)
            if callable(v): v = v(req, form)
            if v is None: v = pl_page([], False)
            return v
        return pstate.get('base', _page_route())(req)

    pstate['base'] = _page_route()
    mp = _open_logged(pl_route)
    enter(mp, 'My Music', 'Created Playlists')
    expect(step_job(mp) == 1, 'the first paged list request runs')
    page_tick(mp)
    scroll_bottom(mp)
    page_tick(mp)
    expect(pcalls and pcalls[-1][0] == 0, 'scrolling queues the next page without sending it yet')
    expect(step_job(mp) == 1 and pcalls[-1][0] == 50, 'the second page request uses offset 50')
    page_tick(mp)
    pp1 = _list_files(mp)[0]
    pinfo_before = _list_cache_info(mp, pp1)
    expect(pinfo_before['row_count'] == 50,
           f'the paging append is deferred (the cached file still has the first page: {pinfo_before["row_count"]})')

    mp.wifi = 0
    page_click(mp, 'btn_return')   # leaving flushes the deferred append
    pinfo = _list_cache_info(mp, pp1)
    expect(pinfo['first_n'] == 50 and pinfo['first_more'] == 1 and pinfo['more'] == 1
           and pinfo['offset'] == 52 and pinfo['row_count'] == 52
           and b'PL 1' in pinfo['raw'] and b'PL 52' in pinfo['raw'],
           f'leaving saves the accumulated cache with first-page metadata and both pages ({pinfo["first_n"]}, {pinfo["offset"]}, {pinfo["row_count"]})')
    praw = pinfo['raw']
    nreqs = len(mp.site.reqs)
    page_tap(mp, text_y(mp, 'Created Playlists'))
    offb = scroll_bottom(mp)
    expect('PL 52' in paint_text(mp, offb) and 'PL 1' in paint_text(mp), 'offline paged cache displays both pages immediately')
    quiet(mp, offb, 'offline paged hit')
    page_tick(mp)
    expect(step_job(mp) == 0 and len(mp.site.reqs) == nreqs and mp.fs[pp1] == praw,
           'offline paging is suppressed and keeps the cache bytes')
    expect('Loading…' not in paint_text(mp, offb) and "Can't connect" not in paint_text(mp, offb),
           'offline paged cache shows no footer loading or error')
    mp.clock += 5000; mp.calls = []; page_tick(mp)
    expect(not any(c[0] == 'get_wifisignal' for c in mp.calls) and len(mp.site.reqs) == nreqs,
           'cached offline paging does not retry every 5 s')

    mp.wifi = 4
    mp.wall += NE_LIST_TTL_S + 1
    page_click(mp, 'btn_return')
    page_tap(mp, text_y(mp, 'Created Playlists'))
    expect('PL 1' in paint_text(mp), 'online reopen shows the cached first page before refreshing')
    offp = scroll_bottom(mp)
    expect('PL 52' in paint_text(mp, offp), 'online reopen shows the accumulated second cached page before refreshing')
    page_tick(mp)
    expect(step_job(mp) == 1 and pcalls[-1][0] == 0, 'the background first-page refresh runs after the TTL')
    expect(step_job(mp) == 0 and len(pcalls) == 3,
           'stale/refreshing paging is blocked while the refresh result is pending')
    page_tick(mp)
    expect(mp.fs[pp1] == praw and 'PL 52' in paint_text(mp, scroll_bottom(mp)),
           'an equal first-page refresh keeps the cached multi-page rows and bytes')
    pages[52] = pl_page([pl(53)], False)
    expect(step_job(mp) == 1 and pcalls[-1][0] == 52,
           'after an equal refresh paging resumes from the cached next offset 52')
    page_tick(mp)
    mp.clock += 2000
    page_tick(mp)
    h3 = _list_cache_info(mp, pp1)
    expect(h3['first_n'] == 50 and h3['first_more'] == 1 and h3['more'] == 0
           and h3['offset'] == 53 and h3['row_count'] == 53
           and b'PL 53' in h3['raw'] and b'PL 1' in h3['raw'],
           f'an appended page saves the full cache after the throttle, preserving first-page metadata ({h3["offset"]}, {h3["row_count"]})')
    expect('PL 53' in paint_text(mp, scroll_bottom(mp)), 'the appended third page paints at the bottom')

    mp.wall += NE_LIST_TTL_S + 1
    page_click(mp, 'btn_return')
    pages[0] = pl_page([pl(200 + i, 'New') for i in range(3)], True)
    page_tap(mp, text_y(mp, 'Created Playlists'))
    expect('PL 1' in paint_text(mp) and 'New 200' not in paint_text(mp), 'the old cached list shows before a different refresh')
    expect(step_job(mp) == 1, 'the different first-page refresh runs')
    page_tick(mp)
    h4 = _list_cache_info(mp, pp1)
    expect('New 200' in paint_text(mp) and h4['first_n'] == 3 and h4['first_more'] == 1
           and h4['more'] == 1 and h4['offset'] == 3 and h4['row_count'] == 3
           and b'PL 52' not in h4['raw'] and b'PL 53' not in h4['raw'],
           f'a different first page replaces the list, resets paging and updates the cache ({h4["offset"]}, {h4["row_count"]})')
    scroll_bottom(mp)
    page_tick(mp)
    pages[3] = pl_page([], False)
    expect(step_job(mp) == 1 and pcalls[-1][0] == 3,
           f'paging after a different refresh starts at the fresh next offset ({pcalls[-1][0]})')
    page_tick(mp)

    # ---- failed append preserves rows/cache and footer retry; save failure ignored
    tries = {'n': 0}
    pages2 = {0: pl_page([pl(i) for i in range(1, 51)], True)}

    def pl_route2(req):
        url, form = req['url'], form_dict(req)
        if url.endswith('/api/user/playlist'):
            off = int(form.get('offset', '0'))
            if off == 50:
                tries['n'] += 1
                return {'rc': 0, 'code': 500, 'body': b''} if tries['n'] == 1 else pl_page([pl(51)], False)
            return pages2.get(off, pl_page([], False))
        return _page_route()(req)

    mx = _open_logged(pl_route2)
    enter(mx, 'My Music', 'Created Playlists')
    expect(step_job(mx) == 1, 'the failed-append list loads')
    page_tick(mx)
    px = _list_files(mx)[0]
    rawx = bytes(mx.fs[px])
    scroll_bottom(mx)
    page_tick(mx)
    expect(step_job(mx) == 1, 'the failing next page request runs')
    page_tick(mx)
    hx = mx.props.get((mx.sv, 'virtual_h'), 0)
    footer = max(0, hx - O['GRID_VIEW_H'])
    expect("Can't connect" in paint_text(mx, footer) and mx.fs[px] == rawx,
           'a failed append keeps rows and the existing cache bytes with a retry footer')
    err_y = text_y(mx, "Can't connect", off=footer)
    page_tap(mx, err_y, off=footer)
    expect(step_job(mx) == 1, 'tapping the footer retries the same page')
    page_tick(mx)
    mx.clock += 2000; page_tick(mx)
    hx2 = _list_cache_info(mx, px)
    expect('PL 51' in paint_text(mx, scroll_bottom(mx)) and hx2['row_count'] == 51 and b'PL 51' in hx2['raw'],
           'the retried append succeeds and saves the full accumulated cache after the throttle')
    raw_after_retry = bytes(mx.fs[px])

    # a failed cache save still updates the UI without an error
    mx.fail.add(('write', px + '.tmp'))
    pages2[0] = pl_page([pl(100 + i, 'SavedFail') for i in range(2)], False)
    mx.wall += NE_LIST_TTL_S + 1
    page_click(mx, 'btn_return')
    page_tap(mx, text_y(mx, 'Created Playlists'))
    expect(step_job(mx) == 1, 'the save-failure refresh runs')
    page_tick(mx)
    expect('SavedFail 100' in paint_text(mx) and mx.fs[px] == raw_after_retry, 'the UI updates even when the cache save fails')
    quiet(mx, label='save failure ignored')
    mx.fail.discard(('write', px + '.tmp'))
    mx.clock += 2000; page_tick(mx)
    hretry = _list_cache_info(mx, px)
    expect(b'SavedFail 100' in hretry['raw'] and hretry['row_count'] == 2,
           'a failed list cache save retries after the card becomes writable')

    # ---- corrupt cache is a miss, unlinked, and replaced by the online response
    cs = {'rec': rows_a[:2]}
    cb = _page_route(cs)

    def corrupt_route(req):
        if req['url'].endswith('/api/personalized/playlist'):
            return _body({'code': 200, 'result': cs['rec']})
        return cb(req)

    mcor = _open_logged(corrupt_route)
    enter(mcor, 'Recommendations', 'Recommended Playlists')
    expect(step_job(mcor) == 1, 'the corrupt-cache list loads')
    page_tick(mcor)
    pc = _list_files(mcor)[0]
    mcor.fs[pc] = b'not a valid list cache\n'
    page_click(mcor, 'btn_return')
    page_tap(mcor, text_y(mcor, 'Recommended Playlists'))
    expect(mcor.props.get((mcor.widgets['label_status'], 'visible')) == 1
           and mcor.wtext.get(mcor.widgets['label_status']) == 'Loading…'
           and mcor.props.get((mcor.widgets['ne_spin'], 'visible')) == 1 and pc not in mcor.fs,
           'a corrupt cache is a miss and the bad file is unlinked')
    expect(step_job(mcor) == 1, 'the corrupt-cache list requests fresh rows')
    page_tick(mcor)
    expect('Rec 0' in paint_text(mcor) and pc in mcor.fs and mcor.fs[pc].startswith(b'M1NL3\t'),
           'the fresh response replaces the corrupt cache with a valid file')

    # ---- local like flag is UI-only: paging append saves cache and equal refresh keeps cached pages
    def prog(i):
        return {'id': 9000 + i, 'name': f'Ep {i}', 'mainTrackId': 1000 + i, 'duration': 60000,
                'coverUrl': f'https://p1.music.126.net/ep/{i}', 'radio': {'name': 'Podcast X', 'picUrl': 'https://p1.music.126.net/r/x'},
                'dj': {'nickname': 'DJ X'}}

    def prog_page(rows, more):
        return _body({'code': 200, 'more': more, 'programs': rows})

    prog_calls = []
    prog_pages = {0: prog_page([prog(i) for i in range(1, 51)], True), 50: prog_page([prog(51)], False)}

    def prog_route(req):
        url, form = req['url'], form_dict(req)
        if url.endswith('/api/djradio/get/subed'):
            return _body({'code': 200, 'djRadios': [{'id': 88, 'name': 'Podcast X', 'dj': {'nickname': 'DJ X'}, 'picUrl': 'https://p1.music.126.net/pod'}]})
        if url.endswith('/api/dj/program/byradio'):
            off = int(form.get('offset', '0'))
            prog_calls.append((off, form))
            v = prog_pages.get(off)
            return v if v is not None else prog_page([], False)
        return _page_route()(req)

    ml = _open_logged(prog_route)
    enter(ml, 'Podcasts', 'My Subscriptions')
    expect(step_job(ml) == 1, 'the subscriptions load for the like cache test')
    page_tick(ml)
    page_tap(ml, text_y(ml, 'Podcast X'))
    expect(step_job(ml) == 1, 'the program first page loads')
    page_tick(ml)
    pfile = next(p for p in _list_files(ml) if b'Ep 1' in ml.fs[p])
    praw0 = bytes(ml.fs[pfile])
    h0 = _list_cache_info(ml, pfile)
    expect(h0['row_count'] == 50 and h0['first_n'] == 50 and h0['first_more'] == 1 and 'Ep 1' in paint_text(ml),
           'the program list cache is saved before a local like')
    page_tap(ml, text_y(ml, 'Ep 1'), x=300)
    expect(ml.props.get((ml.widgets['rm_card'], 'visible')) == 1 and ml.wtext.get(ml.widgets['rm_label1']) == 'Like',
           'the program row sheet offers Like')
    page_click(ml, 'rm_item1')
    expect(ml.fs[pfile] == praw0, 'a local like does not rewrite the list cache immediately')
    expect(step_job(ml) == 1, 'the like request runs')
    page_tick(ml)
    scroll_bottom(ml)
    page_tick(ml)
    expect(step_job(ml) == 1 and prog_calls[-1][0] == 50, 'paging after a local like requests offset 50')
    page_tick(ml)
    ml.clock += 2000; page_tick(ml)
    h1 = _list_cache_info(ml, pfile)
    row_flags = int(h1['raw'].split(b'\n')[1].split(b'\t')[1])
    expect(h1['row_count'] == 51 and h1['first_n'] == 50 and h1['first_more'] == 1
           and b'Ep 51' in h1['raw'] and not (row_flags & 0x40) and h1['raw'] != praw0,
           f'a paging append after a local like saves the full cache with UI-only like bits masked ({row_flags})')
    praw1 = h1['raw']

    ml.wall += NE_LIST_TTL_S + 1
    page_click(ml, 'btn_return')
    expect('Podcast X' in paint_text(ml), 'Back to subscriptions before the equal program refresh')
    expect(step_job(ml) == 1, 'the stale subscriptions background refresh runs after Back')
    page_tick(ml)
    page_tap(ml, text_y(ml, 'Podcast X'))
    expect('Ep 1' in paint_text(ml), 'the reopened cached program list shows rows before refreshing')
    page_tap(ml, text_y(ml, 'Ep 2'), x=300)
    expect(ml.wtext.get(ml.widgets['rm_label1']) == 'Like', 'the second program row offers Like')
    page_click(ml, 'rm_item1')
    off2 = scroll_bottom(ml)
    expect('Ep 51' in paint_text(ml, off2), 'the cached second program page paints before the refresh')
    expect(step_job(ml) == 1 and prog_calls[-1][0] == 0, 'the program background refresh runs after a local like')
    page_tick(ml)
    expect(ml.fs[pfile] == praw1 and not any(NE_LIST_DIR in str(c) for c in ml.calls),
           'a local like does not make an equal program refresh rewrite the cache')
    expect('Ep 51' in paint_text(ml, off2) and ml.props.get((ml.sv, 'yoffset')) == off2,
           'an equal program refresh after a local like keeps cached pages and scroll')

    # ---- account API owner hooks: account/account_login/import write owner, change clears, logout clears
    ma = api_m([_profile(uid='42')], jar='MUSIC_U=token; __csrf=csrf')
    expect(_list_owner_get(ma) == (0, '') and not _list_files(ma), 'the API account test starts without owner or lists')
    expect(s32(ma.call(PSYMS['ne_api_account'], a0=5, count=2_000_000)) == NE_OK and step_job(ma) == 1, 'the account job runs')
    res = api_take(ma)
    expect(res and res['kind'] == K_ACCOUNT and res['code'] == NE_OK and res['uid'] == '42'
           and ma.fs.get(NE_LIST_OWNER) == b'42\n' and _list_owner_get(ma) == (1, '42'),
           'a successful account response writes the owner uid')
    expect(_list_save(ma, 'acct:old', _list_write(ma, [{'id': '1', 'title': 'Old'}], first_n=1)) == 0, 'old account cache saved')
    ma.site.answers = [_profile(uid='43')]
    _list_sync_dir(ma)
    expect(s32(ma.call(PSYMS['ne_api_account_login'], a0=6, count=2_000_000)) == NE_OK and step_job(ma) == 1, 'the account_login job runs')
    res = api_take(ma)
    expect(res and res['kind'] == K_ACCOUNT_LOGIN and res['code'] == NE_OK and res['uid'] == '43'
           and ma.fs.get(NE_LIST_OWNER) == b'43\n' and _list_file('acct:old') not in ma.fs,
           'account_login with a new uid clears the old list cache and writes the new owner')
    expect(_list_save(ma, 'acct:import', _list_write(ma, [{'id': '2', 'title': 'Import'}], first_n=1)) == 0, 'import account cache saved')
    ma.fs[NE_IMPORT] = b'Cookie: MUSIC_U=imported; __csrf=ic\r\n'
    ma.site.answers = [_profile(uid='44')]
    _list_sync_dir(ma)
    expect(s32(ma.call(PSYMS['ne_api_import'], a0=7, count=2_000_000)) == NE_OK and step_job(ma) == 1, 'the import job runs')
    res = api_take(ma)
    expect(res and res['kind'] == K_IMPORT and res['code'] == NE_OK and res['uid'] == '44'
           and ma.fs.get(NE_LIST_OWNER) == b'44\n' and _list_file('acct:import') not in ma.fs and NE_IMPORT not in ma.fs,
           'a successful import changes owner, clears old lists and deletes the import file')
    expect(_list_save(ma, 'acct:logout', _list_write(ma, [{'id': '3', 'title': 'Logout'}], first_n=1)) == 0, 'logout account cache saved')
    _list_sync_dir(ma)
    expect(s32(ma.call(PSYMS['ne_api_logout'], a0=8, count=2_000_000)) == NE_OK and step_job(ma) == 1, 'the logout job runs')
    res = api_take(ma)
    expect(res and res['kind'] == K_LOGOUT and res['code'] == NE_OK and NE_COOKIE not in ma.fs
           and _list_file('acct:logout') not in ma.fs and NE_LIST_OWNER not in ma.fs and not _list_files(ma),
           'API logout clears the cookie, list files and owner without a browse window')
    st_logout = _list_write(ma, [{'id': '4', 'title': 'After logout'}], first_n=1)
    logout_key = 'kind=1;scope=1;id=;area=-1;type=-1;init=-1;uid=44'
    expect(_list_save(ma, logout_key, st_logout) == -1 and _list_file(logout_key) not in ma.fs,
           'after logout an old account uid key cannot recreate a cache file')
    expect(_list_save(ma, 'kind=16;scope=12;id=;area=-1;type=-1;init=-1', st_logout) == 0,
           'a public key still saves after logout')

    # ---- offline startup uses persisted owner; a different uid misses; owner change/UI logout clear lists
    uidbase = {}

    def uid_route(uid):
        b = _page_route(uidbase)
        def ans(req):
            if req['url'].endswith('/api/nuser/account/get'):
                return _profile(uid=uid)
            return b(req)
        return ans

    def no_uid_route(req):
        if req['url'].endswith('/api/nuser/account/get'):
            return {'rc': 0, 'code': 500, 'body': b''}
        return _page_route()(req)

    mnu = page_m(no_uid_route, logged=True)
    expect(page_open(mnu) == 0 and step_job(mnu) == 1, 'the failing account request runs')
    page_tick(mnu)
    page_tap(mnu, text_y(mnu, 'Recommendations'))
    page_tap(mnu, text_y(mnu, 'Recommended Playlists'))
    expect(mnu.props.get((mnu.widgets['label_status'], 'visible')) == 1
           and mnu.wtext.get(mnu.widgets['label_status']) == 'Loading…', 'an account list without a uid keeps the normal loading flow')
    expect(step_job(mnu) == 1, 'the account list without a uid requests rows')
    page_tick(mnu)
    expect('Daily 推荐' in paint_text(mnu) and not _list_files(mnu) and NE_LIST_OWNER not in mnu.fs,
           'an account list without a memory/owner uid is served normally and never read or cached')

    m1 = _open_logged(uid_route('42'))
    enter(m1, 'Recommendations', 'Recommended Playlists')
    expect(step_job(m1) == 1, 'the owner test list loads online')
    page_tick(m1)
    owner_files = _list_files(m1)
    expect(m1.fs.get(NE_LIST_OWNER) == b'42\n' and len(owner_files) == 1, 'the online account saved owner 42 and one list file')
    owner_raw = bytes(m1.fs[owner_files[0]])
    m2 = page_m(uid_route('42'), logged=True)
    m2.fs = dict(m1.fs)
    m2.wifi = 0
    expect(page_open(m2) == 0, 'the offline family page opens with the saved cookie and owner')
    page_tap(m2, text_y(m2, 'Recommendations'))
    page_tap(m2, text_y(m2, 'Recommended Playlists'))
    expect('Daily 推荐' in paint_text(m2) and not m2.site.reqs, 'offline startup loads the account list using the persisted owner uid')
    quiet(m2, label='offline owner cache')
    m3 = page_m(uid_route('43'), logged=True)
    m3.fs = dict(m1.fs)
    m3.fs[NE_LIST_OWNER] = b'43\n'
    m3.wifi = 0
    expect(page_open(m3) == 0, 'the different-owner offline page opens')
    page_tap(m3, text_y(m3, 'Recommendations'))
    page_tap(m3, text_y(m3, 'Recommended Playlists'))
    expect(m3.props.get((m3.widgets['label_status'], 'visible')) == 1 and m3.wtext.get(m3.widgets['label_status']) == 'No Wi-Fi'
           and 'Daily 推荐' not in paint_text(m3) and m1.fs[owner_files[0]] == owner_raw and not m3.site.reqs,
           'a different uid does not hit the old account cache and leaves its file untouched')

    m4 = page_m(uid_route('43'), logged=True)
    m4.fs = dict(m1.fs)
    _list_sync_dir(m4)
    expect(page_open(m4) == 0 and step_job(m4) == 1, 'a new session account request runs')
    page_tick(m4)
    expect(m4.fs.get(NE_LIST_OWNER) == b'43\n' and not _list_files(m4),
           'an existing-session account response for a new uid clears the old list files and updates the owner')

    # ---- importing another account while logged in resets the open browse page and its uid
    acct = {'uid': '42', 'nick': 'Nick'}

    def switch_route(req):
        if req['url'].endswith('/api/nuser/account/get'):
            return _profile(uid=acct['uid'], nick=acct['nick'])
        return _page_route()(req)

    mi = _open_logged(switch_route)
    enter(mi, 'Recommendations', 'Recommended Playlists')
    expect(step_job(mi) == 1, 'the pre-import account list loads')
    page_tick(mi)
    pre_import = _list_files(mi)
    expect(len(pre_import) == 1 and 'uid=42' in _list_cache_info(mi, pre_import[0])['key'],
           'the pre-import list is cached for uid 42')
    mi.fs[NE_IMPORT] = b'Cookie: MUSIC_U=imported; __csrf=ic\r\n'
    acct['uid'], acct['nick'] = '43', 'NewNick'
    _list_sync_dir(mi)
    expect(s32(mi.call(PSYMS['ne_api_import'], a0=11, count=2_000_000)) == NE_OK and step_job(mi) == 1,
           'importing another account while logged in runs')
    expect(mi.fs.get(NE_LIST_OWNER) == b'43\n' and not _list_files(mi),
           'importing another account updates the owner and clears the old list files')
    page_tick(mi)
    t = paint_text(mi)
    expect('Recommendations' in t and 'Daily 推荐' not in t and 'NewNick' not in t,
           f'an auth generation change returns the open browse page to root and reloads the account ({t[:8]})')
    expect(step_job(mi) == 1, 'the post-import account request runs')
    page_tick(mi)
    _drain_likes(mi)
    expect('NewNick' in paint_text(mi), 'the browse page shows the imported account after its account response')
    enter(mi, 'Recommendations', 'Recommended Playlists')
    expect(mi.props.get((mi.widgets['label_status'], 'visible')) == 1
           and mi.wtext.get(mi.widgets['label_status']) == 'Loading…' and not _list_files(mi),
           'the imported account misses the old account cache')
    expect(step_job(mi) == 1, 'the post-import account list request runs')
    page_tick(mi)
    new_files = _list_files(mi)
    expect('Daily 推荐' in paint_text(mi) and len(new_files) == 1 and 'uid=43' in _list_cache_info(mi, new_files[0])['key'],
           'the imported account saves its list under the new uid key')

    acct_fg = {'uid': '44', 'nick': 'FgNick'}

    def switch_route_fg(req):
        if req['url'].endswith('/api/nuser/account/get'):
            return _profile(uid=acct_fg['uid'], nick=acct_fg['nick'])
        return _page_route()(req)

    mfg = _open_logged(switch_route_fg)
    enter(mfg, 'Recommendations', 'Recommended Playlists')
    expect(step_job(mfg) == 1, 'the foreground pre-import list loads')
    page_tick(mfg)
    mfg.fs[NE_IMPORT] = b'Cookie: MUSIC_U=imported; __csrf=ic\r\n'
    acct_fg['uid'], acct_fg['nick'] = '45', 'FgNew'
    _list_sync_dir(mfg)
    expect(s32(mfg.call(PSYMS['ne_api_import'], a0=12, count=2_000_000)) == NE_OK and step_job(mfg) == 1,
           'foreground import of another account runs')
    fn, fctx = mfg.bound[(mfg.window, O['EVT_WINDOW_TO_FG'])]
    mfg.call(fn, a0=fctx, a1=0, count=120_000_000)
    t = paint_text(mfg)
    expect('Recommendations' in t and 'Daily 推荐' not in t and 'FgNew' not in t and mfg.fs.get(NE_LIST_OWNER) == b'45\n',
           'a foreground auth generation change resets the browse page to the new account')
    expect(step_job(mfg) == 1, 'the foreground post-import account request runs')
    page_tick(mfg)
    _drain_likes(mfg)
    expect('FgNew' in paint_text(mfg), 'the foreground browse page shows the imported account')

    mfall = _open_logged(uid_route('42'))
    enter(mfall, 'Recommendations', 'Recommended Playlists')
    expect(step_job(mfall) == 1, 'the UI logout fallback list loads')
    page_tick(mfall)
    _list_sync_dir(mfall)
    mfall.fail.add(('opendir', NE_LIST_DIR))
    expect(s32(mfall.call(PSYMS['ne_api_logout'], a0=9, count=2_000_000)) == NE_OK and step_job(mfall) == 1,
           'logout runs while the cache directory listing is unavailable')
    mfall.fail.discard(('opendir', NE_LIST_DIR))
    expect(mfall.call(PSYMS['ne_api_logged_in'], count=1_000_000) == 0 and _list_files(mfall),
           'the logout cleared the in-memory session while list files remain for the UI fallback')
    page_tick(mfall)
    expect('Sign in to NetEase Cloud Music' in paint_text(mfall) and not _list_files(mfall)
           and NE_LIST_OWNER not in mfall.fs, 'a logged true->false tick transition clears the list cache and owner')

    mfgo = _open_logged(uid_route('42'))
    enter(mfgo, 'Recommendations', 'Recommended Playlists')
    expect(step_job(mfgo) == 1, 'the foreground logout fallback list loads')
    page_tick(mfgo)
    _list_sync_dir(mfgo)
    mfgo.fail.add(('opendir', NE_LIST_DIR))
    expect(s32(mfgo.call(PSYMS['ne_api_logout'], a0=10, count=2_000_000)) == NE_OK and step_job(mfgo) == 1,
           'foreground logout runs while the cache listing is unavailable')
    mfgo.fail.discard(('opendir', NE_LIST_DIR))
    expect(mfgo.call(PSYMS['ne_api_logged_in'], count=1_000_000) == 0 and _list_files(mfgo),
           'foreground logout cleared the session while list files remain')
    fn, fctx = mfgo.bound[(mfgo.window, O['EVT_WINDOW_TO_FG'])]
    mfgo.call(fn, a0=fctx, a1=0, count=120_000_000)
    expect('Sign in to NetEase Cloud Music' in paint_text(mfgo) and not _list_files(mfgo)
           and NE_LIST_OWNER not in mfgo.fs, 'a foreground logged true->false transition clears the list cache and owner')


NE_STREAM_CTL = '/tmp/m1plus-stream-cache'
NE_STREAM_DIR = '/mnt/mmc/.m1plus/ne-stream'
STREAMTAP_FILE_MAX = 512 << 20
STREAMTAP_TOTAL_MAX = 2 << 30
NE_AUDIO_FILE_MAX = 512 << 20
STREAMTAP_CTL_SIZE = 84
STREAMTAP_DONE_SIZE = 532


class StreamMachine(Machine):
    """The cache machine with a controllable Radio running flag (patch/radio.c rd_running)."""
    def _hook(self, u, address, size, _):
        if self.handlers.get(address) == 'rd_running':
            self.calls.append(('rd_running',))
            u.reg_write(UC_MIPS_REG_V0, getattr(self, 'radio', 0) & 0xffffffff)
            u.reg_write(UC_MIPS_REG_PC, u.reg_read(UC_MIPS_REG_RA))
            return
        return super()._hook(u, address, size, _)


def _stream_m(answers=None):
    m = _ne_cache_m(answers, cls=StreamMachine)
    if 'rd_running' in PSYMS: m.handlers[PSYMS['rd_running']] = 'rd_running'
    return m


def _st_hash(s):
    h = 2166136261
    for b in s.encode('utf-8'):
        h = ((h ^ b) * 16777619) & 0xffffffff
    return h


def _stream_ctl(m):
    raw = m.fs.get(NE_STREAM_CTL)
    return struct.unpack('<8sIII64s', raw) if raw is not None and len(raw) == STREAMTAP_CTL_SIZE else None


def _stream_done(m, url, gen, size, magic=b'M1SD001\0', url_text=None, hash_=None):
    h = _st_hash(url) if hash_ is None else hash_
    text = url if url_text is None else url_text
    raw = struct.pack('<8sIII512s', magic, h & 0xffffffff, gen & 0xffffffff, size & 0xffffffff, text.encode()[:511])
    assert len(raw) == STREAMTAP_DONE_SIZE
    b = m.alloc(STREAMTAP_DONE_SIZE); m.u.mem_write(b, raw)
    return b


def _stream_paths(url, gen):
    h = _st_hash(url)
    stem = f'{NE_STREAM_DIR}/{h:08x}-{gen:08x}'
    return stem + '.part', stem + '.done'


def _adopt_stream(m, meta, url, done, part, done_path):
    return _s32(_call5(m, PSYMS['ne_cache_adopt_stream'], meta, m.cstr(url), done, m.cstr(part), m.cstr(done_path)))


def _stream_put(m, path, data):
    """Write a file into the machine card fs and its directory listing (so opendir/readdir and unlink see it)."""
    m.fs[path] = data
    m.present.add(path)
    parent, name = path.rsplit('/', 1)
    entries = m.listing.setdefault(parent, [])
    if not any(e[0] == name for e in entries):
        entries.append((name, 8))


def _stream_done_raw(url, gen, size, magic=b'M1SD001\0', hash_=None, url_text=None):
    h = _st_hash(url) if hash_ is None else hash_
    text = url if url_text is None else url_text
    return struct.pack('<8sIII512s', magic, h & 0xffffffff, gen & 0xffffffff, size & 0xffffffff, text.encode()[:511])


def _stream_watch_ids(m):
    n = s32(m.call(PSYMS['ne_play_stream_watch_count'], count=1_000_000))
    return [m.call(PSYMS['ne_play_stream_watch_id'], a0=i, count=1_000_000) for i in range(max(0, n))]


def _stream_start(m, ids, start=0, now=1000):
    rows = _rows_buf(m, _specs(ids))
    r = _s32(m.call(PSYMS['ne_play_start'], a0=rows, a1=len(ids), a2=start, a3=0, count=20_000_000))
    assert r == 0, f'ne_play_start failed ({r})'
    assert m.call(PSYMS['ne_api_step'], count=200_000_000) == 1
    m.thread = None
    m.call(PSYMS['ne_play_step'], a0=now, count=80_000_000)
    assert m.played is not None
    return m.played[0]


def stream_cache_tests(ctx):
    """Demo stream tap control lifecycle (patch/nestream.c) and cache adoption (patch/neaudio.c)."""
    expect = ctx.expect
    one_mib = 1 << 20

    # control file lifecycle
    m = _stream_m(); m.free_mb = 512
    stale = f'{NE_STREAM_DIR}/old.part'
    m.fs[stale] = b'old'
    m.listing[NE_STREAM_DIR] = [('old.part', 8), ('.', 4), ('..', 4)]
    expect(s32(m.call(PSYMS['ne_stream_enable'], count=5_000_000)) == 1,
           'While Playing with card, Wi-Fi, CA and clock enables the stream tap')
    ctl = _stream_ctl(m)
    expect(ctl is not None and ctl[0] == b'M1ST001\0' and ctl[1] != 0 and ctl[4].split(b'\0', 1)[0] == b'music.126.net'
           and ctl[2] <= STREAMTAP_FILE_MAX and ctl[3] <= STREAMTAP_TOTAL_MAX
           and ctl[3] == min(STREAMTAP_TOTAL_MAX, (m.free_mb - 32) * one_mib)
           and ctl[2] == min(STREAMTAP_FILE_MAX, ctl[3]),
           f'enable writes a valid control file within the cache and free-space budgets ({ctl})')
    gen, old_total = ctl[1], ctl[3]
    expect(m.call(PSYMS['ne_stream_gen'], count=1_000_000) == gen, 'ne_stream_gen returns the enabled generation')
    expect(NE_STREAM_DIR in m.dirs and stale not in m.fs
           and 'old.part' not in [e[0] for e in m.listing.get(NE_STREAM_DIR, [])],
           'enable creates the stream directory and removes stale entries')
    m.call(PSYMS['ne_stream_budget_add'], a0=1000, count=1_000_000)
    ctl2 = _stream_ctl(m)
    expect(ctl2 is not None and ctl2[1] == gen and ctl2[3] == old_total + 1000
           and ctl2[2] == min(STREAMTAP_FILE_MAX, ctl2[3]),
           'budget_add raises max_total and max_file in the same generation control')
    m.call(PSYMS['ne_stream_budget_add'], a0=3 << 30, count=1_000_000)
    ctl3 = _stream_ctl(m)
    expect(ctl3 is not None and ctl3[1] == gen and ctl3[3] == STREAMTAP_TOTAL_MAX and ctl3[2] == STREAMTAP_FILE_MAX,
           'budget_add caps max_total at 2 GiB and max_file at 512 MiB')
    late = f'{NE_STREAM_DIR}/late.part'
    m.fs[late] = b'late'; m.listing.setdefault(NE_STREAM_DIR, []).append(('late.part', 8))
    m.fs[NE_STREAM_CTL + '.tmp'] = b'tmp'
    m.call(PSYMS['ne_stream_disable'], count=5_000_000)
    expect(NE_STREAM_CTL not in m.fs and NE_STREAM_CTL + '.tmp' not in m.fs and late not in m.fs
           and m.call(PSYMS['ne_stream_gen'], count=1_000_000) == 0,
           'disable removes the control, its temp and every stream directory file and clears gen')

    # disable/re-enable assigns a fresh monotonic generation that matches the control file
    m = _stream_m(); m.free_mb = 512
    expect(s32(m.call(PSYMS['ne_stream_enable'], count=5_000_000)) == 1, 'first generation enable succeeds')
    g1 = m.call(PSYMS['ne_stream_gen'], count=1_000_000); c1 = _stream_ctl(m)
    m.call(PSYMS['ne_stream_disable'], count=5_000_000)
    g_off = m.call(PSYMS['ne_stream_gen'], count=1_000_000)
    expect(s32(m.call(PSYMS['ne_stream_enable'], count=5_000_000)) == 1, 'second generation enable succeeds')
    g2 = m.call(PSYMS['ne_stream_gen'], count=1_000_000); c2 = _stream_ctl(m)
    expect(g1 != 0 and g2 != 0 and g2 != g1 and g_off == 0 and c1 is not None and c2 is not None
           and c1[1] == g1 and c2[1] == g2,
           f'disable/re-enable assigns fresh nonzero generations that match the control file ({g1} -> {g2})')

    m = _stream_m(); m.free_mb = 512
    expect(s32(m.call(PSYMS['ne_stream_enable'], count=5_000_000)) == 1, 'second enable starts a fresh session')
    keep = f'{NE_STREAM_DIR}/keep.part'
    m.fs[keep] = b'keep'; m.listing[NE_STREAM_DIR] = [('keep.part', 8)]
    m.card_mounted = False
    m.call(PSYMS['ne_stream_disable'], count=5_000_000)
    expect(NE_STREAM_CTL not in m.fs and keep in m.fs and ('keep.part', 8) in m.listing[NE_STREAM_DIR]
           and m.call(PSYMS['ne_stream_gen'], count=1_000_000) == 0,
           'disable without a card still unlinks the control but clears no stream files')

    m = _stream_m(); m.free_mb = 512
    expect(s32(m.call(PSYMS['ne_stream_enable'], count=5_000_000)) == 1, 'cancel integration session enables')
    cancel_stale = f'{NE_STREAM_DIR}/cancel.part'
    m.fs[cancel_stale] = b'cancel'; m.listing.setdefault(NE_STREAM_DIR, []).append(('cancel.part', 8))
    m.call(PSYMS['ne_cache_cancel'], count=5_000_000)
    expect(NE_STREAM_CTL not in m.fs and cancel_stale not in m.fs
           and m.call(PSYMS['ne_stream_gen'], count=1_000_000) == 0,
           'ne_cache_cancel disables the stream tap and clears its directory')

    # 2 GiB cap with plenty of card space; cache total lowers the budget
    m = _stream_m(); m.free_mb = 4096
    expect(s32(m.call(PSYMS['ne_stream_enable'], count=5_000_000)) == 1 and _stream_ctl(m)[3] == STREAMTAP_TOTAL_MAX
           and _stream_ctl(m)[2] == STREAMTAP_FILE_MAX,
           'with ample free space the control is capped at 2 GiB total and 512 MiB per file')
    m = _stream_m(); m.free_mb = 4096
    _cache_file(m, '75999', 'flac', b'cached')
    _cache_index(m, [{'id': '75999', 'title': 'Cached', 'size': 512 << 20, 'last': 1, 'saved': 1}] +
                 _cache_fill(m, (8 << 30) - 500 - (512 << 20), 75900), next_seq=100)
    expect(s32(m.call(PSYMS['ne_stream_enable'], count=5_000_000)) == 1 and _stream_ctl(m)[3] == 500,
           'the stream budget accounts for bytes already used by the offline cache')

    # guards refuse enable without writing a control file
    guards = [
        ('mode Off', lambda x: x.fs.__setitem__(NE_CACHE_SET, b'0\n')),
        ('card unmounted', lambda x: setattr(x, 'card_mounted', False)),
        ('kill switch', lambda x: x.fs.__setitem__('/mnt/mmc/m1plus-off', b'')),
        ('no wifi', lambda x: setattr(x, 'wifi', -1)),
        ('missing CA', lambda x: x.present.discard(CA)),
        ('wall clock unset', lambda x: setattr(x, 'wall', 0)),
        ('free space below reserve', lambda x: setattr(x, 'free_mb', 32)),
        ('radio running', lambda x: setattr(x, 'radio', 1)),
    ]
    for label, setup in guards:
        mm = _stream_m(); setup(mm)
        expect(s32(mm.call(PSYMS['ne_stream_enable'], count=5_000_000)) == 0 and NE_STREAM_CTL not in mm.fs
               and mm.call(PSYMS['ne_stream_gen'], count=1_000_000) == 0,
               f'{label}: stream enable is refused without a control file')

    # boot cleanup
    m = _stream_m()
    boot_file = f'{NE_STREAM_DIR}/boot.part'
    m.fs[NE_STREAM_CTL] = b'ctl'; m.fs[NE_STREAM_CTL + '.tmp'] = b'tmp'
    m.fs[boot_file] = b'boot'; m.listing[NE_STREAM_DIR] = [('boot.part', 8)]
    m.call(PSYMS['ne_stream_boot'], count=5_000_000)
    expect(NE_STREAM_CTL not in m.fs and NE_STREAM_CTL + '.tmp' not in m.fs and boot_file not in m.fs,
           'ne_stream_boot unlinks the control, its temp and stream directory files when the card is mounted')
    m = _stream_m()
    m.fs[NE_STREAM_CTL] = b'ctl'; m.fs[NE_STREAM_CTL + '.tmp'] = b'tmp'
    m.fs[boot_file] = b'boot'; m.listing[NE_STREAM_DIR] = [('boot.part', 8)]
    m.card_mounted = False
    m.call(PSYMS['ne_stream_boot'], count=5_000_000)
    expect(NE_STREAM_CTL not in m.fs and NE_STREAM_CTL + '.tmp' not in m.fs and boot_file in m.fs
           and ('boot.part', 8) in m.listing[NE_STREAM_DIR],
           'ne_stream_boot without a card still unlinks the control but clears no stream files')

    # adoption API: matching part/done becomes a cache entry, saved id, row and cover request
    url = 'https://m7.music.126.net/stream/77001.flac'
    data = b'fLaC' + bytes(range(60))
    gen = 7
    part, done_path = _stream_paths(url, gen)
    art = 'https://p1.music.126.net/stream-art'
    m = _stream_m([{'rc': 0, 'code': 200, 'body': b'\xff\xd8\xff\xe0' + b'j' * 20, 'ctype': 'image/jpeg'}])
    m.fs[part] = data; m.fs[done_path] = b'done'
    done = _stream_done(m, url, gen, len(data))
    meta = _cache_ent(m, '77001', 'Stream Title', 'Stream Artist', 'Stream Album', art, 'lossless', 'flac', len(data), 4321)
    expect(_adopt_stream(m, meta, url, done, part, done_path) == 1,
           'a complete stream part with matching done metadata is adopted')
    final = f'{NE_AUDIO_DIR}/77001.flac'
    expect(m.fs.get(final) == data and part not in m.fs and done_path not in m.fs,
           'adoption renames the part to the cache file and removes part and done')
    buf = m.alloc(ENT_SIZE)
    r = s32(m.call(PSYMS['ne_cache_lookup'], a0=m.cstr('77001'), a1=buf, count=5_000_000))
    ent = _cache_ent_read(m, buf) if r == 1 else {}
    expect(r == 1 and ent.get('title') == 'Stream Title' and ent.get('sub') == 'Stream Artist' and ent.get('album') == 'Stream Album'
           and ent.get('size') == len(data) and ent.get('dur') == 4321 and ent.get('path') == final
           and ent.get('file') == '77001.flac' and ent.get('art') == art and ent.get('type') == 'flac' and ent.get('level') == 'lossless'
           and NE_AUDIO_INDEX in m.fs,
           f'the adopted entry is indexed with its metadata and actual size ({ent})')
    sid = m.alloc(32)
    expect(m.call(PSYMS['ne_cache_take_saved'], a0=sid, a1=32, count=1_000_000) == 1 and m.read_cstr(sid) == '77001',
           'adoption reports the saved song id')
    rows_out = m.alloc(ROWS_SIZE); m.u.mem_write(rows_out, bytes(ROWS_SIZE))
    n = s32(m.call(PSYMS['ne_cache_rows'], a0=rows_out, count=5_000_000))
    rows = [_row(m, m.word(rows_out) + i * ROW_SIZE) for i in range(n)]
    expect(n == 1 and rows[0]['id'] == '77001' and rows[0]['title'] == 'Stream Title' and rows[0]['kind'] == NE_ROW_SONG,
           'the adopted song appears in the cache rows')
    m.call(PSYMS['ne_rows_free'], a0=rows_out, count=1_000_000)
    expect(m.thread is not None, 'adoption requests a cached cover download')
    cp = _cache_cover_path(m, art)
    if m.thread is not None:
        worker = m.thread
        m.call(worker[0], a0=worker[1], count=1 << 31)
    expect(m.site.reqs and m.site.reqs[-1]['url'] == art + '?param=500y500' and cp in m.fs,
           'the requested cached cover is downloaded into ne-cache-art')

    # unknown announced size is accepted and indexed with the actual size
    url = 'https://m7.music.126.net/stream/77002.flac'
    data = b'fLaC' + b'u' * 40
    part, done_path = _stream_paths(url, 8)
    m = _stream_m()
    m.fs[part] = data; m.fs[done_path] = b'done'
    done = _stream_done(m, url, 8, len(data))
    meta = _cache_ent(m, '77002', 'Unknown Size', 'Artist', 'Album', '', 'lossless', 'flac', 0, 1000)
    final = f'{NE_AUDIO_DIR}/77002.flac'
    expect(_adopt_stream(m, meta, url, done, part, done_path) == 1 and m.fs.get(final) == data
           and part not in m.fs and done_path not in m.fs,
           'an unknown announced size adopts the part and uses the actual done size')
    buf = m.alloc(ENT_SIZE)
    r = s32(m.call(PSYMS['ne_cache_lookup'], a0=m.cstr('77002'), a1=buf, count=5_000_000))
    expect(r == 1 and _cache_ent_read(m, buf)['size'] == len(data),
           'the adopted entry size comes from the done record when meta size was unknown')

    # announced size mismatch is rejected and cleaned
    url = 'https://m7.music.126.net/stream/77003.flac'
    data = b'fLaC' + b'm' * 30
    part, done_path = _stream_paths(url, 9)
    m = _stream_m()
    m.fs[part] = data; m.fs[done_path] = b'done'
    done = _stream_done(m, url, 9, len(data))
    meta = _cache_ent(m, '77003', 'Mismatch', 'Artist', 'Album', '', 'lossless', 'flac', len(data) + 1, 1000)
    expect(_adopt_stream(m, meta, url, done, part, done_path) == 0
           and f'{NE_AUDIO_DIR}/77003.flac' not in m.fs and NE_AUDIO_INDEX not in m.fs
           and part not in m.fs and done_path not in m.fs,
           'an announced size mismatch rejects adoption and removes part and done')

    # actual .part length must match done.size (shorter and longer parts are rejected and cleaned)
    for label, part_data, done_size, sid in (
            ('shorter part than done size', b'fLaC' + b's' * 20, 30, '77004'),
            ('longer part than done size', b'fLaC' + b'l' * 40, 30, '77005')):
        url = f'https://m7.music.126.net/stream/{sid}.flac'
        part, done_path = _stream_paths(url, 9)
        m = _stream_m()
        m.fs[part] = part_data; m.fs[done_path] = b'done'
        done = _stream_done(m, url, 9, done_size)
        meta = _cache_ent(m, sid, 'Actual Length', 'Artist', 'Album', '', 'lossless', 'flac', 0, 1000)
        expect(_adopt_stream(m, meta, url, done, part, done_path) == 0
               and f'{NE_AUDIO_DIR}/{sid}.flac' not in m.fs and NE_AUDIO_INDEX not in m.fs
               and part not in m.fs and done_path not in m.fs,
               f'{label}: adoption is refused and part/done are removed')

    # bad done metadata, missing/empty/bad-first-byte parts all reject and clean up
    base_url = 'https://m7.music.126.net/stream/77100.flac'
    base_data = b'fLaC' + b'v' * 20
    done_cases = [
        ('bad done magic', dict(magic=b'BADMAG\0')),
        ('url hash mismatch', dict(hash_=_st_hash(base_url) ^ 1)),
        ('zero generation', dict(gen=0)),
        ('zero stream size', dict(size=0)),
        ('size over 512 MiB', dict(size=NE_AUDIO_FILE_MAX + 1)),
        ('wrong url text', dict(url_text='https://m7.music.126.net/stream/other.flac')),
    ]
    for label, over in done_cases:
        m = _stream_m()
        part, done_path = _stream_paths(base_url, 7)
        m.fs[part] = base_data; m.fs[done_path] = b'done'
        done = _stream_done(m, base_url, over.get('gen', 7), over.get('size', len(base_data)),
                            magic=over.get('magic', b'M1SD001\0'), url_text=over.get('url_text', base_url),
                            hash_=over.get('hash_'))
        meta = _cache_ent(m, '77101', 'Bad Done', 'Artist', 'Album', '', 'lossless', 'flac', 0, 1000)
        expect(_adopt_stream(m, meta, base_url, done, part, done_path) == 0
               and f'{NE_AUDIO_DIR}/77101.flac' not in m.fs and NE_AUDIO_INDEX not in m.fs
               and part not in m.fs and done_path not in m.fs,
               f'{label}: adoption is refused and part/done are removed')

    m = _stream_m()
    part, done_path = _stream_paths(base_url, 7)
    m.fs[done_path] = b'done'
    done = _stream_done(m, base_url, 7, len(base_data))
    meta = _cache_ent(m, '77102', 'Missing Part', 'Artist', 'Album', '', 'lossless', 'flac', 0, 1000)
    expect(_adopt_stream(m, meta, base_url, done, part, done_path) == 0
           and f'{NE_AUDIO_DIR}/77102.flac' not in m.fs and NE_AUDIO_INDEX not in m.fs
           and part not in m.fs and done_path not in m.fs,
           'a missing part file is refused and the done marker is removed')

    for label, content in (('empty part', b''), ('HTML first byte', b'<html>not audio</html>'),
                           ('JSON first byte', b'{"code":400}'), ('JSON array first byte', b'[1,2,3]')):
        m = _stream_m()
        part, done_path = _stream_paths(base_url, 7)
        m.fs[part] = content; m.fs[done_path] = b'done'
        done = _stream_done(m, base_url, 7, len(content) if content else 10)
        meta = _cache_ent(m, '77103', 'Bad Bytes', 'Artist', 'Album', '', 'lossless', 'flac', 0, 1000)
        expect(_adopt_stream(m, meta, base_url, done, part, done_path) == 0
               and f'{NE_AUDIO_DIR}/77103.flac' not in m.fs and NE_AUDIO_INDEX not in m.fs
               and part not in m.fs and done_path not in m.fs,
               f'{label}: adoption is refused and part/done are removed')

    # already cached song is not overwritten
    m = _stream_m()
    old_data = b'fLaC' + b'o' * 10
    old_path = _cache_file(m, '78001', 'flac', old_data)
    _cache_index(m, [{'id': '78001', 'title': 'Existing', 'size': len(old_data), 'last': 1, 'saved': 1}])
    url = 'https://m7.music.126.net/stream/78001.flac'
    data = b'fLaC' + b'n' * 20
    part, done_path = _stream_paths(url, 10)
    m.fs[part] = data; m.fs[done_path] = b'done'
    done = _stream_done(m, url, 10, len(data))
    meta = _cache_ent(m, '78001', 'New Stream', 'Artist', 'Album', '', 'lossless', 'flac', len(data), 1000)
    expect(_adopt_stream(m, meta, url, done, part, done_path) == 0 and part not in m.fs and done_path not in m.fs
           and m.fs.get(old_path) == old_data and b'Existing' in m.fs[NE_AUDIO_INDEX] and b'New Stream' not in m.fs[NE_AUDIO_INDEX],
           'an already cached song is refused and left untouched while part/done are cleaned')

    # index write failure removes the renamed final file too
    m = _stream_m()
    url = 'https://m7.music.126.net/stream/78100.flac'
    data = b'fLaC' + b'i' * 20
    part, done_path = _stream_paths(url, 11)
    m.fs[part] = data; m.fs[done_path] = b'done'
    done = _stream_done(m, url, 11, len(data))
    meta = _cache_ent(m, '78100', 'Index Fail', 'Artist', 'Album', '', 'lossless', 'flac', len(data), 1000)
    m.fail.add(('write', NE_AUDIO_INDEX + '.tmp'))
    expect(_adopt_stream(m, meta, url, done, part, done_path) == 0
           and f'{NE_AUDIO_DIR}/78100.flac' not in m.fs and part not in m.fs and done_path not in m.fs
           and NE_AUDIO_INDEX not in m.fs and NE_AUDIO_INDEX + '.tmp' not in m.fs,
           'an index write failure removes the adopted file and leaves no index entry')

    # full cache with every entry protected refuses adoption
    m = _stream_m()
    _cache_file(m, '79001', 'flac', b'p')
    _p_entries = [{'id': '79001', 'title': 'Protected', 'size': (512 << 20) - 10, 'last': 1, 'saved': 1}] + \
                 _cache_fill(m, (8 << 30) - 10 - ((512 << 20) - 10), 79100, last=2, saved=2)
    _cache_index(m, _p_entries, next_seq=100)
    _cache_protect_ids(m, [e['id'] for e in _p_entries])
    url = 'https://m7.music.126.net/stream/79002.flac'
    data = b'fLaC' + b'p' * 60
    part, done_path = _stream_paths(url, 12)
    m.fs[part] = data; m.fs[done_path] = b'done'
    done = _stream_done(m, url, 12, len(data))
    meta = _cache_ent(m, '79002', 'No Room', 'Artist', 'Album', '', 'lossless', 'flac', len(data), 1000)
    expect(_adopt_stream(m, meta, url, done, part, done_path) == 0 and part not in m.fs and done_path not in m.fs
           and f'{NE_AUDIO_DIR}/79001.flac' in m.fs and NE_AUDIO_INDEX in m.fs
           and b'79002' not in m.fs[NE_AUDIO_INDEX],
           'a full cache with all entries protected refuses adoption without eviction')

    # eviction credits freed bytes to the active stream control budget
    m = _stream_m()
    big_id, old_id, new_id = '79601', '79602', '79603'
    old_size, new_size = 400, 200
    _cache_file(m, big_id, 'flac', b'big')
    _cache_file(m, old_id, 'flac', b'old')
    _p_entries = [{'id': big_id, 'title': 'Big', 'size': 512 << 20, 'last': 2, 'saved': 1}] + \
                 _cache_fill(m, (8 << 30) - 500 - (512 << 20), 79610, last=10, saved=3)
    _cache_index(m, _p_entries + [{'id': old_id, 'title': 'Old', 'size': old_size, 'last': 1, 'saved': 2}], next_seq=100)
    _cache_protect_ids(m, [e['id'] for e in _p_entries])
    expect(s32(m.call(PSYMS['ne_stream_enable'], count=5_000_000)) == 1, 'eviction: stream control is enabled')
    ctl0 = _stream_ctl(m)
    gen0, total0 = ctl0[1], ctl0[3]
    expect(total0 == 100 and ctl0[2] == 100, f'eviction: the control budget starts from the remaining cache room ({ctl0})')
    url = 'https://m7.music.126.net/stream/79603.flac'
    data = b'fLaC' + b'e' * (new_size - 4)
    part, done_path = _stream_paths(url, 13)
    m.fs[part] = data; m.fs[done_path] = b'done'
    done = _stream_done(m, url, 13, len(data))
    meta = _cache_ent(m, new_id, 'New', 'Artist', 'Album', '', 'lossless', 'flac', len(data), 1000)
    expect(_adopt_stream(m, meta, url, done, part, done_path) == 1 and part not in m.fs and done_path not in m.fs
           and f'{NE_AUDIO_DIR}/{new_id}.flac' in m.fs and f'{NE_AUDIO_DIR}/{old_id}.flac' not in m.fs
           and f'{NE_AUDIO_DIR}/{big_id}.flac' in m.fs,
           'adoption evicts the oldest unprotected entry and keeps the protected one')
    ctl1 = _stream_ctl(m)
    expect(ctl1 is not None and ctl1[1] == gen0 and ctl1[3] == total0 + old_size,
           f'eviction credits the freed bytes to the same-generation control budget ({ctl0} -> {ctl1})')
    buf = m.alloc(ENT_SIZE)
    r_new = s32(m.call(PSYMS['ne_cache_lookup'], a0=m.cstr(new_id), a1=buf, count=5_000_000))
    ent_new = _cache_ent_read(m, buf) if r_new == 1 else {}
    r_old = s32(m.call(PSYMS['ne_cache_lookup'], a0=m.cstr(old_id), a1=0, count=5_000_000))
    expect(r_new == 1 and ent_new['size'] == new_size and r_old == 0,
           'the evicted entry is gone from the index and the adopted entry is listed')


def stream_play_tests(ctx):
    """While Playing stream tap in playback (patch/neplay.c): enable/watch/adopt, skip, preload, validation, lifecycle and capacity."""
    expect = ctx.expect
    audio = b'fLaC' + bytes(range(80))

    # While Playing two-song session: control enabled before player start, watched slots, partial kept, done adopted
    state = {'audio': audio}
    m = play_m([_cache_play_route(state)])
    rows = _rows_buf(m, _specs([1201, 1202]))
    expect(_s32(m.call(PSYMS['ne_play_start'], a0=rows, a1=2, a2=0, a3=0, count=20_000_000)) == 0
           and m.call(PSYMS['ne_api_step'], count=200_000_000) == 1, 'stream play: preparation queues the URL request')
    expect(m.played is None and NE_STREAM_CTL not in m.fs, 'stream play: no player or tap control before preparation finishes')
    m.thread = None
    m.call(PSYMS['ne_play_step'], a0=1000, count=80_000_000)
    calls = list(m.calls)
    gen = m.call(PSYMS['ne_stream_gen'], count=1_000_000)
    ctl_i = next((i for i, c in enumerate(calls) if c[0] == 'rename' and c[2] == NE_STREAM_CTL), -1)
    nav_i = next((i for i, c in enumerate(calls) if c[0] == 'navigator_to_with_context'), -1)
    expect(m.played is not None and ctl_i >= 0 and nav_i >= 0 and ctl_i < nav_i
           and NE_STREAM_CTL in m.fs and gen != 0 and m.thread is None and state.get('cdn') is None,
           f'stream play: the tap control is enabled before the player starts and no download runs ({ctl_i}, {nav_i}, {gen})')
    recs, _ = m.played
    rec0_id, rec1_id = m.word(recs[0] + O['REC_ID']), m.word(recs[1] + O['REC_ID'])
    expect(len(recs) == 2 and all(m.read_cstr(m.word(r + O['REC_PATH'])).startswith('https://m7.') for r in recs),
           'stream play: both queue rows start with remote URLs')
    m.play(recs, 0); m.play_status = 2
    m.call(PSYMS['ne_play_step'], a0=1300, count=80_000_000)
    watched = _stream_watch_ids(m)
    expect(rec0_id in watched and rec1_id in watched, f'stream play: the current and next queue slots are watched ({watched})')
    url0 = m.read_cstr(m.word(recs[0] + O['REC_PATH']))
    part0, done0 = _stream_paths(url0, gen)
    _stream_put(m, part0, audio)
    m.call(PSYMS['ne_play_step'], a0=1400, count=80_000_000)
    expect(part0 in m.fs and NE_AUDIO_INDEX not in m.fs
           and m.read_cstr(m.word(recs[0] + O['REC_PATH'])) == url0 and state.get('cdn') is None,
           'stream play: a partial stream keeps the remote URL and waits without a CDN request')
    _stream_put(m, done0, _stream_done_raw(url0, gen, len(audio)))
    m.call(PSYMS['ne_play_step'], a0=1500, count=80_000_000)
    final0 = f'{NE_AUDIO_DIR}/1201.flac'
    rows_out = m.alloc(ROWS_SIZE)
    n = s32(m.call(PSYMS['ne_cache_rows'], a0=rows_out, count=5_000_000))
    cached_rows = [_row(m, m.word(rows_out) + i * ROW_SIZE) for i in range(n)]
    m.call(PSYMS['ne_rows_free'], a0=rows_out, count=1_000_000)
    expect(m.fs.get(final0) == audio and part0 not in m.fs and done0 not in m.fs and NE_AUDIO_INDEX in m.fs
           and m.read_cstr(m.word(recs[0] + O['REC_PATH'])) == final0
           and m.call(PSYMS['ne_rec_size'], a0=recs[0], count=1_000_000) == len(audio)
           and state.get('cdn') is None,
           'stream play: a completed stream is adopted, its slot and live queue row become the local cache file with actual size')
    expect(n == 1 and cached_rows[0]['id'] == '1201' and cached_rows[0]['title'] == 'Song 1201'
           and cached_rows[0]['plays'] == 0 and m.thread is not None,
           f'stream play: the adopted song appears in Cached Songs at zero plays and queues its cached cover ({cached_rows})')
    expect(rec0_id not in _stream_watch_ids(m), 'stream play: the adopted slot is removed from the watch')
    m.thread = None
    idx_before = m.fs.get(NE_AUDIO_INDEX)
    m.calls = []
    m.call(PSYMS['ne_play_step'], a0=1600, count=80_000_000)
    expect(m.fs.get(NE_AUDIO_INDEX) == idx_before and not any(c[0] == 'rename' for c in m.calls),
           'stream play: a second tick does not re-adopt the same slot')

    # skip: previous partial deleted, new current watched and adopted on done
    state = {'audio': audio}
    m = play_m([_cache_play_route(state)])
    recs = _stream_start(m, [1210, 1211])
    m.play(recs, 0); m.play_status = 2
    m.call(PSYMS['ne_play_step'], a0=1300, count=80_000_000)
    gen = m.call(PSYMS['ne_stream_gen'], count=1_000_000)
    url0 = m.read_cstr(m.word(recs[0] + O['REC_PATH']))
    url1 = m.read_cstr(m.word(recs[1] + O['REC_PATH']))
    part0, done0 = _stream_paths(url0, gen)
    _stream_put(m, part0, audio[:20])
    m.call(PSYMS['ne_play_step'], a0=1400, count=80_000_000)
    expect(part0 in m.fs and m.read_cstr(m.word(recs[0] + O['REC_PATH'])) == url0,
           'stream play skip: the partial current stream waits while playing')
    rec0_id, rec1_id = m.word(recs[0] + O['REC_ID']), m.word(recs[1] + O['REC_ID'])
    m.play(recs, 1); m.play_status = 2
    m.call(PSYMS['ne_play_step'], a0=1500, count=80_000_000)
    watched = _stream_watch_ids(m)
    expect(part0 not in m.fs and done0 not in m.fs and rec1_id in watched and rec0_id not in watched
           and m.read_cstr(m.word(recs[1] + O['REC_PATH'])) == url1,
           f'stream play skip: the skipped partial is deleted and the new current is watched ({watched})')
    part1, done1 = _stream_paths(url1, gen)
    _stream_put(m, part1, audio)
    _stream_put(m, done1, _stream_done_raw(url1, gen, len(audio)))
    m.call(PSYMS['ne_play_step'], a0=1600, count=80_000_000)
    expect(m.fs.get(f'{NE_AUDIO_DIR}/1211.flac') == audio and part1 not in m.fs and done1 not in m.fs
           and m.read_cstr(m.word(recs[1] + O['REC_PATH'])) == f'{NE_AUDIO_DIR}/1211.flac',
           'stream play skip: the new current adopts on done')

    # auto-next: previous current done seen after playback already advanced is still adopted
    state = {'audio': audio}
    m = play_m([_cache_play_route(state)])
    recs = _stream_start(m, [1235, 1236])
    m.play(recs, 0); m.play_status = 2
    m.call(PSYMS['ne_play_step'], a0=1300, count=80_000_000)
    gen = m.call(PSYMS['ne_stream_gen'], count=1_000_000)
    url0 = m.read_cstr(m.word(recs[0] + O['REC_PATH']))
    url1 = m.read_cstr(m.word(recs[1] + O['REC_PATH']))
    part0, done0 = _stream_paths(url0, gen)
    _stream_put(m, part0, audio)
    _stream_put(m, done0, _stream_done_raw(url0, gen, len(audio)))
    m.play(recs, 1); m.play_status = 2
    m.call(PSYMS['ne_play_step'], a0=1400, count=80_000_000)
    expect(m.fs.get(f'{NE_AUDIO_DIR}/1235.flac') == audio and part0 not in m.fs and done0 not in m.fs
           and m.read_cstr(m.word(recs[0] + O['REC_PATH'])) == f'{NE_AUDIO_DIR}/1235.flac'
           and NE_AUDIO_INDEX in m.fs and m.read_cstr(m.word(recs[1] + O['REC_PATH'])) == url1,
           'stream play auto-next: the previous song done is adopted even after playback advanced')

    # watch eviction: an overwritten watch entry is still adopted on done instead of leaving an orphan stream
    state = {'audio': audio}
    m = play_m([_cache_play_route(state)])
    recs = _stream_start(m, [1281, 1282, 1283, 1284, 1285])
    m.play(recs, 0); m.play_status = 2
    m.call(PSYMS['ne_play_step'], a0=1300, count=80_000_000)
    gen = m.call(PSYMS['ne_stream_gen'], count=1_000_000)
    u0 = m.read_cstr(m.word(recs[0] + O['REC_PATH']))
    u1 = m.read_cstr(m.word(recs[1] + O['REC_PATH']))
    p0, d0 = _stream_paths(u0, gen)
    p1, d1 = _stream_paths(u1, gen)
    _stream_put(m, d0, b'trunc'); _stream_put(m, d1, b'trunc')
    m.call(PSYMS['ne_play_step'], a0=1310, count=80_000_000)
    m.play(recs, 2); m.play_status = 2
    m.call(PSYMS['ne_play_step'], a0=1320, count=80_000_000)
    expect(len(_stream_watch_ids(m)) == 4,
           f'stream play watch eviction: four slots are watched before the fifth song ({_stream_watch_ids(m)})')
    _stream_put(m, d0, _stream_done_raw(u0, gen, len(audio)))
    _stream_put(m, p0, audio)
    m.play(recs, 4); m.play_status = 2
    m.call(PSYMS['ne_play_step'], a0=1330, count=80_000_000)
    expect(m.fs.get(f'{NE_AUDIO_DIR}/1281.flac') == audio and p0 not in m.fs and d0 not in m.fs
           and m.read_cstr(m.word(recs[0] + O['REC_PATH'])) == f'{NE_AUDIO_DIR}/1281.flac'
           and NE_AUDIO_INDEX in m.fs,
           'stream play watch eviction: an overwritten watch entry with done is adopted and its files removed')

    # preload: next song done adopted while current still playing
    state = {'audio': audio}
    m = play_m([_cache_play_route(state)])
    recs = _stream_start(m, [1220, 1221])
    m.play(recs, 0); m.play_status = 2
    m.call(PSYMS['ne_play_step'], a0=1300, count=80_000_000)
    gen = m.call(PSYMS['ne_stream_gen'], count=1_000_000)
    url0 = m.read_cstr(m.word(recs[0] + O['REC_PATH']))
    url1 = m.read_cstr(m.word(recs[1] + O['REC_PATH']))
    part1, done1 = _stream_paths(url1, gen)
    _stream_put(m, part1, audio)
    _stream_put(m, done1, _stream_done_raw(url1, gen, len(audio)))
    m.call(PSYMS['ne_play_step'], a0=1400, count=80_000_000)
    expect(m.fs.get(f'{NE_AUDIO_DIR}/1221.flac') == audio and part1 not in m.fs and done1 not in m.fs
           and m.read_cstr(m.word(recs[1] + O['REC_PATH'])) == f'{NE_AUDIO_DIR}/1221.flac'
           and m.read_cstr(m.word(recs[0] + O['REC_PATH'])) == url0 and NE_AUDIO_INDEX in m.fs,
           'stream play preload: the next song done is adopted while the current song still plays')

    # invalid done/hash/size/HTML first byte: rejected, cleaned, no index entry
    invalid_cases = [
        ('truncated done', audio, lambda u, g: b'short'),
        ('bad done magic', audio, lambda u, g: _stream_done_raw(u, g, len(audio), magic=b'BADMAG\0')),
        ('wrong url hash', audio, lambda u, g: _stream_done_raw(u, g, len(audio), hash_=_st_hash(u) ^ 1)),
        ('zero size', audio, lambda u, g: _stream_done_raw(u, g, 0)),
        ('size over max', audio, lambda u, g: _stream_done_raw(u, g, NE_AUDIO_FILE_MAX + 1)),
        ('HTML first byte', b'<html>not audio</html>', lambda u, g: _stream_done_raw(u, g, len(b'<html>not audio</html>'))),
    ]
    for label, part_data, make_done in invalid_cases:
        m = play_m([_cache_play_route({'audio': audio})])
        recs = _stream_start(m, [1231])
        m.play(recs, 0); m.play_status = 2
        m.call(PSYMS['ne_play_step'], a0=1300, count=80_000_000)
        gen = m.call(PSYMS['ne_stream_gen'], count=1_000_000)
        url = m.read_cstr(m.word(recs[0] + O['REC_PATH']))
        part, done_path = _stream_paths(url, gen)
        _stream_put(m, part, part_data)
        _stream_put(m, done_path, make_done(url, gen))
        for step in range(5 if label == 'truncated done' else 1):
            m.call(PSYMS['ne_play_step'], a0=1400 + step, count=80_000_000)
        expect(part not in m.fs and done_path not in m.fs and f'{NE_AUDIO_DIR}/1231.flac' not in m.fs
               and NE_AUDIO_INDEX not in m.fs and m.read_cstr(m.word(recs[0] + O['REC_PATH'])) == url
               and _stream_watch_ids(m) == [],
               f'stream play invalid {label}: done is rejected and part/done are cleaned')

    # unknown announced meta size (0) is accepted; announced size mismatch is rejected
    mm = _stream_m()
    urlm = 'https://m7.music.126.net/stream/1241.flac'
    partm, donem = _stream_paths(urlm, 5)
    mm.fs[partm] = audio; mm.fs[donem] = b'done'
    done_addr = _stream_done(mm, urlm, 5, len(audio))
    meta_m = _cache_ent(mm, '1241', 'Unknown', 'Artist', 'Album', '', 'lossless', 'flac', 0, 1000)
    expect(_adopt_stream(mm, meta_m, urlm, done_addr, partm, donem) == 1
           and mm.fs.get(f'{NE_AUDIO_DIR}/1241.flac') == audio and partm not in mm.fs and donem not in mm.fs,
           'stream play: an unknown announced meta size (0) is accepted with the actual done size')
    mm = _stream_m()
    urlm = 'https://m7.music.126.net/stream/1242.flac'
    partm, donem = _stream_paths(urlm, 6)
    mm.fs[partm] = audio; mm.fs[donem] = b'done'
    done_addr = _stream_done(mm, urlm, 6, len(audio))
    meta_m = _cache_ent(mm, '1242', 'Mismatch', 'Artist', 'Album', '', 'lossless', 'flac', len(audio) + 1, 1000)
    expect(_adopt_stream(mm, meta_m, urlm, done_addr, partm, donem) == 0
           and f'{NE_AUDIO_DIR}/1242.flac' not in mm.fs and partm not in mm.fs and donem not in mm.fs
           and NE_AUDIO_INDEX not in mm.fs,
           'stream play: an announced size mismatch is rejected and part/done are cleaned')

    # lifecycle: stop, logout (ne_play_stop), mode change, Radio, kill switch and queue replacement clear control/files/watch
    def live_tap(ids):
        state = {'audio': audio}
        mm = play_m([_cache_play_route(state)])
        recs = _stream_start(mm, ids)
        mm.play(recs, 0); mm.play_status = 2
        mm.call(PSYMS['ne_play_step'], a0=1300, count=80_000_000)
        gg = mm.call(PSYMS['ne_stream_gen'], count=1_000_000)
        uu = mm.read_cstr(mm.word(recs[0] + O['REC_PATH']))
        pp, dp = _stream_paths(uu, gg)
        _stream_put(mm, pp, audio[:32])
        _stream_put(mm, dp, _stream_done_raw(uu, gg, 32))
        return mm, recs, gg, pp, dp
    for label, action in (
            ('stop', lambda mm: mm.call(PSYMS['ne_play_stop'], count=5_000_000)),
            ('logout', lambda mm: mm.call(PSYMS['ne_play_stop'], count=5_000_000)),
            ('mode Off', lambda mm: mm.call(PSYMS['ne_cache_set'], a0=0, count=2_000_000)),
            ('Radio', lambda mm: setattr(mm, 'radio', 1)),
            ('kill switch', lambda mm: mm.fs.__setitem__('/mnt/mmc/m1plus-off', b'')),
            ('queue replacement', lambda mm: mm.play([mm.record(rid=77, path='/mnt/mmc/local.flac')], 0))):
        mm, recs, gg, pp, dp = live_tap([1251, 1252])
        action(mm)
        mm.call(PSYMS['ne_play_step'], a0=1500, count=80_000_000)
        expect(NE_STREAM_CTL not in mm.fs and mm.call(PSYMS['ne_stream_gen'], count=1_000_000) == 0
               and pp not in mm.fs and dp not in mm.fs
               and not [p for p in mm.fs if p.startswith(NE_STREAM_DIR + '/')]
               and _stream_watch_ids(mm) == [],
               f'stream play lifecycle {label}: tap control, stream files and watch are cleared')

    # Off: remote playback with no control
    state = {}
    m = play_m([_cache_play_route(state)])
    m.fs[NE_CACHE_SET] = b'0\n'
    recs = _stream_start(m, [1401])
    url = m.read_cstr(m.word(recs[0] + O['REC_PATH']))
    m.play(recs, 0); m.play_status = 2
    m.call(PSYMS['ne_play_step'], a0=1300, count=80_000_000)
    expect(url.startswith('https://m7.') and NE_STREAM_CTL not in m.fs
           and m.call(PSYMS['ne_stream_gen'], count=1_000_000) == 0
           and m.thread is None and state.get('cdn') is None and NE_AUDIO_INDEX not in m.fs,
           'stream play Off: remote playback runs with no tap control or download')

    # a released Before Play setting (2) reads as While Playing and uses the stream tap
    state = {}
    m = play_m([_cache_play_route(state)])
    m.fs[NE_CACHE_SET] = b'2\n'
    recs = _stream_start(m, [1402])
    url = m.read_cstr(m.word(recs[0] + O['REC_PATH']))
    m.play(recs, 0); m.play_status = 2
    m.call(PSYMS['ne_play_step'], a0=1300, count=80_000_000)
    expect(url.startswith('https://m7.') and NE_STREAM_CTL in m.fs
           and m.call(PSYMS['ne_stream_gen'], count=1_000_000) != 0
           and m.thread is None and state.get('cdn') is None,
           'stream play legacy mode 2: treated as While Playing with the stream tap enabled')

    # all-cached session no control; cached current touch still updates last_used
    cached_audio = b'fLaC' + b'c' * 40
    m = play_m([_cache_play_route({})])
    _cache_file(m, '1420', 'flac', cached_audio)
    _cache_index(m, [{'id': '1420', 'title': 'Cached', 'size': len(cached_audio), 'last': 10, 'saved': 1}], next_seq=30)
    rows = _rows_buf(m, _specs([1420]))
    expect(_s32(m.call(PSYMS['ne_play_start'], a0=rows, a1=1, a2=0, a3=0, count=20_000_000)) == 0
           and m.played is not None, 'stream play cached: a cached song starts without preparing URLs')
    recs = m.played[0]
    expect(m.read_cstr(m.word(recs[0] + O['REC_PATH'])) == f'{NE_AUDIO_DIR}/1420.flac'
           and NE_STREAM_CTL not in m.fs and m.call(PSYMS['ne_stream_gen'], count=1_000_000) == 0
           and _stream_watch_ids(m) == [],
           'stream play cached: an all-cached session never enables the tap')
    m.play(recs, 0); m.play_status = 2
    m.call(PSYMS['ne_play_step'], a0=1000, count=80_000_000)
    buf = m.alloc(ENT_SIZE)
    r = s32(m.call(PSYMS['ne_cache_lookup'], a0=m.cstr('1420'), a1=buf, count=5_000_000))
    expect(r == 1 and _cache_ent_read(m, buf)['last'] >= 30 and NE_STREAM_CTL not in m.fs
           and m.call(PSYMS['ne_stream_gen'], count=1_000_000) == 0 and m.thread is None,
           'stream play cached: touching the cached current song updates last_used without a tap')

    # capacity: adoption evicts the oldest unprotected entry and raises the control max_total via budget add
    evict_audio = b'fLaC' + b'e' * 196
    state = {'audio': evict_audio}
    m = play_m([_cache_play_route(state)])
    big_id, old_id, new_id = '1502', '1509', '1501'
    old_size = 400
    _cache_file(m, big_id, 'flac', b'fLaC' + b'b' * 20)
    _cache_file(m, old_id, 'flac', b'fLaC' + b'o' * 20)
    _p_entries = [{'id': big_id, 'title': 'Big', 'size': 512 << 20, 'last': 2, 'saved': 1}] + \
                 _cache_fill(m, (8 << 30) - 500 - (512 << 20), 1510, last=10, saved=3)
    _cache_index(m, _p_entries + [{'id': old_id, 'title': 'Old', 'size': old_size, 'last': 1, 'saved': 2}], next_seq=100)
    _cache_protect_ids(m, [e['id'] for e in _p_entries])
    recs = _stream_start(m, [1501, 1502])
    gen = m.call(PSYMS['ne_stream_gen'], count=1_000_000)
    ctl0 = _stream_ctl(m)
    expect(gen != 0 and ctl0 is not None and ctl0[3] == 100 and ctl0[2] == 100,
           f'stream play capacity: the control budget starts from the remaining cache room ({ctl0})')
    m.play(recs, 0); m.play_status = 2
    m.call(PSYMS['ne_play_step'], a0=1300, count=80_000_000)
    url = m.read_cstr(m.word(recs[0] + O['REC_PATH']))
    part, done_path = _stream_paths(url, gen)
    _stream_put(m, part, evict_audio)
    _stream_put(m, done_path, _stream_done_raw(url, gen, len(evict_audio)))
    m.call(PSYMS['ne_play_step'], a0=1400, count=80_000_000)
    ctl1 = _stream_ctl(m)
    expect(part not in m.fs and done_path not in m.fs and m.fs.get(f'{NE_AUDIO_DIR}/{new_id}.flac') == evict_audio
           and f'{NE_AUDIO_DIR}/{old_id}.flac' not in m.fs and f'{NE_AUDIO_DIR}/{big_id}.flac' in m.fs
           and ctl1 is not None and ctl1[1] == gen and ctl1[3] == 100 + old_size
           and ctl1[2] == min(STREAMTAP_FILE_MAX, 100 + old_size),
           f'stream play capacity: adoption evicts the oldest unprotected entry and raises the control budget ({ctl0} -> {ctl1})')

    # capacity: all protected refuses adoption and deletes part/done
    state = {'audio': b'fLaC' + b'p' * 56}
    m = play_m([_cache_play_route(state)])
    prot_id = '1512'
    _cache_file(m, prot_id, 'flac', b'fLaC' + b'p' * 10)
    _p_fill = _cache_fill(m, (8 << 30) - 10 - ((512 << 20) - 10), 1513, last=2, saved=2)
    _p_entries = [{'id': prot_id, 'title': 'Protected', 'size': (512 << 20) - 10, 'last': 1, 'saved': 1}] + _p_fill
    _cache_index(m, _p_entries, next_seq=100)
    _cache_protect_ids(m, [e['id'] for e in _p_entries])
    recs = _stream_start(m, [1511, 1512] + [int(e['id']) for e in _p_fill])
    gen = m.call(PSYMS['ne_stream_gen'], count=1_000_000)
    ctl0 = _stream_ctl(m)
    expect(gen != 0 and ctl0 is not None and ctl0[3] == 10,
           f'stream play capacity: protected case control budget is the remaining room ({ctl0})')
    m.play(recs, 0); m.play_status = 2
    m.call(PSYMS['ne_play_step'], a0=1300, count=80_000_000)
    url = m.read_cstr(m.word(recs[0] + O['REC_PATH']))
    part, done_path = _stream_paths(url, gen)
    _stream_put(m, part, state['audio'])
    _stream_put(m, done_path, _stream_done_raw(url, gen, len(state['audio'])))
    m.call(PSYMS['ne_play_step'], a0=1400, count=80_000_000)
    ctl1 = _stream_ctl(m)
    expect(part not in m.fs and done_path not in m.fs and f'{NE_AUDIO_DIR}/1511.flac' not in m.fs
           and f'{NE_AUDIO_DIR}/{prot_id}.flac' in m.fs and NE_AUDIO_INDEX in m.fs
           and b'1511' not in m.fs.get(NE_AUDIO_INDEX, b'')
           and ctl1 is not None and ctl1[1] == gen and ctl1[3] == ctl0[3] + len(state['audio']),
           'stream play capacity: all protected refuses adoption, cleans part/done and returns the freed budget')


def dark_cache_tests(ctx):
    """Off-screen playback keeps all three caches: lyrics and cached cover start immediately, audio adoption still writes the index."""
    expect = ctx.expect
    lrc = '[00:00.00] Dark cache line\n'

    # dark playing automatically wants and fetches the playing song's lyrics without a visible page
    m = play_m([_url_answer(['4800'])], cls=LyricMachine)
    m.handlers[pod.FUNCTIONS['mclLoadExLyric'][2]] = 'mclLoadExLyric'
    m.handlers[PSYMS['ly_reload']] = 'ly_reload'
    rows = _rows_buf(m, _specs([4800]))
    expect(_s32(m.call(PSYMS['ne_play_start'], a0=rows, a1=1, a2=0, a3=0, count=20_000_000)) == 0
           and _prep_run(m, 1000) and m.played is not None, 'dark lyric session starts')
    m.play([m.played[0][0]], 0); m.play_status = 2; m.screen(0)
    m.site.reqs.clear(); m.site.answers = [_body({'code': 200, 'lrc': {'version': 1, 'lyric': lrc}})]
    p = m.alloc(96); m.call(PSYMS['ne_lyric_cache_path'], a0=m.cstr('4800'), a1=p, a2=96, count=2_000_000)
    cache = m.read_cstr(p)
    m.call(PSYMS['ne_play_step'], a0=1500, count=80_000_000)
    expect(m.call(PSYMS['ne_api_step'], count=120_000_000) == 1
           and any(q['url'].endswith('/api/song/lyric') and form_dict(q)['id'] == '4800' for q in m.site.reqs),
           f'dark playback queues the playing song lyric request on its own ({[q["url"] for q in m.site.reqs]})')
    expect(cache in m.fs and m.fs[cache] == b'\xef\xbb\xbf' + lrc.encode(),
           'the dark lyric fetch is cached in ne-lyrics')
    nreq = len(m.site.reqs)
    m.call(PSYMS['ne_play_step'], a0=2000, count=80_000_000)
    m.call(PSYMS['ne_play_step'], a0=2500, count=80_000_000)
    expect(len(m.site.reqs) == nreq and m.call(PSYMS['ne_api_step'], count=20_000_000) == 0,
           'a cached dark lyric is not requested again')

    # with Cache Off, dark playback starts no automatic lyric or cached-cover request
    mo = play_m([_url_answer(['4801'])], cls=LyricMachine)
    mo.fs[NE_CACHE_SET] = b'0\n'
    rows = _rows_buf(mo, _specs([4801]))
    expect(_s32(mo.call(PSYMS['ne_play_start'], a0=rows, a1=1, a2=0, a3=0, count=20_000_000)) == 0
           and _prep_run(mo, 1000) and mo.played is not None, 'Cache Off dark session starts')
    mo.play([mo.played[0][0]], 0); mo.play_status = 2; mo.screen(0)
    mo.site.reqs.clear(); mo.calls = []; mo.thread = None
    mo.call(PSYMS['ne_play_step'], a0=1500, count=80_000_000)
    expect(mo.call(PSYMS['ne_api_step'], count=20_000_000) == 0 and not mo.site.reqs and mo.thread is None,
           'Cache Off keeps dark playback free of automatic cache requests')

    # dark playing requests the current song's cached cover immediately; audio adoption reuses it
    audio = b'fLaC' + bytes(range(48))
    state = {'audio': audio}
    play_route = _cache_play_route(state)
    jpeg = {'rc': 0, 'code': 200, 'body': b'\xff\xd8\xff\xe0' + b'k' * 64, 'ctype': 'image/jpeg'}
    m = play_m([play_route])
    recs = _stream_start(m, [1237])
    m.play(recs, 0); m.play_status = 2; m.screen(0)
    m.thread = None; m.calls = []
    def cover_route(req):
        if req['url'].startswith('https://p1.music.126.net/'):
            return jpeg
        return play_route(req)
    m.site.answers = [cover_route]; m.site.reqs.clear()
    m.call(PSYMS['ne_play_step'], a0=1300, count=80_000_000)
    cover_url = 'https://p1.music.126.net/1237.jpg'
    cpath = _cache_cover_path(m, cover_url)
    expect(m.thread is not None and not m.site.reqs,
           'dark playback queues the current cached cover worker before any download runs')
    worker = m.thread
    m.call(worker[0], a0=worker[1], count=1 << 30)
    expect(len(m.site.reqs) == 1 and m.site.reqs[0]['url'] == cover_url + '?param=500y500'
           and m.fs.get(cpath) == jpeg['body'],
           'the dark cover worker downloads the 500 px cached cover into ne-cache-art')
    gen = m.call(PSYMS['ne_stream_gen'], count=1_000_000)
    url = m.read_cstr(m.word(recs[0] + O['REC_PATH']))
    part, done_path = _stream_paths(url, gen)
    _stream_put(m, part, audio)
    _stream_put(m, done_path, _stream_done_raw(url, gen, len(audio)))
    m.call(PSYMS['ne_play_step'], a0=1400, count=80_000_000)
    expect(m.fs.get(f'{NE_AUDIO_DIR}/1237.flac') == audio and NE_AUDIO_INDEX in m.fs
           and len(m.site.reqs) == 1,
           'dark stream adoption still saves the song and index and reuses the already cached cover')

    # a dark adoption also coalesces an earlier dirty LRU into its one index save
    m = play_m([_cache_play_route({'audio': audio})])
    _cache_file(m, '1500', 'flac', b'fLaC' + b'c' * 20)
    _cache_index(m, [{'id': '1500', 'title': 'Cached', 'size': 24, 'last': 1, 'saved': 1}], next_seq=5)
    recs = _stream_start(m, [1238])
    m.play(recs, 0); m.play_status = 2
    m.call(PSYMS['ne_play_step'], a0=1300, count=80_000_000)
    expect(s32(m.call(PSYMS['ne_cache_touch_lazy'], a0=m.cstr('1500'), count=5_000_000)) == 1,
           'a dirty LRU is pending before dark adoption')
    idx_dirty = bytes(m.fs[NE_AUDIO_INDEX])
    gen = m.call(PSYMS['ne_stream_gen'], count=1_000_000)
    url = m.read_cstr(m.word(recs[0] + O['REC_PATH']))
    part, done_path = _stream_paths(url, gen)
    _stream_put(m, part, audio)
    _stream_put(m, done_path, _stream_done_raw(url, gen, len(audio)))
    m.call(PSYMS['ne_play_step'], a0=1400, count=80_000_000)
    idx_new = bytes(m.fs[NE_AUDIO_INDEX])
    expect(idx_new != idx_dirty and b'1238' in idx_new and b'1500' in idx_new,
           'dark adoption writes the new song and pending LRU in the same single index save')



def _dl_site(m, st):
    """Scripted NetEase URL + audio server for the download queue tests."""
    def ans(req):
        url = req['url']
        if url.endswith('/api/song/enhance/player/url/v1'):
            st['url_reqs'] = st.get('url_reqs', 0) + 1
            if st.get('url_fail'):
                return {'rc': 0, 'code': 500, 'body': b''}
            ids = [str(x) for x in json.loads(form_dict(req)['ids'])]
            return _url_answer(ids, extra=st.get('extra'))
        if url.startswith('http://') or url.startswith('https://'):
            o = req['o']
            rng = o.get(10007)
            start = int(rng.rstrip('-')) if rng else 0
            if_range = m.read_cstr(m.word(o[10023])) if o.get(10023) else None
            st.setdefault('audio_reqs', []).append((url, start, if_range))
            if st.get('audio_code'):
                code = st['audio_code']; ctype = st.get('audio_ctype', 'text/plain')
                return {'rc': 0, 'code': code, 'body': b'error', 'length': 5, 'clen': 5, 'ctype': ctype, 'head': [f'Content-Type: {ctype}']}
            data = st.get('audio', b'fLaC' + bytes(range(64)))
            etag = st.get('etag', '"v1"')
            chunk = st.get('chunk', 65536)
            if start and st.get('honour', True) and (not if_range or if_range == f'If-Range: {etag}'):
                body = data[start:]
                head = ['Content-Type: audio/flac', f'Content-Range: bytes {start}-{len(data) - 1}/{len(data)}']
                if etag: head.append(f'ETag: {etag}')
                resp = {'code': 206, 'body': body, 'length': len(body), 'clen': len(body), 'ctype': 'audio/flac', 'head': head, 'chunk': chunk}
            else:
                head = ['Content-Type: audio/flac']
                if etag: head.append(f'ETag: {etag}')
                resp = {'code': 200, 'body': data, 'length': len(data), 'clen': len(data), 'ctype': 'audio/flac', 'head': head, 'chunk': chunk}
            if st.get('partial_fail'):
                resp.update(rc=18, partial=True, body=data[:st['partial_fail']], length=len(data), clen=len(data))
            if st.get('xfer'): resp['xfer'] = st['xfer']
            return resp
        return _body({'code': 200})
    return ans


def _dl_m(st=None):
    st = st if st is not None else {}
    m = _ne_cache_m()
    m.free_mb = 1024
    m.site = ApiSite(m, [_dl_site(m, st)]); m.curl_site = m.site
    return m, st


def _dl_clone(m, st):
    m2 = _ne_cache_m(); m2.free_mb = m.free_mb
    m2.fs = dict(m.fs); m2.present = set(m.present); m2.dirs = set(m.dirs)
    m2.listing = {k: list(v) for k, v in m.listing.items()}
    m2.site = ApiSite(m2, [_dl_site(m2, st)]); m2.curl_site = m2.site
    return m2


def _dl_worker(m):
    assert m.thread is not None, 'a download worker was started'
    fn, arg = m.thread; m.thread = None
    m.call(fn, a0=arg, count=1 << 30)


def _dl_info(m, sid):
    got, tot = m.alloc(4), m.alloc(4)
    r = m.call(PSYMS['ne_dl_progress'], a0=m.cstr(sid), a1=got, a2=tot, count=5_000_000)
    return _s32(r), m.word(got), m.word(tot)


def _dl_etag(m, sid, etag='"v1"'):
    _stream_put(m, f'{NE_DL_DIR}/{sid}.part.etag',
                struct.pack('<8s32s128s', b'NEDLRS1\0', str(sid).encode().ljust(32, b'\0'), etag.encode().ljust(128, b'\0')))


def download_tests(ctx):
    """Explicit NetEase download queue: add/skip, pause/resume/cancel, failure retry, restart .part resume, quota and isolation."""
    expect = ctx.expect
    audio = b'fLaC' + bytes(range(200))
    # add rows: duplicates, cached and already-queued rows skip; queue rows keep metadata and isolation
    m, st = _dl_m({'audio': audio, 'extra': {'7001': {'size': len(audio)}, '7002': {'size': len(audio)}}})
    _cache_file(m, '7000', 'flac', b'fLaC' + b'c' * 20)
    _cache_index(m, [{'id': '7000', 'title': 'Cached', 'size': 24, 'last': 1, 'saved': 1}])
    rows = _rows_buf(m, _specs([7000, 7001, 7001, 7002], title='Down', sub='Artist', art='https://p1.music.126.net/dl'))
    r = _s32(m.call(PSYMS['ne_dl_add'], a0=rows, a1=4, count=10_000_000))
    expect(r == 2 and m.call(PSYMS['ne_dl_count'], count=1_000_000) == 2
           and m.call(PSYMS['ne_dl_state'], a0=m.cstr('7001'), count=1_000_000) == NE_DL_QUEUED
           and m.call(PSYMS['ne_dl_state'], a0=m.cstr('7000'), count=1_000_000) == 0,
           f'add queues new songs, skips cached and duplicate rows ({r})')
    out = m.alloc(ROWS_SIZE); m.u.mem_write(out, bytes(ROWS_SIZE))
    n = _s32(m.call(PSYMS['ne_dl_rows'], a0=out, count=10_000_000))
    dr = [_row(m, m.word(out) + i * ROW_SIZE) for i in range(n)] if n > 0 else []
    m.call(PSYMS['ne_rows_free'], a0=out, count=1_000_000)
    expect(n == 2 and [x['id'] for x in dr] == ['7001', '7002'] and dr[0]['title'] == 'Down' and dr[0]['sub'] == 'Artist',
           f'queue rows list metadata in order ({dr})')
    idx = m.fs.get(NE_DL_INDEX, b'').decode('latin-1', 'replace')
    expect(idx.startswith('M1DL1 1\n') and '\t7001\tDown\tArtist\tAlbum\thttps://p1.music.126.net/dl\n' in idx
           and '\t7002\tDown\tArtist\tAlbum\thttps://p1.music.126.net/dl\n' in idx,
           f'the queue index is saved atomically on the card ({idx!r})')
    # complete one: fresh URL request, worker writes, adoption saves cache/cover and removes the queue entry
    m.call(PSYMS['ne_dl_step'], a0=1000, count=80_000_000)
    expect(not st.get('url_reqs') and not st.get('audio_reqs') and m.thread is not None,
           'the first queued entry queues a fresh URL request through the API worker')
    m.call(PSYMS['ne_api_step'], count=200_000_000)
    expect(st.get('url_reqs') == 1 and not st.get('audio_reqs'),
           'the API worker requests the download URL')
    m.call(PSYMS['ne_dl_step'], a0=1001, count=80_000_000)
    expect(m.call(PSYMS['ne_dl_state'], a0=m.cstr('7001'), count=1_000_000) == NE_DL_ACTIVE
           and _dl_info(m, '7001')[1:] == (0, len(audio)) and m.thread is not None,
           'the URL result starts the audio worker with the expected progress')
    _dl_worker(m)
    m.call(PSYMS['ne_dl_step'], a0=1100, count=80_000_000)
    buf = m.alloc(ENT_SIZE)
    expect(m.call(PSYMS['ne_cache_lookup'], a0=m.cstr('7001'), a1=buf, count=5_000_000) == 1
           and m.fs.get(f'{NE_AUDIO_DIR}/7001.flac') == audio
           and m.call(PSYMS['ne_dl_state'], a0=m.cstr('7001'), count=1_000_000) == 0
           and m.call(PSYMS['ne_dl_count'], count=1_000_000) == 1,
           'a completed download is adopted into the audio cache and removed from the queue')
    expect(_s32(m.call(PSYMS['ne_cache_path_ours'], a0=m.cstr(f'{NE_AUDIO_DIR}/7001.flac'), count=1_000_000)) == 1,
           'the adopted download uses the cache-owned audio path')
    # pause a queued entry, resume it, then cancel it
    expect(_s32(m.call(PSYMS['ne_dl_pause'], a0=m.cstr('7002'), count=1_000_000)) == 1
           and m.call(PSYMS['ne_dl_state'], a0=m.cstr('7002'), count=1_000_000) == NE_DL_PAUSED,
           'pause moves a queued entry to paused')
    st['url_reqs'] = 0
    m.call(PSYMS['ne_dl_step'], a0=1200, count=80_000_000)
    expect(st.get('url_reqs') == 0, 'a paused entry starts no URL request')
    expect(_s32(m.call(PSYMS['ne_dl_resume'], a0=m.cstr('7002'), count=1_000_000)) == 1
           and m.call(PSYMS['ne_dl_state'], a0=m.cstr('7002'), count=1_000_000) == NE_DL_QUEUED,
           'resume returns an entry to the queue')
    expect(_s32(m.call(PSYMS['ne_dl_cancel'], a0=m.cstr('7002'), count=1_000_000)) == 1
           and m.call(PSYMS['ne_dl_count'], count=1_000_000) == 0
           and m.call(PSYMS['ne_dl_state'], a0=m.cstr('7002'), count=1_000_000) == 0,
           'cancel removes a waiting entry')
    expect(m.fs.get(NE_DL_INDEX) == b'M1DL1 1\n', 'the queue index reflects the empty queue after cancel')

    # active pause keeps the .part; resume sends a Range request from the saved bytes and finishes
    st = {'audio': audio, 'extra': {'7101': {'size': len(audio)}}, 'chunk': 64}
    m, st = _dl_m(st)
    rows = _rows_buf(m, _specs([7101], title='Resume Me'))
    expect(_s32(m.call(PSYMS['ne_dl_add'], a0=rows, a1=1, count=10_000_000)) == 1, 'active pause fixture added')
    sid = m.cstr('7101')
    st['xfer'] = lambda u, sent, total: m.nested(PSYMS['ne_dl_pause'], sid) if sent >= 64 else None
    m.call(PSYMS['ne_dl_step'], a0=1000, count=80_000_000)
    m.call(PSYMS['ne_api_step'], count=200_000_000)
    m.call(PSYMS['ne_dl_step'], a0=1001, count=80_000_000)
    _dl_worker(m)
    m.call(PSYMS['ne_dl_step'], a0=1100, count=80_000_000)
    part = f'{NE_DL_DIR}/7101.part'
    expect(m.call(PSYMS['ne_dl_state'], a0=m.cstr('7101'), count=1_000_000) == NE_DL_PAUSED
           and m.fs.get(part) == audio[:64] and _dl_info(m, '7101')[1] == 64
           and m.call(PSYMS['ne_cache_lookup'], a0=m.cstr('7101'), a1=0, count=2_000_000) == 0,
           'pausing an active transfer aborts it and keeps its .part bytes')
    expect(_s32(m.call(PSYMS['ne_cache_clear'], count=20_000_000)) >= 0 and m.fs.get(part) == audio[:64]
           and m.call(PSYMS['ne_dl_state'], a0=m.cstr('7101'), count=1_000_000) == NE_DL_PAUSED,
           'clearing cached songs leaves partial download files and the queue alone')
    st.pop('xfer', None)
    expect(_s32(m.call(PSYMS['ne_dl_resume'], a0=m.cstr('7101'), count=1_000_000)) == 1, 'paused transfer resumes')
    m.call(PSYMS['ne_dl_step'], a0=1200, count=80_000_000)
    m.call(PSYMS['ne_api_step'], count=200_000_000)
    m.call(PSYMS['ne_dl_step'], a0=1201, count=80_000_000)
    _dl_worker(m)
    m.call(PSYMS['ne_dl_step'], a0=1300, count=80_000_000)
    reqs = st.get('audio_reqs', [])
    expect(len(reqs) == 2 and reqs[1][1] == 64 and m.fs.get(f'{NE_AUDIO_DIR}/7101.flac') == audio
           and m.call(PSYMS['ne_dl_count'], count=1_000_000) == 0,
           f'resume requests the remaining Range bytes and completes the song ({[(x[1], x[2]) for x in reqs]})')

    # active cancel deletes the partial file
    st = {'audio': audio, 'extra': {'7102': {'size': len(audio)}}, 'chunk': 64}
    m, st = _dl_m(st)
    rows = _rows_buf(m, _specs([7102]))
    m.call(PSYMS['ne_dl_add'], a0=rows, a1=1, count=10_000_000)
    sid = m.cstr('7102')
    st['xfer'] = lambda u, sent, total: m.nested(PSYMS['ne_dl_cancel'], sid) if sent >= 64 else None
    m.call(PSYMS['ne_dl_step'], a0=1000, count=80_000_000); m.call(PSYMS['ne_api_step'], count=200_000_000)
    m.call(PSYMS['ne_dl_step'], a0=1001, count=80_000_000); _dl_worker(m)
    m.call(PSYMS['ne_dl_step'], a0=1100, count=80_000_000)
    expect(m.call(PSYMS['ne_dl_count'], count=1_000_000) == 0
           and f'{NE_DL_DIR}/7102.part' not in m.fs and f'{NE_DL_DIR}/7102.part.etag' not in m.fs,
           'cancelling an active transfer removes its entry and partial files')

    # failure keeps FAILED state and retry downloads; a 500 or text/html is not adopted
    st = {'audio': audio, 'extra': {'7201': {'size': len(audio)}}, 'audio_code': 500}
    m, st = _dl_m(st)
    rows = _rows_buf(m, _specs([7201]))
    m.call(PSYMS['ne_dl_add'], a0=rows, a1=1, count=10_000_000)
    m.call(PSYMS['ne_dl_step'], a0=1000, count=80_000_000); m.call(PSYMS['ne_api_step'], count=200_000_000)
    m.call(PSYMS['ne_dl_step'], a0=1001, count=80_000_000); _dl_worker(m)
    m.call(PSYMS['ne_dl_step'], a0=1100, count=80_000_000)
    expect(m.call(PSYMS['ne_dl_state'], a0=m.cstr('7201'), count=1_000_000) == NE_DL_FAILED
           and m.call(PSYMS['ne_cache_lookup'], a0=m.cstr('7201'), a1=0, count=2_000_000) == 0,
           'a failed audio transfer marks the entry failed')
    st.pop('audio_code', None)
    expect(_s32(m.call(PSYMS['ne_dl_resume'], a0=m.cstr('7201'), count=1_000_000)) == 1, 'Retry requeues a failed entry')
    m.call(PSYMS['ne_dl_step'], a0=1200, count=80_000_000); m.call(PSYMS['ne_api_step'], count=200_000_000)
    m.call(PSYMS['ne_dl_step'], a0=1201, count=80_000_000); _dl_worker(m)
    m.call(PSYMS['ne_dl_step'], a0=1300, count=80_000_000)
    expect(m.fs.get(f'{NE_AUDIO_DIR}/7201.flac') == audio and m.call(PSYMS['ne_dl_count'], count=1_000_000) == 0,
           'a retried download completes into the cache')

    # restart: queue index and .part survive boot; a queued entry resumes at its offset
    st = {'audio': audio, 'extra': {'7301': {'size': len(audio)}}}
    m, st = _dl_m(st)
    rows = _rows_buf(m, _specs([7301], title='Restart Me'))
    m.call(PSYMS['ne_dl_add'], a0=rows, a1=1, count=10_000_000)
    m.call(PSYMS['ne_dl_step'], a0=1000, count=80_000_000); m.call(PSYMS['ne_api_step'], count=200_000_000)
    m.call(PSYMS['ne_dl_step'], a0=1001, count=80_000_000)   # URL known, worker starts; save index before finishing
    # simulate a power cut after 96 bytes reached the part
    st2 = {'audio': audio, 'extra': {'7301': {'size': len(audio)}}}
    m2 = _dl_clone(m, st2)
    _stream_put(m2, f'{NE_DL_DIR}/7301.part', audio[:96])
    _dl_etag(m2, '7301')
    m2.call(PSYMS['ne_dl_boot'], count=20_000_000)
    expect(m2.call(PSYMS['ne_dl_count'], count=1_000_000) == 1
           and m2.call(PSYMS['ne_dl_state'], a0=m2.cstr('7301'), count=1_000_000) == NE_DL_QUEUED
           and _dl_info(m2, '7301')[1] == 96,
           'restart loads the saved queue and sees the .part length')
    m2.call(PSYMS['ne_dl_step'], a0=2000, count=80_000_000); m2.call(PSYMS['ne_api_step'], count=200_000_000)
    m2.call(PSYMS['ne_dl_step'], a0=2001, count=80_000_000); _dl_worker(m2)
    m2.call(PSYMS['ne_dl_step'], a0=2100, count=80_000_000)
    expect(len(st2.get('audio_reqs', [])) == 1 and st2['audio_reqs'][0][1] == 96
           and m2.fs.get(f'{NE_AUDIO_DIR}/7301.flac') == audio,
           f'restored .part resumes with Range at its saved offset ({st2.get("audio_reqs")})')

    # 8 GiB shared quota evicts an unprotected cached song before a download; protected/no room fails
    big = 8 << 30
    audio2 = b'fLaC' + b'n' * 120
    st = {'audio': audio2, 'extra': {'7401': {'size': len(audio2)}}}
    m, st = _dl_m(st)
    _cache_file(m, '7400', 'flac', b'fLaC' + b'o' * 20)
    _cache_index(m, [{'id': '7400', 'title': 'Old', 'size': 100, 'last': 1, 'saved': 1}] +
                 _cache_fill(m, big - len(audio2), 7410, last=20, saved=2), next_seq=100)
    rows = _rows_buf(m, _specs([7401]))
    m.call(PSYMS['ne_dl_add'], a0=rows, a1=1, count=10_000_000)
    m.call(PSYMS['ne_dl_step'], a0=1000, count=80_000_000); m.call(PSYMS['ne_api_step'], count=200_000_000)
    m.call(PSYMS['ne_dl_step'], a0=1001, count=80_000_000)
    expect(f'{NE_AUDIO_DIR}/7400.flac' not in m.fs
           and m.call(PSYMS['ne_cache_lookup'], a0=m.cstr('7400'), a1=0, count=2_000_000) == 0
           and m.call(PSYMS['ne_dl_state'], a0=m.cstr('7401'), count=1_000_000) == NE_DL_ACTIVE,
           'starting a download evicts the least-recently-used cached song for room')
    _dl_worker(m); m.call(PSYMS['ne_dl_step'], a0=1100, count=80_000_000)
    expect(m.fs.get(f'{NE_AUDIO_DIR}/7401.flac') == audio2, 'the evicted room lets the download be adopted')
    st = {'audio': audio2, 'extra': {'7402': {'size': len(audio2)}}}
    m, st = _dl_m(st)
    _cache_file(m, '7403', 'flac', b'fLaC' + b'p' * 20)
    _p_entries = [{'id': '7403', 'title': 'Protected', 'size': 512 << 20, 'last': 1, 'saved': 1}] + \
                 _cache_fill(m, big - 100 - (512 << 20), 7420, last=2, saved=2)
    _cache_index(m, _p_entries, next_seq=100)
    _cache_protect_ids(m, [e['id'] for e in _p_entries])
    rows = _rows_buf(m, _specs([7402]))
    m.call(PSYMS['ne_dl_add'], a0=rows, a1=1, count=10_000_000)
    m.call(PSYMS['ne_dl_step'], a0=1000, count=80_000_000); m.call(PSYMS['ne_api_step'], count=200_000_000)
    m.call(PSYMS['ne_dl_step'], a0=1001, count=80_000_000)
    expect(m.call(PSYMS['ne_dl_state'], a0=m.cstr('7402'), count=1_000_000) == NE_DL_FAILED
           and f'{NE_AUDIO_DIR}/7403.flac' in m.fs and f'{NE_AUDIO_DIR}/7402.flac' not in m.fs,
           'a protected 8 GiB cache refuses a download with no room')

    # server ignores Range (200): restart from zero and complete with the full file
    st = {'audio': audio, 'extra': {'7501': {'size': len(audio)}}, 'honour': False}
    m, st = _dl_m(st)
    rows = _rows_buf(m, _specs([7501]))
    m.call(PSYMS['ne_dl_add'], a0=rows, a1=1, count=10_000_000)
    _stream_put(m, f'{NE_DL_DIR}/7501.part', audio[:64])
    _dl_etag(m, '7501')
    m.call(PSYMS['ne_dl_step'], a0=1000, count=80_000_000); m.call(PSYMS['ne_api_step'], count=200_000_000)
    m.call(PSYMS['ne_dl_step'], a0=1001, count=80_000_000); _dl_worker(m)
    m.call(PSYMS['ne_dl_step'], a0=1100, count=80_000_000)
    reqs = st.get('audio_reqs', [])
    expect(len(reqs) == 2 and [r[1] for r in reqs] == [64, 0] and m.fs.get(f'{NE_AUDIO_DIR}/7501.flac') == audio
           and m.call(PSYMS['ne_dl_count'], count=1_000_000) == 0,
           f'a resumed download whose server ignores Range restarts from zero and completes ({[(r[1], r[2]) for r in reqs]})')

    # a changed ETag mismatches If-Range: the server sends 200 and the transfer restarts fresh
    st = {'audio': audio, 'extra': {'7502': {'size': len(audio)}}, 'honour': True, 'etag': '"new"'}
    m, st = _dl_m(st)
    rows = _rows_buf(m, _specs([7502]))
    m.call(PSYMS['ne_dl_add'], a0=rows, a1=1, count=10_000_000)
    _stream_put(m, f'{NE_DL_DIR}/7502.part', audio[:64])
    _dl_etag(m, '7502', '"old"')
    m.call(PSYMS['ne_dl_step'], a0=1000, count=80_000_000); m.call(PSYMS['ne_api_step'], count=200_000_000)
    m.call(PSYMS['ne_dl_step'], a0=1001, count=80_000_000); _dl_worker(m)
    m.call(PSYMS['ne_dl_step'], a0=1100, count=80_000_000)
    reqs = st.get('audio_reqs', [])
    _has = m.fs.get(f'{NE_AUDIO_DIR}/7502.flac') == audio
    _st = m.call(PSYMS['ne_dl_state'], a0=m.cstr('7502'), count=1_000_000)
    expect(len(reqs) == 2 and reqs[0][1] == 64 and reqs[0][2] == 'If-Range: "old"' and reqs[1][1] == 0
           and _has,
           f'an ETag mismatch on resume restarts the download fresh ({[(r[1], r[2]) for r in reqs]}, file={_has}, state={_st}, err={m.call(PSYMS["ne_dl_error"], a0=m.cstr("7502"), count=1_000_000)})')

    # no strong ETag record: a partial is not spliced; a changed expected size/type restarts from zero
    st = {'audio': audio, 'extra': {'7503': {'size': len(audio)}}}
    m, st = _dl_m(st)
    rows = _rows_buf(m, _specs([7503]))
    m.call(PSYMS['ne_dl_add'], a0=rows, a1=1, count=10_000_000)
    _stream_put(m, f'{NE_DL_DIR}/7503.part', audio[:64])
    m.call(PSYMS['ne_dl_step'], a0=1000, count=80_000_000); m.call(PSYMS['ne_api_step'], count=200_000_000)
    m.call(PSYMS['ne_dl_step'], a0=1001, count=80_000_000); _dl_worker(m)
    m.call(PSYMS['ne_dl_step'], a0=1100, count=80_000_000)
    reqs = st.get('audio_reqs', [])
    expect(len(reqs) == 1 and reqs[0][1] == 0 and m.fs.get(f'{NE_AUDIO_DIR}/7503.flac') == audio,
           f'a partial without a strong ETag record restarts fresh from zero ({[(r[1], r[2]) for r in reqs]})')
    st = {'audio': audio, 'extra': {'7504': {'size': len(audio)}}, 'chunk': 64, 'partial_fail': 128}
    m, st = _dl_m(st)
    rows = _rows_buf(m, _specs([7504]))
    m.call(PSYMS['ne_dl_add'], a0=rows, a1=1, count=10_000_000)
    m.call(PSYMS['ne_dl_step'], a0=1000, count=80_000_000); m.call(PSYMS['ne_api_step'], count=200_000_000)
    m.call(PSYMS['ne_dl_step'], a0=1001, count=80_000_000); _dl_worker(m)
    m.call(PSYMS['ne_dl_step'], a0=1100, count=80_000_000)
    new_audio = b'fLaC' + b'Q' * 240
    st['audio'] = new_audio; st['extra']['7504']['size'] = len(new_audio); st.pop('partial_fail', None); st['audio_reqs'] = []
    m.call(PSYMS['ne_dl_resume'], a0=m.cstr('7504'), count=1_000_000)
    m.call(PSYMS['ne_dl_step'], a0=1200, count=80_000_000); m.call(PSYMS['ne_api_step'], count=200_000_000)
    m.call(PSYMS['ne_dl_step'], a0=1201, count=80_000_000); _dl_worker(m)
    m.call(PSYMS['ne_dl_step'], a0=1300, count=80_000_000)
    reqs = st.get('audio_reqs', [])
    expect(reqs and reqs[0][1] == 0 and m.fs.get(f'{NE_AUDIO_DIR}/7504.flac') == new_audio,
           f'a changed expected download size restarts fresh from zero ({[(r[1], r[2]) for r in reqs]})')

    # NetEase CDN's unquoted ETag is accepted as a strong resume validator and saved on partial failure
    st = {'audio': audio, 'extra': {'7505': {'size': len(audio)}}, 'chunk': 64, 'partial_fail': 128, 'etag': 'abc123'}
    m, st = _dl_m(st)
    rows = _rows_buf(m, _specs([7505]))
    m.call(PSYMS['ne_dl_add'], a0=rows, a1=1, count=10_000_000)
    m.call(PSYMS['ne_dl_step'], a0=1000, count=80_000_000); m.call(PSYMS['ne_api_step'], count=200_000_000)
    m.call(PSYMS['ne_dl_step'], a0=1001, count=80_000_000); _dl_worker(m)
    m.call(PSYMS['ne_dl_step'], a0=1100, count=80_000_000)
    etag_raw = m.fs.get(f'{NE_DL_DIR}/7505.part.etag', b'')
    expect(etag_raw.endswith(b'abc123' + b'\0' * (128 - 6)) and m.fs.get(f'{NE_DL_DIR}/7505.part') == audio[:128],
           'a partial failure saves the unquoted NetEase ETag record')
    st.pop('partial_fail', None)
    m.call(PSYMS['ne_dl_resume'], a0=m.cstr('7505'), count=1_000_000)
    m.call(PSYMS['ne_dl_step'], a0=1200, count=80_000_000); m.call(PSYMS['ne_api_step'], count=200_000_000)
    m.call(PSYMS['ne_dl_step'], a0=1201, count=80_000_000); _dl_worker(m)
    m.call(PSYMS['ne_dl_step'], a0=1300, count=80_000_000)
    reqs = st.get('audio_reqs', [])
    expect(len(reqs) == 2 and reqs[1][1] == 128 and reqs[1][2] == 'If-Range: abc123'
           and m.fs.get(f'{NE_AUDIO_DIR}/7505.flac') == audio,
           f'an unquoted NetEase ETag resumes with Range and If-Range ({[(r[1], r[2]) for r in reqs]})')

    # cancel an active download then re-add the same song before the old worker ends: the new entry stays queued and completes
    st = {'audio': audio, 'extra': {'7506': {'size': len(audio)}}, 'chunk': 64}
    m, st = _dl_m(st)
    rows = _rows_buf(m, _specs([7506]))
    m.call(PSYMS['ne_dl_add'], a0=rows, a1=1, count=10_000_000)
    m.call(PSYMS['ne_dl_step'], a0=1000, count=80_000_000); m.call(PSYMS['ne_api_step'], count=200_000_000)
    m.call(PSYMS['ne_dl_step'], a0=1001, count=80_000_000)
    m.call(PSYMS['ne_dl_cancel'], a0=m.cstr('7506'), count=1_000_000)
    m.call(PSYMS['ne_dl_add'], a0=rows, a1=1, count=10_000_000)
    expect(m.call(PSYMS['ne_dl_state'], a0=m.cstr('7506'), count=1_000_000) == NE_DL_QUEUED
           and m.call(PSYMS['ne_dl_count'], count=1_000_000) == 1,
           're-adding a song while its old worker is cancelling keeps the new entry queued')
    _dl_worker(m)
    m.call(PSYMS['ne_dl_step'], a0=1100, count=80_000_000)
    expect(m.call(PSYMS['ne_dl_count'], count=1_000_000) == 1
           and m.call(PSYMS['ne_dl_state'], a0=m.cstr('7506'), count=1_000_000) in (NE_DL_QUEUED, NE_DL_ACTIVE),
           'the cancelled worker completion does not remove the re-added entry')
    m.call(PSYMS['ne_api_step'], count=200_000_000)
    m.call(PSYMS['ne_dl_step'], a0=1200, count=80_000_000); _dl_worker(m)
    m.call(PSYMS['ne_dl_step'], a0=1300, count=80_000_000)
    expect(m.fs.get(f'{NE_AUDIO_DIR}/7506.flac') == audio and m.call(PSYMS['ne_dl_count'], count=1_000_000) == 0,
           'the re-added download completes after the cancelled worker is reaped')

    # card reserve: less than 32 MiB free refuses a download without writing; retry after freeing space completes
    st = {'audio': audio, 'extra': {'7601': {'size': len(audio)}}}
    m, st = _dl_m(st)
    m.free_mb = 32
    rows = _rows_buf(m, _specs([7601]))
    m.call(PSYMS['ne_dl_add'], a0=rows, a1=1, count=10_000_000)
    m.call(PSYMS['ne_dl_step'], a0=1000, count=80_000_000); m.call(PSYMS['ne_api_step'], count=200_000_000)
    m.call(PSYMS['ne_dl_step'], a0=1001, count=80_000_000)
    expect(m.call(PSYMS['ne_dl_state'], a0=m.cstr('7601'), count=1_000_000) == NE_DL_FAILED
           and not st.get('audio_reqs') and f'{NE_DL_DIR}/7601.part' not in m.fs,
           'the 32 MiB card reserve refuses a download before writing any bytes')
    m.free_mb = 1024
    m.call(PSYMS['ne_dl_resume'], a0=m.cstr('7601'), count=1_000_000)
    m.call(PSYMS['ne_dl_step'], a0=1200, count=80_000_000); m.call(PSYMS['ne_api_step'], count=200_000_000)
    m.call(PSYMS['ne_dl_step'], a0=1201, count=80_000_000); _dl_worker(m)
    m.call(PSYMS['ne_dl_step'], a0=1300, count=80_000_000)
    expect(m.fs.get(f'{NE_AUDIO_DIR}/7601.flac') == audio, 'freeing card space lets the retried download complete')

    # a 200 text/html answer (and a disguised HTML body) is rejected and never adopted
    st = {'audio': audio, 'extra': {'7701': {'size': len(audio)}}, 'audio_code': 200, 'audio_ctype': 'text/html'}
    m, st = _dl_m(st)
    rows = _rows_buf(m, _specs([7701]))
    m.call(PSYMS['ne_dl_add'], a0=rows, a1=1, count=10_000_000)
    m.call(PSYMS['ne_dl_step'], a0=1000, count=80_000_000); m.call(PSYMS['ne_api_step'], count=200_000_000)
    m.call(PSYMS['ne_dl_step'], a0=1001, count=80_000_000); _dl_worker(m)
    m.call(PSYMS['ne_dl_step'], a0=1100, count=80_000_000)
    expect(m.call(PSYMS['ne_dl_state'], a0=m.cstr('7701'), count=1_000_000) == NE_DL_FAILED
           and m.call(PSYMS['ne_cache_lookup'], a0=m.cstr('7701'), a1=0, count=2_000_000) == 0
           and f'{NE_AUDIO_DIR}/7701.flac' not in m.fs,
           'a 200 text/html download answer is rejected and not adopted')
    st = {'audio': b'<html>not audio</html>', 'extra': {'7702': {'size': 22}}}
    m, st = _dl_m(st)
    rows = _rows_buf(m, _specs([7702]))
    m.call(PSYMS['ne_dl_add'], a0=rows, a1=1, count=10_000_000)
    m.call(PSYMS['ne_dl_step'], a0=1000, count=80_000_000); m.call(PSYMS['ne_api_step'], count=200_000_000)
    m.call(PSYMS['ne_dl_step'], a0=1001, count=80_000_000); _dl_worker(m)
    m.call(PSYMS['ne_dl_step'], a0=1100, count=80_000_000)
    expect(m.call(PSYMS['ne_dl_state'], a0=m.cstr('7702'), count=1_000_000) == NE_DL_FAILED
           and f'{NE_AUDIO_DIR}/7702.flac' not in m.fs and f'{NE_DL_DIR}/7702.part' not in m.fs,
           'an HTML body disguised as audio is rejected by the first-byte check')

    # a partial network failure keeps the .part and its ETag; Retry resumes with Range from the saved bytes
    st = {'audio': audio, 'extra': {'7703': {'size': len(audio)}}, 'chunk': 64, 'partial_fail': 128}
    m, st = _dl_m(st)
    rows = _rows_buf(m, _specs([7703]))
    m.call(PSYMS['ne_dl_add'], a0=rows, a1=1, count=10_000_000)
    m.call(PSYMS['ne_dl_step'], a0=1000, count=80_000_000); m.call(PSYMS['ne_api_step'], count=200_000_000)
    m.call(PSYMS['ne_dl_step'], a0=1001, count=80_000_000); _dl_worker(m)
    m.call(PSYMS['ne_dl_step'], a0=1100, count=80_000_000)
    expect(m.call(PSYMS['ne_dl_state'], a0=m.cstr('7703'), count=1_000_000) == NE_DL_FAILED
           and m.fs.get(f'{NE_DL_DIR}/7703.part') == audio[:128] and f'{NE_DL_DIR}/7703.part.etag' in m.fs,
           'a partial network failure keeps the partial bytes and ETag for retry')
    st.pop('partial_fail', None)
    m.call(PSYMS['ne_dl_resume'], a0=m.cstr('7703'), count=1_000_000)
    m.call(PSYMS['ne_dl_step'], a0=1200, count=80_000_000); m.call(PSYMS['ne_api_step'], count=200_000_000)
    m.call(PSYMS['ne_dl_step'], a0=1201, count=80_000_000); _dl_worker(m)
    m.call(PSYMS['ne_dl_step'], a0=1300, count=80_000_000)
    reqs = st.get('audio_reqs', [])
    expect(len(reqs) == 2 and reqs[1][1] == 128 and m.fs.get(f'{NE_AUDIO_DIR}/7703.flac') == audio,
           f'Retry resumes a partial transfer with Range at the saved offset ({[(r[1], r[2]) for r in reqs]})')

    # a pre-header failure on resume preserves the old .part/ETag and retries from the same offset
    st = {'audio': audio, 'extra': {'7704': {'size': len(audio)}}, 'audio_code': 500}
    m, st = _dl_m(st)
    rows = _rows_buf(m, _specs([7704]))
    m.call(PSYMS['ne_dl_add'], a0=rows, a1=1, count=10_000_000)
    _stream_put(m, f'{NE_DL_DIR}/7704.part', audio[:64])
    _dl_etag(m, '7704')
    m.call(PSYMS['ne_dl_step'], a0=1000, count=80_000_000); m.call(PSYMS['ne_api_step'], count=200_000_000)
    m.call(PSYMS['ne_dl_step'], a0=1001, count=80_000_000); _dl_worker(m)
    m.call(PSYMS['ne_dl_step'], a0=1100, count=80_000_000)
    expect(m.call(PSYMS['ne_dl_state'], a0=m.cstr('7704'), count=1_000_000) == NE_DL_FAILED
           and m.fs.get(f'{NE_DL_DIR}/7704.part') == audio[:64] and f'{NE_DL_DIR}/7704.part.etag' in m.fs,
           'a 500 before response body keeps the existing partial and ETag')
    st.pop('audio_code', None)
    m.call(PSYMS['ne_dl_resume'], a0=m.cstr('7704'), count=1_000_000)
    m.call(PSYMS['ne_dl_step'], a0=1200, count=80_000_000); m.call(PSYMS['ne_api_step'], count=200_000_000)
    m.call(PSYMS['ne_dl_step'], a0=1201, count=80_000_000); _dl_worker(m)
    m.call(PSYMS['ne_dl_step'], a0=1300, count=80_000_000)
    reqs = st.get('audio_reqs', [])
    expect(reqs and reqs[-1][1] == 64 and m.fs.get(f'{NE_AUDIO_DIR}/7704.flac') == audio,
           'the retry after a pre-header failure resumes at the preserved offset')

    # pause then immediate resume before the old worker finishes preserves QUEUED and completes
    st = {'audio': audio, 'extra': {'7705': {'size': len(audio)}}, 'chunk': 64}
    m, st = _dl_m(st)
    rows = _rows_buf(m, _specs([7705]))
    m.call(PSYMS['ne_dl_add'], a0=rows, a1=1, count=10_000_000)
    sid = m.cstr('7705')
    def pause_resume(u, sent, total):
        if sent >= 64 and not st.get('pr'):
            st['pr'] = True
            m.nested(PSYMS['ne_dl_pause'], sid)
            m.nested(PSYMS['ne_dl_resume'], sid)
    st['xfer'] = pause_resume
    m.call(PSYMS['ne_dl_step'], a0=1000, count=80_000_000); m.call(PSYMS['ne_api_step'], count=200_000_000)
    m.call(PSYMS['ne_dl_step'], a0=1001, count=80_000_000); _dl_worker(m)
    m.call(PSYMS['ne_dl_step'], a0=1100, count=80_000_000)
    pr_state = m.call(PSYMS['ne_dl_state'], a0=sid, count=1_000_000)
    expect(pr_state in (NE_DL_QUEUED, NE_DL_ACTIVE),
           f'resuming while the paused worker finishes keeps the entry active/queued ({pr_state})')
    m.call(PSYMS['ne_api_step'], count=200_000_000)
    m.call(PSYMS['ne_dl_step'], a0=1200, count=80_000_000); _dl_worker(m)
    m.call(PSYMS['ne_dl_step'], a0=1300, count=80_000_000)
    expect(m.fs.get(f'{NE_AUDIO_DIR}/7705.flac') == audio and m.call(PSYMS['ne_dl_count'], count=1_000_000) == 0,
           'the requeued entry then finishes and is adopted')

    # no card: a queued download fails without writing; the queue can complete after the card mounts
    st = {'audio': audio, 'extra': {'7801': {'size': len(audio)}}}
    m, st = _dl_m(st)
    rows = _rows_buf(m, _specs([7801]))
    m.call(PSYMS['ne_dl_add'], a0=rows, a1=1, count=10_000_000)
    m.card_mounted = False
    m.call(PSYMS['ne_dl_step'], a0=1000, count=80_000_000); m.call(PSYMS['ne_api_step'], count=200_000_000)
    m.call(PSYMS['ne_dl_step'], a0=1001, count=80_000_000)
    expect(m.call(PSYMS['ne_dl_state'], a0=m.cstr('7801'), count=1_000_000) == NE_DL_FAILED
           and not st.get('audio_reqs') and f'{NE_DL_DIR}/7801.part' not in m.fs,
           'an unmounted card refuses the download without creating a partial file')
    m.card_mounted = True
    m.call(PSYMS['ne_dl_resume'], a0=m.cstr('7801'), count=1_000_000)
    m.call(PSYMS['ne_dl_step'], a0=1200, count=80_000_000); m.call(PSYMS['ne_api_step'], count=200_000_000)
    m.call(PSYMS['ne_dl_step'], a0=1201, count=80_000_000); _dl_worker(m)
    m.call(PSYMS['ne_dl_step'], a0=1300, count=80_000_000)
    expect(m.fs.get(f'{NE_AUDIO_DIR}/7801.flac') == audio, 'the retry completes once the card is mounted')

    # corrupt queue index preserves existing partial files instead of deleting them
    st = {'audio': audio, 'extra': {'7802': {'size': len(audio)}}}
    m, st = _dl_m(st)
    rows = _rows_buf(m, _specs([7802], title='Corrupt'))
    m.call(PSYMS['ne_dl_add'], a0=rows, a1=1, count=10_000_000)
    m2 = _dl_clone(m, {})
    _stream_put(m2, f'{NE_DL_DIR}/7802.part', audio[:64])
    _dl_etag(m2, '7802')
    m2.fs[NE_DL_INDEX] = b'not a queue index\n'
    m2.call(PSYMS['ne_dl_boot'], count=20_000_000)
    expect(m2.fs.get(f'{NE_DL_DIR}/7802.part') == audio[:64] and f'{NE_DL_DIR}/7802.part.etag' in m2.fs,
           'a corrupt queue index does not delete partial download files')

    # kill switch blocks a queued start and pauses an active transfer, keeping its queue entry
    st = {'audio': audio, 'extra': {'7803': {'size': len(audio)}}}
    m, st = _dl_m(st)
    rows = _rows_buf(m, _specs([7803]))
    m.call(PSYMS['ne_dl_add'], a0=rows, a1=1, count=10_000_000)
    m.present.add('/mnt/mmc/m1plus-off')
    m.call(PSYMS['ne_dl_step'], a0=1000, count=80_000_000)
    expect(not st.get('url_reqs') and not st.get('audio_reqs')
           and m.call(PSYMS['ne_dl_state'], a0=m.cstr('7803'), count=1_000_000) == NE_DL_QUEUED,
           'the kill switch blocks a queued download from starting')
    m.present.discard('/mnt/mmc/m1plus-off')
    m.call(PSYMS['ne_dl_count'], count=1_000_000)
    m.call(PSYMS['ne_dl_step'], a0=1100, count=80_000_000); m.call(PSYMS['ne_api_step'], count=200_000_000)
    m.call(PSYMS['ne_dl_step'], a0=1101, count=80_000_000)
    m.present.add('/mnt/mmc/m1plus-off')
    m.call(PSYMS['ne_dl_step'], a0=1200, count=80_000_000)
    _dl_worker(m)
    m.call(PSYMS['ne_dl_step'], a0=1300, count=80_000_000)
    expect(m.call(PSYMS['ne_dl_state'], a0=m.cstr('7803'), count=1_000_000) == NE_DL_PAUSED
           and not st.get('audio_reqs') and f'{NE_AUDIO_DIR}/7803.flac' not in m.fs,
           'the kill switch pauses an active transfer without adopting it')
    m.present.discard('/mnt/mmc/m1plus-off')
    m.call(PSYMS['ne_dl_resume'], a0=m.cstr('7803'), count=1_000_000)
    m.call(PSYMS['ne_dl_step'], a0=1400, count=80_000_000); m.call(PSYMS['ne_api_step'], count=200_000_000)
    m.call(PSYMS['ne_dl_step'], a0=1401, count=80_000_000); _dl_worker(m)
    m.call(PSYMS['ne_dl_step'], a0=1500, count=80_000_000)
    expect(m.fs.get(f'{NE_AUDIO_DIR}/7803.flac') == audio, 'the paused download completes after the kill switch is removed')

    # sign-out clear removes queue entries and parts but leaves completed cached songs
    st = {'audio': audio, 'extra': {'7804': {'size': len(audio)}}}
    m, st = _dl_m(st)
    _cache_file(m, '7805', 'flac', b'fLaC' + b'c' * 20)
    _cache_index(m, [{'id': '7805', 'title': 'Keep', 'size': 24, 'last': 1, 'saved': 1}])
    rows = _rows_buf(m, _specs([7804]))
    m.call(PSYMS['ne_dl_add'], a0=rows, a1=1, count=10_000_000)
    _stream_put(m, f'{NE_DL_DIR}/7804.part', audio[:32])
    _dl_etag(m, '7804')
    m.call(PSYMS['ne_dl_clear'], count=10_000_000)
    expect(m.call(PSYMS['ne_dl_count'], count=1_000_000) == 0
           and f'{NE_DL_DIR}/7804.part' not in m.fs and f'{NE_DL_DIR}/7804.part.etag' not in m.fs
           and f'{NE_AUDIO_DIR}/7805.flac' in m.fs and m.call(PSYMS['ne_cache_lookup'], a0=m.cstr('7805'), a1=0, count=2_000_000) == 1,
           'sign-out clears the queue/parts and keeps completed cached songs')


def download_ui_tests(ctx):
    """NetEase download controls in the page: row Download/Pause/Resume/Cancel, playlist Download row, Downloads page progress."""
    expect = ctx.expect
    audio = b'fLaC' + bytes(range(80))
    # logged page -> daily songs -> track row sheet offers Download; its states drive Pause/Resume/Cancel
    m = page_m([], logged=True)
    state = {'audio': audio, 'extra': {'1001': {'size': len(audio)}}}
    route_ = _page_route(state)
    def ans(req):
        u = req['url']
        if u.endswith('/api/song/enhance/player/url/v1') or u.startswith('https://m7.') or u.startswith('http://m7.'):
            return _dl_site(m, state)(req)
        if u.endswith('/api/v3/discovery/recommend/songs'):
            a = json.loads(SONG_A); a['fee'] = 0; a.pop('freeTrialInfo', None)
            return _body({'code': 200, 'data': {'dailySongs': [a, json.loads(SONG_B)]}})
        return route_(req)
    m.site = ApiSite(m, [ans]); m.curl_site = m.site
    expect(page_open(m) == 0 and m.call(PSYMS['ne_api_step'], count=200_000_000) == 1, 'download UI session opens')
    page_tick(m)
    _drain_likes(m)
    page_tap(m, text_y(m, 'Recommendations')); page_tap(m, text_y(m, 'Daily Recommendations'))
    m.call(PSYMS['ne_api_step'], count=200_000_000); page_tick(m)
    page_tap(m, text_y(m, 'Song A'), x=300)
    expect(m.wtext.get(m.widgets['rm_label0']) == 'Play Now' and m.wtext.get(m.widgets['rm_label1']) == 'Like'
           and m.wtext.get(m.widgets['rm_label2']) == 'Play Next' and m.wtext.get(m.widgets['rm_label3']) == 'Play After'
           and m.wtext.get(m.widgets['rm_label4']) == 'Download',
           f'the track row sheet adds Play Next / Play After and Download ({m.wtext.get(m.widgets["rm_label4"])})')
    page_click(m, 'rm_item4')
    added_toasts = toasts(m)
    expect(m.call(PSYMS['ne_dl_count'], count=1_000_000) == 1
           and m.call(PSYMS['ne_dl_state'], a0=m.cstr('1001'), count=1_000_000) == NE_DL_QUEUED
           and 'Downloading 1 song' in added_toasts,
           f'the row Download action queues that song ({added_toasts})')
    page_tap(m, text_y(m, 'Song A'), x=300)
    expect(m.wtext.get(m.widgets['rm_label4']) == 'Pause Download' and m.wtext.get(m.widgets['rm_label5']) == 'Cancel Download',
           f'a queued row offers Pause Download and Cancel Download ({m.wtext.get(m.widgets["rm_label4"])}, {m.wtext.get(m.widgets["rm_label5"])})')
    page_click(m, 'rm_item4')
    expect(m.call(PSYMS['ne_dl_state'], a0=m.cstr('1001'), count=1_000_000) == NE_DL_PAUSED, 'Pause Download pauses the row')
    page_tap(m, text_y(m, 'Song A'), x=300)
    expect(m.wtext.get(m.widgets['rm_label4']) == 'Resume Download', 'a paused row offers Resume Download')
    page_click(m, 'rm_item4')
    expect(m.call(PSYMS['ne_dl_state'], a0=m.cstr('1001'), count=1_000_000) == NE_DL_QUEUED, 'Resume Download requeues the row')
    page_tap(m, text_y(m, 'Song A'), x=300); page_click(m, 'rm_item5')
    expect(m.call(PSYMS['ne_dl_count'], count=1_000_000) == 0, 'Cancel Download removes the queued row')
    # playlist-level Download in the "..." popup queues all playable rows (Song A + Song B; Song A is already cached? use new queue)
    page_click(m, 'btn_return'); page_click(m, 'btn_return')
    page_tap(m, text_y(m, 'Recommendations')); page_tap(m, text_y(m, 'Daily Recommendations'))
    m.call(PSYMS['ne_api_step'], count=200_000_000); page_tick(m)
    page_click(m, 'btn_more')
    expect(vis(m, 'vs_card') == (1, 1) and vis(m, 'rp_card') == (0, 0)
           and vis(m, 'vs_item6') == (1, 1) and vis(m, 'vs_item7') == (0, 0)
           and m.wtext.get(m.widgets['vs_label6']) == 'Select'
           and m.props.get((m.widgets['vs_card'], 'style:normal:bg_image')) == 'vs_glass5',
           'a song list card offers Select only, not Download or the account popup')
    page_click(m, 'vs_item6')
    page_click(m, 'btn_selall')
    page_click(m, 'ne_dl')
    expect(m.call(PSYMS['ne_dl_count'], count=1_000_000) == 2 and vis(m, 'ne_bar') == (0, 0),
           'selecting all songs and tapping the select-bar Download queues all song rows')
    page_click(m, 'btn_return'); page_click(m, 'btn_return')
    # root shows Downloads while the queue is non-empty (Cached Songs is below it in the scrolled list)
    texts = paint_text(m)
    off = max(0, m.props.get((m.sv, 'virtual_h'), O['GRID_VIEW_H']) - O['GRID_VIEW_H'])
    bottom_texts = paint_text(m, off)
    expect('Downloads' in texts and 'Cached Songs' in bottom_texts
           and bottom_texts.index('Downloads') < bottom_texts.index('Cached Songs'),
           f'the root shows Downloads before Cached Songs when a download is queued ({texts}, {bottom_texts})')
    page_tap(m, text_y(m, 'Downloads'))
    t = paint_text(m)
    expect('Song A' in t and 'Song B' in t and 'Waiting' in t, f'Downloads lists queued songs with their state ({t})')
    # start the first transfer: progress appears in the row
    m.call(PSYMS['ne_dl_step'], a0=1000, count=80_000_000); m.call(PSYMS['ne_api_step'], count=200_000_000)
    m.call(PSYMS['ne_dl_step'], a0=1001, count=80_000_000)
    t = paint_text(m)
    expect('Downloading 0%' in t, f'Downloads shows percent progress for the active entry ({t})')
    page_tap(m, text_y(m, 'Song A'), x=300)
    expect(m.wtext.get(m.widgets['rm_label0']) == 'Pause Download' and m.wtext.get(m.widgets['rm_label1']) == 'Cancel Download',
           'the Downloads row sheet offers Pause and Cancel')
    page_click(m, 'rm_item0')
    expect(m.call(PSYMS['ne_dl_state'], a0=m.cstr('1001'), count=1_000_000) == NE_DL_PAUSED, 'Downloads Pause pauses the active entry')
    # let the worker abort (pause was requested before it ran in this test), then resume by Retry/Resume
    if m.thread is not None:
        _dl_worker(m)
    m.call(PSYMS['ne_dl_step'], a0=1100, count=80_000_000)
    t = paint_text(m)
    expect('Paused' in t or 'Paused 0%' in t, f'Downloads marks the paused entry ({t})')
    page_click(m, 'btn_return')

    # cancel an active download in Downloads, re-download from the playlist, and check the Downloads page shows it queued/downloading
    m = page_m([], logged=True)
    state = {'audio': audio, 'extra': {'1001': {'size': len(audio)}}}
    route_ = _page_route(state)
    def ans2(req):
        u = req['url']
        if u.endswith('/api/song/enhance/player/url/v1') or u.startswith('https://m7.') or u.startswith('http://m7.'):
            return _dl_site(m, state)(req)
        return route_(req)
    m.site = ApiSite(m, [ans2]); m.curl_site = m.site
    page_open(m); m.call(PSYMS['ne_api_step'], count=200_000_000); page_tick(m)
    _drain_likes(m)
    page_tap(m, text_y(m, 'Recommendations')); page_tap(m, text_y(m, 'Daily Recommendations'))
    m.call(PSYMS['ne_api_step'], count=200_000_000); page_tick(m)
    page_tap(m, text_y(m, 'Song A'), x=300); page_click(m, 'rm_item4')
    page_click(m, 'btn_return'); page_click(m, 'btn_return')
    page_tap(m, text_y(m, 'Downloads'))
    m.call(PSYMS['ne_dl_step'], a0=1000, count=80_000_000); m.call(PSYMS['ne_api_step'], count=200_000_000)
    m.call(PSYMS['ne_dl_step'], a0=1001, count=80_000_000)
    page_tap(m, text_y(m, 'Song A'), x=300)
    page_click(m, 'rm_item1')
    if m.thread is not None:
        _dl_worker(m)
    m.call(PSYMS['ne_dl_step'], a0=1100, count=80_000_000)
    expect(m.call(PSYMS['ne_dl_count'], count=1_000_000) == 0, 'cancelling the active row removes it from the queue')
    page_click(m, 'btn_return')
    page_tap(m, text_y(m, 'Recommendations')); page_tap(m, text_y(m, 'Daily Recommendations'))
    m.call(PSYMS['ne_api_step'], count=200_000_000); page_tick(m)
    page_tap(m, text_y(m, 'Song A'), x=300); page_click(m, 'rm_item4')
    redl_toasts = toasts(m)
    expect(m.call(PSYMS['ne_dl_count'], count=1_000_000) == 1
           and m.call(PSYMS['ne_dl_state'], a0=m.cstr('1001'), count=1_000_000) == NE_DL_QUEUED
           and 'Downloading 1 song' in redl_toasts,
           f're-downloading the cancelled song queues it again ({redl_toasts})')
    page_click(m, 'btn_return'); page_click(m, 'btn_return')
    page_tap(m, text_y(m, 'Downloads'))
    t = paint_text(m)
    expect('Song A' in t and ('Waiting' in t or 'Downloading' in t) and 'Download interrupted' not in t,
           f'the Downloads page shows the re-downloaded song queued/downloading ({t})')


def album_add_tests(ctx):
    """Add to My Albums on artist album pages: API job, popup action only outside My Music, toast and My Music list refresh."""
    expect = ctx.expect
    JAR = 'MUSIC_U=token; __csrf=csrf'

    # API worker: /api/album/sub form, result kind/gen, invalid id and guard
    m = api_m([_body({'code': 200})], jar=JAR)
    rr = _s32(m.call(PSYMS['ne_api_album_sub'], a0=m.cstr('77'), a1=3, count=2_000_000))
    expect(rr == NE_OK and m.call(PSYMS['ne_api_step'], count=120_000_000) == 1, 'album subscribe queues and runs through the API worker')
    res = api_take(m)
    req = m.site.reqs[0] if m.site.reqs else None
    expect(res and res['kind'] == 14 and res['gen'] == 3 and res['code'] == NE_OK and res['freed'],
           f'album subscribe result carries kind, generation and success ({res})')
    expect(req is not None and req['url'] == 'https://interface.music.163.com/api/album/sub'
           and req['body'] == b'id=77&t=1' and form_dict(req) == {'id': '77', 't': '1'}
           and cookie_in(req).get('MUSIC_U') == 'token',
           f'album subscribe POSTs id and t=1 with the login cookie ({req and req["body"]})')
    for bad in ('', '1/2', '77?x', 'x' * 32):
        mm = api_m([], jar=JAR)
        expect(_s32(mm.call(PSYMS['ne_api_album_sub'], a0=mm.cstr(bad), a1=1, count=2_000_000)) == NE_ERR
               and mm.call(PSYMS['ne_api_step'], count=1_000_000) == 0 and not mm.site.reqs,
               f'invalid album id {bad!r} is refused before queueing')
    mg = api_m([], jar=JAR); mg.wifi = -1
    expect(_s32(mg.call(PSYMS['ne_api_album_sub'], a0=mg.cstr('77'), a1=1, count=2_000_000)) == NE_NOWIFI
           and not mg.site.reqs, 'album subscribe obeys the Wi-Fi guard')

    def make_route(state):
        base = _artist_route(state)
        def ans(req):
            url, form = req['url'], form_dict(req)
            if url.endswith('/api/album/sub'):
                state.setdefault('sub_reqs', []).append(form)
                if state.get('sub_fail'):
                    return {'rc': 0, 'code': 500, 'body': b''}
                state.setdefault('subscribed', set()).add(str(form.get('id', '')))
                return _body({'code': 200})
            if url.endswith('/api/album/sublist'):
                state['sublist_reqs'] = state.get('sublist_reqs', 0) + 1
                rows = ([{'id': 5001, 'name': 'Album 1', 'artist': {'name': 'Artist 1'}, 'picUrl': 'https://p1.music.126.net/al1.jpg'}]
                        if '5001' in state.get('subscribed', set()) else [])
                return _body({'code': 200, 'data': rows})
            if '/api/v1/album/5001' in url:
                return _body({'code': 200, 'album': {'id': 5001}, 'songs': [json.loads(SONG_A), json.loads(SONG_B)]})
            return base(req)
        return ans

    def album_state():
        return {'artist_list': _artist_list_body([_artist_row(1)], False),
                'artist_albums': _artist_album_body([_artist_album(1)], False)}

    def to_artist_album(m):
        page_tap(m, text_y(m, 'Artists')); m.call(PSYMS['ne_api_step'], count=200_000_000); page_tick(m)
        page_tap(m, text_y(m, 'Artist 1'))
        page_tap(m, text_y(m, 'Albums')); m.call(PSYMS['ne_api_step'], count=200_000_000); page_tick(m)
        page_tap(m, text_y(m, 'Album 1')); m.call(PSYMS['ne_api_step'], count=200_000_000); page_tick(m)

    # populate the empty My Music -> Albums list cache first
    state = album_state()
    m = page_m([make_route(state)], logged=True)
    page_open(m); m.call(PSYMS['ne_api_step'], count=200_000_000); page_tick(m)
    _drain_likes(m)
    page_tap(m, text_y(m, 'My Music')); page_tap(m, text_y(m, 'Albums'))
    m.call(PSYMS['ne_api_step'], count=200_000_000); page_tick(m)
    expect(m.props.get((m.widgets['label_status'], 'visible')) == 1
           and m.wtext.get(m.widgets['label_status']) == 'No Results' and state.get('sublist_reqs') == 1,
           'My Music Albums starts empty and caches its list')
    page_click(m, 'btn_return'); page_click(m, 'btn_return')
    to_artist_album(m)
    expect('Song A' in paint_text(m) and 'Song B' in paint_text(m), 'artist album page opens its songs')
    page_click(m, 'btn_more')
    labels = [m.wtext.get(m.widgets[f'vs_label{i}']) for i in (6, 7)]
    expect(vis(m, 'vs_card') == (1, 1) and vis(m, 'rp_card') == (0, 0)
           and labels == ['Select', 'Add to My Albums']
           and [vis(m, f'vs_item{i}') for i in (6, 7)] == [(1, 1)] * 2
           and m.props.get((m.widgets['vs_card'], 'style:normal:bg_image')) == 'vs_glass6',
           f'a non-My-Music album tracks card offers Select and Add to My Albums in six rows ({labels})')
    page_click(m, 'vs_item7')
    expect(m.call(PSYMS['ne_api_step'], count=120_000_000) == 1
           and state.get('sub_reqs') == [{'id': '5001', 't': '1'}],
           f'Add to My Albums POSTs the album id and t=1 ({state.get("sub_reqs")})')
    page_tick(m)
    add_toasts = toasts(m)
    expect('Added to My Albums' in add_toasts, f'successful album subscribe toasts Added to My Albums ({add_toasts})')
    # the My Music -> Albums cache was invalidated: entering it fetches the new list and shows the album
    page_click(m, 'btn_return'); page_click(m, 'btn_return'); page_click(m, 'btn_return'); page_click(m, 'btn_return')
    page_tap(m, text_y(m, 'My Music')); page_tap(m, text_y(m, 'Albums'))
    expect(m.call(PSYMS['ne_api_step'], count=200_000_000) == 1 and state.get('sublist_reqs') == 2,
           'the My Music Albums cache is invalidated after adding an album')
    page_tick(m)
    expect('Album 1' in paint_text(m), f'the newly added album appears in My Music Albums ({paint_text(m)})')
    # an album opened from My Music -> Albums offers Remove instead of Add
    page_tap(m, text_y(m, 'Album 1')); m.call(PSYMS['ne_api_step'], count=200_000_000); page_tick(m)
    page_click(m, 'btn_more')
    labels = [m.wtext.get(m.widgets[f'vs_label{i}']) for i in (6, 7)]
    expect(labels == ['Select', 'Remove from My Albums']
           and 'Add to My Albums' not in labels and m.props.get((m.widgets['vs_glyph7'], 'image')) == 'pod_ic_vstrash',
           f'an album opened from My Music Albums offers Remove from My Albums instead of Add ({labels})')

    # a failed subscribe toasts Try Again and leaves the page usable
    state = album_state(); state['sub_fail'] = True
    m = page_m([make_route(state)], logged=True)
    page_open(m); m.call(PSYMS['ne_api_step'], count=200_000_000); page_tick(m)
    _drain_likes(m)
    to_artist_album(m)
    page_click(m, 'btn_more'); page_click(m, 'vs_item7')
    m.call(PSYMS['ne_api_step'], count=120_000_000); page_tick(m)
    expect('Try Again' in toasts(m) and 'Song A' in paint_text(m),
           f'a failed album subscribe toasts Try Again ({toasts(m)})')


def album_remove_tests(ctx):
    """Remove from My Albums on My Music album pages: API job, confirmed popup action, toast and list refresh."""
    expect = ctx.expect
    JAR = 'MUSIC_U=token; __csrf=csrf'

    # API worker: /api/album/unsub form, result kind/gen, invalid id and guard
    m = api_m([_body({'code': 200})], jar=JAR)
    rr = _s32(m.call(PSYMS['ne_api_album_unsub'], a0=m.cstr('77'), a1=3, count=2_000_000))
    expect(rr == NE_OK and m.call(PSYMS['ne_api_step'], count=120_000_000) == 1,
           'album unsubscribe queues and runs through the API worker')
    res = api_take(m)
    req = m.site.reqs[0] if m.site.reqs else None
    expect(res and res['kind'] == 15 and res['gen'] == 3 and res['code'] == NE_OK and res['freed'],
           f'album unsubscribe result carries kind, generation and success ({res})')
    expect(req is not None and req['url'] == 'https://interface.music.163.com/api/album/unsub'
           and req['body'] == b'id=77' and form_dict(req) == {'id': '77'}
           and cookie_in(req).get('MUSIC_U') == 'token',
           f'album unsubscribe POSTs the album id with the login cookie ({req and req["body"]})')
    for bad in ('', '1/2', '77?x', 'x' * 32):
        mm = api_m([], jar=JAR)
        expect(_s32(mm.call(PSYMS['ne_api_album_unsub'], a0=mm.cstr(bad), a1=1, count=2_000_000)) == NE_ERR
               and mm.call(PSYMS['ne_api_step'], count=1_000_000) == 0 and not mm.site.reqs,
               f'invalid album id {bad!r} is refused before queueing')
    mg = api_m([], jar=JAR); mg.wifi = -1
    expect(_s32(mg.call(PSYMS['ne_api_album_unsub'], a0=mg.cstr('77'), a1=1, count=2_000_000)) == NE_NOWIFI
           and not mg.site.reqs, 'album unsubscribe obeys the Wi-Fi guard')

    def make_route(state):
        base = _artist_route(state)
        def ans(req):
            url, form = req['url'], form_dict(req)
            if url.endswith('/api/album/sub'):
                state.setdefault('sub_reqs', []).append(form)
                return _body({'code': 200})
            if url.endswith('/api/album/unsub'):
                state.setdefault('unsub_reqs', []).append(form)
                if state.get('unsub_fail'):
                    return {'rc': 0, 'code': 500, 'body': b''}
                state.setdefault('subscribed', set()).discard(str(form.get('id', '')))
                return _body({'code': 200})
            if url.endswith('/api/album/sublist'):
                state['sublist_reqs'] = state.get('sublist_reqs', 0) + 1
                rows = ([{'id': 5001, 'name': 'Album 1', 'artist': {'name': 'Artist 1'}, 'picUrl': 'https://p1.music.126.net/al1.jpg'}]
                        if '5001' in state.get('subscribed', set()) else [])
                return _body({'code': 200, 'data': rows})
            if '/api/v1/album/5001' in url:
                songs = [] if state.get('empty_album') else [json.loads(SONG_A), json.loads(SONG_B)]
                return _body({'code': 200, 'album': {'id': 5001}, 'songs': songs})
            return base(req)
        return ans

    def open_my_album(state, fail=False, empty=False):
        state['subscribed'] = {'5001'}
        if fail:
            state['unsub_fail'] = True
        if empty:
            state['empty_album'] = True
        m = page_m([make_route(state)], logged=True)
        page_open(m); m.call(PSYMS['ne_api_step'], count=200_000_000); page_tick(m)
        _drain_likes(m)
        page_tap(m, text_y(m, 'My Music')); page_tap(m, text_y(m, 'Albums'))
        m.call(PSYMS['ne_api_step'], count=200_000_000); page_tick(m)
        expect('Album 1' in paint_text(m) and state.get('sublist_reqs') == 1,
               f'My Music Albums lists the subscribed album ({paint_text(m)})')
        page_tap(m, text_y(m, 'Album 1')); m.call(PSYMS['ne_api_step'], count=200_000_000); page_tick(m)
        if empty:
            expect('Song A' not in paint_text(m) and m.wtext.get(m.widgets['label_status']) == 'No Results',
                   'My Music album page can open empty with no downloadable rows')
        else:
            expect('Song A' in paint_text(m) and 'Song B' in paint_text(m), 'My Music album page opens its songs')
        return m

    # success: confirm cancel, then confirm, duplicate tap ignored, toast, cache refresh and list removal
    state = {}
    m = open_my_album(state)
    page_click(m, 'btn_more')
    labels = [m.wtext.get(m.widgets[f'vs_label{i}']) for i in (6, 7)]
    expect(labels == ['Select', 'Remove from My Albums']
           and m.props.get((m.widgets['vs_glyph7'], 'image')) == 'pod_ic_vstrash',
           f'a My Music album tracks card offers Remove from My Albums ({labels})')
    m.confirm_yes = False; page_click(m, 'vs_item7')
    expect(not state.get('unsub_reqs') and 'Song A' in paint_text(m),
           'cancelling Remove from My Albums sends no request and keeps the page')
    m.confirm_yes = True
    page_click(m, 'btn_more'); page_click(m, 'vs_item7')
    page_click(m, 'btn_more'); page_click(m, 'vs_item7')
    expect(m.call(PSYMS['ne_api_step'], count=120_000_000) == 1
           and state.get('unsub_reqs') == [{'id': '5001'}]
           and m.call(PSYMS['ne_api_step'], count=120_000_000) == 0,
           f'confirmed Remove from My Albums sends one request despite a duplicate tap ({state.get("unsub_reqs")})')
    page_tick(m)
    expect('Removed from My Albums' in toasts(m) and 'Song A' in paint_text(m),
           f'successful album unsubscribe toasts Removed from My Albums and stays on the page ({toasts(m)})')
    page_click(m, 'btn_return')
    expect(m.call(PSYMS['ne_api_step'], count=200_000_000) == 1 and state.get('sublist_reqs') == 2,
           'the My Music Albums cache is invalidated after removing an album')
    page_tick(m)
    expect('Album 1' not in paint_text(m)
           and m.props.get((m.widgets['label_status'], 'visible')) == 1
           and m.wtext.get(m.widgets['label_status']) == 'No Results',
           f'the removed album disappears from My Music Albums ({paint_text(m)})')

    # failure: toast Try Again, stay on the page, and keep the cached My Music Albums list
    state = {}
    m = open_my_album(state, fail=True)
    m.confirm_yes = True
    page_click(m, 'btn_more'); page_click(m, 'vs_item7')
    expect(m.call(PSYMS['ne_api_step'], count=120_000_000) == 1 and state.get('unsub_reqs') == [{'id': '5001'}],
           'confirmed Remove from My Albums sends the request in the failure path')
    page_tick(m)
    expect('Try Again' in toasts(m) and 'Song A' in paint_text(m),
           f'a failed album unsubscribe toasts Try Again and leaves the page usable ({toasts(m)})')
    page_click(m, 'btn_return')
    expect(m.call(PSYMS['ne_api_step'], count=120_000_000) == 0 and state.get('sublist_reqs') == 1
           and 'Album 1' in paint_text(m),
           'a failed album unsubscribe leaves the cached My Music Albums list intact')

    # success while Back was pressed before the result arrives refreshes the active My Music Albums page
    state = {}
    m = open_my_album(state)
    m.confirm_yes = True
    page_click(m, 'btn_more'); page_click(m, 'vs_item7')
    page_click(m, 'btn_return')
    expect('Album 1' in paint_text(m), 'Back before the unsubscribe result shows the cached My Music Albums list')
    expect(m.call(PSYMS['ne_api_step'], count=120_000_000) == 1 and state.get('unsub_reqs') == [{'id': '5001'}],
           'the pending unsubscribe request still runs after Back')
    page_tick(m)
    expect('Removed from My Albums' in toasts(m),
           f'a succeeded unsubscribe on the list page toasts Removed from My Albums ({toasts(m)})')
    expect(m.call(PSYMS['ne_api_step'], count=120_000_000) == 1 and state.get('sublist_reqs') == 2,
           f'a succeeded unsubscribe reloads the active My Music Albums page ({state.get("sublist_reqs")})')
    page_tick(m)
    expect('Album 1' not in paint_text(m)
           and m.props.get((m.widgets['label_status'], 'visible')) == 1
           and m.wtext.get(m.widgets['label_status']) == 'No Results',
           f'the active My Music Albums page drops the removed album ({paint_text(m)})')

    # cancelling leaves the cached My Music Albums list intact when backing out
    state = {}
    m = open_my_album(state)
    m.confirm_yes = False
    page_click(m, 'btn_more'); page_click(m, 'vs_item7')
    page_click(m, 'btn_return')
    expect(m.call(PSYMS['ne_api_step'], count=120_000_000) == 0 and state.get('sublist_reqs') == 1
           and 'Album 1' in paint_text(m),
           'cancelling Remove from My Albums leaves the cached My Music Albums list intact')

    # an empty My Music album hides Download and keeps Remove in row 2
    state = {}
    m = open_my_album(state, empty=True)
    page_click(m, 'btn_more')
    labels = [m.wtext.get(m.widgets[f'vs_label{i}']) for i in (6, 7)]
    expect(labels == ['Select', 'Remove from My Albums']
           and vis(m, 'vs_item6') == (0, 0) and vis(m, 'vs_item7') == (1, 1)
           and m.props.get((m.widgets['vs_card'], 'style:normal:bg_image')) == 'vs_glass5',
           f'a My Music album tracks card hides Select when there are no tracks and keeps Remove ({labels})')
    m.confirm_yes = True; page_click(m, 'vs_item7')
    expect(m.call(PSYMS['ne_api_step'], count=120_000_000) == 1 and state.get('unsub_reqs') == [{'id': '5001'}],
           'the compact Remove from My Albums row still unsubscribes the album')

    # an empty artist album hides Download and keeps Add in row 2
    state = {'empty_album': True,
             'artist_list': _artist_list_body([_artist_row(1)], False),
             'artist_albums': _artist_album_body([_artist_album(1)], False)}
    m = page_m([make_route(state)], logged=True)
    page_open(m); m.call(PSYMS['ne_api_step'], count=200_000_000); page_tick(m)
    _drain_likes(m)
    page_tap(m, text_y(m, 'Artists')); m.call(PSYMS['ne_api_step'], count=200_000_000); page_tick(m)
    page_tap(m, text_y(m, 'Artist 1'))
    page_tap(m, text_y(m, 'Albums')); m.call(PSYMS['ne_api_step'], count=200_000_000); page_tick(m)
    page_tap(m, text_y(m, 'Album 1')); m.call(PSYMS['ne_api_step'], count=200_000_000); page_tick(m)
    page_click(m, 'btn_more')
    labels = [m.wtext.get(m.widgets[f'vs_label{i}']) for i in (6, 7)]
    expect(labels == ['Select', 'Add to My Albums']
           and vis(m, 'vs_item6') == (0, 0) and vis(m, 'vs_item7') == (1, 1)
           and m.props.get((m.widgets['vs_card'], 'style:normal:bg_image')) == 'vs_glass5',
           f'a non-My-Music album tracks card hides Select when there are no tracks and keeps Add ({labels})')
    page_click(m, 'vs_item7')
    expect(m.call(PSYMS['ne_api_step'], count=120_000_000) == 1
           and state.get('sub_reqs') == [{'id': '5001', 't': '1'}],
           'the compact Add to My Albums row still subscribes the album')


def cached_group_tests(ctx):
    """Cached Songs grouped by artist/album with sort chips, scoped playback, play counts and removal."""
    expect = ctx.expect

    entries = [
        {'id': '9001', 'title': 'Beta', 'sub': 'Artist B', 'album': 'Beta Album', 'art': 'https://p1.music.126.net/cg-b', 'size': 1000, 'dur': 1000, 'last': 40, 'saved': 6, 'plays': 1},
        {'id': '9002', 'title': 'Zeta', 'sub': 'Artist A', 'album': 'Zeta Album', 'art': 'https://p1.music.126.net/cg-a1', 'size': 1000, 'dur': 1000, 'last': 30, 'saved': 5, 'plays': 3},
        {'id': '9003', 'title': 'Alpha', 'sub': 'Artist A', 'album': 'Zeta Album', 'art': 'https://p1.music.126.net/cg-a1', 'size': 1000, 'dur': 1000, 'last': 20, 'saved': 4, 'plays': 6},
        {'id': '9004', 'title': 'Middle', 'sub': 'Artist A', 'album': 'Alpha Album', 'art': 'https://p1.music.126.net/cg-a2', 'size': 1000, 'dur': 1000, 'last': 10, 'saved': 3, 'plays': 12},
        {'id': '9006', 'title': 'No Album', 'sub': 'Artist C', 'album': '', 'art': 'https://p1.music.126.net/cg-c', 'size': 1000, 'dur': 1000, 'last': 6, 'saved': 2, 'plays': 0},
        {'id': '9005', 'title': 'Unknown Song', 'sub': '', 'album': '', 'art': 'https://p1.music.126.net/cg-u', 'size': 1000, 'dur': 1000, 'last': 5, 'saved': 1, 'plays': 0},
    ]

    def make_m():
        m = page_m([], logged=False)
        for e in entries:
            _cache_file(m, e['id'], 'flac', b'fLaC' + b'g' * 40)
        _cache_index(m, entries, next_seq=100)
        for art in sorted({e['art'] for e in entries}):
            _add_cache_cover(m, art)
        m.wifi = -1
        page_open(m); page_tap(m, text_y(m, 'Cached Songs'))
        return m

    def xy(m, label):
        texts, _, _, _ = page_paint(m)
        for t, (x, y, w, h) in texts:
            if t == label: return x + w // 2, y + h // 2
        raise AssertionError(f'no painted text {label!r} in {[t for t, _ in texts]}')

    def hit(m, label):
        x, y = xy(m, label); page_tap(m, y, x=x)

    def order(m, labels):
        return sorted(labels, key=lambda t: xy(m, t)[1])

    def queue(m, button='ne_play'):
        m.traps[PSYMS['ne_play_start_cached']] = 'cplay'
        m.handlers[PSYMS['ne_play_start_cached']] = 'cplay_trap'
        m.trap_log = []
        page_click(m, button)
        log = m.trap_log[-1] if m.trap_log else None
        if log is None: return [], None, None
        ids = [_utf8(m, log[1] + i * ROW_SIZE + O_ID) for i in range(log[2])]
        return ids, log[3], log[4]

    def sort_by(m, label):
        page_click(m, 'btn_more')
        labels = [m.wtext.get(m.widgets[f'rp_label{i}']) for i in range(5)]
        expect(label in labels, f'the cached ... popup offers {label} ({labels})')
        page_click(m, f'rp_item{labels.index(label)}')

    # top: artists, counts, footer, chips, Play/Shuffle scope and all three sort orders
    m = make_m()
    t = paint_text(m)
    expect(all(x in t for x in ('Artist B', 'Artist A', 'Artist C', 'Unknown'))
           and 'Recent' not in t and 'Most Played' not in t
           and any(x.startswith('6 songs') and '1 MB' in x for x in t)
           and any(x == '2 Albums · 3 songs' for x in t),
           f'the Cached Songs top lists artist groups, counts and the global footer without top sort chips ({t})')
    expect(order(m, ['Artist B', 'Artist A', 'Artist C', 'Unknown']) == ['Artist B', 'Artist A', 'Artist C', 'Unknown'],
           'artists start in most-recently-used order')
    expect(m.props.get((m.widgets['ne_play'], 'visible')) == 1 and m.props.get((m.widgets['ne_shuffle'], 'visible')) == 1,
           'the cached artist page shows Play and Shuffle pills')
    texts, _, blits, _ = page_paint(m)
    expect(not m.site.reqs and m.thread is None and any(b[2][2:] == (24, 24) for b in blits)
           and not any(b[2][2:] == (40, 40) for b in blits),
           'the cached artist root uses 24 px icons offline with no API or cover worker')
    ids, start, shuf = queue(m)
    expect(ids == ['9001', '9002', '9003', '9004', '9006', '9005'] and start == 0 and shuf == 0,
           f'top Play queues all cached songs in group/sort order ({ids})')
    ids, _, shuf = queue(m, 'ne_shuffle')
    expect(ids == ['9001', '9002', '9003', '9004', '9006', '9005'] and shuf == 1,
           f'top Shuffle passes the same scope with shuffle enabled ({ids}, {shuf})')

    sort_by(m, 'Most Played')
    expect(order(m, ['Artist A', 'Artist B', 'Artist C', 'Unknown']) == ['Artist A', 'Artist B', 'Artist C', 'Unknown'],
           'Most Played sorts artist groups by summed play count then recent use')
    page_click(m, 'btn_more')
    labels = [m.wtext.get(m.widgets[f'rp_label{i}']) for i in range(5)]
    expect(labels == ['Settings', 'Clear All', 'Recent', 'Most Played', 'A–Z']
           and [m.props.get((m.widgets[f'rp_icon{i}'], 'image')) for i in range(2, 5)] == ['', 'sg_tick', ''],
           f'the cached ... popup groups Settings, Clear All and sort rows ({labels})')
    page_click(m, 'btn_return')
    sort_by(m, 'A–Z')
    expect(order(m, ['Artist A', 'Artist B', 'Artist C', 'Unknown']) == ['Artist A', 'Artist B', 'Artist C', 'Unknown'],
           'A–Z sorts artist names and keeps Unknown last')
    sort_by(m, 'Recent')

    # artist page: albums, cover tile, order switching, scoped Play/Shuffle
    hit(m, 'Artist A')
    expect(m.wtext.get(m.widgets['label_title']) == 'Artist A', 'the artist page title is the artist name')
    expect(order(m, ['Zeta Album', 'Alpha Album']) == ['Zeta Album', 'Alpha Album']
           and '2 songs' in paint_text(m) and '1 song' in paint_text(m),
           f'album groups follow recent use and show song counts ({paint_text(m)})')
    _, _, blits, _ = page_paint(m)
    expect(any(b[2][2:] == (40, 40) for b in blits), 'album rows paint the 40 px cached cover tile')
    expect(m.props.get((m.widgets['ne_play'], 'visible')) == 1 and m.props.get((m.widgets['ne_shuffle'], 'visible')) == 1,
           'the cached artist page group level shows Play and Shuffle pills')
    ids, _, shuf = queue(m)
    expect(ids == ['9002', '9003', '9004'] and shuf == 0,
           f'artist Play queues only that artist in album/song order ({ids})')
    ids, _, shuf = queue(m, 'ne_shuffle')
    expect(ids == ['9002', '9003', '9004'] and shuf == 1, f'artist Shuffle stays in that artist scope ({ids})')
    sort_by(m, 'Most Played')
    expect(order(m, ['Alpha Album', 'Zeta Album']) == ['Alpha Album', 'Zeta Album'],
           'Most Played sorts the artist albums by summed plays')
    ids, _, _ = queue(m)
    expect(ids == ['9004', '9003', '9002'], f'artist Play follows the selected album and song sort ({ids})')
    sort_by(m, 'Recent')

    # album page: songs, song sort, Play/Shuffle and tapping a song
    hit(m, 'Zeta Album')
    expect(m.wtext.get(m.widgets['label_title']) == 'Zeta Album', 'the album page title is the album name')
    expect(order(m, ['Zeta', 'Alpha']) == ['Zeta', 'Alpha'], 'album songs start in recent order')
    expect(m.props.get((m.widgets['ne_play'], 'visible')) == 1 and m.props.get((m.widgets['ne_shuffle'], 'visible')) == 1,
           'the cached album songs page shows Play and Shuffle pills')
    ids, _, shuf = queue(m)
    expect(ids == ['9002', '9003'] and shuf == 0, f'album Play queues only that album ({ids})')
    sort_by(m, 'Most Played')
    expect(order(m, ['Alpha', 'Zeta']) == ['Alpha', 'Zeta'], 'Most Played sorts album songs by play count')
    ids, _, _ = queue(m)
    expect(ids == ['9003', '9002'], f'album Play follows song sort ({ids})')
    sort_by(m, 'A–Z')
    expect(order(m, ['Alpha', 'Zeta']) == ['Alpha', 'Zeta'], 'A–Z sorts album songs by title')
    page_click(m, 'btn_return')
    expect(m.wtext.get(m.widgets['label_title']) == 'Artist A' and order(m, ['Alpha Album', 'Zeta Album']) == ['Alpha Album', 'Zeta Album'],
           'Back keeps the non-default A–Z sort and returns to the artist album page')
    page_click(m, 'btn_return')
    expect(order(m, ['Artist A', 'Artist B', 'Artist C', 'Unknown']) == ['Artist A', 'Artist B', 'Artist C', 'Unknown'],
           'Back keeps A–Z on the Cached Songs artist root')
    page_click(m, 'btn_more')
    labels = [m.wtext.get(m.widgets[f'rp_label{i}']) for i in range(5)]
    expect(labels == ['Settings', 'Clear All', 'Recent', 'Most Played', 'A–Z'],
           f'the cached root ... popup groups Settings, Clear All and sorting ({labels})')
    page_click(m, 'btn_return')
    page_click(m, 'btn_return')
    expect('Cached Songs' in paint_text(m), 'Back from the cached root returns to the NetEase main page')

    # reopen resets Recent; Unknown artist and empty album groups; subpage popup keeps Settings only
    m = make_m()
    expect(order(m, ['Artist B', 'Artist A', 'Artist C', 'Unknown']) == ['Artist B', 'Artist A', 'Artist C', 'Unknown'],
           'a reopened page resets the sort to Recent')
    sort_by(m, 'Most Played'); hit(m, 'Artist A')
    page_click(m, 'btn_more')
    labels = [m.wtext.get(m.widgets[f'rp_label{i}']) for i in range(4)]
    expect(labels == ['Settings', 'Recent', 'Most Played', 'A–Z']
           and m.props.get((m.widgets['rp_icon2'], 'image')) == 'sg_tick'
           and m.props.get((m.widgets['rp_item4'], 'visible')) == 0,
           f'a cached subpage popup puts Settings above sorting ({labels})')
    page_click(m, 'btn_return'); page_click(m, 'btn_return')
    hit(m, 'Artist C')
    expect('Unknown' in paint_text(m) and '1 song' in paint_text(m), 'an empty album groups under Unknown')
    hit(m, 'Unknown')
    expect('No Album' in paint_text(m), 'the Unknown album under a known artist lists its song')
    page_click(m, 'btn_return'); page_click(m, 'btn_return')
    hit(m, 'Unknown')
    expect('Unknown' in paint_text(m), 'an empty artist groups under Unknown')
    hit(m, 'Unknown')
    expect('Unknown Song' in paint_text(m), 'the Unknown artist/album lists its song')

    # play count update changes Most Played differently from Recent; removing songs updates groups
    m = make_m()
    for _ in range(25):
        m.call(PSYMS['ne_cache_touch_lazy'], a0=m.cstr('9006'), count=5_000_000)
    sort_by(m, 'Most Played')
    expect(order(m, ['Artist A', 'Artist B', 'Artist C', 'Unknown']) == ['Artist C', 'Artist A', 'Artist B', 'Unknown'],
           'new play counts reorder Most Played by summed plays, not recency')
    sort_by(m, 'Recent')
    expect(order(m, ['Artist A', 'Artist B', 'Artist C', 'Unknown']) == ['Artist C', 'Artist B', 'Artist A', 'Unknown'],
           'Recent keeps recency order distinct from Most Played')
    hit(m, 'Artist A'); hit(m, 'Zeta Album')
    page_tap(m, text_y(m, 'Zeta'), x=300); page_click(m, 'rm_item4')
    expect('Zeta' not in paint_text(m) and 'Alpha' in paint_text(m), 'removing one song rebuilds the album song list')
    page_tap(m, text_y(m, 'Alpha'), x=300); page_click(m, 'rm_item4')
    expect(paint_text(m) == []
           and m.wtext.get(m.widgets['label_status']) == 'No Results',
           'removing the last song shows sort chips and No Results on the album page')
    page_click(m, 'btn_return')
    expect('Zeta Album' not in paint_text(m) and 'Alpha Album' in paint_text(m),
           'Back drops the emptied album group')
    page_click(m, 'btn_return')
    expect('Artist A' in paint_text(m), 'the artist remains while another cached album exists')

    # an old M1NA1 index still opens through the cached page
    m = page_m([], logged=False)
    _cache_file(m, '9101', 'flac', b'fLaC' + b'o' * 40)
    _cache_index(m, [{'id': '9101', 'title': 'Old Cache', 'sub': 'Old Artist', 'album': 'Old Album',
                      'size': 1000, 'dur': 1000, 'last': 2, 'saved': 1}], version='M1NA1')
    page_open(m); page_tap(m, text_y(m, 'Cached Songs'))
    expect('Old Artist' in paint_text(m) and '1 Album · 1 song' in paint_text(m),
           'an old M1NA1 cache index loads through the Cached Songs page')

    # A–Z is case-insensitive and keeps Unknown last even after zzz
    m = page_m([], logged=False)
    ents = [{'id': '9301', 'title': 'T1', 'sub': 'zeta', 'album': 'A', 'size': 1000, 'dur': 1000, 'last': 40, 'saved': 4, 'plays': 10},
            {'id': '9302', 'title': 'T2', 'sub': 'Alpha', 'album': 'A', 'size': 1000, 'dur': 1000, 'last': 30, 'saved': 3, 'plays': 1},
            {'id': '9303', 'title': 'T3', 'sub': 'zzz', 'album': 'A', 'size': 1000, 'dur': 1000, 'last': 20, 'saved': 2, 'plays': 5},
            {'id': '9304', 'title': 'T4', 'sub': '', 'album': '', 'size': 1000, 'dur': 1000, 'last': 10, 'saved': 1, 'plays': 0}]
    for e in ents: _cache_file(m, e['id'], 'flac', b'fLaC' + b's' * 40)
    _cache_index(m, ents, next_seq=100); m.wifi = -1
    page_open(m); page_tap(m, text_y(m, 'Cached Songs'))
    sort_by(m, 'Most Played')
    expect(order(m, ['zeta', 'Alpha', 'zzz', 'Unknown']) == ['zeta', 'zzz', 'Alpha', 'Unknown'],
           'Most Played orders these artists by plays')
    sort_by(m, 'A–Z')
    expect(order(m, ['zeta', 'Alpha', 'zzz', 'Unknown']) == ['Alpha', 'zeta', 'zzz', 'Unknown'],
           'A–Z folds case and keeps Unknown last after zzz')

    # shrinking the parent clamps the restored Back scroll offset
    m = page_m([], logged=False)
    ents = [{'id': str(9400 + i), 'title': f'Track {i}', 'sub': 'Scroll Artist', 'album': f'Album {i}',
             'size': 1000, 'dur': 1000, 'last': 20 - i, 'saved': 20 - i, 'plays': 0} for i in range(8)]
    for e in ents: _cache_file(m, e['id'], 'flac', b'fLaC' + b'r' * 40)
    _cache_index(m, ents, next_seq=100); m.wifi = -1
    page_open(m); page_tap(m, text_y(m, 'Cached Songs')); hit(m, 'Scroll Artist')
    oldmax = m.props.get((m.sv, 'virtual_h'), O['GRID_VIEW_H']) - O['GRID_VIEW_H']
    expect(oldmax > 0, f'the album list can scroll ({oldmax})')
    m.props[(m.sv, 'yoffset')] = oldmax; m.setword(m.sv + O['SC_YOFF'], oldmax)
    page_tap(m, text_y(m, 'Album 7', off=oldmax), off=oldmax)
    page_tap(m, text_y(m, 'Track 7'), x=300); page_click(m, 'rm_item4')
    page_click(m, 'btn_return')
    newmax = m.props.get((m.sv, 'virtual_h'), O['GRID_VIEW_H']) - O['GRID_VIEW_H']
    expect(newmax < oldmax and m.props.get((m.sv, 'yoffset')) == newmax,
           f'Back clamps a shrunken parent scroll offset ({oldmax} -> {newmax}, got {m.props.get((m.sv, "yoffset"))})')

    # Clear All from the top empties groups and hides Clear All
    m = make_m()
    m.confirm_yes = True
    page_click(m, 'btn_more'); page_click(m, 'rp_item1')
    expect(paint_text(m) == []
           and m.wtext.get(m.widgets['label_status']) == 'No Results',
           'Clear All from the cached root shows No Results')
    page_click(m, 'btn_more')
    labels = [m.wtext.get(m.widgets[f'rp_label{i}']) for i in range(4)]
    expect(labels == ['Settings', 'Recent', 'Most Played', 'A–Z']
           and m.props.get((m.widgets['rp_item4'], 'visible')) == 0,
           f'the empty cached root popup keeps Settings above sorting ({labels})')


def audit_fix_tests(ctx):
    """Regression tests for the NetEase audit fixes: cache data safety, downloads, login state, lyrics/cover work and playback prep."""
    expect = ctx.expect

    # cache index read/OOM errors must not orphan-clean the audio files; a size mismatch is rejected
    m = _ne_cache_m()
    p = _cache_file(m, '8101', 'flac', b'fLaC')
    m.listing[NE_AUDIO_DIR] = [('8101.flac', 8)]
    _cache_index(m, [{'id': '8101', 'title': 'Keep', 'size': 4}])
    idx = bytes(m.fs[NE_AUDIO_INDEX])
    m.fail.add(('read', NE_AUDIO_INDEX))
    buf = m.alloc(ENT_SIZE)
    expect(_s32(m.call(PSYMS['ne_cache_lookup'], a0=m.cstr('8101'), a1=buf, count=5_000_000)) == 0
           and p in m.fs and m.fs[NE_AUDIO_INDEX] == idx,
           'a cache index read failure keeps every audio file and the index untouched')
    m.fail.discard(('read', NE_AUDIO_INDEX))
    m.clock += 6000
    expect(_s32(m.call(PSYMS['ne_cache_lookup'], a0=m.cstr('8101'), a1=buf, count=5_000_000)) == 1,
           'the cache index retries after its backoff and loads once the read error clears')

    m = _ne_cache_m()
    p = _cache_file(m, '8102', 'flac', b'fLaC')
    m.listing[NE_AUDIO_DIR] = [('8102.flac', 8)]
    _cache_index(m, [{'id': '8102', 'title': 'Truncated', 'size': 4}])
    m.db[p] = [0, 0, 3]
    expect(_s32(m.call(PSYMS['ne_cache_lookup'], a0=m.cstr('8102'), a1=buf, count=5_000_000)) == 0
           and p not in m.fs and b'8102' not in m.fs.get(NE_AUDIO_INDEX, b''),
           'an index entry whose file size differs is dropped instead of playing a truncated cache file')

    m = _ne_cache_m()
    p = _cache_file(m, '8103', 'flac', b'fLaC')
    _cache_index(m, [{'id': '8103', 'title': 'Remove Fail', 'size': 4}])
    m.fail.add(('unlink', p))
    expect(_s32(m.call(PSYMS['ne_cache_remove'], a0=m.cstr('8103'), count=5_000_000)) == 0
           and p in m.fs and _s32(m.call(PSYMS['ne_cache_lookup'], a0=m.cstr('8103'), a1=buf, count=5_000_000)) == 1,
           'a failed unlink keeps the cache entry and file')
    m.fail.discard(('unlink', p))

    # download empty index is valid and cleans orphan parts; a guard failure keeps the queue waiting
    m, st = _dl_m({'audio': b'fLaC' + b'a' * 20})
    orphan = f'{NE_DL_DIR}/7999.part'
    _stream_put(m, orphan, b'junk')
    m.fs[NE_DL_INDEX] = b'M1DL1 1\n'; m.present.add(NE_DL_INDEX)
    m.call(PSYMS['ne_dl_boot'], count=20_000_000)
    expect(orphan not in m.fs and m.call(PSYMS['ne_dl_count'], count=1_000_000) == 0,
           'the valid 8-byte empty download index is accepted and removes orphan parts')

    audio = b'fLaC' + bytes(range(80))
    m, st = _dl_m({'audio': audio, 'extra': {'7101': {'size': len(audio)}}})
    rows = _rows_buf(m, _specs([7101], art='https://p1.music.126.net/dl'))
    expect(_s32(m.call(PSYMS['ne_dl_add'], a0=rows, a1=1, count=10_000_000)) == 1, 'guard test queues a download')
    m.wifi = -1
    m.call(PSYMS['ne_dl_step'], a0=1000, count=80_000_000)
    expect(m.call(PSYMS['ne_dl_state'], a0=m.cstr('7101'), count=1_000_000) == NE_DL_QUEUED
           and not st.get('url_reqs'),
           'no Wi-Fi keeps queued downloads waiting instead of marking them Failed')
    m.wifi = 4
    m.call(PSYMS['ne_dl_step'], a0=30000, count=80_000_000)
    expect(m.call(PSYMS['ne_dl_state'], a0=m.cstr('7101'), count=1_000_000) == NE_DL_ACTIVE
           and st.get('url_reqs') is None and m.thread is not None,
           'the queued download starts automatically after Wi-Fi returns')

    # cancel -> re-add -> pause before the old worker exits must keep the new paused entry
    m, st = _dl_m({'audio': audio, 'extra': {'7201': {'size': len(audio)}}})
    rows = _rows_buf(m, _specs([7201], art='https://p1.music.126.net/dl'))
    m.call(PSYMS['ne_dl_add'], a0=rows, a1=1, count=10_000_000)
    m.call(PSYMS['ne_dl_step'], a0=1000, count=80_000_000)
    m.call(PSYMS['ne_api_step'], count=200_000_000)
    m.call(PSYMS['ne_dl_step'], a0=1001, count=80_000_000)
    expect(m.thread is not None, 'cancel/readd test has an active worker')
    expect(_s32(m.call(PSYMS['ne_dl_cancel'], a0=m.cstr('7201'), count=1_000_000)) == 1, 'active download cancels')
    expect(_s32(m.call(PSYMS['ne_dl_add'], a0=rows, a1=1, count=10_000_000)) == 1, 'the cancelling song is queued again')
    expect(_s32(m.call(PSYMS['ne_dl_pause'], a0=m.cstr('7201'), count=1_000_000)) == 1
           and m.call(PSYMS['ne_dl_state'], a0=m.cstr('7201'), count=1_000_000) == NE_DL_PAUSED,
           'the re-added entry pauses')
    _dl_worker(m)
    m.call(PSYMS['ne_dl_step'], a0=1100, count=80_000_000)
    expect(m.call(PSYMS['ne_dl_state'], a0=m.cstr('7201'), count=1_000_000) == NE_DL_PAUSED
           and m.call(PSYMS['ne_dl_count'], count=1_000_000) == 1,
           'the old cancelled worker does not remove the new paused entry')

    # account view keeps logout available and shows the account failure reason
    m = login_m([{'rc': 0, 'code': 500, 'body': b''}], jar='MUSIC_U=token; __csrf=c')
    rr, tick = login_open(m)
    login_step(m); login_tick(m, tick)
    expect(m.call(PSYMS['nelogin_state'], count=100000) == NL_LOGGED_IN_VIEW
           and shows(m, 'ne_login_status') and status_now(m) == 'Could not sign in'
           and shows(m, 'ne_login_logout'),
           'a failed account refresh stays in the account view with the reason and Sign Out')

    # MUSIC_U changes flush immediately even inside the 60 s cookie throttle
    def prof_cookie(cu):
        return {'rc': 0, 'code': 200,
                'body': json.dumps({'code': 200, 'profile': {'userId': '42', 'nickname': 'Nick', 'vipType': 3},
                                    'account': {'id': 42}}).encode(),
                'head': [f'Set-Cookie: MUSIC_U={cu}; Path=/', 'Set-Cookie: __csrf=c; Path=/']}
    m = api_m([prof_cookie('first-u'), prof_cookie('second-u')], jar='MUSIC_U=old; __csrf=oldc')
    for g in (1, 2):
        m.call(PSYMS['ne_api_account'], a0=g, count=2_000_000)
        m.call(PSYMS['ne_api_step'], count=200_000_000)
        api_take(m)
        if g == 1:
            expect(b'MUSIC_U=first-u' in m.fs[NE_COOKIE], 'the first account refresh saves the cookie')
            m.wall += 10
    expect(b'MUSIC_U=second-u' in m.fs[NE_COOKIE],
           'a new MUSIC_U is written immediately despite the 60 s refresh throttle')

    # cookie initialization waits for a late card mount instead of freezing an unmounted base jar
    m = api_m([], jar='MUSIC_U=card-u; __csrf=c')
    m.card_mounted = False
    expect(m.call(PSYMS['ne_api_logged_in'], count=1_000_000) == 0, 'an unmounted card starts without the saved login')
    m.card_mounted = True
    expect(m.call(PSYMS['ne_api_logged_in'], count=1_000_000) == 1,
           'once the card mounts the saved cookie file is loaded')

    # cancelled 803 must not commit cookies/auth_gen
    def cancel_803(req):
        m.nested(PSYMS['ne_api_drop'], K_POLL, 2)
        return {'rc': 0, 'code': 200, 'body': b'{"code":803}',
                'head': ['Set-Cookie: MUSIC_U=late-u; Path=/']}
    m = api_m([cancel_803], jar='MUSIC_U=old; __csrf=oldc')
    g0 = m.call(PSYMS['ne_auth_gen'], count=100000)
    m.call(PSYMS['ne_api_poll_qr'], a0=m.cstr('kc'), a1=2, count=2_000_000)
    m.call(PSYMS['ne_api_step'], count=200_000_000)
    expect(m.call(PSYMS['ne_api_logged_in'], count=500_000) == 1 and b'MUSIC_U=old' in m.fs[NE_COOKIE]
           and m.call(PSYMS['ne_auth_gen'], count=100000) == g0,
           'a dropped 803 poll cannot commit its cookies or bump auth_gen')

    # confirming logout clears downloads immediately, before the worker result
    m = login_m([_profile()], jar='MUSIC_U=token; __csrf=c')
    rr, tick = login_open(m); login_step(m); login_tick(m, tick)
    rows = _rows_buf(m, _specs([8100], art='https://p1.music.126.net/dl'))
    expect(_s32(m.call(PSYMS['ne_dl_add'], a0=rows, a1=1, count=10_000_000)) == 1, 'logout test queues a download')
    m.confirm_yes = True
    m.click('ne_login_logout')
    expect(m.call(PSYMS['ne_dl_count'], count=1_000_000) == 0,
           'confirming logout clears the download queue and parts immediately')

    # a failed new prep leaves the active stream tap and returns -1
    m = play_m([_cache_play_route({})])
    _stream_start(m, [1201, 1202])
    gen = m.call(PSYMS['ne_stream_gen'], count=1_000_000)
    for g in range(1, 8):
        m.call(PSYMS['ne_api_account'], a0=g, count=2_000_000)
    rows = _rows_buf(m, _specs([1203], art='https://p1.music.126.net/a'))
    r = _s32(m.call(PSYMS['ne_play_start'], a0=rows, a1=1, a2=0, a3=0, count=20_000_000))
    m.present.add(NE_STREAM_CTL)
    expect(r == -1 and gen != 0 and m.call(PSYMS['ne_stream_gen'], count=1_000_000) == gen,
           'a synchronous prep failure returns -1 and keeps the old session stream tap alive')

    # lyrics step does not stat the card when lyrics are not wanted and no retry is due
    m = play_m([_url_answer(['4800'])], cls=LyricMachine)
    rows = _rows_buf(m, _specs([4800]))
    expect(_s32(m.call(PSYMS['ne_play_start'], a0=rows, a1=1, a2=0, a3=0, count=20_000_000)) == 0
           and _prep_run(m, 1000), 'lyric access test starts a session')
    rec = m.played[0][0]; m.play([rec], 0); m.play_status = 2
    p = m.alloc(96); m.call(PSYMS['ne_lyric_cache_path'], a0=m.cstr('4800'), a1=p, a2=96, count=2_000_000)
    cache = m.read_cstr(p)
    m.calls = []
    m.call(PSYMS['ne_play_step'], a0=1400, count=80_000_000)
    expect(not any(c[0] == 'access' and c[1] == cache for c in m.calls),
           'the lyrics step skips the card access while no lyrics are wanted')

    # cover requests deduplicate the in-flight download and report a full queue as -1
    m = api_m([])
    path = m.alloc(128)
    u = 'https://p1.music.126.net/dup.jpg'
    nested = {'r': None}
    def dup_answer(req):
        if nested['r'] is None:
            nested['r'] = _s32(m.nested(PSYMS['ne_cover_get'], m.cstr(u), 0, path, 128))
            return {'rc': 0, 'code': 200, 'body': b'\xff\xd8\xff\xe0' + b'x' * 32, 'ctype': 'image/jpeg'}
        return {'rc': 0, 'code': 200, 'body': b'\xff\xd8\xff\xe0' + b'y' * 32, 'ctype': 'image/jpeg'}
    m.site.answers = [dup_answer]
    expect(_s32(m.call(PSYMS['ne_cover_get'], a0=m.cstr(u), a1=0, a2=path, a3=128, count=2_000_000)) == 0,
           'dedup test queues the first cover')
    m.call(m.thread[0], a0=m.thread[1], count=1 << 30)
    expect(nested['r'] == 0 and len(m.site.reqs) == 1,
           f'an in-flight cover request is not queued again ({nested["r"]}, {len(m.site.reqs)})')
    mq = api_m([]); ps = [mq.alloc(128) for _ in range(9)]
    for i in range(8):
        mq.call(PSYMS['ne_cover_get'], a0=mq.cstr(f'https://p1.music.126.net/f{i}.jpg'), a1=0, a2=ps[i], a3=128, count=2_000_000)
    expect(_s32(mq.call(PSYMS['ne_cover_get'], a0=mq.cstr('https://p1.music.126.net/f8.jpg'), a1=0, a2=ps[8], a3=128, count=2_000_000)) == -2,
           'a full cover queue reports temporary busy (-2) instead of claiming it was queued')


def audit2_fix_tests(ctx):
    """Second audit fixes: libcurl init once, cache removal/index failures, unknown-size downloads and cookie merge checks."""
    expect = ctx.expect

    # libcurl global init must run before the first worker, never on every enqueue while a worker is active
    m = api_m([_profile(), _profile(), _profile()], cls=LoginM)
    for g in range(1, 4):
        expect(s32(m.call(PSYMS['ne_api_account'], a0=g, count=2_000_000)) == NE_OK, f'account job {g} enqueues')
    n_init = sum(1 for c in m.allcalls if c[0] == 'curl_global_init')
    expect(n_init == 1, f'net_init/curl_global_init runs once, not on every queued request ({n_init})')

    # a deletion whose index save fails still removed the file and is retried later
    m = _ne_cache_m()
    p = _cache_file(m, '8301', 'flac', b'fLaC')
    _cache_index(m, [{'id': '8301', 'title': 'Remove', 'size': 4}])
    m.fail.add(('write', NE_AUDIO_INDEX + '.tmp'))
    expect(_s32(m.call(PSYMS['ne_cache_remove'], a0=m.cstr('8301'), count=5_000_000)) == 1 and p not in m.fs,
           'cache remove succeeds after unlinking even when the index save fails')
    m.fail.discard(('write', NE_AUDIO_INDEX + '.tmp'))
    m.clock += 6000
    m.call(PSYMS['ne_cache_flush'], a0=6000, a1=1, count=5_000_000)
    expect(b'8301' not in m.fs.get(NE_AUDIO_INDEX, b''), 'the dirty cache index is saved on the next flush')

    # batch room-making removes several LRU victims in one save, skipping protected entries
    m = _ne_cache_m()
    for sid in ('8401', '8402', '8403', '8404'):
        _cache_file(m, sid, 'flac', b'fLaC')
    fill = _cache_fill(m, (8 << 30) - 400 - 100, 8410, last=20, saved=3)
    _cache_index(m, [
        {'id': '8401', 'title': 'Old A', 'size': 100, 'last': 1, 'saved': 1},
        {'id': '8402', 'title': 'Old B', 'size': 100, 'last': 2, 'saved': 2},
        {'id': '8403', 'title': 'Protected oldest', 'size': 100, 'last': 1, 'saved': 9},
        {'id': '8404', 'title': 'Newer', 'size': 100, 'last': 5, 'saved': 5},
    ] + fill, next_seq=100)
    _cache_protect_ids(m, [e['id'] for e in fill] + ['8403'])
    url = 'https://m7.music.126.net/stream/8405.flac'
    data = b'fLaC' + b'x' * (250 - 4)
    part, done_path = _stream_paths(url, 17)
    m.fs[part] = data; m.fs[done_path] = b'done'
    done = _stream_done(m, url, 17, len(data))
    meta = _cache_ent(m, '8405', 'New', 'Artist', 'Album', '', 'lossless', 'flac', len(data), 1000)
    r = _adopt_stream(m, meta, url, done, part, done_path)
    expect(r == 1
           and f'{NE_AUDIO_DIR}/8401.flac' not in m.fs and f'{NE_AUDIO_DIR}/8402.flac' not in m.fs
           and f'{NE_AUDIO_DIR}/8403.flac' in m.fs and f'{NE_AUDIO_DIR}/8404.flac' in m.fs
           and f'{NE_AUDIO_DIR}/8405.flac' in m.fs
           and b'8401' not in m.fs.get(NE_AUDIO_INDEX, b'') and b'8402' not in m.fs.get(NE_AUDIO_INDEX, b'')
           and b'8405' in m.fs.get(NE_AUDIO_INDEX, b'')
           and s32(m.call(PSYMS['ne_cache_lookup'], a0=m.cstr('8403'), a1=0, count=2_000_000)) == 1
           and s32(m.call(PSYMS['ne_cache_lookup'], a0=m.cstr('8404'), a1=0, count=2_000_000)) == 1
           and s32(m.call(PSYMS['ne_cache_lookup'], a0=m.cstr('8401'), a1=0, count=2_000_000)) == 0,
           f'batch eviction removes the oldest multiple victims, keeps protected/newer entries and rebuilds the lookup map ({r})')

    # cache index load does not stat every audio file; lookup verifies only the entry it uses
    m = _ne_cache_m()
    _cache_file(m, '8501', 'flac', b'fLaC'); _cache_file(m, '8502', 'mp3', b'ID3')
    _cache_index(m, [{'id': '8501', 'title': 'First', 'size': 4, 'type': 'flac'},
                     {'id': '8502', 'title': 'Second', 'size': 3, 'type': 'mp3'}])
    m.calls = []
    expect(s32(m.call(PSYMS['ne_cache_lookup'], a0=m.cstr('8502'), a1=0, count=5_000_000)) == 1
           and [c[1] for c in m.calls if c[0] == '__xstat' and c[1].startswith(NE_AUDIO_DIR + '/')]
           == [f'{NE_AUDIO_DIR}/8502.mp3'],
           'cache lookup verifies only the used entry instead of statting every index line at load')

    # unknown-size download keeps total unknown and retries with a fresh HTTP request, not a fast-path adoption
    audio = b'fLaC' + bytes(range(120))
    m, st = _dl_m({'audio': audio, 'extra': {'7301': {'size': 0}}, 'audio_code': 500})
    rows = _rows_buf(m, _specs([7301], art='https://p1.music.126.net/img/dl'))
    expect(_s32(m.call(PSYMS['ne_dl_add'], a0=rows, a1=1, count=10_000_000)) == 1, 'unknown-size download queues')
    _stream_put(m, f'{NE_DL_DIR}/7301.part', audio[:96])
    _dl_etag(m, '7301')
    m.call(PSYMS['ne_dl_step'], a0=1000, count=80_000_000); m.call(PSYMS['ne_api_step'], count=200_000_000)
    m.call(PSYMS['ne_dl_step'], a0=1001, count=80_000_000); _dl_worker(m)
    m.call(PSYMS['ne_dl_step'], a0=1100, count=80_000_000)
    got, total = _dl_info(m, '7301')[1:]
    expect(got == 96 and total == 0, f'an unknown-size failure keeps total unknown ({got}/{total})')
    st['audio_code'] = 0
    expect(_s32(m.call(PSYMS['ne_dl_resume'], a0=m.cstr('7301'), count=1_000_000)) == 1, 'unknown-size failure resumes')
    m.call(PSYMS['ne_dl_step'], a0=2000, count=80_000_000); m.call(PSYMS['ne_api_step'], count=200_000_000)
    m.call(PSYMS['ne_dl_step'], a0=2001, count=80_000_000)
    expect(m.thread is not None, 'retry starts a download worker instead of using the complete fast path')
    _dl_worker(m)
    expect(len(st.get('audio_reqs', [])) == 2,
           f'retry issues a fresh HTTP request instead of adopting the partial ({st.get("audio_reqs")})')
    m.call(PSYMS['ne_dl_step'], a0=2100, count=80_000_000)
    expect(m.fs.get(f'{NE_AUDIO_DIR}/7301.flac') == audio, 'the resumed unknown-size download completes')

    # 803 must strip the previous account's login cookies before merging the new whitelist
    m = api_m([{'rc': 0, 'code': 200, 'body': b'{"code":803}',
                'head': ['Set-Cookie: MUSIC_U=new-u; Path=/']}], jar='MUSIC_U=old; __csrf=oldc; _ntes_nuid=keep')
    m.call(PSYMS['ne_api_poll_qr'], a0=m.cstr('kc'), a1=2, count=2_000_000)
    m.call(PSYMS['ne_api_step'], count=200_000_000)
    saved = m.fs.get(NE_COOKIE, b'')
    expect(b'MUSIC_U=new-u' in saved and b'oldc' not in saved and b'_ntes_nuid=keep' in saved,
           f'803 strips old login cookies and keeps device cookies ({saved!r})')

    # an import file whose whitelist does not fit the jar is rejected and kept, with the old session unchanged
    imp = ('MUSIC_U=' + 'u' * 900 + '; __csrf=' + 'c' * 900 + ';').encode()
    m = api_m([_profile()], jar='MUSIC_U=old; __csrf=oldc')
    m.fs[NE_IMPORT] = imp
    g0 = m.call(PSYMS['ne_auth_gen'], count=100000)
    m.call(PSYMS['ne_api_import'], a0=7, count=2_000_000)
    m.call(PSYMS['ne_api_step'], count=200_000_000)
    res = api_take(m)
    expect(res is None or res['code'] != NE_OK, 'an overflowing import returns an error')
    expect(NE_IMPORT in m.fs and b'MUSIC_U=old' in m.fs.get(NE_COOKIE, b'')
           and m.call(PSYMS['ne_auth_gen'], count=100000) == g0,
           'an overflowing import fails, keeps its file and leaves the old cookie')


def view_sort_tests(ctx):
    """NetEase list view/sort state and display order (patch/nepage.c): controls, card labels/directions, orders, mapping and paging."""
    expect = ctx.expect
    import calendar
    ROW, TY = O['LIST_ROW_H'], O['LIST_TITLE_Y']
    TOP_M, TOP_S = 60, O['SG_TOP']
    AZ_RAIL, AZ_HEAD = '/mnt/data/m1plus/appearance-index-rail', '/mnt/data/m1plus/appearance-headers'
    PLAIN_FILES = {AZ_RAIL: b'0\n', AZ_HEAD: b'0\n'}

    def year_ms(y): return calendar.timegm((y, 1, 1, 0, 0, 0)) * 1000

    def pl(i, name, tracks=0, plays=0, owned=True, special=0):
        return {'id': i, 'name': name, 'userId': 42 if owned else 7, 'subscribed': not owned, 'specialType': special,
                'trackCount': tracks, 'playCount': plays, 'picUrl': f'https://p1.music.126.net/p{i}'}

    def al(i, name, artist='', year=0, plays=0):
        d = {'id': i, 'name': name, 'artist': {'name': artist}, 'picUrl': f'https://p1.music.126.net/al{i}', 'playCount': plays}
        if year: d['publishTime'] = year_ms(year)
        return d

    def song(i, name, artist='', album=''):
        d = {'id': i, 'name': name, 'dt': 60000, 'fee': 0, 'al': {'name': album, 'picUrl': f'https://p1.music.126.net/s{i}'}}
        if artist: d['ar'] = [{'name': artist}]
        return d

    pl_rows = [pl(1, 'Zeta', 5, 100), pl(2, 'alpha', 20, 50), pl(3, 'Beta', 20, 900), pl(4, 'The Delta', 0, 50)]
    al_rows = [al(1, 'Zeta', 'Bob', 2005, 100), al(2, 'alpha', 'alice', 2010, 200), al(3, 'Beta', '', 0, 300),
               al(4, 'The Delta', 'Carol', 1999, 400), al(5, 'Gamma', 'alice', 2010, 500), al(6, '', '', 0, 600)]
    song_rows = [song(11, 'Zeta', 'Bob', 'b-alb'), song(12, 'Gamma', 'alice', 'a-alb'), song(13, 'alpha', 'alice', 'a-alb'),
                 song(14, 'Beta', '', ''), song(15, 'The Delta', 'Carol', 'c-alb')]

    def make_route(cfg):
        base = _page_route(cfg.get('state', {}))
        calls = cfg.setdefault('calls', {})

        def ans(req):
            url, form = req['url'], form_dict(req)
            if url.endswith('/api/song/enhance/player/url/v1'):
                return _url_answer(_url_ids(req))
            if url.endswith('/api/personalized/playlist'):
                calls['personalized'] = calls.get('personalized', 0) + 1
                return _body({'code': 200, 'result': cfg.get('personalized', pl_rows)})
            if url.endswith('/api/user/playlist'):
                off = int(form.get('offset', '0'))
                calls['playlists'] = calls.get('playlists', []) + [off]
                pages = cfg.get('playlist_pages')
                if pages is not None:
                    if off not in pages:
                        return _body({'code': 200, 'playlist': [], 'more': False, 'hasMore': False})
                    rows, more = pages[off]
                    return _body({'code': 200, 'playlist': rows, 'more': more, 'hasMore': more})
                return _body({'code': 200, 'playlist': cfg.get('playlists', pl_rows), 'more': False, 'hasMore': False})
            if url.endswith('/api/album/sublist'):
                return _body({'code': 200, 'data': cfg.get('albums', al_rows), 'more': False, 'hasMore': False})
            if url.endswith('/api/v1/artist/list'):
                return _body({'code': 200, 'artists': [{'id': 71, 'name': 'Artist A', 'picUrl': 'https://p1.music.126.net/ar'}], 'more': False})
            if url.endswith('/api/artist/albums/71'):
                return _body({'code': 200, 'hotAlbums': cfg.get('artist_albums', al_rows), 'more': False, 'hasMore': False})
            if url.endswith('/api/v3/discovery/recommend/songs'):
                return _body({'code': 200, 'data': {'dailySongs': cfg.get('daily', song_rows)}})
            if url.endswith('/api/v6/playlist/detail'):
                pid = form.get('id', '')
                tracks = cfg.get('detail', {}).get(pid, song_rows)
                return _body({'code': 200, 'playlist': {'trackCount': len(tracks), 'trackIds': [], 'tracks': tracks}})
            if '/api/v1/album/' in url:
                return _body({'code': 200, 'album': {'id': 77}, 'songs': cfg.get('album_songs', song_rows)})
            if url.endswith('/api/search/get'):
                return _body({'code': 200, 'result': {'songs': [], 'hasMore': False}})
            return base(req)
        return ans

    def open_page(cfg):
        if cfg.get('files'):
            m = page_m([make_route(cfg)], logged=True)
            for k, v in cfg['files'].items(): m.fs[k] = v
            assert page_open(m) == 0
            expect(m.call(PSYMS['ne_api_step'], count=200_000_000) == 1, 'the page account request runs')
            page_tick(m); _drain_likes(m)
            return m
        return _open_logged(make_route(cfg))

    def enter(m, l1, row):
        page_tap(m, text_y(m, l1))
        page_tap(m, text_y(m, row))

    def load(m, want=1):
        r = m.call(PSYMS['ne_api_step'], count=200_000_000)
        if want is not None: expect(r == want, f'the list request returns {want} ({r})')
        page_tick(m)

    def open_list(cfg, which):
        m = open_page(cfg)
        if which == 'pl':
            enter(m, 'My Music', 'Created Playlists')
        elif which == 'recommended':
            enter(m, 'Recommendations', 'Recommended Playlists')
        elif which == 'al':
            enter(m, 'My Music', 'Albums')
        else:
            enter(m, 'Recommendations', 'Daily Recommendations')
        load(m)
        return m

    def card_open(m):
        if not vis(m, 'vs_card')[0]: m.click('btn_more')

    def close_card(m):
        if vis(m, 'vs_card')[0]: m.click('btn_more')

    def labels(m): return [m.wtext.get(m.widgets[f'vs_label{i}']) for i in range(4)]

    def actions(m): return [m.wtext.get(m.widgets[f'vs_label{i}']) for i in (6, 7)]

    def glass(m): return m.props.get((m.widgets['vs_card'], 'style:normal:bg_image'))

    def ticks(m): return [m.props.get((m.widgets[f'vs_tick{i}'], 'visible'), 0) for i in range(6)]

    def to_list(m):
        card_open(m)
        if ticks(m)[4]: m.click('vs_item5')
        if vis(m, 'vs_card')[0]: m.click('vs_scrim')

    def sub_text(m, i):
        return m.wtext.get(m.widgets[f'vs_sub{i}']) if vis(m, f'vs_sub{i}')[0] else None

    def pick(m, row, rev=False):
        card_open(m); m.click('vs_item0')
        if row:
            card_open(m); m.click(f'vs_item{row}')
            if rev:
                card_open(m); m.click(f'vs_item{row}')

    def rows_of(m, names, top=TOP_M, off=0, style=('label_row_title', 'label_grid_title')):
        texts, styles, _, _ = page_paint(m, off)
        pos, order = {}, []
        for (t, rc), st in zip(texts, styles):
            if st in style and t in names and rc[1] >= 0:
                idx = (rc[1] + off - top - TY) // ROW
                pos[t] = (idx, rc[1], rc[0])
                order.append((idx, rc[0], t))
        return pos, [t for _, _, t in sorted(order)]

    def order(m, names, top=TOP_M, off=0):
        return rows_of(m, names, top=top, off=off)[1]

    # 1. applicability: sortable lists open the card from "..." and keep the 156 px title room; excluded levels keep "..." for the popup
    m = open_page({})
    expect(vis(m, 'btn_more') == (1, 1) and m.props.get((m.widgets['label_title'], 'w')) == O['NAV_VIEW_X'] - O['NAV_TITLE_X'] == 156,
           'root keeps "..." and the 156 px title room')
    page_click(m, 'btn_more')
    expect(vis(m, 'rp_card') == (1, 1) and vis(m, 'vs_card') == (0, 0), 'the root "..." still opens the account popup')
    page_click(m, 'rp_scrim')
    page_tap(m, text_y(m, 'Cached Songs'))
    expect(vis(m, 'btn_more') == (1, 1) and m.props.get((m.widgets['label_title'], 'w')) == 156,
           'Cached Songs keeps "..." and the 156 px title room')
    for kind, cfg, nav in (('pl', {}, ('My Music', 'Created Playlists')), ('rec', {}, ('Recommendations', 'Recommended Playlists')),
                          ('al', {}, ('My Music', 'Albums')), ('daily', {}, ('Recommendations', 'Daily Recommendations'))):
        m = open_page(cfg)
        enter(m, *nav); load(m)
        expect(vis(m, 'btn_more') == (1, 1) and m.props.get((m.widgets['label_title'], 'w')) == O['NAV_VIEW_X'] - O['NAV_TITLE_X'] == 156,
               f'{kind}: an applicable list keeps "..." and the 156 px small title room')
    m = open_page({})
    m.traps[PSYMS['keyboard_open']] = 'kb'; m.handlers[PSYMS['keyboard_open']] = 'kb_trap'; m.trap_log = []
    page_tap(m, text_y(m, 'Search'))
    kb = next(t for t in m.trap_log if t[0] == 'kb')
    m.call(kb[4], a0=m.cstr('q'), count=80_000_000)
    load(m, want=None)
    expect(vis(m, 'btn_more') == (0, 0) and not shows(m, 'label_title') and shows(m, 'ne_sfield'),
           'search results hide "...", the small title and keep the search field')

    # 2. card labels, ticks, action rows and direction lines per group
    m = open_page({'personalized': pl_rows}); enter(m, 'Recommendations', 'Recommended Playlists'); load(m)
    m.click('btn_more')
    expect(vis(m, 'vs_card') == (1, 1) and vis(m, 'vs_scrim') == (1, 1) and vis(m, 'rp_card') == (0, 0),
           'a sortable list "..." opens the card and scrim, not the popup')
    expect(labels(m) == ['Default', 'Title', 'Tracks', 'Plays']
           and all(vis(m, f'vs_item{i}')[0] == 1 for i in (0, 1, 2, 3, 4, 5))
           and vis(m, 'vs_item6') == (0, 0) and vis(m, 'vs_item7') == (0, 0)
           and glass(m) == 'vs_glass6',
           f'the playlist card labels and offers its four sorts and Grid/List only, six rows ({labels(m)}, {glass(m)})')
    expect(actions(m)[:2] == ['Select', 'Add to My Albums']
           and all(m.props.get((m.widgets[f'vs_item{i}'], 'y')) == 50 * k for k, i in enumerate((4, 5, 0, 1, 2, 3))),
           'the shared NetEase card carries Select and Add to My Albums, hidden while Grid/List and the sorts pack in six rows')
    expect(ticks(m) == [1, 0, 0, 0, 1, 0] and all(sub_text(m, i) is None for i in range(4)),
           f'the playlist card starts on Default and Grid, with no direction line under Default ({ticks(m)})')
    m.click('vs_item2')
    expect(vis(m, 'vs_card') == (0, 0) and vis(m, 'vs_scrim') == (0, 0), 'a sort row closes the card')
    card_open(m)
    expect(ticks(m) == [0, 0, 1, 0, 1, 0] and sub_text(m, 2) == 'Most First', 'Tracks ticks and reads Most First')
    m.click('vs_item2'); card_open(m)
    expect(sub_text(m, 2) == 'Fewest First', 'tapping the ticked Tracks row reverses it to Fewest First')
    m.click('vs_item3'); card_open(m)
    expect(sub_text(m, 3) == 'Most First', 'Plays reads Most First')
    m.click('vs_item0'); card_open(m)
    expect(ticks(m) == [1, 0, 0, 0, 1, 0] and sub_text(m, 0) is None, 'Default is plain and clears the reverse')
    m.click('vs_item0'); card_open(m)
    expect(ticks(m) == [1, 0, 0, 0, 1, 0] and sub_text(m, 0) is None, 'tapping Default again keeps it plain')
    m.click('btn_more')
    expect(vis(m, 'vs_card') == (0, 0), '"..." again closes the card')
    m.click('btn_more'); m.click('vs_scrim')
    expect(vis(m, 'vs_card') == (0, 0), 'the scrim closes the card')
    m.click('btn_more'); m.click('btn_more')
    expect(vis(m, 'vs_card') == (0, 0) and vis(m, 'rp_card') == (0, 0), '"..." toggles its own card without opening the popup')

    m = open_page({'albums': al_rows}); enter(m, 'My Music', 'Albums'); load(m)
    card_open(m)
    expect(labels(m) == ['Default', 'Title', 'Artist', 'Year']
           and all(vis(m, f'vs_item{i}')[0] == 1 for i in (0, 1, 2, 3, 4, 5))
           and vis(m, 'vs_item6') == (0, 0) and vis(m, 'vs_item7') == (0, 0)
           and glass(m) == 'vs_glass6',
           f'the album card labels Default/Title/Artist/Year and offers Grid/List ({labels(m)}, {glass(m)})')
    m.click('vs_item3'); card_open(m)
    expect(sub_text(m, 3) == 'Newest First', 'Year reads Newest First')
    m.click('vs_item3'); card_open(m)
    expect(sub_text(m, 3) == 'Oldest First', 'Year reverses to Oldest First')
    m.click('vs_item2'); card_open(m)
    expect(sub_text(m, 2) == 'A–Z', 'Artist reads A–Z')
    m.click('vs_item2'); card_open(m)
    expect(sub_text(m, 2) == 'Z–A', 'Artist reverses to Z–A')

    # Artist -> Albums omits the Artist row
    m = open_page({'artist_albums': al_rows})
    page_tap(m, text_y(m, 'Artists')); load(m)
    page_tap(m, text_y(m, 'Artist A'))
    page_tap(m, text_y(m, 'Albums')); load(m)
    card_open(m)
    expect(vis(m, 'vs_item2') == (0, 0) and vis(m, 'vs_item0')[0] == 1 and vis(m, 'vs_item1')[0] == 1 and vis(m, 'vs_item3')[0] == 1
           and vis(m, 'vs_item4')[0] == 1 and vis(m, 'vs_item5')[0] == 1
           and vis(m, 'vs_item6') == (0, 0) and vis(m, 'vs_item7') == (0, 0),
           'an artist album list hides the Artist sort row and keeps the other rows')

    m = open_page({'daily': song_rows}); enter(m, 'Recommendations', 'Daily Recommendations'); load(m)
    card_open(m)
    expect(labels(m) == ['Default', 'Title', 'Artist', 'Album']
           and all(vis(m, f'vs_item{i}')[0] == 1 for i in range(4))
           and vis(m, 'vs_item4')[0] == 0 and vis(m, 'vs_item5')[0] == 0
           and vis(m, 'vs_item6') == (1, 1) and vis(m, 'vs_item7') == (0, 0)
           and actions(m)[0] == 'Select' and glass(m) == 'vs_glass5'
           and all(m.props.get((m.widgets[f'vs_item{i}'], 'y')) == 50 * k for k, i in enumerate((6, 0, 1, 2, 3)))
           and vis(m, 'vs_hair')[0] == 1 and m.props.get((m.widgets['vs_hair'], 'y')) == 50,
           f'the song card offers Select then the four sorts, five rows in vs_glass5 ({labels(m)}, {glass(m)})')
    m.click('vs_item2'); card_open(m)
    expect(sub_text(m, 2) == 'A–Z', 'song Artist reads A–Z')
    m.click('vs_item2'); card_open(m)
    expect(sub_text(m, 2) == 'Z–A', 'song Artist reverses to Z–A')
    m.click('vs_item0')

    # Back closes an open card before leaving the level
    m = open_page({'personalized': pl_rows}); enter(m, 'Recommendations', 'Recommended Playlists'); load(m)
    card_open(m); m.click('btn_return')
    expect(vis(m, 'vs_card') == (0, 0) and 'Zeta' in paint_text(m), 'Back closes the card and stays on the list')
    m.click('btn_return')
    expect('Recommended Playlists' in paint_text(m), 'a second Back leaves the list')

    # 3. playlist orders
    names = {r['name'] for r in pl_rows}
    m = open_list({'personalized': pl_rows, 'files': PLAIN_FILES}, 'recommended')
    to_list(m)
    expect(order(m, names) == ['Zeta', 'alpha', 'Beta', 'The Delta'], 'playlist Default keeps API order')
    pick(m, 1)
    expect(order(m, names) == ['alpha', 'Beta', 'The Delta', 'Zeta'], f'playlist Title A–Z ({order(m, names)})')
    pick(m, 1, rev=True)
    expect(order(m, names) == ['Zeta', 'The Delta', 'Beta', 'alpha'], f'playlist Title Z–A ({order(m, names)})')
    pick(m, 2)
    expect(order(m, names) == ['alpha', 'Beta', 'Zeta', 'The Delta'], f'playlist Tracks Most First, ties Title A–Z ({order(m, names)})')
    pick(m, 2, rev=True)
    expect(order(m, names) == ['The Delta', 'Zeta', 'alpha', 'Beta'], f'playlist Tracks Fewest First keeps title ties A–Z ({order(m, names)})')
    pick(m, 3)
    expect(order(m, names) == ['Beta', 'Zeta', 'alpha', 'The Delta'], f'playlist Plays Most First, ties Title A–Z ({order(m, names)})')
    pick(m, 3, rev=True)
    expect(order(m, names) == ['alpha', 'The Delta', 'Zeta', 'Beta'], f'playlist Plays Fewest First keeps title ties A–Z ({order(m, names)})')

    # 4. album orders: missing artist/year/title last in both directions, ties by Title A–Z
    anames = {r['name'] for r in al_rows if r['name']}
    m = open_list({'albums': al_rows, 'files': PLAIN_FILES}, 'al')
    to_list(m)
    expect(order(m, anames) == ['Zeta', 'alpha', 'Beta', 'The Delta', 'Gamma'], 'album Default keeps API order')
    pick(m, 1)
    pos, o = rows_of(m, anames)
    expect(o == ['alpha', 'Beta', 'The Delta', 'Gamma', 'Zeta'] and all(pos[t][0] == i for i, t in enumerate(o)),
           f'album Title A–Z with the missing title last ({pos})')
    pick(m, 1, rev=True)
    pos, o = rows_of(m, anames)
    expect(o == ['Zeta', 'Gamma', 'The Delta', 'Beta', 'alpha'] and all(pos[t][0] == i for i, t in enumerate(o)),
           f'album Title Z–A with the missing title last ({pos})')
    pick(m, 2)
    pos, _ = rows_of(m, anames)
    expect([pos[t][0] for t in ('alpha', 'Gamma', 'Zeta', 'The Delta', 'Beta')] == [0, 1, 2, 3, 4],
           f'album Artist A–Z groups ties by Title A–Z and leaves missing artists last ({pos})')
    pick(m, 2, rev=True)
    pos, _ = rows_of(m, anames)
    expect([pos[t][0] for t in ('The Delta', 'Zeta', 'alpha', 'Gamma', 'Beta')] == [0, 1, 2, 3, 4],
           f'album Artist Z–A reverses present artists, keeps title ties A–Z and missing last ({pos})')
    pick(m, 3)
    pos, _ = rows_of(m, anames)
    expect([pos[t][0] for t in ('alpha', 'Gamma', 'Zeta', 'The Delta', 'Beta')] == [0, 1, 2, 3, 4],
           f'album Year Newest First keeps ties Title A–Z and missing years last ({pos})')
    pick(m, 3, rev=True)
    pos, _ = rows_of(m, anames)
    expect([pos[t][0] for t in ('The Delta', 'Zeta', 'alpha', 'Gamma', 'Beta')] == [0, 1, 2, 3, 4],
           f'album Year Oldest First reverses present years with missing last and ties Title A–Z ({pos})')

    # 5. song orders: missing artist/album last both ways, ties keep API order
    snames = {r['name'] for r in song_rows}
    m = open_list({'daily': song_rows, 'files': PLAIN_FILES}, 'daily')
    expect(order(m, snames, top=TOP_S) == ['Zeta', 'Gamma', 'alpha', 'Beta', 'The Delta'], 'song Default keeps API order')
    pick(m, 1)
    expect(order(m, snames, top=TOP_S) == ['alpha', 'Beta', 'The Delta', 'Gamma', 'Zeta'], 'song Title A–Z')
    pick(m, 1, rev=True)
    expect(order(m, snames, top=TOP_S) == ['Zeta', 'Gamma', 'The Delta', 'Beta', 'alpha'], 'song Title Z–A')
    pick(m, 2)
    expect(order(m, snames, top=TOP_S) == ['Gamma', 'alpha', 'Zeta', 'The Delta', 'Beta'], f'song Artist A–Z keeps API ties and missing last ({order(m, snames, top=TOP_S)})')
    pick(m, 2, rev=True)
    expect(order(m, snames, top=TOP_S) == ['The Delta', 'Zeta', 'Gamma', 'alpha', 'Beta'], f'song Artist Z–A keeps API ties and missing last ({order(m, snames, top=TOP_S)})')
    pick(m, 3)
    expect(order(m, snames, top=TOP_S) == ['Gamma', 'alpha', 'Zeta', 'The Delta', 'Beta'], f'song Album A–Z keeps API ties and missing last ({order(m, snames, top=TOP_S)})')
    pick(m, 3, rev=True)
    expect(order(m, snames, top=TOP_S) == ['The Delta', 'Zeta', 'Gamma', 'alpha', 'Beta'], f'song Album Z–A keeps API ties and missing last ({order(m, snames, top=TOP_S)})')

    # 6. state shared across Back and playlist pages; sort resets scroll; view switch preserves the first visible logical row
    many = [pl(100 + i, f'Item {i:02}', i, i * 10) for i in range(10)]
    m = open_list({'personalized': many, 'playlists': many}, 'recommended')
    pick(m, 1); pick(m, 1, rev=True)
    m.click('btn_return'); m.click('btn_return')
    enter(m, 'My Music', 'Created Playlists'); load(m, want=None)
    pos, o = rows_of(m, {r['name'] for r in many})
    expect(o[:4] == [f'Item {i:02}' for i in range(9, 5, -1)], f'playlist Title Z–A is shared with another playlist list ({o[:4]})')
    card_open(m)
    expect(ticks(m)[1] == 1 and sub_text(m, 1) == 'Z–A' and ticks(m)[4] == 1, 'the playlist card keeps its sort, direction and view across Back')
    close_card(m)
    off = TOP_M + 3 * ROW + 10
    m.props[(m.sv, 'yoffset')] = off; scroll_to(m, off)
    first_before = order(m, {r['name'] for r in many}, top=TOP_M, off=off)
    card_open(m); m.click('vs_item5')
    new_off = m.props.get((m.sv, 'yoffset'))
    shown_after = order(m, {r['name'] for r in many}, top=TOP_M, off=new_off)
    expect(vis(m, 'vs_card') == (1, 1) and ticks(m)[4] == 0 and ticks(m)[5] == 1 and new_off == TOP_M + 2 * ROW
           and first_before and first_before[0] == 'Item 07' and shown_after[0] == first_before[0],
           f'the view switch keeps the card open and preserves the first visible logical row ({new_off}, {shown_after[:2]})')
    close_card(m)
    # sort change resets the scroll to the top
    m.props[(m.sv, 'yoffset')] = 200; scroll_to(m, 200)
    pick(m, 2)
    expect(m.props.get((m.sv, 'yoffset')) == 0, 'changing the sort resets the scroll to the top')
    # reopen resets state to the defaults
    d = m.bound[(m.window, O['EVT_DESTROY'])]
    m.call(d[0], a0=d[1], a1=0, count=10_000_000)
    m.site = ApiSite(m, [make_route({'personalized': many})]); m.curl_site = m.site
    expect(page_open(m) == 0 and m.call(PSYMS['ne_api_step'], count=200_000_000) == 1, 'the page reopens')
    page_tick(m); _drain_likes(m)
    enter(m, 'Recommendations', 'Recommended Playlists'); load(m, want=None)
    card_open(m)
    expect(ticks(m) == [1, 0, 0, 0, 1, 0] and sub_text(m, 0) is None
           and order(m, {r['name'] for r in many})[:4] == [f'Item {i:02}' for i in range(4)],
           'reopening the page resets the view and sort state to the defaults')
    close_card(m)

    # login-state change resets state while staying logged in (cookie import bumps auth_gen)
    m = open_list({'personalized': pl_rows}, 'recommended')
    pick(m, 1)
    card_open(m); expect(ticks(m)[1] == 1, 'Title is selected before the auth change'); close_card(m)
    g = m.call(PSYMS['ne_auth_gen'], count=100000) + 1
    m.fs[NE_IMPORT] = b'Cookie: MUSIC_U=imported-u; __csrf=ic\r\n'
    m.call(PSYMS['ne_api_import'], a0=g, count=2_000_000)
    m.call(PSYMS['ne_api_step'], count=200_000_000)
    page_tick(m)
    page_tick(m)
    enter(m, 'Recommendations', 'Recommended Playlists'); load(m, want=None)
    card_open(m)
    expect(ticks(m)[0] == 1 and ticks(m)[1] == 0 and sub_text(m, 0) is None,
           'a login-state change resets the view and sort state to the defaults')
    close_card(m)

    # 7. display order drives activation, Play/Shuffle queue order and the row-menu target
    m = open_list({'daily': song_rows}, 'daily')
    pick(m, 1)  # Title: alpha(13), Beta(14), The Delta(15), Gamma(12), Zeta(11)
    order_ids = [13, 14, 15, 12, 11]

    def started():
        m.played = None
        expect(_prep_run(m, 1000) and m.played is not None, 'playback prepares')
        return [int(m.read_cstr(m.word(r + O['REC_PATH'])).rsplit('/', 1)[1].split('.')[0]) for r in m.played[0]]

    page_tap(m, text_y(m, 'Beta'))
    expect(started() == [14, 15, 12, 11, 13], 'tapping the second displayed row plays from it in display order')
    m.played = None; m.click('ne_play')
    expect(started() == order_ids, 'the Play pill starts the display order from the first displayed row')
    m.played = None; m.click('ne_shuffle')
    expect(started() == order_ids and m.fs.get('/mnt/data/m1plus/playback-shuffle') == b'1\n',
           'the Shuffle pill starts the display order and sets shuffle mode')

    # row-menu target follows the displayed row: The Delta (display row 2, raw id 15), not raw row 2 (alpha id 13)
    m.site.reqs.clear()
    page_tap(m, text_y(m, 'The Delta'), x=300)
    expect(vis(m, 'rm_card') == (1, 1), 'the displayed row opens its row menu')
    page_click(m, 'rm_item1')
    expect(m.call(PSYMS['ne_api_step'], count=200_000_000) == 1, 'the like request runs')
    like_reqs = [q for q in m.site.reqs if q['url'].endswith('/api/radio/like')]
    expect(like_reqs and form_dict(like_reqs[-1]).get('trackId') == '15' and form_dict(like_reqs[-1]).get('like') == 'true',
           f'the row menu likes the displayed row ({like_reqs and form_dict(like_reqs[-1])})')

    # paging append rebuilds the display order under the active sort
    first = [pl(200 + i, f'P{i:02}', i + 1, 1000 + i) for i in range(50)]
    more = [pl(300, 'Page End', 1000, 1), pl(301, 'ZZ New', 999, 1)]
    mp = open_page({'playlist_pages': {0: (first, True), 50: (more, False)}})
    enter(mp, 'My Music', 'Created Playlists'); load(mp)
    pick(mp, 2)  # Tracks Most First
    h = mp.props.get((mp.sv, 'virtual_h'), 0)
    off = max(0, h - O['GRID_VIEW_H'] - 40)
    mp.props[(mp.sv, 'yoffset')] = off; scroll_to(mp, off)
    mp.calls = []; page_tick(mp)
    expect(mp.call(PSYMS['ne_api_step'], count=200_000_000) == 1, 'the next playlist page runs')
    page_tick(mp)
    allnames = {r['name'] for r in first + more}
    got = order(mp, allnames)[:3]
    expect(got == ['Page End', 'ZZ New', 'P49'], f'paging append re-sorts the merged rows under Most First ({got})')


def az_view_tests(ctx):
    """NetEase Grid/List views and A-Z list furniture (patch/nepage.c): grid geometry/covers/hits, list switch, sections/rail/pinned header and switches."""
    expect = ctx.expect
    AZ_RAIL, AZ_HEAD = '/mnt/data/m1plus/appearance-index-rail', '/mnt/data/m1plus/appearance-headers'
    COVER, COL_PITCH, ROW_GAP, GRID_PITCH = O['GRID_COVER'], O['GRID_COVER'] + O['GRID_GAP'], O['GRID_ROW_GAP'], O['GRID_COVER'] + O['GRID_TITLE_GAP'] + O['GRID_TITLE_H'] + O['GRID_SUB_H'] + O['GRID_ROW_GAP']
    GRID_ORIGIN = O['SG_TITLE_H'] + ROW_GAP
    ROW, TY, TX, HDR = O['LIST_ROW_H'], O['LIST_TITLE_Y'], 56, O['SG_HDR_H']
    TOP_PL, TOP_SONG = 60, O['SG_TOP']
    INSET, CBOT = O['SG_RAIL_INSET'], 24
    AZ_TITLES = ['1999', 'Abbey Road', 'Aja', 'Bitches Brew', 'Blue', 'Cheap Trick', 'Dookie', 'Dookie Two', 'Zeta']
    AZ_SECS = [(0, '#'), (1, 'A'), (3, 'B'), (5, 'C'), (6, 'D'), (8, 'Z')]

    def pl(i, name, tracks=0, plays=0, sub=''):
        return {'id': i, 'name': name, 'userId': 42, 'subscribed': False, 'specialType': 0, 'trackCount': tracks, 'playCount': plays,
                'copywriter': sub, 'picUrl': f'https://p1.music.126.net/azp{i}'}

    def al(i, name, artist=''):
        return {'id': i, 'name': name, 'artist': {'name': artist}, 'picUrl': f'https://p1.music.126.net/aza{i}'}

    def song(i, name):
        return {'id': 5000 + i, 'name': name, 'ar': [{'name': 'Artist'}], 'al': {'name': 'Album', 'picUrl': f'https://p1.music.126.net/azs{i}'}, 'dt': 1000, 'fee': 0}

    pl_rows = [pl(1, '1999', 7), pl(2, 'Abbey Road', 12), pl(3, 'Aja', 0, 0, 'Edit'), pl(4, 'Bitches Brew', 1),
               pl(5, 'Blue', 5), pl(6, 'Cheap Trick', 3), pl(7, 'Dookie', 2), pl(8, 'Dookie Two', 4), pl(9, 'Zeta', 6)]
    al_rows = [al(21, '1999', 'Zed'), al(22, 'Abbey Road', 'Beatles'), al(23, 'Aja', 'Steely'), al(24, 'Blue', 'Joni'),
               al(25, 'Zeta', 'Zed')]
    song_rows = [song(i, n) for i, n in enumerate(AZ_TITLES)]

    def make_route(cfg):
        base = _page_route(cfg.get('state', {}))
        calls = cfg.setdefault('calls', {})

        def ans(req):
            url, form = req['url'], form_dict(req)
            if url.endswith('/api/song/enhance/player/url/v1'):
                return _url_answer(_url_ids(req))
            if url.endswith('/api/personalized/playlist'):
                return _body({'code': 200, 'result': cfg.get('personalized', pl_rows)})
            if url.endswith('/api/album/sublist'):
                return _body({'code': 200, 'data': cfg.get('albums', al_rows), 'more': False, 'hasMore': False})
            if url.endswith('/api/v3/discovery/recommend/songs'):
                return _body({'code': 200, 'data': {'dailySongs': cfg.get('daily', song_rows)}})
            if url.endswith('/api/v6/playlist/detail'):
                calls['pl_detail'] = calls.get('pl_detail', []) + [form.get('id', '')]
                return _body({'code': 200, 'playlist': {'trackCount': 1, 'trackIds': [], 'tracks': []}})
            if '/api/v1/album/' in url:
                calls['al_detail'] = calls.get('al_detail', []) + [url.rsplit('/', 1)[1]]
                return _body({'code': 200, 'album': {'id': 0}, 'songs': []})
            return base(req)
        return ans

    def open_logged(cfg, files=None):
        m = page_m([make_route(cfg)], logged=True)
        for k, v in (files or {}).items(): m.fs[k] = v
        assert page_open(m) == 0
        expect(m.call(PSYMS['ne_api_step'], count=200_000_000) == 1, 'the page account request runs')
        page_tick(m)
        _drain_likes(m)
        return m

    def load(m, want=1):
        r = m.call(PSYMS['ne_api_step'], count=200_000_000)
        if want is not None: expect(r == want, f'the list request returns {want} ({r})')
        page_tick(m)

    def open_group(cfg, which, files=None):
        m = open_logged(cfg, files)
        if which == 'pl':
            page_tap(m, text_y(m, 'Recommendations')); page_tap(m, text_y(m, 'Recommended Playlists'))
        elif which == 'al':
            page_tap(m, text_y(m, 'My Music')); page_tap(m, text_y(m, 'Albums'))
        else:
            page_tap(m, text_y(m, 'Recommendations')); page_tap(m, text_y(m, 'Daily Recommendations'))
        load(m)
        return m

    def card(m, row, rev=False):
        if not vis(m, 'vs_card')[0]: m.click('btn_more')
        m.click(f'vs_item{row}')
        if rev:
            if not vis(m, 'vs_card')[0]: m.click('btn_more')
            m.click(f'vs_item{row}')

    def paint_at(m, off):
        texts, styles, blits, fills = page_paint(m, off)
        return {'texts': texts, 'styles': styles, 'blits': blits, 'fills': fills}

    def set_off(m, off, paint=False):
        m.props[(m.sv, 'yoffset')] = off
        if paint: page_paint(m, off)
        else: scroll_to(m, off)

    def covers_at(m, off, size=COVER):
        fr = paint_at(m, off)
        return [b[2] for b in fr['blits'] if b[2][2] == size and b[2][3] > 0], fr

    def headers_at(m, off):
        fr = paint_at(m, off)
        return [(t, r) for (t, r), s in zip(fr['texts'], fr['styles']) if s == 'label_hdr']

    def all_headers(m):
        h = max(0, m.props.get((m.sv, 'virtual_h'), 0) - O['GRID_VIEW_H'])
        out = {}
        for off in range(0, h + 100, 100):
            set_off(m, off)
            for t, (x, y, w, hh) in headers_at(m, off):
                if y > 0: out[y + off] = t
        return out

    def rail_labels(m):
        ev = m.paint_event(); m.blits.clear(); m.texts.clear(); m.text_styles.clear(); m.fills.clear()
        m.call(PSYMS['np_on_rail_paint'], a0=0, a1=ev, count=40_000_000)
        return [t for t, _ in m.texts]

    def rail_ev(m, kind, j, t=3000):
        ev = m.alloc(0x30); m.u.mem_write(ev, bytes(0x30))
        m.setword(ev, {'down': 0xff, 'move': 0x101, 'up': 0x103, 'abort': 0x107}[kind])
        m.setword(ev + 8, t)
        m.setword(ev + 0x18, O['SG_RAIL_CX'])
        m.setword(ev + 0x1c, O['SG_RAIL_PAD'] + int((j + 0.5) * O['SG_RAIL_PITCH']))
        m.call(PSYMS['np_on_rail'], a0=0, a1=ev, count=80_000_000)
        return list(m.calls)

    def az_model(top, titles=AZ_TITLES, hh=HDR):
        sec_of = lambda i: max(k for k, (s, _) in enumerate(AZ_SECS) if s <= i)
        return (lambda s: top + s * hh + AZ_SECS[s][0] * ROW,
                lambda i: top + (sec_of(i) + 1) * hh + i * ROW,
                top + len(AZ_SECS) * hh + len(titles) * ROW)

    # 1. Playlist Grid: two 144 px columns, localized track-count/fallback subtitles, deferred cover decode and a cell tap opening its display row
    m = open_group({'personalized': pl_rows}, 'pl')
    _add_ne_cover(m, pl_rows[0]['picUrl'])
    rects, fr = covers_at(m, 0)
    second_h = O['GRID_VIEW_H'] - (GRID_ORIGIN + GRID_PITCH)
    want_rects = [(O['GRID_MARGIN'], GRID_ORIGIN, COVER, COVER),
                  (O['GRID_MARGIN'] + COL_PITCH, GRID_ORIGIN, COVER, COVER),
                  (O['GRID_MARGIN'], GRID_ORIGIN + GRID_PITCH, COVER, second_h),
                  (O['GRID_MARGIN'] + COL_PITCH, GRID_ORIGIN + GRID_PITCH, COVER, second_h)]
    expect(len(rects) == 4 and all(tuple(r) in want_rects for r in rects),
           f'playlist Grid paints two 144 px columns at x 12 and 164, 200 px rows ({rects})')
    gt = [(t, r) for (t, r), s in zip(fr['texts'], fr['styles']) if s == 'label_grid_title']
    gs = [(t, r) for (t, r), s in zip(fr['texts'], fr['styles']) if s == 'label_grid_sub']
    expect([t for t, _ in gt][:4] == ['1999', 'Abbey Road', 'Aja', 'Bitches Brew'] and all(r[2] == COVER for _, r in gt + gs)
           and all(r[:2] == (O['GRID_MARGIN'] + (i % 2) * COL_PITCH, GRID_ORIGIN + (i // 2) * GRID_PITCH + COVER + O['GRID_TITLE_GAP']) for i, (_, r) in enumerate(gt))
           and [t for t, _ in gs][:4] == ['7 tracks', '12 tracks', 'Edit', '1 track'],
           f'grid paints label_grid_title/sub from the displayed rows with localized track counts and the existing sub fallback ({[t for t, _ in gt]}, {[t for t, _ in gs]})')
    expect(not [u for u in m.loads if u.startswith('file://')], 'grid paint decodes no cover')
    page_tick(m)
    expect(any(u.startswith('file://') and u.endswith('-250.jpg') for u in m.loads), 'the page tick decodes the cached cover')
    card(m, 1)   # Title sort, stays in Grid
    fr2 = paint_at(m, 0)
    expect(vis(m, 'sg_rail') == (0, 0) and not [t for (t, r), s in zip(fr2['texts'], fr2['styles']) if s == 'label_hdr'],
           'Grid hides the A-Z rail and headers')

    gcfg = {'personalized': pl_rows, 'calls': {}}
    mg = open_group(gcfg, 'pl')
    card(mg, 1)
    page_tap(mg, 100, x=O['GRID_MARGIN'] + COL_PITCH + 50)
    expect(mg.call(PSYMS['ne_api_step'], count=200_000_000) == 1 and gcfg['calls'].get('pl_detail') == ['2'],
           f'a grid cell tap opens its displayed playlist; the second cell is raw id 2 ({gcfg["calls"]})')

    # 2. Album Grid: album sub stays the artist, and its cell tap opens the displayed album
    acfg = {'albums': al_rows, 'calls': {}}
    ma = open_group(acfg, 'al')
    ar, afr = covers_at(ma, 0)
    ags = [t for (t, r), s in zip(afr['texts'], afr['styles']) if s == 'label_grid_sub']
    expect(len(ar) == 4 and ags[:4] == ['Zed', 'Beatles', 'Steely', 'Joni'], f'album Grid keeps its artist subtitles ({ags})')
    card(ma, 1)
    page_tap(ma, 100, x=O['GRID_MARGIN'] + 50)
    expect(ma.call(PSYMS['ne_api_step'], count=200_000_000) == 1 and acfg['calls'].get('al_detail') == ['21'],
           f'an album grid cell tap opens its displayed album ({acfg["calls"]})')

    # 3. Grid -> List preserves the first visible logical row and sizes the A-Z list
    m = open_group({'personalized': pl_rows}, 'pl')
    card(m, 1)   # Title order, Grid
    off = GRID_ORIGIN + GRID_PITCH
    set_off(m, off, paint=True)
    fr = paint_at(m, off)
    before = [t for (t, r), s in zip(fr['texts'], fr['styles']) if s == 'label_grid_title']
    expect(before[:1] == ['Aja'], f'the grid at row 1 shows Aja first ({before[:2]})')
    if not vis(m, 'vs_card')[0]: m.click('btn_more')
    m.click('vs_item5')   # List, card stays open
    hy, ry, content = az_model(TOP_PL)
    maxs = content + CBOT - O['GRID_VIEW_H']
    expect(vis(m, 'vs_card') == (1, 1) and m.props.get((m.sv, 'yoffset')) == ry(2) - HDR
           and m.props.get((m.sv, 'virtual_h')) == content + CBOT,
           f'the Grid -> List switch keeps the card open, brings the first visible logical row ({before[:1]}) under the pinned header and sizes the A-Z list ({m.props.get((m.sv, "yoffset"))}, {m.props.get((m.sv, "virtual_h"))})')
    m.click('vs_scrim')
    expect(vis(m, 'sg_rail') == (1, 1) and vis(m, 'sg_bubble')[0] == 0, 'List + Title shows the rail and hides the bubble')

    # 4. List + Title A-Z layout: headers, row positions, pinned band, inset/width and rail jump
    got = all_headers(m)
    expect(got == {hy(s): l for s, (_, l) in enumerate(AZ_SECS)}, f'headers sit at az_hdr_y for each section ({got})')
    set_off(m, 0, paint=True)
    fr = paint_at(m, 0)
    titles = [(t, r) for (t, r), s in zip(fr['texts'], fr['styles']) if s == 'label_row_title']
    expect([(t, r[1]) for t, r in titles][:3] == [(AZ_TITLES[i], ry(i) + TY) for i in range(3)]
           and all(r[0] == TX and r[2] == (O['LIST_CHEV_X'] - 10 - INSET) - TX for _, r in titles),
           f'list rows use az_row_y and give up the rail inset on the right ({titles[:3]})')
    hair = [f for f in fr['fills'] if f[0] == O['LIST_HAIR']]
    expect(hair and all(f[1] == TX and f[3] == O['LIST_HAIR_END'] - INSET - TX for f in hair),
           f'row hairlines end at LIST_HAIR_END less the rail inset ({hair[:2]})')
    set_off(m, hy(1) + 20, paint=True)
    fr = paint_at(m, hy(1) + 20)
    pin = [f for f in fr['fills'] if f[0] == O['SG_HDR_BG']]
    pin_letters = [t for (t, r), s in zip(fr['texts'], fr['styles']) if s == 'label_hdr' and r[1] == 0]
    expect(pin and pin[0][1:] == (0, 0, 320, HDR) and pin_letters == ['A'], f'the pinned header band and letter are painted at the top ({pin}, {pin_letters})')
    set_off(m, 0)
    m.calls = []
    rail_ev(m, 'down', 2)
    want = min(hy(2), maxs)
    expect(any(c[0] == 'widget_grab' and c[2] == m.widgets['sg_rail'] for c in m.calls)
           and any(c[0] == 'widget_set_prop_int' and c[1] == m.sv and c[2] == 'yoffset' and c[3] == want for c in m.calls),
           'the rail touch grabs and jumps to section B')
    expect(m.props.get((m.sv, 'yoffset')) == want and vis(m, 'sg_bubble')[0] == 1 and m.wtext.get(m.widgets['sg_bubble_letter']) == 'B',
           f'a rail touch jumps to section B at {want} and shows its bubble ({m.props.get((m.sv, "yoffset"))}, {m.wtext.get(m.widgets["sg_bubble_letter"])})')
    m.calls = []
    rail_ev(m, 'move', 4, t=3040)
    want4 = min(hy(4), maxs)
    expect(m.props.get((m.sv, 'yoffset')) == want4 and m.wtext.get(m.widgets['sg_bubble_letter']) == 'D',
           f'dragging the rail jumps to section D at {want4} with its bubble ({m.props.get((m.sv, "yoffset"))}, {m.wtext.get(m.widgets["sg_bubble_letter"])})')
    rail_ev(m, 'up', 4, t=3100)
    expect(any(c[0] == 'widget_ungrab' and c[2] == m.widgets['sg_rail'] for c in m.calls) and vis(m, 'sg_bubble')[0] == 0,
           'releasing the rail lets go and hides the bubble')

    # headers and the pinned band are dead
    set_off(m, 0)
    m.calls = []; page_tap(m, hy(2) + 10)
    expect(m.call(PSYMS['ne_api_step'], count=200_000_000) == 0, 'a tap on a flowing header opens no row')
    set_off(m, hy(2) + 5)
    m.calls = []; page_tap(m, 10, off=hy(2) + 5)
    expect(m.call(PSYMS['ne_api_step'], count=200_000_000) == 0, 'a tap on the pinned band opens no row')

    # rail rendering includes the section letters
    expect(rail_labels(m) == ['#', 'A', 'B', 'C', 'D', 'Z'], f'the rail draws the section letters ({rail_labels(m)})')

    # 5. Z-A mirrors sections, rail and bubbles
    set_off(m, 0)
    card(m, 1)   # the ticked Title row flips to Z-A
    rev_titles = AZ_TITLES[::-1]
    expect(rail_labels(m) == ['Z', 'D', 'C', 'B', 'A', '#'], f'Z-A mirrors the rail letters ({rail_labels(m)})')
    got_heads = [l for _, l in sorted(all_headers(m).items())]
    expect(got_heads == ['Z', 'D', 'C', 'B', 'A', '#'], f'Z-A headers run Z..A and # last ({got_heads})')
    set_off(m, 0, paint=True)
    fr = paint_at(m, 0)
    titles = [t for (t, r), s in zip(fr['texts'], fr['styles']) if s == 'label_row_title' and r[1] > 0]
    expect(titles[:2] == rev_titles[:2], f'Z-A order paints the reversed titles ({titles[:3]})')

    # 6. Settings switches: Index Rail off (headers on), Section Headers off (rail on), and both off
    def list_title(x):
        card(x, 1)
        x.click('btn_more'); x.click('vs_item5'); x.click('vs_scrim')   # List view, Title order

    mr = open_group({'personalized': pl_rows}, 'pl', {AZ_RAIL: b'0\n'})
    list_title(mr)
    expect(vis(mr, 'sg_rail') == (0, 0) and mr.props.get((mr.sv, 'virtual_h')) == az_model(TOP_PL)[2] + CBOT,
           'Index Rail off: the rail is hidden, headers and sectioned height remain')
    got = all_headers(mr)
    expect(got == {hy(s): l for s, (_, l) in enumerate(AZ_SECS)}, f'Index Rail off: headers remain ({got})')
    set_off(mr, 0, paint=True)
    frm = paint_at(mr, 0)
    expect(all(r[2] == (O['LIST_CHEV_X'] - 10) - TX for (t, r), s in zip(frm['texts'], frm['styles']) if s == 'label_row_title'),
           'Index Rail off: the rows keep the full width')

    mh = open_group({'personalized': pl_rows}, 'pl', {AZ_HEAD: b'0\n'})
    list_title(mh)
    hh0 = az_model(TOP_PL, AZ_TITLES, 0)
    frh = paint_at(mh, 0)
    expect(not [t for (t, r), s in zip(frh['texts'], frh['styles']) if s == 'label_hdr']
           and not [f for f in frh['fills'] if f[0] == O['SG_HDR_BG']]
           and [(t, r[1]) for (t, r), s in zip(frh['texts'], frh['styles']) if s == 'label_row_title'][:3] == [(AZ_TITLES[i], hh0[1](i) + TY) for i in range(3)]
           and mh.props.get((mh.sv, 'virtual_h')) == hh0[2] + CBOT and vis(mh, 'sg_rail') == (1, 1),
           'Section Headers off: no headers or pinned band, the rows close up and the rail stays')
    expect(rail_labels(mh) == ['#', 'A', 'B', 'C', 'D', 'Z'], 'headers off: the rail still plans every section')
    mh.calls = []; rail_ev(mh, 'down', 2)
    expect(mh.props.get((mh.sv, 'yoffset')) == min(hh0[0](2), hh0[2] + CBOT - O['GRID_VIEW_H']),
           f'headers off: the rail jumps to section B\'s first row ({mh.props.get((mh.sv, "yoffset"))})')
    rail_ev(mh, 'up', 2, t=3100)

    mb = open_group({'personalized': pl_rows}, 'pl', {AZ_RAIL: b'0\n', AZ_HEAD: b'0\n'})
    list_title(mb)
    heads_mb = all_headers(mb)
    set_off(mb, 0, paint=True)
    frmb = paint_at(mb, 0)
    expect(vis(mb, 'sg_rail') == (0, 0) and not heads_mb
           and mb.props.get((mb.sv, 'virtual_h')) == az_model(TOP_PL, AZ_TITLES, 0)[2] + CBOT,
           'both switches off: plain list, no headers, no rail')
    expect(all(r[2] == (O['LIST_CHEV_X'] - 10) - TX for (t, r), s in zip(frmb['texts'], frmb['styles']) if s == 'label_row_title'),
           'both switches off: rows use the full right side')

    # 7. Song lists stay lists (no Grid row) and get A-Z on Title at SG_TOP
    ms = open_group({'daily': song_rows}, 'song')
    card(ms, 1)
    hs = az_model(TOP_SONG)
    heads_s = all_headers(ms)
    expect(vis(ms, 'sg_rail') == (1, 1) and ms.props.get((ms.sv, 'virtual_h')) == hs[2] + CBOT
           and heads_s == {hs[0](s): l for s, (_, l) in enumerate(AZ_SECS)},
           f'a song list has sections at SG_TOP and the rail ({ms.props.get((ms.sv, "virtual_h"))})')
    set_off(ms, 0, paint=True)
    frs = paint_at(ms, 0)
    expect(not [b for b in frs['blits'] if tuple(b[2][2:]) == (COVER, COVER)]
           and not [t for (t, r), s in zip(frs['texts'], frs['styles']) if s == 'label_grid_title']
           and [(t, r[1]) for (t, r), s in zip(frs['texts'], frs['styles']) if s == 'label_row_title'][:1] == [(AZ_TITLES[0], hs[1](0) + TY)],
           'song lists never paint the grid and still use the A-Z row geometry')
    ms.calls = []; ms.click('btn_more')
    expect(vis(ms, 'vs_item4')[0] == 0 and vis(ms, 'vs_item5')[0] == 0
           and vis(ms, 'vs_item6') == (1, 1) and vis(ms, 'vs_item7') == (0, 0), 'the song card offers Select and no Grid/List rows')
    ms.click('vs_scrim')

    # 8. Long localized subtitles fit the cell and an empty list is safe
    ml = open_group({'personalized': pl_rows}, 'pl')
    ml.strings['%d tracks'] = 'Tracks: ' + 'X' * 60
    frl = paint_at(ml, 0)
    gs = [t for (t, r), s in zip(frl['texts'], frl['styles']) if s == 'label_grid_sub']
    expect(any(t.endswith('…') for t in gs), f'a long localized subtitle is cut inside the cell ({gs})')

    me = open_group({'personalized': []}, 'pl')
    fr = paint_at(me, 0)
    expect(me.props.get((me.sv, 'virtual_h')) == O['GRID_VIEW_H'] and vis(me, 'sg_rail') == (0, 0), 'an empty grid has no rail and the view height')
    if not vis(me, 'vs_card')[0]: me.click('btn_more')
    me.click('vs_item5')
    fr = paint_at(me, 0)
    expect(vis(me, 'sg_rail') == (0, 0) and not [t for (t, r), s in zip(fr['texts'], fr['styles']) if s in ('label_hdr', 'label_row_title')],
           'an empty list has no sections or rail')


def selection_tests(ctx):
    """NetEase song-list selection mode (patch/nepage.c, patch/selmode.c): Select card row, chrome, marks/tint, Select All, cancel/Back and safety."""
    expect = ctx.expect
    SG_TOP, ROW, MARK, MARK_X, SEL_COL = O['SG_TOP'], O['LIST_ROW_H'], O['SG_MARK'], O['SG_MARK_X'], O['SG_SEL_COL']
    TX, END = 56, O['RM_MORE_RIGHT']
    AZ_TITLES = ['1999', 'Abbey Road', 'Aja', 'Bitches Brew']

    def song(i, name):
        return {'id': 6000 + i, 'name': name, 'ar': [{'name': 'Artist'}], 'al': {'name': 'Album', 'picUrl': f'https://p1.music.126.net/sel{i}'}, 'dt': 1000, 'fee': 0}

    def pl(i, name):
        return {'id': i, 'name': name, 'userId': 42, 'subscribed': False, 'specialType': 0, 'trackCount': 3, 'picUrl': f'https://p1.music.126.net/selp{i}'}

    songs = [song(i, f'Song {i}') for i in range(1, 5)]
    pl_rows = [pl(1, 'PL 1'), pl(2, 'PL 2')]
    al_rows = [{'id': 31, 'name': 'Album 1', 'artist': {'name': 'Artist'}, 'picUrl': 'https://p1.music.126.net/sela'}]

    def make_route(cfg):
        base = _page_route(cfg.get('state', {}))

        def ans(req):
            url = req['url']
            if url.endswith('/api/song/enhance/player/url/v1'):
                return _url_answer(_url_ids(req))
            if url.endswith('/api/personalized/playlist'):
                return _body({'code': 200, 'result': cfg.get('personalized', pl_rows)})
            if url.endswith('/api/album/sublist'):
                return _body({'code': 200, 'data': cfg.get('albums', al_rows), 'more': False, 'hasMore': False})
            if url.endswith('/api/v3/discovery/recommend/songs'):
                if cfg.get('daily_fail'):
                    return {'rc': 0, 'code': 500, 'body': b''}
                return _body({'code': 200, 'data': {'dailySongs': cfg.get('daily', songs)}})
            if url.endswith('/api/v6/playlist/detail'):
                ds = cfg.get('detail_songs', songs)
                return _body({'code': 200, 'playlist': {'trackCount': len(ds), 'trackIds': [], 'tracks': ds}})
            if url.endswith('/api/toplist'):
                return _body({'code': 200, 'list': [{'id': 3778678, 'name': 'Sel Chart', 'updateFrequency': '每天更新',
                                                     'coverImgUrl': 'https://p1.music.126.net/hot'}],
                              'artistToplist': {'id': 9, 'name': 'Singers'}})
            if url.endswith('/api/v1/artist/list'):
                return _body({'code': 200, 'more': False, 'artists': [{'id': 3001, 'name': 'Sel Artist',
                                                                     'img1v1Url': 'https://p2.music.126.net/ar1.jpg'}]})
            if '/api/artist/' in url:
                return _body({'code': 200, 'hotSongs': songs})
            if '/api/v1/album/' in url:
                return _body({'code': 200, 'album': {'id': 31}, 'songs': songs})
            if url.endswith('/api/search/get'):
                return _body({'code': 200, 'result': {'songs': songs, 'hasMore': False}})
            if url.endswith('/api/radio/like'):
                form = form_dict(req)
                if str(form.get('trackId', '')) in {str(x) for x in cfg.get('fail_likes', [])}:
                    return {'rc': 0, 'code': 500, 'body': b''}
                return _body({'code': 200})
            if url.endswith('/api/playlist/manipulate/tracks'):
                cfg.setdefault('edit_reqs', []).append(form_dict(req))
                if cfg.get('edit_fail'):
                    return {'rc': 0, 'code': 500, 'body': b''}
                return _body({'code': 200})
            return base(req)
        return ans

    def open_logged(cfg=None, files=None):
        cfg = {} if cfg is None else cfg
        m = page_m([make_route(cfg)], logged=True)
        m.images['unselect'] = (MARK, MARK, struct.pack('<I', 0xff111111) * MARK * MARK)
        m.images['selected'] = (MARK, MARK, struct.pack('<I', 0xff2222ee) * MARK * MARK)
        for k, v in (files or {}).items(): m.fs[k] = v
        assert page_open(m) == 0
        expect(m.call(PSYMS['ne_api_step'], count=200_000_000) == 1, 'the page account request runs')
        page_tick(m); _drain_likes(m)
        return m

    def load(m, want=1):
        r = m.call(PSYMS['ne_api_step'], count=200_000_000)
        if want is not None: expect(r == want, f'the list request returns {want} ({r})')
        page_tick(m)

    def enter(m, l1, row):
        page_tap(m, text_y(m, l1)); page_tap(m, text_y(m, row))

    def open_daily(cfg=None, files=None):
        m = open_logged(cfg, files)
        enter(m, 'Recommendations', 'Daily Recommendations'); load(m)
        return m

    def open_card(m):
        if not vis(m, 'vs_card')[0]: m.click('btn_more')

    def select_enter(m):
        open_card(m); m.click('vs_item6')

    def marks(m, off=0):
        texts, styles, blits, fills = page_paint(m, off)
        return texts, styles, blits, fills

    # 1. the Select entry appears on every supported cloud list, never on Cached Songs/Downloads
    m = open_daily()
    open_card(m)
    expect(vis(m, 'vs_item6') == (1, 1) and vis(m, 'vs_item7') == (0, 0)
           and m.wtext.get(m.widgets['vs_label6']) == 'Select' and vis(m, 'vs_card')[0] == 1,
           'a song list card offers Select only')
    m.click('vs_scrim')

    m = open_logged()
    enter(m, 'Recommendations', 'Recommended Playlists'); load(m); open_card(m)
    expect(vis(m, 'vs_item6') == (0, 0) and vis(m, 'vs_item7') == (0, 0),
           'a playlist list card has no Select or other action row')
    m.click('vs_scrim')
    m = open_logged()
    enter(m, 'My Music', 'Albums'); load(m); open_card(m)
    expect(vis(m, 'vs_item6') == (0, 0) and vis(m, 'vs_item7') == (0, 0), 'an album list card has no Select or album action row')
    m.click('vs_scrim')

    m = open_logged()
    enter(m, 'Recommendations', 'Recommended Playlists'); load(m)
    page_tap(m, text_y(m, 'PL 1')); load(m); open_card(m)
    expect(vis(m, 'vs_item6') == (1, 1) and vis(m, 'vs_item7') == (0, 0),
           'a playlist tracks list offers Select')
    m.click('vs_scrim')
    m = open_logged()
    enter(m, 'My Music', 'Albums'); load(m)
    page_tap(m, text_y(m, 'Album 1')); load(m); open_card(m)
    expect(vis(m, 'vs_item6') == (1, 1) and vis(m, 'vs_item7') == (1, 1)
           and m.wtext.get(m.widgets['vs_label7']) == 'Remove from My Albums',
           'an album tracks list opened from My Albums offers Select and Remove from My Albums')
    m.click('vs_scrim')

    m = open_logged()
    page_tap(m, text_y(m, 'Cached Songs'))
    page_click(m, 'btn_more')
    expect(vis(m, 'rp_card') == (1, 1) and vis(m, 'vs_card') == (0, 0)
           and vis(m, 'vs_item6')[0] == 0 and vis(m, 'vs_item7')[0] == 0,
           'Cached Songs keeps its popup "..." and has no Select entry')
    page_click(m, 'rp_scrim')

    # Recently Played is a cloud list: its popup carries Select
    m = open_logged()
    enter(m, 'My Music', 'Recently Played'); load(m)
    page_click(m, 'btn_more')
    labels = [m.wtext.get(m.widgets[f'rp_label{i}']) for i in range(5)]
    expect(vis(m, 'rp_card') == (1, 1) and 'Select' in labels and labels.index('Select') == 3,
           f'a recently played popup offers Select ({labels})')
    page_click(m, 'rp_item3')
    expect(vis(m, 'ne_bar') == (1, 1) and m.wtext.get(m.widgets['label_title']) == 'Select Items'
           and vis(m, 'ne_pladd') == (1, 0) and vis(m, 'ne_pldel') == (0, 0),
           'the recently played Select row enters selection mode without playlist removal')
    page_click(m, 'btn_return')

    # podcast programs are a non-sortable cloud list: its popup carries Select, no playlist add/remove
    m = open_logged()
    enter(m, 'Podcasts', 'My Subscriptions'); load(m)
    page_tap(m, text_y(m, 'Podcast X')); load(m)
    page_click(m, 'btn_more')
    labels = [m.wtext.get(m.widgets[f'rp_label{i}']) for i in range(5)]
    expect(vis(m, 'rp_card') == (1, 1) and 'Select' in labels and labels.index('Select') == 3,
           f'podcast programs popup offers Select ({labels})')
    page_click(m, 'rp_item3')
    expect(vis(m, 'ne_bar') == (1, 1) and m.wtext.get(m.widgets['label_title']) == 'Select Items'
           and vis(m, 'ne_pladd') == (0, 0) and vis(m, 'ne_pldel') == (0, 0),
           'podcast programs enter selection without playlist add/remove')
    page_click(m, 'btn_return')

    # chart tracks and artist hot songs are cloud song lists with Select in the view-sort card
    m = open_logged()
    page_tap(m, text_y(m, 'Charts')); page_tap(m, text_y(m, 'Official Charts')); load(m)
    page_tap(m, text_y(m, 'Sel Chart')); load(m); open_card(m)
    expect(vis(m, 'vs_item6') == (1, 1), 'chart tracks card offers Select')
    m.click('vs_scrim')
    m = open_logged()
    page_tap(m, text_y(m, 'Artists')); load(m)
    page_tap(m, text_y(m, 'Sel Artist')); page_tap(m, text_y(m, 'Hot Songs')); load(m); open_card(m)
    expect(vis(m, 'vs_item6') == (1, 1), 'artist hot songs card offers Select')
    m.click('vs_scrim')

    # Downloads keeps its popup with no Select entry
    m = open_daily()
    select_enter(m); m.click('btn_selall'); m.click('ne_dl')
    page_click(m, 'btn_return'); page_click(m, 'btn_return')
    off = max(0, m.props.get((m.sv, 'virtual_h'), O['GRID_VIEW_H']) - O['GRID_VIEW_H'])
    page_tap(m, text_y(m, 'Downloads', off=off), off=off)
    page_click(m, 'btn_more')
    labels = [m.wtext.get(m.widgets[f'rp_label{i}']) for i in range(5)]
    expect(vis(m, 'rp_card') == (1, 1) and 'Select' not in labels,
           f'Downloads keeps its popup without Select ({labels})')
    page_click(m, 'rp_scrim')

    # empty, loading and failed song lists do not offer Select
    for label, cfg in (('empty', {'daily': []}), ('failed', {'daily_fail': True})):
        m = open_daily(cfg); open_card(m)
        expect(vis(m, 'vs_item6') == (0, 0), f'a {label} song list hides Select in its card ({cfg})')
        m.click('vs_scrim')
    m = open_logged()
    enter(m, 'Recommendations', 'Daily Recommendations'); open_card(m)
    expect(vis(m, 'vs_item6') == (0, 0), 'a loading song list hides Select in its card')
    m.click('vs_scrim')

    # Search Songs has its own compact Select button; other search categories do not
    m = open_logged()
    m.traps[PSYMS['keyboard_open']] = 'kb'; m.handlers[PSYMS['keyboard_open']] = 'kb_trap'
    m.traps[PSYMS['keyboard_set_categories']] = 'cats'; m.handlers[PSYMS['keyboard_set_categories']] = 'cats_trap'
    m.trap_log = []
    page_tap(m, text_y(m, 'Search'))
    kb = next(t for t in m.trap_log if t[0] == 'kb')
    cats = next(t for t in m.trap_log if t[0] == 'cats')
    m.call(cats[2], a0=2, count=20_000_000)
    m.call(kb[4], a0=m.cstr('q'), count=80_000_000)
    load(m, want=None)
    expect(vis(m, 'btn_more') == (0, 0) and shows(m, 'ne_sfield') and vis(m, 'ne_select') == (1, 1),
           'search Songs shows its Select button in place of the hidden ...')
    page_click(m, 'ne_select')
    expect(vis(m, 'ne_sfield') == (0, 0) and vis(m, 'ne_select') == (0, 0)
           and m.wtext.get(m.widgets['label_title']) == 'Select Items' and shows(m, 'label_title')
           and vis(m, 'ne_bar') == (1, 1),
           'the search Songs Select button enters selection mode and swaps the search field for the title')
    page_click(m, 'btn_return')
    expect(shows(m, 'ne_sfield') and not shows(m, 'label_title') and vis(m, 'ne_select') == (1, 1),
           'leaving selection returns the search field and Select button')

    # 2. entering selection mode: chrome, title, bar and hidden controls
    m = open_daily()
    base_title = m.wtext.get(m.widgets['label_title'])
    t, s, bl, fl = marks(m)
    expect(not [b for b in bl if b[2][2:] == (MARK, MARK)] and all(b[2][0] == 8 for b in bl if b[2][2:] == (40, 40)),
           'outside selection there are no marks and covers sit at x 8')
    select_enter(m)
    expect(vis(m, 'vs_card') == (0, 0) and vis(m, 'btn_more') == (0, 0)
           and vis(m, 'btn_backtoplayer') == (0, 0) and vis(m, 'ne_play') == (0, 0) and vis(m, 'ne_shuffle') == (0, 0),
           f'Select closes the card and hides more/Now Playing/pills ({[vis(m, n) for n in ("btn_more", "btn_backtoplayer", "ne_play")]})')
    expect(vis(m, 'btn_selall') == (1, 1) and vis(m, 'ne_bar') == (1, 1)
           and m.wtext.get(m.widgets['label_title']) == 'Select Items' and shows(m, 'label_title')
           and m.props.get((m.widgets['label_title'], 'w')) == O['SG_SELALL_X'] - 58
           and m.wtext.get(m.widgets['btn_selall']) == 'Select All'
           and m.props.get((m.widgets['btn_return'], 'style:normal:icon')) == 'ah_nav_close'
           and m.props.get((m.widgets['btn_return'], 'style:pressed:icon')) == 'ah_nav_close_down'
           and vis(m, 'btn_return')[1] == 1,
           'selection shows Select All and the bar, the close x, and the title Select Items fitted to Select All')
    expect(all(m.props.get((m.widgets[n], 'enable')) == 0 and m.props.get((m.widgets[n], 'sensitive')) == 0
               for n in ('ne_dl', 'ne_next', 'ne_after', 'ne_pladd'))
           and vis(m, 'ne_pladd') == (1, 0) and vis(m, 'ne_pldel') == (0, 0),
           'the bar buttons start dim and insensitive with nothing selected; Remove is absent outside owned playlists')

    # 3. marks and the shifted row layout; a row tap toggles instead of playing or opening the menu
    t, s, bl, fl = marks(m)
    tmarks = [b for b in bl if b[2][2:] == (MARK, MARK)]
    covers = [b for b in bl if b[2][2:] == (40, 40)]
    titles = [(txt, r) for (txt, r), st in zip(t, s) if st == 'label_row_title']
    expect(len(tmarks) == 4 and all(b[2][0] == MARK_X for b in tmarks)
           and sorted(b[2][1] for b in tmarks) == [SG_TOP + i * ROW + (ROW - MARK) // 2 for i in range(4)]
           and covers and all(b[2][0] == 8 + SEL_COL for b in covers)
           and titles and all(r[0] == TX + SEL_COL and r[2] == END - (TX + SEL_COL) for _, r in titles)
           and not [f for f in fl if f[0] == O['LIST_SEL_FILL']],
           f'select mode paints a 26 px mark at x 8 per row, shifts covers to x 38 and text to x 86, and paints no tint yet ({tmarks[:1]}, {covers[:1]}, {titles[:1]})')
    m.traps[PSYMS['ne_play_start']] = 'play'; m.handlers[PSYMS['ne_play_start']] = 'play_trap'; m.trap_log = []
    page_tap(m, text_y(m, 'Song 2'), x=300)
    expect(m.wtext.get(m.widgets['label_title']) == '1 Selected' and not m.trap_log and vis(m, 'rm_card') == (0, 0),
           'a tap on a row in select mode marks it and neither plays nor opens the menu')
    t, s, bl, fl = marks(m)
    tmarks = {b[2][1]: b[0] for b in bl if b[2][2:] == (MARK, MARK)}
    off_id = tmarks[SG_TOP + (ROW - MARK) // 2]
    sel_id = tmarks[SG_TOP + ROW + (ROW - MARK) // 2]
    expect(sel_id != off_id and any(f[0] == O['LIST_SEL_FILL'] and f[1:] == (0, SG_TOP + ROW, 320, ROW - 1) for f in fl),
           f'a marked row changes its mark and gets the faint selected fill ({sel_id} vs {off_id}, {fl[:3]})')
    page_tap(m, text_y(m, 'Song 2'), x=150)
    expect(m.wtext.get(m.widgets['label_title']) == 'Select Items' and not m.trap_log, 'tapping the marked row again unmarks it')
    page_tap(m, text_y(m, 'Song 1'))
    page_tap(m, text_y(m, 'Song 3'))
    expect(m.wtext.get(m.widgets['label_title']) == '2 Selected', 'two marked rows read 2 Selected')

    # 4. Select All / Deselect All and the bar buttons' enable state
    m.calls = []; m.click('btn_selall')
    expect(m.wtext.get(m.widgets['label_title']) == '4 Selected' and m.wtext.get(m.widgets['btn_selall']) == 'Deselect All'
           and all(m.props.get((m.widgets[n], 'enable')) == 1 and m.props.get((m.widgets[n], 'sensitive')) == 1
                   for n in ('ne_dl', 'ne_next', 'ne_after', 'ne_pladd')),
           'Select All marks every row, reads Deselect All, and lights Download, Play Next, Play After and Add to Playlist')
    t, s, bl, fl = marks(m)
    expect(sum(f[0] == O['LIST_SEL_FILL'] for f in fl) == 4, 'all four rows paint the selected fill')
    m.click('btn_selall')
    expect(m.wtext.get(m.widgets['label_title']) == 'Select Items' and m.wtext.get(m.widgets['btn_selall']) == 'Select All'
           and all(m.props.get((m.widgets[n], 'sensitive')) == 0 for n in ('ne_dl', 'ne_next', 'ne_after', 'ne_pladd')),
           'Deselect All clears every mark, reads Select All and dims the bar again')

    # 5. Back/cancel exits and restores chrome, title width and row layout
    m.click('btn_selall')
    expect(m.wtext.get(m.widgets['label_title']) == '4 Selected', 'all marked before cancel')
    m.calls = []; m.click('btn_return')
    expect(not ('navigator_back',) in m.calls and vis(m, 'btn_selall') == (0, 0) and vis(m, 'ne_bar') == (0, 0)
           and vis(m, 'btn_more') == (1, 1) and vis(m, 'btn_backtoplayer') == (1, 1)
           and vis(m, 'ne_play') == (1, 1) and vis(m, 'ne_shuffle') == (1, 1)
           and m.props.get((m.widgets['btn_return'], 'style:normal:icon')) == 'ah_nav_back'
           and m.wtext.get(m.widgets['label_title']) == base_title
           and m.props.get((m.widgets['label_title'], 'w')) == O['NAV_VIEW_X'] - 58,
           f'cancel stays on the list, restores the navbar controls, the back icon, the page title and its 156 px width (calls={m.calls[:4]}, vis={[vis(m, n) for n in ("btn_selall", "ne_bar", "btn_more", "btn_backtoplayer", "ne_play", "ne_shuffle")]}, icon={m.props.get((m.widgets["btn_return"], "style:normal:icon"))}, title={m.wtext.get(m.widgets["label_title"])!r}, w={m.props.get((m.widgets["label_title"], "w"))})')
    t, s, bl, fl = marks(m)
    expect(not [b for b in bl if b[2][2:] == (MARK, MARK)] and all(b[2][0] == 8 for b in bl if b[2][2:] == (40, 40))
           and all(r[0] == TX for (txt, r), st in zip(t, s) if st == 'label_row_title')
           and not [f for f in fl if f[0] == O['LIST_SEL_FILL']],
           'leaving select mode removes marks/tint and restores cover/text positions')
    # entering again starts with nothing marked; Back leaves the list after cancel
    select_enter(m)
    expect(m.wtext.get(m.widgets['label_title']) == 'Select Items', 'select mode starts with nothing marked')
    m.click('btn_return')
    m.click('btn_return')
    expect('Daily Recommendations' in paint_text(m) and 'Song 1' not in paint_text(m), 'a second Back leaves the list')

    # 6. A-Z headers/groups are not markable; a song row under them still toggles
    m = open_daily({'daily': [song(i, AZ_TITLES[i - 1]) for i in range(1, 5)]})
    open_card(m); m.click('vs_item1')   # Title order
    base_title = m.wtext.get(m.widgets['label_title'])
    select_enter(m)
    hdr = [r for (txt, r), st in zip(*marks(m)[:2]) if st == 'label_hdr']
    expect(hdr and vis(m, 'sg_rail') == (1, 1), 'selection keeps the A-Z sections and rail')
    page_tap(m, hdr[0][1] + hdr[0][3] // 2)
    expect(m.wtext.get(m.widgets['label_title']) == 'Select Items', 'a tap on a section header does not mark or play')
    page_tap(m, text_y(m, 'Bitches Brew'))
    expect(m.wtext.get(m.widgets['label_title']) == '1 Selected', 'a song row under a header still toggles a mark')
    m.click('btn_return')
    expect(vis(m, 'sg_rail') == (1, 1) and m.wtext.get(m.widgets['label_title']) == base_title,
           f'exiting select mode keeps the list view and rail ({vis(m, "sg_rail")}, {m.wtext.get(m.widgets["label_title"])!r})')

    # 7. paging is paused while selecting (no extra list request near the bottom)
    m = open_daily()
    select_enter(m)
    m.props[(m.sv, 'yoffset')] = 9999; scroll_to(m, 9999)
    m.calls = []; page_tick(m)
    expect(m.call(PSYMS['ne_api_step'], count=200_000_000) == 0, 'scrolling in select mode queues no page request')
    m.click('btn_return')

    # 8. leaving the page while selecting is safe, and an auth reset exits the mode
    m = open_daily()
    select_enter(m)
    page_tap(m, text_y(m, 'Song 1'))
    d = m.bound[(m.window, O['EVT_DESTROY'])]
    m.call(d[0], a0=d[1], a1=0, count=10_000_000)
    expect(m.call(PSYMS['nemusic_active'], count=200_000) == 0, 'destroying the page in select mode cleans up')
    m.site = ApiSite(m, [make_route({})]); m.curl_site = m.site
    expect(page_open(m) == 0 and m.call(PSYMS['ne_api_step'], count=200_000_000) == 1, 'the page opens again after a selection destroy')
    page_tick(m); _drain_likes(m)
    expect(vis(m, 'btn_more') == (1, 1) and vis(m, 'btn_return')[1] == 1, 'the reopened root is out of select mode')

    ma = open_daily()
    select_enter(ma)
    g = ma.call(PSYMS['ne_auth_gen'], count=100000) + 1
    ma.fs[NE_IMPORT] = b'Cookie: MUSIC_U=sel-reset; __csrf=ic\r\n'
    ma.call(PSYMS['ne_api_import'], a0=g, count=2_000_000)
    ma.call(PSYMS['ne_api_step'], count=200_000_000)
    page_tick(ma); page_tick(ma)
    expect(vis(ma, 'btn_selall') == (0, 0) and vis(ma, 'ne_bar') == (0, 0)
           and ma.props.get((ma.widgets['btn_return'], 'style:normal:icon')) == 'ah_nav_back'
           and vis(ma, 'btn_backtoplayer')[0] == 1,
           'an auth reset leaves select mode and restores the normal chrome')

    # 9. batch Download queues marked rows in display order, reuses toasts/duplicates and exits mode
    PLAIN = {'/mnt/data/m1plus/appearance-index-rail': b'0\n', '/mnt/data/m1plus/appearance-headers': b'0\n'}
    dl_songs = [song(1, 'Delta'), song(2, 'Alpha'), song(3, 'Charlie'), song(4, 'Bravo')]
    m = open_daily({'daily': dl_songs}, PLAIN)
    open_card(m); m.click('vs_item1')   # Title A-Z: Alpha, Bravo, Charlie, Delta (raw ids 6002, 6004, 6003, 6001)
    select_enter(m)
    page_tap(m, text_y(m, 'Alpha')); page_tap(m, text_y(m, 'Delta'))
    expect(m.wtext.get(m.widgets['label_title']) == '2 Selected', 'two rows marked for Download')
    m.calls = []
    m.click('ne_dl'); dl_toasts = toasts(m)
    out = m.alloc(ROWS_SIZE); m.u.mem_write(out, bytes(ROWS_SIZE))
    n = _s32(m.call(PSYMS['ne_dl_rows'], a0=out, count=10_000_000))
    got = [_row(m, m.word(out) + i * ROW_SIZE) for i in range(n)]
    m.call(PSYMS['ne_rows_free'], a0=out, count=1_000_000)
    expect(n == 2 and [r['id'] for r in got] == ['6002', '6001'] and 'Downloading 2 songs' in dl_toasts
           and vis(m, 'ne_bar') == (0, 0) and vis(m, 'btn_selall') == (0, 0),
           f'Download queues the marked rows in display order, toasts and exits select mode ({[r["id"] for r in got]}, {dl_toasts})')
    # a second Download of the same queued rows reuses ne_dl_add and toasts Already downloaded
    select_enter(m)
    page_tap(m, text_y(m, 'Alpha')); page_tap(m, text_y(m, 'Delta'))
    m.calls = []
    m.click('ne_dl'); dup_toasts = toasts(m)
    expect(m.call(PSYMS['ne_dl_count'], count=1_000_000) == 2 and 'Already downloaded' in dup_toasts
           and vis(m, 'btn_selall') == (0, 0),
           f'a duplicate batch adds nothing, reuses the existing toast and exits ({dup_toasts})')

    # 10. batch Download skips TRIAL rows and says how many were skipped
    trial = song(2, 'Trial Song'); trial['freeTrialInfo'] = {'start': 0, 'end': 30}
    norm = song(1, 'Free Song')
    m = open_daily({'daily': [trial, norm]})
    select_enter(m); m.click('btn_selall'); m.calls = []
    m.click('ne_dl'); tt = toasts(m)
    out = m.alloc(ROWS_SIZE); m.u.mem_write(out, bytes(ROWS_SIZE))
    n = _s32(m.call(PSYMS['ne_dl_rows'], a0=out, count=10_000_000))
    got = [_row(m, m.word(out) + i * ROW_SIZE) for i in range(n)]
    m.call(PSYMS['ne_rows_free'], a0=out, count=1_000_000)
    expect(n == 1 and [r['id'] for r in got] == ['6001'] and 'Downloading 1 song' in tt and 'Skipped 1 song' in tt
           and vis(m, 'ne_bar') == (0, 0),
           f'select-all Download skips the trial row and toasts the skip count ({[r["id"] for r in got]}, {tt})')
    select_enter(m); page_tap(m, text_y(m, 'Trial Song')); m.calls = []
    m.click('ne_dl'); tt = toasts(m)
    expect(m.call(PSYMS['ne_dl_count'], count=1_000_000) == 1 and 'Skipped 1 song' in tt and vis(m, 'ne_bar') == (0, 0),
           f'a trial-only selection queues nothing, skips it and exits ({tt})')

    # 11. batch Play Next / Play After pass the marked rows in display order to the queue API
    m = open_daily({'daily': dl_songs}, PLAIN)
    open_card(m); m.click('vs_item1')   # Title A-Z: Alpha(6002), Bravo(6004), Charlie(6003), Delta(6001)
    select_enter(m)
    page_tap(m, text_y(m, 'Alpha')); page_tap(m, text_y(m, 'Charlie'))
    expect(m.wtext.get(m.widgets['label_title']) == '2 Selected', 'two marked rows before Play Next')
    m.traps[PSYMS['ne_play_start']] = 'play'; m.handlers[PSYMS['ne_play_start']] = 'play_trap'; m.trap_log = []
    m.click('ne_next')
    q = next(t for t in m.trap_log if t[0] == 'play')
    ids = [_row(m, q[1] + i * ROW_SIZE)['id'] for i in range(q[2])]
    expect(ids == ['6002', '6003'] and vis(m, 'ne_bar') == (0, 0),
           f'Play Next starts the marked rows in display order when nothing is playing ({ids})')
    select_enter(m)
    page_tap(m, text_y(m, 'Bravo')); page_tap(m, text_y(m, 'Delta'))
    m.trap_log = []
    m.click('ne_after')
    q = next(t for t in m.trap_log if t[0] == 'play')
    ids = [_row(m, q[1] + i * ROW_SIZE)['id'] for i in range(q[2])]
    expect(ids == ['6004', '6001'] and vis(m, 'ne_bar') == (0, 0),
           f'Play After starts the marked rows in display order when nothing is playing ({ids})')

    # 12. Add to Playlist: pick a created playlist, then POST /api/playlist/manipulate/tracks op=add
    cfg = {}
    m = open_daily(cfg)
    src_title = m.wtext.get(m.widgets['label_title'])
    select_enter(m)
    page_tap(m, text_y(m, 'Song 1')); page_tap(m, text_y(m, 'Song 3'))
    m.click('ne_pladd')
    expect(vis(m, 'ne_bar') == (0, 0) and m.wtext.get(m.widgets['label_title']) == 'Add to Playlist'
           and m.props.get((m.widgets['btn_backtoplayer'], 'style:normal:icon')) == 'ah_nav_np'
           and m.props.get((m.widgets['btn_backtoplayer'], 'style:pressed:icon')) == 'ah_nav_np_down',
           'Add to Playlist leaves selection mode, opens the target picker and uses the standalone Now Playing disc')
    load(m)
    texts = paint_text(m)
    expect('Created 2' in texts and 'Liked' not in texts and 'Fav' not in texts and vis(m, 'btn_more') == (0, 0),
           f'the target picker lists owned playlists but not Favorites or subscribed playlists, with no sort card ({texts})')
    expect(not any('kind=10;' in _list_cache_info(m, p)['key'] for p in _list_files(m)),
           'the picker fetch does not write a created-playlists cache file')
    page_tap(m, text_y(m, 'Created 2'))
    expect(m.wtext.get(m.widgets['label_title']) == src_title
           and m.props.get((m.widgets['btn_backtoplayer'], 'style:normal:icon')) == 'ah_nav_play',
           'choosing a target returns to the source song list with the capsule Now Playing icon')
    expect(m.call(PSYMS['ne_api_step'], count=200_000_000) == 1, 'the playlist edit request runs')
    page_tick(m); tt = toasts(m)
    req = cfg.get('edit_reqs', [{}])[-1]
    expect(req.get('op') == 'add' and req.get('pid') == '1' and req.get('imme') == 'true'
           and json.loads(req.get('trackIds', 'null')) == ['6001', '6003'] and 'Added to Playlist' in tt,
           f'Add to Playlist POSTs op=add, pid and the selected ids, then toasts ({req}, {tt})')

    # 13. Remove from Playlist: owned created playlist only; API op=del; refreshes the page
    cfg = {}
    m = open_logged(cfg)
    enter(m, 'My Music', 'Created Playlists'); load(m)
    expect('Created 2' in paint_text(m), 'Created Playlists lists the owned playlist')
    created_file = next(p for p in _list_files(m) if 'kind=10;' in _list_cache_info(m, p)['key'])
    page_tap(m, text_y(m, 'Created 2'), x=200); load(m)
    select_enter(m)
    page_tap(m, text_y(m, 'Song 1')); page_tap(m, text_y(m, 'Song 2'))
    expect(vis(m, 'ne_pldel') == (1, 1) and m.props.get((m.widgets['ne_pldel'], 'sensitive')) == 1,
           'an owned playlist shows an active Remove from Playlist bar button')
    m.click('ne_pldel')
    expect(vis(m, 'ne_bar') == (0, 0) and m.call(PSYMS['ne_api_step'], count=200_000_000) == 1,
           'Remove from Playlist exits selection and queues the edit request')
    page_tick(m); tt = toasts(m)
    req = cfg.get('edit_reqs', [{}])[-1]
    expect(req.get('op') == 'del' and req.get('pid') == '1'
           and json.loads(req.get('trackIds', 'null')) == ['6001', '6002'] and 'Removed from Playlist' in tt,
           f'Remove from Playlist POSTs op=del, pid and the selected ids, then toasts ({req}, {tt})')
    expect(created_file not in m.fs, 'a successful edit drops the cached playlist list whose track count changed')

    # a public playlist has no Remove button; Favorites removal deletes via the liked playlist id and clears liked state
    m = open_logged()
    enter(m, 'Recommendations', 'Recommended Playlists'); load(m)
    page_tap(m, text_y(m, 'PL 1')); load(m); select_enter(m)
    expect(vis(m, 'ne_pldel') == (0, 0), 'a non-owned playlist hides Remove from Playlist')
    page_click(m, 'btn_return'); page_click(m, 'btn_return')

    # Favorites removal posts op=del for the liked playlist and forgets the local liked state
    cfg = {'state': {'likes': ['6001', '6002']}, 'detail_songs': [songs[0], songs[1]]}
    m = open_logged(cfg)
    enter(m, 'My Music', 'Favorites')
    load(m); load(m)
    texts = paint_text(m)
    expect('Song 1' in texts and 'Song 2' in texts and 'Song 3' not in texts,
           f'Favorites lists only the liked songs ({texts})')
    select_enter(m)
    page_tap(m, text_y(m, 'Song 1')); page_tap(m, text_y(m, 'Song 2'))
    m.click('ne_pldel')
    expect(m.call(PSYMS['ne_api_step'], count=200_000_000) == 1, 'Favorites removal queues its playlist edit')
    page_tick(m); tt = toasts(m)
    req = cfg.get('edit_reqs', [{}])[-1]
    expect(req.get('op') == 'del' and req.get('pid') == '9'
           and json.loads(req.get('trackIds', 'null')) == ['6001', '6002'] and 'Removed from Playlist' in tt,
           f'Favorites removal POSTs op=del for the liked playlist ({req}, {tt})')
    expect(m.call(PSYMS['ne_api_step'], count=200_000_000) == 1, 'Favorites reloads after removal')
    page_tick(m)
    texts = paint_text(m)
    expect('Song 1' not in texts and 'Song 2' not in texts,
           f'removing from Favorites clears the local liked state and prunes the rows ({texts})')

    # 14. a failed playlist edit toasts Try Again and restores the source selection marks
    cfg = {'edit_fail': True}
    m = open_daily(cfg)
    select_enter(m); page_tap(m, text_y(m, 'Song 1'))
    m.click('ne_pladd'); load(m); page_tap(m, text_y(m, 'Created 2'))
    expect(m.call(PSYMS['ne_api_step'], count=200_000_000) == 1, 'the failing edit runs')
    page_tick(m)
    expect('Try Again' in toasts(m) and vis(m, 'ne_bar') == (1, 1)
           and m.wtext.get(m.widgets['label_title']) == '1 Selected'
           and m.props.get((m.widgets['ne_pladd'], 'sensitive')) == 1
           and m.props.get((m.widgets['btn_return'], 'style:normal:icon')) == 'ah_nav_close',
           f'a failed playlist edit toasts Try Again and restores the marked rows ({toasts(m)})')

    # a failed Remove on an owned playlist also restores selection; retrying from the same page works
    cfg = {'edit_fail': True}
    m = open_logged(cfg)
    enter(m, 'My Music', 'Created Playlists'); load(m)
    page_tap(m, text_y(m, 'Created 2'), x=200); load(m); select_enter(m)
    page_tap(m, text_y(m, 'Song 2'))
    m.click('ne_pldel')
    expect(m.call(PSYMS['ne_api_step'], count=200_000_000) == 1, 'the failing remove runs')
    page_tick(m)
    expect('Try Again' in toasts(m) and vis(m, 'ne_bar') == (1, 1)
           and m.wtext.get(m.widgets['label_title']) == '1 Selected'
           and m.props.get((m.widgets['ne_pldel'], 'sensitive')) == 1,
           f'a failed Remove from Playlist restores the marked row ({toasts(m)})')

    # 15. the picker reuses the created-playlists cache read-only; successful edits drop playlist list caches
    cfg = {}
    m = open_logged(cfg)
    enter(m, 'My Music', 'Created Playlists'); load(m)
    created_file = next(p for p in _list_files(m) if 'kind=10;' in _list_cache_info(m, p)['key'])
    saved = bytes(m.fs[created_file])
    expect(b'Created 2' in saved and b'Liked' in saved, 'Created Playlists caches the owned and liked rows')
    page_click(m, 'btn_return'); page_click(m, 'btn_return')
    page_tap(m, text_y(m, 'Recommendations')); page_tap(m, text_y(m, 'Recommended Playlists')); load(m)
    rec_file = next(p for p in _list_files(m) if 'kind=2;' in _list_cache_info(m, p)['key'])
    page_click(m, 'btn_return')
    page_tap(m, text_y(m, 'Daily Recommendations')); load(m)
    select_enter(m); page_tap(m, text_y(m, 'Song 1'))
    m.calls = []
    m.click('ne_pladd')
    expect(vis(m, 'ne_bar') == (0, 0) and m.wtext.get(m.widgets['label_title']) == 'Add to Playlist'
           and m.props.get((m.widgets['btn_backtoplayer'], 'style:normal:icon')) == 'ah_nav_np'
           and m.call(PSYMS['ne_api_step'], count=200_000_000) == 0,
           'the picker opens from the created-playlists cache without a request and uses the standalone Now Playing disc')
    texts = paint_text(m)
    expect('Created 2' in texts and 'Liked' not in texts and 'Fav' not in texts,
           f'the cached picker still filters out liked and subscribed playlists ({texts})')
    expect(m.fs[created_file] == saved, 'the picker filters its view without rewriting the created-playlists cache')
    page_click(m, 'btn_return')
    expect(vis(m, 'btn_more') == (1, 1)
           and m.props.get((m.widgets['btn_backtoplayer'], 'style:normal:icon')) == 'ah_nav_play',
           'leaving the picker restores the capsule and its Now Playing icon')
    select_enter(m); page_tap(m, text_y(m, 'Song 1')); m.click('ne_pladd')
    expect(m.call(PSYMS['ne_api_step'], count=200_000_000) == 0, 'the picker reopens from cache without a request')
    page_tap(m, text_y(m, 'Created 2'))
    expect(m.call(PSYMS['ne_api_step'], count=200_000_000) == 1, 'the add request runs')
    page_tick(m)
    expect(created_file not in m.fs and rec_file not in m.fs,
           'a successful edit invalidates the Created and Recommended playlist list caches')


def upnext_tests(ctx):
    """Play Next / Play After queue insertion: idle start, cached rows into local/NetEase queues, queue-only sessions, refusals, limits and likes."""
    expect = ctx.expect
    ADDED, STARTED = 1, 2
    STREAM, FOLDER = -2, -3
    FULL, MEMORY, DLNA = -6, -7, -8
    NOWIFI, AUTH = -9, -12
    FAILED = -14
    PENDING, BUSY, OFF = 3, 4, 5

    def cache_rows(m, ids):
        entries = []
        for sid in ids:
            sid = str(sid)
            _cache_file(m, sid, 'flac', b'fLaC' + bytes([int(sid) & 0xff]) * 24)
            entries.append({'id': sid, 'title': f'Cached {sid}', 'sub': f'Artist {sid}', 'album': f'Album {sid}',
                            'art': f'https://p1.music.126.net/{sid}.jpg', 'size': 1000 + int(sid), 'type': 'flac'})
        _cache_index(m, entries, next_seq=100)

    def local_q(m, n=3, pos=1):
        recs = [m.record(path=f'/mnt/mmc/q/{i}.flac', title=f'Local {i}', name=f'{i}.flac', rid=10 + i) for i in range(n)]
        m.play(recs, pos); m.play_status = 2
        return recs

    def qlist(m):
        return m.deques.get(m.word(pod.DATA['PLAY_QUEUE'][0]), [])

    def qpaths(m):
        return [m.read_cstr(m.word(r + O['REC_PATH'])) for r in qlist(m)]

    def add(m, rows, n=1, after=0):
        return _s32(m.call(PSYMS['ne_queue_add'], a0=rows, a1=n, a2=after, count=120_000_000))

    def refusal(m):
        return _s32(m.call(PSYMS['ne_queue_refusal'], count=5_000_000))

    # 1. no active queue: starts through ne_play_start, uses the cached path and toasts nothing
    m = play_m([], cls=QueueMachine)
    m.calls = []
    expect(refusal(m) == 0 and m.call(PSYMS['ne_play_timer_active'], count=1_000_000) == 0, 'empty player: refusal 0, timer off')
    cache_rows(m, [1001])
    rows = _rows_buf(m, _specs([1001], title='Row Title', sub='Row Artist', album='Row Album'))
    m.calls = []
    r = add(m, rows)
    expect(r == STARTED and m.played is not None and len(m.played[0]) == 1 and toasts(m) == []
           and m.read_cstr(m.word(m.played[0][0] + O['REC_PATH'])) == f'{NE_AUDIO_DIR}/1001.flac',
           f'idle Play Next starts the cached row through ne_play_start, silent ({r}, {toasts(m)})')
    expect(m.call(PSYMS['ne_rec_ours'], a0=m.played[0][0], count=1_000_000) == 1
           and m.read_cstr(m.word(m.played[0][0] + O['REC_NAME'])) == 'Row Title.flac'
           and m.read_cstr(m.word(m.played[0][0] + O['REC_TITLE'])) == 'Row Title'
           and m.read_cstr(m.word(m.played[0][0] + O['REC_ARTIST'])) == 'Row Artist'
           and m.read_cstr(m.word(m.played[0][0] + O['REC_ALBUM'])) == 'Row Album'
           and m.word(m.played[0][0] + O['REC_TYPE']) == 8 and m.word(m.played[0][0] + O['REC_CLASS']) == 0,
           'idle start record carries real metadata, type 8 and class 0')

    # 2. active local queue at the middle: cached rows go after pos+1 or the tail, keep order and build queue-only slots
    m = play_m([], cls=QueueMachine)
    cache_rows(m, [1001, 1002, 1003])
    loc = local_q(m, 3, 1)
    rows = _rows_buf(m, _specs([1001, 1002], title='NE Song', sub='NE Artist', album='NE Album'))
    m.calls = []
    r = add(m, rows, n=2, after=0)
    q = qlist(m)
    expect(r == ADDED and m.played is None and not [c for c in m.calls if c[0] in ('navigator_to_with_context', 'start_player')],
           f'active local queue Play Next inserts without starting Now Playing ({r}, {m.played})')
    expect(qpaths(m) == ['/mnt/mmc/q/0.flac', '/mnt/mmc/q/1.flac', f'{NE_AUDIO_DIR}/1001.flac', f'{NE_AUDIO_DIR}/1002.flac',
                         '/mnt/mmc/q/2.flac'],
           f'Play Next places the rows at pos+1 in order and leaves the local rows ({qpaths(m)})')
    n0, n1 = q[2], q[3]
    expect(m.call(PSYMS['ne_rec_ours'], a0=n0, count=1_000_000) == 1 and m.call(PSYMS['ne_rec_ours'], a0=n1, count=1_000_000) == 1
           and m.call(PSYMS['ne_rec_ours'], a0=loc[0], count=1_000_000) == 0
           and m.word(n0) != m.word(n1) and abs(m.word(n0) - m.word(n1)) == 1 and 0x60000000 <= m.word(n0) < 0x68000000,
           f'inserted rows get distinct contiguous NetEase REC_IDs and are owned ({m.word(n0)}, {m.word(n1)})')
    expect(m.read_cstr(m.word(n0 + O['REC_NAME'])) == 'NE Song.flac'
           and m.read_cstr(m.word(n0 + O['REC_TITLE'])) == 'NE Song'
           and m.read_cstr(m.word(n0 + O['REC_ARTIST'])) == 'NE Artist'
           and m.read_cstr(m.word(n0 + O['REC_ALBUM'])) == 'NE Album'
           and m.read_cstr(m.word(n0 + O['REC_PATH'])) == f'{NE_AUDIO_DIR}/1001.flac'
           and m.word(n0 + O['REC_TYPE']) == 8 and m.word(n0 + O['REC_CLASS']) == 0
           and all(m.word(n0 + off) for off in range(4, 0x30, 4)),
           'inserted cached record carries the row metadata, cache path, type 8, class 0 and non-NULL string fields')
    expect(_s32(m.call(PSYMS['ne_rec_song_id'], a0=n0, a1=(p := m.alloc(32)), a2=32, count=1_000_000)) == 1
           and m.read_cstr(p) == '1001' and _s32(m.call(PSYMS['ne_rec_size'], a0=n0, count=1_000_000)) == 2001,
           'inserted slot keeps the song id and cached size for the shared UI')
    lvl = m.alloc(16)
    expect(m.call(PSYMS['ne_rec_level'], a0=n0, a1=lvl, a2=16, count=1_000_000) == 1 and m.read_cstr(lvl) == 'lossless',
           'inserted slot keeps the cached quality level')

    # Play After appends at the tail; the session stays queue-only and contiguous
    rows2 = _rows_buf(m, _specs([1003], title='Tail Song'))
    r = add(m, rows2, after=1)
    q = qlist(m)
    expect(r == ADDED and qpaths(m)[-1] == f'{NE_AUDIO_DIR}/1003.flac' and len(q) == 6
           and m.call(PSYMS['ne_rec_ours'], a0=q[-1], count=1_000_000) == 1
           and m.word(q[-1]) == m.word(n1) + 1,
           f'Play After appends to the tail and the appended slot keeps the contiguous REC_ID base ({qpaths(m)})')
    expect(m.call(PSYMS['ne_play_timer_active'], count=1_000_000) == 1, 'queue-only session arms the existing session timer')

    # when all inserted rows leave the queue the queue-only session cleans up
    m.play([loc[0]], 0)
    m.calls = []
    m.call(PSYMS['ne_play_step'], a0=1000, count=80_000_000)
    removed = any(c[0] == 'timer_remove' for c in m.calls)
    expect(m.call(PSYMS['ne_rec_ours'], a0=n0, count=1_000_000) == 0
           and m.call(PSYMS['ne_play_timer_active'], count=1_000_000) == 0 and removed,
           'a queue-only session ends when its inserted rows leave the queue')

    # 3. active NetEase session: append slots after the existing ones and keep the session/timer alive
    ms = play_m([_url_answer(['1000', '1001'])], cls=QueueMachine)
    rs = _rows_buf(ms, _specs([1000, 1001]))
    cache_rows(ms, [1002, 1003])
    expect(_s32(ms.call(PSYMS['ne_play_start'], a0=rs, a1=2, a2=0, a3=0, count=20_000_000)) == 0 and _prep_run(ms, 1000),
           'NetEase session prepares for queue insertion')
    old = ms.played[0]
    ms.play(old, 0); ms.play_status = 2
    ms.calls = []
    r = add(ms, _rows_buf(ms, _specs([1002, 1003])), n=2, after=1)
    q = qlist(ms)
    expect(r == ADDED and qpaths(ms)[-2:] == [f'{NE_AUDIO_DIR}/1002.flac', f'{NE_AUDIO_DIR}/1003.flac']
           and ms.word(q[-2]) - ms.word(old[0]) == 2 and ms.word(q[-1]) - ms.word(old[0]) == 3
           and ms.call(PSYMS['ne_rec_ours'], a0=old[0], count=1_000_000) == 1
           and ms.call(PSYMS['ne_rec_ours'], a0=q[-1], count=1_000_000) == 1
           and not [c for c in ms.calls if c[0] in ('navigator_to_with_context', 'start_player')],
           f'an active NetEase session appends slots with contiguous REC_IDs and no new start ({qpaths(ms)})')
    ms.call(PSYMS['ne_play_step'], a0=1000, count=80_000_000)
    expect(ms.call(PSYMS['ne_rec_ours'], a0=q[-1], count=1_000_000) == 1
           and ms.call(PSYMS['ne_play_timer_active'], count=1_000_000) == 1,
           'appended NetEase slots survive the session step and remain owned')

    # 4. likes loaded for the account initialise inserted slots
    ml = play_m([_body({'code': 200, 'ids': [1001]})], jar='MUSIC_U=token; __csrf=csrf', cls=QueueMachine)
    ml.call(PSYMS['ne_likes_need'], a0=ml.cstr('42'), count=5_000_000)
    expect(ml.call(PSYMS['ne_api_step'], count=100_000_000) == 1, 'likes fetch runs before queue insertion')
    ml.call(PSYMS['ne_play_step'], a0=1000, count=80_000_000)
    local_q(ml, 2, 0)
    cache_rows(ml, [1001, 1002])
    add(ml, _rows_buf(ml, _specs([1001, 1002])), n=2, after=1)
    q = qlist(ml)
    expect(ml.call(PSYMS['ne_rec_liked'], a0=q[-2], count=1_000_000) == 1
           and ml.call(PSYMS['ne_rec_liked'], a0=q[-1], count=1_000_000) == 0,
           'inserted slots initialise liked from the account liked set')

    # 5. refused states leave the queue and session untouched
    def refused(label, prep, want):
        m = play_m([], cls=QueueMachine)
        cache_rows(m, [1001])
        local_q(m, 3, 1)
        rows = _rows_buf(m, _specs([1001]))
        prep(m)
        before = list(qlist(m)); before_paths = list(qpaths(m)); m.calls = []
        rr = refusal(m); ra = add(m, rows)
        expect(rr == want and ra == want and qlist(m) == before and qpaths(m) == before_paths
               and not [c for c in m.calls if c[0] == '_deque_push_back'],
               f'{label}: refusal {want} leaves queue unchanged and inserts nothing ({rr}, {ra})')
    refused('Radio', lambda m: setattr(m, 'radio', 1), STREAM)
    refused('stream play type', lambda m: setattr(m, 'ptype', 2), STREAM)
    refused('stream drawer play type', lambda m: setattr(m, 'ptype', 0xf0), STREAM)
    refused('folder play type', lambda m: setattr(m, 'ptype', 1), FOLDER)
    refused('DLNA', lambda m: m.setword(pod.DATA['DMR_SERVERFLAG'][0], 1), DLNA)
    refused('kill switch', lambda m: m.present.add('/mnt/mmc/m1plus-off'), OFF)

    # 6. queue/session limits and memory failure: no partial rows
    m = play_m([], cls=QueueMachine)
    cache_rows(m, [1001])
    one = m.record(path='/mnt/mmc/q/0.flac', title='Local', name='0.flac', rid=10)
    m.play([one] * 1000, 5); m.play_status = 2
    before = list(qlist(m)); m.calls = []
    r = add(m, _rows_buf(m, _specs([1001])), after=0)
    expect(r == FULL and qlist(m) == before and not [c for c in m.calls if c[0] == '_deque_push_back'],
           f'a queue already at the 1000-row scan window refuses with Queue is full ({r})')

    m = play_m([], cls=QueueMachine)
    cache_rows(m, [1001])
    local_q(m, 3, 1)
    m.calloc_fail = True
    before = list(qlist(m)); m.calls = []
    r = add(m, _rows_buf(m, _specs([1001])), after=0)
    m.calloc_fail = False
    expect(r == MEMORY and qlist(m) == before and not [c for c in m.calls if c[0] == '_deque_push_back'],
           f'a failed slot allocation returns Not enough memory with no partial insert ({r})')

    m = play_m([_url_answer(['3001'])], cls=QueueMachine)
    local_q(m, 3, 1)
    cache_rows(m, [1001])
    rstart = _s32(m.call(PSYMS['ne_play_start'], a0=_rows_buf(m, _specs([3001])), a1=1, a2=0, a3=0, count=20_000_000))
    before = list(qlist(m))
    r = add(m, _rows_buf(m, _specs([1001])), after=0)
    expect(rstart == 0 and r == BUSY and qlist(m) == before,
           f'a pending NetEase start makes queue insertion busy without changing the queue ({rstart}, {r})')

    m = play_m([], cls=QueueMachine)
    local_q(m, 3, 1)
    cache_rows(m, [1001])
    many = _rows_buf(m, _specs([1001] * 501))
    before = list(qlist(m)); m.calls = []
    r = add(m, many, n=501, after=0)
    expect(r == FULL and qlist(m) == before and not [c for c in m.calls if c[0] == '_deque_push_back'],
           f'more rows than the 500-slot NetEase session limit are refused without partial rows ({r})')

    # ------------------------------------------------------------------ Task 2: uncached URL resolution and pending lifecycle
    def take(m):
        af = m.alloc(4); m.setword(af, 0xdeadbeef)
        r = _s32(m.call(PSYMS['ne_queue_take_result'], a0=af, count=2_000_000))
        return r, m.word(af)

    def run_job(m, now=1000):
        ok = m.call(PSYMS['ne_api_step'], count=200_000_000) == 1
        m.call(PSYMS['ne_play_step'], a0=now, count=120_000_000)
        return ok

    m = play_m([_url_answer(['5001'])], cls=QueueMachine)
    local_q(m, 3, 1)
    m.site.reqs.clear(); m.thread = None; m.calls = []
    before = qpaths(m)
    rows = _rows_buf(m, _specs([5001], title='Remote One', sub='Remote Artist', album='Remote Album'))
    r = add(m, rows, after=0)
    expect(r == PENDING and qpaths(m) == before and m.thread is not None and not m.site.reqs and take(m) == (0, 0),
           f'an uncached row queues one URL request and returns pending ({r}, {m.thread}, {m.site.reqs})')
    r2 = add(m, _rows_buf(m, _specs([5002])), after=0)
    expect(r2 == BUSY and qpaths(m) == before and not m.site.reqs, f'a second add while pending is busy and sends nothing ({r2})')
    expect(m.call(PSYMS['ne_api_step'], count=200_000_000) == 1 and len(m.site.reqs) == 1
           and _url_ids(m.site.reqs[0]) == ['5001'] and form_dict(m.site.reqs[0]).get('level') == 'lossless'
           and qpaths(m) == before and take(m) == (0, 0),
           f'the pending request uses current quality for only the uncached id, queue still unchanged ({m.site.reqs})')
    m.call(PSYMS['ne_play_step'], a0=1000, count=120_000_000)
    q = qlist(m)
    expect(qpaths(m) == ['/mnt/mmc/q/0.flac', '/mnt/mmc/q/1.flac', 'https://m7.music.126.net/5001.flac', '/mnt/mmc/q/2.flac']
           and m.call(PSYMS['ne_rec_ours'], a0=q[2], count=1_000_000) == 1
           and m.read_cstr(m.word(q[2] + O['REC_TITLE'])) == 'Remote One'
           and m.read_cstr(m.word(q[2] + O['REC_ARTIST'])) == 'Remote Artist'
           and m.read_cstr(m.word(q[2] + O['REC_ALBUM'])) == 'Remote Album'
           and m.read_cstr(m.word(q[2] + O['REC_NAME'])) == 'Remote One.flac'
           and m.word(q[2] + O['REC_TYPE']) == 8 and m.word(q[2] + O['REC_CLASS']) == 0
           and m.call(PSYMS['ne_rec_size'], a0=q[2], count=1_000_000) == 501,
           f'the URL result inserts the row at pos+1 with its metadata ({qpaths(m)})')
    expect(take(m) == (ADDED, 0) and take(m) == (0, 0), 'the completed async add exposes one ADDED result with Play Next')

    # mixed cached and uncached rows: one request for the uncached id only; both insert together in order after success
    m = play_m([_url_answer(['5002'])], cls=QueueMachine)
    local_q(m, 2, 0)
    cache_rows(m, [1001])
    m.site.reqs.clear(); m.calls = []
    r = add(m, _rows_buf(m, _specs([1001, 5002], title='Mixed')), n=2, after=1)
    expect(r == PENDING and len(m.site.reqs) == 0, 'mixed cached/uncached rows wait for the URL before inserting any row')
    expect(m.call(PSYMS['ne_api_step'], count=200_000_000) == 1 and len(m.site.reqs) == 1
           and _url_ids(m.site.reqs[0]) == ['5002'], f'only the uncached mixed id is requested ({m.site.reqs and _url_ids(m.site.reqs[0])})')
    m.call(PSYMS['ne_play_step'], a0=1000, count=120_000_000)
    q = qlist(m)
    expect(qpaths(m)[2:] == [f'{NE_AUDIO_DIR}/1001.flac', 'https://m7.music.126.net/5002.flac']
           and m.read_cstr(m.word(q[2] + O['REC_PATH'])) == f'{NE_AUDIO_DIR}/1001.flac'
           and m.read_cstr(m.word(q[3] + O['REC_PATH'])) == 'https://m7.music.126.net/5002.flac'
           and abs(m.word(q[3]) - m.word(q[2])) == 1 and take(m) == (ADDED, 1),
           f'mixed rows insert together in order with the cached path and the fetched URL ({qpaths(m)})')

    # multiple uncached rows preserve order even when the answer comes back reversed
    m = play_m([_url_answer(['5003', '5004'], reverse=True)], cls=QueueMachine)
    local_q(m, 2, 0)
    r = add(m, _rows_buf(m, _specs([5003, 5004])), n=2, after=0)
    expect(r == PENDING, 'two uncached rows start one pending request')
    run_job(m, 1000)
    expect(qpaths(m)[1:3] == ['https://m7.music.126.net/5003.flac', 'https://m7.music.126.net/5004.flac'] and take(m) == (ADDED, 0),
           f'multiple uncached rows keep their row order ({qpaths(m)})')

    # invalid, trial, missing URL and API errors discard the whole pending add
    for label, ans, want in (
            ('trial', _url_answer(['5001'], extra={'5001': {'freeTrialInfo': {'start': 0, 'end': 30}}}), FAILED),
            ('invalid URL', _url_answer(['5001'], extra={'5001': {'url': 'https://m7.music.126.net/bad|url.flac'}}), FAILED),
            ('missing URL', _url_answer(['5001'], urls=[]), FAILED),
            ('HTTP error', {'rc': 0, 'code': 500, 'body': b''}, FAILED),
            ('auth error', {'rc': 0, 'code': 200, 'body': b'{"code":301}'}, AUTH)):
        m = play_m([ans], cls=QueueMachine)
        local_q(m, 3, 1)
        before = qpaths(m)
        expect(add(m, _rows_buf(m, _specs([5001]))) == PENDING, f'{label}: pending starts')
        run_job(m, 1000)
        expect(qpaths(m) == before and take(m) == (want, 0) and take(m) == (0, 0),
               f'{label}: the pending add is discarded with {want} and the queue stays unchanged ({take(m)})')

    # immediate no Wi-Fi refuses before queueing; Wi-Fi on works
    m = play_m([_url_answer(['5001'])], cls=QueueMachine)
    local_q(m, 3, 1)
    m.wifi = 0; m.thread = None; before = qpaths(m); m.calls = []
    r = add(m, _rows_buf(m, _specs([5001])))
    expect(r == NOWIFI and qpaths(m) == before and m.thread is None and not m.site.reqs and take(m) == (0, 0),
           f'uncached rows require Wi-Fi before queueing ({r}, {m.site.reqs})')
    m.wifi = 4

    # Wi-Fi loss while the result is queued discards it and clears pending
    m = play_m([_url_answer(['5001'])], cls=QueueMachine)
    local_q(m, 3, 1)
    before = qpaths(m)
    expect(add(m, _rows_buf(m, _specs([5001]))) == PENDING and m.call(PSYMS['ne_api_step'], count=200_000_000) == 1,
           'Wi-Fi loss test queues the URL result')
    m.wifi = 0
    m.call(PSYMS['ne_play_step'], a0=1000, count=120_000_000)
    expect(qpaths(m) == before and take(m) == (NOWIFI, 0) and take(m) == (0, 0) and m.call(PSYMS['ne_play_timer_active'], count=1_000_000) == 0,
           'Wi-Fi loss before applying the URL discards it, clears pending and stops the queue-only timer')
    m.wifi = 4

    # kill switch before the result cancels the pending add
    m = play_m([_url_answer(['5001'])], cls=QueueMachine)
    local_q(m, 3, 1)
    before = qpaths(m)
    add(m, _rows_buf(m, _specs([5001])))
    m.call(PSYMS['ne_api_step'], count=200_000_000)
    m.present.add('/mnt/mmc/m1plus-off')
    m.call(PSYMS['ne_play_step'], a0=1000, count=120_000_000)
    expect(qpaths(m) == before and take(m) == (OFF, 0) and take(m) == (0, 0),
           'the kill switch before the URL result clears pending with NE_QUEUE_OFF')
    m.present.discard('/mnt/mmc/m1plus-off')
    m.call(PSYMS['ne_play_step'], a0=1100, count=120_000_000)
    expect(qpaths(m) == before and take(m) == (0, 0), 'the discarded URL result stays ignored after the kill switch is removed')

    # Radio and DLNA starting before the result discard it with their refusals
    for label, prep, want in (('Radio', lambda mm: setattr(mm, 'radio', 1), STREAM),
                              ('DLNA', lambda mm: mm.setword(pod.DATA['DMR_SERVERFLAG'][0], 1), DLNA)):
        m = play_m([_url_answer(['5001'])], cls=QueueMachine)
        local_q(m, 3, 1)
        before = qpaths(m)
        add(m, _rows_buf(m, _specs([5001])))
        m.call(PSYMS['ne_api_step'], count=200_000_000)
        prep(m)
        m.call(PSYMS['ne_play_step'], a0=1000, count=120_000_000)
        expect(qpaths(m) == before and take(m) == (want, 0),
               f'{label} before the URL result clears pending with {want}')
        m.radio = 0; m.setword(pod.DATA['DMR_SERVERFLAG'][0], 0)

    # ne_play_start and ne_play_stop replace/stop the queue and cancel pending
    m = play_m([_url_answer(['5001'])], cls=QueueMachine)
    local_q(m, 3, 1)
    cache_rows(m, [1002])
    before = qpaths(m)
    add(m, _rows_buf(m, _specs([5001])))
    start_rows = _rows_buf(m, _specs([1002]))
    rs = _s32(m.call(PSYMS['ne_play_start'], a0=start_rows, a1=1, a2=0, a3=0, count=20_000_000))
    expect(rs == 0 and qpaths(m) == before and take(m) == (FAILED, 0),
           f'ne_play_start cancels the pending queue add with a failed result ({rs})')
    m.call(PSYMS['ne_api_step'], count=200_000_000)
    m.call(PSYMS['ne_play_step'], a0=1000, count=120_000_000)
    expect(qpaths(m) == before and take(m) == (0, 0), 'the stale URL result after ne_play_start is ignored')

    m = play_m([_url_answer(['5001'])], cls=QueueMachine)
    local_q(m, 3, 1)
    before = qpaths(m)
    add(m, _rows_buf(m, _specs([5001])))
    m.call(PSYMS['ne_play_stop'], count=2_000_000)
    expect(qpaths(m) == before and take(m) == (FAILED, 0), 'ne_play_stop cancels pending with a failed result')
    m.call(PSYMS['ne_api_step'], count=200_000_000)
    m.call(PSYMS['ne_play_step'], a0=1000, count=120_000_000)
    expect(qpaths(m) == before and take(m) == (0, 0), 'the stale URL result after ne_play_stop is ignored')

    # auth/logout resets pending; old result cannot insert
    m = play_m([_url_answer(['5001'])], cls=QueueMachine)
    local_q(m, 3, 1)
    before = qpaths(m)
    add(m, _rows_buf(m, _specs([5001])))
    m.call(PSYMS['ne_api_step'], count=200_000_000)
    m.site.answers = [{'rc': 0, 'code': 200, 'body': b'{"code":200}'}]
    m.call(PSYMS['ne_api_logout'], a0=99, count=2_000_000)
    expect(m.call(PSYMS['ne_api_step'], count=100_000_000) == 1, 'logout job runs before consuming the URL result')
    m.call(PSYMS['ne_play_step'], a0=1000, count=120_000_000)
    expect(qpaths(m) == before and take(m) == (FAILED, 0) and take(m) == (0, 0),
           'an auth change cancels pending and ignores the old account URL result')

    # result from a previous generation while a new pending request is active is ignored
    m = play_m([_url_answer(['5001'], host='stale.music.126.net')], cls=QueueMachine)
    local_q(m, 3, 1)
    before = qpaths(m)
    add(m, _rows_buf(m, _specs([5001])))
    m.call(PSYMS['ne_api_step'], count=200_000_000)
    m.call(PSYMS['ne_play_stop'], count=2_000_000)
    expect(take(m) == (FAILED, 0), 'cancel consumes the first failed result')
    m.site.answers = [_url_answer(['5002'])]
    r = add(m, _rows_buf(m, _specs([5002])))
    m.call(PSYMS['ne_play_step'], a0=1000, count=120_000_000)
    expect(r == PENDING and qpaths(m) == before and take(m) == (0, 0),
           'the stale first result is ignored while the new pending request waits')
    expect(m.call(PSYMS['ne_api_step'], count=200_000_000) == 1, 'the new URL request runs')
    m.call(PSYMS['ne_play_step'], a0=1100, count=120_000_000)
    expect(qpaths(m)[2] == 'https://m7.music.126.net/5002.flac' and take(m) == (ADDED, 0),
           f'only the new generation result inserts its row ({qpaths(m)})')

    # ------------------------------------------------------------------ Task 3: row menu integration and page timer
    import pod_i18n
    import awtk_ui

    def pvis(m, name):
        return m.props.get((m.widgets[name], 'visible'), 0) == 1

    def menu_labels(m):
        return [m.wtext.get(m.widgets[f'rm_label{i}']) for i in range(6) if pvis(m, f'rm_item{i}')]

    def qpage_route(state=None, url_extra=None, url_fail=False):
        base = _page_route(state)
        def ans(req):
            if req['url'].endswith('/api/song/enhance/player/url/v1'):
                ids = _url_ids(req)
                if url_fail:
                    return _url_answer(ids, extra={ids[0]: {'freeTrialInfo': {'start': 0, 'end': 30}}})
                return _url_answer(ids, extra=url_extra)
            return base(req)
        return ans

    def daily_page(state=None, cached=(), route=None):
        m = page_m([route if route is not None else qpage_route(state)], logged=True)
        if cached:
            cache_rows(m, cached)
        expect(page_open(m) == 0 and m.call(PSYMS['ne_api_step'], count=200_000_000) == 1, 'the page opens for row-menu tests')
        page_tick(m)
        _drain_likes(m)
        page_tap(m, text_y(m, 'Recommendations'))
        page_tap(m, text_y(m, 'Daily Recommendations'))
        expect(m.call(PSYMS['ne_api_step'], count=200_000_000) == 1, 'Daily Recommendations loads for the row-menu tests')
        page_tick(m)
        return m

    def local_playing(m):
        recs = [m.record(path=f'/mnt/mmc/q/{i}.flac', title=f'Local {i}', name=f'{i}.flac', rid=100 + i) for i in range(2)]
        m.play(recs, 0); m.play_status = 2; m.ptype = 0

    # the sheet asset has six rows and two hairlines, and the new labels exist in all 13 languages
    tree = awtk_ui.parse(open(os.path.join(WORK, 'rootfs/release/assets/default/raw/ui/m1plus_nemusic.bin'), 'rb').read())
    expect(all(tree.find(f'rm_item{i}') is not None for i in range(6)) and tree.find('rm_hair0') is not None and tree.find('rm_hair1') is not None
           and tree.find('rm_card') is not None and tree.find('rm_card').get('style:normal:bg_image') == 'pc_sheet6'
           and os.path.isfile(os.path.join(WORK, 'rootfs/release/assets/default/raw/images/xx/pc_sheet6.png'))
           and all(len(pod_i18n.TEXT[k]) == 13 for k in ('Play Now', 'Like', 'Unlike', 'Play Next', 'Play After', 'Download', 'Pause Download',
                                                           'Resume Download', 'Cancel Download')),
           'the NetEase sheet asset holds six rows and two hairlines, and the action labels cover all 13 languages')

    # 1. browse song list: Play Now / Like | Play Next / Play After | Download, then clicks insert and toast
    m = daily_page({'likes': ['1001']}, cached=[1001, 1002])
    local_playing(m)
    page_tap(m, text_y(m, 'Song A'), x=300)
    expect(pvis(m, 'rm_card') and menu_labels(m) == ['Play Now', 'Unlike', 'Play Next', 'Play After', 'Download']
           and m.props.get((m.widgets['rm_icon2'], 'image')) == 'rm_ic_next'
           and m.props.get((m.widgets['rm_icon3'], 'image')) == 'rm_ic_after'
           and m.props.get((m.widgets['rm_card'], 'style:normal:bg_image')) == 'pc_sheet5'
           and m.props.get((m.widgets['rm_card'], 'h')) == 250
           and pvis(m, 'rm_hair0') and m.props.get((m.widgets['rm_hair0'], 'y')) == 100
           and pvis(m, 'rm_hair1') and m.props.get((m.widgets['rm_hair1'], 'y')) == 200
           and not pvis(m, 'rm_item5'),
           f'a song row sheet groups Play Now / Like, Play Next / Play After and Download with two hairlines ({menu_labels(m)})')
    m.calls = []
    page_click(m, 'rm_item2')
    q = qlist(m)
    expect(not pvis(m, 'rm_card') and toasts(m) == ['Playing Next']
           and qpaths(m) == ['/mnt/mmc/q/0.flac', f'{NE_AUDIO_DIR}/1001.flac', '/mnt/mmc/q/1.flac']
           and m.call(PSYMS['ne_rec_ours'], a0=q[1], count=1_000_000) == 1
           and m.call(PSYMS['ne_rec_liked'], a0=q[1], count=1_000_000) == 1
           and not any(q0['url'].endswith('/api/song/enhance/player/url/v1') for q0 in m.site.reqs),
           f'Play Next closes the sheet, inserts the cached row after the playing song and toasts Playing Next ({qpaths(m)}, {toasts(m)})')
    page_tap(m, text_y(m, 'Song B'), x=300)
    m.calls = []
    page_click(m, 'rm_item3')
    q = qlist(m)
    expect(toasts(m) == ['Added to Queue'] and qpaths(m)[-1] == f'{NE_AUDIO_DIR}/1002.flac'
           and m.call(PSYMS['ne_rec_ours'], a0=q[-1], count=1_000_000) == 1
           and m.call(PSYMS['ne_rec_liked'], a0=q[-1], count=1_000_000) == 0
           and not m.fav_rows and not m.pl_rows,
           f'Play After appends the cached row, toasts Added to Queue and keeps account likes/isolation ({qpaths(m)}, {toasts(m)})')

    # 2. Cached Songs shows the actions offline (signed out) and inserts its cached row
    m = page_m([], logged=False)
    cache_rows(m, [7001])
    m.wifi = -1
    page_open(m); page_tap(m, text_y(m, 'Cached Songs'))
    page_tap(m, text_y(m, 'Artist 7001')); page_tap(m, text_y(m, 'Album 7001'))
    local_playing(m)
    page_tap(m, text_y(m, 'Cached 7001'), x=300)
    expect(pvis(m, 'rm_card') and menu_labels(m) == ['Play Now', 'Like', 'Play Next', 'Play After', 'Remove']
           and m.props.get((m.widgets['rm_card'], 'style:normal:bg_image')) == 'pc_sheet5'
           and m.props.get((m.widgets['rm_hair0'], 'y')) == 100 and m.props.get((m.widgets['rm_hair1'], 'y')) == 200,
           f'a Cached Songs row sheet offers Play Next / Play After before Remove ({menu_labels(m)})')
    m.calls = []
    page_click(m, 'rm_item2')
    q = qlist(m); tt = toasts(m); ours = m.call(PSYMS['ne_rec_ours'], a0=q[1], count=1_000_000)
    expect(tt == ['Playing Next'] and qpaths(m)[1] == f'{NE_AUDIO_DIR}/7001.flac'
           and ours == 1 and not m.site.reqs,
           f'Cached Songs Play Next inserts offline without a network request ({qpaths(m)}, {tt}, ours={ours}, reqs={m.site.reqs})')

    # 3. Search Songs shows Play Next / Play After
    def search_route():
        base = _page_route()
        def ans(req):
            if req['url'].endswith('/api/search/get'):
                return _body({'code': 200, 'result': {'songs': [
                    {'id': 8801, 'name': 'Search Song', 'ar': [{'name': 'Artist'}], 'al': {'name': 'Album', 'picUrl': 'https://p1.music.126.net/s'},
                     'dt': 1000, 'fee': 0}], 'hasMore': False}})
            return base(req)
        return ans

    m = _open_logged(search_route())
    m.traps[PSYMS['keyboard_open']] = 'kb'; m.handlers[PSYMS['keyboard_open']] = 'kb_trap'; m.trap_log = []
    page_tap(m, text_y(m, 'Search'))
    kb = m.trap_log[-1]
    m.call(kb[4], a0=m.cstr('query'), count=80_000_000)
    sx, sy, sw, sh = next(r for t, r in page_paint(m)[0] if t == 'Songs' and r[3] == 26)
    page_tap(m, sy + sh // 2, x=sx + sw // 2)
    expect(m.call(PSYMS['ne_api_step'], count=200_000_000) == 1, 'the search Songs request runs')
    page_tick(m)
    local_playing(m)
    page_tap(m, text_y(m, 'Search Song'), x=300)
    expect(pvis(m, 'rm_card') and menu_labels(m) == ['Play Now', 'Like', 'Play Next', 'Play After', 'Download'],
           f'a search Songs row offers Play Next / Play After ({menu_labels(m)})')

    # 4. Downloads has its own sheet without Play Next / After
    m = page_m([], logged=False)
    dlrows = _rows_buf(m, _specs([1001]))
    expect(_s32(m.call(PSYMS['ne_dl_add'], a0=dlrows, a1=1, count=10_000_000)) == 1, 'a download queues for the Downloads row test')
    page_open(m); page_tap(m, text_y(m, 'Downloads'))
    page_tap(m, text_y(m, 'Song 1001'), x=300)
    expect(pvis(m, 'rm_card') and menu_labels(m) == ['Pause Download', 'Cancel Download']
           and not pvis(m, 'rm_item2') and m.props.get((m.widgets['rm_card'], 'style:normal:bg_image')) == 'pc_sheet2',
           f'Downloads keeps its Download/Cancel sheet without Play Next / Play After ({menu_labels(m)})')

    # 5. refused states hide Play Next / Play After, and direct calls map to the existing toast keys
    for label, prep in (('Radio', lambda mm: setattr(mm, 'radio', 1)),
                        ('stream play type', lambda mm: setattr(mm, 'ptype', 2)),
                        ('folder play type', lambda mm: setattr(mm, 'ptype', 1)),
                        ('DLNA', lambda mm: mm.setword(pod.DATA['DMR_SERVERFLAG'][0], 1)),
                        ('kill switch', lambda mm: mm.present.add('/mnt/mmc/m1plus-off'))):
        m = daily_page(cached=[1001])
        local_playing(m); prep(m)
        page_tap(m, text_y(m, 'Song A'), x=300)
        expect(pvis(m, 'rm_card') and menu_labels(m) == ['Play Now', 'Like', 'Download']
               and m.props.get((m.widgets['rm_card'], 'style:normal:bg_image')) == 'pc_sheet3'
               and pvis(m, 'rm_hair0') and not pvis(m, 'rm_hair1')
               and not pvis(m, 'rm_item3'),
               f'{label}: refused state omits Play Next / Play After from the sheet ({menu_labels(m)})')

    for label, prep, want in (('Radio', lambda mm: setattr(mm, 'radio', 1), 'Not available while streaming'),
                              ('DLNA', lambda mm: mm.setword(pod.DATA['DMR_SERVERFLAG'][0], 1), 'Not available while DLNA is on'),
                              ('kill switch', lambda mm: mm.present.add('/mnt/mmc/m1plus-off'), 'Try Again')):
        m = daily_page(cached=[1001])
        local_playing(m)
        page_tap(m, text_y(m, 'Song A'), x=300)
        prep(m)
        before = qpaths(m); m.calls = []
        page_click(m, 'rm_item2')
        expect(not pvis(m, 'rm_card') and qpaths(m) == before and toasts(m) == [want],
               f'{label} at click time refuses the insert and toasts {want!r} ({toasts(m)})')

    # 6. async menu action: one pending request, duplicate click is busy, session timer completes, page timer toasts
    m = daily_page()
    local_playing(m)
    ptick = m.timers[-1][0]
    before = qpaths(m)
    page_tap(m, text_y(m, 'Song A'), x=300)
    m.site.reqs.clear(); m.calls = []
    page_click(m, 'rm_item2')
    tt = toasts(m)
    expect(not pvis(m, 'rm_card') and qpaths(m) == before and tt == [] and m.thread is not None and not m.site.reqs
           and any(ms == 500 for _, ms in m.timers),
           f'Play Next on an uncached row closes the sheet, waits for the session timer and sends one URL request ({tt}, {m.site.reqs})')
    page_tap(m, text_y(m, 'Song A'), x=300)
    expect(menu_labels(m)[:4] == ['Play Now', 'Like', 'Play Next', 'Play After'], 'the menu still opens while the URL request is pending')
    m.calls = []
    page_click(m, 'rm_item2')
    expect(toasts(m) == ['Try Again'] and qpaths(m) == before, 'a duplicate Play Next while pending is refused with Try Again')
    expect(m.call(PSYMS['ne_api_step'], count=200_000_000) == 1 and len(m.site.reqs) == 1
           and _url_ids(m.site.reqs[0]) == ['1001'], 'only one URL request was queued for the pending action')
    st_cb = next(cb for cb, ms in m.timers if cb != ptick and ms == 500)
    m.call(st_cb, a0=0, count=120_000_000)
    m.calls = []
    m.call(ptick, a0=0, count=120_000_000)
    expect(qpaths(m) == ['/mnt/mmc/q/0.flac', 'https://m7.music.126.net/1001.flac', '/mnt/mmc/q/1.flac']
           and toasts(m) == ['Playing Next'],
           f'the session timer completes the insert and the page timer toasts Playing Next ({qpaths(m)}, {toasts(m)})')
    expect(m.call(PSYMS['ne_queue_take_result'], a0=0, count=1_000_000) == 0, 'the page timer consumed the async result')

    # async failure clears pending and toasts Try Again without changing the queue
    m = daily_page(route=qpage_route(url_fail=True))
    local_playing(m)
    ptick = m.timers[-1][0]
    before = qpaths(m)
    page_tap(m, text_y(m, 'Song A'), x=300); m.calls = []; page_click(m, 'rm_item2')
    expect(m.call(PSYMS['ne_api_step'], count=200_000_000) == 1, 'the failing URL job runs')
    st_cb = next(cb for cb, ms in m.timers if cb != ptick and ms == 500)
    m.call(st_cb, a0=0, count=120_000_000)
    m.calls = []
    m.call(ptick, a0=0, count=120_000_000)
    expect(qpaths(m) == before and toasts(m) == ['Try Again']
           and m.call(PSYMS['ne_queue_take_result'], a0=0, count=1_000_000) == 0,
           f'an async queue failure toasts Try Again, removes no row and clears pending ({qpaths(m)}, {toasts(m)})')

    # 7. destroy and logout reset pending UI state (ne_queue_cancel)
    m = daily_page()
    local_playing(m)
    before = qpaths(m)
    page_tap(m, text_y(m, 'Song A'), x=300); page_click(m, 'rm_item2')
    expect(m.call(PSYMS['ne_api_step'], count=200_000_000) == 1, 'the pending URL job runs before destroy')
    d = m.bound[(m.window, O['EVT_DESTROY'])]
    m.call(d[0], a0=d[1], a1=0, count=10_000_000)
    m.call(PSYMS['ne_play_step'], a0=1000, count=120_000_000)
    expect(qpaths(m) == before and m.call(PSYMS['ne_queue_take_result'], a0=0, count=1_000_000) == 0,
           'destroying the page cancels the pending queue add and drains its result')

    m = daily_page()
    local_playing(m)
    ptick = m.timers[-1][0]
    before = qpaths(m)
    page_tap(m, text_y(m, 'Song A'), x=300); page_click(m, 'rm_item2')
    expect(m.call(PSYMS['ne_api_step'], count=200_000_000) == 1, 'the pending URL result is queued before logout')
    m.site.answers = [{'rc': 0, 'code': 200, 'body': b'{"code":200}'}]
    m.call(PSYMS['ne_api_logout'], a0=77, count=2_000_000)
    expect(m.call(PSYMS['ne_api_step'], count=100_000_000) == 1, 'the logout job runs')
    m.call(ptick, a0=0, count=120_000_000)
    expect(qpaths(m) == before and m.call(PSYMS['ne_queue_take_result'], a0=0, count=1_000_000) == 0,
           'a logout/auth reset cancels the pending queue add and clears the result')


SECTIONS = [registry_tests, qr_tests, parse_tests, cookie_tests, format_tests, http_tests, api_tests, artist_tests, login_tests, login_ui_tests,
            likes_api_tests, likes_state_tests, favorites_ui_tests, favorites_queue_tests, cover_tests, queue_tests, refresh_tests, lifecycle_tests, ui_tests, menu_integration_tests, isolation_tests, review_fix_tests, lyric_tests, paging_tests, view_sort_tests, az_view_tests, selection_tests,
            charts_tests, artist_ui_tests, search_tests, cache_tests, list_cache_tests, stream_cache_tests, stream_play_tests, dark_cache_tests, download_tests, download_ui_tests, album_add_tests, album_remove_tests,
            cached_group_tests, audit_fix_tests, audit2_fix_tests, upnext_tests]
