"""The stock pages are not restyled: every stock asset (ui, styles, images, strings, fonts) and the code-built navbars of the stock pages (their builders' bytes in demo)
are byte-identical to the digests in test/navbars-stock.sha256. What the mod adds or changes is named in NEW_IMAGES, OVERLAY_UI and OUR_FILES."""
import glob, hashlib, json, os
from harness import *   # noqa: F401,F403  (test/patch.py initialises the harness before loading a module)
import awtk_strings, awtk_ui, mod_icons, mod_overlays, pod_i18n, pod_ui

HERE = os.path.dirname(os.path.abspath(__file__))
DIGESTS = os.path.join(os.path.dirname(HERE), 'navbars-stock.sha256')
NEW_IMAGES = ('pod_vol_', 'pod_volhud_', 'pod_nav_', 'pod_sb_', 'nb_fade', 'ah_', 'pl_glass', 'pl_ic_', 'rm_', 'sg_', 'vs_', 'np_', 'dm_', 'dp_', 'pod_ic_', 'ipod_', 'tape_', 'vinyl_', 'vu_', 'qk_', 'pod_ci_', 'pod_chev', 'pod_check', 'pod_sl_', 'se_', 'fo_ic_', 'fi_ic_', 'pod_es_', 'rn_', 'wf_', 'nd_st_', 'td_tab_', 'pq_glass', 'drop_cc_', 'drop_sleep', 'drop_sleepopen', 'drop_settings', 'drop_equalizer', 'drop_power', 'drop_airplay', 'drop_airplayopen', 'drop_dlna', 'drop_dlnaopen', 'drop_transfer', 'drop_shot', 'drop_dark', 'drop_darkon', 'p_folder')      # the images this work adds or changes (all ours; ah_*: the album page's buttons, tint and navbar; np_*: Now Playing's glyphs and discs; pl_*: the Playlists page's menu, docs/modules/playlists.md; sg_*: the Songs page's); dm_ / dp_: the Daily Mix card and page; pod_ic_*: the menu and settings row glyphs (tools/mod_icons.py POD_ROWS); ipod_*: the Pod page's click wheel; tape_*: the Tape page's pictures
OVERLAY_UI = ('confirminfo_dialog.bin', 'rippercompleted_dialog.bin', 'cardupdate_dialog.bin', 'formatcard_dialog.bin', 'dialog_autoshutdown.bin')   # the ui files tools/mod_overlays.py restyles (docs/modules/overlays.md; their window themes in styles/ stay stock)
OUR_FILES = ('about_page.bin', 'albuminfo_page.bin', 'lyrics.ttf')  # lyrics.ttf: the lyrics' bold face (docs/modules/lyrics.md, a second font file next to default.ttf); the About page (the digest was taken when it carried the release tag; it is stock again, our own About page is m1plus_about) and the plain stock album page (its ui file: the navbar's y, as allmusic_page's)
# the code-built stock navbars: (first, last + 1) of the builders' bytes in demo (the albuminfo navbar builder up to the song-sort button, music_create_tablerow .. the replay-gain set, Folders, Artists/Genres/Composers, stock Playlists)
BUILDERS = ((0x5285ac, 0x5289d0), (0x52a1f4, 0x52a7f0), (0x534adc, 0x534ec0), (0x538988, 0x538fc0), (0x540df8, 0x541100))


def stock_digests(assets):
    """{area: sha256 of the sorted (relative path, file sha256) list} over assets/ (release/assets), without our pages and images (ui/m1plus_*, NEW_IMAGES) and
    OUR_FILES, and 'demo-builders': the bytes of the stock pages' navbar builders in demo."""
    out = {}
    for area in ('default/raw/ui', 'default/raw/styles', 'default/raw/images', 'default/raw/strings', 'default/raw/fonts'):
        h = hashlib.sha256()
        for f in sorted(glob.glob(os.path.join(assets, area, '**', '*'), recursive=True)):
            if not os.path.isfile(f): continue
            rel = os.path.relpath(f, assets); name = os.path.basename(f)
            if (area.endswith('/ui') and name.startswith('m1plus_')) or name in OUR_FILES or (area.endswith('/ui') and name in OVERLAY_UI) or (name.endswith('.png') and name[:-4] in mod_overlays.NAMES) or (area.endswith('/images') and name.startswith(NEW_IMAGES)): continue
            data = open(f, 'rb').read()
            if area.endswith('/strings'):   # the string tables without OUR keys (tools/pod_i18n.py TEXT, which every feature adds to) the other stock keys and their texts only
                data = awtk_strings.serialize([kv for kv in awtk_strings.parse(data) if kv[0] not in pod_i18n.TEXT])
            h.update(rel.encode() + b'\0' + hashlib.sha256(data).digest())
        out[area] = h.hexdigest()
    return out


