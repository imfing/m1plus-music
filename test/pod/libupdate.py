"""Settings > Library > Update Library (patch/libupdate.c, docs/modules/libupdate.md): our page for stock's systemset/updatemusic_page. Auto Update is stock's own byte (autoscan_flag, [SYSSET] AUTOSCAN): stock's toggle
(0x4afb1c), Update Now (0x4afad0) and Choose Folders (0x4afc54) run under the emulator beside ours and the bytes, the ini write and the calls are compared. Last Updated is the card record the hook at the scan
dialog's finish (payload hook 34) writes: stock's own timer callback (0x47c0c0) runs through the hook with the worker's states, and only a finished scan that was not cancelled leaves a record."""
import os
from harness import *   # noqa: F401,F403  (test/patch.py initialises the harness before loading a module)

AUTO, STATE = (pod.DATA[n][0] for n in ('AUTOSCAN_FLAG', 'SCAN_STATE'))
TOGGLE, UPDATE_NOW, FOLDERS, TIMER, REFRESH = 0x4afb1c, 0x4afad0, 0x4afc54, 0x47c0c0, 0x47bc14
REC = '/mnt/mmc/.m1plus/library-updated'
NO_CARD = 'Insert a TF card'


class LU(Machine):
    """The stock calls the page and the stock handlers make: a card that is or is not there, the song count, the scan's stop flag, the dialog's refresh (recorded); the ini writes keep their value."""
    def __init__(self, auto=0, card=True, songs=4812, stop=0, state=0, lv_ok=False):
        super().__init__()
        self.handlers[REFRESH] = 'scan_refresh'
        self.lv_ok = lv_ok
        if lv_ok: self.handlers[PSYMS['lvh_open']] = 'lvh_open'
        self.u.mem_write(AUTO, bytes([auto])); self.setword(STATE, state)
        self.card_mounted, self.songs, self.stop, self.mount = card, songs, stop, card
        self.contexts = []
        self.exec_rc = 0   # what sqlite3_exec returns (0 SQLITE_OK, 5 SQLITE_BUSY)
        self.present.add('/mnt/mmc/.m1plus') if card else None

    def _hook(self, u, address, size, _):
        name = self.handlers.get(address)
        if name == 'lvh_open':
            self.calls.append(('window_open', 'm1plus_lvgl'))
            ret = 0 if self.windows.get('m1plus_lvgl', 1) else 0xffffffff
            u.reg_write(UC_MIPS_REG_V0, ret); u.reg_write(UC_MIPS_REG_PC, u.reg_read(UC_MIPS_REG_RA)); return
        if name not in ('toolsCheckMount', 'toolsGetUserStop', 'toolsGetDbTableNumber', 'getFormatString', 'scan_refresh', 'navigator_to_with_context', 'toolsDatabaseCommit', 'sqlite3_exec'):
            return super()._hook(u, address, size, _)
        a0, a1, a2 = (u.reg_read(r) for r in (UC_MIPS_REG_A0, UC_MIPS_REG_A1, UC_MIPS_REG_A2))
        if name == 'navigator_to_with_context':
            if self.read_cstr(a0) == 'dialog/scanmusic_dialog': self.contexts.append([self.word(a1 + 4 * i) for i in range(4)])
            return super()._hook(u, address, size, _)
        ret = 0
        if name == 'toolsCheckMount': self.calls.append((name, self.read_cstr(a0))); ret = int(self.mount)
        elif name == 'toolsGetUserStop': ret = self.stop
        elif name == 'toolsGetDbTableNumber': self.calls.append((name, self.read_cstr(a0), self.read_cstr(a1))); ret = self.songs & 0xffffffff
        elif name == 'getFormatString': self.calls.append((name, self.read_cstr(a0))); self.u.mem_write(a1, NO_CARD.encode() + b'\0')
        elif name == 'toolsDatabaseCommit': self.calls.append((name,))
        elif name == 'sqlite3_exec': self.calls.append((name, a0, self.read_cstr(a1))); self.exec_args = (u.reg_read(UC_MIPS_REG_A3), self.word(u.reg_read(UC_MIPS_REG_SP) + 0x10)); ret = self.exec_rc
        else: self.calls.append((name, a0, a1))
        u.reg_write(UC_MIPS_REG_V0, ret); u.reg_write(UC_MIPS_REG_PC, u.reg_read(UC_MIPS_REG_RA))

    def byte(self, a): return self.u.mem_read(a, 1)[0]
    def text(self, fn, n=64):
        buf = self.alloc(n); self.u.mem_write(buf, bytes(n)); self.call(PSYMS[fn], a0=buf, a1=n, count=3000000); return self.read_cstr(buf)


