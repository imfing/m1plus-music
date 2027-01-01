"""The track rows' sheet (patch/rowmenu.c, docs/modules/rowmenu.md) driven by its own calls: the rows a song has as the page's view gets them, their
taps (Play Next / After through upnext_add with a one-row copy, Add to Playlist, Favorite, Get Info, Pin Song, Remove from Playlist), a source's row, and a sheet of a page's own rows.
upnext_add and songinfo_open are trapped (test/pod/upnext.py, test/pod/songinfo.py)."""
import io, os, struct
from harness import *   # noqa: F401,F403  (test/patch.py initialises the harness before loading a module)

HERE = os.path.dirname(os.path.abspath(__file__))

SG = sibling('songs')

DOTS, PLROW = O['RM_DOTS_PX'], O['PM_ROW_H']
ASSET_ROWS = O['RM_ROWS']                              # the track sheet's seven rows (Remove from Playlist last)
ASSET_H = ASSET_ROWS * PLROW
LABEL_W = 320 - pod_ui.RM_TEXT_X - pod_ui.RM_TEXT_R    # 250: Now Playing's More sheet's label box (48..298)
TRACK = [8, 9, 2, 3, None, 0, 1, None, 5, 4]   # a song of the card: Go to Album, Go to Artist, Add to Playlist, Favorite | Play Next, Play After; the second page: Pin Song, Get Info
EN = ('Play Next', 'Play After', 'Add to Playlist', 'Favorite', 'Get Info', 'Pin Song', 'Remove from Playlist')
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

def with_menu(m):
    """The machine gets the menu's trapped calls: Trap's class on top of the machine's own."""
    m.__class__ = type('RM' + type(m).__name__, (Trap, type(m)), {})
    m.trap_setup()
    return m

SY0 = 30   # the status bar's height
LETTERS = ['Alpha', 'Bravo', 'Charlie', 'Delta', 'Echo', 'Foxtrot', 'Golf', 'Hotel', 'India', 'Juliet']
LS_DL_NONE, LS_DL_WAIT, LS_DL_ACTIVE, LS_DL_DONE, LS_DL_FAILED = range(5)
ACT_DOWNLOAD, ACT_DELETE_DL, ACT_FAVORITE, ACT_CANCEL_DL, ACT_UNFAVORITE = 1, 2, 3, 4, 5

class Page:
    """The page's own callbacks, recorded in cb_calls: (name, the row or the record, the act), and its view: m.view is None or (popup, [(words, glyph, act), None for a group break ..])."""
    def _hook(self, u, address, size, _):
        name = self.handlers.get(address)
        if name not in ('page_add', 'page_remove', 'page_row', 'page_show'): return super()._hook(u, address, size, _)
        a0, a1, a2 = (u.reg_read(r) for r in (UC_MIPS_REG_A0, UC_MIPS_REG_A1, UC_MIPS_REG_A2))
        if name == 'page_show':
            rows = [struct.unpack('<IIi', bytes(u.mem_read(a0 + 12 * k, 12))) for k in range(a1)] if a0 else []
            self.view = (a2, [(self.read_cstr(w), self.read_cstr(g), act) if w else None for w, g, act in rows]) if a0 else None
        else: self.cb_calls.append((name, a0, a1) if name == 'page_row' else (name, a0))
        self.calls.append((name, a0))
        u.reg_write(UC_MIPS_REG_PC, u.reg_read(UC_MIPS_REG_RA))

