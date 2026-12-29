"""The library source seam (patch/libsrc.c, patch/libsrc.h, patch/songops.c so_play_src; docs/modules/subsonic.md "The seam"): lib_stock returns the lists the stock queries give (albums, songs, artists,
an album's tracks) as copies, plays through so_play exactly (so_play_src with NULL, with &lib_stock and lib_stock.play start the same queue with the same calls), reports the cache
file of a cover, the durations table's seconds, and nothing for the extras. The compiled payload runs under Unicorn on the album page's machine."""
import os, struct
from harness import *   # noqa: F401,F403  (test/patch.py initialises the harness before loading a module)

HERE = os.path.dirname(os.path.abspath(__file__))
COVER = cdefs.defines(os.path.join(ROOT, 'patch', 'libsrc.h'), ['LS_COVER_POLLS', 'LS_COVER_MS'])
COVER_POLLS, COVER_MS = COVER['LS_COVER_POLLS'], COVER['LS_COVER_MS']


AP = sibling('albumpage')
F_LIST, F_RECID, F_PLAY, F_COVER, F_SECONDS, F_ROW, F_ACT, F_GEN = (4 * i for i in range(1, 9))
LS_ALBUMS, LS_ARTISTS, LS_SONGS, LS_PLAYLISTS, LS_FAVORITES, LS_DOWNLOADED = range(6)
ALBUMS, ARTISTS, ALL = O['CLASS_ALBUMS'], O['CLASS_ARTISTS'], O['CLASS_ALL_SONGS']


def machine(**kw):
    m = AP.album_machine(**kw)
    m.class_lists[ARTISTS] = [m.record(album='', artist=f'Artist {i}', path='', title=f'Artist {i}', rid=i + 1) for i in range(3)]
    m.class_lists[ALL] = list(m.songs)
    m.free_row = False   # (these tests query the same row again without reading the list: the album page's freed-row check is in test/pod/albumpage.py)
    return m


def lib(m): return PSYMS['lib_stock']
def fn(m, off): return m.word(lib(m) + off)


def texts(m, handle, off=None):
    off = O['REC_TITLE'] if off is None else off
    return [m.read_cstr(m.word(r + off)) for r in m.deques.get(handle, [])]


def call(m, f, a0=0, a1=0, a2=0, a3=0, s0=0, s1=0):
    """f with up to six arguments (the fifth and sixth on the stack, o32)."""
    m.u.mem_write(STACK + 16, struct.pack('<II', s0 & 0xffffffff, s1 & 0xffffffff))
    return m.call(f, a0=a0, a1=a1, a2=a2, a3=a3, count=900000000)


def list_tests(ctx):
    """1. list: the same rows as the calls the pages make today, copied."""
    expect = ctx.expect
    m = machine()
    expect(m.read_cstr(m.word(lib(m))) == 'stock', 'lib_stock is named "stock"')
    h = call(m, fn(m, F_LIST), lib(m), LS_ALBUMS, 0)
    expect(h and texts(m, h) == [m.read_cstr(m.word(r + O['REC_TITLE'])) for r in m.class_lists[ALBUMS]] and ('loadLocalClassList', ALBUMS) in m.calls, 'albums: the stock album query, copied')
    h = call(m, fn(m, F_LIST), lib(m), LS_ARTISTS, 0)
    expect(texts(m, h) == [f'Artist {i}' for i in range(3)] and ('loadLocalClassList', ARTISTS) in m.calls, 'artists: the stock artist query, copied')
    h = call(m, fn(m, F_LIST), lib(m), LS_SONGS, 0)
    expect(h and len(m.deques[h]) == len(m.songs) and ('loadLocalClassList', ALL) in m.calls, 'songs: the stock all-songs query, copied')
    m = machine()
    h = call(m, fn(m, F_LIST), lib(m), LS_SONGS, m.row)
    expect(h and texts(m, h) == [m.read_cstr(m.word(r + O['REC_TITLE'])) for r in m.songs] and ('loadAlbumdetailList', ALBUMS, m.row) in m.calls and m.word(AP.CI) == AP.LIB,
           f'an album\'s tracks: loadAlbumdetailList on the row (the browsing record left as the album page needs it): {m.calls}')
    m.album_tracks = {}
    expect(call(m, fn(m, F_LIST), lib(m), LS_SONGS, m.row) == 0, 'an album without tracks: NULL')
    expect(call(m, fn(m, F_LIST), lib(m), LS_FAVORITES, 0) == 0 and call(m, fn(m, F_LIST), lib(m), LS_DOWNLOADED, 0) == 0 and call(m, fn(m, F_LIST), lib(m), LS_ARTISTS, m.row) == 0,
           'Favorites, Downloaded and a scoped artist list are not the stock library\'s: NULL')


