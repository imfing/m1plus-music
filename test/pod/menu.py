"""The entry hook and the M1+ Music menu: the Home icon dispatcher, the kill switch, the row actions, and the saved menu / sections / Extras models."""
from harness import *   # noqa: F401,F403  (test/patch.py initialises the harness before loading a module)


class EM(Machine):
    """Machine where LVGL Home opens via m1plus_lvgl (controlled by self.window / self.lvh_ok)."""
    def __init__(self):
        super().__init__()
        self.lvh_ok = True
        self.handlers[PSYMS['lvh_home']] = 'lvh_home'

    def _hook(self, u, address, size, _):
        name = self.handlers.get(address, '')
        if name == 'window_open':
            nm = self.read_cstr(u.reg_read(UC_MIPS_REG_A0))
            if nm == 'm1plus_lvgl' and nm not in self.windows:
                self.calls.append(('window_open', nm))
                u.reg_write(UC_MIPS_REG_V0, self.window & 0xffffffff)
                u.reg_write(UC_MIPS_REG_PC, u.reg_read(UC_MIPS_REG_RA))
                return
        elif name == 'lvh_home':
            a0, a1 = u.reg_read(UC_MIPS_REG_A0), u.reg_read(UC_MIPS_REG_A1)
            self.calls.append(('lvh_home', a0, a1))
            u.reg_write(UC_MIPS_REG_V0, 0 if self.lvh_ok else 0xffffffff)
            u.reg_write(UC_MIPS_REG_PC, u.reg_read(UC_MIPS_REG_RA))
            return
        return super()._hook(u, address, size, _)


def entry_tests(ctx):
    expect, page = ctx.expect, ctx.page
    entry = PSYMS['m1plus_home_click']
    # 1. Entry icon, kill switch absent: opens LVGL Home directly, starts Home modules, no stock.
    m = EM()
    v = m.call(entry, a0=m.icon(str(pod_pages.HOME_ENTRY)))
    names = m.names()
    expect(('window_open', 'm1plus_lvgl') in m.calls and any(c[0] == 'lvh_home' for c in m.calls), 'entry opens LVGL Home (m1plus_lvgl)')
    expect('stock_resume' not in names, 'entry does not fall through to stock')
    expect('widget_set_text_utf8' not in names, 'opening LVGL Home sets no AWTK text')
    expect(v == 0, 'entry returns 0 (handled)')

    # 2. Non-entry icons: straight to stock through the trampoline, no page opened. id 0 is the
    #    HiFi store (Simplified Chinese only) and must no longer trigger M1+ Music.
    for other in ('5', '0'):
        if other == str(pod_pages.HOME_ENTRY): continue
        m = EM()
        m.call(entry, a0=m.icon(other))
        expect(('stock_resume', other) in m.calls, f'non-entry id {other} falls through to stock')
        expect('window_open' not in m.names(), f'non-entry id {other} opens no page')

    # 3. Kill switch present: entry icon falls through to stock.
    m = EM(); m.present = {'/mnt/mmc/m1plus-off'}
    m.call(entry, a0=m.icon(str(pod_pages.HOME_ENTRY)))
    expect('stock_resume' in m.names(), 'kill switch -> stock')
    expect('window_open' not in m.names(), 'kill switch opens no page')

    # 4. window_open or lvh_home fails: entry icon falls through to stock.
    m = EM(); m.window = 0
    m.call(entry, a0=m.icon(str(pod_pages.HOME_ENTRY)))
    expect(('window_open', 'm1plus_lvgl') in m.calls, 'page open attempted')
    expect('stock_resume' in m.names(), 'open failure -> stock')
    m = EM(); m.lvh_ok = False
    m.call(entry, a0=m.icon(str(pod_pages.HOME_ENTRY)))
    expect(('window_open', 'm1plus_lvgl') in m.calls and 'navigator_back' in m.names() and 'stock_resume' in m.names(),
           'lvh_home failure backs out and falls through to stock')

    # 5. Empty / null name: no crash, straight to stock.
    m = EM(); m.call(entry, a0=m.icon(''))
    expect('window_open' not in m.names(), 'empty name opens no page')
    m = EM(); m.call(entry, a0=0)
    expect('window_open' not in m.names() and 'stock_resume' in m.names(), 'null icon falls through to stock')

    # 6. A menu row: ACT_HOME row opens the stock destination via the trampoline with its id.
    on_row = PSYMS['on_row']; rows0 = PSYMS['pod_rows_0']
    by_action = {}
    for i, r in enumerate(page.rows): by_action.setdefault(r.action, i)
    genres = next(i for i, r in enumerate(page.rows)
                  if r.action == pod_pages.ACT_ARTISTS and r.arg == pod_pages.HOME_GENRE)
    m = artists_machine()
    m.call(on_row, a0=rows0 + 12 * genres, count=5000000)
    expect(('window_open', 'm1plus_lvgl') in m.calls, 'Genres row asks for our Artists page')
    comp = next(i for i, r in enumerate(page.rows) if r.action == pod_pages.ACT_ARTISTS and r.arg == pod_pages.HOME_COMPOSER)
    m = artists_machine()
    m.call(on_row, a0=rows0 + 12 * comp, count=5000000)
    expect(('window_open', 'm1plus_lvgl') in m.calls, 'Composers row opens our Artists page too')
    m = Machine()
    m.call(on_row, a0=rows0 + 12 * by_action[pod_pages.ACT_PLAYER])
    expect('on_backtoplayer_onclick' in m.names(), 'Now Playing row calls the player')

    # 7. menu_home_tap dispatches the shown rows and Extras in the loaded menu order.
    m = open_menu(b'0\n')
    m.call(PSYMS['menu_home_tap'], a0=0)
    expect('on_backtoplayer_onclick' in m.names(), 'menu_home_tap(0) with saved "0" opens Now Playing')
    m.call(PSYMS['menu_home_tap'], a0=1)
    expect(('window_open', 'm1plus_lvgl') in m.calls, 'menu_home_tap(1) opens Extras')
    m.call(PSYMS['menu_home_tap'], a0=2)
    expect(not m.calls, 'menu_home_tap past Extras does nothing')

    # 8. Extras (iPod style): one menu row before Settings opens a page of the stock Home tiles the menu does not
    #    repeat. Each row opens its stock destination through the dispatcher with its Home id, as Songs does.
    P = pod_pages
    labels = [r.label for r in page.rows]
    expect(labels[-8:] == ['Settings', 'Pod', 'Podcasts', 'Search', 'Radio', 'Subsonic', 'Audiobooks', 'Extras'] and labels.index('Artists') < labels.index('Extras'),
           'the menu ends with Settings, Pod, Podcasts, Search, Radio, Subsonic, Audiobooks, Extras; the library rows come first')
    ex_i = labels.index('Extras')
    ex = P.EXTRAS_PAGE
    n_items = 9    # the menu items proper; the nine stock Home tiles follow them among the items
    expect(len(P.ITEMS) == 25 and len(page.rows) == 26 and ex_i == 25 and P.ITEMS[P.SETTINGS_ID].label == 'Settings' and not any(r.label == 'Screenshot' for r in P.ITEMS),
           'twenty-five items (nine menu items, nine stock tiles, Settings, Pod, Podcasts, Search, Radio, Subsonic, Audiobooks; no Screenshot), then Extras')
    expect(page.rows[ex_i].action == P.ACT_PAGE and P.PAGES[page.rows[ex_i].arg] is ex, 'the Extras row opens the Extras page')
    want = [('Favorites', 10), ('Recently Added', 13), ('Recently Played', 12), ('Most Played', 11), ('Composers', 8),
            ('Hi-Res', 9), ('Update Library', 2), ('Tidal', 1), ('CD Ripper', 15)]
    stock = ex.rows[n_items:n_items + 9]
    lists = ('Favorites', 'Recently Added', 'Recently Played', 'Most Played', 'Hi-Res')   # the song lists: our Songs page (ACT_LIST), the tile its fallback
    expect([(r.label, r.arg) for r in stock] == want and all(r.action == (P.ACT_LIST if r.label in lists else P.ACT_ARTISTS if r.label == 'Composers' else P.ACT_HOME) for r in stock),
           'the items after the menu\'s own nine are the nine stock Home tiles by id (the five song lists on our Songs page, Composers on our Artists page)')
    expect([(r.label, r.action, r.arg) for r in ex.rows] == [(r.label, r.action, r.arg) for r in P.ITEMS]
           and [(r.label, r.action, r.arg) for r in page.rows[:25]] == [(r.label, r.action, r.arg) for r in P.ITEMS],
           'Extras and the menu have a row for every item (same labels and actions), so an item opens the same way from either')
    homes = [r.arg for r in P.ITEMS if r.action in (P.ACT_HOME, P.ACT_LIST) or (r.action == P.ACT_ARTISTS and r.arg)] + [r.arg for r in P.SETTINGS_PAGE.rows + P.GENERAL_PAGE.rows + P.DEVELOPER_PAGE.rows if r.action == P.ACT_HOME]
    expect(len(set(homes)) == len(homes) and len(homes) + 6 == 17,
           'no tile is twice (Albums, id 5, Artists, id 6, Songs, id 3, Folders, id 4, and Playlists, id 14, are the payload pages; HiFi, id 0, is left out; Settings > Playback Settings, id 16, is our own page now)')
    m = Machine()
    m.call(on_row, a0=rows0 + 12 * ex_i)
    expect(('window_open', 'm1plus_lvgl') in m.calls,
           'the Extras row opens LVGL Extras')
    rows_ex = PSYMS[f'pod_rows_{P.EXTRAS_PAGE_INDEX}']
    for i, (name, hid) in enumerate(want):
        m = Machine()
        m.call(on_row, a0=rows_ex + 12 * (n_items + i), count=5000000)
        if name in lists or name == 'Composers' or name == 'Update Library':
            win = 'm1plus_lvgl'
            expect(('window_open', win) in m.calls, f'Extras > {name} opens {win}')
            m = Machine(); m.windows[win] = 0
            m.call(on_row, a0=rows_ex + 12 * (n_items + i), count=5000000)
            expect(('stock_resume', str(hid)) in m.calls, f'Extras > {name}: a window that will not open leaves Home id {hid}')
        else:
            expect(('stock_resume', str(hid)) in m.calls and 'window_open' not in m.names(), f'Extras > {name} opens Home id {hid}')
    m = Machine(); m.present = {'/mnt/mmc/m1plus-off'}
    m.call(entry, a0=m.icon(str(P.HOME_ENTRY)))
    expect('window_open' not in m.names(), 'kill switch: neither the menu nor Extras opens')


def addresses():
    """(entry, on_row, rows0): the payload's Home click, row handler and menu row table."""
    return PSYMS['m1plus_home_click'], PSYMS['on_row'], PSYMS['pod_rows_0']


# ---------------------------------------------------------------------------
# The customisable menu (patch/menu.c): the saved list, the sections order, menu_home and menu_extras_items.
MENU_FILE, MENU_TMP = '/mnt/data/m1plus/home-menu', '/mnt/data/m1plus/home-menu.tmp'
SECTIONS_FILE = '/mnt/data/m1plus/home-sections'
LVE_MODEL_SZ = 544

# The Extras page's fixed order, written out (pod_pages.EXTRAS_GROUPS, English labels): five titled groups, not alphabetical
EXTRAS_PLAY = ['Now Playing', 'Shuffle', 'Pod']
EXTRAS_LIB = ['Albums', 'Artists', 'Songs', 'Playlists', 'Cover Flow', 'Genres', 'Composers', 'Folders', 'Podcasts', 'Audiobooks', 'Radio', 'Search']
EXTRAS_COLL = ['Favorites', 'Recently Played', 'Recently Added', 'Most Played', 'Hi-Res']
EXTRAS_STREAM = ['Subsonic', 'Tidal']
EXTRAS_TOOLS = ['Update Library', 'CD Ripper']   # Settings is in no group: the Extras page's navbar button opens it
EXTRAS_TITLES = ['Play', 'Library', 'Collections', 'Streaming', 'Tools']
# what the Extras page lists for the default menu (Cover Flow, Albums, Artists, Songs, Playlists): everything else but Settings (never listed)
DEF_EXTRAS = ['Now Playing', 'Shuffle', 'Pod', 'Genres', 'Composers', 'Folders', 'Podcasts', 'Audiobooks', 'Radio', 'Search', 'Favorites', 'Recently Played', 'Recently Added', 'Most Played', 'Hi-Res',
              'Subsonic', 'Tidal', 'Update Library', 'CD Ripper']


KEY_TO_LABEL = {pod_i18n.key_for(r.label): r.label for r in pod_pages.MENU.rows}


def read_menu_home(m, count=False):
    """Call menu_home(lve_model*) and return (labels, icons, sec_order, mix_first)."""
    buf = getattr(m, '_lve_buf', 0)
    if not buf: buf = m._lve_buf = m.alloc(LVE_MODEL_SZ)
    m.u.mem_write(buf, bytes(LVE_MODEL_SZ))
    if count: m.count()
    m.call(PSYMS['menu_home'], a0=buf, count=3000000)
    n = m.word(buf)
    labels = [KEY_TO_LABEL.get(s, s) for s in (m.read_cstr(m.word(buf + 12 + 4 * i)) for i in range(n))]
    icons = [m.read_cstr(m.word(buf + 140 + 4 * i)) for i in range(n)]
    sec = list(m.u.mem_read(buf + 488, 3))
    mix_first = m.word(buf + 420)
    m._menu_home = (labels, icons, sec, mix_first)
    return m._menu_home


def open_menu(data=None, sections=None, count=False):
    m = Machine()
    if data is not None: m.fs[MENU_FILE] = data
    if sections is not None: m.fs[SECTIONS_FILE] = sections
    read_menu_home(m, count=count)
    return m


def shown_order(m):
    """The labels of the shown rows of Home, top to bottom, from menu_home."""
    return m._menu_home[0]


