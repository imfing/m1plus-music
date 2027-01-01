"""The Radio page drawn by LVGL (patch/lvradio.c) over the engine of patch/radio.c, with the AWTK page it opens over itself (docs/modules/lvgl.md)."""
import os, struct
from PIL import Image
from harness import *   # noqa: F401,F403
L, R = sibling('lvgl'), sibling('radio')
XX = os.path.join(WORK, 'rootfs/release/assets/default/raw/images/xx')
WIN, BIG, H = L.WIN, L.BIG, L.H
MODEL = 4   # lrd.m: count at 0, title at 76, empty at 80, foot at 84 (patch/lvpage.h lvl_model)


class LVR(L.LVM, R.RM):
    def __init__(self): L.LVM.__init__(self, 0)

    def _hook(self, u, address, size, _):
        if self.handlers.get(address) != 'pal_one': return super()._hook(u, address, size, _)
        u.reg_write(UC_MIPS_REG_V0, 1); u.reg_write(UC_MIPS_REG_PC, u.reg_read(UC_MIPS_REG_RA))


def machine(view=None, favs=None, recent=None, files=()):
    m = R.page_machine(view=view, cls=LVR)
    m.nav_asset = None
    for p in os.listdir(XX):
        if p.startswith(('pod_ic_', 'pod_nav_', 'ah_nav_', 'pod_chev', 'nb_fade', 'sg_', 'rm_')) and p.endswith('.png'):
            with Image.open(os.path.join(XX, p)) as im: m.images[p[:-4]] = (*im.size, im.convert('RGBA').tobytes())
    if favs: m.put_text(R.FAVS, favs)
    if recent: m.put_text(R.RECENT, recent)
    for p, data in files: m.put_text(p, data)
    return m


def rest(m): m.settle(); m.tick(30); return m
def opened(**kw):
    m = machine(**kw)
    assert m.call(PSYMS['radio_open'], count=BIG) == 0
    return rest(m)


def word(m, off): return m.word(PSYMS['lrd'] + MODEL + off)
def title(m): return undo(m.read_cstr(word(m, 76)))
def caption(m): return undo(m.read_cstr(word(m, 80)))
def count(m): return word(m, 0)
def offset(m): return m.call(PSYMS['lvl_off'], count=1000)


def rows(m, subs=False):
    out = []
    for i in range(count(m)):
        p = m.alloc(24); m.u.mem_write(p, bytes(24)); m.call(word(m, 72), a0=i, a1=p, count=2000000)
        t, s = undo(m.read_cstr(m.word(p))), m.word(p + 4)
        out.append((t, undo(m.read_cstr(s))) if subs else t)
    return out


