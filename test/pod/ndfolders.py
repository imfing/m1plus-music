"""Subsonic Folders fixtures (imported by test/pod/lvnd.py), the built m1plus_ndfolders asset, and nd_folders_open
delegation to patch/lvnd.c (lvnd_folders_open)."""
import os
from harness import *   # noqa: F401,F403  (test/patch.py initialises the harness before loading a module)
import pod_pages

ND = sibling('ndflow')   # noqa: F821
SS, SA = ND.SS, ND.SA
RAW = os.path.join('rootfs', 'release', 'assets', 'default', 'raw')
ARTIST_ID, ALBUM_ID = '33X3V2Xn7Cip7WqqfXNkL8', '6qVa68sKTKahAuJabPcGQu'


def fixture(name): return ND.fixture('folders-' + name + '.json')


def site(**routes):
    """The demo server: one music folder, its index, an artist's directory and an album's."""
    def directory(url, o):
        from urllib.parse import parse_qs, urlparse
        i = parse_qs(urlparse(url).query).get('id', [''])[0]
        return {'body': fixture('dir-album' if i == ALBUM_ID else 'dir-artist')}
    base = dict(getMusicFolders={'body': fixture('musicfolders')}, getIndexes={'body': fixture('indexes')}, getMusicDirectory=directory, getCoverArt={'body': SA.JPEG})
    base.update(routes)
    s = SA.Site(**base)
    s.default = {'rc': 6}
    return s


def drain(m, th):
    if th: SA.drain(m, th)


def asset(ctx):
    expect = ctx.expect
    pg = pod_pages.NDFOLDERS_PAGE
    expect(pod_pages.PAGES[pod_pages.NDFOLDERS_PAGE_INDEX] is pg and pg.key == 'm1plus_ndfolders' and pg.kind == 'ndfolders' and pg.title == 'Folders' and pg.rows == [] and pod_pages.PAGE_ORDER[pod_pages.NDROOT_PAGE_INDEX + 1] == 'm1plus_ndfolders',
           'the page is in the page table (after the root, no rows for the Settings binder)')


def open_delegation(ctx):
    """nd_folders_open delegates directly to lvnd_folders_open without opening any AWTK window."""
    expect = ctx.expect
    for rc in (0, -1):
        m = SA.machine()
        seen = []
        orig = m._hook
        at = PSYMS['lvnd_folders_open']   # noqa: F821
        m.handlers[at] = 'lvnd_folders_open_trap'
        def hook(u, address, size, d, _orig=orig, _at=at, _rc=rc, _seen=seen):
            if address != _at: return _orig(u, address, size, d)
            _seen.append(1)
            u.reg_write(UC_MIPS_REG_V0, _rc & 0xffffffff)
            u.reg_write(UC_MIPS_REG_PC, u.reg_read(UC_MIPS_REG_RA))
        m._hook = hook
        m.calls = []
        got = m.call(PSYMS['nd_folders_open'], count=2000000) & 0xffffffff   # noqa: F821
        expect(seen == [1] and got == (rc & 0xffffffff) and not [c for c in m.calls if c[0] == 'window_open'],
               f'nd_folders_open delegates to lvnd_folders_open (rc={rc}, got={got:#x}, seen={seen})')


SECTIONS = [asset, open_delegation]
