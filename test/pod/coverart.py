"""Album cover extraction with our own resize (patch/covercache.c art_embedded / art_folder, patch/pccover.c pv_cover; docs/modules/covercache.md "Cover resampling"): the cache worker takes the
embedded picture (taglib_album_picture, as stock's toolsGetAlbumCover does) or the folder image (stock's choice, reproduced), decodes it at libjpeg's DCT scale (or through the streaming PNG
decoder) and writes the output size stock's resize would, by an exact area average. The compiled payload runs under Unicorn; libjpeg is the PIL mock of test/pod/pcnet.py, which decodes at the
scale it is asked and records it. Every failure must hand the same album to the stock call."""
import io, os, re, struct, zlib
from harness import *   # noqa: F401,F403  (test/patch.py initialises the harness before loading a module)

HERE = os.path.dirname(os.path.abspath(__file__))


PCN = sibling('pcnet')
ART = O['ART_SIZE']
TMP = '/tmp/.tmp_picture'
PRIV = '/tmp/.m1plus_art'
INFLIGHT = '/mnt/mmc/.m1plus/covers/.inflight'
DIR = '/mnt/mmc/Music/Album'
TRACK = f'{DIR}/song.mp3'
FLAC = f'{DIR}/song.flac'
KEY = 0x1234abcd
PANE = '/tmp/m1plus-pane.jpg'
PLAY_HI = '/tmp/m1plus-npcover.jpg'
PLAY_PRIV = '/tmp/.m1plus_play_art'
PLAY_EMB_DST = '/tmp/coverpic.jpg'
PLAY_EXT_DST = '/tmp/externpic.jpg'


class CM(PCN.NM):
    """The card machine with what the extraction reads that the podcast one does not mock: d_type in readdir (files 8, folders 4) and ftell over the file's bytes."""
    def __init__(self, *a, **kw):
        super().__init__(*a, **kw)
        self.ready = True
        self.handlers[PSYMS['home_ready']] = 'home_ready'

    def _hook(self, u, address, size, _):
        name = self.handlers.get(address, '')
        a0, a1, a2, a3 = (u.reg_read(r) for r in (UC_MIPS_REG_A0, UC_MIPS_REG_A1, UC_MIPS_REG_A2, UC_MIPS_REG_A3))
        ret = None
        if name == 'home_ready':
            ret = 1 if self.ready else 0
        elif name == 'readdir' and a0 in self.dh:
            d = self.dh[a0]
            if d[1] < len(d[0]):
                nm = d[0][d[1]]; d[1] += 1
                files = {p.rsplit('/', 1)[1] for p in self.fs}
                self.u.mem_write(self.dent, bytes(300)); self.u.mem_write(self.dent + 10, bytes([8 if nm in files else 4]) + nm.encode('latin-1') + b'\0'); ret = self.dent
            else: ret = 0
        elif name == 'fwrite' and a3 in self.fp:   # the bytes land in the card dict, so a test can read the record
            path = self.fp[a3][0]; data = bytes(u.mem_read(a0, a1 * a2)); ret = 0
            if ('fwrite', path) not in self.fail: self.fs[path] = self.fs.get(path, b'') + data; self.calls.append(('fwrite', path, data)); ret = a2
        elif name == 'ftell' and a0 in self.fp:
            ret = self.fp[a0][1]
        elif name == 'fopen' and 'w' in self.read_cstr(u.reg_read(UC_MIPS_REG_A1)) and self.read_cstr(a0).startswith('/tmp/'):   # the pane's file in RAM, written like the card's
            path = self.read_cstr(a0); self.calls.append(('fopen', path, 'wb')); self.fs[path] = b''; ret = self.alloc(4); self.fp[ret] = [path, 0]
        if ret is not None:
            u.reg_write(UC_MIPS_REG_V0, ret & 0xffffffff); u.reg_write(UC_MIPS_REG_PC, u.reg_read(UC_MIPS_REG_RA))
            return
        return super()._hook(u, address, size, _)


def machine():
    m = CM()
    m.dirs.update({'/mnt/mmc/.m1plus', '/tmp'})
    m.folder(DIR)
    m.put(TRACK, b'x')
    return m


def f32(v): return struct.unpack('<f', struct.pack('<f', v))[0]


def fit(w, h, t):
    """Stock's fit (0x5e15d8) in single precision: None when the picture is kept as it is."""
    if w >= h:
        if t < w: return t, max(1, int(f32(h / f32(f32(w) / f32(t)))))
        return (t, t) if w == t else None
    if t < h: return max(1, int(f32(w / f32(f32(h) / f32(t))))), t
    return (t, t) if h == t else None