def extras_tests(ctx):
    """2. rec_id, cover, seconds, row, act, gen."""
    expect = ctx.expect
    m = machine()
    expect(m.read_cstr(call(m, fn(m, F_RECID), lib(m), m.row)) == '', 'rec_id of a stock record is ""')
    path = m.cover_path
    buf = m.alloc(128)
    expect(call(m, fn(m, F_COVER), lib(m), m.row, m.key, buf, 128 - 1) == 1 and m.read_cstr(buf) == path, f'cover: the cache file is there: {m.read_cstr(buf)} {path}')
    m.present.discard(path); m.files.pop(path, None)
    expect(call(m, fn(m, F_COVER), lib(m), m.row, m.key, buf, 127) & 0xffffffff == 0xffffffff, 'cover: no file is -1 (the page\'s own worker makes it)')
    rec = m.songs[0]
    m.files['/mnt/mmc/m/0.flac'] = 1000
    m.setword(rec + O['REC_CUE_START'], 10); m.setword(rec + O['REC_CUE_END'], 95)
    expect(call(m, fn(m, F_SECONDS), lib(m), rec) == 85, 'seconds: a CUE track with both ends is end - start (the durations table\'s dur_song)')
    expect(call(m, fn(m, F_SECONDS), lib(m), m.songs[1]) == 0, 'seconds: a track not in the table is unknown (0)')
    out = m.alloc(32); m.u.mem_write(out, b'\xff' * 32)
    call(m, fn(m, F_ROW), lib(m), rec, out)
    expect(bytes(m.u.mem_read(out, 20)) == bytes(20) and bytes(m.u.mem_read(out + 20, 12)) == b'\xff' * 12, 'row: ls_row_t cleared (five ints), nothing beyond')
    expect(fn(m, 40) == 0, 'playing (lib_src_t, offset 40): NULL for the stock source, the pages keep today\'s is_playing test')
    expect(fn(m, 48) == 7 and fn(m, 52) == 0, 'caps (offset 48): Cover Flow, Search and Select (LS_CAP_ALL); count (52): NULL, the stock queries answer at once')
    fake = m.alloc(56); m.u.mem_write(fake, bytes(56)); m.setword(fake + 48, 2)
    expect([m.call(PSYMS['ls_caps'], a0=a, count=2000000) for a in (0, lib(m), fake)] == [7, 7, 2], 'ls_caps: LS_CAP_ALL for NULL and &lib_stock, the source\'s own caps otherwise')
    expect(call(m, fn(m, F_ACT), lib(m), rec, 1) & 0xffffffff == 0xffffffff and call(m, fn(m, F_GEN), lib(m)) == 0, 'act: unsupported (-1); gen: 0')


def run_play(how_call, at, how, mode, drop_file=False):
    """One play on a fresh machine: (the result, the calls, (the queue's paths, the index) or None, the play mode, the class left)."""
    m = machine(); m.mode = mode; m.seed = 7
    if drop_file: m.present.discard('/mnt/mmc/m/%d.flac' % at)
    lst = m.new_deque(m.songs)
    m.setword(AP.SHOWLIST, lst)   # (the shown list loadSongList reads, as the page left it)
    m.played = None
    ret = how_call(m, lst, at, how)
    played = None if m.played is None else ([m.read_cstr(m.word(r + O['REC_PATH'])) for r in m.played[0]], m.played[1])
    return ret & 0xffffffff, list(m.calls), played, m.mode, m.word(AP.G_CLASS)


