"""The Wi-Fi control layer and hub entry (patch/wifictl.c, patch/wifipage.c, docs/modules/wifi.md), on the real compiled payload under Unicorn.

wifictl: the printf-escaped SSIDs the supplicant prints decoded into bytes, sent back as hex and shown as UTF-8; the security of a scan result's flags and of a saved network's
key_mgmt; the scan and network lists, the status and their merge; the split of the saved configuration into what a stock 2.9 supplicant reads and what only the newer one does; the control
socket's datagram exchange (a scripted supplicant).
wifipage: wk_subst template helper and the All System Settings hub row hook 21 (wifi_hub_open -> lvwifi_open + stock fallback)."""
import os, re, struct
from harness import *   # noqa: F401,F403  (test/patch.py initialises the harness before loading a module)

HDR = open(os.path.join(ROOT, 'patch', 'wifictl.h')).read()
SEC = {n: i for i, n in enumerate(('OPEN', 'OWE', 'WEP', 'PSK', 'TRANS', 'SAE', 'EAP'))}
NET = 48   # sizeof wf_net: ssid[33], len, sec, level, known, current, bad, pad, id, dbm
ST_IDLE, ST_SCANNING, ST_CONNECTING, ST_CONNECTED = 0, 1, 2, 3
WF_MAX = int(re.search(r'#define WF_MAX (\d+)', HDR).group(1))


def printf_encode(b):
    """wpa_supplicant's printf_encode: what SCAN_RESULTS, LIST_NETWORKS and STATUS print for an SSID."""
    out = ''
    for c in b:
        if c == 0x22: out += '\\"'
        elif c == 0x5c: out += '\\\\'
        elif c == 0x1b: out += '\\e'
        elif c == 0x0a: out += '\\n'
        elif c == 0x0d: out += '\\r'
        elif c == 0x09: out += '\\t'
        elif c < 32 or c >= 127: out += f'\\x{c:02x}'
        else: out += chr(c)
    return out


def scan_text(rows):
    """SCAN_RESULTS: rows are (dbm, flags, ssid bytes); the header line first, tabs between the columns."""
    out = 'bssid / frequency / signal level / flags / ssid\n'
    for i, (dbm, flags, ssid) in enumerate(rows):
        out += f'00:11:22:33:44:{i:02x}\t{2412 + 5 * i}\t{dbm}\t{flags}\t{printf_encode(ssid)}\n'
    return out


def list_text(nets):
    """LIST_NETWORKS: (id, ssid bytes, flags)."""
    return 'network id / ssid / bssid / flags\n' + ''.join(f'{i}\t{printf_encode(s)}\tany\t{f}\n' for i, s, f in nets)


def status_text(state='COMPLETED', ssid=b'Home', nid=0, ip='192.168.1.20'):
    return f'bssid=00:11:22:33:44:55\nfreq=2412\nssid={printf_encode(ssid)}\nid={nid}\nmode=station\nwpa_state={state}\n' + (f'ip_address={ip}\n' if ip else '') + 'address=aa:bb:cc:dd:ee:ff\n'


class Lib(Machine):
    """The payload's pure Wi-Fi functions on a base machine."""
    COUNT = True

    def bytes_at(self, a, n): return bytes(self.u.mem_read(a, n))

    def put(self, b):
        a = self.alloc(len(b) + 1); self.u.mem_write(a, b + b'\0'); return a

    def buf(self, n):
        a = self.alloc(n); self.u.mem_write(a, bytes(n)); return a

    def f(self, name, *args, count=3000000):
        a = list(args) + [0] * (4 - len(args))
        return self.call(PSYMS[name], a0=a[0], a1=a[1], a2=a[2], a3=a[3], count=count)

    def nets(self, a, n):
        out = []
        for i in range(n):
            r = self.bytes_at(a + i * NET, NET)
            ln = r[33]
            out.append(dict(ssid=r[:ln], sec=r[34], level=r[35], known=r[36], current=r[37], bad=r[38], off=r[39], id=struct.unpack_from('<i', r, 40)[0], dbm=struct.unpack_from('<i', r, 44)[0]))
        return out

    def put_net(self, a, ssid, sec=SEC['PSK'], level=4, known=0, current=0, nid=-1, dbm=-50, bad=0, off=0):
        r = bytearray(NET); r[:len(ssid)] = ssid; r[33] = len(ssid); r[34], r[35], r[36], r[37], r[38], r[39] = sec, level, known, current, bad, off
        struct.pack_into('<ii', r, 40, nid, dbm); self.u.mem_write(a, bytes(r))


