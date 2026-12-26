"""The Daily Mix card of Home (patch/dailymix.c, tools/pod_dailymix.py, tools/pod_mix.py, docs/modules/dailymix.md).

The design (geometry shared with the shelf, the art generator over many palettes, the texts in 13 languages and their widths, the previews) and the device code:
the compiled payload runs under Unicorn with headless dailymix_start / dailymix_home* and the stock library, playlist table, clock and canvas mocked. The checks:
  constants     patch/offsets.inc against the Python models, the sRGB table, the stock addresses and calls the playlist sequence is mirrored from
  assets        the disc images and Home Screen metadata
  files         the mix file and the art file read strictly (a corpus of broken files against the model), the switch file
  art           the generator in C against pod_dailymix.art, pixel for pixel (RGB565 file and bitmap with its blended corners), over palettes and seeds
  mix           the whole job on a library: the picks against pod_mix.select, the constraints, the files, the card; Regenerate; every failure leaving yesterday's mix; the cost in instructions
  variety       the slots, eight days of different mixes, the mix before left out (and taken again by a thin library), songs added lately
  text          the title and artists lines in 13 languages against the Python wrap
  home          dailymix_home model (texts in 13 languages, dark & light art), dailymix_home_tap (open page, play mix), menu_home section order, fallbacks

Each section (SECTIONS) is a task of its own and shares nothing with the others: what several need (the library and the model's mix, a machine on it,
the sample mix and art files) comes from the fixture functions below (world, fresh, mix_file, art_file, ...), built anew by every section that asks."""
import collections, os, random, re, struct
from harness import *   # noqa: F401,F403  (test/patch.py initialises the harness before loading a module)
import mod_icons, pod_dailymix as D, pod_mix as X, pod_ui as U
from awtk_text import Ttf, StbText, awtk_width

HERE = os.path.dirname(os.path.abspath(__file__))
RAW = os.path.join('rootfs', 'release', 'assets', 'default', 'raw')


recent = sibling('recent')
CARD_DIR = '/mnt/mmc/.m1plus'
MIX_DIR = CARD_DIR + '/daily-mix'
MIX, MIX_TMP, ART, ART_TMP = MIX_DIR + '/tracks', MIX_DIR + '/tracks.tmp', MIX_DIR + '/art', MIX_DIR + '/art.tmp'
SET, SET_TMP = '/mnt/data/m1plus/home-daily-mix', '/mnt/data/m1plus/home-daily-mix.tmp'
EVT_BG, EVT_FG, EVT_DESTROY = O['EVT_WINDOW_TO_BG'], O['EVT_WINDOW_TO_FG'], O['EVT_DESTROY']
CLS_LIB, CLS_REC, CLS_OFT, CLS_FAV, CLS_ALB = 0xf001, 0xf007, 0xf008, 0xf00a, 0xf003
START_MS = O['DM_START_MS']
W, H = D.DM_W, D.DM_H


def key_of(artist, album): return fnv(fnv(O['FNV_SEED'], artist), album) or 1
def tone_word(rgb): return 0xff000000 | rgb[0] | rgb[1] << 8 | rgb[2] << 16
def day_of(wall, tz=0): return (wall + tz) // 86400
PATHS = [f'/mnt/mmc/Music/p{i:02d}.flac' for i in range(25)]     # a mix file's songs (the corpus and the art tests need no library)
def b8(s): return s.encode('utf-8').decode('latin-1')    # the file models keep bytes as latin-1 characters


class DM(recent.ST):
    """Headless Home machine for dailymix_start and dailymix_home*."""
    def __init__(self, count=False, **kw):
        super().__init__(start=False, **kw)
        if count: self.count()   # only a test that measures counts: the emulation is several times faster
        self.u.mem_map(SCRATCH + 0x100000, 0x800000)   # room for the records of a large library
        self.stock_songlist = True

    def home_model(self):
        buf = self.alloc(600); self.u.mem_write(buf, bytes(600))
        self.call(PSYMS['dailymix_home'], a0=buf, count=4000000)
        mix = self.word(buf + 416)
        busy = self.word(buf + 424)
        art_fn = self.word(buf + 428)
        head = self.read_cstr(self.word(buf + 432)) if self.word(buf + 432) else ''
        title = self.read_cstr(self.word(buf + 436)) if self.word(buf + 436) else ''
        names = [self.read_cstr(self.word(buf + 440 + 4 * i)) for i in range(O['DM_MAX_NAMES']) if self.word(buf + 440 + 4 * i)]
        return mix, busy, art_fn, head, title, names

    def home_art(self):
        art_fn = self.home_model()[2]
        return self.call(art_fn, count=40000000) if art_fn else 0

    def up(self): return bool(self.home_model()[0])
    def busy(self): return bool(self.home_model()[1])
    def hide_all(self): self.call(PSYMS['dm_on_destroy'], a0=self.root, a1=0, count=4000000)

    def tap_home(self, play=0):
        self.calls = []
        self.call(PSYMS['dailymix_home_tap'], a0=play, count=900000000)
        return list(self.calls)

    def start_dm(self, **kw):
        self.calls = []
        self.call(PSYMS['dailymix_start'], a0=self.root, count=8000000)
        return list(self.calls)

    def ticks(self, limit=400, per=60000000):
        """dm_tick until the timer is not armed again; the instructions of each tick (None each on a machine that does not count)."""
        costs, self.tick_log = [], []
        for _ in range(limit):
            self.call(PSYMS['dm_tick'], a0=0, count=per)
            self.tick_log.append(list(self.calls))
            costs.append(self.icount if self.counting else None)
            if 'timer_add' not in self.names(): return costs
        raise AssertionError('the tick never ended')


# ---- the world: a library, the lists the stock queries answer with, the playlist table
def library(seed=7, artists=34):
    rnd = random.Random(seed)
    names = [f'Artist {chr(65 + i % 26)}{i}' for i in range(artists)] + ['Björk', '坂本龍一']
    songs = []
    for a in names:
        for al in range(rnd.randint(1, 3)):
            album = f'{a} Album {al}'
            for t in range(rnd.randint(5, 11)):
                songs.append(dict(path=f'/mnt/mmc/Music/{a}/{album}/{t + 1:02d}.flac', artist=a, album=album, title=f'Track {t + 1}', name=f'{t + 1:02d}.flac'))
    return songs, rnd


def history(songs, rnd, played=0.6, recent_n=40, fav_n=12):
    """Plays, the recent order (newest first) and favourites for a library: three dicts/lists over the song indices."""
    plays = {i: rnd.choice([1, 1, 2, 3, 5, 8, 20, 60, 300]) for i in range(len(songs)) if rnd.random() < played}
    recent_ = rnd.sample(sorted(plays) or [0], min(recent_n, len(plays))) if plays else []
    fav = set(rnd.sample(range(len(songs)), min(fav_n, len(songs))))
    return plays, recent_, fav


def model(songs, plays, recent_, fav):
    return [dict(path=s['path'], artist=s['artist'], album=s['album'], plays=plays.get(i, 0), recpos=recent_.index(i) if i in recent_ else None, fav=i in fav, added=s.get('added', 0)) for i, s in enumerate(songs)]


def stock_world(m, songs, plays=None, recent_=(), fav=(), present=True):
    """What loadLocalClassList answers: the library (0xf001), Most Played (0xf008, track = plays - 1), Recently Played (0xf007, newest first), favourites, albums."""
    plays = plays or {}
    def rec(s, i):
        r = m.record(album=s['album'], artist=s['artist'], path=s['path'], title=s['title'], name=s['name'], rid=i + 1)
        if s.get('added'): m.setword(r + O['REC_TIME_CREATE'], s['added'])   # (songtable.time_create)
        if s.get('cue'): m.setword(r + O['REC_CUE_START'], s['cue'])   # (a track of a CUE image: the songs that share a path differ by this)
        return r
    recs = [rec(s, i) for i, s in enumerate(songs)]
    m.class_lists[CLS_LIB] = recs
    often = []
    for i in sorted(plays, key=lambda i: -plays[i]):
        r = rec(songs[i], i); m.setword(r + O['REC_TRACK'], plays[i] - 1); often.append(r)
    m.class_lists[CLS_OFT] = often
    m.class_lists[CLS_REC] = [rec(songs[i], i) for i in recent_]
    m.class_lists[CLS_FAV] = [rec(songs[i], i) for i in sorted(fav)]
    seen, albums = set(), []
    for s in songs:
        if s['album'] not in seen:
            seen.add(s['album']); albums.append(m.record(album=s['album'], artist=s['artist'], path=s['path'], title=s['album'], name=s['name'], rid=len(albums) + 1))
    m.class_lists[CLS_ALB] = albums
    if present:
        for s in songs: m.present.add(b8(s['path']))   # (the mocked access reads the bytes of a path as latin-1 characters)
    return recs




def put_tones(m, songs, picks, mdl):
    """The tone cache the job reads (the album page's tone cache, patch/common.c): the top albums of the picks get distinct tones. The expected tones, in order."""
    titles = X.top_albums(mdl, picks)
    tones, found = [(200, 90, 60), (60, 120, 200), (90, 190, 120)], []
    for t, title in zip(tones, titles):
        artist = next(s['artist'] for s in songs if s['album'] == title)
        m.call(PSYMS['m1_tone_put'], a0=key_of(artist, title), a1=tone_word(t), count=100000)
        found.append(t)
    return found


def hashes(paths): return {X.cc_fnv(p) for p in paths}


def expect_mix(m, songs, plays, recent_, fav, day, regen, tz=0, tones=None, prev=(), now=0):
    """The model's mix for the library: (picks, seed, aseed, names, tones). prev: the paths of the mix before; now: the job's time (it matters to songs with an added time)."""
    mdl = model(songs, plays, recent_, fav)
    seed = X.seed_for(day, regen)
    picks = X.select(mdl, seed, hashes(prev), now)
    return mdl, picks, seed, X.art_seed(seed, mdl[picks[0]]['path']) if picks else 0


def written(m, logs):
    """Every path the payload opened for writing (or created), renamed (both names) or unlinked in the logged calls (lists of calls): the rule of docs/modules/dailymix.md, the stock Import reads only the card's _explaylist_data."""
    out = set()
    for log in logs:
        for c in log:
            if c[0] == 'open' and c[2] & 0x303: out.add(c[1])
            elif c[0] == 'rename': out.update(c[1:3])
            elif c[0] in ('unlink', 'mkdir', 'fopen') and (c[0] != 'fopen' or 'w' in c[2] or 'a' in c[2]): out.add(c[1])
    return out


def words_of(rows): return [D.rgb565(px) for row in rows for px in row]

# ---- fixtures: each section builds what it needs with these; nothing is kept from one section to the next
WALL, TZ = 1800000000, 3600 * 5     # the job tests' clock: the wall time and the zone
TONES = [(70, 110, 190), (190, 90, 120), (60, 140, 150)]
World = collections.namedtuple('World', 'songs plays rec fav day mdl picks seed aseed')


def raw_dir(): return os.path.join(WORK, RAW)


def homeset_rows():
    """Settings > Home Screen built from pod_pages metadata: the page and its rows."""
    homeset = pod_ui.build_page(pod_pages.HOMESET_PAGE)
    return homeset, [w for w in homeset.find('pod_scrollview').children if w.type == 'list_item']


MADE = WALL - 7200    # mix_file()'s made time: two hours before the job tests' clock


