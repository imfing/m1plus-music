#!/usr/bin/env python3
"""Mock-up of the NetEase Cloud Music pages (patch/nepage.c, patch/nelogin.c; docs/modules/netease.md): a PIL approximation drawn from the built assets and the payload's geometry (patch/offsets.inc).

  preview_netease.py WORKDIR OUTDIR

WORKDIR is a built tree (work/mod-release). Writes netease-*.png (320 x 450) to OUTDIR: the logged-out root (sign-in prompt, Scan / Import pills and Cached Songs), the logged-in root
with a long Chinese nickname and seven rows including Search between Artists and Podcasts, the search result categories (the top-navbar search field between Back and Now Playing, no exterior X, the Artists / Albums / Songs / Playlists chips directly below it, rows and Songs-only pills with the compact Select button), the Artists filter/list page (measured and stretched 16 px area/type filter rows, a compactly wrapped 16 px initial row, selected pills and
the 52 px artist rows), a filtered variant and a Russian long-translation variant, Hot Songs (VIP / TRIAL badges, a long clipped title, the 1000-track caption), the artist's Albums (release years), My Music L1 (Favorites first), the chart category page,
a chart list (names, update frequencies and covers), a playlist's tracks, playlist and album Grid/List views with [... | Now Playing] and the small title ending at 214, the album Title A-Z list (section headers and rail), the shared view-sort card opened by "..." on playlists/albums (Grid/List + Default/Title/Tracks/Plays or Artist/Year), song lists (Select + Default/Title/Artist/Album) and album tracks (Select + Add to My Albums + the four sorts) with the ticked direction line, the Add to Playlist target picker (created playlists only, no sort card), song-list selection mode (26 px marks, marked-row tint, shifted rows, "2 Selected", Select All and the five-icon Download / Play Next / Play After / Add / Remove bar), the six-row song sheet (Play Now / Like | Play Next / Play After | Pause Download / Cancel Download with its two group hairlines),
the Cached Songs artist list (sorting in the ... popup), the NetEase Settings page (Audio Quality and Cache) and the Audio
Quality and NetEase Cache pickers in English and Chinese, the liked-row stars and Favorites list (no stars) plus Cached Songs tracks, and the Sign In window in SHOW_QR (white card, 4-module quiet zone), SCANNED, EXPIRED and BLOCKED.
"""
import argparse, os, sys
from PIL import Image, ImageDraw
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import necode
import preview_icons as PI, preview_songs as PS, preview_settings as PST

W, H, NAV = 320, 450, 50
O = PI.offsets()
GREY, INK, HAIR = (0xAA, 0xAA, 0xAA), (255, 255, 255), (0x22, 0x22, 0x22)
ROW, TRACK, ICON, ICON_X, COVER, COVER_X, TEXT_X, CHEV_X, TEXT_END = 52, O['LIST_ROW_H'], 24, 16, 40, 8, 56, O['LIST_CHEV_X'], 310
ROOT_TOP, MENU_TOP, TRACK_TOP = NAV + 80, NAV + 60, NAV + O['SG_TOP']
TITLE_PX = O['SG_TITLE_PX'] if 'SG_TITLE_PX' in O else 32
TITLE_Y = O['LIST_TITLE_Y']; SUB_Y = O['LIST_SUB_Y']; TITLE_H = O['LIST_TITLE_H']; SUB_H = O['LIST_SUB_H']
CHEV = PI.M.pod_chevron((0x8A, 0x8A, 0x8A))
MORE_RIGHT = O['RM_MORE_RIGHT']
TRACK_TEXT_END = O['RM_MORE_RIGHT'] - O['RM_MORE_W'] + (O['RM_MORE_W'] - O['RM_DOTS_PX']) // 2 + O['RM_INK_X'] - O['RM_INK_GAP']
# Artists page (patch/nepage.c NP_ART_*): all three filter groups are measured at 16 px and wrapped into x 5..315. Area/type use 4 px minimum padding and stretch each multi-chip line
# to fill the column, while a lone wrapped chip stays compact; initials use 12 px padding and compact left-aligned wrapping. The selected chip has a #2C2C2E pill behind white 16 px
# text, unselected chips are #AAAAAA.
ART_BAR_Y, ART_CHIP_H, ART_BAR_PITCH = 54, 26, 28
ART_LEFT, ART_RIGHT, ART_PACK_PAD, ART_CHIP_PAD, ART_CHIP_GAP = 5, 315, 4, 12, 2
ART_FONT_PX = 16
ART_CHIP_ON = (0x2C, 0x2C, 0x2E)
ART_AREAS = ((-1, 'All'), (7, 'Chinese'), (96, 'Western'), (8, 'Japanese'), (16, 'Korean'), (0, 'Other'))
ART_TYPES = ((-1, 'All'), (1, 'Male'), (2, 'Female'), (3, 'Group'))
ART_INITIALS = ((-1, 'Popular'),) + tuple((c, chr(c)) for c in range(65, 91)) + ((0, '#'),)
ARTISTS = (('林俊杰', 0), ('周杰伦', 1), ('Taylor Swift', 4), ('Adele', 8), ('宇多田ヒカル', 10), ('BTS', 2), ('Billie Eilish', 3))
SEARCH_CATS = ((0, 'Artists'), (1, 'Albums'), (2, 'Songs'), (3, 'Playlists'))
ARTISTS_CN_MALE = (('林俊杰', 0), ('周杰伦', 1), ('薛之谦', 4), ('李荣浩', 7), ('毛不易', 9), ('许嵩', 3), ('王力宏', 6))
ARTIST = '林俊杰'
ALBUMS_SAMPLE = (('她说', '2010', 0), ('学不会', '2011', 1), ('因你而在', '2013', 4), ('新地球', '2014', 10), ('和自己对话', '2015', 8), ('伟大的渺小', '2017', 7))

