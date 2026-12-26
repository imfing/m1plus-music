"""Listening Stats shared formatting helpers (lsp_dur, lsp_name, lsp_dayname) and the headless Home Listening Stats
module (patch/lspage.c lshome_start, lshome_home, lshome_setting, lshome_toggle; docs/modules/listens.md "Home card").
The dashboard and ranking pages are drawn by LVGL (patch/lvstats.c, test/pod/lvstats.py)."""
from harness import *   # noqa: F401,F403  (test/patch.py initialises the harness before loading a module)
import listens_model as LM
import lspage_model as M
import pod_i18n

LS = sibling('listens')
P = pod_pages
NOW = LS.utc(2026, 12, 6, 12)   # Sunday: the fixture's week (Monday Nov 30 .. Sunday Dec 6) is the current one
LSHOME, RECORD = '/mnt/data/m1plus/home-listening-stats', '/mnt/data/m1plus/listening-history'
RET_REPEAT = 8
# lve_model offsets (patch/lvpage.h): stats, stats_head, stats_cap, stats_total, stats_days[7]
LVE_STATS_OFF = 12 + 4 * 32 * 2 + 12 * (O['PIN_MAX'] + O['SH_TILES']) + 4 + 12 + 4 + 8 + 4 * O['DM_MAX_NAMES'] + 4 + 16 + 8 + 4 + 4 + 4
LVE_MODEL_SIZE = LVE_STATS_OFF + 44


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
           and P.PAGE_ORDER[-4:-1] == ['m1plus_listens', 'm1plus_lsrank', 'm1plus_sections'] and P.LISTENS_PAGE_INDEX == len(P.PAGE_ORDER) - 4 and P.LSRANK_PAGE_INDEX == len(P.PAGE_ORDER) - 3,
           'the Library card: the recording switch, the View Stats link to the page (the only row that opens it; no menu row) and the note under them; the page and its ranking are the two page numbers before the Sections page')
    expect('Listening Stats' not in P.ITEM_IDS and not any(r.label == 'Listening Stats' for r in P.ITEMS) and not any('Listening Stats' in g[1] for g in P.EXTRAS_GROUPS) and len(P.ID_CHARS) == len(P.ITEMS)
           and P.parse_menu_full(b'123456q\n') == (P.DEFAULT_MENU, []),
           'no Home menu item or Extras row opens the page (the Listening Stats card does); a saved "q" makes the whole list invalid, so the default menu shows')
    K = P.LSRANK_PAGE
    expect(K.title == 'Most Played' and not K.rows and [type(x).__name__ for x in K.layout] == ['LkHead', 'Note', 'Note', 'LkList'] and [x.text for x in K.layout[1:3]] == ['No listening this week', 'No listening this month']
           and all(getattr(x, 'start_hidden', False) for x in K.layout[1:3]) and not getattr(K.layout[3], 'start_hidden', False), 'the ranking page: "Most Played", the head, the two empty notes (hidden in the asset), the rows')
    expect(not S.rows and [type(x).__name__ for x in S.layout] == ['BigTitle', 'LsHead', 'LsChart', 'Note', 'Note', 'Hdr', 'LsRow', 'LsRow', 'LsRow'] and all(getattr(x, 'start_hidden', False) for x in S.layout[3:])
           and not any(getattr(x, 'start_hidden', False) for x in S.layout[:3]), 'the page holds stats only: the large title, the head, the chart, the two empty notes, Most Played and its rows (hidden in the asset); no switch, no note')


