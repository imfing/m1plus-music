"""What patch/folders.c keeps for the Folders page drawn by LVGL (patch/lvfolders.c, test/pod/lvgl.py folders_*; docs/modules/folders.md), called straight on a model of the stock page's
state (folder_enter / folder_back / folder_reload over the TREE): the order of a level, the queue of a row, CUE tracks, Delete, a row's cover, Home pins; and the built asset."""
import os, struct
from harness import *   # noqa: F401,F403  (test/patch.py initialises the harness before loading a module)
import preview_folders as PF   # the FO_* numbers of patch/folders.c
import pod_pins_home as H   # the pins file's model

SG = sibling('songs')
F = PF.F
SCREEN_Y0 = 30 + 50
ROW, VIEW_H, TOP = pod_ui.ROW_H, O['GRID_VIEW_H'], O['SG_TOP']
SC_YOFF = O['SC_YOFF']
SORT_FILE = '/mnt/data/m1plus/folders-sort'
LAYER, TITLE, M3U = (pod.DATA[k][0] for k in ('FOLDER_LAYER', 'FOLDER_TITLE', 'FOLDER_M3U'))
SHOWLIST, SEL_VEC, TMP = (pod.DATA[k][0] for k in ('PDEQ_SHOWLIST', 'SEL_VEC', 'PDEQ_TOOLS_TMP'))
T_LIST, T_SD, T_OTG, T_DIR, T_FILE = 1, 2, 3, 4, 8
WIDGETS = ('view_grid', 'btn_return', 'btn_backtoplayer', 'btn_select', 'btn_selall', 'btn_play', 'btn_shuffle', 'sg_add', 'sg_del', 'label_title', 'sg_title', 'label_status',
           'label_row_title', 'sg_bar', 'img_nb_fade', 'vs_item8', 'vs_label8', 'vs_glyph8') + VS_WIDGETS   # (slot 8: Pin Folder)
ICONS = ('pod_ic_folders', 'fo_ic_sd', 'pod_ic_usbmode', 'pod_ic_cdripper', 'pod_ic_playlists', 'fo_ic_file', 'pod_ic_nowplaying')
ROOT = [(T_SD, 'SD', '/mnt/mmc'), (T_OTG, 'OTG', '/mnt/usb'), (T_SD, 'CD Library', '/mnt/mmc/Ripper')]
TREE = {
    '/mnt/mmc': [(T_DIR, 'Blank'), (T_DIR, '.m1plus'), (T_DIR, 'Music'), (T_DIR, 'Podcasts'), (T_DIR, 'Sort'), (T_FILE, 'readme.mp3'), (T_FILE, '.hidden.flac')],
    '/mnt/mmc/Music': [(T_DIR, 'Kind of Blue'), (T_FILE, '01 So What.flac'), (T_FILE, '02 Freddie Freeloader.FLAC'), (T_FILE, '03 Blue in Green.flac'), (T_LIST, 'Mix.m3u8')],
    '/mnt/mmc/Music/Kind of Blue': [(T_FILE, 'a.flac')],
    '/mnt/mmc/Podcasts': [(T_DIR, '.cache')],   # only a dot name: the stock load lists it, our page shows "Empty folder"
    '/mnt/mmc/Sort': [(T_FILE, 'b.mp3'), (T_DIR, 'zeta'), (T_FILE, 'A.flac'), (T_FILE, '10 x.ogg'), (T_DIR, 'Alpha'), (T_FILE, '2 x.mp3'), (T_LIST, 'Mix.m3u8'), (T_FILE, 'c.FLAC'), (T_DIR, 'beta')],   # the listing order is not the name order
    # a CUE rip (cue_tests enters it; no storage lists it otherwise): stock's parser makes one record per TRACK, (type, TITLE, the image's file name, start, end), all with the image's path
    '/mnt/mmc/Cue': [(T_DIR, 'Scans'), (T_FILE, 'Zebra', 'B side.flac', 0, 300), (T_FILE, 'Apple', 'B side.flac', 300, 600), (T_FILE, 'Mango', 'B side.flac', 600, 0), (T_FILE, '01 intro.mp3'),
                     (T_FILE, 'Kiwi', 'A side.flac', 0, 200), (T_FILE, 'Fig', 'A side.flac', 200, 0)],
    '/mnt/mmc/Cue/Scans': [(T_FILE, 'x.flac')],
    '/mnt/mmc/Blank': [],   # nothing at all: toolsLoadDirectory returns 0
    '/mnt/mmc/.m1plus': [],
}


