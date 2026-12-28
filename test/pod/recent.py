"""The Recently Played shelf of Home (patch/recent.c, tools/pod_recent.py, docs/modules/recent.md): the constants shared with patch/offsets.inc,
the list file (round trip, malformed files, order, de-duplication, the cap of six, no write when nothing changed), recording from the mini bar's tick and
from Now Playing's, headless recent_start (one-shot first, one cover per tick, rounded corners, placeholder), recent_home* model/pic/open/over,
the refresh when Home is in front again, recent_rekey / rc_resolve, the Settings switch and every failure falling back cleanly."""
import os, struct
from harness import *   # noqa: F401,F403  (test/patch.py initialises the harness before loading a module)
import pod_recent


pulldown, minibar = sibling('pulldown'), sibling('minibar')

CARD = '/mnt/mmc/.m1plus'
RECENT, RECENT_TMP = '/mnt/mmc/.m1plus/recently-played', '/mnt/mmc/.m1plus/recently-played.tmp'
SHELF_SET, SHELF_TMP = '/mnt/data/m1plus/home-recent-albums', '/mnt/data/m1plus/home-recent-albums.tmp'
DAILY_SET = '/mnt/data/m1plus/home-daily-mix'
WIN = 0x24000000
EVT_DESTROY = O['EVT_DESTROY']
EVT_BG, EVT_FG = O['EVT_WINDOW_TO_BG'], O['EVT_WINDOW_TO_FG']
# the shelf is the Albums grid's cell geometry (GRID_* of patch/offsets.inc): 2 columns, up to 3 rows
GRID_COVER, GRID_GAP, GRID_MARGIN, GRID_ROW_GAP, GRID_COLS = (O[k] for k in ('GRID_COVER', 'GRID_GAP', 'GRID_MARGIN', 'GRID_ROW_GAP', 'GRID_COLS'))
GRID_TITLE_GAP, GRID_TITLE_H, GRID_SUB_H = O['GRID_TITLE_GAP'], O['GRID_TITLE_H'], O['GRID_SUB_H']
CELL = GRID_COVER + GRID_TITLE_GAP + GRID_TITLE_H + GRID_SUB_H
PITCH = CELL + GRID_ROW_GAP
SH_TILES, SH_TOP, SH_R, SH_ROWS = O['SH_TILES'], O['SH_TOP'], O['GRID_R'], O['SH_ROWS']
def SH_Hn(n): return SH_TOP + n * CELL + (n - 1) * GRID_ROW_GAP                      # n rows of covers
SH_H1, SH_H2, SH_H3 = SH_Hn(1), SH_Hn(2), SH_Hn(3)
SH_COVER = GRID_COVER
GREY = 0xff2b2b2b      # grid.h GRID_GREY (checked below)
assert '0xff2b2b2bu' in open(os.path.join(ROOT, 'patch', 'grid.h')).read()
ROW_H, MB_PAD = 52, O['MB_PAD']


SCROBBLE_SET = '/mnt/data/m1plus/scrobbling'   # patch/home.h SCROBBLE_FILE
HISTORY_SET = '/mnt/data/m1plus/listening-history'   # patch/home.h LISTENS_FILE


def quiet(m): return [c for c in m.calls if c[0] != 'get_playtimeandlength'] == []   # no call but the scrobble poll asking the player (patch/scrobble.c, through recent_note)


def u(s): return s.encode('utf-8').decode('latin-1')   # the model keeps a file's bytes as latin-1 characters


def entry(artist, album, path=None):
    """A list entry as the payload stores it (strings as the model reads them)."""
    return (pod_recent.identity(album), album_key(artist, album), 0, u(album), u(artist), u(path if path is not None else f'/mnt/mmc/{artist}/{album}/1.flac'))


ALBUMS = [('Miles Davis', 'Kind of Blue'), ('Nina Simone', 'Pastel Blues'), ('Boards of Canada', 'Music Has the Right to Children'),
          ('Björk', 'Homogenic'), ('Aphex Twin', 'Selected Ambient Works'), ('Portishead', 'Dummy'), ('Radiohead', 'Kid A'), ('Massive Attack', 'Mezzanine')]


def ents(n): return [entry(*ALBUMS[i]) for i in range(n)]


def recent_home_model(m):
    buf = m.alloc(600); m.u.mem_write(buf, bytes(600))
    m.call(PSYMS['recent_home'], a0=buf, count=4000000)
    n = m.word(buf + 8)
    head = m.read_cstr(m.word(buf + 452))
    cells = [(m.read_cstr(m.word(buf + 340 + 12 * i)), m.read_cstr(m.word(buf + 340 + 12 * i + 4))) for i in range(n)]
    return head, cells


