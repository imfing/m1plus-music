"""LVGL Wi-Fi, Bluetooth, and Subsonic Server / Sign-In suites (patch/lvwifi.c, patch/lvbt.c, patch/lvndsrv.c):
   - lvwifi_open: Wi-Fi list, switch toggle, Info sub-view (Auto-Join, Forget), Password sub-view (lvkb + eye toggle +
     join & save), Other Network + Security picker sub-views, clean sub-view push/pop and teardown.
   - lvbt_open: Bluetooth list, bs_open / bs_tick / bs_close lifecycle, Audio Codec picker (bs_codec_set), Sync Volume
     switch, paired device info sub-view (Connect/Disconnect, Headset Volume, Forget).
   - lvndsrv_open / lvndlogin_open: Subsonic Server page (URL/Username/Password -> Sign In, Sync Now, Sign Out confirm)
     and standalone Sign In flow (3 LVC_FIELD rows + embedded lvkb Next -> Next -> Sign In, trial ping, save & sync)."""
import os, struct
from PIL import Image
from harness import *   # noqa: F401,F403
import pod, pod_pages as P

L = sibling('lvgl')
WF = sibling('wifipage')
BT = sibling('btset')
ND = sibling('ndflow')
NF = sibling('ndfolders')
SD = sibling('sbdl')
SA, SS = ND.SA, ND.SS
BIG = 200000000
XX = os.path.join(WORK, 'rootfs', 'release', 'assets', 'default', 'raw', 'images', 'xx')
ROUTE_FILE = '/proc/net/route'
ROUTE_TEXT = (
    b'Iface\tDestination\tGateway \tFlags\tRefCnt\tUse\tMetric\tMask\t\tMTU\tWindow\tIRTT\n'
    b'wlan0\t00000000\t0101A8C0\t0003\t0\t0\t0\t00000000\t0\t0\t0\n'
)

# QWERTY key centers on the embedded LVGL keyboard (pad top = 450 - 180 = 270; K_PAD = 6, K_PITCH = 44)
_KB_ROWS = (
    ('qwertyuiop', 2, 294),
    ('asdfghjkl', 18, 338),
    ('zxcvbnm', 50, 382),
)
KB_XY = {ch: (x0 + i * 32 + 14, y) for row, x0, y in _KB_ROWS for i, ch in enumerate(row)}
KB_GO_XY = (282, 426)


def _load_nav_images(m):
    for p in os.listdir(XX):
        if p.startswith(('ah_nav_', 'pod_c', 'qk_')) and p.endswith('.png'):
            with Image.open(os.path.join(XX, p)) as im:
                m.images.setdefault(p[:-4], (*im.size, im.convert('RGBA').tobytes()))


def _rest(m):
    """Advance past slide/switch animations even while an ambient spinner is active."""
    m.tick(18)


def _type_str(m, s):
    for ch in s.lower():
        x, y = KB_XY[ch]
        m.tap_at(x, y)
    _rest(m)


# Wi-Fi (patch/lvwifi.c)
class LVWifi(L.LVN, WF.SM):
    def __init__(self, supp=None, wifi_on=1, bt_on=0, confirm=True):
        super().__init__(albums=0)
        self.supp = supp or WF.Supp()
        self.u.mem_write(pod.DATA['WIFI_FLAG'][0], bytes([wifi_on]))
        self.u.mem_write(pod.DATA['BT_FLAG'][0], bytes([bt_on]))
        self.confirm_yes = confirm
        self.fs[ROUTE_FILE] = ROUTE_TEXT
        _load_nav_images(self)

    def open_wifi(self):
        self.calls = []
        r = struct.unpack('<i', struct.pack('<I', self.call(PSYMS['lvwifi_open'], count=BIG)))[0]
        opened = list(self.calls)
        self.tick(18)
        return r, opened


def _lvwi_title(m):
    ptr = m.word(PSYMS['lvwi_s'] + 4)
    return undo(m.read_cstr(ptr)) if ptr else ''


def _lvwi_rows(m):
    count = m.word(PSYMS['lvwi_s'] + 4 + 16)
    buf = m.alloc(64)
    out = []
    for i in range(count):
        m.u.mem_write(buf, bytes(64))
        m.call(PSYMS['lvwi_item'], a0=i, a1=buf, count=2000000)
        kind = m.u.mem_read(buf, 1)[0]
        tail = m.u.mem_read(buf + 1, 1)[0]
        title = undo(m.read_cstr(m.word(buf + 4))) if m.word(buf + 4) else ''
        sub = undo(m.read_cstr(m.word(buf + 8))) if m.word(buf + 8) else ''
        val = struct.unpack_from('<i', m.u.mem_read(buf + 24, 4), 0)[0]
        out.append((kind, tail, val, title, sub))
    return out