def text_tests(ctx):
    expect = ctx.expect
    m = Lib()

    def unesc(s, max_=64, n=None):
        a = m.put(s.encode('latin-1')); out = m.buf(max_ + 1)
        r = m.f('wf_unescape', a, len(s) if n is None else n, out, max_)
        return m.bytes_at(out, r)

    for raw in (b'Home', 'Sam’s iPhone'.encode(), 'Café 咖啡 \U0001f4f6'.encode(), b'a"b\\c', b'tab\there\nnl\rcr\x1besc', bytes(range(1, 33)), bytes(range(120, 256))[:32], b'x\x00y'):
        expect(unesc(printf_encode(raw)) == raw, f'printf_encode / wf_unescape round trip {raw!r}')
    expect(unesc('Sam\\xe2\\x80\\x99s') == 'Sam’s'.encode(), 'the iPhone apostrophe (\\xe2\\x80\\x99) is one UTF-8 character, not escape text')
    expect(unesc('\\x4') == b'\x04' and unesc('\\x4g') == b'\x04g' and unesc('\\xzz') == b'zz' and unesc('a\\xzzb') == b'azzb', 'a hex escape takes one or two digits; an unreadable one loses its \\x, as printf_decode does')
    expect(unesc('\\101\\60\\7') == b'A0\x07' and unesc('\\1011') == b'A1', 'octal escapes take up to three digits')
    expect(unesc('a\\qb') == b'aqb' and unesc('end\\') == b'end', 'an unknown escape loses its backslash; a lone backslash at the end is dropped')
    expect(unesc('abcdef', 3) == b'abc' and unesc('abcdef', 64, 4) == b'abcd' and unesc('') == b'', 'the output is cut at max and the input at n')

    out = m.buf(80); a = m.put(b'\x00\x7f\xffAz')
    m.f('wf_hex', a, 5, out)
    expect(m.read_cstr(out) == '007fff417a', 'wf_hex: lowercase hex of any bytes, NUL-ended')
    expect(m.f('wf_hex', a, 0, out) is not None and m.read_cstr(out) == '', 'wf_hex of nothing is the empty string')

    def utf8(b, max_=130):
        a = m.put(b); out = m.buf(max_)
        r = m.f('wf_utf8', a, len(b), out, max_)
        s = m.bytes_at(out, r)
        return s, m.bytes_at(out + r, 1) == b'\0' and r == len(s)

    for ok in ('Home', 'Sam’s', '咖啡', 'Café', '\U0001f4f6 WiFi', ' ', '\U0010ffff'):
        s, term = utf8(ok.encode())
        expect(s == ok.encode() and term, f'wf_utf8 keeps {ok!r}')
    for bad, want in ((b'a\x80b', b'a?b'), (b'\xc0\x80', b'??'), (b'\xe2\x80', b'??'), (b'\xed\xa0\x80', b'???'), (b'\xf5\x80\x80\x80', b'????'), (b'a\x01b\x1f\x7fc', b'a?b??c'),
                      (b'\xff', b'?'), (b'\xe0\x80\x80', b'???'), (b'\xf0\x80\x80\x80', b'????'), (b'\xf4\x90\x80\x80', b'????'), (b'\xc3', b'?')):
        s, term = utf8(bad)
        expect(s == want and term, f'wf_utf8 {bad!r} -> {want!r}: a malformed sequence, a control character and a byte that starts nothing become ? (got {s!r})')
    s, term = utf8('ab’cd'.encode(), 6)
    expect(s == b'ab' + '’'.encode() and term and len(s) < 6, 'wf_utf8 never cuts a character in two at the end of the buffer')
    s, term = utf8(b'abcdef', 4)
    expect(s == b'abc' and term, 'wf_utf8 leaves room for the NUL')
    expect(m.f('wf_utf8', m.put(b'x'), 1, m.buf(4), 0) == 0, 'a zero-size buffer is left alone')

    # wk_subst: safe %s substitution without printf format interpretation
    sb = m.buf(64)
    m.f('wk_subst', sb, 64, m.put(b'Join "%s" now'), m.put(b'Home%n'))
    expect(m.read_cstr(sb) == 'Join "Home%n" now', 'wk_subst substitutes %s literally without interpreting format specifiers')

    # an SSID from the supplicant to the screen and back to the supplicant
    ssid = 'Sam’s iPhone'.encode()
    nets = m.buf(NET * 4)
    n = m.f('wf_parse_scan', m.put(scan_text([(-48, '[WPA2-PSK-CCMP][ESS]', ssid)]).encode()), nets, 4)
    got = m.nets(nets, n)[0]
    hexb = m.buf(100); m.f('wf_hex', nets, len(got['ssid']), hexb)
    expect(n == 1 and got['ssid'] == ssid and m.read_cstr(hexb) == ssid.hex(), 'a scanned SSID: the bytes, and the hex SET_NETWORK ssid takes (UTF-8 apostrophe intact)')


def security_tests(ctx):
    expect = ctx.expect
    m = Lib()
    sec = lambda fl: m.f('wf_security', m.put(fl.encode()))
    cases = (('', 'OPEN'), ('[ESS]', 'OPEN'), ('[IBSS]', 'OPEN'), ('[WPA2-PSK-CCMP][ESS]', 'PSK'), ('[WPA-PSK-TKIP][ESS]', 'PSK'), ('[WPA-PSK-CCMP+TKIP][WPA2-PSK-CCMP+TKIP][ESS]', 'PSK'),
             ('[WPA2-PSK-CCMP][WPS][ESS]', 'PSK'), ('[WPA2-FT/PSK-CCMP][ESS]', 'PSK'), ('[WPA2-PSK-SHA256-CCMP][ESS]', 'PSK'), ('[RSN-PSK-CCMP][ESS]', 'PSK'),
             ('[WPA2-PSK+SAE-CCMP][ESS]', 'TRANS'), ('[WPA2-PSK+FT/PSK+SAE-CCMP][ESS]', 'TRANS'), ('[WPA2-PSK+SAE-CCMP][SAE-H2E][ESS]', 'TRANS'),
             ('[WPA2-SAE-CCMP][ESS]', 'SAE'), ('[RSN-SAE-CCMP][ESS]', 'SAE'), ('[WPA2-FT/SAE-CCMP][ESS]', 'SAE'), ('[WPA2-SAE-CCMP][SAE-H2E][ESS]', 'SAE'),
             ('[RSN-OWE-CCMP][ESS]', 'OWE'), ('[WPA2-OWE-CCMP][ESS]', 'OWE'),
             ('[WPA2-EAP-CCMP][ESS]', 'EAP'), ('[WPA-EAP-TKIP][ESS]', 'EAP'), ('[WPA2-EAP-SUITE-B-192-CCMP][ESS]', 'EAP'), ('[WPA2-FT/EAP-CCMP][ESS]', 'EAP'), ('[WPA2-EAP+EAP-SHA256-CCMP][ESS]', 'EAP'),
             ('[RSN-EAP-CCMP][ESS]', 'EAP'), ('[WEP][ESS]', 'WEP'), ('[WEP]', 'WEP'))
    for fl, want in cases:
        expect(sec(fl) == SEC[want], f'flags {fl!r} are {want} (got {sec(fl)})')
    km = lambda v: m.f('wf_security_keymgmt', m.put(v.encode()))
    for v, want in (('NONE', 'OPEN'), ('WPA-PSK', 'PSK'), ('WPA-PSK WPA-PSK-SHA256', 'PSK'), ('WPA-PSK SAE', 'TRANS'), ('WPA-PSK WPA-PSK-SHA256 SAE', 'TRANS'), ('SAE', 'SAE'), ('FT-SAE', 'SAE'),
                    ('OWE', 'OWE'), ('WPA-EAP', 'EAP'), ('WPA-EAP-SUITE-B-192', 'EAP'), ('IEEE8021X', 'EAP'), ('', 'OPEN')):
        expect(km(v) == SEC[want], f'key_mgmt {v!r} is {want}')
    label = lambda v: m.read_cstr(m.f('wf_sec_label', SEC[v]))
    expect([label(v) for v in SEC] == ['Open', 'Enhanced Open', 'WEP', 'WPA/WPA2', 'WPA2/WPA3', 'WPA3', 'Enterprise'] and m.read_cstr(m.f('wf_sec_label', 99)) == 'Open', 'the security names of the info page')
    out = m.buf(24)
    HD = 'Iface\tDestination\tGateway \tFlags\tRefCnt\tUse\tMetric\tMask\t\tMTU\tWindow\tIRTT\n'
    route = lambda text: (m.f('wf_parse_route', m.put(text.encode()), out, 24), m.read_cstr(out))
    expect(route(HD + 'wlan0\t00000000\t0101A8C0\t0003\t0\t0\t0\t00000000\t0\t0\t0\n') == (1, '192.168.1.1'), 'the default gateway: the kernel prints the 32 bit address as hex, little endian')
    expect(route(HD + 'wlan0\t0001A8C0\t00000000\t0001\t0\t0\t0\t00FFFFFF\t0\t0\t0\nwlan0\t00000000\tFE64000A\t0003\t0\t0\t0\t00000000\t0\t0\t0\n') == (1, '10.0.100.254'), 'the connected network\'s own route is skipped, the default one found (no leading zeros, three digits)')
    expect(route(HD + 'eth0\t00000000\t0101A8C0\t0003\t0\t0\t0\t00000000\t0\t0\t0\n')[0] == 0 and route(HD + 'wlan0\t00000000\t00000000\t0001\t0\t0\t0\t00000000\t0\t0\t0\n')[0] == 0
           and route(HD + 'wlan0\t00000000\t0101A8C0\t0001\t0\t0\t0\t00000000\t0\t0\t0\n')[0] == 0 and route('') == (0, '') and route(HD) == (0, '') and route('wlan0\t00000000\n')[0] == 0,
           'another interface, no gateway, a route that is up but not via a gateway, an empty file and a cut line give none')
    expect(route(HD + 'wlan0\t00000000\t0101A8C0\t0003\t0\t0\t0\t00000000\t0\t0\t0')[0] == 1, 'the last line needs no newline')
    levels = ((-30, 4), (-65, 4), (-66, 3), (-75, 3), (-76, 2), (-80, 2), (-81, 1), (-95, 1))
    out = m.buf(NET * 16)
    n = m.f('wf_parse_scan', m.put(scan_text([(d, '[ESS]', f'n{-d}'.encode()) for d, _ in levels]).encode()), out, 16)
    got = {r['dbm']: r['level'] for r in m.nets(out, n)}
    for dbm, want in levels:
        expect(got[dbm] == want, f'{dbm} dBm is level {want}, the stock page\'s thresholds (got {got[dbm]})')

    pw = lambda p, s: m.f('wf_pass_ok', m.put(p.encode('latin-1')), SEC[s])
    expect(pw('12345678', 'PSK') == 1 and pw('1234567', 'PSK') == 0 and pw('x' * 63, 'PSK') == 1 and pw('x' * 64, 'PSK') == 0 and pw('a' * 64, 'PSK') == 1 and pw('g' * 64, 'PSK') == 0
           and pw('', 'PSK') == 0 and pw('pass word!', 'TRANS') == 1 and pw('cafécafé', 'PSK') == 0 and pw('tab\tword1', 'PSK') == 0,
           'a PSK passphrase is 8..63 printable ASCII bytes or 64 hex digits')
    ph = lambda p: m.f('wf_pass_hex', m.put(p.encode()))
    expect(ph('a' * 64) == 1 and ph('A1' * 32) == 1 and ph('a' * 63) == 0 and ph('a' * 65) == 0 and ph('g' * 64) == 0 and ph('') == 0, 'a 64 digit hex key is told from a passphrase')
    expect(pw('a', 'SAE') == 1 and pw('x' * 127, 'SAE') == 1 and pw('x' * 128, 'SAE') == 0 and pw('', 'SAE') == 0 and pw('pé', 'SAE') == 0, 'a WPA3 password is 1..127 printable ASCII bytes')