def mix_file(day=day_of(WALL), seed=0x1234abcd, aseed=0x0badf00d, regen=0, tones=TONES, names=('Radiohead', 'Björk', 'Air'), paths=PATHS, made=MADE):
    return X.dump_mix(day, seed, aseed, regen, tones, list(names), list(paths), made)


def art_file(): return X.dump_art([0x1234] * (W * H), 0x0badf00d)    # a valid art file for mix_file()'s art seed
def old_mix(day): return X.dump_mix(day - 1, 5, 6, 0, [(1, 2, 3), (4, 5, 6)], ['Old'], PATHS[:10])    # yesterday's mix
def small_library(): return [dict(path=f'/mnt/mmc/S/{i // 7}/{i}.flac', artist=f'Band {i // 7}', album=f'Disc {i // 7}', title=f'T{i}', name=f'{i}.flac') for i in range(X.MIN_LIB)]


def world():
    """The job tests' library with its history, the day of WALL at TZ and the model's mix for that day (regeneration 0). Read only."""
    songs, rr = library()
    plays, rec_, fav = history(songs, rr)
    day = day_of(WALL, TZ)
    return World(songs, plays, rec_, fav, day, *expect_mix(None, songs, plays, rec_, fav, day, 0))


def fresh(wd, songs_=None, plays_=None, rec__=None, fav_=None, tz_=TZ, wall=WALL, mixfile=None, artfile=None, setting=None, start=True, count=False):
    """A new machine on the world's library (or the one given), the menu started."""
    m = DM(count=count); m.wall, m.tz = wall, tz_
    stock_world(m, wd.songs if songs_ is None else songs_, wd.plays if plays_ is None else plays_, wd.rec if rec__ is None else rec__, wd.fav if fav_ is None else fav_)
    if mixfile is not None: m.fs[MIX] = mixfile
    if artfile is not None: m.fs[ART] = artfile
    if setting is not None: m.fs[SET] = setting
    m.clock = 1000
    if start: m.start_dm()
    return m


def run_job(m, after=START_MS + 1000):
    m.clock = after
    return m.ticks(limit=600)


def mix_paths(m): return [p.decode('utf-8') for p in X.parse_mix(m.fs[MIX])[7]]



def geometry_tests(ctx):
    """The design's geometry and the constants shared with the payload."""
    expect = ctx.expect
    expect(D.DM_X == U.GRID_MARGIN and D.DM_W == U.GRID_COLS * U.GRID_COVER + (U.GRID_COLS - 1) * U.GRID_GAP and D.DM_X + D.DM_W == 308,
           'the card spans the two covers of the shelf (x 12..308) inside the 310 px scroll view')
    expect((D.DM_HEAD_TOP, D.DM_HEAD_H, D.DM_HEAD_PX, D.DM_HEAD_X) == (U.SH_HEAD_TOP, U.SH_HEAD_H, U.SH_HEAD_PX, U.SH_HEAD_X) and D.DM_HEAD_W < U.SH_HEAD_W
           and D.DM_TOP == U.SH_TOP and D.DM_W_VIEW == U.SH_W, 'the section header and the card top are the Recently Played shelf\'s')
    expect(D.DM_DISC >= 44 and D.DM_DISC_X + D.DM_DISC <= D.DM_W - 10 and D.DM_DISC_Y + D.DM_DISC <= D.DM_H - 10, 'the play disc is a 44 px touch target at least, 10 px inside the card')
    expect(D.DM_PAD + D.DM_SUB_W + 12 <= D.DM_DISC_X, 'the artist lines stop 12 px before the disc')
    expect(D.DM_TITLE_Y1 + D.DM_TITLE_PITCH == D.DM_TITLE_Y2 and D.DM_TITLE_Y2 + D.DM_TITLE_PITCH + D.DM_TITLE_GAP == D.DM_SUB_Y
           and D.DM_SUB_Y + D.DM_SUB_LINES * D.DM_SUB_PITCH + D.DM_BOT_PAD == D.DM_H and D.DM_TITLE_Y1 >= 60, 'the title and artist boxes stack from the card bottom and leave 60 px of free art above')
    expect(D.DM_SEC_H == D.DM_TOP + D.DM_H + D.DM_BOTTOM and D.DM_R * 2 < D.DM_H, 'section height')
    names = ('DM_X', 'DM_W', 'DM_H', 'DM_R', 'DM_TOP', 'DM_BOTTOM', 'DM_SEC_H', 'DM_PAD', 'DM_TITLE_PX', 'DM_TITLE_PITCH', 'DM_TITLE_W', 'DM_TITLE_Y1', 'DM_TITLE_Y2',
             'DM_SUB_PX', 'DM_SUB_PITCH', 'DM_SUB_LINES', 'DM_SUB_Y', 'DM_SUB_W', 'DM_DISC', 'DM_DISC_X', 'DM_DISC_Y', 'DM_MAX_NAMES', 'DM_BUSY_X', 'DM_BUSY_Y')
    expect(all(O[k] == getattr(D, k) for k in names) and O['DM_ZONE_Y'] == D.ZONE_Y and O['DM_RAMP'] == D.RAMP,
           f'patch/offsets.inc DM_* equal tools/pod_dailymix.py ({[k for k in names if O[k] != getattr(D, k)]})')
    expect(O['DM_X'] == O['GRID_MARGIN'] and O['DM_TOP'] == O['SH_TOP'] and O['DM_W'] == 2 * O['GRID_COVER'] + O['GRID_GAP'] and O['DM_SEC_H'] == O['DM_TOP'] + O['DM_H'] + O['DM_BOTTOM'],
           'the payload\'s card is the shelf\'s extent')
    expect(X.SONGS == 25 and X.MIN_SONGS <= X.SONGS and X.PER_ARTIST == 2 and X.PER_ALBUM == 2 and X.MAX_NAMES == D.DM_MAX_NAMES and (X.W, X.H) == (W, H)
           and O['DM_NAME'] == 96 and X.ART_HEAD == 16 and X.TARGETS[2] < X.SONGS and all(X.SLOTS)
           and (X.PLAYS_CAP + X.W_BASE) * X.FAV_X < 65536 and (X.W_BASE + X.lg16(X.ARTIST_CAP)) * X.NEW_X < 65536,
           'pod_mix.py reads the mix constants from offsets.inc (about 25 songs, 2 per artist and per album; every slot has songs and the last one too; the weights fit 16 bits)')
    expect(O['DM_START_MS'] > 5000 == O['RC_RESOLVE_MS'] or O['DM_START_MS'] > O['RC_RESOLVE_MS'], 'a mix is made only after the boot guard\'s 5 s window (RC_RESOLVE_MS) has passed since the menu opened')
    src = open(os.path.join(ROOT, 'patch', 'dailymix.c')).read()
    stock_pl = ('addPlayList', 'deletePlaylist', 'getPlayListMaxId', 'checkPlayListExist', 'deleteAllMusicByPlaylist', 'PL_MARK', 'allmusic_page', 'CLASS_PLAYLIST', 'NAV_TITLE', 'PDEQ_PLAYLIST')
    save_at, save_end = src.index('/* The Add disc\'s playlist:'), src.index('/* The cover cache key of each song')
    outside = src[:save_at] + src[save_end:]
    only_save = ('addPlayList', 'getPlayListMaxId', 'checkPlayListExist', 'createPlayListItem', 'PDEQ_PLAYLIST', 'CLASS_PLAYLISTS', 'NAV_TITLE', 'CLASSINFO')
    expect(not [w for w in stock_pl + only_save if w in outside] and all(w in src[save_at:save_end] for w in ('addPlayList', 'getPlayListMaxId', 'checkPlayListExist', 'createPlayListItem'))
           and 'deletePlaylist' not in src and 'deleteAllMusicByPlaylist' not in src and 'allmusic_page' not in src and 'PL_MARK' not in src and 'CLASS_PLAYLIST_SONGS' not in src,
           'the mix is never a stock playlist but the one-off copy the Add disc saves: the playlist-table calls, the playlist list and the title / classinfo handling exist only in the Add disc code (dp_name .. dp_save: the lookup that shows its check, the save; no delete, no marker, no stock page, the job never touches them)')
    expect(all(n in pod.FUNCTIONS for n in ('createPlayListItem', 'checkPlayListExist', 'getPlayListMaxId', 'addPlayList')) and not [n for n in ('deletePlaylist', 'deleteAllMusicByPlaylist') if n in pod.FUNCTIONS],
           'tools/pod.py pins exactly the four calls the Add disc needs')
    table = re.search(r'static\s+const\s+unsigned\s+short\s+dm_lin\s*\[\s*256\s*\]\s*=\s*\{([^}]*)\}', src, re.S)
    expect(table is not None and [int(n) for n in re.findall(r'\d+', table.group(1))] == D.LIN16,
           'patch/dailymix.c carries every sRGB table value from tools/pod_dailymix.py --c-table')
    expect(len(set(D.LIN16)) > 200 and D.LIN16[0] == 0 and D.LIN16[255] == 65535 and D.lum16((255, 255, 255)) == 65535, 'the table runs from 0 to 65535, white\'s luminance is 1.0')


def generator_tests(ctx):
    """The art generator and the design checks (Python only)."""
    expect = ctx.expect
    tones = TONES
    a, sa = D.art(tones, 7); b, sb = D.art(tones, 7); c, _ = D.art(tones, 8); dd, _ = D.art(tones[::-1], 7)
    expect(a == b and sa == sb, 'the art is a pure function of (tones, seed)')
    expect(a != c and a != dd, 'another seed or another tone order gives another card')
    expect(len(a) == D.DM_H and all(len(r) == D.DM_W for r in a), 'the art is 296 x 220')
    expect(all(px[0] == ((px[0] >> 3) << 3 | px[0] >> 5) and px[1] == ((px[1] >> 2) << 2 | px[1] >> 6)
               and px[2] == ((px[2] >> 3) << 3 | px[2] >> 5) for r in a[::7] for px in r[::5]), 'every pixel is an RGB565 value expanded to 8 bits')
    expect(D.xorshift32(1) == 270369 and D.xorshift32(D.xorshift32(1)) == 67634689, 'xorshift32 is the standard 13/17/5 generator (the C code uses the same)')
    prep = [D.tone_prep(t) for t in ((255, 255, 255), (0, 0, 0), (128, 128, 128), (255, 0, 0), (10, 10, 40), (250, 250, 210), (200, 100, 100), (30, 30, 31))]
    expect(prep[0] == (168,) * 3 and prep[1] == (63,) * 3 and prep[2] == (128,) * 3, f'greys keep to lightness 0.25..0.66 ({prep[:3]})')
    expect(all(D.L_MIN * 5.1 - 3 <= sum((min(p), max(p))) <= D.L_MAX * 5.1 + 3 for p in prep[3:7]), f'colourful tones land in lightness 0.30..0.56 ({prep[3:7]})')
    palettes = [t for _, t in __import__('preview_dailymix').PALETTES]
    palettes += [[(255, 255, 255)] * 2, [(0, 0, 0)] * 2, [(255, 255, 0), (0, 255, 0), (255, 255, 120)], [(255, 255, 255), (250, 250, 210)], [(0, 255, 255), (255, 0, 255), (255, 255, 0), (255, 255, 255)]]
    rnd = random.Random(1234)
    palettes += [[tuple(rnd.randrange(256) for _ in range(3)) for _ in range(rnd.randrange(2, 5))] for _ in range(60)]
    worst = (99, None)
    for i, t in enumerate(palettes):
        rows, a64 = D.art(t, 1000 + i)
        for ink in (D.TITLE_RGB, D.SUB_RGB):
            cr = D.zone_contrast(rows, ink)
            if cr < worst[0]: worst = (cr, t)
    expect(worst[0] >= D.DM_CONTRAST, f'white title and off-white artist text reach {D.DM_CONTRAST}:1 over the art on {len(palettes)} palettes (worst {worst[0]:.2f}:1 {worst[1]})')
    expect(D.art([(30, 30, 45)] * 2, 3)[1] == 10, 'a dark card gets the minimum scrim (10/64)')
    cov = D.corner_cover(D.DM_R)
    expect(cov[0] == 255 and cov[-1] == 0 and len(cov) == 144 and all(cov[y * 12 + x] >= cov[y * 12 + x + 1] for y in range(12) for x in range(11)), 'the corner coverage: opaque outside the arc, none inside, falling along a row')