def extras_open(data=None):
    """The Extras items from menu_extras_items: (machine, labels top to bottom, (ids, groups_with_starts))."""
    m = Machine()
    if data is not None: m.fs[MENU_FILE] = data
    ni, ng = len(pod_pages.ITEMS), len(pod_pages.EXTRAS_GROUPS)
    id_p, st_p, gr_p, n_p = m.alloc(ni + 4), m.alloc(4 * ng + 4), m.alloc(ng + 4), m.alloc(4)
    n = m.call(PSYMS['menu_extras_items'], a0=id_p, a1=st_p, a2=gr_p, a3=n_p, count=3000000)
    ids = list(m.u.mem_read(id_p, n))
    ngot = m.word(n_p)
    groups = [(m.u.mem_read(gr_p + g, 1)[0], m.word(st_p + 4 * g)) for g in range(ngot)]
    labels = [pod_pages.ITEMS[i].label for i in ids]
    return m, labels, (ids, groups)


def extras(data=None):
    return extras_open(data)


def extras_ok(result, data):
    """Compare menu_extras_items' (ids, groups) for saved `data` against pod_pages.parse_menu_full / extras_display."""
    P = pod_pages
    ids, off = P.parse_menu_full(data)
    shown, _ = P.extras_display(ids, off, False)
    want_ids, want_groups = [], []
    for kind, key in shown:
        if kind == 'hdr': want_groups.append((key, len(want_ids)))
        else: want_ids.append(key)
    got_ids, got_groups = result
    if got_ids != want_ids: return f'ids {got_ids} != {want_ids}'
    if got_groups != want_groups: return f'groups {got_groups} != {want_groups}'
    return ''


def arrange_tests(ctx):
    expect, P = ctx.expect, pod_pages
    items = [r.label for r in P.ITEMS]
    default = ['Cover Flow', 'Albums', 'Artists', 'Songs', 'Playlists', 'Extras']

    # 9. The default menu: Cover Flow, Albums, Artists, Songs, Playlists (saved string "12345"), then Extras; Now Playing (the mini player bar opens it), Shuffle,
    #    Settings and all the others are hidden by default and on the Extras page; Extras is always last.
    NI = len(P.ITEMS)
    CU = P.SETTINGS_ID
    items18 = items[:18]   # the items but Settings
    expect(items[:9] == ['Now Playing', 'Cover Flow', 'Albums', 'Artists', 'Songs', 'Playlists', 'Shuffle', 'Genres', 'Folders'] and items[CU] == 'Settings' and items[NI - 6] == 'Pod' and items[NI - 5] == 'Podcasts' and items[NI - 4] == 'Search' and items[NI - 3] == 'Radio' and items[NI - 2] == 'Subsonic' and items[NI - 1] == 'Audiobooks' and CU == NI - 7
           and P.DEFAULT_MENU == [1, 2, 3, 4, 5] and P.parse_menu(None) == P.DEFAULT_MENU and P.parse_menu(b'12345\n') == P.DEFAULT_MENU,
           'the asset order is the item order; the default menu is items 1..5 (Cover Flow ... Playlists), Now Playing, Shuffle and Settings hidden')
    m = open_menu()
    labels, icons, sec, mix_first = m._menu_home
    expect(labels == default and len(icons) == len(default) and all(icons), f'no saved list: the default menu with icons ({labels})')
    expect(sec == [0, 1, 2] and mix_first == 1, f'no saved sections: Daily Mix, Recent Albums, Listening Stats ({sec}, mix_first={mix_first})')
    expect(not any(c[0] in ('write', 'rename', 'unlink') for c in m.calls) and
           [c[1] for c in m.calls if c[0] == 'open'] == [MENU_FILE, SECTIONS_FILE], 'loading the menu reads the list file and the sections order and writes nothing')
    # Sections order (SECTIONS_FILE): d = Daily Mix (0), r = Recent Albums (1), l = Listening Stats (2)
    for sdata, want_sec, want_mf in ((b'r\n', [1, 0, 2], 0), (b'lr\n', [2, 1, 0], 0), (b'ld\n', [2, 0, 1], 1),
                                     (b'drl\n', [0, 1, 2], 1), (b'xrdrz\n', [1, 0, 2], 0), (b'', [0, 1, 2], 1)):
        ms = open_menu(sections=sdata)
        expect(ms._menu_home[2:] == (want_sec, want_mf), f'sections {sdata!r}: order {want_sec}, mix_first {want_mf} (got {ms._menu_home[2:]})')

    # 10. Saved lists: order, subsets, none at all
    for data, want in ((b'6543210\n', ['Shuffle', 'Playlists', 'Songs', 'Artists', 'Albums', 'Cover Flow', 'Now Playing']),
                       (b'078\n', ['Now Playing', 'Genres', 'Folders']), (b'3\n', ['Artists']), (b'0123456', items[:7]),
                       (b'876543210\n', items[8::-1]), (b'\n', []),
                       (b'a\n', ['Favorites']), (b'0ei\n', ['Now Playing', 'Composers', 'CD Ripper']), (b'0123456ad\n', items[:7] + ['Favorites', 'Most Played']),
                       (b'ihgfedcba876543210\n', items18[::-1]), (b'012345678abcdefghi', items18), (b'012345678abcdefgh', items18[:-1]),
                       (b'i0\n', ['CD Ripper', 'Now Playing']), (b'j\n', ['Settings']), (b'0j\n', ['Now Playing', 'Settings']), (b'j0', ['Settings', 'Now Playing']),
                       (b'012345678abcdefghijklmnop\n', items), (b'ponmlkjihgfedcba876543210', items[::-1]), (b'p\n', ['Audiobooks']), (b'k\n', ['Pod']), (b'l\n', ['Podcasts']), (b'm\n', ['Search']), (b'n\n', ['Radio']), (b'o\n', ['Subsonic']), (b'0m\n', ['Now Playing', 'Search']), (b'1j2\n', ['Cover Flow', 'Settings', 'Albums'])):
        for off in (b'', b'-', b'-0', b'-a\n', b'-bd'):   # the part after '-' (items turned off Extras) never changes the menu; an item both shown and off is invalid
            d = (data.rstrip(b'\n') + off).rstrip(b'\n') + b'\n' if off else data
            m = open_menu(d)
            if set(off.strip(b'-\n')) & set(data): w = default   # invalid: the default menu
            else: w = want + ['Extras']
            expect(shown_order(m) == w, f'saved {d!r}: {w}')
            expect(shown_order(m)[-1] == 'Extras', f'saved {d!r}: Extras is shown, last')

    # 10b. Reloading after MENU_FILE changes updates the model; Extras groups match the Python model
    m = open_menu()
    m.fs[MENU_FILE] = b'4\n'
    read_menu_home(m)
    expect(shown_order(m) == ['Songs', 'Extras'], f'reloading menu_home picks up the new list ({shown_order(m)})')
    for data, shown in ((None, P.DEFAULT_MENU), (b'6502\n', [6, 5, 0, 2]), (b'\n', []), (b'i0\n', [17, 0]), (b'12345\n', P.DEFAULT_MENU),
                        (b'6502-ab\n', [6, 5, 0, 2]), (b'j\n', [CU]), (b'j0-a\n', [CU, 0])):
        m = open_menu(data)
        expect(P.parse_menu(data) == shown and shown_order(m) == [items[i] for i in shown] + ['Extras'], f'saved {data!r}: the model shows {shown}')
    _, _, res = extras_open(None)
    expect(extras_ok(res, None) == '', f'the Extras page: items and group starts match the model ({extras_ok(res, None)})')
    _, _, res = extras_open(b'12345-ab\n')
    expect(extras_ok(res, b'12345-ab') == '', f'the Extras page: turned-off items omitted ({extras_ok(res, b"12345-ab")})')


def arrange_invalid_tests(ctx):
    expect, P = ctx.expect, pod_pages
    entry, on_row, rows0 = addresses()
    default = ['Cover Flow', 'Albums', 'Artists', 'Songs', 'Playlists', 'Extras']
    # 11. Anything invalid is the default list: unknown ids, duplicates, too long, empty, binary, text after the list
    bad = [b'9\n', b'0129\n', b'00\n', b'01234567801\n', b'0123456789\n', b'', b'01 2\n', b'01\n\n',
           # 'x' was the Extras row's character: unknown now, so an old file with it is invalid (no compatibility)
           b'x1\n', b'1x2\n', b'123456x\n', b'123456x', b'123456xx\n', b'xx', b'x\nx', b'x\n', b'x\n\n', b'0x1', b'123456x ', b'123456 x', b'X', b'012345678abcdefghix\n',
           b'012345678abcdefghi0x\n', b'0123456789abcdefghx\n', b'x0\n', b'0x0\n', b'\nx', b'\n\n', b'0\r\n',
           b'0123456780123456', b'a' * 200, bytes(range(256)), b'01\x002\n', b'0123456789012345678901234567890123456789\n', b'0' * 1000000,
           # the item characters: unknown ones, duplicates, an uppercase letter, one too many, over the file cap
           b'ihgfedcba876543210\n\n', b'q\n', b'pp\n', b'oo\n', b'mm\n', b'm0m\n', b'aa\n', b'A\n', b'0a0\n', b'012345678abcdefghijkoo\n', b'012345678abcdefghijk0\n', b'012345678abcdefghijklmm\n', b'012345678abcdefghija\n',
           b'012345678abcdefghij\n\n', b'0123456789abcdefgh\n', b'z', b'0123456789abcdefghijklmn', b'0123456789abcdefghijklm', b'0123456789abcdefghijklmn',
           # the turned-off part: '-' once, no id in both parts, and Settings (j) never in it
           b'1-2-3\n', b'1--2\n', b'--', b'--\n', b'-\n-', b'1-1\n', b'1-21\n', b'12-1', b'0-0', b'-j\n', b'1-j\n', b'12345-j\n', b'1-2j\n', b'j-j', b'-1-\n', b'1-2\n\n',
           b'1-2 \n', b'1-x\n', b'1-9\n', b'-0123456789', b'012345678-abcdefghij\n', b'012345678-abcdefgh0\n', b'0123456-abcdefghij1\n', b'012345678-abcdefghi-\n',
           b'0123456789-abcdefghij', b'012345678abcdefghi-j\n', b'012345678abcdefghij-\n\n']
    for data in bad:
        m = open_menu(data, count=PERF)
        expect(shown_order(m) == default and P.parse_menu(data) == P.DEFAULT_MENU
               and P.parse_menu_full(data) == (P.DEFAULT_MENU, []), f'saved {data[:20]!r} ({len(data)} bytes): the default menu, nothing turned off')
        if PERF: expect(m.icount < 200000, f'saved {len(data)} bytes: read is bounded, the open stays cheap ({m.icount} instructions)')
        _, ex, _ = extras_open(data)
        expect(ex == DEF_EXTRAS, f'saved {data[:20]!r}: the default Extras page, nothing turned off ({ex})')


def arrange_model_tests(ctx):
    expect, P = ctx.expect, pod_pages
    # the Python model of the parser (tools/pod_pages.py parse_menu_full, which the docs and previews use) agrees with the payload, for the
    # menu and for what the Extras page lists
    import random
    rnd = random.Random(7)
    for _ in range(400):
        n = rnd.choice((0, 1, 2, 5, 9, 10, 11, 15, 16, 17, 18, 19, 20, 21, 22, 23, 24, 25, 26))
        pool = b'0123456789\n -jxA' if rnd.random() < 0.3 else (P.ID_CHARS + '-').encode() if rnd.random() < 0.5 else b'012345678'
        data = bytes(rnd.choice(pool) for _ in range(n))
        if rnd.random() < 0.5:   # a valid-looking permutation with at most one '-', so the accepted case is exercised too
            ids = list(P.ID_CHARS.encode()); rnd.shuffle(ids); ids = ids[:rnd.randrange(0, len(P.ID_CHARS) + 1)]
            ids.insert(rnd.randrange(0, len(ids) + 1), ord('-')) if rnd.random() < 0.8 else None
            data = bytes(ids) + rnd.choice((b'', b'\n'))
        ids, off = P.parse_menu_full(data)
        m = open_menu(data)
        want = [P.MENU.rows[i].label for i in ids] + ['Extras']
        if shown_order(m) != want: expect(False, f'parser model differs for {data!r}: {shown_order(m)} vs {want}'); break
        mx, ex, res = extras_open(data)
        want = [P.ITEMS[i].label for i in P.EXTRAS_ORDER if i != P.SETTINGS_ID and i not in ids and i not in off]
        if ex != want: expect(False, f'parser model differs for the Extras page, {data!r}: {ex} vs {want}'); break
        err = extras_ok(res, data)
        if err: expect(False, f'Extras page, saved {data!r}: {err}'); break
    else: expect(True, 'the payload reads 400 random lists as the Python model does (the menu and the Extras page with its groups)')
    expect(P.parse_menu(b'0123456\n') == list(range(7)) == P.parse_menu(b'0123456') and P.parse_menu(b'0e8a\n') == [0, 13, 8, 9]
           and P.parse_menu(b'012345678abcdefghi\n') == list(range(18)) and P.parse_menu(b'012345678abcdefghijk\n') == list(range(20)) and P.parse_menu(b'012345678abcdefghijkl\n') == list(range(21)) and P.parse_menu(b'012345678abcdefghijklm\n') == list(range(22)) and P.parse_menu(b'012345678abcdefghijklmn\n') == list(range(23)) and P.parse_menu(b'012345678abcdefghijklmno\n') == list(range(24)) and P.parse_menu(b'012345678abcdefghijklmnop\n') == list(range(25)) and P.parse_menu(b'm\n') == [21] and P.parse_menu(b'n\n') == [22] and P.parse_menu(b'o\n') == [23] and P.parse_menu(b'p\n') == [24]
           and P.parse_menu(b'0j\n') == [0, 18] and P.parse_menu(b'x\n') == P.DEFAULT_MENU,
           'the Python model: ids 0..8 use digits and ids 9..24 use a..p, preserving Settings and existing items; x is unknown')
    expect(P.OFF_CHAR == '-' and P.DEFAULT_OFF == [] and P.format_menu(P.DEFAULT_MENU) == '12345\n' and P.format_menu(P.DEFAULT_MENU, P.DEFAULT_OFF) == '12345\n'
           and P.parse_menu_full(b'12345\n') == (P.DEFAULT_MENU, []) and P.parse_menu_full(b'12345') == (P.DEFAULT_MENU, []) and P.parse_menu_full(None) == (P.DEFAULT_MENU, [])
           and P.parse_menu_full(b'\n') == ([], []) and P.parse_menu_full(b'-\n') == ([], []) and P.parse_menu_full(b'0ea\n') == ([0, 13, 9], [])
           and P.parse_menu_full(b'12345-ab\n') == (P.DEFAULT_MENU, [9, 10]) and P.parse_menu_full(b'0-1') == ([0], [1]) and P.parse_menu_full(b'-0\n') == ([], [0])
           and P.parse_menu_full(b'0-j\n') == (P.DEFAULT_MENU, []) and P.parse_menu_full(b'0-1-2\n') == (P.DEFAULT_MENU, []) and P.parse_menu_full(b'0-0\n') == (P.DEFAULT_MENU, [])
           and P.format_menu([1, 2, 3], [10, 9]) == '123-ab\n' and P.format_menu([1], [17, 0, 13]) == '1-0ei\n'
           and P.format_menu([], []) == '\n' and P.format_menu(list(range(25))) == '012345678abcdefghijklmnop\n'
           and len(P.format_menu(list(range(10)), list(range(10, 18)) + [19, 20, 21, 22, 23, 24])) < P.MENU_FILE_MAX and len(P.format_menu([], list(range(18)) + [19, 20, 21, 22, 23, 24])) < P.MENU_FILE_MAX,
           'the Python model: "<shown>[-<off>]", the default 12345, the off part in the Extras order, Settings never off, the longest list fits the file cap')
    m = open_menu(b'0\n'); m.fs[MENU_FILE] = b'0\n'
    expect(m.fs[MENU_FILE] == b'0\n', 'a valid list is never rewritten by reading it')
    m = open_menu(b'nmlkjihgfedcba876543210\n', count=PERF)
    if PERF: expect(m.icount < 200000, f'the longest valid list: arranging twenty-five rows stays cheap ({m.icount} instructions)')
    m = open_menu(b'876543210-abcdefghi\n', count=PERF)
    if PERF: expect(m.icount < 200000, f'a long list with a long off part: loading stays cheap ({m.icount} instructions)')


