"""Manual shots, chapters 2 and 9-11 (streaming, Listening Stats, connectivity/display/power, Settings) (tools/preview/preview_manual.py).
Real frames of the build (manual_frames.py)."""
import json
import manual_frames as F, manual_sample as M
from manual_frames import live
from manual_shots_home import home

# ---- Radio
STATIONS = [('BBC Radio 3', 'United Kingdom', 'AAC', 128), ('Radio Paradise', 'United States', 'AAC', 128), ('FIP', 'France', 'AAC', 192),
            ('SWR3', 'Germany', 'MP3', 128), ('Triple J', 'Australia', 'AAC', 64), ('SomaFM Groove Salad', 'United States', 'MP3', 128)]


def my_stations(h):
    """My Stations, each with its logo."""
    R = h.sibling('lvradio'); url = lambda i: f'https://logo.example/{i}.png'
    favs = '#EXTM3U\n' + ''.join(f'#M1+:{c}\t{codec}\t{rate}\t{url(i)}\n#EXTINF:-1,{n}\nhttp://radio.example/{i}\n' for i, (n, c, codec, rate) in enumerate(STATIONS))
    m = F.answers(F.machine(R.machine, favs=favs), pc_cover_ok=1)
    for i, (n, *_) in enumerate(STATIONS):
        logo = M.art_image('station', n); key = m.call(h.PSYMS['rd_logo_hash'], a0=m.buf(url(i)), count=100000); path = f'{R.R.RADIO_DIR}/.logos/{key:08x}.jpg'
        if logo: F.picture(m, path, logo, 264)
    m.call(h.PSYMS['radio_open'], count=R.BIG); R.rest(m); R.row(m, 0); return F.rest(m), R


@live
def radio(h): return my_stations(h)[0]


def station(h, name):
    """Radio Now Playing on that station, live."""
    m, R = my_stations(h); i = [s[0] for s in STATIONS].index(name)
    if i > 4: F.drag(m, 400, 300)
    m.tap_at(150, 50 + 52 + 60 * i + 30 - m.call(h.PSYMS['lvl_off'], count=1000)); F.answers(m, rd_state=2, rd_running=1); return F.rest(m)


@live
def radio_np(h):
    m = station(h, 'SomaFM Groove Salad'); F.answers(m, rd_meta_head=M.NOW.title, rd_meta_sub=M.NOW.artist, rd_meta_serial=7); return F.rest(m)


# ---- Subsonic
@live
def subsonic_root(h):
    N = h.sibling('lvnd')
    albums = [N.album(i, a[0], f'2026-01-{20 - i:02d}T00:00:00Z') | {'artist': a[1]} for i, a in enumerate(M.ALBUMS[:8])]

    def covers(m):
        for i, a in enumerate(M.ALBUMS[:8]):
            path = '%s/%08x-168.jpg' % (N.SA.COVERS, N.SA.fnv(f'cv-{i:02d}'))
            m.put(path, N.SA.JPEG)
            F.picture(m, path, F.cover(a[0]), 168)

    m = N.library(albums, albums[3:8], albums[1:6], make=lambda **kw: F.machine(N.LVND, **kw), before=covers)
    return F.rest(m)


@live
def subsonic_folders(h):
    N = h.sibling('lvnd'); index = {}
    for n in {a[1] for a in M.ALBUMS}: index.setdefault((n[4:] if n.startswith('The ') else n)[0], []).append(n)
    body = {'subsonic-response': {'status': 'ok', 'version': '1.16.1', 'indexes': {'index': [{'name': k, 'artist': [{'id': n, 'name': n} for n in sorted(v)]} for k, v in sorted(index.items())]}}}
    m = F.machine(N.LVND, site=N.NF.site(getIndexes={'body': json.dumps(body).encode()})); _, th = m.open_folders(); N.flush(m, th); return F.rest(m)


@live
def subsonic_signin(h):
    N = h.sibling('lvnet'); m = F.machine(N.LVNDSrv, configured=False); m.open_login()
    def text(t):   # (the last letter by its key, which tells the page)
        m.call(h.PSYMS['lvkb_set_text'], a0=m.cstr(t[:-1]), count=N.BIG); m.tick(18); N._type_str(m, t[-1])
    text('https://music.example.com'); m.tap_at(*N.KB_GO_XY); m.settle(); text('demo'); m.tap_at(*N.KB_GO_XY); m.settle(); text('hunter'); return F.rest(m)