def scan_tests(ctx):
    expect = ctx.expect
    m = Lib()

    def scan(rows, mx=WF_MAX, text=None):
        out = m.buf(NET * 40)
        return m.nets(out, m.f('wf_parse_scan', m.put((scan_text(rows) if text is None else text).encode()), out, mx))

    rows = [(-70, '[WPA2-PSK-CCMP][ESS]', b'Cafe'), (-45, '[ESS]', b'Open One'), (-60, '[WPA2-SAE-CCMP][ESS]', b'Safe'), (-52, '[WPA2-PSK-CCMP][WPS][ESS]', b'Cafe'),
            (-30, '[ESS]', b''), (-31, '[ESS]', b'\x00\x00\x00'), (-80, '[WEP][ESS]', b'Old'), (-75, '[WPA2-EAP-CCMP][ESS]', b'Corp'), (-90, '[WPA2-PSK+SAE-CCMP][ESS]', b'Mix')]
    got = scan(rows)
    expect([(r['ssid'], r['sec'], r['dbm']) for r in got] == [(b'Open One', SEC['OPEN'], -45), (b'Cafe', SEC['PSK'], -52), (b'Safe', SEC['SAE'], -60), (b'Corp', SEC['EAP'], -75),
                                                              (b'Old', SEC['WEP'], -80), (b'Mix', SEC['TRANS'], -90)]
           and all(r['known'] == 0 and r['current'] == 0 and r['id'] == -1 for r in got) and [r['level'] for r in got] == [4, 4, 4, 3, 2, 1],
           f'the scan: one row per name (the stronger access point), strongest first, hidden names left out, the level from the signal: {[(r["ssid"], r["dbm"]) for r in got]}')
    got = scan([(-80, '[WPA2-PSK-CCMP][ESS]', b'Cafe'), (-50, '[ESS]', b'X'), (-40, '[WPA2-SAE-CCMP][ESS]', b'Cafe')])
    expect([(r['ssid'], r['sec'], r['dbm']) for r in got] == [(b'Cafe', SEC['SAE'], -40), (b'X', SEC['OPEN'], -50)], 'a later, stronger access point of a name takes its place and its flags')
    got = scan([(-60, '[ESS]', b'a'), (-70, '[ESS]', b'b'), (-80, '[ESS]', b'c'), (-65, '[ESS]', b'd'), (-90, '[ESS]', b'e')], mx=3)
    expect([r['ssid'] for r in got] == [b'a', b'd', b'b'], f'a full list keeps the strongest: {[r["ssid"] for r in got]}')
    expect(scan([], text='') == [] and scan([]) == [] and scan([], text='bssid / frequency / signal level / flags / ssid\n') == [] and scan([], text='garbage\nmore\tgarbage\n') == [],
           'an empty reply, a header alone and lines that are not scan rows give nothing')
    long = bytes(range(65, 65 + 40))
    got = scan([(-50, '[ESS]', long)])
    expect(len(got) == 1 and got[0]['ssid'] == long[:32], 'a name longer than 32 bytes is cut at 32')
    got = scan([(-50, '[ESS]', b'a"b\\c\xe2\x80\x99\ttab')])
    expect(got and got[0]['ssid'] == b'a"b\\c\xe2\x80\x99\ttab', 'escapes in a scan row')
    text = scan_text([(-50, '[WPA2-PSK-CCMP][ESS]', b'Cafe')]).rstrip('\n')   # no newline after the last row
    expect([r['ssid'] for r in scan([], text=text)] == [b'Cafe'], 'the last row needs no newline')

    # LIST_NETWORKS
    out = m.buf(NET * 20)
    txt = list_text([(0, b'Home', '[CURRENT]'), (1, 'Sam’s'.encode(), '[DISABLED]'), (2, b'bad', '[TEMP-DISABLED]'), (13, b'a\\b"c', ''), (4, b'Both', '[CURRENT][TEMP-DISABLED]')])
    n = m.f('wf_parse_list', m.put(txt.encode()), out, 16)
    got = m.nets(out, n)
    expect([(r['id'], r['ssid'], r['current'], r['bad'], r['known']) for r in got] == [(0, b'Home', 1, 0, 1), (1, 'Sam’s'.encode(), 0, 0, 1), (2, b'bad', 0, 1, 1), (13, b'a\\b"c', 0, 0, 1),
                                                                                       (4, b'Both', 1, 1, 1)], f'the saved networks: ids, names as bytes, [CURRENT], [TEMP-DISABLED]: {got}')
    expect([r['off'] for r in got] == [0, 1, 0, 0, 0], f'[DISABLED] is Auto-Join off, [TEMP-DISABLED] is not: {[r["off"] for r in got]}')
    expect(m.f('wf_parse_list', m.put(txt.encode()), out, 2) == 2 and m.f('wf_parse_list', m.put(b''), out, 16) == 0 and m.f('wf_parse_list', m.put(b'network id / ssid / bssid / flags\n'), out, 16) == 0
           and m.f('wf_parse_list', m.put(b'\n\nfoo\n'), out, 16) == 0, 'the list is bounded; an empty reply and a header alone are no networks')

    # STATUS
    st = m.buf(80)

    def status(text):
        m.f('wf_parse_status', m.put(text.encode('latin-1') if isinstance(text, str) else text), st)
        r = m.bytes_at(st, 80)
        status.ip = r[46:66].split(b'\0')[0]
        return struct.unpack_from('<iii', r, 0), r[12:12 + r[45]]

    for state, want in (('COMPLETED', ST_CONNECTED), ('ASSOCIATING', ST_CONNECTING), ('ASSOCIATED', ST_CONNECTING), ('AUTHENTICATING', ST_CONNECTING), ('4WAY_HANDSHAKE', ST_CONNECTING),
                        ('GROUP_HANDSHAKE', ST_CONNECTING), ('SCANNING', ST_SCANNING), ('DISCONNECTED', ST_IDLE), ('INACTIVE', ST_IDLE), ('INTERFACE_DISABLED', ST_IDLE)):
        (s, i, ip), ssid = status(status_text(state, b'Home', 3, None))
        expect(s == want and i == 3 and ip == 0 and ssid == b'Home', f'wpa_state {state} is state {want}')
    (s, i, ip), ssid = status(status_text('COMPLETED', 'Sam’s'.encode(), 7, '10.0.0.5'))
    expect(s == ST_CONNECTED and i == 7 and ip == 1 and ssid == 'Sam’s'.encode() and status.ip == b'10.0.0.5', 'STATUS: the id, the name as bytes, the address')
    status(status_text('COMPLETED', b'Home', 0, '192.168.100.200'))
    expect(status.ip == b'192.168.100.200', 'the address text')
    status(status_text('COMPLETED', b'Home', 0, '1234567890123456789012345'))
    expect(len(status.ip) == 19, 'an address too long for the field is cut, its end a NUL')
    status(status_text('DISCONNECTED', b'Home', 0, None))
    expect(status.ip == b'', 'no address: empty')
    (s, i, ip), ssid = status('wpa_state=DISCONNECTED\naddress=aa:bb:cc:dd:ee:ff\n')
    expect(s == ST_IDLE and i == -1 and ip == 0 and ssid == b'', 'a status without a network has id -1')
    (s, i, ip), ssid = status('bssid=00:11:22:33:44:55\nwpa_state=COMPLETED\nip_address=')
    expect(s == ST_CONNECTED and ip == 0, 'an empty ip_address is no address; bssid= is not ssid=')

    # the merge
    def merge(scanned, known, cur, mx=WF_MAX):
        nets, kn, nref = m.buf(NET * 40), m.buf(NET * 20), m.buf(4)
        for i, a in enumerate(scanned): m.put_net(nets + i * NET, **a)
        for i, a in enumerate(known): m.put_net(kn + i * NET, **dict(dict(known=1, level=0, dbm=0), **a))
        m.setword(nref, len(scanned)); m.setword(STACK + 16, len(known)); m.setword(STACK + 20, cur & 0xffffffff)
        m.call(PSYMS['wf_merge'], a0=nets, a1=nref, a2=mx, a3=kn, count=3000000)
        return m.nets(nets, m.word(nref))

    S = lambda name, dbm, **kw: dict(ssid=name, dbm=dbm, level=4 if dbm >= -65 else 3, **kw)
    got = merge([S(b'Home', -50), S(b'Cafe', -60), S(b'Net', -70), S(b'Zed', -72)], [dict(ssid=b'Cafe', nid=0), dict(ssid=b'Gone', nid=1, sec=SEC['SAE'])], -1)
    expect([(r['ssid'], r['known'], r['id'], r['level'], r['current']) for r in got] == [(b'Cafe', 1, 0, 4, 0), (b'Home', 0, -1, 4, 0), (b'Net', 0, -1, 3, 0), (b'Zed', 0, -1, 3, 0), (b'Gone', 1, 1, 0, 0)]
           and got[4]['sec'] == SEC['SAE'], f'saved networks in range first, then the others by signal, the saved ones out of range last (level 0, their own security): {[(r["ssid"], r["id"]) for r in got]}')
    got = merge([S(b'Home', -50), S(b'Cafe', -60)], [dict(ssid=b'Cafe', nid=0), dict(ssid=b'Gone', nid=1)], 1)
    expect([(r['ssid'], r['current']) for r in got] == [(b'Gone', 1), (b'Cafe', 0), (b'Home', 0)], 'the current network (by id) comes first, even out of range')
    got = merge([S(b'Home', -50), S(b'Cafe', -60)], [dict(ssid=b'Cafe', nid=0)], 0)
    expect([(r['ssid'], r['current']) for r in got] == [(b'Cafe', 1), (b'Home', 0)], 'the current network is marked on its scanned row')
    got = merge([S(b'Home', -50)], [dict(ssid=b'Home', nid=3)], -1)
    expect(len(got) == 1 and got[0]['known'] == 1 and got[0]['id'] == 3, 'a saved network found by the scan is one row')
    got = merge([S(b'Home', -50)], [dict(ssid=b'Home', nid=3, off=1), dict(ssid=b'Gone', nid=4, off=1)], -1)
    expect([(r['ssid'], r['off']) for r in got] == [(b'Home', 1), (b'Gone', 1)], 'Auto-Join off goes with the saved network, found by the scan or not')
    got = merge([S(b'a', -50), S(b'b', -55)], [dict(ssid=b'k1', nid=1), dict(ssid=b'k2', nid=2), dict(ssid=b'k3', nid=3)], -1, mx=4)
    expect([r['ssid'] for r in got] == [b'a', b'k1', b'k2', b'k3'], 'over the limit the weakest unsaved network goes, the saved ones stay')
    got = merge([], [dict(ssid=b'k1', nid=5), dict(ssid=b'k2', nid=6)], -1)
    expect([r['ssid'] for r in got] == [b'k1', b'k2'], 'with no scan the saved networks show, in their order')
    got = merge([S('Zoë'.encode(), -50)], [dict(ssid='Zoë'.encode(), nid=2)], -1)
    expect(got[0]['known'] == 1 and got[0]['id'] == 2, 'a name is matched byte for byte')