class Sheet:
    """A bound rowmenu_t and the page that shows it; recs: the card's songs, or a source's rows (src=True)."""
    def __init__(self, src=False, popup=0):
        self.m = m = SG.list_machine(LETTERS)
        with_menu(m)
        m.__class__ = type('Page' + type(m).__name__, (Page, type(m)), {})
        m.cb_calls, m.view, self.fn = [], None, {}
        for n in ('page_add', 'page_remove', 'page_row', 'page_show'):
            self.fn[n] = m.alloc(16); m.u.mem_write(self.fn[n], bytes(16)); m.handlers[self.fn[n]] = n
        self.recs = SG.src_records(m, LETTERS) if src else m.songs
        self.src = SG.fake_source(m, {}, caps=8) if src else 0   # (LS_CAP_DOWNLOAD)
        self.rm = m.alloc(0x400); m.u.mem_write(self.rm, bytes(0x400))
        m.top_main = 0   # (no top window: the confirm dialog's scrim needs a mapped one)
        m.call(PSYMS['rowmenu_bind_view'], a0=self.rm, a1=popup, a2=self.fn['page_show'], count=400000)
        m.calls = []

    def open(self, i):
        """The sheet of row i: whether it shows; m.calls is what opening it did."""
        m = self.m
        m.calls = []
        m.setword(STACK + 16, self.src)
        r = m.call(PSYMS['rowmenu_open_src'], a0=self.rm, a1=i, a2=self.recs[i], a3=self.fn['page_add'], count=40000000)
        return r == 1 and m.view is not None

    def close(self): self.m.call(PSYMS['rowmenu_close'], a0=self.rm, count=400000)

    def tap(self, k):
        """A tap on row k: the calls it made."""
        self.m.calls = []
        self.m.call(PSYMS['rowmenu_tap'], a0=self.rm, a1=k, count=40000000)
        return list(self.m.calls)

    def acts(self): return [r and r[2] for r in self.m.view[1]]
    def words(self): return [r and r[0] for r in self.m.view[1]]
    def word(self, k): return next(r[:2] for r in self.m.view[1] if r and r[2] == k)
    def state(self, i, dl=0, pct=0, dsd=0, fav=0, offline=0): self.m.fake['rows'][self.recs[i]] = (dl, pct, dsd, fav, offline)

def closed(m): return m.view is None
def toasts_in(calls): return [c[1] for c in calls if c[0] == 'toast']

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
    """2. The glyph bitmap (rowmenu_make_bmp); the bind, the popup form, rowmenu_close, rowmenu_free, and a menu that is not bound."""
    expect = ctx.expect
    S = Sheet(); m = S.m
    expect(closed(m) and not m.bitmaps, 'bound: nothing shows')
    # rowmenu_make_bmp: arbitrary square size and rgb
    sz = 16
    cov = bytes((i * 13 + 7) % 250 + 3 for i in range(sz * sz))
    m.images['rm_custom'] = (sz, sz, b''.join(struct.pack('<4B', c, c, c, 255) for c in cov))
    b2 = m.call(PSYMS['rowmenu_make_bmp'], a0=m.window, a1=m.cstr('rm_custom'), a2=sz, a3=0x112233, count=400000)
    expect(b2 in m.bitmaps and m.bitmaps[b2][1:] == (sz, sz), f'rowmenu_make_bmp makes a {sz}x{sz} bitmap ({b2})')
    px2 = struct.unpack(f'<{sz * sz}I', bytes(m.u.mem_read(m.bitmaps[b2][0], sz * sz * 4)))
    expect(all(p == (c << 24 | 0x112233) for p, c in zip(px2, cov)), 'rowmenu_make_bmp tints each pixel with the coverage alpha')
    m.call(pod.FUNCTIONS['bitmap_destroy'][2], a0=b2, count=100000)
    expect(S.open(3) and m.view[0] == 0, 'the track sheet shows as the sheet')
    m.calls = []; S.close()
    expect(closed(m) and m.names().count('deque_destroy') == 1, "rowmenu_close closes the view and frees the row's copy")
    m.calls = []; S.tap(0); S.tap(-1); S.tap(ASSET_ROWS)
    expect(not m.up_calls and not m.cb_calls, 'a tap with the sheet closed does nothing')
    S.open(3); m.calls = []; m.call(PSYMS['rowmenu_free'], a0=S.rm, count=400000)
    expect(m.names().count('deque_destroy') == 1 and not m.bitmaps, "freed with the sheet open: the row's copy goes")
    m.view = None
    expect(not S.open(3) and closed(m), 'not bound: no sheet')
    P = Sheet(popup=1); P.m.call(PSYMS['rowmenu_open_album'], a0=P.rm, a1=7, a2=0, a3=P.fn['page_row'], count=4000000)
    expect(P.m.view and P.m.view[0] == 1, 'a menu bound as the popup shows as the popup')

