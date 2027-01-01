"""Navidrome pages against the public demo server's real responses (test/data/navidrome: getAlbum, getAlbumList2, getStarred2 and a search3 sample, fetched from demo.navidrome.org).
The pages run on the compiled payload under Unicorn with lib_nd (patch/sbsrc.c) and the data layer's worker (patch/sbapi.c) behind a scripted libcurl; the worker is run by the test (SA.drain).
Sections: artist_pl (the real getArtists / getPlaylists lists: an artist tapped on the Artists page, the artist's albums page, a playlist tapped, its Songs page; each with the queue empty and full of covers), album (the album page opened on an Albums row after the Albums page queued its covers: tracks, the header cover, and a request that failed, was refused by the full queue or by the Wi-Fi guard
is made again), gen (a cover does not move the list generation; a cover generation of its own does), songs (the Songs paging against a real server's response size), state (lib_nd's state for the whole-library lists), genre (a genre's albums)."""
import json, os
from harness import *   # noqa: F401,F403  (test/patch.py initialises the harness before loading a module)

HERE = os.path.dirname(os.path.abspath(__file__))


SS = sibling('sbsrc')
SA = SS.SA
DATA = os.path.join(os.path.dirname(HERE), 'data', 'navidrome')
LS_ALBUMS, LS_SONGS = SS.LS_ALBUMS, SS.LS_SONGS
ALBUM_INDEX = 34   # "netBloc Vol. 42", 11 songs: its row in the album list fixture
COVER_ID = 'al-6dGMsiesuYw9lti9yGIGWY_ebbb154f246c04a5'
RESPONSE_MAX = 4 << 20   # SBN_RESPONSE_MAX
RED = (190, 50, 55)


def fixture(name):
    with open(os.path.join(DATA, name), 'rb') as f:
        return f.read()


def cover_file(cover=COVER_ID): return '%s/%08x-320.jpg' % (SA.COVERS, SA.fnv(cover))


def demo_site(**routes):
    base = dict(getAlbumList2={'body': fixture('albumlist.json')}, getArtists={'body': SA.ok_json(artists={'index': []})}, getPlaylists={'body': SA.ok_json(playlists={})},
                getStarred2={'body': fixture('starred.json')}, getAlbum={'body': fixture('album.json')}, getCoverArt={'body': SA.JPEG})
    base.update(routes)
    site = SA.Site(**base)
    site.default = {'rc': 6}
    return site


def page_machine(site=None):
    """The card machine with a saved server (conf, card, Wi-Fi) and the demo site."""
    return SS.machine(site or demo_site())


def synced(m):
    """Sync Now, run to its end: albums.idx and the rest of the root's lists on the card."""
    r, th = SA.ask(m, 'sba_sync')
    assert r == 0 and th, f'sync not queued ({r})'
    SA.drain(m, th)


def album_row(m, index=ALBUM_INDEX):
    h = SS.listing(m, LS_ALBUMS)[0]
    return m.deques[h][index]


def views(m, name): return m.curl_site.views().count(name)


def drain_all(m, th):
    if th: SA.drain(m, th)


