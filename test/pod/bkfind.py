"""LibriVox formatting helpers (patch/bkfind.c: bf_word, bf_line) and shared fixtures imported by test/pod/lvbooks.py."""
import functools, json, os, subprocess, sys
from urllib.parse import unquote
from harness import *   # noqa: F401,F403  (test/patch.py initialises the harness before loading a module)

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(HERE)), 'tools'))

BKP, BKN, BKD = sibling('bkpage'), sibling('bknet'), sibling('bkdl')
PCP, BKM, PCN = BKP.PCP, BKP.BKM, BKN.PCN
import pod_books, pod_i18n, pod_show, pod_ui   # noqa: E402

BR, BK, ROW = BKP.BR, BKP.BK, BKP.ROW
HOST = BKN.HOST
ID = 'pride_and_prejudice_librivox'
DL = '/mnt/mmc/.m1plus/audiobooks/search'
DLP = [('b_01.mp3', 'Chapter One', 70000), ('b_02.mp3', 'Chapter Two', 50000), ('b_03.mp3', 'Chapter Three', 90000)]
DIR = 'Pride and Prejudice'
BOOK_DIR = f'{BR}/{DIR}'
BKEY = BKD.key_of(DIR)
BYTES = sum(s for *_, s in DLP)
DL_REC = 16 + 3 * 4 * 16 + 2 * 4   # patch/bkdl.c's record up to its pnw_dl_t: run, key, part, parts, the three result tables, next, gen
DL_AT = {'got': 0, 'total': 4, 'gen': 12, 'wait': 16}
TITLES = [f'{i} {t}' for i, (n_, t, s) in enumerate(DLP, 1)]
PX, GAP = O['PA_DL_PX'], 6


class FM(PCN.NM, BKM.BM):
    """The card machine with the worker's calls and the model's records, under the page."""


def archive(reqs, search=None, files=BKN.FILES_RAW, img=lambda u: {'body': BKN.THUMB, 'chunk': 5500}, meta=None):
    """The scripted Internet Archive: the popular answer, a search answer (search: the docs, a reply dict or a function), the files answer (meta overrides it), pictures."""
    def site(url, o):
        reqs.append(url)
        if 'advancedsearch' in url:
            if ('AND' in url.split('&')[0]) and search is not None:
                return search(url, o) if callable(search) else {'body': json.dumps({'response': {'docs': search}}).encode()} if isinstance(search, list) else search
            return {'body': BKN.SEARCH_RAW}
        if '/metadata/' in url: return meta(url, o) if meta else {'body': files, 'chunk': 16384}
        return img(url)
    return site


def book_site(hook=None, parts=DLP):
    """The scripted archive for one book of small parts: the popular answer, the files answer, the pictures and the parts (Range understood); hook(name, start, opts) may answer a part instead."""
    files = BKD.BK.result(*[BKD.obj(n, t, s) for n, t, s in parts])
    data = {n: bytes([i + 1]) * s for i, (n, t, s) in enumerate(parts)}
    arch = archive([], meta=lambda u, o: {'body': files, 'chunk': 16384})

    def site(url, o):
        if '/download/' not in url: return arch(url, o)
        name = unquote(url.rsplit('/', 1)[1])
        rng = o.get(10007)
        start = int(rng.rstrip('-')) if rng else 0
        r = hook(name, start, o) if hook else None
        if r is not None: return r
        d = data[name]
        base = dict(chunk=65536, ctype='audio/mpeg')
        return dict(base, code=206, body=d[start:], length=len(d) - start) if start else dict(base, code=200, body=d, length=len(d))
    return site


def machine(site=None, ring=None, cardf=None, ca=True, **kw):
    """The card + network machine over FM."""
    m = PCP.page_machine(lambda mm: (BKP.card(mm, ring), cardf(mm) if cardf else None), FM)
    for n in BKP.WIDGETS: m.widget(n)
    m.widgets['books_scrollview'] = m.sv
    m.dirs.update({BR, '/mnt/mmc/.m1plus'})
    if ca: m.present.add(PCN.CA)
    m.curl_site = site or (lambda url, o: {'rc': 6})
    for k, v in kw.items(): setattr(m, k, v)
    m.jinit()
    return m


def work(m):
    """The worker the page started runs to its end."""
    th, m.thread = m.thread, None
    assert th, 'a worker was started'
    PCN.work(m, th)


