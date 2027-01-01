"""LVGL Find Cover & Lyrics and Find Artist Photo (patch/lvonlineart.c, patch/onlineart.c, docs/modules/onlineart.md),
on the real compiled payload under Unicorn with the worker thread run by the test.

Proved:
- Opening for a local track (Covers / Lyrics tabs, segmented control, status/loading, per-tab scroll preservation,
  onlineart_open_lyrics) and failure/retry states (guards, service busy, empty states, Try Again per-tab retry)
- Nothing written to disk before tapping the save pill; picking & saving cover art (cache keys, .pick, folder cover.jpg,
  Replace Cover, current white frame, Deezer 500px, compilations, root track, fetch/save failures & deferred busy slot)
- Saving .lrc lyrics (stripped tag preview, atomic save with timestamps, Replace Lyrics / .LRC detection, reloading
  playing lyrics via mclLoadExLyric + FORCE_REFRESH only when playing track matches, back to the lyrics page after Find Lyrics, extension rules, write failure)
- Server-track refusal (onlineart_can, onlineart_open, onlineart_open_lyrics for streamed/downloaded server tracks,
  nothing playing, empty path) and lifecycle cleanup (Back navigation, destroy idle/running/confirm, park/wake, downloads)
- Artist Photo mode (onlineart_open_artist, blank-name refusal, circular thumbnails, Use/Replace Photo, artists cache +
  .pick + ap_epoch without touching album covers/lyrics, NetEase source, empty_box states & Try Again retry, destroy)."""
import io
import json
import os
import struct
from PIL import Image
from harness import *   # noqa: F401,F403

L = sibling('lvgl')
PCS = sibling('pcsearch')
OA = sibling('onlineart')
PCN, fn = PCS.PCN, PCS.fn

WIN, BIG, W, H = L.WIN, L.BIG, L.W, L.H
XX = os.path.join(WORK, 'rootfs', 'release', 'assets', 'default', 'raw', 'images', 'xx')
TRACK = '/mnt/mmc/Music/Radiohead/OK Computer/02 Karma Police.flac'
LRC = '/mnt/mmc/Music/Radiohead/OK Computer/02 Karma Police.lrc'
FOLDER = '/mnt/mmc/Music/Radiohead/OK Computer'
FORCE = pod.DATA['FORCE_REFRESH'][0]
NCOV = 7
BUSY = {'rc': 22, 'code': 503}
TXT_SYNCED = '[00:01.00] 歌词第一行\n[00:05.50] 第二行\n'

# lvoa.m (lvl_model at offset 4 inside static lvoa struct; patch/lvpage.h)
MODEL = 4
M_COUNT, M_SHAPE, M_COLS, M_SIDE = 0, 4, 8, 12
M_ITEM, M_TITLE, M_EMPTY, M_LINE, M_PILL0 = 72, 76, 80, 88, 96
M_HEAD, M_PIC, M_PILL_LIGHT, M_NOTES, M_SPIN = 104, 116, 164, 168, 172
M_SEG0, M_SEG1, M_SEG_AT, M_EMPTY_BOX, M_PILL_RING = 272, 276, 280, 288, 292
LVL_GRID, LVL_ROWS, LVL_NAMES = 0, 1, 2
LVL_COVER, LVL_COMPACT = 1, 5
LVL_ROW_CHECKED = 4096
TILE = 94


def thumb_rgb(i):
    """Distinct opaque RGBA bytes for synthetic thumbnail i."""
    return bytes((40 + 12 * i, 100 + 9 * i, 210 - 12 * i, 255))