def wifi_tests(ctx):
    """LVGL Wi-Fi: list + supplicant poll, Info sub-view (Auto-Join), Password join, Other + Security picker, switch."""
    expect = ctx.expect

    def make_supp():
        s = WF.Supp(
            ours=True,
            scan=[
                (-45, '[WPA2-PSK-CCMP][ESS]', b'Home'),
                (-55, '[WPA2-PSK-CCMP][ESS]', b'Cafe'),
                (-65, '[ESS]', b'OpenNet'),
            ],
            known=[(b'Home', {'key_mgmt': 'WPA-PSK', 'psk': '"secret123"'})],
        )
        s.state, s.cur, s.ip = 'COMPLETED', 0, '192.168.1.20'
        return s

    # The scan half-way through a press may reorder the list or just change signal bars.
    for first, second in [(-69, -42), (-52, -65)]:
        s = WF.Supp(scan=[(-45, '[ESS]', b'First'), (-65, '[ESS]', b'Second')])
        m = LVWifi(supp=s)
        m.open_wifi()
        y = _lvwi_row_y(m, 'First')
        m.tick(6, us=260000)
        s.scan = [(first, '[ESS]', b'First'), (second, '[ESS]', b'Second')]
        s.log.clear()
        m.point('down', 120, y)
        m.tick(17)
        moved = first < second
        expect((_lvwi_row_y(m, 'First') != y) == moved, 'scan updates ordering while held')
        m.point('up', 120, y)
        m.tick(6)
        sent = [c for c in s.log if ' ssid ' in c or c.startswith('SELECT_NETWORK')]
        expect(sent == ([] if moved else ['SET_NETWORK 0 ssid 4669727374', 'SELECT_NETWORK 0']),
               f'only a press still on First may connect after refresh ({sent})')
        m.destroy()

    # 1. Open list, verify "Networks" header, open Info for Home, toggle Auto-Join, pop back, toggle Wi-Fi switch off
    m = LVWifi(supp=make_supp(), wifi_on=1)
    r, calls = m.open_wifi()
    expect(r == 0 and ('window_open', 'm1plus_lvgl') in calls, f'lvwifi_open opens in LVGL ({r}, {calls[:4]})')
    expect('STATUS' in m.supp.log and 'LIST_NETWORKS' in m.supp.log and 'SCAN_RESULTS' in m.supp.log,
           f'initial poll reads STATUS/LIST_NETWORKS/SCAN_RESULTS ({m.supp.log[:6]})')
    rows = _lvwi_rows(m)
    expect(any(k == 1 and t == 'Networks' for k, _, _, t, _ in rows),
           f'WF_LIST uses "Networks" header ({rows})')
    # Connected network Home is row 1 (collapsed y0=60 -> y = 60 + 52 + 26 = 138); info button (i) at x = 290
    m.supp.log.clear()
    calls = m.tap_at(290, 138); _rest(m)
    expect('navigator_back' not in [c[0] for c in calls], 'tapping (i) pushes WF_INFO internally')
    # On WF_INFO (compact navbar y0=60): Forget(52) + Gap(16) + Sec(52) + IP(52) + GW(52) + Gap(16) + Auto-Join(52)
    # Auto-Join row center: 60 + 52 + 16 + 52 + 52 + 52 + 16 + 26 = 326
    m.tap_at(160, 326); _rest(m)
    expect('DISABLE_NETWORK 0' in m.supp.log and 'SAVE_CONFIG' in m.supp.log,
           f'Auto-Join switch sends DISABLE_NETWORK 0 and SAVE_CONFIG ({m.supp.log})')
    # Back pops WF_INFO -> WF_LIST without closing window
    calls = m.tap_at(30, 25); _rest(m)
    expect('navigator_back' not in [c[0] for c in calls], f'Back pops WF_INFO to WF_LIST ({calls})')
    # Toggle Wi-Fi switch (row 0, collapsed y0=60 -> y = 60 + 26 = 86)
    m.sock.clear()
    m.tap_at(160, 86); _rest(m)
    expect(any(s[0] == 'wifi_switch' for s in m.sock) and m.u.mem_read(pod.DATA['WIFI_FLAG'][0], 1)[0] == 0,
           f'Wi-Fi switch calls wifi_switch(1) and turns Wi-Fi off ({m.sock})')
    # Back at root closes window
    calls = m.tap_at(30, 25)
    expect('navigator_back' in [c[0] for c in calls], f'Back at WF_LIST closes window ({calls})')
    m.destroy()
    expect(not m.bitmaps, f'Wi-Fi destroy frees all bitmaps ({m.bitmaps})')

    # 2. Password sub-view (WF_PASS): tap Cafe -> type 8-char password -> eye toggle -> Join
    m = LVWifi(supp=make_supp(), wifi_on=1)
    r, _ = m.open_wifi()
    expect(r == 0, 'lvwifi_open succeeds for password flow')
    # WF_LIST (y0=60): Switch(52) + Home(52) + Networks hdr(34) + Cafe(52) -> Cafe center = 60 + 52 + 52 + 34 + 26 = 224
    m.supp.log.clear()
    m.tap_at(120, 224); _rest(m)
    _type_str(m, 'aaaaaaaa')
    m.tap_at(*KB_GO_XY); _rest(m)
    expect('ADD_NETWORK' in m.supp.log and any('psk "aaaaaaaa"' in c for c in m.supp.log)
           and any(c.startswith('SELECT_NETWORK ') for c in m.supp.log) and 'SAVE_CONFIG' in m.supp.log,
           f'WF_PASS joins secured network via wifictl ({m.supp.log})')
    m.destroy()

    # 3. Other Network (WF_OTHER) + Security picker (WF_SEC): title "Join Wi-Fi Network" & join open hidden network
    m = LVWifi(supp=make_supp(), wifi_on=1)
    r, _ = m.open_wifi()
    expect(r == 0, 'lvwifi_open succeeds for hidden network flow')
    # Other... row: 60 + 52(sw) + 52(Home) + 34(hdr) + 52(Cafe) + 52(OpenNet) + 26 = 328
    m.supp.log.clear()
    m.tap_at(120, 328); _rest(m)
    expect(_lvwi_title(m) == 'Join Wi-Fi Network', f'WF_OTHER title is Join Wi-Fi Network ({_lvwi_title(m)!r})')
    _type_str(m, 'hid')
    # Security row on WF_OTHER: y0(60) + Name field(60) + Gap(16) + 26 = 162 -> pushes WF_SEC
    m.tap_at(120, 162); _rest(m)
    # Row 0 (None) on WF_SEC: y0(60) + 26 = 86 -> pops back to WF_OTHER with Security=None
    m.tap_at(120, 86); _rest(m)
    m.tap_at(*KB_GO_XY); _rest(m)
    expect(any('scan_ssid 1' in c for c in m.supp.log) and any('key_mgmt NONE' in c for c in m.supp.log)
           and any('ssid 486964' in c for c in m.supp.log),
           f'WF_OTHER + WF_SEC joins open hidden network with scan_ssid=1 ({m.supp.log})')
    m.destroy()

    # 4. Joining row renders single-line LVC_TAIL_WIFI (7) with joining spinner flag (val & 64) and no subtitle
    sj = make_supp()
    sj.state, sj.cur, sj.ip = 'ASSOCIATING', 0, ''
    m = LVWifi(supp=sj, wifi_on=1)
    r, _ = m.open_wifi()
    expect(r == 0, 'lvwifi_open succeeds for joining row check')
    jrows = _lvwi_rows(m)
    home = next((row for row in jrows if row[3] == 'Home'), None)
    expect(home is not None and home[1] == 7 and (home[2] & 64) != 0 and home[4] == '',
           f'joining Wi-Fi row uses single-line LVC_TAIL_WIFI with val&64 ({home})')
    m.destroy()
    expect(not m.bitmaps, f'joining Wi-Fi destroy frees all bitmaps ({m.bitmaps})')


def _lvwi_row_y(m, title):
    """Screen y center of the first row matching title on collapsed WF_LIST (y0 = 60)."""
    y = 60
    for kind, _, _, t, _ in _lvwi_rows(m):
        if t == title:
            return y + 26
        y += 34 if kind == 1 else 16 if kind == 3 else 52
    raise AssertionError(f'row {title!r} not found in {_lvwi_rows(m)}')


