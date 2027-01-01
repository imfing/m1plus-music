"""Podcasts drawn by LVGL (patch/lvpods.c over patch/lvgl/lvlist.c), the podcasts model and the AWTK page under it (docs/modules/lvgl.md)."""
import json, os, re, struct
from PIL import Image
from harness import *   # noqa: F401,F403
L, P = sibling('lvgl'), sibling('podcasts')
ROOT, T0, DAY, WIN, W, H, BIG = P.ROOT, P.T0, P.DAY, L.WIN, L.W, L.H, L.BIG
POD_WIN = 0x20001000
BG = '/mnt/data/m1plus/appearance-background'
OPEN, HOLD, PILL, PICK, HEAD, BACK, GLOBE, MORE, FIND, ITEM_PILL = 4, 5, 7, 8, 16, 17, 18, 19, 20, 58  # patch/lvpage.h LVL_*, patch/lvpods.c LPC_*
ROWS_MASK, NOTE, PILL0, ICON, NNAV, NOTES, KB, EP_COVER = 156, 88, 96, 160, 132, 168, 264, 308   # lvl_model's fields
GREY, WAVE = 8, 2


def card(m):
    """Alpha Show (two files on the card, a cover) and bravo (a subscription: three files and a remote episode, bravo 1 partly played)."""
    P.page_card(m)
    m.fs[f'{ROOT}/bravo/.show'] = b'M1PLUS-SHOW 1\ntitle=Bravo\nfeed=https://b.example/rss\nauthor=Bee\n'
    m.fs[f'{ROOT}/bravo/.episodes'] += f'g=g4\tp={T0 + 4 * DAY}\td=900\tl=5000000\tf=b4.mp3\tt=Bravo 4\tu=https://b.example/b4.mp3\n'.encode()
    m.fs[P.RING] = b'PCR1' + struct.pack('<IIIII', 1, P.pc_hash(f'{ROOT}/bravo/b1.mp3'), 100, 600, 0)


class LVPO(L.LVM):
    def word_at(self, off): return self.word(PSYMS['lpc'] + 4 + off)

    def text(self, p): return self.read_cstr(p).encode('latin-1').decode('utf-8') if p else None

    def items(self):
        """(title, grey line, glyph, flags) of every item of the model."""
        out, buf = [], self.alloc(44)
        for i in range(self.word_at(0)):
            self.u.mem_write(buf, bytes(44))
            self.call(self.word_at(72), a0=i, a1=buf, count=BIG)
            t, s, _, _, g, f = struct.unpack('<6I', self.u.mem_read(buf, 24))
            out.append((self.text(t), self.text(s) or '', self.text(g), f))
        return out

    def cards(self):
        """(title, date, desc, pill, flags) of every episode card."""
        out, buf = [], self.alloc(44)
        for i in range(self.word_at(0)):
            self.u.mem_write(buf, bytes(44))
            self.call(self.word_at(72), a0=i, a1=buf, count=BIG)
            t, s, _, _, _, f, _, _, d, p, _ = struct.unpack('<11I', self.u.mem_read(buf, 44))
            out.append((self.text(t), self.text(s) or '', self.text(d) or '', self.text(p) or '', f))
        return out

    def titles(self): return [r[0] for r in self.items()]
    def headings(self):
        out, buf = [], self.alloc(32)
        for s in range(self.word_at(20)):
            self.u.mem_write(buf, bytes(32))
            self.call(self.word_at(60), a0=s, a1=buf, count=BIG)
            out.append(self.text(buf))
        return out
    def row(self, title): return self.titles().index(title)
    def note(self): return self.text(self.word_at(NOTE))
    def pill(self): return self.text(self.word_at(PILL0))

    def title(self): return self.text(self.word_at(76))
    def notes(self): return self.text(self.word_at(NOTES))
    def has_kb(self): return self.word_at(KB) != 0
    def off(self): return self.call(PSYMS['lvl_off'], count=1000)
    def toasts(self, calls): return [c[1] for c in calls if c[0] == 'toast']

    def _hook(self, u, address, size, _):
        if self.handlers.get(address) in ('idle', 'yes'):   # ('yes': pod_confirm, whose scrim needs a real window)
            u.reg_write(UC_MIPS_REG_V0, int(self.handlers[address] == 'yes')); u.reg_write(UC_MIPS_REG_PC, u.reg_read(UC_MIPS_REG_RA)); return
        if self.handlers.get(address) != 'fake_dl': return super()._hook(u, address, size, _)
        a = [u.reg_read(r) for r in (UC_MIPS_REG_A1, UC_MIPS_REG_A2, UC_MIPS_REG_A3)]
        for p, v in zip(a, (0, 42 << 20, 100 << 20)): self.setword(p, v)
        u.reg_write(UC_MIPS_REG_V0, 2); u.reg_write(UC_MIPS_REG_PC, u.reg_read(UC_MIPS_REG_RA))

    def scroll(self):
        """A drag up, and where the list then stands."""
        self.point('down', 160, 400); self.tick()
        for y in (370, 340, 320): self.point('move', 160, y); self.tick()
        self.tick(20); self.point('up', 160, 320); self.settle()
        return self.off()

    def act(self, what, arg=0):
        """lpc_act, as the tick calls it; the calls."""
        self.calls = []
        self.call(PSYMS['lpc_act'], a0=what, a1=arg, count=BIG)
        seen = list(self.calls)
        if self.top_main == WIN: self.settle()
        return seen

    def sheet_pages(self):
        base = PSYMS['mnu']
        return self.word(base + 548)

    def sheet(self, page=None):
        """The open sheet's rows as (word, value). page=0/1 reads a specific page; None reads the active page."""
        base = PSYMS['mnu']
        pages = self.word(base + 548)
        pg = self.word(base + 552) if page is None else page
        if pages > 1 and pg == 1:
            off, n = 304, self.word(base + 544)
        else:
            off, n = 0, self.word(base + 240)
        rows = [struct.unpack('<IIIhBBB', self.u.mem_read(base + off + 20 * i, 17)) for i in range(n)]
        return [(self.text(r[0]), self.text(r[1])) for r in rows]

    def flip_sheet(self):
        """Tap the segmented bar at the top of a 2-page sheet to switch pages."""
        base = PSYMS['mnu']
        y = H - 8 - self.word(base + 268) + 9
        self.tap_at(160, y)
        self.settle()

    def pick(self, word):
        """A tap on the open sheet's row (flipping to page 2 first when needed), or the "..." card's."""
        base = PSYMS['mnu']
        words = [w for w, _ in self.sheet()]
        if word not in words and self.sheet_pages() > 1:
            self.flip_sheet()
            words = [w for w, _ in self.sheet()]
        pages = self.sheet_pages()
        top = H - 8 - self.word(base + 268) + (18 if pages > 1 else 14) + (56 if self.word(base + 292) else 0)
        y = L.card_y(self, words.index(word)) if self.word(base + 244) == 1 else top + 44 * words.index(word) + 22
        self.calls = []
        seen = self.tap_at(200, y)
        for _ in range(30): self.tick(); seen += self.calls
        return seen

    def visit_back(self):
        """The AWTK page's Back; then the LVGL page is in front again."""
        self.calls = []
        fn, ctx = self.bound[(self.widgets['btn_return'], O['EVT_CLICK'])]
        self.call(fn, a0=ctx, a1=0, count=BIG)
        return list(self.calls)

    def leave_visit(self):
        """What stock does for that navigator_back."""
        fn, ctx = self.bound[(POD_WIN, O['EVT_DESTROY'])]
        self.call(fn, a0=ctx, a1=0, count=BIG)
        self.top_main = WIN
        self.tick(3); self.settle()

    def destroy(self):
        fn, cx = self.bound[(WIN, O['EVT_DESTROY'])]
        self.call(fn, a0=cx, a1=0, count=BIG)


def machine(cards=card, open_it=True, fs=None, pin=None, cls=None):
    m = P.page_machine(cards, cls=cls)
    del m.handlers[PSYMS['lvpods_open']]
    m.__class__ = type('LVPods', (LVPO, type(m)), {})
    m.window, m.windows = POD_WIN, {'m1plus_lvgl': WIN, 'm1plus_podcasts': POD_WIN}
    m.widget('lv_view')
    for off, v in ((0, 0), (4, 0), (8, W), (0xc, H), (0x44, 0)): m.setword(m.widgets['lv_view'] + off, v)
    m.us, m.areas, m.asked, m.owned = 5000000, [], [], {}
    m.fm, m.font = 0x24400000, 0x24400100
    for n in ('ly_font', 'mclGetLyricSize'):
        if n in PSYMS: m.handlers[PSYMS[n]] = n
    xx = os.path.join(WORK, 'rootfs/release/assets/default/raw/images/xx')
    for f in os.listdir(xx):
        if f.startswith(('pod_', 'pc_ic', 'rm_', 'ah_', 'sg_', 'p_', 'nb_')) and f.endswith('.png') and f[:-4] not in m.images:
            with Image.open(os.path.join(xx, f)) as im: m.images[f[:-4]] = (*im.size, im.convert('RGBA').tobytes())
    m.screen(True)
    m.present.add('/etc/m1plus-cacert.pem')
    m.top_main = WIN
    m.fs.update(fs or {})
    if open_it:
        m.calls = []
        if pin: assert m.call(PSYMS['podcasts_open_show'], a0=pin, count=BIG) == 0
        else: assert m.call(PSYMS['podcasts_open'], count=BIG) == 0
        m.opening = list(m.calls)
        m.settle()
    return m


def show_hash(name): return P.pc_hash(name)
def windows(calls): return [c[1] for c in calls if c[0] == 'window_open']


def shows_tests(ctx):
    expect = ctx.expect
    m = machine()
    expect(windows(m.opening) == ['m1plus_lvgl'], f'Podcasts opens the LVGL window ({windows(m.opening)})')
    got = m.items()
    names = [r[0] for r in got]
    expect('Bravo 1' in names[0] and 'left' in got[0][1], f'Continue Listening first, with what is left ({got[0]})')
    expect({'bravo', 'Alpha Show'} <= {n.replace('Bravo', 'bravo') for n in names}, f'then the shows ({names})')
    captions = dict((r[0], r[1]) for r in got)
    expect(captions.get('Alpha Show', '').startswith('Local'), f'a local show says so ({captions})')
    expect(names[-4:] == ['Discover', 'Downloaded', 'Subscriptions', 'Saved'], f'and the Library rows ({names})')
    expect(captions['Discover'] == 'Apple Podcasts' and captions['Subscriptions'] == '1 show' and captions['Saved'] == 'No saved episodes', f'their grey lines ({captions})')
    expect('episode' in captions['Downloaded'], f'the totals scan ran ({captions["Downloaded"]})')
    expect(m.note() == 'Never refreshed', f'the refresh line ({m.note()})')
    expect(m.word_at(NNAV) == 4, 'Back, the globe, "..." and Now Playing')
    expect(any(m.px(x, y) & 0xffffff for x in range(0, W, 7) for y in range(130, 440, 7)), 'and it is drawn')
    # by touch: a show's cover, a horizontal Continue Listening shelf card, a held show
    top = 50 + 52 + 22
    grid = top + O['PP_HEAD_PITCH'] + O['PP_SHELF_PITCH_Y'] + O['PP_SEC_GAP'] + O['PP_HEAD_PITCH']
    m.tap_at(240, grid + 70); m.settle()
    expect(m.titles()[0] == 'ep2', f'a tap on a cover opens the show ({m.titles()})')
    m = machine()
    calls = m.tap_at(58, top + O['PP_HEAD_PITCH'] + 45)
    expect(m.call(PSYMS['lvp_on'], count=1000) == 1 and any(c[0] == 'start_player' for c in calls), 'a tap on the Continue Listening shelf card plays it in LVGL Now Playing')
    # Dismissing Now Playing morphs the cover directly to the 92 px shelf card (not 138 px GRID_COVER)
    m.settle()
    m.tap_at(160, 8)
    near_end = None
    for _ in range(80):
        m.tick()
        sh = m.call(PSYMS['lvn_shown'], count=1000)
        if 0 < sh <= 25:
            near_end = m.frame()
        if sh == 0:
            break
    m.settle()
    expect(near_end is not None and m.call(PSYMS['lvp_on'], count=1000) == 0, 'Now Playing dismisses smoothly back to Podcasts')
    # Shelf card 0 cover sits at (PP_SHELF_X, top + PP_HEAD_PITCH) with side PP_SHELF_ART (92).
    # At (PP_SHELF_X + 115, shelf_y + 115) — inside 138x138 GRID_COVER but outside 92x92 shelf — it must match resting bg, not cover.
    shelf_y = top + O['PP_HEAD_PITCH']
    rest_px = m.px(O['PP_SHELF_X'] + 115, shelf_y + 115)
    near_px = struct.unpack_from('<I', near_end, ((shelf_y + 115) * W + O['PP_SHELF_X'] + 115) * 4)[0] if near_end else 0
    expect(near_end is not None and max(abs(((near_px >> s) & 255) - ((rest_px >> s) & 255)) for s in (0, 8, 16)) <= 20,
           f'dismiss morph shrinks to 92 px shelf size without 138 px stall ({near_px:08x} vs {rest_px:08x})')
    expect(m.headings() == ['Continue Listening', 'Shows', ''], f'headings with Continue Listening ({m.headings()})')
    m = machine(fs={P.RING: b''})
    expect(m.headings() == ['Shows', ''], f'headings without Continue Listening ({m.headings()})')
    m = machine()
    m.point('down', 80, grid + 70); m.tick(50); m.point('up', 80, grid + 70); m.tick(30)
    expect('Play Latest' in [w for w, _ in m.sheet()], f'a held cover has the show sheet ({m.sheet()})')


