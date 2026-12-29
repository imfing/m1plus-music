"""LVGL Subsonic Root & Folders (patch/lvnd.c): signed-out empty state & pills, configured 7 rows & status line
(connected / offline / syncing / downloads), "..." card (Sync Now dimmed while syncing, Server Settings), Search
button, Folders level stack (root A-Z index & rail, directory enter & Back with saved offset, song tap & Play/Shuffle
pills into LVGL Now Playing, "..." song sheet, live refresh)."""
import os
from PIL import Image
from harness import *   # noqa: F401,F403

L = sibling('lvgl')
ND = sibling('ndflow')
NF = sibling('ndfolders')
SA, SS = ND.SA, ND.SS
WIN, BIG = L.WIN, 200000000
XX = os.path.join(WORK, 'rootfs', 'release', 'assets', 'default', 'raw', 'images', 'xx')


class LVND(L.LVN, SS.SM):
    def __init__(self, configured=True, site=None, wifi=4, synced=False):
        super().__init__(albums=0)
        self.dirs.update({'/mnt/mmc', '/mnt/mmc/.m1plus'})
        self.present.add(SA.PCN.CA)
        self.reuse_heap = True
        self.fs['/dev/urandom'] = bytes(range(1, 65))
        self.card_mounted, self.wifi, self.heap_cost = True, wifi, {}
        if configured:
            self.put(SA.CONF, b'http://nd.example:4533|alice|secret')
        self.curl_site = site or NF.site()
        if synced:
            self.put('/mnt/mmc/.m1plus/sb-summary.bin', b'')
        self.opened = []
        for fn in ('albums_open_src', 'artists_open_src', 'songs_open_src', 'playlists_open_src',
                   'search_open_src', 'nd_server_open', 'nd_signin_open', 'nd_sync_now', 'nd_folders_open'):
            if fn in PSYMS:
                self.handlers[PSYMS[fn]] = fn
        for p in os.listdir(XX):
            if p.startswith(('ah_nav_', 'pod_nav_', 'pod_ic_', 'pod_sb_', 'pod_es_', 'nd_st_', 'wf_spin',
                             'fo_ic_', 'rm_dots', 'sg_')) and p.endswith('.png'):
                with Image.open(os.path.join(XX, p)) as im:
                    self.images.setdefault(p[:-4], (*im.size, im.convert('RGBA').tobytes()))

    def _hook(self, u, address, size, _):
        name = self.handlers.get(address, '')
        a0, a1, a2 = (u.reg_read(r) for r in (L.UC_MIPS_REG_A0, L.UC_MIPS_REG_A1, L.UC_MIPS_REG_A2))
        if name in ('albums_open_src', 'artists_open_src', 'songs_open_src', 'playlists_open_src',
                    'search_open_src', 'nd_server_open', 'nd_signin_open', 'nd_sync_now'):
            self.opened.append((name, a0, a1))
            u.reg_write(L.UC_MIPS_REG_V0, 0); u.reg_write(L.UC_MIPS_REG_PC, u.reg_read(L.UC_MIPS_REG_RA)); return
        if name == 'nd_folders_open' and not getattr(self, '_real_folders', False):
            self.opened.append((name, 0, 0))
            u.reg_write(L.UC_MIPS_REG_V0, 0); u.reg_write(L.UC_MIPS_REG_PC, u.reg_read(L.UC_MIPS_REG_RA)); return
        super()._hook(u, address, size, _)

    def open_root(self):
        self.calls = []
        assert self.call(PSYMS['nd_root_open'], count=BIG) == 0
        opened = list(self.calls)
        self.settle()
        return opened

    def open_folders(self):
        self.handlers.pop(PSYMS['nd_folders_open'], None)
        self.thread = None
        self.calls = []
        assert self.call(PSYMS['nd_folders_open'], count=BIG) == 0
        opened = list(self.calls)
        self.settle()
        return opened, self.thread


