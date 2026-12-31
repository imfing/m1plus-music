"""Get Info (patch/songinfo.c, docs/modules/songinfo.md): songinfo_probe for local tracks (FLAC, WAV, Ogg Vorbis, MPEG with and without an ID3v2 tag, an unreadable container, missing file, no
extension, empty title, CUE tracks) and Navidrome remote / downloaded tracks, plus songinfo_open delegation to lvsonginfo_open. The compiled payload runs under Unicorn; the card is a dict of paths."""
import importlib.util, os, struct
from harness import *   # noqa: F401,F403  (test/patch.py initialises the harness before loading a module)

u8 = undo
META_FMT = '<200s200s200s1100s16s32s16s24s16s24s208s'
META_FIELDS = ('title', 'artist', 'album', 'path', 'fmt', 'rate', 'bits', 'br', 'dur', 'size', 'cover')
META_SIZE = struct.calcsize(META_FMT)


def flac(rate=44100, bits=16, channels=2, total=44100 * 185):
    """fLaC + the STREAMINFO block header and body (34 bytes): 20 bits of rate, 3 of channels - 1, 5 of bits - 1, 36 of samples."""
    packed = rate << 44 | (channels - 1) << 41 | (bits - 1) << 36 | total
    return b'fLaC' + bytes([0, 0, 0, 34]) + struct.pack('>HH', 4096, 4096) + bytes(6) + packed.to_bytes(8, 'big') + bytes(16) + bytes(64)