def level_tests(ctx):
    expect = ctx.expect
    m = machine()
    m.swipe(160, 160, 1)
    m.point('down', 160, 400); m.tick()
    for y in (340, 300, 270): m.point('move', 160, y); m.tick()
    m.tick(20); m.point('up', 160, 270); m.settle()
    off = m.call(PSYMS['lvl_off'], count=1000)
    calls = m.act(OPEN, m.row('bravo' if 'bravo' in m.titles() else 'Bravo'))
    expect(off > 40 and not windows(calls), f'a show is the same window ({off})')
    got = m.cards()
    expect([r[0] for r in got] == ['Bravo 4', 'Bravo 3', 'Bravo 2', 'Bravo 1'] or got[0][0] == 'Bravo 4', f'its episodes, newest first ({got})')
    expect(got[0][1].endswith('15m') and got[0][3] == '5 MB' and got[1][3] == '1h', f'date, length and inline pills ({got[0]!r}, {got[1]!r})')
    expect(m.note() == 'Bee' and m.pill() == 'Latest Episode · 5 MB', f'the head ({m.note()!r}, {m.pill()!r})')
    expect(m.call(PSYMS['lvl_off'], count=1000) == 0, 'from the top')
    calls = m.act(BACK)
    expect(m.call(PSYMS['lvl_off'], count=1000) == off and ('navigator_back',) not in calls, f'Back: the shows, where they stood ({m.call(PSYMS["lvl_off"], count=1000)})')
    calls = m.act(BACK)
    expect(('navigator_back',) in calls, 'Back again leaves')
    m = machine()
    m.tap_at(30, 25); m.settle()
    expect(m.call(PSYMS['lvpods_up'], count=1000) == WIN, 'still bound to its window until that is destroyed')


def open_show(m, title='Bravo'):
    m.act(OPEN, m.row(title if title in m.titles() else title.lower()))


def show_pill_tests(ctx):
    """The show page's pill is solid when it downloads too, dark in Light Mode, its arrow in the words' ink."""
    expect = ctx.expect
    for light, fill, ink in ((0, 0xffffff, 0x141414), (1, 0x1e1c1c, 0xffffff)):   # (blue first)
        m = machine(fs={BG: b'2\n'} if light else None); open_show(m)
        y0 = 50 + O['PH_PILL_Y'] + m.word(PSYMS['lst'] + 40) + m.word(PSYMS['lst'] + 44)
        frame = m.frame()
        rows = [[p & 0xffffff for p in struct.unpack_from(f'<{W}I', frame, y * W * 4)] for y in range(y0, y0 + O['SG_PILL_H'])]
        xs = [x for x in range(W) if rows[4][x] == fill]
        glyph, words = ([r[x] for r in rows for x in range(a, b)] for a, b in ((xs[0], xs[0] + 32), (xs[0] + 32, xs[-1])))
        expect(m.text(m.word_at(ICON)) == 'pc_ic_down' and len(xs) > 100 and ink in glyph and ink in words,
               f'light {light}: a solid pill, its arrow and words in one ink ({len(xs)} px, {ink in glyph}, {ink in words})')


def act_tests(ctx):
    expect = ctx.expect
    m = machine(); open_show(m)
    m.wifi = -1
    calls = m.act(PILL)
    expect([c[1] for c in calls if c[0] == 'toast'] == ['No Wi-Fi'], f'the pill asks for the download of a remote episode ({[c for c in calls if c[0] == "toast"]})')
    # the episode's sheet
    m.act(HOLD, m.row('Bravo 2'))
    words = [w for w, _ in m.sheet()]
    expect(words == ['Play', 'Remove Download', 'Save Episode', 'Mark as Played'], f'an episode on the card ({words})')
    m.pick('Mark as Played')
    expect(m.items()[m.row('Bravo 2')][3] & GREY, 'marked: the row is grey')
    m.act(HOLD, m.row('Bravo 2'))
    expect('Mark as Unplayed' in [w for w, _ in m.sheet()], 'and the sheet says Unplayed')
    calls = m.pick('Save Episode')
    expect([c for c in calls if c[0] == 'addMyFav'], f'Save Episode is the star ({[c[0] for c in calls if "Fav" in c[0]]})')
    m.act(HOLD, m.row('Bravo 2'))
    m.handlers[PSYMS['pod_confirm']] = 'yes'
    m.pick('Remove Download')
    expect(f'{ROOT}/bravo/b2.mp3' not in m.fs and m.cards()[m.row('Bravo 2')][3] == 'Download', f'Remove Download ({m.cards()[m.row("Bravo 2")]!r})')
    # a card's inline pill plays a local episode directly
    calls = m.act(ITEM_PILL, m.row('Bravo 3'))
    expect(m.call(PSYMS['lvp_on'], count=1000) == 1 and any(c[0] == 'start_player' for c in calls), f'card pill plays ({[c[0] for c in calls][-6:]})')
    # a tap plays from the pill when the newest is on the card
    m = machine(); open_show(m, 'Alpha Show')
    expect(m.pill() == 'Latest Episode' and m.text(m.word_at(ICON)) == 'ah_play', f'on the card: the play pill ({m.pill()!r})')
    calls = m.act(PILL)
    expect(m.call(PSYMS['lvp_on'], count=1000) == 1 and any(c[0] == 'start_player' for c in calls), f'it plays ({[c[0] for c in calls][-8:]})')


def sheet_tests(ctx):
    expect = ctx.expect
    m = machine(); open_show(m)
    m.act(MORE)
    p0, p1 = dict(m.sheet(0)), dict(m.sheet(1))
    expect(m.sheet_pages() == 2 and list(p0) == ['Playback Speed', 'Episode Order', 'Filter', 'Refresh Feed']
           and list(p1) == ['Select Episodes', 'Mark All as Played', 'Pin Show', 'Unsubscribe'],
           f'the show\'s "..." splits into two pages ({m.sheet_pages()}, {list(p0)}, {list(p1)})')
    expect(p0['Playback Speed'] == '1×' and p0['Episode Order'] == 'Newest First' and p0['Filter'] == 'All', f'values ({p0})')
    m.pick('Playback Speed')
    expect(dict(m.sheet(0)).get('Playback Speed') == '1.25×', f'a tap cycles, the sheet stays ({m.sheet(0)})')
    m.pick('Episode Order')
    expect(m.titles()[0] == 'Bravo 1' and dict(m.sheet(0)).get('Episode Order') == 'Oldest First', f'turned round ({m.titles()})')
    m.pick('Mark All as Played')
    expect(all(r[3] & GREY for r in m.items() if r[0] != 'Refresh Feed' and not r[0].startswith('See')), f'all grey ({m.items()})')
    # a show tile's
    m = machine()
    m.act(HOLD, m.row('Alpha Show'))
    words = [w for w, _ in m.sheet()]
    expect(words == ['Play Latest', 'Mark All as Played', 'Pin Show'], f'a local show tile ({words})')
    m.pick('Pin Show')
    expect(any(b'Alpha Show' in v for k, v in m.fs.items() if 'pins' in k), 'pinned')
    m.act(MORE)
    expect([w for w, _ in m.sheet()] == ['Refresh All', 'Latest Episode', 'Title', 'Last Refreshed'], f'the Shows "..." ({m.sheet()})')
    # a Continue Listening item's
    m = machine()
    m.act(HOLD, 0)
    words = [w for w, _ in m.sheet()]
    expect(words == ['Play', 'Save Episode', 'Mark as Played', 'Go to Show', 'Remove Download'], f'the episode-file sheet ({words})')
    m.pick('Go to Show')
    expect(m.pill() is not None and m.titles()[0] == 'Bravo 4', f'Go to Show ({m.titles()})')


SORT_FILE = '/mnt/data/m1plus/podcasts-sort'


def sort_card(m):
    """Zed (refreshed last), Mid and Old (refreshed together), Bravo (never refreshed), Alpha Show (no feed)."""
    card(m)
    base = T0 + 400 * DAY   # (pc_when says "ago" with a clock past 2024)
    for name, pub, checked in (('Zed', 2, 9 * DAY), ('Mid', 3, 8 * DAY), ('Old', 1, 8 * DAY)):
        m.put(f'{ROOT}/{name}/.show', f'M1PLUS-SHOW 1\ntitle={name}\nfeed=https://{name}.example/rss\nchecked={base + checked}\n'.encode())
        m.put(f'{ROOT}/{name}/.episodes', f'M1PLUS-EPISODES 1\ng={name}\tp={base + pub * DAY}\tt=x\tu=https://{name}.example/x.mp3\n'.encode())
    m.wall = base + 9 * DAY + 7200


def sort_tests(ctx):
    expect = ctx.expect
    names = ['Mid', 'Zed', 'Old', 'Bravo', 'Alpha Show']
    shown = lambda m: [r[0] for r in m.items() if r[0] in names]
    lines = lambda m: {r[0]: r[1] for r in m.items() if r[0] in names}
    def pick(m, word): m.act(MORE); m.pick(word); m.settle()
    m = machine(cards=sort_card, fs={P.RING: b''})
    expect(shown(m) == names, f'Latest Episode by default ({shown(m)})')
    got = lines(m)
    expect(got['Mid'] == 'Updated 6d ago' and got['Zed'].endswith('Dec 20'), f'the date is the newest episode\'s, not the refresh\'s ({got})')
    expect(m.note() == 'Refreshed 2h ago', f'the line under the title is the last refresh ({m.note()})')
    expect(got['Alpha Show'].startswith('Local'), f'a show without a feed says Local ({got})')
    pn = sibling('pcnet').PN
    m.call(PSYMS['pn_set'], a0=show_hash('https://Mid.example/rss'), a1=pn['OK'], a2=3, count=10000)
    expect(lines(m)['Mid'] == '3 new · 6d ago', f'after a refresh with new episodes: how many, and the date ({lines(m)})')
    m.act(MORE)
    expect(dict(m.sheet()).get('Latest Episode') == 'Newest First' and not dict(m.sheet()).get('Title'), f'the direction under the ticked order ({m.sheet()})')
    m.pick('Latest Episode'); m.settle()
    expect(shown(m) == names[::-1] and m.fs[SORT_FILE] == b'a\n', f'again: oldest first, saved ({shown(m)}, {m.fs.get(SORT_FILE)})')
    pick(m, 'Title')
    expect(shown(m) == sorted(names) and m.fs[SORT_FILE] == b'1\n', f'Title A-Z ({shown(m)})')
    pick(m, 'Title')
    expect(shown(m) == sorted(names)[::-1] and m.fs[SORT_FILE] == b'b\n', f'Title Z-A ({shown(m)})')
    pick(m, 'Last Refreshed')
    got = lines(m)
    expect(shown(m) == ['Zed', 'Mid', 'Old', 'Bravo', 'Alpha Show'], f'Last Refreshed: one refresh\'s shows by their newest episode, those never refreshed last ({shown(m)})')
    expect(got['Zed'] == 'Refreshed 2h ago' and got['Bravo'] == 'Never refreshed', f'the date is the refresh\'s ({got})')
    pick(m, 'Last Refreshed')
    expect(shown(m) == ['Mid', 'Old', 'Zed', 'Bravo', 'Alpha Show'], f'turned round, those never refreshed still last ({shown(m)})')
    m.act(OPEN, m.row('Subscriptions')); m.settle()
    expect(m.titles() == ['Mid', 'Old', 'Zed', 'Bravo'], f'Subscriptions has the same order ({m.titles()})')
    m = machine(cards=sort_card, fs={P.RING: b'', SORT_FILE: b'x\n'})
    expect(shown(m) == names, f'an unknown value is the default ({shown(m)})')
    # shows without a feed: the "..." is there for the order alone
    def local(m): P.page_card(m); m.fs.pop(f'{ROOT}/bravo/.show', None)
    m = machine(cards=local, fs={P.RING: b''}); m.act(MORE)
    expect([w for w, _ in m.sheet()] == ['Latest Episode', 'Title'], f'no feed: no Refresh All and no Last Refreshed ({m.sheet()})')

    # A first refresh can save .episodes but fail to write .show, leaving checked=0.
    m = machine()
    m.call(PSYMS['pn_set'], a0=show_hash('https://b.example/rss'), a1=pn['STORAGE'], a2=0, count=10000)
    for by in ('Latest Episode', 'Title', 'Last Refreshed'):
        if by != 'Latest Episode': pick(m, by)
        expect(lines(m)['Bravo'] == 'Storage unavailable', f'{by}: first refresh error despite dated episodes ({lines(m)})')

    # A second Downloaded scan walks one folder per tick while the previous totals are visible.
    def many(m):
        card(m)
        for i in range(70): m.put(f'{ROOT}/Show{i}/ep.mp3', b'audio', T0 + i * 100)
        m.put(f'{ROOT}/bravo/b4.mp3.part', b'partial')
    m = machine(cards=many, fs={P.RING: b''})
    m.tick(100)
    downloaded = lambda: m.items()[m.row('Downloaded')][1]
    expect(downloaded() == '1 paused', f'one partial download in the first show ({downloaded()})')
    m.act(MORE)
    m.call(PSYMS['pn_files_changed'], count=10000)
    m.call(PSYMS['lpc_reload'], count=BIG)
    m.tick(2)
    m.pick('Latest Episode'); m.tick(100)
    expect(m.titles()[0] == 'Show0' and downloaded() == '1 paused', f'reversing during the rescan counts Bravo once ({downloaded()})')


