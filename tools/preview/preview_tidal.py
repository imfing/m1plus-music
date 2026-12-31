#!/usr/bin/env python3
"""Frames of the TIDAL pages (docs/modules/tidal.md): the built payload runs in the tests' emulator with the build's own fonts.

  preview_tidal.py WORKDIR OUT.png [light] [artist|home|own]     artist: only the artist page and what loads around it; home: only the home's views;
                                                                own: Downloads, its queue and Settings
      WORKDIR: a tree built from these sources (work/check/release/work/mod-release)
"""
import json, os, sys
from PIL import Image
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from preview_songinfo import H, W, StbFont, harness, palette, real_fonts

CODE = json.dumps({'deviceCode': 'D1', 'userCode': 'ABCDE', 'verificationUriComplete': 'link.tidal.com/ABCDE', 'expiresIn': 300, 'interval': 5}).encode()


GENRES = ['Pop', 'Hip-Hop', 'R&B / Soul', 'Dance & Electronic', 'Rock / Indie', 'Jazz', 'Classical', 'Country', 'Reggae / Dancehall', 'Metal', 'Blues', 'K-Pop', 'Soundtracks']
PLAYLISTS = ['Rising: New Pop', 'Late Night Jazz', 'Fresh Finds']


def main():
    if len(sys.argv) < 3 or set(sys.argv[3:]) - {'light', 'artist', 'home', 'own'}: raise SystemExit(__doc__)
    work, out, light = os.path.abspath(sys.argv[1]), sys.argv[2], 'light' in sys.argv[3:]
    harness.init(work)
    t = harness.sibling('tidal'); call = harness.PSYMS
    real_fonts(harness.Machine, [StbFont(os.path.join(work, 'rootfs/release/assets/default/raw/fonts', n + '.ttf')) for n in ('default', 'lyrics')])

    def explore(url):
        feed = t.feeds(url)
        if feed: return feed
        if '/artists/9?' in url: return json.dumps({'id': 9, 'name': 'Yorushika', 'picture': t.COVER_ID % 1}).encode()
        if '/artists/9/toptracks' in url: return json.dumps({'items': [{'id': 700 + i, 'title': n, 'duration': 200, 'artist': {'id': 9, 'name': 'Yorushika'}, 'album': {'id': 5, 'title': 'B', 'cover': t.COVER_ID % (i % 4)}} for i, (n, _) in enumerate(t.ALBUMS * 3)]}).encode()
        if '/artists/9/albums' in url:
            single = 'filter=' in url
            return json.dumps({'items': [{'id': 100 + 50 * single + i, 'title': n, 'artist': {'id': 9, 'name': 'Yorushika'}, 'cover': t.COVER_ID % ((i + 2 * single) % 4), 'numberOfTracks': 1 if single else 9, 'releaseDate': f'{2024 - i}-05-01'} for i, (n, _) in enumerate(t.ALBUMS)]}).encode()
        if '/genres?' in url: return json.dumps([{'name': n, 'path': 'g%d' % i} for i, n in enumerate(GENRES)]).encode()
        if '/playlists?' in url and '/favorites/' not in url: return json.dumps({'items': [{'uuid': 'p%d' % i, 'title': n, 'numberOfTracks': 40 + i, 'squareImage': t.COVER_ID % i} for i, n in enumerate(PLAYLISTS)]}).encode()
        if '/tracks?' in url and '/favorites/' not in url: return json.dumps({'items': [{'id': 900 + i, 'title': n, 'duration': 200, 'artist': {'id': 1, 'name': a}, 'album': {'id': 5, 'title': 'B', 'cover': t.COVER_ID % (i % 4)}} for i, (n, a) in enumerate(t.ALBUMS * 3)]}).encode()
        if '/albums?' in url and '/favorites/' not in url:
            return json.dumps({'items': [{'id': 100 + i, 'title': a, 'artist': {'id': i + 1, 'name': b}, 'cover': t.COVER_ID % i, 'numberOfTracks': 9, 'releaseDate': f'{2013 - 9 * i}-05-01'} for i, (a, b) in enumerate(t.ALBUMS)]}).encode()
        return t.collection(url)

    COVERS = [((92, 60, 140), (30, 20, 60)), ((210, 120, 70), (90, 30, 40)), ((60, 130, 150), (20, 40, 70)), ((170, 60, 90), (50, 20, 50))]
    def page(entry, signed_in=False, answer=True, ok=True, albums=False, off=0, a0=0, a1=None, a2=None, taps=(), wifi=4, before=None):
        m = t.LVTD(signed_in=signed_in); m.wifi = wifi
        if light:
            m.fs[harness.sibling('lvextra_pages').BG_FILE] = b'2\n'
            # the emulator loads theme images as built; the device's image hook flips them first
            for k, (w, h, px) in m.images.items(): m.images[k] = (w, h, palette.render_image(k, Image.frombytes('RGBA', (w, h), px), 'light').tobytes())
        m.curl_site = lambda url, opts: ({'code': 503, 'body': b''} if not ok else
                                         {'code': 200, 'body': CODE if 'device_authorization' in url else explore(url) if albums else t.EMPTY_BODY})
        for i, (a, b) in enumerate(COVERS * 2):
            m.fetched(i, 64, b''.join(bytes((*(a[k] + (b[k] - a[k]) * y // 64 for k in range(3)), 255)) * 64 for y in range(64)))
        m.thread = None
        if before: before(m)
        m.call(call[entry], a0=t._rec_at(m, 'td://900', meta=f't\t246\t{t.COVER_ID % 1}\t5\t6\t0', title='Dreams') if entry == 'lvsonginfo_open' else a0, a1=a1(m) if a1 else 0, a2=m.cstr(a2) if a2 else 0, count=t.BIG); m.settle()
        if answer:
            for _ in range(4): t._drain(m); m.us += 600_000; m.tick(8)
        m.tick(4)
        for x, y in taps:
            m.windows['m1plus_lvgl'] = 0x24310000
            if 'window_open' in [c[0] for c in m.tap_at(x, y)]: m.top_main = 0x24310000
            if answer: t.arrive(m)
            else: m.settle()
        while off:   # (from above a home's bar)
            by = max(-200, min(200, off)); y = 350 if by > 0 else 150; off -= by
            m.point('down', 160, y); m.tick(2); m.point('move', 160, y - by // 2); m.tick(4); m.point('move', 160, y - by); m.us += 200_000; m.tick(12); m.point('up', 160, y - by); m.settle()
        m.tick(60)
        return Image.frombytes('RGBA', (W, H), m.frame()).convert('RGB')

    def artist(**kw): return page('albums_open_src', signed_in=True, albums=True, a0=call['lib_td'], a1=lambda m: t._rec_at(m, 'td://9', rid=-0x20000009, meta='r\t', title='Yorushika'), **kw)
    around = [artist(answer=False), artist(), artist(off=120), artist(off=300), artist(off=300, taps=[(160, 470)]), artist(taps=[(t.O['NAV_VIEW_X'] + 20, 25)]),
              page('lvtd_root_open', signed_in=True, answer=False)]
    def home(tab=0, **kw): return page('lvtd_root_open', signed_in=True, albums=True, taps=[(t.TAB_X[tab], t.TAB_Y)] if tab else (), **kw)
    homes = [home(), home(off=260), home(off=700), home(1), home(1, off=300), home(1, off=600), home(2), home(wifi=0), home(answer=False),
             page('lvtd_root_open', signed_in=True, albums=True, taps=[(t.TAB_X[1], t.TAB_Y), t.CHIP_MOODS]),
             page('lvtd_root_open', signed_in=True, albums=True, taps=[(t.TAB_X[1], t.TAB_Y), t.CHIP_MOODS, (100, 100)])] if 'home' in sys.argv[3:] else []
    def saved(done, wait):
        def add(m):
            """done tracks on the card, wait more in the queue."""
            m.call(call['tda_quality_set'], a0=2, count=t.BIG)
            for i in range(done + wait):
                if i < done: m.fs[f'/mnt/mmc/.m1plus/tidal/cache/{700 + i}_q2.flac'] = t._fake_flac(8192)
                p = t._track(m, str(700 + i), title=t.ALBUMS[i % 4][0]); m.u.mem_write(p + t.TD_ID + t.TD_TEXT, b'Yorushika\0'); m.u.mem_write(p + 2 * t.TD_ID + 2 * t.TD_TEXT, t.ALBUMS[i % 4][0].encode() + b'\0')
                m.call(call['tda_dl_add'], a0=p, count=t.BIG)
        return add
    def downloads(done, wait, **kw): return page('songs_open_src', signed_in=True, answer=False, before=saved(done, wait), a0=call['lib_td'], a1=lambda m: 5, a2='Downloads', **kw)
    more = (t.O['NAV_VIEW_X'] + 20, 25)
    def queue(**kw): return page('songs_open_src', signed_in=True, answer=False, before=saved(0, 3), a0=call['lib_td'], a1=lambda m: t.LS_DOWNLOADING, a2='Downloading', **kw)
    own = [downloads(3, 2), downloads(3, 0), downloads(0, 2), downloads(3, 2, taps=[more]), queue(), queue(taps=[(150, 170)]), downloads(3, 0, taps=[more, (200, 78)]),
           page('lvtd_account_open', signed_in=True), page('lvtd_account_open', signed_in=True, off=200)] if 'own' in sys.argv[3:] else []
    shots = homes or own or (around if 'artist' in sys.argv[3:] else around + [page('lvtd_root_open'), page('lvtd_auth_open', answer=False), page('lvtd_auth_open'), page('lvtd_auth_open', ok=False),
             page('lvtd_root_open', signed_in=True, albums=True), page('lvtd_root_open', signed_in=True, albums=True, off=170),
             page('lvtd_root_open', signed_in=True), page('lvtd_account_open', signed_in=True),
             page('lvtd_browse_open', signed_in=True, albums=True), page('lvtd_browse_open', signed_in=True, albums=True, a0=1), page('lvtd_browse_open', signed_in=True, albums=True, a0=1, off=250),
             page('lvtd_browse_open', signed_in=True, albums=True, a0=2),
             page('lvtd_browse_open', signed_in=True, albums=True, a0=3), page('lvtd_browse_open', signed_in=True, albums=True, a0=3, taps=[(230, 132)]),
             page('lvtd_browse_open', signed_in=True, albums=True, off=250), page('lvtd_browse_open', signed_in=True, albums=True, off=420),
             page('lvtd_browse_open', signed_in=True, albums=True, a0=1, taps=[(60, 74)]), page('lvtd_browse_open', signed_in=True, albums=True, a0=1, taps=[(60, 74)], off=-120),
             page('lvtd_browse_open', signed_in=True, albums=True, taps=[(80, 74)], off=-120),
             page('lvtd_browse_open', signed_in=True, albums=True, a0=3, taps=[(230, 132), (60, 74)]), page('lvtd_browse_open', signed_in=True, albums=True, taps=[(60, 150)]), page('lvtd_browse_open', signed_in=True, ok=False), page('lvtd_browse_open', signed_in=True, answer=False), page('lvsonginfo_open', signed_in=True),
             page('lvtd_root_open', signed_in=True, answer=False)])
    sheet = Image.new('RGB', (len(shots) * (W + 10) + 10, H + 20), (70, 70, 70))
    for i, s in enumerate(shots): sheet.paste(s, (10 + i * (W + 10), 10))
    sheet.save(out); print('wrote', out, sheet.size)


if __name__ == '__main__': main()