# ---- Tidal
TIDAL = ['After Hours', 'Currents', 'Future Nostalgia', 'IGOR', 'Rumours', 'Lover', 'In Rainbows', 'Hotel California', 'Loud', 'Golden Hour', 'Evolve', 'SOS',
         'Random Access Memories', 'Hounds of Love', 'Happier Than Ever', 'Homogenic', 'Abbey Road', 'Hot Pink', 'channel ORANGE', 'Off the Wall']   # (an entry's cover is its place here)
TIDAL_ARTISTS = ['Dua Lipa', 'Tame Impala']


def tidal(h, tab):
    """Tidal's home on one of its views: 0 For You, 1 Discover, 2 Collection."""
    T = h.sibling('tidal'); albums = [(n, F.album_of(n)[1]) for n in TIDAL]

    def some(kind, places, names=None):
        """Entries of one kind with the covers of these places; names: (title, line under it) in place of the album's own."""
        out = []
        for i, p in enumerate(places):
            x = T.v2_items(kind, [names[i] if names else albums[p]], p)[0]; d = x['data']; cover = T.COVER_ID % p
            if kind == 'TRACK': d['album']['cover'] = cover
            else: d[{'ALBUM': 'cover', 'PLAYLIST': 'squareImage', 'ARTIST': 'picture'}[kind]] = cover
            out.append(x)
        return out
    first = len(albums)   # (the artists' photos come after the covers)
    for_you = [T.v2_group('SHORTCUT_LIST', '', some('ARTIST', [first], [(TIDAL_ARTISTS[0], '')]) + some('ALBUM', [1]) + some('PLAYLIST', [3], [('Late Night Drive', '')]) + some('ALBUM', [4])
                          + some('ARTIST', [first + 1], [(TIDAL_ARTISTS[1], '')]) + some('ALBUM', [6]), more=False),
               T.v2_group('COMPACT_GRID_CARD', 'Recently played', some('ALBUM', [0, 9, 2, 12, 5])), T.v2_group('HORIZONTAL_LIST', 'Albums you may like', some('ALBUM', [13, 15, 7, 10]))]
    tracks = [(album[5][0][0], album[1]) for album in map(F.album_of, TIDAL)]

    def site(url, opts):
        answer = lambda items: json.dumps({'totalNumberOfItems': len(items), 'items': items}).encode(); data = lambda *a: [x['data'] for x in some(*a)]
        if '/home/feed/static' in url: body = json.dumps({'uuid': 'u', 'page': {'cursor': None}, 'items': for_you}).encode()
        elif '/home/feed/editorial' in url: body = json.dumps({'uuid': 'u', 'page': {'cursor': None}, 'items': []}).encode()
        elif '/featured/' in url and '/albums' in url: body = answer(data('ALBUM', [14, 11, 17, 8, 10] if '/new/' in url else [0, 2, 5]))
        elif '/featured/' in url and '/tracks' in url: body = answer(data('TRACK', [2, 12, 7, 18, 19], [tracks[p] for p in (2, 12, 7, 18, 19)]))
        elif '/favorites/albums' in url: body = answer([{'item': x} for x in data('ALBUM', [16, 1, 3, 13, 6])])
        else: body = T.EMPTY_BODY
        return {'code': 200, 'body': body}

    m = F.machine(T.LVTD, signed_in=True); m.curl_site = site; m.thread = None
    for i, im in enumerate([F.cover(n) for n in TIDAL] + [M.artist_photo(n) or F.cover('Parachutes') for n in TIDAL_ARTISTS]): m.fetched(i, *F.raw(im, 320)[1:])
    m.call(h.PSYMS['lvtd_root_open'], count=T.BIG); T.arrive(m)
    if tab: m.tap_at(T.TAB_X[tab], T.TAB_Y)
    for _ in range(4): T.arrive(m)
    return F.rest(m)


@live
def tidal_for_you(h): return tidal(h, 0)
@live
def tidal_discover(h): return tidal(h, 1)
@live
def tidal_collection(h): return tidal(h, 2)


@live
def scrobble_settings(h):
    U = h.sibling('scrobup'); accounts = U.ini(name='demo') + '\n[LASTFM]\nUSER=demo\nPASSWORD=secret\nAPI_KEY=key\nAPI_SECRET=secret\n'
    return F.settings(h, 'm1plus_scrobbling', {'scrobbling': '1', 'scrobble-auto': '1'}, card={U.INI: accounts})


# ---- Wi-Fi, Bluetooth
@live
def wifi_transfer(h):
    m = F.settings(h, 'm1plus_wifitransfer', net=1); m.tap_at(160, 364); return F.rest(m)