def visit_tests(ctx):
    """Discover, Directory Search, In-Show Search, Import, and all three Select modes run inside LVGL."""
    expect = ctx.expect
    m = machine()
    m.handlers[PSYMS['pod_confirm']] = 'yes'
    # Discover stays in LVGL (no m1plus_podcasts window) and shows the chart country
    calls = m.act(OPEN, m.row('Discover'))
    expect('m1plus_podcasts' not in windows(calls) and m.title() == 'Discover', f'Discover in LVGL ({m.title()}, {windows(calls)})')
    expect(m.note() == 'Top 25 Shows in United States', f'Discover Shows displays chart country ({m.note()!r})')
    # Segment switch Shows <-> Episodes updates chart country label
    m.act(56, 1)   # LVL_SEG -> Episodes
    expect(m.title() == 'Discover' and m.note() == 'Top 25 Episodes in United States',
           f'Discover Episodes displays chart country ({m.note()!r})')
    # Changing Podcast Region updates Discover country display
    m.fs['/mnt/data/m1plus/podcast-region'] = b'JP\n'
    m.act(56, 0)   # LVL_SEG -> Shows
    expect(m.note() == 'Top 25 Shows in Japan', f'Discover reflects Podcast Region setting ({m.note()!r})')
    del m.fs['/mnt/data/m1plus/podcast-region']
    # Magnifier on Discover enters Directory Search with LVGL keyboard
    calls = m.act(FIND)
    expect('m1plus_podcasts' not in windows(calls) and m.title() in ('Apple Podcasts', 'Podcast Index') and m.call(PSYMS['lvkb_shown'], count=1000) == 1,
           f'Search from Discover ({m.title()})')
    m.act(BACK); expect(m.title() == 'Discover', 'Back from Search returns to Discover')
    m.act(BACK); expect(m.title() == 'Podcasts', 'Back from Discover returns to Shows')
    # Globe enters Directory Search directly from Shows
    calls = m.act(GLOBE)
    expect('m1plus_podcasts' not in windows(calls) and m.title() in ('Apple Podcasts', 'Podcast Index'), f'Globe opens Search ({m.title()})')
    m.act(BACK); expect(m.title() == 'Podcasts', 'Back from Globe Search returns to Shows')
    # In-Show Search (filters episodes live, opens episode, Back returns to search)
    open_show(m)
    calls = m.act(FIND)
    expect('m1plus_podcasts' not in windows(calls) and m.call(PSYMS['lvkb_shown'], count=1000) == 1, 'In-Show Search opens in LVGL')
    m.call(PSYMS['lvkb_set_text'], a0=m.cstr('Bravo 2'), count=BIG)
    m.act(160)   # LVK_CHANGE
    expect(m.titles() == ['Bravo 2', 'Search All Episodes'], f'In-Show Search filters episodes ({m.titles()})')
    m.act(OPEN, 0)
    expect(m.title() == 'Bravo 2', f'Tapping match opens episode ({m.title()})')
    m.act(BACK)
    expect(m.titles() == ['Bravo 2', 'Search All Episodes'], f'Back from episode returns to In-Show Search ({m.titles()})')
    m.act(BACK)
    expect(m.title() == 'Bravo', f'Back from In-Show Search returns to Show ({m.title()})')
    # Select Episodes on Show page (in LVGL)
    m.act(MORE); calls = m.pick('Select Episodes')
    expect('m1plus_podcasts' not in windows(calls) and m.call(PSYMS['lvl_selecting'], count=1000) == 1, 'Select Episodes in LVGL')
    m.act(11, m.row('Bravo 2'))   # LVL_MARK
    m.act(14, 0)                  # LVL_BAR -> Delete
    expect(m.call(PSYMS['lvl_selecting'], count=1000) == 0 and m.cards()[m.row('Bravo 2')][3] == 'Download',
           f'Select Episodes deletes file ({m.cards()})')
    # Downloaded Select (in LVGL)
    m.act(BACK); m.act(OPEN, m.row('Downloaded')); m.tick(40)
    m.act(MORE); calls = m.pick('Select')
    expect('m1plus_podcasts' not in windows(calls) and m.call(PSYMS['lvl_selecting'], count=1000) == 1, 'Downloaded Select in LVGL')
    m.act(BACK)
    expect(m.call(PSYMS['lvl_selecting'], count=1000) == 0 and m.title() == 'Downloaded', 'Back exits Downloaded Select')
    # Subscriptions Select (in LVGL)
    m.act(BACK); m.act(OPEN, m.row('Subscriptions'))
    m.act(MORE); calls = m.pick('Select Shows')
    expect('m1plus_podcasts' not in windows(calls) and m.call(PSYMS['lvl_selecting'], count=1000) == 1, 'Subscriptions Select in LVGL')
    m.act(BACK)
    expect(m.call(PSYMS['lvl_selecting'], count=1000) == 0 and m.title() == 'Subscriptions', 'Back exits Subscriptions Select')
    m.destroy()


def cell_tests(ctx):
    """An episode cell's lines follow each other whatever the title's length: a one-line title leaves its second line's room to the description."""
    def tops(title):
        """The tops of the text lines of a one-episode show's cell: from its date line to its pill."""
        def cards(m):
            card(m)
            m.fs[f'{ROOT}/bravo/.episodes'] = f'M1PLUS-EPISODES 1\ng=g4\tp={T0 + 4 * DAY}\tl=5000000\tf=b4.mp3\tt={title}\tu=https://b.example/b4.mp3\tx={"mmm " * 45}\n'.encode()
        m = machine(cards); open_show(m); m.scroll()
        data = m.frame(); m.destroy()
        inked = [any(data[(y * W + x) * 4 + 1] > 90 for x in range(O['PS_CELL_X'], 200)) for y in range(H)]
        starts = [y for y in range(1, H) if inked[y] and not inked[y - 1]]
        return starts[-6:]
    for title, what in (('Vanguard', 'one line of title, three of description'), ('Vanguard ' * 6, 'two lines of title, two of description')):
        y = tops(title)
        gaps = [q - p for p, q in zip(y, y[1:])]
        ctx.expect(len(y) == 6 and max(gaps[:4]) <= O['PS_TITLE_PITCH'] + 3, f'{what}, no blank line between ({y})')

    def short(mm):
        card(mm)
        mm.fs[f'{ROOT}/bravo/.show'] = b'M1PLUS-SHOW 1\ntitle=Bravo\nfeed=https://b.example/rss\n'
    m = machine(short); open_show(m)
    def wrap(title, width):
        one, two = m.alloc(96), m.alloc(96)
        m.setword(STACK + 16, 18); m.setword(STACK + 20, width)
        m.call(PSYMS['lvu_wrap2'], a0=one, a1=two, a2=96, a3=m.cstr(title), count=BIG)
        return m.text(one), m.text(two)
    def width(s): return m.call(PSYMS['lvu_text_w'], a0=m.cstr(s), a1=18, count=BIG)
    title = 'EP ' + '中' * 20
    lines = wrap(title, 288)
    ctx.expect(lines[0] != 'EP' and ''.join(lines) == title, f'mixed title fills both lines without truncation ({lines})')
    for title, room, want in [('中文《书》', '中文《', ('中文', '《书》')),
                              ('中文字，书', '中文字', ('中文', '字，书')),
                              ('one two', 'one tw', ('one', 'two'))]:
        lines = wrap(title, width(room))
        ctx.expect(lines == want, f'word and punctuation boundaries ({want}, {lines})')
    head = 50 + O['PH_TOP']
    left = min(x for y in range(head, head + O['PS_HEAD_H']) for x in range(120) if m.px(x, y) & 255 > 90)
    ctx.expect(left == O['PS_CELL_X'] + 1, f'Episodes aligns with the episode text (one pixel glyph bearing, {left})')
    y = head + O['PS_HEAD_H'] - m.scroll()
    bottom = y + O['PS_CELL_H'] - 3 * O['PS_CDESC_PITCH']
    ctx.expect(m.px(180, bottom - 1) != m.px(180, bottom), f'no description: divider moves up three lines ({bottom})')
    m.tick(45); m.tap_at(O['PS_DOTS_CX'], bottom - 27); m.settle()
    ctx.expect('Download · 5 MB' in dict(m.sheet()), f'the raised dots open the remote episode menu ({m.sheet()})')
    m.destroy()
    def one_line(mm):
        short(mm)
        path = f'{ROOT}/bravo/.episodes'
        mm.fs[path] = mm.fs[path].rstrip() + b'\tx=Short summary\n'
    m = machine(one_line); open_show(m)
    bottom = head + O['PS_HEAD_H'] - m.scroll() + O['PS_CELL_H'] - 2 * O['PS_CDESC_PITCH']
    ctx.expect(m.px(180, bottom - 1) != m.px(180, bottom), f'one summary line reserves only its own height ({bottom})')
    m.destroy()


def many(m):
    card(m)
    for i in range(O['PP_SHOWS_MAX']): m.put(f'{ROOT}/s{i:02}/x.mp3', b'', 1)


def lib_tests(ctx):
    expect = ctx.expect
    m = machine(cards=many)
    total = O['PP_SHOWS_MAX'] + 2
    off = m.scroll()
    calls = m.act(OPEN, m.row(f'See All ({total})'))
    expect(not windows(calls) and m.title() == 'Shows' and len(m.items()) == total and m.off() == 0, f'All Shows ({m.title()}, {len(m.items())})')
    expect(m.items()[m.row('Alpha Show')][1].startswith('Local'), f'with the captions ({m.items()[:3]})')
    m.act(HOLD, m.row('Alpha Show'))
    expect([w for w, _ in m.sheet()] == ['Play Latest', 'Mark All as Played', 'Pin Show'], f'a held row has the show sheet ({m.sheet()})')
    m = machine(cards=many)
    off = m.scroll()
    m.act(OPEN, m.row(f'See All ({total})'))
    inner = m.scroll()
    m.act(OPEN, m.row('Alpha Show')); expect(m.titles()[0] == 'ep2', f'a row opens the show ({m.titles()})')
    m.act(BACK); expect(m.title() == 'Shows' and m.off() == inner > 0, f'Back to the offset ({m.off()}, {inner})')
    m.act(BACK); expect(m.title() == 'Podcasts' and m.off() == off > 0, f'and the shows\' ({m.off()}, {off})')
    # Subscriptions
    m = machine()
    m.act(OPEN, m.row('Subscriptions'))
    expect(m.title() == 'Subscriptions' and [r[:2] for r in m.items()] == [('Bravo', 'Updated Nov 18, 2023')], f'Subscriptions ({m.items()})')
    m.act(MORE)
    expect([w for w, _ in m.sheet()] == ['Select Shows', 'Export OPML'], f'its "..." ({m.sheet()})')
    calls = m.pick('Export OPML')
    expect(m.toasts(calls) == ['Exported 1 show'], f'Export OPML ({m.toasts(calls)})')
    m.act(OPEN, 0); expect(m.title() == 'Bravo', 'a tap opens the show')
    m.act(BACK); expect(m.title() == 'Subscriptions', 'and Back returns')
    calls = m.act(BACK); calls += m.act(BACK)
    expect(('navigator_back',) in calls, 'out')


def dl_tests(ctx):
    expect = ctx.expect
    m = machine()
    off = m.scroll()
    m.act(OPEN, m.row('Downloaded'))
    got = m.items()
    expect(sorted(r[0] for r in got) == ['Bravo 1', 'Bravo 2', 'Bravo 3', 'ep1', 'ep2'], f'every file on the card ({got})')
    expect(dict((r[0], r[1]) for r in got)['ep1'].startswith('Alpha Show · '), f'show · date · size ({got})')
    expect(m.note().startswith('5 episodes'), f'the storage line ({m.note()!r})')
    m.act(HOLD, m.row('Bravo 2'))
    expect([w for w, _ in m.sheet()] == ['Play', 'Save Episode', 'Mark as Played', 'Go to Show', 'Remove Download'], f'a held row ({m.sheet()})')
    m.pick('Mark as Played')
    expect(m.items()[m.row('Bravo 2')][3] & GREY, 'played: grey')
    m.act(MORE)
    expect([w for w, _ in m.sheet()] == ['Select', 'Delete Played Episodes'], f'its "..." ({m.sheet()})')
    m.handlers[PSYMS['pod_confirm']] = 'yes'
    calls = m.pick('Delete Played Episodes')
    for _ in range(40): m.tick()
    expect(f'{ROOT}/bravo/b2.mp3' not in m.fs and 'Bravo 2' not in m.titles() and len(m.items()) == 4, f'Delete Played ({m.titles()}, {m.toasts(calls)})')
    # a row opens the episode, Back returns
    m.act(OPEN, m.row('ep1'))
    expect(m.title() == 'ep1' and m.pill() == 'Play', f'the episode page ({m.title()}, {m.pill()})')
    m.act(BACK); expect(m.title() == 'Downloaded' and len(m.items()) == 4, f'back ({m.title()})')
    m.act(BACK); expect(m.title() == 'Podcasts' and m.off() == off > 0, f'and to the shows where they stood ({m.off()}, {off})')
    # In Progress: a download asked for, waiting then running
    m = machine()
    open_show(m); m.act(PILL); m.act(BACK)
    m.act(OPEN, m.row('Downloaded'))
    expect(m.headings() == ['In Progress', ''] and m.items()[0][:2] == ('Bravo 4', 'Waiting'), f'In Progress ({m.headings()}, {m.items()[:2]})')
    m.handlers[PSYMS['pn_dl_state']] = 'fake_dl'
    m.act(MORE); m.act(HOLD, 0)
    expect(m.items()[0][1] == '42%', f'the progress on the row ({m.items()[0]})')
    del m.handlers[PSYMS['pn_dl_state']]
    m = machine()
    open_show(m); m.act(PILL); m.act(BACK); m.act(OPEN, m.row('Downloaded'))
    m.act(HOLD, 0)
    expect([w for w, _ in m.sheet()] == ['Pause', 'Cancel Download'], f'its sheet ({m.sheet()})')
    m.pick('Cancel Download')
    for _ in range(40): m.tick()
    expect('Bravo 4' not in m.titles(), f'cancelled ({m.titles()})')
    # Saved
    m = machine()
    m.act(OPEN, m.row('Saved'))
    expect(m.title() == 'Saved' and m.items() == [] and m.text(m.word_at(80)) == 'No saved episodes', f'no saved episodes ({m.items()})')


def all_tests(ctx):
    expect = ctx.expect
    m = machine(); open_show(m)
    m.act(MORE); m.pick('Filter')
    expect(dict(m.sheet()).get('Filter') == 'Unplayed' and m.titles()[-1] == 'See All', f'Filter cycles here, the sheet stays ({m.sheet()})')
    m.pick('Filter')
    expect([t for t in m.titles() if t != 'See All'] == ['Bravo 3', 'Bravo 2', 'Bravo 1'], f'Downloaded ({m.titles()})')
    # a show of copied files: See All past the rows shown
    def long(mm):
        card(mm)
        for i in range(O['PS_SHOW_MAX'] + 5): mm.put(f'{ROOT}/Alpha Show/t{i:02}.mp3', b'', T0 + i)
    m = machine(cards=long); open_show(m, 'Alpha Show')
    total = O['PS_SHOW_MAX'] + 7
    off = m.scroll()
    calls = m.act(OPEN, m.row(f'See All ({total})'))
    expect(not windows(calls) and len(m.items()) == total and m.title() == 'Alpha Show' and not m.pill(), f'All Episodes ({len(m.items())})')
    m.act(MORE)
    expect('Unsubscribe' not in dict(m.sheet(1)) and dict(m.sheet(0)).get('Filter') == 'All', f'its "..." ({m.sheet(0)}, {m.sheet(1)})')
    m = machine(cards=long); open_show(m, 'Alpha Show'); off = m.scroll()
    m.act(OPEN, m.row(f'See All ({total})'))
    inner = m.scroll()
    m.act(OPEN, 5); expect(m.title() and m.notes() == 'No description', f'an episode of it ({m.title()})')
    m.act(BACK); expect(len(m.items()) == total and m.off() == inner > 0, f'back to All Episodes ({m.off()}, {inner})')
    m.act(BACK); expect(m.off() == off > 0, f'and the show ({m.off()}, {off})')