def wifi_files_and_join_tests(ctx):
    """LVGL Wi-Fi config split/save, Auto-Join preservation across select, and failed/wrong-password join cleanup
    (patch/lvwifi.c:180-283, 420-435)."""
    expect = ctx.expect
    WF_CONF, WF_COPY, WF_OURS = WF.WF_CONF, WF.WF_COPY, WF.WF_OURS
    SCAN = [
        (-45, '[WPA2-PSK-CCMP][ESS]', b'Home'),
        (-52, '[WPA2-PSK-CCMP][ESS]', b'Cafe'),
        (-55, '[ESS]', b'Cafe Open'),
        (-60, '[WPA2-SAE-CCMP][ESS]', b'Safe'),
        (-66, '[RSN-OWE-CCMP][ESS]', b'Owe'),
    ]
    KNOWN = [(b'Home', [('psk', '"secret123"'), ('key_mgmt', 'WPA-PSK'), ('priority', '5')])]

    class LVWifiTrack(LVWifi):
        def __init__(self, supp=None, copy=True, conf=None, ours=None, **kw):
            super().__init__(supp=supp or WF.Supp(ours=True, scan=SCAN, known=KNOWN), **kw)
            self.hist = []
            self.supp.copy = copy
            base = conf if conf is not None else (
                WF.Supp.HEAD + '\nnetwork={\n\tssid="Home"\n\tpsk="secret123"\n\tkey_mgmt=WPA-PSK\n\tpriority=5\n}\n'
            )
            self.fs[WF_CONF] = base.encode() if isinstance(base, str) else base
            if copy:
                self.fs[WF_COPY] = self.fs[WF_CONF]
            if ours is not None:
                self.fs[WF_OURS] = ours

        def call(self, *a, **k):
            r = super().call(*a, **k)
            self.hist += self.calls
            return r

        def toasts(self):
            return [undo(c[1]) for c in self.hist if c[0] == 'toast']

        def wf_ticks(self, n):
            for _ in range(n):
                self.tick(1, us=260_000)

    def open_track(**kw):
        m = LVWifiTrack(**kw)
        r, _ = m.open_wifi()
        assert r == 0, f'lvwifi_open failed ({r})'
        return m

    def join_pass(m, name, pw):
        m.tap_at(120, _lvwi_row_y(m, name))
        _rest(m)
        _type_str(m, pw)
        m.tap_at(*KB_GO_XY)
        _rest(m)

    # 1. lvwi_files / lvwi_save: copy mode writes wifi-networks BEFORE stock wpa_supplicant.conf via atomic rename
    m = open_track()
    m.supp.log.clear()
    m.hist.clear()
    join_pass(m, 'Safe', 'wpapassw')
    m.tap_at(120, _lvwi_row_y(m, 'Cafe Open'))
    _rest(m)
    real, ours = m.fs[WF_CONF].decode(), m.fs[WF_OURS].decode()
    expect(real.count('network={') == 2 and 'ssid="Home"' in real and 'ssid="Cafe Open"' in real
           and 'Safe' not in real and 'SAE' not in real
           and ours.count('network={') == 1 and 'ssid="Safe"' in ours and 'key_mgmt=SAE' in ours,
           f'copy mode splits stock networks into WF_CONF and SAE into WF_OURS ({real!r} / {ours!r})')
    renames = [c for c in m.hist if c[0] == 'rename' and c[2] in (WF_CONF, WF_OURS)]
    expect([c[2] for c in renames][:2] == [WF_OURS, WF_CONF]
           and all(c[1] == c[2] + '.tmp' for c in renames),
           f'atomic temp+rename writes WF_OURS before WF_CONF ({renames[:4]})')
    m.destroy()

    # 2. lvwi_files / lvwi_save: real-file mode (no WF_COPY) appends new ours-only networks onto existing WF_OURS
    old_ours = b'network={\n\tssid="Old3"\n\tkey_mgmt=SAE\n\tsae_password="x"\n}\n\n'
    m = open_track(copy=False, ours=old_ours)
    m.supp.log.clear()
    m.hist.clear()
    join_pass(m, 'Safe', 'wpapassw')
    real, ours = m.fs[WF_CONF].decode(), m.fs[WF_OURS].decode()
    renames = [c for c in m.hist if c[0] == 'rename' and c[2] in (WF_CONF, WF_OURS)]
    expect('Safe' not in real and real.startswith(WF.Supp.HEAD)
           and ours.count('network={') == 2 and 'ssid="Old3"' in ours and 'ssid="Safe"' in ours
           and [c[2] for c in renames][:2] == [WF_OURS, WF_CONF],
           f'real-file mode appends Safe to existing WF_OURS before rewriting WF_CONF ({ours!r}, {renames[:4]})')
    m.destroy()

    # 3. lvwi_files size limits (>12 KB input & >12 KB append) and non-fatal write failure
    supp_big = WF.Supp(ours=True, scan=SCAN, known=KNOWN)
    supp_big.HEAD = 'ctrl_interface=/var/run/wpa_supplicant\n' + '# pad\n' * 3000
    m = open_track(supp=supp_big)
    before = m.fs[WF_CONF]
    m.supp.log.clear()
    m.tap_at(120, _lvwi_row_y(m, 'Cafe Open'))
    _rest(m)
    expect(m.fs[WF_CONF] == before and WF_OURS not in m.fs and 'SELECT_NETWORK 1' in m.supp.log,
           'oversize (>12 KB) conf is not split/written, but SELECT_NETWORK still succeeds')
    m.destroy()

    pad_ours = b'# pad\n' * 2040  # 12240 bytes -> appending Safe exceeds LVWI_CONF_MAX (12288)
    m = open_track(copy=False, ours=pad_ours)
    m.supp.log.clear()
    m.hist.clear()
    join_pass(m, 'Safe', 'wpapassw')
    expect(m.fs[WF_OURS] == pad_ours and not [c for c in m.hist if c[0] == 'rename' and c[2] in (WF_CONF, WF_OURS)]
           and 'SELECT_NETWORK 1' in m.supp.log,
           'oversize append in real-file mode aborts without corrupting WF_OURS and still selects network')
    m.destroy()

    m = open_track()
    before_conf = m.fs[WF_CONF]
    m.fail.add(('write', WF_OURS + '.tmp'))
    m.supp.log.clear()
    m.hist.clear()
    m.tap_at(120, _lvwi_row_y(m, 'Cafe Open'))
    _rest(m)
    expect(m.fs[WF_CONF] == before_conf and 'SELECT_NETWORK 1' in m.supp.log and not m.toasts(),
           'failed WF_OURS temp write aborts before overwriting WF_CONF and still selects network')
    m.destroy()

    # 4. Auto-Join preserved across join/select (lvwi_snap_off / lvwi_reenable -> ENABLE_NETWORK all + DISABLE_NETWORK)
    supp_aj = WF.Supp(
        ours=True, scan=SCAN,
        known=KNOWN + [(b'Cafe Open', [('key_mgmt', 'NONE'), ('disabled', '1')]), (b'Far', [('key_mgmt', 'NONE')])],
    )
    m = open_track(supp=supp_aj)
    m.supp.log.clear()
    m.tap_at(120, _lvwi_row_y(m, 'Home'))
    _rest(m)
    cm = m.supp.log
    sel_i = cm.index('SELECT_NETWORK 0')
    expect(cm[sel_i - 1] == 'LIST_NETWORKS' and cm[sel_i + 1:sel_i + 3] == ['ENABLE_NETWORK all', 'DISABLE_NETWORK 1']
           and [n['dis'] for n in supp_aj.nets.values()] == [0, 1, 0],
           f'selecting known network snapshots off-map and restores Auto-Join ({cm[sel_i - 1:sel_i + 4]})')
    m.destroy()

    # Joining a new network also preserves Auto-Join flags on existing saved networks
    supp_new = WF.Supp(
        ours=True, scan=SCAN,
        known=KNOWN + [(b'Far', [('key_mgmt', 'NONE'), ('disabled', '1')])],
    )
    m = open_track(supp=supp_new)
    m.supp.log.clear()
    m.tap_at(120, _lvwi_row_y(m, 'Cafe Open'))
    _rest(m)
    expect([n['dis'] for n in supp_new.nets.values()] == [0, 1, 0]
           and 'ENABLE_NETWORK all' in m.supp.log and 'DISABLE_NETWORK 1' in m.supp.log,
           f'joining new network keeps existing Auto-Join states ({[n["dis"] for n in supp_new.nets.values()]})')
    m.destroy()

    # F1-40 & F1-100: Auto-Join survives beyond 16 known networks and across paginated LIST_NETWORKS LAST_ID=
    for count, step, label in ((40, 4, 'F1-40'), (100, 3, 'F1-100')):
        known_many = list(KNOWN) + [
            ((f'N{i:02d}'.encode() + b'x' * 29), [('psk', '"secret123"'), ('key_mgmt', 'WPA-PSK')]
             + ([('disabled', '1')] if i % step == 0 else []))
            for i in range(1, count)
        ]
        supp_many = WF.Supp(ours=True, scan=SCAN, known=known_many)
        want_dis = {i: supp_many.nets[i]['dis'] for i in supp_many.nets}
        m = open_track(supp=supp_many)
        m.tap_at(120, _lvwi_row_y(m, 'Home'))
        _rest(m)
        bad = sorted(i for i in supp_many.nets if i != 0 and supp_many.nets[i]['dis'] != want_dis[i])
        expect(not bad and supp_many.cur == 0,
               f'{label}: {count} saved networks keep Auto-Join across select (changed={len(bad)})')
        m.destroy()

    # 5. Failed / wrong-password join cleanup: REMOVE_NETWORK + SAVE_CONFIG leaves nothing stale
    # 5a. F6: SELECT_NETWORK fails during lvwi_join -> removes network and re-saves; retry leaves one entry
    m = open_track()
    m.supp.failed = {'SELECT_NETWORK'}
    m.supp.log.clear()
    m.hist.clear()
    join_pass(m, 'Safe', 'hunteraa')
    files = b''.join(m.fs[f] for f in (WF_CONF, WF_COPY, WF_OURS) if f in m.fs)
    expect('REMOVE_NETWORK 1' in m.supp.log and m.supp.log.count('SAVE_CONFIG') >= 2
           and len(m.supp.nets) == 1 and b'Safe' not in files and b'hunteraa' not in files
           and "Couldn't connect" in m.toasts(),
           f'F6: failed SELECT_NETWORK removes network and cleans all config files ({len(m.supp.nets)}, {m.toasts()})')
    m.supp.failed = set()
    m.tap_at(30, 25)
    _rest(m)  # back from WF_PASS to WF_LIST
    join_pass(m, 'Safe', 'hunteraa')
    ssids = [n['ssid'] for n in m.supp.nets.values()]
    expect(ssids.count(b'Safe') == 1, f'F6 retry leaves exactly one entry for Safe ({ssids})')
    m.destroy()

    # 5b. Wrong password (TEMP-DISABLED) on WF_PASS -> REMOVE_NETWORK + SAVE_CONFIG + reopen WF_PASS with error
    m = open_track()
    join_pass(m, 'Cafe', 'wrongpas')
    expect(1 in m.supp.nets and b'wrongpas' in m.fs[WF_CONF], 'Cafe added and saved before auth check')
    m.supp.state, m.supp.temp = 'DISCONNECTED', {1}
    m.supp.log.clear()
    m.hist.clear()
    m.wf_ticks(4)
    _rest(m)
    expect('REMOVE_NETWORK 1' in m.supp.log and 'SAVE_CONFIG' in m.supp.log
           and 1 not in m.supp.nets
           and b'Cafe' not in m.fs[WF_CONF] and b'Cafe' not in m.fs[WF_COPY]
           and b'wrongpas' not in m.fs[WF_CONF] and b'wrongpas' not in m.fs[WF_COPY],
           f'TEMP-DISABLED removes wrong-password network and cleans files ({m.supp.log})')
    rows_err = _lvwi_rows(m)
    expect(_lvwi_title(m) == 'Enter Password'
           and any(t == 'Incorrect password' for _, _, _, t, _ in rows_err)
           and not m.toasts(),
           f'wrong password reopens WF_PASS with Incorrect password and no toast ({_lvwi_title(m)!r}, {rows_err})')
    # Retrying from reopened WF_PASS joins cleanly
    m.supp.temp = set()
    m.supp.log.clear()
    _type_str(m, 'goodpass')
    m.tap_at(*KB_GO_XY)
    _rest(m)
    expect('ADD_NETWORK' in m.supp.log and 'SELECT_NETWORK 2' in m.supp.log
           and 'SET_NETWORK 2 psk "goodpass"' in m.supp.log,
           f'retry from reopened WF_PASS joins cleanly ({m.supp.log[:6]})')
    m.destroy()

    # 5c. Wrong password (TEMP-DISABLED) on WF_OTHER hidden network -> REMOVE_NETWORK + re-save + reopen WF_OTHER
    m = open_track(supp=WF.Supp(ours=True, scan=SCAN[:2], known=KNOWN))
    m.tap_at(120, _lvwi_row_y(m, 'Other…'))
    _rest(m)
    expect(_lvwi_title(m) == 'Join Wi-Fi Network', f'Other… opens WF_OTHER ({_lvwi_title(m)!r})')
    _type_str(m, 'hid')
    m.tap_at(*KB_GO_XY)
    _rest(m)  # Next -> Password field (Security defaults to WPA2/WPA3)
    _type_str(m, 'wrongpas')
    m.tap_at(*KB_GO_XY)
    _rest(m)
    expect(1 in m.supp.nets and any('scan_ssid 1' in c for c in m.supp.log),
           'hidden secured network added before auth failure')
    m.supp.state, m.supp.temp = 'DISCONNECTED', {1}
    m.supp.log.clear()
    m.hist.clear()
    m.wf_ticks(4)
    _rest(m)
    expect('REMOVE_NETWORK 1' in m.supp.log and 'SAVE_CONFIG' in m.supp.log
           and 1 not in m.supp.nets
           and b'Hid' not in m.fs[WF_CONF] and b'Hid' not in m.fs.get(WF_OURS, b'')
           and b'wrongpas' not in m.fs[WF_CONF] and b'wrongpas' not in m.fs.get(WF_OURS, b''),
           f'hidden wrong password removes network and cleans both files ({m.supp.log})')
    expect(_lvwi_title(m) == 'Join Wi-Fi Network'
           and any(t == 'Incorrect password' for _, _, _, t, _ in _lvwi_rows(m))
           and not m.toasts(),
           f'hidden wrong password reopens WF_OTHER with Incorrect password ({_lvwi_title(m)!r})')
    m.destroy()

    # 5d. Unreachable hidden open network times out (>20 s) -> REMOVE_NETWORK + re-save + Couldn't connect toast
    m = open_track(supp=WF.Supp(ours=True, scan=SCAN[:2], known=KNOWN))
    m.tap_at(120, _lvwi_row_y(m, 'Other…'))
    _rest(m)
    expect(_lvwi_title(m) == 'Join Wi-Fi Network', f'Other… opens WF_OTHER for open hidden ({_lvwi_title(m)!r})')
    _type_str(m, 'hid')
    m.tap_at(120, 162)
    _rest(m)  # Security -> WF_SEC
    m.tap_at(120, 86)
    _rest(m)  # None -> back to WF_OTHER
    m.tap_at(*KB_GO_XY)
    _rest(m)
    expect(1 in m.supp.nets and any('scan_ssid 1' in c for c in m.supp.log),
           'hidden open network added before timeout')
    m.supp.state = 'DISCONNECTED'
    m.supp.log.clear()
    m.hist.clear()
    m.wf_ticks(84)
    expect('REMOVE_NETWORK 1' in m.supp.log and 'SAVE_CONFIG' in m.supp.log
           and 1 not in m.supp.nets and b'Hid' not in m.fs[WF_CONF] and b'Hid' not in m.fs[WF_COPY]
           and "Couldn't connect" in m.toasts(),
           f'hidden open timeout removes network, cleans files, shows toast ({m.toasts()})')
    m.destroy()

    # 5e. Saved network getting TEMP-DISABLED stays saved (no REMOVE_NETWORK) and shows Couldn't connect
    m = open_track()
    m.tap_at(120, _lvwi_row_y(m, 'Home'))
    _rest(m)
    m.supp.state, m.supp.temp = 'DISCONNECTED', {0}
    m.supp.log.clear()
    m.hist.clear()
    m.wf_ticks(4)
    expect('REMOVE_NETWORK 0' not in m.supp.log and 0 in m.supp.nets
           and "Couldn't connect" in m.toasts() and _lvwi_title(m) == 'Wi-Fi',
           f'saved network TEMP-DISABLED keeps entry and toasts ({m.supp.log}, {m.toasts()})')
    m.destroy()

    # 5f. Refused SET_NETWORK mid-join removes partial entry without saving or selecting
    m = open_track()
    m.supp.refuse = {'ieee80211w'}
    m.supp.log.clear()
    m.hist.clear()
    m.tap_at(120, _lvwi_row_y(m, 'Owe'))
    _rest(m)
    expect('REMOVE_NETWORK 1' in m.supp.log and 'SELECT_NETWORK 1' not in m.supp.log
           and 'SAVE_CONFIG' not in m.supp.log and 1 not in m.supp.nets
           and "Couldn't connect" in m.toasts(),
           f'refused SET_NETWORK removes partial network without saving ({m.supp.log}, {m.toasts()})')
    # 5g. Screen-off connect timeout still fires at ~20 s (elapsed time), not 80 s under 1 s dark ticks
    m = open_track(supp=WF.Supp(ours=True, scan=SCAN[:2], known=KNOWN))
    m.tap_at(120, _lvwi_row_y(m, 'Other…'))
    _rest(m)
    _type_str(m, 'hid')
    m.tap_at(120, 162); _rest(m)
    m.tap_at(120, 86); _rest(m)
    m.tap_at(*KB_GO_XY); _rest(m)
    m.supp.state = 'DISCONNECTED'
    m.supp.log.clear()
    m.hist.clear()
    m.screen(False)
    for _ in range(22):
        m.tick(1, us=1_000_000)
    expect('REMOVE_NETWORK 1' in m.supp.log and 'SAVE_CONFIG' in m.supp.log
           and 1 not in m.supp.nets and "Couldn't connect" in m.toasts(),
           f'screen-off Wi-Fi connect times out in ~20 s under 1 s dark ticks ({m.supp.log[-4:]}, {m.toasts()})')
    m.screen(True)
    m.destroy()
    expect(not m.bitmaps, f'wifi_files_and_join_tests frees all bitmaps ({m.bitmaps})')


