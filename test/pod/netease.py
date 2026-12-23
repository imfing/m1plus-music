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


SECTIONS = [registry_tests]