def arrange_extras_tests(ctx):
    expect, P = ctx.expect, pod_pages
    _, on_row, rows0 = addresses()
    items = [r.label for r in P.ITEMS]
    default = ['Cover Flow', 'Albums', 'Artists', 'Songs', 'Playlists', 'Extras']
    ROW_H = pod_ui.ROW_H
    CU = P.SETTINGS_ID
    # 12. Extras: every item the menu does not show, in the fixed five-group order (pod_pages.EXTRAS_GROUPS), Settings never listed.
    hdr_h = P.HDR_H
    full = EXTRAS_PLAY + EXTRAS_LIB + EXTRAS_COLL + EXTRAS_STREAM + EXTRAS_TOOLS
    expect(P.EXTRAS_GROUPS == tuple(zip(EXTRAS_TITLES, map(tuple, (EXTRAS_PLAY, EXTRAS_LIB, EXTRAS_COLL, EXTRAS_STREAM, EXTRAS_TOOLS)))) and P.EXTRAS_TITLES == EXTRAS_TITLES
           and sorted(full + ['Settings']) == sorted(items) and [items[i] for i in P.EXTRAS_ORDER] == full + ['Settings'] and 0 < hdr_h < ROW_H
           and [P.EXTRAS_GROUP_OF[i] for i in P.EXTRAS_ORDER] == [0] * 3 + [1] * 12 + [2] * 5 + [3] * 2 + [4] * 2 + [5] and P.EXTRAS_GROUP_OF[CU] == len(P.EXTRAS_GROUPS),
           f'the Extras order is Play, Library, Collections, Streaming, Tools, each item once, in the written order, then Settings (in no group) ({[items[i] for i in P.EXTRAS_ORDER]})')
    left = lambda shown: [x for x in full if x not in shown]
    m, order, res = extras()
    want_ex = left([items[i] for i in P.DEFAULT_MENU])
    expect(order == want_ex == DEF_EXTRAS, f'default: Now Playing, Shuffle (Play), Genres, Composers, Folders (Library), the collections, the Tools; no Settings ({order})')
    err = extras_ok(res, None)
    expect(not err and res[1] == [(0, 0), (1, 3), (2, 10), (3, 15), (4, 17)], f'default: five groups and their start indices match the model ({err}, {res[1]})')
    m, order, res = extras(b'\n')
    expect(order == full, 'every item hidden: the twenty-four but Settings are in Extras, in the fixed order')
    m, order, res = extras(b'012345678\n')
    expect(order == left(items[:9]) and not (set(range(9)) & set(res[0])), 'Genres and Folders in the menu too: Extras is the other nine')
    m, order, res = extras(b'0345\n')
    expect(order == left([items[i] for i in (0, 3, 4, 5)]), f'a hidden item is in Extras whatever order it had: {order}')
    m, order, res = extras(b'zz')
    expect(order == DEF_EXTRAS, 'an invalid list: the default split')
    # an Extras item shown in the menu leaves the Extras page; the rest stay, in order
    m, order, res = extras(b'0123456ad\n')
    want_ex = left(items[:7] + ['Favorites', 'Most Played'])
    expect(order == want_ex and 9 not in res[0] and 12 not in res[0] and extras_ok(res, b'0123456ad\n') == '',
           f'Favorites and Most Played shown in the menu leave Extras, the others in place ({order})')
    m, order, res = extras(b'012345678abcdefghiklmnop\n')
    expect(order == [] and res == ([], []), 'every item but Settings shown in the menu: Extras is empty (Settings is never listed)')
    m, order, res = extras(b'012345678abcdefghijklmnop\n')
    expect(order == [] and res == ([], []), 'every item shown in the menu: Extras is empty (its menu row stays)')
    m, order, res = extras(b'i0\n')
    expect(order == left(['CD Ripper', 'Now Playing']), f'a shown last tile and a shown first item both leave Extras ({order})')
    m, order, res = extras(b'j\n')
    expect(order == full, f'Settings alone in the menu: Extras has the other twenty-four ({order})')
    # Settings hidden from the menu (the default) is not on Extras either
    m, order, res = extras(b'123456\n')
    expect(order == [x for x in DEF_EXTRAS if x != 'Shuffle'] and CU not in res[0],
           f'Settings hidden from the menu is not on the Extras page ({order})')
    mm = open_menu(b'123456\n')
    expect(shown_order(mm) == default[:5] + ['Shuffle', 'Extras'], 'and the menu then ends with the Shuffle, Extras rows')
    # the items turned off ('-' part) are not on the Extras page; the others in the fixed order
    m, order, res = extras(b'123456-ab\n')
    expect(order == [x for x in DEF_EXTRAS if x not in ('Shuffle', 'Favorites', 'Recently Added')] and 9 not in res[0] and 10 not in res[0],
           f'Favorites and Recently Added turned off: not listed; Settings not listed either ({order})')
    m, order, res = extras(b'12345j-ab\n')
    expect(order == [x for x in DEF_EXTRAS if x not in ('Settings', 'Favorites', 'Recently Added')] and extras_ok(res, b'12345j-ab') == '', f'the same with Settings shown ({order})')
    m, order, res = extras(b'-' + P.ID_CHARS.replace('j', '').encode() + b'\n')
    expect(order == [] and res == ([], []), 'every item but Settings turned off (nothing shown): Extras is empty')
    m, order, res = extras(b'0-0\n')
    expect(order == DEF_EXTRAS, 'an item both shown and off is invalid: the default menu, nothing off')
    m, order, res = extras(b'0-j\n')
    expect(order == DEF_EXTRAS, 'Settings in the off part is invalid: the default menu, nothing off')
    m, order, res = extras(b'12-ab\n')
    expect('Favorites' not in order and 'Now Playing' in order and 'Settings' not in order, f'a file with an off part: the shown items are not on Extras either way ({order})')
    for data in (None, b'\n', b'0123456ad\n', b'3\n', b'3-0a\n'):
        _, _, res = extras(data)
        err = extras_ok(res, data)
        expect(not err, f'saved {data!r}: Extras items and groups match the model ({err})')
    # no item is ever in neither place, in any saved list without a turned-off part
    for data in (None, b'\n', b'8\n', b'0123\n', b'87654321\n', b'0123456\n', b'a\n', b'ie0\n', b'j\n', b'0123456abcdefghi\n', b'012345678abcdefghi\n', b'012345678abcdefghij\n'):
        mm = open_menu(data)
        _, ex_order, _ = extras(data)
        in_menu = set(shown_order(mm)) - {'Extras'}
        expect(in_menu | set(ex_order) >= set(items) - {'Settings'} and not in_menu & set(ex_order), f'saved {data!r}: every item is in exactly one of the menu and Extras')
    # a tap on a hidden item's row in Extras does what the menu row would
    rows_x = PSYMS[f'pod_rows_{P.EXTRAS_PAGE_INDEX}']
    for i, r in enumerate(P.ITEMS):
        m = Machine()
        m.call(on_row, a0=rows_x + 12 * i)
        mm = Machine()
        mm.call(on_row, a0=rows0 + 12 * i)
        expect([c for c in m.calls if c[0] != 'widget_on'] == [c for c in mm.calls if c[0] != 'widget_on'], f'Extras > {r.label} acts as the menu row')


def settings_tests(ctx):
    expect, P = ctx.expect, pod_pages
    _, on_row, rows0 = addresses()
    S = P.SETTINGS_PAGE
    rows_s = PSYMS[f'pod_rows_{P.SETTINGS_PAGE_INDEX}']
    cf_i = next(i for i, r in enumerate(S.rows) if r.action == P.ACT_PAGE and r.arg == P.LIBRARY_PAGE_INDEX)
    settings_i = next(i for i, r in enumerate(P.MENU.rows) if r.action == P.ACT_PAGE and r.arg == P.SETTINGS_PAGE_INDEX)

    def open_settings():
        m = Machine()
        m.widgets = {n: 0x30000000 + 0x100 * i for i, n in enumerate(
            ['btn_return', 'btn_backtoplayer'] + [f'pod_row{i}' for i in range(len(S.rows))])}
        m.call(on_row, a0=rows0 + 12 * settings_i, count=3000000)
        return m

    # 15. Settings (cards): the stock Wi-Fi and Bluetooth pages, our pages, Playback (EQ, Continue Playing, the stock list), System (Display, Accent, Keyboards, About, the stock list), Developer
    expect([r.label for r in S.rows] == ['Wi-Fi', 'Bluetooth', 'Network Services', 'Home Screen', 'Library', 'Now Playing', 'EQ', 'Playback Settings',
                                         'General', 'Display', 'Appearance', 'Buttons & Power', 'Battery', 'All System Settings', 'Developer'],
           'the Settings page lists Wi-Fi, Bluetooth, Network Services, Home Screen, Library, Now Playing, EQ, Playback Settings, General, Display, Appearance, Buttons & Power, Battery, All System Settings, Developer')
    pb = next(r for r in S.rows if r.label == 'Playback Settings'); ss = next(r for r in S.rows if r.label == 'All System Settings')
    expect((pb.action, pb.arg) == (P.ACT_PAGE, P.PLAYSET_PAGE_INDEX) and (ss.action, ss.arg) == (P.ACT_HOME, P.HOME_SYSSET),
           'Playback Settings opens our page, All System Settings the stock list')
    expect([r.label for r in P.HOMESET_PAGE.rows]== ['Main Menu', 'Sections', 'Extras', 'Regenerate Daily Mix'] and P.HOMESET_PAGE.title == 'Home Screen', 'Home Screen has Main Menu, Sections, Extras and Regenerate Daily Mix (no switches)')
    # Settings > Home Screen > Sections: page metadata (UI moved to LVGL)
    SC, sec_row = P.SECTIONS_PAGE, next(r for r in P.HOMESET_PAGE.rows if r.label == 'Sections')
    expect(P.PAGES[P.SECTIONS_PAGE_INDEX] is SC and (sec_row.action, sec_row.arg) == (P.ACT_PAGE, P.SECTIONS_PAGE_INDEX) and P.PAGE_ORDER[-2] == SC.key and SC.kind == 'sections' and SC.rows == [] and SC.title == 'Sections',
           'the Home Screen page\'s Sections row opens the page, the last in PAGE_ORDER but the LVGL trial')
    expect(P.SECTIONS_ROWS == ['Daily Mix', 'Recent Albums', 'Listening Stats'] and P.SECTIONS_TITLES == ['Below the Menu'],
           'the Sections page metadata has Daily Mix, Recent Albums and Listening Stats under Below the Menu')
    ex_r, cu_r = len(P.ITEMS), P.SETTINGS_ID
    expect(P.MENU.rows[cu_r].label == 'Settings' and (P.MENU.rows[cu_r].action, P.MENU.rows[cu_r].arg) == (P.ACT_PAGE, P.SETTINGS_PAGE_INDEX)
           and P.MENU.rows[ex_r].label == 'Extras' and P.MENU.rows[-1] is P.MENU.rows[ex_r], 'the menu\'s Settings row opens the Settings page; Extras is the last row')
    for data in (None, b'\n', b'0123456\n', b'87\n', b'zz', b'ihgfedcba876543210\n', b'012345678abcdefghi\n', b'a\n', b'0123456abcdefghi8\n', b'j\n', b'012345678abcdefghij\n', b'1-a\n'):
        m = open_menu(data)
        ids, _ = P.parse_menu_full(data)
        ord_ = shown_order(m)
        expect(ord_[-1] == 'Extras' and len(ord_) == len(ids) + 1, f'saved {data!r}: the Extras row is shown, right after the shown items')
        expect(('Settings' in ord_) == (cu_r in ids), f'saved {data!r}: Settings is a normal item: shown only when the list shows it')
    m = open_settings()
    expect(('window_open', 'm1plus_lvgl') in m.calls, 'the menu row opens LVGL Settings')

    # 16. Settings > Library: the row opens LVGL Settings
    m = Machine()
    m.call(on_row, a0=rows_s + 12 * cf_i, count=3000000)
    expect(('window_open', 'm1plus_lvgl') in m.calls, 'the Library row on the Settings page opens LVGL Settings')
    library_tests(ctx, on_row)
    keyboards_tests(ctx, on_row, rows_s)
    region_row_tests(ctx, on_row, rows_s)
    pcsearch_row_tests(ctx, on_row, rows_s)
    pcdel_row_tests(ctx, on_row, rows_s)
    pcdir_row_tests(ctx, on_row, rows_s)
    azswitch_row_tests(ctx, on_row, rows_s)
    assplit_tests(ctx, on_row)
    assplit_tests(ctx, on_row, genres=True)