def text_tests(ctx):
    """The texts in 13 languages and their widths."""
    expect = ctx.expect
    raw = raw_dir()
    font = Ttf(os.path.join(raw, 'fonts', 'default.ttf'))
    width = lambda t, px: awtk_width(font, t, px)
    expect(all(set(v) == set(D.LOCALES) for v in D.TEXT.values()) and set(D.TEXT) == {'Made for You', 'Daily Mix', 'Regenerate Daily Mix', '%s and more', '%s, %s'} == set(pod_i18n.DAILY_KEYS),
           'five keys, 13 locales each, in tools/pod_i18n.py')
    expect(all(D.TEXT['%s and more'][l].count('%s') == 1 and D.TEXT['%s and more'][l].count('%') == 1 and D.TEXT['%s, %s'][l].count('%s') == 2 and D.TEXT['%s, %s'][l].count('%') == 2
               for l in D.LOCALES), 'the "and more" template has one %s, the join template two')
    probe = StbText(font, 20)
    missing = {c: l for l in D.LOCALES for k in D.TEXT for c in D.TEXT[k][l] if c not in ' %s' and probe.box(c) is None}
    expect(not missing, f'every character of the texts has ink in the font ({missing})')
    homeset, rows = homeset_rows()
    lab_w = lambda r: next(w for w in r.children if w.type == 'hscroll_label').w
    secs = pod_ui.build_page(pod_pages.SECTIONS_PAGE)
    sec_rows = [w for w in secs.find('pod_scrollview').children if w.type == 'list_item']
    expect([r.name for r in rows] == [f'pod_row{i}' for i in range(4)] and [r.name for r in sec_rows] == ['pod_row0', 'pod_row1', 'pod_row2'] and lab_w(sec_rows[1]) == lab_w(sec_rows[0]) == lab_w(sec_rows[2]),
           'Settings > Home Screen has four rows (Regenerate Daily Mix the last); the Sections page has the rows Daily Mix, Recent Albums and Listening Stats with one label box')
    sw_room, act_room = lab_w(sec_rows[0]), lab_w(rows[3])
    over = []
    for l in D.LOCALES:
        if width(D.tr(l, 'Made for You'), D.DM_HEAD_PX) > D.DM_HEAD_W - 4: over.append((l, 'header'))
        if any(width(t, D.DM_TITLE_PX) > D.DM_TITLE_W for t in D.title_lines(D.tr(l, 'Daily Mix'))): over.append((l, 'title'))
        if width(D.tr(l, 'Daily Mix'), 21) > sw_room: over.append((l, 'sections row'))
        if width(D.tr(l, 'Regenerate Daily Mix'), 21) > act_room: over.append((l, 'action row'))
        lines = D.artist_lines(lambda t: width(t, D.DM_SUB_PX), ['Radiohead', 'Björk', 'Air', 'Portishead'], l)
        if not (1 <= len(lines) <= D.DM_SUB_LINES and all(width(t, D.DM_SUB_PX) <= D.DM_SUB_W for t in lines)): over.append((l, 'artists'))
        long_names = ['Rimsky-Korsakov Philharmonic Orchestra of Saint Petersburg', 'Beethoven', 'Bach']
        lines = D.artist_lines(lambda t: width(t, D.DM_SUB_PX), long_names, l)
        if not (1 <= len(lines) <= D.DM_SUB_LINES and all(width(t, D.DM_SUB_PX) <= D.DM_SUB_W for t in lines)): over.append((l, 'long artists'))
    expect(not over, f'header, title lines, the Sections row and the Home Screen\'s action row ({sw_room} / {act_room} px) and the artist lines fit in all 13 languages ({over})')
    expect(D.title_lines('Daily Mix') == ['Daily', 'Mix'] and D.title_lines('Tagesmix') == ['Tagesmix'], 'the title splits at its first space')
    expect(D.artist_lines(lambda t: len(t) * 6, ['Radiohead', 'Björk', 'Air', 'Portishead'], 'en_US') == ['Radiohead, Björk, Air and more'], 'at most three names, as "A, B, C and more"')
    expect(D.join_names('zh_CN', ['甲', '乙', '丙']) == '甲、乙、丙' and D.join_names('en_US', ['a', 'b']) == 'a, b' and D.join_names('en_US', ['a']) == 'a', 'the names are joined by the locale\'s template')


def asset_tests(ctx):
    """The built assets: the disc images and Home Screen metadata."""
    expect = ctx.expect
    raw = raw_dir()
    xx = os.path.join(raw, 'images', 'xx')
    from PIL import Image
    for n, pressed in (('dm_disc', False), ('dm_disc_down', True)):
        im = Image.open(os.path.join(xx, n + '.png')).convert('RGBA')
        ref = mod_icons.glass_image(48, 48, 24, pressed)
        ring = [(x, y) for y in range(48) for x in range(48) if (x - 23.5) ** 2 + (y - 23.5) ** 2 > 15 ** 2]
        expect(im.size == (48, 48) and all(im.getpixel(p) == ref.getpixel(p) for p in ring) and im.getpixel((0, 0))[3] == 0 and (255, 255, 255, 255) in im.getdata()
               and open(os.path.join(xx, n + '.png'), 'rb').read() == open(os.path.join(mod_icons.PNG, n + '.png'), 'rb').read(),
               f'{n}.png: the 48 px glass disc (pressed={pressed}) with the white play glyph in the middle, the committed file')
    expect(set(n for n in ('dm_disc', 'dm_disc_down') if os.path.exists(os.path.join(mod_icons.PNG, n + '.png'))) == {'dm_disc', 'dm_disc_down'}
           and {'dm_disc', 'dm_disc_down'} <= set(mod_icons.pod_names()), 'the disc images are committed and added by the build')
    expect(pod_pages.ACT_REGEN in pod_pages.NO_CHEVRON_ACTIONS and pod_pages.ACT_REGEN not in pod_pages.SWITCH_ACTIONS,
           'the rows\' kinds in tools/pod_pages.py')


def setting_tests(ctx):
    """The switch file."""
    expect = ctx.expect
    m = Machine(); m.dirs.add('/mnt/data')
    expect(m.call(PSYMS['dailymix_setting'], count=100000) == 1, 'no file: the card is on')
    for content, want in ((b'1\n', 1), (b'0\n', 0), (b'0', 0), (b'', 1), (b'x', 1), (b'10', 1), (b'0x', 1), (b'00', 1)):
        m.fs[SET] = content
        expect(m.call(PSYMS['dailymix_setting'], count=100000) == want, f'switch file {content!r}: {"on" if want else "off"}')
    m.fs[SET] = b'1\n'
    expect(m.call(PSYMS['dailymix_toggle'], count=400000) == 0 and m.fs[SET] == b'0\n' and ('rename', SET_TMP, SET) in m.calls and m.call(PSYMS['dailymix_toggle'], count=400000) == 1 and m.fs[SET] == b'1\n',
           'a tap flips the setting and saves it atomically (temp file, rename)')
    m.fail.add(('write', SET_TMP)); before = m.fs[SET]
    expect(m.call(PSYMS['dailymix_toggle'], count=400000) == 0xffffffff and m.fs[SET] == before, 'a failed save changes nothing and answers -1')


