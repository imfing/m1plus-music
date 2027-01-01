"""Manual shots, chapters 2 and 3 (Home, Control Center, lock screen, Now Playing, lyrics, details, lookup, Volume, queue): tools/preview/preview_manual.py.
Real frames of the build (manual_frames.py); the lock screen is stock's page, drawn by preview_lockscreen.py."""
import os
import manual_frames as F, manual_sample as M
from manual_frames import live

SHELF = ('The Dark Side of the Moon', 'Rumours', 'Kind of Blue', 'OK Computer', 'Blue', 'Random Access Memories')     # Recently Played


def home(h, pins=(), recent=SHELF, mix=None, bar=True, before=None):
    """Home at rest: those albums pinned and played last, the manual's track playing."""
    import pod_pins_home as HP, pod_recent as RP
    HM = h.sibling('lvhome'); m = F.machine(HM.LVH, pins=0, mix=False, recent=0, bar=False, start=False); F.library(m)
    art = {a[0]: a[1] for a in F.LIB}; path = lambda a: m.read_cstr(m.word(m.by[a][0] + h.O['REC_PATH']))
    if pins: m.fs[HM.L.PINS] = HP.dump([('a', RP.identity(a), (h.album_key(art[a], a), 0, 0, 0), a, path(a)) for a in pins])
    if recent: m.fs['/mnt/mmc/.m1plus/recently-played'] = RP.dump([(RP.identity(a), h.album_key(art[a], a), 1, a, art[a], path(a)) for a in recent])
    if mix: mix(m)
    if before: before(m)
    if bar: F.now(m); F.answers(m, lvu_roll_step=0)   # (a long title at its start)
    m.start()
    if mix: m.call(h.PSYMS['dm_tick'], count=HM.BIG)   # (its art file)
    m.call(h.PSYMS['homecover_home_stop'], count=HM.BIG)
    return F.rest(m)


@live
def home_shelf(h):
    """Home as one long page: the menu rows, the Recently Played shelf, the mini player over the end."""
    return F.stitch(home(h, recent=('Happier Than Ever', 'Evolve')), foot=72)


home_shelf.tall = True


@live
def home_pins(h): return home(h, pins=('channel ORANGE', 'Life in Cartoon Motion', 'IGOR', 'The Velvet Underground & Nico', 'Nevermind'))


def pulled(h, m, page=0):
    """Control Center pulled down over the page in front of m."""
    C = h.sibling('lvcc'); L = C.L; C.under_cc(m); del m.fs[C.PD_FILE]; base = m._hook   # (the default tiles)

    def hook(u, address, size, user):
        if m.handlers.get(address) != 'getFormatString': return base(u, address, size, user)
        a = u.reg_read(L.UC_MIPS_REG_A0); key = m.read_cstr(a)
        m.u.mem_write(u.reg_read(L.UC_MIPS_REG_A1), F.strings().get(key, key).encode() + b'\0')
        u.reg_write(L.UC_MIPS_REG_V0, 0); u.reg_write(L.UC_MIPS_REG_PC, u.reg_read(L.UC_MIPS_REG_RA))
    m._hook = hook
    m.u.mem_write(C.WIFI_FLAG, b'\1'); m.u.mem_write(C.BT_FLAG, b'\1'); m.setword(C.G_VOLUME, 50)
    C.cc_over(m); F.rest(m)
    if page: m.swipe(260, 40, 8, y=160); F.rest(m)
    return m


@live
def control_center(h): return pulled(h, home(h))
@live
def cc_music(h): return pulled(h, home(h), 1)


@live
def cc_page2_podcast(h):
    m = home(h); path = '/mnt/mmc/Podcasts/Hardcore History/2.mp3'
    m.play([m.record(title='The Fall of the Western Empire, Part 2', artist='Hardcore History', album='Hardcore History', path=path)], 0); m.pt = (1421, 5749, 1)
    m.u.mem_write(h.pod.DATA['COVER_PARSED'][0], path.encode() + b'\0'); m.images['file://' + m.COVER] = F.raw(M.media_cover('podcast', 'hardcore'), m.art)
    m.tick(80); return pulled(h, F.rest(m), 1)


@live
def cc_page2_radio(h):
    import manual_shots_system as S
    return pulled(h, S.station(h, 'FIP'), 1)