def assplit_tests(ctx, on_row, genres=False):
    """Settings > Library > Split Artists and Split Genres (docs/modules/settings.md, artists.md "Split index" and "Split Genres"): the Library row (a value, On or Off) opens the page; its switch and its
    separator switches (ten for Artists, the five punctuation ones for Genres: a mask bit outside them is dropped) write /mnt/data/m1plus/library-artist-split (library-genre-split) atomically ("m<mask>" on, "o<mask>" off, the mask kept); a failed save
    changes nothing. Artists default to semicolon, slash, ampersand and feat. (0x17), Genres to the semicolon alone (1)."""
    expect, P = ctx.expect, pod_pages
    NAME, FNAME, PG, PGI, ACT_PG, ACT_SW, SEPS, MASK, DEF, NOTE, FIRST, BITS = (('Split Genres', 'library-genre-split', P.GSPLIT_PAGE, P.GSPLIT_PAGE_INDEX, P.ACT_GSPAGE, P.ACT_GSPLIT, P.GSSEP_ACTIONS, 'gs_mask', 1, P.GSPLIT_NOTE, 199, (0, 1, 2, 3, 7))
                                                                                if genres else ('Split Artists', 'library-artist-split', P.ASPLIT_PAGE, P.ASPLIT_PAGE_INDEX, P.ACT_ASPAGE, P.ACT_ASPLIT, P.ASSEP_ACTIONS, 'as_mask', 0x17, P.ASPLIT_NOTE, 174, tuple(range(10))))
    LABELS, ALL = [(';', '/', '&', ',', 'feat.', 'vs.', 'x', '+', 'with', 'and')[k] for k in BITS], sum(1 << k for k in BITS)   # (Genres: the five punctuation separators, mask 0x8f)
    FILE = '/mnt/data/m1plus/' + FNAME
    L, S = P.LIBRARY_PAGE, PG
    l_i = next(i for i, r in enumerate(L.rows) if r.action == ACT_PG)
    sw_i = [i for i, r in enumerate(S.rows) if r.action == ACT_SW][0]
    sep_i = [i for i, r in enumerate(S.rows) if r.action in SEPS]
    layout = [type(x).__name__ + (':' + x.label if isinstance(x, P.Row) else '') for x in S.layout]
    expect((L.rows[l_i].label, L.rows[l_i].arg, P.row_kind(L.rows[l_i])) == (NAME, PGI, 'value') and P.VALUE_INIT[ACT_PG] == 'Off' and P.PAGES[PGI] is S
           and layout == [f'Row:{NAME}', 'Hdr', *[f'Row:{x}' for x in LABELS], 'Note'] and [S.rows[i].label for i in sep_i] == LABELS
           and all(P.row_kind(S.rows[i]) == 'switch' for i in [sw_i] + sep_i) and FNAME in P.SETTING_FILES and len(set(SEPS)) == len(BITS),
           f'Library > {NAME} is a value row opening a page of the switch, a Separators header, its separator switches ({" ".join(LABELS)}) in bit order and a note; the file is among the Settings Files')

    def mk(saved=None):
        m = Machine()
        if saved is not None: m.fs[FILE] = saved
        return m

    sw_get = lambda m, act: m.call(PSYMS['pod_switch_get'], a0=act, count=2000000)
    sw_tog = lambda m, act: m.call(PSYMS['pod_switch_toggle'], a0=act, count=2000000)

    d = SEPS
    for saved, on, mask in ((None, 0, DEF), (b'0\n', 0, DEF), (b'1\n', 1, DEF), (b'm5\n', 1, 5), (b'o5\n', 0, 5), (b'm0\n', 1, 0), (b'm9999999\n', 1, ALL & 9999999), (b'm1023\n', 1, ALL), (b'x', 0, DEF)):
        m = mk(saved)
        got = [sw_get(m, act) for act in SEPS]
        expect(sw_get(m, ACT_SW) == on and got == [int(bool(mask >> k & 1)) for k in BITS],
               f'saved {saved!r}: the switch is {"on" if on else "off"}, the separators show mask {mask:#x}')
        expect(m.call(PSYMS[MASK], count=2000000) == (mask if on else 0), f'saved {saved!r}: {MASK} is {mask if on else 0:#x}')
    m = mk()
    expect(sw_tog(m, ACT_SW) == 1 and m.fs.get(FILE) == f'm{DEF}\n'.encode() and FILE + '.tmp' not in m.fs and ('rename', FILE + '.tmp', FILE) in m.calls and ('fsync', '/mnt/data/m1plus') in m.calls
           and sw_get(m, ACT_SW) == 1 and m.call(PSYMS[MASK], count=2000000) == DEF, 'the switch on writes the default mask atomically')
    r3 = sw_tog(m, SEPS[3])
    A = DEF | 8; B = A ^ 1   # (comma on, then semicolon flipped)
    on3 = r3 == 1 and m.fs.get(FILE) == f'm{A}\n'.encode()
    sw_tog(m, SEPS[0])
    expect(on3 and m.fs.get(FILE) == f'm{B}\n'.encode() and sw_get(m, SEPS[0]) == (B & 1) and m.call(PSYMS[MASK], count=2000000) == B, 'a separator switch flips its bit: comma on, semicolon flipped')
    expect(sw_tog(m, ACT_SW) == 0 and m.fs.get(FILE) == f'o{B}\n'.encode() and m.call(PSYMS[MASK], count=2000000) == 0, 'the switch off writes o<mask> (the mask kept)')
    expect(sw_tog(m, ACT_SW) == 1 and m.fs.get(FILE) == f'm{B}\n'.encode() and m.call(PSYMS[MASK], count=2000000) == B, 'and on again brings the mask back')
    m = mk(b'm5\n'); m.fail.add(('write', FILE + '.tmp'))
    r_sep = sw_tog(m, SEPS[1])
    r_sw = sw_tog(m, ACT_SW)
    expect(r_sep == 0xffffffff and r_sw == 0xffffffff and m.fs.get(FILE) == b'm5\n' and FILE + '.tmp' not in m.fs and m.call(PSYMS[MASK], count=2000000) == 5, 'a failed save changes neither the file nor the switches')
    expect(d == tuple(FIRST + k for k in BITS) and all(pod_i18n.TEXT[k][pod_i18n.table_for(loc)] for k in (NAME, 'Separators', NOTE) for loc in pod_i18n.LOCALES), 'the page texts are translated in every language')


def mainmenu_section(ctx):
    expect, P = ctx.expect, pod_pages
    _, on_row, _ = addresses()
    rows_me = PSYMS[f'pod_rows_{P.HOMESET_PAGE_INDEX}']
    mm_i = next(i for i, r in enumerate(P.HOMESET_PAGE.rows) if r.action == P.ACT_PAGE and r.arg == P.MENUCFG_PAGE_INDEX)
    # 17. The Main Menu row (on Menu & Extras) opens the customise page (the generic page open: navbar bound, no row table)
    m = Machine()
    m.widgets = {n: 0x30000000 + 0x100 * i for i, n in enumerate(['btn_return', 'btn_backtoplayer'])}
    m.call(on_row, a0=rows_me + 12 * mm_i, count=3000000)
    expect(('window_open', P.MENUCFG_PAGE.key) in m.calls and P.MENUCFG_PAGE.rows == [], 'the Main Menu row opens the Main Menu page')
    mainmenu_tests(ctx, on_row, rows_me, mm_i)


def extrascfg_section(ctx):
    _, on_row, _ = addresses()
    extrascfg_tests(ctx, on_row, PSYMS[f'pod_rows_{pod_pages.HOMESET_PAGE_INDEX}'])