def split_tests(ctx):
    expect = ctx.expect
    m = Lib()
    CAP = 16384

    bufs = [m.buf(CAP + 1), m.buf(CAP + 1), m.buf(4), m.buf(4), m.buf(CAP)]

    def split(text, cap=CAP):
        data = text.encode()
        st, ou, ns, no, a = bufs
        m.u.mem_write(a, data + b'\0')
        m.setword(STACK + 16, ou); m.setword(STACK + 20, no); m.setword(STACK + 24, cap)
        r = m.call(PSYMS['wf_split'], a0=a, a1=len(data), a2=st, a3=ns, count=20000000)
        r = struct.unpack('<i', struct.pack('<I', r))[0]
        s_len, o_len = m.word(ns), m.word(no)
        s, o = m.bytes_at(st, s_len + 1), m.bytes_at(ou, o_len + 1)
        return r, s[:-1].decode(), o[:-1].decode(), s[-1] == 0 and o[-1] == 0

    def ref(text):
        """The model: lines outside network blocks go to stock; a block goes to stock when every key is one stock writes and key_mgmt is NONE / WPA-PSK, else to ours (blocks followed by a blank line)."""
        keys = {'ssid', 'scan_ssid', 'bssid', 'psk', 'key_mgmt', 'priority', 'disabled', 'id_str', 'proto', 'pairwise', 'group', 'auth_alg', 'wep_key0', 'wep_key1', 'wep_key2', 'wep_key3',
                'wep_tx_keyidx', 'frequency', 'mode'}
        stock, ours, blk = '', '', None
        for line in text.splitlines(True):
            t = line.lstrip(' \t')
            if blk is None and t.startswith('network={'): blk = [line]
            elif blk is not None:
                blk.append(line)
                if t.startswith('}'):
                    ok = True
                    for l in blk[1:-1]:
                        q = l.strip(' \t\r\n')
                        if not q or q[0] in '#}': continue
                        k, _, v = q.partition('=')
                        if '=' not in q or k not in keys: ok = False
                        elif k == 'key_mgmt' and not (v.split() and all(x in ('NONE', 'WPA-PSK') for x in v.split())): ok = False
                    if ok: stock += ''.join(blk)
                    else: ours += ''.join(blk) + '\n'
                    blk = None
            else: stock += line
        return stock, ours

    HEAD = 'ctrl_interface=/var/run/wpa_supplicant\nctrl_interface_group=0\nupdate_config=1\n'
    def net(*lines): return '\nnetwork={\n' + ''.join(f'\t{l}\n' for l in lines) + '}\n'
    HOME = net('ssid="Home"', 'psk="secret123"', 'key_mgmt=WPA-PSK', 'priority=5')
    OPEN = net('ssid="Cafe"', 'key_mgmt=NONE', 'scan_ssid=1')
    SAE = net('ssid="Safe"', 'sae_password="pw"', 'key_mgmt=SAE', 'ieee80211w=2')
    cases = {
        'stock networks stay': (HEAD + HOME + OPEN, HEAD + HOME + OPEN, ''),
        'Auto-Join off keeps a stock network with stock': (HEAD + net('ssid="Home"', 'psk="secret123"', 'key_mgmt=WPA-PSK', 'priority=5', 'disabled=1') + OPEN, HEAD + net('ssid="Home"', 'psk="secret123"', 'key_mgmt=WPA-PSK', 'priority=5', 'disabled=1') + OPEN, ''),
        'Auto-Join off keeps a WPA3 network with ours': (HEAD + net('ssid="Safe"', 'sae_password="pw"', 'key_mgmt=SAE', 'ieee80211w=2', 'disabled=1'), HEAD + '\n', net('ssid="Safe"', 'sae_password="pw"', 'key_mgmt=SAE', 'ieee80211w=2', 'disabled=1').lstrip('\n') + '\n'),
        'WPA3 goes to ours': (HEAD + HOME + SAE + OPEN, HEAD + HOME + '\n' + OPEN, SAE.lstrip('\n') + '\n'),
        'WPA2/WPA3 transition': (HEAD + net('ssid="T"', 'psk="12345678"', 'key_mgmt=WPA-PSK SAE', 'ieee80211w=1'), HEAD + '\n', net('ssid="T"', 'psk="12345678"', 'key_mgmt=WPA-PSK SAE', 'ieee80211w=1').lstrip('\n') + '\n'),
        'a hidden WPA3 network keeps scan_ssid with ours': (HEAD + net('ssid="H"', 'scan_ssid=1', 'sae_password="pw"', 'key_mgmt=SAE', 'ieee80211w=2'), HEAD + '\n', net('ssid="H"', 'scan_ssid=1', 'sae_password="pw"', 'key_mgmt=SAE', 'ieee80211w=2').lstrip('\n') + '\n'),
        'a hidden WPA2 network keeps scan_ssid with stock': (HEAD + net('ssid="H"', 'scan_ssid=1', 'psk="12345678"', 'key_mgmt=WPA-PSK'), HEAD + net('ssid="H"', 'scan_ssid=1', 'psk="12345678"', 'key_mgmt=WPA-PSK'), ''),
        'Enhanced Open': (HEAD + net('ssid="O"', 'key_mgmt=OWE', 'ieee80211w=2'), HEAD + '\n', net('ssid="O"', 'key_mgmt=OWE', 'ieee80211w=2').lstrip('\n') + '\n'),
        'enterprise': (HEAD + net('ssid="Corp"', 'key_mgmt=WPA-EAP', 'eap=PEAP', 'identity="me"', 'password="x"', 'phase2="auth=MSCHAPV2"'), HEAD + '\n',
                       net('ssid="Corp"', 'key_mgmt=WPA-EAP', 'eap=PEAP', 'identity="me"', 'password="x"', 'phase2="auth=MSCHAPV2"').lstrip('\n') + '\n'),
        'a PSK network with PMF is ours': (HEAD + net('ssid="P"', 'psk="12345678"', 'key_mgmt=WPA-PSK', 'ieee80211w=1'), HEAD + '\n', net('ssid="P"', 'psk="12345678"', 'key_mgmt=WPA-PSK', 'ieee80211w=1').lstrip('\n') + '\n'),
        'an unknown key is ours': (HEAD + net('ssid="U"', 'key_mgmt=NONE', 'mem_only_psk=1'), HEAD + '\n', net('ssid="U"', 'key_mgmt=NONE', 'mem_only_psk=1').lstrip('\n') + '\n'),
        'a WEP network stays with stock': (HEAD + net('ssid="W"', 'key_mgmt=NONE', 'wep_key0=0123456789', 'wep_tx_keyidx=0', 'auth_alg=OPEN SHARED'), HEAD + net('ssid="W"', 'key_mgmt=NONE', 'wep_key0=0123456789', 'wep_tx_keyidx=0', 'auth_alg=OPEN SHARED'), ''),
        'a brace in a value': (HEAD + net('ssid="a}b"', 'key_mgmt=NONE') + SAE, HEAD + net('ssid="a}b"', 'key_mgmt=NONE') + '\n', SAE.lstrip('\n') + '\n'),
        'comments and blank lines in a block': (HEAD + '\nnetwork={\n\t# a note\n\n\tssid="C"\n\tkey_mgmt=NONE\n}\n', HEAD + '\nnetwork={\n\t# a note\n\n\tssid="C"\n\tkey_mgmt=NONE\n}\n', ''),
        'indented block': (HEAD + '\n  network={\n  ssid="I"\n  key_mgmt=NONE\n  }\n', HEAD + '\n  network={\n  ssid="I"\n  key_mgmt=NONE\n  }\n', ''),
        'no networks': (HEAD, HEAD, ''),
        'empty file': ('', '', ''),
        'a block without key_mgmt': (HEAD + net('ssid="N"', 'psk="12345678"'), HEAD + net('ssid="N"', 'psk="12345678"'), ''),
        'an empty key_mgmt': (HEAD + net('ssid="N"', 'key_mgmt='), HEAD + '\n', net('ssid="N"', 'key_mgmt=').lstrip('\n') + '\n'),
        'a line without =': (HEAD + net('ssid="N"', 'garbage'), HEAD + '\n', net('ssid="N"', 'garbage').lstrip('\n') + '\n'),
        'no newline at the end': (HEAD + SAE.rstrip('\n'), HEAD + '\n', SAE.lstrip('\n')),
        'a block that never ends (a cut file)': (HEAD + '\nnetwork={\n\tssid="x"\n', HEAD + '\n', ''),
    }
    for name, (src, want_stock, want_ours) in cases.items():
        r, s, o, term = split(src)
        expect(r == 0 and s == want_stock and o == want_ours and term, f'{name}: stock {s!r} ours {o!r}')
        expect((s, o) == ref(src), f'{name}: the reference model agrees')
    # the two outputs together hold every network once; stock's part splits to itself
    src = HEAD + HOME + SAE + OPEN + net('ssid="O"', 'key_mgmt=OWE', 'ieee80211w=2')
    r, s, o, _ = split(src)
    r2, s2, o2, _ = split(s)
    expect(r2 == 0 and s2 == s and o2 == '' and s.count('network={') + o.count('network={') == src.count('network='), 'every network is in exactly one output, and the stock part needs no second split')
    # the size
    exact = HEAD + HOME
    r, s, o, _ = split(exact, cap=len(exact) + 1)
    expect(r == 0 and s == exact, 'an output that just fits')
    r, s, o, _ = split(exact, cap=len(exact))
    expect(r == -1, 'an output that is one byte short is refused')
    r, s, o, _ = split(HEAD + SAE, cap=len(SAE.lstrip('\n')))
    expect(r == -1, 'ours too small is refused')
    # a random corpus against the model
    import random
    rnd = random.Random(7)
    pool = ['ssid="x"', 'psk="12345678"', 'key_mgmt=NONE', 'key_mgmt=WPA-PSK', 'key_mgmt=SAE', 'key_mgmt=WPA-PSK SAE', 'key_mgmt=OWE', 'key_mgmt=WPA-EAP', 'key_mgmt=NONE WPA-PSK', 'priority=3', 'scan_ssid=1',
            'ieee80211w=2', 'sae_password="a"', 'eap=TTLS', 'identity="u"', 'proto=RSN', 'pairwise=CCMP', 'disabled=1', 'wep_key0=abcde', 'foo=bar', 'bssid=00:11:22:33:44:55', '# c', '']
    bad = 0
    for _ in range(120):
        src = HEAD
        for _ in range(rnd.randint(0, 4)): src += net(*[rnd.choice(pool) for _ in range(rnd.randint(1, 5))])
        r, s, o, term = split(src)
        if r != 0 or (s, o) != ref(src) or not term: bad += 1
    expect(bad == 0, f'120 random configurations split as the model says ({bad} differ)')


