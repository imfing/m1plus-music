"""LVGL Subsonic Root, Genres & Folders (patch/lvnd.c): signed out, the tiles, status line and "..." card, the album
shelves (cached data, offline, no request loop), the genre list, Folders level stack (root A-Z index & rail, directory
enter & Back with saved offset, song tap & Play/Shuffle pills into LVGL Now Playing, "..." song sheet, live refresh)."""
import os
from PIL import Image
import struct
from harness import *   # noqa: F401,F403

L = sibling('lvgl')
ND = sibling('ndflow')
NF = sibling('ndfolders')
SA, SS = ND.SA, ND.SS
WIN, BIG = L.WIN, 200000000
REC_PATH_OFF, REC_TITLE_OFF = 0x0c, 0x10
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
                   'search_open_src', 'nd_server_open', 'nd_signin_open', 'nd_sync_now', 'lvnd_folders_open'):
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
        if name == 'lvnd_folders_open' and not getattr(self, '_real_folders', False):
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
        self.handlers.pop(PSYMS['lvnd_folders_open'], None)
        self.thread = None
        self.calls = []
        assert self.call(PSYMS['lvnd_folders_open'], count=BIG) == 0
        opened = list(self.calls)
        self.settle()
        return opened, self.thread


# lvc_item.kind and .tail (patch/lvpage.h)
NOTE, GAP, PILL, CUSTOM = 2, 3, 7, 12
STATUS, SHELF, TILES, HERO = 10, 11, 12, 13
SONGS, ARTIST = 15, 16
TILE_NAMES = ['Albums', 'Artists', 'Songs', 'Playlists', 'Genres', 'Folders', 'Favorites', 'Downloads']
HEADS = ['Recently Added', 'Recently Played', 'Most Played']
SBA_AL = 64 + 192 + 192 + 64 + 64 + 16 + 4   # sba_album_t


def album(i, name=None, created=None):
    return {'id': f'al-{i:02d}', 'name': name or f'Album {i:02d}', 'artist': f'Artist {i % 7}', 'artistId': f'ar-{i % 7}', 'coverArt': f'cv-{i:02d}',
            'songCount': 10, 'duration': 2400, 'year': 2000 + i % 20, 'created': created or f'2026-01-{1 + i % 28:02d}T00:00:00Z'}


def library_site(albums, **routes):
    base = dict(getAlbumList2={'body': SA.ok_json(albumList2={'album': albums})}, getArtists={'body': SA.ok_json(artists={'index': []})},
                getPlaylists={'body': SA.ok_json(playlists={})}, getStarred2={'body': SA.ok_json(starred2={})}, getCoverArt={'body': SA.JPEG})
    base.update(routes)
    site = SA.Site(**base)
    site.default = {'rc': 6}
    return site


def pack_album(a):
    f = lambda v, n: v.encode()[:n - 1].ljust(n, b'\0')
    return (f(a['id'], 64) + f(a['name'], 192) + f(a['artist'], 192) + f(a['artistId'], 64) + f(a['coverArt'], 64)
            + struct.pack('<4I4B', a['year'], a['songCount'], a['duration'], 0, 0, 0, 0, 0))


def text(m, p): return undo(m.read_cstr(p)) if p else ''


def word(m, a): return struct.unpack('<I', bytes(m.u.mem_read(a, 4)))[0]


def items(m):
    """The root page's rows as the card view asks for them."""
    out, it = [], m.alloc(96)
    for i in range(24):
        m.u.mem_write(it, bytes(96))
        m.call(PSYMS['lvr_item'], a0=i, a1=it, count=BIG)
        kind, tail = bytes(m.u.mem_read(it, 2))
        if not any(bytes(m.u.mem_read(it, 52))):
            break
        r = {'i': i, 'kind': kind, 'tail': tail if kind == CUSTOM else 0, 'title': text(m, word(m, it + 4)), 'extra': word(m, it + 48)}
        if r['tail'] == SHELF:
            d = r['extra']
            r['head'], r['n'], r['no_all'] = text(m, word(m, d + 4)), word(m, d + 8), m.u.mem_read(d + 12, 1)[0]
            r['cells'] = [text(m, word(m, d + 24 + 16 * k + 4)) for k in range(r['n'])]
        if r['tail'] == TILES:
            tile, n = word(m, r['extra']), word(m, r['extra'] + 4)
            r['names'] = [text(m, word(m, tile + 16 * k + 4)) for k in range(n)]
        out.append(r)
    return out