def state_tests(ctx):
    """Auto Update, Update Now and Choose Folders against stock's handlers; the pins."""
    expect = ctx.expect
    expect(pod.DATA['AUTOSCAN_FLAG'][0] == 0xa0a1c9 and pod.DATA['SCAN_STATE'][0] == 0xa08150 and pod.FUNCTIONS['toolsGetDbTableNumber'][2] == 0x5f3d90 and pod.FUNCTIONS['toolsGetUserStop'][2] == 0x5f1b48
           and pod.FUNCTIONS['toolsCheckMount'][2] == 0x5e5fb4, 'the byte, the scan state word and the three stock calls are pinned addresses')
    m0 = Machine()
    expect(all(m0.word(a) == w for a, w, _ in pod.LIBUPDATE_PINS if a != pod.LIBUPDATE_SITE and a not in pod.LIBUPDATE_COMMIT_SITES + (pod.LIBUPDATE_BATCH_SITE, pod.LIBUPDATE_PATH_SITE)) and len(pod.LIBUPDATE_PINS) > 55, f'every pinned stock word is demo\'s ({len(pod.LIBUPDATE_PINS)} pins)')
    pins = {a for a, _, _ in pod.LIBUPDATE_PINS}
    expect({0x4afb04, 0x4afb60, 0x4afb64, 0x4afc74, 0x4afcac, pod.LIBUPDATE_SITE, 0x47c110, 0x47ba70, 0x47bad0, 0x5f1b44, 0x5f1b5c, 0x5f3f24, 0x47c2b0, 0x47bc14} <= pins, 'the handlers\' calls, the scan state\'s writers and readers, the stop byte and the hook site are pinned')
    # Auto Update: from both states, stock's toggle and ours leave the same byte and the same ini write, and the image follows the byte
    for auto in (0, 1):
        ms = LU(auto=auto); ms.widget('img_autoswitch'); ms.call(TOGGLE, a0=ms.window, count=3000000)
        mo = LU(auto=auto); r = mo.call(PSYMS['lu_auto_toggle'], count=3000000)
        wr = lambda m: [c for c in m.calls if c[0] == 'write_int_config']
        expect(ms.byte(AUTO) == mo.byte(AUTO) == 1 - auto and wr(ms) == wr(mo) == [('write_int_config', 1 - auto, 'SYSSET', 'AUTOSCAN')] and r == 1 - auto,
               f'Auto Update from {auto}: stock\'s toggle and ours leave the byte {mo.byte(AUTO)} and write [SYSSET] AUTOSCAN = {1 - auto}')
        expect(any(c[0] == 'image_base_set_image' and c[2] == ('sset_on' if auto == 0 else 'sset_off') for c in ms.calls), f'stock\'s toggle shows sset_{"on" if auto == 0 else "off"} (the generic switch does the same)')
        expect(mo.call(PSYMS['lu_auto'], count=100000) == mo.byte(AUTO), 'the shown state is the byte')
    mo = LU(auto=1); mo.call(PSYMS['lu_auto_toggle'], count=3000000); w1 = [c for c in mo.calls if c[0] == 'write_int_config']; mo.call(PSYMS['lu_auto_toggle'], count=3000000)
    expect(mo.byte(AUTO) == 1 and w1 == [('write_int_config', 0, 'SYSSET', 'AUTOSCAN')] and [c for c in mo.calls if c[0] == 'write_int_config'] == [('write_int_config', 1, 'SYSSET', 'AUTOSCAN')], 'two taps are back where they started, each written')
    # Update Now: stock's handler and ours open the dialog with the same context of four zero words, and nothing else
    ms = LU(); ms.call(UPDATE_NOW, a0=ms.window, count=3000000)
    mo = LU(); mo.call(PSYMS['lu_update_now'], count=3000000)
    nav = lambda m: [c for c in m.calls if c[0] == 'navigator_to_with_context']
    expect(ms.contexts == mo.contexts == [[0, 0, 0, 0]] and [c[1] for c in nav(ms)] == [c[1] for c in nav(mo)] == ['dialog/scanmusic_dialog'] and len(nav(mo)) == 1,
           'Update Now: navigator_to_with_context("dialog/scanmusic_dialog", four zero words), as stock\'s handler')
    expect(not any(c[0] in ('toolsCheckMount', 'stop_player', 'navigator_to') for c in mo.calls), 'Update Now checks no card and starts nothing else (stock\'s handler does not either)')
    # Choose Folders: the card check, then LVGL picker (stock's page as fallback), or stock's message box
    for card in (True, False):
        mo = LU(card=card, lv_ok=True); mo.call(PSYMS['lu_folders'], count=3000000)
        key = lambda m: [c for c in m.calls if c[0] in ('toolsCheckMount', 'navigator_to', 'getFormatString', 'toast')]
        if card:   # (stock's no-card branch calls libc through demo's GOT, which the emulator does not map: that branch is pinned, LIBUPDATE_PINS)
            ms = LU(card=card); ms.call(FOLDERS, a0=ms.window, count=3000000)
            expect(key(ms)[:1] == key(mo)[:1] == [('toolsCheckMount', '/mnt/mmc')] and ('window_open', 'm1plus_lvgl') in mo.calls and ('navigator_to', 'systemset/specfolder_page') not in mo.calls,
                   f'Choose Folders with a card: stock\'s handler and ours check the card first; ours opens the LVGL picker, not stock\'s page ({key(mo)})')
            mf = LU(card=card, lv_ok=True); mf.windows = {'m1plus_lvgl': 0}; mf.call(PSYMS['lu_folders'], count=3000000)
            expect(('navigator_to', 'systemset/specfolder_page') in mf.calls, 'a picker window that will not open: stock\'s page')
        else: expect(key(mo)[0] == ('toolsCheckMount', '/mnt/mmc') and key(mo)[1] == ('getFormatString', 'msg_nottf') and key(mo)[2] == ('toast', NO_CARD, 1, 2000) and len(key(mo)) == 3, 'no card: stock\'s msg_nottf box (kind 1, 2000 ms), no page')
    # the Songs text
    for n, want in ((0, '0'), (7, '7'), (999, '999'), (1000, '1,000'), (4812, '4,812'), (12345, '12,345'), (123456, '123,456'), (1234567, '1,234,567'), (-1, '')):
        m = LU(songs=n)
        expect(m.text('lu_songs_text') == want and (n < 0 or ('toolsGetDbTableNumber', 'songtable', '/mnt/data/database.db') in m.calls), f'{n} songs read "{want}"')


