"""Settings (patch/m1plus.c, tools/pod_pages.py cards pages, tools/pod_settings.py): the layout model, the deep links into the stock pages, the values read from
the stock state, and the page's refresh. The Library, Now Playing, Home Screen, Developer and Keyboards pages' own behaviour is in test/pod/menu.py, tape.py,
recent.py, home.py and keyboard.py."""
from harness import *   # noqa: F401,F403  (test/patch.py initialises the harness before loading a module)
import mod_icons, pod_settings as ST


def layout_tests(ctx):
    """Every cards page against the shared layout model."""
    expect, P = ctx.expect, pod_pages
    pages = [p for p in P.PAGES if p.kind in ('cards', 'peq')]
    expect([p.key for p in pages] == ['m1plus_settings', 'm1plus_library', 'm1plus_homeset', 'm1plus_developer', 'm1plus_npset', 'm1plus_keyboards', 'm1plus_tapetheme', 'm1plus_about', 'm1plus_vinylrec', 'm1plus_vinyltheme', 'm1plus_cache', 'm1plus_files', 'm1plus_background', 'm1plus_accent', 'm1plus_appearance', 'm1plus_podcastregion', 'm1plus_peq', 'm1plus_battery', 'm1plus_chargelimit', 'm1plus_batthist', 'm1plus_idleview', 'm1plus_lockscreen', 'm1plus_lockstyle', 'm1plus_nextalbum', 'm1plus_display', 'm1plus_lighttime', 'm1plus_ledlight', 'm1plus_keyspower', 'm1plus_keylock', 'm1plus_shutdown', 'm1plus_listenbrainz', 'm1plus_lastfm', 'm1plus_scrobbling', 'm1plus_playset', 'm1plus_psmode', 'm1plus_psmem', 'm1plus_psgain', 'm1plus_psrg', 'm1plus_psfilter', 'm1plus_psdsd', 'm1plus_psusb', 'm1plus_psmaxvol', 'm1plus_psbootvol', 'm1plus_psbal', 'm1plus_lyrsize', 'm1plus_podcastsettings', 'm1plus_podcastdirectory', 'm1plus_rgbtheme', 'm1plus_artistsplit', 'm1plus_psxfeed', 'm1plus_language', 'm1plus_datetime', 'm1plus_timezone', 'm1plus_dtdate', 'm1plus_dttime', 'm1plus_dtyear', 'm1plus_dtmonth', 'm1plus_dtday', 'm1plus_dthour', 'm1plus_dtminute', 'm1plus_sleeptimer', 'm1plus_storage', 'm1plus_general', 'm1plus_netservice', 'm1plus_wifitransfer', 'm1plus_btcodec', 'm1plus_psvolume', 'm1plus_psoutput', 'm1plus_volume', 'm1plus_libupdate', 'm1plus_genresplit', 'm1plus_cardrun', 'm1plus_psxfade', 'm1plus_plcover', 'm1plus_cfstart', 'm1plus_tapwake', 'm1plus_dispmode', 'm1plus_npcentre', 'm1plus_listens', 'm1plus_lsrank'],
           'the one place that lists every cards page, in order: Settings, Library, Home Screen, Developer, Now Playing, Keyboards, the three pickers, About, Cache, Settings Files, the Background picker, the Accent picker, Appearance and the Podcast Region picker, Equalizer, Battery, the Charge Limit picker, the Idle Display picker, the Lock Screen page, the Player Style picker, the Continue Playing picker, the Display page and its Screen Timeout and LED Light pickers, the Buttons & Power page and its Button Lock and Auto-Shutdown pickers, the ListenBrainz, Last.fm and Scrobbling pages, and the Playback Settings page, its seven pickers and the three loudness pages, then the Lyrics Text Size picker, then the Podcasts page and the Podcast Directory picker, then the Theme picker and the Crossfeed picker, then the Language picker, then the Date & Time pages and their pickers, then the Sleep Timer page, the Storage page and the General page, then the Network Services and Wi-Fi Transfer pages, then the Audio Codec picker, the two Playback Settings sub-pages, the Volume page, the Update Library page, Split Genres, the Card Script page last')
    expect(mod_icons.CARD_PIECE == {'ROW_W': ST.ROW_W, 'ROW_H': ST.ROW_H, 'CARD_X': ST.CM, 'CARD_W': ST.CARD_W, 'CARD_R': ST.CARD_R, 'FILL': (0x1C, 0x1C, 0x1E), 'LIT': (0x2C, 0x2C, 0x2E)}
           and ST.CARD_RGB == '#1C1C1E' and ST.PRESSED_RGB == '#2C2C2E', 'the pieces\' geometry in tools/mod_icons.py is the layout model\'s')
    expect(mod_icons.CARD_TALL == ST.LIB_ROW_H == 60 and ST.piece_images('top', tall=True) == ('pod_cdl_top', 'pod_cdl_top_down') and ST.piece_images('mid') == ('pod_cd_mid', 'pod_cd_mid_down')
           and mod_icons.CARD_TALL_IMAGES == [f'pod_cdl_{p}{d}' for p in mod_icons.CARD_PIECES for d in ('', '_down')] and ST.row_h(P.PEQLIB_ROW) == 60 and ST.row_h(P.PEQ_PRESET) == ST.ROW_H and ST.item_h(P.PEQLIB_ROW) == 60,
           'the Presets page\'s rows are 60 px with the tall pod_cdl_* pieces; every other row 52')
    for page in pages:
        prows = [x for x in page.layout if isinstance(x, P.Row)]
        placed, end = ST.layout(page.layout)
        kinds = ST.pieces(page.layout)
        expect(len(kinds) == len(prows) and placed and end > 0, f'{page.key}: layout model places every row')
        # a card's pieces: a run of rows is top, mid.., bot; a lone row is single
        expect(all(k in ('single', 'top', 'mid', 'bot') for k in kinds) and all((kinds[i] in ('top', 'mid')) == (kinds[i + 1] in ('mid', 'bot')) for i in range(len(kinds) - 1)),
               f'{page.key}: the pieces make whole cards ({kinds})')
    # the Home Screen page with Daily Mix off: Regenerate Daily Mix is a card of its own
    page = P.HOMESET_PAGE
    regen_i = next(i for i, r in enumerate(page.rows) if r.action == P.ACT_REGEN)
    regen_note = f'pod_note{sum(isinstance(it, P.Note) for it in page.layout) - 1}'
    expect(regen_i == len(page.rows) - 1 and isinstance(page.layout[-1], P.Note) and page.layout[-1].text == 'A new mix the next time Home opens' and page.layout[-2].label == 'Regenerate Daily Mix'
           and page.layout[-3].text == 'Items the menu does not show' and regen_note == 'pod_note3', 'Regenerate Daily Mix and its note end the Home Screen page, after Extras and its note (pod_note3, the name the payload hides)')
    expect(ST.pieces(page.layout)[regen_i] == 'single', 'Regenerate Daily Mix is a card of its own: a single piece, correct whatever its neighbours do')


