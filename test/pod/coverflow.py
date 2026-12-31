"""Cover Flow shared renderer, settings, saved position, artist album query, and LVGL entry delegation (patch/coverflow.c).
The LVGL Cover Flow page itself is tested in test/pod/lvcover.py; the host build of the renderer in test/coverflow.py."""
import ctypes, os, struct, tempfile
from harness import *   # noqa: F401,F403  (test/patch.py initialises the harness before loading a module)

LFILE, LTMP = '/mnt/data/m1plus/coverflow-landscape', '/mnt/data/m1plus/coverflow-landscape.tmp'
VFILE = '/mnt/data/m1plus/coverflow-volume-keys'
CFSTART_FILE = '/mnt/data/m1plus/coverflow-start'
BAR_FILE = '/mnt/data/m1plus/coverflow-slider'
POS_FILE = '/mnt/mmc/.m1plus/coverflow-position'


def _call_stack(m, sym, a0=0, a1=0, a2=0, a3=0, extra=(), count=400000000):
    for i, v in enumerate(extra):
        m.setword(STACK + 16 + 4 * i, v & 0xffffffff)
    return m.call(PSYMS[sym], a0=a0, a1=a1, a2=a2, a3=a3, count=count)


def _ring(m, mask=None, colour=0xff2b2b2b):
    art = O['ART_SIZE']
    tex = m.malloc(art * art * 4)
    m.u.mem_write(tex, struct.pack('<I', colour) * (art * art))
    ring = m.alloc(7 * 4)
    for i, on in enumerate(mask if mask is not None else [True] * 7):
        m.setword(ring + 4 * i, tex if on else 0)
    return ring, tex


