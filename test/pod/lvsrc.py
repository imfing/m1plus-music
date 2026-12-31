"""A server's lists on the pages drawn by LVGL (patch/lvsrc.c and the pages' source branches, docs/modules/lvgl-lists.md "A server's lists") over a scripted lib_src_t: its members are traps.
Sections: songs, dsd, pages (everything, or `lvsrc/<section>`)."""
import os, struct
from PIL import Image
from harness import *   # noqa: F401,F403  (test/patch.py initialises the harness before loading a module)

L = sibling('lvgl')
LS = sibling('libsrc')
MEMBERS = ('list', 'rec_id', 'play', 'cover', 'seconds', 'row', 'act', 'gen', 'complete', 'playing', 'queue_row', None, 'count', 'state', 'gen_rows')
READY, LOADING, FAILED, OFFLINE = range(4)
SONGS, ALBUMS, ARTISTS, PLAYLISTS = 2, 0, 1, 3
DONE = 3


class Src(L.LVG):
    def __init__(self, n=8, have=None, state=READY):
        super().__init__(0)
        self.n, self.st, self.g, self.gr, self.reads, self.plays, self.acts = n, state, 1, 1, [], [], []
        self.sec = 100
        self.have = set(range(40)) if have is None else set(have)
        self.absent = set()
        self.cover_requests = []
        self.dl, self.answer = {}, 0
        for i in range(40):
            p = self.cover_path(i)
            self.present.add(p); self.files[p] = 4096
            self.images['file://' + p] = (L.ART, L.ART, L.art(i))
        self.src = self.alloc(72); self.u.mem_write(self.src, bytes(72))
        self.setword(self.src, self.cstr('fake')); self.setword(self.src + 48, 8)   # (LS_CAP_DOWNLOAD)
        for k, name in enumerate(MEMBERS):
            if not name: continue
            a = self.alloc(8); self.u.mem_write(a, struct.pack('<2I', 0x03e00008, 0)); self.handlers[a] = 'fk_' + name; self.setword(self.src + 4 * (k + 1), a)   # (jr ra: what is translated)
        self.handlers[PSYMS['sbs_track']] = 'fk_track'
        self.recs = {}
        for i in range(8):
            with Image.open(os.path.join(WORK, 'rootfs/release/assets/default/raw/images/xx', f'wf_spin{i}.png')) as im:
                self.images[f'wf_spin{i}'] = (*im.size, im.convert('RGBA').tobytes())

    def cover_path(self, i): return f"{sibling('sbapi').COVERS}/{i + 1:08x}-168.jpg"

    def rec(self, i, kind=8):
        if (i, kind) not in self.recs:
            r = self.record(title=f'Song {i}', artist=f'Artist {i}', album=f'Album {i}', path=f'nd://t{i}', rid=0)
            self.setword(r + O['REC_ID'], -3 - i); self.setword(r + O['REC_TYPE'], kind)
            self.recs[i, kind] = r
        return self.recs[i, kind]

    def index(self, r): return (-struct.unpack('<i', struct.pack('<I', self.word(r + O['REC_ID'])))[0]) - 3

    def _hook(self, u, address, size, _):
        name = self.handlers.get(address, '')
        if not name.startswith('fk_'): return super()._hook(u, address, size, _)
        a = [u.reg_read(r) for r in (UC_MIPS_REG_A0, UC_MIPS_REG_A1, UC_MIPS_REG_A2, UC_MIPS_REG_A3)]
        ret = 0
        if name == 'fk_list':
            self.reads.append(a[1])
            if self.n and self.st == READY:
                rows = [self.rec(i, 8 if a[1] == SONGS else 4) for i in range(self.n)]
                if self.__dict__.get('fresh_rows'):
                    rows = [self.u.mem_write(c, bytes(self.u.mem_read(r, O['REC_SIZE']))) or c for r in rows for c in (self.alloc(O['REC_SIZE']),)]
                ret = self.new_deque(rows)
        elif name == 'fk_rec_id': ret = self.cstr(f't{self.index(a[1])}')
        elif name == 'fk_play':
            self.plays.append((len(self.deques[a[1]]), a[2], a[3])); ret = self.answer
        elif name == 'fk_cover':
            i = self.index(a[1])
            self.cover_requests.append(i)
            if i in self.have: self.u.mem_write(a[3], self.cover_path(i).encode() + b'\0'); ret = 1
            elif i in self.absent: ret = -1
        elif name == 'fk_seconds': ret = self.sec
        elif name == 'fk_row': self.u.mem_write(a[2], struct.pack('<5i', self.dl.get(self.index(a[1]), 0), 0, 0, 0, self.st == OFFLINE))
        elif name == 'fk_act': self.acts.append(a[2])
        elif name == 'fk_gen': ret = self.g
        elif name == 'fk_gen_rows': ret = self.gr
        elif name == 'fk_complete': ret = 1
        elif name == 'fk_state': ret = self.st
        elif name == 'fk_track':
            self.u.mem_write(a[1], bytes(struct.calcsize(sibling('sbapi').TRACK))); ret = 1
        u.reg_write(UC_MIPS_REG_V0, ret & 0xffffffff)
        u.reg_write(UC_MIPS_REG_PC, u.reg_read(UC_MIPS_REG_RA))

    def songs_page(self):
        r = self.show('songs_open_src', self.src, SONGS, self.cstr('Songs'))
        assert r == 0 and self.opened_windows(self.opening) == ['m1plus_lvgl'], (r, self.opened_windows(self.opening))
        return self

    def at(self, i):
        """The middle of the row whose cover is album i's, None with none shown."""
        ys = [y for y in range(50, 450) if self.px(36, y) == L.colour(i)]
        return (ys[0] + ys[-1]) // 2 if ys else None

    def press(self, i):
        seen = self.tap_at(150, self.at(i)); self.settle(); self.tick(3); return seen

    def later(self, ticks=60): self.tick(ticks); self.settle()

    def middle(self): return self.frame()[L.W * 4 * 130:L.W * 4 * 300]


