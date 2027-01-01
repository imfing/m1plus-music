"""The Navidrome library source (patch/sbsrc.c, patch/sbsrc.h, docs/modules/subsonic.md "The seam"): lib_nd's lists as stock-shaped records built from the cache files of sbapi.c (what the
pages read from them, the id round trip, the requests a missing list starts), the Songs list's windowed read, cap and memory, `complete`, `gen`, `cover`, `seconds`, the row extras and
the row-menu actions, and the play queue (ndq:// path or local file, DSD, the 500 cap, the playing marker). The compiled payload runs under Unicorn against the card of the download
tests and a scripted libcurl; the stock deque copies the record and every string it holds (the push hook below models that and counts the heap a list costs). Sections: lists, songs,
play, extras, trackcover (a track shows its album's cover file), sheet, awake, scrobble, messages, queue_star, stream (what a server song starts from), prefetch, autoplay, radio (everything, or `sbsrc/<section>`)."""
import os, struct
from harness import *   # noqa: F401,F403  (test/patch.py initialises the harness before loading a module)

HERE = os.path.dirname(os.path.abspath(__file__))


SA = sibling('sbapi')
SD = sibling('sbdl')
PCN = SA.PCN
ND = SA.ND
LS_ALBUMS, LS_ARTISTS, LS_SONGS, LS_PLAYLISTS, LS_FAVORITES, LS_DOWNLOADED = range(6)
F_LIST, F_RECID, F_PLAY, F_COVER, F_SECONDS, F_ROW, F_ACT, F_GEN, F_COMPLETE = (4 * i for i in range(1, 10))
F_STATE = 56
F_CAPS, F_COUNT = 48, 52   # lib_src_t.caps and .count, after queue_row (44)
ACT_DOWNLOAD, ACT_DELETE, ACT_FAVORITE, ACT_UNFAVORITE, ACT_DOWNLOAD_ALL, ACT_CANCEL_ALL_DL = 1, 2, 3, 5, 6, 7
REC_ID, REC_NAME, REC_PATH, REC_TITLE, REC_ALBUM, REC_ARTIST, REC_META, REC_YEAR, REC_TYPE, REC_CLASS, REC_TRACK, REC_DISC, REC_CREATED = (0, 8, 0xc, 0x10, 0x14, 0x18, 0x28, 0x30, 0x34, 0x38, 0x3c, 0x40, 0x50)
SONGS_MAX = 10000
OPEN = PSYMS['pod_open_player']
LIB = PSYMS['lib_nd']


def account(url='http://nd.example:4533', user='alice'):
    """patch/sbapi.c sba_account."""
    h = 2166136261
    for b in f'{url}\n{user}'.encode(): h = (h ^ b) * 16777619 & 0xffffffff
    return h | 1


Q = lambda tid, **kw: f'ndq://{account(**kw):08x}/{tid}'   # a queue record's path
S32 = lambda v: v - (1 << 32) if v >= 1 << 31 else v


def chunk(n):
    """A malloc chunk for n bytes on the device's 32-bit libc: 4 bytes of header, 8 aligned, 16 at least."""
    return max(16, (n + 4 + 7) & ~7)


class SM(SD.DM):
    """The download tests' card machine plus the stock deque's copy: _deque_push_back copies the 0x58 byte record and strdups every string at +4..+0x2c (the stSongInfo copy function,
    docs/modules/addresses.md), and counts what that costs on the device's heap (`heap_cost`: per deque handle)."""
    def __init__(self):
        super().__init__()
        self.heap_cost = {}
        self.push_left = None   # _deque_push_back copies this many more records, then has no memory (None: no limit)

    def _hook(self, u, address, size, _):
        name = self.handlers.get(address, '')
        if name in ('strlen', 'strchr', 'strrchr'):   # (libc string calls the stock mocks leave out)
            a0, a1 = u.reg_read(UC_MIPS_REG_A0), u.reg_read(UC_MIPS_REG_A1)
            text = self.read_cstr(a0).encode('latin-1')
            if name == 'strlen':
                ret = len(text)
            else:
                i = (text + b'\0').find(a1 & 0xff) if name == 'strchr' else (text + b'\0').rfind(a1 & 0xff)
                ret = a0 + i if i >= 0 else 0
            u.reg_write(UC_MIPS_REG_V0, ret)
            u.reg_write(UC_MIPS_REG_PC, u.reg_read(UC_MIPS_REG_RA))
            return
        if name == 'add_playrecord':   # stock's play-history writer (the call-site hook sbs_play_record, section playrecord)
            self.calls.append(('add_playrecord',)); u.reg_write(UC_MIPS_REG_V0, 7); u.reg_write(UC_MIPS_REG_PC, u.reg_read(UC_MIPS_REG_RA)); return
        if name == 'mclGetPlayType':   # a list: upnext_add takes songs
            u.reg_write(UC_MIPS_REG_V0, 0); u.reg_write(UC_MIPS_REG_PC, u.reg_read(UC_MIPS_REG_RA)); return
        if name == '_deque_push_back':
            a0, a1 = u.reg_read(UC_MIPS_REG_A0), u.reg_read(UC_MIPS_REG_A1)
            if getattr(self, 'push_left', None) is not None:
                if not self.push_left:
                    u.reg_write(UC_MIPS_REG_PC, u.reg_read(UC_MIPS_REG_RA))
                    return
                self.push_left -= 1
            rec = bytearray(bytes(u.mem_read(a1, 0x58)))
            cost = 0x58
            for off in range(4, 0x30, 4):
                p = struct.unpack_from('<I', rec, off)[0]
                if p:
                    s = self.read_cstr(p).encode('latin-1')
                    a = self.malloc(len(s) + 1)
                    u.mem_write(a, s + b'\0')
                    struct.pack_into('<I', rec, off, a)
                    cost += chunk(len(s) + 1)
            c = self.malloc(0x58)
            u.mem_write(c, bytes(rec))
            self.deques.setdefault(a0, []).append(c)
            self.heap_cost[a0] = self.heap_cost.get(a0, 0) + cost
            self.calls.append(('_deque_push_back', a0, c))
            u.reg_write(UC_MIPS_REG_PC, u.reg_read(UC_MIPS_REG_RA))
            return
        return super()._hook(u, address, size, _)


def machine(site=None, conf=True, **kw):
    m = SM()
    m.dirs.update({'/mnt/mmc', '/mnt/mmc/.m1plus'})
    m.present.add(PCN.CA)
    m.reuse_heap = True
    m.fs['/dev/urandom'] = bytes(range(1, 65))
    if conf:
        m.put(SA.CONF, b'http://nd.example:4533|alice|secret')
    m.curl_site = site or quiet_site()
    m.card_mounted = True
    m.wifi = 4
    for k, v in kw.items():
        setattr(m, k, v)
    return m


def quiet_site(**routes):
    """A scripted server that answers the views in routes and fails every other request (the cache files the test seeded stay as they are)."""
    site = SA.Site(**routes)
    site.default = {'rc': 6}
    return site


def member(m, off): return m.word(LIB + off)


def call(m, off, *args):
    """lib_nd's member at off with up to six arguments (the fifth and sixth on the stack, o32); the C int result."""
    regs = {f'a{i}': (m.cstr(v) if isinstance(v, str) else v) for i, v in enumerate(args[:4])}
    m.u.mem_write(STACK + 16, struct.pack('<II', *(((args[4:] + (0, 0))[:2]))))
    return S32(m.call(member(m, off), count=1 << 40, **regs))


def rec(m, r):
    def s(off):
        p = m.word(r + off)
        return m.read_cstr(p) if p else None
    return dict(id=S32(m.word(r + REC_ID)), name=s(REC_NAME), path=s(REC_PATH), title=s(REC_TITLE), album=s(REC_ALBUM), artist=s(REC_ARTIST), meta=s(REC_META), year=m.word(r + REC_YEAR),
                type=m.word(r + REC_TYPE), cls=m.word(r + REC_CLASS), track=m.word(r + REC_TRACK), disc=m.word(r + REC_DISC), created=m.word(r + REC_CREATED))


def rows(m, h): return [rec(m, r) for r in m.deques.get(h, [])] if h else []


def listing(m, which, scope=0, run=True):
    """(the list handle, its records, the views the server was asked for): the worker a request started is run to its end (a failing server unless the test scripted the view)."""
    before = len(m.curl_site.urls)
    m.thread = None
    h = call(m, F_LIST, LIB, which, scope) & 0xffffffff
    if run and m.thread:
        SA.drain(m, m.thread)
    return h, rows(m, h), m.curl_site.views()[before:]


def rid(m, r): return m.read_cstr(call(m, F_RECID, LIB, r) & 0xffffffff)


def trk(i, **kw):
    d = dict(id=f't{i}', title=f'Song {i}', artist='An Artist', album='An Album', album_id='al1', cover=f'cv-t{i}', suffix='flac', seconds=100 + i, track=i, disc=1, year=2001, size=5000 + i,
             bitrate=900, sample_rate=44100, bit_depth=16, created=1700000000 + i, starred=0)
    d.update(kw)
    return d


def alb(i, **kw):
    d = dict(id=f'al{i}', name=f'Album {i}', artist='An Artist', artist_id='r1', cover=f'cv-al{i}', year=2000 + i, songs=3, seconds=600, created=1690000000 + i, starred=0)
    d.update(kw)
    return d


def seed(m, rel, kind, items, flags=0):
    SA.seed(m, f'{ND}/{rel}', kind, items, flags)


def big_songs(m, n, flags=0):
    """songs.idx of n rows with the longest realistic texts (36 character ids, 48 character cover ids, 28 character titles), packed without the slow generic row()."""
    out = bytearray(b'SBA1' + struct.pack('<3I', SA.KIND['track'], struct.calcsize(SA.TRACK), flags))
    for i in range(n):
        ident = f'{i:08x}-1111-2222-3333-{i:012x}'
        out += struct.pack(SA.TRACK, ident.encode(), f'Track number {i} of the album'.encode(), b'The Example Quartet', b'An Album With A Fairly Long Name', b'al-' + ident.encode(), f'mf-{ident}_66aa11bb'.encode(), b'flac',
                           200 + i % 100, i % 20 + 1, 1, 2000, 30000000, 900, 44100, 16, 1700000000, 0, 0)
    m.put(f'{ND}/songs.idx', bytes(out))




def deque_row(m, h, i): return m.deques[h][i]


def albums_rows(m, items):
    seed(m, 'albums.idx', 'album', items)
    return listing(m, LS_ALBUMS)[0]


def lists(ctx):
    expect = ctx.expect
    m = machine()
    expect(m.read_cstr(m.word(LIB)) == 'navidrome', 'lib_nd is named "navidrome"')
    expect(m.word(LIB + F_CAPS) == 26 and member(m, F_COUNT) != 0, 'lib_nd: caps LS_CAP_SEARCH, LS_CAP_DOWNLOAD and LS_CAP_FAV_ITEM (no Cover Flow or Select on its pages yet); a count member')
    expect(m.call(PSYMS['lib_navidrome'], count=2000000) == LIB and machine(conf=False).call(PSYMS['lib_navidrome'], count=2000000) == 0, 'lib_navidrome(): the source while a server is saved, NULL otherwise')
    # albums
    seed(m, 'albums.idx', 'album', [alb(1), alb(2, name='Zed', artist='Other')])
    h, rs, asked = listing(m, LS_ALBUMS)
    a = rs[0]
    expect(len(rs) == 2 and (a['title'], a['album'], a['artist'], a['year'], a['type'], a['created'], a['path']) == ('Album 1', 'Album 1', 'An Artist', 2001, 4, 1690000001, 'nd://al1')
           and a['id'] <= -3 and a['name'] is None and rs[1]['artist'] == 'Other', f'albums: title, album, artist, year, creation time, path nd://id, a synthetic REC_ID <= -3: {a}')
    expect(rid(m, deque_row(m, h, 0)) == 'al1' and rid(m, deque_row(m, h, 1)) == 'al2', 'rec_id returns the server id of a record')
    expect(asked == ['getAlbumList2'], f'no sync yet: the list is returned and a sync is asked for ({asked})')
    asked = listing(m, LS_ALBUMS)[2]
    expect(asked == [], 'a second read soon after does not ask again (a failing server cannot be hammered)')
    m.clock += 11000
    expect(listing(m, LS_ALBUMS)[2] == ['getAlbumList2'], 'after 10 s it is asked for again')
    # artists, an artist's albums
    m = machine(site=quiet_site(getArtist={'body': SA.ok_json(artist={'id': 'r1', 'album': [{'id': 'al1', 'name': 'Album 1'}]})}))
    seed(m, 'artists.idx', 'artist', [dict(id='r1', name='An Artist', cover='cv-r1', albums=2)])
    h, rs, asked = listing(m, LS_ARTISTS)
    expect(len(rs) == 1 and (rs[0]['title'], rs[0]['artist'], rs[0]['path'], rs[0]['type']) == ('An Artist', 'An Artist', 'nd://r1', 4), f'artists: the name in title and artist: {rs}')
    artist_row = deque_row(m, h, 0)
    expect(listing(m, LS_ARTISTS, artist_row)[0] == 0, 'artists has no scope')
    h, rs, asked = listing(m, LS_ALBUMS, artist_row)
    expect(h == 0 and asked == ['getArtist'], f'an artist\'s albums not cached: no list, getArtist asked for ({asked})')
    seed(m, 'ar/r1.idx', 'album', [alb(1), alb(2)])
    h, rs, asked = listing(m, LS_ALBUMS, artist_row)
    expect([r['title'] for r in rs[:2]] == ['Album 1', 'Album 2'] and len(rs) == 3 and rs[2]['id'] == -2 and rs[2]['type'] == 4 and rs[2]['artist'] == 'An Artist' and rid(m, deque_row(m, h, 2)) == 'r1',
           f'an artist\'s albums with the stock All songs row last (REC_ID -2, the artist\'s id): {[r["title"] for r in rs]}')
    expect(asked == [], 'the artist was asked for in this run and its list is cached: not asked again')
    # an album's tracks
    m = machine(site=quiet_site(getAlbum={'body': SA.ok_json(album={'id': 'al1', 'song': [{'id': 't9', 'title': 'N'}]})}))
    album_row = deque_row(m, albums_rows(m, [alb(1)]), 0)
    h, rs, asked = listing(m, LS_SONGS, album_row)
    expect(h == 0 and asked == ['getAlbum'], f'an album\'s tracks not cached: NULL and getAlbum asked for ({asked})')
    seed(m, 'al/al1.idx', 'track', [trk(3, disc=1), trk(1, disc=2), trk(2, disc=1), trk(5, starred=1, suffix='dsf')])
    h, rs, asked = listing(m, LS_SONGS, album_row)
    expect([r['title'] for r in rs] == ['Song 2', 'Song 3', 'Song 5', 'Song 1'], f'album tracks come in disc then track order: {[r["title"] for r in rs]}')
    r0 = rs[0]
    expect((r0['title'], r0['artist'], r0['album'], r0['track'], r0['disc'], r0['year'], r0['type'], r0['path'], r0['created']) == ('Song 2', 'An Artist', 'An Album', 2, 1, 2001, 8, 'nd://t2', 1700000002)
           and r0['id'] <= -3 and r0['name'] is None, f'a track record: texts, numbers, REC_PATH nd://id, REC_TYPE 8: {r0}')
    expect(rid(m, deque_row(m, h, 0)) == 't2' and rid(m, 0) == '', 'rec_id of a track; "" for NULL')
    expect(len(set(r['id'] for r in rs)) == 4, 'the synthetic ids differ')
    expect(asked == [], 'the album was asked for in this run: not asked again')
    m = machine(site=quiet_site(getAlbum={'body': SA.ok_json(album={'id': 'al1', 'song': [{'id': 't9', 'title': 'N'}]})}))
    seed(m, 'al/al1.idx', 'track', [trk(1)])
    album_row = deque_row(m, albums_rows(m, [alb(1)]), 0)
    h, rs, asked = listing(m, LS_SONGS, album_row)
    expect(len(rs) == 1 and asked == ['getAlbum'], f'a cached album shows at once and is refreshed once in a run ({asked})')
    expect(listing(m, LS_SONGS, album_row)[2] == [], 'and not again')
    # a playlist's tracks
    m = machine()
    seed(m, 'playlists.idx', 'playlist', [dict(id='p1', name='Mix', cover='cv-p1', songs=2, seconds=300)])
    h, rs, asked = listing(m, LS_PLAYLISTS)
    expect(len(rs) == 1 and (rs[0]['title'], rs[0]['path'], rs[0]['type']) == ('Mix', 'nd://p1', 4), f'playlists: {rs}')
    prow = deque_row(m, h, 0)
    expect(call(m, F_COUNT, LIB, LS_PLAYLISTS, prow) == 2 and call(m, F_COUNT, LIB, LS_PLAYLISTS, 0) == 0 and call(m, F_COUNT, LIB, LS_SONGS, prow) == 0,
           'count: a playlist\'s sync songCount until its tracks are read (2); no record or another list: 0')
    seed(m, 'pl/p1.idx', 'track', [trk(7), trk(4)])
    h, rs, asked = listing(m, LS_PLAYLISTS, prow)
    expect([r['title'] for r in rs] == ['Song 7', 'Song 4'] and asked == ['getPlaylist'], f'a playlist\'s tracks keep the playlist\'s own order: {[r["title"] for r in rs]}')
    expect(call(m, F_COUNT, LIB, LS_PLAYLISTS, prow) == 2, 'a getPlaylist that failed (the test server\'s answer): the sync count still stands')
    m = machine(site=quiet_site(getPlaylist={'body': SA.ok_json(playlist={'id': 'p1', 'songCount': 2, 'entry': []})}))
    seed(m, 'playlists.idx', 'playlist', [dict(id='p1', name='Mix', cover='cv-p1', songs=2, seconds=300)])
    prow = deque_row(m, listing(m, LS_PLAYLISTS)[0], 0)
    h, rs, asked = listing(m, LS_PLAYLISTS, prow)
    expect(h == 0 and asked == ['getPlaylist'] and call(m, F_COUNT, LIB, LS_PLAYLISTS, prow) == 0, 'an empty answer from the server is final: count 0, not the sync\'s 2')
    # the Playlists page's scan of 20 cached playlists (more than the 16 requests nl_may_ask remembers) asks for none of them, however often the page opens
    m = machine(site=quiet_site())
    seed(m, 'playlists.idx', 'playlist', [dict(id=f'p{i}', name=f'Mix {i}', cover=f'cv-p{i}', songs=1, seconds=100) for i in range(20)])
    for i in range(20): seed(m, f'pl/p{i}.idx', 'track', [trk(i)])
    ph = listing(m, LS_PLAYLISTS)[0]
    before = len(m.curl_site.urls); m.thread = None
    for _ in range(3):
        for i in range(20):
            sh = m.call(PSYMS['sbs_playlist_scan'], a0=LIB, a1=deque_row(m, ph, i), count=2000000) & 0xffffffff
            expect(sh and [r['title'] for r in rows(m, sh)] == [f'Song {i}'], f'the scan reads the cached tracks of playlist {i}')
    expect(m.curl_site.urls[before:] == [] and m.thread is None, f'the scan of 20 cached playlists asks the server for none, however many times the page opens ({m.curl_site.urls[before:]}, {m.thread})')
    seed(m, 'playlists.idx', 'playlist', [dict(id='px', name='New', cover='cv-px', songs=1, seconds=100)])
    nh = listing(m, LS_PLAYLISTS)[0]
    expect(m.call(PSYMS['sbs_playlist_scan'], a0=LIB, a1=deque_row(m, nh, 0), count=2000000) == 0 and m.thread is not None, 'a playlist that is not cached is still asked for by the scan')
    # favourites and downloaded
    seed(m, 'starred.idx', 'track', [trk(1, starred=1), trk(2, starred=1)])
    h, rs, asked = listing(m, LS_FAVORITES)
    expect([r['title'] for r in rs] == ['Song 1', 'Song 2'] and rs[0]['meta'].split('\t')[3] == '1', 'Favorites: the starred tracks, flagged as favourites')
    expect(listing(m, LS_FAVORITES, deque_row(m, h, 0))[0] == 0, 'Favorites has no scope')
    m = machine()
    dl_two_tracks(m, [SD.track('d1', 'One', 'flac'), SD.track('d2', 'Two', 'mp3')])
    seed(m, 'starred.idx', 'track', [trk(9, id='d2', starred=1)])   # (starred after it was downloaded)
    m.wifi = -1
    h, rs, asked = listing(m, LS_DOWNLOADED)
    expect([r['title'] for r in rs] == ['One', 'Two'] and asked == [], f'Downloaded: the manifest rows, read with Wi-Fi off and no request: {[r["title"] for r in rs]}')
    expect(rs[0]['meta'].split('\t')[2] == 'flac' and rs[0]['year'] == 2020 and rid(m, deque_row(m, h, 1)) == 'd2', 'with the track\'s own data')
    expect([r['meta'].split('\t')[3] for r in rs] == ['0', '1'], f'Downloaded: the hearts are the Favorites list\'s, not the manifest\'s of the day of the download ({[r["meta"].split(chr(9))[3] for r in rs]})')
    # the downloads still to come are the list's first rows (the page's Downloading section); dl_rows tells how many and moves with them; the Clear action empties the queue
    F_DL_ROWS, CANCEL_ALL = 64, 7
    m = machine()
    dl_two_tracks(m, [SD.track('d1', 'One', 'flac'), SD.track('d2', 'Two', 'mp3')])
    m.put(SD.QUEUE, 'i=w1\tt=Wait One\ta=An Artist\tb=An Album\tx=flac\tp=\ni=w2\tt=Wait Two\ta=An Artist\tb=An Album\tx=flac\tp=\n'.encode())
    m.wifi = -1

    def dl_rows():
        q = m.alloc(4)
        sig = m.call(member(m, F_DL_ROWS), a0=LIB, a1=q, count=1 << 40)
        return sig, S32(m.word(q))
    h, rs, asked = listing(m, LS_DOWNLOADED)
    sig, n = dl_rows()
    expect([r['title'] for r in rs] == ['Wait One', 'Wait Two', 'One', 'Two'] and n == 2 and asked == [] and m.thread is None,
           f'Downloaded: the downloads the card kept come first, then the finished ones; dl_rows counts the two; reading starts no worker ({[r["title"] for r in rs]}, {n})')
    expect(rid(m, deque_row(m, h, 0)) == 'w1' and dl_rows()[0] == sig, 'the waiting rows are tracks with their ids; dl_rows stands still while nothing changes')
    m.thread = None
    r = call(m, F_ACT, LIB, 0, CANCEL_ALL)
    sig2, n2 = dl_rows()
    SD.work(m, m.thread)
    expect(r == 0 and sig2 != sig and SD.QUEUE not in m.fs, f'the Clear action (no record): every download to come is cancelled, dl_rows moves at once (the page reads again), and the queue file goes with the worker ({r}, {n2})')
    sig2 = dl_rows()[0]
    h, rs, asked = listing(m, LS_DOWNLOADED)
    expect([r['title'] for r in rs] == ['One', 'Two'] and dl_rows()[1] == 0 and sig2 != sig, 'after it the list is the finished downloads alone, and dl_rows moved')
    # an artist's all songs: the albums' tracks that are cached, the other albums asked for
    m = machine(site=quiet_site(getAlbum={'body': SA.ok_json(album={'id': 'al2', 'song': [{'id': 'x', 'title': 'x'}]})}))
    seed(m, 'artists.idx', 'artist', [dict(id='r1', name='An Artist', albums=2)])
    seed(m, 'ar/r1.idx', 'album', [alb(1), alb(2)])
    seed(m, 'al/al1.idx', 'track', [trk(1), trk(2)])
    ah = listing(m, LS_ARTISTS)[0]
    h, rs, asked = listing(m, LS_ALBUMS, deque_row(m, ah, 0))
    allrow = deque_row(m, h, 2)
    h, rs, asked = listing(m, LS_SONGS, allrow)
    expect([r['title'] for r in rs] == ['Song 1', 'Song 2'] and 'getAlbum' in asked, f'the artist\'s All Songs row: the cached albums\' tracks, the other album asked for: {[r["title"] for r in rs]} {asked}')
    # nothing for a scope the source does not know
    expect(listing(m, LS_SONGS, m.alloc(0x58))[0] == 0, 'a record that is not ours as scope: NULL')


