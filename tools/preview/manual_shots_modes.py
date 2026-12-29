"""Manual shots, chapters 6-8 (display modes, Pod, Equalizer, Podcasts, Audiobooks): tools/preview/preview_manual.py.
The playing track is manual_sample.NOW; album covers, show art, book covers and station logos are the real ones (preview_manual.real_covers, manual_sample.art_image; a gradient if offline); podcasts and books are well-known names with invented episode titles."""
import os
import manual_frames as F, manual_sample as M



def _track_fmt(**kw):
    return dict(title=M.NOW.title, artist=M.NOW.artist, album=M.NOW.album, len=M.NOW.length, pos=M.NOW.pos, cover=M.NOW.rgb, fmt='FLAC 16/44.1', batt=86, charging=False, vol=42, clock='9:41', **kw)


def cassette(c):
    """Landscape 480 x 320, as the device paints it (the framebuffer is 320 x 480 turned a quarter)."""
    import preview_tape as T
    return T.frame(c.s, _track_fmt(theme='chrome', repeat=False, playing=True, ang_s=25, ang_t=50)).convert('RGB')


@F.live
def cassette_cover(h):
    """The Cover theme in Light Mode, landscape, a real frame: the album's cover on the label and its colour in the shell."""
    T, O = h.sibling('tape'), h.O; title, artist, name, _rgb, length, pos = M.NOW; path = '/mnt/mmc/Music/playing.flac'
    m = T.machine(font=T.real_font(), theme=O['TP_THEME_COVER'], light=1, title=title, artist=artist, album=name, pos=pos, length=length, path=path)
    m.wall = 1800000000 - 7 * 3600 + 41 * 60   # 9:41
    m.props[(m.widgets['pgbar_battery'], 'value')] = 86
    F.picture(m, h.art_file(h.album_key(artist, name)), F.cover(name), O['ART_SIZE'])
    F.picture(m, '/tmp/coverpic.jpg', F.cover(name), 500); m.fs['/tmp/coverpic.jpg'] = b'cover'   # the strip's own, full size
    m.setword(T.pod.DATA['COVER_SRC'][0], O['COVER_SRC_EMBEDDED']); m.u.mem_write(T.pod.DATA['COVER_PARSED'][0], path.encode() + b'\0')
    m.open(); m.timers = []; m.first()
    for _ in range(8): m.tick(O['NP_ART_MS'] + 50)
    return m.landscape().convert('RGB'), None


def vinyl(c):
    import preview_icons as PI, vinyl_art
    f = _track_fmt(playing=True, angle=120)
    f['cover'] = PI.sample_cover(M.NOW.rgb, 400).convert('RGB')
    return vinyl_art.design(c.s, f).convert('RGB')


def vu_meter(c):
    import vu_art
    f = dict(_track_fmt(playing=True, vu=(-2.4, 1.3), peak=(False, True)))
    im = vu_art.compose(f, vu_art.images()); vu_art.text(c.s, im, f)
    return im.convert('RGB')


def _pod_theme():
    import preview_ipod as P
    P.ALBUMS[:] = [(a[0], a[4]) for a in M.MORE]
    return P, P.Theme(False)


def pod(c):
    P, th = _pod_theme()
    P.MENU[:] = ['Music', 'Cover Flow', 'Podcasts', 'Settings', 'Shuffle Songs', 'Now Playing']
    return P.frame(c.s, th, P.screen_main(c.s, th, 240, rgb=M.NOW.rgb), 240).convert('RGB')


def pod_music(c):
    """Pod's Music menu (Albums selected), the playing album's cover in the right pane."""
    from PIL import ImageDraw
    P, th = _pod_theme()
    im = P.screen_main(c.s, th, 240, rgb=M.NOW.rgb)   # as screen_music, with the playing album in the pane
    ImageDraw.Draw(im).rectangle((0, 0, 159, 239), fill=th.bg + (255,))
    P.title_bar(c.s, im, th, 'Music', width=160)
    P.rows(c.s, im, th, P.MUSIC, P.MUSIC.index('Albums'), x1=160)
    return P.frame(c.s, th, im, 240).convert('RGB')


