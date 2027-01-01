"""LVGL Cover Flow (patch/lvcover.c, patch/lvgl/lvcf.c): portrait & landscape 3D carousel, Start At & saved position,
drag/rubber-band/fling/snap/tap, "..." menu & sort, Gaussian scrubber + bubble/counter, hardware volume buttons,
preparing screen, artist Cover Flow, and LVGL Now Playing over Cover Flow."""
import os, struct
from PIL import Image
from harness import *   # noqa: F401,F403

L = sibling('lvgl')
WIN, BIG = L.WIN, 200000000
XX = os.path.join(WORK, 'rootfs', 'release', 'assets', 'default', 'raw', 'images', 'xx')
LAND_FILE = '/mnt/data/m1plus/coverflow-landscape'
VOL_FILE = '/mnt/data/m1plus/coverflow-volume-keys'
START_FILE = '/mnt/data/m1plus/coverflow-start'
BAR_FILE = '/mnt/data/m1plus/coverflow-slider'
POS_FILE = '/mnt/mmc/.m1plus/coverflow-position'
BG_FILE = '/mnt/data/m1plus/appearance-background'


class LVCF(L.LVN):
    def __init__(self, albums=12, cached=True, land=False, volkeys=False, start=None, bar=None, light=False, pos=None):
        super().__init__(albums=albums)
        self.albums_n = albums
        self.class_lists[O['CLASS_ALBUMS']] = list(self.showlist)
        if not cached:
            for p in cache_paths(self, albums):
                self.present.discard(p); self.files.pop(p, None); self.images.pop('file://' + p, None)
        if land: self.fs[LAND_FILE] = b'1\n'
        if volkeys: self.fs[VOL_FILE] = b'1\n'
        if start is not None: self.fs[START_FILE] = f'{start}\n'.encode()
        if bar is not None: self.fs[BAR_FILE] = f'{bar}\n'.encode()
        if light: self.fs[BG_FILE] = b'2\n'
        if pos: self.fs[POS_FILE] = pos
        self.handlers.pop(PSYMS['coverflow_artist_page'], None)
        for n in ('cc_open_album', 'songs_open_artist', 'search_open_in', 'search_open', 'reset_poweroptions_timer'):
            if n in PSYMS: self.handlers[PSYMS[n]] = n
            elif n in pod.FUNCTIONS: self.handlers[pod.FUNCTIONS[n][2]] = n
        self.opened_albums, self.opened_songs, self.opened_search, self.power_resets = [], [], [], 0
        for p in os.listdir(XX):
            if p.startswith(('ah_nav_', 'pod_nav_', 'pod_ic_vs', 'p_default')) and p.endswith('.png'):
                with Image.open(os.path.join(XX, p)) as im: self.images.setdefault(p[:-4], (*im.size, im.convert('RGBA').tobytes()))

    def _hook(self, u, address, size, _):
        name = self.handlers.get(address, '')
        a0, a1, a2 = (u.reg_read(r) for r in (L.UC_MIPS_REG_A0, L.UC_MIPS_REG_A1, L.UC_MIPS_REG_A2))
        if name == 'cc_open_album':
            self.opened_albums.append((a0, a1, a2))
            u.reg_write(L.UC_MIPS_REG_V0, 0); u.reg_write(L.UC_MIPS_REG_PC, u.reg_read(L.UC_MIPS_REG_RA)); return
        if name == 'songs_open_artist':
            self.opened_songs.append((a0, a1))
            u.reg_write(L.UC_MIPS_REG_V0, 0); u.reg_write(L.UC_MIPS_REG_PC, u.reg_read(L.UC_MIPS_REG_RA)); return
        if name in ('search_open_in', 'search_open'):
            self.opened_search.append((name, a0))
            u.reg_write(L.UC_MIPS_REG_V0, 0); u.reg_write(L.UC_MIPS_REG_PC, u.reg_read(L.UC_MIPS_REG_RA)); return
        if name == 'reset_poweroptions_timer':
            self.power_resets += 1
            u.reg_write(L.UC_MIPS_REG_V0, 0); u.reg_write(L.UC_MIPS_REG_PC, u.reg_read(L.UC_MIPS_REG_RA)); return
        super()._hook(u, address, size, _)

    def open_cf(self):
        self.calls = []
        assert self.call(PSYMS['coverflow_open'], count=BIG) == 0
        opened = list(self.calls)
        self.settle()
        return opened

    def open_artist(self, names=('Miles Davis',), albums_for_artist=3):
        deq = self.new_deque([artist_rec(self, n, i + 1) for i, n in enumerate(names)])
        rows = [self.record(album=f'ArtAlb {i}', artist=names[0], path=f'/mnt/mmc/a/{i}/1.flac', rid=200 + i)
                for i in range(albums_for_artist)]
        all_card = self.record(album='All songs', artist=names[0], path='', rid=O['ID_ALL_SONGS'])
        self.class_lists[O['CLASS_ARTISTS']] = rows + [all_card]
        self.artist_albums[names[0]] = rows + [all_card]
        self.showlist = self.artist_albums
        for i in range(albums_for_artist):
            p = f'/mnt/mmc/a/{i}/1.flac'; self.present.add(p)
        self.calls = []
        assert self.call(PSYMS['coverflow_artist'], a0=deq, a1=0, a2=O['CLASS_ARTISTS'], count=BIG) == 0
        opened = list(self.calls)
        self.settle()
        return opened

    def cur_album(self):
        p = self.alloc(8)
        self.call(PSYMS['lvcf_pos'], a0=p, a1=0, count=100000)
        return struct.unpack('<i', self.u.mem_read(p, 4))[0]

    def send_key(self, ev, key):
        fn, cx = self.bound[(WIN, ev)]
        e = self.alloc(0x30); self.u.mem_write(e, bytes(0x30))
        self.setword(e, ev); self.setword(e + O['EV_KEY'], key)
        return self.call(fn, a0=cx, a1=e, count=500000)