def picture(w, h, mode='RGB', fmt='JPEG', **kw):
    """A test picture with bands, a chequer and a ring (mid frequencies: the JPEG round trip and PIL's box resize stay close to an exact area average)."""
    from PIL import Image, ImageDraw
    im = Image.new('RGB', (w, h))
    dr = ImageDraw.Draw(im)
    for x in range(0, w, 40): dr.rectangle([x, 0, x + 19, h], fill=(x * 255 // w, 255 - x * 255 // w, 128))
    for y in range(0, h, 30):
        for x in range(0, w, 30):
            if (x // 30 + y // 30) % 2: dr.rectangle([x, y, x + 14, y + 14], fill=(250, 250, 40))
    dr.ellipse([w // 4, h // 4, w * 3 // 4, h * 3 // 4], outline=(0, 0, 0), width=max(6, w // 40))
    b = io.BytesIO()
    im.convert(mode).save(b, fmt, **kw)
    return b.getvalue(), decoded(b.getvalue()).convert('RGB')   # (the reference is what the file holds, not the picture before its lossy save)


def build(m, track=None, key=KEY, mode=0):
    """The cache worker on one job, as the shared builder runs it; the cache file's bytes or None. mode 1: CC_REBUILD."""
    m.thread = None
    track = track or (FLAC if FLAC in m.fs else TRACK)
    assert m.call(PSYMS['cc_build_open'], a0=4, a1=mode, count=1 << 40) == 1
    assert m.call(PSYMS['cc_build_add'], a0=m.cstr(track), a1=key, count=1 << 40) == 1
    assert m.call(PSYMS['cc_build_start'], count=1 << 40) == 1
    try:
        m.call(m.thread[0], a0=m.thread[1], count=1 << 40)
    except Exception:
        print('PC', hex(m.u.reg_read(UC_MIPS_REG_PC)), 'RA', hex(m.u.reg_read(UC_MIPS_REG_RA)), sorted((v, k) for k, v in PSYMS.items() if v <= m.u.reg_read(UC_MIPS_REG_RA))[-2:]); raise
    calls = m.calls   # (every call() starts the log again: the worker's is the one that counts)
    m.call(PSYMS['cc_build_stop'], count=1 << 40)
    m.calls = calls
    return m.fs.get(art_file(key))


def decoded(data):
    from PIL import Image
    im = Image.open(io.BytesIO(data)); im.load()
    return im


def close_to(got, ref_im, tol=3.0):
    """The cover against PIL's box resize of the original to the same size: the mean absolute difference."""
    from PIL import ImageChops
    from PIL import Image
    ref = ref_im.resize(got.size, Image.BOX)
    small = (max(1, got.size[0] // 6), max(1, got.size[1] // 6))   # compared after a 6 : 1 reduction: hard edges move by a pixel with the DCT scale and the JPEG round trip, tones do not
    got, ref = got.convert('RGB').resize(small, Image.BOX), ref.resize(small, Image.BOX)
    px = [v for p in ImageChops.difference(got.convert('RGB'), ref).getdata() for v in p]
    return sum(px) / len(px) <= tol, f'mean {sum(px) / len(px):.2f}'


def inflight_text(key, track=TRACK):
    return f'm1plus cover 1\nkey: {key:08x}\nbuild: TAG\ntrack: {track}\nend\n'.encode()


def record(data):
    """A record's lines as (name, value) pairs; the build tag is replaced by TAG (it is the compiler's -D)."""
    lines = data.decode('latin-1').split('\n')
    assert lines[-1] == '', 'ends with a newline'
    return [('head', lines[0])] + [tuple(l.split(': ', 1)) if ': ' in l else (l, '') for l in lines[1:-1]]


def build_of(data): return re.search(rb'build: (\S+)\n', data).group(1)


def cbw(m, i): return m.word(PSYMS['cb'] + 4 * i)   # a word of the builder's state: running 4, orphan 9


def bad_file(key): return art_file(key) + '.bad'


def try_file(key): return art_file(key) + '.try'


def cbf(m, name): return build_state(m)[name]   # a field of the builder's state by name


def setcb(m, name, v): m.setword(PSYMS['cb'] + 4 * list(build_state(m)).index(name), v)


class Worker:
    """The cache worker's thread as a saved CPU context on its own stack, so a test can pause it (emu_stop from a hook), run the UI thread's poll, and resume it."""
    def __init__(self, m):
        self.m, self.done = m, False
        for r, v in ((UC_MIPS_REG_SP, STACK - 0x10000), (UC_MIPS_REG_RA, RET), (UC_MIPS_REG_T9, m.thread[0]), (UC_MIPS_REG_A0, m.thread[1]), (UC_MIPS_REG_PC, m.thread[0])):
            m.u.reg_write(r, v & 0xffffffff)
        self.ctx = m.u.context_save()

    def go(self, until=None, at_lock=None):
        """Run until the worker returns, or until `until()` holds after one of its job-state mutex releases (`at_lock()`: as it takes that mutex)."""
        m = self.m
        m.on_cb_lock = (lambda: at_lock() and m.u.emu_stop()) if at_lock else None
        m.on_cb_unlock = (lambda: until() and m.u.emu_stop()) if until else None
        m.u.context_restore(self.ctx)
        m.limit, m._icount = 1 << 40, 0
        m.u.emu_start(m.u.reg_read(UC_MIPS_REG_PC), RET)
        self.ctx, self.done = m.u.context_save(), m.u.reg_read(UC_MIPS_REG_PC) == RET
        m.on_cb_unlock = m.on_cb_lock = None


def make_flac(pics, id3=False):
    """A FLAC file with these (type, MIME type, bytes) pictures."""
    out = bytearray()
    if id3:
        body = b'\0' * 20
        sz = len(body)
        ss = bytes([(sz >> 21) & 0x7f, (sz >> 14) & 0x7f, (sz >> 7) & 0x7f, sz & 0x7f])
        out += b'ID3\x03\x00\x00' + ss + body
    out += b'fLaC'
    blocks = [(0, bytes(34))]   # STREAMINFO
    for ptype, mime, raw in pics:
        mb = mime.encode('ascii')
        blk = struct.pack('>II', ptype, len(mb)) + mb + struct.pack('>IIIIII', 0, 0, 0, 0, 0, len(raw)) + raw
        blocks.append((6, blk))
    for i, (btype, payload) in enumerate(blocks):
        hdr = (0x80 if i == len(blocks) - 1 else 0) | (btype & 0x7f)
        out += bytes([hdr, (len(payload) >> 16) & 0xff, (len(payload) >> 8) & 0xff, len(payload) & 0xff]) + payload
    return bytes(out)


def solid_pic(w, h, rgb, fmt='JPEG'):
    from PIL import Image
    b = io.BytesIO()
    Image.new('RGB', (w, h), rgb).save(b, fmt)
    return b.getvalue()


def progressive():
    """A progressive JPEG over PV_COVER_PROGRESSIVE_PX."""
    from PIL import Image
    b = io.BytesIO(); Image.new('RGB', (2300, 1900), (90, 60, 30)).save(b, 'JPEG', progressive=True)
    return b.getvalue()


def play_extract(m, src=2, px=264, track=TRACK, ready=True):
    """Run hook 59 (cc_play_embedded for src=2, cc_play_folder for src=3) as parseplaycover_thd calls it (mutex held)."""
    dst = PLAY_EMB_DST if src == 2 else PLAY_EXT_DST
    m.ready = ready
    fn = PSYMS['cc_play_embedded'] if src == 2 else PSYMS['cc_play_folder']
    r = m.call(fn, a0=m.cstr(track), a1=m.cstr(dst), a2=px, a3=px, count=1 << 40)
    calls = list(m.calls)
    m.setword(pod.DATA['COVER_SRC'][0], src if r == 1 else 4)
    m.u.mem_write(pod.DATA['COVER_PARSED'][0], track.encode() + b'\0')
    m.calls = calls
    return r, dst


def stock_calls(m): return [c[0] for c in m.calls if c[0] in ('toolsGetAlbumCover', 'toolsGetExternCover')]


def extraction_tests(ctx):
    expect = ctx.expect
    lock = pod.DATA['PARSE_COVER_MUTEX'][0]

    # 1. An embedded JPEG: taglib asked as stock asks it, the picture read from /tmp/.tmp_picture (and removed), decoded at the smallest DCT scale that keeps both sides, written at stock's size
    #    and quality under parse_cover_mutex; no stock art call; the file named for the new sampling (r), the old name never written.
    data, im = picture(1500, 1000)
    m = machine(); m.taglib_kind, m.taglib_data = 2, data
    out = build(m)
    expect(out is not None and decoded(out).size == fit(750, 500, ART) == (ART, 112), f'a 1500 x 1000 cover is written at stock\'s size (168 x 112): {decoded(out).size if out else None}')
    expect(('scale', 8, (188, 125)) in m.jlog and ('encoded', (ART, 112), 90) in m.jlog, f'decoded at 1/8 (188 x 125 still has both sides), encoded at quality 90 ({[e for e in m.jlog if isinstance(e, tuple)]})')
    expect(('taglib_album_picture', TRACK, art_file(KEY) + '.tmp', 0x100000, 0x600000) in m.calls, 'taglib_album_picture is called as toolsGetAlbumCover calls it')
    expect(not stock_calls(m), 'no stock art call when ours succeeds')
    seq = [c[0] for c in m.calls if c[0] in ('lock', 'taglib_album_picture', 'unlink', 'rename', 'unlock')]
    expect(seq[:4] == ['lock', 'taglib_album_picture', 'rename', 'unlock'] and ('lock', lock) in m.calls and seq[-1] == 'rename',
           f'taglib and the move of /tmp/.tmp_picture happen under parse_cover_mutex, the decode after it ({seq})')
    expect(TMP not in m.fs and art_file(KEY) in m.fs and art_file(KEY).replace('/s', '/r') not in m.fs, 'the temporary picture is gone; the file has the s name, the old name is not written')
    ok, why = close_to(decoded(out), im, 6.0)
    expect(ok, f'the cover is the area average of the picture, near PIL\'s box resize ({why})')
    expect(m.jlog.count('create_decompress') == m.jlog.count('destroy_decompress') == 1 and m.jlog.count('create_compress') == m.jlog.count('destroy_compress') == 1, 'every libjpeg object is destroyed')

    # 2. The other shapes: portrait, square (the scale keeps both sides), a gray one (stock always takes its scaled path), a picture over 4096 on a side, progressive.
    for w, h, kw, den, what in ((800, 1200, {}, 4, 'portrait'), (600, 600, {}, 2, 'square 600'), (1024, 1024, {}, 4, '1024 square (stock decodes it whole)'), (3000, 2000, {}, 8, '3000 x 2000'),
                                (1500, 1500, {'progressive': True}, 8, 'progressive')):
        data, im = picture(w, h, **kw)
        m = machine(); m.taglib_kind, m.taglib_data = 2, data
        out = build(m)
        sw, sh = ((w + 1) // 2, (h + 1) // 2) if max(w, h) > 1024 and max(w, h) <= 2048 else (w, h)
        sw, sh = ((w + 3) // 4, (h + 3) // 4) if 2048 < max(w, h) <= 4096 else (sw, sh)
        want = fit(sw, sh, ART)
        expect(out is not None and decoded(out).size == want, f'{what}: written at stock\'s size {want} ({decoded(out).size if out else None})')
        expect([e for e in m.jlog if isinstance(e, tuple) and e[0] == 'scale'][0][1] == den, f'{what}: DCT scale 1/{den} ({[e for e in m.jlog if isinstance(e, tuple) and e[0] == "scale"]})')
        if out: ok, why = close_to(decoded(out), im, 6.0); expect(ok, f'{what}: close to the box resize ({why})')
    data, im = picture(900, 700, mode='L')
    m = machine(); m.taglib_kind, m.taglib_data = 2, data
    out = build(m)
    expect(out is not None and decoded(out).size == fit(450, 350, ART) and decoded(out).mode == 'RGB', f'a gray JPEG: stock\'s size from its 1/2 decode, written as colour ({decoded(out).size if out else None})')

    # 3. Stock's quirk: a picture exactly as wide as the request and shorter is stretched to a square; one smaller than the request is not touched (stock copies it): the stock call runs.
    data, im = picture(ART, 100)
    m = machine(); m.taglib_kind, m.taglib_data = 2, data
    out = build(m)
    expect(out is not None and decoded(out).size == (ART, ART) and not stock_calls(m), 'a picture exactly 168 wide and 100 tall is stretched to 168 x 168, as stock does')
    for w, h in ((150, 150), (100, 167), (167, 100)):
        data, im = picture(w, h)
        m = machine(); m.taglib_kind, m.taglib_data, m.album_cover = 2, data, 1
        build(m)
        expect(stock_calls(m) == ['toolsGetAlbumCover'] and 'create_compress' not in m.jlog, f'a {w} x {h} picture is stock\'s (it keeps it as it is): the stock call, no encoder of ours')

    # 4. PNG: embedded (kind 1), the streaming decoder, the same size rule; an interlaced PNG is stock's
    data, im = picture(420, 300, fmt='PNG')
    m = machine(); m.taglib_kind, m.taglib_data = 1, data
    out = build(m)
    expect(out is not None and decoded(out).size == fit(420, 300, ART) and 'create_decompress' not in m.jlog and not stock_calls(m), f'an embedded PNG is shrunk through the streaming decoder ({decoded(out).size if out else None})')
    if out: ok, why = close_to(decoded(out), im, 6.0); expect(ok, f'the PNG cover is close to the box resize ({why})')
    from PIL import Image
    il = io.BytesIO(); Image.new('RGB', (300, 300), (9, 9, 9)).save(il, 'PNG'); il = bytearray(il.getvalue())
    il[28] = 1   # IHDR interlace method: Adam7 (the data is then not decodable in one pass, whatever it holds; the CRC is not checked first)
    il[29:33] = struct.pack('>I', zlib.crc32(bytes(il[12:29])))
    m = machine(); m.taglib_kind, m.taglib_data, m.album_cover = 1, bytes(il), 1
    build(m)
    expect(stock_calls(m) == ['toolsGetAlbumCover'], 'an interlaced PNG is stock\'s')

    # 5. Every failure is stock's: a truncated JPEG, libjpeg failing at a stage, the output file refused, a picture taglib reports but did not save.
    data, im = picture(1200, 800)
    cases = (('a truncated JPEG', dict(data=data[:6000]), {}), ('libjpeg failing at the header', dict(), {'jfail': {'read_header'}}), ('libjpeg failing at a row', dict(), {'jfail': {'read:20'}}),
             ('a refused output file', dict(), {'refuse': True}), ('a write error', dict(), {'jfail': {'write:5'}}), ('no saved picture', dict(data=None), {}), ('garbage', dict(data=b'\xff\xd8\xff\xe0' + b'\0' * 100), {}))
    for what, over, opt in cases:
        m = machine(); m.taglib_kind, m.album_cover = 2, 1
        m.taglib_data = over.get('data', data) if 'data' in over else data
        m.jinit(); m.jfail = opt.get('jfail', set())
        if opt.get('refuse'): m.fail.add(('fopen', art_file(KEY) + '.tmp'))
        out = build(m)
        expect(stock_calls(m)[:1] == ['toolsGetAlbumCover'] and m.jlog.count('create_decompress') == m.jlog.count('destroy_decompress') and m.jlog.count('create_compress') == m.jlog.count('destroy_compress'),
               f'{what}: the stock call is made, every libjpeg object destroyed ({stock_calls(m)})')
        expect(TMP not in m.fs and not [p for p in m.fs if p.endswith('.tmp')] or what == 'a refused output file', f'{what}: no temporary file left behind')

    # 6. No embedded picture: taglib says 0, stock's embedded call is not made (it would ask taglib again); the folder is looked at.
    data, im = picture(900, 900)
    m = machine(); m.taglib_kind = 0; m.extern_cover = 1
    build(m)
    expect(stock_calls(m) == ['toolsGetExternCover'] and any(c[0] == 'opendir' and c[1] == DIR for c in m.calls), 'no embedded art: the folder is scanned, stock\'s folder call follows an empty folder, stock\'s embedded call is skipped')
    sq, sq_im = picture(800, 800)        # (168, 168)
    wd, wd_im = picture(700, 500)        # (168, 120)
    tl, tl_im = picture(500, 700)        # (120, 168)
    pn, pn_im = picture(640, 480, fmt='PNG')   # (168, 126)
    sizes = {'sq': fit(800, 800, ART), 'wd': fit(700, 500, ART), 'tl': fit(500, 700, ART), 'pn': fit(640, 480, ART)}

    def folder(files, **kw):
        m = machine(); m.taglib_kind = 0
        for k, v in kw.items(): setattr(m, k, v)
        for name, data in files.items(): m.put(f'{DIR}/{name}', data)
        out = build(m)
        return m, (decoded(out).size if out else None)

    # stock's order: <track>.jpeg, .jpg, .png, cover.jpeg, .jpg, .png, folder.jpeg, .jpg, .png (the later of its nine names goes to the front last), then the rest in readdir order
    m, got = folder({'cover.jpg': sq, 'folder.jpg': wd})
    expect(got == sizes['sq'] and not stock_calls(m), f'cover.jpg before folder.jpg ({got})')
    m, got = folder({'folder.jpg': wd, 'folder.png': pn})
    expect(got == sizes['wd'], f'folder.jpg before folder.png ({got})')
    m, got = folder({'cover.png': pn, 'folder.jpeg': tl})
    expect(got == sizes['pn'], f'cover.png before folder.jpeg ({got})')
    m, got = folder({'song.jpg': tl, 'cover.jpg': sq, 'folder.jpg': wd})
    expect(got == sizes['tl'], f'a picture named for the track (song.jpg) comes first ({got})')
    m, got = folder({'SONG.JPEG': wd, 'song.png': tl})
    expect(got == sizes['wd'], f'.jpeg of the track name before its .png, any case ({got})')
    m, got = folder({'Cover.JPG': wd, 'back.jpg': sq})
    expect(got == sizes['wd'], f'names match in any case ({got})')
    m, got = folder({'zzz.jpg': sq, 'aaa.png': pn})
    expect(got == sizes['pn'], f'no known name: readdir order ({got})')
    m, got = folder({'notes.txt': b'x', 'cover.jpg.bak': sq, 'thumb.gif': sq, 'a.jpg': tl})
    expect(got == sizes['tl'], f'only .jpg, .jpeg and .png files count ({got})')
    m = machine(); m.taglib_kind = 0; m.put(f'{DIR}/cover.jpg/inner', b'x'); m.put(f'{DIR}/folder.jpg', wd)
    out = build(m)
    expect(out is not None and decoded(out).size == sizes['wd'], 'a folder named cover.jpg is not a picture (d_type)')
    # stock's file size limits (0x5efabc, 0x5efb68): a JPEG over 6 MiB and a PNG over 1 MiB are skipped; the next one is used
    big = sq + b'\0' * (0x600001 - len(sq)); bigpng = pn + b'\0' * (0x100001 - len(pn))
    m, got = folder({'cover.jpg': big, 'folder.jpg': wd})
    expect(got == sizes['wd'], f'a JPEG file over 6 MiB is skipped like stock does ({got})')
    m, got = folder({'cover.png': bigpng, 'folder.jpg': wd})
    expect(got == sizes['wd'], f'a PNG file over 1 MiB is skipped like stock does ({got})')
    m, got = folder({'cover.jpg': big}, extern_cover=1)
    expect(got is None and stock_calls(m) == ['toolsGetExternCover'], 'nothing usable: stock\'s folder call')
    m, got = folder({'cover.jpg': b'\xff\xd8\xff\xe0garbage' * 20, 'folder.jpg': wd})
    expect(got == sizes['wd'] and not stock_calls(m), f'a file that is not a picture (no frame header) is passed over, as stock does ({got})')
    m, got = folder({'cover.jpg': sq[:3000], 'folder.jpg': wd})
    expect(stock_calls(m) == ['toolsGetExternCover'], 'a candidate whose header reads but does not decode: stock\'s folder call walks the folder itself')
    m, got = folder({'cover.jpg': picture(120, 90)[0]}, extern_cover=1)
    expect(stock_calls(m) == ['toolsGetExternCover'] and 'create_compress' not in m.jlog, 'a folder picture smaller than the cover is stock\'s (it keeps it as it is)')

    # 7. Both art kinds in one album: the embedded picture wins, the folder is not looked at.
    m = machine(); m.taglib_kind, m.taglib_data = 2, picture(900, 900)[0]; m.put(f'{DIR}/cover.jpg', wd)
    out = build(m)
    expect(decoded(out).size == (ART, ART) and not [c for c in m.calls if c[0] == 'opendir'], 'an album with embedded art does not look at its folder')

    # 8. The transient extraction of the Pod's cover pane (cc_build_add_file, 264 px): the same path at the larger size, kept only when the picture reaches it.
    dst = PANE

    def pane(w, h, px=264):
        m = machine(); m.taglib_kind, m.taglib_data = 2, picture(w, h)[0]
        m.thread = None
        assert m.call(PSYMS['cc_build_open'], a0=1, a1=0, count=1 << 40) == 1
        assert m.call(PSYMS['cc_build_add_file'], a0=m.cstr(TRACK), a1=m.cstr(dst), a2=px, count=1 << 40) == 1
        assert m.call(PSYMS['cc_build_start'], count=1 << 40) == 1
        m.call(m.thread[0], a0=m.thread[1], count=1 << 40); calls = m.calls; m.call(PSYMS['cc_build_stop'], count=1 << 40); m.calls = calls
        return m
    m = pane(1000, 700)
    expect(dst in m.fs and decoded(m.fs[dst]).size == fit(1000, 700, 264) and ('encoded', fit(1000, 700, 264), 90) in m.jlog, f'the pane\'s picture is 264 px by the same path ({decoded(m.fs[dst]).size if dst in m.fs else None})')
    m = pane(200, 200)
    expect(dst not in m.fs, 'a source under 264 px is not kept')
    m = machine(); m.taglib_kind, m.taglib_data = 2, picture(1000, 700)[0]; m.thread = None
    m.on_unlock = lambda: m.setword(PSYMS['cb'] + 4 * 7, 1)   # the pane went (and removed its file) while the picture was being shrunk
    assert m.call(PSYMS['cc_build_open'], a0=1, a1=0, count=1 << 40) == 1
    assert m.call(PSYMS['cc_build_add_file'], a0=m.cstr(TRACK), a1=m.cstr(dst), a2=264, count=1 << 40) == 1
    assert m.call(PSYMS['cc_build_start'], count=1 << 40) == 1
    m.call(m.thread[0], a0=m.thread[1], count=1 << 40)
    expect(dst not in m.fs and dst + '.tmp' not in m.fs and ('rename', dst + '.tmp', dst) not in m.calls, 'a pane job cancelled after the extraction publishes nothing')
    m = pane(264, 198, px=264)
    expect(dst in m.fs and decoded(m.fs[dst]).size == (264, 264) == fit(264, 198, 264), 'the pane\'s request (cc_build_add_file) keeps stock\'s square fit at exactly 264: unchanged')
    m = pane(320, 240, px=320)
    expect(dst in m.fs and decoded(m.fs[dst]).size == (320, 320), 'and cc_build_add_file at 320 still stretches 320 x 240 as stock does')

    # 9. A progressive JPEG over 4 MP (libjpeg keeps all its coefficients) is refused: no art, and stock is not asked, embedded or in the folder.
    from PIL import Image
    prog = progressive()
    m = machine(); m.taglib_kind, m.taglib_data, m.album_cover = 2, prog, 1
    out = build(m)
    expect('toolsGetAlbumCover' not in stock_calls(m) and not m.jlog and out == b'', f'an embedded progressive 2300 x 1900 is refused: no stock embedded call, an empty marker ({stock_calls(m)})')
    pb = io.BytesIO(); Image.new('RGB', (8300, 200), (90, 60, 30)).save(pb, 'JPEG', progressive=True)
    m = machine(); m.taglib_kind, m.taglib_data, m.album_cover = 2, pb.getvalue(), 1
    out = build(m)
    expect('toolsGetAlbumCover' not in stock_calls(m) and not m.jlog and out == b'', 'a progressive cover over 8192 on a side is refused too, not handed to stock')
    m = machine(); m.taglib_kind, m.taglib_data, m.album_cover = 2, None, 1; m.fs['/tmp/.m1plus_art'] = picture(900, 900)[0]
    build(m)
    expect(stock_calls(m) == ['toolsGetAlbumCover'] and not m.jlog and '/tmp/.m1plus_art' not in m.fs, 'a stale private copy is removed, not shrunk when the handoff fails')
    m, got = folder({'cover.jpg': prog}, extern_cover=1)
    expect(not stock_calls(m) and not m.jlog and got is None, 'a progressive folder picture over 4 MP is refused: no stock call')

    # 10. The lock: only taglib_album_picture (its file moved to a private name) is under it; our resize, the folder's included, runs outside; stock's calls take it themselves.
    data, im = picture(900, 900)
    m = machine(); m.taglib_kind, m.taglib_data = 2, data
    build(m)
    seq = [c for c in m.calls if c[0] in ('lock', 'taglib_album_picture', 'rename', 'unlock', 'fopen') and (c[0] != 'rename' or c[1] == TMP) and (c[0] != 'fopen' or c[1] == PRIV)]
    expect(seq[:5] == [('lock', lock), seq[1], ('rename', TMP, PRIV), ('unlock', lock), ('fopen', PRIV, 'rb')] and seq[1][0] == 'taglib_album_picture',
           f'taglib and the move of /tmp/.tmp_picture are under the lock; the private copy is opened after the unlock ({seq})')
    expect(PRIV not in m.fs and TMP not in m.fs, 'the private copy is removed')
    m = machine(); m.taglib_kind = 0
    m.put(f'{DIR}/cover.jpg', picture(700, 500)[0])
    build(m)
    expect(sum(1 for c in m.calls if c[0] == 'lock') == 1 and not stock_calls(m), 'a folder picture is shrunk outside the lock (the only lock is taglib\'s)')
    m = machine(); m.taglib_kind = 0; m.extern_cover = 1
    build(m)
    expect(sum(1 for c in m.calls if c[0] == 'lock') == 2 and stock_calls(m) == ['toolsGetExternCover'], 'stock\'s folder call takes the lock itself')
    m = machine(); m.taglib_kind, m.taglib_data, m.album_cover = 2, picture(150, 150)[0], 1
    held = []
    m.on_lock = lambda: held.append(len([c for c in m.calls if c[0] == 'lock']))
    build(m)
    expect(stock_calls(m) == ['toolsGetAlbumCover'] and held == [1, 2], f'stock\'s embedded call runs under a second lock ({held})')
    m = machine(); m.taglib_kind, m.taglib_data = 2, data
    m.on_lock = lambda: m.setword(PSYMS['cb'] + 4 * 7, 1)   # cancelled while waiting for the lock
    out = build(m)
    expect(out is None and not [c for c in m.calls if c[0] in ('taglib_album_picture', 'fopen') and c[1] != INFLIGHT] and not stock_calls(m), 'cancelled while waiting: no extraction, no marker')

    # 11. The in-flight marker: written before the extraction (the key), gone after; a leftover one makes its key bad; .bad keeps CC_MISSING from queueing it and CC_REBUILD retries once.
    m = machine(); m.taglib_kind, m.taglib_data = 2, data
    seen = []
    m.on_lock = lambda: seen.append(INFLIGHT in m.fs)
    build(m)
    order = [c[0] for c in m.calls]
    wr = [c for c in m.calls if c[0] == 'fwrite']
    expect(len(wr) == 1 and wr[0][1] == INFLIGHT and wr[0][2].replace(build_of(wr[0][2]), b'TAG') == inflight_text(KEY) and not seen[0] and order.index('lock') < order.index('fwrite') < order.index('taglib_album_picture') and INFLIGHT not in m.fs and bad_file(KEY) not in m.fs,
           f'ART_DIR/.inflight is a one-write text record (header, key, build, track, end) from the moment the lock is held until the job is done; no .bad ({wr})')
    m = machine(); m.fs[INFLIGHT] = inflight_text(KEY)
    assert m.call(PSYMS['cc_build_open'], a0=4, a1=0, count=1 << 40) == 1
    expect(try_file(KEY) in m.fs and bad_file(KEY) not in m.fs and INFLIGHT not in m.fs, 'one leftover .inflight (a power-off) is a strike (.try), not a .bad')
    m.call(PSYMS['cc_build_stop'], count=1 << 40)
    m.fs[INFLIGHT] = inflight_text(KEY)
    assert m.call(PSYMS['cc_build_open'], a0=4, a1=0, count=1 << 40) == 1
    bad = m.fs.get(bad_file(KEY), b'')
    expect(bad.replace(build_of(bad), b'TAG') == f'm1plus cover 1\nkey: {KEY:08x}\nbuild: TAG\nresult: interrupted twice\nphase: unknown\ntrack: {TRACK}\nend\n'.encode() and try_file(KEY) not in m.fs and INFLIGHT not in m.fs,
           f'a second one for the same key is a .bad record for it: interrupted twice, phase unknown, the track ({bad})')
    m.call(PSYMS['cc_build_stop'], count=1 << 40)
    m = machine(); m.fs[try_file(KEY)] = b''; m.taglib_kind, m.taglib_data = 2, data
    build(m)
    expect(try_file(KEY) not in m.fs, 'a finished job for the key clears its strike')
    m = machine(); m.fs[try_file(KEY)] = b''; m.fs[INFLIGHT] = inflight_text(KEY)
    m.call(PSYMS['cc_build_open'], a0=4, a1=0, count=1 << 40); m.call(PSYMS['cc_build_stop'], count=1 << 40)
    m.fs[INFLIGHT] = inflight_text(KEY + 1); m.call(PSYMS['cc_build_open'], a0=4, a1=0, count=1 << 40)
    expect(try_file(KEY + 1) in m.fs and bad_file(KEY + 1) not in m.fs, 'another key starts its own strike')
    m.call(PSYMS['cc_build_stop'], count=1 << 40)
    m = machine(); m.fs[INFLIGHT] = inflight_text(KEY); m.fs[try_file(KEY)] = b''
    assert m.call(PSYMS['cc_build_open'], a0=4, a1=0, count=1 << 40) == 1
    expect(m.call(PSYMS['cc_build_add'], a0=m.cstr(TRACK), a1=KEY, count=1 << 40) == 0 and m.call(PSYMS['cc_build_add'], a0=m.cstr(TRACK), a1=KEY + 1, count=1 << 40) == 1, 'CC_MISSING skips the bad key and queues another')
    m.call(PSYMS['cc_build_stop'], count=1 << 40)
    assert m.call(PSYMS['cc_build_open'], a0=4, a1=1, count=1 << 40) == 1
    expect(m.call(PSYMS['cc_build_add'], a0=m.cstr(TRACK), a1=KEY, count=1 << 40) == 0 and bad_file(KEY) in m.fs, 'CC_REBUILD skips it too and leaves the .bad')
    m.call(PSYMS['cc_build_stop'], count=1 << 40)
    m.fs[bad_file(KEY + 1)] = b''; m.fs[art_file(KEY)] = b'x'
    m.dirs.add(art_file(KEY).rsplit('/', 1)[0])
    m.call(PSYMS['cc_clear_bad'], count=1 << 40)
    expect(bad_file(KEY) not in m.fs and bad_file(KEY + 1) not in m.fs and art_file(KEY) in m.fs, 'a Rebuild Covers request clears every .bad (and only those): one more try each')
    m = machine(); m.fs[INFLIGHT] = inflight_text(KEY); m.fs[try_file(KEY)] = b''
    assert m.call(PSYMS['cc_build_open'], a0=4, a1=1, count=1 << 40) == 1
    expect(m.call(PSYMS['cc_build_add'], a0=m.cstr(TRACK), a1=KEY, count=1 << 40) == 0 and bad_file(KEY) in m.fs and m.call(PSYMS['cc_build_add'], a0=m.cstr(TRACK), a1=KEY + 1, count=1 << 40) == 1,
           'a CC_REBUILD resumed after the hang (the request file survived the reboot) leaves the recovered .bad alone')
    m.call(PSYMS['cc_build_stop'], count=1 << 40)
    m = machine(); m.fs[INFLIGHT] = inflight_text(KEY); m.fs[try_file(KEY)] = b''; m.fail.add(('fopen', bad_file(KEY)))
    m.call(PSYMS['cc_build_open'], a0=4, a1=0, count=1 << 40)
    expect(INFLIGHT in m.fs, 'a .bad that could not be written keeps the .inflight for the next run')
    m.call(PSYMS['cc_build_stop'], count=1 << 40)

    # 12. A stalled worker: no progress for CC_STALL_MS (10 s, time_now_ms) while polled stops the set and orphans the worker without touching the card; the job is marked bad then
    # (its .inflight goes); the pages see the set as finished; progress restarts the wait; the wall clock is not used.
    def started(m, n=2):
        m.thread = None
        assert m.call(PSYMS['cc_build_open'], a0=4, a1=0, count=1 << 40) == 1
        for k in range(n): assert m.call(PSYMS['cc_build_add'], a0=m.cstr(TRACK), a1=KEY + k, count=1 << 40) == 1
        assert m.call(PSYMS['cc_build_start'], count=1 << 40) == 1
    def poll(m): return m.call(PSYMS['cc_build_done'], count=1 << 40)
    m = machine(); m.clock = 1000; started(m)
    m.clock += 9000; poll(m)
    expect(cbw(m, 4) == 1, 'nine seconds without progress: still running')
    m.setword(PSYMS['cb'] + 4 * 5, 1)   # the first job finished
    m.clock += 9000; poll(m); m.clock += 9000; poll(m)
    expect(cbw(m, 4) == 1, 'progress restarts the wait')
    m.fs[INFLIGHT] = inflight_text(KEY + 1); m.calls.clear()
    m.setword(PSYMS['cb'] + 4 * 13, KEY + 1); m.setword(PSYMS['cb'] + 4 * 15, 1)   # the second job holds the lock (cur, began)
    m.clock += 1000; m.wall += 7200; done = poll(m)
    expect(cbw(m, 4) == 0 and cbw(m, 0) and cbw(m, 9) == 1 and 'pthread_join' not in [c[0] for c in m.calls] and 'rename' not in [c[0] for c in m.calls],
           'ten seconds without progress: the set is stopped and the worker orphaned (not joined); a wall-clock step is no stall')
    expect(done == 2 and m.call(PSYMS['cc_build_open'], a0=4, a1=0, count=1 << 40) == 0, 'a stalled set reads as finished (done = total); the next open is refused while the worker is out')
    expect(bad_file(KEY + 1) in m.fs and bad_file(KEY) not in m.fs and INFLIGHT not in m.fs, 'the worker never returned, yet the stalled job is .bad and its .inflight gone (no strike at the next boot)')
    m.clock += 10000
    expect(m.call(PSYMS['cc_build_open'], a0=4, a1=0, count=1 << 40) == 0, 'the orphan still holds the set')
    m.call(m.thread[0], a0=m.thread[1], count=1 << 40)   # it comes back: cancelled, exits
    expect(bad_file(KEY + 1) in m.fs and INFLIGHT not in m.fs, 'and its return changes nothing')
    expect(poll(m) == 0 and not cbw(m, 9), 'the next poll joins and frees the set: done = total = 0, the pages end')
    expect(m.call(PSYMS['cc_build_stalled'], count=1 << 40) == 1, 'the set still reads as stalled after it is freed')
    for mode in (2, 0):   # other sets opened and freed between the stall and the resume
        assert m.call(PSYMS['cc_build_open'], a0=4, a1=mode, count=1 << 40) == 1
        m.call(PSYMS['cc_build_stop'], count=1 << 40)
    assert m.call(PSYMS['cc_build_open'], a0=4, a1=1, count=1 << 40) == 1
    expect(m.call(PSYMS['cc_build_stalled'], count=1 << 40) == 0, 'until the next open')
    expect(m.call(PSYMS['cc_build_add'], a0=m.cstr(TRACK), a1=KEY + 1, count=1 << 40) == 0 and m.call(PSYMS['cc_build_add'], a0=m.cstr(TRACK), a1=KEY, count=1 << 40) == 1,
           'the rebuild that resumes skips only the hung album (its .bad persists), whatever sets were opened in between')
    m.call(PSYMS['cc_build_stop'], count=1 << 40)
    expect(m.call(PSYMS['cc_build_open'], a0=4, a1=0, count=1 << 40) == 1, 'and a new set may open')
    m = machine(); m.clock = 1000; started(m, 1); m.clock += 10000; poll(m)
    m.call(m.thread[0], a0=m.thread[1], count=1 << 40)   # the job only waited for the lock (began = 0)
    expect(bad_file(KEY) not in m.fs and INFLIGHT not in m.fs and not [c for c in m.calls if c[0] == 'taglib_album_picture'], 'a stalled job that never got the lock is not marked bad')
    m = machine(); m.clock = 1000; started(m, 1); m.clock += 10000; poll(m)
    expect(m.call(PSYMS['cc_build_orphan'], count=1 << 40) == 1, 'just orphaned: callers retry')
    m.clock += 10000
    expect(m.call(PSYMS['cc_build_orphan'], count=1 << 40) == 0, 'orphaned for 10 s: callers stop retrying')
    m = machine(); m.clock = 0xffffe000; started(m, 1)
    m.clock = 1000; poll(m)   # the clock wraps: 9.2 s since the start
    expect(cbw(m, 4) == 1, 'the elapsed time is unsigned: a wrap of time_now_ms is no stall')

    # 13. The watchdog and the worker's job transitions (cb_mutex): the claim names only the job that stalled, and a claimed job that comes back and publishes is not bad.
    pic = picture(900, 900)[0]
    def paused(kind=2):
        m = machine(); m.taglib_kind, m.taglib_data, m.clock = kind, pic, 1000; started(m)
        w = Worker(m); w.go(lambda: cbf(m, 'cur') == KEY and cbf(m, 'seq') == 1); poll(m)   # A has started: the watchdog sees it
        return m, w
    m, w = paused()
    w.go(lambda: cbf(m, 'began') == 1); m.clock += 11000; poll(m)
    expect(cbf(m, 'cancelled') and cbf(m, 'stalled') and cbf(m, 'orphan') and bad_file(KEY) in m.fs and INFLIGHT not in m.fs, 'a job that began and never returns: claimed, .bad, no .inflight')
    expect(cbf(m, 'seq') == 1 and bad_file(KEY + 1) not in m.fs and art_file(KEY + 1) not in m.fs, 'the next job never started')
    w.go()
    expect(w.done and cbf(m, 'seq') == 1 and art_file(KEY + 1) not in m.fs and bad_file(KEY + 1) not in m.fs, 'and it does not start when the worker returns')
    expect(art_file(KEY) in m.fs and bad_file(KEY) not in m.fs and INFLIGHT not in m.fs, 'late success: the claimed job published, its .bad is removed')
    m, w = paused(0)
    w.go(lambda: cbf(m, 'began') == 1); m.clock += 11000; poll(m); w.go()
    expect(bad_file(KEY) in m.fs and art_file(KEY) not in m.fs and bad_file(KEY + 1) not in m.fs, 'a claimed job that fails keeps its .bad')
    m, w = paused()
    w.go(lambda: cbf(m, 'cur') == 0 and cbf(m, 'began') == 1 and cbf(m, 'done') == 0); m.clock += 11000; poll(m)   # A has finished its extraction as the watchdog times out
    expect(cbf(m, 'cancelled') and bad_file(KEY) not in m.fs, 'A finishing as the watchdog polls: nothing to mark')
    w.go()
    expect(art_file(KEY) in m.fs and bad_file(KEY) not in m.fs and bad_file(KEY + 1) not in m.fs and art_file(KEY + 1) not in m.fs and cbf(m, 'seq') == 1, 'B never starts after the claim and is never .bad')
    m, w = paused()
    w.go(lambda: cbf(m, 'cur') == KEY + 1 and cbf(m, 'seq') == 2); m.clock += 11000; poll(m)   # the probe: A done, B starting as the 10 s are up
    expect(cbf(m, 'running') == 1 and not cbf(m, 'cancelled') and bad_file(KEY + 1) not in m.fs and bad_file(KEY) not in m.fs, 'B starting as A times out: no claim, B is not .bad')
    m, w = paused()
    w.go(lambda: cbf(m, 'began') == 1); m.clock += 11000
    def moved():   # the worker moves on to B between the watchdog's look and its claim
        m.on_cb_lock = None
        setcb(m, 'done', 1); setcb(m, 'seq', 2); setcb(m, 'cur', KEY + 1); setcb(m, 'began', 1)
    m.on_cb_lock = moved; poll(m)
    expect(cbf(m, 'running') == 1 and not cbf(m, 'cancelled') and not cbf(m, 'stalled') and bad_file(KEY + 1) not in m.fs, 'progress between the look and the claim: re-checked under the mutex, no claim')

    # 14. Late success: the watchdog's .bad and the worker's acknowledgement (claimed cleared) in either order; .inflight is written before `began`.
    m, w = paused()
    w.go(lambda: cbf(m, 'began') == 1); m.clock += 11000; poll(m)
    expect(bad_file(KEY) in m.fs and cbf(m, 'claimed') == KEY, 'the claim is held until the worker acknowledges')
    w.go()
    expect(cbf(m, 'claimed') == 0 and art_file(KEY) in m.fs and bad_file(KEY) not in m.fs, 'the .bad is written, then the worker publishes: cover, no .bad, claim acknowledged')
    m, w = paused()
    w.go(lambda: cbf(m, 'began') == 1); m.clock += 11000
    n = [0]
    def acked():   # the worker publishes and acknowledges right after the watchdog's claim unlock (its first cb_unlock), before mark_bad: its own .bad unlink would find nothing (the hook leaves .bad alone)
        n[0] += 1
        if n[0] == 1: m.on_cb_unlock = None; m.fs[art_file(KEY)] = b'cover'; setcb(m, 'claimed', 0)
    m.on_cb_unlock = acked; poll(m)
    m.on_cb_unlock = None
    expect(n[0] == 1 and art_file(KEY) in m.fs and bad_file(KEY) not in m.fs and cbf(m, 'claimed') == 0, 'acknowledged before the .bad is written: the watchdog\'s re-check removes the .bad it then writes')
    m, w = paused(0)
    w.go(lambda: cbf(m, 'began') == 1); m.clock += 11000; poll(m); w.go()
    expect(cbf(m, 'claimed') == KEY and bad_file(KEY) in m.fs, 'a claimed job that fails is never acknowledged: .bad stays')
    m, w = paused()
    hit = []
    w.go(at_lock=lambda: INFLIGHT in m.fs and cbf(m, 'began') == 0 and not hit.append(1))   # holds the stock lock, .inflight written, `began` not yet set
    expect(hit and not w.done, '.inflight is written before began is set')
    m.clock += 11000; poll(m)
    expect(cbf(m, 'cancelled') and bad_file(KEY) not in m.fs, 'not yet begun: the claim names no job')
    w.go()
    expect(w.done and INFLIGHT not in m.fs and bad_file(KEY) not in m.fs and art_file(KEY) not in m.fs, 'and the worker that finds itself claimed removes the .inflight and extracts nothing')
    m, w = paused()
    w.go(lambda: cbf(m, 'began') == 1)
    expect(INFLIGHT in m.fs, 'once began is set the .inflight is there')
    m.clock += 11000; poll(m)
    expect(INFLIGHT not in m.fs and bad_file(KEY) in m.fs, 'and the claim removes it')

    # 15. The text records. A timeout names the phase where the worker's progress stopped and the image it was on; the snapshot is taken under the claim; a leftover .inflight is read defensively.
    def norm(data): return data.replace(build_of(data), b'TAG')

    def bad_text(key, result, phase, track=TRACK, image=None):
        return (f'm1plus cover 1\nkey: {key:08x}\nbuild: TAG\nresult: {result}\nphase: {phase}\ntrack: {track}\n' + (f'image: {image}\n' if image else '') + 'end\n').encode('latin-1')

    def stall(m, until, track=TRACK, hook=None):
        """Job KEY (then KEY + 1) on the worker, paused where `until` holds after a cb_mutex release, then the watchdog times out."""
        m.clock = 1000; m.thread = None
        assert m.call(PSYMS['cc_build_open'], a0=4, a1=0, count=1 << 40) == 1
        for k in range(2): assert m.call(PSYMS['cc_build_add'], a0=m.cstr(track), a1=KEY + k, count=1 << 40) == 1
        assert m.call(PSYMS['cc_build_start'], count=1 << 40) == 1
        w = Worker(m); w.go(lambda: cbf(m, 'cur') == KEY and cbf(m, 'seq') == 1); poll(m)
        w.go(until); m.clock += 11000; m.on_cb_unlock = hook; poll(m); m.on_cb_unlock = None
        return w
    at_phase = lambda m, n: (lambda: cbf(m, 'phase') == n)
    jpg = picture(700, 500)[0]
    m = machine(); m.taglib_kind, m.taglib_data = 2, pic
    stall(m, at_phase(m, 1))
    expect(norm(m.fs.get(bad_file(KEY), b'')) == bad_text(KEY, 'timed out', 'embedded art, reading tags') and b'build: ' in m.fs[bad_file(KEY)], f'timed out reading tags: {m.fs.get(bad_file(KEY))}')
    m = machine(); m.taglib_kind, m.taglib_data = 2, pic
    stall(m, at_phase(m, 2))
    expect(norm(m.fs.get(bad_file(KEY), b'')) == bad_text(KEY, 'timed out', 'embedded art, shrinking', image='embedded jpeg'), f'timed out shrinking an embedded picture: {m.fs.get(bad_file(KEY))}')
    m = machine(); m.taglib_kind, m.taglib_data = 1, pic
    stall(m, at_phase(m, 2))
    expect(norm(m.fs.get(bad_file(KEY), b'')) == bad_text(KEY, 'timed out', 'embedded art, shrinking', image='embedded png'), 'taglib\'s kind 1 is a PNG')
    m = machine(); m.taglib_kind, m.taglib_data, m.album_cover = 2, picture(150, 150)[0], 1
    stall(m, at_phase(m, 3))
    expect(norm(m.fs.get(bad_file(KEY), b'')) == bad_text(KEY, 'timed out', 'embedded art, stock fallback', image='embedded jpeg'), 'timed out in stock\'s embedded call (the image it was shrinking stays named)')
    m = machine(); m.taglib_kind = 0; m.put(f'{DIR}/cover.jpg', jpg)
    stall(m, at_phase(m, 4))
    expect(norm(m.fs.get(bad_file(KEY), b'')) == bad_text(KEY, 'timed out', 'folder, scanning'), f'timed out scanning the folder: no image yet (the embedded one is cleared) ({m.fs.get(bad_file(KEY))})')
    m = machine(); m.taglib_kind = 0; m.put(f'{DIR}/cover.jpg', jpg)
    stall(m, at_phase(m, 5))
    expect(norm(m.fs.get(bad_file(KEY), b'')) == bad_text(KEY, 'timed out', 'folder image, shrinking', image=f'{DIR}/cover.jpg 700x500 jpeg baseline'), f'timed out shrinking a folder image: path, size, kind ({m.fs.get(bad_file(KEY))})')
    m = machine(); m.taglib_kind = 0; m.put(f'{DIR}/cover.jpg', picture(900, 900, progressive=True)[0])
    stall(m, at_phase(m, 5))
    expect(norm(m.fs.get(bad_file(KEY), b'')) == bad_text(KEY, 'timed out', 'folder image, shrinking', image=f'{DIR}/cover.jpg 900x900 jpeg progressive'), 'a progressive JPEG says so')
    m = machine(); m.taglib_kind = 0; m.extern_cover = 1
    stall(m, at_phase(m, 6))
    expect(norm(m.fs.get(bad_file(KEY), b'')) == bad_text(KEY, 'timed out', 'folder, stock fallback'), 'timed out in stock\'s folder call')
    expect(INFLIGHT not in m.fs, 'the watchdog still removes the .inflight')

    # The snapshot: the worker moves on (a new job, another phase and image) right after the claim releases cb_mutex; the .bad still describes the claimed job.
    m = machine(); m.taglib_kind = 0; m.put(f'{DIR}/cover.jpg', jpg)
    n = [0]
    def moved():
        n[0] += 1
        if n[0] != 1: return
        setcb(m, 'phase', 6); setcb(m, 'iw', 1); setcb(m, 'ih', 2); setcb(m, 'ikind', 2); setcb(m, 'isof', 0)
        m.u.mem_write(PSYMS['cb'] + 4 * 24, b'/other.png\0'); setcb(m, 'cur', KEY + 1); setcb(m, 'seq', 9)
        m.u.mem_write(m.word(cbf(m, 'jobs')), b'/other/track.flac\0')
    stall(m, at_phase(m, 5), hook=moved)
    expect(n[0] >= 1 and norm(m.fs.get(bad_file(KEY), b'')) == bad_text(KEY, 'timed out', 'folder image, shrinking', image=f'{DIR}/cover.jpg 700x500 jpeg baseline') and bad_file(KEY + 1) not in m.fs,
           f'a transition injected right after the claim does not change the record ({m.fs.get(bad_file(KEY))})')

    # The reboot path and the defensive read of a leftover .inflight.
    def reboot(text, strike=False):
        m = machine()
        if strike: m.fs[try_file(KEY)] = b''
        m.fs[INFLIGHT] = text
        assert m.call(PSYMS['cc_build_open'], a0=4, a1=0, count=1 << 40) == 1
        m.call(PSYMS['cc_build_stop'], count=1 << 40)
        return m
    m = reboot(inflight_text(KEY), True)
    expect(norm(m.fs.get(bad_file(KEY), b'')) == bad_text(KEY, 'interrupted twice', 'unknown') and INFLIGHT not in m.fs, 'second strike: the track comes from the .inflight')
    for what, text in (('header and key only', b'm1plus cover 1\nkey: %08x\n' % KEY), ('no end', b'm1plus cover 1\nkey: %08x\nbuild: x\ntrack: %s\n' % (KEY, TRACK.encode())),
                       ('no track', b'm1plus cover 1\nkey: %08x\nbuild: x\nend\n' % KEY)):
        m = reboot(text); m2 = reboot(text, True)
        expect(try_file(KEY) in m.fs and bad_file(KEY) not in m.fs and INFLIGHT not in m.fs and norm(m2.fs.get(bad_file(KEY), b'')) == bad_text(KEY, 'interrupted twice', 'unknown', track='unknown'),
               f'a cut .inflight ({what}) still strikes its key, with the track unknown')
    for what, text in (('empty', b''), ('the old binary key', struct.pack('<I', KEY)), ('garbage', bytes(range(1, 200))), ('no header', b'key: %08x\ntrack: x\nend\n' % KEY), ('short key', b'm1plus cover 1\nkey: 1234abc\ntrack: x\nend\n'),
                       ('bad digit', b'm1plus cover 1\nkey: 1234abcg\ntrack: x\nend\n'), ('zero key', b'm1plus cover 1\nkey: 00000000\ntrack: x\nend\n'), ('long key', b'm1plus cover 1\nkey: 1234abcdef\ntrack: x\nend\n')):
        m = reboot(text, True)
        expect(INFLIGHT not in m.fs and not [p for p in m.fs if p.endswith('.bad')] and list(p for p in m.fs if p.endswith('.try')) == [try_file(KEY)] and m.fs[try_file(KEY)] == b'', f'an .inflight that is {what} is removed and no one is blamed')
    m = reboot(b'm1plus cover 1\nkey: %08X\ntrack: x\nend\n' % KEY)
    expect(try_file(KEY) in m.fs, 'upper-case hex digits are read')
    m = reboot(b'm1plus cover 1\nkey: %08x\ntrack: %s\nend\n' % (KEY, b'a' * 5000))
    expect(INFLIGHT not in m.fs and try_file(KEY) in m.fs, 'a huge .inflight is read to 1 KB only: bounded, and the cut track line has no end, so the strike is unknown')

    # Escapes: a backslash, a newline and a control byte in a path stay on one line; a long UTF-8 path is cut on a character boundary.
    odd = f'{DIR}/a\\b\nc\x01.mp3'
    esc = f'{DIR}/a\\\\b\\nc\\x01.mp3'
    m = machine(); m.put(odd, b'x'); m.taglib_kind, m.taglib_data = 2, data
    build(m, track=odd)
    wr = [c for c in m.calls if c[0] == 'fwrite']
    expect(len(wr) == 1 and norm(wr[0][2]) == inflight_text(KEY, esc), f'.inflight escapes the track onto one line ({wr})')
    m = machine(); m.put(odd, b'x'); m.taglib_kind, m.taglib_data = 2, pic
    stall(m, at_phase(m, 1), track=odd)
    expect(norm(m.fs.get(bad_file(KEY), b'')) == bad_text(KEY, 'timed out', 'embedded art, reading tags', track=esc), f'.bad escapes it the same way ({m.fs.get(bad_file(KEY))})')
    m = reboot(inflight_text(KEY, esc), True)
    expect(norm(m.fs.get(bad_file(KEY), b'')) == bad_text(KEY, 'interrupted twice', 'unknown', track=esc), 'the escaped track passes through the reboot path unchanged')
    long = f'{DIR}/' + '\u00e9' * 200 + '.flac'
    m = machine(); m.put(long.encode().decode('latin-1'), b'x'); m.taglib_kind, m.taglib_data = 2, pic
    stall(m, at_phase(m, 1), track=long)
    line = [l for l in m.fs.get(bad_file(KEY), b'').split(b'\n') if l.startswith(b'track: ')]
    try: ok = len(line) == 1 and len(line[0]) - 7 <= 255 and line[0][7:].decode('utf-8').startswith(DIR)
    except UnicodeDecodeError: ok = False
    expect(ok and m.fs[bad_file(KEY)].endswith(b'end\n'), f'a long track is cut at 255 bytes on a character boundary ({line})')

    # Fast direct libjpeg cache decode (pv_decode_cover_jpeg through cc_decode): bypasses widget_load_image,
    # uses DCT 1/2 scaling for 55 px rows, 1:1 copy at 168 px, and Catmull-Rom smooth upscale for 264 px.
    jpg168, ref168 = picture(168, 168)
    cpath = art_file(KEY)
    def fast_dec(size, box, data_bytes=jpg168):
        m = machine(); m.fs[cpath] = data_bytes; m.jlog = []
        out = m.alloc(size * size * 4)
        m.setword(STACK + 16, box); m.setword(STACK + 20, out)
        ok_ = m.call(PSYMS['cc_decode'], a0=0, a1=m.cstr('file://' + cpath), a2=1, a3=size, count=1 << 40)
        raw = bytes(m.u.mem_read(out, size * size * 4))
        return ok_, raw, m.calls, m.jlog
    from PIL import Image
    ok55, raw55, calls55, jlog55 = fast_dec(55, 1)
    im55 = Image.frombytes('RGBA', (55, 55), raw55).convert('RGB')
    good55, msg55 = close_to(im55, ref168, tol=4.0)
    expect(ok55 == 1 and not any(c[0] == 'widget_load_image' for c in calls55) and ('scale', 2, (84, 84)) in jlog55 and good55,
           f'168 -> 55 fast JPEG decode uses DCT 1/2, bypasses widget_load_image, matches box ({msg55}, {jlog55})')
    ok128, raw128, calls128, jlog128 = fast_dec(128, 1)
    im128 = Image.frombytes('RGBA', (128, 128), raw128).convert('RGB')
    good128, msg128 = close_to(im128, ref168, tol=3.0)
    expect(ok128 == 1 and not any(c[0] == 'widget_load_image' for c in calls128) and ('scale', 1, (168, 168)) in jlog128 and good128,
           f'168 -> 128 fast JPEG decode bypasses widget_load_image and matches box ({msg128})')
    ok168, raw168, calls168, _ = fast_dec(168, 1)
    im168 = Image.frombytes('RGBA', (168, 168), raw168).convert('RGB')
    expect(ok168 == 1 and not any(c[0] == 'widget_load_image' for c in calls168) and im168.tobytes() == ref168.tobytes(),
           '168 -> 168 fast JPEG decode copies 1:1 pixel-for-pixel')
    ok264, raw264, calls264, _ = fast_dec(264, 4)
    im264 = Image.frombytes('RGBA', (264, 264), raw264).convert('RGB')
    good264, msg264 = close_to(im264, ref168, tol=4.0)
    expect(ok264 == 1 and not any(c[0] == 'widget_load_image' for c in calls264) and good264,
           f'168 -> 264 fast JPEG decode with box=4 uses cc_smooth ({msg264})')
    # non-JPEG file falls back cleanly to widget_load_image
    m = machine(); m.fs[cpath] = b'not a jpeg'; out = m.alloc(55 * 55 * 4)
    m.setword(STACK + 16, 1); m.setword(STACK + 20, out)
    m.call(PSYMS['cc_decode'], a0=0, a1=m.cstr('file://' + cpath), a2=1, a3=55, count=1 << 40)
    expect(any(c[0] == 'widget_load_image' for c in m.calls), 'non-JPEG falls back cleanly to widget_load_image')

    # Fast direct libjpeg decode across all local media cover caches (artists, subsonic, radio, podcasts, audiobooks,
    # TIDAL card/tmp, online art, and file browser photos)
    for label, mpath in (
        ('artist photo', '/mnt/mmc/.m1plus/artists/a1234abcd-168.jpg'),
        ('subsonic cover', '/mnt/mmc/.m1plus/subsonic/covers/1234abcd-320.jpg'),
        ('radio logo', '/mnt/mmc/Radio/.logos/1234abcd.jpg'),
        ('podcast cover', '/mnt/mmc/Podcasts/Show/cover.jpg'),
        ('audiobook cover', '/mnt/mmc/Audiobooks/Book/cover.jpg'),
        ('TIDAL card cover', '/mnt/mmc/.m1plus/tidal/covers/1234abcd.jpg'),
        ('TIDAL tmp cover', '/tmp/m1plus-td/covers/1234abcd.jpg'),
        ('online art thumb', '/mnt/mmc/.m1plus/art/a0.jpg'),
        ('file browser photo', '/mnt/mmc/Photos/holiday.jpg'),
    ):
        mm = machine(); mm.fs[mpath] = jpg168; mm.jlog = []
        out = mm.alloc(64 * 64 * 4)
        mm.setword(STACK + 16, 1); mm.setword(STACK + 20, out)
        ok_m = mm.call(PSYMS['cc_decode'], a0=0, a1=mm.cstr('file://' + mpath), a2=1, a3=64, count=1 << 40)
        opens = [c for c in mm.calls if c[0] == 'fopen' and c[1] == mpath]
        expect(ok_m == 1 and not any(c[0] == 'widget_load_image' for c in mm.calls)
               and ('scale', 2, (84, 84)) in mm.jlog and len(opens) == 1,
               f'{label} uses direct libjpeg DCT 1/2 with 1 fopen ({len(opens)} opens, {mm.jlog})')

    # Single-fopen / zero-fopen checks: cc_file_size uses __xstat (0 fopens), cc_url + cc_decode opens once,
    # and art_folder opens the folder cover once instead of 5 times.
    m = machine(); m.fs[cpath] = jpg168
    sz = m.call(PSYMS['cc_file_size'], a0=m.cstr(cpath), count=1 << 40)
    expect(sz == len(jpg168) and not any(c[0] == 'fopen' for c in m.calls)
           and any(c[0] == '__xstat' and cpath in c for c in m.calls),
           f'cc_file_size uses __xstat with zero fopens (sz={sz})')
    url_buf = m.alloc(80); out_u = m.alloc(55 * 55 * 4)
    m.calls = []; m.jlog = []
    u_ptr = m.call(PSYMS['cc_url'], a0=url_buf, a1=KEY, count=1 << 40)
    c1 = list(m.calls)
    m.setword(STACK + 16, 1); m.setword(STACK + 20, out_u)
    ok_u = m.call(PSYMS['cc_decode'], a0=0, a1=u_ptr, a2=1, a3=55, count=1 << 40)
    opens_u = [c for c in c1 + m.calls if c[0] == 'fopen' and c[1] == cpath]
    expect(u_ptr != 0 and ok_u == 1 and len(opens_u) == 1,
           f'cc_url + cc_decode opens cached JPEG once ({len(opens_u)} opens)')
    mf = machine(); mf.put(f'{DIR}/cover.jpg', jpg168)
    out_f = build(mf)
    f_opens = [c for c in mf.calls if c[0] == 'fopen' and c[1] == f'{DIR}/cover.jpg']
    expect(out_f is not None and len(f_opens) == 1,
           f'art_folder opens folder cover once ({len(f_opens)} opens)')

    # 4096x4096 baseline JPEG (file browser photo): stays on direct libjpeg DCT 1/8 instead of falling back to stock 64 MiB bitmap
    jpg4k_buf = io.BytesIO()
    Image.new('RGB', (4096, 4096), (60, 120, 180)).save(jpg4k_buf, 'JPEG', quality=75)
    jpg4k = jpg4k_buf.getvalue()
    p4k = '/mnt/mmc/Photos/4096.jpg'
    m4k = machine(); m4k.fs[p4k] = jpg4k; m4k.jlog = []
    pic4k = m4k.alloc(12); m4k.u.mem_write(pic4k, bytes(12))
    m4k.setword(STACK + 16, 320); m4k.setword(STACK + 20, pic4k)
    ok_4k = m4k.call(PSYMS['cc_decode_cover'], a0=0, a1=m4k.cstr('file://' + p4k), a2=0, a3=0, count=1 << 40)
    p4_px, p4_w, p4_h = struct.unpack('<3I', m4k.u.mem_read(pic4k, 12))
    opens_4k = [c for c in m4k.calls if c[0] == 'fopen' and c[1] == p4k]
    expect(ok_4k == 1 and p4_px != 0 and (p4_w, p4_h) == (320, 320)
           and not any(c[0] == 'widget_load_image' for c in m4k.calls)
           and ('scale', 8, (512, 512)) in m4k.jlog and len(opens_4k) == 1,
           f'4096x4096 baseline JPEG decodes via direct libjpeg DCT 1/8 with 1 fopen ({p4_w}x{p4_h}, {len(opens_4k)} opens, {m4k.jlog})')

    # cc_decode_cover fast direct libjpeg decode on /tmp/m1plus-npcover.jpg (square + Idle Cover fit, and smooth upscale)
    jpg320w, ref320w = picture(320, 240)
    hi_path = '/tmp/m1plus-npcover.jpg'
    # 1. Normal Now Playing (square=280, fit=0): decodes square directly and reports original non-square dims in pic
    mm = machine(); mm.fs[hi_path] = jpg320w; mm.jlog = []
    sq = mm.alloc(280 * 280 * 4); pic_st = mm.alloc(12); mm.u.mem_write(pic_st, bytes(12))
    mm.setword(STACK + 16, 0); mm.setword(STACK + 20, pic_st)
    ok_c1 = mm.call(PSYMS['cc_decode_cover'], a0=0, a1=mm.cstr('file://' + hi_path), a2=280, a3=sq, count=1 << 40)
    p_px, p_w, p_h = struct.unpack('<3I', mm.u.mem_read(pic_st, 12))
    expect(ok_c1 == 1 and not any(c[0] == 'widget_load_image' for c in mm.calls) and p_px == 0 and (p_w, p_h) == (320, 240),
           f'cc_decode_cover (fit=0) bypasses widget_load_image and reports non-square dims ({p_px:#x}, {p_w}x{p_h})')
    # 2. Entering Idle Cover (square=NULL, fit=320): decodes 320x240 1:1 into pic->pixels
    mm = machine(); mm.fs[hi_path] = jpg320w; mm.jlog = []
    pic_st = mm.alloc(12); mm.u.mem_write(pic_st, bytes(12))
    mm.setword(STACK + 16, 320); mm.setword(STACK + 20, pic_st)
    ok_c2 = mm.call(PSYMS['cc_decode_cover'], a0=0, a1=mm.cstr('file://' + hi_path), a2=0, a3=0, count=1 << 40)
    p_px, p_w, p_h = struct.unpack('<3I', mm.u.mem_read(pic_st, 12))
    im_fit = Image.frombytes('RGBA', (p_w, p_h), bytes(mm.u.mem_read(p_px, p_w * p_h * 4))).convert('RGB') if p_px else None
    expect(ok_c2 == 1 and not any(c[0] == 'widget_load_image' for c in mm.calls) and (p_w, p_h) == (320, 240)
           and im_fit is not None and im_fit.tobytes() == ref320w.tobytes(),
           f'cc_decode_cover (square=NULL, fit=320) decodes 1:1 pixel-exact directly ({p_w}x{p_h})')
    # 3. Active Idle Cover track change (both square=264 and fit=320) on 168x168 cover: upscales both smoothly via libjpeg
    mm = machine(); mm.fs[cpath] = jpg168; mm.jlog = []
    sq = mm.alloc(264 * 264 * 4); pic_st = mm.alloc(12); mm.u.mem_write(pic_st, bytes(12))
    mm.setword(STACK + 16, 320); mm.setword(STACK + 20, pic_st)
    ok_c3 = mm.call(PSYMS['cc_decode_cover'], a0=0, a1=mm.cstr('file://' + cpath), a2=264, a3=sq, count=1 << 40)
    p_px, p_w, p_h = struct.unpack('<3I', mm.u.mem_read(pic_st, 12))
    expect(ok_c3 == 1 and not any(c[0] == 'widget_load_image' for c in mm.calls) and p_px == 0,
           f'cc_decode_cover on square 168 <= 264 skips redundant fit ({p_px:#x}, {p_w}x{p_h})')
    # With square=NULL, fit=320 on 168x168 cover: upscales 168 -> 320 smoothly
    mm = machine(); mm.fs[cpath] = jpg168; mm.jlog = []
    pic_st = mm.alloc(12); mm.u.mem_write(pic_st, bytes(12))
    mm.setword(STACK + 16, 320); mm.setword(STACK + 20, pic_st)
    ok_c4 = mm.call(PSYMS['cc_decode_cover'], a0=0, a1=mm.cstr('file://' + cpath), a2=0, a3=0, count=1 << 40)
    p_px, p_w, p_h = struct.unpack('<3I', mm.u.mem_read(pic_st, 12))
    im_up = Image.frombytes('RGBA', (p_w, p_h), bytes(mm.u.mem_read(p_px, p_w * p_h * 4))).convert('RGB') if p_px else None
    good_up, msg_up = close_to(im_up, ref168, tol=4.0) if im_up else (False, 'none')
    expect(ok_c4 == 1 and not any(c[0] == 'widget_load_image' for c in mm.calls) and (p_w, p_h) == (320, 320) and good_up,
           f'cc_decode_cover upscales 168 -> 320 via direct libjpeg + cc_smooth_rect ({p_w}x{p_h}, {msg_up})')

    # pv_decode_rect_jpeg: portrait wallpaper thumbnails use libjpeg DCT 1/2 (320x480) and 1/4 (640x960) + area average
    for (sw, sh), want_d in (((320, 480), 2), ((640, 960), 4)):
        jpg_wp, ref_wp = picture(sw, sh)
        wpath = f'/mnt/mmc/lockscreenimage/wp-{sw}x{sh}.jpg'
        mw = machine(); mw.fs[wpath] = jpg_wp; mw.jlog = []
        out = mw.alloc(86 * 129 * 4)
        ok_w = mw.call(PSYMS['pv_decode_rect_jpeg'], a0=mw.cstr(wpath), a1=86, a2=129, a3=out, count=1 << 40)
        im_w = Image.frombytes('RGBA', (86, 129), bytes(mw.u.mem_read(out, 86 * 129 * 4))).convert('RGB')
        good_w, msg_w = close_to(im_w, ref_wp, tol=5.0)
        w_opens = [c for c in mw.calls if c[0] == 'fopen' and c[1] == wpath]
        expect(ok_w == 1 and ('scale', want_d, (sw // want_d, sh // want_d)) in mw.jlog and good_w and len(w_opens) == 1,
               f'pv_decode_rect_jpeg {sw}x{sh} -> 86x129 uses DCT 1/{want_d} with 1 fopen ({len(w_opens)} opens, {mw.jlog}, {msg_w})')


def flac_tests(ctx):
    """The choice among a FLAC file's pictures (METADATA_BLOCK_PICTURE), and the folder picture behind a tiny or refused embedded one."""
    expect, prog = ctx.expect, progressive()

    def run_play(track_bytes, src=2, folder_files=None, taglib=None):
        mm = machine(); mm.put(FLAC, track_bytes)
        if taglib is not None: mm.taglib_kind, mm.taglib_data = taglib
        for fn, data in (folder_files or {}).items(): mm.put(f'{DIR}/{fn}', data)
        play_extract(mm, src, track=FLAC)
        return mm

    icon32 = solid_pic(32, 32, (20, 20, 220), 'PNG')
    front_wd, front_wd_im = picture(640, 480)
    # FLAC with 32x32 PNG icon (type 1) first, 640x480 Front Cover (type 3) second: picks Front Cover, skips taglib
    fl_two = make_flac([(1, 'image/png', icon32), (3, 'image/jpeg', front_wd)])
    mm = machine(); mm.put(FLAC, fl_two)
    out = build(mm)
    expect(out is not None and decoded(out).size == fit(640, 480, ART)
           and 'taglib_album_picture' not in [c[0] for c in mm.calls] and not stock_calls(mm),
           f'FLAC icon-first + Front Cover: cache picks 640x480 Front Cover directly ({decoded(out).size if out else None})')
    mm = run_play(fl_two)
    expect(PLAY_HI in mm.fs and decoded(mm.fs[PLAY_HI]).size == (320, 240)
           and PLAY_EMB_DST in mm.fs and decoded(mm.fs[PLAY_EMB_DST]).size == (264, 198) and not stock_calls(mm),
           f'FLAC icon-first + Front Cover: hook 59 picks Front Cover for both 264 and 320 ({decoded(mm.fs[PLAY_HI]).size if PLAY_HI in mm.fs else None})')

    # FLAC Back Cover (type 4, red 600x600) first, Front Cover (type 3, green 500x500) second: Front Cover wins
    fl_fb = make_flac([(4, 'image/jpeg', solid_pic(600, 600, (220, 20, 20))),
                       (3, 'image/jpeg', solid_pic(500, 500, (20, 210, 30)))])
    mm = machine(); mm.put(FLAC, fl_fb)
    out = build(mm)
    px_fb = decoded(out).getpixel((84, 84)) if out else (0, 0, 0)
    expect(out is not None and decoded(out).size == (ART, ART) and px_fb[1] > 180 and px_fb[0] < 50,
           f'FLAC Back Cover first + Front Cover second: Front Cover (green) wins ({px_fb})')

    # FLAC with leading ID3v2 header, 90x90 Other first and 600x600 Other second: larger picture wins
    fl_id3 = make_flac([(0, 'image/jpeg', solid_pic(90, 90, (220, 20, 20))),
                        (0, 'image/jpeg', solid_pic(600, 600, (20, 60, 220)))], id3=True)
    mm = run_play(fl_id3)
    px_id3 = decoded(mm.fs[PLAY_HI]).getpixel((160, 160)) if PLAY_HI in mm.fs else (0, 0, 0)
    expect(PLAY_HI in mm.fs and decoded(mm.fs[PLAY_HI]).size == (320, 320) and px_id3[2] > 180 and px_id3[0] < 50,
           f'FLAC with ID3v2 prefix, 90x90 + 600x600: larger picture (blue) wins ({px_id3})')

    # FLAC icon (type 1, 32x32) first, 300x300 Front Cover (type 3) second: sub-320 kept at 300x300 and 264x264
    fl_sub = make_flac([(1, 'image/png', icon32), (3, 'image/jpeg', solid_pic(300, 300, (20, 200, 40)))])
    mm = run_play(fl_sub)
    expect(PLAY_HI in mm.fs and decoded(mm.fs[PLAY_HI]).size == (300, 300)
           and PLAY_EMB_DST in mm.fs and decoded(mm.fs[PLAY_EMB_DST]).size == (264, 264),
           f'FLAC icon + 300x300 Front Cover: writes 300x300 hi and 264x264 stock ({decoded(mm.fs[PLAY_HI]).size if PLAY_HI in mm.fs else None})')

    # Tiny embedded picture (90x90) + larger folder.jpg (600x600): both cache and playing cover prefer folder.jpg
    tiny90 = solid_pic(90, 90, (220, 20, 20))
    big_fld = solid_pic(600, 600, (20, 200, 40))
    mm = machine(); mm.taglib_kind, mm.taglib_data = 2, tiny90; mm.put(f'{DIR}/folder.jpg', big_fld)
    out = build(mm)
    px_tf = decoded(out).getpixel((84, 84)) if out else (0, 0, 0)
    expect(out is not None and decoded(out).size == (ART, ART) and px_tf[1] > 170 and not stock_calls(mm),
           f'tiny 90x90 embedded + 600x600 folder.jpg: cache prefers folder.jpg ({px_tf}, {stock_calls(mm)})')
    mm = run_play(b'x', src=2, folder_files={'folder.jpg': big_fld}, taglib=(2, tiny90))
    expect(PLAY_HI in mm.fs and decoded(mm.fs[PLAY_HI]).size == (320, 320)
           and PLAY_EMB_DST in mm.fs and decoded(mm.fs[PLAY_EMB_DST]).size == (264, 264) and not stock_calls(mm),
           f'tiny 90x90 embedded + 600x600 folder.jpg: hook 59 writes folder.jpg at 320 and 264 ({decoded(mm.fs[PLAY_HI]).size if PLAY_HI in mm.fs else None})')
    # Sub-320 folder.jpg (280x280) still replaces a 90x90 embedded thumbnail in hook 59
    mm = run_play(b'x', src=2, folder_files={'folder.jpg': solid_pic(280, 280, (20, 200, 40))}, taglib=(2, tiny90))
    expect(PLAY_HI in mm.fs and decoded(mm.fs[PLAY_HI]).size == (280, 280)
           and PLAY_EMB_DST in mm.fs and decoded(mm.fs[PLAY_EMB_DST]).size == (264, 264),
           f'tiny 90x90 embedded + 280x280 folder.jpg: hook 59 keeps 280x280 folder.jpg ({decoded(mm.fs[PLAY_HI]).size if PLAY_HI in mm.fs else None})')
    # Tiny embedded (90x90) + tiny folder.jpg (100x100): cache falls back to stock embedded (never loses cover)
    mm = machine(); mm.taglib_kind, mm.taglib_data, mm.album_cover = 2, tiny90, 1; mm.put(f'{DIR}/folder.jpg', solid_pic(100, 100, (20, 200, 40)))
    build(mm)
    expect(stock_calls(mm) == ['toolsGetAlbumCover'],
           f'tiny embedded + tiny folder: keeps embedded via stock ({stock_calls(mm)})')

    # FLAC with only a >4 MP progressive JPEG: refused without asking stock
    fl_prog = make_flac([(3, 'image/jpeg', prog)])
    mm = machine(); mm.put(FLAC, fl_prog); mm.album_cover = 1
    out = build(mm)
    expect(out == b'' and 'toolsGetAlbumCover' not in stock_calls(mm) and 'taglib_album_picture' not in [c[0] for c in mm.calls],
           f'FLAC >4 MP progressive JPEG only: refused without asking stock for it ({stock_calls(mm)})')
    # a refused embedded picture leaves the folder's: in a FLAC file and through taglib
    for label, data, taglib in (('FLAC', fl_prog, (0, None)), ('taglib', b'x', (2, prog))):
        mm = machine(); mm.put(FLAC, data); mm.taglib_kind, mm.taglib_data = taglib; mm.put(f'{DIR}/folder.jpg', big_fld)
        out = build(mm)
        expect(out and decoded(out).size == (ART, ART) and decoded(out).getpixel((84, 84))[1] > 170 and not stock_calls(mm),
               f'{label}: refused embedded picture + folder.jpg: the folder picture is the cover ({len(out or b"")} bytes)')

    # A small Front Cover gives way to a larger Other or folder picture, never to a back cover, a booklet page or an artist photo
    small_front, red, blue = solid_pic(150, 150, (20, 210, 30)), solid_pic(1000, 1000, (220, 20, 20)), solid_pic(1000, 1000, (20, 60, 220))
    for ptype in (4, 5, 8):
        mm = machine(); mm.put(FLAC, make_flac([(3, 'image/jpeg', small_front), (ptype, 'image/jpeg', red)])); mm.album_cover = 1
        build(mm)
        expect(stock_calls(mm) == ['toolsGetAlbumCover'], f'Front Cover 150 px + type {ptype} 1000 px: the front stays (stock keeps the small one: {stock_calls(mm)})')
        mm = run_play(make_flac([(3, 'image/jpeg', small_front), (ptype, 'image/jpeg', red)]))
        expect(PLAY_HI not in mm.fs and PLAY_EMB_DST in mm.fs and decoded(mm.fs[PLAY_EMB_DST]).size == (150, 150),
               f'and hook 59 keeps the 150 px front cover, never taking type {ptype}')
    mm = machine(); mm.put(FLAC, make_flac([(3, 'image/jpeg', small_front), (4, 'image/jpeg', red), (0, 'image/jpeg', blue)]))
    out = build(mm)
    expect(out and decoded(out).getpixel((84, 84))[2] > 180, 'Front Cover 150 px + back + Other 1000 px: the Other picture')
    mm = machine(); mm.put(FLAC, make_flac([(3, 'image/jpeg', small_front), (4, 'image/jpeg', red)])); mm.put(f'{DIR}/folder.jpg', big_fld)
    out = build(mm)
    expect(out and decoded(out).getpixel((84, 84))[1] > 170 and decoded(out).size == (ART, ART), 'Front Cover 150 px + back + folder.jpg: the folder picture')

    only = make_flac([(3, 'image/jpeg', front_wd)])

    # The journal covers the FLAC scan; a FLAC file without a picture waits for stock's lock as a job that has not begun
    mm = machine(); mm.put(FLAC, only); seen, seeks, hook = [], [], mm._hook
    def watch(u, address, size, d):
        if mm.handlers.get(address) in ('open', 'fopen') and mm.read_cstr(u.reg_read(UC_MIPS_REG_A0)) == FLAC: seeks.append(INFLIGHT in mm.fs)
        return hook(u, address, size, d)
    mm._hook = watch
    build(mm)
    expect(seeks and seeks[0] and INFLIGHT not in mm.fs and not [c for c in mm.calls if c[0] == 'taglib_album_picture'], f'.inflight is there before the FLAC file is opened, and gone at the end ({seeks[:3]})')
    mm = machine(); mm.put(FLAC, make_flac([(3, 'image/gif', b'GIF89a' + bytes(40))])); mm.on_lock = lambda: seen.append((INFLIGHT in mm.fs, cbf(mm, 'began')))
    build(mm)
    expect([c[0] for c in mm.calls].count('taglib_album_picture') == 1, 'a picture block we cannot use: taglib is still asked')
    expect(seen and seen[0] == (False, 0) and INFLIGHT not in mm.fs, f'and the job has not begun while it waits for the lock ({seen[:1]})')
    # every block read and none a picture: straight to the folder, with the one record; a cut file or an ID3v2 tag in front still asks taglib
    def asked(data):
        mm = machine(); mm.put(FLAC, data); mm.put(f'{DIR}/folder.jpg', big_fld)
        out = build(mm)
        return (bool(out) and decoded(out).getpixel((84, 84))[1] > 170, len([c for c in mm.calls if c[0] == 'taglib_album_picture']),
                len([c for c in mm.calls if c[0] == 'fwrite' and c[1] == INFLIGHT]), INFLIGHT in mm.fs)
    plain = make_flac([])
    got = asked(plain), asked(plain[:4] + bytes([plain[4] & 0x7f]) + plain[5:])[:2], asked(make_flac([], id3=True))[:2]
    expect(got == ((True, 0, 1, False), (True, 1), (True, 1)), f'a FLAC file without a picture: the folder picture, taglib not asked, .inflight written once ({got})')

    # A picture other than the first one was chosen: stock's call, which reads the first one again, is never the fallback
    for label, first, ptype in (('a refused progressive picture first', (3, 'image/jpeg', prog), 0), ('a back cover first', (4, 'image/jpeg', red), 3)):
        mm = machine(); mm.put(FLAC, make_flac([first, (ptype, 'image/jpeg', small_front)])); mm.album_cover = 1
        out = build(mm)
        expect(not stock_calls(mm) and out and decoded(out).size == (150, 150) and decoded(out).getpixel((75, 75))[1] > 180 and PRIV not in mm.fs,
               f'{label}, then a 150 px one: the small one is kept as it is ({stock_calls(mm)}, {decoded(out).size if out else None})')
        mm.fs.pop(art_file(KEY), None); mm.put(f'{DIR}/folder.jpg', big_fld)
        out = build(mm)
        expect(not stock_calls(mm) and out and decoded(out).size == (ART, ART) and PRIV not in mm.fs, 'and a folder picture is still preferred to it')
    mm = machine(); mm.put(FLAC, make_flac([(4, 'image/jpeg', prog), (3, 'image/jpeg', front_wd)])); mm.album_cover = 1; mm.jinit(); mm.jfail = {'start'}
    build(mm)
    expect('toolsGetAlbumCover' not in stock_calls(mm), f'nor when the chosen one cannot be decoded ({stock_calls(mm)})')

    # the chosen picture cannot be copied: not the first one instead, but the folder's, and without one no marker, so the next open tries again
    backs = make_flac([(4, 'image/jpeg', red), (3, 'image/jpeg', front_wd)])
    missed = lambda mm: mm.call(PSYMS['cc_build_missed'], count=1 << 20)
    def refused(data, **kw):
        mm = machine(); mm.put(FLAC, data); mm.taglib_kind, mm.taglib_data, mm.album_cover = 2, red, 1; mm.fail = {('fwrite', PRIV)}
        for k, v in kw.items(): mm.put(f'{DIR}/{k}.jpg', v)
        return mm
    mm = refused(backs); out = build(mm)
    expect(out is None and 'toolsGetAlbumCover' not in stock_calls(mm) and 'taglib_album_picture' not in [c[0] for c in mm.calls] and INFLIGHT not in mm.fs and PRIV not in mm.fs and missed(mm) == 1,
           f'the front cover behind a back cover cannot be copied: nothing is made and no marker ({len(out) if out is not None else None}, {stock_calls(mm)})')
    mm.fail = set(); out = build(mm)
    expect(out and decoded(out).size == fit(640, 480, ART) and missed(mm) == 0, 'and the next try makes it')
    mm = refused(backs, folder=big_fld); out = build(mm)
    expect(out and decoded(out).getpixel((84, 84))[1] > 170 and decoded(out).getpixel((84, 84))[0] < 60 and missed(mm) == 0, 'with a folder picture: that one')
    mm = refused(only); build(mm)
    expect([c[0] for c in mm.calls].count('taglib_album_picture') == 1, 'the first picture was chosen: taglib, which reads the same one, is still asked')

    # a file icon gives way to the folder picture at every size, also when it is larger than the cover made
    for size in (200, 600):
        icon = make_flac([(2, 'image/png', solid_pic(size, size, (20, 20, 220), 'PNG'))])
        mm = machine(); mm.put(FLAC, icon); mm.put(f'{DIR}/folder.jpg', big_fld); out = build(mm)
        big = run_play(icon, folder_files={'folder.jpg': big_fld})
        got = [decoded(d).getpixel((84, 84)) if d else None for d in (out, big.fs.get(PLAY_HI), big.fs.get(PLAY_EMB_DST))]
        expect(all(g and g[1] > 170 and g[2] < 80 for g in got) and PRIV not in mm.fs and PRIV not in big.fs and PLAY_PRIV not in big.fs,
               f'a {size} px icon and folder.jpg: the folder picture in the lists and hook 59 ({got})')
        mm = machine(); mm.put(FLAC, icon); out = build(mm)
        expect(out and decoded(out).getpixel((84, 84))[2] > 180, f'a {size} px icon alone is the cover')
    # the Pod's 264 px picture with a folder picture under that: the folder's at its own size and shape, not the icon
    mm = machine(); mm.put(FLAC, icon); mm.put(f'{DIR}/folder.jpg', solid_pic(200, 180, (20, 200, 40))); mm.thread = None
    assert mm.call(PSYMS['cc_build_open'], a0=1, a1=0, count=1 << 40) == 1
    assert mm.call(PSYMS['cc_build_add_file'], a0=mm.cstr(FLAC), a1=mm.cstr(PANE), a2=264, count=1 << 40) == 1
    assert mm.call(PSYMS['cc_build_start'], count=1 << 40) == 1
    mm.call(mm.thread[0], a0=mm.thread[1], count=1 << 40)
    got = decoded(mm.fs[PANE]) if PANE in mm.fs else None
    expect(got and got.size == (200, 180) and got.getpixel((84, 84))[1] > 170, f'the Pod pane: a 600 px icon and a 200 px folder picture: the folder\'s ({got and (got.size, got.getpixel((84, 84)))})')


def old_letter_tests(ctx):
    """The files of the last cache letter (art_last_letter)."""
    expect, only = ctx.expect, make_flac([(3, 'image/jpeg', picture(640, 480)[0])])
    # The files of the last letter: a picked cover moves over with its marker, any other goes and is made again
    old = f'/mnt/mmc/.m1plus/covers/r{KEY:08x}-168.jpg'
    mine = solid_pic(168, 168, (200, 30, 200))
    mm = machine(); mm.put(FLAC, only); mm.put(old, mine); mm.put(old + '.pick', b'')
    expect(build(mm) == mine and art_file(KEY) + '.pick' in mm.fs and old not in mm.fs and old + '.pick' not in mm.fs, 'a picked cover keeps its picture and its marker under the new name')
    mm = machine(); mm.put(FLAC, only); mm.put(old + '.pick', b'')
    out = build(mm)
    expect(out and decoded(out).size == fit(640, 480, ART) and art_file(KEY) + '.pick' not in mm.fs and old + '.pick' not in mm.fs, 'a marker without its picture goes: the cover made next is not a pick')
    mm = machine(); mm.put(FLAC, only); mm.put(art_file(KEY), mine); mm.put(old + '.pick', b'')
    expect(build(mm, mode=1) == mine and art_file(KEY) + '.pick' in mm.fs and old + '.pick' not in mm.fs, 'a move cut off between the picture and the marker is finished')
    mm = machine(); mm.put(FLAC, only); mm.put(old, mine)
    out = build(mm)
    expect(out and out != mine and decoded(out).size == fit(640, 480, ART) and old not in mm.fs and art_file(KEY) + '.pick' not in mm.fs, 'a cover that was not picked is made again and the old file is removed')
    # the card refuses the move of the picture, or of the marker after it: nothing is made in its place, and the next try moves both
    for bad in (art_file(KEY), art_file(KEY) + '.pick'):
        mm = machine(); mm.put(FLAC, only); mm.put(old, mine); mm.put(old + '.pick', b''); mm.fail = {('rename', bad)}
        got = build(mm)
        expect(got is None and mm.fs.get(old) == mine and old + '.pick' in mm.fs and INFLIGHT not in mm.fs and mm.call(PSYMS['cc_build_missed'], count=1 << 20) == 1, f'a move that fails at {bad[-9:]} leaves the picked cover and makes none')
        mm.fail = set()
        expect(build(mm) == mine and art_file(KEY) + '.pick' in mm.fs and old not in mm.fs and mm.call(PSYMS['cc_build_missed'], count=1 << 20) == 0, 'and the next try moves it')


def play_cover_tests(ctx):
    """Hook 59 (cc_play_embedded / cc_play_folder): parseplaycover_thd's local cover calls write both 264 px and 320 px
    from one decode, without re-locking parse_cover_mutex or touching cc_build state, and fall back to stock on kill switch / error."""
    expect = ctx.expect
    stock = stock_demo_bytes()
    built = built_demo_bytes()
    word_of = lambda b, va: struct.unpack_from('<I', b, pod.fileoff(b, va))[0]
    sites = (pod.PLAY_EMB_SITE, pod.PLAY_EXT_SITE)
    expect(all(word_of(stock, a) == w for a, w, _ in pod.PLAYCOVER_PINS)
           and all(word_of(built, a) == w for a, w, _ in pod.PLAYCOVER_PINS if a not in sites),
           'PLAYCOVER_PINS match stock and built demo (both hook sites apart)')
    expect(MANIFEST['hook_play_embedded'] == {'addr': pod.PLAY_EMB_SITE, 'target': PSYMS['cc_play_embedded']}
           and MANIFEST['hook_play_folder'] == {'addr': pod.PLAY_EXT_SITE, 'target': PSYMS['cc_play_folder']},
           'manifest records both hook 59 sites')
    for site, fn in ((pod.PLAY_EMB_SITE, 'cc_play_embedded'), (pod.PLAY_EXT_SITE, 'cc_play_folder')):
        expect(word_of(built, site) == pod.jal(PSYMS[fn], site), f'{fn}: jal at {site:#x}')

    hi_file = lambda mm, tr=TRACK: mm.read_cstr(p) if (p := mm.call(PSYMS['cc_play_hi_file'], a0=mm.cstr(tr), count=1 << 20)) else None
    is_ours = lambda mm, tr=TRACK: mm.call(PSYMS['cc_play_ours'], a0=mm.cstr(tr), count=1 << 20)

    # 1. Embedded & folder >= 320 px: one decode of source -> 320 px PLAY_HI + 264 px dst, no mutex lock, no TAG_COPY
    for src, label in ((2, 'embedded'), (3, 'folder')):
        m = machine()
        if src == 2: m.taglib_kind, m.taglib_data = 2, picture(640, 480)[0]
        else: m.put(f'{DIR}/cover.jpg', picture(640, 480)[0])
        m.fs[PRIV] = b'busy-cache-worker-copy'
        r, dst = play_extract(m, src)
        expect(r == 1 and dst in m.fs and PLAY_HI in m.fs and not stock_calls(m), f'{label} 640x480: wrote both files without stock ({r})')
        expect(decoded(m.fs[dst]).size == (264, 198) and decoded(m.fs[PLAY_HI]).size == (320, 240) and len(m.fs[dst]) < 92161,
               f'{label} 640x480: 264x198 + 320x240 ({decoded(m.fs[dst]).size}, {decoded(m.fs[PLAY_HI]).size}, {len(m.fs[dst])} B)')
        expect(hi_file(m) == PLAY_HI and is_ours(m) == 1, f'{label}: cc_play_hi_file & cc_play_ours report ready')
        expect(not any(c[0] in ('lock', 'unlock') for c in m.calls), f'{label}: never locks parse_cover_mutex (no deadlock)')
        expect(m.fs.get(PRIV) == b'busy-cache-worker-copy' and PLAY_PRIV not in m.fs, f'{label}: leaves cc_build TAG_COPY untouched')

    # 2. 264 < side < 320 (300x200): keeps 300x200 hi and shrinks 264x176 dst; side <= 264 (264x180, 200x200): native dst only, no PLAY_HI
    for (w, h), want_dst, want_hi in (((300, 200), (264, 176), (300, 200)),
                                      ((264, 180), (264, 180), None),
                                      ((200, 200), (200, 200), None)):
        m = machine(); m.taglib_kind, m.taglib_data = 2, picture(w, h)[0]
        r, dst = play_extract(m, 2)
        expect(r == 1 and decoded(m.fs[dst]).size == want_dst and (decoded(m.fs[PLAY_HI]).size if PLAY_HI in m.fs else None) == want_hi,
               f'{w}x{h}: dst={decoded(m.fs[dst]).size if dst in m.fs else None}, hi={decoded(m.fs[PLAY_HI]).size if PLAY_HI in m.fs else None}')
        expect(is_ours(m) == 1 and (hi_file(m) == PLAY_HI) == (want_hi is not None), f'{w}x{h}: state matches')

    # 3. Kill switch & !home_ready() fall back to stock and unlink stale PLAY_HI
    for label, kw in (('kill switch', {'kill': True}), ('pre-ready boot', {'ready': False})):
        for src in (2, 3):
            m = machine(); m.album_cover = 1; m.extern_cover = 1; m.fs[PLAY_HI] = b'stale'
            if kw.get('kill'): m.fs['/mnt/mmc/m1plus-off'] = b''
            r, _ = play_extract(m, src, ready=kw.get('ready', True))
            want_fn = 'toolsGetAlbumCover' if src == 2 else 'toolsGetExternCover'
            expect(r == 1 and stock_calls(m) == [want_fn] and PLAY_HI not in m.fs and is_ours(m) == 0 and hi_file(m) is None,
                   f'{label} src={src}: passes through to {want_fn} and clears stale PLAY_HI ({stock_calls(m)})')

    # 4. Progressive >4 MP (PV_REFUSED) and corrupt inputs fall back to stock so large covers never become placeholders
    prog = progressive()
    for label, src, setup in (
        ('MP3 embedded', 2, lambda mm: setattr(mm, 'taglib_kind', 2) or setattr(mm, 'taglib_data', prog)),
        ('FLAC embedded', 2, lambda mm: mm.put(FLAC, make_flac([(3, 'image/jpeg', prog)]))),
        ('folder', 3, lambda mm: mm.put(f'{DIR}/cover.jpg', prog)),
    ):
        m = machine(); m.album_cover = 1; m.extern_cover = 1
        setup(m)
        r, _ = play_extract(m, src, track=FLAC if 'FLAC' in label else TRACK)
        want_fn = 'toolsGetAlbumCover' if src == 2 else 'toolsGetExternCover'
        expect(r == 1 and stock_calls(m) == [want_fn] and PLAY_HI not in m.fs and is_ours(m) == 0,
               f'PV_REFUSED {label}: falls back to {want_fn} ({stock_calls(m)})')
    # FLAC with no picture blocks skips taglib/stock embedded so parseplaycover_thd moves straight to folder
    m = machine(); m.put(FLAC, make_flac([])); m.album_cover = 1
    r, _ = play_extract(m, 2, track=FLAC)
    expect(r == 0 and not stock_calls(m), f'FLAC without picture blocks: skips toolsGetAlbumCover ({stock_calls(m)})')
    m = machine(); m.taglib_kind, m.taglib_data, m.album_cover = 2, b'not-a-picture', 1
    r, _ = play_extract(m, 2)
    expect(r == 1 and stock_calls(m) == ['toolsGetAlbumCover'] and is_ours(m) == 0 and hi_file(m) is None,
           'corrupt embedded picture: falls back to toolsGetAlbumCover')
    # Empty folder (no image files): cc_play_folder returns 0 without a redundant toolsGetExternCover scan
    m = machine(); m.extern_cover = 1
    r, _ = play_extract(m, 3)
    expect(r == 0 and not stock_calls(m), f'empty folder: no redundant toolsGetExternCover ({stock_calls(m)})')

    # 5. Stale track / .downpic (src 5) never returns PLAY_HI
    m = machine(); m.taglib_kind, m.taglib_data = 2, picture(600, 600)[0]
    play_extract(m, 2)
    expect(hi_file(m, TRACK) == PLAY_HI and hi_file(m, f'{DIR}/other.mp3') is None, 'cc_play_hi_file matches exact track only')
    m.setword(pod.DATA['COVER_SRC'][0], 5)
    expect(hi_file(m, TRACK) is None and is_ours(m, TRACK) == 0, 'COVER_SRC=5 (.downpic) never returns PLAY_HI')

    # 6. SyncLink byte cap (< 92,161 bytes): a pathological noisy 264x264 JPEG is re-encoded at lower quality
    from PIL import Image
    import random
    rng = random.Random(42)
    noise = Image.frombytes('RGB', (400, 400), bytes(rng.getrandbits(8) for _ in range(400 * 400 * 3)))
    nbuf = io.BytesIO(); noise.save(nbuf, 'JPEG', quality=98, subsampling=0)
    m = machine(); m.taglib_kind, m.taglib_data = 2, nbuf.getvalue()
    r, dst = play_extract(m, 2)
    expect(r == 1 and dst in m.fs and len(m.fs[dst]) < 92161 and PLAY_HI in m.fs,
           f'noisy 400x400 cover capped under SyncLink limit ({len(m.fs.get(dst, b""))} B)')


SECTIONS = [extraction_tests, flac_tests, old_letter_tests, play_cover_tests]
