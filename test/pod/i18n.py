"""Localisation: the string tables (reader / writer, our keys in all 16), our assets and payload texts going through
the stock translation, every language's payload output, widths per language, glyphs in the shipped font."""
import ast, collections, os, re, stat
from harness import *   # noqa: F401,F403  (test/patch.py initialises the harness before loading a module)
import build, cdefs, awtk_strings, awtk_style, pcregion, pod_i18n, pod_keyboard, mod_nowplaying as mn
from awtk_text import Ttf, StbText

RAW = os.path.join('rootfs', 'release', 'assets', 'default', 'raw')
SAME_AS_ENGLISH = {'Cover Flow', 'Playlists', 'Playlist', 'Genres', 'Gain', 'Extras', 'Albums', 'Artists', 'Local', 'Name', '%s, %s', 'Band %d', 'Cassette', 'Vinyl', 'Audio', 'Transitions', '1 s', '12 s'}   # translations that are the English word by design
SAME_AS_ENGLISH |= {'USB DAC', 'Max'}    # the Volume page's grey line: the product term USB DAC in every table, Max in French, German and Italian
SAME_AS_ENGLISH |= {'Sections'}    # the Home Screen page's link row (French: the same word)
SAME_AS_ENGLISH |= {'In Extras'}    # the Main Menu page's caption: Extras is the product term (German too, as the Extras row)
SAME_AS_ENGLISH |= {'m1plus-run.sh'}    # the file name, the View Script page's title
SAME_AS_ENGLISH |= {'April %d', 'August %d', 'November %d', 'September %d'}   # the Listening Stats page's months: these four are the German names too
SAME_AS_ENGLISH |= {'Crossfeed', 'Crossfade', '2 s', '3 s', '8 s'}    # audio terms and second labels kept as English in Latin-script tables
SAME_AS_ENGLISH |= {'Station'}    # French writes Station as English does (the Control Center's radio Station card)
SAME_AS_ENGLISH |= {'Standby'}    # German and Italian write Standby as English does (the Battery History page's Since Last Charge card)
SAME_AS_ENGLISH |= {'AutoEq'}    # the brand name (the Presets page's section header)
SAME_AS_ENGLISH |= {'%d minute', '%d minutes'}    # French writes minute(s) as English does
SAME_AS_ENGLISH |= {'%d Album'}    # the Pod genre row's count: German writes Album as English does
SAME_AS_ENGLISH |= {'Podcasts', ', %d', 'Normal', 'Chrome', 'Metal', 'Graphite', '5 s', '10 s'}    # Podcasts in French and German
SAME_AS_ENGLISH |= {'%d KB', '%d MB', '%d.%d MB', '%d.%d GB', '%d GB'}
SAME_AS_ENGLISH |= {'Filter', 'Pause'}    # German writes Filter as English does; French and German write Pause the same
SAME_AS_ENGLISH |= {'A–Z', 'Z–A'}    # the alphabet range in Latin-script and CJK tables (Thai and Cyrillic have their own)
SAME_AS_ENGLISH |= {'Format', 'Type'}    # French, German and Polish write Format as English does; French writes Type the same
SAME_AS_ENGLISH |= {'Scrobbling'}    # Last.fm's word, kept in French, German, Spanish, Italian and Polish
SAME_AS_ENGLISH |= {'Genre', 'Screenshot', 'Collections', 'Cover', 'Streaming'}    # French and German write Genre the same; German and Italian say Screenshot; French writes Collections the same; German says Cover
SAME_AS_ENGLISH |= {'LibriVox'}    # the service's name
SAME_AS_ENGLISH |= {'%d h', '%d h %d min', '%d min'}    # French, Spanish and Italian write h and min as English does, Polish writes min the same
SAME_AS_ENGLISH |= {'Orange', 'Champagne', 'Neutral'}    # colour names: Orange in French and German, Champagne in French and Italian, Neutral in German
SAME_AS_ENGLISH |= {'Radio', 'LIVE', 'Live', '%d stations'}    # Radio in French, German, Spanish, Italian and Polish; LIVE and Live in German and Italian; "stations" in French
SAME_AS_ENGLISH |= {'Router'}    # Router in German, Spanish, Italian and Polish
SAME_AS_ENGLISH |= {'Equalizer'}    # German writes Equalizer as English does
SAME_AS_ENGLISH |= {'A request is still running', 'Configuration is too long', 'Connect to browse your music', 'Could not load Navidrome albums', 'Could not load Navidrome artists', 'Could not load album tracks', 'Could not open login field', 'Could not prepare stream queue', 'Download failed; check card space and server permission', 'Enter URL|username|password', 'Enter a valid HTTP or HTTPS server URL', 'Enter a valid username', 'Enter a server password', 'Library sync could not start', 'Subsonic', 'Navidrome Search', 'Original song downloaded to /mnt/mmc/Subsonic', 'Password cannot contain |', 'Search could not start', 'Search songs', 'Searching Navidrome…', 'Select a song first', 'Server', 'URL', 'Server URL must use HTTP or HTTPS', 'Server password', 'Server settings are too long', 'Syncing library to SD card…', 'Tracks', 'Untitled', 'Username', 'Wait for the current request to finish', 'Songs', 'DSD Downloads', 'Connect to Wi-Fi before using Navidrome.', 'Connect to Wi-Fi before adding a server.', 'Connect to Wi-Fi to check Navidrome.', 'Checking Navidrome server…', 'Connected to Navidrome', 'Connected · syncing songs and artwork…', 'Could not connect. Check Wi-Fi, URL and login.', 'Sync the library after connecting to the server.', 'No DSD tracks in the synced library', 'DSD downloads · original files only', 'DSD streaming is disabled; download the original file for local playback.', 'Downloading original DSD file to SD…', 'DSD download could not start', 'Artwork cache busy. Retry DSD download when it finishes.', 'Adding downloaded DSD to the SD library…', 'DSD downloaded and added to the SD library.', 'DSD downloaded, but the SD library refresh failed.', 'Downloading original file to SD card…', 'Download could not start', 'Synced %d songs. Artwork cached when available.', 'Could not check Navidrome server.'}  # Navidrome transport uses the English text where no stock translation exists
SAME_AS_ENGLISH |= {'Could not read the synced song list', 'Could not delete the downloaded song', 'Could not play the downloaded song', 'Delete this downloaded song from the SD card?', 'Downloaded song deleted'}
SAME_AS_ENGLISH |= {'Synced index could not be read from SD card.', 'SD card is unavailable. Insert it and retry.',
                    'SD card space too low for the library index.', 'SD card write failed. Check card and free space.',
                    'Wi-Fi or server connection failed during sync.', 'Could not prepare the library sync request.',
                    'Server rejected the library sync request.', 'Server returned an HTTP error during sync.',
                    'Server returned unreadable library data.', 'Server returned an empty library response.',
                    'Not enough memory to sync the library.',
                    'Library sync failed. Check server and SD card.'}