@live
def wifi_settings(h):
    N = h.sibling('lvnet'); wpa = '[WPA2-PSK-CCMP][ESS]'
    s = N.WF.Supp(scan=[(-45, wpa, b'Home'), (-52, wpa, b'Home 5G'), (-61, wpa, b'Studio'), (-68, '[ESS]', b'Cafe Guest'), (-78, wpa, b'Neighbour')], known=[(b'Home', {'key_mgmt': 'WPA-PSK', 'psk': '"secret123"'})])
    s.state, s.cur, s.ip = 'COMPLETED', 0, '192.168.1.20'
    m = F.machine(N.LVWifi, supp=s); m.open_wifi(); m.tick(120); return m


@live
def bluetooth_settings(h):
    N = h.sibling('lvnet'); a, b, c = (N.BT.mac(i) for i in (1, 2, 3))
    m = F.machine(N.LVBT, coding=4, paired=[(a, 'AirPods Pro'), (b, 'Car Stereo')], others=[(c, 'JBL Flip 6')], linked=[(3, a)])
    m.u.mem_write(N.BT.D['BT_LINKSTATUS'], b'\1'); m.setword(N.BT.D['BT_SHOWCODING'], 4); m.open_bt(); m.tick(120); return m


# ---- Appearance, LED, battery
@live
def appearance(h): return F.settings(h, 'm1plus_appearance')
@live
def accent_picker(h): return F.settings(h, 'm1plus_accent')
@live
def led_settings(h): return F.settings(h, 'm1plus_ledlight', {'led-dynamic': '1'})


def battery(h):
    """A day of Battery History: a charge in the night, then a day of listening."""
    X = h.sibling('lvextra_pages'); m = F.machine(X.LVEX); m.fs[X.BH_FILE] = b'1\n'; m.call(h.PSYMS['bh_poll'], count=4000000); level = 62.0
    m.bh_step(0, gauge=int(level))
    for i in range(1, 24 * 12):   # five minutes a step
        hour = i / 12; charging = 6 <= hour < 8.5
        lit = not charging and i % 9 in (0, 1); play = 2 if 1 <= hour < 4 or 11 <= hour < 13 or 17 <= hour < 20.5 else 0
        level = min(100, level + 1.6) if charging else max(5, level - .04 - .13 * (play > 0) - .22 * lit)
        m.status = play; m.bh_step(300, lit=lit, play=play, status=b'Charging\n' if charging else b'Discharging\n', gauge=int(level))
    m.screen(True); m.call(h.PSYMS['lvbh_open'], count=X.BIG); return F.rest(m)


@live
def battery_history(h): return battery(h)


@live
def battery_activity(h):
    m = battery(h)
    for _ in range(3): F.drag(m, 420, 80)
    return F.rest(m)


# ---- Storage and Files
KB, MB, GB = 1 << 10, 1 << 20, 1 << 30
ALBUM_FILES = {'Artwork': {f'{i}.jpg': 1600 * KB for i in range(6)}, 'cover.jpg': 1220 * KB, '01 Grenade.flac': 29779558, '02 Just the Way You Are.flac': 27367833, '03 Our First Time.flac': 31142707,
               '03 Our First Time.lrc': 2 * KB, 'rip.log': 11 * KB}


def card(h, top=False):
    """A 128 GB card."""
    T = h.sibling('lvfiles')
    tree = {'Music': {'Bruno Mars': {'Doo-Wops & Hooligans': ALBUM_FILES}, 'More': {f'{i}.flac': 7 * GB for i in range(10)}, 'b.flac': 1300 * MB}, 'Podcasts': {f'{i}.mp3': 592 * MB for i in range(9)},
            'Audiobooks': {f'{i}.m4b': 673 * MB for i in range(7)}, 'Subsonic': {f'{i}.flac': 281 * MB for i in range(12)}, 'screenshots': {f'{i}.png': 440 * KB for i in range(46)}, 'update.bin': 28 * MB}
    return T, F.machine(T.Card, tree=tree, total_mb=121958, free_mb=32666)


@live
def storage(h):
    T, m = card(h); m.page('lvstorage_open'); return F.rest(m)


@live
def files(h):
    T, m = card(h); m.page('lvfiles_open', T.CARD + '/Music/Bruno Mars/Doo-Wops & Hooligans'); return F.rest(m)


# ---- Settings, Listening Stats, Home Screen
@live
def settings(h): return F.settings(h, 'm1plus_settings')
@live
def settings_library(h): return F.settings(h, 'm1plus_library')


