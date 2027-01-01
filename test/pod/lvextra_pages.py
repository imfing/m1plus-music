"""LVGL extra card pages (patch/lvextra_pages.c, patch/lvgl/lvcard_extra.c):
   Battery History (Since Last Charge summary, 48-bar level chart with live inspection,
   24-bar activity chart, bh_seq polling), Playlist Cover (progressive 6-style grid,
   plc_set persistence, Name on Cover switch), Lock Screen Wallpaper (3-column portrait
   grid, SCREENSAVERPATH persistence, Add Your Own Pictures reader), and reusable
   scrollable Text Reader (multi-paragraph chunking & mono mode)."""
import os
import struct
from PIL import Image
from harness import *   # noqa: F401,F403
import pod, pod_i18n

L = sibling('lvgl')
D = pod.DATA
BIG = 200000000
XX = os.path.join(WORK, 'rootfs', 'release', 'assets', 'default', 'raw', 'images', 'xx')
BG_FILE = '/mnt/data/m1plus/appearance-background'
BH_FILE = '/mnt/data/m1plus/battery-history'
BH_STATUS = '/sys/class/power_supply/battery/status'
BH_GAUGE = '/sys/class/power_supply/battery/capacity'
PLC_FILE = '/mnt/mmc/.m1plus/playlist-covers'
LOCK_PICTURE = D['LOCK_PICTURE'][0]
LOCK_LIST = D['LOCK_LIST'][0]
LW_DEFAULT = 'screensaver_default'
LW_DIR = '/mnt/mmc/lockscreenimage/'
T0 = 1800000000


class LVEX(L.LVN):
    def __init__(self, light=False, wallpapers=(), chosen=LW_DEFAULT):
        super().__init__(albums=4)
        self.wall = T0
        self.clock_ids = {1: 1000, 7: 1000}
        self.card_mounted = True
        self.dirs.update({'/mnt/mmc', '/mnt/mmc/.m1plus', '/mnt/data/m1plus'})
        self.ops = []
        self.wallpapers = list(wallpapers)
        self.list_h = self.new_deque()
        self.setword(LOCK_LIST, self.list_h)
        self.set_picture(chosen)
        if light:
            self.fs[BG_FILE] = b'2\n'
        for p in os.listdir(XX):
            if p.startswith(('ah_nav_', 'pod_c', 'pod_es_', 'p_default')) and p.endswith('.png'):
                with Image.open(os.path.join(XX, p)) as im:
                    self.images.setdefault(p[:-4], (*im.size, im.convert('RGBA').tobytes()))
        # Provide synthetic portrait images for default & custom wallpapers
        self.images.setdefault(LW_DEFAULT, (64, 96, bytes([40, 80, 140, 255] * (64 * 96))))
        for idx, path in enumerate(self.wallpapers):
            rgb = [60 + idx * 40, 120, 180 - idx * 30, 255]
            self.images[f'file://{path}'] = (64, 96, bytes(rgb * (64 * 96)))
            self.fs[path] = b'wp'

    def set_picture(self, s):
        self.u.mem_write(LOCK_PICTURE, bytes(256))
        self.u.mem_write(LOCK_PICTURE, s.encode())

    def picture(self):
        return self.read_cstr(LOCK_PICTURE)

    def _hook(self, u, address, size, _):
        name = self.handlers.get(address, '')
        a0, a1, a2, a3 = (u.reg_read(r) for r in (L.UC_MIPS_REG_A0, L.UC_MIPS_REG_A1, L.UC_MIPS_REG_A2, L.UC_MIPS_REG_A3))
        if name == 'get_screensaver_image':
            self.ops.append(('get_screensaver_image',))
            self.deques[self.list_h] = [self.cstr(LW_DEFAULT)] + [self.cstr(p) for p in self.wallpapers[:5]]
            u.reg_write(L.UC_MIPS_REG_V0, 0); u.reg_write(L.UC_MIPS_REG_PC, u.reg_read(L.UC_MIPS_REG_RA)); return
        if name == 'toolsWriteConfig':
            self.ops.append(('toolsWriteConfig', self.read_cstr(a0), self.read_cstr(a1), self.read_cstr(a2), self.read_cstr(a3)))
            u.reg_write(L.UC_MIPS_REG_V0, 0); u.reg_write(L.UC_MIPS_REG_PC, u.reg_read(L.UC_MIPS_REG_RA)); return
        if name == 'window_open':
            self.ops.append(('window_open', self.read_cstr(a0)))
        super()._hook(u, address, size, _)

    def bh_step(self, dt, lit=True, play=0, status=b'Discharging\n', gauge=80):
        self.wall += dt
        self.us += dt * 1000000
        self.clock_ids[1] += dt
        self.clock_ids[7] += dt
        self.screen(lit)
        self.play_status = play
        self.fs[BH_STATUS] = status
        self.fs[BH_GAUGE] = f'{gauge}\n'.encode()
        self.call(PSYMS['bh_sample'], count=4000000)


def bh_tests(ctx):
    """lvbh_open: off->on toggle, Since Last Charge summary card, 48-bar level inspection, 24-bar activity & bh_seq polling."""
    expect = ctx.expect
    # 1. Start with Battery History OFF -> toggle ON persists setting
    m = LVEX()
    r = m.call(PSYMS['lvbh_open'], count=BIG)
    m.settle()
    expect(r == 0 and ('window_open', 'm1plus_lvgl') in m.ops, f'lvbh_open opens in LVGL ({r}, {m.ops[:4]})')
    expect(m.fs.get(BH_FILE) != b'1\n', 'Battery History starts off')
    # Tap switch row (collapsed large_title=1 -> y = 60 + 26 = 86)
    m.tap_at(160, 86); m.tick(14)
    expect(m.fs.get(BH_FILE) == b'1\n', f'tapping switch enables Battery History ({m.fs.get(BH_FILE)})')
    m.destroy()
    expect(not m.bitmaps, f'destroy frees all bitmaps ({m.bitmaps})')

    # 2. Populate closed buckets (without unplug_at first so Level chart is immediately visible on screen)
    m = LVEX()
    m.fs[BH_FILE] = b'1\n'
    m.call(PSYMS['bh_poll'], count=4000000)
    m.bh_step(0, lit=True, status=b'Charging\n', gauge=70)
    for k in range(1, 10):
        m.bh_step(300, lit=(k % 2 == 0), play=(1 if k % 2 else 0), status=b'Charging\n', gauge=70 + k * 2)
    m.screen(True)
    r = m.call(PSYMS['lvbh_open'], count=BIG)
    m.settle()
    expect(r == 0, 'lvbh_open with charging buckets opens cleanly')
    # Level chart card sits around y=240..395 when has_sum==0; press on a bar inspects it
    before = m.frame()
    m.point('down', 180, 310); m.tick(3)
    inspected = m.frame()
    expect(inspected != before, 'pressing on 48-bar level chart highlights bar and shows readout')
    m.point('up', 180, 310); m.settle()
    expect(m.frame() == before, 'releasing level chart clears inspection overlay')
    # Polling bh_seq() in work(): take a new sample after unplugging so Since Last Charge appears
    m.bh_step(300, lit=True, status=b'Discharging\n', gauge=86)
    m.bh_step(300, lit=False, play=1, status=b'Discharging\n', gauge=84)
    m.screen(True)
    m.tick(4)
    after_unplug = m.frame()
    expect(after_unplug != before, 'work() polls bh_seq() and renders Since Last Charge summary card')
    # Regression T13: Activity chart y-axis labels (60m / 30m) use TR("%dm")
    bh_rows = _lvc_rows(m, PSYMS['lvbh'] + 4)
    ibuf = m.alloc(64)
    act_ptr = 0
    for idx in range(len(bh_rows)):
        m.u.mem_write(ibuf, bytes(64))
        m.call(m.word(PSYMS['lvbh'] + 4 + 20), a0=idx, a1=ibuf, count=2000000)
        if m.u.mem_read(ibuf, 1)[0] == 12 and m.u.mem_read(ibuf + 1, 1)[0] == 3:  # LVC_CUSTOM, LVC_CUST_BHACT
            act_ptr = m.word(ibuf + 48)
    expect(act_ptr != 0, f'found LVC_CUST_BHACT data struct ({act_ptr:#x})')
    # lvc_bhact_data: scr_on[24] (48B) + play_off[24] (48B) + hour_lab[4] (16B) = 112 -> y_lab[2] at 112, 116
    y60 = undo(m.read_cstr(m.word(act_ptr + 112)))
    y30 = undo(m.read_cstr(m.word(act_ptr + 116)))
    expect(y60 == '60m' and y30 == '30m', f'English Battery History activity y-axis labels ({y60!r}, {y30!r})')
    m.destroy()
    expect(not m.bitmaps, f'bh data destroy frees all bitmaps ({m.bitmaps})')


def plcover_tests(ctx):
    """lvplcover_open: progressive 6-style thumbnails, tap persists via plc_set, Name on Cover toggle & Albums reset."""
    expect = ctx.expect
    m = LVEX()
    keys = m.alloc(16)
    for k in range(4):
        m.setword(keys + 4 * k, 0x1000 + k)
    r = m.call(PSYMS['lvplcover_open'], a0=7, a1=m.cstr('Road Trip'), a2=keys, a3=4, count=BIG)
    expect(r == 0 and ('window_open', 'm1plus_lvgl') in m.ops, f'lvplcover_open opens in LVGL ({r})')
    f0 = m.frame()
    # Drive progressive work() ticks to collect tones and generate all 6 thumbnails
    m.tick(18)
    m.settle()
    f1 = m.frame()
    expect(f1 != f0, 'progressive work() renders playlist cover thumbnails')

    # Tap style 2 (Mesh: row 0, col 2 -> x=258, y=114)
    m.tap_at(258, 114); m.settle()
    raw = m.fs.get(PLC_FILE, b'').decode('utf-8', 'replace')
    expect('Road Trip' in raw and '\t2\t' in raw, f'tapping Mesh thumbnail persists style 2 ({raw!r})')

    # Tap Name on Cover switch (item 2 -> y = 50 + 10 + 252 + 16 + 26 = 354)
    m.tap_at(160, 354); m.tick(14)
    raw2 = m.fs.get(PLC_FILE, b'').decode('utf-8', 'replace')
    expect(raw2 != raw, f'tapping Name on Cover updates PLC_FLAG_NAME ({raw2!r})')

    # Tap style 0 (Albums: row 0, col 0 -> x=62, y=114) -> removes entry & dims switch
    m.tap_at(62, 114); m.settle()
    raw3 = m.fs.get(PLC_FILE, b'').decode('utf-8', 'replace')
    expect('Road Trip' not in raw3, f'tapping Albums removes stored cover entry ({raw3!r})')
    # Tapping dimmed Name on Cover switch while on Albums does nothing
    m.tap_at(160, 354); m.settle()
    expect(m.fs.get(PLC_FILE, b'').decode('utf-8', 'replace') == raw3, 'Name on Cover switch is insensitive on Albums')
    m.destroy()
    expect(not m.bitmaps, f'plcover destroy frees all bitmaps ({m.bitmaps})')