def shelf_tests(ctx):
    """Main LVGL Cover Flow: opens in LVGL, Start At + saved position, drag/snap/tap, Light mode, empty & clean destroy."""
    expect = ctx.expect
    m = LVCF(albums=6)
    opened = m.open_cf()
    expect(('window_open', 'm1plus_lvgl') in opened and ('window_open', 'm1plus_cover') not in opened, f'coverflow_open uses LVGL ({opened})')
    # Navbar title ("Cover Flow") renders real glyphs (not missing-font tofu boxes)
    title_lit = sum(m.px(x, y) & 0xff > 0x60 for x in range(60, 180) for y in range(12, 38))
    expect(title_lit > 60, f'Cover Flow navbar title draws crisp glyphs ({title_lit})')
    expect(m.cur_album() == 0, f'starts on first album ({m.cur_album()})')
    # Tap right side cover -> snaps to album 1
    m.tap_at(270, 200); m.settle()
    expect(m.cur_album() == 1, f'side cover tap advances to album 1 ({m.cur_album()})')
    # Drag left across carousel -> moves forward
    m.swipe(250, 120, 6, y=200); m.settle()
    expect(m.cur_album() >= 2, f'horizontal drag moves shelf forward ({m.cur_album()})')
    # Tap centre cover -> opens album via cc_open_album
    at = m.cur_album()
    m.tap_at(160, 200); m.tick(4)
    expect(len(m.opened_albums) == 1 and m.opened_albums[0][2] == at, f'centre tap opens album {at} ({m.opened_albums})')
    # Real LVGL album open over Cover Flow, Back, then a SECOND open must still open LVGL album (not fall back to stock)
    m.handlers.pop(PSYMS['cc_open_album'], None)
    for round_i in (1, 2):
        alb_win = 0x24310000 + round_i * 0x1000
        m.windows['m1plus_lvgl'] = alb_win
        calls = m.tap_at(160, 200)
        m.settle()
        expect(('window_open', 'm1plus_lvgl') in calls and not any(c[0] == 'navigator_to_with_context' for c in calls),
               f'round {round_i}: centre tap opens LVGL album, not stock ({calls})')
        fn, cx = m.bound[(alb_win, O['EVT_DESTROY'])]
        m.call(fn, a0=cx, a1=0, count=L.BIG); m.top_main = L.WIN; m.settle(); m.tick(10)
        expect(m.call(PSYMS['lvd_shown'], count=50000) == 0, f'round {round_i}: waking Cover Flow clears det.up')
    # Destroy saves position, writes log (when /mnt/mmc/m1plus-log opts in), and frees all bitmaps
    m.present.add('/mnt/mmc/m1plus-log')
    m.destroy()
    expect(POS_FILE in m.fs and len(m.fs[POS_FILE].strip()) == 8, f'destroy saves coverflow-position ({m.fs.get(POS_FILE)})')
    expect('== LVGL Cover Flow,' in m.fs.get(L.LOG, b'').decode(), 'destroy writes LVGL Cover Flow log')
    expect(not m.bitmaps, f'destroy frees all bitmaps ({m.bitmaps})')
    # Saved position is restored on next open (Start At = Last Position)
    saved = m.fs[POS_FILE]
    m2 = LVCF(albums=6, start=1, pos=saved)
    m2.open_cf()
    expect(m2.cur_album() == at, f'Start At Last Position restores album {at} ({m2.cur_album()})')
    # Start At = First Album ignores saved position
    m3 = LVCF(albums=6, start=2, pos=saved)
    m3.open_cf()
    expect(m3.cur_album() == 0, f'Start At First Album opens on 0 ({m3.cur_album()})')
    # Light mode renders white canvas cleanly
    ml = LVCF(albums=4, light=True)
    ml.open_cf()
    expect((ml.px(5, 60) & 0xffffff) == 0xffffff, f'Light mode paints white canvas ({ml.px(5, 60):#x})')
    ml.destroy(); expect(not ml.bitmaps, 'Light mode frees bitmaps')
    # Empty library shows status message without crashing
    me = LVCF(albums=0)
    me.open_cf()
    expect(me.cur_album() == 0, 'empty library opens safely')
    me.destroy(); expect(not me.bitmaps, 'empty destroy frees bitmaps')
    # Stationary burst decode & 12-slot cache pool: first stationary tick decodes multiple covers (LCF_BURST=3),
    # and stepping forward 5 albums and back 5 albums (exceeding old 9-slot capacity) reuses cached slots.
    mb = LVCF(albums=14)
    mb.calls = []
    assert mb.call(PSYMS['coverflow_open'], count=BIG) == 0
    loads_open = [c[1] for c in mb.calls if c[0] == 'widget_load_image' and str(c[1]).startswith('file://')]
    mb.calls = []
    mb.tick(1)
    loads_t1 = [c[1] for c in mb.calls if c[0] == 'widget_load_image' and str(c[1]).startswith('file://')]
    expect(len(loads_open) == 1 and len(loads_t1) == 3,
           f'Cover Flow decodes centre on open (1) and bursts 3 neighbours on first stationary tick ({len(loads_open)}, {len(loads_t1)})')
    mb.settle()
    for _ in range(5):
        mb.tap_at(270, 200); mb.settle()
    before_back = len([u for u in mb.loads if str(u).startswith('file://')])
    for _ in range(5):
        mb.tap_at(50, 200); mb.settle()
    after_back = len([u for u in mb.loads if str(u).startswith('file://')])
    expect(after_back == before_back,
           f'12-slot texture ring retains albums 0..9 across 5-step round trip ({after_back - before_back} reloads)')
    mb.destroy(); expect(not mb.bitmaps, 'burst test frees bitmaps')