class FM(SG.SongsMachine):
    """The songs machine plus the stock folder page's state and functions (folder_enter, folder_back, folder_reload, is_folderplaying, is_playing) modelled on a tree of
    folders: the layer (1 = the storages), the path, the stack of offsets and the shown list, as the stock functions leave them in the stock globals."""
    playing = None   # the file is_playing says yes to: (name, url)
    playing_dir = None   # the url of the file the folder queue plays (is_folderplaying: a folder holding it)
    present_usb = False
    fail_list = False
    tld_cleared = False   # toolsLoadDirectory ran on an empty directory (it clears the queue deque 0xa08070, never the shown list)
    ptype = 0   # mclGetPlayType (the long press sheets' upnext_refusal)
    radio = 0   # rd_running

    def __init__(self, *a, **k):
        super().__init__(*a, **k)
        self.handlers[PSYMS['rd_running']] = 'rd_running'

    def f_children(self, path):
        """The records of directory `path` as toolsLoadDirectory lists them (the TREE's order), into the queue deque 0xa08070; the count (0: nothing, the deque is cleared)."""
        recs = []
        for type, name, *cue in TREE.get(path, []):
            r = self.record(path=f'{path}/{cue[0] if cue else name}', title=name if cue else '', name=name); self.setword(r + O['REC_TYPE'], type); recs.append(r)
        if not self.word(TMP): self.setword(TMP, self.new_deque())
        self.deques[self.word(TMP)] = recs
        return len(recs)

    def f_title(self, text): self.u.mem_write(TITLE, text.encode() + b'\0' + bytes(0x200 - len(text.encode()) - 1))

    def f_list(self):
        if self.layer <= 1:
            recs = []
            for type, name, url in ROOT:
                r = self.record(path=url, title='', name=name); self.setword(r + O['REC_TYPE'], type); recs.append(r)
        else:
            recs = []
            for type, name, *cue in TREE.get(self.path, []):
                r = self.record(path=f'{self.path}/{cue[0] if cue else name}', title=name if cue else '', name=name); self.setword(r + O['REC_TYPE'], type); recs.append(r)
                if cue: self.setword(r + O['REC_CUE_START'], cue[1]); self.setword(r + O['REC_CUE_END'], cue[2])
        self.shown = recs
        self.deques[self.shown_h] = recs
        self.setword(SHOWLIST, self.shown_h)
        self.setword(LAYER, self.layer)

    def f_enter(self, idx, y):
        if idx < 0:
            self.layer, self.path, self.offs = 1, '', [y]
            self.f_title('Folder'); self.f_list(); return 1
        rec = self.shown[idx]
        type, name, url = self.s32(rec + O['REC_TYPE']), self.read_cstr(self.word(rec + O['REC_NAME'])), self.read_cstr(self.word(rec + O['REC_PATH']))
        if type == T_FILE: return 8
        if self.layer <= 1:
            if url == '/mnt/usb' and not self.present_usb: return -3
            target = url
        else: target = f'{self.path}/{name}'
        if type == T_LIST and self.fail_list: return -1   # the m3u8 parse failed (0x4dc6b4)
        if TREE.get(target) == []: self.tld_cleared = True; return -1   # toolsLoadDirectory 0x5ec6ac cleared *0xa08070 and listed nothing: folder_enter 0x4dc528 strips the path again (0x4dc564: -1); layer, offsets, title and the shown list stay
        self.path = target
        self.layer += 1; self.offs.append(y); self.f_title(name); self.f_list(); return 1

    def f_back(self, out):
        self.layer -= 1
        if self.layer <= 0:
            self.setword(LAYER, 0); return 0
        if self.layer == 1: self.path, self.offs = '', []; self.f_title('Folder')
        else:
            self.path = self.path.rsplit('/', 1)[0]
            if self.layer == 2: self.f_title({'/mnt/mmc': 'SD'}.get(self.path, self.path.rsplit('/', 1)[-1]))
            else: self.f_title(self.path.rsplit('/', 1)[-1])
            self.setword(out, self.offs.pop())
        self.f_list(); return 1

    def _statx(self, u, intno, _):
        """The statx syscall (ft_statx): stx_mtime.tv_sec of the path from self.mtimes, STATX_MTIME in the mask; an unknown path fails."""
        path = self.read_cstr(u.reg_read(UC_MIPS_REG_A1))
        buf = self.word(u.reg_read(UC_MIPS_REG_SP) + 16)
        self.statx_paths.append(path)
        if path not in self.mtimes:
            u.reg_write(UC_MIPS_REG_A3, 1); u.reg_write(UC_MIPS_REG_V0, 2); return
        u.mem_write(buf, bytes(256)); u.mem_write(buf, struct.pack('<I', 0x40)); u.mem_write(buf + 112, struct.pack('<Q', self.mtimes[path]))
        u.reg_write(UC_MIPS_REG_A3, 0); u.reg_write(UC_MIPS_REG_V0, 0)

    def _hook(self, u, address, size, _):
        name = self.handlers.get(address, '')
        if name not in ('folder_enter', 'folder_back', 'folder_reload', 'is_folderplaying', 'is_playing', 'toolsLoadDirectory', 'mclGetPlayType', 'rd_running'): return super()._hook(u, address, size, _)
        a0, a1, a2, a3 = (u.reg_read(r) for r in (UC_MIPS_REG_A0, UC_MIPS_REG_A1, UC_MIPS_REG_A2, UC_MIPS_REG_A3))
        ret = None
        if name == 'folder_enter':
            self.calls.append(('folder_enter', struct.unpack('<i', struct.pack('<I', a0))[0], a1)); ret = self.f_enter(struct.unpack('<i', struct.pack('<I', a0))[0], a1)
        elif name == 'folder_back':
            self.calls.append(('folder_back',)); ret = self.f_back(a0)
        elif name == 'folder_reload':
            self.calls.append(('folder_reload',)); self.f_list(); ret = 1
        elif name == 'toolsLoadDirectory':
            path = self.read_cstr(a0); self.calls.append(('toolsLoadDirectory', path)); ret = self.f_children(path)
        elif name == 'mclGetPlayType': ret = self.ptype
        elif name == 'rd_running': ret = self.radio
        elif name == 'is_folderplaying':
            url = self.read_cstr(a0); self.calls.append(('is_folderplaying', url))
            ret = int(self.playing_dir is not None and self.playing_dir.startswith(url + '/'))
        elif name == 'is_playing':
            self.calls.append(('is_playing', a0, a1))
            ret = int(self.playing is not None and self.playing == (self.read_cstr(a2), self.read_cstr(a3)))
        if ret is None: return super()._hook(u, address, size, _)
        u.reg_write(UC_MIPS_REG_V0, ret & 0xffffffff); u.reg_write(UC_MIPS_REG_PC, u.reg_read(UC_MIPS_REG_RA))