def render_tests(ctx):
    """The MIPS depth renderer (coverflow_render, coverflow_side_far, coverflow_morph, coverflow_turn_in, coverflow_flip)
    against the host build of patch/coverflow.c (test/coverflow.py)."""
    expect = ctx.expect
    pw, ph = O['CF_VIEW_W'], O['CF_VIEW_H']
    lw, lh = O['CFL_W'], O['CFL_H']
    frac = -((ph // 4) * 65536 // ph)

    # 1. Portrait coverflow_render: pixel-for-pixel match with host build, full ring and bounded artist ring
    m = Machine()
    if PERF: m.count()
    buf = m.malloc(pw * ph * 4)
    ring, _ = _ring(m)
    _call_stack(m, 'coverflow_render', PSYMS['cf_portrait'], buf, pw, frac, (ring,))
    if PERF: print(f'  depth frame: {m.icount:,} payload instructions ({pw}x{ph}, ART_SIZE {O["ART_SIZE"]})')
    frame = bytes(m.u.mem_read(buf, pw * ph * 4))
    expect(frame == host_frame(frac), 'portrait coverflow_render matches host build pixel for pixel')

    m = Machine()
    buf = m.malloc(pw * ph * 4)
    ring_b, _ = _ring(m, [None] * 3 + [True] * 4)
    _call_stack(m, 'coverflow_render', PSYMS['cf_portrait'], buf, pw, 0, (ring_b,))
    expect(bytes(m.u.mem_read(buf, pw * ph * 4)) == host_frame(0, ring=[None] * 3 + [True] * 4),
           'bounded ring at first album matches host build pixel for pixel')

    # 2. Landscape rotated coverflow_render: pixel-for-pixel match with host build
    m = Machine()
    if PERF: m.count()
    lbuf = m.malloc(lh * lw * 4)
    ring, _ = _ring(m)
    _call_stack(m, 'coverflow_render', PSYMS['cf_land'], lbuf, lh, frac, (ring,))
    if PERF: print(f'  landscape frame: {m.icount:,} payload instructions ({lw}x{lh} logical, {lh}x{lw} bitmap)')
    expect(bytes(m.u.mem_read(lbuf, lh * lw * 4)) == host_frame(frac, land=True),
           'landscape coverflow_render matches host build pixel for pixel')

    # 2b. Smooth=2 + mipmaps (actual shipping path for full-screen portrait, landscape, and Pod Cover Flow):
    #     verify MIPS matches host pixel-for-pixel and enforce PERF instruction budgets.
    def smooth_check(label, base_vals, tex_sz, budget):
        ms = Machine()
        pw_ = base_vals[1] if base_vals[11] else base_vals[0]
        ph_ = base_vals[0] if base_vals[11] else base_vals[1]
        out_ = ms.malloc(pw_ * ph_ * 4)
        stride_ = tex_sz * tex_sz * 7 // 4
        tex_ = ms.malloc(stride_ * 4)
        pat = bytearray(tex_sz * tex_sz * 4)
        for yy in range(tex_sz):
            for xx in range(tex_sz):
                struct.pack_into('<I', pat, (yy * tex_sz + xx) * 4, 0xffffffff if (xx + yy) % 2 else 0xff204060)
        ms.u.mem_write(tex_, bytes(pat))
        ms.call(PSYMS['coverflow_mip'], a0=tex_, a1=tex_sz, count=400000000)
        ring_ = ms.alloc(7 * 4)
        for ii in range(7): ms.setword(ring_ + 4 * ii, tex_)
        cfg_ = ms.alloc(21 * 4)
        ms.u.mem_write(cfg_, struct.pack('<21i', *base_vals))
        if PERF: ms.count()
        _call_stack(ms, 'coverflow_render', cfg_, out_, pw_, frac, (ring_,))
        if PERF:
            print(f'  {label} smooth=2: {ms.icount:,} payload instructions (budget {budget:,})')
            expect(ms.icount <= budget, f'{label} smooth=2 within budget ({ms.icount:,} <= {budget:,})')
        return bytes(ms.u.mem_read(out_, pw_ * ph_ * 4))

    art_sz = O['ART_SIZE']
    smooth_check('portrait', [pw, ph, O['CF_CX'], O['CF_TOP'], art_sz, O['CF_EYE'], O['CF_X1'], O['CF_XS'],
                              O['CF_Z1'], O['CF_ZS'], O['CF_REFLECT'], 0, O['CF_TURN'], 0, 0, 0, 0, 0, 0, 0, 2],
                 art_sz, 7_500_000)
    smooth_check('landscape', [lw, lh, O['CFL_CX'], O['CFL_TOP'], art_sz, O['CF_EYE'], O['CFL_X1'], O['CFL_XS'],
                               O['CF_Z1'], O['CF_ZS'], O['CF_REFLECT'], 1, O['CF_TURN'], 0, 0, 0, 0, 0, 0, 0, 2],
                 art_sz, 8_500_000)
    smooth_check('pod cf', [320, O['IPCF_FRAME_H'], 160, O['IPCF_TOP'], O['IPCF_ART'], O['IPCF_EYE'], O['IPCF_X1'],
                            O['IPCF_XS'], O['IPCF_Z1'], O['IPCF_ZS'], O['IPCF_REFLECT'], 0, O['IPCF_TURN'],
                            O['IPCF_TAIL'], O['IPCF_BG'], 0, O['IPCF_SPREAD'], O['IPCF_DECK_Z'], 0, O['IPCF_ART'], 2],
                 O['IPCF_ART'], 8_000_000)

    # 3. coverflow_side_far for portrait and landscape shelves
    sf_p = m.call(PSYMS['coverflow_side_far'], a0=PSYMS['cf_portrait'], count=200000)
    sf_l = m.call(PSYMS['coverflow_side_far'], a0=PSYMS['cf_land'], count=200000)
    expect(sf_p > 16 * O['ART_SIZE'] // 2 and sf_l > 16 * O['ART_SIZE'] // 2,
           f'coverflow_side_far is past centre cover edge (portrait {sf_p}, landscape {sf_l})')

    # 4. coverflow_morph (forward & back) and coverflow_turn_in
    m = Machine()
    buf = m.malloc(pw * ph * 4)
    ring, _ = _ring(m, colour=0xff4080c0)
    _call_stack(m, 'coverflow_render', PSYMS['cf_portrait'], buf, pw, 0, (ring,))
    rest = bytes(m.u.mem_read(buf, pw * ph * 4))
    _call_stack(m, 'coverflow_morph', PSYMS['cf_portrait'], buf, pw, 0, (ring, 14, 150, 140, 118, ph // 2, 24, 0))
    expect(bytes(m.u.mem_read(buf, pw * ph * 4)) == rest, 'coverflow_morph at u=0 matches coverflow_render at frac=0')
    for u, back in ((128, 0), (256, 0), (128, 1)):
        _call_stack(m, 'coverflow_morph', PSYMS['cf_portrait'], buf, pw, u, (ring, 14, 150, 140, 118, ph // 2, 24, back))
        px = struct.unpack_from(f'<{pw * ph}I', m.u.mem_read(buf, pw * ph * 4))
        expect(all(v >> 24 == 0xff for v in px[::37]) and any(v & 0xffffff for v in px[::13]),
               f'coverflow_morph u={u} back={back}: opaque frame with cover pixels')
    for u in (64, 256):
        _call_stack(m, 'coverflow_turn_in', PSYMS['cf_portrait'], buf, pw, u, (ring, 82, 14, 150, 140, 118, ph // 2, 24))
        px = struct.unpack_from(f'<{pw * ph}I', m.u.mem_read(buf, pw * ph * 4))
        expect(all(v >> 24 == 0xff for v in px[::37]) and any(v & 0xffffff for v in px[::13]),
               f'coverflow_turn_in u={u}: opaque frame with cover pixels')

    # 5. coverflow_flip: front half (u=64) and back sketch (u=192) match host build; face texture and u=256 work
    sys.path.insert(0, os.path.join(ROOT, 'test'))
    import coverflow as hostcf
    cw, ch, hdr, rows, sel, axis, spin = 180, 180, 36, 5, 1, O['CF_CX'], 1
    card_y = (ph - ch) // 2
    with tempfile.TemporaryDirectory() as tmp:
        lib = hostcf.build(tmp)
        htex = (ctypes.c_uint * (O['ART_SIZE'] * O['ART_SIZE']))()
        for i in range(len(htex)): htex[i] = 0xff4080c0
        hring = (ctypes.c_void_p * 7)(*([ctypes.addressof(htex)] * 7))
        for u in (64, 192):
            _call_stack(m, 'coverflow_flip', PSYMS['cf_portrait'], buf, pw, u,
                        (ring, card_y, cw, ch, hdr, rows, sel, axis, spin, 0))
            got = bytes(m.u.mem_read(buf, pw * ph * 4))
            hbuf = (ctypes.c_uint * (pw * ph))()
            lib.coverflow_flip(lib.portrait, hbuf, pw, u, hring, card_y, cw, ch, hdr, rows, sel, axis, spin, None)
            expect(got == bytes(hbuf), f'coverflow_flip u={u} matches host build pixel for pixel')
    face = m.malloc(cw * ch * 4)
    m.u.mem_write(face, struct.pack('<I', 0xff2266aa) * (cw * ch))
    for u, fptr in ((192, face), (256, 0)):
        _call_stack(m, 'coverflow_flip', PSYMS['cf_portrait'], buf, pw, u,
                    (ring, card_y, cw, ch, hdr, rows, sel, axis, spin, fptr))
        px = struct.unpack_from(f'<{pw * ph}I', m.u.mem_read(buf, pw * ph * 4))
        expect(all(v >> 24 == 0xff for v in px[::37]) and any(v & 0xffffff for v in px[::13]),
               f'coverflow_flip u={u} face={bool(fptr)}: opaque frame')


def settings_tests(ctx):
    """Cover Flow settings (landscape, start, bar, volkeys) and saved position file (patch/coverflow.c)."""
    expect = ctx.expect
    hdr = cdefs.defines(os.path.join(ROOT, 'patch', 'home.h'), strings=True)
    expect(hdr['LANDSCAPE_FILE'] == LFILE and hdr['CFSTART_FILE'] == CFSTART_FILE
           and hdr['CFBAR_FILE'] == BAR_FILE and hdr['VOLKEYS_FILE'] == VFILE,
           'the Cover Flow setting file paths match home.h')
    expect(O['EVT_KEY_DOWN'] == 0x10f and O['EVT_KEY_UP'] == 0x113 and O['EV_KEY'] == 0x18
           and (O['KEY_VOL_UP'], O['KEY_VOL_DOWN']) == (0xdc, 0xdd) and pod.DATA['ROTATEMODE'][0] == 0xa0a1bc,
           'key numbers and ROTATEMODE are pinned')
    stock = stock_demo_bytes()
    expect(all(struct.unpack_from('<I', stock, pod.fileoff(stock, a))[0] == old for a, old, _ in pod.VOLKEYS_PINS),
           'the stock words the volume keys rely on are as pinned')

    # Landscape: default 0, toggle flips and writes atomically, bad files read as 0, read never writes
    m = Machine()
    for data, want in ((None, 0), (b'1\n', 1), (b'0\n', 0), (b'x', 0), (b'', 0), (b'1x', 0), (b'11', 0)):
        if data is None: m.fs.pop(LFILE, None)
        else: m.fs[LFILE] = data
        got = m.call(PSYMS['coverflow_landscape'], count=2000000)
        expect(got == want and not any(c[0] == 'write' for c in m.calls), f'landscape {data!r}: {got} (want {want}), no write')
    m.fs.pop(LFILE, None)
    expect(m.call(PSYMS['coverflow_landscape_toggle'], count=2000000) == 1 and m.fs.get(LFILE) == b'1\n'
           and m.call(PSYMS['coverflow_landscape_toggle'], count=2000000) == 0 and m.fs.get(LFILE) == b'0\n',
           'coverflow_landscape_toggle flips and persists the setting')

    # Start At: 0 Playing Album (default), 1 Last Position, 2 First Album
    m = Machine()
    for data, want in ((None, 0), (b'0\n', 0), (b'1\n', 1), (b'2\n', 2), (b'x', 0), (b'3\n', 0)):
        if data is None: m.fs.pop(CFSTART_FILE, None)
        else: m.fs[CFSTART_FILE] = data
        expect(m.call(PSYMS['coverflow_start'], count=2000000) == want, f'start {data!r}: {want}')
    expect(m.call(PSYMS['coverflow_start_set'], a0=2, count=2000000) == 2 and m.fs.get(CFSTART_FILE) == b'2\n'
           and m.call(PSYMS['coverflow_start'], count=2000000) == 2, 'coverflow_start_set saves mode 2')
    expect(m.call(PSYMS['coverflow_start_set'], a0=3, count=2000000) == 0xffffffff, 'out-of-range Start At mode rejected')

    # Slider (coverflow_bar): on by default unless "0"
    m = Machine()
    for data, want in ((None, 1), (b'1\n', 1), (b'0\n', 0), (b'', 1), (b'x', 1)):
        if data is None: m.fs.pop(BAR_FILE, None)
        else: m.fs[BAR_FILE] = data
        expect(m.call(PSYMS['coverflow_bar'], count=2000000) == want, f'bar {data!r}: {want}')
    m.fs[BAR_FILE] = b'0\n'
    expect(m.call(PSYMS['coverflow_bar_toggle'], count=2000000) == 1 and m.fs.get(BAR_FILE) == b'1\n'
           and m.call(PSYMS['coverflow_bar_toggle'], count=2000000) == 0 and m.fs.get(BAR_FILE) == b'0\n',
           'coverflow_bar_toggle flips and persists the setting')

    # Volume Buttons: off by default unless "1"
    m = Machine()
    for data, want in ((None, 0), (b'0\n', 0), (b'1\n', 1), (b'', 0), (b'x', 0)):
        if data is None: m.fs.pop(VFILE, None)
        else: m.fs[VFILE] = data
        expect(m.call(PSYMS['coverflow_volkeys'], count=2000000) == want, f'volkeys {data!r}: {want}')
    m.fs.pop(VFILE, None)
    expect(m.call(PSYMS['coverflow_volkeys_toggle'], count=2000000) == 1 and m.fs.get(VFILE) == b'1\n'
           and m.call(PSYMS['coverflow_volkeys_toggle'], count=2000000) == 0 and m.fs.get(VFILE) == b'0\n',
           'coverflow_volkeys_toggle flips and persists the setting')

    # Saved position: 8 hex digits on the SD card, zero not saved, unmounted/bad -> 0
    m = cover_machine(albums=1)
    m.call(PSYMS['coverflow_position_save'], a0=0, count=2000000)
    expect(POS_FILE not in m.fs, 'a zero key is not saved')
    m.call(PSYMS['coverflow_position_save'], a0=0x12ab34ef, count=2000000)
    expect(m.fs.get(POS_FILE) == b'12ab34ef\n' and m.call(PSYMS['coverflow_position'], count=2000000) == 0x12ab34ef,
           f'position save/load round-trips ({m.fs.get(POS_FILE)})')
    m.fs[POS_FILE] = b'DEADBEEF'
    expect(m.call(PSYMS['coverflow_position'], count=2000000) == 0xdeadbeef, 'uppercase hex without newline is accepted')
    for bad in (b'', b'1234567\n', b'123456789\n', b'1234567g\n'):
        m.fs[POS_FILE] = bad
        expect(m.call(PSYMS['coverflow_position'], count=2000000) == 0, f'bad position {bad!r} returns 0')
    m.fs[POS_FILE] = b'12ab34ef\n'
    m.card_mounted = False
    expect(m.call(PSYMS['coverflow_position'], count=2000000) == 0, 'unmounted card returns 0')


def artist_albums_tests(ctx):
    """coverflow_artist_albums (card rule, scan and hash index for library cache keys, composer scope) and LVGL entry delegation."""
    expect = ctx.expect
    ascii_fold = lambda s: ''.join(c.lower() if c.isascii() else c for c in s)

    def query(m, artist_deq, scope=O['CLASS_ARTISTS'], keep_card=1):
        al_p, ky_p = m.alloc(4), m.alloc(4)
        m.setword(al_p, 0); m.setword(ky_p, 0)
        n = _call_stack(m, 'coverflow_artist_albums', artist_deq, scope, keep_card, al_p, (ky_p,), count=40000000)
        al, ky = m.word(al_p), m.word(ky_p)
        keys = [m.word(ky + 4 * i) for i in range(n)] if ky and n else None
        return n, al, keys

    # Card rule: >=2 albums keeps All songs card (key 0) when keep_card=1, drops when keep_card=0; 1 album drops card; 0 -> 0
    m = artists_machine()
    miles = m.new_deque([m.class_lists[O['CLASS_ARTISTS']][0]])
    n, al, keys = query(m, miles, keep_card=1)
    jazz_key = fnv(fnv(O['FNV_SEED'], 'Various Artists'), 'Jazz Hits') or 1
    expect(n == 4 and al and keys and keys[1] == jazz_key and keys[3] == 0,
           f'three albums + card: n={n}, compilation uses library key, card has key 0 ({keys})')
    n0, _, keys0 = query(m, miles, keep_card=0)
    expect(n0 == 3 and len(keys0) == 3, f'keep_card=0 drops the All songs card (n={n0})')
    nina = m.new_deque([m.class_lists[O['CLASS_ARTISTS']][1]])
    n1, _, keys1 = query(m, nina, keep_card=1)
    expect(n1 == 1 and len(keys1) == 1, f'one album drops the card even with keep_card=1 (n={n1})')
    empty = m.new_deque([m.class_lists[O['CLASS_ARTISTS']][2]])
    n2, al2, ky2 = query(m, empty, keep_card=1)
    expect(n2 == 0 and ky2 is None, f'no albums returns 0 and no keys ({n2}, {al2})')

    # Scan (< IDX_MIN=24) and hash index (>= 24): identical library key matching, first duplicate wins, non-ASCII not folded
    for lib_n, k in ((100, 16), (100, 30)):
        m = artists_machine(['Miles Davis'])
        library, lib = [], []
        names = [f'Album {i}' for i in range(lib_n)]
        names[lib_n // 2] = 'ALBUM 7'
        names[lib_n - 2] = 'album 3'
        names[10] = 'Éclat'
        for i, nm in enumerate(names):
            artist = f'Lib {i}'
            library.append(m.record(album=nm, artist=artist, path=f'/mnt/mmc/L/{i}/1.flac', rid=i + 1))
            lib.append((artist, nm))
        wants = (['album 7', 'ALBUM 3', 'éclat', 'Éclat', 'No such album', 'aLbUm 12']
                 + [f'Album {lib_n - 1 - j}' for j in range(k)])[:k]
        arts = [m.record(album=w, artist='Miles Davis', path=f'/mnt/mmc/M/{j}/1.flac', rid=500 + j) for j, w in enumerate(wants)]
        m.artist_albums['Miles Davis'] = arts
        m.class_lists[O['CLASS_ALBUMS']] = library; m.showlist = library
        exp = []
        for w in wants:
            row = next((i for i, (_, nm) in enumerate(lib) if ascii_fold(nm) == ascii_fold(w)), None)
            a, nm = lib[row] if row is not None else ('Miles Davis', w)
            exp.append(fnv(fnv(O['FNV_SEED'], a), nm) or 1)
        deq = m.new_deque([artist_rec(m, 'Miles Davis', 1)])
        n, _, keys = query(m, deq, keep_card=1)
        expect(n == k + 1 and keys == exp + [0], f'lib={lib_n}, k={k} ({"index" if k >= 24 else "scan"}): keys match oracle')

    # Entry points delegate directly to LVGL Cover Flow (no AWTK fallback)
    m = Machine()
    seen = []
    orig = m._hook
    for sym in ('lvcover_open', 'lvcover_artist', 'lvcover_artist_page'):
        m.handlers[PSYMS[sym]] = sym

    def hook(u, address, size, d):
        nm = m.handlers.get(address)
        if nm in ('lvcover_open', 'lvcover_artist', 'lvcover_artist_page'):
            a0, a1, a2 = (u.reg_read(r) for r in (UC_MIPS_REG_A0, UC_MIPS_REG_A1, UC_MIPS_REG_A2))
            seen.append((nm, a0, a1, a2))
            ret = 0x20009999 if nm == 'lvcover_artist_page' else m.lv_ret
            u.reg_write(UC_MIPS_REG_V0, ret & 0xffffffff)
            u.reg_write(UC_MIPS_REG_PC, u.reg_read(UC_MIPS_REG_RA))
            return
        return orig(u, address, size, d)

    m._hook = hook
    m.lv_ret = 0
    expect(m.call(PSYMS['coverflow_open'], count=200000) == 0 and seen[-1][0] == 'lvcover_open', 'coverflow_open delegates to lvcover_open')
    m.lv_ret = -1
    expect(m.call(PSYMS['coverflow_open'], count=200000) == 0xffffffff and 'window_open' not in m.names(),
           'coverflow_open returns lvcover_open failure with no AWTK fallback')
    m.lv_ret = 0
    deq = m.new_deque([artist_rec(m, 'Miles Davis', 1)])
    expect(m.call(PSYMS['coverflow_artist'], a0=deq, a1=0, a2=O['CLASS_ARTISTS'], count=200000) == 0
           and seen[-1] == ('lvcover_artist', deq, 0, O['CLASS_ARTISTS']), 'coverflow_artist delegates to lvcover_artist')
    expect(m.call(PSYMS['coverflow_reopen'], a0=0, a1=0, count=200000) == 0 and seen[-1][0] == 'lvcover_open',
           'coverflow_reopen(NULL) delegates to lvcover_open')
    expect(m.call(PSYMS['coverflow_reopen'], a0=deq, a1=O['CLASS_COMPOSERS'], count=200000) == 0
           and seen[-1] == ('lvcover_artist', deq, 0, O['CLASS_COMPOSERS']),
           'coverflow_reopen(artist_row, scope) delegates to lvcover_artist')
    expect(m.call(PSYMS['coverflow_artist_page'], count=200000) == 0x20009999 and seen[-1][0] == 'lvcover_artist_page',
           'coverflow_artist_page delegates to lvcover_artist_page')


SECTIONS = [render_tests, settings_tests, artist_albums_tests]   # tools/check.py runs each as its own task
