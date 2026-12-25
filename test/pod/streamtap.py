"""Stream cache tap (patch/streamtap.h, patch/streamtap_player.c, docs/modules/streamtap.md): hciplayer's read-only
wrapper around stock stream_read_internal (0x4a6014), its binary pins, control cache, slot table and .part/.done
records under Unicorn with stock read and libc mocked."""
import json, os, struct
from harness import *   # noqa: F401,F403  (test/patch.py initialises the harness before loading a module)
from unicorn import UC_HOOK_CODE
from unicorn.mips_const import UC_MIPS_REG_A0, UC_MIPS_REG_A1, UC_MIPS_REG_A2, UC_MIPS_REG_A3, UC_MIPS_REG_PC, UC_MIPS_REG_RA, UC_MIPS_REG_V0
import mod_player

PEQ = sibling('peq')

CTL, DIR = '/tmp/m1plus-stream-cache', '/mnt/mmc/.m1plus/ne-stream'
KILL = '/mnt/mmc/m1plus-off'
MAGIC, DONE_MAGIC = b'M1ST001\0', b'M1SD001\0'
CTL_LEN, DONE_LEN = 8 + 12 + 64, 8 + 12 + 512
STOCK_READ = mod_player.STREAM_READ
URL = 'http://m7.music.126.net/a.flac'


def fnv(url):
    h = 2166136261
    for b in url.encode():
        h = ((h ^ b) * 16777619) & 0xffffffff
    return h


def tap_paths(url, gen):
    return tuple(f'{DIR}/{fnv(url):08x}-{gen:08x}.{ext}' for ext in ('part', 'done'))


def ctl(gen=7, max_file=100, max_total=200, host='music.126.net', magic=MAGIC):
    host = host.encode() if isinstance(host, str) else host
    return struct.pack('<8sIII64s', magic, gen, max_file, max_total, host.ljust(64, b'\0')[:64])


def unpack_done(raw):
    magic, h, gen, size, url = struct.unpack('<8sIII512s', raw)
    return magic, h, gen, size, url.split(b'\0', 1)[0].decode()