def fetch_tests(ctx):
    expect = ctx.expect
    m = machine(); open_show(m)
    calls = m.act(OPEN, m.row('See All'))
    expect(not windows(calls) and m.titles()[-1].startswith('Loading'), f'a subscription without an archive fetches it ({m.titles()}, {m.toasts(calls)})')
    buf = m.alloc(64); m.u.mem_write(buf, bytes(64))
    m.call(PSYMS['lpc_ep_item'], a0=len(m.titles()) - 1, a1=buf, count=100000)
    expect(m.word(buf + 44) == 0xffffffff, f'See All loading row carries indeterminate spinner ring ({m.word(buf + 44):#x})')
    m.fs[f'{ROOT}/bravo/.archive'] = m.fs[f'{ROOT}/bravo/.episodes'] + f'g=old\tp={T0}\tt=Bravo 0\n'.encode()
    m.handlers[PSYMS['pn_arch_state']] = m.handlers[PSYMS['pn_job_busy']] = 'idle'   # (the job has ended)
    for _ in range(200): m.tick()
    m.settle()
    expect(m.title() == 'Bravo' and not m.pill() and m.titles()[-1] == 'Bravo 0', f'then All Episodes opens ({m.titles()})')
    m.act(BACK)
    expect(m.titles()[-1] == 'See All (5)', f'the show counts them ({m.titles()})')


def episode_tests(ctx):
    expect = ctx.expect
    def noted(mm):
        card(mm)
        mm.fs[f'{ROOT}/bravo/.notes'] = b'M1PLUS-NOTES 1\ng=g4\t' + b'A long note about the episode.\\n' * 25 + b'\n'
    m = machine(cards=noted); open_show(m)
    off = m.scroll()
    calls = m.act(OPEN, m.row('Bravo 4'))
    expect(not windows(calls) and m.title() == 'Bravo 4' and m.note() and '·' not in m.note(), f'the episode page: the date alone ({m.title()}, {m.note()!r})')
    expect(m.notes().startswith('A long note') and m.pill() == '15m · 5 MB', f'notes, and the pill with length and size ({m.pill()!r})')
    pill = [[m.px(x, y) & 0xffffff for x in range(30, 130)] for y in range(182, 214)]   # (under a one-line title)
    expect(pill[0][50] == 0xffffff and min(p for r in pill for p in r[:24]) == min(p for r in pill for p in r[24:]) == 0x141414, f'a solid white pill, its arrow as dark as its words ({pill[0][50]:#x}, {min(p for r in pill for p in r[:24]):#x})')
    buf, said = m.alloc(64), []
    for name, secs in (('pc_len_text', 3540), ('pc_len_text', 7200), ('pc_len_text', 13200), ('pc_left_text', 2700), ('pc_left_text', 3600), ('pc_left_text', 3900)):
        m.call(PSYMS[name], a0=buf, a1=64, a2=secs, count=100000); said.append(m.text(buf))
    expect(said == ['59m', '2h', '3h 40m', '45m left', '1h left', '1h 5m left'], f'times from an hour have hours ({said})')
    expect(m.titles() == [], f'notes-first detail head has no menu rows ({m.titles()})')
    expect(m.scroll() > 40, 'the notes scroll')
    title = '中' * 16 + '，下一行'
    def punctuation(mm):
        card(mm)
        path = f'{ROOT}/bravo/.episodes'
        mm.fs[path] = mm.fs[path].replace(b'Bravo 4', title.encode())
        mm.fs[f'{ROOT}/bravo/.notes'] = b'M1PLUS-NOTES 1\ng=g4\t' + ('文' * 15 + '《故事》').encode() + b'\n'
    lines = set()
    put = PSYMS['lvu_put_text']
    class Capture(P.PM):
        def _hook(self, u, address, size, data):
            if address == put: lines.add(self.text(u.reg_read(UC_MIPS_REG_A1)))
            return super()._hook(u, address, size, data)
    page = machine(cards=punctuation, cls=Capture); open_show(page)
    page.watch[put] = 'draw'
    page.act(OPEN, page.row(title))
    expect('中，下一行' in lines, f'episode title keeps the comma with its preceding character ({lines})')
    expect('《故事》' in lines, f'episode notes keep the opening quote with its text ({lines})')
    path = f'{ROOT}/bravo/.episodes'
    page.fs[path] = page.fs[path].replace(title.encode(), b'Revised title')
    page.fs[f'{ROOT}/bravo/.notes'] = b'M1PLUS-NOTES 1\ng=g4\t' + b'Updated notes. ' * 80 + b'\n'
    lines.clear()
    page.call(PSYMS['lpc_reload'], count=BIG); page.settle()
    expect('Revised title' in lines and page.scroll() > 40, 'a refreshed episode lays out its new title and longer notes')
    # Same 4096-byte paragraph apart from the last 16 bytes. Check the visible tail as well as the scroll range.
    def bottom(tail, low_memory=False):
        def long_note(mm):
            card(mm)
            mm.fs[f'{ROOT}/bravo/.notes'] = b'M1PLUS-NOTES 1\ng=g4\t' + ('中' * 1360 + tail).encode() + b'\n'
        page = machine(cards=long_note); open_show(page); page.act(OPEN, page.row('Bravo 4'))
        block = 128 * 12  # note_line array for this 86-line paragraph
        if low_memory: page.calloc_fail_size = block
        page.call(PSYMS['lvl_again'], a0=page.word(PSYMS['lst']), a1=9999, count=BIG)
        allocations = [c[2] for c in page.calls if c[:2] == ('calloc', block)]
        expect(allocations and bool(allocations[0]) != low_memory, 'exercise the line cache allocation')
        page.calloc_fail_size = 0
        page.settle()
        page.watch[PSYMS['lvu_break']] = 'wrap'
        page.watch[put] = 'draw'
        page.call(PSYMS['lvl_redraw'], count=BIG); page.tick()
        wraps = page.names().count('wrap')
        expect('draw' in page.names() and bool(wraps) == low_memory, f'only an uncached tail wraps on redraw ({wraps} breaks)')
        result = page.off(), page.frame()[-L.W * 4 * 60:]
        if not low_memory:
            page.destroy()
            expect(page.calls.count(('free', allocations[0])) == 1, 'the list frees its note lines on close')
        return result
    first, a = bottom('a' * 16)
    second, b = bottom('b ab ab ab ab ab')
    expect(bottom('a' * 16, low_memory=True) == (first, a), 'allocation failure preserves the scroll range and last screen')
    expect(first == second > 2 * L.H and a != b, f'full-length notes scroll to their distinct endings ({first}, {second})')
    calls = m.act(PILL)
    expect(m.pill() == 'Waiting', f'Download is queued ({m.pill()!r}, {m.toasts(calls)})')
    m.handlers[PSYMS['pn_dl_state']] = 'fake_dl'
    m.act(MORE); m.pick('Mark as Played')       # (reloads the episode with the download active)
    expect(m.pill() == 'Downloading 42%', f'the progress on the pill ({m.pill()!r})')
    del m.handlers[PSYMS['pn_dl_state']]
    m.act(BACK); expect(m.title() == 'Bravo' and m.off() == off, f'back to the show ({m.off()}, {off})')
    m.act(OPEN, m.row('Bravo 2'))
    expect(m.titles() == [] and m.pill() == '20m', f'one on the card: its length ({m.titles()}, {m.pill()})')
    m.act(MORE)
    expect([w for w, _ in m.sheet()] == ['Play', 'Remove Download', 'Save Episode', 'Mark as Played'], f'episode "..." sheet ({m.sheet()})')
    calls = m.pick('Save Episode')
    expect([c for c in calls if c[0] == 'addMyFav'], 'Save')
    calls = m.act(PILL)
    expect(m.call(PSYMS['lvp_on'], count=1000) == 1 and any(c[0] == 'start_player' for c in calls), 'Play')
    m = machine(); open_show(m); m.act(OPEN, m.row('Bravo 2'))
    m.act(MORE); m.pick('Mark as Played')
    m.act(MORE)
    expect('Mark as Unplayed' in [w for w, _ in m.sheet()], f'marked ({m.sheet()})')
    m.handlers[PSYMS['pod_confirm']] = 'yes'
    m.pick('Remove Download')
    expect(f'{ROOT}/bravo/b2.mp3' not in m.fs and m.pill() == '20m', f'removed: its length, the feed gave no size ({m.pill()!r})')
    m.act(HEAD, 0)
    expect(m.title() == 'Bravo' and m.titles()[0] == 'Bravo 4', 'the show row goes back to the show')
    calls = m.act(BACK)
    expect(m.title() == 'Podcasts', f'once ({m.title()})')


def ep_cover_tests(ctx):
    """A late cover replaces show art in place or waits for the next visit to a compact page."""
    expect = ctx.expect
    DIR = '/mnt/mmc/.m1plus/podcasts/episodes'

    def picture(m, colour):
        """What the job leaves: the file asked for, decoded to one colour."""
        key = m.asks[-1][0]
        m.fs[f'{DIR}/{key:08x}.jpg'] = b'jpeg'
        m.colour = colour

    class CV(LVPO):
        asks, busy, cancels, colour = None, 0, 0, (0, 0, 0)

        def _hook(self, u, address, size, d):
            name = self.handlers.get(address)
            if name not in ('cv_ask', 'cv_busy', 'cv_cancel', 'cv_decode'): return super()._hook(u, address, size, d)
            a0, a1, a2 = (u.reg_read(r) for r in (UC_MIPS_REG_A0, UC_MIPS_REG_A1, UC_MIPS_REG_A2))
            ret = 0
            if name == 'cv_ask': self.asks.append((a0, self.read_cstr(a2))); self.busy = 1
            elif name == 'cv_busy': ret = self.busy
            elif name == 'cv_cancel': self.cancels += a0 == 1 << 13
            else:
                url, out = self.read_cstr(a1), self.word(u.reg_read(UC_MIPS_REG_SP) + 20)
                n = u.reg_read(UC_MIPS_REG_A3)
                u.mem_write(out, bytes((*(self.colour if DIR in url else (10, 120, 90)), 255)) * (n * n)); ret = 1
            u.reg_write(UC_MIPS_REG_V0, ret); u.reg_write(UC_MIPS_REG_PC, u.reg_read(UC_MIPS_REG_RA))

    def up(**kw):
        m = machine(**kw); m.__class__ = type('LVCover', (CV, type(m)), {}); m.asks = []
        for f, h in (('pn_ep_cover', 'cv_ask'), ('pn_ep_cover_busy', 'cv_busy'), ('pn_cancel', 'cv_cancel'), ('cc_decode', 'cv_decode')): m.handlers[PSYMS[f]] = h
        open_show(m); m.act(OPEN, m.row('Bravo 4')); wait(m)
        return m

    def wait(m, n=90):
        for _ in range(n): m.tick()
        m.settle()

    m = up()
    expect([a[1] for a in m.asks] == ['Bravo 4'] and not m.word_at(EP_COVER), f'the episode is looked for ({m.asks})')
    picture(m, (200, 60, 40)); wait(m)
    expect(not m.word_at(EP_COVER), 'nothing changes while the job runs')
    m.act(BACK); expect(m.cancels, 'leaving the page cancels the look')
    m.busy = 0; m.act(OPEN, m.row('Bravo 4')); wait(m)
    px = m.px(160, 50 + O['PH_COVER_Y'] + 80)
    expect(m.word_at(EP_COVER) and (px & 255, px >> 8 & 255, px >> 16 & 255) == (200, 60, 40), f'its cover is in the middle over the texts ({px:#x})')
    expect(m.px(4, 200) & 255 > 20 and m.px(4, 200) & 255 > m.px(4, 440) & 255, 'and its colour fades down behind the page')
    m.act(BACK)
    m.fs['/mnt/data/m1plus/podcast-directory'] = b'1'
    m.act(OPEN, m.row('Bravo 4')); wait(m)
    expect(m.word_at(EP_COVER) and len(m.asks) == 1, 'switching to Podcast Index keeps cached episode art')
    m.act(BACK); expect(not m.word_at(EP_COVER) and m.title() == 'Bravo', 'the show has its own head')
    m.destroy()
    def pill_top(m):
        frame = m.frame()
        return next((y for y in range(50, H) if frame[y * W * 4:(y + 1) * W * 4].count(b'\xff' * 4) > 90), None)

    m = up(); before = pill_top(m)
    picture(m, (200, 60, 40)); m.busy = 0; wait(m)
    after = pill_top(m)
    expect(before is not None and before == after, f'late artwork leaves the action pill in place ({before} -> {after})')
    expect(not m.word_at(EP_COVER), 'without show art the page stays compact')
    m.act(BACK); m.act(OPEN, m.row('Bravo 4')); wait(m)
    expect(m.word_at(EP_COVER) and len(m.asks) == 1, 'the next visit opens with the downloaded cover')
    m.destroy()

    def covered(mm):
        card(mm)
        mm.fs[f'{ROOT}/bravo/cover.jpg'] = next(v for k, v in mm.fs.items() if k.startswith(ROOT) and k.endswith('/cover.jpg'))
    m = up(cards=covered)
    expect(not m.word_at(EP_COVER), 'a show cover alone reserves no space for episode art')
    m.destroy()
    def illustrated(mm):
        covered(mm)
        path = f'{ROOT}/bravo/.episodes'
        mm.fs[path] = mm.fs[path].rstrip() + b'\ti=1\n'
    m = up(cards=illustrated, fs={'/mnt/data/m1plus/podcast-directory': b'1'})
    expect(not m.word_at(EP_COVER), 'Podcast Index: no placeholder for an artwork lookup that cannot start')
    m.destroy()
    m = up(cards=illustrated); before = pill_top(m)
    center = lambda: m.px(160, 50 + O['PH_COVER_Y'] + 80) & 255
    expect(m.word_at(EP_COVER) and center() == 10, 'the show cover fills the artwork space while waiting')
    picture(m, (200, 60, 40)); m.busy = 0; wait(m)
    expect(center() == 200 and before is not None and pill_top(m) == before, 'episode art replaces show art without moving the pill')
    m.destroy()
    m = up(cards=illustrated); plain = m.frame(); picture(m, (14, 118, 92)); m.busy = 0; wait(m)
    now = m.frame()
    expect(m.word_at(EP_COVER) and now == plain and len(m.asks) == 1, 'matching art leaves the show cover unchanged')
    m.destroy()
    def noted(mm):
        card(mm)
        mm.fs[f'{ROOT}/bravo/.notes'] = b'M1PLUS-NOTES 1\ng=g4\t' + b'A long note about the episode.\\n' * 25 + b'\n'
    m = up(cards=noted); picture(m, (200, 60, 40)); m.scroll(); off = m.off(); m.busy = 0; wait(m)
    expect(off > 0 and m.off() == off and not m.word_at(EP_COVER), f'a page scrolled away from its top does not move ({off}, {m.off()})')
    m.destroy()
    m = up(fs={'/mnt/data/m1plus/podcast-online-search': b'0'})
    expect(m.asks == [], 'Podcast Discover off: nothing is asked')
    m.destroy()