def pod_albums(c):
    """Pod's Albums list: cover rows from the sample library by title, the third selected."""
    from PIL import Image
    P, th = _pod_theme()
    alb = [F.album_of(n) for n in ('Golden Hour', 'Happier Than Ever', "Harry's House", 'Homogenic')]
    im = Image.new('RGBA', (P.W, 240), th.bg + (255,)); P.title_bar(c.s, im, th, 'Albums', clock=True)
    P.rich_rows(c.s, im, th, [(a[0], a[1]) for a in alb], 2, True, [a[4] for a in alb])
    return P.frame(c.s, th, im, 240).convert('RGB')


def pod_cf(c):
    """Pod's Cover Flow at rest on the playing album (screen_cf puts ALBUMS[3] in the centre)."""
    P, th = _pod_theme()
    order = [a for a in M.MORE if a[0] != M.NOW.album]; order.insert(3, M.NOW_ALBUM)
    P.ALBUMS[:] = [(a[0], a[4]) for a in order]
    return P.frame(c.s, th, P.screen_cf(c.s, th, 240, caption=(M.NOW.album, M.NOW.artist)), 240).convert('RGB')


def pod_now(c):
    """Pod's Now Playing: the tilted cover, title / artist / album, the place in the album and the progress bar."""
    import preview_icons as PI
    P, th = _pod_theme()
    n = len(M.NOW_ALBUM[5]); no = next(i + 1 for i, (t, _) in enumerate(M.NOW_ALBUM[5]) if t == M.NOW.title)
    meta = (M.NOW.title, M.NOW.artist, M.NOW.album, f'{no} / {n}', M.mmss(M.NOW.pos), '-' + M.mmss(M.NOW.length - M.NOW.pos))
    return P.frame(c.s, th, P.screen_now(c.s, th, 240, meta=meta, art=PI.sample_cover(M.NOW.rgb, 300)), 240).convert('RGB')


def lyrics_mode(c):
    import preview_idlelyrics as IL
    from awtk_text import Ttf
    from stb_raster import StbFont
    d, b = (os.path.join(c.raw, 'fonts', n) for n in ('default.ttf', 'lyrics.ttf'))
    fonts = {'default': (StbFont(d), Ttf(d)), 'bold': (StbFont(b), Ttf(b))}
    return IL.page(fonts, M.NOW.title, M.NOW.artist, M.NOW.rgb, M.LYRICS, 2).convert('RGB')


def pod_coverflow(c):
    """The settled Cover Flow, then the card flipped over mid-turn (the host build of patch/coverflow.c turns the card's own face)."""
    import ctypes, tempfile
    import preview_icons as PI, preview_ipod_card as K
    P, th = _pod_theme()
    order = [a for a in M.MORE if a[0] != M.NOW.album]; order.insert(3, M.NOW_ALBUM)   # the playing album centred
    P.ALBUMS[:] = [(a[0], a[4]) for a in order]
    with tempfile.TemporaryDirectory() as tmp:
        lib = K.host.build(tmp)
        texs = [(ctypes.c_uint * K.host.TEXELS).from_buffer_copy(PI.sample_cover(rgb, K.host.ART).convert('RGBA').tobytes()) for _, rgb in P.ALBUMS[:K.host.RING]]
        al = M.NOW_ALBUM
        face = K.face(c.s, 0xd4cec8, al[0], al[1], [t for t, _ in al[5]])
        frame = K.flip_frame(lib, texs, 190, face)
    return P.frame(c.s, th, K.screen(c.s, th, frame), 240).convert('RGB')


# Equalizer

def eq_shot(scene):
    """The page itself (preview_lvpeq.py), in a process of its own as the emulator's module state needs."""
    def draw(c):
        import json, preview_lvpeq as E
        from concurrent.futures import ProcessPoolExecutor
        from PIL import Image
        os.environ['M1_SOURCE_KEY'] = json.load(open(os.path.join(c.work, 'build.json')))['build_sources']   # (the build may be older than the sources; preview_manual.py checked the tree)
        with ProcessPoolExecutor(1) as ex: px, _ = ex.submit(E.shot, (os.path.abspath(c.work), scene, False)).result()
        return c.bar(Image.frombytes('RGBA', (E.W, E.H), px))
    return draw


# Podcasts and Audiobooks
# (key, show, author, days since its refresh)
PODCASTS = [('radiolab', 'Radiolab', 'WNYC Studios', 0), ('99pi', '99% Invisible', 'Roman Mars', 0), ('hardcore', 'Hardcore History', 'Dan Carlin', 0), ('planetmoney', 'Planet Money', 'NPR', 0),
            ('sysk', 'Stuff You Should Know', 'iHeartPodcasts', 0), ('tal', 'This American Life', 'This American Life', 2), ('freak', 'Freakonomics Radio', 'Freakonomics', 3)]