def _oa_box_px(x, y, side=TILE):
    """Exact area-averaged RGBA pixel at (x, y) when OA.JPG is reduced to side x side (matching patch/covercache.c ar_push)."""
    im = Image.open(io.BytesIO(OA.JPG)).convert('RGB')
    w, h = im.size
    def cover(k, n, m):
        return [(i, min((k + 1) * n, (i + 1) * m) - max(k * n, i * m)) for i in range(k * n // m, -(-(k + 1) * n // m))]
    acc = [0, 0, 0]
    for j, wy in cover(y, h, side):
        for i, wx in cover(x, w, side):
            px = im.getpixel((i, j))
            for c in range(3): acc[c] += wx * wy * px[c]
    tot = w * h
    r, g, b = ((v + tot // 2) // tot for v in acc)
    return 0xff000000 | r | g << 8 | b << 16


OA_CENTER_PX = _oa_box_px(TILE // 2, TILE // 2)


class LVOA(L.LVM, PCN.NM):
    """LVGL window + network worker + player state + scripted services for patch/lvonlineart.c."""

    def __init__(self, site=None, **kw):
        L.LVM.__init__(self, 0)
        self.dirs.update({'/mnt/mmc', '/mnt/mmc/.m1plus', FOLDER})
        self.present.add(PCN.CA)
        self.curl_site = site or OA.Site()
        self.jinit()
        self.jdecoded = []
        self.pt = (30, 261, 1)
        self.sbtrack = {}
        self.handlers[PSYMS['sba_rec_track']] = 'sba_rec_track'
        self.handlers[pod.FUNCTIONS['mclLoadExLyric'][2]] = 'mclLoadExLyric'
        self.lyric_reloads = 0
        for p in os.listdir(XX):
            if p.startswith(('ah_nav_', 'pod_es_', 'pod_ic_', 'pod_chev', 'p_default')) and p.endswith('.png'):
                with Image.open(os.path.join(XX, p)) as im:
                    self.images.setdefault(p[:-4], (*im.size, im.convert('RGBA').tobytes()))
        for i in range(int(OA.DEFS['PN_ART_MAX'])):
            self.images[f'file://{OA.ART_DIR}/a{i}.jpg'] = (TILE, TILE, thumb_rgb(i) * (TILE * TILE))
        self.images[f'file://{OA.ART_DIR}/full.jpg'] = (
            240, 240, bytes((90, 150, 220, 255)) * (240 * 240),
        )
        self.images[f'file://{OA.ART_DIR}/full.png'] = (
            240, 240, bytes((120, 190, 90, 255)) * (240 * 240),
        )
        for k, v in kw.items():
            setattr(self, k, v)
        self.playing()

    def j_jpeg_start_decompress(self, c, a1, a2):
        self.jdecoded.append(self.jd[c]['path'])
        return super().j_jpeg_start_decompress(c, a1, a2)

    def _hook(self, u, address, size, _):
        name = self.handlers.get(address, '')
        if name == 'sba_rec_track':
            rid = u.reg_read(UC_MIPS_REG_A0)
            rid = rid - (1 << 32) if rid >= 1 << 31 else rid
            u.reg_write(UC_MIPS_REG_V0, self.cstr(self.sbtrack.get(rid, '')))
            u.reg_write(UC_MIPS_REG_PC, u.reg_read(UC_MIPS_REG_RA))
            return
        if name == 'mclLoadExLyric':
            self.lyric_reloads += 1
            self.calls.append(('mclLoadExLyric',))
            u.reg_write(UC_MIPS_REG_V0, 0)
            u.reg_write(UC_MIPS_REG_PC, u.reg_read(UC_MIPS_REG_RA))
            return
        if name == 'ftell' and u.reg_read(UC_MIPS_REG_A0) in self.fp:
            u.reg_write(UC_MIPS_REG_V0, self.fp[u.reg_read(UC_MIPS_REG_A0)][1])
            u.reg_write(UC_MIPS_REG_PC, u.reg_read(UC_MIPS_REG_RA))
            return
        return super()._hook(u, address, size, _)

    def playing(self, artist='Radiohead', album='OK Computer', title='Karma Police',
                path=TRACK, albums=('OK Computer', 'Kid A')):
        rec = self.record(album=album, artist=artist, path=path, title=title, name=os.path.basename(path))
        self.play([rec], 0)
        self.class_lists[O['CLASS_ALBUMS']] = [
            self.record(album=a, artist='Radiohead', rid=i + 1) for i, a in enumerate(albums)
        ] + [self.record(album='Unknown Album', rid=-1)]

    def open_track(self):
        self.calls = []
        self.thread = None
        return self.call(PSYMS['onlineart_open'], count=BIG) & 0xffffffff

    def open_lyrics_tab(self):
        self.calls = []
        self.thread = None
        return self.call(PSYMS['onlineart_open_lyrics'], count=BIG) & 0xffffffff

    def open_artist(self, name='陈奕迅'):
        self.calls = []
        self.thread = None
        return self.call(PSYMS['onlineart_open_artist'], a0=self.cstr(name), count=BIG) & 0xffffffff

    def work(self):
        th = self.thread
        self.thread = None
        PCN.work(self, th)

    def poll(self, ticks=3):
        """Advance past LVOA_TICK_MS (250 ms) so lvoa_work() runs its poll, then settle."""
        self.us += 260_000
        self.tick(ticks)
        self.settle()

    def ready(self, decodes=16):
        """Run the pending worker thread, poll results into the model, and decode thumbnails."""
        self.work()
        self.poll(4)
        self.tick(decodes)
        self.settle()

    def mword(self, off):
        return self.word(PSYMS['lvoa'] + MODEL + off)

    def mstr(self, off):
        p = self.mword(off)
        return undo(self.read_cstr(p)) if p else None

    def eb(self):
        p = self.mword(M_EMPTY_BOX)
        if not p:
            return None
        rd = lambda o: undo(self.read_cstr(self.word(p + o))) if self.word(p + o) else None
        return dict(icon=rd(0), title=rd(4), text=rd(8), pill0=rd(12), pill1=rd(16))

    def items(self):
        """Read (title, sub, glyph, flags) for every row of lvoa.m."""
        out, buf = [], self.alloc(32)
        for i in range(self.mword(M_COUNT)):
            self.u.mem_write(buf, bytes(32))
            self.call(self.mword(M_ITEM), a0=i, a1=buf, count=2000000)
            t, s, _, _, g, f = struct.unpack('<6I', self.u.mem_read(buf, 24))
            rd = lambda p: undo(self.read_cstr(p)) if p else ''
            out.append((rd(t), rd(s), rd(g), f))
        return out

    def off(self):
        return self.call(PSYMS['lvl_off'], count=10000)

    def item_box(self, i):
        p = self.alloc(12)
        ok = self.call(PSYMS['lvl_item_box'], a0=i, a1=p, a2=p + 4, a3=p + 8, count=100000)
        return (self.word(p), self.word(p + 4), self.word(p + 8)) if ok else None

    def tap(self, x, y):
        self.calls = []
        seen = self.tap_at(x, y)
        self.settle()
        return seen

    def back(self):
        return self.tap(25, 25)

    def seg(self, k):
        """Tap Covers (0) or Lyrics (1) in the segmented control."""
        y = 50 + (30 if self.mstr(M_LINE) else 8) + 16 - self.off()
        return self.tap(88 if k == 0 else 232, y)

    def tap_tile(self, i):
        box = self.item_box(i)
        assert box is not None, f'tile {i} not in view'
        x, y, side = box
        return self.tap(x + side // 2, y + side // 2)

    def tap_row(self, r):
        """Tap lyrics candidate row r (LVL_ROWS under segmented control, LIST_ROW_H=64)."""
        return self.tap(160, 50 + 52 + r * O['LIST_ROW_H'] + O['LIST_ROW_H'] // 2 - self.off())

    def tap_retry_row(self):
        """Tap the Try Again LVL_NAMES row in tabbed error state (y = 50 + 74 + 26)."""
        return self.tap(160, 150)

    def tap_pill(self):
        """Tap the mode 1 (LVL_COVER) or mode 2 (LVL_COMPACT) primary pill."""
        tall = self.word(PSYMS['lst'] + 40)
        under = self.word(PSYMS['lst'] + 44)
        if self.mword(M_HEAD) == LVL_COVER:
            y = 50 + O['PH_PILL_Y'] + tall + under + O['SG_PILL_H'] // 2
            return self.tap(160, y - self.off())
        y = 50 + 8 + under + O['SG_PILL_H'] // 2
        return self.tap(160, y - self.off())

    def tap_eb_pill(self):
        """Tap the centred empty_box Try Again pill (Artist Photo error state: screen y = 313..349)."""
        return self.tap(160, 331)

    def drag_list(self, y0, y1, steps=8):
        self.point('down', 160, y0)
        self.tick()
        for k in range(1, steps + 1):
            self.point('move', 160, y0 + (y1 - y0) * k // steps)
            self.tick()
        self.tick(15)
        self.point('up', 160, y1)
        self.settle()
        self.tick(20)


def windows(calls):
    return [c[1] for c in calls if c[0] == 'window_open']


def open_and_tabs_tests(ctx):
    """Opening for a local track, Covers/Lyrics tabs, loading spinner, thumbnail decode, scroll preservation,
    and onlineart_open_lyrics."""
    expect = ctx.expect
    site = OA.Site()
    m = LVOA(site)
    r = m.open_track()
    expect(r == 0 and windows(m.calls) == ['m1plus_lvgl'] and m.thread and m.thread[0] == PSYMS['pn_amain'],
           f'onlineart_open opens LVGL window and starts pn_amain ({r}, {windows(m.calls)})')
    expect(m.mstr(M_TITLE) == 'Cover & Lyrics' and m.mstr(M_SEG0) == 'Covers' and m.mstr(M_SEG1) == 'Lyrics'
           and m.mword(M_SEG_AT) == 0 and m.mword(M_SPIN) == 1 and m.mstr(M_EMPTY) == 'Searching…',
           f'initial Covers tab is searching ({m.mstr(M_TITLE)!r}, seg={m.mword(M_SEG_AT)}, spin={m.mword(M_SPIN)})')
    m.settle()
    # Segmented control stays clickable while searching (count == 0, notes == " ")
    m.seg(1)
    expect(m.mword(M_SEG_AT) == 1 and m.mword(M_SPIN) == 1 and m.mstr(M_EMPTY) == 'Searching…',
           'switching to Lyrics tab while searching shows Searching…')
    m.seg(0)
    expect(m.mword(M_SEG_AT) == 0, 'switching back to Covers tab while searching works')

    # Complete lookup and decode thumbnails
    m.ready()
    urls = site.urls()
    expect(urls[0] == OA.ITUNES + 'Radiohead%20OK%20Computer'
           and urls[4 + NCOV] == OA.LRCLIB + 'get?track_name=Karma%20Police&artist_name=Radiohead&album_name=OK%20Computer&duration=261',
           f'worker queried playing track metadata + 261s duration ({urls[0][-30:]})')
    expect(m.mword(M_SHAPE) == LVL_GRID and m.mword(M_COLS) == 3 and m.mword(M_SIDE) == TILE
           and m.mword(M_COUNT) == NCOV and m.mword(M_SPIN) == 0,
           f'Covers tab ready: 3-col 94px grid with {NCOV} covers (shape={m.mword(M_SHAPE)}, count={m.mword(M_COUNT)})')
    # Verify decoded thumbnail pixel shows in tile 0 center (via fast direct libjpeg decode)
    box0 = m.item_box(0)
    got0 = m.px(box0[0] + TILE // 2, box0[1] + TILE // 2) if box0 else 0
    expect(box0 is not None and got0 == OA_CENTER_PX
           and f'{OA.ART_DIR}/a0.jpg' in m.jdecoded
           and f'file://{OA.ART_DIR}/a0.jpg' not in m.loads,
           f'tile 0 decoded thumbnail painted on screen via direct libjpeg (box={box0}, got={got0:#x}, want={OA_CENTER_PX:#x})')

    # Switch to Lyrics tab: immediate results, no new network request
    n_reqs = len(site.reqs)
    m.seg(1)
    rows = m.items()
    expect(len(site.reqs) == n_reqs and m.mword(M_SHAPE) == LVL_ROWS and m.mword(M_COUNT) == 3,
           f'Lyrics tab shows 3 rows with no extra request (count={m.mword(M_COUNT)})')
    expect([t for t, *_ in rows] == ['I Want to Break Free', 'Both', 'Plain Only'],
           f'Lyrics candidate order ({[t for t, *_ in rows]})')
    expect(rows[0][1].startswith('Synced · Queen · The Works') and rows[0][1].endswith('4:19')
           and rows[1][1] == 'Synced · Somebody · Somewhere · 3:21'
           and rows[2][1] == 'Somebody · Somewhere · 3:20'
           and all((f & LVL_ROW_CHECKED) == 0 for *_, f in rows),
           f'Synced prefix and subtitles ({[r[1] for r in rows]})')
    m.seg(0)
    expect(m.mword(M_SHAPE) == LVL_GRID and m.mword(M_COUNT) == NCOV, 'switching back to Covers keeps all 7 covers')
    m.destroy()

    # onlineart_open_lyrics opens directly on Lyrics tab
    m2 = LVOA(OA.Site())
    r2 = m2.open_lyrics_tab()
    expect(r2 == 0 and m2.mword(M_SEG_AT) == 1 and m2.mword(M_SPIN) == 1,
           f'onlineart_open_lyrics starts on Lyrics tab ({r2}, seg={m2.mword(M_SEG_AT)})')
    m2.ready()
    expect(m2.mword(M_SHAPE) == LVL_ROWS and [t for t, *_ in m2.items()] == ['I Want to Break Free', 'Both', 'Plain Only'],
           'Lyrics tab populates without tapping segmented control')
    m2.seg(0)
    expect(m2.mword(M_SHAPE) == LVL_GRID and m2.mword(M_COUNT) == NCOV, 'Covers tab also ready from onlineart_open_lyrics')
    m2.destroy()

    # Scroll position kept across tab switch (segmented control visible) and lyrics preview Back
    many = OA.body(*[OA.rec(f'Song {i}', 200 + i, synced='[00:01.00] x\n', artist='Radiohead', album='OK Computer')
                     for i in range(25)])
    m3 = LVOA(OA.Site(**{OA.LRCLIB + 'get?': {'rc': 22, 'code': 404}, OA.LRCLIB + 'search?': {'body': many}}))
    m3.open_lyrics_tab()
    m3.ready()
    expect(m3.mword(M_COUNT) == 20, f'capped at 20 lyrics candidates ({m3.mword(M_COUNT)})')
    m3.drag_list(300, 282)
    small_off = m3.off()
    expect(0 < small_off <= 24, f'Lyrics tab scrolls slightly while keeping tabs visible ({small_off})')
    m3.seg(0)
    expect(m3.mword(M_SEG_AT) == 0 and m3.off() == 0, f'Covers tab has its own offset (0, got {m3.off()})')
    m3.seg(1)
    expect(m3.mword(M_SEG_AT) == 1 and m3.off() == small_off,
           f'returning to Lyrics tab restores scroll offset ({m3.off()} vs {small_off})')
    m3.drag_list(390, 140)
    off = m3.off()
    expect(off > 100, f'Lyrics tab scrolls further ({off})')
    # Tap a visible row, then Back -> still at same offset
    m3.tap(160, 200)
    expect(m3.mstr(M_PILL0) == 'Save Lyrics', 'tapping scrolled row opens lyrics preview')
    m3.back()
    expect(m3.mword(M_SHAPE) == LVL_ROWS and m3.off() == off,
           f'Back from lyrics preview restores scroll offset ({m3.off()} vs {off})')
    m3.destroy()


def status_and_retry_tests(ctx):
    """Guard errors, service errors, empty states, tab independence, and Try Again retry flows."""
    expect = ctx.expect
    # 1. Pre-flight guard failures: no worker started, error shown on both tabs
    for label, kw, word, has_retry in (
        ('no Wi-Fi', dict(wifi=-1), 'No Wi-Fi', True),
        ('clock unset', dict(wall=1700000000), 'Set the date first', True),
        ('no SD card', dict(card_mounted=False), 'Storage unavailable', True),
    ):
        m = LVOA(OA.Site(), **kw)
        r = m.open_track()
        m.settle()
        expect(r == 0 and m.thread is None and m.mstr(M_LINE) == word
               and m.mword(M_COUNT) == (1 if has_retry else 0),
               f'{label}: Covers shows {word!r}, retry={has_retry}, no worker')
        m.seg(1)
        expect(m.mstr(M_LINE) == word and m.mword(M_COUNT) == (1 if has_retry else 0),
               f'{label}: Lyrics shows {word!r}')
        m.destroy()

    # Missing CA bundle: Certificates missing, NO Try Again row (retry == 0)
    m = LVOA(OA.Site())
    m.present.discard(PCN.CA)
    m.open_track()
    m.settle()
    expect(m.thread is None and m.mstr(M_LINE) == 'Certificates missing' and m.mword(M_COUNT) == 0,
           f'missing CA: Certificates missing with no Try Again row (line={m.mstr(M_LINE)!r}, count={m.mword(M_COUNT)})')
    m.destroy()

    # 2. Independent empty & error states across tabs
    m = LVOA(OA.Site(**{
        **OA.every({'rc': 22, 'code': 500}),
        OA.LRCLIB + 'get?': {'rc': 22, 'code': 404},
        OA.LRCLIB + 'search?': {'body': b'[]'},
    }))
    m.open_track()
    m.ready()
    expect(m.mstr(M_LINE) == 'Server error' and m.mword(M_COUNT) == 1 and m.items()[0][0] == 'Try Again',
           f'every cover service 500: Server error + Try Again ({m.mstr(M_LINE)!r})')
    m.seg(1)
    expect(m.mstr(M_LINE) == 'No Lyrics Found' and m.mword(M_COUNT) == 0,
           f'Lyrics 404/empty: No Lyrics Found with no Try Again ({m.mstr(M_LINE)!r})')
    m.destroy()

    m = LVOA(OA.Site(**{OA.ITUNES: {'body': b'{"results":[]}'}, OA.DEEZER: {'body': b'{"data":[]}'}}))
    m.open_track()
    m.ready()
    expect(m.mstr(M_LINE) == 'No Covers Found' and m.mword(M_COUNT) == 0, 'empty covers: No Covers Found, no retry')
    m.seg(1)
    expect(m.mword(M_SHAPE) == LVL_ROWS and m.mword(M_COUNT) == 3, 'Lyrics unaffected when no covers found')
    m.destroy()

    for label, over, word in (
        ('lyrics net error', {OA.LRCLIB: {'rc': 6}}, "Can't connect"),
        ('lyrics cert error', {OA.LRCLIB: {'rc': 60}}, 'Certificate problem'),
    ):
        m = LVOA(OA.Site(**over))
        m.open_track()
        m.ready()
        expect(m.mword(M_SHAPE) == LVL_GRID and m.mword(M_COUNT) == NCOV, f'{label}: Covers unaffected')
        m.seg(1)
        expect(m.mstr(M_LINE) == word and m.mword(M_COUNT) == 1 and m.items()[0][0] == 'Try Again',
               f'{label}: Lyrics shows {word!r} + Try Again')
        m.destroy()

    # 3. Try Again on Lyrics tab retries only LRCLIB while Covers stay intact
    live = {'busy': True}
    site = OA.Site(**{
        OA.LRCLIB + 'get?': lambda u, o: BUSY if live['busy'] else {'body': OA.data('lrclib_get.json')},
        OA.LRCLIB + 'search?': lambda u, o: BUSY if live['busy'] else {'body': OA.data('lrclib_search.json')},
    })
    m = LVOA(site)
    m.open_track()
    m.ready()
    n0 = len(site.reqs)
    m.seg(1)
    expect(m.mstr(M_LINE) == 'Lyrics Service Busy' and m.mword(M_COUNT) == 1 and m.items()[0][0] == 'Try Again',
           'Lyrics 503 shows Lyrics Service Busy + Try Again row')
    live['busy'] = False
    m.tap_retry_row()
    expect(m.thread and m.thread[0] == PSYMS['pn_amain'] and m.mword(M_SPIN) == 1 and m.mstr(M_EMPTY) == 'Searching…',
           'tapping Try Again restarts lyrics worker and shows Searching…')
    m.ready()
    new_urls = [u for u, _ in site.reqs[n0:]]
    expect(new_urls and all(u.startswith(OA.LRCLIB) for u in new_urls)
           and m.mword(M_SHAPE) == LVL_ROWS and m.mword(M_COUNT) == 3,
           f'Try Again queried only LRCLIB and loaded 3 rows ({len(new_urls)} reqs)')
    m.seg(0)
    expect(m.mword(M_SHAPE) == LVL_GRID and m.mword(M_COUNT) == NCOV, 'Covers tab stayed intact after lyrics retry')
    m.destroy()

    # 4. Try Again on Covers tab retries only the cover services while Lyrics stay intact
    live2 = {'busy': True}
    site2 = OA.Site(**{
        **OA.every(BUSY),
        OA.ITUNES: lambda u, o: BUSY if live2['busy'] else {'body': OA.data('itunes_album.json')},
        OA.DEEZER: lambda u, o: BUSY if live2['busy'] else {'body': OA.data('deezer_album.json')},
    })
    m = LVOA(site2)
    m.open_track()
    m.ready()
    expect(m.mstr(M_LINE) == 'Cover Service Busy' and m.mword(M_COUNT) == 1 and m.items()[0][0] == 'Try Again',
           'Covers 503 shows Cover Service Busy + Try Again row')
    n0 = len(site2.reqs)
    live2['busy'] = False
    m.tap_retry_row()
    expect(m.thread and m.mword(M_SPIN) == 1, 'Try Again on Covers starts covers worker')
    m.ready()
    new_urls = [u for u, _ in site2.reqs[n0:]]
    expect(new_urls and new_urls[0].startswith(OA.ITUNES) and not any(u.startswith(OA.LRCLIB) for u in new_urls)
           and m.mword(M_SHAPE) == LVL_GRID and m.mword(M_COUNT) == NCOV,
           f'Covers retry queried only the cover services and loaded {NCOV} covers')
    m.seg(1)
    expect(m.mword(M_SHAPE) == LVL_ROWS and m.mword(M_COUNT) == 3, 'Lyrics tab stayed intact after covers retry')
    m.destroy()

    # 5. Try Again while another job holds the slot defers until the other job finishes
    live3 = {'busy': True}
    site3 = OA.Site(**{OA.LRCLIB: lambda u, o: BUSY if live3['busy'] else {'rc': 22, 'code': 404}})
    m = LVOA(site3)
    m.open_track()
    m.ready()
    m.seg(1)
    live3['busy'] = False
    m.thread = None
    expect(fn(m, 'pn_search', m.cstr('radio')) == 0 and fn(m, 'pn_job_busy') == 1, 'another job holds worker slot')
    other = m.thread
    m.thread = None
    m.tap_retry_row()
    expect(m.thread is None and m.mword(M_SPIN) == 1, 'Try Again waits while slot is busy (shows Searching…)')
    PCN.work(m, other)
    m.poll()
    expect(m.thread and m.thread[0] == PSYMS['pn_amain'], 'poll starts deferred retry once slot frees')
    m.ready()
    expect(m.mstr(M_LINE) == 'No Lyrics Found' and m.mword(M_COUNT) == 0, 'deferred retry completes cleanly')
    m.destroy()

    # 6. Guard failure on retry only affects that tab
    live4 = {'busy': True}
    m = LVOA(OA.Site(**{OA.LRCLIB: lambda u, o: BUSY if live4['busy'] else {'body': OA.data('lrclib_get.json')}}))
    m.open_track()
    m.ready()
    m.seg(1)
    m.wifi = -1
    m.tap_retry_row()
    expect(m.thread is None and m.mstr(M_LINE) == 'No Wi-Fi' and m.mword(M_COUNT) == 1,
           'lost Wi-Fi on Lyrics retry shows No Wi-Fi + Try Again')
    m.seg(0)
    expect(m.mword(M_SHAPE) == LVL_GRID and m.mword(M_COUNT) == NCOV, 'Covers tab unaffected by Lyrics retry guard failure')
    m.wifi = 4
    m.seg(1)
    m.tap_retry_row()
    expect(m.thread and m.thread[0] == PSYMS['pn_amain'], 'with Wi-Fi restored, Try Again starts worker')
    m.work()
    m.destroy()

    # 7. A failed thumbnail leaves placeholder while others decode via direct libjpeg
    m = LVOA(OA.Site(**{'https://is1-ssl.mzstatic.com/image/thumb/Music115': {'rc': 22, 'code': 404}}))
    m.open_track()
    m.ready()
    decoded = [p for p in m.jdecoded if p.startswith(f'{OA.ART_DIR}/a')]
    expect(m.mword(M_COUNT) == NCOV and len(decoded) == NCOV - 1
           and not any(u.startswith(f'file://{OA.ART_DIR}/a') for u in m.loads),
           f'failed thumbnail skipped cleanly ({len(decoded)} of {NCOV} decoded via direct libjpeg)')
    m.destroy()


def cover_save_tests(ctx):
    """Nothing written before save pill; cover preview, Back, Use/Replace Cover, white current frame, Deezer 500px,
    compilations, card root, fetch/save failures & retry, cancel on Back, and busy-slot deferral."""
    expect = ctx.expect
    it = [r for r in json.loads(OA.data('itunes_album.json'))['results'] if r.get('artworkUrl100')]
    site = OA.Site()
    m = LVOA(site)
    m.open_track()
    m.ready()
    n_before = len(site.reqs)

    # Tap cover tile 1 -> mode 1 preview; fetches 600px picture, writes NOTHING to disk
    m.tap_tile(1)
    expect(m.mword(M_HEAD) == LVL_COVER and m.mstr(M_TITLE) == it[1]['collectionName']
           and m.mstr(M_LINE) == f"{it[1]['artistName']} · iTunes"
           and m.mstr(M_PILL0) == 'Searching…' and m.mword(M_PILL_RING) == 0xffffffff
           and m.thread and m.thread[0] == PSYMS['pn_kmain'],
           f'tile 1 opens cover preview ({m.mstr(M_TITLE)!r}, {m.mstr(M_LINE)!r}, pill={m.mstr(M_PILL0)!r})')
    m.work()
    expect(site.urls()[n_before:] == [site.urls()[5].replace('100x100bb', '600x600bb')],
           f'fetched 600x600 picture ({site.urls()[n_before:]})')
    expect(not [p for p in m.fs if p.startswith(OA.COVERS)]
           and FOLDER + '/cover.jpg' not in m.fs
           and not [p for p in m.fs if p.endswith('.pick')],
           'NOTHING written to cache, .pick, or folder before tapping save pill')
    m.poll()
    expect(m.mstr(M_PILL0) == 'Use This Cover' and m.mword(M_PILL_LIGHT) == 1
           and m.mword(M_PIC) != 0 and f'{OA.ART_DIR}/full.jpg' in m.jdecoded
           and f'file://{OA.ART_DIR}/full.jpg' not in m.loads,
           f'preview decoded via direct libjpeg and pill ready ({m.mstr(M_PILL0)!r})')

    # Back without tapping pill -> returns to mode 0, window stays open, nothing written, full.jpg dropped
    seen = m.back()
    expect(('navigator_back',) not in seen and m.mword(M_HEAD) == LVL_COMPACT and m.mword(M_SHAPE) == LVL_GRID,
           'Back from cover preview returns to grid without closing page')
    m.poll()
    expect(not [p for p in m.fs if p.startswith(OA.COVERS)]
           and FOLDER + '/cover.jpg' not in m.fs
           and f'{OA.ART_DIR}/full.jpg' not in m.fs,
           'Back wrote nothing and dropped held full.jpg')

    # Re-open tile 1 and tap Use This Cover -> saves cache + .pick + cover.jpg, returns to grid with white frame
    m.tap_tile(1)
    m.work()
    m.poll()
    n1 = len(site.reqs)
    m.tap_pill()
    expect(m.thread and m.thread[0] == PSYMS['pn_kmain']
           and m.mstr(M_PILL0) == 'Saving…' and m.mword(M_PILL_LIGHT) == 0,
           f'tapping Use This Cover starts save and shows Saving… ({m.mstr(M_PILL0)!r})')
    # Second tap while saving is ignored
    saved_th = m.thread
    m.thread = None
    m.tap_pill()
    expect(m.thread is None, 'second tap while saving is ignored')
    m.thread = saved_th
    m.work()
    key0 = album_key('Radiohead', 'OK Computer')
    cache = f'{OA.COVERS}/r{key0:08x}-168.jpg'
    expect(len(site.reqs) == n1 and cache in m.fs and cache + '.pick' in m.fs
           and m.fs.get(FOLDER + '/cover.jpg') == OA.JPG,
           'save reused fetched image and wrote cache JPEG, .pick marker, and folder cover.jpg')
    m.poll()
    m.tick(12)
    m.settle()
    expect(m.mword(M_HEAD) == LVL_COMPACT and m.mword(M_SHAPE) == LVL_GRID, 'after save, returns to grid')
    box1 = m.item_box(1)
    expect(box1 is not None and m.px(box1[0] + 1, box1[1] + TILE // 2) == 0xffffffff,
           f'picked cover tile 1 wears 2px white frame (box={box1}, edge={m.px(box1[0] + 1, box1[1] + TILE // 2):#x})')

    # Re-opening cover now shows Replace Cover
    m.tap_tile(1)
    m.work()
    m.poll()
    expect(m.mstr(M_PILL0) == 'Replace Cover', f'existing .pick switches pill to Replace Cover ({m.mstr(M_PILL0)!r})')
    m.back()
    m.poll()

    # Picking Deezer cover (tile 4): fetches 500x500, says Deezer, moves white frame from tile 1 to tile 4
    m.tap_tile(4)
    expect(m.mstr(M_LINE).endswith('· Deezer'), f'Deezer cover line ends with Deezer ({m.mstr(M_LINE)!r})')
    m.work()
    m.poll()
    expect(site.urls()[-1] == site.urls()[8].replace('250x250-', '500x500-'), 'Deezer fetches 500x500 picture')
    m.tap_pill()
    m.work()
    m.poll()
    m.tick(12)
    m.settle()
    box1_after, box4 = m.item_box(1), m.item_box(4)
    expect(m.px(box4[0] + 1, box4[1] + TILE // 2) == 0xffffffff
           and m.px(box1_after[0] + 1, box1_after[1] + TILE // 2) != 0xffffffff,
           'second pick moves white frame from tile 1 to tile 4')
    m.destroy()

    # Compilation: writes both track album key and library row album key
    m = LVOA(OA.Site())
    m.playing(artist='Various', album='OK Computer', albums=())
    m.class_lists[O['CLASS_ALBUMS']] = [
        m.record(album='ok computer', artist='Radiohead', rid=1),
        m.record(album='Unknown Album', rid=-1),
    ]
    m.open_track()
    m.ready()
    m.tap_tile(0)
    m.work()
    m.poll()
    m.tap_pill()
    m.work()
    k_tr, k_row = album_key('Various', 'OK Computer'), album_key('Radiohead', 'ok computer')
    caches = sorted(p for p in m.fs if p.startswith(OA.COVERS) and p.endswith('.jpg'))
    expect(k_tr != k_row and caches == sorted([f'{OA.COVERS}/r{k_tr:08x}-168.jpg', f'{OA.COVERS}/r{k_row:08x}-168.jpg']),
           f'compilation saves both cache keys ({caches})')
    m.destroy()

    # Track in SD card root: cache written, NO /mnt/mmc/cover.jpg
    m = LVOA(OA.Site())
    m.playing(path='/mnt/mmc/song.flac')
    m.open_track()
    m.ready()
    m.tap_tile(0)
    m.work()
    m.poll()
    m.tap_pill()
    m.work()
    expect(not [p for p in m.fs if p.endswith(('cover.jpg', 'folder.jpg'))]
           and [p for p in m.fs if p.startswith(OA.COVERS) and p.endswith('.jpg')],
           'card-root track writes cache only, no root cover.jpg')
    m.destroy()

    # Fetch failure (404 -> Can't connect + Try Again pill -> retry succeeds)
    fail_once = {'n': 0}

    def flaky_big(u, o):
        if '600x600bb' in u:
            fail_once['n'] += 1
            if fail_once['n'] == 1:
                return {'rc': 22, 'code': 404}
        return {'body': OA.JPG, 'chunk': 5500}

    m = LVOA(OA.Site(**{'https://is1-ssl.mzstatic.com/image/thumb/Music115': flaky_big}))
    m.open_track()
    m.ready()
    m.tap_tile(0)
    m.work()
    m.poll()
    expect(m.mword(M_HEAD) == LVL_COVER and m.mstr(M_PILL0) == 'Try Again' and m.mword(M_PILL_LIGHT) == 1
           and m.mstr(M_NOTES) == "Can't connect" and not [p for p in m.fs if p.startswith(OA.COVERS)],
           f'fetch failure shows Can\'t connect + Try Again pill ({m.mstr(M_PILL0)!r}, {m.mstr(M_NOTES)!r})')
    m.tap_pill()
    expect(m.thread and m.thread[0] == PSYMS['pn_kmain'] and m.mstr(M_PILL0) == 'Searching…' and m.mword(M_PILL_LIGHT) == 0,
           'tapping Try Again retries full-res fetch')
    m.work()
    m.poll()
    expect(m.mstr(M_PILL0) == 'Use This Cover', 'retry fetch succeeds and enables Use This Cover')
    m.destroy()

    # Save failure (rename error -> Storage unavailable, pill stays; then retry succeeds)
    m = LVOA(OA.Site())
    m.open_track()
    m.ready()
    m.tap_tile(0)
    m.work()
    m.poll()
    key0 = album_key('Radiohead', 'OK Computer')
    m.fail = {('rename', f'{OA.COVERS}/r{key0:08x}-168.jpg')}
    m.tap_pill()
    m.work()
    m.poll()
    expect(m.mword(M_HEAD) == LVL_COVER and m.mstr(M_NOTES) == 'Storage unavailable'
           and m.mstr(M_PILL0) == 'Use This Cover',
           f'failed save shows Storage unavailable and keeps Use This Cover ({m.mstr(M_NOTES)!r})')
    m.fail = set()
    m.tap_pill()
    m.work()
    m.poll()
    expect(m.mword(M_HEAD) == LVL_COMPACT and f'{OA.COVERS}/r{key0:08x}-168.jpg' in m.fs,
           'retrying save after clearing failure succeeds')
    m.destroy()

    # Back while cover fetch is running cancels PN_K_ART (PN_CANCELLED) and writes nothing
    m = LVOA(OA.Site())
    m.open_track()
    m.ready()
    m.tap_tile(0)
    th = m.thread
    m.back()
    m.thread = th
    m.work()
    m.poll()
    expect(m.mword(M_HEAD) == LVL_COMPACT and fn(m, 'pn_pick_code') == OA.PN['CANCELLED']
           and not [p for p in m.fs if p.startswith(OA.COVERS)]
           and f'{OA.ART_DIR}/full.jpg' not in m.fs,
           f'Back during cover fetch cancels PN_K_ART (code={fn(m, "pn_pick_code")})')
    m.destroy()

    # Cover tap while another job holds slot defers fetch (fpend) until slot frees
    m = LVOA(OA.Site())
    m.open_track()
    m.ready()
    m.thread = None
    fn(m, 'pn_search', m.cstr('radio'))
    other = m.thread
    m.thread = None
    m.tap_tile(0)
    expect(m.mword(M_HEAD) == LVL_COVER and m.thread is None and m.mstr(M_PILL0) == 'Searching…',
           'cover tap while slot busy opens preview and defers fetch')
    PCN.work(m, other)
    m.poll()
    expect(m.thread and m.thread[0] == PSYMS['pn_kmain'], 'poll starts deferred cover fetch once slot frees')
    m.work()
    m.poll()
    expect(m.mstr(M_PILL0) == 'Use This Cover', 'deferred cover fetch completes')
    m.destroy()

    # iTunes and Deezer refuse: Kugou's covers, no word of a failure, and the preview names the service
    m = LVOA(OA.Site(**{OA.ITUNES: {'rc': 22, 'code': 500}, OA.DEEZER: {'rc': 22, 'code': 403},
                        OA.KUGOU: {'body': OA.data('kugou_album.json')}}))
    m.open_track()
    m.ready()
    expect(m.mword(M_SHAPE) == LVL_GRID and m.mword(M_COUNT) == 4, f"only Kugou has covers: its four ({m.mword(M_COUNT)})")
    m.tap_tile(0)
    expect(m.mstr(M_LINE) == 'Radiohead · Kugou', f'a Kugou cover says Kugou ({m.mstr(M_LINE)!r})')
    m.work()
    m.destroy()


def lyrics_save_tests(ctx):
    """Lyrics preview strips tags, nothing written before Save/Replace Lyrics pill, atomic save with timestamps,
    playing-track lyric reload (mclLoadExLyric + FORCE_REFRESH), extension rules, write failure, missing file."""
    expect = ctx.expect
    m = LVOA(OA.Site())
    m.fs[LRC] = b'my own lyrics'
    m.open_track()
    m.ready()
    m.seg(1)

    # Open candidate 0 with existing .lrc -> Replace Lyrics, file untouched, tags stripped in notes
    m.tap_row(0)
    notes = m.mstr(M_NOTES) or ''
    expect(m.mword(M_HEAD) == LVL_COMPACT and m.mstr(M_TITLE) == 'I Want to Break Free'
           and m.mstr(M_PILL0) == 'Replace Lyrics' and m.fs[LRC] == b'my own lyrics',
           f'existing .lrc: Replace Lyrics pill, file untouched (pill={m.mstr(M_PILL0)!r})')
    expect('[00:' not in notes and '[ar:' not in notes and 'Line one of the sample song' in notes
           and 'Queen · The Works' in notes and '♪' in notes,
           f'preview strips timestamps/tags and includes header ({notes[:80]!r})')

    # Tap Replace Lyrics -> atomically writes with timestamps, reloads playing lyrics, returns to list, marks Saved
    m.u.mem_write(FORCE, b'\x00')
    m.lyric_reloads = 0
    seen = m.tap_pill()
    expect(('navigator_back',) not in seen, f'opened from the "..." sheet: a save stays on the page ({seen})')
    expect(m.fs[LRC].startswith(b'[ar:Queen]') and LRC + '.tmp' not in m.fs
           and m.fs[LRC].endswith(b'\xe2\x99\xaa\n'),
           'Replace Lyrics writes timestamped .lrc atomically')
    expect(m.lyric_reloads == 1 and m.u.mem_read(FORCE, 1)[0] == 1,
           f'reloads playing track lyrics (reloads={m.lyric_reloads}, force={m.u.mem_read(FORCE, 1)[0]})')
    rows = m.items()
    expect(m.mword(M_SHAPE) == LVL_ROWS and rows[0][1].startswith('Saved · ')
           and (rows[0][3] & LVL_ROW_CHECKED) != 0 and rows[1][1].startswith('Synced · '),
           f'saved candidate marked Saved + CHECKED ({rows[0][1]!r}, flags={rows[0][3]})')
    m.destroy()

    # Nothing written before pill; Back cancels cleanly; uppercase .LRC counts as existing
    m = LVOA(OA.Site())
    m.open_lyrics_tab()
    m.ready()
    m.tap_row(1)
    expect(m.mstr(M_PILL0) == 'Save Lyrics' and LRC not in m.fs
           and '歌词第一行\n第二行' in (m.mstr(M_NOTES) or ''),
           'no .lrc yet: Save Lyrics pill, CJK preview intact, nothing written')
    seen = m.back()
    expect(('navigator_back',) not in seen and m.mword(M_SHAPE) == LVL_ROWS
           and LRC not in m.fs and not any(r[3] & LVL_ROW_CHECKED for r in m.items()),
           'Back from lyrics preview writes nothing and leaves rows unmarked')
    m.tap_row(1)
    seen = m.tap_pill()
    expect(m.fs.get(LRC) == TXT_SYNCED.encode(), 'candidate 1 saved with exact synced text')
    expect(seen.count(('navigator_back',)) == 1 and m.lyric_reloads == 1,
           f'opened by Find Lyrics: a save reloads the lyrics and goes back to them ({seen})')
    m.destroy()

    # Word tags: not in the preview, kept in the file
    text = '[00:01.00] <00:01.00>Word <00:01.40>by <00:01.80>word<00:02.50>\n[00:05.50] <i> stays\n'
    m = LVOA(OA.Site(**{OA.LRCLIB + 'get?': {'body': OA.body(OA.rec('I Want to Break Free', 258, synced=text))[1:-1]}}))
    m.open_lyrics_tab(); m.ready(); m.tap_row(0)
    expect((m.mstr(M_NOTES) or '').endswith('Word by word\n<i> stays\n'), f'the preview has no word tags ({m.mstr(M_NOTES)!r})')
    m.tap_pill(); expect(m.fs.get(LRC) == text.encode(), 'and the file keeps them')
    m.destroy()

    m = LVOA(OA.Site())
    m.fs[FOLDER + '/02 Karma Police.LRC'] = b'upper'
    m.open_lyrics_tab()
    m.ready()
    m.tap_row(0)
    expect(m.mstr(M_PILL0) == 'Replace Lyrics', 'uppercase .LRC counts as existing')
    m.destroy()

    # LRCLIB has none: NetEase's lyrics, the preview names the service, the row does not
    song = {'result': {'songs': [{'id': 7, 'name': 'Karma Police', 'artists': [{'name': 'Radiohead'}], 'album': {'name': 'OK Computer'}, 'duration': 261000}]}}
    m = LVOA(OA.Site(**{OA.LRCLIB + 'get?': {'rc': 22, 'code': 404}, OA.LRCLIB + 'search?': {'body': b'[]'},
                        OA.NE_SONG: {'body': json.dumps(song).encode()}, OA.NE_TEXT: {'body': json.dumps({'lyric': TXT_SYNCED}).encode()}}))
    m.open_lyrics_tab()
    m.ready()
    expect([r[1] for r in m.items()] == ['Synced · Radiohead · OK Computer · 4:21'], f"NetEase's candidate row ({m.items()})")
    m.tap_row(0)
    expect('Radiohead · OK Computer · 4:21 · NetEase' in (m.mstr(M_NOTES) or ''), f'the preview names NetEase ({(m.mstr(M_NOTES) or "")[:80]!r})')
    m.tap_pill()
    expect(m.fs.get(LRC) == TXT_SYNCED.encode(), "NetEase's text is saved as given")
    m.destroy()

    # Extension rules: no extension, dots in folder/filename
    for path, want in (
        ('/mnt/mmc/a.b/track', '/mnt/mmc/a.b/track.lrc'),
        ('/mnt/mmc/Music/x.mp3', '/mnt/mmc/Music/x.lrc'),
        ('/mnt/mmc/Music/a.b.c.flac', '/mnt/mmc/Music/a.b.c.lrc'),
    ):
        m = LVOA(OA.Site())
        m.playing(path=path)
        m.dirs.add(path.rsplit('/', 1)[0])
        m.open_lyrics_tab()
        m.ready()
        m.tap_row(0)
        m.tap_pill()
        expect(want in m.fs, f'path {path} saves to {want}')
        m.destroy()

    # Playing track changed before save: file still saved, reload skipped unless same stem + other extension
    for why, path, want_reload in (
        ('another track', '/mnt/mmc/Music/Radiohead/OK Computer/03 Exit Music.flac', False),
        ('longer name', TRACK[:-5] + '.2.flac', False),
        ('extended stem', TRACK[:-5] + ' (live).flac', False),
        ('same stem, .mp3', TRACK[:-5] + '.mp3', True),
    ):
        m = LVOA(OA.Site())
        m.open_lyrics_tab()
        m.ready()
        m.tap_row(0)
        m.playing(path=path)
        m.u.mem_write(FORCE, b'\x00')
        m.lyric_reloads = 0
        seen = m.tap_pill()
        expect(LRC in m.fs and (m.lyric_reloads == 1) == want_reload
               and (m.u.mem_read(FORCE, 1)[0] == 1) == want_reload,
               f'{why}: saved, reload={m.lyric_reloads} (want {int(want_reload)})')
        expect((('navigator_back',) in seen) == want_reload
               and (want_reload or (m.mword(M_SHAPE) == LVL_ROWS and m.items()[0][1].startswith('Saved · '))),
               f'{why}: goes back only to its own lyrics, else the list marks it Saved ({seen})')
        m.destroy()

    # Nothing playing when Save is tapped -> saves .lrc without reload
    m = LVOA(OA.Site())
    m.open_lyrics_tab()
    m.ready()
    m.tap_row(0)
    m.setword(pod.DATA['PLAY_QUEUE'][0], 0)
    m.u.mem_write(FORCE, b'\x00')
    m.lyric_reloads = 0
    m.tap_pill()
    expect(LRC in m.fs and m.lyric_reloads == 0 and m.u.mem_read(FORCE, 1)[0] == 0,
           'nothing playing at save time: writes .lrc without reload')
    m.destroy()

    # Write failure: stays in mode 2, recomputes layout (lst.under > 0) and renders Storage unavailable, no reload; retry succeeds
    m = LVOA(OA.Site())
    m.open_lyrics_tab()
    m.ready()
    m.tap_row(0)
    before_fail = m.frame()
    under_before = m.word(PSYMS['lst'] + 44)
    m.fail = {('write', LRC + '.tmp')}
    m.u.mem_write(FORCE, b'\x00')
    m.lyric_reloads = 0
    seen = m.tap_pill()
    expect(('navigator_back',) not in seen and LRC not in m.fs and m.lyric_reloads == 0 and m.u.mem_read(FORCE, 1)[0] == 0
           and m.mstr(M_LINE) == 'Storage unavailable' and m.mstr(M_PILL0) == 'Save Lyrics'
           and m.word(PSYMS['lst'] + 44) > under_before and m.frame() != before_fail,
           f'write failure recomputes layout and paints Storage unavailable (line={m.mstr(M_LINE)!r}, under={m.word(PSYMS["lst"] + 44)} vs {under_before})')
    m.fail = set()
    seen = m.tap_pill()
    expect(LRC in m.fs and m.fs[LRC].startswith(b'[ar:Queen]') and ('navigator_back',) in seen,
           'retrying lyrics save after clearing failure succeeds')
    m.destroy()

    # Missing candidate file -> opens preview without crashing, omits Save Lyrics pill, writes no .lrc
    m = LVOA(OA.Site())
    m.open_lyrics_tab()
    m.ready()
    del m.fs[OA.ART_DIR + '/l0.txt']
    m.tap_row(0)
    expect(m.mstr(M_TITLE) == 'I Want to Break Free' and 'Line one' not in (m.mstr(M_NOTES) or '')
           and not m.mstr(M_PILL0),
           f'missing lyrics candidate file renders no lyric lines and omits pill ({m.mstr(M_PILL0)!r})')
    expect(LRC not in m.fs, 'missing lyrics candidate file writes no .lrc')
    m.destroy()


def server_and_lifecycle_tests(ctx):
    """Server-track refusal, nothing-playing/empty-path refusal, Back close, destroy cleanup (idle, running,
    confirmations), park/wake rules, and concurrent podcast download safety."""
    expect = ctx.expect
    # 1. Server tracks (streamed and downloaded) refused cleanly by onlineart_can, onlineart_open, onlineart_open_lyrics
    for label, path in (
        ('streamed server track', 'http://nd.example:4533/rest/stream.view?id=t5&t=tok&s=salt'),
        ('downloaded server track', '/mnt/mmc/Subsonic/Karma Police.flac'),
    ):
        m = LVOA(OA.Site())
        m.sbtrack[-5] = 't5'
        m.play([m.record(album='OK Computer', artist='Radiohead', path=path, title='Karma Police', rid=-5)], 0)
        can = m.call(PSYMS['onlineart_can'], count=100000)
        r0 = m.open_track()
        r1 = m.open_lyrics_tab()
        expect(can == 0 and r0 == 0xffffffff and r1 == 0xffffffff
               and not windows(m.calls) and m.thread is None,
               f'{label}: refused cleanly (can={can}, open={r0:#x}, open_lyrics={r1:#x})')

    # Local track -> onlineart_can == 1; nothing playing / empty path -> refused
    m = LVOA(OA.Site())
    expect(m.call(PSYMS['onlineart_can'], count=100000) == 1, 'local track: onlineart_can == 1')
    m.setword(pod.DATA['PLAY_QUEUE'][0], 0)
    expect(m.call(PSYMS['onlineart_can'], count=100000) == 0 and m.open_track() == 0xffffffff
           and not windows(m.calls), 'nothing playing: refused')
    m.playing(path='')
    expect(m.call(PSYMS['onlineart_can'], count=100000) == 0 and m.open_track() == 0xffffffff
           and not windows(m.calls), 'empty path: refused')

    # 2. Back at mode 0 calls navigator_back; destroy cleans temp files, bitmaps, and allocations
    m = LVOA(OA.Site())
    m.open_track()
    m.ready()
    expect(m.call(PSYMS['lvoa_park'], count=100000) == 1, 'mode 0 idle allows parking')
    seen = m.back()
    expect(('navigator_back',) in seen, f'Back at mode 0 closes page ({seen})')
    m.destroy()
    expect(not m.bitmaps and not m.owned and m.word(PSYMS['lvoa']) == 0
           and not [p for p in m.fs if p.startswith((OA.ART_DIR + '/a', OA.ART_DIR + '/l'))],
           f'destroy idle frees bitmaps, allocs, state, and temp files (owned={list(m.owned.values())})')

    # 3. Destroy while worker is running cancels PN_K_ART; worker ends as PN_CANCELLED with 0 requests
    site = OA.Site()
    m = LVOA(site)
    m.open_track()
    th = m.thread
    m.destroy()
    expect(fn(m, 'pn_job_busy') == 1 and not m.bitmaps and not m.owned,
           'destroy while worker runs frees UI resources while worker winds down')
    m.thread = th
    m.work()
    expect(fn(m, 'pn_job_busy') == 0 and not site.reqs
           and fn(m, 'pn_art_state') == 3 and fn(m, 'pn_art_code') == OA.PN['CANCELLED'],
           f'cancelled worker stops with 0 requests and PN_CANCELLED (reqs={len(site.reqs)}, code={fn(m, "pn_art_code")})')

    # 4. Park blocked in mode 1 & mode 2; destroy from mode 1 drops full.jpg and frees full_px; mode 2 frees ly_text
    m = LVOA(OA.Site())
    m.open_track()
    m.ready()
    m.tap_tile(0)
    m.work()
    m.poll()
    expect(m.call(PSYMS['lvoa_park'], count=100000) == 0xffffffff, 'mode 1 blocks parking')
    m.destroy()
    expect(not m.bitmaps and not m.owned and f'{OA.ART_DIR}/full.jpg' not in m.fs,
           'destroy from cover confirm frees full_px and removes full.jpg')

    m = LVOA(OA.Site())
    m.open_lyrics_tab()
    m.ready()
    m.tap_row(0)
    expect(m.call(PSYMS['lvoa_park'], count=100000) == 0xffffffff, 'mode 2 blocks parking')
    m.destroy()
    expect(not m.bitmaps and not m.owned, 'destroy from lyrics preview frees ly_text and bitmaps')

    # 5. Concurrent podcast download runs undisturbed beside onlineart
    m = LVOA(OA.Site())
    m.thread = None
    expect(fn(m, 'pn_dl_add', m.cstr(PCN.ROOT_DIR), m.cstr('Show'), m.cstr('ep.mp3')) == 0
           and fn(m, 'pn_dl_running') == 1, 'podcast download started')
    dl = m.thread
    expect(m.open_track() == 0 and m.thread and m.thread[0] == PSYMS['pn_amain']
           and fn(m, 'pn_dl_running') == 1 and fn(m, 'pn_dl_waiting') == 1,
           'onlineart opens alongside active podcast download without disturbing it')
    m.ready()
    expect(fn(m, 'pn_job_busy') == 0 and fn(m, 'pn_dl_running') == 1,
           'download stays running after onlineart finishes')
    m.destroy()
    PCN.work(m, dl)
    expect(fn(m, 'pn_dl_running') == 0 and fn(m, 'pn_dl_waiting') == 0, 'download finishes cleanly afterward')


def artist_tests(ctx):
    """Artist Photo mode (onlineart_open_artist): blank refusal, Deezer + NetEase search, circular thumbnails,
    Use/Replace Photo saving to artists cache without touching covers/lyrics, empty_box error states & Try Again."""
    expect = ctx.expect
    d = json.loads(OA.data('deezer_artist.json'))['data']
    want = [d[0], d[1], d[4]]

    # 1. Blank name refused cleanly
    m = LVOA(OA.Site(**{OA.DEEZER_ARTIST: {'body': OA.data('deezer_artist.json')}}))
    expect(m.open_artist('  ') == 0xffffffff and not windows(m.calls) and m.thread is None,
           'blank artist name refused: no window, no worker')

    # 2. Opens cleanly even when a server track (or nothing) is playing
    m.sbtrack[1] = 'tr-1'
    m.play([m.record(album='A', artist='B', path='http://server/stream', title='T', rid=1)], 0)
    site = m.curl_site
    key = fn(m, 'ap_key', m.cstr('陈奕迅'))
    f168, f44, fpick = f'{OA.AP}/a{key:08x}-168.jpg', f'{OA.AP}/a{key:08x}-44.jpg', f'{OA.AP}/a{key:08x}.pick'
    r = m.open_artist('陈奕迅')
    expect(r == 0 and windows(m.calls) == ['m1plus_lvgl'] and m.thread and m.thread[0] == PSYMS['pn_amain'],
           f'onlineart_open_artist opens LVGL even with server track playing ({r})')
    expect(m.mstr(M_TITLE) == 'Artist Photo' and m.mstr(M_LINE) == '陈奕迅'
           and m.mstr(M_SEG0) is None and m.mword(M_SPIN) == 1 and m.mstr(M_EMPTY) == 'Searching…',
           f'Artist Photo header has artist name, no segmented control, Searching… ({m.mstr(M_TITLE)!r}, {m.mstr(M_LINE)!r})')
    m.ready()
    urls = site.urls()
    expect(urls[:2] == [OA.DEEZER_ARTIST + OA.enc('陈奕迅'), OA.NETEASE_ARTIST + OA.enc('陈奕迅')]
           and len(urls) == 5 and not any(u.startswith((OA.ITUNES, OA.LRCLIB, OA.DEEZER)) for u in urls),
           f'only Deezer + NetEase artist search + 3 thumbnails ({len(urls)} reqs)')
    expect(m.mword(M_SHAPE) == LVL_GRID and m.mword(M_COUNT) == 3, f'3 artist photos in grid ({m.mword(M_COUNT)})')
    # Circular mask (ap_circle): corner pixel of tile 0 is masked to dark canvas (0xff000000), center matches decoded JPEG
    box0 = m.item_box(0)
    center = m.px(box0[0] + TILE // 2, box0[1] + TILE // 2) if box0 else 0
    corner = m.px(box0[0] + 1, box0[1] + 1) if box0 else 0
    expect(box0 is not None and center == OA_CENTER_PX and corner == 0xff000000
           and f'{OA.ART_DIR}/a0.jpg' in m.jdecoded and f'file://{OA.ART_DIR}/a0.jpg' not in m.loads,
           f'artist photo thumbnail is circular-masked via direct libjpeg (center={center:#x}, corner={corner:#x}, want={OA_CENTER_PX:#x})')

    # 3. Tap photo 0 -> preview, nothing written before pill, Back writes nothing
    m.tap_tile(0)
    expect(m.mword(M_HEAD) == LVL_COVER and m.mstr(M_TITLE) == want[0]['name']
           and m.mstr(M_LINE) == 'Deezer' and m.thread and m.thread[0] == PSYMS['pn_kmain'],
           f'photo preview shows name and Deezer ({m.mstr(M_TITLE)!r}, {m.mstr(M_LINE)!r})')
    m.work()
    m.poll()
    expect(site.urls()[-1] == want[0]['picture_medium'].replace('250x250-', '500x500-')
           and m.mstr(M_PILL0) == 'Use This Photo'
           and not [p for p in m.fs if p.startswith((OA.AP, OA.COVERS))],
           '500px fetched, pill reads Use This Photo, NOTHING written before tap')
    seen = m.back()
    m.poll()
    expect(('navigator_back',) not in seen and m.mword(M_HEAD) == LVL_COMPACT
           and not [p for p in m.fs if p.startswith(OA.AP)],
           'Back from photo preview writes nothing')

    # 4. Tap Use This Photo -> writes artists cache + .pick + bumps ap_epoch, touches no album covers/lyrics
    m.tap_tile(0)
    m.work()
    m.poll()
    ep0 = fn(m, 'ap_epoch')
    m.tap_pill()
    expect(m.thread and m.thread[0] == PSYMS['pn_kmain'] and m.mstr(M_PILL0) == 'Saving…',
           'Use This Photo starts save and shows Saving…')
    m.work()
    expect(all(m.fs.get(p, b'')[:2] == b'\xff\xd8' for p in (f168, f44))
           and fpick in m.fs and fn(m, 'ap_epoch') == ep0 + 1,
           'artist -168/-44 JPEGs and .pick written, ap_epoch incremented')
    expect(not [p for p in m.fs if p.startswith(OA.COVERS)]
           and not [p for p in m.fs if p.endswith(('cover.jpg', 'folder.jpg', '.lrc'))],
           'album covers, folder cover, and .lrc untouched')
    m.poll()
    expect(m.mword(M_HEAD) == LVL_COMPACT and m.mword(M_SHAPE) == LVL_GRID, 'returns to grid after artist save')

    # 5. Re-open photo 1 -> Replace Photo; Back twice closes page
    m.tap_tile(1)
    m.work()
    m.poll()
    expect(m.mstr(M_PILL0) == 'Replace Photo' and m.mstr(M_TITLE) == want[1]['name'],
           f'existing artist .pick switches pill to Replace Photo ({m.mstr(M_PILL0)!r})')
    m.back()
    m.poll()
    seen = m.back()
    expect(('navigator_back',) in seen, 'Back from artist grid leaves page')
    m.destroy()

    # 6. NetEase artist photo shows NetEase source and fetches ?param=500y500
    ne = json.dumps({'result': {'artists': [
        {'name': '陈奕迅', 'fansSize': 9, 'img1v1Url': 'https://p1.music.126.net/k==/1.jpg', 'picUrl': None},
    ]}, 'code': 200}).encode()
    m = LVOA(OA.Site(**{OA.DEEZER_ARTIST: {'body': OA.data('deezer_artist.json')}, OA.NETEASE_ARTIST: {'body': ne}}))
    m.open_artist('陈奕迅')
    m.ready()
    expect(m.mword(M_COUNT) == 4, 'Deezer 3 + NetEase 1 = 4 photos')
    m.tap_tile(1)
    expect(m.mstr(M_TITLE) == '陈奕迅' and m.mstr(M_LINE) == 'NetEase',
           f'NetEase photo shows NetEase source ({m.mstr(M_LINE)!r})')
    m.work()
    m.poll()
    expect(m.curl_site.urls()[-1] == 'https://p1.music.126.net/k==/1.jpg?param=500y500'
           and m.mstr(M_PILL0) == 'Use This Photo',
           f'NetEase fetches 500px photo ({m.curl_site.urls()[-1]})')
    m.destroy()

    # 7. Artist empty_box states (No Photos Found, Photo Service Busy + empty_box Try Again pill)
    m = LVOA(OA.Site(**{OA.DEEZER_ARTIST: {'body': b'{"data":[],"total":0}'}}))
    m.open_artist('陈奕迅')
    m.ready()
    eb = m.eb()
    expect(eb and eb['title'] == 'No Photos Found' and eb['pill0'] is None,
           f'no photos uses empty_box without pill ({eb})')
    m.destroy()

    hits = []
    site_retry = OA.Site(**{
        OA.DEEZER_ARTIST: lambda u, o: (hits.append(u), BUSY if len(hits) == 1 else {'body': OA.data('deezer_artist.json')})[1],
        OA.NETEASE_ARTIST: BUSY,
    })
    m = LVOA(site_retry)
    m.open_artist('陈奕迅')
    m.ready()
    eb = m.eb()
    expect(eb and eb['title'] == 'Photo Service Busy' and eb['pill0'] == 'Try Again',
           f'both busy uses empty_box with Try Again pill ({eb})')
    m.tap_eb_pill()
    expect(m.thread and m.thread[0] == PSYMS['pn_amain'] and m.mword(M_SPIN) == 1,
           'tapping empty_box Try Again pill restarts artist search')
    m.ready()
    expect(len(hits) == 2 and m.mword(M_SHAPE) == LVL_GRID and m.mword(M_COUNT) == 3,
           f'artist retry succeeds and displays 3 photos (hits={len(hits)}, count={m.mword(M_COUNT)})')

    # 8. Failed artist save keeps preview with Storage unavailable and no .pick
    m.tap_tile(0)
    m.work()
    m.poll()
    m.fail = {('rename', f168)}
    m.tap_pill()
    m.work()
    m.poll()
    expect(m.mword(M_HEAD) == LVL_COVER and m.mstr(M_NOTES) == 'Storage unavailable'
           and m.mstr(M_PILL0) == 'Use This Photo' and fpick not in m.fs,
           f'failed artist save shows Storage unavailable, keeps pill, no .pick ({m.mstr(M_NOTES)!r})')
    m.destroy()

    # 9. Destroy while artist lookup is running cancels cleanly and allows reopening
    m = LVOA(OA.Site(**{OA.DEEZER_ARTIST: {'body': OA.data('deezer_artist.json')}}))
    m.open_artist('陈奕迅')
    th = m.thread
    m.destroy()
    expect(fn(m, 'pn_job_busy') == 1 and not m.bitmaps and not m.owned,
           'destroy during artist search frees UI resources')
    m.thread = th
    m.work()
    expect(fn(m, 'pn_job_busy') == 0 and fn(m, 'pn_art_code') == OA.PN['CANCELLED']
           and m.open_artist('陈奕迅') == 0,
           'cancelled artist worker finishes cleanly and page reopens')
    m.work()
    m.destroy()


SECTIONS = [
    open_and_tabs_tests,
    status_and_retry_tests,
    cover_save_tests,
    lyrics_save_tests,
    server_and_lifecycle_tests,
    artist_tests,
]
