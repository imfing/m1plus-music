"""The Navidrome / Subsonic entrypoints (docs/modules/subsonic.md).

Section `server` (patch/ndserver.c): nd_sync_now (configured / Wi-Fi guard / sba_sync trigger) and
entry-point forwarding (nd_server_open -> lvndsrv_open, nd_signin_open -> lvndlogin_open).

Section `root` (patch/ndroot.c): nd_synced_line formatting, nd_root_open delegation to lvnd_root_open,
the built asset, and the strings in 13 languages."""
import os
from harness import *   # noqa: F401,F403  (test/patch.py initialises the harness before loading a module)
import pod_pages, pod_i18n, pod_nd

SB = sibling('sbapi')   # noqa: F821  (sibling: the harness helper of the pod tests)
RAW = os.path.join('rootfs', 'release', 'assets', 'default', 'raw')


def toasts_undo(m): return [undo(c[1]) for c in m.calls if c[0] == 'toast']
def confirms(m): return [undo(c[1]) for c in m.calls if c[0] == 'confirm']


def _delegate_check(ctx, entry, target, label):
    expect = ctx.expect
    for rc in (0, -1):
        m = SB.machine()
        seen = []
        orig = m._hook
        at = PSYMS[target]
        m.handlers[at] = f'{target}_trap'

        def hook(u, address, size, d, _orig=orig, _at=at, _rc=rc, _seen=seen):
            if address != _at: return _orig(u, address, size, d)
            _seen.append(1)
            u.reg_write(UC_MIPS_REG_V0, _rc & 0xffffffff)
            u.reg_write(UC_MIPS_REG_PC, u.reg_read(UC_MIPS_REG_RA))

        m._hook = hook
        m.calls = []
        got = m.call(PSYMS[entry], count=2000000) & 0xffffffff
        expect(seen == [1] and got == (rc & 0xffffffff) and not [c for c in m.calls if c[0] == 'window_open'],
               f'{label} delegates to {target} (rc={rc}, got={got:#x}, seen={seen})')


def server(ctx):
    """nd_sync_now and nd_server_open / nd_signin_open LVGL forwarding."""
    expect = ctx.expect
    # nd_sync_now: configured + Wi-Fi queues sync without asking
    m = SB.machine(conf=True)
    site = SB.Site(); m.curl_site = site
    m.thread = None; m.calls = []
    m.call(PSYMS['nd_sync_now'], count=200000000)
    expect(not confirms(m) and m.thread is not None and not toasts_undo(m), 'nd_sync_now queues the sync without asking')
    SB.drain(m, m.thread)
    expect(site.views()[0] == 'getAlbumList2' and 'ping' not in site.views()[:1], 'the request is the sync (getAlbumList2 ...)')
    st, _ = SB.state(m, SB.K['SYNC'])
    expect(st in (SB.ST['OK'], SB.ST['FAIL']), 'the sync ran to a result')

    # nd_sync_now without server: toast, no thread
    m = SB.machine(conf=False)
    m.thread = None; m.calls = []
    m.call(PSYMS['nd_sync_now'], count=20000000)
    expect(toasts_undo(m) == ['Add a server first'] and not confirms(m) and m.thread is None, 'no server: toast, no request')

    # nd_sync_now without Wi-Fi: Wi-Fi toast, no thread
    m = SB.machine(conf=True); m.wifi = 0
    m.thread = None; m.calls = []
    m.call(PSYMS['nd_sync_now'], count=20000000)
    expect(toasts_undo(m) == ['Connect to Wi-Fi first'] and not confirms(m) and m.thread is None, 'no Wi-Fi: Wi-Fi toast, nothing queued')

    # nd_server_open -> lvndsrv_open, nd_signin_open -> lvndlogin_open
    _delegate_check(ctx, 'nd_server_open', 'lvndsrv_open', 'nd_server_open')
    _delegate_check(ctx, 'nd_signin_open', 'lvndlogin_open', 'nd_signin_open')


ROOT_NAMES = ('btn_return', 'btn_backtoplayer', 'btn_more', 'btn_search', 'nd_list', 'nd_status', 'nd_st_icon', 'nd_st_spin', 'nd_foot', 'pod_scrollview', 'label_title', 'img_nb_fade', 'vs_scrim', 'vs_card', 'vs_hair', 'nd_es_big', 'nd_es_icon', 'nd_es_title', 'nd_es_text', 'nd_es_pill', 'nd_es_dl') + tuple(f'pod_row{i}' for i in range(7)) + tuple(f'vs_item{i}' for i in range(8)) + tuple(f'vs_label{i}' for i in range(8)) + tuple(f'vs_sub{i}' for i in range(4)) + tuple(f'vs_tick{i}' for i in range(6)) + tuple(f'vs_glyph{i}' for i in range(4, 8))
ROOT_KEYS = ('Downloading 1 song', 'Downloading %d songs', '1 download waiting', '%d downloads waiting', 'Subsonic', 'Albums', 'Artists', 'Songs', 'Playlists', 'Genres', 'Folders', 'Favorites', 'Downloaded', 'Recently Added', 'Recently Played', 'Most Played', 'Random Albums', '%d Album', '%d Albums', 'No genres', 'Not Connected', 'Syncing…', 'Updating library… %d/%d', 'Loading covers… %d/%d', 'Loading artist images… %d/%d', 'Synced %s', 'Synced just now', 'Not synced yet', '%d song', '%d songs', 'Sync Now', 'Server Settings',
             'Navidrome, Gonic, Airsonic and other Subsonic servers', 'Add Server', 'Just now', '%dm ago', '%dh ago', '%dd ago')


