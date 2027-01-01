"""Get Info (patch/songinfo.c, docs/modules/songinfo.md): songinfo_probe for local tracks (FLAC, WAV, Ogg Vorbis, MPEG with and without an ID3v2 tag, an unreadable container, missing file, no
extension, empty title, CUE tracks) and Navidrome remote / downloaded tracks, the file's own tags and lyrics, plus songinfo_open delegation to lvsonginfo_open. The compiled payload runs under Unicorn; the card is a dict of paths."""
import importlib.util, os, struct
from harness import *   # noqa: F401,F403  (test/patch.py initialises the harness before loading a module)

u8 = undo
META_FMT = '<200s200s200s1100s16s32s16s24s16s24s1100s208s'
META_FIELDS = ('title', 'artist', 'album', 'path', 'fmt', 'rate', 'bits', 'br', 'dur', 'size', 'file', 'cover')
TEXTS = ('album_artist', 'composer', 'lyricist', 'conductor', 'producer', 'remixer', 'genre', 'year', 'track', 'disc', 'bpm', 'grouping', 'compilation', 'label', 'source', 'channels', 'sort_title', 'sort_artist', 'sort_album',
         'sort_album_artist', 'sort_composer', 'added', 'modified', 'comments', 'copyright')   # songinfo.h's GI_*
TEXTS_AT = struct.calcsize(META_FMT)
POOL_AT = TEXTS_AT + 2 * len(TEXTS) + 2
META_SIZE = POOL_AT + 5120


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
    vals = [s.split(b'\0', 1)[0].decode('utf-8') for s in struct.unpack_from(META_FMT, raw)]
    at = struct.unpack_from(f'<{len(TEXTS)}H', raw, TEXTS_AT)
    vals += [raw[POOL_AT + a:].split(b'\0', 1)[0].decode('utf-8') for a in at]
    return ret, dict(zip(META_FIELDS + TEXTS, vals))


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


