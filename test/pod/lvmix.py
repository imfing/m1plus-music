"""The Daily Mix page drawn by LVGL (patch/lvmix.c, patch/lvgl/lvlist.c LVL_ART), opened from LVGL Home with the real modules under it (docs/modules/lvgl.md "Daily Mix")."""
import os
from PIL import Image
from harness import *   # noqa: F401,F403
H = sibling('lvhome')
L = H.L
globals().update({k: v for k, v in vars(L).items() if k in ('WIN', 'BIG', 'W', 'colour', 'menu', 'pick', 'qpaths')})
DMT = H.DMT
OVER, THIRD = 0x24310000, 0x24320000
N = 12
PATHS = [f'/mnt/mmc/m/{i}/1.flac' for i in range(N)]
ROWS, ROW, BTN = O['DP_ROWS_Y'], O['LIST_ROW_H'], O['DP_BTN_Y'] + 22
PLAY, SHUFFLE, ADD = (160, BTN), (54, BTN), (266, BTN)


class LMX(H.LVH):
    """LVGL Home with a mix of the library's first N songs, then its card tapped."""
    def __init__(self, open_=True, **kw):
        self.log = []
        files = {DMT.MIX: DMT.mix_file(paths=PATHS), **kw.pop('files', {})}
        super().__init__(pins=0, recent=0, files=files, **kw)
        for p in PATHS: self.present.add(p)
        self.class_lists[O['CLASS_ALL_SONGS']] = [self.record(album=t, artist=a, path=PATHS[i], title=f'Song {i}', name='1.flac', rid=i + 1) for i, (a, t) in enumerate(self.titles[:N])]
        self.windows['m1plus_lvgl'], self.wall = OVER, DMT.WALL
        for n in os.listdir(H.XX):
            if n.startswith(('ah_', 'dp_')) and n.endswith('.png'):
                with Image.open(os.path.join(H.XX, n)) as im: self.images[n[:-4]] = (*im.size, im.convert('RGBA').tobytes())
        for n in ('m1_bar_tint', 'm1_bar_under', 'pod_set_in_order_for_queue', 'pod_set_mode_for_queue', 'rowmenu_song_next'): self.watch[PSYMS[n]] = n
        if open_: self.page()

    def tick(self, n=1, us=16000):
        for _ in range(n): super().tick(us=us); self.log += self.calls

    def page(self):
        self.calls = []
        self.call(PSYMS['dailymix_home_tap'], a0=0, count=BIG)
        self.opening = list(self.calls)
        self.top_main = OVER
        self.settle(); self.tick(20)
        self.settled = list(self.log)
        self.log = []

    def shut(self):
        fn, cx = self.bound[(OVER, O['EVT_DESTROY'])]
        self.call(fn, a0=cx, a1=0, count=BIG); self.top_main = WIN

    def hold(self, y, x=150):
        self.point('down', x, y); self.tick(3); self.tick(us=700000); self.tick(3)
        self.point('up', x, y); self.settle()

    def off(self): return self.call(PSYMS['lvl_off'], count=1000)
    def y(self, i): return ROWS + i * ROW + ROW // 2 - self.off()

    def scrolled(self):
        """Up past the head, so that the first rows are in view."""
        self.drag(330, 80, 8, x=300, hold=10); self.settle(); self.tick(80)
        return self

    def queue(self): return [self.read_cstr(self.word(r + O['REC_PATH'])) for r in self.played[0]] if self.played else []


def windows(calls): return [c[1] for c in calls if c[0] == 'window_open']