def root_tests(ctx):
    """LVGL Subsonic root: signed-out empty state & pills, configured 7 rows, Search, "..." card, Back."""
    expect = ctx.expect
    # 1. Signed-out empty state
    m = LVND(configured=False)
    calls = m.open_root()
    expect(('window_open', 'm1plus_lvgl') in calls, f'Subsonic root opens in LVGL ({calls})')
    # Empty state shows plug icon + text + 2 pills ("Add Server", "Downloaded")
    lit_mid = sum(m.px(x, y) & 0xff > 0x20 for x in range(80, 240, 4) for y in range(150, 380, 4))
    expect(lit_mid > 60, f'signed-out empty state draws icon, text and pills ({lit_mid})')
    expect(m.px(100, 325) & 0xffffff == 0xffffff and m.px(100, 373) & 0xffffff == 0x1e1c1c,
           f'Add Server is solid, Downloaded grey ({m.px(100, 325):#x}, {m.px(100, 373):#x})')
    # Tap Add Server pill (y ~ 260 - 166/2 + 130 = 307 -> pill[0] at y=307..343)
    m.opened.clear()
    m.tap_at(160, 325); m.settle()
    expect([x[0] for x in m.opened] == ['nd_signin_open'], f'Add Server pill opens Sign In ({m.opened})')
    # Tap Downloaded pill (pill[1] at y=355..391)
    m.opened.clear()
    m.tap_at(160, 373); m.settle()
    expect(len(m.opened) == 1 and m.opened[0][0] == 'songs_open_src' and m.opened[0][2] == 5,
           f'Downloaded pill opens server Downloaded ({m.opened})')
    # Tap "..." (NAV_VIEW_X = 214..258) -> card has Server Settings -> opens Sign In when signed out
    m.opened.clear()
    m.tap_at(236, 25); m.settle()
    m.tap_at(200, 78); m.settle()
    expect([x[0] for x in m.opened] == ['nd_signin_open'], f'card Server Settings opens Sign In when signed out ({m.opened})')
    m.destroy()

    # 2. Configured state: 7 rows, Search button, "..." card (Sync Now dimmed while syncing, then active)
    m = LVND(configured=True, wifi=4)
    m.thread = None
    m.open_root()
    sync_th = m.thread
    # First row (Albums): VIEW_Y(50) + plain_top(60) + under(22) + 26 = 158
    y0 = 50 + 60 + 22
    m.opened.clear()
    m.tap_at(140, y0 + 26); m.settle()
    expect([x[0] for x in m.opened] == ['albums_open_src'], f'row 0 opens server Albums ({m.opened})')
    m.opened.clear()
    m.tap_at(140, y0 + 4 * 52 + 26); m.settle()
    expect([x[0] for x in m.opened] == ['nd_folders_open'], f'row 4 opens Subsonic Folders ({m.opened})')
    # Search button at NAV_CF_X (168..212)
    m.opened.clear()
    m.tap_at(190, 25); m.settle()
    expect([x[0] for x in m.opened] == ['search_open_src'], f'Search button opens server Search ({m.opened})')
    # While initial auto-sync is in progress (SBA_ST_LOAD), Sync Now is dimmed and ignores taps
    m.opened.clear()
    m.tap_at(236, 25); m.settle()
    m.tap_at(200, 78); m.settle()
    expect(not m.opened and m.call(PSYMS['lvm_up'], count=100000) != 0, f'Sync Now is dimmed while syncing ({m.opened})')
    # Row 1 Server Settings still opens nd_server_open
    m.tap_at(200, 78 + 44); m.settle()
    expect([x[0] for x in m.opened] == ['nd_server_open'], f'card row 1 opens Server Settings ({m.opened})')
    # After sync completes, Sync Now becomes active
    if sync_th: SA.drain(m, sync_th)
    m.tick(40); m.settle()
    m.opened.clear()
    m.tap_at(236, 25); m.settle()
    m.tap_at(200, 78); m.settle()
    expect([x[0] for x in m.opened] == ['nd_sync_now'], f'card row 0 triggers Sync Now once idle ({m.opened})')
    # Back closes window
    calls = m.tap_at(30, 25)
    expect('navigator_back' in [c[0] for c in calls], f'Back closes Subsonic root ({calls})')
    m.destroy()


def flush(m, th=None):
    """Drain any pending sbapi worker threads and advance ticks past LS_GEN_MS."""
    for _ in range(4):
        if th:
            SA.drain(m, th); th = None
        m.thread = None
        m.tick(40); m.settle()
        if not m.thread:
            break
        th = m.thread


