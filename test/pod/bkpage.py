"""Audiobooks shared rules and helpers (patch/bkpage.c, docs/modules/audiobooks.md): the book key, text and speed helpers, the menu item and translations. The LVGL page tests live in test/pod/lvbooks.py."""
import importlib.util, os, sys
from harness import *   # noqa: F401,F403  (test/patch.py initialises the harness before loading a module)

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(HERE)), 'tools'))


def sibling(name):
    mod = sys.modules.get(f'podtest_{name}')
    if mod is None:
        spec = importlib.util.spec_from_file_location(f'podtest_{name}', os.path.join(HERE, name + '.py'))
        mod = importlib.util.module_from_spec(spec)
        sys.modules[f'podtest_{name}'] = mod
        spec.loader.exec_module(mod)
    return mod


PCP, BKM = sibling('podcasts'), sibling('bkmodel')
import mod_icons, pod_books, pod_i18n, pod_show, pod_ui   # noqa: E402

BR = BKM.ROOT_DIR
BK = pod_books.BK
ROW = O['PC_ROW_H']
pc_hash = PCP.pc_hash
MEM = BKM.MEMINFO
TOOLONG = 'Too long. Split it into parts.'
ORDER = ['Alpha', 'Beta', 'Gamma', 'Loose Story', 'Zed']
MB = 1 << 20
SHEET = [f'bk_sh_{r}' for r, *_ in pod_ui.BK_SHEET_ROWS]
WIDGETS = ['bk_big', 'books_listview', 'bk_sh_scrim', 'bk_sh_card', 'bk_sh_speed_vl'] + SHEET + [f'{n}_hr' for n in SHEET] + [f'{n}_tx' for n in SHEET] + [n for n, *_ in pod_ui.BK_STYLES]


def part_path(book, f): return f'{BR}/{book}/{f}'


def card(m, ring=None):
    """Alpha (three 1 MB parts, a 600 px cover), Beta (one 5000 KB file in a folder), Gamma (twelve parts), Loose Story.m4b (a small MP4 at the root), Zed (zed1.mp3 and a zed2.m4b whose index is far too big for
    the memory); MemAvailable 60000 KB; the resume ring as given."""
    for i in (1, 2, 3):
        p = part_path('Alpha', f'Part {i}.mp3'); m.put(p); m.sizes[p] = MB
    m.put(part_path('Alpha', 'cover.jpg'), PCP.jpeg(600, 600))
    m.images[f'file://{BR}/Alpha/cover.jpg'] = (600, 600, bytes((200, 40, 40, 255)) * 600 * 600)
    p = part_path('Beta', 'beta.mp3'); m.put(p); m.sizes[p] = 5000 * 1024
    for i in range(1, 13):
        p = part_path('Gamma', f'Part {i:02}.mp3'); m.put(p); m.sizes[p] = 50 * MB
    small = BKM.FTYP + BKM.MDAT + BKM.moov(BKM.stsz(1000))
    m.put(f'{BR}/Loose Story.m4b', small)
    m.put(part_path('Zed', 'zed1.mp3'), b'x'); m.sizes[part_path('Zed', 'zed1.mp3')] = MB
    m.put(part_path('Zed', 'zed2.m4b'), BKM.FTYP + BKM.MDAT + BKM.moov(BKM.stsz(4_000_000_000)))
    m.fs[MEM] = b'MemTotal:  120000 kB\nMemFree:   9999 kB\nMemAvailable:  60000 kB\n'
    if ring is not None: m.fs[PCP.RING] = BKM.ring_file(ring)
    m.images['p_default'] = (16, 16, bytes((90, 90, 90, 255)) * 256)
    m.load_image = 0


def toasts(m): return [c[1] for c in m.calls if c[0] == 'toast']
def hash_of(book, f): return pc_hash(part_path(book, f))


def ring_alpha():
    """Alpha: part 1 played, part 2 half played (the most recent); Beta 42 % of one file; Gamma every part played; the rest untouched."""
    p = lambda b, f: hash_of(b, f)
    return ([(p('Alpha', 'Part 2.mp3'), 30, 60, 0), (p('Alpha', 'Part 1.mp3'), 0, 60, 1), (p('Beta', 'beta.mp3'), 2100, 5000, 0)]
            + [(p('Gamma', f'Part {i:02}.mp3'), 0, 60, 1) for i in range(12, 0, -1)])