def songs(ctx):
    expect = ctx.expect
    # a library bigger than the cap: the first SBS_SONGS_MAX rows only, read a window at a time
    m = machine()
    big_songs(m, 50000)
    h, rs, asked = listing(m, LS_SONGS)
    callocs = [c[1] for c in m.calls if c[0] == 'calloc']
    cost = m.heap_cost.get(h, 0)
    expect(len(rs) == SONGS_MAX and rs[0]['title'] == 'Track number 0 of the album' and rs[-1]['title'] == f'Track number {SONGS_MAX - 1} of the album', f'50,000 cached: the first {SONGS_MAX} rows ({len(rs)})')
    expect(asked == [], 'the list is at its cap: no page is asked for')
    expect(callocs and max(callocs) <= 32 * 820 + 4096, f'songs.idx is read 32 rows at a time (largest calloc {max(callocs)} bytes, not the 41 MB file)')
    print(f'  Songs list at the cap: {len(rs)} rows, heap model {cost / 1048576:.2f} MiB ({cost / len(rs):.0f} bytes a row), largest transient {max(callocs) / 1024:.0f} KiB')
    expect(cost < 4 * 1048576, f'the Songs list at the cap holds under 4 MiB of heap ({cost / 1048576:.2f} MiB)')
    expect(call(m, F_COMPLETE, LIB, LS_SONGS) == 1, 'complete: the list is at its cap, it will not grow')
    expect(call(m, F_COMPLETE, LIB, LS_ALBUMS) == 1, 'every other list is always complete')
    # a part: more to come
    m = machine(site=quiet_site(search3={'body': SA.ok_json(searchResult3={'song': [{'id': 'n1', 'title': 'N'}]})}))
    big_songs(m, 500, flags=1)
    h, rs, asked = listing(m, LS_SONGS, run=False)
    expect(len(rs) == 500 and call(m, F_COMPLETE, LIB, LS_SONGS) == 0 and SA.state(m, SA.K['SONGS'])[0] == SA.ST['LOAD'], 'a full page cached: the list holds it, the next page is asked for, complete is 0')
    SA.drain(m, m.thread)
    q = m.curl_site.query(0)
    expect(q['songOffset'] == '500' and q['songCount'] == '100', f'the next page starts at the rows cached: {q}')
    h, rs, asked = listing(m, LS_SONGS)
    expect(len(rs) == 501 and rs[500]['title'] == 'N', 'the page that arrived is in the next read (a short page: nothing more is asked)')
    expect(asked == [] and call(m, F_COMPLETE, LIB, LS_SONGS) == 1, 'and the list is complete')
    # a failed page is retried only after 10 s
    m = machine()
    big_songs(m, 500, flags=1)
    expect(listing(m, LS_SONGS)[2] == ['search3'], 'the next page fails')
    expect(listing(m, LS_SONGS)[2] == [] and call(m, F_COMPLETE, LIB, LS_SONGS) == 0, 'not asked again at once, still not complete')
    m.clock += 11000
    expect(listing(m, LS_SONGS)[2] == ['search3'], 'asked again after 10 s')
    # a short last page: complete
    m = machine()
    big_songs(m, 300, flags=0)
    h, rs, asked = listing(m, LS_SONGS)
    expect(len(rs) == 300 and asked == [] and call(m, F_COMPLETE, LIB, LS_SONGS) == 1, 'a short page ends the list: nothing asked, complete is 1')
    # nothing cached: asked for, empty and not complete while it runs
    m = machine(site=quiet_site(search3={'body': SA.ok_json(searchResult3={'song': []})}))
    h, rs, asked = listing(m, LS_SONGS, run=False)
    expect(h == 0 and call(m, F_COMPLETE, LIB, LS_SONGS) == 0, 'no songs.idx: NULL, page 0 asked for, not complete while it loads')
    SA.drain(m, m.thread)
    h, rs, asked = listing(m, LS_SONGS)
    expect(h == 0 and asked == [] and call(m, F_COMPLETE, LIB, LS_SONGS) == 1, 'a server with no songs: nothing again, complete')
    # the window reader itself
    m = machine()
    big_songs(m, 700)
    buf = m.alloc(820 * 4)
    got = S32(m.call(PSYMS['sba_songs_window'], a0=498, a1=4, a2=buf, count=1 << 30))
    ids = [SA.unrow('track', bytes(m.u.mem_read(buf + 820 * i, 820)))[0] for i in range(got)]
    expect(got == 4 and ids[0].startswith('000001f2') and ids[3].startswith('000001f5'), f'sba_songs_window(498, 4): rows 498..501 ({ids})')
    expect(S32(m.call(PSYMS['sba_songs_window'], a0=698, a1=4, a2=buf, count=1 << 30)) == 2 and S32(m.call(PSYMS['sba_songs_window'], a0=700, a1=4, a2=buf, count=1 << 30)) == 0
           and S32(m.call(PSYMS['sba_songs_window'], a0=0, a1=0, a2=buf, count=1 << 30)) == 0, 'a window is cut at the end; past the end and an empty window read 0')
    expect(S32(machine().call(PSYMS['sba_songs_window'], a0=0, a1=4, a2=buf, count=1 << 30)) == 0, 'no file: 0')


def queue_of(m):
    """(the paths, the ids, the names, the titles, the first index) of the queue the last play opened, or None."""
    if not getattr(m, 'played', None):
        return None
    rs = [rec(m, r) for r in m.played[0]]
    return rs


def play_setup(m, items):
    seed(m, 'al/al1.idx', 'track', items)
    ah = albums_rows(m, [alb(1)])
    return listing(m, LS_SONGS, deque_row(m, ah, 0))[0]


def playit(m, h, at, how=0, cls=0xf003, mode=0):
    m.played = None
    m.mode = mode
    r = call(m, F_PLAY, LIB, h, at, how, OPEN, cls)
    return r, queue_of(m)


def play(ctx):
    expect = ctx.expect
    m = machine()
    h = play_setup(m, [trk(i) for i in range(1, 8)])
    r, q = playit(m, h, 2)
    expect(r == 0 and q and [x['title'] for x in q] == [f'Song {i}' for i in range(1, 8)] and m.played[1] == 2, f'a row tap: the list in its own order, opened at the tapped track\'s index ({r}, {q and [x["title"] for x in q]}, {m.played and m.played[1]})')
    x = q[2]
    expect(x['path'] == Q('t3'), f'the queue record\'s REC_PATH names the song, no address and no login: {x["path"]}')
    expect((x['name'], x['title'], x['album'], x['artist'], x['track'], x['disc'], x['type'], x['cls']) == ('Song 3.flac', 'Song 3', 'An Album', 'An Artist', 3, 1, 8, 0), f'name, texts, numbers, type 8, class 0: {x}')
    ids = [S32(m.word(r_ + REC_ID)) for r_ in m.played[0]]
    expect(all(i <= -2 for i in ids) and len(set(ids)) == 7 and ids[2] == -((SA.fnv('t3') & 0x3fffffff) + 2), f'queue REC_IDs are the synthetic ids of sba_queue_note ({ids})')
    expect(m.read_cstr(m.call(PSYMS['sba_rec_track'], a0=ids[3] & 0xffffffff, count=2000000)) == 't4', 'sba_rec_track maps the queue id back to the track')
    # the playing marker: a queue record's id maps to the page's server id
    m.setword(pod.DATA['PLAY_QUEUE'][0], m.new_deque(m.played[0]))
    m.play_pos = 3
    expect(m.call(PSYMS['sbs_playing'], a0=m.cstr('t4'), count=2000000) == 1 and m.call(PSYMS['sbs_playing'], a0=m.cstr('t3'), count=2000000) == 0 and m.call(PSYMS['sbs_playing'], a0=m.cstr(''), count=2000000) == 0,
           'sbs_playing(id): the stock player is on the Navidrome track with that id')
    F_PLAYING = 40   # lib_src_t.playing, the last member (after complete at 36)
    expect([call(m, F_PLAYING, LIB, r_) for r_ in m.deques[h][:5]] == [0, 0, 0, 1, 0], 'lib_nd.playing(rec): the page row whose server id the player is on (row 3, id t4), not a REC_PATH compare')
    # Now Playing's Go to Album / artist: the playing track's album and artist as records of the source (patch/playmore.c opens the source's pages on them)
    def one(fn, at=3):
        hh = m.call(PSYMS[fn], a0=m.deques[m.word(pod.DATA['PLAY_QUEUE'][0])][at] if at is not None else 0, count=1 << 40)
        return rows(m, hh)[0] if hh else None, (rid(m, deque_row(m, hh, 0)) if hh else None)
    r_, i_ = one('sbs_queue_album')
    expect(r_ and i_ == 'al1' and r_['title'] == 'Album 1' and r_['artist'] == 'An Artist' and r_['year'] == 2001 and r_['meta'].split('\t')[:3] == ['a', 'cv-al1', 'r1'],
           f'sbs_queue_album: the cached album row of the track\'s album id ({i_}, {r_})')
    r_, i_ = one('sbs_queue_artist')
    expect(r_ and i_ == 'r1' and r_['title'] == 'An Artist', f'sbs_queue_artist: no Artists list yet, the row is the album\'s artist id and name ({i_}, {r_})')
    seed(m, 'artists.idx', 'artist', [dict(id='r0', name='Other', albums=1), dict(id='r1', name='An Artist (list)', cover='ar-r1', albums=2)])
    r_, i_ = one('sbs_queue_artist')
    expect(i_ == 'r1' and r_['title'] == 'An Artist (list)' and r_['meta'].split('\t')[:3] == ['r', 'ar-r1', '2'], f'with the Artists list: its row of that id (picture, album count) ({i_}, {r_})')
    # an album the sync does not have: a row made of what the queue and the player's record know; the artist by the track's artist name, or none
    del m.fs[f'{ND}/albums.idx']
    r_, i_ = one('sbs_queue_album')
    expect(r_ and i_ == 'al1' and r_['title'] == 'An Album' and r_['artist'] == 'An Artist' and r_['meta'].split('\t')[1] == 'cv-t4', f'no albums cache: the album row is the id with the player\'s texts and the track\'s cover ({i_}, {r_})')
    expect(one('sbs_queue_artist') == (None, None), 'no albums cache and no artist of that name in the list: no artist')
    seed(m, 'artists.idx', 'artist', [dict(id='r7', name='AN ARTIST', albums=1)])
    expect(one('sbs_queue_artist')[1] == 'r7', 'the Artists list\'s row of the track\'s artist name, without case')
    m.play_pos = -1
    expect(one('sbs_queue_album', None) == (None, None) and one('sbs_queue_artist', None) == (None, None), 'no record: no album, no artist')
    expect(m.call(PSYMS['sbs_playing'], a0=m.cstr('t4'), count=2000000) == 0, 'nothing playing: 0')
    expect(call(m, F_PLAYING, LIB, m.deques[h][3]) == 0, 'lib_nd.playing: nothing playing, 0')
    # Play and Shuffle set the mode; a row tap (LS_PLAY_KEEP) keeps it
    r, q = playit(m, h, 0, 1, mode=2)
    expect(r == 0 and m.mode == 0, f'Play starts in order ({m.mode})')
    r, q = playit(m, h, 0, 2)
    expect(m.mode == 0 and m.fs.get('/mnt/data/m1plus/playback-shuffle') == b'1\n', f'Shuffle turns the flag on over List play ({m.mode})')
    r, q = playit(m, h, 2, 0, mode=2)
    expect(r == 0 and m.mode == 2 and m.played[1] == 2, f'LS_PLAY_KEEP keeps the mode and opens at the tapped row ({m.mode}, {m.played and m.played[1]})')
    m.seed = 3
    r, q = playit(m, h, -1)
    expect(r == 0 and q and q[0]['title'].startswith('Song '), 'at -1 starts a random track')
    expect(playit(m, h, 99)[0] == -1 and playit(m, h, 7)[0] == -1, 'a position outside the list: -1')
    # the 500 cap
    m = machine()
    h = play_setup(m, [trk(i, track=i) for i in range(1, 101)])
    r, q = playit(m, h, 10)
    expect(r == 0 and len(q) == 100 and q[0]['title'] == 'Song 1' and q[-1]['title'] == 'Song 100' and m.played[1] == 10, f'a list of 100 is queued whole, opened at the tapped row ({len(q)})')
    m = machine()
    h = play_setup(m, [trk(i, track=i) for i in range(1, 601)])
    r, q = playit(m, h, 10)
    expect(r == 0 and len(q) == 500 and q[0]['title'] == 'Song 11' and q[-1]['title'] == 'Song 510' and m.played[1] == 0, f'a longer list gives a window of 500 tracks from the tapped one, opened at 0 ({len(q)})')
    r, q = playit(m, h, 590)
    expect(len(q) == 500 and q[0]['title'] == 'Song 101' and q[-1]['title'] == 'Song 600' and m.played[1] == 490 and q[490]['title'] == 'Song 591', 'near the end the window still holds 500 rows (it starts at count - 500) and opens at the tapped one')
    m.seed = 5
    r, q = playit(m, h, -1, 2)
    ts = [x['title'] for x in q]
    ns = [int(t.split()[1]) for t in ts]
    expect(r == 0 and len(q) == 500 and len(set(ts)) == 500, f'Shuffle on 600 queues 500 distinct tracks ({len(q)}, {len(set(ts))})')
    expect(any((b - a) % 600 != 1 for a, b in zip(ns, ns[1:])), f'and they are not one contiguous run ({ns[:12]})')
    m = machine()
    h = play_setup(m, [trk(i, track=i) for i in range(1, 13)])
    m.seed = 9
    r, q = playit(m, h, -1, 2)
    ts = [x['title'] for x in q]
    expect(r == 0 and len(q) == 12 and len(set(ts)) == 12, f'Shuffle on 12 queues all 12 once ({ts})')
    r, q = playit(m, h, 4)
    expect(r == 0 and [x['title'] for x in q] == [f'Song {i}' for i in range(1, 13)] and m.played[1] == 4, 'tapping row 5 of 12 queues the 12 in list order and opens at index 4')
    # Shuffle on every length 1..70: no hang (the stride search is bounded; count 6 has no coprime stride in 2..4), every row once up to the queue's size
    for n in range(1, 71):
        m = machine()
        h = play_setup(m, [trk(i, track=i) for i in range(1, n + 1)])
        m.seed = 11 + n
        r, q = playit(m, h, -1, 2)
        ts = [x['title'] for x in q] if q else []
        if not (r == 0 and len(ts) == n and len(set(ts)) == len(ts) and m.played[1] == 0):
            expect(False, f'Shuffle on {n} rows: {n} distinct tracks opened at 0 ({r}, {len(ts)}, {len(set(ts))})')
            break
    else:
        expect(True, 'Shuffle plays lists of every length 1..70 without hanging, with distinct rows')
    # a build that fails leaves the playing stream's map alone
    m = machine()
    h = play_setup(m, [trk(1), trk(2)])
    r, q = playit(m, h, 0)
    t1 = m.played[0][0]
    tid = S32(m.word(t1 + REC_ID))
    expect(m.read_cstr(m.call(PSYMS['sba_rec_track'], a0=tid & 0xffffffff, count=2000000)) == 't1', 'the first play noted its map')
    seed(m, 'al/al2.idx', 'track', [trk(7, album_id='al2')])
    h2 = listing(m, LS_SONGS, deque_row(m, albums_rows(m, [alb(1), alb(2)]), 1))[0]
    m.push_left = 0   # no memory for the queue
    r, q = playit(m, h2, 0)
    id7 = -((SA.fnv('t7') & 0x3fffffff) + 2) & 0xffffffff
    expect(r == -1 and m.read_cstr(m.call(PSYMS['sba_rec_track'], a0=tid & 0xffffffff, count=2000000)) == 't1'
           and m.read_cstr(m.call(PSYMS['sba_rec_track'], a0=id7, count=2000000)) == '', 'a failed build ("Can\'t play") leaves the playing queue\'s map in place, the new one is not kept')
    # DSD: skipped in the queue, a tapped one not on the card answers -2
    m = machine()
    h = play_setup(m, [trk(1), trk(2, suffix='dsf'), trk(3), trk(4, suffix='DFF'), trk(5)])
    r, q = playit(m, h, 0)
    expect(r == 0 and [x['title'] for x in q] == ['Song 1', 'Song 3', 'Song 5'], f'DSD tracks that are not downloaded are left out of the queue ({[x["title"] for x in q]})')
    r, q = playit(m, h, 4)
    expect(r == 0 and m.played[1] == 2 and q[2]['title'] == 'Song 5', f'the index is the tapped track\'s place among the rows that went in ({m.played and m.played[1]})')
    r, q = playit(m, h, 1)
    expect(r == -2 and q is None and not any(c[0] == 'toast' for c in m.calls), 'the tapped track is DSD and not on the card: -2, nothing starts, no message (the page asks)')
    # a downloaded track plays its local file, DSD included
    m = machine()
    ts = [SD.track('d1', 'One', 'flac'), SD.track('d2', 'Dsd Two', 'dsf')]
    dl_two_tracks(m, ts)
    h = play_setup(m, [trk(1, id='d1', title='One', suffix='flac'), trk(2, id='d2', title='Dsd Two', suffix='dsf'), trk(3)])
    r, q = playit(m, h, 0)
    f1, f2 = f'{SD.MUSIC}/{SD.name_of(ts[0])}', f'{SD.MUSIC}/{SD.name_of(ts[1])}'
    expect(r == 0 and [x['path'] for x in q][:2] == [f1, f2] and q[0]['name'] == '03 One.flac' and q[2]['path'] == Q('t3'),
           f'a downloaded track is queued as its local file (the DSD one too); the rest stream: {[x["path"][:50] for x in q]}')
    r, q = playit(m, h, 1)
    expect(r == 0 and q[1]['path'] == f2 and m.played[1] == 1, 'a downloaded DSD track plays when tapped')
    # offline: only downloaded tracks are queued; a tapped one that is not says so
    m.wifi = -1
    r, q = playit(m, h, 0)
    expect(r == 0 and [x['path'] for x in q] == [f1, f2], 'Wi-Fi off: the downloaded tracks play, the streams are left out')
    r, q = playit(m, h, 2)
    expect(r == -1 and q is None and any(c[0] == 'toast' and c[1] == 'Connect to Wi-Fi first' for c in m.calls), 'Wi-Fi off and the tapped track is not downloaded: "Connect to Wi-Fi first", nothing starts')
    # the Play pill (LS_PLAY_ORDER) is not a row: it starts at the first row that can play
    m = machine()
    dl_two_tracks(m, ts)
    h = play_setup(m, [trk(3, track=1), trk(1, id='d1', title='One', suffix='flac', track=2), trk(2, id='d2', title='Dsd Two', suffix='dsf', track=3)])
    m.wifi = -1
    m.calls = []
    r, q = playit(m, h, 0, 1)
    expect(r == 0 and [x['path'] for x in q] == [f1, f2] and m.played[1] == 0 and not any(c[0] == 'toast' for c in m.calls), f'Play with Wi-Fi off and the first track not on the card: the downloaded ones play from the first of them, no message ({r})')
    r, q = playit(m, h, 0, 0, mode=2)
    expect(r == -1 and q is None and m.mode == 2, f'a tap on that first row still refuses without skipping or changing the mode ({r}, {m.mode})')
    m = machine()
    h = play_setup(m, [trk(1, suffix='dsf'), trk(2), trk(3)])
    r, q = playit(m, h, 0, 1)
    expect(r == 0 and [x['title'] for x in q] == ['Song 2', 'Song 3'] and m.played[1] == 0, 'Play on a list whose first track is DSD and not on the card: it starts at the next one, no question')
    r, q = playit(m, h, 0, 0, mode=2)
    expect(r == -2 and q is None and m.mode == 2, f'a tap on an undownloaded DSD row still asks (-2) without skipping or changing the mode ({r}, {m.mode})')
    m = machine()
    h = play_setup(m, [trk(1, suffix='dsf'), trk(2, suffix='dsf')])
    expect(playit(m, h, 0, 1)[0] == -2, 'Play with nothing that can play: the first row\'s own answer (DSD: -2, the page asks)')
    # a page copy of the list plays too (the records carry their own data)
    m = machine()
    h = play_setup(m, [trk(1, cover='mf-x'), trk(2)])
    copy = m.new_deque(list(m.deques[h]))
    r, q = playit(m, copy, 0)
    expect(r == 0 and len(q) == 2, 'a list handed back as the page holds it plays')
    cover = f'{SA.COVERS}/{SA.fnv("cv-al1"):08x}-320.jpg'
    m.put(cover, SA.JPEG)
    expect(m.read_cstr(m.call(PSYMS['sba_now_cover'], a0=m.played[0][0], count=2000000)) == cover, 'Now Playing\'s cover map is filled from the records (the playing track\'s album cover file, not its own mf-x)')