def wav(rate=48000, bits=24):
    fmt = struct.pack('<HHIIHH', 1, 2, rate, rate * 2 * bits // 8, 2 * bits // 8, bits)
    return b'RIFF' + struct.pack('<I', 4096) + b'WAVE' + b'LIST' + struct.pack('<I', 6) + bytes(6) + b'fmt ' + struct.pack('<I', 16) + fmt + b'data' + bytes(64)


def ogg(rate=44100):
    return b'OggS' + bytes([0, 2]) + bytes(8) + bytes(4) + bytes(4) + bytes(4) + bytes([1, 30]) + b'\x01vorbis' + struct.pack('<IBIII', 0, 2, rate, 0, 0) + bytes(64)


def mp3(tag=0, rate_idx=0):
    """An ID3v2 tag of `tag` body bytes (0: none), then padding and an MPEG 1 layer III frame header at 128 kbps."""
    head = b''
    if tag:
        size = bytes([(tag >> 21) & 0x7f, (tag >> 14) & 0x7f, (tag >> 7) & 0x7f, tag & 0x7f])
        head = b'ID3\x03\x00\x00' + size + bytes(tag)
    return head + bytes(5) + bytes([0xff, 0xfb, 0x90 | rate_idx << 2, 0x00]) + bytes(64)


def machine(path, data, size=None, secs=None, **rec_kw):
    m = ListMachine()
    if data is not None:
        m.fs[path] = data
        if size is not None: m.files[path] = size
    if secs is not None: m.durations[path] = secs
    m.rec = m.record(path=path, **rec_kw)
    return m


def probe(m, rec=None):
    out = m.alloc(META_SIZE)
    m.calls.clear()
    ret = m.call(PSYMS['songinfo_probe'], a0=m.rec if rec is None else rec, a1=out, count=900000000)
    raw = bytes(m.u.mem_read(out, META_SIZE))
    vals = [s.split(b'\0', 1)[0].decode('utf-8') for s in struct.unpack(META_FMT, raw)]
    return ret, dict(zip(META_FIELDS, vals))


def probe_tests(ctx):
    """1. songinfo_probe: local formats, CUE tracks, edge cases, and Navidrome remote / downloaded tracks."""
    expect = ctx.expect
    # NULL args -> -1
    m = machine('/mnt/mmc/Music/a.flac', flac(), size=30_000_000)
    expect(m.call(PSYMS['songinfo_probe'], a0=0, a1=m.alloc(META_SIZE), count=4000000) == 0xffffffff, 'NULL rec: -1')
    expect(m.call(PSYMS['songinfo_probe'], a0=m.rec, a1=0, count=4000000) == 0xffffffff, 'NULL out: -1')

    # FLAC, 44.1 kHz / 16-bit, 3:05, 30 MB
    path = '/mnt/mmc/Music/Artist/Album/01 Track.flac'
    m = machine(path, flac(), size=30_000_000, title='A Long Song', artist='The Artist', album='The Album')
    ret, d = probe(m)
    expect(ret == 0 and d['title'] == 'A Long Song' and d['artist'] == 'The Artist' and d['album'] == 'The Album' and d['path'] == path.replace('/mnt/mmc', 'SD:'),
           f'header strings and path copied ({d})')
    expect(d['fmt'] == 'FLAC' and d['rate'] == '44.1 kHz' and d['bits'] == '16-bit' and d['br'] == '1297 kbps' and d['dur'] == '3:05' and d['size'] == '30.0 MB',
           f'FLAC: 44.1 kHz / 16-bit from STREAMINFO, 3:05 from total samples, 30.0 MB, 1297 kbps ({d})')
    expect(('taglib_file_new', path, 1) not in m.calls, 'FLAC: TagLib is not opened (STREAMINFO has the length)')

    # 96 kHz / 24-bit, 176.4 kHz > 1 hr & > 1 GB, 22.05 kHz / 8-bit < 1 KB
    m = machine(path, flac(96000, 24, total=96000 * 61), size=61_000_000)
    _, d = probe(m)
    expect(d['rate'] == '96 kHz' and d['bits'] == '24-bit' and d['dur'] == '1:01' and d['size'] == '61.0 MB', f'FLAC 96 kHz / 24-bit ({d})')
    m = machine(path, flac(176400, 24, total=176400 * 3725), size=1_230_000_000)
    _, d = probe(m)
    expect(d['rate'] == '176.4 kHz' and d['bits'] == '24-bit' and d['dur'] == '1:02:05' and d['size'] == '1.23 GB', f'FLAC 176.4 kHz, > 1 hr, > 1 GB ({d})')
    m = machine(path, flac(22050, 8, total=22050 * 10), size=999)
    _, d = probe(m)
    expect(d['rate'] == '22.05 kHz' and d['bits'] == '8-bit' and d['size'] == '999 B', f'22.05 kHz / 8-bit, < 1 KB ({d})')

    # WAV
    p2 = '/mnt/mmc/Music/x.wav'
    m = machine(p2, wav(), size=5_760_000, secs=20)
    _, d = probe(m)
    expect(d['fmt'] == 'WAV' and d['rate'] == '48 kHz' and d['bits'] == '24-bit' and d['dur'] == '0:20' and d['size'] == '5.8 MB' and d['br'] == '2304 kbps',
           f'WAV: fmt chunk past LIST chunk, TagLib length, 2304 kbps ({d})')

    # Ogg Vorbis
    p3 = '/mnt/mmc/Music/y.ogg'
    m = machine(p3, ogg(32000), size=480_000, secs=240)
    _, d = probe(m)
    expect(d['fmt'] == 'OGG' and d['rate'] == '32 kHz' and d['bits'] == '' and d['br'] == '16 kbps' and d['dur'] == '4:00',
           f'Ogg Vorbis: rate from identification header and no bit depth ({d})')

    # MP3: no tag, after ID3v2 tags, and skipping bogus sync
    p4 = '/mnt/mmc/Music/z.mp3'
    m = machine(p4, mp3(), size=3_840_000, secs=240)
    _, d = probe(m)
    expect(d['fmt'] == 'MP3' and d['rate'] == '44.1 kHz' and d['bits'] == '' and d['br'] == '128 kbps' and d['dur'] == '4:00' and d['size'] == '3.8 MB'
           and ('taglib_file_new', p4, 1) in m.calls, f'MP3 without tag: first frame rate, average bitrate, TagLib length ({d})')
    for tag, idx, want in ((300, 1, '48 kHz'), (5000, 0, '44.1 kHz'), (70000, 2, '32 kHz')):
        m = machine(p4, mp3(tag, idx), size=3_840_000, secs=240)
        _, d = probe(m)
        expect(d['rate'] == want, f'MP3 after ID3v2 tag of {tag} bytes: {want} ({d["rate"]})')
    m = machine(p4, bytes([0xff, 0xfb, 0x90, 0x00]) + bytes(500) + bytes([0xff, 0xfb, 0x94, 0x00]) + bytes(300), size=3_840_000, secs=240)
    _, d = probe(m)
    expect(d['rate'] == '48 kHz', f'MP3: lone sync without following frame header skipped ({d["rate"]})')

    # Unreadable container (M4A) + fake MPEG sync inside free box
    p5 = '/mnt/mmc/Music/w.m4a'
    m = machine(p5, bytes(100), size=4_800_000, secs=240)
    _, d = probe(m)
    expect(d['fmt'] == 'M4A' and d['rate'] == '' and d['bits'] == '' and d['br'] == '160 kbps' and d['dur'] == '4:00' and d['size'] == '4.8 MB',
           f'unreadable header: no rate/bits ({d})')
    m = machine(p5, bytes(4) + b'ftypM4A ' + bytes(8) + b'free' + bytes([0xff, 0xfb, 0x90, 0x00]) + bytes(64), size=4_800_000, secs=240)
    _, d = probe(m)
    expect(d['rate'] == '', f'M4A with MPEG-like bytes: no Sample Rate ({d["rate"]})')

    # Missing file, no extension, dot in folder name, empty title fallback
    m = machine('/mnt/mmc/Music/gone.flac', None)
    _, d = probe(m)
    expect(d['fmt'] == 'FLAC' and d['rate'] == '' and d['dur'] == '' and d['size'] == '' and d['path'] == 'SD:/Music/gone.flac'
           and ('taglib_file_new', '/mnt/mmc/Music/gone.flac', 1) not in m.calls, f'missing file: Format and Path only ({d})')
    for noext in ('/mnt/mmc/Music/noext', '/mnt/mmc/Music/dir.v2/noext'):
        m = machine(noext, None)
        _, d = probe(m)
        expect(d['fmt'] == '' and d['path'] == noext.replace('/mnt/mmc', 'SD:'), f'{noext}: no Format ({d["fmt"]!r})')
    m = machine(path, flac(), size=1_000_000, title='', name='01 Track.flac')
    _, d = probe(m)
    expect(d['title'] == '01 Track.flac', f'empty title falls back to file name ({d["title"]!r})')

    # CUE tracks
    m = machine(path, flac(), size=30_000_000)
    m.setword(m.rec + O['REC_CUE_START'], 60); m.setword(m.rec + O['REC_CUE_END'], 180)
    _, d = probe(m)
    expect(d['dur'] == '2:00' and d['br'] == '' and d['size'] == '30.0 MB', f'CUE track with both ends: its length, no bitrate ({d})')
    m = machine(path, flac(), size=30_000_000)
    m.setword(m.rec + O['REC_CUE_START'], 100)
    _, d = probe(m)
    expect(d['dur'] == '1:25' and d['br'] == '', f'last CUE track: file length minus start, no bitrate ({d})')

    # Navidrome remote and downloaded tracks
    spec = importlib.util.spec_from_file_location('podtest_sbapi', os.path.join(os.path.dirname(os.path.abspath(__file__)), 'sbapi.py'))
    SA = importlib.util.module_from_spec(spec); spec.loader.exec_module(SA)
    meta = 't\t185\tflac\t0\tcv9\tal1'
    m = machine('nd://t9', None, title='Nine', artist='The Artist', album='The Album')
    m.setword(m.rec + 0x28, m.cstr(meta))
    m.fs[f'{SA.ND}/al/al1.idx'] = SA.cache_file('track', [SA.row('track', id='t9', title='Nine', artist='The Artist', album='The Album', album_id='al1', cover='cv9', suffix='flac', seconds=185, track=9, disc=1,
                                                              size=30_000_000, bitrate=900, sample_rate=96000, bit_depth=24)])
    _, d = probe(m)
    expect(d['title'] == 'Nine' and d['artist'] == 'The Artist' and d['album'] == 'The Album' and d['path'] == ''
           and d['fmt'] == 'FLAC' and d['rate'] == '96 kHz' and d['bits'] == '24-bit' and d['br'] == '900 kbps' and d['dur'] == '3:05' and d['size'] == '30.0 MB',
           f'remote track: server metadata, empty path ({d})')
    expect(not [c for c in m.calls if c[0] in ('taglib_file_new', 'dur_probe') or (c[0] in ('open', 'fopen') and str(c[1]).startswith('nd://'))],
           'remote track: no file read, no TagLib')
    m = machine('nd://t9', None, title='Nine')
    m.setword(m.rec + 0x28, m.cstr(meta))
    _, d = probe(m)
    expect(d['fmt'] == 'FLAC' and d['dur'] == '3:05' and d['rate'] == '' and d['br'] == '' and d['size'] == '' and d['path'] == '',
           f'remote without cached row: Format and Duration from record ({d})')
    m = machine('nd://t9', None, title='Nine')
    m.setword(m.rec + 0x28, m.cstr('t\t0\tmp3\t0\t\t'))
    _, d = probe(m)
    expect(d['fmt'] == 'MP3' and d['dur'] == '' and d['br'] == '' and d['rate'] == '', f'remote minimal record: Format alone ({d})')

    spec = importlib.util.spec_from_file_location('podtest_sbdl', os.path.join(os.path.dirname(os.path.abspath(__file__)), 'sbdl.py'))
    SD = importlib.util.module_from_spec(spec); spec.loader.exec_module(SD)
    t = SD.track('t9', 'Nine', 'flac')
    local = f'{SD.MUSIC}/{SD.name_of(t)}'
    m = machine('nd://t9', None, title='Nine')
    m.setword(m.rec + 0x28, m.cstr(meta))
    m.fs[local] = flac(); m.files[local] = 30_000_000
    m.fs[SD.IDX] = ('M1PLUS-DL 1\n' + '\t'.join(f'{k}={v}' for k, v in (('i', 't9'), ('t', 'Nine'), ('p', SD.name_of(t)), ('w', 30_000_000), ('x', 'flac'), ('l', 185))) + '\n').encode()
    _, d = probe(m)
    expect(d['path'] == local.replace('/mnt/mmc', 'SD:') and d['rate'] == '44.1 kHz' and d['bits'] == '16-bit' and d['size'] == '30.0 MB',
           f'remote downloaded track: local path and header fields filled from file ({d})')


def tidal_tests(ctx):
    """A TIDAL track is no file: its own cover, the figures of the chosen Streaming Quality, its length, and no Location."""
    expect = ctx.expect
    def track(hires, quality, cached=True):
        m = machine('td://77', None, title='Nine', artist='The Artist', album='The Album')
        m.setword(m.rec + 0x28, m.cstr(f't\t185\tab-cd\t5\t6\t{hires}'))  # REC_META
        m.call(PSYMS['tda_quality_set'], a0=quality, count=4000000)
        buf = m.alloc(128); m.wifi = 4
        m.call(PSYMS['tda_cover_get'], a0=m.cstr('ab-cd'), a1=buf, a2=128, count=4000000)
        path = m.read_cstr(buf)
        if cached: m.present.add(path); m.fs[path] = b'jpg'
        return m, 'file://' + path
    for hires, q, want in ((0, 2, ('FLAC', '44.1 kHz', '16-bit', '')), (0, 3, ('FLAC', '44.1 kHz', '16-bit', '')), (1, 3, ('FLAC', '', '', '')),
                           (1, 1, ('AAC', '', '', '320 kbps')), (0, 0, ('AAC', '', '', '96 kbps'))):
        m, cover = track(hires, q)
        ret, d = probe(m)
        expect(ret == 0 and tuple(d[k] for k in ('fmt', 'rate', 'bits', 'br')) == want, f'quality {q}, hi-res {hires}: {want} ({d})')
        expect(d['cover'] == cover and d['dur'] == '3:05' and d['path'] == '' and d['size'] == '', f'its cover and length, no Location ({d})')
    expect(probe(track(0, 2, cached=False)[0])[1]['cover'] == cover, 'a cover still on its way is named, for the page to wait for')


def entry_tests(ctx):
    """2. songinfo_open: NULL rec returns -1; valid rec delegates directly to lvsonginfo_open."""
    expect = ctx.expect
    m = machine('/mnt/mmc/Music/a.flac', flac(), size=30_000_000)
    expect(m.call(PSYMS['songinfo_open'], a0=0, count=4000000) == 0xffffffff, 'NULL rec returns -1')
    for rc in (0, -1):
        m = machine('/mnt/mmc/Music/a.flac', flac(), size=30_000_000)
        seen = []
        orig = m._hook
        at = PSYMS['lvsonginfo_open']
        m.handlers[at] = 'lvsonginfo_open_trap'

        def hook(u, address, size, d, _orig=orig, _at=at, _rc=rc, _seen=seen):
            if address != _at: return _orig(u, address, size, d)
            _seen.append(u.reg_read(UC_MIPS_REG_A0))
            u.reg_write(UC_MIPS_REG_V0, _rc & 0xffffffff)
            u.reg_write(UC_MIPS_REG_PC, u.reg_read(UC_MIPS_REG_RA))

        m._hook = hook
        m.calls.clear()
        got = m.call(PSYMS['songinfo_open'], a0=m.rec, count=4000000) & 0xffffffff
        expect(seen == [m.rec] and got == (rc & 0xffffffff) and ('window_open', 'm1plus_songinfo') not in m.calls,
               f'songinfo_open delegates to lvsonginfo_open (rc={rc}, got={got:#x}, seen={seen})')


SECTIONS = [probe_tests, tidal_tests, entry_tests]