# Bluetooth (patch/lvbt.c)
class LVBT(L.LVN, BT.BM):
    def __init__(self, flag=1, coding=3, paired=(), others=(), linked=(), confirm=True):
        super().__init__(albums=0)
        self.page_window = L.WIN
        self.confirm_yes = confirm
        self.reset(flag=flag, coding=coding, confirm=confirm)
        self.set_lists(list(paired), list(others))
        self.linked = list(linked)
        for fn in ('pod_confirm', 'pod_confirm_dialog'):
            if fn in PSYMS:
                self.handlers[PSYMS[fn]] = fn
        _load_nav_images(self)

    def _hook(self, u, address, size, _):
        name = self.handlers.get(address, '')
        if name == 'pod_confirm':
            u.reg_write(L.UC_MIPS_REG_V0, 1 if self.confirm_yes else 0)
            u.reg_write(L.UC_MIPS_REG_PC, u.reg_read(L.UC_MIPS_REG_RA))
            return
        if name == 'pod_confirm_dialog':
            u.reg_write(L.UC_MIPS_REG_V0, O['CONFIRM_YES'] if self.confirm_yes else 0)
            u.reg_write(L.UC_MIPS_REG_PC, u.reg_read(L.UC_MIPS_REG_RA))
            return
        if name == 'handleBluetoothPair':
            a0 = u.reg_read(L.UC_MIPS_REG_A0)
            BT.BM._hook(self, u, address, size, _)
            if self.pair_ret in (1, 2) and a0 < len(self.shown):
                self.paired.discard(self.shown[a0])
            return
        if name == 'switchBluetooth':
            was = u.reg_read(L.UC_MIPS_REG_A0) & 0xff
            BT.BM._hook(self, u, address, size, _)
            u.mem_write(BT.D['BT_FLAG'], bytes([int(was == 0)]))
            if was:
                u.mem_write(BT.D['BT_SEARCHTIME'], b'\0')
            return
        super()._hook(u, address, size, _)

    def open_bt(self):
        self.calls = []
        r = struct.unpack('<i', struct.pack('<I', self.call(PSYMS['lvbt_open'], count=BIG)))[0]
        opened = list(self.calls)
        self.tick(18)
        return r, opened


