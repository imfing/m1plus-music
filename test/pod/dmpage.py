"""What patch/dailymix.c keeps for the Daily Mix page (dp_*; the page itself is patch/lvmix.c, test/pod/lvmix.py): its songs, art, colours, lines, queue and the
playlist the Add disc saves, called straight on the Home menu's machine (test/pod/dailymix.py DM); the numbers and images against tools/pod_dailymix.py."""
import datetime, os, random, re, struct, time
from harness import *   # noqa: F401,F403  (test/patch.py initialises the harness before loading a module)
import mod_icons, pod_dailymix as D, pod_mix as X, pod_i18n, ah_ink
from awtk_text import Ttf, StbText

RAW = os.path.join('rootfs', 'release', 'assets', 'default', 'raw')
dm_t = sibling("dailymix")
written, stock_world, day_of, MIX = dm_t.written, dm_t.stock_world, dm_t.day_of, dm_t.MIX
ROWS_Y = O['DP_DESC_Y'] + O['DP_DESC_LINES'] * O['DP_DESC_PITCH'] + O['DP_DESC_BELOW']
SEED, REC = 0x0badf00d, O['REC_SIZE']


class PG(dm_t.DM):
    """The Home menu with the mix (DM); the page's calls are made straight on patch/dailymix.c dp_*, whose page is patch/lvmix.c."""
    def world(self, songs, n=12, order=None, day=None, made=-30, tones=None):
        """The library is `songs`; the mix is n of them (order: their indices). made: against the clock in seconds, None for an M1X2 file without one."""
        stock_world(self, songs, {}, (), set())
        order = list(range(n)) if order is None else list(order)
        self.songs = [songs[i] for i in order]            # the mix's songs in play order
        self.tones = list(tones) if tones is not None else [(70, 110, 190), (190, 90, 120), (60, 140, 150)]
        self.day = day if day is not None else day_of(self.wall, self.tz)
        self.mixfile = X.dump_mix(self.day, 0x1234abcd, SEED, 0, self.tones, ['Radiohead', 'Björk', 'Air'], [s['path'] for s in self.songs], None if made is None else self.wall + made)
        self.fs[MIX] = self.mixfile
        self.start_dm(); self.clock = 1
        return self

    def run(self, fn, *a, count=400000000):
        for i, v in enumerate(a[4:]): self.setword(STACK + 16 + 4 * i, v)
        r = self.call(PSYMS[fn], **{f'a{i}': v & 0xffffffff for i, v in enumerate(a[:4])}, count=count)
        return r - (1 << 32) if r >> 31 else r

    def load(self):
        """dp_songs: the page's rows, kept for the calls that take them."""
        at = self.alloc(4); self.setword(at, 0)
        self.n = self.run('dp_songs', at); self.at = self.word(at)
        return [self.read_cstr(self.word(self.at + i * REC + O['REC_PATH'])) for i in range(self.n)]

    def save(self, saved=0): return self.run('dp_save', self.at, self.n, self.day, saved)
    def exists(self): return self.run('dp_exists', self.day)

    def play(self, row=None, shuffle=0):
        want = self.at + row * REC if row is not None else 0
        self.played = None
        return self.run('dp_play', self.at, self.n, self.word(want + O['REC_PATH']) if want else 0, self.s32(want + O['REC_CUE_START']) if want else 0, shuffle, PSYMS['pod_open_player'])

    def qpaths(self): return [self.read_cstr(self.word(r + O['REC_PATH'])) for r in self.played[0]] if self.played else None

    def updated(self, day=None, made=0, size=96):
        out = self.alloc(size); self.run('dp_updated', out, size, self.day if day is None else day, made)
        return self.read_cstr(out)


def uniq_songs():
    """One song of each album of the library."""
    seen, uniq = set(), []
    for s_ in dm_t.library()[0]:
        if s_['album'] not in seen: seen.add(s_['album']); uniq.append(s_)
    return uniq


def paths(songs): return [s['path'] for s in songs]


def iso(d): return (datetime.date(1970, 1, 1) + datetime.timedelta(days=d)).isoformat()


