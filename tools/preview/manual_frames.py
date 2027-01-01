"""Real frames for the manual's screenshots (tools/preview/preview_manual.py): the built payload runs in the tests' emulator (test/pod/),
with the build's own fonts and images and the manual's sample library (manual_sample.py)."""
import contextlib, functools, io, json, os, struct, sys
from PIL import Image
HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(os.path.dirname(HERE))
sys.path[:0] = [os.path.join(ROOT, 'tools'), HERE]
sys.path.append(os.path.join(ROOT, 'test', 'pod'))   # (last: it has a datetime.py)
import manual_sample as M, palette

W, H, BAR = 320, 450, 30
LIB = sorted(M.ALBUMS + M.PINK_FLOYD_MORE + M.COLDPLAY_MORE + M.MORE, key=lambda a: (a[0][4:] if a[0].startswith('The ') else a[0]).lower())
BACKGROUND = '/mnt/data/m1plus/appearance-background'   # (settings(files={'appearance-background': '2'}) is Light)
latin = lambda s: s.encode().decode('latin-1')   # a text as the harness reads it back


LIT = False   # (lit(): the machines made now are on Light)


def light(files): return files.get(BACKGROUND, b'').strip() == b'2'


class Pictures(dict):
    """The build's images by name, read as the page asks for them and flipped on Light, as image_manager_add's hook does (patch/palette.c); the machine's own stand-ins only for names the build has no file of;
    a picture file on the card."""
    def __init__(self, folder, held, card): super().__init__(held); self.folder, self.card, self.seen = folder, card, set()

    def _load(self, name):
        if name in self.seen or not isinstance(name, str): return
        if name.startswith('file://') and not super().__contains__(name) and name[7:] in self.card:   # (a picture the page itself wrote)
            with contextlib.suppress(OSError), Image.open(io.BytesIO(self.card[name[7:]])) as im: self[name] = (*im.size, im.convert('RGBA').tobytes())
            return
        if '/' in name: return
        self.seen.add(name); path = os.path.join(self.folder, f'{name}.png')
        if not os.path.isfile(path): return
        with Image.open(path) as im: self[name] = (*im.size, palette.render_image(name, im, 'light' if light(self.card) else 'black').tobytes())

    def get(self, name, default=None): self._load(name); return super().get(name, default)
    def __contains__(self, name): self._load(name); return super().__contains__(name)
    def __getitem__(self, name): self._load(name); return super().__getitem__(name)


def start(work):
    """The harness on the tree, its glyphs from the tree's fonts."""
    import harness
    if harness.WORK: return harness
    os.environ['M1_SOURCE_KEY'] = json.load(open(os.path.join(work, 'build.json')))['build_sources']   # (the build may be older than the sources; preview_manual.py checked the tree)
    harness.init(work)
    from preview_songinfo import real_fonts
    from stb_raster import StbFont
    real_fonts(harness.Machine, [StbFont(os.path.join(work, 'rootfs/release/assets/default/raw/fonts', n + '.ttf')) for n in ('default', 'lyrics')])
    return harness


def folder():
    import harness
    return os.path.dirname(harness.asset_path('x'))


def machine(cls, *a, **kw):
    """A test machine with all the build's images."""
    return dress(cls(*a, **kw))


def dress(m):
    if getattr(m, 'bar', None) is None:   # stock's status bar among the window manager's children: a page draws under it (under_bar)
        m.bar = m.alloc(0x80); m.children[m.wm] = [*(m.children.get(m.wm) or ()), m.bar]; m.types[m.bar] = 'system_bar'
    if LIT: m.fs[BACKGROUND] = b'2\n'
    m.images = Pictures(folder(), m.images, getattr(m, 'fs', {})); m.strings = {**strings(), **m.strings}
    return m


@functools.cache
def strings():
    """The build's English texts, stock's too."""
    import awtk_strings, harness
    return dict(awtk_strings.load(os.path.join(harness.WORK, 'rootfs/release/assets/default/raw/strings/en_US.bin')))


def raw(im, w, h=None):
    im = im.convert('RGBA').resize((w, h or w), Image.LANCZOS); return (*im.size, im.tobytes())


def jpeg(im, side):
    """A JPEG file's bytes, for the pages that decode their covers themselves."""
    out = io.BytesIO(); im.convert('RGB').resize((side, side), Image.LANCZOS).save(out, 'JPEG', quality=92); return out.getvalue()


def cover(album):
    path = M.cover_file(album)
    if path: return Image.open(path)
    return Image.new('RGB', (500, 500), next(a[4] for a in LIB if a[0] == album))


def picture(m, path, im, w, h=None, size=4096):
    """A picture file on the card."""
    m.present.add(path); m.files[path] = size; m.images['file://' + path] = raw(im, w, h)