def album(ctx):
    """An album's tracks: what a page reads when it opens and each time the source's gen moves (patch/lvsrc.c lsrc_poll)."""
    expect = ctx.expect
    KEY = '6dGMsiesuYw9lti9yGIGWY'
    read = lambda m, row: SS.listing(m, LS_SONGS, row, run=False)[1]
    gen_ = lambda m: SS.call(m, SS.F_GEN, SS.LIB)
    state_ = lambda m: SA.state(m, SA.K['ALBUM'], KEY)[0]
    # 1. the Albums page queued its covers (the queue takes six), then a tap
    m = page_machine(); synced(m); row = album_row(m)
    m.thread = None
    asked = [SA.call(m, 'sba_cover', f'cv-{i}') for i in range(10)]; th = m.thread
    expect(asked == [0] * 6 + [SA.R['QFULL']] * 4 and th, f'the covers fill six queue slots, the rest are refused ({asked})')
    g = gen_(m)
    expect(read(m, row) == [] and state_(m) == SA.ST['LOAD'], 'getAlbum is queued behind the covers, no rows yet')
    drain_all(m, th)
    expect(m.curl_site.views().index('getAlbum') < m.curl_site.views().index('getCoverArt'), f'the worker takes the list before the covers ({m.curl_site.views()[-9:]})')
    rs = read(m, row)
    expect(gen_(m) != g and len(rs) == 11 and utf8(rs[0]['title']) == 'Feij\xe3o' and views(m, 'getAlbum') == 1, f'the gen moved: the 11 tracks, one request ({len(rs)})')
    # 2. a request that failed is made again 10 seconds later, without anything else moving the gen
    calls = [0]

    def flaky(url, o):
        calls[0] += 1
        return {'rc': 6} if calls[0] == 1 else {'body': fixture('album.json')}
    m = page_machine(demo_site(getAlbum=flaky)); synced(m); row = album_row(m)
    m.thread = None; read(m, row); drain_all(m, m.thread)
    expect(read(m, row) == [] and state_(m) == SA.ST['FAIL'] and m.thread is None, 'the first request failed: not asked again at once')
    g = gen_(m); expect(gen_(m) == g, 'nor does the gen move')
    m.clock += 11000
    expect(gen_(m) != g, 'ten seconds on it does'); read(m, row); expect(m.thread is not None, 'and the read asks again')
    drain_all(m, m.thread); expect(len(read(m, row)) == 11 and views(m, 'getAlbum') == 2, 'the tracks')
    # 3. a full queue refuses the request: it is asked for again a moment later
    m = page_machine(); synced(m); row = album_row(m)
    m.thread = None
    for i in range(8): SA.call(m, 'sba_fetch_album', f'other{i}')
    th = m.thread
    expect(read(m, row) == [] and state_(m) == SA.ST['NONE'], 'eight requests wait: refused')
    drain_all(m, th); g = gen_(m); m.clock += 2000
    expect(gen_(m) != g, 'a second and a half on the gen moves'); m.thread = None; read(m, row); drain_all(m, m.thread)
    expect(len(read(m, row)) == 11, 'the tracks')
    # 4. no Wi-Fi when the album was tapped
    m = page_machine(); synced(m); row = album_row(m)
    m.wifi = -1; m.thread = None; expect(read(m, row) == [] and m.thread is None, 'no Wi-Fi: nothing asked'); g = gen_(m)
    m.wifi = 4; m.clock += 11000
    expect(gen_(m) != g, 'back: the gen moves'); read(m, row); drain_all(m, m.thread); expect(len(read(m, row)) == 11, 'the tracks')
    # 5. an album the server answers with no songs is final
    empty = json.loads(fixture('album.json')); empty['subsonic-response']['album']['song'] = []
    m = page_machine(demo_site(getAlbum={'body': json.dumps(empty).encode()})); synced(m); row = album_row(m)
    m.thread = None; read(m, row); drain_all(m, m.thread); m.clock += 60000
    for _ in range(4): gen_(m); read(m, row)
    expect(views(m, 'getAlbum') == 1, f'not asked for again and again ({views(m, "getAlbum")} requests)')


def gen(ctx):
    expect = ctx.expect
    m = page_machine()
    synced(m)
    g0, c0, n0 = SA.call(m, 'sba_gen'), SA.call(m, 'sba_cover_gen'), SS.call(m, SS.F_GEN, SS.LIB)
    # a cover asked for and fetched
    m.thread = None
    expect(SA.call(m, 'sba_cover', 'cv-ok') == 0, 'a cover is queued')
    expect(SA.call(m, 'sba_gen') == g0 and SS.call(m, SS.F_GEN, SS.LIB) == n0, 'asking for a cover does not move the list generation (the Albums page would drop every tile)')
    SA.drain(m, m.thread)
    expect(m.fs.get(cover_file('cv-ok')) is not None and SA.call(m, 'sba_gen') == g0 and SS.call(m, SS.F_GEN, SS.LIB) == n0 and SA.call(m, 'sba_cover_gen') != c0,
           'the cover arrived: the list generation is where it was, the cover generation moved')
    # no art: the server's 404 leaves an empty marker
    c1 = SA.call(m, 'sba_cover_gen')
    m.curl_site.routes['getCoverArt'] = {'rc': 22, 'code': 404}
    SA.run_one(m, 'sba_cover', 'cv-none')
    expect(m.fs.get(cover_file('cv-none')) == b'' and SA.call(m, 'sba_gen') == g0 and SA.call(m, 'sba_cover_gen') != c1, 'a 404 (no art): the empty marker, no list change')
    # a failed cover
    c2 = SA.call(m, 'sba_cover_gen')
    m.curl_site.routes['getCoverArt'] = {'rc': 6}
    SA.run_one(m, 'sba_cover', 'cv-bad')
    expect(SA.state(m, SA.K['COVER'], 'cv-bad')[0] == SA.ST['FAIL'] and SA.call(m, 'sba_gen') == g0 and SA.call(m, 'sba_cover_gen') != c2, 'a failed cover: no list change, the cover generation moves')
    # a list does move it
    SA.run_one(m, 'sba_fetch_album', '6dGMsiesuYw9lti9yGIGWY')
    expect(SA.call(m, 'sba_gen') != g0 and SS.call(m, SS.F_GEN, SS.LIB) != n0, 'an album that arrived moves the list generation')


