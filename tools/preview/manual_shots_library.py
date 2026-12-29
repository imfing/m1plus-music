"""Manual shots, chapters 4 and 5 (Browse Your Music, Playlists): Cover Flow, Albums, Artists, Genres, Songs, Recently Added, Folders,
Search, Split Artists / Genres, multi-select, the Playlists grid, a playlist in Edit and the Playlist Cover page
(tools/preview/preview_manual.py). Real frames of the build (manual_frames.py)."""
import manual_frames as F, manual_sample as M
from manual_frames import live

LATEST = ('Golden Hour', 'After Hours', 'Loud', 'Dookie', 'Evolve', 'Lover', 'Hotel California', 'Currents')   # Recently Added
FIRST = ('Dookie', 'Evolve', 'Happier Than Ever', 'Lover')   # the Albums page opens on these; the other albums it has come after them by title (which leaves out The)


def cover_flow(h, at='FOR YOU'):
    C = h.sibling('lvcover'); m = F.machine(C.LVCF, albums=2, start=1); F.library(m); F.now(m, 3, at); m.open_cf(); F.rest(m)
    m.tap_at(236, 25); m.tick(10); C.L.pick(m, 'Playing Album'); return F.rest(m)


@live
def coverflow(h): return cover_flow(h)


@live
def cf_menu(h):
    m = cover_flow(h); m.tap_at(236, 25); m.tick(40); return m


@live
def cf_scrub(h):
    """The scrubber under the finger: the swell, the letter and the counter."""
    m = cover_flow(h); m.point('down', 180, h.O['CF_SCRUB_Y'] + 30); m.tick(4); m.point('move', 196, h.O['CF_SCRUB_Y'] + 30); m.tick(30); return m


def albums(h, view=1, cols=2, sort=0):
    L = h.sibling('lvgl'); m = F.machine(L.LVN); F.library(m, [a for a in F.LIB if a[0] in FIRST or a[0][0].isalpha() and a[0].lower().removeprefix('the ') > FIRST[-1].lower()]); F.now(m, 0, 'Rumours')
    m.fs[L.VIEW], m.fs[L.COLS], m.fs[L.SORT_FILE] = (b'%d\n' % v for v in (view, cols, sort))
    m.open(); return F.rest(m)


@live
def albums_grid(h): return albums(h)
@live
def albums_wall(h): return albums(h, cols=4)
@live
def albums_list(h): return albums(h, view=0)


@live
def albums_year(h):
    m = albums(h, cols=3); m.menu(6); return F.rest(m)


@live
def albums_card(h):
    m = albums(h); m.tap_at(237, 25); return F.rest(m)


def artist_machine(h):
    """The library's artists with their photos, and each one's albums."""
    L, O = h.sibling('lvgl'), h.O; m = F.machine(L.LVR); F.library(m)
    names = sorted({a[1] for a in F.LIB}, key=lambda n: (n[4:] if n.startswith('The ') else n).lower())
    m.class_lists[O['CLASS_ARTISTS']] = [h.artist_rec(m, n, i + 1) for i, n in enumerate(names)]
    m.class_lists[O['CLASS_GENRES']] = [h.artist_rec(m, g, i + 1) for i, g in enumerate(sorted({a[3] for a in F.LIB}))]
    for n in names:
        mine = sorted((a for a in F.LIB if a[1] == n), key=lambda a: a[2])
        m.artist_albums[F.latin(n)] = [m.by[a[0]][0] for a in mine]; m.artist_songs[F.latin(n)] = m.artist_songs[F.latin(F.latin(n))] = [r for a in mine for r in m.by[a[0]][1]]   # (the harness's artist query encodes the name twice)
        photo = M.artist_photo(n)
        for d in (44, 168) if photo else (): F.picture(m, f'{L.AR.AP_DIR}/a{L.AR.ap_key(n):08x}-{d}.jpg', photo, d)
    return m


@live
def artists(h):
    m = artist_machine(h); m.show(); return F.rest(m)


def artist_page(h, name):
    m = artist_machine(h); m.artist(F.latin(name)); return F.rest(m)


@live
def artist_albums(h): return artist_page(h, 'Michael Jackson')
@live
def ed_sheeran(h): return artist_page(h, 'Ed Sheeran')


@live
def genres(h):
    m = artist_machine(h); m.show(h.O['HOME_GENRE']); return F.rest(m)


def song_machine(h, **kw):
    L, O = h.sibling('lvgl'), h.O; m = F.machine(L.LVG, **kw); F.library(m)
    m.class_lists[O['CLASS_RECENTADD']] = [r for k in range(5) for a in LATEST for r in m.by[a][1][k:k + 1]]
    return m


@live
def songs(h):
    m = song_machine(h); m.show(); return m


@live
def recent_songs(h):
    m = song_machine(h); m.show('songs_open_list', h.O['HOME_RECENTADD']); return F.rest(m)


@live
def recent_albums(h):
    L = h.sibling('lvgl'); m = song_machine(h, files={L.RV_VIEW: b'1\n'}); m.show('songs_open_list', h.O['HOME_RECENTADD']); return F.rest(m)


def genre(h, view=b'1g210\n', card=False):
    """A genre's albums or songs, or the "..." card over them."""
    L, O = h.sibling('lvgl'), h.O; m = song_machine(h, files={L.GENRE_VIEW: view})
    m.genre_songs['Rock', 0] = [r for a in F.LIB if a[3] == 'Rock' for r in m.by[a[0]][1]]
    m.show('songs_open_genre', m.cstr('Rock'), 0); F.rest(m)
    if card: m.tap_at(O['NAV_VIEW_X'] + 23, 25)
    return F.rest(m)


@live
def genre_albums(h): return genre(h)


@live
def genre_albums_card(h): return genre(h, card=True)