def folder_machine(window=0x20001000, usb=False):
    m = FM()
    m.nav_asset = ui_asset('m1plus_folders')
    m.mtimes, m.statx_paths, m.copy_queue = {}, [], True
    m.u.hook_add(UC_HOOK_INTR, m._statx)
    m.window = window
    m.load_image = 0
    m.present_usb = usb
    m.layer, m.path, m.offs, m.shown = 0, '', [], []
    m.shown_h = m.new_deque()
    m.setword(SHOWLIST, m.shown_h)
    for w in WIDGETS: Machine.widget(m, w)
    m.canvas = m.alloc(0x80); m.oy_canvas = m.canvas
    m.images = {'unselect': (26, 26, struct.pack('<I', 0xff111111) * 676), 'selected': (26, 26, struct.pack('<I', 0xff2222ee) * 676)}
    for n in ICONS: m.images[n] = (24, 24, bytes((0xee, 0xee, 0xee, 255)) * (24 * 24))
    m.setword(SEL_VEC, m.alloc(8))
    m.stock_songlist = True
    win, lv, sv, view = m.alloc(0x80), m.alloc(0x80), m.alloc(0x180), m.widgets['view_grid']
    m.u.mem_write(sv, bytes(0x180))
    for w, y, h, parent in ((win, 30, 450, 0), (lv, 50, VIEW_H, win), (sv, 0, VIEW_H, lv)):
        for off, v in ((4, y), (8, 320), (0xc, h), (0x44, parent)): m.setword(w + off, v)
    m.setword(sv + 8, 310)
    m.widgets['folders_scrollview'] = sv
    for off, v in ((4, 0), (8, 320), (0xc, VIEW_H), (0x44, sv)): m.setword(view + off, v)
    m.setword(m.widgets['label_title'] + 8, 156); m.setword(m.widgets['sg_title'] + 8, O['SG_TITLE_W'])
    m.mem_geometry, m.live_scroll = True, frozenset({sv})
    for n, t in (('btn_play', 'Play'), ('btn_shuffle', 'Shuffle'), ('sg_add', 'Add to Playlist'), ('sg_del', 'Delete')): m.wtext[m.widgets[n]] = t
    m.sv, m.view = sv, view
    return m


