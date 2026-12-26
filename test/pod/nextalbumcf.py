"""Continue with Next Album from Cover Flow (patch/lvcover.c lcf_open_album, patch/nextalbum.c): a tap on the centre cover notes the albums in the order the shelf shows
them (the saved sort and direction), the artist's page notes its scope and artist row, the All albums card is not in the note, and the note is gone when cc_open_album returns."""
from harness import *   # noqa: F401,F403  (test/patch.py initialises the harness before loading a module)

NA = sibling('nextalbum')
LVC = sibling('lvcover')
SORT = '/mnt/data/m1plus/albums-sort'


def library_tests(ctx):
    """The library shelf: stock order, Z-A, and the saved Artist order; the tapped cover is the stock row; the setting off notes nothing."""
    expect = ctx.expect
    keys = lambda m, order: [album_key(m.read_cstr(m.word(m.showlist[i] + O['REC_ARTIST'])),
                                       m.read_cstr(m.word(m.showlist[i] + O['REC_ALBUM']))) for i in order]

    def cover(sort_file=None, setting=True, centre=0, albums=3):
        m = NA.snap(LVC.LVCF(albums=albums))
        if sort_file is not None: m.fs[SORT] = sort_file
        if setting: m.fs[NA.FILE] = b'1\n'
        m.open_cf()
        for _ in range(centre):
            m.tap_at(270, 200); m.settle()
        m.tap_at(160, 200); m.tick(4)
        return m

    m = cover()
    expect(m.noted and m.noted['keys'] == keys(m, [0, 1, 2]) and m.noted['scope'] == 0 and m.noted['artist'] == 0 and NA.state(m)['pending'] is None,
           'the stock order: the three albums\' keys, no scope, no artist; the note is gone once the opener returns')
    m.destroy()
    m = cover(centre=2)
    expect(m.noted and m.noted['keys'] == keys(m, [0, 1, 2]) and m.opened_albums[-1:] == [(0, 0, 2)],
           'a tap on the third cover opens stock row 2 with the whole list noted')
    m.destroy()
    m = cover(sort_file=b'a\n')   # Title, Z-A: the shelf shows the albums reversed, the centre cover is stock row 2
    expect(m.noted and m.noted['keys'] == keys(m, [2, 1, 0]) and m.opened_albums[-1:] == [(0, 0, 2)],
           'Z-A: the keys in the order shown; the centre cover is stock row 2')
    m.destroy()
    m = cover(sort_file=b'1\n')
    order = sorted(range(3), key=lambda i: (m.read_cstr(m.word(m.showlist[i] + O['REC_ARTIST'])),
                                            m.read_cstr(m.word(m.showlist[i] + O['REC_ALBUM']))))
    expect(m.noted and m.noted['keys'] == keys(m, order), 'the Artist order: the keys by artist')
    m.destroy()
    m = cover(setting=False)
    expect(m.noted is None and m.opened_albums[-1:] == [(0, 0, 0)], 'setting off: the album opens as before, nothing is noted')
    m.destroy()
    m = cover(albums=1)
    expect(m.noted and m.noted['keys'] == keys(m, [0]), 'one album: a note of one (the next key is none)')
    m.destroy()


def scoped_tests(ctx):
    """An artist's Cover Flow: the artist's albums in the shelf order, the All albums card left out, the artist scope and a copy of the artist row."""
    expect = ctx.expect

    def artist_cf(setting=True, step=0):
        m = NA.snap(LVC.LVCF(albums=3))
        if setting: m.fs[NA.FILE] = b'1\n'
        m.open_artist(names=('Miles Davis',), albums_for_artist=3)
        m.tap_at(30, 25); m.settle()   # cancel Preparing screen into Covers
        for _ in range(step):
            m.tap_at(270, 200); m.settle()
        m.tap_at(160, 200); m.tick(4)
        return m

    m = artist_cf(setting=True, step=1)
    want = [album_key('Miles Davis', f'ArtAlb {i}') for i in range(3)]
    n = m.noted
    expect(n and n['keys'] == want and n['scope'] == O['CLASS_ARTISTS'] and len(n['artist_rows']) == 1
           and m.read_cstr(m.word(n['artist_rows'][0] + O['REC_TITLE'])) == 'Miles Davis'
           and len(m.opened_albums) == 1 and m.opened_albums[0][1:] == (O['CLASS_ARTISTS'], 1),
           'the second cover of Miles Davis: his three albums (the All albums card is not one), the artist scope and a copy of the artist row')
    m.destroy()
    # the card opens our Songs page: no album, no note
    m = artist_cf(setting=True, step=3)
    expect(m.noted is None and NA.state(m)['pending'] is None and len(m.opened_songs) == 1,
           'the All albums card opens the Songs page: nothing is noted')
    m.destroy()
    # setting off
    m = artist_cf(setting=False, step=0)
    expect(m.noted is None and len(m.opened_albums) == 1, 'setting off: nothing is noted')
    m.destroy()


SECTIONS = [library_tests, scoped_tests]