def refresh_tests(ctx):
    expect = ctx.expect
    m = machine(); open_show(m)
    m.act(MORE); calls = m.pick('Refresh Feed')
    expect(not windows(calls) and m.note().startswith('Refreshing'), f'the line says so, the same window ({m.note()!r}, {m.toasts(calls)})')
    # Non-blocking banner progress bar under navbar: no modal dimming scrim, user can still navigate & interact
    expect(m.call(PSYMS['lvl_shade'], count=10000) == 0, 'refresh uses non-blocking banner with no modal shade')
    m.act(BACK); expect(m.title() == 'Podcasts', f'browsing back works while refresh runs ({m.title()!r})')
    m.act(MORE); calls = m.pick('Cancel')
    expect(not windows(calls) and m.note() == 'Cancelling…', f'Cancel stops a running refresh ({m.note()!r})')
    m.handlers[PSYMS['pn_busy']] = 'idle'
    seen = []
    for _ in range(200): m.tick(); seen += m.calls
    expect(not m.note().startswith('Refreshing') and m.note() != 'Cancelling…', f'ended: the line is back ({m.note()!r})')
    m.act(MORE); expect('Refresh All' in [w for w, _ in m.sheet()], f'Refresh All returns when idle ({m.sheet()})')


def pin_tests(ctx):
    expect = ctx.expect
    m = machine(pin=show_hash('bravo'))
    expect(windows(m.opening) == ['m1plus_lvgl'] and m.titles()[0] == 'Bravo 4', f'a pin opens the show ({m.titles()})')
    calls = m.act(BACK)
    expect(('navigator_back',) in calls, 'Back leaves to Home')


def empty_tests(ctx):
    expect = ctx.expect
    m = machine(cards=None, open_it=False)
    m.calls = []
    expect(m.call(PSYMS['podcasts_open'], count=BIG) == 0 and windows(m.calls)[-1] == 'm1plus_lvgl',
           f'no show: opens in LVGL with Discover and empty hint ({windows(m.calls)})')
    m.settle()
    expect('Discover' in m.titles() and m.notes() and 'No podcasts' in m.notes(),
           f'empty state shows Discover and hint ({m.titles()}, {m.notes()!r})')
    m.destroy()


def close_tests(ctx):
    expect = ctx.expect
    m = machine(); open_show(m); m.act(BACK); open_show(m, 'Alpha Show')
    m.destroy()
    expect(list(m.owned.values()) == [65536] and not m.bitmaps and not m.call(PSYMS['lvpods_up'], count=1000), f'every block is freed ({list(m.owned.values())})')


def open_cc_and_dismiss(m, files_changed=False):
    """Open LVGL Control Center overlay over Podcasts, then dismiss it and wake Podcasts."""
    cc_win = m.alloc(0x80)
    m.u.mem_write(cc_win, bytes(0x80))
    m.setword(cc_win + 8, 320)
    m.setword(cc_win + 12, 450)
    m.windows['m1plus_lvgl'] = cc_win
    r = m.call(PSYMS['pd_open_dialog'], a0=m.cstr('dialog/dropdown_dialog'), count=BIG)
    m.top_main = cc_win
    m.settle()
    cc_up = m.call(PSYMS['lvcc_is_open'], count=100000)
    if files_changed: m.call(PSYMS['pn_files_changed'], count=10000)
    m.call(PSYMS['lvh_on_destroy'], a0=cc_win, a1=0, count=20000000)
    m.window = m.top_main = WIN
    m.tick(3)
    m.settle()
    return r, cc_up