def tag_tests(ctx):
    """3. The file's own tags: what a folder's record lacks, every text of songinfo.h's GI_*, and who has no tags of their own."""
    expect = ctx.expect
    path = '/mnt/mmc/Music/Somewhere/06 Song.flac'
    tags = {O['TAGINFO_' + k]: v for k, v in dict(ALBUM='The Album', ARTIST='The Band', ALBUM_ARTIST='Various Artists', GENRE='J-Pop', TITLE='The Song', COMPOSER='Ann Lee', YEAR=1993, TRACK=6, DISC=1).items()}
    props = {'TRACKNUMBER': ['6/10'], 'DISCNUMBER': ['1'], 'DISCTOTAL': ['2'], 'LYRICIST': ['Joe Park', 'Ann Lee'], 'COMPILATION': ['1'], 'ORGANIZATION': ['A Label'], 'TITLESORT': ['Song, The'], 'ARTISTSORT': ['The Band'],
             'COMPOSERSORT': ['Lee, Ann'], 'COMMENT': ['  First line\nsecond\tline  '], 'COPYRIGHT': ['\u2117 1993 A Label'], 'MOOD': ['Calm']}

    def tagged(at=path, tags=tags, props=props, audio=(225, 980, 44100, 2, 16), data=None, rec=None):
        m = machine(at, data or flac(), size=30_000_000, **(rec or dict(title='', artist='', album='', name=os.path.basename(at))))
        m.tag_file(at, tags, props, audio); m.mtimes = {at: (1788224460, 30_000_000, 0)}
        return m
    m = tagged(); _, d = probe(m)
    expect((d['title'], d['artist'], d['album']) == ('The Song', 'The Band', 'The Album'), f'a record with only a file name takes title, artist and album from the tags ({d})')
    want = dict(album_artist='Various Artists', composer='Ann Lee', lyricist='Joe Park, Ann Lee', genre='J-Pop', year='1993', track='6 / 10', disc='1 / 2', compilation='Yes', label='A Label', channels='Stereo',
                sort_title='Song, The', sort_artist='', sort_composer='Lee, Ann', comments='First line\nsecond line', copyright='(P) 1993 A Label', source='', conductor='', bpm='', file=path)
    expect({k: d[k] for k in want} == want, f'every other tag; a sort name equal to the name is left out ({ {k: (d[k], want[k]) for k in want if d[k] != want[k]} })')
    expect(d['modified'].endswith('2026') and d['added'] == '', f'the file\'s date, and no Date Added for a file the library does not know ({d["modified"]!r}, {d["added"]!r})')
    expect(d['br'] == '980 kbps' and not m.tag_lists, f'TagLib\'s bitrate, every list freed ({d["br"]}, {m.tag_lists})')
    expect([c[0] for c in m.calls].count('toolsGetMusicInfo') == 1 and not [c for c in m.calls if c[0] == 'taglib_file_new'], 'one open for all of it')

    m = tagged(rec=dict(title='Library Title', artist='Library Artist', album='Library Album')); m.setword(m.rec + O['REC_TIME_CREATE'], 1788221040); _, d = probe(m)
    expect((d['title'], d['artist'], d['album']) == ('Library Title', 'Library Artist', 'Library Album') and d['added'].endswith('2026'), f'a library record keeps its names, and has Date Added ({d})')
    m = tagged(tags=tags | {O['TAGINFO_ALBUM_ARTIST']: 'The Band'}, props={'ALBUMARTISTSORT': ['Band, The'], 'ARTISTSORT': ['Band, The'], 'COMPILATION': ['0']}); _, d = probe(m)
    expect(d['album_artist'] == '' and d['sort_artist'] == 'Band, The' and d['sort_album_artist'] == '' and d['compilation'] == '' and d['track'] == '6', f'an album artist like the artist is left out, its sort name too ({d})')
    long = tagged(props={'COMMENT': ['\u6b4c' * 400]}); _, d = probe(long)
    expect(0 < len(d['comments']) <= 213 and set(d['comments']) == {'\u6b4c'}, f'a long comment is cut on a character ({len(d["comments"])})')
    m = tagged(tags=tags | {O['TAGINFO_ALBUM_ARTIST']: 'a' * 127, O['TAGINFO_COMPOSER']: 'c' * 255, O['TAGINFO_GENRE']: 'g' * 127}, props={f: ['x' * 255] for f in ('LYRICIST', 'CONDUCTOR', 'PRODUCER', 'REMIXER', 'GROUPING', 'LABEL', 'TITLESORT', 'ARTISTSORT', 'ALBUMSORT', 'ALBUMARTISTSORT', 'COMPOSERSORT', 'COPYRIGHT', 'BPM')} | {'COMMENT': ['y' * 639]})
    ret, d = probe(m)
    expect(ret == 0 and [len(d[k]) for k in ('album_artist', 'composer', 'genre', 'lyricist', 'copyright', 'comments')] == [127, 255, 127, 255, 255, 639] and d['year'] == '1993' and d['modified'] and d['channels'] == 'Stereo', f'every tag at its longest has room ({ {k: len(v) for k, v in d.items()} })')

    m4a = '/mnt/mmc/Music/a.m4a'
    for bits, want in ((16, ''), (24, '24-bit')):
        m = tagged(m4a, audio=(225, 256, 44100, 2, bits), data=bytes(64)); _, d = probe(m)
        expect((d['rate'], d['bits'], d['br'], d['dur']) == ('44.1 kHz', want, '256 kbps', '3:45'), f'M4A, {bits} bits: TagLib\'s figures; 16 may be AAC and is not shown ({d})')
    m = tagged('/mnt/mmc/Music/a.ape', audio=(225, 800, 44100, 1, 16), data=bytes(64)); _, d = probe(m)
    expect((d['bits'], d['channels']) == ('16-bit', 'Mono'), f'a lossless container has its depth ({d})')

    m = tagged(m4a, data=bytes(64)); lib = m.tag_code - 0x10000; m.u.mem_write(lib + pod.TAGC['KEYS'][1], bytes(4)); _, d = probe(m)
    expect(not [c for c in m.calls if c[0] in ('taglib_file_audioproperties', 'tag_keys')] and d['rate'] == '' and d['genre'] == 'J-Pop', f'a library that is not the pinned one: nothing of its objects is called ({d})')

    m = tagged(rec=dict(title='Two', artist='A', album='B')); m.setword(m.rec + O['REC_CUE_START'], 60); m.setword(m.rec + O['REC_CUE_END'], 180); _, d = probe(m)
    expect(d['file'] == d['genre'] == d['track'] == d['comments'] == '' and d['channels'] == 'Stereo', f'a CUE track: the file\'s tags are the disc\'s ({d})')
    m = tagged('/mnt/mmc/Podcasts/Show/1.mp3', data=mp3(), rec=dict(title='One', artist='Show', album='')); _, d = probe(m)
    expect(d['file'] == d['genre'] == '', f'a podcast episode: no tags ({d})')

    spec = importlib.util.spec_from_file_location('podtest_sbdl', os.path.join(os.path.dirname(os.path.abspath(__file__)), 'sbdl.py'))
    SD = importlib.util.module_from_spec(spec); spec.loader.exec_module(SD)
    def navidrome(down, suffix='flac', data=None, audio=(185, 900, 44100, 2, 16), **row):
        t = SD.track('t9', 'Nine', suffix); local = f'{SD.MUSIC}/{SD.name_of(t)}'
        m = machine('nd://t9', None, title='Nine', artist='The Artist', album='The Album'); m.setword(m.rec + 0x28, m.cstr(f't\t185\t{suffix}\t0\tcv9\tal1'))
        m.fs[f'{SA.ND}/al/al1.idx'] = SA.cache_file('track', [SA.row('track', **(dict(id='t9', title='Nine', artist='The Artist', album='The Album', album_id='al1', cover='cv9', suffix=suffix, seconds=185, track=9, disc=1, year=2019,
                                                                  size=30_000_000, bitrate=900, sample_rate=44100, bit_depth=16, created=1788221040) | row))])
        if down:
            m.fs[local] = data or flac(); m.files[local] = 30_000_000; m.tag_file(local, {O['TAGINFO_GENRE']: 'Jazz', O['TAGINFO_TRACK']: 9}, {'TRACKTOTAL': ['12']}, audio)
            m.fs[SD.IDX] = ('M1PLUS-DL 1\n' + '\t'.join(f'{k}={v}' for k, v in (('i', 't9'), ('t', 'Nine'), ('p', SD.name_of(t)), ('w', 30_000_000), ('x', suffix), ('l', 185))) + '\n').encode()
        return probe(m)[1], local
    SA = sibling('sbapi')
    d, _ = navidrome(False)
    expect((d['source'], d['year'], d['track'], d['disc'], d['genre'], d['file']) == ('Navidrome', '2019', '9', '1', '', '') and d['added'].endswith('2026'), f'a streamed Navidrome track: the server\'s figures ({d})')
    d, local = navidrome(True)
    expect((d['source'], d['year'], d['track'], d['genre'], d['file']) == ('Navidrome', '2019', '9 / 12', 'Jazz', local), f'a downloaded one: its tags first, the server\'s for the rest ({d})')

    d, _ = navidrome(True, 'm4a', bytes(64), (185, 900, 96000, 2, 24), sample_rate=0, bit_depth=0, bitrate=0)
    expect((d['rate'], d['bits'], d['br'], d['channels']) == ('96 kHz', '24-bit', '900 kbps', 'Stereo'), f'a downloaded M4A the server says nothing about: TagLib\'s figures ({d})')
    d, _ = navidrome(True, 'm4a', bytes(64), (-1, -1, -1, -1, -1), sample_rate=0, bit_depth=0)
    expect((d['rate'], d['bits'], d['channels']) == ('', '', ''), f'figures TagLib does not know are left out ({d})')