class ST(pulldown.SM):
    """Headless Home machine for recent_start / recent_home* (also subclassed by pins.PH and dailymix.DM)."""
    DELIVER = True

    def __init__(self, entries=None, setting=None, bar=False, start=True, saved=b'123456j\n', hook=True, end=True):
        super().__init__(True)
        self.build(pad=True)
        self.window = self.root
        self.load_image = 0
        self.fs[pulldown.SAVED] = saved
        if entries is not None: self.fs[RECENT] = pod_recent.dump(entries) if not isinstance(entries, bytes) else entries
        if setting is not None: self.fs[SHELF_SET] = setting
        self.placeholder()
        self.fixed = True
        if start: self.start()

    # ---- the world
    def placeholder(self, rgb=(90, 90, 90)): self.images['p_default'] = (16, 16, bytes(rgb + (255,)) * 256)

    def cover(self, artist, album, rgb=(200, 40, 40), size=168):
        key = album_key(artist, album)
        path = art_file(key)
        self.present.add(path); self.files[path] = 4096
        self.images['file://' + path] = (size, size, bytes(rgb + (255,)) * (size * size))
        return key

    def start(self, win=None):
        self.calls = []
        self.call(PSYMS['recent_start'], a0=win or self.root, count=8000000)
        return list(self.calls)

    def home_model(self): return recent_home_model(self)
    def home_albums(self): return self.home_model()[1]
    def shelf_up(self): return bool(self.home_albums())
    def pic(self, i): return self.call(PSYMS['recent_home_pic'], a0=i, count=4000000)

    def open_tile(self, i):
        self.calls = []
        self.call(PSYMS['recent_home_open'], a0=i, count=900000000)
        return list(self.calls)

    def first(self): return self.call(PSYMS['rc_first'], count=40000000)
    def tick(self): return self.call(PSYMS['rc_tick'], count=40000000)

    def decode_all(self, limit=10):
        """The one-shot, then ticks until the timer ends itself (it answers RET_OK): every tile has its cover. The ticks fired."""
        self.first()
        n = 1
        while self.tick() == O['RET_REPEAT'] and n < limit: n += 1
        return n + 1

    def centre(self, bmp):
        """The word of the middle pixel of a bitmap the payload made."""
        data, w, h = self.bitmaps[bmp]
        return struct.unpack_from('<I', bytes(self.u.mem_read(data, w * h * 4)), 4 * (h // 2 * w + w // 2))[0]

    def pic_centre(self, ptr, side=SH_COVER):
        return struct.unpack_from('<I', bytes(self.u.mem_read(ptr, side * side * 4)), 4 * (side // 2 * side + side // 2))[0]

    def _hook(self, u, address, size, _):
        name = self.handlers.get(address)
        if name == 'widget_on' and u.reg_read(UC_MIPS_REG_A1) in self.on_fail:
            self.calls.append(('widget_on', u.reg_read(UC_MIPS_REG_A0), u.reg_read(UC_MIPS_REG_A1), u.reg_read(UC_MIPS_REG_A2), u.reg_read(UC_MIPS_REG_A3)))
            u.reg_write(UC_MIPS_REG_V0, 0); u.reg_write(UC_MIPS_REG_PC, u.reg_read(UC_MIPS_REG_RA))
            return
        super()._hook(u, address, size, _)

    on_fail = frozenset()

    def opened(self):
        """The albums the stock album page was asked for: [(class, row)]."""
        return [(c[2], c[3]) for c in self.calls if c[0] == 'navigator_to_with_context' and c[1] == 'albuminfo_page']


def plain_machine():
    """A machine with no page: the recording code alone."""
    m = Machine()
    m.dirs.add('/mnt/data')
    return m


def covered(m, n=3, rgbs=((200, 40, 40), (40, 200, 90), (40, 90, 220), (200, 200, 40), (90, 40, 200), (40, 200, 200))):
    """The cache files of the first n albums, flat colours."""
    for i in range(n): m.cover(*ALBUMS[i][:2], rgb=rgbs[i])
    return m


LIB = [4, 0, 3, 1, 2, 5, 6]     # the stock album list (by title): the library's albums as indices into ALBUMS


def library(m, order=LIB, rows=None):
    """The stock album list loadLocalClassList leaves; {album index: its row} for order."""
    recs = rows if rows is not None else [(ALBUMS[i][1], ALBUMS[i][0], f'/mnt/mmc/{ALBUMS[i][0]}/{ALBUMS[i][1]}/1.flac') for i in order]
    m.showlist = [m.record(album=a, artist=r, path=p, rid=k + 1) for k, (a, r, p) in enumerate(recs)]
    return {order[k]: k for k in range(len(order))} if rows is None else {}


def file_and_layout_tests(ctx):
    """The constants, the header font widths, the file, recording, headless start and the ticks, the timer."""
    expect = ctx.expect
    raw = os.path.join(WORK, 'rootfs', 'release/assets/default/raw')

    # ------------------------------------------------------------------ constants: patch/offsets.inc, tools/pod_ui.py and tools/pod_recent.py agree
    ui_names = ('SH_W', 'SH_TILES', 'SH_TOP', 'GRID_R', 'SH_BOTTOM', 'SH_HEAD_X', 'SH_HEAD_W', 'SH_HEAD_TOP', 'SH_HEAD_H', 'SH_HEAD_PX', 'SH_HEAD_GAP')
    expect(all(O[k] == getattr(pod_ui, k) for k in ui_names), f'patch/offsets.inc SH_* equal tools/pod_ui.py ({[k for k in ui_names if O[k] != getattr(pod_ui, k)]})')
    expect(all(getattr(pod_ui, k) == O[k] for k in ('GRID_COLS', 'GRID_COVER', 'GRID_GAP', 'GRID_MARGIN', 'GRID_ROW_GAP', 'GRID_TITLE_GAP', 'GRID_TITLE_H', 'GRID_SUB_H')),
           'tools/pod_ui.py reads the grid\'s geometry from offsets.inc: the shelf has the Albums grid\'s cells, not a copy of the numbers')
    expect((O['RC_MAX'], O['RC_STR'], O['RC_PATH'], O['RC_FILE_MAX']) == (pod_recent.MAX, pod_recent.STR, pod_recent.PATH, pod_recent.FILE_MAX) == (6, 96, 256, 3072),
           'the file model and the payload agree on the cap (6 albums), the name and path sizes and the file size')
    expect((GRID_COVER, GRID_GAP, GRID_MARGIN, GRID_COLS, GRID_TITLE_GAP, GRID_TITLE_H, GRID_SUB_H) == (144, 8, 12, 2, 4, 22, 20) and CELL == 190 and PITCH == 200,
           'the Albums grid\'s cell: 144 px cover, 4 px, the album line 22, the artist line 20 (190), rows 200 apart')
    expect(GRID_MARGIN + GRID_COLS * GRID_COVER + (GRID_COLS - 1) * GRID_GAP == 308 <= O['SH_W'] == O['PM_SV_W'] == 310 and SH_TILES == GRID_COLS * SH_ROWS == O['RC_MAX'] == 6,
           'two 144 px covers 8 px apart from x 12 end at x 308: inside the 310 px scroll view (the 10 px strip beside it holds its scroll bar), 12 px margin on the left; 2 x 3 cells = the six albums the file keeps')
    expect(SH_TOP == O['SH_HEAD_TOP'] + O['SH_HEAD_H'] + O['SH_HEAD_GAP'] == 44 and O['SH_BOTTOM'] == 0 and (SH_H1, SH_H2, SH_H3) == (234, 434, 634)
           and O['SH_HEAD_TOP'] + 3 == 20,
           'the shelf geometry: header at 17, first row at 44, 234 px for one row, 434 for two, 634 for three')
    expect(O['SH_HEAD_PX'] == 20 and O['SH_HEAD_PX'] > pod_ui.GRID_ARTIST_PX and O['SH_HEAD_H'] >= O['SH_HEAD_PX'] and O['SH_HEAD_X'] + 2 == GRID_MARGIN
           and O['SH_HEAD_X'] + O['SH_HEAD_W'] == O['SH_W'] and O['SH_HEAD_W'] - 2 * 2 == 296,
           'the header is 20 px, its text starts at 12 and has 296 px up to the edge of the list')
    expect((pod_ui.SH_TITLE_PX, pod_ui.SH_SUB_PX) == (18, 15) and GRID_TITLE_H >= 18 and GRID_SUB_H >= 15, 'the album line is the grid\'s 18 px and the artist line its 15 px, in the grid\'s boxes')
    expect(SH_H2 + 7 * ROW_H + MB_PAD > 450 - 2 * O['HOME_PAD'] and O['GRID_R'] == 10 and O['GRID_R'] * 2 < GRID_COVER,
           'the covers\' corners are GRID_R = 10 px')
    expect(O['RC_FIRST_MS'] > 0 and O['RC_TICK_MS'] > 0 and O['RC_TAP_PX'] == O['SC_DRAG_PX'] == 10,
           'a one-shot before the first decode, a tick per cover, and tap threshold')

    # the header in all 13 languages, at 20 px in the font the device ships
    from awtk_text import Ttf, StbText
    fnt = Ttf(os.path.join(WORK, 'rootfs', 'release/assets/default/raw/fonts/default.ttf'))
    widths = {loc: StbText(fnt, pod_ui.SH_HEAD_PX).layout(pod_i18n.TEXT['Recently Played'][loc])[1] for loc in pod_i18n.LOCALES}
    room = pod_ui.SH_HEAD_W - 4
    widest = max(widths, key=widths.get)
    print(f'  shelf header at {pod_ui.SH_HEAD_PX} px: widest language {widest} ({pod_i18n.TEXT["Recently Played"][widest]}) {widths[widest]} px of {room}; ' + ', '.join(f'{l} {w}' for l, w in sorted(widths.items(), key=lambda kv: -kv[1])[:4]))
    expect(len(widths) == 13 and all(0 < w <= room for w in widths.values()), f'the translated header fits in all 13 languages without needing the ellipsis (widest {widest}: {widths[widest]} of {room} px)')
    others = [p.key for p in pod_ui._emit_pages(pod_pages.PAGES)
              if any(w.name in pod_ui.SH_NAMES for w in awtk_ui.parse(open(os.path.join(raw, 'ui', p.key + '.bin'), 'rb').read()).walk())]
    expect(not others, f'no emitted AWTK page carries the old shelf widgets ({others})')

    # ------------------------------------------------------------------ the file: the model
    e3 = ents(3)
    data = pod_recent.dump(e3)
    expect(data.startswith(b'M1R2\n') and data.count(b'\n') == 4 and pod_recent.parse(data) == e3, 'the model: dump and parse are inverses')
    bad = {'no file content': b'', 'only a newline': b'\n', 'the old magic M1R1 (no compatibility)': b'M1R1\n' + data[5:], 'wrong magic': b'M1R3\n' + data[5:], 'no magic': data[5:], 'magic without newline': b'M1R2',
           'no final newline': data[:-1], 'a 7th line': pod_recent.dump(ents(7)), 'a duplicate key': pod_recent.dump([e3[0], e3[0]]),
           'key zero': b'M1R2\n00000000\tAlbum\tArtist\t/a\n', 'upper case hex': b'M1R2\n0000ABCD\tAlbum\tArtist\t/a\n', 'a short key': b'M1R2\n0000abc\tAlbum\tArtist\t/a\n',
           'a non hex key': b'M1R2\n0000abcg\tAlbum\tArtist\t/a\n', 'an empty album': b'M1R2\n0000abcd\t0000abcd\t0\t\tArtist\t/a\n', 'three fields': b'M1R2\n0000abcd\t0000abcd\t0\tAlbum\tArtist\n',
           'five fields': b'M1R2\n0000abcd\t0000abcd\t0\tAlbum\tArtist\t/a\t/b\n', 'a control byte': b'M1R2\n0000abcd\t0000abcd\t0\tAl\x01bum\tArtist\t/a\n', 'a carriage return': b'M1R2\n0000abcd\t0000abcd\t0\tAlbum\tArtist\t/a\r\n',
           'DEL': b'M1R2\n0000abcd\t0000abcd\t0\tAlbum\tArtist\t/a\x7f\n', 'a NUL': b'M1R2\n0000abcd\t0000abcd\t0\tAlbum\tArt\x00ist\t/a\n', 'a blank line': data + b'\n',
           'an album of 96 bytes': b'M1R2\n0000abcd\t0000abcd\t0\t' + b'a' * 96 + b'\tArtist\t/a\n', 'a path of 256 bytes': b'M1R2\n0000abcd\t0000abcd\t0\tAlbum\tArtist\t/' + b'p' * 255 + b'\n',
           'more than the file size': b'M1R2\n' + b'0000abcd\t0000abcd\t0\tAlbum\tArtist\t/a\n' * 1 + b'#' * 4000, 'the key without fields': b'M1R2\n0000abcd\n',
           'a space before the key': b'M1R2\n 000abcd\tAlbum\tArtist\t/a\n', 'a tab inside the path': b'M1R2\n0000abcd\t0000abcd\t0\tAlbum\tArtist\t/a\tb\n'}
    good = {'only the magic': b'M1R2\n', 'one album': pod_recent.dump(e3[:1]), 'three albums': data, 'six albums': pod_recent.dump(ents(6)),
            'an empty artist and path': b'M1R2\n0000abcd\t0000abcd\t0\tAlbum\t\t\n', 'an album of 95 bytes': b'M1R2\n0000abcd\t0000abcd\t0\t' + b'a' * 95 + b'\tArtist\t/a\n',
            'a path of 255 bytes': b'M1R2\n0000abcd\t0000abcd\t0\tAlbum\tArtist\t/' + b'p' * 254 + b'\n', 'UTF-8 names': pod_recent.dump([entry('Björk', 'Homogénic')])}
    expect(all(pod_recent.parse(v) == [] for v in bad.values()), f'the model refuses every malformed file ({[k for k, v in bad.items() if pod_recent.parse(v)]})')
    expect(all(len(pod_recent.parse(v)) == v.count(b'\n') - 1 for v in good.values()), f'and accepts the valid ones ({[k for k, v in good.items() if len(pod_recent.parse(v)) != v.count(chr(10).encode()) - 1]})')

    # ------------------------------------------------------------------ the payload reads the same: every file, shown or not
    differ = []
    for name, blob in list(good.items()) + list(bad.items()):
        want = pod_recent.parse(blob)
        m = ST(blob)
        got = m.home_albums()
        exp = [(a, r) for _, _, _, a, r, _ in want[:SH_TILES]]
        if not (m.shelf_up() == bool(want) and got == exp): differ.append(f'"{name}": {got} vs {exp}')
    expect(not differ, f'every one of the {len(good) + len(bad)} files: recent_home exposes the albums the model reads, or none when it reads none {differ}')
    m = ST(None)
    expect(not m.shelf_up(), 'no file at all: no shelf')
    m = ST(e3, start=False); m.card_mounted = False; m.start()
    expect(not m.shelf_up() and not [c for c in m.calls if c[0] == 'open' and c[1] == RECENT], 'no card: the file under the mount point is not read, no shelf')
    m = ST(e3); m.card_mounted = False; m.fire(EVT_FG)
    expect(not m.shelf_up(), 'the card taken out while Home is open: the next to-foreground empties the shelf')
    m.card_mounted = True; m.fs[RECENT] = pod_recent.dump(ents(2)); m.fire(EVT_FG)
    expect(m.shelf_up(), 'another card in: its list is shown')
    m2 = ST(e3, start=False); m2.fail.add(('open', RECENT)); m2.start()
    expect(not m2.shelf_up(), 'a file that cannot be opened: no shelf')

    # ------------------------------------------------------------------ recording: order, de-duplication, the cap, no write when nothing changed
    m = plain_machine()
    def track(album, artist, path=None, title='Song'):
        return m.record(album=album, artist=artist, path=path or f'/mnt/mmc/{artist}/{album}/1.flac', title=title, name='1.flac')
    def note(t):
        r = m.call(PSYMS['recent_note'], a0=t, count=3000000); return r
    tracks = [track(a, r) for r, a in ALBUMS]
    def writes(): return [c for c in m.calls if c[0] == 'rename']
    expect(note(tracks[0]) == 1 and m.fs.get(RECENT) == pod_recent.dump([entry(*ALBUMS[0])]), 'the first album is recorded: the file holds it')
    expect(writes() == [('rename', RECENT_TMP, RECENT)] and ('fsync', RECENT_TMP) in m.calls, 'written atomically (temp file, fsync, rename onto the file)')
    m.calls = []; r = note(tracks[0])
    expect(r == 0 and quiet(m), f'the same album again: nothing changes, nothing is opened, read or written ({m.calls})')
    m.calls = []; r = note(track(ALBUMS[0][1], ALBUMS[0][0], path='/mnt/mmc/other/2.flac', title='Another song'))
    expect(r == 0 and quiet(m) and m.fs[RECENT] == pod_recent.dump([entry(*ALBUMS[0])]), 'another track of the same album: still nothing')
    expect(note(tracks[1]) == 1 and pod_recent.parse(m.fs[RECENT]) == [entry(*ALBUMS[1]), entry(*ALBUMS[0])], 'a second album goes in front of the first')
    expect(note(tracks[0]) == 1 and [e[0] for e in pod_recent.parse(m.fs[RECENT])] == [entry(*ALBUMS[0])[0], entry(*ALBUMS[1])[0]],
           'an album already in the list moves to the front, it is not added twice')
    for i in (2, 3, 4, 5): note(tracks[i])
    want = [entry(*ALBUMS[i]) for i in (5, 4, 3, 2, 0, 1)]
    expect(pod_recent.parse(m.fs[RECENT]) == want, 'six albums are kept, the most recent first')
    note(tracks[6])
    expect([e[0] for e in pod_recent.parse(m.fs[RECENT])] == [entry(*ALBUMS[i])[0] for i in (6, 5, 4, 3, 2, 0)], 'a seventh pushes the oldest out: the list stays at six')
    note(tracks[3])
    expect([e[0] for e in pod_recent.parse(m.fs[RECENT])] == [entry(*ALBUMS[i])[0] for i in (3, 6, 5, 4, 2, 0)] and len(pod_recent.parse(m.fs[RECENT])) == 6,
           'an album from the middle of a full list moves to the front, nothing falls off')
    m.calls = []; before = m.fs[RECENT]
    expect(note(tracks[3]) == 0 and quiet(m) and m.fs[RECENT] == before, 'and the most recent again changes nothing')
    nowrites = len([c for c in m.calls if c[0] in ('open', 'write', 'rename', 'fsync')])
    expect(nowrites == 0, 'no file call')
    untagged = track('', 'Artist')
    m.calls = []
    expect(note(untagged) == 0 and quiet(m) and m.fs[RECENT] == before, 'an album with an empty album tag is not recorded')
    expect(m.call(PSYMS['recent_note'], a0=0, count=100000) == 0 and m.calls == [], 'no track (nothing is playing): nothing')
    # the stored fields: control bytes, cut names, paths
    m = plain_machine()
    t = m.record(album='Tab\tAlbum\nLine', artist='Arti\x01st', path='/mnt/mmc/a\tb/1.flac', title='T', name='1.flac')
    note(t)
    got = pod_recent.parse(m.fs[RECENT])
    expect(got == [(pod_recent.identity('Tab\tAlbum\nLine'), fnv(fnv(O['FNV_SEED'], 'Arti\x01st'), 'Tab\tAlbum\nLine') or 1, 0, 'Tab Album Line', 'Arti st', '/mnt/mmc/a b/1.flac')],
           f'control bytes in the tags become spaces, so the file stays valid and the key is still the album\'s ({got})')
    long_a = 'é' * 60                                    # 120 bytes: must be cut at 95 without splitting a sequence
    m = plain_machine(); t = m.record(album=long_a, artist='X', path='/p/' + 'ü' * 200, title='T', name='1.flac'); note(t)
    got = pod_recent.parse(m.fs[RECENT])
    want_a = pod_recent.field(long_a.encode('utf-8'), pod_recent.STR).decode('latin-1')
    want_p = pod_recent.field(('/p/' + 'ü' * 200).encode('utf-8'), pod_recent.PATH).decode('latin-1')
    expect(len(got) == 1 and got[0][3] == want_a and got[0][5] == want_p and len(want_a.encode('latin-1')) == 94 and utf8(want_a) == 'é' * 47,
           f'a long name is cut at 94 bytes (47 whole characters, never half of one), a long path at 255 ({len(got[0][3]) if got else None})')
    # an existing file is the start; a malformed one is replaced
    m = plain_machine(); m.fs[RECENT] = pod_recent.dump(e3); note(track('Dummy', 'Portishead'))
    expect([e[0] for e in pod_recent.parse(m.fs[RECENT])] == [entry('Portishead', 'Dummy')[0]] + [e[0] for e in e3], 'the first note reads the file: the new album joins the albums already in it')
    m = plain_machine(); m.fs[RECENT] = b'M1R2\ngarbage'; note(track('Dummy', 'Portishead'))
    expect(pod_recent.parse(m.fs[RECENT]) == [entry('Portishead', 'Dummy')], 'a malformed file reads as empty: the list starts again with this album')
    m = plain_machine(); m.fs[RECENT] = pod_recent.dump(e3); note(track(e3[0][3], e3[0][4]))
    expect(m.fs[RECENT] == pod_recent.dump(e3), 'the most recent album of a file is not written again')
    # a failed write: this entry is lost (the next change starts from the card), the file is as it was
    m = plain_machine(); m.fail.add(('write', RECENT_TMP))
    r = m.call(PSYMS['recent_note'], a0=m.record(album='A', artist='B', path='/p', title='t', name='n'), count=3000000)
    expect(r == 1 and RECENT not in m.fs and RECENT_TMP not in m.fs, 'a write that fails is no change on the card (and the temp file is gone)')
    m.fail.clear()
    m.call(PSYMS['recent_note'], a0=m.record(album='C', artist='D', path='/q', title='t', name='n'), count=3000000)
    expect([e[3] for e in pod_recent.parse(m.fs[RECENT])] == ['C'], 'the next album change writes the card\'s list with the new album')
    # the list lives on the card: every write is under CARD_DIR, nothing without a card, a swapped card's list is the new card's
    expect(RECENT.startswith(CARD) and RECENT_TMP.startswith(CARD) and ('mkdir', CARD) in m.calls, 'the file and its temp file are in the card folder, made first')
    m = plain_machine()
    r = m.call(PSYMS['recent_note'], a0=m.record(album='A', artist='B', path='http://nd.example:4533/rest/stream.view?u=x&t=y&s=z', title='t', name='n'), count=3000000)
    expect(r == 0 and RECENT not in m.fs, 'a streamed server track is never recorded (its path holds the credentials)')
    m = plain_machine(); m.card_mounted = False
    r = m.call(PSYMS['recent_note'], a0=m.record(album='A', artist='B', path='/p', title='t', name='n'), count=3000000)
    card_io = [c for c in m.calls if c[0] in ('open', 'write', 'rename', 'mkdir', 'fsync', 'unlink') and not {SCROBBLE_SET, HISTORY_SET} & set(c[1:2])]   # the scrobble poll's one read of its two flash settings is not the card
    expect(r == 0 and not card_io and not m.fs and CARD not in m.dirs, f'no card: nothing is recorded, opened or written ({card_io})')
    m = plain_machine(); m.fs['/mnt/data/m1plus/recently-played'] = pod_recent.dump(e3)
    m.call(PSYMS['recent_note'], a0=m.record(album='Dummy', artist='Portishead', path='/p', title='t', name='n'), count=3000000)
    expect(RECENT in m.fs and m.fs['/mnt/data/m1plus/recently-played'] == pod_recent.dump(e3) and len(pod_recent.parse(m.fs[RECENT])) == 1, 'the old flash file is neither read nor touched')
    m = plain_machine(); m.fs[RECENT] = pod_recent.dump(e3)
    t1 = m.record(album='Dummy', artist='Portishead', path='/p', title='t', name='n')
    m.call(PSYMS['recent_note'], a0=t1, count=3000000)
    other = [entry('Radiohead', 'Kid A')]
    m.fs[RECENT] = pod_recent.dump(other)            # the card in the slot is swapped for another one: it holds its own list
    m.call(PSYMS['recent_note'], a0=m.record(album='Mezzanine', artist='Massive Attack', path='/q', title='t', name='n'), count=3000000)
    got = [e[3] for e in pod_recent.parse(m.fs[RECENT])]
    expect(got == ['Mezzanine', 'Kid A'], f'a card swap: the new album joins the new card\'s list, nothing of the old card is written onto it ({got})')

    # ------------------------------------------------------------------ start: nothing decoded, one short one-shot, recent_home populated
    m = covered(ST(e3, start=False))
    calls = m.start()
    ons = [(c[1], c[2], c[3]) for c in calls if c[0] == 'widget_on']
    want = [(m.root, EVT_DESTROY, PSYMS['rc_on_destroy']), (m.root, EVT_BG, PSYMS['rc_on_background']), (m.root, EVT_FG, PSYMS['rc_on_foreground'])]
    expect(ons == want, f'start registers only window destroy, to-background and to-foreground ({len(ons)} handlers)')
    expect(m.timers == [(PSYMS['rc_first'], O['RC_FIRST_MS'])] and 0 < O['RC_FIRST_MS'] <= 250, f'one short one-shot, nothing else is armed at start ({m.timers})')
    expect(not [c for c in calls if c[0] in ('bitmap_create_ex', 'widget_load_image', 'fopen', 'loadLocalClassList', 'loadAlbumList', 'canvas_draw_image', 'timer_remove')],
           'start decodes nothing, allocates no bitmap, loads no album list')
    head, cells = m.home_model()
    expect(head == 'Recently Played' and cells == [(a, r) for _, _, _, a, r, _ in e3], f'recent_home exposes header and 3 albums immediately ({head}, {cells})')
    expect([m.pic(i) for i in range(3)] == [0, 0, 0], 'no cover pixels before the first tick')

    # the one-shot and the ticks: one cover each
    r = m.first()
    expect(m.timers[-1:] == [(PSYMS['rc_tick'], O['RC_TICK_MS'])] and r == 0, 'the one-shot arms the repeating tick (and ends itself)')
    k = album_key(*ALBUMS[0])
    expect(m.names().count('bitmap_create_ex') == 1 and m.names().count('widget_load_image') == 1 and ('widget_load_image', 'file://' + art_file(k)) in m.calls,
           'and decodes ONE cover: the first album\'s Cover Flow cache file')
    expect(('bitmap_create_ex', SH_COVER, SH_COVER) in m.calls and m.pic(0) != 0 and m.pic(1) == 0, 'into a 144 x 144 bitmap, exposed via recent_home_pic(0)')
    r = m.tick()
    expect(r == O['RET_REPEAT'] and m.names().count('widget_load_image') == 1 and m.names().count('bitmap_create_ex') == 1, 'a tick: the second cover only, the timer stays')
    r = m.tick()
    expect(r == 0 and m.names().count('widget_load_image') == 1, 'the third cover; the timer ends itself with it (RET_OK)')
    r = m.tick()
    expect(r == 0 and not [c for c in m.calls if c[0] in ('widget_load_image', 'bitmap_create_ex')], 'a tick that still arrives has nothing to do')
    expect(len(m.bitmaps) == 3 and all((w, h) == (SH_COVER, SH_COVER) for _, w, h in m.bitmaps.values()) and 4 * SH_COVER * SH_COVER * 4 < 340000,
           f'three 144 x 144 RGBA bitmaps ({3 * SH_COVER * SH_COVER * 4} bytes; {4 * SH_COVER * SH_COVER * 4} for four) are all the memory the tiles use')
    bm = list(m.bitmaps)
    expect([m.pic(i) for i in range(3)] == [m.bitmaps[b][0] for b in bm] and m.pic(3) == 0, 'recent_home_pic returns the three resident pixel buffers in order')
    def px(i):
        data, w, h = m.bitmaps[bm[i]]
        return bytes(m.u.mem_read(data, w * h * 4)), w
    rgbs = ((200, 40, 40), (40, 200, 90), (40, 90, 220))
    for i in range(3):
        p, w = px(i)
        c = struct.unpack_from('<I', p, 4 * (w // 2 * w + w // 2))[0]
        expect(minibar.rgb_of(c) == rgbs[i] and c >> 24 == 255, f'tile {i}: the album\'s cache picture, box-filtered from 168 to 144 px ({minibar.rgb_of(c)})')
    p, w = px(0)
    word = lambda x, y: struct.unpack_from('<I', p, 4 * (y * w + x))[0]
    cov = minibar.corner_coverage(SH_R)
    got = [(minibar.rgb_of(word(x, y)), word(x, y) >> 24) for y in range(SH_R) for x in range(SH_R)]
    expect(got == [(rgbs[0], 255 - c) for c in cov] and got[0][1] == 0 and got[-1][1] == 255, 'the corner arc is anti-aliased (radius GRID_R = 10), in the alpha: the held cover of the LVGL Home lies on others')
    mirrored = all(word(x, y) == word(w - 1 - x, w - 1 - y) == word(w - 1 - x, y) == word(x, w - 1 - y) for y in range(SH_R) for x in range(SH_R))
    corners = [word(x, y) >> 24 for x, y in ((0, 0), (w - 1, 0), (0, w - 1), (w - 1, w - 1))]
    mids = [minibar.rgb_of(word(x, y)) for x, y in ((w // 2, 0), (0, w // 2), (w - 1, w // 2), (w // 2, w - 1))]
    expect(mirrored and corners == [0] * 4 and mids == [rgbs[0]] * 4, 'all four corners are rounded the same, the edges between them keep the cover')
    expect(struct.unpack('<H', m.u.mem_read(bm[0] + O['BITMAP_FLAGS'], 2))[0] & 1 == 0, 'so the shelf\'s tiles are not flagged opaque')

    # the placeholder: no cache file, the "no art" marker, a picture that does not decode, no placeholder image
    def one_tile(prep, entries=None):
        m = ST(entries or e3[:1], start=False)
        m.cover(*ALBUMS[0][:2]); prep(m); m.start(); m.decode_all()
        data, w, h = next(iter(m.bitmaps.values()))
        p = bytes(m.u.mem_read(data, w * h * 4))
        return m, struct.unpack_from('<I', p, 4 * (w // 2 * w + w // 2))[0]
    def no_file(m): m.present.discard(art_file(album_key(*ALBUMS[0][:2]))); m.files.pop(art_file(album_key(*ALBUMS[0][:2])), None)
    m, c = one_tile(no_file)
    expect(minibar.rgb_of(c) == (90, 90, 90) and 'p_default' in m.loads and not [u_ for u_ in m.loads if u_.startswith('file://')], 'no cache file: the placeholder')
    def marker(m): m.files[art_file(album_key(*ALBUMS[0][:2]))] = 0
    m, c = one_tile(marker)
    expect(minibar.rgb_of(c) == (90, 90, 90) and not [u_ for u_ in m.loads if u_.startswith('file://')], 'the empty "no art" marker: the placeholder, the file is not opened as a picture')
    def undecodable(m): m.images.pop('file://' + art_file(album_key(*ALBUMS[0][:2])))
    m, c = one_tile(undecodable)
    expect(minibar.rgb_of(c) == (90, 90, 90), 'a picture that does not decode: the placeholder')
    def nothing(m): no_file(m); m.images.pop('p_default')
    m, c = one_tile(nothing)
    expect(c == GREY, f'no placeholder image either: flat grey ({c:#x})')
    m, c = one_tile(no_file)
    data, w, h = next(iter(m.bitmaps.values())); p = bytes(m.u.mem_read(data, w * h * 4))
    expect(struct.unpack_from('<I', p, 0)[0] >> 24 == 0, 'and the placeholder\'s corners are rounded too')
    # a cache file that appears later (the Albums page builds the covers in the background): the placeholder tile is redone when Home is in front again
    m = ST(e3[:1], start=False); m.start(); m.decode_all()
    expect(minibar.rgb_of(m.centre(next(iter(m.bitmaps)))) == (90, 90, 90), 'a tile starts as the placeholder when its album has no cache file yet')
    m.cover(*ALBUMS[0][:2], rgb=(10, 220, 10)); m.timers = []; m.calls = []
    m.fire(EVT_FG)
    expect(m.timers == [(PSYMS['rc_tick'], O['RC_TICK_MS'])], 'back in front the tile whose cover exists now is queued again')
    m.tick()
    expect(minibar.rgb_of(m.centre(list(m.bitmaps)[-1])) == (10, 220, 10) and len(m.bitmaps) == 2, 'and made again into a bitmap of its own (the shared disc stays for the tiles that still need it)')

    # ------------------------------------------------------------------ the timer's lifecycle
    m = covered(ST(e3)); m.first()
    m.timers = []; m.calls = []
    m.fire(EVT_BG)
    expect(('timer_remove', 0x777) in m.calls, 'to-background removes the timer')
    r = m.tick()
    expect(r == 0 and m.names() == [], 'a tick that still arrives ends itself and does nothing')
    m.calls = []; m.fire(EVT_BG)
    expect(m.names().count('timer_remove') == 0, 'a second to-background has nothing to remove')
    m.timers = []; m.calls = []
    m.fire(EVT_FG)
    expect(m.timers == [(PSYMS['rc_tick'], O['RC_TICK_MS'])] and 'widget_load_image' not in m.names(), 'to-foreground reads the list again and arms the tick for the covers still to make (nothing is decoded in the event)')
    m.timers = []; m.fire(EVT_FG)
    expect(not m.timers, 'and not twice')
    m.tick(); m.tick()
    expect(len(m.bitmaps) == 3 and m.names().count('timer_remove') == 0, 'the remaining covers are made, the timer ends itself')
    m = covered(ST(e3)); m.fire(EVT_BG); m.timers = []; m.fire(EVT_FG)
    expect(m.timers == [(PSYMS['rc_first'], O['RC_FIRST_MS'])], 'a menu that was sent back before its one-shot ran gets the one-shot again, not a decode')
    m = covered(ST(e3)); m.fire(EVT_BG); m.timers = []; m.first()
    expect(not m.timers and 'widget_load_image' not in m.names(), 'a one-shot that fires after the window went to the back arms and decodes nothing')
    # destroy
    m = covered(ST(e3)); m.first()
    bmp = list(m.bitmaps)
    m.calls = []; m.call(PSYMS['rc_on_destroy'], a0=m.root + 0x100, a1=0)
    expect(not m.calls, 'another window\'s destroy is ignored')
    m.call(PSYMS['rc_on_destroy'], a0=m.root, a1=0)
    expect(('timer_remove', 0x777) in m.calls and [c for c in m.calls if c[0] == 'bitmap_destroy'] == [('bitmap_destroy', b) for b in bmp], 'destroy removes the timer and frees the covers')
    m.tick(); a = m.names(); m.first(); a += m.names()
    expect(a == [], f'late callbacks do nothing ({a})')
    expect(not m.shelf_up() and m.pic(0) == 0, 'no shelf or cover after destroy')
    nt = len(m.timers)
    m.call(PSYMS['rc_on_background'], a0=m.root, a1=0); a = m.names(); m.call(PSYMS['rc_on_foreground'], a0=m.root, a1=0)
    expect(a + m.names() == [] and len(m.timers) == nt, 'and the window events of a finished page are ignored')
    # a second window before the first one's destroy: the old one's timer goes
    m = covered(ST(e3)); m.first(); m.calls = []; m.start(win=m.root + 0x100)
    expect(('timer_remove', 0x777) in m.calls and m.timers[-1:] == [(PSYMS['rc_first'], O['RC_FIRST_MS'])], 'a window started over a live one replaces the old state and timer')
    m.calls = []; m.call(PSYMS['rc_on_destroy'], a0=m.root, a1=0)
    expect(not m.calls, 'the earlier window\'s late destroy leaves the new one alone')


def grid_and_tap_tests(ctx):
    """The 1..6 tiles in recent_home / recent_home_pic and opening albums via recent_home_open."""
    expect, e3 = ctx.expect, ents(3)
    # ------------------------------------------------------------------ 1 to 6 albums
    COLORS = ((200, 40, 40), (40, 200, 90), (40, 90, 220), (200, 200, 40), (90, 40, 200), (40, 200, 200))
    for na in (1, 2, 3, 4, 5, 6):
        real = na in (1, 6)     # decoded covers for one and six albums; the shared placeholder between
        m = ST(ents(na), start=False)
        if real:
            for i in range(na): m.cover(*ALBUMS[i][:2], rgb=COLORS[i])
        m.start(); m.decode_all()
        cells = m.home_albums()
        pics = [m.pic(i) for i in range(na)]
        expect(cells == [(u(ALBUMS[i][1]), u(ALBUMS[i][0])) for i in range(na)] and all(pics) and (na == 6 or m.pic(na) == 0),
               f'{na} album(s): recent_home exposes {na} cells and pixel buffers ({len(cells)})')
        if not real: continue
        bm = list(m.bitmaps)
        expect(len(bm) == na and len(m.bitmaps) * GRID_COVER * GRID_COVER * 4 == na * 82944 <= 497664, f'{na} album(s): {na} x 82,944 B of covers (at most 497,664 B for six)')
        m.call(PSYMS['rc_on_destroy'], a0=m.root, a1=0)
        expect([c[1] for c in m.calls if c[0] == 'bitmap_destroy'] == bm, f'{na} album(s): all the covers are freed on destroy')
    m = ST(ents(6), start=False); m.start(); m.decode_all()
    expect(len(m.bitmaps) == 1 and len({m.pic(i) for i in range(6)}) == 1, 'six albums with no cover: one shared disc bitmap, not six')
    m.call(PSYMS['rc_on_destroy'], a0=m.root, a1=0)
    expect(len([c for c in m.calls if c[0] == 'bitmap_destroy']) == 1, 'and it is freed too')
    # dynamic list size changes on foreground
    m = ST(ents(2))
    expect(len(m.home_albums()) == 2, 'two albums')
    for n_ in (6, 3, 5, 1):
        m.fs[RECENT] = pod_recent.dump(ents(n_)); m.fire(EVT_FG)
        expect(len(m.home_albums()) == n_, f'{n_} albums after foreground reload')

    # ------------------------------------------------------------------ opening albums via recent_home_open
    m = covered(ST(ents(3))); row_of = library(m)
    wrong = []
    for i in range(3):
        m.open_tile(i)
        if m.opened() != [(O['CLASS_ALBUMS'], row_of[i])]: wrong.append((i, m.opened()))
    expect(not wrong, f'recent_home_open(0..2) opens each album\'s stock row {wrong}')
    m.open_tile(0)
    names = [c[0] for c in m.calls]
    expect(names.count('loadLocalClassList') == 1 and names.count('loadAlbumList') == 1 and names.count('albumcoverinfo_init') == 1 and names.count('batchadd_albumcover_task') == 1
           and names.count('deque_destroy') == 1, f'the stock list is loaded, copied and released once, then the Albums grid\'s own sequence runs ({names})')
    expect(('loadLocalClassList', O['CLASS_ALBUMS']) in m.calls and ('loadAlbumList', O['CLASS_ALBUMS'], 0, '') in m.calls, 'the library\'s albums (0xf003), the Albums page\'s sequence')
    # out-of-range indices open nothing
    for bad_i in (-1, 3, 6):
        m.open_tile(bad_i)
        expect(m.opened() == [] and not [c for c in m.calls if c[0] == 'loadLocalClassList'], f'recent_home_open({bad_i}) opens nothing')
    # the row found: by the key; the title of another artist (a compilation); the case; the track path; none at all
    def lib_with(rows):
        m = covered(ST(ents(3))); library(m, rows=rows); m.calls = []; return m
    base = [(a, r, f'/mnt/mmc/{r}/{a}/1.flac') for r, a in ALBUMS[:3]]
    m = lib_with([base[1], base[0], base[2]]); m.open_tile(0)
    expect(m.opened() == [(O['CLASS_ALBUMS'], 1)], f'by the album key ({m.opened()})')
    m = lib_with([('Other', 'Other artist', '/x/1.flac'), ('Kind of Blue', 'Various Artists', '/y/1.flac'), base[1]]); m.open_tile(0)
    expect(m.opened() == [(O['CLASS_ALBUMS'], 1)], f'else by the album title, whatever the artist (a compilation lists one artist) ({m.opened()})')
    m = lib_with([('Other', 'Other artist', '/x/1.flac'), ('KIND of blue', 'Various Artists', '/y/1.flac')]); m.open_tile(0)
    expect(m.opened() == [(O['CLASS_ALBUMS'], 1)], f'ASCII case aside ({m.opened()})')
    m = lib_with([('Other', 'Other artist', '/x/1.flac'), ('Kind of Blue (Remastered)', 'Miles', e3[0][5])]); m.open_tile(0)
    expect(m.opened() == [(O['CLASS_ALBUMS'], 1)], f'else by the recorded track\'s path ({m.opened()})')
    m = lib_with([('Other', 'Other artist', '/x/1.flac'), ('Another', 'Miles', '/z/1.flac')]); m.open_tile(0)
    expect(m.opened() == [] and not [c for c in m.calls if c[0] == 'navigator_to_with_context'],
           'an album that is gone from the library: nothing opens (and nothing crashes)')
    expect(not [c for c in m.calls if c[0] in ('loadAlbumList', 'albumcoverinfo_init', 'batchadd_albumcover_task')], 'not even the stock sequence starts')
    m = lib_with([('Kind of Blue', 'Various', '/y/1.flac')]); m.showlist[0:1] = [m.record(album='Kind of Blue', artist='Various', path='/y/1.flac', rid=-1)]
    m.open_tile(0)
    expect(m.opened() == [], 'the "Unknown Album" row (id -1) is never matched by title')
    m = covered(ST(ents(3))); m.showlist = []; m.open_tile(0)
    expect(m.opened() == [] and not [c for c in m.calls if c[0] == 'loadAlbumList'], 'an empty library: nothing opens')


def refresh_and_fallback_tests(ctx):
    """Home in front again, the Settings switch, every failure's fallback, lvhome_open / hm_open, recording, the album's identity and cover key."""
    expect = ctx.expect
    row_of = {i: k for k, i in enumerate(LIB)}
    # ------------------------------------------------------------------ Home in front again: the list and the switch are read again, only the changed tiles are redone
    def rgb_cover(m, i, rgb): m.cover(*ALBUMS[i][:2], rgb=rgb)
    def centre_of(m, ptr): return minibar.rgb_of(m.pic_centre(ptr))
    m = covered(ST(ents(3))); library(m)
    rgb_cover(m, 3, (250, 250, 20))
    m.decode_all()
    bm = list(m.bitmaps)
    ptrs = [m.bitmaps[b][0] for b in bm]
    m.fs[RECENT] = pod_recent.dump([entry(*ALBUMS[3])] + ents(2)); m.timers = []; m.calls = []
    m.fire(EVT_FG)
    expect(m.names().count('open') >= 1 and 'widget_load_image' not in m.names() and 'bitmap_create_ex' not in m.names() and m.names().count('bitmap_destroy') == 1, 'to-foreground reads the file again and decodes nothing in the event; the cover of the album that dropped out is freed')
    expect(m.timers == [(PSYMS['rc_tick'], O['RC_TICK_MS'])], 'one tile is queued: the tick is armed')
    expect(m.home_albums() == [(u(ALBUMS[3][1]), u(ALBUMS[3][0])), (u(ALBUMS[0][1]), u(ALBUMS[0][0])), (u(ALBUMS[1][1]), u(ALBUMS[1][0]))],
           'recent_home shows the new list: the album played last first')
    expect([m.pic(i) for i in range(3)] == [0, ptrs[0], ptrs[1]],
           f'the two albums that moved one place keep their covers without a decode ({[hex(m.pic(i)) for i in range(3)]})')
    m.tick()
    expect(m.names().count('widget_load_image') == 1 and ('widget_load_image', 'file://' + art_file(album_key(*ALBUMS[3][:2]))) in m.calls and m.names().count('bitmap_create_ex') == 1
           and 'bitmap_destroy' not in m.names(), 'one tick decodes the new album only, into a bitmap of its own')
    expect([m.pic(i) for i in (1, 2)] == [ptrs[0], ptrs[1]] and len(m.bitmaps) == 3 and bm[2] not in m.bitmaps, 'the two kept bitmaps and the new one are all there is')
    expect([centre_of(m, m.pic(i)) for i in range(3)] == [(250, 250, 20), (200, 40, 40), (40, 200, 90)], 'the new cover first, then the two that moved right')
    # nothing changed: nothing is redone
    m.timers = []; m.calls = []; m.fire(EVT_FG)
    expect(not m.timers and 'widget_load_image' not in m.names() and 'bitmap_destroy' not in m.names() and len(m.bitmaps) == 3, 'the same list: no tile is redone')
    # fewer albums: the bitmaps of the tiles that go are freed
    m.fs[RECENT] = pod_recent.dump(ents(1)); m.calls = []; m.fire(EVT_FG)
    expect(m.names().count('bitmap_destroy') == 2 and m.shelf_up() and len(m.bitmaps) == 1 and len(m.home_albums()) == 1, 'one album left: the shelf stays with one tile, two bitmaps are freed')
    # none: the shelf goes, nothing stays allocated
    m.fs[RECENT] = pod_recent.dump([]); m.calls = []; m.fire(EVT_FG)
    expect(not m.shelf_up() and not m.bitmaps and m.pic(0) == 0, 'no album: recent_home reports zero albums, the bitmap is freed')
    # an album again: the shelf is back, one tick
    m.fs[RECENT] = pod_recent.dump(ents(2)); m.timers = []; m.fire(EVT_FG)
    expect(m.shelf_up() and len(m.home_albums()) == 2 and m.timers == [(PSYMS['rc_tick'], O['RC_TICK_MS'])], 'an album again: the shelf is back, the covers are queued')
    # recent_home_over pauses on 1 and refreshes on 0
    m.fs[RECENT] = pod_recent.dump(ents(1)); m.calls = []
    m.call(PSYMS['recent_home_over'], a0=1, count=4000000)
    m.call(PSYMS['recent_home_over'], a0=0, count=8000000)
    expect(len(m.home_albums()) == 1, 'recent_home_over(0) reloads the list')
    # the switch (Settings > Home Screen)
    m = covered(ST(ents(3))); m.decode_all()
    m.fs[SHELF_SET] = b'0\n'; m.calls = []; m.fire(EVT_FG)
    expect(not m.shelf_up(), 'the switch off: recent_home reports zero albums')
    m.fs[SHELF_SET] = b'1\n'; m.calls = []; m.fire(EVT_FG)
    expect(m.shelf_up() and 'widget_load_image' not in m.names(), 'on again: the shelf is back with its covers (kept in RAM, nothing decoded)')
    for content, up in ((b'0', False), (b'0\n', False), (b'1\n', True), (b'x', True), (b'', True), (b'00', True), (b'0x', True), (b'\n', True)):
        m = ST(ents(3), setting=content)
        expect(m.shelf_up() == up, f'switch file {content!r}: the shelf is {"up" if up else "hidden"} at start')
    m = ST(ents(3), setting=b'0\n')
    expect(m.timers == [(PSYMS['rc_first'], O['RC_FIRST_MS'])] and not m.shelf_up(), 'switch off at start: the page is set up (the switch can come on), the shelf is not shown')
    m.fire(EVT_FG); m.timers = []; m.first()
    expect(not m.timers and 'widget_load_image' not in m.names() and not m.bitmaps, 'and no cover is decoded for a shelf that is not shown')
    # a new album recorded under a menu that is in front (the mini bar's tick): the shelf shows it at once
    m = covered(ST(ents(3))); m.decode_all(); rgb_cover(m, 3, (250, 250, 20))
    t = m.record(album=ALBUMS[3][1], artist=ALBUMS[3][0], path='/mnt/mmc/x/1.flac', title='T', name='1.flac'); m.play([t], 0)
    r = m.call(PSYMS['recent_note'], a0=t, count=3000000)
    expect(r == 1 and pod_recent.parse(m.fs[RECENT])[0][0] == pod_recent.identity(ALBUMS[3][1]), 'the bar\'s note puts the new album first in the file')
    m.timers = []; m.calls = []; m.call(PSYMS['recent_refresh'], count=8000000)
    expect(m.home_albums()[0] == (u(ALBUMS[3][1]), u(ALBUMS[3][0])) and m.timers == [(PSYMS['rc_tick'], O['RC_TICK_MS'])] and 'open' not in m.names(),
           'recent_refresh shows it without reading the file again, the cover is queued')
    m.fire(EVT_BG); m.calls = []; m.call(PSYMS['recent_refresh'], count=8000000)
    expect(m.names() == [], 'a menu that is not in front is left alone by the refresh (it reads the file when it comes back)')

    # ------------------------------------------------------------------ the Settings > Home Screen setting (its switch is a row of the Sections page, patch/menu.c; tests: menutap)
    homeset = pod_pages.HOMESET_PAGE
    expect([(r.label, r.action) for r in homeset.rows] == [('Main Menu', pod_pages.ACT_PAGE), ('Sections', pod_pages.ACT_PAGE), ('Extras', pod_pages.ACT_PAGE), ('Regenerate Daily Mix', pod_pages.ACT_REGEN)]
           and not [r for r in homeset.rows if r.action in pod_pages.SWITCH_ACTIONS] and homeset.rows[1].arg == pod_pages.SECTIONS_PAGE_INDEX and pod_pages.SECTIONS_ROWS == ['Daily Mix', 'Recent Albums', 'Listening Stats'],
           'the Home Screen page has the link row Sections instead of the Recent Albums and Daily Mix switches; the page\'s rows are those two')
    expect('Recent Albums' in pod_i18n.TEXT and all(pod_i18n.TEXT['Recent Albums'][l] for l in pod_i18n.LOCALES) and len(pod_i18n.TEXT['Recent Albums']) == 13,
           'with a text in all 13 languages (the shorter wording the Spanish and Ukrainian rows need)')
    sm = Machine(); sm.dirs.add('/mnt/data')
    expect(sm.call(PSYMS['recent_setting'], count=100000) == 1 and SHELF_SET not in sm.fs, 'no file: the shelf is on (the default)')
    for content, on in ((b'0\n', 0), (b'0', 0), (b'1\n', 1), (b'x', 1), (b'', 1), (b'0x', 1)):
        sm.fs[SHELF_SET] = content
        expect(sm.call(PSYMS['recent_setting'], count=100000) == on, f'file {content!r}: the setting is {"on" if on else "off"}')
    sm.fs[SHELF_SET] = b'1\n'; sm.calls = []
    expect(sm.call(PSYMS['recent_toggle'], count=400000) == 0 and sm.fs.get(SHELF_SET) == b'0\n' and ('rename', SHELF_TMP, SHELF_SET) in sm.calls and ('fsync', SHELF_TMP) in sm.calls,
           'a toggle switches it off: saved atomically')
    expect(sm.call(PSYMS['recent_toggle'], count=400000) == 1 and sm.fs.get(SHELF_SET) == b'1\n', 'and on again')
    sm.fail.add(('write', SHELF_TMP))
    expect(sm.call(PSYMS['recent_toggle'], count=400000) == 0xffffffff and sm.fs.get(SHELF_SET) == b'1\n' and SHELF_TMP not in sm.fs, 'a failed save changes nothing and answers -1')
    # Regenerate Daily Mix (ACT_REGEN -> dailymix_regen via pod_row_exec): toast when Daily Mix is on, refused when off
    regen_i = next(i for i, r in enumerate(homeset.rows) if r.action == pod_pages.ACT_REGEN)
    sm = Machine()
    sm.call(PSYMS['pod_row_exec'], a0=pod_pages.HOMESET_PAGE_INDEX, a1=regen_i, count=3000000)
    expect(toasts(sm) == ['New mix when Home opens'], 'Regenerate Daily Mix (Daily Mix on) shows the toast')
    sm = Machine(); sm.fs[DAILY_SET] = b'0\n'
    sm.call(PSYMS['pod_row_exec'], a0=pod_pages.HOMESET_PAGE_INDEX, a1=regen_i, count=3000000)
    expect(toasts(sm) == [], 'Regenerate Daily Mix while Daily Mix is off: refused, no toast')

    # ------------------------------------------------------------------ every failure falls back cleanly
    for ev in (EVT_DESTROY, EVT_BG, EVT_FG):
        m = ST(ents(3), start=False); m.on_fail = frozenset({ev}); calls = m.start()
        errs = (['a timer'] if m.timers else []) + (['shown'] if m.shelf_up() else [])
        m.first(); m.tick()
        for (w, e), (fn, c) in list(m.bound.items()):
            if w == m.root and fn in (PSYMS['rc_on_destroy'], PSYMS['rc_on_background'], PSYMS['rc_on_foreground']):
                m.call(fn, a0=c, a1=0, count=8000000)
                bad = [x for x in m.calls if x[0] in ('bitmap_create_ex', 'loadLocalClassList', 'timer_add')]
                if bad: errs.append(f'the handler at {fn:#x} did {bad}')
        expect(not errs, f'a widget_on of event {ev:#x} refused: no timer, no shelf, and the handlers left registered do nothing ({errs})')
    m = ST(ents(3), start=False); m.timer_fail = True; m.start()
    expect(not m.shelf_up() and not m.bitmaps, 'no timer: no shelf')
    m.first()
    expect(not m.shelf_up() and not m.bitmaps, 'and a stale one-shot does nothing')
    # no memory for the bitmaps: recent_home still exposes the albums, and recent_home_open still opens them
    m = covered(ST(ents(3), start=False)); library(m); m.bitmap_ok = False; m.start(); m.decode_all()
    expect(m.shelf_up() and len(m.home_albums()) == 3 and m.pic(0) == 0 and not m.bitmaps, 'no bitmap: names alone, no pixel buffer')
    m.open_tile(1)
    expect(m.opened() == [(O['CLASS_ALBUMS'], row_of[1])], 'and recent_home_open still opens the album')
    # a cover that does not decode
    m = covered(ST(ents(1), start=False)); m.load_image = 1; m.images.pop('p_default'); m.start(); m.decode_all()
    expect(m.centre(next(iter(m.bitmaps))) == GREY, 'a cover that does not decode and no placeholder: flat grey, still a tile')

    # ------------------------------------------------------------------ patch/lvhome.c starts recent_start on Home open
    HOME_WIN = 0x23000000
    class HomeBM(minibar.BM):
        def _hook(self, u, address, size, _):
            if self.handlers.get(address) == 'lvh_ok':
                u.reg_write(UC_MIPS_REG_V0, 0); u.reg_write(UC_MIPS_REG_PC, u.reg_read(UC_MIPS_REG_RA))
                return
            return super()._hook(u, address, size, _)

    def home_machine(entries=True):
        m = HomeBM()
        for n in ('app_gesture', 'home_sview', 'home_sindicator'): m.widget(n)
        m.windows['m1plus_lvgl'] = m.window
        m.handlers[PSYMS['lvh_home']] = 'lvh_ok'
        if entries: m.fs[RECENT] = pod_recent.dump(ents(3))
        return m
    m = home_machine()
    m.call(PSYMS['m1plus_home_init'], a0=HOME_WIN, a1=0x55, count=3000000)
    m.top_main = HOME_WIN; m.timers = []
    m.call(PSYMS['hm_open'], count=6000000)
    open_calls = list(m.calls)
    expect((PSYMS['rc_first'], O['RC_FIRST_MS']) in m.timers and (PSYMS['mb_first'], O['MB_FIRST_MS']) in m.timers
           and ('widget_on', m.window, EVT_DESTROY, PSYMS['rc_on_destroy'], m.window) in open_calls and len(recent_home_model(m)[1]) == 3,
           'Home open starts the shelf after the bar: its one-shot is armed and recent_home exposes the 3 albums')
    expect(not [c for c in open_calls if c[0] in ('bitmap_create_ex', 'widget_load_image', 'loadLocalClassList')], 'and nothing is decoded or loaded at open')
    m = home_machine(False)
    m.call(PSYMS['m1plus_home_init'], a0=HOME_WIN, a1=0x55, count=3000000); m.top_main = HOME_WIN; m.timers = []; m.call(PSYMS['hm_open'], count=6000000)
    expect(recent_home_model(m)[1] == [] and (PSYMS['rc_first'], O['RC_FIRST_MS']) in m.timers, 'nothing recorded yet: the page is set up, recent_home has no albums')

    # Both Home timers share the real shelf and its pending history.
    m = home_machine(False); m.watch[PSYMS['recent_refresh']] = 'recent_refresh'
    m.call(PSYMS['m1plus_home_init'], a0=HOME_WIN, a1=0x55, count=3000000)
    m.top_main = HOME_WIN; m.call(PSYMS['hm_open'], count=6000000); m.screen(False)
    m.track(album='Dark A'); m.call(PSYMS['mb_first'], count=40000000)
    m.track(album='Dark B', path='/mnt/mmc/b/1.flac'); m.call(PSYMS['mb_tick'], count=40000000)
    m.call(PSYMS['rc_first'], count=40000000)
    expect([e[0] for e in pod_recent.parse(m.fs[RECENT])] == [pod_recent.identity('Dark B'), pod_recent.identity('Dark A')], 'both Home timers retain dark album transitions')
    expect(recent_home_model(m)[1] == [], 'the shelf remains unchanged while dark')
    m.screen(True); m.calls = []; m.call(PSYMS['mb_tick'], count=40000000)
    wake_names = m.names()
    expect([a for a, _ in recent_home_model(m)[1]] == ['Dark B', 'Dark A'] and 'recent_refresh' in wake_names, 'minibar wake refreshes recent_home with both dark transitions in order')
    m.calls = []; m.call(PSYMS['mb_tick'], count=40000000)
    expect('recent_refresh' not in m.names(), 'a second lit tick does not refresh the shelf again')

    # ------------------------------------------------------------------ recording from the places that see the playing track
    m = minibar.BM(); m.watch[PSYMS['recent_refresh']] = 'recent_refresh'; m.screen(False)
    m.track(album='Dark A'); m.start(); m.first()
    m.track(album='Dark B', path='/mnt/mmc/b/1.flac'); m.tick()
    expect(('timer_modify', 0x777, 1000) in m.calls, 'dark minibar tick slows its timer')
    m.tick(); expect(not any(c[0] == 'timer_modify' for c in m.calls), 'unchanged dark minibar interval is not modified again')
    expect([e[0] for e in pod_recent.parse(m.fs.get(RECENT, b''))] == [pod_recent.identity('Dark B'), pod_recent.identity('Dark A')], 'minibar records both dark album transitions')
    expect(not any(c[0].startswith('widget_') or c[0] == 'recent_refresh' for c in m.calls), 'dark minibar tick does no visual work')
    m.screen(True); m.tick()
    expect(('timer_modify', 0x777, 500) in m.calls, 'lit minibar tick restores its timer')
    expect('recent_refresh' in m.names(), 'first lit minibar tick refreshes the shelf')
    m.screen(False); m.timer_modify_fail = True; m.tick(); m.tick()
    expect(('timer_modify', 0x777, 1000) in m.calls, 'failed minibar retime is retried')
    m.timer_modify_fail = False; m.tick(); m.tick()
    expect(not any(c[0] == 'timer_modify' for c in m.calls), 'successful minibar retry is remembered')
    m.start(); m.first(); m.tick()
    expect(('timer_modify', 0x777, 1000) in m.calls, 'a replacement minibar retimes its fresh timer')
    m.call(PSYMS['mb_on_destroy'], a0=minibar.WIN); m.screen(False); m.tick()
    expect(not m.calls, 'a stray dark minibar tick after destroy does nothing')

    m = covered(ST(ents(3), start=False)); m.screen(False); m.start(); m.first()
    expect(m.timers[-1:] == [(PSYMS['rc_dark'], 1000)] and 'widget_load_image' not in m.names(), 'dark shelf uses a one-second wake check and does not decode')
    r = m.call(PSYMS['rc_dark'], count=40000000)
    expect(r == 0 and m.timers[-1:] == [(PSYMS['rc_dark'], 1000)] and 'widget_load_image' not in m.names(), 'each dark shelf check rearms once at one second')
    m.screen(True); m.call(PSYMS['rc_dark'], count=40000000)
    expect('widget_load_image' in m.names(), 'the first lit shelf check resumes decoding')
    ended = False
    for _ in range(10):
        if m.tick() != O['RET_REPEAT']:
            ended = True; break
    expect(ended and not any(c[0] == 'timer_add' for c in m.calls), 'the resumed shelf loader terminates when covers are complete')
    m.fire(EVT_DESTROY); m.screen(False); m.call(PSYMS['rc_dark'], count=40000000)
    expect(not m.calls, 'a stray dark shelf check after destroy does nothing')
    m = covered(ST(ents(3), start=False)); m.start(); m.first(); m.screen(False)
    r = m.tick()
    expect(r == 0 and [c for c in m.calls if c[0] == 'timer_add'] == [('timer_add', PSYMS['rc_dark'], 1000)] and 'widget_load_image' not in m.names(),
           'a lit repeating loader entering darkness retires and arms exactly one slow check')

    m = minibar.BM(); m.watch[PSYMS['recent_refresh']] = 'recent_refresh'
    m.status = 2; m.track(title='Blue in Green', artist='Miles Davis', album='Kind of Blue'); m.cover('Miles Davis', 'Kind of Blue')
    m.start(); m.first()
    expect(pod_recent.parse(m.fs.get(RECENT, b'')) == [entry('Miles Davis', 'Kind of Blue', '/mnt/mmc/a/1.flac')] and 'recent_refresh' in m.names(),
           'the mini bar\'s first work records the playing album, and tells the shelf')
    m.calls = []; m.tick()
    expect(not [c for c in m.calls if c[0] in ('open', 'write', 'rename', 'read', 'fsync')] and 'recent_refresh' not in m.names(), 'the next tick on the same album: no file call, no refresh')
    m.track(title='So What', artist='Miles Davis', album='Kind of Blue', path='/mnt/mmc/a/2.flac', name='2.flac'); m.calls = []; m.tick()
    expect(not [c for c in m.calls if c[0] in ('open', 'write', 'rename')] and 'recent_refresh' not in m.names(), 'another track of the same album: still nothing')
    m.track(title='Roygbiv', artist='Boards of Canada', album='Music Has the Right to Children', path='/mnt/mmc/b/1.flac', name='1.flac'); m.calls = []; m.tick()
    got = pod_recent.parse(m.fs[RECENT])
    expect([e[0] for e in got] == [pod_recent.identity('Music Has the Right to Children'), pod_recent.identity('Kind of Blue')] and m.names().count('recent_refresh') == 1,
           'another album: it goes in front, one write, the shelf is told once')
    m.track(title='x', artist='Y', album='', path='/mnt/mmc/c/x.flac', name='x.flac'); m.calls = []; m.tick()
    expect(len(pod_recent.parse(m.fs[RECENT])) == 2 and not [c for c in m.calls if c[0] in ('open', 'write', 'rename')] and 'recent_refresh' not in m.names(), 'an untagged album is not recorded')
    m.play_pos = -1; m.calls = []; m.tick()
    expect(not [c for c in m.calls if c[0] in ('open', 'write', 'rename')] and 'recent_refresh' not in m.names(), 'nothing playing: nothing recorded')
    m = minibar.BM(); m.status = 2; m.track(album='Kind of Blue', artist='Miles Davis'); m.start(); m.first()
    expect(RECENT in m.fs, 'a menu without a shelf (no shelf widgets) records all the same')

    # ------------------------------------------------------------------ the album's identity: the stock list's (getAllAlbum groups by album title alone, NOCASE)
    m = plain_machine()
    comp = [m.record(album='Now That\'s What I Call Music', artist=f'Artist {i}', path=f'/mnt/mmc/comp/{i}.flac', title=f'Song {i}', name=f'{i}.flac') for i in range(5)]
    n_ = []
    for t in comp: n_.append(m.call(PSYMS['recent_note'], a0=t, count=3000000)); n_.append(len([c for c in m.calls if c[0] == 'rename']))
    got = pod_recent.parse(m.fs[RECENT])
    expect(len(got) == 1 and n_ == [1, 1, 0, 0, 0, 0, 0, 0, 0, 0], f'a compilation: 5 tracks with 5 different artists are one shelf entry and ONE file write ({n_})')
    expect(got[0][0] == pod_recent.identity('Now That\'s What I Call Music') and got[0][4] == 'Artist 0', 'its identity is the title\'s, the first track gave the artist')
    m.calls = []
    t = m.record(album='NOW THAT\'S WHAT I CALL MUSIC', artist='Someone', path='/other/1.flac', title='x', name='1.flac')
    expect(m.call(PSYMS['recent_note'], a0=t, count=3000000) == 0 and quiet(m), 'the same title in another case is the same album (SQLite NOCASE, as the stock list groups it): nothing happens')
    other = m.record(album='Greatest Hits', artist='A', path='/a/gh/1.flac', title='x', name='1.flac'); same = m.record(album='Greatest Hits', artist='B', path='/b/gh/1.flac', title='x', name='1.flac')
    m.call(PSYMS['recent_note'], a0=other, count=3000000)
    expect(m.call(PSYMS['recent_note'], a0=same, count=3000000) == 0 and len(pod_recent.parse(m.fs[RECENT])) == 2,
           'two albums of one title in different folders: the stock list has ONE row for both (group by album), so the shelf has one entry too')
    m.call(PSYMS['recent_note'], a0=m.record(album='Greatest Hits 2', artist='A', path='/a/gh2/1.flac', title='x', name='1.flac'), count=3000000)
    expect(len(pod_recent.parse(m.fs[RECENT])) == 3, 'a different title is another album')
    # the old file format is not read
    m = plain_machine(); m.fs[RECENT] = b'M1R1\n' + b'0000abcd\tAlbum\tArtist\t/a\n'
    m.call(PSYMS['recent_note'], a0=m.record(album='X', artist='Y', path='/p', title='t', name='n'), count=3000000)
    expect(len(pod_recent.parse(m.fs[RECENT])) == 1, 'an M1R1 file reads as empty: the list starts again')

    # ------------------------------------------------------------------ the cover key from the stock album row: when the album list is loaded
    def row_machine(n=3, setting=None):
        """Three recorded albums whose tracks' artists are not the album rows' artists; the covers are the rows' cache files."""
        m = ST(ents(n), start=False)
        m.clock = 1000
        for i in range(n): m.cover('Various Artists', ALBUMS[i][1], rgb=((200, 40, 40), (40, 200, 90), (40, 90, 220))[i])
        library(m, rows=[(ALBUMS[i][1], 'Various Artists', f'/mnt/mmc/v/{i}/1.flac') for i in range(n)])
        return m
    def loads(m): return len([c for c in m.calls if c[0] == 'loadLocalClassList'])
    m = row_machine(); calls = m.start()
    expect(loads(m) == 0 and not [c for c in calls if c[0] == 'loadLocalClassList'], 'start loads no album list')
    m.first(); a = list(m.calls)
    expect(not [c for c in a if c[0] == 'loadLocalClassList'], 'nor does the first one-shot')
    # the tracks' own keys have no cache file: the placeholder; the tick order and the files
    m.decode_all()
    expect(len(m.bitmaps) == 1 and not [u_ for u_ in m.loads if u_.startswith('file://')], 'unresolved albums have no cover under the tracks\' keys: the placeholder (one bitmap, shared), no list load for them yet')
    m.clock = 1000 + O['RC_RESOLVE_MS'] - 1; m.calls = []; m.fire(EVT_FG)
    expect(loads(m) == 0 and not [c for c in m.calls if c[0] == 'loadLocalClassList'], 'to-foreground before RC_RESOLVE_MS after the menu opened (the boot window): no album list')
    m.clock = 1000 + O['RC_RESOLVE_MS']; m.calls = []; m.fire(EVT_FG)
    names = m.names()
    expect(names.count('loadLocalClassList') == 1 and names.count('deque_destroy') == 1, f'later, ONE album list load, released at once ({names.count("loadLocalClassList")})')
    got = pod_recent.parse(m.fs[RECENT])
    expect([e[1] for e in got] == [album_key('Various Artists', ALBUMS[0][1])] + [e[1] for e in ents(3)[1:]] and [e[2] for e in got] == [1, 0, 0] and got[0][4] == 'Various Artists',
           f'one entry (the first) took the album row\'s cover key and artist, and the file was written once ({[(hex(e[1]), e[2]) for e in got]})')
    expect(m.names().count('rename') == 1, 'one write')
    m.timers = []; m.calls = []
    m.tick()
    expect(('widget_load_image', 'file://' + art_file(album_key('Various Artists', ALBUMS[0][1]))) in m.calls, 'the tile is made again from the row\'s cache file')
    for _ in range(2):
        m.clock += 10; m.calls = []; m.fire(EVT_FG)
    got = pod_recent.parse(m.fs[RECENT])
    expect([e[2] for e in got] == [1, 1, 1], 'one more album per to-foreground: all three resolved after three')
    m.clock += 10; m.calls = []; m.fire(EVT_FG)
    expect('loadLocalClassList' not in m.names(), 'a fully resolved list never loads the album list again')
    # recent_rekey (the Home cover build's album list, patch/homecover.c): a key resolved under an earlier row rule (res 1, another artist) names a file
    # the build never makes; the list's row gives every entry its key again, the file is written once, the tile tries the row's file
    stale = [(e[0], album_key('Old Row', ALBUMS[i][1]), 1) + e[3:] for i, e in enumerate(ents(3))]
    m = row_machine(); m.fs[RECENT] = pod_recent.dump(stale); m.start(); m.first(); m.decode_all()
    expect(not [u_ for u_ in m.loads if u_.startswith('file://')], 'a stale resolved key finds no cache file: the placeholder')
    rows = m.new_deque(m.showlist); m.calls = []
    m.call(PSYMS['recent_rekey'], a0=rows, a1=0, count=40000000)
    got = pod_recent.parse(m.fs[RECENT])
    expect([e[1] for e in got] == [album_key('Various Artists', ALBUMS[i][1]) for i in range(3)] and all(e[2] == 1 and e[4] == 'Various Artists' for e in got)
           and m.names().count('rename') == 1, f'recent_rekey: every entry takes its row\'s key and artist, one write ({[hex(e[1]) for e in got]})')
    m.loads = []; m.decode_all()
    expect(all('file://' + art_file(album_key('Various Artists', ALBUMS[i][1])) in m.loads for i in range(3)), f'the tiles are made again from the rows\' cache files ({m.loads})')
    m.calls = []; m.call(PSYMS['recent_rekey'], a0=rows, a1=0, count=40000000)
    expect('rename' not in m.names(), 'keys that already match: nothing written')
    m.call(PSYMS['recent_rekey'], a0=0, a1=0, count=400000)
    # an album the library does not list: asked once, not again
    m = row_machine(); library(m, rows=[('Other', 'Y', '/o/1.flac')]); m.start(); m.clock = 1000 + O['RC_RESOLVE_MS']
    ls = []
    for _ in range(6):
        m.calls = []; m.fire(EVT_FG); ls.append(m.names().count('loadLocalClassList'))
    expect(ls == [1, 1, 1, 0, 0, 0] and all(e[2] == 0 for e in pod_recent.parse(m.fs[RECENT])), f'albums the library lacks are asked once each (3 loads, then none) and stay unresolved ({ls})')
    # the open: the resolved cover key is the first match, a track key still works for an unresolved entry
    m = row_machine(); m.start(); m.clock = 1000 + O['RC_RESOLVE_MS']; m.fire(EVT_FG); m.decode_all(); m.calls = []
    m.open_tile(0)
    expect(m.opened() == [(O['CLASS_ALBUMS'], 0)], f'recent_home_open opens the row the resolved key names ({m.opened()})')
    # a track key with a cache file (the track's artist is the row's): used while unresolved
    m = ST(ents(1), start=False); m.cover(*ALBUMS[0][:2], rgb=(9, 99, 199)); m.start(); m.decode_all()
    expect('file://' + art_file(album_key(*ALBUMS[0][:2])) in m.loads, f'an unresolved entry falls back to the track key\'s cache file ({m.loads})')
    # recent_note records the album and runs no stock query (the page under Now Playing may own *pdeq_showlist)
    m = plain_machine()
    t = m.record(album='Kind of Blue', artist='Miles Davis', path='/mnt/mmc/a/1.flac', title='Blue in Green', name='1.flac')
    m.call(PSYMS['recent_note'], a0=t, count=3000000); seen = list(m.names())
    got = pod_recent.parse(m.fs[RECENT])
    expect(len(got) == 1 and got[0][2] == 0 and got[0][1] == album_key('Miles Davis', 'Kind of Blue') and got[0][4] == 'Miles Davis',
           'recent_note records the album under the track\'s own key, unresolved')
    t2 = m.record(album='Kind of Blue', artist='Somebody Else', path='/mnt/mmc/a/2.flac', title='So What', name='2.flac')
    m.call(PSYMS['recent_note'], a0=t2, count=3000000); seen += m.names()
    expect(len(pod_recent.parse(m.fs[RECENT])) == 1, 'another track of the album (another artist): no new entry')
    t3 = m.record(album='Homogenic', artist='Björk', path='/mnt/mmc/b/1.flac', title='Hunter', name='1.flac')
    m.call(PSYMS['recent_note'], a0=t3, count=3000000); seen += m.names()
    expect(len(pod_recent.parse(m.fs[RECENT])) == 2 and not {'loadLocalClassList', 'loadAlbumList', 'getAllAlbum'} & set(seen),
           'a new front album is recorded, and recent_note loads no stock list')
    # the cost: the payload's own instructions of a to-foreground that resolves one entry against a library of n albums (the stock query itself is not emulated)
    cost = {}
    for n in (100, 1000, 4000):
        m = ST([entry('A', 'Last One')], start=False); m.clock = 1000
        if PERF: m.count()
        library(m, rows=[(f'Album {i}', 'V', f'/m/{i}.flac') for i in range(n - 1)] + [('Last One', 'V', '/m/z.flac')])
        m.start(); m.clock = 1000 + O['RC_RESOLVE_MS']; m.fire(EVT_FG)
        if PERF: cost[n] = m.icount
        expect(n != 4000 or pod_recent.parse(m.fs[RECENT])[0][1] == album_key('V', 'Last One'), 'the last row of 4000 albums resolves')
    if PERF:
        print(f'  a to-foreground resolving a cover key, payload instructions for the worst case (the last row): {cost} (+ the stock getAllAlbum query and the deque copy, not emulated)')
        expect(cost[4000] < 20000000 and cost[1000] < cost[4000], f'the payload\'s part of an album-list load is {cost[4000]} instructions for 4000 albums')


SECTIONS = [file_and_layout_tests, grid_and_tap_tests, refresh_and_fallback_tests]   # tools/check.py runs each as its own task