def file_tests(ctx):
    """The mix file and the art file, read strictly."""
    expect = ctx.expect
    day0 = day_of(WALL)
    good = mix_file()
    expect(X.parse_mix(good) == (day0, 0x1234abcd, 0x0badf00d, 0, 25, TONES, [b'Radiohead', 'Björk'.encode(), b'Air'], [p.encode() for p in PATHS], MADE), 'the model reads its own file')
    old = mix_file(made=None)
    expect(X.parse_mix(old) == X.parse_mix(good)[:8] + (0,) and old.startswith(b'M1X2\n') and b'\t0\t25\n' in old, 'an M1X2 file (no made time) is still read: made 0')
    mh = b'%08x' % MADE
    expect(good.startswith(b'M1X3\n') and good.count(b'\n') == 4 + 25 and good.split(b'\n')[0:1] == [b'M1X3'] and b'\t0\t25\t' + mh + b'\n' in good and b'.m3u' not in good.lower(), 'M1X3, the header (made time last), the tones, the names, then 25 paths one a line; the paths are plain lines, no playlist syntax')
    p255, p256 = '/' + 'a' * 254, '/' + 'a' * 255
    corpus = [good,
              good.replace(b'M1X3', b'M1X1'), good.replace(b'M1X3', b'M1X2'), good.replace(b'M1X3', b'M1X4'), old, old.replace(b'M1X2', b'M1X3'),
              good.replace(mh, mh.upper()), good.replace(mh, mh[1:]), good.replace(mh, mh + b'0'), good.replace(b'\t' + mh, b' ' + mh), good.replace(mh + b'\n', mh + b'\t\n'), good[:-1], good + b'\n', good + b'x', b'', good[:5], good.replace(b'\t', b' ', 1), good.replace(b'1234abcd', b'1234ABCD'),
              good.replace(b'1234abcd', b'1234abc'), good.replace(b'1234abcd', b'00000000'), good.replace(f'{day0}'.encode(), b'0', 1), good.replace(f'{day0}'.encode(), b'0' + f'{day0}'.encode(), 1),
              good.replace(b'\t0\t25\t', b'\t256\t25\t'), good.replace(b'\t0\t25\t', b'\t0\t24\t'), good.replace(b'\t0\t25\t', b'\t0\t26\t'), good.replace(b'\t0\t25\t', b'\t0\t10\t'), good.replace(b'\t0\t25\t', b'\t0\t025\t'),
              good.replace(b' ', b'', 1), good.replace(b'46 6e', b'46'), good.replace(b'Radiohead', b''), good.replace(b'Radiohead', b'Radio\x01head'),
              good.replace(b'\tAir', b''), good.replace(b'Air', b'Air\tFour'), good.replace(b'Air', b'A' * 95), good.replace(b'Air', b'A' * 96), good.replace(b'Air', b'A' * 300),
              good.replace(b'\n', b'\r\n'), good.replace(b'46', b'4G', 1), b'M1X2\n' + b'\n' * 5, b'M1X2\n' + b'\n' * 40,
              mix_file(regen=255, tones=[(1, 2, 3), (4, 5, 6)], names=['x'], paths=PATHS[:10]), mix_file(paths=PATHS[:9]), mix_file(paths=PATHS + ['/mnt/mmc/extra.flac']),
              mix_file(tones=[(1, 2, 3)] * 5, names=['x']), mix_file(tones=[(1, 2, 3)], names=['x']), mix_file(tones=[(1, 2, 3)] * 4, names=['a', 'b', 'c', 'd']),
              mix_file(paths=[p255] + PATHS[1:]), mix_file(paths=[p256] + PATHS[1:]), mix_file(paths=['/a b/ü ß/日本語.flac'] + PATHS[1:]), mix_file(paths=[PATHS[0] + '\x7f'] + PATHS[1:]),
              good.replace(PATHS[0].encode(), b'/x\x01y'), good.replace(PATHS[0].encode() + b'\n', b'\n', 1), good.replace(PATHS[0].encode(), b'/x\ty'), good.replace(PATHS[24].encode() + b'\n', PATHS[24].encode()),
              good.replace(PATHS[24].encode() + b'\n', b'') + b'\n']
    mm = DM()
    seen = []
    for k, data in enumerate(corpus):
        mm.fs[MIX] = data; mm.fs.pop(ART, None); mm.hide_all()
        mm.start_dm()
        want = X.parse_mix(data) is not None
        seen.append((mm.up(), want))
    expect(all(g == w for g, w in seen), f'the payload accepts exactly the files the model accepts, {sum(w for _, w in seen)} valid of {len(corpus)} ({[(k, g, w) for k, (g, w) in enumerate(seen) if g != w]})')
    mm.fs.pop(MIX, None); mm.hide_all(); mm.start_dm()
    expect(not mm.up(), 'no mix file: the section stays hidden and the menu is as it was')
    mm.fs[MIX] = good; mm.fs[SET] = b'0\n'; mm.hide_all(); mm.start_dm()
    expect(not mm.up(), 'a valid mix with the switch off: hidden')
    mm.fs[SET] = b'1\n'; mm.hide_all(); mm.start_dm()
    expect(mm.up(), 'a valid mix with the switch on: dailymix_home reports mix shown')
    art_ok = art_file()
    m3 = DM(); m3.fs[MIX] = good; m3.fs[ART] = art_ok; m3.fs[SET] = b'0\n'; m3.start_dm(); m3.clock = 1
    m3.call(PSYMS['dm_tick'], a0=0, count=2000000)
    expect(not m3.bitmaps and 'timer_add' not in m3.names() and not m3.up(), 'with the card off the art file is not read and no bitmap is made (the timer ends)')
    m3.fs[SET] = b'1\n'; m3.fire(EVT_FG)
    m3.ticks()
    expect(len(m3.bitmaps) == 1 and m3.up(), 'switched on, the menu in front again: the section is up and its art is read')
    expect(X.parse_art(art_ok, 0x0badf00d) is not None and X.parse_art(art_ok, 1) is None and X.parse_art(art_ok[:-1], 0x0badf00d) is None and X.parse_art(b'M1XB' + art_ok[4:], 0x0badf00d) is None
           and X.parse_art(art_ok[:100] + b'\0\0' + art_ok[102:], 0x0badf00d) is None and len(art_ok) == 16 + W * H * 2, 'the art file model: size, magic, art seed and checksum')
    # the card reads a valid art file into its bitmap (the corners blended into black); a bad one makes the art again
    words = [(x * 7 + y * 3) & 0xffff for y in range(H) for x in range(W)]
    mm = DM(count=PERF); mm.fs[MIX] = good; mm.fs[ART] = X.dump_art(words, 0x0badf00d); mm.start_dm(); mm.clock = 1
    c0 = mm.ticks()
    bm = [b for b in mm.bitmaps]
    data, bw, bh = mm.bitmaps[bm[-1]]
    px = struct.unpack(f'<{W * H}I', bytes(mm.u.mem_read(data, W * H * 4)))
    exp_rows = [[D.expand565(words[y * W + x]) for x in range(W)] for y in range(H)]
    D.round_corners(exp_rows)
    exp_px = [0xff000000 | r | g << 8 | b_ << 16 for row in exp_rows for r, g, b_ in row]
    expect((bw, bh) == (W, H) and list(px) == exp_px and len(c0) == 1,
           f'a valid art file is read into the 296 x 220 bitmap, expanded from RGB565 with the four 12 px corners blended into black, in one tick ({c0[0]} instructions)')
    expect(px[0] == 0xff000000 and px[W * H - 1] == 0xff000000 and px[W * (H - 1)] == 0xff000000 and px[W - 1] == 0xff000000 and px[W // 2] != 0xff000000, 'the corner pixels are black, the top middle is not')
    for name, data_ in (('wrong art seed', X.dump_art(words, 5)), ('short', art_ok[:-2]), ('bad checksum', art_ok[:200] + b'\x55' + art_ok[201:]), ('bad magic', b'XXXX' + art_ok[4:])):
        m2 = DM(); m2.fs[MIX] = good; m2.fs[ART] = data_; m2.start_dm(); m2.clock = 1
        cs = m2.ticks()
        wrote = m2.fs.get(ART)
        expect(len(cs) > 5 and wrote and X.parse_art(wrote, 0x0badf00d) is not None, f'{name}: the art is made again from the mix\'s tones and seed and written ({len(cs)} ticks)')


def art_tests(ctx):
    """The art in C against the model, pixel for pixel."""
    expect = ctx.expect
    tones, day0, rnd = TONES, day_of(WALL), random.Random(1234)
    arts = [(tones, 0x0badf00d), ([(30, 30, 45)] * 2, 3), ([(255, 255, 255), (250, 250, 210)], 99), ([(255, 255, 0), (0, 255, 0), (255, 255, 120)], 12345),
            ([(0, 255, 255), (255, 0, 255), (255, 255, 0), (255, 255, 255)], 0xdeadbeef), ([(128, 128, 128), (60, 60, 60), (200, 200, 200)], 7), ([(10, 10, 12)] * 2, 0)]
    arts += [([tuple(rnd.randrange(256) for _ in range(3)) for _ in range(rnd.randrange(2, 5))], rnd.getrandbits(32) | 1) for _ in range(1)]
    worst_cost, total_cost, nart = 0, 0, 0
    ma = DM(count=PERF)
    bad = []
    for k, (tn, seed) in enumerate(arts):
        mix = X.dump_mix(day0, 0x1111, seed & 0xffffffff, 0, tn, ['Radiohead'], PATHS)
        ma.fs[MIX] = mix; ma.fs.pop(ART, None); ma.hide_all(); ma.start_dm(); ma.clock = 1
        cs = ma.ticks()
        rows, a64 = D.art(tn, seed)
        want = X.dump_art(words_of(rows), seed & 0xffffffff)
        got = ma.fs.get(ART)
        if PERF: total_cost += sum(cs); worst_cost = max(worst_cost, max(cs)); nart += 1
        data, _, _ = ma.bitmaps[list(ma.bitmaps)[-1]]
        pxs = struct.unpack(f'<{W * H}I', bytes(ma.u.mem_read(data, W * H * 4)))
        er = [[tuple(px) for px in row] for row in rows]; D.round_corners(er)
        if got != want or list(pxs) != [0xff000000 | r | g << 8 | b_ << 16 for row in er for r, g, b_ in row]: bad.append((k, got is not None and got == want))
    expect(not bad, f'the card art made by the payload equals pod_dailymix.art + the blended corners, byte for byte (the file) and pixel for pixel (the bitmap), on {len(arts)} palettes and seeds ({bad})')
    if PERF:
        print(f'  (art: {total_cost // nart} instructions for one card on average over {nart}, at most {worst_cost} in one tick of {O["DM_ROWS"]} rows)')
        expect(worst_cost < 3_000_000, f'one art tick stays under 3 million instructions ({worst_cost})')


def job_tests(ctx):
    """The whole job on a library, then Regenerate on the same machine."""
    expect = ctx.expect
    wd = world(); songs, plays, rec_, fav, day, mdl, picks, seed, aseed = wd
    m = fresh(wd, count=PERF)
    m.screen(False); m.clock = START_MS + 1000; m.call(PSYMS['dm_tick'], count=2000000)
    expect([c[2] for c in m.calls if c[0] == 'timer_add'] == [1000] and not any(c[0] == 'loadLocalClassList' for c in m.calls), 'dark Daily Mix defers pending work with one one-second check')
    m.screen(True); m.call(PSYMS['dm_tick'], count=2000000)
    expect([c[2] for c in m.calls if c[0] == 'timer_add'] == [O['DM_TICK_MS']], 'first lit Daily Mix check starts the pending job at its normal cadence')
    m.call(PSYMS['dm_tick'], count=2000000)
    expect(any(c[0] == 'loadLocalClassList' for c in m.calls), 'the resumed job loads its first list')
    m.screen(False); m.call(PSYMS['dm_tick'], count=2000000)
    expect([c[2] for c in m.calls if c[0] == 'timer_add'] == [1000] and not any(c[0] in ('loadLocalClassList', 'widget_load_image') for c in m.calls), 'an active job pauses with one one-second check')
    m.fire(EVT_DESTROY); m.call(PSYMS['dm_tick'], count=2000000)
    expect(not m.calls, 'a stray Daily Mix timer after destroy does nothing')
    m = fresh(wd, count=PERF)
    expect(not m.up(), 'no mix yet: the card is hidden')
    # nothing is made inside the boot guard's window: the first ticks only arm the timer
    m.clock = 3000; m.call(PSYMS['dm_tick'], a0=0, count=2000000)
    expect(not [c for c in m.calls if c[0] in ('loadLocalClassList',)] and ('timer_add', PSYMS['dm_tick'], START_MS - 2000) in [(c[0], c[1], c[2]) for c in m.calls if c[0] == 'timer_add'],
           f'before DM_START_MS nothing is read; the timer waits for the rest of it ({[c for c in m.calls if c[0] == "timer_add"]})')
    found = put_tones(m, songs, picks, mdl)
    costs = run_job(m)
    want_tones = X.fill_tones(found, seed)
    names = X.top_artists(mdl, picks)
    expect(mix_paths(m) == [mdl[i]['path'] for i in picks] and len(picks) == 25, f'the mix file holds the model\'s 25 picks\' paths in play order ({len(mix_paths(m))} paths)')
    arts_ = [mdl[i]['artist'] for i in picks]; albs = [mdl[i]['album'] for i in picks]
    expect(max(arts_.count(a) for a in set(arts_)) <= 2 and max(albs.count(a) for a in set(albs)) <= 2 and all(a != b for a, b in zip(arts_, arts_[1:])),
           'at most 2 songs of an artist and 2 of an album, no artist twice in a row')
    expect(m.fs.get(MIX) == X.dump_mix(day, seed, aseed, 0, want_tones, names, [mdl[i]['path'] for i in picks], m.wall), f'the mix file: M1X3, day {day}, the model\'s seed, art seed, the covers\' tones, the top artists, the 25 paths ({m.fs.get(MIX)[:60]})')
    classes = {c[1] for log in m.tick_log for c in log if c[0] == 'loadLocalClassList'}
    expect(classes <= {CLS_LIB, CLS_REC, CLS_OFT, CLS_FAV, CLS_ALB}, f'the job reads the library, Most Played, Recently Played, Favourites and the albums and never the stock playlists ({[hex(c) for c in classes]})')
    wr = written(m, m.tick_log)
    expect({MIX, MIX_TMP, ART, ART_TMP} <= wr and all((p == CARD_DIR or p.startswith(CARD_DIR + '/')) and not p.lower().endswith(('.m3u', '.m3u8')) and '_explaylist_data' not in p for p in wr),
           f'every file the job writes or renames is under /mnt/mmc/.m1plus (or is its directory) and is no .m3u / .m3u8 the stock Import could read ({sorted(wr)})')
    expect(CARD_DIR not in fresh(wd, start=False).dirs and CARD_DIR in wr and CARD_DIR in m.dirs and MIX_DIR in wr and MIX_DIR in m.dirs
           and m.calls.index(('mkdir', CARD_DIR)) < m.calls.index(('mkdir', MIX_DIR)),
           'the card had no mix directory: the writer made the card folder, then daily-mix in it (mkdir), and the job committed into it')
    rows_art, _ = D.art(want_tones, aseed)
    expect(m.fs.get(ART) == X.dump_art(words_of(rows_art), aseed), 'the art file is the model\'s art for the mix\'s tones and art seed')
    flat = [c for log in m.tick_log for c in log if c[0] in ('loadLocalClassList', 'deque_clear')]
    lib_at = flat.index(('loadLocalClassList', CLS_LIB)); alb_at = flat.index(('loadLocalClassList', CLS_ALB))
    expect(flat.count(('loadLocalClassList', CLS_LIB)) == 1 and [c[0] for c in flat[lib_at + 1:alb_at]] == ['deque_clear'],
           f'the library is read once: the picks are copied from the list the candidates were read from, which is then freed before the albums are read ({flat})')
    expect(m.deques[m.word(pod.DATA['PDEQ_SHOWLIST'][0])] == [], 'and no list is left in *pdeq_showlist when the job is done')
    expect(m.up() and not [c for c in m.calls if c[0] == 'deletePlaylist'], 'the card is shown with the new mix')
    if PERF:
        expect(len(costs) < 120 and max(costs) < 5_000_000, f'the job: {len(costs)} ticks, the most expensive {max(costs)} instructions, {sum(costs)} in all (30 ms apart)')
        print(f'  (daily mix, {len(songs)} songs: {len(costs)} ticks, {sum(costs)} instructions in all, at most {max(costs)} in one tick; art {O["DM_ROWS"]} rows a tick)')
    # the same day again: nothing to do
    m.call(PSYMS['dm_tick'], a0=0, count=2000000)
    expect('timer_add' not in m.names() and not [c for c in m.calls if c[0] == 'loadLocalClassList'], 'the same day: no job')
    m.fire(EVT_FG)
    expect('timer_add' not in m.names(), 'the menu in front again on the same day: no job, no timer')

    # ---- Regenerate (on the machine of the first mix): a new seed, the next regeneration count, a new playlist; two asks are one; with the card off it waits
    m.call(PSYMS['dailymix_regen'], count=100000)
    expect([c[1] for c in m.calls if c[0] == 'toast'] == ['New mix when Home opens'], 'an accepted ask shows the toast')
    m.call(PSYMS['dailymix_regen'], count=100000)
    m.fire(EVT_FG)
    expect('timer_add' in m.names(), 'Regenerate Daily Mix: the next time the Home menu is in front a timer starts the job')
    m.clock += 1000
    m.ticks(limit=600)
    mdl1, picks1, seed1, aseed1 = expect_mix(None, songs, plays, rec_, fav, day, 1, prev=[mdl[i]['path'] for i in picks])
    pm = X.parse_mix(m.fs[MIX])
    expect(pm and pm[1] == seed1 and pm[3] == 1 and pm[1] != X.seed_for(day, 0) and mix_paths(m) == [mdl1[i]['path'] for i in picks1] and not set(picks1) & set(picks),
           'regeneration (asked twice): seed of (day, 1), regen count 1, the model\'s picks without any song of the mix it replaces, the file replaced')
    m.call(PSYMS['dm_tick'], a0=0, count=2000000)
    expect('timer_add' not in m.names(), 'and nothing more is asked of the next tick')
    m = fresh(wd, setting=b'0\n'); m.call(PSYMS['dm_tick'], a0=0, count=2000000)   # (the one-shot of the start, which arms nothing with the card off)
    m.call(PSYMS['dailymix_regen'], count=100000)
    expect(not [c for c in m.calls if c[0] == 'toast'], 'a refused ask (card off) shows no toast')
    m.fire(EVT_FG); m.clock += 20000; m.fire(EVT_FG)
    expect('timer_add' not in m.names() and MIX not in m.fs, 'with the card off nothing is made, not even for Regenerate')
    m.fs[SET] = b'1\n'; m.fire(EVT_FG)
    expect('timer_add' in m.names(), 'switched on again, the pending Regenerate runs')

    # ---- grey / low-saturation covers are skipped for deeper colourful albums in the mix, or completed from dm_palette
    ranked_albs = [a for a, _ in X.ranked([mdl[i]['album'] for i in picks], X.fold_hash)][:8]
    if len(ranked_albs) >= 5:
        mg = fresh(wd)
        greys = [(99, 108, 117), (140, 140, 140), (168, 165, 162)]
        vivid = [(200, 90, 60), (60, 120, 200)]
        for title, t in zip(ranked_albs[:5], greys + vivid):
            artist = next(s['artist'] for s in songs if s['album'] == title)
            mg.call(PSYMS['m1_tone_put'], a0=key_of(artist, title), a1=tone_word(t), count=100000)
        run_job(mg)
        pm_g = X.parse_mix(mg.fs[MIX])
        expect(pm_g and pm_g[5] == vivid, f'grey top albums are skipped in favour of later colourful albums in the mix ({pm_g and pm_g[5]})')
    ma = fresh(wd)
    for title in ranked_albs:
        artist = next(s['artist'] for s in songs if s['album'] == title)
        ma.call(PSYMS['m1_tone_put'], a0=key_of(artist, title), a1=tone_word((140, 140, 140)), count=100000)
    run_job(ma)
    pm_a = X.parse_mix(ma.fs[MIX])
    expect(pm_a and pm_a[5] == X.fill_tones([], seed), f'all-grey albums fall back to dm_palette ({pm_a and pm_a[5]})')


def library_tests(ctx):
    """Other libraries: podcast episodes, a previous mix, thin libraries."""
    expect = ctx.expect
    wd = world(); songs, plays, rec_, fav, day, mdl, picks, seed, aseed = wd
    # ---- podcast episodes (docs/modules/podcasts.md) are no candidates: a library with a dozen of them, each the most played song of the card, gives the same mix as the library without
    eps_p = [dict(path=(f'/mnt/mmc/Podcasts/Show {i % 3}/ep{i:02d}.mp3' if i % 2 else f'/mnt/mmc/Audiobooks/Book {i % 3}/p{i:02d}.mp3'), artist='Narrator', album='A Show', title=f'Episode {i}', name=f'ep{i:02d}.mp3') for i in range(12)]
    plays_p = dict(plays); plays_p.update({len(songs) + i: 300 for i in range(12)})
    mp = fresh(wd, songs_=songs + eps_p, plays_=plays_p)
    put_tones(mp, songs, picks, mdl)
    run_job(mp)
    expect(mix_paths(mp) == [mdl[i]['path'] for i in picks] and not any('/Podcasts/' in p or '/Audiobooks/' in p for p in mix_paths(mp)),
           'the Daily Mix skips podcast episodes and book parts (a path under /mnt/mmc/Podcasts/ or Audiobooks/): the mix is the one of the library without them')

    # ---- a previous mix: yesterday's is shown while the new one is made and replaced by the new file; an old "Daily Mix" stock playlist is not our business (no cleanup code)
    ymix0 = X.dump_mix(day - 1, 5, 6, 3, [(1, 2, 3), (4, 5, 6)], ['Old'], PATHS[:10])   # (yesterday was made three times)
    m = fresh(wd, mixfile=ymix0)
    expect(m.up(), 'yesterday\'s mix is shown while the new one is made')
    put_tones(m, songs, picks, mdl)
    run_job(m)
    parsed = X.parse_mix(m.fs[MIX])
    expect(parsed and parsed[0] == day and parsed[3] == 0 and parsed[1] == seed and mix_paths(m) == [mdl[i]['path'] for i in picks] and m.fs[MIX] != ymix0,
           'the new day replaces the file: the day\'s seed, regeneration 0 (a new day starts again), the model\'s picks')
    expect(not [c for log in m.tick_log for c in log if c[0] == 'loadLocalClassList' and c[1] in (0xf00b, 0xff13)], 'no stock playlist is read (the playlist-table calls are not even pinned: the source check above)')

    small = small_library()
    # ---- thin libraries: the limits loosen a step at a time until the mix is full; untagged songs count by their folder
    def thin(lib, what, most):
        m = fresh(wd, songs_=lib, plays_={}, rec__=(), fav_=()); run_job(m)
        p = X.select(model(lib, {}, [], set()), X.seed_for(day, 0))
        keys = [X.tag_hash(lib[i]['artist'], lib[i]['path']) for i in p]
        expect(len(p) == 25 and mix_paths(m) == [lib[i]['path'] for i in p] and max(keys.count(k) for k in keys) <= most,
               f'{what}: the model\'s 25 picks, at most {most} of one artist ({len(mix_paths(m))} paths, {sorted(keys.count(k) for k in set(keys))})')
    thin(small, f'{X.MIN_LIB} songs of 8 artists, an album each (2 per artist would give 15)', 25)
    thin([dict(path=f'/mnt/mmc/T/{i % 3}/{i % 6}/{i}.flac', artist=f'Trio {i % 3}', album=f'LP {i % 6}', title=f'T{i}', name=f'{i}.flac') for i in range(300)],
         '300 songs of 3 artists (2 per artist would give 6)', 25)
    thin([dict(path=f'/mnt/mmc/U/{i % 30}/{i}.flac', artist='', album='', title=f'T{i}', name=f'{i}.flac') for i in range(300)], '300 untagged songs in 30 folders', 2)


def variety_tests(ctx):
    """The slots, the mix before and the songs added lately."""
    expect = ctx.expect
    wd = world(); songs, plays, rec_, fav, day, mdl, picks, seed, aseed = wd
    # ---- the day's variates are independent from path to path and from day to day (measured against the mathematics, not against a second copy of
    # the code: a word that is linear in (path ^ seed) passes every model comparison and still ties two paths together on every day)
    ph = [X.cc_fnv(f'/mnt/mmc/Music/{i:03d}.flac') for i in range(100)]
    seeds = [X.seed_for(day + d, 0) for d in range(2000)]
    duel = [sum(X.expo(s, ph[i]) < 4 * X.expo(s, ph[i + 1]) for s in seeds) / 20 for i in range(0, 100, 2)]
    duel += [sum(X.expo(s, h) < 4 * X.expo(s, l) for s in range(1, 20001)) / 200 for h, l in ((ph[58], ph[46]), (ph[46], ph[58]))]
    expect(all(74 <= v <= 88 for v in duel), f'a song of four times the weight wins about four draws of five against any other, over the days and over '
           f'consecutive seeds ({min(duel):.1f}..{max(duel):.1f} %, 80 expected)')
    co = {}
    for s in seeds:
        top = sorted(range(100), key=lambda i: (X.expo(s, ph[i]), i))[:25]
        for a in top:
            for b in top:
                if a < b: co[a, b] = co.get((a, b), 0) + 1
    cov = [co.get((a, b), 0) for a in range(100) for b in range(a + 1, 100)]
    expect(70 <= min(cov) and max(cov) <= 180, f'of 100 equal songs no two come together more or less often than chance: every pair is in the first 25 '
           f'on {min(cov)}..{max(cov)} of 2000 days (121 expected)')
    lone = [sum(1 for s in seeds if X.expo(s, h) <= 106) for h in ph]           # the word's top octave, mantissa from 150 / 256 up: 106 words of 512
    expect(all(330 <= v <= 500 for v in lone), f'a song\'s variate is 106 or less on 106 days of 512 ({min(lone)}..{max(lone)} of 2000, 414 expected)')
    # ---- the slots: favourites and songs to hear again are played ones, the new ones never played
    kind = lambda i: 'new' if not mdl[i]['plays'] else 'recent' if mdl[i]['recpos'] is not None else 'played'
    kinds = [kind(i) for i in picks]
    expect(len(picks) == 25 and kinds.count('new') >= X.SLOTS[2] and kinds.count('played') >= X.SLOTS[1] and len(kinds) - kinds.count('new') >= X.SLOTS[0] + X.SLOTS[1],
           f'the world\'s mix has every slot: {X.SLOTS[0]} favourites, {X.SLOTS[1]} played songs outside the last 100, {X.SLOTS[2]} never played, the rest any ({sorted(kinds)})')
    days = [set(X.select(mdl, X.seed_for(day + d, 0))) for d in range(8)]
    expect(all(len(a & b) <= 12 for a, b in zip(days, days[1:])) and len(set().union(*days)) >= 100,
           f'eight days draw eight different mixes even without the mix before ({[len(a & b) for a, b in zip(days, days[1:])]} songs shared by neighbours, {len(set().union(*days))} songs in all)')
    # ---- the mix before (yesterday's here: today's model picks) is left out of the new one
    ypaths = [mdl[i]['path'] for i in picks]
    m = fresh(wd, mixfile=X.dump_mix(day - 1, 5, 6, 0, [(1, 2, 3), (4, 5, 6)], ['Old'], ypaths)); run_job(m)
    p2 = X.select(mdl, seed, hashes(ypaths))
    expect(mix_paths(m) == [mdl[i]['path'] for i in p2] and len(p2) == 25 and not set(p2) & set(picks), 'a mix on the card: the new one is the model\'s without any of its songs')
    # ---- ... unless the library is too thin: the last step of the limits takes them again
    small = small_library()
    msmall = model(small, {}, [], set())
    y = [small[i]['path'] for i in X.select(msmall, X.seed_for(day - 1, 0))]
    m = fresh(wd, songs_=small, plays_={}, rec__=(), fav_=(), mixfile=X.dump_mix(day - 1, 5, 6, 0, [(1, 2, 3), (4, 5, 6)], ['Old'], y)); run_job(m)
    p3 = X.select(msmall, seed, hashes(y))
    expect(len(y) == 25 and mix_paths(m) == [small[i]['path'] for i in p3] and len(p3) == 25 and set(mix_paths(m)) & set(y),
           f'{X.MIN_LIB} songs and a mix of 25 on the card: still 25 songs, the model\'s, some of them again ({len(set(mix_paths(m)) & set(y))})')
    # ---- songs added in the last MIX_NEW_DAYS days weigh more among the never played (songtable.time_create against the job's clock; none or a later time: no more)
    late = {i for i, s in enumerate(songs) if i not in plays and i % 3 == 0}
    songs_a = [dict(s, added=WALL - 5 * 86400 if i in late else WALL + 86400 if i % 7 == 0 else WALL - X.NEW_DAYS * 86400 if i % 7 == 1 else WALL - 400 * 86400 if i % 7 < 5 else 0) for i, s in enumerate(songs)]
    m = fresh(wd, songs_=songs_a); run_job(m)
    mdl_a = model(songs_a, plays, rec_, fav)
    p4 = X.select(mdl_a, seed, (), WALL)
    w_new = X.weights(dict(mdl_a[min(late)], added=WALL - 1), 0, WALL)[2]
    expect(late and mix_paths(m) == [mdl_a[i]['path'] for i in p4] and p4 != picks, f'{len(late)} never played songs added five days ago: the model\'s mix for the job\'s clock, another one than without the times')
    expect(w_new == X.NEW_X * X.weights(dict(mdl_a[min(late)], added=WALL - X.NEW_DAYS * 86400), 0, WALL)[2] == X.NEW_X * X.weights(dict(mdl_a[min(late)], added=WALL + 1), 0, WALL)[2]
           == X.NEW_X * X.weights(dict(mdl_a[min(late)], added=0), 0, WALL)[2] == X.NEW_X * X.W_BASE,
           f'the weight of a new song: {X.NEW_X} times inside the {X.NEW_DAYS} days, once at the edge, for a later time and for none')


def clock_tests(ctx):
    """The clock decides the day."""
    expect = ctx.expect
    wd = world()
    # ---- the clock decides the day (local time) and a clock that is not set makes no mix
    import calendar, datetime
    epoch = datetime.date(1970, 1, 1).toordinal()
    m = fresh(wd, wall=1000); run_job(m)
    expect(MIX not in m.fs, 'a clock that is not set (before 2020) makes no mix')
    for y, mo, dd_, hh, off in ((2027, 1, 1, 12, 0), (2027, 3, 1, 12, 0), (2028, 2, 29, 12, 0), (2028, 3, 1, 12, 0), (2026, 12, 31, 12, 0), (2037, 3, 1, 12, 0), (2021, 6, 15, 12, 0),
                                (2027, 6, 15, 22, 5), (2027, 6, 15, 22, 1), (2027, 6, 15, 2, -3), (2027, 6, 15, 2, -2), (2028, 12, 31, 20, 9)):
        w = calendar.timegm((y, mo, dd_, hh, 0, 0))
        m = fresh(wd, wall=w, tz_=off * 3600, setting=b'0\n')
        v = m.call(PSYMS['dm_today'], count=100000)
        local = datetime.datetime.fromtimestamp(w + off * 3600, datetime.timezone.utc).date()
        expect(v == local.toordinal() - epoch and v == day_of(w, off * 3600), f'dm_today for {y}-{mo:02d}-{dd_:02d} {hh}:00 UTC at UTC{off:+d} is the local day {local} (days since 1970 {v})')


def cap_tests(ctx):
    """A library at the cap."""
    expect = ctx.expect
    wd = world(); day = wd.day
    # ---- a library at the cap (DM_LIB_MAX songs, half of them played, 100 recent, 300 favourites): the model's picks and the cost of every tick
    nb, rb = O['DM_LIB_MAX'], random.Random(5)
    bigl = [dict(path=f'/mnt/mmc/B/{i // 12}/{i}.flac', artist=f'Band {i // 60}', album=f'Disc {i // 12}', title=f'Track number {i}', name=f'{i}.flac') for i in range(nb)]
    plays_b = {i: rb.choice([1, 2, 3, 8, 30, 300]) for i in range(nb) if rb.random() < 0.5}
    rec_b = rb.sample(sorted(plays_b), 100)
    fav_b = set(rb.sample(range(nb), 300))
    m = fresh(wd, songs_=bigl, plays_=plays_b, rec__=rec_b, fav_=fav_b, count=PERF)
    costs_b = run_job(m)
    mdl_b = model(bigl, plays_b, rec_b, fav_b)
    picks_b = X.select(mdl_b, X.seed_for(day, 0))
    expect(mix_paths(m) == [mdl_b[i]['path'] for i in picks_b] and len(picks_b) == 25, f'{nb} songs: the same 25 picks as the model')
    if PERF: expect(max(costs_b) < 3_000_000 and len(costs_b) < 160, f'{nb} songs: {len(costs_b)} ticks, {sum(costs_b)} instructions in all, the most expensive tick {max(costs_b)} (3 million at most)')
    wr_b = written(m, m.tick_log)
    expect({MIX, MIX_TMP, ART, ART_TMP} <= wr_b and all((p == CARD_DIR or p.startswith(CARD_DIR + '/')) and not p.lower().endswith(('.m3u', '.m3u8')) and '_explaylist_data' not in p for p in wr_b),
           f'{nb} songs: every file the job writes or renames is under /mnt/mmc/.m1plus (or is its directory) and is no .m3u / .m3u8 ({sorted(wr_b)})')
    if PERF: print(f'  (daily mix, {nb} songs: {len(costs_b)} ticks, {sum(costs_b)} instructions in all, at most {max(costs_b)} in one tick)')


def failure_tests(ctx):
    """Failures leave yesterday's mix whole."""
    expect = ctx.expect
    wd = world(); songs, plays, rec_, fav, day, mdl, picks, seed, aseed = wd
    # ---- failures: yesterday's mix stays whole
    def stays(m, what, mix=None):
        expect(m.fs.get(MIX) == mix and m.up() == (mix is not None), f'{what}: nothing changed (the mix file, the card)')
    ymix, small = old_mix(day), small_library()
    m = fresh(wd, songs_=small[:-1], plays_={}, rec__=(), fav_=(), mixfile=ymix); run_job(m); stays(m, f'a library of {X.MIN_LIB - 1} songs (under MIX_MIN_LIB)', ymix)
    expect(m.call(PSYMS['dailymix_can_regen'], count=100000) == 0, '... and Regenerate is off (Settings dims the row)')
    m.call(PSYMS['dailymix_regen'], count=100000); m.clock += 5000; m.fire(EVT_FG)
    expect('timer_add' not in m.names(), '... so a tap on it asks for no job')
    m = fresh(wd, songs_=[], plays_={}, rec__=(), fav_=(), mixfile=ymix); run_job(m); stays(m, 'an empty library', ymix)
    expect(m.call(PSYMS['dailymix_can_regen'], count=100000) == 0, '... Regenerate is off')
    m = fresh(wd, mixfile=ymix); m.calloc_fail = True; run_job(m); stays(m, 'no memory', ymix)
    expect(not m.busy(), 'no job started: mix_busy stays false')
    expect(m.call(PSYMS['dailymix_can_regen'], count=100000) == 1, '... Regenerate stays on (the library was not too small)')
    m.clock += 5000; m.fire(EVT_FG)
    expect('timer_add' not in m.names(), 'a day that failed is not tried again on the next visit (until tomorrow or a restart)')
    m.call(PSYMS['dailymix_regen'], count=100000); m.fire(EVT_FG)
    expect('timer_add' in m.names(), '... but Regenerate asks again')
    m = fresh(wd, mixfile=ymix); m.fail.add(('write', MIX_TMP)); put_tones(m, songs, picks, mdl); m.clock = START_MS + 1000
    for _ in range(40): m.call(PSYMS['dm_tick'], a0=0, count=60000000)
    expect(m.busy(), 'a job that will fail reports mix_busy')
    m.ticks(limit=600)
    expect(not m.busy(), 'mix_busy clears after the job failed')
    m = fresh(wd, mixfile=ymix); m.clock = START_MS + 1000
    for _ in range(5): m.call(PSYMS['dm_tick'], a0=0, count=60000000)
    expect(m.up() and m.busy(), 'the job started with yesterday\'s mix shown: mix_busy is reported')
    m.fire(EVT_DESTROY)
    expect('timer_add' not in m.names(), 'the window goes away with a job running: its timer is removed')
    m = fresh(wd); m.clock = START_MS + 1000
    for _ in range(5): m.call(PSYMS['dm_tick'], a0=0, count=60000000)
    expect(not m.up() and not m.busy(), 'the first mix (no mix file yet): mix stays hidden until the mix exists')
    m = fresh(wd, setting=b'0\n')
    expect(m.call(PSYMS['dailymix_can_regen'], count=100000) == 0, 'the Daily Mix switch off: Regenerate is off')
    m = fresh(wd, mixfile=ymix, start=False); [m.present.discard(s['path']) for s in songs]; m.start_dm(); run_job(m); stays(m, 'the card is not there (no song file exists)', ymix)
    m = fresh(wd, mixfile=ymix); m.fail.add(('write', MIX_TMP)); put_tones(m, songs, picks, mdl); run_job(m)
    expect(m.fs.get(MIX) == ymix and m.up(), 'the mix file cannot be written: yesterday\'s stays, the file is as it was')


def card_tests(ctx):
    """The mix lives on the card: not mounted, a swap, a job interrupted."""
    expect = ctx.expect
    wd = world(); songs, plays, rec_, fav, day, mdl, picks, seed, aseed = wd
    ymix = old_mix(day)
    # ---- the mix lives on the card (CARD_DIR): not mounted, the directory missing, a card swap
    m = fresh(wd, mixfile=ymix, start=False); m.card_mounted = False; m.start_dm()
    expect(not m.up(), 'the card is not mounted: a mix file under the mount point is not read, the section stays hidden')
    run_job(m)
    expect(not written(m, [m.calls]) and not [c for c in m.calls if c[0] in ('loadLocalClassList', 'open') and (c[0] == 'loadLocalClassList' or c[1].startswith(CARD_DIR))],
           f'... no job starts, nothing is written or opened under the card ({[c for c in m.calls if c[0] in ("open", "mkdir", "rename")]})')
    m = fresh(wd, start=False); m.card_mounted = False; m.start_dm(); put_tones(m, songs, picks, mdl); run_job(m)
    expect(not m.up() and MIX not in m.fs and not written(m, [m.calls]) and CARD_DIR not in m.dirs, 'no card and no mix: nothing is made, nothing written, no directory, no crash')
    m.card_mounted = True; m.fire(EVT_FG)
    expect(not [c for c in m.calls if c[0] == 'loadLocalClassList'], 'a card back in does nothing until the menu is opened again')
    today_mix = X.dump_mix(day, 5, 6, 0, [(1, 2, 3), (4, 5, 6)], ['Old'], [mdl[i]['path'] for i in picks][:10])
    m = fresh(wd, mixfile=today_mix); run_job(m)
    expect(m.up() and not [c for c in m.calls if c[0] == 'loadLocalClassList'] and MIX not in written(m, [m.calls]), 'the card has today\'s mix: it is shown, no job runs and the mix file is not written (only its art is drawn again, as before)')
    m = fresh(wd); put_tones(m, songs, picks, mdl); run_job(m)    # the same day, another card: no mix file there
    expect(not written(m, [m.tick_log[0]]) and X.parse_mix(m.fs[MIX])[0] == day and m.up() and mix_paths(m) == [mdl[i]['path'] for i in picks],
           'a card swap, same day: the new card has no mix file, so a new mix is made after DM_START_MS and written to it')
    # another query between the library's read and the picks' copy (the show list is no longer the one read): the library is read a second time, and the mix is the same
    made = []
    for k in range(1, 9):
        m = fresh(wd, mixfile=ymix); m.clock = START_MS + 1000
        for _ in range(200):
            m.call(PSYMS['dm_tick'], a0=0, count=60000000)
            if ('loadLocalClassList', CLS_LIB) in m.calls: break
        for _ in range(k): m.call(PSYMS['dm_tick'], a0=0, count=60000000)
        m.setword(pod.DATA['PDEQ_SHOWLIST'][0], m.new_deque([]))
        m.tick_log = []; m.ticks()
        again = sum(1 for log in m.tick_log for c in log if c == ('loadLocalClassList', CLS_LIB))
        if m.fs.get(MIX) != ymix: made.append((k, again, m.fs.get(MIX)))
    ref = fresh(wd, mixfile=ymix); run_job(ref)
    expect(made and all(again == 1 and mix == ref.fs.get(MIX) for _, again, mix in made),
           f'a show list replaced after the library was read: the job reads the library again for the picks and writes the same mix ({[(k, a) for k, a, _ in made]})')
    # the library changes under the job (another list was loaded, or it grew)
    big = [dict(path=f'/mnt/mmc/B/{i // 12}/{i}.flac', artist=f'Band {i // 60}', album=f'Disc {i // 12}', title=f'T{i}', name=f'{i}.flac') for i in range(1700)]
    m = fresh(wd, songs_=big, plays_={}, rec__=(), fav_=(), mixfile=ymix); m.clock = START_MS + 1000
    for _ in range(200):   # up to the tick that opens the library (1,700 songs: two slices of DM_SLICE), one slice more, then another list replaces it
        m.call(PSYMS['dm_tick'], a0=0, count=60000000)
        if ('loadLocalClassList', CLS_LIB) in m.calls: break
    m.call(PSYMS['dm_tick'], a0=0, count=60000000)
    m.setword(pod.DATA['PDEQ_SHOWLIST'][0], m.new_deque([m.record()]))
    m.ticks()
    expect(m.fs.get(MIX) == ymix and 'timer_add' not in m.names(),
           'another list loaded under the job (between two slices of the library): it ends, nothing is written')
    # the menu goes to the background in the middle of the job: nothing was written (the files are written at the end), it starts again from the top when the menu is back
    m = fresh(wd, mixfile=ymix); put_tones(m, songs, picks, mdl); m.clock = START_MS + 1000
    for _ in range(40): m.call(PSYMS['dm_tick'], a0=0, count=60000000)
    expect('timer_add' in m.names() and m.fs.get(MIX) == ymix, 'the job is in the middle of the songs')
    expect(m.busy(), 'mix_busy is true while the job runs')
    m.fire(EVT_BG)
    expect(m.fs.get(MIX) == ymix and not written(m, [m.calls]), 'the menu goes away in the middle: nothing was written, the files are as they were')
    expect(not m.busy(), 'mix_busy clears after the menu goes to the background')
    m.fire(EVT_FG); m.clock += 100
    m.ticks(limit=600)
    expect(X.parse_mix(m.fs[MIX])[0] == day and mix_paths(m) == [mdl[i]['path'] for i in picks], 'and back in front the job starts again from the top and finishes')
    expect(not m.busy(), 'mix_busy clears after the commit')


def interrupt_tests(ctx):
    """A manual job survives the menu going away; the destroy."""
    expect = ctx.expect
    wd = world(); songs, plays, rec_, fav, day, mdl, picks, seed, aseed = wd
    # A manual job must keep its request when Home is covered or destroyed before commit.
    # Unlike an automatic job, today's existing mix will not make dm_need retry it.
    today_mix = X.dump_mix(day, seed, aseed, 0, TONES, ['Old'], [mdl[i]['path'] for i in picks])
    for event in (EVT_BG, EVT_DESTROY):
        m = fresh(wd, mixfile=today_mix)
        m.clock = START_MS + 1000
        m.ticks(limit=600)  # finish loading the existing art before the request
        m.fire(EVT_BG)
        m.call(PSYMS['dailymix_regen'], count=100000)
        m.fire(EVT_FG)
        for _ in range(5): m.call(PSYMS['dm_tick'], count=60000000)
        expect(m.fs[MIX] == today_mix and 'timer_add' in m.names(), 'manual regeneration is in progress with today\'s old mix still on disk')
        m.fire(event)
        expect(m.fs[MIX] == today_mix and not written(m, [m.calls]), 'interrupting manual regeneration keeps the committed mix untouched')
        if event == EVT_DESTROY: m.start_dm(); m.clock += START_MS + 1000
        else: m.fire(EVT_FG)
        m.ticks(limit=600)
        parsed = X.parse_mix(m.fs[MIX])
        old = X.parse_mix(today_mix)
        expect(parsed and parsed[3] == old[3] + 1 and parsed[1] == X.seed_for(day, old[3] + 1),
               f'manual regeneration resumes after event {event}, using the next seed exactly once')
        m.fire(EVT_FG)
        expect('timer_add' not in m.names(), 'a completed manual regeneration does not leave another request pending')

    # ---- the menu and the card go away: window destroyed, timer removed, bitmap freed
    good, art_ok = mix_file(), art_file()
    m = fresh(wd, mixfile=good); m.fs[ART] = art_ok; m.clock = 1
    m.ticks()
    destroyed_before = m.destroyed
    m.fire(EVT_DESTROY)
    expect(m.destroyed == destroyed_before + 1, 'the destroy event frees the bitmap')
    m.fire(EVT_BG)


def draw_tests(ctx):
    """The Home model (dailymix_home): translated header, title, artist name candidates in 13 languages, dark & light art callback."""
    expect = ctx.expect
    tones, day0, art_ok = TONES, day_of(WALL), art_file()
    nm = ['Radiohead', 'Björk', 'Air', 'Portishead']
    mix_txt = X.dump_mix(day0, 0x1234abcd, 0x0badf00d, 0, tones, nm[:3], PATHS)
    bad = []
    mt = DM(); mt.fs[MIX] = mix_txt; mt.fs[ART] = art_ok
    for loc in D.LOCALES:
        for nms in (nm[:3], nm[:1], ['Rimsky-Korsakov Philharmonic Orchestra of Saint Petersburg', 'Beethoven', 'Bach'], ['坂本龍一', 'Björk']):
            mt.set_language(loc); mt.fs[MIX] = X.dump_mix(day0, 0x1234abcd, 0x0badf00d, 0, tones, nms, PATHS)
            mt.hide_all(); mt.start_dm()
            mix, busy, art_fn, head, title, got_names = mt.home_model()
            want_head, want_title = b8(D.tr(loc, 'Made for You')), b8(D.tr(loc, 'Daily Mix'))
            want_names = [b8(D.tr(loc, '%s and more') % D.join_names(loc, nms[:k])) for k in range(min(len(nms), O['DM_MAX_NAMES']), 0, -1)]
            if not mix or busy or not art_fn or head != want_head or title != want_title or got_names != want_names:
                bad.append((loc, nms[0][:10], head, title, got_names, want_names))
    expect(not bad, f'dailymix_home fills header, title and longest-first artist strings in 13 languages x 4 name lists ({bad[:1]})')
    mt.set_language(None); mt.fs[MIX] = mix_txt; mt.hide_all(); mt.start_dm()
    expect(mt.home_art() == 0, 'no art bitmap yet before dm_tick loads the art file')
    mt.ticks()
    art_ptr = mt.home_art()
    expect(art_ptr and art_ptr == mt.bitmaps[list(mt.bitmaps)[-1]][0], 'after dm_tick, mix_art() returns the loaded DM_W x DM_H bitmap pixels')
    # Light Mode: mix_art() renders and caches the pastel home bitmap (dm_light_home_bmp)
    ml = DM(); ml.fs['/mnt/data/m1plus/appearance-background'] = b'2\n'; ml.fs[MIX] = mix_txt; ml.fs[ART] = art_ok; ml.start_dm(); ml.ticks()
    light_ptr = ml.home_art()
    expect(light_ptr and light_ptr != ml.bitmaps[list(ml.bitmaps)[0]][0], 'Light Mode mix_art() returns a distinct pastel bitmap')
    expect(ml.home_art() == light_ptr, 'Light Mode pastel bitmap is cached for the same art seed')
    # Light Mode with all-grey legacy tones stays soft silver (never blown out to #FFFFFF)
    grey_mix = X.dump_mix(day0, 0x1234abcd, 0x0badf00d, 0, [(140, 138, 140), (168, 165, 162), (128, 128, 128)], nm[:3], PATHS)
    mg = DM(); mg.fs['/mnt/data/m1plus/appearance-background'] = b'2\n'; mg.fs[MIX] = grey_mix; mg.fs[ART] = art_ok; mg.start_dm(); mg.ticks()
    gptr = mg.home_art()
    gpx = struct.unpack(f'<{W * H}I', bytes(mg.u.mem_read(gptr, W * H * 4)))
    chans = [(p & 255, p >> 8 & 255, p >> 16 & 255) for p in gpx[::17]]
    expect(max(max(c) for c in chans) <= 235 and min(min(c) for c in chans) >= 160,
           f'Light Mode all-grey Daily Mix card stays soft silver instead of pure white (min={min(min(c) for c in chans)}, max={max(max(c) for c in chans)})')
    # Light Mode complementary tones (orange + blue) blend smoothly with no per-pixel normalisation halo/ridge
    comp_mix = X.dump_mix(day0, 0x1234abcd, 0x12345678, 0, [(220, 120, 70), (140, 130, 145), (60, 160, 230)], nm[:3], PATHS)
    mc = DM(); mc.fs['/mnt/data/m1plus/appearance-background'] = b'2\n'; mc.fs[MIX] = comp_mix; mc.fs[ART] = art_ok; mc.start_dm(); mc.ticks()
    cptr = mc.home_art()
    cpx = struct.unpack(f'<{W * H}I', bytes(mc.u.mem_read(cptr, W * H * 4)))
    row_y = H // 2
    # 4 px horizontal block averages of brightness along the middle row (cancels 4x4 Bayer dither):
    # pre-blended pastel blobs move smoothly with tiny adjacent deltas; per-pixel normalisation creates sharp halo steps.
    blks = [sum((p & 255) + (p >> 8 & 255) + (p >> 16 & 255) for p in cpx[row_y * W + x:row_y * W + x + 4]) / 12.0
            for x in range(0, W - 3, 4)]
    max_step = max(abs(b - a) for a, b in zip(blks, blks[1:]))
    expect(max_step <= 4.0 and max(blks) - min(blks) <= 25.0,
           f'Light Mode complementary Daily Mix blends smoothly without halo/trough spikes (max_step={max_step:.1f}, span={max(blks) - min(blks):.1f})')


def touch_tests(ctx):
    """Home taps (dailymix_home_tap): 0 opens the Daily Mix page, 1 plays the mix."""
    expect = ctx.expect
    tones, day, art_ok, nm = TONES, day_of(WALL, TZ), art_file(), ['Radiohead', 'Björk', 'Air']
    songs = library()[0]
    songs_t = songs[:30]
    order_t = [5, 3, 9, 0, 7, 11, 2, 8, 4, 10, 1, 6]          # the mix's songs: not the library's order
    mpaths_t = [songs_t[i]['path'] for i in order_t]
    mix1 = X.dump_mix(day, 0x1234abcd, 0x0badf00d, 0, tones, nm[:3], mpaths_t)
    def touch_world(mixfile=mix1, window=0):
        t = DM(); stock_world(t, songs_t, {}, (), ())
        t.fs[MIX] = mixfile; t.fs[ART] = art_ok; t.start_dm(); t.clock = 1; t.ticks()
        t.window = window                                  # (window_open fails here: the page's own widgets are not on this machine)
        return t
    nav_ = lambda calls: [c for c in calls if c[0] == 'navigator_to_with_context']
    t = touch_world()
    got = t.tap_home(0)
    expect(('window_open', 'm1plus_lvgl') in got and not nav_(got), f'dailymix_home_tap(0) opens the Daily Mix page, not the stock Songs page ({[c[:2] for c in got if c[0] in ("window_open", "navigator_to_with_context")]})')
    expect(not [c for c in got if c[0] == 'navigator_to_with_context' and c[1] == 'allmusic_page'], 'the Songs page (class 0xff13) and the stock playlists are not used any more')
    # play=1: the mix as the queue, in the mix's order
    qpaths = lambda t_: [t_.read_cstr(t_.word(r + O['REC_PATH'])) for r in t_.played[0]]
    t = touch_world()
    t.tap_home(1)
    expect(t.played and qpaths(t) == mpaths_t and t.played[1] == 0, f'dailymix_home_tap(1) plays the mix from its first song: the queue is its 12 songs in the mix\'s order, index 0 ({t.played and t.played[1]})')
    nav = [c for c in t.calls if c[0] == 'navigator_to_with_context']
    expect(nav and nav[-1][1] == 'playing_page' and ('loadSongList', songs_t[order_t[0]]['name'], 0, 0xf001) in t.calls and t.word(pod.DATA['G_CLASS_TYPE'][0]) == 0xf001
           and not [c for c in t.calls if c[0] == 'loadLocalClassList'], f'it starts as the Shuffle page does: loadSongList with the first song and the class 0xf001, then Now Playing, with no library read (loadLocalClassList / getAllMusic) ({nav})')
    dq_ = [c for c in t.calls if c[0] == 'toolsQueryDbTable']
    expect(len(dq_) == 1 and dq_[0][2] == "select * from songtable where fileurl in (" + ",".join("'" + p + "'" for p in mpaths_t) + ")" and dq_[0][4] == 0,
           f'the mix\'s rows come from one stock query of just its paths ({dq_})')
    t = touch_world(); t.present.discard(mpaths_t[0]); t.tap_home(1)
    expect(t.played and qpaths(t) == mpaths_t[1:] and t.played[1] == 0, 'the first song is not on the card: it is left out, the queue starts at the next')
    t = touch_world(); [t.present.discard(p) for p in mpaths_t]; t.tap_home(1)
    expect(t.played is None and [c for c in t.calls if c[0] == 'toast'] and not [c for c in t.calls if c[0] == 'navigator_to_with_context' and c[1] == 'playing_page'], 'no song of the mix is on the card: the usual message, nothing starts')
    gone = list(mpaths_t); gone[2] = "/mnt/mmc/Music/not-in-the-library's.flac"
    t = touch_world(mixfile=X.dump_mix(day, 0x1234abcd, 0x0badf00d, 0, tones, nm[:3], gone)); t.present.add(gone[2]); t.tap_home(1)
    expect(t.played and qpaths(t) == [p for p in gone if p != gone[2]], 'a song that is not in the library is left out')
    expect("'/mnt/mmc/Music/not-in-the-library''s.flac'" in [c for c in t.calls if c[0] == 'toolsQueryDbTable'][0][2], 'a quote in a path is doubled in the SQL')
    # switch off: taps do nothing
    t.fs[SET] = b'0\n'; t.fire(EVT_FG, win=t.root); t.played = None
    got0, got1 = t.tap_home(0), t.tap_home(1)
    expect(not got0 and not got1 and t.played is None, 'when hidden, dailymix_home_tap does nothing')


def menu_tests(ctx):
    """Switch toggling on foreground / dailymix_home_over, and menu_home section ordering."""
    expect = ctx.expect
    good, art_ok = mix_file(), art_file()
    mw = DM()
    mw.fs[MIX] = good; mw.fs[ART] = art_ok
    mw.start_dm()
    expect(mw.up(), 'Daily Mix is shown when mix exists and switch is on')
    mw.fs[SET] = b'0\n'; mw.fire(EVT_FG)
    expect(not mw.up(), 'the switch off (the menu in front again): dailymix_home reports mix hidden')
    mw.fs[SET] = b'1\n'; mw.fire(EVT_FG)
    expect(mw.up(), 'the switch on again: mix is back')
    # dailymix_home_over(1) pauses, dailymix_home_over(0) refreshes switch
    mw.fs[SET] = b'0\n'
    mw.call(PSYMS['dailymix_home_over'], a0=1, count=4000000)
    mw.call(PSYMS['dailymix_home_over'], a0=0, count=4000000)
    expect(not mw.up(), 'dailymix_home_over(0) reloads the switch state')
    # Settings > Home Screen > Sections: menu_home reads /mnt/data/m1plus/home-sections into sec_order and mix_first
    SEC = '/mnt/data/m1plus/home-sections'
    def sec_order(m):
        buf = m.alloc(600); m.u.mem_write(buf, bytes(600))
        m.call(PSYMS['menu_home'], a0=buf, count=4000000)
        return list(m.u.mem_read(buf + 488, 3)), m.word(buf + 420)
    cases = ((None, [0, 1, 2], 1), (b'l\n', [2, 0, 1], 1), (b'rld\n', [1, 2, 0], 0), (b'r\n', [1, 0, 2], 0), (b'ldr\n', [2, 0, 1], 1), (b'x\n', [0, 1, 2], 1))
    for content, want, mf in cases:
        if content is None: mw.fs.pop(SEC, None)
        else: mw.fs[SEC] = content
        got, got_mf = sec_order(mw)
        expect(got == want and got_mf == mf, f'order file {content!r}: menu_home sec_order {got} (want {want}), mix_first {got_mf}')


def fallback_tests(ctx):
    """Headless dailymix_start fallbacks."""
    expect = ctx.expect
    good, art_ok = mix_file(), art_file()
    def plain(**kw):
        m_ = DM(); m_.fs[MIX] = good; m_.fs[ART] = art_ok
        for k_, v_ in kw.items(): setattr(m_, k_, v_)
        return m_
    m_ = plain(); m_.call(PSYMS['dailymix_start'], a0=0, count=4000000)
    expect(not m_.up() and not m_.timers, 'null window: nothing started')
    for ev in (EVT_DESTROY, EVT_BG, EVT_FG):
        m_ = plain(); m_.widget_on_fail = frozenset({ev}); m_.start_dm()
        expect(not m_.up() and not m_.timers, f'a refused registration (event {ev:#x}): the card is never shown')
    m_ = plain(); m_.timer_fail = True; m_.start_dm()
    expect(not m_.up(), 'no timer: the card is never shown')


def preview_tests(ctx):
    """The previews run on the built tree."""
    expect = ctx.expect
    tones = TONES
    import preview_dailymix as P
    s = P.side(WORK)
    card_im = P.card_image(s, tones)
    expect(card_im.size == (D.DM_W, D.DM_H) and card_im.getpixel((0, 0))[:3] == (0, 0, 0) and card_im.getpixel((D.DM_W // 2, 2))[:3] != (0, 0, 0), 'the card image: 296 x 220, black corner pixels')
    sec_im = P.section_image(s, tones)
    expect(sec_im.size == (D.DM_W_VIEW, D.DM_SEC_H) and sec_im.getbbox() is not None, 'the section image')


SECTIONS = [geometry_tests, generator_tests, text_tests, asset_tests, setting_tests, file_tests, art_tests, job_tests, library_tests, variety_tests, clock_tests, cap_tests, failure_tests, card_tests, interrupt_tests, draw_tests, touch_tests, menu_tests, fallback_tests, preview_tests]
