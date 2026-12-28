"""The parametric EQ (docs/modules/peq.md): the player's filter (patch/peq_player.c) run inside the patched hciplayer under Unicorn, its libc
routed to Python through hciplayer's own PLT slots, and compared with a Python model of the same RBJ cascade; the APO / AutoEQ parser and the
state record (patch/peq.c) in demo's payload; the state/preset/output helpers (patch/peq_ui.c, patch/peqout.c); and the All Playback Settings Equalizer row hook."""
import math, os, struct
from harness import *   # noqa: F401,F403  (test/patch.py initialises the harness before loading a module)
from unicorn import UC_HOOK_CODE
from unicorn.mips_const import UC_MIPS_REG_F12, UC_MIPS_REG_F14, UC_MIPS_REG_CP0_STATUS
import mod_player

PODCASTS = sibling('podcasts')
STATE, STATE_TMP, KILL, EQ_DIR = '/mnt/data/m1plus/playback-eq', '/mnt/data/m1plus/playback-eq.tmp', '/mnt/mmc/m1plus-off', '/mnt/mmc/EQ'
FLOAT, REINIT, GAIN_SET, GAIN_GET, CMDLINE = 0x1d, 0x10000100, 0x40001d00, 0x40001d01, 0x20000300
BANDS, NAME = 64, 64
SLOTS = 2 + BANDS   # patch/peq.h PEQ_SLOTS: the two tone shelves, then the preset's bands
OUT_MAX = 1000.0   # patch/peq.h PEQ_OUT_MAX: the engine's output bound
PRESET_SIZE = 16 + 32 * BANDS + 16   # peq_preset: count, bypass, preamp, the bands, balance, automatic, bass, treble
STATE_BODY = 8 + 2 * PRESET_SIZE + NAME + 8   # peq_state: mode, curve, the preset that plays, Custom, the file's name, bass, treble, edited
GRAPHIC_F = (31, 63, 125, 250, 500, 1000, 2000, 4000, 8000, 16000)
STOCK_GAINS, MPCTX = 0xb1200c, 0xafb030
FR = 1 << 29 | 1 << 26   # CP0 Status: CU1 and FR (the payloads are -mfp64)
AUTOEQ = b'''Preamp: -6.2 dB
Filter 1: ON LSC Fc 105 Hz Gain 5.5 dB Q 0.70
Filter 2: ON PK Fc 2000 Hz Gain -3.1 dB Q 1.41
Filter 3: ON HSC Fc 10000 Hz Gain 2.0 dB Q 0.70
Filter 4: ON PK Fc 140 Hz Gain -1.5 dB Q 0.50
Filter 5: OFF PK Fc 0 Hz Gain 0.0 dB Q 0.00
'''
AUTOEQ_BANDS = [(1, 1, 105, 5.5, 0.7), (1, 0, 2000, -3.1, 1.41), (1, 2, 10000, 2.0, 0.7), (1, 0, 140, -1.5, 0.5)]


# ---- the record (patch/peq.h): PEQ_MAGIC + peq_state
def pack_preset(bands, preamp=0.0, automatic=2, balance=0.0, bypass=0):
    out = struct.pack('<iid', len(bands), bypass, preamp)
    full = list(bands) + [(0, 0, 1000.0, 0.0, 1.41)] * (BANDS - len(bands))
    out += b''.join(struct.pack('<iiddd', e, t, f, g, q) for e, t, f, g, q in full)
    return out + struct.pack('<dihh', balance, automatic, 0, 0)


def graphic(gain, preamp=-1):
    """A curve as a preset (peq_tenband): ten peaking bands, Q 1.41; preamp -1 Auto, 0..12 a cut in dB."""
    return pack_preset([(1, 0, float(f), float(g), 1.41) for f, g in zip(GRAPHIC_F, gain)], preamp=float(-preamp) if preamp > 0 else 0.0, automatic=1 if preamp == -1 else 2)


def pack_state(mode, preset, name=b'', curve=0, custom=None, bass=0, treble=0, edited=0):
    """mode 0 a built-in curve (0 Flat .. 8 Jazz, 9 Custom), 1 a preset file (edited: changed since); bass, treble: the tone, tenths of a dB."""
    return b'M1PEQ04\0' + struct.pack('<ii', mode, curve) + preset + (custom or graphic([0] * 10)) + name.ljust(NAME, b'\0') + struct.pack('<hhi', bass, treble, edited)


def pack_state_03(mode, preset, name=b'', curve=0, preamp=-1, gain=None, custom=None):
    """The record of 1.9 .. 1.13: a curve is ten gains and a preamp (-1 Auto, 0..12 a cut in dB), Custom's gains kept beside them; no tone."""
    return (b'M1PEQ03\0' + struct.pack('<i4x', mode) + preset + name.ljust(NAME, b'\0')
            + struct.pack('<ii20f', curve, preamp, *(list(gain or [0.0] * 10) + list(custom or [0.0] * 10))))


def tenband(gain, preamp=-1, curve=9, custom=None, **kw):
    """A curve's record; Custom (9) holds the same bands in its own slot."""
    return pack_state(0, graphic(gain, preamp), b'', curve, custom or (graphic(gain, preamp) if curve == 9 else None), **kw)


STATE_SIZE = 8 + STATE_BODY   # PEQ_MAGIC + peq_state
NAME_OF = lambda rec: rec[-NAME - 8:-8].rstrip(b'\0')   # the preset file's name in a record
PRESET_OF = lambda rec: rec[16:16 + PRESET_SIZE]
CUSTOM_OF = lambda rec: rec[16 + PRESET_SIZE:16 + 2 * PRESET_SIZE]
TONE_OF = lambda rec: struct.unpack('<hh', rec[-8:-4])
MODE_OF = lambda rec: struct.unpack_from('<ii', rec, 8)   # (mode, curve)
CURVES = [[0] * 10, [3, 1, 0, -2, -4, -4, -2, 0, 1, 2], [-2, 0, 2, 4, -2, -2, 0, 0, 4, 4], [-2, 3, 4, 1, -2, -2, 0, 0, 4, 4],
          [-2, 0, 2, 1, 0, 0, 0, 0, -2, -4], [-6, 0, 0, 0, 0, 0, 2, 0, 2, 0], [-4, 0, 2, 1, 0, 0, 0, 0, -4, -6],
          [0, 3, 3, 2, 0, 0, 0, 0, 1, 1], [0, 0, 0, 2, 2, 2, 0, 1, 2, 2], [0] * 10]   # Flat, Pop, Rock, Dance, Blues, Metal, Vocal, Classical, Jazz, Custom (stock's rows 4..11 of demo's 12 x 10 float table at 0x74fbac)


def unpack_preset(raw):
    count, bypass, preamp = struct.unpack_from('<iid', raw, 0)
    bands = [struct.unpack_from('<iiddd', raw, 16 + 32 * i) for i in range(count)]
    balance, automatic = struct.unpack_from('<di', raw, 16 + 32 * BANDS)
    return dict(count=count, bypass=bypass, preamp=preamp, bands=bands, balance=balance, automatic=automatic)


# ---- the Python model of patch/peq.c's engine
def design(t, f, g, q, rate):
    a, w = 10 ** (g / 40), 2 * math.pi * f / rate
    c, alpha = math.cos(w), math.sin(w) / (2 * q)
    r = 2 * math.sqrt(a) * alpha
    if t == 0: b0, b1, b2, a0, a1, a2 = 1 + alpha * a, -2 * c, 1 - alpha * a, 1 + alpha / a, -2 * c, 1 - alpha / a
    elif t == 1:
        b0, b1, b2 = a * ((a + 1) - (a - 1) * c + r), 2 * a * ((a - 1) - (a + 1) * c), a * ((a + 1) - (a - 1) * c - r)
        a0, a1, a2 = (a + 1) + (a - 1) * c + r, -2 * ((a - 1) + (a + 1) * c), (a + 1) + (a - 1) * c - r
    else:
        b0, b1, b2 = a * ((a + 1) + (a - 1) * c + r), -2 * a * ((a - 1) + (a + 1) * c), a * ((a + 1) + (a - 1) * c - r)
        a0, a1, a2 = (a + 1) - (a - 1) * c + r, 2 * ((a - 1) - (a + 1) * c), (a + 1) - (a - 1) * c - r
    return b0 / a0, b1 / a0, b2 / a0, a1 / a0, a2 / a0


def compiled(bands, rate):
    return [(design(t, f, g, q, rate), e) for e, t, f, g, q in bands if e and g and f < rate / 2]


def response(cs, rate, f):
    w = 2 * math.pi * f / rate
    z1, z2 = complex(math.cos(w), -math.sin(w)), complex(math.cos(2 * w), -math.sin(2 * w))
    l = r = 1.0
    for (b0, b1, b2, a1, a2), e in cs:
        m = abs((b0 + b1 * z1 + b2 * z2) / (1 + a1 * z1 + a2 * z2)) ** 2
        if e != 3: l *= m
        if e != 2: r *= m
    return l, r


def tone_of(bass, treble):
    """The tone's two shelves (tenths of a dB), as the engine's first bands."""
    return [(1, 1, 100.0, bass / 10, 0.7), (1, 2, 10000.0, treble / 10, 0.7)]


def peak(bands, rate, tone=()):
    """peq.c peak(): the loudest |H|^2 of either side, at least 1, over DC, Nyquist, 1024 log points and the preset's band centres."""
    cs, ny, best = compiled(list(tone) + bands, rate), rate / 2, 1.0
    for k in range(-2, 1024 + len(bands)):
        f = 0 if k == -2 else ny if k == -1 else ny ** (k / 1023) if k < 1024 else bands[k - 1024][2]
        if f >= ny and k != -1: continue
        best = max(best, *response(cs, rate, f))
    return 1 if best < 1.0000230261 else min(best, 1e6)


def auto_gain(bands, rate, tone=()): return peak(bands, rate, tone) ** -0.5   # Auto plays the peak's inverse square root


def model(bands, rate, nch, x, preamp_lin=1.0):
    """The cascade on interleaved float32 x, each channel from zero memory, then the preamp: float32 out."""
    cs, out = compiled(bands, rate), list(x)
    for ch in range(nch):
        z = [[0.0, 0.0] for _ in cs]
        for i in range(ch, len(x), nch):
            v = x[i]
            for k, ((b0, b1, b2, a1, a2), e) in enumerate(cs):
                if e > 1 and e - 1 != ch + 1: continue
                y = b0 * v + z[k][0] + 1e-18 - 1e-18
                z[k][0] = b1 * v - a1 * y + z[k][1]
                z[k][1] = b2 * v - a2 * y
                v = y
            out[i] = struct.unpack('<f', struct.pack('<f', v * preamp_lin))[0]
    return out


