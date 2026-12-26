"""Songs (patch/songs.c, docs/modules/songs.md): the menu row and its fallback to the stock page, the asset (the glass navbar with Search / Sort / Select, the large title
and the flat pills in the content view, the rail, the bubble, the sort card, the select bar), the stock list read once and kept as an 8 byte index, the sections of the
Title order (the Initial byte: '*' digits, 'A'..'Z', '#' others, 0 = the title's first letter) and the plain list of every other order, the rows and the pinned header
painted from the stock list, the cover loader and the library lookup, the taps (play like the stock row, mark in select mode), the rail (grab, jump, bubble, disc),
the sort card (sort_flag as the stock dialog writes it), Search, the select mode with Delete (batch_delete_file on the stock selection vector) and Add (the stock
playlist picker), a stock list replaced under the page, the title that collapses into the navbar, the pills' centring and a library of 20,000 songs."""
import os, struct
from harness import *   # noqa: F401,F403  (test/patch.py initialises the harness before loading a module)

SCREEN_Y0 = 30 + 50
TOP, HDR, ROW, VIEW_H = O['SG_TOP'], O['SG_HDR_H'], O['LIST_ROW_H'], O['GRID_VIEW_H']
SORT_FLAG, SEL_VEC, NAV_TITLE, G_CLASS = pod.DATA['SORT_FLAG'][0], pod.DATA['SEL_VEC'][0], pod.DATA['NAV_TITLE'][0], pod.DATA['G_CLASS_TYPE'][0]
SHOWLIST = pod.DATA['PDEQ_SHOWLIST'][0]
ALL = O['CLASS_ALL_SONGS']
RAIL_X, RAIL_W = O['SG_RAIL_X'], O['SG_RAIL_W']
WIDGETS = ('btn_coverflow', 'btn_search', 'view_grid', 'sg_rail', 'sg_foot', 'sg_spin', 'sg_hname', 'sg_hname2', 'btn_return', 'btn_backtoplayer', 'btn_more', 'btn_select', 'btn_selall', 'btn_play', 'btn_shuffle', 'hd_play', 'hd_shuffle', 'sg_glyph', 'sg_play_text', 'sg_add', 'sg_del', 'sg_edel', 'sg_eplus', 'sg_hpencil',
           'label_title', 'sg_title', 'label_status', 'label_row_title', 'label_row_sub', 'label_row_dim', 'label_row_subdim', 'label_hdr', 'label_rail', 'label_rail_on', 'sg_bubble', 'sg_bubble_letter', 'sg_bar',
           *VS_WIDGETS, 'vs_item8', 'vs_label8', 'vs_glyph8', 'vs_item9', 'vs_label9', 'vs_glyph9')   # (slots 8 and 9: a playlist's Clean Up Playlist and Pin / Unpin Playlist rows, only in this asset and the Playlists page's)


def colour(i): return 0xff000000 | (i * 37 % 256) | (i * 59 % 256) << 8 | (i * 83 % 256) << 16
def key_path(artist, album): return art_file(album_key(artist, album))
def near(a, b, tol=2): return all(abs(((a >> s) & 255) - ((b >> s) & 255)) <= tol for s in (0, 8, 16, 24))