def songs(ctx):
    """A server's songs: loading, the rows, covers by poll, a re-read in place, marks, a tap, the texts of an empty list."""
    expect = ctx.expect
    m = Src(state=LOADING).songs_page()
    seen = set()
    for _ in range(8): m.tick(8); seen.add(m.middle())
    expect(len(seen) > 2, f'a list on its way shows a turning spinner ({len(seen)} pictures)')
    m.st = READY; m.gr += 1; m.g += 1; m.later()
    ys = [m.at(i) for i in range(4)]
    expect(all(ys) and ys == sorted(ys), f'then the rows, each with the source\'s cover ({ys})')
    m = Src(have=()).songs_page()
    expect(m.at(0) is None, 'a cover asked for is not there yet')
    m.have.add(0); m.later()
    expect(m.at(0), 'and comes by the poll')
    m = Src(n=2, have=()).songs_page(); LS.last_poll(m)
    m.have.update(range(2)); m.later(120)
    m.n = 3; m.g += 1; m.gr += 1; m.later()
    m.have.add(2); m.later(120)
    expect(m.at(2), 'a later batch gets its own poll budget after the last batch finished')
    m = Src(n=20).songs_page(); m.point('down', 150, 330); m.tick()
    for y in range(310, 60, -20): m.point('move', 150, y); m.tick(2)
    m.tick(10); m.point('up', 150, 70); m.settle()
    before, reads = m.frame(), len(m.reads)
    m.dl[3] = DONE; m.g += 1; m.later()
    expect(m.frame() != before and len(m.reads) == reads, 'gen alone repaints (the badge) without reading the list')
    shown = [i for i in range(20) if m.at(i)]
    m.n = 21; m.gr += 1; m.g += 1; m.later()
    after = [i for i in range(21) if m.at(i)]
    expect(len(m.reads) == reads + 1 and 0 not in after and shown[1] in after, f'rows that moved are read again, the place kept ({shown}, {after})')
    m = Src().songs_page()
    m.swipe(80, 230, 8, y=m.at(2)); m.tick(10)
    expect(not m.plays, 'a horizontal drag on a server song does not play it')
    m.press(2)
    expect(len(m.plays) == 1 and m.plays[0][:2] == (8, 2), f'a tap plays through the source ({m.plays})')
    texts = []
    for st in (READY, FAILED, OFFLINE):
        m = Src(n=0, state=st).songs_page(); m.later(); texts.append(m.middle())
    expect(len(set(texts)) == 3, 'empty, failed and offline each have their text')


