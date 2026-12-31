"""Now Playing: the playing_page_init LVGL redirect hook, shared playback/cover/metadata/spoken-audio
helpers, and Now Playing settings (patch/nowplaying.c, docs/modules/lvgl-player.md)."""
import os, random, struct
from harness import *   # noqa: F401,F403  (test/patch.py initialises the harness before loading a module)
import mod_nowplaying as mn

INIT = pod.PLAYING_INIT                   # playing_page_init
COVER_SRC = pod.DATA['COVER_SRC'][0]
PARSED = pod.DATA['COVER_PARSED'][0]
PLAYSPEED = pod.DATA['PLAYSPEED_MODE'][0]
WIN = 0x24000000
KILL = '/mnt/mmc/m1plus-off'
EVT_WINDOW_OPEN = O['EVT_WINDOW_OPEN']
RET_OK = O['RET_OK']


class NowMachine(Machine):
    """Machine plus what patch/nowplaying.c calls: stock playing_page_init trampoline, LVGL Now Playing
    openers, radio state, stdio file reads, cover/Subsonic/audiobook/podcast helpers."""
    FIRE_WIN = WIN

    def __init__(self, armed=True):
        super().__init__()
        self.handlers[INIT + 12] = 'stock_playing_resume'
        self.handlers[PSYMS['lvplay_open_page']] = 'lvplay_open_page'
        self.handlers[PSYMS['lvplay_open_radio']] = 'lvplay_open_radio'
        self.handlers[PSYMS['rd_running']] = 'rd_running'
        self.handlers[PSYMS['sba_now_cover']] = 'sba_now_cover'
        self.handlers[PSYMS['bk_art_cover']] = 'bk_art_cover'
        for n in ('pc_speed_set', 'pc_speed_apply', 'pod_toast'):
            self.handlers[PSYMS[n]] = n
        self.stock_ret = 0
        self.stock_ctx_seen = None
        self.lvplay_ret = 0
        self.lvradio_ret = 0
        self.radio_on = 0
        self.play_type = 0xf001
        self.pt = (30, 200, 1)    # get_playtimeandlength: pos, len, return value
        self.blobs = {}           # path -> bytes (fopen / fread / fseek / ftell / fclose)
        self.pos = {}
        self.fh = None
        self.sbcov = {}           # server track REC_ID -> cached cover path (or None)
        self.bkcov = {}           # audiobook part path -> book cover path
        self.speed_ok, self.speed_saved = 1, 0
        self.status = 0           # mclGetPlayStatus
        if armed:
            self.call(PSYMS['home_boot'], a0=WIN, count=2000000)
            self.calls = []
            self.timers = []

    _NP_HOOKS = frozenset((
        'stock_playing_resume', 'lvplay_open_page', 'lvplay_open_radio', 'rd_running',
        'mclGetPlayType', 'start_player', 'sba_now_cover', 'bk_art_cover',
        'mclGetPlayStatus', 'pc_speed_set', 'pc_speed_apply', 'pod_toast',
        'save_stop_player', 'save_start_player', 'seek_time', 'get_playtimeandlength',
        'fopen', 'fread', 'fseek', 'ftell', 'fclose',
    ))

    def _hook(self, u, address, size, _):
        name = self.handlers.get(address, '')
        if name not in self._NP_HOOKS:
            return super()._hook(u, address, size, _)
        a0 = u.reg_read(UC_MIPS_REG_A0)
        a1 = u.reg_read(UC_MIPS_REG_A1)
        a2 = u.reg_read(UC_MIPS_REG_A2)
        a3 = u.reg_read(UC_MIPS_REG_A3)
        ret = None
        if name == 'stock_playing_resume':
            self.calls.append(('stock_playing_init', a0, a1))
            if a1 >= 0x10000 and not (a1 & 3):
                self.stock_ctx_seen = struct.unpack('<Iiii', bytes(self.u.mem_read(a1, 16)))
            else:
                self.stock_ctx_seen = None
            ret = self.stock_ret
        elif name == 'lvplay_open_page':
            self.calls.append(('lvplay_open_page', a0))
            ret = self.lvplay_ret
        elif name == 'lvplay_open_radio':
            self.calls.append(('lvplay_open_radio',))
            ret = self.lvradio_ret
        elif name == 'rd_running':
            ret = self.radio_on
        elif name == 'mclGetPlayType':
            self.calls.append(('mclGetPlayType',))
            ret = self.play_type
        elif name == 'start_player':
            self.calls.append(('start_player', a0, a1, a2, a3))
            ret = 0
        elif name == 'sba_now_cover':
            rid = self.word(a0 + O['REC_ID']) if a0 else 0
            rid = rid - (1 << 32) if rid >= 1 << 31 else rid
            self.calls.append(('sba_now_cover', rid))
            p = self.sbcov.get(rid)
            ret = self.cstr(p) if p else 0
        elif name == 'bk_art_cover':
            p = self.read_cstr(a0)
            self.calls.append(('bk_art_cover', p))
            f = self.bkcov.get(p)
            if f:
                self.u.mem_write(a1, ('file://' + f).encode() + b'\0')
            ret = a1 if f else 0
        elif name == 'mclGetPlayStatus':
            ret = self.status
        elif name == 'pc_speed_set':
            self.calls.append(('pc_speed_set', a0 != 0, a1))
            ret = self.speed_ok
            if ret:
                self.speed_saved = a1
        elif name == 'pc_speed_apply':
            self.calls.append(('pc_speed_apply', a0 != 0))
            self.setword(PLAYSPEED, self.speed_saved)
            ret = 0
        elif name == 'pod_toast':
            self.calls.append(('pod_toast', self.read_cstr(a0)))
            ret = 0
        elif name in ('save_stop_player', 'save_start_player'):
            self.calls.append((name, a0) if name == 'save_start_player' else (name,))
            ret = 0
        elif name == 'seek_time':
            self.calls.append(('seek_time', a0 - (1 << 32) if a0 >= 1 << 31 else a0))
            self.pt = (a0, self.pt[1], self.pt[2])
            ret = 1
        elif name == 'get_playtimeandlength':
            pos, ln, r = self.pt
            self.setword(a0, pos)
            self.setword(a1, ln)
            self.calls.append(('get_playtimeandlength',))
            ret = r
        elif name == 'fopen' and self.read_cstr(a0) in self.blobs:
            path = self.read_cstr(a0)
            h = self.alloc(4)
            self.pos[h] = 0
            self.fh = (h, path)
            self.calls.append(('fopen', path, self.read_cstr(a1)))
            ret = h
        elif name == 'fread' and a3 in self.pos:
            data = self.blobs[self.fh[1]]
            n = min(a1 * a2, len(data) - self.pos[a3])
            if n:
                self.u.mem_write(a0, data[self.pos[a3]:self.pos[a3] + n])
            self.pos[a3] += n
            ret = n // a1
            self.calls.append(('fread', n))
        elif name == 'fseek' and a0 in self.pos:
            self.calls.append(('fseek',))
            ret = 0
        elif name == 'ftell' and a0 in self.pos:
            ret = len(self.blobs[self.fh[1]])
        elif name == 'fclose' and a0 in self.pos:
            ret = 0
        if ret is not None:
            self._icount += 1
            u.reg_write(UC_MIPS_REG_V0, ret & 0xffffffff)
            u.reg_write(UC_MIPS_REG_PC, u.reg_read(UC_MIPS_REG_RA))
            return
        return super()._hook(u, address, size, _)

    def src(self, v):
        self.setword(COVER_SRC, v)

    def parse(self, path):
        raw = path.encode()[:0x3ff]
        self.u.mem_write(PARSED, raw + bytes(0x400 - len(raw)))

    def play_ctx(self, dq=0x22000000, idx=3, cls=0xf001, mode=2):
        p = self.alloc(16)
        self.u.mem_write(p, struct.pack('<Iiii', dq, idx, cls, mode))
        return p

    def init(self, win=WIN, ctx=0, count=2000000):
        self.calls = []
        self.stock_ctx_seen = None
        return self.call(INIT, a0=win, a1=ctx, count=count)