class SongsMachine(ListMachine):
    """The list machine: the text calls, the animator destroy, the stock selection vector and batch delete, the style setter of the pills.
    cf_page / stack: the artist's covers window patch/coverflow.c would report (coverflow_artist_page) and the window stack navigator_back pops
    (window_manager_get_top_window answers the last of it); None: no covers page, the mocks stay the base machine's."""
    cf_page = None
    stack = None

    def __init__(self, *a, **k):
        super().__init__(*a, **k)
        self.handlers[PSYMS['coverflow_artist_page']] = 'coverflow_artist_page'   # patch/coverflow.c, trapped

    snap = None
    fake = None   # the fake library source's state (SrcMachine in src_tests)

    def fake_sg(self, name, u):
        """The members of the fake lib_src_t (fake_sg_*; the struct and the nop blocks they point at are built by fake_source)."""
        a0, a1, a2, a3 = (u.reg_read(r) for r in (UC_MIPS_REG_A0, UC_MIPS_REG_A1, UC_MIPS_REG_A2, UC_MIPS_REG_A3))
        f = self.fake
        if name == 'fake_sg_list':   # (s, which, scope): a fresh deque of the records, NULL when empty
            f['asked'].append((a1, a2))
            f.setdefault('scopes', []).append(self.read_cstr(self.word(a2 + O['REC_TITLE'])) if a2 else None)
            recs = f['lists'].get(a1, [])
            return self.new_deque(recs) if recs else 0
        if name == 'fake_sg_play':   # (s, list, at, how, open, cls)
            f['plays'].append((a1, a2, a3, self.word(u.reg_read(UC_MIPS_REG_SP) + 20)))
            return f.get('play_ret', 0)
        if name == 'fake_sg_cover':   # (s, rec, key, path, cap): 1 the file is there, 0 asked, -1 none
            f['covers'].append(a2)
            path = '/mnt/mmc/.m1plus/subsonic/covers/%08x-168.jpg' % a2   # (the source's own file, named by the source: never the Cover Flow cache file of the key)
            self.u.mem_write(a3, path.encode() + b'\0')
            return 1 if path in self.present else (0 if f['ask'] else 0xffffffff)
        if name == 'fake_sg_row':   # (s, rec, out): the ls_row_t of the record (dl, pct, dsd, fav, offline)
            self.u.mem_write(a2, struct.pack('<5i', *f.get('rows', {}).get(a1, (0, 0, 0, 0, 0))))
            return 0
        if name == 'fake_sg_act':   # (s, rec, what)
            f['acts_dd'].append(sum(c[0] == 'deque_destroy' for c in self.calls)); f['acts'].append((a1, a2)); return f.get('act_ret', -1)
        if name == 'fake_sg_queue_row':   # (s, rec): a deque of one queue record (the stream address), or NULL
            f['queued'].append(a1)
            if f.get('queue_none'): return 0
            title = self.read_cstr(self.word(a1 + O['REC_TITLE']))
            return self.new_deque([self.record(album='Album', artist='Artist', path=f'http://nd.example/stream?id={title}', title=title, name=f'{title}.flac', rid=-1000 - len(f['queued']))])
        if name == 'fake_sg_gen': return f['gen']
        if name == 'fake_sg_gen_rows': return f.get('gen_rows', f['gen'])
        if name == 'fake_sg_dl_rows':   # (s, queued): the Downloaded list's own counter; *queued the rows at the top that are still to come
            if a1: self.setword(a1, f.get('dlq', 0))
            return f.get('dl_sig', 0)
        if name == 'fake_sg_state':   # (s, which, scope): LS_ST_*
            f.setdefault('states', []).append((a1, a2)); return f.get('state', 0)
        if name == 'fake_sg_complete': return f['complete'].get(a1, 1)
        return 0

    def stock_rows(self):
        """The library's records as the database would give them again: the page reverses the stock list in place (record contents swapped), so a second query must see the stock order, and a queue loadSongList
        builds is made of records of its own. snap holds each library record's first contents."""
        if self.snap is None: self.snap = {}
        for r in list(self.class_lists.get(ALL, ())) + list(self.songs):
            if r not in self.snap: self.snap[r] = bytes(self.u.mem_read(r, REC_SIZE))

    def restore_rows(self):
        for r, data in (self.snap or {}).items(): self.u.mem_write(r, data)

    def _hook(self, u, address, size, _):
        name = self.handlers.get(address)
        ret = None
        if name == 'loadLocalClassList' and u.reg_read(UC_MIPS_REG_A0) == ALL and hasattr(self, 'songs'):
            self.stock_rows(); self.restore_rows()   # (the next query sees the stock order again)
        elif name == 'loadSongList' and self.stock_songlist and self.snap and any(bytes(u.mem_read(r, REC_SIZE)) != d for r, d in self.snap.items()):
            self.calls.append(('loadSongList', self.read_cstr(u.reg_read(UC_MIPS_REG_A1)), u.reg_read(UC_MIPS_REG_A2), u.reg_read(UC_MIPS_REG_A3)))
            out, ret = [], -1
            key = (self.read_cstr(u.reg_read(UC_MIPS_REG_A1)), u.reg_read(UC_MIPS_REG_A2))
            for r in self.class_lists[ALL]:   # the database's rows again, in the stock order: a record of its own for each
                c = self.alloc(REC_SIZE); self.u.mem_write(c, self.snap[r]); self.setword(c + O['REC_CLASS'], u.reg_read(UC_MIPS_REG_A3)); out.append(c)
                if ret < 0 and (self.read_cstr(self.word(c + O['REC_NAME'])), self.word(c + O['REC_CUE_START'])) == key: ret = len(out) - 1
            self.deques[u.reg_read(UC_MIPS_REG_A0)] = out
        if ret is not None and name == 'loadSongList':
            u.reg_write(UC_MIPS_REG_V0, ret & 0xffffffff); u.reg_write(UC_MIPS_REG_PC, u.reg_read(UC_MIPS_REG_RA)); return
        ret = None
        if name and name.startswith('fake_sg_'): ret = self.fake_sg(name, u)
        elif name == 'coverflow_artist_page': ret = self.cf_page or 0
        elif name == 'window_manager_get_top_window' and self.stack is not None: ret = self.stack[-1] if self.stack else 0
        elif name == 'navigator_back' and self.stack is not None:
            self.calls.append(('navigator_back',)); self.stack.pop(); ret = 0
        if ret is None: return super()._hook(u, address, size, _)
        u.reg_write(UC_MIPS_REG_V0, ret & 0xffffffff); u.reg_write(UC_MIPS_REG_PC, u.reg_read(UC_MIPS_REG_RA))


def initial_of(title, kind=None):
    """The Initial byte the stock scan writes: '*' for a digit, the upper-case letter, '#' for the rest (0: never written)."""
    if kind is not None: return kind
    if title in INITIAL: return INITIAL[title]
    c = title[:1]
    return '*' if c.isdigit() else c.upper() if c.isascii() and c.isalpha() else '#'


def make_song(m, title, artist='Artist 0', album='Album 0', initial='auto', path=None, rid=1, big=False):
    ini = initial_of(title) if initial == 'auto' else initial
    if big:
        r = m.malloc(REC_SIZE); m.u.mem_write(r, bytes(REC_SIZE))
        def s(text):
            a = m.malloc(len(text.encode()) + 1); m.u.mem_write(a, text.encode() + b'\0'); return a
        m.setword(r + O['REC_ID'], rid); m.setword(r + O['REC_TYPE'], 8)
        for off, text in ((O['REC_PATH'], path or f'/mnt/mmc/m/{rid}.flac'), (O['REC_TITLE'], title), (O['REC_ALBUM'], album), (O['REC_ARTIST'], artist), (O['REC_NAME'], f'{rid}.flac')):
            m.setword(r + off, s(text))
    else:
        r = m.record(album=album, artist=artist, path=path or f'/mnt/mmc/m/{rid}.flac', title=title, name=f'{rid}.flac', rid=rid)
    if ini: m.u.mem_write(r + O['REC_INITIAL'], bytes([ord(ini) if isinstance(ini, str) else ini]))
    return r