def dl_two_tracks(m, ts):
    m.dirs.add('/mnt/mmc/.m1plus/subsonic')
    lines = ['M1PLUS-DL 1']
    for t in ts:
        name = SD.name_of(t)
        m.put(f'{SD.MUSIC}/{name}', b'abc')
        lines.append('\t'.join(f'{k}={v}' for k, v in (('i', t['id']), ('t', t['title']), ('a', t['artist']), ('b', t['album']), ('p', name), ('w', 3), ('x', t['suffix']), ('c', t['cover']), ('n', t['album_id']),
                                                              ('l', t['seconds']), ('k', t['track']), ('d', t['disc']), ('y', t['year']), ('s', t['size']), ('r', t['bitrate']), ('h', t['sample_rate']), ('q', t['bit_depth']),
                                                              ('e', t['created']), ('f', t['starred']))))
    m.put(SD.IDX, ('\n'.join(lines) + '\n').encode())


def extras(ctx):
    expect = ctx.expect
    m = machine()
    items = [trk(1, starred=1), trk(2, suffix='dsf', album_id='zz'), trk(3, cover='', album_id='zz')]   # (r2 and r3: an album that is not in albums.idx, so their own cover ids count)
    h = play_setup(m, items)
    r1, r2, r3 = (m.deques[h][i] for i in range(3))
    # seconds
    expect([call(m, F_SECONDS, LIB, r) for r in (r1, r2)] == [101, 102] and call(m, F_SECONDS, LIB, 0) == 0, 'seconds: the track\'s length from the record')
    ah = listing(m, LS_ALBUMS)[0]
    expect(call(m, F_SECONDS, LIB, deque_row(m, ah, 0)) == 600, 'seconds of an album row: the album\'s')
    # gen
    g0 = call(m, F_GEN, LIB)
    expect(g0 == (SA.call(m, 'sba_gen') + m.call(PSYMS['sba_dl_gen'], count=100000)) & 0xffffffff, 'gen is sba_gen + sba_dl_gen')
    m.curl_site = quiet_site(getAlbum={'body': SA.ok_json(album={'id': 'al1', 'song': [{'id': 't1', 'title': 'A'}]})})
    SA.run_one(m, 'sba_fetch_album', 'al1')
    g1 = call(m, F_GEN, LIB)
    expect(g1 != g0, 'gen moves when a request finishes')
    m2 = machine(site=SD.server(machine()))
    guard_ok(m2)
    g0 = call(m2, F_GEN, LIB)
    r, th = SD.add(m2, SD.track('d9', 'Nine'))
    expect(r == 0 and call(m2, F_GEN, LIB) != g0, 'and when a download is queued')
    # cover
    path = f'{SA.COVERS}/{SA.fnv("cv-al1"):08x}-320.jpg'
    m.put(path, SA.JPEG)
    buf = m.alloc(256)
    expect(call(m, F_COVER, LIB, r1, 0, buf, 256) == 1 and m.read_cstr(buf) == path, f'cover: a track shows its album\'s file (cv-al1, not its own cv-t1) -> 1 and its path ({m.read_cstr(buf)})')
    m.put(f'{SA.COVERS}/{SA.fnv("cv-t2"):08x}-320.jpg', b'')
    expect(call(m, F_COVER, LIB, r2, 0, buf, 256) == -1, 'an empty marker file (the server has no art): -1')
    expect(call(m, F_COVER, LIB, r3, 0, buf, 256) == -1, 'a track with no cover id (and an album that is not known): -1')
    m.fs.pop(path)
    expect(call(m, F_COVER, LIB, r1, 0, buf, 256) == 0 and SA.state(m, SA.K['COVER'], 'cv-al1')[0] == SA.ST['LOAD'] and SA.state(m, SA.K['COVER'], 'cv-t1')[0] == SA.ST['NONE'], 'a cover not on the card: 0 and the ALBUM\'s cover is queued, not the track\'s own')
    SA.drain(m, m.thread)
    expect(call(m, F_COVER, LIB, r1, 0, buf, 256) == -1, 'the request failed (the scripted server has no picture): -1, not asked again')
    m.wifi = -1
    arow = deque_row(m, ah, 0)
    expect(call(m, F_COVER, LIB, arow, 0, buf, 256) == -1, 'Wi-Fi off and no file: -1 (nothing to poll for)')
    m.wifi = 4
    # an artist row: its own picture (getArtists' coverArt id, an ar- id), the file by that id, never an album's
    seed(m, 'artists.idx', 'artist', [dict(id='r1', name='With Picture', cover='ar-r1', albums=2), dict(id='r2', name='No Id', cover='', albums=1), dict(id='r3', name='No Art', cover='ar-r3', albums=1), dict(id='r4', name='Not Yet', cover='ar-r4', albums=1)])
    ah2, ars, _ = listing(m, LS_ARTISTS)
    apath = f'{SA.COVERS}/{SA.fnv("ar-r1"):08x}-320.jpg'
    m.put(apath, SA.JPEG)
    m.put(f'{SA.COVERS}/{SA.fnv("ar-r3"):08x}-320.jpg', b'')
    ar_ = [deque_row(m, ah2, i) for i in range(4)]
    expect(call(m, F_COVER, LIB, ar_[0], 0, buf, 256) == 1 and m.read_cstr(buf) == apath, 'an artist with a picture file: 1 and the path')
    expect(call(m, F_COVER, LIB, ar_[1], 0, buf, 256) == -1 and call(m, F_COVER, LIB, ar_[2], 0, buf, 256) == -1, 'an artist with no coverArt id, or whose file is the empty marker: -1 (the placeholder)')
    expect(call(m, F_COVER, LIB, ar_[3], 0, buf, 256) == 0 and SA.state(m, SA.K['COVER'], 'ar-r4')[0] == SA.ST['LOAD'], 'an artist whose picture is not on the card: 0 and that picture is queued')
    # row extras
    out = m.alloc(20)

    def rowx(r):
        call(m, F_ROW, LIB, r, out)
        return tuple(S32(m.word(out + 4 * i)) for i in range(5))   # dl, pct, dsd, fav, offline
    expect(rowx(r1) == (0, 0, 0, 1, 0) and rowx(r2) == (0, 0, 1, 0, 0), f'row: favourite and DSD flags ({rowx(r1)} {rowx(r2)})')
    m.wifi = -1
    expect(rowx(r1)[4] == 1, 'row: not downloaded and no Wi-Fi: offline')
    m.wifi = 4
    expect(rowx(deque_row(m, ah, 0)) == (0, 0, 0, 0, 0), 'row: an album row has no extras')
    # downloaded / waiting / active
    m = machine()
    dl_two_tracks(m, [SD.track('t1', 'Song 1', 'flac')])
    h = play_setup(m, [trk(1), trk(2)])
    r1, r2 = m.deques[h][0], m.deques[h][1]
    m.wifi = -1
    expect(rowx(r1) == (3, 0, 0, 0, 0), f'row: a downloaded track is DONE and not offline even without Wi-Fi ({rowx(r1)})')
    m.wifi = 4
    m.curl_site = SD.server(m)
    guard_ok(m)
    r, th = SD.add(m, SD.track('t2', 'Song 2'))
    expect(r == 0 and rowx(r2)[0] == 1, 'row: a queued download is WAIT')
    seen = []
    base = m.curl_site
    m.curl_site = lambda url, o: dict(base(url, o), xfer=lambda u, s, tt: seen.append(rowx_nested(m, r2)))
    SD.work(m, th)
    pcts = [x for x in seen if x[0] == 2]
    vals = [p[1] for p in pcts if p[1] >= 0]
    expect(pcts and pcts[0][1] in (-1, 0) and vals == sorted(vals) and vals[-1] >= 90 and vals[-1] <= 100, f'row: an active download is ACTIVE; the percent is -1 until the size is known, then grows to the end ({vals[::max(1, len(vals) // 8)]})')
    expect(rowx(r2)[0] == 3, 'and DONE after')
    # actions
    m = machine(site=quiet_site(star={'body': SA.ok_json()}, unstar={'body': SA.ok_json()}))
    h = play_setup(m, [trk(1), trk(2, starred=1)])
    SA.seed(m, f'{ND}/starred.idx', 'track', [dict(id='t2', starred=1)])   # (Favorites is the truth for a heart: the starred track is in it)
    r1, r2 = m.deques[h][0], m.deques[h][1]
    m.thread = None
    expect(call(m, F_ACT, LIB, r1, ACT_FAVORITE) == 0 and m.thread is not None, 'Favorite on a track: sba_star asked, 0')
    SA.drain(m, m.thread)
    expect(m.curl_site.views()[-1] == 'star' and m.curl_site.query()['id'] == 't1', 'star.view for the track')
    expect(any(r[0] == 't1' for r in SA.read_rows(m, f'{ND}/starred.idx', 'track')), 'the starred list gained the track')
    m.thread = None
    expect(call(m, F_ACT, LIB, r2, ACT_UNFAVORITE) == 0, 'Undo Favorite on a favourite track unstars')
    SA.drain(m, m.thread)
    expect(m.curl_site.views()[-1] == 'unstar', 'unstar.view')
    # the wish travels with the action: a stale cache row (starred on the server by another client, the album file still says 0) must not flip it
    m.thread = None
    expect(call(m, F_ACT, LIB, r1, ACT_UNFAVORITE) == 0, 'Undo Favorite on a row the cache holds unstarred')
    SA.drain(m, m.thread)
    expect(m.curl_site.views()[-1] == 'unstar' and m.curl_site.query()['id'] == 't1', 'sends unstar, not a toggle of the cached flag')
    m.thread = None
    expect(call(m, F_ACT, LIB, r2, ACT_FAVORITE) == 0, 'Favorite on a row the cache holds starred')
    SA.drain(m, m.thread)
    expect(m.curl_site.views()[-1] == 'star' and m.curl_site.query()['id'] == 't2', 'sends star, not a toggle of the cached flag')
    m.wifi = -1
    expect(call(m, F_ACT, LIB, r1, ACT_FAVORITE) == SA.R['NOWIFI'] and any(c[0] == 'toast' and c[1] == 'Connect to Wi-Fi first' for c in m.calls), 'Wi-Fi off: the reason is shown and returned')
    m.wifi = 4
    guard_ok(m)
    m.curl_site = SD.server(m)
    m.thread = None
    expect(call(m, F_ACT, LIB, r1, ACT_DOWNLOAD) == 0 and m.thread is not None, 'Download: the track is queued')
    SD.work(m, m.thread)
    expect(SD.state(m, 't1')[0] == SD.DL['DONE'], 'and downloaded')
    rows_ = SD.listing(m)
    expect(rows_ and rows_[0]['id'] == 't1' and rows_[0]['size'] == 5001 and rows_[0]['bitrate'] == 900, f'the manifest has the whole row, the sizes from the cached album file ({rows_})')
    expect(call(m, F_ACT, LIB, r1, ACT_DELETE) == 0 and SD.state(m, 't1')[0] == SD.DL['NONE'], 'Delete download: the file and the manifest row go')
    expect(call(m, F_ACT, LIB, r1, 99) == -1 and call(m, F_ACT, LIB, 0, ACT_DOWNLOAD) == -1, 'an unknown action or no record: -1')


def rowx_nested(m, r):
    out = m.alloc(20)
    m.nested(member(m, F_ROW), LIB, r, out)
    return tuple(S32(m.word(out + 4 * i)) for i in range(5))


def guard_ok(m):
    SD.guard(m, 0)


F_QUEUE_ROW = 44   # lib_src_t.queue_row, the last member
ACT_CANCEL_DL = 4