def open_tests(ctx):
    """It opens in the AWTK page's place and draws its head and rows."""
    expect = ctx.expect
    m = LMX()
    expect(windows(m.opening) == ['m1plus_lvgl'], f'the card opens the LVGL window alone ({windows(m.opening)})')
    ground = m.px(2, 340)
    expect(ground != 0xff000000 and m.px(2, 178) == ground and m.px(160, 180) == ground, f"the page is on the art's tint ({ground:08x})")
    expect(m.px(160, 60) != ground and m.px(160, 1) != 0xff000000, 'the art is from the top row, without a navbar')
    # Daily Mix status bar uses the seamless 320x30 top-darkened blob strip (same treatment as Artist page, no seam)
    under = [c for c in m.opening + m.settled if c[0] == 'm1_bar_under']
    expect(bool(under), f'Daily Mix registers seamless m1_bar_under strip ({under})')
    # Light Mode: Daily Mix back button uses the same white Liquid Glass disc as every other page (x=8..50, y=4..46)
    ml = LMX(files={'/mnt/data/m1plus/appearance-background': b'2\n'})
    btn = ml.px(20, 12)
    expect((btn & 255) >= 220 and (btn >> 8 & 255) >= 220 and (btn >> 16 & 255) >= 220,
           f'Light Daily Mix back button uses white Liquid Glass disc ({btn:#010x})')
    expect(m.px(36, m.y(0)) == colour(0), f'the first row has its cover ({m.px(36, m.y(0)):08x})')
    seen = [c for c in m.opening if c[0] == 'toolsQueryDbTable' and 'fileurl in' in c[2]]
    expect(len(seen) == 1, "one query of the mix's songs")
    m.calls = []; seen = []
    for _ in range(20): m.tick(); seen += m.calls
    expect(not [c for c in seen if c[0] == 'm1_bar_tint'] and not m.areas, 'at rest nothing is drawn and the status bar is not said again')
    still = m.frame()
    m.wall = DMT.MADE + 30   # ("just now": another length, as the test's glyphs are blocks)
    m.tick(us=1100000); m.tick(2)
    expect(m.frame() != still, 'the Updated line follows the clock')
    m.scrolled()
    expect(m.off() > 150 and [m.px(36, m.y(i)) for i in range(3)] == [colour(i) for i in range(3)], f'scrolled, a row a song ({m.off()})')
    expect(m.call(PSYMS['lvl_bar_gen'], count=10000) > 0, 'scrolled Daily Mix updates progressive blur status bar strip')
    # pulled down past the top the art grows
    m = LMX(); at = m.px(160, 200)
    m.point('down', 150, 100); m.tick()
    for y in range(120, 420, 20): m.point('move', 150, y); m.tick()
    expect(m.px(160, 200) != at, 'pulled, the art grows into the gap')
    # Light Mode: Home Daily Mix card AND inside Daily Mix page both use bright pastel art + soft pastel ground
    ml = LMX(open_=False, files={DMT.MIX: DMT.mix_file(paths=PATHS), '/mnt/data/m1plus/appearance-background': b'2\n'})
    ch = lambda c: [c >> s & 255 for s in (0, 8, 16)]
    ml.drag(330, 80, 6); ml.settle(); ml.tick(40)
    card_px = ch(ml.px(160, 260))
    expect(min(card_px) >= 130 and max(card_px) - min(card_px) > 10,
           f'Light Home Daily Mix card uses bright pastel art ({card_px})')
    ml.page()
    ltitle, lg, la, ltop = ml.px(2, 178), ml.px(2, 340), ml.px(160, 60), ml.px(160, 1)
    expect(min(ch(ltitle)) >= 140 and min(ch(lg)) >= 185 and lg != 0xffffffff and sum(ch(lg)) > sum(ch(ltitle))
           and min(ch(la)) >= 130 and min(ch(ltop)) >= 130,
           f'Light Daily Mix eases from richer title ground to lighter list ground ({ch(ltop)}, {ch(la)}, {ch(ltitle)}, {ch(lg)})')
    # Scrolled Light Daily Mix smoothly transitions top bar toward list ground
    ml.scrolled()
    expect(ml.off() > 150 and ml.call(PSYMS['lvl_bar_gen'], count=10000) > 0,
           'scrolled Light Daily Mix updates progressive blur status bar toward page ground')
    # Tapping the Daily Mix card on Home opens Daily Mix with the standard page slide (no cover morph)
    mm = LMX(open_=False)
    mm.drag(330, 80, 6); mm.settle(); mm.tick(40)
    mm.tap_at(160, 260)
    mm.top_main = OVER
    expect(mm.call(PSYMS['lvu_morphed'], count=10000) == 0,
           'tapping Home Daily Mix card uses standard slide-in without cover morph')
    m.point('up', 150, 410); m.settle(); expect(m.px(160, 200) == at and not m.off(), 'and comes back')