class TapPlayer(PEQ.Player):
    """hciplayer with stock stream_read_internal scripted per stream, and its libc routed to an in-memory files dict."""
    def __init__(self, files=None):
        super().__init__(files)
        self.tap = self.manifest['symbols']['streamtap_read']
        self.script = {}
        self.stock_calls = []
        self.fail_writes = set()
        self.dirs = set()
        self.mutex_locked = False
        self.mutex_addr = 0
        self.traps[STOCK_READ] = 'stream_read_internal'
        self.u.hook_add(UC_HOOK_CODE, self._trap, begin=STOCK_READ, end=STOCK_READ)

    def malloc(self, n):
        return super().malloc(n)

    # ---- streams and scripted stock reads
    def stream(self, url=URL, type=2, pos=0, eof=0):
        s = self.malloc(0x90)
        self.setword(s + 0x18, type)
        self.pos(s, pos)
        self.setword(s + 0x48, eof)
        self.setword(s + 0x5c, self.cstr(url) if url is not None else 0)
        return s

    def pos(self, s, v):
        self.setword(s + 0x30, v & 0xffffffff)
        self.setword(s + 0x34, (v >> 32) & 0xffffffff)

    def queue(self, s, data=b'', ret=None, eof=0):
        if isinstance(data, str): data = data.encode()
        if ret is None: ret = len(data)
        self.script.setdefault(s, []).append((ret, data, eof))

    def read(self, s, n, data=b'', ret=None, eof=0):
        self.queue(s, data, ret, eof)
        buf = self.malloc(max(n, 1))
        self.u.mem_write(buf, b'\x5a' * max(n, 1))
        got = self.call(self.tap, s, buf, n)
        out = bytes(self.u.mem_read(buf, max(n, 0)))
        assert not self.mutex_locked, 'mutex left locked'
        return got, out

    def _stock_read(self, u):
        s, buf, length = (u.reg_read(r) for r in (UC_MIPS_REG_A0, UC_MIPS_REG_A1, UC_MIPS_REG_A2))
        self.stock_calls.append((s, length))
        q = self.script.get(s, [])
        assert q, f'no scripted read for stream {s:#x}'
        ret, data, eof = q.pop(0)
        if buf and data and length > 0:
            chunk = data[:length]
            if chunk: u.mem_write(buf, chunk)
        if ret > 0:
            lo, hi = self.word(s + 0x30), self.word(s + 0x34)
            p = ((hi << 32) | lo) + ret
            self.pos(s, p & (2 ** 64 - 1))
        self.setword(s + 0x48, 1 if eof else 0)
        u.reg_write(UC_MIPS_REG_V0, ret & 0xffffffff)
        u.reg_write(UC_MIPS_REG_PC, u.reg_read(UC_MIPS_REG_RA))

    # ---- libc traps
    def _trap(self, u, address, size, user):
        if address == STOCK_READ:
            self._stock_read(u)
            return
        name = self.traps[address]
        if name not in ('fopen', 'fread', 'fwrite', 'fclose', 'unlink', 'mkdir',
                        'pthread_mutex_lock', 'pthread_mutex_unlock', 'clock_gettime'):
            return super()._trap(u, address, size, user)
        a0, a1, a2, a3 = (u.reg_read(r) for r in (UC_MIPS_REG_A0, UC_MIPS_REG_A1, UC_MIPS_REG_A2, UC_MIPS_REG_A3))
        ret = 0
        if name == 'fopen':
            path, mode = self.read_cstr(a0).decode(), self.read_cstr(a1).decode()
            self.calls.append(('fopen', path, mode))
            if 'w' in mode:
                self.files[path] = b''
            elif path not in self.files:
                ret = 0
                u.reg_write(UC_MIPS_REG_V0, ret)
                u.reg_write(UC_MIPS_REG_PC, u.reg_read(UC_MIPS_REG_RA))
                return
            h = self.malloc(4)
            self.handles[h] = [path, len(self.files[path]) if 'a' in mode else 0]
            ret = h
        elif name == 'fread':
            data = self.files.get(self.handles[a3][0], b'')
            pos = self.handles[a3][1]
            chunk = data[pos:pos + a1 * a2]
            if chunk: u.mem_write(a0, chunk)
            self.handles[a3][1] = pos + len(chunk)
            ret = len(chunk) // a1 if a1 else 0
        elif name == 'fwrite':
            path, pos = self.handles[a3]
            nbytes = a1 * a2
            if path in self.fail_writes:
                self.calls.append(('fwrite-fail', path, nbytes))
                ret = 0
            else:
                chunk = bytes(u.mem_read(a0, nbytes))
                data = bytearray(self.files.get(path, b''))
                if pos > len(data): data.extend(b'\0' * (pos - len(data)))
                data[pos:pos + len(chunk)] = chunk
                self.files[path] = bytes(data)
                self.handles[a3][1] = pos + len(chunk)
                ret = len(chunk) // a1 if a1 else 0
        elif name == 'fclose':
            if a0 in self.handles: self.handles.pop(a0); ret = 0
            else: ret = -1
        elif name == 'unlink':
            path = self.read_cstr(a0).decode()
            self.calls.append(('unlink', path))
            if path in self.files: del self.files[path]; ret = 0
            else: ret = -1
        elif name == 'mkdir':
            path = self.read_cstr(a0).decode()
            self.calls.append(('mkdir', path))
            if path in self.dirs: ret = -1
            else: self.dirs.add(path); ret = 0
        elif name == 'pthread_mutex_lock':
            assert not self.mutex_locked, 'recursive mutex lock'
            assert a0 != 0, 'mutex address'
            self.mutex_locked, self.mutex_addr, ret = True, a0, 0
        elif name == 'pthread_mutex_unlock':
            assert self.mutex_locked and a0 == self.mutex_addr, 'unlock without its lock'
            self.mutex_locked, ret = False, 0
        elif name == 'clock_gettime':
            assert a0 == 1, 'CLOCK_MONOTONIC'
            u.mem_write(a1, struct.pack('<ii', self.clock // 1000, self.clock % 1000 * 1000000))
            ret = 0
        u.reg_write(UC_MIPS_REG_V0, ret & 0xffffffff)
        u.reg_write(UC_MIPS_REG_PC, u.reg_read(UC_MIPS_REG_RA))


def player(ctl_bytes=True, files=None, **kw):
    f = dict(files or {})
    if ctl_bytes is True: f[CTL] = ctl(**kw)
    elif ctl_bytes: f[CTL] = ctl_bytes
    return TapPlayer(f)


def stream_files(p):
    return {k: v for k, v in p.files.items() if k.startswith(DIR + '/')}


def player_tests(ctx):
    expect = ctx.expect

    # ---- pins, call sites and manifest
    stock = open(os.path.join(paths.find_stock(paths.ZIP), 'rootfs', mod_player.REL), 'rb').read()
    built = open(os.path.join(WORK, 'rootfs', mod_player.REL), 'rb').read()
    manifest = json.load(open(os.path.join(WORK, 'playerbuild', 'manifest.json')))
    w = mod_player.word
    expect(mod_player.STREAM_READ == 0x4a6014, 'STREAM_READ is stock stream_read_internal')
    for addr, old, name in mod_player.STREAM_READ_CALLS:
        fn = manifest['symbols'][name]
        expect(w(stock, addr) == old and w(built, addr) == (0x0c000000 | fn >> 2),
               f'{name} at {addr:#x}: stock {old:#010x} -> jal {fn:#x}')
    expect([(c['addr'], c['stock'], c['target'], c['name']) for c in manifest['stream_read_calls']]
           == [(a, old, manifest['symbols'][n], n) for a, old, n in mod_player.STREAM_READ_CALLS],
           'the manifest records all six stream_read_calls')
    new_pins = (0x4a6014, 0x4a6058, 0x4a6090, 0x4a6170, 0x4a6228, 0x4a622c, 0x4a6234, 0x4a626c,
                0x4a6270, 0x4a6274, 0x4a5b10, 0x4a68c4, 0x4a68d8)
    expect(set(new_pins) <= {a for a, _, _ in mod_player.PINS}, 'stream_read_internal fields and stream url sites are pinned')
    for at in new_pins + tuple(a for a, _, _ in mod_player.STREAM_READ_CALLS):
        bad = bytearray(stock); bad[pod.fileoff(bad, at)] ^= 1
        keep = mod_player.PLAYER_SHA
        mod_player.PLAYER_SHA = pod.sha(bytes(bad))
        try:
            mod_player.check_stock(bytes(bad)); refused = False
        except ValueError: refused = True
        finally: mod_player.PLAYER_SHA = keep
        expect(refused, f'{at:#x} changed: check_stock refuses it')

    # ---- gating: no control, bad magic/fields, kill switch, local path, wrong host/radio; stock forwarding
    sdata = b'STREAMDATA' * 4   # 40 bytes
    bad_ctls = [
        ('no control', dict(ctl_bytes=False), {}),
        ('bad magic', dict(ctl_bytes=ctl(magic=b'M1ST000\0')), {}),
        ('zero gen', dict(ctl_bytes=ctl(gen=0)), {}),
        ('zero max_file', dict(ctl_bytes=ctl(max_file=0)), {}),
        ('zero max_total', dict(ctl_bytes=ctl(max_total=0)), {}),
        ('empty host', dict(ctl_bytes=ctl(host='')), {}),
        ('unprintable host', dict(ctl_bytes=ctl(host=b'music.126.net\x01')), {}),
        ('kill file', dict(ctl_bytes=True), {KILL: b''}),
        ('local path', dict(ctl_bytes=True), {}, '/mnt/mmc/a.flac', 2),
        ('file URL', dict(ctl_bytes=True), {}, 'file:///mnt/mmc/a.flac', 2),
        ('wrong host', dict(ctl_bytes=True), {}, 'http://evil.example/a.flac', 2),
        ('radio host', dict(ctl_bytes=True), {}, 'http://radio.example/a.flac', 2),
        ('host suffix trap', dict(ctl_bytes=True), {}, 'http://music.126.net.evil/a.flac', 2),
        ('host prefix trap', dict(ctl_bytes=True), {}, 'http://evilmusic.126.net/a.flac', 2),
        ('local stream type', dict(ctl_bytes=True), {}, URL, 0),
    ]
    for label, kw, extra, *st in bad_ctls:
        p = player(files=extra, **kw)
        s = p.stream(st[0] if st else URL, st[1] if st else 2)
        got, out = p.read(s, len(sdata), sdata)
        expect(got == len(sdata) and out == sdata and not stream_files(p),
               f'{label}: stock ret {got} and buffer forwarded, no part/done written ({stream_files(p)})')
        expect(p.stock_calls == [(s, len(sdata))], f'{label}: stock stream_read_internal runs once')
    # https and a subdomain of the control host are accepted
    p = player()
    https = 'https://m7.music.126.net/a.flac'
    s = p.stream(https)
    got, out = p.read(s, 12, b'https-bytes!')
    part, done = tap_paths(https, 7)
    expect(got == 12 and p.files.get(part) == b'https-bytes!' and done not in p.files, 'https subdomain host matches control host')

    # lavf / FFmpeg HTTPS stream type 8 is accepted too
    p = player()
    s = p.stream(URL, type=8)
    part, done = tap_paths(URL, 7)
    d8 = b'type8-lavf-bytes!'
    got, out = p.read(s, len(d8), d8)
    expect(got == len(d8) and out == d8 and p.files.get(part) == d8 and done not in p.files,
           'stream type 8 writes the part')
    got, _ = p.read(s, 0, b'', ret=0, eof=1)
    expect(got == 0 and done in p.files and p.files.get(part) == d8 and
           unpack_done(p.files[done]) == (DONE_MAGIC, fnv(URL), 7, len(d8), URL),
           'stream type 8 EOF writes the .done record')

    # ---- valid control gen 7: write, continue, finish .done
    p = player()
    s = p.stream(URL)
    part, done = tap_paths(URL, 7)
    a40, b60 = b'A' * 40, b'B' * 60
    got, out = p.read(s, 40, a40)
    expect(got == 40 and out == a40 and p.files.get(part) == a40 and done not in p.files,
           'read 40 at pos 0 writes STREAMTAP_DIR/<hash8>-00000007.part')
    got, out = p.read(s, 60, b60)
    expect(got == 60 and out == b60 and p.files.get(part) == a40 + b60 and done not in p.files,
           'read 60 at pos 40 appends to the same part')
    got, out = p.read(s, 64, b'', ret=0, eof=1)
    expect(got == 0 and done in p.files and p.files[part] == a40 + b60, 'EOF closes the part and writes .done')
    expect(done in p.files and len(p.files[done]) == DONE_LEN and unpack_done(p.files[done]) == (DONE_MAGIC, fnv(URL), 7, 100, URL),
           f'.done parses as streamtap_done_t ({unpack_done(p.files[done]) if done in p.files else None})')
    expect(any(c[0] == 'mkdir' and c[1] == DIR for c in p.calls), 'the tap creates STREAMTAP_DIR before the part')

    # a completed .done path stays reserved until demo removes/adopts it
    s2 = p.stream(URL)
    newdata = b'N' * 50
    keep_part, keep_done = p.files[part], p.files[done]
    calls0 = len(p.calls)
    got, out = p.read(s2, len(newdata), newdata)
    expect(got == len(newdata) and out == newdata and p.files.get(part) == keep_part
           and p.files.get(done) == keep_done and done in p.files
           and not any(c == ('fopen', part, 'wb') for c in p.calls[calls0:]),
           'a second stream for the same URL+gen at pos0 is refused while .done exists and leaves part/done intact')
    del p.files[done]
    p.pos(s2, 0)
    got, out = p.read(s2, len(newdata), newdata)
    expect(got == len(newdata) and out == newdata and p.files.get(part) == newdata and done not in p.files,
           'after .done is removed the second stream starts and writes a new part')

    # non-EOF 0 keeps the slot and the next read continues
    p = player()
    s = p.stream(URL)
    part, done = tap_paths(URL, 7)
    p.read(s, 20, b'a' * 20)
    got, _ = p.read(s, 0, b'', ret=0, eof=0)
    expect(got == 0 and done not in p.files and p.files.get(part) == b'a' * 20,
           'read 0 without eof keeps the slot and writes no .done')
    p.read(s, 30, b'b' * 30)
    expect(p.files.get(part) == b'a' * 20 + b'b' * 30 and done not in p.files, 'the read after a non-EOF 0 keeps writing')

    # ---- pos0 == 0 restarts and truncates the existing part
    p = player()
    s = p.stream(URL)
    part, done = tap_paths(URL, 7)
    p.read(s, 20, b'1' * 20)
    p.pos(s, 0)
    got, out = p.read(s, 12, b'r' * 12)
    expect(got == 12 and p.files.get(part) == b'r' * 12 and done not in p.files,
           'pos0 == 0 on an active slot truncates the part and restarts it')
    p.read(s, 8, b's' * 8)
    expect(p.files.get(part) == b'r' * 12 + b's' * 8, 'the restarted slot continues from the new expected size')

    # a reused stream pointer carrying a different URL: old part dropped, new URL path and .done
    old, new = 'http://m7.music.126.net/old.flac', 'http://m7.music.126.net/new.flac'
    p = player(max_file=200, max_total=200)
    s = p.stream(old)
    old_part, old_done = tap_paths(old, 7)
    new_part, new_done = tap_paths(new, 7)
    p.read(s, 20, b'o' * 20)
    p.setword(s + 0x5c, p.cstr(new))
    p.pos(s, 0)
    newbytes = b'n' * 30
    got, out = p.read(s, 30, newbytes)
    expect(got == 30 and out == newbytes and old_part not in p.files and old_done not in p.files
           and p.files.get(new_part) == newbytes and new_done not in p.files,
           'a reused stream pointer with a new URL drops the old part and starts the new URL path')
    got, _ = p.read(s, 0, b'', ret=0, eof=1)
    expect(got == 0 and p.files.get(new_part) == newbytes and new_done in p.files
           and unpack_done(p.files[new_done]) == (DONE_MAGIC, fnv(new), 7, len(newbytes), new),
           'the reused stream pointer finalizes .done with the new URL and hash')

    # host no longer allowed on a pos0 restart of the same stream pointer
    p = player()
    s = p.stream(URL)
    part, _ = tap_paths(URL, 7)
    p.read(s, 20, b'h' * 20)
    p.files[CTL] = ctl(host='other.example')
    p.clock += 1000
    p.pos(s, 0)
    got, out = p.read(s, 10, b'u' * 10)
    expect(got == 10 and out == b'u' * 10 and part not in p.files and not stream_files(p),
           'a host no longer allowed on a pos0 restart drops the old part and opens none')

    # ---- pos mismatch aborts; later pos != 0 writes nothing
    p = player()
    s = p.stream(URL)
    part, done = tap_paths(URL, 7)
    p.read(s, 20, b'x' * 20)
    p.pos(s, 10)
    got, out = p.read(s, 5, b'j' * 5)
    expect(got == 5 and out == b'j' * 5 and part not in p.files and done not in p.files,
           'pos 10 when expected 20 unlinks the part and stops, stock ret/buffer unchanged')
    got, out = p.read(s, 5, b'z' * 5)
    expect(got == 5 and out == b'z' * 5 and part not in p.files and done not in p.files and not stream_files(p),
           'later pos != 0 reads without a slot write nothing')

    # ---- max_file / max_total limits abort and return stock ret
    p = player()
    s = p.stream(URL)
    part, done = tap_paths(URL, 7)
    p.read(s, 40, b'a' * 40)
    got, out = p.read(s, 61, b'f' * 61)
    expect(got == 61 and out == b'f' * 61 and part not in p.files and done not in p.files,
           'a read pushing the part past max_file unlinks it and returns the stock ret')
    p2 = player()
    s2 = p2.stream('http://m7.music.126.net/big.flac')
    part2, done2 = tap_paths('http://m7.music.126.net/big.flac', 7)
    got, out = p2.read(s2, 101, b'o' * 101)   # > max_file=100 on a new stream
    expect(got == 101 and out == b'o' * 101 and part2 not in p2.files and done2 not in p2.files and not stream_files(p2),
           'a new stream whose first read exceeds max_file writes no part')

    # shared max_total across URLs: B aborting over the total leaves A
    p = player(max_file=200, max_total=200)
    ua, ub = 'http://m7.music.126.net/a.flac', 'http://m7.music.126.net/b.flac'
    pa, _ = tap_paths(ua, 7); pb, db = tap_paths(ub, 7)
    sa, sb = p.stream(ua), p.stream(ub)
    p.read(sa, 150, b'a' * 150)
    p.read(sb, 30, b'b' * 30)
    got, out = p.read(sb, 25, b'c' * 25)   # B: 30+25 <= max_file, used 180+25 > 200
    expect(got == 25 and out == b'c' * 25 and p.files.get(pa) == b'a' * 150 and pb not in p.files and db not in p.files,
           'the second URL shares max_total: a read over the remaining budget unlinks its part, the first part stays')
    # a new URL over the remaining total writes nothing
    sc = p.stream('http://m7.music.126.net/c.flac')
    pc, _ = tap_paths('http://m7.music.126.net/c.flac', 7)
    got, out = p.read(sc, 60, b'n' * 60)   # used 150, remaining 50
    expect(got == 60 and out == b'n' * 60 and pc not in p.files and not any(k.endswith('.done') for k in stream_files(p)),
           'a new URL exceeding remaining max_total opens no part')

    # ---- fwrite failure and done write failure clean up, no crash, stock ret returned
    p = player()
    s = p.stream(URL)
    part, done = tap_paths(URL, 7)
    p.read(s, 20, b'p' * 20)
    p.fail_writes.add(part)
    got, out = p.read(s, 10, b'q' * 10)
    expect(got == 10 and out == b'q' * 10 and part not in p.files and done not in p.files,
           'fwrite failure unlinks the part, no done, stock ret/buffer returned')
    p = player()
    s = p.stream(URL)
    part, done = tap_paths(URL, 7)
    p.read(s, 20, b'p' * 20)
    p.fail_writes.add(done)
    got, out = p.read(s, 0, b'', ret=0, eof=1)
    expect(got == 0 and done not in p.files and part not in p.files,
           'a failed .done write removes both .done and .part')

    # ---- generation change after the 1000 ms control cache expires removes old part
    p = player()
    s = p.stream(URL)
    part7, done7 = tap_paths(URL, 7)
    p.read(s, 40, b'g' * 40)
    expect(part7 in p.files, 'gen 7 part exists before the control change')
    p.files[CTL] = ctl(gen=8, max_file=100, max_total=200)
    p.clock += 999
    got, out = p.read(s, 5, b'j' * 5)
    expect(got == 5 and out == b'j' * 5 and part7 in p.files and done7 not in p.files,
           'the control file is not re-read before the 1000 ms cache interval')
    p.clock += 1
    got, out = p.read(s, 10, b'h' * 10)
    expect(got == 10 and out == b'h' * 10 and part7 not in p.files and done7 not in p.files,
           'gen change after clock += 1000 unlinks the old part')
    s2 = p.stream('http://m7.music.126.net/new.flac')
    part8, done8 = tap_paths('http://m7.music.126.net/new.flac', 8)
    newdata = b'newgen' * 2 + b'new'
    got, out = p.read(s2, 15, newdata)
    expect(got == 15 and p.files.get(part8) == newdata and done8 not in p.files,
           'a new stream then writes under the new generation')

    # ---- new stream with a new generation at pos0 reloads control within the 1000 ms cache interval
    p = player()
    s = p.stream(URL)
    part7, done7 = tap_paths(URL, 7)
    p.read(s, 20, b'g' * 20)
    p.files[CTL] = ctl(gen=8, max_file=100, max_total=200)
    s8 = p.stream(URL)
    data8 = b'n' * 30
    got, out = p.read(s8, 30, data8)
    part8, done8 = tap_paths(URL, 8)
    expect(got == 30 and out == data8 and part7 not in p.files and done7 not in p.files
           and p.files.get(part8) == data8 and done8 not in p.files,
           'a new stream at pos0 reloads a changed control within 1000 ms, aborts the old-gen slot and writes the new gen part')

    # ---- multi-stream: separate parts, duplicate not opened, 5th evicts oldest
    p = player(max_file=200, max_total=1000)
    urls = [f'http://m7.music.126.net/{c}.flac' for c in 'abcde']
    ss = [p.stream(u) for u in urls]
    parts = [tap_paths(u, 7)[0] for u in urls]
    for i in range(2):
        p.read(ss[i], 10, bytes([65 + i]) * 10)
    expect(all(p.files.get(parts[i]) == bytes([65 + i]) * 10 for i in range(2)) and parts[0] != parts[1],
           'two URLs write separate parts')
    p.read(ss[2], 10, b'C' * 10)
    p.read(ss[3], 10, b'D' * 10)
    expect(all(parts[i] in p.files for i in range(4)) and not any(k.endswith('.done') for k in stream_files(p)),
           'four active streams own four parts')
    dup = p.stream(urls[0])
    got, out = p.read(dup, 10, b'Z' * 10)
    expect(got == 10 and out == b'Z' * 10 and p.files.get(parts[0]) == b'A' * 10 and parts[4] not in p.files,
           'a second stream for the same hash+gen is not opened and does not overwrite the first part')
    p.read(ss[4], 10, b'E' * 10)
    expect(parts[0] not in p.files and all(parts[i] in p.files for i in (1, 2, 3, 4)),
           'the 5th active stream evicts the oldest part')

    # over-budget / over-max_file fifth streams leave the existing four parts intact
    p = player(max_file=100, max_total=100)
    urls4 = [f'http://m7.music.126.net/o{i}.flac' for i in range(5)]
    ss4 = [p.stream(u) for u in urls4]
    parts4 = [tap_paths(u, 7)[0] for u in urls4]
    for i in range(4):
        p.read(ss4[i], 20, bytes([97 + i]) * 20)
    expect(all(p.files.get(parts4[i]) == bytes([97 + i]) * 20 for i in range(4)),
           'four active parts before the over-budget fifth stream')
    got, out = p.read(ss4[4], 50, b'z' * 50)
    expect(got == 50 and out == b'z' * 50 and parts4[4] not in p.files
           and all(p.files.get(parts4[i]) == bytes([97 + i]) * 20 for i in range(4))
           and not any(k.endswith('.done') for k in stream_files(p)),
           'an over-budget fifth stream leaves the existing four parts intact')
    big = 'http://m7.music.126.net/overfile.flac'
    sbig = p.stream(big)
    partbig, donebig = tap_paths(big, 7)
    got, out = p.read(sbig, 101, b'y' * 101)
    expect(got == 101 and out == b'y' * 101 and partbig not in p.files and donebig not in p.files
           and all(p.files.get(parts4[i]) == bytes([97 + i]) * 20 for i in range(4)),
           'an over-max_file fifth stream leaves the existing four parts intact')

    # full table where only evicting the oldest makes the fifth stream affordable
    p = player(max_file=100, max_total=100)
    urls5 = [f'http://m7.music.126.net/f{i}.flac' for i in range(5)]
    ss5 = [p.stream(u) for u in urls5]
    parts5 = [tap_paths(u, 7)[0] for u in urls5]
    for i in range(4):
        p.read(ss5[i], 20, bytes([97 + i]) * 20)
    got, out = p.read(ss5[4], 30, b'F' * 30)   # 80+30 > 100, but 80-20+30 = 90 <= 100
    expect(got == 30 and out == b'F' * 30 and parts5[0] not in p.files
           and all(p.files.get(parts5[i]) == bytes([97 + i]) * 20 for i in (1, 2, 3))
           and p.files.get(parts5[4]) == b'F' * 30,
           'a full-table fifth stream evicts the oldest and starts when that makes it affordable')
    p.read(ss5[4], 10, b'G' * 10)   # used 90 + 10 = 100
    expect(p.files.get(parts5[4]) == b'F' * 30 + b'G' * 10 and parts5[0] not in p.files,
           'used_total after the eviction counts the remaining parts and the new one')
    got, out = p.read(ss5[4], 1, b'H')
    expect(got == 1 and out == b'H' and parts5[4] not in p.files
           and all(p.files.get(parts5[i]) == bytes([97 + i]) * 20 for i in (1, 2, 3)),
           'a further byte at used_total 100 exceeds max_total and removes the fifth part')

    # ---- kill switch / invalid control on EOF forced reload abort the part without .done
    p = player()
    s = p.stream(URL)
    part, done = tap_paths(URL, 7)
    p.read(s, 20, b'k' * 20)
    del p.files[CTL]
    got, _ = p.read(s, 0, b'', ret=0, eof=1)
    expect(got == 0 and part not in p.files and done not in p.files,
           'EOF forced control reread sees the missing control and removes the part')
    p = player()
    s = p.stream(URL)
    part, done = tap_paths(URL, 7)
    p.read(s, 20, b'k' * 20)
    got, _ = p.read(s, 0, b'', ret=-1, eof=0)
    expect(got == -1 and part not in p.files and done not in p.files,
           'a stock read error removes the active part and forwards the error')
    p = player()
    s = p.stream(URL)
    part, done = tap_paths(URL, 7)
    p.read(s, 20, b'k' * 20)
    p.files[KILL] = b''
    p.clock += 1000
    p.read(s, 5, b'm' * 5)
    expect(part not in p.files and done not in p.files, 'the kill switch on a cached-control reread removes the active part')


SECTIONS = [player_tests]
