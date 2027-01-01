"""The Tape page (patch/tape.c, tools/tape_art.py, tools/pod_ui.py build_tape_page, docs/modules/tape.md): a landscape, fullscreen cassette Now Playing page on the portrait panel.

What is proved, on the real compiled payload under Unicorn (the stock calls it makes mocked, the glyphs and bitmaps real memory):
  * the numbers of offsets.inc against tools/tape_art.py (the geometry, the text fields), the built asset (a fullscreen window, one 320 x 480 view, a hidden font label,
    the four installed pictures with the sizes the payload loads), and that the pictures are the generator's output pixel for pixel;
  * the rotation, drawing: landscape (x, y) is the frame's row x, column 319 - y: a glyph block drawn at a known landscape place lands there and nowhere else, clipped to its field's
    rectangle, and the field is restored from the shell before it is drawn again;
  * the rotation, touch: portrait pointer events become landscape ones: a tap on the top left screw (50 x 50 px, drawn darker and turned while held) closes, a tap elsewhere
    plays / pauses, a swipe left or right changes the track (the text follows the finger, the reels wind until the new one is there), one down closes; stock's two edges are left alone;
  * the tape: pack radii (r_supply^2 + r_takeup^2 constant, 16 .. 66 px), the packs seen only through the holes and the clear window, the hubs turning only while playing and
    repeating every 120 degrees, the marks, an invalidate that covers only what changed;
  * the status line (VOL | format | clock | battery, 12 or 11 px, the clock dropped first, then the format) with the shipped font's real advances against tools/tape_art.py;
  * the page's life: one timer retimed with timer_modify, removed on to-background and destroy, no sound.
The emulated frames are written to out/preview/tape-emu-*.png (what the panel would show, turned back to landscape)."""
import math, os, struct
from harness import *   # noqa: F401,F403  (test/patch.py initialises the harness before loading a module)
import mod_icons, tape_art, vinyl_art
from PIL import Image, ImageChops

UI = os.path.join('rootfs', 'release/assets/default/raw/ui/m1plus_tape.bin')
EVT_DOWN, EVT_MOVE, EVT_UP, EVT_ABORT = O['EVT_POINTER_DOWN'], O['EVT_POINTER_MOVE'], O['EVT_POINTER_UP'], O['EVT_POINTER_ABORT']
EVT_BG, EVT_FG, EVT_DESTROY, EVT_PAINT = O['EVT_WINDOW_TO_BG'], O['EVT_WINDOW_TO_FG'], O['EVT_DESTROY'], O['EVT_AFTER_PAINT']
WIN = 0x24200000
SYSBAR = pod.DATA['SYSTEM_BAR'][0]
THEME_FILE = '/mnt/data/m1plus/cassette-theme'
BG_FILE = '/mnt/data/m1plus/appearance-background'
THEMES = tape_art.THEME_NAMES
W, H = O['TP_W'], O['TP_H']                       # landscape 480 x 320
FIELDS = ('title', 'artist', 'album', 'times', 'big', 'model', 'status', 'spec')   # the label's; 'badge' (the sticker) is on the shell
OUT = os.path.join(ROOT, 'out', 'preview')


def px(landscape_xy):
    """The frame's (column, row) of a landscape point: the quarter turn the payload and tools/tape_art.py share."""
    x, y = landscape_xy
    return W_PHYS - 1 - y, x
W_PHYS = H


def land(col, row):
    """The landscape point of a frame pixel."""
    return row, H - 1 - col