@functools.cache
def bd_at():
    """The address of patch/bkdl.c's static record `bd` (another file has a static of that name: PSYMS holds one of them), found by its size in the symbol table."""
    import pod   # noqa: PLC0415
    size = DL_REC + 7 * 4 + 4   # (pnw_dl_t, then the book)
    for line in subprocess.check_output([os.path.join(pod.LLVM, 'llvm-readelf'), '-sW', os.path.join(BUILD, 'patch.elf')], text=True).splitlines():
        f = line.split()
        if len(f) >= 8 and f[7] == 'bd' and f[2] == str(size): return int(f[1], 16)
    raise AssertionError('the record bd of bkdl.c')


def poke(m, what, v): m.setword(bd_at() + DL_REC + DL_AT[what], v)
def peek(m, what): return m.word(bd_at() + DL_REC + DL_AT[what])


def step(m, **kw):
    """The worker's counters as a transfer in progress leaves them, the generation moved."""
    for k, v in kw.items(): poke(m, k, v)
    poke(m, 'gen', peek(m, 'gen') + 1)


def fixed(s):
    try: return s.encode('latin-1').decode('utf-8') if s else s
    except (UnicodeEncodeError, UnicodeDecodeError): return s


def font(): return pod_show.Font(pod_show.font_path(WORK))


def helpers_tests(ctx):
    """bf_word for every PN_* code and bf_line against pod_books.line_text."""
    expect = ctx.expect
    m = machine()
    words = {
        1: 'No Wi-Fi', 2: 'Set the date first', 3: 'Certificates missing', 4: 'Certificate problem',
        5: "Can't connect", 6: 'Server error', 7: 'Server error', 8: 'Server error', 14: 'Server error',
        9: 'Storage unavailable', 13: 'Storage unavailable', 21: 'Not available', 15: 'Queue is full',
        10: 'Not enough memory', 99: 'Not enough memory',
    }
    bad = []
    for code, want in words.items():
        got = fixed(m.read_cstr(m.call(PSYMS['bf_word'], a0=code, count=200000)))
        if got != want: bad.append((code, got, want))
    expect(not bad, f'bf_word maps every PN_* code to the expected message ({bad})')

    cases = ((37, 47160, 380 << 20), (2, 66480, 344 << 20), (1, 7200, 0), (1, 3541, 5 << 20), (3, 3599, 0),
             (0, 66480, 9 << 20), (0, 1140, 9 << 20), (300, 359940, 0), (2, 3600, 0), (2, 3601, 0), (1, 0, 0))
    out = m.alloc(96)
    got = []
    for parts, secs, nbytes in cases:
        m.setword(STACK + 16, nbytes)
        m.call(PSYMS['bf_line'], a0=out, a1=96, a2=parts, a3=secs, count=20000000)
        got.append((fixed(m.read_cstr(out)), pod_books.line_text(parts, secs, nbytes)))
    expect(all(a == b for a, b in got), f'bf_line matches pod_books.line_text: {[g for g in got if g[0] != g[1]]}')