def sheet(ctx):
    """The row sheet's source side (ND-14): queue_row (the stream address or the local file as a queue record whose id the queue map knows, nothing for an offline or DSD row), the map growing past a
    play's 64, Cancel Download through act, the DSD confirm (text, Download, Cancel, a long title) and the random Shuffle start that skips an undownloaded DSD row."""
    expect = ctx.expect
    m = machine()
    h = play_setup(m, [trk(1), trk(2, suffix='dsf', size=182_400_000), trk(3)])
    r1, r2, r3 = (m.deques[h][i] for i in range(3))

    def queue_row(r):
        m.calls = []
        q = call(m, F_QUEUE_ROW, LIB, r) & 0xffffffff
        return q, rows(m, q) if q else []
    q, rs = queue_row(r1)
    x = rs[0] if rs else {}
    expect(len(rs) == 1 and x['path'] == Q('t1') and (x['name'], x['title'], x['album'], x['artist'], x['track'], x['type'], x['cls']) == ('Song 1.flac', 'Song 1', 'An Album', 'An Artist', 1, 8, 0), f'queue_row: the song\'s queue path and the texts of the row: {x}')
    expect(x['id'] <= -2 and m.read_cstr(m.call(PSYMS['sba_rec_track'], a0=x['id'] & 0xffffffff, count=2000000)) == 't1' and not any(c[0] == 'toast' for c in m.calls),
           f'its REC_ID is the map\'s synthetic id (the playing marker and Now Playing\'s cover find the track): {x.get("id")}')
    q2, rs2 = queue_row(r1)
    expect(rs2 and rs2[0]['id'] == x['id'], 'the same track queued again keeps its id')
    # the map grows past what a play noted (64 entries of room for a short list) and keeps the play's ids
    m2 = machine()
    items = [trk(i) for i in range(1, 91)]
    h2 = play_setup(m2, items)
    h1 = m2.alloc(16); m2.deques[h1] = m2.deques[h2][:64]
    r, q = playit(m2, h1, 0)
    before = [S32(m2.word(r_ + REC_ID)) for r_ in m2.played[0]]
    ids = []
    for i in range(64, 90):
        qh = call(m2, F_QUEUE_ROW, LIB, m2.deques[h2][i]) & 0xffffffff
        ids.append(S32(m2.word(m2.deques[qh][0] + REC_ID)) if qh else None)
    ok = len(before) == 64 and all(i is not None for i in ids) and len(set(ids + before)) == 64 + 26
    expect(ok and all(m2.read_cstr(m2.call(PSYMS['sba_rec_track'], a0=i & 0xffffffff, count=2000000)) == f't{k + 65}' for k, i in enumerate(ids))
           and m2.read_cstr(m2.call(PSYMS['sba_rec_track'], a0=before[5] & 0xffffffff, count=2000000)) == 't6', 'Play Next / After add to the map past the 64 of a play: every id resolves, the play\'s too, no two alike')
    # DSD and offline
    q, rs = queue_row(r2)
    expect(q == 0 and any(c[0] == 'toast' and c[1] == 'Connect to Wi-Fi first' for c in m.calls), 'an undownloaded DSD row cannot be queued (the page asks to download first): nothing, the toast')
    m.wifi = -1
    q, rs = queue_row(r1)
    expect(q == 0 and [c[1] for c in m.calls if c[0] == 'toast'] == ['Connect to Wi-Fi first'], 'offline and not downloaded: nothing queued, "Connect to Wi-Fi first"')
    # a downloaded track queues its local file, offline too, DSD included
    m = machine()
    ts = [SD.track('d1', 'One', 'flac'), SD.track('d2', 'Dsd Two', 'dsf')]
    dl_two_tracks(m, ts)
    h = play_setup(m, [trk(1, id='d1', title='One', suffix='flac'), trk(2, id='d2', title='Dsd Two', suffix='dsf')])
    m.wifi = -1
    for k in (0, 1):
        q, rs = queue_row(m.deques[h][k])
        f = f'{SD.MUSIC}/{SD.name_of(ts[k])}'
        expect(rs and rs[0]['path'] == f and rs[0]['name'] == f.rsplit('/', 1)[1] and not any(c[0] == 'toast' for c in m.calls), f'a downloaded track queues its local file even offline ({rs and rs[0]["path"]})')
    # Cancel Download: a waiting download leaves the queue
    m = machine()
    h = play_setup(m, [trk(1), trk(2)])
    r1 = m.deques[h][0]
    guard_ok(m)
    m.curl_site = SD.server(m)
    m.thread = None
    expect(call(m, F_ACT, LIB, r1, ACT_DOWNLOAD) == 0 and SD.state(m, 't1')[0] == SD.DL['WAIT'], 'Download queues the track (waiting)')
    expect(call(m, F_ACT, LIB, r1, ACT_CANCEL_DL) == 0 and SD.state(m, 't1')[0] == SD.DL['NONE'], 'Cancel Download takes a waiting track out of the queue')
    expect(call(m, F_ACT, LIB, 0, ACT_CANCEL_DL) == -1, 'Cancel Download without a record: -1')
    mc = machine(); SD.guard(mc, 0)
    hc = play_setup(mc, [trk(1), trk(2)])
    call(mc, F_ACT, LIB, deque_row(mc, hc, 0), ACT_DOWNLOAD); call(mc, F_ACT, LIB, deque_row(mc, hc, 1), ACT_DOWNLOAD)
    SD.take(mc)
    mc.fail.add(('write', SD.QUEUE)); mc.fail.add(('read', SD.QUEUE))
    r = call(mc, F_ACT, LIB, deque_row(mc, hc, 1), ACT_CANCEL_DL)
    quiet = [c[1] for c in mc.calls if c[0] == 'toast']
    SD.take(mc)
    call(mc, F_GEN, LIB)
    expect(S32(r) == 0 and quiet == [] and [c[1] for c in mc.calls if c[0] == 'toast'] == ['Storage unavailable'] and SD.state(mc, 't2')[0] == SD.DL['NONE'],
           f'a cancel the card does not take: the download stops, and once the worker has found out a toast says the card is the trouble ({r}, {quiet})')
    # the DSD confirm
    DSD = lambda m_, h_, at: S32(m_.call(PSYMS['ls_dsd_confirm'], a0=LIB, a1=h_, a2=at & 0xffffffff, count=1 << 30))
    m = machine()
    h = play_setup(m, [trk(1), trk(2, suffix='dsf', size=182_400_000), trk(3, suffix='dsf', title='T' * 90, size=0)])
    guard_ok(m)
    m.curl_site = SD.server(m)
    m.confirm_yes = False
    m.calls = []
    ret = DSD(m, h, 1)
    ask = list(c for c in m.calls if c[0] == 'confirm')
    timers = [c for c in m.calls if c[0] == 'timer_add']
    expect(ret == 0 and not SD.state(m, 't2')[0], 'Cancel: nothing is downloaded')
    expect(len(ask) == 1 and ask[0][1] == 'Download to Play?\nDSD tracks play from the card. Song 2, 182 MB.' and ask[0][2] == O['CONFIRM_KIND_WRAP'], f'the text: the title, the track and its size in MB ({[a[1:] for a in ask]})')
    expect(any(c[2] == 10 for c in timers), f'the buttons are relabelled by a timer ({timers})')
    m.confirm_yes = True
    m.thread = None
    expect(DSD(m, h, 1) == 1 and SD.state(m, 't2')[0] == SD.DL['WAIT'], 'Download: the file is queued through the source (waiting)')
    m.calls = []
    m.confirm_yes = False
    DSD(m, h, 2)
    ask = [c for c in m.calls if c[0] == 'confirm']
    expect(len(ask) == 1 and '...' in ask[0][1] and len(ask[0][1]) < 120 and ', ? MB.' in ask[0][1], f'a long title is cut with an ellipsis, an unknown size is "?" ({ask[0][1]!r})')
    m.calls = []
    expect(DSD(m, h, 7) == 0 and DSD(m, 0, 0) == 0 and not [c for c in m.calls if c[0] == 'confirm'], 'a row outside the list or no list: 0 and no dialog')
    # a random Shuffle start never lands on an undownloaded DSD file while something else can play; when nothing can, -2 and the confirm asks for the row that was picked
    m = machine()
    h = play_setup(m, [trk(1, suffix='dsf'), trk(2), trk(3, suffix='dsf'), trk(4)])
    starts = set()
    for seed_ in range(8):
        m.seed = seed_
        r, q = playit(m, h, -1)
        starts.add(q[0]['title'] if r == 0 and q else r)
    expect(starts <= {'Song 2', 'Song 4'} and starts, f'a random start skips the DSD rows ({starts})')
    m = machine()
    h = play_setup(m, [trk(1, suffix='dsf'), trk(2, suffix='flac', id='t2')])
    m.wifi = -1
    m.seed = 1
    r, q = playit(m, h, -1)
    expect(r == -1 and not q, 'offline with nothing downloaded: a random start is refused (-1)')
    m = machine()
    h = play_setup(m, [trk(1, suffix='dsf'), trk(2, suffix='dsf')])
    m.seed = 1
    r, q = playit(m, h, -1)
    m.confirm_yes = False
    m.calls = []
    DSD(m, h, -1)
    ask = [c for c in m.calls if c[0] == 'confirm']
    expect(r == -2 and len(ask) == 1 and 'Song 2' in ask[0][1], f'only DSD rows: Shuffle answers -2 and the confirm is for the row it picked ({r}, {[a[1] for a in ask]})')


def awake(ctx):
    """Keep awake: reset_poweroptions_timer(1, 1, 0) from the keep-awake tick only while a Navidrome stream is playing (status 2)."""
    expect = ctx.expect
    m = machine()
    h = play_setup(m, [trk(i) for i in range(1, 4)])
    m.calls = []
    r, q = playit(m, h, 0)
    expect(r == 0 and sum(1 for c in m.calls if c[0] == 'timer_add' and c[1] == PSYMS['nl_awake_tick']) == 1, 'a play arms the keep-awake timer once')
    m.calls = []
    playit(m, h, 1)
    m.setword(pod.DATA['PLAY_QUEUE'][0], m.new_deque(m.played[0]))
    m.play_pos = 0
    tick = lambda: (m.call(PSYMS['nl_awake_tick'], a0=0, count=2000000), len([c for c in m.calls if c[0] == 'reset_poweroptions_timer']))
    m.clock += 60000
    m.calls = []
    m.status = 2
    r, n = tick()
    expect(r == O['RET_REPEAT'] and [c for c in m.calls if c[0] == 'reset_poweroptions_timer'] == [('reset_poweroptions_timer', 1, 1, 0)], f'a stream playing: reset_poweroptions_timer(1, 1, 0) and the timer goes on ({r})')
    m.calls = []
    m.status = 3
    r, n = tick()
    expect(r == O['RET_REPEAT'] and n == 0, 'paused: no call, the timer stays')
    m.status = 1
    r, n = tick()
    expect(r == 0 and n == 0, 'stopped after the grace: no call, the timer ends')
    # a download running keeps the device awake too, and a queued download arms the timer
    m = machine()
    h = play_setup(m, [trk(1)])
    SD.guard(m, 0)
    m.curl_site = SD.server(m)
    m.calls = []
    m.thread = None
    r = call(m, F_ACT, LIB, deque_row(m, h, 0), ACT_DOWNLOAD)
    expect(r == 0 and sum(1 for c in m.calls if c[0] == 'timer_add' and c[1] == PSYMS['nl_awake_tick']) == 1, 'a queued download arms the keep-awake timer')
    m.status = 1
    m.play_pos = -1
    m.clock += 60000
    m.calls = []
    r, n = tick()
    expect(r == O['RET_REPEAT'] and [c for c in m.calls if c[0] == 'reset_poweroptions_timer'] == [('reset_poweroptions_timer', 1, 1, 0)], f'a download running, nothing playing: the call is made and the timer goes on ({r})')
    SD.work(m, m.thread)
    m.calls = []
    r, n = tick()
    expect(r == 0 and n == 0, 'the download finished and nothing plays: no call, the timer ends')
    # a downloaded (local) track playing: no call
    m = machine()
    ts = [SD.track('d1', 'One', 'flac')]
    dl_two_tracks(m, ts)
    h = play_setup(m, [trk(1, id='d1', title='One', suffix='flac'), trk(2)])
    playit(m, h, 0)
    m.setword(pod.DATA['PLAY_QUEUE'][0], m.new_deque(m.played[0]))
    m.play_pos = 0; m.status = 2; m.clock += 60000; m.calls = []
    r, n = tick()
    expect(r == O['RET_REPEAT'] and n == 0, 'a downloaded file playing: no call (the queue is ours, the timer stays for the next track)')
    m.play_pos = 1; m.calls = []
    r, n = tick()
    expect(r == O['RET_REPEAT'] and n == 1, 'the next track streams: one call')
    # another source's track playing: no call, the timer ends
    stock = m.alloc(0x58)
    m.setword(stock + REC_ID, 5); m.setword(stock + REC_PATH, m.cstr('/mnt/mmc/x.flac'))
    m.setword(pod.DATA['PLAY_QUEUE'][0], m.new_deque([stock]))
    m.play_pos = 0; m.calls = []
    r, n = tick()
    expect(r == 0 and n == 0, 'a stock track playing: no call, the timer ends')


def messages(ctx):
    """sbs_message: one short line for each failure; a download that failed is toasted once, by the page's gen read; a refused request names its cause."""
    expect = ctx.expect
    m = machine()
    msg = lambda code, status=0: m.read_cstr(m.call(PSYMS['sbs_message'], a0=code, a1=status, count=2000000))
    R = SA.R
    want = {'NOCONF': 'Add a server first', 'NOWIFI': 'Connect to Wi-Fi first', 'NOCLOCK': 'Set the date and time first', 'CERT': 'Server certificate not trusted', 'NOCERT': 'Server certificate not trusted',
            'AUTH': 'Incorrect username or password', 'NOTFOUND': 'Song not found on the server', 'NOTAUDIO': 'Unexpected server response', 'STORAGE': 'Storage unavailable',
            'CARDFULL': 'Card is full', 'WRITE': 'Write failed', 'QFULL': 'Queue is full', 'MEM': 'Not enough memory', 'NET': 'Download interrupted', 'PARSE': "Can't connect to the server"}
    bad = {k: msg(R[k]) for k, v in want.items() if msg(R[k]) != v}
    expect(not bad, f'every failure code has its own words ({bad})')
    req = lambda code, status=0: m.read_cstr(m.call(PSYMS['sbs_request_message'], a0=code, a1=status, count=2000000))
    expect(req(R['NET']) == "Can't connect to the server" and req(R['HTTP'], 503) == 'Server error 503' and req(R['NOWIFI']) == 'Connect to Wi-Fi first', 'a request\'s SBA_NET is "Can\'t connect to the server"; the other codes read as for a download')
    expect(msg(R['HTTP'], 503) == 'Server error 503' and msg(R['HTTP'], 0) == 'Server error', 'an HTTP error shows its status when there is one')
    # a download that failed is toasted once by the next gen read, as the cause says
    t = SD.track('f1', 'Failing')
    SD.guard(m, 0)
    m.curl_site = lambda url, o: (SD.reply_head(m, o, 503), dict(rc=22, code=503, body=b'', length=0))[1]
    r, th = SD.add(m, t); SD.work(m, th)
    m.calls = []
    call(m, F_GEN, LIB)
    expect([c[1] for c in m.calls if c[0] == 'toast'] == ['Server error 503'], f'the failed download is told on the page: {[c[1] for c in m.calls if c[0] == "toast"]}')
    m.calls = []
    call(m, F_GEN, LIB)
    expect(not [c for c in m.calls if c[0] == 'toast'], 'and only once')
    # a refused download request says why
    m = machine(); SD.guard(m, 0)
    h = play_setup(m, [trk(1)])
    m.free_mb = 20
    m.calls = []
    r = call(m, F_ACT, LIB, deque_row(m, h, 0), ACT_DOWNLOAD)
    expect(r == R['CARDFULL'] and [c[1] for c in m.calls if c[0] == 'toast'] == ['Card is full'], 'a card with no room: "Card is full" (not "Storage unavailable")')
    m = machine(); SD.guard(m, 0)
    m.put(SD.QUEUE, ''.join(f'i=q{k}\tt=q{k}\tx=flac\tp=\n' for k in range(1024)).encode())   # (the queue the card kept: all 1024 places taken)
    h = play_setup(m, [trk(i) for i in range(1, 4)])
    m.thread = None
    rs = [call(m, F_ACT, LIB, deque_row(m, h, i), ACT_DOWNLOAD) for i in range(2)]
    q = [c[1] for c in m.calls if c[0] == 'toast']
    expect(rs == [R['QFULL']] * 2 and q and set(q) == {'Download queue is full'}, f'a full download queue says "Download queue is full" ({set(q)})')
    m = machine(); SD.guard(m, 0)
    h = play_setup(m, [trk(1)])
    m.card_mounted = False
    m.calls = []
    r = call(m, F_ACT, LIB, deque_row(m, h, 0), ACT_DOWNLOAD)
    expect(r == R['STORAGE'] and [c[1] for c in m.calls if c[0] == 'toast'] == ['Storage unavailable'], 'no card: "Storage unavailable"')


def queue_star(ctx):
    """A queue record (what the player holds, Now Playing's star) is a track of the source too: row reads its favourite flag from the cache, act toggles the server favourite
    (sbs_track through the queue map), for a streamed and a downloaded record alike; the queue map keeps the album id and the suffix for it."""
    expect = ctx.expect
    m = machine(site=quiet_site(star={'body': SA.ok_json()}, unstar={'body': SA.ok_json()}))
    h = play_setup(m, [trk(1), trk(2, starred=1), trk(3, id='t3', album_id='')])
    SA.seed(m, f'{ND}/starred.idx', 'track', [dict(id='t2', starred=1)])
    r, q = playit(m, h, 0)
    q1, q2, q3 = m.played[0]
    out = m.alloc(20)

    def rowq(r_):
        call(m, F_ROW, LIB, r_, out)
        return tuple(S32(m.word(out + 4 * i)) for i in range(5))
    expect(r == 0 and rowq(q1)[3] == 0 and rowq(q2)[3] == 1, f'row on a queue record: the favourite flag is the cache\'s ({rowq(q1)} {rowq(q2)})')
    expect(rowq(q1)[2] == 0 and rowq(q1)[0] == 0, 'row on a queue record: the suffix and the download state are the map\'s and the manifest\'s')
    m.thread = None
    expect(call(m, F_ACT, LIB, q1, ACT_FAVORITE) == 0 and m.thread is not None, 'Favorite on a queue record: sba_star asked, 0')
    SA.drain(m, m.thread)
    expect(m.curl_site.views()[-1] == 'star' and m.curl_site.query()['id'] == 't1' and rowq(q1)[3] == 1, 'star.view for the record\'s track, and the record reads starred now')
    m.thread = None
    expect(call(m, F_ACT, LIB, q2, ACT_UNFAVORITE) == 0, 'Undo Favorite on a starred queue record unstars')
    SA.drain(m, m.thread)
    expect(m.curl_site.views()[-1] == 'unstar' and m.curl_site.query()['id'] == 't2' and rowq(q2)[3] == 0, 'unstar.view, and the record reads unstarred')
    expect(not any(q_['path'].startswith('nd://') for q_ in queue_of(m)), 'the queue records keep their stream addresses (the source never rewrites them)')
    # a track listed without an album: the Favorites list says whether it is starred
    seed(m, 'starred.idx', 'track', [trk(3, id='t3', album_id='', starred=1)])
    expect(rowq(q3)[3] == 1, 'a queue record with no album row: starred when the Favorites list has it')
    # a record that is not the source's
    local = m.alloc(0x60)
    m.u.mem_write(local, bytes(0x60))
    m.setword(local + REC_TYPE, 8)
    m.setword(local + REC_ID, 7)
    expect(rowq(local) == (0, 0, 0, 0, 0) and call(m, F_ACT, LIB, local, ACT_FAVORITE) == -1, 'a local record: no extras, and Favorite is not ours (-1)')
    # a downloaded track plays its local file; its record is the source's track all the same
    m = machine(site=quiet_site(star={'body': SA.ok_json()}, unstar={'body': SA.ok_json()}))
    dl_two_tracks(m, [SD.track('d1', 'One', 'flac')])
    h = play_setup(m, [trk(1, id='d1', title='One', suffix='flac', starred=1)])
    r, q = playit(m, h, 0)
    d1 = m.played[0][0]
    out = m.alloc(20)
    expect(q[0]['path'].startswith(SD.MUSIC) and rowq(d1)[0] == 3 and rowq(d1)[3] == 1, f'a downloaded queue record: DONE, and its favourite flag is the cache\'s ({rowq(d1)})')
    m.thread = None
    expect(call(m, F_ACT, LIB, d1, ACT_UNFAVORITE) == 0 and m.curl_site.views() is not None, 'Undo Favorite on the downloaded record is the server\'s too')
    SA.drain(m, m.thread)
    expect(m.curl_site.views()[-1] == 'unstar' and m.curl_site.query()['id'] == 'd1', 'unstar.view for the downloaded track')