def bt_tests(ctx):
    """LVGL Bluetooth: list + bs_open/bs_close, Audio Codec picker, Sync Volume, Device sub-view (Volume, Forget)."""
    expect = ctx.expect
    mac1, mac2 = BT.mac(1), BT.mac(2)
    # Same display name and row, different device after the scan.
    m = LVBT(flag=1, coding=3, paired=[(mac1, 'Headphones')])
    m.open_bt()
    m.point('down', 120, 313)
    m.tick(3)
    m.set_lists([(mac2, 'Headphones')], [])
    m.call(PSYMS['lvbt_front'], count=BIG)
    m.log.clear()
    m.point('up', 120, 313)
    m.tick(6)
    expect(not any(e[0] in ('bluetoothLink', 'handleBluetoothLink') for e in m.log),
           'a press cannot follow a replacement Bluetooth device')
    m.destroy()
    m = LVBT(
        flag=1, coding=3,
        paired=[(mac1, 'AirPods Pro')],
        others=[(mac2, 'JBL Flip 6')],
        linked=[(3, mac1)],
        confirm=True,
    )
    r, calls = m.open_bt()
    expect(r == 0 and ('window_open', 'm1plus_lvgl') in calls, f'lvbt_open opens in LVGL ({r}, {calls[:4]})')
    expect(any(e[0] == 'btStartSearch' for e in m.log), f'lvbt_open calls bs_open/btStartSearch ({[e[0] for e in m.log]})')

    # 1. Audio Codec picker (row 1 on BT_LIST, collapsed y0=60: y = 60 + 52 + 26 = 138)
    m.log.clear()
    calls = m.tap_at(160, 138); _rest(m)
    expect('navigator_back' not in [c[0] for c in calls] and any(e[0] == 'btStopSearch' for e in m.log),
           f'tapping Audio Codec pushes BT_CODEC and stops search ({[e[0] for e in m.log]})')
    # Row 5 (AAC) on BT_CODEC: y0(60) + 5*52 + 26 = 346
    m.log.clear()
    m.tap_at(160, 346); _rest(m)
    expect(m.s32(BT.D['BT_CODING']) == 5 and any(e[0] == 'switchBtPriority' and e[1] == 5 for e in m.log),
           f'selecting AAC updates BT_CODING=5 and calls switchBtPriority(5) ({[e[:2] for e in m.log]})')
    # Back pops BT_CODEC -> BT_LIST
    calls = m.tap_at(30, 25); _rest(m)
    expect('navigator_back' not in [c[0] for c in calls], 'Back pops BT_CODEC to BT_LIST')

    # 1b. Sync Volume nested view (row 2 on BT_LIST: y = 60 + 2*52 + 26 = 190)
    m.log.clear()
    calls = m.tap_at(160, 190); _rest(m)
    expect('navigator_back' not in [c[0] for c in calls] and any(e[0] == 'btStopSearch' for e in m.log),
           f'tapping Sync Volume pushes BT_SYNC and stops search ({[e[0] for e in m.log]})')
    # On BT_SYNC: Switch(52) + Header(34) + Regular(52) + Fine(52); Fine center y = 60 + 52 + 34 + 52 + 26 = 224
    m.tap_at(160, 224); _rest(m)
    expect(m.call(PSYMS['btsync_fine'], count=200000) == 1 and m.fs.get('/mnt/data/m1plus/bluetooth-sync-volume', b'').strip() == b'2',
           f'selecting Fine saves 2 ({m.fs.get("/mnt/data/m1plus/bluetooth-sync-volume")!r})')
    # Toggling Sync Volume switch off (row 0: y = 60 + 26 = 86) preserves Fine ('F')
    m.tap_at(160, 86); _rest(m)
    expect(m.call(PSYMS['btsync_on'], count=200000) == 0 and m.call(PSYMS['btsync_fine'], count=200000) == 1
           and m.fs.get('/mnt/data/m1plus/bluetooth-sync-volume', b'').strip() == b'F',
           f'toggling Sync Volume off preserves Fine as F ({m.fs.get("/mnt/data/m1plus/bluetooth-sync-volume")!r})')
    # Toggle back on -> restores '2'
    m.tap_at(160, 86); _rest(m)
    expect(m.call(PSYMS['btsync_on'], count=200000) == 1 and m.call(PSYMS['btsync_fine'], count=200000) == 1
           and m.fs.get('/mnt/data/m1plus/bluetooth-sync-volume', b'').strip() == b'2',
           f'toggling Sync Volume back on restores Fine ({m.fs.get("/mnt/data/m1plus/bluetooth-sync-volume")!r})')
    # Back pops BT_SYNC -> BT_LIST
    calls = m.tap_at(30, 25); _rest(m)
    expect('navigator_back' not in [c[0] for c in calls], 'Back pops BT_SYNC to BT_LIST')

    # 2. Paired device info sub-view (BT_DEVICE):
    # Ensure AirPods Pro is connected (status=3, active codec 1..4) and bs_volume_ok() is true
    m.linked = [(3, mac1)]
    m.u.mem_write(BT.D['BT_LINKSTATUS'], b'\x01')
    m.setword(BT.D['BT_SHOWCODING'], 4)
    # BT_LIST rows (collapsed y0=60): Switch(52) + Codec(52) + Sync(52) + 1-line Note(37) + My Devices hdr(34) + AirPods Pro(52)
    # AirPods Pro center y = 60 + 52 + 52 + 52 + 37 + 34 + 26 = 313; info (i) at x = 290
    calls = m.tap_at(290, 313); _rest(m)
    expect('navigator_back' not in [c[0] for c in calls], 'tapping paired device (i) pushes BT_DEVICE')
    # On BT_DEVICE: Disconnect(52) + Gap(16) + Headset Volume with (-) (+) pills(52) + Gap(16) + Forget(52)
    # Headset Volume center y = 60 + 52 + 16 + 26 = 154; (-) at x=229, (+) at x=277
    m.log.clear()
    m.tap_at(229, 154); _rest(m)
    expect(any(e[0] == 'adjustA2dpVolume' and e[1] == 0 for e in m.log),
           f'Headset Volume (-) calls bs_volume(0)/adjustA2dpVolume(0) ({[e[:2] for e in m.log]})')
    m.log.clear()
    m.tap_at(277, 154); _rest(m)
    expect(any(e[0] == 'adjustA2dpVolume' and e[1] == 1 for e in m.log),
           f'Headset Volume (+) calls bs_volume(1)/adjustA2dpVolume(1) ({[e[:2] for e in m.log]})')
    # Forget This Device center y = 60 + 52 + 16 + 52 + 16 + 26 = 222
    m.log.clear()
    calls = m.tap_at(160, 222); _rest(m)
    expect(any(e[0] == 'handleBluetoothPair' for e in m.log) and 'navigator_back' not in [c[0] for c in calls],
           f'Forget unpairs device and pops back to BT_LIST ({[e[0] for e in m.log]})')

    # Back at BT_LIST calls bs_close and closes window
    m.log.clear()
    calls = m.tap_at(30, 25)
    expect('navigator_back' in [c[0] for c in calls] and any(e[0] == 'btStopSearch' for e in m.log),
           f'Back at BT_LIST stops search and closes window ({calls})')
    m.destroy()
    expect(not m.bitmaps, f'BT destroy frees all bitmaps ({m.bitmaps})')

    # 3. Regression: park() (called by lvh_can_pull on left-edge touch) must NOT stop scanning,
    # while dark() (screen-off) MUST stop scanning (bs_close / btStopSearch) once.
    m = LVBT(flag=1, coding=3, paired=[(mac1, 'AirPods Pro')], others=[(mac2, 'JBL Flip 6')])
    r, _ = m.open_bt()
    expect(r == 0 and m.s8(BT.D['BT_SEARCHTIME']) > 0, 'BT opens with active scan')
    m.log.clear()
    park_ret = struct.unpack('<i', struct.pack('<I', m.call(PSYMS['lvbt_park'], count=200000)))[0]
    expect(park_ret == 1 and not any(e[0] == 'btStopSearch' for e in m.log) and m.s8(BT.D['BT_SEARCHTIME']) > 0,
           f'lvbt_park on BT_LIST keeps scanning running ({park_ret}, {[e[0] for e in m.log]})')
    # Screen off triggers .dark -> lvbt_dark stops scanning via bs_close() without spamming on subsequent ticks
    m.log.clear()
    m.screen(False)
    m.tick(4)
    stops = [e for e in m.log if e[0] == 'btStopSearch']
    expect(len(stops) == 1 and m.s8(BT.D['BT_SEARCHTIME']) == 0,
           f'screen-off stops Bluetooth scan once via .dark ({len(stops)}, search_time={m.s8(BT.D["BT_SEARCHTIME"])})')
    m.screen(True)
    m.destroy()
    expect(not m.bitmaps, f'BT park/dark destroy frees all bitmaps ({m.bitmaps})')

    # 4. Regression: covering Bluetooth with another LVGL page (lvh_sleep -> .sleep) MUST stop scanning
    m = LVBT(flag=1, coding=3, paired=[(mac1, 'AirPods Pro')], others=[(mac2, 'JBL Flip 6')])
    r, _ = m.open_bt()
    expect(r == 0 and m.s8(BT.D['BT_SEARCHTIME']) > 0, 'BT opens scanning before cover test')
    m.log.clear()
    W2 = L.WIN + 0x1000
    m.windows['m1plus_lvgl'] = W2
    r2 = struct.unpack('<i', struct.pack('<I', m.call(PSYMS['lvset_open_rooted'], a0=P.VOLUME_PAGE_INDEX, count=BIG)))[0]
    stops = [e for e in m.log if e[0] == 'btStopSearch']
    expect(r2 == 0 and len(stops) == 1 and m.s8(BT.D['BT_SEARCHTIME']) == 0,
           f'covering BT with another LVGL page stops scanning via .sleep (r2={r2}, stops={len(stops)}, search_time={m.s8(BT.D["BT_SEARCHTIME"])})')
    fn, cx = m.bound[(W2, O['EVT_DESTROY'])]
    m.call(fn, a0=cx, a1=0, count=BIG)
    m.top_main = L.WIN; m.tick(40)
    m.destroy()
    expect(not m.bitmaps, f'BT sleep/wake destroy frees all bitmaps ({m.bitmaps})')