def photo(m, path, im):
    """A cover file of the podcasts' and books' card, read by its header and then decoded."""
    import harness
    im = im.convert('RGB').resize((600, 600), Image.LANCZOS); m.put(path, harness.sibling('podcasts').jpeg(600, 600)); m.images['file://' + path] = raw(im, 600)


def library(m, albums=None):
    """The sample library in place of the machine's own: the album list (by title), every track, the cached covers. m.by[album] = (album record, tracks)."""
    from harness import O, album_key, art_file
    albums = LIB if albums is None else albums
    m.showlist, m.album_tracks, m.by, songs = [], {}, {}, []
    for i, (album, artist, year, genre, _rgb, tracks) in enumerate(albums):
        path = lambda t: '/mnt/mmc/Music/{}/{}/{:02d} {}.flac'.format(*(x if x.isascii() else 'Music' for x in (artist, album)), t + 1, tracks[t][0] if tracks[t][0].isascii() else 'Track')   # (the harness holds plain paths)
        rec = m.record(album=album, artist=artist, path=path(0), title=tracks[0][0], rid=i + 1); m.setword(rec + O['REC_YEAR'], year)
        rows = []
        for t, (title, _s) in enumerate(tracks):
            r = m.record(album=album, artist=artist, path=path(t), title=title, name=os.path.basename(path(t)), rid=5000 + 100 * i + t)
            m.setword(r + O['REC_YEAR'], year); m.setword(r + O['REC_TRACK'], t + 1) if 'REC_TRACK' in O else None
            m.present.add(path(t)); rows.append(r)
        m.showlist.append(rec); m.album_tracks[latin(album)] = rows; m.by[album] = (rec, rows); songs += rows
        picture(m, art_file(album_key(artist, album)), cover(album), O['ART_SIZE'])
    m.class_lists[O['CLASS_ALBUMS']] = m.showlist
    m.class_lists[O['CLASS_ALL_SONGS']] = sorted(songs, key=lambda r: m.read_cstr(m.word(r + O['REC_TITLE'])).lower())
    m.songs = m.by[M.NOW_ALBUM[0]][1] if M.NOW_ALBUM[0] in m.by else songs
    return m


def album_of(name): return next(a for a in LIB if a[0] == name)


def track_at(album, title): return next(i for i, t in enumerate(album[5]) if t[0] == title)


def now(m, i=None, album=None, at=None):
    """The player on track i of the album (the manual's own playing track), its cover file written; M.NEXT comes after it when set."""
    if i is None: i = track_at(M.NOW_ALBUM, M.NOW.title)
    al = album_of(album or M.NOW.album); m.songs = m.by[al[0]][1]
    if M.NEXT and not album: m.songs = m.songs[:i + 1] + [m.by[n][1][track_at(album_of(n), t)] for n, t in M.NEXT]
    m.length = al[5][i][1]
    m.reports(i, at=(M.NOW.pos if at is None else at, m.length)); m.images['file://' + m.COVER] = raw(cover(al[0]), m.art)
    return m


def answers(m, **values):
    """Payload or stock functions answered with a value (a text: its address)."""
    import harness
    from unicorn.mips_const import UC_MIPS_REG_PC, UC_MIPS_REG_RA, UC_MIPS_REG_V0
    at = {harness.PSYMS[n] if n in harness.PSYMS else harness.pod.FUNCTIONS[n][2]: m.cstr(v) if isinstance(v, str) else v for n, v in values.items()}
    for a in at: m.handlers[a] = 'answered'
    base = m._hook

    def hook(u, address, size, user):
        if address not in at: return base(u, address, size, user)
        u.reg_write(UC_MIPS_REG_V0, at[address] & 0xffffffff); u.reg_write(UC_MIPS_REG_PC, u.reg_read(UC_MIPS_REG_RA))
    m._hook = hook
    return m


def settings(h, key, files=(), card=(), says=(), **kw):
    """A page of Settings by its key, as its row opens it; files: the settings kept in /mnt/data/m1plus, card: whole files; says: answers()."""
    import pod_pages
    S = h.sibling('lvset'); m = machine(S.LVSET, **kw); m.fs.update({'/mnt/data/m1plus/' + k: v.encode() + b'\n' for k, v in dict(files).items()}); m.fs.update({k: v.encode() for k, v in dict(card).items()}); m.card_mounted = True; answers(m, **dict(says))
    m.open_rooted(pod_pages.PAGE_ORDER.index(key)); return rest(m)


def rest(m, ticks=80):
    m.settle(); m.tick(ticks); m.settle(); return m