def asset_tests(ctx):
    """1. The Folders page metadata, menu row, sort keys, icons and geometry constants."""
    expect = ctx.expect
    expect(pod_pages.FOLDERS.name == 'm1plus_folders_page' and pod_pages.FOLDERS in pod_pages.PAGES and pod_pages.FOLDERS.key == 'm1plus_folders',
           'the page is m1plus_folders (window m1plus_folders_page), in the page table')
    row = next(r for r in pod_pages.ITEMS if r.label == 'Folders')
    expect(row.action == pod_pages.ACT_FOLDERS == 37 and row.arg == pod_pages.HOME_FOLDER, 'the menu\'s Folders row is ACT_FOLDERS (the stock tile is its fallback)')
    expect(pod_pages.FOLDERS_SORT_KEYS[:3] == ('Name', 'Date Modified', 'Type') and len(pod_pages.FOLDERS_SORT_KEYS) == 4 and all(k in pod_i18n.TEXT for k in pod_pages.FOLDERS_SORT_KEYS),
           'the card\'s sort rows are Name, Date Modified and Type (translated; the fourth slot is the unused one)')
    expect('folders-sort' in pod_pages.SETTING_FILES and pod_pages.SETTING_FILES.index('folders-sort') == pod_pages.SETTING_FILES.index('songs-sort-rev') + 1 and pod_pages.SETTING_FILES.count('folders-sort') == 1,
           'folders-sort is on the Settings Files page, after songs-sort-rev (patch/setfiles.c has it in the same place)')
    xx = os.path.join(WORK, 'rootfs', 'release', 'assets', 'default', 'raw', 'images', 'xx')
    from PIL import Image
    expect(all(os.path.exists(os.path.join(xx, n + '.png')) and Image.open(os.path.join(xx, n + '.png')).size == (24, 24) for n in ICONS), 'the seven glyphs the rows draw are in the tree, 24 x 24')
    import mod_icons
    expect((F['FO_ICON'], F['FO_ICON_X'], F['FO_TEXT_X'], ROW) == (mod_icons.POD_ICON, mod_icons.POD_ICON_X, mod_icons.POD_TEXT_X, pod_ui.ROW_H) == (24, 16, 56, 52)
           and F['FO_CHEV_X'] == O['LIST_CHEV_X'] == 288 and F['FO_ICON_Y'] == (ROW - 24) // 2 and set(mod_icons.FOLDER_ROWS) <= set(ICONS)
           and {'pod_ic_folders', 'pod_ic_playlists', 'pod_ic_cdripper', 'pod_ic_nowplaying'} <= {v[0] for v in mod_icons.POD_ROWS.values()} | {'pod_ic_cdripper'},
           'the menu rows\' numbers: a 24 px glyph at x 16, the text at x 56, the 52 px pitch, the stock chevron\'s place; the glyphs are theirs')
    expect(F['FO_TOP_PLAIN'] >= O['SG_PILL_Y'] and F['FO_TEXT_END'] <= F['FO_MARK_X'] + 8 and F['FO_MARK_X'] + F['FO_ICON'] - 4 <= F['FO_CHEV_X'] + 4
           and (F['FO_MARK_X_CHEV'], F['FO_TEXT_END_CHEV']) == (254, 248) and F['FO_TEXT_END_CHEV'] <= F['FO_MARK_X_CHEV'] and F['FO_MARK_X_CHEV'] + F['FO_ICON'] + 8 <= F['FO_CHEV_X'] + 2
           and (F['FO_COVER'], F['FO_COVER_X'], F['FO_COVER_Y']) == (40, 8, 6) and F['FO_TEXT_Y'] == (ROW - O['LIST_TITLE_H']) // 2,
           'the geometry: the plain list starts under the large title, the names end before the wave, the wave before the chevron')
    expect(O['SG_TITLE_X'] == 12 and O['SG_PILL_X0'] == 10, 'the large title and the pills are at the Songs page\'s x (12, 10)')


COVER_FLAG = pod.DATA['FOLDER_COVER'][0]
LIB = [('/mnt/mmc/Music/01 So What.flac', 'Miles', 'Kind of Blue'), ('/mnt/mmc/Music/Kind of Blue/a.flac', 'Miles', 'Kind of Blue'),
       ('/mnt/mmc/Nested/Deep/x.flac', 'Band', 'Deep Album'), ('/mnt/mmc/Sort/b.mp3', 'Other', 'No Cover Album'), ('/mnt/mmc/Sort/A.flac', 'Other', 'No Cover Album'),
       ("/mnt/mmc/Sort/zeta/it's.flac", 'Quote', 'Quoted'), ('/mnt/mmc/Music/Mix.m3u8', 'Miles', 'Kind of Blue')]
COVERED = {'Kind of Blue': 'Miles', 'Deep Album': 'Band', 'Quoted': 'Quote'}   # the albums whose cache file holds a picture
PIX = {'Kind of Blue': 0xff112233, 'Deep Album': 0xff445566, 'Quoted': 0xff778899}


def cover_machine(flag=1, lib=LIB, covered=COVERED):
    """The folders machine over a library of tracks (the song rows of the query by path, the album rows of the cover map) with cache files for some albums."""
    m = folder_machine()
    m.u.mem_write(COVER_FLAG, bytes([flag]))
    m.class_lists[0xf001] = [m.record(album=al, artist=ar, path=p, name=p.rsplit('/', 1)[1]) for p, ar, al in lib]
    seen = []
    for _, ar, al in lib:
        if (ar, al) not in seen: seen.append((ar, al))
    m.class_lists[O['CLASS_ALBUMS']] = [m.record(album=al, artist=ar, path=f'/mnt/mmc/lib/{i}.flac', rid=900 + i) for i, (ar, al) in enumerate(seen)]
    for al, ar in covered.items():
        f = art_file(album_key(ar, al)); m.present.add(f); m.files[f] = 4096
        m.images['file://' + f] = (8, 8, struct.pack('<I', PIX[al]) * 64)
    m.cover_urls = {al: 'file://' + art_file(album_key(ar, al)) for al, ar in covered.items()}
    return m