def regression_tests(ctx):
    """Multi-select identity across pn_gen reorder, Play Latest -> LVGL Now Playing, CC keyboard text, LPL_ALLEPS scroll."""
    expect = ctx.expect
    # 1. Play Latest from show tile sheet opens LVGL Now Playing (not stock playing_page)
    m = machine()
    m.act(HOLD, m.row('Alpha Show'))
    calls = m.pick('Play Latest')
    expect(m.call(PSYMS['lvp_on'], count=1000) == 1, 'Play Latest opens LVGL Now Playing')
    expect(any(c[0] == 'start_player' for c in calls), f'Play Latest starts player ({calls})')
    expect(not any(c[0] == 'navigator_to_with_context' and len(c) > 1 and c[1] == 'playing_page' for c in calls),
           f'Play Latest does not open stock playing_page ({calls})')
    m.destroy()

    # 2. Multi-select row-index shift bug: Subscriptions (LPL_SUBS)
    def two_subs(mm):
        card(mm)
        mm.fs[f'{ROOT}/charlie/.show'] = b'M1PLUS-SHOW 1\ntitle=Charlie\nfeed=https://c.example/rss\nauthor=Cee\n'
        mm.fs[f'{ROOT}/charlie/.episodes'] = (
            f'M1PLUS-EPISODES 1\ng=c1\tp={T0 + 10 * DAY}\td=300\tf=c1.mp3\tt=Charlie 1\tu=https://c.example/c1.mp3\n'.encode()
        )
        mm.put(f'{ROOT}/charlie/c1.mp3', b'audio', T0 + 10 * DAY)
    m = machine(cards=two_subs, fs={SORT_FILE: b'1\n'})   # (by title: the inserted show goes above both)
    m.handlers[PSYMS['pod_confirm']] = 'yes'
    m.act(OPEN, m.row('Subscriptions'))
    before = m.titles()
    expect(before == ['Bravo', 'Charlie'], f'Subscriptions initial order ({before})')
    m.act(MORE); m.pick('Select Shows')
    m.act(11, 1)   # LVL_MARK -> select Charlie (row 1)
    # Add a third subscription "Aaron" that sorts before Bravo & Charlie, shifting Charlie from row 1 -> row 2!
    m.fs[f'{ROOT}/aaron/.show'] = b'M1PLUS-SHOW 1\ntitle=Aaron\nfeed=https://a.example/rss\nauthor=A\n'
    m.fs[f'{ROOT}/aaron/.episodes'] = (
        f'M1PLUS-EPISODES 1\ng=a1\tp={T0 + 20 * DAY}\td=300\tf=a1.mp3\tt=Aaron 1\tu=https://a.example/a1.mp3\n'.encode()
    )
    m.put(f'{ROOT}/aaron/a1.mp3', b'audio', T0 + 20 * DAY)
    m.call(PSYMS['pn_files_changed'], count=10000)
    # lpc_work must NOT reload while selecting
    for _ in range(80): m.us += 20000; m.tick()
    expect(m.titles() == ['Bravo', 'Charlie'], f'lpc_work defers pn_gen reload while selecting ({m.titles()})')
    # Now trigger front/reload via Control Center: selection must follow Charlie by stable show hash to row 2!
    r, cc_up = open_cc_and_dismiss(m)
    expect(r == 0 and cc_up == 1, f'CC opened over Subscriptions select ({r}, {cc_up})')
    expect(m.titles() == ['Aaron', 'Bravo', 'Charlie'], f'Subscriptions reloaded with Aaron inserted ({m.titles()})')
    expect(m.call(PSYMS['lvl_selecting'], count=1000) == 1, 'still in select mode after reload')
    m.act(14, 0)   # LVL_BAR -> Unsubscribe selected show(s)
    expect('Charlie' not in m.titles() and 'Bravo' in m.titles() and 'Aaron' in m.titles(),
           f'only Charlie was unsubscribed, Bravo & Aaron untouched ({m.titles()})')
    m.destroy()

    # 3. Multi-select row-index shift bug: Episodes on Show page (LPL_SHOW)
    m = machine()
    m.handlers[PSYMS['pod_confirm']] = 'yes'
    open_show(m, 'Bravo')
    m.act(MORE); m.pick('Select Episodes')
    idx_b2 = m.row('Bravo 2')
    m.act(11, idx_b2)   # LVL_MARK -> select Bravo 2
    # Prepend a brand new local episode Bravo 5 so Bravo 2 shifts down by +1 index!
    m.fs[f'{ROOT}/bravo/.episodes'] += (
        f'g=g5\tp={T0 + 5 * DAY}\td=600\tf=b5.mp3\tt=Bravo 5\tu=https://b.example/b5.mp3\n'.encode()
    )
    m.put(f'{ROOT}/bravo/b5.mp3', b'audio', T0 + 5 * DAY)
    m.call(PSYMS['pn_files_changed'], count=10000)
    r, cc_up = open_cc_and_dismiss(m)
    expect(r == 0 and cc_up == 1 and m.row('Bravo 2') == idx_b2 + 1,
           f'Bravo 2 shifted to new row index ({m.row("Bravo 2")} vs {idx_b2 + 1})')
    m.act(14, 0)   # LVL_BAR -> Delete selected episode(s)
    expect(f'{ROOT}/bravo/b2.mp3' not in m.fs and f'{ROOT}/bravo/b3.mp3' in m.fs and f'{ROOT}/bravo/b5.mp3' in m.fs,
           'only Bravo 2 deleted after shift; Bravo 3 and Bravo 5 preserved')
    m.destroy()

    # 4. Keyboard text preserved across Control Center pull-down in Directory Search & In-Show Search
    m = machine()
    m.act(GLOBE)
    m.call(PSYMS['lvkb_set_text'], a0=m.cstr('tech podcast'), count=BIG)
    r, cc_up = open_cc_and_dismiss(m)
    got_sq = m.text(m.call(PSYMS['lvkb_text'], count=10000))
    expect(r == 0 and cc_up == 1 and got_sq == 'tech podcast' and m.call(PSYMS['lvkb_shown'], count=1000) == 1,
           f'LPL_SEARCH keyboard text preserved across CC ({got_sq!r}, shown={m.call(PSYMS["lvkb_shown"], count=1000)})')
    m.act(BACK)
    open_show(m, 'Bravo')
    m.act(FIND)
    m.call(PSYMS['lvkb_set_text'], a0=m.cstr('Bravo 2'), count=BIG)
    m.act(160)   # LVK_CHANGE
    r, cc_up = open_cc_and_dismiss(m)
    got_fq = m.text(m.call(PSYMS['lvkb_text'], count=10000))
    expect(r == 0 and cc_up == 1 and got_fq == 'Bravo 2' and m.call(PSYMS['lvkb_shown'], count=1000) == 1,
           f'LPL_FIND keyboard text preserved across CC ({got_fq!r}, shown={m.call(PSYMS["lvkb_shown"], count=1000)})')
    # Replacing the list while covered invalidates even in-range result indices.
    bravo = f'{ROOT}/bravo'
    eps = f'{bravo}/.episodes'
    m.fs[eps] += f'g=g5\tp={T0 + 5 * DAY}\tf=b5.mp3\tt=Bravo 5\tu=https://b.example/b5.mp3\n'.encode()
    m.put(f'{bravo}/b5.mp3', b'audio', T0 + 5 * DAY)
    def wake_find(rows):
        open_cc_and_dismiss(m, files_changed=True)
        query = m.text(m.call(PSYMS['lvkb_text'], count=10000))
        expect(query == 'Bravo 2' and m.titles() == rows, f'FIND after card change ({query!r}, {m.titles()})')
    wake_find(['Bravo 2', 'Search All Episodes'])
    m.act(OPEN, 0)
    expect(m.title() == 'Bravo 2' and m.pill() == '20m', 'the refreshed result opens the matching local episode')
    m.act(BACK)
    m.fs[eps] = b''.join(line for line in m.fs[eps].splitlines(True) if not line.startswith(b'g=g2\t'))
    del m.fs[f'{bravo}/b2.mp3']
    wake_find(['Search All Episodes'])
    for path in list(m.fs):
        if path.startswith(bravo + '/') and not path.endswith('/.show'): del m.fs[path]
    wake_find(['Search All Episodes'])
    del m.fs[f'{bravo}/.show']
    m.dirs.remove(bravo)
    open_cc_and_dismiss(m, files_changed=True)
    expect(not m.has_kb() and m.title() == 'Podcasts', 'disappearing show closes FIND and its keyboard')
    m.destroy()

    # 5. LPL_ALLEPS scroll offset preserved on refresh (count change), Select toggle, and Control Center wake
    def long_show(mm):
        card(mm)
        for i in range(O['PS_SHOW_MAX'] + 10):
            mm.put(f'{ROOT}/Alpha Show/t{i:02}.mp3', b'', T0 + i)
    m = machine(cards=long_show)
    open_show(m, 'Alpha Show')
    total = O['PS_SHOW_MAX'] + 12
    m.act(OPEN, m.row(f'See All ({total})'))
    m.scroll()
    off = m.scroll()
    expect(off > 100, f'LPL_ALLEPS scrolled ({off})')
    # Add a new file on disk + bump pn_gen so lpc_reload() sees count change
    m.put(f'{ROOT}/Alpha Show/t99.mp3', b'', T0 + 999)
    m.call(PSYMS['pn_files_changed'], count=10000)
    for _ in range(80): m.us += 20000; m.tick()
    expect(len(m.items()) == total + 1 and m.off() == off,
           f'LPL_ALLEPS keeps scroll on count-changing refresh ({m.off()} vs {off}, n={len(m.items())})')
    # Enter and exit Select Episodes on LPL_ALLEPS
    m.act(MORE); m.pick('Select Episodes')
    expect(m.call(PSYMS['lvl_selecting'], count=1000) == 1 and m.off() == off,
           f'LPL_ALLEPS keeps scroll entering Select ({m.off()} vs {off})')
    m.act(BACK)
    expect(m.call(PSYMS['lvl_selecting'], count=1000) == 0 and m.off() == off,
           f'LPL_ALLEPS keeps scroll exiting Select ({m.off()} vs {off})')
    # Control Center park/wake on LPL_ALLEPS
    r, cc_up = open_cc_and_dismiss(m)
    expect(r == 0 and cc_up == 1 and m.off() == off,
           f'LPL_ALLEPS keeps scroll across Control Center wake ({m.off()} vs {off})')
    # 6. Control Center "Show Notes": podcasts_goto(path, 1) opens episode Show Notes directly (fresh and already open)
    def noted_card(mm):
        card(mm)
        mm.fs[f'{ROOT}/bravo/.notes'] = b'M1PLUS-NOTES 1\ng=g1\tDetailed notes for Bravo 1.\n'
    ep_path = f'{ROOT}/bravo/b1.mp3'
    # Fresh open (lvpods not running yet)
    m = machine(cards=noted_card, open_it=False)
    m.calls = []
    r = m.call(PSYMS['podcasts_goto'], a0=m.cstr(ep_path), a1=1, count=BIG)
    expect(r == 0 and windows(m.calls) == ['m1plus_lvgl'], f'podcasts_goto(path, 1) fresh opens LVGL ({r}, {windows(m.calls)})')
    m.settle()
    expect(m.title() == 'Bravo 1' and m.notes() == 'Detailed notes for Bravo 1.',
           f'podcasts_goto(path, 1) fresh lands on episode Show Notes ({m.title()!r}, {m.notes()!r})')
    m.act(BACK)
    expect(m.title() == 'Bravo', f'Back from Show Notes goes to show ({m.title()!r})')
    calls = m.act(BACK)
    expect(('navigator_back',) in calls, 'Back from show leaves Podcasts')
    m.destroy()
    # Already open (lvpods sitting on Shows / another show): podcasts_goto(path, 1) navigates straight to episode Show Notes
    m = machine(cards=noted_card)
    open_show(m, 'Alpha Show')
    expect(m.title() == 'Alpha Show', 'currently on Alpha Show')
    r = m.call(PSYMS['podcasts_goto'], a0=m.cstr(ep_path), a1=1, count=BIG)
    m.tick(5); m.settle()
    expect(r == 0 and m.title() == 'Bravo 1' and m.notes() == 'Detailed notes for Bravo 1.',
           f'podcasts_goto(path, 1) while open jumps to episode Show Notes ({r}, {m.title()!r}, {m.notes()!r})')
    # 7. Go to Podcasts (podcasts_go) uncovers open Podcasts without losing its level; Control Center (podcasts_goto(NULL, 0)) returns to Shows root
    r = m.call(PSYMS['podcasts_go'], count=BIG)
    m.tick(5); m.settle()
    expect(r == 0 and m.title() == 'Bravo 1', f'podcasts_go() keeps current Podcasts level ({r}, {m.title()!r})')
    r = m.call(PSYMS['podcasts_goto'], a0=0, a1=0, count=BIG)
    m.tick(5); m.settle()
    expect(r == 0 and m.title() == 'Podcasts', f'podcasts_goto(NULL, 0) returns open Podcasts to Shows root ({r}, {m.title()!r})')
    # 8. Filter applied to play queue: marking Bravo 1 played and filtering Unplayed queues only unplayed local episodes
    open_show(m, 'Bravo')
    h1 = m.call(PSYMS['pc_hash'], a0=m.cstr(f'{ROOT}/bravo/b1.mp3'), count=10000)
    m.call(PSYMS['pc_mark'], a0=h1, a1=1, count=100000)
    m.act(MORE); m.pick('Filter'); m.tap_at(160, 100); m.settle()   # Filter -> Unplayed
    m.played = None
    m.act(OPEN, m.row('Bravo 2'))
    m.act(PILL)
    q = [m.read_cstr(m.word(r + O['REC_PATH'])) for r in m.played[0]] if m.played else []
    expect(q and all('b1.mp3' not in p for p in q) and any('b2.mp3' in p for p in q),
           f'Unplayed filter excludes played episodes from play queue ({q})')
    # 9. Zero-width variation selector U+FE0F produces empty 0-width glyph (no tofu box)
    gbuf = m.alloc(32); m.u.mem_write(gbuf, b'\xaa' * 32)
    gr = m.call(PSYMS['lvh_glyph'], a0=0xFE0F, a1=22, a2=gbuf, count=10000)
    expect(gr == 0 and m.word(gbuf + 8) == 0 and m.word(gbuf + 12) == 0 and m.word(gbuf + 16) == 0,
           f'U+FE0F yields empty zero-width glyph (r={gr})')
    # 10. Downloaded -> Episode -> tap Show -> Back returns directly to Downloaded (no extra round-trip through Episode)
    m.act(BACK); m.act(BACK)
    expect(m.title() == 'Podcasts', f'back on Podcasts root ({m.title()!r})')
    m.act(OPEN, m.row('Downloaded'))
    expect(m.title() == 'Downloaded', 'opened Downloaded')
    m.act(OPEN, m.row('Bravo 2'))
    expect(m.title() == 'Bravo 2', 'opened Bravo 2 from Downloaded')
    m.act(HEAD, 0)
    expect(m.title() == 'Bravo', f'Show row opens Bravo ({m.title()!r})')
    m.act(BACK)
    expect(m.title() == 'Downloaded', f'Back from Show returns directly to Downloaded ({m.title()!r})')
    m.act(BACK)
    if m.call(PSYMS['pn_ep_cover_busy'], count=10000): m.call(PSYMS['pnw_end'], count=10000)
    # 11. Refresh progress banner: shows non-blocking bar under navbar without dimming scrim; Cancel via "..." cancels it
    open_show(m, 'Bravo')
    m.act(MORE); m.pick('Refresh Feed')
    m.tick(5)
    expect(m.note().startswith('Refreshing') and m.call(PSYMS['lvl_shade'], count=10000) == 0 and
           any(m.px(x, 51) & 0xffffff for x in range(4, 316, 4)),
           'Refresh Feed shows non-blocking progress banner under navbar')
    m.act(MORE); m.pick('Cancel'); m.tick(5)
    expect(m.note() == 'Cancelling…', f'Cancel in menu cancels running refresh ({m.note()!r})')
    m.handlers[PSYMS['pn_busy']] = 'idle'
    for _ in range(120): m.tick()
    # 12. Morphed Show detail keeps status bar tint stable across idle ticks (no lvh_bar(0) churn)
    #     and returning to Podcasts Home never flashes a blank frame or clears warm covers.
    m.act(BACK); m.settle()
    for _ in range(15):
        m.us += 30_000; m.tick(1)
    open_show(m, 'Alpha Show')
    for _ in range(15):
        m.us += 20_000; m.tick(1)
    bar_tint = m.call(PSYMS['lvl_bar'], count=100000)
    bar_base_before = m.call(PSYMS['lvh_bar_base'], count=100000)
    # A speculative left-edge probe and a failed open both leave the return snapshot intact.
    import pod_pages
    held = set(m.owned)
    mode = m.call(PSYMS['lpc_park'], count=100000)
    old_win = m.windows['m1plus_lvgl']
    m.windows['m1plus_lvgl'] = 0
    failed = m.call(PSYMS['lvset_open_rooted'], a0=pod_pages.SETTINGS_PAGE_INDEX, count=BIG)
    m.windows['m1plus_lvgl'] = old_win
    expect(mode == failed == 0xffffffff and held <= set(m.owned),
           'probing park and failing to open Settings preserve the morphed Show')
    m.us += 20_000; m.tick(3)
    bar_base_after = m.call(PSYMS['lvh_bar_base'], count=100000)
    expect(bar_tint != 0 and bar_base_before == bar_tint and bar_base_after == bar_tint,
           f'Show detail keeps tinted status bar steady ({bar_tint:#x}, {bar_base_before:#x}, {bar_base_after:#x})')
    m.tap_at(29, 25)
    blank_frames = 0
    for _ in range(25):
        m.us += 16_000; m.tick(1)
        fb = m.frame()
        o = (210 * W + 40) * 4
        if fb[o] == 0 and fb[o + 1] == 0 and fb[o + 2] == 0:
            blank_frames += 1
    expect(blank_frames == 0 and m.title() == 'Podcasts',
           f'Back from morphed Show to Podcasts Home has zero blank flash frames ({blank_frames}, title={m.title()!r})')
    m.destroy()
    # 13. Downloaded row with full 95-byte ASCII show title truncates safely via lpc_cut without stack overflow
    long_title = 'A' * (O['PC_TITLE'] - 1)
    def long_title_card(mm):
        card(mm)
        mm.put(f'{ROOT}/{long_title}/ep1.mp3', b'audio', T0 + 100)
    m = machine(cards=long_title_card)
    m.act(OPEN, m.row('Downloaded'))
    subs = [it[1] for it in m.items()]
    expect(any(s.startswith('AAAA') and '…' in s and ' · ' in s for s in subs),
           f'95-byte show title in Downloaded truncates cleanly with ellipsis and tail ({subs[:3]})')
    m.destroy()