@live
def genre_songs_card(h): return genre(h, b'0g210\n', card=True)


@live
def folders_browser(h):
    """An album's folder, its songs with the album's cover."""
    L, FO = h.sibling('lvgl'), h.sibling('folders'); held = F.album_of('Doo-Wops & Hooligans'); album, artist = held[:2]; top = f'/mnt/mmc/Music/{artist}/{album}'
    names = [f'{i + 1:02d} {t}.flac' for i, (t, _) in enumerate(held[5])]
    FO.TREE.update({'/mnt/mmc': [(FO.T_DIR, 'Music')], '/mnt/mmc/Music': [(FO.T_DIR, artist)], f'/mnt/mmc/Music/{artist}': [(FO.T_DIR, album)],
                    top: [(FO.T_DIR, 'Artwork')] + [(FO.T_FILE, n) for n in names], f'{top}/Artwork': [(FO.T_FILE, 'x.flac')]})
    m = L.lv_folders(flag=1, open_it=False); F.dress(m); F.library(m, [held]); m.class_lists[0xf001] = m.songs
    m.call(h.PSYMS['folders_open'], a0=4, count=L.BIG); m.settle()
    for n in ('SD', 'Music', artist, album): m.tap_row(n)
    return F.rest(m)


@live
def search(h):
    S = h.sibling('lvsearch'); m = F.machine(S.LVSearchMachine); F.library(m)
    m.class_lists[h.O['CLASS_ARTISTS']] = [h.artist_rec(m, n, i + 1) for i, n in enumerate(sorted({a[1] for a in F.LIB}))]
    photo = M.artist_photo('Radiohead'); AR = h.sibling('lvgl').AR
    if photo: F.picture(m, f'{AR.AP_DIR}/a{AR.ap_key("Radiohead"):08x}-44.jpg', photo, 44)
    m.call(h.PSYMS['search_open'], count=S.BIG); m.settle()
    for i, ch in enumerate('Radio'): m.tap_key(ch, page='abc' if i else 'ABC')
    m.wait_debounce(); m.tick(60); return F.rest(m)


@live
def split_artists(h): return F.settings(h, 'm1plus_artistsplit', {'library-artist-split': '1'})
@live
def split_genres(h): return F.settings(h, 'm1plus_genresplit', {'library-genre-split': '1'})


@live
def multiselect(h):
    """An album's songs in select mode, two marked."""
    L = h.sibling('lvgl'); m = F.machine(L.LVN); F.library(m, [F.album_of('Thriller'), F.album_of('Abbey Road')]); m.open(); m.settle(); m.tick(60); m.tap_at(230, 200); F.rest(m)
    m.tap_at(237, 25); L.pick(m, 'Select'); F.rest(m)
    for i in (1, 3): m.tap_at(150, 50 + h.O['SG_TITLE_H'] + 52 * i + 26); m.tick(20)
    return F.rest(m)


@live
def playlists_grid(h):
    L = h.sibling('lvgl'); m = F.machine(L.LVPL, lists=()); F.library(m)
    for i, (name, albums_) in enumerate(M.PLAYLISTS):
        rec = m.record(album='', artist='', title=name, rid=i + 1); m.setword(rec + h.O['REC_DISC'], i + 1); m.playlists.append(rec)
        m.playlist_songs[i + 1] = [r for k in range(3) for a in albums_ for r in m.by[a][1][k:k + 1]]
    m.open(); m.rest(); return F.rest(m)


@live
def playlist_edit(h):
    """Road Trip in Edit, one song marked."""
    O = h.O; m = song_machine(h)
    picks = ('Believer', "What's My Name?", 'Just the Way You Are', 'Hotel California', 'Whatever It Takes', 'Only Girl (In The World)', 'The Lazy Song')
    title = lambda r: m.read_cstr(m.word(r + O['REC_TITLE'])); by = {title(r): r for _, rows in m.by.values() for r in rows}
    rows = m.playlist_songs[7] = [by[t] for t in picks]
    for i, r in enumerate(rows): m.setword(r + O['REC_DISC'], 7); m.setword(r + O['REC_ID'], 1000 + i)
    m.playlist('Road Trip'); m.card(0); F.rest(m); m.tap_at(150, 380); return F.rest(m)


@live
def playlist_cover(h):
    X = h.sibling('lvextra_pages'); m = F.machine(X.LVEX); F.library(m); keys = m.alloc(16)
    for i, a in enumerate(F.album_of(n) for n in dict(M.PLAYLISTS)['Road Trip']): m.setword(keys + 4 * i, h.album_key(a[1], a[0]))
    m.call(h.PSYMS['lvplcover_open'], a0=7, a1=m.cstr('Road Trip'), a2=keys, a3=4, count=X.BIG); m.tick(18); F.rest(m)
    m.tap_at(62, 240); return F.rest(m)


SHOTS = {'coverflow': coverflow, 'cf-menu': cf_menu, 'cf-scrub': cf_scrub, 'albums-grid': albums_grid, 'albums-list': albums_list, 'albums-wall': albums_wall, 'albums-year': albums_year,
         'albums-card': albums_card, 'artists': artists, 'artist-albums': artist_albums, 'genres': genres, 'songs': songs, 'recent-songs': recent_songs, 'recent-albums': recent_albums,
         'genre-albums': genre_albums, 'genre-albums-card': genre_albums_card, 'genre-songs-card': genre_songs_card,
         'folders-browser': folders_browser, 'search': search, 'split-artists': split_artists, 'split-genres': split_genres, 'multiselect': multiselect,
         'playlists-grid': playlists_grid, 'playlist-edit': playlist_edit, 'playlist-cover': playlist_cover,
         'artist-albums-light': F.lit(ed_sheeran), 'albums-grid-light': F.lit(albums_grid)}
