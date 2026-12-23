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


SECTIONS = [registry_tests, qr_tests]