def key_tests(ctx):
    """The key the model gives a book (bk_scan_books) and the one the player's side derives from a path (bk_book_of) are the same, for a folder book and a loose file."""
    expect = ctx.expect
    m = BKM.card()
    books, _ = m.books()
    by = {b['dir']: b for b in books}
    key = lambda p: m.call(PSYMS['bk_book_of'], a0=m.cstr(p), count=200000)
    for d, inner in (('The Hobbit', 'Part 1.MP3'), ('Dune', 'CD1/10.mp3'), ('alpha book', 'a.m4b')):
        expect(by[d]['hash'] == key(f'{BR}/{d}/{inner}') == pc_hash('audiobooks/' + d), f'a folder book ({d}): bk_scan_books\' hash is bk_book_of\'s for a file inside it')
    for d in ('Zen.mp3', 'loose story.M4B'):
        expect(by[d]['loose'] == 1 and by[d]['hash'] == key(f'{BR}/{d}') == pc_hash('audiobooks/' + d), f'a loose file ({d}): the same key from the scan and from its path')
    expect(all(by[d]['hash'] == key(f'{BR}/{d}/x.mp3') for d in ('The Hobbit', 'Dune')), 'any file name inside the folder gives the book\'s key')


def helpers_tests(ctx):
    """Shared bk_* formatting, speed, download status and playing-book helpers, plus the shared pod_books model."""
    expect = ctx.expect
    m = PCP.page_machine(lambda mm: card(mm, ring_alpha()), BKM.BM)
    out = m.alloc(96)
    u8 = lambda a: m.read_cstr(a).encode('latin-1').decode('utf-8')
    # bk_cat and bk_dot
    m.u.mem_write(out, b'\0' * 96)
    m.call(PSYMS['bk_cat'], a0=out, a1=96, a2=m.cstr('Not started'), count=200000)
    m.call(PSYMS['bk_dot'], a0=out, a1=96, a2=m.cstr('3 parts'), count=200000)
    expect(u8(out) == 'Not started · 3 parts', f'bk_cat + bk_dot ({u8(out)!r})')
    # bk_kb_text matches pod_books.kb_text
    for kb, want in ((0, '0 MB'), (1, '1 MB'), (1024, '1 MB'), (1500 * 1024, '1.5 GB'), (11 * 1048576, '11 GB')):
        m.call(PSYMS['bk_kb_text'], a0=out, a1=96, a2=kb, count=200000)
        expect(u8(out) == want == pod_books.kb_text(kb), f'bk_kb_text({kb}) == {want!r} (got {u8(out)!r})')
    # bk_state_word matches pod_books.play_word
    for st, want in ((0, 'Play'), (1, 'Resume'), (2, 'Play Again')):
        got = u8(m.call(PSYMS['bk_state_word'], a0=st, count=200000))
        expect(got == want == pod_books.play_word(st), f'bk_state_word({st}) == {want!r} (got {got!r})')
    # bk_speed_word and bk_speed_cycle
    key = pc_hash('audiobooks/Gamma')
    expect(u8(m.call(PSYMS['bk_speed_word'], a0=key, count=200000)) == '1×', 'default speed is 1×')
    seen = []
    for _ in range(4):
        m.call(PSYMS['bk_speed_cycle'], a0=key, count=4000000)
        seen.append((u8(m.call(PSYMS['bk_speed_word'], a0=key, count=200000)), m.call(PSYMS['pc_speed_get'], a0=key, count=200000)))
    expect(seen == [('1.25×', 1), ('1.5×', 2), ('2×', 3), ('1×', 0)], f'bk_speed_cycle cycles 1.25× 1.5× 2× 1× ({seen})')
    expect(m.call(PSYMS['pc_speed_get'], a0=pc_hash('audiobooks/Alpha'), count=200000) == 0, 'another book keeps its own speed')
    # bk_dl_kind, bk_dl_sig, bk_book_playing
    expect(m.call(PSYMS['bk_dl_kind'], a0=key, count=200000) == 0 and m.call(PSYMS['bk_dl_sig'], count=200000) == 0, 'idle download state and sig')
    alpha = pc_hash('audiobooks/Alpha')
    expect(m.call(PSYMS['bk_book_playing'], a0=alpha, count=200000) == 0, 'nothing playing: bk_book_playing 0')
    m.track(part_path('Alpha', 'Part 2.mp3'))
    expect(m.call(PSYMS['bk_book_playing'], a0=alpha, count=200000) == 1 and m.call(PSYMS['bk_book_playing'], a0=key, count=200000) == 0, 'playing Alpha part: bk_book_playing matches Alpha only')
    # pod_books shared model lines
    expect(all(pod_books.lib_sub(*a) == s for a, s in (((1, 500, 1, 3), 'Part 2 of 3 · 50%'), ((1, 420, 0, 1), '42%'), ((2, 1000, 12, 12), 'Finished'), ((0, 0, 0, 1), 'Not started'), ((0, 0, 0, 12), 'Not started · 12 parts')))
           and pod_books.book_sub(1, 500, 1, 3) == 'Part 2 of 3 · 50%' and tuple(pod_books.SPEEDS) == ('1×', '1.25×', '1.5×', '2×'),
           'the shared pod_books model matches the expected wording')