def songs_machine(songs, sort=0, albums=(), cached=True, window=0x20001000, big=False, cover_missing=()):
    """The page's widgets as widget structs (window > list_view > scroll_view > view_grid, and the rail, for demo's own widget_to_local), the library's songs
    [(title, artist, album, initial)], and a cover file for every album (those in cover_missing excepted)."""
    m = SongsMachine()
    m.nav_asset = ui_asset('m1plus_songs')
    m.fs[AZRAIL_FILE] = b'1\n'   # Index Rail on: the rail tests below (the switch defaults on)
    m.window = window
    m.load_image = 0
    for w in WIDGETS: Machine.widget(m, w)
    m.canvas = m.alloc(0x80); m.oy_canvas = m.canvas
    m.images = {'p_default': (24, 24, bytes((0x40, 0x40, 0x40, 255)) * (24 * 24)), 'unselect': (26, 26, struct.pack('<I', 0xff111111) * 676),
                'selected': (26, 26, struct.pack('<I', 0xff2222ee) * 676)}
    m.setword(SORT_FLAG, sort)
    m.setword(SEL_VEC, m.alloc(8))
    m.lib = {}
    recs = []
    for i, sp in enumerate(songs):
        title, artist, album, ini = (list(sp) + [None] * 4)[:4] if not isinstance(sp, str) else (sp, None, None, None)
        artist, album = artist or f'Artist {i % 5}', album or f'Album {i % 5}'
        recs.append(make_song(m, title, artist, album, 'auto' if ini is None else ini, rid=i + 1, big=big))
        if cached and (artist, album) not in m.lib and (artist, album) not in cover_missing:
            p = key_path(artist, album); m.present.add(p); m.files[p] = 4096
            m.images['file://' + p] = (24, 24, struct.pack('<I', colour(len(m.lib))) * (24 * 24))
        m.lib.setdefault((artist, album), len(m.lib))
    m.songs = recs
    m.class_lists[ALL] = recs
    m.class_lists[O['CLASS_ALBUMS']] = [m.record(album=al, artist=ar, path=f'/mnt/mmc/lib/{n}.flac', rid=900 + n) for (ar, al), n in m.lib.items()] if not big else []
    for a, ar_al in albums: m.class_lists[O['CLASS_ALBUMS']].append(a)
    m.present.update(r for r in [f'/mnt/mmc/m/{i + 1}.flac' for i in range(len(recs))])
    m.stock_songlist = True
    win, lv, sv, view, rail = m.alloc(0x80), m.alloc(0x80), m.alloc(0x180), m.widgets['view_grid'], Machine.widget(m, 'sg_rail')
    m.u.mem_write(sv, bytes(0x180)); m.u.mem_write(rail, bytes(0x80))
    for w, y, h, parent in ((win, 30, 450, 0), (lv, 50, VIEW_H, win), (sv, 0, VIEW_H, lv)):
        for off, v in ((4, y), (8, 320), (0xc, h), (0x44, parent)): m.setword(w + off, v)
    m.setword(sv + 8, 310)
    m.widgets['songs_scrollview'] = sv
    for off, v in ((0, RAIL_X), (4, 50), (8, RAIL_W), (0xc, VIEW_H), (0x44, win)): m.setword(rail + off, v)
    for off, v in ((4, 0), (8, 320), (0xc, VIEW_H), (0x44, sv)): m.setword(view + off, v)
    m.setword(m.widgets['label_title'] + 8, 64)
    m.mem_geometry, m.live_scroll = True, frozenset({sv, rail})
    for n, t in (('btn_play', 'Play'), ('btn_shuffle', 'Shuffle'), ('sg_play_text', 'Play'), ('sg_add', 'Add to Playlist'), ('sg_del', 'Delete')): m.wtext[m.widgets[n]] = t   # the texts the asset gives them
    m.sv, m.rail, m.view = sv, rail, view
    return m


# in the stock Title order: symbols, digits ('*'), then the letters, a CJK title under its pinyin initial (春 -> C, INITIAL below)
TITLES = ['(Sittin\' On) The Dock', '1979', '99 Luftballons', 'Abbey Road', 'Aja', 'All Blues', 'Blue in Green', 'Bohemian Rhapsody', 'Come Together', 'Creep', '春よ、来い',
          'Dreams', 'Hotel California', 'Karma Police', 'Let It Be', 'Money', 'Take Five', 'Thriller', 'Zombie']
INITIAL = {'春よ、来い': 'C'}