# ---------------------------------------------------------------------------------------------------------------------------------------------------------------- the supplicant

class Supp:
    """A scripted wpa_supplicant: the commands the page sends, the networks it keeps (saved to a configuration text as hostap writes it), the scan, the state."""
    STOCK_KM = 'WPA-PSK WPA-EAP IEEE8021X NONE WPA-NONE FT-PSK FT-EAP WPA-PSK-SHA256 WPA-EAP-SHA256'
    OURS_KM = STOCK_KM + ' SAE FT-SAE OWE'
    HEAD = 'ctrl_interface=/var/run/wpa_supplicant\nctrl_interface_group=0\nupdate_config=1\n'

    def __init__(self, ours=True, scan=(), known=()):
        self.ours, self.alive, self.scan, self.log = ours, True, list(scan), []
        self.nets, self.next = {}, 0
        for ssid, fields in known:
            f = dict(fields); dis = int(f.pop('disabled', '0'))
            self.nets[self.next] = dict(ssid=ssid, f=f, dis=dis); self.next += 1
        self.state, self.cur, self.ip = 'DISCONNECTED', None, None
        self.refuse, self.failed, self.temp, self.saves, self.copy = set(), set(), set(), 0, True

    def conf_text(self):
        out = self.HEAD
        for i, n in self.nets.items():
            out += '\nnetwork={\n'
            ssid = n['ssid']
            out += (f'\tssid="{ssid.decode()}"\n' if ssid.isascii() and all(32 <= c < 127 and c not in (34, 92) for c in ssid) else f'\tssid={ssid.hex()}\n')
            for k, v in n['f'].items(): out += f'\t{k}={v}\n'
            if n['dis']: out += '\tdisabled=1\n'
            out += '}\n'
        return out

    def handle(self, cmd, m):
        self.log.append(cmd)
        if not self.alive: return None
        w = cmd.split(' ', 3)
        c = w[0]
        if cmd in self.failed or c in self.failed: return 'FAIL\n'
        if c == 'PING': return 'PONG\n'
        if c == 'STATUS':
            if self.cur is None or self.state == 'DISCONNECTED': return f'wpa_state={self.state}\naddress=aa:bb:cc:dd:ee:ff\n'
            return status_text(self.state, self.nets[self.cur]['ssid'], self.cur, self.ip)
        if c == 'LIST_NETWORKS':   # (hostap: LAST_ID=n lists the networks after n; the reply is cut at 4095 bytes, at a whole line)
            last = int(w[1][8:]) if len(w) > 1 and w[1].startswith('LAST_ID=') else -1
            head = 'network id / ssid / bssid / flags\n'
            out = head
            for line in list_text([(i, n['ssid'], ('[CURRENT]' if i == self.cur and self.state != 'DISCONNECTED' else '') + ('[DISABLED]' if n['dis'] else '') + ('[TEMP-DISABLED]' if i in self.temp else '')) for i, n in self.nets.items() if i > last]).split('\n')[1:-1]:
                if len(out) + len(line) + 1 > 4095: break
                out += line + '\n'
            return out
        if c == 'GET_CAPABILITY': return (self.OURS_KM if self.ours else self.STOCK_KM) + '\n'
        if c == 'GET_NETWORK': return (str(self.nets[int(w[1])]['dis']) if w[2] == 'disabled' else self.nets[int(w[1])]['f'].get(w[2], 'FAIL')) + '\n'
        if c == 'SCAN': return 'OK\n'
        if c == 'SCAN_RESULTS': return scan_text(self.scan)
        if c == 'ADD_NETWORK':
            self.nets[self.next] = dict(ssid=b'', f={}, dis=1); self.next += 1; return f'{self.next - 1}\n'   # (hostap adds a network disabled)
        if c == 'SET_NETWORK':
            nid, key, val = int(w[1]), w[2], cmd.split(' ', 3)[3]
            if key in self.refuse: return 'FAIL\n'
            if key == 'ssid': self.nets[nid]['ssid'] = bytes.fromhex(val)
            else: self.nets[nid]['f'][key] = val.replace('"', '', 0)
            return 'OK\n'
        if c == 'ENABLE_NETWORK':
            for i, n in self.nets.items():
                if w[1] == 'all' or int(w[1]) == i: n['dis'] = 0
            return 'OK\n'
        if c == 'DISABLE_NETWORK':
            self.nets[int(w[1])]['dis'] = 1
            if self.cur == int(w[1]): self.state = 'DISCONNECTED'
            return 'OK\n'
        if c == 'SELECT_NETWORK':
            self.cur, self.state = int(w[1]), 'ASSOCIATING'
            for i, n in self.nets.items(): n['dis'] = int(i != self.cur)   # hostap: every other network is disabled
            return 'OK\n'
        if c == 'REMOVE_NETWORK':
            self.nets.pop(int(w[1]), None)
            if self.cur == int(w[1]): self.cur, self.state = None, 'DISCONNECTED'
            return 'OK\n'
        if c == 'DISCONNECT':
            self.state = 'DISCONNECTED'; return 'OK\n'
        if c == 'SAVE_CONFIG':
            self.saves += 1
            m.fs[WF_COPY if self.copy else WF_CONF] = self.conf_text().encode()
            return 'OK\n'
        return 'UNKNOWN COMMAND\n'