def songs(ctx):
    expect = ctx.expect
    real = json.loads(fixture('search3-songs.json'))['subsonic-response']['searchResult3']['song']

    def page(offset, n):
        out = []
        for i in range(offset, offset + n):
            s = dict(real[i % len(real)])
            s['id'] = f'{s["id"][:-4]}{i:04d}'
            out.append(s)
        return json.dumps({'subsonic-response': {'status': 'ok', 'version': '1.16.1', 'searchResult3': {'song': out}}}).encode()
    per_song = len(page(0, 100)) / 100
    expect(per_song * 100 < RESPONSE_MAX // 2, f'a page of the Songs paging is under half of what one response may be ({int(per_song * 100)} of {RESPONSE_MAX} bytes)')
    expect(len(page(0, 4000)) > RESPONSE_MAX, f'a page of 4000 songs ({len(page(0, 4000))} bytes) is over what one response may be')

    def serve(url, o):
        q = SA.parse_qs(SA.urlparse(url).query)
        return {'body': page(int(q['songOffset'][0]), int(q['songCount'][0]))}
    m = page_machine(demo_site(search3=serve))
    h, rs, asked = SS.listing(m, LS_SONGS)
    q = m.curl_site.query(0)
    expect(asked == ['search3'] and q['songCount'] == '100' and q['songOffset'] == '0', f'the Songs list asks for 100 songs a page ({asked}, {q})')
    expect(SA.state(m, SA.K['SONGS']) == (SA.ST['OK'], 0), 'the first page arrived')
    h, rs, asked = SS.listing(m, LS_SONGS)
    expect(len(rs) == 100 and asked == ['search3'] and rs[0]['title'], f'the list shows the 100 songs and asks for the next page ({len(rs)}, {asked})')
    h, rs, asked = SS.listing(m, LS_SONGS)
    expect(len(rs) == 200 and SS.call(m, SS.F_COMPLETE, SS.LIB, LS_SONGS) == 0, f'the second page is appended, and there is more ({len(rs)})')
    # a response over the limit fails the request and leaves the list as it was
    m = page_machine(demo_site(search3={'body': page(0, 4000), 'chunk': 65536}))
    h, rs, asked = SS.listing(m, LS_SONGS)
    expect(SA.state(m, SA.K['SONGS'])[0] == SA.ST['FAIL'] and h == 0, 'a response over 4 MiB fails')


def artist_pl(ctx):
    expect = ctx.expect
    ARTIST_ID, PL_ID = '04HrSORpypcLGNUdQp37gn', '1C0i7qMeWcdTy2mrbA91Gi'

    def site(): return demo_site(getArtists={'body': fixture('artists.json')}, getPlaylists={'body': fixture('playlists.json')}, getArtist={'body': fixture('artist.json')},
                                 getPlaylist={'body': fixture('playlist.json')})

    def row_named(m, which, name):
        h, rs, _ = SS.listing(m, which)
        i = [r['title'] for r in rs].index(name)
        return m.deques[h][i]
    for covers in (0, 10):
        # the Artists page's tap: the artist's albums, then (the worker has run) again from the gen timer
        m = page_machine(site())
        synced(m)
        arow = row_named(m, SS.LS_ARTISTS, 'Back On Earth')
        m.thread = None
        asked = [SA.call(m, 'sba_cover', f'cv-{i}') for i in range(covers)]
        th0 = m.thread
        g0 = SA.call(m, 'sba_gen')
        h, rs, asked = SS.listing(m, LS_ALBUMS, arow, run=False)
        th = m.thread or th0
        expect(h != 0 and len(rs) == 4 and rs[3]['id'] == -2 and SA.state(m, SA.K['ARTIST'], ARTIST_ID)[0] == SA.ST['LOAD'] and th,
               f'covers={covers}: getArtist is not answered yet and is queued; the albums of the sync that name the artist show at once ({SA.state(m, SA.K["ARTIST"], ARTIST_ID)}, {[r["title"] for r in rs]})')
        drain_all(m, th)
        expect('getArtist' in m.curl_site.views(), f'covers={covers}: getArtist reached the server ({m.curl_site.views()[-4:]})')
        expect(SA.state(m, SA.K['ARTIST'], ARTIST_ID)[0] == SA.ST['OK'] and SA.call(m, 'sba_gen') != g0, f'covers={covers}: the answer was stored and moved the gen ({SA.state(m, SA.K["ARTIST"], ARTIST_ID)})')
        h, rs, asked = SS.listing(m, LS_ALBUMS, arow)
        expect(len(rs) == 4 and rs[3]['id'] == -2, f'covers={covers}: three albums and the All Songs row ({[r["title"] for r in rs]})')
        # a playlist's tap
        m = page_machine(site())
        synced(m)
        prow = row_named(m, SS.LS_PLAYLISTS, 'On Repeat')
        m.thread = None
        asked = [SA.call(m, 'sba_cover', f'cv-{i}') for i in range(covers)]
        th0 = m.thread
        h, rs, asked = SS.listing(m, SS.LS_PLAYLISTS, prow, run=False)
        th = m.thread or th0
        drain_all(m, th)
        expect(SA.state(m, SA.K['PLAYLIST'], PL_ID)[0] == SA.ST['OK'], f'covers={covers}: getPlaylist stored ({SA.state(m, SA.K["PLAYLIST"], PL_ID)}, {m.curl_site.views()[-4:]})')
        h, rs, asked = SS.listing(m, SS.LS_PLAYLISTS, prow)
        expect(len(rs) == 40, f'covers={covers}: the playlist lists its 40 tracks ({len(rs)})')
    # sbn_urlenc leaves no terminator: with a dirty stack (the request URL is a stack buffer) the id-only requests must still be exactly the expected URLs
    site_ = site()
    m = page_machine(site_)
    synced(m)
    arow, prow = row_named(m, SS.LS_ARTISTS, 'Back On Earth'), row_named(m, SS.LS_PLAYLISTS, 'On Repeat')
    m.u.mem_write(STACK - 0x20000, b'A' * 0x20000)
    for which, row_, ident in ((LS_ALBUMS, arow, ARTIST_ID), (SS.LS_PLAYLISTS, prow, PL_ID)):
        m.thread = None
        SS.listing(m, which, row_, run=False)
        drain_all(m, m.thread)
    ids = [(u.split('/rest/')[1].split('.view')[0], u.split('&id=')[1]) for u in site_.urls if '&id=' in u]
    expect(('getArtist', ARTIST_ID) in ids and ('getPlaylist', PL_ID) in ids, f'a dirty stack: getArtist and getPlaylist URLs end with exactly the id ({ids})')
    # the artist's All Songs row (ID_ALL_SONGS, the artist's id in the path) is its own scope: the artist's songs, never getAlbum(artist id)
    site_ = site(); m = page_machine(site_); synced(m)
    arow = row_named(m, SS.LS_ARTISTS, 'Back On Earth')
    SS.listing(m, LS_ALBUMS, arow); h, rs, _ = SS.listing(m, LS_ALBUMS, arow)
    rec = m.deques[h][-1]
    expect((rs[-1]['id'], rs[-1]['path']) == (-2, 'nd://' + ARTIST_ID), f'the All Songs row ({rs[-1]})')
    n0 = len(site_.urls)
    for _ in range(4): SS.listing(m, SS.LS_SONGS, rec)
    asked = [(u.split('/rest/')[1].split('.view')[0], u.split('&id=')[1] if '&id=' in u else '') for u in site_.urls[n0:] if 'getCoverArt' not in u]
    expect(len(asked) == 3 and ('getAlbum', ARTIST_ID) not in asked and all(v == 'getAlbum' for v, _ in asked), f'getAlbum of each album ({asked})')


def state(ctx):
    """lib_nd's state for the whole-library lists (scope NULL: Albums, Artists, Playlists, Favorites come with the sync, Songs with its own paging): LOADING before and while a request runs, OFFLINE with no
    Wi-Fi and nothing cached, FAILED after a failed request, READY once the server answered, even with nothing in the list."""
    expect = ctx.expect
    F_STATE = 56
    LS_ARTISTS, LS_PLAYLISTS, LS_FAVORITES = 1, 3, 4
    lists = (LS_ALBUMS, LS_ARTISTS, LS_PLAYLISTS, LS_FAVORITES, LS_SONGS)
    st = lambda m, which: SS.call(m, F_STATE, SS.LIB, which, 0)
    LOADING, FAILED, OFFLINE = 1, 2, 3
    m = page_machine()
    expect([st(m, w) for w in lists] == [LOADING] * 5, f'nothing asked, Wi-Fi up: every list is on its way ({[st(m, w) for w in lists]})')
    m.wifi = -1
    expect([st(m, w) for w in lists] == [OFFLINE] * 5, f'nothing asked and no Wi-Fi: OFFLINE ({[st(m, w) for w in lists]})')
    m.wifi = 4
    # a failing server: the list read asks, the state is LOADING while it runs and FAILED after it
    m = page_machine(demo_site(getAlbumList2={'rc': 6}, getArtists={'rc': 6}, getPlaylists={'rc': 6}, getStarred2={'rc': 6}))
    m.thread = None
    SS.call(m, SS.F_LIST, SS.LIB, LS_ARTISTS, 0)
    expect(m.thread and [st(m, w) for w in (LS_ALBUMS, LS_ARTISTS, LS_PLAYLISTS, LS_FAVORITES)] == [LOADING] * 4, 'the sync is running: LOADING')
    SA.drain(m, m.thread)
    expect([st(m, w) for w in (LS_ALBUMS, LS_ARTISTS, LS_PLAYLISTS, LS_FAVORITES)] == [FAILED] * 4, f'the sync failed: FAILED ({[st(m, w) for w in (LS_ALBUMS, LS_ARTISTS, LS_PLAYLISTS, LS_FAVORITES)]}, {SA.state(m, SA.K["SYNC"])})')
    # a request that failed for want of Wi-Fi says so
    m = page_machine()
    m.wifi = -1
    SS.call(m, SS.F_LIST, SS.LIB, LS_ARTISTS, 0)
    expect(st(m, LS_ARTISTS) == OFFLINE, 'no Wi-Fi: OFFLINE')
    # a sync that finished: READY, also for the lists the server has none of
    m = page_machine()
    synced(m)
    expect([st(m, w) for w in (LS_ALBUMS, LS_ARTISTS, LS_PLAYLISTS, LS_FAVORITES)] == [0] * 4 and not SS.listing(m, LS_PLAYLISTS)[1], 'the sync finished: READY, even for the empty Playlists')
    # the songs list: asked by the list read, FAILED when the server does not answer
    m = page_machine(demo_site(search3={'rc': 6}))
    m.thread = None
    SS.call(m, SS.F_LIST, SS.LIB, LS_SONGS, 0)
    expect(m.thread and st(m, LS_SONGS) == LOADING, 'the Songs list is asked for: LOADING')
    SA.drain(m, m.thread)
    expect(st(m, LS_SONGS) == FAILED, 'and FAILED when the server did not answer')


def genre(ctx):
    """A genre's scope (sbs_genre_scope): lib_nd's Albums of it come from the genre's own list, asked for by the whole name."""
    expect = ctx.expect
    F_STATE = 56
    name = 'Progressive Rock / Post-Rock, Instrumental and other long genre names that no server id would hold'
    m = page_machine()
    asked, base = [], m._hook

    def hook(u, address, size, user):
        if address == PSYMS['sba_fetch_genre']:
            asked.append(m.read_cstr(u.reg_read(UC_MIPS_REG_A0)))
            u.reg_write(UC_MIPS_REG_V0, 0); u.reg_write(UC_MIPS_REG_PC, u.reg_read(UC_MIPS_REG_RA)); return
        base(u, address, size, user)

    m._hook = hook
    m.handlers[PSYMS['sba_fetch_genre']] = 'sba_fetch_genre'
    h = m.call(PSYMS['sbs_genre_scope'], a0=m.cstr(name), count=2000000)
    row = m.deques[h][0]
    rec = SS.listing(m, LS_ALBUMS, row, run=False)
    expect(asked == [name] and rec[1] == [], f'the genre is asked for by name ({asked})')
    expect(SS.call(m, F_STATE, SS.LIB, LS_ALBUMS, row) == 1, 'nothing yet, Wi-Fi up: loading')
    m.wifi = -1
    expect(SS.call(m, F_STATE, SS.LIB, LS_ALBUMS, row) == 3, 'nothing cached and no Wi-Fi: offline')
    expect(not SS.listing(m, SS.LS_SONGS, row, run=False)[1], 'a genre has albums only')


SECTIONS = [album, gen, songs, artist_pl, state, genre]