def menu_tests(ctx):
    """3. A song of the card: its rows on two pages, every language fits, a touch beside it; Play Next / Play After with every status; Add to Playlist."""
    expect = ctx.expect
    S = Sheet(); m = S.m
    for i in (0, 5):
        expect(S.open(i) and S.acts() == TRACK, f'row {i}: eight rows on two pages ({S.words()})')
        expect(m.call(PSYMS['rowmenu_open_src'], a0=S.rm, a1=1, a2=S.recs[1], count=4000000) == 0, 'open already: a second open is refused')
        S.close()
        expect(closed(m), 'a touch beside it closes it')
    # every language's labels fit the 250 px box (the row's label is cut with an ellipsis otherwise)
    import awtk_strings
    from awtk_text import Ttf, StbText
    raw = os.path.join(WORK, 'rootfs', 'release', 'assets', 'default', 'raw')
    font = Ttf(os.path.join(raw, 'fonts', 'default.ttf'))
    widest = max((StbText(font, pod_ui.RM_LABEL_PX).layout(dict(awtk_strings.load(os.path.join(raw, 'strings', loc + '.bin')))[k])[1], loc, k)
                 for loc in pod_i18n.LOCALES for k in EN + ('Undo Favorite', 'Add to Collection', 'Remove from Collection', 'Remove Download', 'Go to Album', 'Go to Artist', 'Go to Track Radio'))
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

