"""Recently Added's Albums view: its rows (patch/songs.c songs_recent_albums, docs/modules/recent-albums.md): the full `time_create desc` query grouped by library album, a compilation's
tracks in one, untagged songs skipped, 60 at most; and the asset. The view itself is drawn by LVGL (test/pod/lvgl.py songs_life_tests)."""
from harness import *   # noqa: F401,F403  (test/patch.py initialises the harness before loading a module)

SG = sibling('songs')
ALL, SORT_FLAG = O['CLASS_ALL_SONGS'], SG.SORT_FLAG

# The library, newest first (what `select * from songtable ORDER BY time_create desc` returns): (title, artist, album)
NEWEST = [('n0', 'Anna', 'Alpha'), ('n1', 'Various', 'Mix'), ('n2', 'anna', 'ALPHA'), ('n3', 'Nobody', ''), ('n4', 'Other', 'Mix'), ('n5', 'Bob', 'Beta'),
          ('n6', 'Cy', 'Gamma'), ('n7', 'Various', 'Mix'), ('n8', 'Cy', 'Delta')]
EXPECT = ['Alpha', 'Mix', 'Beta', 'Gamma', 'Delta']   # first appearance, newest first, one per album (NOCASE), the untagged skipped


class FlagMachine(ListMachine):
    """The query log with the sort_flag each loadLocalClassList ran under."""
    def __init__(self):
        super().__init__(); self.flags = []

    def _hook(self, u, address, size, _):
        if self.handlers.get(address) == 'loadLocalClassList': self.flags.append((u.reg_read(UC_MIPS_REG_A0), self.word(SORT_FLAG)))
        return super()._hook(u, address, size, _)


def recent(songs):
    """(the machine, the album names of songs_recent_albums over `songs`, whose library has a row per album name)."""
    m = FlagMachine(); m.setword(SORT_FLAG, 2)   # the user's sort order
    m.class_lists[ALL] = [m.record(title=t, artist=ar, album=al, path=f'/mnt/mmc/m/{i}.flac', rid=i + 1) for i, (t, ar, al) in enumerate(songs)]
    lib = {}
    for t, ar, al in songs:
        if al and al.lower() not in lib: lib[al.lower()] = m.record(album=al, artist=ar, path=f'/mnt/mmc/lib/{len(lib)}.flac', rid=900 + len(lib))
    albums, rows = m.new_deque(list(lib.values())), m.alloc(4 * 60)
    n = m.call(PSYMS['songs_recent_albums'], a0=albums, a1=O['CLASS_RECENTADD'], a2=rows, count=80000000)
    return m, [m.read_cstr(m.word(m.deques[albums][m.word(rows + 4 * i)] + O['REC_ALBUM'])) for i in range(n)]


def asset_tests(ctx):
    """1. Plumbing: the record offsets and the setting file."""
    expect = ctx.expect
    expect(O['REC_TIME_CREATE'] == 0x50 and O['REC_TIME_CREATE'] < O['REC_SIZE'] and O['REC_INITIAL'] == 0x54, 'offsets.inc names stSongInfo\'s time_create at +0x50')
    expect('recently-added-view' in pod_pages.SETTING_FILES and pod_pages.SETTING_FILES.index('recently-added-view') == pod_pages.SETTING_FILES.index('playlists-view') + 1,
           'recently-added-view is a Settings Files row (after the Albums and Playlists views)')


def data_tests(ctx):
    """2. The rows: one per library album, newest first, 60 at most."""
    expect = ctx.expect
    m, got = recent(NEWEST)
    expect(got == EXPECT, f'newest first, a compilation and another case in one, the song with no album skipped ({got})')
    expect(m.flags == [(ALL, 3)] and m.word(SORT_FLAG) == 2 and 'write_int_config' not in m.names(), f'one full query under sort_flag 3, the flag put back, nothing saved ({m.flags})')
    expect(m.word(pod.DATA['G_CLASS_TYPE'][0]) == O['CLASS_RECENTADD'], 'the browsing class is the page\'s again')
    _, got = recent([(f's{i}', f'Artist {i}', f'Album {i:02d}') for i in range(75)])
    expect(got == [f'Album {i:02d}' for i in range(60)], f'75 albums: the newest 60 ({len(got)})')
    expect(recent([('a', 'X', ''), ('b', 'Y', '')])[1] == [] and recent([])[1] == [], 'no song has an album, or no songs: none')
    # Large library: O((M + N) log M) hash-sorted album index skips Unknown Album (id=-1), stays exact on case-folded duplicates,
    # and avoids O(N * M) scans; OOM fallback to linear scan produces identical results.
    m = FlagMachine(); m.setword(SORT_FLAG, 2)
    if PERF: m.count()
    nlib = 600
    lib_recs = [m.record(album='Unknown', artist='?', path='/mnt/mmc/lib/u.flac', rid=-1)] + [
        m.record(album=f'Album {i:04d}', artist=f'Artist {i}', path=f'/mnt/mmc/lib/{i}.flac', rid=1000 + i)
        for i in range(nlib)
    ]
    # 540 newest songs: first 300 from missing albums (worst case for linear scan), then duplicates & newest 60 distinct albums
    song_recs = [m.record(title=f'miss{i}', artist='X', album=f'Missing {i:04d}', path=f'/mnt/mmc/m/x{i}.flac', rid=i + 1) for i in range(300)]
    want = []
    for k in range(80):
        idx = (k * 7 + 13) % nlib
        name = f'Album {idx:04d}'
        if len(want) < 60: want.append(name)
        for dup in range(3):
            nm = name.upper() if dup == 1 else name
            song_recs.append(m.record(title=f't{k}_{dup}', artist='A', album=nm, path=f'/mnt/mmc/m/{k}_{dup}.flac', rid=500 + k * 3 + dup))
    m.class_lists[ALL] = song_recs
    albums, rows = m.new_deque(lib_recs), m.alloc(4 * 60)
    m.deque_reads.clear()
    n = m.call(PSYMS['songs_recent_albums'], a0=albums, a1=O['CLASS_RECENTADD'], a2=rows, count=20000000)
    album_reads = m.deque_reads.get(albums, 0)
    got_big = [m.read_cstr(m.word(m.deques[albums][m.word(rows + 4 * i)] + O['REC_ALBUM'])) for i in range(n)]
    expect(got_big == want and album_reads < 2000,
           f'600 albums x 540 songs indexed lookup matches exact order with {album_reads} album reads (got {len(got_big)})')
    if PERF:
        expect(m.icount < 3_000_000, f'indexed songs_recent_albums costs {m.icount:,} instructions')
    # OOM fallback matches exact order too
    m.calloc_fail_size = (nlib + 1) * 8
    n2 = m.call(PSYMS['songs_recent_albums'], a0=albums, a1=O['CLASS_RECENTADD'], a2=rows, count=80000000)
    got_oom = [m.read_cstr(m.word(m.deques[albums][m.word(rows + 4 * i)] + O['REC_ALBUM'])) for i in range(n2)]
    expect(got_oom == want, f'OOM linear fallback produces identical 60 albums ({len(got_oom)})')


SECTIONS = [asset_tests, data_tests]
