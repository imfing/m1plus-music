"""The track rows' sheet (patch/rowmenu.c, docs/modules/rowmenu.md) on a window with its widgets, driven by its own calls: the asset, the bind and the "..." bitmap, the rows a song has, their
taps (Play Next / After through upnext_add with a one-row copy, Add to Playlist, Favorite, Get Info, Pin Song, Remove from Playlist), a source's row, and a sheet of a page's own rows.
upnext_add and songinfo_open are trapped (test/pod/upnext.py, test/pod/songinfo.py)."""
import io, os, struct
from harness import *   # noqa: F401,F403  (test/patch.py initialises the harness before loading a module)

HERE = os.path.dirname(os.path.abspath(__file__))


SG = sibling('songs')

ROW, MORE_W, DOTS = O['LIST_ROW_H'], O['RM_MORE_W'], O['RM_DOTS_PX']
RIGHT, RIGHT_RAIL, INK_X, INK_GAP, LONG_MS = O['RM_MORE_RIGHT'], O['RM_MORE_RIGHT_RAIL'], O['RM_INK_X'], O['RM_INK_GAP'], O['RM_LONG_MS']
PLROW = O['PM_ROW_H']
CARD_H = 6 * PLROW
ASSET_ROWS = O['RM_ROWS']                              # the asset's seven rows (Remove from Playlist last), 350 px from window y 100; the payload sizes the card to the rows a row has
ASSET_H = ASSET_ROWS * PLROW
CARD_Y = 450 - CARD_H                                   # the sheet sits on the window's foot (window y 150..450; a row without Pin Song: five rows, 200..450)
LABEL_W = 320 - pod_ui.RM_TEXT_X - pod_ui.RM_TEXT_R    # 250: Now Playing's More sheet's label box (48..298)
PLACED = [(0, 150), (320, 300)]   # the card at the foot, six rows high (what rm_layout does for a song of the card)
TRACK6 = {'rm_item5': 0, 'rm_item2': 50, 'rm_item3': 100, 'rm_item4': 150, 'rm_hair0': 200, 'rm_item0': 200, 'rm_item1': 250}   # a song of the card: Pin Song, Add to Playlist, Favorite, Get Info | Play Next, Play After
EN = ('Play Next', 'Play After', 'Add to Playlist', 'Favorite', 'Get Info', 'Pin Song', 'Remove from Playlist')
WIDGETS = ('rm_scrim', 'rm_card', 'rm_item0', 'rm_item1', 'rm_item2', 'rm_item3', 'rm_item4', 'rm_item5', 'rm_item6', 'rm_label0', 'rm_label1', 'rm_label2', 'rm_label3', 'rm_label4', 'rm_label5', 'rm_label6', 'rm_icon0', 'rm_icon1', 'rm_icon2', 'rm_icon3', 'rm_icon4', 'rm_icon5', 'rm_icon6', 'rm_hair0', 'rm_hair1')
ADDED, STARTED, EMPTY, STREAM, FOLDER, PODCAST, MISSING, FULL, MEMORY, DLNA = 1, 2, -1, -2, -3, -4, -5, -6, -7, -8
TOASTS = {STREAM: 'Not available while streaming', FOLDER: 'Not available for folder playback', PODCAST: 'Not available for podcasts', MISSING: 'Storage unavailable', FULL: 'Queue is full',
          MEMORY: 'Not enough memory', DLNA: 'Not available while DLNA is on', EMPTY: 'Adding Failed'}