def trackcover(ctx):
    """A server track shows its ALBUM's cover file (the one the Background fill fetched), docs/modules/subsonic.md "Cache and requests": Navidrome gives a song with embedded art its own coverArt id ("mf-..."),
    which must not cost one more file per song. Song rows (cover), the play queue (sba_rec_cover: Now Playing, Queue, mini bar, vinyl, bigcover), Get Info and a playlist's mosaic."""
    expect = ctx.expect
    site = quiet_site(getCoverArt={'body': SA.JPEG})
    m = machine(site=site)
    m.wifi = 4
    mf = lambda i: f'mf-t{i}_66aa'
    items = [trk(1, cover=mf(1)), trk(2, cover=mf(2)), trk(3, cover=mf(3)), trk(4, cover=mf(4), album_id='zz'), trk(5, cover=mf(5), album_id=''), trk(6, cover=mf(6), album_id='al3'), trk(7, cover='', album_id='zz')]
    seed(m, 'al/al1.idx', 'track', items)
    ah = albums_rows(m, [alb(1, cover='al-al1_5f'), alb(2, cover='al-al2_5f'), alb(3, cover='')])
    h = listing(m, LS_SONGS, deque_row(m, ah, 0))[0]
    r = [m.deques[h][i] for i in range(len(items))]
    buf = m.alloc(256)
    file = lambda cover: f'{SA.COVERS}/{SA.fnv(cover):08x}-320.jpg'
    asked = lambda: [site.query(i)['id'] for i, v in enumerate(site.views()) if v == 'getCoverArt']

    def cover(rec): return call(m, F_COVER, LIB, rec, 0, buf, 256)

    def rec_cover(rec): return SA.call(m, 'sba_rec_cover', rec, buf, 256)
    # nothing cached: a song row asks for its album's cover and only that, whatever its own id
    m.thread = None
    expect(cover(r[0]) == 0 and m.thread, 'a song row whose album cover is not cached: 0, asked for')
    SA.drain(m, m.thread)
    expect(asked() == ['al-al1_5f'] and SA.state(m, SA.K['COVER'], mf(1))[0] == SA.ST['NONE'], f'the request is the ALBUM\'s cover id, not the song\'s own mf- id ({asked()})')
    # the album's file is there (the Background fill): every song of the album answers 1 with it, no further request
    n0 = len(site.urls)
    got = [(cover(x), m.read_cstr(buf)) for x in (r[0], r[1], r[2])]
    expect(got == [(1, file('al-al1_5f'))] * 3 and len(site.urls) == n0, f'songs 1..3 (own covers {mf(1)}..{mf(3)}) all answer the album\'s file and nothing is requested ({got})')
    # the play queue: Now Playing, the Queue page, the mini bar, vinyl and the big cover page all read sba_rec_cover on the queue record
    q = playit(m, h, 0)[1]
    recs = m.played[0]
    got = [(rec_cover(x), m.read_cstr(buf)) for x in recs[:3]]
    expect(len(q) >= 3 and got == [(1, file('al-al1_5f'))] * 3 and len(site.urls) == n0, f'queue records of the album: 1 with the album\'s file, no request ({got})')
    expect(m.read_cstr(m.call(PSYMS['sba_now_cover'], a0=recs[1], count=2000000)) == file('al-al1_5f'), 'Now Playing (sba_now_cover) shows the album\'s file too')
    # an unknown album, no album id, an album with no coverArt: the song's own cover
    m.thread = None
    expect(cover(r[3]) == 0 and SA.state(m, SA.K['COVER'], mf(4))[0] == SA.ST['LOAD'], 'a song of an album that is not in albums.idx: its own cover is asked for')
    SA.drain(m, m.thread)
    m.thread = None
    expect(cover(r[4]) == 0 and SA.state(m, SA.K['COVER'], mf(5))[0] == SA.ST['LOAD'] and cover(r[6]) == -1, 'no album id: its own cover; an unknown album and no cover id at all: -1')
    SA.drain(m, m.thread)
    m.thread = None
    expect(rec_cover(recs[5]) == 0 and SA.state(m, SA.K['COVER'], mf(6))[0] == SA.ST['LOAD'], 'an album with no coverArt: the song\'s own cover (the queue record too)')
    SA.drain(m, m.thread)
    # an album the server has no picture for: -1 for its songs, and their own covers are not tried
    m.put(file('al-al2_5f'), b'')
    seed(m, 'al/al2.idx', 'track', [trk(8, cover=mf(8), album_id='al2')])
    h2 = listing(m, LS_SONGS, deque_row(m, ah, 1))[0]
    n1 = len(site.urls)
    expect(cover(m.deques[h2][0]) == -1 and len(site.urls) == n1 and SA.state(m, SA.K['COVER'], mf(8))[0] == SA.ST['NONE'], 'an album with an empty marker (no art): -1, no request for the song\'s id')
    # Get Info reads the album's file and never asks
    t = SA.call(m, 'sba_track_cover', 'al1', mf(1), buf, 256, 0)
    expect(t == 1 and m.read_cstr(buf) == file('al-al1_5f'), 'sba_track_cover without ask (Get Info): the album\'s file')
    # a playlist's mosaic: the songs of one album make one quadrant, not one per song
    key = m.alloc(16)
    n = m.call(PSYMS['sbs_mosaic_keys'], a0=LIB, a1=h, a2=key, a3=0, count=1 << 30)
    expect(n == 1 and m.word(key) == SA.fnv('al-al1_5f'), f'a playlist of songs of one album: one mosaic file, the album\'s ({n}, {m.word(key):08x})')


def dl_setup(items, on_card=()):
    """(machine, the page's list of these tracks), some of them on the card already."""
    m = machine(); guard_ok(m)
    m.install_libcstl()
    if on_card: dl_two_tracks(m, [SD.track(i, i, 'flac') for i in on_card])
    h = play_setup(m, items)
    m.curl_site = SD.server(m)
    return m, h


def own_rows(m, h):
    """A list with its own copies of h's records."""
    rows = [m.alloc(REC_SIZE) for _ in m.deques[h]]
    for new, old in zip(rows, m.deques[h]): m.u.mem_write(new, bytes(m.u.mem_read(old, REC_SIZE)))
    return m.new_deque(rows)


def dlalbum(ctx):
    """Download Album / Playlist (LS_ACT_DOWNLOAD_ALL, rec = the page's list): the tracks not on the card and not queued are queued in list order with one toast; the four outcomes."""
    expect = ctx.expect
    R = SA.R
    # a mixed album: d1 on the card, t3 already waiting, a DSD track included
    m, h = dl_setup([trk(1, id='d1', title='d1', suffix='flac'), trk(2), trk(3), trk(4), trk(5, suffix='dsf')], on_card=('d1',))
    m.thread = None
    expect(call(m, F_ACT, LIB, deque_row(m, h, 2), ACT_DOWNLOAD) == 0, 'a track queued on its own first')
    th = m.thread
    m.calls = []
    r = call(m, F_ACT, LIB, h, ACT_DOWNLOAD_ALL)
    expect(r == 0 and toasts(m) == ['Downloading 3 songs'], f'three tracks queued (the card one and the queued one skipped, the DSD one included): one toast ({r}, {toasts(m)})')
    expect([SD.state(m, i)[0] for i in ('d1', 't2', 't3', 't4', 't5')] == [SD.DL['DONE'], SD.DL['WAIT'], SD.DL['WAIT'], SD.DL['WAIT'], SD.DL['WAIT']], 'all but the card one wait')
    reqs = [c[1] for c in SD.work(m, th) if c[0] == 'curl_perform' and '/getLyrics' not in c[1]]
    ids = [u.split('id=')[1].split('&')[0] for u in reqs]
    expect(ids == ['t3', 't2', 't4', 't5'], f'in list order after the one already waiting ({ids})')
    # one new track: the singular toast and the keep-awake timer
    m, h = dl_setup([trk(1), trk(2, id='d1', title='d1', suffix='flac')], on_card=('d1',))
    m.calls = []
    r = call(m, F_ACT, LIB, h, ACT_DOWNLOAD_ALL)
    expect(r == 0 and toasts(m) == ['Downloading 1 song'] and sum(1 for c in m.calls if c[0] == 'timer_add' and c[1] == PSYMS['nl_awake_tick']) == 1, f'one track: "Downloading 1 song", the keep-awake timer armed once ({toasts(m)})')
    # nothing to do
    m, h = dl_setup([trk(1, id='d1', title='d1', suffix='flac'), trk(2)], on_card=('d1',))
    call(m, F_ACT, LIB, deque_row(m, h, 1), ACT_DOWNLOAD)
    m.calls = []
    r = call(m, F_ACT, LIB, h, ACT_DOWNLOAD_ALL)
    expect(r == 0 and toasts(m) == ['Already downloaded'] and not any(c[0] == 'timer_add' for c in m.calls), f'all on the card or queued: "Already downloaded" ({toasts(m)})')
    # a guard refuses the first
    m, h = dl_setup([trk(1), trk(2)])
    SD.guard(m, R['NOWIFI'])
    m.calls = []
    r = call(m, F_ACT, LIB, h, ACT_DOWNLOAD_ALL)
    expect(r == R['NOWIFI'] and toasts(m) == ['Connect to Wi-Fi first'] and SD.state(m, 't1')[0] == SD.DL['NONE'] and SD.state(m, 't2')[0] == SD.DL['NONE'], f'no Wi-Fi: its message, nothing queued ({toasts(m)})')
    m, h = dl_setup([trk(1)])
    m.card_mounted = False
    m.calls = []
    r = call(m, F_ACT, LIB, h, ACT_DOWNLOAD_ALL)
    expect(r == R['STORAGE'] and toasts(m) == ['Storage unavailable'], f'no card: its message ({toasts(m)})')
    # the queue fills
    m, h = dl_setup([trk(i) for i in range(1, 17)])
    m.calls = []
    r = call(m, F_ACT, LIB, h, ACT_DOWNLOAD_ALL)
    said = toasts(m)
    states = [SD.state(m, f't{i}')[0] for i in range(1, 17)]
    expect(r == 0 and said == ['Downloading 16 songs'] and states == [SD.DL['WAIT']] * 16, f'an album of 16: all of them wait ({r}, {said})')
    m, h = dl_setup([trk(i) for i in range(1, 5)])
    m.put(SD.QUEUE, ''.join(f'i=q{k}\tt=q{k}\tx=flac\tp=\n' for k in range(1022)).encode())   # (two places left of the 1024)
    m.calls = []
    r = call(m, F_ACT, LIB, h, ACT_DOWNLOAD_ALL)
    said = toasts(m)
    states = [SD.state(m, f't{i}')[0] for i in range(1, 5)]
    expect(r == R['QFULL'] and said == ['Downloading 2, queue full'] and states == [SD.DL['WAIT']] * 2 + [SD.DL['NONE']] * 2, f'a full queue: the 2 that fit wait, one toast "Downloading 2, queue full" ({r}, {said}, {states})')
    expect(call(m, F_ACT, LIB, 0, ACT_DOWNLOAD_ALL) == -1, 'no list: -1')
    # already-downloaded / waiting tracks are skipped in memory without reading any album index (al/<id>.idx)
    m, h = dl_setup([trk(1, id='d1', title='d1', album_id='al1'), trk(2, album_id='al1')], on_card=('d1',))
    call(m, F_ACT, LIB, deque_row(m, h, 1), ACT_DOWNLOAD)
    m.calls = []
    r = call(m, F_ACT, LIB, h, ACT_DOWNLOAD_ALL)
    al_opens = [c for c in m.calls if c[0] == 'open' and '/al/' in c[1]]
    expect(r == 0 and toasts(m) == ['Already downloaded'] and not al_opens,
           f'already downloaded/queued skips al/<id>.idx reads ({al_opens}, {toasts(m)})')


def dl_states(m, n): return [SD.state(m, f't{i}')[0] for i in range(1, n + 1)]


def dl_tick(m):
    """One UI tick of the running batch: (its answer, the toasts)."""
    m.calls = []
    rc = m.call(PSYMS['nl_dl_tick'], a0=0, count=1 << 30)
    return rc, toasts(m)


def dl_rest(m):
    """The batch's ticks to its end: the answer and the toasts of the last."""
    for _ in range(200):
        last = dl_tick(m)
        if last[0] == O['RET_OK']: break
    return last


def dlbatch(ctx):
    """A list of more than NL_DL_STEP tracks: the rest is queued on the UI ticks, with one toast at the end."""
    expect = ctx.expect
    R = SA.R
    WAIT, NONE = SD.DL['WAIT'], SD.DL['NONE']
    # the first 16 on the tap, the rest across UI ticks on an owned copy, one toast at the end
    m, h = dl_setup([trk(i) for i in range(1, 37)])
    m.calls = []
    r = call(m, F_ACT, LIB, h, ACT_DOWNLOAD_ALL)
    dl_timers = [c for c in m.calls if c[0] == 'timer_add' and c[1] == PSYMS['nl_dl_tick']]
    said = toasts(m)
    m.deques.pop(h, None)   # caller page closes/refreshes while batch runs
    expect(r == 0 and not said and len(dl_timers) == 1 and dl_states(m, 36) == [WAIT] * 16 + [NONE] * 20, f'36 tracks: 16 on the tap, 20 left, no toast yet ({r}, {said}, {len(dl_timers)})')
    rc = dl_tick(m)
    expect(rc == (O['RET_REPEAT'], []) and dl_states(m, 36) == [WAIT] * 32 + [NONE] * 4, f'the first tick queues 16 more and repeats ({rc})')
    rc = dl_tick(m)
    expect(rc == (O['RET_OK'], ['Downloading 36 songs']) and dl_states(m, 36) == [WAIT] * 36, f'the last tick queues the 4 left, with one toast ({rc})')
    # queue fills on a deferred tick: stops cleanly and reports the total queued across ticks
    m, h = dl_setup([trk(i) for i in range(1, 31)])
    m.put(SD.QUEUE, ''.join(f'i=q{k}\tt=q{k}\tx=flac\tp=\n' for k in range(1003)).encode())   # 21 slots left
    m.calls = []
    r = call(m, F_ACT, LIB, h, ACT_DOWNLOAD_ALL)
    expect(r == 0 and not toasts(m), f'21 slots left: the first 16 queue, the rest is deferred ({r}, {toasts(m)})')
    rc = dl_tick(m)
    expect(rc == (O['RET_OK'], ['Downloading 21, queue full']) and dl_states(m, 30) == [WAIT] * 21 + [NONE] * 9, f'a tick that fills the queue says how many fit ({rc})')
    # mid-batch refusal (e.g. Wi-Fi drops on a deferred tick) stops and shows the refusal reason
    m, h = dl_setup([trk(i) for i in range(1, 31)])
    call(m, F_ACT, LIB, h, ACT_DOWNLOAD_ALL)
    SD.guard(m, R['NOWIFI'])
    rc = dl_tick(m)
    expect(rc == (O['RET_OK'], ['Connect to Wi-Fi first']), f'mid-batch Wi-Fi loss reports refusal instead of misleading success ({rc})')