class Level:
    """A folder of the TREE listed and indexed as the page has it (patch/folders.c fol_index over fo_level_t)."""
    WORDS = ('list', 'first', 'count', 'vis', 'nvis', 'nfile', 'first_file', 'sort', 'rev', 'eff', 'eff_rev', 'mt')

    def __init__(self, m, path=None, m3u=False):
        self.m, self.at = m, m.alloc(4 * len(self.WORDS))
        m.u.mem_write(self.at, bytes(4 * len(self.WORDS))); m.u.mem_write(M3U, (path or '').encode() + b'\0' if m3u else b'\0')
        m.layer, m.path = 2 if path else 1, path or ''
        m.f_list(); self.load()

    def call(self, fn, *a, count=900000000):
        r = self.m.call(PSYMS[fn], **{f'a{i}': v & 0xffffffff for i, v in enumerate((self.at, *a))}, count=count)
        return r - (1 << 32) if r >> 31 else r

    def load(self): self.call('fol_sort_load'); return self.call('fol_index')
    def get(self, k): return self.m.s32(self.at + 4 * self.WORDS.index(k))
    def vis(self): return [self.m.s32(self.get('vis') + 4 * i) for i in range(self.get('nvis'))]
    def name(self, rec): return utf8(self.m.read_cstr(self.m.word(self.m.shown[rec] + O['REC_NAME'])))
    def shown(self): return [self.name(r) for r in self.vis()]
    def rec(self, name): return next(r for r in self.vis() if self.name(r) == name)

    def play(self, rec, how=0):
        """(the queue's names, the index) of fol_play."""
        self.m.played = None; self.m.calls.clear()
        self.call('fol_play', rec, how, PSYMS['pod_open_player'])
        return ([self.m.read_cstr(self.m.word(r + O['REC_NAME'])) for r in self.m.played[0]], self.m.played[1]) if self.m.played else (None, -1)

    def path(self):
        out = self.m.alloc(256); r = self.call('fol_level_path', out, 256)
        return r, self.m.read_cstr(out)


def level(path=None, saved=None, mtimes={}, m3u=False):
    m = folder_machine(); m.mtimes = dict(mtimes)
    if saved is not None: m.fs[SORT_FILE] = saved
    m.present.update(f'{d}/{e[-1] if len(e) < 3 else e[2]}' for d, es in TREE.items() for e in es if e[0] == T_FILE)
    return Level(m, path, m3u)


