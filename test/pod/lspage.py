"""The Listening Stats page (patch/lspage.c, docs/modules/listens.md "Page"): the entry row, the load on a worker thread the page owns (loading state, the result landing from the timer, a load
let go when the page closes or a newer one starts), the chart card and the Most Played rows against tools/lspage_model.py, the texts (the period's name in every language, the total, the counts,
the difference), the empty period, the stepper and the Week | Month control, and the ranking page behind a Most Played row. The compiled payload runs under Unicorn with the stock calls mocked; the ledger is test/pod/listens.py's."""
from harness import *   # noqa: F401,F403  (test/patch.py initialises the harness before loading a module)
import os, struct
import listens_model as LM
from stb_raster import StbFont
import lspage_model as M
import pod_i18n

LS = sibling('listens')
P = pod_pages
NOW = LS.utc(2026, 12, 6, 12)   # Sunday: the fixture's week (Monday Nov 30 .. Sunday Dec 6) is the current one
NAMES = ['pod_lshead', 'pod_ls_son', 'pod_ls_soff', 'pod_ls_period', 'pod_ls_sub', 'pod_ls_delta', 'pod_lc_cap', 'pod_lc_avg', 'pod_lschart', 'pod_note0', 'pod_note1', 'pod_sec0'] + \
        [f'pod_ls_{a}{k}' for a in 'nu' for k in range(2)] + [f'pod_lc_d{k}' for k in range(7)] + [f'pod_lsrow{k}' for k in range(3)] + [f'pod_ls_{a}{k}' for a in 'mt' for k in range(3)]
ITEMS = ('pod_note0', 'pod_note1', 'pod_lschart', 'pod_sec0', 'pod_lsrow0', 'pod_lsrow1', 'pod_lsrow2')
ACCENT, LSHOME, RECORD = '/mnt/data/m1plus/appearance-accent', '/mnt/data/m1plus/home-listening-stats', '/mnt/data/m1plus/listening-history'


def page(fs=None, loc='en_US', run=True):
    """The ledger fs on the card, the page's widgets registered, lspage_show run once; with run the worker and then the timer."""
    m = LS.reader(LS.week_fixture() if fs is None else fs); m.wall = NOW
    if loc != 'en_US': m.strings = {k: v[loc] for k, v in pod_i18n.TEXT.items() if loc in v}
    for n in NAMES: m.widget(n, **({'visible': 0} if n in ITEMS and n != 'pod_lschart' else {}))   # (hidden in the asset)
    m.widget('label_title', visible=0); m.widget('img_nb_fade', visible=0)   # the navbar's small title and the fade (hidden in the asset)
    m.widgets['pod_scrollview'] = m.alloc(0x100); m.u.mem_write(m.widgets['pod_scrollview'], bytes(0x100))   # (its yoffset at SC_YOFF)
    m.win = m.alloc(0x80)
    m.call(PSYMS['lspage_show'], a0=m.win, count=40000000)
    if run: finish(m)
    return m


def finish(m):
    """The worker's run, then the page's timer."""
    fn, arg = m.thread; m.thread = None
    m.call(fn, a0=arg, count=400000000)
    m.calls = []
    m.call(PSYMS['lsp_tick'], a0=0, count=400000000)


def shown(m): return {n for n in ITEMS if m.props.get((m.widgets[n], 'visible'), 1) == 1}
def text(m, name):
    got = [c[2] for c in m.calls if c[0] == 'widget_set_text_utf8' and c[1] == m.widgets[name]]
    return got[-1].encode('latin-1').decode('utf-8') if got else None
def bitmaps(m):
    return [(w, h, struct.unpack(f'<{w * h}I', m.u.mem_read(d, w * h * 4))) for _, (d, w, h) in sorted(m.bitmaps.items())]
def off(px, w, h, model, skip=lambda x, y: False):
    return [(x, y) for y in range(h) for x in range(w) if not skip(x, y) and any(abs(a - c) > 1 for a, c in zip((px[y * w + x] >> 24, px[y * w + x] & 255, px[y * w + x] >> 8 & 255, px[y * w + x] >> 16 & 255), model[y][x]))]
def stats(fs, kind, day): return LM.stats({k: v.encode() for k, v in fs.items()}, kind, day)
def tr(loc): return lambda k: pod_i18n.TEXT[k][loc] if k in pod_i18n.TEXT else k


def entry_tests(ctx):
    """Settings > Library > Listening Stats is the recording switch with its note; the page (stats only) is opened by the Home card alone; the page and its ranking come right before the Sections page in PAGE_ORDER."""
    expect = ctx.expect
    L, S = P.LIBRARY_PAGE, P.LISTENS_PAGE
    i = next(i for i, x in enumerate(L.layout) if isinstance(x, P.Row) and x.label == 'Listening Stats')
    row = L.layout[i]
    expect(P.ACT_LISTENS == 227 and not hasattr(P, 'ACT_LSPAGE') and row.action == P.ACT_LISTENS and P.row_kind(row) == 'switch' and isinstance(L.layout[i + 2], P.Note) and L.layout[i + 2].text.startswith('Keeps the songs')
           and (L.layout[i + 1].label, L.layout[i + 1].action, L.layout[i + 1].arg, P.row_kind(L.layout[i + 1])) == ('View Stats', P.ACT_PAGE, P.LISTENS_PAGE_INDEX, 'link')
           and [(p.key, r.label) for p in P.PAGES for r in p.rows if r.action == P.ACT_PAGE and r.arg == P.LISTENS_PAGE_INDEX] == [('m1plus_library', 'View Stats')]
           and P.PAGE_ORDER[-7:-4] == ['m1plus_listens', 'm1plus_lsrank', 'm1plus_sections'] and P.LISTENS_PAGE_INDEX == len(P.PAGE_ORDER) - 7 and P.LSRANK_PAGE_INDEX == len(P.PAGE_ORDER) - 6,
           'the Library card: the recording switch, the View Stats link to the page (the only row that opens it; no menu row) and the note under them; the page and its ranking are the two page numbers before the Sections page')
    expect('Listening Stats' not in P.ITEM_IDS and not any(r.label == 'Listening Stats' for r in P.ITEMS) and not any('Listening Stats' in g[1] for g in P.EXTRAS_GROUPS) and len(P.ID_CHARS) == len(P.ITEMS)
           and P.parse_menu_full(b'123456x\n') == (P.DEFAULT_MENU, []),
           'no Home menu item or Extras row opens the page (the Listening Stats card does); a saved "x" makes the whole list invalid, so the default menu shows')
    K = P.LSRANK_PAGE
    expect(K.title == 'Most Played' and not K.rows and [type(x).__name__ for x in K.layout] == ['LkHead', 'Note', 'Note', 'LkList'] and [x.text for x in K.layout[1:3]] == ['No listening this week', 'No listening this month']
           and all(getattr(x, 'start_hidden', False) for x in K.layout[1:3]) and not getattr(K.layout[3], 'start_hidden', False), 'the ranking page: "Most Played", the head, the two empty notes (hidden in the asset), the rows')
    expect(not S.rows and [type(x).__name__ for x in S.layout] == ['BigTitle', 'LsHead', 'LsChart', 'Note', 'Note', 'Hdr', 'LsRow', 'LsRow', 'LsRow'] and all(getattr(x, 'start_hidden', False) for x in S.layout[3:])
           and not any(getattr(x, 'start_hidden', False) for x in S.layout[:3]), 'the page holds stats only: the large title, the head, the chart, the two empty notes, Most Played and its rows (hidden in the asset); no switch, no note')


def open_tests(ctx):
    """The page opened as the Home card opens it (pod_open_listens, open_page): it has no rows of its own, and its load still starts as it opens and again when it is back in front."""
    expect = ctx.expect
    m = page(run=False); m.thread = None; m.calls = []
    m.window = m.win
    for n in ('btn_return', 'btn_backtoplayer'): m.widget(n)
    m.call(PSYMS['pod_open_listens'], count=40000000)
    fg = [c for c in m.calls if c[0] == 'widget_on' and PSYMS['on_page_fg'] in c]
    expect(m.thread is not None and m.thread[0] == PSYMS['lsp_work'], f'opened as the Home card opens it (pod_open_listens), the page starts its load ({m.thread})')
    expect(len(fg) == 1, f'... and listens for being back in front, to load again ({len(fg)})')