def info_str(m, arg):
    buf = m.alloc(64)
    m.call(PSYMS['pod_info_str'], a0=pod_pages.ACT_INFO, a1=arg, a2=buf, a3=64, count=3000000)
    return m.read_cstr(buf)


def value_str(m, action, arg):
    buf = m.alloc(64)
    r = m.call(PSYMS['pod_value_str'], a0=action, a1=arg, a2=buf, a3=64, count=3000000)
    return r, m.read_cstr(buf)


def about_tests(ctx):
    """Settings > General > About: our own page, the stock About page's values read the stock way via pod_info_str; the stock page is no longer linked."""
    expect, P = ctx.expect, pod_pages
    A = P.ABOUT_PAGE
    S = P.GENERAL_PAGE
    ab_i = next(i for i, r in enumerate(S.rows) if r.label == 'About')
    expect((S.rows[ab_i].action, S.rows[ab_i].arg) == (P.ACT_PAGE, P.ABOUT_PAGE_INDEX) and A.title == 'About' and A.key == 'm1plus_about' and all(P.row_kind(r) == 'info' for r in A.rows) and [r.label for r in A.rows][:2] == ['M1+ Music', 'Firmware'] and 'Software Update' not in [r.label for r in A.rows]
           and not any(n == 'systemset/about_page' for n, *_ in P.STOCK_PAGES), 'Settings > General > About opens our own page of information rows; the stock About page is not linked')
    sections = [x.text if isinstance(x, P.Hdr) else x.label if isinstance(x, P.Row) else None for x in A.layout]
    expect(sections == ['M1+ Music', 'Firmware', 'Device', 'Model', 'Serial Number', 'Wi-Fi MAC', 'IP Address', 'Storage', 'Capacity', 'Available'], f'the sections: build and firmware, Device, Storage ({sections})')
    args = {r.label: r.arg for r in A.rows}

    def about_machine(sn=b'', mac=b'', card=False, disk=(0.0, 0.0), net=0, ip=b''):
        m = Machine()
        m.u.mem_write(pod.DATA['PRODUCT_SN'][0], sn.ljust(16, b'\0')); m.u.mem_write(pod.DATA['WIFI_MAC'][0], mac.ljust(32, b'\0'))
        m.disk, m.net, m.ip = disk, net, ip
        if card: m.present.add('/tmp/mmc_add')
        return m

    m = about_machine(b'SN12345678', b'98:b3:ec:00:11:22', True, (119.25, 100.5), 1, b'192.168.1.20')
    got = {}
    calls = []
    for k in ('M1+ Music', 'Firmware', 'Model', 'Serial Number', 'Wi-Fi MAC', 'IP Address', 'Capacity', 'Available'):
        got[k] = info_str(m, args[k]); calls += m.calls
    import build
    expect(got == {'M1+ Music': build.about(build.TAG), 'Firmware': build.STOCK_VERSION, 'Model': 'Shanling M1 Plus', 'Serial Number': 'SN12345678', 'Wi-Fi MAC': '98:b3:ec:00:11:22',
                   'IP Address': '192.168.1.20', 'Capacity': '119.25 GB', 'Available': '100.50 GB'}, f'every value is the stock source\'s ({got})')
    expect(('getDiskMemoryInfo', '/mnt/mmc') in calls and ('networkGetIPAddr', 0) in calls, 'the card numbers come from getDiskMemoryInfo(/mnt/mmc), the IP from networkGetIPAddr(0, buf)')
    m = about_machine()
    got0 = {}
    calls0 = []
    for k in ('Serial Number', 'Wi-Fi MAC', 'IP Address', 'Capacity', 'Available'):
        got0[k] = info_str(m, args[k]); calls0 += m.calls
    expect(not any(c[0] == 'getDiskMemoryInfo' for c in calls0) and got0['Capacity'] == '0.00 GB' and got0['Available'] == '0.00 GB' and ('networkGetIPAddr', 0) not in calls0
           and [got0[k] for k in ('Serial Number', 'Wi-Fi MAC', 'IP Address')] == ['-', '-', '-'], 'no card (no /tmp/mmc_add) reads 0.00 GB without a statfs, as stock; no connection reads no IP; empty values read -')
    expect(not any(c[0] in ('navigator_to', 'window_open', 'write_int_config', 'open', 'write') for c in calls0), 'pod_info_str only reads')