# NetEase list management (patch/nepage.c: patch/grid.c + patch/azlist.c): playlist/album grid cells, A-Z list rows and
# selection marks. The geometry is the payload's (patch/offsets.inc GRID_*, SG_*, LIST_*).
GRID_COLS, GRID_COVER, GRID_GAP, GRID_MARGIN, GRID_R = (O[k] for k in ('GRID_COLS', 'GRID_COVER', 'GRID_GAP', 'GRID_MARGIN', 'GRID_R'))
GRID_TITLE_GAP, GRID_TITLE_H, GRID_SUB_H, GRID_ROW_GAP = (O[k] for k in ('GRID_TITLE_GAP', 'GRID_TITLE_H', 'GRID_SUB_H', 'GRID_ROW_GAP'))
GRID_CELL_H = GRID_COVER + GRID_TITLE_GAP + GRID_TITLE_H + GRID_SUB_H
GRID_PITCH = GRID_CELL_H + GRID_ROW_GAP
GRID_TOP = NAV + O['SG_TITLE_H'] + GRID_ROW_GAP
SG_TITLE_H, SG_HDR_H, SG_HDR_X = O['SG_TITLE_H'], O['SG_HDR_H'], O['SG_HDR_X']
SEL_COL, MARK, MARK_X, BAR_H, HDR_H, RAIL_INSET = O['SG_SEL_COL'], O['SG_MARK'], O['SG_MARK_X'], O['SG_BAR_H'], SG_HDR_H, O['SG_RAIL_INSET']
PLAYLISTS_SAMPLE = (('Road Trip', 12, 0), ('Late Night', 31, 1), ('Focus', 8, 2), ('Chill Mix', 5, 3), ('Morning', 14, 4), ('日本語のプレイリスト', 8, 10))
ALBUMS_AZ = (('Abbey Road', 'The Beatles', 2), ('A Love Supreme', 'John Coltrane', 1), ('Blue', 'Joni Mitchell', 7),
             ('Kind of Blue', 'Miles Davis', 0), ('Low', 'David Bowie', 11), ('Rumours', 'Fleetwood Mac', 4))


def tr(s, key):
    return PS.tr(s, key)


