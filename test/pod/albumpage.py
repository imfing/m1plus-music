"""An album's machine (the stock album queries, the album's tracks and its cover file) for the tests of patch/lvalbum.c and patch/libsrc.c, and the m1plus_album asset."""
import os, struct
from harness import *   # noqa: F401,F403  (test/patch.py initialises the harness before loading a module)

HERE = os.path.dirname(os.path.abspath(__file__))


SG = sibling('songs')
NA = sibling('nextalbum')

WIN_H, ROW, SY0 = O['AH_WIN_H'], O['AB_ROW_H'], 30   # SY0: the window's screen y (the status bar's 30 px; the list is the whole window)
LIB, ALBUMS, ART, COMP = O['CLASS_ALBUM_TRACKS'], O['CLASS_ALBUMS'], O['CLASS_ARTIST_SONGS'], O['CLASS_14']
CI = pod.DATA['CLASSINFO'][0]
SHOWLIST, G_CLASS, SEL_VEC = (pod.DATA[k][0] for k in ('PDEQ_SHOWLIST', 'G_CLASS_TYPE', 'SEL_VEC'))
ALBUM, ARTIST = 'Kind of Blue', 'Miles Davis'
RED = (190, 50, 55)
NAMES = ['So What', 'Freddie Freeloader', 'Blue in Green', 'All Blues', 'Flamenco Sketches', 'Flamenco Sketches (Alt)', 'So What (Alt)', 'Blue in Green (Alt)']
WIDGETS = ('view_grid', 'btn_return', 'btn_backtoplayer', 'btn_selall', 'sg_bar', 'sg_add', 'sg_del', 'btn_play', 'btn_shuffle', 'label_status', 'label_row_num', 'label_row_title', 'label_row_dim', 'label_row_disc', 'label_row_val',
           'ab_title', 'ab_title2', 'ab_artist', 'ab_meta', 'ab_foot', 'ab_spin', 'ab_glyph', 'ab_play_text', 'label_title', 'img_ah_tint',
           'btn_more', 'vs_scrim', 'vs_card', 'vs_hair') + tuple(f'vs_item{i}' for i in range(9)) + tuple(f'vs_label{i}' for i in range(9)) + tuple(f'vs_tick{i}' for i in range(6)) + tuple(f'vs_sub{i}' for i in range(4)) + tuple(f'vs_glyph{i}' for i in range(4, 9)) + ('rp_scrim', 'rp_card', 'rp_hair0', 'rp_hair1') + tuple(f'rp_{k}{i}' for k in ('item', 'icon', 'label') for i in range(5))