def lyrics_tests(ctx):
    """4. songinfo_lyrics: the words of the .lrc beside a song, else of its tags, in every encoding the player reads."""
    expect = ctx.expect
    path = '/mnt/mmc/Music/Somewhere.v2/a.flac'
    def words(files, at=path):
        m = machine(at, flac(), size=1000); m.fs.update(files)
        r = m.call(PSYMS['songinfo_lyrics'], a0=m.cstr(at), count=900000000)
        return undo(m.read_cstr(r)) if r else None
    lrc = path[:-4] + 'lrc'
    text = '[ti:x]\r\n[00:02.00]\u4e8c\r\n[00:01.00]\u4e00\r\n\r\n[00:03.00]\r\n[00:04.00]<00:04.00>\u56db <00:04.50>four'
    want = '\u4e00\n\u4e8c\n\n\u56db four'
    for name, data in (('UTF-8', text.encode()), ('UTF-8 with a BOM', b'\xef\xbb\xbf' + text.encode()), ('UTF-16', b'\xff\xfe' + text.encode('utf-16-le')), ('UTF-16 BE', b'\xfe\xff' + text.encode('utf-16-be')), ('GBK', text.encode('gb18030'))):
        got = words({lrc: data})
        expect(got == want, f'{name}: the lines by time without times or word marks, one blank line between verses ({got})')
    expect(words({path[:-4] + 'LRC': b'[00:01.00]upper'}) == 'upper', 'the .LRC spelling')
    expect(words({lrc: b'One\n\n\nTwo [x2]'}) == 'One\n\nTwo [x2]', 'a text without times as it is')
    expect(words({}) is None and words({lrc: b''}) is None and words({lrc: b'[ti:x]\n[00:01.00]\n'}) is None, 'no file, an empty one and one with no words: none')
    big = '\n'.join(f'[00:{i % 60:02d}.00]' + '\u6b4c' * 30 for i in range(200))
    got = words({lrc: big.encode('gb18030')})
    expect(got and got.split('\n') == ['\u6b4c' * 30] * 200, f'a long GBK file is converted whole, piece by piece ({got and len(got)})')
    for text in ('x' + '\u6b4c' * 2000, '\u6b4c' * 300 + '\u3406\U00020000' * 400 + 'a'):   # (two and four byte characters across every cut)
        got = words({lrc: f'[00:01.00]{text}\n[00:02.00]end'.encode('gb18030')})
        expect(got == text + '\nend', f'a GBK line longer than one piece is whole and the lines after it stay ({got and len(got)} of {len(text) + 4})')
    tag = b'LYRICS=' + '[00:01.00]\u6b4c'.encode(); body = struct.pack('<I', 0) + struct.pack('<I', 1) + struct.pack('<I', len(tag)) + tag
    data = bytearray(flac()[:42]) + bytes([0x84]) + len(body).to_bytes(3, 'big') + body + bytes(64)
    expect(words({path: bytes(data)}) == '\u6b4c' and words({path: bytes(data), lrc: b'[00:01.00]beside'}) == 'beside', 'the song\'s own lyrics, after the file beside it')


SECTIONS = [probe_tests, tidal_tests, entry_tests, tag_tests, lyrics_tests]