def extrascfg_tests(ctx, on_row, rows_s):
    """Settings > Extras (m1plus_extrascfg): a mark row per item but Settings, only the items the menu does not show, on = listed on Extras."""
    expect, P = ctx.expect, pod_pages
    n, CU, ROW_H = len(P.ITEMS), P.SETTINGS_ID, pod_ui.ROW_H
    items = [r.label for r in P.ITEMS]
    ids = [i for i in range(n) if i != CU]
    ex_i = next(i for i, r in enumerate(P.HOMESET_PAGE.rows) if r.action == P.ACT_PAGE and r.arg == P.EXTRASCFG_PAGE_INDEX)
    hdr_h, full = P.HDR_H, EXTRAS_PLAY + EXTRAS_LIB + EXTRAS_COLL + EXTRAS_STREAM + EXTRAS_TOOLS
    CFG_DEF = [x for x in DEF_EXTRAS if x != 'Settings']   # the default menu's hidden items, but Settings (no row on this page), in the Extras order
    expect(P.HOMESET_PAGE.rows[ex_i].label == 'Extras' and P.PAGES[P.EXTRASCFG_PAGE_INDEX] is P.EXTRASCFG_PAGE and P.EXTRASCFG_PAGE.kind == 'extrascfg',
           'Home Screen has an Extras row that opens the Settings > Extras page')

    def open_page(data=None):
        m = Machine()
        names = ['btn_return', 'btn_backtoplayer', 'btn_restore', 'pod_scrollview'] + [f'pod_{k}{i}' for k in ('row', 'mark', 'dim') for i in ids] + HDRS
        m.widgets = {x: 0x30000000 + 0x100 * i for i, x in enumerate(names)}
        m.widgets['pod_scrollview'] = m.alloc(0x180)
        if data is not None: m.fs[MENU_FILE] = data
        m.call(on_row, a0=rows_s + 12 * ex_i, count=3000000)
        return m

    def listed(m):
        """(labels of the shown rows top to bottom, {row: y}) as the payload arranged the page."""
        out = {}
        for i in ids:
            h = m.widgets.get(f'pod_row{i}')
            if h is not None and (h, 'visible') in m.props and m.props[(h, 'visible')] and m.props.get((h, 'sensitive'), 1): out[i] = m.props.get((h, 'y'), 0)
        return [items[i] for i, _ in sorted(out.items(), key=lambda kv: kv[1])], out

    def hidden_ok(m):
        """Every row not listed is hidden and insensitive, parked at y 0."""
        _, out = listed(m)
        return all(m.props.get((m.widgets[f'pod_row{i}'], 'visible')) == 0 and m.props.get((m.widgets[f'pod_row{i}'], 'sensitive')) == 0
                   and m.props.get((m.widgets[f'pod_row{i}'], 'y')) == 0 for i in ids if i not in out)

    def switches(m):
        return {i: [c[2] for c in m.calls if c[0] == 'image_base_set_image' and c[1] == m.widgets[f'pod_mark{i}']] for i in ids}

    # opens: the menu's hidden items, in the Extras order, every switch on by default
    m = open_page()
    labels, ys = listed(m)
    expect(('window_open', P.EXTRASCFG_PAGE.key) in m.calls and labels == CFG_DEF and hidden_ok(m) and extras_ok(m, None, cfg=True) == ''
           and sorted(ys.values())[:3] == [hdr_h, hdr_h + ROW_H, hdr_h + 2 * ROW_H], f'default menu: the items it hides, in the Extras order, under their group headers ({labels}, {extras_ok(m, None, cfg=True)})')
    expect([k for k, key, y in extras_state(m, ids)].count('hdr') == 5 and extras_state(m, ids)[-6][:2] == ('hdr', 3) and extras_state(m, ids)[-3][:2] == ('hdr', 4) and len(extras_state(m, ids)) == len(CFG_DEF) + 5,
           'five headers shown: the Streaming and Tools headers too, for their four rows without Settings (which has no row here)')
    expect(all(v == ['selected'] for i, v in switches(m).items() if items[i] in labels) and 'Settings' not in labels,
           'every mark is on (listed on Extras); Settings has no row')
    expect(m.names().count('widget_on') == 2 + len(ids) + 1 + 1 and ('widget_set_prop_int', m.widgets['pod_scrollview'], 'virtual_h', len(labels) * ROW_H + 5 * hdr_h) in m.calls,
           'a click handler per row, the restore button\'s and a destroy handler; the list scrolls over exactly the rows and headers shown')
    expect(len([c for c in m.calls if c[0] == 'widget_restack']) == len(ids) + len(HDRS), 'the rows and the headers are restacked in display order, the hidden ones last (extras_ok)')
    m = open_page(b'\n')
    expect(listed(m)[0] == [x for x in full if x != 'Settings'] and len(listed(m)[0]) == 24 and extras_ok(m, b'\n', cfg=True) == '',
           'nothing shown in the menu: all twenty-four rows (Settings has none)')
    m = open_page(b'012345678abcdefghijklmnop\n')
    expect(listed(m)[0] == [] and hidden_ok(m) and ('widget_set_prop_int', m.widgets['pod_scrollview'], 'virtual_h', 0) in m.calls and extras_state(m, ids) == []
           and extras_ok(m, b'012345678abcdefghijklmnop\n', cfg=True) == '', 'everything shown in the menu: no row and no header')
    import random
    rnd = random.Random(11)
    for _ in range(300):   # random saved lists (valid and not): the page is the Python model's, headers, y positions, stacking and virtual_h
        k = rnd.randrange(0, 22)
        pool = list(P.ID_CHARS); rnd.shuffle(pool)
        data = (''.join(pool[:k]) + ('-' + ''.join(rnd.sample(P.ID_CHARS.replace('j', ''), rnd.randrange(0, 5))) if rnd.random() < 0.5 else '') + chr(10)).encode()
        err = extras_ok(open_page(data), data, cfg=True)
        if err: expect(False, f'Settings > Extras, saved {data!r}: {err}'); break
    else: expect(True, 'the page is the Python model\'s for 300 random saved lists (headers shown iff their group has a row, y positions, stacking, virtual_h)')
    m = open_page(b'012345678abcdefghjklmnop\n')   # everything shown in the menu but CD Ripper: its group's header shows with it, and no other
    expect(extras_ok(m, b'012345678abcdefghjklmnop\n', cfg=True) == '' and listed(m)[0] == ['CD Ripper'] and [t[:2] for t in extras_state(m, ids)] == [('hdr', 4), ('row', 17)],
           'only CD Ripper left: the Tools header and the row')
    m = open_page(b'1-0a\n')
    labels, _ = listed(m)
    sw = switches(m)
    expect(labels[:3] == ['Now Playing', 'Shuffle', 'Pod'] and 'Cover Flow' not in labels and sw[0] == ['unselect'] and sw[9] == ['unselect'] and sw[10] == ['selected'],
           f'a saved list with off items: their marks are off, the others on, the menu\'s items have no row ({labels[:3]})')
    expect(extras_ok(m, b'1-0a\n', cfg=True) == '', 'and the headers, positions and stacking are the model\'s (the turned-off ones still listed here)')
    for bad in (b'1-1\n', b'0-j\n', b'1-2-3\n', b'x\n'):
        m = open_page(bad)
        expect(listed(m)[0] == CFG_DEF and all(v == ['selected'] for i, v in switches(m).items() if items[i] in listed(m)[0]), f'saved {bad!r}: invalid, the default (nothing off)')

    # a tap on a row turns the item off Extras (saved at once, atomically) and on again; Settings hidden from the menu is not on this page
    m = open_page()
    m.click('pod_row9')
    expect(m.fs.get(MENU_FILE) == b'12345-a\n' and ('rename', MENU_TMP, MENU_FILE) in m.calls and ('fsync', '/mnt/data/m1plus') in m.calls and MENU_TMP not in m.fs
           and switches(m)[9] == ['unselect'], f'Favorites off: saved atomically with the off part, the mark follows ({m.fs.get(MENU_FILE)!r})')
    expect(not any(c[0] == 'widget_move' for c in m.calls) and listed(m)[0] == CFG_DEF, 'the row stays where it is (the page does not re-arrange)')
    expect(m.props[(m.widgets['pod_dim9'], 'visible')] == 1 and m.props[(m.widgets['pod_dim10'], 'visible')] == 0, 'an off row is dimmed (its veil shows), the others are not')
    m.click('pod_row0')
    expect(m.fs.get(MENU_FILE) == b'12345-0a\n', f'Now Playing off too: the off part is in the Extras order ({m.fs.get(MENU_FILE)!r})')
    m.click('pod_row9')
    expect(m.fs.get(MENU_FILE) == b'12345-0\n' and switches(m)[9] == ['selected'], 'Favorites on again')
    m.click('pod_row0')
    expect(m.fs.get(MENU_FILE) == b'12345\n' and switches(m)[0] == ['selected'], 'and the last on: no "-" part')
    m.click('pod_row1')   # Cover Flow: shown in the menu, the row is hidden (and insensitive): a stray event changes nothing
    expect(m.fs.get(MENU_FILE) == b'12345\n' and not any(c[0] in ('rename', 'image_base_set_image') for c in m.calls), 'a row of an item the menu shows does nothing')
    m = open_page(b'2301j\n')
    m.click('pod_row10'); m.click('pod_row17')
    expect(m.fs.get(MENU_FILE) == b'2301j-bi\n', f'the shown part and its order are kept ({m.fs.get(MENU_FILE)!r})')
    # the Extras page and the menu follow the file
    _, order, _ = extras_open(m.fs[MENU_FILE])
    expect('Recently Added' not in order and 'CD Ripper' not in order and 'Favorites' in order, f'Extras then omits the two ({order})')
    expect(shown_order(open_menu(m.fs[MENU_FILE])) == ['Albums', 'Artists', 'Now Playing', 'Cover Flow', 'Settings', 'Extras'], 'and the menu is unchanged')
    # Settings hidden from the menu: on the Extras page, never off
    m = open_page(b'123456\n')
    expect(listed(m)[0] == [x for x in CFG_DEF if x != 'Shuffle'] and 'pod_row%d' % CU not in m.widgets, 'Settings hidden from the menu has no row here')
    _, order, _ = extras_open(b'123456-0\n')
    expect('Settings' not in order and 'Now Playing' not in order, f'it is not on the Extras page either ({order})')
    # the navbar's restore button: the confirm, then every item listed on Extras again (the off part gone), the shown menu list untouched, the page laid out again from the top
    ASK = 'Show all items in Extras?'
    import awtk_ui
    nb = awtk_ui.parse(open(ui_asset('m1plus_extrascfg'), 'rb').read()).find('navigationbar_view')
    rb = next((c for c in nb.children if c.name == 'btn_restore'), None)
    expect(rb is not None and (rb.x, rb.w) == (O['NAV_VIEW_X'], O['NAV_VIEW_W']) and rb.get('style:normal:icon') == 'pod_nav_restore' and rb.get('style:pressed:icon') == 'pod_nav_restore_down'
           and nb.find('btn_settings') is None, 'the page has a restore button on the 214 slot (the capsule\'s left cap), its own name, no Settings button')
    saved = b'1245-03ab\n'
    m = open_page(saved); m.props[(m.widgets['pod_scrollview'], 'yoffset')] = 77; m.confirm_yes = False
    m.calls.clear(); m.click('btn_restore')
    expect([c for c in m.calls if c[0] == 'confirm'][0][1] == ASK and m.fs.get(MENU_FILE) == saved and not any(c[0] in ('rename', 'image_base_set_image') for c in m.calls)
           and m.props[(m.widgets['pod_scrollview'], 'yoffset')] == 77, 'No: nothing is written, the page is as it was')
    m.confirm_yes = True; m.calls.clear(); m.click('btn_restore')
    expect(m.fs.get(MENU_FILE) == b'1245\n' and MENU_TMP not in m.fs and m.props[(m.widgets['pod_scrollview'], 'yoffset')] == 0
           and all(v[-1:] == ['selected'] for i, v in switches(m).items() if items[i] in listed(m)[0]) and all(m.props.get((m.widgets[f'pod_dim{i}'], 'visible'), 0) == 0 for i in ids),
           f'Yes: the off part is gone, the shown list is as it was, every mark on and no veil, the list back at the top ({m.fs.get(MENU_FILE)!r})')
    m = open_page(saved); m.confirm_yes = True; m.fail.add(('write', MENU_TMP)); m.calls.clear(); m.click('btn_restore')
    expect(m.fs.get(MENU_FILE) == saved and switches(m)[0][-1:] == ['unselect'] and switches(m)[9][-1:] == ['unselect'] and switches(m)[11][-1:] == ['selected'], 'Yes with a failed save: the file as it was, the marks as they were')
    m = open_page(saved); m.confirm_yes = True; m.click('btn_restore'); m.click('pod_row9')
    expect(m.fs.get(MENU_FILE) == b'1245-a\n', f'and the flags follow the restored list ({m.fs.get(MENU_FILE)!r})')
    # a failed save is undone: the file, the switch and the next tap
    m = open_page(); m.fail.add(('write', MENU_TMP))
    m.click('pod_row9')
    expect(MENU_FILE not in m.fs and MENU_TMP not in m.fs and not any(c[0] == 'image_base_set_image' and c[2] == 'unselect' for c in m.calls), 'a failed write: no file, the mark stays on')
    m.fail.clear()
    m.click('pod_row10')
    expect(m.fs.get(MENU_FILE) == b'12345-b\n', f'and the failed change left no flag behind ({m.fs.get(MENU_FILE)!r})')
    m = open_page(); m.fail.add(('rename', MENU_FILE))
    m.click('pod_row9')
    expect(MENU_FILE not in m.fs and not any(c[0] == 'image_base_set_image' and c[2] == 'unselect' for c in m.calls), 'a failed rename: the same')
    # a page that is not ours is left as it is
    for gone in ('pod_scrollview', 'pod_row5', 'pod_mark12'):
        m = Machine()
        names = ['btn_return', 'btn_backtoplayer', 'pod_scrollview'] + [f'pod_{k}{i}' for k in ('row', 'mark', 'dim') for i in ids]
        m.widgets = {x: 0x30000000 + 0x100 * i for i, x in enumerate(names)}
        m.widgets.pop(gone)
        m.call(on_row, a0=rows_s + 12 * ex_i, count=3000000)
        expect(('window_open', P.EXTRASCFG_PAGE.key) in m.calls and not any(c[0] in ('widget_move', 'widget_set_visible', 'widget_restack') for c in m.calls)
               and m.names().count('widget_on') == 2, f'no {gone}: the page opens as the asset has it, nothing moved or bound')

    # the asset: a stock list of mark rows, one per item but Settings, all on, no handles, no arrows
    path = os.path.join(WORK, UI, P.EXTRASCFG_PAGE.key + '.bin')
    tree = awtk_ui.parse(open(path, 'rb').read())
    rows = [w for w in tree.walk() if w.type == 'list_item']
    expect([r.name for r in rows] == [f'pod_row{i}' for i in ids] and [pod_i18n.shown_english(next(c for c in r.children if c.type == 'hscroll_label')) for r in rows] == [items[i] for i in ids],
           'twenty-one rows pod_row0..17, 19, 20, 21 (no Settings) in the item order')
    SC, MK = O['SG_SEL_COL'], O['SG_MARK']
    expect(all(r.find(f'pod_mark{i}') is not None and r.find(f'pod_mark{i}').get('image') == 'selected' and r.find(f'pod_mark{i}').get('sensitive') == 'false'
               and (r.find(f'pod_mark{i}').w, r.find(f'pod_mark{i}').h) == (MK, MK) and r.find(f'pod_dim{i}') is not None and r.find(f'pod_dim{i}').get('visible') == 'false'
               and r.find('pod_icon') is not None and r.find('pod_icon').x == 16 + SC
               and not [w for w in r.walk() if w.name.startswith(('pod_up', 'pod_switch', 'pod_handle'))] and next(c for c in r.children if c.type == 'hscroll_label').x == 56 + SC
               for i, r in zip(ids, rows)), 'each row: the select mark (on), the hidden veil, the glyph and the label SG_SEL_COL right; no switch, no handle (the order is fixed), no up arrow')
    lv = tree.find('pod_listview')
    expect(lv.type == 'list_view' and lv.children[0].type == 'scroll_view' and tree.find('scroll_bar_m') is not None and lv.y + lv.h == CLIENT_H
           and max(r.y + r.h for r in rows) == len(ids) * ROW_H, 'stock list_view > scroll_view + scroll bar, ending at the window bottom')
    m = Machine()
    for i, r in enumerate([c for c in node(asset_tree(path), 'pod_scrollview').children if c.name.startswith('pod_row')]):
        y = 50 + r.y + r.h // 2
        if y >= CLIENT_H: continue
        for x in (20, 100, 290):
            got = stock_target(m, asset_tree(path), x, y)
            expect(f'pod_row{ids[i]}' in got and not any(g.startswith(('pod_mark', 'pod_dim')) for g in got), f'row {ids[i]}: a touch at x {x} (on the mark too) goes to the row ({got})')
    header_asset_tests(ctx, tree, 'Settings > Extras', 7)
    # an asset without the headers (not ours, or an older one): the rows are arranged as before, one after the other, nothing else touched
    m = Machine()
    names = ['btn_return', 'btn_backtoplayer', 'pod_scrollview'] + [f'pod_{k}{i}' for k in ('row', 'mark', 'dim') for i in ids]
    m.widgets = {x: 0x30000000 + 0x100 * i for i, x in enumerate(names)}
    m.widgets['pod_scrollview'] = m.alloc(0x180)
    m.call(on_row, a0=rows_s + 12 * ex_i, count=3000000)
    labels, ys = listed(m)
    expect(labels == CFG_DEF and sorted(ys.values()) == [k * ROW_H for k in range(len(labels))] and hidden_ok(m)
           and ('widget_set_prop_int', m.widgets['pod_scrollview'], 'virtual_h', len(labels) * ROW_H) in m.calls, 'no headers in the asset: the rows stack from y 0 as before')


def header_asset_tests(ctx, tree, what, hx=14):
    """The section headers of an Extras-style asset (tools/pod_ui.py extras_headers): pod_hdr0..4, plain views HDR_H high holding the group's title as a small grey label, hidden and
    insensitive in the asset, none of them a list_item, and a touch on one reaches no row and not the header."""
    expect, P = ctx.expect, pod_pages
    sv = tree.find('pod_scrollview')
    hdrs = [c for c in sv.children if c.name.startswith('pod_hdr')]
    expect([h.name for h in hdrs] == HDRS and all(h.type == 'view' and h.h == P.HDR_H < pod_ui.ROW_H and h.w == sv.w for h in hdrs), f'{what}: five header views pod_hdr0..4, {P.HDR_H} px high, as wide as the list')
    expect(all(h.get('visible') == 'false' and h.get('sensitive') == 'false' for h in hdrs), f'{what}: the headers start hidden and insensitive')
    expect([pod_i18n.shown_english(h.children[0]) for h in hdrs] == EXTRAS_TITLES and [pod_i18n.key_for(t) for t in EXTRAS_TITLES] == EXTRAS_TITLES,
           f'{what}: they show Play, Library, Collections and Tools (translated by their keys)')
    expect(all(len(h.children) == 1 and h.children[0].type == 'hscroll_label' and h.children[0].get('sensitive') == 'false' and h.children[0].x == hx == (pod_ui.EDIT_HDR_X if hx != 14 else pod_ui.HDR_X)
               and h.children[0].get('style:normal:font_size') == str(pod_ui.HDR_PX) == str(ST.HDR_PX) == '18'
               and h.children[0].get('style:normal:text_color') == pod_ui.HDR_RGB == ST.GREY
               and 0 < h.children[0].y and h.children[0].y + h.children[0].h <= h.h for h in hdrs),
           f'{what}: the caption is the Settings pages\' group caption (box x {hx}, ink at x {hx + 3}: the left of the rows\' glyph ink on Extras, the Settings cards\' left edge on a settings page; 18 px) in the secondary grey, inside the strip, insensitive')
    expect(not [w for h in hdrs for w in h.walk() if w.type in ('list_item', 'image', 'button')], f'{what}: no list_item, chevron, icon or button in a header (no press visual)')
    expect(sv.children[-5:] == hdrs and len([c for c in sv.children if c.name.startswith('pod_row')]) == len(sv.children) - 5, f'{what}: the headers follow the rows')