def lockwp_tests(ctx):
    """lvlockwp_open: lists wallpapers, decodes portrait thumbnails, persists SCREENSAVERPATH, opens Custom Wallpaper text."""
    expect = ctx.expect
    wps = [LW_DIR + 'one.jpg', LW_DIR + 'two.png']
    m = LVEX(wallpapers=wps, chosen=LW_DEFAULT)
    import io
    buf = io.BytesIO()
    Image.new('RGB', (320, 480), (40, 120, 200)).save(buf, 'JPEG', quality=90)
    raw_jpg = buf.getvalue()
    m.fs[wps[0]] = raw_jpg
    m.contents = {wps[0]: raw_jpg}
    # Observe libjpeg DCT scale directly on jpeg_start_decompress
    jscales = []
    orig_lw = m._hook
    def lw_hook(u, address, size, data):
        if m.handlers.get(address) == 'jpeg_start_decompress':
            c = u.reg_read(L.UC_MIPS_REG_A0)
            jscales.append((m.word(c + 0x30), m.word(c + 0x34)))
        return orig_lw(u, address, size, data)
    m._hook = lw_hook
    m.calls = []
    r = m.call(PSYMS['lvlockwp_open'], count=BIG)
    # Non-blocking first frame: lvlw_begin must not decode any thumbnail before lvlw_work() runs
    open_loads = [c for c in m.calls if c[0] == 'widget_load_image' and c[1] in (LW_DEFAULT, 'file://' + wps[0])]
    expect(r == 0 and ('get_screensaver_image',) in m.ops and not open_loads and not jscales,
           f'lvlockwp_open is non-blocking on frame 0 ({r}, loads={open_loads}, jscales={jscales})')
    all_calls = []
    for _ in range(12):
        m.tick(1)
        all_calls += m.calls
    jpg_widget_loads = [c for c in all_calls if c[0] == 'widget_load_image' and c[1] == 'file://' + wps[0]]
    expect((1, 2) in jscales and not jpg_widget_loads,
           f'320x480 JPEG wallpaper uses libjpeg DCT 1/2 scaling without widget_load_image ({jscales}, {jpg_widget_loads})')
    expect(any(c[0] == 'widget_load_image' and c[1] == 'file://' + wps[1] for c in all_calls),
           'PNG wallpaper falls back cleanly to widget_load_image')
    px1 = m.px(160, 136)
    expect(abs((px1 & 0xff) - 40) <= 6 and abs(((px1 >> 8) & 0xff) - 120) <= 6 and abs(((px1 >> 16) & 0xff) - 200) <= 6,
           f'DCT-decoded JPEG wallpaper thumbnail renders accurately ({px1:#x})')
    m._hook = orig_lw
    # Tap cell 1 (second wallpaper: row 0, col 1 -> x=160, y=136)
    m.ops = []
    m.tap_at(160, 136); m.settle()
    expect(m.picture() == wps[0] and ('toolsWriteConfig', '/mnt/data/config.ini', 'SYSSET', 'SCREENSAVERPATH', wps[0]) in m.ops,
           f'tapping wallpaper 1 updates LOCK_PICTURE and persists SCREENSAVERPATH ({m.picture()!r}, {m.ops})')

    # Tap "Add Your Own Pictures" row (y = 50 + 10 + 152 + 16 + 26 = 254) -> pushes lvtext_open in a 2nd LVGL window
    OVER = L.WIN + 0x1000
    m.windows['m1plus_lvgl'] = OVER
    before_row = m.frame()
    m.tap_at(160, 254); m.top_main = OVER; m.settle()
    expect(m.frame() != before_row, 'tapping Add Your Own Pictures opens LVGL text reader')
    # Back closes text reader overlay; destroy overlay then underlying wallpaper window
    calls = m.tap_at(30, 25)
    expect('navigator_back' in [c[0] for c in calls], f'Back closes text reader overlay ({calls})')
    fn, cx = m.bound[(OVER, O['EVT_DESTROY'])]
    m.call(fn, a0=cx, a1=0, count=20000000)
    m.top_main = L.WIN
    m.destroy()
    expect(not m.bitmaps, f'lockwp destroy frees all bitmaps ({m.bitmaps})')


def text_tests(ctx):
    """lvtext_open: chunks arbitrary multi-paragraph text, supports mono mode and Light mode, tears down cleanly."""
    expect = ctx.expect
    body = '\n\n'.join(f'Paragraph {i}: ' + ('Long scrollable release notes text. ' * 8) for i in range(1, 12))
    m = LVEX()
    r = m.call(PSYMS['lvtext_open'], a0=m.cstr('Release Notes'), a1=m.cstr('Version 2.0.0'), a2=m.cstr(body), a3=0, count=BIG)
    m.settle()
    expect(r == 0 and ('window_open', 'm1plus_lvgl') in m.ops, f'lvtext_open opens in LVGL ({r})')
    top = m.frame()
    # Drag up to scroll through chunked text
    m.point('down', 160, 360); m.tick(2)
    m.point('move', 160, 180); m.tick(2)
    m.point('up', 160, 180); m.settle()
    expect(m.frame() != top, 'multi-paragraph chunked text scrolls smoothly')
    calls = m.tap_at(30, 25)
    expect('navigator_back' in [c[0] for c in calls], f'Back closes text reader ({calls})')
    m.destroy()
    expect(not m.bitmaps, f'text reader destroy frees all bitmaps ({m.bitmaps})')

    # Mono mode in Light theme
    ml = LVEX(light=True)
    r = ml.call(PSYMS['lvtext_open'], a0=ml.cstr('View Log'), a1=ml.cstr(''), a2=ml.cstr('line 1\nline 2\nline 3\n'), a3=1, count=BIG)
    ml.settle()
    expect(r == 0 and (ml.px(2, 60) & 0xffffff) == 0xf7f2f2, f'mono Light mode text reader renders ({r}, {ml.px(2, 60):#x})')
    ml.destroy()
    expect(not ml.bitmaps, 'mono Light text reader destroys cleanly')

    # Card Script Log (flags=3: mono + tail): >156 chunks preserves the newest entries including the final error
    long_log = '\n\n'.join(f'step {i}: running task' for i in range(220)) + '\n\nFINAL_ERROR_LINE\n'
    mt = LVEX()
    r = mt.call(PSYMS['lvtext_open'], a0=mt.cstr('Card Script Log'), a1=mt.cstr(''), a2=mt.cstr(long_log), a3=3, count=BIG)
    mt.settle()
    rows = _lvc_rows(mt, PSYMS['lvtx'] + 4)
    expect(r == 0 and len(rows) == 156 and 'FINAL_ERROR_LINE' in rows[-1][4],
           f'tail log keeps newest 156 chunks including final error (n={len(rows)}, last={rows[-1][4] if rows else ""!r})')
    mt.destroy()
    expect(not mt.bitmaps, 'tail log reader destroys cleanly')


def _lvc_rows(m, model_addr):
    """Read (kind, tail, flags, title, sub, value) for every item of an lvc_model at model_addr."""
    count = m.word(model_addr + 16)
    fn = m.word(model_addr + 20)
    buf = m.alloc(64)
    out = []
    for i in range(count):
        m.u.mem_write(buf, bytes(64))
        m.call(fn, a0=i, a1=buf, count=2000000)
        kind = m.u.mem_read(buf, 1)[0]
        tail = m.u.mem_read(buf + 1, 1)[0]
        flags = int.from_bytes(m.u.mem_read(buf + 2, 2), 'little')
        s = lambda off: undo(m.read_cstr(m.word(buf + off))) if m.word(buf + off) else ''
        out.append((kind, tail, flags, s(4), s(8), s(12)))
    return out


def radioinfo_tests(ctx):
    """lvradioinfo_open: Radio Station Info metadata cards, wrapped URLs, live Status + ICY 500 ms polling."""
    expect = ctx.expect
    R = sibling('radio')

    class LVRI(L.LVM, R.RM):
        def __init__(self):
            L.LVM.__init__(self, 0)
            self.ops = []
            for p in os.listdir(XX):
                if p.startswith(('ah_nav_', 'pod_c', 'pod_es_', 'p_default')) and p.endswith('.png'):
                    with Image.open(os.path.join(XX, p)) as im:
                        self.images.setdefault(p[:-4], (*im.size, im.convert('RGBA').tobytes()))

        def _hook(self, u, address, size, _):
            name = self.handlers.get(address, '')
            if name == 'window_open':
                self.ops.append(('window_open', self.read_cstr(u.reg_read(L.UC_MIPS_REG_A0))))
            return super()._hook(u, address, size, _)

    def make_ri():
        m = R.page_machine(cls=LVRI)
        m.nav_asset = None
        m.windows['m1plus_lvgl'] = L.WIN
        m.ops = []
        return m

    # 1. No station active -> returns -1 without opening LVGL
    m = make_ri()
    r = m.call(PSYMS['lvradioinfo_open'], count=BIG)
    expect(r == 0xffffffff and ('window_open', 'm1plus_lvgl') not in m.ops, f'no station returns -1 ({r:#x}, {m.ops})')

    # 2. Active Radio Browser station with long Stream URL + Logo URL -> opens via lvradioinfo_open()
    long_url = 'http://stream.example.com/' + 'a' * 120 + '/live.mp3'
    csv = f'name,url,url_resolved,favicon,country,codec,bitrate\nJazz FM,{long_url},,https://img.example.com/jazz.png,Germany,MP3,192\n'
    m = make_ri()
    lst = R.new_list(m, csv, 1)
    m.call(PSYMS['rd_play'], a0=lst, a1=0, count=40000000)
    m.ops = []
    r = m.call(PSYMS['lvradioinfo_open'], count=BIG)
    m.settle()
    expect(r == 0 and ('window_open', 'm1plus_lvgl') in m.ops and ('window_open', 'm1plus_radioinfo') not in m.ops,
           f'lvradioinfo_open opens in LVGL ({r}, {m.ops[:4]})')
    rows = _lvc_rows(m, PSYMS['lvri'] + 4)
    vals = {t: v for _, _, _, t, _, v in rows if t and v}
    subs = [sub for _, _, _, _, sub, _ in rows if sub]
    expect(rows[0][3] == 'Jazz FM' and vals.get('Status') == 'Connecting…' and vals.get('Country') == 'Germany'
           and vals.get('Codec') == 'MP3' and vals.get('Bitrate') == '192 kbps' and vals.get('Source') == 'Radio Browser',
           f'station metadata rows ({rows[0][3]!r}, {vals})')
    expect(long_url in subs and 'https://img.example.com/jazz.png' in subs, f'long URLs present in LVC_TEXT ({subs})')

    # Re-opening while on top is a no-op
    m.ops = []
    expect(m.call(PSYMS['lvradioinfo_open'], count=BIG) == 0 and not m.ops, f're-open while on top is a no-op ({m.ops})')

    # 3. Live status & ICY metadata polling every 500 ms in work()
    f0 = m.frame()
    m.clock += 2000
    m.us += 2000000
    m.hs = 1
    icy_gen = struct.unpack_from('<I', m.fs['/tmp/m1plus-icy'], 12)[0]
    raw_icy = b"StreamTitle='Miles Davis - So What';".ljust(512, b'\0')
    m.fs['/tmp/m1plus-icy'] = struct.pack('<8sII', b'M1IC001\0', 1, icy_gen) + raw_icy + struct.pack('<II', 1, 0)
    R.poll(m)
    m.tick(4)
    rows2 = _lvc_rows(m, PSYMS['lvri'] + 4)
    vals2 = {t: v for _, _, _, t, _, v in rows2 if t and v}
    icy_pairs = [(t, sub) for _, _, _, t, sub, _ in rows2 if sub in ('Title', 'Artist')]
    expect(vals2.get('Status') == 'Playing' and ('So What', 'Title') in icy_pairs and ('Miles Davis', 'Artist') in icy_pairs,
           f'work() polls live Status + ICY metadata ({vals2.get("Status")!r}, {icy_pairs})')
    expect(m.frame() != f0, 'live status + ICY update redraws frame')

    # Scroll through wrapped Stream/Logo URLs and Back closes
    before_scroll = m.frame()
    m.point('down', 160, 380); m.tick(2)
    m.point('move', 160, 140); m.tick(2)
    m.point('up', 160, 140); m.settle()
    expect(m.frame() != before_scroll, 'station info scrolls smoothly to wrapped URLs')
    calls = m.tap_at(30, 25)
    expect('navigator_back' in [c[0] for c in calls], f'Back closes station info ({calls})')
    m.destroy()
    expect(not m.bitmaps, f'radioinfo destroy frees all bitmaps ({m.bitmaps})')

    # A value wider than its room at 18 px beside a short label is written at 16
    m = make_ri()
    lst = R.new_list(m, csv.replace('Germany', 'Q' * 21), 1)
    m.call(PSYMS['rd_play'], a0=lst, a1=0, count=40000000); m.glyphs = []
    m.call(PSYMS['lvradioinfo_open'], count=BIG); m.settle()
    expect({px for ch, px in m.glyphs if ch == ord('Q')} >= {16}, f'a wide value steps down ({ {px for ch, px in m.glyphs if ch == ord("Q")} })')
    m.destroy()

    # 4. Imported station (no directory info) -> Source Imported, no Country/Codec/Bitrate/Logo
    m = make_ri()
    lst = R.new_list(m, '#EXTM3U\n#EXTINF:-1,Indie\nhttps://indie.example/stream\n', 0)
    m.call(PSYMS['rd_play'], a0=lst, a1=0, count=40000000)
    expect(m.call(PSYMS['lvradioinfo_open'], count=BIG) == 0, 'imported station opens')
    m.settle()
    rows3 = _lvc_rows(m, PSYMS['lvri'] + 4)
    vals3 = {t: v for _, _, _, t, _, v in rows3 if t and v}
    expect(vals3.get('Source') == 'Imported' and 'Country' not in vals3 and 'Codec' not in vals3, f'imported source ({vals3})')
    m.destroy()
    expect(not m.bitmaps, 'imported radioinfo destroy frees bitmaps')