def load_tests(ctx):
    """The load runs on the page's worker: the loading state first, the result from the timer; a page closed first lets the worker free the job; a newer load replaces an older one."""
    expect = ctx.expect
    m = page(run=False)
    expect(m.thread and ('pthread_detach', 0x1234) in m.calls and m.timers and not [c for c in m.calls if c[0] == 'open' and '/listens/' in str(c[1])],
           'opening the page starts a worker (detached) and the timer; the UI thread reads no ledger file')
    expect(text(m, 'pod_ls_period') == 'Nov 30 – Dec 6' and text(m, 'pod_ls_sub') == '' and text(m, 'pod_lc_avg') == ''
           and shown(m) == {'pod_lschart'} and total(m) == [], f'loading: the period\'s name, no numbers, the chart card alone ({shown(m)})')
    m.calls = []; m.call(m.timers[-1][0], a0=0, count=4000000)
    expect(not [c for c in m.calls if c[0] == 'widget_set_text_utf8'], 'the timer before the worker ends: nothing changes')
    finish(m)
    expect(shown(m) == {'pod_lschart', 'pod_sec0', 'pod_lsrow0', 'pod_lsrow1', 'pod_lsrow2'} and total(m), f'the result lands from the timer ({shown(m)})')
    # closed before the worker ends: the worker frees the job, the page touches nothing
    m = page(run=False)
    job = m.thread[1]
    fn, c = m.bound[(m.win, O['EVT_DESTROY'])]
    m.call(fn, a0=c, a1=0, count=4000000)
    expect(('free', job) not in m.calls, 'the window gone first: the job is the worker\'s now (not freed under it)')
    fn, arg = m.thread; m.calls = []
    m.call(fn, a0=arg, count=400000000)
    expect(('free', job) in m.calls and not [c for c in m.calls if c[0] in ('widget_set_text_utf8', 'widget_set_visible', 'timer_add')], 'the worker ends after: it frees the job and touches no widget')
    # a second load before the first ends: the first is the worker's alone, the second lands
    m = page(run=False)
    first = m.thread
    m.call(PSYMS['lspage_show'], a0=m.win, count=40000000)   # back in front
    second = m.thread; m.calls = []
    m.call(first[0], a0=first[1], count=400000000)
    expect(('free', first[1]) in m.calls, 'the older load, let go by the page, is freed by its worker')
    m.thread = second; finish(m)
    expect(total(m), 'the newer load lands')


def bitmap_tests(ctx):
    """The chart card and the rows against tools/lspage_model.py: a bar a day, the most heard day white, a day without a listen a stub, the rows' card corners and hairlines."""
    expect = ctx.expect
    fs = LS.week_fixture()
    m = page(fs)
    want = stats(fs, 0, LS.dayno(2026, 12, 6))
    bms = bitmaps(m)
    chev, chart, rows = bms[:2], bms[2], bms[3:]
    expect([b[:2] for b in chev] == [(O['POD_CHEV_W'] if 'POD_CHEV_W' in O else 10, 16)] * 2 and chart[:2] == (O['BHC_W'], O['LSC_H']) and [r[:2] for r in rows] == [(O['BHC_W'], O['LSR_H'])] * 3,
           f'the bitmaps: the two chevrons, the chart, the three rows ({[b[:2] for b in bms]})')
    bad = off(chart[2], *chart[:2], M.chart(want['day_secs'], 7))
    expect(not bad, f'the week\'s chart is the model\'s ({len(bad)} pixels differ, first {bad[:3]})')
    for k, r in enumerate(rows):
        bad = off(r[2], *r[:2], M.row(k == 0, k == 2), M.art_box)
        expect(not bad, f'row {k}: the card slice (corners {"top" if k == 0 else "bottom" if k == 2 else "none"}) and hairline are the model\'s ({len(bad)} pixels differ, first {bad[:3]})')
    art = rows[1][2]
    corner, centre = art[O['LSR_ART_Y'] * O['BHC_W'] + O['LSR_ART_X']], art[(O['LSR_ART_Y'] + 22) * O['BHC_W'] + O['LSR_ART_X'] + 22]
    card = (255 << 24) | (30 << 16) | (28 << 8) | 28
    expect(corner == card and centre != card, f'the artist\'s art: painted inside its circle (its placeholder), the card at its square\'s corner ({corner:#x}, {centre:#x})')
    # a month: thin bars, the month's days
    m = page(fs, run=False)
    tap(m, 'pod_lshead', 240, 18)   # Month
    finish(m)
    want = stats(fs, 1, LS.dayno(2026, 12, 6))
    chart = bitmaps(m)[2]
    bad = off(chart[2], *chart[:2], M.chart(want['day_secs'], 31))
    expect(text(m, 'pod_ls_period') == 'December 2026' and not bad, f'Month: December 2026, 31 thin bars as the model draws them ({len(bad)} pixels differ)')
    expect([text(m, f'pod_lc_d{k}') for k in range(7)] == ['1', '8', '15', '22', '29', '', ''], 'the month\'s day labels: 1, 8, 15, 22, 29')
    # an accent: the most heard day (and a selected one) in its fill, the rest as under Neutral
    m = page(fs, run=False); m.fs[ACCENT] = b'4\n'; finish(m)   # Teal (read at the bake)
    want, teal = stats(fs, 0, LS.dayno(2026, 12, 6)), M.hot_rgb('teal')
    chart = bitmaps(m)[2]
    bad = off(chart[2], *chart[:2], M.chart(want['day_secs'], 7, hot=teal))
    expect(teal != M.HOT and not bad, f'Teal: the most heard day\'s bar in the accent fill, the others grey ({len(bad)} pixels differ)')
    send(m, 'pod_lschart', 'EVT_POINTER_DOWN', O['BHC_X'] + M.geometry(7)[3] + 2 * M.geometry(7)[1] + 4, O['LSC_PY0'] + O['LSC_PH'] - 3); hold(m)
    chart = bitmaps(m)[2]
    bad = off(chart[2], *chart[:2], M.chart(want['day_secs'], 7, 2, hot=teal))
    expect(not bad, f'Teal: a held day in the accent fill ({len(bad)} pixels differ)')


def tap(m, name, x, y):
    touch(m, name, [(x, y)])


def press(m, name, down, up):
    """A press at down and its release at up, no move between (a view that takes no move)."""
    acc = []
    for i, (evt, (x, y)) in enumerate((('EVT_POINTER_DOWN', down), ('EVT_POINTER_UP', up))):
        e = m.alloc(0x30); m.u.mem_write(e, bytes(0x30)); m.setword(e + 8, 1000 + 40 * i); m.setword(e + 0x18, x); m.setword(e + 0x1c, y)
        fn, c = m.bound[(m.widgets[name], O[evt])]
        m.call(fn, a0=c, a1=e, count=40000000); acc += m.calls
    m.calls = acc


def touch(m, name, pts):
    """A press at pts[0], a move to each point after it, the release at the last."""
    w = m.widgets[name]
    evs = [('EVT_POINTER_DOWN', pts[0])] + [('EVT_POINTER_MOVE', p) for p in pts[1:]] + [('EVT_POINTER_UP', pts[-1])]
    acc = []
    for i, (evt, (x, y)) in enumerate(evs):
        e = m.alloc(0x30); m.u.mem_write(e, bytes(0x30)); m.setword(e + 8, 1000 + 40 * i); m.setword(e + 0x18, x); m.setword(e + 0x1c, y)
        fn, c = m.bound[(w, O[evt])]
        m.call(fn, a0=c, a1=e, count=40000000); acc += m.calls
    m.calls = acc   # (each call starts its own list: keep them all)


def send(m, name, evt, x=0, y=0, keep=False):
    """One pointer event (or a window event: name None, the page's window) to the handler bound for it; keep: add its calls to m.calls."""
    acc = m.calls if keep else []
    e = m.alloc(0x30); m.u.mem_write(e, bytes(0x30)); m.setword(e + 8, 1000); m.setword(e + 0x18, x); m.setword(e + 0x1c, y)
    fn, c = m.bound[(m.win if name is None else m.widgets[name], O[evt])]
    m.call(fn, a0=c, a1=e, count=40000000)
    m.calls = acc + m.calls


def hold(m):
    """The chart's hold timer fires (LSP_HOLD_MS after the press)."""
    m.call(PSYMS['lsp_hold_tick'], a0=0, count=40000000)


def paint_view(m, name):
    """The view's before-paint once: (style, text, rect) of each text it draws."""
    if not m.canvas_mem: m.canvas_mem = m.alloc(0x80)
    ev = m.alloc(0x40); m.u.mem_write(ev, bytes(0x40)); m.setword(ev + O['EVENT_PAINT_CANVAS'], m.canvas_mem)
    fn, c = m.bound[(m.widgets[name], O['EVT_BEFORE_PAINT'])]
    m.texts, m.text_styles, m.blits, m.fills = [], [], [], []
    m.call(fn, a0=c, a1=ev, count=400000000)
    return [(st, t, r) for st, (t, r) in zip(m.text_styles, m.texts)]


def total_runs(m): return [x for x in paint_view(m, 'pod_lshead') if x[0].startswith(('pod_ls_n', 'pod_ls_u'))]
def total(m):
    """The total the head paints: its (number, unit) pairs."""
    runs = [t for _, t, _ in total_runs(m)]
    return list(zip(runs[::2], runs[1::2]))