def keyboards_tests(ctx, on_row, rows_s):
    """Settings > General > Keyboards (m1plus_keyboards): English (on by default, keyboard-english), French (AZERTY) and Chinese (Pinyin) (off by default, keyboard-french and keyboard-pinyin)
    switches in /mnt/data/m1plus; pod_kb_only_on marks the only keyboard on."""
    expect, P = ctx.expect, pod_pages
    K = P.KEYBOARDS_PAGE
    FILE = '/mnt/data/m1plus/keyboard-pinyin'
    EN = '/mnt/data/m1plus/keyboard-english'
    FR = '/mnt/data/m1plus/keyboard-french'
    kb_i = next(i for i, r in enumerate(P.GENERAL_PAGE.rows) if r.action == P.ACT_PAGE and r.arg == P.KEYBOARDS_PAGE_INDEX)
    expect([(r.label, r.action) for r in K.rows] == [('English', P.ACT_KB_EN), ('French (AZERTY)', P.ACT_KB_FR), ('Chinese (Pinyin)', P.ACT_KB_ZH)] and K.title == 'Keyboards' and K.key == 'm1plus_keyboards'
           and P.ACT_KB_EN in P.SWITCH_ACTIONS and P.ACT_KB_FR in P.SWITCH_ACTIONS and P.ACT_KB_ZH in P.SWITCH_ACTIONS and P.PAGES[P.KEYBOARDS_PAGE_INDEX] is K and P.GENERAL_PAGE.rows[kb_i].label == 'Keyboards',
           'Settings has a Keyboards row (after Cassette Mode); its page has three switch rows: English, French (AZERTY) and Chinese (Pinyin)')

    def mk(saved=None, fr=None):
        m = Machine()
        if saved is not None: m.fs[FILE] = saved
        if fr is not None: m.fs[FR] = fr
        return m

    sw_get = lambda m, act: m.call(PSYMS['pod_switch_get'], a0=act, count=2000000)
    sw_tog = lambda m, act: m.call(PSYMS['pod_switch_toggle'], a0=act, count=2000000)
    only_on = lambda m, act: m.call(PSYMS['pod_kb_only_on'], a0=act, count=2000000)

    m = mk()
    expect((sw_get(m, P.ACT_KB_EN), sw_get(m, P.ACT_KB_FR), sw_get(m, P.ACT_KB_ZH)) == (1, 0, 0), 'English is on, French (AZERTY) and Chinese (Pinyin) off with nothing saved')
    expect(only_on(m, P.ACT_KB_EN) == 1 and only_on(m, P.ACT_KB_FR) == 0 and only_on(m, P.ACT_KB_ZH) == 0,
           'English alone is marked only-on; French and Chinese are not')
    expect(FILE not in m.fs and EN not in m.fs, 'reading saves nothing')
    m = mk(fr=b'1\n')
    expect(sw_get(m, P.ACT_KB_EN) == 1 and only_on(m, P.ACT_KB_EN) == 0 and only_on(m, P.ACT_KB_FR) == 0, 'French on too: neither is only-on')
    expect(sw_tog(m, P.ACT_KB_EN) == 0 and m.fs.get(EN) == b'0\n' and ('rename', EN + '.tmp', EN) in m.calls and only_on(m, P.ACT_KB_FR) == 1 and only_on(m, P.ACT_KB_EN) == 0 and m.call(PSYMS['kb_en_setting']) == 0,
           'a toggle turns English off (keyboard-english "0", atomically); French is now the only one on')
    expect(sw_tog(m, P.ACT_KB_EN) == 1 and m.fs.get(EN) == b'1\n' and only_on(m, P.ACT_KB_FR) == 0, 'and on again: French is no longer only-on')
    for data, on in ((b'1\n', 1), (b'1', 1), (b'0\n', 0), (b'', 0), (b'x', 0), (b'11', 0), (b'1x', 0), (b'\n1', 0)):
        expect(sw_get(mk(data), P.ACT_KB_ZH) == on, f'saved {data!r}: the Chinese switch reads {"on" if on else "off"} (exactly "1" or "1\\n" is on, anything else off)')
    m = mk()
    expect(sw_tog(m, P.ACT_KB_ZH) == 1 and m.fs.get(FILE) == b'1\n' and FILE + '.tmp' not in m.fs and ('rename', FILE + '.tmp', FILE) in m.calls and ('fsync', '/mnt/data/m1plus') in m.calls,
           'a toggle turns Chinese (Pinyin) on: written atomically')
    expect(m.call(PSYMS['kb_zh_setting']) == 1, 'kb_zh_setting reads it')
    expect(sw_tog(m, P.ACT_KB_ZH) == 0 and m.fs.get(FILE) == b'0\n' and m.call(PSYMS['kb_zh_setting']) == 0, 'and off again')
    m = mk(b'1\n'); m.fail.add(('write', FILE + '.tmp'))
    expect(sw_tog(m, P.ACT_KB_ZH) == 0xffffffff and m.fs.get(FILE) == b'1\n' and FILE + '.tmp' not in m.fs and m.call(PSYMS['kb_zh_setting']) == 1, 'a failed write changes neither the file nor the switch')
    expect(m.call(PSYMS['kb_zh_setting']) == 1 and Machine().call(PSYMS['kb_zh_setting']) == 0, 'no file: off')
    for data, on in ((b'1\n', 1), (b'1', 1), (b'0\n', 0), (b'', 0), (b'x', 0), (b'11', 0)):
        expect(sw_get(mk(fr=data), P.ACT_KB_FR) == on, f'saved {data!r}: the French switch reads {"on" if on else "off"}')
    m = mk()
    expect(sw_tog(m, P.ACT_KB_FR) == 1 and m.fs.get(FR) == b'1\n' and FR + '.tmp' not in m.fs and ('rename', FR + '.tmp', FR) in m.calls and m.call(PSYMS['kb_fr_setting']) == 1 and FILE not in m.fs,
           'a toggle turns French (AZERTY) on: written atomically into keyboard-french, Chinese untouched')
    expect(sw_tog(m, P.ACT_KB_FR) == 0 and m.fs.get(FR) == b'0\n' and m.call(PSYMS['kb_fr_setting']) == 0, 'and off again')
    for loc in pod_i18n.LOCALES:
        expect(all(pod_i18n.TEXT[k][pod_i18n.table_for(loc)] for k in ('Keyboards', 'English', 'French (AZERTY)', 'Chinese (Pinyin)')), f'the four strings have a text in {loc}')


def region_row_tests(ctx, on_row, rows_s):
    """Settings > Library > Podcasts > Podcast Region (docs/modules/settings.md): pod_value_str / pod_pick_checked / pod_pick_choose for the 35 choices."""
    expect, P = ctx.expect, pod_pages
    import pcregion, timezones
    C, R = P.PCSET_PAGE, P.REGION_PAGE
    FILE = pcregion.FILE
    rg_i = next(i for i, r in enumerate(C.rows) if r.action == P.ACT_REGION)
    layout = [type(x).__name__ + (':' + x.label if isinstance(x, P.Row) else ':' + x.text if hasattr(x, 'text') else '') for x in C.layout]
    expect(C.rows[rg_i].label == 'Podcast Region' and C.rows[rg_i].arg == P.REGION_PAGE_INDEX and P.row_kind(C.rows[rg_i]) == 'value' and P.ACT_REGION in P.VALUE_ACTIONS and P.ACT_REGIONSET in P.CHECK_ACTIONS
           and layout == ['Row:Podcast Discover', 'Row:Auto-Delete Played', 'Note:Removes a downloaded episode after it has finished.', 'str', 'Row:Directory', 'Row:Podcast Region', 'Note:Search words go to the chosen directory.'],
           f'the Podcasts page has the Podcast Discover and Auto-Delete Played switches and their note in the first card, then the Directory and Podcast Region value rows and the note ({layout})')
    ds_i = next(i for i, r in enumerate(C.rows) if r.action == P.ACT_PCSEARCH)
    expect(ds_i == rg_i - 3 and C.rows[ds_i].label == 'Podcast Discover' and P.ACT_PCSEARCH == 34 and P.ACT_PCSEARCH in P.SWITCH_ACTIONS and P.row_kind(C.rows[ds_i]) == 'switch' and (P.ACT_REGION, P.ACT_REGIONSET) == (55, 56)
           and P.SETTING_FILES.index('podcast-online-search') + 1 == P.SETTING_FILES.index('podcast-region') and 'podcast-online-search' not in ' '.join(P.RETIRED_FILES)
           and not [r for p in P.PAGES for r in p.rows if r.label == 'Podcast Search'], 'Podcast Discover (ACT_PCSEARCH 34, file podcast-online-search) is a switch row three above Podcast Region (Auto-Delete Played and Podcast Directory between); its file is a setting file, not a retired one')
    expect(R.title == 'Podcast Region' and R.key == 'm1plus_podcastregion' and P.PAGES[P.REGION_PAGE_INDEX] is R and len(R.rows) == 35 and all(P.row_kind(r) == 'check' for r in R.rows),
           'the picker page is in the page table: 35 check rows')

    def mk(saved=None, lang=None, country='US', zone=timezones.DEFAULT):
        m = Machine()
        if saved is not None: m.fs[FILE] = saved
        m.locale = m.alloc(8); m.u.mem_write(m.locale, country.encode().ljust(3, b'\0') + (lang or 'en').encode().ljust(3, b'\0') + b'\0\0'); m.setword(pod.DATA['TIME_ZONE'][0], zone)
        return m

    def value(m):
        buf = m.alloc(64)
        m.call(PSYMS['pod_value_str'], a0=P.ACT_REGION, a1=P.REGION_PAGE_INDEX, a2=buf, a3=64, count=2000000)
        return m.read_cstr(buf)

    def checks(m): return [m.call(PSYMS['pod_pick_checked'], a0=P.ACT_REGIONSET, a1=i, count=2000000) for i in range(35)]

    def auto_label(m):
        buf = m.alloc(64)
        m.call(PSYMS['pcregion_auto_label'], a0=buf, a1=64, count=2000000)
        return m.read_cstr(buf)

    m = mk()
    expect(value(m) == 'Automatic' and FILE not in m.fs, 'with nothing saved: the value reads Automatic, nothing is written')
    for data, want in ((b'JP\n', 'Japan'), (b'GB', 'UK'), (b'US\n', 'United States'), (b'ZA\n', 'South Africa'), (b'gb\n', 'Automatic'), (b'XX\n', 'Automatic'), (b'', 'Automatic'), (b'JPN', 'Automatic')):
        expect(value(mk(data)) == want, f'saved {data!r}: the value reads {want}')
    expect(checks(m) == [1] + [0] * 34 and FILE not in m.fs, 'with nothing saved: the check is on Automatic')
    expect(auto_label(m) == 'Automatic (United States)' and auto_label(mk(zone=12)) == 'Automatic (UK)' and auto_label(mk(lang='ja', country='JP', zone=12)) == 'Automatic (Japan)' and auto_label(mk(saved=b'FR\n', zone=25)) == 'Automatic (Australia)',
           'the first row names the storefront Automatic gives: the stock zone, London, a Japanese UI, Sydney (the saved France does not change it)')
    for data, row in ((b'AR\n', 1), (b'JP\n', 1 + pcregion.CODES.index('JP')), (b'US\n', 34), (b'XX\n', 0), (b'', 0)):
        expect(checks(mk(data)) == [int(i == row) for i in range(35)], f'saved {data!r}: the check is on row {row}')
    m = mk()
    for k in (1 + pcregion.CODES.index('JP'), 34, 1, 0, 1 + pcregion.CODES.index('GB')):
        expect(m.call(PSYMS['pod_pick_choose'], a0=P.ACT_REGIONSET, a1=k, count=2000000) == k, f'choose {R.rows[k].label} succeeds')
        code_ = pcregion.CODES[k - 1] if k else None
        expect((m.fs.get(FILE) == code_.encode() + b'\n' if code_ else FILE not in m.fs) and TMP_OK(m, FILE) and checks(m) == [int(i == k) for i in range(35)],
               f'choosing {R.rows[k].label}: ' + ('written atomically (a temp file, fsync, rename)' if code_ else 'the file removed') + ', the check follows')
    m = mk(b'FR\n'); m.fail.add(('write', FILE + '.tmp'))
    expect(m.call(PSYMS['pod_pick_choose'], a0=P.ACT_REGIONSET, a1=5, count=2000000) == 0xffffffff and m.fs.get(FILE) == b'FR\n' and FILE + '.tmp' not in m.fs, 'a failed save changes neither the file nor the check')
    for loc in pod_i18n.LOCALES:
        expect(all(pod_i18n.TEXT[k][pod_i18n.table_for(loc)] for k in ('Podcast Region', 'Automatic', 'Podcasts', 'Search words go to the chosen directory.')), f'the row, its choice, its header and its note have a text in {loc}')


def TMP_OK(m, path):
    """The save left no temp file and (when it wrote) renamed it and synced the folder."""
    return path + '.tmp' not in m.fs and (('rename', path + '.tmp', path) in m.calls or path not in m.fs) and (('fsync', '/mnt/data/m1plus') in m.calls or path not in m.fs)