def order_tests(ctx):
    """The order: folders first, Name / Date Modified / Type and their reverses, the saved letter, the queue in the order shown."""
    expect = ctx.expect
    SORT = '/mnt/mmc/Sort'
    MT = {'Alpha': 100, 'beta': 300, 'zeta': 200, 'b.mp3': 500, 'A.flac': 400, '2 x.mp3': 600, 'c.FLAC': 400, '10 x.ogg': 50, 'Mix.m3u8': 700}
    times = {f'{SORT}/{n}': t for n, t in MT.items()}
    FOLDERS_AZ, FILES_AZ = ['Alpha', 'beta', 'zeta'], ['2 x.mp3', '10 x.ogg', 'A.flac', 'b.mp3', 'c.FLAC', 'Mix.m3u8']
    ORDERS = {   # (sort, reversed): the rows top to bottom (folders first in each)
        (0, 0): FOLDERS_AZ + FILES_AZ, (0, 1): FOLDERS_AZ[::-1] + FILES_AZ[::-1],
        (1, 0): ['beta', 'zeta', 'Alpha', 'Mix.m3u8', '2 x.mp3', 'b.mp3', 'A.flac', 'c.FLAC', '10 x.ogg'], (1, 1): ['Alpha', 'zeta', 'beta', '10 x.ogg', 'A.flac', 'c.FLAC', 'b.mp3', '2 x.mp3', 'Mix.m3u8'],
        (2, 0): FOLDERS_AZ + ['A.flac', 'c.FLAC', 'Mix.m3u8', '2 x.mp3', 'b.mp3', '10 x.ogg'], (2, 1): FOLDERS_AZ + ['10 x.ogg', '2 x.mp3', 'b.mp3', 'Mix.m3u8', 'A.flac', 'c.FLAC'],
    }
    for data, want in ((None, (0, 0)), (b'0\n', (0, 0)), (b'1\n', (1, 0)), (b'2', (2, 0)), (b'a\n', (0, 1)), (b'b\n', (1, 1)), (b'c\n', (2, 1)), (b'x\n', (0, 0)), (b'3\n', (0, 0)), (b'd\n', (0, 0))):
        l = level(SORT, data, times)
        expect(l.shown() == ORDERS[want] and (l.get('eff'), l.get('eff_rev')) == want, f'folders-sort {data!r}: {want} {l.shown()}')
        expect(sorted(l.m.statx_paths) == (sorted(times) if want[0] == 1 else []), 'one statx per entry for Date Modified, none else')
        files = [n for n in ORDERS[want] if n not in FOLDERS_AZ and n != 'Mix.m3u8']
        expect(l.get('nfile') == 5 and l.name(l.get('first_file')) == files[0], 'the audio files counted, the first one shown')
        expect(l.play(l.get('first_file')) == (files, 0) and l.play(l.rec('b.mp3')) == (files, files.index('b.mp3')), f'{data!r}: the queue is the files in the order shown ({files})')
        r = l.call('fol_random'); expect(l.name(r) in files, 'Shuffle starts from an audio file')
    # the card's rows: another one in its default direction, the ticked one reversed; saved atomically
    l = level(SORT, None, times)
    for k, want in ((0, b'a\n'), (0, b'0\n'), (1, b'1\n'), (1, b'b\n'), (2, b'2\n'), (2, b'c\n'), (0, b'0\n')):
        l.m.calls.clear(); r = l.call('fol_sort_pick', k); renamed = ('rename', SORT_FILE + '.tmp', SORT_FILE) in l.m.calls; l.call('fol_index')
        expect(r == 1 and l.m.fs[SORT_FILE] == want and renamed and l.shown() == ORDERS[(k, want[0] >= 97)], f'row {k}: saved {want!r}')
    l.m.fail.add(('rename', SORT_FILE)); expect(l.call('fol_sort_pick', 2) == 0 and l.get('sort') == 0 and l.m.fs[SORT_FILE] == b'0\n', 'a save that fails changes nothing')
    # a level too big to stat, the storages, a playlist file
    big = 2001   # one past FO_STAT_MAX
    TREE['/mnt/mmc/Big'] = [(T_FILE, f'f{i:04d}.mp3') for i in range(big - 1, -1, -1)] + [(T_DIR, 'Dir')]
    try:
        l = level('/mnt/mmc/Big', b'1\n')
        expect(l.shown()[:3] == ['Dir', 'f0000.mp3', 'f0001.mp3'] and not l.m.statx_paths and not l.call('fol_offers') & 2 and l.call('fol_offers') & 5 == 5, f'{big} entries: by Name, nothing stat-ed, Date Modified not offered')
    finally: del TREE['/mnt/mmc/Big']
    l = level(None, b'a\n'); expect(l.shown() == ['SD', 'OTG', 'CD Library'] and [l.m.read_cstr(l.call('fol_glyph', i) & 0xffffffff) for i in range(3)] == ['fo_ic_sd', 'pod_ic_usbmode', 'pod_ic_cdripper'], 'the storages keep their order; their glyphs')
    l = level(SORT, b'a\n', m3u=True)
    expect(l.shown() == [e[1] for e in TREE[SORT]] and not l.call('fol_offers') & 7 and l.call('fol_sort_pick', 1) == 0 and l.path() == (0, ''), 'a playlist file\'s tracks keep the file\'s order: no orders, no pin')
    l = level(SORT); expect([l.m.read_cstr(l.call('fol_glyph', l.rec(n)) & 0xffffffff) for n in ('zeta', 'Mix.m3u8', 'b.mp3')] == ['pod_ic_folders', 'pod_ic_playlists', 'fo_ic_file'], 'a folder\'s, a playlist file\'s and a file\'s glyph')
    l = level('/mnt/mmc'); expect('.hidden.flac' not in l.shown() and '.m1plus' not in l.shown() and l.get('nfile') == 1, 'dot names are not shown nor counted')


def cue_tests(ctx):
    """A CUE image's tracks (one path, a TITLE and a start each): together in the CUE's order where the image file sorts; the row tapped is the track played."""
    expect = ctx.expect
    CUE = '/mnt/mmc/Cue'
    B, A, INTRO = ['Zebra', 'Apple', 'Mango'], ['Kiwi', 'Fig'], ['01 intro.mp3']
    START = {'Zebra': 0, 'Apple': 300, 'Mango': 600, 'Kiwi': 0, 'Fig': 200, '01 intro.mp3': 0}
    for saved, files in {None: INTRO + A + B, b'a\n': B + A + INTRO,       # Name: the image's file name places its tracks; Z-A keeps each image's own order
                         b'1\n': B + INTRO + A, b'b\n': A + INTRO + B,     # Date Modified: the image's
                         b'2\n': A + B + INTRO, b'c\n': INTRO + A + B}.items():     # Type: the image's extension, then its name
        l = level(CUE, saved, {f'{CUE}/Scans': 50, f'{CUE}/B side.flac': 300, f'{CUE}/01 intro.mp3': 200, f'{CUE}/A side.flac': 100})
        expect(l.shown() == ['Scans'] + files, f'folders-sort {saved!r}: {l.shown()}')
        for row, name in enumerate(files):
            got = l.play(l.rec(name)); ll = [c for c in l.m.calls if c[0] == 'loadSongList']
            expect(got == (files, row) and ll == [('loadSongList', name, START[name], 1)] and l.m.word(l.m.played[0][row] + O['REC_CUE_START']) == START[name], f'folders-sort {saved!r}: {name} plays, the queue is the rows ({got})')


