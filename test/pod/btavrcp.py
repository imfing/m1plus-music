"""Bluetooth AVRCP metadata (patch/btavrcp.c, docs/modules/btavrcp.md): read-only BlueZ MPRIS player over D-Bus (hooks 55..56 + 1 s tick).

Runs the compiled MIPS payload in Unicorn with a scripted system D-Bus daemon + BlueZ Media1 receiver over mocked
AF_UNIX stream sockets, validating the exact wire encoding, ordering barrier, capability flags, seek detection,
reconnection / bluetoothd restarts, and kill-switch / boot fallbacks."""
import os, struct
from harness import *   # noqa: F401,F403
import cdefs

D = cdefs.defines(os.path.join(ROOT, 'patch', 'btavrcp.h'), strings=True)
SOCK_PATH = D['BA_DBUS_SOCK']
PLAYER_PATH = D['BA_PLAYER_PATH']
ADAPTER_PATH = D['BA_ADAPTER_PATH']
IDENTITY = D['BA_IDENTITY']
AF_UNIX, SOCK_STREAM, SOCK_NONBLOCK, SOCK_CLOEXEC, MSG_NOSIGNAL = (
    D['BA_AF_UNIX'], D['BA_SOCK_STREAM'], D['BA_SOCK_NONBLOCK'], D['BA_SOCK_CLOEXEC'], D['BA_MSG_NOSIGNAL'],
)
EINTR, EAGAIN, EISCONN, EINPROGRESS = D['BA_EINTR'], D['BA_EAGAIN'], D['BA_EISCONN'], D['BA_EINPROGRESS']
TIMEOUT_US = D['BA_TIMEOUT_US']
SEEK_THRESH = D['BA_SEEK_THRESH']
ID3_ALBUM, ID3_ARTIST, ID3_TITLE = D['BA_ID3_ALBUM'], D['BA_ID3_ARTIST'], D['BA_ID3_TITLE']
KILL = '/mnt/mmc/m1plus-off'

BT_FLAG = pod.DATA['BT_FLAG'][0]
DIGITAL_FLAG = pod.DATA['DIGITAL_FLAG'][0]
EQUALIZER_FLAG = 0xa0a1e2   # 1-byte stock equalizer_flag right after bluetoothflag (0xa0a1e0) and digital_flag (0xa0a1e1)
BT_INITSTATUS = pod.DATA['BT_INITSTATUS'][0]
BT_LINKSTATUS = pod.DATA['BT_LINKSTATUS'][0]
BT_SHOWCODING = pod.DATA['BT_SHOWCODING'][0]
BT_RECV_PAGE = pod.DATA['BT_RECV_PAGE'][0]
PLAYSONG_ID3 = pod.DATA['PLAYSONG_ID3INFO'][0]
PLAY_QUEUE = pod.DATA['PLAY_QUEUE'][0]
REC_NAME, REC_TRACK = 0x08, 0x3c

SOCK_FD = 19


def _align(pos, n): return (pos + n - 1) & ~(n - 1)


def _read_sig_one(sig, i):
    c = sig[i]
    if c == 'a':
        if sig[i + 1] == '{':
            end = sig.index('}', i + 2)
            return sig[i:end + 1], end + 1
        sub, nxt = _read_sig_one(sig, i + 1)
        return 'a' + sub, nxt
    return c, i + 1


def _decode_val(buf, pos, t):
    if t in ('s', 'o'):
        pos = _align(pos, 4)
        n = struct.unpack_from('<I', buf, pos)[0]; pos += 4
        raw = buf[pos:pos + n]
        assert buf[pos + n] == 0, f'missing NUL on string at {pos}'
        return raw.decode('utf-8'), pos + n + 1
    if t == 'g':
        n = buf[pos]; pos += 1
        raw = buf[pos:pos + n]
        assert buf[pos + n] == 0, f'missing NUL on sig at {pos}'
        return raw.decode('ascii'), pos + n + 1
    if t == 'y':
        return buf[pos], pos + 1
    if t == 'b':
        pos = _align(pos, 4)
        v = struct.unpack_from('<I', buf, pos)[0]
        assert v in (0, 1), f'invalid bool {v}'
        return bool(v), pos + 4
    if t == 'u':
        pos = _align(pos, 4)
        return struct.unpack_from('<I', buf, pos)[0], pos + 4
    if t == 'i':
        pos = _align(pos, 4)
        return struct.unpack_from('<i', buf, pos)[0], pos + 4
    if t == 'x':
        pos = _align(pos, 8)
        return struct.unpack_from('<q', buf, pos)[0], pos + 8
    if t == 't':
        pos = _align(pos, 8)
        return struct.unpack_from('<Q', buf, pos)[0], pos + 8
    if t == 'v':
        vsig, pos = _decode_val(buf, pos, 'g')
        val, pos = _decode_val(buf, pos, vsig)
        return (vsig, val), pos
    if t.startswith('a{') and t.endswith('}'):
        kt, ki = _read_sig_one(t[2:-1], 0)
        vt, _ = _read_sig_one(t[2:-1], ki)
        pos = _align(pos, 4)
        alen = struct.unpack_from('<I', buf, pos)[0]; pos += 4
        pos = _align(pos, 8)
        end = pos + alen
        items = []
        while pos < end:
            pos = _align(pos, 8)
            k, pos = _decode_val(buf, pos, kt)
            v, pos = _decode_val(buf, pos, vt)
            items.append((k, v))
        assert pos == end, f'dict length mismatch {pos} != {end}'
        return items, pos
    if t.startswith('a'):
        et = t[1:]
        ea = 8 if et in ('x', 't') or et.startswith('{') else (4 if et in ('s', 'o', 'b', 'i', 'u') or et.startswith('a') else 1)
        pos = _align(pos, 4)
        alen = struct.unpack_from('<I', buf, pos)[0]; pos += 4
        pos = _align(pos, ea)
        end = pos + alen
        out = []
        while pos < end:
            v, pos = _decode_val(buf, pos, et)
            out.append(v)
        assert pos == end, f'array length mismatch {pos} != {end}'
        return out, pos
    raise AssertionError(f'unsupported D-Bus type {t}')


