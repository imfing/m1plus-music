"""The Queue shared headless helpers (patch/queuepage.c, patch/queueshare.h, used by LVGL Queue patch/lvqueue.c):
track & history text (qp_text, qp_htext), stream & server checks (qp_stream, qp_srv), cover key & cover map lookup
(qp_key, qp_hkey, cc_cmap_*), podcast & audiobook cover URLs (qp_ep_url, qp_book_url), folder playback & History
blocks (qp_fold_row, qp_hshow_row, qp_hread, qp_folder, qp_hist_play), repeat cycling (qp_next_repeat), Up Next
clearing & row edits (qp_can_edit, qp_do_clear, qp_edit_toast, qp_row_act, pod_clear_upnext, pod_clear_ready),
and the libcstl / DLNA / gapless pins."""
import functools, os, random, struct
import qhist_model as QHM
from harness import *   # noqa: F401,F403  (test/patch.py initialises the harness before loading a module)

CMAP_MAX = cdefs.defines(os.path.join(ROOT, 'patch', 'covercache.h'), ['CC_CMAP_MAX'])['CC_CMAP_MAX']
SG = sibling('songs')
RM = sibling('rowmenu')

PLAY_QUEUE, FORCE = pod.DATA['PLAY_QUEUE'][0], pod.DATA['FORCE_REFRESH'][0]
FLAG_FILE = '/mnt/data/m1plus/playback-shuffle'
flag_on = lambda m: m.fs.get(FLAG_FILE) == b'1\n'
NAMES = ['So What', 'Freddie Freeloader', 'Blue in Green', 'All Blues', 'Flamenco Sketches', 'Chorus Complains', 'Come Together', 'Something', 'Hey Jude', 'Let It Be']
EP_S, EP_B, EP_N = '/mnt/mmc/Podcasts/Story Show', '/mnt/mmc/podcasts/Big Show', '/mnt/mmc/podcasts/Bare Show'
AB = '/mnt/mmc/Audiobooks'
FOLDER = '/mnt/mmc/Music/Abbey Road'
HFILE = '/mnt/mmc/.m1plus/queue-history'
HP = lambda k: f'/mnt/mmc/h/{k}.flac'
QH_DISP = O['QH_DISP']
QH_SIZE = 12 + 3 * QH_DISP
RMQ_NEXT, RMQ_AFTER, RMQ_REMOVE = 0, 1, 2
POD_EDIT_OK, POD_EDIT_RANGE, POD_EDIT_DLNA, POD_EDIT_LIBCSTL = 1, -1, -2, -3


def hist_file(entries):
    """The log as patch/qhist.c writes it: the magic line, then one line a song, the oldest first. An entry is (ckey, cue, title, artist, album, path)."""
    return (QHM.MAGIC + '\n').encode() + b''.join(QHM.line(*e).encode() + b'\n' for e in entries)


class QM(SG.SongsMachine):
    """The Songs machine plus what Queue helpers call: play type, start_playqueue, gapless mode, server track hooks, file reads for cover checks."""
    ptype = 0

    def __init__(self, *a, **k):
        super().__init__(*a, **k)
        for n in ('mclGetPlayType', 'start_playqueue', 'mclSetGaplessMode'): self.handlers[pod.FUNCTIONS[n][2]] = n
        self.install_libcstl()
        self.sbtrack = {}
        self.handlers[PSYMS['sba_rec_track']] = 'sba_rec_track'
        self.pics, self.pic_fp, self.dir_log = {}, {}, []

    def _hook(self, u, address, size, _):
        name = self.handlers.get(address, '')
        a0 = u.reg_read(UC_MIPS_REG_A0)
        a1, a2, a3 = (u.reg_read(r) for r in (UC_MIPS_REG_A1, UC_MIPS_REG_A2, UC_MIPS_REG_A3))
        if name == 'opendir': self.dir_log.append(self.read_cstr(a0))
        if name == 'mclGetPlayType': ret = self.ptype
        elif name == 'sba_rec_track':
            rid = a0 - (1 << 32) if a0 >= 1 << 31 else a0; ret = self.cstr(self.sbtrack.get(rid, ''))
        elif name == 'fopen' and self.read_cstr(a0) in self.pics:
            path = self.read_cstr(a0); self.calls.append(('fopen', path, self.read_cstr(a1))); ret = self.alloc(4); self.pic_fp[ret] = [path, 0]
        elif name == 'fseek' and a0 in self.pic_fp: self.pic_fp[a0][1] = a1; ret = 0
        elif name == 'fread' and a3 in self.pic_fp:
            path, pos = self.pic_fp[a3]; data = self.pics[path][pos:pos + a1 * a2]
            if data: self.u.mem_write(a0, data)
            self.pic_fp[a3][1] += len(data); ret = len(data) // a1
        elif name == 'fclose' and a0 in self.pic_fp: self.pic_fp.pop(a0); ret = 0
        elif name == 'mclSetGaplessMode':
            self.calls.append(('mclSetGaplessMode', a0)); self.u.mem_write(pod.DATA['MCL_GAPLESS'][0], bytes((a0 & 255,)))
            if a0 == 0 and self.word(pod.DATA['MCL_PRELOAD'][0]) == 1: self.setword(pod.DATA['MCL_PRELOAD'][0], -1); self.calls.append(('closegapless',))
            ret = 0
        elif name == 'start_playqueue': self.calls.append(('start_playqueue', a0)); self.play_pos = a0; ret = 0
        else: return super()._hook(u, address, size, _)
        u.reg_write(UC_MIPS_REG_V0, ret & 0xffffffff); u.reg_write(UC_MIPS_REG_PC, u.reg_read(UC_MIPS_REG_RA))


class UpNextQM(RM.Trap, QM):
    """QM with rowmenu.py's trapped upnext_add that inserts rows right after the playing song on ADDED + Play Next."""
    def _hook(self, u, address, size, _):
        name, a0, a1 = self.handlers.get(address), u.reg_read(UC_MIPS_REG_A0), u.reg_read(UC_MIPS_REG_A1)
        if name == 'upnext_add' and self.up_ret == RM.ADDED and a1 == 0:
            self.deques[self.word(PLAY_QUEUE)][self.play_pos + 1:self.play_pos + 1] = list(self.deques.get(a0, []))
        if name == 'free': self.__dict__.setdefault('frees', []).append(a0)
        r = super()._hook(u, address, size, _)
        if name == 'calloc': self.__dict__.setdefault('allocs', []).append((a0 * a1, u.reg_read(UC_MIPS_REG_V0)))
        return r