def asset_tests(ctx):
    """The Extras / Home menu item, icon and translations."""
    expect, P = ctx.expect, pod_pages
    item = next(i for i, r in enumerate(P.ITEMS) if r.label == 'Audiobooks')
    expect(item == 24 == len(P.ITEMS) - 1 and P.ITEMS[item].action == P.ACT_BOOKS == 144 and P.ID_CHARS[item] == 'p' and item not in P.DEFAULT_MENU and P.BOOKS in P.PAGES and P.BOOKS.kind == 'books'
           and P.MENU_FILE_MAX == 28, 'Audiobooks is the last item (id 24, saved as "p"), hidden from the menu by default; its page is one of the pages')
    expect(P.EXTRAS_GROUPS[1][1][-4:] == ('Podcasts', 'Audiobooks', 'Radio', 'Search') and P.EXTRAS_GROUP_OF[item] == 1 and P.parse_menu_full(b'123456p\n') == ([1, 2, 3, 4, 5, 6, 24], []) and P.format_menu([1, 2, 24]) == '12p\n',
           'Extras lists it in the Library group after Podcasts; the saved list carries it as p')
    full = ''.join(P.ID_CHARS[i] for i in range(len(P.ITEMS)))
    expect(P.parse_menu_full(full.encode() + b'\n')[0] == list(range(len(P.ITEMS))) and len(full) + 1 < P.MENU_FILE_MAX, 'a saved list with every item still fits the file cap')
    expect(pod_i18n.key_for('Audiobooks') == 'Audiobooks' and 'Audiobooks' not in pod_i18n.BRANDS, 'the label is a translated key (13 languages)')
    on_row = PSYMS['on_row']
    rows0 = PSYMS['pod_rows_0']
    m = Machine(); m.windows['m1plus_lvgl'] = 0; m.call(on_row, a0=rows0 + 12 * item, count=5000000)
    expect(('window_open', 'm1plus_lvgl') in m.calls and ('window_open', 'm1plus_books') not in m.calls and 'stock_resume' not in m.names(), 'the Audiobooks row opens m1plus_lvgl, not m1plus_books or stock')
    m = Machine(); m.windows['m1plus_lvgl'] = 0; m.call(on_row, a0=PSYMS[f'pod_rows_{P.EXTRAS_PAGE_INDEX}'] + 12 * item, count=5000000)
    expect(('window_open', 'm1plus_lvgl') in m.calls and ('window_open', 'm1plus_books') not in m.calls, 'the same from the Extras page')
    expect(os.path.isfile(os.path.join(mod_icons.PNG, 'pod_ic_audiobooks.png')) and mod_icons.POD_ROWS['Audiobooks'][0] == 'pod_ic_audiobooks', 'the row\'s icon is committed (a Lucide book-headphones glyph)')


def width_tests(ctx):
    """The words fit in every language: the capsule's word, the Library row's grey line, the header's, a part's, the item's label."""
    expect = ctx.expect
    font = pod_show.Font(pod_show.font_path(WORK))
    over = []
    for loc in pod_i18n.LOCALES:
        t = lambda k: pod_i18n.TEXT[k][loc]
        fill = lambda k, *a: t(k).replace('%d', '{}').format(*a)
        sep = ' · '
        for k in ('Play', 'Resume', 'Play Again'):
            if font.width(t(k), 18) > BK['BK_PLAY_W'] - 16: over.append((loc, k, 'capsule'))
        for w in (t('Not started') + sep + fill('%d parts', 99), fill('Part %d of %d', 99, 99) + sep + pod_books.pct(1000), t('Finished')):   # (a bigger book is cut with an ellipsis)
            if font.width(w, 18) > O['LIST_TEXT_W_CHEV']: over.append((loc, w, 'library line'))
        for w in (fill('Part %d of %d', 300, 300) + sep + '100%', t('Not started') + sep + fill('%d parts', 300)):
            if font.width(w, 15) > BK['BK_NAME_W']: over.append((loc, w, 'header line'))
        for w in (t('Played'), fill('%dm left', 59), fill('%dh %dm left', 9, 59)):
            if font.width(w, 18) > BK['BK_PART_W']: over.append((loc, w, 'part line'))
        if font.width(t('Continue Listening'), pod_ui.SECTION_PX) > 320 - 2 * O['PP_HEAD_X']: over.append((loc, 'Continue Listening', 'shelf header'))
        if font.width(fill('See All (%d)', 100), 20) > 320 - 2 * O['PP_SHOWS_X']: over.append((loc, 'See All', 'row'))
        if font.width(t('Audiobooks'), O['PP_TITLE_PX']) > O['SG_TITLE_W']: over.append((loc, 'Audiobooks', 'heading'))
        if font.width(t('Audiobooks'), 21) > 187: over.append((loc, 'Audiobooks', 'Extras row'))
    expect(not over, f'every text fits its place in the 13 languages: {over}')


SECTIONS = [key_tests, helpers_tests, asset_tests, width_tests]


def run(ctx):
    for f in SECTIONS: f(ctx)
