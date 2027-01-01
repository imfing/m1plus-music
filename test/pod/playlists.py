"""Playlists: the menu row, the page's structure (a stock list_view > scroll_view holding the one content view, the "..." button and its popup),
the playlists read from the stock query, the mosaic of each playlist's album covers (0, 1, 2, 3, 5+ albums; one source decoded per tick; a
playlist with no songs; the library lookup for an album whose track carries another artist), the names and track counts, the tap that opens a
playlist in the stock songs page, the loader that decodes nothing while the scroll_view moves, reading again when the window comes back to
the front, the empty page, and the menu's actions routed to the stock code (create, import, export, delete)."""
import os, struct
from harness import *   # noqa: F401,F403  (test/patch.py initialises the harness before loading a module)

VIEW_H = O['GRID_VIEW_H']
SVW, CW = 310, 320
CARD_WIDGETS = tuple(dict.fromkeys(VS_WIDGETS + ('vs_item8', 'vs_item9', 'vs_label8', 'vs_label9', 'vs_glyph8', 'vs_glyph9')))   # the shared "..." card's widgets (btn_more among them) and the Playlists asset's two extra action rows
CARD_TEXTS = ('Title', 'Date Added', 'Last Played', 'Updated', 'Grid', 'List') + tuple(pod_pages.PLAYLIST_MENU)   # vs_label0..9
REC_DISC = O['REC_DISC']
CLASSINFO = pod.DATA['CLASSINFO'][0]


def colour(i):
    """The flat colour of album i's cover (a 32 bit RGBA word, as the decoder leaves it)."""
    return 0xff000000 | (i * 37 % 256) | (i * 59 % 256) << 8 | (i * 83 % 256) << 16


def alb(i): return f'Artist {i}', f'Album {i}'


def key_path(artist, album): return art_file(fnv(fnv(O['FNV_SEED'], artist), album) or 1)


class LabelMachine(SelectMachine):
    """The menu labels' texts (label_text: handle -> text, widget_get_text's wide string) and their widths (measure: text -> px, None: the
    measure fails and returns 0), as widget_measure_text returns them (a float in $f0)."""

    def __init__(self):
        super().__init__()
        self.label_text, self.measure, self.measured = {}, None, []
        self.db = {'/mnt/data/database.db': [100, 0, 4096]}   # path -> [mtime, nsec, size]: what __xstat answers (the page's database signature)
        for n in ('widget_get_text', 'widget_measure_text'):
            self.handlers[pod.FUNCTIONS[n][2]] = n

    def _hook(self, u, address, size, _):
        name = self.handlers.get(address, '')
        a0, a1, a2 = u.reg_read(UC_MIPS_REG_A0), u.reg_read(UC_MIPS_REG_A1), u.reg_read(UC_MIPS_REG_A2)
        if name.startswith('fake_pl_'):
            ret = self.fake_pl(name, a0, a1, a2, u.reg_read(UC_MIPS_REG_A3), self.word(u.reg_read(UC_MIPS_REG_SP) + 16), self.word(u.reg_read(UC_MIPS_REG_SP) + 20))
            u.reg_write(UC_MIPS_REG_V0, ret & 0xffffffff); u.reg_write(UC_MIPS_REG_PC, u.reg_read(UC_MIPS_REG_RA))
            return
        if name == 'widget_get_text':
            t, ret = self.label_text.get(a0), 0
            if t is not None:
                ret = self.alloc(4 * len(t) + 4); self.u.mem_write(ret, struct.pack(f'<{len(t) + 1}I', *map(ord, t), 0))
            u.reg_write(UC_MIPS_REG_V0, ret); u.reg_write(UC_MIPS_REG_PC, u.reg_read(UC_MIPS_REG_RA))
            return
        if name == 'widget_measure_text':
            n = 0
            while self.word(a1 + 4 * n): n += 1
            t = ''.join(map(chr, struct.unpack(f'<{n}I', self.u.mem_read(a1, 4 * n)))) if n else ''
            w = float(self.measure(t)) if self.measure and t else 0.0
            self.measured.append((a0, t))
            u.reg_write(UC_MIPS_REG_F0, struct.unpack('<I', struct.pack('<f', w))[0]); u.reg_write(UC_MIPS_REG_PC, u.reg_read(UC_MIPS_REG_RA))
            return
        return super()._hook(u, address, size, _)


    FAKE = ('list', 'rec_id', 'play', 'cover', 'seconds', 'row', 'act', 'gen')

    def fake_src(self):
        """A lib_src_t of fake_pl_ functions (a `jr ra` each at a trapped address) over the machine's playlists (self.playlists, self.playlist_songs): list, rec_id, play, cover (the
        cache file by key: 1 present, 0 asked while the key is in fake_ask, else -1), gen (fake_gen). Calls land in self.fake_calls."""
        self.fake_calls, self.fake_ask, self.fake_gen = [], set(), 5
        self.top_main = self.window   # m1_is_top: the page is in front (the shared cover poll only runs then)
        self.fake_song_ret = -1   # what songs_open_src_in answers: -1 (the page did not open, the playlist plays), 0 (opened)
        self.fake_state_all = 0   # what src->state(LS_PLAYLISTS, NULL) answers (LS_ST_*)
        self.fake_no_list, self.playlist_counts = set(), {}   # playlists whose tracks are not cached yet, and the sync's songCounts
        src = self.alloc(60)
        self.u.mem_write(src, bytes(60))
        self.setword(src, self.cstr('fake'))
        for i, f in enumerate(self.FAKE):
            a = self.alloc(8); self.u.mem_write(a, struct.pack('<II', 0x03e00008, 0))
            self.handlers[a] = 'fake_pl_' + f
            self.setword(src + 4 * (i + 1), a)
        a = self.alloc(8); self.u.mem_write(a, struct.pack('<II', 0x03e00008, 0))
        self.handlers[a] = 'fake_pl_count'
        self.setword(src + 52, a)   # lib_src_t.count (offset 52, after caps)
        a = self.alloc(8); self.u.mem_write(a, struct.pack('<II', 0x03e00008, 0))
        self.handlers[a] = 'fake_pl_state'
        self.setword(src + 56, a)   # lib_src_t.state (offset 56, the last member)
        self.fake_src_ptr = src
        self.handlers[PSYMS['songs_open_src_in']] = 'fake_pl_songs'   # the playlist's Songs page: recorded, not run
        return src

    def fake_pl(self, name, a0, a1, a2, a3, s0, s1):
        if name == 'fake_pl_list':   # (s, which, scope)
            self.fake_calls.append(('list', a1, a2))
            if a1 != 3: return 0
            if not a2: return self.new_deque(self.playlists) if self.playlists else 0
            pid = self.word(a2 + REC_DISC)
            if pid in self.fake_no_list: return 0   # (not fetched yet)
            sg = self.playlist_songs.get(pid)
            return self.new_deque(sg) if sg else 0
        if name == 'fake_pl_count':   # (s, which, scope): the sync's songCount while the list is not cached
            self.fake_calls.append(('count', a1, a2))
            if a1 != 3: return 0
            return self.playlist_counts.get(self.word(a2 + REC_DISC), 0)
        if name == 'fake_pl_state':   # (s, which, scope): a playlist whose tracks are not cached is loading
            if a1 == 3 and not a2:
                self.fake_calls.append(('state', a1, a2)); return self.fake_state_all   # the whole list
            return 1 if a1 == 3 and a2 and self.word(a2 + REC_DISC) in self.fake_no_list else 0
        if name == 'fake_pl_rec_id': return self.cstr('pl%d' % self.word(a1 + REC_DISC))
        if name == 'fake_pl_gen': return self.fake_gen
        if name == 'fake_pl_cover':   # (s, rec, key, path, cap)
            p = art_file(a2)
            self.fake_calls.append(('cover', a2))
            if p in self.present:   # (the source's file: Navidrome's folder, named by the 8 hex digits of the key the page reads it back by)
                n = '/mnt/mmc/.m1plus/subsonic/covers/%08x-320.jpg' % a2
                self.present.add(n); self.files[n] = self.files.get(p, 4096)
                if 'file://' + p in self.images: self.images['file://' + n] = self.images['file://' + p]
                self.u.mem_write(a3, n.encode() + b'\0'); return 1
            return 0 if a2 in self.fake_ask else -1
        if name == 'fake_pl_play':   # (s, list, at, how, open, cls)
            self.fake_calls.append(('play', [self.read_cstr(self.word(r + O['REC_TITLE'])) for r in self.deques[a1]], a2, a3, s1))
            return 0
        if name == 'fake_pl_songs':   # songs_open_src_in (src, which, scope, title)
            self.fake_calls.append(('songs', a0 == self.fake_src_ptr, a1, self.read_cstr(self.word(a2 + O['REC_TITLE'])), self.read_cstr(a3)))
            return self.fake_song_ret
        return 0