def dsd(ctx):
    """A DSD file that is not on the card: "Download to Play?"."""
    expect = ctx.expect
    m = Src(); m.songs_page(); m.answer, m.confirm_yes = -2, True
    m.u.mem_map(L.WIN, 0x1000)   # (the confirm dialog sizes its scrim by the window)
    seen = m.press(1); m.later(20)
    asked = [c for c in seen + m.calls if c[0] == 'confirm']
    expect(m.plays and m.acts == [1], f'the confirm\'s Download queues it ({m.acts}, {len(asked)})')


def pages(ctx):
    """The album page, a playlist and the other lists of a source are drawn by LVGL."""
    expect = ctx.expect
    m = Src(); row = m.rec(1, 4)
    r = m.show('album_open_src', m.src, O['CLASS_ALBUMS'], row)
    expect(r == 0 and m.opened_windows(m.opening) == ['m1plus_lvgl'] and SONGS in m.reads, f'an album of the source ({r}, {m.opened_windows(m.opening)})')
    m.swipe(80, 230, 8, y=372); m.later(10)
    expect(not m.plays, 'a horizontal drag on a server album track does not play it')
    m.tap_at(150, 372); m.later(10)
    expect(len(m.plays) == 1 and m.plays[0][0] == 8, f'a track plays through the source ({m.plays})')
    bars = {}
    for caps in (8, 0):   # "..." only holds Download Album
        m = Src(); m.setword(m.src + 48, caps)
        m.show('album_open_src', m.src, O['CLASS_ALBUMS'], m.rec(1, 4)); m.later(20)
        x = O['NAV_VIEW_X'] + 23
        f = m.frame(); px = lambda x, y: f[(y * 320 + x) * 4:][:4]
        bars[caps] = any(px(x + dx, y) != px(x - 60, y) for dx in range(-8, 9) for y in range(16, 36))
    expect(bars == {8: True, 0: False}, f'a source without downloads has no "..." on its album page ({bars})')
    m = Src(have=()); m.watch[PSYMS['cc_build_open']] = 'cc_build_open'
    m.show('album_open_src', m.src, O['CLASS_ALBUMS'], m.rec(1, 4))
    expect(not any(c[0] == 'cc_build_open' for c in m.opening), 'a pending server cover skips the local cover worker')
    m.later(); blank = m.middle(); m.have.add(1); m.later()
    loaded = m.middle(); m.tick(8)
    expect(blank != loaded == m.middle(), 'the deferred album cover replaces the spinner')
    m = Src(); name = m.cstr('Road')
    m.calls = []
    r = m.call(PSYMS['songs_open_src_in'], a0=m.src, a1=PLAYLISTS, a2=m.rec(1, 4), a3=name, count=900000000)
    expect(r == 0 and m.opened_windows(m.calls) == ['m1plus_lvgl'] and PLAYLISTS in m.reads, f'a playlist of the source ({r})')
    m.settle(); m.tick(60)
    foot_p = L.model(m, 21)
    expect(foot_p and m.read_cstr(foot_p) == '8 tracks, 13 minutes',
           f'source playlist footer shows total duration ({m.read_cstr(foot_p) if foot_p else None!r})')
    # Pull-down in-playlist search works on a source playlist too
    m.point('down', 160, 120); m.tick(2)
    for y_ in (170, 220, 280, 340):
        m.point('move', 160, y_); m.tick(2)
    m.point('up', 160, 340); m.settle(); m.tick(10)
    expect(L.model(m, 66) != 0 and L.model(m, 0) == 8, 'pull-down opens in-playlist search on a source playlist')
    m.call(PSYMS['lvkb_set_text'], a0=m.cstr('Song 5'), count=L.BIG)
    m.call(PSYMS['lsg_act'], a0=160, a1=0, count=L.BIG); m.settle(); m.tick(10)
    expect(L.model(m, 0) == 1, f'source playlist filter narrows to Song 5 ({L.model(m, 0)})')
    m.tap_at(25, 25); m.settle(); m.tick(10)
    expect(L.model(m, 66) == 0, 'Back leaves source playlist search')
    m.tap_at(O['NAV_VIEW_X'] + 23, 25); m.settle()
    expect(L.menu(m) == ['Sort', 'Download Playlist'], f'a source playlist "..." card offers Sort and Download Playlist ({L.menu(m)})')
    L.pick(m, 'Sort'); m.settle()
    expect(L.menu(m) == ['Playlist Order', 'Title', 'Artist', 'Album', 'Release Date'],
           f'source playlist Sort card lists the 5 sort options ({L.menu(m)})')
    L.pick(m, 'Playlist Order'); m.settle()  # reverse order -> Song 7 first
    buf = m.alloc(44); m.call(L.model(m, 18), a0=0, a1=buf, count=L.BIG)
    expect(m.read_cstr(m.word(buf)) == 'Song 7', f'source playlist Playlist Order reversed ({m.read_cstr(m.word(buf))!r})')
    m.tap_at(O['NAV_VIEW_X'] + 23, 25); m.settle()
    m.acts.clear(); L.pick(m, 'Download Playlist'); m.settle()
    expect(m.acts == [6], f'Download Playlist calls LS_ACT_DOWNLOAD_ALL ({m.acts})')
    m = Src(); m.sec = 0; name = m.cstr('Road')
    r = m.call(PSYMS['songs_open_src_in'], a0=m.src, a1=PLAYLISTS, a2=m.rec(1, 4), a3=name, count=900000000)
    m.settle(); m.tick(60)
    foot_p = L.model(m, 21)
    expect(r == 0 and foot_p and m.read_cstr(foot_p) == '8 songs',
           f'source playlist with 0-second tracks hides duration ({m.read_cstr(foot_p) if foot_p else None!r})')
    m = Src(n=0); name = m.cstr('Empty')
    r = m.call(PSYMS['songs_open_src_in'], a0=m.src, a1=PLAYLISTS, a2=m.rec(1, 4), a3=name, count=900000000)
    m.settle(); m.tick(60)
    m.tap_at(O['NAV_VIEW_X'] + 23, 25); m.settle()
    expect(r == 0 and not L.menu(m), f'an empty source playlist opens no Download Playlist card ({L.menu(m)})')
    for fn, args, which in (('albums_open_src', (0,), ALBUMS), ('artists_open_src', (), ARTISTS), ('playlists_open_src', (), PLAYLISTS)):
        m = Src(); r = m.show(fn, m.src, *args)
        expect(r == 0 and m.opened_windows(m.opening) == ['m1plus_lvgl'] and which in m.reads, f'{fn} is the LVGL page ({r}, {m.opened_windows(m.opening)}, {m.reads})')
    m = Src(); r = m.show('albums_open_src', m.src, m.rec(1, 4))
    expect(r == 0 and m.opened_windows(m.opening) == ['m1plus_lvgl'] and ALBUMS in m.reads and m.at(0), f"an artist's albums at the source ({r}, {m.reads})")
    for fn in ('artists_open_src', 'album_open_src', 'playlists_open_src'):
        def pending():
            m = Src(n=2, have=())
            args = (O['CLASS_ALBUMS'], m.rec(1, 4)) if fn == 'album_open_src' else ()
            m.show(fn, m.src, *args); m.later()
            return m
        m = pending()
        seen = set()
        for _ in range(10): m.tick(8); seen.add(m.middle())
        expect(len(seen) > 2, f'{fn} pending covers show turning spinners')
        m.absent.update(range(m.n)); m.later()
        blank = m.middle(); m.cover_requests.clear(); m.later()
        expect(blank == m.middle() and blank not in seen, f'{fn} absent covers show just the placeholder')
        expect(not m.cover_requests, f'{fn} missing covers are no longer polled')
        m = pending()
        LS.last_poll(m); m.later(); m.cover_requests.clear(); m.later()
        expect(m.middle() == blank and not m.cover_requests, f'{fn} the last retry stops both the spinner and the poll')
        if fn == 'playlists_open_src':
            m = pending(); m.have.update(range(m.n)); m.later()
            mosaic = m.middle(); m.cover_requests.clear(); m.later()
            expect(mosaic != blank and mosaic == m.middle() and not m.cover_requests,
                   'the playlist mosaic replaces the spinner and ends the poll')
    m = Src(n=3, have=[1, 2])
    m.call(PSYMS['playlists_open_src'], a0=m.src, count=900000000)
    m.tick(110)
    partial = m.middle(); m.cover_requests.clear()
    draws = 0
    for _ in range(64):
        m.tick()
        draws += bool(m.areas)
    expect(0 in m.cover_requests and not draws, f'unchanged partial mosaics stay painted between retries ({draws} redraws)')
    m.have.add(0); m.later()
    m.cover_requests.clear(); m.later()
    expect(partial != m.middle() and not m.cover_requests, 'the last cover updates the mosaic and ends the poll')
    m = Src(n=3, have=[1, 2])
    assert m.call(PSYMS['songs_open_src_in'], a0=m.src, a1=PLAYLISTS, a2=m.rec(1, 4), a3=m.cstr('Road'), count=L.BIG) == 0
    m.later()
    m.watch[PSYMS['grid_mosaic']] = 'mosaic'
    m.cover_requests.clear()
    partial = m.middle()
    decodes = 0
    for _ in range(64):
        m.tick()
        decodes += m.names().count('mosaic')
    expect(0 in m.cover_requests and not decodes, f'playlist detail keeps the same partial picture ({decodes} decodes)')
    m.have.add(0); m.later()
    expect(m.middle() != partial, 'a new cover completes the playlist header mosaic')
    # Regression (P3): deferred cover arrival on a sorted server playlist keeps Playlist Order mosaic [0,1,2,3], not [7,6,5,4]
    m = Src(n=8, have=[1, 2, 3, 4, 5, 6, 7])
    m.fresh_rows = True
    assert m.call(PSYMS['songs_open_src_in'], a0=m.src, a1=PLAYLISTS, a2=m.rec(1, 4), a3=m.cstr('Road'), count=L.BIG) == 0
    m.later()
    m.tap_at(O['NAV_VIEW_X'] + 23, 25); m.settle()
    L.pick(m, 'Sort'); m.settle(); L.pick(m, 'Playlist Order'); m.settle()  # reversed: [7..0]
    m.have.add(0); m.later()
    quads = [m.px(x, 50 + O['PH_COVER_Y'] + y) for x, y in ((100, 60), (220, 60), (100, 140), (220, 140))]
    expect(quads == [L.colour(i) for i in range(4)],
           f'sorted server playlist deferred mosaic stays in Playlist Order [0,1,2,3] ({[hex(c) for c in quads]})')
    # Server playlist Album sort uses REC_DISC directly (multi-disc stays ordered) without touching local SQLite
    m = Src(n=4)
    m.fresh_rows = True
    for i, (t, d, tr) in enumerate((('D2T1', 2, 1), ('D1T2', 1, 2), ('D2T2', 2, 2), ('D1T1', 1, 1))):
        r = m.rec(i, 4)
        m.setword(r + O['REC_TITLE'], m.cstr(t)); m.setword(r + O['REC_ALBUM'], m.cstr('Epic'))
        m.setword(r + O['REC_ARTIST'], m.cstr('Band'))
        m.setword(r + O['REC_DISC'], d); m.setword(r + O['REC_TRACK'], tr)
    assert m.call(PSYMS['songs_open_src_in'], a0=m.src, a1=PLAYLISTS, a2=m.rec(1, 4), a3=m.cstr('Road'), count=L.BIG) == 0
    m.later(); m.queries = []
    m.tap_at(O['NAV_VIEW_X'] + 23, 25); m.settle()
    L.pick(m, 'Sort'); m.settle(); L.pick(m, 'Album'); m.settle()
    got, buf = [], m.alloc(44)
    for i in range(4):
        m.u.mem_write(buf, bytes(44)); m.call(L.model(m, 18), a0=i, a1=buf, count=L.BIG)
        got.append(m.read_cstr(m.word(buf)))
    expect(got == ['D1T1', 'D1T2', 'D2T1', 'D2T2'] and not any('cross join playlist' in q for q in m.queries),
           f'server playlist Album sort keeps REC_DISC order without local DB query ({got}, {m.queries})')


SECTIONS = [songs, dsd, pages]