def _navbar(s, im, small=None, search=False, more=True):
    d = ImageDraw.Draw(im); d.rectangle((0, 0, W - 1, NAV - 1), fill=(0, 0, 0))
    PS.glass(s, im, 'ah_nav_back', 7, 44)
    if search or not more:
        PS.glass(s, im, 'ah_nav_np', 260, 60)
    else:
        PS.glass(s, im, 'pod_nav_more', 214)
        PS.glass(s, im, 'ah_nav_play', 260, 60)
    if small:
        s.text(im, O['NAV_TITLE_X'], NAV // 2, PS.fit(s, small, PI.title_px(s.tree), O['NAV_VIEW_X'] - O['NAV_TITLE_X']), PI.title_px(s.tree))


def _title(s, im, text):
    s.text(im, O['SG_TITLE_X'], NAV + O['SG_TITLE_H'] / 2, PS.fit(s, text, TITLE_PX, O['SG_TITLE_W']), TITLE_PX)


def _cover(s, im, color, x, y, side):
    im.alpha_composite(PI.rounded(PI.sample_cover(PI.ALBUMS[color][2], side), O['LIST_R']), (x, y))


def _star(s, im, x, title, y):
    """The grey 10 px liked star after a fitted title (patch/favset.c fs_star_after)."""
    PI.fav_star(s, im, x, title, 20, y + TITLE_Y, TITLE_H)


def _row(s, im, y, h, title, sub, art=None, cover=None, chev=True, badge=(), dots=False, fav=False):
    d = ImageDraw.Draw(im)
    if art:
        ic = s.img(art)
        if ic.width != ICON or ic.height != ICON: ic = ic.resize((ICON, ICON), Image.LANCZOS)
        im.alpha_composite(ic, (ICON_X + (ICON - ic.width) // 2, y + (h - ICON) // 2))
    elif cover is not None:
        _cover(s, im, cover, COVER_X, y + (h - COVER) // 2, COVER)
    if dots:
        gx = PS.dots_x(MORE_RIGHT, False)
        im.alpha_composite(PS.dots(s), (gx, y + (h - O['RM_DOTS_PX']) // 2))
        right = TRACK_TEXT_END
    elif chev and not badge:
        im.alpha_composite(CHEV, (CHEV_X, y + (h - 16) // 2))
        right = CHEV_X - 10
    else:
        right = CHEV_X - 10
    if badge:
        total = (30 if 'VIP' in badge else 0) + (42 if 'TRIAL' in badge else 0)
        bx = right - total
        if 'VIP' in badge: s.text(im, bx + 15, y + (h - 16) // 2 + 8, 'VIP', 12, GREY, 'm')
        if 'TRIAL' in badge:
            if 'VIP' in badge: bx += 30
            s.text(im, bx + 21, y + (h - 16) // 2 + 8, 'TRIAL', 12, GREY, 'm')
        text_r = right - total - 4
    else:
        text_r = right
    d.rectangle((TEXT_X, y + h - 1, TEXT_END, y + h - 1), fill=HAIR)
    if sub is not None:
        shown = s.clip(title, 20, text_r - TEXT_X - (O['FS_STAR_ROOM'] if fav else 0))
        s.text(im, TEXT_X, y + TITLE_Y + TITLE_H / 2, shown, 20, INK)
        if fav: _star(s, im, TEXT_X, shown, y)
        s.text(im, TEXT_X, y + SUB_Y + SUB_H / 2, s.clip(sub, 18, text_r - TEXT_X), 18, GREY)
    else:
        s.text(im, TEXT_X, y + (h - TITLE_H) / 2 + TITLE_H / 2, s.clip(title, 20, text_r - TEXT_X), 20, INK)


def _root(s, logged):
    im = Image.new('RGBA', (W, H), (0, 0, 0, 255))
    _navbar(s, im)
    _title(s, im, tr(s, 'NetEase Cloud Music'))
    if logged:
        s.text(im, O['SG_TITLE_X'], NAV + 52 + 10, s.clip('这是一个非常非常长的中文昵称用来测试截断', 18, 190), 18, GREY)
        s.text(im, O['SG_TITLE_X'] + O['SG_TITLE_W'], NAV + 52 + 10, tr(s, 'VIP member'), 18, GREY, 'r')
        rows = [('Recommendations', 'pod_ic_netease'), ('Charts', 'pod_ic_lsstats'), ('Artists', 'pod_ic_artists'),
                ('Search', 'pod_ic_search'), ('Podcasts', 'pod_ic_podcasts'), ('My Music', 'pod_ic_fav'),
                ('Cached Songs', 'pod_ic_songs')]
        for i, (title, art) in enumerate(rows):
            _row(s, im, ROOT_TOP + i * ROW, ROW, tr(s, title), None, art=art)
    else:
        s.text(im, O['SG_TITLE_X'], NAV + 52 + 10, tr(s, 'Sign in to NetEase Cloud Music'), 18, GREY)
        for x, y, w, h, key in ((16, NAV + 100, 288, 40, 'Scan with NetEase Cloud Music'), (16, NAV + 152, 288, 40, 'Import Cookie')):
            ImageDraw.Draw(im).rounded_rectangle((x, y, x + w - 1, y + h - 1), radius=h // 2, fill=(0x1C, 0x1C, 0x1E))
            s.text(im, x + w // 2, y + h / 2, tr(s, key), 16, INK, 'm')
        _row(s, im, NAV + 220, ROW, tr(s, 'Cached Songs'), None, art='pod_ic_songs')
    return im


def _art_group(s, keys, init, pad, fill):
    """One filter group as patch/nepage.c np_art_layout_group measures it at 16 px: wrap into x 5..315, then (fill) share
    each multi-chip line's leftover width across its chips; a lone wrapped chip keeps its measured width. Returns
    [(index, label, x, w, row)] and the line count."""
    row, x, items = 0, ART_LEFT, []
    for i, (value, key) in enumerate(keys):
        label = (tr(s, key) if key == 'Popular' else key) if init else tr(s, key)
        w = min(s.font.width(label, ART_FONT_PX) + pad, ART_RIGHT - ART_LEFT)
        if x > ART_LEFT and x + w > ART_RIGHT:
            row, x = row + 1, ART_LEFT
        items.append([i, label, x, w, row])
        x += w + ART_CHIP_GAP
    if fill:
        i = 0
        while i < len(items):
            end = i
            while end + 1 < len(items) and items[end + 1][4] == items[i][4]:
                end += 1
            count = end - i + 1
            extra = ART_RIGHT - (items[end][2] + items[end][3])
            if count > 1 and extra > 0:
                base, rem, cx = extra // count, extra % count, ART_LEFT
                for j in range(i, end + 1):
                    items[j][3] += base + (1 if j - i < rem else 0)
                    items[j][2] = cx
                    cx += items[j][3] + ART_CHIP_GAP
            i = end + 1
    return items, row + 1


def _artists_filters(s, im, area=0, typ=0, initial=-1):
    d = ImageDraw.Draw(im)
    area_items, area_rows = _art_group(s, ART_AREAS, False, ART_PACK_PAD, True)
    type_items, type_rows = _art_group(s, ART_TYPES, False, ART_PACK_PAD, True)
    init_items, init_rows = _art_group(s, ART_INITIALS, True, ART_CHIP_PAD, False)
    groups = ((area_items, 0, lambda i: i == area),
              (type_items, area_rows, lambda i: i == typ),
              (init_items, area_rows + type_rows, lambda i, keys=ART_INITIALS: keys[i][0] == initial))
    for items, start, selected in groups:
        draws = [(x, ART_BAR_Y + (start + row) * ART_BAR_PITCH, w) for i, _, x, w, row in items if selected(i)]
        for x, y0, w in draws:
            y = NAV + y0
            d.rectangle((x + 1, y + 1, x + w - 2, y + ART_CHIP_H - 2), fill=ART_CHIP_ON)
        for i, label, x, w, row in items:
            y = NAV + ART_BAR_Y + (start + row) * ART_BAR_PITCH
            s.text(im, x + w / 2, y + ART_CHIP_H / 2, label, ART_FONT_PX, INK if selected(i) else GREY, 'm')
    return ART_BAR_Y + (area_rows + type_rows + init_rows) * ART_BAR_PITCH + 2


def _artists(s, area=0, typ=0, initial=-1, rows=ARTISTS):
    im = Image.new('RGBA', (W, H), (0, 0, 0, 255)); _navbar(s, im)
    _title(s, im, tr(s, 'Artists'))
    top = _artists_filters(s, im, area, typ, initial)
    for i, (name, ci) in enumerate(rows):
        _row(s, im, NAV + top + i * ROW, ROW, name, None, cover=ci)
    return im


def _artist_menu(s):
    im = Image.new('RGBA', (W, H), (0, 0, 0, 255)); _navbar(s, im)
    _title(s, im, ARTIST)
    for i, (key, art) in enumerate((('Hot Songs', 'pod_ic_songs'), ('Albums', 'pod_ic_albums'))):
        _row(s, im, MENU_TOP + i * ROW, ROW, tr(s, key), None, art=art)
    return im


def _search(s, cat):
    im = Image.new('RGBA', (W, H), (0, 0, 0, 255)); d = ImageDraw.Draw(im)
    _navbar(s, im, search=True)
    PS.round_rect(im, 59, 7, 201, 36, 18, PS.PILL_RGB)
    im.alpha_composite(s.img('qk_mag'), (59 + 12, 7 + 10))
    s.text(im, 59 + 36, 7 + 18, 'Jay', 18, INK)
    im.alpha_composite(s.img('qk_clear'), (59 + 201 - 36 + 10, 7 + 10))
    x = 12
    for i, (_value, label) in enumerate(SEARCH_CATS):
        text = tr(s, label)
        w = s.font.width(text, 16) + 24
        y = NAV
        PS.round_rect(im, x, y, w, 26, 13, (0xE5, 0xE5, 0xEA) if i == cat else PS.PILL_RGB)
        s.text(im, x + w / 2, y + 13, text, 16, (0x1C, 0x1C, 0x1E) if i == cat else INK, 'm')
        x += w + 6
    d.rectangle((0, NAV + 32, W, NAV + 32), fill=(0x2C, 0x2C, 0x2E))
    top = 34
    if cat == 2:
        pill_y = top + 8
        for name, x, label, glyph in (('ne_play', O['SG_PILL_X0'], 'Play', 'sg_play'), ('ne_shuffle', O['SG_PILL_X1'], 'Shuffle', 'sg_shuffle')):
            PS.pill(s, im, x, NAV + pill_y, tr(s, label), s.img(glyph), w=O['SG_PILL_W'])
        # the compact Select button in the Songs category (patch/nepage.c ne_select)
        PS.round_rect(im, 278, NAV + pill_y, 32, O['SG_PILL_H'], 20, PS.PILL_RGB)
        g = s.img('pod_ic_vsselect'); im.alpha_composite(g, (278 + (32 - g.width) // 2, NAV + pill_y + (O['SG_PILL_H'] - g.height) // 2))
        top = pill_y + O['SG_PILL_H'] + 12
        rows_data = [('Jay Song', 'Artist', 0, ('VIP',), True), ('Night Drive', 'Midnight Ensemble', 3, ('VIP', 'TRIAL'), False),
                     ('Blue in Green', 'Miles Davis', 6, (), True), ('Trial Song', 'New Band', 4, ('TRIAL',), False)]
        for i, (title, sub, color, badges, fav) in enumerate(rows_data):
            _row(s, im, NAV + top + i * TRACK, TRACK, title, sub, cover=color, badge=badges, dots=True, fav=fav)
    else:
        rows_data = {
            0: [('Artist A', 'Alias A', 0, False), ('Artist B', '', 6, False)],
            1: [('Album A', 'Artist A', 0, False), ('Album B', 'Artist B', 4, False)],
            3: [('Road Trip', 'Alice', 0, False), ('Chill Mix', 'Bob', 3, False)],
        }[cat]
        for i, (title, sub, color, fav) in enumerate(rows_data):
            _row(s, im, NAV + top + i * TRACK, TRACK, title, sub or None, cover=color, chev=True, fav=fav)
    return im


def _artist_songs(s):
    im = Image.new('RGBA', (W, H), (0, 0, 0, 255)); _navbar(s, im)
    _title(s, im, tr(s, 'Hot Songs'))
    for name, x, label, glyph in (('ne_play', O['SG_PILL_X0'], 'Play', 'sg_play'), ('ne_shuffle', O['SG_PILL_X1'], 'Shuffle', 'sg_shuffle')):
        PS.pill(s, im, x, NAV + O['SG_PILL_Y'], tr(s, label), s.img(glyph), w=O['SG_PILL_W'])
    tracks = [
        ('江南', '林俊杰', 0, ('VIP',)),
        ('可惜没如果', '林俊杰', 6, ('VIP', 'TRIAL')),
        ('A Very Long Hot Song Title That Must Be Truncated Before Its Badges', '林俊杰', 3, ('VIP',)),
        ('修炼爱情', '林俊杰', 4, ('TRIAL',)),
    ]
    for i, (title, sub, color, badges) in enumerate(tracks):
        _row(s, im, TRACK_TOP + i * TRACK, TRACK, title, sub, cover=color, badge=badges, dots=True)
    y = TRACK_TOP + len(tracks) * TRACK + 4
    s.text(im, TEXT_X, y + 10, tr(s, 'Showing first 1000 tracks'), 18, GREY)
    return im


def _artist_albums(s):
    im = Image.new('RGBA', (W, H), (0, 0, 0, 255)); _navbar(s, im)
    _title(s, im, tr(s, 'Albums'))
    for i, (title, year, color) in enumerate(ALBUMS_SAMPLE):
        _row(s, im, MENU_TOP + i * TRACK, TRACK, title, year, cover=color)
    return im


def _mymusic(s):
    im = Image.new('RGBA', (W, H), (0, 0, 0, 255)); _navbar(s, im)
    _title(s, im, tr(s, 'My Music'))
    for i, (key, art) in enumerate((('Favorites', 'pod_ic_fav'), ('Recently Played', 'pod_ic_recent'), ('Created Playlists', 'pod_ic_playlists'), ('Subscribed Playlists', 'pod_ic_fav'), ('Albums', 'pod_ic_albums'))):
        _row(s, im, MENU_TOP + i * ROW, ROW, tr(s, key), None, art=art)
    return im


def _chart_categories(s):
    im = Image.new('RGBA', (W, H), (0, 0, 0, 255)); _navbar(s, im)
    _title(s, im, tr(s, 'Charts'))
    for i, (key, art) in enumerate((('Official Charts', 'pod_ic_lsstats'), ('Other Charts', 'pod_ic_playlists'))):
        _row(s, im, MENU_TOP + i * ROW, ROW, tr(s, key), None, art=art)
    return im


def _charts(s):
    im = Image.new('RGBA', (W, H), (0, 0, 0, 255)); _navbar(s, im)
    _title(s, im, tr(s, 'Official Charts'))
    rows = [('飙升榜', '每天更新', 0), ('新歌榜', '每天更新', 1), ('原创榜', '每周更新', 2), ('热歌榜', '每天更新', 3)]
    for i, (name, freq, color) in enumerate(rows):
        _row(s, im, MENU_TOP + i * TRACK, TRACK, name, freq, cover=color)
    return im


def _tracks(s, favorites=False):
    im = Image.new('RGBA', (W, H), (0, 0, 0, 255)); _navbar(s, im)
    _title(s, im, tr(s, 'Favorites') if favorites else 'Chill Favorites')
    for name, x, label, glyph in (('ne_play', O['SG_PILL_X0'], 'Play', 'sg_play'), ('ne_shuffle', O['SG_PILL_X1'], 'Shuffle', 'sg_shuffle')):
        PS.pill(s, im, x, NAV + O['SG_PILL_Y'], tr(s, label), s.img(glyph), w=O['SG_PILL_W'])
    tracks = [
        ('Blue in Green', 'Miles Davis', 0, ()),
        ('A Very Long Track Title That Must Be Truncated Before Its Badges', 'A Very Long Artist Name Too', 6, ('VIP', 'TRIAL')),
        ('Night Drive (Live at the Opera House, 2019 Remaster)', 'Midnight Ensemble', 3, ('VIP',)),
        ('Trial Track', 'New Band', 4, ('TRIAL',)),
    ]
    for i, (title, sub, color, badges) in enumerate(tracks):
        _row(s, im, TRACK_TOP + i * TRACK, TRACK, title, sub, cover=color, badge=badges, dots=True,
             fav=(not favorites and i in (0, 2)))
    y = TRACK_TOP + len(tracks) * TRACK + 4
    s.text(im, TEXT_X, y + 10, tr(s, 'Showing first 1000 tracks'), 18, GREY)
    return im


def _track_sub(s, n):
    return tr(s, '%d track' if n == 1 else '%d tracks').replace('%d', str(n))


def _grid_page(s, title, rows, more=True):
    """A playlist/album Grid page (patch/nepage.c np_paint_grid): the navbar, large title, then two GRID_COVER
    covers a row (GRID_GAP apart from GRID_MARGIN), title 18 px and sub 15 px grey under each; rows GRID_PITCH apart."""
    im = Image.new('RGBA', (W, H), (0, 0, 0, 255)); _navbar(s, im, more=more)
    _title(s, im, tr(s, title))
    for i, (name, sub, color) in enumerate(rows):
        x = GRID_MARGIN + (i % GRID_COLS) * (GRID_COVER + GRID_GAP)
        top = GRID_TOP + (i // GRID_COLS) * GRID_PITCH
        if top >= H: continue
        cover = PI.rounded(PI.sample_cover(PI.ALBUMS[color][2], GRID_COVER), GRID_R)
        y1 = min(H, top + GRID_COVER)
        im.alpha_composite(cover.crop((0, 0, GRID_COVER, y1 - top)), (x, top))
        ty = top + GRID_COVER + GRID_TITLE_GAP
        if ty + GRID_TITLE_H <= H:
            s.text(im, x, ty + GRID_TITLE_H / 2, s.clip(name, 18, GRID_COVER), 18, INK)
        if ty + GRID_TITLE_H + GRID_SUB_H <= H:
            s.text(im, x, ty + GRID_TITLE_H + GRID_SUB_H / 2, s.clip(sub, 15, GRID_COVER), 15, GREY)
    return im


def _playlists_grid(s):
    rows = [(name, _track_sub(s, n), color) for name, n, color in PLAYLISTS_SAMPLE]
    return _grid_page(s, 'Recommended Playlists', rows)


def _playlists_list(s):
    """Playlist List view in Default order (patch/nepage.c): 64 px rows with a 40 px cover, title/sub and the chevron; no
    sections or rail outside Title order."""
    im = Image.new('RGBA', (W, H), (0, 0, 0, 255)); _navbar(s, im)
    _title(s, im, tr(s, 'Recommended Playlists'))
    for i, (name, n, color) in enumerate(PLAYLISTS_SAMPLE):
        _row(s, im, MENU_TOP + i * TRACK, TRACK, name, _track_sub(s, n), cover=color)
    return im


def _albums_grid(s):
    rows = [(name, artist, i) for i, (name, artist, _rgb) in enumerate(PI.ALBUMS[:6])]
    return _grid_page(s, 'Albums', rows)


def _albums_list_az(s):
    """Album List view with Title A-Z sort (patch/nepage.c + patch/azlist.c): 28 px section headers, 64 px rows at az_row_y,
    the rows' right side inset by SG_RAIL_INSET and the compact A-Z rail beside them."""
    im = Image.new('RGBA', (W, H), (0, 0, 0, 255)); d = ImageDraw.Draw(im); _navbar(s, im)
    _title(s, im, tr(s, 'Albums'))
    rows = sorted(ALBUMS_AZ, key=lambda r: r[0].casefold())
    sections = []
    for row in rows:
        letter = row[0][0].upper()
        if not sections or sections[-1][0] != letter: sections.append((letter, []))
        sections[-1][1].append(row)
    y = MENU_TOP; hair_end = O['LIST_HAIR_END'] - RAIL_INSET; text_end = O['LIST_CHEV_X'] - 10 - RAIL_INSET
    for letter, items in sections:
        s.text(im, SG_HDR_X, y + (SG_HDR_H - 1) / 2, letter, 20, INK)
        y += SG_HDR_H
        for name, artist, color in items:
            _cover(s, im, color, COVER_X, y + (TRACK - COVER) // 2, COVER)
            tx = TEXT_X
            s.text(im, tx, y + TITLE_Y + TITLE_H / 2, s.clip(name, 20, text_end - tx), 20, INK)
            s.text(im, tx, y + SUB_Y + SUB_H / 2, s.clip(artist, 18, text_end - tx), 18, GREY)
            im.alpha_composite(CHEV, (O['LIST_CHEV_X'] - RAIL_INSET, y + (TRACK - 16) // 2))
            d.rectangle((tx, y + TRACK - 1, hair_end, y + TRACK - 1), fill=HAIR)
            y += TRACK
    PS.rail(s, im, [letter for letter, _ in sections], None, H - NAV)
    return im


def _card_open(s, base, rows, glass, hairs):
    base.alpha_composite(Image.new('RGBA', base.size, (0, 0, 0, 0x82)))
    return PI.view_card(s, base, rows, glass, hairs)


def _view_sort_playlists(s):
    """The shared view-sort card (patch/viewsort.c) opened by "..." on a playlist/album list: Grid/List above Default,
    Title, Tracks, Plays, with the current view and Title A-Z ticked and a hairline above the sort group."""
    rows = [('Grid', 'pod_ic_vsgrid', True, None), ('List', 'pod_ic_vslist', False, None),
            ('Default', None, False, None), ('Title', None, True, tr(s, 'A–Z')),
            ('Tracks', None, False, None), ('Plays', None, False, None)]
    return _card_open(s, _playlists_grid(s), rows, 'vs_glass6', (2,))


def _view_sort_songs(s):
    """The song-list card (patch/nepage.c NP_LIST_SONG): Select, then Default, Title, Artist, Album (no Grid/List or Download),
    with the action group's hairline above the sorts."""
    rows = [('Select', 'pod_ic_vsselect', False, None),
            ('Default', None, False, None), ('Title', None, True, tr(s, 'A–Z')),
            ('Artist', None, False, None), ('Album', None, False, None)]
    return _card_open(s, _tracks(s), rows, 'vs_glass5', (1,))


def _view_sort_album_tracks(s):
    """An album's tracks card: Select, Add to My Albums (Remove inside My Music), then the four sorts; six rows."""
    rows = [('Select', 'pod_ic_vsselect', False, None), ('Add to My Albums', 'pod_ic_vsadd', False, None),
            ('Default', None, False, None), ('Title', None, True, tr(s, 'A–Z')),
            ('Artist', None, False, None), ('Album', None, False, None)]
    return _card_open(s, _tracks(s), rows, 'vs_glass6', (2,))


def _add_picker(s):
    """The Add to Playlist target picker (patch/nepage.c NP_MY_CREATED with pick=1): the same grid of the account's
    created playlists, without Favorites or subscribed lists and without the "..." sort card."""
    rows = [(name, _track_sub(s, n), color) for name, n, color in PLAYLISTS_SAMPLE[:4]]
    return _grid_page(s, 'Add to Playlist', rows, more=False)


def _selection(s):
    """Song-list selection mode (patch/nepage.c + patch/selmode.c): close x, "2 Selected", Select All, the bottom
    Download / Play Next / Play After / Add / Remove capsule, 26 px marks at x 8, marked rows' faint fill and the content shifted SG_SEL_COL right."""
    im = Image.new('RGBA', (W, H), (0, 0, 0, 255)); d = ImageDraw.Draw(im)
    d.rectangle((0, 0, W - 1, NAV - 1), fill=(0, 0, 0))
    PS.glass(s, im, 'ah_nav_close', 7, 44)
    s.text(im, O['NAV_TITLE_X'], NAV // 2, PS.fit(s, tr(s, '%d Selected').replace('%d', '2'), PI.title_px(s.tree), O['SG_SELALL_X'] - O['NAV_TITLE_X']), PI.title_px(s.tree))
    PS.selall(s, im, tr(s, 'Select All'))
    _title(s, im, 'Chill Favorites')
    tracks = [('Blue in Green', 'Miles Davis', 0, ()),
              ('A Very Long Track Title That Must Be Truncated Before Its Badges', 'A Very Long Artist Name Too', 6, ('VIP', 'TRIAL')),
              ('Night Drive (Live at the Opera House, 2019 Remaster)', 'Midnight Ensemble', 3, ('VIP',)),
              ('Trial Track', 'New Band', 4, ('TRIAL',))]
    marked = {0, 2}; on, off = s.img('selected'), s.img('unselect')
    for i, (title, sub, color, badge) in enumerate(tracks):
        y = TRACK_TOP + i * TRACK
        if i in marked:
            d.rectangle((0, y, W - 1, y + TRACK - 2), fill=(0x12, 0x12, 0x12))
        im.alpha_composite(on if i in marked else off, (MARK_X, y + (TRACK - MARK) // 2))
        tx = TEXT_X + SEL_COL
        _cover(s, im, color, COVER_X + SEL_COL, y + (TRACK - COVER) // 2, COVER)
        d.rectangle((tx, y + TRACK - 1, TEXT_END, y + TRACK - 1), fill=HAIR)
        total = (30 if 'VIP' in badge else 0) + (42 if 'TRIAL' in badge else 0)
        right = TEXT_END - total - (4 if badge else 0)
        s.text(im, tx, y + TITLE_Y + TITLE_H / 2, s.clip(title, 20, right - tx), 20, INK)
        s.text(im, tx, y + SUB_Y + SUB_H / 2, s.clip(sub, 18, right - tx), 18, GREY)
        if badge:
            bx = TEXT_END - total
            if 'VIP' in badge: s.text(im, bx + 15, y + (TRACK - 16) // 2 + 8, 'VIP', 12, GREY, 'm'); bx += 30
            if 'TRIAL' in badge: s.text(im, bx + 21, y + (TRACK - 16) // 2 + 8, 'TRIAL', 12, GREY, 'm')
    PS.selbar(s, im, H, ('dl', 'next', 'after', 'pladd', 'pldel'), True)
    return im


def _row_sheet(s):
    """The NetEase song row sheet (patch/nepage.c np_open_rowmenu + patch/rowmenu.c): the 6-row glass card with the group
    hairlines after Like and Play After; Play Now / Like | Play Next / Play After | Pause Download / Cancel Download."""
    im = _tracks(s)
    im.alpha_composite(Image.new('RGBA', im.size, (0, 0, 0, 0x82)))
    rows = (('Play Now', 'rm_ic_pplay'), ('Unlike', 'rm_ic_fav'), ('Play Next', 'rm_ic_next'),
            ('Play After', 'rm_ic_after'), ('Pause Download', 'pod_ic_pause'), ('Cancel Download', 'rm_ic_cxdl'))
    rh = O['PM_ROW_H']; y0 = H - len(rows) * rh
    im.alpha_composite(s.img('pc_sheet%d' % len(rows)), (0, y0))
    for i, (label, glyph) in enumerate(rows):
        y = y0 + i * rh
        if i in (2, 4):
            im.alpha_composite(Image.new('RGBA', (W, 1), (255, 255, 255, 0x22)), (0, y))
        g = s.img(glyph)
        im.alpha_composite(g, (14, y + (rh - g.height) // 2))
        s.text(im, 48, y + rh / 2, tr(s, label), 18, INK)
    return im


def _cached(s):
    im = Image.new('RGBA', (W, H), (0, 0, 0, 255)); _navbar(s, im)
    _title(s, im, tr(s, 'Cached Songs'))
    for name, x, label, glyph in (('ne_play', O['SG_PILL_X0'], 'Play', 'sg_play'), ('ne_shuffle', O['SG_PILL_X1'], 'Shuffle', 'sg_shuffle')):
        PS.pill(s, im, x, NAV + O['SG_PILL_Y'], tr(s, label), s.img(glyph), w=O['SG_PILL_W'])
    top = NAV + O['SG_TOP']
    rows = [('Miles Davis', '2 Albums · 5 songs', 'pod_ic_artists', 0), ('Midnight Ensemble', '1 Album · 2 songs', 'pod_ic_artists', 0),
            ('Unknown', '1 Album · 1 song', 'pod_ic_artists', 0)]
    for i, (title, sub, art, _) in enumerate(rows):
        _row(s, im, top + i * TRACK, TRACK, title, sub, art=art)
    s.text(im, TEXT_X, top + len(rows) * TRACK + 4 + 10, '8 songs · 12 MB', 18, GREY)
    return im


def _cached_tracks(s):
    im = Image.new('RGBA', (W, H), (0, 0, 0, 255)); _navbar(s, im)
    _title(s, im, 'Kind of Blue')
    for name, x, label, glyph in (('ne_play', O['SG_PILL_X0'], 'Play', 'sg_play'), ('ne_shuffle', O['SG_PILL_X1'], 'Shuffle', 'sg_shuffle')):
        PS.pill(s, im, x, NAV + O['SG_PILL_Y'], tr(s, label), s.img(glyph), w=O['SG_PILL_W'])
    tracks = [('So What', 'Miles Davis', 0, (), True), ('Freddie Freeloader', 'Miles Davis', 0, (), False),
              ('Blue in Green', 'Miles Davis', 0, (), True), ('All Blues', 'Miles Davis', 0, (), False)]
    for i, (title, sub, color, badges, fav) in enumerate(tracks):
        _row(s, im, TRACK_TOP + i * TRACK, TRACK, title, sub, cover=color, badge=badges, dots=True, fav=fav)
    return im


def _login(s, state):
    im = Image.new('RGBA', (W, H), (0, 0, 0, 255)); d = ImageDraw.Draw(im)
    _navbar(s, im)
    s.text(im, O['NAV_TITLE_X'], NAV // 2, PS.fit(s, tr(s, 'Sign In'), PI.title_px(s.tree), 202), PI.title_px(s.tree))
    if state in ('showqr', 'scanned'):
        d.rounded_rectangle((16, 54, 16 + 288 - 1, 54 + 288 - 1), radius=18, fill=(255, 255, 255))
        rows = necode.encode('https://music.163.com/login?codekey=kc')
        for yy, row in enumerate(rows):
            for xx, on in enumerate(row):
                if on:
                    x0 = 16 + 9 + 24 + xx * 6; y0 = 54 + 9 + 24 + yy * 6
                    d.rectangle((x0, y0, x0 + 5, y0 + 5), fill=(0, 0, 0))
    status = {'showqr': 'Scan with NetEase Cloud Music', 'scanned': 'Scanned, confirm on phone', 'expired': 'QR code expired',
              'blocked': 'NetEase requested verification. Import a cookie file.'}[state]
    text = tr(s, status)
    lines, cur = [], ''
    for word in text.split(' '):
        t = (cur + ' ' + word).strip()
        if cur and s.font.width(t, 15) > 300: lines.append(cur); cur = word
        else: cur = t
    if cur: lines.append(cur)
    for i, ln in enumerate(lines):
        s.text(im, 160, 346 + 22 - (len(lines) - 1) * 10 + i * 20, ln, 15, INK, 'm')
    for x, label in ((16, 'Refresh QR Code'), (164, 'Import Cookie')):
        d.rounded_rectangle((x, 396, x + 140 - 1, 396 + 40 - 1), radius=20, fill=(0x1C, 0x1C, 0x1E))
        s.text(im, x + 70, 396 + 20, tr(s, label), 17, INK, 'm')
    return im


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('workdir'); ap.add_argument('outdir')
    a = ap.parse_args()
    os.makedirs(a.outdir, exist_ok=True)
    s = PI.Side(a.workdir, True, 'en_US')
    szh = PI.Side(a.workdir, True, 'zh_CN')
    sru = PI.Side(a.workdir, True, 'ru_RU')
    picker_en = PST.draw_page(s, 'm1plus_netquality', state={'shown': {'pod_check3'}})
    picker_zh = PST.draw_page(szh, 'm1plus_netquality', state={'shown': {'pod_check3'}})
    cache_en = PST.draw_page(s, 'm1plus_necache', state={'shown': {'pod_check0'}})
    cache_zh = PST.draw_page(szh, 'm1plus_necache', state={'shown': {'pod_check0'}})
    settings_en = PST.draw_page(s, 'm1plus_neset', state={'values': {'pod_value0': tr(s, 'Lossless'), 'pod_value1': tr(s, 'While Playing')}})
    settings_zh = PST.draw_page(szh, 'm1plus_neset', state={'values': {'pod_value0': tr(szh, 'Lossless'), 'pod_value1': tr(szh, 'While Playing')}})
    panels = [
        ('netease-root-unlogged', _root(s, False)),
        ('netease-root-logged', _root(s, True)),
        ('netease-search-songs', _search(s, 2)),
        ('netease-search-playlists', _search(s, 3)),
        ('netease-search-albums', _search(s, 1)),
        ('netease-search-artists', _search(s, 0)),
        ('netease-artists', _artists(s)),
        ('netease-artists-filtered', _artists(s, 1, 1, -1, ARTISTS_CN_MALE)),
        ('netease-artists-ru', _artists(sru, 0, 0, 65)),
        ('netease-artist-menu', _artist_menu(s)),
        ('netease-artist-hot-songs', _artist_songs(s)),
        ('netease-artist-albums', _artist_albums(s)),
        ('netease-playlists-grid', _playlists_grid(s)),
        ('netease-playlists-list', _playlists_list(s)),
        ('netease-albums-grid', _albums_grid(s)),
        ('netease-albums-list-az', _albums_list_az(s)),
        ('netease-view-sort-card', _view_sort_playlists(s)),
        ('netease-songs-sort-card', _view_sort_songs(s)),
        ('netease-album-tracks-sort-card', _view_sort_album_tracks(s)),
        ('netease-add-playlist-picker', _add_picker(s)),
        ('netease-selection', _selection(s)),
        ('netease-row-sheet', _row_sheet(s)),
        ('netease-mymusic', _mymusic(s)),
        ('netease-chart-categories', _chart_categories(s)),
        ('netease-charts', _charts(s)),
        ('netease-tracks', _tracks(s)),
        ('netease-favorites', _tracks(s, favorites=True)),
        ('netease-cached', _cached(s)),
        ('netease-cached-tracks', _cached_tracks(s)),
        ('netease-settings-en', settings_en),
        ('netease-settings-zh', settings_zh),
        ('netease-quality-en', picker_en),
        ('netease-quality-zh', picker_zh),
        ('netease-cache-en', cache_en),
        ('netease-cache-zh', cache_zh),
        ('netease-login-showqr', _login(s, 'showqr')),
        ('netease-login-scanned', _login(s, 'scanned')),
        ('netease-login-expired', _login(s, 'expired')),
        ('netease-login-blocked', _login(s, 'blocked')),
    ]
    for name, im in panels:
        im.convert('RGB').save(os.path.join(a.outdir, name + '.png'))
    print('wrote', len(panels), 'panels to', a.outdir)


if __name__ == '__main__':
    main()