# Subsonic Server & Sign-In (patch/lvndsrv.c)
class LVNDSrv(L.LVN, SS.SM):
    def __init__(self, configured=True, wifi=4, confirm=True):
        super().__init__(albums=0)
        self.dirs.update({'/mnt/mmc', '/mnt/mmc/.m1plus'})
        self.present.add(SA.PCN.CA)
        self.reuse_heap = True
        self.fs['/dev/urandom'] = bytes(range(1, 65))
        self.card_mounted, self.wifi, self.heap_cost = True, wifi, {}
        self.confirm_yes = confirm
        if configured:
            self.put(SA.CONF, b'http://nd.example:4533|alice|secret')
        self.curl_site = NF.site(ping={'body': SA.ok_json()})
        for fn in ('pod_confirm', 'pod_toast', 'sbs_dl_cancel_all'):
            if fn in PSYMS:
                self.handlers[PSYMS[fn]] = fn
        self.cancels, self.said = 0, []
        _load_nav_images(self)

    def _hook(self, u, address, size, _):
        name = self.handlers.get(address, '')
        if name == 'sbs_dl_cancel_all':   # (counted; the payload's own function runs)
            self.cancels += 1
            return
        if name == 'pod_confirm':
            u.reg_write(L.UC_MIPS_REG_V0, 1 if self.confirm_yes else 0)
            u.reg_write(L.UC_MIPS_REG_PC, u.reg_read(L.UC_MIPS_REG_RA))
            return
        if name == 'pod_confirm_dialog':
            u.reg_write(L.UC_MIPS_REG_V0, O['CONFIRM_YES'] if self.confirm_yes else 0)
            u.reg_write(L.UC_MIPS_REG_PC, u.reg_read(L.UC_MIPS_REG_RA))
            return
        if name == 'pod_toast':
            self.said.append(self.read_cstr(u.reg_read(L.UC_MIPS_REG_A0)))
            u.reg_write(L.UC_MIPS_REG_V0, 0)
            u.reg_write(L.UC_MIPS_REG_PC, u.reg_read(L.UC_MIPS_REG_RA))
            return
        super()._hook(u, address, size, _)

    def open_srv(self):
        self.calls = []
        r = struct.unpack('<i', struct.pack('<I', self.call(PSYMS['lvndsrv_open'], count=BIG)))[0]
        opened = list(self.calls)
        self.tick(18)
        return r, opened

    def open_login(self):
        self.calls = []
        r = struct.unpack('<i', struct.pack('<I', self.call(PSYMS['lvndlogin_open'], count=BIG)))[0]
        opened = list(self.calls)
        self.tick(18)
        return r, opened