def shelves(m): return [r for r in items(m) if r['tail'] == SHELF]


def box(m, row, sub):
    out = m.alloc(64)
    if not m.call(PSYMS['lvc_cell_box'], a0=row << 12 | sub, a1=out, count=BIG):
        return None
    x, y, side = struct.unpack('<3i', bytes(m.u.mem_read(out, 12)))
    return x + side // 2, y + side // 2


def tile_at(m, k):
    """The middle of tile k's name: the tiles' card is the first surface of a tile's height in their right column."""
    run = 0
    for y in range(50, 450):
        run = run + 1 if m.px(150, y) != m.px(3, y) else 0
        if run == 50:
            return 83 + 153 * (k % 2), y - 49 + 27 + 60 * (k // 2)
    return None


def server_lists(m, recent=(), frequent=()):
    """The data layer's album lists answered by the test; every ask is noted in m.list_asks."""
    m.list_asks, m.list_full = [], getattr(m, 'list_full', False)
    lists, base = [list(recent), list(frequent)], m._hook
    at = {PSYMS[n]: n for n in ('sba_album_list', 'sba_fetch_album_list')}

    def hook(u, address, size, user):
        name = at.get(address)
        if not name:
            return base(u, address, size, user)
        a0, a1 = u.reg_read(L.UC_MIPS_REG_A0), u.reg_read(L.UC_MIPS_REG_A1)
        rv = 0
        if name == 'sba_fetch_album_list':
            m.list_asks.append(a0)
            rv = SA.R['QFULL'] if m.list_full else 0
        else:
            rows = lists[a0]
            v = m.malloc(SBA_AL * len(rows)) if rows else 0
            for k, r in enumerate(rows):
                u.mem_write(v + k * SBA_AL, pack_album(r))
            u.mem_write(a1, struct.pack('<2I', len(rows), v))
            rv = len(rows)
        u.reg_write(L.UC_MIPS_REG_V0, rv)
        u.reg_write(L.UC_MIPS_REG_PC, u.reg_read(L.UC_MIPS_REG_RA))

    m._hook = hook
    for a, n in at.items():
        m.handlers[a] = n


def library(albums, recent=(), frequent=(), wifi=4, light=False, make=None, before=None, **kw):
    """A synced library's root page."""
    m = (make or LVND)(site=library_site(albums), wifi=4, **kw)
    if light:
        m.fs['/mnt/data/m1plus/appearance-background'] = b'2\n'
    server_lists(m, recent, frequent)
    r, th = SA.ask(m, 'sba_sync')
    assert r == 0 and th, 'sync queued'
    SA.drain(m, th)
    m.wifi, m.thread = wifi, None
    if before:
        before(m)   # (pictures registered before the page draws)
    m.open_root()
    flush(m, m.thread)
    return m


def root_tests(ctx):
    """LVGL Subsonic root: signed out, the eight tiles, the "..." card, Search, Back."""
    expect = ctx.expect
    # 1. Signed out: hero, Add Server and Downloads
    m = LVND(configured=False)
    server_lists(m)
    calls = m.open_root()
    expect(('window_open', 'm1plus_lvgl') in calls, f'Subsonic root opens in LVGL ({calls})')
    rows = items(m)
    expect([r['tail'] for r in rows if r['kind'] == CUSTOM] == [HERO] and [r['title'] for r in rows if r['kind'] == PILL] == ['Add Server', 'Downloads'],
           f'signed out: a hero and two pills ({rows})')
    expect(not m.list_asks, f'signed out asks for no list ({m.list_asks})')
    ys = [y for y in range(60, 450) if m.px(60, y) & 0xffffff not in (0, m.px(5, y) & 0xffffff)]
    runs = [y for i, y in enumerate(ys) if not i or y - ys[i - 1] > 4]
    expect(len(runs) >= 2, f'two pills are drawn ({runs})')
    for at, want in ((runs[-2] + 10, ['nd_signin_open']), (runs[-1] + 10, ['songs_open_src'])):
        m.opened.clear()
        m.tap_at(160, at); m.settle()
        expect([x[0] for x in m.opened] == want, f'the pill at y={at} opens {want} ({m.opened})')
    m.opened.clear()
    m.tap_at(236, 25); m.settle()
    m.tap_at(200, 78); m.settle()
    expect([x[0] for x in m.opened] == ['nd_signin_open'], f'card Server Settings opens Sign In when signed out ({m.opened})')
    m.destroy()

    # 2. Signed in: tiles in order, each opens its page
    m = LVND(configured=True, wifi=4, site=library_site([album(0)]))
    server_lists(m)
    m.thread = None
    m.open_root()
    sync_th = m.thread
    rows = items(m)
    tiles = [r for r in rows if r['tail'] == TILES]
    expect(len(tiles) == 1 and tiles[0]['names'] == TILE_NAMES, f'eight tiles ({rows})')
    expect(rows[0]['tail'] == STATUS and rows[0]['title'].startswith('Syncing'), f'the first sync shows in the status line ({rows[0]})')
    # Search button at NAV_CF_X (168..212)
    m.opened.clear()
    m.tap_at(190, 25); m.settle()
    expect([x[0] for x in m.opened] == ['search_open_src'], f'Search button opens server Search ({m.opened})')
    # While the first sync runs, Sync Now is dimmed and ignores taps
    m.opened.clear()
    m.tap_at(236, 25); m.settle()
    m.tap_at(200, 78); m.settle()
    expect(not m.opened and m.call(PSYMS['lvm_up'], count=100000) != 0, f'Sync Now is dimmed while syncing ({m.opened})')
    m.tap_at(200, 78 + 44); m.settle()
    expect([x[0] for x in m.opened] == ['nd_server_open'], f'card row 1 opens Server Settings ({m.opened})')
    if sync_th: SA.drain(m, sync_th)
    flush(m, m.thread)
    m.tick(80); m.settle()
    expect(not [r for r in items(m) if r['tail'] == STATUS], f'connected and idle: no status line ({items(m)})')
    m.opened.clear()
    m.tap_at(236, 25); m.settle()
    m.tap_at(200, 78); m.settle()
    expect([x[0] for x in m.opened] == ['nd_sync_now'], f'card row 0 triggers Sync Now once idle ({m.opened})')
    wants = ['albums_open_src', 'artists_open_src', 'songs_open_src', 'playlists_open_src', 'lvnd_folders_open', 'lvnd_folders_open', 'songs_open_src', 'songs_open_src']
    m.handlers[PSYMS['lvnd_genres_open']] = 'lvnd_folders_open'   # (noted as the Folders tile is)
    for k, want in enumerate(wants):
        at = tile_at(m, k)
        expect(at is not None, f'tile {k} is on the screen')
        m.opened.clear()
        m.tap_at(*at); m.settle()
        expect([x[0] for x in m.opened] == [want], f'tile {TILE_NAMES[k]} opens {want} ({m.opened})')
    del m.handlers[PSYMS['lvnd_genres_open']]
    calls = m.tap_at(30, 25)
    expect('navigator_back' in [c[0] for c in calls], f'Back closes Subsonic root ({calls})')
    m.destroy()


def shelf_tests(ctx):
    """The album shelves: cached data, order, offline, the lists asked sparingly, a tap opens the album."""
    expect = ctx.expect
    albums = [album(i) for i in range(30)]
    albums[7]['created'], albums[3]['created'] = '2026-05-02T00:00:00Z', '2026-05-01T00:00:00Z'
    long_id = 'x' * 60
    recent, frequent = [dict(album(40, 'Heard Lately'), id=long_id)], [album(41, 'Heard Often')]
    for light in (False, True):
        m = library(albums, recent, frequent, light=light)
        got = shelves(m)
        expect([r['head'] for r in got] == HEADS and all(r['no_all'] for r in got), f'light={light}: three shelves, no heading to tap ({got})')
        added, played, most = got
        expect(added['n'] == 15 and added['cells'][:2] == ['Album 07', 'Album 03'], f'newest first ({added["cells"][:4]})')
        expect(played['cells'] == ['Heard Lately'] and most['cells'] == ['Heard Often'], 'the server lists')
        bg = m.px(3, 200) & 0xffffff
        expect((bg > 0x808080) == light, f'light={light}: the ground follows the theme ({bg:#x})')
        if not light:
            r, th = SA.ask(m, 'sba_fetch_genres')
            SA.drain(m, th)
            opened = []
            keep = m._hook

            def watch(u, address, size, user):
                if m.handlers.get(address) == 'open': opened.append(m.read_cstr(u.reg_read(L.UC_MIPS_REG_A0)).rsplit('/', 1)[-1])
                return keep(u, address, size, user)
            m._hook = watch; m.tick(100); m.settle(); m._hook = keep
            expect('sync.txt' in opened and 'albums.idx' not in opened, f'another request\'s end does not read the whole library again ({sorted(set(opened))})')
            g = SA.call(m, 'sba_gen')
            r, th = SA.ask(m, 'sba_sync')
            SA.drain(m, th)
            m.thread = None
            m.tick(300); m.settle()
            expect(SA.call(m, 'sba_gen') != g, 'a sync moved the generation')
            expect(m.list_asks == [0, 1], f'each list is asked for once ({m.list_asks})')
            m.tick(600); m.settle()
            expect(m.list_asks == [0, 1], f'no request in a loop ({m.list_asks})')
        m.destroy()

    # a tap on a cover opens its album with the whole id
    m = library(albums, recent, frequent)
    seen = []
    m.handlers[PSYMS['album_open_src']] = 'al_open'
    base = m._hook

    def hook(u, address, size, user):
        if address == PSYMS['album_open_src']:
            rec = u.reg_read(L.UC_MIPS_REG_A2)
            seen.append(text(m, word(m, rec + REC_PATH_OFF)))
            u.reg_write(L.UC_MIPS_REG_V0, 0); u.reg_write(L.UC_MIPS_REG_PC, u.reg_read(L.UC_MIPS_REG_RA)); return
        base(u, address, size, user)

    m._hook = hook
    row = shelves(m)[1]['i']
    m.call(PSYMS['lvc_scroll_to'], a0=200, count=BIG); m.settle()
    at = box(m, row, 0)
    expect(at is not None, 'the Recently Played cover is on the screen')
    if at:
        m.tap_at(*at); m.settle()
        expect(seen == ['nd://' + long_id], f'the album page gets the whole id ({seen})')
    m.destroy()

    # offline: what is on the card, nothing asked
    m = library(albums, wifi=-1)
    rows = items(m)
    expect([r['head'] for r in shelves(m)] == ['Recently Added'] and not m.list_asks, f'offline ({rows}, {m.list_asks})')
    expect(rows[0]['tail'] == STATUS and rows[0]['title'] == 'Not Connected', f'and it says so ({rows[0]})')
    expect(rows[-1]['kind'] == NOTE and rows[-1]['title'] == '300 songs', f'the song count ends the page ({rows[-1]})')
    m.wifi = 4
    m.tick(200); m.settle()
    expect(m.list_asks == [0, 1], f'the Wi-Fi back: the lists are asked for once ({m.list_asks})')
    m.destroy()

    # the queue is full as the page opens: asked for again until they have a place
    m = library(albums, before=lambda m: setattr(m, 'list_full', True))
    m.tick(200); m.settle(); n = len(m.list_asks)
    m.list_full = False; m.tick(200); m.settle(); got = len(m.list_asks)
    m.tick(600); m.settle()
    expect(n > 2 and got == n + 2 == len(m.list_asks), f'a full queue: asked for again, then no more ({n}, {got}, {len(m.list_asks)})')
    m.destroy()


GENRE = 192 + 8


def genres_tests(ctx):
    """Genres: A to Z with album counts; one opens the Albums page with that genre."""
    expect = ctx.expect
    names = ['rock', 'Ambient', 'Jazz']
    for light in (False, True):
        m = LVND(configured=True, wifi=4)
        if light:
            m.fs['/mnt/data/m1plus/appearance-background'] = b'2\n'
        fetched, opened, base = [], [], m._hook

        def hook(u, address, size, user, base=base):
            if address == PSYMS['sba_genres']:
                out = u.reg_read(L.UC_MIPS_REG_A0)
                v = m.malloc(GENRE * len(names))
                for k, n in enumerate(names):
                    u.mem_write(v + k * GENRE, n.encode().ljust(192, b'\0') + struct.pack('<2I', 9, k + 1))
                u.mem_write(out, struct.pack('<2I', len(names), v))
            elif address == PSYMS['sba_free_genres']:
                pass
            elif address == PSYMS['sba_fetch_genres']:
                fetched.append(1)
            elif address == PSYMS['albums_open_src']:
                rec = u.reg_read(L.UC_MIPS_REG_A1)
                opened.append((word(m, rec), text(m, word(m, rec + REC_TITLE_OFF))))
            else:
                return base(u, address, size, user)
            u.reg_write(L.UC_MIPS_REG_V0, 0); u.reg_write(L.UC_MIPS_REG_PC, u.reg_read(L.UC_MIPS_REG_RA))

        m._hook = hook
        for fn in ('sba_genres', 'sba_free_genres', 'sba_fetch_genres', 'albums_open_src'):
            m.handlers[PSYMS[fn]] = fn
        assert m.call(PSYMS['lvnd_genres_open'], count=BIG) == 0
        m.tick(100); m.settle()
        expect(len(fetched) == 1, f'the genres are asked for once ({len(fetched)})')
        expect(m.call(PSYMS['lvl_off'], count=BIG) == O['SG_TITLE_H'], 'Genres opens folded')
        expect((m.px(3, 200) & 0xffffff > 0x808080) == light, f'light={light}: theme')
        m.tap_at(150, 50 + 30); m.settle()
        expect([o[1] for o in opened] == ['Ambient'], f'A to Z, and a row opens its genre ({opened})')
        m.destroy()

    # the queue is full as the page opens
    m = LVND(configured=True, wifi=4)
    full, asks, states, base = [True], [], [], m._hook

    def hook(u, address, size, user):
        if address == PSYMS['ls_empty_key']: states.append(u.reg_read(L.UC_MIPS_REG_A0))
        if address != PSYMS['sba_fetch_genres'] or not full[0]:
            asks.extend([1] * (address == PSYMS['sba_fetch_genres']))
            return base(u, address, size, user) if address not in quiet else None
        asks.append(0)
        u.reg_write(L.UC_MIPS_REG_V0, SA.R['QFULL']); u.reg_write(L.UC_MIPS_REG_PC, u.reg_read(L.UC_MIPS_REG_RA))

    quiet = {PSYMS[fn] for fn in ('ls_empty_key', 'sba_fetch_genres')}
    m._hook = hook
    for a in quiet: m.handlers[a] = 'watched'
    assert m.call(PSYMS['lvnd_genres_open'], count=BIG) == 0
    m.tick(100); m.settle()
    waiting, n = states[-1], len(asks)
    full[0], m.thread = False, None
    m.tick(100); m.settle(); th = m.thread; m.tick(200); m.settle()
    expect(waiting == 1 and n > 1 and not any(asks[:n]) and asks[n:] == [1] and th is not None, f'a full queue: loading, and asked for again until it has a place ({waiting}, {asks})')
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
    # Root index loaded (has A-Z sections, folded at SG_TITLE_H, first row is a directory under section heading)
    expect(m.call(PSYMS['lvl_off'], count=100000) == O['SG_TITLE_H'], 'Subsonic Folders opens folded')
    expect(m.call(PSYMS['lvf_is_dir'], a0=0, count=100000) == 1, 'root index loaded with directory rows')
    # Tap first directory row: VIEW_Y(50) + SG_HDR_H(28) + 26 = 104 (folded by SG_TITLE_H)
    m.thread = None
    m.tap_at(140, 50 + O['SG_HDR_H'] + 26); m.settle()
    flush(m, m.thread)
    # Inside artist directory: tap first album directory (no sections, plain_top=60, folded=52 -> y = 50 + 8 + 26 = 84)
    expect(m.call(PSYMS['lvf_is_dir'], a0=0, count=100000) == 1, 'artist directory loaded album rows')
    m.thread = None
    m.tap_at(140, 50 + (60 - O['SG_TITLE_H']) + 26); m.settle()
    flush(m, m.thread)
    # Inside album directory: has song rows (lvf_is_dir(0) == 0) and Play/Shuffle pills
    expect(m.call(PSYMS['lvf_is_dir'], a0=0, count=100000) == 0, 'album directory loaded song rows')
    # Tap "..." on first song row (SG_TOP + FOLD_GAP(10) - SG_TITLE_H -> y = 50 + 62 + 26 = 138, x = 290)
    m.tap_at(290, 50 + O['SG_TOP'] + 10 - O['SG_TITLE_H'] + 26); m.settle()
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
    for what, x, y, at in (('a song', 140, 50 + O['SG_TOP'] + 10 - O['SG_TITLE_H'] + 26, 0),
                           ('Play', O['SG_PILL_X0'] + 60, 50 + O['SG_PILL_Y'] + 10 - O['SG_TITLE_H'] + O['SG_PILL_H'] // 2, 0)):
        m = LVND(configured=True, wifi=4)
        m.fs[L.SHUFFLED], m.mode = b'1\n', O['MODE_REPEAT_ONE']
        _, th = m.open_folders()
        flush(m, th)
        for row in (50 + O['SG_HDR_H'] + 26, 50 + (60 - O['SG_TITLE_H']) + 26):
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


ART = 'ar-1'


def artist_site(albums, songs, bio='Aria is a duo.', **routes):
    return library_site(albums, getArtists={'body': SA.ok_json(artists={'index': [{'name': 'A', 'artist': [{'id': ART, 'name': 'Aria', 'albumCount': len(albums), 'coverArt': 'cv-ar'}]}]})},
                        getArtist={'body': SA.ok_json(artist={'id': ART, 'name': 'Aria', 'album': albums})},
                        getTopSongs={'body': SA.ok_json(topSongs={'song': [{'id': f't{i}', 'title': f'Top {i}', 'artist': 'Aria', 'albumId': 'al-00', 'album': 'Album 00', 'suffix': 'flac', 'duration': 200} for i in range(songs)]})},
                        getArtistInfo2={'body': SA.ok_json(artistInfo2={'biography': bio})},
                        star={'body': SA.ok_json()}, getSimilarSongs2={'body': SA.ok_json(similarSongs2={})}, **routes)


def artist_rows(m):
    """The artist page's rows as the card view asks for them."""
    out, it = [], m.alloc(96)
    for i in range(6):
        m.u.mem_write(it, bytes(96))
        m.call(PSYMS['lvar_item'], a0=i, a1=it, count=BIG)
        kind, tail = bytes(m.u.mem_read(it, 2))
        if not any(bytes(m.u.mem_read(it, 52))):
            break
        d = word(m, it + 48)
        if kind == CUSTOM and tail == SHELF:
            out.append(('shelf', text(m, word(m, d + 4)), [text(m, word(m, d + 24 + 16 * k + 4)) for k in range(word(m, d + 8))], m.u.mem_read(d + 12, 1)[0]))
        elif kind == CUSTOM and tail == SONGS:
            out.append(('songs', text(m, word(m, d)), [text(m, word(m, d + 16 + 16 * k + 4)) for k in range(word(m, d + 4))]))
        elif kind == NOTE:
            out.append(('note', text(m, word(m, it + 4))))
        else:
            out.append(('head',) if tail == ARTIST else ('wait',))
    return out


def artist_tests(ctx):
    """A Subsonic artist has the service artist page (patch/lvtdartist.c): top songs, albums by year, Info, the card."""
    expect = ctx.expect
    albums = [dict(album(i), artist='Aria', artistId=ART, year=2000 + (i * 3) % 7) for i in range(7)]
    newest = [a['name'] for a in sorted(albums, key=lambda a: -a['year'])]
    PILLS = 50 + O['AL_HEAD_PILL_Y'] + O['SG_PILL_H'] // 2
    SONGS_Y = 50 + O['AL_HEAD_END']
    HEAD_H, ROW = 28 - O['LIST_ART_Y'], O['LIST_ROW_H']

    def up(site, wifi=4, light=False):
        m = LVND(configured=True, site=site)
        if light:
            m.fs['/mnt/data/m1plus/appearance-background'] = b'2\n'
        _, th = SA.ask(m, 'sba_sync')
        SA.drain(m, th)
        m.wifi = wifi
        for fn in ('albums_open_src', 'artists_open_src'):
            m.handlers.pop(PSYMS[fn], None)
        m.wins, m.thread = [L.WIN], None
        assert m.call(PSYMS['artists_open_src'], a0=PSYMS['lib_nd'], count=BIG) == 0
        flush(m, m.thread)
        return m

    def tap(m, x, y):
        m.windows['m1plus_lvgl'] = 0x24310000 + 0x10000 * len(m.wins)
        m.thread = None
        calls = [c[0] for c in m.tap_at(x, y)]
        for _ in range(20):
            m.tick(); calls += [c[0] for c in m.calls]
        if 'window_open' in calls:
            m.wins.append(m.windows['m1plus_lvgl'])
        elif 'navigator_back' in calls:
            bound = m.bound[(m.wins.pop(), O['EVT_DESTROY'])]
            m.call(bound[0], a0=bound[1], a1=0, count=BIG)
        m.top_main = m.wins[-1]
        flush(m, m.thread)
        m.us += 600_000; m.tick(30); m.settle()   # (the page's way in or out is over)
        return calls

    def open_artist(site, **kw):
        m = up(site, **kw)
        calls = tap(m, 150, 50 + 30)
        expect('window_open' in calls, f'the Artists list opens the artist ({[c for c in calls if 'window' in c or 'navig' in c]}, {len(m.wins)})')
        return m

    site = artist_site(albums, 3)
    m = open_artist(site)
    rows = artist_rows(m)
    expect([r[0] for r in rows] == ['head', 'songs', 'shelf'], f'the artist page: head, top songs, albums ({rows})')
    expect(rows[1][1:] == ('Top Tracks', ['Top 0', 'Top 1', 'Top 2']) and rows[2][1] == 'Albums' and rows[2][2] == newest[:5] and rows[2][3] == 0,
           f'the top songs and the newest five albums, the heading opens all seven ({rows})')
    m.played = None
    tap(m, 150, SONGS_Y + HEAD_H + ROW + 32)   # (the player comes up over the page)
    expect(m.played and m.played[1] == 1 and len(m.played[0]) == 3, f'a song plays the top songs from there on ({m.played and (m.played[1], len(m.played[0]))})')
    m.destroy()
    m = open_artist(site)
    calls = tap(m, 100, SONGS_Y + 12)
    expect('window_open' in calls and len(m.wins) == 3, f'Top Tracks opens the whole list ({[c for c in calls if 'window' in c or 'navig' in c]}, {len(m.wins)})')
    m.played = None
    tap(m, 150, 50 + O['SG_TOP'] + 10 - O['SG_TITLE_H'] + 26)
    expect(m.played and len(m.played[0]) == 3, f'and a play there queues them all ({m.played and (m.played[1], len(m.played[0]))})')
    m.destroy()
    m = open_artist(site)
    calls = tap(m, 240, PILLS)
    expect('window_open' in calls and 'getArtistInfo2' in site.views(), f'Info asks for the biography ({'window_open' in calls}, {len(m.wins)}, {site.views()[-3:]})')
    state = bytes(m.u.mem_read(PSYMS['lvti'], 0x800))
    it = m.alloc(96)
    m.call(PSYMS['lvti_item'], a0=1, a1=it, count=BIG)
    expect(b'Aria\0' in state and text(m, word(m, it + 8)) == 'Aria is a duo.', f'and shows it ({text(m, word(m, it + 8))!r})')
    tap(m, 30, 25)
    m.tap_at(O['NAV_VIEW_X'] + 23, 25); m.tick(20)
    expect(L.menu(m) == ['Go to Artist Radio', 'Favorite'], f'the card has no Similar Artists ({L.menu(m)})')
    L.pick(m, 'Favorite'); flush(m, m.thread)
    expect('star' in site.views() and site.query(site.views().index('star'))['artistId'] == ART, f'the card stars the artist ({site.views()[-3:]})')
    m.tap_at(O['NAV_VIEW_X'] + 23, 25); m.tick(20)
    expect(L.menu(m) == ['Go to Artist Radio', 'Undo Favorite'], f'and then offers to undo it ({L.menu(m)})')
    m.thread = None
    L.pick(m, 'Go to Artist Radio'); m.tick(40)   # (the songs page spins until the answer)
    SA.drain(m, m.thread)
    expect('getSimilarSongs2' in site.views() and site.query(site.views().index('getSimilarSongs2'))['id'] == ART, f'Go to Artist Radio asks for songs like the artist ({site.views()[-4:]})')
    m.destroy()
    m = open_artist(site)
    off = lambda: m.call(PSYMS['lvc_off'], count=1000)
    top = off()
    m.point('down', 160, 350); m.tick(2)
    for y in range(330, 149, -20):
        m.point('move', 160, y); m.tick()
    m.us += 200_000; m.tick(4)   # (at rest: no fling)
    m.point('up', 160, 150); m.tick(); m.settle(); m.tick(20)
    calls = tap(m, 100, SONGS_Y + HEAD_H + 3 * ROW + 10 + 12 - (off() - top))
    expect('window_open' in calls and len(m.wins) == 3, f'the Albums heading opens the whole list, not another artist page ({[c for c in calls if 'window' in c or 'navig' in c]}, {len(m.wins)})')
    m.destroy()

    # No top songs: no section and no Play; Info stands alone
    few = albums[:3]
    m = open_artist(artist_site(few, 0, bio=''))
    rows = artist_rows(m)
    expect([r[0] for r in rows] == ['head', 'shelf'] and rows[1][3] == 0, f'no top songs: the albums alone, whose heading still opens the list with All Songs ({rows})')
    calls = tap(m, 160, PILLS)
    expect('window_open' in calls, f'Info alone, in the middle ({[c for c in calls if 'window' in c or 'navig' in c]}, {len(m.wins)})')
    m.destroy()

    # Offline: the albums of the sync show; with nothing cached, the Wi-Fi note
    m = open_artist(artist_site(few, 3), wifi=0)
    rows = artist_rows(m)
    expect([r[0] for r in rows] == ['head', 'shelf', 'note'] and rows[2][1] == 'Connect to Wi-Fi first', f'offline: cached albums, and why nothing else ({rows})')
    m.destroy()
    m = up(artist_site(few, 3), wifi=0)
    SA.seed(m, f'/mnt/mmc/.m1plus/subsonic/top/{ART}.idx', 'track', [dict(id='s1', title='Kept')])
    tap(m, 150, 50 + 30)
    rows = artist_rows(m)
    expect([r[0] for r in rows] == ['head', 'songs', 'shelf'], f'offline with both lists on the card: no note ({rows})')
    m.destroy()
    m = up(artist_site(few, 3), wifi=0)
    del m.fs['/mnt/mmc/.m1plus/subsonic/albums.idx']
    tap(m, 150, 50 + 30)
    rows = artist_rows(m)
    expect(rows[1:] == [('note', 'Connect to Wi-Fi first')], f'offline with nothing cached ({rows})')
    m.destroy()


SECTIONS = [root_tests, shelf_tests, genres_tests, folders_tests, artist_tests]