class Trap:
    """upnext_add (the rows deque as it is at the call, `after`, the status the test wants) and picker_open (class, count, the marks) answered by the test; each recorded in calls and
    in up_calls / pk_calls."""
    up_ret, pk_ret = ADDED, -1

    def trap_setup(self):
        self.up_calls, self.pk_calls, self.si_calls = [], [], []
        self.handlers[PSYMS['songinfo_open']] = 'songinfo_open'
        self.up_ret, self.pk_ret = ADDED, -1
        self.handlers[PSYMS['upnext_add']] = 'upnext_add'
        self.handlers[PSYMS['picker_open']] = 'picker_open'
        self.strings['msg_addfailed'] = 'Adding Failed'

    def _hook(self, u, address, size, _):
        name = self.handlers.get(address)
        if name not in ('upnext_add', 'picker_open', 'songinfo_open'): return super()._hook(u, address, size, _)
        a0, a1, a2 = (u.reg_read(r) for r in (UC_MIPS_REG_A0, UC_MIPS_REG_A1, UC_MIPS_REG_A2))
        if name == 'songinfo_open':
            self.si_calls.append(a0); self.calls.append(('songinfo_open', a0)); ret = 0
        elif name == 'upnext_add':
            rows = list(self.deques.get(a0, []))
            self.up_calls.append((rows, a1)); self.calls.append(('upnext_add', a1, len(rows))); ret = self.up_ret
        else:
            self.pk_calls.append((a0, a1, bytes(self.u.mem_read(a2, (a1 + 7) // 8)))); self.calls.append(('picker_open', a0, a1)); ret = self.pk_ret
        u.reg_write(UC_MIPS_REG_V0, ret & 0xffffffff); u.reg_write(UC_MIPS_REG_PC, u.reg_read(UC_MIPS_REG_RA))


def dots_pixels():
    """The asset's rm_dots as the harness' decoder gives it: opaque pixels, the red channel the coverage (cc_decode flattens the image over black)."""
    return b''.join(struct.pack('<4B', c, c, c, 255) for y in range(DOTS) for x in range(DOTS) for c in [(x * 11 + y * 7) % 250 + 3])


def with_menu(m, cls, texts=EN):
    """The machine gets the asset's widgets of the menu and the "..." image; cls is Trap's class on top of the machine's own."""
    m.__class__ = type('RM' + type(m).__name__, (Trap, type(m)), {})
    m.trap_setup()
    for n in WIDGETS: Machine.widget(m, n)
    m.images['rm_dots'] = (DOTS, DOTS, dots_pixels())
    for i, t in enumerate(texts): m.wtext[m.widgets[f'rm_label{i}']] = t.encode('utf-8').decode('latin-1')
    return m


SY0 = 30   # the status bar's height
LETTERS = ['Alpha', 'Bravo', 'Charlie', 'Delta', 'Echo', 'Foxtrot', 'Golf', 'Hotel', 'India', 'Juliet']
LS_DL_NONE, LS_DL_WAIT, LS_DL_ACTIVE, LS_DL_DONE, LS_DL_FAILED = range(5)
ACT_DOWNLOAD, ACT_DELETE_DL, ACT_FAVORITE, ACT_CANCEL_DL, ACT_UNFAVORITE = 1, 2, 3, 4, 5


class Page:
    """The page's own callbacks, recorded in cb_calls: (name, the row or the record, the act)."""
    def _hook(self, u, address, size, _):
        name = self.handlers.get(address)
        if name not in ('page_add', 'page_remove', 'page_row'): return super()._hook(u, address, size, _)
        a0, a1 = u.reg_read(UC_MIPS_REG_A0), u.reg_read(UC_MIPS_REG_A1)
        self.cb_calls.append((name, a0, a1) if name == 'page_row' else (name, a0)); self.calls.append((name, a0))
        u.reg_write(UC_MIPS_REG_PC, u.reg_read(UC_MIPS_REG_RA))


class Sheet:
    """A window with the sheet's widgets and a bound rowmenu_t; recs: the card's songs, or a source's rows (src=True)."""
    def __init__(self, src=False):
        self.m = m = SG.list_machine(LETTERS)
        with_menu(m, 0)
        m.__class__ = type('Page' + type(m).__name__, (Page, type(m)), {})
        m.cb_calls, self.fn = [], {}
        for n in ('page_add', 'page_remove', 'page_row'):
            self.fn[n] = m.alloc(16); m.u.mem_write(self.fn[n], bytes(16)); m.handlers[self.fn[n]] = n
        self.recs = SG.src_records(m, LETTERS) if src else m.songs
        self.src = SG.fake_source(m, {}) if src else 0
        self.rm = m.alloc(0x400); m.u.mem_write(self.rm, bytes(0x400))
        m.top_main = 0   # (no top window: the confirm dialog's scrim needs a mapped one)
        self.on = m.call(PSYMS['rowmenu_bind'], a0=self.rm, a1=m.window, count=4000000)
        m.calls = []

    def open(self, i):
        """The sheet of row i: whether it shows; m.calls is what opening it did."""
        m = self.m
        m.calls = []
        m.setword(STACK + 16, self.src)
        m.call(PSYMS['rowmenu_open_src'], a0=self.rm, a1=i, a2=self.recs[i], a3=self.fn['page_add'], count=40000000)
        return self.shown()

    def shown(self): return vis(self.m, 'rm_card') == (1, 1) and vis(self.m, 'rm_scrim') == (1, 1)

    def tap(self, k):
        """A tap on row k: the calls it made."""
        self.m.calls = []
        self.m.click(f'rm_item{k}')
        return list(self.m.calls)

    def word(self, k): return self.m.wtext[self.m.widgets[f'rm_label{k}']], self.m.props.get((self.m.widgets[f'rm_icon{k}'], 'image'))
    def state(self, i, dl=0, pct=0, dsd=0, fav=0, offline=0): self.m.fake['rows'][self.recs[i]] = (dl, pct, dsd, fav, offline)
    def glass(self): return self.m.props.get((self.m.widgets['rm_card'], 'style:normal:bg_image'))


def closed(m): return vis(m, 'rm_card') == (0, 0) and vis(m, 'rm_scrim') == (0, 0)
def dot_blits(blits): return [b for b in blits if b[2][2:] == (DOTS, DOTS) and b[1] == (0, b[1][1], DOTS, b[1][3])]
def toasts_in(calls): return [c[1] for c in calls if c[0] == 'toast']


def where(m, moved):
    """The y each widget but the card was moved to (by name), and the card's own moves."""
    names = {v: k for k, v in m.widgets.items()}
    card = m.widgets['rm_card']
    return {names[c[1]]: c[3] for c in moved if c[0] == 'widget_move' and c[1] != card}, [c[2:] for c in moved if c[1] == card]


def card_of(m):
    """The menu's widgets the payload moved or resized (none: the asset places the sheet), and whether the card is shown."""
    ours = {m.widgets[n] for n in m.widgets if n.startswith('rm_')}
    return [c for c in m.calls if c[0] in ('widget_move', 'widget_resize') and c[1] in ours], vis(m, 'rm_card')


def asset_tests(ctx):
    """1. The sheet's images and translations: the glass, the glyphs and the dots; white labels keep 7:1 on the glass and the grey "..." 3:1 on black; the Developer test rows are gone."""
    expect = ctx.expect
    import mod_icons
    expect([n for n, _ in mod_icons.RM_MENU_ICONS + (mod_icons.RM_REMOVE,)] == ['rm_ic_next', 'rm_ic_after', 'rm_ic_add', 'rm_ic_fav', 'rm_ic_info', 'rm_ic_pin', 'pod_ic_remove_red']
           and mod_icons.RM_FAV_ON == ('rm_ic_unfav', 'star') and mod_icons.RM_REMOVE == ('pod_ic_remove_red', 'list-x')
           and [g for _, g in mod_icons.RM_MENU_ICONS] == ['list-start', 'list-end', 'list-plus', 'star', 'info', 'pin'],
           'Lucide list-start, list-end, list-plus, star, info, pin and list-x')
    # the images: the glass is the generator's, five rows high; the glyphs and the dots are in the tree
    xx = os.path.join(WORK, 'rootfs', 'release/assets/default/raw/images/xx')
    w, h, r = mod_icons.GLASS_ROWMENU
    raw_ = open(os.path.join(xx, 'pc_sheet7.png'), 'rb').read()
    gen = mod_icons.glass_image(w, h, r, fill=mod_icons.GLASS_SHEET_FILL, top_only=True)
    expect(raw_ == open(os.path.join(mod_icons.PNG, 'pc_sheet7.png'), 'rb').read() and same_pixels(raw_, gen) and (w, h, r) == (320, ASSET_H, 18) and r == mod_icons.GLASS_SHEET[2],
           'pc_sheet7.png is the generator\'s: 320 x 350 (the asset\'s sheet height), Now Playing\'s sheet: 18 px top corners only, the sheet\'s fill')
    expect(all(open(os.path.join(xx, n + '.png'), 'rb').read() == open(os.path.join(mod_icons.PNG, n + '.png'), 'rb').read() for n, _ in mod_icons.RM_MENU_ICONS + (mod_icons.RM_FAV_ON, mod_icons.RM_DOTS)),
           'the six glyphs, the filled star and rm_dots are the committed PNGs')
    expect(mod_icons.RM_DOTS == ('rm_dots', 'ellipsis') and mod_icons.RM_DOTS_PX == DOTS == 24 and O['RM_DOTS_RGB'] == 0x8c8c8c,
           'the "..." is the Lucide ellipsis at 24 px in #8C8C8C')
    from PIL import Image
    g = Image.open(io.BytesIO(raw_)).convert('RGBA')
    press, worst = 0x10 / 255, 99
    for level in (0, 125):   # over black, and over white under the 130/255 dim
        for pressed in (False, True):
            for k in range(ASSET_ROWS):
                for y in range(k * PLROW + (PLROW - 22) // 2, k * PLROW + (PLROW + 22) // 2):
                    p = g.getpixel((w // 2, y)); al = p[3] / 255
                    c = [al * p[i] + (1 - al) * level for i in range(3)]
                    if pressed: c = [press * 255 + (1 - press) * v for v in c]
                    worst = min(worst, contrast((255, 255, 255), c))
    expect(worst >= 7, f'white labels on the glass: worst {worst:.1f}:1 over black and over white under the dim, at rest and pressed (floor 7:1)')
    grey = contrast((0x8c, 0x8c, 0x8c), (0, 0, 0))
    expect(grey >= 3, f'the grey "..." on the black page: {grey:.1f}:1 (floor 3:1), no accent colour')
    # the two temporary Developer rows (Settings > Developer > Test: Play Next / Play After) and their log are gone
    expect(not hasattr(pod_pages, 'ACT_UPNEXT_NEXT') and not hasattr(pod_pages, 'ACT_UPNEXT_AFTER') and 'upnext_test' not in PSYMS
           and not any(r.label.startswith('Test:') for r in pod_pages.HOMESET_PAGE.rows + pod_pages.DEVELOPER_PAGE.rows if hasattr(r, 'label'))
           and not any(k.startswith('Test: Play') or k == 'Up Next Test' for k in pod_i18n.TEXT) and 'ACT_UPNEXT_NEXT' not in O,
           'the Developer test rows, their action ids, their text and upnext_test are gone')
    src = '\n'.join(open(os.path.join(ROOT, 'patch', f), encoding='utf-8').read() for f in os.listdir(os.path.join(ROOT, 'patch')) if f.endswith(('.c', '.h', '.inc')))
    expect('queue-probe' not in src and 'upnext_test' not in src, 'no source mentions the probe log or the test entry')
    # every text of the menu exists in the 13 languages (the build adds them to the tables; the i18n tests check the rest)
    keys = list(EN) + ['Undo Favorite', 'Added to Favorites', 'Removed from Favorites', 'Playing Next', 'Added to Queue'] + [TOASTS[k] for k in (STREAM, FOLDER, PODCAST, MISSING, FULL, MEMORY, DLNA)]
    expect(all(k in pod_i18n.TEXT and set(pod_i18n.TEXT[k]) == set(pod_i18n.LOCALES) for k in keys) and 'msg_addfailed' in pod_i18n.STOCK, 'the menu\'s labels, confirmations and refusals have a translation in all 13 languages')


def bind_tests(ctx):
    """2. The bind, the glyph bitmap (rowmenu_make_bmp), the view-backed menu (rowmenu_bind_view / rowmenu_tap / rowmenu_close) and rowmenu_free; a window without widgets has no sheet."""
    expect = ctx.expect
    S = Sheet(); m = S.m
    expect(S.on == 1 and closed(m) and len(m.bitmaps) == 1, f'bound: hidden, one bitmap ({S.on}, {len(m.bitmaps)})')
    (bmp, (data, bw, bh)), = m.bitmaps.items()
    px = struct.unpack(f'<{DOTS * DOTS}I', bytes(m.u.mem_read(data, DOTS * DOTS * 4)))
    expect((bw, bh) == (DOTS, DOTS) and all(p == c << 24 | 0x8c8c8c for p, c in zip(px, dots_pixels()[::4])), 'the "..." bitmap: #8C8C8C with the image\'s coverage as its alpha')
    # rowmenu_make_bmp: arbitrary square size and rgb
    sz = 16
    cov = bytes((i * 13 + 7) % 250 + 3 for i in range(sz * sz))
    m.images['rm_custom'] = (sz, sz, b''.join(struct.pack('<4B', c, c, c, 255) for c in cov))
    b2 = m.call(PSYMS['rowmenu_make_bmp'], a0=m.window, a1=m.cstr('rm_custom'), a2=sz, a3=0x112233, count=400000)
    expect(b2 in m.bitmaps and m.bitmaps[b2][1:] == (sz, sz), f'rowmenu_make_bmp makes a {sz}x{sz} bitmap ({b2})')
    px2 = struct.unpack(f'<{sz * sz}I', bytes(m.u.mem_read(m.bitmaps[b2][0], sz * sz * 4)))
    expect(all(p == (c << 24 | 0x112233) for p, c in zip(px2, cov)), 'rowmenu_make_bmp tints each pixel with the coverage alpha')
    m.call(pod.FUNCTIONS['bitmap_destroy'][2], a0=b2, count=100000)
    S.open(3); m.calls = []; m.call(PSYMS['rowmenu_free'], a0=S.rm, count=400000)
    expect(m.names().count('deque_destroy') == 1 and not m.bitmaps, 'freed with the sheet open: the row\'s copy and the bitmap go')
    # rowmenu_bind_view + rowmenu_open_src + rowmenu_tap + rowmenu_close (the LVGL path)
    shown_views = []

    class ViewHook(type(m)):
        def _hook(self, u, address, size, _):
            if self.handlers.get(address) == 'view_show':
                a0, a1, a2 = (u.reg_read(r) for r in (UC_MIPS_REG_A0, UC_MIPS_REG_A1, UC_MIPS_REG_A2))
                rows = []
                for k in range(a1 if a0 else 0):
                    tp, gp, act = struct.unpack('<IIi', bytes(self.u.mem_read(a0 + 12 * k, 12)))
                    rows.append((self.read_cstr(tp) if tp else None, self.read_cstr(gp) if gp else None, act))
                shown_views.append((a0 != 0, a2, rows))
                u.reg_write(UC_MIPS_REG_PC, u.reg_read(UC_MIPS_REG_RA)); return
            return super()._hook(u, address, size, _)
    m.__class__ = ViewHook
    show_fn = m.alloc(16); m.u.mem_write(show_fn, bytes(16)); m.handlers[show_fn] = 'view_show'
    vrm = m.alloc(0x400); m.u.mem_write(vrm, bytes(0x400))
    m.call(PSYMS['rowmenu_bind_view'], a0=vrm, a1=m.window, a2=0, a3=show_fn, count=400000)
    m.setword(STACK + 16, 0)
    ok = m.call(PSYMS['rowmenu_open_src'], a0=vrm, a1=2, a2=S.recs[2], a3=S.fn['page_add'], count=4000000)
    expect(ok == 1 and len(shown_views) == 1 and shown_views[0][0] and shown_views[0][1] == 0
           and [r[0] for r in shown_views[0][2]] == ['Pin Song', 'Add to Playlist', 'Favorite', 'Get Info', None, 'Play Next', 'Play After'],
           f'rowmenu_bind_view: open_src calls show with translated rows and group break ({shown_views})')
    m.up_calls.clear(); m.calls = []
    m.call(PSYMS['rowmenu_tap'], a0=vrm, a1=0, count=4000000)
    expect(m.up_calls == [([S.recs[2]], 0)] and len(shown_views) == 2 and shown_views[1] == (False, 0, []),
           f'rowmenu_tap(0): Play Next runs upnext_add and closes the view ({m.up_calls}, {shown_views[-1]})')
    m.setword(STACK + 16, 0)
    m.call(PSYMS['rowmenu_open_src'], a0=vrm, a1=2, a2=S.recs[2], a3=S.fn['page_add'], count=4000000)
    m.call(PSYMS['rowmenu_close'], a0=vrm, count=400000)
    expect(shown_views[-1] == (False, 0, []), 'rowmenu_close notifies the view to close')
    m = SG.list_machine(LETTERS); rm = m.alloc(0x400)
    expect(m.call(PSYMS['rowmenu_bind'], a0=rm, a1=m.window, count=4000000) == 0 and m.call(PSYMS['rowmenu_open_src'], a0=rm, a1=0, a2=m.songs[0], count=4000000) == 0, 'no widgets: no "...", no sheet')


def menu_tests(ctx):
    """3. A song of the card: six rows in two groups at the window's foot, every language fits, the scrim; Play Next / Play After with every status; Add to Playlist."""
    expect = ctx.expect
    S = Sheet(); m = S.m
    for i in (0, 5):
        ok = S.open(i)
        moved, shown = card_of(m)
        ys, cd = where(m, moved)
        expect(ok and cd == PLACED and ys == TRACK6 and S.glass() == 'pc_sheet6' and vis(m, 'rm_hair0')[0] == 1 and vis(m, 'rm_hair1')[0] == 0 and vis(m, 'rm_item6') == (0, 0)
               and not any(c[0] == 'widget_set_sensitive' and c[1] == m.widgets['rm_hair0'] for c in m.calls),
               f'row {i}: six rows in two groups (a hairline between them, never made sensitive), the card six rows high ({moved})')
        expect(m.call(PSYMS['rowmenu_open_src'], a0=S.rm, a1=1, a2=S.recs[1], count=4000000) == 0, 'open already: a second open is refused')
        m.click('rm_scrim')
        expect(closed(m), 'the scrim closes it')
    # every language's labels fit the 250 px box (the row's label is cut with an ellipsis otherwise)
    import awtk_strings
    from awtk_text import Ttf, StbText
    raw = os.path.join(WORK, 'rootfs', 'release', 'assets', 'default', 'raw')
    font = Ttf(os.path.join(raw, 'fonts', 'default.ttf'))
    widest = max((StbText(font, pod_ui.RM_LABEL_PX).layout(dict(awtk_strings.load(os.path.join(raw, 'strings', loc + '.bin')))[k])[1], loc, k)
                 for loc in pod_i18n.LOCALES for k in EN + ('Undo Favorite',))
    expect(widest[0] <= LABEL_W, f'the longest label ({widest[1]} {widest[2]!r}, {widest[0]:.0f} px) fits the {LABEL_W} px box')
    for after in (0, 1):
        for status in (ADDED, STARTED, EMPTY, STREAM, FOLDER, PODCAST, MISSING, FULL, MEMORY, DLNA):
            S = Sheet(); m = S.m
            m.up_ret = status
            card_in = status == MISSING and bool(after)   # a missing file with the card in (/tmp/mmc_add) reads "File not found" (patch/songops.c so_missing); the card out, "Storage unavailable"
            (m.present.add if card_in else m.present.discard)('/tmp/mmc_add')
            S.open(3); calls = S.tap(after); names = [c[0] for c in calls]
            what = f'{"Play After" if after else "Play Next"}, status {status}'
            want = ('Added to Queue' if after else 'Playing Next') if status == ADDED else None if status == STARTED else 'File not found' if card_in else TOASTS[status]
            expect(m.up_calls == [([S.recs[3]], after)], f'{what}: upnext_add({after}) with a one-row deque holding the row ({m.up_calls})')
            expect(names.index('upnext_add') < names.index('deque_destroy') and names.count('deque_destroy') == 1 and closed(m) and toasts_in(calls) == ([want] if want else [])
                   and (not want or names.index('toast') > names.index('deque_destroy')), f'{what}: the copy is freed and the sheet closed, then the toast {want!r} ({toasts_in(calls)})')
            expect(not any(c[0] in ('navigator_to_with_context', 'loadSongList', 'window_open') and c[1:2] != ('dialog/msginfo_dialog',) for c in calls), f'{what}: nothing opens')
    S = Sheet(); S.open(3); calls = S.tap(2)
    expect(S.m.cb_calls == [('page_add', 3)] and closed(S.m) and not toasts_in(calls) and not S.m.up_calls and [c[0] for c in calls].index('deque_destroy') < [c[0] for c in calls].index('page_add'),
           f'Add to Playlist: the page is told the row once the sheet has closed ({S.m.cb_calls})')


def fav_info_tests(ctx):
    """4. Favorite (a toggle on stock's myfav: the label and the star follow the row's state at every open, checkFavExist then addMyFav / deleteMusicFromFav on the row's copy, the toast confirms) and
    Get Info (songinfo_open on the row's record, then the copy goes)."""
    expect = ctx.expect
    S = Sheet(); m, rec, other = S.m, S.recs[3], S.recs[4]
    key, okey = ((m.read_cstr(m.word(r + O['REC_NAME'])), m.read_cstr(m.word(r + O['REC_PATH']))) for r in (rec, other))
    expect(key != okey and key[1], f'the test rows differ ({key}, {okey})')
    S.open(3)
    expect(S.word(3) == ('Favorite', 'rm_ic_fav') and ('checkFavExist',) + key in m.calls, f'not a favourite: "Favorite" with the outline star ({S.word(3)})')
    calls = S.tap(3); names = [c[0] for c in calls]
    expect(m.fav_rows == [key + (m.read_cstr(m.word(rec + O['REC_TITLE'])),)] and names.count('addMyFav') == 1 and 'deleteMusicFromFav' not in names and toasts_in(calls) == ['Added to Favorites'],
           f'Favorite adds the row to myfav and says so ({m.fav_rows}, {toasts_in(calls)})')
    expect(closed(m) and names.count('deque_destroy') == 1 and not m.up_calls and not m.si_calls and not m.cb_calls, 'the sheet is closed and its copy freed')
    S.open(3)
    expect(S.word(3) == ('Undo Favorite', 'rm_ic_unfav'), f'the same row now reads "Undo Favorite" with the filled star ({S.word(3)})')
    calls = S.tap(3); names = [c[0] for c in calls]
    expect(m.fav_rows == [] and names.count('deleteMusicFromFav') == 1 and 'addMyFav' not in names and toasts_in(calls) == ['Removed from Favorites'], f'Undo Favorite removes it ({m.fav_rows}, {toasts_in(calls)})')
    m.fav_rows.append(okey + ('x',)); S.open(3)
    expect(S.word(3) == ('Favorite', 'rm_ic_fav'), 'another track being a favourite does not change this row')
    S = Sheet(); m = S.m; S.open(3)

    class Stuck(type(m)):
        def _hook(self, u, address, size, _):
            if self.handlers.get(address) == 'addMyFav':
                self.calls.append(('addMyFav',)); u.reg_write(UC_MIPS_REG_V0, 0); u.reg_write(UC_MIPS_REG_PC, u.reg_read(UC_MIPS_REG_RA)); return
            return super()._hook(u, address, size, _)
    m.__class__ = Stuck
    calls = S.tap(3)
    expect(toasts_in(calls) == ['Adding Failed'] and m.fav_rows == [] and closed(m), f'an add that stores nothing toasts "Adding Failed" ({toasts_in(calls)})')
    S = Sheet(); m = S.m; S.open(3); calls = S.tap(4); names = [c[0] for c in calls]
    expect(m.si_calls == [S.recs[3]] and names.index('songinfo_open') < names.index('deque_destroy') and names.count('deque_destroy') == 1 and closed(m) and not toasts_in(calls) and 'addMyFav' not in names,
           f'Get Info opens on the row\'s copy, then the copy is freed; no toast ({m.si_calls})')


def source_tests(ctx):
    """5. A source's row: five rows, the third Download / Cancel Download / Remove Download by the row's state, the star from the source; Play Next / After hand the source's queue record (a stream
    address, never nd://) to upnext_add; an undownloaded DSD row asks "Download to Play?"; the rest goes through src->act."""
    expect = ctx.expect
    S = Sheet(src=True); m = S.m; ok = S.open(2)
    ys, cd = where(m, card_of(m)[0])
    expect(ok and vis(m, 'rm_item5') == (0, 0) and S.glass() == 'pc_sheet5' and cd == [(0, 200), (320, 250)] and vis(m, 'rm_hair0')[0] == 1 and vis(m, 'rm_hair1')[0] == 0
           and ys == {'rm_item2': 0, 'rm_item3': 50, 'rm_item4': 100, 'rm_hair0': 150, 'rm_item0': 150, 'rm_item1': 200}, f'five rows, no Pin Song: Download, Favorite, Get Info | Play Next, Play After ({ys}, {cd})')
    want = [(dict(), 'Download', 'rm_ic_dl', 'Favorite', 'rm_ic_fav', ACT_DOWNLOAD), (dict(dl=LS_DL_FAILED), 'Download', 'rm_ic_dl', 'Favorite', 'rm_ic_fav', ACT_DOWNLOAD),
            (dict(dl=LS_DL_WAIT), 'Cancel Download', 'rm_ic_cxdl', 'Favorite', 'rm_ic_fav', ACT_CANCEL_DL), (dict(dl=LS_DL_ACTIVE, pct=42), 'Cancel Download', 'rm_ic_cxdl', 'Favorite', 'rm_ic_fav', ACT_CANCEL_DL),
            (dict(dl=LS_DL_DONE, fav=1), 'Remove Download', 'pc_ic_trash', 'Undo Favorite', 'rm_ic_unfav', ACT_DELETE_DL), (dict(fav=1), 'Download', 'rm_ic_dl', 'Undo Favorite', 'rm_ic_unfav', ACT_DOWNLOAD)]
    for st, third, icon, fav, favicon, act in want:
        S = Sheet(src=True); S.state(2, **st)
        expect(S.open(2) and S.word(2) == (third, icon) and S.word(3) == (fav, favicon) and 'checkFavExist' not in S.m.names(), f'{st}: {S.word(2)}, {S.word(3)}, no stock favourite call')
        calls = S.tap(2)
        expect(S.m.fake['acts'] == [(S.recs[2], act)] and closed(S.m) and not S.m.up_calls and not S.m.cb_calls and not toasts_in(calls) and not S.m.fake['queued'], f'{third}: src->act({act}) on the row, no queue and no picker ({S.m.fake["acts"]})')
    for fav, act_ret, toast in ((0, 0, 'Added to Favorites'), (1, 0, 'Removed from Favorites'), (0, -1, None)):
        S = Sheet(src=True); f = S.m.fake
        f['act_ret'] = act_ret; S.state(3, fav=fav); S.open(3); calls = S.tap(3); names = [c[0] for c in calls]
        expect(f['acts'] == [(S.recs[3], ACT_UNFAVORITE if fav else ACT_FAVORITE)] and toasts_in(calls) == ([toast] if toast else []) and not {'addMyFav', 'deleteMusicFromFav'} & set(names) and closed(S.m),
               f'Favorite (star {fav}, act {act_ret}): through src->act, toast {toast!r}, no stock myfav call ({f["acts"]}, {toasts_in(calls)})')
        expect(f['acts_dd'] == [0] and names.count('deque_destroy') == 1, f'the record is freed after src->act has read it, not before ({f["acts_dd"]})')
    for after, ok_toast in ((0, 'Playing Next'), (1, 'Added to Queue')):
        S = Sheet(src=True); m = S.m; S.open(1); calls = S.tap(after)
        paths = [m.read_cstr(m.word(r + O['REC_PATH'])) for r in (m.up_calls[0][0] if m.up_calls else [])]
        expect(m.fake['queued'] == [S.recs[1]] and len(m.up_calls) == 1 and m.up_calls[0][1] == after and len(paths) == 1 and paths[0].startswith('http://') and toasts_in(calls) == [ok_toast] and closed(m)
               and [c[0] for c in calls].count('deque_destroy') == 2 and 'confirm' not in m.names(), f'{ok_toast}: the source\'s queue record ({paths}) goes to upnext_add({after}), both deques freed')
        S = Sheet(src=True); S.m.fake['queue_none'] = True; S.open(1); calls = S.tap(after)
        expect(S.m.fake['queued'] == [S.recs[1]] and not S.m.up_calls and not toasts_in(calls) and closed(S.m), f'{after}: a source that cannot queue the row (it says why itself): nothing added, no second toast')
        for yes in (False, True):   # DSD: not downloaded asks to download (no queue record)
            S = Sheet(src=True); m = S.m; S.state(2, dsd=1); m.fake['act_ret'] = 0; m.confirm_yes = yes
            S.open(2); calls = S.tap(after)
            ask = [c[1] for c in calls if c[0] == 'confirm']
            expect(ask == ['Download to Play?\nDSD tracks play from the card. Charlie, ? MB.'] and not m.fake['queued'] and not m.up_calls and m.fake['acts'] == ([(S.recs[2], ACT_DOWNLOAD)] if yes else []) and closed(m),
                   f'{after}: an undownloaded DSD row asks "Download to Play?" ({"Download" if yes else "Cancel"}): {ask}, {m.fake["acts"]}')
        S = Sheet(src=True); S.state(2, dsd=1, dl=LS_DL_DONE); S.open(2); S.tap(after)
        expect(S.m.fake['queued'] == [S.recs[2]] and len(S.m.up_calls) == 1 and 'confirm' not in S.m.names(), f'{after}: a DSD file on the card queues like any other row')
    S = Sheet(src=True); S.m.up_ret = STREAM; S.open(1); calls = S.tap(0)
    expect(toasts_in(calls) == ['Not available while streaming'], f'upnext_add\'s refusal is toasted as for a local row ({toasts_in(calls)})')
    S = Sheet(src=True); S.open(4); calls = S.tap(4)
    expect(S.m.si_calls == [S.recs[4]] and closed(S.m) and not S.m.fake['acts'] and not toasts_in(calls), f'Get Info opens the page on the row ({S.m.si_calls})')


def rows_tests(ctx):
    """6. The rows a page or a song adds: Pin Song / Unpin Song (docs/modules/pins.md), Remove from Playlist (rowmenu_set_remove), the sheet without Play Next / After, and a sheet of a page's own rows
    (rowmenu_open_album), after which the track sheet has its words again."""
    expect = ctx.expect
    import pod_pins_home as H
    PINS = '/mnt/mmc/.m1plus/home-pins'
    S = Sheet(); m = S.m; S.open(2)
    expect(vis(m, 'rm_item5') == (1, 1) and S.word(5) == ('Pin Song', 'rm_ic_pin') and S.word(2) == ('Add to Playlist', 'rm_ic_add'), f'a song of the card: Pin Song with the pin glyph ({S.word(5)})')
    S.tap(5); got = H.parse(m.fs.get(PINS, b''))
    expect(closed(m) and len(got) == 1 and got[0][0] == 's' and got[0][1] == H.song_id(got[0][4]) and got[0][4].startswith('/') and got[0][3] and got[0][2][0] and not any(got[0][2][1:]),
           f'Pin Song writes the song\'s line (kind s, key the FNV of its path, one cover key, its title) and closes the sheet ({got})')
    S.open(2)
    expect(S.word(5) == ('Unpin Song', 'rm_ic_unpin'), f'the pinned song reads Unpin Song with the pin-off glyph ({S.word(5)})')
    S.tap(5)
    expect(H.parse(m.fs.get(PINS, b'')) == [] and closed(m), 'Unpin Song removes the line and closes the sheet')
    # Remove from Playlist: only for a playlist's row (its id over PL_MAX), last, in a group of its own
    S = Sheet(); m = S.m
    m.call(PSYMS['rowmenu_set_remove'], a0=S.rm, a1=S.fn['page_remove'], count=1000)
    S.open(2)
    expect(vis(m, 'rm_item6') == (0, 0) and S.glass() == 'pc_sheet6', 'a library song: no Remove from Playlist')
    m.click('rm_scrim'); m.setword(S.recs[2] + O['REC_ID'], O['PL_MAX'] + 1); S.open(2)
    ys, cd = where(m, card_of(m)[0])
    expect(S.glass() == 'pc_sheet7' and cd == [(0, 100), (320, 350)] and ys == {**TRACK6, 'rm_hair1': 300, 'rm_item6': 300} and vis(m, 'rm_hair1')[0] == 1, f'a playlist\'s song: Remove from Playlist last, under a second hairline ({ys}, {cd})')
    calls = S.tap(6); names = [c[0] for c in calls]
    expect(m.cb_calls == [('page_remove', S.recs[2])] and closed(m) and names.index('page_remove') < names.index('deque_destroy'), f'the page gets the record, then the copy goes ({m.cb_calls})')
    # a page's own rows: the album sheet
    for pinned in (0, 1):
        S = Sheet(); m = S.m
        m.call(PSYMS['rowmenu_open_album'], a0=S.rm, a1=7, a2=pinned, a3=S.fn['page_row'], count=4000000)
        ys, cd = where(m, card_of(m)[0])
        expect(S.shown() and [S.word(k)[0] for k in range(6)] == ['Play', 'Shuffle', 'Unpin Album' if pinned else 'Pin Album', 'Add to Playlist', 'Play Next', 'Play After'] and cd == PLACED
               and ys == {**{f'rm_item{k}': 50 * k for k in range(6)}, 'rm_hair0': 100, 'rm_hair1': 200}, f'the album sheet: three groups of two ({ys})')
        for k in range(6):
            if k: m.call(PSYMS['rowmenu_open_album'], a0=S.rm, a1=7, a2=pinned, a3=S.fn['page_row'], count=4000000)
            m.cb_calls.clear(); S.tap(k)
            expect(m.cb_calls == [('page_row', 7, k)] and closed(m), f'row {k}: the page gets its row and the act ({m.cb_calls})')
        S.open(3)
        expect([S.word(k)[0] for k in range(6)] == list(EN[:6]) and S.word(0)[1] == 'rm_ic_next' and S.word(4)[1] == 'rm_ic_info', f'the track sheet after it has its own words again ({[S.word(k) for k in range(6)]})')


def queue_tests(ctx):
    """7. The Queue sheet's assets and words (pod_ic_remove_red, pc_sheet3, "Remove from Queue"): the destructive glyph is red (not accent-tinted) and the label fits every language."""
    expect = ctx.expect
    import mod_icons, palette
    expect(mod_icons.RM_REMOVE == ('pod_ic_remove_red', 'list-x'), 'Remove from Queue uses the Lucide list-x glyph')
    xx = os.path.join(WORK, 'rootfs', 'release/assets/default/raw/images/xx')
    expect(open(os.path.join(xx, 'pod_ic_remove_red.png'), 'rb').read() == open(os.path.join(mod_icons.PNG, 'pod_ic_remove_red.png'), 'rb').read()
           and same_pixels(open(os.path.join(xx, 'pc_sheet3.png'), 'rb').read(), mod_icons.glass_image(320, 150, 18, fill=mod_icons.GLASS_SHEET_FILL, top_only=True)),
           'pod_ic_remove_red.png is the committed PNG and pc_sheet3.png the generator\'s three-row glass')
    expect(palette.ACCENT_GLYPH[3] == 'rm_ic_' and palette.accent_kind('pod_ic_remove_red') is None, 'the destructive glyph is red: no accent tints it (like pod_ic_trash_red, palette.ACCENT_GLYPH_NOT)')
    import awtk_strings
    from awtk_text import Ttf, StbText
    raw = os.path.join(WORK, 'rootfs', 'release', 'assets', 'default', 'raw')
    font = Ttf(os.path.join(raw, 'fonts', 'default.ttf'))
    widest = max((StbText(font, pod_ui.RM_LABEL_PX).layout(dict(awtk_strings.load(os.path.join(raw, 'strings', loc + '.bin')))['Remove from Queue'])[1], loc) for loc in pod_i18n.LOCALES)
    expect(widest[0] <= LABEL_W and set(pod_i18n.TEXT['Remove from Queue']) == set(pod_i18n.LOCALES) and all(pod_i18n.TEXT['Remove from Queue'][lc] for lc in pod_i18n.LOCALES),
           f'"Remove from Queue" is translated in all 13 languages and the longest ({widest[1]}, {widest[0]:.0f} px) fits the {LABEL_W} px box')


def bar_scrim_tests(ctx):
    """8. The status bar (a window of its own) dims with a sheet's scrim (patch/common.c m1_scrim, m1_bar_scrim, m1_bar_scrim_tick). The bar's EVT_AFTER_PAINT fills it with the scrim's colour while the scrim's window is in front."""
    expect = ctx.expect
    SCRIM = 0x82000000   # M1_SCRIM_COLOR: tools/pod_ui.py PL_DIM #00000082 as a color_t word
    S = Sheet(); m = S.m
    nav = m.alloc(0x80); m.bar = m.alloc(0x80)
    m.children[m.wm] = [nav, m.bar, m.window]; m.types[nav], m.types[m.bar] = 'system_bar_bottom', 'system_bar'
    m.page_window = m.top_main = m.window
    m.setword(m.bar + O['W_W'], 320); m.setword(m.bar + O['W_H'], SY0)

    def bar_inval(calls): return sum(c[0] == 'widget_invalidate_force' and c[1] == m.bar for c in calls)

    def bar_paint():   # a paint of the bar: its EVT_AFTER_PAINT; the scrim fills it drew
        fn, c = m.bound[(m.bar, O['EVT_AFTER_PAINT'])]
        m.fills.clear(); m.call(fn, a0=c, a1=m.paint_event(), count=200000)
        return [f for f in m.fills if f[0] == SCRIM]

    def tick():
        m.call(PSYMS['m1_bar_scrim_tick'], a0=m.bar, count=200000)
        return bar_inval(m.calls)

    expect(tick() == 0 and (m.bar, O['EVT_AFTER_PAINT']) not in m.bound, 'before any scrim: the tick neither listens nor repaints')
    S.open(2); calls = list(m.calls)
    expect(vis(m, 'rm_scrim')[0] == 1 and (m.bar, O['EVT_AFTER_PAINT']) in m.bound and bar_inval(calls) == 1, 'the sheet shows its scrim: the bar is listened to and repainted at once')
    expect(bar_paint() == [(SCRIM, 0, 0, 320, SY0)], 'the bar\'s paint ends with the scrim\'s colour over all of it (the clock and the icons under it too)')
    expect(tick() == 0, 'steady: the tick repaints nothing')
    m.calls = []; m.click('rm_scrim'); calls = list(m.calls)
    expect(vis(m, 'rm_scrim')[0] == 0 and bar_inval(calls) == 1 and bar_paint() == [], 'the scrim closes the sheet: the bar is repainted lit')
    expect(tick() == 0, 'and the tick has nothing to do')
    S.open(2); bar_paint()
    other = m.alloc(0x80); m.children[m.wm].append(other); m.top_main = other
    expect(tick() == 1 and bar_paint() == [] and tick() == 0, 'another page in front with the sheet still open: the next tick repaints the bar lit, once')
    m.page_window = m.top_main = m.window
    expect(tick() == 1 and len(bar_paint()) == 1, 'the page in front again: dimmed by the next tick')
    # a confirm over the sheet (pod_confirm_dialog's view): two scrims on the page darken the bar twice, as they do the page; closing it leaves the sheet's one layer
    view = m.alloc(0x80)

    def bar_scrim(win, scrim, on):
        m.call(PSYMS['m1_bar_scrim'], a0=win, a1=scrim, a2=on, count=200000)
        return bar_inval(m.calls)
    expect(bar_scrim(m.window, view, 1) == 1 and bar_paint() == [(SCRIM, 0, 0, 320, SY0)] * 2, 'a confirm over the sheet: the bar gets two layers, as the page under both scrims')
    expect(tick() == 0, 'steady with two layers: the tick repaints nothing')
    expect(bar_scrim(0, view, 0) == 1 and len(bar_paint()) == 1, 'the confirm closes: the bar stays dimmed once for the sheet')
    expect(bar_scrim(0, view, 0) == 0 and bar_scrim(m.window, m.widgets['rm_scrim'], 1) == 0, 'hiding a scrim that is not shown, or showing one again, repaints nothing')
    # two windows with a scrim shown: whichever is in front dims the bar (the older one restacked too)
    other_scrim = m.alloc(0x80)
    expect(bar_scrim(other, other_scrim, 1) == 1 and len(bar_paint()) == 1, 'a scrim shown on another window (behind): the bar keeps the page\'s one layer')
    m.top_main = other
    expect(tick() == 0 and len(bar_paint()) == 1, 'that window in front: dimmed by its own scrim (one layer as before: nothing to repaint)')
    m.page_window = m.top_main = m.window
    expect(tick() == 0 and len(bar_paint()) == 1, 'the page restacked in front with its card still open: still dimmed, by its own scrim')
    bar_scrim(0, other_scrim, 0); bar_paint()
    # the page is destroyed with its card open, and a new window gets its address: the destroy forgot it
    m.top_main = other
    expect(tick() == 1 and bar_paint() == [], 'the page closed with its card open: the bar is repainted lit')
    fn, c = m.bound[(m.window, O['EVT_DESTROY'])]
    m.call(fn, a0=c, a1=0, count=200000)
    m.top_main = m.window   # a new window at the destroyed page's address
    expect(tick() == 0 and bar_paint() == [], 'the destroyed page\'s scrim is forgotten: a new window at the same address is not dimmed')
    expect(bar_scrim(m.window, view, 1) == 1 and any(c[:3] == ('widget_on', m.window, O['EVT_DESTROY']) for c in m.calls) and len(bar_paint()) == 1, 'and that new window\'s own scrim listens again and dims')
    m.call(PSYMS['m1_scrim'], a0=0, a1=1, count=200000)
    expect(not m.calls, 'no scrim: nothing')


SECTIONS = [asset_tests, bind_tests, menu_tests, fav_info_tests, source_tests, rows_tests, queue_tests, bar_scrim_tests]