class PM:
    """A machine with the page's widgets as widget structs (window > list_view > scroll_view > view_grid, for demo's own widget_to_local), the library's
    albums (cover files for the albums not in `missing`), and the playlists given as [(id, name, [album numbers of its songs])]."""

    def __new__(cls, lists, albums=8, missing=(), other_artist=(), window=0x20001000):
        m = LabelMachine()
        m.nav_asset = ui_asset('m1plus_playlists')
        m.fs[SORT_FILE] = b'0\n'
        m.load_image = 0
        for w in ('btn_return', 'btn_backtoplayer', 'label_row_title', 'label_row_sub', 'view_grid', 'label_status', 'label_grid_title', 'label_grid_sub', 'label_title', 'pl_title', 'img_nb_fade', 'btn_selall', 'pl_bar', 'pl_del', 'btn_plactions', 'pl_spin') + CARD_WIDGETS: Machine.widget(m, w)
        m.setword(m.widgets['label_title'] + 8, O['NAV_CF_X'] - O['NAV_TITLE_X']); m.setword(m.widgets['pl_title'] + 8, O['SG_TITLE_W'])   # the labels' widths (az_fit cuts to them)
        m.label_text[m.widgets['pl_del']] = 'Delete'   # the text the asset gives the pill
        for i, text in enumerate(CARD_TEXTS): m.label_text[m.widgets[f'vs_label{i}']] = text
        for i in range(4): m.label_text[m.widgets[f'vs_sub{i}']] = 'A–Z'
        m.canvas = m.alloc(0x80); m.oy_canvas = m.canvas
        m.images = {'p_default': (24, 24, bytes((0x40, 0x40, 0x40, 255)) * (24 * 24)), 'unselect': (26, 26, struct.pack('<I', 0xff111111) * 676),
                    'selected': (26, 26, struct.pack('<I', 0xff2222ee) * 676)}
        m.lib = [m.record(album=alb(i)[1], artist=alb(i)[0], path=f'/mnt/mmc/m/{i}/1.flac', rid=i + 1) for i in range(albums)]
        m.class_lists[O['CLASS_ALBUMS']] = m.lib
        for i in range(albums):
            if i in missing: continue
            p = key_path(*alb(i))
            m.present.add(p); m.files[p] = 4096
            c = colour(i)
            m.images['file://' + p] = (24, 24, struct.pack('<I', c) * (24 * 24))
        m.playlists, m.playlist_songs = [], {}
        for pid, name, songs in lists: PM.add(m, pid, name, songs, other_artist)
        # the page as widget structs, for the stock widget_to_local
        win, lv, sv = m.alloc(0x80), m.alloc(0x80), m.alloc(0x180)
        m.u.mem_write(sv, bytes(0x180))
        for w, y, h, parent in ((win, 30, 450, 0), (lv, 50, VIEW_H, win), (sv, 0, VIEW_H, lv)):
            for off, v in ((4, y), (8, 320), (0xc, h), (0x44, parent)): m.setword(w + off, v)
        m.setword(sv + 8, SVW)
        m.widgets['playlists_scrollview'] = sv
        view = m.widgets['view_grid']
        for off, v in ((4, 0), (8, CW), (0xc, VIEW_H), (0x44, sv)): m.setword(view + off, v)
        m.mem_geometry, m.live_scroll = True, frozenset({sv})
        m.sv = sv
        return m

    @staticmethod
    def rec(m, pid, name, songs=0):
        rec = m.record(album='', artist='', title=name, rid=pid)
        m.setword(rec + REC_DISC, pid)
        m.setword(rec + 0x28, m.cstr('p\t\t%d\t0' % songs))   # REC_META: a source's row data, "p<TAB>cover<TAB>songs<TAB>seconds"
        return rec

    @staticmethod
    def add(m, pid, name, songs, other_artist=()):
        m.playlists.append(PM.rec(m, pid, name, len(songs)))
        m.playlist_songs[pid] = [m.record(album=alb(a)[1], artist='Other' if a in other_artist else alb(a)[0], path=f'/mnt/mmc/m/{a}/1.flac',
                                          title=f'T{k}', rid=1000 + k) for k, a in enumerate(songs)]