def format_tests(ctx):
    """Shared formatting helpers lsp_dur, lsp_name, lsp_dayname (used by patch/lvstats.c) across all 13 languages."""
    expect = ctx.expect
    def read_utf8(m, buf): return m.read_cstr(buf).encode('latin-1').decode('utf-8')
    for loc in pod_i18n.LOCALES:
        tl = tr(loc)
        m = LS.reader({}); m.wall = NOW
        if loc != 'en_US': m.strings = {k: v[loc] for k, v in pod_i18n.TEXT.items() if loc in v}
        buf = m.alloc(128)
        for secs in (0, 29, 30, 2700, 7200, 15480):
            m.call(PSYMS['lsp_dur'], a0=buf, a1=128, a2=secs, count=4000000)
            expect(read_utf8(m, buf) == M.dur(tl, secs), f'{loc}: lsp_dur({secs}) = {read_utf8(m, buf)!r}')
        for kind, first, days in ((0, LS.dayno(2026, 11, 30), 7), (0, LS.dayno(2026, 11, 23), 7), (1, LS.dayno(2026, 12, 1), 31)):
            m.setword(STACK + 16, days)
            m.call(PSYMS['lsp_name'], a0=buf, a1=128, a2=kind, a3=first, count=4000000)
            expect(read_utf8(m, buf) == M.name(tl, kind, first, days), f'{loc}: lsp_name({kind}, {first}, {days}) = {read_utf8(m, buf)!r}')
        for day in (LS.dayno(2026, 12, 2), LS.dayno(2026, 12, 6)):
            m.call(PSYMS['lsp_dayname'], a0=buf, a1=128, a2=day, count=4000000)
            expect(read_utf8(m, buf) == M.day_name(tl, day), f'{loc}: lsp_dayname({day}) = {read_utf8(m, buf)!r}')
    expect(M.name(tr('ge_DE'), 0, LS.dayno(2026, 11, 23), 7) == '23. – 29. Nov.' and M.name(tr('zh_CN'), 0, LS.dayno(2026, 11, 23), 7) == '11月23日 – 29日'
           and M.name(tr('en_US'), 0, LS.dayno(2026, 11, 23), 7) == 'Nov 23 – 29' and M.name(tr('ru_RU'), 0, LS.dayno(2026, 11, 23), 7) == '23 – 29 нояб.', 'the model: one month\'s week in German, Chinese, English, Russian')
    expect(M.day_name(tr('ge_DE'), LS.dayno(2026, 12, 6)) == 'So., 6. Dez.' and M.day_name(tr('zh_CN'), LS.dayno(2026, 12, 6)) == '12月6日 周日', 'the model: Sunday Dec 6 in German and Chinese')


def home(fs=None, files=None, card=True):
    """Headless Home Listening Stats module: the ledger fs on the card (None: the week fixture), files on /mnt/data, lshome_start run."""
    m = LS.reader(LS.week_fixture() if fs is None else fs, card=card); m.wall = NOW
    for k, v in (files or {}).items(): m.fs[k] = v
    m.win = home_start(m)
    return m


def home_start(m):
    win = m.alloc(0x80); m.calls = []
    m.call(PSYMS['lshome_start'], a0=win, count=40000000)
    return win


def home_tick(m): m.calls = []; return m.call(PSYMS['lhc_tick'], a0=0, count=40000000)
def home_ev(m, evt, win=None):
    w = m.win if win is None else win
    fn, c = m.bound[(m.win, O[evt])]; m.calls = []
    m.call(fn, a0=c if win is None else w, a1=0, count=40000000)
def home_load(m):
    """The timer starts the worker, the worker runs, the timer takes its result."""
    r = home_tick(m)
    if not m.thread: return r
    fn, arg = m.thread; m.thread = None
    m.call(fn, a0=arg, count=400000000)
    return home_tick(m)
def home_model(m):
    """Call lshome_home(&m) and return (shown, head, cap, total, days), preserving m.calls."""
    saved = m.calls
    buf = m.alloc(LVE_MODEL_SIZE); m.u.mem_write(buf, bytes(LVE_MODEL_SIZE))
    m.call(PSYMS['lshome_home'], a0=buf, count=4000000)
    m.calls = saved
    shown = m.word(buf + LVE_STATS_OFF)
    if not shown: return (0, None, None, None, [])
    head = m.read_cstr(m.word(buf + LVE_STATS_OFF + 4)).encode('latin-1').decode('utf-8')
    cap = m.read_cstr(m.word(buf + LVE_STATS_OFF + 8)).encode('latin-1').decode('utf-8')
    total = m.read_cstr(m.word(buf + LVE_STATS_OFF + 12)).encode('latin-1').decode('utf-8')
    days = [m.word(buf + LVE_STATS_OFF + 16 + 4 * i) for i in range(7)]
    return (shown, head, cap, total, days)
def ticked(m): return ('timer_add', PSYMS['lhc_tick'], O['LHC_MS']) in m.calls