WF_COPY, WF_CONF, WF_OURS = '/tmp/m1plus-wpa.conf', '/mnt/data/wpa_supplicant.conf', '/mnt/data/m1plus/wifi-networks'
SOCK_FD, PID = 41, 4242


class SM(Lib):
    """A base machine with the control socket (a datagram socket the scripted supplicant answers), the stock Wi-Fi switch scripted; a stock text dialog (navigator_to dialog/kb...) is only recorded and cancelled (the page uses none)."""
    def __init__(self, supp=None):
        super().__init__()
        self.supp, self.sock = supp or Supp(), []
        self.fail_sock, self.pending, self.sel_out = set(), None, None
        self.dirs |= {'/mnt/data', '/mnt/data/m1plus', '/tmp'}

    def _hook(self, u, address, size, _):
        name = self.handlers.get(address, '')
        a0, a1, a2, a3, sp = u.reg_read_batch((UC_MIPS_REG_A0, UC_MIPS_REG_A1, UC_MIPS_REG_A2, UC_MIPS_REG_A3, UC_MIPS_REG_SP))
        ret = None
        if name == 'socket':
            self.sock.append(('socket', a0, a1, a2)); ret = 0xffffffff if 'socket' in self.fail_sock else SOCK_FD
        elif name == 'bind':
            path = self.read_cstr(a1 + 2); self.sock.append(('bind', self.word(a1) & 0xffff, path, a2)); ret = 0xffffffff if 'bind' in self.fail_sock else 0
        elif name == 'connect':
            path = self.read_cstr(a1 + 2); self.sock.append(('connect', self.word(a1) & 0xffff, path, a2)); ret = 0xffffffff if 'connect' in self.fail_sock or not self.supp.alive else 0
        elif name == 'send':
            cmd = self.read_cstr(a1)[:a2]; self.sock.append(('send', a0, cmd, a3))
            self.pending = None if 'send' in self.fail_sock else self.supp.handle(cmd, self)
            ret = 0xffffffff if 'send' in self.fail_sock else a2
        elif name == 'select':
            fds = self.word(a1 + 4 * (SOCK_FD >> 5)); tvp = self.word(sp + 16); tv = (self.word(tvp), self.word(tvp + 4))
            self.sock.append(('select', a0, bool(fds >> (SOCK_FD & 31) & 1), tv)); ret = 1 if self.pending is not None and 'select' not in self.fail_sock else 0
        elif name == 'recv':
            data = (self.pending or '').encode('latin-1')[:max(a2, 0)]
            self.u.mem_write(a1, data); self.sock.append(('recv', a0, a2, len(data))); self.pending = None; ret = len(data)
        elif name == 'getpid':
            ret = PID
        elif name == 'close' and a0 == SOCK_FD:
            self.sock.append(('close', a0)); ret = 0
        elif name == 'unlink' and self.read_cstr(a0).startswith('/tmp/m1plus-wc-'):
            self.sock.append(('unlink', self.read_cstr(a0))); ret = 0
        elif name == 'wifi_switch':
            on = self.u.mem_read(pod.DATA['WIFI_FLAG'][0], 1)[0]
            self.sock.append(('wifi_switch', a0, on)); self.u.mem_write(pod.DATA['WIFI_FLAG'][0], bytes([0 if on else 1])); ret = 0
            if not on: self.supp.alive = True
        elif name == 'navigator_to' and self.read_cstr(a0).startswith('dialog/kb'):
            self.sock.append(('dialog', self.read_cstr(a0))); ret = 1
        if ret is None: return super()._hook(u, address, size, _)
        u.reg_write(UC_MIPS_REG_V0, ret & 0xffffffff); u.reg_write(UC_MIPS_REG_PC, u.reg_read(UC_MIPS_REG_RA))