def menu_scrubber_volkey_tests(ctx):
    """'...' menu (Search Albums, Playing Album, Sort), Gaussian scrubber, and hardware volume buttons."""
    expect = ctx.expect
    m = LVCF(albums=14, volkeys=True)
    m.open_cf()
    # Open "..." menu at NAV_VIEW_X (214..260, y=25)
    m.tap_at(236, 25); m.tick(10)
    rows = L.menu(m)
    expect(rows[:2] == ['Search Albums', 'Playing Album'] and 'Title' in rows and 'Year' in rows, f'"..." menu rows ({rows})')
    # Pick Search Albums
    L.pick(m, 'Search Albums'); m.settle()
    expect(m.opened_search and m.opened_search[-1] == ('search_open_in', 2), f'Search Albums opens scoped search ({m.opened_search})')
    # Pick Title again -> reverses sort order while keeping same album centred (0 -> 13)
    m.tap_at(236, 25); m.tick(10); L.pick(m, 'Title'); m.settle()
    expect(m.cur_album() == 13, f'reversing Title keeps Album 0 centred at end ({m.cur_album()})')
    # Reverse back to A-Z
    m.tap_at(236, 25); m.tick(10); L.pick(m, 'Title'); m.settle()
    expect(m.cur_album() == 0, f'toggling Title back restores index 0 ({m.cur_album()})')
    # Playing Album jumps to album 5
    m.songs = [m.showlist[5]]; m.play([m.showlist[5]], 0); m.reports(0)
    m.tap_at(236, 25); m.tick(10); L.pick(m, 'Playing Album'); m.settle()
    expect(m.cur_album() == 5, f'Playing Album jumps to 5 ({m.cur_album()})')
    # Scrubber drag jumps near end and clears BEFORE_PRESS_Y
    before_y = pod.DATA['BEFORE_PRESS_Y'][0]
    m.setword(before_y, 460)
    m.point('down', 270, O['CF_SCRUB_Y'] + 30); m.tick(3)
    expect(m.word(before_y) == 0, 'scrubber press clears BEFORE_PRESS_Y')
    expect(m.cur_album() >= 11, f'scrubber down jumps near end ({m.cur_album()})')
    m.point('move', 50, O['CF_SCRUB_Y'] + 30); m.tick(3)
    expect(m.cur_album() <= 2, f'scrubber move jumps near start ({m.cur_album()})')
    m.point('up', 50, O['CF_SCRUB_Y'] + 30); m.settle()
    # Hardware volume buttons: VOL_DOWN steps +1 right, VOL_UP steps -1 left
    before = m.cur_album()
    r1 = m.send_key(O['EVT_KEY_DOWN'], O['KEY_VOL_DOWN'])
    r2 = m.send_key(O['EVT_KEY_UP'], O['KEY_VOL_DOWN'])
    m.settle()
    expect(r1 == O['RET_STOP'] and r2 == O['RET_STOP'] and m.cur_album() == before + 1 and m.power_resets >= 1,
           f'VOL_DOWN advances one album ({before} -> {m.cur_album()}, ret={r1}/{r2})')
    m.send_key(O['EVT_KEY_DOWN'], O['KEY_VOL_UP']); m.send_key(O['EVT_KEY_UP'], O['KEY_VOL_UP']); m.settle()
    expect(m.cur_album() == before, f'VOL_UP steps back ({m.cur_album()})')
    # Navbar Now Playing button opens LVGL Now Playing right over Cover Flow
    m.tap_at(290, 25); m.settle()
    expect(m.call(PSYMS['lvp_on'], count=1000) == 1, 'Now Playing button opens LVGL Now Playing over Cover Flow')
    m.destroy(); expect(not m.bitmaps, 'destroy with Now Playing open frees bitmaps')