def folders_tests(ctx):
    """LVGL Subsonic Folders: root A-Z index load, enter artist & album directory, Back restores level, song tap & sheet."""
    expect = ctx.expect
    m = LVND(configured=True, wifi=4)
    calls, th = m.open_folders()
    expect(('window_open', 'm1plus_lvgl') in calls, f'Subsonic Folders opens in LVGL ({calls})')
    flush(m, th)
    # Root index loaded (has A-Z sections, first row is a directory under section heading)
    expect(m.call(PSYMS['lvf_is_dir'], a0=0, count=100000) == 1, 'root index loaded with directory rows')
    # Tap first directory row: VIEW_Y(50) + SG_TITLE_H(52) + SG_HDR_H(28) + 26 = 156
    m.thread = None
    m.tap_at(140, 50 + O['SG_TITLE_H'] + O['SG_HDR_H'] + 26); m.settle()
    flush(m, m.thread)
    # Inside artist directory: tap first album directory (no sections, plain_top=60 -> y = 50 + 60 + 26 = 136)
    expect(m.call(PSYMS['lvf_is_dir'], a0=0, count=100000) == 1, 'artist directory loaded album rows')
    m.thread = None
    m.tap_at(140, 50 + 60 + 26); m.settle()
    flush(m, m.thread)
    # Inside album directory: has song rows (lvf_is_dir(0) == 0) and Play/Shuffle pills
    expect(m.call(PSYMS['lvf_is_dir'], a0=0, count=100000) == 0, 'album directory loaded song rows')
    # Tap "..." on first song row (SG_TOP=104 -> y = 50 + 104 + 26 = 180, x = 290) -> opens LVGL sheet
    m.tap_at(290, 50 + O['SG_TOP'] + 26); m.settle()
    expect(m.call(PSYMS['lvm_up'], count=100000) != 0, 'tapping song "..." opens LVGL track sheet')
    m.tap_at(10, 100); m.settle()   # dismiss sheet
    # Back pops from album -> artist -> root without closing window
    m.calls = []
    m.tap_at(30, 25); m.settle()
    expect('navigator_back' not in [c[0] for c in m.calls] and m.call(PSYMS['lvf_is_dir'], a0=0, count=100000) == 1,
           'Back pops from album to artist level')
    m.calls = []
    m.tap_at(30, 25); m.settle()
    expect('navigator_back' not in [c[0] for c in m.calls] and m.call(PSYMS['lvf_is_dir'], a0=0, count=100000) == 1,
           'Back pops from artist to root level')
    calls = m.tap_at(30, 25)
    expect('navigator_back' in [c[0] for c in calls], f'Back at root closes Subsonic Folders ({calls})')
    m.destroy()

    # A song tap keeps the play mode; Play starts in order
    for what, x, y, at in (('a song', 140, 50 + O['SG_TOP'] + 26, 0),
                           ('Play', O['SG_PILL_X0'] + 60, 50 + O['SG_PILL_Y'] + O['SG_PILL_H'] // 2, 0)):
        m = LVND(configured=True, wifi=4)
        m.fs[L.SHUFFLED], m.mode = b'1\n', O['MODE_REPEAT_ONE']
        _, th = m.open_folders()
        flush(m, th)
        for row in (50 + O['SG_TITLE_H'] + O['SG_HDR_H'] + 26, 50 + 60 + 26):
            m.thread = None
            m.tap_at(140, row); m.settle()
            flush(m, m.thread)
        m.tap_at(x, y); m.settle(); m.tick(2)
        want = (O['MODE_ORDER'], b'0\n') if what == 'Play' else (O['MODE_REPEAT_ONE'], b'1\n')
        expect(m.played and m.played[1] == at and L.play_mode(m) == want, f'{what}: the play mode ({m.played}, {L.play_mode(m)})')

    class PendingFolder(LVND):
        def _hook(self, u, address, size, data):
            if address == PSYMS['nd_cover']:
                record = u.reg_read(L.UC_MIPS_REG_A1)
                self.folder_requests.append(record)
                # One pending directory, the rest have no artwork.
                u.reg_write(L.UC_MIPS_REG_V0, 0 if record == self.folder_requests[0] else 0xffffffff)
                u.reg_write(L.UC_MIPS_REG_PC, u.reg_read(L.UC_MIPS_REG_RA))
                return
            super()._hook(u, address, size, data)

    m = PendingFolder()
    m.folder_requests = []
    m.handlers[PSYMS['nd_cover']] = 'folder_cover'
    _, th = m.open_folders()
    flush(m, th)
    m.tick(40)
    expect(len(set(m.folder_requests)) > 1 and m.folder_requests.count(m.folder_requests[0]) > 1, 'one directory waits for artwork')
    expect(all(m.folder_requests.count(r) == 1 for r in set(m.folder_requests) if r != m.folder_requests[0]),
           'directories with no artwork are skipped on subsequent polls')
    m.destroy()


SECTIONS = [root_tests, folders_tests]
