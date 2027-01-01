"""LVGL TIDAL client (patch/tdparse.c, patch/tdnet.c, patch/tdapi.c, patch/tdsrc.c, patch/lvtdhome.c, patch/lvtd.c,
patch/lvtdauth.c; docs/modules/tidal.md): untouched stock TIDAL verification, pure JSON/Base64 parsers, stock-compatible tidal.conf &
quality persistence, OAuth2 & auto-refresh & HI_RES->LOSSLESS fallback HTTP flows, and LVGL Root / Auth / Account UI."""
import base64, io, json, os, struct
from PIL import Image
from harness import *  # noqa: F401,F403
import paths
import cdefs

REGION = 0x30000000
L = sibling('lvgl')
R = sibling('radio')
WIN, BIG = L.WIN, 200000000
XX = os.path.join(WORK, 'rootfs', 'release', 'assets', 'default', 'raw', 'images', 'xx')

# Struct layouts matching patch/tdapi.h (o32 little-endian)
_FIELDS = ('TD_ID', 'TD_TEXT', 'TD_COVER', 'TD_URL', 'TD_TOKEN', 'TD_SESSION')
_TD = cdefs.defines(os.path.join(ROOT, 'patch', 'tdapi.h'), _FIELDS)
TD_ID, TD_TEXT, TD_COVER, TD_URL, TD_TOKEN, TD_SESSION = (_TD[k] for k in _FIELDS)
TD_CONF_SZ = 12 + TD_TOKEN + TD_TOKEN + TD_SESSION + 1 + 4 + 8 + 64 + 64 + 64  # token_type[12], access[1024], refresh[1024], session[67], pad1, user_id, cc[8], user[64], email[64], bday[64]
TD_DEV_SZ = 140 + 24 + 128 + 8
TD_TRACK_SZ = TD_ID + TD_TEXT + TD_TEXT + TD_ID + TD_TEXT + TD_ID + TD_COVER + 4 + 2 + 2 + 2 + 1 + 1
EMPTY_BODY = b'{"totalNumberOfItems":0,"items":[],"TRACK":[]}'  # an empty page and an empty /favorites/ids
TD_ALBUM_SZ = TD_ID + TD_TEXT + TD_TEXT + TD_ID + TD_COVER + 4 + 4 + 2 + 1 + 1
TD_GENRE_SZ = 64 + 64 + TD_COVER


def _cstr(raw, off, cap):
    return raw[off:off + cap].split(b'\0', 1)[0].decode('utf-8', 'replace')


def cover_file(uuid):
    """A cover's file on the card (patch/tdapi.c tda_cover_get)."""
    return '/mnt/mmc/.m1plus/tidal/covers/%08x.jpg' % fnv_plain(uuid)


def _call_more(m, addr, a0=0, a1=0, a2=0, a3=0, more=()):
    for i, v in enumerate(more):
        m.setword(STACK + 16 + 4 * i, v)
    return m.call(addr, a0=a0, a1=a1, a2=a2, a3=a3)


def stock_clean_tests(ctx):
    """Stock TIDAL UI and keyboard site are untouched V2.3; hook 50 (Genres crash guard) stays active for Shanling Home."""
    expect = ctx.expect
    stock = stock_demo_bytes()
    built = built_demo_bytes()
    w = lambda b, a: struct.unpack_from('<I', b, pod.fileoff(b, a))[0]
    expect(w(built, 0x4c2618) == w(stock, 0x4c2618) == 0x0320f809,
           f'former tidalkb site 0x4c2618 stays untouched stock jalr ({w(built, 0x4c2618):#010x})')
    expect(all(w(built, a) == v for a, v, _ in pod.TIDAL_CRED_PINS),
           'TIDAL_CRED_PINS match stock rodata credential loads and toolsReadConfig prologue')
    expect('hook_tidalkb' not in MANIFEST and 'hook_tidal_genres' in MANIFEST,
           'manifest omits hook_tidalkb and keeps hook_tidal_genres')
    rel = 'rootfs/release/assets/default/raw/ui/tidal/tidal_serach_page.bin'
    stock_ui = open(os.path.join(paths.find_stock(), rel), 'rb').read()
    built_ui = open(os.path.join(WORK, rel), 'rb').read()
    expect(built_ui == stock_ui, 'ui/tidal/tidal_serach_page.bin is byte-identical to stock V2.3')


GENRES_PLT = {0x747b30: 'fopen', 0x747fe0: 'fseek', 0x746840: 'ftell', 0x747230: 'fread', 0x7468a0: 'fclose',
              0x747030: 'memset', 0x746a40: 'strlen', 0x746370: 'memcpy', 0x746740: 'pow',
              0x747820: 'g_strcpy', 0x747e40: 'g_strncmp', 0x746970: 'g_tolower_loc', 0x747260: 'deque_clear',
              0x747290: '_deque_push_back', 0x747840: 'deque_size', 0x746f00: 'deque_at'}
GENRES_FILE = '/tmp/tidal_1234'
GENRES_OK = b'[{"name":"Pop","path":"Pop","image":"a1"},{"name":"Jazz","path":"Jazz","image":"b2","hasPlaylists":true}]'
GENRES_401 = b'{"status":401,"subStatus":11003,"userMessage":"The token has expired. (Expired on time)"}'


class GM(Machine):
    """Stock parseTidalGenresJson and cJSON over a downloaded answer, with hook 50's guard around it."""

    def __init__(self, answer):
        super().__init__()
        self.handlers.pop(pod.FUNCTIONS['parseTidalGenresJson'][2])
        for a, n in GENRES_PLT.items():
            self.handlers[a] = n
        traps = self.alloc(8)
        for slot, (trap, n) in ((pod.GP - 0xcec, (traps, 'g_malloc')), (pod.GP - 0xb74, (traps + 4, 'g_free')),
                                (0x981224, (traps, 'g_malloc')), (0x981220, (traps + 4, 'g_free'))):
            self.setword(slot, trap)
            self.handlers[trap] = n
        low = self.alloc(384 * 4)
        self.u.mem_write(low, b''.join(struct.pack('<i', ord(chr(c).lower()) if 65 <= c <= 90 else c) for c in range(-128, 256)))
        self.lower_loc = self.alloc(4)
        self.setword(self.lower_loc, low + 128 * 4)
        self.dq = self.new_deque()
        self.setword(pod.DATA['DEQ_TIDAL_GENRE'][0], self.dq)
        if answer is not None:
            self.fs[GENRES_FILE] = answer
            self.contents = {GENRES_FILE: answer}

    def _hook(self, u, address, size, _):
        name = self.handlers.get(address, '')
        if name not in ('g_malloc', 'g_free', 'g_strcpy', 'g_strncmp', 'g_tolower_loc'):
            return super()._hook(u, address, size, _)
        a0, a1, a2 = (u.reg_read(r) for r in (UC_MIPS_REG_A0, UC_MIPS_REG_A1, UC_MIPS_REG_A2))
        ret = 0
        if name == 'g_malloc':
            ret = self.malloc(a0)
        elif name == 'g_strcpy':
            self.u.mem_write(a0, bytes(self.u.mem_read(a1, len(self.read_cstr(a1).encode('latin-1')) + 1)))
            ret = a0
        elif name == 'g_strncmp':
            x, y = bytes(self.u.mem_read(a0, a2)), bytes(self.u.mem_read(a1, a2))
            x, y = x.split(b'\0')[0], y.split(b'\0')[0]
            ret = (x > y) - (x < y)
        elif name == 'g_tolower_loc':
            ret = self.lower_loc
        u.reg_write(UC_MIPS_REG_V0, ret & 0xffffffff)
        u.reg_write(UC_MIPS_REG_PC, u.reg_read(UC_MIPS_REG_RA))

    def records(self):
        return [tuple(self.read_cstr(self.word(r + 4 * i)) if self.word(r + 4 * i) else None for i in range(2))
                for r in self.deques.get(self.dq, [])]


def genres_guard_tests(ctx):
    """Hook 50 (patch/tidalgen.c): protects stock TIDAL Genres (reachable via Shanling Home) from 401 crash."""
    expect = ctx.expect
    stock, built = stock_demo_bytes(), built_demo_bytes()
    w = lambda b, a: struct.unpack_from('<I', b, pod.fileoff(b, a))[0]
    S, fn, parse = pod.GENRES_SITE, PSYMS['tidal_genres_parse'], pod.FUNCTIONS['parseTidalGenresJson'][2]
    expect(w(built, S) == pod.jal(fn, S), 'built demo calls tidal_genres_parse at the Genres timer site')
    expect(all(w(stock, a) == v for a, v, _ in pod.GENRES_PINS) and
           all(w(built, a) == v for a, v, _ in pod.GENRES_PINS if a != S),
           'GENRES_PINS match stock and stay untouched outside the hook site')
    expect(MANIFEST['hook_tidal_genres'] == {'addr': S, 'target': fn} and 'tidalgen.c' in pod.SOURCES,
           'manifest records hook_tidal_genres and tidalgen.c is built')
    m = GM(GENRES_401)
    r = m.call(parse, a0=m.cstr(GENRES_FILE), count=3000000)
    expect(r == 1 and m.records() == [(None, None)] * 3, 'stock parser turns 401 object into 3 NULL records')
    m = GM(GENRES_401)
    r = m.call(fn, a0=m.cstr(GENRES_FILE), count=3000000) & 0xffffffff
    expect(r == 0xffffffff and m.records() == [], 'guard rejects 401 object with -1 and clears deque')
    m = GM(GENRES_OK)
    r = m.call(fn, a0=m.cstr(GENRES_FILE), count=3000000)
    expect(r == 1 and m.records() == [('Pop', 'Pop'), ('Jazz', 'Jazz')], 'guard passes valid genre array untouched')
    m = GM(b'[{"name":"Pop","path":"Pop"},{"name":"Jazz"}]')
    r = m.call(fn, a0=m.cstr(GENRES_FILE), count=3000000) & 0xffffffff
    expect(r == 0xffffffff and m.records() == [], 'guard rejects record lacking path')


def parse_tests(ctx):
    """Pure JSON and Base64 parsers in patch/tdparse.c."""
    expect = ctx.expect
    m = Machine()
    m.u.mem_map(REGION, 0x100000)
    src, out, aux, aux2 = REGION + 0x100, REGION + 0x20000, REGION + 0x40000, REGION + 0x50000

    # Base64 decode
    b64 = base64.b64encode(b'{"urls":["https://cdn.tidal.com/a.flac"]}').decode()
    m.u.mem_write(src, b64.encode() + b'\0')
    n = m.call(PSYMS['tdp_base64_decode'], a0=src, a1=len(b64), a2=out, a3=256)
    expect(n > 0 and bytes(m.u.mem_read(out, n)) == b'{"urls":["https://cdn.tidal.com/a.flac"]}',
           'tdp_base64_decode decodes manifest JSON')

    # Cover UUID -> resources.tidal.com URL
    uuid = b'a1b2c3d4-e5f6-7890-abcd-ef1234567890\0'
    m.u.mem_write(src, uuid)
    rc = m.call(PSYMS['tdp_cover_url'], a0=src, a1=320, a2=out, a3=256)
    expect(rc == 0 and m.read_cstr(out) == 'https://resources.tidal.com/images/a1b2c3d4/e5f6/7890/abcd/ef1234567890/320x320.jpg',
           'tdp_cover_url maps UUID hyphens to slashes')
    m.u.mem_write(src, b'../evil\0')
    expect(m.call(PSYMS['tdp_cover_url'], a0=src, a1=320, a2=out, a3=256) == 0xffffffff,
           'tdp_cover_url rejects non-hex UUID characters')

    # Device auth JSON
    dev_json = json.dumps({'deviceCode': 'dev-123', 'userCode': 'ABCDE',
                           'verificationUriComplete': 'link.tidal.com/ABCDE', 'expiresIn': 300, 'interval': 5}).encode()
    m.u.mem_write(src, dev_json)
    expect(m.call(PSYMS['tdp_device_auth'], a0=src, a1=len(dev_json), a2=out) == 0, 'tdp_device_auth parses ok')
    raw = bytes(m.u.mem_read(out, TD_DEV_SZ))
    expect(_cstr(raw, 0, 140) == 'dev-123' and _cstr(raw, 140, 24) == 'ABCDE' and
           _cstr(raw, 164, 128) == 'link.tidal.com/ABCDE', 'tdp_device_auth extracts code and URI')

    # Token with full 32-bit 10-digit userId
    tok_json = json.dumps({
        'access_token': 'ATOK', 'refresh_token': 'RTOK', 'token_type': 'Bearer',
        'user': {'userId': 2987654321, 'countryCode': 'US', 'username': 'bob'}
    }).encode()
    m.u.mem_write(src, tok_json)
    m.u.mem_write(out, b'\0' * TD_CONF_SZ)
    rc = _call_more(m, PSYMS['tdp_token'], a0=src, a1=len(tok_json), a2=out, a3=aux, more=(aux2, 64))
    uid_parsed = struct.unpack_from('<I', bytes(m.u.mem_read(out, TD_CONF_SZ)), 12 + TD_TOKEN * 2 + 68)[0]
    expect(rc == 0 and uid_parsed == 2987654321, f'tdp_token preserves full 32-bit userId ({uid_parsed})')

    # Playback URL (valid BTS, DASH non-BTS, unsafe '|')
    bts = base64.b64encode(json.dumps({'mimeType': 'audio/flac', 'urls': ['https://sp-pr-cf.audio.tidal.com/track.flac?sig=1']}).encode()).decode()
    pb_ok = json.dumps({'manifestMimeType': 'application/vnd.tidal.bts', 'manifest': bts}).encode()
    m.u.mem_write(src, pb_ok)
    rc = _call_more(m, PSYMS['tdp_playback_url'], a0=src, a1=len(pb_ok), a2=out, a3=TD_URL, more=(aux, 64))
    expect(rc == 0 and m.read_cstr(out) == 'https://sp-pr-cf.audio.tidal.com/track.flac?sig=1',
           'tdp_playback_url decodes BTS manifest URL')

    pb_dash = json.dumps({'manifestMimeType': 'application/dash+xml', 'manifest': base64.b64encode(b'<MPD/>').decode()}).encode()
    m.u.mem_write(src, pb_dash)
    rc = _call_more(m, PSYMS['tdp_playback_url'], a0=src, a1=len(pb_dash), a2=out, a3=TD_URL, more=(aux, 64))
    expect(rc == (0x100000000 - 10), f'tdp_playback_url returns TD_NONBTS (-10) for DASH manifest ({rc})')

    bad_bts = base64.b64encode(json.dumps({'urls': ['https://cdn.tidal.com/bad|pipe.flac']}).encode()).decode()
    pb_bad = json.dumps({'manifestMimeType': 'application/vnd.tidal.bts', 'manifest': bad_bts}).encode()
    m.u.mem_write(src, pb_bad)
    rc = _call_more(m, PSYMS['tdp_playback_url'], a0=src, a1=len(pb_bad), a2=out, a3=TD_URL, more=(aux, 64))
    expect(rc == (0x100000000 - 7), 'tdp_playback_url rejects URLs containing hciplayer delimiter |')

    # Tracks (direct + item-wrapped favorites + 64-bit numeric ID)
    tr_json = json.dumps({
        'totalNumberOfItems': 2,
        'items': [
            {'id': 5000000001, 'title': 'Direct Track', 'duration': 215, 'trackNumber': 3, 'volumeNumber': 1,
             'audioQuality': 'HI_RES', 'artist': {'id': 99, 'name': 'Miles'},
             'album': {'id': 77, 'title': 'Kind of Blue', 'cover': '1111-2222'}},
            {'created': '2025-01-01', 'item': {'id': 12345, 'title': 'Wrapped Track', 'duration': 180,
             'artists': [{'id': 88, 'name': 'Coltrane'}], 'album': {'id': 66, 'title': 'Giant Steps', 'cover': '3333-4444'}}}
        ]
    }).encode()
    m.u.mem_write(src, tr_json)
    got = _call_more(m, PSYMS['tdp_tracks_page'], a0=src, a1=len(tr_json), a2=out, a3=8, more=(aux, aux2))
    expect(got == 2 and m.word(aux) == 2 and m.word(aux2) == 2,
           f'tdp_tracks_page parses direct and wrapped rows (got={got})')
    r0 = bytes(m.u.mem_read(out, TD_TRACK_SZ))
    r1 = bytes(m.u.mem_read(out + TD_TRACK_SZ, TD_TRACK_SZ))
    expect(_cstr(r0, 0, TD_ID) == '5000000001' and _cstr(r0, TD_ID, TD_TEXT) == 'Direct Track' and
           _cstr(r1, 0, TD_ID) == '12345' and _cstr(r1, TD_ID + TD_TEXT, TD_TEXT) == 'Coltrane',
           'tdp_tracks_page preserves 64-bit numeric IDs and artists[] fallback')

    # Videos are not songs, yet keep their place in the list (playlist removal by index, paging)
    def page(items):
        body = json.dumps({'items': items}).encode()
        m.u.mem_write(src, body)
        m.u.mem_write(aux, bytes(64))
        got = _call_more(m, PSYMS['tdp_tracks_page_idx'], a0=src, a1=len(body), a2=out, a3=aux, more=(8, aux2, aux2 + 4))
        rows = [bytes(m.u.mem_read(out + i * TD_TRACK_SZ, TD_TRACK_SZ)) for i in range(got)]
        return rows, [m.word(aux + 4 * i) for i in range(got)], m.word(aux2 + 4)

    rows, idx, consumed = page([
        {'type': 'video', 'item': {'id': 1, 'title': 'Wrapped Video'}},
        {'type': 'track', 'item': {'id': 2, 'title': 'Wrapped Track'}},
        {'id': 3, 'title': 'Bare Video', 'type': 'Music Video'},
        {'item': {'id': 4, 'title': 'Inner Video', 'type': 'Music Video'}},
        {'id': 5, 'title': 'No Type', 'type': None},
    ])
    ids = [_cstr(r, 0, TD_ID) for r in rows]
    expect(ids == ['2', '5'], f'tdp_tracks_page skips videos and keeps untyped rows ({ids})')
    expect(idx == [1, 4] and consumed == 5, f'skipped videos still count in the indices and consumed ({idx}, {consumed})')

    # Track version and year
    long = '\u00e9' * ((TD_TEXT - 4) // 2)
    rows, _, _ = page([
        {'id': 1, 'title': 'Song', 'version': 'Live', 'streamStartDate': '2019-03-01',
         'album': {'id': 2, 'title': 'A', 'releaseDate': '1971-05-21'}},
        {'id': 2, 'title': 'Song (Remix)', 'version': 'remix', 'streamStartDate': '2019-03-01', 'album': {'id': 2, 'title': 'A'}},
        {'id': 3, 'title': 'Song', 'version': 'Explicit'},
        {'id': 4, 'title': long, 'version': 'Remastered'},
    ])
    titles = [_cstr(r, TD_ID, TD_TEXT) for r in rows]
    expect(titles == ['Song (Live)', 'Song (Remix)', 'Song', long],
           f'track titles carry the version once, never explicit, nor a cut one ({titles[:3]})')
    years = [struct.unpack_from('<H', r, TD_TRACK_SZ - 4)[0] for r in rows[:2]]
    expect(years == [1971, 0], f"a track's year is its album's releaseDate, never streamStartDate ({years})")

    # Genres (valid array vs error object)
    g_ok = json.dumps([{'name': 'Jazz', 'path': 'jazz', 'image': 'aa-bb'}, {'name': 'Rock', 'path': 'rock'}]).encode()
    m.u.mem_write(src, g_ok)
    got = m.call(PSYMS['tdp_genres'], a0=src, a1=len(g_ok), a2=out, a3=8)
    expect(got == 2 and _cstr(bytes(m.u.mem_read(out, TD_GENRE_SZ)), 0, 64) == 'Jazz', 'tdp_genres parses valid array')

    g_err = json.dumps({'status': 401, 'subStatus': 11003, 'userMessage': 'Token expired'}).encode()
    m.u.mem_write(src, g_err)
    expect(m.call(PSYMS['tdp_genres'], a0=src, a1=len(g_err), a2=out, a3=8) == 0xffffffff,
           'tdp_genres cleanly rejects 401 error JSON object without crashing')

    # Fav IDs
    fav_json = json.dumps({'TRACK': [101, '202', 303]}).encode()
    m.u.mem_write(src, fav_json)
    got = m.call(PSYMS['tdp_fav_ids'], a0=src, a1=len(fav_json), a2=out, a3=8)
    expect(got == 3 and _cstr(bytes(m.u.mem_read(out + TD_ID, TD_ID)), 0, TD_ID) == '202', 'tdp_fav_ids extracts track IDs')
    for body, want in ((b'{"TRACK":[]}', 0), (b'{"TRACK":"broken"}', 0xffffffff), (b'{"TRACK":null}', 0xffffffff),
                       (b'{"status":503}', 0xffffffff)):
        m.u.mem_write(src, body)
        got = m.call(PSYMS['tdp_fav_ids'], a0=src, a1=len(body), a2=out, a3=8)
        expect(got == want, f'tdp_fav_ids on {body.decode()} returns {want:#x} (got={got:#x})')

    # Search
    sr_json = json.dumps({
        'tracks': {'items': [{'id': 11, 'title': 'Song A', 'artist': {'id': 1, 'name': 'Art A'}, 'album': {'id': 2, 'title': 'Alb A'}}]},
        'albums': {'items': [{'id': 2, 'title': 'Alb A', 'artist': {'id': 1, 'name': 'Art A'}, 'numberOfTracks': 9}]},
        'artists': {'items': [{'id': 1, 'name': 'Art A'}]},
        'playlists': {'items': [{'uuid': 'pl-uuid-1', 'title': 'Mix 1', 'numberOfTracks': 12}]},
    }).encode()
    m.u.mem_write(src, sr_json)
    # Build 4 td_*_t descriptors (8 bytes each: ptr, n) at aux2
    tv, av, arv, pv = REGION + 0x60000, REGION + 0x70000, REGION + 0x80000, REGION + 0x90000
    for idx, ptr in enumerate((tv, av, arv, pv)):
        m.u.mem_write(aux2 + idx * 8, struct.pack('<II', ptr, 0))
    rc = _call_more(m, PSYMS['tdp_search'], a0=src, a1=len(sr_json), a2=aux2, a3=8,
                    more=(aux2 + 8, 8, aux2 + 16, 8, aux2 + 24, 8))
    expect(rc == 0 and all(m.word(aux2 + i * 8 + 4) == 1 for i in range(4)),
           'tdp_search parses tracks, albums, artists, and playlists in one call')


def conf_tests(ctx):
    """Stock-compatible /mnt/data/tidal.conf (0xa44 bytes) and quality sync."""
    expect = ctx.expect
    m = Machine()
    m.u.mem_map(REGION, 0x40000)
    c1, c2 = REGION + 0x100, REGION + 0x2000
    # Populate td_conf_t
    buf = bytearray(TD_CONF_SZ)
    def put(off, s): buf[off:off + len(s)] = s
    put(0, b'Bearer')
    put(12, b'acc-tok-xyz')
    put(12 + TD_TOKEN, b'ref-tok-abc')
    put(12 + TD_TOKEN * 2, b'sess-999')
    struct.pack_into('<I', buf, 12 + TD_TOKEN * 2 + TD_SESSION + 1, 424242)
    put(12 + TD_TOKEN * 2 + TD_SESSION + 5, b'US')
    put(12 + TD_TOKEN * 2 + TD_SESSION + 13, b'alice')
    put(12 + TD_TOKEN * 2 + TD_SESSION + 77, b'alice@example.com')
    m.u.mem_write(c1, bytes(buf))

    expect(m.call(PSYMS['tdn_conf_save'], a0=c1) == 1, 'tdn_conf_save writes /mnt/data/tidal.conf atomically')
    raw = m.fs.get('/mnt/data/tidal.conf', b'')
    expect(len(raw) == 0xa44, f'tidal.conf is exact stock 0xa44 bytes (got {len(raw):#x})')
    expect(_cstr(raw, 0x116, 12) == 'Bearer' and _cstr(raw, 0x122, 64) == 'acc-tok-xyz' and
           _cstr(raw, 0x522, 64) == 'ref-tok-abc' and _cstr(raw, 0x929, 64) == 'sess-999' and
           struct.unpack_from('<I', raw, 0x96c)[0] == 424242 and _cstr(raw, 0x970, 8) == 'US' and
           _cstr(raw, 0x978, 64) == 'alice',
           'tidal.conf fields sit at exact stock offsets')

    expect(m.call(PSYMS['tdn_conf_load'], a0=c2) == 1, 'tdn_conf_load reads back saved tidal.conf')
    got = bytes(m.u.mem_read(c2, TD_CONF_SZ))
    expect(_cstr(got, 12, 64) == 'acc-tok-xyz' and _cstr(got, 12 + TD_TOKEN, 64) == 'ref-tok-abc' and
           struct.unpack_from('<I', got, 12 + TD_TOKEN * 2 + TD_SESSION + 1)[0] == 424242,
           'tdn_conf_load round-trips access_token, refresh_token, and user_id')

    m.call(PSYMS['tdn_conf_clear'])
    expect('/mnt/data/tidal.conf' not in m.fs and m.call(PSYMS['tdn_conf_load'], a0=c2) == 0,
           'tdn_conf_clear removes tidal.conf')

    # Quality sync with [SYSSET] QUALITY
    m.config_vals = {('/mnt/data/config.ini', 'SYSSET', 'QUALITY'): '3'}
    expect(m.call(PSYMS['tdn_quality_load']) == 3 and m.word(pod.DATA['TIDAL_QUALITY_VAL'][0]) == 3,
           'tdn_quality_load reads [SYSSET] QUALITY and mirrors stock global')
    expect(m.call(PSYMS['tdn_quality_save'], a0=1) == 0 and m.word(pod.DATA['TIDAL_QUALITY_VAL'][0]) == 1,
           'tdn_quality_save updates stock global and config.ini')


def net_tests(ctx):
    """OAuth2 device auth (stock rodata credentials), polling, 401 auto-refresh, and HI_RES->LOSSLESS fallback."""
    expect = ctx.expect
    m = Machine()
    m.u.mem_map(REGION, 0x80000)
    sink = REGION + 0x100
    dev = REGION + 0x1000
    conf = REGION + 0x2000
    out_url = REGION + 0x4000
    ref_flag = REGION + 0x5000
    m.u.mem_write(sink, bytes(1024))
    m.u.mem_write(sink + 80, struct.pack('<i', -1))  # sink.file.fd = -1 (reset clears it too)

    seen = []
    api_calls = [0]
    def site(url, opts):
        body = m.read_cstr(opts[10015]) if opts.get(10015) else ''
        seen.append((url, opts.get(10036), body))
        if 'device_authorization' in url:
            return {'code': 200, 'body': json.dumps({
                'deviceCode': 'DCODE', 'userCode': 'QWERT',
                'verificationUriComplete': 'link.tidal.com/QWERT', 'expiresIn': 300, 'interval': 5
            }).encode()}
        if 'oauth2/token' in url:
            if 'device_code=PEND' in body:
                return {'code': 400, 'body': json.dumps({'sub_status': 1002, 'error': 'authorization_pending'}).encode()}
            if 'device_code=EXP' in body:
                return {'code': 400, 'body': json.dumps({'sub_status': 1001, 'error': 'expired_token'}).encode()}
            if 'grant_type=refresh_token' in body:
                return {'code': 200, 'body': json.dumps({'access_token': 'NEW_TOK', 'token_type': 'Bearer'}).encode()}
            return {'code': 200, 'body': json.dumps({
                'access_token': 'TOK1', 'refresh_token': 'REF1', 'token_type': 'Bearer',
                'user': {'userId': 7, 'username': 'bob', 'countryCode': 'US'}
            }).encode()}
        if url.endswith('/sessions'):
            return {'code': 200, 'body': json.dumps({'sessionId': 'SID1', 'userId': 7, 'countryCode': 'US'}).encode()}
        if '/test-401' in url:
            api_calls[0] += 1
            if api_calls[0] == 1:
                return {'code': 401, 'body': b'{"status":401}'}
            return {'code': 200, 'body': b'{"ok":true}'}
        if 'playbackinfopostpaywall' in url:
            if 'audioquality=HI_RES' in url:
                return {'code': 200, 'body': json.dumps({'manifestMimeType': 'application/dash+xml', 'manifest': base64.b64encode(b'<MPD/>').decode()}).encode()}
            bts = base64.b64encode(json.dumps({'urls': ['https://cdn.tidal.com/lossless.flac']}).encode()).decode()
            return {'code': 200, 'body': json.dumps({'manifestMimeType': 'application/vnd.tidal.bts', 'manifest': bts}).encode()}
        return {'code': 404, 'body': b'{}'}
    m.curl_site = site

    # 1. Device auth reads stock client_id from rodata
    rc = m.call(PSYMS['tdn_device_auth'], a0=sink, a1=dev)
    expect(rc == 0 and 'client_id=eNecFdoRPH10vORJ' in (seen[-1][2] or ''),
           'tdn_device_auth posts stock client_id read from demo rodata')

    # 2. Poll pending, expired, then success + session fetch
    expect(m.call(PSYMS['tdn_poll_token'], a0=m.cstr('PEND'), a1=sink, a2=conf) == (0x100000000 - 4),
           'tdn_poll_token maps authorization_pending to TD_PENDING (-4)')
    expect(m.call(PSYMS['tdn_poll_token'], a0=m.cstr('EXP'), a1=sink, a2=conf) == (0x100000000 - 5),
           'tdn_poll_token maps expired_token to TD_EXPIRED (-5)')
    expect(m.call(PSYMS['tdn_poll_token'], a0=m.cstr('DCODE'), a1=sink, a2=conf) == 0,
           'tdn_poll_token succeeds and fetches /v1/sessions')
    raw_c = bytes(m.u.mem_read(conf, TD_CONF_SZ))
    expect(_cstr(raw_c, 12, 32) == 'TOK1' and _cstr(raw_c, 12 + TD_TOKEN * 2, 32) == 'SID1',
           'tdn_poll_token populates access_token and session_id')

    # 3. 401 -> automatic refresh_token -> retry succeeds
    rc = _call_more(m, PSYMS['tdn_api'], a0=conf, a1=0, a2=m.cstr('/test-401'), a3=0, more=(sink, ref_flag))
    raw_c = bytes(m.u.mem_read(conf, TD_CONF_SZ))
    expect(rc == 0 and m.word(ref_flag) == 1 and _cstr(raw_c, 12, 32) == 'NEW_TOK',
           'tdn_api automatically refreshes expired token on HTTP 401 and retries')

    # 4. playbackinfopostpaywall: HI_RES DASH -> automatic LOSSLESS BTS fallback
    rc = _call_more(m, PSYMS['tdn_playback_url'], a0=conf, a1=m.cstr('998877'), a2=3, a3=sink,
                    more=(out_url, TD_URL, ref_flag))
    expect(rc == 0 and m.read_cstr(out_url) == 'https://cdn.tidal.com/lossless.flac',
           'tdn_playback_url falls back from HI_RES DASH to LOSSLESS direct BTS URL')

    # 5. Stock's loader takes three or four channels only: a black and white cover is saved again in colour
    m = R.RM(); m.dirs |= {'/tmp', '/mnt/mmc/.m1plus'}
    sink, saved = m.alloc(1024), {}
    for mode in ('L', 'RGB'):
        b = io.BytesIO(); Image.new(mode, (320, 320)).save(b, 'JPEG', progressive=True)
        m.curl_site = lambda url, opts, body=b.getvalue(): {'code': 200, 'body': body}
        m.u.mem_write(sink, bytes(1024)); m.u.mem_write(sink + 80, struct.pack('<i', -1))
        path = f'/mnt/mmc/.m1plus/{mode}.jpg'
        rc = m.call(PSYMS['tdn_download_cover'], a0=m.cstr('https://resources.tidal.com/images/x/320x320.jpg'), a1=m.cstr(path), a2=sink, count=BIG)
        got = m.fs.get(path, b'')
        with Image.open(io.BytesIO(got)) as im: saved[mode] = (rc, im.mode, im.size, got == b.getvalue())
    expect(saved == {'L': (1, 'RGB', (320, 320), False), 'RGB': (1, 'RGB', (320, 320), True)} and len([p for p in m.fs if p.startswith('/mnt/mmc/.m1plus/')]) == 2,
           f'a greyscale cover is saved in colour, a coloured one as it came ({saved})')


ALBUMS = [('Random Access Memories', 'Daft Punk'), ('Rumours', 'Fleetwood Mac'), ('Abbey Road', 'The Beatles'), ('Kind of Blue', 'Miles Davis')]


def collection(url, albums=ALBUMS, first=0):
    """A server's answer for an account with 14 songs and these albums, newest first, numbered from first."""
    items = []
    if '/favorites/albums' in url:
        items = [{'id': 100 + i, 'title': a, 'artist': {'id': i + 1, 'name': b}, 'cover': COVER_ID % i, 'numberOfTracks': 9, 'duration': 2400} for i, (a, b) in enumerate(albums, first)]
    elif '/favorites/tracks' in url:
        items = [{'id': 900 + i, 'title': f'Song {i}', 'duration': 200, 'artist': {'id': 1, 'name': 'A'}, 'album': {'id': 5, 'title': 'B', 'cover': 'e'}} for i in range(14)]
    else:
        return EMPTY_BODY
    return json.dumps({'totalNumberOfItems': len(items), 'items': [{'item': x} for x in items]}).encode()


COVER_ID = 'c%d-0-0-0-0'


def v2_items(kind, names, first=0):
    """A v2 feed's entries: (title, line under it) of one kind, numbered from first."""
    out = []
    for i, (a, b) in enumerate(names, first):
        art = {'id': 40 + i, 'name': b, 'main': True}
        out.append({'type': kind, 'data': {
            'ALBUM': {'id': 100 + i, 'title': a, 'artists': [art], 'cover': COVER_ID % (i % 8), 'numberOfTracks': 9, 'releaseDate': '2024-05-01'},
            'TRACK': {'id': 900 + i, 'title': a, 'duration': 200, 'artists': [art], 'album': {'id': 300 + i, 'title': a + ' (Album)', 'cover': COVER_ID % (i % 8)}},
            'PLAYLIST': {'uuid': f'pl-{i}', 'title': a, 'type': 'EDITORIAL', 'creator': {'id': 0, 'name': None, 'type': 'TIDAL'}, 'squareImage': COVER_ID % (i % 8), 'numberOfTracks': 40 + i},
            'ARTIST': {'id': 40 + i, 'name': a, 'picture': COVER_ID % (i % 8)},
            'MIX': {'type': 'DAILY_MIX', 'id': f'mx{i}', 'titleTextInfo': {'text': a, 'color': '#FFF'}, 'subtitleTextInfo': {'text': b, 'color': '#FFF'},
                    'mixImages': [{'size': 'SMALL', 'url': f'https://images.tidal.com/im/{i}', 'width': 320, 'height': 320}]}}[kind]})
    return out


def v2_group(kind, title, items, more=True, header=None):
    return {'type': kind, 'moduleId': title.upper(), 'title': title, 'items': items,
            **({'viewAll': f'home/pages/{title.upper().replace(" ", "_")}/view-all?itemId=a%3A1'} if more else {}), **({'header': header} if header else {})}


FOR_YOU = [v2_group('SHORTCUT_LIST', '', [{'type': 'TASK', 'data': {'id': 'x', 'title': 'Set up'}}] + v2_items('ARTIST', [('Yorushika', '')]) + v2_items('PLAYLIST', [('Late Night Jazz', ''), ('Fresh Finds of the Week', '')], 1)
                    + v2_items('ALBUM', [('Plagiarism', 'Yorushika')], 3) + v2_items('MIX', [('My Mix 1', 'Eve')], 4) + v2_items('ALBUM', [('Dream Logic', 'The Long Hours')], 5), more=False),
           v2_group('COMPACT_GRID_CARD', 'Recently played', v2_items('ALBUM', ALBUMS) + v2_items('TRACK', [('Sunny', 'Yorushika')], 6)),
           v2_group('HORIZONTAL_LIST', 'Custom mixes', v2_items('MIX', [(f'My Mix {i}', 'Yorushika, Eve and more') for i in range(1, 9)])),
           v2_group('HORIZONTAL_LIST_WITH_CONTEXT', 'Because you liked', v2_items('ALBUM', ALBUMS * 2), header=v2_items('ALBUM', [('Plagiarism', 'Yorushika')], 3)[0])]
FOR_YOU_2 = [v2_group('HORIZONTAL_LIST', 'Suggested new albums', v2_items('ALBUM', ALBUMS * 3)),
             v2_group('HORIZONTAL_LIST', 'Your history', v2_items('ARTIST', [('Eve', '')], 1) + v2_items('ALBUM', ALBUMS)),
             v2_group('COMPACT_GRID_CARD', 'Tracks for you', v2_items('TRACK', ALBUMS * 2))]
STAFF = [v2_group('HORIZONTAL_LIST', 'Read', [{'type': 'MAGAZINE', 'data': {'id': 1, 'header': 'x'}}]), v2_group('HORIZONTAL_LIST', 'Featured playlists', v2_items('PLAYLIST', [(a, '') for a, _ in ALBUMS])),
         v2_group('HORIZONTAL_LIST', 'Classic albums', v2_items('ALBUM', ALBUMS))]


def v1_page(*modules): return json.dumps({'rows': [{'modules': [m]} for m in modules]}).encode()


def v1_links(names, path='pages/m%d'): return {'type': 'PAGE_LINKS_CLOUD', 'title': '', 'pagedList': {'totalNumberOfItems': len(names), 'items': [{'title': n, 'apiPath': path % i} for i, n in enumerate(names)]}}


MOODS = ['Chill', 'Focus', 'Party', 'Sleep', 'Workout']


def feeds(url, opts=None):
    """TIDAL's own pages and the lists of Discover; None: another address."""
    if '/home/feed/static' in url:
        more = 'cursor=' not in url
        return json.dumps({'uuid': 'u', 'page': {'cursor': 'CURSOR-2' if more else None}, 'items': FOR_YOU if more else FOR_YOU_2}).encode()
    if '/home/feed/editorial' in url: return json.dumps({'uuid': 'u', 'page': {'cursor': None}, 'items': STAFF}).encode()
    if '/pages/moods' in url: return v1_page(v1_links(MOODS))
    if '/pages/genre_decades' in url: return v1_page(v1_links(['2020s', '2010s', '2000s'], 'pages/d%d'))
    if '/pages/m' in url or '/pages/d' in url or '/pages/hires' in url:
        return v1_page({'type': 'PLAYLIST_LIST', 'title': 'Playlists', 'pagedList': {'totalNumberOfItems': 90, 'dataApiPath': 'pages/data/abc', 'items': [x['data'] for x in v2_items('PLAYLIST', ALBUMS)]}},
                       {'type': 'ALBUM_LIST', 'title': 'Albums', 'pagedList': {'totalNumberOfItems': 4, 'items': [x['data'] for x in v2_items('ALBUM', ALBUMS)]}})
    if '/featured/' in url and '/albums' in url: return json.dumps({'items': [x['data'] for x in v2_items('ALBUM', ALBUMS * 2)]}).encode()
    if '/featured/' in url and '/tracks' in url: return json.dumps({'items': [x['data'] for x in v2_items('TRACK', ALBUMS * 2)]}).encode()
    return None


class LVTD(L.LVN):
    def __init__(self, signed_in=False):
        super().__init__(albums=0)
        self.wifi = 4
        self.reuse_heap = self.own_records = True
        if signed_in:
            raw = bytearray(0xa44)
            raw[0x116:0x11c] = b'Bearer'
            raw[0x122:0x126] = b'TOK1'
            raw[0x522:0x526] = b'REF1'
            raw[0x929:0x92d] = b'SID1'
            struct.pack_into('<I', raw, 0x96c, 7)
            raw[0x970:0x972] = b'US'
            raw[0x978:0x97d] = b'alice'
            self.fs['/mnt/data/tidal.conf'] = bytes(raw)
        for p in os.listdir(XX):
            if p.startswith(('ah_nav_', 'pod_nav_', 'pod_ic_', 'pod_es_', 'pod_sb_', 'nd_st_', 'td_tab_', 'sg_', 'wf_spin', 'pod_check', 'pod_chev', 'p_default')) and p.endswith('.png'):
                with Image.open(os.path.join(XX, p)) as im:
                    self.images.setdefault(p[:-4], (*im.size, im.convert('RGBA').tobytes()))

    def fetched(self, i, side, px):
        """The cover of album i has been fetched."""
        path = cover_file(COVER_ID % i)
        self.present |= {path, os.path.dirname(path)}; self.fs[path] = b'jpg'; self.images['file://' + path] = (side, side, px)


def row_io_tests(ctx):
    """Painting a track must leave card and network queries to the source refresh."""
    m = LVTD(signed_in=True)
    m.wifi = 0
    m.call(PSYMS['tda_quality_set'], a0=2, count=BIG)
    m.listing['/mnt/mmc/.m1plus/tidal/cache'] = [('91_q2.flac', 8)]
    src, row = PSYMS['lib_td'], m.alloc(20)
    def check(tid, offline):
        rec = _rec_at(m, 'td://' + tid, meta='t\t30\t\t\t\t0')
        m.call(m.word(src + 24), a0=src, a1=rec, a2=row, count=BIG)
        io = [c for c in m.calls if c[0] in ('statfs', 'open', 'opendir', 'access', 'read', 'get_wifisignal')]
        ctx.expect(not io and m.word(row + 16) == offline, f'row {tid} offline={offline} from memory ({io})')
    m.call(m.word(src + 32), a0=src, count=BIG)
    check('91', 0)
    check('92', 1)
    m.wifi = 4
    m.call(m.word(src + 32), a0=src, count=BIG)
    check('92', 0)


def info_utf8_tests(ctx):
    """A hard cut in an unspaced biography must not split a multibyte character."""
    m = LVTD(signed_in=True)
    body = 'A' + '音楽' * 300
    m.curl_site = lambda url, opts: {'code': 200, 'body': json.dumps({'text': body}, ensure_ascii=False).encode()}
    m.thread = None
    m.call(PSYMS['tda_fetch_artist_bio'], a0=m.cstr('9'), count=BIG)
    _drain(m)
    _call_more(m, PSYMS['lvtd_info_open'], a0=0, a1=m.cstr('9'), a2=m.cstr('Artist'), a3=m.cstr(''), more=(m.cstr(''),))
    m.settle()
    item, parts = m.alloc(128), []
    for i in range(1, 32):
        m.setword(item + 8, 0)  # lvc_item.sub
        m.call(PSYMS['lvti_item'], a0=i, a1=item, count=BIG)
        sub = m.word(item + 8)
        if not sub: break
        parts.append(utf8(m.read_cstr(sub)))
    ctx.expect(len(parts) > 1 and ''.join(parts) == body, f'Artist Info preserves UTF-8 across chunks ({[len(p) for p in parts]})')
    m.destroy()


def ui_tests(ctx):
    """LVGL TIDAL Root (signed out & signed in), QR Sign-In, and Account pages open and render cleanly."""
    expect = ctx.expect
    # Signed-out root
    m = LVTD(signed_in=False)
    expect(m.call(PSYMS['lvtd_root_open'], count=BIG) == 0, 'lvtd_root_open succeeds when signed out')
    shelf = cdefs.defines(os.path.join(ROOT, 'patch', 'lvpage.h'), ['LVC_SHELF_MAX', 'LVC_SHELF_SIDE'])
    pixels = (shelf['LVC_SHELF_MAX'] + 1) * shelf['LVC_SHELF_SIDE'] ** 2 * 4
    expect(not any(c[:2] == ('calloc', pixels) for c in m.calls), 'signed-out home allocates no shelf covers')
    m.call(PSYMS['lvh_back'], count=BIG)

    # Failed sync (e.g. non-subscribed account HTTP 403): Songs must NOT re-trigger an infinite sync loop
    m_fail = LVTD(signed_in=True)
    sync_hits = [0]
    def fail_site(url, opts):
        sync_hits[0] += 1
        return {'code': 403, 'body': b'{"status":403,"userMessage":"Subscription required"}'}
    m_fail.curl_site = fail_site
    m_fail.thread = None
    expect(m_fail.call(PSYMS['tda_sync'], count=BIG) == 0, 'tda_sync enqueues sync job')
    if m_fail.thread:
        fn, arg = m_fail.thread
        m_fail.thread = None
        m_fail.call(fn, a0=arg, count=BIG)
    expect(m_fail.call(PSYMS['tda_state'], a0=0, a1=m_fail.cstr(''), a2=0, count=BIG) == 3,
           'failed sync lands in TD_ST_FAIL (3)')
    hits_before = sync_hits[0]
    lib_td = PSYMS['lib_td']
    list_fn = m_fail.word(lib_td + 4)
    state_fn = m_fail.word(lib_td + 56)
    m_fail.call(list_fn, a0=lib_td, a1=2, a2=0, count=BIG)  # LS_SONGS = 2
    st_after = m_fail.call(state_fn, a0=lib_td, a1=2, a2=0, count=BIG)
    expect(m_fail.thread is None and sync_hits[0] == hits_before and st_after == 2,
           f'LS_SONGS after failed sync does not loop (state={st_after}, hits={sync_hits[0]}/{hits_before})')

    # Account page
    m2b = LVTD(signed_in=True)
    expect(m2b.call(PSYMS['lvtd_account_open'], count=BIG) == 0, 'lvtd_account_open opens Account')
    m2b.call(PSYMS['lvh_back'], count=BIG)

    # Get Info of a track whose cover is still on its way: it shows once it is there
    m4 = LVTD(signed_in=True)
    m4.thread = None
    rec = _rec_at(m4, 'td://900', meta=f't\t200\t{COVER_ID % 0}\t5\t6\t0', title='Slow')
    expect(m4.call(PSYMS['lvsonginfo_open'], a0=rec, count=BIG) == 0, 'Get Info opens on a TIDAL track')
    m4.settle(); bare = m4.frame()
    m4.fetched(0, 8, bytes((200, 40, 40, 255)) * 64)
    m4.us += 600_000; m4.tick(4)
    expect(m4.frame() != bare, 'its cover shows as soon as it was fetched')
    m4.destroy()

    # QR Sign-In page
    m3 = LVTD(signed_in=False)
    m3.curl_site = lambda url, opts: {'code': 200, 'body': json.dumps({
        'deviceCode': 'D1', 'userCode': 'ABCDE', 'verificationUriComplete': 'link.tidal.com/ABCDE', 'expiresIn': 300, 'interval': 5
    }).encode()}
    expect(m3.call(PSYMS['lvtd_auth_open'], count=BIG) == 0, 'lvtd_auth_open opens QR Sign-In')
    m3.call(PSYMS['lvh_back'], count=BIG)


HOME_TOP = 50                       # the first row: the home opens with its title in the navbar
TAB_X, TAB_Y = (104, 160, 216), 420  # the bar's tabs: For You, Discover, Collection
CHIP_MOODS = (130, HOME_TOP + 27)   # with the build's fonts (tools/preview/preview_tidal.py)
HOME_TILES = HOME_TOP + 10          # Collection: five tiles, two a line
HOME_SHELF = HOME_TILES + 174 + 12  # its Recent Activity / Recently Added shelf
TD_K_SYNC, TD_K_FEED, TD_ST_LOAD = 0, 18, 1
TD_EX_MORE_MIXES = 13
LS_DOWNLOADED, LS_DOWNLOADING = 5, 11
TD_EX_WHOLE = 0x100
SG_HEAD_Y = 50 + 52 + 14            # the first heading of a list under its large title


def pixel(m, x, y): return tuple(m.frame()[(y * 320 + x) * 4:][:3])


def drag(m, x0, y0, x1, y1, n=8, hold=0):
    m.point('down', x0, y0); m.tick(2)
    for k in range(1, n + 1): m.point('move', x0 + (x1 - x0) * k // n, y0 + (y1 - y0) * k // n); m.tick()
    if hold: m.us += hold; m.tick(4)
    m.point('up', x1, y1); m.tick()


def open_home(expect, site, covers=True, tab=2, wifi=4):
    """TIDAL's home on one of its views, the collection as a rule."""
    m = LVTD(signed_in=True); m.wifi = wifi
    m.curl_site = site; m.thread = None
    for i in range(8 if covers else 0): m.fetched(i, 8, bytes((20 * i + 30, 90, 200 - 20 * i, 255)) * 64)
    expect(m.call(PSYMS['lvtd_root_open'], count=BIG) == 0, 'home opens')
    arrive(m)
    if tab: m.tap_at(TAB_X[tab], TAB_Y); arrive(m)
    return m


def chip(m, k):
    """The middle of Discover's chip k, as wide as this font makes it: Genres, Moods, Decades, New ..."""
    y, runs = HOME_TOP + 27, []
    for x in range(320):
        if pixel(m, x, y) == (0, 0, 0): continue
        if runs and runs[-1][1] == x - 1: runs[-1][1] = x
        else: runs.append([x, x])
    return sum(runs[k]) // 2, y


def arrive(m):
    """What the page asked for comes in, and is drawn."""
    m.settle(); _drain(m); m.us += 600_000; m.tick(30); m.settle()


def home_tests(ctx):
    """The home's collection: the shelf of new albums scrolls sideways by itself, its covers and the tiles open what they
    show, and a finger that stops something opens nothing."""
    expect = ctx.expect
    asked, albums, first = [], [ALBUMS * 2], [0]
    def site(url, opts):
        asked.append(url)
        return {'code': 200, 'body': collection(url, albums[0], first[0])}
    def up(albums_now=True): return open_home(expect, site, albums_now)
    row = HOME_SHELF + 28 + 30   # (above the bar)
    m = up()
    expect(pixel(m, 60, row)[0] in range(28, 33) and pixel(m, 180, row)[0] in range(48, 53), f'covers stand on the shelf ({pixel(m, 60, row)}, {pixel(m, 180, row)})')
    tile = pixel(m, 80, HOME_TILES + 5)
    expect(sum(max(pixel(m, x, y)) > 30 for y in range(96, HOME_TILES - 2) for x in range(0, 200)) == 0, 'with all well there is no status line')
    drag(m, 260, row, 144, row, hold=200_000); m.settle()
    expect(pixel(m, 60, row)[0] in range(48, 53) and pixel(m, 80, HOME_TILES + 5) == tile, f'a drag across moves the covers alone ({pixel(m, 60, row)})')
    for k in (0, 1, 2): m.tap_at(TAB_X[k], TAB_Y); m.settle()
    m.tick(30)
    expect(pixel(m, 60, row)[0] in range(48, 53), 'Collection restores its scrolled cover after the other views')
    m.calls = []; asked.clear()
    m.tap_at(60, row); m.settle(); _drain(m)
    expect(any('/albums/101/' in u for u in asked), f'a tap opens the album under the finger ({asked})')
    m.destroy()

    m = up()
    drag(m, 160, row, 160, row - 40, hold=200_000); m.settle()
    expect(pixel(m, 60, row - 40)[0] in range(28, 33) and pixel(m, 60, HOME_TILES + 60 - 40 + 5) == tile, 'a drag down on a cover scrolls the page')
    m.calls = []
    drag(m, 300, row - 40, 40, row - 40, n=3); before = m.frame(); m.tick(3)
    expect(m.frame() != before, 'a flick goes on')
    names = [c[0] for c in m.tap_at(100, row - 40)]; m.settle()
    expect('window_open' not in names, f'the finger that stops it opens nothing ({names})')
    drag(m, 60, 200, 60, 290, n=3)
    names = [c[0] for c in m.tap_at(60, HOME_TILES + 27)]; m.settle()
    expect('window_open' not in names, f'nor does the one that stops the page, on a tile ({names})')
    m.destroy()

    # Every tile (Playlists, Albums, Tracks, Artists, Downloads) and the shelf's heading open a page
    for x, y in [(80, HOME_SHELF + 12)] + [(80 + 153 * (i % 2), HOME_TILES + 27 + 60 * (i // 2)) for i in range(5)]:
        m = up(); asked.clear()
        names = [c[0] for c in m.tap_at(x, y)]
        expect('window_open' in names, f'({x}, {y}) opens its page ({names})')
        m.settle(); _drain(m)
        m.destroy()
    m = up(); names = [c[0] for c in m.tap_at(233, HOME_TILES + 147)]
    expect('window_open' not in names, f'the place beside the last tile is empty ({names})')
    m.destroy()

    # Covers still on their way: asked for again, drawn when they are there
    m = up(albums_now=False)
    bare = pixel(m, 60, row)
    for i in range(8): m.fetched(i, 8, bytes((20 * i + 30, 90, 200 - 20 * i, 255)) * 64)
    m.us += 300_000; m.tick(30)
    expect(bare != pixel(m, 60, row) and pixel(m, 60, row)[0] in range(28, 33), f'a late cover replaces the empty one ({bare}, {pixel(m, 60, row)})')
    # A new album comes first: the others keep their covers, moved, with none of them drawn as a placeholder on the way
    albums[0] = [('Brand New', 'X')] + ALBUMS * 2
    first[0] = -1
    m.call(PSYMS['tda_sync'], count=BIG); _drain(m); m.us += 600_000; m.tick()
    seen = []
    for _ in range(12): seen.append(pixel(m, 180, row)[0]); m.tick()
    expect(pixel(m, 180, row)[0] in range(28, 33) and set(seen) <= set(range(28, 33)) | {seen[0]}, f'an album a sync leaves in place keeps its cover ({seen})')
    # The next sync has no albums: the shelf disappears cleanly below the tiles
    albums[0] = []
    m.call(PSYMS['tda_sync'], count=BIG); _drain(m); m.us += 600_000; m.tick(4); m.settle()
    expect(pixel(m, 60, row) == (0, 0, 0), f'without albums the shelf goes away ({pixel(m, 60, row)})')
    # and stays hidden during a sync: no shelf that comes for placeholders and goes again
    m.call(PSYMS['tda_sync'], count=BIG); m.us += 600_000; m.tick(4)
    again = pixel(m, 60, row), m.call(PSYMS['tda_state'], a0=TD_K_SYNC, a1=m.cstr(''), a2=0, count=BIG); m.destroy()
    expect(again == ((0, 0, 0), TD_ST_LOAD), f'nor does a sync bring one up ({again})')


def tabs_tests(ctx):
    """The bar of the home: three views, each at its own place; it leaves on the way down and is back on the way up."""
    expect = ctx.expect
    asked = []
    def site(url, opts):
        asked.append(url)
        return {'code': 200, 'body': feeds(url) or collection(url, ALBUMS * 2)}
    m = open_home(expect, site, tab=0)
    at = lambda: m.call(PSYMS['lvc_off'], count=1000)
    expect(all(f'td_tab_{n}' in m.images for n in ('foryou', 'discover', 'collection')), 'the glyphs of the bar are in the package')
    expect(all(f'pod_ic_td_{n}' in m.images for n in ('playlists', 'albums', 'tracks', 'artists', 'downloads')), 'and those of the tiles')
    drag(m, 160, 150, 160, 260, hold=200_000); m.settle(); large = at()
    m.call(PSYMS['lvc_scroll_to'], a0=O['SG_TITLE_H'], count=BIG); m.settle()
    expect(large == 0, f'a pull down has the large title ({large})')
    first = [any('/home/feed/static' in u for u in asked), any('/home/feed/editorial' in u or '/featured/' in u for u in asked)]
    expect(first == [True, False], f'with Wi-Fi the home opens on For You, and asks for Discover only when it is opened ({first})')
    v2 = [u for u in asked if '/home/feed/static' in u]
    expect(len(v2) == 2 and '&cursor=CURSOR-2' in v2[1] and all(k in v2[0] for k in ('countryCode=US', 'locale=en_US', 'platform=WEB', 'deviceType=BROWSER')), f'all pages of it are read ({v2})')
    drag(m, 160, 350, 160, 150, hold=200_000); m.settle(); down = at()
    calls = [c[0] for c in m.tap_at(TAB_X[1], TAB_Y)]; m.settle()
    expect(down > 150 and not any('/featured/' in u for u in asked), f'on the way down the bar leaves: a tap there is the page\'s ({down}, {calls})')
    m.destroy()

    m = open_home(expect, site, tab=0)
    drag(m, 160, 350, 160, 150, hold=200_000); m.settle()
    drag(m, 160, 200, 160, 230, hold=200_000); m.settle(); back = at()
    asked.clear(); m.tap_at(TAB_X[1], TAB_Y); arrive(m)
    expect(back > 60 and any('/featured/new/albums' in u for u in asked) and not any('/home/feed/editorial' in u for u in asked), f'a little scroll up brings it back, and Discover asks for what is in view alone ({back}, {asked})')
    expect(at() == O['SG_TITLE_H'], f'a view opens at its top, the title in the navbar ({at()})')
    m.tap_at(TAB_X[2], TAB_Y); m.settle(); m.tap_at(TAB_X[0], TAB_Y); m.settle()
    expect(at() == back, f'and a view gone back to is where it was left ({at()}, {back})')
    m.tap_at(TAB_X[0], TAB_Y); m.settle(); m.tick(60)
    expect(at() == 0, f'a tap on the tab shown goes to the top ({at()})')
    # A finger that leaves the tab, or slides, switches nothing
    asked.clear()
    m.point('down', TAB_X[2], TAB_Y); m.tick(2); m.point('move', TAB_X[2] - 100, TAB_Y); m.tick(2); m.point('up', TAB_X[2] - 100, TAB_Y); m.settle()
    same = m.frame(); m.tap_at(TAB_X[0], TAB_Y); m.settle()
    expect(m.frame() == same, 'a finger that slides off its tab switches nothing')
    m.destroy()

    # Without Wi-Fi: the collection, and it stays as the Wi-Fi comes back, while For You is fetched for later
    m = open_home(expect, site, tab=0, wifi=0)
    asked.clear()
    tile = pixel(m, 80, HOME_TILES + 16 + 5)
    m.wifi = 4; m.us += 600_000; m.tick(4); arrive(m); m.us += 600_000; m.tick(4); m.settle()
    expect(tile == pixel(m, 80, HOME_TILES + 5) != (0, 0, 0), f'without Wi-Fi the home opens on the collection, and stays there ({tile})')
    expect(any('/home/feed/static' in u for u in asked), f'For You is read as the Wi-Fi is back ({asked})')
    m.destroy()
    m = open_home(expect, site, tab=0, wifi=0)
    m.tap_at(TAB_X[0], TAB_Y); m.settle()
    note = sum(max(pixel(m, x, y)) > 90 for x in range(60, 260) for y in range(58, 108))
    expect(note > 60, f'For You says why it is empty ({note})')
    m.destroy()

    # Glass blur: scrolling & bar hide/show use 2x2 blur (never full-res lv_draw_sw_blur); stationary bar reuses cache
    m = open_home(expect, site, tab=0)
    m.call(PSYMS['lvc_scroll_to'], a0=0, count=BIG); m.settle()
    m.watch[PSYMS['lvu_blur_2x']] = 'lvu_blur_2x'
    m.watch[PSYMS['lv_draw_sw_blur']] = 'lv_draw_sw_blur'
    def step_count(n):
        c2 = cf = 0
        areas = []
        for _ in range(n):
            m.tick(1)
            areas.extend(a for a in m.areas if a is not None)
            c2 += sum(1 for c in m.calls if c[0] == 'lvu_blur_2x')
            cf += sum(1 for c in m.calls if c[0] == 'lv_draw_sw_blur')
        return c2, cf, areas
    # Stationary tab press/release at off=0 uses cached glass with zero blur on EVERY frame
    m.point('down', TAB_X[0], TAB_Y)
    p2a, pfa, pa1 = step_count(3)
    m.point('up', TAB_X[0], TAB_Y)
    p2b, pfb, pa2 = step_count(6)
    press_blurs, press_full, press_areas = p2a + p2b, pfa + pfb, pa1 + pa2
    expect(press_blurs == 0 and press_full == 0 and press_areas and all(a[1] >= O['MB_Y'] for a in press_areas),
           f'stationary tab press/release blits cached glass without blur (2x={press_blurs}, full={press_full}, areas={press_areas[:3]})')
    # Switching tabs blurs the new tab once, then pill slide frames blit cached glass with zero blur
    m.tap_at(TAB_X[2], TAB_Y); m.tick(1)   # frame 1 redraws Collection and captures cache
    pill_blurs, pill_full, pill_areas = step_count(10)
    expect(pill_blurs == 0 and pill_full == 0 and pill_areas and all(a[1] >= O['MB_Y'] for a in pill_areas),
           f'stationary tab pill slide blits cached glass without blur (2x={pill_blurs}, full={pill_full}, areas={pill_areas[:3]})')
    m.tap_at(TAB_X[0], TAB_Y); m.settle()
    # Sliding the bar away and returning to the exact previous scroll offset must NOT reuse an uncomposited blur buffer
    m.call(PSYMS['lvc_scroll_to'], a0=O['SG_TITLE_H'], count=BIG); m.settle()
    m.call(PSYMS['lvc_scroll_to'], a0=130, count=BIG); m.tick(2)   # starts sliding bar down (tb.pos > 0 -> overwrites tb.buf)
    m.call(PSYMS['lvc_scroll_to'], a0=O['SG_TITLE_H'], count=BIG); m.settle()  # returns to SG_TITLE_H as bar slides back to tb.pos=0
    returned = m.frame()
    m.call(PSYMS['lvc_redraw'], count=BIG); m.tick(2)
    expect(returned == m.frame(), 'sliding tab bar out and back to same offset keeps composited glass (not raw blur)')
    # Scrolling down (hiding bar) and back up (bringing bar back) uses lvu_blur_2x and never lv_draw_sw_blur
    scroll_2x = scroll_full = 0
    m.point('down', 160, 350); m.tick(1)
    for y in (310, 260, 210, 160):
        m.point('move', 160, y)
        c2, cf, _ = step_count(1); scroll_2x += c2; scroll_full += cf
    m.point('up', 160, 160)
    c2, cf, _ = step_count(25); scroll_2x += c2; scroll_full += cf
    m.point('down', 160, 200); m.tick(1)
    for y in (225, 250, 275):
        m.point('move', 160, y)
        c2, cf, _ = step_count(1); scroll_2x += c2; scroll_full += cf
    m.point('up', 160, 275)
    c2, cf, _ = step_count(25); scroll_2x += c2; scroll_full += cf
    expect(scroll_2x > 0 and scroll_full == 0,
           f'TIDAL scroll and tab bar slide use lvu_blur_2x with zero full-res blur (2x={scroll_2x}, full={scroll_full})')
    # Live relight to Light mode (reloading palette from BG_FILE + lvh_relight at rest) rebuilds and caches Light glass
    m.settle()
    expect(m.call(PSYMS['pal_light'], count=1000) == 0, 'starts in Dark mode before relight')
    dark_px = pixel(m, TAB_X[1], 402)
    m.fs[sibling('lvextra_pages').BG_FILE] = b'2\n'
    m.setword(PSYMS['pal'], 0)
    expect(m.call(PSYMS['pal_light'], count=10000) == 1, 'palette switched to Light mode')
    m.call(PSYMS['lvh_relight'], count=BIG)
    relight_2x, relight_full, _ = step_count(2)
    light_px = pixel(m, TAB_X[1], 402)
    m.call(PSYMS['lvc_scroll_to'], a0=0, count=BIG); m.settle()
    m.point('down', TAB_X[0], TAB_Y)
    la, lfa, _ = step_count(2)
    m.point('up', TAB_X[0], TAB_Y)
    lb, lfb, _ = step_count(4)
    light_hit_2x, light_hit_full = la + lb, lfa + lfb
    expect(relight_2x > 0 and relight_full == 0 and light_hit_2x == 0 and light_hit_full == 0 and
           min(light_px) > 180 and max(dark_px) < 100,
           f'Light relight rebuilds and caches Light tab glass via lvu_blur_2x (2x={relight_2x}, full={relight_full}, hit={light_hit_2x}/{light_hit_full}, dark={dark_px}, light={light_px})')
    tab_buf_sz = (176 * 44 + 2 * 88 * 22) * 4
    expect(tab_buf_sz in m.owned.values(), 'tab glass buffer is allocated while TIDAL home is open')
    m.destroy()
    expect(tab_buf_sz not in m.owned.values(), f'closing TIDAL home frees tab glass buffer ({list(m.owned.values())})')


def views_tests(ctx):
    """For You and Discover: what a tile, a shelf, its heading, a chip and a link open."""
    expect = ctx.expect
    asked = []
    def site(url, opts):
        asked.append(url)
        if '/view-all' in url: return {'code': 200, 'body': json.dumps({'title': 'x', 'items': v2_items('ALBUM', ALBUMS)}).encode()}
        return {'code': 200, 'body': feeds(url) or collection(url, ALBUMS * 2)}
    def opens(tab, x, y, what):
        m = open_home(expect, site, tab=tab)
        if tab == 1 and x < 0: x, y = chip(m, -x)
        asked.clear()
        names = [c[0] for c in m.tap_at(x, y)]; m.top_main = m.windows['m1plus_lvgl']; arrive(m)
        expect('window_open' in names and any(what in u for u in asked), f'{what} ({names}, {asked[:4]})')
        return m
    T = HOME_TOP + 10
    for x, y, what in ((60, T + 24, '/artists/40/'), (220, T + 24, '/playlists/pl-1/'), (220, T + 78, '/albums/103/'), (60, T + 132, '/mixes/mx4/')):
        opens(0, x, y, what).destroy()
    HEAD = T + 3 * 54 - 6 + 12   # Recently played
    opens(0, 60, HEAD + 80, '/albums/100/').destroy()
    opens(0, 100, HEAD + 12, 'v2/home/pages/RECENTLY_PLAYED/view-all?itemId=a%3A1&countryCode=US').destroy()
    m = opens(1, 60, T + 34 + 12 + 80, '/albums/100/'); m.destroy()
    m = opens(1, -1, 0, '/pages/moods')
    asked.clear(); m.tap_at(100, 150); arrive(m)
    expect(any('/pages/m1?' in u for u in asked), f'a mood is a page of its own ({asked})')
    asked.clear(); m.tap_at(100, 60 + 12); m.settle(); _drain(m)
    expect(any('/pages/data/abc?' in u for u in asked), f'whose heading opens all of a group ({asked})')
    m.destroy()
    m = opens(1, -1, 0, '/pages/moods'); links = m.frame()
    m.tap_at(100, 150); arrive(m); m.tap_at(30, 25); m.settle(); m.tick(30); m.settle()
    expect(m.frame() == links, 'Back from a mood is the list of moods')
    m.destroy()


def feed_tests(ctx):
    """TIDAL's own pages: v2's groups and pages, v1's rows, and v1's For You where v2 has nothing."""
    expect = ctx.expect
    m = LVTD(signed_in=True); m.thread = None
    asked, bad = [], [()]
    def site(url, opts):
        node, lines = opts.get(10023) or 0, []   # CURLOPT_HTTPHEADER: {char *data; next}
        while node: lines.append(m.read_cstr(m.word(node))); node = m.word(node + 4)
        asked.append((url, lines))
        if any(b in url for b in bad[0]): return {'code': 404, 'body': b'{}'}
        if '/pages/for_you' in url: return {'code': 200, 'body': v1_page({'type': 'ALBUM_LIST', 'title': 'New for you', 'pagedList': {'totalNumberOfItems': 4, 'items': [x['data'] for x in v2_items('ALBUM', ALBUMS)]}})}
        return {'code': 200, 'body': feeds(url) or EMPTY_BODY}
    m.curl_site = site
    PATH = cdefs.defines(os.path.join(ROOT, 'patch', 'tdapi.h'), ('TD_PATH',))['TD_PATH']
    LOOK = 2 * TD_TEXT + TD_COVER + PATH   # td_group_t.look
    def read(key):
        d = m.alloc(64)
        m.call(PSYMS['tda_fetch_feed'], a0=m.cstr(key), count=BIG); _drain(m)
        n = m.call(PSYMS['tda_feed'], a0=m.cstr(key), a1=d, count=BIG)
        group, item, kind = m.word(d), m.word(d + 4), m.word(d + 8)
        out = []
        for i in range(n):
            g = group + i * (LOOK + 6)
            title, about, more = m.read_cstr(g), m.read_cstr(g + TD_TEXT), m.read_cstr(g + 2 * TD_TEXT + TD_COVER)
            look, _, first, cnt = struct.unpack('<BBhh', m.u.mem_read(g + LOOK, 6))
            names = [] if look == 2 else [m.read_cstr(item + (first + k) * TD_ALBUM_SZ + TD_ID) for k in range(cnt)]
            out.append((title, about, more, look, cnt, names, list(m.u.mem_read(kind + first, cnt)) if look != 2 else []))
        m.call(PSYMS['tda_free_feed'], a0=d, count=BIG)
        return out
    fy = read('for_you')
    expect([g[0] for g in fy] == ['', 'Recently played', 'Custom mixes', 'Because you liked', 'Suggested new albums', 'Your history', 'Tracks for you'], f"For You's groups in TIDAL's order, over its pages ({[g[0] for g in fy]})")
    expect(fy[0][3] == 1 and fy[0][5] == ['Yorushika', 'Late Night Jazz', 'Fresh Finds of the Week', 'Plagiarism', 'My Mix 1', 'Dream Logic'] and fy[0][6] == [2, 1, 1, 0, 3, 0], f'its shortcuts are tiles, without the task ({fy[0]})')
    expect(fy[1][5][-1] == 'Sunny (Album)' and fy[1][2].startswith('v2/home/pages/RECENTLY_PLAYED/'), f'a track among albums stands for its album ({fy[1]})')
    expect(fy[3][1] == 'Plagiarism' and fy[2][6] == [3] * 8, f'a group knows what it goes on from ({fy[3][:2]})')
    expect(fy[5][2] == '' and fy[6][3] == 2 and fy[6][4] == 8, f'a mixed group has no list of its own; songs are songs ({fy[5][2]!r}, {fy[6][3:5]})')
    heads = [h for u, h in asked if '/v2/home/feed/' in u]
    expect(heads and all(any(x.lower().startswith('x-tidal-client-version:') for x in h) for h in heads), f'v2 wants its version header ({heads})')
    expect([g[0] for g in read('staff')] == ['Featured playlists', 'Classic albums'], 'a group with nothing the player can show is left out')
    md = read('pages/moods')
    expect(len(md) == 1 and md[0][3] == 3 and md[0][5] == MOODS, f'links are links ({md})')
    page = read('pages/m1')
    expect([(g[0], g[2]) for g in page] == [('Playlists', 'pages/data/abc'), ('Albums', '')], f'a v1 group has more only where there is more ({page})')
    # The second page fails: the first stays, and it is read again; v2 gone: v1's page
    m = LVTD(signed_in=True); m.thread = None; m.curl_site = site
    bad[0] = ('cursor=',)
    part = read('for_you')
    expect([g[0] for g in part] == [g[0] for g in fy[:4]] and m.call(PSYMS['tda_state'], a0=TD_K_FEED, a1=m.cstr('for_you'), a2=0, count=BIG) == 3, f'half a feed is shown, and asked for again ({[g[0] for g in part]})')
    m = LVTD(signed_in=True); m.thread = None; m.curl_site = site
    bad[0] = ('/v2/',)
    v1 = read('for_you')
    expect([g[0] for g in v1] == ['New for you'], f"without v2, v1's For You ({v1})")


def photo_tests(ctx):
    """An artist of a feed without a picture: v1's artist has it, and one that has none there is asked for once."""
    expect = ctx.expect
    for has in (True, False):
        asked = []
        def site(url, opts):
            asked.append(url)
            if '/home/feed/static' in url:
                items = v2_items('ARTIST', [('Yorushika', '')]) + v2_items('PLAYLIST', [('Late Night Jazz', '')], 1)
                items[0]['data']['picture'] = None
                return {'code': 200, 'body': json.dumps({'uuid': 'u', 'page': {'cursor': None}, 'items': [v2_group('SHORTCUT_LIST', '', items, more=False)]}).encode()}
            if '/artists/40?' in url: return {'code': 200, 'body': json.dumps({'id': 40, 'name': 'Yorushika', 'picture': COVER_ID % 7 if has else None}).encode()}
            if 'resources.tidal.com' in url: return {'code': 200, 'body': b'\xff\xd8\xff\xe0' + b'J' * 200}
            return {'code': 200, 'body': collection(url, ALBUMS * 2)}
        m = open_home(expect, site, tab=0)
        m.images['file://' + cover_file('r-40')] = (8, 8, bytes((200, 60, 30, 255)) * 64)
        for _ in range(6): m.us += 3_000_000; arrive(m)
        n, shown = sum('/artists/40?' in u for u in asked), pixel(m, 30, HOME_TOP + 34)
        expect(n == 1, f'its artist is asked for once ({has}, {n})')
        expect((shown == (200, 60, 30)) == has and (cover_file('r-40') in m.fs) == has, f'its photo is shown, or the placeholder stays ({has}, {shown})')
        m.destroy()


def cover_way_tests(ctx):
    """A tapped picture becomes the head of the page it opens, and Back takes it to its place, under the bar and all."""
    expect = ctx.expect
    def site(url, opts):
        if '/toptracks' in url: return {'code': 200, 'body': json.dumps({'items': [{'id': 700, 'title': 'Song', 'duration': 200, 'artist': {'id': 40, 'name': 'Yorushika'}, 'album': {'id': 5, 'title': 'B', 'cover': COVER_ID % 1}}]}).encode()}
        if '/artists/40/albums' in url and 'filter=' not in url: return {'code': 200, 'body': json.dumps({'items': [{'id': 100 + i, 'title': f'LP {i}', 'artist': {'id': 40, 'name': 'Yorushika'}, 'cover': COVER_ID % (i + 2), 'numberOfTracks': 9, 'releaseDate': '2024-05-01'} for i in range(3)]}).encode()}
        return {'code': 200, 'body': feeds(url) or collection(url, ALBUMS * 2)}
    wins = []
    def go(m, x, y):
        """Taps; 1: a page came out of a picture."""
        m.windows['m1plus_lvgl'] = 0x24310000 + 0x10000 * len(wins)
        opened = 'window_open' in [c[0] for c in m.tap_at(x, y)]
        if opened: wins.append(m.windows['m1plus_lvgl']); m.top_main = wins[-1]
        return opened and m.call(PSYMS['lvu_morphed'], count=BIG)
    def rest(m): arrive(m); m.us += 3_000_000; m.tick(60); m.settle(); return m.frame()
    def back(m):
        """The frames from a tap on Back until the page leaves."""
        way, calls = [], [c[0] for c in m.tap_at(30, 25)]
        for _ in range(60):
            if 'navigator_back' in calls: break
            way.append(m.frame()); m.tick(us=16667); calls = [c[0] for c in m.calls]
        way.append(m.frame())
        fn, arg = m.bound[(wins.pop(), O['EVT_DESTROY'])]
        m.call(fn, a0=arg, a1=0, count=BIG); m.top_main = wins[-1]
        return way
    def off(a, b): return sum(any(abs(p - q) > 24 for p, q in zip(a[i:i + 3], b[i:i + 3])) for i in range(0, len(a), 4) if a[i:i + 4] != b[i:i + 4])
    T = HOME_TOP + 10
    HEAD = T + 3 * 54 - 6 + 12   # Recently played
    for light in (False, True):
        for x, y, what in ((60, T + 24, 'an artist'), (220, T + 24, 'a playlist'), (220, T + 78, 'an album'), (60, T + 132, 'a mix'), (60, HEAD + 80, 'an album half under the bar')):
            m = LVTD(signed_in=True); m.wifi = 4; m.curl_site = site; m.thread = None; wins[:] = [L.WIN]
            if light: m.fs[sibling('lvextra_pages').BG_FILE] = b'2\n'
            for i in range(8): m.fetched(i, 8, bytes((20 * i + 30, 90, 200 - 20 * i, 255)) * 64)
            m.call(PSYMS['lvtd_root_open'], count=BIG); was = rest(m)
            grew = go(m, x, y)
            if what == 'a playlist':   # (its head is over the tile all the way)
                seen = [pixel(m, 186, T + 24)] + [(m.tick(us=16667), pixel(m, 186, T + 24))[1] for _ in range(12)]
                expect(all(p[0] in range(46, 55) and p[1] in range(85, 96) for p in seen), f'with its cover from the first frame ({seen})')
            there = rest(m); way = back(m); home = rest(m)
            expect(grew == 1 and len(way) > 6, f'{what} comes out of its picture, and goes back ({light}, {grew}, {len(way)})')
            expect(off(way[-1], was) < 150 and off(there, was) > 50000, f'{what}: at the end the page below is whole, its bar too ({light}, {off(way[-1], was)})')
            expect(home == was, f'{what}: and it is as it was left ({light})')
            m.destroy()

    # Scrolled past its head, a page closes as ever, but no cover flies: the tile has its picture from the first frame on
    def long_site(url, opts):
        if '/playlists/' in url and '/items' in url:
            return {'code': 200, 'body': json.dumps({'items': [
                {'item': {'id': 900 + i, 'title': f'Track {i}', 'duration': 200,
                          'artist': {'id': 40, 'name': 'Yorushika'},
                          'album': {'id': 5 + i, 'title': f'Alb {i}', 'cover': COVER_ID % (i % 4)}}}
                for i in range(18)]}).encode()}
        if '/albums/' in url and '/tracks' in url:
            return {'code': 200, 'body': json.dumps({'items': [
                {'id': 800 + i, 'title': f'Track {i}', 'duration': 200, 'trackNumber': i + 1, 'volumeNumber': 1,
                 'artist': {'id': 40, 'name': 'Yorushika'},
                 'album': {'id': 5, 'title': 'B', 'cover': COVER_ID % 1}}
                for i in range(18)]}).encode()}
        return site(url, opts)
    def spot(frame, x, y): i = (y * L.W + x) * 4; return frame[i:i + 3]
    for x, y, what in ((220, T + 24, 'a scrolled playlist'), (220, T + 78, 'a scrolled album'), (60, T + 24, 'a scrolled artist')):
        m = LVTD(signed_in=True); m.wifi = 4; m.curl_site = long_site; m.thread = None; wins[:] = [L.WIN]
        for i in range(8): m.fetched(i, 8, bytes((20 * i + 30, 90, 200 - 20 * i, 255)) * 64)
        m.call(PSYMS['lvtd_root_open'], count=BIG); was = rest(m)
        grew = go(m, x, y); rest(m)
        for _ in range(3): drag(m, 160, 420, 160, 80, hold=200_000); m.settle()
        way = back(m); closing = m.call(PSYMS['lvu_morph_closing'], count=10000); home = rest(m)
        tile = (30 if x == 60 else 186, y)
        near = [sum(abs(a - b) for a, b in zip(spot(f, *tile), spot(was, *tile))) for f in way]
        expect(grew == 1 and len(way) > 6 and closing == 1 and home == was,
               f'{what} closes as one at its top ({grew}, {len(way)}, {closing})')
        expect(near[-1] == 0 and all(a + 2 >= b for a, b in zip(near, near[1:])) and off(way[-1], was) == 0,
               f'{what}: no cover in flight ({near}, {off(way[-1], was)})')
        m.destroy()

    # What is no picture slides in; an artist under an album still knows where it came from
    m = open_home(expect, site, tab=0); wins[:] = [L.WIN]; was = rest(m)
    expect(go(m, 100, HEAD + 12) == 0 and wins[1:], 'a heading opens its list as ever')
    rest(m); back(m); rest(m)
    go(m, 60, T + 24); rest(m)
    drag(m, 160, 400, 160, 200, hold=200_000); artist = rest(m)
    y = next(y for y in range(400, 60, -4) if pixel(m, 60, y)[0] in range(68, 73) and pixel(m, 60, y)[1] in range(85, 96)) - 20
    expect(go(m, 60, y) == 1, "an album comes out of the artist's shelf")
    rest(m); way = back(m); again = rest(m)
    expect(len(way) > 6 and again == artist and off(way[-1], artist) < 2500, f'and goes back over the blurred photo ({len(way)}, {off(way[-1], artist)})')
    drag(m, 160, 120, 160, 420, hold=200_000); rest(m)
    way = back(m); home = rest(m)
    expect(len(way) > 6 and home == was, f'the artist back at top still goes back into its tile ({len(way)})')
    m.destroy()


def cover_pool_tests(ctx):
    """The shelves share their pictures: a view with many of them stays small, and what is in view has its covers."""
    expect = ctx.expect
    m = open_home(expect, lambda url, opts: {'code': 200, 'body': feeds(url) or collection(url, ALBUMS * 2)}, tab=0)
    side = 106 * 106 * 4
    blocks = lambda: sum(1 for c in m.calls if c[0] == 'calloc' and c[1] == side)
    m.calls = []; seen = []
    for step in range(9):
        drag(m, 160, 350, 160, 150, hold=200_000); m.settle(); m.us += 3_000_000; m.tick(60)
        px = [pixel(m, 60, y)[0] for y in range(70, 380, 6)]
        seen.append(sum(p in range(28, 33) or p in range(48, 53) for p in px))
    for _ in range(9): drag(m, 160, 150, 160, 350, hold=200_000); m.settle(); m.us += 3_000_000; m.tick(60)
    expect(blocks() <= 37 and pixel(m, 60, HOME_TOP + O['SG_TITLE_H'] + 10 + 156 + 12 + 60)[0] in range(28, 33), f'the first shelf has its covers again after the last ({blocks()}, {seen})')
    m.destroy()


def tiles_tests(ctx):
    """A held tile of the collection lights alone."""
    expect = ctx.expect
    m = open_home(expect, lambda url, opts: {'code': 200, 'body': collection(url, ALBUMS * 2)})
    spots = [(143 + 153 * (k % 2), HOME_TILES + 4 + 60 * (k // 2)) for k in range(5)]
    def lit(at):
        rest = [pixel(m, *s) for s in spots]
        m.point('down', at[0], at[1] + 20); m.tick(2); m.us += 100_000; m.tick(4)
        on = [k for k, s in enumerate(spots) if pixel(m, *s) != rest[k]]
        m.point('move', at[0] - 60, at[1] + 20); m.tick(2); m.point('up', at[0] - 60, at[1] + 20); m.tick(4)
        return on
    got = [lit(s) for s in spots]
    expect(got == [[k] for k in range(5)], f'each tile lights alone ({got})')
    m.destroy()


EXPLORE_SHELF = 50 + 10  # the shelf's y under the collapsed title
EXPLORE_TILES = EXPLORE_SHELF + 196


def explore_tests(ctx):
    """New, Top, Rising and a genre: the home's shelf and tiles under a collapsed title; Genres: tiles, a genre in the same window."""
    expect = ctx.expect
    names = ['Pop', 'Dance & Electronic', 'Jazz']
    asked = []
    def site(url, opts):
        asked.append(url)
        if '/genres?' in url: return {'code': 200, 'body': json.dumps([{'name': n, 'path': n[:3].lower()} for n in names]).encode()}
        if '/albums?' in url and '/favorites/' not in url:
            return {'code': 200, 'body': json.dumps({'items': [{'id': 100 + i, 'title': a, 'artist': {'id': i + 1, 'name': b}, 'cover': COVER_ID % i, 'numberOfTracks': 9, **({'releaseDate': '2013-05-17'} if i != 1 else {})}
                                                               for i, (a, b) in enumerate(ALBUMS * 2)]}).encode()}
        if '/tracks?' in url and '/favorites/' not in url:
            return {'code': 200, 'body': json.dumps({'items': [{'id': 900 + i, 'title': f'Song {i}', 'duration': 200, 'artist': {'id': 1, 'name': 'A'}, 'album': {'id': 5, 'title': 'B', 'cover': COVER_ID % i}} for i in range(9)]}).encode()}
        if '/playlists/zz-1/items' in url:
            return {'code': 200, 'body': json.dumps({'items': [{'type': 'track', 'item': {'id': 950 + i, 'title': f'In {i}', 'duration': 200, 'artist': {'id': 1, 'name': 'A'}, 'album': {'id': 60 + i, 'title': f'B{i}', 'cover': COVER_ID % (3 + i)}}} for i in range(4)]}).encode()}
        if '/playlists?' in url and '/favorites/' not in url:
            return {'code': 200, 'body': json.dumps({'items': [{'uuid': u, 'title': t, 'numberOfTracks': 9, 'squareImage': COVER_ID % i} for i, (u, t) in enumerate((('zz-1', 'Zulu'), ('aa-2', 'Alpha'), ('bb-3', 'Beta')))]}).encode()}
        return {'code': 200, 'body': collection(url, ALBUMS * 2)}
    wins = [L.WIN]
    def tap(m, x, y):
        """A tap and what stock does for it: a window of its own for a page, the one under it back in front after Back."""
        m.windows['m1plus_lvgl'] = 0x24310000 + 0x10000 * len(wins)
        calls = [c[0] for c in m.tap_at(x, y)]
        slides = m.call(PSYMS['lvh_busy'], count=BIG) == 1
        for _ in range(40): m.tick(); calls += [c[0] for c in m.calls]   # (a playlist's cover flies back first)
        if 'window_open' in calls: wins.append(m.windows['m1plus_lvgl'])
        elif 'navigator_back' in calls:
            fn, cx = m.bound[(wins.pop(), O['EVT_DESTROY'])]
            m.call(fn, a0=cx, a1=0, count=BIG)
        m.top_main = wins[-1]
        arrive(m)
        return calls, slides
    ROW = O['LIST_ROW_H']
    HEAD = 28 - O['LIST_ART_Y']
    SONGS = HEAD + 5 * ROW + 10   # the five songs under their heading
    NEW, TOP = {'lists': EXPLORE_SHELF, 'songs': EXPLORE_SHELF + 180, 'albums': EXPLORE_SHELF + 180 + SONGS}, {'songs': EXPLORE_SHELF, 'albums': EXPLORE_SHELF + SONGS}
    def show(m, y):
        """Scrolls the page until what stands at y of it is near the top; where that is."""
        for _ in range(6):
            now = y - (m.call(PSYMS['lvc_off'], count=1000) - O['SG_TITLE_H'])
            if 60 <= now <= 270: break
            by = max(-250, min(250, now - 100))
            drag(m, 160, 230 + by // 2, 160, 230 - by // 2, hold=200_000); m.settle(); m.tick(20)
        return y - (m.call(PSYMS['lvc_off'], count=1000) - O['SG_TITLE_H'])
    covers = lambda m, y: [pixel(m, x, y + 28 + 53)[0] for x in (60, 180)]
    first_two = lambda c: c[0] in range(28, 33) and c[1] in range(48, 53)
    # From the home's Discover, whose shelf is not at its start: New is a chip
    m = open_home(expect, site, tab=1)
    tile = pixel(m, 80, HOME_TILES + 5)
    drag(m, 260, HOME_TOP + 140, 144, HOME_TOP + 140, hold=200_000); m.settle(); asked.clear()
    calls, _ = tap(m, *chip(m, 3))
    expect('window_open' in calls and any('/featured/new/' in u for u in asked), f'New opens and asks for what Discover has not ({calls})')
    expect(first_two(covers(m, NEW['lists'])), f"its playlists come first, a shelf in TIDAL's order, the title collapsed ({covers(m, NEW['lists'])})")
    count = [sum(pixel(m, x, y) != (0, 0, 0) for x in range(a, a + 60) for y in range(EXPLORE_SHELF + 156, EXPLORE_SHELF + 172)) for a in (12, 128)]
    expect(min(count) > 9, f'the number of tracks under each ({count})')
    y = NEW['lists'] + 80
    drag(m, 260, y, 100, y, hold=200_000); m.settle()
    moved = [m.call(PSYMS['lvc_shelf_off'], a0=k, count=1000) for k in (0, 1)]
    expect(moved[1] > 0 and moved[0] == 0, f'it scrolls by itself, the albums stay ({moved})')
    drag(m, 100, y, 300, y, hold=200_000); m.settle()
    asked.clear(); calls, _ = tap(m, 60, y)
    expect('window_open' in calls and any('/playlists/zz-1/' in u for u in asked), f'a cover opens its playlist ({calls}, {asked})')
    m.tick(30); head = [pixel(m, x, y) for x in (130, 190) for y in (100, 160)]
    expect(all(p[0] in range(28, 33) and p[1] in range(85, 96) for p in head), f'with its own cover at the top, not a mosaic of its tracks ({head})')
    tap(m, 30, 25)
    at = show(m, NEW['songs'])
    expect(all(pixel(m, 36, at + HEAD + ROW * k + 32)[1] in range(85, 96) for k in (0, 1)), 'then its first songs with their covers')
    at = show(m, NEW['albums'])
    expect(first_two(covers(m, at)), f'then its albums ({covers(m, at)})')
    asked.clear(); tap(m, 60, at + 80)
    expect(any('/albums/100/' in u for u in asked), f'a cover opens its album ({asked})')
    tap(m, 30, 25)
    asked.clear()
    calls, _ = tap(m, 80, show(m, NEW['lists']) + 12)
    expect('window_open' in calls, f"their heading opens the Playlists page on New's ({calls}, {asked})")
    ink = lambda m: sum(pixel(m, x, y) != (0, 0, 0) for x in range(58, 200, 2) for y in (22, 25, 28))
    expect(ink(m) > 9 and pixel(m, 80, 100) != (0, 0, 0), f'its title is in the navbar, though three playlists do not fill the page ({ink(m)})')
    asked.clear()
    tap(m, 240, 120)
    expect(any('/playlists/aa-2/' in u for u in asked), f'in the order TIDAL gives them ({asked})')
    tap(m, 30, 25); tap(m, 30, 25); tap(m, 30, 25)
    # Home preserves its own shelf scroll offset and does not record Recent Activity from browsing without playing
    expect(m.call(PSYMS['lvc_shelf_off'], a0=17, count=1000) > 0
           and m.call(PSYMS['tda_recent_list'], a0=m.alloc(400), a1=1, count=BIG) == 0,
           'Back to the home: keeps its shelf scroll offset and leaves Recent Activity empty until a track is played')
    m.destroy()

    def browse(what):
        m = LVTD(signed_in=True)
        wins[:] = [L.WIN]
        m.curl_site = site; m.thread = None; asked.clear()
        for i in range(8): m.fetched(i, 8, bytes((20 * i + 30, 90, 200 - 20 * i, 255)) * 64)
        expect(m.call(PSYMS['lvtd_browse_open'], a0=what, count=BIG) == 0, f'Explore {what} opens')
        arrive(m)
        return m
    # Top: its first five songs as the Songs page's rows
    first = TOP['songs'] + HEAD   # the first row, under the heading
    m = LVTD(signed_in=True); wins[:] = [L.WIN]; m.curl_site = site; m.thread = None; asked.clear()
    for i in range(8): m.fetched(i, 8, bytes((20 * i + 30, 90, 200 - 20 * i, 255)) * 64)
    m.call(PSYMS['lvtd_browse_open'], a0=1, count=BIG); m.settle()
    m.tap_at(150, first + 32); m.settle()
    expect(not m.played, 'nothing to tap until the songs are there')
    arrive(m); m.tick(20)
    off = m.call(PSYMS['lvc_off'], count=1000) - O['SG_TITLE_H']
    art = [pixel(m, 36, first - off + ROW * k + 32) for k in range(5)]
    expect(all(a[1] in range(85, 96) for a in art) and first - off + 5 * ROW <= 470, f'five rows with their covers ({art}, {off})')
    m.played = None; m.tap_at(150, first - off + ROW * 2 + 32)
    expect(m.played and m.played[1] == 2 and len(m.played[0]) == 9, f'a tap plays from that song on, all of the list behind it ({m.played and (m.played[1], len(m.played[0]))})')
    m.destroy()
    m = browse(1); m.tick(20)
    at = show(m, TOP['albums'])
    year = [sum(pixel(m, x, y) != (0, 0, 0) for x in range(a, a + 40) for y in range(at + 172, at + 184)) for a in (12, 128)]
    expect(year[0] > 9 and not year[1], f'the year stands under the artist, nothing where TIDAL gives no date ({year})')
    m.tap_at(290, show(m, TOP['songs']) + HEAD + 32); m.settle()
    expect(m.call(PSYMS['lvm_up'], count=1000) == 1 and m.call(PSYMS['lvt_menu'], count=1000) == 1, 'its "..." opens the song\'s menu')
    m.tap_at(160, 40); m.settle(); m.tick(20)
    expect(m.call(PSYMS['lvt_menu'], count=1000) == 0, 'which a touch beside it closes')
    calls, _ = tap(m, 100, show(m, TOP['songs']) + 12)
    expect('window_open' in calls and any('/featured/top/tracks' in u for u in asked), f'the heading opens all of them ({calls})')
    expect(ink(m) > 9, f'the title of the songs is in the navbar once they are there ({ink(m)})')
    column = [pixel(m, 30, y) for y in range(50, 110)]
    top = next((k for k, c in enumerate(column) if c != column[0]), 0)
    expect(column[0] == (0, 0, 0) and top == 10 and set(column[top + 4:top + 8]) == {column[top + 5]}, f'Play stands 10 px under the navbar, not shaded ({column[:24]})')
    m.destroy()

    def large(m):
        """The large title of the page in front, pulled down to see it: its letters (a glyph is asked for once, and the pages before opened with theirs folded), and its left and right end."""
        drag(m, 160, 200, 160, 320, hold=200_000); m.settle()
        ink = [x for x in range(320) if any(pixel(m, x, y) != (0, 0, 0) for y in range(60, 94, 3))]
        return ''.join(dict.fromkeys(chr(c) for c, px in m.glyphs if px == 32 and chr(c) not in ' …')), ink[:1], ink[-1:]
    letters = lambda text: ''.join(dict.fromkeys(text.replace(' ', '')))
    # The albums of a feed are the Albums page: TIDAL's order, the artist under each, no artist's head
    for what, word, page in ((1, 'Top', TOP), (0, 'New', NEW)):
        m = browse(what)
        calls, _ = tap(m, 60, show(m, page['albums']) + 14)
        expect('window_open' in calls and ink(m) > 9, f"the shelf's heading opens {word}'s albums, the title in the navbar ({calls}, {ink(m)})")
        title, left, _ = large(m)
        expect(title == letters(word + ' Albums') and left and left[0] < 20, f'its title says what the list is and stands on the left ({title}, {left})')
        asked.clear()
        tap(m, 80, 180)
        expect(any('/albums/100/' in u for u in asked), f"in TIDAL's order ({asked})")
        m.destroy()
        m = browse(what); tap(m, 80, show(m, page['songs']) + 12)
        title = large(m)[0]
        expect(title == letters(word + ' Tracks'), f'the songs too ({title})')
        m.destroy()

    # Rising: tracks above albums, as Top
    m = browse(2); m.tick(20)
    expect(any('/rising/new/tracks' in u for u in asked) and any('/rising/new/albums' in u for u in asked), f'Rising asks for its tracks and albums ({asked})')
    at = show(m, TOP['songs'])
    expect(all(pixel(m, 36, at + HEAD + ROW * k + 32)[1] in range(85, 96) for k in (0, 1)), 'Rising starts with its first tracks')
    at = show(m, TOP['albums'])
    expect(first_two(covers(m, at)), f'Rising puts its albums below ({covers(m, at)})')
    m.destroy()

    # Genres: one card of rows (sorted A-Z: Dance & Electronic, Jazz, Pop); a genre has playlists, tracks and albums as New
    m = browse(3)
    genres = m.frame()
    expect(pixel(m, 160, EXPLORE_SHELF + 4) == tile != pixel(m, 160, EXPLORE_SHELF + 3 * 48 + 12), 'Genres are one card of three rows')
    calls, slides = tap(m, 230, EXPLORE_SHELF + 24)
    expect('window_open' not in calls and slides and any('/genres/dan/playlists' in u for u in asked) and any('/genres/dan/tracks' in u for u in asked) and any('/genres/dan/albums' in u for u in asked), f'first A-Z genre slides in and asks for playlists, tracks and albums ({calls}, {asked})')
    expect(first_two(covers(m, NEW['lists'])), f'a genre starts with its playlists shelf ({covers(m, NEW["lists"])})')
    at = show(m, NEW['songs'])
    expect(all(pixel(m, 36, at + HEAD + ROW * k + 32)[1] in range(85, 96) for k in (0, 1)), 'then its first tracks')
    at = show(m, NEW['albums'])
    expect(first_two(covers(m, at)), f'then its albums ({covers(m, at)})')
    calls, slides = tap(m, 30, 25)
    expect('navigator_back' not in calls and slides and m.frame() == genres, f'Back returns to the genres ({calls})')
    m.destroy()

    # The server fails: a word instead of the shelf
    m = LVTD(signed_in=True)
    m.curl_site = lambda url, opts: {'code': 503, 'body': b''}; m.thread = None
    m.call(PSYMS['lvtd_browse_open'], a0=0, count=BIG); m.settle()
    ink = lambda m, y0, y1: {y for y in range(y0, y1, 2) for x in range(4, 316, 4) if pixel(m, x, y) != (0, 0, 0)}
    loading = ink(m, 60, 448); arrive(m)
    expect(loading and max(loading) - min(loading) < 40, f'a spinner alone while it loads, no empty sections ({sorted(loading)})')
    expect(pixel(m, 80, 100) != (0, 0, 0) or ink(m, 60, 200), 'why it failed, and the tiles')
    m.destroy()
    # New fills from the top, and what is there does not move: its playlists, then its songs, then its albums
    m = LVTD(signed_in=True); wins[:] = [L.WIN]; m.curl_site = site; m.thread = None; asked.clear()
    for i in range(8): m.fetched(i, 8, bytes((20 * i + 30, 90, 200 - 20 * i, 255)) * 64)
    order = []
    def slow(url, opts):
        order.extend(k for k in ('playlists', 'tracks', 'albums') if '/featured/new/' + k in url)
        return site(url, opts)
    m.curl_site = slow
    m.call(PSYMS['lvtd_browse_open'], a0=0, count=BIG); m.settle(); arrive(m)
    expect(order[:3] == ['playlists', 'tracks', 'albums'], f'they are asked for in the order they stand ({order})')
    m.destroy()


def signin_tests(ctx):
    """The open Sign In page follows its worker: the code, a failed start and Try Again, the poll's answers. Its navbar is
    drawn again after each, since a view that was reset under a live page has no navbar left (a NULL glyph name)."""
    expect = ctx.expect
    code = json.dumps({'deviceCode': 'D1', 'userCode': 'ABCDE', 'verificationUriComplete': 'link.tidal.com/ABCDE',
                       'expiresIn': 300, 'interval': 2}).encode()
    pending = (400, {'error': 'authorization_pending', 'sub_status': 1002})
    expired = (400, {'error': 'expired_token', 'sub_status': 1001})
    token = (200, {'access_token': 'TOK1', 'refresh_token': 'REF1', 'token_type': 'Bearer',
                   'user': {'userId': 7, 'username': 'bob', 'countryCode': 'GB'}})
    m = LVTD(signed_in=False)
    up, poll = [False], [pending]
    def site(url, opts):
        if 'device_authorization' in url:
            return {'code': 200, 'body': code} if up[0] else {'code': 503, 'body': b''}
        if 'oauth2/token' in url:
            return {'code': poll[0][0], 'body': json.dumps(poll[0][1]).encode()}
        if url.endswith('/sessions'):
            return {'code': 200, 'body': b'{"sessionId":"S","userId":7,"countryCode":"GB"}'}
        return {'code': 200, 'body': EMPTY_BODY}
    m.curl_site = site
    def answer(us=300_000):
        """The worker's job, the page's next look at it, and a press on the navbar."""
        m.us += us; m.tick(3); _drain(m); m.us += 300_000; m.tick(3); before = m.frame()
        m.point('down', 30, 25); m.tick(2); m.point('move', 160, 300); m.tick(2); m.point('up', 160, 300); m.tick(3)
        return before
    m.thread = None
    expect(m.call(PSYMS['lvtd_auth_open'], count=BIG) == 0, 'Sign In opens')
    m.settle(); connecting = m.frame()
    failed = answer()
    expect(failed != connecting, 'a failed start is shown on the open page')
    up[0] = True
    for y in range(120, 440, 10):
        m.tap_at(160, y)
        if m.thread: break
    expect(m.thread is not None, 'Try Again asks the server again')
    shown = answer()
    expect(shown not in (connecting, failed), 'the code is shown on the open page')
    answer(2_500_000)
    expect(not m.call(PSYMS['tda_signed_in']) and 'navigator_back' not in [c[0] for c in m.calls], 'a pending poll waits')
    poll[0] = expired
    expect(answer(2_500_000) != shown, 'an expired code is shown on the open page')
    for y in range(120, 440, 10):
        m.tap_at(160, y)
        if m.thread: break
    answer(); poll[0] = token
    m.us += 2_500_000; m.tick(3); _drain(m); m.us += 300_000; seen = []
    for _ in range(20):
        m.tick(); seen += [c[0] for c in m.calls]
        if 'navigator_back' in seen: break
    expect(m.call(PSYMS['tda_signed_in']) == 1 and 'navigator_back' in seen, 'signed in: the page closes itself')
    m.destroy()


def _signed_conf_bytes():
    raw = bytearray(0xa44)
    raw[0x116:0x11c] = b'Bearer'
    raw[0x122:0x126] = b'TOK1'
    raw[0x522:0x526] = b'REF1'
    raw[0x929:0x92d] = b'SID1'
    struct.pack_into('<I', raw, 0x96c, 7)
    raw[0x970:0x972] = b'US'
    raw[0x978:0x97d] = b'alice'
    return bytes(raw)


def _drain(m):
    while m.thread:
        fn, arg = m.thread
        m.thread = None
        m.call(fn, a0=arg, count=BIG)


def _rec_at(m, path, rid=-3, meta='', title='T', album='', artist=''):
    r = m.alloc(O['REC_SIZE'])
    m.u.mem_write(r, b'\0' * O['REC_SIZE'])
    m.setword(r + O['REC_ID'], rid & 0xffffffff)
    m.setword(r + O['REC_PATH'], m.cstr(path))
    m.setword(r + O['REC_TITLE'], m.cstr(title))
    m.setword(r + O['REC_NAME'], m.cstr(title))
    if album: m.setword(r + O['REC_ALBUM'], m.cstr(album))
    if artist: m.setword(r + O['REC_ARTIST'], m.cstr(artist))
    m.setword(r + 0x28, m.cstr(meta))  # REC_META (patch/libsrc.h)
    m.setword(r + O['REC_TYPE'], 8 if meta.startswith('t') else 4)
    return r


def _set_playing(m, rec):
    dq = m.new_deque([rec])
    m.setword(pod.DATA['PLAY_QUEUE'][0], dq)
    m.play_pos = 0


def _pb_body():
    bts = base64.b64encode(json.dumps({'urls': ['https://cdn.tidal.com/t1.flac']}).encode()).decode()
    return json.dumps({'manifestMimeType': 'application/vnd.tidal.bts', 'manifest': bts}).encode()


def playback_tests(ctx):
    """Radio handoff, playback failure handling, Now Playing cover resolution, Explore pills, and long queue indexing."""
    expect = ctx.expect
    lib_td = PSYMS['lib_td']
    pb_body = _pb_body()

    # Delayed TIDAL URL resolve must NOT interrupt Radio started in the meantime
    m = R.machine()
    m.wifi = 4
    m.fs['/mnt/data/tidal.conf'] = _signed_conf_bytes()
    m.curl_site = lambda url, opts: {'code': 200, 'body': pb_body}
    m.thread = None
    tr = m.alloc(TD_TRACK_SZ)
    m.u.mem_write(tr, b'\0' * TD_TRACK_SZ)
    m.u.mem_write(tr, b'555\0')
    rid = m.call(PSYMS['tda_queue_add'], a0=tr)
    qrec = _rec_at(m, 'td://555', rid=rid, meta='t\t200\t11-22\t\t\t0', title='Slow')
    _set_playing(m, qrec)
    m.timers.clear()
    expect(m.call(PSYMS['td_start_player']) == 1 and m.thread is not None,
           'td_start_player starts async URL resolve')
    play_tick = [cb for cb, _ in m.timers if cb == PSYMS['td_play_tick']]
    expect(len(play_tick) == 1, 'td_play_tick timer armed')
    _, started = R.play(m)
    expect(started == 1 and m.call(PSYMS['rd_running']) == 1, 'Radio starts cleanly while TIDAL is resolving')
    m.proc.clear()
    _drain(m)
    m.call(play_tick[0], a0=0, count=BIG)
    expect(not any(p[0] == 'start' and 'tidal.com' in p[1] for p in m.proc) and m.call(PSYMS['rd_running']) == 1,
           f'delayed TIDAL resolve does not interrupt active Radio (proc={m.proc})')

    # Playback failure handling: mcl_tidalStartPlayer != 1 AND timer_add == 0
    m = R.machine()
    m.wifi = 4
    m.start_ret = 0
    m.fs['/mnt/data/tidal.conf'] = _signed_conf_bytes()
    m.curl_site = lambda url, opts: {'code': 200, 'body': pb_body}
    tr = m.alloc(TD_TRACK_SZ)
    m.u.mem_write(tr, b'\0' * TD_TRACK_SZ)
    m.u.mem_write(tr, b'777\0')
    rid = m.call(PSYMS['tda_queue_add'], a0=tr)
    _set_playing(m, _rec_at(m, 'td://777', rid=rid, meta='t\t200\t11-22\t\t\t0', title='BadStart'))
    m.thread = None
    m.timers.clear()
    m.call(PSYMS['td_start_player'])
    _drain(m)
    tick_cb = [cb for cb, _ in m.timers if cb == PSYMS['td_play_tick']][0]
    m.call(tick_cb, a0=0, count=BIG)
    expect(m.call(PSYMS['td_auto_hold']) == 1, 'mcl_tidalStartPlayer failure sets p_fail and holds auto-advance')

    m_tm = R.machine()
    m_tm.wifi = 4
    m_tm.timer_fail = True
    m_tm.fs['/mnt/data/tidal.conf'] = _signed_conf_bytes()
    m_tm.curl_site = lambda url, opts: {'code': 200, 'body': pb_body}
    tr2 = m_tm.alloc(TD_TRACK_SZ)
    m_tm.u.mem_write(tr2, b'\0' * TD_TRACK_SZ)
    m_tm.u.mem_write(tr2, b'888\0')
    rid2 = m_tm.call(PSYMS['tda_queue_add'], a0=tr2)
    _set_playing(m_tm, _rec_at(m_tm, 'td://888', rid=rid2, meta='t\t200\t11-22\t\t\t0', title='NoTimer'))
    m_tm.call(PSYMS['td_start_player'])
    expect(m_tm.call(PSYMS['td_auto_hold']) == 0,
           'timer_add failure does not leave auto-advance blocked indefinitely')

    # Now Playing cover resolver finds TIDAL cover via ls_rec_cover / np_cover_file
    m = LVTD(signed_in=True)
    m.dirs.update({'/mnt/mmc', '/mnt/mmc/.m1plus', '/mnt/mmc/.m1plus/tidal', '/mnt/mmc/.m1plus/tidal/covers'})
    tr3 = m.alloc(TD_TRACK_SZ)
    m.u.mem_write(tr3, b'\0' * TD_TRACK_SZ)
    m.u.mem_write(tr3, b'901\0')
    m.u.mem_write(tr3 + TD_ID + TD_TEXT * 3 + TD_ID * 2, b'aa-bb-cc\0')
    rid3 = m.call(PSYMS['tda_queue_add'], a0=tr3)
    rec3 = _rec_at(m, 'td://901', rid=rid3, meta='t\t200\taa-bb-cc\t\t\t0', title='CovTrack')
    _set_playing(m, rec3)
    pbuf = m.alloc(128)
    m.call(PSYMS['tda_cover_get'], a0=m.cstr('aa-bb-cc'), a1=pbuf, a2=128, count=BIG)
    cov_path = m.read_cstr(pbuf)
    m.fs[cov_path] = b'\xff\xd8\xff\xe0' + b'\x00' * 80
    busy = m.alloc(4)
    got_p = m.call(PSYMS['np_cover_file'], a0=busy, count=BIG)
    expect(got_p != 0 and m.read_cstr(got_p) == cov_path,
           f'np_cover_file resolves TIDAL cover path ({m.read_cstr(got_p) if got_p else None} vs {cov_path})')

    # Explore Albums hides Play & Shuffle pills (no ID_ALL_SONGS), whereas Artist Albums keeps them
    m = LVTD(signed_in=True)
    m.curl_site = lambda url, opts: {'code': 200, 'body': json.dumps({
        'totalNumberOfItems': 1,
        'items': [{'id': 42, 'title': 'Fresh LP', 'artist': {'id': 9, 'name': 'Art'}, 'numberOfTracks': 8}]
    }).encode()}
    sc_dq = m.call(PSYMS['tds_explore_scope'], a0=0, a1=m.cstr(''), a2=m.cstr('New'), count=BIG)
    sc_rec = m.deques[sc_dq][0]
    m.thread = None
    m.call(PSYMS['albums_open_src'], a0=lib_td, a1=sc_rec, count=BIG)
    _drain(m)
    m.clock += 600
    m.tick(4)
    m.calls = []
    m.tap_at(80, 126)
    expect(not any(c[0] in ('mcl_tidalStartPlayer', 'navigator_to_with_context') for c in m.calls),
           'Explore Albums hides Play/Shuffle pills and tapping pill area does not trigger broken play')
    m.call(PSYMS['lvh_back'], count=BIG)

    # A playlist longer than the queue: the tapped track starts, with a queue's length around it
    m = LVTD(signed_in=True)
    big_recs = [_rec_at(m, f'td://t{i}', rid=-10 - i, meta='t\t120\t\t\t\t0', title=f'T{i}') for i in range(1200)]
    big_dq = m.new_deque(big_recs)
    play_fn = m.word(lib_td + 12)
    started = []
    trap = PSYMS['pod_start_player']
    orig_hook = m._hook
    def open_hook(u, address, size, ud):
        if address == trap:
            q = u.reg_read(UC_MIPS_REG_A0)
            idx = u.reg_read(UC_MIPS_REG_A1)
            started.append((len(m.deques[q]), idx))
            u.reg_write(UC_MIPS_REG_V0, 0)
            u.reg_write(UC_MIPS_REG_PC, u.reg_read(UC_MIPS_REG_RA))
            return
        return orig_hook(u, address, size, ud)
    m._hook = open_hook
    m.handlers[trap] = 'td_open_trap'
    _call_more(m, play_fn, a0=lib_td, a1=big_dq, a2=600, a3=3, more=(trap, 0))
    tid0 = m.read_cstr(m.call(PSYMS['tda_rec_track'], a0=(-0x20000000 - 1 - started[0][1]) & 0xffffffff))
    _call_more(m, play_fn, a0=lib_td, a1=big_dq, a2=1000, a3=3, more=(trap, 0))
    tid1 = m.read_cstr(m.call(PSYMS['tda_rec_track'], a0=(-0x20000000 - 501 - started[1][1]) & 0xffffffff))
    expect(started == [(500, 0), (500, 300)] and (tid0, tid1) == ('t600', 't1000'),
           f'1200-track playlist plays exact tapped track at 601 and 1001 ({started}, {tid0}, {tid1})')
    m.call(PSYMS['tda_quality_set'], a0=2, count=BIG)
    seen = []
    m._hook = lambda u, address, size, ud: (address == trap and seen.append(
        [m.read_cstr(m.word(r + O['REC_PATH'])) for r in m.deques[u.reg_read(UC_MIPS_REG_A0)]])) or open_hook(u, address, size, ud)
    _call_more(m, play_fn, a0=lib_td, a1=big_dq, a2=0xffffffff, a3=2, more=(trap, 0))
    at = sorted(int(x[6:]) for x in seen[0])
    expect(len(set(at)) == 500 and all(sum(lo <= i < lo + 300 for i in at) > 60 for lo in range(0, 1200, 300)),
           f'Shuffle on a long list takes tracks from all over it ({at[:3]}..{at[-3:]})')


def autoplay_tests(ctx):
    """Autoplay: while the last song of the queue plays, songs of its radio go to the queue's end."""
    expect = ctx.expect
    FILE = '/mnt/data/m1plus/tidal-autoplay'
    asked, answer = [], {}

    def site(url, opts):
        if '/radio' in url:
            tid = url.split('/tracks/')[1].split('/')[0]
            asked.append(tid)
            if answer.get('code'): return {'code': answer['code'], 'body': b'{}'}
            ids = answer.get(tid, [tid, 'a1'] + [f'{tid}r{i}' for i in range(40)])
            return {'code': 200, 'body': json.dumps({'totalNumberOfItems': len(ids), 'items': [
                {'id': i, 'title': 'T' + i, 'duration': 200, 'artist': {'id': '9', 'name': 'Ann'}, 'album': {'id': '70', 'title': 'Alb', 'cover': COVER_ID % 1}} for i in ids]}).encode()}
        return {'code': 404, 'body': b'{}'}

    def up(ids=('a1', 'a2'), pos=None, fs={}):
        m = LVTD(signed_in=True); m.fs.update(fs); m.install_libcstl()
        m.curl_site = site; m.thread = None
        del asked[:]; answer.clear()
        m.setword(pod.DATA['PLAY_QUEUE'][0], m.new_deque([_rec_at(m, 'td://' + i if i[0] != '/' else i, rid=-0x20000100 - k, title=i) for k, i in enumerate(ids)]))
        m.play_pos = len(ids) - 1 if pos is None else pos
        m.status = 2
        return m

    def queue(m): return [m.read_cstr(m.word(r + O['REC_PATH'])).replace('td://', '') for r in m.deques[m.word(pod.DATA['PLAY_QUEUE'][0])]]

    def play(m, n=3):
        for _ in range(n): m.call(PSYMS['td_awake_tick'], a0=0, count=BIG); _drain(m)
        return queue(m)

    m = up(); m.timers.clear(); got = play(m)
    more = [f'a2r{i}' for i in range(20)]
    expect(got == ['a1', 'a2'] + more and asked == ['a2'], f'on by default: 20 songs of the radio of the last one, none that is queued already, asked for once ({got}, {asked})')
    rec = m.deques[m.word(pod.DATA['PLAY_QUEUE'][0])][2]
    expect(m.read_cstr(m.call(PSYMS['tda_rec_track'], a0=m.word(rec), count=BIG)) == 'a2r0' and m.read_cstr(m.word(rec + O['REC_ARTIST'])) == 'Ann',
           'an added song is a queue record like the others')
    expect(PSYMS['td_cache_tick'] in [cb for cb, _ in m.timers], 'the first of them is fetched ahead')
    m.play_pos = 5; play(m)
    expect(len(queue(m)) == 22 and asked == ['a2'], 'nothing is asked for before the last song')
    m.play_pos = 21; got = play(m)
    expect(len(got) == 42 and asked == ['a2', 'a2r19'] and len(set(got)) == 42, f'the last of them brings the next lot ({len(got)}, {asked})')

    # When the queue ends as before
    def none(m, what): got = play(m); expect(len(got) <= 2 and not asked, f'{what} ({got}, {asked})')
    none(up(pos=0), 'not the last song')
    none(up(fs={FILE: b'0\n'}), 'switched off')
    none(up(('a1', '/mnt/mmc/x.flac')), 'the last song is not from TIDAL')
    for mode in (1, 3):
        m = up(); m.mode = mode; none(m, f'repeat mode {mode}')
    m = up(); m.wifi = 0; none(m, 'no Wi-Fi')
    m = up(); m.status = 3; none(m, 'paused')
    m = up(); m.setword(pod.DATA['DMR_SERVERFLAG'][0], 1); none(m, 'DLNA')

    # Clear ends the queue there, Undo and another queue take that back
    m = up(('a1', 'a2', 'a3'), pos=1)
    expect(m.call(PSYMS['qp_do_clear'], count=BIG) == 1, 'Clear')
    got = play(m)
    expect(got == ['a1', 'a2'] and not asked, f'after Clear nothing is added ({got}, {asked})')
    m.call(PSYMS['lvk_undo_run'], count=BIG); m.play_pos = 2; got = play(m)
    expect(got[:3] == ['a1', 'a2', 'a3'] and len(got) == 23, f'Undo: it goes on again ({len(got)}, {asked})')
    m = up(('a1', 'a2', 'a3'), pos=1); m.call(PSYMS['qp_do_clear'], count=BIG)
    m.call(PSYMS['td_autoplay_on_load'], count=BIG)
    expect(len(play(m)) == 22, 'another queue goes on again')

    # No radio, a failure
    m = up(); answer['a2'] = ['a2']; got = play(m, 5)
    expect(got == ['a1', 'a2'] and asked == ['a2'], f'a song without a radio: asked for once ({got}, {asked})')
    m = up(); answer['code'] = 404; got = play(m, 5)
    expect(got == ['a1', 'a2'] and len(asked) == 1, f'refused: asked for once ({got}, {asked})')
    m = up(); answer['code'] = 503; play(m, 5); n = len(asked)
    answer.clear(); m.us += 31_000_000; got = play(m)
    expect(n == 1 and len(got) == 22, f'a passing failure is tried again later ({n}, {len(got)})')

    # The switch
    m = up(); m.call(PSYMS['lvtd_account_open'], count=BIG); m.settle()
    item = m.alloc(128); seen = []
    for _ in range(2):
        m.call(PSYMS['lvta_item'], a0=2, a1=item, count=BIG)
        seen.append((m.read_cstr(m.word(item + 4)), m.call(PSYMS['td_autoplay_get'], count=BIG), m.fs.get(FILE)))
        m.call(PSYMS['lvta_act'], a0=210, a1=2, count=BIG)
    expect(seen == [('Autoplay', 1, None), ('Autoplay', 0, b'0\n')] and m.fs.get(FILE) == b'1\n', f'Autoplay is the first Playback row and is kept ({seen})')
    m.call(PSYMS['lvh_back'], count=BIG); m.destroy()


def offline_play_tests(ctx):
    """Offline, Shuffle and the Play pill start on and queue only the tracks on the card; a tapped row that is not there
    says why."""
    expect = ctx.expect
    lib_td = PSYMS['lib_td']
    m = LVTD(signed_in=True)
    m.call(PSYMS['tda_quality_set'], a0=2, count=BIG)
    started, said, pick = [], [], [0]
    traps = {PSYMS[n]: n for n in ('pod_start_player', 'pod_rand', 'pod_toast')}
    original = m._hook

    def hook(u, address, size, ud):
        name = traps.get(address)
        if not name:
            return original(u, address, size, ud)
        a0, ret = u.reg_read(UC_MIPS_REG_A0), 0
        if name == 'pod_start_player':
            rows = [m.read_cstr(m.word(r + O['REC_PATH']))[5:] for r in m.deques[a0]]
            started.append((rows, u.reg_read(UC_MIPS_REG_A1)))
        elif name == 'pod_rand':
            ret = pick[0]
        else:
            said.append(m.read_cstr(a0))
        u.reg_write(UC_MIPS_REG_V0, ret)
        u.reg_write(UC_MIPS_REG_PC, u.reg_read(UC_MIPS_REG_RA))
    m._hook = hook
    for a, n in traps.items():
        m.handlers[a] = 'offline_' + n

    def play(rows, at, how, rand=0):
        del started[:], said[:]
        pick[0] = rand
        _call_more(m, m.word(lib_td + 12), a0=lib_td, a1=rows, a2=at & 0xffffffff, a3=how,
                   more=(PSYMS['pod_start_player'], 0))
        return (started[0] if started else None), list(said)

    def rows(n):
        return m.new_deque([_rec_at(m, f'td://o{i}', rid=-10 - i, meta='t\t120\t\t\t\t0') for i in range(n)])
    ten, long = rows(10), rows(500)
    on_card = lambda *ids: [(f'o{i}_q2.flac', 8) for i in ids]
    m.listing['/mnt/mmc/.m1plus/tidal/cache'] = on_card(3, 6, 450)
    m.wifi = 0
    m.call(m.word(lib_td + 32), a0=lib_td, count=BIG)  # the source looks at the card
    shuffled = [play(ten, -1, 2, r)[0] for r in (8, 4)]
    expect(shuffled == [(['o3', 'o6'], 0), (['o3', 'o6'], 1)],
           f'offline Shuffle starts on a track on the card, wrapping, and queues only those ({shuffled})')
    got = play(ten, 0, 1)[0]
    expect(got == (['o3', 'o6'], 0), f'offline Play starts at the first track on the card ({got})')
    got = play(ten, 6, 0)[0]
    expect(got == (['o3', 'o6'], 1), f'offline tap on a track on the card opens there ({got})')
    got = play(ten, 1, 0)
    expect(got == (None, ['Connect to Wi-Fi first']), f'offline tap on another row says why ({got})')
    got = play(long, -1, 2, 400)[0]
    expect(got == (['o3', 'o6', 'o450'], 2), f'offline the queue reaches every track on the card in a long list ({got})')
    probes = sum(c[0] in ('statfs', '__xstat') for c in m.calls)
    expect(probes < 10, f'offline queue checks the card once per play, independent of list size ({probes} probes)')
    got = play(rows(3), -1, 2, 1)
    expect(got == (None, ['Connect to Wi-Fi first']), f'nothing on the card: the message ({got})')
    m.wifi = 4
    got = play(ten, 0, 1)[0]
    expect(got == ([f'o{i}' for i in range(10)], 0), f'online every row is queued ({got})')


def sync_retry_tests(ctx):
    """A sync the server failed is asked again by itself, not sooner than 30 s later; a refused session is not."""
    expect = ctx.expect
    lib_td = PSYMS['lib_td']
    for code in (503, 401):
        asked = []

        def site(url, opts, code=code, asked=asked):
            if '/favorites/tracks' in url:
                asked.append(url)
            return {'code': code, 'body': b'{}'}
        m = open_home(expect, site)

        def wait(seconds):
            m.us += seconds * 1_000_000
            m.tick(4); _drain(m); m.tick(40); _drain(m)
        first = len(asked)
        wait(10)
        expect(first == 1 and len(asked) == 1, f'{code}: a failed sync is not asked again at once ({first}, {len(asked)})')
        said = b"Can't connect to the server\0" in bytes(m.u.mem_read(PSYMS['lvth'], 0x800))
        expect(said == (code == 503), f'{code}: the status line says the server could not be reached ({said})')
        wait(31)
        again = len(asked)
        wait(5)
        expect((again, len(asked)) == ((2, 2) if code == 503 else (1, 1)), f'{code}: Home retries after 30 s ({again}, {len(asked)})')
        m.destroy()

    # The source's own pages take the same decision when they read their list again
    asked = []
    m = LVTD(signed_in=True)
    m.curl_site = lambda url, opts: asked.append(url) or {'code': 503, 'body': b'{}'}
    m.thread = None

    def read():
        m.call(m.word(lib_td + 4), a0=lib_td, a1=2, a2=0, count=BIG)
        _drain(m)
        return len(asked)
    n = [read(), read()]
    m.us += 31_000_000
    n.append(read())
    expect(n == [1, 1, 2], f'the Tracks list retries only after 30 s ({n})')


def pagination_tests(ctx):
    """Multi-page playlist/favorite fetches, invalid-item offset stepping, partial-page failures, and repeats."""
    expect = ctx.expect

    # 101-track playlist and 55-track favorites fetch all pages
    m = LVTD(signed_in=True)
    def paged_site(url, opts):
        off = int(url.split('offset=')[1].split('&')[0]) if 'offset=' in url else 0
        lim = int(url.split('limit=')[1].split('&')[0]) if 'limit=' in url else 100
        if '/playlists/pl101/items' in url:
            tot = 101
            items = [{'item': {'id': 1000 + i, 'title': f'P{i}', 'duration': 60, 'artist': {'id': 1, 'name': 'A'},
                               'album': {'id': 2, 'title': 'B'}}} for i in range(off, min(tot, off + lim))]
            return {'code': 200, 'body': json.dumps({'totalNumberOfItems': tot, 'items': items}).encode()}
        if '/favorites/tracks' in url:
            tot = 55
            items = [{'item': {'id': 2000 + i, 'title': f'F{i}', 'duration': 60, 'artist': {'id': 1, 'name': 'A'},
                               'album': {'id': 2, 'title': 'B'}}} for i in range(off, min(tot, off + lim))]
            return {'code': 200, 'body': json.dumps({'totalNumberOfItems': tot, 'items': items}).encode()}
        return {'code': 200, 'body': EMPTY_BODY}
    m.curl_site = paged_site
    m.thread = None
    m.call(PSYMS['tda_fetch_playlist'], a0=m.cstr('pl101'), count=BIG)
    _drain(m)
    desc = m.alloc(8)
    n_pl = m.call(PSYMS['tda_playlist_tracks'], a0=m.cstr('pl101'), a1=desc, count=BIG)
    m.call(PSYMS['tda_free_tracks'], a0=desc, count=BIG)
    expect(n_pl == 101, f'101-track playlist paginates completely (got={n_pl})')
    m.thread = None
    m.call(PSYMS['tda_sync'], count=BIG)
    _drain(m)
    n_fav = m.call(PSYMS['tda_col_tracks'], a0=desc, count=BIG)
    m.call(PSYMS['tda_free_tracks'], a0=desc, count=BIG)
    expect(n_fav == 55, f'55-track favorites paginates past 50 (got={n_fav})')

    # Pagination with 1 invalid item in 101-item playlist: advances by raw items (100), zero duplicates
    m = LVTD(signed_in=True)
    seen_offs = []
    def bad_item_site(url, opts):
        off = int(url.split('offset=')[1].split('&')[0])
        seen_offs.append(off)
        if off == 0:
            items = [{'item': {'id': 3000 + i, 'title': f'V{i}', 'duration': 60, 'artist': {'id': 1, 'name': 'A'},
                               'album': {'id': 2, 'title': 'B'}}} for i in range(99)]
            items.append({'item': {'id': 3999}})  # invalid: missing title
            return {'code': 200, 'body': json.dumps({'totalNumberOfItems': 101, 'items': items}).encode()}
        return {'code': 200, 'body': json.dumps({'totalNumberOfItems': 101, 'items': [
            {'item': {'id': 3100, 'title': 'V100', 'duration': 60, 'artist': {'id': 1, 'name': 'A'},
                      'album': {'id': 2, 'title': 'B'}}}
        ]}).encode()}
    m.curl_site = bad_item_site
    m.thread = None
    m.call(PSYMS['tda_fetch_playlist'], a0=m.cstr('plbad'), count=BIG)
    _drain(m)
    desc = m.alloc(8)
    n_bad = m.call(PSYMS['tda_playlist_tracks'], a0=m.cstr('plbad'), a1=desc, count=BIG)
    ptr_bad = m.word(desc)
    ids_bad = [m.read_cstr(ptr_bad + i * TD_TRACK_SZ) for i in range(n_bad)]
    m.call(PSYMS['tda_free_tracks'], a0=desc, count=BIG)
    expect(seen_offs == [0, 100] and n_bad == 100 and len(set(ids_bad)) == 100 and '3100' in ids_bad,
           f'invalid item advances offset by 100 with 100 unique IDs (offs={seen_offs}, n={n_bad}, uniq={len(set(ids_bad))})')

    # Partial fetch (HTTP 503 on page 2) fails cleanly and does NOT cache partial tracks as TD_ST_OK
    m = LVTD(signed_in=True)
    def partial_503_site(url, opts):
        off = int(url.split('offset=')[1].split('&')[0])
        if off == 0:
            items = [{'item': {'id': 4000 + i, 'title': f'S{i}', 'duration': 60, 'artist': {'id': 1, 'name': 'A'},
                               'album': {'id': 2, 'title': 'B'}}} for i in range(100)]
            return {'code': 200, 'body': json.dumps({'totalNumberOfItems': 150, 'items': items}).encode()}
        return {'code': 503, 'body': b'{"status":503}'}
    m.curl_site = partial_503_site
    m.thread = None
    m.call(PSYMS['tda_fetch_playlist'], a0=m.cstr('pl503'), count=BIG)
    _drain(m)
    desc503 = m.alloc(8)
    n_503 = m.call(PSYMS['tda_playlist_tracks'], a0=m.cstr('pl503'), a1=desc503, count=BIG)
    st_503 = m.call(PSYMS['tda_state'], a0=2, a1=m.cstr('pl503'), a2=0, count=BIG)  # TD_K_PLAYLIST = 2
    expect(st_503 == 3 and n_503 == 0, f'HTTP 503 on page 2 fails instead of caching partial list (st={st_503}, n={n_503})')

    # Intentional playlist repeats [1, 2, 1, 3] are preserved
    m = LVTD(signed_in=True)
    m.curl_site = lambda url, opts: {'code': 200, 'body': json.dumps({'totalNumberOfItems': 4, 'items': [
        {'item': {'id': tid, 'title': f'R{tid}', 'duration': 60, 'artist': {'id': 1, 'name': 'A'},
                  'album': {'id': 2, 'title': 'B'}}} for tid in (1, 2, 1, 3)
    ]}).encode()}
    m.thread = None
    m.call(PSYMS['tda_fetch_playlist'], a0=m.cstr('plrep'), count=BIG)
    _drain(m)
    desc_rep = m.alloc(8)
    n_rep = m.call(PSYMS['tda_playlist_tracks'], a0=m.cstr('plrep'), a1=desc_rep, count=BIG)
    ptr_rep = m.word(desc_rep)
    ids_rep = [m.read_cstr(ptr_rep + i * TD_TRACK_SZ) for i in range(n_rep)]
    m.call(PSYMS['tda_free_tracks'], a0=desc_rep, count=BIG)
    expect(ids_rep == ['1', '2', '1', '3'], f'playlist preserves intentional duplicate tracks ({ids_rep})')

    # More favourites than 20 pages hold, and a server that answers a row at a time
    def tracks_page(url, total, per):
        off = int(url.split('offset=')[1].split('&')[0])
        items = [{'item': {'id': 5000 + i, 'title': f'T{i}', 'duration': 60}} for i in range(off, min(total, off + per))]
        return {'code': 200, 'body': json.dumps({'totalNumberOfItems': total, 'items': items}).encode()}
    for total, per, want in ((1050, 50, 1050), (100000, 1, 60)):
        asked = []

        def site(url, opts):
            if '/favorites/tracks' not in url:
                return {'code': 200, 'body': EMPTY_BODY}
            asked.append(url)
            return tracks_page(url, total, per)
        m = LVTD(signed_in=True)
        m.curl_site = site
        m.thread = None
        m.call(PSYMS['tda_sync'], count=BIG); _drain(m)
        desc = m.alloc(8)
        n = m.call(PSYMS['tda_col_tracks'], a0=desc, count=BIG)
        expect(n == want, f'{total} favourites at {per} a page: {want} are kept ({n}, {len(asked)} requests)')

    # A later page fails: an Explore list shows what it has, a sync takes nothing, a refused session nothing either
    def fail_second(code):
        def site(url, opts):
            if 'oauth2/token' in url or ('offset=' in url and 'offset=0' not in url.split('&')[-1]):
                return {'code': code, 'body': b'{}'}
            if '/featured/new/tracks' in url or '/favorites/tracks' in url:
                return tracks_page(url, 150, 40)
            return {'code': 200, 'body': EMPTY_BODY}
        return site
    for code in (503, 401):
        m = LVTD(signed_in=True)
        m.curl_site = fail_second(code)
        m.thread = None
        m.call(PSYMS['tda_fetch_explore'], a0=1 | TD_EX_WHOLE, a1=m.cstr(''), count=BIG); _drain(m)
        desc = m.alloc(8)
        n = m.call(PSYMS['tda_explore_tracks'], a0=1, a1=m.cstr(''), a2=desc, count=BIG)
        st = m.call(PSYMS['tda_state'], a0=7, a1=m.cstr('1:'), a2=0, count=BIG)  # TD_K_EXPLORE
        expect((st, n) == (3, 40 if code == 503 else 0), f'{code} on page 2 of Explore keeps the pages before it ({st}, {n})')
        m.call(PSYMS['tda_sync'], count=BIG); _drain(m)
        n = m.call(PSYMS['tda_col_tracks'], a0=desc, count=BIG)
        expect(n == 0 and '/mnt/mmc/.m1plus/tidal/col.idx' not in m.fs, f'{code} on page 2 of a sync takes nothing ({n})')


def waiting_song_tests(ctx):
    """A song tapped while a long list is read gets its address before the list's next page."""
    expect = ctx.expect
    PLAYURL, FILL, WAIT = 15, 1, 2   # TD_J_PLAYURL, SLOT_FILL, SLOT_WAIT
    m = LVTD(signed_in=True); m.thread = None
    asked, slot = [], [0]
    def site(url, opts):
        asked.append('song' if '/tracks/song77/' in url else url.split('offset=')[1].split('&')[0])
        if asked[-1] == 'song': return {'code': 404, 'body': b'{}'}
        if asked == ['0']: m.setword(slot[0], WAIT)
        items = [{'item': {'id': int(asked[-1]) + i, 'title': 'T', 'duration': 60, 'artist': {'id': 1, 'name': 'A'}, 'album': {'id': 2, 'title': 'B'}}} for i in range(100)]
        return {'code': 200, 'body': json.dumps({'totalNumberOfItems': 300, 'items': items}).encode()}
    m.curl_site = site
    m.call(PSYMS['tda_fetch_playlist'], a0=m.cstr('long'), count=BIG)
    m.call(PSYMS['tda_fetch_album'], a0=m.cstr('song77'), count=BIG)   # (its slot becomes the song's, held back until the first page is there)
    slot[0] = PSYMS['td'] + bytes(m.u.mem_read(PSYMS['td'], 16384)).index(b'song77\0') - 16   # (td_slot_t.id)
    m.setword(slot[0], FILL); m.setword(slot[0] + 8, PLAYURL)
    _drain(m)
    expect(asked == ['0', 'song', '100', '200'], f'the song goes between two pages ({asked})')


def lyrics_tests(ctx):
    """A TIDAL song's lyrics: asked for as it starts, timed before plain, on the lyrics side once they are there; the Pod's reader has the same text."""
    expect = ctx.expect
    lrc = '[00:27.30] MMMMMM\n[00:20.00] MM\n[00:31.05] \n[00:35.00] MMM'
    bodies = {'timed': {'lyrics': 'words', 'subtitles': lrc}, 'plain': {'lyrics': 'One\n\n\nTwo [x2]\nThree', 'subtitles': None}, 'blank': {'lyrics': ' ', 'subtitles': ''}}
    asked = []
    def site(url, opts):
        name = url.split('/tracks/')[1].split('/')[0] if '/tracks/' in url else ''
        if '/lyrics?' not in url: return {'code': 200, 'body': _pb_body()}
        asked.append(name)
        if name == 'offline' and asked.count(name) == 1: return {'code': 500, 'body': b''}
        return {'code': 200, 'body': json.dumps(bodies[name]).encode()} if name in bodies else {'code': 404, 'body': b'{}'}
    m = LVTD(signed_in=True); m.thread = None; m.curl_site = site
    tr = m.alloc(TD_TRACK_SZ)
    size = m.alloc(8)
    def start(name):
        m.u.mem_write(tr, b'\0' * TD_TRACK_SZ); m.u.mem_write(tr, name.encode() + b'\0')
        rec = _rec_at(m, 'td://' + name, rid=m.call(PSYMS['tda_queue_add'], a0=tr), title=name)
        _set_playing(m, rec)
        m.call(PSYMS['td_start_player'], count=BIG); _drain(m)
        return rec
    def text(rec):
        p = m.call(PSYMS['lt_track'], a0=rec, a1=size, a2=size + 4, count=BIG)
        return m.read_cstr(p) if p else None
    got = {n: text(start(n)) for n in ('timed', 'plain', 'blank', 'none')}
    expect(got == {'timed': lrc, 'plain': bodies['plain']['lyrics'], 'blank': None, 'none': None} and asked == ['timed', 'plain', 'blank', 'none'], f'the timed text, else the plain one, else nothing ({got}, {asked})')
    asked.clear(); rec = start('none'); start('none')
    expect(asked == [], f'a song that has none is not asked for again while it is on ({asked})')
    rec = start('offline'); first = text(rec); start('offline')
    expect(first is None and asked == ['offline'] * 2, f'a failed request is made again when the song starts again ({asked})')

    def rows(s):
        buf, row = m.cstr(s), m.alloc(8 * 400)
        n = m.call(PSYMS['ly_lrc_rows'], a0=buf, a1=row, a2=400, a3=size, count=BIG)
        return [(m.word(row + 8 * i), m.read_cstr(m.word(row + 8 * i + 4)).strip()) for i in range(n)], m.word(size)
    expect(rows(lrc) == ([(20000, 'MM'), (27300, 'MMMMMM'), (31050, ''), (35000, 'MMM')], 0), f'the lines by time, with their hundredths ({rows(lrc)})')
    expect(rows('[ar:X]\n[00:01.5][01:02]A\r\nno tag\n[00:03.123]B')[0] == [(1500, 'A'), (3123, 'B'), (62000, 'A')], f'a line with two times stands twice, one without a time is dropped ({rows("[ar:X]" + chr(10) + "[00:01.5][01:02]A")})')
    expect(rows(bodies['plain']['lyrics']) == ([(0, 'One'), (1000, ''), (2000, 'Two [x2]'), (3000, 'Three')], 1), f'plain text: a line each, one blank between verses ({rows(bodies["plain"]["lyrics"])})')

    # On the page: stock has no lines for it, and ours come while it is open
    m = L.playing(lines=[]); m.pt = (28, 200, 1); m.wifi = 4
    m.fs['/mnt/data/tidal.conf'] = _signed_conf_bytes(); m.curl_site = site; m.thread = None
    tr = m.alloc(TD_TRACK_SZ); m.u.mem_write(tr, b'\0' * TD_TRACK_SZ); m.u.mem_write(tr, b'timed\0')
    m.setword(m.call(PSYMS['cc_playing']) + O['REC_PATH'], m.cstr('td://timed'))
    m.tick(40); m.settle(); m.swipe(250, 90, 6, y=200); m.settle(); m.tick(80)
    before = L.current(m)
    m.call(PSYMS['td_ask_lyrics'], a0=m.cstr('timed'), count=BIG); _drain(m); m.tick(40); m.settle()
    expect(before == 0 and L.current(m) > 0, f'the lyrics side shows them once they are there ({before}, {L.current(m)})')
    m.pt = (36, 200, 1); m.tick(40); m.settle(); short = L.current(m)
    m.pt = (28, 200, 1); m.tick(40); m.settle()
    expect(0 < short < L.current(m), f'and follows the song ({short}, {L.current(m)})')
    m.swipe(250, 90, 6, y=200); m.settle(); m.tick(60)
    facts = bytes(m.u.mem_read(PSYMS['lvin'] + 16, 1536)).split(b'\0')
    expect(b'FLAC' in facts and b'Unknown' not in facts, f'the track information has no row for a size nobody knows ({[t for t in facts if t][:9]})')
    m.destroy()


def cache_tests(ctx):
    """Detail LRU eviction status reset and preservation of collection caches on partial sync failure."""
    expect = ctx.expect
    lib_td = PSYMS['lib_td']

    # Detail cache eviction clears stale status so reopening re-fetches
    m = LVTD(signed_in=True)
    alb_hits = {}
    def alb_site(url, opts):
        aid = url.split('/albums/')[1].split('/')[0]
        alb_hits[aid] = alb_hits.get(aid, 0) + 1
        return {'code': 200, 'body': json.dumps({'totalNumberOfItems': 1, 'items': [
            {'id': f'tr-{aid}', 'title': f'Track {aid}', 'duration': 120, 'artist': {'id': 1, 'name': 'A'},
             'album': {'id': aid, 'title': f'Alb {aid}'}}
        ]}).encode()}
    m.curl_site = alb_site
    list_fn = m.word(lib_td + 4)
    recs = [_rec_at(m, f'td://alb{i}', title=f'Alb {i}') for i in range(13)]
    for i in range(13):
        m.thread = None
        m.call(list_fn, a0=lib_td, a1=2, a2=recs[i], count=BIG)
        _drain(m)
    expect(m.call(PSYMS['tda_state'], a0=1, a1=m.cstr('alb0'), a2=0, count=BIG) == 0,
           'evicted album status is cleared back to TD_ST_NONE')
    m.thread = None
    m.call(list_fn, a0=lib_td, a1=2, a2=recs[0], count=BIG)
    _drain(m)
    q0 = m.call(list_fn, a0=lib_td, a1=2, a2=recs[0], count=BIG)
    expect(alb_hits.get('alb0', 0) == 2 and q0 != 0 and len(m.deques.get(q0, [])) == 1,
           f'reopening evicted alb0 re-fetches and returns its tracks (hits={alb_hits.get("alb0")})')

    # Collection sync preserves cached albums when a later sync hits HTTP 503 on album page 2
    m = LVTD(signed_in=True)
    fail_al_p2 = [False]
    def sync_cache_site(url, opts):
        off = int(url.split('offset=')[1].split('&')[0]) if 'offset=' in url else 0
        lim = int(url.split('limit=')[1].split('&')[0]) if 'limit=' in url else 50
        if '/favorites/albums' in url:
            if fail_al_p2[0] and off > 0:
                return {'code': 503, 'body': b'{"status":503}'}
            items = [{'item': {'id': 6000 + i, 'title': f'Al{i}', 'artist': {'id': 1, 'name': 'A'}, 'numberOfTracks': 5}}
                     for i in range(off, min(51, off + lim))]
            return {'code': 200, 'body': json.dumps({'totalNumberOfItems': 51, 'items': items}).encode()}
        return {'code': 200, 'body': EMPTY_BODY}
    m.curl_site = sync_cache_site
    m.thread = None
    m.call(PSYMS['tda_sync'], count=BIG)
    _drain(m)
    desc_al = m.alloc(8)
    n_al1 = m.call(PSYMS['tda_col_albums'], a0=desc_al, count=BIG)
    m.call(PSYMS['tda_free_albums'], a0=desc_al, count=BIG)
    expect(n_al1 == 51 and m.call(PSYMS['tda_state'], a0=0, a1=m.cstr(''), a2=0, count=BIG) == 2,
           f'initial sync caches all 51 albums (n={n_al1})')
    fail_al_p2[0] = True
    m.thread = None
    m.call(PSYMS['tda_sync'], count=BIG)
    _drain(m)
    n_al2 = m.call(PSYMS['tda_col_albums'], a0=desc_al, count=BIG)
    m.call(PSYMS['tda_free_albums'], a0=desc_al, count=BIG)
    st_al2 = m.call(PSYMS['tda_state'], a0=0, a1=m.cstr(''), a2=0, count=BIG)
    expect(n_al2 == 51 and st_al2 == 3,
           f'failed album page 2 preserves 51 cached albums and reports TD_ST_FAIL (n={n_al2}, st={st_al2})')

    # An HTTP 200 /favorites/ids body without a TRACK array keeps the cached stars; only a real [] clears them
    m = LVTD(signed_in=True)
    ids_body = [b'{"TRACK":[101,202]}']
    def fav_ids_site(url, opts):
        if '/favorites/ids' in url:
            return {'code': 200, 'body': ids_body[0]}
        return {'code': 200, 'body': EMPTY_BODY}
    m.curl_site = fav_ids_site
    code_out = m.alloc(4)
    def sync_ids(body):
        ids_body[0] = body
        m.thread = None
        m.call(PSYMS['tda_sync'], count=BIG)
        _drain(m)
        st = m.call(PSYMS['tda_state'], a0=0, a1=m.cstr(''), a2=code_out, count=BIG)
        stars = [m.call(PSYMS['tda_is_fav_track'], a0=m.cstr(i), count=BIG) for i in ('101', '202')]
        return st, m.word(code_out), stars
    got = sync_ids(b'{"TRACK":[101,202]}')
    expect(got == (2, 0, [1, 1]), f'initial sync populates favorite IDs ({got})')
    for body in (b'{"TRACK":[101,', b'{"TRACK":"broken"}', b'{"TRACK":null}', b'{"status":503}'):
        got = sync_ids(body)
        expect(got == (3, 0x100000000 - 7, [1, 1]),
               f'/favorites/ids {body.decode()} keeps old stars and reports TD_PARSE ({got})')
    got = sync_ids(b'{"TRACK":[]}')
    expect(got == (2, 0, [0, 0]), f'an empty TRACK array clears the stars ({got})')


def favorite_tests(ctx):
    """Optimistic star rollback on HTTP 403, toggle races, and >16 concurrent pending stars."""
    expect = ctx.expect

    # A star changes how rows look, not which there are: no page reads its list again for one
    m = LVTD(signed_in=True)
    m.curl_site = lambda url, opts: {'code': 200, 'body': EMPTY_BODY}; m.thread = None
    gens = lambda: [m.call(PSYMS[f], count=BIG) for f in ('tda_gen', 'tda_gen_rows')]
    at = [gens()]
    m.call(PSYMS['tda_star_track'], a0=m.cstr('t1'), a1=1, count=BIG); _drain(m); at.append(gens())
    m.call(PSYMS['tda_sync'], count=BIG); _drain(m); at.append(gens())
    expect(at[0][0] < at[1][0] < at[2][0] and at[0][1] == at[1][1] < at[2][1], f'a star moves the generation, a sync the rows\' too ({at})')

    # The collection's tracks are the favourites: a star on each would say nothing
    frames = []
    for ids in ([], [str(900 + i) for i in range(14)]):
        m = open_home(expect, lambda url, opts: {'code': 200, 'body': json.dumps({'TRACK': ids}).encode() if '/favorites/ids' in url else collection(url, [])})
        starred = m.call(PSYMS['tda_is_fav_track'], a0=m.cstr('900'), count=BIG)
        names = [c[0] for c in m.tap_at(80, HOME_TILES + 27 + 60)]; m.top_main = m.windows['m1plus_lvgl']; arrive(m)
        frames.append((starred, 'window_open' in names, m.frame())); m.destroy()
    expect([f[:2] for f in frames] == [(0, True), (1, True)] and frames[0][2] == frames[1][2], f'no star beside each track of the collection ({[f[:2] for f in frames]})')

    # Failed favorite rolls back optimistic star on HTTP 403
    m = LVTD(signed_in=True)
    m.curl_site = lambda url, opts: {'code': 403, 'body': b'{"status":403}'}
    m.thread = None
    expect(m.call(PSYMS['tda_star_track'], a0=m.cstr('t99'), a1=1, count=BIG) == 0, 'tda_star_track enqueues')
    expect(m.call(PSYMS['tda_is_fav_track'], a0=m.cstr('t99'), count=BIG) == 1, 'optimistic star set before worker')
    _drain(m)
    expect(m.call(PSYMS['tda_is_fav_track'], a0=m.cstr('t99'), count=BIG) == 0, 'HTTP 403 rolls back optimistic star')

    # Favorite rollback race: star then unstar before worker finishes
    m = LVTD(signed_in=True)
    m.curl_site = lambda url, opts: {'code': 403, 'body': b'{"status":403}'}
    m.thread = None
    m.call(PSYMS['tda_star_track'], a0=m.cstr('race1'), a1=1, count=BIG)
    m.call(PSYMS['tda_star_track'], a0=m.cstr('race1'), a1=0, count=BIG)
    _drain(m)
    expect(m.call(PSYMS['tda_is_fav_track'], a0=m.cstr('race1'), count=BIG) == 0,
           'favorite+unfavorite both 403 leaves track unstarred')
    m.curl_site = lambda url, opts: {'code': 200, 'body': b'{}'} if opts.get(10036) == 'POST' else {'code': 403, 'body': b'{}'}
    m.thread = None
    m.call(PSYMS['tda_star_track'], a0=m.cstr('race2'), a1=1, count=BIG)
    m.call(PSYMS['tda_star_track'], a0=m.cstr('race2'), a1=0, count=BIG)
    _drain(m)
    expect(m.call(PSYMS['tda_is_fav_track'], a0=m.cstr('race2'), count=BIG) == 1,
           'favorite 200 + unfavorite 403 leaves track starred')

    # >16 concurrent pending stars (20 distinct tracks) all roll back on HTTP 403
    m = LVTD(signed_in=True)
    m.curl_site = lambda url, opts: {'code': 403, 'body': b'{"status":403}'}
    m.thread = None
    for i in range(20):
        m.call(PSYMS['tda_star_track'], a0=m.cstr(f'ps{i}'), a1=1, count=BIG)
    _drain(m)
    still_starred = [i for i in range(20) if m.call(PSYMS['tda_is_fav_track'], a0=m.cstr(f'ps{i}'), count=BIG)]
    expect(still_starred == [], f'all 20 concurrent pending stars roll back on 403 (left={still_starred})')

    # Favorite albums, artists and playlists: sync loads IDs, POST/DELETE toggle, 403 rolls back, own playlist is non-favoriteable
    m = LVTD(signed_in=True)
    calls = []
    def fav_all_site(url, opts):
        meth = opts.get(10036) or 'GET'
        body = m.read_cstr(opts[10015]) if opts.get(10015) else ''
        calls.append((meth, url, body))
        if '/favorites/ids' in url:
            return {'code': 200, 'body': b'{"TRACK":[1],"ALBUM":[100],"ARTIST":[200],"PLAYLIST":["pl-fav"]}'}
        if '/users/7/playlists?' in url:
            return {'code': 200, 'body': json.dumps({'items': [{'uuid': 'pl-own', 'title': 'Mine', 'creator': {'id': 7, 'name': 'alice'}, 'numberOfTracks': 2}]}).encode()}
        if '/favorites/playlists?' in url:
            return {'code': 200, 'body': json.dumps({'items': [{'uuid': 'pl-fav', 'title': 'Liked', 'creator': {'id': 0, 'name': 'TIDAL'}, 'numberOfTracks': 5}]}).encode()}
        if '/favorites/albums?' in url and meth == 'GET':
            return {'code': 200, 'body': json.dumps({'items': [{'item': {'id': 100, 'title': 'Alb100', 'artist': {'id': 200, 'name': 'Art200'}, 'numberOfTracks': 8}}]}).encode()}
        if '/favorites/artists?' in url and meth == 'GET':
            return {'code': 200, 'body': json.dumps({'items': [{'item': {'id': 200, 'name': 'Art200'}}]}).encode()}
        if 'fail-alb' in url or 'fail-alb' in body:
            return {'code': 403, 'body': b'{"status":403}'}
        return {'code': 200, 'body': EMPTY_BODY}
    m.curl_site = fav_all_site
    m.thread = None
    m.call(PSYMS['tda_sync'], count=BIG)
    _drain(m)
    expect((m.call(PSYMS['tda_is_fav'], a0=1, a1=m.cstr('100')),
            m.call(PSYMS['tda_is_fav'], a0=2, a1=m.cstr('200')),
            m.call(PSYMS['tda_is_fav'], a0=3, a1=m.cstr('pl-fav')),
            m.call(PSYMS['tda_is_fav'], a0=3, a1=m.cstr('pl-own'))) == (1, 1, 1, 0),
           'sync loads favorite album, artist and playlist IDs')
    lib_td = PSYMS['lib_td']
    row_fn, act_fn, list_fn = m.word(lib_td + 24), m.word(lib_td + 28), m.word(lib_td + 4)
    ls_row = m.alloc(20)
    # Own playlist reports fav == -1, editorial playlist reports fav == 1
    pl_q = m.call(list_fn, a0=lib_td, a1=3, a2=0, count=BIG)
    pl_favs = {}
    for rec in m.deques[pl_q]:
        m.call(row_fn, a0=lib_td, a1=rec, a2=ls_row, count=BIG)
        pl_favs[m.read_cstr(m.word(rec + O['REC_PATH']))] = struct.unpack('<i', bytes(m.u.mem_read(ls_row + 12, 4)))[0]
    expect(pl_favs == {'td://pl-own': -1, 'td://pl-fav': 1}, f'own playlist is non-favoriteable (-1), saved playlist is 1 ({pl_favs})')
    # Favorite & unfavorite album/artist/playlist through lib_td.act
    calls.clear()
    alb_rec = _rec_at(m, 'td://101', meta='a\t\t200\t8\t2000', title='NewAlb')
    art_rec = _rec_at(m, 'td://201', meta='r\t', title='NewArt')
    pl_rec = _rec_at(m, 'td://pl-new', meta='p\t\t5\t900\t0', title='NewPL')
    m.thread = None
    for rec in (alb_rec, art_rec, pl_rec):
        expect(m.call(act_fn, a0=lib_td, a1=rec, a2=3, count=BIG) == 0, 'LS_ACT_FAVORITE queues')
    _drain(m)
    post_hits = [(meth, url.split('?')[0].split('/v1')[1], body) for meth, url, body in calls if meth == 'POST']
    expect(post_hits == [
        ('POST', '/users/7/favorites/albums', 'albumId=101'),
        ('POST', '/users/7/favorites/artists', 'artistId=201'),
        ('POST', '/users/7/favorites/playlists', 'uuid=pl-new'),
    ], f'favorite album/artist/playlist send exact POST payloads ({post_hits})')
    # Unfavoriting album 100 removes it from collection cache immediately
    calls.clear()
    alb100 = _rec_at(m, 'td://100', meta='a\t\t200\t8\t2000', title='Alb100')
    m.thread = None
    expect(m.call(act_fn, a0=lib_td, a1=alb100, a2=5, count=BIG) == 0, 'LS_ACT_UNFAVORITE queues')
    _drain(m)
    desc = m.alloc(8)
    n_al = m.call(PSYMS['tda_col_albums'], a0=desc, count=BIG)
    m.call(PSYMS['tda_free_albums'], a0=desc, count=BIG)
    del_hits = [(meth, url.split('?')[0].split('/v1')[1]) for meth, url, _ in calls if meth == 'DELETE']
    expect(del_hits == [('DELETE', '/users/7/favorites/albums/100')] and n_al == 0 and m.call(PSYMS['tda_is_fav'], a0=1, a1=m.cstr('100')) == 0,
           f'unfavorite album sends DELETE and drops from collection ({del_hits}, n={n_al})')
    # Rollback on 403 for album favorite
    m.thread = None
    m.call(PSYMS['tda_star'], a0=1, a1=m.cstr('fail-alb'), a2=1, count=BIG)
    _drain(m)
    expect(m.call(PSYMS['tda_is_fav'], a0=1, a1=m.cstr('fail-alb')) == 0, 'HTTP 403 rolls back album favorite')

    # An un-starred track leaves the Tracks list and col.idx at once, without a new sync
    m = LVTD(signed_in=True)
    m.curl_site = lambda url, opts: {'code': 200, 'body': collection(url)}
    m.thread = None
    m.call(PSYMS['tda_sync'], count=BIG); _drain(m)
    desc = m.alloc(8)

    def ids(m, desc):
        n = m.call(PSYMS['tda_col_tracks'], a0=desc, count=BIG)
        return [m.read_cstr(m.word(desc) + i * TD_TRACK_SZ) for i in range(n)]
    rows_gen = m.call(PSYMS['tda_gen_rows'], count=BIG)
    m.call(PSYMS['tda_star_track'], a0=m.cstr('903'), a1=0, count=BIG); _drain(m)
    left = ids(m, desc)
    expect(len(left) == 13 and '903' not in left and m.call(PSYMS['tda_gen_rows'], count=BIG) != rows_gen
           and m.call(PSYMS['tda_sync_due'], count=BIG) == 0, f'un-starred track leaves the list ({left})')
    later = LVTD(signed_in=True)
    later.fs['/mnt/mmc/.m1plus/tidal/col.idx'] = m.fs['/mnt/mmc/.m1plus/tidal/col.idx']
    kept = ids(later, later.alloc(8))
    expect(kept == left, f'and col.idx no longer holds it ({kept})')
    m.call(PSYMS['tda_star_track'], a0=m.cstr('903'), a1=1, count=BIG); _drain(m)
    expect(m.call(PSYMS['tda_sync_due'], count=BIG) == 1, 'starring it again asks for a sync, which brings it back')


def stream_info_tests(ctx):
    expect = ctx.expect
    # playbackinfopostpaywall specs -> tda_stream_info -> songinfo_probe (Hi-Res 24/96, DASH->LOSSLESS fallback 16/44.1, AAC HIGH)
    m = R.machine()
    m.wifi = 4
    m.fs['/mnt/data/tidal.conf'] = _signed_conf_bytes()
    m.call(PSYMS['tda_quality_set'], a0=3, count=BIG)  # HI_RES
    pb_bodies = {
        'hires1': json.dumps({
            'audioQuality': 'HI_RES', 'bitDepth': 24, 'sampleRate': 96000,
            'manifestMimeType': 'application/vnd.tidal.bts',
            'manifest': base64.b64encode(json.dumps({'mimeType': 'audio/flac', 'codecs': 'flac', 'urls': ['https://cdn.tidal.com/h1.flac']}).encode()).decode(),
        }).encode(),
        'dash1': {
            'HI_RES': json.dumps({'audioQuality': 'HI_RES', 'manifestMimeType': 'application/dash+xml', 'manifest': base64.b64encode(b'<MPD/>').decode()}).encode(),
            'LOSSLESS': json.dumps({
                'audioQuality': 'LOSSLESS', 'bitDepth': 16, 'sampleRate': 44100,
                'manifestMimeType': 'application/vnd.tidal.bts',
                'manifest': base64.b64encode(json.dumps({'mimeType': 'audio/flac', 'codecs': 'flac', 'urls': ['https://cdn.tidal.com/l1.flac']}).encode()).decode(),
            }).encode(),
        },
        'aac1': json.dumps({
            'audioQuality': 'HIGH', 'manifestMimeType': 'application/vnd.tidal.bts',
            'manifest': base64.b64encode(json.dumps({'mimeType': 'audio/mp4', 'codecs': 'mp4a.40.2', 'urls': ['https://cdn.tidal.com/a1.m4a']}).encode()).decode(),
        }).encode(),
    }
    def spec_site(url, opts):
        tid = url.split('/tracks/')[1].split('/')[0]
        if '/lyrics' in url: return {'code': 404, 'body': b'{}'}
        entry = pb_bodies[tid]
        if isinstance(entry, dict):
            q = 'LOSSLESS' if 'audioquality=LOSSLESS' in url else 'HI_RES'
            return {'code': 200, 'body': entry[q]}
        return {'code': 200, 'body': entry}
    m.curl_site = spec_site
    meta_buf = m.alloc(sibling('songinfo').META_SIZE)
    def probe(rec):
        m.call(PSYMS['songinfo_probe'], a0=rec, a1=meta_buf, count=BIG)
        # songinfo_meta_t: title[200], artist[200], album[200], path[1100], fmt[16], rate[32], bits[16], br[24]
        return tuple(m.read_cstr(meta_buf + off) for off in (1700, 1716, 1748, 1764))
    # Before playback: hires track at HI_RES shows FLAC with empty rate/bits
    rec_hr = _rec_at(m, 'td://hires1', meta='t\t240\t\t1\t2\t1', title='HR')
    expect(probe(rec_hr) == ('FLAC', '', '', ''), f'unplayed hi-res track leaves rate/bits empty ({probe(rec_hr)})')
    # Play hires1 -> Song Info shows real 24-bit / 96 kHz FLAC
    for tid, expect_spec in (('hires1', ('FLAC', '96 kHz', '24-bit', '')),
                             ('dash1', ('FLAC', '44.1 kHz', '16-bit', '')),
                             ('aac1', ('AAC', '', '', '320 kbps'))):
        tr = m.alloc(TD_TRACK_SZ)
        m.u.mem_write(tr, b'\0' * TD_TRACK_SZ)
        m.u.mem_write(tr, tid.encode() + b'\0')
        rid = m.call(PSYMS['tda_queue_add'], a0=tr)
        qrec = _rec_at(m, f'td://{tid}', rid=rid, meta='t\t240\t\t1\t2\t1', title=tid)
        _set_playing(m, qrec)
        m.thread = None; m.timers.clear()
        m.call(PSYMS['td_start_player'])
        _drain(m)
        tick_cb = [cb for cb, _ in m.timers if cb == PSYMS['td_play_tick']][0]
        m.call(tick_cb, a0=0, count=BIG)
        got = probe(qrec)
        expect(got == expect_spec, f'{tid} playbackinfopostpaywall specs flow into Song Info ({got} vs {expect_spec})')
    # Changing quality invalidates cached stream specs
    m.call(PSYMS['tda_quality_set'], a0=2, count=BIG)
    expect(probe(rec_hr) == ('FLAC', '44.1 kHz', '16-bit', ''), f'quality change invalidates cached stream specs ({probe(rec_hr)})')


def search_playlists_tests(ctx):
    expect = ctx.expect
    lib_td = PSYMS['lib_td']
    # TIDAL Search includes Playlists chip (5 chips), fetches types=...,PLAYLISTS, and opens playlist on tap
    m = LVTD(signed_in=True)
    asked = []
    def sr_site(url, opts):
        asked.append(url)
        if '/search/' in url:
            return {'code': 200, 'body': json.dumps({
                'tracks': {'items': [{'id': 901, 'title': 'Chill Song', 'duration': 200, 'artist': {'id': 1, 'name': 'A'}, 'album': {'id': 2, 'title': 'B'}}]},
                'albums': {'items': []},
                'artists': {'items': []},
                'playlists': {'items': [{'uuid': 'pl-sr-1', 'title': 'Chill Beats', 'creator': {'id': 0, 'name': 'TIDAL'}, 'squareImage': COVER_ID % 0, 'numberOfTracks': 25, 'duration': 5000}]},
            }).encode()}
        return {'code': 200, 'body': EMPTY_BODY}
    m.curl_site = sr_site
    m.thread = None
    expect(m.call(PSYMS['se_eng_open'], a0=0, a1=lib_td, count=BIG) == 0, 'TIDAL search engine opens')
    expect(m.call(PSYMS['se_eng_hi'], count=BIG) == 5, 'TIDAL search exposes all 5 chips including Playlists')
    m.call(PSYMS['se_eng_apply'], a0=m.cstr('chill'), count=BIG)
    _drain(m)
    m.call(PSYMS['se_eng_poll'], count=BIG)
    expect(any('PLAYLISTS' in u for u in asked), f'TIDAL search requests PLAYLISTS type ({asked})')
    m.call(PSYMS['se_eng_chip'], a0=4, count=BIG)  # SEARCH_PLAYLISTS = 4
    expect(m.call(PSYMS['se_eng_nrows'], count=BIG) == 1, 'Playlists chip shows matching playlist')
    kind_out, tbuf, sbuf = m.alloc(4), m.alloc(160), m.alloc(160)
    _call_more(m, PSYMS['se_eng_row'], a0=0, a1=kind_out, a2=0, a3=tbuf, more=(sbuf, 0))
    expect((m.word(kind_out), m.read_cstr(tbuf), m.read_cstr(sbuf).encode('latin-1').decode('utf-8')) == (3, 'Chill Beats', 'Playlist \u00b7 TIDAL'),
           f'playlist search row carries creator subtitle ({m.word(kind_out)}, {m.read_cstr(tbuf)}, {m.read_cstr(sbuf)})')
    m.call(PSYMS['se_eng_close'], count=BIG)

    # Regression: m1_urlenc must NUL-terminate an uninitialized buffer so TIDAL search queries carry no stack garbage
    buf = m.alloc(64)
    m.u.mem_write(buf, b'Z' * 64)
    n = m.call(PSYMS['m1_urlenc'], a0=buf, a1=64, a2=0, a3=m.cstr('You & Me'), count=BIG)
    expect(n == len('You%20%26%20Me') and m.read_cstr(buf) == 'You%20%26%20Me',
           f'm1_urlenc NUL-terminates dirty buffer ({n}, {m.read_cstr(buf)!r})')

    # Regression: td_run_search sends exact query without trailing garbage, and Top Results interleaves all 4 kinds
    m2 = LVTD(signed_in=True)
    asked2 = []
    def sr_many(url, opts):
        asked2.append(url)
        if '/search/' in url:
            return {'code': 200, 'body': json.dumps({
                'artists': {'items': [{'id': i + 1, 'name': f'Artist {i}'} for i in range(35)]},
                'albums': {'items': [{'id': i + 100, 'title': f'Album {i}', 'artist': {'id': 1, 'name': 'Art'}} for i in range(5)]},
                'playlists': {'items': [{'uuid': f'pl-{i}', 'title': f'Playlist {i}', 'creator': {'id': 0, 'name': 'TIDAL'}} for i in range(5)]},
                'tracks': {'items': [{'id': i + 1000, 'title': f'Track {i}', 'duration': 200, 'artist': {'id': 1, 'name': 'Art'}, 'album': {'id': 100, 'title': 'Album 0'}} for i in range(5)]},
            }).encode()}
        return {'code': 200, 'body': EMPTY_BODY}
    m2.curl_site = sr_many
    m2.thread = None
    expect(m2.call(PSYMS['se_eng_open'], a0=0, a1=lib_td, count=BIG) == 0, 'TIDAL search engine opens (2)')
    m2.call(PSYMS['se_eng_apply'], a0=m2.cstr('You'), count=BIG)
    _drain(m2)
    m2.call(PSYMS['se_eng_poll'], count=BIG)
    expect(any('/search/?query=You&countryCode=' in u for u in asked2), f'exact query=You sent without garbage ({asked2})')
    nrows = m2.call(PSYMS['se_eng_nrows'], count=BIG)
    kbuf, tbuf2, sbuf2 = m2.alloc(4), m2.alloc(160), m2.alloc(160)
    top4 = []
    for i in range(4):
        _call_more(m2, PSYMS['se_eng_row'], a0=i, a1=kbuf, a2=0, a3=tbuf2, more=(sbuf2, 0))
        top4.append((m2.word(kbuf), m2.read_cstr(tbuf2)))
    expect(nrows == 30 and top4 == [(0, 'Artist 0'), (1, 'Album 0'), (3, 'Playlist 0'), (2, 'Track 0')],
           f'TIDAL Top Results interleaves Artist/Album/Playlist/Track ({nrows}, {top4})')
    m2.call(PSYMS['se_eng_close'], count=BIG)


def artist_releases_tests(ctx):
    expect = ctx.expect
    # An artist's studio albums, singles and EPs, filtering non-stereo and deduplicating editions
    m = LVTD(signed_in=True)
    art_urls = []
    def artist_site(url, opts):
        art_urls.append(url)
        if 'filter=EPSANDSINGLES' in url:
            return {'code': 200, 'body': json.dumps({'items': [
                {'id': 201, 'title': 'Main LP', 'artist': {'id': 9, 'name': 'Art'}, 'numberOfTracks': 1, 'releaseDate': '2025-02-01',
                 'audioQuality': 'LOSSLESS', 'audioModes': ['STEREO']},
                {'id': 101, 'title': 'Main LP', 'artist': {'id': 9, 'name': 'Art'}, 'numberOfTracks': 10, 'releaseDate': '2023-01-01',
                 'audioQuality': 'LOSSLESS', 'audioModes': ['STEREO']},
            ]}).encode()}
        return {'code': 200, 'body': json.dumps({'items': [
            {'id': 100, 'title': 'Main LP', 'artist': {'id': 9, 'name': 'Art'}, 'numberOfTracks': 10, 'releaseDate': '2023-01-01',
             'audioQuality': 'LOSSLESS', 'explicit': False, 'audioModes': ['STEREO']},
            {'id': 101, 'title': 'Main LP', 'version': 'Explicit', 'artist': {'id': 9, 'name': 'Art'}, 'numberOfTracks': 10, 'releaseDate': '2023-01-01',
             'audioQuality': 'LOSSLESS', 'explicit': True, 'mediaMetadata': {'tags': ['HIRES_LOSSLESS']}, 'audioModes': ['STEREO']},
            {'id': 102, 'title': 'Main LP', 'artist': {'id': 9, 'name': 'Art'}, 'numberOfTracks': 10, 'releaseDate': '2023-01-01',
             'audioQuality': 'LOSSLESS', 'explicit': True, 'audioModes': ['DOLBY_ATMOS']},
            {'id': 103, 'title': 'Main LP', 'version': 'Deluxe', 'artist': {'id': 9, 'name': 'Art'}, 'numberOfTracks': 14, 'releaseDate': '2023-05-01',
             'audioQuality': 'LOSSLESS', 'explicit': False, 'audioModes': ['STEREO']},
            {'id': 104, 'title': 'Main LP', 'version': 'Deluxe', 'artist': {'id': 9, 'name': 'Art'}, 'numberOfTracks': 14, 'releaseDate': '2023-05-01',
             'audioQuality': 'LOSSLESS', 'explicit': True, 'audioModes': ['STEREO']},
        ]}).encode()}
    m.curl_site = artist_site
    m.thread = None
    m.call(PSYMS['tda_fetch_artist_albums'], a0=m.cstr('9'), count=BIG)
    _drain(m)
    desc = m.alloc(8)
    n_aa = m.call(PSYMS['tda_artist_albums'], a0=m.cstr('9'), a1=desc, count=BIG)
    ptr_aa = m.word(desc)
    got_aa = [(m.read_cstr(ptr_aa + i * TD_ALBUM_SZ), m.read_cstr(ptr_aa + i * TD_ALBUM_SZ + TD_ID)) for i in range(n_aa)]
    m.call(PSYMS['tda_free_albums'], a0=desc, count=BIG)
    expect(got_aa == [('101', 'Main LP'), ('104', 'Main LP (Deluxe)'), ('201', 'Main LP')]
           and any('EPSANDSINGLES' in u for u in art_urls) and not any('COMPILATIONS' in u for u in art_urls),
           f'artist discography filters Dolby Atmos, collapses duplicates to Hi-Res/Explicit, keeps Deluxe and same-title single ({got_aa})')
    # Secondary filter 404 still keeps studio albums
    m.curl_site = lambda url, opts: ({'code': 404, 'body': b'{}'} if 'filter=' in url else
                                     {'code': 200, 'body': json.dumps({'items': [{'id': 501, 'title': 'Only LP', 'artist': {'id': 10, 'name': 'B'}, 'numberOfTracks': 8}]}).encode()})
    m.thread = None
    m.call(PSYMS['tda_fetch_artist_albums'], a0=m.cstr('10'), count=BIG)
    _drain(m)
    n_aa2 = m.call(PSYMS['tda_artist_albums'], a0=m.cstr('10'), a1=desc, count=BIG)
    m.call(PSYMS['tda_free_albums'], a0=desc, count=BIG)
    expect(n_aa2 == 1 and m.call(PSYMS['tda_state'], a0=3, a1=m.cstr('10'), a2=0, count=BIG) == 2,
           f'artist page keeps studio albums when secondary filters return 404 (n={n_aa2})')


def artist_page_tests(ctx):
    """An artist (patch/lvtdartist.c): the photo over its blur, Play and Info, five top tracks, the albums and the singles as shelves."""
    expect = ctx.expect
    asked, count, picture, songs = [], [17, 3], [True], [9]
    def site(url, opts):
        asked.append(url)
        if '/artists/9?' in url or '/artists/8?' in url:
            return {'code': 200, 'body': json.dumps({'id': 9, 'name': 'Art', **({'picture': COVER_ID % 7} if picture[0] else {})}).encode()}
        if '/artists/9/toptracks' in url:
            return {'code': 200, 'body': json.dumps({'items': [{'id': 700 + i, 'title': f'Song {i}', 'duration': 200, 'artist': {'id': 9, 'name': 'Art'},
                                                                'album': {'id': 5, 'title': 'B', 'cover': COVER_ID % i}} for i in range(songs[0])]}).encode()}
        if '/artists/9/albums' in url:
            one = 'filter=' in url
            return {'code': 200, 'body': json.dumps({'items': [{'id': 100 + 50 * one + i, 'title': f'{"S" if one else "LP"} {i}', 'artist': {'id': 9, 'name': 'Art'},
                                                                'cover': COVER_ID % (i % 4 + 3 * one), 'numberOfTracks': 9, 'releaseDate': f'{2024 - i}-05-01'}
                                                               for i in range(count[one])]}).encode()}
        if '/artists/9/similar' in url:
            return {'code': 200, 'body': json.dumps({'items': [{'id': 8, 'name': 'Other'}]}).encode()}
        return {'code': 200, 'body': b'{"items":[]}'}
    wins = []
    def up(light=False, answer=True):
        m = LVTD(signed_in=True)
        if light: m.fs[sibling('lvextra_pages').BG_FILE] = b'2\n'
        m.curl_site = site; m.thread = None; asked.clear()
        for i in range(8): m.fetched(i, 8, bytes((20 * i + 30, 90, 200 - 20 * i, 255)) * 64)
        wins[:] = [L.WIN]
        r = m.call(PSYMS['albums_open_src'], a0=PSYMS['lib_td'], a1=_rec_at(m, 'td://9', rid=-0x20000009, meta='r\t', title='Art'), count=BIG)
        expect(r == 0, 'the artist opens')
        if answer: arrive(m)
        else: m.settle()
        return m
    def tap(m, x, y):
        m.windows['m1plus_lvgl'] = 0x24310000 + 0x10000 * len(wins)
        calls = [c[0] for c in m.tap_at(x, y)]
        for _ in range(20): m.tick(); calls += [c[0] for c in m.calls]
        if 'window_open' in calls: wins.append(m.windows['m1plus_lvgl'])
        elif 'navigator_back' in calls: m.call(*(lambda b: (b[0],))(m.bound[(wins[-1], O['EVT_DESTROY'])]), a0=m.bound[(wins.pop(), O['EVT_DESTROY'])][1], a1=0, count=BIG)
        m.top_main = wins[-1]
        arrive(m)
        return calls
    off = lambda m: m.call(PSYMS['lvc_off'], count=1000)
    def show(m, y):
        for _ in range(8):
            now = y - (off(m) - top)
            if 70 <= now <= 260: break
            by = max(-250, min(250, now - 120))
            drag(m, 160, 230 + by // 2, 160, 230 - by // 2, hold=200_000); m.settle(); m.tick(20)
        return y - (off(m) - top)
    art = lambda m, y, i: pixel(m, 36, y)[0] in range(20 * i + 28, 20 * i + 33) and pixel(m, 36, y)[1] in range(85, 96)
    HEAD, ROW = 28 - O['LIST_ART_Y'], O['LIST_ROW_H']
    PILLS = 50 + O['AL_HEAD_PILL_Y'] + O['SG_PILL_H'] // 2
    SONGS = 50 + O['AL_HEAD_END']
    SHELF = [SONGS + HEAD + 5 * ROW + 10, SONGS + HEAD + 5 * ROW + 10 + 180]

    # What is known stands at once, in its place
    m = up(answer=False); top = off(m)
    ink = lambda m: {(x, y) for y in range(50 + O['AL_NAME_Y'], 74 + O['AL_NAME_Y']) for x in range(60, 260) if min(pixel(m, x, y)) > 200}
    was = ink(m)
    expect(was and pixel(m, 4, 300) == (0, 0, 0), 'the name and the placeholder on the plain page, before any answer')
    pills = lambda m: [sum(pixel(m, x, PILLS) != pixel(m, x, PILLS - 30) for x in span) > 20 for span in (range(20, 90), range(100, 220), range(230, 300))]
    m.played = None; calls = [c[0] for c in m.tap_at(80, PILLS) + m.tap_at(240, PILLS)]
    expect(pills(m) == [False] * 3 and not m.played and 'window_open' not in calls, f'neither Play nor Info until the songs are there ({pills(m)})')
    arrive(m); m.tick(20)
    expect(ink(m) == was, 'the name does not move as the rest comes')
    photo = pixel(m, 160, 50 + O['AL_PHOTO_Y'] + O['AL_PHOTO_D'] // 2)
    expect(photo[0] in range(165, 175) and photo[1] in range(85, 96), f'the photo ({photo})')
    blur = [pixel(m, 4, y) for y in (100, 300, 440)]
    expect(all(sum(p) > 20 for p in blur) and m.call(PSYMS['lvc_bar_px'], count=BIG), f'over its blur, up into the status bar ({blur})')
    expect(all(art(m, SONGS + HEAD + ROW * k + 32, k) for k in range(3)), 'the top tracks under the pills, with their covers')
    # Play plays them in order, a row from there on, Info opens the biography
    m.played = None; tap(m, 80, PILLS)
    expect(m.played and m.played[1] == 0 and len(m.played[0]) == 9, f'Play plays the top tracks from the first ({m.played and (m.played[1], len(m.played[0]))})')
    m.destroy()
    m = up()
    m.played = None; m.tap_at(150, SONGS + HEAD + ROW + 32)
    expect(m.played and m.played[1] == 1 and len(m.played[0]) == 9, f'a song plays from there on ({m.played and (m.played[1], len(m.played[0]))})')
    m.destroy()
    m = up()
    asked.clear(); calls = tap(m, 240, PILLS)
    expect('window_open' in calls and any('/artists/9/bio' in u for u in asked), f'Info opens the biography ({calls}, {asked})')
    tap(m, 30, 25)
    # The songs' heading opens all of them
    calls = tap(m, 100, SONGS + 12)
    expect('window_open' in calls, f'Top Tracks opens the whole list ({calls})')
    tap(m, 30, 25)
    # The two shelves: each scrolls by itself, a cover opens its album
    y = show(m, SHELF[0]) + 80
    expect(art(m, y, 0) and pixel(m, 180, y)[0] in range(48, 53), f"the albums in TIDAL's order ({pixel(m, 36, y)}, {pixel(m, 180, y)})")
    drag(m, 260, y, 100, y, hold=200_000); m.settle()
    moved = [m.call(PSYMS['lvc_shelf_off'], a0=k, count=1000) for k in (0, 1)]
    expect(moved[0] > 0 and moved[1] == 0, f'the albums scroll alone ({moved})')
    y = show(m, SHELF[1]) + 80
    expect(art(m, y, 3), f'the singles under them ({pixel(m, 36, y)})')
    asked.clear(); calls = tap(m, 60, y)
    expect('window_open' in calls and any('/albums/150/' in u for u in asked), f'a cover opens its release ({asked})')
    tap(m, 30, 25)
    expect(m.call(PSYMS['lvc_shelf_off'], a0=0, count=1000) == moved[0], 'the albums are where they were after Back')
    calls = tap(m, 100, show(m, SHELF[1]) + 12)
    expect('window_open' not in calls, f'three singles are all on the shelf: their heading opens nothing ({calls})')
    calls = tap(m, 100, show(m, SHELF[0]) + 12)
    expect('window_open' in calls, f'seventeen albums are not: theirs opens the list ({calls})')
    d = m.call(m.word(PSYMS['lib_td'] + 4), a0=PSYMS['lib_td'], a1=0, a2=m.deques[m.call(PSYMS['tds_artist_releases'], a0=m.cstr('9'), a1=m.cstr('Art'), a2=0, a3=m.cstr('Albums'), count=BIG)][0], count=BIG)
    ids = [m.read_cstr(m.word(rec + O['REC_PATH'])) for rec in m.deques[d]]
    expect(ids == [f'td://{100 + i}' for i in range(17)], f'with the albums and none of the singles ({ids})')
    m.destroy()
    # Another artist over this one, and back: its photo learned on the artist page refreshes the list row on Back
    m = up()
    m.tap_at(O['NAV_VIEW_X'] + 23, 25); m.tick(20)
    m.windows['m1plus_lvgl'] = 0x24320000; wins.append(0x24320000)
    L.pick(m, 'Similar Artists'); m.top_main = wins[-1]; arrive(m)
    box = m.alloc(12)
    expect(m.call(PSYMS['lvl_item_box'], a0=0, a1=box, a2=box + 4, a3=box + 8, count=BIG) == 1, 'similar row box')
    rx, ry, rside = (m.word(box + 4 * k) for k in range(3))
    cx, cy = rx + rside // 2, ry + rside // 2
    before_row = pixel(m, cx, cy)
    asked.clear(); calls = tap(m, 100, cy)
    expect('window_open' in calls and any('/artists/8/toptracks' in u for u in asked), f'an artist opens over another ({calls}, {asked})')
    tap(m, 30, 25); m.tick(20)
    after_row = pixel(m, cx, cy)
    expect(after_row != before_row and after_row[0] in range(165, 175) and after_row[1] in range(85, 96),
           f'Back to artist list refreshes newly cached avatar ({before_row} -> {after_row})')
    tap(m, 30, 25)
    expect(ink(m) == was and art(m, SONGS + HEAD + 32, 0) and sum(pixel(m, 4, 300)) > 20, 'Back: the first one as it was')
    m.destroy()
    # Without a photo the page stays plain; no singles: no shelf of them
    picture[0] = False; count[:] = [2, 0]
    m = up()
    expect(pixel(m, 4, 300) == (0, 0, 0) and not m.call(PSYMS['lvc_bar_px'], count=BIG), 'no photo: the plain page')
    y = show(m, SHELF[0])
    expect(y + 180 > 300 and all(pixel(m, x, y0) == (0, 0, 0) for x in range(8, 300, 4) for y0 in range(y + 184, 448, 4)), f'nothing under the albums without singles ({y})')
    m.destroy()
    songs[0] = 0
    m = up()
    alone = pills(m); asked.clear(); calls = tap(m, 160, PILLS)
    expect(alone == [False, True, False] and 'window_open' in calls and any('/artists/9/bio' in u for u in asked), f'no top tracks: Info alone, in the middle ({alone}, {calls})')
    m.destroy()
    picture[0] = True; count[:] = [12, 3]; songs[0] = 9
    m = up(light=True)
    back = pixel(m, 4, 300)
    expect(min(back) > 150 and max(back) - min(back) > 4, f'Light: a light blur ({back})')
    m.destroy()


def album_year_tests(ctx):
    """The year on a TIDAL album page (patch/lvalbum.c lvt_meta)."""
    expect = ctx.expect
    for release, want in ((None, '1999'), ('2001-02-03', '2001')):
        m = LVTD(signed_in=True)
        album = {'id': 77, 'title': 'LP', **({'releaseDate': release} if release else {})}
        body = json.dumps({'items': [{'id': 771, 'title': 'One', 'artist': {'id': 9, 'name': 'Art'}, 'album': album,
                                      'streamStartDate': '2019-01-01', 'duration': 180, 'trackNumber': 1}]}).encode()
        m.curl_site = lambda url, opts: {'code': 200, 'body': body if '/albums/77/tracks' in url else b'{"items":[]}'}
        rec = _rec_at(m, 'td://77', meta='a\t\t9\t1\t180', title='LP', album='LP', artist='Art')
        m.setword(rec + O['REC_YEAR'], 1999)
        m.thread = None
        m.call(PSYMS['album_open_src'], a0=PSYMS['lib_td'], a1=O['CLASS_ALBUMS'], a2=rec, count=BIG)
        _drain(m); m.settle(); m.tick(20)
        state = bytes(m.u.mem_read(PSYMS['lvt'], 4096))
        expect(f'{want} \u00b7 1 track'.encode() in state,
               f"the header shows {want}: the track's release year, else the album record's")


def navigation_tests(ctx):
    expect = ctx.expect
    lib_td = PSYMS['lib_td']
    # TIDAL album page "..." menu offers Go to Artist and opens that artist's page (patch/lvtdartist.c, artist_page_tests)
    m = LVTD(signed_in=True)
    go_urls = []
    def go_site(url, opts):
        go_urls.append(url)
        if '/albums/77/tracks' in url:
            return {'code': 200, 'body': json.dumps({'items': [
                {'id': 771, 'title': 'Track One', 'artist': {'id': 9, 'name': 'Art'}, 'album': {'id': 77, 'title': 'Main LP'}, 'duration': 180, 'trackNumber': 1},
            ]}).encode()}
        if '/artists/9?' in url:
            return {'code': 200, 'body': json.dumps({'id': 9, 'name': 'Art', 'picture': 'a1b2c3d4-e5f6-1111-2222-333344445555'}).encode()}
        if '/artists/9/albums' in url:
            if 'filter=EPSANDSINGLES' in url:
                return {'code': 200, 'body': json.dumps({'items': [
                    {'id': 78, 'title': 'Hit Single', 'artist': {'id': 9, 'name': 'Art'}, 'numberOfTracks': 1, 'releaseDate': '2025-01-01'},
                ]}).encode()}
            return {'code': 200, 'body': json.dumps({'items': [
                {'id': 77, 'title': 'Main LP', 'artist': {'id': 9, 'name': 'Art'}, 'numberOfTracks': 1, 'releaseDate': '2024-01-01'},
            ]}).encode()}
        if '/artists/9/radio' in url or '/tracks/771/radio' in url:
            return {'code': 200, 'body': json.dumps({'items': [
                {'id': 901, 'title': 'Radio Cut 1', 'artist': {'id': 11, 'name': 'Sim'}, 'album': {'id': 88, 'title': 'Sim LP'}, 'duration': 210, 'trackNumber': 1},
                {'id': 902, 'title': 'Radio Cut 2', 'artist': {'id': 12, 'name': 'Sim2'}, 'album': {'id': 89, 'title': 'Sim LP 2'}, 'duration': 200, 'trackNumber': 2},
            ]}).encode()}
        return {'code': 200, 'body': b'{"items":[]}'}
    m.curl_site = go_site
    alb_rec = _rec_at(m, 'td://77', meta='a\t\t9\t1\t180', title='Main LP', album='Main LP', artist='Art')
    m.thread = None
    r = m.call(PSYMS['album_open_src'], a0=lib_td, a1=O['CLASS_ALBUMS'], a2=alb_rec, count=BIG)
    _drain(m); m.settle(); m.tick(20)
    expect(r == 0, f'TIDAL album page opens ({r})')
    # The track sheet is the same in every view; inside an album only Go to Album is missing
    PAGE2 = ['Go to Track Radio', 'Download', 'Get Info']
    m.tap_at(290, 372); m.tick(20)
    first = L.menu(m); drag(m, 260, 360, 60, 360); m.settle(); m.tick(20)
    expect(first == ['Go to Artist', 'Add to Playlist', 'Add to Collection', 'Play Next', 'Play After'] and L.menu(m) == PAGE2,
           f'a track of an album page: no Go to Album ({first}, {L.menu(m)})')
    m.tap_at(160, 60); m.tick(20)
    m.tap_at(O['NAV_VIEW_X'] + 23, 25); m.tick(20)
    expect(L.menu(m) == ['Go to Artist', 'Add to Collection', 'Play Next', 'Play After', 'Download', 'Album Info'],
           f'TIDAL album "...": where it leads, the queue, then the rest ({L.menu(m)})')
    go_urls.clear(); m.thread = None
    L.pick(m, 'Go to Artist')
    _drain(m); m.settle(); m.tick(20)
    expect(any('/artists/9/albums' in u for u in go_urls), f'tapping Go to Artist opens artist 9 and fetches their albums ({go_urls})')
    pic_buf = m.alloc(64)
    expect(any('/artists/9?' in u for u in go_urls)
           and m.call(PSYMS['tda_artist_picture'], a0=m.cstr('9'), a1=pic_buf, a2=64, count=100000) == 1
           and m.read_cstr(pic_buf) == 'a1b2c3d4-e5f6-1111-2222-333344445555',
           f'Go to Artist fetches /artists/9 picture UUID ({m.read_cstr(pic_buf)!r})')
    m.tick(40); m.settle(); _drain(m)
    expect(any('a1b2c3d4/e5f6/1111/2222/333344445555/320x320.jpg' in u for u in go_urls),
           f'artist page automatically fetches newly discovered artist photo ({go_urls})')
    m.tap_at(O['NAV_VIEW_X'] + 23, 25); m.tick(20)
    expect(L.menu(m) == ['Go to Artist Radio', 'Similar Artists', 'Add to Collection'],
           f'TIDAL artist "..." offers Go to Artist Radio, Similar Artists and Add to Collection ({L.menu(m)})')
    _drain(m); go_urls.clear(); m.calls.clear()
    ar_calls = L.pick(m, 'Go to Artist Radio')
    _drain(m); m.settle(); m.tick(20)
    desc = m.alloc(8)
    expect(('window_open', 'm1plus_lvgl') in ar_calls and any('/artists/9/radio' in u for u in go_urls)
           and m.call(PSYMS['tda_radio_tracks'], a0=1, a1=m.cstr('9'), a2=desc, count=BIG) == 2,
           f'Go to Artist Radio opens playlist page and fetches /artists/9/radio ({go_urls})')
    m.call(PSYMS['tda_free_tracks'], a0=desc, count=BIG)

    # The same sheet outside an album
    m = LVTD(signed_in=True)
    m.curl_site = go_site
    m.thread = None
    pl_scope = _rec_at(m, 'td://77', meta='a\t\t9\t1\t180', title='Main LP', album='Main LP', artist='Art')
    m.call(PSYMS['songs_open_src_in'], a0=lib_td, a1=2, a2=pl_scope, a3=m.cstr('Main LP'), count=BIG)
    _drain(m); m.settle(); m.tick(40)
    m.tap_at(290, 130); m.tick(20)
    expect(L.menu(m) == ['Go to Album', 'Go to Artist', 'Add to Playlist', 'Add to Collection', 'Play Next', 'Play After'],
           f'a track of a list: where it leads and the queue first ({L.menu(m)})')
    drag(m, 260, 360, 60, 360); m.settle(); m.tick(20)
    expect(L.menu(m) == PAGE2, f'the second page is the album page\'s ({L.menu(m)})')
    drag(m, 60, 360, 260, 360); m.settle(); m.tick(20)
    # Go to Album opens album 77
    go_calls = L.pick(m, 'Go to Album')
    expect(('window_open', 'm1plus_lvgl') in go_calls, f'track Go to Album opens LVGL album window ({[c for c in go_calls if c[0] == "window_open"]})')
    # Go to Track Radio from the second page opens radio playlist page fetching /tracks/771/radio
    m = LVTD(signed_in=True)
    m.curl_site = go_site
    m.thread = None
    pl_scope = _rec_at(m, 'td://77', meta='a\t\t9\t1\t180', title='Main LP', album='Main LP', artist='Art')
    m.call(PSYMS['songs_open_src_in'], a0=lib_td, a1=2, a2=pl_scope, a3=m.cstr('Main LP'), count=BIG)
    _drain(m); m.settle(); m.tick(40)
    m.tap_at(290, 130); m.tick(20)
    drag(m, 260, 360, 60, 360); m.settle(); m.tick(20)
    go_urls.clear(); m.thread = None
    tr_calls = L.pick(m, 'Go to Track Radio')
    _drain(m); m.settle(); m.tick(20)
    desc = m.alloc(8)
    expect(('window_open', 'm1plus_lvgl') in tr_calls and any('/tracks/771/radio' in u for u in go_urls)
           and m.call(PSYMS['tda_radio_tracks'], a0=0, a1=m.cstr('771'), a2=desc, count=BIG) == 2,
           f'Go to Track Radio opens playlist page and fetches /tracks/771/radio ({go_urls})')
    m.call(PSYMS['tda_free_tracks'], a0=desc, count=BIG)


def audio_prefetch_tests(ctx):
    expect = ctx.expect
    # SD audio cache: background shadow cache + next-track prefetch + instant local playback (even offline) + clear
    m = R.machine()
    m.wifi = 4
    m.fs['/mnt/data/tidal.conf'] = _signed_conf_bytes()
    m.call(PSYMS['tda_quality_set'], a0=2, count=BIG)  # LOSSLESS
    cache_hits = []
    def cache_site(url, opts):
        cache_hits.append(url)
        if '/tracks/501/playbackinfopostpaywall' in url:
            return {'code': 200, 'body': json.dumps({
                'audioQuality': 'LOSSLESS', 'bitDepth': 16, 'sampleRate': 44100,
                'manifestMimeType': 'application/vnd.tidal.bts',
                'manifest': base64.b64encode(json.dumps({'mimeType': 'audio/flac', 'codecs': 'flac', 'urls': ['https://cdn.tidal.com/501.flac']}).encode()).decode(),
            }).encode()}
        if '/tracks/502/playbackinfopostpaywall' in url:
            return {'code': 200, 'body': json.dumps({
                'audioQuality': 'LOSSLESS', 'bitDepth': 16, 'sampleRate': 44100,
                'manifestMimeType': 'application/vnd.tidal.bts',
                'manifest': base64.b64encode(json.dumps({'mimeType': 'audio/flac', 'codecs': 'flac', 'urls': ['https://cdn.tidal.com/502.flac']}).encode()).decode(),
            }).encode()}
        if url.startswith('https://cdn.tidal.com/'):
            return {'code': 200, 'body': _fake_flac(8192), 'type': 'audio/flac'}
        return {'code': 404, 'body': b'{}'}
    m.curl_site = cache_site
    m.setword(PSYMS['td'] + 0, 0)
    r501 = _rec_at(m, 'td://501', rid=-0x20000010, meta='t\t200\t\t\t\t0', title='Song 501')
    r502 = _rec_at(m, 'td://502', rid=-0x20000011, meta='t\t210\t\t\t\t0', title='Song 502')
    m.setword(pod.DATA['PLAY_QUEUE'][0], m.new_deque([r501, r502]))
    m.play_pos = 0
    m.ps = 2  # MB_PLAYING
    # Activate td_start_player via queue note
    t_arr = m.alloc(TD_TRACK_SZ * 2)
    m.u.mem_write(t_arr, b'\0' * (TD_TRACK_SZ * 2))
    m.u.mem_write(t_arr, b'501\0')
    m.u.mem_write(t_arr + TD_TRACK_SZ, b'502\0')
    ids_out = m.alloc(8)
    m.call(PSYMS['tda_queue_note'], a0=t_arr, a1=2, a2=ids_out, count=BIG)
    m.call(PSYMS['tda_queue_keep'], count=BIG)
    m.thread = None; m.timers.clear()
    expect(m.call(PSYMS['td_start_player'], count=BIG) == 1, 'td_start_player handles track 501')
    _drain(m)
    ptick = [cb for cb, _ in m.timers if cb == PSYMS['td_play_tick']][0]
    m.timers.clear()
    m.call(ptick, a0=0, count=BIG)
    ctick = [cb for cb, _ in m.timers if cb == PSYMS['td_cache_tick']]
    expect(len(ctick) == 1, f'playback start schedules 3s background cache timer ({ctick})')
    m.thread = None
    m.call(ctick[0], a0=0, count=BIG)
    _drain(m)
    p501 = '/mnt/mmc/.m1plus/tidal/cache/501_q2.flac'
    p502 = '/mnt/mmc/.m1plus/tidal/cache/502_q2.flac'
    expect(p501 in m.fs and p502 in m.fs and m.call(PSYMS['tda_audio_cached'], a0=m.cstr('501'), count=100000) == 1
           and m.call(PSYMS['tda_audio_cached'], a0=m.cstr('502'), count=100000) == 1,
           f'background cache stores both current track 501 and next queue track 502 ({[k for k in m.fs if "tidal/cache" in k]})')
    # Replay 501 offline: launches cached SD file directly with zero network calls!
    m.wifi = -1
    cache_hits.clear(); m.calls.clear()
    expect(m.call(PSYMS['td_start_player'], count=BIG) == 1, 'cached track starts even offline')
    tidal_starts = [c[1] for c in m.calls if c[0] == 'mcl_tidalStartPlayer']
    expect(tidal_starts == [p501] and not cache_hits,
           f'replay hits SD cache immediately without network ({tidal_starts}, hits={cache_hits})')
    # Cache stats and clear
    kb_out, cnt_out = m.alloc(4), m.alloc(4)
    m.call(PSYMS['tda_cache_stats'], a0=kb_out, a1=cnt_out, count=BIG)
    expect(m.word(cnt_out) == 2 and m.word(kb_out) >= 16, f'tda_cache_stats reports 2 cached files ({m.word(cnt_out)}, {m.word(kb_out)} KiB)')
    m.call(PSYMS['tda_cache_clear'], count=BIG)
    expect(p501 not in m.fs and p502 not in m.fs and m.call(PSYMS['tda_audio_cached'], a0=m.cstr('501'), count=100000) == 0,
           'tda_cache_clear deletes cached audio files and clears RAM index')


def recovery_tests(ctx):
    """Sign-out failure/TD_BUSY handling, offline Wi-Fi recovery (album + root), and transient 503 reopen retry."""
    expect = ctx.expect
    lib_td = PSYMS['lib_td']

    # Sign-out fails honestly if tidal.conf cannot be unlinked
    m = LVTD(signed_in=True)
    m.curl_site = lambda url, opts: {'code': 200, 'body': b'{}'}
    m.fail.add(('unlink', '/mnt/data/tidal.conf'))
    m.thread = None
    expect(m.call(PSYMS['tda_logout'], count=BIG) == 0, 'tda_logout queues job')
    _drain(m)
    expect(m.call(PSYMS['tda_state'], a0=11, a1=m.cstr(''), a2=0, count=BIG) == 3 and
           m.call(PSYMS['tda_signed_in'], count=BIG) == 1 and '/mnt/data/tidal.conf' in m.fs,
           'failed unlink leaves TD_K_LOGOUT=TD_ST_FAIL and user signed in')

    # Offline failure retries automatically once Wi-Fi returns
    m = LVTD(signed_in=True)
    m.curl_site = lambda url, opts: {'code': 200, 'body': json.dumps({'totalNumberOfItems': 1, 'items': [
        {'id': 'tr-off', 'title': 'Track Off', 'duration': 120, 'artist': {'id': 1, 'name': 'A'},
         'album': {'id': 'alboff', 'title': 'Off'}}
    ]}).encode()}
    list_fn = m.word(lib_td + 4)
    m.wifi = 0
    rec_off = _rec_at(m, 'td://alboff', title='Off')
    m.thread = None
    m.call(list_fn, a0=lib_td, a1=2, a2=rec_off, count=BIG)
    expect(m.call(PSYMS['tda_state'], a0=1, a1=m.cstr('alboff'), a2=0, count=BIG) == 3,
           'offline album fetch records TD_ST_FAIL')
    m.wifi = 4
    m.thread = None
    m.call(list_fn, a0=lib_td, a1=2, a2=rec_off, count=BIG)
    _drain(m)
    qoff = m.call(list_fn, a0=lib_td, a1=2, a2=rec_off, count=BIG)
    expect(qoff != 0 and len(m.deques.get(qoff, [])) == 1,
           'offline album failure retries automatically once Wi-Fi returns')

    # Offline album recovers automatically while page stays open once Wi-Fi returns
    m = LVTD(signed_in=True)
    m.wifi = 0
    m.curl_site = lambda url, opts: {'code': 200, 'body': json.dumps({'totalNumberOfItems': 1, 'items': [
        {'id': '7001', 'title': 'Back Online', 'duration': 180, 'artist': {'id': 1, 'name': 'A'},
         'album': {'id': 'alb_recov', 'title': 'Recov'}}
    ]}).encode()}
    alb_rec = _rec_at(m, 'td://alb_recov', title='Recov')
    m.thread = None
    m.call(PSYMS['album_open_src'], a0=lib_td, a1=0, a2=alb_rec, count=BIG)
    m.settle()
    expect(m.thread is None and m.call(PSYMS['tda_state'], a0=1, a1=m.cstr('alb_recov'), a2=0, count=BIG) == 3,
           'offline album starts in TD_ST_FAIL (TD_NOWIFI)')
    m.wifi = 4
    m.us += 600_000
    m.tick(4)
    expect(m.thread is not None, 'restoring Wi-Fi triggers album fetch while page remains open')
    _drain(m)
    desc_r = m.alloc(8)
    n_r = m.call(PSYMS['tda_album_tracks'], a0=m.cstr('alb_recov'), a1=desc_r, count=BIG)
    m.call(PSYMS['tda_free_tracks'], a0=desc_r, count=BIG)
    expect(n_r == 1, f'open offline album loads tracks after Wi-Fi returns (n={n_r})')
    m.call(PSYMS['lvh_back'], count=BIG)

    # Sign-out when worker queue is full (TD_BUSY) does not hang Account page
    m = LVTD(signed_in=True)
    m.curl_site = lambda url, opts: {'code': 200, 'body': b'{}'}
    m.thread = None
    for i in range(32):
        m.call(PSYMS['tda_fetch_album'], a0=m.cstr(f'busy{i}'), count=BIG)
    expect(m.call(PSYMS['tda_logout'], count=BIG) == (0x100000000 - 9),
           'tda_logout returns TD_BUSY (-9) when all 32 worker slots are occupied')
    expect(m.call(PSYMS['lvtd_account_open'], count=BIG) == 0, 'Account page opens while queue full')
    m.settle()
    orig_h2 = m._hook
    toasts = []
    m.handlers[PSYMS['pod_confirm_code']] = 'confirm_yes_test'
    m.handlers[PSYMS['pod_toast']] = 'toast_capture_test'
    def busy_hook(u, address, size, ud):
        nm = m.handlers.get(address, '')
        if nm == 'confirm_yes_test':
            u.reg_write(UC_MIPS_REG_V0, 0xa)  # CONFIRM_YES = 0xa
            u.reg_write(UC_MIPS_REG_PC, u.reg_read(UC_MIPS_REG_RA))
            return
        if nm == 'toast_capture_test':
            toasts.append(m.read_cstr(u.reg_read(UC_MIPS_REG_A0)))
            u.reg_write(UC_MIPS_REG_V0, 0)
            u.reg_write(UC_MIPS_REG_PC, u.reg_read(UC_MIPS_REG_RA))
            return
        return orig_h2(u, address, size, ud)
    m._hook = busy_hook
    m.call(PSYMS['lvta_act'], a0=210, a1=_settings_row(m, 'Sign Out'), count=BIG)  # LVC_TAP=210
    m.clock += 500
    m.tick(4)
    expect(len(toasts) >= 1 and m.call(PSYMS['lvh_is_top'], count=BIG) == 1,
           f'Sign-out on TD_BUSY shows error toast instead of hanging (toasts={toasts})')
    m.call(PSYMS['lvh_back'], count=BIG)

    # Reopening a playlist after transient HTTP 503 retries and loads tracks
    m = LVTD(signed_in=True)
    pl_ok = [False]
    def retry_pl_site(url, opts):
        if not pl_ok[0]:
            off = int(url.split('offset=')[1].split('&')[0]) if 'offset=' in url else 0
            if off == 0:
                return {'code': 200, 'body': json.dumps({'totalNumberOfItems': 101, 'items': [
                    {'item': {'id': 8000 + i, 'title': f'T{i}', 'duration': 60, 'artist': {'id': 1, 'name': 'A'},
                              'album': {'id': 2, 'title': 'B'}}} for i in range(100)
                ]}).encode()}
            return {'code': 503, 'body': b'{"status":503}'}
        return {'code': 200, 'body': json.dumps({'totalNumberOfItems': 2, 'items': [
            {'item': {'id': 8101, 'title': 'Ok1', 'duration': 60, 'artist': {'id': 1, 'name': 'A'}, 'album': {'id': 2, 'title': 'B'}}},
            {'item': {'id': 8102, 'title': 'Ok2', 'duration': 60, 'artist': {'id': 1, 'name': 'A'}, 'album': {'id': 2, 'title': 'B'}}},
        ]}).encode()}
    m.curl_site = retry_pl_site
    pl_rec = _rec_at(m, 'td://plretry', meta='p\t\t2\t120', title='RetryPL')
    m.thread = None
    expect(m.call(PSYMS['songs_open_src_in'], a0=lib_td, a1=3, a2=pl_rec, a3=m.cstr('RetryPL'), count=BIG) == 0,
           'first playlist open succeeds')  # LS_PLAYLISTS=3
    _drain(m)
    m.call(PSYMS['lvh_back'], count=BIG)
    m.destroy()
    expect(m.call(PSYMS['tda_state'], a0=2, a1=m.cstr('plretry'), a2=0, count=BIG) == 3,
           'first playlist open fails with TD_ST_FAIL on page-2 HTTP 503')
    pl_ok[0] = True
    m.thread = None
    expect(m.call(PSYMS['songs_open_src_in'], a0=lib_td, a1=3, a2=pl_rec, a3=m.cstr('RetryPL'), count=BIG) == 0,
           'reopening playlist succeeds')
    expect(m.thread is not None, 'reopening playlist after transient HTTP 503 schedules retry')
    _drain(m)
    desc_rt = m.alloc(8)
    n_rt = m.call(PSYMS['tda_playlist_tracks'], a0=m.cstr('plretry'), a1=desc_rt, count=BIG)
    m.call(PSYMS['tda_free_tracks'], a0=desc_rt, count=BIG)
    expect(n_rt == 2, f'reopened playlist loads tracks after recovery (n={n_rt})')
    m.call(PSYMS['lvh_back'], count=BIG)

    # TIDAL root automatically restarts failed offline collection sync when Wi-Fi returns
    m = LVTD(signed_in=True)
    m.wifi = 0
    m.curl_site = lambda url, opts: {'code': 200, 'body': EMPTY_BODY}
    m.thread = None
    expect(m.call(PSYMS['lvtd_root_open'], count=BIG) == 0, 'TIDAL root opens offline')
    m.settle()
    expect(m.thread is None and m.call(PSYMS['tda_state'], a0=0, a1=m.cstr(''), a2=0, count=BIG) == 3,
           'offline root sync records TD_ST_FAIL (TD_NOWIFI)')
    m.wifi = 4
    m.us += 600_000
    m.tick(4)
    expect(m.thread is not None, 'TIDAL root restarts failed offline sync when Wi-Fi reconnects')
    _drain(m)
    expect(m.call(PSYMS['tda_state'], a0=0, a1=m.cstr(''), a2=0, count=BIG) == 2,
           'restarted root sync completes with TD_ST_OK')
    m.call(PSYMS['lvh_back'], count=BIG)


def _mp4_box(fourcc, body):
    return struct.pack('>I', 8 + len(body)) + fourcc + body


def _fake_flac(body_len=8192, rate=44100, bits=16):
    si = bytearray(34)
    v = (rate << 12) | (1 << 9) | ((bits - 1) << 4)
    si[10:14] = struct.pack('>I', v)
    return b'fLaC' + bytes([0x80, 0, 0, 34]) + bytes(si) + b'\xff\xf8' + b'\x00' * body_len


def _make_hires_init_mp4(rate=192000, bits=24):
    """Build a minimal valid ISO BMFF init.mp4 containing moov/trak/mdia/minf/stbl/stsd/fLaC/dfLa."""
    si = bytearray(34)
    # bytes 10..13: 20-bit rate, 3-bit (ch-1)=1, 5-bit (bits-1)
    v = (rate << 12) | (1 << 9) | ((bits - 1) << 4)
    si[10] = (v >> 24) & 0xff
    si[11] = (v >> 16) & 0xff
    si[12] = (v >> 8) & 0xff
    si[13] = v & 0xff
    dfla = _mp4_box(b'dfLa', b'\0\0\0\0' + bytes([0x80, 0, 0, 34]) + bytes(si))
    flac = _mp4_box(b'fLaC', b'\0' * 28 + dfla)
    stsd = _mp4_box(b'stsd', b'\0\0\0\0\0\0\0\1' + flac)
    stbl = _mp4_box(b'stbl', stsd)
    minf = _mp4_box(b'minf', stbl)
    mdia = _mp4_box(b'mdia', minf)
    trak = _mp4_box(b'trak', mdia)
    return _mp4_box(b'moov', trak)


def _track(m, tid, title=''):
    p = m.alloc(TD_TRACK_SZ)
    m.u.mem_write(p, tid.encode().ljust(TD_TRACK_SZ, b'\0'))
    if title:
        m.u.mem_write(p + TD_ID, title.encode()[:TD_TEXT - 1])
    return p


def _dl_count(m):
    count = m.alloc(4)
    m.call(PSYMS['tda_dl_stats'], a0=0, a1=count, count=BIG)
    return m.word(count)


def download_commit_tests(ctx):
    """Once the index is renamed, a directory sync failure must leave the audio and index together."""
    m = LVTD(signed_in=True)
    m.wifi = 0
    m.call(PSYMS['tda_quality_set'], a0=2, count=BIG)
    root = '/mnt/mmc/.m1plus/tidal'
    m.fs[root + '/cache/911_q2.flac'] = _fake_flac()
    m.fail.add(('fsync', root))
    rc = m.call(PSYMS['tda_dl_add'], a0=_track(m, '911'), count=BIG)
    ctx.expect(('fsync', root) in m.calls and rc == 0 and _dl_count(m) == 1
               and root + '/downloads/911_q2.flac' in m.fs and root + '/dl.idx' in m.fs,
               'directory sync failure keeps the committed download')


def hires_download_tests(ctx):
    expect = ctx.expect
    # DASH FLAC MPD -> ISO BMFF dfLa + mdat -> standard 24-bit / 192 kHz .flac via Downloads, offline playback & Song Info
    init_mp4 = _make_hires_init_mp4(192000, 24)
    seg1 = _mp4_box(b'mdat', b'\xff\xf8' + b'A' * 3000)
    seg2 = _mp4_box(b'mdat', b'\xff\xf8' + b'B' * 3000)
    mpd = (
        '<MPD><Period><AdaptationSet mimeType="audio/mp4" codecs="flac">'
        '<Representation id="0" codecs="flac" audioSamplingRate="192000">'
        '<SegmentTemplate initialization="https://cdn.tidal.com/hr/init.mp4?k=1&amp;v=2" '
        'media="https://cdn.tidal.com/hr/seg_$Number$.m4s?k=1&amp;v=2" startNumber="1">'
        '<SegmentTimeline><S d="384000" r="1"/></SegmentTimeline>'
        '</SegmentTemplate></Representation></AdaptationSet></Period></MPD>'
    ).encode()
    dash_pb = json.dumps({
        'audioQuality': 'HI_RES_LOSSLESS', 'bitDepth': 24, 'sampleRate': 192000,
        'manifestMimeType': 'application/dash+xml',
        'manifest': base64.b64encode(mpd).decode(),
    }).encode()

    m = R.machine()
    m.wifi = 4
    m.fs['/mnt/data/tidal.conf'] = _signed_conf_bytes()
    m.call(PSYMS['tda_quality_set'], a0=3, count=BIG)  # TD_Q_HIRES
    dl_urls = []
    def hires_site(url, opts):
        dl_urls.append(url)
        if 'playbackinfopostpaywall' in url:
            return {'code': 200, 'body': dash_pb}
        if 'init.mp4' in url:
            return {'code': 200, 'body': init_mp4}
        if 'seg_1.m4s' in url:
            return {'code': 200, 'body': seg1}
        if 'seg_2.m4s' in url:
            return {'code': 200, 'body': seg2}
        if '/tracks/hr99/lyrics' in url:
            return {'code': 200, 'body': json.dumps({'subtitles': '[00:02.00] Offline HiRes Line'}).encode()}
        if 'resources.tidal.com/images/' in url:
            return {'code': 200, 'body': b'\xff\xd8\xff\xe0' + b'\x00' * 120}
        return {'code': 404, 'body': b'{}'}
    m.curl_site = hires_site
    m.thread = None
    tr = m.alloc(TD_TRACK_SZ)
    m.u.mem_write(tr, b'\0' * TD_TRACK_SZ)
    m.u.mem_write(tr, b'hr99\0')
    m.u.mem_write(tr + TD_ID, b'HiRes Symphony\0')
    m.u.mem_write(tr + TD_ID + TD_TEXT + TD_TEXT + TD_ID + TD_TEXT + TD_ID, (COVER_ID % 5).encode() + b'\0')
    expect(m.call(PSYMS['tda_dl_add'], a0=tr, count=BIG) == 0, 'tda_dl_add queues Hi-Res DASH track')
    _drain(m)
    dl_file = '/mnt/mmc/.m1plus/tidal/downloads/hr99_q3.flac'
    lrc_file = '/mnt/mmc/.m1plus/tidal/lyrics/hr99.lrc'
    cov_file = cover_file(COVER_ID % 5)
    raw_flac = m.fs.get(dl_file, b'')
    expect(raw_flac.startswith(b'fLaC') and b'\xff\xf8' + b'A' * 3000 in raw_flac and b'\xff\xf8' + b'B' * 3000 in raw_flac,
           f'DASH->FLAC remux produces valid standard .flac on SD card (len={len(raw_flac)}, urls={dl_urls})')
    expect(lrc_file in m.fs and cov_file in m.fs,
           f'Download bundles cover ({cov_file in m.fs}) and .lrc lyrics ({lrc_file in m.fs}) onto SD card')
    expect(any('k=1&v=2' in u for u in dl_urls), f'MPD XML &amp; unescaped in segment URLs ({dl_urls})')
    expect(_dl_count(m) == 1 and m.call(PSYMS['tda_dl_state'], a0=m.cstr('hr99'), a1=0, count=BIG) == 3,
           'downloaded track appears in tda_dl_stats and reports TD_DL_DONE')

    # Offline after reboot: fresh machine loads dl.idx, probes .flac STREAMINFO (24-bit/192 kHz), loads offline lyrics and plays offline!
    saved_dl = {k: v for k, v in m.fs.items() if '/tidal/dl' in k or '/tidal/downloads/' in k or '/tidal/lyrics/' in k}
    m2 = R.machine()
    m2.wifi = 0  # completely offline!
    m2.fs['/mnt/data/tidal.conf'] = _signed_conf_bytes()
    m2.fs.update(saved_dl)
    expect(_dl_count(m2) == 1, 'dl.idx restores downloaded tracks across reboot offline')
    ly_len = m2.alloc(4)
    p_off_ly = m2.call(PSYMS['tda_lyrics'], a0=m2.cstr('hr99'), a1=ly_len, count=BIG)
    expect(p_off_ly != 0 and m2.read_cstr(p_off_ly) == '[00:02.00] Offline HiRes Line',
           f'downloaded track lyrics load offline from SD card ({m2.read_cstr(p_off_ly) if p_off_ly else None!r})')
    sinfo = m2.alloc(64)
    bits = lambda a: struct.unpack_from('<H', bytes(m2.u.mem_read(a, 2)))[0]
    expect(m2.call(PSYMS['tda_stream_info'], a0=m2.cstr('hr99'), a1=sinfo, count=BIG) == 1
           and m2.word(sinfo) == 192000 and bits(sinfo + 4) == 24 and m2.read_cstr(sinfo + 26) == 'FLAC',
           f'offline Song Info probes real 24-bit/192 kHz from local .flac STREAMINFO ({m2.word(sinfo)}, {bits(sinfo + 4)})')
    rid = m2.call(PSYMS['tda_queue_add'], a0=tr)
    qrec = _rec_at(m2, 'td://hr99', rid=rid, meta='t\t240\t\t1\t2\t1', title='HiRes Symphony')
    _set_playing(m2, qrec)
    m2.proc.clear()
    expect(m2.call(PSYMS['td_start_player'], count=BIG) == 1
           and any(dl_file in p for p in m2.proc),
           f'downloaded Hi-Res .flac plays locally offline with zero network calls ({m2.proc})')
    # Self-healing: a file that is corrupt on the card leaves dl.idx when it is asked for
    m2b = R.machine()
    m2b.wifi = 0
    m2b.fs['/mnt/data/tidal.conf'] = _signed_conf_bytes()
    m2b.fs.update(saved_dl)
    m2b.fs[dl_file] = b'NOT_A_FLAC' * 600
    expect(m2b.call(PSYMS['tda_dl_path'], a0=m2b.cstr('hr99'), a1=m2b.alloc(160), a2=160, count=BIG) == 0
           and _dl_count(m2b) == 0 and dl_file not in m2b.fs,
           'a corrupt or size-mismatched file is pruned when it is asked for')
    # Corrupt non-FLAC HTTP 200 payload is rejected before publishing
    m2c = R.machine()
    m2c.wifi = 4
    m2c.fs['/mnt/data/tidal.conf'] = _signed_conf_bytes()
    m2c.call(PSYMS['tda_quality_set'], a0=2, count=BIG)
    m2c.curl_site = lambda url, opts: (
        {'code': 200, 'body': json.dumps({'audioQuality': 'LOSSLESS', 'manifestMimeType': 'application/vnd.tidal.bts',
         'manifest': base64.b64encode(json.dumps({'mimeType': 'audio/flac', 'codecs': 'flac', 'urls': ['https://cdn.tidal.com/bad.flac']}).encode()).decode()}).encode()}
        if 'playbackinfopostpaywall' in url else {'code': 200, 'body': b'<html>error page</html>' * 400, 'type': 'application/octet-stream'}
    )
    m2c.thread = None
    m2c.call(PSYMS['tda_dl_add'], a0=tr, count=BIG); _drain(m2c)
    expect(_dl_count(m2c) == 0,
           'corrupt/non-FLAC audio response is rejected by header check and never published')
    # Remove download cleans up audio file, .lrc lyrics and manifest
    expect(m2.call(PSYMS['tda_dl_remove'], a0=m2.cstr('hr99'), count=BIG) == 0 and _dl_count(m2) == 0
           and dl_file not in m2.fs and lrc_file not in m2.fs, 'tda_dl_remove deletes audio, .lrc and updates dl.idx')


def offline_collection_tests(ctx):
    expect = ctx.expect
    # Collection snapshot (col.idx) + Recent Activity (recent.idx) persist across reboot for instant offline browse
    m3 = LVTD(signed_in=True)
    m3.curl_site = lambda url, opts: {'code': 200, 'body': collection(url, ALBUMS[:2])}
    m3.thread = None
    m3.call(PSYMS['tda_sync'], count=BIG); _drain(m3)
    _call_more(
        m3, PSYMS['tda_recent_note'], a0=2, a1=m3.cstr('99'), a2=m3.cstr('Yorushika'), a3=m3.cstr(''),
        more=(m3.cstr(COVER_ID % 1), 0, 0))
    expect('/mnt/mmc/.m1plus/tidal/col.idx' in m3.fs and '/mnt/mmc/.m1plus/tidal/recent.idx' in m3.fs,
           'sync writes col.idx and recent_note writes recent.idx on SD card')
    persisted = {k: m3.fs[k] for k in ('/mnt/mmc/.m1plus/tidal/col.idx', '/mnt/mmc/.m1plus/tidal/recent.idx')}
    m4 = LVTD(signed_in=True)
    m4.wifi = 0
    m4.fs.update(persisted)
    cnts = m4.alloc(16)
    m4.call(PSYMS['tda_col_summary'], a0=cnts, a1=0, a2=0, count=BIG)
    rec_buf = m4.alloc(400)
    rn = m4.call(PSYMS['tda_recent_list'], a0=rec_buf, a1=1, count=BIG)
    expect(m4.word(cnts + 4) == 2 and rn == 1 and m4.read_cstr(rec_buf + 1 + TD_ID) == 'Yorushika',
           f'cold offline boot restores synced albums ({m4.word(cnts + 4)}) and Recent Activity ({rn}, {m4.read_cstr(rec_buf + 1 + TD_ID)!r})')


def mixes_and_similar_tests(ctx):
    expect = ctx.expect
    # All of a feed's mixes, a mix's tracks (/mixes/{id}/items) & Similar Artists (/artists/{id}/similar)
    m = LVTD(signed_in=True)
    mix_urls = []
    def mix_site(url, opts):
        mix_urls.append(url)
        if 'pages/data/mixes' in url:
            return {'code': 200, 'body': json.dumps({'rows': [{'modules': [{'pagedList': {'items': [
                {'id': 'mx1', 'title': 'My Mix 1', 'subTitle': 'Yorushika, Eve',
                 'images': {'MEDIUM': {'url': 'https://resources.tidal.com/images/a1b2c3d4/e5f6/1111/2222/333344445555/320x320.jpg'}}},
                {'id': 'mx2', 'title': 'My Daily Discovery', 'subTitle': 'Fresh picks'},
            ]}}]}]}).encode()}
        if '/mixes/mx1/items' in url:
            return {'code': 200, 'body': json.dumps({'items': [
                {'item': {'id': 401, 'title': 'Sunny', 'duration': 210, 'artist': {'id': 9, 'name': 'Yorushika'}, 'album': {'id': 70, 'title': 'Gentou'}}},
            ]}).encode()}
        if '/artists/9/similar' in url:
            return {'code': 200, 'body': json.dumps({'items': [
                {'id': 20, 'name': 'YOASOBI', 'picture': COVER_ID % 2},
                {'id': 21, 'name': 'ZUTOMAYO', 'picture': COVER_ID % 3},
            ]}).encode()}
        return {'code': 200, 'body': EMPTY_BODY}
    m.curl_site = mix_site
    m.thread = None
    m.call(PSYMS['tda_fetch_explore'], a0=TD_EX_MORE_MIXES, a1=m.cstr('pages/data/mixes'), count=BIG); _drain(m)
    desc = m.alloc(8)
    n_mx = m.call(PSYMS['tda_explore_playlists'], a0=TD_EX_MORE_MIXES, a1=m.cstr('pages/data/mixes'), a2=desc, count=BIG)
    p_mx = m.word(desc)
    mx0 = (m.read_cstr(p_mx), m.read_cstr(p_mx + TD_ID), m.read_cstr(p_mx + TD_ID + TD_TEXT), m.read_cstr(p_mx + TD_ID + 2 * TD_TEXT))
    m.call(PSYMS['tda_free_playlists'], a0=desc, count=BIG)
    expect(n_mx == 2 and mx0 == ('mx1', 'My Mix 1', 'Yorushika, Eve', 'a1b2c3d4-e5f6-1111-2222-333344445555'),
           f'the list of mixes has id, title, subtitle and UUID cover ({n_mx}, {mx0})')
    m.call(PSYMS['tda_fetch_mix_items'], a0=m.cstr('mx1'), count=BIG); _drain(m)
    n_mt = m.call(PSYMS['tda_mix_tracks'], a0=m.cstr('mx1'), a1=desc, count=BIG)
    m.call(PSYMS['tda_free_tracks'], a0=desc, count=BIG)
    expect(n_mt == 1 and any('/mixes/mx1/items' in u for u in mix_urls), f'mix tracks fetch works ({n_mt})')
    m.call(PSYMS['tda_fetch_artist_similar'], a0=m.cstr('9'), count=BIG); _drain(m)
    n_sa = m.call(PSYMS['tda_artist_similar'], a0=m.cstr('9'), a1=desc, count=BIG)
    m.call(PSYMS['tda_free_artists'], a0=desc, count=BIG)
    expect(n_sa == 2 and any('/artists/9/similar' in u for u in mix_urls), f'similar artists fetch works ({n_sa})')


def mix_cover_tests(ctx):
    """The cover of a mix is an address of its own, not a UUID: the list of a feed's mixes loads it."""
    expect = ctx.expect
    draw = lambda i, tok: f'https://images.tidal.com/0/EIAF/CAEQBhok{i}' + 'Zm9v' * 60 + f'?token={tok}'
    asked = []
    def site(url, opts):
        asked.append(url)
        if 'pages/data/mixes' in url:
            return {'code': 200, 'body': json.dumps({'rows': [{'modules': [{'pagedList': {'items': [
                {'id': f'mx{i}', 'title': f'My Mix {i}', 'subTitle': 'A, B',
                 'images': {k: {'width': w, 'height': w, 'url': draw(i, k + str(asked.count(url)))} for k, w in (('SMALL', 320), ('MEDIUM', 640), ('LARGE', 1500))}}
                for i in range(4)]}}]}]}).encode()}
        return {'code': 200, 'body': b'\xff\xd8\xff\xe0' + b'J' * 200} if '//images.' in url else {'code': 200, 'body': EMPTY_BODY}
    m = LVTD(signed_in=True)
    m.curl_site = site; m.thread = None
    covers = '/mnt/mmc/.m1plus/tidal/covers/'
    for i in range(4):
        h = 2166136261
        for b in draw(i, '')[:-7].encode(): h = (h ^ b) * 16777619 & 0xffffffff
        m.images['file://' + cover_file(f'u-{h:08x}')] = (8, 8, bytes((200, 60, 30, 255)) * 64)
    m.call(PSYMS['lvtd_list_open'], a0=TD_EX_MORE_MIXES, a1=m.cstr('pages/data/mixes'), a2=m.cstr('Mixes'), count=BIG)
    for _ in range(3): arrive(m)
    drawn = [u for u in asked if '//images.' in u]
    files = [k for k in m.fs if k.startswith(covers)]
    expect(sorted(set(drawn)) == [draw(i, 'SMALL1') for i in range(4)] and len(files) == 4,
           f'each mix of the list gets its cover from the address the server gave, in the small size ({len(drawn)}, {files})')
    expect(pixel(m, 40, 90) == (200, 60, 30), f'and shows it ({pixel(m, 40, 90)})')
    asked.clear()
    m.call(PSYMS['tda_fetch_explore'], a0=TD_EX_MORE_MIXES, a1=m.cstr('pages/data/mixes'), count=BIG); arrive(m)
    expect(any('pages/data/mixes' in u for u in asked) and not [u for u in asked if '//images.' in u], 'a list read again, with other tokens, finds its covers on the card')


def playlist_edits_tests(ctx):
    expect = ctx.expect
    # Playlist Add & Remove (raw remote index over skipped null entries + cached ETag + 412 conflict reload)
    m = LVTD(signed_in=True)
    pl_reqs = []
    pl_412 = [False]
    def pl_site(url, opts):
        meth = opts.get(10036) or ('POST' if opts.get(10015) else 'GET')
        body = m.read_cstr(opts[10015]) if isinstance(opts.get(10015), int) else (opts.get(10015) or '')
        hdrs = opts.get('headers') or []
        pl_reqs.append((meth, url, body, hdrs))
        if '/playlists/pl-own-1/items/2' in url and meth == 'DELETE':
            if pl_412[0]:
                return {'code': 412, 'body': b'{"status":412}'}
            return {'code': 204, 'body': b'', 'head': ['ETag: "etag-43"']}
        if '/playlists/pl-own-1/items' in url and meth == 'GET':
            return {'code': 200, 'body': json.dumps({'totalNumberOfItems': 3, 'items': [
                {'type': 'track', 'item': {'id': 401, 'title': 'A', 'duration': 180, 'artist': {'id': 1, 'name': 'Art'}, 'album': {'id': 2, 'title': 'Alb'}}},
                None,
                {'type': 'track', 'item': {'id': 402, 'title': 'B', 'duration': 180, 'artist': {'id': 1, 'name': 'Art'}, 'album': {'id': 2, 'title': 'Alb'}}},
            ]}).encode(), 'head': ['ETag: "etag-42"']}
        if '/playlists/pl-own-1?' in url:
            return {'code': 200, 'body': b'{"uuid":"pl-own-1"}', 'head': ['ETag: "etag-42"']}
        if '/playlists/pl-own-1/items' in url and meth == 'POST':
            return {'code': 200, 'body': b'{"addedItemIds":[401]}'}
        return {'code': 200, 'body': EMPTY_BODY}
    m.curl_site = pl_site
    m.thread = None
    m.call(PSYMS['tda_playlist_add_tracks'], a0=m.cstr('pl-own-1'), a1=m.cstr('401'), count=BIG); _drain(m)
    post_req = [r for r in pl_reqs if '/playlists/pl-own-1/items' in r[1] and r[0] == 'POST']
    expect(len(post_req) == 1 and 'trackIds=401' in post_req[0][2],
           f'tda_playlist_add_tracks sends POST with trackIds=401 ({post_req})')
    # Load playlist [A, null, B] -> displayed as [A, B]; removing display row 1 (B) MUST DELETE /items/2 with cached ETag
    m.call(PSYMS['tda_fetch_playlist'], a0=m.cstr('pl-own-1'), count=BIG); _drain(m)
    pl_reqs.clear()
    ver1 = m.call(PSYMS['tda_playlist_ver'], a0=m.cstr('pl-own-1'), count=BIG)
    m.call(PSYMS['tda_playlist_remove_track'], a0=m.cstr('pl-own-1'), a1=1, a2=m.cstr('402'), a3=ver1, count=BIG); _drain(m)
    del_req = [r for r in pl_reqs if '/playlists/pl-own-1/items/2' in r[1] and r[0] == 'DELETE']
    get_meta = [r for r in pl_reqs if '/playlists/pl-own-1?' in r[1] and r[0] == 'GET']
    expect(len(del_req) == 1 and len(get_meta) == 0,
           f'playlist remove maps [A, null, B] row 1 -> DELETE /items/2 using cached ETag without refetching ({pl_reqs})')
    # HTTP 412 conflict reloads playlist instead of corrupting local state
    m.call(PSYMS['tda_fetch_playlist'], a0=m.cstr('pl-own-1'), count=BIG); _drain(m)
    pl_reqs.clear(); pl_412[0] = True
    ver2 = m.call(PSYMS['tda_playlist_ver'], a0=m.cstr('pl-own-1'), count=BIG)
    m.call(PSYMS['tda_playlist_remove_track'], a0=m.cstr('pl-own-1'), a1=1, a2=m.cstr('402'), a3=ver2, count=BIG); _drain(m)
    expect(any(r[0] == 'GET' and '/playlists/pl-own-1/items' in r[1] for r in pl_reqs),
           f'HTTP 412 conflict reloads authoritative playlist ({pl_reqs})')


def lyrics_prefetch_tests(ctx):
    expect = ctx.expect
    # 2-slot lyrics prefetch: caching current + next track also prefetches next track lyrics into RAM
    m = R.machine()
    m.wifi = 4
    m.ps = 2
    m.fs['/mnt/data/tidal.conf'] = _signed_conf_bytes()
    ly_asked = []
    def ly_site(url, opts):
        if '/lyrics' in url:
            tid = url.split('/tracks/')[1].split('/')[0]
            ly_asked.append(tid)
            return {'code': 200, 'body': json.dumps({'subtitles': f'[00:01.00] Line of {tid}'}).encode()}
        if 'playbackinfopostpaywall' in url:
            tid = url.split('/tracks/')[1].split('/')[0]
            bts = base64.b64encode(json.dumps({'mimeType': 'audio/flac', 'codecs': 'flac', 'urls': [f'https://cdn.tidal.com/{tid}.flac']}).encode()).decode()
            return {'code': 200, 'body': json.dumps({'audioQuality': 'LOSSLESS', 'manifestMimeType': 'application/vnd.tidal.bts', 'manifest': bts}).encode()}
        return {'code': 200, 'body': _fake_flac(8192)}
    m.curl_site = ly_site
    m.call(PSYMS['tda_quality_set'], a0=2, count=BIG)
    r1 = _rec_at(m, 'td://801', rid=-0x20000010, meta='t\t180\t\t1\t2\t0', title='One')
    r2 = _rec_at(m, 'td://802', rid=-0x20000011, meta='t\t180\t\t1\t2\t0', title='Two')
    dq = m.new_deque([r1, r2])
    m.setword(pod.DATA['PLAY_QUEUE'][0], dq)
    m.play_pos = 0
    tr_tmp = _track(m, '801')
    m.call(PSYMS['tda_queue_add'], a0=tr_tmp)
    m.thread = None; m.timers.clear()
    m.call(PSYMS['td_start_player'], count=BIG); _drain(m)
    pt = [cb for cb, _ in m.timers if cb == PSYMS['td_play_tick']][0]
    m.call(pt, a0=0, count=BIG)
    ct = [cb for cb, _ in m.timers if cb == PSYMS['td_cache_tick']][0]
    m.call(ct, a0=0, count=BIG); _drain(m)
    ln_out = m.alloc(4)
    p_ly2 = m.call(PSYMS['tda_lyrics'], a0=m.cstr('802'), a1=ln_out, count=BIG)
    expect(p_ly2 != 0 and m.read_cstr(p_ly2) == '[00:01.00] Line of 802' and '802' in ly_asked,
           f'next-track lyrics are prefetched into 2-slot RAM cache ({m.read_cstr(p_ly2) if p_ly2 else None!r}, asked={ly_asked})')


def artist_info_tests(ctx):
    expect = ctx.expect
    # Artist bio, Album review ([wimpLink] stripping) & Track credits (Song Info)
    m = LVTD(signed_in=True)
    def info_site(url, opts):
        if '/artists/9/bio' in url:
            return {'code': 200, 'body': json.dumps({
                'source': 'TiVo',
                'text': '[wimpLink artistId="9"]Yorushika[/wimpLink] is a Japanese rock duo.<br/>Formed in 2017.',
            }).encode()}
        if '/albums/77/review' in url:
            return {'code': 200, 'body': json.dumps({
                'source': 'TiVo',
                'text': 'A lyrical standout featuring [wimpLink albumId="77"]Gentou[/wimpLink].',
            }).encode()}
        if '/tracks/771/credits' in url:
            return {'code': 200, 'body': json.dumps([
                {'type': 'Producer', 'contributors': [{'name': 'n-buna'}]},
                {'type': 'Composer', 'contributors': [{'name': 'n-buna'}, {'name': 'suis'}]},
                {'type': 'Producer', 'contributors': [{'name': 'Kitani'}]},
            ]).encode()}
        return {'code': 404, 'body': b'{}'}
    m.curl_site = info_site
    m.thread = None
    m.call(PSYMS['tda_fetch_artist_bio'], a0=m.cstr('9'), count=BIG); _drain(m)
    tb, sb = m.alloc(512), m.alloc(64)
    expect(_call_more(m, PSYMS['tda_artist_bio'], a0=m.cstr('9'), a1=tb, a2=512, a3=sb, more=(64,)) == 1
           and m.read_cstr(tb) == 'Yorushika is a Japanese rock duo.\nFormed in 2017.' and m.read_cstr(sb) == 'TiVo',
           f'artist bio strips [wimpLink] and <br/> cleanly ({m.read_cstr(tb)!r}, {m.read_cstr(sb)!r})')
    m.call(PSYMS['tda_fetch_album_review'], a0=m.cstr('77'), count=BIG); _drain(m)
    expect(_call_more(m, PSYMS['tda_album_review'], a0=m.cstr('77'), a1=tb, a2=512, a3=sb, more=(64,)) == 1
           and m.read_cstr(tb) == 'A lyrical standout featuring Gentou.',
           f'album review strips [wimpLink] cleanly ({m.read_cstr(tb)!r})')
    m.call(PSYMS['tda_fetch_track_credits'], a0=m.cstr('771'), count=BIG); _drain(m)
    cdesc = m.alloc(8)
    nc = m.call(PSYMS['tda_track_credits'], a0=m.cstr('771'), a1=cdesc, count=BIG)
    cp = m.word(cdesc)
    creds = [(m.read_cstr(cp + i * 240), m.read_cstr(cp + i * 240 + 48)) for i in range(nc)]
    m.call(PSYMS['tda_free_credits'], a0=cdesc, count=BIG)
    expect(creds == [('Producer', 'n-buna, Kitani'), ('Composer', 'n-buna, suis')],
           f'track credits merge duplicate roles and join contributors ({creds})')
    expect(_call_more(m, PSYMS['lvtd_info_open'], a0=0, a1=m.cstr('9'), a2=m.cstr('Yorushika'), a3=m.cstr(''), more=(m.cstr(''),)) == 0,
           'Artist Info page opens cleanly with circular headshot mask')
    m.settle(); m.call(PSYMS['lvh_back'], count=BIG); m.destroy()
    expect(_call_more(m, PSYMS['lvtd_info_open'], a0=1, a1=m.cstr('77'), a2=m.cstr('Gentou'), a3=m.cstr('Yorushika'), more=(m.cstr(''),)) == 0,
           'Album Info page opens cleanly')
    m.settle(); m.call(PSYMS['lvh_back'], count=BIG); m.destroy()
    # Info of another item while one Info page is open shows that item; Back returns to the first
    def info(is_album, tid, title):
        r = _call_more(m, PSYMS['lvtd_info_open'], a0=is_album, a1=m.cstr(tid), a2=m.cstr(title), a3=m.cstr(''), more=(m.cstr(''),))
        m.settle()
        return r
    shown = lambda title: title + b'\0' in bytes(m.u.mem_read(PSYMS['lvti'], 0x400))
    expect(info(0, '9', 'Yorushika') == 0 and shown(b'Yorushika'), 'Artist Info is up')
    expect(info(1, '77', 'Gentou') == 0 and shown(b'Gentou') and not shown(b'Artist Info'),
           'Album Info of another item opens with that item')
    m.call(PSYMS['lvh_back'], count=BIG); m.destroy(); m.destroy()  # both pages: the emulator's windows share one handle
    r771 = _rec_at(m, 'td://771', rid=-0x20000020, meta='t\t240\t\t1\t2\t0', title='Spring Thief', artist='Yorushika', album='Gentou')
    expect(m.call(PSYMS['lvsonginfo_open'], a0=r771, count=BIG) == 0, 'Song Info opens for TIDAL track with credits')
    m.settle(); m.call(PSYMS['lvh_back'], count=BIG); m.destroy()


def playlist_create_tests(ctx):
    expect = ctx.expect
    # Playlist creation from the track picker
    m = LVTD(signed_in=True)
    pl_ops = []
    def fy_site(url, opts):
        mth = opts.get(10036) or ('POST' if opts.get(10015) else 'GET')
        body = m.read_cstr(opts[10015]) if isinstance(opts.get(10015), int) else (opts.get(10015) or '')
        if '/users/' in url and '/playlists' in url and mth == 'POST':
            pl_ops.append(('CREATE', url, body))
            return {'code': 200, 'body': json.dumps({'uuid': 'pl-new-1', 'title': 'Road Trip', 'numberOfTracks': 0, 'creator': {'id': 7}}).encode()}
        if '/playlists/pl-new-1/items' in url and mth == 'POST':
            pl_ops.append(('ADD', url, body))
            return {'code': 200, 'body': b'{}'}
        if '/playlists/pl-new-1' in url and mth == 'GET':
            return {'code': 200, 'body': b'{"uuid":"pl-new-1"}', 'head': ['ETag: "et-new"']}
        if '/playlists/pl-new-1' in url and mth == 'DELETE':
            pl_ops.append(('DELETE', url, ''))
            return {'code': 204, 'body': b''}
        return {'code': 404, 'body': b'{}'}
    m.curl_site = fy_site
    m.thread = None
    # Create playlist (+ add track) & Delete playlist; lvtd_pl_pick opens even with 0 playlists
    expect(m.call(PSYMS['lvtd_pl_pick'], a0=m.cstr('771'), a1=m.cstr(''), count=BIG) == 0,
           'Add to Playlist picker opens even with 0 own playlists (New Playlist row)')
    m.settle(); m.call(PSYMS['lvh_back'], count=BIG); m.destroy()
    m.call(PSYMS['tda_playlist_create'], a0=m.cstr('Road Trip'), a1=m.cstr('771'), count=BIG); _drain(m)
    cp = m.alloc(8)
    np = m.call(PSYMS['tda_col_playlists'], a0=cp, count=BIG)
    p0_id = m.read_cstr(m.word(cp)) if np else ''
    m.call(PSYMS['tda_free_playlists'], a0=cp)
    expect(any(op[0] == 'CREATE' and 'title=Road%20Trip' in op[2] for op in pl_ops)
           and any(op[0] == 'ADD' and 'trackIds=771' in op[2] for op in pl_ops)
           and np == 1 and p0_id == 'pl-new-1',
           f'tda_playlist_create creates playlist, adds track, and updates collection ({pl_ops}, np={np}, id={p0_id!r})')
    m.call(PSYMS['tda_playlist_delete'], a0=m.cstr('pl-new-1'), count=BIG); _drain(m)
    expect(any(op[0] == 'DELETE' for op in pl_ops) and m.call(PSYMS['tda_col_playlists'], a0=cp, count=BIG) == 0,
           f'tda_playlist_delete deletes own playlist and removes it from collection ({pl_ops})')


def playlist_add_all_tests(ctx):
    """The "..." of a radio or a mix adds all of it to one of the user's own playlists, or to a new one."""
    expect = ctx.expect
    m = LVTD(signed_in=True)
    ops, refuse = [], [0]
    songs = [('901', 'Cut B'), ('902', 'Cut C'), ('903', 'Cut A')]
    def site(url, opts):
        mth = opts.get(10036) or ('POST' if opts.get(10015) else 'GET')
        body = m.read_cstr(opts[10015]) if isinstance(opts.get(10015), int) else (opts.get(10015) or '')
        if '/radio' in url or '/mixes/' in url:
            return {'code': 200, 'body': json.dumps({'items': [
                {'id': i, 'title': t, 'duration': 200, 'artist': {'id': '9', 'name': 'Sim'}, 'album': {'id': '70', 'title': 'LP'}} for i, t in songs]}).encode()}
        if '/users/' in url and '/playlists' in url and mth == 'POST':
            ops.append(('CREATE', body))
            return {'code': 200, 'body': json.dumps({'uuid': f'pl-{len(ops)}', 'title': 'Mine', 'numberOfTracks': 0, 'creator': {'id': 7}}).encode()}
        if '/items' in url and mth == 'POST':
            ops.append(('ADD', url.split('/playlists/')[1].split('/')[0], body))
            return {'code': 500 if refuse[0] and len([o for o in ops if o[0] == 'ADD']) >= refuse[0] else 200, 'body': b'{}'}
        if '/playlists/pl-' in url:
            ops.append(('ETAG',))
            return {'code': 200, 'body': b'{"uuid":"pl"}', 'head': ['ETag: "e"']}
        return {'code': 200, 'body': EMPTY_BODY}
    m.curl_site = site; m.thread = None
    m.call(PSYMS['tda_playlist_create'], a0=m.cstr('Mine'), a1=m.cstr(''), count=BIG); _drain(m)
    ops.clear()
    def page(what):
        if what == 'mix': m.call(PSYMS['tds_open_mix'], a0=m.cstr('mx1'), a1=m.cstr('My Mix 1'), a2=m.cstr('A, B'), a3=m.cstr(''), count=BIG)
        else: m.call(PSYMS['tds_open_radio'], a0=int(what == 'artist'), a1=m.cstr('771'), a2=m.cstr('春泥棒' * 8), count=BIG)
        arrive(m)
        m.tap_at(237, 25); m.settle(); m.tick(20)
        return L.menu(m)
    def close():
        m.call(PSYMS['lvh_back'], count=BIG); m.destroy()
    for what in ('track', 'artist', 'mix'):
        words = page(what)
        expect('Add to Playlist' in words and 'Download' in words, f'{what}: the menu has Add to Playlist ({words})')
        if what == 'track':  # in the order shown
            L.pick(m, 'Sort'); m.settle(); L.pick(m, 'Title'); arrive(m)
            m.tap_at(237, 25); m.settle(); m.tick(20)
        L.pick(m, 'Add to Playlist'); m.settle()
        ops.clear()
        m.call(PSYMS['lvtp_act'], a0=210, a1=1, count=BIG); _drain(m)  # LVC_TAP: the first playlist
        ids = '903,901,902' if what == 'track' else '901,902,903'
        expect([o for o in ops if o[0] == 'ADD'] == [('ADD', 'pl-1', f'onArtifactNotFound=SKIP&onDupes=SKIP&trackIds={ids}')],
               f'{what}: all of it goes to the playlist in one request ({ops})')
        m.destroy(); close(); m.settle()
    # New Playlist: the radio's title proposed, cut between characters
    page('track'); L.pick(m, 'Add to Playlist'); m.settle()
    m.call(PSYMS['lvtp_act'], a0=210, a1=0, count=BIG)
    raw = bytes(m.u.mem_read(PSYMS['lkp'], 0x1000))
    expect(('春泥棒' * 7).encode() + b'\0' in raw, 'New Playlist proposes the title of the radio, whole characters of it')
    ops.clear()
    m.call(PSYMS['lvtp_create_done'], a0=m.cstr('Spring'), count=BIG); _drain(m)
    expect([o[0] for o in ops] == ['CREATE', 'ETAG', 'ADD', 'ETAG'] and ops[2][2].endswith('trackIds=901,902,903'), f'and the new one gets all the songs ({ops})')
    out = m.alloc(8)
    m.call(PSYMS['tda_col_playlists'], a0=out, count=BIG)
    # Many tracks go in lots, each with the ETag of its time; what failed stops the rest
    many = [str(1000 + i) for i in range(150)]
    def lots():
        ops.clear(); m.call(PSYMS['tda_playlist_add_tracks'], a0=m.cstr('pl-1'), a1=m.cstr(','.join(many)), count=BIG); _drain(m)
        return [o[0] for o in ops], [o[2].split('trackIds=')[1].split(',') for o in ops if o[0] == 'ADD']
    kinds, sent = lots()
    expect(kinds == ['ETAG', 'ADD'] * 2 and sent == [many[:100], many[100:]], f'150 tracks: two requests ({kinds}, {[len(s) for s in sent]})')
    refuse[0] = 1
    kinds, sent = lots()
    expect(kinds == ['ETAG', 'ADD'], f'a refused lot ends it ({kinds})')
    # Two different lots for one playlist are two jobs, the same one twice is one
    refuse[0] = 0; ops.clear()
    for ids in ('1,2', '1,3', '1,2'): m.call(PSYMS['tda_playlist_add_tracks'], a0=m.cstr('pl-1'), a1=m.cstr(ids), count=BIG)
    _drain(m)
    expect([o[2].split('trackIds=')[1] for o in ops if o[0] == 'ADD'] == ['1,2', '1,3'], f'jobs with other tracks are kept apart ({ops})')


def playlist_add_partial_tests(ctx):
    """What did not go whole: a mix or a radio loaded in part is not added, and a lot that failed after others is told as such."""
    expect = ctx.expect
    m = LVTD(signed_in=True); m.thread = None
    ops, toasts, have, refuse, tap = [], [], [0], [()], [0]
    orig, word = m._hook, lambda o: o[2].split('trackIds=')[1].split(',')
    m.handlers[PSYMS['pod_toast']] = 'toast_cap'
    def hook(u, address, size, ud):
        if m.handlers.get(address) != 'toast_cap': return orig(u, address, size, ud)
        toasts.append(m.read_cstr(u.reg_read(UC_MIPS_REG_A0)))
        u.reg_write(UC_MIPS_REG_PC, u.reg_read(UC_MIPS_REG_RA))
    m._hook = hook
    def site(url, opts):
        mth = opts.get(10036) or ('POST' if opts.get(10015) else 'GET')
        body = m.read_cstr(opts[10015]) if isinstance(opts.get(10015), int) else (opts.get(10015) or '')
        if '/mixes/' in url or '/radio' in url:
            at, lim = (int(url.split(k)[1].split('&')[0]) for k in ('offset=', 'limit=')); ops.append(('PAGE', at))
            total = 150 if '/mixes/' in url else 75
            if at and have[0] == 'error': return {'code': 500, 'body': b'{}'}
            end = min(at + lim, total if have[0] in ('all', 'error') else have[0])
            return {'code': 200, 'body': json.dumps({**({} if have[0] == 30 and at else {'totalNumberOfItems': total}), 'items': [
                {'id': 1000 + i, 'title': 'T', 'duration': 200, 'artist': {'id': '9', 'name': 'Sim'}, 'album': {'id': '70', 'title': 'LP'}} for i in range(at, end)]}).encode()}
        if '/tracks/777/' in url:
            ops.append(('SONG',)); return {'code': 404, 'body': b'{}'}
        if '/users/' in url and '/playlists' in url and mth == 'POST':
            ops.append(('CREATE', body))
            return {'code': 200, 'body': json.dumps({'uuid': 'pl-9', 'title': 'Mine', 'numberOfTracks': 0, 'creator': {'id': 7}}).encode()}
        if '/items' in url and mth == 'POST':
            ops.append(('ADD', url, body))
            if tap[0] == len([o for o in ops if o[0] == 'ADD']): tap[0] = 0; m.nested(PSYMS['td_enqueue'], 15, -1, m.cstr(''), m.cstr('777'), 0, m.cstr(''))
            return {'code': 500 if len([o for o in ops if o[0] == 'ADD']) in refuse[0] else 200, 'body': b'{}'}
        if '/playlists/pl-' in url:
            ops.append(('GET',))
            return {'code': 200, 'body': b'{"uuid":"pl-9","title":"Mine","numberOfTracks":97}', 'head': ['ETag: "e"']}
        return {'code': 200, 'body': EMPTY_BODY}
    m.curl_site = site
    kinds = lambda: [o[0] for o in ops]
    def told():
        toasts.clear(); m.us += 2_500_000; m.call(PSYMS['td_mut_tick'], a0=0, count=BIG)
        return list(toasts)
    def do(sym, *a):
        ops.clear(); m.call(PSYMS[sym], a0=a[0], a1=a[1], count=BIG); _drain(m)
        return told()
    many = m.cstr(','.join(str(1000 + i) for i in range(150)))

    # A song tapped during the first lot goes before the second, and the ETag is read after it
    tap[0] = 1
    said = do('tda_playlist_add_tracks', m.cstr('pl-9'), many)
    expect(kinds() == ['GET', 'ADD', 'SONG', 'GET', 'ADD'] and said == ['Added to Playlist'], f'a song goes between two lots ({kinds()}, {said})')
    # The second lot fails: some were added. The first: none
    for bad, want in (((2,), 'Only some songs were added'), ((1,), 'Failed')):
        refuse[0] = bad; said = do('tda_playlist_add_tracks', m.cstr('pl-9'), many)
        expect(said == [want], f'lot {bad} refused: {want} ({said}, {kinds()})')
    # A new playlist stays when its tracks fail, and its count is TIDAL's
    out = m.alloc(8)
    for bad, want, count in (((2,), 'Only some songs were added', 97), ((1,), 'Playlist created without songs', 0), ((), 'Playlist created', 97)):
        refuse[0] = bad; said = do('tda_playlist_create', m.cstr('Mine'), many)
        m.call(PSYMS['tda_col_playlists'], a0=out, count=BIG)
        got = m.word(m.word(out) + 344)   # (td_playlist_t.tracks)
        expect(said == [want] and got == count and kinds().count('CREATE') == 1, f'new playlist, lot {bad} refused: {want}, {count} tracks ({said}, {got}, {kinds()})')

    # One tapped during the last lot goes before the count of a new playlist is asked for
    tap[0] = 2; do('tda_playlist_create', m.cstr('Mine'), many)
    expect(kinds() == ['CREATE', 'GET', 'ADD', 'GET', 'ADD', 'SONG', 'GET'], f'a song goes before the count ({kinds()})')

    # A mix whose second page failed, or came empty
    have[0] = 'error'
    m.call(PSYMS['tds_open_mix'], a0=m.cstr('mx1'), a1=m.cstr('My Mix 1'), a2=m.cstr('A, B'), a3=m.cstr(''), count=BIG); arrive(m)
    def add():
        m.tap_at(237, 25); m.settle(); m.tick(20); toasts.clear(); ops.clear()
        L.pick(m, 'Add to Playlist'); m.settle()
    def again(then, pages):
        have[0] = then; add(); said = list(toasts)
        arrive(m)
        expect(said == ['Not all songs loaded, loading again'] and kinds() == ['PAGE'] * pages, f'what came in part is loaded again, not added (then {then}: {said}, {ops})')
    def goes(lots, what):
        add(); ops.clear()
        m.call(PSYMS['lvtp_act'], a0=210, a1=1, count=BIG); _drain(m)   # LVC_TAP: the first playlist
        sent = [len(word(o)) for o in ops if o[0] == 'ADD']
        expect(not toasts and sent == lots, f'{what} ({toasts}, {sent})')
    again('error', 2); again(100, 2); again('all', 2)
    goes([100, 50], 'once whole, all 150 go')
    m.destroy(); m.call(PSYMS['lvh_back'], count=BIG); m.destroy(); m.settle()

    # A radio is the first 50 that TIDAL has; fewer than that is a part of it, also when the empty page has no total
    for tid, first in (('771', 'all'), ('772', 30)):
        have[0] = first
        m.call(PSYMS['tds_open_radio'], a0=0, a1=m.cstr(tid), a2=m.cstr('Song'), count=BIG); arrive(m)
        if first != 'all': again('all', 1)
        goes([50], f'a radio that first had {first}: 50 go')
        m.destroy(); m.call(PSYMS['lvh_back'], count=BIG); m.destroy(); m.settle()

    # Twelve playlists take every cache slot, the one of a mix that came in part too: none of them is asked for again
    PLAYLIST, MIX, OK = 2, 13, 2   # TD_K_PLAYLIST, TD_K_MIX_ITEMS, TD_ST_OK
    have[0] = 100; m.call(PSYMS['tda_fetch_mix_items'], a0=m.cstr('mx2'), count=BIG); _drain(m)
    was = m.call(PSYMS['tda_cut'], a0=MIX, a1=m.cstr('mx2'), count=BIG)
    for i in range(12): m.call(PSYMS['tda_fetch_playlist'], a0=m.cstr(f'list{i}'), count=BIG); _drain(m)
    for i in range(12): m.call(PSYMS['tda_reopen'], a0=PLAYLIST, a1=m.cstr(f'list{i}'), count=BIG)
    gone = m.call(PSYMS['tda_cut'], a0=MIX, a1=m.cstr('mx2'), count=BIG)
    states = [m.call(PSYMS['tda_state'], a0=PLAYLIST, a1=m.cstr(f'list{i}'), a2=0, count=BIG) for i in range(12)]
    expect(was == 1 and gone == 0 and states == [OK] * 12, f'a playlist in the slot of a mix that came in part is whole ({was}, {gone}, {states})')


def search_history_tests(ctx):
    expect = ctx.expect
    m = LVTD(signed_in=True)
    # Dedicated TIDAL search history file
    m.call(PSYMS['se_eng_open'], a0=0, a1=PSYMS['lib_td'], count=BIG)
    m.call(PSYMS['se_eng_rec_add'], a0=m.cstr('Yorushika'), count=BIG)
    m.call(PSYMS['se_eng_close'], count=BIG)
    hist_path = '/mnt/mmc/.m1plus/tidal/search-history'
    expect(hist_path in m.fs and b'Yorushika\n' in m.fs[hist_path]
           and '/mnt/mmc/.m1plus/navidrome/search-history' not in m.fs,
           f'TIDAL search history persists in its own card file ({[k for k in m.fs if "search-history" in k]})')


def download_stats_tests(ctx):
    expect = ctx.expect
    m = LVTD(signed_in=True)
    # Downloads stats & clear all (unlinks audio + lyrics)
    m.fs['/mnt/mmc/.m1plus/tidal/cache/911_q2.flac'] = _fake_flac(12288)
    m.call(PSYMS['tda_quality_set'], a0=2, count=BIG)
    tr_dl = _track(m, '911')
    m.call(PSYMS['tda_dl_add'], a0=tr_dl, count=BIG)
    m.fs['/mnt/mmc/.m1plus/tidal/lyrics/911.lrc'] = b'[00:01.00] Sunny'
    dkb, dcnt = m.alloc(4), m.alloc(4)
    m.call(PSYMS['tda_dl_stats'], a0=dkb, a1=dcnt, count=BIG)
    expect(m.word(dcnt) == 1 and m.word(dkb) >= 12,
           f'tda_dl_stats reports downloaded count and KB ({m.word(dcnt)}, {m.word(dkb)} KB)')
    m.call(PSYMS['tda_dl_clear'], count=BIG)
    m.call(PSYMS['tda_dl_stats'], a0=dkb, a1=dcnt, count=BIG)
    expect(m.word(dcnt) == 0 and m.word(dkb) == 0
           and '/mnt/mmc/.m1plus/tidal/downloads/911_q2.flac' not in m.fs
           and '/mnt/mmc/.m1plus/tidal/lyrics/911.lrc' not in m.fs,
           'tda_dl_clear removes downloaded audio, lyrics, and resets stats')


def album_badge_tests(ctx):
    expect = ctx.expect
    m = LVTD(signed_in=True)
    # MAX Hi-Res album helper
    r_hi = _rec_at(m, 'td://901', rid=-0x20000021, meta='a\tcov\t9\t10\t2000\t1', title='Gentou')
    r_lo = _rec_at(m, 'td://902', rid=-0x20000022, meta='a\tcov\t9\t14\t2400\t0', title='Plagiarism')
    expect(m.call(PSYMS['tds_album_hires'], a0=r_hi) == 1 and m.call(PSYMS['tds_album_hires'], a0=r_lo) == 0,
           'tds_album_hires distinguishes HI_RES_LOSSLESS albums for MAX header badge')


def offline_favorites_tests(ctx):
    expect = ctx.expect
    # Cold-start col.idx fav_ids grows cleanly on new stars before sync
    m = LVTD(signed_in=True)
    m.curl_site = lambda url, opts: {'code': 200, 'body': b'{}'}
    # Synthesize a valid TDD col.idx with 1 favorite track (uid=7)
    col_hdr = struct.pack('<IIiiii4i', 0x31434454, 7, 0, 0, 0, 0, 1, 0, 0, 0)
    m.fs['/mnt/mmc/.m1plus/tidal/col.idx'] = col_hdr + (b'100\0' + b'\0' * (TD_ID - 4))
    m.call(PSYMS['tda_signed_in'], count=BIG)  # triggers td_col_load_disk with fav_n=1, fav_cap=1
    for tid in ('101', '102', '103', '104', '105'):
        m.call(PSYMS['tda_star_track'], a0=m.cstr(tid), a1=1, count=BIG)
    _drain(m)
    expect(all(m.call(PSYMS['tda_is_fav_track'], a0=m.cstr(t)) == 1 for t in ('100', '101', '102', '103', '104', '105')),
           'cold-start col.idx fav_ids grows safely when adding stars before sync')


def search_retry_tests(ctx):
    expect = ctx.expect
    # Rapid search rock -> rocks -> rock resolves latest query without sticking spinning
    m = LVTD(signed_in=True)
    sr_seen = []
    def sr_site(url, opts):
        sr_seen.append(url)
        if 'query=rock&' in url and len(sr_seen) == 1:
            # While "rock" #1 is in flight, user rapidly types "rocks" then backspaces to "rock"
            m.nested(PSYMS['tda_search'], m.cstr('rocks'))
            m.nested(PSYMS['tda_search'], m.cstr('rock'))
        return {'code': 200, 'body': json.dumps({'tracks': {'items': []}, 'albums': {'items': []}, 'artists': {'items': []}, 'playlists': {'items': []}}).encode()}
    m.curl_site = sr_site
    m.thread = None
    m.call(PSYMS['tda_search'], a0=m.cstr('rock'), count=BIG); _drain(m)
    expect(m.call(PSYMS['tda_search_is'], a0=m.cstr('rock')) == 1 and len(sr_seen) == 2 and 'query=rock&' in sr_seen[-1],
           f'rapid rock->rocks->rock finishes on latest query "rock" without sticking ({sr_seen})')


def download_busy_tests(ctx):
    expect = ctx.expect
    # Download add rolls back TD_DL_WAIT when worker queue is full (TD_BUSY)
    m = LVTD(signed_in=True)
    m.curl_site = lambda url, opts: {'code': 200, 'body': b'{}'}
    m.thread = None
    # Fill all 32 worker slots with distinct album fetches (without draining worker)
    for k in range(32):
        m.call(PSYMS['tda_fetch_album'], a0=m.cstr(f'busy-{k}'), count=BIG)
    tr_b = _track(m, '999')
    rc_busy = m.call(PSYMS['tda_dl_add'], a0=tr_b, count=BIG)
    st_after = m.call(PSYMS['tda_dl_state'], a0=m.cstr('999'), a1=0, count=BIG)
    expect(rc_busy == (0xffffffff & -9) and st_after == 0,
           f'tda_dl_add rolls back TD_DL_WAIT on TD_BUSY ({rc_busy:#x}, state={st_after})')


def cache_index_tests(ctx):
    expect = ctx.expect
    # Audio cache index handles >256 cached files cleanly (270th file still hits tda_audio_cached)
    m13 = LVTD(signed_in=True)
    m13.call(PSYMS['tda_quality_set'], a0=1, count=BIG)
    m13.listing['/mnt/mmc/.m1plus/tidal/cache'] = [(f'tr{k}_q1.m4a', 8) for k in range(270)]
    for k in range(270):
        m13.fs[f'/mnt/mmc/.m1plus/tidal/cache/tr{k}_q1.m4a'] = b'\x00\x00\x00\x18ftypM4A ' + b'\x00' * 4096
    expect(m13.call(PSYMS['tda_audio_cached'], a0=m13.cstr('tr269'), count=BIG) == 1
           and m13.call(PSYMS['tda_audio_cached'], a0=m13.cstr('tr0'), count=BIG) == 1,
           'audio cache offline index grows beyond 256 files cleanly')
    # Nor does it end at 4096: the largest cache holds more short songs of a low quality
    m = R.machine(); m.call(PSYMS['tda_quality_set'], a0=1, count=BIG)
    m.dirs.add('/mnt/mmc/.m1plus/tidal/cache')
    m.fs.update({f'/mnt/mmc/.m1plus/tidal/cache/tr{k}_q1.m4a': b'' for k in range(5500)})
    got = [m.call(PSYMS['tda_audio_cached'], a0=m.cstr(f'tr{k}'), count=10 * BIG) for k in range(5501)]
    expect(got == [1] * 5500 + [0], f'every file of a full cache is known ({sum(got)})')


def download_yield_tests(ctx):
    expect = ctx.expect
    # Batch download yields between tracks so live playback resolves before 2nd download
    m = LVTD(signed_in=True)
    dl_order = []
    def dl_yield_site(url, opts):
        if 'playbackinfopostpaywall' in url:
            tid = url.split('/tracks/')[1].split('/')[0]
            dl_order.append('pb:' + tid)
            if tid == '501' and len(dl_order) == 1:
                # While track 501 is downloading, user initiates live playback of track 777
                m.nested(PSYMS['td_enqueue'], 15, -1, m.cstr(''), m.cstr('777'), 0, m.cstr(''))
            bts = base64.b64encode(json.dumps({'mimeType': 'audio/flac', 'codecs': 'flac', 'urls': [f'https://cdn.tidal.com/{tid}.flac']}).encode()).decode()
            return {'code': 200, 'body': json.dumps({'audioQuality': 'LOSSLESS', 'manifestMimeType': 'application/vnd.tidal.bts', 'manifest': bts}).encode()}
        if 'cdn.tidal.com' in url:
            return {'code': 200, 'body': _fake_flac(8192)}
        return {'code': 404, 'body': b'{}'}
    m.curl_site = dl_yield_site
    m.call(PSYMS['tda_quality_set'], a0=2, count=BIG)
    m.thread = None
    for tid in ('501', '502'):
        tb = _track(m, tid)
        m.call(PSYMS['tda_dl_add'], a0=tb, count=BIG)
    _drain(m)
    expect('pb:777' in dl_order and 'pb:502' in dl_order and dl_order.index('pb:777') < dl_order.index('pb:502'),
           f'batch download yields so live playback (777) runs before next queued download (502): {dl_order}')


def playlist_feedback_tests(ctx):
    expect = ctx.expect
    # Playlist edits wait for server confirmation before toasting (HTTP 500 -> error toast, HTTP 200 -> success)
    m15 = LVTD(signed_in=True)
    mut_toasts = []
    orig_h15 = m15._hook
    m15.handlers[PSYMS['pod_toast']] = 'mut_toast_cap'
    def mut_hook(u, address, size, ud):
        if m15.handlers.get(address) == 'mut_toast_cap':
            mut_toasts.append(m15.read_cstr(u.reg_read(UC_MIPS_REG_A0)))
            u.reg_write(UC_MIPS_REG_V0, 0)
            u.reg_write(UC_MIPS_REG_PC, u.reg_read(UC_MIPS_REG_RA))
            return
        return orig_h15(u, address, size, ud)
    m15._hook = mut_hook
    fail_post = [True]
    def mut_site(url, opts):
        mth = opts.get(10036) or ('POST' if opts.get(10015) else 'GET')
        if '/playlists/pl-m/items' in url and mth == 'POST':
            return {'code': 500 if fail_post[0] else 200, 'body': b'{}'}
        if '/playlists/pl-m?' in url:
            return {'code': 200, 'body': b'{"uuid":"pl-m"}', 'head': ['ETag: "e1"']}
        return {'code': 200, 'body': b'{}'}
    m15.curl_site = mut_site
    m15.thread = None; m15.timers.clear()
    expect(m15.call(PSYMS['tda_playlist_add_tracks'], a0=m15.cstr('pl-m'), a1=m15.cstr('401'), count=BIG) == 0,
           'playlist add enqueues cleanly')
    expect(mut_toasts == [], f'no premature success toast before server answers ({mut_toasts})')
    _drain(m15)
    mt = [cb for cb, _ in m15.timers if cb == PSYMS['td_mut_tick']]
    expect(len(mt) == 1, f'playlist mutation schedules UI toast timer ({mt})')
    m15.call(mt[0], a0=0, count=BIG)
    expect(mut_toasts == ['Failed'], f'HTTP 500 playlist add shows error toast after server reply ({mut_toasts})')
    mut_toasts.clear(); fail_post[0] = False; m15.timers.clear()
    m15.us += 2_500_000
    m15.call(PSYMS['tda_playlist_add_tracks'], a0=m15.cstr('pl-m'), a1=m15.cstr('401'), count=BIG)
    _drain(m15)
    mt = [cb for cb, _ in m15.timers if cb == PSYMS['td_mut_tick']]
    m15.call(mt[0], a0=0, count=BIG)
    expect(mut_toasts == ['Added to Playlist'], f'HTTP 200 playlist add shows confirmed success toast ({mut_toasts})')

    # Two playlist mutations (500 then 200) pace toasts across the 2000 ms display window
    mut_toasts.clear(); m15.timers.clear(); m15.us += 2_500_000
    seq_codes = [500, 200]
    def mut_seq_site(url, opts):
        mth = opts.get(10036) or ('POST' if opts.get(10015) else 'GET')
        if '/playlists/' in url and '/items' in url and mth == 'POST':
            return {'code': seq_codes.pop(0) if seq_codes else 200, 'body': b'{}'}
        if '/playlists/' in url:
            return {'code': 200, 'body': b'{"uuid":"pl-m"}', 'head': ['ETag: "e1"']}
        return {'code': 200, 'body': b'{}'}
    m15.curl_site = mut_seq_site
    m15.call(PSYMS['tda_playlist_add_tracks'], a0=m15.cstr('pl-m1'), a1=m15.cstr('401'), count=BIG)
    m15.call(PSYMS['tda_playlist_add_tracks'], a0=m15.cstr('pl-m2'), a1=m15.cstr('402'), count=BIG)
    _drain(m15)
    mt = [cb for cb, _ in m15.timers if cb == PSYMS['td_mut_tick']]
    expect(len(mt) == 1, f'queued playlist mutations share one toast timer ({mt})')
    r1 = m15.call(mt[0], a0=0, count=BIG)
    m15.us += 100_000  # 100 ms later: first toast must NOT be overwritten yet
    r_mid = m15.call(mt[0], a0=0, count=BIG)
    mid_seen = list(mut_toasts)
    m15.us += 2_000_000  # after 2 s toast window: second toast now fires cleanly
    r2 = m15.call(mt[0], a0=0, count=BIG)
    expect(mid_seen == ['Failed'] and mut_toasts == ['Failed', 'Added to Playlist'] and r1 == 8 and r_mid == 8 and r2 == 0,
           f'FIFO mut_q paces consecutive toasts by 2000 ms (mid={mid_seen}, final={mut_toasts}, r={(r1, r_mid, r2)})')


def playlist_stale_tests(ctx):
    expect = ctx.expect
    # Consecutive playlist removals: stale menu on B after A deleted rejects & reloads instead of deleting C
    m = LVTD(signed_in=True)
    c_reqs = []
    def c_site(url, opts):
        meth = opts.get(10036) or ('POST' if opts.get(10015) else 'GET')
        c_reqs.append((meth, url))
        if '/playlists/pl-seq/items' in url and meth == 'GET':
            return {'code': 200, 'body': json.dumps({'totalNumberOfItems': 3, 'items': [
                {'type': 'track', 'item': {'id': 401, 'title': 'A', 'duration': 180, 'artist': {'id': 1, 'name': 'Art'}, 'album': {'id': 2, 'title': 'Alb'}}},
                {'type': 'track', 'item': {'id': 402, 'title': 'B', 'duration': 180, 'artist': {'id': 1, 'name': 'Art'}, 'album': {'id': 2, 'title': 'Alb'}}},
                {'type': 'track', 'item': {'id': 403, 'title': 'C', 'duration': 180, 'artist': {'id': 1, 'name': 'Art'}, 'album': {'id': 2, 'title': 'Alb'}}},
            ]}).encode(), 'head': ['ETag: "seq-1"']}
        if '/playlists/pl-seq/items/' in url and meth == 'DELETE':
            return {'code': 204, 'body': b'', 'head': ['ETag: "seq-2"']}
        return {'code': 200, 'body': EMPTY_BODY}
    m.curl_site = c_site
    m.thread = None
    m.call(PSYMS['tda_fetch_playlist'], a0=m.cstr('pl-seq'), count=BIG); _drain(m)
    v0 = m.call(PSYMS['tda_playlist_ver'], a0=m.cstr('pl-seq'), count=BIG)
    c_reqs.clear()
    # Delete A (index 0, tid 401, ver v0) -> succeeds; cache is now [B(402), C(403)] with ver v1 != v0
    m.call(PSYMS['tda_playlist_remove_track'], a0=m.cstr('pl-seq'), a1=0, a2=m.cstr('401'), a3=v0, count=BIG); _drain(m)
    v1 = m.call(PSYMS['tda_playlist_ver'], a0=m.cstr('pl-seq'), count=BIG)
    expect(v1 != v0 and any(r[0] == 'DELETE' and '/items/0' in r[1] for r in c_reqs),
           f'removing A bumps playlist version ({v0} -> {v1}) and deletes /items/0 ({c_reqs})')
    # Stale menu action for B captured before A finished: (index=1, tid='402', ver=v0) MUST NOT delete /items/1 (C)
    c_reqs.clear()
    m.call(PSYMS['tda_playlist_remove_track'], a0=m.cstr('pl-seq'), a1=1, a2=m.cstr('402'), a3=v0, count=BIG); _drain(m)
    expect(not any(r[0] == 'DELETE' for r in c_reqs) and any(r[0] == 'GET' and '/playlists/pl-seq/items' in r[1] for r in c_reqs),
           f'stale consecutive remove rejects DELETE (does not delete C) and reloads playlist ({c_reqs})')


def playlist_view_remove_tests(ctx):
    """Remove from Playlist takes the song of the row, wherever a sort or a search of the page shows it."""
    names = ['Banana', 'Cherry', 'Apple']
    twice = ['Apple', 'Banana', 'Apple']
    for names, picks, find, want, row in ((names, (), '', 0, 0), (names, ('Title',), '', 2, 0), (names, ('Title', 'Title'), '', 1, 0), (names, ('Playlist Order',), '', 2, 0),
                                          (names, (), 'Cherry', 1, 0), (names, ('Playlist Order',), 'Cherry', 1, 0), (twice, ('Title',), '', 0, 0), (twice, ('Title',), '', 2, 1)):
        m = LVTD(signed_in=True); m.thread = None
        gone = []
        def site(url, opts):
            meth = opts.get(10036) or ('POST' if opts.get(10015) else 'GET')
            if meth == 'DELETE': gone.append(url)
            if '/playlists/pl-v/items' in url and meth == 'GET':
                return {'code': 200, 'body': json.dumps({'totalNumberOfItems': 3, 'items': [
                    {'type': 'track', 'item': {'id': 401 + names.index(t), 'title': t, 'duration': 180, 'artist': {'id': 1, 'name': 'Art'}, 'album': {'id': 2, 'title': 'Alb'}}}
                    for t in names]}).encode(), 'head': ['ETag: "v-1"']}
            return {'code': 204 if meth == 'DELETE' else 200, 'body': b'' if meth == 'DELETE' else EMPTY_BODY}
        m.curl_site = site
        scope = _rec_at(m, 'td://pl-v', rid=-0x20000030, meta='p\t\t3\t540\t1', title='Mine')
        m.call(PSYMS['songs_open_src_in'], a0=PSYMS['lib_td'], a1=3, a2=scope, a3=m.cstr('Mine'), count=BIG)
        arrive(m)
        for p in picks:
            m.tap_at(O['NAV_VIEW_X'] + 23, 25); m.settle()
            L.pick(m, 'Sort'); m.settle(); L.pick(m, p); m.settle()
        if find:
            m.point('down', 160, 120); m.tick(2)
            for y in (170, 220, 280, 340): m.point('move', 160, y); m.tick(2)
            m.point('up', 160, 340); m.settle(); m.tick(10)
            m.call(PSYMS['lvkb_set_text'], a0=m.cstr(find), count=BIG); m.call(PSYMS['lsg_act'], a0=160, a1=0, count=BIG); m.settle(); m.tick(10)
        m.tap_at(290, 50 + (48 if find else O['PH_TOP']) + 32 + row * L.ROW); m.tick(20); m.settle()
        for _ in range(2):
            if 'Remove from Playlist' in L.menu(m): break
            drag(m, 260, 360, 60, 360); m.settle(); m.tick(20)
        rows = L.menu(m)
        if 'Remove from Playlist' in rows: L.pick(m, 'Remove from Playlist')
        arrive(m)
        ctx.expect([u.split('?')[0].rsplit('/', 1)[1] for u in gone] == [str(want)], f'sorted by {picks}, search {find!r}: row {row} is item {want} of {names} ({gone}, {rows})')
        m.destroy()


def download_saturation_tests(ctx):
    expect = ctx.expect
    # Batch download continues even if all 31 remaining td.q slots fill up during track 1
    m = LVTD(signed_in=True)
    filled = [False]
    def full_dl_site(url, opts):
        if 'playbackinfopostpaywall' in url:
            tid = url.split('/tracks/')[1].split('/')[0]
            if tid == '511' and not filled[0]:
                filled[0] = True
                for k in range(31):
                    m.nested(PSYMS['tda_fetch_album'], m.cstr(f'qfill-{k}'))
            bts = base64.b64encode(json.dumps({'mimeType': 'audio/flac', 'codecs': 'flac', 'urls': [f'https://cdn.tidal.com/{tid}.flac']}).encode()).decode()
            return {'code': 200, 'body': json.dumps({'audioQuality': 'LOSSLESS', 'manifestMimeType': 'application/vnd.tidal.bts', 'manifest': bts}).encode()}
        if 'cdn.tidal.com' in url:
            return {'code': 200, 'body': _fake_flac(8192)}
        return {'code': 200, 'body': EMPTY_BODY}
    m.curl_site = full_dl_site
    m.call(PSYMS['tda_quality_set'], a0=2, count=BIG)
    m.thread = None
    for tid in ('511', '512'):
        tb = _track(m, tid)
        m.call(PSYMS['tda_dl_add'], a0=tb, count=BIG)
    _drain(m)
    expect(m.call(PSYMS['tda_dl_state'], a0=m.cstr('511'), a1=0, count=BIG) == 3
           and m.call(PSYMS['tda_dl_state'], a0=m.cstr('512'), a1=0, count=BIG) == 3,
           'batch download completes track 2 even when all 31 other td.q slots filled during track 1')


def playlist_limit_tests(ctx):
    expect = ctx.expect
    # Creating playlist #301 caps col.idx at TD_MAX_PLAYLISTS (300) so cold reload does not wipe collection
    m = LVTD(signed_in=True)
    def cap_site(url, opts):
        mth = opts.get(10036) or ('POST' if opts.get(10015) else 'GET')
        if '/users/' in url and '/playlists' in url and mth == 'POST':
            return {'code': 200, 'body': json.dumps({'uuid': 'pl-301', 'title': 'Brand New', 'numberOfTracks': 0, 'creator': {'id': 7}}).encode()}
        if '/favorites/tracks' in url:
            return {'code': 200, 'body': json.dumps({'items': [{'item': {'id': 901, 'title': 'Keep Me', 'duration': 180, 'artist': {'id': 1, 'name': 'A'}, 'album': {'id': 2, 'title': 'B'}}}]}).encode()}
        if '/users/' in url and '/playlists?' in url:
            return {'code': 200, 'body': json.dumps({'items': [{'uuid': f'pl-{k}', 'title': f'P{k}', 'numberOfTracks': 1, 'creator': {'id': 7}} for k in range(300)]}).encode()}
        return {'code': 200, 'body': EMPTY_BODY}
    m.curl_site = cap_site
    m.thread = None
    m.call(PSYMS['tda_sync'], count=BIG); _drain(m)
    m.call(PSYMS['tda_playlist_create'], a0=m.cstr('Brand New'), a1=m.cstr(''), count=BIG); _drain(m)
    saved_col = m.fs.get('/mnt/mmc/.m1plus/tidal/col.idx')
    reboot = LVTD(signed_in=True)
    reboot.fs['/mnt/mmc/.m1plus/tidal/col.idx'] = saved_col
    reboot.call(PSYMS['tda_signed_in'], count=BIG)
    cp18, ct18 = reboot.alloc(8), reboot.alloc(8)
    np18 = reboot.call(PSYMS['tda_col_playlists'], a0=cp18, count=BIG)
    nt18 = reboot.call(PSYMS['tda_col_tracks'], a0=ct18, count=BIG)
    reboot.call(PSYMS['tda_free_playlists'], a0=cp18); reboot.call(PSYMS['tda_free_tracks'], a0=ct18)
    expect(np18 == 300 and nt18 == 1,
           f'playlist #301 caps col.idx at 300 and cold reload preserves tracks + playlists ({np18}, {nt18})')


def download_unlink_tests(ctx):
    expect = ctx.expect
    # tda_dl_clear (in-place, no extra calloc) & tda_dl_remove preserve entries when unlink fails
    m = LVTD(signed_in=True)
    m.call(PSYMS['tda_quality_set'], a0=2, count=BIG)
    for tid in ('921', '922'):
        m.fs[f'/mnt/mmc/.m1plus/tidal/cache/{tid}_q2.flac'] = _fake_flac(12288)
        tb = _track(m, tid)
        m.call(PSYMS['tda_dl_add'], a0=tb, count=BIG)
    m.fail.add(('unlink', '/mnt/mmc/.m1plus/tidal/downloads/921_q2.flac'))
    # Single-track remove must refuse to drop index when unlink fails
    rc_rm_fail = m.call(PSYMS['tda_dl_remove'], a0=m.cstr('921'), count=BIG)
    expect(rc_rm_fail == (0xffffffff & -1) and m.call(PSYMS['tda_dl_state'], a0=m.cstr('921'), a1=0, count=BIG) == 3,
           f'tda_dl_remove fails honestly on unlink error and keeps track in index (rc={rc_rm_fail:#x})')
    # Batch clear compacts failed entries in-place without extra allocation
    rc_clr = m.call(PSYMS['tda_dl_clear'], count=BIG)
    dkb19, dcnt19 = m.alloc(4), m.alloc(4)
    m.call(PSYMS['tda_dl_stats'], a0=dkb19, a1=dcnt19, count=BIG)
    expect(rc_clr == (0xffffffff & -1) and m.word(dcnt19) == 1
           and m.call(PSYMS['tda_dl_state'], a0=m.cstr('921'), a1=0, count=BIG) == 3
           and m.call(PSYMS['tda_dl_state'], a0=m.cstr('922'), a1=0, count=BIG) == 0,
           f'tda_dl_clear fails honestly on unlink error and keeps undeleted track in index (rc={rc_clr:#x}, cnt={m.word(dcnt19)})')


def download_signout_tests(ctx):
    expect = ctx.expect
    # Sign out while a download is waiting cancels downloads and exits worker without spinning
    m = LVTD(signed_in=True)
    m.curl_site = lambda url, opts: {'code': 200, 'body': b'{}'}
    m.call(PSYMS['tda_quality_set'], a0=2, count=BIG)
    m.thread = None
    tb20 = _track(m, '777')
    expect(m.call(PSYMS['tda_dl_add'], a0=tb20, count=BIG) == 0, 'queued download accepted before logout')
    expect(m.call(PSYMS['tda_logout'], count=BIG) == 0, 'logout enqueues with higher priority than download')
    # Worker runs TD_J_LOGOUT (prio 1) before TD_J_DL (prio 4) and MUST terminate cleanly (no infinite busy loop)
    _drain(m)
    expect(m.call(PSYMS['tda_signed_in'], count=BIG) == 0
           and m.call(PSYMS['tda_dl_state'], a0=m.cstr('777'), a1=0, count=BIG) == 0,
           'logout cancels waiting downloads and worker terminates cleanly without spinning')


def _saved_download():
    m = LVTD(signed_in=True)
    m.wifi = 0
    m.call(PSYMS['tda_quality_set'], a0=3, count=BIG)
    m.fs['/mnt/mmc/.m1plus/tidal/cache/hr99_q3.flac'] = _fake_flac()
    m.call(PSYMS['tda_dl_add'], a0=_track(m, 'hr99'), count=BIG)
    return {k: v for k, v in m.fs.items() if '/tidal/dl' in k or '/tidal/downloads/' in k}


DL_ROOT = '/mnt/mmc/.m1plus/tidal'


def _bts(tid):
    man = {'mimeType': 'audio/flac', 'codecs': 'flac', 'urls': [f'https://cdn.tidal.com/{tid}.flac']}
    return json.dumps({'audioQuality': 'LOSSLESS', 'manifestMimeType': 'application/vnd.tidal.bts',
                       'manifest': base64.b64encode(json.dumps(man).encode()).decode()}).encode()


def _dl_site(files, log, cdn=None):
    """TIDAL's answers for downloads: files maps a track id to its bytes, a Range is honoured. cdn(url, opts, answer) may change one."""
    def site(url, opts):
        if 'playbackinfopostpaywall' in url:
            log.append(('info', url.split('/tracks/')[1].split('/')[0]))
            return {'code': 200, 'body': _bts(log[-1][1])}
        if 'cdn.tidal.com' in url:
            data, rng = files[url.rsplit('/', 1)[1].split('.')[0]], opts.get(10007)
            start = int(rng.rstrip('-')) if rng else 0
            log.append(('cdn', start, opts.get(13, 0)))
            r = {'code': 206 if start else 200, 'body': data[start:], 'chunk': 4096,
                 'head': [f'Content-Range: bytes {start}-{len(data) - 1}/{len(data)}'] if start else []}
            return cdn(url, opts, r) if cdn else r
        log.append(('api', url))
        return {'code': 200, 'body': EMPTY_BODY}
    return site


def _dl_machine(files, log, cdn=None):
    m = LVTD(signed_in=True)
    m.call(PSYMS['tda_quality_set'], a0=2, count=BIG)
    m.curl_site = _dl_site(files, log, cdn)
    m.thread = None
    return m


def _dl_st(m, tid): return m.call(PSYMS['tda_dl_state'], a0=m.cstr(tid), a1=0, count=BIG)


def _hooked(m, name, before):
    """Run before(first argument, second) in front of the mock of a stock or libc call."""
    orig = m._hook
    def hook(u, address, size, ud):
        if m.handlers.get(address) == name: before(u.reg_read(UC_MIPS_REG_A0), u.reg_read(UC_MIPS_REG_A1))
        return orig(u, address, size, ud)
    m._hook = hook


def download_late_song_tests(ctx):
    """A song tapped while a finished file is moved into place does not cost the file."""
    log = []
    m = _dl_machine({'601': _fake_flac(20000)}, log)
    done = []
    def tapped(src, dst):
        if m.read_cstr(src).endswith('601_q2.flac.part') and not done:
            done.append(1)
            m.nested(PSYMS['td_enqueue'], 15, -1, m.cstr(''), m.cstr('777'), 0, m.cstr(''))
    _hooked(m, 'rename', tapped)
    m.call(PSYMS['tda_dl_add'], a0=_track(m, '601'), count=BIG)
    _drain(m)
    ctx.expect(done and _dl_st(m, '601') == 3 and DL_ROOT + '/downloads/601_q2.flac' in m.fs,
               f'a finished download is kept when a song is tapped at its end (state {_dl_st(m, "601")})')


def prefetch_yield_tests(ctx):
    """A request goes before the prefetch, also when it comes while the worker is only starting it."""
    expect = ctx.expect
    files = {t: _fake_flac(60000) for t in ('601', '602', '777')}
    stored = DL_ROOT + '/cache/601_q2.flac'
    def run(ask, at_start=True, waiting=None):
        log, asked = [], []
        def tap():
            if m.prefetching and not asked:
                asked.append(len(log))
                ask(m)
        half = lambda url, sent, total: tap() if sent > 20000 and not at_start else None
        m = R.machine()
        m.wifi, m.thread = 4, None
        m.fs['/mnt/data/tidal.conf'] = _signed_conf_bytes()
        m.call(PSYMS['tda_quality_set'], a0=2, count=BIG)
        m.curl_site = _dl_site(files, log, lambda url, opts, r: {**r, 'xfer': half})
        m.prefetching = False
        if at_start:
            m.u.hook_add(UC_HOOK_CODE, lambda *_: tap(), begin=PSYMS['td_run_job'], end=PSYMS['td_run_job'])
        m.setword(pod.DATA['PLAY_QUEUE'][0], m.new_deque([_rec_at(m, f'td://{t}', rid=-0x20000010 - i, meta='t\t200\t\t\t\t0')
                                                          for i, t in enumerate(files)]))
        m.play_pos, m.ps = 0, 2
        rows = m.alloc(TD_TRACK_SZ * 3)
        m.u.mem_write(rows, b''.join(t.encode().ljust(TD_TRACK_SZ, b'\0') for t in files))
        m.call(PSYMS['tda_queue_note'], a0=rows, a1=3, a2=m.alloc(12), count=BIG)
        m.call(PSYMS['tda_queue_keep'], count=BIG)
        m.timers.clear()
        m.call(PSYMS['td_start_player'], count=BIG)
        _drain(m)
        for tick in ('td_play_tick', 'td_cache_tick'):
            assert PSYMS[tick] in [cb for cb, _ in m.timers], tick
            m.call(PSYMS[tick], a0=0, count=BIG)
        if waiting: m.call(PSYMS[waiting], a0=m.cstr('88'), count=BIG)
        m.prefetching = True
        _drain(m)
        return m, log, asked
    def song(m):
        m.play_pos = 2
        m.nested(PSYMS['td_start_player'])
    def download(m): m.nested(PSYMS['tda_dl_add'], _track(m, '777'))
    for name, ask in (('song', song), ('download', download)):
        for at_start in (True, False):
            m, log, asked = run(ask, at_start)
            when = 'as the prefetch starts' if at_start else 'during its transfer'
            expect(asked and log[asked[0]:][:1] == [('info', '777')] and stored not in m.fs,
                   f'a {name} asked for {when} is answered next and the prefetch stops ({asked}, {log})')
    m, log, asked = run(lambda m: None)
    expect(stored in m.fs, f'with nothing else asked for the prefetch is stored ({log})')
    m, log, asked = run(lambda m: None, waiting='tda_fetch_album')
    expect(stored in m.fs and any('/albums/88/' in str(e[1]) for e in log),
           f'a page asked for while the prefetch waits goes first and does not cost the prefetch ({log})')
    for drop in ('tda_cache_clear', 'tda_cancel_play'):
        for how in ({'ask': lambda m: m.nested(PSYMS[drop])}, {'ask': lambda m: None, 'waiting': drop}):
            m, log, asked = run(**how)
            expect(not [p for p in m.fs if '/tidal/cache/' in p],
                   f'{drop} as the prefetch {"waits" if "waiting" in how else "starts"}: nothing is stored ({log})')


def request_cut_tests(ctx):
    """A song tapped during the request for a track's address goes next when that fails: the track is not asked for in
    another quality or, after a 401, with the new token first. The session is renewed all the same, and a download is
    done later, not given up."""
    for quality in (3, 2):
        for code in (503, 401):
            log = []
            m = LVTD(signed_in=True)
            m.call(PSYMS['tda_quality_set'], a0=quality, count=BIG)
            files = _dl_site({'602': _fake_flac(20000)}, [])
            def site(url, opts):
                if 'oauth2/token' in url:
                    log.append('token')
                    return {'code': 200, 'body': b'{"access_token":"NEW_TOK","token_type":"Bearer"}'}
                if 'playbackinfopostpaywall' in url:
                    log.append(url.split('/tracks/')[1].split('/')[0])
                    if log == ['602']:
                        m.nested(PSYMS['td_enqueue'], 15, -1, m.cstr(''), m.cstr('777'), 0, m.cstr(''))
                        return {'code': code, 'body': b'{}'}
                return files(url, opts)
            m.curl_site = site
            m.thread = None
            m.call(PSYMS['tda_dl_add'], a0=_track(m, '602'), count=BIG)
            _drain(m)
            want = ['602', *(['token'] if code == 401 else []), '777', '602']
            ctx.expect(log == want and _dl_st(m, '602') == 3,
                       f'quality {quality}, HTTP {code}: the tapped song is next, then the download is done ({log}, state {_dl_st(m, "602")})')


def download_resume_tests(ctx):
    """A page's request cuts a download off, is answered first, and the download goes on from the byte it had."""
    expect = ctx.expect
    data = _fake_flac(60000)
    part = DL_ROOT + '/downloads/602_q2.flac.part'
    def cut(m, log):
        def at_half(url, sent, total):
            if sent > 20000 and ('cut',) not in log:
                log.append(('cut',))
                m.nested(PSYMS['tda_fetch_album'], m.cstr('88'))
        return at_half
    def run(change=lambda r: r):
        log = []
        m = _dl_machine({'602': data}, log)
        half = cut(m, log)
        m.curl_site = _dl_site({'602': data}, log, lambda url, opts, r: change({**r, 'xfer': half}))
        m.call(PSYMS['tda_dl_add'], a0=_track(m, '602'), count=BIG)
        _drain(m)
        return m, log
    m, log = run()
    cdn = [e for e in log if e[0] == 'cdn']
    api = next(i for i, e in enumerate(log) if e[0] == 'api' and '/albums/88/' in e[1])
    expect(len(cdn) == 2 and cdn[1][1] > 20000 and log.index(('cut',)) < api < log.index(cdn[1]),
           f'the album is fetched before the download resumes with a Range ({log})')
    expect(m.fs.get(DL_ROOT + '/downloads/602_q2.flac') == data and part not in m.fs and _dl_st(m, '602') == 3,
           'the resumed file is whole and its .part is gone')
    expect(all(e[2] == 0 for e in cdn), f'no limit on the whole transfer, only on a stall ({cdn})')

    m, log = run(lambda r: {**r, 'code': 200, 'body': data, 'head': []})
    expect(m.fs.get(DL_ROOT + '/downloads/602_q2.flac') == data and _dl_st(m, '602') == 3,
           'a server that ignores the Range: the file is loaded again from its start')

    for code in (206, 204):
        m, log = run(lambda r: {**r, 'code': code, 'body': r['body'][:4096] if code == 206 else b''}
                     if r['code'] == 206 else r)
        expect(any(e[0] == 'cdn' and e[1] for e in log) and _dl_st(m, '602') == 1
               and DL_ROOT + '/downloads/602_q2.flac' not in m.fs, f'incomplete resume ({code}) never published, tried again later')

    # A cancelled download leaves no .part
    log = []
    m = _dl_machine({'602': data}, log)
    def cancel(url, sent, total):
        if sent > 20000: m.nested(PSYMS['tda_dl_cancel'], m.cstr('602'))
    m.curl_site = _dl_site({'602': data}, log, lambda url, opts, r: {**r, 'xfer': cancel})
    m.call(PSYMS['tda_dl_add'], a0=_track(m, '602'), count=BIG)
    _drain(m)
    expect(_dl_st(m, '602') == 0 and not [p for p in m.fs if '602_q2' in p], 'a cancelled download leaves nothing')

    for action in ('tda_dl_cancel', 'tda_dl_cancel_all', 'tda_dl_clear'):
        m = _dl_machine({'602': data}, [])
        def disconnect(url, sent, total):
            if sent > 20000: m.wifi = 0
        m.curl_site = _dl_site({'602': data}, [], lambda url, opts, r: {**r, 'xfer': disconnect})
        m.call(PSYMS['tda_dl_add'], a0=_track(m, '602'), count=BIG)
        _drain(m)
        expect(part in m.fs and _dl_st(m, '602') == 1, 'disconnect keeps the partial file for resume')
        m.call(PSYMS[action], a0=m.cstr('602'), count=BIG)
        expect(part not in m.fs and _dl_st(m, '602') == 0, f'{action} discards the waiting transfer')


def download_dash_resume_tests(ctx):
    """A Hi-Res download goes on at the segment it was cut off in."""
    mpd = ('<MPD><Period><AdaptationSet mimeType="audio/mp4" codecs="flac"><Representation id="0" codecs="flac" audioSamplingRate="192000">'
           '<SegmentTemplate initialization="https://cdn.tidal.com/hr/init.mp4" media="https://cdn.tidal.com/hr/seg_$Number$.m4s" startNumber="1">'
           '<SegmentTimeline><S d="384000" r="2"/></SegmentTimeline></SegmentTemplate></Representation></AdaptationSet></Period></MPD>').encode()
    info = json.dumps({'audioQuality': 'HI_RES_LOSSLESS', 'bitDepth': 24, 'sampleRate': 192000, 'manifestMimeType': 'application/dash+xml',
                       'manifest': base64.b64encode(mpd).decode()}).encode()
    segs = {k: b'\xff\xf8' + bytes([64 + k]) * 3000 for k in (1, 2, 3)}
    m = LVTD(signed_in=True)
    m.call(PSYMS['tda_quality_set'], a0=3, count=BIG)
    log = []
    def site(url, opts):
        name = url.rsplit('/', 1)[1]
        if 'playbackinfopostpaywall' in url: return {'code': 200, 'body': info}
        if '/hr/' not in url: return {'code': 200, 'body': EMPTY_BODY}
        log.append(name)
        if name == 'init.mp4': return {'code': 200, 'body': _make_hires_init_mp4(192000, 24)}
        def cut(url, sent, total):
            if name == 'seg_2.m4s' and log.count(name) == 1 and sent: m.nested(PSYMS['tda_fetch_album'], m.cstr('89'))
        return {'code': 200, 'body': _mp4_box(b'mdat', segs[int(name[4])]), 'xfer': cut}
    m.curl_site = site
    m.thread = None
    m.call(PSYMS['tda_dl_add'], a0=_track(m, 'hr7'), count=BIG)
    _drain(m)
    got = m.fs.get(DL_ROOT + '/downloads/hr7_q3.flac', b'')
    ctx.expect(log == ['init.mp4', 'seg_1.m4s', 'seg_2.m4s', 'seg_2.m4s', 'seg_3.m4s'] and got.startswith(b'fLaC')
               and got.endswith(segs[1] + segs[2] + segs[3]) and got.count(b'fLaC') == 1,
               f'only the segment that was cut off is loaded again ({log}, {len(got)} bytes)')


def download_notice_tests(ctx):
    """The player stays awake while a download runs, and a download that fails is told."""
    expect = ctx.expect
    log, seen = [], []
    m = _dl_machine({'603': _fake_flac(20000)}, log)
    def during(url, sent, total):
        if sent and not seen:
            m.calls.clear()
            seen.append((m.nested(PSYMS['td_awake_tick'], 0), any(c[0] == 'reset_poweroptions_timer' for c in m.calls)))
    m.curl_site = _dl_site({'603': _fake_flac(20000)}, log, lambda url, opts, r: {**r, 'xfer': during})
    m.timers.clear()
    m.call(PSYMS['tda_dl_add'], a0=_track(m, '603'), count=BIG)
    expect(PSYMS['td_awake_tick'] in [cb for cb, _ in m.timers], 'a queued download arms the keep-awake timer')
    _drain(m)
    expect(seen and seen[0][1], f'a running download holds standby off ({seen})')

    toasts = []
    m = _dl_machine({}, log)
    m.curl_site = lambda url, opts: {'code': 200, 'body': _bts('604')} if 'playbackinfo' in url else {'code': 500, 'body': b''}
    _hooked(m, 'pod_toast_probe', lambda a, b: toasts.append(m.read_cstr(a)))
    m.handlers[PSYMS['pod_toast']] = 'pod_toast_probe'
    inner = m._hook
    def swallow(u, address, size, ud):
        if address == PSYMS['pod_toast']:
            toasts.append(m.read_cstr(u.reg_read(UC_MIPS_REG_A0)))
            u.reg_write(UC_MIPS_REG_PC, u.reg_read(UC_MIPS_REG_RA))
            return
        return inner(u, address, size, ud)
    m._hook = swallow
    m.call(PSYMS['tda_dl_add'], a0=_track(m, '604'), count=BIG)
    _drain(m)
    # Respect AWTK timer lifecycle: stop ticking if td_awake_tick returns RET_OK (0) instead of RET_REPEAT (8).
    alive = True
    for _ in range(40):
        if not alive: break
        m.us += 1_000_000; m.clock += 1000
        alive = m.call(PSYMS['td_awake_tick'], a0=0, count=BIG) == 8
        _drain(m)
    expect(_dl_st(m, '604') == 0 and toasts == ['Download interrupted'], f'a failed download is told once ({toasts})')


def _dash_site(tid, log, change=lambda name, r: r):
    """A Hi-Res track in three segments."""
    mpd = ('<MPD><Period><AdaptationSet mimeType="audio/mp4" codecs="flac"><Representation id="0" codecs="flac" audioSamplingRate="192000">'
           '<SegmentTemplate initialization="https://cdn.tidal.com/hr/init.mp4" media="https://cdn.tidal.com/hr/seg_$Number$.m4s" startNumber="1">'
           '<SegmentTimeline><S d="384000" r="2"/></SegmentTimeline></SegmentTemplate></Representation></AdaptationSet></Period></MPD>').encode()
    info = json.dumps({'audioQuality': 'HI_RES_LOSSLESS', 'bitDepth': 24, 'sampleRate': 192000, 'manifestMimeType': 'application/dash+xml',
                       'manifest': base64.b64encode(mpd).decode()}).encode()
    def site(url, opts):
        name = 'info' if 'playbackinfopostpaywall' in url else url.rsplit('/', 1)[1] if '/hr/' in url else ''
        if not name: return {'code': 200, 'body': EMPTY_BODY}
        log.append(name)
        body = info if name == 'info' else _make_hires_init_mp4(192000, 24) if name == 'init.mp4' else _mp4_box(b'mdat', b'\xff\xf8' + name.encode() * 400)
        return change(name, {'code': 200, 'body': body})
    return site


def download_retry_tests(ctx):
    """An error that may pass does not cost a download: it is tried again from where it was. The covers of the page it was
    started from cut it off without a new playbackinfo request each time."""
    expect = ctx.expect
    def wait(m, ms):
        m.us += ms * 1000; m.clock += ms
        m.call(PSYMS['td_awake_tick'], a0=0, count=BIG)
        _drain(m)
    def machine(site):
        m = LVTD(signed_in=True)
        m.call(PSYMS['tda_quality_set'], a0=3, count=BIG)
        m.curl_site = site; m.thread = None; m.timers.clear()
        return m
    log = []
    m = machine(_dash_site('hr8', log, lambda name, r: {'code': 503, 'body': b''} if name == 'seg_2.m4s' and log.count(name) < 3 else r))
    m.call(PSYMS['tda_dl_add'], a0=_track(m, 'hr8'), count=BIG)
    _drain(m)
    first = (_dl_st(m, 'hr8'), list(log))
    wait(m, 500)
    early = list(log)
    wait(m, 2000); wait(m, 4500)
    expect(first[0] == 1 and early == first[1], f'a segment that fails leaves the track waiting, not at once again ({first})')
    expect(_dl_st(m, 'hr8') == 3 and log.count('seg_1.m4s') == 1 and log.count('seg_2.m4s') == 3,
           f'then it goes on from that segment ({_dl_st(m, "hr8")}, {log})')

    log, n = [], [0]
    def covers(name, r):
        def xfer(url, sent, total):
            if name.startswith('seg_2') and sent and n[0] < 6:
                n[0] += 1
                m.nested(PSYMS['tda_cover_get'], m.cstr(COVER_ID % (20 + n[0])), m.alloc(128), 128)
        if name == 'info' and log.count('info') > 2: return {'code': 429, 'body': b'{}'}
        return {**r, 'xfer': xfer}
    m = machine(_dash_site('hr9', log, covers))
    m.call(PSYMS['tda_dl_add'], a0=_track(m, 'hr9'), count=BIG)
    _drain(m)
    expect(n[0] == 6 and _dl_st(m, 'hr9') == 3 and log.count('info') == 1,
           f'six covers cut it off, and one playbackinfo request is made ({n}, {_dl_st(m, "hr9")}, {log})')

    asked = []
    m = machine(lambda url, opts: asked.append(url) or {'code': 404, 'body': b'{}'})
    m.call(PSYMS['tda_dl_add'], a0=_track(m, 'hr10'), count=BIG)
    _drain(m)
    expect(_dl_st(m, 'hr10') == 0, 'a track TIDAL refuses is not tried again')

    # TIDAL audio CDNs (e.g. http://lgf.audio.tidal.com/...) can be plain HTTP while API calls stay HTTPS-only.
    protos = []
    def enforce_proto(url, opts, resp):
        p = opts.get(181, 3)
        protos.append((url.split('://', 1)[0], 'playbackinfo' in url, p, opts.get(182)))
        if url.startswith('http://') and p == 2: return {'rc': 1, 'code': 0}
        return resp
    flac = _fake_flac(12288)
    bts_http = json.dumps({'audioQuality': 'HI_RES_LOSSLESS', 'bitDepth': 24, 'sampleRate': 44100,
                           'manifestMimeType': 'application/vnd.tidal.bts',
                           'manifest': base64.b64encode(json.dumps({'mimeType': 'audio/flac', 'codecs': 'flac',
                               'urls': ['http://lgf.audio.tidal.com/mediatracks/http1/0.flac']}).encode()).decode()}).encode()
    m = machine(lambda url, opts: enforce_proto(url, opts, {'code': 200, 'body': bts_http} if 'playbackinfo' in url
                                                else {'code': 200, 'body': flac} if '/http1/' in url
                                                else {'code': 200, 'body': EMPTY_BODY}))
    m.call(PSYMS['tda_dl_add'], a0=_track(m, 'http1'), count=BIG)
    _drain(m)
    expect(_dl_st(m, 'http1') == 3 and m.fs.get(DL_ROOT + '/downloads/http1_q3.flac') == flac,
           f'plain HTTP BTS audio URL downloads cleanly ({_dl_st(m, "http1")}, {protos})')
    expect(any(api and p == 2 for _, api, p, _ in protos) and any(not api and s == 'http' and p == 3 for s, api, p, _ in protos),
           f'API stays HTTPS-only while audio CDN permits HTTP ({protos})')

    mpd_http = ('<MPD><Period><AdaptationSet mimeType="audio/mp4" codecs="flac"><Representation id="0" codecs="flac" audioSamplingRate="96000">'
                '<SegmentTemplate initialization="http://lgf.audio.tidal.com/hr/init.mp4" media="http://lgf.audio.tidal.com/hr/seg_$Number$.m4s" startNumber="1">'
                '<SegmentTimeline><S d="384000" r="1"/></SegmentTimeline></SegmentTemplate></Representation></AdaptationSet></Period></MPD>').encode()
    info_http = json.dumps({'audioQuality': 'HI_RES_LOSSLESS', 'bitDepth': 24, 'sampleRate': 96000,
                            'manifestMimeType': 'application/dash+xml', 'manifest': base64.b64encode(mpd_http).decode()}).encode()
    m = machine(lambda url, opts: enforce_proto(url, opts, {'code': 200, 'body': info_http} if 'playbackinfo' in url
                                                else {'code': 200, 'body': _make_hires_init_mp4(96000, 24)} if url.endswith('init.mp4')
                                                else {'code': 200, 'body': _mp4_box(b'mdat', b'\xff\xf8' + b'x' * 4000)} if '/hr/' in url
                                                else {'code': 200, 'body': EMPTY_BODY}))
    m.call(PSYMS['tda_dl_add'], a0=_track(m, 'http2'), count=BIG)
    _drain(m)
    expect(_dl_st(m, 'http2') == 3 and m.fs.get(DL_ROOT + '/downloads/http2_q3.flac', b'').startswith(b'fLaC'),
           f'plain HTTP DASH segments download cleanly ({_dl_st(m, "http2")})')


def card_swap_tests(ctx):
    """Another card's dl.idx is read, never replaced by the list of the card that was in before."""
    def card(tid):
        m = LVTD(signed_in=True)
        m.wifi = 0
        m.call(PSYMS['tda_quality_set'], a0=2, count=BIG)
        m.fs[f'{DL_ROOT}/cache/{tid}_q2.flac'] = _fake_flac()
        m.call(PSYMS['tda_dl_add'], a0=_track(m, tid), count=BIG)
        return {k: v for k, v in m.fs.items() if '/tidal/dl' in k or '/tidal/downloads/' in k}
    first, second = card('611'), card('612')
    m = LVTD(signed_in=True)
    m.stat_fs = (DL_ROOT + '/dl.idx',)
    m.wifi = 0
    m.fs.update(first)
    m.call(PSYMS['tda_quality_set'], a0=2, count=BIG)
    was = _dl_st(m, '611')
    for k in first: del m.fs[k]
    m.fs.update(second)
    path = m.alloc(160)
    m.call(PSYMS['tda_dl_path'], a0=m.cstr('611'), a1=path, a2=160, count=BIG)
    ctx.expect(was == 3 and m.fs[DL_ROOT + '/dl.idx'] == second[DL_ROOT + '/dl.idx'] and _dl_st(m, '611') == 0 and _dl_st(m, '612') == 3,
               'a play after a card swap leaves the new card its own downloads')


def download_scan_tests(ctx):
    """The first read of dl.idx lists the folder once: no file is opened, a missing one leaves the list, a cut-off one is removed."""
    src = LVTD(signed_in=True)
    src.wifi = 0
    src.call(PSYMS['tda_quality_set'], a0=2, count=BIG)
    for tid in ('621', '622'):
        src.fs[f'{DL_ROOT}/cache/{tid}_q2.flac'] = _fake_flac()
        src.call(PSYMS['tda_dl_add'], a0=_track(src, tid), count=BIG)
    down = DL_ROOT + '/downloads'
    m = LVTD(signed_in=True)
    m.fs.update({k: v for k, v in src.fs.items() if k.endswith('dl.idx') or k.endswith('621_q2.flac')})
    m.fs[down + '/9_q2.flac.part'] = b'x'
    m.listing[down] = [('.', 4), ('..', 4), ('621_q2.flac', 8), ('9_q2.flac.part', 8)]
    m.calls.clear()
    n = _dl_count(m)
    ctx.expect(n == 1 and _dl_st(m, '621') == 3 and not [c for c in m.calls if c[0] == 'open' and c[1].endswith('.flac')]
               and down + '/9_q2.flac.part' not in m.fs,
               f'the folder is listed once and no file is opened ({n})')


def _playing(tid, site=None):
    m = R.machine()
    m.wifi = 4
    m.fs['/mnt/data/tidal.conf'] = _signed_conf_bytes()
    m.curl_site = site
    rid = m.call(PSYMS['tda_queue_add'], a0=_track(m, tid))
    _set_playing(m, _rec_at(m, 'td://' + tid, rid=rid, meta='t\t200\t\t\t\t0', title='S'))
    m.thread = None
    m.timers.clear()
    return m


def list_age_tests(ctx):
    """An old answer is asked for again when its page opens, and the user's Refresh makes every list old."""
    expect = ctx.expect
    asked = []
    m = LVTD(signed_in=True)
    m.curl_site = lambda url, opts: asked.append(url) or {'code': 200, 'body': EMPTY_BODY}
    PLAYLIST, ALBUM = 2, 1   # TD_K_PLAYLIST, TD_K_ALBUM
    key = m.cstr('pl1')
    may = lambda kind: m.call(PSYMS['tda_may_fetch'], a0=kind, a1=key, count=BIG)
    state = lambda kind: m.call(PSYMS['tda_state'], a0=kind, a1=key, a2=0, count=BIG)
    reopen = lambda kind: m.call(PSYMS['tda_reopen'], a0=kind, a1=key, count=BIG)
    m.thread = None
    m.call(PSYMS['tda_fetch_playlist'], a0=key, count=BIG); m.call(PSYMS['tda_fetch_album'], a0=key, count=BIG)
    _drain(m)
    reopen(PLAYLIST)
    expect(state(PLAYLIST) == 2 and not may(PLAYLIST), 'a fresh playlist is not asked for again')
    m.wall += 301
    m.wifi = 0
    reopen(PLAYLIST)
    expect(state(PLAYLIST) == 2, 'offline an old playlist stands')
    m.wifi = 4
    was = may(PLAYLIST)
    reopen(PLAYLIST); reopen(ALBUM)
    expect(was and state(PLAYLIST) == 0 and state(ALBUM) == 2, 'after five minutes the playlist is, an album is not')
    m.call(PSYMS['tda_fetch_playlist'], a0=key, count=BIG); _drain(m)
    was = state(PLAYLIST)
    m.call(PSYMS['tda_refresh_lists'], count=BIG)
    expect(was == 2 and state(PLAYLIST) == 0 and state(ALBUM) == 2, 'Refresh makes the lists that can change old')


def download_queue_file_tests(ctx):
    """The waiting downloads are on the card (dlq.idx): they go on after a restart, on their own card only."""
    expect = ctx.expect
    idx = DL_ROOT + '/dlq.idx'
    files = {t: _fake_flac(20000) for t in ('651', '652', '653')}
    def queued(*tids):
        m = _dl_machine(files, [])
        def off(url, sent, total): m.wifi = 0
        m.curl_site = _dl_site(files, [], lambda url, opts, r: {**r, 'xfer': off})
        for t in tids: m.call(PSYMS['tda_dl_add'], a0=_track(m, t), count=BIG)
        _drain(m)
        return m
    def restart(fs, wifi=4, fail=()):
        m = LVTD(signed_in=True)
        m.fail.update(fail)
        m.wifi, m.curl_site = wifi, _dl_site(files, [])
        m.fs.update({k: v for k, v in fs.items() if '/tidal/dl' in k or '/tidal/downloads/' in k})
        m.call(PSYMS['tda_quality_set'], a0=2, count=BIG)
        m.thread = None
        return m
    old = queued('651', '652', '653')
    expect(idx in old.fs and [_dl_st(old, t) for t in files] == [1, 1, 1], 'the waiting tracks are written to the card')
    m = restart(old.fs)
    _dl_count(m)
    m.call(PSYMS['tda_gen'], count=BIG)
    _drain(m)
    expect([_dl_st(m, t) for t in files] == [3, 3, 3] and idx not in m.fs, f'after a restart they are downloaded, and the file goes ({[_dl_st(m, t) for t in files]}, {idx in m.fs})')
    old.call(PSYMS['tda_dl_cancel'], a0=old.cstr('652'), count=BIG)
    m = restart(old.fs, wifi=0)
    _dl_count(m)
    expect([_dl_st(m, t) for t in files] == [1, 0, 1], f'a cancelled one is not in the file ({[_dl_st(m, t) for t in files]})')
    m.stat_fs = (DL_ROOT + '/dl.idx',)
    for k in [k for k in m.fs if '/tidal/dl' in k or '/tidal/downloads/' in k]: del m.fs[k]
    m.fs.update(_saved_download())
    m.call(PSYMS['tda_dl_path'], a0=m.cstr('651'), a1=m.alloc(160), a2=160, count=BIG)
    expect([_dl_st(m, t) for t in files] == [0, 0, 0] and idx not in m.fs, 'another card does not get the queue of the first')
    for bad in (old.fs[idx][:-9], b'XXXX' + old.fs[idx][4:]):
        m = restart({**old.fs, idx: bad}, wifi=0)
        _dl_count(m)
        expect(not any(_dl_st(m, t) for t in files), 'a damaged file is an empty queue')
    for way in ('open', 'read'):
        m = restart(old.fs, fail=[(way, idx)])
        _dl_count(m)
        rc = m.call(PSYMS['tda_dl_add'], a0=_track(m, '654'), count=BIG)
        m.thread = None
        expect(rc != 0 and m.fs[idx] == old.fs[idx], f'a queue the card cannot {way} now takes no new track and stays as it is ({rc})')
        m.fail.clear()
        m.wifi = 0
        _dl_count(m)
        expect([_dl_st(m, t) for t in files] == [1, 0, 1], f'and is read when the card can ({[_dl_st(m, t) for t in files]})')
    # The card gives only a part of what a read asks for, of the head or of the tracks: the rest is asked for, or the file waits
    for nth, then in ((1, 'more'), (2, 'more'), (1, 'error'), (2, 'error')):
        m, reads = LVTD(signed_in=True), []
        def part(fd, _):
            if m.fds.get(fd, [''])[0] != idx: return
            reads.append(fd)
            if len(reads) == nth: m.u.reg_write(UC_MIPS_REG_A2, min(m.u.reg_read(UC_MIPS_REG_A2), 256 if nth == 2 else 3))
            elif len(reads) == nth + 1 and then == 'error': m.fail.add(('read', idx))
        _hooked(m, 'read', part)
        m.wifi, m.curl_site, m.thread = 0, _dl_site(files, []), None
        m.fs.update({k: v for k, v in old.fs.items() if '/tidal/dl' in k or '/tidal/downloads/' in k})
        m.call(PSYMS['tda_quality_set'], a0=2, count=BIG)
        _dl_count(m)
        short = len(reads) > nth
        m.fail.clear()
        m.wifi = 4
        m.call(PSYMS['tda_dl_add'], a0=_track(m, '652'), count=BIG); m.call(PSYMS['tda_gen'], count=BIG); _drain(m)
        expect(short and [_dl_st(m, t) for t in files] == [3, 3, 3], f'a short read {nth}, then {then}: no waiting track is lost ({len(reads)}, {[_dl_st(m, t) for t in files]})')


def session_recovery_tests(ctx):
    """An expired token that cannot be renewed for a moment is no lost session; after the user's own refresh the lists a
    refused one left behind are asked for again."""
    expect = ctx.expect
    ALBUM = 1
    def tried(answer):
        m = LVTD(signed_in=True)
        m.thread, now = None, [answer]
        def site(url, opts):
            if 'oauth2/token' in url:
                return {'code': now[0], 'body': b'{}'} if now[0] != 200 else {'code': 200, 'body': b'{"access_token":"TOK2","token_type":"Bearer"}'}
            if now[0] != 200: return {'code': 401, 'body': b'{}'}
            return {'code': 200, 'body': EMPTY_BODY}
        m.curl_site = site
        m.call(PSYMS['tda_fetch_album'], a0=m.cstr('alb-s'), count=BIG); _drain(m)
        code = m.alloc(4)
        st = m.call(PSYMS['tda_state'], a0=ALBUM, a1=m.cstr('alb-s'), a2=code, count=BIG)
        return m, now, st, struct.unpack('<i', m.u.mem_read(code, 4))[0]
    may = lambda m: m.call(PSYMS['tda_may_fetch'], a0=ALBUM, a1=m.cstr('alb-s'), count=BIG)
    m, now, st, code = tried(503)
    expect(st == 3 and code != -3, f'a renewal the server could not answer is not an expired session ({st}, {code})')
    m.us += 31_000_000
    expect(may(m) == 1, 'the list is asked for again by itself')
    m, now, st, code = tried(400)
    m.us += 31_000_000
    expect(st == 3 and code == -3 and may(m) == 0, f'a refused renewal is one, and waits for the user ({st}, {code})')
    now[0] = 200
    m.call(PSYMS['tda_refresh_session'], count=BIG); _drain(m)
    expect(may(m) == 1, 'after Refresh Session the list is asked for again')


def quality_race_tests(ctx):
    """Streaming Quality changed while an address is on its way: the address is kept as what it was asked for."""
    m = _playing('671', lambda url, opts: {'code': 200, 'body': _pb_body()})
    m.call(PSYMS['tda_quality_set'], a0=1, count=BIG)
    m.call(PSYMS['td_start_player'], count=BIG)
    _drain(m)
    m.call(PSYMS['tda_quality_set'], a0=2, count=BIG)
    m.call(PSYMS['td_play_tick'], a0=0, count=BIG)
    buf = m.alloc(TD_URL)
    kept = [m.call(PSYMS['td_ucache_find'], a0=m.cstr('671'), a1=q, a2=buf, a3=TD_URL, count=BIG) for q in (1, 2)]
    ctx.expect(kept == [1, 0], f'the High address is not played as Lossless ({kept})')


def album_removal_tests(ctx):
    """A downloaded album's page follows Remove Download of its tracks, and closes with the last one."""
    expect = ctx.expect
    m = LVTD(signed_in=True)
    m.thread, m.wifi = None, 0
    m.call(PSYMS['tda_quality_set'], a0=2, count=BIG)
    for i, tid in enumerate(('681', '682')):
        p = _track(m, tid, title=f'Song {i}')
        m.u.mem_write(p + TD_ID + 2 * TD_TEXT + TD_ID, b'Two Songs')
        m.u.mem_write(p + TD_ID + 3 * TD_TEXT + TD_ID, b'alb-2s')
        m.fs[f'{DL_ROOT}/cache/{tid}_q2.flac'] = _fake_flac(8192)
        m.call(PSYMS['tda_dl_add'], a0=p, count=BIG)
    rec = m.deques[m.call(PSYMS['tds_dl_albums'], count=BIG)][0]
    m.call(PSYMS['album_open_src'], a0=PSYMS['lib_td'], a1=0, a2=rec, count=BIG); m.settle(); m.tick(20)
    left = lambda: m.call(PSYMS['lvh_unready'], count=BIG)
    seen = []
    list_fn = PSYMS['tda_dl_album_tracks']
    m.u.hook_add(UC_HOOK_CODE, lambda u, a, n, d: seen.append(1), begin=list_fn, end=list_fn)
    def remove(tid):
        seen.clear()
        m.call(PSYMS['tda_dl_remove'], a0=m.cstr(tid), count=BIG)
        m.us += 600_000; m.tick(20); m.settle()
        return bool(seen)
    expect(remove('681') and left() == 0, 'one track removed: the list is read again, the page stays')
    remove('682')
    expect(left() == 1, 'the last one removed: the page closes')
    m.destroy()
    # "..." > Remove Download of the whole album
    m = LVTD(signed_in=True)
    m.thread, m.wifi = None, 0
    m.call(PSYMS['tda_quality_set'], a0=2, count=BIG)
    p = _track(m, '683', title='Song')
    m.u.mem_write(p + TD_ID + 2 * TD_TEXT + TD_ID, b'One Song')
    m.u.mem_write(p + TD_ID + 3 * TD_TEXT + TD_ID, b'alb-1s')
    path = f'{DL_ROOT}/cache/683_q2.flac'
    m.fs[path] = _fake_flac(8192)
    m.call(PSYMS['tda_dl_add'], a0=p, count=BIG)
    albums = lambda: m.deques.get(m.call(PSYMS['tds_dl_albums'], count=BIG), [])
    m.call(PSYMS['album_open_src'], a0=PSYMS['lib_td'], a1=0, a2=albums()[0], count=BIG); m.settle(); m.tick(20)
    m.u.mem_map(L.WIN, 0x1000)
    for yes in (False, True):
        m.confirm_yes = yes
        m.tap_at(237, 25); m.settle()
        words = L.menu(m)
        calls = L.pick(m, 'Remove Download') if 'Remove Download' in words else []
        asked = [c[1] for c in calls if c[0] == 'confirm']
        m.settle()
        expect(asked == ["Remove this album's downloads?"] and len(albums()) == (0 if yes else 1) and left() == int(yes),
               f'the album asks, {"Remove" if yes else "Cancel"} ({words}, {asked}, {len(albums())}, {left()})')
    m.destroy()


def download_info_tests(ctx):
    """Get Info of a downloaded track tells what the file is, whatever Streaming Quality says."""
    m = LVTD(signed_in=True)
    m.thread, m.wifi = None, 0
    buf = m.alloc(sibling('songinfo').META_SIZE)
    def probe(tid, name, body, dlq, q):
        m.call(PSYMS['tda_quality_set'], a0=q, count=BIG)
        m.call(PSYMS['tda_dl_quality_set'], a0=dlq, count=BIG)
        m.fs[f'{DL_ROOT}/cache/{name}'] = body
        m.call(PSYMS['tda_dl_add'], a0=_track(m, tid), count=BIG)
        m.call(PSYMS['songinfo_probe'], a0=_rec_at(m, f'td://{tid}', meta='t\t240\t\t1\t2\t0'), a1=buf, count=BIG)
        return tuple(m.read_cstr(buf + off) for off in (1700, 1716, 1748, 1764))
    m4a = b'\x00\x00\x00\x18ftypM4A ' + b'\0' * 8192
    got = [probe('691', '691_q1.m4a', m4a, 1, 2), probe('692', '692_q2.flac', _fake_flac(8192), 2, 1), probe('693', '693_q2.m4a', m4a, 2, 2)]
    ctx.expect(got == [('AAC', '', '', '320 kbps'), ('FLAC', '44.1 kHz', '16-bit', ''), ('AAC', '', '', '')],
               f'a High download under Lossless is AAC, a Lossless one under High is FLAC ({got})')


def get_info_tests(ctx):
    """Now Playing's "..." opens Get Info for a TIDAL track (its credits), and keeps Delete dimmed."""
    m = _playing('661')
    rec = m.deques[m.word(pod.DATA['PLAY_QUEUE'][0])][0]
    got, orig, sheet = {}, m._hook, PSYMS['lvm_sheet_pages']
    def hook(u, address, size, ud):
        if address != sheet: return orig(u, address, size, ud)
        page, n = u.reg_read(UC_MIPS_REG_A2), u.reg_read(UC_MIPS_REG_A3)
        got.update({m.read_cstr(m.word(page + 20 * i)): m.u.mem_read(page + 20 * i + 16, 1)[0] for i in range(n)})
        u.reg_write(UC_MIPS_REG_PC, u.reg_read(UC_MIPS_REG_RA))
    m._hook, m.handlers[sheet] = hook, 'sheet_trap'
    m.call(PSYMS['lvp_more_open'], a0=rec, a1=0, count=BIG)
    ctx.expect(got.get('Get Info') == 0 and got.get('Delete') == 2, f'Get Info is live, Delete is not ({got})')


def output_change_tests(ctx):
    """An output change goes on where the track was: mclStop clears the play time before the start half reads it."""
    expect = ctx.expect
    for status in (2, 3):
        m = _playing('631', lambda url, opts: {'code': 200, 'body': _pb_body()})
        _hooked(m, 'mclStop', lambda a, b: setattr(m, 'pt', (0, 0, 0)))
        m.pt, m.ps, m.run = (73, 200, 1), status, 1
        m.call(PSYMS['td_save_stop'], count=BIG)
        m.call(PSYMS['td_save_start'], a0=0, count=BIG)
        _drain(m)
        m.call(PSYMS['td_play_tick'], a0=0, count=BIG)
        starts = [c for c in m.calls if c[0] == 'mcl_tidalStartPlayer']
        expect(len(starts) == 1 and starts[0][2] == 73, f'the stream goes on at 73 s ({starts})')
        expect(m.ps == status, f'output change preserves playback state {status} (got {m.ps})')

    m = _playing('631', lambda url, opts: {'code': 200, 'body': _pb_body()})
    m.pt, m.ps, m.run = (0, 0, 0), 1, 0
    m.call(PSYMS['td_save_stop'], count=BIG)
    m.call(PSYMS['td_save_start'], a0=0, count=BIG)
    expect(m.thread is None and not [c for c in m.calls if c[0] == 'mcl_tidalStartPlayer'],
           'a stopped player stays stopped over an output change')


def skip_failed_tests(ctx):
    """A track TIDAL refuses is skipped; a network failure and Repeat One hold the queue where it is."""
    expect = ctx.expect
    def fail(code, mode=0, size=3, hires=False):
        def site(url, opts):
            if hires and 'audioquality=HI_RES' in url:
                return {'code': 200, 'body': b'{"manifestMimeType":"application/dash+xml","manifest":"PE1QRC8+"}'}
            return {'code': code, 'body': b'{}'}
        m = _playing('641', site)
        if hires: m.call(PSYMS['tda_quality_set'], a0=3, count=BIG)
        rec = m.deques[m.word(pod.DATA['PLAY_QUEUE'][0])][0]
        m.setword(pod.DATA['PLAY_QUEUE'][0], m.new_deque([rec] * size))
        m.mode = mode
        m.call(PSYMS['td_start_player'], count=BIG)
        _drain(m)
        m.call(PSYMS['td_play_tick'], a0=0, count=BIG)
        return m
    def nexts(m):
        if PSYMS['td_skip_tick'] in [cb for cb, _ in m.timers]: m.call(PSYMS['td_skip_tick'], a0=0, count=BIG)
        return [c for c in m.calls if c[0] == 'mclNextSong']
    m = fail(404)
    held = m.call(PSYMS['td_auto_hold'], count=BIG)
    expect(held == 1 and nexts(m) == [('mclNextSong', 1)], 'an unavailable track goes on to the next one, by our step only')
    expect(nexts(fail(403)) == [('mclNextSong', 1)], 'so does a refused one')
    expect(nexts(fail(403, hires=True)) == [('mclNextSong', 1)], 'a 403 on the Lossless fallback skips the track')
    expect(nexts(fail(500, hires=True)) == [], 'a server failure on the fallback holds the queue')
    expect(nexts(fail(500)) == [], 'a server failure holds the queue')
    expect(nexts(fail(404, mode=O['MODE_REPEAT_ONE'])) == [], 'Repeat One does not ask for the same track for ever')
    m = fail(404, size=2)
    tried = 0
    for _ in range(6):
        tried += len(nexts(m))
        m.timers.clear()
        m.call(PSYMS['td_start_player'], count=BIG)
        _drain(m)
        m.call(PSYMS['td_play_tick'], a0=0, count=BIG)
        if not m.timers or PSYMS['td_skip_tick'] not in [cb for cb, _ in m.timers]: break
    expect(tried == 2, f'a queue with nothing to play is tried once through, then held ({tried})')


def download_recovery_tests(ctx):
    expect = ctx.expect
    saved_dl = _saved_download()
    dl_file = '/mnt/mmc/.m1plus/tidal/downloads/hr99_q3.flac'
    # Transient EIO on dl.idx refuses add/clear before touching cache, then retries cleanly once card recovers
    m = LVTD(signed_in=True)
    m.fs.update(saved_dl)
    m.fail.add(('open', '/mnt/mmc/.m1plus/tidal/dl.idx'))
    m.call(PSYMS['tda_quality_set'], a0=2, count=BIG)
    m.fs['/mnt/mmc/.m1plus/tidal/cache/hr100_q2.flac'] = _fake_flac(12288)
    tr100 = _track(m, 'hr100')
    rc_eio_add = m.call(PSYMS['tda_dl_add'], a0=tr100, count=BIG)
    expect(_dl_count(m) == 0 and m.call(PSYMS['tda_dl_clear'], count=BIG) == (0xffffffff & -1)
           and rc_eio_add != 0 and '/mnt/mmc/.m1plus/tidal/cache/hr100_q2.flac' in m.fs,
           f'unreadable dl.idx (EIO) refuses clear and refuses add before moving cache file (rc={rc_eio_add:#x})')
    m.fail.discard(('open', '/mnt/mmc/.m1plus/tidal/dl.idx'))
    expect(m.call(PSYMS['tda_dl_add'], a0=tr100, count=BIG) == 0, 'new download succeeds after dl.idx recovers')
    reboot = LVTD(signed_in=True)
    reboot.fs.update({k: v for k, v in m.fs.items() if '/tidal/dl' in k or '/tidal/downloads/' in k})
    expect(_dl_count(reboot) == 2
           and reboot.call(PSYMS['tda_dl_state'], a0=reboot.cstr('hr99'), a1=0, count=BIG) == 3
           and reboot.call(PSYMS['tda_dl_state'], a0=reboot.cstr('hr100'), a1=0, count=BIG) == 3,
           f'cold reload keeps both original hr99 and new hr100 after transient dl.idx read error (cnt={_dl_count(reboot)})')

    # Transient EIO opening an audio file during startup or playback does NOT prune dl.idx or delete the file
    audio = LVTD(signed_in=True)
    audio.fs.update(saved_dl)
    audio.fail.add(('open', dl_file))
    expect(_dl_count(audio) == 1 and len(audio.fs['/mnt/mmc/.m1plus/tidal/dl.idx']) == len(saved_dl['/mnt/mmc/.m1plus/tidal/dl.idx']),
           'startup audio open EIO does not prune dl.idx')
    path = audio.alloc(160)
    expect(audio.call(PSYMS['tda_dl_path'], a0=audio.cstr('hr99'), a1=path, a2=160, count=BIG) == 0
           and dl_file in audio.fs and _dl_count(audio) == 1,
           'playback audio open EIO does not unlink valid FLAC or remove it from dl.idx')
    audio.fail.discard(('open', dl_file))
    expect(audio.call(PSYMS['tda_dl_path'], a0=audio.cstr('hr99'), a1=path, a2=160, count=BIG) == 1,
           'once EIO clears, tda_dl_path returns the preserved FLAC file cleanly')

    # dl.idx rename/save failure rolls back in-memory manifest and restores cache file
    writer = LVTD(signed_in=True)
    writer.fs.update(saved_dl)
    writer.call(PSYMS['tda_quality_set'], a0=2, count=BIG)
    writer.fs['/mnt/mmc/.m1plus/tidal/cache/hr101_q2.flac'] = _fake_flac(12288)
    writer.fail.add(('rename', '/mnt/mmc/.m1plus/tidal/dl.idx'))
    tr101 = _track(writer, 'hr101')
    rc_save_fail = writer.call(PSYMS['tda_dl_add'], a0=tr101, count=BIG)
    expect(rc_save_fail != 0 and _dl_count(writer) == 1
           and '/mnt/mmc/.m1plus/tidal/cache/hr101_q2.flac' in writer.fs
           and '/mnt/mmc/.m1plus/tidal/downloads/hr101_q2.flac' not in writer.fs,
           f'dl.idx save failure rolls back manifest and restores cached audio (rc={rc_save_fail:#x}, cnt={_dl_count(writer)})')


def download_fallback_tests(ctx):
    expect = ctx.expect
    # Network download whose dl.idx save fails demotes audio to managed cache/ (no orphan in downloads/)
    m = LVTD(signed_in=True)
    m.call(PSYMS['tda_quality_set'], a0=2, count=BIG)
    m.curl_site = lambda url, opts: (
        {'code': 200, 'body': json.dumps({'audioQuality': 'LOSSLESS', 'manifestMimeType': 'application/vnd.tidal.bts',
         'manifest': base64.b64encode(json.dumps({'mimeType': 'audio/flac', 'codecs': 'flac', 'urls': ['https://cdn.tidal.com/521.flac']}).encode()).decode()}).encode()}
        if 'playbackinfopostpaywall' in url else {'code': 200, 'body': _fake_flac(8192)}
    )
    m.fail.add(('rename', '/mnt/mmc/.m1plus/tidal/dl.idx'))
    m.thread = None
    tr521 = _track(m, '521')
    m.call(PSYMS['tda_dl_add'], a0=tr521, count=BIG); _drain(m)
    expect(_dl_count(m) == 0
           and '/mnt/mmc/.m1plus/tidal/downloads/521_q2.flac' not in m.fs
           and '/mnt/mmc/.m1plus/tidal/cache/521_q2.flac' in m.fs,
           'failed network dl.idx save demotes audio into managed cache/ instead of leaving an orphan')


def home_album_tests(ctx):
    expect = ctx.expect
    # Home For You shelf preserves full td_album_t (artist_id + hires) when opening an album
    fy_alb_body = json.dumps({'page': {'cursor': None}, 'items': [v2_group('HORIZONTAL_LIST', 'New', [{'type': 'ALBUM', 'data': {
        'id': '901', 'title': 'Gentou', 'artists': [{'id': '42', 'name': 'Yorushika'}], 'numberOfTracks': 10, 'mediaMetadata': {'tags': ['HIRES_LOSSLESS']}}}])]}).encode()
    m = open_home(expect, lambda url, opts: {'code': 200, 'body': fy_alb_body if '/home/feed/static' in url else collection(url, [])}, tab=0)
    opened_alb = []
    original = m._hook
    m.handlers[PSYMS['album_open_src']] = 'cap_alb_open'
    def capture_album(u, address, size, ud):
        if m.handlers.get(address) == 'cap_alb_open':
            rec_alb = u.reg_read(UC_MIPS_REG_A2)
            hi_flag = m.nested(PSYMS['tds_album_hires'], rec_alb)
            art_q = m.nested(PSYMS['tds_album_artist'], rec_alb)
            opened_alb.append((hi_flag, art_q))
            u.reg_write(UC_MIPS_REG_V0, 0)
            u.reg_write(UC_MIPS_REG_PC, u.reg_read(UC_MIPS_REG_RA))
            return
        return original(u, address, size, ud)
    m._hook = capture_album
    m.tap_at(60, HOME_TOP + 10 + 28 + 53); m.settle()
    expect(len(opened_alb) == 1 and opened_alb[0][0] == 1 and opened_alb[0][1] != 0,
           f'For You shelf album preserves Hi-Res badge and artist_id for Go to Artist ({opened_alb})')
    m.destroy()


def cover_burst_tests(ctx):
    """Stationary TIDAL Feed / Shelf bursts multiple cached covers in one tick via direct libjpeg and honors the 12 ms
    wall-clock budget even when a decode fails."""
    import io
    from PIL import Image
    expect = ctx.expect
    jbuf = io.BytesIO()
    Image.new('RGB', (320, 320), (80, 140, 210)).save(jbuf, 'JPEG', quality=85)
    jpg320 = jbuf.getvalue()

    def shelf_items(prefix, count):
        return [{'type': 'ALBUM', 'data': {
            'id': f'{prefix}-{i}', 'title': f'Alb {prefix}{i}',
            'artists': [{'id': '1', 'name': 'Art'}], 'cover': f'{prefix}-cov-{i}', 'numberOfTracks': 8,
        }} for i in range(count)]

    feed_body = json.dumps({'page': {'cursor': None}, 'items': [
        v2_group('HORIZONTAL_LIST', 'Shelf One', shelf_items('s1', 4)),
        v2_group('HORIZONTAL_LIST', 'Shelf Two', shelf_items('s2', 4)),
    ]}).encode()
    m = LVTD(signed_in=True); m.wifi = 4
    m.curl_site = lambda url, opts: {'code': 200, 'body': feed_body if '/home/feed/static' in url else collection(url, [])}
    m.thread = None
    m.contents = {}
    for prefix in ('s1', 's2'):
        for i in range(4):
            p = cover_file(f'{prefix}-cov-{i}')
            m.fs[p] = jpg320; m.contents[p] = jpg320
            m.present.add(p)
    expect(m.call(PSYMS['lvtd_root_open'], count=BIG) == 0, 'home opens for burst test')
    m.settle(); _drain(m)
    m.us += 600_000
    m.tick(1)   # reads feed model into shelves
    m.calls = []; m.loads = []
    jdec_scales = []
    orig1 = m._hook
    def cap_jdec(u, address, size, ud):
        if m.handlers.get(address) == 'jpeg_start_decompress':
            c = u.reg_read(UC_MIPS_REG_A0)
            jdec_scales.append((m._jdec[c].get('path', ''), m.word(c + 0x34)))
        return orig1(u, address, size, ud)
    m._hook = cap_jdec
    m.tick(1)   # one stationary tick: bursts up to LVTD_BURST_MAX (6) cached covers across both visible shelves
    td_loads = [u for u in m.loads if '/tidal/covers/' in u]
    expect(len(jdec_scales) == 6 and all(den == 2 for _, den in jdec_scales) and not td_loads,
           f'stationary TIDAL Home bursts 6 cached 320px covers in 1 tick via direct libjpeg DCT 1/2 (decoded={len(jdec_scales)}, widget_loads={len(td_loads)})')
    m.destroy()

    # Budget check on decode failure: if shelf 0's first cover takes 15 ms and fails, shelf 1 is NOT attempted in the same tick
    m2 = LVTD(signed_in=True); m2.wifi = 4
    m2.curl_site = lambda url, opts: {'code': 200, 'body': feed_body if '/home/feed/static' in url else collection(url, [])}
    m2.thread = None
    m2.contents = {}
    for prefix in ('s1', 's2'):
        for i in range(4):
            p = cover_file(f'{prefix}-cov-{i}')
            raw = b'bad-cover' if (prefix == 's1' and i == 0) else jpg320
            m2.fs[p] = raw; m2.contents[p] = raw
            m2.present.add(p)
    expect(m2.call(PSYMS['lvtd_root_open'], count=BIG) == 0, 'home opens for failure-budget test')
    m2.settle(); _drain(m2)
    m2.us += 600_000
    m2.tick(1)
    m2.calls = []; m2.loads = []
    jdec2 = []
    orig_hook = m2._hook
    def slow_fail(u, address, size, ud):
        if m2.handlers.get(address) == 'widget_load_image':
            u_str = m2.read_cstr(u.reg_read(UC_MIPS_REG_A1))
            if '/tidal/covers/' in u_str:
                m2.us += 15_000   # simulate 15 ms spent before failing
                m2.loads.append(u_str)
                u.reg_write(UC_MIPS_REG_V0, 1)
                u.reg_write(UC_MIPS_REG_PC, u.reg_read(UC_MIPS_REG_RA))
                return
        elif m2.handlers.get(address) == 'jpeg_start_decompress':
            jdec2.append(m2._jdec[u.reg_read(UC_MIPS_REG_A0)].get('path', ''))
        return orig_hook(u, address, size, ud)
    m2._hook = slow_fail
    m2.tick(1)
    td_fails = [u for u in m2.loads if '/tidal/covers/' in u]
    expect(len(td_fails) == 1 and len(jdec2) == 0,
           f'15 ms failed cover exhausts the 12 ms tick budget so later groups wait for next tick (fails={len(td_fails)}, decoded={len(jdec2)})')
    m2.destroy()


def recent_playlist_tests(ctx):
    expect = ctx.expect
    # Recent Activity playlist row restores creator_id from synced collection so tds_is_own_playlist() == 1
    m = LVTD(signed_in=True)
    m.curl_site = lambda url, opts: {
        'code': 200,
        'body': json.dumps({'items': [{'uuid': 'pl-own-7', 'title': 'Mine', 'numberOfTracks': 3, 'creator': {'id': 7}}]}).encode()
        if '/users/' in url and '/playlists' in url else EMPTY_BODY,
    }
    m.thread = None
    m.call(PSYMS['tda_sync'], count=BIG); _drain(m)
    alb_stub = m.alloc(TD_ALBUM_SZ)
    m.u.mem_write(alb_stub, b'pl-own-7'.ljust(TD_ALBUM_SZ, b'\0'))
    pl_q = m.call(PSYMS['tds_playlist_row'], a0=alb_stub, count=BIG)
    pl_rec = m.deques[pl_q][0] if pl_q in m.deques and m.deques[pl_q] else 0
    expect(pl_rec != 0 and m.call(PSYMS['tds_is_own_playlist'], a0=pl_rec, count=BIG) == 1,
           f'Recent Activity playlist restores own creator_id for Remove from Playlist (rec={pl_rec:#x})')


def video_mix_tests(ctx):
    """Video mixes are filtered out: the player has no pictures for them."""
    expect = ctx.expect
    m = LVTD(signed_in=True)
    m.thread = None
    m.curl_site = lambda url, opts: {'code': 200, 'body': json.dumps({'rows': [{'modules': [{'pagedList': {'items': [
        {'id': 'vid-1', 'title': 'My Video Mix', 'type': 'VIDEO_MIX', 'subTitle': 'Videos'},
        {'type': 'VIDEO_DAILY_MIX', 'item': {'id': 'vid-2', 'title': 'Daily Video Mix', 'mixType': 'VIDEO_DAILY_MIX'}},
        {'id': 'mx-1', 'title': 'My Mix 1', 'mixType': 'TRACK_MIX', 'subTitle': 'Yorushika'},
    ]}}]}]}).encode() if 'pages/data/mixes' in url else EMPTY_BODY}
    m.call(PSYMS['tda_fetch_explore'], a0=TD_EX_MORE_MIXES, a1=m.cstr('pages/data/mixes'), count=BIG); _drain(m)
    mx = m.alloc(8)
    nm = m.call(PSYMS['tda_explore_playlists'], a0=TD_EX_MORE_MIXES, a1=m.cstr('pages/data/mixes'), a2=mx, count=BIG)
    ids = [m.read_cstr(m.word(mx) + i * 364) for i in range(nm)]
    m.call(PSYMS['tda_free_playlists'], a0=mx)
    expect(ids == ['mx-1'], f'video mixes are left out ({ids})')


def tracks_menu_sort_find_tests(ctx):
    """TIDAL Tracks has ... menu (Search + Recently Added/Title/Artist/Album sort) and pull-down filter."""
    expect = ctx.expect
    m = LVTD(signed_in=True)
    m.thread = None
    tracks_json = json.dumps({'totalNumberOfItems': 3, 'items': [
        {'item': {'id': '1', 'title': 'Zebra', 'duration': 200, 'artist': {'id': '1', 'name': 'Beta'}, 'album': {'id': '1', 'title': 'Gamma'}}},
        {'item': {'id': '2', 'title': 'Alpha', 'duration': 200, 'artist': {'id': '2', 'name': 'Gamma'}, 'album': {'id': '2', 'title': 'Alpha'}}},
        {'item': {'id': '3', 'title': 'Middle', 'duration': 200, 'artist': {'id': '3', 'name': 'Alpha'}, 'album': {'id': '3', 'title': 'Beta'}}},
    ]}).encode()
    m.curl_site = lambda url, opts: {'code': 200, 'body': tracks_json if '/favorites/tracks' in url else EMPTY_BODY}
    m.call(PSYMS['tda_sync'], count=BIG); _drain(m)
    m.call(PSYMS['songs_open_src'], a0=PSYMS['lib_td'], a1=2, a2=m.cstr('Tracks'), count=BIG)
    arrive(m)
    def titles():
        out = []
        for i in range(3):
            r = m.call(PSYMS['lsg_rec'], a0=i, count=BIG)
            if not r: break
            out.append(m.read_cstr(m.word(r + O['REC_TITLE'])))
        return out
    expect(titles() == ['Zebra', 'Alpha', 'Middle'], f'default order is Recently Added ({titles()})')
    # Open ... card and verify menu choices
    m.tap_at(O['NAV_VIEW_X'] + 23, 25); m.settle()
    menu = L.menu(m)
    expect(menu == ['Search', 'Recently Added', 'Title', 'Artist', 'Album'], f'Tracks ... menu ({menu})')
    # Sort by Title A-Z, then reverse Z-A
    L.pick(m, 'Title'); m.settle()
    expect(titles() == ['Alpha', 'Middle', 'Zebra'], f'Title A-Z ({titles()})')
    m.tap_at(O['NAV_VIEW_X'] + 23, 25); m.settle(); L.pick(m, 'Title'); m.settle()
    expect(titles() == ['Zebra', 'Middle', 'Alpha'], f'Title Z-A ({titles()})')
    # Sort by Artist, then Album
    m.tap_at(O['NAV_VIEW_X'] + 23, 25); m.settle(); L.pick(m, 'Artist'); m.settle()
    expect(titles() == ['Middle', 'Zebra', 'Alpha'], f'Artist A-Z ({titles()})')
    m.tap_at(O['NAV_VIEW_X'] + 23, 25); m.settle(); L.pick(m, 'Album'); m.settle()
    expect(titles() == ['Alpha', 'Middle', 'Zebra'], f'Album A-Z ({titles()})')
    # The list stands with its title folded away: one pull past the title and the threshold opens the same search
    fold, off = O['SG_TITLE_H'], lambda: m.call(PSYMS['lvl_off'], count=BIG)
    shown = lambda: m.word(m.word(PSYMS['lst']) + 66 * 4) != 0   # lvl_model.kb
    def pull(*ys):
        m.point('down', 160, ys[0]); m.tick(2)
        for y in ys[1:]: m.point('move', 160, y); m.tick(2)
        m.point('up', 160, ys[-1]); m.settle(); m.tick(10)
    expect(off() == fold, f'Tracks stands folded ({off()})')
    pull(120, 150, 180, 210, 210)
    expect(off() == 0 and not shown(), f'a short pull only brings the title ({off()})')
    pull(300, 270, 240, 240); m.tick(20)
    expect(0 < off() <= fold and not shown(), f'and a short drag puts it away ({off()})')
    pull(120, 170, 220, 280, 340)
    expect(shown() and off() == 0, f'one pull from the folded title opens the in-list search ({shown()}, {off()})')
    m.tap_at(25, 25); m.settle()
    expect(titles() == ['Alpha', 'Middle', 'Zebra'] and not shown(), f'Back leaves it ({titles()})')
    # Search inside Tracks via ... -> Search filters in-list
    m.tap_at(O['NAV_VIEW_X'] + 23, 25); m.settle(); L.pick(m, 'Search'); m.settle(); m.tick(10)
    m.call(PSYMS['lvkb_set_text'], a0=m.cstr('mid'), count=BIG)
    m.call(PSYMS['lsg_act'], a0=160, a1=0, count=BIG); m.settle(); m.tick(10)
    expect(titles() == ['Middle'] and m.call(PSYMS['lvl_off'], count=BIG) == 0, f'in-list search filters Tracks at off=0 ({titles()}, {m.call(PSYMS["lvl_off"], count=BIG)})')
    m.tap_at(25, 25); m.settle()  # Back leaves in-list find
    expect(titles() == ['Alpha', 'Middle', 'Zebra'], f'leaving search restores sorted Tracks ({titles()})')
    m.call(PSYMS['lvh_back'], count=BIG); m.destroy()


def downloading_page_tests(ctx):
    """Downloads shows only finished tracks; queued downloads live on dedicated Downloading page and refresh cleanly."""
    expect = ctx.expect
    m = LVTD(signed_in=True)
    m.thread = None
    allow = [False]
    def dl_site(url, opts):
        if 'playbackinfopostpaywall' in url:
            tid = url.split('/tracks/')[1].split('/')[0]
            bts = base64.b64encode(json.dumps({'mimeType': 'audio/flac', 'codecs': 'flac', 'urls': [f'http://cdn.tidal.com/{tid}.flac']}).encode()).decode()
            return {'code': 200, 'body': json.dumps({'audioQuality': 'LOSSLESS', 'manifestMimeType': 'application/vnd.tidal.bts', 'manifest': bts}).encode()}
        if 'cdn.tidal.com' in url:
            return {'code': 200, 'body': _fake_flac(8192)} if allow[0] else {'code': 500, 'body': b''}
        return {'code': 200, 'body': EMPTY_BODY}
    m.curl_site = dl_site
    m.call(PSYMS['tda_quality_set'], a0=2, count=BIG)
    # Seed 1 completed download + 2 queued downloads (without draining worker yet)
    m.fs['/mnt/mmc/.m1plus/tidal/cache/701_q2.flac'] = _fake_flac(8192)
    m.call(PSYMS['tda_dl_add'], a0=_track(m, '701', title='Done Track'), count=BIG)
    m.call(PSYMS['tda_dl_add'], a0=_track(m, '702', title='Queued One'), count=BIG)
    m.call(PSYMS['tda_dl_add'], a0=_track(m, '703', title='Queued Two'), count=BIG)
    expect(m.call(PSYMS['tda_dl_queued'], count=BIG) == 2, '2 tracks queued')
    marks = []
    m.u.hook_add(UC_HOOK_CODE, lambda u, address, size, ud: marks.append(address), begin=PSYMS['ls_marks_px'], end=PSYMS['ls_marks_px'])
    # Open TIDAL Downloads: only completed track is in the list (no flat inline queued rows!)
    m.call(PSYMS['songs_open_src'], a0=PSYMS['lib_td'], a1=5, a2=m.cstr('Downloads'), count=BIG)
    m.settle()
    r0 = m.call(PSYMS['lsg_rec'], a0=0, count=BIG)
    r1 = m.call(PSYMS['lsg_rec'], a0=1, count=BIG)
    expect(r0 != 0 and m.read_cstr(m.word(r0 + O['REC_TITLE'])) == 'Done Track' and r1 == 0,
           'Downloads list shows only completed tracks, never inline queued tracks')
    expect(not marks, f'no mark says that a row of Downloads is downloaded ({len(marks)})')
    # The "..." menu has the views and the tracks' orders
    m.tap_at(O['NAV_VIEW_X'] + 23, 25); m.settle()
    menu = L.menu(m)
    L.pick(m, 'Sort'); m.settle(); orders = L.menu(m)
    expect(menu == ['Albums', 'Tracks', 'Sort', 'Search', 'Export'] and orders[-5:] == ['Recently Added', 'Title', 'Artist', 'Album', 'Release Date'], f'Downloads ... menu has its views and orders ({menu}, {orders})')
    m.call(PSYMS['lvh_back'], count=BIG); m.destroy()
    # The queue: a list as Downloads, with its count and Clear; a row, or its "...", cancels
    show = lambda: (m.call(PSYMS['songs_open_src'], a0=PSYMS['lib_td'], a1=LS_DOWNLOADING, a2=m.cstr('Downloading'), count=BIG), m.settle())
    rows = lambda: [m.read_cstr(m.word(r + O['REC_TITLE'])) for r in (m.call(PSYMS['lsg_rec'], a0=i, count=BIG) for i in range(4)) if r]
    show()
    expect(sorted(rows()) == ['Queued One', 'Queued Two'], f'Downloading lists the queue ({rows()})')
    first = rows()[0]
    m.played = None; m.tap_at(150, 170 - O['SG_TITLE_H']); m.settle()
    expect(L.menu(m) == ['Cancel Download'] and not m.played, f'a tap on a row offers to cancel it ({L.menu(m)})')
    L.pick(m, 'Cancel Download'); m.settle(); m.tick(30); m.settle()
    expect(m.call(PSYMS['tda_dl_queued'], count=BIG) == 1 and first not in rows() and len(rows()) == 1, f'which leaves the other ({first}, {rows()})')
    m.tap_at(290, SG_HEAD_Y - O['SG_TITLE_H']); m.settle(); m.tick(30)
    expect(m.call(PSYMS['tda_dl_queued'], count=BIG) == 0 and not rows(), f'Clear beside the count empties the queue ({rows()})')
    m.call(PSYMS['tda_dl_add'], a0=_track(m, '702', title='Queued One'), count=BIG)
    # Finish the remaining download while Downloads page is open -> layout refreshes cleanly
    m.call(PSYMS['lvh_back'], count=BIG); m.destroy()
    m.call(PSYMS['songs_open_src'], a0=PSYMS['lib_td'], a1=5, a2=m.cstr('Downloads'), count=BIG)
    m.settle()
    allow[0] = True
    _drain(m)
    m.us += 1_000_000; m.tick(10); m.settle()
    expect(m.call(PSYMS['tda_dl_queued'], count=BIG) == 0
           and m.call(PSYMS['lsg_rec'], a0=0, count=BIG) != 0
           and m.call(PSYMS['lsg_rec'], a0=1, count=BIG) != 0,
           'Downloads page refreshes automatically when final download completes')
    m.call(PSYMS['lvh_back'], count=BIG); m.destroy()
    # The one that runs says how far it is
    m = LVTD(signed_in=True); m.thread = None; m.curl_site = dl_site
    def running(u, address, size, ud):
        u.mem_write(u.reg_read(UC_MIPS_REG_A1), struct.pack('<i', 42)); u.reg_write(UC_MIPS_REG_V0, 2); u.reg_write(UC_MIPS_REG_PC, u.reg_read(UC_MIPS_REG_RA))
    m.u.hook_add(UC_HOOK_CODE, running, begin=PSYMS['tda_download_row'], end=PSYMS['tda_download_row'])
    m.call(PSYMS['tda_dl_add'], a0=_track(m, '702', title='Queued One'), count=BIG); show()
    row = m.alloc(64); m.call(PSYMS['lsg_item'], a0=0, a1=row, count=BIG)
    expect(m.read_cstr(m.word(row + 4)).startswith('42%'), f'a running download shows its progress ({m.read_cstr(m.word(row + 4))!r})')
    m.destroy()
    # The row above the list opens the queue, and is there only with one
    for queued in (1, 0):
        m = LVTD(signed_in=True); m.thread = None; m.curl_site = dl_site
        m.call(PSYMS['tda_quality_set'], a0=2, count=BIG)
        if queued: m.call(PSYMS['tda_dl_add'], a0=_track(m, '704', title='Queued'), count=BIG)
        m.call(PSYMS['songs_open_src'], a0=PSYMS['lib_td'], a1=5, a2=m.cstr('Downloads'), count=BIG); m.settle()
        names = [c[0] for c in m.tap_at(160, 126 - O['SG_TITLE_H'] + 10)]
        expect(('window_open' in names) == bool(queued), f'the Downloading row opens the queue ({queued}, {names})')
        m.destroy()


def info_layout_tests(ctx):
    """Artist Info & Album Info Option A: ambient blur, centered hero, unified paragraph card & Source footer (Dark & Light)."""
    expect = ctx.expect
    for light in (0, 1):
        m = LVTD(signed_in=True)
        m.light = light
        m.thread = None
        bio = 'First paragraph of biography.\n\nSecond paragraph after a real break.'
        m.curl_site = lambda url, opts: {'code': 200, 'body': json.dumps({'text': bio, 'source': 'TiVo'}).encode()}
        m.fs[cover_file('abc-123')] = b'\xff\xd8\xff\xe0' + b'J' * 200
        m.images['file://' + cover_file('abc-123')] = (8, 8, bytes((90, 130, 210, 255)) * 64)
        m.call(PSYMS['tda_fetch_artist_bio'], a0=m.cstr('9'), count=BIG); _drain(m)
        expect(_call_more(m, PSYMS['lvtd_info_open'], a0=0, a1=m.cstr('9'), a2=m.cstr('Yorushika'), a3=m.cstr(''), more=(m.cstr('abc-123'),)) == 0,
               f'Artist Info opens cleanly (light={light})')
        m.settle()
        item = m.alloc(128)
        m.call(PSYMS['lvti_item'], a0=0, a1=item, count=BIG)
        k0, t0 = m.u.mem_read(item, 2)
        head_p = m.word(item + 48)
        sub_p = m.word(head_p + 8) if head_p else 0
        sub_s = m.read_cstr(sub_p) if sub_p else ''
        expect(k0 == 12 and t0 == 17 and sub_s == '',
               f'row 0 is LVC_CUST_INFOHEAD without redundant Artist Info subtitle (light={light}, k={k0}, t={t0}, sub={sub_s!r})')
        m.call(PSYMS['lvti_item'], a0=1, a1=item, count=BIG)
        k1, t1 = m.u.mem_read(item, 2)
        expect(k1 == 11 and t1 == 1 and m.word(item + 24) == 1,
               f'row 1 is LVC_TXT_BODY with LVC_TXT_FIRST (light={light}, k={k1}, t={t1}, v={m.word(item + 24)})')
        m.call(PSYMS['lvti_item'], a0=2, a1=item, count=BIG)
        k2, t2 = m.u.mem_read(item, 2)
        expect(k2 == 11 and t2 == 1 and m.word(item + 24) == 2,
               f'row 2 is LVC_TXT_BODY with LVC_TXT_PARA (light={light}, k={k2}, t={t2}, v={m.word(item + 24)})')
        m.call(PSYMS['lvti_item'], a0=3, a1=item, count=BIG)
        k3, t3 = m.u.mem_read(item, 2)
        expect(k3 == 11 and t3 == 2 and m.read_cstr(m.word(item + 4)) == 'Source: TiVo',
               f'row 3 is LVC_TXT_FOOT inside the card (light={light}, k={k3}, t={t3})')
        m.call(PSYMS['lvh_back'], count=BIG); m.destroy()
    # Empty artist bio: spacer pushes "No info available" further down below the hero
    m = LVTD(signed_in=True)
    m.thread = None
    m.curl_site = lambda url, opts: {'code': 404, 'body': b'{}'}
    m.call(PSYMS['tda_fetch_artist_bio'], a0=m.cstr('99'), count=BIG); _drain(m)
    expect(_call_more(m, PSYMS['lvtd_info_open'], a0=0, a1=m.cstr('99'), a2=m.cstr('No Bio Artist'), a3=m.cstr(''), more=(m.cstr(''),)) == 0,
           'empty Artist Info opens cleanly')
    m.settle()
    item = m.alloc(128)
    m.call(PSYMS['lvti_item'], a0=1, a1=item, count=BIG)
    k1 = m.u.mem_read(item, 1)[0]
    gap_h = m.word(item + 32)
    m.call(PSYMS['lvti_item'], a0=2, a1=item, count=BIG)
    k2 = m.u.mem_read(item, 1)[0]
    note_s = m.read_cstr(m.word(item + 4)) if m.word(item + 4) else ''
    expect(k1 == 3 and gap_h >= 60 and k2 == 2 and note_s == 'No info available',
           f'empty Artist Info places spacer before No info available (k1={k1}, gap={gap_h}, k2={k2}, note={note_s!r})')
    m.call(PSYMS['lvh_back'], count=BIG); m.destroy()


def downloads_order_tests(ctx):
    """Downloads: each view has its own order, newest first until another is taken; both are kept."""
    expect = ctx.expect
    m = LVTD(signed_in=True); m.thread = None
    m.call(PSYMS['tda_quality_set'], a0=2, count=BIG)
    for tid, title, artist, album, year in (('1', 'Cherry', 'Bea', 'Alpha', 2001), ('2', 'Apple', 'Cid', 'Gamma', 2020), ('3', 'Banana', 'Ann', 'Beta', 1999)):
        p = _track(m, tid, title=title)
        for at, text in ((TD_ID + TD_TEXT, artist), (2 * TD_ID + 2 * TD_TEXT, album), (2 * TD_ID + 3 * TD_TEXT, 'alb' + tid)): m.u.mem_write(p + at, text.encode() + b'\0')
        m.u.mem_write(p + 3 * TD_ID + 3 * TD_TEXT + TD_COVER + 4, struct.pack('<HHH', 1, 1, year))
        m.fs[f'/mnt/mmc/.m1plus/tidal/cache/{tid}_q2.flac'] = _fake_flac(8192)
        m.call(PSYMS['tda_dl_add'], a0=p, count=BIG)
    show = lambda: (m.call(PSYMS['songs_open_src'], a0=PSYMS['lib_td'], a1=LS_DOWNLOADED, a2=m.cstr('Downloads'), count=BIG), m.settle())
    def names(fn, at): return ' '.join(m.read_cstr(m.word(r + O[at])) for r in (m.call(PSYMS[fn], a0=i, count=BIG) for i in range(3)) if r)
    def pick(word):
        m.tap_at(O['NAV_VIEW_X'] + 23, 25); m.settle(); m.tick(20)
        if word not in L.menu(m): L.pick(m, 'Sort'); m.settle()
        L.pick(m, word); m.settle(); m.tick(20); m.settle()
    show(); got = [names('lsg_rec', 'REC_TITLE')]
    for word in ('Recently Added', 'Title', 'Title', 'Artist', 'Album', 'Release Date', 'Release Date'): pick(word); got.append(names('lsg_rec', 'REC_TITLE'))
    expect(got == ['Banana Apple Cherry', 'Cherry Apple Banana', 'Apple Banana Cherry', 'Cherry Banana Apple', 'Banana Cherry Apple', 'Cherry Banana Apple', 'Apple Cherry Banana', 'Banana Cherry Apple'],
           f'the tracks in each order, turned round by the same row again ({got})')
    # Search is of the tracks on the card, never the service's own
    pick('Search'); m.call(PSYMS['lvkb_set_text'], a0=m.cstr('ann'), count=BIG); m.call(PSYMS['lsg_act'], a0=160, a1=0, count=BIG); m.settle(); m.tick(10)
    found = names('lsg_rec', 'REC_TITLE'); m.tap_at(25, 25); m.settle()
    expect(found == 'Banana' and names('lsg_rec', 'REC_TITLE') == 'Banana Cherry Apple', f"Search finds a downloaded track by its artist, Back shows all again ({found}, {names('lsg_rec', 'REC_TITLE')})")
    pick('Albums'); got = [names('lsg_album', 'REC_ALBUM')]
    for word in ('Recently Added', 'Title', 'Artist', 'Year'): pick(word); got.append(names('lsg_album', 'REC_ALBUM'))
    expect(got == ['Beta Gamma Alpha', 'Alpha Gamma Beta', 'Alpha Beta Gamma', 'Beta Alpha Gamma', 'Gamma Alpha Beta'], f'the albums in theirs ({got})')
    m.call(PSYMS['lvh_back'], count=BIG); m.destroy(); show()
    again = names('lsg_album', 'REC_ALBUM'); pick('Tracks')
    expect(again == 'Gamma Alpha Beta' and names('lsg_rec', 'REC_TITLE') == 'Banana Cherry Apple', f"opened again: the view and the orders are kept ({again}, {names('lsg_rec', 'REC_TITLE')})")
    pick('Albums'); m.windows['m1plus_lvgl'] = L.WIN + 0x10000
    calls = [c[0] for c in m.tap_at(80, 200)]; m.top_main = L.WIN + 0x10000
    expect('window_open' in calls and m.call(PSYMS['lvu_morphed'], count=BIG) == 1, 'an album there comes out of its cover')
    m.settle(); m.call(PSYMS['lvh_back'], count=BIG); fn, arg = m.bound[(L.WIN + 0x10000, O['EVT_DESTROY'])]; m.call(fn, a0=arg, a1=0, count=BIG); m.top_main = L.WIN; m.settle()
    m.call(PSYMS['lvh_back'], count=BIG); m.destroy()


def recent_radio_settings_tests(ctx):
    """Recent Activity records plays (not clicks); Genres sort A-Z; Radio opens playlist-like; Settings has grouped sections."""
    expect = ctx.expect
    # 1. Genres sorted A-Z case-insensitively
    m = LVTD(signed_in=True)
    g_raw = json.dumps([{'name': 'Rock', 'path': 'rock'}, {'name': 'ambient', 'path': 'amb'}, {'name': 'Jazz', 'path': 'jazz'}]).encode()
    src, out = m.alloc(len(g_raw) + 1), m.alloc(TD_GENRE_SZ * 4)
    m.u.mem_write(src, g_raw + b'\0')
    gn = m.call(PSYMS['tdp_genres'], a0=src, a1=len(g_raw), a2=out, a3=4)
    gnames = [_cstr(bytes(m.u.mem_read(out + i * TD_GENRE_SZ, TD_GENRE_SZ)), 0, 64) for i in range(gn)]
    expect(gnames == ['ambient', 'Jazz', 'Rock'], f'tdp_genres sorts case-insensitively A-Z ({gnames})')
    # 2. Recent Activity ignores clicks (opening album/artist/mix), records on play
    rec_buf = m.alloc(16 * 320)
    m.curl_site = lambda url, opts: {
        'code': 200,
        'body': json.dumps({'items': [{'id': '911', 'title': 'Sunny', 'duration': 210, 'artist': {'id': '9', 'name': 'Yorushika'}, 'album': {'id': '70', 'title': 'Gentou'}}]}).encode()
        if '/mixes/' in url or '/radio' in url else EMPTY_BODY,
    }
    m.thread = None
    m.call(PSYMS['tds_open_mix'], a0=m.cstr('mx-click'), a1=m.cstr('Clicked Mix'), a2=m.cstr('Sub'), a3=m.cstr(''), count=BIG)
    arrive(m)
    expect(m.call(PSYMS['tda_recent_list'], a0=rec_buf, a1=10, count=BIG) == 0,
           'clicking into a Mix does not record Recent Activity without playing')
    m.call(PSYMS['lvh_back'], count=BIG); m.destroy()
    # 3. Radio opens playlist-like (LVL_COVER head) at scroll offset 0, builds mosaic cover, never fetches bogus "0"/"1" UUID
    radio_urls = []
    def radio_site(url, opts):
        radio_urls.append(url)
        if '/radio' in url:
            return {'code': 200, 'body': json.dumps({'items': [
                {'id': '911', 'title': 'Sunny', 'duration': 210, 'artist': {'id': '9', 'name': 'Yorushika'},
                 'album': {'id': '70', 'title': 'Gentou', 'cover': COVER_ID % 1}},
                {'id': '912', 'title': 'Cloudy', 'duration': 200, 'artist': {'id': '9', 'name': 'Yorushika'},
                 'album': {'id': '71', 'title': 'Plagiarism', 'cover': COVER_ID % 2}},
            ]}).encode()}
        return {'code': 200, 'body': EMPTY_BODY}
    m.curl_site = radio_site
    m.fetched(1, 16, bytes((220, 40, 40, 255)) * 256)
    m.fetched(2, 16, bytes((40, 60, 220, 255)) * 256)
    m.thread = None
    m.call(PSYMS['tds_open_radio'], a0=0, a1=m.cstr('911'), a2=m.cstr('Sunny'), count=BIG)
    off0 = m.call(PSYMS['lvl_off'], count=10000)
    arrive(m); m.us += 3_000_000; m.tick(40); m.settle()
    off1 = m.call(PSYMS['lvl_off'], count=10000)
    p_tl = pixel(m, 120, 50 + O['PH_COVER_Y'] + 40)
    p_tr = pixel(m, 200, 50 + O['PH_COVER_Y'] + 40)
    bad_cov = [u for u in radio_urls if '/images/0/' in u or '/images/1/' in u]
    expect(m.call(PSYMS['lsg_playlist'], count=BIG) == 1, 'Radio opens in playlist-style view')
    expect(off0 == 0 and off1 == 0, f'Track Radio opens at scroll offset 0, not folded ({off0}, {off1})')
    expect(not bad_cov, f'Track Radio never fetches bogus cover UUID "0"/"1" ({bad_cov})')
    expect(p_tl[0] > 180 and p_tl[2] < 80 and p_tr[2] > 180 and p_tr[0] < 80,
           f'Track Radio header shows 2x2 mosaic of radio track covers (tl={p_tl}, tr={p_tr})')
    m.call(PSYMS['lvh_back'], count=BIG); m.destroy()
    # 4. TIDAL Home ... menu has Settings (not Account) and Settings page has grouped sections
    m.call(PSYMS['lvtd_account_open'], count=BIG); m.settle()
    item = m.alloc(128)
    hdrs = []
    for i in range(16):
        m.setword(item + 4, 0)
        m.call(PSYMS['lvta_item'], a0=i, a1=item, count=BIG)
        kind = m.u.mem_read(item, 1)[0]
        if kind == 1:  # LVC_HDR
            tp = m.word(item + 4)
            if tp: hdrs.append(m.read_cstr(tp))
    expect(hdrs == ['Playback', 'Downloads', 'Account'], f'TIDAL Settings has grouped sections, the account last ({hdrs})')
    m.call(PSYMS['lvh_back'], count=BIG); m.destroy()


def dl_quality_albums_rename_tests(ctx):
    """Independent Download Quality, Downloads Tracks|Albums + album delete, persisted Tracks sort, playlist rename, and cap footer."""
    expect = ctx.expect
    # 1. Independent Download Quality: High streaming cache (q1) is NOT promoted when Download Quality is Lossless (q2)
    m = LVTD(signed_in=True)
    m.thread = None
    asked_q = []
    def dq_site(url, opts):
        if 'playbackinfopostpaywall' in url:
            asked_q.append(url)
            bts = base64.b64encode(json.dumps({'mimeType': 'audio/flac', 'codecs': 'flac', 'urls': ['http://cdn.tidal.com/801.flac']}).encode()).decode()
            return {'code': 200, 'body': json.dumps({'audioQuality': 'LOSSLESS', 'manifestMimeType': 'application/vnd.tidal.bts', 'manifest': bts}).encode()}
        if 'cdn.tidal.com' in url:
            return {'code': 200, 'body': _fake_flac(8192)}
        return {'code': 200, 'body': EMPTY_BODY}
    m.curl_site = dq_site
    m.call(PSYMS['tda_quality_set'], a0=1, count=BIG)  # Streaming = High
    expect(m.call(PSYMS['tda_dl_quality_get'], count=BIG) == 0xffffffff and m.call(PSYMS['tda_dl_quality_eff'], count=BIG) == 1,
           'Download Quality defaults to Same as Streaming')
    expect(m.call(PSYMS['tda_dl_quality_set'], a0=2, count=BIG) == 0 and m.call(PSYMS['tda_dl_quality_eff'], count=BIG) == 2,
           'Download Quality sets Lossless independently of High streaming')
    expect(m.fs.get('/mnt/data/m1plus/tidal-dl-quality') == b'2\n', 'Download Quality persisted to flash')
    m.fs['/mnt/mmc/.m1plus/tidal/cache/801_q1.m4a'] = b'\x00\x00\x00\x18ftypM4A ' + b'\0' * 8192
    m.call(PSYMS['tda_dl_add'], a0=_track(m, '801', title='HQ Song'), count=BIG)
    _drain(m)
    expect(any('audioquality=LOSSLESS' in u for u in asked_q) and '/mnt/mmc/.m1plus/tidal/downloads/801_q2.flac' in m.fs,
           f'Download uses Lossless quality instead of promoting High cache ({asked_q})')

    # Settings sub-pickers for Streaming Quality and Download Quality open and navigate back
    m.call(PSYMS['lvtd_account_open'], count=BIG); m.settle()
    m.call(PSYMS['lvta_act'], a0=210, a1=7, count=BIG); m.settle()  # row 7 = LVTA_IT_QDL
    item = m.alloc(128)
    m.call(PSYMS['lvta_item'], a0=0, a1=item, count=BIG)
    expect(m.read_cstr(m.word(item + 4)) == 'Same as Streaming', 'Download Quality picker starts with Same as Streaming')
    m.call(PSYMS['lvta_act'], a0=210, a1=0, count=BIG); m.settle()  # pick Same as Streaming
    expect(m.call(PSYMS['tda_dl_quality_get'], count=BIG) == 0xffffffff, 'picker sets Same as Streaming')
    m.call(PSYMS['lvta_act'], a0=216, a1=0, count=BIG); m.settle()  # LVC_BACK pops to Settings
    m.call(PSYMS['lvh_back'], count=BIG); m.destroy()

    # 2. Downloads Tracks | Albums grouping + offline album tracks + whole-album download delete
    m = LVTD(signed_in=True)
    m.thread = None
    m.call(PSYMS['tda_quality_set'], a0=2, count=BIG)
    def mk_dl_track(tid, title, alb_id, alb, trk):
        p = _track(m, tid, title=title)
        m.u.mem_write(p + TD_ID + 2 * TD_TEXT + TD_ID, alb.encode()[:TD_TEXT - 1])
        m.u.mem_write(p + TD_ID + 3 * TD_TEXT + TD_ID, alb_id.encode()[:TD_ID - 1])
        struct.pack_into('<HH', buf := bytearray(4), 0, trk, 1)
        m.u.mem_write(p + TD_ID + 3 * TD_TEXT + 2 * TD_ID + TD_COVER + 4, bytes(buf))
        m.fs[f'/mnt/mmc/.m1plus/tidal/cache/{tid}_q2.flac'] = _fake_flac(8192)
        m.call(PSYMS['tda_dl_add'], a0=p, count=BIG)
    mk_dl_track('811', 'Track Two', 'alb-1', 'Gentou', 2)
    mk_dl_track('812', 'Track One', 'alb-1', 'Gentou', 1)
    mk_dl_track('813', 'Other Song', 'alb-2', 'Plagiarism', 1)
    ad, td_out = m.alloc(8), m.alloc(8)
    na = m.call(PSYMS['tda_dl_albums'], a0=ad, count=BIG)
    expect(na == 2, f'tda_dl_albums groups 3 downloaded tracks into 2 albums ({na})')
    m.call(PSYMS['tda_free_albums'], a0=ad)
    m.wifi = 0
    nt = m.call(PSYMS['tda_dl_album_tracks'], a0=m.cstr('alb-1'), a1=td_out, count=BIG)
    tp = m.word(td_out)
    ord_t = [m.read_cstr(tp + i * TD_TRACK_SZ + TD_ID) for i in range(nt)]
    m.call(PSYMS['tda_free_tracks'], a0=td_out)
    expect(ord_t == ['Track One', 'Track Two'], f'tda_dl_album_tracks sorts by disc/track offline ({ord_t})')
    # The "..." menu of Downloads switches to its albums
    m.call(PSYMS['songs_open_src'], a0=PSYMS['lib_td'], a1=5, a2=m.cstr('Downloads'), count=BIG); m.settle()
    m.tap_at(O['NAV_VIEW_X'] + 23, 25); m.settle(); L.pick(m, 'Albums'); m.settle()
    a0 = m.call(PSYMS['lsg_album'], a0=0, count=BIG)
    a1 = m.call(PSYMS['lsg_album'], a0=1, count=BIG)
    expect(a0 != 0 and a1 != 0, 'Downloads as Albums lists both downloaded albums')
    m.call(PSYMS['lvh_back'], count=BIG); m.destroy()
    # Whole-album removal deletes both tracks of alb-1 and leaves alb-2 intact
    rem = m.call(PSYMS['tda_dl_remove_album'], a0=m.cstr('alb-1'), count=BIG)
    expect(rem == 2 and m.call(PSYMS['tda_dl_state'], a0=m.cstr('811'), a1=0, count=BIG) == 0
           and m.call(PSYMS['tda_dl_state'], a0=m.cstr('813'), a1=0, count=BIG) == 3,
           f'tda_dl_remove_album removes whole album cleanly (rem={rem})')

    # 3. Persisted TIDAL Tracks sort + 4. Playlist Rename + 5. Large list cap notice
    m = LVTD(signed_in=True)
    m.thread = None
    ren_ops = []
    def extra_site(url, opts):
        mth = opts.get(10036) or ('POST' if opts.get(10015) else 'GET')
        body = m.read_cstr(opts[10015]) if isinstance(opts.get(10015), int) else (opts.get(10015) or '')
        if '/favorites/tracks' in url:
            off = int(url.split('offset=')[1].split('&')[0]) if 'offset=' in url else 0
            items = [] if off else [
                {'item': {'id': '1', 'title': 'Beta', 'duration': 180, 'artist': {'id': '1', 'name': 'A'}, 'album': {'id': '1', 'title': 'X'}}},
                {'item': {'id': '2', 'title': 'Alpha', 'duration': 180, 'artist': {'id': '2', 'name': 'B'}, 'album': {'id': '2', 'title': 'Y'}}},
            ]
            return {'code': 200, 'body': json.dumps({'totalNumberOfItems': 2500, 'items': items}).encode()}
        if '/users/' in url and '/playlists' in url and mth == 'GET':
            return {'code': 200, 'body': json.dumps({'items': [{'uuid': 'pl-r1', 'title': 'Old Name', 'numberOfTracks': 1, 'creator': {'id': 7}}]}).encode()}
        if '/playlists/pl-r1' in url and mth == 'GET':
            return {'code': 200, 'body': b'{"uuid":"pl-r1"}', 'head': ['ETag: "et-r1"']}
        if '/playlists/pl-r1' in url and mth == 'POST':
            ren_ops.append((url, body))
            return {'code': 200, 'body': b'{"uuid":"pl-r1","title":"New Name"}'}
        return {'code': 200, 'body': EMPTY_BODY}
    m.curl_site = extra_site
    m.call(PSYMS['tda_sync'], count=BIG); _drain(m)
    expect(m.call(PSYMS['tda_tracks_total'], a0=0, count=BIG) == 2500, 'tda_tracks_total reports full total when capped')
    # Sort Tracks by Title A-Z, close, reopen -> persisted as Title A-Z
    m.call(PSYMS['songs_open_src'], a0=PSYMS['lib_td'], a1=2, a2=m.cstr('Tracks'), count=BIG); arrive(m)
    m.tap_at(O['NAV_VIEW_X'] + 23, 25); m.settle(); L.pick(m, 'Title'); m.settle()
    m.call(PSYMS['lvh_back'], count=BIG); m.destroy()
    m.call(PSYMS['songs_open_src'], a0=PSYMS['lib_td'], a1=2, a2=m.cstr('Tracks'), count=BIG); arrive(m)
    r0 = m.call(PSYMS['lsg_rec'], a0=0, count=BIG)
    expect(m.fs.get('/mnt/data/m1plus/tidal-tracks-sort') == b'1\n' and m.read_cstr(m.word(r0 + O['REC_TITLE'])) == 'Alpha',
           'TIDAL Tracks sort persists across reopens')
    m.call(PSYMS['lvh_back'], count=BIG); m.destroy()
    # Rename own TIDAL playlist
    m.call(PSYMS['tda_playlist_rename'], a0=m.cstr('pl-r1'), a1=m.cstr('New Name'), count=BIG); _drain(m)
    cp = m.alloc(8)
    np = m.call(PSYMS['tda_col_playlists'], a0=cp, count=BIG)
    new_t = m.read_cstr(m.word(cp) + TD_ID) if np else ''
    m.call(PSYMS['tda_free_playlists'], a0=cp)
    expect(any('title=New%20Name' in b for _, b in ren_ops) and new_t == 'New Name',
           f'tda_playlist_rename posts new title and updates local collection ({ren_ops}, {new_t!r})')

def _queue_calls(m):
    """What upnext_add is given from here on: (the songs' addresses, after)."""
    got = []
    def seen(u, *_):
        rows = m.deques.get(u.reg_read(UC_MIPS_REG_A0), [])
        got.append(([m.read_cstr(m.word(r + O['REC_PATH'])) for r in rows], u.reg_read(UC_MIPS_REG_A1)))
    m.u.hook_add(UC_HOOK_CODE, seen, begin=PSYMS['upnext_add'], end=PSYMS['upnext_add'])
    return got


def _opened(m, fn, reg):
    """The address of the record each call of a page opener is given; the page itself is not built."""
    got = []
    def seen(u, *_):
        got.append(m.read_cstr(m.word(u.reg_read(reg) + O['REC_PATH'])))
        u.reg_write(UC_MIPS_REG_V0, 0); u.reg_write(UC_MIPS_REG_PC, u.reg_read(UC_MIPS_REG_RA))
    m.u.hook_add(UC_HOOK_CODE, seen, begin=PSYMS[fn], end=PSYMS[fn])
    return got


def album_sheet_tests(ctx):
    """A TIDAL album's page card and a hold on it in Downloads: the same rows in the same order; Play Next / After queue the songs that can play, Go to Artist leads on, Remove Download is last and red."""
    expect = ctx.expect
    rows = lambda m: [(m.read_cstr(m.word(at)), m.u.mem_read(at + 16, 1)[0]) for at in (PSYMS['mnu'] + 20 * i for i in range(m.word(PSYMS['mnu'] + 240)))]
    def site(url, opts):
        if '/albums/77/tracks' in url:
            return {'code': 200, 'body': json.dumps({'items': [{'id': 770 + i, 'title': f'Song {i}', 'artist': {'id': 9, 'name': 'Art'}, 'album': {'id': 77, 'title': 'Main LP'},
                                                                'duration': 180, 'trackNumber': i, 'streamReady': True} for i in (1, 2, 3)]}).encode()}
        return {'code': 200, 'body': EMPTY_BODY}
    def up(dl=(), **kw):
        m = LVTD(signed_in=True)
        m.thread, m.curl_site = None, site
        m.call(PSYMS['tda_quality_set'], a0=2, count=BIG)
        for i in dl:
            p = _track(m, f'77{i}', title=f'Song {i}')
            for off, v in ((TD_ID + TD_TEXT, 'Art'), (TD_ID + 2 * TD_TEXT, '9'), (TD_ID + 2 * TD_TEXT + TD_ID, 'Main LP'), (TD_ID + 3 * TD_TEXT + TD_ID, '77')):
                m.u.mem_write(p + off, v.encode())
            m.fs[f'{DL_ROOT}/cache/77{i}_q2.flac'] = _fake_flac(8192)
            m.call(PSYMS['tda_dl_add'], a0=p, count=BIG)
        return m
    def page(m):
        rec = _rec_at(m, 'td://77', meta='a\t\t9\t3\t540', title='Main LP', album='Main LP', artist='Art')
        m.call(PSYMS['album_open_src'], a0=PSYMS['lib_td'], a1=O['CLASS_ALBUMS'], a2=rec, count=BIG)
        _drain(m); m.settle(); m.tick(20)
        return m
    toast = lambda calls: [c[1] for c in calls if c[0] == 'toast']
    card = lambda m: (m.tap_at(O['NAV_VIEW_X'] + 23, 25), m.tick(20))
    for after, word in enumerate(('Play Next', 'Play After')):
        m = page(up()); got = _queue_calls(m)
        card(m); L.pick(m, word); m.settle()
        expect(got == [(['td://771', 'td://772', 'td://773'], after)], f'{word} of an album page queues its three songs ({got})')
        m.destroy()
    # offline the songs on the card only; none of them: why not, and nothing queued
    m = page(up(dl=(2,))); m.wifi = 0; got = _queue_calls(m)
    card(m); L.pick(m, 'Play Next'); m.settle()
    expect([g[0] for g in got] == [['td://772']], f'without Wi-Fi only what is on the card ({got})')
    m.destroy()
    m = page(up()); m.wifi = 0; got = _queue_calls(m)
    card(m); calls = L.pick(m, 'Play Next')
    expect(not got and toast(calls) == ['Connect to Wi-Fi first'], f'nothing on the card: {toast(calls)} ({got})')
    m.destroy()
    # the toasts of the star
    m = page(up()); said = []
    for word in ('Add to Collection', 'Remove from Collection'):
        card(m); said += toast(L.pick(m, word)); m.settle(); m.tick(10)
    expect(said == ['Added to Collection', 'Removed from Collection'], f'the album goes in and out of the collection ({said})')
    m.destroy()

    WANT = [('Go to Artist', 0), ('Add to Collection', 0), ('Play Next', 0), ('Play After', 0), ('Export', 0), ('Album Info', 0), ('Remove Download', 1)]
    m = up(dl=(1, 2))
    rec = m.deques[m.call(PSYMS['tds_dl_albums'], count=BIG)][0]
    m.call(PSYMS['album_open_src'], a0=PSYMS['lib_td'], a1=0, a2=rec, count=BIG); m.settle(); m.tick(20)
    card(m)
    expect(rows(m) == WANT, f'the card of a downloaded album ({rows(m)})')
    m.destroy()
    def downloads():
        m = up(dl=(1, 2))
        m.call(PSYMS['songs_open_src'], a0=PSYMS['lib_td'], a1=5, a2=m.cstr('Downloads'), count=BIG); m.settle()
        m.tap_at(O['NAV_VIEW_X'] + 23, 25); m.settle(); L.pick(m, 'Albums'); m.settle(); m.tick(20)
        return m
    def hold(m):
        m.point('down', 80, 150); m.tick(50); m.point('up', 80, 150); m.tick(20)
    for wifi in (4, 0):
        m = downloads(); m.wifi = wifi; got = _queue_calls(m)
        hold(m)
        expect(rows(m) == WANT, f'a hold in Downloads has the same rows (Wi-Fi {wifi}: {rows(m)})')
        L.pick(m, 'Play After'); m.settle()
        expect(got == [(['td://771', 'td://772'], 1)], f'its songs go to the queue (Wi-Fi {wifi}: {got})')
        m.destroy()
    m = downloads(); m.confirm_yes = True; m.u.mem_map(L.WIN, 0x1000)
    hold(m); L.pick(m, 'Remove Download'); m.settle(); m.tick(10)
    expect(m.call(PSYMS['lsg_album'], a0=0, count=BIG) == 0 and _dl_count(m) == 0, 'Remove Download takes the album out of the list')
    m.destroy()
    m = downloads(); hold(m)
    seen = _opened(m, 'albums_open_src', UC_MIPS_REG_A1)
    L.pick(m, 'Go to Artist'); m.settle()
    expect(seen == ['td://9'], f'Go to Artist opens the album\'s artist ({seen})')
    m.destroy()


def queue_sheet_tests(ctx):
    """A TIDAL song's row in the Queue has the rows of the song in a list; they act on the server's side."""
    expect = ctx.expect
    def up():
        m = L.playing(); m.install_libcstl()
        m.fs['/mnt/data/tidal.conf'] = _signed_conf_bytes()
        m.thread = None
        q = []
        for i in (1, 2, 3):
            p = _track(m, f'77{i}', title=f'Song {i}')
            for off, v in ((TD_ID + TD_TEXT, 'Art'), (TD_ID + 2 * TD_TEXT, '9'), (TD_ID + 2 * TD_TEXT + TD_ID, 'Main LP'), (TD_ID + 3 * TD_TEXT + TD_ID, '77')):
                m.u.mem_write(p + off, v.encode())
            rid = m.call(PSYMS['tda_queue_add'], a0=p)
            q.append(_rec_at(m, f'td://77{i}', rid=rid, meta='t\t200\t\t\t\t0', title=f'Song {i}', album='Main LP', artist='Art'))
        m.deques[m.word(pod.DATA['PLAY_QUEUE'][0])] = q
        m.play_pos = 0
        m.tap_at(288, 420); m.settle(); m.tick(60)
        return m
    def hold(m):
        m.point('down', 120, L.qrow(0)); m.tick(45); m.point('up', 120, L.qrow(0)); m.tick(20)
        return L.menu(m)
    m = up(); words = hold(m)
    expect(words == ['Go to Album', 'Go to Artist', 'Add to Playlist', 'Add to Collection', 'Play Next', 'Play After', 'Remove from Queue'], f'the sheet ({words})')
    calls = L.pick(m, 'Add to Collection'); m.settle(); m.tick(10)
    expect([c[1] for c in calls if c[0] == 'toast'] == ['Added to Collection'] and m.call(PSYMS['tda_is_fav_track'], a0=m.cstr('772'), count=BIG) == 1 and not m.fav_rows,
           f'the song goes to the collection, not to the card\'s favourites ({m.fav_rows})')
    words = hold(m)
    expect('Remove from Collection' in words, f'and can be taken out ({words})')
    m.destroy()
    for word, fn, want in (('Go to Album', 'album_open_src', 'td://77'), ('Go to Artist', 'albums_open_src', 'td://9')):
        m = up(); hold(m)
        seen = _opened(m, fn, UC_MIPS_REG_A2 if fn == 'album_open_src' else UC_MIPS_REG_A1)
        L.pick(m, word); m.settle()
        expect(seen == [want], f'{word} opens the held song\'s, not the playing one\'s ({seen})')
        m.destroy()
    m = up(); hold(m)
    picked = []
    m.u.hook_add(UC_HOOK_CODE, lambda u, *_: picked.append(m.read_cstr(u.reg_read(UC_MIPS_REG_A1))), begin=PSYMS['ls_pl_pick'], end=PSYMS['ls_pl_pick'])
    L.pick(m, 'Add to Playlist'); m.settle()
    expect(picked == ['772'], f'Add to Playlist is the server\'s ({picked})')
    m.destroy()


def _settings_row(m, title):
    """The row of TIDAL's settings (or its picker) with this title, and its item."""
    item = m.alloc(128)
    for i in range(16):
        m.u.mem_write(item, bytes(128))
        m.call(PSYMS['lvta_item'], a0=i, a1=item, count=BIG)
        p = m.word(item + 4)
        if p and m.read_cstr(p) == title: return i
    return -1


def cache_size_tests(ctx):
    """Audio Cache Size: the size is kept, a smaller one evicts the oldest files at once but not the playing song."""
    expect = ctx.expect
    CACHE, FILE = '/mnt/mmc/.m1plus/tidal/cache/', '/mnt/data/m1plus/tidal-cache-size'
    m = LVTD(signed_in=True)
    m.thread = None
    get = lambda: (512 << m.call(PSYMS['tda_cache_size_get'], count=BIG))
    expect(get() == 1024, f'1 GB unless it was chosen ({get()})')
    m.db = dict(m.db)
    for k, mb in (('1', 400), ('2', 300), ('3', 200)):
        m.fs[f'{CACHE}{k}_q2.flac'] = _fake_flac(8192)
        m.db[f'{CACHE}{k}_q2.flac'] = [1000 + int(k), 0, mb << 20]
    m.listing[CACHE[:-1]] = [(f'{k}_q2.flac', 8) for k in '213']
    m.call(PSYMS['lvtd_account_open'], count=BIG); m.settle()
    m.call(PSYMS['lvta_act'], a0=210, a1=_settings_row(m, 'Audio Cache Size'), count=BIG); m.settle()
    row = _settings_row(m, '512 MB')
    expect(row == 0 and _settings_row(m, '16 GB') == 5, f'the picker lists 512 MB to 16 GB ({row})')
    m.call(PSYMS['lvta_act'], a0=210, a1=row, count=BIG)
    _drain(m)
    left = sorted(k[len(CACHE):] for k in m.fs if k.startswith(CACHE))
    expect(m.fs.get(FILE) == b'0\n' and get() == 512 and left == ['2_q2.flac', '3_q2.flac'], f'512 MB: the oldest file goes ({m.fs.get(FILE)}, {left})')
    m.call(PSYMS['tda_cache_size_set'], a0=4, count=BIG)
    expect(m.thread is None and get() == 8192, 'a larger size deletes nothing')
    m.call(PSYMS['lvh_back'], count=BIG); m.destroy()
    # The oldest file is the one playing, with and without Wi-Fi
    for wifi in (4, 0):
        m = R.machine(); m.wifi, m.thread = wifi, None
        m.fs['/mnt/data/tidal.conf'] = _signed_conf_bytes()
        m.call(PSYMS['tda_quality_set'], a0=2, count=BIG)
        m.dirs.add(CACHE[:-1])
        for k in '12':
            m.fs[f'{CACHE}{k}_q2.flac'] = _fake_flac(8192)
            m.mtime[f'{CACHE}{k}_q2.flac'], m.sizes[f'{CACHE}{k}_q2.flac'] = 1000 + int(k), 400 << 20
        t = _track(m, '1')
        _set_playing(m, _rec_at(m, 'td://1', rid=m.call(PSYMS['tda_queue_add'], a0=t), meta='t\t200\t\t\t\t0'))
        expect(m.call(PSYMS['td_start_player'], count=BIG) == 1 and any(q[0] == 'start' and q[1] == f'{CACHE}1_q2.flac' for q in m.proc), f'the cached song plays ({m.proc})')
        m.thread = None
        m.call(PSYMS['tda_cache_size_set'], a0=0, count=BIG)
        _drain(m)
        left = sorted(k[len(CACHE):] for k in m.fs if k.startswith(CACHE))
        expect(left == ['1_q2.flac'], f'Wi-Fi {wifi}: the playing song stays, the other goes ({left})')
    # Another song starts before the files go, or while they do; the next one was handed to the player ahead
    for when in ('before', 'while', 'ahead'):
        m = R.machine(); m.wifi, m.thread = 0, None
        m.fs['/mnt/data/tidal.conf'] = _signed_conf_bytes()
        m.call(PSYMS['tda_quality_set'], a0=2, count=BIG)
        m.dirs.add(CACHE[:-1])
        for k in '1234':
            m.fs[f'{CACHE}{k}_q2.flac'] = _fake_flac(8192)
            m.mtime[f'{CACHE}{k}_q2.flac'], m.sizes[f'{CACHE}{k}_q2.flac'] = 1000 + int(k), 400 << 20
        def rec(k): return _rec_at(m, f'td://{k}', rid=m.call(PSYMS['tda_queue_add'], a0=_track(m, k)), meta='t\t200\t\t\t\t0')
        songs = {k: rec(k) for k in '12'}
        def start(k): _set_playing(m, songs[k]); m.call(PSYMS['td_start_player'], count=BIG)
        start('1'); m.thread = None
        if when == 'ahead': m.call(PSYMS['td_local_path'], a0=songs['2'], a1=m.alloc(160), a2=160, count=BIG)
        m.call(PSYMS['tda_cache_size_set'], a0=0, count=BIG)
        if when == 'before': th, m.thread = m.thread, None; start('2'); m.thread = th
        if when == 'while':
            orig = m._hook
            def hook(u, address, size, ud):
                if m.handlers.get(address) == 'unlink': u.mem_write(PSYMS['td_ac'], b'3\0')
                return orig(u, address, size, ud)
            m._hook = hook
        _drain(m)
        left = sorted(k[len(CACHE):] for k in m.fs if k.startswith(CACHE))
        want = {'before': ['2_q2.flac'], 'while': ['3_q2.flac'], 'ahead': ['1_q2.flac', '2_q2.flac']}[when]
        expect(left == want, f'{when}: what the player has stays ({left})')
    # After TIDAL nothing is kept: a local song starts, one is joined, or the radio plays. An output change is no end
    for how in ('start', 'join', 'radio', 'output'):
        m = R.machine(); m.wifi, m.thread = 0, None
        m.fs['/mnt/data/tidal.conf'] = _signed_conf_bytes()
        m.call(PSYMS['tda_quality_set'], a0=2, count=BIG)
        m.dirs.add(CACHE[:-1])
        for k in '12':
            m.fs[f'{CACHE}{k}_q2.flac'] = _fake_flac(8192)
            m.mtime[f'{CACHE}{k}_q2.flac'], m.sizes[f'{CACHE}{k}_q2.flac'] = 1000 + int(k), 400 << 20
        songs = [_rec_at(m, f'td://{k}', rid=m.call(PSYMS['tda_queue_add'], a0=_track(m, k)), meta='t\t200\t\t\t\t0') for k in '12']
        _set_playing(m, songs[0]); m.call(PSYMS['td_start_player'], count=BIG)
        m.call(PSYMS['td_local_path'], a0=songs[1], a1=m.alloc(160), a2=160, count=BIG)
        if how == 'output': m.call(PSYMS['td_save_stop'], count=BIG)
        elif how == 'radio': m.call(PSYMS['tda_cancel_play'], count=BIG)
        else: _set_playing(m, _rec_at(m, '/mnt/mmc/a.flac', rid=5)); m.call(PSYMS['td_start_player' if how == 'start' else 'td_went_on'], count=BIG)
        m.thread = None
        m.call(PSYMS['tda_cache_size_set'], a0=0, count=BIG); _drain(m)
        left = sorted(k[len(CACHE):] for k in m.fs if k.startswith(CACHE))
        expect(left == (['1_q2.flac', '2_q2.flac'] if how == 'output' else ['2_q2.flac']), f'{how}: {left} left')
    # A size chosen while the files of the one before go, at the last moment; two evictions never count at the same time
    def full():
        m = R.machine(); m.wifi, m.thread = 0, None
        m.dirs.add(CACHE[:-1])
        for k in '1234':
            m.fs[f'{CACHE}{k}_q2.flac'] = _fake_flac(8192)
            m.mtime[f'{CACHE}{k}_q2.flac'], m.sizes[f'{CACHE}{k}_q2.flac'] = 1000 + int(k), 400 << 20
        return m
    left = lambda m: sorted(k[len(CACHE):-8] for k in m.fs if k.startswith(CACHE))
    for sizes in ((0,), (3, 0)):   # (or a larger one first)
        m = full()
        m.call(PSYMS['tda_cache_size_set'], a0=2, count=BIG); m.call(PSYMS['tda_cache_size_set'], a0=1, count=BIG)
        def hook(u, address, size, ud, m=m, orig=m._hook, todo=list(sizes)):
            if m.handlers.get(address) == 'free' and len(left(m)) == 2:   # (the list of the files: all that had to go are gone)
                while todo: m.nested(PSYMS['tda_cache_size_set'], todo.pop(0))
            return orig(u, address, size, ud)
        m._hook = hook; _drain(m)
        expect(left(m) == ['4'] and not m.call(PSYMS['tda_cache_pruning'], count=BIG), f'{sizes}: the last size counts ({left(m)})')
    # A file the card does not let go still counts, for the size and as cached; the others make up for it
    cached = lambda m: [k for k in '1234' if m.call(PSYMS['tda_audio_cached'], a0=m.cstr(k), count=BIG)]
    for how in ('size', 'clear'):
        m = full(); m.call(PSYMS['tda_quality_set'], a0=2, count=BIG)
        m.fail.add(('unlink', f'{CACHE}1_q2.flac')); was = cached(m)
        if how == 'size': m.call(PSYMS['tda_cache_size_set'], a0=0, count=BIG); _drain(m)
        else: m.call(PSYMS['tda_cache_clear'], count=BIG)
        expect(was == list('1234') and left(m) == ['1'] and cached(m) == ['1'], f'{how}: a file that stays is still cached ({was}, {left(m)}, {cached(m)})')
    # A folder that cannot be listed, at once or half way, has lost no file it did not
    for how in ('opendir', 'readdir'):
        m = full(); m.call(PSYMS['tda_quality_set'], a0=2, count=BIG)
        was = cached(m)
        def hook(u, address, size, ud, m=m, orig=m._hook, n=[0]):
            if m.handlers.get(address) == 'readdir':
                n[0] += 1
                if n[0] == 3: d = m.dh[u.reg_read(UC_MIPS_REG_A0)]; d[1] = len(d[0]); m.set_errno(5)
            return orig(u, address, size, ud)
        if how == 'opendir': m.fail.add(('opendir', CACHE[:-1]))
        else: m._hook = hook
        rc = m.call(PSYMS['tda_cache_clear'], count=BIG)
        expect(was == list('1234') and not rc and len(left(m)) == (4 if how == 'opendir' else 2) and cached(m) == left(m), f'{how}: what stays is still cached ({rc}, {left(m)}, {cached(m)})')
    m = full(); m.call(PSYMS['tda_quality_set'], a0=2, count=BIG); m.fail.add(('opendir', CACHE[:-1])); none = cached(m); m.fail.clear()
    expect(none == [] and cached(m) == list('1234'), f'the files are found when the card reads again ({none}, {cached(m)})')
    # So are all of them when the list ended half way, which the sizes tell
    m = full(); m.call(PSYMS['tda_quality_set'], a0=2, count=BIG); broken = [True]
    def hook(u, address, size, ud, m=m, orig=m._hook):
        if m.handlers.get(address) == 'readdir' and broken:
            d = m.dh[u.reg_read(UC_MIPS_REG_A0)]
            if d[1] == 2: d[1] = len(d[0]); m.set_errno(5)
        return orig(u, address, size, ud)
    m._hook = hook
    stats = lambda: m.call(PSYMS['tda_cache_stats'], a0=0, a1=0, count=BIG)
    some, told = cached(m), stats(); broken.clear()
    expect(len(some) == 2 and not told and cached(m) == list('1234') and stats() == 1, f'a list cut off is read again ({some}, {told}, {cached(m)})')
    # Settings tells a clear that failed, and keeps the size
    for fail in (('opendir', CACHE[:-1]), ('unlink', f'{CACHE}1_q2.flac'), None):
        m = LVTD(signed_in=True); m.db = dict(m.db); told = []
        for k, mb in (('1', 400), ('2', 300)):
            m.fs[f'{CACHE}{k}_q2.flac'] = _fake_flac(8192); m.db[f'{CACHE}{k}_q2.flac'] = [1000 + int(k), 0, mb << 20]
        m.listing[CACHE[:-1]] = [(f'{k}_q2.flac', 8) for k in '12']
        def hook(u, address, size, ud, m=m, orig=m._hook, told=told):
            if address != PSYMS['pod_toast']: return orig(u, address, size, ud)
            told.append(m.read_cstr(u.reg_read(UC_MIPS_REG_A0))); u.reg_write(UC_MIPS_REG_PC, u.reg_read(UC_MIPS_REG_RA))
        m._hook = hook; m.handlers[PSYMS['pod_toast']] = 'cache_toast'
        m.call(PSYMS['lvtd_account_open'], count=BIG); m.settle()
        if fail: m.fail.add(fail)
        row = _settings_row(m, 'Clear Audio Cache')
        m.call(PSYMS['lvta_act'], a0=210, a1=row, count=BIG)
        item = m.alloc(128); m.u.mem_write(item, bytes(128)); m.call(PSYMS['lvta_item'], a0=row, a1=item, count=BIG)
        texts = ' '.join(m.read_cstr(m.word(item + at)) for at in range(8, 32, 4) if m.word(item + at) > 0x10000)
        size = '' if not fail else '700' if fail[0] == 'opendir' else '400'
        expect(told == ['Failed' if fail else 'Audio cache cleared'] and size in texts, f'{fail}: what Clear Audio Cache tells ({told}, {texts})')
        m.fail.clear(); m.settle(); m.call(PSYMS['lvh_back'], count=BIG); m.destroy()
    m = full(); held, seen = set(), []
    def hook(u, address, size, ud, orig=m._hook):
        name, a0 = m.handlers.get(address), u.reg_read(UC_MIPS_REG_A0)
        if name == 'pthread_mutex_lock': held.add(a0)
        elif name == 'pthread_mutex_unlock': held.discard(a0)
        elif name in ('opendir', 'readdir', 'unlink'): seen.append((name, PSYMS['td_ac'] + 176 in held))
        return orig(u, address, size, ud)
    m._hook = hook
    m.call(PSYMS['tda_cache_size_set'], a0=0, count=BIG); _drain(m)
    expect(('unlink', True) in seen and all(ok for _, ok in seen) and not held, f'one eviction at a time ({set(seen)})')
    # Back in Settings while the files go, which ends before the page looks: the size is the new one
    m = LVTD(signed_in=True); m.db = dict(m.db)
    for k, mb in (('1', 400), ('2', 300)):
        m.fs[f'{CACHE}{k}_q2.flac'] = _fake_flac(8192); m.db[f'{CACHE}{k}_q2.flac'] = [1000 + int(k), 0, mb << 20]
    m.listing[CACHE[:-1]] = [(f'{k}_q2.flac', 8) for k in '12']
    m.call(PSYMS['lvtd_account_open'], count=BIG); m.settle()
    def cached():
        item = m.alloc(128); m.u.mem_write(item, bytes(128))
        m.call(PSYMS['lvta_item'], a0=_settings_row(m, 'Clear Audio Cache'), a1=item, count=BIG)
        return next(t for t in (m.read_cstr(m.word(item + at)) for at in range(8, 32, 4) if m.word(item + at) > 0x10000) if 'MB' in t)
    before = cached()
    m.call(PSYMS['lvta_act'], a0=210, a1=_settings_row(m, 'Audio Cache Size'), count=BIG); m.thread = None
    m.call(PSYMS['lvta_act'], a0=210, a1=_settings_row(m, '512 MB'), count=BIG)
    m.call(PSYMS['lvta_act'], a0=216, count=BIG)   # LVC_BACK
    _drain(m); m.us += 1_000_000; m.call(PSYMS['lvta_work'], count=BIG)
    expect('700' in before and '300' in cached(), f'Clear Audio Cache has the new size ({before}, {cached()})')
    m.settle(); m.call(PSYMS['lvh_back'], count=BIG); m.destroy()
    m = LVTD(signed_in=True); m.fs[FILE] = b'9\n'
    expect((512 << m.call(PSYMS['tda_cache_size_get'], count=BIG)) == 1024, 'a damaged setting is 1 GB')


def _flac_tags(b):
    """({key: value}, picture bytes, block types, audio) of a FLAC."""
    assert b[:4] == b'fLaC'
    at, tags, pic, types, last = 4, {}, None, [], 0
    while not last:
        last, kind, n = b[at] & 0x80, b[at] & 0x7f, int.from_bytes(b[at + 1:at + 4], 'big')
        body = b[at + 4:at + 4 + n]
        types.append(kind)
        if kind == 4:
            p = 4 + struct.unpack_from('<I', body)[0]
            count, p = struct.unpack_from('<I', body, p)[0], p + 4
            for _ in range(count):
                k = struct.unpack_from('<I', body, p)[0]
                key, _, v = body[p + 4:p + 4 + k].decode().partition('=')
                tags[key] = v; p += 4 + k
            assert p == len(body)
        if kind == 6: pic = body[-int.from_bytes(body[38:42], 'big'):]
        at += 4 + n
    return tags, pic, types, b[at:]


class ExportM(LVTD):
    """The TIDAL machine with stock's library scan, which the export calls once a folder."""
    class stat_fs:   # the exported files have a state, that of their bytes (harness stat_fs)
        def __contains__(self, p): return p.startswith('/mnt/mmc/TIDAL/')
    stat_fs = stat_fs()

    def __init__(self):
        super().__init__(signed_in=True)
        self.ino, self.no_stat, self.fp, self.je = {}, set(), {}, {}
        self.scans, self.thread, self.wifi = [], None, 0
        self.call(PSYMS['tda_quality_set'], a0=2, count=BIG)

    def _hook(self, u, address, size, _):
        name = self.handlers.get(address, '')
        a0, a1, a2 = (u.reg_read(r) for r in (UC_MIPS_REG_A0, UC_MIPS_REG_A1, UC_MIPS_REG_A2))
        if name == '__xstat':
            p = self.read_cstr(a1)
            super()._hook(u, address, size, _)
            if p in self.no_stat: u.reg_write(UC_MIPS_REG_V0, 0xffffffff)
            elif u.reg_read(UC_MIPS_REG_V0) == 0: self.setword(a2 + 0x10, self.ino.get(p, 1))
            return
        if name == 'fopen':
            p = self.read_cstr(a0)
            super()._hook(u, address, size, _)
            ret = u.reg_read(UC_MIPS_REG_V0)
            if ret: self.fp[ret] = [p, 0]
            return
        if name == 'fclose':
            self.fp.pop(a0, None)
            return super()._hook(u, address, size, _)
        if name in ('jpeg_CreateCompress', 'jpeg_stdio_dest', 'jpeg_set_defaults', 'jpeg_set_quality',
                    'jpeg_start_compress', 'jpeg_write_scanlines', 'jpeg_finish_compress', 'jpeg_destroy_compress'):
            ret = 0
            if name == 'jpeg_CreateCompress': self.je[a0] = {'rows': []}
            elif name == 'jpeg_stdio_dest': self.je[a0]['path'] = self.fp[a1][0]
            elif name == 'jpeg_set_quality': self.je[a0]['q'] = a1
            elif name == 'jpeg_start_compress': self.je[a0]['size'] = (self.word(a0 + 0x1c), self.word(a0 + 0x20))
            elif name == 'jpeg_write_scanlines':
                st = self.je[a0]; st['rows'].append(bytes(self.u.mem_read(self.word(a1), 3 * st['size'][0]))); ret = 1
            elif name == 'jpeg_finish_compress':
                st = self.je[a0]; b = io.BytesIO()
                Image.frombytes('RGB', st['size'], b''.join(st['rows'])).save(b, 'JPEG', quality=st.get('q', 90))
                self.fs[st['path']] = b.getvalue()
            elif name == 'jpeg_destroy_compress': self.je.pop(a0, None)
            u.reg_write(UC_MIPS_REG_V0, ret); u.reg_write(UC_MIPS_REG_PC, u.reg_read(UC_MIPS_REG_RA))
            return
        if name != 'scanSpecFolder': return super()._hook(u, address, size, _)
        self.scans.append(self.read_cstr(a0))
        u.reg_write(UC_MIPS_REG_PC, u.reg_read(UC_MIPS_REG_RA))

    def download(self, tid, title, artist, album, album_id, track, disc=1, year=2020, data=None, ext='flac', q=2, cover=''):
        p = _track(self, tid, title=title)
        at = p + TD_ID + TD_TEXT
        for text, cap in ((artist, TD_TEXT), ('9', TD_ID), (album, TD_TEXT), (album_id, TD_ID), (cover, TD_COVER)):
            self.u.mem_write(at, text.encode()[:cap - 1]); at += cap
        self.u.mem_write(at + 4, struct.pack('<HHH', track, disc, year))
        self.fs[f'/mnt/mmc/.m1plus/tidal/cache/{tid}_q{q}.{ext}'] = data or _fake_flac(8192)
        rc = self.call(PSYMS['tda_dl_add'], a0=p, count=BIG)
        self.thread = None
        return rc

    def export(self, album=None):
        rc = self.call(PSYMS['tdx_start'], a0=self.cstr(album) if album else 0, count=BIG)
        _drain(self)
        return rc

    def out(self): return sorted(k[len('/mnt/mmc/TIDAL/'):] for k in self.fs if k.startswith('/mnt/mmc/TIDAL/'))


def export_tests(ctx):
    """Export: names, tags, editions, what is done already, a full card and a stop."""
    expect = ctx.expect
    m = ExportM()
    cov = COVER_ID % 7
    m.fs[cover_file(cov)] = b'\xff\xd8JPEG\xff\xd9'
    m.fs['/mnt/mmc/.m1plus/tidal/lyrics/11.lrc'] = b'[00:01.00]Hi\n'
    m.download('11', 'Hells Bells?', 'AC/DC', 'Back: Black', 'A', 1, cover=cov)
    m.download('12', 'Shoot', 'AC/DC', 'Back: Black', 'A', 2)
    m.download('21', 'Hells Bells?', 'AC/DC', 'Back: Black', 'B', 1)   # another edition, with the same names
    m.download('31', 'One', 'Ann', 'Mix', 'C', 1)
    m.download('32', 'Two', 'Bob', 'Mix', 'C', 2, disc=2)
    before = dict(m.fs)
    expect(m.export() == 0, 'the export starts')
    got = m.out()
    ann = [g for g in got if '/Mix/' in g]
    ac = [g for g in got if g.startswith('AC_DC/')]
    expect(ann == ['Various Artists/Mix/1-01 One.flac', 'Various Artists/Mix/2-02 Two.flac'], f'a compilation is one folder, its discs in the names ({ann})')
    dirs = {g.rsplit('/', 1)[0] for g in ac}
    expect(dirs == {'AC_DC/Back_ Black', 'AC_DC/Back_ Black (2)'} and len(ac) == 4 and not any('.part' in g for g in got), f'two editions have a folder each ({got})')
    song = [g for g in ac if g.endswith('.lrc')][0][:-4] + '.flac'
    tags, pic, types, audio = _flac_tags(m.fs['/mnt/mmc/TIDAL/' + song])
    expect(tags == {'TITLE': 'Hells Bells?', 'ARTIST': 'AC/DC', 'ALBUM': 'Back: Black', 'ALBUMARTIST': 'AC/DC', 'TRACKNUMBER': '1', 'DISCNUMBER': '1', 'DATE': '2020'}, f'the tags ({tags})')
    expect(types == [0, 4, 6] and pic == b'\xff\xd8JPEG\xff\xd9' and audio == _fake_flac(8192)[42:], f'STREAMINFO first, the cover, the sound as it was ({types}, {pic})')
    expect(all(m.fs.get(k) == v for k, v in before.items() if '/downloads/' in k), 'the downloads stay as they were')
    expect(sorted(m.scans) == sorted('/mnt/mmc/TIDAL/' + d for d in dirs | {'Various Artists/Mix'}), f'the library reads each folder once ({m.scans})')

    # Again: nothing is copied. A later track goes to its album's folder though its own artist would not.
    was, m.scans = dict(m.fs), []
    m.export()
    expect(m.fs == was and not m.scans, 'a second export copies nothing')
    m.download('33', 'Three', 'Cat', 'Mix', 'C', 3)
    m.export('C')
    expect([g for g in m.out() if g not in got] == ['Various Artists/Mix/1-03 Three.flac'], f'a later track joins its album ({m.out()})')

    # Downloaded again in another quality: the new file takes the old one's place
    m.call(PSYMS['tda_dl_remove'], a0=m.cstr('12'), count=BIG)
    m.call(PSYMS['tda_quality_set'], a0=3, count=BIG)
    m.download('12', 'Shoot', 'AC/DC', 'Back: Black', 'A', 2, data=_fake_flac(9000, 96000, 24), q=3)
    n = len(m.out()); m.export()
    shoot = [g for g in m.out() if 'Shoot' in g]
    expect(len(m.out()) == n and len(shoot) == 1 and len(_flac_tags(m.fs['/mnt/mmc/TIDAL/' + shoot[0]])[3]) == 9002, f'a better download replaces its file ({shoot})')

    # A full card, a failed write and a stop leave no half file
    for what in ('full', 'write', 'stop'):
        m = ExportM()
        m.download('11', 'One', 'Ann', 'Alb', 'A', 1)
        if what == 'full': m.free_mb = 20
        if what == 'write': m.fail.add(('rename', '/mnt/mmc/TIDAL/Ann/Alb/01 One.flac'))
        m.call(PSYMS['tdx_start'], a0=0, count=BIG)
        if what == 'stop': m.call(PSYMS['tdx_cancel'], count=BIG)
        _drain(m)
        state = m.call(PSYMS['m1_task_query'], a0=PSYMS['tdx'], a1=m.word(PSYMS['tdx'] + 16), a2=0, count=BIG)
        expect(m.out() == [] and (not m.scans or what == 'write') and '/mnt/mmc/.m1plus/tidal/downloads/11_q2.flac' in m.fs, f'{what}: nothing half done ({m.out()}, {state})')

    # The rows: Downloads' "..." card in both views, and a downloaded album's sheet through the source. All open the Export page
    for view in ('Tracks', 'Albums'):
        m = ExportM()
        card = lambda: (m.tap_at(O['NAV_VIEW_X'] + 23, 25), m.settle(), m.tick(20))
        m.download('11', 'One', 'Ann', 'Alb', 'A', 1)
        m.download('21', 'Two', 'Bob', 'Other', 'B', 1)
        m.call(PSYMS['songs_open_src'], a0=PSYMS['lib_td'], a1=LS_DOWNLOADED, a2=m.cstr('Downloads'), count=BIG); m.settle()
        card(); L.pick(m, view); m.settle(); card()
        words = L.menu(m)
        bottom = L.card_y(m, len(words) - 1) + 22
        m.thread = None
        L.pick(m, 'Export'); m.settle(); _export_looked(m)
        u = _export_ui(m)
        expect(words[-1] == 'Export' and bottom <= L.H - 8 and u['title'] == 'Export 2 tracks' and m.thread is None and not m.out(), f'{view}: Export is the last row, on the screen, and opens the page for every download ({words}, {bottom}, {u["title"]!r})')
        m.tap_at(160, 303); m.settle(); _drain(m); m.tick(3, us=260_000)
        expect(len(m.out()) == 2 and _export_ui(m)['title'] == 'Exported 2 tracks', f'{view}: its pill exports ({m.out()})')
        m.destroy()
    m = ExportM()
    m.fs['/mnt/data/m1plus/tidal-downloads-view'] = b'1g220\n'   # Albums: its "..." stays when there is nothing
    m.call(PSYMS['songs_open_src'], a0=PSYMS['lib_td'], a1=LS_DOWNLOADED, a2=m.cstr('Downloads'), count=BIG); m.settle()
    m.tap_at(O['NAV_VIEW_X'] + 23, 25); m.settle(); m.tick(20)
    expect('Albums' in L.menu(m) and 'Export' not in L.menu(m), f'no downloads, no Export ({L.menu(m)})')
    m.destroy()
    m = ExportM()
    m.download('11', 'One', 'Ann', 'Alb', 'A', 1)
    m.download('21', 'Two', 'Bob', 'Other', 'B', 1)
    m.call(PSYMS['songs_open_src'], a0=PSYMS['lib_td'], a1=LS_DOWNLOADED, a2=m.cstr('Downloads'), count=BIG); m.settle()
    m.tap_at(O['NAV_VIEW_X'] + 23, 25); m.settle(); L.pick(m, 'Albums'); m.settle()
    names = [m.read_cstr(m.word(m.call(PSYMS['lsg_album'], a0=i, count=BIG) + O['REC_ALBUM'])) for i in range(2)]
    m.thread = None
    m.call(PSYMS['lsg_src_dl_alb_act'], a0=names.index('Other'), a1=12, count=BIG); m.settle(); _export_looked(m)   # RMA_EXPORT
    u = _export_ui(m)
    expect(u['title'] == 'Export 1 track' and not m.out(), f"an album's sheet opens the page for that album ({names}, {u['title']!r})")
    m.tap_at(160, 303); m.settle(); _drain(m)
    expect(m.out() == ['Bob/Other/01 Two.flac'], f'and that album is exported ({m.out()})')
    m.destroy()

    # Exporting with a real cover JPEG seeds the 168px local cover cache without overwriting an existing cover
    buf = io.BytesIO()
    Image.new('RGB', (320, 320), (200, 40, 60)).save(buf, format='JPEG', quality=90)
    jpg320 = buf.getvalue()
    m = ExportM()
    cov = COVER_ID % 9
    m.fs[cover_file(cov)] = jpg320
    m.contents = {cover_file(cov): jpg320}
    m.download('41', 'Seed One', 'SeedArt', 'SeedAlb', 'SA', 1, cover=cov)
    m.download('42', 'Seed Two', 'KeepArt', 'KeepAlb', 'KB', 1, cover=cov)
    k_seed = album_key('SeedArt', 'SeedAlb')
    k_keep = album_key('KeepArt', 'KeepAlb')
    m.fs[art_file(k_seed) + '.bad'] = b'm1plus cover 1\nend\n'
    m.fs[art_file(k_keep)] = b'EXISTING_COVER'
    expect(m.export() == 0, 'cover-seed export starts')
    seeded = m.fs.get(art_file(k_seed), b'')
    expect(len(seeded) > 0 and Image.open(io.BytesIO(seeded)).size == (O['ART_SIZE'], O['ART_SIZE']),
           f'export seeds 168px local cover cache ({len(seeded)} bytes)')
    expect(art_file(k_seed) + '.bad' not in m.fs and art_file(k_seed) + '.tdx' not in m.fs,
           'export clears .bad marker and leaves no .tdx temp file')
    expect(m.fs.get(art_file(k_keep)) == b'EXISTING_COVER', 'existing cached cover is never overwritten')


def _export_ui(m):
    """What the Export page draws (lvc_update_data)."""
    item = m.alloc(128)
    m.u.mem_write(item, bytes(128))
    m.call(PSYMS['lvex_item'], a0=0, a1=item, count=BIG)
    return sibling('lvextra_pages')._lvup_ui(m, m.word(item + 48))


def _export_looked(m):
    """The Export page has looked up what is there already."""
    _drain(m); m.tick(3, us=60_000)


def export_page_tests(ctx):
    """The Export page (patch/lvtdexport.c): ready, running, cancel, every end and who tells it."""
    expect = ctx.expect
    DONE_TEXT = "Saved in the card's TIDAL folder."

    def machine(n=1):
        m = ExportM()
        for i in range(n):
            m.download(str(11 + i), f'Song {i}', 'Ann', 'Alb', 'A', i + 1)
        return m

    def open_page(m, album=None, look=True):
        m.thread = None
        r = m.call(PSYMS['lvtdx_open'], a0=m.cstr(album) if album else 0, count=BIG)
        m.settle()
        if look: _export_looked(m)
        return r

    def start(m):
        m.thread = None
        m.tap_at(160, 303); m.settle()
        return m.thread

    def finish(m):
        """The worker runs, the page looks, then the one-second timer: the toasts it said."""
        _drain(m); m.tick(3, us=260_000)
        m.call(PSYMS['tdx_tick'], a0=0, count=BIG)
        said = toasts(m)
        _export_looked(m)   # (after a cancel)
        return said

    # Ready: the count of all downloads, or of one album
    m = machine(12); m.download('99', 'Else', 'Bob', 'Other', 'B', 1)
    open_page(m)
    u = _export_ui(m)
    expect((u['glyph'], u['title'], u['pill'], u['popup']) == ('pod_es_download', 'Export 13 tracks', 'Export', 0)
           and u['text'] == "Songs are copied to the card's TIDAL folder, by artist and album." and m.thread is None,
           f'ready says where the songs go, and waits ({u})')
    m.destroy()
    open_page(m, 'A')
    expect(_export_ui(m)['title'] == 'Export 12 tracks', f'one album counts its own ({_export_ui(m)["title"]!r})')

    # Running: the popup and its numbers; the pill under it is gone; done
    expect(start(m) is not None, 'the pill starts the export')
    u = _export_ui(m)
    expect((u['popup'], u['pop_title'], u['pop_count'], u['pct'], u['cancelling'], u['pop_cancel'])
           == (1, 'Exporting…', '0 / 12', 0, 0, 'Cancel'), f'the popup ({u})')
    expect(m.word(PSYMS['tdx'] + 44) == 12, 'tdx.total is where the test writes beside it')
    m.setword(PSYMS['tdx'] + 40, 3); m.tick(3, us=260_000)
    u = _export_ui(m)
    expect((u['pop_count'], u['pct']) == ('3 / 12', 25), f'progress ({u["pop_count"]!r}, {u["pct"]})')
    m.setword(PSYMS['tdx'] + 40, 0)
    said = finish(m)
    u = _export_ui(m)
    expect((u['glyph'], u['title'], u['text'], u['pill'], u['popup']) == ('pod_es_check', 'Exported 12 tracks', DONE_TEXT, 'Done', 0),
           f'done says where they are ({u})')
    expect(not said and len(m.out()) == 12, f'no toast while the page is in front ({said})')
    calls = m.tap_at(160, 303)
    expect('navigator_back' in [c[0] for c in calls], f'Done goes back ({[c[0] for c in calls][:20]})')
    m.destroy()

    # What is there already is told before the export. While that is looked up the page only waits
    open_page(m, 'A', look=False)
    u = _export_ui(m); th = m.thread
    m.tap_at(160, 303); m.settle()
    expect((u['glyph'], u['title'], u['pill'], u['checking'], u['popup']) == (None, 'Checking…', None, 1, 0) and th and m.thread == th, f'the page looks first ({u})')
    _export_looked(m)
    u = _export_ui(m)
    expect((u['title'], u['text'], u['pill'], u['checking']) == ('Already exported', DONE_TEXT, 'Done', 0), f'nothing to copy ({u})')
    calls = m.tap_at(160, 303)
    expect('navigator_back' in [c[0] for c in calls] and len(m.out()) == 12, 'and Done goes back')
    m.destroy()
    open_page(m)
    u = _export_ui(m)
    expect((u['title'], u['text'], u['pill']) == ('Export 1 track', "12 already in the card's TIDAL folder.", 'Export'), f'a part of them is there ({u})')
    start(m); finish(m)
    expect(_export_ui(m)['title'] == 'Exported 1 track' and len(m.out()) == 13, f'the rest is exported ({_export_ui(m)["title"]!r})')
    m.destroy()

    # The page says what the export then does: two songs, exported once, and a change to the first
    SONG, IDX, TD = '/mnt/mmc/TIDAL/Ann/Alb/01 Song 0.flac', '/mnt/mmc/.m1plus/tidal/exported.idx', '/mnt/mmc/.m1plus/tidal/'
    cov = COVER_ID % 7
    def again(m):
        m.call(PSYMS['tda_dl_remove'], a0=m.cstr('11'), count=BIG); m.call(PSYMS['tda_quality_set'], a0=3, count=BIG)
        m.download('11', 'Song 0', 'Ann', 'Alb', 'A', 1, data=_fake_flac(9000, 96000, 24), q=3)
    def set_(m, path, data): m.fs[path] = data
    for what, change, want in (
            ('removed', lambda m: m.fs.pop(SONG), ('Export 1 track', 'Exported 1 track')),
            ('edited', lambda m: set_(m, SONG, b'mine'), ('Already exported', None)),
            ('another quality', again, ('Export 1 track', 'Exported 1 track')),
            ('late lyrics', lambda m: set_(m, TD + 'lyrics/11.lrc', b'[00:01.00]Hi\n'), ('Export 1 track', 'Exported 1 track')),
            ('late cover', lambda m: set_(m, cover_file(cov), b'\xff\xd8JPEG\xff\xd9'), ('Export 1 track', 'Exported 1 track')),
            ('edited, late cover', lambda m: (set_(m, SONG, b'mine'), set_(m, cover_file(cov), b'\xff\xd8JPEG\xff\xd9')), ('Already exported', None)),
            ('folder not read yet', lambda m: set_(m, TD + 'export.scan', SONG.rsplit('/', 1)[0].encode()), ('Export 2 tracks', 'Already exported')),
            ('no index', lambda m: m.fail.add(('open', IDX)), ('Export 2 tracks', 'Export failed'))):
        m = ExportM()
        m.download('11', 'Song 0', 'Ann', 'Alb', 'A', 1, cover=cov); m.download('12', 'Song 1', 'Ann', 'Alb', 'A', 2)
        m.export(); change(m); was = dict(m.fs)
        open_page(m)
        u = _export_ui(m)
        expect(u['title'] == want[0] and m.fs == was, f'{what}: {want[0]!r} ({u["title"]!r})')
        if want[1]:
            start(m); finish(m)
            expect(_export_ui(m)['title'] == want[1], f'{what}: then {want[1]!r} ({_export_ui(m)["title"]!r})')
        m.destroy()

    # Left, or asked for another album, while it looks: that look-up ends first, and its counts are not shown
    for left in (True, False):
        m = machine(2); m.download('99', 'Else', 'Bob', 'Other', 'B', 1)
        open_page(m, look=False); th = m.thread
        if left: m.destroy()
        m.call(PSYMS['lvtdx_open'], a0=m.cstr('B'), count=BIG); m.settle()
        expect(m.thread == th and _export_ui(m)['checking'] == 1, f'left {left}: one look-up at a time')
        _drain(m); m.tick(3, us=60_000)
        expect(m.thread is not None and _export_ui(m)['checking'] == 1, f'left {left}: then the one for the album')
        _export_looked(m)
        expect(_export_ui(m)['title'] == 'Export 1 track', f'left {left}: its own count ({_export_ui(m)["title"]!r})')
        m.destroy()

    # A download that comes while another window is in front is counted
    m = machine(1); open_page(m)
    m.top_main = 0x20001000; m.tick(2)
    m.download('12', 'Song 1', 'Ann', 'Alb', 'A', 2); m.top_main = L.WIN
    m.call(PSYMS['lvex_front'], count=BIG); _export_looked(m)
    expect(_export_ui(m)['title'] == 'Export 2 tracks', f'counted anew ({_export_ui(m)["title"]!r})')
    m.destroy()

    # A download whose file was replaced (Wi-Fi Transfer) is only looked at: nothing is removed before the pill is tapped
    m = machine(2); dl = [k for k in m.fs if '/downloads/11_' in k][0]
    m.fs[dl] = _fake_flac(9000); m.fs[TD + 'lyrics/11.lrc'] = b'[00:01.00]Hi\n'; was = dict(m.fs)
    open_page(m)
    expect(m.fs == was and _export_ui(m)['title'] == 'Export 2 tracks', f'the look-up removes nothing ({sorted(set(was) ^ set(m.fs))}, {_export_ui(m)["title"]!r})')
    m.destroy()

    # A download that comes while the page is in front: the page follows without a spinner, and is not tapped past
    m = machine(1); open_page(m)
    m.download('12', 'Song 1', 'Ann', 'Alb', 'A', 2); m.thread = None
    start(m)
    expect(not m.call(PSYMS['tdx_running'], a0=0, a1=0, count=BIG), 'the pill does not export more than it says')
    _export_looked(m)
    expect(_export_ui(m)['title'] == 'Export 2 tracks' and not m.out(), f'it says so first ({_export_ui(m)["title"]!r}, {m.out()})')
    m.download('13', 'Song 2', 'Ann', 'Alb', 'A', 3); m.thread = None
    m.tick(3, us=260_000); u = _export_ui(m)
    expect(m.thread and (u['title'], u['checking']) == ('Export 2 tracks', 0), f'looked up behind the page ({u})')
    th = m.thread; m.tap_at(160, 303); m.settle()
    expect(m.thread == th and _export_ui(m)['checking'] == 1, 'a tap meanwhile waits for it')
    _export_looked(m)
    expect(_export_ui(m)['title'] == 'Export 3 tracks', f'then the new count ({_export_ui(m)["title"]!r})')
    start(m); finish(m)
    expect(len(m.out()) == 3, f'which is what is exported ({m.out()})')
    m.destroy()
    open_page(m)
    expect(_export_ui(m)['title'] == 'Already exported', 'all there')
    m.download('14', 'Song 3', 'Ann', 'Alb', 'A', 4); m.thread = None
    m.tick(3, us=260_000); _export_looked(m); u = _export_ui(m)
    expect((u['title'], u['pill']) == ('Export 1 track', 'Export'), f'until another comes ({u})')
    m.call(PSYMS['tda_dl_remove'], a0=m.cstr('14'), count=BIG); m.thread = None
    m.tick(3, us=260_000); _export_looked(m)
    expect(_export_ui(m)['title'] == 'Already exported', f'or goes again ({_export_ui(m)["title"]!r})')
    gen = m.call(PSYMS['tda_dl_done_gen'], count=BIG)
    m.call(PSYMS['td_dl_bump'], count=BIG); m.thread = None; m.tick(3, us=260_000)
    expect(m.thread is None and m.call(PSYMS['tda_dl_done_gen'], count=BIG) == gen, "a transfer's progress looks nothing up")
    m.destroy()

    # Over the Downloads page, a pull from the left edge takes the page away, but not while it exports
    class Panel(ExportM): report, pull = L.LVS.report, L.LVS.pull   # the panel's own events, which the pull needs
    m = Panel(); m.fs[L.PANEL], m.fs[L.SYNC] = b'', b'1\n'
    for i in range(2): m.download(str(11 + i), f'Song {i}', 'Ann', 'Alb', 'A', i + 1)
    m.call(PSYMS['songs_open_src'], a0=PSYMS['lib_td'], a1=LS_DOWNLOADED, a2=m.cstr('Downloads'), count=BIG); m.settle()
    over = m.windows['m1plus_lvgl'] = L.WIN + 0x1000; m.thread = None   # a window of its own, as on the player
    m.call(PSYMS['lvtdx_open'], a0=0, count=BIG); m.top_main = over; m.settle(); _export_looked(m); m.thread = None
    m.pull([160, 160], 60, y=303); m.settle(); th = m.thread   # the pill
    gone = ('navigator_back',) in m.pull([6, 60, 120, 200], 60); u = _export_ui(m)
    expect(not gone and (u['popup'], u['cancelling'], u['pop_count']) == (1, 0, '0 / 2'), f'the pull leaves the export alone ({gone}, {u})')
    m.thread = th; finish(m); m.settle()
    expect(_export_ui(m)['title'] == 'Exported 2 tracks', f'which goes on ({_export_ui(m)["title"]!r})')
    expect(('navigator_back',) in m.pull([6, 60, 120, 200], 60), 'once it is over the pull takes the page away')

    # Left at once by Done: the end was shown, and no toast repeats it
    m = machine(); open_page(m); start(m)
    _drain(m); m.tick(3, us=260_000)
    shown = _export_ui(m)['title']; m.tap_at(160, 303); m.settle(); m.destroy()
    m.call(PSYMS['tdx_tick'], a0=0, count=BIG)
    expect(shown == 'Exported 1 track' and not toasts(m), f'the end is told once ({shown!r}, {toasts(m)})')
    m.thread = None; m.fs.pop(SONG); m.export(); m.call(PSYMS['tdx_tick'], a0=0, count=BIG)
    expect(toasts(m) == ['Exported 1 track'], f'the next one, with no page, is ({toasts(m)})')

    # Cancel and Back during the run: back to Ready, the page stays
    for what, (x, y) in (('Cancel', (160, 284)), ('Back', (30, 25))):
        m = machine(2); open_page(m); start(m)
        calls = m.tap_at(x, y); m.tick(3)
        u = _export_ui(m)
        expect((u['popup'], u['cancelling'], u['pop_count']) == (1, 1, 'Cancelling…') and 'navigator_back' not in [c[0] for c in calls],
               f'{what} cancels and stays ({u})')
        said = finish(m)
        u = _export_ui(m)
        expect((u['popup'], u['title'], u['pill']) == (0, 'Export 2 tracks', 'Export') and not m.out() and not said,
               f'{what}: ready again ({u["title"]!r}, {m.out()}, {said})')
        start(m); finish(m)
        expect(len(m.out()) == 2 and _export_ui(m)['title'] == 'Exported 2 tracks', f'{what}: then it exports ({m.out()})')
        m.destroy()

    # Card full, and failed: Try Again
    for what, glyph, title, text in (('full', 'pod_es_card', 'Card is full', 'Free up some space and try again.'),
                                     ('write', 'pod_es_info', 'Export failed', 'Some songs could not be copied.')):
        m = machine()
        if what == 'full': m.free_mb = 20
        else: m.fail.add(('rename', '/mnt/mmc/TIDAL/Ann/Alb/01 Song 0.flac'))
        open_page(m); start(m); said = finish(m)
        u = _export_ui(m)
        expect((u['glyph'], u['title'], u['text'], u['pill'], u['popup']) == (glyph, title, text, 'Try Again', 0) and not said,
               f'{what} ({u}, {said})')
        m.free_mb = 1024; m.fail.clear()
        expect(start(m) is not None, f'{what}: Try Again starts')
        finish(m)
        expect(_export_ui(m)['title'] == 'Exported 1 track' and len(m.out()) == 1, f'{what}: and exports ({m.out()})')
        m.destroy()

    # Another window in front: the toast tells, and the page shows the end when it is back
    m = machine(); open_page(m); start(m)
    m.top_main = 0x20001000; m.tick(2)
    said = finish(m)
    expect(said == ['Exported 1 track'], f'a toast when the page is not in front ({said})')
    m.top_main = L.WIN; m.tick(3, us=260_000)
    expect(_export_ui(m)['title'] == 'Exported 1 track', f'and the page shows it ({_export_ui(m)["title"]!r})')
    m.destroy()

    # Opened while an export runs: shown running
    m = machine(2); m.thread = None
    m.call(PSYMS['tdx_start'], a0=0, count=BIG); th = m.thread
    open_page(m, 'A')
    u = _export_ui(m)
    expect((u['popup'], u['pop_count']) == (1, '0 / 2'), f'a running export is shown ({u})')
    m.thread = th; finish(m)
    expect(_export_ui(m)['title'] == 'Exported 2 tracks', 'and its end')
    m.destroy()

    # The open page asked for an album while it exports everything: the end is shown, not the album's start
    m = machine(2); m.download('99', 'Else', 'Bob', 'Other', 'B', 1)
    open_page(m); th = start(m)
    m.call(PSYMS['lvtdx_open'], a0=m.cstr('B'), count=BIG); m.settle()
    m.thread = th; finish(m)
    expect(_export_ui(m)['title'] == 'Exported 3 tracks', f"the running export's end is shown ({_export_ui(m)['title']!r})")
    m.destroy()

    # No card: a toast, no page
    m = machine(); m.card_mounted = False
    m.thread = None
    r = m.call(PSYMS['lvtdx_open'], a0=0, count=BIG)
    expect(r != 0 and toasts(m) == ['Export failed'], f'no card, no page but a toast ({r}, {toasts(m)})')


def export_again_tests(ctx):
    """Export over what is there: the user's own files, unreadable downloads, a cut-off index, late covers and lyrics."""
    expect = ctx.expect
    OUT, IDX, DL = '/mnt/mmc/TIDAL/Ann/Alb/', '/mnt/mmc/.m1plus/tidal/exported.idx', '/mnt/mmc/.m1plus/tidal/downloads/'
    said = []
    def machine():
        m = ExportM()
        orig = m._hook
        def hook(u, address, size, ud):
            if address != PSYMS['pod_toast']: return orig(u, address, size, ud)
            said.append(m.read_cstr(u.reg_read(UC_MIPS_REG_A0)))
            u.reg_write(UC_MIPS_REG_PC, u.reg_read(UC_MIPS_REG_RA))
        m._hook = hook
        m.handlers[PSYMS['pod_toast']] = 'export_toast'
        return m
    def export(m):
        """The toast at the end of an export."""
        del said[:]
        m.export(); m.call(PSYMS['tdx_tick'], a0=0, count=BIG)
        return said[-1] if said else ''
    def better(m, *a, size=9000):
        m.call(PSYMS['tda_dl_remove'], a0=m.cstr(a[0]), count=BIG)
        m.call(PSYMS['tda_quality_set'], a0=3, count=BIG)
        m.download(*a, data=_fake_flac(size, 96000, 24), q=3)
    one = ('11', 'One', 'Ann', 'Alb', 'A', 1)

    # A file of the user's with the export's name: never written over, by the first export or a later one
    m = machine(); m.download(*one)
    m.fs[OUT + '01 One.flac'] = b'mine'
    export(m)
    expect(m.fs[OUT + '01 One.flac'] == b'mine' and m.fs.get(OUT + '01 One (2).flac', b'')[:4] == b'fLaC', f'the export takes another name ({m.out()})')
    better(m, *one); export(m)
    expect(m.fs[OUT + '01 One.flac'] == b'mine' and len(m.out()) == 2 and len(_flac_tags(m.fs[OUT + '01 One (2).flac'])[3]) == 9002, f'a better download replaces only our file ({m.out()})')
    # An exported file the user changed since is theirs too
    m = machine(); m.download(*one); export(m)
    m.fs[OUT + '01 One.flac'] += b'edited'; edited = m.fs[OUT + '01 One.flac']
    expect(export(m) == 'Already exported' and m.fs[OUT + '01 One.flac'] == edited and len(m.out()) == 1, 'an edited file is not exported twice')
    better(m, *one); export(m)
    expect(m.fs[OUT + '01 One.flac'] == edited and OUT + '01 One (2).flac' in m.fs, f'nor written over ({m.out()})')
    # Nor is one of the same size, by a better download or for a cover that came late
    for late in (False, True):
        cov = COVER_ID % 7 if late else ''
        m = machine(); m.download(*one, cover=cov); export(m)
        m.fs[OUT + '01 One.flac'] = edited = m.fs[OUT + '01 One.flac'].replace(b'TITLE=One', b'TITLE=Uno')
        if late: m.fs[cover_file(cov)] = b'\xff\xd8JPEG\xff\xd9'
        else: better(m, *one)
        export(m)
        expect(b'TITLE=Uno' in edited and m.fs[OUT + '01 One.flac'] == edited and len(m.out()) == 2 - late, f'late cover {late}: an edit of the same size stays ({m.out()})')
        m = machine(); m.download(*one, cover=cov); export(m)
        if late: m.fs[cover_file(cov)] = b'\xff\xd8JPEG\xff\xd9'
        else: better(m, *one)
        m.fail.add(('read', OUT + '01 One.flac')); was = m.fs[OUT + '01 One.flac']
        expect(export(m) == 'Export failed' and m.fs[OUT + '01 One.flac'] is was and len(m.out()) == 1, f'late cover {late}: so does one that cannot be compared ({said}, {m.out()})')
    m = machine(); m.download(*one); export(m); m.download('12', 'Two', 'Ann', 'Alb', 'A', 2); m.download('13', 'Three', 'Ann', 'Alb', 'A', 3); better(m, *one)   # (the newest download is exported first)
    m.fail.add(('read', OUT + '01 One.flac'))
    expect(export(m) == 'Export failed' and len(m.out()) == 3, f'the other songs are exported all the same ({said}, {m.out()})')
    # Files of the user's with a temporary file's name, by a whole export and by one that fails
    m = machine(); m.download(*one)
    m.fs['/mnt/mmc/.m1plus/tidal/lyrics/11.lrc'] = b'[00:01.00]Hi\n'
    mine = {OUT + n: b'mine' for n in ('01 One.flac.part', '01 One.lrc.tmp', '01 One.lrc.part', '01 One.flac.tmp')}
    m.fs.update(mine); m.fail.add(('rename', OUT + '01 One.flac')); export(m); m.fail.clear()
    expect({k: m.fs.get(k) for k in mine} == mine, f'a failed export leaves them ({m.out()})')
    expect(export(m) == 'Exported 1 track' and {k: m.fs.get(k) for k in mine} == mine and len(m.out()) == 6 and '/mnt/mmc/.m1plus/tidal/export.part' not in m.fs, f'so does a whole one ({m.out()})')
    # Nor is one the user puts there while the song is copied (Wi-Fi Transfer), be it a new name, an upload that has just
    # begun, or an exported file changed at that moment; nor is an old file of another format removed then
    NEW, song = '/mnt/mmc/.m1plus/tidal/export.part', OUT + '01 One.flac'
    def during(m, path, act):
        def on(p):
            if p == path: m.on_fsync = None; act()
        m.on_fsync = on
    for mine in (b'mine', b''):
        m = machine(); m.download(*one)
        during(m, NEW, lambda: m.fs.__setitem__(song, mine))
        expect(export(m) == 'Exported 1 track' and m.fs[song] == mine and m.fs.get(OUT + '01 One (2).flac', b'')[:4] == b'fLaC' and NEW not in m.fs, f'{mine}: a file that came during the copy stays ({said}, {m.out()})')
        expect(export(m) == 'Already exported' and len(m.out()) == 2, f'and the export knows its own ({said}, {m.out()})')
    m = machine(); m.download(*one); export(m); better(m, *one)
    during(m, NEW, lambda: m.fs.__setitem__(song, m.fs[song].replace(b'TITLE=One', b'TITLE=Uno')))
    export(m)
    expect(b'TITLE=Uno' in m.fs[song] and OUT + '01 One (2).flac' in m.fs, f'an edit made during the copy stays ({m.out()})')
    for how in ('time', 'inode'):   # (a card's times are two seconds apart)
        m = machine(); m.download(*one); export(m); better(m, *one)
        m.db = dict(m.db); m.db[song] = [1, 0, len(m.fs[song])]
        def hook(u, address, size, ud, m=m, orig=m._hook, how=how):   # changed behind the comparison, which has read those bytes already
            hit = m.handlers.get(address) == 'read' and m.fds[u.reg_read(UC_MIPS_REG_A0)][0] == song and b'TITLE=One' in m.fs[song]
            orig(u, address, size, ud)
            if not hit: return
            m.fs[song] = m.fs[song].replace(b'TITLE=One', b'TITLE=Uno')
            if how == 'time': m.db[song] = [2, 0, len(m.fs[song])]
            else: m.ino[song] = 2
        m._hook = hook; export(m)
        expect(b'TITLE=Uno' in m.fs[song], f'{how}: so does one made during the comparison ({m.out()})')
    m = machine(); m.download(*one); export(m); better(m, *one); m.no_stat.add(song); was = m.fs[song]
    expect(export(m) == 'Export failed' and m.fs[song] is was and len(m.out()) == 1, f'so does a file whose state cannot be told ({said}, {m.out()})')
    m = machine(); m.download(*one)
    m.fs['/mnt/mmc/.m1plus/tidal/lyrics/11.lrc'] = b'[00:01.00]Hi\n'
    during(m, NEW + '.tmp', lambda: m.fs.__setitem__(OUT + '01 One.lrc', b'mine'))
    export(m)
    expect(m.fs[OUT + '01 One.lrc'] == b'mine' and NEW not in m.fs, f'so do lyrics ({m.out()})')

    # From AAC to FLAC: the old file goes, now or by a later export, unless it was changed
    def aac():
        m = machine(); m.call(PSYMS['tda_quality_set'], a0=1, count=BIG)
        m.download(*one, data=_mp4_box(b'ftyp', b'M4A \0\0\0\0') + _mp4_box(b'moov', _mp4_box(b'mvhd', bytes(100))) + _mp4_box(b'mdat', bytes(9000)), ext='m4a', q=1)
        export(m); expect(m.out() == ['Ann/Alb/01 One.m4a'], f'the AAC file ({m.out()})')
        better(m, *one)
        return m
    old = OUT + '01 One.m4a'
    m = aac(); m.fail.add(('unlink', old))
    expect([export(m), export(m)] == ['Export failed'] * 2 and len(m.out()) == 2, f'a file that cannot be removed is told ({said}, {m.out()})')
    m.fail.clear(); m.scans = []; new = m.fs[song]; export(m)
    expect(m.out() == ['Ann/Alb/01 One.flac'] and m.fs[song] is new and m.scans == [OUT[:-1]] and export(m) == 'Already exported', f'then it is removed, and the library told ({said}, {m.out()}, {m.scans})')
    # It stays when the new file is no longer ours, or cannot be read: it may be the only copy
    for how in ('other', 'same size', 'read'):
        m = aac(); m.fail.add(('unlink', old)); export(m); m.fail.clear(); kept = m.fs[old]
        if how == 'read': m.fail.add(('read', song))
        else: m.fs[song] = b'mine' if how == 'other' else m.fs[song][:-1] + b'x'
        told = export(m)
        expect(m.fs.get(old) is kept and told == ('Export failed' if how == 'read' else 'Already exported'), f'{how}: the old file stays ({told}, {m.out()})')
    m = aac(); during(m, NEW, lambda: m.fs.__setitem__(old, m.fs[old][:-1] + b'x')); export(m)
    expect(m.fs.get(old, b'')[-1:] == b'x' and song in m.fs and export(m) == 'Already exported' and old in m.fs, f'an edit made during the copy keeps the old file ({m.out()})')
    # Either file replaced after it was compared, while the folder is noted for the library: nothing is removed
    for which, mine in ((old, None), (song, None), (old, b'mine'), (song, b'mine')):
        m = aac(); m.fail.add(('unlink', old)); export(m); m.fail.clear()
        kept, new = m.fs[old], mine or m.fs[which][:-1] + b'x'
        during(m, '/mnt/mmc/.m1plus/tidal/export.scan.tmp', lambda: m.fs.__setitem__(which, new))
        told = export(m)
        expect(m.on_fsync is None and m.fs.get(which) == new and old in m.fs and told == 'Already exported', f'{which}: a file replaced at the last moment stays ({told}, {m.out()})')
    # Power lost before the library has read the folder: the next export has it read, once
    SCAN = '/mnt/mmc/.m1plus/tidal/export.scan'
    for what in ('new', 'removed'):
        m = machine() if what == 'new' else aac()
        if what == 'new': m.download(*one)
        else: m.fail.add(('unlink', old)); export(m); m.fail.clear()
        shot = {}
        def hook(u, address, size, ud, m=m, orig=m._hook):
            if m.handlers.get(address) == 'scanSpecFolder' and not shot: shot.update(m.fs)
            return orig(u, address, size, ud)
        m._hook = hook; export(m)
        m.fs.clear(); m.fs.update(shot); m.scans = []
        expect(export(m) == 'Already exported' and m.scans == [OUT[:-1]] and SCAN not in m.fs, f'{what}: the folder is read after all ({said}, {m.scans})')
        export(m)
        expect(m.scans == [OUT[:-1]] and m.out() == ['Ann/Alb/01 One.flac'], f'{what}: and not again ({m.scans}, {m.out()})')
    for bad in (b'', b'/mnt/mmc/Music', b'/mnt/mmc/TIDAL/../Music', b'x' * 400):
        m.fs[SCAN], m.scans = bad, []
        expect(export(m) == 'Already exported' and not m.scans, f'{bad[:30]}: no folder of the export ({said}, {m.scans})')
    m = machine(); m.download(*one); m.fail.add(('rename', SCAN))
    expect(export(m) == 'Export failed' and not m.out(), f'a folder that cannot be noted does not change ({said}, {m.out()})')
    # A name the card cannot tell about is not taken
    m = machine(); m.download(*one)
    m.fs[OUT + '01 One.flac'] = b'mine'; m.fail.add(('open', OUT + '01 One.flac'))
    export(m)
    expect(m.fs[OUT + '01 One.flac'] == b'mine', 'an unreadable file is not written over')

    # A download that cannot be read is a failure; it is exported when the card reads again
    m = machine(); m.download(*one)
    m.fail.add(('open', DL + '11_q2.flac'))
    expect(export(m) == 'Export failed' and not m.out(), f'a read error is told ({said})')
    m.fail.clear()
    expect(export(m) == 'Exported 1 track' and export(m) == 'Already exported', f'then it is exported ({said})')
    m = machine(); m.download(*one); m.fs[DL + '11_q2.flac'] = b'broken'
    expect(export(m) == 'Export failed' and not m.out(), f'so is a damaged one ({said})')

    # A line cut off by a power loss goes before the next is added
    m = machine(); m.download(*one); m.download('12', 'Two', 'Ann', 'Alb', 'A', 2); export(m)
    whole = m.fs[IDX]
    first = whole[:whole.index(b'\n') + 1]
    lost = whole[whole.rindex(b'/') + 1:-1].decode()   # the file of the last line
    for tail in (whole[len(first):-1], whole[len(first):-9], b'\0' * 40):
        m.fs[IDX] = first + tail
        m.fs.pop(OUT + lost, None); export(m)
        got = m.fs[IDX].splitlines(True)
        expect(set(got) <= set(whole.splitlines(True)) and got[-2:] == whole.splitlines(True)[-2:] and export(m) == 'Already exported' and len(m.out()) == 2, f'the index is whole again ({m.fs[IDX]})')
    # A rename that did not happen: the old file is still known as ours and replaced the next time
    m = machine(); m.download(*one); export(m); better(m, *one)
    m.fail.add(('rename', OUT + '01 One.flac'))
    expect(export(m) == 'Export failed' and m.out() == ['Ann/Alb/01 One.flac'], f'the old file stays ({m.out()})')
    m.fail.clear()
    expect(export(m) == 'Exported 1 track' and m.out() == ['Ann/Alb/01 One.flac'] and len(_flac_tags(m.fs[OUT + '01 One.flac'])[3]) == 9002, f'then it is replaced ({m.out()})')
    # The same with a new file of the old one's size, which only the bytes tell apart
    m = machine(); m.download(*one); export(m); better(m, *one, size=8192)
    old, size = m.fs[OUT + '01 One.flac'], lambda: len(m.fs[OUT + '01 One.flac'])
    m.fail.add(('rename', OUT + '01 One.flac'))
    expect(export(m) == 'Export failed' and m.fs[OUT + '01 One.flac'] is old, f'the old file stays ({said})')
    m.fail.clear(); n = size()
    expect(export(m) == 'Exported 1 track' and m.fs[OUT + '01 One.flac'] != old and size() == n and export(m) == 'Already exported', f'then it is replaced ({said}, {m.out()})')
    # Power lost between the name and the line that tells it: the file is known by its bytes, as is one with a name not yet safe
    m = machine(); m.download(*one); export(m)
    lines = m.fs[IDX].splitlines(True)
    expect([l.split(b'\t')[5] for l in lines] == [b'0', b'1'], f'a line before the name and one after ({lines})')
    m.fs[IDX] = lines[0]
    expect(export(m) == 'Already exported' and m.out() == ['Ann/Alb/01 One.flac'], f'it is not exported twice ({m.out()})')
    m = machine(); m.download(*one); m.fail.add(('fsync', OUT[:-1])); export(m)
    expect(m.fs[IDX] == lines[0], f'a name the card may lose is not told as given ({m.fs[IDX]})')
    # An index that cannot be opened, once, is not an empty one
    m = machine(); m.download(*one); export(m); index = m.fs[IDX]; m.fail.add(('open', IDX))
    def hook(u, address, size, ud, m=m, orig=m._hook, lost=[1]):
        name = m.handlers.get(address)
        hit = name in ('open', 'access') and m.read_cstr(u.reg_read(UC_MIPS_REG_A0)) == IDX
        orig(u, address, size, ud)
        if hit and lost and name == 'access': u.reg_write(UC_MIPS_REG_V0, 0xffffffff); lost.clear()   # (it fails as open() did)
        if hit and name == 'open': m.fail.clear()
    m._hook = hook
    expect(export(m) == 'Export failed' and m.fs[IDX] == index and len(m.out()) == 1, f'no index, no export ({said}, {m.out()})')
    # A line that cannot be written leaves no file nobody knows
    m = machine(); m.download(*one); m.fail.add(('write', IDX))
    expect(export(m) == 'Export failed' and not m.out(), f'no line, no file ({m.out()})')

    # The cover and the lyrics came after the export
    m = machine(); cov = COVER_ID % 7
    m.download(*one, cover=cov); export(m)
    expect(_flac_tags(m.fs[OUT + '01 One.flac'])[1] is None and len(m.out()) == 1, 'neither is there yet')
    m.fs['/mnt/mmc/.m1plus/tidal/lyrics/11.lrc'] = b'[00:01.00]Hi\n'
    audio = m.fs[OUT + '01 One.flac']
    expect(export(m) == 'Exported 1 track' and m.fs.get(OUT + '01 One.lrc') == b'[00:01.00]Hi\n' and m.fs[OUT + '01 One.flac'] is audio, 'the lyrics are added, the song is not copied for them')
    m.fs[cover_file(cov)] = b'\xff\xd8JPEG\xff\xd9'
    export(m)
    expect(_flac_tags(m.fs[OUT + '01 One.flac'])[1] == b'\xff\xd8JPEG\xff\xd9' and len(m.out()) == 2, f'the cover is added ({m.out()})')
    expect(export(m) == 'Already exported', f'and that is all ({said})')

    # A cover that cannot be read: the song is exported once without it, and told each time until the cover can be added
    for fail in ('open', 'read'):
        m = machine(); m.download(*one, cover=cov); m.fs[cover_file(cov)] = b'\xff\xd8JPEG\xff\xd9'
        m.fail.add((fail, cover_file(cov)))
        first = export(m); song, index = m.fs[OUT + '01 One.flac'], m.fs[IDX]
        expect([first, export(m), export(m)] == ['Export failed'] * 3 and m.fs[OUT + '01 One.flac'] is song and m.fs[IDX] == index, f'{fail}: the cover is missing and it is told, nothing is copied again ({first}, {said})')
        m.fail.clear()
        expect(export(m) == 'Exported 1 track' and _flac_tags(m.fs[OUT + '01 One.flac'])[1] == b'\xff\xd8JPEG\xff\xd9' and export(m) == 'Already exported', f'{fail}: then it is there ({said})')

    # Lyrics that cannot be written are told each time, and added when they can be
    m = machine(); m.download(*one)
    m.fs['/mnt/mmc/.m1plus/tidal/lyrics/11.lrc'] = b'[00:01.00]Hi\n'
    m.fail.add(('rename', OUT + '01 One.lrc'))
    expect([export(m), export(m)] == ['Export failed'] * 2 and m.out() == ['Ann/Alb/01 One.flac'], f'the lyrics are missing and it is told ({said}, {m.out()})')
    m.fail.clear()
    expect(export(m) == 'Exported 1 track' and OUT + '01 One.lrc' in m.fs and export(m) == 'Already exported', f'then they are there ({said}, {m.out()})')

    # Downloads removed while they are exported: what is left is exported, and no failure is told
    for what in ('one', 'all'):
        m = machine(); m.download('12', 'Two', 'Ann', 'Alb', 'A', 2); m.download(*one)   # (the newest is exported first)
        def on(p):
            if not any(c[0] == 'open' and c[1] == DL + '11_q2.flac' for c in m.calls): return
            m.on_statfs = None
            if what == 'one': m.nested(PSYMS['tda_dl_remove'], m.cstr('11'))
            else: m.nested(PSYMS['tda_dl_clear'])
        m.on_statfs = on
        told = export(m)
        expect(m.on_statfs is None and (told, m.out()) == (('Exported 1 track', ['Ann/Alb/02 Two.flac']) if what == 'one' else ('Export cancelled', [])), f'{what} removed ({told}, {m.out()})')
    # Downloads of two albums in turns: each folder is read once
    m = machine()
    for k, (tid, alb) in enumerate((('11', 'A'), ('21', 'B'), ('12', 'A'), ('22', 'B'))):
        m.download(tid, f'T{tid}', 'Ann', f'Album {alb}', alb, k + 1)
    m.export()
    expect(sorted(m.scans) == ['/mnt/mmc/TIDAL/Ann/Album A', '/mnt/mmc/TIDAL/Ann/Album B'] and len(m.out()) == 4, f'the library reads an album once ({m.scans})')


def download_responsiveness_tests(ctx):
    """Album download keeps the UI responsive: quiet counters, smooth %, no 500 ms stat(dl.idx), card swap on list read,
    no lay_out on paint, batch UI enqueue, kept-cache protection, nice worker, buffered writes, and static Downloads row."""
    expect = ctx.expect

    # 1. Downloading a 256 KB FLAC: tda_gen / tda_gen_rows / lib_td.dl_rows stay flat during progress,
    #    tda_dl_gen updates smoothly past 88% to 100%, worker runs at nice 10, and writes are buffered.
    big_flac = _fake_flac(256 * 1024)
    log, dl_gens, pct_seen, gen_seen, rows_seen, dl_rows_seen, part_writes = [], set(), [], set(), set(), set(), []
    m = _dl_machine({'710': big_flac}, log)
    dl_rows_fn = m.word(PSYMS['lib_td'] + 64)
    pct_p, off_p = m.alloc(4), m.alloc(4)
    gen0 = m.call(PSYMS['tda_gen'], count=BIG)
    rows0 = m.call(PSYMS['tda_gen_rows'], count=BIG)
    def on_xfer(url, sent, total):
        gen_seen.add(m.nested(PSYMS['tda_gen']))
        rows_seen.add(m.nested(PSYMS['tda_gen_rows']))
        dl_rows_seen.add(m.nested(dl_rows_fn, PSYMS['lib_td'], 0))
        dl_gens.add(m.nested(PSYMS['tda_dl_gen']))
        m.nested(PSYMS['tda_download_row'], m.cstr('710'), pct_p, off_p)
        pct_seen.append(struct.unpack('<i', bytes(m.u.mem_read(pct_p, 4)))[0])
    def on_write(fd, _):
        p = m.fds.get(fd, [''])[0]
        if p.endswith('.part'):
            part_writes.append(m.u.reg_read(UC_MIPS_REG_A2))
    _hooked(m, 'write', on_write)
    m.curl_site = _dl_site({'710': big_flac}, log, lambda url, opts, r: {**r, 'chunk': 4096, 'xfer': on_xfer})
    m.call(PSYMS['tda_dl_add'], a0=_track(m, '710'), count=BIG)
    dl_rows1 = m.call(dl_rows_fn, a0=PSYMS['lib_td'], a1=0, count=BIG)
    _drain(m)
    expect(gen_seen == {gen0}, f'download progress does not move tda_gen ({gen_seen} vs {gen0})')
    expect(rows_seen == {rows0}, f'download progress and TD_J_DL do not move tda_gen_rows ({rows_seen} vs {rows0})')
    expect(dl_rows_seen == {dl_rows1}, f'download progress does not move lib_td.dl_rows ({dl_rows_seen} vs {dl_rows1})')
    expect(len(dl_gens) >= 50 and max(pct_seen) >= 99 and any(88 < p < 100 for p in pct_seen),
           f'tda_dl_gen updates smoothly past 88% ({len(dl_gens)} ticks, max={max(pct_seen) if pct_seen else None})')
    expect((4097, 0, 0, 10) in m.sys, f'td_worker lowers priority during downloads ({m.sys})')
    expect(len(part_writes) <= 4 and sum(part_writes) == len(big_flac)
           and m.fs.get(DL_ROOT + '/downloads/710_q2.flac') == big_flac,
           f'audio writes are buffered instead of 4 KB syscalls ({len(part_writes)} writes, sum={sum(part_writes)})')

    # 2. Steady-state tda_list_gen() does not stat(dl.idx) on every 500 ms poll, reloads after unmount+remount,
    #    and td_list() reloads a card swapped while no TIDAL list was polling.
    def make_card(tid):
        mc = LVTD(signed_in=True)
        mc.wifi = 0
        mc.call(PSYMS['tda_quality_set'], a0=2, count=BIG)
        mc.fs[f'{DL_ROOT}/cache/{tid}_q2.flac'] = _fake_flac()
        mc.call(PSYMS['tda_dl_add'], a0=_track(mc, tid), count=BIG)
        return {k: v for k, v in mc.fs.items() if '/tidal/dl' in k or '/tidal/downloads/' in k}
    card_a, card_b, card_c = make_card('720'), make_card('721'), make_card('722')
    m2 = LVTD(signed_in=True)
    m2.wifi = 0
    m2.stat_fs = (DL_ROOT + '/dl.idx',)
    m2.fs.update(card_a)
    m2.call(PSYMS['tda_quality_set'], a0=2, count=BIG)
    m2.call(PSYMS['tda_list_gen'], count=BIG)
    stats = []
    orig_h2 = m2._hook
    def stat_hook(u, address, size, ud):
        if m2.handlers.get(address) == '__xstat':
            p = m2.read_cstr(u.reg_read(UC_MIPS_REG_A1))
            if p.endswith('/dl.idx'):
                stats.append(p)
        return orig_h2(u, address, size, ud)
    m2._hook = stat_hook
    for _ in range(5):
        m2.call(PSYMS['tda_list_gen'], count=BIG)
    expect(not stats, f'steady-state tda_list_gen does not stat dl.idx on every poll ({stats})')
    p2, o2 = m2.alloc(4), m2.alloc(4)
    row_st = lambda tid: m2.call(PSYMS['tda_download_row'], a0=m2.cstr(tid), a1=p2, a2=o2, count=BIG)
    # Card removed -> swapped to B -> reinserted: tda_list_gen() reloads B
    m2.card_mounted = False
    m2.call(PSYMS['tda_list_gen'], count=BIG)
    for k in list(m2.fs):
        if '/tidal/dl' in k or '/tidal/downloads/' in k:
            del m2.fs[k]
    m2.fs.update(card_b)
    m2.card_mounted = True
    m2.call(PSYMS['tda_list_gen'], count=BIG)
    expect(row_st('720') == 0 and row_st('721') == 3,
           f'card remove + reinsert reloads dl.idx via tda_list_gen ({row_st("720")}, {row_st("721")})')
    # Card swapped to C while no poll saw unmount: reading a list (lib_td.list) catches it
    for k in list(m2.fs):
        if '/tidal/dl' in k or '/tidal/downloads/' in k:
            del m2.fs[k]
    m2.fs.update(card_c)
    list_fn = m2.word(PSYMS['lib_td'] + 4)
    q = m2.call(list_fn, a0=PSYMS['lib_td'], a1=2, a2=0, count=BIG)  # LS_SONGS = 2
    if q:
        m2.call(pod.FUNCTIONS['deque_destroy'][2], a0=q, count=BIG)
    expect(row_st('721') == 0 and row_st('722') == 3,
           f'td_list reloads dl.idx after silent card swap ({row_st("721")}, {row_st("722")})')

    # 3. LS_ACT_DOWNLOAD_ALL queues a whole album in RAM without opening cache/ or writing dl.idx on UI thread;
    #    worker promotes unkept cached track (731) without network, but leaves player-kept cache (732) intact.
    files = {tid: _fake_flac(8192) for tid in ('731', '732', '733', '734')}
    log3 = []
    m3 = _dl_machine(files, log3)
    m3.fs[f'{DL_ROOT}/cache/731_q2.flac'] = files['731']
    m3.fs[f'{DL_ROOT}/cache/732_q2.flac'] = files['732']
    recs = [_rec_at(m3, f'td://{tid}', rid=-0x20000000 - i, meta='t\t180\t\t1\t2\t0', title=f'S{i}')
            for i, tid in enumerate(('731', '732', '733', '734'), 1)]
    # Hand 732's cached file to the player via td_local_path before draining downloads
    out_p = m3.alloc(160)
    expect(m3.call(PSYMS['td_local_path'], a0=recs[1], a1=out_p, a2=160, count=BIG) == 1
           and m3.read_cstr(out_p) == f'{DL_ROOT}/cache/732_q2.flac',
           'td_local_path hands cached 732 to player and marks it kept')
    dq = m3.new_deque(recs)
    m3.calls.clear()
    rows_before = m3.call(PSYMS['tda_gen_rows'], count=BIG)
    act_fn = m3.word(PSYMS['lib_td'] + 28)
    rc = m3.call(act_fn, a0=PSYMS['lib_td'], a1=dq, a2=6, count=BIG)  # LS_ACT_DOWNLOAD_ALL = 6
    cache_opens = [c for c in m3.calls if c[0] == 'open' and '/tidal/cache/' in c[1]]
    idx_writes = [c for c in m3.calls if c[0] in ('rename', 'fsync') and '/tidal/dl' in c[1]]
    expect(rc == 0 and m3.call(PSYMS['tda_dl_queued'], count=BIG) == 4,
           f'LS_ACT_DOWNLOAD_ALL queues all 4 tracks ({rc}, queued={m3.call(PSYMS["tda_dl_queued"], count=BIG)})')
    expect(not cache_opens and not idx_writes,
           f'LS_ACT_DOWNLOAD_ALL does no cache open or dl.idx write on UI thread (opens={cache_opens}, writes={idx_writes})')
    expect(m3.call(PSYMS['tda_gen_rows'], count=BIG) == rows_before,
           'LS_ACT_DOWNLOAD_ALL does not bump tda_gen_rows')
    _drain(m3)
    asked = [e[1] for e in log3 if e[0] == 'info']
    expect('731' not in asked and sorted(asked) == ['732', '733', '734']
           and f'{DL_ROOT}/cache/732_q2.flac' in m3.fs
           and all(_dl_st(m3, t) == 3 for t in ('731', '732', '733', '734')),
           f'worker promotes unkept 731, keeps player 732 in cache/ and downloads it (asked={asked})')

    # 3b. Offline UI-thread promotion (single track + album batch) still promotes a track kept by the player.
    m3b = LVTD(signed_in=True)
    m3b.wifi = 0
    m3b.call(PSYMS['tda_quality_set'], a0=2, count=BIG)
    for tid in ('761', '762', '763', '764', '765', '766'):
        m3b.fs[f'{DL_ROOT}/cache/{tid}_q2.flac'] = _fake_flac(8192)
    r761 = _rec_at(m3b, 'td://761', rid=-0x20000101, meta='t\t180\t\t1\t2\t0', title='K1')
    out_p3b = m3b.alloc(160)
    expect(m3b.call(PSYMS['td_local_path'], a0=r761, a1=out_p3b, a2=160, count=BIG) == 1,
           'td_local_path marks cached 761 as kept before offline single-track download')
    expect(m3b.call(PSYMS['tda_dl_add'], a0=_track(m3b, '761'), count=BIG) == 0 and _dl_st(m3b, '761') == 3,
           'offline tda_dl_add promotes a player-kept cached track immediately')
    alb_recs = [_rec_at(m3b, f'td://{tid}', rid=-0x20000110 - i, meta='t\t180\t\t1\t2\t0', title=f'B{i}')
                for i, tid in enumerate(('764', '765', '766'), 1)]
    expect(m3b.call(PSYMS['td_local_path'], a0=alb_recs[0], a1=out_p3b, a2=160, count=BIG) == 1,
           'td_local_path marks first album track 764 as kept before offline album download')
    dq3b = m3b.new_deque(alb_recs)
    act_fn3b = m3b.word(PSYMS['lib_td'] + 28)
    rc3b = m3b.call(act_fn3b, a0=PSYMS['lib_td'], a1=dq3b, a2=6, count=BIG)
    expect(rc3b == 0 and all(_dl_st(m3b, t) == 3 for t in ('764', '765', '766')),
           f'offline LS_ACT_DOWNLOAD_ALL promotes all 3 cached tracks even when track 1 is kept ({rc3b}, {[ _dl_st(m3b, t) for t in ("764", "765", "766") ]})')

    # 4. Album page: LSRC_PAINT calls lvd_changed(0) (no lay_out) when a mark changes and skips lvd_changed when unchanged.
    m4 = LVTD(signed_in=True)
    m4.thread = None
    pa = O['PA_SIZE']
    m4.images['pc_atlas'] = (pa, pa, b'\xff' * (pa * pa * 4))
    m4.curl_site = lambda url, opts: {
        'code': 200,
        'body': json.dumps({'items': [
            {'id': 741, 'title': 'Song One', 'duration': 200, 'trackNumber': 1, 'volumeNumber': 1,
             'artist': {'id': 9, 'name': 'Art'}, 'album': {'id': 74, 'title': 'LP'}},
        ]}).encode(),
    } if '/albums/74/tracks' in url else {'code': 200, 'body': EMPTY_BODY}
    alb = _rec_at(m4, 'td://74', rid=-0x20000074, meta='a\t\t9\t1\t200\t0', title='LP', artist='Art')
    m4.call(PSYMS['album_open_src'], a0=PSYMS['lib_td'], a1=O['CLASS_ALBUMS'], a2=alb, count=BIG)
    arrive(m4); m4.settle()
    changed_args = []
    m4.u.hook_add(UC_HOOK_CODE, lambda u, address, size, ud: changed_args.append(u.reg_read(UC_MIPS_REG_A0)),
                  begin=PSYMS['lvd_changed'], end=PSYMS['lvd_changed'])
    # Queue track 741 -> LSRC_PAINT should update marks with lvd_changed(0), never lvd_changed(1)
    m4.call(PSYMS['tda_dl_add'], a0=_track(m4, '741'), count=BIG)
    m4.us += 600_000; m4.tick(5)
    expect(changed_args == [0], f'album page LSRC_PAINT calls lvd_changed(0), not lay_out (got {changed_args})')
    # Queue unrelated track 999 -> marks on this album unchanged, so lvd_changed is skipped entirely
    changed_args.clear()
    m4.call(PSYMS['tda_dl_add'], a0=_track(m4, '999'), count=BIG)
    m4.us += 600_000; m4.tick(5)
    expect(changed_args == [], f'album page skips lvd_changed when no visible mark changed (got {changed_args})')
    m4.call(PSYMS['lvh_back'], count=BIG); m4.destroy()

    # 5. Downloads page Downloading row uses a static icon instead of a 20 FPS full-screen spinner.
    m5 = LVTD(signed_in=True)
    m5.thread = None
    m5.call(PSYMS['tda_quality_set'], a0=2, count=BIG)
    m5.call(PSYMS['tda_dl_add'], a0=_track(m5, '751', title='Queued'), count=BIG)
    m5.call(PSYMS['songs_open_src'], a0=PSYMS['lib_td'], a1=LS_DOWNLOADED, a2=m5.cstr('Downloads'), count=BIG)
    m5.settle()
    spins = []
    m5.u.hook_add(UC_HOOK_CODE, lambda u, address, size, ud: spins.append(address),
                  begin=PSYMS['lvu_put_spinner'], end=PSYMS['lvu_put_spinner'])
    m5.us += 300_000; m5.tick(10)
    expect(not spins, f'Downloads page Downloading link row draws no 20 FPS spinner ({len(spins)})')
    m5.call(PSYMS['lvh_back'], count=BIG); m5.destroy()


def export_mp4_tests(ctx):
    """An AAC download: moov gets an iTunes list and its chunk offsets follow the sound; fragments are copied as they are."""
    expect = ctx.expect
    def m4a(front, old_tags=False, frag=False):
        def moov(at): return _mp4_box(b'moov', _mp4_box(b'mvhd', bytes(100)) + _mp4_box(b'trak', _mp4_box(b'mdia', _mp4_box(b'minf', _mp4_box(b'stbl',
            _mp4_box(b'stsd', bytes(8)) + _mp4_box(b'stco', bytes(4) + struct.pack('>III', 2, at, at + 5000)))))) + (_mp4_box(b'udta', b'old tags') if old_tags else b''))
        ftyp, mdat = _mp4_box(b'ftyp', b'M4A \0\0\0\0'), _mp4_box(b'mdat', b'FIRST' + bytes(4995) + b'SECOND' + bytes(4000))
        if frag: return ftyp + moov(0) + _mp4_box(b'moof', bytes(20)) + mdat
        at = len(ftyp) + 8 + (len(moov(0)) if front else 0)
        return ftyp + (moov(at) + mdat if front else mdat + moov(at))
    def offsets(b):
        at = b.index(b'stco') + 4
        return struct.unpack_from('>II', b, at + 8)
    def item(b, name):
        at = b.index(name, b.index(b'ilst'))
        return b[at + 20:at - 4 + int.from_bytes(b[at - 4:at], 'big')]
    for front in (True, False):
        m = ExportM()
        m.call(PSYMS['tda_quality_set'], a0=1, count=BIG)
        src = m4a(front, old_tags=True)
        m.download('41', 'Söng', 'Ann', 'Alb', 'A', 7, data=src, ext='m4a', q=1)
        m.export()
        b = m.fs.get('/mnt/mmc/TIDAL/Ann/Alb/07 Söng.m4a'.encode().decode('latin-1'), b'')
        expect(b, f'the file is there ({m.out()})')
        if not b: continue
        a, c = offsets(b)
        expect(b[a:a + 5] == b'FIRST' and b[c:c + 6] == b'SECOND', f'moov {"first" if front else "last"}: the offsets find the sound')
        expect(item(b, b'\xa9nam').decode() == 'Söng' and item(b, b'aART') == b'Ann' and item(b, b'trkn')[3] == 7 and b'old tags' not in b, 'the tags are ours alone')
        at = 0
        while at < len(b): at += int.from_bytes(b[at:at + 4], 'big')
        expect(at == len(b), 'the boxes end with the file')
    m = ExportM()
    m.call(PSYMS['tda_quality_set'], a0=1, count=BIG)
    src = m4a(True, frag=True)
    m.download('42', 'Frag', 'Ann', 'Alb', 'A', 1, data=src, ext='m4a', q=1)
    m.export()
    expect(m.fs.get('/mnt/mmc/TIDAL/Ann/Alb/01 Frag.m4a') == src, 'a fragmented file is copied as it is')
    # A cover that comes later cannot go in: it is not copied for that. Nor is a moov with bytes left at its end taken apart
    m = ExportM(); cov = COVER_ID % 7
    m.call(PSYMS['tda_quality_set'], a0=1, count=BIG)
    m.download('42', 'Frag', 'Ann', 'Alb', 'A', 1, data=src, ext='m4a', q=1, cover=cov)
    m.export(); song, index = m.fs['/mnt/mmc/TIDAL/Ann/Alb/01 Frag.m4a'], m.fs['/mnt/mmc/.m1plus/tidal/exported.idx']
    m.fs[cover_file(cov)] = b'\xff\xd8JPEG\xff\xd9'; m.export()
    expect(m.fs['/mnt/mmc/TIDAL/Ann/Alb/01 Frag.m4a'] is song and m.fs['/mnt/mmc/.m1plus/tidal/exported.idx'] == index, 'a late cover does not copy it again')
    src = m4a(False); at = src.index(b'moov') - 4
    src = src[:at] + struct.pack('>I', len(src) - at + 5) + src[at + 4:] + b'extra'
    m.download('43', 'Odd', 'Ann', 'Alb', 'A', 2, data=src, ext='m4a', q=1); m.export()
    expect(m.fs.get('/mnt/mmc/TIDAL/Ann/Alb/02 Odd.m4a') == src, 'a moov that does not add up is copied as it is')



def collection_find_tests(ctx):
    """TIDAL Collection Albums, Artists and Playlists filter locally on pull-down / Search instead of global search."""
    expect = ctx.expect
    lib_td = PSYMS['lib_td']
    albums_json = json.dumps({'totalNumberOfItems': 3, 'items': [
        {'item': {'id': 11, 'title': 'Kind of Blue', 'artist': {'id': 1, 'name': 'Miles Davis'}, 'numberOfTracks': 5, 'releaseDate': '1959-08-17'}},
        {'item': {'id': 12, 'title': 'OK Computer', 'artist': {'id': 2, 'name': 'Radiohead'}, 'numberOfTracks': 12, 'releaseDate': '1997-06-16'}},
        {'item': {'id': 13, 'title': 'Abbey Road', 'artist': {'id': 3, 'name': 'The Beatles'}, 'numberOfTracks': 17, 'releaseDate': '1969-09-26'}},
    ]}).encode()
    artists_json = json.dumps({'totalNumberOfItems': 3, 'items': [
        {'item': {'id': 1, 'name': 'Miles Davis'}},
        {'item': {'id': 2, 'name': 'Radiohead'}},
        {'item': {'id': 3, 'name': 'Bj\u00f6rk'}},
    ]}).encode()
    playlists_json = json.dumps({'totalNumberOfItems': 3, 'items': [
        {'playlist': {'uuid': 'pl-1', 'title': 'Morning Jazz', 'numberOfTracks': 10}},
        {'playlist': {'uuid': 'pl-2', 'title': 'Workout Mix', 'numberOfTracks': 20}},
        {'playlist': {'uuid': 'pl-3', 'title': 'Late Night', 'numberOfTracks': 15}},
    ]}).encode()

    def make_m(light=0):
        m = LVTD(signed_in=True)
        if light: m.fs['/mnt/data/m1plus/appearance-background'] = b'2\n'
        m.thread = None
        m.search_hits = []
        def site(url, opts):
            if '/search/' in url: m.search_hits.append(url)
            if '/favorites/albums' in url: return {'code': 200, 'body': albums_json}
            if '/favorites/artists' in url: return {'code': 200, 'body': artists_json}
            if '/favorites/playlists' in url or '/playlistsAndFavoritePlaylists' in url:
                return {'code': 200, 'body': playlists_json}
            return {'code': 200, 'body': EMPTY_BODY}
        m.curl_site = site
        m.call(PSYMS['tda_sync'], count=BIG); _drain(m)
        m.global_opened = []
        m.u.hook_add(UC_HOOK_CODE, lambda u, a, s, d: m.global_opened.append(a),
                     begin=PSYMS['lvsearch_open'], end=PSYMS['lvsearch_open'])
        return m

    def pull_down(m):
        m.point('down', 160, 120); m.tick(2)
        for y_ in (170, 220, 280, 340):
            m.point('move', 160, y_); m.tick(2)
        m.point('up', 160, 340)
        m.settle(); m.tick(10)

    def list_titles(m):
        mp = m.word(PSYMS['lst'])
        cnt = m.word(mp)
        item_fn = m.word(mp + 18 * 4)
        buf = m.alloc(44)
        out = []
        for i in range(cnt):
            m.u.mem_write(buf, bytes(44))
            m.call(item_fn, a0=i, a1=buf, count=BIG)
            t = m.word(buf)
            out.append(m.read_cstr(t).encode('latin-1').decode('utf-8') if t else '')
        return out

    def has_kb(m):
        mp = m.word(PSYMS['lst'])
        return m.word(mp + 66 * 4) != 0

    def type_in(m, act_sym, text):
        m.call(PSYMS['lvkb_set_text'], a0=m.cstr(text), count=BIG)
        m.call(PSYMS[act_sym], a0=160, a1=0, count=BIG)  # LVK_CHANGE
        m.settle(); m.tick(10)

    # 1. Collection -> Albums (Dark and Light): pull-down + ... Search Albums filter locally, never global search
    for light in (0, 1):
        m = make_m(light=light)
        m.call(PSYMS['albums_open_src'], a0=lib_td, a1=0, count=BIG); arrive(m)
        expect(len(list_titles(m)) == 3 and not has_kb(m), f'Albums loads 3 items (light={light})')
        pull_down(m)
        expect(has_kb(m) and not m.global_opened and not m.search_hits,
               f'pull-down on TIDAL Collection Albums enters local find without global search (light={light})')
        type_in(m, 'lvb_act', 'radio')
        expect(list_titles(m) == ['OK Computer'] and not m.search_hits,
               f'typing artist filters Albums locally ({list_titles(m)}, light={light})')
        type_in(m, 'lvb_act', 'nope')
        expect(list_titles(m) == [], f'non-matching query leaves empty Albums list ({list_titles(m)})')
        type_in(m, 'lvb_act', 'radio')
        # Tapping filtered row 0 opens OK Computer (album id 12), not unfiltered row 0
        opened = []
        m.u.hook_add(UC_HOOK_CODE, lambda u, a, s, d: opened.append(m.read_cstr(m.word(u.reg_read(UC_MIPS_REG_A2) + O['REC_ALBUM']))),
                     begin=PSYMS['lvt_load'], end=PSYMS['lvt_load'])
        m.call(PSYMS['lvb_act'], a0=4, a1=0, count=BIG); m.settle()  # LVL_OPEN = 4
        expect(opened == ['OK Computer'], f'tapping filtered album opens OK Computer ({opened})')
        m.call(PSYMS['lvd_close'], count=BIG); m.settle()
        m.tap_at(25, 25); m.settle()  # Back leaves find mode
        expect(not has_kb(m) and len(list_titles(m)) == 3, f'Back restores all 3 Albums (light={light})')
        # Offline ... -> Search Albums also enters local find
        m.wifi = 0
        m.tap_at(O['NAV_VIEW_X'] + 23, 25); m.settle()
        L.pick(m, 'Search Albums'); m.settle(); m.tick(10)
        expect(has_kb(m) and not m.global_opened, f'... -> Search Albums enters local find offline (light={light})')
        m.tap_at(25, 25); m.settle()
        m.call(PSYMS['lvh_back'], count=BIG); m.destroy()

    # 2. Collection -> Artists: pull-down & ... -> Search Artists filter locally with folding
    m = make_m()
    m.call(PSYMS['artists_open_src'], a0=lib_td, count=BIG); arrive(m)
    expect(len(list_titles(m)) == 3, f'Artists loads 3 items ({list_titles(m)})')
    pull_down(m)
    expect(has_kb(m) and not m.global_opened and not m.search_hits,
           'pull-down on TIDAL Collection Artists enters local find')
    type_in(m, 'lva_act', 'bjork')
    expect(list_titles(m) == ['Bj\u00f6rk'], f'accent-folded filter matches Bjork ({list_titles(m)})')
    opened_ar = _opened(m, 'albums_open_src', UC_MIPS_REG_A1)
    m.call(PSYMS['lva_act'], a0=4, a1=0, count=BIG); m.settle()
    expect(opened_ar == ['td://3'], f'tapping filtered artist opens Bjork ({opened_ar})')
    m.tap_at(25, 25); m.settle()
    expect(not has_kb(m) and len(list_titles(m)) == 3, 'Back restores all 3 Artists')
    m.tap_at(O['NAV_VIEW_X'] + 23, 25); m.settle()
    L.pick(m, 'Search Artists'); m.settle(); m.tick(10)
    expect(has_kb(m) and not m.global_opened, '... -> Search Artists enters local find')
    m.tap_at(25, 25); m.settle()
    m.call(PSYMS['lvh_back'], count=BIG); m.destroy()

    # 3. Collection -> Playlists: pull-down filters locally
    m = make_m()
    m.call(PSYMS['playlists_open_src'], a0=lib_td, count=BIG); arrive(m)
    expect(len(list_titles(m)) == 3, f'Playlists loads 3 items ({list_titles(m)})')
    pull_down(m)
    expect(has_kb(m) and not m.global_opened and not m.search_hits,
           'pull-down on TIDAL Collection Playlists enters local find')
    type_in(m, 'lvq_act', 'work')
    expect(list_titles(m) == ['Workout Mix'], f'filter matches Workout Mix ({list_titles(m)})')
    opened_pl = _opened(m, 'songs_open_src_in', UC_MIPS_REG_A2)
    m.call(PSYMS['lvq_act'], a0=4, a1=0, count=BIG); m.settle()
    expect(opened_pl == ['td://pl-2'], f'tapping filtered playlist opens Workout Mix ({opened_pl})')
    m.tap_at(25, 25); m.settle()
    expect(not has_kb(m) and len(list_titles(m)) == 3, 'Back restores all 3 Playlists')
    m.call(PSYMS['lvh_back'], count=BIG); m.destroy()


SECTIONS = [
    stock_clean_tests,
    genres_guard_tests,
    parse_tests,
    conf_tests,
    net_tests,
    ui_tests,
    row_io_tests,
    info_utf8_tests,
    home_tests,
    tabs_tests,
    cover_way_tests,
    views_tests,
    feed_tests,
    photo_tests,
    cover_pool_tests,
    tiles_tests,
    explore_tests,
    signin_tests,
    playback_tests,
    autoplay_tests,
    offline_play_tests,
    sync_retry_tests,
    pagination_tests,
    waiting_song_tests,
    lyrics_tests,
    cache_tests,
    favorite_tests,
    stream_info_tests,
    search_playlists_tests,
    artist_releases_tests,
    artist_page_tests,
    navigation_tests,
    album_sheet_tests,
    queue_sheet_tests,
    audio_prefetch_tests,
    download_commit_tests,
    hires_download_tests,
    offline_collection_tests,
    mixes_and_similar_tests,
    playlist_edits_tests,
    lyrics_prefetch_tests,
    artist_info_tests,
    playlist_create_tests,
    playlist_add_all_tests,
    playlist_add_partial_tests,
    search_history_tests,
    download_stats_tests,
    album_badge_tests,
    album_year_tests,
    offline_favorites_tests,
    search_retry_tests,
    download_busy_tests,
    cache_index_tests,
    download_yield_tests,
    playlist_feedback_tests,
    playlist_stale_tests,
    playlist_view_remove_tests,
    download_saturation_tests,
    playlist_limit_tests,
    download_unlink_tests,
    download_signout_tests,
    download_late_song_tests,
    prefetch_yield_tests,
    request_cut_tests,
    download_resume_tests,
    download_dash_resume_tests,
    download_notice_tests,
    download_retry_tests,
    card_swap_tests,
    download_scan_tests,
    list_age_tests,
    mix_cover_tests,
    get_info_tests,
    session_recovery_tests,
    quality_race_tests,
    album_removal_tests,
    download_info_tests,
    download_queue_file_tests,
    output_change_tests,
    skip_failed_tests,
    download_recovery_tests,
    download_fallback_tests,
    home_album_tests,
    cover_burst_tests,
    recent_playlist_tests,
    recovery_tests,
    video_mix_tests,
    tracks_menu_sort_find_tests,
    downloading_page_tests,
    downloads_order_tests,
    info_layout_tests,
    recent_radio_settings_tests,
    dl_quality_albums_rename_tests,
    cache_size_tests,
    download_responsiveness_tests,
    export_tests,
    export_again_tests,
    export_page_tests,
    export_mp4_tests,
    collection_find_tests,
]