def goto_tests(ctx):
    """Go to Album / Go to Artist of a song of the card: the names of the row's copy, once the sheet has closed; "Not found"; a song without the tag has no such row, and rowmenu_t.no_album takes the album's away."""
    expect = ctx.expect
    for k, artist in ((8, 0), (9, 1)):
        S = Sheet(); m = S.m; seen = []
        m.u.hook_add(UC_HOOK_CODE, lambda u, *_: seen.append((m.read_cstr(u.reg_read(UC_MIPS_REG_A0)), m.read_cstr(u.reg_read(UC_MIPS_REG_A1)), u.reg_read(UC_MIPS_REG_A2), closed(m))),
                     begin=PSYMS['pm_goto_names'], end=PSYMS['pm_goto_names'])
        want = tuple(m.read_cstr(m.word(S.recs[3] + O[f])) for f in ('REC_ALBUM', 'REC_ARTIST'))
        S.open(3); calls = S.tap(k)
        expect(seen == [want + (artist, True)] and [c[0] for c in calls].count('deque_destroy') >= 1, f'{S.m.view or "closed"}: the row\'s names after the sheet has closed ({seen}, {want})')
    for field, k in (('REC_ALBUM', 8), ('REC_ARTIST', 9)):
        S = Sheet(); S.m.setword(S.recs[3] + O[field], S.m.cstr('')); S.open(3)
        expect(S.acts() == [a for a in TRACK if a != k], f'a song without {field} ({S.words()})')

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
    expect(ok and S.acts() == [3, None, 0, 1, None, 2, 4], f'five rows, no Pin Song: Favorite | Play Next, Play After, then Download, Get Info ({S.words()})')
    want = [(dict(), 'Download', 'rm_ic_dl', 'Favorite', 'rm_ic_fav', ACT_DOWNLOAD), (dict(dl=LS_DL_FAILED), 'Download', 'rm_ic_dl', 'Favorite', 'rm_ic_fav', ACT_DOWNLOAD),
            (dict(dl=LS_DL_WAIT), 'Cancel Download', 'rm_ic_cxdl', 'Favorite', 'rm_ic_fav', ACT_CANCEL_DL), (dict(dl=LS_DL_ACTIVE, pct=42), 'Cancel Download', 'rm_ic_cxdl', 'Favorite', 'rm_ic_fav', ACT_CANCEL_DL),
            (dict(dl=LS_DL_DONE, fav=1), 'Remove Download', 'pod_ic_trash_red', 'Undo Favorite', 'rm_ic_unfav', ACT_DELETE_DL), (dict(fav=1), 'Download', 'rm_ic_dl', 'Undo Favorite', 'rm_ic_unfav', ACT_DOWNLOAD)]
    for st, third, icon, fav, favicon, act in want:
        S = Sheet(src=True); S.state(2, **st); S.m.confirm_yes = True
        expect(S.open(2) and S.word(2) == (third, icon) and S.word(3) == (fav, favicon) and 'checkFavExist' not in S.m.names(), f'{st}: {S.word(2)}, {S.word(3)}, no stock favourite call')
        expect(S.acts() == ([3, None, 0, 1, None, 4, None, 2] if act == ACT_DELETE_DL else [3, None, 0, 1, None, 2, 4]), f'{third}: Remove Download alone is last, in a group of its own ({S.words()})')
        calls = S.tap(2)
        expect(S.m.fake['acts'] == [(S.recs[2], act)] and closed(S.m) and not S.m.up_calls and not S.m.cb_calls and not toasts_in(calls) and not S.m.fake['queued'], f'{third}: src->act({act}) on the row, no queue and no picker ({S.m.fake["acts"]})')
    S = Sheet(src=True); S.state(2, dl=LS_DL_DONE); S.m.confirm_yes = False; S.open(2); calls = S.tap(2)
    expect([c[1] for c in calls if c[0] == 'confirm'] == ['Remove this download?'] and not S.m.fake['acts'] and closed(S.m), f'Remove Download asks, Cancel removes nothing ({S.m.fake["acts"]})')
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
    expect(S.word(5) == ('Pin Song', 'rm_ic_pin') and S.word(2) == ('Add to Playlist', 'rm_ic_add'), f'a song of the card: Pin Song with the pin glyph ({S.word(5)})')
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
    expect(S.acts() == TRACK, 'a library song: no Remove from Playlist')
    S.close(); m.setword(S.recs[2] + O['REC_ID'], O['PL_MAX'] + 1); S.open(2)
    expect(S.acts() == TRACK + [None, 6] and S.word(6) == ('Remove from Playlist', 'pod_ic_remove_red'), f"a playlist's song: Remove from Playlist last, in a group of its own ({S.words()})")
    calls = S.tap(6); names = [c[0] for c in calls]
    expect(m.cb_calls == [('page_remove', S.recs[2])] and closed(m) and names.index('page_remove') < names.index('deque_destroy'), f'the page gets the record, then the copy goes ({m.cb_calls})')
    # a page's own rows: the album sheet
    for pinned in (0, 1):
        S = Sheet(); m = S.m
        m.call(PSYMS['rowmenu_open_album'], a0=S.rm, a1=7, a2=pinned, a3=S.fn['page_row'], count=4000000)
        expect(S.words() == ['Play', 'Shuffle', None, 'Unpin Album' if pinned else 'Pin Album', 'Add to Playlist', None, 'Play Next', 'Play After'] and [a for a in S.acts() if a is not None] == list(range(6)),
               f'the album sheet: three groups of two ({S.words()})')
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
    """8. The status bar (a window of its own) dims with a dialog's scrim (patch/common.c m1_bar_scrim, m1_bar_scrim_tick). The bar's EVT_AFTER_PAINT fills it with the scrim's colour while the scrim's window is in front."""
    expect = ctx.expect
    SCRIM = 0x82000000   # M1_SCRIM_COLOR: tools/pod_ui.py PL_DIM #00000082 as a color_t word
    m = Sheet().m; view0 = m.alloc(0x80)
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

    def bar_scrim(win, scrim, on):
        m.call(PSYMS['m1_bar_scrim'], a0=win, a1=scrim, a2=on, count=200000)
        return bar_inval(m.calls)

    expect(tick() == 0 and (m.bar, O['EVT_AFTER_PAINT']) not in m.bound, 'before any scrim: the tick neither listens nor repaints')
    expect(bar_scrim(m.window, view0, 1) == 1 and (m.bar, O['EVT_AFTER_PAINT']) in m.bound, 'a scrim shows: the bar is listened to and repainted at once')
    expect(bar_paint() == [(SCRIM, 0, 0, 320, SY0)], 'the bar\'s paint ends with the scrim\'s colour over all of it (the clock and the icons under it too)')
    expect(tick() == 0, 'steady: the tick repaints nothing')
    expect(bar_scrim(0, view0, 0) == 1 and bar_paint() == [], 'the scrim goes: the bar is repainted lit')
    expect(tick() == 0, 'and the tick has nothing to do')
    bar_scrim(m.window, view0, 1); bar_paint()
    other = m.alloc(0x80); m.children[m.wm].append(other); m.top_main = other
    expect(tick() == 1 and bar_paint() == [] and tick() == 0, 'another page in front with the scrim still shown: the next tick repaints the bar lit, once')
    m.page_window = m.top_main = m.window
    expect(tick() == 1 and len(bar_paint()) == 1, 'the page in front again: dimmed by the next tick')
    # a second scrim (pod_confirm_dialog's view) on the page: two darken the bar twice, as they do the page; closing one leaves one layer
    view = m.alloc(0x80)
    expect(bar_scrim(m.window, view, 1) == 1 and bar_paint() == [(SCRIM, 0, 0, 320, SY0)] * 2, 'a confirm over it: the bar gets two layers, as the page under both scrims')
    expect(tick() == 0, 'steady with two layers: the tick repaints nothing')
    expect(bar_scrim(0, view, 0) == 1 and len(bar_paint()) == 1, 'the confirm closes: the bar stays dimmed once')
    expect(bar_scrim(0, view, 0) == 0 and bar_scrim(m.window, view0, 1) == 0, 'hiding a scrim that is not shown, or showing one again, repaints nothing')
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
    expect(bar_scrim(m.window, 0, 1) == 0, 'no scrim: nothing')