def hook_tests(ctx):
    """The hook at the scan dialog's finish, through stock's own timer callback, and the record's text."""
    expect = ctx.expect
    stock_demo, built = stock_demo_bytes(), built_demo_bytes()
    w = lambda b, a: struct.unpack_from('<I', b, pod.fileoff(b, a))[0]
    site = pod.LIBUPDATE_SITE
    expect(site == 0x47c0fc and w(stock_demo, site) == 0x0411fec5 and w(built, site) >> 26 == 3 and (w(built, site) & 0x3ffffff) << 2 == PSYMS['lu_scan_finish'], 'the build replaced stock\'s `bal 0x47bc14` at 0x47c0fc by `jal lu_scan_finish`')
    expect(all(w(stock_demo, a) == old and (a == site or w(built, a) == old) for a, old, _ in pod.LIBUPDATE_PINS if 0x47c0e0 <= a <= 0x47c118) and w(built, site + 4) == 0x02002025 and w(built, 0x47c190) == 0x0411fea0,
           'the callback around the site is stock\'s: the delay slot (a0 = the dialog), the state increment and the other call of the refresh (still scanning)')
    sites = pod.LIBUPDATE_COMMIT_SITES
    expect(sites == (0x4ea4b0, 0x4ea5dc) and all(w(stock_demo, a) == 0x0320f809 and w(stock_demo, a + 4) == 0 and w(stock_demo, a - 4) == 0x8f99ba78 for a in sites), 'stock: both scan functions end in `jalr t9` (toolsDatabaseCommit, GOT load before, nop after)')
    expect(all(w(built, a) >> 26 == 3 and (w(built, a) & 0x3ffffff) << 2 == PSYMS[fn] and w(built, a + 4) == 0 and w(built, a - 4) == 0x8f99ba78 for a, fn in zip(sites, ('lu_commit', 'lu_commit_folders'))), 'the build replaced them by `jal lu_commit` (the full scan) and `jal lu_commit_folders`')
    expect({0x4ea47c, 0x4ea524} <= {a for a, _, _ in pod.LIBUPDATE_PINS} and pod.DATA['DB_TX'][0] == 0xa0f7f0 and pod.DATA['DB_HANDLE'][0] == 0xa0f3e4, 'a failed toolsInitDatabase skipping the commit is pinned; the transaction word and the handle are pinned addresses')
    expect(MANIFEST['hook_libupdate'] == {'addr': site, 'target': PSYMS['lu_scan_finish']} and MANIFEST['hook_libupdate_commit'] == {'addr': sites[0], 'target': PSYMS['lu_commit']} and MANIFEST['hook_libupdate_commit_spec'] == {'addr': sites[1], 'target': PSYMS['lu_commit_folders']}, 'the manifest records the hooks')

    def tick(state, stop=0, card=True, wall=1800000000, commit=True, rc=0, tx=3, batch_rc=None, batch_sql='COMMIT;'):
        """Stock's timer callback 0x47c0c0 on a dialog widget, with the worker's state word."""
        m = LU(state=state, stop=stop, card=card); m.wall = wall; m.exec_rc = rc
        m.setword(pod.DATA['DB_TX'][0], tx); m.setword(pod.DATA['DB_HANDLE'][0], 0x1234)
        m.commit_calls = []
        if batch_rc is not None:   # stock's batch COMMIT (every 100 rows), through the hook, before the scan's own commit
            m.exec_rc = batch_rc; m.call(PSYMS['lu_batch_exec'], a0=0x1234, a1=m.cstr(batch_sql), count=100000); m.exec_rc = rc
        if commit: m.call(PSYMS['lu_commit'], count=100000); m.commit_calls = [c for c in m.calls if c[0] in ('sqlite3_exec', 'toolsDatabaseCommit')]   # the scan function's toolsDatabaseCommit, through the hook
        dlg = m.alloc(0x40); win = m.alloc(0x40); m.setword(win + 0x24, dlg)
        m.widget('img_animation')
        m.call(TIMER, a0=win, count=3000000)
        return m, dlg
    # a finished, not cancelled scan: the refresh first (stock's, with done = 1), then the record, once (state 1; the second tick has state 2)
    m, dlg = tick(1)
    names = m.names()
    expect(('scan_refresh', dlg, 1) in m.calls and m.fs.get(REC) == b'1800000000\n' and m.u.mem_read(STATE, 4) == struct.pack('<I', 2), 'a finished scan: the dialog\'s refresh, the time on the card, the state 2')
    expect(names.index('scan_refresh') < min(i for i, c in enumerate(m.calls) if c[0] in ('open', 'rename')), 'stock\'s refresh runs before the record is written')
    m2 = LU(state=2); m2.call(PSYMS['lu_scan_finish'], a0=0x1000, a1=1, count=3000000)
    expect(('scan_refresh', 0x1000, 1) in m2.calls and REC not in m2.fs, 'the second finished tick (state 2): the refresh, no second record')
    m, dlg = tick(1, stop=1)
    expect(('scan_refresh', dlg, 1) in m.calls and REC not in m.fs, 'a cancelled scan (toolsGetUserStop): the refresh, no record')
    m, dlg = tick(1)
    expect(m.commit_calls == [('sqlite3_exec', 0x1234, 'COMMIT;'), ('toolsDatabaseCommit',)] and m.word(pod.DATA['DB_TX'][0]) == 0,
           'lu_commit runs the COMMIT on the handle, clears the transaction word, then stock\'s commit')
    m, dlg = tick(1, rc=5)
    expect(m.commit_calls == [('sqlite3_exec', 0x1234, 'COMMIT;'), ('toolsDatabaseCommit',)] and REC not in m.fs, 'a COMMIT that fails (SQLITE_BUSY): stock\'s commit still closes, Last Updated is not written')
    m, dlg = tick(1, batch_rc=5)
    expect(REC not in m.fs, 'a failed batch COMMIT (every 100 rows), then a clean final COMMIT: Last Updated is not written')
    m, dlg = tick(1, batch_rc=5, tx=0)
    expect(REC not in m.fs, 'a failed batch COMMIT and the transaction word at 0 at the end: not written')
    m, dlg = tick(1, batch_rc=0, batch_sql='ROLLBACK;')
    expect(REC not in m.fs, 'the insert-error path\'s ROLLBACK through the same call, even when it succeeds: not written (rows were lost)')
    m, dlg = tick(1, batch_rc=0)
    expect(m.fs.get(REC) == b'1800000000\n', 'a batch COMMIT that succeeds: recorded')
    m, dlg = tick(1, batch_rc=5)
    m.fs.pop(REC, None); m.setword(STATE, 1); m.call(PSYMS['lu_commit'], count=100000); m.call(PSYMS['lu_scan_finish'], a0=0x1000, a1=1, count=3000000)
    expect(m.fs.get(REC) == b'1800000000\n', 'the failure flag is cleared at the finish: the next clean scan records')
    ma = LU(); ma.exec_rc = 5; ma.setword(STACK + 0x10, 0x5eed); r = ma.call(PSYMS['lu_batch_exec'], a0=0x1234, a1=ma.cstr('COMMIT;'), a3=0x77, count=100000)
    expect(ma.calls == [('sqlite3_exec', 0x1234, 'COMMIT;')] and r == 5 and ma.exec_args == (0x77, 0x5eed), 'lu_batch_exec runs the same sqlite3_exec call: the result back, the fourth argument and the stack-passed fifth as the caller set them')
    expect(w(built, pod.LIBUPDATE_BATCH_SITE) >> 26 == 3 and (w(built, pod.LIBUPDATE_BATCH_SITE) & 0x3ffffff) << 2 == PSYMS['lu_batch_exec'] and w(stock_demo, pod.LIBUPDATE_BATCH_SITE) == 0x0320f809 and w(built, pod.LIBUPDATE_BATCH_SITE + 4) == 0 and w(built, 0x5f2274) == 0xafa20010
           and MANIFEST['hook_libupdate_batch'] == {'addr': pod.LIBUPDATE_BATCH_SITE, 'target': PSYMS['lu_batch_exec']}, 'toolsInsertDbTable\'s batch COMMIT call became jal lu_batch_exec; the fifth argument\'s store stays')
    m, dlg = tick(1, tx=0)
    expect(m.commit_calls == [('toolsDatabaseCommit',)] and m.fs.get(REC) == b'1800000000\n', 'no open transaction (word 0): no COMMIT run, the scan counts as committed')
    m, dlg = tick(1, commit=False)
    expect(('scan_refresh', dlg, 1) in m.calls and REC not in m.fs, 'a scan whose database did not open (no commit; both workers still set state 1): the refresh, no record')
    m, dlg = tick(1, stop=1)
    m.call(PSYMS['lu_scan_finish'], a0=0x1000, a1=1, count=3000000); m.stop = 0; m.setword(STATE, 1); m.call(PSYMS['lu_scan_finish'], a0=0x1000, a1=1, count=3000000)
    expect(REC not in m.fs, 'a cancelled scan consumed its commit flag: the next finish without a commit records nothing')
    m, dlg = tick(1)
    m.fs.pop(REC, None); m.setword(STATE, 1); m.call(PSYMS['lu_scan_finish'], a0=0x1000, a1=1, count=3000000)
    expect(REC not in m.fs, 'the commit flag is cleared when a finish consumes it')
    m, dlg = tick(0)
    expect(('scan_refresh', dlg, 0) in m.calls and REC not in m.fs, 'still scanning (state 0): the refresh with done = 0, no record')
    m, dlg = tick(1, card=False)
    expect(('scan_refresh', dlg, 1) in m.calls and REC not in m.fs and not any(c[0] == 'open' and 'library-updated' in str(c[1:]) for c in m.calls), 'no card: nothing is written')
    m, dlg = tick(1, wall=1000)
    expect(REC not in m.fs, 'a clock that was never set: no record')
    # the first record of a card makes the folder; a later one replaces the record atomically
    m = LU(state=1, card=True); m.present.discard('/mnt/mmc/.m1plus'); m.dirs.discard('/mnt/mmc/.m1plus')
    m.call(PSYMS['lu_commit'], count=100000); m.call(PSYMS['lu_scan_finish'], a0=0x1000, a1=1, count=3000000)
    expect(m.fs.get(REC) == b'1800000000\n' and ('mkdir', '/mnt/mmc/.m1plus') in m.calls, 'a card without the folder: it is made, then the record written')
    m.wall = 1800086400; m.setword(STATE, 1); m.call(PSYMS['lu_commit'], count=100000); m.call(PSYMS['lu_scan_finish'], a0=0x1000, a1=1, count=3000000)
    expect(m.fs.get(REC) == b'1800086400\n' and not [p for p in m.fs if p.endswith('.tmp')], 'the next scan replaces the record; no temp file is left')
    # the text of Last Updated: 24-hour or 12-hour by 24-Hour Time, Today / Yesterday / a date, nothing with no record
    HR = pod.DATA['TIME_24H'][0]

    def when(rec, wall=1800000000, tz=0, h24=1, lang=None):
        m = LU(); m.wall, m.tz = wall, tz; m.u.mem_write(HR, bytes([h24]))
        if rec is not None: m.fs[REC] = rec
        return m.text('lu_when_text')
    # 1800000000 = 2027-01-15 08:00:00 UTC
    now = 1800000000
    expect(when(None) == '' and when(b'') == '' and when(b'abc\n') == '' and when(b'12\n') == '' and when(b'1800000000x') == '', 'no record, an empty or a bad one, or one before the clock existed: empty (the row shows "-")')
    expect(when(b'1799995200\n') == 'Today 06:40', f'earlier today, 24-hour: {when(b"1799995200")!r}')
    expect(when(b'1799995200\n', h24=0) == 'Today 6:40 AM' and when(b'1800014400\n', h24=0, wall=1800015000) == 'Today 12:00 PM', 'the 12-hour clock: 6:40 AM, 12:00 PM')
    expect(when(b'1799931600\n') == 'Yesterday 13:00', f'yesterday: {when(b"1799931600")!r}')
    expect(when(b'1799280000\n') == 'Jan 8 00:00' or when(b'1799280000\n').startswith('Jan '), f'older this year: {when(b"1799280000")!r}')
    expect(when(b'1799995200\n', tz=8 * 3600) == 'Today 14:40' and when(b'1799995200\n', wall=now + 20 * 3600, tz=8 * 3600) == 'Yesterday 14:40', 'local time: the zone moves the clock and the day')
    expect(when(b'1760000000\n') == '2025-10-09', f'another year: the date alone ({when(b"1760000000")!r})')
    expect(when(b'1800000000\n', wall=1000) == '', 'a clock that is not set: no text')