def decode_dbus(raw):
    """Strict D-Bus little-endian wire decoder: returns (msg_dict, consumed_bytes) or (None, 0) if incomplete."""
    if len(raw) < 16: return None, 0
    assert raw[0] == ord('l') and raw[3] == 1, f'bad D-Bus preamble {raw[:4]!r}'
    mtype, flags = raw[1], raw[2]
    body_len, serial, flen = struct.unpack_from('<III', raw, 4)
    hdr_len = _align(16 + flen, 8)
    total = hdr_len + body_len
    if len(raw) < total: return None, 0
    pos, end = 16, 16 + flen
    fields = {}
    while pos < end:
        pos = _align(pos, 8)
        code = raw[pos]; pos += 1
        (vsig, val), pos = _decode_val(raw, pos, 'v')
        fields[code] = (vsig, val)
    assert pos == end, f'header fields length mismatch {pos} != {end}'
    assert all(b == 0 for b in raw[end:hdr_len]), 'non-zero header padding'
    sig = fields.get(8, ('g', ''))[1]
    body = []
    bpos = hdr_len
    i = 0
    while i < len(sig):
        t, i = _read_sig_one(sig, i)
        v, bpos = _decode_val(raw, bpos, t)
        body.append(v)
    assert bpos == total, f'body length mismatch {bpos} != {total} for sig={sig}'
    return {
        'type': mtype, 'flags': flags, 'serial': serial,
        'path': fields.get(1, (None, None))[1],
        'iface': fields.get(2, (None, None))[1],
        'member': fields.get(3, (None, None))[1],
        'reply_serial': fields.get(5, (None, None))[1],
        'dest': fields.get(6, (None, None))[1],
        'sender': fields.get(7, (None, None))[1],
        'sig': sig, 'body': body,
    }, total


def encode_dbus(mtype, serial, fields, sig='', body=b'', flags=0):
    """Minimal little-endian D-Bus encoder for test daemon replies and unsolicited messages."""
    fb = bytearray()
    for code, ft, val in fields:
        while len(fb) % 8: fb.append(0)
        fb.append(code)
        fb += bytes([1, ord(ft), 0])
        if ft in ('s', 'o'):
            while len(fb) % 4: fb.append(0)
            eb = val.encode('utf-8')
            fb += struct.pack('<I', len(eb)) + eb + b'\0'
        elif ft == 'g':
            eb = val.encode('ascii')
            fb += bytes([len(eb)]) + eb + b'\0'
        elif ft == 'u':
            while len(fb) % 4: fb.append(0)
            fb += struct.pack('<I', val)
    if sig:
        while len(fb) % 8: fb.append(0)
        eb = sig.encode('ascii')
        fb += bytes([8, 1, ord('g'), 0, len(eb)]) + eb + b'\0'
    hdr = bytearray(struct.pack('<BBBBIII', ord('l'), mtype, flags, 1, len(body), serial, len(fb))) + fb
    while len(hdr) % 8: hdr.append(0)
    return bytes(hdr) + body


def dbus_str(s):
    b = s.encode('utf-8')
    return struct.pack('<I', len(b)) + b + b'\0'