def f32(xs): return [struct.unpack('<f', struct.pack('<f', v))[0] for v in xs]


def tone(n, nch, rate, freqs=(997.0, 61.0, 7000.0), amp=0.2):
    return f32([sum(amp * math.sin(2 * math.pi * fr * i / rate + c) for fr in freqs) for i in range(n) for c in range(nch)])


# ---- hciplayer under Unicorn
class Player:
    """The patched /usr/bin/hciplayer's LOAD segments; each libc import peq_player.c uses is a PLT slot pointing at a trap here."""
    TRAP, RET, STACK, HEAP = 0x00fe0000, 0x00ff0000, 0x7ffe0000, 0x40000000

    def __init__(self, files=None):
        self.data = open(os.path.join(WORK, 'rootfs', mod_player.REL), 'rb').read()
        self.u = u = Uc(UC_ARCH_MIPS, UC_MODE_MIPS32 | UC_MODE_LITTLE_ENDIAN)
        for _, (t, o, v, _, f, m, _, _) in pod.segments(self.data):
            if t != 1: continue
            start = v & ~0xfff
            u.mem_map(start, ((v + m + 0xfff) & ~0xfff) - start)
            u.mem_write(v, self.data[o:o + f])
        u.mem_map(self.STACK & ~0xfffff, 0x200000)
        u.mem_map(self.HEAP, 0x1000000)
        u.mem_map(self.TRAP, 0x1000)
        u.reg_write(UC_MIPS_REG_CP0_STATUS, u.reg_read(UC_MIPS_REG_CP0_STATUS) | FR)
        self.heap, self.files, self.handles, self.calls = self.HEAP, dict(files or {}), {}, []
        self.clock = 100000   # ms, what clock_gettime(CLOCK_MONOTONIC) answers
        manifest = json.load(open(os.path.join(WORK, 'playerbuild', 'manifest.json')))
        self.manifest, self.traps = manifest, {}
        for i, (name, slot) in enumerate(sorted(manifest['libc_slots'].items())):
            at = self.TRAP + 8 * i
            self.traps[at] = name
            u.mem_write(slot, struct.pack('<I', at))
        u.hook_add(UC_HOOK_CODE, self._trap, begin=self.TRAP, end=self.TRAP + 0xfff)

    def word(self, a): return struct.unpack('<I', self.u.mem_read(a, 4))[0]
    def setword(self, a, v): self.u.mem_write(a, struct.pack('<I', v & 0xffffffff))

    def malloc(self, n):
        a = self.heap; self.heap = (self.heap + n + 15) & ~15
        self.u.mem_write(a, bytes(n)); return a

    def cstr(self, s):
        s = s.encode() if isinstance(s, str) else s
        a = self.malloc(len(s) + 1); self.u.mem_write(a, s + b'\0'); return a

    def read_cstr(self, a):
        out = b''
        while True:
            c = bytes(self.u.mem_read(a + len(out), 64)); i = c.find(b'\0')
            if i >= 0: return out + c[:i]
            out += c

    def _trap(self, u, address, size, _):
        name = self.traps[address]
        a0, a1, a2, a3 = (u.reg_read(r) for r in (UC_MIPS_REG_A0, UC_MIPS_REG_A1, UC_MIPS_REG_A2, UC_MIPS_REG_A3))
        d = lambda r: struct.unpack('<d', struct.pack('<Q', u.reg_read(r) & (2 ** 64 - 1)))[0]
        ret, fret = 0, None
        if name == 'memset': u.mem_write(a0, bytes([a1 & 0xff]) * a2); ret = a0
        elif name == 'memcpy': u.mem_write(a0, bytes(u.mem_read(a1, a2))); ret = a0
        elif name == 'memcmp':
            x, y = bytes(u.mem_read(a0, a2)), bytes(u.mem_read(a1, a2)); ret = (x > y) - (x < y)
        elif name == 'strcmp':
            x, y = self.read_cstr(a0), self.read_cstr(a1); ret = (x > y) - (x < y)
        elif name == 'strlen': ret = len(self.read_cstr(a0))
        elif name == 'calloc': ret = self.malloc(a0 * a1)
        elif name == 'free': self.calls.append(('free', a0))
        elif name == 'fopen':
            path = self.read_cstr(a0).decode(); self.calls.append(('fopen', path))
            if path in self.files: ret = self.malloc(4); self.handles[ret] = [self.files[path], 0]
        elif name == 'fread':
            data, pos = self.handles[a3]; chunk = data[pos:pos + a1 * a2]
            if chunk: u.mem_write(a0, chunk)
            self.handles[a3][1] += len(chunk); ret = len(chunk) // a1
        elif name == 'fclose': self.handles.pop(a0)
        elif name == 'clock_gettime':
            assert a0 == 1, 'CLOCK_MONOTONIC'
            u.mem_write(a1, struct.pack('<ii', self.clock // 1000, self.clock % 1000 * 1000000))
        elif name in ('pow', 'cos', 'sin'):
            x, y = d(UC_MIPS_REG_F12), d(UC_MIPS_REG_F14)
            fret = {'pow': math.pow, 'cos': lambda a, _: math.cos(a), 'sin': lambda a, _: math.sin(a)}[name](x, y)
        else: raise AssertionError(f'unmocked libc {name}')
        if fret is not None: u.reg_write(UC_MIPS_REG_F0, struct.unpack('<Q', struct.pack('<d', fret))[0])
        u.reg_write(UC_MIPS_REG_V0, ret & 0xffffffff)
        u.reg_write(UC_MIPS_REG_PC, u.reg_read(UC_MIPS_REG_RA))

    def call(self, fn, *args):
        u = self.u
        u.reg_write(UC_MIPS_REG_SP, self.STACK); u.reg_write(UC_MIPS_REG_RA, self.RET); u.reg_write(UC_MIPS_REG_T9, fn)
        for r, v in zip((UC_MIPS_REG_A0, UC_MIPS_REG_A1, UC_MIPS_REG_A2, UC_MIPS_REG_A3), args): u.reg_write(r, v & 0xffffffff)
        u.emu_start(fn, self.RET)
        assert u.reg_read(UC_MIPS_REG_PC) == self.RET, 'did not return'
        return struct.unpack('<i', struct.pack('<I', u.reg_read(UC_MIPS_REG_V0)))[0]

    # the filter, as hciplayer's af_add and its playback loop use it
    def open(self):
        af = self.malloc(48)
        self.opened = self.call(self.word(mod_player.EQ_OPEN_SLOT), af)
        return af

    def reinit(self, af, rate, nch=2, fmt=FLOAT, bps=4):
        d = self.malloc(24); self.u.mem_write(d, struct.pack('<6i', 0, 0, rate, nch, fmt, bps))
        r = self.call(self.word(af + 4), af, REINIT, d)
        return r, struct.unpack('<6i', bytes(self.u.mem_read(d, 24))), struct.unpack('<6i', bytes(self.u.mem_read(self.word(af + 20), 24)))

    def gains(self, af, gains, cmd=GAIN_SET, channel=0):
        g = self.malloc(40); self.u.mem_write(g, struct.pack('<10f', *gains))
        ext = self.malloc(8); self.u.mem_write(ext, struct.pack('<Ii', g, channel))
        return self.call(self.word(af + 4), af, cmd, ext), struct.unpack('<10f', bytes(self.u.mem_read(g, 40)))

    def play(self, af, samples, rate, nch=2, fmt=FLOAT, bps=4, raw=None):
        body = raw if raw is not None else struct.pack(f'<{len(samples)}f', *samples)
        buf = self.malloc(len(body)); self.u.mem_write(buf, body)
        d = self.malloc(24); self.u.mem_write(d, struct.pack('<Iiiiii', buf, len(body), rate, nch, fmt, bps))
        back = self.call(self.word(af + 12), af, d) & 0xffffffff
        out = bytes(self.u.mem_read(buf, len(body)))
        return back == d, (out if raw is not None else list(struct.unpack(f'<{len(samples)}f', out)))

    def stock_gains(self, gains): self.u.mem_write(STOCK_GAINS, struct.pack('<10f', *gains))

    def codec(self, drv=None, name=None):
        """mpctx -> sh_audio (+0x2c) -> codec (+4) -> name (+0x3d0), driver (+0x3e0)."""
        sh, codec = self.malloc(0x40), self.malloc(0x400)
        if drv: self.setword(codec + 0x3e0, self.cstr(drv))
        if name: self.setword(codec + 0x3d0, self.cstr(name))
        self.setword(sh + 4, codec)
        mp = self.mpctx(); self.setword(mp + 0x2c, sh)

    def mpctx(self):
        mp = self.word(MPCTX)
        if not mp: mp = self.malloc(0x40); self.setword(MPCTX, mp)
        return mp

    def ended(self, eof=1):
        """mpctx -> d_audio (+0x34) -> eof (+0x1c): the demuxer reached the end of the file."""
        mp = self.mpctx(); ds = self.word(mp + 0x34)
        if not ds: ds = self.malloc(0x80); self.setword(mp + 0x34, ds)
        self.setword(ds + 0x1c, eof)

    def leave(self, af):
        self.call(self.word(af + 8), af)


def near(a, b, tol=2e-6): return len(a) == len(b) and all(abs(x - y) <= tol for x, y in zip(a, b))


def rms(xs, nch, ch, skip=0):
    v = xs[skip * nch + ch::nch]
    return math.sqrt(sum(s * s for s in v) / len(v))


def player_tests(ctx):
    expect = ctx.expect
    stock = open(os.path.join(paths.find_stock(paths.ZIP), 'rootfs', mod_player.REL), 'rb').read()
    built = open(os.path.join(WORK, 'rootfs', mod_player.REL), 'rb').read()
    w = mod_player.word
    expect(pod.sha(stock) == mod_player.PLAYER_SHA, 'the stock hciplayer is the pinned one')
    expect(w(built, mod_player.EQ_OPEN_SLOT) != mod_player.STOCK_OPEN and w(stock, mod_player.EQ_OPEN_SLOT) == mod_player.STOCK_OPEN,
           'the equalizer af_info open slot points into the payload, not at stock af_equalizer')
    expect(all(w(built, a) == new and w(stock, a) == old for a, old, new in mod_player.RATE_GATES), 'both 48 kHz gates are patched as pinned')
    expect(all(w(built, a) == old for a, old, _ in mod_player.PINS), 'every pinned stock word is unchanged')
    segs = pod.segments(built)
    expect(segs[-1][1][:3] == (1, segs[-1][1][1], mod_player.PLAYER_BASE) and segs[-1][1][6] == 7, 'the spare PT_NULL is the payload LOAD at 0xe20000, RWX')
    diff = [i for i in range(0, len(stock), 4) if stock[i:i + 4] != built[i:i + 4]]
    want = {pod.fileoff(stock, a) for a in [mod_player.EQ_OPEN_SLOT, mod_player.SETEQ_CALL] + [a for a, _, _ in mod_player.RATE_GATES]
            + [a for a, _, _ in mod_player.MQA_PROBE_RET] + [a for a, _, _ in mod_player.ICY_CALLS]
            + [a for a, _, _ in mod_player.AO_SLOTS] + [a for a, _, _ in mod_player.UNINIT_CALLS]}
    phdr = segs[-1][0]
    expect(set(diff) - set(range(phdr, phdr + 32)) == want, f'only the open slot, the two gates, the two MQA probe returns, the mcl-seteq flag call, the two ICY tap calls, the ao_alsa slots, the end-of-track cleanup call and the program header change in the stock bytes ({[hex(i) for i in diff][:8]})')

    # open: control, uninit and play set, mul 1, data and setup allocated
    p = Player()
    af = p.open()
    expect(p.opened == 1 and all(mod_player.PLAYER_BASE <= p.word(af + o) < mod_player.PLAYER_BASE + 0x10000 for o in (4, 8, 12)),
           'peq_open: AF_OK, control / uninit / play in the payload')
    expect(struct.unpack('<d', bytes(p.u.mem_read(af + 40, 8)))[0] == 1.0 and p.word(af + 16) and p.word(af + 20), 'mul 1, setup and data allocated')
    expect(('fopen', KILL) in p.calls, 'the open looks for the kill switch')

    # no record, stock gains flat: bit-exact
    r, _, data = p.reinit(af, 44100)
    expect(r == 1 and data[2:] == (44100, 2, FLOAT, 4), 'float stereo at 44.1 kHz is accepted as it comes')
    x = tone(512, 2, 44100)
    same, y = p.play(af, x, 44100)
    expect(same and y == x, 'flat graphic gains and no record: every sample untouched')

    # a curve: the record's ten bands with its preamp (stock's gains are not read)
    gains = [0, 3, 0, -2, 0, 6, 0, 0, -4, 1.5]
    tb = [(1, 0, f, g, 1.41) for f, g in zip(GRAPHIC_F, gains)]
    for what, pre, lin in (('Auto', -1, auto_gain(tb, 48000)), ('0 dB', 0, 1.0), ('-6 dB', 6, 10 ** (-6 / 20)), ('-12 dB', 12, 10 ** (-12 / 20))):
        p = Player({STATE: tenband(gains, pre)}); p.stock_gains([2] * 10); af = p.open(); p.reinit(af, 48000)
        x = tone(1024, 2, 48000)
        _, y = p.play(af, x, 48000)
        want = model(tb, 48000, 2, x, lin)
        expect(near(y, want), f'a curve, preamp {what}: the record\'s ten bands match the model, stock\'s gains ignored (max err {max(abs(a - b) for a, b in zip(y, want)):.2e})')
    expect(('fopen', STATE) in p.calls, 'the reinit reads the record')
    expect(auto_gain(tb, 48000) < 1 and abs(20 * math.log10(auto_gain(tb, 48000)) + 6.0) < 1.0, 'Auto cuts by about the largest boost (6 dB here)')
    p = Player({STATE: tenband([0.0] * 10, -1)}); af = p.open(); p.reinit(af, 44100)
    x = tone(512, 2, 44100)
    same, y = p.play(af, x, 44100)
    expect(same and y == x, 'a flat curve with Auto: every sample untouched (Auto never boosts)')

    # a preset record: its bands and its own preamp, at 44.1, 96 and 192 kHz (the 10 kHz shelf too; a band at or past Nyquist skipped)
    for rate in (44100, 96000, 192000, 32000):
        rec = pack_state(1, pack_preset(AUTOEQ_BANDS + [(1, 0, 18000, 4.0, 2.0)], preamp=-6.2, automatic=2), b'x.txt')
        p = Player({STATE: rec}); p.stock_gains(gains); af = p.open()
        r, _, _ = p.reinit(af, rate)
        x = tone(1024, 2, rate)
        _, y = p.play(af, x, rate)
        want = model(AUTOEQ_BANDS + [(1, 0, 18000, 4.0, 2.0)], rate, 2, x, 10 ** (-6.2 / 20))
        expect(r == 1 and near(y, want), f'{rate} Hz: the record\'s preset and its preamp match the model (max err {max(abs(a - b) for a, b in zip(y, want)):.2e})')

    # a stack of boosts past float's range (64 low shelves, +24 dB each, +1536 dB): bounded at PEQ_OUT_MAX, never inf, with Auto preamp too
    shelves = [(1, 1, 1000, 24.0, 0.7)] * BANDS
    for automatic in (2, 1):
        p = Player({STATE: pack_state(1, pack_preset(shelves, preamp=0, automatic=automatic))}); af = p.open(); p.reinit(af, 48000)
        _, y = p.play(af, tone(1024, 2, 48000, (100.0,), 0.01), 48000)
        expect(all(math.isfinite(v) and abs(v) <= OUT_MAX for v in y) and max(abs(v) for v in y) == OUT_MAX,
               f'{BANDS} shelves at +24 dB ({"file" if automatic == 2 else "Auto"} preamp): every sample finite, bounded at +-{OUT_MAX:g}')

    # Auto preamp: the cut for this rate's own peak
    bands = [(1, 0, 1000, 9.0, 1.0), (1, 1, 80, 6.0, 0.7)]
    for rate in (44100, 96000):
        p = Player({STATE: pack_state(1, pack_preset(bands, preamp=0, automatic=1))}); af = p.open(); p.reinit(af, rate)
        x = tone(1024, 2, rate)
        _, y = p.play(af, x, rate)
        g = auto_gain(bands, rate)
        expect(near(y, model(bands, rate, 2, x, g)), f'{rate} Hz Auto: the preamp is -{-20 * math.log10(g):.2f} dB, the model\'s peak cut')

    # Bass and Treble on top of a preset: two shelves before its bands. Auto cuts by the whole response's peak; a given preamp by what the tone adds to it
    for rate in (44100, 96000):
        x = tone(1024, 2, rate, freqs=(61.0, 997.0, 12000.0))
        for what, bass, treble in (('Bass +6', 60, 0), ('Treble +4.5', 0, 45), ('both up', 120, 120), ('Bass -7.5, Treble +3', -75, 30), ('both down', -120, -35)):
            t = tone_of(bass, treble)
            for kind, bands, automatic, lin in (('given preamp', AUTOEQ_BANDS, 2, 10 ** (-6.2 / 20) * (peak(AUTOEQ_BANDS, rate) / peak(AUTOEQ_BANDS, rate, t)) ** 0.5 if max(bass, treble) > 0 else 10 ** (-6.2 / 20)),
                                                ('Auto', AUTOEQ_BANDS, 1, auto_gain(AUTOEQ_BANDS, rate, t))):
                lin = min(lin, 10 ** (-6.2 / 20)) if automatic == 2 else lin
                p = Player({STATE: pack_state(1, pack_preset(bands, preamp=-6.2, automatic=automatic), b'x.txt', bass=bass, treble=treble)}); af = p.open(); p.reinit(af, rate)
                _, y = p.play(af, x, rate)
                want = model(t + bands, rate, 2, x, lin)
                expect(near(y, want), f'{rate} Hz, {what} on a preset with {kind}: the shelves and the preamp match the model (max err {max(abs(a - b) for a, b in zip(y, want)):.2e})')
    t = tone_of(60, 0)
    p = Player({STATE: tenband([0.0] * 10, -1, 0, bass=60)}); af = p.open(); p.reinit(af, 48000)
    x = tone(4800, 2, 48000, freqs=(30.0,))
    _, y = p.play(af, x, 48000)
    expect(near(y, model(t, 48000, 2, x, auto_gain([], 48000, t))) and abs(20 * math.log10(auto_gain([], 48000, t)) + 6) < 0.1, 'Bass +6 on Flat: the shelf plays, Auto makes the 6 dB of room')
    p.files[STATE] = tenband([0.0] * 10, -1, 0)
    p.gains(af, [0] * 10); p.play(af, x, 48000)
    x = tone(512, 2, 48000)
    p.play(af, [0.0] * 96000, 48000)
    expect(p.play(af, x, 48000)[1] == x, 'the tone back at 0 while playing: after the ramp every sample is untouched again')

    # left / right only bands and balance
    bands = [(2, 0, 1000, 6.0, 1.0), (3, 0, 3000, -6.0, 1.0)]
    p = Player({STATE: pack_state(1, pack_preset(bands, preamp=-1.0, automatic=2, balance=2.0))}); af = p.open(); p.reinit(af, 48000)
    x = tone(512, 2, 48000)
    _, y = p.play(af, x, 48000)
    want = f32([v * (10 ** (-2 / 20) if i % 2 == 0 else 1) for i, v in enumerate(model(bands, 48000, 2, x))])
    want = f32([v * 10 ** (-1 / 20) for v in want])
    expect(near(y, want, 5e-6), 'a left-only and a right-only band, and balance turning the left down')

    # the gain command: channel 0 rereads the record (here: a curve written while playing; the gains the command carries are not used), through the 20 ms ramp
    p = Player({STATE: tenband([0.0] * 10, 0)}); af = p.open(); p.reinit(af, 48000)
    x = tone(48000 // 10, 2, 48000, freqs=(1000.0,))
    _, y0 = p.play(af, x, 48000)
    r, _ = p.gains(af, [0, 0, 0, 0, 0, 6, 0, 0, 0, 0], channel=1)
    _, y1 = p.play(af, x, 48000)
    expect(r == 1 and y1 == x, 'GAIN SET on channel 1 changes nothing (channel 0 rereads)')
    p.files[STATE] = tenband([0, 0, 0, 0, 0, 6, 0, 0, 0, 0], 0)
    r, _ = p.gains(af, [0] * 10)
    _, y2 = p.play(af, x, 48000)
    l, _ = response(compiled([(1, 0, f, g, 1.41) for f, g in zip(GRAPHIC_F, [0, 0, 0, 0, 0, 6, 0, 0, 0, 0])], 48000), 48000, 1000)
    ratio = rms(y2, 2, 0, skip=2400) / rms(x, 2, 0, skip=2400)
    expect(r == 1 and abs(20 * math.log10(ratio) - 10 * math.log10(l)) < 0.05, f'GAIN SET on channel 0: the new curve plays (+{20 * math.log10(ratio):.2f} dB at 1 kHz, model {10 * math.log10(l):.2f})')
    first = [abs(a - b) for a, b in zip(y2[:20], x[:20])]
    expect(max(first) < 0.01, 'the change starts at the old curve: the 20 ms ramp, not a jump')
    p.files[STATE] = pack_state(1, pack_preset([(1, 0, 1000, -12.0, 1.0)], automatic=2))
    p.gains(af, [0] * 10)
    _, y3 = p.play(af, x, 48000)
    l, _ = response(compiled([(1, 0, 1000, -12.0, 1.0)], 48000), 48000, 1000)
    ratio = rms(y3, 2, 0, skip=2400) / rms(x, 2, 0, skip=2400)
    expect(abs(20 * math.log10(ratio) - 10 * math.log10(l)) < 0.05, f'a record written while playing plays after the next gain command ({20 * math.log10(ratio):.2f} dB)')
    r, back = p.gains(af, [1] * 10, cmd=GAIN_GET)
    expect(r == 1 and back == (0.0,) * 10, 'GAIN GET answers ten zeros')
    expect(p.call(p.word(af + 4), af, CMDLINE, 0) == 1 and p.call(p.word(af + 4), af, 0x12345, 0) == -1, 'the command line is accepted and ignored; unknown commands are AF_UNKNOWN')

    # DSD and the kill switch: everything passes, whatever the record says
    rec = pack_state(1, pack_preset([(1, 0, 1000, 12.0, 1.0)], automatic=2))
    for what, setup in (('dsdiff driver', lambda p: p.codec(drv='dsdiff')), ('FFmpeg ffdsd codec', lambda p: p.codec(name='ffdsd_msbf')),
                        ('kill switch', lambda p: p.files.update({KILL: b''}))):
        p = Player({STATE: rec}); setup(p); af = p.open()
        r, din, data = p.reinit(af, 352800, fmt=0x0a, bps=4)
        raw = bytes(range(256)) * 8
        same, out = p.play(af, None, 352800, fmt=0x0a, raw=raw)
        expect(r == 1 and din[4] == 0x0a and data[4] == 0x0a and out == raw, f'{what}: the format is accepted as it is and the bytes pass untouched')
        r, _ = p.gains(af, [6] * 10)
        same, out = p.play(af, None, 352800, fmt=0x0a, raw=raw)
        expect(r == 1 and out == raw, f'{what}: a gain command changes nothing')
    p = Player({STATE: rec}); p.codec(drv='ad_flac', name='ffflac'); af = p.open(); p.reinit(af, 48000)
    _, y = p.play(af, tone(256, 2, 48000), 48000)
    expect(y != tone(256, 2, 48000), 'another codec (ffflac) is equalized')

    # the chain: integer input asks for float; channels and rates out of range pass
    p = Player(); af = p.open()
    r, din, data = p.reinit(af, 44100, fmt=0x0a, bps=2)
    expect(r == 0 and din[4:] == (FLOAT, 4) and data[4:] == (FLOAT, 4), '16-bit input: AF_FALSE, the chain is asked for float')
    r, _, _ = p.reinit(af, 44100, nch=9)
    expect(r == -2, 'nine channels: AF_ERROR')
    p = Player({STATE: rec}); af = p.open(); p.reinit(af, 768000)
    x = tone(128, 2, 768000)
    _, y = p.play(af, x, 768000)
    expect(y == x, 'a rate past 384 kHz passes untouched')

    # the record: bad magic, short, long, invalid values all read as none (Flat, Auto)
    good = pack_state(1, pack_preset([(1, 0, 1000, 12.0, 1.0)], automatic=2))
    flat = graphic([0] * 10)
    for what, rec in (('previous magic', b'M1PEQ02\0' + good[8:]), ('short', good[:-1]), ('long', good + b'\0'), ('mode 2', pack_state(2, flat)), ('curve 10', pack_state(0, graphic([3] * 10), b'', 10)),
                      ('curve -1', pack_state(0, graphic([3] * 10), b'', -1)), ('gain 30 dB', pack_state(1, pack_preset([(1, 0, 1000, 30.0, 1.0)]))), ('gain NaN', tenband([float('nan')] + [3.0] * 9)),
                      ('65-band', pack_state(1, struct.pack('<i', 65) + PRESET_OF(good)[4:])), ('bad Custom', pack_state(1, PRESET_OF(good), custom=pack_preset([(1, 0, 1000, 30.0, 1.0)]))),
                      ('bass 12.1 dB', pack_state(1, PRESET_OF(good), bass=121)), ('treble -12.1 dB', pack_state(1, PRESET_OF(good), treble=-121)), ('unterminated name', good[:-NAME - 8] + b'x' * NAME + good[-8:])):
        p = Player({STATE: rec}); af = p.open(); p.reinit(af, 48000)
        x = tone(256, 2, 48000)
        _, y = p.play(af, x, 48000)
        expect(y == x, f'a {what} record reads as none: Flat, Auto, no tone')

    # the record of 1.9 .. 1.13 (M1PEQ03) plays as the same choice; a long one is none
    x = tone(256, 2, 48000)
    def plays(rec):
        p = Player({STATE: rec}); af = p.open(); p.reinit(af, 48000)
        return p.play(af, x, 48000)[1]
    old = pack_state_03(1, PRESET_OF(good), b'HD 600.txt', 2, -1, CURVES[2])
    expect(len(old) == 2248 and plays(old) == plays(good) != x, 'an M1PEQ03 record of a preset file plays its preset as the M1PEQ04 one does')
    expect(plays(pack_state_03(0, flat, b'', 9, 4, gains, gains)) == plays(tenband(gains, 4)) != x, 'an M1PEQ03 record of the ten sliders plays the same ten bands and preamp')
    for what, rec in (('long M1PEQ03', old + b'\0'), ('M1PEQ03 magic at the new size', b'M1PEQ03\0' + good[8:]), ('M1PEQ04 magic at the old size', b'M1PEQ04\0' + old[8:])):
        expect(plays(rec) == x, f'a {what} record reads as none: Flat, Auto')

    # uninit frees what open allocated
    p = Player(); af = p.open(); data, setup = p.word(af + 20), p.word(af + 16)
    p.call(p.word(af + 8), af)
    expect(('free', data) in p.calls and ('free', setup) in p.calls and p.word(af + 16) == 0 and p.word(af + 20) == 0, 'uninit frees data and setup')


# ---- the parser and the record in demo's payload
def demo_machine():
    m = PODCASTS.PM()
    m.u.reg_write(UC_MIPS_REG_CP0_STATUS, m.u.reg_read(UC_MIPS_REG_CP0_STATUS) | FR)
    return m


def parse(m, text):
    buf = m.alloc(len(text) + 1); m.u.mem_write(buf, text + b'\0')
    out, err = m.alloc(PRESET_SIZE), m.alloc(12)
    m.u.mem_write(err, b'\xaa' * 12)
    ok = m.call(PSYMS['peq_parse'], buf, len(text), count=1 << 40, a2=out, a3=err)
    line, reason = m.word(err), m.word(err + 4)
    m.skipped = m.word(err + 8)
    return ok, unpack_preset(bytes(m.u.mem_read(out, PRESET_SIZE))), (line, m.read_cstr(reason) if ok == 0 and reason else '')


def pod_state(m, at): return b'M1PEQ04\0' + bytes(m.u.mem_read(at, STATE_BODY))   # a peq_state in demo's memory, as its record


def parser_tests(ctx):
    expect = ctx.expect
    m = demo_machine()
    ok, p, _ = parse(m, AUTOEQ)
    full = b''.join(b'Filter: ON PK Fc %d Hz Gain 1 dB Q 1\n' % (100 + 10 * i) for i in range(BANDS))
    ok64, p64, _ = parse(m, full)
    expect(ok64 == 1 and p64['count'] == BANDS and [b[0] for b in p64['bands']] == [1] * BANDS and p64['bands'][-1][2] == 100 + 10 * (BANDS - 1),
           f'{BANDS} bands parse whole: every band on, the last one\'s frequency')
    got = [(e, t, round(f, 6), round(g, 6), round(q, 6)) for e, t, f, g, q in p['bands']]
    expect(ok == 1 and p['count'] == 4 and got == [tuple(map(lambda v: round(v, 6), b)) for b in AUTOEQ_BANDS],
           f'an AutoEQ file: its four ON filters (LSC, PK, HSC, PK), the blank OFF slot skipped ({got})')
    expect(abs(p['preamp'] + 6.2) < 1e-9 and p['automatic'] == 2 and p['bypass'] == 0, 'its Preamp: is kept as given (automatic 2)')
    ok, p, _ = parse(m, b'\xef\xbb\xbfFilter: ON PK Fc 1000 Hz Gain 3 dB Q 1\r\n# comment\n\nFilter 2: ON PK Fc 2,5e3 Hz Gain -1.5 dB Q 0.7\n')
    expect(ok == 1 and p['count'] == 2 and p['automatic'] == 1 and abs(p['bands'][1][2] - 2500) < 1e-9,
           'a BOM, CRLF, comments, an unnumbered filter, a decimal comma with an exponent; no Preamp: means Auto')
    ok, p, _ = parse(m, b'Preamp: -3 dB\nChannel: L\nPreamp: -2 dB\nFilter: ON PK Fc 100 Hz Gain 2 dB Q 1\nChannel: R\nFilter: ON PK Fc 200 Hz Gain 2 dB Q 1\nChannel: all\nFilter: ON PK Fc 300 Hz Gain 2 dB Q 1\n')
    expect(ok == 1 and [b[0] for b in p['bands']] == [2, 3, 1] and abs(p['preamp'] + 3) < 1e-9 and abs(p['balance'] - 2) < 1e-9,
           'Channel: scopes the filters after it; a left preamp becomes the common preamp and a balance')
    for what, text, want in (('the left alone', b'Channel: L\nPreamp: -2 dB\n', (1, 0, 2)), ('the right alone, up', b'Channel: R\nPreamp: 2 dB\n', (1, 0, 2)),
                             ('each side its own', b'Channel: L\nPreamp: -6 dB\nChannel: R\nPreamp: -4 dB\n', (2, -4, 2))):
        ok, p, _ = parse(m, text + b'Channel: all\nFilter: ON PK Fc 100 Hz Gain 2 dB Q 1\n')
        got = p['automatic'], p['preamp'], p['balance']
        expect(ok == 1 and got == want, f'a Preamp for {what}: a balance, with Auto unless both sides have one ({got})')
    ok, p, _ = parse(m, b'Filter: ON LS Fc 100 Hz Gain 6 dB\nFilter: ON HS Fc 8000 Hz Gain -4 dB Q 0.71\n')
    a = 10 ** (6 / 40); q0 = 1 / math.sqrt((a + 1 / a) * (1 / 0.9 - 1) + 2)
    a2 = 10 ** (-4 / 40); f2 = 8000 / 10 ** (4 / 80 * ((1 / 0.71 ** 2 - 2) / (a2 + 1 / a2) + 1))
    expect(ok == 1 and abs(p['bands'][0][4] - q0) < 1e-9 and abs(p['bands'][0][2] - 100) < 1e-9 and abs(p['bands'][1][2] - f2) < 1e-6,
           'APO shelves: no Q is slope 0.9; LS/HS with Q move the corner to the centre')
    for text, line, reason in ((b'Filter: ON PK Fc 1000 Hz Gain 3 dB\n', 1, 'peaking filter requires Q'),
                               (b'\n\nFilter: ON PK Fc 30000 Hz Gain 3 dB Q 1\n', 3, 'range: 20..20000 Hz, -24..24 dB, Q 0.1..10'),
                               (b'Filter: ON XX Fc 1000 Hz Gain 3 dB Q 1\n', 0, 'no usable filter'),
                               (b'Device: foo\nFilter: ON LP Fc 1000 Hz\n', 0, 'no usable filter'),
                               (b'', 0, 'no usable filter'),
                               (b'Preamp: -3 dB\nFilter: OFF PK Fc 1000 Hz Gain 3 dB Q 1\n', 0, 'no usable filter'),
                               (b'Filter: ON PK Fc 1000 Hz Gain 3 dB Q 1 Q\n', 1, 'unsupported filter form'),
                               (b'Filter: ON PK Fc 1000 Hz Gain 3 dB Q 1\nFilter 2: ON PK Fc 1e Hz Gain 3 dB Q 1\n', 2, 'invalid frequency or gain number'),
                               (b'Filter: ON PK Fc 1000 Hz Gain 3 dB Q 1\nFilter: ON PK ' + b'1 ' * 20 + b'\n', 2, 'unsupported filter form'),
                               (b'Filter: ON PK Fc 1000 Hz Gain 3 dB Q 1\nChannel: L C\nPreamp: -1 dB\nPreamp: -70 dB\n', 4, 'preamp outside -60..24 dB or invalid number'),
                               (b'Filter: ON PK Fc 0x10 Hz Gain 3 dB Q 1\n', 1, 'invalid frequency or gain number'),
                               (b'Preamp: -70 dB\n', 1, 'preamp outside -60..24 dB or invalid number'),
                               (b''.join(b'Filter: ON PK Fc 1000 Hz Gain 1 dB Q 1\n' for _ in range(BANDS + 1)), BANDS + 1, f'more than {BANDS} bands')):
        ok, _, err = parse(m, text)
        expect(ok == 0 and err == (line, reason), f'refused: {reason!r} on line {line} (got {err})')

    # lenient: what the engine has no band for is left out and counted, the rest plays
    lenient = (b'Preamp: -4.5 dB\nInclude: other.txt\nDevice: Speakers\nFilter 1: ON PK Fc 100 Hz Gain 2 dB Q 1\nFilter 2: ON LP Fc 12000 Hz\n'
               b'Filter 3: ON HPQ Fc 20 Hz Q 0.7\nFilter 4: OFF NO Fc 50 Hz\nFilter 5: ON PK Fc 200 Hz Gain -3 dB Q 2\n'
               b'Filter 6: ON LSQ Fc 90 Hz Gain 2 dB Q 0.7\nFilter 7: ON BP Fc 1000 Hz Q 1 Gain 3 dB Extra 1 2 3\n')
    ok, p, _ = parse(m, lenient)
    expect(ok == 1 and p['count'] == 2 and [round(b[2]) for b in p['bands']] == [100, 200] and abs(p['preamp'] + 4.5) < 1e-9 and m.skipped == 6,
           f'unsupported commands (Include, Device) and filter types (LP, HPQ, LSQ, BP) are skipped and counted, the OFF one is not, the supported bands play ({m.skipped} skipped, {ok}, {p["count"]}, {[round(b[2]) for b in p["bands"]]}, {p["preamp"]})')
    ok, p, _ = parse(m, b'Preamp: -3 dB\nChannel: C LFE\nPreamp: -2 dB\nFilter: ON PK Fc 100 Hz Gain 2 dB Q 1\nFilter: OFF PK Fc 100 Hz Gain 2 dB Q 1\nChannel: all\nFilter: ON PK Fc 300 Hz Gain 2 dB Q 1\n')
    expect(ok == 1 and p['count'] == 1 and abs(p['preamp'] + 3) < 1e-9 and p['balance'] == 0 and m.skipped == 2 and p['bands'][0][0] == 1,
           'a channel set with no band (C, LFE): its preamp and ON filters are skipped (not applied to the wrong side), Channel: all scopes again')
    ok, p, _ = parse(m, AUTOEQ)
    expect(ok == 1 and m.skipped == 0, 'a clean file skips nothing')
    ok, p, _ = parse(m, b'Include: ' + b'a ' * 30 + b'\nFilter: ON PK Fc 1000 Hz Gain 3 dB Q 1\n')
    expect(ok == 1 and p['count'] == 1 and m.skipped == 1, 'a command line with more tokens than a filter has is skipped, not refused')

    # the record: saved whole (tmp, fsync, rename), read back; anything else reads as none
    st = m.alloc(STATE_BODY)
    m.u.mem_write(st, pack_state(1, pack_preset(AUTOEQ_BANDS, -6.2), b'HD 600.txt')[8:])
    r = m.call(PSYMS['peq_state_save'], st, count=1 << 30)
    names = [c[0] for c in m.calls]
    expect(r == 0 and m.fs.get(STATE) == pack_state(1, pack_preset(AUTOEQ_BANDS, -6.2), b'HD 600.txt') and STATE_TMP not in m.fs,
           'peq_state_save: the magic and the record, under the tmp name, then renamed')
    expect(names.index('fsync') < names.index('rename'), 'fsynced before the rename')
    back = m.alloc(STATE_BODY)
    r = m.call(PSYMS['peq_state_load'], back, count=1 << 30)
    expect(r == 1 and bytes(m.u.mem_read(back, STATE_BODY)) == m.fs[STATE][8:], 'peq_state_load reads it back')
    m.fs[STATE] = m.fs[STATE][:-1]
    r = m.call(PSYMS['peq_state_load'], back, count=1 << 30)
    got = pod_state(m, back)
    expect(r == 0 and got == tenband([0] * 10, -1, 0), 'a short record reads as none: Flat, Auto, no tone, an all-zero Custom')
    # a curve's record with Custom and the tone: saved whole and read back
    rec = tenband([1.5, -2, 0, 0, 3, 0, 0, 0, 0, -12], 4, bass=35, treble=-120)
    m.u.mem_write(st, rec[8:])
    expect(m.call(PSYMS['peq_state_save'], st, count=1 << 30) == 0 and m.fs[STATE] == rec, 'peq_state_save: Custom with a fixed preamp, Bass and Treble')
    m.u.mem_write(back, b'\xff' * STATE_BODY)
    expect(m.call(PSYMS['peq_state_load'], back, count=1 << 30) == 1 and pod_state(m, back) == rec, 'peq_state_load reads it back')
    mine, hd = [1.5, -2, 0, 0, 3, 0, 0, 0, 0, -12], pack_preset(AUTOEQ_BANDS, -6.2)
    for bad in (tenband([25.0] + [0.0] * 9), tenband([0] * 10, bass=121), tenband([0] * 10, treble=-121), pack_state(0, graphic([0] * 10), b'', 10), pack_state(0, graphic([0] * 10), b'', -1), pack_state(5, graphic([0] * 10)), pack_state(1, hd, b'HD 600.txt', edited=2)):
        m.u.mem_write(st, bad[8:])
        expect(m.call(PSYMS['peq_state_save'], st, count=1 << 30) == 0xffffffff and m.fs[STATE] == rec, 'a record out of range is not saved and the file is kept')
    # the record of 1.9 .. 1.13 reads as the same choice and is saved in the new format; one out of its own ranges is none
    off, nan, high = pack_preset([(1, 0, 1000, 30.0, 1.0)]), [float('nan')] + [0.0] * 9, [0.0] * 9 + [12.5]
    for what, bad in (('preamp 999', pack_state_03(0, hd, b'', 2, 999, CURVES[2], mine)), ('preamp -2', pack_state_03(1, hd, b'HD 600.txt', 2, -2, CURVES[2], mine)), ('preamp 13', pack_state_03(0, hd, b'', 9, 13, mine, mine)),
                      ('a gain of 12.5 dB', pack_state_03(0, hd, b'', 9, 4, high, mine)), ('a gain that is no number', pack_state_03(0, hd, b'', 9, 4, nan, mine)), ('a bad Custom', pack_state_03(1, hd, b'HD 600.txt', 2, -1, CURVES[2], nan)),
                      ('a bad preset under a curve', pack_state_03(0, off, b'', 2, 3, CURVES[2], mine)), ('curve 10', pack_state_03(0, hd, b'', 10, 3, CURVES[2], mine)), ('mode 2', pack_state_03(2, hd, b'', 2, 3, CURVES[2], mine))):
        m.fs[STATE] = bad
        r = m.call(PSYMS['peq_state_load'], back, count=1 << 30)
        expect(r == 0 and pod_state(m, back) == tenband([0] * 10, -1, 0), f'M1PEQ03, {what}: none, so Flat with Auto')
    for what, old, want in (('a preset file, Custom kept', pack_state_03(1, hd, b'HD 600.txt', 2, -1, CURVES[2], mine), pack_state(1, hd, b'HD 600.txt', 2, graphic(mine))),
                            ('Rock at -3 dB', pack_state_03(0, hd, b'', 2, 3, CURVES[2], mine), tenband(CURVES[2], 3, 2, graphic(mine))),
                            ('Custom at -4 dB', pack_state_03(0, hd, b'', 9, 4, mine, mine), tenband(mine, 4))):
        m.fs[STATE] = old
        r = m.call(PSYMS['peq_state_load'], back, count=1 << 30)
        expect(r == 1 and pod_state(m, back) == want, f'M1PEQ03, {what}: the same choice, no tone')
        expect(m.call(PSYMS['peq_state_save'], back, count=1 << 30) == 0 and m.fs[STATE] == want, f'M1PEQ03, {what}: the next save writes M1PEQ04')
    m.fs[STATE] = rec
    # the genre table: ours equals stock's rows 4..11 in demo (V2.3: reset_user_eq 0x4d8cfc copies 12 x 10 floats from 0x74fbac)
    demo = open(os.path.join(paths.find_stock(paths.ZIP), 'rootfs', 'release', 'bin', 'demo'), 'rb').read()
    off = pod.fileoff(demo, 0x74fbac)
    table = [list(struct.unpack_from('<10f', demo, off + 40 * r)) for r in range(12)]
    expect(table[4:12] == [list(map(float, r_)) for r_ in CURVES[1:9]] and all(not any(table[r]) for r in range(4)), 'the genre gains in the test are stock\'s own table rows 4..11 (rows 0..3 are zero)')
    custom = CUSTOM_OF(rec)
    for c, want in enumerate(CURVES):
        m.u.mem_write(st, pack_state(1, hd, b'HD 600.txt', 0, custom, 35, -120)[8:])
        m.call(PSYMS['peq_set_curve'], st, c, count=1 << 30)
        expect(pod_state(m, st) == pack_state(0, custom if c == 9 else graphic(want), b'', c, custom, 35, -120),
               f'peq_set_curve({c}): {"the user\'s own bands and preamp" if c == 9 else "its ten bands, Auto"}, the file let go, Custom and the tone kept')
    m.call(PSYMS['peq_set_curve'], st, 77, count=1 << 30)
    expect(pod_state(m, st) == pack_state(0, graphic([0] * 10), b'', 0, custom, 35, -120), 'an unknown curve id becomes Flat')
    m.u.mem_write(st, rec[8:])
    m.fail.add(('rename', STATE))
    expect(m.call(PSYMS['peq_state_save'], st, count=1 << 30) == 0xffffffff and STATE_TMP not in m.fs, 'a failed rename: -1, the tmp file removed')


# ---- demo writes (peq_select / peq_commit / peq_list), hciplayer plays
def select_file(m, name):
    return m.call(PSYMS['peq_select'], m.cstr(name), m.alloc(STATE_BODY), a2=m.alloc(4), count=1 << 30)


def cross_tests(ctx):
    expect = ctx.expect
    m = demo_machine()
    m.card_mounted = True
    m.u.mem_write(pod.DATA['EQ_FLAG'][0], b'\0')
    m.setword(pod.DATA['EQ_MODE'][0], 4)
    m.folder(EQ_DIR)
    m.put(f'{EQ_DIR}/HD 600.txt', AUTOEQ)
    m.put(f'{EQ_DIR}/broken.txt', b'Filter: ON PK Fc 1000 Hz Gain 3 dB\n')
    ok = select_file(m, 'HD 600.txt')
    expect(ok == 1 and len(m.fs.get(STATE, b'')) == STATE_SIZE and NAME_OF(m.fs[STATE]) == b'HD 600.txt', 'peq_select parses and writes STATE')
    p = Player({STATE: m.fs[STATE]}); af = p.open(); p.reinit(af, 44100)
    x = tone(1024, 2, 44100)
    _, y = p.play(af, x, 44100)
    expect(near(y, model(AUTOEQ_BANDS, 44100, 2, x, 10 ** (-6.2 / 20))), 'the record peq_select writes from an AutoEQ file plays as the model of that file')
    # broken file leaves state untouched and toasts
    m.calls = []
    expect(select_file(m, 'broken.txt') == 0 and [c[1] for c in m.calls if c[0] == 'toast'] == ['Cannot read this preset'],
           'peq_select refuses an invalid preset file')
    # selecting a file keeps Custom and the tone; Custom plays again from the record alone
    tb = tenband([2.0] * 10, 3, bass=40, treble=-20)
    m = demo_machine(); m.card_mounted = True; m.u.mem_write(pod.DATA['EQ_FLAG'][0], b'\1'); m.setword(pod.DATA['EQ_MODE'][0], 4)
    m.folder(EQ_DIR); m.put(f'{EQ_DIR}/HD 600.txt', AUTOEQ); m.fs[STATE] = tb
    expect(select_file(m, 'HD 600.txt') == 1, 'peq_select over Custom')
    expect(MODE_OF(m.fs[STATE]) == (1, 9) and CUSTOM_OF(m.fs[STATE]) == PRESET_OF(tb) and TONE_OF(m.fs[STATE]) == (40, -20), 'selecting a file keeps Custom, Bass and Treble in the record')
    p = Player({STATE: m.fs[STATE]}); af = p.open(); p.reinit(af, 44100)
    t = tone_of(40, -20)
    lin = 10 ** (-6.2 / 20) * min(1, (peak(AUTOEQ_BANDS, 44100) / peak(AUTOEQ_BANDS, 44100, t)) ** 0.5)
    expect(near(p.play(af, x, 44100)[1], model(t + AUTOEQ_BANDS, 44100, 2, x, lin)), 'the player plays the file with the tone')
    st = m.alloc(STATE_BODY)
    expect(m.call(PSYMS['peq_state_load'], st, count=1 << 30) == 1, 'load back')
    m.call(PSYMS['peq_set_curve'], st, 9, count=1 << 30)
    expect(m.call(PSYMS['peq_commit'], st, count=1 << 30) == 1 and m.fs[STATE] == tb, 'back to Custom: the record is what it was')


def carry_tests(ctx):
    """Filter memory across a gapless join (patch/peq_player.c carry): two instances, the old one's uninit before the new one's open."""
    expect = ctx.expect
    bands = [(1, 1, 100, 9.0, 0.7), (1, 0, 1000, -4.0, 1.0), (1, 2, 9000, 3.0, 0.7)]
    rec = pack_state(1, pack_preset(bands, preamp=-6.0, automatic=2))
    other = pack_state(1, pack_preset([(1, 1, 100, -6.0, 0.7)], preamp=0.0, automatic=2))
    N, K = 9000, 4000
    x48 = tone(N, 2, 48000, freqs=(61.0, 997.0), amp=0.3)
    x44 = tone(N, 2, 44100, freqs=(61.0, 997.0), amp=0.3)
    cut = 2 * K

    def first(rate=48000, files=None, x=None, nch=2):
        p = Player(files if files is not None else {STATE: rec})
        af = p.open(); p.reinit(af, rate, nch=nch)
        _, y = p.play(af, (x or x48)[:cut], rate, nch=nch)
        return p, af, y

    def second(p, af, rate=48000, x=None, nch=2, gap=20, files=None, played=True):
        """The old instance goes, the next opens and plays the rest of the signal."""
        p.leave(af)
        p.clock += gap
        if files is not None: p.files.update(files)
        af2 = p.open(); r, *_ = p.reinit(af2, rate, nch=nch)
        _, y = p.play(af2, (x or x48)[cut:], rate, nch=nch)
        return af2, y

    # the reference: one instance, the signal in two blocks
    p = Player({STATE: rec}); af = p.open(); p.reinit(af, 48000)
    _, c1 = p.play(af, x48[:cut], 48000)
    _, c2 = p.play(af, x48[cut:], 48000)
    want = model(bands, 48000, 2, x48, 10 ** (-6.0 / 20))
    expect(near(c1 + c2, want), 'the continuous reference matches the model')
    zero = model(bands, 48000, 2, x48[cut:], 10 ** (-6.0 / 20))
    expect(max(abs(a - b) for a, b in zip(c2[:200], zero[:200])) > 0.02, 'the signal is one where a cold start is audible')

    # a track played to its end hands its memory to the next one: bit-exact continuation
    p, af, y1 = first(); p.ended()
    _, y2 = second(p, af)
    expect(y1 == c1 and y2 == c2, 'a gapless join continues the filter state: the second file equals one continuous run, bit for bit')

    # not at its end (a skip, a stop): the next starts from zero
    p, af, _ = first(); p.ended(0)
    _, y2 = second(p, af)
    expect(near(y2, zero), 'the track did not reach its end (a skip): the next starts from zero memory')
    p, af, _ = first()
    _, y2 = second(p, af)
    expect(near(y2, zero), 'no demuxer at all (no mpctx): the next starts from zero memory')

    # one try: a third instance starts from zero
    p, af, _ = first(); p.ended()
    af2, _ = second(p, af)
    p.ended(0); p.leave(af2); af3 = p.open(); p.reinit(af3, 48000)
    _, y3 = p.play(af3, x48[cut:], 48000)
    expect(near(y3, zero), 'the carried memory is taken once: the instance after the next starts from zero')

    # an instance that never played does not eat it (the chain rebuilt before the first block)
    p, af, _ = first(); p.ended()
    p.leave(af); p.clock += 10
    idle = p.open(); p.reinit(idle, 48000); p.leave(idle)
    af3 = p.open(); p.reinit(af3, 48000)
    _, y3 = p.play(af3, x48[cut:], 48000)
    expect(y3 == c2, 'an instance that never played leaves the carried memory for the next')

    # a rebuild before the first block (REINIT twice) still adopts
    p, af, _ = first(); p.ended(); p.leave(af)
    af2 = p.open(); p.reinit(af2, 48000); p.reinit(af2, 48000)
    _, y2 = p.play(af2, x48[cut:], 48000)
    expect(y2 == c2, 'a second REINIT before the first block keeps the carried memory for it')

    # too old: a pause, a stop, the album's end
    for gap, what in ((3000, '3 s'), (60000, 'a minute')):
        p, af, _ = first(); p.ended()
        _, y2 = second(p, af, gap=gap)
        expect(near(y2, zero), f'a join {what} later starts from zero memory')
    p, af, _ = first(); p.ended()
    _, y2 = second(p, af, gap=2900)
    expect(y2 == c2, 'a join 2.9 s later still continues')
    p, af, _ = first(); p.ended()
    _, y2 = second(p, af, gap=-5)
    expect(near(y2, zero), 'a clock that went back starts from zero memory')

    # a different rate, channel count or curve starts from zero
    p, af, _ = first(x=x44, rate=44100); p.ended()
    _, y2 = second(p, af, rate=48000)
    expect(near(y2, zero), 'a rate change (44.1 to 48 kHz) resets')
    p, af, _ = first(); p.ended()
    mono = tone(N, 1, 48000, freqs=(61.0, 997.0), amp=0.3)
    _, y2 = second(p, af, nch=1, x=mono)
    expect(near(y2, model(bands, 48000, 1, mono[cut:], 10 ** (-6.0 / 20))), 'a channel count change (stereo to mono) resets')
    p, af, _ = first(); p.ended()
    _, y2 = second(p, af, files={STATE: other})
    expect(near(y2, model([(1, 1, 100, -6.0, 0.7)], 48000, 2, x48[cut:])), 'a different preset between the files starts from zero memory')
    bandsb = [(1, 1, 100, 9.0, 0.7), (1, 0, 1000, -4.0, 1.0), (1, 2, 9000, 3.0, 0.7)]
    p, af, _ = first(); p.ended()
    _, y2 = second(p, af, files={STATE: pack_state(1, pack_preset(bandsb, preamp=-5.0, automatic=2))})
    expect(near(y2, model(bandsb, 48000, 2, x48[cut:], 10 ** (-5.0 / 20))), 'a preamp-only change counts as a different curve: zero memory')

    # a curve change after the join keeps the crossfade path, from the carried memory
    p, af, _ = first(); p.ended(); p.leave(af)
    af2 = p.open(); p.reinit(af2, 48000)
    _, ya = p.play(af2, x48[cut:cut + 400], 48000)
    p.files[STATE] = other
    p.gains(af2, [0] * 10)
    _, yb = p.play(af2, x48[cut + 400:], 48000)
    expect(ya == c2[:400], 'the join continues, then a preset change follows')
    expect(max(abs(a - b) for a, b in zip(yb[:4], c2[400:404])) < 0.005, 'the preset change after the join: the ramp starts at the old curve')
    expect(near(yb[-400:], model([(1, 1, 100, -6.0, 0.7)], 48000, 2, x48)[-400:], 5e-3), 'and ends on the new curve')

    # a preset changed before the first block is a different curve at the join: zero memory
    p, af, _ = first(); p.ended(); p.leave(af)
    af2 = p.open(); p.reinit(af2, 48000)
    p.files[STATE] = other
    p.gains(af2, [0] * 10)
    _, y2 = p.play(af2, x48[cut:], 48000)
    expect(max(abs(a - b) for a, b in zip(y2[:4], zero[:4])) < 0.005 and y2 != c2, 'a preset change between the open and the first block starts the ramp from zero memory')

    # a settled curve only: a ramp or a pending change at the end hands nothing on
    p, af, _ = first(); p.ended()
    p.files[STATE] = other; p.gains(af, [0] * 10)
    _, y2 = second(p, af, files={STATE: rec})
    expect(near(y2, zero), 'an instance with a curve change pending at its end starts the next from zero')

    # pass-through: bypass, DSD and the kill switch never carry in or out
    p, af, _ = first(); p.ended(); p.leave(af)
    p.codec(drv='dsdiff'); p.clock += 10
    afd = p.open(); p.reinit(afd, 352800, fmt=0x0a, bps=4)
    raw = bytes(range(256)) * 8
    _, out = p.play(afd, None, 352800, fmt=0x0a, raw=raw); p.leave(afd)
    expect(out == raw, 'DSD after a PCM track passes untouched')
    p.setword(MPCTX, 0); p.ended(); p.clock += 10
    af3 = p.open(); p.reinit(af3, 48000)
    _, y3 = p.play(af3, x48[cut:], 48000)
    expect(near(y3, zero), 'a DSD track between two PCM tracks drops the carried memory')
    p, af, _ = first(); p.ended(); p.leave(af)
    p.files[KILL] = b''; p.clock += 10
    afk = p.open(); r, *_ = p.reinit(afk, 48000)
    _, out = p.play(afk, x48[cut:], 48000)
    expect(out == x48[cut:], 'the kill switch passes the file untouched after a PCM track')
    del p.files[KILL]; p.leave(afk)
    af3 = p.open(); p.reinit(af3, 48000)
    _, y3 = p.play(af3, x48[cut:], 48000)
    expect(near(y3, zero), 'the kill switch drops the carried memory')
    flat = pack_state(1, pack_preset([], bypass=1))
    p, af, y1 = first(files={STATE: flat}); p.ended()
    expect(y1 == x48[:cut], 'a bypass preset leaves the first file untouched')
    _, y2 = second(p, af)
    expect(y2 == x48[cut:], 'a bypass preset leaves the next file untouched too')
    p, af, _ = first(files={STATE: flat}); p.ended(); p.leave(af)
    p.files[STATE] = rec; p.clock += 10
    af3 = p.open(); p.reinit(af3, 48000)
    _, y3 = p.play(af3, x48[cut:], 48000)
    expect(near(y3, zero), 'nothing is carried out of a bypassed track')

    # non-finite memory is not handed on
    p, af, _ = first(); p.ended()
    z = p.word(af + 16) + 40 * SLOTS   # peq_dsp.current.z: after the coefficient sets
    p.u.mem_write(z, struct.pack('<d', float('nan')))
    _, y2 = second(p, af)
    expect(near(y2, zero) and all(math.isfinite(v) for v in y2), 'a non-finite filter state is dropped, not carried')

    # the player's own memory layout the poke above relies on
    p, af, _ = first()
    live = struct.unpack('<d', bytes(p.u.mem_read(p.word(af + 16) + 40 * SLOTS + 2 * 16, 8)))[0]   # the first band's: after the tone's two slots
    expect(live != 0.0, f'the engine\'s filter memory sits {40 * SLOTS} bytes into the instance (peq_engine.c is {SLOTS} x 40 bytes)')


def retire_tests(ctx):
    expect = ctx.expect
    stock_demo = stock_demo_bytes()
    built = built_demo_bytes()
    w = lambda b, a: struct.unpack_from('<I', b, pod.fileoff(b, a))[0]
    row, stub = pod.EQ_ROW, PSYMS['pod_eq_site']
    expect(all(w(stock_demo, a) == old and (a in (row, row + 4) or w(built, a) == old) for a, old, _ in pod.EQ_PINS), 'every pinned word of the Play Settings Equalizer row is stock\'s in the stock demo and unchanged in the build (but the two edited)')
    expect(w(stock_demo, row) == 0x8f848020 and w(stock_demo, row + 4) == 0x1000ff93 and w(built, row) == pod.j(stub) and w(built, row + 4) == 0 and w(built, row + 8) == w(stock_demo, row + 8)
           and w(built, row - 4) == w(stock_demo, row - 4) and w(built, row + 12) == w(stock_demo, row + 12), 'the All Playback Settings Equalizer row @0x4a0c70: `lw a0; b navigator_to` became `j pod_eq_site; nop`, its neighbours are stock\'s')
    expect([w(built, stub + 4 * i) for i in range(6)] == [pod.jal(PSYMS['peq_open'], stub), 0, 0x3c1c0000 | pod.GP >> 16, 0x379c0000 | pod.GP & 0xffff, pod.j(pod.EQ_ROW_RESUME), 0],
           'pod_eq_site: jal peq_open, $gp set, then j 0x4a0ad0 (the click handler\'s epilogue: s0-s2, ra and the frame come from stock\'s own stack slots)')
    expect(MANIFEST['hook_eq_row'] == {'addr': row, 'target': stub}, 'the manifest lists the Equalizer row hook')
    expect(w(built, 0x4d1504) == w(stock_demo, 0x4d1504), 'the page\'s init dispatch (strcmp "playset/equalizer_page" @0x4d1504) is untouched: stock\'s page still exists, nothing opens it')


# ---- the EQ of each output (patch/peqout.c)
OUT_FILE = '/mnt/data/m1plus/playback-eq-output'
SLOT = {0: '/mnt/data/m1plus/playback-eq-headphones', 1: '/mnt/data/m1plus/playback-eq-lineout', 2: '/mnt/data/m1plus/playback-eq-usb'}
LO_BYTE = pod.DATA['LINEOUT_FLAG'][0]


def out_machine(state=None, flag=1, way=0, lo=0):
    m = demo_machine()
    m.u.mem_write(pod.DATA['EQ_FLAG'][0], bytes([flag])); m.setword(pod.DATA['EQ_MODE'][0], 4)
    if state is not None: m.fs[STATE] = state
    m.out_way = way; m.u.mem_write(LO_BYTE, bytes([lo]))
    return m


def out_set(m, way=0, lo=0): m.out_way = way; m.u.mem_write(LO_BYTE, bytes([lo]))
def out_sync(m, notify=1): m.calls = []; return m.call(PSYMS['peqout_sync'], notify, count=1 << 30)
def out_rec(m):
    r = m.fs[OUT_FILE]
    return struct.unpack_from('<4i', r, 8), r[:8]
def osent(m): return [c for c in m.calls if c[0] in ('write_int_config', 'set_equalizer_value')]
def eq_flag(m): return m.u.mem_read(pod.DATA['EQ_FLAG'][0], 1)[0]


def output_tests(ctx):
    expect = ctx.expect
    rock = tenband(CURVES[2], 3, 2)
    pop = tenband(CURVES[1], -1, 1)
    # detection: the jacks, Line Out on the jacks, USB audio (also with Line Out set), Bluetooth (the headphone EQ)
    m = out_machine(rock)
    cur = lambda: m.call(PSYMS['peqout_current'], count=1 << 20)
    expect(cur() == 0, 'jacks, Line Out off: Headphones')
    out_set(m, 0, 1); expect(cur() == 1, 'jacks with the Line Out byte set: Line Out')
    out_set(m, 2, 1); expect(cur() == 2, 'USB audio (output way 2): USB DAC, even with the Line Out byte set')
    out_set(m, 1, 0); expect(cur() == 0, 'Bluetooth (output way 1) has no EQ of its own: Headphones')
    out_set(m, 1, 1); expect(cur() == 0, 'Bluetooth with the Line Out byte set: still Headphones')

    # the first run only notes the output (the migration: the one record plays everywhere): no switch, no slot, nothing sent
    m = out_machine(rock, flag=1)
    r = out_sync(m)
    expect(r == 0 and m.fs[STATE] == rock and out_rec(m) == ((0, 1, 1, 1), b'M1PEQO1\0') and not osent(m) and not [k for k in m.fs if k.startswith('/mnt/data/m1plus/playback-eq-') and k != OUT_FILE],
           'first run on the jacks: the record and the switch stay, the output file notes Headphones with the switch on for every output, no slot is written')
    expect(m.call(PSYMS['peqout_sync'], 1, count=1 << 30) == 0 and m.fs[STATE] == rock, 'an unchanged output changes nothing')

    # to Line Out: the old output's EQ is filed, the record stays (no Line Out slot yet: it starts as what plays), the player is told
    out_set(m, 0, 1); r = out_sync(m)
    expect(r == 1 and m.fs[SLOT[0]] == rock and m.fs[STATE] == rock and out_rec(m)[0] == (1, 1, 1, 1) and SLOT[1] not in m.fs, 'to Line Out: Headphones\' EQ filed, the record unchanged (no Line Out slot), the owner is Line Out')
    expect(osent(m) == [('set_equalizer_value', 4, 1)], f'the page thread tells the player to reread ({osent(m)})')
    # an edit at Line Out (the Pop curve, Equalizer off), then back to the jacks: the Rock curve returns and the switch comes on again
    m.fs[STATE] = pop; m.u.mem_write(pod.DATA['EQ_FLAG'][0], bytes([0]))
    out_set(m, 0, 0); r = out_sync(m)
    expect(r == 1 and m.fs[STATE] == rock and m.fs[SLOT[1]] == pop and out_rec(m)[0] == (0, 1, 0, 1), 'back to Headphones: Line Out\'s Pop filed, the Rock record plays again, Line Out\'s switch kept off')
    expect(eq_flag(m) == 1 and osent(m) == [('write_int_config', 1, 'PLAYSET', 'EQFLAG'), ('set_equalizer_value', 4, 1)], f'Headphones had the switch on: stock\'s flag is set again and saved, then the player is told ({osent(m)})')
    out_set(m, 0, 1); r = out_sync(m)
    expect(r == 1 and m.fs[STATE] == pop and eq_flag(m) == 0 and osent(m) == [('write_int_config', 0, 'PLAYSET', 'EQFLAG'), ('set_equalizer_value', 4, 0)], f'Line Out again: Pop plays and the switch is off ({osent(m)})')
    # USB, then the notify flag: a track start (notify 0) swaps the record without telling the player when the switch does not change
    out_set(m, 2, 0); m.u.mem_write(pod.DATA['EQ_FLAG'][0], bytes([1])); m.fs[SLOT[2]] = rock; m.fs[STATE] = pop
    r = out_sync(m, 0)
    expect(r == 1 and m.fs[STATE] == rock and m.fs[SLOT[1]] == pop and out_rec(m)[0][0] == 2, 'to a USB DAC with a slot: Line Out\'s EQ filed, the USB slot plays')
    expect(osent(m) == [], 'no notify and the switch unchanged: the player is not sent a command from a track start or a restart')
    # Crossfeed is off on USB (patch/stereoset.c): both records are in place, then the player is told once
    CROSS, STEREO = '/mnt/data/m1plus/playback-crossfeed', '/mnt/data/m1plus/playback-stereo'
    def told(m, notify=1):
        r = out_sync(m, notify); return r, [c[2] if c[0] == 'rename' else 'seteq' for c in m.calls if c[0] == 'set_equalizer_value' or (c[0] == 'rename' and c[2] in (STATE, STEREO))]
    for on in (1, 0):
        m = out_machine(rock, flag=on); m.fs[CROSS] = b'3\n'; m.fs[SLOT[2]] = pop; out_sync(m)
        for way, want in ((2, pop), (0, rock)):
            out_set(m, way, 0); r, seen = told(m)
            expect(r == 1 and m.fs[STATE] == want and sorted(seen[:2]) == [STATE, STEREO] and seen[2:] == ['seteq'], f'Crossfeed, the Equalizer {"on" if on else "off"}, to output way {way}: one reread, after both records ({seen})')
            expect(told(m) == (0, []), 'and nothing more')
    m = out_machine(rock, flag=1); m.fs[CROSS] = b'3\n'; m.fs[SLOT[2]] = pop; out_sync(m); r = bytearray(m.fs[OUT_FILE]); struct.pack_into('<i', r, 20, 0); m.fs[OUT_FILE] = bytes(r)
    out_set(m, 2, 0); r, seen = told(m)
    expect(eq_flag(m) == 0 and sorted(seen[:2]) == [STATE, STEREO] and seen[2:] == ['seteq'], f'the switch turns off with it: still one ({seen})')
    m = out_machine(rock, flag=1); m.fs[CROSS] = b'3\n'; m.fs[SLOT[2]] = pop; out_sync(m); out_set(m, 2, 0); r, seen = told(m, 0)
    expect(r == 1 and sorted(seen) == [STATE, STEREO], f'a track start: both records, nothing sent ({seen})')
    m = out_machine(rock, flag=1); m.fs[CROSS] = b'3\n'; m.fs[SLOT[2]] = pop; out_sync(m); out_set(m, 2, 0); m.fail.add(('rename', SLOT[0])); r, seen = told(m)
    expect(r == 0 and seen == [STEREO, 'seteq'] and m.fs[STATE] == rock, f'the EQ cannot switch: Crossfeed\'s record is heard on its own ({seen})')
    m.fail.clear(); r, seen = told(m)
    expect(r == 1 and seen == [STATE, 'seteq'], f'and the EQ when it can ({seen})')
    # the kill switch: nothing
    m = out_machine(rock); out_sync(m); m.present.add(KILL); out_set(m, 0, 1)
    expect(out_sync(m) == 0 and out_rec(m)[0][0] == 0 and m.fs[STATE] == rock, 'with /mnt/mmc/m1plus-off the output is not followed')
    # a slot that cannot be written keeps the old EQ, the owner and the record, and the next call tries again
    m = out_machine(rock); out_sync(m); out_set(m, 0, 1); m.fail.add(('rename', SLOT[0]))
    expect(out_sync(m) == 0 and m.fs[STATE] == rock and out_rec(m)[0][0] == 0 and not osent(m), 'the old output\'s EQ cannot be filed: nothing changes')
    m.fail.discard(('rename', SLOT[0]))
    expect(out_sync(m) == 1 and m.fs[SLOT[0]] == rock and out_rec(m)[0][0] == 1, 'the next call tries again and switches')
    # the owner cannot be written after the new slot replaced the record: the record goes back, so no output's curve is filed under another
    m = out_machine(rock); out_sync(m); m.fs[SLOT[1]] = pop; out_set(m, 0, 1); m.fail.add(('rename', OUT_FILE))
    expect(out_sync(m) == 0 and m.fs[STATE] == rock and out_rec(m)[0][0] == 0, 'a failed owner write: the record stays Headphones\' (rolled back), the owner is Headphones')
    m.fail.discard(('rename', OUT_FILE))
    out_set(m, 0, 0); out_sync(m); out_set(m, 0, 1)
    expect(out_sync(m) == 1 and m.fs[SLOT[0]] == rock and m.fs[STATE] == pop, 'back and forth after the failure: the headphone slot still holds the headphone curve')
    # a missing or unreadable playing record is never filed over a slot
    m = out_machine(None, flag=0); out_sync(m); m.fs[SLOT[1]] = pop; out_set(m, 0, 1); r = out_sync(m)
    expect(r == 1 and SLOT[0] not in m.fs and m.fs[STATE] == pop, 'no record while on Headphones: nothing is filed, Line Out\'s slot plays')
    m = out_machine(rock); out_sync(m); m.fs[SLOT[1]] = pop; m.fs[STATE] = b'junk'; out_set(m, 0, 1); r = out_sync(m)
    expect(r == 1 and SLOT[0] not in m.fs and m.fs[STATE] == pop, 'an unreadable record is not filed over the output\'s slot either')
    # an unreadable output file is a first run
    m = out_machine(rock); m.fs[OUT_FILE] = b'junk'; out_set(m, 0, 1); r = out_sync(m)
    expect(r == 0 and out_rec(m)[0][0] == 1 and m.fs[STATE] == rock, 'a damaged output file starts again from the output playing now')

    # the hooks that run it: stock's save_start_player (patch/radio.c; mclStartPlayer's hook and the status bar's timer are in radio.py and lineout.py)
    m = out_machine(rock); out_sync(m); out_set(m, 0, 1)
    m.fs[SLOT[1]] = pop
    m.calls = []
    m.call(PSYMS['rd_save_start'], 0, count=1 << 30)
    expect(m.fs[STATE] == pop and out_rec(m)[0][0] == 1, 'save_start_player (an output changed under a track): the new output\'s EQ is in place before stock restarts the track')

    # Delete Preset clears every output's slot that names the file, and that output's switch, as it does the playing record
    filed = pack_state(1, pack_preset(AUTOEQ_BANDS, preamp=-6.2), b'HD 600.txt')
    m = out_machine(filed, flag=1); m.folder(EQ_DIR); m.put(f'{EQ_DIR}/HD 600.txt', AUTOEQ)
    out_sync(m); m.fs[SLOT[2]] = rock; out_set(m, 2, 0); out_sync(m)
    expect(m.fs[SLOT[0]] == filed and out_rec(m)[0][0] == 2 and out_rec(m)[0][1] == 1, 'setup: Headphones names the file with the switch on, USB plays Rock')
    m.calls = []; ok = m.call(PSYMS['peq_delete'], m.cstr('HD 600.txt'), count=1 << 30)
    expect(ok == 1 and m.fs[STATE] == rock and NAME_OF(m.fs[SLOT[0]]) == b'' and struct.unpack_from('<i', m.fs[SLOT[0]], 8)[0] == 0 and out_rec(m)[0][1] == 0
           and not [c for c in m.calls if c[0] == 'toast'], 'delete on USB: the headphone slot plays its last curve and its switch is off, the USB record is untouched')
    out_set(m, 0, 0); out_sync(m)
    st = m.fs[STATE]
    expect(struct.unpack_from('<i', st, 8)[0] == 0 and eq_flag(m) == 0, 'back on Headphones: the deleted preset does not return and the Equalizer stays off')
    m = out_machine(filed, flag=1); m.folder(EQ_DIR); m.put(f'{EQ_DIR}/HD 600.txt', AUTOEQ)
    out_sync(m); m.fs[SLOT[2]] = rock; out_set(m, 2, 0); out_sync(m)
    m.fail.add(('rename', SLOT[0])); m.calls = []; m.call(PSYMS['peq_delete'], m.cstr('HD 600.txt'), count=1 << 30)
    expect([c[1] for c in m.calls if c[0] == 'toast'] == ['Not saved'], 'a slot that cannot be rewritten: "Not saved"')


SECTIONS = [player_tests, carry_tests, parser_tests, cross_tests, output_tests, retire_tests]