def text_tests(ctx):
    """The texts: the total in bold numbers and grey units, the counts, the difference, the daily average, the rows' names and times, the weekdays."""
    expect = ctx.expect
    fs = LS.week_fixture()
    m = page(fs)
    want = stats(fs, 0, LS.dayno(2026, 12, 6))
    t = tr('en_US')
    pairs = M.total(t, want['secs'])
    expect(text(m, 'pod_ls_sub') == f'{want["plays"]} plays · {want["songs"]} songs · {want["artists"]} artists', f'the counts line ({text(m, "pod_ls_sub")})')
    expect(text(m, 'pod_ls_delta') == M.delta(t, 0, want['secs'], want['prev_secs'], want['prev_plays']) != '', f'the difference ({text(m, "pod_ls_delta")})')
    expect(text(m, 'pod_lc_avg') == M.dur(t, (want['secs'] + 3) // 7), 'the daily average')
    expect([text(m, f'pod_lc_d{k}') for k in range(7)] == [l for l, _ in M.days_labels(t, want['first'], 7)] == ['Mon', 'Tue', 'Wed', 'Thu', 'Fri', 'Sat', 'Sun'], 'the weekdays from Monday')
    expect([text(m, f'pod_ls_t{k}') for k in range(3)] == ['2 plays'] + [M.dur(t, want['top'][k][0][0]) for k in (1, 2)] and want['top'][0][0][1] == 2, 'each row\'s figure: the top song\'s plays, the top artist\'s and album\'s time heard')
    got = total(m)
    expect(got == pairs, f'the total: {pairs} ({got})')
    # the period's name and the total in every language
    for loc in pod_i18n.LOCALES:
        tl = tr(loc)
        m = page(fs, loc)
        expect(text(m, 'pod_ls_period') == M.name(tl, 0, LS.dayno(2026, 11, 30), 7), f'{loc}: the week over two months ({text(m, "pod_ls_period")})')
        pairs = M.total(tl, want['secs'])
        got = total(m)
        expect(got == pairs, f'{loc}: the total {pairs} ({got})')
        tap(m, 'pod_lshead', 30, O['LSH_STEP_CY'])   # back a week: Nov 23 .. 29
        finish(m)
        expect(text(m, 'pod_ls_period') == M.name(tl, 0, LS.dayno(2026, 11, 23), 7), f'{loc}: a week in one month ({text(m, "pod_ls_period")})')
    t = tr('ge_DE')
    expect(M.name(t, 0, LS.dayno(2026, 11, 23), 7) == '23. – 29. Nov.' and M.name(tr('zh_CN'), 0, LS.dayno(2026, 11, 23), 7) == '11月23日 – 29日'
           and M.name(tr('en_US'), 0, LS.dayno(2026, 11, 23), 7) == 'Nov 23 – 29' and M.name(tr('ru_RU'), 0, LS.dayno(2026, 11, 23), 7) == '23 – 29 нояб.', 'the model: one month\'s week in German, Chinese, English, Russian')


def state_tests(ctx):
    """The empty period, the stepper's arrows (dim and inert at the ends, never past today's period), Week | Month."""
    expect = ctx.expect
    m = page({})
    c = bitmaps(m)[2]
    bad = off(c[2], *c[:2], M.chart([0] * 7, 7))
    expect(shown(m) == {'pod_lschart', 'pod_note0'} and text(m, 'pod_ls_sub') == '' and text(m, 'pod_ls_delta') == '' and text(m, 'pod_lc_avg') == M.dur(tr('en_US'), 0) and not bad,
           f'no listen: the chart stays (a stub a day, a 0 min average; {len(bad)} pixels differ) over "No listening this week" in place of Most Played ({shown(m)})')
    m.calls = []; tap(m, 'pod_lshead', 30, O['LSH_STEP_CY'])
    expect(not m.thread, 'no earlier data: the back arrow does nothing')
    tap(m, 'pod_lshead', 240, 18); finish(m)
    expect(shown(m) == {'pod_lschart', 'pod_note1'}, 'Month, empty: the chart over "No listening this month"')
    fs = LS.week_fixture()
    m = page(fs)
    m.thread = None; tap(m, 'pod_lshead', 290, O['LSH_STEP_CY'])
    expect(not m.thread, 'today\'s week: the forward arrow does nothing (later data in the files is not reachable past today)')
    tap(m, 'pod_lshead', 30, O['LSH_STEP_CY']); finish(m)
    expect(text(m, 'pod_ls_period') == 'Nov 23 – 29', 'back: the week before')
    m.thread = None; tap(m, 'pod_lshead', 290, O['LSH_STEP_CY'])
    expect(m.thread, 'from there forward is open again'); finish(m)
    expect(text(m, 'pod_ls_period') == 'Nov 30 – Dec 6', 'forward: this week')
    # a row with no entry hides, and the card closes round the others
    one = {'2026-12': 'M1L1\n' + LS.ln(LS.utc(2026, 12, 2, 9), 0, 200, '', '', 'Song', '/mnt/mmc/Music/x/s.flac')}
    m = page(one)
    rows = bitmaps(m)[3:]
    expect(shown(m) == {'pod_lschart', 'pod_sec0', 'pod_lsrow0'} and [r[:2] for r in rows] == [(O['BHC_W'], O['LSR_H'])] and not off(rows[0][2], *rows[0][:2], M.row(True, True), M.art_box),
           f'no artist, no album: only the song\'s row, a single card piece ({shown(m)})')
    # the pressed look: a row's card slice in the pressed fill (its corners and hairline kept, its art painted again) from the press to the release, an abort or the background
    m = page(fs)
    W, H, Y0 = O['BHC_W'], O['LSR_H'], O['LSR_ART_Y']
    press_rgb = (255 << 24) | (M.PRESS[2] << 16) | (M.PRESS[1] << 8) | M.PRESS[0]
    def rows_px(): return bitmaps(m)[3:]
    rest = rows_px()
    for k in (0, 1):
        send(m, f'pod_lsrow{k}', 'EVT_POINTER_DOWN', 150, 30)
        r = rows_px()
        bad = off(r[k][2], W, H, M.row(k == 0, False, True), M.art_box)
        inv = {c[1] for c in m.calls if c[0] == 'widget_invalidate_force'}
        expect(not bad and inv == {m.widgets[f'pod_lsrow{k}']} and all(r[i][2] == rest[i][2] for i in range(3) if i != k),
               f'row {k} pressed: its slice in the pressed fill ({"top corners" if k == 0 else "no corners"}, the hairline kept) as the model draws it, only it repainted ({len(bad)} pixels differ)')
        if k == 1:
            art = r[1][2]
            corner, centre = art[Y0 * W + O['LSR_ART_X']], art[(Y0 + 22) * W + O['LSR_ART_X'] + 22]
            expect(corner == press_rgb and centre == rest[1][2][(Y0 + 22) * W + O['LSR_ART_X'] + 22], f'the artist\'s art painted again over the pressed fill ({corner:#x}, {centre:#x})')
        send(m, f'pod_lsrow{k}', 'EVT_POINTER_UP', 150, 30 + O['SC_DRAG_PX'] + 10)
        expect(rows_px()[k][2] == rest[k][2] and not m.thread, f'row {k}: the release (a drag: nothing opens) brings the rest look back')
    for what, end in (('an abort (the list takes the scroll)', lambda: send(m, 'pod_lsrow2', 'EVT_POINTER_ABORT')), ('the page going to the background', lambda: send(m, None, 'EVT_WINDOW_TO_BG'))):
        send(m, 'pod_lsrow2', 'EVT_POINTER_DOWN', 150, 30)
        down = not off(rows_px()[2][2], W, H, M.row(False, True, True), M.art_box)
        end()
        expect(down and rows_px()[2][2] == rest[2][2], f'{what} clears the pressed row (bottom corners kept)')


def title_tests(ctx):
    """The large title: the asset's first item is "Listening Stats" as the Songs page's heading (in place of the top spacer) and the navbar's small title is hidden; the payload shows the small title once the large one has
    scrolled away (SG_COLLAPSE) and the fade while the list is scrolled. The ranking page keeps its small title."""
    expect = ctx.expect
    import pod_ui, pod_settings as ST
    root = pod_ui.build_cards_page(P.LISTENS_PAGE)
    lt = next(w for w in root.walk() if w.get('name') == 'label_title')
    sv = next(w for w in root.walk() if w.get('name') == 'pod_scrollview')
    first = sv.children[0]
    big = first.children[0] if first.children else None
    expect(lt.get('visible') == 'false' and first.get('name') == 'pod_title' and first.h == ST.TITLE_ITEM_H and big is not None and big.get('name') == 'pod_title_t'
           and (big.x, big.y, big.w, big.h) == (O['SG_TITLE_X'], 0, O['SG_TITLE_W'], O['SG_TITLE_H']) and big.get('sensitive') == 'false' and not any(w.get('name') == 'pod_top' for w in sv.children),
           'the asset: the small title hidden, the large title (pod_title_t, the Songs heading\'s box) first in the content in place of the top spacer')
    expect(ST.layout(P.LISTENS_PAGE.layout)[0][0][1] == 0 and ST.layout(P.LISTENS_PAGE.layout)[0][1][1] == ST.TITLE_ITEM_H and 'Listening Stats' in pod_i18n.TEXT, 'the layout: the title at 0, the head under it; the title is translated')
    rk = pod_ui.build_cards_page(P.LSRANK_PAGE)
    expect(next(w for w in rk.walk() if w.get('name') == 'label_title').get('visible') != 'false' and not any(w.get('name') == 'pod_title' for w in rk.walk()), 'the ranking page keeps its small title, no large one')
    expect(next(w for w in rk.walk() if w.get('name') == 'pod_lklist').get('sensitive') != 'false', 'the ranking page\'s rows take the touch (a row\'s tap plays or opens)')
    m = page()
    vis = lambda n: m.props.get((m.widgets[n], 'visible'), 1)
    expect(vis('label_title') == 0 and vis('img_nb_fade') == 0, 'at rest: the small title and the fade hidden')
    sv = m.widgets['pod_scrollview']
    for off_y, on, what in ((O['SG_COLLAPSE'] - 1, 0, 'the large title not yet gone'), (O['SG_COLLAPSE'], 1, 'the large title scrolled away'), (0, 0, 'back at the top')):
        m.setword(sv + O['SC_YOFF'], off_y)
        fn, c = m.bound[(sv, O['EVT_SCROLL'])]
        m.call(fn, a0=c, a1=0, count=4000000)
        expect(vis('label_title') == on and vis('img_nb_fade') == (1 if off_y > 0 else 0), f'scrolled to {off_y} ({what}): the small title {"shown" if on else "hidden"}, the fade {"shown" if off_y else "hidden"}')


def baseline_tests(ctx):
    """The total's numbers and units on one baseline: the head paints each run in a line box its px high (so the middle alignment adds nothing) whose top is the font's ascent at that px above LSH_BASE; the ascents in
    offsets.inc are the shipped fonts' (default.ttf for the units, lyrics.ttf, the bold face, for the numbers; both the same vertical metrics); each run follows the one before by its measured width and gap."""
    expect = ctx.expect
    raw = os.path.join(WORK, 'rootfs', 'release', 'assets', 'default', 'raw', 'fonts')
    fonts = {n: StbFont(os.path.join(raw, n + '.ttf')) for n in ('default', 'lyrics')}
    num, unit = (O['LSH_NUM_PX'], O['LSH_NUM_ASC']), (O['LSH_UNIT_PX'], O['LSH_UNIT_ASC'])
    expect(all(f.baseline(px) == asc for f in fonts.values() for px, asc in (num, unit)),
           f'LSH_NUM_ASC and LSH_UNIT_ASC are the fonts\' ascent at their px ({[(n, f.baseline(num[0]), f.baseline(unit[0])) for n, f in fonts.items()]})')
    for fs, what in ((LS.week_fixture(), 'hours and minutes'), ({'2026-12': 'M1L1\n' + LS.ln(LS.utc(2026, 12, 2, 9), 0, 200, 'A', 'B', 'Song', '/mnt/mmc/Music/x/s.flac')}, 'minutes only'), ({}, 'an empty week (0)')):
        m = page(fs)
        runs = total_runs(m)
        bad = [(st, r) for st, _, r in runs if r[3] != (unit if 'pod_ls_u' in st else num)[0] or r[1] + (unit if 'pod_ls_u' in st else num)[1] != O['LSH_BASE']]
        expect(runs and len(runs) % 2 == 0 and not bad, f'{what}: every number and unit drawn with its baseline on LSH_BASE ({runs}, off {bad})')
        xs = [r[0] for _, _, r in runs]
        gaps = [O['LSH_NUM_GAP'] if k % 2 == 0 else O['LSH_UNIT_GAP'] for k in range(len(runs) - 1)]
        expect(xs[0] == O['LSH_X'] and all(xs[k + 1] == xs[k] + runs[k][2][2] + gaps[k] for k in range(len(runs) - 1)), f'{what}: the runs from LSH_X, each after the one before and its gap ({xs})')
    hidden = {n: m.props.get((m.widgets[n], 'visible'), 1) for n in ('pod_ls_n0', 'pod_ls_u0')}
    expect(not [c for c in m.calls if c[0] in ('widget_move', 'widget_resize') and c[1] in (m.widgets['pod_ls_n0'], m.widgets['pod_ls_u0'])], f'the total\'s labels are not placed: they only carry the styles ({hidden})')


def chart_touch_tests(ctx):
    """A week's chart takes a hold: a press arms the hold timer and changes nothing (a scroll that starts on the chart does not flash); LSP_HOLD_MS later the bar under the finger is selected (the header line its
    date and time heard, its bar in the hot colour and the others grey, as the model draws it), a sideways slide selects at once and follows the finger; the release, an abort, a mostly vertical move (the list's
    scroll), the background and a reload clear it back to Daily average. The hit test is the model's (the nearest bar by x, anywhere on the card). A month's chart takes no touch. Only the chart is drawn again."""
    expect = ctx.expect
    fs = LS.week_fixture()
    t = tr('en_US')
    want = stats(fs, 0, LS.dayno(2026, 12, 6))
    secs, first = want['day_secs'], want['first']
    cx = lambda i: O['BHC_X'] + M.geometry(7)[3] + i * M.geometry(7)[1] + M.geometry(7)[0] // 2
    by = O['LSC_PY0'] + O['LSC_PH'] - 3
    avg = M.dur(t, (want['secs'] + 3) // 7)
    def chart_px(m): return bitmaps(m)[2]
    def overview(m): return text(m, 'pod_lc_cap') == 'Daily average' and text(m, 'pod_lc_avg') == avg and not off(chart_px(m)[2], *chart_px(m)[:2], M.chart(secs, 7))
    m = page(fs)
    expect(text(m, 'pod_lc_cap') == 'Daily average' and text(m, 'pod_lc_avg') == avg, 'no day held: Daily average')
    send(m, 'pod_lschart', 'EVT_POINTER_DOWN', cx(2), by)
    expect(('timer_add', PSYMS['lsp_hold_tick'], O['LSP_HOLD_MS']) in m.calls and not [c for c in m.calls if c[0] in ('widget_set_text_utf8', 'widget_invalidate_force')],
           'a press arms the hold timer and changes nothing yet')
    hold(m)
    c = chart_px(m)
    bad = off(c[2], *c[:2], M.chart(secs, 7, 2))
    expect(text(m, 'pod_lc_cap') == M.day_name(t, first + 2) == 'Wed, Dec 2' and text(m, 'pod_lc_avg') == M.dur(t, secs[2]) and not bad,
           f'held on Wednesday\'s bar: its date and time heard, the bar hot and the others grey ({text(m, "pod_lc_cap")}, {text(m, "pod_lc_avg")}, {len(bad)} pixels differ)')
    sets = {c[1] for c in m.calls if c[0] == 'widget_set_text_utf8'}
    inv = {c[1] for c in m.calls if c[0] == 'widget_invalidate_force'}
    expect(sets <= {m.widgets['pod_lc_cap'], m.widgets['pod_lc_avg']} and inv == {m.widgets['pod_lschart']} and not m.thread, 'only the chart\'s header line and bitmap change: no reload, nothing else repainted')
    send(m, 'pod_lschart', 'EVT_POINTER_MOVE', cx(5), by + 4)
    c = chart_px(m)
    expect(text(m, 'pod_lc_cap') == M.day_name(t, first + 5) and not off(c[2], *c[:2], M.chart(secs, 7, 5)), f'sliding sideways: the bar under the finger (Saturday) ({text(m, "pod_lc_cap")})')
    send(m, 'pod_lschart', 'EVT_POINTER_UP', cx(5), by + 4)
    expect(overview(m), 'the release: back to Daily average and the most heard day hot')
    # a quick tap: nothing selected, the hold timer stopped
    send(m, 'pod_lschart', 'EVT_POINTER_DOWN', cx(4), by); send(m, 'pod_lschart', 'EVT_POINTER_UP', cx(4), by, keep=True)
    expect(('timer_remove', 0x777) in m.calls and text(m, 'pod_lc_cap') is None, 'a quick tap selects nothing and stops the hold timer')
    m.calls = []; hold(m)
    expect(text(m, 'pod_lc_cap') is None, 'a late hold tick after the release does nothing')
    # a sideways slide selects at once, without the hold
    send(m, 'pod_lschart', 'EVT_POINTER_DOWN', cx(0), by); send(m, 'pod_lschart', 'EVT_POINTER_MOVE', cx(0) + O['SC_DRAG_PX'] + 20, by + 2)
    expect(text(m, 'pod_lc_cap') == M.day_name(t, first + M.bar_at(cx(0) + O['SC_DRAG_PX'] + 20)), f'a sideways slide past SC_DRAG_PX selects at once ({text(m, "pod_lc_cap")})')
    send(m, 'pod_lschart', 'EVT_POINTER_UP', cx(1), by)
    # a vertical move is the list's scroll: nothing selected, or the selection cleared
    send(m, 'pod_lschart', 'EVT_POINTER_DOWN', cx(1), by); send(m, 'pod_lschart', 'EVT_POINTER_MOVE', cx(1) + 2, by - 30, keep=True); hold(m)
    expect(text(m, 'pod_lc_cap') is None and not [c for c in m.calls if c[0] == 'widget_invalidate_force'], 'a vertical move before the hold: no selection, no repaint, the hold tick finds no press')
    send(m, 'pod_lschart', 'EVT_POINTER_UP', cx(1) + 2, by - 30)
    send(m, 'pod_lschart', 'EVT_POINTER_DOWN', cx(3), by); hold(m)
    send(m, 'pod_lschart', 'EVT_POINTER_MOVE', cx(3) + 3, by - 40)
    expect(overview(m), 'a vertical move while held (the list takes the scroll): the selection cleared')
    for what, end in (('an abort (the scroll view takes the drag)', lambda: send(m, 'pod_lschart', 'EVT_POINTER_ABORT')),
                      ('the page going to the background', lambda: send(m, None, 'EVT_WINDOW_TO_BG'))):
        send(m, 'pod_lschart', 'EVT_POINTER_DOWN', cx(6), by); hold(m)
        held = text(m, 'pod_lc_cap') == M.day_name(t, first + 6)
        end()
        expect(held and overview(m), f'{what} clears the held day')
    # the hit test against the model: the nearest bar by x, anywhere on the card
    miss = []
    for x, y in [(x, y) for y in (4, O['LSC_PY0'] + 30, O['LSC_H'] - 1) for x in range(0, 320, 9)]:
        send(m, 'pod_lschart', 'EVT_POINTER_DOWN', x, y); hold(m)
        got = text(m, 'pod_lc_cap')
        if got != M.day_name(t, first + M.bar_at(x)): miss.append((x, y, M.bar_at(x), got))
        send(m, 'pod_lschart', 'EVT_POINTER_UP', x, y)
    expect(not miss, f'the hold\'s bar is the model\'s (the nearest by x, the first or last beside the bars) ({miss[:3]})')
    expect(M.bar_at(cx(3) - 19) == 3 and M.bar_at(cx(3) + 18) == 3 and M.bar_at(cx(3) + 19) == 4 and M.bar_at(0) == 0 and M.bar_at(319) == 6, 'the model: a bar owns its pitch')
    # a reload clears it
    send(m, 'pod_lschart', 'EVT_POINTER_DOWN', cx(2), by); hold(m)
    m.call(PSYMS['lspage_show'], a0=m.win, count=40000000); finish(m)
    expect(text(m, 'pod_lc_cap') == 'Daily average', 'a reload (back in front) clears it')
    m.calls = []; hold(m)
    expect(text(m, 'pod_lc_cap') is None, '... and the hold it had is gone')
    # a month's chart takes no touch
    tap(m, 'pod_lshead', 240, 18); finish(m)
    send(m, 'pod_lschart', 'EVT_POINTER_DOWN', cx(2), by); hold(m)
    send(m, 'pod_lschart', 'EVT_POINTER_MOVE', cx(2) + 40, by, keep=True); send(m, 'pod_lschart', 'EVT_POINTER_UP', cx(2) + 40, by, keep=True)
    expect(text(m, 'pod_lc_cap') is None and not [c for c in m.calls if c[0] in ('timer_add', 'widget_invalidate_force')], 'Month: no hold timer, no selection, nothing repainted')
    # the date in every language
    for loc in pod_i18n.LOCALES:
        m = page(fs, loc)
        send(m, 'pod_lschart', 'EVT_POINTER_DOWN', cx(6), by); hold(m)
        expect(text(m, 'pod_lc_cap') == M.day_name(tr(loc), first + 6), f'{loc}: the held day\'s date ({text(m, "pod_lc_cap")})')
    expect(M.day_name(tr('ge_DE'), first + 6) == 'So., 6. Dez.' and M.day_name(tr('zh_CN'), first + 6) == '12月6日 周日', 'the model: Sunday Dec 6 in German and Chinese')


HOME = ('pod_lsweek', 'pod_lw_cap', 'pod_lw_total')


def home(fs=None, files=None, card=True):
    """The Home card: the ledger fs on the card (None: the week fixture), files on /mnt/data, the section and the menu's list registered (menu_lsweek arranges the list), pod_open_listens trapped, lshome_start run."""
    m = LS.reader(LS.week_fixture() if fs is None else fs, card=card); m.wall = NOW
    for k, v in (files or {}).items(): m.fs[k] = v
    for n in HOME: m.widget(n)
    m.props[(m.widgets['pod_lsweek'], 'visible')] = m.props[(m.widgets['pod_lsweek'], 'sensitive')] = 0   # (hidden and insensitive in the asset)
    m.widgets['pod_scrollview'] = m.alloc(0x100); m.u.mem_write(m.widgets['pod_scrollview'], bytes(0x100))
    for i in range(len(P.MENU.rows)): m.widget(f'pod_row{i}')
    hook, at = m._hook, PSYMS['pod_open_listens']
    def trap(u, a, s, d):
        if a != at: return hook(u, a, s, d)
        m.calls.append(('pod_open_listens',)); u.reg_write(UC_MIPS_REG_V0, 0); u.reg_write(UC_MIPS_REG_PC, u.reg_read(UC_MIPS_REG_RA))
    m._hook = trap; m.handlers[at] = 'pod_open_listens'
    m.win = home_start(m)
    return m


def home_start(m):
    win = m.alloc(0x80); m.calls = []
    m.call(PSYMS['lshome_start'], a0=win, count=40000000)
    return win


def home_tick(m): m.calls = []; return m.call(PSYMS['lhc_tick'], a0=0, count=40000000)
def home_fg(m):
    fn, c = m.bound[(m.win, O['EVT_WINDOW_TO_FG'])]; m.calls = []
    m.call(fn, a0=c, a1=0, count=40000000)
def home_load(m):
    """The timer starts the worker, the worker runs, the timer takes its result."""
    r = home_tick(m)
    if not m.thread: return r
    fn, arg = m.thread; m.thread = None
    m.call(fn, a0=arg, count=400000000)
    return home_tick(m)
def home_up(m): return all(m.props.get((m.widgets['pod_lsweek'], k), 1) == 1 for k in ('visible', 'sensitive'))
def home_hidden(m): return all(m.props.get((m.widgets['pod_lsweek'], k), 1) == 0 for k in ('visible', 'sensitive'))
def home_card_px(m): return next(b for b in bitmaps(m) if b[:2] == (O['BHC_W'], O['LHC_H']))
def ticked(m): return ('timer_add', PSYMS['lhc_tick'], O['LHC_MS']) in m.calls


def home_tests(ctx):
    """The Listening Stats card on Home: the week loaded on a worker started from the section's timer (nothing read on the UI thread, Home's open never waits), shown with the total and the seven bars as the model
    draws them; loaded again only when the ledger was written or the day changed; hidden (and insensitive) with either switch off, no listen ever or no card (an empty week after earlier listens stays, at 0 min); a tap on the card opens the page; a worker that
    outlives Home frees its own job; the cache serves the next Home at once; an accent colours the most heard day."""
    expect = ctx.expect
    fs, t = LS.week_fixture(), tr('en_US')
    want = stats(fs, LM.LAST7, LS.dayno(2026, 12, 6))
    m = home(fs)
    expect(home_hidden(m) and ticked(m) and not [c for c in m.calls if c[0] == 'pthread_create' or (c[0] == 'open' and '/listens/' in str(c[1]))],
           'Home opens: the section stays hidden, the timer is armed, no worker yet and no ledger file read on the UI thread')
    r = home_tick(m)
    job = m.thread[1] if m.thread else None
    expect(r == RET_REPEAT and job and ('pthread_detach', 0x1234) in m.calls and not [c for c in m.calls if c[0] == 'open' and '/listens/' in str(c[1])], 'the first tick starts the worker (detached); the UI thread reads nothing')
    fn, arg = m.thread; m.thread = None; m.calls = []
    m.call(fn, a0=arg, count=400000000)
    frees = [c for c in m.calls if c[0] == 'free']
    expect(not [c for c in m.calls if c[0] in ('widget_set_text_utf8', 'widget_set_visible', 'timer_add')] and ('free', job) not in m.calls and len(frees) >= 2,
           f'the worker touches no widget and frees the reader\'s tables and its result copy, not the job ({len(frees)} frees)')
    expect(home_tick(m) == O['RET_OK'] and ('free', job) in m.calls, 'the timer takes the result and lets the job go')
    c = home_card_px(m)
    bad = off(c[2], *c[:2], M.home_card(want['day_secs']))
    expect(home_up(m) and text(m, 'pod_lw_total') == M.dur(t, want['secs']) and not bad,
           f'the card: shown, the week\'s total ({text(m, "pod_lw_total")}), the seven bars as the model draws them ({len(bad)} pixels differ, first {bad[:3]})')
    ev = m.alloc(0x40); m.u.mem_write(ev, bytes(0x40)); m.setword(ev + O['EVENT_PAINT_CANVAS'], m.alloc(0x80))
    fn, cx = m.bound[(m.widgets['pod_lsweek'], O['EVT_BEFORE_PAINT'])]; m.blits = []
    m.call(fn, a0=cx, a1=ev, count=4000000)
    dst = [b[2][:2] for b in m.blits]
    expect(dst == [(O['BHC_X'], O['LHC_TOP']), (O['LIST_CHEV_X'], O['LHC_TOP'] + (O['LHC_H'] - 16) // 2)], f'paint: the card at BHC_X, LHC_TOP and the chevron centred on it at LIST_CHEV_X ({dst})')
    # back in front with nothing written: no load
    home_fg(m)
    expect(home_up(m) and not ticked(m) and not m.thread, 'back in front, the ledger unchanged and the same day: no load, the card as it was')
    # a listen written: the next return to the front loads again
    m.call(PSYMS['listens_more'], a0=LS.utc(2026, 11, 30, 10), a1=600, a2=202611, count=40000000)
    home_fg(m)
    expect(home_up(m) and ticked(m), 'the ledger written since: back in front, the card stays and the timer loads again')
    home_load(m)
    expect(text(m, 'pod_lw_total') == M.dur(t, want['secs'] + 600), f'the new total ({text(m, "pod_lw_total")})')
    # taps
    sec = 'pod_lsweek'
    m.calls = []; press(m, sec, (150, O['LHC_TOP'] + 30), (152, O['LHC_TOP'] + 31))
    expect(('pod_open_listens',) in m.calls, 'a tap on the card opens Listening Stats')
    m.calls = []; press(m, sec, (150, O['LHC_TOP'] - 4), (150, O['LHC_TOP'] - 4))
    expect(('pod_open_listens',) not in m.calls, 'a tap in the air above the card opens nothing')
    m.calls = []; press(m, sec, (150, O['LHC_TOP'] + 30), (150, O['LHC_TOP'] + 30 - O['SC_DRAG_PX']))
    expect(('pod_open_listens',) not in m.calls, 'a drag (the list\'s scroll) opens nothing')
    # the pressed look: the card in the pressed fill (corners in the alpha, the bars as they were) from the press to the release, an abort or the background
    m = home(fs); home_load(m)   # (the fixture's week: the model's bars)
    secs = want['day_secs']
    rest = home_card_px(m)[2]
    for what, end in (('the release', lambda: send(m, sec, 'EVT_POINTER_UP', 150, O['LHC_TOP'] + 30 - O['SC_DRAG_PX'])),
                      ('an abort (the list takes the scroll)', lambda: send(m, sec, 'EVT_POINTER_ABORT')), ('Home going to the background', lambda: send(m, None, 'EVT_WINDOW_TO_BG'))):
        send(m, sec, 'EVT_POINTER_DOWN', 150, O['LHC_TOP'] + 30)
        c = home_card_px(m)
        bad = off(c[2], *c[:2], M.home_card(secs, down=True))
        inv = ('widget_invalidate_force', m.widgets[sec]) in [c[:2] for c in m.calls]
        end()
        expect(not bad and inv and home_card_px(m)[2] == rest, f'pressed: the card in the pressed fill as the model draws it ({len(bad)} pixels differ); {what} brings the rest look back')
        home_fg(m)
    send(m, sec, 'EVT_POINTER_DOWN', 150, O['LHC_TOP'] - 4)
    expect(home_card_px(m)[2] == rest, 'a press in the air above the card: no pressed look')
    send(m, sec, 'EVT_POINTER_UP', 150, O['LHC_TOP'] - 4)
    # the next day is another window: hidden at once, then loaded for it (a Monday: the last 7 days still hold the days of the calendar week before)
    m.wall += LS.DAY
    home_fg(m)
    expect(home_hidden(m) and ticked(m), 'the next day: the old window is hidden at once (a new day makes the cache stale) and the timer loads the new one')
    home_load(m)
    nxt = stats(fs, LM.LAST7, LS.dayno(2026, 12, 7))
    cal = stats(fs, 0, LS.dayno(2026, 12, 7))
    c = home_card_px(m)
    bad = off(c[2], *c[:2], M.home_card(nxt['day_secs']))
    expect(home_up(m) and text(m, 'pod_lw_total') == M.dur(t, nxt['secs']) and not bad, f'the last 7 days as the model reads it ({text(m, "pod_lw_total")}, {len(bad)} pixels differ)')
    expect(nxt['secs'] > cal['secs'] and nxt['day_secs'][:6] == want['day_secs'][1:],
           f'early in a calendar week the card holds the days of the week before ({nxt["secs"]} s against the calendar week\'s {cal["secs"]} s)')
    expect(nxt['day_secs'][6] == 200 and nxt['day_secs'][6] == stats(fs, 0, LS.dayno(2026, 12, 7))['day_secs'][0] and not bad, 'the rightmost bar is today (the fixture\'s 200 s listen of Monday Dec 7, the calendar week\'s first bar too)')
    # Home closed while a load runs: the worker frees its own job and touches nothing; the cache serves the next Home at once
    m = home(fs); home_load(m)
    m.call(PSYMS['listens_more'], a0=LS.utc(2026, 11, 30, 10), a1=60, a2=202611, count=40000000)
    home_fg(m); home_tick(m)
    job = m.thread[1]
    fn, c = m.bound[(m.win, O['EVT_DESTROY'])]
    m.call(fn, a0=c, a1=0, count=4000000)
    fn, arg = m.thread; m.thread = None; m.calls = []
    m.call(fn, a0=arg, count=400000000)
    expect(('free', job) in m.calls and not [c for c in m.calls if c[0] in ('widget_set_text_utf8', 'widget_set_visible', 'timer_add')], 'Home gone under a load: the worker frees the job and touches no widget')
    m.props[(m.widgets['pod_lsweek'], 'visible')] = m.props[(m.widgets['pod_lsweek'], 'sensitive')] = 0
    m.win = home_start(m)
    expect(home_up(m) and ticked(m) and not [c for c in m.calls if c[0] == 'pthread_create'], 'a new Home: the kept week shown at once; it was written since, so the timer loads it again')
    # hidden: its switch off, no listen ever, no card; recording off does not hide it
    m = home(fs, {LSHOME: b'0\n'})
    expect(home_hidden(m) and not ticked(m), 'Settings > Home Screen > Sections > Listening Stats off: hidden, nothing loaded')
    m = home(fs, {RECORD: b'0\n'})
    home_load(m)
    expect(home_up(m) and text(m, 'pod_lw_total') == M.dur(t, stats(fs, LM.LAST7, LS.dayno(2026, 12, 6))['secs']), 'recording off: the card still shows the week kept so far')
    m = home({'2026-10': fs['2026-11']}); home_load(m)
    c = home_card_px(m)
    bad = off(c[2], *c[:2], M.home_card([0] * 7))
    expect(home_up(m) and text(m, 'pod_lw_total') == M.dur(t, 0) and not bad, f'a week without a listen after earlier ones: shown at 0 min, a stub a day ({len(bad)} pixels differ)')
    m = home({}); home_load(m)
    expect(home_hidden(m), 'no listen ever: hidden')
    m = home(fs, card=False); home_load(m)
    expect(home_hidden(m), 'no card: hidden')
    m = home(fs); home_load(m)
    m.fs[LSHOME] = b'0\n'; home_fg(m)
    expect(home_hidden(m), 'switched off on Settings: hidden at the return to Home')
    # an accent: the most heard day in its fill
    m = home(fs, {ACCENT: b'4\n'}); home_load(m)
    c = home_card_px(m)
    bad = off(c[2], *c[:2], M.home_card(want['day_secs'], M.hot_rgb('teal')))
    expect(not bad, f'Teal: the most heard day\'s bar in the accent fill ({len(bad)} pixels differ)')


RANK = ['pod_lkhead','pod_lklist', 'pod_scrollview', 'pod_lk_period', 'pod_note0', 'pod_note1', 'pod_lk_son', 'pod_lk_soff', 'pod_lk_rk', 'pod_lk_rg', 'pod_lk_nm', 'pod_lk_sb', 'pod_lk_tm', 'pod_lk_pl']
RET_REPEAT = 8


def rank(fs=None, row=0, loc='en_US', worker=True):
    """The dashboard of fs landed, then a tap on Most Played row `row`: the ranking page's window (its widgets its own, by m.lookups; the style labels also by name) opened by pod_open_lsrank, trapped to run
    lsrank_show on it. With worker the paths' worker runs."""
    m = page(fs, loc)
    win, w = m.alloc(0x80), {}
    for n in RANK:
        w[n] = m.alloc(0x100); m.u.mem_write(w[n], bytes(0x100)); m.lookups[(win, n)] = w[n]
        if n.startswith('pod_lk'): m.widgets[n] = w[n]
    for n in ('pod_note0', 'pod_note1'): m.props[(w[n], 'visible')] = 0
    m.load_image = 0; m.images['albumcover_s'] = (64, 64, bytes((90, 90, 96, 255)) * (64 * 64))   # the no-cover picture, opaque
    hook, at = m._hook, PSYMS['pod_open_lsrank']
    def trap(u, a, s, d):
        if a != at: return hook(u, a, s, d)
        m.calls.append(('pod_open_lsrank',)); u.reg_write(UC_MIPS_REG_A0, win); u.reg_write(UC_MIPS_REG_PC, PSYMS['lsrank_show'])
    m._hook = trap; m.handlers[at] = 'pod_open_lsrank'
    m.thread = None; m.calls = []; nt = len(m.timers)
    tap(m, f'pod_lsrow{row}', 150, 30)
    m.rk, m.rkwin, m.rktimer = w, win, m.timers[nt:]
    m.rkjob = m.thread[1] if m.thread else None
    if worker and m.thread:
        fn, arg = m.thread; m.thread = None; m.call(fn, a0=arg, count=400000000)
    return m


def ticks(m, most=80):
    """The ranking page's art timer run until it stops (or most ticks): the ticks that asked for more."""
    fn, n = m.rktimer[-1][0], 0
    while n < most and m.call(fn, a0=0, count=400000000) == RET_REPEAT: n += 1
    return n


def paint(m):
    """The rows' view painted once: its texts (text, rect) with their styles, its blits and its fills."""
    if not m.canvas_mem: m.canvas_mem = m.alloc(0x80)
    ev = m.alloc(0x40); m.u.mem_write(ev, bytes(0x40)); m.setword(ev + O['EVENT_PAINT_CANVAS'], m.canvas_mem)
    fn, c = m.bound[(m.rk['pod_lklist'], O['EVT_BEFORE_PAINT'])]
    m.texts, m.text_styles, m.blits, m.fills = [], [], [], []
    m.call(fn, a0=c, a1=ev, count=400000000)
    return list(zip(m.text_styles, m.texts))


def rtext(m, name):
    got = [c[2] for c in m.calls if c[0] == 'widget_set_text_utf8' and c[1] == m.rk[name]]
    return got[-1].encode('latin-1').decode('utf-8') if got else None


def rvis(m, name): return m.props.get((m.rk[name], 'visible'), 1) == 1


def fits(drawn, full): return drawn == full or (drawn.endswith('…') and full.startswith(drawn[:-1]))


def rank_tests(ctx):
    """The ranking page behind a Most Played row: the rankings copied from the dashboard, the songs' paths read on its worker, the rows in view painted (rank, name, sub line, time heard, plays, hairlines), the art made a row
    a tick (a song's after its path), cut in the alpha as the model says, Songs | Artists | Albums switching without a read, an empty kind's note, the job's lifetime."""
    expect = ctx.expect
    fs = LS.week_fixture()
    want = stats(fs, 0, LS.dayno(2026, 12, 6))
    t = tr('en_US')
    m = rank(fs, 0, worker=False)
    expect(('pod_open_lsrank',) in m.calls and m.rkjob and ('pthread_detach', 0x1234) in m.calls and m.rktimer, 'a tap on the top song: the page opens, its paths\' worker starts (detached) and the art timer')
    expect(rtext(m, 'pod_lk_period') == 'Nov 30 – Dec 6' and rvis(m, 'pod_lklist') and not rvis(m, 'pod_note0') and not rvis(m, 'pod_note1'), 'the period the dashboard shows, the rows shown, no note')
    n = min(len(want['top'][0]), O['LSS_TOP'])
    expect(('widget_resize', m.rk['pod_lklist'], O['BHC_LIST_W'], n * O['LKR_H']) in m.calls, f'the rows\' view is as high as its {n} rows')
    m.bitmaps.clear()
    ticks(m, 5)
    expect(not m.bitmaps, 'before the songs\' paths are read: no song\'s art is made (the timer waits)')
    fn, arg = m.thread; m.thread = None; m.call(fn, a0=arg, count=400000000)
    got = paint(m)
    rows = M.rank_rows(t, want['top'][0], song=True)
    shown = rows[:min(n, 450 // O['LKR_H'] + 1)]
    styles = lambda s: [x for st, x in got if st == s]
    expect([x for x, _ in styles('pod_lk_rk')] == [r[0] for r in shown[:3]] and [x for x, _ in styles('pod_lk_rg')] == [r[0] for r in shown[3:]], 'the ranks of the rows in view: the first three in ink, the others grey')
    names, subs = [x for x, _ in styles('pod_lk_nm')], [x for x, _ in styles('pod_lk_sb')]
    expect(len(names) == len(shown) and all(fits(a, r[1]) for a, r in zip(names, shown)) and len(subs) == len([r for r in shown if r[2]]) and all(fits(a, s) for a, s in zip(subs, [r[2] for r in shown if r[2]])),
           f'each row\'s title and artist, cut with an ellipsis to their room ({names[:3]})')
    expect([x for x, _ in styles('pod_lk_tm')] == [r[3] for r in shown] and [x for x, _ in styles('pod_lk_pl')] == [r[4] for r in shown], 'the plays (ink) and the time heard (grey) of each song\'s row')
    expect(all(r[0] + r[2] == O['LKR_R'] for st, (_, r) in got if st in ('pod_lk_tm', 'pod_lk_pl')) and all(r[0] == O['LKR_TEXT_X'] for st, (_, r) in got if st in ('pod_lk_nm', 'pod_lk_sb')),
           'the times and plays end at LKR_R, the names start at LKR_TEXT_X')
    hairs = [f for f in m.fills if f[1] == O['LKR_TEXT_X']]
    expect(len(hairs) == len(shown) - (len(shown) == n) and all(f[2] == (i + 1) * O['LKR_H'] - 1 for i, f in enumerate(hairs)), f'a hairline under each row but the last ({len(hairs)})')
    left = ticks(m)
    arts = list(m.bitmaps.values())
    expect(left == n and len(arts) == n and all((w, h) == (O['LSR_ART'], O['LSR_ART']) for _, w, h in arts), f'the art: one row a tick, each row\'s {O["LSR_ART"]} px bitmap, then the timer stops ({left} ticks, {len(arts)} bitmaps)')
    A = O['LSR_ART']
    px = [struct.unpack(f'<{A * A}I', m.u.mem_read(d, A * A * 4)) for d, _, _ in arts]
    bad = [(i, x, y) for i, p in enumerate(px) for y in range(A) for x in range(A) if abs((p[y * A + x] >> 24) - M.rank_alpha(x, y)) > 1]
    expect(not bad, f'a song\'s art is cut in the alpha with the model\'s rounded corners ({len(bad)} pixels differ, first {bad[:3]})')
    paint(m)
    expect(len(m.blits) == len(shown) and all(dst[:2] == (O['LKR_ART_X'], i * O['LKR_H'] + O['LKR_ART_Y']) for i, (_, _, dst) in enumerate(m.blits)),
           f'the art of each row in view, at LKR_ART_X, LKR_ART_Y ({[b[2] for b in m.blits[:2]]})')
    # Artists: no read, the artists' ranking, no sub line, the art round
    m.calls = []; m.bitmaps.clear()
    tap(m, 'pod_lkhead', O['BHC_X'] + O['BHC_W'] // 2, O['LKH_SEG_Y'] + 18)
    expect(not m.thread and not [c for c in m.calls if c[0] == 'open' and '/listens/' in str(c[1])], 'Artists: no worker, no ledger read (the rankings are held)')
    got = paint(m)
    rows = M.rank_rows(t, want['top'][1])
    shown = rows[:min(len(rows), 450 // O['LKR_H'] + 1)]
    expect([x for st, (x, _) in got if st == 'pod_lk_nm'] == [r[1] for r in shown] and not [1 for st, _ in got if st == 'pod_lk_sb'] and [x for st, (x, _) in got if st == 'pod_lk_tm'] == [r[3] for r in shown],
           f'Artists: each artist\'s name alone, its time heard ({[x for st, (x, _) in got if st == "pod_lk_nm"]})')
    expect(all(r[1] == O['LKR_H'] // 2 - 12 + i * O['LKR_H'] for i, (_, r) in enumerate((x for st, x in got if st == 'pod_lk_nm'))), 'an artist\'s name is centred in its row')
    ticks(m)
    p = [struct.unpack(f'<{A * A}I', m.u.mem_read(d, A * A * 4)) for d, _, _ in m.bitmaps.values()]
    expect(p and all(q[0] >> 24 == 0 and q[22 * A + 22] >> 24 == 255 for q in p), 'an artist\'s art (its placeholder) is round: clear at the square\'s corner, whole in the middle')
    # Albums, then the top album's tap opens on Albums
    tap(m, 'pod_lkhead', O['BHC_X'] + O['BHC_W'] - 20, O['LKH_SEG_Y'] + 18)
    got = paint(m)
    rows = M.rank_rows(t, want['top'][2])
    expect([x for st, (x, _) in got if st == 'pod_lk_nm'] == [r[1] for r in rows[:len(rows)]][:450 // O['LKR_H'] + 1] and [x for st, (x, _) in got if st == 'pod_lk_sb'] == [r[2] for r in rows][:450 // O['LKR_H'] + 1],
           'Albums: each album and its artist')
    m = rank(fs, 2)
    got = paint(m)
    expect([x for st, (x, _) in got if st == 'pod_lk_nm'][:1] == [want['top'][2][0][2]], 'the top album\'s tap opens on Albums')
    # a tap on a row: Songs queue the ranking from it, Artists and Albums open the library's page, a miss says "Not in Library"
    LH, N = O['LKR_H'], min(len(want['top'][0]), O['LSS_TOP'])
    expect(M.rank_row_at(-1, N, LH) == -1 and M.rank_row_at(0, N, LH) == 0 and M.rank_row_at(LH - 1, N, LH) == 0 and M.rank_row_at(LH, N, LH) == 1 and M.rank_row_at(N * LH - 1, N, LH) == N - 1 and M.rank_row_at(N * LH, N, LH) == -1 and M.rank_row_at(5, 0, LH) == -1,
           'the model: a row owns its LKR_H, none above or below')
    seen = {}
    def stub(m, name, ret):
        hook, at = m._hook, PSYMS[name]
        def trap(u, a, s, d):
            if a != at: return hook(u, a, s, d)
            a0, a1, a2, a3 = (u.reg_read(r) for r in (UC_MIPS_REG_A0, UC_MIPS_REG_A1, UC_MIPS_REG_A2, UC_MIPS_REG_A3))
            seen[name] = (a0, a1, a2, a3)
            if name == 'dailymix_play_paths': seen['paths'] = [m.read_cstr(m.word(a0 + 4 * i)) for i in range(a1)]; seen['want'] = m.read_cstr(a2)
            elif name in ('cc_find_album', 'artists_find'): seen['name'] = m.read_cstr(a0)
            elif name == 'pod_toast': seen.setdefault('toasts', []).append(m.read_cstr(a0))
            u.reg_write(UC_MIPS_REG_V0, ret(seen) & 0xffffffff); u.reg_write(UC_MIPS_REG_PC, u.reg_read(UC_MIPS_REG_RA))
        m._hook = trap; m.handlers[at] = name
    def row_tap(m, r, dy=0, drag=0):
        y = r * LH + LH // 2 + dy
        send(m, 'pod_lklist', 'EVT_POINTER_DOWN', 150, y); send(m, 'pod_lklist', 'EVT_POINTER_UP', 150, y + drag)
    m = rank(fs, 0)
    stub(m, 'dailymix_play_paths', lambda s: 0); stub(m, 'pod_toast', lambda s: 0)
    row_tap(m, 2)
    expect(M.rank_queue([1] * N, 1) == (list(range(N)), True) and M.rank_queue([1, 0, 1], 1) == ([0, 2], False), 'the model: the queue is the ranked songs with a path, the tapped one must be among them')
    nopath = [i for i, r in enumerate(want['top'][0][:N]) if r[2] in ('no tags', 'Long path')]
    expect(nopath and seen.get('paths') and len(seen['paths']) == N - len(nopath) and seen['want'] == seen['paths'][2 - len([i for i in nopath if i < 2])] and not seen.get('toasts'),
           f'Songs: a tap queues the ranked songs that have a path, in order, the tapped one to play ({seen.get("want")})')
    seen.clear(); row_tap(m, nopath[0])
    expect('dailymix_play_paths' not in seen and seen.get('toasts') == ['Not in Library'], 'Songs: a song with no path in the ledger: "Not in Library", nothing queued')
    seen.clear(); row_tap(m, 2, drag=O['SC_DRAG_PX'] + 10)
    expect(not seen, 'Songs: a release past the drag threshold (the scroll view\'s drag) is no tap')
    send(m, 'pod_lklist', 'EVT_POINTER_DOWN', 150, 10); send(m, 'pod_lklist', 'EVT_POINTER_ABORT'); send(m, 'pod_lklist', 'EVT_POINTER_UP', 150, 10)
    expect(not seen, 'Songs: an abort cancels the press')
    send(m, 'pod_lklist', 'EVT_POINTER_DOWN', 150, N * LH + 5); send(m, 'pod_lklist', 'EVT_POINTER_UP', 150, N * LH + 5)
    expect(not seen, 'a press below the last row is nothing')
    m = rank(fs, 0, worker=False)
    stub(m, 'dailymix_play_paths', lambda s: 0); seen.clear(); row_tap(m, 0)
    expect('dailymix_play_paths' not in seen, 'Songs: before the paths are read nothing plays')
    m = rank(fs, 0)
    stub(m, 'dailymix_play_paths', lambda s: -1); stub(m, 'pod_toast', lambda s: 0); seen.clear(); row_tap(m, 0)
    expect(seen.get('toasts') == ['Not in Library'], f'Songs: the tapped song gone: "Not in Library" ({seen.get("toasts")})')
    m = rank(fs, 0)
    tap(m, 'pod_lkhead', O['BHC_X'] + O['BHC_W'] - 20, O['LKH_SEG_Y'] + 18)
    stub(m, 'cc_find_album', lambda s: 7); stub(m, 'cc_open_album', lambda s: 0); stub(m, 'pod_toast', lambda s: 0); seen.clear(); row_tap(m, 0)
    expect(seen.get('name') == want['top'][2][0][2] and seen.get('cc_open_album', (0, 0, 0, 0))[2] == 7 and not seen.get('toasts'), 'Albums: a tap opens the library album of that name')
    m = rank(fs, 0)
    tap(m, 'pod_lkhead', O['BHC_X'] + O['BHC_W'] - 20, O['LKH_SEG_Y'] + 18)
    stub(m, 'cc_find_album', lambda s: -1); stub(m, 'cc_open_album', lambda s: 0); stub(m, 'pod_toast', lambda s: 0); seen.clear(); row_tap(m, 0)
    expect('cc_open_album' not in seen and seen.get('toasts') == ['Not in Library'], 'Albums: no such album: "Not in Library", nothing opened')
    m = rank(fs, 0)
    tap(m, 'pod_lkhead', O['BHC_X'] + O['BHC_W'] // 2, O['LKH_SEG_Y'] + 18)
    stub(m, 'artists_find', lambda s: 0); stub(m, 'albums_open_artist', lambda s: 0); stub(m, 'pod_toast', lambda s: 0); seen.clear(); row_tap(m, 0)
    expect(seen.get('name') == want['top'][1][0][2] and 'albums_open_artist' not in seen and seen.get('toasts') == ['Not in Library'], 'Artists: no such artist: "Not in Library", nothing opened')
    tap(m, 'pod_lkhead', O['BHC_X'] + 20, O['LKH_SEG_Y'] + 18)
    expect(m.props.get((m.rk['pod_lklist'], 'visible'), 1) == 1, 'the head still switches kind')
    # an empty kind: its note, no rows
    one = {'2026-12': 'M1L1\n' + LS.ln(LS.utc(2026, 12, 2, 9), 0, 200, '', '', 'Song', '/mnt/mmc/Music/x/s.flac')}
    m = rank(one, 0)
    expect(rvis(m, 'pod_lklist') and not rvis(m, 'pod_note0'), 'one song: its row')
    tap(m, 'pod_lkhead', O['BHC_X'] + O['BHC_W'] // 2, O['LKH_SEG_Y'] + 18)
    expect(rvis(m, 'pod_note0') and not rvis(m, 'pod_note1') and not rvis(m, 'pod_lklist') and not paint(m), 'no artist: "No listening this week" in place of the rows')
    # the texts in other languages
    for loc in ('zh_CN', 'ge_DE'):
        m = rank(fs, 0, loc)
        got = paint(m)
        rows = M.rank_rows(tr(loc), want['top'][0], song=True)
        expect([x for st, (x, _) in got if st == 'pod_lk_pl'][:3] == [r[4] for r in rows[:3]] and [x for st, (x, _) in got if st == 'pod_lk_tm'][:3] == [r[3] for r in rows[:3]], f'{loc}: the plays and times')
    # the dashboard's job is not the page's: the dashboard closed under it, the page paints its copy
    m = rank(fs, 0)
    fn, c = m.bound[(m.win, O['EVT_DESTROY'])]
    m.call(fn, a0=c, a1=0, count=4000000)
    expect([x for st, (x, _) in paint(m) if st == 'pod_lk_tm'][:1] == ['2 plays'], 'the dashboard gone: the ranking page still paints its own copy')
    # the window closed before the worker ends: the worker frees the job; the window's bitmaps go with it
    m = rank(fs, 0, worker=False)
    job = m.rkjob
    fn, c = m.bound[(m.rkwin, O['EVT_DESTROY'])]
    m.calls = []; m.call(fn, a0=c, a1=0, count=4000000)
    expect(('free', job) not in m.calls, 'closed first: the job is the worker\'s now')
    fn, arg = m.thread; m.calls = []
    m.call(fn, a0=arg, count=400000000)
    expect(('free', job) in m.calls and not [c for c in m.calls if c[0] in ('widget_set_text_utf8', 'widget_set_visible', 'timer_add')], 'the worker ends after: it frees the job and touches no widget')
    m = rank(fs, 0); ticks(m)
    made = len([1 for _, w, h in m.bitmaps.values() if (w, h) == (O['LSR_ART'], O['LSR_ART'])])
    fn, c = m.bound[(m.rkwin, O['EVT_DESTROY'])]
    m.calls = []; m.call(fn, a0=c, a1=0, count=4000000)
    expect(made and m.names().count('bitmap_destroy') == made and ('free', m.rkjob) in m.calls, f'closed: its {made} bitmaps destroyed and the job freed')


SECTIONS = [entry_tests, open_tests, load_tests, bitmap_tests, text_tests, baseline_tests, chart_touch_tests, state_tests, title_tests, rank_tests, home_tests]