def asset_tests(ctx):
    """The menu row, sort labels, geometry constants and icon assets."""
    expect, page = ctx.expect, ctx.page
    row = next(i for i, r in enumerate(page.rows) if r.label == 'Songs')
    expect(page.rows[row].action == pod_pages.ACT_SONGS == O.get('ACT_SONGS', 18) and pod_pages.SONGS in pod_pages.PAGES and pod_pages.SONGS.key == 'm1plus_songs',
           'the menu\'s Songs row opens our page (ACT_SONGS), which is in the page table')
    expect(pod_pages.SONGS_SORT_KEYS == ('Title', 'File Name', 'Format', 'Recently Added') and 'SG_SORT_ROWS' not in O and not hasattr(pod_pages, 'SORT_MENU'),
           'the Sort card lists Title, File Name, Format and Recently Added (sort_flag 0, 1, 2 and 3 / 4); the stock sort dialog\'s five labels are gone')
    expect(pod_pages.SETTING_FILES.index('songs-sort-rev') == pod_pages.SETTING_FILES.index('composers-sort') + 1 and pod_pages.SETTING_FILES.count('songs-sort-rev') == 1,
           'the direction file songs-sort-rev is on the Settings Files page, after the other pages\' order files')
    expect('NAV_SEARCH_X' not in O and O['NAV_TITLE_X'] == 58 and O['NAV_CF_X'] == 168 and (RAIL_X, RAIL_W) == (284, 36),
           'the navbar and rail geometry constants')
    expect(O['PH_TOP'] == O['PH_PILL_Y'] + O['SG_PILL_H'] + (O['SG_TOP'] - O['SG_PILL_Y'] - O['SG_PILL_H']) and O['PH_COVER_Y'] + O['PH_COVER'] < O['PH_NAME_Y']
           and O['PH_PILL_Y'] == O['PH_NAME_Y'] + O['PH_NAME_H'] + 16 and O['PH_COLLAPSE'] == O['PH_NAME_Y'] + O['PH_NAME_H'] and O['PH_COVER_X'] * 2 + O['PH_COVER'] == 320,
           'the header\'s numbers stack: the cover centred, the name, the pills 16 px under it, the rows start as far under the pills as the library\'s do')
    import mod_icons
    expect(mod_icons.NAV_VIEW['pod_nav_select'] == mod_icons.NAV_VIEW['pod_nav_selectl'] == 'list-checks' and mod_icons.NAV_VIEW_POS['pod_nav_select'] == 'middle' and mod_icons.NAV_VIEW_POS['pod_nav_selectl'] == 'left',
           'Select\'s glyph is the one the album page and Folders use (Lucide list-checks): a left cap, and a middle piece after Search / Cover Flow')
    gw, gh, gr = mod_icons.GLASS_VIEWSORT4
    xx = os.path.join(WORK, 'rootfs', 'release/assets/default/raw/images/xx')
    raw_ = open(os.path.join(xx, 'vs_glass4.png'), 'rb').read()
    expect(raw_ == open(os.path.join(mod_icons.PNG, 'vs_glass4.png'), 'rb').read() and same_pixels(raw_, mod_icons.glass_image(gw, gh, gr, fill=mod_icons.GLASS_SHEET_FILL)) and gh == 4 * 50,
           'vs_glass4.png (the four-row card the payload picks) is the generator output')
    expect(not hasattr(mod_icons, 'GLASS_SORT') and not os.path.exists(os.path.join(mod_icons.PNG, 'sg_glass.png')) and not os.path.exists(os.path.join(xx, 'sg_glass.png'))
           and os.path.exists(os.path.join(mod_icons.PNG, 'pl_glass.png')),
           'the old Songs sort glass (sg_glass) is gone; the Playlists glass stays for its own page')
    expect(all(os.path.exists(os.path.join(xx, n + '.png')) for n in ('sg_play', 'sg_shuffle', 'sg_bar_add', 'sg_bar_del', 'sg_selall_glass', 'ah_shuffle', 'ah_shuffle_down', 'ah_pill', 'ah_pill_down', 'ah_play')),
           'the Songs and playlist header glyphs and pills are in the tree')


LISTS = [('Favorites', 'HOME_FAV', 'CLASS_FAV'), ('Recently Added', 'HOME_RECENTADD', 'CLASS_RECENTADD'), ('Recently Played', 'HOME_RECENT', 'CLASS_RECENT'),
         ('Most Played', 'HOME_MOST', 'CLASS_OFTEN'), ('Hi-Res', 'HOME_HIRES', 'CLASS_HIRES')]


def list_machine(titles, cls=None, **kw):
    """songs_machine whose songs are also the list of class cls; the large title full width as in the asset."""
    m = songs_machine(titles, **kw)
    if cls is not None: m.class_lists[cls] = list(m.songs)
    m.setword(m.widgets['sg_title'] + 8, O['SG_TITLE_W'])
    m.setword(m.widgets['sg_hname'] + 8, O['PH_NAME_W'])   # the playlist header's name label, as the asset sizes it
    return m