def width_tests(ctx):
    """The LibriVox words fit their places in every language, and pod_books time/line helpers."""
    expect = ctx.expect
    f = font()
    over = []
    for loc in pod_i18n.LOCALES:
        t = lambda k: pod_i18n.TEXT[k][loc]
        fill = lambda k, *a: t(k).replace('%d', '{}').format(*a)
        if f.width(t('LibriVox'), 21) > O['PP_DL_TEXT_W']: over.append((loc, 'LibriVox', 'Library row title'))
        if f.width(t('Public domain audiobooks'), 18) > O['PP_DL_TEXT_W']: over.append((loc, 'Public domain audiobooks', 'Library row grey line'))
        if f.width(t('Public domain audiobooks'), 15) > 320 - 2 * O['PP_LINE_X']: over.append((loc, 'Public domain audiobooks', 'grey line under the large title'))
        if f.width(t('LibriVox'), O['PP_TITLE_PX']) > O['SG_TITLE_W']: over.append((loc, 'LibriVox', 'large title'))
        for k in ('Books', 'Discover', 'Popular'):
            if f.width(t(k), pod_ui.SECTION_PX) > 320 - 2 * O['PP_SHOWS_X']: over.append((loc, k, 'section header'))
        if f.width(t('Search LibriVox'), 18) > O['PQ_TEXT_W']: over.append((loc, 'Search LibriVox', 'field'))
        for k in ('Loading…', 'No results'):
            if f.width(t(k), 20) > 3 * (320 - 2 * O['PP_LINE_X'] - O['PS_SPIN_PX'] - O['PS_SPIN_GAP']): over.append((loc, k, 'status line (three lines)'))
        for k in ('Queue is full', 'This book is playing'):
            if f.width(t(k), 18) > 300: over.append((loc, k, 'toast'))
        if f.width(t('Delete this book and its files?'), 18) > max(f.width(pod_i18n.TEXT[k][loc], 18) for k in ('Unsubscribe from this show?', 'Remove the selected downloads?', 'Delete the selected episodes?', 'Unsubscribe from these shows?')) + 1:
            over.append((loc, 'Delete this book and its files?', 'confirm (no longer than the longest confirm of the pages)'))
        for k in ('Playback Speed', 'Pause Download', 'Resume Download', 'Delete Book'):
            if f.width(t(k), 18) > O['PS_SHEET_VALUE_R'] - O['PS_SHEET_TEXT_X'] - (60 if k == 'Playback Speed' else 0): over.append((loc, k, 'sheet row (Playback Speed leaves room for its value)'))
        for k in ('Download', 'Open Book', 'Pause', 'Resume', 'Retry'):
            if f.width(t(k), 18) > BK['BK_PLAY_W'] - 16: over.append((loc, k, 'capsule'))
        for w in (fill('%dh %dm', 99, 59) + ' · 1.9 GB', fill('%dm', 59), fill('%d parts', 300) + ' · ' + fill('%dh %dm', 99, 59) + ' · ' + '999 MB', fill('%d parts', 300) + ' · ' + fill('%dh', 99) + ' · ' + '1.9 GB'):
            if f.width(w, 15) > BK['BK_NAME_W']: over.append((loc, w, 'preview line'))
        if f.width(fill('%dh %dm', 9, 59) + ' · 99 MB', 18) > BK['BK_PART_W']: over.append((loc, 'part line', 'part'))
        ring = PX + GAP
        for w in ('100%', fill('%d MB', 9999), t('Waiting'), fill('%dh %dm', 9, 59) + ' · 999 MB'):
            if f.width(w, 18) > BK['BK_PART_W'] - ring: over.append((loc, w, 'part line with its ring'))
        for k in ('No Wi-Fi', 'Set the date first', 'Certificates missing', 'Certificate problem', "Can't connect", 'Server error', 'Storage unavailable', 'Queue is full', 'Not enough memory'):
            if f.width(t('Failed') + ': ' + t(k), 18) > BK['BK_PART_W']: over.append((loc, k, 'Failed: <why> in a part line'))
            if f.width(t('Failed') + ': ' + t(k), 15) > BK['BK_NAME_W']: over.append((loc, k, 'Failed: <why> in the header'))
        for w in (t('Downloading') + ' · ' + fill('Part %d of %d', 300, 300), t('Waiting') + ' · ' + fill('Part %d of %d', 300, 300), fill('%d of %d parts downloaded', 300, 300), t('Waiting') + ' · ' + fill('%d of %d parts downloaded', 99, 99)):
            if f.width(w, 15) > BK['BK_NAME_W']: over.append((loc, w, 'header line'))
        if f.width(fill('Part %d of %d', 99, 99), 18) > O['LIST_TEXT_W_CHEV'] - PX - GAP: over.append((loc, 'Part 99 of 99', 'Library line (after the ring)'))
        if f.width(fill('%d of %d parts downloaded', 12, 37), 18) > O['LIST_TEXT_W_CHEV']: over.append((loc, '12 of 37 parts downloaded', 'Library line'))
    expect(not over, f'every new text fits its place in the 13 languages: {over}')
    expect(all(pod_books.len_text(s_) == w for s_, w in ((47160, '13h 6m'), (7200, '2h'), (13200, '3h 40m'), (1080, '18m'), (20, '1m'), (3570, '1h'), (60, '1m'), (61, '2m'))) and pod_books.left_text(1320) == '22m left' and pod_books.left_text(3900) == '1h 5m left', 'the model\'s times are Podcasts\' ("19m", "22m left": minutes rounded up)')
    expect(pod_books.line_text(37, 47160, 380 << 20) == '37 parts · 13h 6m · 380 MB' and pod_books.line_text(1, 0, 0) == '' and pod_books.line_text(0, 90, 5 << 20) == '2m · 5 MB' and pod_books.line_text(0, 66480, 0) == '18h 28m'
           and pod_books.line_text(1, 7200, 0) == '2h' and pod_books.line_text(3, 3540, 0) == '3 parts · 59m' and pod_books.line_text(2, 66480, 344 << 20) == '2 parts · 18h 28m · 344 MB' and pod_books.line_text(2, 3601, 0) == '2 parts · 1h 1m',
           'the model\'s lines: from an hour hours and minutes ("18h 28m", "2h")')


SECTIONS = [helpers_tests, width_tests]


def run(ctx):
    for f in SECTIONS: f(ctx)