def builder_digest(demo):
    """The builders' bytes, without the row constructors' calls into the payload (patch/rows.json row_layout_calls: a jal whose target moves whenever the payload before
    patch/rows.c grows; tools/pod.py pins and writes them), hashed as zero words."""
    calls = {int(s[0], 16) for s in json.load(open(pod.ROWS_JSON))['row_layout_calls']['sites']}
    h = hashlib.sha256()
    for a, b in BUILDERS:
        for ad in range(a, b, 4): h.update(bytes(4) if ad in calls else demo[pod.fileoff(demo, ad):pod.fileoff(demo, ad) + 4])
    return h.hexdigest()


def run(ctx):
    expect = ctx.expect
    raw = os.path.join(WORK, 'rootfs', 'release', 'assets', 'default', 'raw')
    assets = os.path.join(WORK, 'rootfs', 'release', 'assets')
    xx = os.path.join(raw, 'images', 'xx')

    # stock pages are main's
    want = dict(l.split()[::-1] for l in open(DIGESTS) if l.strip() and not l.startswith('#'))
    got = stock_digests(assets)
    expect(not os.path.exists(os.path.join(assets, 'theme1')), 'stock theme1 is not in the rootfs (tools/mod_space.py; it is safe only with the config_init clamp, tools/themeoff.py)')
    got['demo-builders'] = builder_digest(built_demo_bytes())
    expect(got == want, f'every stock ui / style / image / string / font file and the stock pages\' navbar builders in demo are byte-identical to main\'s build: {[k for k in got if got[k] != want.get(k)]} differ ({ {k: got[k] for k in got if got[k] != want.get(k)} }: the new digests, for test/navbars-stock.sha256 when the change is intended)')

    # our pages
    stock_ui = os.path.join(raw, 'ui')
    pods = {os.path.basename(f)[:-4]: awtk_ui.parse(open(f, 'rb').read()) for f in glob.glob(os.path.join(stock_ui, 'm1plus_*.bin'))}
    expect(set(pods) == {p.key for p in pod_ui.emitted(pod_pages.PAGES)} == {'m1plus_lvgl', 'm1plus_lvgl_fs'}, f'our only ui files are the two windows LVGL draws in ({sorted(pods)})')
    vol = awtk_ui.parse(open(os.path.join(stock_ui, 'dialog', 'volume_dialog.bin'), 'rb').read())
    expect(all(vol.get(f'style:{st}:border_color') == '#00000000' for st in ('normal', 'disable', 'focused')) and (vol.x, vol.y, vol.w, vol.h) == (0, 0, 320, 42),
           'volume_dialog: the 42 px strip\'s border is transparent (it was black at y 41, through the full-page screen\'s Back disc)')
    # images
    for n, pos in mod_icons.NAV_VIEW_POS.items():
        for suffix, pressed in (('', False), ('_down', True)):
            expect(same_pixels(os.path.join(xx, n + suffix + '.png'), mod_icons.capsule_piece(pos, mod_icons.NAV_VIEW[n], pressed)),
                   f'{n}{suffix}.png is the {pos} glass piece with its glyph, pixel for pixel')
    png = asset_image('nb_fade')
    col = [png.getpixel((0, y)) for y in range(png.height)]
    expect(png.size == (320, mod_icons.NB_FADE[2]) and all(c[:3] == (0, 0, 0) for c in col) and [c[3] for c in col] == [mod_icons.nb_fade_alpha(y) for y in range(png.height)]
           and all(a[3] >= b[3] for a, b in zip(col, col[1:])) and col[0][3] >= 225 and col[-1][3] <= 2 and col[12][3] <= 8,
           f'nb_fade.png: black, alpha {col[0][3]} at the bar down to {col[-1][3]}, eased so a first row at rest stays clear (alpha {col[12][3]} at row 12)')