def heard(h):
    """The month files of a week of listening to the sample library, up to the statistics tests' Sunday."""
    LS = h.sibling('listens'); out = {}
    week = ((0, 38), (1, 64), (2, 22), (3, 81), (4, 47), (5, 96), (6, 55))   # (day, minutes)
    picks = (('Abbey Road', 0), ('Lover', 1), ('Hotel California', 0), ('Evolve', 3), ('Thriller', 3), ('Loud', 1), ('Future Nostalgia', 4), ('Rumours', 0), ('After Hours', 5), ('Random Access Memories', 2)); n = 0
    for back, minutes in [(d - 7, m // 2) for d, m in week] + list(week):
        t, left = LS.utc(2026, 11, 30, 8) + back * 86400, minutes * 60
        while left > 0:
            a, i = picks[(n * n + n // 3) % len(picks)]; n += 1; album = F.album_of(a); title, secs = album[5][i]
            month = '2026-12' if t >= LS.utc(2026, 12, 1) else '2026-11'
            out[month] = out.get(month, 'M1L1\n') + LS.ln(t, 0, secs, album[1], album[0], title, f'/mnt/mmc/Music/{album[1]}/{album[0]}/{i + 1:02d} {title}.flac', length=secs, track=i + 1)
            t += secs + 900 * (n % 4 == 0); left -= secs
    return out


def stats(h):
    S = h.sibling('lvstats'); m = F.machine(S.LVST, fixture=heard(h)); F.library(m); m.open_stats(); return F.rest(m)


@live
def stats_week(h): return stats(h)


@live
def stats_top(h):
    """Most Played, the week's songs."""
    m = stats(h)
    for _ in range(3): F.drag(m, 380, 80)
    m.thread = None; m.tap_at(160, 50 + 446 - m.call(h.PSYMS['lvst_off'], count=100000) + 32); m.drain_worker(); return F.rest(m)


@live
def stats_home(h):
    """The end of Home: the Last 7 Days card."""
    S = h.sibling('lvstats'); LS = S.LS

    def before(m):
        m.wall, m.card_mounted, m.thread = S.LSP.NOW, True, None; m.dirs.update({'/mnt/mmc', '/mnt/mmc/.m1plus', LS.DIR})
        m.fs.update({f'{LS.DIR}/{k}': v.encode() for k, v in heard(h).items()})
    m = home(h, recent=('Happier Than Ever', 'Evolve', 'Future Nostalgia', 'Hounds of Love', 'IGOR', 'Loud'), before=before); m.thread = None; m.call(h.PSYMS['lhc_tick'], count=S.L.BIG)
    if m.thread: fn, arg = m.thread; m.thread = None; m.call(fn, a0=arg, count=400000000); m.call(h.PSYMS['lhc_tick'], count=S.L.BIG)
    F.rest(m)
    for _ in range(4): F.drag(m, 380, 80)
    return F.rest(m)


def editor(h, sym):
    E = h.sibling('lvedit'); m = F.machine(E.LVE); m.open_sym(sym); return F.rest(m), E


@live
def mainmenu_drag(h):
    """Main Menu while Songs is dragged up."""
    m, E = editor(h, 'lvedit_mainmenu_open'); y = lambda i: E.NAV_H + E.CAP_H + E.ROW_H * i + E.ROW_H // 2
    m.point('down', E.GRIP_X, y(3)); m.tick(2)
    for i in range(1, 9): m.point('move', E.GRIP_X, y(3) - 84 * i // 8); m.tick()
    m.tick(30); return m


@live
def sections_settings(h): return editor(h, 'lvedit_sections_open')[0]


SHOTS = {'stats-week': stats_week, 'stats-top': stats_top, 'stats-home': stats_home, 'sections-settings': sections_settings, 'mainmenu-drag': mainmenu_drag, 'radio': radio, 'radio-np': radio_np,
         'subsonic-root': subsonic_root, 'subsonic-folders': subsonic_folders, 'subsonic-signin': subsonic_signin, 'tidal-for-you': tidal_for_you, 'tidal-discover': tidal_discover, 'tidal-collection': tidal_collection,
         'scrobble-settings': scrobble_settings, 'wifi-transfer': wifi_transfer,
         'wifi-settings': wifi_settings, 'bluetooth-settings': bluetooth_settings, 'appearance': appearance, 'accent-picker': accent_picker, 'led-settings': led_settings,
         'battery-history': battery_history, 'battery-activity': battery_activity, 'settings': settings, 'settings-library': settings_library, 'storage': storage, 'files': files}