def fitted(text, room, px=8):
    """sg_fit's result under the machine's measure (px per character): the text, or its longest prefix that fits with the ellipsis (no space before it), as the
    payload's UTF-8 reads back (latin-1 chars)."""
    if px * len(text) > room: text = text[:room // px - 1].rstrip(' ') + '…'
    return text.encode('utf-8').decode('latin-1')


def fake_source(m, lists, complete=None, ask=False, rows=None, caps=7):
    """A lib_src_t of Python-handled members in m (names fake_sg_*): lists is {which: [records]}, complete {which: 0/1}, ask: a missing cover is "asked" (0), else none (-1);
    caps: lib_src_t.caps (the stock-only controls the page may show: 7 is all of them). Returns its address."""
    m.fake = dict(lists=lists, complete=complete or {}, asked=[], plays=[], covers=[], gen=1, ask=ask, rows=rows or {}, acts=[], acts_dd=[], queued=[])
    src = m.alloc(0x48)
    m.u.mem_write(src, bytes(0x48)); m.setword(src, m.cstr('fake_sg')); m.setword(src + 48, caps)
    for i, n in enumerate(('list', 'rec_id', 'play', 'cover', 'seconds', 'row', 'act', 'gen', 'complete')):
        block = m.alloc(16)   # nop; the trap at its address answers
        m.u.mem_write(block, bytes(16))
        if n in ('list', 'play', 'cover', 'gen', 'complete', 'row', 'act'): m.handlers[block] = f'fake_sg_{n}'
        m.setword(src + 4 * (i + 1), block)
    block = m.alloc(16)   # lib_src_t.queue_row (offset 44, after playing)
    m.u.mem_write(block, bytes(16)); m.handlers[block] = 'fake_sg_queue_row'
    m.setword(src + 44, block)
    block = m.alloc(16)   # lib_src_t.state (offset 56, after count)
    m.u.mem_write(block, bytes(16)); m.handlers[block] = 'fake_sg_state'
    m.setword(src + 56, block)
    block = m.alloc(16)   # lib_src_t.gen_rows (offset 60, after state)
    m.u.mem_write(block, bytes(16)); m.handlers[block] = 'fake_sg_gen_rows'
    m.setword(src + 60, block)
    block = m.alloc(16)   # lib_src_t.dl_rows (offset 64, after gen_rows)
    m.u.mem_write(block, bytes(16)); m.handlers[block] = 'fake_sg_dl_rows'
    m.setword(src + 64, block)
    return src


def src_records(m, titles, base=0):
    """The records of a non-stock source: synthetic ids (<= -2), a path that is never a file."""
    recs = []
    for i, t in enumerate(titles):
        r = make_song(m, t, f'Artist {i % 5}', f'Album {i % 5}', rid=-2 - base - i, path=f'nd://{base + i}')
        m.present.discard(f'nd://{base + i}'); recs.append(r)
    return recs


def playlist_world(titles, n=5, paths=None, retitle=None, gone=(), pid=7):
    """The library's songs (ids 1 ..), playlist pid 'Road' with rows (ids 201 ..) of its first n (paths: a row's own path where it is not the library's; retitle: its own title), playlist 3
    'Other' with the same songs (rows 301 ..), and their header records. m.load() is a page's own query, m.ask(fn, ...) a call with the calls it made."""
    m = list_machine(titles)

    def row(i, r, pl, p):
        rec = m.record(album=f'Album {i % 5}', artist=f'Artist {i % 5}', path=p, title=(retitle or {}).get(i, titles[i]) if r < 300 else titles[i], name=f'{i + 1}.flac', rid=r)
        m.setword(rec + O['REC_DISC'], pl)
        return rec
    lib = lambda i: f'/mnt/mmc/m/{i + 1}.flac'
    m.playlist_songs = {pid: [row(i, 201 + i, pid, (paths or {}).get(i, lib(i))) for i in range(n)], 3: [row(i, 301 + i, 3, lib(i)) for i in range(n)]}
    for hid, nm in ((pid, 'Road'), (3, 'Other')):
        h = m.record(path='', title=nm, name=nm, rid=hid); m.setword(h + O['REC_DISC'], hid); m.setword(h + O['REC_TYPE'], 4)
        m.playlists.append(h)
    for i in gone: m.present.discard(lib(i))
    m.present.add('/tmp/mmc_add'); m.card_mounted = True
    m.name = m.alloc(0x100); m.u.mem_write(m.name, b'Road\0')
    m.setword(pod.DATA['CLASSINFO'][0] + O['CLASSINFO_ARG'], pid)
    m.load = lambda: m.call(pod.FUNCTIONS['loadLocalClassList'][2], a0=O['CLASS_PLAYLIST_SONGS'], count=900000000)
    m.shown = lambda: m.deques[m.word(SHOWLIST)]

    def ask(fn, *a, **k):
        m.calls = []; r = m.call(PSYMS[fn], *a, count=900000000, **k)
        return r, list(m.calls)
    m.ask = ask
    m.load(); m.calls = []
    return m


DB = '/mnt/data/database.db'
gone_ids = lambda calls: [c[3] for c in calls if c[0] == 'toolsDeleteItemById' and c[1:3] == ('playlist', DB)]
updates = lambda calls: [c[2] for c in calls if c[0] == 'toolsUpdateDbTable' and c[1] == DB]
said = lambda calls: [c[1] for c in calls if c[0] == 'toast']
asked = lambda calls: [c[1] for c in calls if c[0] == 'confirm']


def clean_tests(ctx):
    """Clean Up Playlist (docs/modules/playlists.md "Clean Up Playlist"; patch/songs.c songs_clean, patch/songops.c so_gone_mark / so_clean): the check against the card (only paths under
    /mnt/mmc/), the guards (no card, a card that is not mounted, nothing missing), the repair (a missing row whose song the library has under another path gets that path: one UPDATE by the
    row's id; the twin by file name, CUE range and tags, its file on the card), the confirm text by count, No, Yes (toolsDeleteItemById on this playlist's rows alone: never a file, never
    another playlist) and the list read again."""
    expect = ctx.expect
    titles = ['Zed', 'Alpha', 'Mike', 'Bravo', 'Echo', 'Yankee', 'Delta', 'Kilo']
    path = lambda i: f'/mnt/mmc/m/{i + 1}.flac'   # the library's path of song i (its file there unless `gone`)
    old = lambda i: f'/mnt/mmc/old/{i + 1}.flac'   # where a moved song was when it went into the playlist
    rid = lambda i: 201 + i                         # playlist 7's row ids (a song row's id is over 100); playlist 3 holds the same songs as rows 301 ..
    paths_of = lambda m, pl: [m.read_cstr(m.word(r + O['REC_PATH'])) for r in m.playlist_songs[pl]]
    deleted = lambda calls: [c for c in calls if c[0] in ('toolsDeleteItemById', 'toolsUpdateDbTable', 'batch_delete_file', 'select_recordinit', 'set_selectindex')]   # anything written

    def page(gone=(), card=True, mounted=True, n=5, paths=None, retitle=None, titles=titles):
        m = playlist_world(titles, n, paths, retitle, gone)
        if not card: m.present.discard('/tmp/mmc_add')
        m.card_mounted = mounted
        return m

    def clean(m):
        """songs_clean over a page's songs_clean_t: get gives *pdeq_showlist and the page's bits, reload runs the query again."""
        m.bits = m.alloc(64); m.u.mem_write(m.bits, bytes(64)); m.reloads = 0
        get, reload = m.alloc(16), m.alloc(16)
        m.handlers[get], m.handlers[reload] = 'cl_get', 'cl_reload'
        inner = m._hook

        def hook(u, address, size, _):
            what = m.handlers.get(address)
            if what not in ('cl_get', 'cl_reload'): return inner(u, address, size, _)
            if what == 'cl_get':
                for a, v in zip((UC_MIPS_REG_A0, UC_MIPS_REG_A1, UC_MIPS_REG_A2), (m.word(SHOWLIST), len(m.shown()), m.bits)): m.setword(u.reg_read(a), v)
            else:
                m.reloads += 1; m.u.mem_write(m.bits, bytes(64))
                m.setword(SHOWLIST, m.new_deque(m.playlist_songs[7]))
            u.reg_write(UC_MIPS_REG_V0, 1); u.reg_write(UC_MIPS_REG_PC, u.reg_read(UC_MIPS_REG_RA))
        m._hook = hook
        c = m.alloc(16)
        for i, v in enumerate((7, m.name, get, reload)): m.setword(c + 4 * i, v)
        calls = m.ask('songs_clean', a0=c)[1]
        m._hook = inner
        assert not any(m.u.mem_read(m.bits, 64)), 'the check left marks'
        return calls

    # nothing missing; no card; a card that is in but not mounted
    calls = clean(page())
    expect(said(calls) == ['All songs are on the card'] and not asked(calls) and not deleted(calls)
           and [c[1] for c in calls if c[0] == 'access' and c[1].startswith('/mnt/mmc/m/')] == [path(i) for i in range(5)],
           'every file is there: each of the playlist\'s five paths is checked once, "All songs are on the card", no dialog, nothing removed')
    calls = clean(page(gone=(1, 3), card=False))
    expect(said(calls) == ['msg_nottf'] and not asked(calls) and not deleted(calls) and not any(c[0] == 'access' and c[1].startswith('/mnt/mmc/') for c in calls),
           'no card (/tmp/mmc_add): the stock "No TF Card Found", nothing checked, nothing removed')
    calls = clean(page(gone=(0, 1, 2, 3, 4), mounted=False))
    expect(said(calls) == ['Card not readable, nothing removed'] and not asked(calls) and not deleted(calls),
           'the card is in but /mnt/mmc is not its file system (every path looks missing): "Card not readable, nothing removed", no dialog')

    # missing rows: the confirm text by count; No removes nothing
    m = page(gone=(3,)); m.confirm_yes = False
    calls = clean(m)
    expect(asked(calls) == ['Remove 1 missing song from this playlist?'] and not deleted(calls) and not said(calls) and not m.reloads,
           f'one missing song: the confirm dialog in the singular; No removes nothing and reads nothing again ({asked(calls)})')

    # Yes: the missing rows leave this playlist by their own ids, the message, the list read again; the other playlist keeps its rows of the same songs
    m = page(gone=(1, 3)); m.confirm_yes = True
    flag = pod.DATA['DELETE_FLAG'][0]
    m.u.mem_write(flag, b'\0')
    calls = clean(m)
    expect(asked(calls) == ['Remove 2 missing songs from this playlist?'] and gone_ids(calls) == [rid(1), rid(3)] and not updates(calls) and 'batch_delete_file' not in [c[0] for c in calls],
           f'two missing songs whose file is nowhere, Yes: toolsDeleteItemById("playlist", the database, id) for rows 1 and 3, nothing rewritten, no batch delete ({gone_ids(calls)})')
    expect(said(calls) == ['Playlist cleaned up'] and m.reloads == 1 and len(m.shown()) == 3 and m.u.mem_read(flag, 1) == b'\x01',
           'then "Playlist cleaned up", the list is read again and stock\'s delete_flag is set as its own delete leaves it')
    expect(len(m.playlist_songs[3]) == 5 and not any(c[0] in ('remove', 'unlink') for c in calls), 'the other playlist still has its five rows (the same songs), and no file is removed')

    # every song of a small playlist missing on a mounted card: asked, not refused
    m = page(gone=(0, 1), n=2); m.confirm_yes = True
    calls = clean(m)
    expect(asked(calls) == ['Remove 2 missing songs from this playlist?'] and gone_ids(calls) == [rid(0), rid(1)], 'both songs of a playlist missing on a mounted card: the dialog, then both go')

    # a path that is not on the card is never checked or marked
    m = page(gone=(2,), paths={1: '/mnt/usb/a.flac', 4: ''}); m.confirm_yes = True
    calls = clean(m)
    expect(not any(c[0] == 'access' and c[1] in ('/mnt/usb/a.flac', '') for c in calls) and asked(calls) == ['Remove 1 missing song from this playlist?'] and gone_ids(calls) == [rid(2)],
           'a USB path and an empty path are not tested, counted or marked: only the card\'s missing row goes')

    # a row with a playlist's own id (100 or less) is never written
    m = page(gone=(1,)); m.setword(m.playlist_songs[7][1] + O['REC_ID'], 7); m.load(); m.confirm_yes = True
    calls = clean(m)
    expect(asked(calls) and not gone_ids(calls) and not updates(calls) and said(calls) == [], 'a missing row whose id is not a song row\'s (<= 100): asked about, but nothing is deleted or rewritten')

    # The repair. The folder was renamed: the playlist's rows 1 and 3 have the old paths, the library has the same songs (file name, tags) at new ones
    m = page(paths={1: old(1), 3: old(3)})
    calls = clean(m)
    q = [c[2] for c in calls if c[0] == 'toolsQueryDbTable']
    expect(q == ["select * from songtable where filename in ('2.flac','4.flac')"] and all(c[3] == 0x4e9698 and c[1] == DB for c in calls if c[0] == 'toolsQueryDbTable'),
           f'the library is asked once for the missing rows\' file names, with stock\'s song row callback ({q})')
    expect(updates(calls) == [f"update playlist set fileurl='{path(1)}' where id={rid(1)}", f"update playlist set fileurl='{path(3)}' where id={rid(3)}"] and not gone_ids(calls) and not asked(calls),
           f'each moved row gets the library\'s path by its own row id; nothing is asked or removed ({updates(calls)})')
    expect(said(calls) == ['2 songs updated'] and paths_of(m, 7) == [path(i) for i in range(5)] and m.reloads == 1 and ('deque_clear', m.word(pod.DATA['PDEQ_TOOLS_TMP'][0])) in calls,
           f'"2 songs updated", the playlist\'s rows all at the library\'s paths, the list read again, the query\'s rows cleared ({said(calls)})')
    calls = clean(m)
    expect(said(calls) == ['All songs are on the card'] and not deleted(calls), 'a second clean-up finds nothing to do')
    expect(said(clean(page(paths={1: old(1)}))) == ['1 song updated'], 'one row repaired: the singular')

    # repaired and missing together: the repair first, then the question for what is left; No keeps the repair
    for yes in (True, False):
        m = page(paths={1: old(1)}, gone=(3,)); m.confirm_yes = yes
        calls = clean(m)
        expect(updates(calls) == [f"update playlist set fileurl='{path(1)}' where id={rid(1)}"] and asked(calls) == ['Remove 1 missing song from this playlist?']
               and [c[0] for c in calls if c[0] in ('toolsUpdateDbTable', 'confirm')] == ['toolsUpdateDbTable', 'confirm']
               and gone_ids(calls) == ([rid(3)] if yes else []) and said(calls) == (['Playlist cleaned up'] if yes else ['1 song updated']),
               f'one moved, one gone, {"Yes" if yes else "No"}: the path is rewritten before the dialog; {"the gone row leaves, one message" if yes else "nothing leaves, the repair is reported"} ({said(calls)})')

    # not the same song: another title, a twin whose file is not on the card, the same path, a CUE track
    def no_twin(m, why):
        m.confirm_yes = False
        calls = clean(m)
        expect(not updates(calls) and asked(calls) == ['Remove 1 missing song from this playlist?'], why + ': no repair, the row is asked about')
    no_twin(page(paths={1: old(1)}, retitle={1: 'Another take'}), 'a library song with that file name but another title')
    no_twin(page(paths={1: old(1)}, gone=(1,)), 'a library row whose own file is not on the card')
    no_twin(page(gone=(1,)), 'the library\'s row at the row\'s own (missing) path')
    m = page(paths={1: old(1)}); m.setword(m.playlist_songs[7][1] + O['REC_CUE_START'], 5000); m.load()
    no_twin(m, 'a CUE track (its start set) against the plain file of that name')
    m = page(paths={1: old(1)}); m.setword(m.songs[1] + O['REC_PATH'], m.cstr('/mnt/usb/2.flac')); m.present.add('/mnt/usb/2.flac')
    no_twin(m, 'the library has the song only under /mnt/usb/ (its file there)')

    # quotes in the file name and in the new path are doubled in both statements
    quoted = "/mnt/mmc/it's/Don't.flac"
    m = page(n=2, paths={1: "/mnt/mmc/old/Don't.flac"})
    m.setword(m.songs[1] + O['REC_PATH'], m.cstr(quoted)); m.present.add(quoted)
    for r in (m.songs[1], m.playlist_songs[7][1]): m.setword(r + O['REC_NAME'], m.cstr("Don't.flac"))
    m.load(); calls = clean(m)
    expect([c[2] for c in calls if c[0] == 'toolsQueryDbTable'] == ["select * from songtable where filename in ('Don''t.flac')"]
           and updates(calls) == [f"update playlist set fileurl='/mnt/mmc/it''s/Don''t.flac' where id={rid(1)}"] and paths_of(m, 7)[1] == quoted,
           f'a quote in the name and the path is doubled ({updates(calls)})')

    # a write that fails repairs nothing: the row is still missing and is asked about
    m = page(paths={1: old(1)}); m.update_fails = True; m.confirm_yes = False
    calls = clean(m)
    expect(len(updates(calls)) == 1 and asked(calls) and said(calls) == [] and paths_of(m, 7)[1] == old(1), 'an UPDATE that fails: no "updated" message, the row stays as it was')

    # many rows: the library is asked in chunks of 40 names
    m = page(n=90, paths={i: old(i) for i in range(90)}, titles=[f'Song {i:03d}' for i in range(90)])
    calls = clean(m)
    q = [c[2].count(',') + 1 for c in calls if c[0] == 'toolsQueryDbTable']
    expect(q == [40, 40, 10] and len(updates(calls)) == 90 and said(calls) == ['90 songs updated'] and paths_of(m, 7) == [path(i) for i in range(90)],
           f'90 moved rows: three queries (40, 40, 10 names), 90 rows rewritten ({q}, {len(updates(calls))})')

    # under the dialog: the card pulled; more files gone (only the row asked about is removed); one that came back stays
    m = page(gone=(1,)); m.confirm_yes = True
    m.on_confirm = lambda mm: mm.present.discard('/tmp/mmc_add')
    calls = clean(m)
    expect(asked(calls) and not deleted(calls) and not said(calls), 'the card taken out under the dialog: Yes removes nothing')
    m = page(gone=(1,)); m.confirm_yes = True
    m.on_confirm = lambda mm: [mm.present.discard(path(i)) for i in (0, 3)]
    calls = clean(m)
    expect(gone_ids(calls) == [rid(1)] and len(m.playlist_songs[7]) == 4,
           f'two more files gone under a dialog that asked about one song: that one row is removed, the others are left for the next clean-up ({gone_ids(calls)})')
    m = page(gone=(1, 3)); m.confirm_yes = True
    m.on_confirm = lambda mm: (mm.present.add(path(1)), mm.present.discard(path(0)))
    calls = clean(m)
    expect(gone_ids(calls) == [rid(3)], f'a file back under the dialog keeps its row, and a newly missing one is not removed in its place ({gone_ids(calls)})')


def rename_tests(ctx):
    """Rename Playlist (docs/modules/playlists.md "Rename Playlist"; patch/songs.c songs_rename, patch/songops.c so_rename_pl): unchanged, a duplicate, a quote, a failed statement; stock's
    navigation title, the times, a Home pin and the stored cover follow."""
    expect = ctx.expect
    import pod_pins_home as PH
    import pod_plcover as PC
    PINS, COVERS, META = '/mnt/mmc/.m1plus/home-pins', '/mnt/mmc/.m1plus/playlist-covers', '/mnt/data/m1plus/playlists-meta'
    titles = ['Zed', 'Alpha', 'Mike', 'Bravo', 'Echo']

    def page(**kw):
        m = playlist_world(titles, **kw)
        m.u.mem_write(NAV_TITLE, b'Road\0')   # as the Playlists page's tap leaves it
        return m
    rn = lambda m, s, pid=7: m.ask('songs_rename', a0=pid, a1=m.name, a2=0x100, a3=m.cstr(s))
    nav = lambda m: m.read_cstr(NAV_TITLE)
    m = page()
    r, calls = rn(m, 'Road')
    expect(r == 0 and not updates(calls) and not said(calls), 'the same name: nothing written, nothing said')
    r, calls = rn(m, 'Other')
    expect(r == 0 and not updates(calls) and said(calls) == ['msg_playlistexist'] and nav(m) == 'Road' and m.read_cstr(m.name) == 'Road',
           'another playlist\'s name: stock\'s "already exists", nothing written, the navigation title as it was')
    pin = [('p', 7, (11, 22, 0, 0), 'Road', ''), ('a', 0x1234, (5, 0, 0, 0), 'Blue', '')]
    m = page()
    m.fs[PINS] = PH.dump(pin)
    m.fs[COVERS] = PC.dump([(3, 1, 0, 5, (), 'Other'), (7, 3, 0, 0x77, ((1, 2, 3),), 'Road')])
    r, calls = rn(m, "Rock'n Roll")
    head = m.playlists[0]
    expect(r == 1 and updates(calls) == ["update playlist set filename='Rock''n Roll',name='Rock''n Roll' where id=7 and id=cd_num"] and not said(calls)
           and m.read_cstr(m.word(head + O['REC_TITLE'])) == m.read_cstr(m.word(head + O['REC_NAME'])) == m.read_cstr(m.name) == "Rock'n Roll",
           f'a new name: one statement on the header row, both name columns, the quote doubled; the page\'s copy follows ({updates(calls)})')
    expect(m.fs.get(META) == b"M1PLMETA 1\n7 0 %d 0 Rock'n Roll\n" % m.wall, f'the rename stamps the playlist as updated under its new name ({m.fs.get(META)})')
    expect(nav(m) == "Rock'n Roll", f'stock\'s navigation title follows, though the duplicate check\'s read wrote "Playlists" over it ({nav(m)!r})')
    expect(PH.parse(m.fs[PINS]) == [('p', 7, (11, 22, 0, 0), "Rock'n Roll", ''), pin[1]], f'the Home pin follows, in its place with its covers ({PH.parse(m.fs[PINS])})')
    expect(PC.parse(m.fs[COVERS]) == [(3, 1, 0, 5, (), 'Other'), (7, 3, 0, 0x77, ((1, 2, 3),), "Rock'n Roll")], 'the stored cover follows the new name (plc_rename), the other playlist\'s stays')
    m = page(pid=0)   # stock's first playlist has id 0
    r, calls = rn(m, 'Zero', 0)
    expect(r == 1 and updates(calls) == ["update playlist set filename='Zero',name='Zero' where id=0 and id=cd_num"], f'playlist 0 is renamed ({updates(calls)}, {said(calls)})')
    # a playlist past the first 100 (its id among the song rows' ids) is edited like any other, and its own row is never taken for a song's
    PID = 501
    m = page(pid=PID)
    r, calls = rn(m, 'High', PID)
    expect(r == 1 and updates(calls) == ["update playlist set filename='High',name='High' where id=501 and id=cd_num"] and not said(calls), f'playlist 501 is renamed ({updates(calls)})')
    row1 = m.playlist_songs[PID][1]
    row1_id = m.word(row1 + O['REC_ID'])
    r, calls = m.ask('songs_remove', a0=PID, a1=m.name, a2=row1)
    expect(r == 1 and gone_ids(calls) == [row1_id] and said(calls) == ['Removed from Playlist'], f'a song of playlist 501 leaves by its row id ({gone_ids(calls)})')
    r, calls = m.ask('songs_remove', a0=PID, a1=m.name, a2=m.playlists[0])
    expect(r == 0 and m.word(m.playlists[0] + O['REC_ID']) == PID and not gone_ids(calls) and not said(calls), 'the playlist\'s own row is refused')
    def reorder(ids, a, b):
        p = m.alloc(4 * len(ids))
        for i, v in enumerate(ids): m.setword(p + 4 * i, v)
        m.setword(STACK + 16, b); m.calls = []   # (the fifth argument)
        return m.call(PSYMS['so_reorder_rows'], a0=PID, a1=p, a2=len(ids), a3=a, count=4000000), updates(m.calls)
    ok, sql = reorder([502, 503, 504], 0, 2)
    want = ('SAVEPOINT so_reorder;' + ''.join(f'update playlist set id=-{i} where id={i} and cd_num=501;' for i in (502, 503, 504))
            + 'update playlist set id=504 where id=-502;update playlist set id=502 where id=-503;update playlist set id=503 where id=-504;RELEASE so_reorder;')
    expect(ok == 1 and sql == [want], f'its songs are reordered ({sql})')
    for ids in ([PID, 502, 503], [499, PID, 502], [499, 500, PID]):
        expect(reorder(ids, 0, 2) == (0, []), f'the row ids {ids} hold the playlist\'s own: refused, nothing written')
    m = page(); m.update_fails = True
    r, calls = rn(m, 'Trip')
    expect(r == 0 and said(calls) == ["Can't rename playlist"] and nav(m) == m.read_cstr(m.name) == 'Road', 'a statement that did not run: "Can\'t rename playlist", the name stays')
    expect(all(k in pod_i18n.TEXT and set(pod_i18n.TEXT[k]) == set(pod_i18n.LOCALES) for k in ("Can't reorder playlist", 'Remove from Playlist', 'Removed from Playlist', 'Remove %d song from this playlist?',
           'Remove %d songs from this playlist?', "Can't remove from playlist", 'Rename', 'Rename Playlist', "Can't rename playlist", 'Edit')), 'the texts exist in the 13 languages')


SECTIONS = [asset_tests, clean_tests, rename_tests]