def srv_rows(m):
    """The Settings page's rows: (title, what stands under it, its value)."""
    item, out = m.alloc(128), []
    for i in range(16):
        m.u.mem_write(item, bytes(128))
        m.call(PSYMS['lvns_item'], a0=i, a1=item, count=BIG)
        text = [m.read_cstr(p) if p else '' for p in (m.word(item + 4), m.word(item + 8))]
        if m.word(item + 4): out.append((i, *text, bytes(m.u.mem_read(item, 128))))
    return out


def tap_row(m, title):
    m.call(PSYMS['lvns_act'], a0=210, a1=next(r[0] for r in srv_rows(m) if r[1] == title), count=BIG)   # LVC_TAP


def ndsrv_cache_tests(ctx):
    """The Settings page's playback rows: Autoplay, the audio cache's size and what it holds."""
    expect = ctx.expect
    m = LVNDSrv(configured=True, wifi=4)
    SS.cached(m, 't1', 't2')
    m.open_srv()
    sub = lambda title: next(r[2] for r in srv_rows(m) if r[1] == title)
    expect(sub('Audio Cache Size') == '1 GB' and sub('Clear Audio Cache').endswith('2 tracks'), f'the size and the use ({[r[1:3] for r in srv_rows(m)]})')
    reads, base = [], m._hook

    def hook(u, address, size, user):
        if m.handlers.get(address) == 'opendir': reads.append(m.read_cstr(u.reg_read(L.UC_MIPS_REG_A0)))
        return base(u, address, size, user)
    m._hook = hook
    m.tick(40, us=500000); idle = reads.count(SS.AUDIO)
    SS.cached(m, 't3'); m.call(PSYMS['sbc_bump'], count=BIG); m.tick(4, us=500000)
    expect((idle, reads.count(SS.AUDIO)) == (0, 1) and sub('Clear Audio Cache').endswith('3 tracks'), f'the folder is read again only when a song came or went ({idle}, {reads})')
    m._hook = base
    state = lambda: m.call(PSYMS['sb_autoplay_get'], count=BIG)
    was = state(); tap_row(m, 'Autoplay')
    expect((was, state()) == (0, 1), 'Autoplay is off until it is switched on')
    tap_row(m, 'Audio Cache Size'); m.settle()
    expect([r[1] for r in srv_rows(m)] == ['512 MB', '1 GB', '2 GB', '4 GB', '8 GB', '16 GB'], f'the sizes ({[r[1] for r in srv_rows(m)]})')
    tap_row(m, '4 GB'); calls = m.tap_at(30, 25); m.settle()
    expect('navigator_back' not in [c[0] for c in calls] and sub('Audio Cache Size') == '4 GB' and m.fs.get('/mnt/data/m1plus/subsonic-cache-size') == b'3\n', f'the chosen one is kept, Back is the page before ({sub("Audio Cache Size")})')
    tap_row(m, 'Clear Audio Cache')
    expect(m.said[-1:] == ['Audio cache cleared'] and sub('Clear Audio Cache') == '0 MB' and not [f for f in m.fs if f.startswith(SS.AUDIO)], f'cleared ({m.said}, {sub("Clear Audio Cache")})')
    n = len(m.said); tap_row(m, 'Clear Audio Cache')
    expect(len(m.said) == n, 'nothing to clear: the row does nothing')
    m.destroy()