def drag(m, y0, y1, x=160, steps=12, hold=10, release=True):
    """A slow drag: the list stays where the finger leaves it."""
    m.point('down', x, y0); m.tick()
    for i in range(1, steps + 1): m.point('move', x, y0 + (y1 - y0) * i // steps); m.tick()
    m.tick(hold)
    if release: m.point('up', x, y1); m.settle()


def under_bar(m):
    """The picture the page draws under the status bar (patch/common.c m1_bar_under), None for a plain colour."""
    import harness
    hook = getattr(m, 'bound', {}).get((getattr(m, 'bar', None), harness.O['EVT_BEFORE_PAINT']))
    if not hook: return None
    m.canvas = getattr(m, 'canvas', 0) or m.alloc(0x80); calls, m.calls = m.calls, []
    try:
        m.call(hook[0], a0=hook[1], a1=m.paint_event(), count=400000)
        drawn = [m.bitmaps[c[1]] for c in m.calls if c[0] == 'canvas_draw_image' and c[1] in m.bitmaps]
    finally: m.calls = calls
    if not drawn: return None
    data, w, h = drawn[-1]
    return Image.frombytes('RGBA', (w, h), bytes(m.u.mem_read(data, w * h * 4)))


def frame(m):
    """(the page's pixels, the status bar's colour or the picture under it); Now Playing has the whole screen: its own rows on top, None for the bar."""
    import harness
    styles = m.bar_styles() if hasattr(m, 'bar_styles') else []
    tint = tuple(struct.pack('<I', styles[-1])[:3]) if styles else (0, 0, 0)
    data, w, h = m.bitmaps[m.word(harness.PSYMS['lvh'] + 12)]
    im = Image.frombytes('RGBA', (w, h), bytes(m.u.mem_read(data, w * h * 4)))
    on = lambda name: m.call(harness.PSYMS[name], count=100000)
    if not on('lvp_over') or on('lvn_over_opa') < 255: return im, under_bar(m) or tint
    strip = next(d for d, *size in m.bitmaps.values() if tuple(size) == (w, BAR))
    full = Image.new('RGBA', (w, BAR + h)); full.paste(Image.frombytes('RGBA', (w, BAR), bytes(m.u.mem_read(strip, w * BAR * 4))), (0, 0)); full.paste(im, (0, BAR)); return full, None


def stitch(m, top=0, foot=60, step=150):
    """The whole of a scrolling page as one tall picture: the page dragged up a part at a time, `top` px of navbar and `foot` px of mini player drawn once; with room for the status bar."""
    im, tint = frame(m); parts = [im]
    out = im.convert('RGB').crop((0, 0, W, H - foot))
    for _ in range(20):
        drag(m, 330, 330 - step); im, _ = frame(m); im = im.convert('RGB')
        last, new = parts[-1].convert('RGB'), im
        probe = lambda a, y0, y1: a.crop((0, y0, W - 12, y1)).tobytes()   # (without the scroll bar)
        by = next((d for d in range(0, step + 60) if probe(last, top + d, H - foot) == probe(new, top, H - foot - d)), None)
        if not by: break
        grown = Image.new('RGB', (W, out.height + by)); grown.paste(out, (0, 0)); grown.paste(new.crop((0, H - foot - by, W, H - foot)), (0, out.height))
        out = grown; parts.append(im)
    end = parts[-1].convert('RGB'); full = Image.new('RGB', (W, BAR + out.height + foot)); full.paste(out, (0, BAR)); full.paste(end.crop((0, H - foot, W, H)), (0, BAR + out.height))
    full.paste((255, 255, 255) if LIT else (0, 0, 0), (W - 6, 0, W, full.height))   # (the scroll bar)
    return full, tint


def live(fn):
    """A shot function of the harness: it returns a machine showing its page, or (picture, status bar colour)."""
    def shot(c):
        got = fn(start(os.path.abspath(c.work)))
        im, tint = got if isinstance(got, tuple) else frame(got)
        return im if tint is None else c.bar(im, tint=tint, light=LIT if isinstance(got, tuple) else light(got.fs))
    return functools.wraps(fn)(shot)


def lit(shot):
    """A live shot again on the Light background, for pages that read it after the machine is made."""
    def on_light(c):
        global LIT
        LIT = True
        try: return shot(c)
        finally: LIT = False
    return functools.wraps(shot)(on_light)


def playing(shot, album, title, then=()):
    """A shot again with another track playing, and after it the (album, track) pairs of `then`."""
    def other(c):
        held = M.NOW_ALBUM, M.NOW, M.NEXT
        M.NOW_ALBUM = album_of(album); M.NOW, M.NEXT = M.playing(M.NOW_ALBUM, title), then
        try: return shot(c)
        finally: M.NOW_ALBUM, M.NOW, M.NEXT = held
    return functools.wraps(shot)(other)