# show: (title, days old, minutes, MB, on the card, minutes heard (-1: played), description)
EPISODES = {
    'Radiolab': [
        ('The Sound of the Deep', 2, 48, 48, True, 0, 'A listener asks what the ocean floor sounds like, and the answer takes us from a whale pod to a research ship.'),
        ('The Last Lighthouse Keeper', 5, 36, 36, True, 14, 'The final keeper of a remote light tells what the job was really like.'),
        ('Counting Birds', 6, 45, 45, False, 0, 'Every winter, thousands of volunteers count the birds in their yards. What do they find?'),
        ('A Very Small Earthquake', 8, 31, 31, False, 0, 'The tremor nobody felt, and the instrument that did.'),
        ('Why the Moon Looks Bigger', 12, 34, 34, True, -1, 'A short walk through an old illusion and the people who still argue about it.'),
        ('The Memory Garden', 16, 40, 40, False, 0, 'A botanist plants a garden to hold what her father forgot.')],
    'Hardcore History': [('The Fall of Carthage, Part 2', 9, 120, 115, True, 55, 'The city that would not give up.')],
    '99% Invisible': [('The Case of the Missing Bridge', 3, 31, 31, True, 17, 'A bridge that everyone remembers and no map shows.'), ('Doors Without Handles', 14, 28, 28, True, -1, 'Who decides which way a door opens?')],
    'Planet Money': [('The Price of a Cup of Coffee', 4, 24, 24, True, -1, 'One cup, eleven countries.')],
}


def _podcasts(h):
    """Podcasts on the sample shows, their episodes and covers on the card."""
    P = h.sibling('lvpods'); C = P.P; now = h.Machine.wall; slots = []

    def card(m):
        C.page_card(m)
        for p in [p for p in m.fs if p.startswith(P.ROOT)]: del m.fs[p]
        m.dirs -= {d for d in m.dirs if d.startswith(P.ROOT + '/')}
        for key, show, author, old in PODCASTS:
            d = f'{P.ROOT}/{show}'; lines = ''
            for i, (title, days, mins, mb, held, heard, about) in enumerate(EPISODES.get(show, [])):
                f, at = f'{title}.mp3', now - days * 86400 - 7200
                lines += f'g=g{i}\tp={at}\td={mins * 60}\tl={mb << 20}\tf={f}\tt={title}\tu=https://example.com/{key}/{i}.mp3\tx={about}\n'
                if held: m.put(f'{d}/{f}', b'', at); m.sizes[f'{d}/{f}'] = mb << 20
                if heard: slots.append((C.pc_hash(f'{d}/{f}'), max(heard, 0) * 60, mins * 60, int(heard < 0)))
            m.put(f'{d}/.show', f'M1PLUS-SHOW 1\ntitle={show}\nfeed=https://example.com/{key}.rss\nauthor={author}\nchecked={now - old * 86400 - 3600}\n'.encode())
            m.put(f'{d}/.episodes', ('M1PLUS-EPISODES 1\n' + lines).encode())
            F.photo(m, f'{d}/cover.jpg', M.media_cover('podcast', key))
        m.fs[C.RING] = h.sibling('bkmodel').ring_file(slots)
    m = P.machine(card); F.dress(m); return P, m


@F.live
def podcasts_home(h): return F.rest(_podcasts(h)[1])


@F.live
def podcasts_show(h):
    P, m = _podcasts(h); m.act(P.OPEN, m.row('Radiolab')); F.rest(m); F.drag(m, 400, 230); return F.rest(m)


@F.live
def podcasts_downloads(h):
    """The Downloaded page while one episode downloads and another waits."""
    P, m = _podcasts(h); m.act(P.OPEN, m.row('Radiolab'))
    for t in ('A Very Small Earthquake', 'Counting Birds'): m.act(P.ITEM_PILL, m.row(t))
    m.act(P.BACK); at, base = h.PSYMS['pn_dl_state'], m._hook
    first = m.call(h.PSYMS['pn_dl_key'], a0=m.cstr('Radiolab'), a1=m.cstr('A Very Small Earthquake.mp3'), count=100000)

    def hook(u, address, size, user):
        if address != at: return base(u, address, size, user)
        if u.reg_read(h.UC_MIPS_REG_A0) == first: m.handlers[at] = 'fake_dl'; base(u, address, size, user); del m.handlers[at]
    m._hook = hook; m.handlers[at] = 'dl'; m.act(P.OPEN, m.row('Downloaded')); return F.rest(m)