def constants_tests(ctx):
    """Constants, the measured rhythm, the asset, the images."""
    expect = ctx.expect
    raw = os.path.join(WORK, RAW)
    names = [k for k in O if k.startswith('DP_') and hasattr(D, k)]
    expect(len(names) >= 35 and all(O[k] == getattr(D, k) for k in names), f'patch/offsets.inc DP_* equal tools/pod_dailymix.py ({[k for k in names if O[k] != getattr(D, k)]}; {len(names)} numbers)')
    expect(O['DP_ROWS_Y'] == D.DP_ROWS_Y == ROWS_Y == 371, 'the first song row starts at 371: the description is two lines high in every language')
    expect(O['DP_PILL_INK'] == D.DP_PILL_INK == 0x141414, 'the pill\'s text colour is #141414, the album\'s ink (r | g << 8 | b << 16)')
    f = ah_ink.font(WORK)
    lay = D.page_layout(f)
    expect((lay['title'][0], lay['sub'][0], lay['upd'][0], lay['btn_y'], lay['desc_y']) == (O['DP_TITLE_Y'], O['DP_SUB_Y'], O['DP_UPD_Y'], O['DP_BTN_Y'], O['DP_DESC_Y']),
           f'the vertical numbers are the measured rhythm on the shipped font ({lay})')
    caps = {px: ah_ink.cap(f, px) for px in (D.DP_TITLE_PX, D.DP_SUB_PX, D.DP_UPD_PX, D.DP_DESC_PX)}
    base = lambda key, px: ah_ink.baseline(f, px, lay[key][0], px)
    gaps = (lay['title'][0] + (24 - 24) // 2 + f.baseline(24) - caps[24] - D.DP_ART_H,
            lay['sub'][0] + f.baseline(17) - caps[17] - base('title', 24),
            lay['upd'][0] + f.baseline(14) - caps[14] - base('sub', 17),
            lay['btn_y'] + (D.DP_BTN_H - D.DP_PILL_H) // 2 - base('upd', 14),
            lay['desc_y'] + (D.DP_DESC_PITCH - D.DP_DESC_PX) // 2 + f.baseline(15) - caps[15] - (lay['btn_y'] + (D.DP_BTN_H - D.DP_PILL_H) // 2 + D.DP_PILL_H))
    expect(gaps == (16, 9, 9, 16, 16), f'ink gaps: art to title capitals 16, title baseline to subtitle capitals 9, subtitle to Updated 9, Updated baseline to the pill 16, pill to the description 16 ({gaps})')
    shuf_l, shuf_r = D.DP_SHUF_X + (D.DP_SHUF_W - D.DP_DISC) // 2, D.DP_SHUF_X + (D.DP_SHUF_W + D.DP_DISC) // 2      # the Shuffle disc as drawn
    add_l, add_r = D.DP_ADD_X + (D.DP_ADD_W - D.DP_DISC) // 2, D.DP_ADD_X + (D.DP_ADD_W + D.DP_DISC) // 2           # the Add disc as drawn
    pill_l, pill_r = D.DP_PLAY_X, D.DP_PLAY_X + D.DP_PLAY_W
    expect((shuf_l, shuf_r, pill_l, pill_r, add_l, add_r) == (34, 74, 86, 234, 246, 286) and pill_l - shuf_r == add_l - pill_r == D.DP_BTN_GAP == 12 and D.DP_ADD_W == D.DP_SHUF_W
           and shuf_l + add_r == 320 and D.DP_SHUF_X + D.DP_ADD_X + D.DP_ADD_W == 320 and D.DP_PLAY_X + pill_r == 320 and (shuf_l + add_r) // 2 == 160,
           'Shuffle disc | Play pill | Add disc are symmetric about x 160: drawn 34..74, 86..234, 246..286, equal gaps of 12 px')
    expect(D.DP_SHUF_X + D.DP_SHUF_W < D.DP_PLAY_X and D.DP_PLAY_X + D.DP_PLAY_W < D.DP_ADD_X and D.DP_ADD_X + D.DP_ADD_W <= 320 and D.DP_PLAY_W < 180, 'the touch rectangles do not overlap and the pill is shorter than the old 180')
    expect(all(O[k] == getattr(D, k) for k in ('DP_ADD_X', 'DP_ADD_W')), 'patch/offsets.inc has the Add disc\'s numbers')
    expect(D.DP_BACK_BTN >= 44 and D.DP_BACK_DISC <= D.DP_BACK_BTN and D.DP_BTN_H >= 44 and D.DP_SHUF_W >= 44 and D.DP_ADD_W >= 44 and D.DP_PLAY_W >= 44, 'every control is at least 44 px')
    xx = os.path.join(raw, 'images', 'xx')
    from PIL import Image
    ref = mod_icons.album_images(include_art=False)
    same = lambda n: Image.open(os.path.join(xx, n + '.png')).convert('RGBA').tobytes() == ref[n].convert('RGBA').tobytes() and open(os.path.join(xx, n + '.png'), 'rb').read() == open(os.path.join(mod_icons.PNG, n + '.png'), 'rb').read()
    expect(all(same(n) for n in mod_icons.DPAGE), f'the page\'s seven images are in the build and equal the generator ({[n for n in mod_icons.DPAGE if not same(n)]})')
    pill = Image.open(os.path.join(xx, 'dp_pill.png')).convert('RGBA')
    expect(pill.size == (148, 40) and pill.getpixel((74, 20)) == (255, 255, 255, 255) and pill.getpixel((0, 0))[3] == 0 and Image.open(os.path.join(xx, 'dp_back.png')).size == (40, 40)
           and Image.open(os.path.join(xx, 'ah_play.png')).size == (16, 16), 'the white pill is 148 x 40 and opaque white inside, the disc 40, the glyph 16')
    a_n, a_d, s_n, s_d = (Image.open(os.path.join(xx, n + '.png')).convert('RGBA') for n in ('dp_add', 'dp_add_down', 'ah_shuffle', 'ah_shuffle_down'))
    plus_ink = lambda im: Image.eval(im.convert('L'), lambda v: 255 if v > 200 else 0).getbbox()   # the white glyph on the grey disc (0x2A / 0x44)
    expect(a_n.size == s_n.size == a_d.size == s_d.size == (40, 40) and a_n.getpixel((2, 19)) == s_n.getpixel((2, 19)) and a_d.getpixel((2, 19)) == s_d.getpixel((2, 19))
           and a_n.getchannel('A').tobytes() == s_n.getchannel('A').tobytes() and a_n.getpixel((0, 0))[3] == 0 and a_n.getpixel((5, 19)) == (0x2A, 0x2A, 0x2A, 255) and a_d.getpixel((5, 19)) == (0x44, 0x44, 0x44, 255)
           and a_n.tobytes() != s_n.tobytes() and a_d.tobytes() != a_n.tobytes(), 'the Add disc is the Shuffle disc\'s size, shape and two greys (normal 0x2A, pressed 0x44) with another glyph')
    pb, sb = plus_ink(a_n), plus_ink(s_n)
    expect(pb and sb and pb[2] - pb[0] <= sb[2] - sb[0] + 1 and pb[3] - pb[1] <= sb[3] - sb[1] + 1 and abs((pb[0] + pb[2]) - 40) <= 1 and abs((pb[1] + pb[3]) - 40) <= 1 and pb[2] - pb[0] >= 17,
           f'the plus is centred on the disc and as large as the Shuffle glyph ({pb} against {sb})')
    expect(set(mod_icons.DPAGE) <= set(mod_icons.pod_names()), 'the images are added by the build (pod_names)')


def colour_tests(ctx):
    """The colours over many palettes."""
    expect = ctx.expect
    tones = [(70, 110, 190), (190, 90, 120), (60, 140, 150)]
    import preview_dailymix as P
    palettes = [t for _, t in P.PALETTES]
    palettes += [[(255, 255, 255)] * 2, [(0, 0, 0)] * 2, [(255, 255, 0), (0, 255, 255), (255, 0, 255)], [(0, 0, 255)] * 3, [(0, 255, 0)] * 2, [(255, 0, 0)] * 2, [(10, 10, 12)] * 2, [(250, 250, 210)] * 3]
    rnd = random.Random(99)
    palettes += [[tuple(rnd.randrange(256) for _ in range(3)) for _ in range(rnd.randrange(2, 5))] for _ in range(24)]
    worst = {'white': (99, None), 'grey': (99, None), 'accent': (99, None), 'press': (99, None)}
    vmin, lum_ok, snap_ok = 255, True, True
    for i, t in enumerate(palettes):
        f_ = D.field(t, 700 + i, D.DP_W, D.DP_ART_H)
        last = f_[-1]
        tint = D.tint_of(tuple(sum(px[c] for px in last) // D.DP_W for c in range(3)))
        grey, acc = D.page_colours(tint)
        press = tuple(round(c + (255 - c) * 0x33 / 255) for c in tint)
        for k, cr in (('white', D.contrast((255, 255, 255), tint)), ('grey', D.contrast(grey, tint)), ('accent', D.contrast(acc, tint)), ('press', D.contrast(grey, press))):
            if cr < worst[k][0]: worst[k] = (cr, t)
        vmin = min(vmin, max(tint)); lum_ok &= D.lum16(tint) <= D.DP_LUM_MAX; snap_ok &= tint == D.snap565(tint)
    expect(worst['white'][0] >= 4.5 and worst['grey'][0] >= 4.5 and worst['accent'][0] >= 4.5,
           f'over {len(palettes)} palettes (pale, grey, black, saturated, random) white text {worst["white"][0]:.2f}:1, the artist / description grey {worst["grey"][0]:.2f}:1 and the Updated accent {worst["accent"][0]:.2f}:1 on the tint all reach 4.5:1')
    expect(worst['press'][0] >= 3.0, f'the grey on a pressed row (20 % white over the tint) stays {worst["press"][0]:.2f}:1 (a transient: 3:1 floor)')
    expect(lum_ok and snap_ok and vmin >= D.DP_V_MIN, f'every tint is on the 565 grid, no brighter than the cap and never near black (darkest channel max {vmin})')
    expect(D.tint_of((0, 0, 0)) == D.snap565((48, 48, 48)) and D.tint_of((255, 255, 255)) != (255, 255, 255) and D.pale((0, 0, 0), 184) == (183, 183, 183), 'black lifts to a dark grey, white is darkened to the cap, the grey is the tint lightened by 184/256')
    print(f'  (tint contrast over {len(palettes)} palettes: white {worst["white"][0]:.2f}, grey {worst["grey"][0]:.2f}, accent {worst["accent"][0]:.2f}, grey on a pressed row {worst["press"][0]:.2f})')
    a, tint_a = D.page_art(tones, 7)
    b, _ = D.page_art(tones, 7); c, _ = D.page_art(tones, 8)
    expect(a == b and a != c and len(a) == D.DP_ART_H and all(len(r) == D.DP_W for r in a), 'the page art is a pure function of (tones, seed), 320 x 180')
    expect(all(px == tint_a for px in a[-1]) and all(row == a[-1] for row in a[-D.DP_HOLD:]) and D.fade_alpha(D.DP_ART_H - D.DP_HOLD - 1) == 256 and D.fade_alpha(D.DP_ART_H - D.DP_HOLD - 2) < 256 and D.fade_alpha(D.DP_ART_H - D.DP_FADE - 1) == 0 and D.fade_alpha(D.DP_ART_H - D.DP_FADE + 8) > 0,
           'the last rows are the tint\'s own word (no dither), the fade runs over the last 60 rows')
    dist = lambda row: sum(abs(px[i] - tint_a[i]) for px in row for i in range(3)) / (3 * D.DP_W)
    ds = [sum(dist(a[y + k]) for k in range(4)) / 4 for y in range(D.DP_ART_H - D.DP_FADE - 4, D.DP_ART_H - 3, 4)]
    expect(all(x >= y - 1.0 for x, y in zip(ds, ds[1:])) and dist(a[D.DP_ART_H - D.DP_FADE - 1]) - dist(a[D.DP_ART_H - D.DP_FADE]) < 3 and ds[-1] < 4, f'the fade approaches the tint smoothly, no seam at its start or its end ({[round(x, 1) for x in ds]})')
    bad_fade = []
    for i, t in enumerate(palettes[:6] + palettes[6:14:2] + palettes[-4:]):
        rows_, tint_ = D.page_art(t, 700 + i)
        ok = all(px == tint_ for px in rows_[-1])
        for ch in range(3):      # per channel the row mean moves from the art's side towards the tint and never crosses it by more than one level (a 565 step is 8 / 4)
            means = [sum(px[ch] for px in r) / D.DP_W for r in rows_[D.DP_ART_H - D.DP_FADE:]]
            head = sum(means[:8]) / 8
            sgn = 1 if head > tint_[ch] + 2 else -1 if head < tint_[ch] - 2 else 0
            if max(tint_) <= D.DP_V_MIN + 8: sgn = 0      # a near-black art lifted to the floor tint: its own falloff may cross a channel by a level or two
            blocks = [sum(abs(v - tint_[ch]) for v in means[k:k + 4]) / 4 for k in range(len(means) // 2, len(means), 4)]   # (the first half is still the art's own falloff)
            good = all((v - tint_[ch]) * sgn >= -1.0 for v in means) and all(b <= a + 1.5 for a, b in zip(blocks, blocks[1:]))
            ok &= good
        if not ok: bad_fade.append(t)
    expect(not bad_fade, f'over 14 palettes the luminance of the fade rows moves monotonically from the art towards the tint, per channel within one level, and the last row is the tint ({bad_fade[:1]})')
    expect(all(px[0] == ((px[0] >> 3) << 3 | px[0] >> 5) and px[1] == ((px[1] >> 2) << 2 | px[1] >> 6) and px[2] == ((px[2] >> 3) << 3 | px[2] >> 5) for r in a[::9] for px in r[::7]),
           'every art pixel is an RGB565 value expanded to 8 bits (the panel\'s own grid)')


def art_tests(ctx):
    """The page's art and colours in C against the model."""
    expect = ctx.expect
    t = PG().world(uniq_songs())
    a = t.alloc(24); t.u.mem_write(a, bytes(24)); t.run('dp_art', a)
    model, tint = D.page_art(t.tones, SEED)
    word = lambda c: c[0] | c[1] << 8 | c[2] << 16
    grey, accent = D.page_colours(tint)
    data, w, h = t.bitmaps[t.word(a)]
    got = struct.unpack(f'<{w * h}I', bytes(t.u.mem_read(data, 4 * w * h)))
    want = [0xff000000 | word(px) for r in model for px in r]
    expect((w, h) == (D.DP_W, D.DP_ART_H) and list(got) == want, f'the art is the model\'s, pixel for pixel ({w} x {h}, {sum(x != y for x, y in zip(got, want))} differ)')
    expect([t.word(a + 4 * i) for i in (1, 2, 3)] == [word(tint), word(grey), word(accent)], 'the tint, the grey and the accent are the model\'s')
    t.bitmap_ok = False; t.run('dp_art', a)
    expect(not t.word(a) and t.word(a + 4) == word(tint), 'no memory for the bitmap: no art, the tint all the same')
    # Light Mode: pre-lifted pastel blobs keep bar->art seamless, complementary transitions smooth, and text legible
    tl = PG().world(uniq_songs(), tones=[(220, 120, 70), (140, 130, 145), (60, 160, 230)])
    tl.fs['/mnt/data/m1plus/appearance-background'] = b'2\n'
    al = tl.alloc(24); tl.u.mem_write(al, bytes(24)); tl.run('dp_art', al)
    bar_ptr = tl.run('dp_art_bar', tl.word(al))
    ldata, lw, lh = tl.bitmaps[tl.word(al)]
    lpx = struct.unpack(f'<{lw * lh}I', bytes(tl.u.mem_read(ldata, 4 * lw * lh)))
    bpx = struct.unpack(f'<{lw * 30}I', bytes(tl.u.mem_read(bar_ptr, 4 * lw * 30)))
    rgb = lambda v: (v & 255, v >> 8 & 255, v >> 16 & 255)
    seam = max(abs(a_ - b_) for p0, p1 in zip(bpx[29 * lw:], lpx[:lw]) for a_, b_ in zip(rgb(p0), rgb(p1)))
    ltint, lgrey = rgb(tl.word(al + 4)), rgb(tl.word(al + 8))
    expect(seam <= 12 and D.contrast((0, 0, 0), ltint) >= 9.0 and D.contrast(lgrey, ltint) >= 4.5,
           f'Light Mode dp_art + dp_art_bar are seamless at y=0 and legible on tint (seam={seam}, blk={D.contrast((0, 0, 0), ltint):.1f}, gry={D.contrast(lgrey, ltint):.1f})')


def songs_tests(ctx):
    """The mix's songs: those in the library and on the card, in the mix's order."""
    expect = ctx.expect
    uniq = uniq_songs(); order = [7, 2, 9, 0, 5, 11, 3, 8, 1, 10, 4, 6]
    t = PG().world(uniq, order=order)
    expect(t.load() == paths(t.songs) and len(t.class_lists[0xf001]) > 12, 'the mix\'s order, though the library is larger and ordered differently')
    t.calls.clear(); t.run('dp_rows_free', t.at, t.n)
    expect(len([c for c in t.calls if c[0] == 'free']) >= t.n * 4 + 1, 'the rows\' strings are freed with them')
    t.present.discard(t.songs[1]['path'])
    t.class_lists[0xf001] = [r for r in t.class_lists[0xf001] if t.read_cstr(t.word(r + O['REC_PATH'])) != t.songs[3]['path']]
    expect(t.load() == [p for i, p in enumerate(paths(t.songs)) if i not in (1, 3)], 'a file that is gone and a song that left the library are skipped')
    t.present -= set(paths(t.songs)); expect(t.load() == [], 'the card is out: none')
    t = PG().world(uniq); t.calloc_fail = True; expect(t.load() == [] and not t.at, 'no memory: none')


def play_tests(ctx):
    """A row, Play and Shuffle: the queue, the song and the mode."""
    expect = ctx.expect
    uniq = uniq_songs()
    def fresh(songs=uniq, **kw): t = PG().world(songs, **kw); t.load(); return t
    toast = lambda t: [c for c in t.calls if c[0] == 'toast']
    t = fresh(); mix = paths(t.songs); shown = t.word(pod.DATA['PDEQ_SHOWLIST'][0]); r = t.play(2)
    expect(not r and t.qpaths() == mix and t.played[1] == 2 and not [c for c in t.calls if c[0] == 'mclSetPlayMode'], f'a row plays the mix from it, the mode kept ({t.played and t.played[1]})')
    expect(('loadSongList', t.songs[2]['name'], 0, 0xf001) in t.calls and t.word(pod.DATA['G_CLASS_TYPE'][0]) == 0xf001 and not [c for c in t.calls if c[0] == 'loadLocalClassList']
           and len([c for c in t.calls if c[0] == 'toolsQueryDbTable']) == 1, 'by loadSongList over one query of the mix\'s rows, without a library read')
    expect(t.word(pod.DATA['PDEQ_SHOWLIST'][0]) == shown and t.deques[t.word(pod.DATA['PDEQ_TOOLS_TMP'][0])] == [] and not written(t, [t.calls]), 'the shown list is put back, the query\'s deque cleared, nothing written')
    t = fresh([dict(s, name='01.flac') for s in uniq]); t.play(5)
    expect(t.played and t.played[1] == 5, 'songs that share a file name: the row itself')
    img = list(uniq); img[2] = dict(img[1], title='Second track', cue=600); starts = []
    for row in (1, 2):
        t = fresh(img); own = t.s32(t.at + row * REC + O['REC_CUE_START']); t.play(row); q = t.played
        starts.append((own, t.s32(q[0][q[1]] + O['REC_CUE_START']) if q else None))
    expect(all(a == b for a, b in starts) and {a for a, _ in starts} == {0, 600}, f'two tracks of one image: each row starts its own ({starts})')
    for before, after in ((0, 0), (1, 0), (2, 0), (3, 3)):
        t = fresh(); t.mode = before; t.play()
        expect(t.qpaths() == mix and t.played[1] == 0 and t.mode == after, f'Play: in order from the first song, mode {before} -> {after}')
    t = fresh(); t.seed = 12345; t.play(shuffle=1)
    expect(t.qpaths() == mix and 0 <= t.played[1] < 12 and t.fs.get('/mnt/data/m1plus/playback-shuffle') == b'1\n' and t.mode == O['MODE_ORDER'], f'Shuffle: the flag on over List play, from a random song ({t.played and t.played[1]})')
    t = fresh(); t.present.discard(mix[0]); t.play()
    expect(t.qpaths() == mix[1:] and t.played[1] == 0, 'the first song is gone: Play starts at the next')
    t = fresh(); t.present.discard(mix[4]); t.play(2)
    expect(t.qpaths() == mix[:4] + mix[5:] and t.played[1] == 2, 'another song is gone: left out')
    t = fresh(); t.class_lists[0xf001] = list(reversed(t.class_lists[0xf001])); t.play(2)
    expect(t.qpaths() == mix and t.played[1] == 2, 'the library in another order: the same queue')
    for why, spoil, row in (('the tapped song is gone', lambda t: t.present.discard(mix[2]), 2), ('no song is on the card', lambda t: t.present.difference_update(mix), None), ('the library has none', lambda t: t.class_lists.update({0xf001: []}), None)):
        t = fresh(); spoil(t); r = t.play(row)
        expect(r == -1 and not t.played and toast(t), f'{why}: the message, nothing plays')


def add_tests(ctx):
    """The Add disc: the mix saved once as a new stock playlist (dp_save, dp_exists)."""
    expect = ctx.expect
    uniq = uniq_songs()
    G, CI, NT = pod.DATA['G_CLASS_TYPE'][0], pod.DATA['CLASSINFO'][0], pod.DATA['NAV_TITLE'][0]

    def saver(**kw):
        t = PG().world(uniq, **kw); t.load()
        t.setword(G, 0xf001); t.setword(CI, 0xff13); t.setword(CI + 4, 9); t.u.mem_write(NT, b'My Title\0')
        t.clobber = True
        return t

    def globals_back(t): return (t.word(G), t.word(CI), t.word(CI + 4), t.read_cstr(NT)) == (0xf001, 0xff13, 9, 'My Title')
    def toasts(t): return [t.read_cstr(c[1]) if isinstance(c[1], int) else c[1] for c in t.calls if c[0] == 'toast']

    t = saver(); base = f'Daily Mix {iso(t.day)}'; mix = paths(t.songs)
    lib = [(r, t.s32(r + O['REC_ID']), t.s32(r + O['REC_DISC'])) for r in t.class_lists[0xf001]]
    expect(t.save() == 1 and t.pl_created == [(base, 5)] and [c[1] for c in t.calls if c[0] == 'loadLocalClassList'] == [O['CLASS_PLAYLISTS']],
           f'ONE stock playlist "<Daily Mix> <the mix\'s day>", the playlist list the only stock query ({t.pl_created})')
    expect([tuple(r[:3]) for r in t.pl_rows] == [(101 + i, 5, p) for i, p in enumerate(mix)], f'the 12 songs in the mix\'s order, ids from max(100, max id) + 1 up ({t.pl_rows[:2]})')
    expect(toasts(t) == ['msg_addplaylistsuccess'] and globals_back(t), f'the stock message; the browsing class, classinfo and the title put back ({toasts(t)})')
    expect(t.calls.index(('checkPlayListExist', mix[0], 5)) < t.calls.index(('addPlayList',) + t.pl_rows[0]), 'each song is checked before it is added')
    expect(lib == [(r, t.s32(r + O['REC_ID']), t.s32(r + O['REC_DISC'])) for r, _, _ in lib], 'the stock library records are not written to')
    meta = '/mnt/data/m1plus/playlists-meta'
    expect(t.fs[MIX] == t.mixfile and {p.removesuffix('.tmp') for p in written(t, [t.calls])} <= {meta}
           and re.fullmatch(rb'M1PLMETA 1\n5 ([1-9][0-9]*) \1 0 ' + base.encode() + rb'\n', t.fs.get(meta, b'')), 'the only file written is the playlists\' times, with its Date Added')
    expect(t.save(1) == 0 and t.pl_created == [(base, 5)] and toasts(t) == ['msg_playlistexist'] and not [c for c in t.calls if c[0] in ('createPlayListItem', 'loadLocalClassList', 'addPlayList')],
           'saved already: the stock "Playlist Already Exists", nothing read')
    for d in (1, 59, 60, 11016, 11017, 19782, 19783, 20000):
        t = saver(day=d); t.save(); expect(t.pl_created == [(f'Daily Mix {iso(d)}', 5)], f'the name carries the mix\'s own day ({d}: {t.pl_created})')
    bad = []
    for loc in D.LOCALES:
        t = saver(); t.set_language(loc); t.save(); want = t.tr('Daily Mix') + ' ' + iso(t.day)
        if t.pl_created != [(want, 5)] or len(want) >= 96: bad.append((loc, t.pl_created, want))
    expect(not bad, f'in 13 languages "<translated Daily Mix> <date>" ({bad[:1]})')
    for names, want in (([], 0), (['Road Trip', base], 1), ([base + ' (2)'], 0), (['Daily Mix 1970-01-02'], 0), ([base.lower()], 0), (['Daily Mix'], 0)):
        t = saver(); t.playlists = [t.record(album='', artist='', title=nm, rid=7 + k) for k, nm in enumerate(names)]
        expect(t.exists() == want and globals_back(t), f'the lookup among {names}: {want}')
    t = saver(); t.pl_names = {base}
    expect(t.save() == 1 and not t.pl_rows and toasts(t) == ['msg_playlistexist'] and globals_back(t), 'the name is taken (-2): it exists, nothing added')
    t = saver(); t.create_ret = -1
    expect(t.save() == 0 and not t.pl_rows and toasts(t) == ['msg_playlistfull'] and globals_back(t), 'the table is full (-1): the stock message, still a plus')
    t = saver(); [t.present.discard(mix[i]) for i in (1, 4)]; t.save()
    expect([r[2] for r in t.pl_rows] == [p for i, p in enumerate(mix) if i not in (1, 4)] and [r[0] for r in t.pl_rows] == list(range(101, 111)), 'songs whose file is gone are left out, the ids consecutive')
    t = saver(); t.present -= set(mix)
    expect(t.save() == 0 and not [c for c in t.calls if c[0] in ('createPlayListItem', 'loadLocalClassList', 'addPlayList')] and toasts(t) == ['Storage unavailable'], 'no file is on the card: the message, no empty playlist')
    t = saver(); t.pl_rows = [(250, 9, '/mnt/mmc/other.flac', 'o'), (160, 5, mix[0], 'x')]; t.save()
    expect([r[2] for r in t.pl_rows[2:]] == mix[1:] and [r[0] for r in t.pl_rows[2:]] == list(range(251, 262)), 'a song already in it is not added twice; the ids follow the table\'s largest')


def updated_tests(ctx):
    """The Updated line: the made time against the clock, an M1X2 file's day, 13 languages."""
    expect = ctx.expect
    t = PG().world(uniq_songs()); now = t.wall
    for ago, want in ((0, 'just now'), (59, 'just now'), (60, '1m ago'), (3599, '59m ago'), (3600, '1h ago'), (5 * 3600 + 7, '5h ago'), (86399, '23h ago'), (86400, '1d ago'), (6 * 86400 + 3600, '6d ago'), (-30, 'just now')):
        got = t.updated(made=now - ago); expect(got == 'Updated ' + want, f'made {ago} s ago: {got!r}')
    got = t.updated(made=now + 3600); expect(got.startswith('Updated ') and ' ago' not in got and 'now' not in got, f'made after the clock: its date ({got})')
    then = time.gmtime(now - 40 * 86400 + t.tz)
    want = 'Updated ' + time.strftime('%b %-d' + (', %Y' if then.tm_year != time.gmtime(now + t.tz).tm_year else ''), then)
    expect(t.updated(made=now - 40 * 86400) == want, f'a week or more: the date ({want})')
    today = now // 86400
    for delta, want in ((0, 'today'), (1, 'yesterday'), (2, iso(today - 2)), (40, iso(today - 40)), (400, iso(today - 400)), (-3, 'today')):
        got = t.updated(today - delta); expect(got == 'Updated ' + want, f'an M1X2 mix of {delta} days ago: {got!r}')
    for d in (1, 59, 60, 11016, 11017, 19782, 19783, 20000): expect(t.updated(d) == f'Updated {iso(d)}', f'day {d} is {iso(d)}')
    expect(all(D.civil(d) == (lambda dt: (dt.year, dt.month, dt.day))(datetime.date(1970, 1, 1) + datetime.timedelta(days=d)) for d in range(0, 40000, 7)), 'the model\'s civil date equals the calendar')
    t.set_language('zh_CN'); got = utf8(t.updated(made=now - 3 * 3600)); expect(got == '3小时前更新', f'in Chinese the age leads ({got})')
    font = Ttf(os.path.join(WORK, RAW, 'fonts', 'default.ttf')); width = lambda s, px: StbText(font, px).layout(s)[1]; over = []
    for loc in D.LOCALES:
        tr = lambda k: pod_i18n.TEXT[k][loc]
        for key, px in (('Daily Mix', 24), ('Made for You', 17), ('Updated today', 14), ('Updated yesterday', 14), ('Updated just now', 14), ('Updated %s', 14)):
            for fill in ('2026-10-26', tr('%dm ago').replace('%d', '59'), tr('%dd ago').replace('%d', '6'), tr('Sep %d').replace('%d', '30') + ', 2025') if '%s' in key else ('',):
                if width(tr(key).replace('%s', fill), px) > 288: over.append((loc, key, fill))
        if width(tr('Play'), 18) > D.DP_PLAY_W - 2 * (D.DP_PILL_GLYPH + D.DP_PILL_GAP): over.append((loc, 'Play'))
        if D.wrap(lambda s: width(s, 15), tr('Songs you love and some to rediscover, made fresh every day.'), 288, 2) is None: over.append((loc, 'about'))
    expect(not over, f'every line fits its box in all 13 languages ({over})')


SECTIONS = [constants_tests, colour_tests, art_tests, songs_tests, play_tests, add_tests, updated_tests]