SEL_VEC = pod.DATA['SEL_VEC'][0]


META = '/mnt/data/m1plus/playlists-meta'
MAGIC = b'M1PLMETA 1\n'
PLS_FILE = '/mnt/data/m1plus/playlists-sort'


def sort_tests(ctx):
    """The date orders and their times (patch/plmeta.c, docs/modules/playlists.md "Order"): the meta file's parse, write and refusals, the stamps, the four sort rows and their codes."""
    expect = ctx.expect
    NOW = 1800000000
    named = [(1, 'beta', [0]), (2, 'Alpha', [1, 2]), (3, '10 mix', [3]), (4, '2 mix', [4, 5, 6]), (5, 'Zed', [])]

    def fresh(content=None):
        m = PM(named)
        if content is not None: m.fs[META] = content
        return m
    def plm(m, fn, pid, *names):
        a = [m.cstr(n) for n in names] + [0, 0]
        r = m.call(PSYMS[fn], a0=pid, a1=a[0], a2=a[1], count=40000000)
        return r - (1 << 32) if r >= 1 << 31 else r
    def forget(m, pid, name):   # plm_forget_many with one playlist
        ids, names = m.alloc(4), m.alloc(4)
        m.setword(ids, pid); m.setword(names, m.cstr(name))
        r = m.call(PSYMS['plm_forget_many'], a0=1, a1=ids, a2=names, count=40000000)
        return r - (1 << 32) if r >= 1 << 31 else r
    def lines(m): return (m.fs.get(META) or b'').split(b'\n')[1:-1]
    def wrote(m): return ('rename', META + '.tmp', META) in m.calls

    # 1. The file: a magic line, one line per playlist (id added updated played name), a stamp is the clock or one past the largest stamp
    expect('playlists-meta' in pod_pages.SETTING_FILES and pod_pages.SETTING_FILES.index('playlists-meta') == pod_pages.SETTING_FILES.index('playlists-sort') + 1 and pod_pages.SETTING_FILES.count('playlists-meta') == 1,
           'playlists-meta is on the Settings Files page, after playlists-sort (patch/setfiles.c lists PLAYLISTS_META_FILE in the same place)')
    expect('{PLAYLISTS_META_FILE, K_PRESENT}' in open(os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))), 'patch', 'setfiles.c')).read(), 'patch/setfiles.c lists PLAYLISTS_META_FILE as K_PRESENT')
    m = fresh()
    expect(plm(m, 'plm_added', 2, 'Alpha') == 0 and m.fs[META] == MAGIC + b'2 %d %d 0 Alpha\n' % (NOW, NOW) and wrote(m), f'plm_added on no file: the magic line and the playlist\'s line, written through the .tmp file ({m.fs.get(META)})')
    expect(plm(m, 'plm_added', 4, '2 mix') == 0 and lines(m) == [b'2 %d %d 0 Alpha' % (NOW, NOW), b'4 %d %d 0 2 mix' % (NOW + 1, NOW + 1)],
           f'a second playlist in the same second is one past the largest stamp ({lines(m)})')
    expect(plm(m, 'plm_played', 2, 'Alpha') == 0 and lines(m)[0] == b'2 %d %d %d Alpha' % (NOW, NOW, NOW + 2), f'plm_played sets the played time only ({lines(m)})')
    expect(plm(m, 'plm_updated', 2, 'Alpha') == 0 and lines(m)[0] == b'2 %d %d %d Alpha' % (NOW, NOW + 3, NOW + 2), f'plm_updated sets the updated time only ({lines(m)})')
    m.wall = 1000
    expect(plm(m, 'plm_updated', 4, '2 mix') == 0 and lines(m)[1] == b'4 %d %d 0 2 mix' % (NOW + 1, NOW + 4), f'a clock far behind the file (unsynced) still stamps strictly above ({lines(m)})')
    m.wall = NOW
    expect(plm(m, 'plm_updated', 3, '10 mix') == 0 and lines(m)[2] == b'3 0 %d 0 10 mix' % (NOW + 5), f'a playlist with no entry (made before the file) gets one with no Date Added ({lines(m)})')
    m.calls = []
    expect(plm(m, 'plm_rename', 4, '2 mix', 'Two') == 0 and lines(m)[1] == b'4 %d %d 0 Two' % (NOW + 1, NOW + 6), f'plm_rename keeps the times under the new name and stamps updated ({lines(m)})')
    expect(plm(m, 'plm_rename', 7, 'x', 'Seven') == 0 and lines(m)[3] == b'7 0 %d 0 Seven' % (NOW + 7), f'a rename of a playlist with no entry makes one ({lines(m)})')
    m.calls = []
    expect(forget(m, 2, 'Other') == 0 and not wrote(m) and len(lines(m)) == 4, 'forget with another name (the id\'s entry is a stale one, not this playlist\'s) writes nothing')
    expect(forget(m, 2, 'Alpha') == 0 and wrote(m) and [l.split(b' ')[0] for l in lines(m)] == [b'4', b'3', b'7'], f'plm_forget removes the playlist\'s line and keeps the others in order ({lines(m)})')
    expect(forget(m, 9, 'None') == 0, 'a playlist with no entry is nothing to forget')

    # 2. A reused id: the entry of the deleted playlist is stale, ignored, and replaced at the next stamp
    m = fresh(MAGIC + b'3 1700000000 1700000001 1700000005 Old\n')
    expect(plm(m, 'plm_updated', 3, '10 mix') == 0 and lines(m) == [b'3 0 %d 0 10 mix' % NOW], f'an entry whose name differs is replaced, not extended: its times are not the new playlist\'s ({lines(m)})')
    m = fresh(MAGIC + b'3 1700000000 1700000001 1700000005 Old\n')
    expect(plm(m, 'plm_added', 3, 'New') == 0 and lines(m) == [b'3 %d %d 0 New' % (NOW, NOW)], 'Date Added of a playlist on a reused id replaces the stale entry')
    # a name over 63 bytes and control bytes are kept as the key sees them
    long_name = 'é' * 40
    m = fresh()
    expect(plm(m, 'plm_added', 1, long_name) == 0 and lines(m)[0].split(b' ', 4)[4] == ('é' * 31).encode() and plm(m, 'plm_played', 1, long_name) == 0 and len(lines(m)) == 1,
           'a name longer than 63 bytes is cut at a character boundary, the same key each time')

    # 3. Strict: a file that is there and is not ours is never written over
    bad = {
        'magic': b'M1PLMETA 2\n1 1 1 1 a\n', 'no magic line': b'1 1 1 1 a\n', 'no newline': MAGIC + b'1 1 1 1 a', 'leading zero': MAGIC + b'01 1 1 1 a\n',
        'a field short': MAGIC + b'1 1 1 a\n', 'letters': MAGIC + b'1 x 1 1 a\n', 'empty name': MAGIC + b'1 1 1 1 \n', 'no name': MAGIC + b'1 1 1 1\n',
        'control byte': MAGIC + b'1 1 1 1 a\x01b\n', 'id twice': MAGIC + b'1 1 1 1 a\n1 2 2 2 b\n', 'time too big': MAGIC + b'1 2147483648 1 1 a\n',
        'name too long': MAGIC + b'1 1 1 1 ' + b'a' * 64 + b'\n', 'too many lines': MAGIC + b''.join(b'%d 1 1 1 n\n' % k for k in range(641)),
        'two spaces': MAGIC + b'1  1 1 1 a\n', 'only magic cut': b'M1PLM',
    }
    for what, data in bad.items():
        m = fresh(data); m.calls = []
        r = plm(m, 'plm_played', 9, 'X')
        expect(r == -1 and m.fs[META] == data and not wrote(m), f'{what}: refused (-1), the file is as it was')
        expect(forget(m, 1, 'a') == -1 and plm(m, 'plm_added', 9, 'X') == -1 and m.fs[META] == data, f'{what}: forget and added refuse it too')
    for data in (b'', ):
        m = fresh(data)
        expect(plm(m, 'plm_played', 9, 'X') == 0 and lines(m) == [b'9 0 0 %d X' % NOW][:0] + [b'9 0 0 %d X' % NOW], 'an empty file holds nothing to lose: it is written')
    m = fresh(MAGIC + b'1 5 5 5 a\n'); m.fail.add(('read', META)); m.calls = []
    expect(plm(m, 'plm_played', 9, 'X') == -1 and m.fs[META] == MAGIC + b'1 5 5 5 a\n' and not wrote(m), 'a read error is not "no entries": nothing is written')
    m = fresh(MAGIC + b'1 5 5 5 a\n'); m.fail.add(('open', META)); m.calls = []
    expect(plm(m, 'plm_played', 9, 'X') == -1 and not wrote(m), 'an open error (not "no such file") writes nothing')
    m = fresh(MAGIC + b'1 5 5 5 a\n'); m.fail.add(('rename', META)); m.calls = []
    expect(plm(m, 'plm_played', 1, 'a') == -1 and m.fs[META] == MAGIC + b'1 5 5 5 a\n', 'a write that fails changes nothing: -1, the file as it was')
    m = fresh(); m.fail.add(('rename', META))
    expect(plm(m, 'plm_added', 1, 'a') == -1 and META not in m.fs, 'and no file appears')
    m = fresh(MAGIC + b'1 2147483647 1 1 a\n')
    expect(plm(m, 'plm_played', 2, 'b') == -1, 'no room above the largest possible stamp: nothing is written')
    m = fresh(MAGIC + b''.join(b'%d 1 1 1 n\n' % k for k in range(640)))
    expect(plm(m, 'plm_played', 5000, 'b') == -1 and plm(m, 'plm_played', 5, 'n') == 0, 'a full table takes no new playlist, but still changes a held one')

    # 4. The order: the saved codes, the directions, a playlist with no time after the others in both directions, ties by Title
    TITLE_ROWS = ['2 mix', '10 mix', 'Alpha', 'beta', 'Zed']
    meta = MAGIC + b'1 300 500 0 beta\n2 300 200 900 Alpha\n4 999 999 999 old\n5 200 0 50 Zed\n'

    def shown(saved=None, content=meta, rowids=None, fail=False, lists=named):
        """The names in the saved order: playlists_sort_read, then playlists_order over a copy of the stock list, as a page asks. m.none: Last Played and none was played."""
        nonlocal m
        m = PM(lists)
        if content is not None: m.fs[META] = content
        m.pl_rowids, m.pl_keys_fail = rowids or {}, fail
        if saved is not None: m.fs[PLS_FILE] = saved
        rev, none = m.alloc(4), m.alloc(4)
        sort = m.call(PSYMS['playlists_sort_read'], a0=rev, count=40000000)
        own = m.call(PSYMS['playlists_stock_list'], count=40000000)
        n = len(m.deques[own])
        m.setword(STACK + 16, none)   # the fifth argument
        order = m.call(PSYMS['playlists_order'], a0=own, a1=n, a2=sort, a3=m.word(rev), count=400000000)
        assert m.fs.get(META) == content, 'an order wrote the times'
        m.none = m.word(none)
        names = [m.read_cstr(m.word(r + O['REC_TITLE'])) for r in m.deques[own]]
        return [names[m.word(order + 4 * k)] for k in range(n)] if order else names
    ORDERS = {
        b'0\n': TITLE_ROWS, b'a\n': TITLE_ROWS[::-1],
        b'1\n': ['Alpha', 'beta', 'Zed', '2 mix', '10 mix'], b'b\n': ['10 mix', '2 mix', 'Zed', 'Alpha', 'beta'],
        b'2\n': ['Alpha', 'Zed', '2 mix', '10 mix', 'beta'], b'c\n': ['Zed', 'Alpha', '2 mix', '10 mix', 'beta'],
        b'3\n': ['beta', 'Alpha', 'Zed', '2 mix', '10 mix'], b'd\n': ['10 mix', '2 mix', 'Zed', 'Alpha', 'beta'],
    }
    for code, want in ORDERS.items():
        got = shown(code)
        expect(got == want and not m.none, f'playlists-sort {code!r}: {want} ({got})')
    for code in (b'e\n', b'4\n', b'junk', b'', b'1x'):
        expect(shown(code) == TITLE_ROWS, f'playlists-sort {code!r}: Title A-Z')
    # (the stock table's keys: none here, so every playlist is an empty one, keyed by its own id: 1 beta, 2 Alpha, 3 10 mix, 4 2 mix, 5 Zed)
    by_id = ['Zed', '2 mix', '10 mix', 'Alpha', 'beta']
    expect(shown(b'1\n', None) == by_id and shown(b'3\n', MAGIC) == by_id, 'no meta file, or no entries: every playlist is unstamped, so the order of the stock table\'s keys (here the ids)')
    expect(shown(b'1\n', MAGIC + b'junk') == by_id, 'an unreadable meta file: the keys of the stock table decide, the file untouched')
    # the keys of playlists that have no time (docs/modules/playlists.md "Order"): Date Added = the lowest row id of the playlist's songs, Updated = the highest, an empty playlist its own id
    # (below every song row); one statement for all playlists; never for Title or Last Played; a newer stamp beats any key; Oldest First is the exact reverse
    rows = {1: (110, 110), 2: (105, 108), 3: (120, 125), 4: (101, 130)}   # 5 (Zed) is empty
    keys_read = lambda: m.__dict__.get('pl_key_cbs')
    for code, want in ((b'1\n', ['10 mix', 'beta', 'Alpha', '2 mix', 'Zed']), (b'b\n', ['Zed', '2 mix', 'Alpha', 'beta', '10 mix']),
                       (b'3\n', ['2 mix', '10 mix', 'beta', 'Alpha', 'Zed']), (b'd\n', ['Zed', 'Alpha', 'beta', '10 mix', '2 mix'])):
        got = shown(code, MAGIC, rows)
        expect(got == want and keys_read() == [PSYMS['pl_key_row']] and m.queries.count("select cd_num,min(id),max(id) from playlist where id<>cd_num group by cd_num") == 1,
               f'{code!r}, no stamps: by the keys of the stock table, one statement with the payload\'s own row callback ({got})')
    # ids past the first 100 (pl_new_id) are playlists like any other: in the date orders, and an answer for a playlist the list does not have is skipped
    for code, want in ((b'1\n', ['Late', 'Empty', 'Low']), (b'3\n', ['Low', 'Late', 'Empty'])):
        got = shown(code, MAGIC, {2: (101, 1200), 333: (400, 5000), 900: (901, 950)}, lists=[(2, 'Low', [0]), (150, 'Empty', []), (900, 'Late', [1])])
        expect(got == want, f'{code!r}, playlist ids 150 and 900: {want} ({got})')
    for code in (b'0\n', b'a\n', b'2\n', b'c\n'):
        expect(shown(code, MAGIC, rows) == (TITLE_ROWS[::-1] if code == b'a\n' else TITLE_ROWS) and not keys_read() and m.none == (code in (b'2\n', b'c\n')),
               f'{code!r}: Title and Last Played never read the keys; with no time every playlist is the same, so Title A-Z, and Last Played says none was played')
    full = MAGIC + b'1 300 500 0 beta\n2 100 600 0 Alpha\n3 200 700 0 10 mix\n4 400 800 0 2 mix\n5 500 900 0 Zed\n'
    for code, want in ((b'1\n', ['Zed', '2 mix', 'beta', '10 mix', 'Alpha']), (b'd\n', ['beta', 'Alpha', '10 mix', '2 mix', 'Zed'])):
        got = shown(code, full, rows)
        expect(got == want and not keys_read(), f'{code!r}, every playlist stamped: by the times, the keys are not read ({got})')
    got = shown(b'1\n', MAGIC, {1: (150, 150)}, lists=[(0, 'Mid', []), (1, 'Top', [0]), (2, 'Low', [])])
    expect(got == ['Top', 'Low', 'Mid'], f'the playlist of id 0 (stock\'s first), empty: its key is 0, the oldest ({got})')
    mixed = MAGIC + b'1 300 500 0 beta\n5 200 0 0 Zed\n'   # beta: added and updated; Zed: added only
    for code, want in ((b'1\n', ['beta', 'Zed', '10 mix', 'Alpha', '2 mix']), (b'b\n', ['2 mix', 'Alpha', '10 mix', 'Zed', 'beta']),
                       (b'3\n', ['beta', '2 mix', '10 mix', 'Alpha', 'Zed']), (b'd\n', ['Zed', 'Alpha', '10 mix', '2 mix', 'beta'])):
        got = shown(code, mixed, rows)
        expect(got == want, f'{code!r}, some stamped: the stamped ones by time, then those with a key (the larger first); Oldest First is the reverse of that ({got})')
    ties = {1: (105, 110), 2: (105, 108), 3: (120, 125), 4: (101, 130)}
    expect(shown(b'1\n', MAGIC, ties) == ['10 mix', 'Alpha', 'beta', '2 mix', 'Zed'] and shown(b'b\n', MAGIC, ties) == ['Zed', '2 mix', 'Alpha', 'beta', '10 mix'], 'equal keys: Title A-Z in both directions')
    got = shown(b'1\n', MAGIC, {1: (110, 110), 7: (500, 500), 200: (300, 300)})
    expect(got == ['beta', 'Zed', '2 mix', '10 mix', 'Alpha'], f'a row of an id with no playlist, or out of the id range, is ignored ({got})')
    # the statement fails: as before the keys (a stamped playlist first in both directions, the rest by Title A-Z)
    for code, want in ((b'1\n', ['beta', 'Zed', '2 mix', '10 mix', 'Alpha']), (b'b\n', ['Zed', 'beta', '2 mix', '10 mix', 'Alpha']), (b'0\n', TITLE_ROWS)):
        got = shown(code, mixed, rows, fail=True)
        expect(got == want, f'{code!r}, the statement failed: Title for the unstamped ({got})')
    # Last Played: never played = after the others in both directions; one playlist has nothing to order, but still says whether it was played
    one = MAGIC + b'2 300 200 900 Alpha\n'
    got, got_r = shown(b'2\n', one, rows), shown(b'c\n', one, rows)
    expect(got == ['Alpha'] + [t for t in TITLE_ROWS if t != 'Alpha'] and got_r == got and not m.none, f'Last Played: the played one first in both directions, the rest by Title A-Z ({got}, {got_r})')
    for content, none in ((MAGIC, 1), (MAGIC + b'3 0 0 900 Solo\n', 0)):
        expect(shown(b'2\n', content, lists=[(3, 'Solo', [0])]) == ['Solo'] and m.none == none, f'one playlist, {"never played" if none else "played"}: unplayed is {none}')

    # 5. The saved order: written through a .tmp file
    write = lambda m, sort, rev: m.call(PSYMS['playlists_sort_write'], a0=sort, a1=rev, count=40000000)
    m = fresh()
    for sort, rev, code in ((0, 0, b'0\n'), (0, 1, b'a\n'), (1, 0, b'1\n'), (2, 1, b'c\n'), (3, 1, b'd\n')):
        expect(write(m, sort, rev) == 0 and m.fs.get(PLS_FILE) == code and ('rename', PLS_FILE + '.tmp', PLS_FILE) in m.calls, f'order {sort}{" reversed" if rev else ""} is saved as {code!r}')
    m.fail.add(('rename', PLS_FILE))
    expect(write(m, 0, 0) != 0 and m.fs.get(PLS_FILE) == b'd\n', 'a save that fails says so and leaves the file as it was')

    # 6. The stamp points: a new playlist, Import, Delete
    def make(m, r):
        m.create_ret = r
        return m.call(PSYMS['playlists_make'], a0=m.cstr('Mix'), count=40000000)
    m = fresh()
    expect(make(m, 5) == 5 and lines(m) == [b'5 %d %d 0 Mix' % (NOW, NOW)], f'New Playlist: its Date Added and Updated ({lines(m)})')
    m = fresh(MAGIC + b'5 100 100 0 old\n'); make(m, 5)
    expect(lines(m) == [b'5 %d %d 0 Mix' % (NOW, NOW)], 'a new playlist on a reused id replaces the old entry')
    for r, text in ((-1, 'msg_playlistfull'), (-2, 'msg_playlistexist')):
        m = fresh(); make(m, r)
        expect(META not in m.fs and ('toast', text, 1, 2000) in m.calls, f'a playlist that was not made ({text}) is not stamped')

    def imported(m, act, yes=True):
        """playlists_import with a page's copy of the list from before; act: what stock's Import does."""
        before = m.call(PSYMS['playlists_stock_list'], count=40000000)
        m.confirm_yes, m.on_import = yes, act
        m.call(PSYMS['playlists_import'], a0=before, count=400000000)
        return lines(m)

    IMP = '/mnt/mmc/_explaylist_data'
    m = fresh(MAGIC + b'3 100 100 0 10 mix\n')
    got = imported(m, lambda: (PM.add(m, 6, 'Imported A', [0]), PM.add(m, 7, 'Imported B', [1])))
    expect(got == [b'3 100 100 0 10 mix', b'6 %d %d 0 Imported A' % (NOW, NOW), b'7 %d %d 0 Imported B' % (NOW + 1, NOW + 1)],
           f'Import: only the playlists that were not there before are stamped, each its own time, in one write ({got})')
    # Import of a file named like a playlist: stock deletes that playlist and makes it again (maybe under another id); the times follow it and Updated is stamped, only on Yes (the
    # database may change meanwhile for other reasons: the player's history); a non-regular entry or another extension is not an import file
    for yes in (True, False):
        m = fresh(MAGIC + b'6 10 10 10 Gone\n2 50 60 70 Alpha\n3 100 150 120 10 mix\n')   # (6: a stale entry, of a playlist deleted earlier)
        m.listing[IMP] = [('10 mix.M3U8', 8), ('beta.m3u', 8), ('2 mix.m3u8', 4), ('Alpha.txt', 8), ('New.m3u8', 8)]
        def stock_import(m=m):
            m.playlists = [r_ for r_ in m.playlists if m.word(r_ + REC_DISC) != 3]
            PM.add(m, 6, '10 mix', [0]); PM.add(m, 7, 'New', [1])
        act, yes_ = stock_import, yes
        m.db['/mnt/data/database.db'] = [101, 0, 8192]   # (the database changes either way: the player's history, while the dialog is open)
        before = m.fs[META]; imported(m, act, yes_)
        if yes:
            expect(lines(m) == [b'2 50 60 70 Alpha', b'6 100 %d 120 10 mix' % (NOW + 1), b'1 0 %d 0 beta' % NOW, b'7 %d %d 0 New' % (NOW + 2, NOW + 2)],
                   f'Import (Yes): "10 mix" replaced under id 6 keeps its added and played times and is Updated, "beta" replaced (no entry) gets Updated, "New" its Date Added; "Alpha" (a .txt) '
                   f'and "2 mix" (not a regular file) are as they were; the stale entry on id 6 goes ({lines(m)})')
        else:
            expect(m.fs[META] == before and 'importPlayList' not in m.names(), f'Import answered No (while the database changed for another reason): nothing imported, nothing stamped ({lines(m)})')
    # stock stops at the first file it cannot make a playlist of (PL_MAX playlists: createPlayListItem -1) and still returns 1: the files from there on (in readdir order) were not imported
    m = fresh(MAGIC + b'3 100 150 120 10 mix\n')
    m.listing[IMP] = [('10 mix.m3u8', 8), ('Full.m3u8', 8), ('beta.m3u', 8)]
    def stock_import_full(m=m):
        m.playlists = [r_ for r_ in m.playlists if m.word(r_ + REC_DISC) != 3]
        PM.add(m, 6, '10 mix', [0])   # "Full" could not be made: stock stopped there, "beta" was never reached
    act, yes_ = stock_import_full, True
    imported(m, act, yes_)
    expect(lines(m) == [b'6 100 %d 120 10 mix' % NOW], f'Import that stopped at "Full" (no playlist of that name): "10 mix" before it is Updated, "beta" after it is not ({lines(m)})')
    said = lambda m: [c[1] for c in m.calls if c[0] == 'toast']
    expect(said(m) == ['Imported 1 of 3 playlists'], f'and it says how far it came, not "Successfully imported" ({said(m)})')
    # nothing could be made on an empty list, or a long generated name (an empty file name's, a high id): counted all the same
    m = PM([]); m.listing[IMP] = [('A.m3u8', 8), ('B.m3u', 8)]
    imported(m, lambda: None, True)
    expect(said(m) == ['Imported 0 of 2 playlists'], f'no playlist before and none after: 0 of 2 ({said(m)})')
    m = fresh(MAGIC); m.listing[IMP] = [('.m3u8', 8), ('Alpha.m3u8', 8)]
    imported(m, lambda m=m: PM.add(m, 1234567890, 'Playlist1234567890', []), True)
    expect(said(m) == ['msg_importsuccess'], f'"Playlist<id>" with a ten-digit id is found whole ({said(m)})')
    # a playlist past the first 100 gets another id when a file replaces it: its times, its cover and its Home pin go along; stale ones on that id go
    import pod_pins_home as PH, pod_plcover as PC
    PINS, PLC = '/mnt/mmc/.m1plus/home-pins', '/mnt/mmc/.m1plus/playlist-covers'
    for stale in (False, True):
        m = PM([(2, 'Alpha', [1]), (501, 'Road', [0]), (700, 'Trip', [2])]); m.present.add('/tmp/mmc_add'); m.card_mounted = True
        m.fs[META] = MAGIC + b'501 100 150 120 Road\n'
        m.fs[PINS] = PH.dump([('p', 501, (11, 0, 0, 0), 'Road', ''), ('p', 2, (22, 0, 0, 0), 'Alpha', '')] + [('p', 901, (33, 0, 0, 0), 'Gone', '')] * stale)
        m.fs[PLC] = PC.dump([(501, 3, 0, 0x77, ((1, 2, 3),), 'Road'), (700, 1, 0, 5, (), 'Trip')] + [(901, 1, 0, 6, (), 'Gone')] * stale)
        m.listing[IMP] = [('Road.m3u8', 8), ('Alpha.m3u8', 8)]
        def replaced(m=m):
            m.playlists = [r_ for r_ in m.playlists if m.word(r_ + REC_DISC) != 501]
            PM.add(m, 901, 'Road', [0])
        imported(m, replaced, True)
        expect(b'901 100 %d 120 Road' % (NOW + 1) in lines(m) and said(m) == ['msg_importsuccess'], f'its times are under the new id ({lines(m)}, {said(m)})')
        expect(PH.parse(m.fs[PINS]) == [('p', 901, (11, 0, 0, 0), 'Road', ''), ('p', 2, (22, 0, 0, 0), 'Alpha', '')], f'its Home pin follows, in its place ({PH.parse(m.fs[PINS])})')
        expect(sorted(PC.parse(m.fs[PLC])) == [(700, 1, 0, 5, (), 'Trip'), (901, 3, 0, 0x77, ((1, 2, 3),), 'Road')], f'its cover follows with its seed, the others stay ({PC.parse(m.fs[PLC])})')
    # the list full: the limit is named; the files of another kind are not counted, and a full list whose files were all taken is a plain success
    for names, text in ((['10 mix', 'Full', 'beta', 'Zed'], 'Imported 1 of 4 playlists (limit %d)' % O['PL_MAX']), (['10 mix', 'beta', 'Zed'], 'msg_importsuccess')):
        m = fresh(MAGIC)
        for k in range(O['PL_MAX'] - len(named)): PM.add(m, 1000 + k, f'More {k}', [])
        m.listing[IMP] = [(n + '.m3u8', 8) for n in names] + [('notes.txt', 8), ('folder.m3u8', 4)]
        imported(m, lambda: None, True)
        expect(said(m) == [text], f'{O["PL_MAX"]} playlists, the files {names}: {text!r} ({said(m)})')
    # stock's names: createPlayListItem cuts the name to 63 bytes (and calls an empty one "Playlist<its id>"), while checkPlayListByName looks for the whole one: such a file is
    # never a replacement, each Import makes another playlist of that name; when stock stopped at it (no new playlist of that name: one there from before does not count), "Alpha"
    # after it was not reached
    LONG = 'L' * 64
    for stem, made in ((LONG, LONG[:63]), ('', 'Playlist6')):
        for runs in (True, False):
            m = fresh(MAGIC + b'2 50 60 70 Alpha\n7 20 30 40 %s\n' % LONG[:63].encode()); PM.add(m, 7, LONG[:63], [])
            m.listing[IMP] = [(stem + '.m3u8', 8), ('Alpha.m3u8', 8)]
            act, yes_ = (lambda m=m, made=made: PM.add(m, 6, made, [0])) if runs else (lambda: None), True
            before = m.fs[META]; imported(m, act, yes_)
            if runs:
                expect(lines(m) == [b'2 50 %d 70 Alpha' % NOW, b'7 20 30 40 ' + LONG[:63].encode(), b'6 %d %d 0 %s' % (NOW + 1, NOW + 1, made.encode())],
                       f'Import of "{stem}.m3u8" ({len(stem)} bytes): "{made[:8]}..." made anew gets its Date Added, the one of that name there before stays as it was, "Alpha" after it '
                       f'(made again under its own id) is Updated ({lines(m)})')
            else:
                expect(m.fs[META] == before, f'Import that stopped at "{stem}.m3u8" ({len(stem)} bytes): nothing made, "Alpha" after it not reached ({lines(m)})')
    # a 63-byte name imported (stock makes that playlist again), then a 64-byte one sharing it (stock makes another of the same cut name): each file takes its own row, so the one
    # made again is Updated (under its own id, or its times moved to another) and the other gets its Date Added
    P63 = 'P' * 63
    for same in (True, False):
        m = fresh(MAGIC + b'7 20 30 40 %s\n' % P63.encode()); PM.add(m, 7, P63, [])
        m.listing[IMP] = [(P63 + '.m3u8', 8), (P63 + 'x.m3u8', 8)]
        def collide(m=m, same=same):
            if not same:   # (deleted, made again at the lowest free id: before the 64-byte file's)
                m.playlists = [r_ for r_ in m.playlists if m.word(r_ + REC_DISC) != 7]
                PM.add(m, 6, P63, [1]); PM.add(m, 8, P63, [0])
            else:
                PM.add(m, 6, P63, [0])
        act, yes_ = collide, True
        imported(m, act, yes_)
        p = P63.encode()
        want = [b'7 20 %d 40 %s' % (NOW, p), b'6 %d %d 0 %s' % (NOW + 1, NOW + 1, p)] if same else [b'6 20 %d 40 %s' % (NOW, p), b'8 %d %d 0 %s' % (NOW + 1, NOW + 1, p)]
        expect(sorted(lines(m)) == sorted(want), f'Import of a 63-byte name, then a 64-byte one sharing it ({"made again under its own id" if same else "made again under another id"}): '
               f'the replaced one is Updated, the other one new ({lines(m)})')
    def delete(m, marked, yes=True, takes=True):
        """playlists_delete of the playlists at the stock positions `marked`."""
        m.setword(SEL_VEC, m.alloc(8)); m.confirm_yes = yes
        if takes: m.on_batch_delete = lambda: setattr(m, 'playlists', [p_ for i, p_ in enumerate(m.playlists) if not m.sel_vec[i]])
        own = m.call(PSYMS['playlists_stock_list'], count=40000000)
        bits = m.alloc(4); m.setword(bits, sum(1 << i for i in marked))
        r = m.call(PSYMS['playlists_delete'], a0=own, a1=bits, a2=len(marked), count=400000000)
        return r, [l.split(b' ')[0] for l in lines(m)]
    three = MAGIC + b'1 100 100 0 beta\n2 200 200 0 Alpha\n4 400 400 0 2 mix\n'
    for takes in (True, False):
        r, left = delete(fresh(three), (3, 1), takes=takes)
        expect(r == 1 and left == ([b'1'] if takes else [b'1', b'2', b'4']), f'Delete {"takes" if takes else "does not take"} "2 mix" and "Alpha" out: {"their lines go, the others stay" if takes else "every line stays"} ({left})')
    m = fresh(three); r, left = delete(m, (3,), yes=False)
    expect(r == 0 and m.fs[META] == three and 'batch_delete_file' not in m.names(), 'a Delete the user did not confirm leaves the playlists and the file')
    m = fresh(three); r, left = delete(m, ())
    expect(r == 0 and ('toast', 'msg_delplaylistfailed', 1, 2000) in m.calls and 'confirm' not in m.names(), 'nothing marked: stock\'s message, no question')


SECTIONS = [sort_tests]