BOOKS = [   # (title, parts, parts heard, minutes into the next one)
    ('Pride and Prejudice', 61, 12, 8), ("Alice's Adventures in Wonderland", 12, 0, 0), ('Moby-Dick', 135, 0, 0), ('Treasure Island', 34, 34, 0), ('Frankenstein', 24, 0, 0)]
POPULAR = [('The Adventures of Sherlock Holmes', 'Sir Arthur Conan Doyle'), ('Pride and Prejudice', 'Jane Austen'), ("Alice's Adventures in Wonderland", 'Lewis Carroll'), ('Moby-Dick', 'Herman Melville'),
           ('Frankenstein', 'Mary Shelley'), ('Treasure Island', 'Robert Louis Stevenson'), ('The Odyssey (Butler translation)', 'Homer')]


def _books(h, site=None):
    """Audiobooks on the sample books."""
    B = h.sibling('lvbooks'); slots = []

    def card(m):
        for p in [p for p in m.fs if p.startswith(B.BR)]: del m.fs[p]
        m.sizes.clear(); m.dirs -= {d for d in m.dirs if d.startswith(B.BR + '/')}
        for title, parts, heard, mins in BOOKS:
            path = [f'{B.BR}/{title}/Chapter {i + 1:02d}.mp3' for i in range(parts)]
            for p in path: m.put(p); m.sizes[p] = 14 << 20
            F.photo(m, f'{B.BR}/{title}/cover.jpg', M.media_cover('book', title))
            if mins: slots.append((B.BKP.pc_hash(path[heard]), mins * 60, 1320, 0))
            slots.extend((B.BKP.pc_hash(p), 0, 1320, 1) for p in reversed(path[:heard]))
        m.fs[B.PCP.RING] = B.BKM.ring_file(slots)
    m = B.machine(cardf=card, site=site); F.dress(m)
    m.call(h.PSYMS['books_open'], count=B.BIG); F.rest(m); m.second(3); return B, F.rest(m)


@F.live
def audiobooks_home(h): return _books(h)[1]


@F.live
def audiobooks_book(h):
    B, m = _books(h); at = max(i for i, t in enumerate(m.titles()) if t == 'Pride and Prejudice')   # (its row under Books; the shelf's card plays)
    m.tap_at(150, m.reach(at)); F.rest(m); F.drag(m, 400, 330); return F.rest(m)


@F.live
def audiobooks_librivox(h):
    """LibriVox's popular books, the answer and the covers from a scripted site."""
    import io, json
    ids = {f'book_{i}_librivox': b for i, b in enumerate(POPULAR)}

    def site(url, o):
        if 'advancedsearch' in url:
            return {'body': json.dumps({'response': {'numFound': len(ids), 'start': 0, 'docs': [dict(creator=a, identifier=k, runtime='10:17:59', title=t) for k, (t, a) in ids.items()]}}).encode()}
        cover = M.media_cover('book', ids[url.rsplit('/', 1)[1]][0])
        out = io.BytesIO(); cover.resize((180, 180)).save(out, 'JPEG', quality=92)
        return {'body': out.getvalue(), 'chunk': 5500}
    B, m = _books(h, site); m.thread = None; m.row('LibriVox')
    for _ in range(6):
        if m.thread: B.BKF.work(m)
        m.tick(30); m.settle()
    return F.rest(m)


SHOTS = {'cassette': cassette, 'cassette-cover': cassette_cover, 'vinyl': vinyl, 'vu-meter': vu_meter, 'pod': pod, 'pod-music': pod_music, 'pod-albums': pod_albums, 'pod-cf': pod_cf, 'pod-now': pod_now, 'lyrics-mode': lyrics_mode, 'pod-coverflow': pod_coverflow,
         'eq-page': eq_shot('tone'), 'eq-bands': eq_shot('sliders'), 'eq-autoeq': eq_shot('autoeq'),
         'podcasts-home': podcasts_home, 'podcasts-show': podcasts_show, 'podcasts-downloads': podcasts_downloads,
         'audiobooks-home': audiobooks_home, 'audiobooks-book': audiobooks_book, 'audiobooks-librivox': audiobooks_librivox}