def hook_and_redirect_tests(ctx):
    """Hook installation, trampoline $gp restoration, and m1plus_playing_init stock-to-LVGL redirect."""
    expect = ctx.expect
    stock = stock_demo_bytes()
    built = built_demo_bytes()
    word = lambda b, a: struct.unpack_from('<I', b, pod.fileoff(b, a))[0]

    # -- hook installation & trampoline
    hook = MANIFEST['hook_playing']
    expect(hook['addr'] == INIT == 0x53ede4 and hook['target'] == PSYMS['m1plus_playing_init'],
           'the manifest records the Now Playing hook and its target')
    expect(pod.PLAYING_INIT_PROLOGUE == (0x3c1c004d, 0x279c976c, 0x0399e021)
           and tuple(word(stock, INIT + 4 * i) for i in range(3)) == pod.PLAYING_INIT_PROLOGUE,
           'stock has the three PIC prologue words the hook pins (playing_page_init)')
    expect((word(built, INIT), word(built, INIT + 4), word(built, INIT + 8))
           == (pod.j(PSYMS['m1plus_playing_init']), 0, pod.PLAYING_INIT_PROLOGUE[2]),
           'the built demo has `j m1plus_playing_init; nop` over the first two prologue words')
    expect(0x4d0000 - 0x6894 + INIT == pod.GP, 'the prologue computes $gp = 0xa08550')
    tramp = struct.unpack_from('<4I', open(os.path.join(BUILD, 'patch.bin'), 'rb').read(),
                               PSYMS['stock_playing_init_trampoline'] - pod.BASE)
    expect(tramp == (0x3c1c0000 | pod.GP >> 16, 0x379c0000 | pod.GP & 0xffff, pod.j(INIT + 12), 0),
           'the trampoline restores $gp and resumes at the 4th instruction')
    expect((COVER_SRC, O['COVER_SRC_BUSY'], O['COVER_SRC_EMBEDDED'], O['COVER_SRC_FOLDER'], O['COVER_SRC_CACHE'],
            O['QP_STREAM_A'], O['QP_STREAM_B'], EVT_WINDOW_OPEN) == (0x981164, 1, 2, 3, 5, 2, 3, 0x12b),
           'cover source constants, AirPlay/DLNA stream types and EVT_WINDOW_OPEN match stock')

    # -- local playback (cls != 0xff and not AirPlay/DLNA/HiFi/Tidal): start_player -> lvplay_open_page(1) -> deferred close
    for cls in (0xf001, 0xf003, 0, 1):
        m = NowMachine()
        m.home_opened = 0
        pc = m.play_ctx(dq=0x22001000, idx=4, cls=cls, mode=1)
        ret = m.init(ctx=pc)
        expect(ret == RET_OK
               and ('start_player', 0x22001000, 4, cls, 1) in m.calls
               and ('lvplay_open_page', 1) in m.calls
               and m.calls.index(('start_player', 0x22001000, 4, cls, 1)) < m.calls.index(('lvplay_open_page', 1))
               and not any(c[0] == 'stock_playing_init' for c in m.calls)
               and not any(c[0] == 'window_close' for c in m.calls),
               f'local cls={cls:#x}: runs start_player then lvplay_open_page(1), returns RET_OK, skips stock ({m.calls})')
        expect((WIN, EVT_WINDOW_OPEN) in m.bound and m.bound[(WIN, EVT_WINDOW_OPEN)][1] == WIN,
               f'local cls={cls:#x}: registers EVT_WINDOW_OPEN close callback on playing_page')
        fn, arg = m.bound[(WIN, EVT_WINDOW_OPEN)]
        m.calls = []
        r2 = m.call(fn, a0=arg, a1=0)
        expect(r2 == RET_OK and ('window_close', WIN) in m.calls,
               f'local cls={cls:#x}: EVT_WINDOW_OPEN closes playing_page ({m.calls})')

    # window already opened: closes immediately without binding EVT_WINDOW_OPEN
    m = NowMachine()
    m.home_opened = 1
    pc = m.play_ctx(cls=0xf001)
    ret = m.init(ctx=pc)
    expect(ret == RET_OK and ('window_close', WIN) in m.calls and (WIN, EVT_WINDOW_OPEN) not in m.bound
           and not any(c[0] == 'stock_playing_init' for c in m.calls),
           f'already-opened window closes immediately without EVT_WINDOW_OPEN ({m.calls})')

    # widget_on failure: falls back to immediate window_close
    m = NowMachine()
    m.home_opened = 0
    m.widget_on_fail = frozenset({EVT_WINDOW_OPEN})
    pc = m.play_ctx(cls=0xf001)
    ret = m.init(ctx=pc)
    expect(ret == RET_OK and ('window_close', WIN) in m.calls and not any(c[0] == 'stock_playing_init' for c in m.calls),
           f'refused EVT_WINDOW_OPEN bind falls back to immediate window_close ({m.calls})')

    # local playback when lvplay_open_page(1) fails (-1): fallback to stock trampoline with cls == 0xff (no double start_player)
    m = NowMachine()
    m.lvplay_ret = -1
    m.stock_ret = 0x10
    gp = []
    m.u.hook_add(UC_HOOK_CODE, lambda u, a, s, _: gp.append(u.reg_read(UC_MIPS_REG_GP)), begin=INIT + 12, end=INIT + 12)
    pc = m.play_ctx(dq=0x22002000, idx=7, cls=0xf003, mode=3)
    ret = m.init(ctx=pc)
    expect(ret == 0x10 and gp == [pod.GP]
           and ('start_player', 0x22002000, 7, 0xf003, 3) in m.calls
           and ('lvplay_open_page', 1) in m.calls
           and any(c[0] == 'stock_playing_init' and c[1] == WIN and c[2] != pc for c in m.calls)
           and m.stock_ctx_seen == (0, 0, 0xff, 3)
           and not any(c[0] == 'window_close' for c in m.calls)
           and (WIN, EVT_WINDOW_OPEN) not in m.bound,
           f'lvplay_open_page(1) failure falls back to stock with done.cls=0xff and preserves mode/gp ({m.stock_ctx_seen}, {m.calls})')

    # -- cls == 0xff: re-opening Now Playing (music active, radio active, nothing playing, AirPlay/DLNA)
    m = NowMachine()
    m.home_opened = 0
    m.play([m.record(path='/mnt/mmc/a/1.flac', title='T')], 0)
    pc = m.play_ctx(dq=0, idx=0, cls=0xff, mode=0)
    ret = m.init(ctx=pc)
    expect(ret == RET_OK and ('lvplay_open_page', 0) in m.calls
           and not any(c[0] in ('start_player', 'lvplay_open_radio', 'stock_playing_init') for c in m.calls)
           and (WIN, EVT_WINDOW_OPEN) in m.bound,
           f'cls=0xff with active music calls lvplay_open_page(0) and schedules close ({m.calls})')
    fn, arg = m.bound[(WIN, EVT_WINDOW_OPEN)]
    m.calls = []
    m.call(fn, a0=arg, a1=0)
    expect(('window_close', WIN) in m.calls, 'cls=0xff music: EVT_WINDOW_OPEN closes playing_page')

    # cls == 0xff with music active, lvplay_open_page(0) fails -> stock trampoline with original ctx
    m = NowMachine()
    m.lvplay_ret = -1
    m.stock_ret = 0x22
    m.play([m.record(path='/mnt/mmc/a/1.flac')], 0)
    pc = m.play_ctx(dq=0, idx=0, cls=0xff, mode=0)
    ret = m.init(ctx=pc)
    expect(ret == 0x22 and ('lvplay_open_page', 0) in m.calls
           and ('stock_playing_init', WIN, pc) in m.calls
           and not any(c[0] == 'window_close' for c in m.calls),
           f'cls=0xff music open failure falls back to stock trampoline ({m.calls})')

    # cls == 0xff with radio running -> lvplay_open_radio() (even if play queue empty or non-empty)
    for has_music in (False, True):
        m = NowMachine()
        m.home_opened = 0
        m.radio_on = 1
        if has_music:
            m.play([m.record(path='/mnt/mmc/a/1.flac')], 0)
        pc = m.play_ctx(dq=0, idx=0, cls=0xff, mode=0)
        ret = m.init(ctx=pc)
        expect(ret == RET_OK and ('lvplay_open_radio',) in m.calls
               and not any(c[0] in ('lvplay_open_page', 'start_player', 'stock_playing_init') for c in m.calls)
               and (WIN, EVT_WINDOW_OPEN) in m.bound,
               f'cls=0xff with radio running (has_music={has_music}) calls lvplay_open_radio and schedules close ({m.calls})')
        fn, arg = m.bound[(WIN, EVT_WINDOW_OPEN)]
        m.calls = []
        m.call(fn, a0=arg, a1=0)
        expect(('window_close', WIN) in m.calls, 'cls=0xff radio: EVT_WINDOW_OPEN closes playing_page')

    # cls == 0xff with radio running, lvplay_open_radio fails -> stock trampoline
    m = NowMachine()
    m.radio_on = 1
    m.lvradio_ret = -1
    pc = m.play_ctx(dq=0, idx=0, cls=0xff, mode=0)
    ret = m.init(ctx=pc)
    expect(ret == 0 and ('lvplay_open_radio',) in m.calls and ('stock_playing_init', WIN, pc) in m.calls,
           f'cls=0xff radio open failure falls back to stock trampoline ({m.calls})')

    # cls == 0xff with nothing playing and radio off -> stock trampoline, no lvplay calls
    m = NowMachine()
    pc = m.play_ctx(dq=0, idx=0, cls=0xff, mode=0)
    ret = m.init(ctx=pc)
    expect(ret == 0 and ('stock_playing_init', WIN, pc) in m.calls
           and not any(c[0] in ('lvplay_open_page', 'lvplay_open_radio', 'start_player') for c in m.calls),
           f'cls=0xff with nothing playing goes straight to stock ({m.calls})')

    # cls == 0xff when mclGetPlayType is AirPlay (2), DLNA (3), HiFi (0xf0) or Tidal (0xf1) -> stock trampoline
    for pt, label in ((O['QP_STREAM_A'], 'AirPlay'), (O['QP_STREAM_B'], 'DLNA'),
                      (O['QP_STREAM_C'], 'HiFi'), (O['QP_STREAM_D'], 'Tidal')):
        m = NowMachine()
        m.play_type = pt
        m.play([m.record(path='/mnt/mmc/a/1.flac')], 0)
        pc = m.play_ctx(dq=0, idx=0, cls=0xff, mode=0)
        ret = m.init(ctx=pc)
        expect(ret == 0 and ('stock_playing_init', WIN, pc) in m.calls
               and not any(c[0] in ('lvplay_open_page', 'lvplay_open_radio', 'start_player') for c in m.calls),
               f'cls=0xff under {label} (play_type={pt}) passes straight through to stock ({m.calls})')

    # -- AirPlay, DLNA, HiFi, Tidal, kill switch, NULL/invalid ctx, NULL win: pure pass-through to stock trampoline
    for cls, label in ((O['QP_STREAM_A'], 'AirPlay'), (O['QP_STREAM_B'], 'DLNA'),
                       (O['QP_STREAM_C'], 'HiFi'), (O['QP_STREAM_D'], 'Tidal')):
        m = NowMachine()
        m.stock_ret = 0x33
        gp = []
        m.u.hook_add(UC_HOOK_CODE, lambda u, a, s, _: gp.append(u.reg_read(UC_MIPS_REG_GP)), begin=INIT + 12, end=INIT + 12)
        pc = m.play_ctx(dq=0x22003000, idx=0, cls=cls, mode=0)
        ret = m.init(ctx=pc)
        non_access = [c for c in m.calls if c[0] != 'access']
        expect(ret == 0x33 and gp == [pod.GP] and non_access == [('stock_playing_init', WIN, pc)],
               f'{label} (cls={cls}) passes straight through to stock_playing_init_trampoline ({m.calls})')

    for what, armed, setup in (
        ('boot guard unready H_NEW (Memory Playback / Car Mode during home_page_init, local)', False, lambda m: m.play_ctx(cls=0xf001)),
        ('boot guard unready H_NEW (cls=0xff music)', False, lambda m: (m.play([m.record(path='/mnt/mmc/a/1.flac')], 0), m.play_ctx(cls=0xff))[1]),
        ('boot guard tripped H_OFF (BAD_NOTE / earlier crash)', False, lambda m: (m.present.add('/mnt/data/m1plus-bad'), m.call(PSYMS['home_boot'], a0=WIN, count=2000000), m.play_ctx(cls=0xf001))[2]),
        ('kill switch (local cls)', True, lambda m: (m.present.add(KILL), m.play_ctx(cls=0xf001))[1]),
        ('kill switch (cls=0xff music)', True, lambda m: (m.present.add(KILL), m.play([m.record(path='/mnt/mmc/a/1.flac')], 0), m.play_ctx(cls=0xff))[2]),
        ('kill switch (cls=0xff radio)', True, lambda m: (m.present.add(KILL), setattr(m, 'radio_on', 1), m.play_ctx(cls=0xff))[2]),
        ('ctx == NULL', True, lambda m: 0),
        ('small integer ctx (< 0x10000)', True, lambda m: 0x55),
        ('unaligned ctx (ctx & 3)', True, lambda m: 0x10002),
    ):
        m = NowMachine(armed=armed)
        m.stock_ret = 0x44
        gp = []
        m.u.hook_add(UC_HOOK_CODE, lambda u, a, s, _: gp.append(u.reg_read(UC_MIPS_REG_GP)), begin=INIT + 12, end=INIT + 12)
        cptr = setup(m)
        ret = m.init(ctx=cptr)
        expect(ret == 0x44 and gp == [pod.GP]
               and ('stock_playing_init', WIN, cptr) in m.calls
               and not any(c[0] in ('start_player', 'lvplay_open_page', 'lvplay_open_radio', 'window_close') for c in m.calls),
               f'{what}: passes straight through to stock with $gp restored ({m.calls})')

    m = NowMachine()
    pc = m.play_ctx(cls=0xf001)
    ret = m.init(win=0, ctx=pc)
    expect(ret == 0 and m.calls == [('stock_playing_init', 0, pc)],
           f'win == NULL passes straight through to stock ({m.calls})')

    # -- stock fallback layouts restored: playing_page.bin, styles/playing_page.bin, playmore_dialog.bin match stock byte-for-byte
    stock_root = paths.find_stock(paths.ZIP)
    for rel in ('ui/playing_page.bin', 'styles/playing_page.bin', 'ui/dialog/playmore_dialog.bin'):
        s_bytes = open(os.path.join(stock_root, 'rootfs/release/assets/default/raw', rel), 'rb').read()
        b_bytes = open(os.path.join(WORK, 'rootfs/release/assets/default/raw', rel), 'rb').read()
        expect(b_bytes == s_bytes, f'{rel} matches stock byte-for-byte for AirPlay/DLNA/kill-switch/fallback ({len(b_bytes)} vs {len(s_bytes)})')