def landscape_and_artist_tests(ctx):
    """Landscape rotated shelf/scrubber/drag and artist-scoped Cover Flow (Songs toggle, All albums card, artist_page)."""
    expect = ctx.expect
    # Landscape mode
    ml = LVCF(albums=14, land=True)
    ml.open_cf()
    expect(ml.cur_album() == 0, 'landscape opens on 0')
    # Landscape scrubber runs vertically along left edge (x < 40, y = 50..450)
    press_y = pod.DATA['PRESSDOWN_Y'][0]
    ml.setword(press_y, 60)
    ml.point('down', 20, O['CFL_Y'] + 350); ml.tick(3)
    expect(ml.cur_album() >= 11, f'landscape scrubber down jumps near end ({ml.cur_album()})')
    ml.point('move', 20, O['CFL_Y'] + 60); ml.tick(3)
    expect(ml.word(press_y) == 480 and ml.cur_album() <= 2, f'landscape scrubber sets PRESSDOWN_Y and scrubs ({ml.cur_album()})')
    ml.point('up', 20, O['CFL_Y'] + 60); ml.settle()
    # Tap side cover in landscape (along y axis: y > 50 + 200 + 84)
    before = ml.cur_album()
    ml.tap_at(180, O['CFL_Y'] + 340); ml.settle()
    expect(ml.cur_album() > before, f'landscape side tap advances ({before} -> {ml.cur_album()})')
    ml.destroy(); expect(not ml.bitmaps, 'landscape destroy frees bitmaps')
    # Artist Cover Flow (uncached covers -> opens on Preparing screen; Back cancels into Covers)
    ma = LVCF(albums=4)
    ma.open_artist(names=('Miles Davis',), albums_for_artist=3)
    expect(ma.call(PSYMS['coverflow_artist_page'], count=10000) == WIN, 'coverflow_artist_page returns LVGL artist window')
    calls = ma.tap_at(30, 25); ma.settle()
    expect('navigator_back' not in [c[0] for c in calls], 'Back on Preparing cancels into Covers instead of leaving')
    # Navbar Songs button at NAV_VIEW_X opens songs_open_artist
    ma.tap_at(236, 25); ma.tick(4)
    expect(len(ma.opened_songs) == 1, f'Songs button opens songs_open_artist ({ma.opened_songs})')
    # Back button on Covers leaves artist Cover Flow
    calls = ma.tap_at(30, 25)
    expect('navigator_back' in [c[0] for c in calls], f'Back leaves artist Cover Flow ({calls})')
    ma.destroy()
    expect(ma.call(PSYMS['coverflow_artist_page'], count=10000) == 0 and not ma.bitmaps, 'destroyed artist Cover Flow clears artist_page and bitmaps')