def dlcost(ctx):
    """What one tap may do on a long list: album files read, records copied."""
    expect = ctx.expect
    def pushes(m): return sum(c[0] == '_deque_push_back' for c in m.calls)
    def reads(m): return sum(c[0] == 'open' and '/al/' in c[1] for c in m.calls)
    for size, want in ((1, 16), (12, 2)):   # (tracks of one album in a row)
        m, h = dl_setup([trk(i, album_id=f'al{(i - 1) // size}') for i in range(1, 61)])
        for a in range((60 + size - 1) // size):
            seed(m, f'al/al{a}.idx', 'track', [trk(i, album_id=f'al{a}') for i in range(a * size + 1, min(60, a * size + size) + 1)])
        m.calls = []
        call(m, F_ACT, LIB, h, ACT_DOWNLOAD_ALL)
        expect(reads(m) == want and pushes(m) == 44, f'{size} of an album in a row: the 16 tracks of a tap read {want} album files ({reads(m)}, {pushes(m)})')
        page = own_rows(m, h)
        for _ in range(3):
            m.calls, heap = [], m.heap
            r = call(m, F_ACT, LIB, page, ACT_DOWNLOAD_ALL)
            expect(r == 0 and not pushes(m) and not reads(m) and m.heap == heap, f'the same list again: nothing is copied or read ({r}, {pushes(m)}, {reads(m)}, {m.heap - heap})')
        rc = dl_rest(m)
        expect(rc == (O['RET_OK'], ['Downloading 60 songs']) and dl_states(m, 60) == [SD.DL['WAIT']] * 60, f'and all 60 are queued once ({rc})')
    # more tracks than the download queue has places: the copy stops there, and the toast says the queue is full
    m, h = dl_setup([trk(i) for i in range(1, 1101)])
    m.calls = []
    call(m, F_ACT, LIB, h, ACT_DOWNLOAD_ALL)
    n = pushes(m)
    m.calls = []
    call(m, F_ACT, LIB, own_rows(m, h), ACT_DOWNLOAD_ALL)
    again, rc = pushes(m), dl_rest(m)
    expect(n == 1024 and again == 0 and rc == (O['RET_OK'], ['Downloading 1024, queue full']), f'1100 tracks: 1024 copies at the most, however often it is tapped ({n}, {again}, {rc})')
    # the queue empties while the batch runs: the tracks that were left out are still told
    m, h = dl_setup([trk(i) for i in range(1, 1101)])
    call(m, F_ACT, LIB, h, ACT_DOWNLOAD_ALL)
    m.call(PSYMS['sba_dl_cancel_all'], count=1 << 40)
    rc = dl_rest(m)
    expect(rc[0] == O['RET_OK'] and rc[1] == ['Downloading 1040, queue full'], f'places came free meanwhile: the 60 left out are not dropped in silence ({rc})')


def dlrepeat(ctx):
    """A playlist that has its songs more than once: each is held and queued once, and the copies take no places."""
    expect = ctx.expect
    songs = [*range(1, 529)] + [*range(17, 529)] + [529]
    m, h = dl_setup([trk(i) for i in songs])
    m.calls = []
    call(m, F_ACT, LIB, h, ACT_DOWNLOAD_ALL)
    n = sum(c[0] == '_deque_push_back' for c in m.calls)
    rc = dl_rest(m)
    expect(n == 513 and rc == (O['RET_OK'], ['Downloading 529 songs']) and dl_states(m, 529) == [SD.DL['WAIT']] * 529, f'{len(songs)} rows of 529 songs: all 529 are queued, none is copied twice ({n}, {rc})')


def dlheld(ctx):
    """The records a running batch holds: never more than the download queue has places, those already queued or cancelled given back when more join."""
    expect = ctx.expect
    def add(m, items): call(m, F_ACT, LIB, m.new_deque(items), ACT_DOWNLOAD_ALL)

    def start(m, items):
        """Download All on these records; the batch's list."""
        m.calls = []
        add(m, items)
        return m.deques[next(c[1] for c in m.calls if c[0] == '_deque_push_back')]
    def ids(m, held): return [rec(m, r)['path'] for r in held]
    for bound in (True, False):   # (False: libcstl is not the pinned one, nothing can be popped)
        m, h = dl_setup([trk(i) for i in range(1, 1101)])
        m.install_libcstl(bound)
        every = list(m.deques[h])
        held = start(m, every[:1040])
        sizes = [len(held)]
        for k in range(3):
            dl_tick(m)
            add(m, every[1040 + 16 * k:1056 + 16 * k])
            sizes.append(len(held))
        want = [f'nd://t{i}' for i in range(65, 1089)]
        expect(sizes == [1024] * 4 and (not bound or ids(m, held) == want), f'16 more after each tick, {"popped" if bound else "no pop"}: 1024 records at the most, in order ({sizes})')
        rc = dl_rest(m)
        expect(rc[0] == O['RET_OK'] and dl_states(m, 1024) == [SD.DL['WAIT']] * 1024, f'the queue takes its 1024 ({rc})')
    # a full batch: one of its tracks cancelled gives its place back, to itself or to another
    for again in (1000, 1041):
        m, h = dl_setup([trk(i) for i in range(1, 1042)])
        every = list(m.deques[h])
        held = start(m, every[:1040])
        row = m.new_deque([every[999]])
        r = (call(m, F_ACT, LIB, deque_row(m, row, 0), ACT_DOWNLOAD), call(m, F_ACT, LIB, deque_row(m, row, 0), ACT_CANCEL_DL))
        add(m, [every[again - 1]])
        want = [f'nd://t{i}' for i in range(17, 1041) if i != 1000] + [f'nd://t{again}']
        expect(r == (0, 0) and len(held) == 1024 and ids(m, held) == want, f'the cancelled track\'s place is free for t{again} ({r}, {len(held)}, {ids(m, held)[-1]})')


def dljoin(ctx):
    """While a batch runs: Clear, another Download All, and Cancel Download on one track."""
    expect = ctx.expect
    WAIT, NONE = SD.DL['WAIT'], SD.DL['NONE']
    # Cancel All while a batch is deferred stops the batch timer and emits no toast
    m, h = dl_setup([trk(i) for i in range(1, 51)])
    call(m, F_ACT, LIB, h, ACT_DOWNLOAD_ALL)
    m.calls = []
    call(m, F_ACT, LIB, 0, ACT_CANCEL_ALL_DL)
    stopped = any(c[0] == 'timer_remove' for c in m.calls)
    rc = dl_tick(m)
    expect(stopped and rc == (O['RET_OK'], []), f'Clear cancels deferred download batch cleanly ({stopped}, {rc})')
    # starting download B while A is mid-batch appends B without dropping A and reports combined count
    m = machine(); guard_ok(m)
    seed(m, 'al/al1.idx', 'track', [trk(i, album_id='al1') for i in range(1, 27)])
    seed(m, 'al/al2.idx', 'track', [trk(i, album_id='al2') for i in range(101, 111)])
    ah = albums_rows(m, [alb(1), alb(2)])
    ha = listing(m, LS_SONGS, deque_row(m, ah, 0))[0]
    hb = listing(m, LS_SONGS, deque_row(m, ah, 1))[0]
    m.curl_site = SD.server(m)
    call(m, F_ACT, LIB, ha, ACT_DOWNLOAD_ALL)
    m.calls = []
    rb = call(m, F_ACT, LIB, hb, ACT_DOWNLOAD_ALL)
    expect(rb == 0 and not toasts(m) and not any(c[0] == 'timer_remove' for c in m.calls), f'downloading B while A is deferred appends without restarting timer ({rb}, {toasts(m)})')
    rc = dl_tick(m)
    expect(rc == (O['RET_REPEAT'], []), f'first tick queues A\'s 10 + 6 of B ({rc})')
    rc = dl_tick(m)
    expect(rc == (O['RET_OK'], ['Downloading 36 songs']) and all(SD.state(m, f't{i}')[0] == WAIT for i in (*range(1, 27), *range(101, 111))), f'both A and B finish with combined toast ({rc})')
    # a track of the batch downloaded and cancelled on its own stays cancelled; Download on the list takes it in again
    for again in (False, True):
        m, h = dl_setup([trk(i) for i in range(1, 51)])
        call(m, F_ACT, LIB, h, ACT_DOWNLOAD_ALL)
        page = own_rows(m, h)   # (the harness's push shares the record, the player's copies it)
        row = deque_row(m, page, 44)
        r = (call(m, F_ACT, LIB, row, ACT_DOWNLOAD), call(m, F_ACT, LIB, row, ACT_CANCEL_DL))
        if again: call(m, F_ACT, LIB, page, ACT_DOWNLOAD_ALL)
        rc = dl_rest(m)
        want = [WAIT] * 44 + [WAIT if again else NONE] + [WAIT] * 5
        expect(r == (0, 0) and rc[0] == O['RET_OK'] and dl_states(m, 50) == want, f'Cancel Download on a track the batch still holds: {"asked for again, it is queued" if again else "it is not queued"} ({r}, {rc})')


def dlmemory(ctx):
    """No memory, or no timer, for the rest of a long list."""
    expect = ctx.expect
    R = SA.R
    WAIT, NONE = SD.DL['WAIT'], SD.DL['NONE']
    # no memory for the rest of the list, or no timer for it: the first 16 wait and the toast says why the others do not
    for attr in ('deque_fail', 'timer_fail'):
        m, h = dl_setup([trk(i) for i in range(1, 31)])
        setattr(m, attr, True)
        m.calls = []
        r = call(m, F_ACT, LIB, h, ACT_DOWNLOAD_ALL)
        said = toasts(m)
        expect(r == R['MEM'] and said == ['Not enough memory'] and dl_states(m, 30) == [WAIT] * 16 + [NONE] * 14, f'{attr}: the 14 tracks left are not dropped in silence ({r}, {said})')
        setattr(m, attr, False)
        m.calls = []
        r = call(m, F_ACT, LIB, h, ACT_DOWNLOAD_ALL)
        expect(r == 0 and toasts(m) == ['Downloading 14 songs'], f'{attr}: a second tap queues the 14 ({r}, {toasts(m)})')
    # memory that runs out while the rest is copied, on the first tap and on one that joins a running batch: what was copied is queued, then the same message
    for joins in (0, 1):
        m, h = dl_setup([trk(i) for i in range(1, 61)])
        if joins:
            part = m.new_deque(m.deques[h][:30])
            call(m, F_ACT, LIB, part, ACT_DOWNLOAD_ALL)
        m.push_left = 5
        m.calls = []
        r = call(m, F_ACT, LIB, h, ACT_DOWNLOAD_ALL)
        expect(r == 0 and not toasts(m), f'a short copy still defers ({joins}, {r}, {toasts(m)})')
        rc = dl_rest(m)
        n = dl_states(m, 60).count(WAIT)
        expect(rc == (O['RET_OK'], ['Not enough memory']) and n == (35 if joins else 21), f'a short copy ends with its message ({joins}, {rc}, {n})')
    # no memory for the set of the batch's ids, on the first tap and on one that joins
    for joins in (0, 1):
        m, h = dl_setup([trk(i) for i in range(1, 61)])
        if joins: call(m, F_ACT, LIB, m.new_deque(m.deques[h][:30]), ACT_DOWNLOAD_ALL)
        m.calloc_fail_size = 4096
        m.calls = []
        r = call(m, F_ACT, LIB, h, ACT_DOWNLOAD_ALL)
        said = dl_rest(m)[1] if joins else toasts(m)
        n = dl_states(m, 60).count(WAIT)
        expect(r == (0 if joins else R['MEM']) and said == ['Not enough memory'] and n == (30 if joins else 16), f'no set of ids: nothing more is copied, and it is said ({joins}, {r}, {said}, {n})')


def scrobble(ctx):
    """A server track that played for half its length (or four minutes) is reported to the server once: scrobble.view from the keep-awake tick."""
    expect = ctx.expect
    m = machine(); SD.guard(m, 0)
    h = play_setup(m, [trk(1), trk(2), trk(3), trk(4, seconds=0), trk(5, seconds=3000)])   # (101, 102 and 103 s; no length; 50 minutes)
    playit(m, h, 0)
    m.setword(pod.DATA['PLAY_QUEUE'][0], m.new_deque(m.played[0]))
    m.play_pos, m.status = 0, 2
    urls = []
    m.curl_site = lambda url, o: (urls.append(url), {'body': SA.ok_json()})[1]
    m.put(f'{ND}/covers/{SA.fnv("cv-al1"):08x}-320.jpg', b'')
    for i in range(1, 6): cached(m, f't{i}'); m.put(f'{ND}/lyrics/t{i}.lrc', b'')   # nothing to fetch beside the reports

    def tick(ms=1000, n=1):
        for _ in range(n):
            m.clock += ms
            m.thread = None
            m.call(PSYMS['nl_awake_tick'], a0=0, count=2000000)
            if m.thread: m.call(m.thread[0], a0=m.thread[1], count=1 << 40)
    g0 = m.call(PSYMS['sba_gen'], count=2000000)
    tick()          # the tick that first sees the track counts nothing
    tick(n=50)      # 50 s of 101
    expect(urls == [], 'under half the track: nothing is sent')
    tick()
    expect(len(urls) == 1 and '/rest/scrobble.view?' in urls[0] and '&id=t1' in urls[0] and urls[0].endswith('&submission=true'), f'half the track played: one scrobble.view for it, a submission ({urls})')
    expect(m.call(PSYMS['sba_gen'], count=2000000) == g0, 'no list moves for it (the pages do not read again)')
    tick(n=60)
    expect(len(urls) == 1, 'the same play is reported once')
    # paused time does not count
    m.play_pos = 1; del urls[:]
    tick(); tick(n=20)
    m.status = 3; tick(100000); tick(n=5)
    m.status = 2; tick(); tick(n=30)
    expect(urls == [], 'the next track, 50 s played around a long pause: not yet')
    tick()
    expect(len(urls) == 1 and '&id=t2' in urls[0], '51 s played: reported')
    # a tick that comes late (the UI thread was busy) loses nothing
    m.play_pos = 0; del urls[:]
    tick(); tick(60000)
    expect(len(urls) == 1 and '&id=t1' in urls[0], 'the first track again is a new play; one late tick a minute on counts the minute')
    # no Wi-Fi: tried again while it plays
    m.play_pos = 2; del urls[:]
    m.wifi = -1
    tick(); tick(n=70)
    expect(urls == [], 'no Wi-Fi: nothing goes out')
    m.wifi = 4
    tick()
    expect(len(urls) == 1 and '&id=t3' in urls[0], 'Wi-Fi back while it still plays: reported then')
    # four minutes for a long track or one of unknown length
    for pos, name in ((3, 'no length'), (4, 'a 50 minute track')):
        m.play_pos = pos; del urls[:]
        tick(); tick(n=239)
        none = urls == []
        tick()
        expect(none and len(urls) == 1 and f'&id=t{pos + 1}' in urls[0], f'{name}: reported after four minutes')
    # a local track is nobody's play
    m.play_pos = -1; del urls[:]
    tick(n=300)
    expect(urls == [], 'nothing of ours playing: nothing is sent')


def playrecord(ctx):
    """Stock's play history (add_playrecord: recentplay / oftenplay) never takes a stream address: the call-site hook sbs_play_record (tools/pod.py PLAYREC_SITE, payload hook 28)."""
    expect = ctx.expect
    stock_demo = stock_demo_bytes()
    built = built_demo_bytes()
    w = lambda b, a: struct.unpack_from('<I', b, pod.fileoff(b, a))[0]
    site = pod.PLAYREC_SITE
    expect(site == 0x4cec38 and w(stock_demo, site) == 0x0320f809 and w(built, site) >> 26 == 3 and (w(built, site) & 0x3ffffff) << 2 == PSYMS['sbs_play_record'],
           'the build replaced stock\'s `jalr t9` (add_playrecord) in on_wm_idle_status by `jal sbs_play_record`')
    expect(all(w(stock_demo, a) == old and (a == site or w(built, a) == old) for a, old, _ in pod.PLAYREC_PINS) and pod.FUNCTIONS['add_playrecord'][2] == 0x4f01d0,
           'every pinned word is stock\'s in the stock demo and unchanged in the build, but the site (the delay slot is a nop, the result is not read)')
    expect(MANIFEST['hook_playrecord'] == {'addr': site, 'target': PSYMS['sbs_play_record']}, 'the manifest records the hook')

    def run(path, kill=False, pos=0):
        m = machine()
        if kill: m.present.add('/mnt/mmc/m1plus-off')
        rec = m.alloc(0x58)
        m.setword(rec + REC_ID, -77 & 0xffffffff); m.setword(rec + REC_PATH, m.cstr(path))
        m.setword(pod.DATA['PLAY_QUEUE'][0], m.new_deque([rec]))
        m.play_pos = pos
        r = m.call(PSYMS['sbs_play_record'], count=2000000)
        n = m.calls.count(('add_playrecord',))
        assert r == (7 if n else 0), r   # stock's answer is passed on
        return n
    expect(run('ndq://t1') == 0, 'a streamed song: stock\'s writer is not called, so neither recentplay nor oftenplay gets a dead row')
    expect(run('/mnt/mmc/Subsonic/Artist/Album/01 Song.flac') == 1, 'a downloaded track is a file: stock\'s call, as for any card track')
    expect(run('/mnt/mmc/Music/a.flac') == 1 and run('', pos=-1) == 1, 'a card track, and nothing playing: stock\'s call (it does its own checks)')
    expect(run('ndq://t1', kill=True) == 1, '/mnt/mmc/m1plus-off: stock\'s call whatever plays')


AUDIO = f'{ND}/audio'
STREAM = 'http://nd.example:4533/rest/stream.view?'


def stem_of(tid, url='http://nd.example:4533', user='alice'):
    """A cached song's file name without its extension (patch/sbcache.c sbc_stem)."""
    h1 = h2 = None
    for seed in (2166136261, None):
        h = seed if seed else ~h1 & 0xffffffff
        for b in (f'{url}\n{user}\n{tid}\n').encode(): h = (h ^ b) * 16777619 & 0xffffffff
        if h1 is None: h1 = h
        else: h2 = h
    return f'{h1:08x}{h2:08x}'


def cached(m, *tids, ext='flac', data=b'x' * 5000):
    for t in tids:
        m.put(f'{AUDIO}/{stem_of(t)}.{ext}', data)
        m.listing.setdefault(AUDIO, []).append((f'{stem_of(t)}.{ext}', 8))


def on_queue(m, tracks, pos=0, wifi=4):
    """The tracks played as a list, as the player then holds them."""
    h = play_setup(m, tracks)
    was, m.wifi = m.wifi, 4
    r, q = playit(m, h, pos)
    m.wifi = wifi if wifi is not None else was
    assert r == 0, (r, m.calls[-12:])
    m.setword(pod.DATA['PLAY_QUEUE'][0], m.new_deque(m.played[0]))
    m.play_pos = pos
    return m.played[0]


def start(m, kind='sbc_start_player'):
    """The player's start: (what stock was given for the path, the record's path afterwards)."""
    tramp, sent, orig = PSYMS['stock_start_player_trampoline'], [], m._hook
    playing = m.word(m.deques[m.word(pod.DATA['PLAY_QUEUE'][0])][m.play_pos] + REC_PATH) if m.play_pos >= 0 else 0

    def hook(u, address, size, d):
        if address == tramp:
            r = m.deques[m.word(pod.DATA['PLAY_QUEUE'][0])][m.play_pos]
            sent.append(m.read_cstr(m.word(r + REC_PATH)))
            u.reg_write(UC_MIPS_REG_V0, 1); u.reg_write(UC_MIPS_REG_PC, u.reg_read(UC_MIPS_REG_RA)); return
        return orig(u, address, size, d)
    m._hook = hook
    m.handlers[tramp] = 'stock_start'
    try:
        rv = m.call(PSYMS[kind], a0=tramp, count=1 << 40)
    finally:
        m._hook = orig
    r = m.deques[m.word(pod.DATA['PLAY_QUEUE'][0])][m.play_pos]
    assert rv == 1 and m.word(r + REC_PATH) == playing, 'stock\'s result, and the record has its own path again'
    return sent


def stream(ctx):
    """A server song starts from a download, the cache or the server, whichever is there then; the record in the queue never changes."""
    expect = ctx.expect
    m = machine()
    on_queue(m, [trk(1), trk(2)])
    s = start(m)
    expect(len(s) == 1 and s[0].startswith(STREAM) and 'id=t1' in s[0] and 'format=raw' in s[0] and 'secret' not in s[0], f'nothing on the card: stock gets the stream address ({s})')
    m = machine(); cached(m, 't1')
    on_queue(m, [trk(1), trk(2)])
    expect(start(m) == [f'{AUDIO}/{stem_of("t1")}.flac'], 'a cached song: its file')
    m.fs.pop(f'{AUDIO}/{stem_of("t1")}.flac')
    expect(start(m)[0].startswith(STREAM) and m.call(PSYMS['sbc_has'], a0=m.cstr('t1'), count=1 << 40) == 0, 'deleted by hand: the server again, and it does not count as cached')
    m = machine(); cached(m, 't1', ext='mp3')
    on_queue(m, [trk(1)])
    expect(start(m)[0].startswith(STREAM), 'a file of another type is not the song\'s')
    m = machine(); cached(m, 'd1')
    ts = [SD.track('d1', 'One', 'flac')]
    on_queue(m, [trk(1, id='d1', title='One', suffix='flac'), trk(2)])
    m.curl_site = SD.server(m)
    SA.drain(m, SD.add(m, ts[0])[1])
    expect(start(m) == [f'{SD.MUSIC}/{SD.name_of(ts[0])}'], 'downloaded after it was queued: the downloaded file, before the cached one')
    m = machine()
    on_queue(m, [trk(1)], wifi=0)
    s = start(m)
    expect(s == [f'{AUDIO}/none.mp3'] and s[0] not in m.fs, f'no Wi-Fi and no file: a path that is not there, which hciplayer reports as a missing file ({s})')
    m = machine()
    on_queue(m, [trk(1)])
    m.call(PSYMS['sba_conf_clear'], count=1 << 40)
    s = start(m)
    expect(len(s) == 1 and s[0].startswith('/mnt/mmc/') and s[0] not in m.fs, f'signed out with the queue still there: the same ({s})')
    m = machine(); on_queue(m, [trk(1)])
    rec_ = m.deques[m.word(pod.DATA['PLAY_QUEUE'][0])][0]
    m.setword(rec_ + REC_ID, -77 & 0xffffffff)
    expect(m.call(PSYMS['ls_rec_source'], a0=rec_, count=1 << 30) == LIB and m.read_cstr(m.call(PSYMS['sbs_queue_id'], a0=rec_, count=1 << 30)) == 't1',
           'a record the queue map has no place for is still the server\'s, by its path')
    # another account with the queue still there: its ids are not the new server's
    for kind, new in (('sba_conf_url_set', 'http://other.example'), ('sba_conf_user_set', 'bob')):
        m = machine(); cached(m, 't2'); on_queue(m, [trk(1), trk(2)])
        recs = m.deques[m.word(pod.DATA['PLAY_QUEUE'][0])]
        got = m.call(PSYMS[kind], a0=m.cstr(new), count=1 << 40), start(m), m.call(PSYMS['sba_queue_mark'])
        ident = m.read_cstr(m.call(PSYMS['sbs_queue_id'], a0=recs[0], count=1 << 30))
        buf = m.alloc(600); ahead = S32(m.call(PSYMS['sbc_local_path'], a0=recs[1], a1=buf, a2=600, count=1 << 40))
        expect(got == (0, [f'{AUDIO}/none.mp3'], 0) and ident == '' and ahead == 0, f'{kind}: an old song is a missing file, never asked of the new account ({got}, {ident!r}, {ahead})')
    for off in ('/mnt/mmc/m1plus-off', '/mnt/data/m1plus-off'):
        m = machine(); on_queue(m, [trk(1)]); m.fs[off] = b''
        expect(start(m) == [Q('t1')], f'{off}: the start is stock\'s, with what the record has')
    # another card: its own songs count, by its size or by having been away
    m = machine(); cached(m, 't1')
    has = lambda *ids: [m.call(PSYMS['sbc_has'], a0=m.cstr(i), count=1 << 40) for i in ids]
    first = has('t1', 't2')
    swap = lambda old, new: (m.fs.pop(f'{AUDIO}/{stem_of(old)}.flac'), m.listing.pop(AUDIO), cached(m, new))
    swap('t1', 't2'); m.total_mb = 2048; m.clock += 1000
    other = has('t1', 't2')
    m.card_mounted = False; m.clock += 1000; away = has('t1', 't2')
    swap('t2', 't1'); m.card_mounted = True; m.clock += 1000
    expect((first, other, away, has('t1', 't2')) == ([1, 0], [0, 1], [0, 0], [1, 0]), f'another card is read again ({first}, {other}, {away})')
    # offline, the card's songs of a list play; the others are left out
    m = machine(wifi=0); cached(m, 't2')
    h = play_setup(m, [trk(1), trk(2), trk(3)])
    r, q = playit(m, h, 1)
    expect(r == 0 and [x['path'] for x in q] == [Q('t2')], f'offline a cached song plays, the ones that are not are left out ({r}, {q and [x["path"] for x in q]})')
    r, q = playit(m, h, 0)
    expect(r == -1 and q is None, 'offline a song that is not on the card: refused')
    m = machine(wifi=0); cached(m, *[f't{i}' for i in range(1, 41)])
    h = play_setup(m, [trk(i) for i in range(1, 41)])
    m.calls.clear(); r, q = playit(m, h, 0)
    asked = sum(c[0] == 'statfs' for c in m.calls)
    expect(r == 0 and len(q) == 40 and asked <= 4, f'the card is asked who it is once for a list, not once a song ({r}, {asked})')
    m = machine(wifi=0); cached(m, 't2'); h = play_setup(m, [trk(1), trk(2), trk(3)])
    out = m.alloc(20)
    dim = []
    for i in range(3):
        call(m, F_ROW, LIB, m.deques[h][i], out); dim.append(m.word(out + 16))
    expect(dim == [1, 0, 1], f'and its row is not dimmed ({dim})')


def tick(m):
    """One second of the keep-awake tick: the fetch's thread when one was started (lyrics' requests go to the other worker)."""
    got, orig = [], m._hook

    def hook(u, address, size, d):
        if m.handlers.get(address) == 'pthread_create':
            fn, arg = u.reg_read(UC_MIPS_REG_A2), u.reg_read(UC_MIPS_REG_A3)
            got.append((fn, arg))
        return orig(u, address, size, d)
    m._hook = hook
    try:
        m.call(PSYMS['sbc_tick'], count=1 << 40)
    finally:
        m._hook = orig
    return [t for t in got if t[0] == PSYMS['sbc_main']]


def prefetch(ctx):
    """The next song, then the playing one, fetched to the card a few seconds into a song."""
    expect = ctx.expect

    def playing(tracks, site=None, pos=0):
        m = machine()
        m.dirs.add(ND)
        log = []
        on_queue(m, tracks, pos)
        m.curl_site = site or SD.server(m, log=log)
        start(m); m.status = 2
        return m, log
    file = lambda t: f'{AUDIO}/{stem_of(t)}.flac'
    m, log = playing([trk(1), trk(2), trk(3)])
    expect(tick(m) == [], 'the song that just started has the network to itself')
    m.clock += 3000
    th = tick(m)
    expect(len(th) == 1 and tick(m) == [], 'after three seconds one fetch, asked for once')
    log.clear(); SA.drain(m, th[0])
    expect([('id=t2' in u, 'id=t1' in u) for u, _, _ in log if 'stream.view' in u] == [(True, False), (False, True)] and m.fs.get(file('t2')) == SD.DATA and m.fs.get(file('t1')) == SD.DATA,
           f'the next song, then the playing one ({[u for u, _, _ in log]})')
    expect(f'{AUDIO}/song.part' not in m.fs and m.call(PSYMS['sbc_has'], a0=m.cstr('t2'), count=1 << 40) == 1, 'finished files only; they count at once')
    m.play_pos = 1
    expect(start(m) == [file('t2')], 'the next song starts from the card')
    m.clock += 3000
    log.clear(); th = tick(m); SA.drain(m, th[0])
    expect(len([u for u, _, _ in log if 'stream.view' in u]) == 1 and m.fs.get(file('t3')) == SD.DATA, 'and only the one after it is fetched')
    # the next song's cover is asked for before that song starts
    m, log = playing([trk(i, album_id='') for i in (1, 2, 3)])
    cover = lambda: [SA.state(m, SA.K['COVER'], f'cv-t{i}')[0] != SA.ST['NONE'] for i in (1, 2, 3)]
    tick(m); first = cover()
    m.clock += 3000; tick(m)
    expect((first, cover()) == ([True, False, False], [True, True, False]), f'the playing song\'s cover at once, the next one\'s a little later ({first}, {cover()})')
    # the queue changed under the playing song
    m, log = playing([trk(1), trk(2), trk(3)])
    m.clock += 3000; SA.drain(m, tick(m)[0])
    q = m.deques[m.word(pod.DATA['PLAY_QUEUE'][0])]
    q[1], q[2] = q[2], q[1]
    th = tick(m); SA.drain(m, th[0])
    expect(m.fs.get(file('t3')) == SD.DATA, 'another next song (Play Next, a moved row): it is fetched too')
    # what ends a fetch
    for label, act in (('another song starts', lambda m: m.nested(PSYMS['sbc_start_player'], PSYMS['sbc_active'])), ('Sign Out', lambda m: m.nested(PSYMS['sbc_clear']))):
        m, log = playing([trk(1), trk(2)])
        m.clock += 3000; th = tick(m)
        plain, acted = SD.server(m, chunk=512), []

        def site(url, o, m=m, act=act, acted=acted, plain=plain):
            if not acted: acted.append(1); act(m)
            return plain(url, o)
        m.curl_site = site
        SA.drain(m, th[0])
        expect(not m.fs.get(file('t2')) and not m.fs.get(file('t1')), f'{label}: the fetch ends, no half song is kept as a song ({sorted(k for k in m.fs if AUDIO in k)})')
    m, log = playing([trk(1), trk(2)])
    m.clock += 3000; th = tick(m); log.clear()
    m.handlers[PSYMS['td_start_player']] = 'td_start'
    was = m._hook

    def td(u, address, size, d):
        if address != PSYMS['td_start_player']: return was(u, address, size, d)
        u.reg_write(UC_MIPS_REG_V0, 1); u.reg_write(UC_MIPS_REG_PC, u.reg_read(UC_MIPS_REG_RA))
    m._hook = td
    kept = bytes(m.u.mem_read(PSYMS['sbc'], 16)).decode()
    m.call(PSYMS['rd_start_player'], count=1 << 40); SA.drain(m, th[0])
    expect(kept == stem_of('t1') and m.u.mem_read(PSYMS['sbc'], 1)[0] == 0 and not [u for u, _, _ in log if 'stream.view' in u],
           f'a TIDAL song starts: no fetch beside it, and the last Subsonic song may leave the cache ({kept}, {[u for u, _, _ in log]})')
    # not fetched
    m, log = playing([trk(1), trk(2, suffix='xyz')]); m.clock += 3000; log.clear(); SA.drain(m, tick(m)[0])
    expect([u for u, _, _ in log if 'id=t2' in u] == [], 'a file type the player would not open from the card is not fetched')
    m, log = playing([trk(1), trk(2)]); m.clock += 3000; m.status = 3
    expect(tick(m) == [], 'paused: nothing starts')
    m.status, m.wifi = 2, 0
    expect(tick(m) == [], 'no Wi-Fi: nothing starts')
    m.wifi = 4
    expect(len(tick(m)) == 1, 'and it does when the Wi-Fi is back')
    # Clear: the songs go, a file that arrives later too
    m = machine(); cached(m, 't1', 't2'); on_queue(m, [trk(1)])
    expect(m.call(PSYMS['sbc_has'], a0=m.cstr('t1'), count=1 << 40) == 1 and m.call(PSYMS['sbc_clear'], count=1 << 40) == 1
           and not [k for k in m.fs if k.startswith(AUDIO)] and m.call(PSYMS['sbc_has'], a0=m.cstr('t1'), count=1 << 40) == 0, 'sbc_clear empties the cache')


def lyrics(ctx):
    """The lyrics page of a streamed song the server has no lyrics for: the ones in its file, once the fetch has it."""
    expect = ctx.expect
    LY = sibling('lyrics')
    m = machine(); m.dirs.add(ND)
    on_queue(m, [trk(1)])
    m.curl_site = SD.server(m, data=LY.flac_file([(0, bytes(34)), (4, LY.vorbis([b'LYRICS=[00:01.00]One\n[00:02.00]Two']))]) + bytes(4096))
    start(m); m.status = 2
    size_at, was = pod.FUNCTIONS['mclGetLyricSize'][2], m._hook

    def none(u, address, size, d):   # stock has no lines for a stream
        if address != size_at: return was(u, address, size, d)
        u.reg_write(UC_MIPS_REG_V0, 0); u.reg_write(UC_MIPS_REG_PC, u.reg_read(UC_MIPS_REG_RA))
    m._hook = none; m.handlers[size_at] = 'mclGetLyricSize'
    page = m.alloc(256); m.u.mem_write(page, bytes(256))
    look = lambda: (m.call(PSYMS['lvly_look'], a0=page, a1=0, count=1 << 40), m.word(page + 8))
    look(); before = look()
    m.clock += 3000; SA.drain(m, tick(m)[0])
    after = look()
    expect(before == (0, 0) and after == (1, 2) and look() == (0, 2), f'shown while the page is open, read once ({before}, {after})')


def rename(ctx):
    """Rename and Delete on the Playlists page act on the whole id, as long as the cache keeps one."""
    expect = ctx.expect
    V, LG = sibling('lvnd'), sibling('lvgl')
    pid, name = 'p' * 60, 'N' * 150
    for word_, view in (('Delete Playlist', 'deletePlaylist'), ('Rename', 'updatePlaylist')):
        m = V.LVND(site=quiet_site(**{view: {'body': SA.ok_json()}})); m.install_libcstl()
        SA.seed(m, f'{ND}/playlists.idx', 'playlist', [dict(id=pid, name=name, owner='alice')])
        del m.handlers[PSYMS['playlists_open_src']]
        asked, was = [], m._hook

        def hook(u, address, size, d, was=was, m=m, asked=asked):
            if address == PSYMS['pod_confirm_code']: asked.append(m.read_cstr(u.reg_read(UC_MIPS_REG_A0))); rv = O['CONFIRM_YES']
            elif address == PSYMS['lvkb_prompt_open']: asked.append(m.read_cstr(u.reg_read(UC_MIPS_REG_A2))); rv = 0
            else: return was(u, address, size, d)
            u.reg_write(UC_MIPS_REG_V0, rv); u.reg_write(UC_MIPS_REG_PC, u.reg_read(UC_MIPS_REG_RA))
        m._hook = hook
        for fn in ('pod_confirm_code', 'lvkb_prompt_open'): m.handlers[PSYMS[fn]] = fn
        m.call(PSYMS['playlists_open_src'], a0=LIB, count=1 << 40); m.settle()
        while m.thread:
            th, m.thread = m.thread, None
            SA.drain(m, th)
        m.call(PSYMS['lvq_act'], a0=5, a1=0, count=1 << 40)   # LVL_HOLD
        LG.pick(m, word_); m.settle(); m.tick(20)
        if word_ == 'Rename': m.call(PSYMS['lvq_pl_ren_done'], a0=m.cstr('New'), count=1 << 40)
        while m.thread:
            th, m.thread = m.thread, None
            SA.drain(m, th)
        q = [m.curl_site.query(i) for i, v in enumerate(m.curl_site.views()) if v == view]
        expect(asked and name in asked[0] and [x.get('id', x.get('playlistId')) for x in q] == [pid], f'{word_}: the whole name and id ({asked}, {q})')


def library(ctx):
    """The user's library through lib_nd: star state and act on album and artist rows, none on playlists, which playlists are editable."""
    expect = ctx.expect
    m = machine(site=quiet_site(star={'body': SA.ok_json()}))
    SA.seed(m, f'{ND}/albums.idx', 'album', [alb(1)])
    SA.seed(m, f'{ND}/artists.idx', 'artist', [dict(id='r1', name='Ann')])
    SA.seed(m, f'{ND}/playlists.idx', 'playlist', [dict(id='p1', name='Mine', owner='Alice'), dict(id='p2', name='Theirs', owner='bob'), dict(id='p3', name='Old')])
    out = m.alloc(20)

    def fav(r):
        call(m, F_ROW, LIB, r, out)
        return S32(m.word(out + 12))
    albums = m.deques[listing(m, 0)[0]]
    artists = m.deques[listing(m, 1)[0]]
    lists = m.deques[listing(m, 3)[0]]
    expect(fav(albums[0]) == 0 and fav(artists[0]) == 0 and [fav(r) for r in lists] == [-1, -1, -1], 'album and artist rows are favouritable, playlists are not')
    for rec, key, ident in ((albums[0], 'albumId', 'al1'), (artists[0], 'artistId', 'r1')):
        m.thread = None
        expect(call(m, F_ACT, LIB, rec, ACT_FAVORITE) == 0 and m.thread is not None and fav(rec) == 1, f'Favorite on the {key} row')
        SA.drain(m, m.thread)
        sent = [m.curl_site.query(i).get(key) for i, v in enumerate(m.curl_site.views()) if v == 'star']
        expect(sent[-1:] == [ident], f'star?{key}={ident}: {m.curl_site.views()} {sent}')
    ops = PSYMS['sbs_pl']
    own = lambda r: m.call(m.word(ops), a0=r, count=2000000)
    expect(m.call(PSYMS['ls_pl'], a0=LIB, count=1000) == ops and [own(r) for r in lists] == [1, 0, 1], 'own: my name in any case, or no owner sent')
    p = m.alloc(4)
    n = m.call(m.word(ops + 4), a0=p, count=4000000)
    rows_ = [m.read_cstr(m.word(p) + i * 260) for i in range(n)]
    expect(rows_ == ['p1', 'p3'], f'the picker offers only those: {rows_}')
    # Remove from Playlist: by the row's own index, checked against the cached list
    SA.seed(m, f'{ND}/pl/p1.idx', 'track', [dict(id='s1'), dict(id='s2')])
    tracks = m.deques[listing(m, 3, lists[0])[0]]
    remove = lambda: S32(m.call(m.word(ops + 24), a0=lists[0], a1=tracks[1], a2=0, count=4000000))
    m.curl_site = quiet_site(getPlaylist={'body': SA.ok_json(playlist={'entry': [{'id': 's1'}, {'id': 's2'}]})})
    m.thread = None
    expect(remove() == 0 and m.thread is not None, 'the row still holds its track: queued')
    SA.drain(m, m.thread)
    sent = [m.curl_site.query(i).get('songIndexToRemove') for i, v in enumerate(m.curl_site.views()) if v == 'updatePlaylist']
    expect(sent == ['1'], f'songIndexToRemove is the place in the playlist: {sent}')
    m.curl_site = quiet_site(getPlaylist={'body': SA.ok_json(playlist={'entry': [{'id': 's2'}, {'id': 's1'}]})})
    m.thread = None; m.calls = []
    r = remove(); SA.drain(m, m.thread)
    m.call(PSYMS['nl_pl_tick'], a0=0, count=1 << 40)
    expect(r == 0 and 'updatePlaylist' not in m.curl_site.views() and toasts(m)[-1:] == ['Failed'], f'the playlist moved on since the page was read: nothing removed, and it says so ({m.curl_site.views()}, {toasts(m)})')


def edits(ctx):
    """What the user is told of a playlist edit, and the two More rows of a streamed song."""
    expect = ctx.expect
    LG = sibling('lvgl')
    for reply, want in (({'body': SA.ok_json()}, 'Playlist created'), ({'code': 500}, 'Failed')):
        m = machine(); guard_ok(m)
        m.curl_site = lambda url, o, reply=reply: reply
        m.thread, m.calls = None, []
        r = m.call(m.word(PSYMS['sbs_pl'] + 8), a0=m.cstr('Mix'), a1=m.cstr(''), count=1 << 40)   # ls_pl_t.create
        th = m.thread
        waiting = m.call(PSYMS['nl_pl_tick'], a0=0, count=1 << 40), toasts(m)
        SA.drain(m, th); m.calls = []
        told = m.call(PSYMS['nl_pl_tick'], a0=0, count=1 << 40), toasts(m)
        m.clock += 10000; m.calls = []
        last = m.call(PSYMS['nl_pl_tick'], a0=0, count=1 << 40), toasts(m)
        expect(r == 0 and waiting == (O['RET_REPEAT'], []) and told == (O['RET_REPEAT'], [want]) and last == (O['RET_OK'], []), f'{want}: told once, when it is over ({waiting}, {told}, {last})')
    picked = []

    class NP(LG.LVN):
        TRAPS = LG.LVN.TRAPS + ('ls_pl_pick', 'sbs_playing_stream')

        def _hook(self, u, address, size, _):
            name = self.handlers.get(address)
            if name == 'ls_pl_pick': picked.append(self.read_cstr(u.reg_read(UC_MIPS_REG_A1)))
            if name == 'sbs_playing_stream':
                u.reg_write(UC_MIPS_REG_V0, 1); u.reg_write(UC_MIPS_REG_PC, u.reg_read(UC_MIPS_REG_RA))
                return
            super()._hook(u, address, size, _)
    m = NP(); m.server = True; m.album(); m.tap_at(120, LG.NP_ROW); m.settle(); m.reports(1); m.tick(80)
    m.tap_at(276, 328); m.settle(); m.tick(20)
    rows = {m.read_cstr(m.word(at)): m.u.mem_read(at + 16, 1)[0] for at in (PSYMS['mnu'] + 304 + 20 * i for i in range(m.word(PSYMS['mnu'] + 544)))}
    expect((rows.get('Get Info'), rows.get('Delete')) == (0, 2), f'a stream has Get Info and no Delete ({rows})')   # lvl_choice.red: 2 dimmed
    LG.pick(m, 'Add to Playlist'); m.settle(); m.tick(20)
    expect(picked == ['x'], f'Add to Playlist is the server\'s, by the song\'s id ({picked})')


def queue_list(ctx):
    """A whole album to the queue (lib_nd's ls_queue_list): the songs that can play, as records of the queue map; what cannot be built leaves no place in the map."""
    expect = ctx.expect
    def made(wifi=4, songs=None, left=None):
        m = machine(); m.install_libcstl()
        h = play_setup(m, songs or [trk(1), trk(2), trk(3)])
        m.wifi, m.calls = wifi, []
        if left is not None: m.push_left = left
        mark = m.call(PSYMS['sba_queue_mark'])
        q = m.call(PSYMS['ls_queue_list'], a0=LIB, a1=h, count=1 << 40)
        said = toasts(m)
        ids = [m.read_cstr(m.call(PSYMS['sba_rec_track'], a0=m.word(r + REC_ID), count=1 << 30)) for r in m.deques[q]] if q else None
        return ids, m.call(PSYMS['sba_queue_mark']) - mark, said
    got = made()
    expect(got == (['t1', 't2', 't3'], 3, []), f'online every song ({got})')
    got = made(wifi=0)
    expect(got == (None, 0, ['Connect to Wi-Fi first']), f'offline with nothing on the card: why not ({got})')
    got = made(left=1)
    expect(got == (None, 0, ['Not enough memory']), f'no memory half way: nothing is queued and the map is as it was ({got})')


def sim_site(sim=(), code=None, **routes):
    """A server whose similar songs of any track are ids (code: every request fails instead)."""
    songs = [{'id': i, 'title': 'Sim ' + i, 'artist': 'Ann', 'albumId': 'al9', 'suffix': 'dsf' if i.startswith('dsd') else 'flac'} for i in sim]
    answer = {'rc': 6} if code else {'body': SA.ok_json(similarSongs2={'song': songs})}
    return quiet_site(getSimilarSongs2=answer, getRandomSongs={'rc': 6} if code else {'body': SA.ok_json(randomSongs={})}, **routes)


def similar_asks(m): return [u.split('&id=')[1].split('&')[0] for u in m.curl_site.urls if 'getSimilarSongs2' in u]


def autoplay(ctx):
    """Autoplay: while the last song of the queue plays, similar songs go to the queue's end."""
    expect = ctx.expect
    FILE = '/mnt/data/m1plus/subsonic-autoplay'

    def up(ids=('t1', 't2'), pos=None, on=True, **site):
        m = machine()
        if on: m.fs[FILE] = b'1\n'
        on_queue(m, [trk(int(i[1:])) for i in ids])
        m.install_libcstl()
        m.handlers[pod.FUNCTIONS['mclGetPlayType'][2]] = 'mclGetPlayType'
        m.curl_site = sim_site(**site) if site else sim_site(['t2', 't1', 'dsd1'] + [f's{i}' for i in range(40)])
        m.play_pos = len(ids) - 1 if pos is None else pos
        m.status, m.thread = 2, None
        return m

    def queue(m): return [m.read_cstr(m.word(r + REC_PATH)).split('/', 3)[-1] for r in m.deques[m.word(pod.DATA['PLAY_QUEUE'][0])]]

    def play(m, n=3):
        for _ in range(n):
            m.call(PSYMS['sb_autoplay_tick'], count=1 << 40)
            if m.thread:
                th, m.thread = m.thread, None
                SA.drain(m, th)
        return queue(m)

    m = up(); m.thread = None; m.call(PSYMS['nl_awake_tick'], a0=0, count=1 << 40)
    while m.thread:
        th, m.thread = m.thread, None
        SA.drain(m, th)
    m.call(PSYMS['nl_awake_tick'], a0=0, count=1 << 40)
    got = queue(m)
    expect(got == ['t1', 't2'] + [f's{i}' for i in range(20)] and similar_asks(m) == ['t2'],
           f'the tick of a playing song adds 20 similar ones of the last, none queued already, no DSD off the card ({got}, {similar_asks(m)})')
    r = m.deques[m.word(pod.DATA['PLAY_QUEUE'][0])][2]
    expect(m.read_cstr(m.call(PSYMS['sba_rec_track'], a0=m.word(r), count=1 << 30)) == 's0' and m.read_cstr(m.word(r + REC_ARTIST)) == 'Ann',
           'an added song is a queue record like the others')
    m.play_pos = 5; play(m)
    expect(len(queue(m)) == 22 and similar_asks(m) == ['t2'], 'nothing is asked for before the last song')
    m.play_pos = 21; got = play(m)
    expect(len(got) == 42 and similar_asks(m) == ['t2', 's19'] and len(set(got)) == 42, f'the last of them brings the next lot ({len(got)}, {similar_asks(m)})')

    def none(m, what):
        got = play(m)
        expect(len(got) <= 2 and not similar_asks(m), f'{what} ({got}, {similar_asks(m)})')
    none(up(on=False), 'off by default')
    none(up(pos=0), 'not the last song')
    m = up(); m.mode = 1; none(m, 'repeat')
    m = up(); m.wifi = 0; none(m, 'no Wi-Fi')
    m = up(); m.call(PSYMS['sb_autoplay_stop'], a0=1, count=1 << 30); none(m, 'after Clear')
    m.call(PSYMS['sb_autoplay_on_load'], count=1 << 30)
    expect(len(play(m)) > 2, 'another queue goes on again')
    for label, site in (('a failed request', dict(code=True)), ('an empty list', dict(sim=()))):
        m = up(**site); got = play(m, 4); m.clock += 60000; got = play(m, 4)
        expect(got == ['t1', 't2'] and similar_asks(m) == ['t2'], f'{label}: nothing added, asked once ({got}, {similar_asks(m)})')
    for label, broken in (('no memory for a record', 'push'), ('the queue takes none', 'append')):
        m = up(); mark = m.call(PSYMS['sba_queue_mark'])
        if broken == 'push':
            m.push_left = 0
        else:
            m.handlers[PSYMS['ap_append']] = 'ap_append'
            was = m._hook

            def refuse(u, address, size, d, was=was):
                if address != PSYMS['ap_append']: return was(u, address, size, d)
                u.reg_write(UC_MIPS_REG_V0, 0); u.reg_write(UC_MIPS_REG_PC, u.reg_read(UC_MIPS_REG_RA))
            m._hook = refuse
        play(m)
        expect(similar_asks(m) == ['t2'] and mark == 2 and m.call(PSYMS['sba_queue_mark']) == mark, f'{label}: the queue map keeps no place for it ({mark}, {m.call(PSYMS["sba_queue_mark"])})')
    m = up(on=False)
    expect(m.call(PSYMS['sb_autoplay_get'], count=1 << 30) == 0 and m.call(PSYMS['sb_autoplay_set'], a0=1, count=1 << 30) == 0
           and m.fs.get(FILE) == b'1\n' and m.call(PSYMS['sb_autoplay_get'], count=1 << 30) == 1, 'the switch is off unless set, and is kept')


def radio(ctx):
    """Artist Radio works for Subsonic; Track Radio is absent from Subsonic track sheets and Now Playing More."""
    expect = ctx.expect
    V, LG = sibling('lvnd'), sibling('lvgl')

    def page(site):
        m = V.LVND(site=site); m.install_libcstl()
        m.thread = None
        return m

    def arrive(m):
        while m.thread:
            th, m.thread = m.thread, None
            SA.drain(m, th)
        m.settle(); m.tick(40)

    def rows_of(m): return [m.read_cstr(m.word(r + REC_TITLE)) for r in (m.call(PSYMS['lsg_rec'], a0=i, count=1 << 30) for i in range(3)) if r]

    m = page(sim_site(['a1', 'a2']))
    m.call(PSYMS['sbs_open_artist_radio'], a0=m.cstr('ar1'), a1=m.cstr('Aria'), count=1 << 40); m.settle()
    arrive(m)
    expect(rows_of(m) == ['Sim a1', 'Sim a2'] and similar_asks(m) == ['ar1'], f'the page lists the similar songs, fetched once ({rows_of(m)}, {similar_asks(m)})')
    m.tap_at(O['NAV_VIEW_X'] + 23, 25); m.tick(20)
    words = LG.menu(m)
    expect('Sort' in words and 'Download' not in words and 'Add to Playlist' not in words and 'Favorite' not in words,
           f'the radio as a whole: Sort only, no download/playlist/favorite ({words})')
    m.tap_at(30, 200); m.settle(); m.tick(40)   # outside the card
    m.tap_at(290, 370); m.tick(20)
    m.point('down', 260, 360); m.tick(2)
    for x in range(235, 59, -25): m.point('move', x, 360); m.tick()
    m.point('up', 60, 360); m.settle(); m.tick(20)
    expect('Go to Track Radio' not in LG.menu(m), f'a Subsonic song\'s sheet has no Go to Track Radio ({LG.menu(m)})')

    m = page(sim_site(code=True))
    m.call(PSYMS['sbs_open_artist_radio'], a0=m.cstr('ar1'), a1=m.cstr('Aria'), count=1 << 40); m.settle()
    loading = call(m, F_STATE, LIB, LS_PLAYLISTS, m.call(PSYMS['lsg_scope'], count=1 << 30))
    arrive(m)
    failed = call(m, F_STATE, LIB, LS_PLAYLISTS, m.call(PSYMS['lsg_scope'], count=1 << 30))
    expect((loading, failed) == (1, 2), f'loading, then failed ({loading}, {failed})')

    for server in (True, False):   # the player's song is one the queue map knows, or a card song
        m = LG.LVN(); m.server = server; m.album(); m.tap_at(120, LG.NP_ROW); m.settle(); m.reports(1); m.tick(80)
        m.tap_at(276, 328); m.settle()
        expect('Go to Track Radio' not in LG.menu(m), f'More on Now Playing: no Track Radio for Subsonic or card ({server}, {LG.menu(m)})')


def views(ctx):
    """Subsonic Songs sort/filter and Subsonic Downloads Songs/Albums views, plus folded titles."""
    expect = ctx.expect
    V, LG = sibling('lvnd'), sibling('lvgl')

    def rows_of(m, n=6):
        return [m.read_cstr(m.word(r + REC_TITLE)) for r in (m.call(PSYMS['lsg_rec'], a0=i, count=1 << 30) for i in range(n)) if r]

    def albums_of(m, n=6):
        return [m.read_cstr(m.word(r + REC_ALBUM)) for r in (m.call(PSYMS['lsg_album'], a0=i, count=1 << 30) for i in range(n)) if r]

    # 1. Subsonic Songs: opens folded, default Title A-Z, "..." has Search + 4 sorts, Recently Added persists
    site = SA.Site(search3={'body': SA.ok_json(searchResult3={'song': [
        {'id': 's1', 'title': 'Zeta', 'artist': 'Beta', 'album': 'Alb B', 'albumId': 'al2', 'suffix': 'flac', 'duration': 180, 'created': '2026-05-03T00:00:00Z'},
        {'id': 's2', 'title': 'Alpha', 'artist': 'Gamma', 'album': 'Alb A', 'albumId': 'al1', 'suffix': 'flac', 'duration': 200, 'created': '2026-05-01T00:00:00Z'},
        {'id': 's3', 'title': 'Middle', 'artist': 'Alpha', 'album': 'Alb C', 'albumId': 'al3', 'suffix': 'flac', 'duration': 190, 'created': '2026-05-02T00:00:00Z'},
    ]})})
    m = V.LVND(site=site); m.install_libcstl(); m.thread = None
    m.handlers.pop(PSYMS['songs_open_src'], None)
    m.call(PSYMS['songs_open_src'], a0=LIB, a1=LS_SONGS, a2=m.cstr('Songs'), count=1 << 40); m.settle()
    while m.thread:
        th, m.thread = m.thread, None
        SA.drain(m, th)
    m.settle(); m.tick(40)
    expect(m.call(PSYMS['lvl_off'], count=1 << 30) == O['SG_TITLE_H'], 'Subsonic Songs opens folded')
    expect(rows_of(m) == ['Alpha', 'Middle', 'Zeta'], f'default Title A-Z ({rows_of(m)})')
    # In-list search clears A-Z sections/rail and stays at lvl_off == 0 while typing; Back restores them
    heads = []
    m.u.hook_add(UC_HOOK_CODE, lambda u, a, s, d: heads.append(a), begin=PSYMS['lsg_heading'], end=PSYMS['lsg_heading'])
    m.tap_at(O['NAV_VIEW_X'] + 23, 25); m.tick(20)
    expect(LG.menu(m) == ['Search', 'Recently Added', 'Title', 'Artist', 'Album'], f'Songs "..." menu ({LG.menu(m)})')
    LG.pick(m, 'Search'); m.settle(); m.tick(10)
    heads.clear()
    m.call(PSYMS['lvkb_set_text'], a0=m.cstr('mid'), count=1 << 30)
    m.call(PSYMS['lsg_act'], a0=160, a1=0, count=1 << 30); m.settle(); m.tick(10)
    expect(rows_of(m) == ['Middle'] and m.call(PSYMS['lvl_off'], count=1 << 30) == 0 and not heads,
           f'in-list search stays at off=0 with no A-Z sections ({rows_of(m)}, off={m.call(PSYMS["lvl_off"], count=1 << 30)}, heads={len(heads)})')
    m.tap_at(25, 25); m.settle(); m.tick(10)
    expect(rows_of(m) == ['Alpha', 'Middle', 'Zeta'] and bool(heads), f'leaving search restores A-Z sections ({rows_of(m)}, heads={len(heads)})')
    kb = lambda: m.word(m.word(PSYMS['lst']) + 66 * 4) != 0   # lvl_model.kb
    off, was = m.call(PSYMS['lvl_off'], count=1 << 30), kb()
    m.point('down', 160, 120); m.tick(2)
    for y in (170, 220, 280, 340): m.point('move', 160, y); m.tick(2)
    m.point('up', 160, 340); m.settle(); m.tick(10)
    expect(off == O['SG_TITLE_H'] and not was and kb(), f'one pull from the folded title opens the search (off={off}, {was}, {kb()})')
    m.tap_at(25, 25); m.settle(); m.tick(10)
    m.tap_at(O['NAV_VIEW_X'] + 23, 25); m.tick(20)
    LG.pick(m, 'Recently Added'); m.settle(); m.tick(20)
    expect(rows_of(m) == ['Zeta', 'Middle', 'Alpha'], f'Recently Added newest first ({rows_of(m)})')
    expect(m.fs.get('/mnt/data/m1plus/subsonic-songs-sort') == b'0\n', f'sort persisted ({m.fs.get("/mnt/data/m1plus/subsonic-songs-sort")})')
    m.tap_at(O['NAV_VIEW_X'] + 23, 25); m.tick(20)
    LG.pick(m, 'Artist'); m.settle(); m.tick(20)
    expect(rows_of(m) == ['Middle', 'Zeta', 'Alpha'], f'Artist order ({rows_of(m)})')
    m.destroy()

    # 2. Subsonic Downloads: Songs & Albums views, batch delete (one dl.idx write), Downloading link does not overwrite view,
    #    no albums.idx re-read on unrelated sba_gen, and id-less same-named albums by different artists stay separate
    m = V.LVND(wifi=-1); m.install_libcstl(); m.thread = None
    m.handlers.pop(PSYMS['songs_open_src'], None)
    t1 = {**SD.track('t1', 'One', 'flac'), 'artist': 'Art A', 'album': 'Alb Old', 'album_id': 'al1', 'year': 2020, 'track': 1}
    t2 = {**SD.track('t2', 'Two', 'flac'), 'artist': 'Art B', 'album': 'Alb New', 'album_id': 'al2', 'year': 2024, 'track': 1}
    t3 = {**SD.track('t3', 'Three', 'flac'), 'artist': 'Art B', 'album': 'Alb New', 'album_id': 'al2', 'year': 2024, 'track': 2}
    t4 = {**SD.track('t4', 'Hit A', 'flac'), 'artist': 'Art X', 'album': 'Greatest Hits', 'album_id': '', 'year': 2010, 'track': 1}
    t5 = {**SD.track('t5', 'Hit B', 'flac'), 'artist': 'Art Y', 'album': 'Greatest Hits', 'album_id': '', 'year': 2011, 'track': 1}
    m.dirs.add('/mnt/mmc/.m1plus/subsonic')
    lines = ['M1PLUS-DL 1']
    for t in (t1, t2, t3, t4, t5):
        name = SD.name_of(t)
        m.put(f'{SD.MUSIC}/{name}', b'abc')
        lines.append('\t'.join(f'{k}={v}' for k, v in (('i', t['id']), ('t', t['title']), ('a', t['artist']), ('l', t['album']), ('b', t['album_id']), ('p', name), ('w', 3), ('x', t['suffix']), ('c', t['cover']), ('s', t['seconds']), ('n', t['track']), ('d', t['disc']), ('y', t['year']))))
    m.put('/mnt/mmc/.m1plus/subsonic/dl.idx', ('\n'.join(lines) + '\n').encode())
    m.call(PSYMS['songs_open_src'], a0=LIB, a1=LS_DOWNLOADED, a2=m.cstr('Downloads'), count=1 << 40); m.settle()
    expect(m.call(PSYMS['lvl_off'], count=1 << 30) == O['SG_TITLE_H'], 'Subsonic Downloads opens folded')
    expect(rows_of(m) == ['Hit B', 'Hit A', 'Three', 'Two', 'One'], f'Downloads Songs view defaults to Recently Added newest first ({rows_of(m)})')
    m.tap_at(O['NAV_VIEW_X'] + 23, 25); m.tick(20)
    expect(LG.menu(m) == ['Albums', 'Songs', 'Sort', 'Search'], f'Downloads "..." menu without Export ({LG.menu(m)})')
    LG.pick(m, 'Albums'); m.settle(); m.tick(20)
    expect(albums_of(m) == ['Greatest Hits', 'Greatest Hits', 'Alb New', 'Alb Old'],
           f'Downloads Albums view newest first and keeps id-less albums by different artists separate ({albums_of(m)})')
    expect(m.fs.get('/mnt/data/m1plus/subsonic-downloads-view', b'').startswith(b'1'), f'Downloads view persisted ({m.fs.get("/mnt/data/m1plus/subsonic-downloads-view")})')
    # Unrelated refresh (without dl_rows or albums_gen moving) does not re-read albums.idx while Albums view is open
    alb_reads = []
    m.u.hook_add(UC_HOOK_CODE, lambda u, a, s, d: alb_reads.append(a), begin=PSYMS['sba_albums'], end=PSYMS['sba_albums'])
    m.call(PSYMS['lsg_refresh'], a0=1, count=1 << 30); m.settle()
    expect(not alb_reads, f'unrelated refresh does not re-read albums.idx ({len(alb_reads)})')
    # Tapping Downloading link switches to Songs without overwriting saved Albums view
    m.call(PSYMS['lsg_act'], a0=21, a1=0, count=1 << 30); m.settle()   # LSG_DL_PAGE (LVL_OWN + 4)
    expect(rows_of(m)[:2] == ['Hit B', 'Hit A'] and m.fs.get('/mnt/data/m1plus/subsonic-downloads-view', b'').startswith(b'1'),
           f'Downloading link switches to Songs without changing persisted Albums view ({m.fs.get("/mnt/data/m1plus/subsonic-downloads-view")})')
    # Switch back to Albums to test offline album tracks, batch delete, and artist-scoped id-less removal
    m.tap_at(O['NAV_VIEW_X'] + 23, 25); m.tick(20); LG.pick(m, 'Albums'); m.settle(); m.tick(20)
    al_new = m.call(PSYMS['lsg_album'], a0=2, count=1 << 30)
    expect(m.call(PSYMS['sbs_is_dl_album'], a0=al_new, count=1 << 30) == 1, 'downloaded album carries D meta')
    expect(call(m, F_STATE, LIB, LS_SONGS, al_new) == 0, 'downloaded album state is READY offline')
    h, rs, asked = listing(m, LS_SONGS, al_new)
    expect([r['title'] for r in rs] == ['Two', 'Three'] and not asked, f'offline downloaded album tracks ({[r["title"] for r in rs]}, {asked})')
    # Batch delete: removing a 2-track album rewrites dl.idx once
    writes = []
    m.u.hook_add(UC_HOOK_CODE, lambda u, a, s, d: writes.append(a), begin=PSYMS['m1_card_write'], end=PSYMS['m1_card_write'])
    expect(call(m, F_ACT, LIB, al_new, 2) == 0, 'LS_ACT_DELETE_DL removes multi-track album')
    expect(len(writes) == 1 and f'{SD.MUSIC}/{SD.name_of(t2)}' not in m.fs and f'{SD.MUSIC}/{SD.name_of(t3)}' not in m.fs
           and f'{SD.MUSIC}/{SD.name_of(t1)}' in m.fs, f'batch delete writes dl.idx once and removes only that album (writes={len(writes)})')
    # Id-less same-named album removal only deletes the matching artist
    al_gh0 = m.call(PSYMS['lsg_album'], a0=0, count=1 << 30)
    expect(call(m, F_ACT, LIB, al_gh0, 2) == 0, 'LS_ACT_DELETE_DL removes id-less album')
    expect(f'{SD.MUSIC}/{SD.name_of(t5)}' not in m.fs and f'{SD.MUSIC}/{SD.name_of(t4)}' in m.fs,
           'removing id-less Greatest Hits by Art Y keeps Greatest Hits by Art X')
    m.destroy()


SECTIONS = [library, lyrics, rename, lists, songs, play, extras, trackcover, sheet, awake, scrobble, messages, queue_star, dlalbum, dlbatch, dlcost, dlrepeat, dlheld, dljoin, dlmemory, playrecord, stream, prefetch, edits, queue_list, autoplay, radio, views]


def run(ctx):
    for section in SECTIONS:
        section(ctx)