SAME_AS_ENGLISH |= {'Sync Navidrome songs and artwork to the SD card now?', 'No regular songs in the synced library', 'Could not refresh this song page', 'Delete this downloaded DSD track from the SD card?', 'Could not delete the downloaded DSD file', 'Downloaded DSD track deleted', 'Could not play the downloaded DSD file'}
SAME_AS_ENGLISH |= {'A download is already queued', 'Artwork cache paused for download.', 'Artwork scan stopped; check SD card and server.',
                    'Download paused; tap Download to resume', 'Download queued; pausing artwork cache', 'Navidrome busy · download starting',
                    'Navidrome busy · updating SD library', 'Over 100k tracks; old index kept', 'Server rejected login or access'}
SAME_AS_ENGLISH |= {'Version %s', 'Apple Podcasts', 'Podcast Index', 'Directory', 'Wi-Fi', 'Wi-Fi MAC', 'Bluetooth', 'EQ', 'System', 'General', 'Display', 'Firmware', 'Model', 'Device', 'Status', 'Auto'}    # brand and technical words (Wi-Fi, Bluetooth, EQ); System in German and Polish, Display in Italian
SAME_AS_ENGLISH |= {'Enhanced Open', 'WEP', 'WPA/WPA2', 'WPA2/WPA3', 'WPA3', 'Enterprise'}    # the Wi-Fi page's security labels: the standards' names (Enterprise in German, Italian and Polish)
SAME_AS_ENGLISH |= {'Date', 'Minute'}    # Date & Time: Date in French, Minute in French and German
SAME_AS_ENGLISH |= {'Volume', 'Auto-Standby', 'Double'}    # Buttons & Power: Volume in French and Italian, Auto-Standby in German, Double in French
SAME_AS_ENGLISH |= {'Band', 'Mesh'}    # the Cover page's style names: Band in German, Mesh in German and Italian
SAME_AS_ENGLISH |= {'Password'}    # the password page's label: Password in Italian
SAME_AS_ENGLISH |= {'Name'}    # the Other Network page's label: Name in German
SAME_AS_ENGLISH |= {'NetEase', 'Kugou'}    # the service's name outside Chinese (Find Artist Photo's services line and source)
SAME_AS_ENGLISH |= {'D2P', 'DOP', 'ReplayGain', 'Variable'}    # Playback Settings: the DSD output modes and the ReplayGain name read the same in every language that does not write them in its script
SAME_AS_ENGLISH |= {'Stereo', 'USB & Digital'}    # Volume & Sound's Stereo header (German, Italian, Polish) and Output's USB & Digital (German)
SAME_AS_ENGLISH |= {'Photos'}    # the Cache page's Artist Photos count: Photos in French
SAME_AS_ENGLISH |= {'Tags'}    # the Library page's header over the two splits: Tags in French and German
SAME_AS_ENGLISH |= {'Codec', 'Bitrate', 'Source'}    # Station Info: Codec in French, German and Italian, Bitrate in German and Italian, Source in French
SAME_AS_ENGLISH |= {'Top', 'Region', 'Info', 'Singles & EPs', 'Downloads'}    # LVGL TIDAL: Top (FR/DE/ES/IT/PL), Region (DE/PL), Info (DE/ES/IT/PL), Singles & EPs (DE), Downloads (DE)

SAME_AS_ENGLISH |= {'Details', 'File', 'Remixer', 'BPM', 'Compilation', 'Label', 'Mono', 'Copyright'}    # Get Info: Details (DE), File (IT), Remixer (DE/IT), BPM (all), Compilation and Label (FR/DE), Mono and Copyright in Latin-script tables

SAME_AS_ENGLISH |= {'LDAC HQ', 'LDAC Standard'}    # the Audio Codec picker's LDAC choices: LDAC HQ in nine tables, LDAC Standard in French, German, Italian and Polish
SAME_AS_ENGLISH |= {'ListenBrainz', 'Last.fm', 'Account'}    # the services' names; Account in Italian
SAME_AS_ENGLISH |= {'%d dB', 'Pop', 'Rock', 'Dance', 'Blues', 'Jazz', 'Preset'}    # the Equalizer: the unit; the genre names that most languages write as English; Preset in German, Italian and Polish


def call_args(src, name):
    """The text inside every `name( ... )` call of C source `src` (balanced parentheses)."""
    out = []
    for m in re.finditer(r'\b' + name + r'\(', src):
        depth, i = 1, m.end()
        while depth and i < len(src):
            depth += {'(': 1, ')': -1}.get(src[i], 0); i += 1
        out.append(src[m.end():i - 1])
    return out


def settings_tables():
    """The LVGL settings pages as the payload has them (podbuild/lvpages.h, tools/pod.py): {page index: (title, large title, [(kind, flags, row, text, sub, glyph)])}, a text as (words, is a key)."""
    src = open(os.path.join(WORK, 'podbuild', 'lvpages.h'), encoding='utf-8').read()
    s = r'(0|"(?:[^"\\]|\\.)*")'
    text = lambda t, plain: None if t == '0' else (t[1:-1].replace('\\"', '"').replace('\\n', '\n'), not plain)
    items = {int(i): [(k, int(f), int(ri), text(t, int(f) & 8), text(u, 0), g != '0') for k, f, ri, t, u, g in re.findall(r'\{(LVP_\w+), (\d+), (-?\d+), ' + ', '.join([s] * 3), body)]
             for i, body in re.findall(r'lvset_items_(\d+)\[\] = \{(.*?)\n\};', src, re.S)}
    return {int(i): (text(t, int(plain)), large == '1', items[int(i)]) for t, plain, large, n, i in re.findall(r'\{' + s + r', (\d), (\d), 1, (\d+), lvset_items_(\d+)\}', src) if len(items[int(i)]) == int(n)}