def ndsrv_tests(ctx):
    """LVGL Subsonic Server & Sign-In: Server -> Sign In push/pop, Sync Now, Sign Out; standalone Sign In ping & save."""
    expect = ctx.expect

    # 1. Server page: tap URL -> pushes Sign In, Back pops to Server, Sync Now starts sync, Sign Out clears conf
    m = LVNDSrv(configured=True, wifi=4, confirm=True)
    r, calls = m.open_srv()
    expect(r == 0 and ('window_open', 'm1plus_lvgl') in calls, f'lvndsrv_open opens in LVGL ({r}, {calls[:4]})')
    # Row 0 (URL) collapsed y0=60 -> center y = 60 + 26 = 86 -> pushes Sign In
    calls = m.tap_at(160, 86); m.settle()
    expect('navigator_back' not in [c[0] for c in calls], 'tapping URL pushes Sign In internally')
    # Back pops Sign In -> Server
    calls = m.tap_at(30, 25); m.settle()
    expect('navigator_back' not in [c[0] for c in calls], 'Back pops Sign In back to Server')
    m.thread = None
    tap_row(m, 'Sync Now'); _rest(m)
    expect(m.thread is not None, 'Sync Now queues sba_sync worker')
    if m.thread:
        SA.drain(m, m.thread)
    m.tick(40); _rest(m)
    m.calls = []
    tap_row(m, 'Sign Out')
    expect('navigator_back' in [c[0] for c in m.calls] and SA.CONF not in m.fs,
           f'Sign Out clears conf and closes window ({m.calls})')
    m.destroy()
    expect(not m.bitmaps, f'Server destroy frees all bitmaps ({m.bitmaps})')

    # Another address while one of its songs plays: the player stops, as on Sign Out
    for playing in (1, 0):
        m = LVNDSrv(configured=True, wifi=4)
        stopped, base = [], m._hook

        def hook(u, address, size, user, base=base, stopped=stopped, playing=playing):
            if address == PSYMS['sbs_playing_stream']: rv = playing
            elif address == pod.FUNCTIONS['stop_player'][2]: stopped.append(1); rv = 0
            else: return base(u, address, size, user)
            u.reg_write(L.UC_MIPS_REG_V0, rv); u.reg_write(L.UC_MIPS_REG_PC, u.reg_read(L.UC_MIPS_REG_RA))
        m._hook = hook
        m.handlers[PSYMS['sbs_playing_stream']] = m.handlers[pod.FUNCTIONS['stop_player'][2]] = 'watched'
        m.open_srv(); m.tap_at(160, 86); m.settle(); m.thread = None
        _type_str(m, 'x'); m.tap_at(*KB_GO_XY); m.settle()
        if m.thread: SA.drain(m, m.thread)
        m.tick(60); _rest(m)
        expect(b'http://nd.example:4533x|' in m.fs[SA.CONF] and len(stopped) == playing, f'another server saved, playing={playing}: {len(stopped)} stops ({m.fs[SA.CONF][:30]})')
        m.destroy()

    # 2. Standalone Sign In (lvndlogin_open): URL -> Next -> Username -> Next -> Password -> Sign In -> ping -> save
    m = LVNDSrv(configured=False, wifi=4)
    r, calls = m.open_login()
    expect(r == 0 and ('window_open', 'm1plus_lvgl') in calls, f'lvndlogin_open opens in LVGL ({r}, {calls[:4]})')
    # Field 0 (URL, prefilled "http://") -> type "nd" -> Next
    _type_str(m, 'nd')
    m.tap_at(*KB_GO_XY); m.settle()
    # Field 1 (Username) -> type "bob" -> Next
    _type_str(m, 'bob')
    m.tap_at(*KB_GO_XY); m.settle()
    # Field 2 (Password) -> type "pass" -> toggle eye (x=300, y=60+60+60+30=210) -> Sign In
    _type_str(m, 'pass')
    m.tap_at(300, 210); m.settle()
    m.thread = None
    m.tap_at(*KB_GO_XY); _rest(m)
    expect(m.thread is not None, 'Sign In queues trial ping via sba_ping_try')
    if m.thread:
        SA.drain(m, m.thread)
    # Advance ticks past 250 ms ping poll so LVNS saves conf, starts sba_sync, and closes standalone Sign In
    seen = []
    for _ in range(30):
        m.tick()
        seen += m.calls
    expect(SA.CONF in m.fs and m.fs[SA.CONF].startswith(b'http://nd|')
           and 'navigator_back' in [c[0] for c in seen],
           f'successful ping saves conf and closes Sign In ({m.fs.get(SA.CONF)}, {[c[0] for c in seen if c[0] == "navigator_back"]})')
    m.destroy()
    expect(not m.bitmaps, f'Sign In destroy frees all bitmaps ({m.bitmaps})')


def _with_queue():
    """The Server page's machine with three downloads waiting (q0..q2)."""
    m = LVNDSrv(configured=True, wifi=4)
    m.put(SD.QUEUE, b''.join(b'i=q%d\tt=q%d\tx=flac\tp=\n' % (k, k) for k in range(3)))
    return m


def _queue_states(m): return [SD.state(m, f'q{k}')[0] for k in range(3)]


def _sign_in(m, y, typed):
    """Server page > the row at y > type > Sign In, up to the answered ping: the next ticks save the login."""
    m.open_srv()
    m.tap_at(160, y); m.settle()
    _type_str(m, typed)
    m.thread = None
    m.tap_at(*KB_GO_XY); _rest(m)
    SA.drain(m, m.thread)
    m.thread = None


def ndsrv_account_tests(ctx):
    """Signing in with another address or username cancels the downloads that wait (their ids are the old server's); a new password alone keeps them."""
    expect = ctx.expect
    for what, y, typed, kept in (('address', 86, 'x', False), ('username', 138, 'x', False), ('password', 190, 'new', True)):
        m = _with_queue()
        before, conf = _queue_states(m), m.fs[SA.CONF]
        _sign_in(m, y, typed)
        m.cancels = 0
        for _ in range(30):
            m.tick()
        after = _queue_states(m)
        want = [SD.DL['WAIT' if kept else 'NONE']] * 3
        expect(m.fs[SA.CONF] != conf and before == [SD.DL['WAIT']] * 3 and after == want and m.cancels == (0 if kept else 1),
               f'another {what}: the downloads that wait are {"kept" if kept else "cancelled"} ({before}, {after}, {m.cancels}, {m.fs[SA.CONF][:40]})')
        m.destroy()


def ndsrv_worker_tests(ctx):
    """The download worker runs while Sign In writes the new login to the card: nothing is asked with it, and a save the card refuses keeps the downloads (every place: sbdl/login_server_tests, login_user_tests)."""
    expect = ctx.expect
    for what, y in (('address', 86), ('username', 138)):
        for refused in (False, True):
            m = _with_queue()
            m.nested_runs, asked, page = 0, [], m.curl_site
            files = SD.server(m)

            def site(url, o):
                if '/download' not in url: return page(url, o)
                asked.append(url)
                return files(url, o)
            m.curl_site = site
            waiting, th = SD.resume(m)
            _sign_in(m, y, 'x')
            if refused: m.fail.add(('rename', SA.CONF))

            def step(name):
                if name == 'rename' and not m.nested_runs:
                    m.nested_runs = 1
                    m.nested(th[0], th[1])
            m.on_step = step
            for _ in range(30):
                m.tick()
            m.on_step = None
            if refused and m.thread: SD.work(m, m.thread)
            states = _queue_states(m)
            old = all(u.startswith('http://nd.example:4533/') and 'u=alice&' in u for u in asked)
            expect(waiting == 3 and m.nested_runs == 1 and old and len(asked) == (3 if refused else 0) and states == [SD.DL['DONE' if refused else 'NONE']] * 3,
                   f'another {what}{", the save refused" if refused else ""}: the worker in the middle of the save asks nothing with it ({waiting}, {m.nested_runs}, {asked}, {states})')
            m.destroy()


def ndsrv_restart_tests(ctx):
    """A new password while downloads wait: the worker ended during the save, and whether the next one starts is told on the page."""
    expect = ctx.expect
    for ok in (True, False):
        m = _with_queue()
        m.held = 0
        _, th = SD.resume(m)
        _sign_in(m, 190, 'new')

        def step(name):
            if name == 'rename' and not m.held:
                m.held = 1
                m.nested(th[0], th[1])
                m.thread_ok = ok
        m.on_step, m.said = step, []
        for _ in range(30): m.tick()
        m.on_step = None
        states = _queue_states(m)
        expect(m.held == 1 and states == [SD.DL['WAIT']] * 3 and m.said == ([] if ok else ['Not enough memory']),
               f'{"a worker" if ok else "no worker"} for the downloads that wait: {"nothing to say" if ok else "the toast says why they stopped"} ({m.held}, {states}, {m.said})')
        m.destroy()


SECTIONS = [wifi_tests, wifi_files_and_join_tests, bt_tests, ndsrv_cache_tests, ndsrv_tests, ndsrv_account_tests, ndsrv_worker_tests, ndsrv_restart_tests]