def delete_safety_tests(ctx):
    """Podcasts file-deletion safety: Show & Downloaded Select (pg_playing kept, .mp3/.part unlinked, pc_mark reset), Delete Played, single-show Unsubscribe."""
    expect = ctx.expect
    PCN = sibling('pcnet')
    confirms = lambda calls: [c[1] for c in calls if c[0] == 'confirm']
    unlinks = lambda calls: [c[1].replace(ROOT + '/', '') for c in calls if c[0] == 'unlink']

    # 1. Select & Delete on Show (LPL_SHOW): protects currently playing episode, unlinks non-playing .mp3/.part, resets pc_mark
    def show_card(mm):
        card(mm)
        mm.put(f'{ROOT}/bravo/b2.mp3.part', b'part')

    m = machine(cards=show_card, cls=PCN.NM)
    m.u.mem_map(WIN, 0x1000)
    b1, b2, b3 = f'{ROOT}/bravo/b1.mp3', f'{ROOT}/bravo/b2.mp3', f'{ROOT}/bravo/b3.mp3'
    h1, h2 = P.pc_hash(b1), P.pc_hash(b2)
    m.call(PSYMS['pc_mark'], a0=h1, a1=1, count=2000000)
    m.call(PSYMS['pc_mark'], a0=h2, a1=1, count=2000000)
    m.track(b1)
    open_show(m, 'Bravo')
    m.act(MORE); m.pick('Select Episodes')
    m.act(12)   # LVL_SELALL
    m.confirm_yes = False
    calls = m.act(14, 0)   # LVL_BAR
    expect(confirms(calls) == ['Delete the selected episodes?'] and not unlinks(calls)
           and b1 in m.fs and b2 in m.fs and b3 in m.fs and m.call(PSYMS['lvl_selecting'], count=1000) == 1,
           f'Show Select No keeps files and selection ({confirms(calls)}, {unlinks(calls)})')
    m.confirm_yes = True
    calls = m.act(14, 0)
    expect(b1 in m.fs and b2 not in m.fs and f'{b2}.part' not in m.fs and b3 not in m.fs,
           f'Show Select Yes keeps playing b1.mp3 and unlinks non-playing .mp3/.part ({unlinks(calls)})')
    expect(m.state(h1)[0] == 2 and m.state(h2)[0] == 0 and b'f=b2.mp3' in m.fs[f'{ROOT}/bravo/.episodes'],
           f'Show Select keeps playing mark, resets deleted mark to 0, keeps .episodes ({m.state(h1)[0]}, {m.state(h2)[0]})')
    expect(m.toasts(calls) == ['The playing episode was kept'] and m.call(PSYMS['lvl_selecting'], count=1000) == 0,
           f'Show Select toasts kept playing episode and exits select ({m.toasts(calls)})')
    m.destroy()

    # 2. Select & Delete on Downloaded (LPL_DLS): In Progress confirm, Downloaded protects playing episode, unlinks .mp3/.part, resets pc_mark
    m = machine(cards=show_card, cls=PCN.NM)
    m.u.mem_map(WIN, 0x1000)
    ep1, ep2 = f'{ROOT}/Alpha Show/ep1.mp3', f'{ROOT}/Alpha Show/ep2.mp3'
    h_ep1, h_b2 = P.pc_hash(ep1), P.pc_hash(b2)
    m.call(PSYMS['pc_mark'], a0=h_ep1, a1=1, count=2000000)
    m.call(PSYMS['pc_mark'], a0=h_b2, a1=1, count=2000000)
    m.put(f'{ROOT}/bravo/b4.mp3.part', b'part')
    open_show(m, 'Bravo'); m.act(PILL); m.act(BACK)   # queues Bravo 4 in In Progress
    m.track(ep1)
    m.act(OPEN, m.row('Downloaded'))
    m.act(MORE); m.pick('Select')
    m.act(11, 0)   # LVL_MARK -> In Progress Bravo 4 only
    m.confirm_yes = False
    calls = m.act(14, 0)
    expect(confirms(calls) == ['Remove the selected downloads?'] and not unlinks(calls),
           f'In Progress only asks downloads confirm; No unlinks nothing ({confirms(calls)})')
    m.confirm_yes = True
    calls = m.act(14, 0)
    expect(f'{ROOT}/bravo/b4.mp3.part' not in m.fs and ep1 in m.fs and b2 in m.fs and 'Bravo 4' not in m.titles(),
           f'In Progress Yes removes download and .part without touching downloaded episodes ({unlinks(calls)})')
    m.act(MORE); m.pick('Select')
    m.act(12)   # LVL_SELALL -> all downloaded episodes
    m.confirm_yes = True
    calls = m.act(14, 0)
    expect(confirms(calls) == ['Delete the selected episodes?']
           and ep1 in m.fs and ep2 not in m.fs and b1 not in m.fs and b2 not in m.fs and f'{b2}.part' not in m.fs and b3 not in m.fs,
           f'Downloaded Select keeps playing ep1.mp3 and unlinks all other .mp3/.part ({unlinks(calls)})')
    expect(m.titles() == ['ep1'] and m.state(h_ep1)[0] == 2 and m.state(h_b2)[0] == 0
           and m.toasts(calls) == ['The playing episode was kept'],
           f'Downloaded Select keeps playing row/mark, resets deleted mark, toasts ({m.titles()}, {m.toasts(calls)})')
    m.destroy()

    # 3. Remove Download of one episode: asks; the playing one is kept without a question; the rows may move while it asks
    m = machine(cards=show_card, cls=PCN.NM)
    m.u.mem_map(WIN, 0x1000)
    m.act(OPEN, m.row('Downloaded'))
    def remove(title, yes, meanwhile=None):
        m.confirm_yes, m.on_confirm = yes, meanwhile
        m.act(HOLD, m.row(title)); calls = m.pick('Remove Download')
        m.on_confirm = None
        return confirms(calls), unlinks(calls), m.toasts(calls)
    got = remove('Bravo 2', False)
    expect(got[0] == ['Remove this download?'] and not got[1] and b2 in m.fs and 'Bravo 2' in m.titles(), f'Cancel keeps the episode ({got})')
    m.track(b2)
    got = remove('Bravo 2', True)
    expect(got[0] == [] and b2 in m.fs and got[2] == ['The playing episode was kept'], f'the playing episode: no question ({got})')
    m.track(ep1)
    for _ in range(40): m.tick()   # (the page reads its list again for the new track)
    def moved(mm):
        mm.fs.pop(b3); mm.nested(PSYMS['lpc_reload'])
    got = remove('Bravo 2', True, moved)
    expect(b2 not in m.fs and b1 in m.fs and ep1 in m.fs and ep2 in m.fs, f'rows read again meanwhile: only the asked one goes ({got})')
    m.destroy()

    # Stop after each show instead of settling. The first eight yield 299 files, then
    # one fills the list, two displace older rows, one is too old and one finishes it.
    def full_card(mm):
        for i, count in enumerate([38] * 7 + [33] + [1] * 5):
            # Show order follows publication dates, Downloaded order follows file times.
            mm.put(f'{ROOT}/s{i:02}/.episodes', (P.EPS_HEAD + f'g=remote\tp={T0 + 9999 - i}\tt=remote\tu=https://example.com/{i}\n').encode())
            for j in range(count):
                mm.put(f'{ROOT}/s{i:02}/ep{j:02}.mp3', b'audio', T0 - 1 if i == 11 else T0 + 100 * i + j)

    m = machine(cards=full_card)
    m.handlers[PSYMS['pod_confirm']] = 'yes'
    def act(what, arg=0): m.call(PSYMS['lpc_act'], a0=what, a1=arg, count=BIG)
    act(OPEN, m.row('Downloaded'))
    for _ in range(8): m.call(PSYMS['lpc_work'], count=BIG)
    expect(m.word_at(0) == 299, 'initial scan just below the Downloaded cap')
    act(PICK, 2)   # Select
    act(11, 0)     # s07/ep32
    act(11, 298)   # s00/ep00, evicted on the next replacement
    m.call(PSYMS['lpc_work'], count=BIG)
    expect(m.word_at(0) == 300, 'Downloaded fills while selecting')
    act(11, 0)     # s08/ep00
    for _ in range(2): m.call(PSYMS['lpc_work'], count=BIG)
    # The older file contributes to storage only. Even a failed selection snapshot
    # must be irrelevant here because neither of the two surviving marks moves.
    m.calloc_fail_size = 2 * 4
    if PERF: m.count()
    m.call(PSYMS['lpc_work'], count=BIG)
    m.calloc_fail_size = 0
    if PERF: expect(m.icount < 50000, f'rejected download skips rebuilding the full list ({m.icount} instructions)')
    m.call(PSYMS['lpc_work'], count=BIG)
    expect(m.note().startswith('304 episodes'), f'storage includes displaced and rejected downloads ({m.note()!r})')
    before = set(m.fs)
    act(14)
    removed = before - set(m.fs)
    expect(removed == {f'{ROOT}/s07/ep32.mp3', f'{ROOT}/s08/ep00.mp3'},
           f'only surviving selected paths deleted across full-list replacements ({removed})')
    m.destroy()

    # 3. Delete Played (lpc_delete_played): skips currently playing episode
    def sized_card(mm):
        card(mm)
        for p in (ep1, b1, b2): mm.sizes[p] = 20 << 20

    m = machine(cards=sized_card, cls=PCN.NM)
    m.u.mem_map(WIN, 0x1000)
    for p in (ep1, b1, b2): m.call(PSYMS['pc_mark'], a0=P.pc_hash(p), a1=1, count=2000000)
    m.track(b2)
    m.act(OPEN, m.row('Downloaded'))
    m.confirm_yes = False
    m.act(MORE); calls = m.pick('Delete Played Episodes')
    expect(confirms(calls) == ['Delete all played episodes?'] and not unlinks(calls) and ep1 in m.fs and b1 in m.fs and b2 in m.fs,
           f'Delete Played No touches nothing ({confirms(calls)}, {unlinks(calls)})')
    m.confirm_yes = True
    m.act(MORE); calls = m.pick('Delete Played Episodes')
    expect(sorted(unlinks(calls)) == ['Alpha Show/ep1.mp3', 'bravo/b1.mp3']
           and ep1 not in m.fs and b1 not in m.fs and b2 in m.fs
           and m.state(P.pc_hash(ep1))[0] == 0 and m.state(P.pc_hash(b1))[0] == 0 and m.state(P.pc_hash(b2))[0] == 2,
           f'Delete Played unlinks non-playing played episodes, resets their marks, keeps playing b2.mp3 ({unlinks(calls)})')
    expect(any('2 deleted' in t for t in m.toasts(calls)) and 'Bravo 2' in m.titles(),
           f'Delete Played toasts count and keeps playing row ({m.toasts(calls)}, {m.titles()})')
    m.act(MORE); calls = m.pick('Delete Played Episodes')
    expect(not unlinks(calls) and b2 in m.fs and m.toasts(calls) == ['The playing episode was kept'],
           f'Delete Played with only playing episode left keeps it and toasts ({m.toasts(calls)})')
    m.destroy()

    # 4a. Single-show Unsubscribe (lpc_unsub -> pg_unsub_core): No, then Yes with local files kept & pin removed
    def unsub_with_files(mm):
        card(mm)
        mm.put(f'{ROOT}/bravo/b4.mp3.part', b'part')

    m = machine(cards=unsub_with_files, cls=PCN.NM)
    m.u.mem_map(WIN, 0x1000)
    m.call(PSYMS['pins_pin_show'], a0=m.cstr('bravo'), a1=m.cstr('Bravo'), a2=m.cstr('https://b.example/rss'), count=4000000)
    m.call(PSYMS['pins_pin_show'], a0=m.cstr('Alpha Show'), a1=m.cstr('Alpha Show'), a2=0, count=4000000)
    open_show(m, 'Bravo')
    m.confirm_yes = False
    m.act(MORE); calls = m.pick('Unsubscribe')
    expect(confirms(calls) == ['Unsubscribe from this show?'] and b'feed=https://' in m.fs[f'{ROOT}/bravo/.show']
           and f'{ROOT}/bravo/b4.mp3.part' in m.fs,
           f'Unsubscribe No leaves .show and .part untouched ({confirms(calls)})')
    m.confirm_yes = True
    m.act(MORE); calls = m.pick('Unsubscribe')
    show_txt = m.fs[f'{ROOT}/bravo/.show'].decode()
    expect('\nfeed=\n' in show_txt and 'feed=https://' not in show_txt and 'title=Bravo' in show_txt
           and f'{ROOT}/bravo/.episodes' in m.fs and f'{ROOT}/bravo/b4.mp3.part' not in m.fs
           and all(f'{ROOT}/bravo/b{i}.mp3' in m.fs for i in (1, 2, 3)) and f'{ROOT}/bravo' in m.dirs,
           f'Unsubscribe with local episodes clears feed, unlinks .part, keeps .mp3/.episodes/folder ({show_txt!r})')
    expect(m.call(PSYMS['pins_has_show'], a0=m.cstr('bravo'), count=100000) == 0
           and m.call(PSYMS['pins_has_show'], a0=m.cstr('Alpha Show'), count=100000) == 1,
           'Unsubscribe removes the show pin and keeps other show pins')
    expect(m.title() == 'Bravo', f'show stays open while local episodes remain ({m.title()!r})')
    m.act(MORE)
    expect('Unsubscribe' not in [w for w, _ in m.sheet(0) + m.sheet(1)], 'Unsubscribe gone from sheet after unsub')
    m.destroy()

    # 4b. Single-show Unsubscribe with no local episodes left: unlinks .part & own files, rmdir removes empty folder
    def empty_sub(mm, extra=False):
        card(mm)
        for i in (1, 2, 3): mm.fs.pop(f'{ROOT}/bravo/b{i}.mp3', None)
        mm.put(f'{ROOT}/bravo/.archive', b'M1PLUS-EPISODES 1\n')
        mm.put(f'{ROOT}/bravo/.notes', b'M1PLUS-NOTES 1\n')
        mm.put(f'{ROOT}/bravo/cover.jpg', b'jpg')
        mm.put(f'{ROOT}/bravo/b4.mp3.part', b'part')
        if extra: mm.put(f'{ROOT}/bravo/notes.txt', b'mine')

    m = machine(cards=empty_sub, cls=PCN.NM)
    m.u.mem_map(WIN, 0x1000)
    m.call(PSYMS['pins_pin_show'], a0=m.cstr('bravo'), a1=m.cstr('Bravo'), a2=m.cstr('https://b.example/rss'), count=4000000)
    open_show(m, 'Bravo')
    m.confirm_yes = True
    m.act(MORE); calls = m.pick('Unsubscribe')
    left = [p for p in m.fs if p.startswith(f'{ROOT}/bravo/')]
    expect(not left and ('rmdir', f'{ROOT}/bravo') in calls and f'{ROOT}/bravo' not in m.dirs
           and m.call(PSYMS['pins_has_show'], a0=m.cstr('bravo'), count=100000) == 0
           and m.title() == 'Podcasts' and 'Bravo' not in m.titles(),
           f'Unsubscribe empty folder unlinks .part & own files, rmdirs folder, removes pin, leaves show ({left}, {m.title()!r})')
    m.destroy()

    # 4c. Single-show Unsubscribe with user file remaining: own files unlinked, user file and folder kept
    m = machine(cards=lambda mm: empty_sub(mm, extra=True), cls=PCN.NM)
    m.u.mem_map(WIN, 0x1000)
    open_show(m, 'Bravo')
    m.confirm_yes = True
    m.act(MORE); calls = m.pick('Unsubscribe')
    expect(f'{ROOT}/bravo/notes.txt' in m.fs and f'{ROOT}/bravo/.show' not in m.fs
           and f'{ROOT}/bravo/.episodes' not in m.fs and f'{ROOT}/bravo/b4.mp3.part' not in m.fs
           and ('rmdir', f'{ROOT}/bravo') in calls and f'{ROOT}/bravo' in m.dirs,
           'Unsubscribe keeps user file and non-empty folder while removing own files and .part')
    m.destroy()

    # 4d. Single-show Unsubscribe storage/write failure: toast, feed/.part/pin untouched
    m = machine(cards=unsub_with_files, cls=PCN.NM)
    m.u.mem_map(WIN, 0x1000)
    m.call(PSYMS['pins_pin_show'], a0=m.cstr('bravo'), a1=m.cstr('Bravo'), a2=m.cstr('https://b.example/rss'), count=4000000)
    m.fail.add(('open', f'{ROOT}/bravo/.show.tmp'))
    open_show(m, 'Bravo')
    m.confirm_yes = True
    m.act(MORE); calls = m.pick('Unsubscribe')
    expect(m.toasts(calls) == ['Storage unavailable'] and b'feed=https://' in m.fs[f'{ROOT}/bravo/.show']
           and f'{ROOT}/bravo/b4.mp3.part' in m.fs
           and m.call(PSYMS['pins_has_show'], a0=m.cstr('bravo'), count=100000) == 1,
           f'Unsubscribe write failure toasts and leaves feed, .part, and pin untouched ({m.toasts(calls)})')
    m.destroy()