class TM(Machine):
    """The machine plus what the page calls that the shared mocks do not know: the player's status, the playing time, the quick clicks, the status bar, the font
    (real advances of the shipped font when `font` is set, else the shared block mock) and the invalidate's rectangle."""
    def __init__(self, font=None):
        super().__init__()
        self.status, self.pt, self.cmds, self.rects = 2, None, [], []
        self.window = self.top_main = self.windows['m1plus_lvgl_fs'] = WIN
        self.load_image = 0
        self.canvas = self.canvas_mem = self.alloc(0x80)
        for w in ('lv_view', 'pgbar_battery', 'img_battery', 'label_volume'): Machine.widget(self, w)
        self.setword(SYSBAR, self.alloc(0x80))
        self.props[(self.widgets['pgbar_battery'], 'value')] = 60
        self.battery_img, self.volume = 'bar_power', '42'
        self.wall = 1800000000 + 13 * 3600 + 7 * 60    # 21:07 at +8 (the harness' tz) is set below
        self.tz = 8 * 3600
        self.mode = 0
        self.stb_font = font
        self.fm, self.font = 0x24400000, 0x24400100
        self.mock_ms = 1000
        self.info = dict(bitrate=915000, rate=44100, fmt='FLAC', bits=16)   # mclGetInfo's record (optional 'pos' and 'len' at +8 and +0xc: 0 is a record the player has not filled in yet); None: the player has no stream
        self.info_calls = 0
        self.view = self.widgets['lv_view']
        # the view as a widget struct (demo's own widget_to_local walks x, y and the parent): window (0, 0) > view (0, 0)
        win = self.alloc(0x80)
        for off, v in ((0, 0), (4, 0), (8, 320), (0xc, 480), (0x44, 0)): self.setword(win + off, v)
        for off, v in ((0, 0), (4, 0), (8, 320), (0xc, 480), (0x44, win)): self.setword(self.view + off, v)
        self.images = {n: self.png(n) for n in tape_art.NAMES}
        for n in ('mclGetPlayStatus', 'playpause_quick_click', 'next_quick_click', 'prev_quick_click', 'get_playtimeandlength', 'widget_get_text', 'time_now_ms', 'mclGetInfo'):
            self.handlers[pod.FUNCTIONS[n][2]] = n
        self.handlers[PSYMS['ly_font']] = 'ly_font'
        self.glyph_calls = 0
        self._lit = True
        self.screen(True)

    def screen(self, lit):
        self._lit = bool(lit)
        super().screen(lit)

    def png(self, n):
        im = asset_image(n)
        return (im.width, im.height, im.tobytes())

    def _hook(self, u, address, size, _):
        name = self.handlers.get(address, '')
        a0, a1, a2, a3 = (u.reg_read(r) for r in (UC_MIPS_REG_A0, UC_MIPS_REG_A1, UC_MIPS_REG_A2, UC_MIPS_REG_A3))
        ret = None
        if name == 'mclGetPlayStatus': ret = self.status
        elif name == 'ly_font': ret = self.font
        elif name in ('image_manager', 'image_manager_unload_all'): ret = 1   # (the background changes: pal_apply)
        elif name == 'time_now_ms': ret = self.mock_ms
        elif name == 'clock_gettime':
            self.u.mem_write(a1, struct.pack('<ii', self.mock_ms // 1000, self.mock_ms % 1000 * 1000000)); ret = 0
        elif name == 'mclGetInfo':   # the 0x34 byte record: bit/s, Hz, the codec's name at 0x10, bits at 0x30
            self.info_calls += 1
            i = self.info or dict(bitrate=0, rate=0, fmt='', bits=0)
            self.u.mem_write(a0, struct.pack('<iiii32si', i['bitrate'], i['rate'], i.get('pos', 0), i.get('len', 0), i['fmt'].encode(), i['bits'])); ret = 1
        elif name == 'playpause_quick_click':
            self.calls.append(('playpause_quick_click',)); self.cmds.append(('playpause',)); self.status = 2 if self.status != 2 else 3; ret = 1
        elif name in ('next_quick_click', 'prev_quick_click'):
            self.calls.append((name, a1)); self.cmds.append((name[:4], self.word(a0 + 8), a1)); ret = 1
        elif name == 'get_playtimeandlength':
            if self.pt: self.setword(a0, self.pt[0]); self.setword(a1, self.pt[1])
            ret = 1 if self.pt else 0
        elif name == 'widget_get_text':   # the volume label's wide text (m1_text_utf8 encodes it)
            ret = self.alloc(4 * len(self.volume) + 4); self.u.mem_write(ret, struct.pack(f'<{len(self.volume) + 1}I', *map(ord, self.volume), 0))
        elif name == 'widget_get_prop_str':
            prop = self.read_cstr(a1)
            ret = self.cstr(self.battery_img) if prop == 'image' else a2
        elif name == 'widget_invalidate_force':
            self.rects.append(struct.unpack('<4i', self.u.mem_read(a1, 16)) if a1 else None); ret = 0
        elif name == 'font_get_vmetrics' and self.stb_font is not None:   # the 8 byte struct through the hidden pointer in $a0: the baseline below the line top, descent, line gap
            self.u.mem_write(a0, struct.pack('<hhi', self.stb_font.baseline(a2), -4, 2)); ret = a0
        elif name == 'font_get_glyph' and self.stb_font is not None:   # the shipped font through the stb model (tools/stb_raster.py): bitmap, bearing and advance as AWTK's
            self.glyph_calls += 1
            g = self.stb_font.glyph(chr(a1))
            if not g: ret = 0x10
            else:
                x0, y0, w, h, rows = self.stb_font.bitmap(g, a2)
                data = self.malloc(max(1, w * h)); self.u.mem_write(data, bytes(v for r in rows for v in r) or b'\0')
                self.u.mem_write(a3, struct.pack('<hhHHHBBI', x0, y0, w, h, self.stb_font.step(g, a2) - 1, 0, 0, data)); ret = 0
        if ret is None: return super()._hook(u, address, size, _)
        u.reg_write(UC_MIPS_REG_V0, ret & 0xffffffff)
        u.reg_write(UC_MIPS_REG_PC, u.reg_read(UC_MIPS_REG_RA))

    # ---- the world
    def song(self, title, artist='Artist', album='Album', path='/mnt/mmc/m/1.flac', name='1.flac', rid=1):
        return self.record(album=album, artist=artist, path=path, title=title, name=name, rid=rid)

    def playing(self, title='So What', artist='Miles Davis', album='Kind of Blue', pos=14, length=562, path='/mnt/mmc/m/so-what.flac'):
        self.play([self.song(title, artist, album, path=path, name=os.path.basename(path))], 0)
        self.pt = (pos, length)

    def open(self):
        self.calls = []; self.rects = []
        ret = self.call(PSYMS['tape_open'], count=400000000)
        return ret & 0xffffffff

    def open_idle(self):
        self.calls = []; self.rects = []
        return self.call(PSYMS['tape_open_idle'], count=400000000) & 0xffffffff

    def _flush_lv(self):
        ic = self.icount if self.counting else 0
        calls0 = list(self.calls)
        self.mock_ms += 1
        self.call(PSYMS['lvh_tick'], a0=0, count=400000000)
        self.mock_ms -= 1
        self.calls = calls0 + self.calls
        if self.counting: self.icount = ic + self.icount

    def first(self, settle_deck=True):
        """Run LVGL's initial frame (and tp_work if the page opened while dark), settling the Walkman insert slide + bounce."""
        self.calls = []; self.rects = []
        self.call(PSYMS['lvh_tick'], a0=0, count=400000000)
        if self._lit:
            if settle_deck:
                self.call(PSYMS['lvh_tick'], a0=0, count=400000000)   # starts DK_IN clock after load
                self.mock_ms += O['TP_DECK_IN_MS'] + O['TP_DECK_BOUNCE_MS']
                self.call(PSYMS['lvh_tick'], a0=0, count=400000000)
            self._flush_lv()

    def eject(self):
        """Finish an active Walkman close slide (screw eject or drag-down commit; returns all calls made)."""
        self.tick(O['TP_DECK_OUT_MS'] + 10)
        return list(self.calls)

    def swap_settle(self):
        """Finish a staged cassette crossfade (Look 2 stage if due -> DK_SWAP 220 ms crossfade)."""
        self.call(PSYMS['lvh_tick'], a0=0, count=400000000)
        calls1, rects1 = list(self.calls), list(self.rects)
        self.call(PSYMS['lvh_tick'], a0=0, count=400000000)
        calls1 += self.calls; rects1 += self.rects
        self.mock_ms += O['TP_DECK_SWAP_MS']
        self.call(PSYMS['lvh_tick'], a0=0, count=400000000)
        if self._lit: self._flush_lv()
        self.calls = calls1 + self.calls
        self.rects = rects1 + self.rects

    def look(self, ms=1):
        """One timer tick alone, `ms` later (tick() is two: the page's look, then the frame LVGL draws from it)."""
        self.mock_ms += ms
        self.calls = []; self.rects = []
        self.call(PSYMS['lvh_tick'], a0=0, count=400000000)

    def tick(self, ms=70):
        self.mock_ms += ms
        self.setword(PSYMS['tp_next_ms'], self.mock_ms)
        self.calls = []; self.rects = []
        self.call(PSYMS['lvh_tick'], a0=0, count=400000000)
        if self._lit: self._flush_lv()

    def paint(self):
        ev = self.paint_event()
        self.blits = []
        self.call(PSYMS['lvh_on_paint'], a0=WIN, a1=ev, count=200000000)
        return list(self.blits)

    def frame_bitmap(self):
        """(data address, w, h) of the LVGL display bitmap (lvh.bitmap)."""
        bmp = self.word(PSYMS['lvh'] + 12)
        if bmp and bmp in self.bitmaps:
            return self.bitmaps[bmp]
        ptr = self.word(PSYMS['tp'])
        return (ptr, 320, 480)

    def shell_bitmap(self):
        """(data address, w, h) of tp.base (the finished shell before reels/text)."""
        return [v for v in self.bitmaps.values() if v[1:] == (320, 480)][0]

    def frame(self):
        data, w, h = self.frame_bitmap()
        return bytes(self.u.mem_read(data, w * h * 4))

    def landscape(self):
        """The frame as the landscape picture it holds: turned back (rotate 90 degrees counterclockwise)."""
        return Image.frombytes('RGBA', (320, 480), self.frame()).transpose(Image.ROTATE_90)

    def pixel(self, x, y):
        """The frame's pixel at landscape (x, y) as (r, g, b, a)."""
        data, w, h = self.frame_bitmap()
        col, row = px((x, y))
        return tuple(self.u.mem_read(data + (row * w + col) * 4, 4))

    # ---- pointer events at PORTRAIT coordinates (what the panel reports)
    def ptr(self, kind, col, row, t=0):
        e = self.alloc(0x30); self.u.mem_write(e, bytes(0x30))
        self.setword(e, {'down': EVT_DOWN, 'move': EVT_MOVE, 'up': EVT_UP, 'abort': EVT_ABORT}[kind]); self.setword(e + 8, t); self.setword(e + 0x18, col); self.setword(e + 0x1c, row)
        if t: self.mock_ms = max(self.mock_ms, t)
        self.calls = []; self.rects = []
        self.call(PSYMS['lvh_on_touch'], a0=0, a1=e, count=4000000)
        calls = list(self.calls)
        self.call(PSYMS['lvh_tick'], a0=0, count=400000000)
        calls += self.calls
        self.mock_ms += 1
        self.call(PSYMS['lvh_tick'], a0=0, count=400000000)
        self.mock_ms -= 1
        self.calls = calls + self.calls

    def gesture(self, a, b, dt=120):
        """A finger from landscape point a to b (drawn in landscape, delivered in the panel's coordinates): the calls of the whole gesture."""
        calls = []
        (c0, r0), (c1, r1) = px(a), px(b)
        t0 = self.mock_ms + 20
        self.ptr('down', c0, r0, t0); calls += self.calls
        for i in range(1, 5):
            self.ptr('move', c0 + (c1 - c0) * i // 4, r0 + (r1 - r0) * i // 4, t0 + dt * i // 4); calls += self.calls
        self.ptr('up', c1, r1, t0 + dt); self.calls = calls + self.calls
        return list(self.calls)


def machine(font=None, playing=True, status=2, theme=0, light=0, **kw):
    m = TM(font)
    if light: m.fs[BG_FILE] = b'2\n'
    m.status = status
    if theme is not None: m.fs[THEME_FILE] = b'%d\n' % theme   # None: nothing saved (Auto)
    if playing: m.playing(**kw)
    return m


def opened(**kw):
    m = machine(**kw)
    assert m.open() == 0
    m.timers = []
    m.first()
    return m


def real_font():
    """The shipped font through the stb model (tools/stb_raster.py), as AWTK rasterises and measures it."""
    from stb_raster import StbFont
    return StbFont(os.path.join(WORK, 'rootfs', 'release/assets/default/raw/fonts/default.ttf'))


def dump(m, name):
    os.makedirs(OUT, exist_ok=True)
    m.landscape().convert('RGB').save(os.path.join(OUT, f'tape-emu-{name}.png'))


def number_tests(ctx):
    """offsets.inc and tools/tape_art.py say the same."""
    expect = ctx.expect
    A = tape_art
    expect((O['TP_W'], O['TP_H']) == (A.W, A.H) == (480, 320), 'the landscape picture is 480 x 320')
    expect((O['TP_TOP_X'], O['TP_TOP_Y'], O['TP_TOP_X'] + O['TP_TOP_W'], O['TP_TOP_Y'] + O['TP_TOP_H']) == A.TOP_RECT, f'tape_top\'s rectangle {A.TOP_RECT}')
    expect((O['TP_REEL_X0'], O['TP_REEL_X1'], O['TP_REEL_Y']) == (*A.REEL_CX, A.REEL_CY) and O['TP_HOLE_R'] == A.HOLE_R and O['TP_HUB_R'] == A.HUB_R, 'the reels\' places, the hole and the hub')
    expect((O['TP_PACK_MIN'], O['TP_PACK_MAX'], O['TP_HUB_PX'], O['TP_SPRITES']) == (A.PACK_MIN, A.PACK_MAX, A.HUB_PX, A.SPRITES), 'the tape pack\'s radii, the hub sprite and its 24 frames')
    expect((O['TP_CLEAR_X0'], O['TP_CLEAR_Y0'], O['TP_CLEAR_X1'], O['TP_CLEAR_Y1']) == A.CLEAR and O['TP_CLEAR_R'] == 4, f'the clear window {A.CLEAR}, corners 4 px')
    expect(O['TP_MARK_PX'] == A.MARK_PX and [(O['TP_PLAY_X'], O['TP_PLAY_Y'], O['TP_PLAY_X'] + A.MARK_PX, O['TP_PLAY_Y'] + A.MARK_PX),
                                              (O['TP_REPEAT_X'], O['TP_REPEAT_Y'], O['TP_REPEAT_X'] + A.MARK_PX, O['TP_REPEAT_Y'] + A.MARK_PX),
                                              (O['TP_SCREW_X'], O['TP_SCREW_Y'], O['TP_SCREW_X'] + A.MARK_PX, O['TP_SCREW_Y'] + A.MARK_PX)] == A.mark_rects(), 'the marks\' cells, the close screw\'s the third')
    expect(THEMES == ('normal', 'chrome', 'metal') and set(A.THEMES) == set(THEMES), 'three themes in the saved order: Normal (0), Chrome (1), Metal (2)')
    expect(O['TP_SCREW_X'] == A.mark_rects()[2][0] and A.CLOSE_RECT == (O['TP_CLOSE_X0'], O['TP_CLOSE_Y0'], O['TP_CLOSE_X1'], O['TP_CLOSE_Y1']), 'the close screw\'s cell and touch area')
    expect(O['TP_LUT_N'] > (2 * (A.PACK_MAX + 1)) ** 2, 'the distance table reaches a full pack')
    expect(O['TP_PLAY_MS'] < O['TP_IDLE_MS'] and 60 <= O['TP_PLAY_MS'] <= 80, 'the timer: 70 ms while playing, 500 ms paused')
    d = built_demo_bytes(); image = bytearray(d)
    expect(all(struct.unpack_from('<I', d, pod.fileoff(image, a))[0] == old for a, old, _ in pod.TAPE_PINS) and len(pod.TAPE_PINS) == 3,
           'the stock words the page relies on are as pinned: widget_invalidate_force passes its rectangle (16 bytes, the widget\'s own coordinates) to widget_invalidate')
    # the label's fields: rectangles that do not overlap, inside the label, text boxes inside their rectangle
    rects = {n: A.TEXT[n]['rect'] for n in FIELDS}
    over = [(a, b) for i, a in enumerate(FIELDS) for b in FIELDS[i + 1:]
            if min(rects[a][2], rects[b][2]) > max(rects[a][0], rects[b][0]) and min(rects[a][3], rects[b][3]) > max(rects[a][1], rects[b][1])]
    expect(not over, f'the text fields\' rectangles do not overlap ({over})')
    lab = A.LABEL
    expect(all(lab[0] <= r[0] and r[2] <= lab[2] and lab[1] <= r[1] and r[3] <= lab[3] for r in rects.values()), 'every field is on the label')
    for n in FIELDS:
        f = A.TEXT[n]; r = f['rect']
        expect(r[1] <= f['y'] - f['px'] // 2 and f['y'] + f['px'] // 2 <= r[3] and r[0] <= f['x'] <= r[2], f'{n}: the line fits its rectangle')
    # the fields in the payload: the table in tape.c is the python one (read through what the payload draws, below); here the band stays whole
    expect(A.TEXT['big']['rect'][1] > 101 and A.TEXT['big']['rect'][3] < 191, 'the big A stays inside the band\'s edge lines')


def asset_tests(ctx):
    expect = ctx.expect
    # the pictures: sizes the payload loads, the generator's output pixel for pixel, no image in the tree is bigger than the budget
    sizes = {'tape_top': (74, 280), 'tape_top_pill': (74, 280), 'tape_screw': (26, 26), 'tape_tex': (320, 480),
             'tape_badge': (24, 52), 'tape_hubs_big': (56, 672),
             'tape_mat_clear_d': (320, 480), 'tape_mat_clear_l': (320, 480)}
    for t in THEMES: sizes.update({f'tape_shell_{t}': (320, 480), f'tape_hubs_{t}': (56, 1344), f'tape_marks_{t}': (26, 78)})
    gen = tape_art.images()
    for n, size in sizes.items():
        im = asset_image(n)
        built = open(asset_path(n), 'rb').read()
        expect(im.size == size == gen[n].size and built == open(os.path.join(mod_icons.PNG, n + '.png'), 'rb').read() and same_pixels(built, gen[n]), f'{n}: {size}, the generator\'s PNG pixel for pixel')
    expect(set(sizes) == set(tape_art.NAMES) and len(sizes) == 17, 'the pictures: eight shared and three a theme (shell, hubs, marks)')
    expect((tape_art.TOP_RECT[2] - tape_art.TOP_RECT[0], tape_art.TOP_RECT[3] - tape_art.TOP_RECT[1]) == (280, 74), 'tape_top: 280 x 74 landscape, 74 x 280 turned')
    total = sum(os.path.getsize(asset_path(n)) for n in sizes) + os.path.getsize(asset_path('pod_ic_tape'))
    per = {t: sum(os.path.getsize(asset_path(f'{n}_{t}')) for n in tape_art.PER_THEME) for t in THEMES}
    shared = sum(os.path.getsize(asset_path(n)) for n in tape_art.SHARED)
    print('  tape pictures: shared %d bytes, a theme %s (row icon %d)' % (shared, per, os.path.getsize(asset_path('pod_ic_tape'))))
    expect(total < 500000, f'the pictures add {total} bytes to the rootfs (under budget)')
    tex = asset_image('tape_tex'); tr, tg = tex.getchannel('R'), tex.getchannel('G')
    expect(tex.getextrema()[3] == (255, 255) and tg.getextrema()[1] <= 24 and tr.getextrema()[1] <= 200 and all(v % tape_art.GAIN_STEP == 0 for v in set(tr.tobytes())),
           f'tape_tex: opaque, the grain\'s amplitude at most 24 ({tg.getextrema()}), the knurl\'s strength in steps of {tape_art.GAIN_STEP} ({tr.getextrema()})')
    land = tex.transpose(Image.ROTATE_90)   # landscape: non-periodic grain on shell and paper, zero periodic knurl (no Moire), nothing off the cassette
    expect(land.getpixel((20, 150))[0] == 0 and land.getpixel((240, 50))[0] == 0 and land.getpixel((20, 150))[1] > 0 and land.getpixel((240, 50))[1] > 0 and land.getpixel((1, 1))[:2] == (0, 0),
           'tape_tex: non-periodic matte grain on shell and paper, no periodic knurl, nothing off the cassette')
    for t in THEMES:
        shell = asset_image(f'tape_shell_{t}')
        expect(shell.getpixel((0, 0))[3] == 255 and shell.convert('RGB').getpixel((0, 0)) != (0, 0, 0) and shell.convert('RGB').getpixel((160, 5)) != shell.convert('RGB').getpixel((160, 240)), f'{t}: the shell is opaque')
    expect(len({asset_image(f'tape_shell_{t}').tobytes() for t in THEMES}) == 3 and len({asset_image(f'tape_marks_{t}').tobytes() for t in THEMES}) == 2, 'the themes differ in their shell; the marks are in the band\'s ink (Metal\'s is gold, the others white)')
    # tape_top is transparent over the clear window's middle and the label, opaque on the gear ring
    top = asset_image('tape_top')
    expect(top.getpixel((74 - 1 - (147 - 110), 150 - 100))[3] == 0, 'tape_top: the hole\'s inside is transparent (the tape and the hub show)')
    ring = max(top.getpixel((74 - 1 - (147 - 110), x - 100))[3] for x in (110, 111, 112, 165, 166, 167))
    expect(ring > 200, f'tape_top: the gear ring is opaque (alpha {ring})')
    # the hub sprites: 24 frames of 5 degrees = one 120 degree cycle (the ring's 6 teeth repeat every 60, the drive's 3 spokes every 120), all different
    for t in THEMES:
        hubs = asset_image(f'tape_hubs_{t}')
        cell = lambda i: hubs.crop((0, i * 56, 56, i * 56 + 56)).tobytes()
        expect(len({cell(i) for i in range(24)}) == 24, f'{t}: the 24 hub frames are all different')
        marks = asset_image(f'tape_marks_{t}')
        cl = [marks.crop((0, i * 26, 26, i * 26 + 26)).tobytes() for i in range(3)]
        expect(len(set(cl)) == 3 and all(any(c[i] for i in range(3, len(c), 4)) for c in cl), f'{t}: play, pause and repeat: three different marks with ink')
    # with a cover: the mats' black holes are round the reels' centres and under the opaque part of every hub frame (a hole past it shows as a dark crescent on one side)
    for mat, hub, frames in (('clear_l', 'big', 12), ('clear_d', 'big', 12)):
        mode = asset_image(f'tape_mat_{mat}').transpose(Image.ROTATE_90).getchannel('B')
        solid = [f.getchannel('A').point(lambda v: 255 * (v >= 250)) for f in cells(f'tape_hubs_{hub}', 56, frames)]
        for cx in tape_art.REEL_CX:
            hole = mode.crop((cx - 32, tape_art.REEL_CY - 32, cx + 32, tape_art.REEL_CY + 32)).point(lambda v: 255 * (v == 255))
            centred = all(hole.tobytes() == hole.transpose(f).tobytes() for f in (Image.FLIP_LEFT_RIGHT, Image.FLIP_TOP_BOTTOM))
            inner = hole.crop((4, 4, 60, 60))
            covered = hole.getbbox()[0] >= 4 and hole.getbbox()[2] <= 60 and all(ImageChops.darker(inner, a).tobytes() == inner.tobytes() for a in solid)
            expect(centred and covered, f'tape_mat_{mat}: the hole at x {cx} is centred on the reel and under the hub ({hole.getbbox()})')
        code, r = 1, 37
        pill = mode.crop((90, 100, 390, 194)).point(lambda v: 255 * (v in (code, 255))).getbbox()
        want = (tape_art.REEL_CX[0] - r - 90, tape_art.REEL_CY - r - 100, tape_art.REEL_CX[1] + r - 90, tape_art.REEL_CY + r - 100)
        expect(pill == want, f'tape_mat_{mat}: the window\'s round ends are circles round the reels ({pill}, not {want})')
    sc = asset_image('tape_screw')
    expect(any(sc.tobytes()[i] for i in range(3, 26 * 26 * 4, 4)), 'the pressed screw has ink')


# The reference model: the page's picture computed in landscape from the design (docs/modules/tape.md), pixel for pixel, to be equal to what the payload draws into the turned frame.
_CACHE = {}


def shell_land(theme='normal'):
    # the installed shell with the grain and the knurl the page lays on when it opens (tape_art.finish, the page's tp_finish), then turned: the frame is the picture turned clockwise,
    # counterclockwise gives landscape back
    if ('shell', theme) not in _CACHE: _CACHE['shell', theme] = tape_art.finish(asset_image(f'tape_shell_{theme}'), asset_image('tape_tex')).convert('RGBA').transpose(Image.ROTATE_90)
    return _CACHE['shell', theme].copy()


def cover_px(kind):
    """A sample cover already at the size the page loads (so the loader's area average is the picture itself): its pixels, row by row."""
    n = tape_art.WASH_SRC
    if ('px', kind) not in _CACHE:
        im = Image.new('RGB', (n, n), kind) if isinstance(kind, tuple) else vinyl_art.cover(kind, n)
        _CACHE['px', kind] = tuple(im.getpixel((x, y))[:3] for y in range(n) for x in range(n))
    return _CACHE['px', kind]


def add_cover(m, kind, artist='Miles Davis', album='Kind of Blue', path=None):
    """`kind` as the album's cached cover, or as the picture file `path`."""
    path = path or art_file(album_key(artist, album))
    m.files[path] = 9000
    m.images['file://' + path] = (tape_art.WASH_SRC, tape_art.WASH_SRC, b''.join(bytes(p) + b'\xff' for p in cover_px(kind)))


def covered(kind, strip=None, sys_light=0):
    """The shell and label under the cover `kind`, landscape; `strip`: the strip from another picture."""
    if ('cover', kind, sys_light) not in _CACHE:
        px_ = cover_px(kind); mat = asset_image('tape_mat_clear_l' if sys_light else 'tape_mat_clear_d')
        _CACHE['cover', kind, sys_light] = tape_art.cover_label(mat, px_, strip, sys_light).convert('RGBA').transpose(Image.ROTATE_90)
    return _CACHE['cover', kind, sys_light].copy()


def cells(name, cell, n):
    if name not in _CACHE:
        sheet = asset_image(name)
        _CACHE[name] = [sheet.crop((0, i * cell, cell, i * cell + cell)).transpose(Image.ROTATE_90) for i in range(n)]
    return [c.copy() for c in _CACHE[name]]


def blend(v, c, a):
    """tp_mix: c over v by a (of 255), per channel floor((v (256 - w) + c w) / 256), w = a + (a >> 7); opaque."""
    w = a + (a >> 7); iw = 256 - w
    return ((v[0] * iw + c[0] * w) >> 8, (v[1] * iw + c[1] * w) >> 8, (v[2] * iw + c[2] * w) >> 8, 255)


_LUT_N = O['TP_LUT_N']
_LUT = tuple(math.isqrt(i << 6) for i in range(_LUT_N))


def lut(d2h): return _LUT[d2h] if d2h < _LUT_N else -1


def py_radii(pos, length):
    """tp_radii: the packs' radii in 1/16 px."""
    p = pos * 65536 // length if length > 0 else 0
    p = min(p, 65536)
    take2 = 16 * 16 * 256 + ((66 * 66 - 16 * 16) * p >> 8)
    return math.isqrt(66 * 66 * 256 + 16 * 16 * 256 - take2), math.isqrt(take2)   # (supply, take-up)


def py_pack(under, d, R, dx, dy, pk=(tape_art.PK_BASE, tape_art.PK_HI)):
    """tp_pack: the colour is tape_art.pack_rgb (the device's integer arithmetic, written once for the preview and here), the rim blended by the pixel's coverage."""
    if d < 0 or d > R + 8: return under
    cov = R + 8 - d
    if cov > 16: cov = 16
    c = tape_art.pack_rgb(d, R, dx, dy, pk) + (255,)
    return c if cov >= 16 else blend(under, c, cov * 255 // 16)


_CX0, _CY0, _CX1, _CY1, _CR = O['TP_CLEAR_X0'], O['TP_CLEAR_Y0'], O['TP_CLEAR_X1'], O['TP_CLEAR_Y1'], O['TP_CLEAR_R']
_CR2 = _CR * _CR


def py_clear(x, y):
    if not (_CX0 <= x < _CX1 and _CY0 <= y < _CY1): return False
    qx = _CX0 + _CR if x < _CX0 + _CR else (_CX1 - 1 - _CR if x > _CX1 - 1 - _CR else x)
    qy = _CY0 + _CR if y < _CY0 + _CR else (_CY1 - 1 - _CR if y > _CY1 - 1 - _CR else y)
    return (x - qx) ** 2 + (y - qy) ** 2 <= _CR2


STYLE_FIELDS = {
    'title':  dict(x=106, y=54,  px=22, anchor='l', bold=True,  room=328, rect=(102, 41, 439, 67),  colour='ink'),
    'artist': dict(x=106, y=75,  px=16, anchor='l', bold=False, room=202, rect=(102, 67, 311, 87),  colour='ink'),
    'album':  dict(x=106, y=94,  px=13, anchor='l', bold=False, room=205, rect=(102, 87, 315, 103), colour='sub'),
    'times':  dict(x=436, y=94,  px=12, anchor='r', bold=False, room=100, rect=(325, 87, 440, 103), colour='sub'),
    'big':    dict(x=65,  y=147, px=44, anchor='m', bold=True,  room=56,  rect=(39, 118, 97, 178),  colour='band_ink'),
    'model':  dict(x=46,  y=212, px=12, anchor='l', bold=False, room=130, rect=(41, 197, 175, 224), colour='print'),
    'status': dict(x=436, y=212, px=12, anchor='r', bold=False, room=212, rect=(219, 200, 441, 225), colour='sub'),
    'spec':   dict(x=436, y=75,  px=11, anchor='r', bold=False, room=124, rect=(311, 67, 440, 87),  colour='print'),
    'badge':  dict(x=71,  y=211, px=11, anchor='m', bold=True,  room=44,  rect=(46, 200, 98, 224),  colour='badge_ink'),
}


class Ref:
    """The page's landscape picture for a state: the shell, the reels (packs from the position, hub frames), the marks and the text fields drawn so far."""
    def __init__(self, font, theme='normal', cover=None, sys_light=0):
        self.theme_name = theme; self.theme = tape_art.THEMES[theme]; self.shell = covered(cover, sys_light=sys_light) if cover else shell_land(theme); self.cover = cover; self.img = self.shell.copy(); self.font = font
        style = cover is not None
        if 'top' not in _CACHE: _CACHE['top'] = asset_image('tape_top').transpose(Image.ROTATE_90)
        if 'top_pill' not in _CACHE: _CACHE['top_pill'] = asset_image('tape_top_pill').transpose(Image.ROTATE_90)
        self.top = _CACHE['top_pill'] if style else _CACHE['top']
        self.hubs, self.marks = cells(f'tape_hubs_{theme}', 56, 24), cells(f'tape_marks_{theme}', 26, 3) + cells('tape_screw', 26, 1)
        if style:
            self.hubs_big = cells('tape_hubs_big', 56, 12)
            small = tape_art.reduce_cells(cover_px(cover))
            self.style_light = bool(sys_light)
            self.hue128 = tape_art.cover_hue(small)
            self.style_ink, _ = tape_art.adaptive_ink(self.hue128, self.style_light)
            strip, px, py = tape_art.print_strip(cover_px(cover)), O['TP_PLAY_X'], O['TP_PLAY_CENTER_Y']
            self.style_ink['band_ink'] = tape_art.strip_ink(strip, (46, 128, 84, 166)); self.mark_ink = tape_art.strip_ink(strip, (px, py, px + 26, py + 26))
            self.hub_lut = [tape_art.colorize_luma(i, self.hue128, 130) for i in range(256)]
        else:
            self.hubs_big = self.hue128 = self.style_ink = self.hub_lut = None
            self.style_light = 0

    def reels(self, pos, length, hub=(0, 5), rect=None):
        rs, rt = py_radii(pos, length)
        T0, T1, T2, T3 = O['TP_TOP_X'], O['TP_TOP_Y'], O['TP_TOP_X'] + O['TP_TOP_W'], O['TP_TOP_Y'] + O['TP_TOP_H']
        x0, y0, x1, y1 = rect or (T0, T1, T2, T3)
        sh, im, top, cy = self.shell.load(), self.img.load(), self.top.load(), O['TP_REEL_Y']
        rx0, rx1 = O['TP_REEL_X0'], O['TP_REEL_X1']
        big = self.hubs_big is not None
        pk = tape_art.STYLE_PACK if big else self.theme['pack']
        lut_arr, lut_n = _LUT, _LUT_N
        pack_rgb = tape_art.pack_rgb
        sx0, sy0, sx1, sy1 = tape_art.STAMP_WIN
        boss_r16 = tape_art.STAMP_BOSS_R * 16
        hue128 = self.hue128
        gold_scale = (big and not self.style_light) or (not big and self.theme_name == 'metal')
        for x in range(x0, x1):
            dx0, dx1 = 2 * (x - rx0) + 1, 2 * (x - rx1) + 1
            dx0_2, dx1_2 = dx0 * dx0, dx1 * dx1
            in_tx = T0 <= x < T2
            if big:
                in_cx = sx0 <= x < sx1
                qx_dx = 0
            else:
                in_cx = _CX0 <= x < _CX1
                qx_dx = (x - (_CX0 + _CR if x < _CX0 + _CR else (_CX1 - 1 - _CR if x > _CX1 - 1 - _CR else x))) ** 2 if in_cx else 0
            for y in range(y0, y1):
                c = sh[x, y]
                dy = 2 * (y - cy) + 1
                dy2 = dy * dy
                d20, d21 = dx0_2 + dy2, dx1_2 + dy2
                d0 = lut_arr[d20] if d20 < lut_n else -1
                d1 = lut_arr[d21] if d21 < lut_n else -1
                if big:
                    if in_cx and sy0 <= y < sy1:
                        a0 = 9999 if d0 < 0 else d0
                        a1 = 9999 if d1 < 0 else d1
                        dmin = min(a0, a1) - boss_r16
                        wcov = 16 if dmin > 16 else (dmin if dmin > 0 else 0)
                    else:
                        wcov = 0
                    if wcov > 0:
                        for d_, r_, dx_ in ((d0, rs, dx0), (d1, rt, dx1)):
                            if d_ >= 0 and d_ <= r_ + 8:
                                cov = min(16, r_ + 8 - d_)
                                if wcov < 16: cov = cov * wcov >> 4
                                if cov > 0:
                                    p = pack_rgb(d_, r_, dx_, dy, pk)
                                    p = tape_art.colorize_luma(tape_art._luma(p), hue128, 120)
                                    c = blend(c, p, cov * 192 // 16)
                else:
                    clear = in_cx and _CY0 <= y < _CY1 and (qx_dx + (y - (_CY0 + _CR if y < _CY0 + _CR else (_CY1 - 1 - _CR if y > _CY1 - 1 - _CR else y))) ** 2 <= _CR2)
                    if clear:
                        if d0 >= 0 and d0 <= rs + 8:
                            cov = rs + 8 - d0
                            p = pack_rgb(d0, rs, dx0, dy, pk)
                            c = (p[0], p[1], p[2], 255) if cov >= 16 else blend(c, p, cov * 255 // 16)
                        if d1 >= 0 and d1 <= rt + 8:
                            cov = rt + 8 - d1
                            p = pack_rgb(d1, rt, dx1, dy, pk)
                            c = (p[0], p[1], p[2], 255) if cov >= 16 else blend(c, p, cov * 255 // 16)
                if in_tx and T1 <= y < T3:
                    t = top[x - T0, y - T1]
                    if t[3]:
                        if gold_scale and max(t[:3]) > 110:
                            t = (0xDC, 0xBC, 0x74, t[3])
                        c = blend(c, t, t[3])
                im[x, y] = c
        hpx, hlist = (56, self.hubs_big) if big else (56, self.hubs)
        hmod = 12 if big else 0
        hlut = self.hub_lut
        for k, cx in enumerate((O['TP_REEL_X0'], O['TP_REEL_X1'])):
            hx, hy = cx - hpx // 2, cy - hpx // 2
            hs = hlist[hub[k] % hmod if hmod else hub[k]].load()
            for x in range(max(hx, x0), min(hx + hpx, x1)):
                for y in range(max(hy, y0), min(hy + hpx, y1)):
                    s = hs[x - hx, y - hy]
                    if s[3]:
                        if hlut is not None and max(s[:3]) > 34:
                            s = hlut[tape_art._luma(s)] + (s[3],)
                        im[x, y] = blend(im[x, y], s, s[3])

    def marks_draw(self, playing, repeat, pressed=False):
        im, sh = self.img.load(), self.shell.load()
        if self.cover is not None:
            for u in range(26):
                for v in range(O['TP_PLAY_Y'], O['TP_REPEAT_Y'] + 26):
                    im[O['TP_PLAY_X'] + u, v] = sh[O['TP_PLAY_X'] + u, v]
            py = O['TP_PLAY_Y'] if repeat else O['TP_PLAY_CENTER_Y']
            for i, my in enumerate((py, O['TP_REPEAT_Y']) if repeat else (py,)):
                ms = self.marks[2 if i else (0 if playing else 1)].load()
                for shade in (1, 0):
                    for u in range(26 - shade):
                        for v in range(26 - shade):
                            a, at = ms[u, v][3], (O['TP_PLAY_X'] + u + shade, my + v + shade)
                            if a: im[at] = blend(im[at], (tape_art.shade_ink(self.mark_ink) if shade else self.mark_ink) + (255,), a // 2 if shade else a)
            mx, my = O['TP_SCREW_X'], O['TP_SCREW_Y']; ms = self.marks[3].load()
            for u in range(26):
                for v in range(26):
                    c = sh[mx + u, my + v]
                    if pressed and ms[u, v][3]: c = blend(c, ms[u, v], ms[u, v][3])
                    im[mx + u, my + v] = c
            return
        for i, (mx, my) in enumerate(((O['TP_PLAY_X'], O['TP_PLAY_Y']), (O['TP_REPEAT_X'], O['TP_REPEAT_Y']), (O['TP_SCREW_X'], O['TP_SCREW_Y']))):
            cell = 3 if i == 2 else 2 if i else (0 if playing else 1)
            ms = self.marks[cell].load()
            for u in range(26):
                for v in range(26):
                    c = sh[mx + u, my + v]
                    if not ((i == 1 and not repeat) or (i == 2 and not pressed)):
                        s = ms[u, v]
                        if s[3]: c = blend(c, s, s[3])
                    im[mx + u, my + v] = c

    def field(self, name, text, size=None, off=0):
        """tp_field: the rectangle restored from the shell, the text at its place, cut to its room with an ellipsis, glyphs clipped to the rectangle; off: moved
        that far right by a swipe, faded over (up to) 16 px at the edge it goes to."""
        soft = min(abs(off), 16)
        tbl = STYLE_FIELDS if self.cover is not None else tape_art.TEXT
        f = tbl[name]; px_ = size or f['px']; font = self.font
        x0, y0, x1, y1 = f['rect']; im, sh = self.img.load(), self.shell.load()
        fx, room = f['x'], f['room']
        for x in range(x0, x1):
            for y in range(y0, y1): im[x, y] = sh[x, y]
        if name == 'badge' and text:   # the sticker under its text
            if 'badge' not in _CACHE: _CACHE['badge'] = asset_image('tape_badge').transpose(Image.ROTATE_90)
            bd = _CACHE['badge'].load()
            for x in range(x0, x1):
                for y in range(y0, y1):
                    c = bd[x - x0, y - y0]
                    if c[3]: im[x, y] = blend(im[x, y], c, c[3])
        chars = list(text)[:63]
        step = lambda ch: (font.step(font.glyph(ch), px_) if font.glyph(ch) else 4)
        w = sum(step(c) for c in chars)
        if w > room:
            ell = step('…'); w = 0; i = 0
            while i < len(chars) and w + step(chars[i]) + ell <= room: w += step(chars[i]); i += 1
            chars = chars[:i] + ['…']; w += ell
        x = fx - w if f['anchor'] == 'r' else fx - w // 2 if f['anchor'] == 'm' else fx
        top = f['y'] - (px_ + 1) // 2; asc = font.baseline(px_)
        on_strip = name == 'big' and self.cover is not None
        for pas in range(-2 if on_strip else 0, 2 if f.get('bold') else 1):
            shade = pas < 0; pen = x + (pas + 3 if shade else pas) + off
            for ch in chars:
                g = font.glyph(ch)
                if g:
                    gx0, gy0, gw, gh, rows = font.bitmap(g, px_)
                    for r in range(gh):
                        for c in range(gw):
                            a = rows[r][c]; gx, gy = pen + gx0 + c, top + gy0 + asc + r + shade
                            if a and x0 <= gx < x1 and y0 <= gy < y1:
                                edge = gx - x0 + 1 if off < 0 else x1 - gx
                                if edge < soft: a = a * edge // soft
                                rgb = tape_art.BADGE_INK if f['colour'] == 'badge_ink' else (self.style_ink or self.theme)[f['colour']]
                                im[gx, gy] = blend(im[gx, gy], (tape_art.shade_ink(rgb) if shade else rgb) + (255,), a // 2 if shade else a)
                pen += step(ch)


def clock_of(m):
    import time as _t
    t = _t.gmtime(m.wall + m.tz); return f'{t.tm_hour:02d}:{t.tm_min:02d}'


def ref_frame(m, font, pos=14, length=562, reel_pos=None, theme='normal', playing=True, repeat=False, hub=(0, 5), title='So What', artist='Miles Davis', album='Kind of Blue', fmt='FLAC 16/44.1', vol=42, batt=60, charging=False, status_text=None, badge=0, cover=None, off=0):
    sys_light = 1 if m.fs.get(BG_FILE, b'').strip() == b'2' else 0
    key = ('reels', theme, pos if reel_pos is None else reel_pos, length, tuple(hub), playing, repeat, cover, sys_light)   # the reels and the marks do not depend on the font: made once
    if key not in _CACHE:
        r = Ref(font, theme, cover, sys_light=sys_light); r.reels(key[2], length, hub); r.marks_draw(playing, repeat); _CACHE[key] = r.img
    r = Ref(font, theme, cover, sys_light=sys_light); r.img = _CACHE[key].copy()
    r.field('big', 'A')
    r.field('model', '' if (cover is not None and badge) else (tape_art.COVER_MODEL[theme] if cover is not None else r.theme['model']))
    r.field('spec', r.theme['spec'])
    if not (cover is not None and not badge): r.field('badge', tape_art.BADGE_TEXT[badge])
    r.field('title', title, off=off); r.field('artist', artist, off=off); r.field('album', album, off=off)
    r.field('times', tape_art.times_text(pos, length))
    text, size = status_text or tape_art.status_line(font, dict(batt=batt, charging=charging, vol=vol, fmt=fmt, clock=clock_of(m)))
    r.field('status', text, size)
    return r.img


def diff(a, b):
    """(count, first few (x, y, a, b)) of the pixels where two landscape images differ."""
    if a.tobytes() == b.tobytes(): return 0, []
    pa, pb = a.load(), b.load(); bad = []
    for x in range(a.width):
        for y in range(a.height):
            if pa[x, y] != pb[x, y]: bad.append((x, y, pa[x, y], pb[x, y]))
    return len(bad), bad[:3]


class WideFont:
    """The shipped font with `extra` more px of advance a glyph (so a status line that fits at 12 px does not): the stb model's metrics, the same bitmaps."""
    def __init__(self, font, extra): self.f, self.extra = font, extra
    def glyph(self, ch): return self.f.glyph(ch)
    def bitmap(self, g, px): return self.f.bitmap(g, px)
    def baseline(self, px): return self.f.baseline(px)
    def step(self, g, px): return self.f.step(g, px) + self.extra
    def width(self, text, px): return sum(self.step(self.glyph(c), px) for c in text)


def settle(m, paused=False):
    """The first look and the first paint of a page that was opened."""
    m.first(); m.paint()


def draw_tests(ctx):
    """The rotation of the drawing: the page's frame is, turned back, exactly the landscape picture of the design, text included."""
    expect = ctx.expect
    font = real_font()
    m = machine(font=font, status=3)
    expect(m.open() == 0, 'the page opens')
    m.timers = []
    m.paint()
    fr = m.frame()
    shell = shell_land().transpose(Image.ROTATE_270).tobytes()   # the shell as the page finished it (grain and knurl), turned as the frame is
    expect(fr[:4] == shell[:4], 'before the first look, the frame shows the deck / underlay background without a black flash')
    settle(m)
    got = m.landscape()
    want = ref_frame(m, font, playing=False)
    n, first = diff(got, want)
    expect(n == 0, f'the frame is, turned back to landscape, the design\'s picture pixel for pixel: reels, marks, title, artist, album, times, model, status ({n} pixels differ {first})')
    dump(m, '1')
    # rotation: a text pixel at landscape (x, y) is the frame's row x, column 319 - y and nowhere else
    ink = [(x, y) for x in range(*tape_art.TEXT['title']['rect'][::2]) for y in range(*tape_art.TEXT['title']['rect'][1::2]) if got.getpixel((x, y)) != shell_land().getpixel((x, y))]
    expect(len(ink) > 100, f'the title has ink ({len(ink)} pixels)')
    expect(all(m.pixel(x, y) == got.getpixel((x, y)) for x, y in ink[:200]), 'every inked landscape pixel is at the frame\'s (column 319 - y, row x)')
    raw = m.frame()
    expect(all(tuple(raw[(x * 320 + 319 - y) * 4:(x * 320 + 319 - y) * 4 + 4]) == got.getpixel((x, y)) for x, y in ink[:200]), 'in the bitmap\'s own memory: row x, column 319 - y (the quarter turn Cover Flow\'s captions use)')
    # the picture really is landscape: the title reads left to right along the frame's rows (x), the glyph tops are at the frame's right (y small -> column large)
    cols = [319 - y for x, y in ink]; rows = [x for x, y in ink]
    expect(max(cols) > 250 and min(rows) >= 43 and max(rows) <= 439, 'the title lies along the frame\'s rows near its right edge (landscape top = frame right)')
    # a long title is cut with an ellipsis to its room; nothing is drawn outside a field's rectangle; the field is restored before it is drawn again
    long = 'A very long title that cannot possibly fit on one line of the cassette label at all'
    m2 = machine(font=font, status=3, title=long, artist='Ar' * 40, album='Al ' * 40)
    m2.open(); m2.timers = []; settle(m2)
    want = ref_frame(m2, font, playing=False, title=long, artist='Ar' * 40, album='Al ' * 40)
    n, first = diff(m2.landscape(), want)
    expect(n == 0, f'long title, artist and album are cut with an ellipsis to their room, glyphs inside their rectangles ({n} {first})')
    base = shell_land().load(); l2 = m2.landscape().load()
    out = [(x, y) for x in range(480) for y in range(320) if l2[x, y] != base[x, y]
           and not any(r[0] <= x < r[2] and r[1] <= y < r[3] for r in [tape_art.TEXT[f]['rect'] for f in FIELDS + ('badge',)] + [(100, 110, 380, 184), (410, 115, 436, 141), (410, 153, 436, 179)])]
    expect(not out, f'nothing outside the fields, the reel window and the marks differs from the shell ({out[:3]})')
    # a new track: the old text is gone
    m.play([m.song('Teardrop', 'Massive Attack', 'Mezzanine', path='/mnt/mmc/m/t.mp3', name='t.mp3')], 0); m.pt = (150, 330); m.info = None
    m.tick(70); m.tick(600); m.paint()   # the change is held for 600 ms
    want = ref_frame(m, font, pos=150, length=330, playing=False, title='Teardrop', artist='Massive Attack', album='Mezzanine', fmt='MP3')
    n, first = diff(m.landscape(), want)
    expect(n == 0, f'a new track replaces title, artist, album, format and the packs, the old text left no trace ({n} {first})')
    dump(m, '2')


def hub_frames(m, font, pos, length):
    """Which of the 24 hub frames each reel shows now: the one whose composite square (shell, packs, rings, hub) equals the frame's. [frame] when exactly one matches."""
    land = m.landscape(); out = []
    for k, cx in enumerate((O['TP_REEL_X0'], O['TP_REEL_X1'])):
        hx, hy = cx - 15, 147 - 15
        sq = land.crop((hx, hy, hx + 30, hy + 30)).tobytes()
        found = []
        r = Ref(font)
        for i in range(24):
            r.reels(pos, length, hub=(i, i), rect=(hx, hy, hx + 30, hy + 30))
            if r.img.crop((hx, hy, hx + 30, hy + 30)).tobytes() == sq: found.append(i)
        out.append(found)
    return out


def change_tests(ctx):
    """A change of track is one event: the texts, time, format, sticker and tape of the last track stay until the player's record is the new track's (a stream, a length, and a
    length or position other than the last track's), then all change in one update; TP_INFO_MS is the fallback; no hold for the same file or nothing playing."""
    expect = ctx.expect
    font = real_font()
    I = lambda fmt, rate, bits, bitrate=320000, pos=0, len=0: dict(bitrate=bitrate, rate=rate, fmt=fmt, bits=bits, pos=pos, len=len)
    OLD = I('MP3', 44100, 16, 320000, 200, 300)    # the last track's record: 3:20 of 5:00

    def fresh():
        m = machine(font=font, status=3, theme=3, path='/mnt/mmc/m/a.mp3'); m.info = OLD
        assert m.open() == 0
        m.timers = []; settle(m); m.tick(70); m.tick(70)   # the record is looked at: its length and position are the last track's
        return m

    def change(m, title, name, rec, zeroed=True):
        m.play([m.song(title, 'Artist', 'Album', path='/mnt/mmc/m/' + name, name=name)], 0); m.pt = (1, rec['len'] or 300)
        m.info = dict(OLD, pos=0, len=0) if zeroed else rec   # the start command zeroes the position and length only
        m.loads.clear(); m.info_calls = 0

    def shows(m, title=None, fmt=None, theme='normal', badge=0, pos=14, length=562):
        n, first = diff(m.landscape(), ref_frame(m, font, pos=pos, length=length, theme=theme, playing=False, title=title or 'So What', artist='Artist' if title else 'Miles Davis',
                                                 album='Album' if title else 'Kind of Blue', fmt=fmt or 'MP3 320', badge=badge))
        return n == 0

    # the new track's record has a new length: everything changes in that update, a few ticks after the change and not 600 ms
    m = fresh()
    change(m, 'Hi', 'b.flac', I('FLAC', 96000, 24, 900000, 1, 250))
    m.tick(70); m.tick(70); m.paint()
    expect(shows(m) and not m.loads, 'the position and length zeroed: the last track stays (text, time, packs, format, tape, sticker)')
    m.info = I('FLAC', 96000, 24, 900000, 1, 250); m.loads.clear(); m.tick(70); m.swap_settle(); m.paint()
    expect(shows(m, 'Hi', 'FLAC 24/96', 'metal', 1, 30 if False else 1, 250) and sorted(m.loads) == ['tape_hubs_metal', 'tape_marks_metal', 'tape_shell_metal', 'tape_tex'],
           f'a record with a new length: the text, time, format, sticker and tape all change in that update, 210 ms after the change ({sorted(m.loads)})')
    dump(m, 'change-early')
    # the same length, a position below the last track's: also the new track's
    m = fresh()
    change(m, 'Same', 'c.flac', I('FLAC', 44100, 16, 900000, 2, 300)); m.tick(70)
    m.info = I('FLAC', 44100, 16, 900000, 2, 300); m.tick(70); m.swap_settle(); m.paint()
    expect(shows(m, 'Same', 'FLAC 16/44.1', 'chrome', 0, 1, 300), 'the same length and an earlier position: taken as the new track\'s')
    # the last track's record arriving late (the same length, a later position): held, then taken as it is at the time-out
    m = fresh()
    change(m, 'Late', 'd.mp3', I('MP3', 44100, 16, 320000, 205, 300), zeroed=False)
    for _ in range(9): m.tick(70)   # the first one starts the wait
    m.paint()
    expect(shows(m) and not m.loads, 'the same length and a later position (the last track arriving late): still the last track after 560 ms')
    m.tick(70); m.paint()
    expect(shows(m, 'Late', 'MP3 320', 'normal', 0, 1, 300), 'and at the time-out the record is taken as it is')
    # zeroed records for ever: the time-out
    m = fresh()
    change(m, 'Zero', 'e.mp3', I('MP3', 44100, 16, 320000, 0, 300))
    for _ in range(9): m.tick(70)   # the first one starts the wait
    m.paint()
    expect(shows(m), 'a record with no length: still the last track after 560 ms')
    m.tick(70); m.paint()
    expect(shows(m, 'Zero', 'MP3 320', 'normal', 0, 1, 300), 'and at TP_INFO_MS the page takes it (the record\'s stream is still the last track\'s here)')
    # a second change inside the hold: the newest track only, the hold restarts
    m = fresh()
    change(m, 'Skipped', 'x.flac', I('FLAC', 96000, 24, 900000, 1, 250)); m.tick(70); m.tick(300)
    change(m, 'Newest', 'y.mp3', I('MP3', 48000, 16, 128000, 1, 200)); m.tick(70); m.paint()
    expect(shows(m) and not m.loads, 'a second change: still the last track shown, the skipped one never')
    m.info = I('MP3', 48000, 16, 128000, 1, 200); m.tick(70); m.paint()
    expect(shows(m, 'Newest', 'MP3 128', 'normal', 0, 1, 200) and not m.loads, 'its record arrives: the newest track, with its own format')
    # the new track's record is there before the page's first look at the change: compared with the last track's, not with itself, so it is taken at once
    m = fresh()
    change(m, 'Ready', 'r.flac', I('FLAC', 96000, 24, 900000, 1, 250), zeroed=False); m.tick(70); m.swap_settle(); m.paint()
    expect(shows(m, 'Ready', 'FLAC 24/96', 'metal', 1, 1, 250), 'a record that is already the new track\'s: everything in the first update after the change')
    # held for a track of a CUE image, then the image's next track: the file compared is the shown track's, so the hold goes on and the last track's stream is not used
    m = fresh()
    change(m, 'B1', 'img.flac', I('FLAC', 96000, 24, 900000, 1, 250)); m.tick(70)
    change(m, 'B2', 'img.flac', I('FLAC', 96000, 24, 900000, 1, 250)); m.tick(70); m.paint()
    expect(shows(m) and not m.loads, 'the same file as a track that was never shown: still held, the last track shown')
    m.info = I('FLAC', 96000, 24, 900000, 1, 250); m.tick(70); m.swap_settle(); m.paint()
    expect(shows(m, 'B2', 'FLAC 24/96', 'metal', 1, 1, 250), 'and its record brings the image\'s track with its own tape')
    # held for B, then back to the track shown: the wait is over (the format keeps its stream's details), and B chosen again starts a wait of its own
    m = fresh()
    change(m, 'B', 'b.flac', I('FLAC', 96000, 24, 900000, 1, 250)); m.tick(70); m.tick(70)
    m.play([m.song('So What', 'Miles Davis', 'Kind of Blue', path='/mnt/mmc/m/a.mp3', name='a.mp3')], 0); m.pt = (14, 562); m.tick(70); m.paint()
    expect(shows(m) and not m.loads, 'back to the track shown inside the hold: its text, time and "MP3 320" as before')
    m.tick(500)
    change(m, 'B', 'b.flac', I('FLAC', 96000, 24, 900000, 1, 250)); m.tick(70); m.tick(70); m.paint()
    expect(shows(m) and not m.loads, 'B again, more than 600 ms after it was first chosen: held anew, not shown on the first wait\'s time-out')
    m.info = I('FLAC', 96000, 24, 900000, 1, 250); m.tick(70); m.swap_settle(); m.paint()
    expect(shows(m, 'B', 'FLAC 24/96', 'metal', 1, 1, 250), 'and shown when its record arrives')
    # the same file (the next track of a CUE image): no hold
    m = fresh()
    m.play([m.song('Part 2', 'Artist', 'Album', path='/mnt/mmc/m/a.mp3', name='a.mp3')], 0); m.pt = (1, 300); m.info = dict(OLD, pos=0, len=0)
    m.tick(70); m.paint()
    expect(shows(m, 'Part 2', 'MP3 320', 'normal', 0, 1, 300), 'the same file: the new text and time at once')
    # nothing playing: Not Playing at once
    m = fresh()
    m.play([], 0); m.pt = None
    m.tick(70); m.paint()
    n, first = diff(m.landscape(), ref_frame(m, font, pos=0, length=0, playing=False, title='Not Playing', artist='', album='', fmt=''))
    expect(n == 0, f'nothing playing: Not Playing at once ({n} {first})')


def reel_tests(ctx):
    expect = ctx.expect
    font = real_font()
    # the radii: the tape's area is conserved, 16 px empty to 66 px full
    m = Machine()
    got = []
    for pos, length in ((0, 100), (1, 3), (50, 100), (562, 562), (14, 562), (99, 100), (3000, 65535), (0, 0)):
        rs, rt = m.alloc(4), m.alloc(4)
        m.call(PSYMS['tp_radii'], a0=pos, a1=length, a2=rs, a3=rt)
        got.append((pos, length, m.word(rs), m.word(rt)))
    expect(all((s, t) == py_radii(p, l) for p, l, s, t in got), f'tp_radii is the model\'s: {got[:3]}')
    expect(got[0][2:] == (66 * 16, 16 * 16) and got[3][2:] == (16 * 16, 66 * 16) and got[7][2:] == (66 * 16, 16 * 16), 'empty (or no length): supply 66 px, take-up 16 px; full: the other way round')
    area = [(s / 16) ** 2 + (t / 16) ** 2 for _, _, s, t in got[:7]]
    expect(all(abs(a - (66 ** 2 + 16 ** 2)) <= 10 for a in area), f'r_supply^2 + r_takeup^2 stays 66^2 + 16^2 = 4612 (within the 1/16 px rounding, 2 r / 16 = 8): {[round(a) for a in area]}')
    take = [t for _, _, _, t in [(0, 0, *py_radii(p, 1000)) for p in range(0, 1001, 50)]]
    expect(take == sorted(take), 'the take-up pack only grows with the position')
    expect(all(m.call(PSYMS['m1_isqrt'], a0=v) == math.isqrt(v) for v in (0, 1, 2, 3, 4, 15, 16, 17, 255, 65535, 65536, 1180672, 2 ** 31, 2 ** 32 - 1)), 'm1_isqrt is the integer square root')
    # the frame with the tape at three positions equals the model (the packs only through the holes and the clear window)
    for pos in (0, 281, 562):
        m = machine(font=font, status=3, pos=pos, length=562)
        m.open(); m.timers = []; settle(m)
        want = ref_frame(m, font, pos=pos, length=562, playing=False)
        n, first = diff(m.landscape(), want)
        expect(n == 0, f'position {pos} / 562: the packs, the rings over them, the hubs ({n} pixels differ {first})')
        if pos == 281: dump(m, '3')
        if pos == 562: dump(m, '4')
    # the tape is seen only through the holes and the window: elsewhere on the panel the picture is the shell's, and where it is not, it is the overlay's (rings, scale)
    m = machine(font=font, status=3, pos=562, length=562); m.open(); m.timers = []; settle(m)
    land, sh, top = m.landscape().load(), shell_land().load(), asset_image('tape_top').transpose(Image.ROTATE_90).load()
    T = (100, 110)
    outside = [(x, y) for x in range(100, 380) for y in range(110, 184)
               if not py_clear(x, y) and not any((2 * (x - cx) + 1) ** 2 + (2 * (y - 147) + 1) ** 2 <= (2 * 28 + 1) ** 2 for cx in tape_art.REEL_CX) and not top[x - T[0], y - T[1]][3]]
    bad = [(x, y, land[x, y], sh[x, y]) for x, y in outside if land[x, y] != sh[x, y]]
    expect(len(outside) > 6000 and not bad, f'outside the holes and the window the shell shows ({len(outside)} pixels: no tape on the label; {len(bad)} differ {bad[:3]})')
    # the full take-up pack (66 px) fills the right half of the clear window up to its edge, and the empty supply pack (16 px) leaves the left part of the window clear
    expect(all(land[x, 160][:3] != sh[x, 160][:3] for x in range(282, 294)), 'the full take-up pack covers the clear window\'s right end (x 282 .. 294: 48 to 60 px from its centre)')
    expect(all(land[x, 160] == sh[x, 160] or top[x - T[0], 160 - T[1]][3] for x in range(188, 270) if (2 * (x - 138) + 1) ** 2 > (2 * 20) ** 2 * 4), 'the empty supply pack (16 px) leaves the left part of the window as the plastic shows it')
    m = machine(font=font, status=3, pos=0, length=562); m.open(); m.timers = []; settle(m)
    l0 = m.landscape().load()
    expect(all(l0[x, 160][:3] != sh[x, 160][:3] for x in range(188, 198)), 'at the start the supply pack is full (66 px): tape shows 60 px right of its centre, in the clear window')
    expect(l0[138 + 20, 160][:3] != sh[138 + 20, 160][:3], 'and inside its own hole')
    expect(l0[342 + 24, 147][:3] != sh[342 + 24, 147][:3], 'the full-size Walkman hub fills the take-up reel hole cleanly')


def hub_tests(ctx):
    expect = ctx.expect
    font = real_font()
    m = machine(font=font, pos=14, length=562)
    m.open(); m.timers = []; settle(m)
    expect(hub_frames(m, font, 14, 562) == [[0], [5]], f'the first look turns nothing: the reels start at frames 0 and 5 ({hub_frames(m, font, 14, 562)})')
    for _ in range(5): m.tick(70)   # finish the 300 ms motor spin-up ramp after latch
    seq = []
    for _ in range(14):
        m.tick(70); seq.append(hub_frames(m, font, 14, 562))
    expect(all(len(a) == 1 and len(b) == 1 for a, b in seq), f'every tick leaves each hub on exactly one of the 24 frames ({seq[:3]})')
    s0 = [a[0] for a, b in seq if len(a) == 1]; s1 = [b[0] for a, b in seq if len(b) == 1]
    unwrap = lambda s: [((b - a + 12) % 24) - 12 for a, b in zip(s, s[1:])]
    d0, d1 = unwrap(s0), unwrap(s1)
    expect(all(d < 0 for d in d0) and all(d < 0 for d in d1), f'both reels turn the same way, counterclockwise: the frame index falls ({d0[:6]} {d1[:6]})')
    rs, rt = py_radii(14, 562)
    want0, want1 = 70 * 1229 / rs / 80, 70 * 1229 / rt / 80      # frames a 70 ms tick: angular speed x radius is constant
    expect(abs(sum(d0) / len(d0) + want0) < 0.3 and abs(sum(d1) / len(d1) + want1) < 0.3 and want1 > 2.5 * want0,
           f'the take-up reel turns {want1:.1f} frames (5 degrees) a tick, the supply reel {want0:.1f}: measured {-sum(d1) / len(d1):.1f}, {-sum(d0) / len(d0):.1f}')
    # near the end the supply has run out: it turns fast and the take-up slowly
    m = machine(font=font, pos=550, length=562)
    m.open(); m.timers = []; settle(m)
    for _ in range(5): m.tick(70)
    seq = []
    for _ in range(14):
        m.tick(70); seq.append(hub_frames(m, font, 550, 562))
    e0, e1 = unwrap([a[0] for a, b in seq]), unwrap([b[0] for a, b in seq])
    expect(sum(e0) < sum(e1) - 14, f'at the end of the tape it is the other way round ({sum(e0) / len(e0):.1f} vs {sum(e1) / len(e1):.1f})')
    # the invalidate of a tick that only turns the hubs: the two 56 px squares' bounding rectangle, in the frame's coordinates (column 320 - y1, row x0)
    m.tick(70)
    expect(m.rects == [(145, 110, 56, 260)], f'a hub tick invalidates just the hubs\' rectangle: columns 145 .. 201, rows 110 .. 370 ({m.rects})')
    # paused: the hubs stand still and a tick draws nothing
    m.status = 3; m.tick(500); m.paint()
    before = m.frame()
    m.tick(500); m.tick(500)
    expect(m.frame() == before and not any(m.rects), f'paused: no hub moves, nothing is invalidated ({m.rects})')
    # a stalled loop never jumps the reels: one tick of two seconds turns them as 250 ms would
    m2 = machine(font=font, pos=550, length=562); m2.open(); m2.timers = []; settle(m2); m3 = machine(font=font, pos=550, length=562); m3.open(); m3.timers = []; settle(m3)
    for _ in range(5): m2.tick(70); m3.tick(70)
    m2.tick(2000); m3.tick(250)
    expect(hub_frames(m2, font, 550, 562) == hub_frames(m3, font, 550, 562) and m2.frame() == m3.frame(), 'a tick after a stall of two seconds turns the reels as 250 ms would (a stalled loop never jumps them)')
    # the loop: the picture repeats every 120 degrees (6 ring teeth, 3 spokes), so 24 frames of 5 degrees close it seamlessly: all different, and the python model of the
    # frame for an angle agrees with the payload's (angle / 5 degrees, the angle in sixteenths modulo 1920) at every step of a full turn
    expect(len({c.tobytes() for c in cells('tape_hubs_normal', 56, 24)}) == 24, '24 distinct frames at 5 degrees cover the 120 degree cycle')
    A = tape_art
    expect(all(A.sprite_index(a) == (a % 120) // 5 for a in range(0, 720, 5)) and A.sprite_index(120) == A.sprite_index(0) == 0 and A.sprite_index(119.9) == 23 and A.sprite_index(-5) == 23,
           'the frame for an angle is (angle mod 120) / 5: the last frame (115 degrees) is followed by the first (120 = 0), nothing jumps')
    hs = cells('tape_hubs_normal', 56, 24)
    expect(hs[0].tobytes() != hs[12].tobytes() and hs[0].tobytes() != hs[8].tobytes(), 'a 60 degree turn is not the same picture (the 3 spokes only repeat every 120)')


def mark_tests(ctx):
    expect = ctx.expect
    font = real_font()
    m = machine(font=font, status=2)
    m.open(); m.timers = []; settle(m)
    mk = lambda: (m.landscape().crop((410, 115, 436, 141)).tobytes(), m.landscape().crop((410, 153, 436, 179)).tobytes())
    play, rep = mk()
    base_rep = shell_land().crop((410, 153, 436, 179)).tobytes()
    expect(rep == base_rep, 'repeat off: the band is plain where the arrow would be')
    m.status = 3; m.tick(500)
    pause, _ = mk()
    expect(pause != play, 'paused: the pause bars replace the play triangle')
    m.status = 2; m.tick(70)
    expect(mk()[0] == play, 'playing again: the triangle is back, nothing of the bars left')
    m.mode = O['MODE_REPEAT_ALL']; m.tick(70)
    expect(mk()[1] != base_rep, 'repeat all: the arrow is printed')
    m.mode = O['MODE_REPEAT_ONE']; m.tick(70)
    expect(mk()[1] != base_rep, 'repeat one: the arrow is printed')
    m.mode = O['MODE_SHUFFLE']; m.tick(70)
    expect(mk()[1] == base_rep, 'shuffle is not repeat: the arrow goes')
    m.mode = O['MODE_REPEAT_ALL']; m.status = 3; m.tick(500); m.paint()
    n, first = diff(m.landscape(), ref_frame(m, font, playing=False, repeat=True, hub=tuple(f[0] for f in hub_frames(m, font, 14, 562))))
    expect(n == 0, f'paused with repeat on, after all that: the design\'s picture ({n} {first})')
    dump(m, '5')


def status_tests(ctx):
    """The status line: VOL | format | clock | battery at 12 px, 11 px when it does not fit, the clock dropped first, then the format; the device font's own advances."""
    expect = ctx.expect
    base = real_font()
    seen = set()
    for extra in (0, 2, 3, 4, 6, 8, 14, 20):
        font = WideFont(base, extra) if extra else base
        m = machine(font=font, status=3); m.info = None   # no record: the status line's format is the extension
        m.open(); m.timers = []; settle(m)
        for vol, batt, ch, fmt in ((42, 60, False, 'FLAC'), (100, 100, True, 'WAVE'), (0, 20, False, 'MP3'), (7, 0, True, 'M4A')):
            m.volume, m.battery_img = str(vol), 'bar_charge' if ch else 'bar_power'
            m.props[(m.widgets['pgbar_battery'], 'value')] = batt
            m.play([m.song('So What', 'Miles Davis', 'Kind of Blue', path=f'/mnt/mmc/m/x.{fmt.lower()}', name=f'x.{fmt.lower()}')], 0)
            m.tick(70); m.tick(600); m.paint()   # the change is held for 600 ms
            text, size = tape_art.status_line(font, dict(batt=batt, charging=ch, vol=vol, fmt=fmt, clock=clock_of(m)))
            seen.add((size, text.count('|')))
            want = ref_frame(m, font, playing=False, vol=vol, batt=batt, charging=ch, fmt=fmt)
            n, first = diff(m.landscape(), want)
            expect(n == 0, f'+{extra} px a glyph: "{text}" at {size} px, as the design chooses it ({n} {first})')
    expect({(12, 3), (12, 2), (12, 1), (11, 1)} <= seen, f'the four sorts of line are all drawn: whole, no clock, no format, 11 px ({sorted(seen)})')
    # the fit itself: the full line at 12 px with the shipped font, and every drop on the way with a wider font, in the design's order
    full = tape_art.status_line(base, dict(batt=100, charging=True, vol=100, fmt='WAVE', clock='23:59'))
    expect(full == ('VOL 100 | WAVE | 23:59 | +100%', 12), f'the widest line with the shipped font fits whole at 12 px: {full}')
    outs = [tape_art.status_line(WideFont(base, e), dict(batt=60, charging=False, vol=42, fmt='FLAC', clock='21:07')) for e in range(0, 30)]
    order = [(s, t.count('|')) for t, s in outs]
    expect(order == sorted(order, key=lambda o: (-o[0], -o[1])) and order[0] == (12, 3) and order[-1][0] == 11 and (12, 2) in order and (12, 1) in order,
           f'a wider font drops the clock first, then the format, and only then goes to 11 px; the choice only gets smaller: {sorted(set(order), reverse=True)}')


def live_tests(ctx):
    """What changes on the timer: the times each second, the battery, the volume, the clock; each redraws only its own field."""
    expect = ctx.expect
    font = real_font()
    m = machine(font=font, status=3, pos=14, length=562)
    m.open(); m.timers = []; settle(m)
    land = lambda: m.landscape()
    box = lambda a, b: ImageChopsBox(a, b)
    inside = lambda bx, name: bx and all(tape_art.TEXT[name]['rect'][i] <= bx[i] if i < 2 else bx[i] <= tape_art.TEXT[name]['rect'][i] for i in range(4))
    a = land()
    m.pt = (15, 562); m.tick(500); m.paint(); b = land()
    expect(inside(box(a, b), 'times'), f'one second on, only the times field changed ({box(a, b)})')
    expect(m.rects and all(rc[0] >= 320 - tape_art.TEXT['times']['rect'][3] and rc[0] + rc[2] <= 320 - tape_art.TEXT['times']['rect'][1] and rc[1] >= 325 and rc[1] + rc[3] <= 439 for rc in m.rects),
           f'and only its rectangle was invalidated ({m.rects})')
    m.tick(500); m.paint()
    expect(land().tobytes() == b.tobytes() and not any(m.rects), 'nothing changed: nothing is redrawn or invalidated')
    m.volume = '55'; m.tick(500); m.paint(); d = land()
    expect(inside(box(b, d), 'status'), f'volume 42 -> 55: only the status line changed ({box(b, d)})')
    expect(not any(c_[0] in ('widget_set_text', 'widget_set_text_utf8', 'widget_set_value', 'widget_set_prop_int', 'widget_set_prop_str') for c_ in m.calls), 'the volume is only read: nothing in the status bar was set')
    m.props[(m.widgets['pgbar_battery'], 'value')] = 40; m.tick(500); m.paint(); e = land()
    expect(inside(box(d, e), 'status'), f'battery 60 -> 40: the status line only ({box(d, e)})')
    m.battery_img = 'bar_charge'; m.tick(500); m.paint(); f = land()
    expect(inside(box(e, f), 'status') and box(e, f), f'charging: a + before the number ({box(e, f)})')
    hubs = tuple(x[0] for x in hub_frames(m, font, 14, 562))   # (the packs keep the radii of pos 14: a change under 1/4 px is not redrawn)
    n, first = diff(f, ref_frame(m, font, pos=15, length=562, reel_pos=14, playing=False, hub=hubs, batt=40, vol=55, charging=True))
    expect(n == 0, f'and the picture is the design\'s with 15 s, volume 55, 40 % charging ({n} {first})')
    m.wall += 60; m.tick(500); m.paint(); g = land()
    expect(inside(box(f, g), 'status') and box(f, g), f'a minute later the clock in the status line moved, nothing else ({box(f, g)})')
    # no status bar at all (its window is gone): the page still draws, the line is "VOL 0" (no battery to show, no volume to read)
    m.setword(SYSBAR, 0); m.tick(500); m.paint()
    n, first = diff(land(), ref_frame(m, font, pos=15, length=562, reel_pos=14, playing=False, hub=hubs, status_text=('VOL 0', 12)))
    expect(n == 0, f'a missing status bar is survived: the status line is VOL 0 ({n} {first})')


def ImageChopsBox(a, b):
    from PIL import ImageChops
    return ImageChops.difference(a.convert('RGB'), b.convert('RGB')).getbbox()


def touch_tests(ctx):
    """The rotation of the touch: the panel reports portrait coordinates; taps are read in landscape. A tap on the top left screw closes, a tap elsewhere plays / pauses (swipes: swipe_tests)."""
    expect = ctx.expect
    font = real_font()
    m = machine(font=font, pos=14, length=562)
    m.open(); m.timers = []; m.first(); m.paint()
    names = lambda c: [x[0] for x in c]
    # a tap anywhere but the screw (a short move) plays / pauses
    for pt in ((240, 160), (100, 100), (450, 300), (60, 20), (20, 60), (49, 50)):
        m.cmds = []; calls = m.gesture(pt, (pt[0] + 3, pt[1] - 2)) if pt != (20, 60) else m.gesture(pt, (pt[0] + 3, pt[1] + 2))
        expect(m.cmds == [('playpause',)] and 'navigator_back' not in names(calls), f'a tap at landscape {pt} plays / pauses ({names(calls)})')
    # the close screw: the top left one as the user sees it, a 50 x 50 area in landscape = the panel's top right corner, columns 270 .. 319, rows 0 .. 49
    A = tape_art
    expect(A.CLOSE_RECT == (O['TP_CLOSE_X0'], O['TP_CLOSE_Y0'], O['TP_CLOSE_X1'], O['TP_CLOSE_Y1']) == (0, 0, 50, 50) and A.CLOSE_RECT[2] - A.CLOSE_RECT[0] >= 48 and A.CLOSE_RECT[3] - A.CLOSE_RECT[1] >= 48
           and A.CLOSE_RECT[0] < A.SCREW_AT[0] < A.CLOSE_RECT[2] and A.CLOSE_RECT[1] < A.SCREW_AT[1] < A.CLOSE_RECT[3], 'the close area is at least 48 x 48 and contains the screw at (24, 25)')
    for pt in ((24, 25), (1, 1), (48, 48), (49, 49), (2, 47), (47, 2)):
        mc = opened(font=font, pos=14, length=562); mc.cmds = []; calls = mc.gesture(pt, pt) + mc.eject()
        expect('navigator_back' in names(calls) and not mc.cmds, f'a tap at landscape {pt} (portrait column {319 - pt[1]}, row {pt[0]}) closes the page, plays nothing')
    mc = opened(font=font, pos=14, length=562); mc.cmds = []; mc.ptr('down', 299, 24, 3000); mc.ptr('up', 299, 24, 3050); calls = mc.calls + mc.eject()
    expect('navigator_back' in names(calls) and not mc.cmds, 'in the panel\'s own coordinates: a tap at column 299, row 24 (the top right corner of the portrait screen) closes')
    for pt in ((50, 25), (24, 50), (60, 60), (25, 100)):
        m.cmds = []; calls = m.gesture(pt, pt)
        expect('navigator_back' not in names(calls) and m.cmds == [('playpause',)], f'a tap at landscape {pt}, just outside the 50 x 50 area, plays / pauses')
    # pressed: the screw is drawn darker and turned while it is held, the band's picture otherwise unchanged; released: back
    ref = Ref(font)
    rect = A.mark_rects()[2]
    crop = lambda im: im.crop(rect).tobytes()
    before = m.landscape()
    m.ptr('down', 295, 20, m.mock_ms + 40)
    held = m.landscape()
    ref.marks_draw(m.status == 2, False, pressed=True)
    expect(crop(held) == crop(ref.img) and crop(held) != crop(before) and ImageChopsBox(before, held) is not None and
           all(rect[0] <= v for v in ImageChopsBox(before, held)[:2]) and ImageChopsBox(before, held)[2] <= rect[2] and ImageChopsBox(before, held)[3] <= rect[3],
           'held: the screw is the darker, turned sprite and nothing else changed')
    expect(m.rects and m.rects[-1] is not None and m.rects[-1][0] >= 320 - rect[3] and m.rects[-1][1] >= rect[0], f'and only its rectangle was invalidated ({m.rects[-1:]})')
    pr = held.crop(rect).convert('L')
    nr = before.crop(rect).convert('L')
    expect(sum(pr.getdata()) < sum(nr.getdata()), 'the pressed screw is darker')
    m.ptr('up', 295, 20, m.mock_ms + 50); calls = m.calls + m.eject()
    expect('navigator_back' in names(calls), 'released on the screw: closes the page')
    # fresh page for drag / abort checks (since lvh_back marked the previous one leaving; paused so hubs stay fixed during the drag)
    m = opened(font=font, pos=14, length=562, status=3); before = m.landscape()
    # the finger leaves the screw before it lifts: nothing closes, nothing plays, the screw is released; a touch that began elsewhere and ends on the screw is a tap elsewhere
    m.cmds = []; calls = m.gesture((24, 25), (200, 200))
    expect('navigator_back' not in names(calls) and not m.cmds and m.landscape().tobytes() == before.tobytes(), 'began on the screw, lifted far away: nothing closes or plays, the screw is let go')
    m.cmds = []; calls = m.gesture((200, 200), (24, 25))
    expect('navigator_back' not in names(calls) and not m.cmds, 'a drag onto the screw is not a tap anywhere')
    # a drag up, a short one down or one at a slant does nothing (and never skips)
    for a, b in (((240, 60), (240, 129)), ((240, 160), (240, 60)), ((200, 100), (270, 170))):
        m.cmds = []; calls = m.gesture(a, b); m.tick(O['TP_DECK_BACK_MS'] + 20)
        expect(not m.cmds and 'navigator_back' not in names(calls) and not any(n in ('next_quick_click', 'prev_quick_click') for n in names(calls)), f'a drag {a} -> {b} does nothing')
    # an abort (a window over the page, the pull-down opening) lets the screw go and acts on nothing; the up after it is ignored
    m.cmds = []; m.ptr('down', 295, 20, m.mock_ms + 40); m.ptr('abort', 295, 20, m.mock_ms + 10); m.ptr('up', 295, 20, m.mock_ms + 10)
    expect(not m.cmds and m.landscape().tobytes() == before.tobytes() and 'navigator_back' not in names(m.calls), 'an abort releases the touch, nothing closes')
    m.cmds = []; m.ptr('up', 100, 100, m.mock_ms + 10)
    expect(not m.cmds, 'an up without a down is ignored')
    # a tap plays and the page looks again at once (the marks follow without waiting for the timer)
    m.status = 2; m.tick(70); m.cmds = []; calls = m.gesture((240, 160), (241, 160))
    r = Ref(font); r.marks_draw(False, False)
    expect(m.cmds == [('playpause',)] and m.status == 3 and m.landscape().crop((410, 115, 436, 141)).tobytes() == r.img.crop((410, 115, 436, 141)).tobytes(),
           'a tap pauses and the page looks again at once: the pause mark is printed before the timer\'s next tick')
    expect(not any(n in ('widget_set_visible', 'widget_move', 'widget_resize') for n in names(m.calls)), 'it moves nothing in the asset')


REC = dict(bitrate=915000, rate=44100, fmt='FLAC', bits=16, pos=14000, len=562000)
LONG = 'So What Would You Say to a Rather Long Title Here'   # (reaches across the label: it is seen all the way out)
NEXT = dict(title='Blue in Green and Some More Words', artist='Bill Evans', album='Portrait')


def swiper(font, **kw):
    """A page that has settled, with a player record that tells the next track's from this one's at once."""
    m = machine(font=font, pos=14, length=562, **kw); m.info = dict(REC)
    m.open(); m.timers = []; settle(m); m.tick(70); m.cmds = []
    return m


def to_next(m):
    m.playing(NEXT['title'], NEXT['artist'], NEXT['album'], pos=0, length=337, path='/mnt/mmc/m/green.flac'); m.info = dict(REC, pos=0, len=337000)


def hold(m, a, b):
    """The finger from a to b (landscape), still down."""
    (c0, r0), (c1, r1) = px(a), px(b); t = m.mock_ms + 20
    m.ptr('down', c0, r0, t); calls = list(m.calls)
    for i in range(1, 5):
        m.ptr('move', c0 + (c1 - c0) * i // 4, r0 + (r1 - r0) * i // 4, t + 15 * i); calls += m.calls
    return calls


def lift(m, at): m.ptr('up', *px(at), m.mock_ms + 10)


def swipe_tests(ctx):
    """A swipe left or right: the title, artist and album follow the finger, the reels wind that way until the new track is there, its text comes in from the other side."""
    expect = ctx.expect
    font = real_font()
    hubs = lambda m, pos=14, length=562: tuple(f[0] if len(f) == 1 else None for f in hub_frames(m, font, pos, length))
    turn = lambda a, b: [(y - x + 12) % 24 - 12 for x, y in zip(a, b)]
    text = lambda m: b''.join(m.landscape().crop(tape_art.TEXT[n]['rect']).tobytes() for n in ('title', 'artist', 'album'))
    bare = b''.join(shell_land().crop(tape_art.TEXT[n]['rect']).tobytes() for n in ('title', 'artist', 'album'))
    slop = O['TP_TAP_PX']
    for name, sign, end in (('next', -1, (200, 160)), ('prev', 1, (400, 160))):
        for status in (2, 3):
            m = swiper(font, status=status, title=LONG); tag = f'{name}, {"playing" if status == 2 else "paused"}'; rest = hubs(m)
            hold(m, (300, 160), end); held = hubs(m)
            n, first = diff(m.landscape(), ref_frame(m, font, playing=status == 2, hub=held, title=LONG, off=sign * (100 - slop)))
            expect(n == 0 and not m.cmds, f'{tag}: held 100 px on, the text is {100 - slop} px on, nothing else moved but the reels ({n} {first})')
            if status == 3:   # a pixel of the finger is a pixel of tape, at most 25 degrees a step; from rest: angles 0 and 25
                ang = [0, 400]
                for d in (25 - slop, 25, 25, 25):
                    ang = [(a + sign * min(400, d * 14668 // r)) % 1920 for a, r in zip(ang, py_radii(14, 562))]
                expect(held == tuple(a // 80 for a in ang), f'{tag}: the reels turn with the finger, next forward (counterclockwise), previous back ({rest} -> {held}, {ang})')
            if status == 2: dump(m, f'swipe-{name}-held')
            lift(m, end)
            expect([(c[0], c[2]) for c in m.cmds] == [(name, 0)] and m.cmds[0][1] == m.mock_ms, f'{tag}: let go, one click of stock\'s with its time ({m.cmds})')
            to_next(m); m.info = None   # (the player has no record of it yet: the change is held)
            seen, wound = [], []
            for _ in range(12):
                m.mock_ms += 10; m.call(PSYMS['lvh_tick'], a0=0, count=400000000); seen.append(text(m))
            expect(seen[-1] == bare and len(set(seen)) > 6, f'{tag}: the old text left, step by step ({len(set(seen))} pictures)')
            a = hubs(m)
            for _ in range(6):
                m.tick(10); b = hubs(m); wound.append(turn(a, b)[1]); a = b
            expect(all(w * sign >= 0 for w in wound) and abs(sum(wound)) > 2 * 60 * 1229 / py_radii(14, 562)[1] / 80,
                   f'{tag}: the reels wind that way, much faster than they play ({wound})')
            expect(text(m) == bare, f'{tag}: and no text is shown until the track is there')
            m.info = dict(REC, pos=0, len=337000)
            for _ in range(5): m.tick(20)
            T, D = O['TP_SLIDE'], O['TP_IN_MS']; got = {off for off in {T * (D - t) // D * (D - t) // D for t in range(80, 130)} if ref_text(m, font, NEXT, -sign * off) == text(m)}
            expect(len(got) == 1, f'{tag}: its text comes in from the other side, easing out ({sorted(got)})')
            if status == 2: dump(m, f'swipe-{name}-in')
            for _ in range(30): m.tick(10)
            n, first = diff(m.landscape(), ref_frame(m, font, pos=0, length=337, playing=status == 2, hub=hubs(m, 0, 337), **NEXT))
            expect(n == 0 and len(m.cmds) == 1, f'{tag}: then the page is the new track\'s, clean ({n} {first})')
            a = hubs(m, 0, 337); m.tick(70); b = hubs(m, 0, 337)
            expect((a == b) if status == 3 else (turn(a, b)[1] < 0), f'{tag}: the reels stand or play as before ({a} {b})')
    # not a swipe: short of the distance it goes back, and is no tap; up, down, at a slant and from stock's two edges nothing even moves
    m = swiper(font, status=3); before = m.landscape()
    part = slop + O['TP_SWIPE_PX'] - 1
    for d in (-part, part, -(slop + 1)):
        hold(m, (240, 160), (240 + d, 160)); expect(m.landscape().tobytes() != before.tobytes(), f'{d} px: the text follows')
        lift(m, (240 + d, 160))
        for _ in range(5): m.tick(50)
        n, first = diff(m.landscape(), ref_frame(m, font, playing=False, hub=hubs(m)))
        expect(not m.cmds and n == 0, f'{d} px: it goes back to its place, no skip, no pause ({m.cmds} {n} {first})')
    before = m.landscape()
    # a short drag down follows the finger downward and springs back on release without closing
    hold(m, (240, 60), (240, 129))
    pulled_down = m.landscape().tobytes() != before.tobytes()
    lift(m, (240, 129)); m.tick(O['TP_DECK_BACK_MS'] + 20)
    expect(pulled_down and not m.cmds and m.landscape().tobytes() == before.tobytes() and 'navigator_back' not in [c[0] for c in m.calls],
           'a little down: cassette follows finger downward and springs back cleanly without closing')
    for a, b, why in (((240, 200), (240, 60), 'up'), ((200, 100), (270, 170), 'at a slant'), ((O['TP_PULL_X'] - 1, 160), (300, 160), 'the pull-down\'s edge'),
                      ((O['TP_HOME_X'], 160), (200, 160), 'the Home edge'), ((24, 25), (240, 30), 'from the screw'), ((24, 25), (30, 200), 'down from the screw')):
        hold(m, a, b); same = m.landscape().crop((50, 0, 480, 320)).tobytes() == before.crop((50, 0, 480, 320)).tobytes(); lift(m, b)
        expect(same and not m.cmds and m.landscape().tobytes() == before.tobytes(), f'{why}: nothing moves, nothing happens ({m.cmds})')
        expect('navigator_back' not in [c[0] for c in m.calls], f'{why}: the page stays')
    # down: the page closes, wherever it began but on the screw, however it was opened, also while a skip is waited for
    down = O['TP_TAP_PX'] + O['TP_SWIPE_PX']
    for a, b, idle, wait in (((240, 5), (240, 5 + down), 0, 0), ((240, 60), (290, 200), 0, 0), ((60, 60), (60, 300), 0, 0), ((440, 100), (430, 250), 1, 0), ((240, 60), (240, 200), 0, 1)):
        m = machine(font=font); m.info = dict(REC); assert (m.open_idle if idle else m.open)() == 0; m.first(); m.tick(70); m.cmds = []
        if wait: m.gesture((300, 160), (200, 160)); m.tick(60); m.cmds = []
        calls = [c[0] for c in m.gesture(a, b) + m.eject()]
        expect(calls.count('navigator_back') == 1 and not m.cmds, f'a swipe down {a} -> {b}{", auto-opened" if idle else ""}{", while a skip waits" if wait else ""}: the page closes, nothing skips or pauses ({m.cmds})')
    # nothing to skip to: no track, the radio
    m = machine(font=font, status=3, playing=False); m.open(); m.timers = []; settle(m); m.cmds = []; before = m.landscape()
    m.gesture((300, 160), (200, 160)); expect(not m.cmds and m.landscape().tobytes() == before.tobytes(), 'nothing playing: a swipe does nothing')
    m = swiper(font, status=3); before = m.landscape(); m.setword(m.call(PSYMS['rd_list']) - 36, 2)   # RD_PLAYING
    m.gesture((300, 160), (200, 160)); expect(not m.cmds and m.landscape().tobytes() == before.tobytes(), 'the radio is on: a swipe does nothing')
    # A fast swipe can cross both thresholds in UP alone. Its animation starts at release.
    m = swiper(font, status=3)
    m.ptr('down', *px((300, 160)), m.mock_ms + 20)
    m.ptr('move', *px((295, 160)), m.mock_ms + 10)
    lift(m, (200, 160))
    for _ in range(10): m.look(50)
    m._flush_lv()
    expect([c[0] for c in m.cmds] == ['next'] and text(m) == bare, 'fast swipe waits for the track just like a held swipe')
    to_next(m); m.tick(70); m.tick(O['TP_IN_MS'])
    expect(text(m) == ref_text(m, font, NEXT, 0), 'the new title slides into place after a fast swipe')
    # stock ignored the click: the old text comes back after the wait; a swipe meanwhile is not taken, a tap is
    m = swiper(font); m.gesture((300, 160), (200, 160)); t0 = m.mock_ms
    for _ in range(4): m.tick(40)
    m.gesture((300, 160), (200, 160)); expect(len(m.cmds) == 1, 'a second swipe while the first waits is not taken')
    while m.mock_ms < t0 + O['TP_WAIT_MS'] - 40: m.tick(40)
    expect(text(m) == bare, 'no other track yet: the text stays away')
    for _ in range(12): m.tick(40)
    n, first = diff(m.landscape(), ref_frame(m, font, hub=hubs(m)))
    expect(n == 0, f'no other track by then: the old text is back ({n} {first})')
    # an abort (another window opens over the page) lets the text go back; the screen going dark puts it back at once, also while the page waits
    m = swiper(font, status=3); hold(m, (300, 160), (200, 160)); m.ptr('abort', 0, 0, m.mock_ms + 5); lift(m, (200, 160))
    for _ in range(5): m.tick(50)
    n, first = diff(m.landscape(), ref_frame(m, font, playing=False, hub=hubs(m)))
    expect(not m.cmds and n == 0, f'an abort: no skip, the text goes back ({n} {first})')
    for up in (0, 1):
        m = swiper(font, status=3); hold(m, (300, 160), (200, 160))
        if up: lift(m, (200, 160)); m.tick(60)
        m.screen(False); m.tick(70); m.screen(True); m.tick(70)
        n, first = diff(m.landscape(), ref_frame(m, font, playing=False, hub=hubs(m)))
        expect(n == 0, f'dark {"while it waits" if up else "under the finger"}: the page wakes with its text in place ({n} {first})')
    # a page Now Playing's timer opened: a swipe skips and the page stays, a tap still closes it
    m = machine(font=font); m.info = dict(REC); assert m.open_idle() == 0; m.first(); m.tick(70); m.cmds = []
    calls = m.gesture((300, 160), (200, 160))
    expect([c[0] for c in m.cmds] == ['next'] and 'navigator_back' not in [c[0] for c in calls], f'auto-opened: a swipe skips, the page stays ({m.cmds})')
    calls = m.gesture((240, 160), (241, 160)) + m.eject()
    expect(len(m.cmds) == 1 and 'navigator_back' in [c[0] for c in calls], 'auto-opened: a tap closes')


def ref_text(m, font, song, off):
    r = Ref(font)
    for n in ('title', 'artist', 'album'): r.field(n, song[n], off=off)
    return b''.join(r.img.crop(tape_art.TEXT[n]['rect']).tobytes() for n in ('title', 'artist', 'album'))


def idle_touch_tests(ctx):
    """A page opened by Now Playing's timer (tape_open_idle): a tap anywhere closes it (docs/modules/tape.md "Touch"); a page opened from the More sheet is unchanged."""
    expect = ctx.expect
    names = lambda c: [x[0] for x in c]

    def auto():
        m = machine(); assert m.open_idle() == 0; m.first(); return m
    for pt in ((240, 160), (100, 100), (450, 300), (60, 20), (50, 25), (24, 50)):
        m = auto(); m.cmds = []; calls = m.gesture(pt, (pt[0] + 3, pt[1] - 2)) + m.eject()
        expect(m.cmds == [] and names(calls).count('navigator_back') == 1, f'auto-opened: a tap at landscape {pt} closes the page and plays / pauses nothing ({names(calls)})')
    for pt in ((24, 25), (1, 1), (48, 48)):
        m = auto(); m.cmds = []; calls = m.gesture(pt, pt) + m.eject()
        expect(names(calls).count('navigator_back') == 1 and not m.cmds, f'auto-opened: the screw at {pt} still closes')
    m = auto()
    m.ptr('down', 295, 20, m.mock_ms + 40)
    held = m.landscape()
    m.ptr('up', 200, 200, m.mock_ms + 50)
    expect('navigator_back' not in names(m.calls) and not m.cmds and held.tobytes() != m.landscape().tobytes(), 'auto-opened: the screw still shows pressed; lifted elsewhere closes nothing')
    for a, b in (((240, 60), (240, 129)), ((200, 100), (270, 170)), ((24, 25), (200, 200))):
        m.cmds = []; calls = m.gesture(a, b); m.tick(O['TP_DECK_BACK_MS'] + 20)
        expect(not m.cmds and 'navigator_back' not in names(calls), f'auto-opened: a drag {a} -> {b} does nothing')
    m.cmds = []; m.ptr('down', 100, 100, m.mock_ms + 40); m.ptr('abort', 100, 100, m.mock_ms + 10); m.ptr('up', 100, 100, m.mock_ms + 10)
    expect(not m.cmds and 'navigator_back' not in names(m.calls), 'auto-opened: an abort does nothing')
    # the timer firing on a page that is already up changes nothing: a More-opened page keeps pausing, an auto-opened one keeps closing
    m = opened()
    expect(m.open_idle() == 0, 'the timer on a More-opened page: 0, left alone')
    m.cmds = []; calls = m.gesture((240, 160), (243, 158))
    expect(m.cmds == [('playpause',)] and 'navigator_back' not in names(calls), 'and its tap still plays / pauses')
    m = auto()
    expect(m.open() == 0, 'More on an auto-opened page: 0, left alone')
    m.cmds = []; calls = m.gesture((240, 160), (243, 158)) + m.eject()
    expect(m.cmds == [] and 'navigator_back' in names(calls), 'and its tap still closes')
    # destroyed: the flag goes with the page; a later More open pauses on tap
    fn, cx = m.bound[(WIN, EVT_DESTROY)]; m.call(fn, a0=cx, a1=0, count=20000000)
    m.bound = {}
    assert m.open() == 0; m.first()
    m.cmds = []; calls = m.gesture((240, 160), (243, 158))
    expect(m.cmds == [('playpause',)] and 'navigator_back' not in names(calls), 'after the auto-opened page was destroyed a More-opened page plays / pauses on tap')
    # a page that will not open: -1, no flag left for the next one
    m = machine(); del m.widgets['lv_view']
    expect(m.open_idle() == 0xffffffff, 'a page that will not open: -1')
    m = opened()
    m.cmds = []; calls = m.gesture((240, 160), (243, 158))
    expect(m.cmds == [('playpause',)], 'a fresh More-opened page plays / pauses')


OPEN_MAX = 40000000   # instructions: tape_open (LVGL init + grain/knurl + initial draw)


def life_tests(ctx):
    expect = ctx.expect
    font = real_font()
    m = machine(font=font)
    m.windows['m1plus_lvgl_fs'] = 0
    expect(m.open() == 0xffffffff and 'timer_add' not in m.names() and 'widget_on' not in m.names(), 'a window that will not open: -1, nothing registered, no timer, no bitmap')
    m = machine(font=font); del m.widgets['lv_view']
    expect(m.open() == 0xffffffff and 'navigator_back' in m.names() and 'timer_add' not in m.names(), 'an asset that is not ours (no view): the window goes again, no timer')
    m = machine(font=font); m.load_image = 1
    expect(m.open() == 0xffffffff and 'navigator_back' in m.names() and 'timer_add' not in m.names() and len(m.bitmaps) == 0, 'a picture that will not load: the window goes again, nothing stays allocated')
    m = machine(font=font); m.images['tape_screw'] = (10, 10, bytes(400))
    expect(m.open() == 0xffffffff and 'navigator_back' in m.names() and len(m.bitmaps) == 0, 'a picture of another size is refused (the payload and the pictures are one build): the window goes again, bitmaps freed')
    # tape_tex (the grain and the knurl the page lays on the shell): one of another size, or none, leaves the shell smooth and the page still opens
    smooth = asset_image('tape_shell_normal').tobytes()
    m = machine(font=font); m.images['tape_tex'] = (10, 10, bytes(400))
    expect(m.open() == 0 and bytes(m.u.mem_read(m.shell_bitmap()[0], 320 * 480 * 4)) == smooth, 'a tape_tex of another size: the page opens with the smooth shell')
    m = machine(font=font); del m.images['tape_tex']
    if PERF: m.count()
    expect(m.open() == 0 and bytes(m.u.mem_read(m.shell_bitmap()[0], 320 * 480 * 4)) == smooth, 'no tape_tex: the page opens with the smooth shell')
    if PERF: plain = m.icount
    m = machine(font=font)
    if PERF: m.count()
    expect(m.open() == 0 and bytes(m.u.mem_read(m.shell_bitmap()[0], 320 * 480 * 4)) == shell_land().transpose(Image.ROTATE_270).tobytes() != smooth, 'with tape_tex the shell gets its grain and knurl')
    if PERF:
        print('  open: %d instructions, %d of them the grain and the knurl once over 320 x 480' % (m.icount, m.icount - plain))
        expect(m.icount < OPEN_MAX, f'opening the page costs {m.icount} instructions (budget {OPEN_MAX})')
    m = machine(font=font); m.bitmap_ok = False
    expect(m.open() == 0xffffffff and 'navigator_back' in m.names() and 'timer_add' not in m.names(), 'no memory for the bitmap: the window goes again')
    m = machine(font=font)
    expect(m.open() == 0, 'the page opens')
    c = m.calls
    expect([c_[0] for c_ in c].count('timer_add') == 1 and ('timer_add', PSYMS['lvh_tick'], 8) in c, 'one LVGL host timer')
    expect(not any(n in m.names() for n in ('widget_set_visible', 'widget_move', 'widget_resize', 'widget_destroy', 'widget_set_name')), 'it moves, hides and destroys nothing in the asset')
    expect(len(m.bitmaps) == 7 and sorted(v[1:] for v in m.bitmaps.values()) == sorted([(320, 480), (320, 480), (74, 280), (56, 1344), (26, 78), (26, 26), (24, 52)]), 'seven bitmaps: the shell, LVGL display bitmap, and the five small pictures')
    expect(m.open() == 0 and 'window_open' not in m.names(), 'opening again while it is up does nothing')
    m.first()
    expect('widget_set_prop_int' not in m.names() and 'widget_set_text' not in m.names() and 'mclSetVolume' not in m.names(), 'no stock setter is called by the look')
    # idle power (the stock backlight byte): dark skips visual work, lit again catches up
    m.screen(False); m.tick(70)
    expect(not m.rects and not any(c_[0] in ('get_playtimeandlength', 'mclGetPlayStatus') for c_ in m.calls), 'screen off: visual work (reels, text, invalidation) is skipped')
    m.tick(1000)
    expect(not m.rects, 'screen off: still nothing drawn')
    m.pt = (m.pt[0] + 30, m.pt[1]); m.screen(True); m.tick(1000)
    expect(bool(m.rects), 'screen on: the first tick draws what changed while dark')
    # opened while screen is off: waits for the light before drawing text/reels
    md = machine(font=font); md.screen(False)
    expect(md.open() == 0, 'opened while screen is off')
    md.first()
    expect(not md.rects, 'screen off: first tick draws nothing')
    md.screen(True); md.tick(100)
    expect(bool(md.rects), 'screen on: draws everything on first lit tick')
    # no sound, no stock call but the ones the player's own buttons make
    expect(not any('click' in n.lower() and n not in ('playpause_quick_click', 'next_quick_click', 'prev_quick_click') for n in m.names()), 'no click sound is made')
    # destroy: the timer and all seven bitmaps and the table go, the state is clean, another window's destroy leaves the page alone
    fn, cx = m.bound[(WIN, EVT_DESTROY)]
    m.calls = []; m.call(fn, a0=WIN + 8, a1=0, count=20000000)
    expect('timer_remove' not in m.names() and 'bitmap_destroy' not in m.names(), 'a destroy of another window leaves the page alone')
    m.calls = []; m.call(fn, a0=cx, a1=0, count=20000000)
    expect([c_[0] for c_ in m.calls].count('bitmap_destroy') == 7 and 'free' in m.names(), 'destroy: the seven bitmaps and frame/table freed')
    m.timers = []; m.calls = []
    expect(m.open() == 0 and ('window_open', 'm1plus_lvgl_fs') in m.calls, 'the state is clean: it opens again')
    # nothing playing: the page shows Not Playing and still turns nothing
    m = machine(font=font, playing=False); m.status = 3
    m.open(); m.timers = []; settle(m)
    n, first = diff(m.landscape(), ref_frame(m, font, pos=0, length=0, playing=False, title='Not Playing', artist='', album='', fmt=''))
    expect(n == 0, f'nothing playing: the page shows Not Playing, 0:00 -0:00, full supply reel, and no format in the status line ({n} {first})')
    m.status = 2; m.tick(70); m.tick(70); m.paint()
    expect(not any(c[0] in ('next_quick_click', 'prev_quick_click', 'playpause_quick_click') for c in m.calls), 'ticks with no track change nothing in the player')


def paint_tests(ctx):
    expect = ctx.expect
    m = machine(font=real_font())
    m.open(); m.timers = []; m.first()
    b = m.paint()
    expect(len(b) == 1 and b[0][1] == (0, 0, 320, 480) and b[0][2] == (0, 0, 320, 480), f'paint copies the whole 320x480 LVGL frame 1:1 in one blit: {b}')
    expect(not any(c[0] in ('widget_load_image', 'bitmap_create_ex', 'timer_add') for c in m.calls), 'paint decodes nothing, makes no bitmap and no timer')
    c0 = m.glyph_calls; m.paint()
    expect(m.glyph_calls == c0, 'a paint with no change asks the font for nothing')
    m2 = machine(font=real_font()); m2.open()
    ev = m2.alloc(0x40); m2.u.mem_write(ev, bytes(0x40))
    m2.blits = []; m2.call(PSYMS['lvh_on_paint'], a0=WIN, a1=ev, count=1000000)
    expect(not m2.blits, 'a paint event without a canvas draws nothing')
    m3 = machine(font=real_font())
    m3.paint()
    expect(not m3.blits, 'a paint with no page draws nothing')
    # the first tick invalidates the dirty content rect (reels, marks, text) inside 320x480
    m4 = machine(font=real_font()); m4.open(); m4.timers = []; m4.first()
    r = m4.rects[0]
    expect(r is not None and 0 <= r[0] and 0 <= r[1] and r[0] + r[2] <= 320 and r[1] + r[3] <= 480 and r[2] > 0 and r[3] > 0, f'the first frame invalidates a valid rect inside 320x480: {r}')


def theme_tests(ctx):
    """Every theme: its pictures are the ones loaded (the shell, the hubs and the marks of the theme, the shared top and screw), the frame is the design's picture in its colours and
    model name, pixel for pixel; the saved theme is read when the page opens."""
    expect = ctx.expect
    font = real_font()
    for i, t in enumerate(THEMES):
        m = machine(font=font, status=3, theme=i)
        expect(m.open() == 0, f'{t}: the page opens')
        m.timers = []; settle(m)
        names = sorted(set(m.loads))
        want = sorted([f'tape_shell_{t}', f'tape_hubs_{t}', f'tape_marks_{t}', 'tape_top', 'tape_screw', 'tape_tex', 'tape_badge'])
        expect(names == want, f'{t}: the pictures loaded are the theme\'s three and the four shared ones ({names})')
        got = m.landscape()
        n, first = diff(got, ref_frame(m, font, theme=t, playing=False))
        expect(n == 0, f'{t}: the frame is the design\'s picture in the theme\'s colours, hubs, marks, model name {tape_art.THEMES[t]["model"]!r} ({n} {first})')
        dump(m, 'theme-' + t)
        if i:
            base = machine(font=font, status=3); base.open(); base.timers = []; settle(base)
            expect(base.landscape().tobytes() != got.tobytes(), f'{t}: differs from Normal')
    # the model names are the themes' branding and fit before the direction arrow (x 172) with the device font
    for t in THEMES:
        f = tape_art.TEXT['model']; w = sum(font.step(font.glyph(c), f['px']) for c in tape_art.THEMES[t]['model']) + 1
        expect(f['x'] + w <= tape_art.ARROW_AT[0] - 2, f'{t}: the model name {tape_art.THEMES[t]["model"]!r} is {w} px, it ends before the arrow at x {tape_art.ARROW_AT[0]}')
    # the theme is read once, at open: a change in Settings shows the next time
    m = machine(font=font, status=3, theme=1); m.open(); m.timers = []
    m.fs[THEME_FILE] = b'2\n'; m.loads.clear(); settle(m)
    expect(not any('metal' in u for u in m.loads), 'a theme saved while the page is open is not loaded under it')


WASH_MAX = 17000000   # instructions: either look of a change of cover (the cover read, reduced, blurred and scaled; then the shell, the label, the reels and the texts again), and the strip from the full-size cover
COVER = O['TP_THEME_COVER']
TAPES = (   # what plays for each tape under a cover: the machine's track, the player's record, what the picture then says
    (dict(path='/mnt/mmc/m/a.mp3'), dict(bitrate=320000, rate=44100, fmt='MP3', bits=16), dict(fmt='MP3 320')),
    ({}, dict(bitrate=915000, rate=44100, fmt='FLAC', bits=16), {}),
    ({}, dict(bitrate=2900000, rate=96000, fmt='FLAC', bits=24), dict(fmt='FLAC 24/96', badge=1)))


def wash_tests(ctx):
    """The Cover theme follows system appearance and track art, keeping the last cover while waiting for a late one."""
    expect = ctx.expect
    font = real_font()
    white, black = (250, 250, 250), (0, 0, 0)
    abbey, pale = (165, 190, 210), (224, 218, 202)
    lum = lambda c: sum(k * (v / 3294.6 if v <= 10 else ((v / 255 + .055) / 1.055) ** 2.4) for k, v in zip((.2126, .7152, .0722), c))
    for kind, tag in (('sunset', 'dark-warm'), ('blue', 'dark-cool'), (abbey, 'light-blue'), (pale, 'light-pale'), (white, 'light-white'), (black, 'dark-black')):
        for rep in (False, True) if kind in ('sunset', abbey) else (False,):   # (Repeat: the marks are stacked)
            m = machine(font=font, status=3, theme=COVER); add_cover(m, kind)
            if rep: m.mode = O['MODE_REPEAT_ALL']
            expect(m.open() == 0, f'{tag} rep={rep}: opens'); m.timers = []; settle(m)
            n, first = diff(m.landscape(), ref_frame(m, font, theme='chrome', playing=False, repeat=rep, cover=kind))
            expect(n == 0, f'{tag} rep={rep}: the frame is the design\'s picture ({n} {first})')
            if not rep: dump(m, f'cover-{tag}')
    for i, t in enumerate(THEMES):   # the tape under it is the track's, as with Auto: its name, bias line and sticker
        m = machine(font=font, status=3, theme=COVER, **TAPES[i][0]); m.info = dict(TAPES[i][1]); add_cover(m, 'blue'); m.open(); m.timers = []; settle(m)
        n, first = diff(m.landscape(), ref_frame(m, font, theme=t, playing=False, cover='blue', **TAPES[i][2]))
        expect(n == 0, f'{t} under a cover: the design\'s picture ({n} {first})')
    for kind, tag in (('blue', 'light-sys-blue'), ('sunset', 'light-sys-sunset'), (pale, 'light-sys-pale')):
        m = machine(font=font, status=3, theme=COVER, light=1); add_cover(m, kind); m.open(); m.timers = []; settle(m)
        n, first = diff(m.landscape(), ref_frame(m, font, theme='chrome', playing=False, cover=kind))
        expect(n == 0, f'Light Mode ({tag}): pale frosted shell with cover-driven label ({n} {first})')
        dump(m, f'cover-{tag}')
    for sl in (0, 1):
        w = covered(white, sys_light=sl).load(); bad = [(x, y) for x in range(190, 290) for y in range(121, 173) if max(w[x, y][:3]) > 145]
        expect(not bad, f'the window between the reels stays smoked under a white cover (sys_light={sl}: {bad[:3]})')
    for sl in (0, 1):
        for col in (white, black, abbey, pale):
            im = covered(col, sys_light=sl).load(); inks = Ref(font, 'chrome', col, sys_light=sl).style_ink
            for name in ('title', 'album', 'spec', 'big', 'status'):
                f = STYLE_FIELDS[name]; x0, y0, x1, y1 = f['rect']; ps = [im[x, y] for x in range(x0, x1) for y in range(y0, y1)]
                a, b = lum([sum(p[k] for p in ps) / len(ps) for k in range(3)]) + .05, lum(inks[f['colour']]) + .05
                r = max(a, b) / min(a, b); expect(r >= 4.5, f'sl={sl} {col} {name}: contrast {r:.2f} >= 4.5')
    # the track changes: another cover, the same one, a late one, none
    def change(m, title, artist, album):
        m.playing(title=title, artist=artist, album=album, path=f'/mnt/mmc/m/{title}.flac'); m.info = dict(m.info); m.tick(70); m.tick(600); m.swap_settle(); m.paint()
    def same(m, what, title, artist, album, cover, **kw):
        n, first = diff(m.landscape(), ref_frame(m, font, theme='chrome', playing=False, title=title, artist=artist, album=album, cover=cover, **kw))
        expect(n == 0, f'{what} ({n} {first})')
    m = machine(font=font, status=3, theme=COVER); add_cover(m, 'sunset'); add_cover(m, 'blue', 'M83', 'Junk'); add_cover(m, pale, 'Air', 'Talkie')
    m.open(); m.timers = []; settle(m)
    change(m, 'Go', 'M83', 'Junk'); same(m, 'the next album: its cover, the old one left no trace', 'Go', 'M83', 'Junk', 'blue')
    m.loads.clear(); change(m, 'Solitude', 'M83', 'Junk'); same(m, 'the same album\'s next track: the same label', 'Solitude', 'M83', 'Junk', 'blue')
    expect(not any('tape_' in u for u in m.loads), f'and no picture of the cassette is loaded again ({m.loads})')
    if PERF: m.count()
    m.playing(title='Run', artist='Air', album='Talkie', path='/mnt/mmc/m/Run.flac'); m.tick(70)
    m.setword(PSYMS['tp_next_ms'], m.mock_ms + 600); m.look(600)
    if PERF: read = m.icount
    m.look(1)
    if PERF: drawn = m.icount
    m.look(1); m.look(O['TP_DECK_SWAP_MS']); m._flush_lv(); m.paint()
    same(m, 'a change of cover is two looks: the cover read, then the label, the shell and the texts at once', 'Run', 'Air', 'Talkie', pale)
    if PERF:
        print('  a change of cover: %d instructions to read it, %d to draw it' % (read, drawn))
        expect(1000000 < read < WASH_MAX and 1000000 < drawn < WASH_MAX, f'each of the two looks that change the cover costs {read} and {drawn} instructions (budget {WASH_MAX} each)')
    change(m, 'Late', 'Nobody', 'Unknown'); same(m, 'no cover yet: the last one stays', 'Late', 'Nobody', 'Unknown', pale)
    add_cover(m, 'sunset', path='/tmp/coverpic.jpg'); m.fs['/tmp/coverpic.jpg'] = b'late cover'; m.setword(pod.DATA['COVER_SRC'][0], O['COVER_SRC_EMBEDDED'])
    m.tick(500); m.swap_settle(); m.paint(); same(m, 'the late cover lands: shown', 'Late', 'Nobody', 'Unknown', 'sunset')
    m.setword(pod.DATA['COVER_SRC'][0], 0); m.fs.pop('/tmp/coverpic.jpg'); m.files.pop('/tmp/coverpic.jpg', None)
    change(m, 'Bare', 'None', 'Nothing')
    for _ in range(O['NP_ART_SETTLE'] + 1): m.tick(500)
    m.swap_settle(); m.paint(); same(m, 'a track without a cover: the theme\'s paper and inks are back', 'Bare', 'None', 'Nothing', None)
    m.tick(500); change(m, 'Go', 'M83', 'Junk'); same(m, 'and a cover after it is drawn again', 'Go', 'M83', 'Junk', 'blue')
    # the next track is hi-res: the tape under the cover is Metal's, with the sticker, as with Auto
    m.info = dict(TAPES[2][1]); m.playing(title='Go', artist='M83', album='Junk', path='/mnt/mmc/m/hires.flac'); m.tick(70); m.tick(600); m.swap_settle(); m.paint()
    n, first = diff(m.landscape(), ref_frame(m, font, theme='metal', playing=False, title='Go', artist='M83', album='Junk', cover='blue', **TAPES[2][2]))
    expect(n == 0, f'a hi-res track: the Metal tape under the cover ({n} {first})')
    # the strip: from the 168 px cache first, then from the full-size /tmp/coverpic.jpg in place: only the label behind the reels is painted, no eject
    m = machine(font=font, status=3, theme=COVER); add_cover(m, 'sunset'); m.open(); m.timers = []; settle(m)
    n, hd = 400, vinyl_art.cover('sunset', 400).convert('RGBA')
    m.fs['/tmp/coverpic.jpg'] = b'hd-cover-bytes'; m.files['/tmp/coverpic.jpg'] = 9000; m.images['file:///tmp/coverpic.jpg'] = (n, n, hd.tobytes())
    m.setword(pod.DATA['COVER_SRC'][0], O['COVER_SRC_EMBEDDED']); m.u.mem_write(pod.DATA['COVER_PARSED'][0], b'/mnt/mmc/m/so-what.flac\0')
    before = m.landscape()
    if PERF: m.count()
    m.tick(O['NP_ART_MS'] + 50)
    if PERF: cost = m.icount
    m.paint()
    _CACHE['px', 'sunset-hd'] = cover_px('sunset'); covered('sunset-hd', tape_art.print_strip([hd.getpixel((x, y))[:3] for y in range(n) for x in range(n)], n))
    got = m.landscape(); bad, first = diff(got, ref_frame(m, font, theme='chrome', playing=False, cover='sunset-hd')); box = ImageChops.difference(got.convert('RGB'), before.convert('RGB')).getbbox()
    expect(bad == 0 and box and box[1] >= O['TP_PRINT_Y0'] and box[3] <= O['TP_PRINT_Y1'], f'the full-size cover sharpens the strip and nothing else ({bad} {first}, {box})')
    if PERF:
        expect(cost < WASH_MAX, f'the full-size cover costs {cost} instructions')
        print('  the strip from the full-size cover: %d instructions' % cost)
    # Real JPEG in /tmp/coverpic.jpg: tp_load_hd uses pv_decode_cover_jpeg directly without widget_load_image
    import io
    m = machine(font=font, status=3, theme=COVER); add_cover(m, 'sunset'); m.open(); m.timers = []; settle(m)
    hd_buf = io.BytesIO(); hd.convert('RGB').save(hd_buf, 'JPEG', quality=95)
    hd_raw = hd_buf.getvalue()
    m.fs['/tmp/coverpic.jpg'] = hd_raw; m.contents = {'/tmp/coverpic.jpg': hd_raw}
    m.setword(pod.DATA['COVER_SRC'][0], O['COVER_SRC_EMBEDDED']); m.u.mem_write(pod.DATA['COVER_PARSED'][0], b'/mnt/mmc/m/so-what.flac\0')
    before_j = m.landscape(); m.loads = []
    m.tick(O['NP_ART_MS'] + 50); m.paint()
    box_j = ImageChops.difference(m.landscape().convert('RGB'), before_j.convert('RGB')).getbbox()
    expect(box_j and box_j[1] >= O['TP_PRINT_Y0'] and box_j[3] <= O['TP_PRINT_Y1']
           and 'file:///tmp/coverpic.jpg' not in m.loads,
           f'tp_load_hd decodes real JPEG via pv_decode_cover_jpeg without widget_load_image ({box_j}, loads={m.loads})')
    # The optional stamp and strip share one allocation. Without it the regular tape still opens.
    m = machine(font=font, status=3, theme=COVER); add_cover(m, 'sunset')
    m.calloc_fail_size = 4 * (O['TP_STAMP_SZ'] ** 2 + (O['TP_SLABEL_X1'] - O['TP_SLABEL_X0']) * (O['TP_PRINT_Y1'] - O['TP_PRINT_Y0']))
    assert m.open() == 0; m.timers = []; settle(m)
    same(m, 'without cover memory the paper shell stays', 'So What', 'Miles Davis', 'Kind of Blue', None)
    expect(not any('tape_mat_' in u or 'tape_hubs_big' in u for u in m.loads), 'no unused cover layers are loaded')
    # the other themes keep their own label, whatever cover there is
    for i, t in ((0, 'normal'), (1, 'chrome'), (2, 'metal'), (3, 'chrome')):
        m = machine(font=font, status=3, theme=i, light=i & 1); add_cover(m, 'sunset'); m.open(); m.timers = []; settle(m); m.tick(500)
        n, first = diff(m.landscape(), ref_frame(m, font, theme=t, playing=False))
        expect(n == 0 and not any('/art/' in u or 'cover' in u for u in m.loads), f'theme {i}, an album with a cover: the {t} label, no cover is looked for ({n} {first})')


def setting_tests(ctx):
    """Settings > Now Playing > Display Mode > Theme (m1plus_dispmode) and its picker Cassette Theme (m1plus_tapetheme): the value row shows Normal, Chrome or Metal and opens the picker; a tap on a picker row saves
    the theme atomically and moves the check; the Tape page reads the theme when it opens."""
    expect, P = ctx.expect, pod_pages
    C, T = P.DISPMODE_PAGE, P.THEME_PAGE
    dm_i = next(i for i, r in enumerate(P.NPSET_PAGE.rows) if r.action == P.ACT_PAGE and r.arg == P.DISPMODE_PAGE_INDEX)
    expect(P.NPSET_PAGE.rows[dm_i].label == 'Display Mode' and C.title == 'Display Mode' and [(r.label, r.action, r.arg) for r in C.rows][1:4] == [('Theme', P.ACT_CTHEME, P.THEME_PAGE_INDEX), ('Record', P.ACT_VREC, P.RECORD_PAGE_INDEX), ('Base', P.ACT_VTHEME, P.VTHEME_PAGE_INDEX)]
           and P.ACT_CTHEME in P.VALUE_ACTIONS and P.CTHEME_VALUES == ('Normal', 'Chrome', 'Metal', 'Auto', 'Cover') and C.key == 'm1plus_dispmode' and any(isinstance(x, P.Hdr) and x.text == 'Cassette Mode' for x in C.layout) and any(isinstance(x, P.Hdr) and x.text == 'Vinyl Mode' for x in C.layout),
           'Now Playing has the Display Mode row; its page has a Cassette Mode header over the Theme value row, then a Vinyl Mode header over the Record row')
    expect([(r.label, r.action, r.arg) for r in T.rows] == [('Normal', P.ACT_THEMESET, 0), ('Chrome', P.ACT_THEMESET, 1), ('Metal', P.ACT_THEMESET, 2), ('Cover', P.ACT_THEMESET, 4), ('Auto', P.ACT_THEMESET, 3)] and T.title == 'Cassette Theme'
           and T.key == 'm1plus_tapetheme' and P.CTHEME_VALUES == tuple(n.capitalize() for n in THEMES) + ('Auto', 'Cover') and (O['TP_THEME_AUTO'], COVER) == (3, 4), 'the picker: Normal, Chrome, Metal, Cover (4) and Auto (3), titled Cassette Theme')
    def mk(data=None, language=None):
        m = Machine()
        if data is not None: m.fs[THEME_FILE] = data
        if language: m.set_language(language)
        return m

    def label(m):
        buf = m.alloc(64); m.u.mem_write(buf, bytes(64))
        m.call(PSYMS['pod_value_str'], a0=P.ACT_CTHEME, a1=P.THEME_PAGE_INDEX, a2=buf, a3=64, count=2000000)
        return m.read_cstr(buf).encode('latin-1').decode('utf-8')

    def checks(m):
        return [m.call(PSYMS['pod_pick_checked'], a0=P.ACT_THEMESET, a1=i, count=2000000) for i in range(5)]

    m = mk()
    expect(label(m) == 'Auto' and THEME_FILE not in m.fs, 'with nothing saved the theme is Auto, and reading writes nothing')
    for data, want in ((b'1\n', 'Chrome'), (b'1', 'Chrome'), (b'2\n', 'Metal'), (b'2', 'Metal'), (b'0\n', 'Normal'), (b'0', 'Normal'),
                       (b'3\n', 'Auto'), (b'3', 'Auto'), (b'4\n', 'Cover'), (b'4', 'Cover'), (b'5\n', 'Auto'), (b'6\n', 'Auto'),
                       (b'7\n', 'Auto'), (b'', 'Auto'), (b'x', 'Auto'), (b'11', 'Auto'), (b'1\n\n', 'Auto'), (b'12', 'Auto'), (b' 1\n', 'Auto'), (b'\x001', 'Auto'), (b'-1', 'Auto'), (b'0\n\n', 'Auto'), (b'00', 'Auto')):
        expect(label(mk(data)) == want, f'saved {data!r}: {want}')
    expect(checks(mk()) == [0, 0, 0, 1, 0], 'with nothing saved the check is on Auto')
    expect([checks(mk(d)) for d in (b'0\n', b'1\n', b'2\n', b'3\n', b'4\n', b'9')] == [[int(i == k) for i in range(5)] for k in (0, 1, 2, 3, 4, 3)], 'a saved theme has the check; an invalid file is Auto')
    m = mk()
    for want_file, k in ((b'1\n', 1), (b'2\n', 2), (b'3\n', 3), (b'4\n', 4), (b'0\n', 0), (b'1\n', 1)):
        r = m.call(PSYMS['pod_pick_choose'], a0=P.ACT_THEMESET, a1=k, count=3000000)
        expect(r != 0xffffffff and m.fs.get(THEME_FILE) == want_file and THEME_FILE + '.tmp' not in m.fs and ('rename', THEME_FILE + '.tmp', THEME_FILE) in m.calls and ('fsync', '/mnt/data/m1plus') in m.calls
               and checks(m) == [int(i == k) for i in range(5)], f'choosing {P.CTHEME_VALUES[k]}: written atomically ({m.fs.get(THEME_FILE)!r}), the check follows')
    m = mk(b'1\n'); m.fail.add(('write', THEME_FILE + '.tmp'))
    expect(m.call(PSYMS['pod_pick_choose'], a0=P.ACT_THEMESET, a1=2, count=3000000) == 0xffffffff and m.fs.get(THEME_FILE) == b'1\n' and THEME_FILE + '.tmp' not in m.fs and checks(m) == [0, 1, 0, 0, 0],
           'a failed write changes neither the file nor the check')
    m = mk(b'2\n'); m.fail.add(('rename', THEME_FILE))
    expect(m.call(PSYMS['pod_pick_choose'], a0=P.ACT_THEMESET, a1=0, count=3000000) == 0xffffffff and m.fs.get(THEME_FILE) == b'2\n' and checks(m) == [0, 0, 1, 0, 0], 'a failed rename changes neither')
    # the setting is what the Tape page opens with
    for data, t in ((None, 'chrome'), (b'0\n', 'normal'), (b'1\n', 'chrome'), (b'2\n', 'metal'), (b'4\n', 'chrome'), (b'5\n', 'chrome'), (b'', 'chrome')):   # nothing saved or not a theme: Auto, Chrome for the CD-quality FLAC that plays
        mt = machine(font=real_font(), status=3, theme=None, path='/mnt/mmc/m/a.flac')
        if data is not None: mt.fs[THEME_FILE] = data
        mt.open()
        expect(f'tape_shell_{t}' in mt.loads and sum(u.startswith('tape_shell_') for u in mt.loads) == 1, f'the Tape page opens with the {t} theme for a saved {data!r}')
    # localisation: pod_value_str translates the key in every language
    for loc in pod_i18n.ALL_TABLES:
        for data, key in ((b'0\n', 'Normal'), (b'1\n', 'Chrome'), (b'2\n', 'Metal'), (b'4\n', 'Cover'), (None, 'Auto')):
            m_ = mk(data, loc)
            expect(label(m_) == m_.tr(key).encode('latin-1').decode('utf-8'), f'{loc}: {key} is translated ({label(m_)!r})')


def symmetry_tests(ctx):
    """The static art is symmetric about the cassette's centre line x 240 (479.5 in pixel terms): the label is centred (32 px of shell each side, a bug in V2.1oXTR had 25 and 39), and so
    are the panel, the window, the reels, the bottom section and its holes, the screws; the pairs and the centred parts from the layout constants, and the shell picture's own shapes.
    The shell's LIGHT is deliberately not symmetric (material pass: it falls off from the top left, the label sits in the frame's shadow on its top and left, a diagonal sheen): the shapes are
    found by colour with a tolerance wide enough for that shading, and one assertion states the asymmetry (the shell's left rim is lighter than its right)."""
    expect = ctx.expect
    A = tape_art
    C = 240
    mid = lambda b: (b[0] + b[2]) / 2
    for name, b in (('the cassette', A.CASS), ('the label', A.LABEL), ('the panel', A.PANEL), ('the clear window', A.CLEAR), ('the window overlay', A.TOP_RECT), ('the label\'s frame (label +- 4)', (A.LABEL[0] - 4, 0, A.LABEL[2] + 4, 0))):
        expect(mid(b) == C, f'{name} is centred on x {C} ({b[0]} .. {b[2]})')
    expect(A.REEL_CX[0] + A.REEL_CX[1] == 2 * C and A.LABEL[0] - A.CASS[0] == A.CASS[2] - A.LABEL[2] and A.LABEL[0] - A.CASS[0] == 33, 'the reels are mirror images; the shell shows 33 px left and right of the label')
    expect(A.PANEL[0] - A.LABEL[0] == A.LABEL[2] - A.PANEL[2] and A.CLEAR[0] - A.PANEL[0] == A.PANEL[2] - A.CLEAR[2], 'the panel sits centred in the label, the window in the panel')
    expect(A.SCREW_AT[0] + (W - 1 - A.SCREW_AT[0]) == W - 1 and 22 + 458 == 2 * C, 'the corner screws are at x 22 and 458')
    # the layout on the label keeps its spacing to the label's edges on both sides: the title and the times start and end the same margin in, the marks the same distance from the right edge as before
    T = A.TEXT
    expect(T['title']['x'] - A.LABEL[0] == 10 and A.LABEL[2] - (T['title']['x'] + T['title']['room']) == 8 and A.LABEL[2] - T['times']['x'] == 8 and A.LABEL[2] - A.PLAY_AT[0] == 20 == A.LABEL[2] - A.REPEAT_AT[0],
           'text and marks keep their old spacing to the label edges (10 / 8 / 8 / 20 px)')
    expect(T['big']['rect'][0] - A.LABEL[0] == 2 and T['status']['rect'][2] <= A.LABEL[2] and A.ARROW_AT[0] + 34 < T['status']['rect'][0] and T['model']['rect'][2] < A.ARROW_AT[0], 'the A, the fine print, the arrow and the status line are on the label in their order')
    # the shell picture (every theme): the label's paper, the band and the dark panel start and end symmetrically; the bottom section's holes are mirror images
    for t in THEMES:
        sh = shell_land(t).convert('RGB').load()
        def runs(y, pred, x0=0, x1=480):
            out, start = [], None
            for x in range(x0, x1):
                if pred(sh[x, y]):
                    if start is None: start = x
                elif start is not None: out.append((start, x - 1)); start = None
            if start is not None: out.append((start, x1 - 1))
            return out
        def mirrored(rs, tol=1):
            return all(any(abs((a + b) - (479 - d + 479 - c)) <= 2 * tol for c, d in rs) for a, b in rs)
        panel = runs(115, lambda p: max(p) < 55, 80, 400)
        expect(panel and (panel[0][0] + panel[-1][1]) in (479, 480, 478), f'{t}: the dark panel spans {panel[0][0]} .. {panel[-1][1]}, centred on x 240')
        paper_t = A.THEMES[t]['paper'][0]
        near = lambda p: sum(abs(p[i] - paper_t[i]) for i in range(3)) < 60
        pr = runs(50, near, 20, 460)   # (its left end lies in the frame's shadow, 2.5 px wide, under the page's grain: the run may start up to 5 px in)
        expect(pr and abs((pr[0][0] + pr[-1][1]) - 479) <= 5, f'{t}: the paper spans {pr[0][0]} .. {pr[-1][1]} (centre {(pr[0][0] + pr[-1][1]) / 2}), centred on x 240')
        band = A.THEMES[t]['band']
        if t != 'metal':   # (the Metal band is nearly the shell's colour: its paper stands for it)
            bn = runs(150, lambda p: sum(abs(p[i] - band[i]) for i in range(3)) < 90, 20, 460)
            expect(bn and abs((bn[0][0] + bn[-1][1]) - 479) <= 3 and bn[0][0] <= A.LABEL[0] + 1, f'{t}: the band spans {bn[0][0]} .. {bn[-1][1]}, the label\'s width, centred on x 240')
        dk = lambda p: max(p) < 18
        left, right = runs(290, dk, 115, 155), runs(290, dk, 325, 365)
        expect(left and right and (479 - left[-1][1], 479 - left[0][0]) == (right[0][0], right[-1][1]),
               f'{t}: the pinch-roller holes at y 290 span {left[0][0]} .. {left[-1][1]} and {right[0][0]} .. {right[-1][1]}: mirror images about x 240')
    # the body's outline: symmetric 472 x 312 shell centred on x 240
    sh = shell_land('normal').convert('RGB').load()
    lit = [x for x in range(0, 480) if sum(sh[x, 160]) > sum(A.BG) + 60]
    expect(lit and abs(lit[0] + lit[-1] - 479) <= 2, f'the body\'s lit outline at y 160 spans {lit[0]} .. {lit[-1]}: centred on x 240')
    # the knurl: its cell grid is aligned the same on both sides (4 px pitch from x 0), and the unknurled rim band is as wide each side
    expect(480 % 4 == 0 and (A.CASS[0] - 4) % 4 == 0, 'the knurl grid starts at x 0 and 480 is a whole number of cells: the cells mirror about x 240')


SWITCH_MAX = 32000000   # instructions: the tick that changes the tape (three pictures decoded, the grain and the knurl over the shell, every reel pixel and mark again)


def quality_tests(ctx):
    """The playing stream's quality (the player's own record, mclGetInfo): the status line's format, the sticker, and with the Auto theme the tape itself; what a change of
    track does and when; a tape whose pictures will not load."""
    expect = ctx.expect
    font = real_font()
    I = lambda fmt, rate, bits, bitrate=900000, pos=0, len=0: dict(bitrate=bitrate, rate=rate, fmt=fmt, bits=bits, pos=pos, len=len)
    CASES = (   # the player's record, the file, the status line's format, Auto's tape, the sticker
        (I('MP3', 44100, 16, 320000), 'a.mp3', 'MP3 320', 'normal', 0), (I('AAC', 44100, 16, 256999), 'a.m4a', 'M4A 256', 'normal', 0), (I('OGG', 48000, 16, 0), 'a.ogg', 'OGG', 'normal', 0),
        (I('MP3', 96000, 24, 320000), 'a.mp3', 'MP3 320', 'normal', 0),
        (I('ALAC', 44100, 16), 'a.m4a', 'M4A 16/44.1', 'chrome', 0), (I('FLAC', 44100, 16), 'a.flac', 'FLAC 16/44.1', 'chrome', 0), (I('FLAC', 48000, 16), 'a.flac', 'FLAC 16/48', 'chrome', 0),
        (I('FLAC', 48000, 24), 'a.flac', 'FLAC 24/48', 'metal', 1), (I('FLAC', 44100, 24), 'a.flac', 'FLAC 24/44.1', 'metal', 1), (I('FLAC', 88200, 16), 'a.flac', 'FLAC 16/88.2', 'metal', 1),
        (I('FLAC', 96000, 24), 'a.flac', 'FLAC 24/96', 'metal', 1), (I('WAV', 192000, 24), 'a.wav', 'WAV 24/192', 'metal', 1), (I('APE', 176400, 24), 'a.ape', 'APE 24/176.4', 'metal', 1),
        (I('DSD', 2822400, 1), 'a.dsf', 'DSD64', 'metal', 2), (I('DSF', 5644800, 1), 'a.dff', 'DSD128', 'metal', 2), (I('DSD', 11289600, 1), 'a.dsf', 'DSD256', 'metal', 2),
        (None, 'a.flac', 'FLAC', 'chrome', 0), (None, 'a.mp3', 'MP3', 'normal', 0), (None, 'a.dsf', 'DSF', 'metal', 2), (None, 'a.wav', 'WAV', 'chrome', 0),
        (I('', 44100, 16), 'a.flac', 'FLAC', 'chrome', 0), (I('FLAC', 0, 16), 'a.mp3', 'MP3', 'normal', 0),
    )

    def page(info, name, theme):
        m = machine(font=font, status=3, theme=theme, path='/mnt/mmc/m/' + name); m.info = info
        assert m.open() == 0
        m.timers = []; settle(m)
        return m

    for info, name, fmt, tape, badge in CASES:
        m = page(info, name, 3)
        shells = [u for u in m.loads if u.startswith('tape_shell_')]
        n, first = diff(m.landscape(), ref_frame(m, font, theme=tape, playing=False, fmt=fmt, badge=badge))
        expect(shells == [f'tape_shell_{tape}'] and n == 0,
               f'Auto, {name} {info and (info["fmt"], info["rate"], info["bits"], info["bitrate"])}: one shell loaded, {tape}; "{fmt}" on the status line; sticker {tape_art.BADGE_TEXT[badge]!r} ({shells}, {n} {first})')
        if badge == 1 and info['rate'] == 96000: dump(m, 'quality-hires')
        if badge == 2 and info and info['rate'] == 2822400: dump(m, 'quality-dsd')
        if fmt == 'MP3 320' and info and info['rate'] == 44100: dump(m, 'quality-lossy')
        if fmt == 'FLAC 16/44.1': dump(m, 'quality-cd')
    # a stream's address: its ".view" is not a format, the player's record gives it
    for url in ('http://h/rest/stream.view?id=1', 'https://h/rest/stream.view?id=a.b'):
        m = machine(font=font, status=3, theme=3, path=url); m.info = I('FLAC', 96000, 24)
        assert m.open() == 0
        m.timers = []; settle(m)
        n, first = diff(m.landscape(), ref_frame(m, font, theme='metal', playing=False, fmt='FLAC 24/96', badge=1))
        expect(n == 0, f'{url}: "FLAC 24/96" from the record, not the address\'s extension ({n} {first})')
    # a chosen theme keeps its tape: the format and the sticker still follow the stream
    for t in range(3):
        m = page(I('FLAC', 96000, 24), 'a.flac', t)
        n, first = diff(m.landscape(), ref_frame(m, font, theme=THEMES[t], playing=False, fmt='FLAC 24/96', badge=1))
        expect([u for u in m.loads if u.startswith('tape_shell_')] == [f'tape_shell_{THEMES[t]}'] and n == 0, f'{THEMES[t]} chosen, a hi-res track: the chosen tape with the HI-RES sticker ({n} {first})')
    # nothing playing: Normal, no sticker, no format
    m = machine(font=font, status=1, playing=False, theme=3); m.info = None
    expect(m.open() == 0 and [u for u in m.loads if u.startswith('tape_shell_')] == ['tape_shell_normal'], 'Auto with nothing playing opens with the Normal tape')
    # the sticker's picture missing: the page opens, no sticker
    m = machine(font=font, status=3, theme=3); m.info = I('FLAC', 96000, 24); del m.images['tape_badge']
    expect(m.open() == 0, 'no tape_badge: the page opens')
    m.timers = []; settle(m)
    n, first = diff(m.landscape(), ref_frame(m, font, theme='metal', playing=False, fmt='FLAC 24/96', badge=0))
    expect(n == 0, f'no tape_badge: the hi-res track shows no sticker, everything else as designed ({n} {first})')

    # a change of track, Auto: one event at TP_INFO_MS, the text, time, format, sticker and tape all of the last track until then; the player is not asked meanwhile
    m = page(I('MP3', 44100, 16, 320000), 'a.mp3', 3)
    def change(title, name, info, pos=30, length=300):
        m.play([m.song(title, 'Artist', 'Album', path='/mnt/mmc/m/' + name, name=name)], 0); m.pt = (pos, length); m.info = info
        m.loads.clear(); m.info_calls = 0
    old = lambda: ref_frame(m, font, pos=14, length=562, theme='normal', playing=False, title='So What', artist='Miles Davis', album='Kind of Blue', fmt='MP3 320')
    change('Hi', 'b.flac', I('FLAC', 96000, 24))
    m.tick(70); m.paint()
    n, first = diff(m.landscape(), old())
    expect(n == 0 and not m.loads and m.info_calls >= 1, f'the new track\'s first update: the last track\'s text, time, packs, format and tape still, the record (still length 0 here) not used, nothing loaded ({n} {first}, {m.loads}, {m.info_calls})')
    for _ in range(8): m.tick(70)   # 560 ms since the first update
    m.paint()
    n, first = diff(m.landscape(), old())
    expect(not m.loads and m.info_calls > 8 and n == 0 and O['TP_INFO_MS'] == 600, f'a record with no length is not the new track\'s: for 600 ms nothing of it shows, the player is asked at every look ({n} {first}, {m.info_calls})')
    before = len(m.bitmaps)
    if PERF: m.count()
    m.tick(70)
    if PERF: cost = m.icount
    destroyed = [c_[0] for c_ in m.calls].count('bitmap_destroy')
    m.swap_settle()
    whole = any(r and r[0] <= 0 and r[1] <= 0 and r[2] >= 320 and r[3] >= 480 for r in m.rects)
    m.paint()
    n, first = diff(m.landscape(), ref_frame(m, font, pos=30, length=300, theme='metal', playing=False, title='Hi', artist='Artist', album='Album', fmt='FLAC 24/96', badge=1))
    expect(sorted(m.loads) == ['tape_hubs_metal', 'tape_marks_metal', 'tape_shell_metal', 'tape_tex'] and n == 0,
           f'then the tape changes: Metal\'s three pictures (and the texture) loaded, the whole frame the design\'s Metal picture with the track, "FLAC 24/96" and the HI-RES sticker ({sorted(m.loads)}, {n} {first})')
    expect(len(m.bitmaps) == before == 7 and destroyed >= 3 and whole, f'the old tape\'s three bitmaps are freed (still {len(m.bitmaps)} bitmaps) and the whole view is invalidated ({m.rects[:2]})')
    if PERF:
        print('  a change of tape: %d instructions in its tick' % cost)
        expect(cost < SWITCH_MAX, f'the tick that changes the tape costs {cost} instructions (budget {SWITCH_MAX})')
    dump(m, 'quality-switch')
    m.loads.clear(); m.tick(70); m.tick(500)
    expect(not m.loads, 'the next ticks load nothing')
    # the same tape for the next track: nothing loaded, the sticker stays through the wait and is right after it
    change('Dsd', 'c.dsf', I('DSD', 2822400, 1))
    m.tick(70); m.paint()
    n, first = diff(m.landscape(), ref_frame(m, font, pos=30, length=300, theme='metal', playing=False, title='Hi', artist='Artist', album='Album', fmt='FLAC 24/96', badge=1))
    expect(n == 0, f'a DSD track after it: during the wait the last track\'s text, format and sticker stay ({n} {first})')
    m.tick(600); m.paint()
    n, first = diff(m.landscape(), ref_frame(m, font, pos=30, length=300, theme='metal', playing=False, title='Dsd', artist='Artist', album='Album', fmt='DSD64', badge=2))
    expect(n == 0 and not m.loads, f'then "DSD64" and the DSD sticker on the same tape, nothing loaded ({n} {first}, {m.loads})')
    # a second change inside the wait restarts it with the newest track: the skipped one is never shown, not even with its own tape
    change('Skipped', 'x.flac', I('FLAC', 96000, 24)); m.tick(70); m.tick(300)
    change('Newest', 'y.mp3', I('MP3', 44100, 16, 320000)); m.tick(70); m.tick(400); m.paint()
    n, first = diff(m.landscape(), ref_frame(m, font, pos=30, length=300, theme='metal', playing=False, title='Dsd', artist='Artist', album='Album', fmt='DSD64', badge=2))
    expect(n == 0 and not m.loads, f'a change 370 ms into the wait: 800 ms after the first, still the last shown track, nothing loaded ({n} {first})')
    m.tick(200); m.swap_settle(); m.paint()
    n, first = diff(m.landscape(), ref_frame(m, font, pos=30, length=300, theme='normal', playing=False, title='Newest', artist='Artist', album='Album', fmt='MP3 320'))
    expect(n == 0, f'600 ms after the newest change: its text, format and tape, and not the skipped track\'s ({n} {first})')
    # the player's record arrives late (still empty after the wait): the extension's tape first, the stream's when it is there
    change('Late', 'd.flac', None)
    m.tick(70); m.tick(600); m.swap_settle(); m.paint()
    n, first = diff(m.landscape(), ref_frame(m, font, pos=30, length=300, theme='chrome', playing=False, title='Late', artist='Artist', album='Album', fmt='FLAC'))
    expect(n == 0, f'no record after the wait: the tape of the extension (Chrome for .flac), no sticker ({n} {first})')
    m.info = I('FLAC', 192000, 24); m.tick(70); m.swap_settle(); m.paint()
    n, first = diff(m.landscape(), ref_frame(m, font, pos=30, length=300, theme='metal', playing=False, title='Late', artist='Artist', album='Album', fmt='FLAC 24/192', badge=1))
    expect(n == 0, f'the record arrives: Metal, "FLAC 24/192", HI-RES ({n} {first})')
    # a VBR file: the bit rate shown is the first look's at the track's own record, the status line is not redrawn as it moves
    shown = lambda title, fmt: diff(m.landscape(), ref_frame(m, font, pos=30, length=300, theme='normal', playing=False, title=title, artist='Artist', album='Album', fmt=fmt))[0] == 0
    change('Vbr', 'e.mp3', I('FLAC', 192000, 24)); m.tick(70)      # the last track's record at the change, this track's within the wait
    m.info = I('MP3', 44100, 16, 192000); m.tick(600); m.swap_settle(); m.paint()
    a = m.landscape()
    m.info = I('MP3', 44100, 16, 224000); m.tick(70); m.paint()
    expect(a.tobytes() == m.landscape().tobytes() and shown('Vbr', 'MP3 192'), 'a moving bit rate does not redraw: "MP3 192" stays')
    # the last track's record outlives the wait, the next track has its codec, rate and bits: its bit rate is shown when its record arrives, and then stays
    change('Stale', 'g.mp3', I('MP3', 44100, 16, 128000)); m.tick(70); m.tick(600); m.paint()
    expect(shown('Stale', 'MP3 128'), 'the record still the one of the change after the wait: shown as it is ("MP3 128")')
    m.tick(70); m.info = I('MP3', 44100, 16, 320000); m.tick(70); m.paint()
    expect(shown('Stale', 'MP3 320'), 'the track\'s own record arrives with another bit rate only: "MP3 320"')
    m.info = I('MP3', 44100, 16, 300000); m.tick(70); m.paint()
    expect(shown('Stale', 'MP3 320'), 'and from then a moving bit rate does not redraw')
    # the page leaves the front and comes back inside the wait (a full redraw of the same track): the wait and the doubt are kept
    change('Front', 'h.mp3', I('MP3', 44100, 16, 128000)); m.tick(70)
    m.top_main = WIN + 0x100; m.tick(0); m.top_main = WIN; m.info_calls = 0; m.mock_ms += 70; m.first(); m.paint()
    expect(shown('Front', 'MP3'), 'back in front 140 ms after the change: the new text at once, the record (no length) still not used')
    m.tick(600); m.info = I('MP3', 44100, 16, 320000); m.tick(70); m.paint()
    expect(shown('Front', 'MP3 320'), 'and the track\'s own record, arriving after the wait, is taken ("MP3 320")')
    # the page opened right after a change of track, the record still the last track's: shown as it is, the track's own taken when it arrives
    m = page(I('MP3', 44100, 16, 128000), 'a.mp3', 3)
    n, first = diff(m.landscape(), ref_frame(m, font, theme='normal', playing=False, fmt='MP3 128'))
    m.info = I('MP3', 44100, 16, 320000); m.tick(70); m.paint()
    n2, first2 = diff(m.landscape(), ref_frame(m, font, theme='normal', playing=False, fmt='MP3 320'))
    m.info = I('MP3', 44100, 16, 300000); m.tick(70); m.paint()
    expect(n == 0 and n2 == 0 and diff(m.landscape(), ref_frame(m, font, theme='normal', playing=False, fmt='MP3 320'))[0] == 0,
           f'opened on a record that then changes its bit rate only: "MP3 128", then "MP3 320", which stays ({n} {first}, {n2} {first2})')
    m = page(I('MP3', 44100, 16, 320000), 'a.mp3', 3)
    # a tape whose pictures will not load: the one shown stays, tried once for the track, again for the next
    del m.images['tape_shell_metal']
    change('Gone', 'f.flac', I('FLAC', 96000, 24)); m.tick(70); m.tick(600); m.swap_settle(); m.paint()
    tries = m.loads.count('tape_shell_metal')
    for _ in range(5): m.tick(70)
    m.paint()
    n, first = diff(m.landscape(), ref_frame(m, font, pos=30, length=300, theme='normal', playing=False, title='Gone', artist='Artist', album='Album', fmt='FLAC 24/96', badge=1))
    expect(tries == 1 and m.loads.count('tape_shell_metal') == 1 and len(m.bitmaps) == 7 and n == 0,
           f'a missing shell: the tape shown stays (Normal), with the track\'s text, format and sticker; tried once, nothing left allocated ({m.loads.count("tape_shell_metal")} tries, {len(m.bitmaps)} bitmaps, {n} {first})')
    # a chosen theme never changes its tape
    m = page(I('MP3', 44100, 16, 320000), 'a.mp3', 1)
    m.play([m.song('Hi', path='/mnt/mmc/m/b.flac', name='b.flac')], 0); m.info = I('FLAC', 96000, 24); m.loads.clear()
    m.tick(70); m.tick(700)
    expect(not m.loads, 'Chrome chosen: a hi-res track after a lossy one loads nothing')
    # the texts: the bias line fits its room and ends where the times do; the sticker's text fits the sticker
    for t in THEMES:
        f = tape_art.TEXT['spec']; w = font.width(tape_art.THEMES[t]['spec'], f['px'])
        expect(w <= f['room'] and f['x'] == tape_art.TEXT['times']['x'], f'{t}: the bias line {tape_art.THEMES[t]["spec"]!r} is {w} px of {f["room"]}, right aligned with the times')
    f = tape_art.TEXT['badge']
    expect(all(font.width(s_, f['px']) + 1 <= f['room'] for s_ in tape_art.BADGE_TEXT) and f['rect'] == (O['TP_BADGE_X'], O['TP_BADGE_Y'], O['TP_BADGE_X'] + O['TP_BADGE_W'], O['TP_BADGE_Y'] + O['TP_BADGE_H'])
           and (tape_art.BADGE_W, tape_art.BADGE_H) == (O['TP_BADGE_W'], O['TP_BADGE_H']) and f['rect'][3] <= tape_art.SCREWS[2][1] - 13 and f['rect'][1] >= tape_art.LABEL[3] + 8,
           'the sticker: its cell is the badge field\'s rectangle, on the shell between the label and the bottom left screw; HI-RES and DSD fit it')
    d = built_demo_bytes(); image = bytearray(d)
    expect(struct.unpack_from('<I', d, pod.fileoff(image, 0x5d5f10))[0] == 0x24060034 and struct.unpack_from('<I', d, pod.fileoff(image, 0x5d5f40))[0] == 0x24a5f2c0,
           'stock: mclGetInfo copies 0x34 bytes of the player\'s record (0xa0f2c0) to its argument')


def deck_tests(ctx):
    """Insert, reel spin-up, screw eject, drag, and crossfades during track changes."""
    expect = ctx.expect
    font = real_font()
    # 1. Load-immune timing + weighted insert + 4 px bounce + 300 ms reel spin-up ramp
    m = machine(font=font, status=3, theme=COVER); add_cover(m, 'sunset')
    assert m.open() == 0; m.timers = []
    m.call(PSYMS['lvh_tick'], a0=0, count=400000000)  # tick 1: heavy render done, DK_IN armed (deck_started=0)
    m.mock_ms += 250             # simulate 250 ms slow load/paint before animation clock starts!
    m.look(0); m._flush_lv()     # tick 2: starts clock at now -> STILL at ox=-320 (0 ms eaten!)
    at_zero = m.landscape().getpixel((240, 200))[:3]
    m.look(O['TP_DECK_IN_MS'] // 2); m._flush_lv()
    mid_in = m.landscape()
    # 4 px mechanical seat press at IN_MS + BOUNCE_MS/2 (landscape top 2 px exposed as dark deck)
    m.look(O['TP_DECK_IN_MS'] // 2 + O['TP_DECK_BOUNCE_MS'] // 2); m._flush_lv()
    bounce_img = m.landscape()
    m.look(O['TP_DECK_BOUNCE_MS'] // 2 + 10); m._flush_lv(); m.paint()
    settled = m.landscape()
    n, first = diff(settled, ref_frame(m, font, theme='chrome', playing=False, cover='sunset'))
    expect(at_zero == (17, 17, 17) and mid_in.tobytes() != settled.tobytes() and bounce_img.tobytes() != settled.tobytes() and n == 0,
           f'open slide: immune to 250 ms load ({at_zero}), slides + bounces 4 px, lands exact ({n} {first})')
    # Reel motor spin-up ramp: first 70 ms tick turns much slower than steady-state after 300 ms
    m_ramp = machine(font=font, status=2, pos=14, length=562); assert m_ramp.open() == 0; m_ramp.timers = []; settle(m_ramp)
    h_start = hub_frames(m_ramp, font, 14, 562)
    m_ramp.tick(70)
    h_early = hub_frames(m_ramp, font, 14, 562)
    for _ in range(5): m_ramp.tick(70)
    h_steady0 = hub_frames(m_ramp, font, 14, 562); m_ramp.tick(70); h_steady1 = hub_frames(m_ramp, font, 14, 562)
    d_early = (h_start[1][0] - h_early[1][0]) % 24
    d_steady = (h_steady0[1][0] - h_steady1[1][0]) % 24
    expect(d_early < d_steady, f'reel spin-up ramp: first tick turns {d_early} frames < steady {d_steady} frames')
    # P3 regression: 80 ms ticks at 240 ms into ramp must not overflow 32-bit int (old overflow gave 3 -> 2; exact is 3 -> 0)
    m_ovf = machine(font=font, status=2, pos=14, length=562); assert m_ovf.open() == 0; m_ovf.timers = []; settle(m_ovf)
    m_ovf.tick(80); m_ovf.tick(80); h_before = hub_frames(m_ovf, font, 14, 562)[1][0]
    m_ovf.tick(80); h_after = hub_frames(m_ovf, font, 14, 562)[1][0]
    expect(h_before == 3 and h_after == 0, f'reel ramp at 240 ms with 80 ms tick lands on exact hub frame ({h_before} -> {h_after}, want 3 -> 0)')
    # 2. Screw close: 50 ms unlatch nudge (ox > 0) -> accelerating exit (ox < 0, opposite to enter) -> navigator_back at 240 ms
    m = machine(font=font, status=3, theme=COVER); add_cover(m, 'sunset')
    assert m.open() == 0; m.timers = []; settle(m); settled = m.landscape()
    calls = m.gesture((24, 25), (24, 25))
    expect('navigator_back' not in [c[0] for c in calls], 'screw tap starts eject before navigator_back')
    m.look(25); m._flush_lv()
    dip_img = m.landscape()
    expect(dip_img.tobytes() != settled.tobytes() and dip_img.getpixel((240, 318))[:3] == (17, 17, 17), 'first 50 ms: mechanical 4 px unlatch nudge')
    m.look(120); m._flush_lv()
    mid_out = m.landscape()
    expect(mid_out.tobytes() != settled.tobytes() and mid_out.getpixel((240, 20))[:3] == (17, 17, 17) and 'navigator_back' not in [c[0] for c in m.calls], 'mid-eject: cassette sliding out (opposite to enter), not closed yet')
    m.cmds = []; m.gesture((240, 160), (240, 160), dt=15)
    expect(not m.cmds, 'touch ignored while ejecting to close')
    calls = m.eject()
    expect('navigator_back' in [c[0] for c in calls], 'navigator_back called once eject completes')
    # 3. Interactive finger-following drag down: follows finger downward (landscape top exposed), springs back if short, commits downward if past threshold
    m = machine(font=font, status=3, theme=COVER); add_cover(m, 'sunset')
    assert m.open() == 0; m.timers = []; settle(m); settled = m.landscape()
    hold(m, (240, 60), (240, 110))
    expect(m.landscape().getpixel((240, 10))[:3] == (17, 17, 17) and m.landscape().getpixel((240, 290))[:3] != (17, 17, 17),
           'dragging down moves cassette downward (exposes top edge, not bottom)')
    lift(m, (240, 110)); m.tick(O['TP_DECK_BACK_MS'] + 20)
    expect(m.landscape().tobytes() == settled.tobytes() and 'navigator_back' not in [c[0] for c in m.calls],
           'short drag down springs back cleanly without closing')
    calls = m.gesture((240, 60), (240, 200)) + m.eject()
    expect('navigator_back' in [c[0] for c in calls], 'drag down past threshold commits downward slide-out and closes')
    # P2 regression: release coordinates decide swipe skip & drag dismiss (not stale last MOVE)
    m = machine(font=font, status=3, theme=COVER); add_cover(m, 'sunset')
    assert m.open() == 0; m.timers = []; settle(m)
    hold(m, (300, 160), (140, 160)); m.cmds = []; lift(m, (300, 160))
    expect(not m.cmds, f'horizontal swipe returning to start on release does not skip ({m.cmds})')
    m.tick(400)
    hold(m, (300, 160), (200, 160)); lift(m, (210, 310))
    expect(not m.cmds, 'a drag released mostly downward after moving horizontally does not skip')
    m.tick(400)
    hold(m, (240, 60), (240, 180)); m.calls = []; lift(m, (240, 60)); m.tick(O['TP_DECK_BACK_MS'] + 20)
    expect('navigator_back' not in [c[0] for c in m.calls], 'vertical drag returning to start on release springs back instead of closing')
    hold(m, (240, 60), (240, 95)); lift(m, (240, 200)); calls = m.eject()
    expect('navigator_back' in [c[0] for c in calls], 'vertical drag crossing threshold on release commits dismiss')
    # P2 regression: fast horizontal swipe whose MOVE stays inside TP_TAP_PX still skips on UP (respecting edge & radio guards)
    m = machine(font=font, status=3, theme=COVER); add_cover(m, 'sunset')
    assert m.open() == 0; m.timers = []; settle(m)
    m.cmds = []; m.ptr('down', *px((10, 160)), m.mock_ms + 20); m.ptr('move', *px((15, 160)), m.mock_ms + 30); m.ptr('up', *px((160, 160)), m.mock_ms + 40)
    expect(not m.cmds, f'fast swipe starting in left pull-edge does not skip ({m.cmds})')
    m.cmds = []; m.ptr('down', *px((300, 160)), m.mock_ms + 60); m.ptr('move', *px((295, 160)), m.mock_ms + 70); m.ptr('up', *px((200, 160)), m.mock_ms + 80)
    expect([c[0] for c in m.cmds] == ['next'], f'fast horizontal swipe commits skip on release even without locking SW_DRAG during move ({m.cmds})')
    # 4. Pre-staged album swap crossfade: old cassette blends smoothly into new cassette without sliding, same-album skips no fade
    m = machine(font=font, status=3, theme=COVER); add_cover(m, 'sunset'); add_cover(m, (224, 218, 202), 'M83', 'Junk')
    assert m.open() == 0; m.timers = []; settle(m)
    m.playing(title='Track 2', artist='Miles Davis', album='Kind of Blue', path='/mnt/mmc/m/t2.flac')
    m.tick(70); m.tick(600); m.paint()
    n_same, _ = diff(m.landscape(), ref_frame(m, font, theme='chrome', playing=False, title='Track 2', cover='sunset'))
    expect(n_same == 0, 'same album next track updates in place without crossfading')
    before_swap = m.landscape()
    m.playing(title='Go', artist='M83', album='Junk', path='/mnt/mmc/m/go.flac')
    m.tick(70); m.tick(600)
    m.look(1); m.look(1)  # Look 2 stages new cassette & arms DK_SWAP; next tick starts crossfade clock
    m.look(O['TP_DECK_SWAP_MS'] // 2); m._flush_lv()
    mid_fade = m.landscape()
    m.look(O['TP_DECK_SWAP_MS'] // 2 + 10); m._flush_lv(); m.paint()
    after_swap = m.landscape()
    n_swap, first_s = diff(after_swap, ref_frame(m, font, theme='chrome', playing=False, title='Go', artist='M83', album='Junk', cover=(224, 218, 202)))
    expect(mid_fade.tobytes() != before_swap.tobytes() and mid_fade.tobytes() != after_swap.tobytes() and n_swap == 0,
           f'different cover crossfades smoothly into new cassette ({n_swap} {first_s})')
    # A cover changes between DOWN and MOVE. The touch owns the deck, so update the frame in place.
    frame = m.word(PSYMS['tp'])
    m.playing(); m.tick(70)
    m.ptr('down', *px((240, 60)), m.mock_ms + 20)
    m.tick(600)
    m.ptr('move', *px((240, 110)), m.mock_ms + 10)
    lift(m, (240, 110)); m.tick(O['TP_DECK_BACK_MS'] + 20); m.swap_settle()
    n, first = diff(m.landscape(), ref_frame(m, font, theme='chrome', playing=False, cover='sunset'))
    expect(n == 0 and m.word(PSYMS['tp']) == frame, f'cover change under the finger updates in place ({n} {first})')
    m.playing(title='Next', artist='M83', album='Junk', path='/mnt/mmc/m/next.flac')
    m.tick(70); m.tick(600); m.swap_settle()
    n, first = diff(m.landscape(), ref_frame(m, font, theme='chrome', playing=False, title='Next', artist='M83', album='Junk', cover=(224, 218, 202)))
    expect(n == 0 and m.word(PSYMS['tp']) != frame, f'another crossfade works after the drag ({n} {first})')
    # If the extra frame cannot be allocated, the new title must still be visible after a swipe.
    m.calloc_fail_size = W * H * 4
    m.gesture((300, 160), (200, 160)); m.playing(); m.info = dict(REC)
    for _ in range(50): m.look(20)
    m._flush_lv()
    title = STYLE_FIELDS['title']['rect']
    want = ref_frame(m, font, theme='chrome', playing=False, cover='sunset')
    expect(m.landscape().crop(title).tobytes() == want.crop(title).tobytes(), 'no spare frame: a swipe shows the title in place')
    # a swipe that brings another cover or another tape: the old text has left when the new cassette is drawn, and the new one still carries its texts
    for tid, mode, fields in ((COVER, 'cover', STYLE_FIELDS), (O['TP_THEME_AUTO'], None, tape_art.TEXT)):
        for end in ((200, 160), (400, 160)):
            m = machine(font=font, pos=14, length=562, theme=tid); m.info = dict(REC); add_cover(m, 'sunset'); add_cover(m, 'blue', NEXT['artist'], NEXT['album'])
            m.open(); m.timers = []; settle(m); m.tick(70)
            hold(m, (300, 160), end); lift(m, end); to_next(m)
            if not mode: m.info = dict(TAPES[2][1], pos=0, len=337000)
            for _ in range(150): m.look(10)
            m._flush_lv(); m.paint(); got = m.landscape()
            ref = ref_frame(m, font, pos=0, length=337, theme='chrome' if mode else 'metal', cover='blue' if mode else None, **NEXT)
            bad = [n for n in ('title', 'artist', 'album') if got.crop(fields[n]['rect']).tobytes() != ref.crop(fields[n]['rect']).tobytes()]
            expect(not bad, f'{mode or "auto tape"}, swiped to {end}: the new cassette has its title, artist and album ({bad})')
    # 5. Screen dark during eject-close snaps and closes cleanly
    m.gesture((24, 25), (24, 25))
    m.calls = []; m.screen(False); m.tick(10)
    expect('navigator_back' in [c[0] for c in m.calls], 'screen dark mid-eject-close snaps and calls navigator_back')


SECTIONS = [number_tests, symmetry_tests, asset_tests, theme_tests, wash_tests, deck_tests, setting_tests, draw_tests, quality_tests, change_tests, reel_tests, hub_tests, mark_tests, status_tests, live_tests, touch_tests, swipe_tests, idle_touch_tests, life_tests, paint_tests]