def play_tests(ctx):
    """3. play: so_play, so_play_src(NULL), so_play_src(&lib_stock) and lib_stock.play are one path."""
    expect = ctx.expect
    OPEN = PSYMS['pod_open_player']

    def direct(m, lst, at, how):   # so_play(cls, list, at, how, open)
        return call(m, PSYMS['so_play'], AP.LIB, lst, at, how, OPEN)

    def src(which):   # so_play_src(src, cls, list, at, how, open)
        return lambda m, lst, at, how: call(m, PSYMS['so_play_src'], which(m), AP.LIB, lst, at, how, OPEN)

    def via_ptr(m, lst, at, how):   # lib_stock.play(s, list, at, how, open, cls)
        return call(m, fn(m, F_PLAY), lib(m), lst, at, how, OPEN, AP.LIB)

    for at, how, mode, label in ((2, 0, 0, 'a row tap'), (0, 1, 2, 'Play'), (-1, 2, 0, 'Shuffle')):
        ref = run_play(direct, at, how, mode)
        expect(ref[2] is not None and ref[0] == 0, f'{label}: so_play starts a queue and returns 0 ({ref[2] and ref[2][1]})')
        for nm, f in (('so_play_src(NULL)', src(lambda m: 0)), ('so_play_src(&lib_stock)', src(lib)), ('lib_stock.play', via_ptr)):
            got = run_play(f, at, how, mode)
            expect(got == ref, f'{label}: {nm} is so_play: {got} vs {ref}')
    ref = run_play(direct, 1, 0, 0, drop_file=True)
    got = run_play(via_ptr, 1, 0, 0, drop_file=True)
    expect(ref[0] == 0xffffffff and ref[2] is None and got == ref and any(c[0] == 'toast' and c[1] == 'Storage unavailable' for c in got[1]),
           f'a track not on the card: -1, "Storage unavailable", nothing starts, the same through the seam: {got}')


def last_poll(m):
    """Leave this LVGL page one retry by advancing its clock without drawing 1200 frames."""
    m.watch[PSYMS['ls_cover_due']] = 'cover_due'
    for _ in range(24):
        m.tick()
        if any(c[0] == 'cover_due' for c in m.calls): break
    poll = next(c[1] for c in m.calls if c[0] == 'cover_due')
    del m.watch[PSYMS['ls_cover_due']]
    m.call(PSYMS['ls_cover_reset'], a0=poll)
    for _ in range(COVER_POLLS - 1):
        assert m.call(PSYMS['ls_cover_wait'], a0=poll)
        m.us += COVER_MS * 1000
        assert m.call(PSYMS['ls_cover_due'], a0=poll)
    assert m.call(PSYMS['ls_cover_wait'], a0=poll)


def poll_tests(ctx):
    """4. Each LVGL page keeps a separate deadline and a bounded retry budget."""
    expect = ctx.expect
    m = machine()
    a, b = m.alloc(32), m.alloc(32)

    def cover(op, page=a):
        return m.call(PSYMS['ls_cover_' + op], a0=page)

    cover('reset'); cover('reset', b)
    m.clock = 0xffffff80
    expect(cover('wait'), 'a pending tile starts the clock')
    m.clock = (m.clock + COVER_MS - 1) & 0xffffffff
    expect(not cover('due'), 'the deadline survives clock wrap')
    expect(cover('wait') and cover('wait', b), 'more tiles and another page can wait')
    m.clock += 1
    expect(cover('due') and not cover('due', b), 'adding a tile keeps the first deadline')
    cover('reset', b)
    for _ in range(COVER_POLLS - 1):
        assert cover('wait')
        m.clock += COVER_MS
        assert cover('due')
    expect(not cover('wait') and not cover('due', b), 'exhausted and cancelled batches stop')
    expect(not cover('due') and cover('wait'), 'a quiet tick gives the next batch a fresh budget')
    cover('reset')
    m.clock += COVER_MS
    expect(not cover('due'), 'changing results drops the old deadline')


SECTIONS = [list_tests, extras_tests, play_tests, poll_tests]   # tools/check.py runs each as its own task