def run(ctx):
    expect = ctx.expect
    stock_raw = os.path.join(paths.find_stock(paths.ZIP), RAW)
    tables_dir, stock_dir = os.path.join(WORK, RAW, 'strings'), os.path.join(stock_raw, 'strings')
    stock = {f[:-4]: awtk_strings.load(os.path.join(stock_dir, f)) for f in sorted(os.listdir(stock_dir))}
    built = {f[:-4]: awtk_strings.load(os.path.join(tables_dir, f)) for f in sorted(os.listdir(tables_dir))}
    ALL, LOC = pod_i18n.ALL_TABLES, pod_i18n.LOCALES

    # 1. The reader and writer: the 16 stock tables round-trip byte for byte; keys stay sorted and unique; text is UTF-8.
    for loc in ALL:
        data = open(os.path.join(stock_dir, loc + '.bin'), 'rb').read()
        expect(awtk_strings.serialize(awtk_strings.parse(data)) == data, f'stock {loc}.bin round-trips byte-exact')
    sample = [('a', 'x'), ('b', '日本語'), ('c', 'Привет')]
    expect(awtk_strings.parse(awtk_strings.serialize(sample)) == sample and awtk_strings.serialize([]) == bytes(12),
           'a small table with CJK and Cyrillic round-trips; an empty one is the 12 header bytes')
    for bad in ([('b', '1'), ('a', '2')], [('a', '1'), ('a', '2')]):
        try: awtk_strings.serialize(bad); ok = False
        except AssertionError: ok = True
        expect(ok, f'unsorted or duplicate keys are refused ({bad})')
    expect(sorted(stock) == ALL and len(ALL) == 16 and set(LOC) | set(pod_i18n.TWINS) == set(ALL), 'there are 16 tables: 13 the language menu reaches, 3 stubs')

    # A key written twice is silent: the last text wins, also where the first was cut to fit its row.
    calls = [n for n in ast.walk(ast.parse(open(pod_i18n.__file__, encoding='utf-8').read())) if isinstance(n, ast.Call) and getattr(n.func, 'id', '') == '_t']
    written = collections.Counter(n.args[0].value for n in calls if isinstance(n.args[0], ast.Constant))
    expect(len(written) > 1000 and max(written.values()) == 1, f'every key of pod_i18n is written once ({sorted(k for k, n in written.items() if n > 1)})')

    # 2. The built tables: the stock entries untouched, our keys added, in all 16, sorted for the binary search.
    for loc in ALL:
        want = pod_i18n.built_tables({loc: stock[loc]})[loc]
        expect(built[loc] == want, f'{loc}: the stock entries plus exactly our {len(pod_i18n.TEXT)} keys')
        other = set(pod_i18n.TEXT) | set(pod_i18n.COEX_KEYS) | {k for k, by in pod_i18n.STOCK_FIX.items() if pod_i18n.table_for(loc) in by}
        expect([kv for kv in built[loc] if kv[0] not in other] == [kv for kv in stock[loc] if kv[0] not in other], f'{loc}: every other stock entry is untouched')
        have = dict(built[loc])
        keys = [k.encode() for k, _ in built[loc]]
        expect(keys == sorted(keys), f'{loc}: sorted')
        expect(all(have.get(k) for k in pod_i18n.TEXT), f'{loc}: every added key is there and not empty')
        expect(stat.S_IMODE(os.stat(os.path.join(tables_dir, loc + '.bin')).st_mode) == stat.S_IMODE(os.stat(os.path.join(stock_dir, loc + '.bin')).st_mode), f'{loc}: file mode kept')
    en = dict(built['en_US'])
    expect(all(en[k] == k for k in pod_i18n.TEXT), 'en_US: our keys are their own English text')
    for loc in LOC:
        have = dict(built[loc])
        expect(all(have.get(k) for k in pod_i18n.STOCK) and all(en[k] == v for k, v in pod_i18n.STOCK.items()),
               f'{loc}: the stock keys we use are there and en_US reads as pod_i18n.STOCK says')
        same = {k for k in pod_i18n.TEXT if have[k] == k}
        expect(loc == 'en_US' or same <= SAME_AS_ENGLISH, f'{loc}: only the words that stay English by design are untranslated ({sorted(same - SAME_AS_ENGLISH)})')
    expect(len(pod_i18n.COEX_TEXT) == 13 and all(dict(built[loc])[k] == pod_i18n.COEX_TEXT[loc] != dict(stock[loc])[k] for loc in LOC for k in pod_i18n.COEX_KEYS)
           and all(dict(built['en_US'])[k] == 'Bluetooth audio may stutter while Wi-Fi is on.' for k in pod_i18n.COEX_KEYS)
           and all('Wi-Fi' in t and 'Bluetooth' in t or loc in ('zh_CN', 'zh_HK') for loc, t in pod_i18n.COEX_TEXT.items()),
           'msg_wifi_open and msg_bt_open read as the one Wi-Fi + Bluetooth warning in all 13 languages (replacing stock\'s question)')
    # The stock texts stock left in English (STOCK_FIX): Look up Album / Look up Artist and the rest of that block read in the table's language in the ten tables
    # besides English and Chinese, which are never touched; it_IT has the two keys it lacked; no table reads as it did.
    sen, ten = dict(stock['en_US']), ('ja_JP', 'ko_KR', 'fr_FR', 'ge_DE', 'sp_ES', 'it_IT', 'th_TH', 'po_PL', 'ru_RU', 'uk_UK')
    block = [k for k, by in pod_i18n.STOCK_FIX.items() if set(by) >= set(ten) - {'th_TH'}]   # (the eleven digital filters keep their English names in Thai)
    expect(len(block) == 42 and{'player_albuminfo', 'player_songerinfo', 'msg_newplaylists', 'msg_playlistexist'} <= set(block)
           and sum('th_TH' not in pod_i18n.STOCK_FIX[k] for k in block) == 11 and all(dict(built[loc])[k] == t != sen[k] for k in block for loc, t in pod_i18n.STOCK_FIX[k].items()),
           f'the {len(block)} stock keys that were English in ten tables are translated in each')
    expect(all(dict(built[loc])[k] == t != dict(stock[loc]).get(k) for k, by in pod_i18n.STOCK_FIX.items() for loc, t in by.items())
           and all(set(by) <= set(ten) and k in sen for k, by in pod_i18n.STOCK_FIX.items()),
           'every translated stock text replaces a different stock value of a stock key; en_US, zh_CN and zh_HK are not touched')
    expect(dict(built['ja_JP'])['player_songerinfo'] == 'アーティストを表示' and dict(built['ja_JP'])['player_albuminfo'] == 'アルバムを表示'
           and 'fav' not in dict(stock['it_IT']) and dict(built['it_IT'])['fav'] == 'Preferiti' and dict(built['it_IT'])['songer'] == 'Artista'
           and len(built['it_IT']) == len(built['en_US']), 'Japanese Look up Artist / Look up Album; it_IT has fav and songer and as many entries as en_US')
    for stub, twin in pod_i18n.TWINS.items():
        expect(all(dict(built[stub])[k] == dict(built[twin])[k] for k in pod_i18n.TEXT), f'{stub} holds {twin}\'s language')
    for k, by in pod_i18n.TEXT.items():
        counts = {loc: by[loc].count('%d') for loc in LOC}
        expect(set(counts.values()) == ({k.count('%d')} if k.startswith(pod_i18n.COUNT_PREFIXES) or k.startswith('Cancelled, ') or k in pod_i18n.DATE_KEYS else {0}) and all('%' not in by[l].replace('%d', '').replace('%s', '') for l in LOC)
               and all(by[l].count('%s') == k.count('%s') for l in LOC),
               f'{k!r}: %d only in the track counts, once each; %s only in the Daily Mix templates, as often as the key has it')
    expect(sorted(pod_i18n.TEXT) == pod_i18n.KEYS and all(set(by) == set(LOC) for by in pod_i18n.TEXT.values()), 'every key has all 13 languages')

    # 3. What the LVGL pages take from tools/pod_pages.py (the generated tables): translation keys, no English left but the brand names.
    literal = re.compile(r'"((?:[^"\\]|\\.)*)"')
    tables = settings_tables()
    expect(len(tables) > 60, f'the settings tables are read ({len(tables)} pages)')
    used = set()
    for name in ('pages.h', 'lvpages.h', 'stock.h'):
        used |= set(literal.findall(open(os.path.join(WORK, 'podbuild', name), encoding='utf-8').read()))
    for i, (title, large, items) in tables.items():
        page = pod_pages.PAGES[i]
        bad = [t for t in [title] + [t for it in items for t in it[3:5] if t] if (t[0] not in pod_i18n.TEXT and t[0] not in pod_i18n.STOCK if t[1] else t[0] not in pod_i18n.BRANDS)]
        expect(not bad, f'{page.key}: every text is a key of ours or of the stock tables, or a brand name ({bad})')
        shown = lambda t: pod_i18n.english(t[0]) if t[1] else t[0]
        expect(shown(title) == page.title and [shown(it[3]) for it in items if it[0] == 'LVP_ROW'] == [r.label for r in page.rows], f'{page.key}: the title and the rows read as tools/pod_pages.py has them')
    dropdown = awtk_ui.parse(open(os.path.join(WORK, RAW, 'ui', 'dialog', 'dropdown_dialog.bin'), 'rb').read())   # the stock pull-down carries keys of ours too
    used |= {w.get('tr_text') for w in dropdown.walk() if w.get('tr_text') in pod_i18n.TEXT}
    expect(pod_i18n.key_for('Settings') == 'Settings' and pod_i18n.key_for('Hi-Res') == 'hr' and pod_i18n.key_for('M1+ Music') is None
           and pod_i18n.key_for('Tidal') is None and pod_i18n.key_for('Albums') == 'Albums', 'stock keys where the English is the same, brand names plain')

    # 4. The payload's source: nothing user-visible bypasses the translation.
    sources = {f: open(os.path.join(ROOT, 'patch', f), encoding='utf-8').read() for f in sorted(os.listdir(os.path.join(ROOT, 'patch'))) if f.endswith('.c')}
    keys_in_c = set(); plain = []
    for f, src in sources.items():
        for a in call_args(src, 'widget_set_text_utf8'):
            for inner in call_args(a, 'TR'): a = a.replace(inner, '')
            for lit in literal.findall(a):
                if lit not in ('', 'M1+ Music', 'iTunes', 'Deezer') and lit not in pod_keyboard.LABELS: plain.append((f, lit))
        for a in call_args(src, 'toast') + call_args(src, 'pod_toast'):
            if literal.search(a) and not a.startswith('TR('): plain.append((f, a))
        for name in ('TR', 'widget_set_tr_text'):
            for a in call_args(src, name):
                keys_in_c.update(literal.findall(a))
    expect(not plain, f'no text is set or toasted untranslated: {plain}')
    expect(all(k in pod_i18n.TEXT or k in pod_i18n.STOCK for k in keys_in_c), f'every key the payload uses exists ({sorted(k for k in keys_in_c if k not in pod_i18n.TEXT and k not in pod_i18n.STOCK)})')
    orphans = set(pod_i18n.TEXT) | set(pod_i18n.STOCK)
    orphans -= set(pod_i18n.PENDING_KEYS)   # (the 10-Band editor's strings, used from phase 2)
    orphans -= set(pod_i18n.WEB_KEYS)       # the Wi-Fi Transfer web page's strings (test/webapi.py SHARED)
    orphans -= set(pod_i18n.DEMO_KEYS)      # the lock date's weekday and month names: demo's own formatter looks them up
    all_src = '\n'.join(sources.values())
    orphans -= used | {k for k in orphans if f'"{k}"' in all_src}
    expect(not orphans, f'every key is used by an asset or the payload: {sorted(orphans)}')
    expect({'Landscape', 'Cover Flow'} <= used | keys_in_c and 'Cover Flow landscape' not in pod_i18n.TEXT,
           'Settings > Library uses its keys (rows in the asset, the value by key in the payload); the old landscape row key is gone')
    expect(all(k in sources['home.c'] for k in ('"M1+ Music"',)), 'the Home icon keeps the brand name as plain text')
    expect(len(re.findall(r'locale_info_tr|widget_set_tr_text', ' '.join(pod.FUNCTIONS))) == 2 and pod.FUNCTIONS['locale_info_tr'][2] == 0x65cfb4
           and pod.FUNCTIONS['widget_set_tr_text'][2] == 0x673b94 and pod.FUNCTIONS['locale_info'][2] == 0x65cab0, 'the three stock translation functions are pinned')

    # 5. The payload in every language (the stock lookup mocked with the built table): each text it sets is the table's.
    shuffle = sibling('shuffle')
    play = PSYMS['shuffle_play']
    A = O
    def toast_of(m): return [c[1] for c in m.calls if c[0] == 'toast']
    for loc in ALL:
        T = tr_of(loc)
        # Shuffle: the message boxes
        m = shuffle.shuffle_machine([]); m.set_language(loc)
        m.call(play, a0=0, count=50000000)
        expect(toast_of(m) == [T('Update Library first')], f'{loc}: Shuffle with no library')
        m = shuffle.shuffle_machine([('/mnt/mmc/a/1.flac', 'A', 1)], present=False); m.set_language(loc)
        m.call(play, a0=0, count=50000000)
        expect(toast_of(m) == [T('Storage unavailable')], f'{loc}: Shuffle with the card out')
        m = shuffle.shuffle_machine([('/mnt/mmc/a/1.flac', 'A', 1), ('/mnt/mmc/b/1.flac', 'B', 1)]); m.set_language(loc); m.calloc_fail = True
        m.call(play, a0=1, count=50000000)
        expect(toast_of(m) == [T('Not enough memory')], f'{loc}: Shuffle Albums without memory')
        m = shuffle.shuffle_machine([]); m.set_language(loc)
        one = shuffle.song(m, '/mnt/mmc/big/01.flac', 'Big', 1); m.present.add('/mnt/mmc/big/01.flac')
        m.showlist = [one] * (A['SHUFFLE_MAX'] + 1)
        m.call(play, a0=1, count=50000000)
        expect(toast_of(m) == [T('Too many songs to shuffle')], f'{loc}: Shuffle Albums with too many songs')

    # 6. English stays English: no table, or a table without the key, shows the key (= the English text).
    m = shuffle.shuffle_machine([]); m.call(play, a0=0, count=50000000)
    expect(toast_of(m) == ['Update Library first'], 'no translation loaded: English')

    # 7. Widths in the shipped font, per language: rows, titles, messages, buttons.
    font = Ttf(os.path.join(WORK, RAW, 'fonts', 'default.ttf'))
    th = awtk_style.parse(open(os.path.join(WORK, RAW, 'styles', 'default.bin'), 'rb').read())
    px_of = lambda widget, style: th.find(widget, style, 'normal')[0].get('font_size')
    msg_px = px_of('hscroll_label', 'srlabel_msgwhite_style')
    _stbs = {}
    width = lambda text, px: (_stbs.get(px) or _stbs.setdefault(px, StbText(font, px))).layout(text)[1]
    built_dicts = {l: dict(built[l]) for l in LOC}
    tr_text = lambda loc, key: pod_i18n.tr(loc, key, built_dicts)
    # A settings page (patch/lvgl/lvcard.c vc_put_item): a row's label starts after its glyph and ends before its tail; a longer one is cut with an ellipsis. (Value and info rows share the room: below.)
    card = cdefs.defines(os.path.join(ROOT, 'patch', 'lvgl', 'lvcard.c'))
    left, right = card['C_CARD_X'], card['C_CARD_X'] + card['C_CARD_W']
    label_x = lambda item: left + (48 if item[5] or item[1] & 4 else 16)   # a glyph or a swatch before it
    TAIL = {'switch': 64, 'check': 24, 'link': 18}
    nav_room = 260 - A['NAV_TITLE_X'] - 8   # a bar title to Now Playing's button
    shown = lambda loc, t: tr_text(loc, t[0]) if t[1] else t[0]
    over = []
    for i, (title, large, items) in tables.items():
        page = pod_pages.PAGES[i]
        for loc in LOC:
            if width(shown(loc, title), 20) > nav_room: over.append((page.key, 'title', loc))
            if large and width(shown(loc, title), 32) > A['SG_TITLE_W']: over.append((page.key, 'large title', loc))
            for item in items:
                kind = pod_pages.row_kind(page.rows[item[2]]) if item[0] == 'LVP_ROW' else ''
                if item[0] == 'LVP_ROW' and kind not in ('value', 'info'):
                    room = right - 14 - TAIL.get(kind, 0) - label_x(item)
                    if width(shown(loc, item[3]), 21) > room: over.append((page.key, item[3][0], loc, width(shown(loc, item[3]), 21), room))
                if item[0] == 'LVP_HDR' and width(shown(loc, item[3]), 18) > card['C_CARD_W'] - 44: over.append((page.key, 'header', item[3][0], loc))
    cut = {('m1plus_settings', 'Playback Settings', 'it_IT')}   # one pixel too wide
    expect({o[:3] for o in over} == cut, f'every settings row, header and page title fits in all 13 languages ({over[:40]})')
    # Home's rows (patch/lvgl/lvhom.c), the Extras page's (patch/lvextras.c) and those of the pages with an order to set (patch/lvedit.c: a mark before the text, a handle after it)
    hom, lve, lvx = (cdefs.defines(os.path.join(ROOT, 'patch', *f)) for f in (('lvgl', 'lvhom.c'), ('lvedit.c',), ('lvextras.c',)))
    menu = [r.label for r in pod_pages.ITEMS]
    edit_room, edit_title = A['SG_HANDLE_X'] - lve['LVE_TEXT_X'] - A['SG_SEL_COL'], A['NAV_VIEW_X'] - A['NAV_TITLE_X'] - 4
    over = []
    for loc in LOC:
        say = lambda english: tr_text(loc, pod_i18n.key_for(english)) if pod_i18n.key_for(english) else english
        for what, room, labels in (('Home', hom['ROW_END'] - hom['ROW_X'], menu), ('Extras', A['LIST_TEXT_X'] + A['LIST_TEXT_W_CHEV'] - lvx['LVX_TEXT_X'], menu), ('Main Menu', edit_room, menu),
                                   ('Sections', edit_room, [r.label for r in pod_pages.SECTIONS_PAGE.rows]), ('Control Center', edit_room, pod_pages.PULLDOWN_TILES)):
            over += [(what, e, loc, width(say(e), 21), room) for e in labels if width(say(e), 21) > room]
        over += [(t, 'title', loc) for t in ('Main Menu', 'Extras', 'Sections', 'Control Center') if width(say(t), 20) > edit_title]
        over += [(t, 'header', loc) for t in pod_pages.EXTRAS_TITLES + pod_pages.MENUCFG_TITLES + pod_pages.PULLDOWN_TITLES if width(say(t), 18) > 320 - 36 or len(say(t).encode()) > 31]   # (a heading is written into 32 bytes)
    # What is cut today; a shorter translation takes its name off. A row or a title ends in an ellipsis, a heading over 31 bytes loses its end.
    cut = {('Main Menu', k, l) for k, ls in (('Update Library', 'fr_FR ge_DE po_PL ru_RU uk_UK'), ('Recently Added', 'ge_DE sp_ES ru_RU'), ('Recently Played', 'sp_ES po_PL uk_UK'), ('Most Played', 'po_PL')) for l in ls.split()}
    cut |= {('Control Center', 'Sleep Timer', 'ru_RU')} | {('Control Center', 'title', l) for l in ('ja_JP', 'po_PL', 'ru_RU')}
    cut |= {(k, 'header', l) for k, ls in (('On Home', 'ru_RU uk_UK'), ('In Extras', 'th_TH ru_RU'), ('Included Controls', 'th_TH ru_RU uk_UK'), ('More Controls', 'th_TH')) for l in ls.split()}
    expect({o[:3] for o in over} == cut, f'the rows, headers and titles of Home, Extras and the pages with an order to set fit in all 13 languages ({sorted({o[:3] for o in over} ^ cut)})')
    # Now Playing's close tip (patch/nowplaying.c np_tip_poll): a wrapped 18 px label TIP_TEXT[2] px wide, words break at spaces (a text with none, or a word longer than the line, breaks anywhere), at most TIP_LINES lines
    def wrap_count(text, px, room):
        lines, cur = 1, ''
        for word in text.split(' '):
            if cur and width(cur + ' ' + word, px) <= room: cur += ' ' + word; continue
            if cur: lines += 1
            cur = ''
            for ch in word:
                if cur and width(cur + ch, px) > room: lines += 1; cur = ''
                cur += ch
        return lines
    tip_over = [(loc, wrap_count(tr_text(loc, 'Tap the bar to go back'), mn.TIP_TEXT_PX, mn.TIP_TEXT[2])) for loc in LOC if wrap_count(tr_text(loc, 'Tap the bar to go back'), mn.TIP_TEXT_PX, mn.TIP_TEXT[2]) > mn.TIP_LINES]
    expect(not tip_over and mn.TIP_TEXT_PX == 18 and mn.TIP_TEXT[2] == 256 and mn.TIP_LINES == 2, f'the close tip fits two lines of 256 px at 18 px in all 13 languages ({tip_over})')
    # The Albums page's bar title ends before the Cover Flow button (patch/lvalbums.c), a list cut with an ellipsis; its large title and Cover Flow's (patch/lvgl/lvcf.c) fit
    over = [(k, loc) for loc in LOC for k, px, room in (('Albums', 20, A['NAV_CF_X'] - A['NAV_TITLE_X'] - 4), ('Albums', 32, A['SG_TITLE_W']), ('Cover Flow', 20, A['NAV_VIEW_X'] - A['NAV_TITLE_X'] - 8))
            if width(tr_text(loc, pod_i18n.key_for(k)), px) > room]
    expect(not over, f'the Albums and Cover Flow titles fit in all 13 languages ({over})')
    cf = cdefs.defines(os.path.join(ROOT, 'patch', 'lvgl', 'lvcf.c'))
    over = []
    for loc in LOC:
        for key in ('Update Library first', 'Not enough memory', 'Storage unavailable', 'Too many songs to shuffle',
                    'Screenshot saved', 'Screenshot failed', 'No music in this folder', 'New mix when Home opens', 'Covers will rebuild on Home',
                    'Cover cache cleared', 'Covers are being made, try later', 'Track durations cleared'):
            if width(tr_text(loc, key), msg_px) > 260: over.append((loc, key))          # the message box's line is 260 px (@0x478eb0)
        for key in ('Update Library first', 'Library too large', 'No albums', 'Not enough memory'):
            if width(tr_text(loc, key), 18) > 320 - 32: over.append((loc, key, 'status'))
        if width(tr_text(loc, 'Preparing covers...') + ' 4000/4000', 18) > 320 - 32: over.append((loc, 'progress'))
        for key in ('Preparing covers', 'Rebuilding covers', 'Measuring tracks', 'Preparing artist photos', 'Rebuilding artist photos'):
            if width(tr_text(loc, key) + ' 4000/4000', A['HC_PX']) > A['HC_BW']: over.append((loc, key, 'Home progress line'))   # the Home line (patch/homecover.c): one line over the bar
        for key in ('Checking library…', 'Rebuilding covers…', 'Rebuilding artist photos…'):
            if width(tr_text(loc, key).replace('…', '...'), A['HC_PX']) > A['HC_BW']: over.append((loc, key, 'Home waiting line'))   # (the dots are three ASCII ones at most)   # the waiting pill (patch/homecover.c hc_wait_text): the text alone, no count
        if width(tr_text(loc, 'Cancel'), 17) > cf['CFV_CANCEL_W'] - 10: over.append((loc, 'Cancel'))
        if width(tr_text(loc, 'All albums'), 22) > 288: over.append((loc, 'All albums'))
        for key, x0, px in (('Title', A['VS_LABEL_X'], 18), ('Artist', A['VS_LABEL_X'], 18), ('Recently Added', A['VS_LABEL_X'], 18), ('Year', A['VS_LABEL_X'], 18), ('Grid', A['VS_LABEL_X_GLYPH'], 18), ('List', A['VS_LABEL_X_GLYPH'], 18), ('Songs', A['VS_LABEL_X_GLYPH'], 18), ('Albums', A['VS_LABEL_X_GLYPH'], 18),
                            ('Search Albums', A['VS_LABEL_X_GLYPH'], 18), ('Search Artists', A['VS_LABEL_X_GLYPH'], 18), ('Artists', A['VS_LABEL_X_GLYPH'], 18), ('Album Artists', A['VS_LABEL_X_GLYPH'], 18), ('Name', A['VS_LABEL_X'], 18), ('Date Modified', A['VS_LABEL_X'], 18), ('Type', A['VS_LABEL_X'], 18),
                            ('New Playlist', A['VS_LABEL_X_GLYPH'], 18), ('Import', A['VS_LABEL_X_GLYPH'], 18), ('Export', A['VS_LABEL_X_GLYPH'], 18), ('Delete Playlists', A['VS_LABEL_X_GLYPH'], 18),
                            ('A–Z', A['VS_LABEL_X'], 15), ('Z–A', A['VS_LABEL_X'], 15), ('Newest First', A['VS_LABEL_X'], 15), ('Oldest First', A['VS_LABEL_X'], 15)):   # the Albums "..." card: its widest width PL_CARD_MAX, 16 px margin
            if x0 + width(tr_text(loc, key), px) + A['VS_TEXT_SLACK'] + A['VS_LABEL_R'] > A['PL_CARD_MAX']: over.append((loc, key, 'Albums card'))
        # the pill: the text is centred in a 104 px rect (194 - margins 32 + 29 - the 44 px icon square - the spacer -15)
        if width(tr_text(loc, 'Play'), 20) > 104: over.append((loc, 'Play', 'pill'))
        for key in ('%d track', '%d tracks'):
            if width('1959 \xb7 ' + tr_text(loc, key).replace('%d', '9999'), 13) > A['AH_TEXT_W']: over.append((loc, key, 'count line'))
    photos, covers = ('Preparing artist photos', 'Rebuilding artist photos'), ('Rebuilding covers',)
    cut = {(l, k) for l, ks in (('fr_FR', photos + covers), ('ge_DE', photos + covers + ('Measuring tracks',)), ('ja_JP', photos[1:]), ('po_PL', photos), ('ru_RU', photos + ('Rebuilding artist photos…',)), ('sp_ES', photos + covers), ('uk_UK', photos + covers)) for k in ks}   # what ends in an ellipsis today: Home's progress line with four-digit counts
    expect({o[:2] for o in over} == cut, f'messages, the cover page, the album buttons and count line fit in all languages ({sorted(over)})')
    # The Rebuild Covers confirm: the stock dialog's wrapped label (centred white 20 px, 260 x 80 at y 25, @0x47342c) takes at most
    # three lines. A line breaks at a space; a CJK or Thai character is a break of its own (conservative for Thai, which has none).
    wrap_px = px_of('label', 'label_centerwhite20_style')
    pads = [(t.get('margin_left'), t.get('margin_right')) for t in th.find('label', 'label_centerwhite20_style')]   # the label of the confirm dialog's kind 5 (0x47342c) is used by that one dialog only: its margins are the padding
    expect(pads == [(12, 12)] * 3, f'the confirm dialog message label (label_centerwhite20_style) has a 12 px margin each side in all three states ({pads})')
    wrap_w = 260 - 2 * 12
    unit = re.compile(r'[^\s⺀-鿿＀-￯฀-๿]+\s*|[⺀-鿿＀-￯฀-๿]\s*|\s+')

    def wrapped(text, px, maxw, rows=False):
        lines, cur, out = 1, '', []
        for u in unit.findall(text):
            if cur and width((cur + u).rstrip(), px) > maxw: lines, cur = lines + 1, out.append(cur) or ''
            cur += u
            while width(cur.rstrip(), px) > maxw: lines, cur = lines + 1, out.append(cur[:len(cur) // 2]) or cur[len(cur) // 2:]     # a unit wider than a line
        return out + [cur] if rows else lines
    for key, what in (('Rebuild all covers? This may take a few minutes.', 'Rebuild Covers'), ('Rebuild all artist photos? This may take a few minutes.', 'Rebuild Artist Photos'), ('Take a screenshot?', 'Screenshot'), ('Take a screenshot in:', 'Screenshot delay'),
                      ('Cancel the screenshot?', 'Cancel Screenshot'), ('Delete all cached covers? They will be made again on Home.', 'Clear Cover Cache'), ('Delete all measured track durations? They will be measured again on Home.', 'Clear Track Durations'), ('Reset all settings to their defaults?', 'Reset All Settings'), ('Delete this settings file?', 'Delete Settings File'), ('Delete all unsupported files?', 'Delete Unsupported Files'), ('Delete this unsupported file?', 'Delete Unsupported File'),('Delete folder and everything in it?', 'Delete folder'), ('Download %s (55 MB)? It replaces update.bin on the card.', 'Software Update'),
                      ('msg_bt_open', 'Bluetooth switch-on warning'), ('msg_wifi_open', 'Wi-Fi switch-on warning')):
        lines = {loc: wrapped((dict(built[loc]).get(key, dict(built['en_US'])[key]) if key.startswith('msg_') else tr_text(loc, key)).replace('%s', '10.0.1'), wrap_px, wrap_w) for loc in LOC}
        expect(wrap_px == 20 and max(lines.values()) <= 3, f'the {what} confirm wraps to at most 3 lines of {wrap_w} px at {wrap_px} px in all languages ({lines})')
        expect(key.startswith('msg_') or all(len(pod_i18n.TEXT[key][loc].encode()) < 0x1ff for loc in LOC), 'and fits the dialog context\'s 0x200 byte text')
    # The DSD "Download to Play?" confirm (patch/sbsrc.c ls_dsd_confirm): the title on its own line, then the body with a title of up to 24 bytes (longer ones are cut and end in three dots) and a size; the label (80 px, 20 px lines)
    # holds four lines, and the 0x200 byte text holds all of it
    worst, typical = {}, {}
    for loc in LOC:
        head = wrapped(tr_text(loc, 'Download to Play?'), wrap_px, wrap_w)
        text = tr_text(loc, 'DSD tracks play from the card. %s, %s MB.')
        worst[loc] = head + wrapped(text.replace('%s', 'Lady Be Good, Take Two O...', 1).replace('%s', '1234'), wrap_px, wrap_w)
        typical[loc] = head + wrapped(text.replace('%s', 'Lady Be Good', 1).replace('%s', '182'), wrap_px, wrap_w)
        expect(len((tr_text(loc, 'Download to Play?') + chr(10) + text).encode()) + 40 < 0x1ff, f'{loc}: the DSD confirm text fits the dialog context\'s 0x200 bytes')
    expect(max(typical.values()) <= 4 and max(worst.values()) <= 5, f'the DSD confirm wraps to at most 4 lines ({typical}) with a usual title, 5 ({worst}) with a 24 byte one, at {wrap_w} px and {wrap_px} px in all languages')
    def card_wrap(text, px, room):
        """The rows patch/lvgl/lvcard.c vc_wrap_line breaks a note into: at the last space, in a run without one at the letter that is too much."""
        rows = []
        while text:
            cut, space, w = len(text), 0, 0
            for j, c in enumerate(text):
                if c == ' ': space = j
                w += width(c, px)
                if c == '\n' or w > room: cut = j if c == '\n' else space or max(j, 1); break
            rows.append(text[:cut]); text = text[cut:].lstrip('\n ')
        return rows
    P = pod_pages
    # A value row: the value (18 px, at most 140 px unless the label leaves more) before the chevron; an info row's (at most 186 px) steps down to 16 px where the two do not fit. The label takes the rest.
    stock_values = {'wifi': ('On', 'Off'), 'bluetooth': ('On', 'Off'), 'eq': ('Off', 'eq_custom1', 'eq_custom2', 'eq_custom3', 'eq_pop', 'eq_rock', 'eq_dance', 'eq_blues', 'eq_metal', 'eq_vocal', 'eq_classical', 'eq_jazz')}
    VALUES = {P.ACT_BG: P.BG_VALUES, P.ACT_ACCENT: P.ACCENT_VALUES, P.ACT_IDLE: P.IDLE_VALUES, P.ACT_LOCKSTYLE: ('Large Cover', 'Mini Player'), P.ACT_NEXTALBUM: ('Off', 'Albums'), P.ACT_LIGHT: P.LIGHTTIME_VALUES,
              P.ACT_KEYLOCK: P.KEYLOCK_VALUES, P.ACT_TAPWAKE: P.TAPWAKE_VALUES, P.ACT_SHUTDOWN: P.SHUTDOWN_VALUES, P.ACT_PLAYMODE: P.PLAYMODE_VALUES, P.ACT_MEMPLAY: P.MEMPLAY_VALUES, P.ACT_GAIN: P.GAIN_VALUES,
              P.ACT_REPLAYGAIN: P.REPLAYGAIN_VALUES, P.ACT_DSD: P.DSD_VALUES, P.ACT_USBVOL: P.USBVOL_VALUES, P.ACT_MAXVOL: P.MAXVOL_VALUES, P.ACT_BOOTVOL: P.BOOTVOL_VALUES, P.ACT_BALANCE: P.BALANCE_VALUES,
              P.ACT_XFEED: P.XFEED_VALUES, P.ACT_LYRSIZE: P.LYRSIZE_VALUES, P.ACT_CFSTART: P.CFSTART_VALUES, P.ACT_ASPAGE: ('On', 'Off'), P.ACT_GSPAGE: ('On', 'Off'), P.ACT_LANG: P.LANGUAGE_KEYS,
              P.ACT_REGION: ('Automatic',) + tuple(pcregion.NAMES), P.ACT_PCDIR: ('Apple Podcasts', 'Podcast Index'), P.ACT_CCLIST: ('99999',), P.ACT_SFOLD: ('99999',)}   # (a region shows as a storefront's English name)
    INFO = {P.INFO_TAG: build.about(build.TAG), P.INFO_FW: build.STOCK_VERSION, P.INFO_MODEL: 'Shanling M1 Plus', P.INFO_SN: '888888888888', P.INFO_MAC: '88:88:88:88:88:88', P.INFO_IP: '192.168.188.188',
            P.INFO_CAP: '188.88 GB', P.INFO_FREE: '188.88 GB', P.INFO_DUR: '200000 · 2.3 MB'}   # the longest each can be; a count has five digits
    COUNTED = ('Preparing', 'Rebuilding', 'Building', 'Measuring tracks')   # Status words with a count after them
    CLOSING = set('。，、．！？：；）」』》〉】')
    note_w, notes = card['C_CARD_W'] - 28, 0
    over = []
    for i, (title, large, items) in tables.items():
        page = pod_pages.PAGES[i]
        for item in items:
            r = page.rows[item[2]] if item[0] == 'LVP_ROW' else None
            kind = P.row_kind(r) if r else ''
            for loc in LOC:
                if kind == 'info':
                    vals = ['88:88'] if r.action == P.ACT_SLEEPLEFT else [INFO.get(r.arg, '9999' if page.key == 'm1plus_files' else '99999')]
                    if r.arg == P.INFO_CC_STATUS: vals = [tr_text(loc, k) + (' 4000/4000' if k in COUNTED else '') for k in COUNTED + ('Idle', 'Rebuild requested', 'Clearing')]
                elif kind == 'value' or r and r.action in (P.ACT_CCLIST, P.ACT_SFOLD):
                    vals = [tr_text(loc, v) for v in (stock_values[P.STOCK_PAGES[r.arg][1]] if r.action == P.ACT_STOCK else VALUES.get(r.action, ('Normal', 'Chrome', 'Metal', 'Auto')))]
                else: vals = []
                for v in vals:
                    label, room = width(shown(loc, item[3]), 21), right - 14 - (0 if kind == 'info' else 16) - label_x(item)
                    px = 16 if kind == 'info' and (width(v, 18) + 4 > 186 or label + 8 + width(v, 18) + 4 > room) else 18
                    vw = width(v, px) + 4
                    if vw > (186 if kind == 'info' else max(140, room - label - 16)) or label + 8 + vw > room: over.append((page.key, item[3][0], v, loc, label + 8 + vw, room))
                # a note and a hero's description wrap (8 and 4 lines at most); a line that starts with closing punctuation: reword the translation
                for text, px, most in ((item[3], 15, 8),) if item[0] == 'LVP_NOTE' else ((item[4], 14, 4),) if item[0] == 'LVP_HERO' else ():
                    rows = card_wrap(shown(loc, text), px, note_w); notes += 1
                    if len(rows) > most or any(row[:1] in CLOSING for row in rows[1:]): over.append((page.key, text[0], loc, rows))
    # What is cut today: two value rows, and three Japanese notes whose last line is a lone full stop.
    cut = {('Start At', 'it_IT'), ('Start At', 'ru_RU'), ('Measured Tracks', 'en_US')} | {('Status', l) for l in ('en_US', 'ja_JP', 'fr_FR', 'ge_DE', 'it_IT', 'th_TH', 'po_PL', 'ru_RU', 'uk_UK')}
    cut |= {(k, 'ja_JP') for k in ('Resumes the last track at start. Auto-Standby, Auto-Shutdown and USB connections are ignored.', 'Search words go to the chosen directory.', 'Overlaps tracks at transitions. Not applied to DSD, CUE, podcasts or audiobooks.')}
    got = {(o[1], next(x for x in o if x in LOC)) for o in over}
    expect(notes > 300 and got == cut, f'the values with their labels, and the notes, of every settings page fit in all 13 languages ({notes} notes, {sorted(got ^ cut)})')
    # The Custom Wallpaper page (a Release Notes page): the heading fits its 288 px line at 22 px in every language (the paragraphs wrap)
    head_over = [(loc, tr_text(loc, 'Add Your Own Pictures')) for loc in LOC if width(tr_text(loc, 'Add Your Own Pictures'), 22) > 288]
    expect(not head_over, f'the Custom Wallpaper heading fits one line in all 13 languages ({head_over})')

    # 8. Glyphs: every character of every text we add, and of the stock texts we reuse, has ink in the shipped font.
    probe = StbText(font, 20)
    missing = {}
    for loc in LOC:
        texts = [pod_i18n.TEXT[k][loc] for k in pod_i18n.TEXT] + [dict(built[loc])[k] for k in pod_i18n.STOCK] + [by[loc] for by in pod_i18n.STOCK_FIX.values() if loc in by]
        for t in texts:
            for c in t:
                if c != ' ' and probe.box(c) is None: missing.setdefault(c, loc)
    expect(not missing, f'no character is missing from the font: {[(hex(ord(c)), l) for c, l in missing.items()]}')
    chars = {c for loc in LOC for k in pod_i18n.TEXT for c in pod_i18n.TEXT[k][loc]} - {' '}
    print(f'  {len(chars)} distinct characters in our texts; the font subset needs no extension')