def queue_machine(n=6, pos=1, titles=None, cover=True, cues=(), tracks=None, library=None, paths=None):
    """A headless queue machine with an n-track queue at pos and optional cover cache / library album records."""
    m = QM()
    recs = []
    for i in range(n):
        title = titles[i] if titles else NAMES[i % len(NAMES)] if n <= len(NAMES) else f'Track {i + 1}'
        artist, album = tracks[i] if tracks else (f'Artist {i // 3}', f'Album {i // 3}')
        path = paths[i] if paths else f'/mnt/mmc/m/{i}.flac'
        r = m.record(album=album, artist=artist, path=path, title=title, name=path.rsplit('/', 1)[1], rid=100 + i)
        if i in cues: m.setword(r + O['REC_CUE_START'], 1000 * i)
        m.present.add(path)
        recs.append(r)
    m.songs = recs
    m.play(recs, pos)
    m.cover_paths = {}
    covers = [(a, b) for a, b, c in library if c] if library is not None else [(f'Artist {k}', f'Album {k}') for k in range(min(2, (n + 2) // 3))]
    if library is not None: m.class_lists[O['CLASS_ALBUMS']] = [m.record(album=b, artist=a, path=f'/mnt/mmc/lib/{i}.flac', rid=900 + i) for i, (a, b, c) in enumerate(library)]
    for k, (ar, al) in enumerate(covers):
        path = art_file(album_key(ar, al))
        m.cover_paths[k] = path
        if cover == 'marker': m.present.add(path); m.files[path] = 0
        elif cover: m.present.add(path); m.files[path] = 4096
    return m


def new_art(m, queued=0):
    """Allocate a zeroed qp_art_t (size ~752 bytes; 0x400 gives headroom) with optional queued count."""
    a = m.alloc(0x400); m.u.mem_write(a, bytes(0x400))
    if queued: m.setword(a + 8, queued)
    return a


def free_art(m, a):
    mp = m.word(a)
    if mp: m.call(PSYMS['cc_cmap_free'], a0=mp, count=200000)


def make_qh_entry(m, ckey, cue, title, artist, album, path):
    e = m.alloc(QH_SIZE); m.u.mem_write(e, bytes(QH_SIZE))
    m.setword(e, ckey & 0xffffffff)
    m.setword(e + 4, cue & 0xffffffff)
    m.setword(e + 8, m.cstr(path))
    for off, s in ((12, title), (12 + QH_DISP, artist), (12 + 2 * QH_DISP, album)):
        b = s.encode('utf-8')[:QH_DISP - 1]
        if b: m.u.mem_write(e + off, b)
    return e


def read_qh_entry(m, addr):
    ckey = m.word(addr)
    cue = struct.unpack('<i', struct.pack('<I', m.word(addr + 4)))[0]
    path = m.read_cstr(m.word(addr + 8))
    title = m.read_cstr(addr + 12)
    artist = m.read_cstr(addr + 12 + QH_DISP)
    album = m.read_cstr(addr + 12 + 2 * QH_DISP)
    return ckey, cue, title, artist, album, path


def with_source(m):
    """Continue with Next Album is on and the playing queue came from an album page: the source is active."""
    NA = sibling('nextalbum')
    NA.on(m)
    specs = [(f'Album {k}', f'Artist {k}') for k in range(3)]
    d = m.new_deque([m.record(album=a, artist=r, path=f'/mnt/mmc/lib/{i}.flac', rid=800 + i) for i, (a, r) in enumerate(specs)])
    NA.note(m, d)
    NA.c(m, 'na_page_open', a0=album_key('Artist 0', 'Album 0')); NA.c(m, 'na_arm'); NA.c(m, 'na_on_load')
    assert NA.state(m)['active'], 'the source was not armed'


def s32(v): return v if v < 0x80000000 else v - (1 << 32)
def queries(m): return list(m.__dict__.get('queries', []))
def fopens(m): return list(m.__dict__.get('fopens', []))
def toast_of(m): return [c[1] for c in m.calls if c[0] == 'toast']


fnv_nocase = fnv_fold


@functools.cache
def find_collision():
    """Two different names with one cover map hash (FNV-1a, ASCII folded); found once for the process."""
    seen, rr = {}, random.Random(3)
    for _ in range(2000000):
        nm = 'c%x' % rr.getrandbits(40)
        h = fnv_nocase(nm)
        if h in seen and seen[h] != nm: return seen[h], nm
        seen[h] = nm
    return None, None


# ---------------------------------------------------------------------------------------------------------------------------------------------------------------------------
def helper_tests(ctx):
    """1. Basic headless helpers: qp_text, qp_htext, qp_stream, qp_srv, qp_can_edit, qp_edit_toast, and Queue i18n."""
    expect = ctx.expect
    m = queue_machine(n=5, pos=1, titles=['Title A', '', 'Cue Start', 'Cue End', 'Plain'], cues=(2,))
    m.setword(m.songs[3] + O['REC_CUE_END'], 180000)
    got = [m.read_cstr(m.call(PSYMS['qp_text'], a0=r, count=50000)) for r in m.songs]
    expect(got == ['Title A', '1.flac', '2.flac', '3.flac', 'Plain'], f'qp_text: CUE tracks (start or end) show file name, untitled shows file name, else title ({got})')

    # qp_htext: title if non-empty, else basename of path, else path
    e1 = make_qh_entry(m, 1, 0, 'My Song', 'Art', 'Alb', '/mnt/mmc/a/01.flac')
    e2 = make_qh_entry(m, 2, 0, '', 'Art', 'Alb', '/mnt/mmc/a/02.flac')
    e3 = make_qh_entry(m, 3, 0, '', 'Art', 'Alb', 'bare.flac')
    hgot = [m.read_cstr(m.call(PSYMS['qp_htext'], a0=e, count=50000)) for e in (e1, e2, e3)]
    expect(hgot == ['My Song', '02.flac', 'bare.flac'], f'qp_htext: title, else basename, else raw path ({hgot})')

    # qp_stream: 1 for stream play types (2, 3, 0xf0, 0xf1), 0 for local / class play types
    for pt, want in ((0, 0), (1, 0), (O['CLASS_ARTISTS'], 0), (2, 1), (3, 1), (0xf0, 1), (0xf1, 1)):
        m.ptype = pt
        expect(m.call(PSYMS['qp_stream'], count=50000) == want, f'qp_stream for play type {pt:#x}: {want}')

    # qp_srv: 1 iff rec != NULL and sba_rec_track(REC_ID) non-empty
    expect(m.call(PSYMS['qp_srv'], a0=0, count=50000) == 0, 'qp_srv(NULL): 0')
    expect(m.call(PSYMS['qp_srv'], a0=m.songs[0], count=50000) == 0, 'qp_srv(local track): 0')
    m.sbtrack[-42] = 'tr-42'; m.setword(m.songs[1] + O['REC_ID'], (-42) & 0xffffffff)
    expect(m.call(PSYMS['qp_srv'], a0=m.songs[1], count=50000) == 1, 'qp_srv(server track): 1')
    m.sbtrack[-42] = ''
    expect(m.call(PSYMS['qp_srv'], a0=m.songs[1], count=50000) == 0, 'qp_srv(empty server track id): 0')

    # qp_can_edit(n)
    m.ptype = 0
    expect(m.call(PSYMS['qp_can_edit'], a0=3, count=200000) == 1, 'qp_can_edit(3) ready local queue: 1')
    expect(m.call(PSYMS['qp_can_edit'], a0=0, count=200000) == 0, 'qp_can_edit(0): 0')
    for pt in (1, 2, 3, 0xf0, 0xf1):
        m.ptype = pt
        expect(m.call(PSYMS['qp_can_edit'], a0=3, count=200000) == 0, f'qp_can_edit(3) play type {pt:#x}: 0')
    m.ptype = 0
    m.setword(pod.DATA['DMR_SERVERFLAG'][0], 1)
    expect(m.call(PSYMS['qp_can_edit'], a0=3, count=200000) == 0, 'qp_can_edit(3) while DLNA is on: 0')
    m.setword(pod.DATA['DMR_SERVERFLAG'][0], 0)
    m.install_libcstl(bound=False)
    expect(m.call(PSYMS['qp_can_edit'], a0=3, count=200000) == 0, 'qp_can_edit(3) with unbound libcstl: 0')

    # qp_edit_toast
    m.calls.clear(); m.call(PSYMS['qp_edit_toast'], a0=POD_EDIT_DLNA & 0xffffffff, count=200000)
    expect(toast_of(m) == ['Not available while DLNA is on'], f'qp_edit_toast(POD_EDIT_DLNA): {toast_of(m)}')
    for code in (POD_EDIT_OK, POD_EDIT_RANGE, POD_EDIT_LIBCSTL):
        m.calls.clear(); m.call(PSYMS['qp_edit_toast'], a0=code & 0xffffffff, count=200000)
        expect(toast_of(m) == [], f'qp_edit_toast({code}): no toast')

    # i18n keys used by Queue
    import pod_i18n
    for key in ('Queue', 'No upcoming songs', 'Clear'):
        expect(set(pod_i18n.TEXT[key]) == set(pod_i18n.LOCALES) and all(pod_i18n.TEXT[key][lc] for lc in pod_i18n.LOCALES) and pod_i18n.TEXT[key]['en_US'] == key, f'"{key}" translated in all 13 languages')


# ---------------------------------------------------------------------------------------------------------------------------------------------------------------------------
def episode_tests(ctx):
    """2. qp_ep_url: a podcast episode shows its show folder's picture (cover.jpg before folder.jpg), cached per show; oversized/missing/songs return NULL; no album lookup."""
    expect = ctx.expect
    story = [f'{EP_S}/Ep {i}.mp3' for i in range(1, 7)]
    m = queue_machine(n=6, pos=0, paths=story, tracks=[('Host', 'Story Show')] * 6)
    m.listing[EP_S] = [('.', 4), ('..', 4), ('Ep 1.mp3', 8), ('art.jpg', 8), ('folder.jpg', 8), ('cover.jpg', 8)]
    for nm in ('art.jpg', 'folder.jpg', 'cover.jpg'): m.pics[f'{EP_S}/{nm}'] = jpeg_header(600)
    art = new_art(m)
    urls = [m.call(PSYMS['qp_ep_url'], a0=art, a1=r, count=4000000) for r in m.songs]
    got = [m.read_cstr(u) if u else None for u in urls]
    expect(got == [f'file://{EP_S}/cover.jpg'] * 6, f'every episode of Story Show gets cover.jpg ({got[:2]})')
    expect(m.dir_log.count(EP_S) == 1 and not queries(m), f'one show: its folder is read once while qp_art_t lives, no album query ({m.dir_log})')
    art2 = new_art(m)
    u2 = m.call(PSYMS['qp_ep_url'], a0=art2, a1=m.songs[0], count=4000000)
    expect(m.read_cstr(u2) == f'file://{EP_S}/cover.jpg' and m.dir_log.count(EP_S) == 2, f'a fresh qp_art_t reads the folder again ({m.dir_log})')

    paths = [f'{EP_B}/b.mp3', f'{EP_N}/n.mp3', story[0], '/mnt/mmc/m/3.flac']
    m = queue_machine(n=4, pos=0, paths=paths, tracks=[('B', 'Big Show'), ('N', 'Bare Show'), ('Host', 'Story Show'), ('Artist 0', 'Album 0')])
    m.listing[EP_S] = [('.', 4), ('Ep 1.mp3', 8), ('cover.jpg', 8)]; m.pics[f'{EP_S}/cover.jpg'] = jpeg_header(600)
    m.listing[EP_B] = [('.', 4), ('b.mp3', 8), ('cover.jpg', 8)]; m.pics[f'{EP_B}/cover.jpg'] = jpeg_header(3000)
    m.listing[EP_N] = [('.', 4), ('n.mp3', 8)]
    art = new_art(m)
    got = [m.read_cstr(u) if u else None for u in (m.call(PSYMS['qp_ep_url'], a0=art, a1=r, count=4000000) for r in m.songs)]
    expect(got == [None, None, f'file://{EP_S}/cover.jpg', None], f'oversized picture, bare show and non-podcast return NULL; valid show returns its cover ({got})')


# ---------------------------------------------------------------------------------------------------------------------------------------------------------------------------
def book_tests(ctx):
    """3. qp_book_url: an audiobook part shows its book's cover (cover.* / folder.*, else art cache file), cached per book; never looked up as an album."""
    expect = ctx.expect

    def book_machine(paths, tracks, art=(), long=None):
        m = queue_machine(n=len(paths), pos=0, paths=paths, tracks=tracks)
        m.listing[AB] = [('.', 4), ('..', 4), ('Pic Book', 4), ('Art Book', 4), ('Both Book', 4), ('Bare Book', 4), ('Big Book', 4), ('Loose.m4b', 8)] + ([(long, 4)] if long else [])
        for book in ('Pic Book', 'Both Book', 'Big Book') + ((long,) if long else ()):
            m.listing[f'{AB}/{book}'] = [('.', 4), ('01.mp3', 8), ('cover.jpg', 8)]
            m.pics[f'{AB}/{book}/cover.jpg'] = jpeg_header(3000 if book == 'Big Book' else 600)
        for book in ('Art Book', 'Bare Book'): m.listing[f'{AB}/{book}'] = [('.', 4), ('01.mp3', 8)]
        for book in art:
            path = art_file(album_key('\x01audiobooks/', book))
            m.present.add(path); m.files[path] = 4096
        return m

    pic = [f'{AB}/Pic Book/0{i}.mp3' for i in range(1, 7)]
    m = book_machine(pic, [('Narrator', 'Pic Book')] * 6)
    a = new_art(m)
    got = [m.read_cstr(u) if u else None for u in (m.call(PSYMS['qp_book_url'], a0=a, a1=r, count=4000000) for r in m.songs)]
    expect(got == [f'file://{AB}/Pic Book/cover.jpg'] * 6 and m.dir_log.count(f'{AB}/Pic Book') == 1 and not queries(m),
           f'Pic Book: cover.jpg, folder read once, no album query ({m.dir_log})')

    paths = [f'{AB}/Art Book/01.mp3', f'{AB}/Bare Book/01.mp3', f'{AB}/Both Book/01.mp3', f'{AB}/Big Book/01.mp3', f'{AB}/Loose.m4b', '/mnt/mmc/m/5.flac']
    m = book_machine(paths, [('N', 'Art Book'), ('N', 'Bare Book'), ('N', 'Both Book'), ('N', 'Big Book'), ('N', 'Loose'), ('Artist 0', 'Album 0')], art=('Art Book', 'Both Book', 'Loose.m4b'))
    a = new_art(m)
    art_url = lambda b: 'file://' + art_file(album_key('\x01audiobooks/', b))
    got = [m.read_cstr(u) if u else None for u in (m.call(PSYMS['qp_book_url'], a0=a, a1=r, count=4000000) for r in m.songs)]
    expect(got == [art_url('Art Book'), None, f'file://{AB}/Both Book/cover.jpg', None, art_url('Loose.m4b'), None] and not queries(m),
           f'art cache, bare (None), cover beats art, oversized (None), loose file art, music track (None): {got}')

    long = 'A Long Audiobook Name ' * 5 + 'Volume One'
    m = book_machine([f'{AB}/{long}/01.mp3'], [('N', long)], long=long)
    a = new_art(m)
    u = m.call(PSYMS['qp_book_url'], a0=a, a1=m.songs[0], count=4000000)
    expect(u and m.read_cstr(u) == f'file://{AB}/{long}/cover.jpg', f'long book name fits ({m.read_cstr(u) if u else None})')


# ---------------------------------------------------------------------------------------------------------------------------------------------------------------------------
def collab_tests(ctx):
    """4. qp_key & qp_hkey cover-map resolution: collabs, case folding, quotes, UTF-8, logging, collisions, cap, failures, and folder-playback tag lookup."""
    expect = ctx.expect
    ALB = 'WHAT HAPPENED TO THE STREETS?'
    ASQL = pod.ALBUM_SQL
    lib = [('21 Savage', ALB, True), ('Zed', 'Other', False), ("O'Brien", "It's a Wonder", True), ('Café Band', 'Café', True), ('Éa', 'Éclair', True), ('B', 'Born', True),
           ('Low', 'Lower Case Album', True), ('Feat', 'Featured Album', True)]
    tracks = [('21 Savage; Young Nudy', ALB), ('21 Savage', ALB), ('Low; X', 'LOWER CASE ALBUM'), ('G Herbo; Feat', 'Featured Album'), ('Nobody', ''), ('Zed; Q', 'Other'),
              ("O'Brien; X", "It's a Wonder"), ('Cafe Q', 'CAFé'), ('Ea Q', 'éclair'), ('B; Q', 'Born'), ('Ghost', 'Not In The Library')]
    m = queue_machine(n=len(tracks), pos=0, tracks=tracks, library=lib)
    shown0, tmp = m.word(pod.DATA['PDEQ_SHOWLIST'][0]), pod.DATA['PDEQ_TOOLS_TMP'][0]
    m.present.add('/mnt/mmc/m1plus-log')
    a = new_art(m, queued=len(tracks))
    keys = [m.call(PSYMS['qp_key'], a0=a, a1=r, a2=0, count=900000000) for r in m.songs]
    want = [album_key('21 Savage', ALB), album_key('21 Savage', ALB), album_key('Low', 'Lower Case Album'), album_key('Feat', 'Featured Album'),
            album_key('Nobody', ''), album_key('Zed; Q', 'Other'), album_key("O'Brien", "It's a Wonder"), album_key('Café Band', 'Café'),
            album_key('Ea Q', 'éclair'), album_key('B', 'Born'), album_key('Ghost', 'Not In The Library')]
    expect(keys == want and queries(m) == [ASQL], f'qp_key resolves collabs/case/quotes/UTF-8 via ONE getAllAlbum query, keeps own key on misses ({queries(m)})')
    log = m.fs.get('/mnt/mmc/m1plus.log', b'').decode()
    expect(log.startswith('queue: cover map ') and ', 8 albums, 8 kept, 0 ambiguous, 11 queued' in log and log.count('\n') == 1, f'opt-in log gets one line ({log!r})')
    expect(m.word(pod.DATA['PDEQ_SHOWLIST'][0]) == shown0 and m.deques[m.word(tmp)] == [], '*pdeq_showlist untouched and scratch deque cleared')
    free_art(m, a)
    expect(any(c[0] == 'free' for c in m.calls), 'freeing the map calls free')

    # no miss -> no query
    m = queue_machine(n=3, pos=0, tracks=[('21 Savage', ALB), ('B', 'Born'), ("O'Brien", "It's a Wonder")], library=lib)
    a = new_art(m)
    keys = [m.call(PSYMS['qp_key'], a0=a, a1=r, a2=0, count=900000000) for r in m.songs]
    expect(not queries(m) and keys == [album_key('21 Savage', ALB), album_key('B', 'Born'), album_key("O'Brien", "It's a Wonder")], 'every track has its own cover file: no query')

    # failed query, empty library, OOM: one query, then never retried
    for label, fails, lb, oom in (('failed query', True, lib, False), ('empty library', False, [], False), ('no memory', False, lib, True)):
        m = queue_machine(n=len(tracks), pos=0, tracks=tracks, library=lb)
        if fails: m.album_query_fails = True
        if oom: m.calloc_fail_size = 16 + 8 * (len(lib) - 1) + (len(lib) + 3) // 4
        a = new_art(m)
        keys = [m.call(PSYMS['qp_key'], a0=a, a1=r, a2=0, count=900000000) for r in m.songs]
        expect(len(queries(m)) == 1 and keys[0] == album_key('21 Savage; Young Nudy', ALB) and keys[1] == album_key('21 Savage', ALB) and m.deques.get(m.word(tmp), []) == [],
               f'{label}: one query, misses keep own key, scratch deque cleared')
        free_art(m, a)

    # hash collision & duplicate album under two artists -> dropped (ambiguous)
    ca, cb = find_collision()
    expect(ca is not None and fnv_nocase(ca) == fnv_nocase(cb) and ca != cb, f'colliding pair found ({ca}, {cb})')
    lib2 = [('P', ca, True), ('Q', cb, True), ('R', 'Fine', True), ('S', 'Dup', True), ('T', 'DUP', True)]
    tr2 = [('P; X', ca), ('Q; X', cb), ('R; X', 'Fine'), ('S; X', 'Dup'), ('T; X', 'dup')]
    m = queue_machine(n=len(tr2), pos=0, tracks=tr2, library=lib2)
    a = new_art(m)
    keys = [m.call(PSYMS['qp_key'], a0=a, a1=r, a2=0, count=900000000) for r in m.songs]
    expect(keys == [album_key('P; X', ca), album_key('Q; X', cb), album_key('R', 'Fine'), album_key('S; X', 'Dup'), album_key('T; X', 'dup')] and len(queries(m)) == 1,
           'hash collisions and duplicate folded album names are dropped; unique album resolves')
    free_art(m, a)

    # cap: first CC_CMAP_MAX resolve, rest stay own key
    cap = CMAP_MAX
    lib3 = [(f'Artist {i}', f'Album {i:05d}', True) for i in range(cap + 40)]
    tr3 = [(f'Artist {i}; G', f'Album {i:05d}') for i in (5, cap - 1, cap, cap + 39)]
    m = queue_machine(n=len(tr3), pos=0, tracks=tr3, library=lib3)
    a = new_art(m)
    keys = [m.call(PSYMS['qp_key'], a0=a, a1=r, a2=0, count=900000000) for r in m.songs]
    expect(keys == [album_key('Artist 5', 'Album 00005'), album_key(f'Artist {cap - 1}', f'Album {cap - 1:05d}'),
                    album_key(f'Artist {cap}; G', f'Album {cap:05d}'), album_key(f'Artist {cap + 39}; G', f'Album {cap + 39:05d}')] and len(queries(m)) == 1,
           f'past the cap ({cap}): inside resolves, beyond keeps own key')
    free_art(m, a)

    # folder playback untagged records: fold=1 resolves via fo_album_of(path), fold=0 does not
    paths = [f'{FOLDER}/{i + 1:02d}.flac' for i in range(3)]
    m = queue_machine(n=3, pos=0, paths=paths, tracks=[('', ''), ('', ''), ('', '')], library=[('Lib Artist', 'Lib Album', True)])
    m.class_lists[0xf001] = [m.record(album='Lib Album', artist='Lib Artist', path=paths[0], name='01.flac')]
    a = new_art(m)
    k_nofold = m.call(PSYMS['qp_key'], a0=a, a1=m.songs[0], a2=0, count=900000000)
    k_fold = m.call(PSYMS['qp_key'], a0=a, a1=m.songs[0], a2=1, count=900000000)
    k_miss = m.call(PSYMS['qp_key'], a0=a, a1=m.songs[1], a2=1, count=900000000)
    expect(k_nofold == album_key('', '') and k_fold == album_key('Lib Artist', 'Lib Album') and k_miss == album_key('', ''),
           f'fold=1 looks up untagged folder track by path in DB; fold=0 or missing path keeps own key ({k_nofold:#x}, {k_fold:#x}, {k_miss:#x})')
    free_art(m, a)

    # qp_hkey: own ckey file -> no query; missing file with album -> cover map; empty album -> ckey
    m = queue_machine(n=1, pos=0, tracks=[('X', 'Y')], library=[('Lib Artist', 'Lib Album', True)])
    own_k = album_key('Lib Artist', 'Lib Album')
    e_own = make_qh_entry(m, own_k, 0, 'A', 'S', 'Elsewhere', HP(0))
    e_map = make_qh_entry(m, 0x1234, 0, 'B', 'S', 'Lib Album', HP(1))
    e_miss = make_qh_entry(m, 0x5678, 0, 'C', 'S', 'Nowhere', HP(2))
    e_empty = make_qh_entry(m, 0x9999, 0, 'D', 'S', '', HP(3))
    a = new_art(m)
    expect(m.call(PSYMS['qp_hkey'], a0=a, a1=e_own, count=900000000) == own_k and not queries(m), 'qp_hkey with existing own cover file asks no query')
    expect(m.call(PSYMS['qp_hkey'], a0=a, a1=e_empty, count=900000000) == 0x9999 and not queries(m), 'qp_hkey with empty album returns ckey without query')
    expect(m.call(PSYMS['qp_hkey'], a0=a, a1=e_map, count=900000000) == own_k and len(queries(m)) == 1, 'qp_hkey with missing own file resolves album via cover map (one query)')
    expect(m.call(PSYMS['qp_hkey'], a0=a, a1=e_miss, count=900000000) == 0x5678 and len(queries(m)) == 1, 'qp_hkey miss keeps ckey, no second query')
    free_art(m, a)


# ---------------------------------------------------------------------------------------------------------------------------------------------------------------------------
def cmap_tests(ctx):
    """5. Cover map lazy file checks (cc_cmap_build / cc_cmap_key / cc_cmap_free) and collisions across the cap."""
    expect = ctx.expect
    ALB = 'WHAT HAPPENED TO THE STREETS?'
    path = lambda a, b: art_file(album_key(a, b))
    probes = lambda m, p: fopens(m).count(p)

    lib = [(f'Artist {i}', f'Album {i:02d}', i % 3 != 1) for i in range(23)] + [('21 Savage', ALB, True), ('Dup', 'Same', True)]
    m = queue_machine(n=1, tracks=[('X', 'Y')], library=lib)
    st, before = m.alloc(16), len(fopens(m))
    mp = m.call(PSYMS['cc_cmap_build'], a0=st, count=900000000)
    stat = [m.word(st + 4 * k) for k in range(3)]
    expect(mp and stat == [len(lib), len(lib), 0] and len(fopens(m)) == before and not any(c[0] in ('fopen', 'fseek', 'ftell') for c in m.calls),
           f'cc_cmap_build: {len(lib)} albums kept, none ambiguous, NO cover file opened ({stat})')
    ask = lambda album: m.call(PSYMS['cc_cmap_key'], a0=mp, a1=m.cstr(album), count=900000000)
    want = {b: (album_key(a, b) if c else 0) for a, b, c in lib}
    mark = len(fopens(m))
    got = {b: ask(b) for b in want}
    expect(got == want and len(fopens(m)) - mark == len(lib), f'every album asked once: one file probe each ({len(fopens(m)) - mark} opens)')
    mark = len(fopens(m))
    again = {b: ask(b.upper() if k % 2 else b) for k, b in enumerate(reversed(list(want)))}
    expect(again == want and len(fopens(m)) == mark, 'asked again (reverse order, mixed case): cached in 2-bit states, no file opened')
    expect(ask('No Such Album') == 0 and ask('') == 0 and len(fopens(m)) == mark, 'missing or empty album: 0, no file opened')
    m.call(PSYMS['cc_cmap_free'], a0=mp)
    expect(m.call(PSYMS['cc_cmap_key'], a0=0, a1=m.cstr(ALB)) == 0, 'null map: 0')

    # several collab rows of one album probe its file once
    for have in (True, False):
        lb = [('Artist 0', 'Album A', have), ('Artist 1', 'Album B', True)]
        tr = [(f'Artist 0; G{i}', 'Album A') for i in range(6)]
        m = queue_machine(n=len(tr), pos=0, tracks=tr, library=lb)
        a = new_art(m)
        for r in m.songs: m.call(PSYMS['qp_key'], a0=a, a1=r, a2=0, count=900000000)
        expect(probes(m, path('Artist 0', 'Album A')) == 1, f'six collab rows (have={have}): canonical file probed once')
        free_art(m, a)

    # collision across the cap: both show placeholder (0 from cc_cmap_key); same album key past cap is no collision
    ca, cb = find_collision()
    cap = CMAP_MAX
    for inside, beyond in ((ca, cb), (cb, ca)):
        lb = [(f'Artist {i}', f'Album {i:05d}', True) for i in range(cap - 1)] + [('P', inside, True)] + [(f'Artist {i}', f'Album {i:05d}', True) for i in range(cap, cap + 30)] + [('Q', beyond, True)]
        tr = [('P; X', inside), ('Q; X', beyond), ('Artist 5; G', 'Album 00005')]
        m = queue_machine(n=3, pos=0, tracks=tr, library=lb)
        a = new_art(m)
        ks = [m.call(PSYMS['qp_key'], a0=a, a1=r, a2=0, count=900000000) for r in m.songs]
        expect(ks == [album_key('P; X', inside), album_key('Q; X', beyond), album_key('Artist 5', 'Album 00005')] and len(queries(m)) == 1,
               'collision across cap: both ambiguous, other album resolves')
        free_art(m, a)
    lb = [(f'Artist {i}', f'Album {i:05d}', True) for i in range(cap - 1)] + [('P', ca, True)] + [('P', ca, True), ('Q', 'Elsewhere', True)]
    m = queue_machine(n=2, pos=0, tracks=[('P; X', ca), ('Artist 9; G', 'Album 00009')], library=lb)
    a = new_art(m)
    ks = [m.call(PSYMS['qp_key'], a0=a, a1=r, a2=0, count=900000000) for r in m.songs]
    expect(ks == [album_key('P', ca), album_key('Artist 9', 'Album 00009')], 'same album key past cap is no collision')
    free_art(m, a)
    lb_log = [(f'Artist {i}', f'Album {i:05d}', True) for i in range(cap - 1)] + [('P', ca, True)] + [(f'Artist {i}', f'Album {i:05d}', True) for i in range(cap, cap + 5)] + [('Q', cb, True)]
    m = queue_machine(n=3, pos=0, tracks=[('P; X', ca), ('Q; X', cb), ('Artist 5; G', 'Album 00005')], library=lb_log)
    m.present.add('/mnt/mmc/m1plus-log')
    a = new_art(m, queued=3)
    m.call(PSYMS['qp_key'], a0=a, a1=m.songs[0], a2=0, count=900000000)
    log = m.fs.get('/mnt/mmc/m1plus.log', b'').decode()
    expect(f', {cap + 6} albums, {cap - 1} kept, 1 ambiguous, 3 queued' in log, f'log counts collision across cap ({log!r})')
    free_art(m, a)


# ---------------------------------------------------------------------------------------------------------------------------------------------------------------------------
def mode_tests(ctx):
    """6. qp_next_repeat: cycles off -> all -> one -> off, persists via write_int_config, independent of Shuffle flag."""
    expect = ctx.expect
    RA, RO, OR = O['MODE_REPEAT_ALL'], O['MODE_REPEAT_ONE'], O['MODE_ORDER']
    for shuf in (False, True):
        m = queue_machine(); m.mode = OR
        if shuf: m.fs[FLAG_FILE] = b'1\n'
        seq = []
        for _ in range(4):
            m.calls.clear()
            m.call(PSYMS['qp_next_repeat'], count=400000)
            seq.append((m.mode, flag_on(m), ('write_int_config', m.mode, 'PLAYSET', 'PLAYMODE') in m.calls))
        expect(seq == [(RA, shuf, True), (RO, shuf, True), (OR, shuf, True), (RA, shuf, True)], f'qp_next_repeat (shuffle={shuf}): cycles all, one, off, all ({seq})')


# ---------------------------------------------------------------------------------------------------------------------------------------------------------------------------
def clear_tests(ctx):
    """7. Clear (qp_do_clear, pod_clear_upnext, pod_clear_ready), gapless preload, Shuffle order, Next Album drop, libcstl & DLNA refusals and stock pins."""
    expect = ctx.expect
    PRE, PRE_NEXT, GAP = (pod.DATA[k][0] for k in ('MCL_PRELOAD', 'MCL_PRELOAD_NEXT', 'MCL_GAPLESS'))
    DMR = pod.DATA['DMR_SERVERFLAG'][0]
    recs = lambda m: list(m.deques[m.word(PLAY_QUEUE)])
    strs = lambda m, rs: [m.word(r + O[f]) for r in rs for f in ('REC_TITLE', 'REC_ARTIST', 'REC_ALBUM', 'REC_PATH', 'REC_NAME')]
    titles = lambda m: [m.read_cstr(m.word(r + O['REC_TITLE'])) for r in recs(m)]
    raw = lambda m, rs: [bytes(m.u.mem_read(r, O['REC_SIZE'])) for r in rs]

    # mid-queue: 0..pos stay untouched, tail popped last-first under lock
    m = queue_machine(n=6, pos=2)
    q = m.word(PLAY_QUEUE); before = recs(m); kept, tail = before[:3], before[3:]
    owned, tail_owned, kept_raw = strs(m, kept), strs(m, tail), raw(m, kept)
    m.calls.clear()
    r = s32(m.call(PSYMS['pod_clear_upnext'], count=900000000))
    expect(r == 1 and recs(m) == kept and m.word(PLAY_QUEUE) == q and strs(m, kept) == owned and raw(m, kept) == kept_raw and titles(m) == NAMES[:3] and m.play_pos == 2,
           f'pod_clear_upnext: keeps 0..pos in place ({titles(m)})')
    pops = [c for c in m.calls if c[0] == 'pop_back']
    freed = [c[1] for c in m.calls if c[0] == 'free' and c[1]]
    expect([c[2] for c in pops] == tail[::-1] and all(c[1] == q for c in pops), f'tail popped last-first ({len(pops)} pops)')
    expect(sorted(freed) == sorted(tail_owned) and not set(freed) & set(owned) and raw(m, tail) == [bytes(O['REC_SIZE'])] * 3, 'tail strings freed once each, retained untouched')
    names = m.names(); lk, ul = names.index('lock'), names.index('unlock')
    expect(names.count('lock') == names.count('unlock') == 1 and names[lk:ul].count('pop_back') == 3 == names.count('pop_back'), 'lock covers the three pops')

    # positions 0, 4, 5, -1, 9
    for pos, want in ((0, 1), (4, 1), (5, 0), (-1, 0), (9, 0)):
        m = queue_machine(n=6, pos=pos); m.play_pos = pos
        before = recs(m); owned = strs(m, before[:pos + 1]) if pos >= 0 else []
        r = s32(m.call(PSYMS['pod_clear_upnext'], count=900000000))
        expect(r == want and len(recs(m)) == (pos + 1 if want else 6) and recs(m) == before[:pos + 1 if want else 6] and m.play_pos == pos, f'pod_clear_upnext at {pos}: {want}')
        expect(not [c for c in m.calls if c[0] == 'free' and c[1] in owned] and len([c for c in m.calls if c[0] == 'pop_back']) == (5 - pos if want else 0), f'pops at {pos}')

    # lock recheck: position moved, queue shrank, or played out while waiting for lock
    m = queue_machine(n=6, pos=2); before = recs(m)
    m.on_lock = lambda: (setattr(m, 'play_pos', 3), setattr(m, 'on_lock', None))
    expect(s32(m.call(PSYMS['pod_clear_upnext'], count=900000000)) == 1 and recs(m) == before[:4] and m.play_pos == 3, 'moved to 3 under lock: keeps 0..3')
    m = queue_machine(n=6, pos=2); q = m.word(PLAY_QUEUE); before = recs(m)
    m.on_lock = lambda: (m.deques.__setitem__(q, m.deques[q][:4]), setattr(m, 'on_lock', None))
    expect(s32(m.call(PSYMS['pod_clear_upnext'], count=900000000)) == 1 and recs(m) == before[:3] and len([c for c in m.calls if c[0] == 'pop_back']) == 1, 'shrank to 4 under lock: 1 pop')
    m = queue_machine(n=6, pos=2); before = recs(m)
    m.on_lock = lambda: (setattr(m, 'play_pos', 5), setattr(m, 'on_lock', None))
    expect(s32(m.call(PSYMS['pod_clear_upnext'], count=900000000)) == 0 and recs(m) == before and not [c for c in m.calls if c[0] == 'pop_back'], 'played out under lock: 0 pops')

    # gapless preload closed before first pop and Gapless setting restored
    for gap in (0, 1):
        m = queue_machine(n=6, pos=2); m.setword(PRE, 1); m.setword(PRE_NEXT, 3); m.u.mem_write(GAP, bytes((gap,)))
        m.call(PSYMS['qp_do_clear'], count=900000000)
        sets = [c for c in m.calls if c[0] == 'mclSetGaplessMode']
        first_pop = next(i for i, c in enumerate(m.calls) if c[0] == 'pop_back')
        expect(sets == [('mclSetGaplessMode', 0), ('mclSetGaplessMode', gap)] and ('closegapless',) in m.calls and m.word(PRE) == 0xffffffff and m.u.mem_read(GAP, 1)[0] == gap and m.word(PRE_NEXT) == 0xffffffff
               and max(i for i, c in enumerate(m.calls) if c[0] == 'mclSetGaplessMode') < first_pop, f'gapless {gap}: preload closed before first pop and setting restored')
    m = queue_machine(n=6, pos=2); m.setword(PRE, 0); m.setword(PRE_NEXT, 1)
    m.call(PSYMS['qp_do_clear'], count=900000000)
    expect(not [c for c in m.calls if c[0] == 'mclSetGaplessMode'] and m.word(PRE) == 0 and m.word(PRE_NEXT) == 1, 'no open preload: gapless untouched')

    # Shuffle: clear drops saved order while keeping flag
    m = queue_machine(n=6, pos=1); m.clock = 77
    m.call(PSYMS['sh_set_mode'], a0=O['MODE_SHUFFLE'], count=900000000)
    kept = recs(m)[:1]
    m.call(PSYMS['qp_do_clear'], count=900000000)
    expect(flag_on(m) and recs(m) == kept, 'Clear with Shuffle on keeps flag and playing song')
    m.calls.clear(); m.call(PSYMS['sh_set_mode'], a0=O['MODE_ORDER'], count=900000000)
    expect(not flag_on(m) and recs(m) == kept and titles(m) == NAMES[1:2], 'Shuffle off after Clear restores nothing')

    # Next Album: qp_do_clear drops source iff pod_clear_upnext == 1
    NA = sibling('nextalbum')
    m = queue_machine(n=6, pos=2); with_source(m)
    m.call(PSYMS['qp_do_clear'], count=900000000)
    expect(len(recs(m)) == 3 and NA.state(m)['active'] is None and NA.c(m, 'na_end') == 0, 'qp_do_clear drops Next Album source')
    m = queue_machine(n=6, pos=2); with_source(m); m.setword(DMR, 1)
    m.call(PSYMS['qp_do_clear'], count=900000000)
    expect(len(recs(m)) == 6 and NA.state(m)['active'] is not None, 'refused Clear (DLNA) keeps Next Album source')
    m = queue_machine(n=6, pos=5); with_source(m)
    m.call(PSYMS['qp_do_clear'], count=900000000)
    expect(NA.state(m)['active'] is not None, 'nothing after playing song: Next Album source stays')

    # libcstl GOT slot validation & pins
    m = queue_machine(n=6, pos=2); slot, base = m.got_deque_size, m.CSTL_BASE
    expect(m.call(PSYMS['pod_clear_ready'], count=900000000) == 1, 'bound pinned libcstl: ready')

    def refused(m, why):
        before = recs(m); m.calls.clear()
        r = s32(m.call(PSYMS['pod_clear_upnext'], count=900000000))
        ready = m.call(PSYMS['pod_clear_ready'], count=900000000)
        expect(r == -1 and ready == 0 and recs(m) == before and not [c for c in m.calls if c[0] in ('pop_back', 'free', 'mclSetGaplessMode')], f'{why}: refused (-1, not ready)')

    m = queue_machine(n=6, pos=2); m.install_libcstl(bound=False)
    refused(m, 'unbound GOT slot')
    for why, patch in (('slot -> pop_back', lambda m: m.setword(slot, base + pod.CSTL_POP)),
                       ('slot null', lambda m: m.setword(slot, 0)),
                       ('slot unaligned', lambda m: m.setword(slot, base + pod.CSTL_SIZE + 1)),
                       ('deque_size word mismatch', lambda m: m.setword(base + pod.CSTL_SIZE + 28, 0)),
                       ('deque_pop_back first word mismatch', lambda m: m.setword(base + pod.CSTL_POP, 0)),
                       ('deque_pop_back last word mismatch', lambda m: m.setword(base + pod.CSTL_POP + 20, 0x24050002)),
                       ('pop_back moved', lambda m: (m.setword(slot, base + pod.CSTL_SIZE + 0x100), m.u.mem_write(base + pod.CSTL_SIZE + 0x100, bytes(m.u.mem_read(base + pod.CSTL_SIZE, 32)))))):
        m = queue_machine(n=6, pos=2); patch(m); refused(m, why)

    lib = open(os.path.join(WORK, 'rootfs', pod.LIBCSTL), 'rb').read()
    pod.check_libcstl_bytes(lib)
    h = open(os.path.join(BUILD, 'stock.h')).read()
    expect(pod.sha(lib) == pod.LIBCSTL_SHA and os.path.realpath(os.path.join(WORK, 'rootfs', pod.LIBCSTL_LINK)) == os.path.realpath(os.path.join(WORK, 'rootfs', pod.LIBCSTL)) and '#define STOCK_IMAGE_END 0xa16000u' in h,
           'libcstl pinned file, symlink, and STOCK_IMAGE_END 0xa16000')
    for why, off in (('deque_size word', pod.CSTL_SIZE + 8), ('deque_pop_back word', pod.CSTL_POP + 12)):
        bad = bytearray(lib); bad[off] ^= 1
        try: pod.check_libcstl_bytes(bytes(bad)); ok = False
        except ValueError: ok = True
        expect(ok, f'build pin fails when {why} changes')

    # DLNA flag & stock pins
    m = queue_machine(n=6, pos=2); m.setword(DMR, 1)
    r = s32(m.call(PSYMS['pod_clear_upnext'], count=900000000)); ready = m.call(PSYMS['pod_clear_ready'], count=900000000)
    names = m.names()
    expect(r == -1 and ready == 0 and len(recs(m)) == 6 and names.count('lock') == names.count('unlock'), 'DLNA running: -1, not ready, lock released')
    m.setword(DMR, 0)
    expect(s32(m.call(PSYMS['pod_clear_upnext'], count=900000000)) == 1 and len(recs(m)) == 3, 'DLNA stopped: clears normally')
    m = queue_machine(n=6, pos=2); m.setword(DMR, 2)
    expect(m.call(PSYMS['pod_clear_ready'], count=900000000) == 1, 'DMR_SERVERFLAG == 2 is not active (stock tests == 1)')

    stock_demo = open(os.path.join(WORK, 'rootfs', pod.DEMO), 'rb').read()
    pw = lambda a: struct.unpack_from('<I', stock_demo, pod.fileoff(stock_demo, a))[0]
    dpins = {a: old for a, old, what in pod.SHUFFLE_PINS if 'dmr_serverflag' in what or 'dmrStartService' in what or 'dmrStopService' in what}
    expect(sorted(dpins) == [0x508148, 0x5082c8, 0x5082cc, 0x5082d0, 0x508b70] and all(pw(a) == old for a, old in dpins.items()) and pod.DATA['DMR_SERVERFLAG'][1] == 'dmr_serverflag',
           'DLNA flag reader/setter/clearer pinned')
    pinned = {a for a, _, _ in pod.SHUFFLE_PINS}
    expect({0x5d5270, 0x5d5290, 0x5d5294, 0x5d52a0, 0x5d52a4, 0x5d52d0, 0x5d52d8} <= pinned and pod.FUNCTIONS['mclSetGaplessMode'][2] == 0x5d5270 and (PRE, PRE_NEXT, GAP) == (0xa0f340, 0xa0f33c, 0xa0f2fc),
           'mclSetGaplessMode and gapless globals pinned')


# ---------------------------------------------------------------------------------------------------------------------------------------------------------------------------
def rowedit_tests(ctx):
    """8. qp_row_act: Play Next, Play After, Remove from Queue, DLNA toast, and Next Album source drop on last removal."""
    expect = ctx.expect
    NA = sibling('nextalbum')
    DMR = pod.DATA['DMR_SERVERFLAG'][0]
    titles = lambda m: [m.read_cstr(m.word(r + O['REC_TITLE'])) for r in m.deques[m.word(PLAY_QUEUE)]]

    def row_act(m, at, base, count, n, act):
        m.calls.clear()
        m.setword(STACK + 16, act & 0xffffffff)
        return s32(m.call(PSYMS['qp_row_act'], a0=at, a1=base, a2=count, a3=n, count=900000000))

    # Play Next (moves index 4 to base=2)
    m = queue_machine(n=6, pos=1); with_source(m)
    r = row_act(m, 4, 2, 6, 4, RMQ_NEXT)
    expect(r == POD_EDIT_OK and titles(m) == [NAMES[0], NAMES[1], NAMES[4], NAMES[2], NAMES[3], NAMES[5]] and NA.state(m)['active'] is not None and not toast_of(m),
           f'RMQ_NEXT moves track to front of Up Next and keeps source ({titles(m)})')

    # Play After (moves index 2 to count-1=5)
    r = row_act(m, 2, 2, 6, 4, RMQ_AFTER)
    expect(r == POD_EDIT_OK and titles(m) == [NAMES[0], NAMES[1], NAMES[2], NAMES[3], NAMES[5], NAMES[4]] and NA.state(m)['active'] is not None,
           f'RMQ_AFTER moves track to end of queue ({titles(m)})')

    # Remove with n > 1 keeps source
    r = row_act(m, 3, 2, 6, 4, RMQ_REMOVE)
    expect(r == POD_EDIT_OK and len(titles(m)) == 5 and NAMES[3] not in titles(m) and NA.state(m)['active'] is not None,
           f'RMQ_REMOVE with n > 1 removes track and keeps Next Album source ({titles(m)})')

    # Remove last Up Next row (n == 1) drops Next Album source
    m = queue_machine(n=3, pos=1); with_source(m)
    r = row_act(m, 2, 2, 3, 1, RMQ_REMOVE)
    expect(r == POD_EDIT_OK and titles(m) == NAMES[:2] and NA.state(m)['active'] is None, 'RMQ_REMOVE of last Up Next row (n == 1) drops Next Album source')

    # DLNA active: refuses, toasts, leaves queue & source untouched
    m = queue_machine(n=3, pos=1); with_source(m); m.setword(DMR, 1)
    r = row_act(m, 2, 2, 3, 1, RMQ_REMOVE)
    expect(r == POD_EDIT_DLNA and toast_of(m) == ['Not available while DLNA is on'] and len(titles(m)) == 3 and NA.state(m)['active'] is not None,
           f'RMQ_REMOVE under DLNA: refused with toast, queue and source untouched ({r}, {toast_of(m)})')


# ---------------------------------------------------------------------------------------------------------------------------------------------------------------------------
def folder_tests(ctx):
    """9. Folder helpers: qp_fold_row, qp_hshow_row, and qp_folder."""
    expect = ctx.expect
    paths = [f'{FOLDER}/01.flac', f'{EP_S}/Ep 1.mp3', f'{AB}/Pic Book/01.mp3', '/mnt/mmc/m/3.flac']
    m = queue_machine(n=4, pos=0, paths=paths)
    m.sbtrack[-10] = 'srv-1'; m.setword(m.songs[3] + O['REC_ID'], (-10) & 0xffffffff)
    q = m.word(PLAY_QUEUE)

    # qp_fold_row
    m.ptype = 1
    expect([m.call(PSYMS['qp_fold_row'], a0=q, a1=i, count=100000) for i in range(4)] == [1, 0, 0, 1], 'qp_fold_row (ptype 1): 1 for music, 0 for podcast and audiobook')
    expect(m.call(PSYMS['qp_fold_row'], a0=q, a1=(-1) & 0xffffffff, count=100000) == 0 and m.call(PSYMS['qp_fold_row'], a0=0, a1=0, count=100000) == 0, 'qp_fold_row: 0 for row < 0 or null list')
    m.ptype = 0
    expect(m.call(PSYMS['qp_fold_row'], a0=q, a1=0, count=100000) == 0, 'qp_fold_row: 0 for ptype != 1')

    # qp_hshow_row
    m.ptype = 0
    expect([m.call(PSYMS['qp_hshow_row'], a0=q, a1=i, a2=0, count=100000) for i in range(4)] == [1, 0, 0, 0],
           'qp_hshow_row (fold=0, ptype=0): 1 for local music, 0 for podcast, audiobook, server')
    expect(m.call(PSYMS['qp_hshow_row'], a0=q, a1=0, a2=1, count=100000) == 0, 'qp_hshow_row (fold=1): 0')
    expect(m.call(PSYMS['qp_hshow_row'], a0=q, a1=(-1) & 0xffffffff, a2=0, count=100000) == 0 and m.call(PSYMS['qp_hshow_row'], a0=0, a1=0, a2=0, count=100000) == 0, 'qp_hshow_row: 0 for invalid row/list')
    m.ptype = 2
    expect(m.call(PSYMS['qp_hshow_row'], a0=q, a1=0, a2=0, count=100000) == 0, 'qp_hshow_row (stream): 0')

    # qp_folder
    out = m.alloc(128)
    for path, want in (('/mnt/mmc/x.flac', 'SD'), ('/mnt/usb/x.flac', 'OTG'), ('/mnt/mmc/A/B/x.flac', 'B'),
                       ('/mnt/mmc/日本語のアルバム/x.flac', '日本語のアルバム'), ('x.flac', '')):
        m.u.mem_write(out, b'\xaa' * 128)
        m.call(PSYMS['qp_folder'], a0=m.cstr(path), a1=out, a2=128, count=100000)
        got = bytes(m.u.mem_read(out, 128)).split(b'\0', 1)[0].decode('utf-8')
        expect(got == want, f'qp_folder({path!r}): {got!r} == {want!r}')
    # truncation to size - 1
    m.call(PSYMS['qp_folder'], a0=m.cstr('/mnt/mmc/Abbey Road/01.flac'), a1=out, a2=6, count=100000)
    expect(m.read_cstr(out) == 'Abbey', f'qp_folder bounded to size-1: {m.read_cstr(out)!r}')


# ---------------------------------------------------------------------------------------------------------------------------------------------------------------------------
def history_tests(ctx):
    """10. History helpers: qp_hread (filtering current song by path+cue, memory ownership) and qp_hist_play (in-queue jump, DB lookup + upnext_add, CUE match, SQL escaping, not found, refusals)."""
    expect = ctx.expect

    def hentries(k): return [(0x1000 + i, 0, f'Played {i}', f'Singer {i}', f'Disc {i}', HP(i)) for i in range(k)]

    def lib_row(m, k, cue=0, title=None):
        r = m.record(album=f'Disc {k}', artist=f'Singer {k}', path=HP(k), title=title or f'Library {k}', name=f'{k}.flac')
        m.setword(r + O['REC_CUE_START'], cue)
        return r

    def make_m(entries=None, **kw):
        kw.setdefault('n', 6); kw.setdefault('pos', 2)
        m = queue_machine(**kw)
        m.__class__ = UpNextQM; m.trap_setup()
        if entries is not None: m.fs[HFILE] = hist_file(entries)
        return m

    # qp_hread: excludes playing (path, cue), keeps another CUE track of same file, frees when empty
    ents = [(1, 0, 'Other', 'Singer', 'Disc', HP(0)), (2, 2000, 'Now', 'Singer', 'Disc', '/mnt/mmc/m/2.flac'),
            (3, 0, 'Same file', 'Singer', 'Disc', '/mnt/mmc/m/2.flac'), (4, 0, 'Newest', 'Singer', 'Disc', HP(1))]
    m = make_m(ents, cues=(2,))
    q = m.word(PLAY_QUEUE); cnt = m.alloc(4)
    he = m.call(PSYMS['qp_hread'], a0=q, a1=2, a2=cnt, count=4000000)
    n = m.word(cnt)
    got = [read_qh_entry(m, he + i * QH_SIZE)[2] for i in range(n)]
    expect(he != 0 and n == 3 and got == ['Newest', 'Same file', 'Other'], f'qp_hread filters playing (path, cue), keeps other CUE track of same file ({got})')
    m.call(PSYMS['qhist_free'], a0=he, count=200000)
    expect(he in m.frees, 'qhist_free frees the block returned by qp_hread')

    for label, log_ents in (('no file', None), ('empty log', []), ('playing song alone', [(2, 2000, 'Now', 'Singer', 'Disc', '/mnt/mmc/m/2.flac')])):
        m = make_m(log_ents, cues=(2,))
        cnt = m.alloc(4); m.setword(cnt, 99)
        he = m.call(PSYMS['qp_hread'], a0=m.word(PLAY_QUEUE), a1=2, a2=cnt, count=4000000)
        expect(he == 0 and m.word(cnt) == 0, f'qp_hread ({label}): NULL and count 0')

    # qp_hist_play: song already in queue -> start_playqueue(at), FORCE_REFRESH = 1, no DB query, no upnext_add
    m = make_m()
    q = m.word(PLAY_QUEUE)
    e_in = make_qh_entry(m, 2, 0, 'In', 'Singer', 'Disc', '/mnt/mmc/m/4.flac')
    m.calls.clear()
    r = m.call(PSYMS['qp_hist_play'], a0=q, a1=6, a2=e_in, count=900000000)
    expect(r == 1 and ('start_playqueue', 4) in m.calls and m.play_pos == 4 and (m.word(FORCE) & 0xff) == 1 and not m.up_calls and not queries(m),
           f'qp_hist_play (in queue): start_playqueue(4), FORCE_REFRESH set, no DB query ({m.calls})')

    # qp_hist_play: song not in queue -> DB query by path, CUE match, apostrophe doubling, upnext_add(one, 0), start_playqueue(pos + 1)
    m = make_m()
    q = m.word(PLAY_QUEUE)
    m.class_lists[0xf001] = [lib_row(m, 2, cue=0, title='First track'), lib_row(m, 2, cue=5000, title='Second track'), lib_row(m, 1),
                             m.record(album='D', artist='S', path="/mnt/mmc/h/It's.flac", title='Apostrophe', name="It's.flac")]
    e_plain = make_qh_entry(m, 3, 0, 'Plain', 'Singer', 'Disc', HP(1))
    e_cue = make_qh_entry(m, 2, 5000, 'Image', 'Singer', 'Disc', HP(2))
    e_quote = make_qh_entry(m, 1, 0, "It's out", 'Singer', 'Disc', "/mnt/mmc/h/It's.flac")

    m.calls.clear()
    r = m.call(PSYMS['qp_hist_play'], a0=q, a1=len(m.deques[q]), a2=e_plain, count=900000000)
    names = [c[0] for c in m.calls]
    expect(r == 1 and "select * from songtable where fileurl='/mnt/mmc/h/1.flac'" in queries(m) and len(m.up_calls) == 1 and m.up_calls[0] == ([m.class_lists[0xf001][2]], 0),
           f'qp_hist_play (not in queue): DB query + upnext_add(row, 0) ({queries(m)}, {m.up_calls})')
    expect(('start_playqueue', 3) in m.calls and m.play_pos == 3 and (m.word(FORCE) & 0xff) == 1
           and names.index('toolsQueryDbTable') < names.index('deque_clear') and names.index('upnext_add') < names.index('start_playqueue') and 'deque_destroy' in names,
           'inserted right after playing song, started, scratch deque cleared and temp deque destroyed')

    m.calls.clear()
    r = m.call(PSYMS['qp_hist_play'], a0=q, a1=len(m.deques[q]), a2=e_cue, count=900000000)
    expect(r == 1 and m.up_calls[1][0] == [m.class_lists[0xf001][1]] and m.play_pos == 4, 'CUE entry picks the row matching REC_CUE_START')

    m.calls.clear()
    r = m.call(PSYMS['qp_hist_play'], a0=q, a1=len(m.deques[q]), a2=e_quote, count=900000000)
    expect(r == 1 and "select * from songtable where fileurl='/mnt/mmc/h/It''s.flac'" in queries(m), 'apostrophe in path doubled in SQL')

    # not found in DB -> toast "Not found", return 0
    m = make_m(); m.calls.clear()
    e_nf = make_qh_entry(m, 1, 0, 'Missing', 'S', 'D', HP(9))
    r = m.call(PSYMS['qp_hist_play'], a0=m.word(PLAY_QUEUE), a1=6, a2=e_nf, count=900000000)
    expect(r == 0 and toast_of(m) == ['Not found'] and not m.up_calls and not [c for c in m.calls if c[0] == 'start_playqueue'],
           f'missing in DB: toast "Not found", returns 0 ({toast_of(m)})')

    # upnext_add refusals -> rowmenu_upnext_toast, return 0
    for code, text in ((RM.FULL, 'Queue is full'), (RM.DLNA, 'Not available while DLNA is on'), (RM.MISSING, RM.TOASTS[RM.MISSING])):
        m = make_m(); m.class_lists[0xf001] = [lib_row(m, 1)]; m.up_ret = code; m.calls.clear()
        e_ref = make_qh_entry(m, 1, 0, 'Ref', 'S', 'D', HP(1))
        r = m.call(PSYMS['qp_hist_play'], a0=m.word(PLAY_QUEUE), a1=6, a2=e_ref, count=900000000)
        expect(r == 0 and len(m.up_calls) == 1 and toast_of(m) == [text] and not [c for c in m.calls if c[0] == 'start_playqueue'],
               f'upnext_add returns {code}: toast "{text}", returns 0')

    # upnext_add returns UPNEXT_STARTED -> returns 1 without calling start_playqueue
    m = make_m(); m.class_lists[0xf001] = [lib_row(m, 1)]; m.up_ret = RM.STARTED; m.calls.clear()
    e_st = make_qh_entry(m, 1, 0, 'Start', 'S', 'D', HP(1))
    r = m.call(PSYMS['qp_hist_play'], a0=m.word(PLAY_QUEUE), a1=6, a2=e_st, count=900000000)
    expect(r == 1 and not [c for c in m.calls if c[0] == 'start_playqueue'], 'UPNEXT_STARTED: returns 1 without start_playqueue')


SECTIONS = [helper_tests, episode_tests, book_tests, collab_tests, cmap_tests, mode_tests, clear_tests, rowedit_tests, folder_tests, history_tests]