class FakeBus:
    """In-memory D-Bus daemon + BlueZ org.bluez.Media1 peer."""

    def __init__(self):
        self.reset_conn()
        self.events = []         # ordered timeline across D-Bus AND stock trampolines
        self.fail_register = False
        self.fail_ping = False
        self.fail_connect = False
        self.timeout_reply = False
        self.chunk_rx = 0        # >0: deliver at most N bytes per recv() to test stream reassembly
        self.srv_serial = 100

    def reset_conn(self):
        self.authed = False
        self.inbuf = bytearray()
        self.outbuf = bytearray()
        self.registered_players = set()

    def queue_raw(self, data):
        self.outbuf += data

    def queue_name_owner_changed(self, name, old_owner, new_owner):
        if name == 'org.bluez': self.registered_players.clear()
        self.srv_serial += 1
        body = dbus_str(name)
        while len(body) % 4: body += b'\0'
        body += dbus_str(old_owner)
        while len(body) % 4: body += b'\0'
        body += dbus_str(new_owner)
        msg = encode_dbus(4, self.srv_serial, [
            (1, 'o', '/org/freedesktop/DBus'),
            (2, 's', 'org.freedesktop.DBus'),
            (3, 's', 'NameOwnerChanged'),
            (7, 's', 'org.freedesktop.DBus'),
        ], sig='sss', body=body)
        self.outbuf += msg

    def queue_release(self):
        self.registered_players.discard(PLAYER_PATH)
        self.srv_serial += 1
        msg = encode_dbus(1, self.srv_serial, [
            (1, 'o', PLAYER_PATH),
            (2, 's', 'org.mpris.MediaPlayer2.Player'),
            (3, 's', 'Release'),
            (7, 's', ':1.bluez'),
        ])
        self.outbuf += msg
        return self.srv_serial

    def feed(self, data):
        self.inbuf += data
        if not self.authed:
            if self.inbuf.startswith(b'\0AUTH EXTERNAL 30\r\n'):
                self.inbuf = self.inbuf[19:]
                self.events.append(('auth', 'EXTERNAL'))
                self.outbuf += b'OK 0123456789abcdef\r\n'
            if self.inbuf.startswith(b'BEGIN\r\n'):
                self.inbuf = self.inbuf[7:]
                self.authed = True
                self.events.append(('begin',))
            return
        while True:
            msg, n = decode_dbus(bytes(self.inbuf))
            if not msg: break
            self.inbuf = self.inbuf[n:]
            self._handle(msg)

    def _reply(self, req_serial, mtype=2, sig='', body=b'', err_name=None):
        if self.timeout_reply: return
        self.srv_serial += 1
        fields = [(5, 'u', req_serial)]
        if err_name: fields.append((4, 's', err_name))
        self.outbuf += encode_dbus(mtype, self.srv_serial, fields, sig=sig, body=body)

    def _handle(self, m):
        if m['type'] == 1:
            if m['member'] == 'Hello':
                self.events.append(('Hello',))
                self._reply(m['serial'], 2, 's', dbus_str(':1.42'))
                # Real dbus-daemon sends NameAcquired right after Hello's reply in the same stream.
                self.srv_serial += 1
                self.outbuf += encode_dbus(4, self.srv_serial, [
                    (1, 'o', '/org/freedesktop/DBus'),
                    (2, 's', 'org.freedesktop.DBus'),
                    (3, 's', 'NameAcquired'),
                    (7, 's', 'org.freedesktop.DBus'),
                ], sig='s', body=dbus_str(':1.42'))
            elif m['member'] == 'AddMatch':
                self.events.append(('AddMatch', m['body'][0]))
                self._reply(m['serial'], 2)
            elif m['member'] == 'RegisterPlayer':
                self.events.append(('RegisterPlayer', m['dest'], m['path'], m['body'][0], m['body'][1]))
                if self.fail_register:
                    self._reply(m['serial'], 3, err_name='org.freedesktop.DBus.Error.ServiceUnknown')
                elif m['body'][0] in self.registered_players:
                    self.events.append(('RegisterPlayerAlreadyExists', m['body'][0]))
                    self._reply(m['serial'], 3, err_name='org.bluez.Error.AlreadyExists')
                else:
                    self.registered_players.add(m['body'][0])
                    self._reply(m['serial'], 2)
            elif m['member'] == 'Ping':
                self.events.append(('Ping', m['dest'], m['path']))
                if self.fail_ping:
                    self._reply(m['serial'], 3, err_name='org.freedesktop.DBus.Error.ServiceUnknown')
                else:
                    self._reply(m['serial'], 2)
            else:
                self.events.append(('call', m['member'], m['body']))
                self._reply(m['serial'], 2)
        elif m['type'] == 4:
            self.events.append(('signal', m['iface'], m['member'], m['path'], m['body']))
        elif m['type'] == 2:
            self.events.append(('reply', m['reply_serial'], m['dest']))