def tone_and_hash_tests(ctx):
    """m1_tone, m1_bar_color (over m1_shade), np_hash, and np_file_key."""
    expect = ctx.expect
    mm = NowMachine()

    # -- m1_tone
    def c_tone(r, g, b):
        v = mm.call(PSYMS['m1_tone'], r, g, count=100000, a2=b)
        return v >> 24, (v & 255, v >> 8 & 255, v >> 16 & 255)

    rng = random.Random(7)
    grid = [(r, g, b) for r in range(0, 256, 51) for g in range(0, 256, 51) for b in range(0, 256, 51)]
    grid += [(rng.randrange(256), rng.randrange(256), rng.randrange(256)) for _ in range(150)]
    grid += [(1, 0, 0), (0, 0, 1), (255, 254, 255)]
    bad = [(c, c_tone(*c)[1], mn.tone(*c)) for c in grid if c_tone(*c) != (255, mn.tone(*c))]
    expect(not bad, f'm1_tone equals tools/mod_nowplaying.py tone on {len(grid)} colours ({bad[:2]})')
    expect(c_tone(0, 0, 0) == (255, mn.NP_NEUTRAL) and mn.tone(0, 0, 0) == mn.NP_NEUTRAL, 'black is the neutral tone')
    expect(all(mn.NP_V_MIN <= max(mn.tone(*c)) <= mn.NP_V_MAX for c in grid if any(c)),
           'the brightest channel of a tone stays between NP_V_MIN and NP_V_MAX')
    expect(all(len(set(mn.tone(v, v, v))) == 1 for v in range(0, 256, 5)), 'a grey stays grey')
    red = mn.tone(200, 60, 60)
    expect(red[0] > red[1] == red[2] and red[1] > 0, f'a red cover stays red ({red})')
    expect(mn.tone(250, 250, 250)[0] > mn.tone(120, 120, 120)[0] > mn.tone(10, 10, 10)[0], 'brighter covers give brighter tones')

    # -- m1_bar_color over m1_shade(color, 0, NP_ALPHA_TOP, NP_ALPHA_BOTTOM, NP_WIN_H)
    def bar_model(t):
        keep = 255 - mn.tint_alpha(0)
        r, g, b = (v * keep // 255 for v in t)
        while 2126 * r * r + 7152 * g * g + 722 * b * b > O['NP_BAR_LUM_MAX']:
            r, g, b = r * 15 >> 4, g * 15 >> 4, b * 15 >> 4
        return r, g, b

    def c_bar(t):
        col = t[0] | t[1] << 8 | t[2] << 16
        mm.setword(STACK + 16, O['NP_WIN_H'])
        shaded = mm.call(PSYMS['m1_shade'], col, 0, a2=O['NP_ALPHA_TOP'], a3=O['NP_ALPHA_BOTTOM'], count=100000)
        v = mm.call(PSYMS['m1_bar_color'], shaded, count=100000)
        return v >> 24, (v & 255, v >> 8 & 255, v >> 16 & 255)

    tones = sorted({mn.tone(*c) for c in grid} | {mn.NP_NEUTRAL, mn.tone(255, 255, 255)})
    expect(all(c_bar(t) == (255, bar_model(t)) for t in tones),
           f'm1_bar_color(m1_shade) equals the luminance-capped model on {len(tones)} tones')
    wc = min(contrast((255, 255, 255), c_bar(t)[1]) for t in tones)
    expect(wc >= 4.5, f'the bar\'s white glyphs keep 4.5:1 on every tone (worst {wc:.2f}:1)')
    anyrgb = [(rng.randrange(256), rng.randrange(256), rng.randrange(256)) for _ in range(150)] + [(255, 0, 0), (0, 255, 0), (0, 0, 255), (255, 255, 255)]
    expect(all(contrast((255, 255, 255), c_bar(c)[1]) >= 4.5 for c in anyrgb), 'the luminance cap holds for arbitrary colours')

    # -- np_hash & np_file_key
    h0 = mm.call(PSYMS['np_hash'], mm.cstr(''), count=100000)
    h1 = mm.call(PSYMS['np_hash'], mm.cstr('/mnt/mmc/a/1.flac'), count=100000)
    h2 = mm.call(PSYMS['np_hash'], mm.cstr('/mnt/mmc/a/2.flac'), count=100000)
    expect(h0 != 0 and h1 != 0 and h2 != 0 and len({h0, h1, h2}) == 3,
           f'np_hash is nonzero and distinguishes strings ({hex(h0)}, {hex(h1)}, {hex(h2)})')

    m = NowMachine()
    p = '/tmp/coverpic.jpg'
    m.blobs[p] = bytes(range(256)) * 4096   # 1 MiB: bounded by NP_HASH_MAX
    k1 = m.call(PSYMS['np_file_key'], a0=m.cstr(p), count=20000000)
    k1b = m.call(PSYMS['np_file_key'], a0=m.cstr(p), count=20000000)
    m.blobs[p] = b'other-bytes' * 40
    k2 = m.call(PSYMS['np_file_key'], a0=m.cstr(p), count=2000000)
    m.blobs['/tmp/empty'] = b''
    expect(k1 != 0 and k1 == k1b and k2 != 0 and k1 != k2,
           f'np_file_key hashes bounded data deterministically ({hex(k1)}, {hex(k2)})')
    expect(m.call(PSYMS['np_file_key'], a0=m.cstr('/tmp/empty'), count=100000) == 0
           and m.call(PSYMS['np_file_key'], a0=m.cstr('/tmp/missing'), count=100000) == 0,
           'np_file_key returns 0 for an empty or missing file')


def cover_and_metadata_tests(ctx):
    """np_book_cover, np_cover_file, np_cover_parsed, np_cover_sig, np_resampled."""
    expect = ctx.expect
    mm = NowMachine()
    BK = '/mnt/mmc/Audiobooks/Book One/01.mp3'
    BK2 = '/mnt/mmc/Audiobooks/Book Two/01.mp3'
    BKF = '/mnt/mmc/.m1plus/covers/book-168.jpg'
    BKF2 = '/mnt/mmc/.m1plus/covers/book2-168.jpg'
    SB = '/mnt/mmc/.m1plus/subsonic/covers/0123abcd-168.jpg'

    # -- np_book_cover & np_cover_file
    def cover_file(m):
        bp = m.alloc(4)
        m.setword(bp, 99)
        p = m.call(PSYMS['np_cover_file'], a0=bp, count=1000000)
        return (m.read_cstr(p) if p else None), m.word(bp)

    m = NowMachine()
    m.src(0)
    expect(m.call(PSYMS['np_book_cover'], count=500000) == 0, 'np_book_cover: nothing playing -> NULL')
    m.play([m.record(path='/mnt/mmc/Music/a.flac', rid=1)], 0)
    m.calls = []
    expect(m.call(PSYMS['np_book_cover'], count=500000) == 0 and not [c for c in m.calls if c[0] == 'bk_art_cover'],
           'np_book_cover: non-book track -> NULL without calling bk_art_cover')

    m.bkcov[BK] = BKF
    m.play([m.record(path=BK, rid=2)], 0)
    m.calls = []
    p1 = m.call(PSYMS['np_book_cover'], count=500000)
    expect(p1 != 0 and m.read_cstr(p1) == BKF and [c for c in m.calls if c[0] == 'bk_art_cover'] == [('bk_art_cover', BK)],
           'np_book_cover: audiobook part returns path without file:// prefix')
    m.calls = []
    p2 = m.call(PSYMS['np_book_cover'], count=500000)
    expect(p2 == p1 and not [c for c in m.calls if c[0] == 'bk_art_cover'],
           'np_book_cover: cached for same track (no second bk_art_cover call)')

    # np_cover_file across COVER_SRC values, server cover precedence, busy invalidation
    m.src(0)
    expect(cover_file(m) == (BKF, 0), 'np_cover_file: COVER_SRC 0 on audiobook returns book cover, busy=0')
    m.src(O['COVER_SRC_EMBEDDED'])
    expect(cover_file(m) == ('/tmp/coverpic.jpg', 0), 'np_cover_file: COVER_SRC_EMBEDDED returns /tmp/coverpic.jpg')
    m.src(O['COVER_SRC_FOLDER'])
    expect(cover_file(m) == ('/tmp/externpic.jpg', 0), 'np_cover_file: COVER_SRC_FOLDER returns /tmp/externpic.jpg')
    m.src(O['COVER_SRC_CACHE'])
    expect(cover_file(m) == ('/tmp/externpic.jpg', 0), 'np_cover_file: COVER_SRC_CACHE returns /tmp/externpic.jpg')
    m.src(O['COVER_SRC_BUSY'])
    expect(cover_file(m) == (None, 1), 'np_cover_file: COVER_SRC_BUSY returns NULL and sets *busy=1')
    # busy reset npb.key, so updating bkcov is picked up once no longer busy
    m.bkcov[BK] = BKF2
    m.src(0)
    expect(cover_file(m) == (BKF2, 0), 'np_cover_file: busy transition invalidates cached book cover')

    # switching to another audiobook invalidates cache
    m.bkcov[BK2] = BKF
    m.play([m.record(path=BK2, rid=3)], 0)
    expect(cover_file(m) == (BKF, 0), 'np_cover_file: track change updates book cover')

    # server cover wins over local/embedded/busy
    m.sbcov[-5] = SB
    m.play([m.record(path='http://nd.example/stream', rid=-5)], 0)
    m.src(O['COVER_SRC_EMBEDDED'])
    expect(cover_file(m) == (SB, 0), 'np_cover_file: server cover wins over COVER_SRC_EMBEDDED')
    m.src(O['COVER_SRC_BUSY'])
    expect(cover_file(m) == (SB, 1), 'np_cover_file: server cover still returned even when COVER_SRC_BUSY')

    # -- np_cover_parsed
    m = NowMachine()
    m.parse('/mnt/mmc/a/1.flac')
    m.src(O['COVER_SRC_BUSY'])
    expect(m.call(PSYMS['np_cover_parsed'], a0=m.cstr('/mnt/mmc/a/1.flac'), count=200000) == 0,
           'np_cover_parsed: returns 0 while COVER_SRC_BUSY')
    m.src(O['COVER_SRC_EMBEDDED'])
    expect(m.call(PSYMS['np_cover_parsed'], a0=m.cstr('/mnt/mmc/a/1.flac'), count=200000) == 1,
           'np_cover_parsed: returns 1 when COVER_PARSED matches path')
    expect(m.call(PSYMS['np_cover_parsed'], a0=m.cstr('/mnt/mmc/a/2.flac'), count=200000) == 0,
           'np_cover_parsed: returns 0 when COVER_PARSED differs')
    expect(m.call(PSYMS['np_cover_parsed'], a0=m.cstr('http://example/stream'), count=200000) == 1,
           'np_cover_parsed: non-slash path (URL) returns 1 when not busy')

    # -- np_cover_sig
    m = NowMachine()
    p = '/tmp/coverpic.jpg'
    expect(m.call(PSYMS['np_cover_sig'], a0=m.cstr(p), a1=2, count=500000) == 0,
           'np_cover_sig: missing file -> 0')
    m.blobs[p] = b''
    expect(m.call(PSYMS['np_cover_sig'], a0=m.cstr(p), a1=2, count=500000) == 0,
           'np_cover_sig: empty file -> 0')
    m.blobs[p] = b'x' * 100
    s_no_track = m.call(PSYMS['np_cover_sig'], a0=m.cstr(p), a1=2, count=500000)
    m.play([m.record(path='/mnt/mmc/a/1.flac', rid=1)], 0)
    s1 = m.call(PSYMS['np_cover_sig'], a0=m.cstr(p), a1=2, count=500000)
    s_src = m.call(PSYMS['np_cover_sig'], a0=m.cstr(p), a1=3, count=500000)
    m.blobs[p] = b'x' * 200
    s_size = m.call(PSYMS['np_cover_sig'], a0=m.cstr(p), a1=2, count=500000)
    m.blobs[p] = b'x' * 100
    m.play([m.record(path='/mnt/mmc/a/2.flac', rid=2)], 0)
    s_track = m.call(PSYMS['np_cover_sig'], a0=m.cstr(p), a1=2, count=500000)
    expect(all(s != 0 for s in (s_no_track, s1, s_src, s_size, s_track))
           and len({s_no_track, s1, s_src, s_size, s_track}) == 5,
           'np_cover_sig: nonzero and changes with track path, file size and src')

    # -- np_resampled
    def resampled(v, out_hz):
        full, alt = mm.alloc(48), mm.alloc(24)
        mm.u.mem_write(full, bytes(48))
        mm.u.mem_write(alt, bytes(24))
        r = mm.call(PSYMS['np_resampled'], a0=mm.cstr(v), a1=out_hz, a2=full, a3=alt, count=500000)
        return r, mm.read_cstr(full).encode('latin-1').decode('utf-8'), mm.read_cstr(alt).encode('latin-1').decode('utf-8')

    expect(resampled('44.1 kHz', 0)[0] == 0 and resampled('', 96000)[0] == 0, 'np_resampled: zero rate or empty input -> 0')
    expect(resampled('44.1 kHz', 44100)[0] == 0 and resampled('48 kHz', 48000)[0] == 0,
           'np_resampled: matching output rate -> 0')
    for src_s, hz, want_full, want_alt in (
        ('44.1 kHz', 96000, '44.1 \u2192 96 kHz', '\u2192 96 kHz'),
        ('44.1 kHz', 176400, '44.1 \u2192 176.4 kHz', '\u2192 176.4 kHz'),
        ('44.1 kHz', 48000, '44.1 \u2192 48 kHz', '\u2192 48 kHz'),
        ('44.1 kHz', 22050, '44.1 \u2192 22.05 kHz', '\u2192 22.05 kHz'),
        ('44.1 kHz', 384000, '44.1 \u2192 384 kHz', '\u2192 384 kHz'),
        ('44.1 kHz', 8000, '44.1 \u2192 8 kHz', '\u2192 8 kHz'),
        ('11289.6 kHz', 352800, '11289.6 \u2192 352.8 kHz', '\u2192 352.8 kHz'),
    ):
        r, f, a = resampled(src_s, hz)
        expect((r, f, a) == (1, want_full, want_alt) and (f, a) == mn.resampled(src_s, hz),
               f'np_resampled({src_s!r}, {hz}) -> ({r}, {f!r}, {a!r})')


def spoken_and_settings_tests(ctx):
    """np_speed_set, np_speed_step, np_spoken_seek, and Now Playing settings (shrink, bar, pos)."""
    expect = ctx.expect
    EP = '/mnt/mmc/Podcasts/Show/e1.mp3'
    BK = '/mnt/mmc/Audiobooks/Book One/01.mp3'
    MUS = '/mnt/mmc/a/1.flac'

    # -- np_speed_set & np_speed_step
    def speed_machine(path, cur=0, status=2, save_status=None):
        m = NowMachine()
        m.setword(PLAYSPEED, cur)
        m.speed_saved = cur
        m.status = status
        m.save_status = status if save_status is None else save_status
        if path is not None:
            m.play([m.record(path=path, rid=3)], 0)
        return m

    def speed_calls(m):
        return [c for c in m.calls if c[0] != 'mclGetPlayPos']

    for what, path in (('episode', EP), ('audiobook', BK)):
        m = speed_machine(path, cur=3, status=2)
        m.calls = []
        r = m.call(PSYMS['np_speed_step'], count=1000000)
        expect(r == 1 and speed_calls(m) == [('pc_speed_set', True, 0), ('pc_speed_apply', True), ('save_stop_player',), ('save_start_player', 0)]
               and m.word(PLAYSPEED) == 0,
               f'{what}: np_speed_step at 2x wraps to 1x and restarts playing ({r}, {speed_calls(m)})')

    m = speed_machine(EP, cur=0, status=3, save_status=3)
    m.calls = []
    r = m.call(PSYMS['np_speed_set'], a0=1, count=1000000)
    expect(r == 1 and speed_calls(m) == [('pc_speed_set', True, 1), ('pc_speed_apply', True), ('save_stop_player',), ('save_start_player', 1)],
           f'paused episode: np_speed_set restarts paused ({r}, {speed_calls(m)})')

    m = speed_machine(EP, cur=1, status=1)
    m.calls = []
    r = m.call(PSYMS['np_speed_set'], a0=2, count=1000000)
    expect(r == 1 and speed_calls(m) == [('pc_speed_set', True, 2), ('pc_speed_apply', True)],
           f'stopped episode: saves and applies without restarting ({r}, {speed_calls(m)})')

    m = speed_machine(EP, cur=2, status=2)
    m.calls = []
    expect(m.call(PSYMS['np_speed_set'], a0=2, count=1000000) == 1 and not speed_calls(m),
           'np_speed_set with current mode is a no-op returning 1')

    m = speed_machine(EP, cur=1, status=2)
    m.speed_ok = 0
    m.calls = []
    r = m.call(PSYMS['np_speed_set'], a0=2, count=1000000)
    expect(r == 0 and speed_calls(m) == [('pc_speed_set', True, 2), ('pod_toast', 'Storage unavailable')] and m.word(PLAYSPEED) == 1,
           f'storage failure toasts and does not apply or restart ({r}, {speed_calls(m)})')

    m = speed_machine(EP, cur=7, status=1)
    m.calls = []
    r = m.call(PSYMS['np_speed_step'], count=1000000)
    expect(r == 1 and speed_calls(m)[0] == ('pc_speed_set', True, 1), 'out-of-range PLAYSPEED_MODE reads as 0 and steps to 1')

    for bad_mode in (-1, O['PC_SPEEDS']):
        m = speed_machine(EP, cur=0)
        m.calls = []
        expect(m.call(PSYMS['np_speed_set'], a0=bad_mode & 0xffffffff, count=500000) == 0 and not speed_calls(m),
               f'np_speed_set rejects out-of-range mode {bad_mode}')

    for what, path in (('music', MUS), ('nothing playing', None)):
        m = speed_machine(path, cur=0)
        m.calls = []
        expect(m.call(PSYMS['np_speed_set'], a0=1, count=500000) == 0
               and m.call(PSYMS['np_speed_step'], count=500000) == 0 and not speed_calls(m),
               f'{what}: np_speed_set / np_speed_step refuse and make no calls')

    # -- np_spoken_seek
    for pt, fwd, want_ret, want_seek, why in (
        ((100, 600, 1), 0, 1, [85], 'back 15 s from 100 -> 85'),
        ((10, 600, 1), 0, 1, [0], 'back clamps to 0'),
        ((0, 600, 1), 0, 1, [0], 'back at 0 seeks to 0'),
        ((100, 600, 1), 1, 1, [130], 'forward 30 s from 100 -> 130'),
        ((580, 600, 1), 1, 1, [595], 'forward near end stops 5 s before end'),
        ((596, 600, 1), 1, 1, [], 'forward inside final 5 s returns 1 without seeking'),
        ((100, 0, 1), 1, 0, [], 'zero length -> 0, no seek'),
        ((-1, 600, 1), 0, 0, [], 'negative pos -> 0, no seek'),
        ((100, 600, 0), 0, 0, [], 'get_playtimeandlength != 1 -> 0, no seek'),
    ):
        m = NowMachine()
        m.pt = pt
        m.calls = []
        r = m.call(PSYMS['np_spoken_seek'], a0=fwd, count=500000)
        seeks = [c[1] for c in m.calls if c[0] == 'seek_time']
        expect((r, seeks) == (want_ret, want_seek), f'np_spoken_seek({fwd}) at {pt}: {why} (got {(r, seeks)})')

    # -- settings: Cover Shrink, Status Bar, Center Info
    NPSHRINK = '/mnt/data/m1plus/nowplaying-shrink'
    NPBAR = '/mnt/data/m1plus/nowplaying-bar'
    NPPOS = '/mnt/data/m1plus/nowplaying-position'
    N, C = pod_pages.NPSET_PAGE, pod_pages.NPPOS_PAGE
    expect(('Cover Shrink', pod_pages.ACT_NPSHRINK) in [(r.label, r.action) for r in N.rows]
           and pod_pages.ACT_NPSHRINK in pod_pages.SWITCH_ACTIONS
           and 'nowplaying-shrink' in pod_pages.SETTING_FILES,
           'Settings > Now Playing has Cover Shrink switch, listed in SETTING_FILES')
    expect(('Status Bar', pod_pages.ACT_NPBAR) in [(r.label, r.action) for r in N.rows]
           and pod_pages.ACT_NPBAR in pod_pages.SWITCH_ACTIONS
           and 'nowplaying-bar' in pod_pages.SETTING_FILES,
           'Settings > Now Playing has Status Bar switch, listed in SETTING_FILES')
    expect(('Center Info', pod_pages.ACT_NPPOS, pod_pages.NPPOS_PAGE_INDEX) in [(r.label, r.action, r.arg) for r in N.rows]
           and pod_pages.ACT_NPPOS in pod_pages.VALUE_ACTIONS
           and pod_pages.VALUE_INIT[pod_pages.ACT_NPPOS] == 'Off'
           and [(r.label, r.action, r.arg) for r in C.rows] == [(v, pod_pages.ACT_NPPOSSET, k) for k, v in enumerate(pod_pages.NPPOS_VALUES)]
           and pod_pages.NPPOS_VALUES == ('Off', 'Track Position', 'Audio Quality')
           and pod_pages.ACT_NPPOSSET in pod_pages.CHECK_ACTIONS
           and 'nowplaying-position' in pod_pages.SETTING_FILES,
           'Settings > Now Playing has Center Info value row and picker, listed in SETTING_FILES')

    m = NowMachine()
    expect(m.call(PSYMS['np_shrink_setting']) == 1
           and m.call(PSYMS['np_shrink_toggle'], count=4000000) == 0 and m.fs[NPSHRINK] == b'0\n'
           and m.call(PSYMS['np_shrink_setting']) == 0
           and m.call(PSYMS['np_shrink_toggle'], count=4000000) == 1 and m.fs[NPSHRINK] == b'1\n',
           'np_shrink_setting / toggle: on by default, toggles 0 then 1 atomically')
    m.calls = []
    expect(m.call(PSYMS['np_shrink_setting']) == 1 and not any(c[0] == 'open' for c in m.calls),
           'np_shrink_setting serves steady reads from memory cache with zero open() calls')

    m = NowMachine()
    expect(m.call(PSYMS['np_bar_setting']) == 0
           and m.call(PSYMS['np_bar_toggle'], count=4000000) == 1 and m.fs[NPBAR] == b'1\n'
           and m.call(PSYMS['np_bar_setting']) == 1
           and m.call(PSYMS['np_bar_toggle'], count=4000000) == 0 and m.fs[NPBAR] == b'0\n',
           'np_bar_setting / toggle: off by default, toggles 1 then 0 atomically')
    m.calls = []
    expect(m.call(PSYMS['np_bar_setting']) == 0 and not any(c[0] == 'open' for c in m.calls),
           'np_bar_setting serves steady reads from memory cache with zero open() calls')

    m = NowMachine()
    got = [m.call(PSYMS['np_pos_setting'])]
    for v in (2, 1, 0):
        r = m.call(PSYMS['np_pos_set'], a0=v, count=4000000)
        m.calls = []
        got.append((r, m.fs[NPPOS], m.call(PSYMS['np_pos_setting'])))
        expect(not any(c[0] == 'open' for c in m.calls), f'np_pos_setting ({v}) reads cache without open()')
    m2 = NowMachine()
    m2.fs[NPPOS] = b'9\n'
    got.append(m2.call(PSYMS['np_pos_setting']))
    expect(got == [0, (2, b'2\n', 2), (1, b'1\n', 1), (0, b'0\n', 0), 0],
           f'np_pos_setting / set: Off by default, saves digit atomically, unknown reads as 0 ({got})')


SECTIONS = [hook_and_redirect_tests, tone_and_hash_tests, cover_and_metadata_tests, spoken_and_settings_tests]