def tap(m, x, y): seen = m.tap_at(x, y); m.settle(); return seen
def row(m, i, h=52): return tap(m, 120, 50 + 60 + i * h + h // 2)
def back(m): return tap(m, 25, 25)
def more(m): return tap(m, 237, 25)
def pick(m, w): seen = L.pick(m, w); m.settle(); return seen
def windows(seen): return [c[1] for c in seen if c[0] == 'window_open']
def toasts(seen): return [c[1] for c in seen if c[0] == 'toast']


def visit_end(m):
    """The AWTK page's window goes; the LVGL page is in front again."""
    m.tick(2); fn, c = m.bound[(m.window, O['EVT_DESTROY'])]; m.call(fn, a0=c, count=BIG)
    m.top_main = WIN; rest(m)


def destroy(m):
    fn, c = m.bound[(WIN, O['EVT_DESTROY'])]; m.call(fn, a0=c, count=BIG)


def stations(n): return '#EXTM3U\n' + ''.join(f'#M1+:Germany\tMP3\t128\n#EXTINF:-1,Station {i:02d}\nhttp://s.example/{i}\n' for i in range(n))


def level_tests(ctx):
    """The root, each level and Back with its offset; the caption, the stations, a tap that plays."""
    expect = ctx.expect
    m = machine()
    seen = (m.call(PSYMS['radio_open'], count=BIG), list(m.calls))
    expect(seen[0] == 0 and windows(seen[1]) == ['m1plus_lvgl'], f'Radio opens in the LVGL window ({windows(seen[1])})')
    rest(m)
    expect(title(m) == 'Radio' and rows(m) == ['My Stations', 'Recently Played', 'Radio Browser'], f'the root ({rows(m)})')
    row(m, 0)
    expect(title(m) == 'My Stations' and count(m) == 0 and caption(m).startswith('Add stations from'), 'My Stations with nothing in it: the hint')
    back(m); row(m, 1); expect(title(m) == 'Recently Played' and caption(m) == 'No recently played stations', 'Recently Played, empty')
    back(m); row(m, 2)
    expect(title(m) == 'Radio Browser' and rows(m) == ['Top Stations', 'By Country', 'By Genre'] and undo(m.read_cstr(word(m, 84))) == 'Stations from radio-browser.info', 'Radio Browser with its credit')
    seen = back(m); expect(title(m) == 'Radio' and 'navigator_back' not in [c[0] for c in seen], 'Back: the root, the window stays')
    seen = back(m); expect(('navigator_back',) in seen, 'Back at the root closes')
    # a long list keeps its place, a tap plays
    m = opened(favs=stations(30)); row(m, 0)
    expect(rows(m, True)[0] == ('Station 00', 'Germany · MP3 128k') and count(m) == 30, 'the stations, their captions')
    m.point('down', 150, 380); m.tick()
    for y in range(360, 120, -40): m.point('move', 150, y); m.tick()
    m.tick(20); m.point('up', 150, 160); rest(m)
    off = offset(m); expect(off > 100, f'it scrolls ({off})')
    m.proc = []
    seen = tap(m, 150, 250)
    expect(m.call(PSYMS['lvp_on'], count=1000) == 1 and not windows(seen) and m.proc and m.proc[0][0] == 'start' and m.call(PSYMS['rd_state']) == R.ST['CONNECTING'], f'a tap plays and opens LVGL Radio Now Playing ({windows(seen)})')
    tap(m, 276, 328)
    expect(L.menu(m) == ['Remove from My Stations', 'Station Info'], f'Radio Now Playing "..." sheet ({L.menu(m)})')
    tap(m, 160, 100)   # close sheet
    tap(m, 160, 10)    # close Now Playing via grabber
    expect(m.call(PSYMS['lvp_on'], count=1000) == 0 and title(m) == 'My Stations' and offset(m) == off, f'back from it the list stands where it was ({offset(m)}, {off})')
    back(m); expect(rows(m)[0] == 'Now Playing', 'the root has the Now Playing row now')
    m.proc = []; seen = row(m, 0); expect(m.call(PSYMS['lvp_on'], count=1000) == 1 and not windows(seen) and not m.proc, 'it opens LVGL Radio Now Playing, starting nothing')
    m = opened(recent=stations(1)); seen = row(m, 0)
    expect(toasts(seen) == ['No radio is playing'] and not windows(seen), 'idle: a toast')


def directory_tests(ctx):
    """Countries, genres, Top Stations; a fetch that fails and is tried again, one left behind."""
    expect = ctx.expect
    m = opened(); row(m, 2); m.answer = R.COUNTRIES_CSV.encode(); sites = R.sites_of(m)
    row(m, 1); expect(caption(m) == 'Loading…' and title(m) == 'Radio Browser', 'By Country: Loading…')
    R.finish(m); rest(m)
    expect(title(m) == 'Countries' and rows(m) == ['Austria', 'France', 'The Gambia', 'Germany'], f'the countries A-Z, the empty one left out ({rows(m)})')
    heads = struct.unpack('<i', bytes(m.u.mem_read(PSYMS['lrd'] + MODEL + 20, 4)))[0]
    expect(heads == 3, f'in sections A, F, G ({heads})')
    m.answer = R.TOP_CSV.encode(); tap(m, 120, 50 + 60 + 24 + 26); R.finish(m); rest(m)
    expect(sites[-1].endswith('/csv/stations/bycountrycodeexact/AT?' + R.QUERY) and title(m) == 'Austria' and rows(m) == ['Alpha FM', 'Beta Radio'], f"a country's stations ({title(m)})")
    back(m); expect(title(m) == 'Countries' and count(m) == 4, 'Back: the countries')
    back(m); expect(title(m) == 'Radio Browser', 'Back: Radio Browser')
    m.answer = R.GENRES_CSV.encode(); row(m, 2); R.finish(m); rest(m)
    expect(title(m) == 'Genres' and rows(m, True) == [('pop', '6202 stations'), ('rock', '3158 stations')], f'the genres ({rows(m, True)})')
    back(m)
    m.answer = R.TOP_CSV.encode(); row(m, 0); R.finish(m); rest(m)
    expect(title(m) == 'Top Stations' and count(m) == 2 and sites[-1].endswith(R.PATH_TOP), 'Top Stations')
    back(m)
    # fails, then tried again
    m.wifi = 0; row(m, 0); expect(caption(m) == 'No Wi-Fi' and count(m) == 0, 'no Wi-Fi: the caption')
    m.wifi = 3; tap(m, 160, 250)
    expect(caption(m) == 'Loading…', f'a tap on it tries again ({caption(m)})')
    R.finish(m); rest(m); expect(count(m) == 2, 'and the stations come')
    back(m)
    # left behind
    row(m, 0); back(m)
    expect(title(m) == 'Radio Browser' and count(m) == 3, 'Back while loading: the level it covered')
    R.finish(m); m.tick(10); expect(title(m) == 'Radio Browser' and count(m) == 3, 'the answer is dropped')
    row(m, 0); destroy(m)
    expect(not m.word(PSYMS['lrd']), 'closed while loading')
    R.finish(m)


def view_tests(ctx):
    """List and grid with their file, the logos."""
    expect = ctx.expect
    m = opened(favs=stations(5)); row(m, 0)
    shape = lambda: word(m, 4)
    expect(shape() == 1, 'the list without a view file')
    more(m); expect(L.menu(m) == ['Edit', 'Add by URL', 'Import from Card', 'Grid', 'List'], f'the card ({L.menu(m)})')
    pick(m, 'Grid'); expect(shape() == 0 and m.fs[R.VIEW] == b'1\n', 'Grid, saved')
    more(m); pick(m, 'List'); expect(shape() == 1 and m.fs[R.VIEW] == b'0\n', 'List, saved')
    m = opened(); row(m, 2); m.answer = R.TOP_CSV.encode(); R.sites_of(m); row(m, 0); R.finish(m); rest(m)
    tap(m, 237, 25); expect(word(m, 4) == 0 and m.fs.get(R.VIEW) == b'1\n', f"a directory list's navbar toggle ({title(m)}, {word(m, 4)}, {m.fs.get(R.VIEW)})")
    # a logo: fetched for a row in view, then shown
    fav = 'https://l.example/a.png'
    m = opened(favs=f'#EXTM3U\n#M1+:DE\tMP3\t128\t{fav}\n#EXTINF:-1,Logo FM\nhttp://a.example/s\n')
    h = m.call(PSYMS['rd_logo_hash'], a0=m.buf(fav), count=100000); path = f'{R.RADIO_DIR}/.logos/{h:08x}.jpg'
    asked = []
    m.curl_site = lambda url, o: (asked.append(url), {'body': b'x'})[1]
    row(m, 0); m.thread = None; m.tick(60)
    expect(m.thread is not None, 'the logo worker starts')
    blank = m.px(20, 120)
    R.finish(m); m.call(PSYMS['rd_logo_cancel'], count=BIG)
    m.put(path, jpeg_header(192)); m.images['file://' + path] = (48, 48, bytes((10, 200, 30, 255)) * 48 * 48)
    back(m); row(m, 0); rest(m)
    expect(asked == [fav] and m.px(36, 140) == struct.unpack('<I', bytes((10, 200, 30, 255)))[0] != blank, f'the cached logo shows ({m.px(36, 140):x})')


def manage_tests(ctx):
    """Remove, Import from Card, Clear History; Edit, Add by URL, Search and radio_open_at in LVGL."""
    expect = ctx.expect
    m = opened(favs=stations(2), files=[(R.RADIO_DIR + '/mine.m3u', '#EXTM3U\n#EXTINF:-1,Mine\nhttp://mine.example/s\n')]); row(m, 0)
    more(m); seen = pick(m, 'Import from Card'); expect(toasts(seen) == ['Added 1 station'] and rows(m)[-1] == 'Mine', f'Import from Card ({toasts(seen)}, {rows(m)})')
    m.point('down', 150, 142); m.tick(45); m.point('up', 150, 142); m.settle()
    expect(L.menu(m) == ['Remove from My Stations'], f'a held station: its sheet ({L.menu(m)})')
    pick(m, 'Remove from My Stations'); expect(rows(m) == ['Station 01', 'Mine'] and b'Station 00' not in m.fs[R.FAVS], f'removed ({rows(m)})')
    m = opened(recent=stations(2)); row(m, 2)
    expect(rows(m) == ['Station 00', 'Station 01'], 'Recently Played')
    more(m); expect(L.menu(m) == ['Grid', 'List', 'Clear History'], f'its card ({L.menu(m)})')
    m.u.mem_map(L.WIN, 0x1000); m.confirm_yes = False
    seen = pick(m, 'Clear History'); expect([c[1] for c in seen if c[0] == 'confirm'] == ['Clear Recently Played?'] and count(m) == 2, 'Cancel keeps Recently Played')
    more(m); m.confirm_yes = True
    seen = pick(m, 'Clear History'); expect(toasts(seen) == ['Cleared Recently Played'] and count(m) == 0, 'Clear History')
    # Edit mode (in LVGL, no AWTK window): mark first row, delete it, Done exits
    m = opened(favs=stations(3)); row(m, 0); more(m); seen = pick(m, 'Edit')
    expect('m1plus_radio' not in windows(seen) and m.call(PSYMS['lvl_selecting'], count=1000) == 1, f'Edit in LVGL ({windows(seen)})')
    row(m, 0, h=64)
    m.u.mem_map(L.WIN, 0x1000); m.confirm_yes = True
    tap(m, 160, 424)
    expect(rows(m) == ['Station 01', 'Station 02'], f'Edit delete removes marked station ({rows(m)})')
    back(m)
    expect(m.call(PSYMS['lvl_selecting'], count=1000) == 0 and title(m) == 'My Stations', 'Done exits Edit mode')
    # Add by URL (in LVGL, two-row form + LVGL keyboard)
    more(m); seen = pick(m, 'Add by URL')
    expect('m1plus_radio' not in windows(seen) and title(m) == 'Add by URL', f'Add by URL in LVGL ({title(m)})')
    m.call(PSYMS['lvkb_set_text'], a0=m.buf('http://new.example/s'), count=BIG)
    m.call(PSYMS['lrd_act'], a0=160, a1=0, count=BIG)   # LVK_CHANGE enables Next
    m.call(PSYMS['lrd_act'], a0=161, a1=0, count=BIG); m.settle()   # LVK_GO -> step 2 (Station Name)
    m.call(PSYMS['lvkb_set_text'], a0=m.buf('New One'), count=BIG)
    m.call(PSYMS['lrd_act'], a0=160, a1=0, count=BIG)
    seen = m.call(PSYMS['lrd_act'], a0=161, a1=0, count=BIG); m.settle()
    expect(title(m) == 'My Stations' and rows(m)[-1] == 'New One', f'Add by URL saves and returns ({title(m)}, {rows(m)})')
    more(m); pick(m, 'Add by URL'); back(m)
    expect(title(m) == 'My Stations', 'Back on Add by URL returns to My Stations')
    # Search Stations (in LVGL with embedded LVGL keyboard)
    back(m); row(m, 2); seen = tap(m, 237, 25)
    expect('m1plus_radio' not in windows(seen) and title(m) == 'Search Stations' and m.call(PSYMS['lvkb_shown'], count=1000) == 1, f'Search in LVGL ({title(m)})')
    m.answer = R.TOP_CSV.encode(); sites = R.sites_of(m)
    m.call(PSYMS['lvkb_set_text'], a0=m.buf('jazz'), count=BIG)
    m.call(PSYMS['lrd_act'], a0=161, a1=0, count=BIG); R.finish(m); rest(m)
    expect(title(m) == 'Search Stations' and count(m) == 2 and rows(m) == ['Alpha FM', 'Beta Radio'] and '/byname/jazz?' in sites[-1], f'Search results in LVGL ({count(m)}, {rows(m)}, {sites})')
    back(m)
    expect(title(m) == 'Radio Browser', f'Back from Search returns to Radio Browser ({title(m)})')
    # Control Center shortcut radio_open_at stays in LVGL (uncovers and jumps to Search)
    m.calls.clear()
    expect(m.call(PSYMS['radio_open_at'], a0=2, count=BIG) == 0 and 'm1plus_radio' not in windows(m.calls), 'radio_open_at stays in LVGL')
    m.tick(5); m.settle()
    expect(title(m) == 'Search Stations', f'radio_open_at(RD_AT_SEARCH) lands on Search ({title(m)})')
    destroy(m)
    # radio_open_at when closed opens LVGL directly on My Stations
    m = machine(favs=stations(2))
    expect(m.call(PSYMS['radio_open_at'], a0=0, count=BIG) == 0 and 'm1plus_lvgl' in windows(m.calls) and 'm1plus_radio' not in windows(m.calls), 'radio_open_at opens LVGL directly')
    rest(m); expect(title(m) == 'My Stations' and rows(m) == ['Station 00', 'Station 01'], f'radio_open_at(RD_AT_MY) ({title(m)}, {rows(m)})')
    destroy(m)


def close_tests(ctx):
    """Every block freed.""""""Light Mode; every block freed."""
    expect = ctx.expect
    m = opened(view=b'1\n', favs=stations(20)); row(m, 0); held = m.word(PSYMS['lvh'] + 12)
    destroy(m)
    expect(held not in m.bitmaps and not m.owned, f'every block is freed ({list(m.owned.values())})')


def open_cc_and_dismiss(m):
    """Open LVGL Control Center overlay over Radio, then dismiss it and wake Radio."""
    cc_win = m.alloc(0x80)
    m.u.mem_write(cc_win, bytes(0x80))
    m.setword(cc_win + 8, 320)
    m.setword(cc_win + 12, 450)
    m.windows['m1plus_lvgl'] = cc_win
    r = m.call(PSYMS['pd_open_dialog'], a0=m.cstr('dialog/dropdown_dialog'), count=BIG)
    m.top_main = cc_win
    m.settle()
    cc_up = m.call(PSYMS['lvcc_is_open'], count=100000)
    m.call(PSYMS['lvh_on_destroy'], a0=cc_win, a1=0, count=20000000)
    m.window = m.top_main = WIN
    m.tick(3)
    m.settle()
    return r, cc_up


def kb_text(m): return undo(m.read_cstr(m.call(PSYMS['lvkb_text'], count=10000)))


def regression_tests(ctx):
    """Keyboard text and visibility preserved across Control Center park/wake in Add by URL and Search Stations."""
    expect = ctx.expect
    m = opened(favs=stations(2))
    # 1. Add by URL step 0 (Stream URL) + Next enabled state after wake
    row(m, 0); more(m); pick(m, 'Add by URL')
    expect(title(m) == 'Add by URL', 'entered Add by URL')
    m.call(PSYMS['lvkb_set_text'], a0=m.buf('http://stream.example/live'), count=BIG)
    m.call(PSYMS['lrd_act'], a0=160, a1=0, count=BIG)   # LVK_CHANGE
    r, cc_up = open_cc_and_dismiss(m)
    expect(r == 0 and cc_up == 1 and kb_text(m) == 'http://stream.example/live' and m.call(PSYMS['lvkb_shown'], count=1000) == 1,
           f'Add by URL step 0 preserved across CC ({r}, {cc_up}, {kb_text(m)!r})')
    # Next (LVK_GO) still works -> step 1 (Station Name)
    m.call(PSYMS['lrd_act'], a0=161, a1=0, count=BIG); m.settle()
    m.call(PSYMS['lvkb_set_text'], a0=m.buf('My Jazz FM'), count=BIG)
    m.call(PSYMS['lrd_act'], a0=160, a1=0, count=BIG)
    r, cc_up = open_cc_and_dismiss(m)
    expect(r == 0 and cc_up == 1 and kb_text(m) == 'My Jazz FM' and m.call(PSYMS['lvkb_shown'], count=1000) == 1,
           f'Add by URL step 1 preserved across CC ({r}, {cc_up}, {kb_text(m)!r})')
    back(m)
    # 2. Search Stations: keyboard text + visibility (both shown and hidden) preserved across CC
    back(m); row(m, 2); tap(m, 237, 25)
    expect(title(m) == 'Search Stations', 'entered Search Stations')
    m.call(PSYMS['lvkb_set_text'], a0=m.buf('ambient'), count=BIG)
    r, cc_up = open_cc_and_dismiss(m)
    expect(r == 0 and cc_up == 1 and kb_text(m) == 'ambient' and m.call(PSYMS['lvkb_shown'], count=1000) == 1,
           f'Search Stations text + shown preserved across CC ({r}, {cc_up}, {kb_text(m)!r})')
    m.call(PSYMS['lvkb_show'], a0=0, count=10000); m.settle()
    r, cc_up = open_cc_and_dismiss(m)
    expect(r == 0 and cc_up == 1 and kb_text(m) == 'ambient' and m.call(PSYMS['lvkb_shown'], count=1000) == 0,
           f'Search Stations text + hidden kb preserved across CC ({kb_text(m)!r}, shown={m.call(PSYMS["lvkb_shown"], count=1000)})')
    destroy(m)

    # 3. Removing a favorite from LVGL Radio Now Playing immediately updates My Stations when closed
    m = opened(favs=stations(3)); row(m, 0)
    expect(rows(m) == ['Station 00', 'Station 01', 'Station 02'], f'initial My Stations ({rows(m)})')
    tap(m, 150, 142)   # play Station 00 -> opens LVGL Radio Now Playing
    expect(m.call(PSYMS['lvp_on'], count=1000) == 1, 'Radio Now Playing opened')
    tap(m, 276, 328)   # "..." sheet
    expect(L.menu(m) == ['Remove from My Stations', 'Station Info'], f'Now Playing sheet ({L.menu(m)})')
    pick(m, 'Remove from My Stations')
    expect(b'Station 00' not in m.fs[R.FAVS], 'favorite removed from favourites.m3u')
    tap(m, 160, 10)    # close Now Playing via grabber
    m.tick(5); m.settle()
    expect(m.call(PSYMS['lvp_on'], count=1000) == 0 and title(m) == 'My Stations' and rows(m) == ['Station 01', 'Station 02'],
           f'My Stations list updates immediately after removing favorite ({rows(m)})')
    destroy(m)

    # 4. Switching stations in Radio Now Playing updates ambient background and thumbnail (no stale cover/ambient)
    fav_r, fav_b = 'https://l.example/red.png', 'https://l.example/blue.png'
    favs_3 = (
        f'#EXTM3U\n'
        f'#M1+:DE\tMP3\t128\t{fav_r}\n#EXTINF:-1,Red FM\nhttp://r.example/s\n'
        f'#M1+:DE\tMP3\t128\t{fav_b}\n#EXTINF:-1,Blue FM\nhttp://b.example/s\n'
        f'#M1+:DE\tMP3\t128\n#EXTINF:-1,Plain FM\nhttp://p.example/s\n'
    )
    m = opened(favs=favs_3)
    hr = m.call(PSYMS['rd_logo_hash'], a0=m.buf(fav_r), count=100000)
    hb = m.call(PSYMS['rd_logo_hash'], a0=m.buf(fav_b), count=100000)
    pr, pb = f'{R.RADIO_DIR}/.logos/{hr:08x}.jpg', f'{R.RADIO_DIR}/.logos/{hb:08x}.jpg'
    m.put(pr, jpeg_header(192)); m.put(pb, jpeg_header(192))
    # Bright saturated logos so ambient & thumb clearly distinguish red vs blue vs neutral grey
    m.images['file://' + pr] = (192, 192, bytes((230, 30, 30, 255)) * 192 * 192)
    m.images['file://' + pb] = (192, 192, bytes((30, 30, 230, 255)) * 192 * 192)
    row(m, 0)
    tap(m, 150, 142); m.tick(40); m.settle()
    def thumb_mid():
        return struct.unpack('<I', bytes(m.u.mem_read(PSYMS['lvn_thumb'] + (22 * 44 + 22) * 4, 4)))[0]
    amb_r, th_r = m.call(PSYMS['lvn_top'], count=10000), thumb_mid()
    # Radio Now Playing has center Stop/Play only: tapping left/right prev/next slots does NOT switch stations
    tap(m, 94, 420); tap(m, 226, 420); m.tick(20); m.settle()
    expect(m.call(PSYMS['rd_at'], count=10000) == 0, 'Radio Now Playing has no prev/next buttons')
    # Dismiss Now Playing, tap Blue FM in the list, reopen Now Playing -> updates ambient & thumb
    tap(m, 160, 10); m.tick(30); m.settle()
    row(m, 1); m.tick(10)
    tap(m, 290, 25); m.tick(40); m.settle()
    amb_b, th_b = m.call(PSYMS['lvn_top'], count=10000), thumb_mid()
    expect(amb_r != amb_b and th_r != th_b and (amb_b & 0xff) > (amb_b >> 16 & 0xff),
           f'switching to Blue FM updates ambient & thumb (red amb={amb_r:#x} th={th_r:#x} -> blue amb={amb_b:#x} th={th_b:#x})')
    # Dismiss Now Playing, tap Plain FM (no favicon -> neutral glyph card), reopen Now Playing
    tap(m, 160, 10); m.tick(30); m.settle()
    row(m, 2); m.tick(10)
    tap(m, 290, 25); m.tick(40); m.settle()
    amb_p, th_p = m.call(PSYMS['lvn_top'], count=10000), thumb_mid()
    expect(amb_p != amb_b and th_p != th_b,
           f'switching to glyph station updates ambient & thumb (blue amb={amb_b:#x} -> plain amb={amb_p:#x}, th={th_p:#x})')
    destroy(m)


SECTIONS = [level_tests, directory_tests, view_tests, manage_tests, close_tests, regression_tests]