class PathM(ListMachine):
    """The scan dialog's folder label: its text kept, widths from the built font at the label's size."""
    def __init__(self, font, px):
        super().__init__()
        from awtk_text import StbText
        st = StbText(font, px); self.measure = lambda t: st.layout(t)[1]


def path_tests(ctx):
    """The scan dialog's folder line (payload hook 34, lu_scan_path): the label two lines tall, a long path broken into two lines that fit, in the built font."""
    expect = ctx.expect
    import awtk_ui
    from awtk_text import Ttf
    stock_demo, built = stock_demo_bytes(), built_demo_bytes()
    w = lambda b, a: struct.unpack_from('<I', b, pod.fileoff(b, a))[0]
    site = pod.LIBUPDATE_PATH_SITE
    expect(site == 0x47bda8 and w(stock_demo, site) == 0x0320f809 and w(built, site) >> 26 == 3 and (w(built, site) & 0x3ffffff) << 2 == PSYMS['lu_scan_path']
           and w(built, site + 4) == w(stock_demo, site + 4) == 0x02802025 and w(built, site - 4) == 0x02002825 and site in {a for a, _, _ in pod.LIBUPDATE_PINS}
           and MANIFEST['hook_libupdate_path'] == {'addr': site, 'target': PSYMS['lu_scan_path']},
           'the refresh\'s `jalr widget_set_text_utf8` on label_scanfolder became `jal lu_scan_path`; a0 (delay slot) and a1 stay stock\'s')
    root = awtk_ui.parse(open(os.path.join(WORK, 'rootfs', 'release/assets/default/raw/ui/dialog/scanmusic_dialog.bin'), 'rb').read())
    lab, msg, btn = root.find('label_scanfolder'), root.find('label_msg2'), root.find('btn_cancel')
    px = int(lab.get('style:normal:font_size'))
    expect((lab.x, lab.y, lab.w, lab.h) == (12, 326, 296, 44) and lab.get('line_wrap') == 'true' and px == 18 and msg.y + msg.h <= lab.y and lab.y + lab.h < btn.y and btn.y + btn.h <= 480 - 30
           and all(lab.get(f'style:{st}:text_align_v') == 'top' for st in ('normal', 'disable', 'focused')),
           'the folder label: two 18 px lines inside 12 px margins, top-aligned (line 1 stays put between one and two lines), under the message and over Cancel, which moved down')
    font = Ttf(os.path.join(WORK, 'rootfs/release/assets/default/raw/fonts/default.ttf'))
    room = lab.w - 8   # patch/libupdate.c LU_PATH_PAD

    def run(text, label=True):
        m = PathM(font, px)
        lw = m.alloc(0x40) if label else 0
        if lw: m.setword(lw + 8, lab.w)   # W_W
        m.call(PSYMS['lu_scan_path'], a0=lw, a1=m.cstr(text), count=3000000)
        got = m.wtext.get(lw)
        return m, (got.encode('latin-1').decode('utf-8') if got is not None else None)

    width = PathM(font, px).measure
    m, got = run('SD:/Music/Album')
    expect(got == 'SD:/Music/Album', 'a path that fits one line: stock\'s text')
    m, got = run('')
    expect(got == '', 'the finish (empty text): stock\'s text')
    m, got = run('SD:/Music/Some Artist/Some Album', label=False)
    expect(got == 'SD:/Music/Some Artist/Some Album', 'no label: stock\'s call alone')
    p = 'SD:/Music/Pink Floyd/The Dark Side of the Moon/CD1'
    m, got = run(p)
    l1, _, l2 = got.partition('\n')
    expect(width(p) > room and l1 + l2 == p and l1 == 'SD:/Music/Pink Floyd/' and width(l1) <= room and width(l2) <= room
           and width(p[:len(l1) + p[len(l1):].index('/') + 1]) > room,
           f'a path two lines wide: broken after the last "/" that fits, both lines inside {room} px ({got!r})')
    p = 'SD:/Music/Pink Floyd/The Dark Side of the Moon (2011 Remaster)/CD1'
    m, got = run(p)
    l1, _, l2 = got.partition('\n')
    expect(width(p[len('SD:/Music/Pink Floyd/'):]) > room and l1 + ' ' + l2 == p and not l1.endswith(' ') and not l2.startswith(' ') and width(l1) <= room and width(l2) <= room
           and width(p[:p.index(' ', len(l1) + 1)]) > room,
           f'the rest after the last "/" too wide for line 2: broken at the last space that fits, the space dropped ({got!r})')
    p = 'SD:/Music/Johann Sebastian Bach/Goldberg Variations BWV 988 (Glenn Gould, 1981 Digital Recording)/Disc 1 - Aria and Variations'
    m, got = run(p)
    l1, _, l2 = got.partition('\n')
    expect(l2.startswith('\u2026') and p.startswith(l1) and p.endswith(l2[1:]) and width(l1) <= room and width(l2) <= room
           and width(p[:len(l1) + 1]) > room and width('\u2026' + p[len(p) - len(l2):]) > room,
           f'a path wider than two lines: line 1 the longest start that fits, line 2 the longest end after an ellipsis ({got!r})')
    p = 'SD:/' + 'A' * 90
    m, got = run(p)
    l1, _, l2 = got.partition('\n')
    expect(len(l1) > 4 and p.startswith(l1) and l2.startswith('\u2026') and p.endswith(l2[1:]) and width(l1) <= room and width(l2) <= room,
           f'one long folder name: line 1 is not cut to "SD:/" ({got!r})')
    p = 'SD:/音乐/周杰伦/叶惠美 (2003)/' + '晴天' * 12
    m, got = run(p)
    l1, _, l2 = got.partition('\n')
    expect('\n' in got and width(l1) <= room and width(l2) <= room and p.startswith(l1) and (p == l1 + l2 or p.endswith(l2[1:])), f'CJK: both lines fit ({got!r})')
    p = 'SD:/' + '/'.join(['Folder %03d' % i for i in range(92)])
    m, got = run(p)
    l1, _, l2 = got.partition('\n')
    expect(len(p.encode()) > 1000 and width(l1) <= room and width(l2) <= room and p.endswith(l2[1:]), 'a path near stock\'s 1 KB buffer: two lines that fit')