def play_tests(ctx):
    """A row, Play and Shuffle: the mix as the queue, Now Playing over the page."""
    expect = ctx.expect
    did = lambda m, n: [c for c in m.log if c[0] == n]
    m = LMX().scrolled(); m.tap_at(150, m.y(2)); m.settle()
    expect(m.played and m.played[1] == 2 and m.queue() == PATHS, f'a tap plays the mix from that song ({m.played and m.played[1]}, {len(m.queue())})')
    expect(m.call(PSYMS['lvp_on'], count=1000) and not did(m, 'pod_set_in_order_for_queue'), 'Now Playing opens over the page, the play mode kept')
    m = LMX(); m.tap_at(*PLAY); m.settle()
    expect(m.played and m.played[1] == 0 and m.queue() == PATHS and did(m, 'pod_set_in_order_for_queue'), 'Play: in order from the first')
    m = LMX(); m.tap_at(*SHUFFLE); m.settle()
    expect(m.played and sorted(m.queue()) == sorted(PATHS) and did(m, 'pod_set_mode_for_queue'), 'Shuffle: the mix in Shuffle mode')
    m = LMX().scrolled(); m.present.discard(PATHS[2]); m.tap_at(150, m.y(2)); m.settle()
    expect(not m.played and not m.call(PSYMS['lvp_on'], count=1000) and did(m, 'toast'), 'a file that is gone starts nothing and says so')


def add_tests(ctx):
    """The Add disc saves the mix once and shows a check."""
    expect = ctx.expect
    m = LMX(); plus = m.frame()
    m.tap_at(*ADD); m.settle()
    made = [c for c in m.log if c[0] == 'createPlayListItem']
    added = [c for c in m.log if c[0] == 'addPlayList']
    expect(len(made) == 1 and len(added) == N, f'a playlist of the {N} songs ({len(made)}, {len(added)})')
    m.tick(10); check = m.frame()
    expect(check != plus, 'the disc is a check')
    m.log = []; m.tap_at(*ADD); m.settle()
    expect([c for c in m.log if c[0] == 'toast'] and not [c for c in m.log if c[0] == 'createPlayListItem'], 'another tap only says it exists')


def sheet_tests(ctx):
    """A held row has the song sheet; a swipe queues it."""
    expect = ctx.expect
    m = LMX().scrolled(); m.hold(m.y(1))
    expect('Play Next' in menu(m) and not m.played, f'the sheet ({menu(m)})')
    pick(m, 'Play Next'); m.tick(3); m.settle()
    expect(not menu(m), 'its row closes it')
    m = LMX().scrolled()
    m.contact([100, 140, 200, 260], [m.y(1)] * 4); m.settle()
    expect([c for c in m.log if c[0] == 'rowmenu_song_next'] and not m.played, 'a swipe to the right is Play Next')


def park_tests(ctx):
    """Another LVGL page over it, and back."""
    expect = ctx.expect
    m = LMX(); m.drag(150, 340, 6, hold=10); m.settle(); m.tick(80); still = m.frame()
    m.windows['m1plus_lvgl'] = THIRD
    expect(m.call(PSYMS['lvradio_open'], count=BIG) == 0, 'a page opens over it'); m.top_main = THIRD; m.tick(40)
    fn, cx = m.bound[(THIRD, O['EVT_DESTROY'])]; m.call(fn, a0=cx, a1=0, count=BIG); m.top_main = OVER
    m.tick(30); m.settle()
    expect(m.frame() == still, 'and it stands where it was')


def close_tests(ctx):
    """The fallback and the end."""
    expect = ctx.expect
    m = LMX(); held = lambda: (len(m.owned), len(m.bitmaps))
    def again(): m.shut(); m.tick(40); m.settle(); return held()
    once = again(); m.windows['m1plus_lvgl'] = OVER; m.page(); up = held()
    expect(again() == once and up[1] > once[1], f'closed, every block and bitmap of the page is freed ({up} {held()} {once})')
    m = LMX(); m.tap_at(30, 30)
    expect([c for c in m.calls if c[0] == 'navigator_back'] or [c for c in m.log if c[0] == 'navigator_back'], 'the disc at the top left goes back')
    m = LMX(open_=False); m.handlers[PSYMS['lvu_open']] = 'refused'; m.page()
    expect(windows(m.opening) == ['m1plus_lvgl'], f'LVGL that cannot start: nothing else opens ({windows(m.opening)})')
    said = lambda: [c[1] for c in m.opening if c[0] == 'toast']
    expect(not said(), f'... and nothing is said ({said()})')
    m = LMX(open_=False); m.present -= set(PATHS); m.page()
    expect(len(said()) == 1, f'no song of the mix left on the card: the usual message ({said()} {windows(m.opening)})')


SECTIONS = [open_tests, play_tests, add_tests, sheet_tests, park_tests, close_tests]