def pull_search_tests(ctx):
    """Pull-to-search on Shows, Discover, Show and All Episodes, and its guards (Discover off, preview, 0 episodes, select mode, other levels)."""
    expect = ctx.expect
    PCN, PCD = sibling('pcnet'), sibling('pcdiscover')
    SEARCH_OFF = '/mnt/data/m1plus/podcast-online-search'

    def pull(m, ys, release=True):
        m.point('down', 160, ys[0]); m.tick()
        for y in ys[1:]: m.point('move', 160, y); m.tick(3)
        if not release: return
        m.point('up', 160, ys[-1])
        for _ in range(8): m.tick()
        m.settle()

    def gap_lit(m, y1=110):
        f = m.frame()
        return max(f[(y * W + x) * 4] for y in range(52, y1) for x in range(90, 230))

    # 1. Shows (LPL_SHOWS): short pull shows dim hint without opening; full pull opens Directory Search; Back returns at off 0
    m = machine()
    pull(m, [150, 170, 190, 210], release=False)
    dim = gap_lit(m, 90)
    m.point('up', 160, 210); m.settle()
    expect(0 < dim < 180 and m.title() == 'Podcasts' and not m.has_kb(),
           f'Shows short pull shows dim hint and does not open search (dim={dim}, title={m.title()!r})')
    pull(m, [150, 200, 250, 300, 340], release=False)
    expect(gap_lit(m, 110) == 255 and m.title() == 'Podcasts', 'Shows full pull shows white hint before release')
    m.point('up', 160, 340)
    for _ in range(8): m.tick()
    m.settle()
    expect(m.title() == 'Apple Podcasts' and m.has_kb() and m.call(PSYMS['lvkb_shown'], count=1000) == 1,
           f'Shows full pull opens Directory Search ({m.title()!r}, kb={m.has_kb()})')
    m.act(BACK)
    expect(m.title() == 'Podcasts' and not m.has_kb() and m.off() == 0,
           f'Back from Directory Search returns to Shows at top ({m.title()!r}, off={m.off()})')
    # Stale lpc.tl from a show sheet does not block pull-to-search on Shows
    open_show(m, 'Bravo')
    m.act(MORE); m.tap_at(160, 100); m.settle()   # open & dismiss show sheet (leaves lpc.tl set)
    m.act(BACK)
    pull(m, [150, 200, 250, 300, 340])
    expect(m.title() == 'Apple Podcasts' and m.has_kb(),
           f'Shows pull-to-search works even with stale lpc.tl ({m.title()!r})')
    m.act(BACK)
    m.destroy()

    # Shows with 0 shows still allows pull-to-search when Discover is on
    m = machine(cards=lambda mm: None)
    pull(m, [150, 200, 250, 300, 340])
    expect(m.title() == 'Apple Podcasts' and m.has_kb(),
           f'Shows with 0 shows still opens Directory Search on pull ({m.title()!r})')
    m.destroy()

    # Shows with Podcast Discover OFF disables pull-to-search
    m = machine(fs={SEARCH_OFF: b'0'})
    pull(m, [150, 200, 250, 300, 340])
    expect(m.title() == 'Podcasts' and not m.has_kb(),
           f'Discover off disables pull-to-search on Shows ({m.title()!r})')
    m.destroy()

    # 2. Show page (LPL_SHOW): pull opens In-Show Search; short pull, scrolled pull, Select mode, and 0-episode show do not
    m = machine()
    open_show(m, 'Bravo')
    pull(m, [150, 170, 190, 210])
    expect(m.title() == 'Bravo' and not m.has_kb(),
           'Show short pull does not open In-Show Search')
    pull(m, [150, 200, 250, 300, 340])
    expect(m.title() == 'Bravo' and m.has_kb() and m.call(PSYMS['lvkb_shown'], count=1000) == 1,
           f'Show full pull opens In-Show Search ({m.title()!r}, kb={m.has_kb()})')
    m.call(PSYMS['lvkb_set_text'], a0=m.cstr('Bravo 2'), count=BIG)
    m.act(160)   # LVK_CHANGE
    expect(m.titles() == ['Bravo 2', 'Search All Episodes'], f'In-Show Search opened by pull filters episodes ({m.titles()})')
    m.act(BACK)
    expect(m.title() == 'Bravo' and not m.has_kb() and m.off() == 0,
           f'Back from In-Show Search returns to Show at top ({m.title()!r}, off={m.off()})')
    # Pull starting scrolled down does not open In-Show Search
    m.scroll()
    expect(m.off() > 0, f'Show scrolled ({m.off()})')
    pull(m, [150, 250, 350, 440])
    expect(not m.has_kb(), 'Show pull from scrolled position does not open search')
    # Scroll back to top, enter Select mode: pull must not open In-Show Search
    m.act(BACK); open_show(m, 'Bravo')
    m.act(MORE); m.pick('Select Episodes')
    expect(m.call(PSYMS['lvl_selecting'], count=1000) == 1, 'Show in Select mode')
    pull(m, [150, 200, 250, 300, 340])
    expect(m.call(PSYMS['lvl_selecting'], count=1000) == 1 and not m.has_kb(),
           'Show Select mode blocks pull-to-search')
    m.act(BACK)
    # Episode detail (LPL_EPISODE) and Library pages (Downloaded, Subscriptions, Saved) do not pull-to-search
    m.act(OPEN, m.row('Bravo 2'))
    pull(m, [150, 200, 250, 300, 340])
    expect(m.title() == 'Bravo 2' and not m.has_kb(),
           'Episode detail does not pull-to-search')
    m.act(BACK); m.act(BACK)
    for lib_row in ('Downloaded', 'Subscriptions', 'Saved'):
        m.act(OPEN, m.row(lib_row))
        pull(m, [150, 200, 250, 300, 340])
        expect(m.title() == lib_row and not m.has_kb(),
               f'{lib_row} does not pull-to-search ({m.title()!r})')
        m.act(BACK)
    m.destroy()

    # Show with 0 episodes does not pull-to-search
    def empty_ep_show(mm):
        mm.put(f'{ROOT}/empty/.show', b'M1PLUS-SHOW 1\ntitle=Empty Show\nfeed=https://e.example/rss\n')
        mm.put(f'{ROOT}/empty/.episodes', b'M1PLUS-EPISODES 1\n')
    m = machine(cards=empty_ep_show)
    open_show(m, 'Empty Show')
    pull(m, [150, 200, 250, 300, 340])
    expect(m.title() == 'Empty Show' and not m.has_kb(),
           'Show with 0 episodes does not pull-to-search')
    m.destroy()

    # 3. All Episodes page (LPL_ALLEPS): pull opens In-Show Search; Select mode blocks it
    def long_show(mm):
        card(mm)
        for i in range(O['PS_SHOW_MAX'] + 5):
            mm.put(f'{ROOT}/Alpha Show/t{i:02}.mp3', b'', T0 + i)
    m = machine(cards=long_show)
    open_show(m, 'Alpha Show')
    total = O['PS_SHOW_MAX'] + 7
    m.act(OPEN, m.row(f'See All ({total})'))
    pull(m, [150, 200, 250, 300, 340])
    expect(m.title() == 'Alpha Show' and m.has_kb() and m.call(PSYMS['lvkb_shown'], count=1000) == 1,
           f'All Episodes full pull opens In-Show Search ({m.title()!r})')
    m.act(BACK)
    expect(m.title() == 'Alpha Show' and not m.has_kb() and m.off() == 0,
           'Back from In-Show Search returns to All Episodes at top')
    m.act(MORE); m.pick('Select Episodes')
    pull(m, [150, 200, 250, 300, 340])
    expect(m.call(PSYMS['lvl_selecting'], count=1000) == 1 and not m.has_kb(),
           'All Episodes Select mode blocks pull-to-search')
    m.destroy()

    # 4. Discover (LPL_DISC) & Show Preview: Discover pulls to Directory Search; Show Preview does not pull-to-search
    m = machine(cls=PCN.NM)
    m.u.mem_map(WIN, 0x1000)
    m.jinit()
    m.dirs.add('/mnt/mmc')
    row1_id = PCD.oracle(PCD.SHOWS, 0)[1][0]
    m.curl_site = PCD.chart_site(**{
        PCD.LOOKUP + '1200361736&country=US': {'body': PCD.LOOKUP_DAILY},
        PCD.LOOKUP + f'{row1_id}&country=US': {'body': b'{"resultCount":1,"results":[{"collectionName":"No Feed"}]}'},
        PCD.FEED_DAILY: {'body': PCD.FEED_WSJ},
    })
    m.thread = None
    m.act(OPEN, m.row('Discover'))
    expect(m.thread is not None, 'Discover started chart fetch')
    if m.thread:
        PCN.work(m, m.thread)
        for _ in range(60): m.us += 25000; m.tick()
    expect(m.title() == 'Discover' and len(m.items()) == 25, f'Discover loaded 25 chart rows ({len(m.items())})')
    # Tapping a no-feed Discover row (PN_NOFEED) marks it Not available and restores pull-to-search
    m.thread = None
    m.act(OPEN, 1)
    if m.thread:
        PCN.work(m, m.thread)
        for _ in range(60): m.us += 25000; m.tick()
    expect(m.title() == 'Discover' and m.items()[1][1] == 'Not available',
           f'no-feed Discover row shows Not available ({m.items()[1]})')
    pull(m, [150, 200, 250, 300, 340])
    expect(m.title() == 'Apple Podcasts' and m.has_kb() and m.call(PSYMS['lvkb_shown'], count=1000) == 1,
           f'Discover pull-to-search still works after PN_NOFEED ({m.title()!r})')
    m.act(BACK)
    expect(m.title() == 'Discover' and not m.has_kb(), f'Back from Directory Search returns to Discover ({m.title()!r})')
    # Clearing m.search mid-pull (after lst.pull = 1) must not crash put_pull or trigger search on release
    m.point('down', 160, 150); m.tick()
    m.setword(PSYMS['lpc'] + 4 + 140, 0)   # lvl_model.search = NULL while lst.pull == 1
    for y in (200, 250, 300, 340): m.point('move', 160, y); m.tick(3)
    m.point('up', 160, 340)
    for _ in range(8): m.tick()
    m.settle()
    expect(m.title() == 'Discover' and not m.has_kb(), 'clearing m.search mid-pull neither crashes nor opens search')
    # Open Show Preview from chart row 0: pull must NOT open In-Show Search
    m.thread = None
    m.act(OPEN, 0)
    if m.thread:
        PCN.work(m, m.thread)
        for _ in range(60): m.us += 25000; m.tick()
    expect(m.pill() == 'Subscribe', f'opened Show Preview ({m.title()!r}, pill={m.pill()!r})')
    pull(m, [150, 200, 250, 300, 340])
    expect(m.pill() == 'Subscribe' and not m.has_kb(),
           'Show Preview does not pull-to-search')
    m.destroy()


def directory_back_tests(ctx):
    """Directory Search keeps its results over a result's preview, and when the preview fails."""
    expect = ctx.expect
    PCN, SE = sibling('pcnet'), sibling('pcsearch')
    feeds = [f'https://feeds.example/{n}' for n in ('one', 'two')]
    found = json.dumps({'resultCount': 2, 'results': [
        {'collectionName': f'Show {i}', 'artistName': 'A', 'feedUrl': f, 'collectionId': i + 1} for i, f in enumerate(feeds)]}).encode()
    bodies = {SE.SEARCH + 'news': found, feeds[0]: PCN.feed_bytes('wsj-3items.xml')}
    m = machine(cls=PCN.NM)
    m.u.mem_map(WIN, 0x1000)
    m.jinit()
    m.dirs.add('/mnt/mmc')
    m.curl_site = lambda url, o: {'body': bodies[url]} if url in bodies else {'rc': 6}

    def job():
        if m.thread: PCN.work(m, m.thread)
        m.thread = None
        for _ in range(60): m.us += 25000; m.tick()

    def rows(): return m.word_at(0), fn('pn_search_count')
    def fn(name): return m.call(PSYMS[name], count=100000)
    m.thread = None
    m.act(GLOBE)
    m.call(PSYMS['lvkb_set_text'], a0=m.cstr('news'), count=BIG)
    m.act(161)   # LVK_GO
    job()
    expect(rows() == (2, 2) and m.titles() == ['Show 0', 'Show 1'], f'the search shows its two results ({rows()})')
    m.act(OPEN, 0); job()
    expect(m.pill() == 'Subscribe', f'a result opens its preview ({m.title()!r}, {m.pill()!r})')
    m.act(BACK)
    expect(m.title() == 'Apple Podcasts' and rows() == (2, 2) and m.titles() == ['Show 0', 'Show 1'],
           f'Back shows the two results again ({m.title()!r}, {rows()})')
    m.act(OPEN, 1); job()
    expect(m.title() == 'Apple Podcasts' and rows() == (2, 2), f'a preview that fails leaves the results ({m.title()!r}, {rows()})')

    # An episode's cover in a preview goes by the episode, not by its place in the feed.
    asked, feed = [], bodies[feeds[0]]
    def site(url, o):
        if 'entity=podcastEpisode' not in url: return {'body': bodies[url]} if url in bodies else {'rc': 6}
        asked.append(url); return {'body': b'{"resultCount":0,"results":[]}'}
    m.curl_site = site
    def look(row):
        """The title, and the key its cover is kept under."""
        asked.clear(); m.act(OPEN, 0); job()
        m.act(OPEN, row)
        t, k = m.title(), m.call(PSYMS['lpc_cover_key'], count=100000)
        job(); job(); m.act(BACK); m.act(BACK)   # (the tick starts the look, the next one ends it)
        return t, k
    a, b = look(0), look(1)
    expect(a[1] and b[1] and a[1] != b[1] and len(asked) == 1, f'each episode of a preview has its key, and is looked for ({a}, {b}, {asked})')
    i = feed.index(b'<item'); j = feed.index(b'</item>') + 7
    new = re.sub(rb'<guid[^>]*>.*?</guid>', b'<guid>brand-new</guid>', re.sub(rb'<title>.*?</title>', b'<title>Brand New</title>', feed[i:j], flags=re.S), flags=re.S)
    new = re.sub(rb'<pubDate>.*?</pubDate>', b'<pubDate>Fri, 01 Jan 2027 00:00:00 GMT</pubDate>', new, flags=re.S)
    bodies[feeds[0]] = feed[:i] + new + feed[i:]
    c, d = look(0), look(1)
    expect(c[0] == 'Brand New' and c[1] not in (a[1], b[1]) and d == a, f'a new episode above moves no cover to another ({a}, {c}, {d})')
    bodies[feeds[0]] = re.sub(rb'<guid[^>]*>.*?</guid>', b'<guid>shared</guid>', feed)
    first, second = look(0), look(1)
    expect((first[0], second[0]) == (a[0], b[0]) and first[1] != second[1],
           f'preview rows with a shared guid open their own details and use distinct cover keys ({first}, {second})')
    prefix = b'https://example.org/' + b'x' * 128
    items = [b'<item><title>Part ' + n + b'</title><enclosure url="' + prefix + n + b'.mp3"/></item>' for n in (b'1', b'2')]
    bodies[feeds[0]] = b'<rss><channel><title>Long URLs</title>' + b''.join(items) + b'</channel></rss>'
    first, second = look(0), look(1)
    expect((first[0], second[0]) == ('Part 1', 'Part 2') and first[1] != second[1],
           f'guid-less episodes stay distinct when their enclosure URLs share the truncated prefix ({first}, {second})')
    k = feed.index(b'<title'); bodies[feeds[0]] = feed[:k] + feed[feed.index(b'</title>') + 8:]
    e = look(0)
    expect(e[0] == a[0] and e[1] and not asked, f'a feed without a title is named by its address: nothing is asked ({e}, {asked})')
    m.destroy()


SECTIONS = [shows_tests, level_tests, show_pill_tests, act_tests, cell_tests, sheet_tests, sort_tests, visit_tests, lib_tests, dl_tests, all_tests, fetch_tests, episode_tests, ep_cover_tests, refresh_tests, pin_tests, empty_tests, close_tests, regression_tests, delete_safety_tests, pull_search_tests, directory_back_tests]
