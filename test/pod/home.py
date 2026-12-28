"""The boot guard and the launcher: M1+ Music as Home."""
import struct
from harness import *   # noqa: F401,F403  (test/patch.py initialises the harness before loading a module)


# ======================= Home guard and launcher (patch/home.c) =======================
RUN, BAD, START = '/mnt/data/m1plus-run', '/mnt/data/m1plus-bad', '/mnt/data/m1plus-start'
KILL_SD, KILL_DATA, LOG_ON, LOG = '/mnt/mmc/m1plus-off', '/mnt/data/m1plus-off', '/mnt/mmc/m1plus-log', '/mnt/mmc/m1plus.log'
CLEAR_MS = 5000
# patch/home.h (V2.1jA, docs/ui.md): the menu opens as soon as Home is up
OPEN_FIRST_MS, OPEN_MS, RETRY_MS, MAX_TRIES = 10, 10, 50, 100
GRID = 'app_gesture'     # patch/home.h GRID_ROOT
HOME_WIN = 0x23000000


def boot(m, win=HOME_WIN, ret=0):
    m.init_ret = ret
    return m.call(PSYMS['m1plus_home_init'], a0=win, a1=0x55, count=3000000)


def writes_atomically(m, path, tmp, data):
    """open(tmp, WRONLY|CREAT|TRUNC), write, fsync(tmp), close, rename(tmp, path); the file holds data."""
    seq = [c[:2] if c[0] != 'rename' else c for c in m.calls if c[0] in ('open', 'write', 'fsync', 'close', 'rename')]
    flat = [c for c in seq if c[1] == tmp]
    want = [('open', tmp), ('write', tmp), ('fsync', tmp), ('close', tmp), ('rename', tmp, path)]
    return flat == want and ('write', tmp, data) in m.calls and m.fs.get(path) == data


SETTINGS, HOMESET = pod_pages.SETTINGS_PAGE, pod_pages.DEVELOPER_PAGE
ICON_STYLE = 'home_m1plus_style'
ICON_NAME = str(pod_pages.HOME_ENTRY)


class HM(Machine):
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


def menu_machine(page, icons=(6, 6, 5)):
    """A machine with the stock Home grid (home_sview > pages of 6, 6, 5 icons, as English Home)."""
    m = HM()
    names = [GRID, 'home_sview', 'home_sindicator']
    m.widgets = {n: 0x30000000 + i for i, n in enumerate(names)}
    m.types[m.widgets['home_sview']] = 'slide_view'
    m.children[m.widgets['home_sview']] = pages = []
    for n in icons:
        p = m.alloc(0x80); m.types[p] = 'view'; pages.append(p)
        m.children[p] = [m.alloc(0x80) for _ in range(n)]
    return m