def si_head(m):
    """The words of Get Info's head (lvc_songhead_data): the cover, the title, the artist and the album."""
    buf = m.alloc(64); m.u.mem_write(buf, bytes(64))
    m.call(m.word(PSYMS['lvsi'] + 4 + 20), a0=0, a1=buf, count=2000000)
    at = m.word(buf + 48)
    return [m.word(at + 4 * k) for k in range(4)], struct.unpack('<i', m.u.mem_read(buf + 32, 4))[0]


def songinfo_tests(ctx):
    """lvsonginfo_open: Song Info for local FLAC, CUE track, and Navidrome remote track via shared songinfo_probe."""
    expect = ctx.expect
    SI = sibling('songinfo')
    SA = sibling('sbapi')

    # 1. NULL rec -> -1
    m = LVEX()
    r = m.call(PSYMS['lvsonginfo_open'], a0=0, count=BIG)
    expect(r == 0xffffffff and ('window_open', 'm1plus_lvgl') not in m.ops, f'NULL rec returns -1 ({r:#x})')

    # 2. Local FLAC track via songinfo_open() -> opens in LVGL with probed metadata and wrapped Path
    path = '/mnt/mmc/Music/Miles Davis/Kind of Blue/01 So What (2013 Remaster).flac'
    m = LVEX()
    m.handlers.pop(PSYMS['songinfo_open'], None)
    m.fs[path] = SI.flac(rate=96000, bits=24, total=96000 * 562)
    m.files[path] = 150_000_000
    rec = m.record(path=path, title='So What', artist='Miles Davis', album='Kind of Blue')
    r = m.call(PSYMS['songinfo_open'], a0=rec, count=BIG)
    m.settle()
    expect(r == 0 and ('window_open', 'm1plus_lvgl') in m.ops and ('window_open', 'm1plus_songinfo') not in m.ops,
           f'songinfo_open opens in LVGL ({r}, {m.ops[:4]})')
    rows = _lvc_rows(m, PSYMS['lvsi'] + 4)
    vals = {t: v for _, _, _, t, _, v in rows if t and v}
    subs = [sub for _, _, _, _, sub, _ in rows if sub]
    # The head: LVC_CUSTOM / LVC_CUST_SONGHEAD, its data the cover, title, artist and album
    (cover, *names), head_h = si_head(m)
    expect(rows[0][:2] == (12, 9) and [undo(m.read_cstr(p)) for p in names] == ['So What', 'Miles Davis', 'Kind of Blue'] and head_h == 96, f'the head has the title, artist and album ({rows[0]})')
    expect(cover and m.px(64, 108) != m.px(4, 108) and m.px(16, 60) != m.px(64, 60), 'the cover stands at x 16 with cut corners')
    expect(vals.get('Format') == 'FLAC' and vals.get('Sample Rate') == '96 kHz' and vals.get('Bit Depth') == '24-bit'
           and vals.get('Duration') == '9:22' and vals.get('File Size') == '150.0 MB' and 'kbps' in vals.get('Bitrate', ''),
           f'probed FLAC details ({vals})')
    expect(path.replace('/mnt/mmc', 'SD:') in subs and rows[-1][2] & 1 << 11, f'the full place on a card ({subs}, {rows[-1][2]:#x})')
    # Scroll down to view wrapped Path & Back closes
    top = m.frame()
    m.point('down', 160, 380); m.tick(2)
    m.point('move', 160, 160); m.tick(2)
    m.point('up', 160, 160); m.settle()
    expect(m.frame() != top, 'song info scrolls smoothly to Location')
    calls = m.tap_at(30, 25)
    expect('navigator_back' in [c[0] for c in calls], f'Back closes song info ({calls})')
    m.destroy()
    expect(not m.bitmaps, f'songinfo destroy frees all bitmaps ({m.bitmaps})')

    # A long title takes a third line and the head grows; the album's cache file is the cover
    m = LVEX()
    rec = m.record(path=path, title='A Title That Goes On And On For Far Longer Than Two Lines', artist='Artist 98', album='B01')
    expect(m.call(PSYMS['lvsonginfo_open'], a0=rec, count=BIG) == 0, 'a long title opens')
    m.settle()
    expect(si_head(m)[1] == 3 * 26 + 2 + 2 * 20, f'three lines of title and two of names ({si_head(m)[1]})')
    expect(m.px(64, 108) == L.colour(1), f'the cover is the album cache file ({m.px(64, 108):#x})')
    m.destroy()
    expect(not m.bitmaps and m.owned.keys() <= {k for k, v in m.owned.items() if v == 65536}, f'the cover is freed ({list(m.owned.values())})')

    # Spaces after a title that fills two lines are no third line
    m = LVEX()
    rec = m.record(path=path, title='A' * 20 + ' ' + 'B' * 20 + '    ', artist='Artist 98', album='B01')
    m.call(PSYMS['lvsonginfo_open'], a0=rec, count=BIG); m.settle()
    expect(si_head(m)[1] == 96, f'trailing spaces take no line ({si_head(m)[1]})')
    m.destroy()

    # 3. CUE track -> duration from cue_end - cue_start, no average bitrate
    cue_path = '/mnt/mmc/Music/Live/disc.flac'
    m = LVEX()
    m.fs[cue_path] = SI.flac(rate=44100, bits=16, total=44100 * 3600)
    m.files[cue_path] = 300_000_000
    rec = m.record(path=cue_path, title='Track 2', artist='Band', album='Live')
    m.setword(rec + O['REC_CUE_START'], 120)
    m.setword(rec + O['REC_CUE_END'], 365)
    expect(m.call(PSYMS['lvsonginfo_open'], a0=rec, count=BIG) == 0, 'CUE track opens')
    m.settle()
    vals = {t: v for _, _, _, t, _, v in _lvc_rows(m, PSYMS['lvsi'] + 4) if t and v}
    expect(vals.get('Duration') == '4:05' and 'Bitrate' not in vals, f'CUE track uses cue span without file bitrate ({vals})')
    m.destroy()

    # 4. Navidrome remote track (not downloaded) -> server metadata, no Path
    m = LVEX()
    rec = m.record(path='nd://t9', title='Nine', artist='The Artist', album='The Album')
    m.setword(rec + 0x28, m.cstr('t\t185\tflac\t0\tcv9\tal1'))
    m.fs[f'{SA.ND}/al/al1.idx'] = SA.cache_file(
        'track', [SA.row('track', id='t9', title='Nine', artist='The Artist', album='The Album', album_id='al1',
                         cover='cv9', suffix='flac', seconds=185, track=9, disc=1, size=30_000_000,
                         bitrate=900, sample_rate=96000, bit_depth=24)])
    expect(m.call(PSYMS['lvsonginfo_open'], a0=rec, count=BIG) == 0, 'remote Navidrome track opens')
    m.settle()
    rows = _lvc_rows(m, PSYMS['lvsi'] + 4)
    vals = {t: v for _, _, _, t, _, v in rows if t and v}
    expect(vals.get('Format') == 'FLAC' and vals.get('Sample Rate') == '96 kHz' and vals.get('Bit Depth') == '24-bit'
           and vals.get('Bitrate') == '900 kbps' and vals.get('Duration') == '3:05' and vals.get('File Size') == '30.0 MB',
           f'remote Navidrome metadata ({vals})')
    expect(not any(kind == 11 for kind, *_ in rows), f'un-downloaded remote track omits Location ({rows})')
    m.destroy()
    expect(not m.bitmaps, 'remote songinfo destroy frees bitmaps')