def icon_tests(ctx):
    """9. Each menu draws one family of icons: a "..." card's rows mod_icons.menu_icon's, a bottom sheet's SHEET_ICONS (by lvmenu.c's map). A row that names another family stands out by its size."""
    import mod_icons, re
    expect = ctx.expect
    card = {n for n, v in mod_icons.SONGS_IMAGES.items() if v[2] is None} | {n for n, _ in mod_icons.PL_MENU_ICONS}
    sheet = {n for n, *_ in mod_icons.SHEET_ICONS}
    patch = os.path.join(ROOT, 'patch')
    twin = dict(re.findall(r'\{"([^"]+)", "(pod_ic_sh_[^"]+)"\}', open(os.path.join(patch, 'lvgl', 'lvmenu.c')).read()))
    name = re.compile(r'"((?:pod_ic|rm_ic|pc_ic|pl_ic)_[a-z_]+|player_albuminfo|player_songerinfo|p_abrepeat)"')
    is_card = re.compile(r'lvm_card\(|rowmenu_open_rows\(&lvt\.pop|^int lva_choices\(|lvt_card_ic\[LVT_IC_UNFAV \+ 1\]', re.M)
    is_sheet = re.compile(r'lvm_sheet|lvk_add_choice\(|lvp_add_row\(|rm_words\(|rowmenu_row_t|->icon = |lvt_sheet_ic\[LVT_IC_UNFAV \+ 1\]')
    cards, sheets, bad = set(), set(), []
    for f in sorted(os.listdir(patch)):
        if not f.endswith('.c'): continue
        for body in re.split(r'^\}', open(os.path.join(patch, f)).read(), flags=re.M):
            names = set(name.findall(body))
            if is_card.search(body): cards |= names; bad += [(f, n) for n in sorted(names - card)]
            elif is_sheet.search(body): sheets |= names; bad += [(f, n) for n in sorted(names) if twin.get(n, n) not in sheet]
    expect(len(cards) > 25 and len(sheets) > 30 and not bad, f'every menu row has an icon of its menu\'s family ({len(cards)} card, {len(sheets)} sheet names; not: {bad})')
    size = {n: struct.unpack('>II', open(os.path.join(mod_icons.PNG, n + '.png'), 'rb').read()[16:24]) for n in card | sheet}
    expect(set(size.values()) == {(20, 20)}, f'all on the 20 px canvas ({[n for n in size if size[n] != (20, 20)]})')

SECTIONS = [asset_tests, bind_tests, menu_tests, goto_tests, fav_info_tests, source_tests, rows_tests, queue_tests, bar_scrim_tests, icon_tests]