def home_tests(expect, page):
    ALLOWED = {'stock_init_resume', 'access', 'open', 'write', 'fsync', 'close', 'rename', 'unlink', 'read', 'timer_add', 'widget_on'}
    ALLOWED |= {'widget_lookup', 'widget_set_visible', 'widget_set_sensitive'}   # the grid is hidden (after the marker)
    ALLOWED |= {'locale_info_on', 'get_top_main_window'}   # patch/fontregion.c fr_boot; hm_swap_player checks if Memory Playback / Car Mode opened playing_page
    clear_cb, open_cb, fg_cb = PSYMS['hm_clear'], PSYMS.get('hm_open'), PSYMS.get('hm_fg')

    # -- the hook itself: two words over home_page_init's PIC prologue, the third and the rest untouched
    d = built_demo_bytes()
    off = pod.fileoff(bytearray(d), pod.HOME_INIT)
    w0, w1, w2, w3 = struct.unpack_from('<IIII', d, off)
    expect(w0 == pod.j(PSYMS['m1plus_home_init']) and w1 == 0 and w2 == pod.HOME_INIT_PROLOGUE[2] and w3 == 0x108000f0,
           'home_page_init starts with j m1plus_home_init; nop, and its 3rd and 4th stock words are intact')

    # -- 1. clean boot: stock first, then marker (synced temp + rename), the clear timer, nothing else
    m = Machine(); r = boot(m, ret=0)
    expect(m.calls[0] == ('stock_init_resume', HOME_WIN, 0x55), 'the stock home_page_init runs first, with its arguments')
    expect(r == 0, 'the hook returns the stock result')
    expect(m.fs.get(RUN) == b'1\n' and writes_atomically(m, RUN, RUN + '.tmp', b'1\n'),
           'a clean boot writes the marker through a temp file, fsync and rename')
    expect(('fsync', '/mnt/data') in m.calls, 'and fsyncs the directory')
    expect(m.timers[:1] == [(clear_cb, CLEAR_MS)], f'the marker is cleared by a {CLEAR_MS} ms UI timer ({m.timers})')
    expect(set(m.names()) <= ALLOWED, f'the boot path calls only {sorted(ALLOWED)} (extra: {sorted(set(m.names()) - ALLOWED)})')
    expect(not any(n.startswith('window') or n.startswith('widget_set') or n.startswith('navigator') or n == 'on_backtoplayer_onclick'
                   for n in m.names()), 'no window is opened, shown, hidden or navigated at boot by the guard')   # (this Machine has no widgets)
    expect(m.timers == [(clear_cb, CLEAR_MS), (open_cb, OPEN_FIRST_MS)], f'also the first open timer ({m.timers})')
    wo = [c for c in m.calls if c[0] == 'widget_on' and c[1] != m.wm]   # (fr_boot's theme handler is on the window manager)
    expect(wo == [('widget_on', HOME_WIN, 0x12d, fg_cb, HOME_WIN)], f'one Home-foreground handler on the Home window ({wo})')
    expect([c[1:3] for c in m.calls if c[0] == 'widget_on' and c[1] == m.wm] == [(m.wm, 0x14a), (m.wm, 0x111), (m.wm, 0x110), (m.wm, 0x114), (m.wm, 0x102), (m.wm, 0x104)] and len([c for c in m.calls if c[0] == 'locale_info_on']) == 1,
           'the ready path runs fr_boot, kp_seek_boot and kp_home_boot: theme + hold-seek + home-swipe handlers on the window manager, one locale handler')
    # a stock init that fails leaves everything stock
    m = Machine(); boot(m, ret=0x10)
    expect(not m.fs and not m.timers and m.names() == ['stock_init_resume'], 'a stock init failure: no marker, no timer, no access')
    m = Machine(); boot(m, win=0)
    expect(not m.fs and not m.timers, 'a null window: nothing is armed')
    # the trampoline reaches the stock function past its prologue with $gp restored
    m = Machine(); gp = []
    m.u.hook_add(UC_HOOK_CODE, lambda u, a, s, _: gp.append(u.reg_read(UC_MIPS_REG_GP)), begin=pod.HOME_INIT + 12, end=pod.HOME_INIT + 12)
    boot(m)
    expect(gp == [pod.GP], f'the trampoline restores $gp ({gp})')

    # -- 2. the marker proves itself: the timer removes it (once), a later Home init changes nothing
    m = Machine(); boot(m); m.call(clear_cb)
    expect(RUN not in m.fs and ('unlink', RUN) in m.calls and ('fsync', '/mnt/data') in m.calls,
           'the clear timer removes the marker and syncs the directory')
    m.call(clear_cb); expect('unlink' not in m.names(), 'clearing twice touches nothing')
    m.call(PSYMS['m1plus_home_init'], a0=HOME_WIN + 0x100, a1=0)
    expect(RUN not in m.fs and not [c for c in m.calls if c[0] == 'open'], 'a re-created Home does not arm again')
    expect([c for c in m.calls if c[0] == 'widget_on'] == [('widget_on', HOME_WIN + 0x100, 0x12d, fg_cb, HOME_WIN + 0x100)],
           'but the new Home window gets the foreground handler (and fr_boot registers its change handlers only once)')
    m = Machine(); m.present.add(KILL_SD); boot(m); m.call(clear_cb)
    expect('unlink' not in m.names(), 'the clear timer does nothing when the guard is off')

    # -- 3. a marker at boot: the earlier attempt never proved itself -> stock, note, setting, marker gone
    m = Machine(); m.fs[RUN] = b'1\n'; boot(m)
    expect(m.calls[0][0] == 'stock_init_resume', 'stock runs first on a failed-boot start too')
    expect(m.fs.get(BAD) == b'1\n' and writes_atomically(m, BAD, BAD + '.tmp', b'1\n'), 'the bad note is written atomically')
    expect(m.fs.get(START) == b'0\n', 'the setting is switched to Shanling')
    expect(RUN not in m.fs, 'the marker is removed once the note is down')
    expect(not m.timers and 'widget_on' not in m.names() and not [c for c in m.calls if c[0] == 'window_open'],
           'no timer, no handler, no window: this boot is stock')
    m2 = Machine(); m2.fs = dict(m.fs); boot(m2)
    expect(RUN not in m2.fs and not m2.timers,
           'the next boot, with the note present, stays stock: no marker, no timer (a crash cannot alternate with a good boot)')
    m = Machine(); m.fs[RUN] = b'1\n'; m.fail.add(('write', BAD + '.tmp')); boot(m)
    expect(RUN in m.fs and BAD not in m.fs and not m.timers, 'if the note cannot be written the marker stays, and this boot is stock')
    m3 = Machine(); m3.fs = dict(m.fs); m3.fail = set(m.fail); boot(m3)
    expect(not m3.timers and RUN in m3.fs, 'so every following boot is stock too (while the note cannot be written)')

    # -- 4. kill switches, SD and flash: stock behaviour, no file written
    for kill in (KILL_SD, KILL_DATA):
        m = Machine(); m.present.add(kill); boot(m)
        expect(not m.fs and not m.timers and 'widget_on' not in m.names(), f'{kill}: nothing is written, armed or registered')
        expect(m.names()[0] == 'stock_init_resume', f'{kill}: the stock Home still initialises')

    # -- 5. any failure on the way to the marker leaves the boot stock and no marker behind
    for what, fail in (('the temp file cannot be opened', ('open', RUN + '.tmp')), ('the write fails', ('write', RUN + '.tmp')),
                       ('fsync fails', ('fsync', RUN + '.tmp')), ('the rename fails', ('rename', RUN))):
        m = Machine(); m.fail.add(fail); boot(m)
        expect(RUN not in m.fs and not m.timers and 'widget_on' not in m.names(), f'{what}: no marker, no timer, no handler')
        expect(RUN + '.tmp' not in m.fs, f'{what}: no temp file left behind')
    m = Machine(); m.timer_fail = True; boot(m)
    expect(RUN not in m.fs and 'widget_on' not in m.names(),
           'no timer to clear the marker: the marker is removed again and nothing is registered')

    # -- 5b. the directory entry must be durable too: no confirmation, no arming (audit: the errors were ignored)
    for what, fail in (('the data directory cannot be opened', ('open', '/mnt/data')), ('the directory fsync fails', ('fsync', '/mnt/data'))):
        m = menu_machine(page); m.fail.add(fail); boot(m)
        expect(not m.timers and 'widget_on' not in m.names() and 'view_create' not in m.names() and
               not any(c[0] == 'widget_set_visible' for c in m.calls), f'{what}: not armed (no timer, no handler, no icon, the grid untouched)')
        expect(RUN not in m.fs and RUN + '.tmp' not in m.fs, f'{what}: no marker is left behind (it is removed again)')
        m2 = menu_machine(page); m2.fs = dict(m.fs); m2.fs[RUN] = b'1\n'; boot(m2)   # the removal lost too: the next boot falls back
        expect(m2.fs.get(BAD) == b'1\n' and RUN not in m2.fs and not m2.timers, f'{what}: a marker that survives is a failed boot next time (fail closed)')
        m = Machine(); m.fs[RUN] = b'1\n'; m.fail.add(fail); boot(m)
        expect(RUN in m.fs and not m.timers and 'widget_on' not in m.names(),
               f'{what} while recording a failed boot: the marker stays (the note is not confirmed), this boot is stock')
        expect(START not in m.fs, f'{what} while recording a failed boot: the setting is not rewritten before the note is down')
        m3 = Machine(); m3.fs = dict(m.fs); m3.fail = set(m.fail); boot(m3)
        expect(RUN in m3.fs and not m3.timers, f'{what}: and the next boot is stock again')

    # -- 6. the opt-in log (SD card): off by default, on with /mnt/mmc/m1plus-log
    m = Machine(); boot(m)
    expect(LOG not in m.fs and not any(c[0] == 'open' and c[1] == LOG for c in m.calls), 'no log file unless the card has m1plus-log')
    m = Machine(); m.present.add(LOG_ON); boot(m); m.call(clear_cb)
    expect(LOG in m.fs and b'armed' in m.fs[LOG] and b'marker cleared' in m.fs[LOG], f'with m1plus-log the events are appended ({m.fs.get(LOG)})')

    # ===================== the launcher =====================
    on_row, rowsM = PSYMS['on_row'], PSYMS['pod_rows_0']
    rowsS = PSYMS[f'pod_rows_{pod_pages.SETTINGS_PAGE_INDEX}']
    rowsH = PSYMS[f'pod_rows_{pod_pages.DEVELOPER_PAGE_INDEX}']
    grid_i = next(i for i, r in enumerate(HOMESET.rows) if r.action == pod_pages.ACT_GRID)
    start_i = next(i for i, r in enumerate(HOMESET.rows) if r.action == pod_pages.ACT_STARTUP)
    homeset_i = next(i for i, r in enumerate(SETTINGS.rows) if r.action == pod_pages.ACT_PAGE and r.arg == pod_pages.DEVELOPER_PAGE_INDEX)
    settings_i = next(i for i, r in enumerate(page.rows) if r.action == pod_pages.ACT_PAGE and r.arg == pod_pages.SETTINGS_PAGE_INDEX)
    entry = PSYMS['m1plus_home_click']
    expect(homeset_i == len(SETTINGS.rows) - 1 and SETTINGS.rows[homeset_i].label == 'Developer'
           and (SETTINGS.rows[homeset_i].action, SETTINGS.rows[homeset_i].arg) == (pod_pages.ACT_PAGE, pod_pages.DEVELOPER_PAGE_INDEX)
           and [(r.label, r.action) for r in HOMESET.rows] == [('Boot to M1+ Music', pod_pages.ACT_STARTUP), ('Open Shanling Home', pod_pages.ACT_GRID), ('Screenshot', pod_pages.ACT_SHOT),
                                                              ('Cache', pod_pages.ACT_PAGE), ('Settings Files', pod_pages.ACT_PAGE), ('Card Script', pod_pages.ACT_PAGE), ('Reset All Settings', pod_pages.ACT_RESETALL)]
           and HOMESET.title == 'Developer' and (start_i, grid_i) == (0, 1)
           and not [r for r in SETTINGS.rows if r.action in (pod_pages.ACT_GRID, pod_pages.ACT_STARTUP)]
           and [(r.label, r.action) for r in pod_pages.HOMESET_PAGE.rows] == [('Main Menu', pod_pages.ACT_PAGE), ('Sections', pod_pages.ACT_PAGE), ('Extras', pod_pages.ACT_PAGE), ('Regenerate Daily Mix', pod_pages.ACT_REGEN)],
           'Settings ends with Developer, whose page holds the launcher rows: Boot to M1+ Music (switch) and Open Shanling Home, then Tools (Screenshot, Cache, Settings Files, Card Script) and a Reset card (Reset All Settings); the Home Screen page has Main Menu, Sections, Extras and last Regenerate Daily Mix (no switches)')
    expect(page.rows[0].label == 'Now Playing' and page.rows[-1].label == 'Extras' and page.rows[settings_i].label == 'Settings' and len(page.rows) == 26
           and not [r for r in page.rows if r.action in (pod_pages.ACT_GRID, pod_pages.ACT_STARTUP)],
           'the menu keeps the grouped rows, a Settings row and the Extras row last, which opens the Settings page (no launcher rows left on it)')

    def grid_hidden(m): return ('widget_set_visible', m.widgets[GRID], 0) in m.calls

    def armed(startfile=None):
        m = menu_machine(page)
        if startfile is not None: m.fs[START] = startfile
        boot(m)
        return m

    def settings_row(m, i):
        """Run row i of the Developer page (Boot to M1+ Music switch or Open Shanling Home action)."""
        if HOMESET.rows[i].action in pod_pages.SWITCH_ACTIONS: m.call(PSYMS['home_toggle'])
        else: m.call(on_row, a0=rowsH + 12 * i)

    def tap_icon(m): m.call(entry, a0=m.icon(ICON_NAME))

    # 7. the setting: missing / garbage = M1+ Music; "0" = Shanling. Both are armed (the icon is new code on the
    #    boot path); only M1+ Music hides the grid and schedules the menu.
    for content, pod_mode in ((None, True), (b'1\n', True), (b'x', True), (b'', True), (b'0\n', False), (b'0', False)):
        m = menu_machine(page)
        if content is not None: m.fs[START] = content
        boot(m)
        expect(RUN in m.fs and ('widget_on', HOME_WIN, 0x12d, fg_cb, HOME_WIN) in m.calls and m.timers[0] == (clear_cb, CLEAR_MS),
               f'start file {content!r}: armed (marker, clear timer, foreground handler)')
        expect(((open_cb, OPEN_FIRST_MS) in m.timers) == pod_mode and (('widget_set_visible', m.widgets[GRID], 0) in m.calls) == pod_mode,
               f'start file {content!r}: {"the menu is scheduled and the grid hidden" if pod_mode else "no menu, the grid stays: Shanling"}')
        expect(m.names().count('view_create') == 1, f'start file {content!r}: the icon is added whatever the setting')

    # I. the "M1+ Music" icon on the stock grid
    def icon_of(m, pi=-1):
        sv = m.widgets['home_sview']; last = m.children[sv][pi]; cell = m.children[last][-1]
        img, lab = m.children[cell]
        return sv, last, cell, img, lab
    def rect(m, w): return tuple(m.props[(w, k)] for k in 'xywh')
    m = menu_machine(page); boot(m)
    sv, last, cell, img, lab = icon_of(m)
    expect(len(m.children[sv]) == 3 and [len(m.children[p]) for p in m.children[sv]] == [6, 6, 6],
           'English Home (17 icons, 3x2 per page): the icon takes the free slot of page 3')
    expect(rect(m, cell) == (6 + 154, 2 * 118, 154, 118) and m.types[cell] == 'view',
           f'in the stock geometry: column 1, row 2 of the page, a 154x118 cell ({rect(m, cell)})')
    expect(rect(m, img) == (44, 20, 66, 66) and rect(m, lab) == (0, 92, 154, 36), 'a 66x66 image at (44, 20), the label 154x36 at y 92')
    expect(m.props.get((img, 'name')) == ICON_NAME and m.read_cstr(m.word(img + O['W_NAME'])) == ICON_NAME,
           f'named "{ICON_NAME}", an id stock never uses (the dispatcher knows 0..17)')
    expect(ICON_NAME.isdigit() and int(ICON_NAME) >= O['HOME_IDS'], 'a decimal id above the stock table')
    expect(m.props.get((img, 'style')) == ICON_STYLE and ('widget_set_prop_bool', img, 'clickable', 1) in m.calls,
           'clickable, with the style whose images are the smartphone disc (m1plus / m1plus_down)')
    expect(('widget_on', img, O['EVT_CLICK'], pod.HOME_CLICK, img) in m.calls,
           'the stock click handler (0x535780, the dispatcher m1plus_home_click wraps) with the image as ctx, as stock registers it')
    expect(('widget_set_text_utf8', lab, 'M1+ Music') in m.calls and m.props.get((lab, 'style')) == 'label_centerwhitehome_white'
           and ('label_set_line_wrap', lab, 1) in m.calls, 'the label "M1+ Music" in the stock Home label style, wrapped')
    order = [c[0] for c in m.calls if c[0] in ('rename', 'view_create', 'image_create', 'label_create', 'widget_set_visible')]
    expect(order == ['rename', 'view_create', 'image_create', 'label_create', 'widget_set_visible'],
           f'created after the marker is durable and before the grid is hidden ({order})')
    # tap -> LVGL Home, through the stock dispatcher's hook
    m.call(entry, a0=img)
    expect(('window_open', 'm1plus_lvgl') in m.calls and 'stock_resume' not in m.names(), 'tapping the icon opens LVGL Home')
    expect(('widget_set_visible', m.widgets[GRID], 0) not in m.calls, 'a tap does not hide anything on its own')
    # the hit test, by demo's own code: the icon's image is the target of a touch on it (an enabled, sensitive child of its cell)
    def chain(m):
        sv, last, cell, img, lab = icon_of(m)
        def nd(h, name): return Node(name, *rect(m, h))
        c = nd(cell, 'cell'); i = nd(img, m.props[(img, 'name')]); l = nd(lab, 'label'); l.flags &= ~F_SENSITIVE
        c.children = [i, l]; p = Node('page', 0, 0, 320, 364); p.children = [c]; s = Node('home_sview', 0, 0, 320, 364); s.children = [p]
        return s
    m2 = menu_machine(page); boot(m2)
    for x, y, want in ((160 + 44 + 33, 236 + 20 + 33, ICON_NAME), (160 + 77, 236 + 100, 'cell')):
        got = stock_target(m2, chain(m2), x, y)
        expect(got[-1] == want, f'a touch at ({x}, {y}) in the slot reaches {want} ({got})')

    # slots: the first free one of the last page
    for pages_, slot_xy in (((6, 6, 1), (160, 0)), ((6, 6, 2), (6, 118)), ((6, 6, 3), (160, 118)), ((6, 6, 4), (6, 236)),
                            ((3,), (160, 118)), ((4,), (6, 236))):
        m = menu_machine(page, pages_); boot(m)
        sv, last, cell, img, lab = icon_of(m)
        expect(len(m.children[sv]) == len(pages_) and rect(m, cell)[:2] == slot_xy and len(m.children[last]) == pages_[-1] + 1,
               f'pages {pages_}: slot {pages_[-1]} of the last page at {slot_xy} ({rect(m, cell)[:2]})')
    # a full last page: one page more, as the stock page builder makes them, and the indicator's max follows
    m = menu_machine(page, (6, 6, 6)); boot(m)
    sv, last, cell, img, lab = icon_of(m)
    ind = m.widgets['home_sindicator']
    expect(len(m.children[sv]) == 4 and rect(m, last) == (0, 0, 320, 364) and m.children[last] == [cell] and rect(m, cell)[:2] == (6, 0),
           'a full last page: a 4th page (320x364) with the icon in its first slot')
    expect(('slide_indicator_set_max', ind, 4) in m.calls, 'and the page indicator knows four pages')
    m = menu_machine(page, (6, 6, 6)); m.widgets.pop('home_sindicator'); boot(m)
    expect(len(m.children[m.widgets['home_sview']]) == 4 and 'slide_indicator_set_max' not in m.names(), 'no indicator found: the page is still added')
    # no icon, stock behaviour: an unexpected tree, a failed create, the kill switch, a failed boot, a failed stock init
    m = menu_machine(page); m.widgets.pop('home_sview'); boot(m)
    expect(not [c for c in m.calls if c[0] in ('view_create', 'image_create', 'label_create', 'widget_set_name', 'widget_destroy')]
           and RUN in m.fs and (open_cb, OPEN_FIRST_MS) in m.timers, 'no home_sview: no icon, the guard carries on')
    m = menu_machine(page); m.types[m.widgets['home_sview']] = 'view'; boot(m)
    expect('view_create' not in m.names(), 'home_sview is not a slide_view: no icon')
    m = menu_machine(page); m.types[m.children[m.widgets['home_sview']][-1]] = 'widget'; boot(m)
    expect('view_create' not in m.names(), 'a last page that is not a view: no icon')
    m = menu_machine(page, ()); boot(m)
    expect('view_create' not in m.names(), 'no pages: no icon')
    m = menu_machine(page, (6, 6, 7)); boot(m)
    expect('view_create' not in m.names(), 'a page with more than six cells (not the stock layout): no icon')
    for ctor in ('view_create', 'image_create', 'label_create'):
        m = menu_machine(page); m.create_fail.add(ctor); boot(m)
        sv = m.widgets['home_sview']
        expect([len(m.children[p]) for p in m.children[sv]] == [6, 6, 5] and not any(c[0] == 'widget_set_name' for c in m.calls),
               f'{ctor} fails: the grid is as stock (a partial cell is destroyed again)')
        expect(('widget_destroy' in m.names()) == (ctor != 'view_create') and RUN in m.fs and (open_cb, OPEN_FIRST_MS) in m.timers,
               f'{ctor} fails: cleaned up, the boot carries on')
    m = menu_machine(page, (6, 6, 6)); m.create_fail.add('label_create'); boot(m)
    expect(len(m.children[m.widgets['home_sview']]) == 3 and m.names().count('widget_destroy') == 2,
           'a failed cell on a new page removes the cell and that page again')
    expect(not any(c[0] == 'slide_indicator_set_max' for c in m.calls), 'and the indicator is left alone')
    for tag, setup in (('kill switch', lambda m: m.present.add(KILL_SD)), ('flash kill switch', lambda m: m.present.add(KILL_DATA)),
                       ('a marker at boot', lambda m: m.fs.update({RUN: b'1\n'})), ('the bad note', lambda m: m.fs.update({BAD: b'1\n'})),
                       ('marker not writable', lambda m: m.fail.add(('open', RUN + '.tmp')))):
        m = menu_machine(page); setup(m); boot(m)
        expect(not [c for c in m.calls if c[0] in ('view_create', 'image_create', 'label_create', 'widget_set_name', 'widget_on')],
               f'{tag}: no icon (stock behaviour), no handler')
    m = menu_machine(page); boot(m, ret=0x10)
    expect(m.names() == ['stock_init_resume'], 'a failed stock init: nothing at all')
    # the stock code rebuilt the grid (Home customisation): the foreground handler puts the icon back, once
    m = armed(); m.widgets.pop(ICON_NAME)
    m.call(fg_cb, a0=HOME_WIN)
    expect('view_create' in m.names() and m.names().count('widget_set_name') == 1, 'Home in the foreground without the icon: it is re-added')
    m.call(fg_cb, a0=HOME_WIN)
    expect('view_create' not in m.names(), 'and not added twice')
    m = armed(); m.widgets.pop(ICON_NAME); m.present.add(KILL_SD); m.call(fg_cb, a0=HOME_WIN)
    expect('view_create' not in m.names(), 'not with the kill switch')

    # 8. the first open: the stock Home is the topmost normal window and opened -> LVGL Home as Home
    m = armed(); m.top_main = HOME_WIN
    m.call(open_cb)
    expect(('window_open', 'm1plus_lvgl') in m.calls and any(c[0] == 'lvh_home' for c in m.calls),
           'LVGL Home opens when stock Home is the topmost normal window')
    expect(('widget_set_visible', m.widgets[GRID], 0) in m.calls and ('widget_set_sensitive', m.widgets[GRID], 0) in m.calls,
           'and the stock grid content stays hidden and insensitive')
    expect(m.names().count('window_open') == 1 and ('get_top_main_window', m.wm) in m.calls,
           'one window, after asking the window manager what is on top')
    # lvh_home fails: lvhome_open closes the window via navigator_back and hm_open shows the stock grid again
    m = armed(); m.top_main = HOME_WIN; m.lvh_ok = False
    m.call(open_cb)
    expect(('window_open', 'm1plus_lvgl') in m.calls and 'navigator_back' in m.names()
           and ('widget_set_visible', m.widgets[GRID], 1) in m.calls,
           'a failed lvh_home backs out of the window and shows the stock grid again')

    # 9. something else on top (resumed Now Playing, the guide, another window): nothing opens
    m = armed(); m.top_main = 0x24000000; m.timers = []
    m.call(open_cb)
    expect('window_open' not in m.names() and not m.timers,
           'another window on top: no open and no retry (its Back brings Home to the foreground)')
    m = armed(); m.top_main = 0
    m.call(open_cb); expect('window_open' not in m.names(), 'no topmost window: nothing')

    # 10. Home not opened yet: retry every 250 ms, MAX_TRIES at most
    m = armed(); m.top_main = HOME_WIN; m.home_opened = 0; m.timers = []
    n = 0
    m.call(open_cb)
    while m.timers and n < 2 * MAX_TRIES:
        expect(m.timers[-1] == (open_cb, RETRY_MS), 'retry timer'); m.timers = []; n += 1
        m.call(open_cb)
    expect('window_open' not in m.names() and n == MAX_TRIES - 1, f'a Home that never opens: {MAX_TRIES - 1} retries, then stop ({n})')
    m = armed(); m.top_main = HOME_WIN; m.home_opened = 0; m.call(open_cb); m.home_opened = 1; m.call(open_cb)
    expect(('window_open', 'm1plus_lvgl') in m.calls, 'a Home that opens late gets LVGL Home')

    # 11. the go-home paths: each ends with Home coming to the foreground (0x12d) -> reopen
    m = armed(); m.top_main = HOME_WIN; m.call(open_cb)            # the menu is up
    m.timers = []
    m.call(fg_cb, a0=HOME_WIN)                                      # go-home / lock screen / USB / Now Playing back ...
    expect(m.timers == [(open_cb, OPEN_MS)], f'Home in the foreground schedules one open ({m.timers})')
    m.timers = []
    m.call(fg_cb, a0=HOME_WIN); expect(not m.timers, 'a second foreground event while one is pending schedules nothing')
    m.top_main = HOME_WIN; m.call(open_cb)
    expect(('window_open', 'm1plus_lvgl') in m.calls, 'and LVGL Home comes back')
    m.timers = []
    m.call(fg_cb, a0=HOME_WIN)
    expect(m.timers == [(open_cb, OPEN_MS)], 'the pending flag is cleared by the open, so the next return schedules again')

    # 12. icon open, failed open, Settings/Developer rows, Back
    m = armed()
    tap_icon(m)
    expect(('window_open', 'm1plus_lvgl') in m.calls and not grid_hidden(m),
           'the icon opens LVGL Home without touching the stock grid when not restoring')
    m = armed(); m.top_main = HOME_WIN; m.window = 0; m.call(open_cb)
    expect(('window_open', 'm1plus_lvgl') in m.calls and not grid_hidden(m), 'a failed open hides nothing')
    expect(('widget_set_visible', m.widgets[GRID], 1) in m.calls, 'and a failed open shows the stock grid again (it was hidden at boot)')
    m.window = 0x20001000
    tap_icon(m)
    expect(('window_open', 'm1plus_lvgl') in m.calls and not grid_hidden(m), 'and a later icon open does not inherit a stale as_home flag')
    # the Settings and Developer rows open LVGL Settings; Boot to M1+ Music starts on
    m = armed(); m.top_main = HOME_WIN; m.call(open_cb); m.window = 0x20002000
    m.call(on_row, a0=rowsM + 12 * settings_i)
    expect(('window_open', 'm1plus_lvgl') in m.calls, "the menu's Settings row opens LVGL Settings")
    m.window = 0x20003000
    m.call(on_row, a0=rowsS + 12 * homeset_i)
    expect(('window_open', 'm1plus_lvgl') in m.calls and m.call(PSYMS['home_start']) == 1,
           "the Developer row opens LVGL Settings; Boot to M1+ Music is on")
    m.call(PSYMS['m1_on_back'])
    expect(m.names() == ['navigator_back'], 'Back goes back to the previous page')

    # 13. kill switches are honoured later too
    for kill in (KILL_SD, KILL_DATA):
        m = armed(); m.top_main = HOME_WIN; m.timers = []; m.present.add(kill)
        m.call(fg_cb, a0=HOME_WIN); expect(not m.timers, f'{kill} appeared: Home in the foreground schedules nothing')
        m.call(open_cb); expect('window_open' not in m.names(), f'{kill} appeared: no open')
        tap_icon(m)
        expect('window_open' not in m.names() and 'stock_resume' in m.names(), f'{kill}: the icon does nothing more than stock would')
    m = Machine(); m.call(entry, a0=m.icon('1'))
    expect(('stock_resume', '1') in m.calls and 'window_open' not in m.names(), 'Tidal (id 1) is Tidal again: stock, no page')

    # 13b. recovery: while the bad note exists there is no grid icon, so Tidal (id 1) opens LVGL Home (as_home=0)
    m = HM(); m.fs[BAD] = b'1\n'; m.call(entry, a0=m.icon('1'))
    expect(('window_open', 'm1plus_lvgl') in m.calls and 'stock_resume' not in m.names(),
           'the bad note: a tap on Tidal opens LVGL Home')
    expect('widget_set_visible' not in m.names(), 'and it opens with as_home=0 (stock grid untouched)')
    m = HM(); m.fs[BAD] = b'1\n'; m.call(entry, a0=m.icon('3'))
    expect(('stock_resume', '3') in m.calls and 'window_open' not in m.names(), 'the bad note: other icons stay stock')
    m = HM(); m.fs[BAD] = b'1\n'; m.window = 0; m.call(entry, a0=m.icon('1'))
    expect(('stock_resume', '1') in m.calls, 'the bad note, the page cannot open: Tidal falls back to stock')
    m = HM(); m.fs[BAD] = b'1\n'; m.lvh_ok = False; m.call(entry, a0=m.icon('1'))
    expect(('stock_resume', '1') in m.calls and 'navigator_back' in m.names(), 'the bad note, lvh_home fails: backs out and Tidal falls back to stock')
    for kill in (KILL_SD, KILL_DATA):
        m = HM(); m.fs[BAD] = b'1\n'; m.present.add(kill); m.call(entry, a0=m.icon('1'))
        expect(('stock_resume', '1') in m.calls and 'window_open' not in m.names(), f'the bad note and {kill}: Tidal stays stock')

    # 14. Shanling Home: the stock grid for this session
    m = armed(); m.top_main = HOME_WIN; m.call(open_cb)
    settings_row(m, grid_i)
    expect(m.names() == ['widget_lookup', 'widget_set_visible', 'widget_set_sensitive', 'navigator_back'] and
           m.calls[1:3] == [('widget_set_visible', m.widgets[GRID], 1), ('widget_set_sensitive', m.widgets[GRID], 1)],
           f'the row shows the stock grid again and falls back to navigator_back when Home is not in the wm stack ({m.names()})')
    m.timers = []
    m.call(fg_cb, a0=HOME_WIN); expect(not m.timers, 'the grid stays: Home in the foreground schedules nothing')
    m.call(open_cb); expect('window_open' not in m.names(), 'and a stale timer does not open the menu either')
    tap_icon(m)
    expect(('window_open', 'm1plus_lvgl') in m.calls and grid_hidden(m),
           'the icon on the grid restores M1+ Music as Home: LVGL Home opens and hides the grid')
    m.timers = []; m.call(fg_cb, a0=HOME_WIN)
    expect(m.timers == [(open_cb, OPEN_MS)], 'and Home in the foreground reopens LVGL Home again (pod Home for the session)')
    # LVGL lost fallback: lhe_lost calls home_to_grid
    m = armed(); m.top_main = HOME_WIN; m.call(open_cb)
    m.call(PSYMS['lhe_lost'])
    expect(('widget_set_visible', m.widgets[GRID], 1) in m.calls and m.call(PSYMS['home_restore']) == 1,
           'lhe_lost falls back to Shanling Home (home_to_grid shows grid and sets hs.grid)')
    # LVGL Settings stacks (hs.menu is NULL): home_to_grid uncovers hs.home via window_manager stack
    SYSBAR = 0x23009000
    for label, above in (
            ('Home > LVGL Settings', [0x20001000, 0x20005000]),
            ('Home > Extras > LVGL Settings', [0x20001000, 0x20002000, 0x20005000]),
            ('Home > Settings > CC > Settings', [0x20001000, 0x20005000, 0x20006000])):
        m = armed(); m.top_main = HOME_WIN; m.call(open_cb)
        m.children[m.wm] = [HOME_WIN] + above + [SYSBAR]
        for w in above: m.types[w] = 'window'
        m.types[SYSBAR] = 'system_bar'
        m.call(on_row, a0=rowsH + 12 * grid_i)
        closed = [c[1] for c in m.calls if c[0] == 'window_close']
        expect(closed == list(reversed(above)) and 'navigator_back' not in m.names()
               and ('widget_set_visible', m.widgets[GRID], 1) in m.calls
               and ('widget_set_sensitive', m.widgets[GRID], 1) in m.calls,
               f'{label}: home_to_grid closes every window above Home top-first and shows grid ({closed}, {m.names()})')
        m.timers = []; m.call(fg_cb, a0=HOME_WIN)
        expect(not m.timers, f'{label}: hs.grid == 1 keeps stock Home on foreground')
        expect(m.call(PSYMS['home_restore']) == 1, f'{label}: home_restore sees hs.grid == 1')
    # the restoring open fails: back to the grid state it was in, a later tap tries again
    m = armed(); m.top_main = HOME_WIN; m.call(open_cb); settings_row(m, grid_i)
    m.window = 0
    tap_icon(m)
    expect(m.names().count('window_open') == 1 and 'stock_resume' in m.names() and not grid_hidden(m), 'a failing restore falls to stock and hides nothing')
    m.timers = []; m.call(fg_cb, a0=HOME_WIN); expect(not m.timers, 'and the grid state is kept (nothing reopens)')
    m.window = 0x20001000
    tap_icon(m)
    expect(('window_open', 'm1plus_lvgl') in m.calls and grid_hidden(m), 'the next tap restores Home')
    # setting Shanling: the icon opens LVGL Home without hiding the grid
    m = armed(); m.top_main = HOME_WIN; m.call(open_cb); settings_row(m, start_i)
    settings_row(m, grid_i)
    tap_icon(m)
    expect(('window_open', 'm1plus_lvgl') in m.calls and not grid_hidden(m), 'with Start in: Shanling the icon opens LVGL Home without hiding the grid')
    m = menu_machine(page); m.fs[START] = b'0\n'; boot(m)
    expect(not any(c[0] == 'widget_set_visible' for c in m.calls), 'a Shanling start never hides the grid')
    tap_icon(m)
    expect(('window_open', 'm1plus_lvgl') in m.calls and not grid_hidden(m), 'and its icon opens LVGL Home without hiding the grid (there is no pod Home to restore)')
    for kill in (KILL_SD, KILL_DATA):
        m = armed(); m.top_main = HOME_WIN; m.call(open_cb); settings_row(m, grid_i); m.present.add(kill)
        tap_icon(m)
        expect('window_open' not in m.names(), f'{kill}: no restore')
    # 15. Boot to M1+ Music: the persistent switch, written atomically, home_start following
    m = armed(); m.top_main = HOME_WIN; m.call(open_cb)
    settings_row(m, start_i)
    expect(m.fs.get(START) == b'0\n' and writes_atomically(m, START, START + '.tmp', b'0\n'),
           'switch off -> Shanling: the setting is written atomically')
    expect(m.call(PSYMS['home_start']) == 0, 'home_start reports off')
    m.fs[BAD] = b'1\n'; m.timers = []
    m.call(fg_cb, a0=HOME_WIN); expect(not m.timers, 'with Shanling chosen Home in the foreground no longer reopens the menu')
    settings_row(m, start_i)
    expect(m.fs.get(START) == b'1\n' and m.call(PSYMS['home_start']) == 1, 'switch on -> M1+ Music: written, home_start reports on')
    expect(BAD not in m.fs, 're-enabling M1+ Music removes the sticky bad note')
    m.fail.add(('write', START + '.tmp'))
    r = m.call(PSYMS['home_toggle'])
    expect(r == 0xffffffff and m.fs.get(START) == b'1\n' and m.call(PSYMS['home_start']) == 1 and START + '.tmp' not in m.fs,
           'a failed write changes neither the file nor home_start')
    m = menu_machine(page); m.fs[START] = b'0\n'; boot(m)
    expect(m.call(PSYMS['home_start']) == 0, 'with Shanling saved home_start is off')
    # 15b. never a blank Home (audit): the menu is Home (grid hidden), then Start in is switched to Shanling without
    #      "Shanling Home": the go-home path closes the menus and Home comes to the foreground with no menu to follow
    def grid_shown(m): return ('widget_set_visible', m.widgets[GRID], 1) in m.calls and ('widget_set_sensitive', m.widgets[GRID], 1) in m.calls
    m = armed(); m.top_main = HOME_WIN; m.call(open_cb); settings_row(m, start_i)
    expect(m.fs.get(START) == b'0\n', 'Start in -> Shanling while the menu is Home')
    m.timers = []; m.call(fg_cb, a0=HOME_WIN)
    expect(grid_shown(m) and not m.timers, 'Home in the foreground then shows the stock grid again (no menu follows)')
    m = armed(); m.top_main = HOME_WIN; m.call(open_cb); m.present.add(KILL_SD); m.timers = []; m.call(fg_cb, a0=HOME_WIN)
    expect(grid_shown(m) and not m.timers, 'a kill switch that appeared while the menu was Home: Home in the foreground shows the grid')
    m = armed(); m.top_main = HOME_WIN; m.call(open_cb); m.timer_fail = True; m.timers = []; m.call(fg_cb, a0=HOME_WIN)
    expect(grid_shown(m) and not m.timers, 'the open timer is refused: the grid is shown, not left hidden')
    m = armed(); m.top_main = HOME_WIN; m.call(open_cb); m.timers = []; m.call(fg_cb, a0=HOME_WIN)
    expect(not grid_shown(m) and m.timers == [(open_cb, OPEN_MS)], 'while the menu stays Home the grid stays hidden')
    # a failed boot switches to Shanling and adds no icon; the hook still maps a tap (an icon from before), and the
    # Settings page's toggle is the way back
    m = Machine(); m.fs[RUN] = b'1\n'; boot(m)
    expect(m.fs[START] == b'0\n' and BAD in m.fs, 'failed boot -> setting Shanling + note')
    m2 = menu_machine(page); m2.fs = dict(m.fs); boot(m2)
    expect(not m2.timers and 'view_create' not in m2.names(), 'the next boot is stock: no timer, no icon')
    tap_icon(m2)
    settings_row(m2, start_i)
    expect(m2.fs[START] == b'1\n' and BAD not in m2.fs, 'the Settings page toggle is the way back')
    m3 = menu_machine(page); m3.fs = dict(m2.fs); boot(m3)
    expect(RUN in m3.fs and m3.timers and m3.names().count('view_create') == 1, 'confirmed: the boot after the toggle is armed and has its icon')

    # P1. the grid is hidden at boot, after the marker, and never before it
    m = menu_machine(page); boot(m)
    g = m.widgets[GRID]
    iv = next(i for i, c in enumerate(m.calls) if c[:2] == ('widget_set_visible', g))
    ir = next(i for i, c in enumerate(m.calls) if c[0] == 'rename' and c[2] == RUN)
    expect(('widget_set_visible', g, 0) in m.calls and ('widget_set_sensitive', g, 0) in m.calls and ir < iv,
           'boot hides the grid content (hidden + insensitive), after the marker is durable')
    expect(('widget_lookup', GRID) in m.calls and m.calls[0] == ('stock_init_resume', HOME_WIN, 0x55), 'after the stock init, looked up by name')
    expect(m.timers == [(PSYMS['hm_clear'], CLEAR_MS), (open_cb, OPEN_FIRST_MS)], 'the first open is scheduled right away')
    for tag, fail in (('marker not writable', ('open', RUN + '.tmp')), ('rename fails', ('rename', RUN))):
        m = menu_machine(page); m.fail.add(fail); boot(m)
        expect(not any(c[0] == 'widget_set_visible' for c in m.calls), f'{tag}: the grid is not touched')
    m = menu_machine(page); m.fs[RUN] = b'1\n'; boot(m)
    expect(not any(c[0] == 'widget_set_visible' for c in m.calls), 'marker found: stock, the grid is not touched')
    # P2. every give-up shows the grid again
    m = menu_machine(page); boot(m); m.top_main = HOME_WIN; m.present.add(KILL_SD); m.call(open_cb)
    expect(('widget_set_visible', g, 1) in m.calls and 'window_open' not in m.names(), 'kill switch at open time: the grid is shown, no menu')
    m = menu_machine(page); boot(m); m.top_main = 0; m.call(open_cb)
    expect(('widget_set_visible', g, 1) in m.calls, 'no topmost window: the grid is shown')
    m = menu_machine(page); boot(m); m.top_main = HOME_WIN; m.home_opened = 0; m.timers = []
    m.call(open_cb)
    for _ in range(MAX_TRIES + 2):
        if not m.timers: break
        m.timers = []; m.call(open_cb)
    expect(('widget_set_visible', g, 1) in m.calls, 'Home never opens: after the last retry the grid is shown')
    m = menu_machine(page); boot(m); m.top_main = 0x24000000; m.call(open_cb)
    expect(('widget_set_visible', g, 1) not in m.calls, 'another window on top: the grid stays hidden (its close brings Home back and reopens the menu)')

    # 16. the menu's other rows are unchanged by all this
    m = armed(); m.call(on_row, a0=rowsM + 12 * next(i for i, r in enumerate(page.rows) if r.action == pod_pages.ACT_PLAYER))
    expect('on_backtoplayer_onclick' in m.names(), 'Now Playing still goes to the player')

    # 17. boot resume swap (Memory Playback / Car Mode): after hm_arm() writes the marker, if stock home_page_init
    # left playing_page on top (and not AirPlay / DLNA), swap it to standalone LVGL Now Playing and close stock playing_page.
    class SwapHM(HM):
        def __init__(self):
            super().__init__()
            self.lv_page_rc, self.lv_radio_rc, self.play_type, self.radio_on, self.playing_rec = 0, 0, 0, 0, 0x25000000
            for sym in ('lvplay_open_page', 'lvplay_open_radio', 'rd_running', 'cc_playing', 'mclGetPlayType'):
                addr = PSYMS.get(sym) or (pod.FUNCTIONS[sym][2] if sym in pod.FUNCTIONS else 0)
                if addr: self.handlers[addr] = sym

        def _hook(self, u, address, size, _):
            name = self.handlers.get(address, '')
            if name == 'lvplay_open_page':
                self.calls.append(('lvplay_open_page', u.reg_read(UC_MIPS_REG_A0)))
                ret = self.lv_page_rc
            elif name == 'lvplay_open_radio':
                self.calls.append(('lvplay_open_radio',))
                ret = self.lv_radio_rc
            elif name == 'rd_running':
                ret = self.radio_on
            elif name == 'cc_playing':
                ret = self.playing_rec
            elif name == 'mclGetPlayType':
                ret = self.play_type
            else:
                return super()._hook(u, address, size, _)
            u.reg_write(UC_MIPS_REG_V0, ret & 0xffffffff)
            u.reg_write(UC_MIPS_REG_PC, u.reg_read(UC_MIPS_REG_RA))

    def make_swap(win_name='playing_page', opened=1, pt=0, rec=0x25000000, lv_rc=0, radio=0):
        m = SwapHM()
        w = m.alloc(0x80)
        m.setword(w + O['W_NAME'], m.cstr(win_name))
        m.top_main = w
        m.home_opened = opened
        m.play_type = pt
        m.playing_rec = rec
        m.lv_page_rc = lv_rc
        m.radio_on = radio
        return m, w

    # Opened stock playing_page with active local track -> marker first, then lvplay_open_page(0), then window_close
    m, pw = make_swap(opened=1)
    boot(m)
    ir = next(i for i, c in enumerate(m.calls) if c[0] == 'rename' and c[2] == RUN)
    il = next((i for i, c in enumerate(m.calls) if c == ('lvplay_open_page', 0)), -1)
    ic = next((i for i, c in enumerate(m.calls) if c == ('window_close', pw)), -1)
    expect(RUN in m.fs and 0 <= ir < il < ic,
           f'boot resume (opened playing_page): marker written before lvplay_open_page(0), then stock closed ({m.calls})')

    # Unopened stock playing_page -> defers window_close to EVT_WINDOW_OPEN
    m, pw = make_swap(opened=0)
    boot(m)
    open_bind = [c for c in m.calls if c[0] == 'widget_on' and c[1] == pw and c[2] == O['EVT_WINDOW_OPEN']]
    expect(('lvplay_open_page', 0) in m.calls and ('window_close', pw) not in m.calls and len(open_bind) == 1,
           f'boot resume (unopened playing_page): opens LVGL and defers close to EVT_WINDOW_OPEN ({m.calls})')
    m.calls = []
    m.call(open_bind[0][3], a0=open_bind[0][4], a1=0)
    expect(('window_close', pw) in m.calls, 'deferred EVT_WINDOW_OPEN handler closes stock playing_page')

    # AirPlay / DLNA / HiFi / Tidal -> stay on stock playing_page
    for pt, label in ((O['QP_STREAM_A'], 'AirPlay'), (O['QP_STREAM_B'], 'DLNA'),
                      (O['QP_STREAM_C'], 'HiFi'), (O['QP_STREAM_D'], 'Tidal')):
        m, pw = make_swap(pt=pt)
        boot(m)
        expect(('lvplay_open_page', 0) not in m.calls and ('window_close', pw) not in m.calls,
               f'boot resume under {label} stays on stock playing_page')

    # lvplay_open_page fails -> keep stock playing_page open
    m, pw = make_swap(lv_rc=-1)
    boot(m)
    expect(('lvplay_open_page', 0) in m.calls and ('window_close', pw) not in m.calls,
           'boot resume: failed LVGL open keeps stock playing_page open')

    # No playing track / other top window / crash guard tripped (BAD_NOTE) / kill switch -> no swap
    m, pw = make_swap(rec=0)
    boot(m)
    expect(('lvplay_open_page', 0) not in m.calls and ('window_close', pw) not in m.calls,
           'boot resume with cc_playing()==NULL stays on stock playing_page')
    m, pw = make_swap(win_name='guide_page')
    boot(m)
    expect(('lvplay_open_page', 0) not in m.calls and ('window_close', pw) not in m.calls,
           'non-playing_page top window is left untouched')
    for label, setup in (('BAD_NOTE (crash fallback)', lambda m: m.fs.__setitem__(BAD, b'1\n')),
                         ('kill switch', lambda m: m.present.add(KILL_SD))):
        m, pw = make_swap()
        setup(m)
        boot(m)
        expect(('lvplay_open_page', 0) not in m.calls and ('window_close', pw) not in m.calls,
               f'boot resume with {label} does not open LVGL or close stock playing_page')


def run(ctx):
    home_tests(ctx.expect, ctx.page)