def pcsearch_row_tests(ctx, on_row, rows_s):
    """Settings > Library > Podcasts > Podcast Discover (docs/modules/settings.md): pod_switch_get/toggle and pcsearch_setting."""
    expect, P = ctx.expect, pod_pages
    FILE = '/mnt/data/m1plus/podcast-online-search'

    def mk(saved=None):
        m = Machine()
        if saved is not None: m.fs[FILE] = saved
        return m

    sw_get = lambda m: m.call(PSYMS['pod_switch_get'], a0=P.ACT_PCSEARCH, count=2000000)
    sw_tog = lambda m: m.call(PSYMS['pod_switch_toggle'], a0=P.ACT_PCSEARCH, count=2000000)

    m = mk()
    expect(sw_get(m) == 1 and FILE not in m.fs and m.call(PSYMS['pcsearch_setting'], count=2000000) == 1, 'with nothing saved: the switch is on, nothing is written, the setting reads 1 (the default)')
    for data, on in ((b'1\n', 1), (b'1', 1), (b'0\n', 0), (b'0', 0), (b'', 1), (b'x', 1), (b'1x', 1), (b'00', 1), (b'\n0', 1)):
        expect(sw_get(mk(data)) == on, f'saved {data!r}: the switch reads {"on" if on else "off"}')
    m = mk()
    expect(sw_tog(m) == 0 and m.fs.get(FILE) == b'0\n' and FILE + '.tmp' not in m.fs and ('rename', FILE + '.tmp', FILE) in m.calls and ('fsync', '/mnt/data/m1plus') in m.calls
           and m.call(PSYMS['pcsearch_setting'], count=2000000) == 0, 'a toggle turns it off: "0" written atomically (a temp file, fsync, rename)')
    expect(sw_tog(m) == 1 and m.fs.get(FILE) == b'1\n' and m.call(PSYMS['pcsearch_setting'], count=2000000) == 1, 'and on again: "1"')
    m = mk(b'1\n'); m.fail.add(('write', FILE + '.tmp'))
    expect(sw_tog(m) == 0xffffffff and m.fs.get(FILE) == b'1\n' and FILE + '.tmp' not in m.fs and m.call(PSYMS['pcsearch_setting'], count=2000000) == 1, 'a failed save changes neither the file nor the switch')
    for loc in pod_i18n.LOCALES:
        expect(all(pod_i18n.TEXT[k][pod_i18n.table_for(loc)] for k in ('Podcast Discover', 'Podcasts', 'Search words go to the chosen directory.')), f'the row, its header and its note have a text in {loc}')


def pcdel_row_tests(ctx, on_row, rows_s):
    """Settings > Library > Podcasts > Auto-Delete Played (docs/modules/podcasts.md "Settings rows"): pod_switch_get/toggle and pcdel_setting."""
    expect, P = ctx.expect, pod_pages
    C = P.PCSET_PAGE
    FILE = '/mnt/data/m1plus/podcast-delete-played'
    ds_i = next(i for i, r in enumerate(C.rows) if r.action == P.ACT_PCSEARCH)
    dl_i = next(i for i, r in enumerate(C.rows) if r.action == P.ACT_PCDEL)
    expect(dl_i == ds_i + 1 and C.rows[dl_i].label == 'Auto-Delete Played' and P.ACT_PCDEL == 229 and P.ACT_PCDEL in P.SWITCH_ACTIONS and P.row_kind(C.rows[dl_i]) == 'switch'
           and P.SETTING_FILES.index('podcast-delete-played') == P.SETTING_FILES.index('podcast-region') + 1 and 'podcast-delete-played' not in ' '.join(P.RETIRED_FILES),
           'Auto-Delete Played (ACT_PCDEL 229, file podcast-delete-played) is a switch row under Podcast Discover; its file is a setting file after podcast-region')

    def mk(saved=None):
        m = Machine()
        if saved is not None: m.fs[FILE] = saved
        return m

    sw_get = lambda m: m.call(PSYMS['pod_switch_get'], a0=P.ACT_PCDEL, count=2000000)
    sw_tog = lambda m: m.call(PSYMS['pod_switch_toggle'], a0=P.ACT_PCDEL, count=2000000)
    setting = lambda m: m.call(PSYMS['pcdel_setting'], count=2000000)

    m = mk()
    expect(sw_get(m) == 0 and FILE not in m.fs and setting(m) == 0, 'with nothing saved: the switch is off, nothing is written, the setting reads 0 (the default)')
    for data, on in ((b'1\n', 1), (b'1', 1), (b'0\n', 0), (b'', 0), (b'x', 0), (b'11', 0)):
        expect(sw_get(mk(data)) == on, f'saved {data!r}: the switch reads {"on" if on else "off"}')
    m = mk()
    expect(sw_tog(m) == 1 and m.fs.get(FILE) == b'1\n' and FILE + '.tmp' not in m.fs and ('rename', FILE + '.tmp', FILE) in m.calls and setting(m) == 1, 'a toggle turns it on: "1" written atomically')
    expect(sw_tog(m) == 0 and m.fs.get(FILE) == b'0\n' and setting(m) == 0, 'and off again: "0"')
    m = mk(b'0\n'); m.fail.add(('write', FILE + '.tmp'))
    expect(sw_tog(m) == 0xffffffff and m.fs.get(FILE) == b'0\n' and setting(m) == 0, 'a failed save changes neither the file nor the switch')
    for loc in pod_i18n.LOCALES:
        expect(all(pod_i18n.TEXT[k][pod_i18n.table_for(loc)] for k in ('Auto-Delete Played', 'Removes a downloaded episode after it has finished.')), f'the row and its note have a text in {loc}')


def pcdir_row_tests(ctx, on_row, rows_s):
    """Settings > Library > Podcasts > Podcast Directory (docs/modules/podcasts.md "Podcast Directory"): pod_value_str, pod_pick_checked/choose, pcdir_setting/index/set."""
    expect, P = ctx.expect, pod_pages
    C, D = P.PCSET_PAGE, P.PCDIR_PAGE
    FILE = '/mnt/data/m1plus/podcast-directory'
    ds_i = next(i for i, r in enumerate(C.rows) if r.action == P.ACT_PCSEARCH)
    dr_i = next(i for i, r in enumerate(C.rows) if r.action == P.ACT_PCDIR)
    expect(P.ACT_PCDIR == 137 and P.ACT_PCDIRSET == 138 and dr_i == ds_i + 2 and C.rows[dr_i].label == 'Directory' and C.rows[dr_i].arg == P.PCDIR_PAGE_INDEX and P.row_kind(C.rows[dr_i]) == 'value'
           and P.ACT_PCDIR in P.VALUE_ACTIONS and P.ACT_PCDIRSET in P.CHECK_ACTIONS and P.PAGES[P.PCDIR_PAGE_INDEX] is D
           and [getattr(P, n) for n in dir(P) if n.startswith('ACT_') and isinstance(getattr(P, n), int)].count(137) == 1 and [getattr(P, n) for n in dir(P) if n.startswith('ACT_') and isinstance(getattr(P, n), int)].count(138) == 1
           and 'podcast-directory' in P.SETTING_FILES and 'podcast-directory' not in ' '.join(P.RETIRED_FILES) and 'podcast-index' not in P.SETTING_FILES,
           'Podcast Directory (ACT_PCDIR 137, ACT_PCDIRSET 138, file podcast-directory) is a value row under Podcast Discover opening its picker; its file is a setting file, not a retired one')
    expect(D.title == 'Podcast Directory' and D.key == 'm1plus_podcastdirectory' and [(r.label, r.action, r.arg) for r in D.rows] == [('Apple Podcasts', P.ACT_PCDIRSET, 0), ('Podcast Index', P.ACT_PCDIRSET, 1)]
           and all(P.row_kind(r) == 'check' for r in D.rows), 'the picker has two check rows: Apple Podcasts, Podcast Index')

    def mk(saved=None):
        m = Machine()
        if saved is not None: m.fs[FILE] = saved
        return m

    def value(m):
        buf = m.alloc(64)
        m.call(PSYMS['pod_value_str'], a0=P.ACT_PCDIR, a1=P.PCDIR_PAGE_INDEX, a2=buf, a3=64, count=2000000)
        return m.read_cstr(buf)

    checks = lambda m: [m.call(PSYMS['pod_pick_checked'], a0=P.ACT_PCDIRSET, a1=i, count=2000000) for i in range(2)]

    m = mk()
    expect(value(m) == 'Apple Podcasts' and FILE not in m.fs and m.call(PSYMS['pcdir_setting'], count=2000000) == 0 and m.call(PSYMS['pcdir_index'], count=2000000) == 0, 'with nothing saved: the value reads Apple Podcasts, nothing is written, the setting is 0 (the default)')
    for data, want in ((b'1\n', 'Podcast Index'), (b'1', 'Podcast Index'), (b'0\n', 'Apple Podcasts'), (b'', 'Apple Podcasts'), (b'x', 'Apple Podcasts'), (b'11', 'Apple Podcasts'), (b'\n1', 'Apple Podcasts')):
        expect(value(mk(data)) == want, f'saved {data!r}: the value reads {want}')
    expect(checks(m) == [1, 0] and FILE not in m.fs, 'with nothing saved: the check is on Apple Podcasts')
    for data, want in ((b'1\n', [0, 1]), (b'0\n', [1, 0]), (b'', [1, 0]), (b'x', [1, 0])):
        expect(checks(mk(data)) == want, f'saved {data!r}: the checks are {want}')
    m = mk()
    expect(m.call(PSYMS['pod_pick_choose'], a0=P.ACT_PCDIRSET, a1=1, count=2000000) == 1 and m.fs.get(FILE) == b'1\n' and TMP_OK(m, FILE) and checks(m) == [0, 1] and m.call(PSYMS['pcdir_index'], count=2000000) == 1, 'choosing Podcast Index: "1" written atomically (a temp file, fsync, rename), the check follows, the setting reads Podcast Index')
    expect(m.call(PSYMS['pod_pick_choose'], a0=P.ACT_PCDIRSET, a1=0, count=2000000) == 0 and m.fs.get(FILE) == b'0\n' and checks(m) == [1, 0] and m.call(PSYMS['pcdir_index'], count=2000000) == 0, 'and back to Apple Podcasts: "0"')
    m = mk(b'0\n'); m.fail.add(('write', FILE + '.tmp'))
    expect(m.call(PSYMS['pod_pick_choose'], a0=P.ACT_PCDIRSET, a1=1, count=2000000) == 0xffffffff and m.fs.get(FILE) == b'0\n' and FILE + '.tmp' not in m.fs, 'a failed save changes neither the file nor the check')
    expect(m.call(PSYMS['pcdir_set'], a0=2, count=2000000) == 0xffffffff and m.fs.get(FILE) == b'0\n', 'a choice that is not one is refused')
    for loc in pod_i18n.LOCALES:
        expect(all(pod_i18n.TEXT[k][pod_i18n.table_for(loc)] for k in ('Directory', 'Podcast Directory', 'Podcasts', 'Apple Podcasts', 'Search Podcast Index', 'Search words go to the chosen directory.')), f'the row, its header, its names and its note have a text in {loc}')


def azswitch_row_tests(ctx, on_row, rows_s):
    """Settings > Library > Index Rail and Section Headers (both on by default), docs/modules/settings.md: pod_switch_get/toggle and azrail_setting / azhead_setting."""
    expect, P = ctx.expect, pod_pages
    A = P.LIBRARY_PAGE
    for label, act, fn, name, default in (('Index Rail', P.ACT_AZRAIL, 'azrail_setting', 'appearance-index-rail', 1), ('Section Headers', P.ACT_AZHEAD, 'azhead_setting', 'appearance-headers', 1)):
        FILE = '/mnt/data/m1plus/' + name
        r_i = next(i for i, r in enumerate(A.rows) if r.action == act)
        layout = [type(x).__name__ + (':' + x.label if isinstance(x, P.Row) else '') for x in A.layout]
        expect(A.rows[r_i].label == label and act in P.SWITCH_ACTIONS and P.row_kind(A.rows[r_i]) == 'switch' and name in P.SETTING_FILES and layout[3:12] == ['Hdr', 'Row:Split Artists', 'Row:Split Genres', 'Row:Use Sort Tags', 'Note', 'Hdr', 'Row:Index Rail', 'Row:Section Headers', 'Note'] and A.layout[3].text == 'Tags',
               f'{label}: a switch row in the List Navigation card (header and note) under the Tags card (both splits in one card) of the Library page, its file {name} among the Settings Files ({layout[3:12]})')

        def mk(saved=None):
            m = Machine()
            if saved is not None: m.fs[FILE] = saved
            return m

        sw_get = lambda m: m.call(PSYMS['pod_switch_get'], a0=act, count=2000000)
        sw_tog = lambda m: m.call(PSYMS['pod_switch_toggle'], a0=act, count=2000000)

        m = mk()
        expect(sw_get(m) == default and FILE not in m.fs and m.call(PSYMS[fn], count=2000000) == default, f'{label}: with nothing saved, the switch is {"on" if default else "off"} (the default) and nothing is written')
        for data, on in ((b'1\n', 1), (b'1', 1), (b'0\n', 0), (b'0', 0), (b'', default), (b'x', default), (b'11', default), (b'\n1', default)):
            want = on if data in (b'1\n', b'1', b'0\n', b'0') else (1 if default else 0)
            expect(sw_get(mk(data)) == want, f'{label}: saved {data!r}: the switch reads {"on" if want else "off"}')
        m = mk()
        now = 0 if default else 1
        expect(sw_tog(m) == now and m.fs.get(FILE) == (b'1\n' if now else b'0\n') and FILE + '.tmp' not in m.fs and ('rename', FILE + '.tmp', FILE) in m.calls and ('fsync', '/mnt/data/m1plus') in m.calls
               and m.call(PSYMS[fn], count=2000000) == now, f'{label}: a toggle flips it, written atomically (a temp file, fsync, rename)')
        expect(sw_tog(m) == default and m.fs.get(FILE) == (b'1\n' if default else b'0\n') and m.call(PSYMS[fn], count=2000000) == default, f'{label}: and back')
        m = mk(b'1\n'); m.fail.add(('write', FILE + '.tmp'))
        expect(sw_tog(m) == 0xffffffff and m.fs.get(FILE) == b'1\n' and FILE + '.tmp' not in m.fs and m.call(PSYMS[fn], count=2000000) == 1, f'{label}: a failed save changes neither the file nor the switch')
        expect(all(pod_i18n.TEXT[label][pod_i18n.table_for(loc)] for loc in pod_i18n.LOCALES), f'{label} has a text in every language')