def entry_tests(ctx):
    """Every way into Update Library: Settings > Library, the menu item, the Home grid's tile; and the page's rows."""
    expect, P = ctx.expect, pod_pages
    def row_machine(action, arg, lv_ok=True):
        m = LU(lv_ok=lv_ok)
        r = m.alloc(12); m.setword(r, m.cstr('pod_row0')); m.setword(r + 4, action); m.setword(r + 8, arg)
        m.call(PSYMS['on_row'], a0=r, count=30000000)
        return m
    m = row_machine(P.ACT_PAGE, P.LIBUPDATE_PAGE_INDEX)
    expect(('window_open', 'm1plus_lvgl') in m.calls and not [c for c in m.calls if c[0] in ('navigator_to', 'navigator_to_with_context')], 'the Library page\'s row (a page link) opens our LVGL page')
    m = row_machine(P.ACT_HOME, P.HOME_UPDATE)
    expect(('window_open', 'm1plus_lvgl') in m.calls and not [c for c in m.calls if c[0] in ('navigator_to', 'navigator_to_with_context', 'stock_resume')], 'the menu / Extras item (a Home destination, id 2) opens our LVGL page, not stock\'s')
    m = LU(lv_ok=True); m.windows = {'m1plus_lvgl': 0}; r = m.alloc(12); m.setword(r, m.cstr('pod_row0')); m.setword(r + 4, P.ACT_HOME); m.setword(r + 8, P.HOME_UPDATE)
    m.call(PSYMS['on_row'], a0=r, count=30000000)
    expect(('stock_resume', 0x1) not in m.calls and any(c[0] == 'stock_resume' for c in m.calls), 'a page that will not open: stock\'s dispatcher takes the id')
    # the stock grid's tile (payload hook 1): our LVGL page; the kill switch and a failing page leave stock's tile
    for kill, bad, want in ((False, False, 'ours'), (True, False, 'stock'), (False, True, 'stock')):
        m = LU(lv_ok=True)
        if kill: m.present.add('/mnt/mmc/m1plus-off')
        if bad: m.windows = {'m1plus_lvgl': 0}
        m.call(PSYMS['m1plus_home_click'], a0=m.icon('2'), count=3000000)
        expect(any(c[0] == 'stock_resume' for c in m.calls) == (want == 'stock') and (('window_open', 'm1plus_lvgl') in m.calls) == (want == 'ours' or bad), f'the grid tile (kill {kill}, page fails {bad}): {want}\'s page')
    # the page's rows: Update Now and Choose Folders through the row tap
    m = row_machine(P.ACT_LUNOW, 0)
    expect(m.contexts == [[0, 0, 0, 0]], 'the Update Now row opens the scan dialog with the zero context')
    m = row_machine(P.ACT_LUFOLDERS, 0)
    expect(('window_open', 'm1plus_lvgl') in m.calls and ('navigator_to', 'systemset/specfolder_page') not in m.calls, 'the Choose Folders row opens our LVGL folder picker')