def spoken_tests(ctx):
    """A folder tap starts spoken audio in order, but never skips a missing part."""
    flag = sibling('shuffle').FLAG_FILE
    files = ['01.mp3', '02.mp3', '03.mp3']
    for path, mode, want in (('/mnt/mmc/Podcasts/Show', O['MODE_REPEAT_ONE'], O['MODE_ORDER']),
                             ('/mnt/mmc/Audiobooks/Book', O['MODE_REPEAT_ALL'], O['MODE_REPEAT_ALL'])):
        TREE[path] = [(T_FILE, name) for name in files]
        try:
            l = level(path)
            m = l.m
            m.mode, m.fs[flag] = mode, b'1\n'
            m.present.add('/tmp/mmc_add')
            missing = f'{path}/{files[1]}'
            m.present.remove(missing)
            rec = l.rec(files[1])
            ctx.expect(l.play(rec) == (None, -1) and (m.mode, m.fs[flag]) == (mode, b'1\n'), f'{path}: missing part, no start or mode change')
            m.present.add(missing)
            ctx.expect(l.play(rec) == (files, 1), f'{path}: start at the tapped part in folder order')
            ctx.expect((m.mode, m.fs[flag]) == (want, b'0\n'), f'{path}: Shuffle and Repeat one off, Repeat all kept ({m.mode}, {m.fs[flag]})')
        finally:
            del TREE[path]


def playing_tests(ctx):
    """The wave's question, a list replaced under the page, entering a level and its messages."""
    expect = ctx.expect
    l = level('/mnt/mmc/Music'); m = l.m
    m.playing = ('02 Freddie Freeloader.FLAC', '/mnt/mmc/Music/02 Freddie Freeloader.FLAC'); m.playing_dir = '/mnt/mmc/Music/Kind of Blue/a.flac'
    expect([l.name(r) for r in l.vis() if l.call('fol_playing', r)] == ['Kind of Blue', '02 Freddie Freeloader.FLAC'], 'a file by its name and url, a folder by what is under it')
    expect(l.call('fol_valid') == 1, 'the list indexed'); m.setword(SHOWLIST, m.new_deque([])); expect(l.call('fol_valid') == 0, 'another list: not valid')
    def enter(path, name, **kw):
        l = level(path); l.m.__dict__.update(kw); l.m.calls.clear()
        return l.call('fol_enter', l.rec(name), 70), [c for c in l.m.calls if c[0] == 'folder_enter'], toasts(l.m)
    r, c, t = enter('/mnt/mmc', 'Music'); expect(r == 1 and c[0][2] == 70 and not t, f'a folder: entered with the offset ({r}, {c}, {t})')
    expect(enter('/mnt/mmc', 'Blank')[::2] == (-1, ['No music in this folder']), 'nothing in it: ours says so, the level to be read again')
    expect(enter(None, 'OTG')[::2] == (0, ['msg_nototg']), 'no USB storage: the stock message')
    expect(enter('/mnt/mmc/Music', 'Mix.m3u8', fail_list=True)[::2] == (-1, ['msg_notfile']), 'a playlist file that cannot be read: the stock message')


def delete_tests(ctx):
    """Delete: the stock handler's sequence on the selection vector."""
    expect = ctx.expect
    def run(marks, yes=True, path='/mnt/mmc/Music', m3u=False):
        l = level(path, m3u=m3u); m = l.m; m.confirm_yes = yes; bits = m.alloc(4)
        m.setword(bits, sum(1 << r for r in range(len(m.shown)) if l.name(r) in marks)); m.calls.clear()
        return l.call('fol_delete', bits, len(marks)), [c for c in m.calls if c[0] == 'batch_delete_file'], toasts(m), l
    f, d = '01 So What.flac', 'Kind of Blue'
    r, bd, t, l = run([f, d])
    expect(r == 1 and len(bd) == 1 and bd[0][1] == 1 and len(bd[0][6]) == 2 and t == ['msg_delfilesuccess'], f'confirmed: batch_delete_file of class 1 with the marked records ({r}, {bd}, {t})')
    expect(sorted(c[1] for c in l.m.calls if c[0] == 'set_selectindex') == sorted(l.rec(n) for n in (f, d)), 'the selection vector gets the stock records')
    expect(run([], True)[:3] == (0, [], ['msg_delfilefailed']), 'nothing marked: the stock message')
    expect(run([f], False)[:3] == (0, [], []), 'No: nothing')
    expect(run([f], m3u=True)[:3] == (0, [], ['msg_notsupportdel']), 'a playlist file\'s tracks cannot be removed')