def state_machine(language=None, **state):
    """A machine seeded with demo's flag bytes / words for Settings backend checks."""
    state = {'WIFI_FLAG': 0, 'BT_FLAG': 0, 'EQ_FLAG': 0, **state}   # (demo's data starts with Wi-Fi on)
    m = Machine()
    if state.pop('shuffle', False): m.fs['/mnt/data/m1plus/playback-shuffle'] = b'1\n'
    for key, v in [(k, v) for k, v in state.items() if k != 'mode']:
        addr = pod.DATA[key][0]
        if key == 'EQ_MODE': m.setword(addr, v)
        else: m.u.mem_write(addr, bytes([v]))
    if 'mode' in state: m.mode = state['mode']
    if language: m.set_language(language)
    return m


def stock_tests(ctx):
    expect, P = ctx.expect, pod_pages
    S = P.SETTINGS_PAGE
    rows = {r.label: i for i, r in enumerate(S.rows)}
    # the menu row opens Settings in LVGL
    m = Machine()
    m.call(PSYMS['pod_row_exec'], a0=0, a1=next(i for i, r in enumerate(P.MENU.rows) if r.action == P.ACT_PAGE and r.arg == P.SETTINGS_PAGE_INDEX), count=3000000)
    expect(('window_open', 'm1plus_lvgl') in m.calls, 'the menu Settings row opens Settings in LVGL')
    # the deep links: Wi-Fi and Bluetooth try LVGL and fall back to one plain navigator_to when LVGL cannot open
    want = {'Wi-Fi': 'systemset/wifi_page', 'Bluetooth': 'systemset/bluetooth_page'}
    expect({P.STOCK_PAGES[S.rows[rows[k]].arg][0] for k in want} == set(want.values()),
           'the stock pages the rows open are the ones stock\'s Settings list and Wi-Fi hub open')
    for label, name in want.items():
        m = Machine()
        m.call(PSYMS['pod_row_exec'], a0=P.SETTINGS_PAGE_INDEX, a1=rows[label], count=3000000)
        expect(('window_open', 'm1plus_lvgl') in m.calls and [c for c in m.calls if c[0] == 'navigator_to'] == [('navigator_to', name)] and 'navigator_to_with_context' not in m.names(),
               f'{label}: LVGL is tried first and (when unavailable) hands over to one plain navigator_to("{name}"), no context')
    expect(len(P.STOCK_PAGES) == 4 and all(r.action == P.ACT_STOCK for r in S.rows if r.label in want) and [r.label for r in S.rows if r.action == P.ACT_STOCK] == list(want),
           'four stock pages; Settings opens two of them by ACT_STOCK rows, the direct rows two (below)')
    expect(not [r for r in P.DEVELOPER_PAGE.rows if r.action in (P.ACT_STOCK, P.ACT_HOME)], 'no Developer row is a stock page or opens stock\'s list (All System Settings is on the Settings root)')
    # The direct rows: USB Mode (Output) and SyncLink (Network Services)
    G = P.GENERAL_PAGE
    gi = {r.label: i for i, r in enumerate(G.rows)}
    homes = {'USB Mode': (P.PSOUTPUT_PAGE, P.PSOUTPUT_PAGE_INDEX), 'SyncLink': (P.NETSERVICE_PAGE, P.NETSERVICE_PAGE_INDEX)}
    for label, at in (('USB Mode', 0x74e400), ('SyncLink', 0x74d268)):
        H, h_idx = homes[label]
        hi = [r.label for r in H.rows].index(label)
        m = Machine()
        m.call(PSYMS['pod_row_exec'], a0=h_idx, a1=hi, count=3000000)
        name = P.STOCK_PAGES[H.rows[hi].arg][0]
        expect(label not in gi and H.rows[hi].action == P.ACT_STOCK and name == m.read_cstr(at) and [c for c in m.calls if c[0] == 'navigator_to'] == [('navigator_to', name)] and 'navigator_to_with_context' not in m.names(),
               f'{H.title} > {label}: one plain navigator_to("{name}"), the string stock\'s own caller loads, no context; no row on General')
    m = Machine()
    m.call(PSYMS['pod_row_exec'], a0=P.SETTINGS_PAGE_INDEX, a1=rows['EQ'], count=3000000)
    expect(('window_open', 'm1plus_lvgl') in m.calls and 'navigator_to' not in m.names(), 'EQ opens our LVGL Equalizer page (ACT_PEQ), not stock\'s')
    # pod_value_str: reads stock state, writes nothing
    m = state_machine()
    got0 = [value_str(m, S.rows[rows[k]].action, S.rows[rows[k]].arg) for k in ('Wi-Fi', 'Bluetooth', 'EQ')]
    expect(got0 == [(1, 'Off'), (1, 'Off'), (1, 'Off')], f'nothing on: Off, Off, EQ Off ({got0})')
    expect(not any(c[0] in ('write_int_config', 'mclSetPlayMode', 'write') or (c[0] == 'open' and c[2] != 0) for c in m.calls), 'pod_value_str reads state and writes nothing')
    m = state_machine(WIFI_FLAG=1, BT_FLAG=1, mode=3, EQ_FLAG=1, EQ_MODE=4)
    got1 = [value_str(m, S.rows[rows[k]].action, S.rows[rows[k]].arg) for k in ('Wi-Fi', 'Bluetooth', 'EQ')]
    expect(got1 == [(1, 'On'), (1, 'On'), (1, 'Flat')], f'Wi-Fi and Bluetooth on, 10-Band EQ on (Flat) ({got1})')
    # shared switch & pick helpers
    m = Machine()
    expect(m.call(PSYMS['pod_switch_get'], a0=P.ACT_LANDSCAPE) == 0 and m.call(PSYMS['pod_switch_toggle'], a0=P.ACT_LANDSCAPE, count=3000000) == 1
           and m.call(PSYMS['pod_switch_get'], a0=P.ACT_LANDSCAPE) == 1 and m.call(PSYMS['pod_switch_get'], a0=9999) == 0xffffffff,
           'pod_switch_get / pod_switch_toggle work for switches and return -1 for unknown actions')
    expect(m.call(PSYMS['pod_pick_is'], a0=P.ACT_LOCKSET) == 1 and m.call(PSYMS['pod_pick_is'], a0=P.ACT_PAGE) == 0
           and m.call(PSYMS['pod_pick_checked'], a0=P.ACT_LOCKSET, a1=0) == 1 and m.call(PSYMS['pod_pick_choose'], a0=P.ACT_LOCKSET, a1=1, count=3000000) == 1
           and m.call(PSYMS['pod_pick_checked'], a0=P.ACT_LOCKSET, a1=1) == 1,
           'pod_pick_is / pod_pick_checked / pod_pick_choose drive picker choices')