def scrub_sort_tests(ctx):
    """Changing sort order clears cached scrub bubble so scrubbing never shows a stale letter."""
    expect = ctx.expect
    m = LVCF(albums=14)
    m.open_cf()
    # Read lcf.m.bub pointer from cfv.m (first word of cfv is const lvcf_model *m; bub is word 12 in lvcf_model)
    def model_bub():
        mp = m.word(PSYMS['cfv'])
        p = m.word(mp + 48)
        return m.read_cstr(p) if p else ''
    # 1. Scrub at the right end in Title sort -> bubble shows 'N' (last of A00..N13)
    m.point('down', 300, O['CF_SCRUB_Y'] + 30); m.tick(4)
    first_bub = model_bub()
    expect(first_bub == 'N', f'Title sort scrub bubble shows N ({first_bub!r})')
    m.point('up', 300, O['CF_SCRUB_Y'] + 30); m.tick(2)
    # 2. Switch to Recently Added (which has NO scrub bubble) while fade is still fresh
    m.tap_at(236, 25); m.tick(10); L.pick(m, 'Recently Added'); m.settle()
    # Scrubbing under Recently Added must have empty bubble and never render stale 'N'
    m.glyphs.clear()
    m.point('down', 300, O['CF_SCRUB_Y'] + 30); m.tick(4)
    bub_recent = model_bub()
    bub_glyphs = {ch for ch, px in m.glyphs if px == O['SG_BUBBLE_PX']}
    expect(bub_recent == '' and not bub_glyphs,
           f'Recently Added scrub shows no stale bubble (bub={bub_recent!r}, glyphs={bub_glyphs})')
    m.point('up', 300, O['CF_SCRUB_Y'] + 30); m.settle()
    # 3. Switch to Title sort (A-Z), scrub at left end ('A'), release, flip to Title Z-A, scrub at left end -> must show 'N', never flash 'A' on frame 0
    m.tap_at(236, 25); m.tick(10); L.pick(m, 'Title'); m.settle()
    m.point('down', 20, O['CF_SCRUB_Y'] + 30); m.tick(4)
    expect(model_bub() == 'A', f'Title A-Z start scrub shows A ({model_bub()!r})')
    m.point('up', 20, O['CF_SCRUB_Y'] + 30); m.settle()
    # Toggle Title -> Z-A; at left end of scrubber album 0 is now 'N13' ('N'), NOT 'A'
    m.tap_at(236, 25); m.tick(10); L.pick(m, 'Title'); m.settle()
    m.glyphs.clear()
    m.point('down', 20, O['CF_SCRUB_Y'] + 30); m.tick(1)
    frame0_glyphs = {ch for ch, px in m.glyphs if px == O['SG_BUBBLE_PX']}
    m.tick(4)
    expect(ord('A') not in frame0_glyphs and model_bub() == 'N',
           f'after sort flip, frame 0 never flashes old A and scrub shows N (frame0={frame0_glyphs}, bub={model_bub()!r})')
    m.point('up', 20, O['CF_SCRUB_Y'] + 30); m.settle()
    # 4. Scrub bubble uses 2x2 blur (never full-res lv_draw_sw_blur) and caches while album is stationary at full bloom
    m.watch[PSYMS['lvu_blur_2x']] = 'lvu_blur_2x'
    m.watch[PSYMS['lv_draw_sw_blur']] = 'lv_draw_sw_blur'
    scrub_2x = scrub_full = 0
    m.point('down', 40, O['CF_SCRUB_Y'] + 30)
    for _ in range(15):   # bloom to scrub_pop == 256
        m.tick(1)
        scrub_2x += sum(1 for c in m.calls if c[0] == 'lvu_blur_2x')
        scrub_full += sum(1 for c in m.calls if c[0] == 'lv_draw_sw_blur')
    for x in (100, 180, 260):
        m.point('move', x, O['CF_SCRUB_Y'] + 30); m.tick(2)
        scrub_2x += sum(1 for c in m.calls if c[0] == 'lvu_blur_2x')
        scrub_full += sum(1 for c in m.calls if c[0] == 'lv_draw_sw_blur')
    expect(scrub_2x > 0 and scrub_full == 0,
           f'portrait scrub bubble uses lvu_blur_2x with zero full-res blur (2x={scrub_2x}, full={scrub_full})')
    # Small move within the same album reuses the cached bubble backdrop (zero blur)
    cur = m.cur_album()
    m.tick(4)
    same_2x = same_full = 0
    m.point('move', 262, O['CF_SCRUB_Y'] + 30)
    for _ in range(4):
        m.tick(1)
        same_2x += sum(1 for c in m.calls if c[0] == 'lvu_blur_2x')
        same_full += sum(1 for c in m.calls if c[0] == 'lv_draw_sw_blur')
    expect(m.cur_album() == cur and same_2x == 0 and same_full == 0,
           f'stationary album scrub reuses cached bubble glass (cur={cur}/{m.cur_album()}, 2x={same_2x}, full={same_full})')
    m.point('up', 262, O['CF_SCRUB_Y'] + 30)
    for _ in range(3):   # partial fade-out overwrites bub_buf with uncomposited blur
        m.tick(1)
        scrub_full += sum(1 for c in m.calls if c[0] == 'lv_draw_sw_blur')
    # Re-pressing on the same album must NOT reuse the uncomposited fade-out blur once pop reaches 256
    m.point('down', 262, O['CF_SCRUB_Y'] + 30)
    for _ in range(15):
        m.tick(1)
        scrub_full += sum(1 for c in m.calls if c[0] == 'lv_draw_sw_blur')
    re_bloom = m.frame()
    m.call(PSYMS['lvcf_redraw'], count=BIG); m.tick(1)
    expect(re_bloom == m.frame(), 're-pressing scrubber on same album keeps composited bubble glass (not raw blur)')
    m.point('up', 262, O['CF_SCRUB_Y'] + 30)
    for _ in range(20):
        m.tick(1)
        scrub_full += sum(1 for c in m.calls if c[0] == 'lv_draw_sw_blur')
    expect(scrub_full == 0, f'scrub bubble fade-out uses zero full-res blur (full={scrub_full})')
    m.destroy()
    expect(not m.owned, f'closing Cover Flow frees scrub bubble glass buffer ({list(m.owned.values())})')


SECTIONS = [shelf_tests, menu_scrubber_volkey_tests, landscape_and_artist_tests, scrub_sort_tests]