class AM(Machine):
    """Unicorn machine with mocked D-Bus AF_UNIX stream socket and stock playback state."""

    def __init__(self):
        super().__init__()
        self.bus = FakeBus()
        self.sock_open = False
        self.sock_calls = []
        self.play_status = 1     # 1 stopped, 2 playing, 3 paused
        self.play_pos = 0        # queue index
        self.pos_s = 0
        self.dur_s = 0
        self.queue_recs = []     # list of (name, track_num)
        self.q_ptr = self.alloc(0x20)
        self.setword(PLAY_QUEUE, self.q_ptr)
        self.handlers[PSYMS['stock_btplayinfo_trampoline']] = 'stock_btplayinfo'
        self.handlers[PSYMS['stock_btplaystatus_trampoline']] = 'stock_btplaystatus'
        self.handlers.pop(pod.BTPLAYINFO, None)
        self.handlers.pop(pod.BTPLAYSTATUS, None)
        self.wall = 1000
        self.mono_us = 10_000_000
        self.connect_mode = 'ok'    # 'ok', 'einprogress_ok', 'einprogress_stall', 'fail'
        self.connect_step = 0
        self.send_eagain = 0        # number of initial send() calls returning EAGAIN
        self.send_stall = False     # if True, write select times out and advances mono_us
        self.rx_step_us = 0         # monotonic time added per recv() call (models slow drip)

    def set_bt(self, flag=1, init=0, linked=1, coding=1, recv_page=0):
        self.u.mem_write(BT_FLAG, bytes([flag & 0xff]))
        self.setword(BT_INITSTATUS, init)
        self.u.mem_write(BT_LINKSTATUS, bytes([linked & 0xff]))
        self.setword(BT_SHOWCODING, coding)
        self.setword(BT_RECV_PAGE, recv_page)

    def set_track(self, title='', artist='', album='', dur_s=240, pos_s=0, track_num=1, fname='fallback.flac', play_pos=0, status=2):
        self.play_status = status
        self.play_pos = play_pos
        self.pos_s = pos_s
        self.dur_s = dur_s
        self.u.mem_write(PLAYSONG_ID3 + ID3_TITLE, (title if isinstance(title, bytes) else title.encode('utf-8'))[:255] + b'\0')
        self.u.mem_write(PLAYSONG_ID3 + ID3_ARTIST, (artist if isinstance(artist, bytes) else artist.encode('utf-8'))[:255] + b'\0')
        self.u.mem_write(PLAYSONG_ID3 + ID3_ALBUM, (album if isinstance(album, bytes) else album.encode('utf-8'))[:255] + b'\0')
        rec = self.alloc(0x60)
        fb = fname.encode('utf-8') + b'\0'
        fn_ptr = self.alloc(len(fb))
        self.u.mem_write(fn_ptr, fb)
        self.setword(rec + REC_NAME, fn_ptr)
        self.setword(rec + REC_TRACK, track_num)
        self.queue_recs = [rec] * (play_pos + 1)

    def _hook(self, u, address, size, _):
        name = self.handlers.get(address, '')
        a0, a1, a2, a3 = (u.reg_read(r) for r in (UC_MIPS_REG_A0, UC_MIPS_REG_A1, UC_MIPS_REG_A2, UC_MIPS_REG_A3))
        ret = None
        if name == 'socket':
            self.sock_calls.append(('socket', a0, a1, a2))
            self.sock_open = True
            self.connect_step = 0
            self.bus.reset_conn()
            ret = SOCK_FD
        elif name == 'connect':
            fam = self.word(a1) & 0xffff
            path = self.read_cstr(a1 + 2)
            self.sock_calls.append(('connect', fam, path, a2))
            self.connect_step += 1
            if self.bus.fail_connect or self.connect_mode == 'fail':
                self.set_errno(111)
                ret = 0xffffffff
            elif self.connect_mode in ('einprogress_ok', 'einprogress_stall'):
                if self.connect_step == 1:
                    self.set_errno(EINPROGRESS)
                    ret = 0xffffffff
                else:
                    self.set_errno(EISCONN)
                    ret = 0xffffffff
            else:
                ret = 0
        elif name == 'send':
            data = bytes(u.mem_read(a1, a2))
            self.sock_calls.append(('send', a0, len(data), a3))
            if not self.sock_open:
                self.set_errno(32)
                ret = 0xffffffff
            elif self.send_eagain > 0:
                self.send_eagain -= 1
                self.set_errno(EAGAIN)
                ret = 0xffffffff
            elif self.send_stall:
                self.set_errno(EAGAIN)
                ret = 0xffffffff
            else:
                self.bus.feed(data)
                ret = len(data)
        elif name == 'select':
            tv = struct.unpack('<ii', bytes(u.mem_read(self.word(u.reg_read(UC_MIPS_REG_SP) + 16), 8)))
            rfds = self.word(a1 + 4 * (SOCK_FD >> 5)) if a1 else 0
            wfds = self.word(a2 + 4 * (SOCK_FD >> 5)) if a2 else 0
            want_r = bool(rfds & (1 << (SOCK_FD & 31)))
            want_w = bool(wfds & (1 << (SOCK_FD & 31)))
            self.sock_calls.append(('select', a0, want_r, want_w, tv))
            if want_w:
                if self.connect_mode == 'einprogress_stall' or self.send_stall:
                    self.mono_us += tv[0] * 1_000_000 + tv[1]
                    ret = 0
                else:
                    ret = 1 if self.sock_open else 0
            else:
                if self.sock_open and len(self.bus.outbuf) > 0:
                    ret = 1
                else:
                    self.mono_us += tv[0] * 1_000_000 + tv[1]
                    ret = 0
        elif name == 'recv':
            if not self.sock_open or not self.bus.outbuf:
                ret = 0
            else:
                take = min(a2, len(self.bus.outbuf))
                if self.bus.chunk_rx > 0: take = min(take, self.bus.chunk_rx)
                chunk = bytes(self.bus.outbuf[:take])
                del self.bus.outbuf[:take]
                u.mem_write(a1, chunk)
                if self.rx_step_us: self.mono_us += self.rx_step_us
                self.sock_calls.append(('recv', a0, len(chunk)))
                ret = len(chunk)
        elif name == 'clock_gettime':
            self.setword(a1, (self.mono_us // 1_000_000) & 0xffffffff)
            self.setword(a1 + 4, ((self.mono_us % 1_000_000) * 1000) & 0xffffffff)
            ret = 0
        elif name == 'close' and a0 == SOCK_FD:
            self.sock_calls.append(('close', a0))
            self.sock_open = False
            self.bus.registered_players.clear()   # models BlueZ's D-Bus disconnect watch
            ret = 0
        elif name == 'mclGetPlayStatus':
            ret = self.play_status
        elif name == 'mclGetPlayPos':
            ret = self.play_pos
        elif name == 'deque_size':
            ret = len(self.queue_recs) if a0 == self.q_ptr else 0
        elif name == 'deque_at':
            ret = self.queue_recs[a1] if a0 == self.q_ptr and a1 < len(self.queue_recs) else 0
        elif name == 'get_playtimeandlength':
            self.setword(a0, self.pos_s)
            self.setword(a1, self.dur_s)
            ret = 1
        elif name == 'stock_btplayinfo':
            self.bus.events.append(('stock_btplayinfo',))
            ret = 1
        elif name == 'stock_btplaystatus':
            self.bus.events.append(('stock_btplaystatus',))
            ret = 1
        if ret is None: return super()._hook(u, address, size, _)
        u.reg_write(UC_MIPS_REG_V0, ret & 0xffffffff)
        u.reg_write(UC_MIPS_REG_PC, u.reg_read(UC_MIPS_REG_RA))


def tick(m, killed=0, dt=1):
    m.wall += dt
    m.call(PSYMS['btavrcp_tick'], a0=killed, count=400000)


def play_info(m):
    return m.call(pod.BTPLAYINFO, count=400000)


def play_status(m):
    return m.call(pod.BTPLAYSTATUS, count=400000)


def auth_register_tests(ctx):
    expect = ctx.expect
    m = AM()
    m.set_bt(flag=1, init=0, linked=1, coding=1)
    m.set_track(title='Blue in Green', artist='Miles Davis', album='Kind of Blue', dur_s=337, pos_s=42, track_num=3)
    tick(m)
    expect(m.sock_calls[0] == ('socket', AF_UNIX, SOCK_STREAM | SOCK_CLOEXEC | SOCK_NONBLOCK, 0),
           f'socket uses MIPS SOCK_STREAM|SOCK_CLOEXEC|SOCK_NONBLOCK: {m.sock_calls[0]}')
    expect(m.sock_calls[1] == ('connect', AF_UNIX, SOCK_PATH, 2 + len(SOCK_PATH) + 1), f'connects to system bus: {m.sock_calls[1]}')
    expect(all(c[3] == MSG_NOSIGNAL for c in m.sock_calls if c[0] == 'send'), 'every send uses MSG_NOSIGNAL')
    names = [e[0] for e in m.bus.events]
    expect(names[:5] == ['auth', 'begin', 'Hello', 'AddMatch', 'RegisterPlayer'], f'handshake sequence: {names}')
    expect(names[-1] == 'stock_btplayinfo', f'initial connect also refreshes stock g_track_meta: {names}')
    reg = next(e for e in m.bus.events if e[0] == 'RegisterPlayer')
    expect(reg[1:4] == ('org.bluez', ADAPTER_PATH, PLAYER_PATH), f'RegisterPlayer target: {reg[1:4]}')
    props = reg[4]
    keys = [k for k, _ in props]
    pdict = dict(props)
    for cap in ('CanControl', 'CanPlay', 'CanPause', 'CanGoNext', 'CanGoPrevious'):
        expect(pdict[cap] == ('b', False), f'{cap} must be false to preserve uinput buttons: {pdict.get(cap)}')
    expect(pdict['Identity'] == ('s', IDENTITY), f'Identity: {pdict.get("Identity")}')
    expect(pdict['PlaybackStatus'] == ('s', 'Playing'), f'PlaybackStatus: {pdict.get("PlaybackStatus")}')
    expect(keys.index('Metadata') < keys.index('Position'), f'Metadata must precede Position in RegisterPlayer: {keys}')
    expect(pdict['Position'] == ('x', 42 * 1000000), f'Position in microseconds: {pdict.get("Position")}')
    meta = dict(pdict['Metadata'][1])
    expect(pdict['Metadata'][0] == 'a{sv}', 'Metadata variant signature is a{sv}')
    expect(meta['xesam:title'] == ('s', 'Blue in Green'), f'title: {meta}')
    expect(meta['xesam:artist'] == ('as', ['Miles Davis']), f'artist is string array: {meta}')
    expect(meta['xesam:album'] == ('s', 'Kind of Blue'), f'album: {meta}')
    expect(meta['mpris:length'] == ('x', 337 * 1000000), f'length in microseconds: {meta}')
    expect(meta['xesam:trackNumber'] == ('i', 3), f'track number: {meta}')

    # Turning Bluetooth off closes the socket cleanly.
    m.set_bt(flag=0, linked=0, coding=0)
    tick(m)
    expect(not m.sock_open and any(c[0] == 'close' for c in m.sock_calls), 'BT off closes D-Bus socket')

    # Kill switch closes an active socket and passes hooks straight to stock.
    m.set_bt(flag=1, linked=1, coding=1)
    tick(m)
    expect(m.sock_open, 'reconnected when BT back on')
    m.bus.events.clear()
    m.fs[KILL] = b'1'
    tick(m, killed=1)
    expect(not m.sock_open, 'kill switch closes D-Bus socket')
    play_info(m)
    play_status(m)
    expect(m.bus.events == [('stock_btplayinfo',), ('stock_btplaystatus',)], f'kill switch falls straight through to stock: {m.bus.events}')


def track_order_tests(ctx):
    expect = ctx.expect
    m = AM()
    m.set_bt(flag=1, init=0, linked=1, coding=1)
    m.set_track(title='Track 1', artist='Artist 1', album='Album 1', dur_s=180, pos_s=0, track_num=1)
    tick(m)
    m.bus.events.clear()

    # Track change via hook 55: PropertiesChanged(Metadata) -> Peer.Ping -> stock_btplayinfo!
    m.set_track(title='Track 2', artist='Artist 2', album='Album 2', dur_s=245, pos_s=0, track_num=2)
    play_info(m)
    seq = [(e[0], e[2] if e[0] == 'signal' else (e[1] if len(e) > 1 else None)) for e in m.bus.events]
    expect(seq == [('signal', 'PropertiesChanged'), ('Ping', 'org.bluez'), ('stock_btplayinfo', None)],
           f'strict Metadata -> Ping -> stock ordering: {seq}')
    sig = m.bus.events[0]
    expect(sig[1] == 'org.freedesktop.DBus.Properties' and sig[3] == PLAYER_PATH, f'signal header: {sig[:4]}')
    expect(sig[4][0] == 'org.mpris.MediaPlayer2.Player' and sig[4][2] == [], 'PropertiesChanged iface and invalidated=[]')
    changed = dict(sig[4][1])
    expect(list(changed.keys()) == ['Metadata'], f'track start at pos=0 omits Position/Status when unchanged: {list(changed.keys())}')
    meta = dict(changed['Metadata'][1])
    expect(meta['xesam:title'] == ('s', 'Track 2') and meta['mpris:length'] == ('x', 245000000) and meta['xesam:trackNumber'] == ('i', 2), f'new metadata: {meta}')

    # Pause at 30 s via hook 56: stock_btplaystatus runs FIRST, then PropertiesChanged(PlaybackStatus=Paused).
    m.bus.events.clear()
    m.wall += 30
    m.pos_s = 30
    m.play_status = 3
    play_status(m)
    seq = [(e[0], e[2] if e[0] == 'signal' else None) for e in m.bus.events]
    expect(seq == [('stock_btplaystatus', None), ('signal', 'PropertiesChanged')], f'status runs stock first, then MPRIS: {seq}')
    changed = dict(m.bus.events[1][4][1])
    expect(changed == {'PlaybackStatus': ('s', 'Paused')}, f'status changed dict: {changed}')

    # Duplicate status call with unchanged status emits no redundant PropertiesChanged.
    m.bus.events.clear()
    play_status(m)
    expect(m.bus.events == [('stock_btplaystatus',)], f'unchanged status emits nothing: {m.bus.events}')

    # Resuming the same track at the paused position (30 s) via play_pause_music updates PlaybackStatus without Metadata or Seeked.
    m.bus.events.clear()
    m.play_status = 2
    m.pos_s = 30
    play_info(m)
    expect([e[0] for e in m.bus.events] == ['signal', 'stock_btplayinfo'] and dict(m.bus.events[0][4][1]) == {'PlaybackStatus': ('s', 'Playing')},
           f'in-place mid-song resume updates status without Metadata or Seeked: {m.bus.events}')

    # Pause at 30 s, seek while paused to 90 s, resume via play_info BEFORE the next tick -> emits PlaybackStatus AND Seeked(90 s)!
    m.play_status = 3
    play_status(m)
    m.bus.events.clear()
    m.play_status = 2
    m.pos_s = 90
    play_info(m)
    expect([(e[0], e[2] if e[0] == 'signal' else None) for e in m.bus.events] == [('signal', 'PropertiesChanged'), ('signal', 'Seeked'), ('stock_btplayinfo', None)],
           f'resume after seek while paused emits PlaybackStatus + Seeked: {m.bus.events}')
    expect(m.bus.events[1][4] == [90 * 1000000], f'Seeked carries new 90 s position: {m.bus.events[1]}')
    # Steady playback from 90 -> 91 s emits nothing (anchor is now synced with BlueZ).
    m.bus.events.clear()
    m.pos_s = 91
    tick(m)
    expect(m.bus.events == [], f'after seek+resume sync, steady playback emits nothing: {m.bus.events}')

    # Same pause -> seek (91 s -> 150 s) -> resume via play_status emits stock + PlaybackStatus + Seeked(150 s).
    m.play_status = 3
    play_status(m)
    m.bus.events.clear()
    m.play_status = 2
    m.pos_s = 150
    play_status(m)
    expect([(e[0], e[2] if e[0] == 'signal' else None) for e in m.bus.events] == [('stock_btplaystatus', None), ('signal', 'PropertiesChanged'), ('signal', 'Seeked')],
           f'play_status resume after paused seek emits Seeked: {m.bus.events}')
    expect(m.bus.events[2][4] == [150 * 1000000], f'play_status Seeked carries 150 s: {m.bus.events[2]}')

    # Same pause -> seek (150 s -> 20 s) -> resume detected on btavrcp_tick emits PlaybackStatus + Seeked(20 s).
    m.play_status = 3
    play_status(m)
    m.bus.events.clear()
    m.play_status = 2
    m.pos_s = 20
    tick(m)
    expect([(e[0], e[2] if e[0] == 'signal' else None) for e in m.bus.events] == [('signal', 'PropertiesChanged'), ('signal', 'Seeked')],
           f'tick resume after paused seek emits Seeked: {m.bus.events}')
    expect(m.bus.events[1][4] == [20 * 1000000], f'tick Seeked carries 20 s: {m.bus.events[1]}')

    # Invalid UTF-8 in ID3 tag is sanitized; missing title falls back to filename; missing artist/album emit "" to clear car display;
    # unknown duration (dur_s=0) explicitly sends mpris:length=0 so BlueZ clears the previous 245 s track's cached duration.
    m.bus.events.clear()
    m.set_track(title=b'', artist=b'Bad\xffTag', album=b'', dur_s=0, pos_s=0, track_num=0, fname='07_song.flac', play_pos=6, status=2)
    play_info(m)
    sig = m.bus.events[0]
    changed = dict(sig[4][1])
    expect(list(changed.keys()) == ['Metadata'], f'same Playing status omitted on next track: {list(changed.keys())}')
    meta = dict(changed['Metadata'][1])
    expect(meta['xesam:title'] == ('s', '07_song.flac'), f'filename fallback: {meta}')
    expect(meta['xesam:artist'] == ('as', ['Bad?Tag']), f'invalid UTF-8 sanitized: {meta}')
    expect(meta['xesam:album'] == ('s', ''), f'empty album clears previous value: {meta}')
    expect(meta.get('mpris:length') == ('x', 0), f'zero duration explicitly sent to clear cached duration: {meta}')
    expect(meta['xesam:trackNumber'] == ('i', 7), f'1-based play_pos fallback: {meta}')


def tick_lifecycle_tests(ctx):
    expect = ctx.expect
    m = AM()
    # BT on BEFORE car connects: registers eagerly so player is ready when car attaches.
    m.set_bt(flag=1, init=0, linked=0, coding=0)
    m.set_track(title='Waiting Song', artist='Artist', album='Album', dur_s=200, pos_s=10, track_num=1, status=2)
    tick(m)
    expect(any(e[0] == 'RegisterPlayer' for e in m.bus.events), 'registers as soon as BT is on')
    expect(not any(e[0] == 'stock_btplayinfo' for e in m.bus.events), 'no stock refresh while unlinked')

    # Car connects 1 s later while same song is at 11 s: no redundant Metadata push, stock_btplayinfo refreshes g_track_meta, no Seeked!
    m.bus.events.clear()
    m.set_bt(flag=1, init=0, linked=1, coding=1)
    m.pos_s = 11
    tick(m)
    expect(m.bus.events == [('stock_btplayinfo',)], f'link-up with same track only nudges stock: {m.bus.events}')

    # Normal playback progression (12 s, 13 s): no Seeked spam.
    m.bus.events.clear()
    m.pos_s = 12; tick(m)
    m.pos_s = 13; tick(m)
    expect(m.bus.events == [], f'steady playback emits no Seeked: {m.bus.events}')

    # User seeks forward by +30 s -> Seeked signal emitted once!
    m.pos_s = 44
    tick(m)
    expect(len(m.bus.events) == 1 and m.bus.events[0][:3] == ('signal', 'org.mpris.MediaPlayer2.Player', 'Seeked') and m.bus.events[0][4] == [44 * 1000000],
           f'forward seek emits Seeked: {m.bus.events}')

    # User seeks backward to 5 s -> Seeked signal emitted once!
    m.bus.events.clear()
    m.pos_s = 5
    tick(m)
    expect(len(m.bus.events) == 1 and m.bus.events[0][2] == 'Seeked' and m.bus.events[0][4] == [5 * 1000000],
           f'reverse seek emits Seeked: {m.bus.events}')

    # bluetoothd restart signalled via NameOwnerChanged + coalesced Release method call (and chunked recv!).
    m.bus.events.clear()
    m.bus.chunk_rx = 7   # 7-byte stream fragments test reassembly + memmove safety!
    rel_ser = m.bus.queue_release()
    m.bus.queue_name_owner_changed('org.bluez', ':1.5', ':1.9')
    m.pos_s = 6
    tick(m)
    expect(('reply', rel_ser, ':1.bluez') in m.bus.events, f'Release method call receives empty reply: {m.bus.events}')
    expect(any(e[0] == 'RegisterPlayer' for e in m.bus.events), f're-registers after bluetoothd restart: {m.bus.events}')

    # Ping error while BlueZ still holds the player disconnects cleanly so the next tick opens a fresh connection
    # and re-registers without hitting org.bluez.Error.AlreadyExists.
    m.bus.chunk_rx = 0
    m.bus.events.clear()
    m.bus.fail_ping = True
    m.set_track(title='After Crash', artist='A', album='B', dur_s=100, pos_s=0, track_num=1)
    play_info(m)
    expect(not m.sock_open and m.bus.events[-1] == ('stock_btplayinfo',),
           f'Ping error disconnects socket cleanly and still runs stock: open={m.sock_open}, events={m.bus.events}')
    m.bus.fail_ping = False
    m.bus.events.clear()
    tick(m)
    expect(m.sock_open and any(e[0] == 'Hello' for e in m.bus.events) and any(e[0] == 'RegisterPlayer' for e in m.bus.events)
           and not any(e[0] == 'RegisterPlayerAlreadyExists' for e in m.bus.events) and PLAYER_PATH in m.bus.registered_players,
           f're-connects and re-registers cleanly after Ping error without AlreadyExists: {m.bus.events}')

    # RegisterPlayer ERROR (adapter not yet ready) while linked & playing keeps initial stock refresh pending until retry succeeds.
    m2 = AM()
    m2.set_bt(flag=1, init=0, linked=1, coding=1)
    m2.set_track(title='Retry Song', artist='A', album='B', dur_s=180, pos_s=5, track_num=1, status=2)
    m2.bus.fail_register = True
    tick(m2)
    expect(m2.sock_open and not any(e[0] == 'stock_btplayinfo' for e in m2.bus.events),
           f'bus error keeps socket open and defers stock refresh: {m2.bus.events}')
    m2.bus.fail_register = False
    m2.bus.events.clear()
    tick(m2)
    expect([e[0] for e in m2.bus.events] == ['RegisterPlayer', 'stock_btplayinfo'],
           f'retry registers AND runs deferred stock refresh: {m2.bus.events}')

    # Non-blocking connect (EINPROGRESS -> write select -> EISCONN) and transient send EAGAIN complete cleanly.
    m3 = AM()
    m3.set_bt(flag=1, init=0, linked=0, coding=0)
    m3.connect_mode = 'einprogress_ok'
    m3.send_eagain = 2
    tick(m3)
    expect(m3.sock_open and any(e[0] == 'RegisterPlayer' for e in m3.bus.events),
           f'non-blocking EINPROGRESS connect + send EAGAIN succeed: {m3.bus.events}')
    expect(any(c[0] == 'select' and c[3] for c in m3.sock_calls), 'write-wait select used for EINPROGRESS/EAGAIN')

    # Stalled non-blocking connect aborts within the 100 ms deadline and closes the socket.
    m4 = AM()
    m4.set_bt(flag=1, init=0, linked=0, coding=0)
    m4.connect_mode = 'einprogress_stall'
    t0 = m4.mono_us
    tick(m4)
    expect(not m4.sock_open and m4.mono_us - t0 <= TIMEOUT_US,
           f'stalled connect closes socket within deadline: open={m4.sock_open}, elapsed={m4.mono_us - t0}')

    # Stalled non-blocking send disconnects cleanly within the 100 ms deadline.
    m5 = AM()
    m5.set_bt(flag=1, init=0, linked=1, coding=1)
    m5.set_track(title='Before Stall', artist='A', album='B', dur_s=100, pos_s=0, track_num=1)
    tick(m5)
    m5.send_stall = True
    m5.set_track(title='During Stall', artist='A', album='B', dur_s=100, pos_s=0, track_num=2)
    t0 = m5.mono_us
    play_info(m5)
    expect(not m5.sock_open and m5.mono_us - t0 <= TIMEOUT_US and m5.bus.events[-1] == ('stock_btplayinfo',),
           f'stalled send disconnects within deadline and still runs stock: open={m5.sock_open}, dt={m5.mono_us - t0}')

    # Slow fragmented recv shares a single overall deadline (does not restart 100 ms per fragment).
    m6 = AM()
    m6.set_bt(flag=1, init=0, linked=0, coding=0)
    m6.bus.chunk_rx = 3
    m6.rx_step_us = 40_000   # 40 ms per 3-byte chunk -> exceeds 100 ms overall deadline during auth/Hello
    t0 = m6.mono_us
    tick(m6)
    expect(not m6.sock_open and m6.mono_us - t0 < 2 * TIMEOUT_US,
           f'slow fragment drip hits overall deadline and disconnects: open={m6.sock_open}, dt={m6.mono_us - t0}')


def boot_guard_tests(ctx):
    expect = ctx.expect
    m = AM()
    m.set_bt(flag=0, init=0, linked=0, coding=0)
    # Adjacent 1-byte stock globals (digital_flag @0xa0a1e1, equalizer_flag @0xa0a1e2) set while bluetoothflag @0xa0a1e0 == 0!
    m.u.mem_write(DIGITAL_FLAG, b'\x01')
    m.u.mem_write(EQUALIZER_FLAG, b'\x01')
    m.setword(pod.DATA['SYSTEM_BAR'][0], 0)
    play_info(m)
    play_status(m)
    tick(m)
    m.wall += 1
    m.call(PSYMS['bp_capacity'], count=400000)
    expect(m.sock_calls == [] and m.word(PSYMS['btavrcp_live']) == 0,
           f'no socket I/O when bluetoothflag byte is 0 even with digital_flag/equalizer_flag set: {m.sock_calls}')
    expect(m.bus.events == [('stock_btplayinfo',), ('stock_btplaystatus',)], f'both hooks fall through to stock: {m.bus.events}')

    # Receiver page active: no registration / no socket I/O.
    m.bus.events.clear()
    m.set_bt(flag=1, init=0, linked=1, coding=1, recv_page=2)
    play_info(m)
    play_status(m)
    tick(m)
    expect(m.sock_calls == [], f'receiver page skips MPRIS: {m.sock_calls}')
    expect(m.bus.events == [('stock_btplayinfo',), ('stock_btplaystatus',)], f'receiver page falls through to stock: {m.bus.events}')

    # bp_capacity fast-path gate: BT on registers, then kill switch disconnects via btavrcp_live and clears it.
    m2 = AM()
    m2.setword(pod.DATA['SYSTEM_BAR'][0], 0)
    m2.set_bt(flag=1, init=0, linked=1, coding=1)
    m2.set_track(title='Gate Track', artist='A', album='B', dur_s=120, pos_s=0, track_num=1)
    m2.wall += 1
    m2.call(PSYMS['bp_capacity'], count=400000)
    expect(m2.sock_open and m2.word(PSYMS['btavrcp_live']) == 1, 'bp_capacity registers when BT_FLAG is on and sets btavrcp_live')
    m2.present.add(KILL)
    m2.wall += 1
    m2.call(PSYMS['bp_capacity'], count=400000)
    expect(not m2.sock_open and m2.word(PSYMS['btavrcp_live']) == 0, 'bp_capacity disconnects on kill switch via btavrcp_live and clears it')


SECTIONS = [auth_register_tests, track_order_tests, tick_lifecycle_tests, boot_guard_tests]