class AM(SG.SongsMachine):
    """The Songs machine plus what the album page calls: loadAlbumdetailList on an album row (class 0xff10 / 0xff11 / 0xff14, the record's names, the album's tracks), the
    class query that reads the browsing record (empty when another page changed it), is_playing, and a status bar among the window manager's children."""
    album_tracks = None   # album name -> its track records
    playing = None        # (file name, url, cue start) is_playing answers 1 for
    na_at_open = None     # Continue with Next Album's state as Now Playing opened (the load happens there)
    load_on_open = False  # run the payload's na_on_load for the queue load the open makes (mclLoadPlayList's hook)
    dead = None           # (address, bytes) of the album row the last loadAlbumdetailList freed
    free_row = True       # loadAlbumdetailList frees the list the row is in (stock's loadLocalClassList clears *pdeq_showlist): the row is dead after the call
    scoped = ARTIST       # the artist an artist's / composer's album page was reached through (loadAlbumList left it in the record)

    def tracks_of(self, album): return list((self.album_tracks or {}).get(album, []))

    def with_bar(self):
        nav = self.alloc(0x80); self.bar = self.alloc(0x80)
        self.children[self.wm] = [nav, self.bar]; self.types[nav] = 'system_bar_bottom'; self.types[self.bar] = 'system_bar'
        return self

    def bar_styles(self): return [s[2] for s in self.styled if s[0] == getattr(self, 'bar', -1)]
    def win_colors(self): return [s[2] for s in self.styled if s[0] == self.window and s[1] == 'normal:bg_color']

    def _hook(self, u, address, size, _):
        name = self.handlers.get(address, '')
        a0, a1, a2, a3 = (u.reg_read(r) for r in (UC_MIPS_REG_A0, UC_MIPS_REG_A1, UC_MIPS_REG_A2, UC_MIPS_REG_A3))
        ret = 0
        if name == 'loadAlbumList' and self.dead: self.u.mem_write(*self.dead); self.dead = None
        if name == 'is_playing':
            self.calls.append(('is_playing', a0, a1))
            ret = int(self.playing is not None and self.playing == (self.read_cstr(a2), self.read_cstr(a3), a1))
        elif name == 'loadAlbumdetailList':
            self.calls.append(('loadAlbumdetailList', a0, a1))
            cls = {O['CLASS_ALBUMS']: LIB, O['CLASS_ARTIST_ALBUMS']: ART, O['CLASS_COMPOSER_ALBUMS']: COMP}[a0]
            album = self.read_cstr(self.word(a1 + O['REC_ALBUM']))
            self.u.mem_write(CI + O['CLASSINFO_ALBUM'], bytes(0x100)); self.u.mem_write(CI + O['CLASSINFO_ALBUM'], album.encode('latin-1'))
            if a0 == O['CLASS_ALBUMS']:   # the Albums row: the record's artist is the row's, +9 the Unknown Album flag
                self.u.mem_write(CI + O['CLASSINFO_ARTIST'], bytes(0x100)); self.u.mem_write(CI + O['CLASSINFO_ARTIST'], self.read_cstr(self.word(a1 + O['REC_ARTIST'])).encode('latin-1'))   # (read_cstr: the bytes as latin-1)
                self.u.mem_write(CI + 9, bytes([int(self.word(a1 + O['REC_ID']) == 0xffffffff)]))
            else:   # the artist's or composer's page: the name loadAlbumList left (+0x10d, +0x20d for 0xff14)
                self.u.mem_write(CI + (O['CLASSINFO_ARTIST_14'] if cls == COMP else O['CLASSINFO_ARTIST']), self.scoped.encode() + b'\0')
            self.setword(CI, cls)
            items = self.tracks_of(album)
            if self.free_row:   # the query frees *pdeq_showlist, the list the row is in (ll_load clears it first): the record is dead until the list is read again (loadAlbumList)
                self.dead = (a1, bytes(self.u.mem_read(a1, O['REC_SIZE']))); self.u.mem_write(a1, b'\xef\xbe\xad\xde' * (O['REC_SIZE'] // 4))
            self.setword(SHOWLIST, self.new_deque(items)); ret = len(items)
        elif name == 'loadLocalClassList' and a0 in (LIB, ART, COMP):
            self.calls.append(('loadLocalClassList', a0))
            items = self.tracks_of(self.read_cstr(CI + O['CLASSINFO_ALBUM'])) if self.word(CI) == a0 else []
            self.setword(SHOWLIST, self.new_deque(items)); ret = len(items)
        elif name == 'navigator_to_with_context' and self.read_cstr(a0) == 'playing_page':
            # start_player runs inside playing_page's init, so inside this call, and loads the queue through mclLoadPlayList (hook 14: sh_load_playlist -> na_on_load first):
            # the state na_on_load sees is the one at this moment, and the mock lets the payload's own na_on_load run for it (it returns to the caller as the navigator does)
            super()._hook(u, address, size, _)
            self.na_at_open = NA.state(self)
            if self.load_on_open: u.reg_write(UC_MIPS_REG_PC, PSYMS['na_on_load'])
            return
        else:
            return super()._hook(u, address, size, _)
        u.reg_write(UC_MIPS_REG_V0, ret & 0xffffffff); u.reg_write(UC_MIPS_REG_PC, u.reg_read(UC_MIPS_REG_RA))


def album_machine(n=8, album=ALBUM, artist=ARTIST, rgb=RED, cover='file', titles=None, year=1959, cues=(), others=2, discs=None):
    """The page's widgets as widget structs (window > list_view > scroll_view > view_grid, for demo's own widget_to_local), the album's n tracks, the library's album list (the
    album first) and the cover cache file of the album: cover 'file' (a flat rgb picture), 'marker' (the empty "no art" file) or None (no file)."""
    m = AM(); m.real_album = True
    m.load_image = 0
    for w in WIDGETS: Machine.widget(m, w)
    m.canvas = m.alloc(0x80); m.oy_canvas = m.canvas
    m.images = {'p_default': (24, 24, bytes((0x40, 0x40, 0x40, 255)) * (24 * 24)), 'unselect': (26, 26, struct.pack('<I', 0xff111111) * 676), 'selected': (26, 26, struct.pack('<I', 0xff2222ee) * 676),
                'ah_wave': (12, 12, b''.join(struct.pack('<I', 0xff0000ee if 4 <= x < 7 else 0xff000000) for y in range(12) for x in range(12)))}   # (a bar at columns 4..6, flattened over black as cc_decode gives it)
    m.setword(SEL_VEC, m.alloc(8))
    m.stock_songlist = True
    recs = []
    for i in range(n):
        title = titles[i] if titles else NAMES[i % len(NAMES)] if n <= len(NAMES) else f'Track {i + 1}'
        r = m.record(album=album, artist=artist, path=f'/mnt/mmc/m/{i}.flac', title=title, name=f'{i}.flac', rid=100 + i)
        m.setword(r + O['REC_YEAR'], year)
        if i in cues: m.setword(r + O['REC_CUE_START'], 1000 * i)
        if discs: m.setword(r + O['REC_DISC'], discs[i])
        m.present.add(f'/mnt/mmc/m/{i}.flac')
        recs.append(r)
    m.songs, m.album_tracks = recs, {album: recs}
    row = m.record(album=album, artist=artist, path='/mnt/mmc/m/0.flac', title=album, name='', rid=900)
    m.row = row
    m.class_lists[ALBUMS] = [row] + [m.record(album=f'Other {i}', artist=f'Artist {i}', path=f'/mnt/mmc/o/{i}.flac', title=f'Other {i}', rid=901 + i) for i in range(others)]
    m.key = album_key(artist, album)
    m.cover_path = art_file(m.key)
    if cover == 'file':
        m.present.add(m.cover_path); m.files[m.cover_path] = 4096
        m.images['file://' + m.cover_path] = (168, 168, bytes(rgb + (255,)) * (168 * 168))
    elif cover == 'marker':
        m.present.add(m.cover_path); m.files[m.cover_path] = 0
    win, lv, sv, view = m.alloc(0x80), m.alloc(0x80), m.alloc(0x180), m.widgets['view_grid']
    m.u.mem_write(sv, bytes(0x180))
    for w, y, h, parent in ((win, SY0, WIN_H, 0), (lv, 0, WIN_H, win), (sv, 0, WIN_H, lv)):
        for off, v in ((4, y), (8, 320), (0xc, h), (0x44, parent)): m.setword(w + off, v)
    m.setword(sv + 8, 310); m.setword(sv + 0x70, SV_VT)   # a real scroll_view's vtable: demo's widget_to_local adds its offset
    m.widgets['songs_scrollview'] = sv
    for off, v in ((4, 0), (8, 320), (0xc, WIN_H), (0x44, sv)): m.setword(view + off, v)
    m.mem_geometry, m.live_scroll = True, frozenset({sv})
    m.wtext[m.widgets['ab_play_text']] = 'Play'
    m.sv, m.view = sv, view
    m.with_bar()
    return m


def pill(tw): return O['AH_PLAY_X'] + (O['AH_PLAY_W'] - (O['AH_PILL_GLYPH'] + O['AH_PILL_GAP'] + tw)) // 2   # x of the pill's glyph for a text tw px wide


# ---------------------------------------------------------------------------------------------------------------------------------------------------------------------------
def asset_tests(ctx):
    """1. The album page metadata, geometry constants and icon assets."""
    expect = ctx.expect
    expect(pod_pages.ALBUM_PAGE.name == 'm1plus_album_page' and pod_pages.ALBUM_PAGE in pod_pages.PAGES and pod_pages.ALBUM_PAGE.key == 'm1plus_album' == O.get('AB_ASSET', 'm1plus_album'),
           'the page is m1plus_album (window m1plus_album_page)')
    # the header: the stock page's numbers (docs/modules/album-page.md)
    expect((O['AH_ART'], O['AH_ART_X'], O['AH_ART_Y'], O['AH_CORNER'], O['AH_HDR_H'], O['AH_TITLE_Y'], O['AH_ARTIST_Y'], O['AH_META_Y'], O['AH_BTN_Y']) == (160, 80, 50, 10, 346, 224, 247, 267, 292)
           and (O['AH_SHUF_X'], O['AH_SHUF_W'], O['AH_PLAY_X'], O['AH_PLAY_W'], O['AH_BTN_H']) == (42, 44, 96, 180, 44), 'the geometry constants are the stock album page\'s')
    expect(O['AH_HDR_H'] - (O['AH_BTN_Y'] + (O['AH_BTN_H'] + O['AH_PILL_H']) // 2) == 12, 'the first track row is 12 px under the Play pill (drawn 294 .. 334), as on the Songs, playlist, Folders and Daily Mix pages')
    import mod_icons as _mi
    expect(O['AH_DISC'] == 40 == _mi.AH_DISC_PX == O['AH_PILL_H'] and O['AH_PLAY_X'] == O['AH_SHUF_X'] + (O['AH_SHUF_W'] + O['AH_DISC']) // 2 + 12, 'the Shuffle disc is the pill\'s 40 px high; the pill starts 12 px after it')
    xx = os.path.join(WORK, 'rootfs', 'release', 'assets', 'default', 'raw', 'images', 'xx')
    for icon in ('ah_nav_back', 'pod_nav_more', 'ah_nav_play'):
        expect(os.path.exists(os.path.join(xx, icon + '.png')) and os.path.exists(os.path.join(xx, icon + '_down.png')),
               f'{icon} and {icon}_down are in the tree')
    expect(all(os.path.exists(os.path.join(xx, n + '.png')) for n in ('sg_bar_add', 'sg_bar_add_down', 'sg_bar_add_off', 'sg_bar_del', 'sg_bar_del_off', 'sg_selall_glass')),
           'select mode glass capsule and Select All pill images are in the tree')


SECTIONS = [asset_tests]