def album_tests(ctx):
    """A row's cover: the album of a file, or of the first library track under a folder (one stock query)."""
    expect = ctx.expect
    m = cover_machine(lib=LIB + [("/mnt/mmc/Q/" + "'" * 100 + "/t.flac", 'Quote', 'Quoted')])
    def album(path, dir_):
        m.queries = []; out = m.alloc(64)
        r = m.call(PSYMS['fo_album_of'], a0=m.cstr(path), a1=dir_, a2=out, a3=64, count=80000000)
        return r, m.read_cstr(out), m.queries
    expect(album('/mnt/mmc/Music/01 So What.flac', 0) == (1, 'Kind of Blue', ["select * from songtable where fileurl='/mnt/mmc/Music/01 So What.flac' limit 1"]), 'a file: its own album')
    expect(album('/mnt/mmc/Nested', 1) == (1, 'Deep Album', ["select * from songtable where fileurl>='/mnt/mmc/Nested/' and fileurl<'/mnt/mmc/Nested0' order by fileurl limit 1"]), 'a folder: the first track under it, sub-folders too')
    expect(album('/mnt/mmc/Podcasts', 1)[:2] == (0, '') and album('/mnt/mmc/readme.mp3', 0)[:2] == (0, ''), 'not in the library: none')
    expect(album("/mnt/mmc/Sort/zeta/it's.flac", 0)[1:] == ('Quoted', ["select * from songtable where fileurl='/mnt/mmc/Sort/zeta/it''s.flac' limit 1"]), 'a quote in a path is doubled')
    q = '/mnt/mmc/Q/' + "'" * 100; expect(album(q, 1)[1] == 'Quoted', 'a path of apostrophes is asked whole')
    expect(album('/mnt/mmc/' + 'x' * 512, 0) == (0, '', []) and album('', 1) == (0, '', []), 'a path too long, or none: not asked')
    expect(m.word(SHOWLIST) == m.shown_h, 'the page\'s list is untouched')


def pin_tests(ctx):
    """The folder pinned from a level and a row, the rows of its sheet, its direct files."""
    expect = ctx.expect
    PINS, MUSIC, DEEP = '/mnt/mmc/.m1plus/home-pins', '/mnt/mmc/Music', '/mnt/mmc/Music/Kind of Blue'
    def world(path=None):
        l = level(path); l.m.dirs.update(TREE); l.m.dirs.update({'/mnt/mmc'}); l.m.present.add('/tmp/mmc_add')
        return l
    pinned = lambda m: [e[4] for e in H.parse(m.fs[PINS])] if PINS in m.fs else []
    l = world(MUSIC); m = l.m
    expect(l.path() == (1, MUSIC), 'the level\'s folder is the parent of its records')
    toggle = lambda p: m.call(PSYMS['fol_pin_toggle'], a0=m.cstr(p), count=80000000)
    def sheet(p, no_next=0):
        rows = m.alloc(12 * 10); n = m.call(PSYMS['fol_dir_rows'], a0=m.cstr(p), a1=no_next, a2=rows, count=80000000)
        return [m.read_cstr(m.word(rows + 12 * i)) for i in range(n) if m.word(rows + 12 * i)]
    REST = ['Add to Playlist', 'Play Next', 'Play After']
    expect(sheet(DEEP) == ['Play', 'Shuffle', 'Pin Folder'] + REST and sheet(DEEP, 1) == ['Play', 'Shuffle', 'Pin Folder', 'Add to Playlist'], f'the folder\'s sheet; no queue rows where the queue refuses ({sheet(DEEP)})')
    toggle(DEEP); expect(pinned(m) == [DEEP] and 'Unpin Folder' in sheet(DEEP), 'pinned by its full path; the row takes it back')
    toggle(DEEP); expect(pinned(m) == [], 'and unpins it')
    expect(world('/mnt/mmc').path() == (0, '') and world().path() == (0, '') and 'Pin Folder' not in sheet('/mnt/mmc'), 'a storage\'s own listing and the root cannot be pinned')
    # the folder's direct files with the page closed
    m = folder_machine(); m.dirs.update(TREE)
    def files(p):
        n = m.alloc(4); m.setword(n, 7); m.calls.clear(); d = m.call(PSYMS['folders_pin_files'], a0=m.cstr(p), a1=n, count=80000000)
        return [m.read_cstr(m.word(r + O['REC_NAME'])) for r in m.deques[d]] if d else None, m.word(n)
    before = m.word(SHOWLIST)
    expect(files(MUSIC) == (['01 So What.flac', '02 Freddie Freeloader.FLAC', '03 Blue in Green.flac'], 3), 'the direct audio files in the listing order: no folder, no playlist file')
    expect(('toolsLoadDirectory', MUSIC) in m.calls and not any(c[0] in ('folder_reload', 'folder_enter', 'window_open') for c in m.calls) and m.word(SHOWLIST) == before and m.word(LAYER) == 0, 'nothing of the stock folder state is touched')
    for p in ('/mnt/mmc/Podcasts', '/mnt/mmc/Blank', '/mnt/mmc/Nope'): expect(files(p) == (None, 0), f'{p}: none')


SECTIONS = [asset_tests, order_tests, cue_tests, spoken_tests, playing_tests, delete_tests, album_tests, pin_tests]