def general_tests(ctx):
    """Settings > General: one link row on Settings, two cards: About, Software Update, Storage; Date & Time, Keyboards, Language."""
    expect, P = ctx.expect, pod_pages
    S, G = P.SETTINGS_PAGE, P.GENERAL_PAGE
    lay = [x.label if isinstance(x, P.Row) else x for x in S.layout]
    gi = lay.index('General')
    expect(lay[gi - 1] is P.GAP and lay[gi + 1:gi + 5] == ['Display', 'Appearance', 'Buttons & Power', 'Battery'] and lay[gi + 5] is P.GAP and lay[-2:] == ['All System Settings', 'Developer'] and lay[-3] is P.GAP and not any(isinstance(x, P.Hdr) and x.text == 'System' for x in S.layout),
           'Settings: a card of General, Display, Appearance, Buttons & Power, Battery (no System header), then a card of All System Settings and Developer')
    r = S.rows[[x.label for x in S.rows].index('General')]
    expect((r.action, r.arg, P.row_kind(r)) == (P.ACT_PAGE, P.GENERAL_PAGE_INDEX, 'link') and P.PAGES[P.GENERAL_PAGE_INDEX] is G and P.PAGE_ORDER.index('m1plus_general') == len(P.PAGE_ORDER) - 25
           and (G.key, G.title) == ('m1plus_general', 'General'), 'the General row is a link to m1plus_general, its place in the page order')
    expect([(x.label, x.action, x.arg) for x in G.rows] == [('About', P.ACT_PAGE, P.ABOUT_PAGE_INDEX), ('Software Update', P.ACT_UPDATE, 0), ('Storage', P.ACT_STORAGE, P.STORAGE_PAGE_INDEX), ('Date & Time', P.ACT_PAGE, P.DATETIME_PAGE_INDEX),
                                                              ('Keyboards', P.ACT_PAGE, P.KEYBOARDS_PAGE_INDEX), ('Language', P.ACT_LANG, P.LANGUAGE_PAGE_INDEX)]
           and [P.row_kind(x) for x in G.rows] == ['link', 'link', 'value', 'link', 'link', 'value'] and G.layout[3] is P.GAP and len(G.layout) == 7
           and not any(x.label in ('USB Mode', 'SyncLink', 'Firmware Update', 'Regulatory', 'Format Storage', 'Reset', 'All System Settings') for x in G.rows),
           'the General page: About, Software Update, Storage (its value is the free space), a gap, Date & Time, Keyboards, Language (a value row); no stock-page rows, no All System Settings (it is on the Settings root)')
    m = Machine()
    m.call(PSYMS['pod_row_exec'], a0=P.SETTINGS_PAGE_INDEX, a1=[x.label for x in S.rows].index('General'), count=3000000)
    expect(('window_open', 'm1plus_lvgl') in m.calls, 'the Settings General row opens General in LVGL')
    ok, lang = value_str(Machine(), P.ACT_LANG, P.LANGUAGE_PAGE_INDEX)
    expect(ok == 1 and bool(lang), f'the Language value is filled by pod_value_str ({lang!r})')


SECTIONS = [layout_tests, stock_tests, about_tests, general_tests]