def root_asset(ctx):
    expect = ctx.expect
    P = pod_pages
    pg = P.NDROOT_PAGE
    expect(P.PAGES[P.NDROOT_PAGE_INDEX] is pg and pg.key == 'm1plus_ndroot' and pg.name == 'm1plus_ndroot_page' and pg.title == 'Subsonic' and pg.kind == 'ndroot' and pg.rows == [],
           'the root page is in the page table, m1plus_ndroot, titled Navidrome, no rows for the Settings binder')
    col, end = pod_nd.column()
    expect(bool(col) and end <= 400 + 120, f'the column the layouter stacks: {[(n, y) for n, y, _ in col]}')


def root_synced_line(ctx):
    """nd_synced_line (shared with patch/lvnd.c and patch/lvndsrv.c): Not synced yet, Synced just now, Synced 5m ago, Synced 3h ago."""
    expect = ctx.expect

    def read_line(m):
        buf = m.alloc(128)
        m.call(PSYMS['nd_synced_line'], a0=buf, a1=128, count=20000000)
        return undo(m.read_cstr(buf))

    m = SB.machine(); m.wall = 1800000000
    expect(read_line(m) == 'Not synced yet', f'no sync.txt: Not synced yet ({read_line(m)!r})')
    m.put(SB.ND + '/sync.txt', b'1799999980 2431 0')
    expect(read_line(m) == 'Synced just now', f'20 s ago: Synced just now ({read_line(m)!r})')
    m.put(SB.ND + '/sync.txt', b'1799999700 2431 0')
    expect(read_line(m) == 'Synced 5m ago', f'5 m ago: Synced 5m ago ({read_line(m)!r})')
    m.wall = 1799999700 + 3 * 3600
    expect(read_line(m) == 'Synced 3h ago', f'3 h ago: Synced 3h ago ({read_line(m)!r})')
    m.wall = 1799999600
    expect(read_line(m) == 'Synced just now', f'clock set back: Synced just now ({read_line(m)!r})')


def root_open(ctx):
    """nd_root_open delegates directly to lvnd_root_open and returns its result without opening any AWTK window."""
    expect = ctx.expect
    _delegate_check(ctx, 'nd_root_open', 'lvnd_root_open', 'nd_root_open')
    src = open(os.path.join(ROOT, 'patch', 'm1plus.c'), encoding='utf-8').read()   # noqa: F821
    expect('row->action == ACT_SUBSONIC)\n        nd_root_open();' in src and 'open_page(POD_SUBSONIC_PAGE' not in src, 'the menu row Subsonic opens nd_root_open (ACT_SUBSONIC keeps its id)')


def root_strings(ctx):
    expect = ctx.expect
    for loc in pod_i18n.LOCALES:
        t = pod_i18n.table_for(loc)
        expect(all(pod_i18n.TEXT[k][t] for k in ROOT_KEYS), f'{loc}: every key of the root page has a text')
    expect(all(pod_i18n.TEXT['Subsonic'][pod_i18n.table_for(loc)] == 'Subsonic' for loc in pod_i18n.LOCALES), '"Subsonic" is not translated')
    expect(all('Navidrome' in pod_i18n.TEXT['Navidrome, Gonic, Airsonic and other Subsonic servers'][pod_i18n.table_for(loc)] for loc in pod_i18n.LOCALES), 'the product name stays in the sentence')
    expect(all('%s' in pod_i18n.TEXT['Synced %s'][pod_i18n.table_for(loc)] for loc in pod_i18n.LOCALES), 'the sync line\'s key has its %s in every language')
    expect(all(k not in pod_i18n.TEXT for k in ('Connected', 'Offline', 'Synced %d songs')), 'the words the glyphs replaced are gone')
    src = open(os.path.join(ROOT, 'patch', 'ndroot.c'), encoding='utf-8').read()   # noqa: F821
    used = set(__import__('re').findall(r'TR\("((?:[^"\\]|\\.)*)"\)', src))
    expect(used == {'Not synced yet', 'Synced %s', 'Synced just now'}, f'ndroot.c TR() keys are the sync-age strings ({sorted(used)})')


def root(ctx):
    for f in (root_asset, root_synced_line, root_open, root_strings): f(ctx)


SECTIONS = [server, root]