def ctrl_tests(ctx):
    expect = ctx.expect
    supp = Supp(scan=[(-50, '[ESS]', b'x')])
    m = SM(supp)
    rep = m.buf(256)

    def send(text, size=256, mm=None):
        mm = mm or m; mm.sock = []; mm.supp.log = []
        r = mm.call(PSYMS['wf_cmd'], a0=mm.put(text.encode()), a1=rep, a2=size, count=200000)
        return struct.unpack('<i', struct.pack('<I', r))[0], mm.read_cstr(rep)

    n, text = send('STATUS')
    expect(n == len(text) and text.startswith('wpa_state=DISCONNECTED'), f'wf_cmd returns the reply and its length ({n})')
    s = m.sock
    expect([x[0] for x in s] == ['socket', 'unlink', 'bind', 'connect', 'send', 'select', 'recv', 'close', 'unlink'], f'one datagram exchange: {[x[0] for x in s]}')
    expect(s[0] == ('socket', 1, 1, 0), 'AF_UNIX and SOCK_DGRAM (1 on MIPS), as wpa_ctrl')
    expect(s[1] == ('unlink', f'/tmp/m1plus-wc-{PID}') and s[2][1:3] == (1, f'/tmp/m1plus-wc-{PID}') and s[2][3] == 2 + len(f'/tmp/m1plus-wc-{PID}') + 1, 'a private path under /tmp by pid, removed before the bind and after the close')
    expect(s[3][1:] == (1, '/var/run/wpa_supplicant/wlan0', 2 + len('/var/run/wpa_supplicant/wlan0') + 1), 'connected to the interface\'s control socket (ctrl_interface of the stock config)')
    expect(s[4][1:] == (SOCK_FD, 'STATUS', 0) and s[5] == ('select', SOCK_FD + 1, True, (1, 500000)) and s[6][1:3] == (SOCK_FD, 255) and s[8][1] == s[1][1], 'the command as it is, a wait of 1.5 s on the socket, a reply read into size - 1 bytes')
    n, text = send('SCAN_RESULTS', size=40)
    expect(n == 39 and len(text) == 39 and text == scan_text([(-50, '[ESS]', b'x')])[:39], 'a reply longer than the buffer is cut, NUL-ended')
    for what, kw in (('socket', 'socket'), ('bind', 'bind'), ('connect', 'connect'), ('send', 'send'), ('select', 'select')):
        m.fail_sock = {kw}
        n, text = send('STATUS')
        names = [x[0] for x in m.sock]
        expect(n == -1 and text == '' and names.count('socket') == 1 and (kw == 'socket' or names[-2:] == ['close', 'unlink']),
               f'{kw} fails: -1, the socket closed and the path removed: {names}')
    m.fail_sock = set()
    supp.alive = False
    n, text = send('STATUS')
    expect(n == -1 and [x[0] for x in m.sock][-2:] == ['close', 'unlink'] and not any(x[0] == 'send' for x in m.sock), 'no supplicant: connect fails at once and nothing is sent')
    supp.alive = True
    ok = lambda c: m.call(PSYMS['wf_ok'], a0=m.put(c.encode()), count=200000)
    expect(ok('SCAN') == 1 and ok('PING') == 0 and ok('NOPE') == 0, 'wf_ok: the reply must be OK (PONG and UNKNOWN COMMAND are not)')
    supp.failed = {'SCAN'}
    expect(ok('SCAN') == 0, 'FAIL is not OK')
    supp.alive = False
    expect(ok('SCAN') == 0, 'no supplicant is not OK')