def page_tests(ctx):
    """The page as cards, its texts, the row kinds; the asset."""
    expect, P = ctx.expect, pod_pages
    LP = P.LIBUPDATE_PAGE
    expect((LP.key, LP.title, LP.kind) == ('m1plus_libupdate', 'Update Library', 'cards') and P.PAGE_ORDER[-16:-14] == ['m1plus_libupdate', 'm1plus_lupick'], 'the page, its title, then the picker after it in PAGE_ORDER')
    expect([(r.label, r.action) for r in LP.rows] == [('Songs', P.ACT_INFO), ('Last Updated', P.ACT_INFO), ('Update Now', P.ACT_LUNOW), ('Choose Folders', P.ACT_LUFOLDERS), ('Auto Update', P.ACT_LUAUTO)]
           and (P.ACT_LUNOW, P.ACT_LUFOLDERS, P.ACT_LUAUTO) == (193, 194, 195) and (LP.rows[0].arg, LP.rows[1].arg) == (P.INFO_LUSONGS, P.INFO_LUWHEN) and P.INFO_LUWHEN == P.INFO_LUSONGS + 1, 'the five rows and their actions')
    expect([P.row_kind(r) for r in LP.rows] == ['info', 'info', 'action', 'link', 'switch'], 'two info rows (no touch), the action row, the link and the switch')
    lay = LP.layout
    expect([type(x).__name__ if x is not P.GAP else 'GAP' for x in lay] == ['Row', 'Row', 'GAP', 'Row', 'Row', 'Note', 'Row', 'Note'] and lay[5].text == P.LU_NOTE1 and lay[7].text == P.LU_NOTE2 and lay[5].lines == lay[7].lines == 2,
           'card 1 (info), a gap, card 2 with its note, then the switch with its note')
    expect(P.LU_NOTE1 == 'Choose Folders only adds new music. To remove deleted songs, use Update Now.' and P.LU_NOTE2 == 'Updates after a card is inserted or USB transfer ends.', 'the two notes')
    lib = P.LIBRARY_PAGE.rows[0]
    expect((lib.label, lib.action, lib.arg) == ('Update Library', P.ACT_PAGE, P.LIBUPDATE_PAGE_INDEX) and P.row_kind(lib) == 'link' and P.SETTINGS_PAGE.rows and not any(r.action == P.ACT_HOME and r.arg == P.HOME_UPDATE for pg in P.PAGES if pg.kind == 'cards' for r in pg.rows),
           'Settings > Library: Update Library is a link to our page (a chevron); no settings page opens stock\'s')
    expect(P.ITEMS[P.ITEM_IDS.index('Update Library')].arg == P.HOME_UPDATE, 'the menu item keeps its frozen id (the payload redirects id 2)')
    expect(P.NOGLYPH_ACTIONS[:3] == (P.ACT_LUNOW, P.ACT_LUFOLDERS, P.ACT_LUAUTO) and P.ACT_LUAUTO in P.SWITCH_ACTIONS and P.ACT_LUNOW in P.ACTION_ACTIONS, 'the rows have no glyph; the switch and the action row are in their kind lists')
    import pod_i18n
    keys = ('Last Updated', 'Update Now', 'Choose Folders', 'Auto Update', P.LU_NOTE1, P.LU_NOTE2)
    expect(all(k in pod_i18n.TEXT and all(pod_i18n.TEXT[k][loc] for loc in pod_i18n.LOCALES) for k in keys), 'every text has a translation in all 13 languages')
    expect(pod_i18n.key_for('Update Library') == 'sset_updatemusic', 'the title and the Library row are stock\'s sset_updatemusic')
    # the value texts fit their column: the longest (a 12-hour "Yesterday 12:00 PM", "Sep 30 12:00 PM") in the info value face
    from awtk_text import Ttf, awtk_width
    fon = Ttf(os.path.join(WORK, 'rootfs/release/assets/default/raw/fonts/default.ttf')) if os.path.exists(os.path.join(WORK, 'rootfs/release/assets/default/raw/fonts/default.ttf')) else None
    import pod_settings as ST
    if fon:
        worst = max(awtk_width(fon, s, ST.INFO_PX) for s in ('Yesterday 12:00 PM', 'Today 12:00 PM', 'Sep 30 12:00 PM', '1,234,567'))
        label = max(awtk_width(fon, s, 21) for s in ('Last Updated', 'Songs'))
        expect(worst <= ST.INFO_MAX and worst + label + 60 <= 310, f'the longest value is {worst} px in the info column ({ST.INFO_MAX}) and fits beside the 21 px label ({label} px) in the card')





SECTIONS = [state_tests, hook_tests, path_tests, entry_tests, page_tests]