def songinfo_tabs_tests(ctx):
    """Get Info's tabs: the ones each source has, what they hold, lyrics read only when asked for, every label in the player's language."""
    expect = ctx.expect
    SI, SA, SD, LY = sibling('songinfo'), sibling('sbapi'), sibling('sbdl'), sibling('lyrics')
    path = '/mnt/mmc/Music/Band/06 Song.flac'
    tags = {O['TAGINFO_' + k]: v for k, v in dict(ALBUM='Album', ARTIST='Band', ALBUM_ARTIST='Others', GENRE='Rock', TITLE='Song', COMPOSER='Ann', YEAR=1993, TRACK=6, DISC=1).items()}
    props = {'COMPOSERSORT': ['Lee, Ann'], 'LABEL': ['A Record Company With Quite A Long Name'], 'COMMENT': ['A note'], 'COPYRIGHT': ['1993'], **{k: ['x'] for k in ('LYRICIST', 'CONDUCTOR', 'PRODUCER', 'REMIXER', 'BPM', 'GROUPING', 'TITLESORT', 'ARTISTSORT', 'ALBUMSORT')}, 'COMPILATION': ['1']}
    SEG, NOTE, TEXT = 9, 2, 11

    def page(at=path, tags=tags, props=props, lrc=b'[00:01.00]Too early', loc=None, cue=0, title='Song', lyrics=None, down=None, cached=None, server=None, row=()):
        m = LVEX()
        if loc: m.set_language(loc)
        if at.startswith('/'):
            m.fs[at], m.files[at], m.mtimes = SI.flac(), 30_000_000, {at: (1788224460, 30_000_000, 0)}
            m.tag_file(at, tags, props, (185, 980, 44100, 2, 16))
            if lrc: m.fs[at.rsplit('.', 1)[0] + '.lrc'] = lrc
        rec = m.record(path=at, title=title, artist='Band', album='Album', name=os.path.basename(at))
        if cue: m.setword(rec + O['REC_CUE_START'], 60); m.setword(rec + O['REC_CUE_END'], 180)
        if at.startswith('td'): m.setword(rec + 0x28, m.cstr('t\t185\tab-cd\t5\t6\t0'))
        if at.startswith('nd'):
            m.setword(rec + 0x28, m.cstr('t\t185\tflac\t0\tcv9\tal1'))
            m.fs[f'{SA.ND}/al/al1.idx'] = SA.cache_file('track', [SA.row('track', **(dict(id='t9', title='Nine', artist='Band', album='Album', album_id='al1', cover='cv9', suffix='flac', seconds=185, track=9, disc=1, year=2019) | dict(row)))])
            if server: m.fs[f'{SA.ND}/lyrics/t9.lrc'] = server
        if down:   # (the song's file on the card, its .lrc)
            t = SD.track('t9', 'Nine', 'mp3'); local = f'{SD.MUSIC}/{SD.name_of(t)}'; m.fs[local], m.files[local] = down[0], 5_000_000; m.tag_file(local, {O['TAGINFO_GENRE']: 'Jazz'}, {}, None)
            if down[1]: m.fs[local[:-3] + 'lrc'] = down[1]
            m.fs[SD.IDX] = ('M1PLUS-DL 1\n' + '\t'.join(f'{k}={v}' for k, v in (('i', 't9'), ('t', 'Nine'), ('p', SD.name_of(t)), ('w', 5_000_000), ('x', 'mp3'), ('l', 185))) + '\n').encode()
        if lyrics or cached:
            text, at_ = lyrics or cached, PSYMS['tda_lyrics' if lyrics else 'lt_track']; real = m._hook; m.handlers[at_] = 'songinfo_trap'
            def hook(u, a, size, x):   # (the text, *n its length; lt_track's *raw: GBK)
                if a != at_: return real(u, a, size, x)
                q = m.malloc(len(text) + 1); u.mem_write(q, text + b'\0'); m.setword(u.reg_read(L.UC_MIPS_REG_A1), len(text))
                if cached: m.setword(u.reg_read(L.UC_MIPS_REG_A2), 1)
                u.reg_write(L.UC_MIPS_REG_V0, q); u.reg_write(L.UC_MIPS_REG_PC, u.reg_read(L.UC_MIPS_REG_RA))
            m._hook = hook
        assert m.call(PSYMS['lvsonginfo_open'], a0=rec, count=BIG) == 0
        m.settle(); return m

    def look(m):
        rows = _lvc_rows(m, PSYMS['lvsi'] + 4)
        return [t for r in rows if r[0] == SEG for t in r[3:] if t], rows, {t: v or sub for _, _, _, t, sub, v in rows if t}

    def choose(m, name):
        tabs = look(m)[0]
        m.tap_at(16 + (2 * tabs.index(name) + 1) * 144 // len(tabs), 180); m.settle()   # (the pills under a head of 96 px)
        return look(m)

    m = page(); tabs, rows, vals = look(m)
    expect(tabs == ['Details', 'Lyrics', 'File'] and rows[1][0] == SEG, f'a tagged song: three tabs under the head ({tabs})')
    expect(vals.get('Album Artist') == 'Others' and vals.get('Genre') == 'Rock' and vals.get('Comments') is not None and 'Format' not in vals and 'Date Modified' not in vals, f'Details has the tags, not the file\'s figures ({vals})')
    label = next(r for r in rows if r[3] == 'Label')
    expect(label[4] == props['LABEL'][0] and not label[5], f'a long value stands under its label, whole ({label})')
    m.fs[path[:-4] + 'lrc'] = b'[00:01.00]One\n[00:02.00]Two\n\n[00:03.00]\n[00:04.00]Three'   # (the file changes before the tab is chosen)
    tabs, rows, vals = choose(m, 'Lyrics')
    expect([r[4] for r in rows if r[0] == TEXT] == ['One\nTwo', 'Three'], f'the verses without times, read when their tab is chosen ({rows})')
    m.fs.pop(path[:-4] + 'lrc'); choose(m, 'Details'); tabs, rows, _ = choose(m, 'Lyrics')
    expect([r[4] for r in rows if r[0] == TEXT] == ['One\nTwo', 'Three'], 'read once a page')
    _, rows, vals = choose(m, 'File')
    expect(vals.get('Format') == 'FLAC' and vals.get('Channels') == 'Stereo' and vals.get('Date Modified') and 'Genre' not in vals and 'SD:' in str(rows), f'File has the figures, the date and the place ({vals})')
    m.destroy(); expect(not m.bitmaps, 'closed with nothing left')

    m = page(tags={}, props={}, lrc=None, title=''); tabs, rows, vals = look(m)
    expect(tabs == ['File', 'Lyrics'] and vals.get('Format') == 'FLAC', f'a song without tags opens on its File tab ({tabs}, {vals})')
    _, rows, _ = choose(m, 'Lyrics')
    expect([r[3] for r in rows if r[0] == NOTE] == ['player_nolyric'] and not [r for r in rows if r[0] == TEXT], f'no lyrics: a note ({rows})')
    m.destroy()
    for name, kw in (('a CUE track', dict(cue=1)), ('a podcast', dict(at='/mnt/mmc/Podcasts/Show/1.flac')), ('a streamed Navidrome track', dict(at='nd://t9')), ('a TIDAL track', dict(at='td://77'))):
        m = page(**kw); tabs, _, vals = look(m)
        expect(not tabs and vals.get('Format') == 'FLAC' and 'Genre' not in vals, f'{name}: one page, no tabs ({tabs}, {vals})')
        server = name.split()[-2] if '://' in kw.get('at', '') else None
        expect(vals.get('Source') == server and ('Date Modified' in vals) == (server is None), f'{name}: where it comes from ({vals})')
        m.destroy()
    m = page(at='td://77', lyrics=b'[00:01.00]Loaded'); tabs, _, _ = look(m)
    expect(tabs == ['Details', 'Lyrics'], f'a TIDAL track whose lyrics are in memory has their tab ({tabs})')
    _, rows, _ = choose(m, 'Lyrics')
    expect([r[4] for r in rows if r[0] == TEXT] == ['Loaded'], f'... and shows them ({rows})')
    m.destroy()

    # a Navidrome track: the server's lyrics, else its file's; on the card the file is read when the tab is chosen, the .lrc beside it first
    gbk = LY.id3_tag(3, [LY.id3_frame(3, b'USLT', LY.uslt(0, '[00:01.00]\u4e03\u8272'.encode('gbk')))]) + bytes(500)
    texts = lambda m: [r[4] for r in choose(m, 'Lyrics')[1] if r[0] == TEXT]
    m = page(at='nd://t9', server=b'[00:01.00]Server'); expect(look(m)[0] == ['Details', 'Lyrics'] and texts(m) == ['Server'], 'a streamed track from a list shows what its server sent'); m.destroy()
    m = page(at='nd://t9', cached='[00:01.00]\u4e03\u8272'.encode('gbk')); expect(look(m)[0] == ['Details', 'Lyrics'] and texts(m) == ['\u4e03\u8272'], f'GBK lyrics in a cached song are converted ({texts(m)})'); m.destroy()
    t9 = f"{SD.MUSIC}/{SD.name_of(SD.track('t9', 'Nine', 'mp3'))}"
    early = LY.id3_tag(3, [LY.id3_frame(3, b'USLT', LY.uslt(3, 'Too early'))]) + bytes(500)
    for name, beside, server, want in (('its own', None, None, '\u4e03\u8272'), ('the .lrc beside it first', b'[00:01.00]Beside', None, 'Beside'), ("the server's before both", b'[00:01.00]Beside', b'[00:01.00]Server', 'Server')):
        m = page(at='nd://t9', down=(early, beside and b'Too early'), server=server); tabs = look(m)[0]
        m.fs[t9] = gbk   # (the files change before the tab is chosen)
        if beside: m.fs[t9[:-3] + 'lrc'] = beside
        got = texts(m); expect(tabs == ['Details', 'Lyrics', 'File'] and got == [want], f'downloaded, {name}: read when the tab is chosen ({tabs}, {got})'); m.destroy()
    m = page(at='nd://t9', row=dict(suffix='', seconds=0, track=0, disc=0, year=0)); _, rows, vals = look(m)
    expect(vals.get('Source') == 'Navidrome', f'a track the server says nothing about still has its source ({vals})'); m.destroy()
    long = '\u6b4c' * 1500
    m = page(lrc=('[00:01.00]' + long + '\n[00:02.00]End').encode('gb18030')); got = texts(m)
    expect(''.join(got).replace('\n', '') == long + 'End' and max(len(t.encode()) for t in got) <= 340, f'a very long line is cut into blocks the page shows whole ({[len(t) for t in got]})'); m.destroy()

    for loc in ('zh_CN', 'ja_JP', 'ge_DE'):
        T = lambda k, t=tr_of(loc): undo(t(k)) if k in pod_i18n.TEXT else k   # (stock's own keys come back as they are here)
        m = page(loc=loc); tabs, rows, vals = look(m)
        want = ['Album Artist', 'Composer', 'Lyricist', 'Conductor', 'Producer', 'Remixer', 'Genre', 'Year', 'Track', 'Disc', 'BPM', 'Grouping', 'Compilation', 'Label', 'Sort As', 'Title', 'Artist', 'album', 'Composer', 'Comments', 'Copyright']
        shown = [r[3] for r in rows if r[3] and r[0] != SEG]
        expect(tabs == [T(k) for k in ('Details', 'Lyrics', 'File')] and shown == [T(k) for k in want], f'{loc}: tabs and labels are translated ({tabs}, {shown})')
        m.destroy()


def _lvl_rows(m, model_addr, item_fn):
    """Read (title, sub) for every row of an lvl_model using its item callback."""
    count = m.word(model_addr)
    buf = m.alloc(64)
    out = []
    for i in range(count):
        m.u.mem_write(buf, bytes(64))
        m.call(item_fn, a0=i, a1=buf, count=500000)
        tp, sp = m.word(buf), m.word(buf + 4)
        out.append((m.read_cstr(tp) if tp else '', m.read_cstr(sp) if sp else ''))
    return out


def covlist_tests(ctx):
    """lvcovlist_open: Missing Covers / No Art (virtualized lvl_view, >159 rows, row tap opens album, empty state),
    Unsupported Files (confirm/delete/toast/empty), and .dark = lvp_dark on all player=1 card/extra pages."""
    expect = ctx.expect

    # 0. All player=1 card/extra pages wire .dark (screen-off playback tracking + A-B loop)
    m0 = LVEX()
    dark_pages = ('lvset_page', 'lveq_page', 'lvns_page', 'lvbh_page', 'lvpc_page', 'lvlw_page',
                  'lvtx_page', 'lvri_page', 'lvsi_page', 'lvcl_page')
    missing_dark = [pg for pg in dark_pages if m0.word(PSYMS[pg] + 40) != PSYMS['lvp_dark']]
    expect(not missing_dark, f'all player=1 card/extra pages wire .dark = lvp_dark (missing: {missing_dark})')

    # 1. Kind 1 (Missing Covers): lists albums on lvl_view, tapping row calls cc_open_album -> opens LVGL album page
    m = LVEX()
    idx_buf = m.alloc(4)
    m.u.mem_write(idx_buf, (0).to_bytes(2, 'little') + (2).to_bytes(2, 'little'))
    r = m.call(PSYMS['lvcovlist_open'], a0=1, a1=idx_buf, a2=2, count=BIG)
    m.settle()
    expect(r == 0 and ('window_open', 'm1plus_lvgl') in m.ops and ('window_open', 'm1plus_covlist') not in m.ops,
           f'lvcovlist_open opens in LVGL ({r}, {m.ops[:4]})')
    rows = _lvl_rows(m, PSYMS['lvcl'] + 4, PSYMS['lvcl_item'])
    expect(rows == [('A00', 'Artist 99'), ('C02', 'Artist 97')], f'Missing Covers rows ({rows})')
    # Tap row 1 (VIEW_Y=50, compact head_h=0, LIST_ROW_H=60 -> row 1 y=110..170, center=140) -> opens album C02
    OVER = L.WIN + 0x1000
    m.windows['m1plus_lvgl'] = OVER
    calls = m.tap_at(160, 140)
    expect(('window_open', 'm1plus_lvgl') in calls and ('snprintf', 'C02') in calls,
           f'tapping Missing Covers row opens that album in LVGL ({calls[:10]})')
    fn, cx = m.bound[(OVER, O['EVT_DESTROY'])]
    m.call(fn, a0=cx, a1=0, count=20000000)
    m.top_main = L.WIN
    m.destroy()
    expect(not m.bitmaps, f'covlist album destroy frees bitmaps ({m.bitmaps})')

    # 1b. Long list (> 159 rows): all 200 Missing Covers albums are listed with no 159-row truncation
    m = LVEX()
    m.class_lists[O['CLASS_ALBUMS']] = [
        m.record(album=f'Alb {i:03d}', artist=f'Art {i:03d}', path=f'/mnt/mmc/a/{i}.flac', rid=i + 1)
        for i in range(200)
    ]
    big_idx = m.alloc(400)
    m.u.mem_write(big_idx, b''.join(i.to_bytes(2, 'little') for i in range(200)))
    expect(m.call(PSYMS['lvcovlist_open'], a0=1, a1=big_idx, a2=200, count=BIG) == 0, '200-item Missing Covers opens')
    m.settle()
    count = m.word(PSYMS['lvcl'] + 4)
    buf = m.alloc(64)
    m.u.mem_write(buf, bytes(64))
    m.call(PSYMS['lvcl_item'], a0=199, a1=buf, count=500000)
    last_title = m.read_cstr(m.word(buf))
    expect(count == 200 and last_title == 'Alb 199', f'all 200 items present without 159 cap (count={count}, last={last_title!r})')
    m.destroy()

    # 2. Kind 0 (No Art) empty state -> count == 0, empty text "No albums"
    m = LVEX()
    expect(m.call(PSYMS['lvcovlist_open'], a0=0, a1=0, a2=0, count=BIG) == 0, 'empty No Art opens')
    m.settle()
    expect(m.word(PSYMS['lvcl'] + 4) == 0, 'empty album list has count 0')
    m.destroy()

    # 3. Kind 2 (Unsupported Files): basename + dir, confirm No keeps file, confirm Yes deletes, last row shows empty state
    m = LVEX()
    m.u.mem_map(L.WIN, 0x1000)
    f1, f2 = '/mnt/data/m1plus-albums', '/mnt/data/m1plus-albums.tmp'
    m.fs[f1] = b'old1'
    m.fs[f2] = b'old2'
    m.call(PSYMS['setfiles_open'], count=40000000)
    expect(m.call(PSYMS['lvcovlist_open'], a0=2, a1=0, a2=0, count=BIG) == 0, 'Unsupported Files opens in LVGL')
    m.settle()
    lv_destroy = m.bound[(L.WIN, O['EVT_DESTROY'])]
    rows = _lvl_rows(m, PSYMS['lvcl'] + 4, PSYMS['lvcl_item'])
    expect(rows == [('m1plus-albums', '/mnt/data'), ('m1plus-albums.tmp', '/mnt/data')],
           f'Unsupported Files rows ({rows})')

    # Tap row 0 (y = 50 + 30 = 80) with confirm_yes=False -> keeps both files
    m.confirm_yes = False
    m.tap_at(160, 80); m.settle()
    expect(f1 in m.fs and m.word(PSYMS['lvcl'] + 4) == 2, 'confirm No keeps unsupported file')

    # Tap row 0 with confirm_yes=True -> deletes f1, leaves f2
    m.confirm_yes = True
    f_before = m.frame()
    m.tap_at(160, 80); m.settle()
    rows_after = _lvl_rows(m, PSYMS['lvcl'] + 4, PSYMS['lvcl_item'])
    expect(f1 not in m.fs and f2 in m.fs and rows_after == [('m1plus-albums.tmp', '/mnt/data')],
           f'confirm Yes deletes first file and shifts rows ({rows_after})')
    expect(m.frame() != f_before, 'deleting row redraws list')

    # Tap last remaining row -> deletes f2 and count reaches 0 (empty state "No unsupported files")
    m.tap_at(160, 80); m.settle()
    expect(f2 not in m.fs and m.word(PSYMS['lvcl'] + 4) == 0, 'deleting last row empties Unsupported Files list')
    m.bound[(L.WIN, O['EVT_DESTROY'])] = lv_destroy
    m.destroy()
    expect(not m.bitmaps, 'covlist files destroy frees bitmaps')


def update_tests(ctx):
    """lvupdate_open: Software Update keeps reset_poweroptions_timer(1, 1, 0) firing during PN_U_DOWNLOADING
    both while Now Playing (lvp_on) is active and while the screen is off (dark), and relabels the download
    confirmation dialog buttons to Cancel / Download."""
    expect = ctx.expect
    PN_U_IDLE, PN_U_CHECKED, PN_U_DOWNLOADING = 0, 2, 3
    PN_U_AVAILABLE = 2

    class LVUP(LVEX):
        def __init__(self, light=False):
            super().__init__(light=light)
            self.up_state = PN_U_IDLE
            self.up_result = 0
            self.up_tag = 'v2.9.0'
            self.awake_calls = []
            self.timers = []
            self.set_texts = []
            self.handlers[PSYMS['pn_up_state']] = 'pn_up_state'
            self.handlers[PSYMS['pn_up_result']] = 'pn_up_result'
            self.handlers[PSYMS['pn_up_tag']] = 'pn_up_tag'

        def _hook(self, u, address, size, _):
            name = self.handlers.get(address, '')
            if name == 'pn_up_state':
                u.reg_write(L.UC_MIPS_REG_V0, self.up_state)
                u.reg_write(L.UC_MIPS_REG_PC, u.reg_read(L.UC_MIPS_REG_RA))
                return
            if name == 'pn_up_result':
                u.reg_write(L.UC_MIPS_REG_V0, self.up_result)
                u.reg_write(L.UC_MIPS_REG_PC, u.reg_read(L.UC_MIPS_REG_RA))
                return
            if name == 'pn_up_tag':
                u.reg_write(L.UC_MIPS_REG_V0, self.cstr(self.up_tag))
                u.reg_write(L.UC_MIPS_REG_PC, u.reg_read(L.UC_MIPS_REG_RA))
                return
            if name == 'timer_add':
                self.timers.append((u.reg_read(L.UC_MIPS_REG_A0), u.reg_read(L.UC_MIPS_REG_A2)))
            elif name == 'widget_set_text_utf8':
                self.set_texts.append((u.reg_read(L.UC_MIPS_REG_A0), undo(self.read_cstr(u.reg_read(L.UC_MIPS_REG_A1)))))
            if name == 'reset_poweroptions_timer':
                a0, a1, a2 = (u.reg_read(r) for r in (L.UC_MIPS_REG_A0, L.UC_MIPS_REG_A1, L.UC_MIPS_REG_A2))
                self.awake_calls.append((a0, a1, a2))
            super()._hook(u, address, size, _)

    m = LVUP()
    r = m.call(PSYMS['lvupdate_open'], count=BIG)
    m.settle()
    expect(r == 0 and ('window_open', 'm1plus_lvgl') in m.ops, f'lvupdate_open opens in LVGL ({r})')

    # 1. Idle: no wake-lock calls on lit or dark ticks
    m.awake_calls = []
    m.us += 1200_000; m.tick(2)
    m.screen(False); m.us += 1200_000; m.tick(2)
    expect(not m.awake_calls, f'idle Software Update makes no reset_poweroptions_timer calls ({m.awake_calls})')

    # 2. Downloading while screen is off (dark): lvup_dark calls reset_poweroptions_timer(1, 1, 0)
    m.up_state = PN_U_DOWNLOADING
    m.awake_calls = []
    m.us += 1200_000; m.tick(2)
    expect((1, 1, 0) in m.awake_calls,
           f'screen-off download calls reset_poweroptions_timer(1, 1, 0) via .dark ({m.awake_calls})')

    # 3. Downloading with screen lit and Now Playing (lvp_on) active: lvup_work still keeps awake
    m.screen(True); m.tick(2)
    tracks = [m.record(title='Moonlight', artist='Debussy', album='Suite', path='/mnt/mmc/m/1.flac', rid=1)]
    m.play(tracks, 0); m.status = 2; m.pt = (15, 180, 1)
    m.tap_at(290, 25); m.tick(24)
    expect(m.call(PSYMS['lvp_on'], count=100000) == 1, 'Now Playing opens over Software Update')
    m.awake_calls = []
    m.us += 1200_000; m.tick(2)
    expect((1, 1, 0) in m.awake_calls,
           f'download with Now Playing active calls reset_poweroptions_timer(1, 1, 0) ({m.awake_calls})')

    # 4. Downloading with Now Playing active AND screen off: .dark still keeps awake
    m.screen(False)
    m.awake_calls = []
    m.us += 1200_000; m.tick(2)
    expect((1, 1, 0) in m.awake_calls,
           f'screen-off download with Now Playing active calls reset_poweroptions_timer(1, 1, 0) ({m.awake_calls})')

    m.screen(True)
    m.up_state = PN_U_IDLE
    m.destroy()
    expect(not m.bitmaps, f'lvupdate destroy frees all bitmaps ({m.bitmaps})')

    # 5. Available update: Download and Install schedules lvup_relabel to relabel confirm buttons to Cancel / Download
    m2 = LVUP()
    m2.u.mem_map(L.WIN, 0x1000)
    m2.up_state = PN_U_CHECKED
    m2.up_result = PN_U_AVAILABLE
    m2.confirm_yes = False
    r = m2.call(PSYMS['lvupdate_open'], count=BIG)
    m2.settle()
    lv_destroy = m2.bound[(L.WIN, O['EVT_DESTROY'])]
    expect(r == 0, 'lvupdate_open opens with available update')
    m2.timers = []
    # Fixed-position UP_YS primary pill ("Download and Install"): y=283..331 -> center y=307
    m2.tap_at(160, 307); m2.settle()
    expect((PSYMS['lvup_relabel'], 10) in m2.timers,
           f'Download and Install schedules lvup_relabel timer ({m2.timers})')
    # When dialog is absent, lvup_relabel repeats up to 20 times then returns RET_OK (0)
    rets = [m2.call(PSYMS['lvup_relabel'], a0=0, count=100000) for _ in range(25)]
    expect(rets[:19] == [O['RET_REPEAT']] * 19 and rets[19] == O['RET_OK'],
           f'lvup_relabel stops after SHOT_RELABEL_TRIES when dialog absent ({rets[:22]})')
    # When confirminfo_dialog is present, lvup_relabel sets btn_cancel="Cancel" and btn_enter="Download"
    m2.widget('confirminfo_dialog')
    b_cancel = m2.widget('btn_cancel')
    b_enter = m2.widget('btn_enter')
    m2.set_texts = []
    rc = m2.call(PSYMS['lvup_relabel'], a0=0, count=100000)
    expect(rc == O['RET_OK'] and (b_cancel, 'Cancel') in m2.set_texts and (b_enter, 'Download') in m2.set_texts,
           f'lvup_relabel sets Cancel / Download on confirminfo_dialog (rc={rc}, texts={m2.set_texts})')
    m2.bound[(L.WIN, O['EVT_DESTROY'])] = lv_destroy
    m2.destroy()
    expect(not m2.bitmaps, f'lvupdate confirm relabel test frees all bitmaps ({m2.bitmaps})')

    # 6. Light-mode download popup dims title bar (y < 50) & status bar (lvc_shade > 0), and
    #    Download and Install / download completion / Install all paint the cleared frame BEFORE modal opens.
    PN_U_DOWNLOADED = 4

    class LVUP_FLOW(LVUP):
        def __init__(self, light=False):
            super().__init__(light=light)
            self.up_state = PN_U_CHECKED
            self.up_result = PN_U_AVAILABLE
            self.confirm_yes = True
            self.tf_frames = []
            self.tf_shades = []
            self.confirm_frames = []
            self.handlers[PSYMS['pn_up_download']] = 'pn_up_download'
            self.handlers[PSYMS['pn_busy']] = 'pn_busy'
            self.handlers[PSYMS['pn_job_busy']] = 'pn_job_busy'
            self.handlers[pod.TF_UPDATE] = 'tf_update_click'

        def _hook(self, u, address, size, _):
            name = self.handlers.get(address, '')
            if name in ('pn_busy', 'pn_job_busy'):
                u.reg_write(L.UC_MIPS_REG_V0, 0)
                u.reg_write(L.UC_MIPS_REG_PC, u.reg_read(L.UC_MIPS_REG_RA))
                return
            if name == 'pn_up_download':
                self.up_state = PN_U_DOWNLOADING
                u.reg_write(L.UC_MIPS_REG_V0, 0)
                u.reg_write(L.UC_MIPS_REG_PC, u.reg_read(L.UC_MIPS_REG_RA))
                return
            if name == 'tf_update_click':
                self.tf_frames.append(self.frame())
                u.reg_write(L.UC_MIPS_REG_V0, 0)
                u.reg_write(L.UC_MIPS_REG_PC, u.reg_read(L.UC_MIPS_REG_RA))
                return
            if name == 'navigator_to_with_context':
                self.confirm_frames.append(self.frame())
            super()._hook(u, address, size, _)

    def _px_lum(fb, x, y):
        off = (y * 320 + x) * 4
        b, g, r = fb[off], fb[off + 1], fb[off + 2]
        return (r * 30 + g * 59 + b * 11) // 100

    mf = LVUP_FLOW(light=True)
    mf.u.mem_map(L.WIN, 0x1000)
    mf.call(PSYMS['lvupdate_open'], count=BIG)
    mf.settle()
    lv_destroy3 = mf.bound[(L.WIN, O['EVT_DESTROY'])]
    f_avail = mf.frame()
    nav_lum_idle = _px_lum(f_avail, 160, 10)
    # Tap "Download and Install": confirm dialog opens only AFTER cleared frame (body hidden) is rendered
    mf.tap_at(160, 307); mf.tick(6)
    expect(len(mf.confirm_frames) == 1, f'Download and Install opens confirm dialog ({len(mf.confirm_frames)})')
    if mf.confirm_frames:
        body_lum_ask = _px_lum(mf.confirm_frames[0], 160, 307)
        expect(body_lum_ask >= nav_lum_idle - 4,
               f'Download and Install paints cleared frame before confirm (pill={body_lum_ask}, idle={nav_lum_idle})')
    # While downloading: full-screen scrim covers title bar (y=10 dimmed) and reports lvc_shade > 0 for status bar
    f_dl = mf.frame()
    nav_lum_dl = _px_lum(f_dl, 160, 10)
    dl_shade = mf.call(PSYMS['lvc_shade'], count=100000)
    expect(dl_shade > 0 and nav_lum_dl < nav_lum_idle - 40,
           f'download popup dims title bar and status bar (shade={dl_shade}, nav_lum {nav_lum_idle}->{nav_lum_dl})')
    # When download finishes: cleared frame (popup gone, title bar un-dimmed, shade==0) is painted BEFORE tf_update_click
    mf.up_state = PN_U_DOWNLOADED
    mf.us += 400_000; mf.tick(10)
    expect(len(mf.tf_frames) == 1, f'download completion triggers tf_update_click ({len(mf.tf_frames)})')
    if mf.tf_frames:
        nav_lum_tf = _px_lum(mf.tf_frames[0], 160, 10)
        pop_lum_tf = _px_lum(mf.tf_frames[0], 160, 314)
        after_shade = mf.call(PSYMS['lvc_shade'], count=100000)
        expect(after_shade == 0 and nav_lum_tf >= nav_lum_idle - 4 and pop_lum_tf >= nav_lum_idle - 4,
               f'cleared frame painted before tf_update_click (shade={after_shade}, nav={nav_lum_tf}, pop={pop_lum_tf}, idle={nav_lum_idle})')
    # Tap "Install" button on Update Downloaded screen: also paints cleared frame BEFORE tf_update_click
    mf.tick(4)
    mf.tap_at(160, 307); mf.tick(6)
    expect(len(mf.tf_frames) == 2, f'Install pill triggers tf_update_click ({len(mf.tf_frames)})')
    if len(mf.tf_frames) >= 2:
        body_lum_inst = _px_lum(mf.tf_frames[1], 160, 307)
        expect(body_lum_inst >= nav_lum_idle - 4,
               f'Install paints cleared frame before tf_update_click (pill={body_lum_inst}, idle={nav_lum_idle})')
    mf.bound[(L.WIN, O['EVT_DESTROY'])] = lv_destroy3
    mf.destroy()
    expect(not mf.bitmaps, f'lvupdate flow test frees all bitmaps ({mf.bitmaps})')

    # 7. Light + Tinted Software Update pills: primary pill uses accent fill (not washed-out 0xE5E5EA on tinted canvas),
    #    and secondary pill uses elevated lvu_pal.bg clearly brighter than tinted canvas lvu_pal.surface.
    mt = LVUP(light=True)
    mt.fs['/mnt/data/m1plus/appearance-accent'] = b'1\n'   # Light Red 0xFA233B
    mt.fs['/mnt/data/m1plus/appearance-tinted'] = b'1\n'
    mt.up_state = PN_U_CHECKED
    mt.up_result = PN_U_AVAILABLE
    mt.handlers[PSYMS['pn_up_notes']] = 'pn_up_notes'
    orig_mt_hook = mt._hook
    def _mt_hook(u, address, size, ud):
        if mt.handlers.get(address) == 'pn_up_notes':
            u.reg_write(L.UC_MIPS_REG_V0, mt.cstr('Bug fixes'))
            u.reg_write(L.UC_MIPS_REG_PC, u.reg_read(L.UC_MIPS_REG_RA))
            return
        return orig_mt_hook(u, address, size, ud)
    mt._hook = _mt_hook
    mt.call(PSYMS['lvupdate_open'], count=BIG)
    mt.settle()
    fb = mt.frame()
    def _rgb(x, y):
        off = (y * 320 + x) * 4
        return (fb[off] << 16) | (fb[off + 1] << 8) | fb[off + 2]
    canvas_rgb = _rgb(10, 303)
    pill1_rgb = _rgb(44, 303)   # left padding inside primary pill ("Download and Install", y=283..323)
    pill2_rgb = _rgb(44, 363)   # left padding inside secondary pill ("Release Notes", y=343..383)
    expect(pill1_rgb == 0xFA233B, f'Light+Tinted Update primary pill uses Light Red accent ({pill1_rgb:#08x})')
    expect(pill2_rgb != canvas_rgb and _px_lum(fb, 44, 363) >= _px_lum(fb, 10, 303) + 12,
           f'Light+Tinted Update secondary pill stands out cleanly from tinted canvas (pill2={pill2_rgb:#08x}, canvas={canvas_rgb:#08x})')
    mt.destroy()
    expect(not mt.bitmaps, f'lvupdate light+tinted pill test frees all bitmaps ({mt.bitmaps})')


def _lvup_ui(m, ui_ptr):
    """Read lvc_update_data fields at ui_ptr."""
    s = lambda off: undo(m.read_cstr(m.word(ui_ptr + off))) if m.word(ui_ptr + off) else None
    w = lambda off: struct.unpack('<i', struct.pack('<I', m.word(ui_ptr + off)))[0]
    return {
        'glyph': s(0),
        'title': s(4),
        'text': s(8),
        'pill': s(12),
        'pill2': s(16),
        'checking': w(20),
        'hide': w(24),
        'popup': w(28),
        'pct': w(32),
        'cancelling': w(36),
        'pop_title': s(40),
        'pop_sub': s(44),
        'pop_count': s(48),
        'pop_cancel': s(52),
    }


def update_state_tests(ctx):
    """lvupdate_open state machine on real worker threads (patch/lvextra_pages.c:981-1360):
    confirm No/Cancel/Yes, per-code failure text and Try Again check vs download, popup Cancel/Back and job-slot wait,
    auto-install only after fetched download while in front (never while covered/reopened), and close/reopen cancellation."""
    expect = ctx.expect
    PCS = sibling('pcsearch')
    UP = sibling('update')
    PCN, fn = PCS.PCN, PCS.fn
    PN, U = UP.PN, UP.U
    CONFIRM_FMT = 'Download %s (55 MB)? It replaces update.bin on the card.'
    FAILS = {
        PN['NOWIFI']: ('pod_es_wifi', 'Connect to Wi-Fi first', 'Turn on Wi-Fi and try again.', 'Try Again'),
        PN['NOCLOCK']: ('pod_es_calendar', 'Set the date first', 'Secure connections need the right date.', 'Try Again'),
        PN['NOCERT']: ('pod_es_lock', 'Certificates missing', 'This device has no certificate bundle.', None),
        PN['CERT']: ('pod_es_lock', 'Certificate problem', "The server's certificate was not accepted.", 'Try Again'),
        PN['UPCHECK']: ('pod_es_info', "Can't check for updates", 'GitHub did not name a release. Try again later.', 'Try Again'),
        PN['UPBAD']: ('pod_es_info', "Download doesn't match", 'The file was not the version offered. Nothing was changed.', 'Try Again'),
        PN['CARDFULL']: ('pod_es_card', 'Card is full', 'Free at least 110 MB on the card.', 'Try Again'),
        PN['STORAGE']: ('pod_es_card', "Can't write to the card", 'Check the TF card and try again.', 'Try Again'),
        PN['MEM']: ('pod_es_drive', 'Not enough memory', '', 'Try Again'),
        PN['NET']: ('pod_es_plug', "Can't reach GitHub", 'Check your Wi-Fi connection.', 'Try Again'),
    }

    class LVUPReal(LVEX, PCN.NM):
        def __init__(self, site, **kw):
            super().__init__()
            self.u.mem_map(L.WIN, 0x1000)
            self.dirs.update({'/mnt/mmc', '/mnt/mmc/.m1plus'})
            self.present.add(PCN.CA)
            self.curl_site = site
            self.jinit()
            self.hist = []
            self.wifi = 4
            self.free_mb = 4096
            self.confirm_yes = True
            self.put(UP.FILE, UP.OLD)
            self.u.mem_write(PSYMS['up_own'], UP.cs('1.0.0'))
            self.setword(PSYMS['up_dev'], 0)
            for k, v in kw.items():
                setattr(self, k, v)
            self._lv_destroy = None
            self._ui_ptr = 0

        def call(self, *a, **k):
            r = super().call(*a, **k)
            self.hist += self.calls
            return r

        def open_up(self):
            self.calls = []
            self.hist = []
            self.thread = None
            r = self.call(PSYMS['lvupdate_open'], count=BIG)
            self.settle()
            self._lv_destroy = self.bound[(L.WIN, O['EVT_DESTROY'])]
            buf = self.alloc(64)
            self.u.mem_write(buf, bytes(64))
            self.call(PSYMS['lvup_item'], a0=0, a1=buf, count=2000000)
            self._ui_ptr = self.word(buf + 48)
            return r

        def close_up(self):
            self.bound[(L.WIN, O['EVT_DESTROY'])] = self._lv_destroy
            self.destroy()

        def ui(self):
            return _lvup_ui(self, self._ui_ptr)

        def poll(self, n=1):
            for _ in range(n):
                self.tick(1, us=260_000)

        def work(self):
            th = self.thread
            self.thread = None
            PCN.work(self, th)

        def tap_pill(self):
            self.thread = None
            self.tap_at(160, 303)
            self.tick(6)

        def tap_pill2(self):
            self.thread = None
            self.tap_at(160, 363)
            self.tick(4)

        def nested_tap(self, x, y):
            for kind, dt in (('down', 16000), ('up', 32000)):
                e = self.alloc(0x30)
                self.u.mem_write(e, bytes(0x30))
                self.setword(e, L.EVENTS[kind])
                self.setword(e + O['PE_X'], x)
                self.setword(e + O['PE_Y'], y)
                self.nested(PSYMS['lvh_on_touch'], 0, e)
                self.us += dt
                self.nested(PSYMS['lvh_tick'])
            for _ in range(3):
                self.us += 16000
                self.nested(PSYMS['lvh_tick'])

        def confirms(self):
            return [undo(c[1]) for c in self.hist if c[0] == 'confirm']

        def installs(self):
            return [c for c in self.hist if c[0] == 'tf_update_click']

    def get_offer(m):
        assert m.open_up() == 0
        m.tap_pill()
        if m.thread:
            m.work()
        m.poll(1)

    pkg = UP.package('1.0.1', extra=bytes(range(256)) * 20)

    # 1. Confirm dialog: No / Cancel (4) / Back (0) start no download; Yes downloads & auto-installs once
    site = UP.Site('1.0.1', pkg=pkg)
    m = LVUPReal(site)
    get_offer(m)
    u = m.ui()
    expect(u['title'] == 'Version 1.0.1 available' and u['pill'] == 'Download and Install',
           f'offer state ready ({u["title"]!r}, {u["pill"]!r})')
    n_reqs = len(site.reqs)
    m.confirm_yes = False
    m.tap_pill()
    u = m.ui()
    expect(m.confirms() == [CONFIRM_FMT.replace('%s', '1.0.1')] and m.thread is None and len(site.reqs) == n_reqs
           and u['popup'] == 0 and u['title'] == 'Version 1.0.1 available'
           and fn(m, 'pn_up_state') == U['CHECKED'] and m.fs[UP.FILE] == UP.OLD,
           f'confirm No starts no download and leaves update.bin untouched (reqs={len(site.reqs)}, popup={u["popup"]})')
    for ans in (4, 0):
        m.confirm_answer = ans
        m.tap_pill()
        expect(m.thread is None and len(site.reqs) == n_reqs and m.ui()['popup'] == 0,
               f'confirm answer {ans} starts no download')
    m.confirm_answer = None
    m.confirm_yes = True
    m.tap_pill()
    u = m.ui()
    expect(m.thread is not None and m.thread[0] == PSYMS['pn_umain'] and u['popup'] == 1
           and u['pop_title'] == 'Downloading 1.0.1' and u['pop_count'] == '0%' and u['cancelling'] == 0,
           f'confirm Yes starts download and shows popup ({u["pop_title"]!r}, {u["pop_count"]!r})')
    m.work()
    m.poll(1)
    m.tick(4)
    u = m.ui()
    expect(len(m.installs()) == 1 and u['title'] == 'Update Downloaded' and u['pill'] == 'Install'
           and u['pill2'] == 'Check Again' and u['popup'] == 0 and m.fs[UP.FILE] == pkg and UP.PART not in m.fs,
           f'in-front download auto-installs once and lands on Update Downloaded ({len(m.installs())}, {u["title"]!r})')
    m.poll(3)
    expect(len(m.installs()) == 1, 'auto-install fires only once')
    m.close_up()
    expect(not m.bitmaps, f'confirm test frees all bitmaps ({m.bitmaps})')

    # 2. Failure states: per-code glyph/title/text/pill and Try Again repeats check vs download
    check_cases = {
        PN['NOWIFI']: ({}, {'wifi': -1}),
        PN['NOCLOCK']: ({}, {'wall': 1700000000}),
        PN['NOCERT']: ({}, {'present': set()}),
        PN['CERT']: ({'latest': {'rc': 60, 'code': 0}}, {}),
        PN['UPCHECK']: ({'latest': {'code': 200}}, {}),
        PN['NET']: ({'latest': {'rc': 6, 'code': 0}}, {}),
        PN['STORAGE']: ({}, {'card_mounted': False}),
        PN['MEM']: ({}, {'thread_ok': False}),
    }
    for code, (site_kw, opt) in check_cases.items():
        mc = LVUPReal(UP.Site('1.0.1', pkg=pkg, **site_kw), **opt)
        if 'present' in opt:
            mc.present = set(opt['present'])
        assert mc.open_up() == 0
        mc.tap_pill()
        if mc.thread:
            mc.work()
        mc.poll(1)
        u = mc.ui()
        got = (u['glyph'], u['title'], u['text'] or '', u['pill'])
        expect(got == FAILS[code] and u['popup'] == 0, f'check failure PN {code}: {got} == {FAILS[code]}')
        mc.close_up()
    # Try Again after a failed check repeats the check (not download)
    mr = LVUPReal(UP.Site(latest={'code': 404, 'rc': 22}))
    get_offer(mr)
    expect(mr.ui()['title'] == "Can't check for updates" and mr.ui()['pill'] == 'Try Again', 'failed check offers Try Again')
    site_ok = UP.Site('1.0.1', pkg=pkg)
    mr.curl_site = site_ok
    mr.tap_pill()
    expect(mr.thread is not None, 'Try Again after failed check starts worker')
    mr.work()
    mr.poll(1)
    expect(mr.ui()['title'] == 'Version 1.0.1 available' and len(site_ok.reqs) == 1 and site_ok.reqs[0][0] == UP.LATEST,
           f'Try Again after failed check repeats check ({mr.ui()["title"]!r}, {len(site_ok.reqs)})')
    mr.close_up()

    # Download failures: Card is full, network error, bad package, cert, storage, Wi-Fi lost -> Try Again repeats download
    mcf = LVUPReal(UP.Site('1.0.1', pkg=pkg))
    get_offer(mcf)
    mcf.free_mb = 109
    mcf.tap_pill()
    mcf.poll(1)
    u = mcf.ui()
    expect((u['glyph'], u['title'], u['text'], u['pill']) == FAILS[PN['CARDFULL']]
           and u['popup'] == 0 and mcf.thread is None and mcf.fs[UP.FILE] == UP.OLD,
           f'under 110 MB free shows Card is full ({u["title"]!r}, {u["text"]!r})')
    confirms_before = len(mcf.confirms())
    reqs_before = len(mcf.curl_site.reqs)
    mcf.free_mb = 4096
    mcf.tap_pill()
    expect(mcf.thread is not None and len(mcf.confirms()) == confirms_before,
           'Try Again after Card is full starts download directly without re-asking confirm')
    mcf.work()
    mcf.poll(1)
    mcf.tick(4)
    expect(mcf.ui()['title'] == 'Update Downloaded' and mcf.fs[UP.FILE] == pkg
           and len(mcf.curl_site.reqs) == reqs_before + 1 and mcf.curl_site.reqs[-1][0].endswith('/update.bin'),
           'Try Again after Card is full downloads package without re-checking')
    mcf.close_up()

    dl_fail_cases = {
        PN['NET']: ({'asset': {'rc': 56, 'partial': True}}, {}),
        PN['UPBAD']: ({'pkg': UP.package('1.0.0')}, {}),
        PN['CERT']: ({'asset': {'rc': 60}}, {}),
        PN['STORAGE']: ({}, {'fail': {('rename', UP.FILE)}}),
    }
    for code, (site_kw, opt) in dl_fail_cases.items():
        sd = UP.Site('1.0.1', **{'pkg': pkg, **site_kw})
        md = LVUPReal(sd, **opt)
        get_offer(md)
        md.tap_pill()
        md.work()
        md.poll(1)
        u = md.ui()
        got = (u['glyph'], u['title'], u['text'] or '', u['pill'])
        expect(got == FAILS[code] and u['popup'] == 0 and not md.installs()
               and md.fs[UP.FILE] == UP.OLD and UP.PART not in md.fs,
               f'download failure PN {code}: {got}, old update.bin kept')
        # Try Again repeats download without re-confirming
        sd.asset = {}
        sd.pkg = pkg
        md.fail = set()
        n_conf = len(md.confirms())
        md.tap_pill()
        md.work()
        md.poll(1)
        md.tick(4)
        expect(md.ui()['title'] == 'Update Downloaded' and md.fs[UP.FILE] == pkg and len(md.confirms()) == n_conf,
               f'PN {code}: Try Again repeats download without confirm and succeeds')
        md.close_up()

    # Wi-Fi lost between check and download -> Try Again repeats download once Wi-Fi returns
    mw = LVUPReal(UP.Site('1.0.1', pkg=pkg))
    get_offer(mw)
    mw.wifi = -1
    mw.tap_pill()
    mw.poll(1)
    expect(mw.ui()['title'] == 'Connect to Wi-Fi first' and mw.ui()['pill'] == 'Try Again'
           and mw.ui()['popup'] == 0 and mw.thread is None,
           'Wi-Fi lost before download shows Connect to Wi-Fi first')
    mw.wifi = 4
    n_conf = len(mw.confirms())
    mw.tap_pill()
    mw.work()
    mw.poll(1)
    mw.tick(4)
    expect(mw.ui()['title'] == 'Update Downloaded' and len(mw.confirms()) == n_conf,
           'Try Again after Wi-Fi returns repeats download directly')
    mw.close_up()

    # 3. Cancel button and Back button while popup/download is running cancel cleanly (page stays open)
    site_c = UP.Site('1.0.1', pkg=pkg)
    mc = LVUPReal(site_c)
    get_offer(mc)
    seen = []

    def cancel_hook(url, sent, total):
        if url.endswith('update.bin') and sent == 4000 and not seen:
            mc.nested_tap(160, 284)  # popup Cancel row (VCE_UP_POP_CANCEL_Y=264..304)
            seen.append(mc.ui())

    site_c.asset = {'xfer': cancel_hook, 'chunk': 4000}
    mc.tap_pill()
    mc.work()
    expect(seen and seen[0]['popup'] == 1 and seen[0]['cancelling'] == 1 and seen[0]['pop_count'] == 'Cancelling…',
           f'popup Cancel transitions popup to Cancelling… ({seen[:1]})')
    mc.poll(1)
    u = mc.ui()
    expect(u['popup'] == 0 and u['title'] == 'Download cancelled' and u['pill'] == 'Download and Install'
           and not mc.installs() and mc.fs[UP.FILE] == UP.OLD and UP.PART not in mc.fs and fn(mc, 'pn_job_busy') == 0,
           f'cancelled download closes popup, removes .part, keeps update.bin ({u["title"]!r})')
    site_c.asset = {}
    mc.tap_pill()
    mc.work()
    mc.poll(1)
    mc.tick(4)
    expect(mc.ui()['title'] == 'Update Downloaded' and len(mc.installs()) == 1,
           'Download and Install after cancel completes cleanly')
    mc.close_up()

    # Back while download popup is up cancels instead of leaving the page; Back after cancel leaves page
    site_b = UP.Site('1.0.1', pkg=pkg)
    mb = LVUPReal(site_b)
    get_offer(mb)
    seen_b = []

    def back_hook(url, sent, total):
        if url.endswith('update.bin') and sent == 4000 and not seen_b:
            mb.nested_tap(30, 25)  # navbar Back
            seen_b.append((mb.ui(), [c for c in mb.hist if c[0] == 'navigator_back']))

    site_b.asset = {'xfer': back_hook, 'chunk': 4000}
    mb.tap_pill()
    mb.work()
    mb.poll(1)
    expect(seen_b and seen_b[0][0]['cancelling'] == 1 and seen_b[0][0]['pop_count'] == 'Cancelling…'
           and not seen_b[0][1] and mb.ui()['popup'] == 0 and mb.ui()['title'] == 'Download cancelled',
           'Back while popup is running cancels download and keeps page open')
    calls = mb.tap_at(30, 25)
    expect('navigator_back' in [c[0] for c in calls], f'Back with no popup closes page ({calls})')
    mb.close_up()

    # Waiting for busy job slot: check waits until slot frees; waiting download can be cancelled cleanly
    mw2 = LVUPReal(UP.Site('1.0.1', pkg=pkg))
    assert mw2.open_up() == 0
    mw2.thread = None
    expect(fn(mw2, 'pn_search', mw2.cstr('jazz')) == 0 and mw2.thread is not None, 'podcast search holds job slot')
    search_th = mw2.thread
    mw2.tap_pill()
    expect(mw2.thread is None and mw2.ui()['checking'] == 1 and mw2.ui()['title'] == 'Checking…',
           'check waits while job slot is busy')
    mw2.poll(2)
    expect(mw2.thread is None, 'check keeps waiting until slot frees')
    PCN.work(mw2, search_th)
    mw2.thread = None
    mw2.poll(1)
    expect(mw2.thread is not None and mw2.thread[0] == PSYMS['pn_umain'], 'poll starts check once slot frees')
    mw2.work()
    mw2.poll(1)
    expect(mw2.ui()['title'] == 'Version 1.0.1 available', 'queued check completes to offer')
    # Hold slot again and queue a download, then cancel while waiting
    mw2.thread = None
    expect(fn(mw2, 'pn_search', mw2.cstr('rock')) == 0 and mw2.thread is not None, 'second search holds slot')
    search2 = mw2.thread
    mw2.tap_pill()
    expect(mw2.thread is None and mw2.ui()['popup'] == 1 and mw2.ui()['pop_count'] == '0%',
           'queued download shows 0% popup while waiting for slot')
    mw2.tap_at(160, 284)
    mw2.tick(2)
    expect(mw2.ui()['popup'] == 0 and mw2.ui()['title'] == 'Version 1.0.1 available',
           'Cancel on queued download drops request and restores offer')
    PCN.work(mw2, search2)
    mw2.thread = None
    mw2.poll(2)
    expect(mw2.thread is None, 'nothing starts after cancelled queued download')
    mw2.close_up()

    # 4. Auto-install runs only after a fetched download and only while page is in front (not covered/backgrounded)
    mbg = LVUPReal(UP.Site('1.0.1', pkg=pkg))
    get_offer(mbg)
    mbg.tap_pill()
    expect(mbg.thread is not None and mbg.ui()['popup'] == 1, 'download started before backgrounding')
    mbg.top_main = 0x20001000
    mbg.tick(2)  # lvh_tick records lvh.away = 1
    mbg.work()
    mbg.poll(3)
    expect(not mbg.installs(), 'download completing while covered does NOT auto-install')
    mbg.top_main = L.WIN
    mbg.poll(3)
    mbg.tick(4)
    expect(not mbg.installs() and mbg.ui()['title'] == 'Update Downloaded' and mbg.ui()['popup'] == 0,
           f'returning to front shows Update Downloaded without auto-installing ({len(mbg.installs())}, {mbg.ui()["title"]!r})')
    mbg.tap_pill()
    expect(len(mbg.installs()) == 1, 'manual Install pill invokes tf_update_click once')
    mbg.close_up()

    # Covering with another LVGL page (park/wake) also suppresses auto-install
    mpk = LVUPReal(UP.Site('1.0.1', pkg=pkg))
    get_offer(mpk)
    mpk.tap_pill()
    W2 = L.WIN + 0x1000
    mpk.windows['m1plus_lvgl'] = W2
    r2 = mpk.call(PSYMS['lvtext_open'], a0=mpk.cstr('Notes'), a1=mpk.cstr(''), a2=mpk.cstr('body'), a3=0, count=BIG)
    expect(r2 == 0, f'another LVGL page covers Software Update ({r2})')
    mpk.top_main = W2
    mpk.work()
    fn_w2, cx_w2 = mpk.bound[(W2, O['EVT_DESTROY'])]
    mpk.call(fn_w2, a0=cx_w2, a1=0, count=BIG)
    mpk.top_main = L.WIN
    mpk.poll(3)
    mpk.tick(4)
    expect(not mpk.installs() and mpk.ui()['title'] == 'Update Downloaded' and mpk.ui()['popup'] == 0,
           f'waking from parked LVGL page shows Update Downloaded without auto-install ({len(mpk.installs())})')
    mpk.close_up()

    # 5. Closing/reopening: preserves completed download (no auto-install), resets stale states, cancels active jobs
    mro = LVUPReal(UP.Site('1.0.1', pkg=pkg))
    get_offer(mro)
    mro.tap_pill()
    mro.work()
    mro.poll(1)
    mro.tick(4)
    expect(len(mro.installs()) == 1 and mro.fs[UP.FILE] == pkg, 'completed download before close/reopen')
    mro.close_up()
    expect(mro.open_up() == 0, 'reopen after completed download')
    mro.poll(2)
    expect(mro.ui()['title'] == 'Update Downloaded' and mro.ui()['pill'] == 'Install'
           and mro.ui()['pill2'] == 'Check Again' and not mro.installs(),
           'reopened after completed download shows Update Downloaded and does NOT auto-install')
    mro.close_up()
    mro.fs.pop(UP.FILE)
    expect(mro.open_up() == 0 and mro.ui()['title'] == 'M1+ Music' and mro.ui()['pill'] == 'Check for Update',
           'reopened after update.bin deleted resets to idle')
    mro.close_up()

    # Non-downloaded states (up to date, failed, offer) reset to idle on close/reopen
    for what, site2, want_title in (
        ('up to date', UP.Site('1.0.0'), 'Up to Date'),
        ('failure', UP.Site(latest={'code': 404, 'rc': 22}), "Can't check for updates"),
        ('offer', UP.Site('1.0.1'), 'Version 1.0.1 available'),
    ):
        mx = LVUPReal(site2)
        get_offer(mx)
        expect(mx.ui()['title'] == want_title, f'{what}: reaches {want_title!r}')
        mx.close_up()
        expect(mx.open_up() == 0 and mx.ui()['title'] == 'M1+ Music' and mx.ui()['pill'] == 'Check for Update',
               f'{what}: close and reopen resets to idle')
        mx.close_up()

    # Closing while download is running cancels active job; reopening while still stopping shows Cancelling…
    mcl = LVUPReal(UP.Site('1.0.1', pkg=pkg))
    get_offer(mcl)
    mcl.tap_pill()
    th = mcl.thread
    expect(th is not None and fn(mcl, 'pn_job_busy') == 1, 'download active before close')
    mcl.close_up()
    expect(fn(mcl, 'pn_job_busy') == 1, 'destroy during download cancels worker and waits for it to exit')
    expect(mcl.open_up() == 0, 'reopen while cancelled worker is still finishing')
    u = mcl.ui()
    expect(u['popup'] == 1 and u['cancelling'] == 1 and u['pop_title'] == 'Downloading 1.0.1'
           and u['pop_count'] == 'Cancelling…',
           f'reopen during stopping download shows Cancelling… popup ({u["popup"]}, {u["pop_count"]!r})')
    PCN.work(mcl, th)
    mcl.poll(1)
    u = mcl.ui()
    expect(u['popup'] == 0 and u['title'] == 'Download cancelled' and mcl.fs[UP.FILE] == UP.OLD
           and UP.PART not in mcl.fs and fn(mcl, 'pn_job_busy') == 0 and not mcl.installs(),
           f'cancelled worker finishes cleanly after reopen ({u["title"]!r})')
    mcl.close_up()

    # Closing while check is running cancels active check cleanly
    mck = LVUPReal(UP.Site('1.0.1', pkg=pkg))
    assert mck.open_up() == 0
    mck.tap_pill()
    th_ck = mck.thread
    expect(th_ck is not None and fn(mck, 'pn_up_state') == U['CHECKING'], 'check active before close')
    mck.close_up()
    PCN.work(mck, th_ck)
    expect(fn(mck, 'pn_up_state') == U['IDLE'] and fn(mck, 'pn_job_busy') == 0,
           'closing during check cancels worker cleanly back to IDLE')
    expect(not mck.bitmaps, f'update_state_tests frees all bitmaps ({mck.bitmaps})')


SECTIONS = [bh_tests, plcover_tests, lockwp_tests, text_tests, radioinfo_tests, songinfo_tests, songinfo_tabs_tests, covlist_tests, update_tests, update_state_tests]