def _lock(c, mini):
    import awtk_ui, mod_lockscreen, preview_icons as PI
    import preview_lockscreen as L
    L.TITLE, L.ARTIST = M.NOW.title, M.NOW.artist
    L.synthetic_cover = lambda w, h: PI.sample_cover(M.NOW.rgb, w).resize((w, h))
    p = L.Painter(c.raw, 'stock')
    root = awtk_ui.parse(open(os.path.join(c.raw, 'ui/screensaver_page.bin'), 'rb').read())
    if mini: mod_lockscreen.apply_mini(root)
    return p.render(root, 86, False, False, mini)


def lock_large(c): return _lock(c, False)
def lock_mini(c): return _lock(c, True)


def player(h, lines=(), **kw):
    """Now Playing from its album's page, the manual's track playing."""
    L = h.sibling('lvgl'); m = F.machine(L.LVN, bare=True, **kw); F.library(m, [M.NOW_ALBUM, M.ALBUMS[5], *(F.album_of(n) for n in dict.fromkeys(n for n, _t in M.NEXT) if n not in (M.NOW.album, M.ALBUMS[5][0]))]); m.lines = list(lines); m.info = dict(br=1021000, rate=44100, fmt='FLAC', bits=16)
    m.install_libcstl(); m.open(); m.settle(); m.tick(60); m.tap_at(80, 200); F.rest(m); m.tap_at(120, L.NP_ROW); m.settle()
    F.now(m); m.tick(80); return F.rest(m)


@live
def now_playing(h): return player(h)


@live
def lyrics(h):
    m = player(h, [(M.NOW.pos - 11 + 5 * i, t) for i, t in enumerate(M.LYRICS)]); m.swipe(250, 90, 6, y=200); return F.rest(m)


@live
def np_details(h):
    m = player(h, [(M.NOW.pos - 11 + 5 * i, t) for i, t in enumerate(M.LYRICS)])
    for _ in range(2): m.swipe(250, 90, 6, y=200); F.rest(m)
    return m


@live
def queue(h):
    m = player(h); m.tap_at(288, 420); return F.rest(m)


@live
def queue_history(h):
    """Up Next pulled down: History above the playing track."""
    Q = h.sibling('queuepage'); m = player(h)
    heard = [(a, a[5][k][0]) for a, k in ((F.album_of(n), k) for n, k in (('Dookie', 3), ('Lover', 1), ('Hotel California', 0), ('Thriller', 3)))]
    for a, _t in heard: F.picture(m, h.art_file(h.album_key(a[1], a[0])), F.cover(a[0]), h.O['ART_SIZE'])
    m.fs[Q.HFILE] = Q.hist_file([(h.album_key(a[1], a[0]), 0, t, a[1], a[0], f'/mnt/mmc/Music/{a[1]}/{a[0]}/{t}.flac') for a, t in heard])
    m.tap_at(288, 420); F.rest(m); F.drag(m, 200, 440); return F.rest(m)


@live
def cover_lookup(h):
    A = h.sibling('lvonlineart'); m = F.machine(A.LVOA)
    names = ('Off the Wall', M.NOW.album, 'Bad', 'Dangerous', 'Loud', 'Hot Pink', 'Future Nostalgia')
    m.open_track(); m.settle()
    for _ in range(12):
        if m.thread:
            m.work()
            for i, n in enumerate(names):   # (the test site answers every cover with one picture, and the page decodes the file itself)
                if f'{A.OA.ART_DIR}/a{i}.jpg' in m.fs: m.fs[f'{A.OA.ART_DIR}/a{i}.jpg'] = F.jpeg(F.cover(n), 500)
        m.poll()
    return F.rest(m)


@live
def volume_page(h):
    return F.settings(h, 'm1plus_volume')


SHOTS = {'home-shelf': home_shelf, 'home-pins': home_pins, 'control-center': control_center, 'cc-music': cc_music,
         'cc-page2-podcast': cc_page2_podcast, 'cc-page2-radio': cc_page2_radio, 'lock-large': lock_large, 'lock-mini': lock_mini,
         'now-playing': now_playing, 'lyrics': lyrics, 'np-details': np_details, 'cover-lookup': cover_lookup,
         'volume-page': volume_page, 'queue': queue, 'queue-history': queue_history,
         'home-shelf-light': F.lit(home_shelf), 'home-pins-light': F.lit(home_pins), 'control-center-light': F.lit(control_center), 'now-playing-light': F.lit(now_playing),
         'queue-light': F.lit(queue)}