def hub_tests(ctx):
    """The Wi-Fi row of the stock All System Settings hub (payload hook 21, tools/pod.py WIFIHUB_SITE, patch/wifipage.c wifi_hub_open)."""
    expect = ctx.expect
    L = sibling('lvgl')
    NAME = 'systemset/wifi_page'
    stock_demo = stock_demo_bytes()
    built = built_demo_bytes()
    w = lambda b, a: struct.unpack_from('<I', b, pod.fileoff(b, a))[0]
    site = pod.WIFIHUB_SITE
    expect(site == 0x4b1ec0 and w(stock_demo, site) == 0x0320f809 and w(built, site) >> 26 == 3 and (w(built, site) & 0x3ffffff) << 2 == PSYMS['wifi_hub_open'],
           'the build replaced stock\'s `jalr t9` (navigator_to) at 0x4b1ec0 by `jal wifi_hub_open`')
    pins = [(a, old) for a, old, what in pod.SETTINGS_PINS if 0x4b1ea0 <= a <= 0x4b1ec8]
    expect(len(pins) == 8 and all(w(stock_demo, a) == old and (a == site or w(built, a) == old) for a, old in pins) and w(built, site + 4) == 0x2484d29c,
           'the thunk\'s prologue, GOT loads, the delay slot (a0 = "systemset/wifi_page") and the result are stock\'s')
    expect(MANIFEST['hook_wifihub'] == {'addr': site, 'target': PSYMS['wifi_hub_open']}, 'the manifest records the hook')

    class LVWifiHub(L.LVN, SM):
        def __init__(self, fail_lvgl=False):
            super().__init__(albums=0)
            self.hist = []
            self.supp = Supp()
            self.u.mem_write(pod.DATA['WIFI_FLAG'][0], b'\1')
            if fail_lvgl:
                self.windows['m1plus_lvgl'] = 0

        def call(self, *a, **k):
            r = super().call(*a, **k)
            self.hist += self.calls
            return r

    def hub(kill=False, bad=False):
        m = LVWifiHub(fail_lvgl=bad)
        if kill: m.present.add('/mnt/mmc/m1plus-off')
        r = m.call(PSYMS['wifi_hub_open'], a0=m.cstr(NAME), count=200000000)
        return m, struct.unpack('<i', struct.pack('<I', r))[0]

    m, r = hub()
    expect(r == 0 and ('window_open', 'm1plus_lvgl') in m.hist and not [c for c in m.hist if c[0] == 'navigator_to'], 'the hub row opens LVGL Wi-Fi, without stock')
    m, r = hub(kill=True)
    expect(('window_open', 'm1plus_lvgl') not in m.hist and [c for c in m.hist if c[0] == 'navigator_to'] == [('navigator_to', NAME)], 'with the kill switch the stock page opens (the route for WEP)')
    m, r = hub(bad=True)
    expect([c for c in m.hist if c[0] == 'navigator_to'] == [('navigator_to', NAME)], 'a page that will not open falls back to stock navigator_to with its argument')


SECTIONS = [text_tests, security_tests, scan_tests, split_tests, ctrl_tests, hub_tests]