def library_tests(ctx, on_row):
    """Settings > Library (m1plus_library): Update Library, Rebuild Covers, the List Navigation switches, the Landscape switch, the Podcasts and Scrobbling rows; no Album Order row or picker."""
    expect, P = ctx.expect, pod_pages
    C = P.LIBRARY_PAGE
    LAND, SORT = '/mnt/data/m1plus/coverflow-landscape', SORT_FILE
    land_i = next(i for i, r in enumerate(C.rows) if r.action == P.ACT_LANDSCAPE)
    vk_i = next(i for i, r in enumerate(C.rows) if r.action == P.ACT_VOLKEYS)
    VK = '/mnt/data/m1plus/coverflow-volume-keys'
    expect([(r.label, r.action) for r in C.rows] == [('Update Library', P.ACT_PAGE), ('Rebuild Covers', P.ACT_REBUILD), ('Rebuild Artist Photos', P.ACT_AREBUILD), ('Split Artists', P.ACT_ASPAGE), ('Split Genres', P.ACT_GSPAGE), ('Use Sort Tags', P.ACT_SORTTAGS), ('Index Rail', P.ACT_AZRAIL), ('Section Headers', P.ACT_AZHEAD), ('Folder Album Cover', P.ACT_FOLDERCOVER), ('Landscape', P.ACT_LANDSCAPE), ('Start At', P.ACT_CFSTART), ('Slider', P.ACT_CFBAR), ('Volume Buttons', P.ACT_VOLKEYS), ('Listening Stats', P.ACT_LISTENS), ('View Stats', P.ACT_PAGE), ('Podcasts', P.ACT_PAGE), ('Scrobbling', P.ACT_SCROBPAGE)]
           and C.title == 'Library' and C.rows[0].arg == P.LIBUPDATE_PAGE_INDEX and P.row_kind(C.rows[0]) == 'link',
           'the Library page: one card of Update Library (our page, a chevron), Rebuild Covers, Rebuild Artist Photos, then the List Navigation switches (Index Rail, Section Headers), Folder Album Cover (a switch) under Folders, Landscape and Volume Buttons (switches, the second with its note) under Cover Flow, the Listening Stats switch and the View Stats link with their note, and the last card of two rows: Podcasts (a plain page link, no value) and Scrobbling (a value, On or Off)')

    pc_i = next(i for i, r in enumerate(C.rows) if r.action == P.ACT_PAGE and r.arg == P.PCSET_PAGE_INDEX)
    expect(C.rows[pc_i].label == 'Podcasts' and P.row_kind(C.rows[pc_i]) == 'link' and P.PAGES[P.PCSET_PAGE_INDEX] is P.PCSET_PAGE and P.PCSET_PAGE.title == 'Podcasts' and pc_i == len(C.rows) - 2 and C.rows[-1].label == 'Scrobbling',
           'the Podcasts row is a plain page link just above Scrobbling')
    expect([x for x in P.PCSET_PAGE.layout if isinstance(x, P.Row)] == P.PCSET_PAGE.rows and [r.action for r in P.PCSET_PAGE.rows] == [P.ACT_PCSEARCH, P.ACT_PCDEL, P.ACT_PCDIR, P.ACT_REGION], 'the Podcasts page holds Podcast Discover, Auto-Delete Played, Directory and Podcast Region')

    def mk(land=None, vk=None):
        m = Machine()
        if land is not None: m.fs[LAND] = land
        if vk is not None: m.fs[VK] = vk
        return m

    sw_get = lambda m, act: m.call(PSYMS['pod_switch_get'], a0=act, count=2000000)
    sw_tog = lambda m, act: m.call(PSYMS['pod_switch_toggle'], a0=act, count=2000000)

    # Landscape: the switch writes the setting Cover Flow reads, atomically
    m = mk()
    expect(sw_get(m, P.ACT_LANDSCAPE) == 0, 'Landscape is off with nothing saved')
    expect(sw_get(mk(b'1\n'), P.ACT_LANDSCAPE) == 1, 'saved landscape: the switch reads on')
    for data in (b'x', b'', b'0\n'):
        expect(sw_get(mk(data), P.ACT_LANDSCAPE) == 0, f'saved {data!r}: the switch reads off')
    m = mk()
    expect(sw_tog(m, P.ACT_LANDSCAPE) == 1 and m.fs.get(LAND) == b'1\n' and LAND + '.tmp' not in m.fs and ('rename', LAND + '.tmp', LAND) in m.calls and ('fsync', '/mnt/data/m1plus') in m.calls,
           'a toggle turns it on: written atomically')
    expect(sw_tog(m, P.ACT_LANDSCAPE) == 0 and m.fs.get(LAND) == b'0\n', 'and off again')
    expect(SORT not in m.fs, 'the landscape switch does not touch the sort file')
    m = mk(b'1\n'); m.fail.add(('write', LAND + '.tmp'))
    expect(sw_tog(m, P.ACT_LANDSCAPE) == 0xffffffff and m.fs.get(LAND) == b'1\n' and LAND + '.tmp' not in m.fs,
           'a failed write changes neither the file nor the switch')

    # Volume Buttons: its own setting file (the Cover Flow page reads it), a switch with a note below, off by default
    layout = [f'{type(x).__name__}:{getattr(x, "label", getattr(x, "text", ""))}' for x in C.layout]
    expect(layout[layout.index('Row:Landscape'):][:5] == ['Row:Landscape', 'Row:Start At', 'Row:Slider', 'Row:Volume Buttons', 'Note:In Cover Flow, the volume buttons move between albums.'] and P.ACT_VOLKEYS == 89
           and P.ACT_VOLKEYS in P.SWITCH_ACTIONS and P.row_kind(C.rows[vk_i]) == 'switch', f'Volume Buttons is a switch row (89) below Landscape, Start At and Slider, with its note ({layout})')
    bar_i = next(i for i, r in enumerate(C.rows) if r.action == P.ACT_CFBAR)
    expect(P.ACT_CFBAR == 223 and P.ACT_CFBAR in P.SWITCH_ACTIONS and P.row_kind(C.rows[bar_i]) == 'switch' and 'coverflow-slider' in P.SETTING_FILES,
           'Slider is a switch row (223) between Start At and Volume Buttons, its file a Settings Files row')
    expect([(r.label, r.action, r.arg) for r in P.CFSTART_PAGE.rows] == [('Playing Album', P.ACT_CFSTARTSET, 0), ('Last Position', P.ACT_CFSTARTSET, 1), ('First Album', P.ACT_CFSTARTSET, 2)]
           and P.CFSTART_PAGE.title == 'Start At' and P.PAGES[P.CFSTART_PAGE_INDEX] is P.CFSTART_PAGE and P.CFSTART_VALUES == ('Playing Album', 'Last Position', 'First Album')
           and layout[layout.index('Row:Landscape'):][:2] == ['Row:Landscape', 'Row:Start At'] and (P.ACT_CFSTART, P.ACT_CFSTARTSET) == (221, 222)
           and P.ACT_CFSTART in P.VALUE_ACTIONS and P.ACT_CFSTARTSET in P.CHECK_ACTIONS and P.VALUE_INIT[P.ACT_CFSTART] == 'Playing Album' and 'coverflow-start' in P.SETTING_FILES,
           'Start At: a value row (221) under Landscape opening the Playing Album / Last Position / First Album picker (222), the file a Settings Files row')
    notes = [x for x in C.layout if isinstance(x, P.Note)]
    expect(C.wrap_notes() == sum(1 << n for n, x in enumerate(notes) if x.lines > 1) and C.wrap_notes() == 0b1101
           and P.PEQ_PAGE.wrap_notes() == 0b10 and P.PEQP_PAGE.wrap_notes() == 1 and P.TENPREAMP_PAGE.wrap_notes() == 1, 'every Note with lines > 1 is a wrap bit of its page: Library notes 0, 2 and 3 (the Use Sort Tags, Cover Flow and Listening Stats notes; 1 is the one-line List Navigation note), the Equalizer hint, the skipped-lines note, the Preamp note')
    expect(sw_get(mk(), P.ACT_VOLKEYS) == 0, 'Volume Buttons is off with nothing saved')
    for data, val in ((b'1\n', 1), (b'1', 1), (b'x', 0), (b'', 0), (b'0\n', 0)):
        expect(sw_get(mk(vk=data), P.ACT_VOLKEYS) == val, f'saved {data!r}: the Volume Buttons switch reads {val}')
    m = mk()
    expect(sw_tog(m, P.ACT_VOLKEYS) == 1 and m.fs.get(VK) == b'1\n' and VK + '.tmp' not in m.fs and ('rename', VK + '.tmp', VK) in m.calls and ('fsync', '/mnt/data/m1plus') in m.calls
           and LAND not in m.fs, 'a toggle turns it on: written atomically, Landscape untouched')
    expect(sw_tog(m, P.ACT_VOLKEYS) == 0 and m.fs.get(VK) == b'0\n', 'and off again')
    m = mk(vk=b'1\n'); m.fail.add(('write', VK + '.tmp'))
    expect(sw_tog(m, P.ACT_VOLKEYS) == 0xffffffff and m.fs.get(VK) == b'1\n' and VK + '.tmp' not in m.fs, 'a failed write changes neither the file nor the switch')
    m = mk(); sw_tog(m, P.ACT_LANDSCAPE)
    expect(VK not in m.fs, 'the Landscape switch does not touch the volume keys file')
    for loc in pod_i18n.LOCALES:
        expect(all(pod_i18n.TEXT[k][pod_i18n.table_for(loc)] for k in ('Volume Buttons', 'In Cover Flow, the volume buttons move between albums.')), f'the Volume Buttons row and its note have a text in {loc}')

    expect('m1plus_albumorder' not in [p.key for p in P.PAGES] and 'Album Order' not in [r.label for r in C.rows], 'no Album Order row and no picker page: the order is the Albums "..." card\'s')

    # Rebuild Covers: the row asks first (the stock confirm dialog, a wrapped message), and only Yes writes the rebuild request
    rb_i = next(i for i, r in enumerate(C.rows) if r.action == P.ACT_REBUILD)
    KEY = 'Rebuild all covers? This may take a few minutes.'

    def rebuild_machine(language=None, yes=False, bad=None):
        m = cover_machine(albums=3)
        if bad: m.fs[bad] = b''; m.present.add(bad); m.listing[bad.rsplit('/', 1)[0]] = [('.', 4), ('r00000001-168.jpg', 8), (bad.rsplit('/', 1)[1], 8)]
        if language: m.set_language(language)
        m.confirm_yes = yes
        m.call(PSYMS['pod_row_exec'], a0=P.LIBRARY_PAGE_INDEX, a1=rb_i, count=6000000)
        return m

    m = rebuild_machine()
    confirms = [c for c in m.calls if c[0] == 'confirm']
    expect(confirms == [('confirm', KEY, O['CONFIRM_KIND_WRAP'])], f'Rebuild Covers asks first, in the stock confirm dialog, kind 5 (wrapped) ({confirms})')
    expect(('navigator_to_with_context', 'dialog/confirminfo_dialog') == m.calls[[c[0] for c in m.calls].index('navigator_to_with_context')][:2]
           if 'navigator_to_with_context' in m.names() else False, 'through navigator_to_with_context(dialog/confirminfo_dialog)')
    REQ = '/mnt/data/m1plus/covers-rebuild'
    expect(not any(n in m.names() for n in ('window_open', 'pthread_create', 'mkdir', 'rename', 'unlink', 'fopen', 'toast')) and build_state(m)['jobs'] == 0 and REQ not in m.fs,
           'No (or the dialog closed): nothing happens at all, no page, no thread, no file, no toast')
    BAD = '/mnt/mmc/.m1plus/covers/r00000001-168.jpg.bad'
    m = rebuild_machine(yes=True, bad=BAD)
    expect(('unlink', BAD) in m.calls and [c for c in m.calls if c[0] == 'unlink'] == [('unlink', BAD)] and ('opendir', '/mnt/mmc/.m1plus/covers') in m.calls, 'Yes clears the .bad markers: each album gets one retry')
    m = rebuild_machine(yes=True)
    expect(m.fs.get(REQ) == b'1\n' and [c[1] for c in m.calls if c[0] == 'toast'] == ['Covers will rebuild on Home'],
           'Yes writes the request file and shows the toast')
    expect(not any(n in m.names() for n in ('window_open', 'pthread_create')) and 'coverflow_rebuild' not in str(m.calls) and build_state(m)['jobs'] == 0,
           'and stays on Settings: no Cover Flow, no worker')
    for loc in pod_i18n.ALL_TABLES:
        m = rebuild_machine(language=loc, yes=True)
        expect([c[1] for c in m.calls if c[0] == 'toast'] == [tr_of(loc)('Covers will rebuild on Home')], f'{loc}: the toast is translated')
    for loc in pod_i18n.ALL_TABLES:
        T = tr_of(loc)
        m = rebuild_machine(language=loc)
        expect([c[1] for c in m.calls if c[0] == 'confirm'] == [T(KEY)], f'{loc}: the confirm message reads {T(KEY)!r}')
    expect(any(r.action == P.ACT_CCLIST and r.arg == P.INFO_CC_NOART for r in P.CACHE_PAGE.rows), 'Developer > Cache metadata still carries the No art row')
    expect(sum(P.row_kind(r) == 'value' for r in C.rows) == 4 and P.row_kind(C.rows[land_i]) == 'switch', 'Library metadata has four value rows (Split Artists, Split Genres, Start At, Scrobbling) and Landscape switch')


SECTIONS = [entry_tests, arrange_tests, arrange_invalid_tests, arrange_model_tests, arrange_extras_tests, settings_tests]   # tools/check.py runs each as its own task