def home_tests(ctx):
    """The headless Home Listening Stats module (lshome_start, lshome_home, lshome_setting, lshome_toggle): binds only window
    lifecycle events (EVT_DESTROY, EVT_WINDOW_TO_BG, EVT_WINDOW_TO_FG); loads the last 7 days on a detached worker started
    from the timer (no ledger read on the UI thread); populates lve_model via lshome_home(); reloads only when the ledger
    was written or the day changed; hides when switched off, no listen ever, or no card; worker outliving Home frees its own
    job and keeps the cache for the next Home."""
    expect = ctx.expect
    fs, t = LS.week_fixture(), tr('en_US')
    want = stats(fs, LM.LAST7, LS.dayno(2026, 12, 6))

    # lshome_setting / lshome_toggle
    ms = LS.reader({}); ms.wall = NOW
    expect(ms.call(PSYMS['lshome_setting'], count=4000000) == 1, 'lshome_setting defaults to 1 with no file')
    expect(ms.call(PSYMS['lshome_toggle'], count=4000000) == 0 and ms.fs.get(LSHOME) == b'0\n' and ms.call(PSYMS['lshome_setting'], count=4000000) == 0,
           'lshome_toggle turns it off atomically')
    expect(ms.call(PSYMS['lshome_toggle'], count=4000000) == 1 and ms.fs.get(LSHOME) == b'1\n' and ms.call(PSYMS['lshome_setting'], count=4000000) == 1,
           'lshome_toggle turns it back on')
    ms.fail.add(('write', LSHOME + '.tmp'))
    expect(ms.call(PSYMS['lshome_toggle'], count=4000000) == 0xffffffff and ms.fs.get(LSHOME) == b'1\n',
           'lshome_toggle returns -1 on write failure and leaves the file unchanged')

    # headless lshome_start: binds only window lifecycle events, stays hidden until worker finishes
    m = home(fs)
    bound_evts = {ev for (w, ev) in m.bound if w == m.win}
    expect(bound_evts == {O['EVT_DESTROY'], O['EVT_WINDOW_TO_BG'], O['EVT_WINDOW_TO_FG']} and len(m.bound) == 3,
           f'lshome_start is headless: binds only DESTROY, TO_BG, TO_FG on win ({bound_evts})')
    expect(home_model(m)[0] == 0 and ticked(m) and not [c for c in m.calls if c[0] == 'pthread_create' or (c[0] == 'open' and '/listens/' in str(c[1]))],
           'Home opens: stats stay hidden, the timer is armed, no worker yet and no ledger file read on the UI thread')
    r = home_tick(m)
    job = m.thread[1] if m.thread else None
    expect(r == RET_REPEAT and job and ('pthread_detach', 0x1234) in m.calls and not [c for c in m.calls if c[0] == 'open' and '/listens/' in str(c[1])],
           'the first tick starts the worker (detached); the UI thread reads nothing')
    fn, arg = m.thread; m.thread = None; m.calls = []
    m.call(fn, a0=arg, count=400000000)
    frees = [c for c in m.calls if c[0] == 'free']
    expect(not [c for c in m.calls if c[0] in ('widget_set_text_utf8', 'widget_set_visible', 'timer_add')] and ('free', job) not in m.calls and len(frees) >= 2,
           f'the worker touches no widget and frees the reader\'s tables and its result copy, not the job ({len(frees)} frees)')
    expect(home_tick(m) == O['RET_OK'] and ('free', job) in m.calls, 'the timer takes the result and lets the job go')
    expect(home_model(m) == (1, 'Stats', 'Last 7 Days', M.dur(t, want['secs']), list(want['day_secs'])),
           f'lshome_home populates the model: {home_model(m)}')
    # lspage_model.home_card sanity (normal, pressed, accent)
    card_norm = M.home_card(want['day_secs'])
    card_down = M.home_card(want['day_secs'], down=True)
    card_teal = M.home_card(want['day_secs'], M.hot_rgb('teal'))
    expect((len(card_norm[0]), len(card_norm)) == (O['BHC_W'], O['LHC_H']) and card_down != card_norm and card_teal != card_norm,
           'lspage_model.home_card produces BHC_W x LHC_H pixels for rest, pressed, and accented states')

    # background + foreground with nothing written: no load
    home_ev(m, 'EVT_WINDOW_TO_BG')
    home_ev(m, 'EVT_WINDOW_TO_FG')
    expect(home_model(m)[0] == 1 and not ticked(m) and not m.thread, 'back in front, the ledger unchanged and the same day: no load, the model stays shown')
    # a listen written: the next return to the front loads again
    m.call(PSYMS['listens_more'], a0=LS.utc(2026, 11, 30, 10), a1=600, a2=202611, count=40000000)
    home_ev(m, 'EVT_WINDOW_TO_FG')
    expect(home_model(m)[0] == 1 and ticked(m), 'the ledger written since: back in front, the cached model stays shown and the timer loads again')
    home_load(m)
    expect(home_model(m)[3] == M.dur(t, want['secs'] + 600), f'the new total ({home_model(m)[3]})')

    # the next day is another window: hidden at once, then loaded for it (rolling last 7 days)
    m.wall += LS.DAY
    home_ev(m, 'EVT_WINDOW_TO_FG')
    expect(home_model(m)[0] == 0 and ticked(m), 'the next day: the old window is hidden at once (stale day) and the timer loads the new one')
    home_load(m)
    nxt = stats(fs, LM.LAST7, LS.dayno(2026, 12, 7))
    cal = stats(fs, 0, LS.dayno(2026, 12, 7))
    expect(home_model(m) == (1, 'Stats', 'Last 7 Days', M.dur(t, nxt['secs']), list(nxt['day_secs'])),
           f'the last 7 days as the model reads it ({home_model(m)[3]})')
    expect(nxt['secs'] > cal['secs'] and nxt['day_secs'][:6] == want['day_secs'][1:],
           f'early in a calendar week the card holds the days of the week before ({nxt["secs"]} s against the calendar week\'s {cal["secs"]} s)')
    expect(nxt['day_secs'][6] == 200 and nxt['day_secs'][6] == stats(fs, 0, LS.dayno(2026, 12, 7))['day_secs'][0],
           'the rightmost bar is today (the fixture\'s 200 s listen of Monday Dec 7)')

    # Home closed while a load runs: the worker frees its own job and touches nothing; the cache serves the next Home at once
    m = home(fs); home_load(m)
    m.call(PSYMS['listens_more'], a0=LS.utc(2026, 11, 30, 10), a1=60, a2=202611, count=40000000)
    home_ev(m, 'EVT_WINDOW_TO_FG'); home_tick(m)
    job = m.thread[1]
    # destroying an unrelated window leaves lhc intact
    home_ev(m, 'EVT_DESTROY', win=m.win + 8)
    expect(home_model(m)[0] == 1, 'destroy of another window leaves lhc active')
    home_ev(m, 'EVT_DESTROY')
    fn, arg = m.thread; m.thread = None; m.calls = []
    m.call(fn, a0=arg, count=400000000)
    expect(('free', job) in m.calls and not [c for c in m.calls if c[0] in ('widget_set_text_utf8', 'widget_set_visible', 'timer_add')],
           'Home gone under a load: the worker frees the job and touches no widget')
    m.win = home_start(m)
    expect(home_model(m)[0] == 1 and ticked(m) and not [c for c in m.calls if c[0] == 'pthread_create'],
           'a new Home: the kept week shown at once; it was written since, so the timer loads it again')

    # hidden: its switch off, no listen ever, no card; recording off does not hide it
    m = home(fs, {LSHOME: b'0\n'})
    expect(home_model(m)[0] == 0 and not ticked(m), 'Settings > Home Screen > Sections > Listening Stats off: hidden, nothing loaded')
    m = home(fs, {RECORD: b'0\n'})
    home_load(m)
    expect(home_model(m)[0] == 1 and home_model(m)[3] == M.dur(t, stats(fs, LM.LAST7, LS.dayno(2026, 12, 6))['secs']),
           'recording off: the card still shows the week kept so far')
    m = home({'2026-10': fs['2026-11']}); home_load(m)
    expect(home_model(m) == (1, 'Stats', 'Last 7 Days', M.dur(t, 0), [0] * 7),
           'a week without a listen after earlier ones: shown at 0 min, zero bars')
    m = home({}); home_load(m)
    expect(home_model(m)[0] == 0, 'no listen ever: hidden')
    m = home(fs, card=False); home_load(m)
    expect(home_model(m)[0] == 0, 'no card: hidden')
    m = home(fs); home_load(m)
    m.fs[LSHOME] = b'0\n'; home_ev(m, 'EVT_WINDOW_TO_FG')
    expect(home_model(m)[0] == 0, 'switched off on Settings: hidden at the return to Home')


SECTIONS = [entry_tests, format_tests, home_tests]
