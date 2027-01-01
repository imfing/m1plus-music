"""Internet Radio (patch/radio.c, patch/radiopage.c, patch/radionp.c, docs/modules/radio.md): the parsers (playlist, CSV stations, countries and genres, the escape, the caption), the pure
state table (every cell, the single restart, the Wi-Fi rule), the start through stock's hciplayer (the DAC readied, the resume position, the URL, the refusals), the tick that reconciles with
stock's status (connecting, playing, pause, stall, end, time-out, socket change), stop from every state and the hand-over hook, the keep-awake calls, the directory fetch (guards,
options, answers), the card files (favourites written atomically, recent stations) and the pages (asset, rows, taps, the sheet, Now Playing). The compiled payload runs under Unicorn;
hciplayer, the network and the DAC are not run: stock's calls are mocks that set the same flags stock does."""
import os, struct
from harness import *   # noqa: F401,F403  (test/patch.py initialises the harness before loading a module)

PCP = sibling('podcasts')
PCN = sibling('pcnet')   # the podcast network machine: the card, libcurl and libjpeg mocks the logo worker runs on
CA, RADIO_DIR = '/etc/m1plus-cacert.pem', '/mnt/mmc/Radio'
KILL, KILL_DATA = '/mnt/mmc/m1plus-off', '/mnt/data/m1plus-off'   # the kill switch on the card and in flash (home_off reads both)
FAVS, RECENT = RADIO_DIR + '/favourites.m3u', '/mnt/data/m1plus/radio-recent'
PLAYSPEED = pod.DATA['PLAYSPEED_MODE'][0]
DACOFF, G_OUT, G_VOL = pod.DATA['DACOFF_TIME'][0], pod.DATA['G_HEADSET_OUTPUT'][0], pod.DATA['G_VOLUME'][0]
RESUME, RUNNING, SOCK = pod.DATA['RESUME_POS'][0], pod.DATA['HCI_RUNNING'][0], pod.DATA['HCI_SOCK_FD'][0]
ST = dict(IDLE=0, CONNECTING=1, PLAYING=2, ERROR=3, STOPPED=4, PAUSED=5)
E = dict(OK=0, WIFI=1, CLOCK=2, BUSY=3, FAIL=4, EMPTY=5, PODBUSY=6)
MAXL = 301   # RD_MAX + 1 rows of each offset table

class RM(PCN.NM):
    """The card machine plus what the radio calls: the string functions, the process calls (fork, execl, kill, waitpid, setsid, dup2), the stock player and DAC calls."""
    def __init__(self):
        super().__init__()
        self.start_ret = 1          # mcl_tidalStartPlayer
        self._ps, self._hs, self._run = 1, 0, 0   # mclGetPlayStatus (1 stopped, 2 playing, 3 paused), mclGetHciplayerStatus, the running byte
        self.out_way = 0            # mclGetOutputWay
        self.ptype = 0              # mclGetPlayType (0 list, 1 folder; 2, 3, 0xf0, 0xf1 streams)
        self.proc = []              # ('start', url) and ('mclStop',) in order
        self.speeds = []            # mclSetPlaySpeed's arguments in order (not in proc or calls: they stay what the tests below compare)
        self.speed_seq = []         # ('speed', mode) and ('start',) in order for mclStartPlayer speed-sync checks
        self.wifi = 3
        self.wall = 1_800_000_000
        self.status = 1             # nothing plays
        self.present.add(CA)
        self.fs['/dev/null'] = b''
        self.dirs.update({'/mnt', '/mnt/mmc', RADIO_DIR, '/mnt/data', '/mnt/data/m1plus'})
        self.setword(G_OUT, 0); self.setword(DACOFF, 0); self.setword(G_VOL, 17); self.setword(SOCK, 7)

    # the stock flags live in demo's data: the engine reads the memory, the mocks of stock's calls write it
    ps = property(lambda self: self._ps, lambda self, v: setattr(self, '_ps', v))
    hs = property(lambda self: self._hs, lambda self, v: setattr(self, '_hs', v))
    run = property(lambda self: self.u.mem_read(RUNNING, 1)[0], lambda self, v: self.u.mem_write(RUNNING, bytes([v])))

    def _hook(self, u, address, size, _):
        name = self.handlers.get(address, '')
        a0, a1, a2, a3 = (u.reg_read(r) for r in (UC_MIPS_REG_A0, UC_MIPS_REG_A1, UC_MIPS_REG_A2, UC_MIPS_REG_A3))
        ret = None
        if name == 'strlen': ret = len(self.read_cstr(a0).encode('latin-1'))
        elif name == 'strstr':
            h, n = self.read_cstr(a0), self.read_cstr(a1); i = h.find(n); ret = a0 + i if i >= 0 else 0
        elif name == 'strchr':
            h = self.read_cstr(a0); i = h.find(chr(a1 & 0xff)) if a1 & 0xff else len(h); ret = a0 + i if i >= 0 else 0
        elif name == 'strrchr':
            h = self.read_cstr(a0); i = h.rfind(chr(a1 & 0xff)) if a1 & 0xff else len(h); ret = a0 + i if i >= 0 else 0
        elif name == 'strncasecmp':
            x, y = self.read_cstr(a0)[:a2].lower(), self.read_cstr(a1)[:a2].lower(); ret = (x > y) - (x < y)
        elif name == 'mcl_tidalStartPlayer':   # (stock: sends set-songurl, sets the running byte and the status to playing)
            url = self.read_cstr(a0); self.proc.append(('start', url)); self.calls.append(('mcl_tidalStartPlayer', url, self.word(RESUME)))
            ret = self.start_ret
            if ret == 1: self.run, self.ps = 1, 2
        elif name == 'mclStop':
            self.proc.append(('mclStop',)); self.calls.append(('mclStop',)); ret = 0xffffffff if not self.run else 0
            self.run, self.ps, self.hs = 0, 1, 0
        elif name == 'mclSetPlaySpeed': self.speeds.append(a0); self.speed_seq.append(('speed', a0)); ret = 1
        elif name == 'mclGetPlayStatus': ret = self.ps
        elif name == 'mclGetHciplayerStatus': ret = self.hs
        elif name == 'mclGetPlayType': ret = self.ptype
        elif name == 'stop_player': self.calls.append(('stop_player',)); ret = 0
        elif name == 'set_outputchannel': self.calls.append(('set_outputchannel', a0, a1, a2)); ret = 1
        elif name == 'mclSetPcmMode': self.calls.append(('mclSetPcmMode',)); ret = 1
        elif name == 'mclSetMute': self.calls.append(('mclSetMute', a0)); ret = 1
        elif name == 'set_devicevolume': self.calls.append(('set_devicevolume', a0)); ret = 1
        elif name == 'mclSetDacPwr': self.calls.append(('mclSetDacPwr', a0)); ret = 1
        elif name == 'mclGetOutputWay': ret = self.out_way
        elif name == 'access' and self.read_cstr(a0) in self.dirs: ret = 0
        elif name == 'access' and self.read_cstr(a0) in self.fs: ret = 0
        elif name == 'stock_start_player_trampoline': self.speed_seq.append(('start',)); ret = 1
        elif name == 'lvradio_open' or name == 'lvradio_open_at': ret = -1
        elif name == 'mclAutoChange': self.calls.append(('mclAutoChange',)); self.proc.append(('mclAutoChange',)); ret = 7
        elif name == 'stock_save_stop_trampoline': self.calls.append(('stock_save_stop',)); ret = 0
        elif name == 'stock_save_start_trampoline': self.calls.append(('stock_save_start', a0)); ret = 0
        elif name in ('mclSetPause', 'mclSetResume'):   # (stock: {mcl-pause} / {mcl-resume} to hciplayer, then the status 3 / 2)
            self.calls.append((name,)); self.proc.append((name,)); self.ps = 3 if name == 'mclSetPause' else 2; ret = 1
        elif name == 'open' and a1 & 0x100 and self.read_cstr(a0).startswith(RADIO_DIR + '/') and self.read_cstr(a0).rsplit('/', 1)[0] not in self.dirs:   # creating a file beneath a folder that is not there
            self.calls.append(('open', self.read_cstr(a0), a1)); ret = 0xffffffff
        elif name == 'mkdir' and self.read_cstr(a0).startswith(RADIO_DIR) and self.read_cstr(a0).rsplit('/', 1)[0] not in self.dirs:   # mkdir without its parent
            self.calls.append(('mkdir', self.read_cstr(a0))); ret = 0xffffffff
        elif name == 'fopen' and self.read_cstr(a0) == '/tmp/m1plus-icy':
            path, mode = '/tmp/m1plus-icy', self.read_cstr(a1); self.calls.append(('fopen', path, mode))
            if 'w' in mode:
                self.fs[path] = b''; ret = self.alloc(4); self.fp[ret] = [path, 0]
            elif path in self.fs:
                ret = self.alloc(4); self.fp[ret] = [path, 0]
            else:
                ret = 0
        elif name == 'fwrite' and a3 in self.fp and self.fp[a3][0] == '/tmp/m1plus-icy':
            path, pos = self.fp[a3]; data = bytearray(self.fs.get(path, b''))
            chunk = bytes(u.mem_read(a0, a1 * a2))
            data = data.ljust(pos, b'\0'); data[pos:pos + len(chunk)] = chunk
            self.fs[path] = bytes(data); self.fp[a3][1] = pos + len(chunk); ret = len(chunk) // a1 if a1 else 0
        elif name == 'fread' and a3 in self.fp and self.fp[a3][0] == '/tmp/m1plus-icy':
            path, pos = self.fp[a3]; data = self.fs.get(path, b'')
            chunk = data[pos:pos + a1 * a2]
            if chunk: u.mem_write(a0, chunk)
            self.fp[a3][1] = pos + len(chunk); ret = len(chunk) // a1 if a1 else 0
        elif name == 'fclose' and a0 in self.fp and self.fp[a0][0] == '/tmp/m1plus-icy':
            self.fp.pop(a0); ret = 0
        elif name == 'fopen' and 'w' in self.read_cstr(a1) and self.read_cstr(a0).startswith(RADIO_DIR):   # stdio write on the card dict (the logo's .tmp)
            path = self.read_cstr(a0); self.calls.append(('fopen', path, self.read_cstr(a1)))
            if ('fopen', path) in self.fail or path.rsplit('/', 1)[0] not in self.dirs: ret = 0
            else: self.fs[path] = b''; ret = self.alloc(4); self.fp[ret] = [path, 0]
        elif name == 'close' and a0 not in self.fds: self.calls.append(('close', a0)); ret = 0   # the child closes every descriptor from 3 up
        if ret is None: return super()._hook(u, address, size, _)
        u.reg_write(UC_MIPS_REG_V0, ret & 0xffffffff); u.reg_write(UC_MIPS_REG_PC, u.reg_read(UC_MIPS_REG_RA))

    # ---- helpers
    def put_text(self, path, text): self.put(path, text.encode('utf-8') if isinstance(text, str) else text)

    def buf(self, data):
        b = data if isinstance(data, bytes) else data.encode('utf-8')
        a = self.malloc(len(b) + 8); self.u.mem_write(a, b + b'\0' * 8); return a

    def tables(self, n=MAXL, three=True):
        return [self.malloc(4 * n) for _ in range(3 if three else 2)]

    def offs(self, base, n): return list(struct.unpack(f'<{n}I', bytes(self.u.mem_read(base, 4 * n))))

def stack(m, *words):
    """The stack arguments of the next call (o32: the fifth argument and on are at sp + 16)."""
    m.u.mem_write(STACK + 16, struct.pack(f'<{len(words)}I', *words))

def machine(cls=None):
    m = (cls or RM)()
    m.fs[AZRAIL_FILE] = b'1\n'   # Index Rail on: the countries' rail tests (the switch defaults on)
    for sym in ('stock_start_player_trampoline', 'stock_save_stop_trampoline', 'stock_save_start_trampoline'):
        m.handlers[PSYMS[sym]] = sym
    return m

def strings(m, buf, names, urls, infos=None, n=None):
    """[(name, url, info)] of the first n rows of the offset tables."""
    n = len(names) if n is None else n
    return [(m.read_cstr(buf + names[i]), m.read_cstr(buf + urls[i]), m.read_cstr(buf + infos[i]) if infos and infos[i] else '') for i in range(n)]

def playlist(m, text, max=MAXL):
    b = m.buf(text); nm, ur, inf = m.tables()
    n = m.call(PSYMS['rd_playlist'], a0=b, a1=nm, a2=ur, a3=inf, count=4000000)   # (max is the fifth argument: on the stack)
    return strings(m, b, m.offs(nm, n), m.offs(ur, n), m.offs(inf, n), n)

def parsers_tests(ctx):
    """1. The playlist, the CSVs, the escape, the ffmpeg lines, the caption."""
    expect = ctx.expect
    m = machine()
    stack(m, MAXL)   # rd_playlist's fifth argument, max, is on the stack
    got = playlist(m, '#EXTM3U\n#EXTINF:-1,Radio Paradise\nhttp://stream.radioparadise.com/mp3-128\n#EXTINF:-1,SomaFM Groove Salad\nhttp://ice1.somafm.com/groovesalad-128-mp3\n')
    expect(got == [('Radio Paradise', 'http://stream.radioparadise.com/mp3-128', ''), ('SomaFM Groove Salad', 'http://ice1.somafm.com/groovesalad-128-mp3', '')], f'an .m3u: #EXTINF names the next address ({got})')
    got = playlist(m, b'\xef\xbb\xbf' + '#EXTM3U\r\n#EXTINF:1,Name, with comma\r\n#RADIOBROWSERUUID:abc\r\nhttps://a.example/s\r\n\r\nhttp://nameless.example/x\r\n'.encode())   # real BOM bytes
    expect(got == [('Name, with comma', 'https://a.example/s', ''), ('http://nameless.example/x', 'http://nameless.example/x', '')],
           f'CRLF, a BOM, radio-browser\'s extra comment lines, a comma in the name, an address with no name is its own name ({got})')
    got = playlist(m, '[playlist]\nTitle2=Second\nFile1=http://one.example/a\nFile2=http://two.example/b\nTitle1=First\nNumberOfEntries=2\nVersion=2\n')
    expect(got == [('First', 'http://one.example/a', ''), ('Second', 'http://two.example/b', '')], f'a .pls: FileN= is the address, TitleN= names the FileN of the same N whatever their order ({got})')
    got = playlist(m, '#EXTM3U\n#M1+:Germany\tMP3\t128\n#EXTINF:-1,Station\nhttp://x.example/s\n#EXTINF:-1,Next\nhttp://y.example/s\nnot a station\nftp.example/none\n')
    expect(got == [('Station', 'http://x.example/s', 'Germany\tMP3\t128'), ('Next', 'http://y.example/s', '')], f'#M1+: is the next station\'s info, a line without :// is no station ({got})')
    big = '#EXTM3U\n' + ''.join(f'#EXTINF:-1,S{i}\nhttp://h.example/{i}\n' for i in range(300))
    stack(m, 5)
    got = playlist(m, big)
    expect(len(got) == 5 and got[4][0] == 'S4', 'at most max stations are taken')
    stack(m, MAXL)
    expect(playlist(m, '') == [] and playlist(m, '\n\n#EXTM3U\n') == [], 'empty text, a header only: no station')
    # ---- the CSV of stations
    header = 'changeuuid,stationuuid,serveruuid,name,url,url_resolved,homepage,favicon,tags,country,countrycode,iso_3166_2,state,language,languagecodes,votes,lastchangetime,lastchangetime_iso8601,codec,bitrate,hls'
    def row(name, url, res, country, codec, rate, tags='"a,b"', fav='http://fav'):
        q = lambda s: '"' + s.replace('"', '""') + '"' if any(c in s for c in ',"\n') else s
        return f'u1,u2,,{q(name)},{url},{res},http://home,{fav},{tags},{q(country)},DE,DE-RP,,english,,5,2026,2026,{codec},{rate},0'
    csv = '\n'.join([header, row('MANGORADIO', 'http://a.example/x.m3u', 'https://a.example/stream', 'Germany', 'MP3', '128'),
                     row('Quoted, "Name"', 'http://b.example/s', '', 'The United States Of America', 'AAC+', '64'),
                     row('', 'http://c.example/s', '', 'X', 'MP3', '1'),
                     row('No address', '', '', 'Y', 'MP3', '1'),
                     row('Line\nbreak', 'ftp://d.example', '', 'Z', 'MP3', '1'),
                     'short,row', row('Last', 'http://e.example/s', 'http://e.example/r', '', '', '0')]) + '\n'
    src = m.buf(csv); pool_size = len(csv) + 600; pool = m.malloc(pool_size); nm, ur, inf = m.tables()
    stack(m, nm, ur, inf, MAXL)   # o32: a0 src, a1 len, a2 pool, a3 size; the tables and max follow on the stack
    n = m.call(PSYMS['rd_stations'], a0=src, a1=len(csv), a2=pool, a3=pool_size, count=40000000)
    got = strings(m, pool, m.offs(nm, n), m.offs(ur, n), m.offs(inf, n), n)
    expect([g[0] for g in got] == ['MANGORADIO', 'Quoted, "Name"', 'Line break', 'Last'] and got[0][1] == 'https://a.example/stream' and got[1][1] == 'http://b.example/s' and got[3][1] == 'http://e.example/r'
           and got[1][2] == 'The United States Of America\tAAC+\t64\thttp://fav' and got[3][2] == '\t\t0\thttp://fav' and got[0][2] == 'Germany\tMP3\t128\thttp://fav', f'the four stations kept, in order, a line feed inside a quoted name read as it is ({got})')
    # ---- countries and genres
    ccsv = 'name,iso_3166_1,stationcount\nThe United States Of America,US,7804\n"Korea, Republic Of",KR,100\n,XX,5\nGermany,DE,6329\n'
    b = m.buf(ccsv); nm, ky, ct = m.tables()
    stack(m, MAXL, 1)
    n = m.call(PSYMS['rd_choices'], a0=b, a1=nm, a2=ky, a3=ct, count=4000000)
    got = [(m.read_cstr(b + o), m.read_cstr(b + k), m.read_cstr(b + c)) for o, k, c in zip(m.offs(nm, n), m.offs(ky, n), m.offs(ct, n))]
    expect(got == [('The United States Of America', 'US', '7804'), ('Korea, Republic Of', 'KR', '100'), ('Germany', 'DE', '6329')], f'countries: name, code, count; a quoted name keeps its comma, a nameless row is skipped ({got})')
    tcsv = 'name,stationcount\npop,6202\n"drum, bass",12\nrock,3158\n'
    b = m.buf(tcsv); nm, ky, ct = m.tables()
    stack(m, MAXL, 0)
    n = m.call(PSYMS['rd_choices'], a0=b, a1=nm, a2=ky, a3=ct, count=4000000)
    got = [(m.read_cstr(b + o), m.read_cstr(b + k), m.read_cstr(b + c)) for o, k, c in zip(m.offs(nm, n), m.offs(ky, n), m.offs(ct, n))]
    expect(got == [('pop', 'pop', '6202'), ('drum, bass', 'drum, bass', '12'), ('rock', 'rock', '3158')], f'genres: the name is the key ({got})')
    # ---- the escape, the caption
    out = m.malloc(64)
    for text, want in (('abc-_.~XYZ019', 'abc-_.~XYZ019'), ('a b/c', 'a%20b%2Fc'), ('Café', 'Caf%C3%A9'), ('r&b?x=1', 'r%26b%3Fx%3D1'), ('', '')):
        m.call(PSYMS['rd_url_escape'], a0=m.buf(text), a1=out, a2=64, count=100000)
        expect(m.read_cstr(out) == want, f'the escape of {text!r}: {want}')
    m.call(PSYMS['rd_url_escape'], a0=m.buf('é' * 40), a1=out, a2=16, count=100000)
    expect(len(m.read_cstr(out)) <= 15 and len(m.read_cstr(out)) % 3 == 0, 'a long text is cut at a whole escape inside the buffer')
    cap = m.malloc(128)
    for info, want in (('Germany\tMP3\t128', 'Germany · MP3 128k'), ('\tMP3\t0', 'MP3'), ('Germany\t\t', 'Germany'), ('', ''), ('\t\t0', ''), ('France\tAAC+\t64', 'France · AAC+ 64k')):
        m.call(PSYMS['rd_caption'], a0=m.buf(info), a1=cap, a2=128, count=100000)
        expect(m.read_cstr(cap).encode('latin-1').decode('utf-8') == want, f'the caption of {info!r}: {want!r} (got {m.read_cstr(cap)!r})')

LIST_SIZE = 16 + 3 * MAXL * 4

def new_list(m, text=None, kind=0):
    l = m.malloc(LIST_SIZE); m.u.mem_write(l, bytes(LIST_SIZE))
    if text is not None:
        b = m.buf(text); m.call(PSYMS['rd_list_set'], a0=l, a1=b, a2=len(text.encode('utf-8')), a3=kind, count=40000000)
    return l

STATIONS = '#EXTM3U\n#M1+:Germany\tMP3\t128\n#EXTINF:-1,One\nhttp://one.example/a\n#EXTINF:-1,Two\nhttps://two.example/b\n#EXTINF:-1,Three\nhttp://three.example/c\n'

def play(m, text=STATIONS, i=0):
    l = new_list(m, text)
    m.calls = []; m.proc = []
    r = m.call(PSYMS['rd_play'], a0=l, a1=i, count=40000000)
    m.after = list(m.calls)   # (every m.call clears m.calls)
    return l, r

def state(m): return m.call(PSYMS['rd_state'], count=2000000)
def poll(m):
    """One rd_poll; the calls it made (m.call clears m.calls, so a later m.call would lose them)."""
    m.call(PSYMS['rd_poll'], count=40000000)
    return list(m.calls)
def cstr_of(m, name): return m.read_cstr(m.call(PSYMS[name], count=100000))

def step(m, state, ev, tries=0, wifi=1):
    """rd_step: (next state, actions, why)."""
    r = m.call(PSYMS['rd_step'], a0=state, a1=ev, a2=tries, a3=wifi, count=200000)
    return r & 255, r >> 8 & 255, r >> 16

# the actions
STOP, START, RETRY, PAUSE = 1, 2, 4, 8
# the state table of docs/modules/radio.md, written out: event -> one (next, actions, why) per state IDLE CONNECTING PLAYING ERROR STOPPED PAUSED (None = no change, no action)
sI, sC, sP, sE, sS, sA = ST['IDLE'], ST['CONNECTING'], ST['PLAYING'], ST['ERROR'], ST['STOPPED'], ST['PAUSED']
TABLE = {
    'PLAY':      [(sC, START, 0), (sC, STOP | START, 0), (sC, STOP | START, 0), (sC, START, 0), (sC, START, 0), (sC, STOP | START, 0)],
    'BAD':       [(sE, 0, 1), (sE, STOP, 1), (sE, STOP, 1), (sE, 0, 1), (sE, 0, 1), (sE, STOP, 1)],
    'FAILSTART': [(sE, STOP, 2)] * 6,
    'STOP':      [None, (sS, STOP, 0), (sS, STOP, 0), (sS, 0, 0), None, (sS, STOP, 0)],
    'LOCAL':     [None, (sS, STOP, 0), (sS, STOP, 0), None, None, (sS, STOP, 0)],
    'REROUTE':   [None, (sC, STOP | START, 0), (sC, STOP | START, 0), None, None, (sA, STOP | START | PAUSE, 0)],
    'REROUTE_PAUSED': [None, (sA, STOP | START | PAUSE, 0), (sA, STOP | START | PAUSE, 0), None, None, (sA, STOP | START | PAUSE, 0)],
    'HEAR':      [None, (sP, 0, 0), None, None, None, (sP, 0, 0)],
    'PAUSE':     [None, (sA, 0, 0), (sA, 0, 0), None, None, None],
    'RESUME':    [None, None, None, None, None, (sP, 0, 0)],
    'ENDED':     [None, (sC, RETRY, 4), (sE, STOP, 3), None, None, (sE, STOP, 3)],
    'STALL':     [None, None, (sC, STOP | START, 5), None, None, None],
    'TIMEOUT':   [None, (sE, STOP, 6), None, None, None, None],
    'NOWIFI':    [(sE, 0, 7), (sE, STOP, 7), (sE, STOP, 7), (sE, 0, 7), (sE, 0, 7), (sE, STOP, 7)],
}
EV = {name: k for k, name in enumerate(TABLE)}   # (the order of the enum in radio.h)

def table_tests(ctx):
    """2. The pure step: every cell of the state table, the single restart and the Wi-Fi rule."""
    expect = ctx.expect
    m = machine()
    bad = []
    for name, row in TABLE.items():
        for st, cell in enumerate(row):
            want = cell or (st, 0, 0)
            got = step(m, st, EV[name])
            if got != want: bad.append((name, st, got, want))
    expect(not bad, f'all 84 + 6 cells of the state table ({bad[:3]})')
    expect(step(m, sC, EV['ENDED'], tries=1) == (sE, STOP, 4) and step(m, sP, EV['STALL'], tries=1) == (sE, STOP, 5),
           'a second early end or stall is the error state (one restart per play), with a stop')
    expect(step(m, sC, EV['ENDED'], wifi=0) == (sE, STOP, 7) and step(m, sP, EV['STALL'], wifi=0) == (sE, STOP, 7) and step(m, sC, EV['TIMEOUT'], wifi=0) == (sE, STOP, 7)
           and step(m, sP, EV['ENDED'], wifi=0) == (sE, STOP, 7), 'with Wi-Fi gone an end, a stall or a time-out says "No Wi-Fi" and restarts nothing')
    expect(step(m, sC, EV['BAD'], wifi=0) == (sE, STOP, 1), 'a refused address keeps its own words whatever the Wi-Fi does')
    expect(step(m, 9, 0) == (9, 0, 0) and step(m, sI, 99) == (sI, 0, 0), 'an unknown state or event changes nothing')
    for st in (sI, sC, sP, sE, sS, sA):
        expect(step(m, st, EV['STOP'])[0] == (sI if st == sI else sS) and step(m, step(m, st, EV['STOP'])[0], EV['STOP'])[0] in (sS, sI), f'Stop from state {st} reaches Stopped (idle stays idle), twice is the same')
        expect(step(m, st, EV['PLAY'])[0] == sC and step(m, st, EV['PLAY'])[1] & START, f'a play tap in state {st} starts a connection')
    # no state is a dead end: from every state there is a Play and a Stop
    expect(all(TABLE['PLAY'][st][0] == sC for st in range(6)), 'every state can start a station')

def up(m, text=STATIONS, i=0):
    """A station started and heard: PLAYING."""
    l, r = play(m, text, i)
    m.clock += 2000; m.hs = 1
    poll(m)
    return l, r

def starts(m): return [c[1] for c in m.proc if c[0] == 'start']
def stops(m): return sum(c[0] == 'mclStop' for c in m.proc)
def error(m): return cstr_of(m, 'rd_error')

def play_tests(ctx):
    """3. Starting: the recipe's order, the refusals, a station switch."""
    expect = ctx.expect
    m = machine()
    l, r = play(m)
    expect(r == 1 and state(m) == ST['CONNECTING'], f'a station starts: connecting ({r}, {state(m)})')
    order = [c[:2] if c[0] != 'mcl_tidalStartPlayer' else c for c in m.after if c[0] in ('stop_player', 'set_outputchannel', 'mclSetPcmMode', 'mclSetMute', 'set_devicevolume', 'mcl_tidalStartPlayer', 'timer_add', 'mclStop')]
    expect(order == [('stop_player',), ('set_outputchannel', 0), ('mclSetPcmMode',), ('mclSetMute', 0), ('set_devicevolume', 17), ('mcl_tidalStartPlayer', 'http://one.example/a', 0), ('mclSetMute', 0), ('timer_add', PSYMS['rd_tick'])],
           f"stock's stop_player, the DAC readied (output, PCM mode, unmute, volume), the resume position 0 at the call, the URL, then unmuted again, then the one timer ({order})")
    expect(m.fs.get(RECENT, b'').startswith(b'#EXTM3U\n#EXTINF:-1,One\n') and b'#M1+:Germany\tMP3\t128\n' in m.fs[RECENT] and m.fs[RECENT].count(b'EXTINF') == 1,
           'the recent file has the station first (with its info)')
    expect(m.call(PSYMS['rd_at']) == 0 and m.call(PSYMS['rd_running']) == 1, 'running, on the first station')
    # ---- refusals
    m = machine()
    for url in ('file:///etc/passwd', 'ftp://x.example/s', 'rtsp://x.example/s', 'concat:a|b://x', 'http://x.example/a|b', 'http://x.example/a}b'):
        l, r = play(m, f'#EXTINF:-1,Bad\n{url}\n')
        expect(r == 0 and state(m) == ST['ERROR'] and error(m) == 'Unsupported address' and not m.proc and 'stop_player' not in [c[0] for c in m.after], f'{url}: only plain http(s) addresses without "|" or "}}" play, nothing is started')
    m = machine(); m.out_way = 1; m.setword(G_OUT, 2)
    l, r = play(m)
    names = [c[0] for c in m.after]
    expect(r == 1 and starts(m) == ['http://one.example/a'] and ('set_outputchannel', 2, 2, 0) in m.after and 'stop_player' in names
           and not [n for n in names if n in ('mclSetPcmMode', 'mclSetDacPwr', 'set_devicevolume')],
           "Bluetooth output: it starts after set_outputchannel(2, 2, 0) (the way 1 for hciplayer), the built-in DAC's readying is skipped")
    m = machine(); m.out_way = 2; m.setword(G_OUT, 3)
    l, r = play(m)
    names = [c[0] for c in m.after]
    expect(r == 1 and starts(m) == ['http://one.example/a'] and 'set_outputchannel' in names
           and not [n for n in names if n in ('mclSetPcmMode', 'mclSetDacPwr', 'set_devicevolume')],
           "a USB DAC: it starts after set_outputchannel (as stock's start_player), the built-in DAC's readying is skipped")
    m = machine()
    l, r = play(m, '')
    expect(r == 0 and not m.proc, 'an empty list plays nothing')
    m = machine()
    l, r = play(m, STATIONS, 7)
    expect(r == 0 and not m.proc, 'a station out of range plays nothing')
    # ---- the start fails
    m = machine(); m.setword(SOCK, 0xffffffff)
    l, r = play(m)
    expect(r == 0 and state(m) == ST['ERROR'] and error(m) == 'Player not ready' and not starts(m) and not [c for c in m.after if c[0] == 'timer_add'], 'hciplayer has no socket: nothing is sent, "Player not ready", no timer')
    m = machine(); m.start_ret = 0xffffffff
    l, r = play(m)
    expect(r == 0 and state(m) == ST['ERROR'] and error(m) == 'Could not start' and stops(m) == 1 and not [c for c in m.after if c[0] == 'timer_add'], 'mcl_tidalStartPlayer refuses: "Could not start", stopped, no timer')
    expect(b'One' not in m.fs.get(RECENT, b''), 'a start that failed is not put in the recent stations')
    # ---- a station while one plays: stopped first, started once, one timer
    m = machine()
    up(m)
    l2, r = play(m, STATIONS, 1)
    adds = [c for c in m.after if c[0] == 'timer_add']
    expect(m.proc == [('mclStop',), ('start', 'https://two.example/b')] and 'stop_player' not in [c[0] for c in m.after] and m.call(PSYMS['rd_at']) == 1 and len(adds) == 1 and state(m) == ST['CONNECTING'],
           f'the next station: mclStop, then the new URL, one timer ({m.proc})')
    l3, r = play(m, STATIONS, 2)
    expect(m.proc == [('mclStop',), ('start', 'http://three.example/c')] and state(m) == ST['CONNECTING'], 'a switch while still connecting stops and starts again')
    l4, r = play(m, STATIONS, 2)
    expect(m.proc == [('mclStop',), ('start', 'http://three.example/c')] and state(m) == ST['CONNECTING'], 'a double tap on the same station is a clean restart')
    l5, r = play(m, '#EXTINF:-1,Bad\nhttp://x.example/a|b\n')
    expect(r == 0 and m.proc == [('mclStop',)] and state(m) == ST['ERROR'], 'a refused station while one plays stops it and shows the error (no half-started stream)')
    l6, r = play(m, STATIONS, 0)
    expect(r == 1 and state(m) == ST['CONNECTING'] and starts(m) == ['http://one.example/a'], 'and the error state starts the next one')

def poll_tests(ctx):
    """4. The tick: stock's status decides, every state has an exit."""
    expect = ctx.expect
    m = machine()
    l, r = play(m)
    m.hs = 1; m.clock += 1000
    poll(m)
    expect(state(m) == ST['CONNECTING'], "stock's flags are not read in the first 1.5 s")
    m.run = 0; m.ps = 1; m.hs = 0
    poll(m)
    expect(state(m) == ST['CONNECTING'] and not stops(m), 'and an end inside the grace is not read either')
    m = machine()
    l, r = play(m)
    m.setword(DACOFF, 12); m.clock += 2000; m.hs = 1
    calls = poll(m)
    expect(state(m) == ST['PLAYING'], 'hciplayer says playing: Playing')
    expect(('reset_poweroptions_timer', 1, 1, 0) in calls and m.word(DACOFF) == 0, "every poll holds standby and auto power-off (not the screen) and zeroes the DAC's idle counter")
    m.setword(DACOFF, 0xffffffff); m.clock += 500
    poll(m)
    expect(m.s32(DACOFF) == -1, 'a DAC stock powered off (-1) is left for the next start to power on')
    expect(m.call(PSYMS['rd_tick'], a0=0, count=40000000) == 8, 'the timer repeats while a station plays')
    expect(not any(c[0] == 'timer_modify' for c in m.calls), 'the screen lit: the timer keeps the poll\'s pace')
    m.screen(0)
    paces = []
    for _ in range(3):
        m.clock += 2000
        expect(m.call(PSYMS['rd_tick'], a0=0, count=40000000) == 8, 'dark: the timer repeats')
        paces += [c[2] for c in m.calls if c[0] == 'timer_modify']
    m.screen(1); m.clock += 2000
    m.call(PSYMS['rd_tick'], a0=0, count=40000000)
    paces += [c[2] for c in m.calls if c[0] == 'timer_modify']
    expect(paces == [2000, 500] and state(m) == ST['PLAYING'], f'the screen off: one change to 2 s, on again: back to 500 ms ({paces})')
    for k in range(40):   # a long healthy stream
        m.clock += 500; poll(m)
    expect(state(m) == ST['PLAYING'] and not stops(m), 'a stream that keeps playing stays playing')
    # ---- connecting: 20 s bound
    m = machine()
    l, r = play(m)
    m.clock += 19999; poll(m)
    expect(state(m) == ST['CONNECTING'], '19.999 s without a "playing": still connecting')
    m.clock += 1; poll(m)
    expect(state(m) == ST['ERROR'] and error(m) == 'No response' and stops(m) == 1 and m.call(PSYMS['rd_tick'], a0=0, count=40000000) == 0, '20 s: "No response", hciplayer stopped, the timer ends')
    m.clock += 1000000; calls = poll(m)
    expect(('reset_poweroptions_timer', 1, 1, 0) not in calls and stops(m) == 1, 'an error state touches nothing')
    # ---- connecting: stock reports an error (no dns resolver): one restart after 1 s, then the error
    m = machine()
    l, r = play(m)
    m.clock += 2000; m.run = 0; m.ps = 1
    poll(m)
    expect(state(m) == ST['CONNECTING'] and starts(m) == ['http://one.example/a'] and not stops(m), 'an early end: still connecting, nothing restarted yet')
    m.clock += 999; poll(m)
    expect(len(starts(m)) == 1, '999 ms later: still waiting')
    m.clock += 1; poll(m)
    expect(starts(m) == ['http://one.example/a'] * 2 and state(m) == ST['CONNECTING'], 'after 1 s the same station is started again, once')
    m.clock += 2000; m.run = 0; m.ps = 1
    poll(m)
    expect(state(m) == ST['ERROR'] and error(m) == 'Could not connect' and m.call(PSYMS['rd_tick'], a0=0, count=40000000) == 0, 'a second early end: "Could not connect"')
    m = machine()
    l, r = play(m)
    m.wifi = -1   # (the connection is lost after the start: Wi-Fi down at the start itself is the Nowifi event, no attempt)
    m.clock += 2000; m.run = 0; m.ps = 1
    poll(m)
    expect(state(m) == ST['ERROR'] and error(m) == 'No Wi-Fi' and len(starts(m)) == 1, 'an early end with Wi-Fi off: "No Wi-Fi", no restart')
    # the play button of the error retries
    m.wifi = 3
    l, r = play(m)
    expect(r == 1 and state(m) == ST['CONNECTING'] and len(starts(m)) == 1, 'and Play from the error state starts again')
    # ---- playing: a stall restarts once
    m = machine()
    up(m)
    m.hs = 0; m.clock += 9999; poll(m)
    expect(state(m) == ST['PLAYING'], '9.999 s without "playing": still playing')
    m.clock += 1; poll(m)
    expect(state(m) == ST['CONNECTING'] and m.proc[-2:] == [('mclStop',), ('start', 'http://one.example/a')], f'10 s: stopped and started once more ({m.proc})')
    m.clock += 2000; m.hs = 1; poll(m)
    expect(state(m) == ST['PLAYING'], 'and playing again')
    m.hs = 0; m.clock += 10000; poll(m)
    expect(state(m) == ST['ERROR'] and error(m) == 'Stream stalled' and stops(m) == 2, 'a second stall inside the minute: "Stream stalled", stopped')
    m = machine()
    up(m)
    m.hs = 0; m.clock += 10000; poll(m)
    m.clock += 2000; m.hs = 1; poll(m)
    for k in range(125): m.clock += 500; poll(m)
    m.hs = 0; m.clock += 10000; poll(m)
    expect(state(m) == ST['CONNECTING'] and len(starts(m)) == 3, 'a stream that held for a minute earns another restart')
    m = machine(); up(m)
    m.wifi = -1; m.hs = 0; m.clock += 10000; poll(m)
    expect(state(m) == ST['ERROR'] and error(m) == 'No Wi-Fi' and len(starts(m)) == 1, 'a stall with Wi-Fi off: "No Wi-Fi", no restart')
    # ---- playing: stock stopped it, hciplayer ended or was restarted
    m = machine(); up(m)
    m.run = 0; m.ps = 1; m.hs = 0; m.clock += 500; poll(m)
    expect(state(m) == ST['ERROR'] and error(m) == 'Playback ended' and m.call(PSYMS['rd_running']) == 0, 'the running byte gone (hciplayer exited, or stock stopped it): "Playback ended", not "Playing"')
    m = machine(); up(m)
    m.setword(SOCK, 9); m.clock += 500; poll(m)
    expect(state(m) == ST['ERROR'] and error(m) == 'Playback ended', "demo's socket to hciplayer changed (hciplayer restarted): the stream is gone")
    m = machine(); up(m)
    m.setword(SOCK, 0xffffffff); m.clock += 500; poll(m)
    expect(state(m) == ST['ERROR'], 'no socket: ended')
    m = machine(); up(m)
    m.ps = 1; m.clock += 500; poll(m)
    expect(state(m) == ST['PLAYING'], "stock's status says stopped but hciplayer still plays: the audio wins, nothing is stopped")
    m.hs = 0; m.clock += 500; poll(m)
    expect(state(m) == ST['ERROR'], 'stopped and not playing: ended')
    # ---- pause (stock's key sets the status to 3): no stall, no time-out, resume
    m = machine(); up(m)
    m.ps = 3; m.hs = 0; m.clock += 500; poll(m)
    expect(state(m) == ST['PAUSED'] and m.call(PSYMS['rd_running']) == 1, 'stock paused: Paused, still the radio')
    m.clock += 600000; poll(m)
    expect(state(m) == ST['PAUSED'] and not stops(m), 'a pause has no time limit')
    m.ps = 2; m.hs = 1; m.clock += 500; poll(m)
    expect(state(m) == ST['PLAYING'], 'resumed: Playing')
    m.ps = 3; m.hs = 0; m.clock += 500; poll(m)
    m.run = 0; m.ps = 1; m.clock += 500; poll(m)
    expect(state(m) == ST['ERROR'], 'paused, then stock stopped: not stuck on Paused')
    # ---- the way changing alone (the pair has not run) is not read by the tick
    m = machine(); up(m)
    m.out_way = 1; m.clock += 500; m.hs = 1; poll(m)
    expect(state(m) == ST['PLAYING'] and not stops(m), 'the output way is not read by the tick: only the pair of hooks reroutes')

def stop_tests(ctx):
    """5. Stop from every state, the hand-over hook, the timer."""
    expect = ctx.expect
    for label, setup in (('connecting', lambda m: play(m)), ('playing', lambda m: up(m)),
                         ('paused', lambda m: (up(m), setattr(m, 'ps', 3), setattr(m, 'clock', m.clock + 500), poll(m)))):
        m = machine(); setup(m)
        m.proc = []; m.calls = []
        m.call(PSYMS['rd_stop'], count=4000000)
        calls = list(m.calls)
        expect(m.proc == [('mclStop',)] and state(m) == ST['STOPPED'] and ('timer_remove', 0x777) in calls and m.call(PSYMS['rd_running']) == 0, f'stop while {label}: mclStop, Stopped, the timer removed ({m.proc})')
        m.proc = []; m.call(PSYMS['rd_stop'], count=4000000)
        expect(not m.proc and state(m) == ST['STOPPED'], 'a second stop does nothing')
    m = machine(); up(m)
    m.run = 0; m.ps = 1; m.proc = []                      # stock stopped it already
    m.call(PSYMS['rd_stop'], count=4000000)
    expect(m.proc == [('mclStop',)] and state(m) == ST['STOPPED'], 'stop after stock stopped it: mclStop anyway (returns at once), Stopped')
    m = machine()
    m.call(PSYMS['rd_stop'], count=4000000)
    expect(state(m) == ST['IDLE'] and not m.proc, 'stop with nothing started touches nothing')
    m = machine(); play(m, '#EXTINF:-1,Bad\nftp://x/a\n')
    m.proc = []; m.call(PSYMS['rd_stop'], count=4000000)
    expect(state(m) == ST['STOPPED'] and not m.proc, 'stop in the error state clears it, stock untouched')
    # ---- the hand-over hook
    m = machine(); up(m)
    m.proc = []
    rv = m.call(PSYMS['rd_start_player'], count=40000000)
    expect(rv == 1 and m.proc == [('mclStop',)] and state(m) == ST['STOPPED'], f"mclStartPlayer's hook: a playing radio is stopped (mclStop, so stock's next call is set-songurl, not set-nexturl), then stock runs ({m.proc}, result {rv})")
    expect(m.call(PSYMS['rd_tick'], a0=0, count=40000000) == 0, "the engine's timer sees the stop and ends itself (the hook may run off the UI thread: no timer call there)")
    for label, setup in (('connecting', lambda m: play(m)), ('paused', lambda m: (up(m), setattr(m, 'ps', 3), setattr(m, 'clock', m.clock + 500), poll(m)))):
        m = machine(); setup(m); m.proc = []
        m.call(PSYMS['rd_start_player'], count=40000000)
        expect(m.proc == [('mclStop',)] and state(m) == ST['STOPPED'], f'a local track chosen while {label} wins')
    m = machine(); m.proc = []; m.calls = []
    rv = m.call(PSYMS['rd_start_player'], count=4000000)
    expect(rv == 1 and not m.proc and not [c for c in m.calls if not c[0].startswith(('access', 'fopen', 'open', 'write', 'fsync', 'close', 'rename', 'mkdir', 'unlink'))], "with no radio (every boot, Memory Playback included) the hook is one comparison and stock's function")
    m = machine(); play(m); m.call(PSYMS['rd_stop'], count=40000000); m.proc = []
    m.call(PSYMS['rd_start_player'], count=4000000)
    expect(not m.proc, 'after a stop the hook does nothing')
    m = machine(); play(m); m.clock += 20000; poll(m); m.proc = []
    m.call(PSYMS['rd_start_player'], count=4000000)
    expect(not m.proc and state(m) == ST['ERROR'], 'in the error state the hook does nothing either')
    # ---- who owns the Home mini bar (rd_owns_bar): a started station, until a local track starts
    m = machine()
    expect(m.call(PSYMS['rd_owns_bar']) == 0, 'at boot (nothing played) the radio does not own the bar')
    play(m, '#EXTINF:-1,Bad\nftp://x/a\n')
    expect(m.call(PSYMS['rd_owns_bar']) == 0, 'a refused address does not take the bar')
    m = machine(); play(m)
    expect(m.call(PSYMS['rd_owns_bar']) == 1, 'a started station owns the bar')
    m.call(PSYMS['rd_stop'], count=40000000)
    expect(state(m) == ST['STOPPED'] and m.call(PSYMS['rd_owns_bar']) == 1, 'Stop keeps it (the bar shows the stopped station)')
    m.call(PSYMS['rd_start_player'], count=4000000)
    expect(m.call(PSYMS['rd_owns_bar']) == 0, 'a local track starting hands it back, also after a Stop')
    l, r = play(m)
    expect(m.call(PSYMS['rd_owns_bar']) == 1, 'a new station takes it again')
    m.call(PSYMS['rd_start_player'], count=40000000)
    expect(m.call(PSYMS['rd_owns_bar']) == 0, 'a local track over a running station hands it back')
    # ---- hook 36, on_wm_idle_status's mclAutoChange: a station's end is not the local track's end (no mclNextSong into the old queue)
    def auto(m): m.proc = []; return m.call(PSYMS['rd_auto_change'], count=4000000)
    m = machine()
    expect(auto(m) == 7 and m.proc == [('mclAutoChange',)], 'at boot (nothing played) the idle pass runs stock')
    for label, setup in (('connecting', lambda m: play(m)), ('playing', lambda m: up(m)),
                         ('in error', lambda m: (play(m), setattr(m, 'clock', m.clock + 20000), poll(m))),
                         ('stopped', lambda m: (up(m), m.call(PSYMS['rd_stop'], count=4000000)))):
        m = machine(); setup(m); m.run = 0
        expect(auto(m) == 0 and not m.proc, f'a station {label}, hciplayer gone: the idle pass does not advance the local queue ({m.proc})')
    m = machine(); up(m); m.call(PSYMS['rd_start_player'], count=40000000)
    expect(auto(m) == 7 and m.proc == [('mclAutoChange',)], 'after a local track took over, stock again')
    m = machine(); play(m, '#EXTINF:-1,Bad\nftp://x/a\n')
    expect(auto(m) == 7, 'a refused address never took the player: local music keeps its auto change')
    for k in (KILL, KILL_DATA):
        m = machine(); play(m); m.run = 0; m.fs[k] = b''
        expect(auto(m) == 7 and m.proc == [('mclAutoChange',)], f'the kill switch {k}: stock even while a station owns the player')
    # ---- hook 37, the home timer's access() of hciplayer's /tmp/notfile and /tmp/notsupport: a dead station's marker never opens stock's modal "File Not Found"
    def notice(m, path): return m.call(PSYMS['rd_notice'], m.buf(path), 4, count=4000000)
    for path in ('/tmp/notfile', '/tmp/notsupport'):
        m = machine(); m.fs[path] = b''
        expect(notice(m, path) == 0 and path in m.fs, f'{path} with no radio: access() as stock (the dialog opens)')
        m = machine(); expect(notice(m, path) == 0xffffffff, f'{path} absent: absent')
        for label, setup in (('connecting', lambda m: play(m)), ('in error', lambda m: (play(m), setattr(m, 'clock', m.clock + 20000), poll(m))),
                             ('stopped', lambda m: (up(m), m.call(PSYMS['rd_stop'], count=4000000)))):
            m = machine(); setup(m); m.fs[path] = b''
            expect(notice(m, path) == 0xffffffff and path not in m.fs, f'{path} while a station is {label}: removed, read as absent (no stock dialog)')
        m = machine(); play(m); m.fs[path] = b''; m.fail.add(('unlink', path))
        expect(notice(m, path) == 0 and path in m.fs, f'{path} that cannot be removed: reported present (stock\'s dialog, never a marker left for a later local track)')
        m = machine(); up(m); m.call(PSYMS['rd_start_player'], count=40000000); m.fs[path] = b''
        expect(notice(m, path) == 0 and path in m.fs, f'{path} after a local track took over: stock')
        for k in (KILL, KILL_DATA):
            m = machine(); play(m); m.fs[path] = b''; m.fs[k] = b''
            expect(notice(m, path) == 0 and path in m.fs, f'{path} with the kill switch {k}: stock')
    # a station failed while stock's timer skipped the markers (no valid play position): a local track's start removes them, so they never read as its error
    for label, setup in (('in error', lambda m: (play(m), setattr(m, 'clock', m.clock + 20000), poll(m))), ('connecting', lambda m: play(m))):
        m = machine(); setup(m); m.fs['/tmp/notfile'] = b''; m.fs['/tmp/notsupport'] = b''
        m.call(PSYMS['rd_start_player'], count=40000000)
        expect('/tmp/notfile' not in m.fs and '/tmp/notsupport' not in m.fs and notice(m, '/tmp/notfile') == 0xffffffff, f'a station {label}, then a local track: the markers are gone')
    for k in (KILL, KILL_DATA):
        m = machine(); play(m); m.fs['/tmp/notfile'] = b''; m.fs['/tmp/notsupport'] = b''; m.fs[k] = b''
        m.call(PSYMS['rd_start_player'], count=40000000)
        expect('/tmp/notfile' in m.fs and '/tmp/notsupport' in m.fs, f'the kill switch {k}: a local track over a station leaves the markers to stock')
    m = machine(); m.fs['/tmp/notfile'] = b''
    m.call(PSYMS['rd_start_player'], count=4000000)
    expect('/tmp/notfile' in m.fs, 'no station played: a local start leaves a marker alone (it is the local track\'s own)')
    # ---- hook 37's local half (patch/songops.c so_notfile): a queue song whose file is gone is taken off stock's dialog and stop; stock's idle pass plays the next one
    def queue(n=3, pos=0, ptype=0):
        m = machine(); m.fs['/tmp/mmc_add'] = b''; m.ps, m.ptype = 2, ptype
        m.play([m.record(path=f'/mnt/mmc/gone/{i}.flac') for i in range(n)], pos); return m
    def fail(m, pos=None, path='/tmp/notfile'):
        if pos is not None: m.play_pos = pos
        m.fs[path] = b''; return notice(m, path)
    m = queue()
    expect(fail(m) == 0xffffffff and '/tmp/notfile' not in m.fs and toasts(m) == ['File not found'], 'a queue song not found: the marker is taken and toasted (no dialog, no stop)')
    expect(fail(m, 1) == 0xffffffff and '/tmp/notfile' not in m.fs, 'the next song not found too: taken again')
    expect(fail(m, 1) == 0 and '/tmp/notfile' in m.fs, 'the same position failing twice in a row (Repeat One): stock\'s dialog and stop')
    m = queue(n=1)
    expect(fail(m) == 0xffffffff and fail(m) == 0, 'a one-song queue: one failure taken (the idle pass ends the queue), the same song again is stock\'s')
    m = queue(n=2)
    expect(fail(m, 0) == 0xffffffff and fail(m, 1) == 0xffffffff and fail(m, 0) == 0 and '/tmp/notfile' in m.fs, 'every song of the queue failed with nothing played: stock')
    m = queue(n=2); fail(m, 0); fail(m, 1)
    m.hs = 1; notice(m, '/tmp/notfile'); m.hs = 0
    expect(fail(m, 0) == 0xffffffff, 'a song played between: the run starts again')
    m = queue(n=40)
    expect(all(fail(m, i) == 0xffffffff for i in range(20)) and fail(m, 20) == 0, 'at most 20 failures in a row (SO_SKIP_MAX), whatever the queue size')
    for t in (1, 0xf001, 0xf003, 0xf00a, 0xff10, 0xff13):   # mclLoadPlayList keeps the list's class as the play type
        m = queue(ptype=t); expect(fail(m) == 0xffffffff, f'folder playback and a list of the library, play type {t:#x}: taken')
    for t in (2, 3, 0xf0, 0xf1, 0xffffffff):
        m = queue(ptype=t); expect(fail(m) == 0 and '/tmp/notfile' in m.fs, f'stream play type {t:#x}: stock')
    m = queue(); del m.fs['/tmp/mmc_add']; expect(fail(m) == 0 and '/tmp/notfile' in m.fs, 'no card: stock')
    m = queue(); m.ps = 1; expect(fail(m) == 0 and '/tmp/notfile' in m.fs, 'the player stopped (the idle pass would not advance): stock')
    m = queue(); m.play_pos = -1; expect(fail(m) == 0 and '/tmp/notfile' in m.fs, 'no queue position: stock')
    m = queue(); expect(fail(m, path='/tmp/notsupport') == 0 and '/tmp/notsupport' in m.fs, 'an unsupported file stays stock\'s')
    m = queue(); m.fail.add(('unlink', '/tmp/notfile')); expect(fail(m) == 0 and toasts(m) == [], 'a marker that cannot be removed: stock')
    for k in (KILL, KILL_DATA):
        m = queue(); m.fs[k] = b''; expect(fail(m) == 0 and '/tmp/notfile' in m.fs, f'the kill switch {k}: stock')
    # hook 36's local half (so_auto_hold): the idle pass starts the next song itself, several times between two timer ticks, so it takes each marker before it advances
    def passes(m, k, step=1):   # k idle passes, each started song failing at once (the marker back, the running byte 0); True for each pass that advanced
        out = []
        for _ in range(k):
            m.fs['/tmp/notfile'] = b''; m.run = 0; auto(m); out.append(m.proc == [('mclAutoChange',)]); m.toasted = getattr(m, 'toasted', 0) + len(toasts(m))
            if out[-1]: m.play_pos = (m.play_pos + step) % 40
        return out
    m = queue(n=40)
    went = passes(m, 26)
    expect(went == [True] * 20 + [False] * 6 and m.toasted == 20 and '/tmp/notfile' in m.fs,
           f'26 idle passes with no timer tick between (Repeat All, every file gone): 20 failures taken, then the pass holds and leaves the marker ({went.count(True)})')
    expect(notice(m, '/tmp/notfile') == 0, 'the run over: the timer\'s access finds the marker (stock\'s dialog and stop)')
    del m.fs['/tmp/notfile']; m.proc = []; auto(m)
    expect(not m.proc, 'stock\'s dialog up (the marker removed, the stop not yet called): the idle pass still starts no song')
    m.ps = 1; expect(auto(m) == 7 and m.proc == [('mclAutoChange',)], 'stock stopped the player: the idle pass is stock\'s again')
    m.ps = 2; expect(passes(m, 1) == [True], 'played again after the stop: a missing file is taken again')
    m = queue(n=40); expect(passes(m, 3, step=0) == [True, False, False], 'Repeat One through the idle pass: the same song failing twice holds')
    m = queue(n=40); passes(m, 20); m.run = 1; auto(m)
    expect(passes(m, 1) == [False], 'a song starting does not end the run (only hciplayer reporting playing does)')
    del m.fs['/tmp/notfile']; m.run = 1; auto(m)
    expect(not m.proc, 'over: the running byte set (the failing player not gone yet, or a song) does not release the hold')
    m.call(PSYMS['rd_start_player'], count=40000000); m.hs = 1; notice(m, '/tmp/notfile'); m.hs = 0
    expect(passes(m, 1) == [True], 'over, then a song started (hook 16) and played: a new run')
    # the timer reaches the limit before the failing player's running byte clears: the hold stays through stock's dialog
    m = queue(n=1); fail(m); m.run = 1
    expect(fail(m) == 0 and '/tmp/notfile' in m.fs, 'a one-song queue failing again on a timer tick: the run over, stock\'s dialog')
    m.proc = []; auto(m); del m.fs['/tmp/notfile']; m.run = 0; auto(m)
    expect(not m.proc, 'the running byte still set, then cleared under the dialog: the idle pass starts no song')
    m.ps = 1; auto(m); expect(m.proc == [('mclAutoChange',)], 'stock\'s stop releases it')
    m = queue(); passes(m, 1)
    expect(notice(m, '/tmp/notfile') == 0xffffffff and m.toasted == 1 and toasts(m) == [], 'a marker the idle pass took is not the timer\'s (counted and toasted once)')
    m = queue(); m.fs['/tmp/notfile'] = b''; m.run = 1; auto(m)
    expect(m.proc == [('mclAutoChange',)] and '/tmp/notfile' in m.fs, 'a song running: the idle pass reads one byte and leaves a marker to the timer')
    for k in (KILL, KILL_DATA):
        m = queue(); m.fs[k] = b''; m.fs['/tmp/notfile'] = b''; auto(m)
        expect(m.proc == [('mclAutoChange',)] and '/tmp/notfile' in m.fs, f'the kill switch {k}: the idle pass is stock\'s')
    # ---- the radio after local music: Play works again
    m = machine(); up(m)
    m.call(PSYMS['rd_start_player'], count=40000000)
    l, r = play(m)
    expect(r == 1 and state(m) == ST['CONNECTING'] and 'stop_player' in [c[0] for c in m.after], 'the radio can start again after local music took over (stock is stopped first)')
    # ---- Multiple Speed: the radio is live, so always 1x; the user's mode (never written) goes back when the radio lets go
    m = machine(); play(m)
    expect(m.speeds == [] and m.word(PLAYSPEED) == 0, 'at 1x nothing is sent')
    m.call(PSYMS['rd_stop'], count=4000000)
    expect(m.speeds == [], 'and nothing is sent back at 1x')
    m = machine(); m.setword(PLAYSPEED, 2); play(m)
    expect(m.speeds == [0] and m.word(PLAYSPEED) == 2 and m.proc == [('start', 'http://one.example/a')], f'at 1.5x: mclSetPlaySpeed(0) before the URL, the saved mode untouched ({m.speeds})')
    play(m, i=1)
    expect(m.speeds == [0, 0] and m.word(PLAYSPEED) == 2, 'a station switch sends 1x again and does not restore (still the radio)')
    up(m); m.call(PSYMS['rd_stop'], count=4000000)
    expect(m.speeds == [0, 0, 0, 2] and m.word(PLAYSPEED) == 2, f'Stop: the saved mode goes to hciplayer after mclStop ({m.speeds})')
    m.call(PSYMS['rd_stop'], count=4000000)
    expect(m.speeds == [0, 0, 0, 2], 'a second stop sends nothing more')
    m = machine(); m.setword(PLAYSPEED, 3); up(m); m.speeds = []; m.proc = []
    m.call(PSYMS['rd_start_player'], count=40000000)
    expect(m.proc == [('mclStop',)] and m.speeds == [3], f"a local track chosen: the user's speed before stock's start ({m.speeds})")
    m = machine(); m.setword(PLAYSPEED, 1); play(m); m.speeds = []; m.clock += 20000; poll(m)
    expect(state(m) == ST['ERROR'] and m.speeds == [1], f'an error that stops hciplayer gives the speed back ({m.speeds})')
    m.call(PSYMS['rd_stop'], count=4000000)
    expect(m.speeds == [1], 'Stop from Error sends nothing (the radio was not running)')
    m = machine(); m.setword(PLAYSPEED, 2); play(m, '#EXTINF:-1,Bad\nftp://x/a\n')
    expect(m.speeds == [], 'a refused address never touched the speed')
    # ---- podcast speed sync at mclStartPlayer: music restores before hciplayer opens the track
    sh = PCP.pc_hash('Alpha Show')
    m = machine(); m.call(PSYMS['pc_speed_set'], a0=sh, a1=1, count=30000000)
    m.track(f'{PCP.ROOT}/Alpha Show/ep1.mp3'); m.speed_seq = []; m.speeds = []
    m.call(PSYMS['rd_start_player'], count=40000000)
    expect(m.speed_seq == [('speed', 1), ('start',)] and m.word(PLAYSPEED) == 1,
           f'podcast start applies show speed before stock mclStartPlayer ({m.speed_seq})')
    m.play([m.record(path='/mnt/mmc/Music/song.flac')], 0); m.speed_seq = []; m.speeds = []
    m.call(PSYMS['rd_start_player'], count=40000000)
    expect(m.speed_seq == [('speed', 0), ('start',)] and m.word(PLAYSPEED) == 0,
           f'music start after 1.25x podcast restores 1x before stock mclStartPlayer ({m.speed_seq})')
    # user's non-1x stock speed (1) -> podcast (3) -> music restores 1 before open
    m = machine(); m.setword(PLAYSPEED, 1); m.call(PSYMS['pc_speed_set'], a0=sh, a1=3, count=30000000)
    m.track(f'{PCP.ROOT}/Alpha Show/ep1.mp3'); m.call(PSYMS['rd_start_player'], count=40000000)
    m.play([m.record(path='/mnt/mmc/Music/song.flac')], 0); m.speed_seq = []; m.speeds = []
    m.call(PSYMS['rd_start_player'], count=40000000)
    expect(m.speed_seq == [('speed', 1), ('start',)] and m.word(PLAYSPEED) == 1,
           f'music restores user stock speed (1) before open ({m.speed_seq})')
    # podcast (1) -> Radio -> music restores 0 (not 1) before open
    m = machine(); m.call(PSYMS['pc_speed_set'], a0=sh, a1=1, count=30000000)
    m.track(f'{PCP.ROOT}/Alpha Show/ep1.mp3'); m.call(PSYMS['rd_start_player'], count=40000000)
    up(m); m.play([m.record(path='/mnt/mmc/Music/song.flac')], 0); m.speed_seq = []; m.speeds = []
    m.call(PSYMS['rd_start_player'], count=40000000)
    expect(m.speed_seq[-2:] == [('speed', 0), ('start',)] and m.word(PLAYSPEED) == 0,
           f'podcast -> radio -> music restores 1x before open ({m.speed_seq})')
    # kill switch: rd_start_player does not touch speed
    m = machine(); m.call(PSYMS['pc_speed_set'], a0=sh, a1=2, count=30000000)
    m.fs[KILL] = b''; m.track(f'{PCP.ROOT}/Alpha Show/ep1.mp3'); m.speed_seq = []; m.speeds = []
    m.call(PSYMS['rd_start_player'], count=40000000)
    expect(m.speeds == [] and m.word(PLAYSPEED) == 0, 'kill switch: rd_start_player leaves speed untouched')

def reroute_tests(ctx):
    """5b. The output changes under a station (docs/modules/radio.md "Output changes"): save_stop_player / save_start_player hooks."""
    expect = ctx.expect
    names = lambda m: [c[0] for c in m.calls]
    def switch(m, out, way, a0=0):
        """What stock runs for an output change: save_stop_player, set_outputchannel's effect on the selector and the way, save_start_player(a0). Returns the calls of the second half."""
        m.call(PSYMS['rd_save_stop'], count=4000000); first = list(m.calls)
        m.setword(G_OUT, out); m.out_way = way; m.proc = []
        m.call(PSYMS['rd_save_start'], a0=a0, count=40000000)
        return first, list(m.calls)
    # ---- a jack switch while playing: the same station again on the new output, stock's pair never reaches mclStartPlayer
    m = machine(); up(m); m.proc = []; m.calls = []
    first, second = switch(m, 1, 0)
    expect(not [c for c in first + second if c[0] in ('stock_save_stop', 'stock_save_start', 'stock_start_player')], f'a running station: stock\'s save_stop_player and save_start_player are not run ({first + second})')
    expect(starts(m) == ['http://one.example/a'] and state(m) == ST['CONNECTING'] and ('set_outputchannel', 1, 2, 0) in second and ('set_devicevolume', 17) in second and ('mclSetMute', 0) in second,
           f'PO to BAL: Connecting, the same URL, the new output readied and the volume set ({second})')
    m.clock += 2000; m.hs = 1; poll(m)
    expect(state(m) == ST['PLAYING'], 'and it is Playing when hciplayer says so')
    # the stop half alone does not end the radio, and the restart is not counted against the one retry
    m = machine(); up(m); m.proc = []
    m.call(PSYMS['rd_save_stop'], count=4000000)
    expect(m.proc == [('mclStop',)] and state(m) == ST['PLAYING'] and m.call(PSYMS['rd_running']) == 1, 'save_stop: mclStop only, the state stays until the start half')
    m.call(PSYMS['rd_save_start'], a0=0, count=40000000)
    m.clock += 2000; m.run = 0; m.ps = 1; m.hs = 0; m.proc = []; poll(m)
    expect(state(m) == ST['CONNECTING'], 'an early end right after a reroute still has its one retry (Connecting, not Error)')
    m.clock += 1500; poll(m)
    expect(starts(m) == ['http://one.example/a'] and state(m) == ST['CONNECTING'], 'and the retry starts the station again')
    # ---- connecting
    m = machine(); play(m)
    switch(m, 1, 0)
    expect(starts(m) == ['http://one.example/a'] and state(m) == ST['CONNECTING'], 'a reroute while connecting restarts the station')
    # ---- USB DAC plugged, then unplugged
    m = machine(); up(m)
    first, second = switch(m, 3, 2)
    expect(starts(m) == ['http://one.example/a'] and ('set_outputchannel', 3, 2, 0) in second and not [n for n in names(m) if n in ('mclSetPcmMode', 'mclSetDacPwr', 'set_devicevolume')],
           f'a USB DAC plugged: the station restarts after set_outputchannel(3), the built-in DAC\'s readying skipped ({second})')
    m.clock += 2000; m.hs = 1; poll(m)
    first, second = switch(m, 0, 0)
    expect(starts(m) == ['http://one.example/a'] and ('set_outputchannel', 0, 2, 0) in second and ('mclSetPcmMode',) in second and ('set_devicevolume', 17) in second and state(m) == ST['CONNECTING'],
           f'the USB DAC unplugged back to the jack: the built-in DAC readied again ({second})')
    # ---- paused: restarted on the new output and paused again
    m = machine(); up(m); m.ps = 3; m.clock += 500; poll(m)
    expect(state(m) == ST['PAUSED'], 'headphones removed (stock calls mclSetPause, status 3): the radio shows Paused')
    first, second = switch(m, 1, 0)
    expect(starts(m) == ['http://one.example/a'] and m.proc[-1] == ('mclSetPause',) and state(m) == ST['PAUSED'], f'a reroute while paused restarts and pauses again ({m.proc})')
    m.clock += 2000; poll(m)
    expect(state(m) == ST['PAUSED'], 'and the tick keeps it Paused (status 3), no error')
    # ---- stock's argument 1 (jacks, USB, standby wake): restarted, then paused so the user presses play
    for label, st0 in (('playing', 'up'), ('connecting', 'play'), ('paused', 'pause')):
        m = machine()
        if st0 == 'play': play(m)
        else: up(m)
        if st0 == 'pause': m.ps = 3; m.clock += 500; poll(m)
        first, second = switch(m, 1, 0, a0=1)
        expect(starts(m) == ['http://one.example/a'] and m.proc[-1] == ('mclSetPause',) and state(m) == ST['PAUSED'] and ('set_outputchannel', 1, 2, 0) in second
               and not [c for c in first + second if c[0] in ('stock_save_stop', 'stock_save_start', 'stock_start_player')], f'{label}: save_start_player(1) restarts the station on the new output and leaves it Paused ({m.proc})')
    m.clock += 2000; poll(m)
    expect(state(m) == ST['PAUSED'], 'the tick keeps it Paused (status 3)')
    m.ps = 2; m.hs = 1; m.clock += 500; poll(m)
    expect(state(m) == ST['PLAYING'], 'the play button (status 2) resumes it')
    m = machine(); up(m); switch(m, 1, 0, a0=1); m.proc = []
    rv = m.call(PSYMS['rd_start_player'], count=40000000)
    expect(rv == 1 and m.proc == [('mclStop',)] and state(m) == ST['STOPPED'], 'a local track picked while Paused after a switch stops the radio')
    m = machine(); up(m); switch(m, 1, 0, a0=1); m.proc = []
    first, second = switch(m, 2, 1, a0=1)
    expect(starts(m) == ['http://one.example/a'] and state(m) == ST['PAUSED'] and ('set_outputchannel', 2, 2, 0) in second and m.proc[-1] == ('mclSetPause',)
           and not [c for c in second if c[0] in ('mclSetPcmMode', 'mclSetDacPwr', 'set_devicevolume')],
           f'Bluetooth after a paused reroute: restarted on it and Paused, no DAC readying ({m.proc})')
    # ---- Bluetooth: the same Reroute as the jacks, stock's restart never runs
    m = machine(); up(m); m.proc = []
    first, second = switch(m, 2, 1, a0=1)
    expect(state(m) == ST['PAUSED'] and starts(m) == ['http://one.example/a'] and not [c for c in first + second if c[0] in ('stock_save_stop', 'stock_save_start', 'stock_start_player')],
           f'switch to Bluetooth: the station restarts on it and stays Paused, the trampoline not called ({first + second})')
    m = machine(); up(m)
    first, second = switch(m, 1, 0, a0=1)
    first, second = switch(m, 2, 1, a0=0)
    expect(state(m) == ST['PAUSED'] and starts(m) == ['http://one.example/a'], 'Bluetooth connecting while paused on a jack: restarted and Paused again')
    # a Bluetooth link dropping: stock's pair back to a jack
    m = machine(); up(m); switch(m, 2, 1, a0=1)
    first, second = switch(m, 0, 0, a0=1)
    expect(state(m) == ST['PAUSED'] and ('set_outputchannel', 0, 2, 0) in second and ('set_devicevolume', 17) in second, 'Bluetooth disconnecting: back on the jack, the DAC readied, Paused')
    # a stop with no start half (Bluetooth linking): the next tick reads the dead stream
    m = machine(); up(m); m.out_way = 1
    m.call(PSYMS['rd_save_stop'], count=4000000); m.clock += 500; poll(m)
    expect(state(m) == ST['ERROR'] and error(m) == 'Playback ended', 'a stop with no start while the way is Bluetooth reads as an end at the tick')
    m = machine(); up(m)
    m.call(PSYMS['rd_save_stop'], count=4000000); m.clock += 500; poll(m)
    expect(state(m) == ST['ERROR'] and error(m) == 'Playback ended', 'a stop with no start on a jack reads as an end at the tick')
    # ---- no station running: stock's functions, untouched
    for label, setup in (('idle', lambda m: None), ('error', lambda m: (play(m, '#EXTINF:-1,Bad\nftp://x/a\n'),)), ('stopped', lambda m: (play(m), m.call(PSYMS['rd_stop'], count=4000000)))):
        m = machine(); setup(m); m.proc = []; m.calls = []
        stock = lambda: [c for c in m.calls if c[0].startswith('stock_')]   # (the per-output EQ's check runs first in rd_save_start: patch/peqout.c, tested in peq.py)
        m.call(PSYMS['rd_save_stop'], count=4000000); a = stock()
        m.calls = []
        m.call(PSYMS['rd_save_start'], a0=1, count=4000000); b = stock()
        expect(a == [('stock_save_stop',)] and b == [('stock_save_start', 1)] and not m.proc, f'{label}: both hooks are stock\'s function with its argument, nothing else')
    # ---- a user's local track still wins, also right after a reroute
    m = machine(); up(m); switch(m, 1, 0); m.proc = []
    rv = m.call(PSYMS['rd_start_player'], count=40000000)
    expect(rv == 1 and m.proc == [('mclStop',)] and state(m) == ST['STOPPED'], 'a local track chosen after a reroute stops the radio and runs stock')

TOP_CSV = ('changeuuid,stationuuid,serveruuid,name,url,url_resolved,homepage,favicon,tags,country,countrycode,iso_3166_2,state,language,languagecodes,votes,lastchangetime,lastchangetime_iso8601,codec,bitrate,hls\n'
           'a,b,,Alpha FM,http://alpha.example/s,http://alpha.example/r,h,f,"x,y",Germany,DE,,,,,1,t,t,MP3,128,0\n'
           'a,b,,Beta Radio,https://beta.example/s,,h,f,x,France,FR,,,,,1,t,t,AAC,64,0\n')
COUNTRIES_CSV = 'name,iso_3166_1,stationcount\nThe Gambia,GM,35\nGermany,DE,6329\nAndorra,AD,0\nFrance,FR,3562\nAustria,AT,14\n'
GENRES_CSV = 'name,stationcount\npop,6202\nrock,3158\n'

def fetch(m, path, kind, site=None):
    sites = []
    m.curl_site = site or (lambda url, o: (sites.append((url, dict(o))), {'body': TOP_CSV.encode()})[1])
    m.calls = []
    r = m.call(PSYMS['rd_fetch'], a0=m.buf(path), a1=kind, count=40000000)
    return r, sites

def finish(m):
    fn, arg = m.thread
    m.call(fn, a0=arg, count=1 << 40)

def take(m, l):
    err = m.malloc(4)
    r = m.call(PSYMS['rd_fetch_take'], a0=l, a1=err, count=40000000)
    return r, m.s32(err)

def fetch_tests(ctx):
    """4. The directory: the guards, the one worker thread and its libcurl options, the answers, the cancel."""
    expect = ctx.expect
    m = machine()
    path = '/csv/stations/topvote/100?hidebroken=true'
    m.wifi = 0
    r, _ = fetch(m, path, 1)
    expect(r == E['WIFI'] and 'pthread_create' not in m.names(), 'no Wi-Fi: RD_E_WIFI, no thread')
    m = machine(); m.wall = 1_600_000_000
    r, _ = fetch(m, path, 1)
    expect(r == E['CLOCK'] and 'pthread_create' not in m.names(), 'a clock before the firmware existed (certificates would not verify): RD_E_CLOCK')
    m = machine(); m.present.discard(CA)
    r, _ = fetch(m, path, 1)
    expect(r == E['FAIL'] and 'pthread_create' not in m.names(), 'no CA bundle: a failure, no thread')
    m = machine(); m.thread_ok = False
    r, _ = fetch(m, path, 1)
    expect(r == E['FAIL'] and m.call(PSYMS['rd_fetch_state']) == 0, 'a thread that will not start: a failure, nothing running')
    m = machine()
    r, sites = fetch(m, path, 1)
    expect(r == 0 and m.thread[0] == PSYMS['rd_fetch_worker'] and m.call(PSYMS['rd_fetch_state']) == 1, 'a fetch: one worker thread, running')
    r2 = m.call(PSYMS['rd_fetch'], a0=m.buf(path), a1=1, count=40000000)
    expect(r2 == E['BUSY'], 'a second fetch while one runs: RD_E_BUSY')
    finish(m)
    o = sites[0][1]
    expect(sites[0][0] == 'https://all.api.radio-browser.info' + path and o[10065] == CA and o[52] == 1 and o[68] == 5 and o[181] == 3 and o[182] == 3 and o[99] == 1 and o[78] == 10 and o[13] == 30
           and o[10102] == '' and o[10018].startswith('M1PlusMusic/') and 64 not in o and 81 not in o and o[43] == 0 and 20219 in o,
           f"the request: the directory's name, the firmware's CA bundle, redirects (5) limited to http(s), 10 s to connect and 30 in all, no signals, the transfer callback for the cancel; verification is never switched off ({sorted(o)})")
    expect(m.call(PSYMS['rd_fetch_state']) == 2, 'the worker has ended: the answer waits')
    l = new_list(m)
    r, err = take(m, l)
    got = [(m.read_cstr(m.word(l) + m.word(l + 16 + 4 * i)), m.read_cstr(m.word(l) + m.word(l + 16 + 4 * MAXL + 4 * i))) for i in range(m.s32(l + 8))]
    expect(r == 1 and err == 0 and got == [('Alpha FM', 'http://alpha.example/r'), ('Beta Radio', 'https://beta.example/s')], f'the stations of the CSV are the page\'s list ({got})')
    expect(('pthread_join',) in m.calls and m.call(PSYMS['rd_fetch_state']) == 0, 'the worker is joined, nothing is waiting any more')
    expect(len(m.curl) == 0, 'the easy handle is cleaned up')
    # a list the page has stays when an answer has nothing in it
    for body, code, want in ((b'', 200, E['FAIL']), (TOP_CSV.encode(), 500, E['FAIL']), (b'changeuuid,name,url\n', 200, E['EMPTY'])):
        m.curl_site = None
        r, _ = fetch(m, path, 1, site=lambda url, o, b=body, c=code: {'body': b, 'code': c})
        finish(m)
        r, err = take(m, l)
        expect(r == 0 and err == want and len(got) == 2 and m.s32(l + 8) == 2, f'an answer that is empty or an HTTP {code}: the list the page has is kept, the error is {want}')
    r, _ = fetch(m, path, 1, site=lambda url, o: {'rc': 60})
    finish(m)
    r, err = take(m, l)
    expect(r == 0 and err == E['FAIL'], 'a certificate or network failure: a failure')
    # countries and genres
    for body, kind, want in ((COUNTRIES_CSV, 2, [('The Gambia', 'GM', '35'), ('Germany', 'DE', '6329'), ('France', 'FR', '3562'), ('Austria', 'AT', '14')]), (GENRES_CSV, 3, [('pop', 'pop', '6202'), ('rock', 'rock', '3158')])):
        r, _ = fetch(m, '/csv/x', kind, site=lambda url, o, b=body: {'body': b.encode()})
        finish(m)
        pl = new_list(m)
        r, err = take(m, pl)
        buf = m.word(pl)
        rows = [(m.read_cstr(buf + m.word(pl + 16 + 4 * i)), m.read_cstr(buf + m.word(pl + 16 + 4 * MAXL + 4 * i)), m.read_cstr(buf + m.word(pl + 16 + 8 * MAXL + 4 * i))) for i in range(m.s32(pl + 8))]
        expect(r == 1 and rows == want, f'kind {kind}: name, key and count (a country with no stations is dropped) ({rows})')
    # the cancel: Return while loading; the worker ends within a transfer callback, and the next fetch finds the slot free
    r, _ = fetch(m, path, 1)
    m.call(PSYMS['rd_fetch_cancel'], count=100000)
    finish(m)
    r, err = take(m, l)
    expect(r == 0, 'a cancelled fetch gives nothing')
    r, _ = fetch(m, path, 1)
    expect(r == 0, 'and the next fetch starts (the finished worker is joined first)')
    finish(m)
    m.call(PSYMS['rd_fetch_drop'], count=100000)
    expect(m.call(PSYMS['rd_fetch_state']) == 0, 'the page closing drops an answer nobody took')
    # the answer is cut at 256 KB
    big = (TOP_CSV.split('\n')[0] + '\n' + ''.join(f'a,b,,Station {i},http://h.example/{i},,h,f,x,Germany,DE,,,,,1,t,t,MP3,128,0\n' for i in range(5000))).encode()
    r, _ = fetch(m, path, 1, site=lambda url, o: {'body': big})
    finish(m)
    r, err = take(m, l)
    expect(len(big) > 256 * 1024 and r == 1 and m.s32(l + 8) == MAXL - 1 or m.s32(l + 8) == MAXL, f'a larger answer is cut at the cap and its whole rows are used ({m.s32(l + 8)} stations)')

def card_tests(ctx):
    """5. The card: favourites.m3u (atomic), the user's lists, the recent stations."""
    expect = ctx.expect
    m = machine()
    l = new_list(m, STATIONS)
    r = m.call(PSYMS['rd_fav_toggle'], a0=l, a1=1, count=40000000)
    expect(r == 1 and m.fs[FAVS] == b'#EXTM3U\n#EXTINF:-1,Two\nhttps://two.example/b\n' and FAVS + '.tmp' not in m.fs, f'a station added: favourites.m3u made through a .tmp ({m.fs.get(FAVS)})')
    expect(('rename', FAVS + '.tmp', FAVS) in m.calls and ('fsync', FAVS + '.tmp') in m.calls, 'written aside, synced, renamed')
    r = m.call(PSYMS['rd_fav_toggle'], a0=l, a1=0, count=40000000)
    expect(r == 1 and m.fs[FAVS] == b'#EXTM3U\n#EXTINF:-1,Two\nhttps://two.example/b\n#EXTINF:-1,One\n#M1+:Germany\tMP3\t128\nhttp://one.example/a\n', f'the next one is appended with its info ({m.fs[FAVS]})')
    expect(m.call(PSYMS['rd_fav_has'], a0=m.buf('http://one.example/a'), count=40000000) == 1 and m.call(PSYMS['rd_fav_has'], a0=m.buf('http://three.example/c'), count=40000000) == 0, 'the file says which stations are favourites')
    s0 = m.call(PSYMS['rd_serial'], count=10000)
    r = m.call(PSYMS['rd_fav_toggle'], a0=l, a1=1, count=40000000)
    expect(r == 0 and m.fs[FAVS] == b'#EXTM3U\n#EXTINF:-1,One\n#M1+:Germany\tMP3\t128\nhttp://one.example/a\n' and m.call(PSYMS['rd_serial'], count=10000) == s0 + 1, 'the same station again takes it out; the serial moves (the heart redraws)')
    before = m.fs[FAVS]
    m.card_mounted = False
    r = m.call(PSYMS['rd_fav_toggle'], a0=l, a1=2, count=40000000)
    expect(r == 0xffffffff and m.fs[FAVS] == before and FAVS + '.tmp' not in m.fs, 'no card mounted: -1, nothing written')
    m.card_mounted = True
    m.fail.add(('rename', FAVS))
    r = m.call(PSYMS['rd_fav_toggle'], a0=l, a1=2, count=40000000)
    expect(r == 0xffffffff and m.fs[FAVS] == before and FAVS + '.tmp' not in m.fs, 'a rename that fails: -1, the old file stays, no temp file is left')
    m.fail.discard(('rename', FAVS))
    m.put_text(FAVS, b'#EXTM3U\n#EXTINF:-1,A\nhttp://a.example/x\n\0#EXTINF:-1,B\nhttp://b.example/y\n')
    before = m.fs[FAVS]
    r = m.call(PSYMS['rd_fav_toggle'], a0=l, a1=2, count=40000000)
    expect(r == 0xffffffff and m.fs[FAVS] == before, 'a favourites file with a NUL in it (it would hide stations): never rewritten')
    # favourites.m3u alone is the Stations list; no file is an empty list, not a failure
    m = machine()
    m.put_text(FAVS, '#EXTM3U\n#EXTINF:-1,Fav\nhttp://fav.example/f\n')
    m.put_text(RADIO_DIR + '/Jazz.m3u', '#EXTM3U\n#EXTINF:-1,Jazz One\nhttp://jazz.example/1\n')
    out = new_list(m)
    r = m.call(PSYMS['rd_favs_read'], a0=out, count=40000000)
    got = [m.read_cstr(m.word(out) + m.word(out + 16 + 4 * i)) for i in range(m.s32(out + 8))]
    expect(r == 1 and got == ['Fav'], f'the Stations list is favourites.m3u only; the card files are not read live ({got})')
    m = machine()
    out = new_list(m)
    r = m.call(PSYMS['rd_favs_read'], a0=out, count=40000000)
    expect(r == 1 and m.s32(out + 8) == 0, 'no favourites file: an empty list, not a failure')
    # ---- Import from Card (rd_fav_import)
    def imp(m):
        fp = m.malloc(8); m.u.mem_write(fp, bytes(8))
        r = m.call(PSYMS['rd_fav_import'], a0=fp, count=80000000)
        return (r - (1 << 32) if r >= 1 << 31 else r), m.s32(fp)
    def renames(m): return len([c for c in m.calls if c[0] == 'rename'])
    m = machine()
    m.put_text(FAVS, '#EXTM3U\n#EXTINF:-1,Fav\nhttp://fav.example/f\n')
    m.put_text(RADIO_DIR + '/World.PLS', '[playlist]\nFile1=http://world.example/1\nTitle1=World One\n')   # (put in this order: the import sorts by name)
    m.put_text(RADIO_DIR + '/Mix.m3u8', '#EXTM3U\n#EXTINF:-1,Mix Jazz\nhttp://jazz.example/1\n#EXTINF:-1,Mix One\nhttp://mix.example/1\n#EXTINF:-1,Mix One Again\nhttp://mix.example/1\n')
    m.put_text(RADIO_DIR + '/Jazz.m3u', '#EXTM3U\n#EXTINF:-1,Jazz One\nhttp://jazz.example/1\n#EXTINF:-1,Fav Again\nhttp://fav.example/f\n')
    m.put_text(RADIO_DIR + '/notes.txt', 'http://not.example/a\n')
    m.put_text(RADIO_DIR + '/.hidden.m3u', 'http://hidden.example/a\n')
    users = {k: bytes(v) for k, v in m.fs.items() if k != FAVS}
    s0 = m.call(PSYMS['rd_serial'], count=10000)
    r, full = imp(m)
    want = b'#EXTM3U\n' + row('Fav', 'http://fav.example/f') + row('Jazz One', 'http://jazz.example/1') + row('Mix One', 'http://mix.example/1') + row('World One', 'http://world.example/1')
    expect(r == 3 and full == 0 and m.fs[FAVS] == want, f'import: .m3u, .m3u8 and .pls by file name (Jazz, Mix, World), the stations already in the file or imported before skipped, appended in file order ({r}, {m.fs.get(FAVS)})')
    expect(renames(m) == 1 and ('rename', FAVS + '.tmp', FAVS) in m.calls and FAVS + '.tmp' not in m.fs and m.call(PSYMS['rd_serial'], count=10000) == s0 + 1, 'written once through the card write path; the serial moves (the list re-reads)')
    expect({k: bytes(v) for k, v in m.fs.items() if k != FAVS} == users and not [c for c in m.calls if c[0] == 'unlink'], "the user's files (and .txt, dot files) are untouched: no change, no rename, no delete")
    r, full = imp(m)
    expect(r == 0 and full == 0 and m.fs[FAVS] == want and renames(m) == 0 and m.call(PSYMS['rd_serial'], count=10000) == s0 + 1, f'importing again adds nothing and writes nothing ({r}, {full}, {renames(m)}, {m.fs[FAVS] == want})')
    # no favourites file yet: it is made; the stations of a repeated .pls address collapse; one new station
    m = machine()
    m.put_text(RADIO_DIR + '/a.pls', '[playlist]\nFile1=http://x.example/1\nFile2=http://x.example/1\nTitle2=Dup\n')
    r, full = imp(m)
    expect(r == 1 and m.fs[FAVS].startswith(b'#EXTM3U\n') and m.fs[FAVS].count(b'\nhttp://x.example/1\n') == 1, f'no favourites.m3u yet: made by the import, a repeated address once ({r}, {m.fs.get(FAVS)})')
    # nothing to import
    m = machine()
    m.put_text(FAVS, '#EXTM3U\n#EXTINF:-1,Fav\nhttp://fav.example/f\n')
    m.put_text(RADIO_DIR + '/readme.txt', 'x\n')
    before = m.fs[FAVS]
    r, full = imp(m)
    expect(r == -2 and m.fs[FAVS] == before and renames(m) == 0, 'only favourites.m3u, a dot file and a .txt in the folder: -2 (no playlists), nothing written')
    # no card, a write that fails
    m = machine()
    m.put_text(FAVS, '#EXTM3U\n#EXTINF:-1,Fav\nhttp://fav.example/f\n')
    m.put_text(RADIO_DIR + '/a.m3u', '#EXTINF:-1,A\nhttp://a.example/1\n')
    before = m.fs[FAVS]
    m.card_mounted = False
    r, full = imp(m)
    expect(r == -1 and m.fs[FAVS] == before and FAVS + '.tmp' not in m.fs, 'no card mounted: -1, nothing written')
    m.card_mounted = True
    m.fail.add(('rename', FAVS))
    r, full = imp(m)
    expect(r == -1 and m.fs[FAVS] == before and FAVS + '.tmp' not in m.fs, 'a write that fails: -1, the old file stays, no temp file')
    m.fail.discard(('rename', FAVS))
    m.put_text(FAVS, b'#EXTM3U\n#EXTINF:-1,A\nhttp://a.example/x\n\0#EXTINF:-1,B\nhttp://b.example/y\n')
    before = m.fs[FAVS]
    r, full = imp(m)
    expect(r == -1 and m.fs[FAVS] == before, 'a favourites file with a NUL in it: never rewritten')
    # the cap: RD_MAX stations
    n_fav, n_new = 298, 5
    m = machine()
    m.put_text(FAVS, '#EXTM3U\n' + ''.join(f'#EXTINF:-1,F{i}\nhttp://f.example/{i}\n' for i in range(n_fav)))
    m.put_text(RADIO_DIR + '/new.m3u', '#EXTM3U\n' + ''.join(f'#EXTINF:-1,N{i}\nhttp://n.example/{i}\n' for i in range(n_new)))
    r, full = imp(m)
    expect(r == 2 and full == 1 and m.fs[FAVS].count(b'#EXTINF') == 300 and b'http://n.example/1\n' in m.fs[FAVS] and b'http://n.example/2\n' not in m.fs[FAVS], f'the cap: 300 stations, what fits is added and "full" says the cap stopped it ({r}, {full})')
    before = m.fs[FAVS]
    r, full = imp(m)
    expect(r == 0 and full == 1 and m.fs[FAVS] == before, 'at the cap: nothing added, full, nothing written')
    # the recent stations: the first one is the station last played
    m = machine()
    l, r = play(m, STATIONS, 1)
    out = new_list(m)
    expect(m.call(PSYMS['rd_last_read'], a0=out, count=40000000) == 1 and m.s32(out + 8) == 1 and m.read_cstr(m.word(out) + m.word(out + 16)) == 'Two', 'the first recent station is the one that was started (rd_last_read: a one-station list)')
    big = '#EXTM3U\n' + ''.join(f'#EXTINF:-1,R{i}\nhttp://r.example/{i}\n' for i in range(12))
    L = new_list(m, big)
    for i in range(12): m.call(PSYMS['rd_recent_push'], a0=L, a1=i, count=40000000)
    out = new_list(m)
    m.call(PSYMS['rd_recent_read'], a0=out, count=40000000)
    buf = m.word(out); got = [m.read_cstr(buf + m.word(out + 16 + 4 * i)) for i in range(m.s32(out + 8))]
    expect(got == [f'R{i}' for i in range(11, 1, -1)], f'recent: the last ten, newest first ({got})')
    m.call(PSYMS['rd_recent_push'], a0=L, a1=5, count=40000000)
    expect(RECENT + '.tmp' not in m.fs and ('rename', RECENT + '.tmp', RECENT) in m.calls and ('fsync', '/mnt/data/m1plus') in m.calls, 'written through the settings folder\'s atomic writer (temp file, renamed over radio-recent, folder synced)')
    m.call(PSYMS['rd_recent_read'], a0=out, count=40000000)
    buf = m.word(out); got = [m.read_cstr(buf + m.word(out + 16 + 4 * i)) for i in range(m.s32(out + 8))]
    expect(got == ['R5', 'R11', 'R10', 'R9', 'R8', 'R7', 'R6', 'R4', 'R3', 'R2'], f'a station played again moves to the front, once ({got})')

# The pages
UI_DIR = os.path.join(WORK, 'rootfs', 'release/assets/default/raw/ui') if WORK else None
SCREEN_Y0 = 30 + 50
ROW_ROOT, ROW_LIST, TOP, VIEW_H = 52, 64, 60, O['GRID_VIEW_H']
SC_YOFF = O['SC_YOFF']
PAGE_WIDGETS = ('view_grid', 'btn_return', 'btn_backtoplayer', 'btn_search', 'label_title', 'sg_title', 'label_status', 'label_row_title', 'label_row_sub', 'img_nb_fade', 'label_grid_title', 'label_grid_sub', 'label_hdr', 'label_rail', 'label_rail_on',
                'sg_rail', 'sg_bubble', 'sg_bubble_letter', 'rd_credit', 'kb_field', 'radio_listview', 'btn_radioview', 'btn_more', 'rd_sh_scrim', 'rd_sh_card', 'vs_scrim', 'vs_card', 'vs_hair', 'btn_selall', 'rd_bar', 'rd_del',
                'rd_capsule', 'rd_add_card', 'rd_add_hair', 'rd_add_v0', 'rd_add_v1', 'rd_add_h0', 'rd_add_h1', 'rd_add_hit0', 'rd_add_hit1')
PAGE_WIDGETS += tuple(f'rd_sh_remove{h}' for h in ('', '_hr')) + tuple(f'vs_item{i}' for i in range(10)) + tuple(f'vs_label{i}' for i in range(10)) + tuple(f'vs_tick{i}' for i in range(6)) + tuple(f'vs_sub{i}' for i in range(4)) + tuple(f'vs_glyph{i}' for i in range(4, 10))
ICONS = ('pod_ic_rd_stations', 'pod_ic_rd_top', 'pod_ic_rd_country', 'pod_ic_rd_genre', 'pod_ic_nowplaying', 'pod_ic_recent', 'pod_ic_rd_browser')

VIEW, VIEW_TMP = '/mnt/data/m1plus/radio-view', '/mnt/data/m1plus/radio-view.tmp'

def page_machine(window=0x20001000, view=b'1\n', cls=None):
    """view: the radio-view file (default the grid: most tests below measure the grid; None: no file, the default list)."""
    m = machine(cls)
    if cls is None:
        m.handlers[PSYMS['lvradio_open']] = 'lvradio_open'   # these tests are the AWTK page's; test/pod/lvradio.py has LVGL's
        m.handlers[PSYMS['lvradio_open_at']] = 'lvradio_open_at'
    if view is not None: m.fs[VIEW] = view
    m.window = window
    m.load_image = 0
    m.mem_geometry = True
    for w in PAGE_WIDGETS: Machine.widget(m, w)
    m.canvas = m.alloc(0x80); m.oy_canvas = m.canvas
    for n in ICONS: m.images[n] = (24, 24, bytes((0xee, 0xee, 0xee, 255)) * (24 * 24))
    m.images['pod_ic_rd_art'] = (96, 96, bytes((0x8e, 0x8e, 0x93, 255)) * (96 * 96))
    import mod_icons
    m.images['sg_handle'] = (O['SG_HANDLE_PX'],) * 2 + (b''.join(struct.pack('<4B', c, c, c, 255) for c in mod_icons.handle_image().getchannel('A').tobytes()),)   # Edit mode's reorder handle
    m.images['unselect'], m.images['selected'] = (26, 26, struct.pack('<I', 0xff111111) * 676), (26, 26, struct.pack('<I', 0xff2222ee) * 676)   # the select mode's marks
    win, lv, sv, view = m.alloc(0x80), m.alloc(0x80), m.alloc(0x180), m.widgets['view_grid']
    m.u.mem_write(sv, bytes(0x180))
    for w, y, h, parent in ((win, 30, 450, 0), (lv, 50, VIEW_H, win), (sv, 0, VIEW_H, lv)):
        for off, v in ((4, y), (8, 320), (0xc, h), (0x44, parent)): m.setword(w + off, v)
    m.setword(sv + 8, 310)
    m.widgets['radio_scrollview'] = sv
    for off, v in ((4, 0), (8, 320), (0xc, VIEW_H), (0x44, sv)): m.setword(view + off, v)
    m.setword(m.widgets['label_title'] + 8, 156); m.setword(m.widgets['sg_title'] + 8, 296)
    for n in ('rd_add_v0', 'rd_add_v1'): m.setword(m.widgets[n] + 8, 272)   # Add by URL's row values: the asset's width (az_fit cuts to it)
    m.mem_geometry, m.live_scroll = True, frozenset({sv})
    m.sv, m.view = sv, view
    m.widgets['radio_listview'] = lv
    m.lv = lv
    return m

u8 = undo

def asset_tests(ctx):
    """6. The built assets and the entries."""
    expect = ctx.expect
    P = pod_pages
    expect(P.RADIO.name == 'm1plus_radio_page' and P.RADIO.kind == 'radio' and P.RADIO in P.PAGES and P.RADIONP.name == 'm1plus_radionp_page' and P.RADIONP in P.PAGES and P.RADIOINFO in P.PAGES
           and P.RADIOINFO.name == 'm1plus_radioinfo_page' and P.RADIOINFO.kind == 'radioinfo' and P.RADIOINFO.title == 'Station Info',
           'the pages m1plus_radio, m1plus_radionp and m1plus_radioinfo are in the page table')
    item = next(i for i, r in enumerate(P.ITEMS) if r.label == 'Radio')
    expect(item == 22 == len(P.ITEMS) - 3 and P.ITEMS[item].action == P.ACT_RADIO == 50 and P.ID_CHARS[item] == 'n' and item not in P.DEFAULT_MENU and P.EXTRAS_GROUPS[1][1][-3:] == ('Audiobooks', 'Radio', 'Search')
           and P.parse_menu_full(b'123456n\n') == ([1, 2, 3, 4, 5, 6, 22], []) and P.format_menu([1, 2, 22]) == '12n\n' and len(P.format_menu(list(range(10)), list(range(10, 18)) + [19, 20, 21, 22])) < P.MENU_FILE_MAX
           and 'radio-recent' in P.SETTING_FILES, 'Radio is item 22 (saved as "n"), hidden from the menu by default, in the Library group of Extras after Podcasts and Audiobooks, before Search')
    xx = os.path.join(WORK, 'rootfs', 'release', 'assets', 'default', 'raw', 'images', 'xx')
    from PIL import Image
    expect(all(os.path.exists(os.path.join(xx, n + '.png')) and Image.open(os.path.join(xx, n + '.png')).size == (24, 24) for n in ICONS), 'the glyphs the rows draw are in the tree, 24 x 24')
    expect(all(os.path.exists(os.path.join(xx, n + '.png')) for n in ('pod_ic_radio', 'pod_ic_rd_art', 'pod_ic_rd_add', 'pod_ic_rd_remove', 'pod_ic_rd_stations', 'np_fav', 'np_unfav', 'np_unfav_down')) and not any(os.path.exists(os.path.join(xx, n + '.png')) for n in ('pod_ic_rd_fav', 'pod_ic_rd_unfav')), 'and the menu glyph, the art glyph, the sheet glyphs (plus, minus), the Stations row glyph; no star glyph is left')
    # ---- the captions: word wrap, and room for every caption in every language
    from awtk_text import Ttf, StbText
    import pod_wrap
    st_w, st_h = 280, 120
    raw = os.path.join(WORK, 'rootfs', 'release', 'assets', 'default', 'raw')
    built = {fn[:-4]: dict(__import__('awtk_strings').load(os.path.join(raw, 'strings', fn))) for fn in sorted(os.listdir(os.path.join(raw, 'strings')))}
    font = Ttf(os.path.join(raw, 'fonts', 'default.ttf'))
    caps = ['Loading…', 'No Wi-Fi', 'Set the date first', 'Directory unavailable. Tap to try again.', 'No stations', 'No recently played stations', 'Not enough memory',
            'Add stations from Radio Browser or import .m3u files from the card.']
    pitch = 18 * 5 // 4 + 1   # a line of the 18 px label (the 'spacer' style row pitch is about 1.25 x the size)
    long = []
    for loc in pod_i18n.LOCALES:
        for key in caps:
            t = built[loc].get(key, key)
            sb = StbText(font, 18)
            lines = pod_wrap.wrap(t, [sb.layout(c)[1] for c in t], st_w, 6, sb.layout('…')[1])
            if len(lines) * pitch > st_h or lines[-1].endswith('…') and not t.endswith('…'): long.append((loc, key, len(lines)))
    expect(not long, f'every caption fits the label (at most {st_h // pitch} lines of 280 px) in all 13 languages ({long[:4]})')
    expect(max(len(pod_wrap.wrap(built['en_US'][caps[-1]], [StbText(font, 18).layout(c)[1] for c in built['en_US'][caps[-1]]], st_w, 6, 5)) for _ in (0,)) <= 3, 'the empty-list hint is three lines or fewer in English')
    over = []
    for loc in pod_i18n.LOCALES:
        for key in ('Stream URL', 'Logo URL', 'Country', 'Codec', 'Bitrate', 'Source', 'Status'):
            if StbText(font, 14).layout(built[loc].get(key, key))[1] > 288: over.append((loc, key))
        for key in ('Radio Browser', 'Imported', 'Playing', 'Connecting…', 'Paused', 'Stopped', "Can't play"):
            if StbText(font, 18).layout(built[loc].get(key, key))[1] > 288: over.append((loc, key))
        if StbText(font, 22).layout(built[loc].get('Station Info', 'Station Info'))[1] > 202: over.append((loc, 'the navbar title'))
    expect(not over and all(k in pod_i18n.TEXT for k in ('Station Info', 'Stream URL', 'Logo URL', 'Country', 'Codec', 'Bitrate', 'Source', 'Imported', 'Playing', 'Clear History', 'Cleared Recently Played', 'Could not clear Recently Played')),
           f'Station Info: every label and word fits one line in all 13 languages, the navbar title fits, and the new texts have their translations ({over[:4]})')
    over = [(loc, StbText(font, 21).layout(built[loc]['My Stations'])[1]) for loc in pod_i18n.LOCALES if StbText(font, 21).layout(built[loc]['My Stations'])[1] > 252 - 24]
    expect(not over, f'the root row "My Stations" fits the row text in all languages ({over})')
    expect(all(pod_i18n.TEXT[k]['en_US'] == k for k in ('My Stations', 'Add to My Stations', 'Remove from My Stations', 'Added to My Stations', 'Removed from My Stations', 'Could not save My Stations', 'My Stations is full', 'Directory unavailable. Tap to try again.'))
           and not any(k in pod_i18n.TEXT for k in ('Stations', 'Add to Stations', 'Remove from Stations', 'Added to Stations', 'Removed from Stations', 'Could not save Stations', 'Stations is full', 'Directory unavailable')),
           'the renamed texts are the keys; the old ones are gone from the table')
    # ---- the icons: Lucide earth for By Country, radio-tower for the root row; the unused ones are gone
    import mod_icons
    svgs = os.path.join(ROOT, 'assets', 'icons', 'lucide', 'svg')
    expect(mod_icons.RADIO_ROWS['pod_ic_rd_country'] == 'earth' and mod_icons.RADIO_ROWS['pod_ic_rd_stations'] == 'radio-tower' and mod_icons.POD_ROWS['Radio'][1] == 'radio'
           and os.path.exists(os.path.join(svgs, 'earth.svg')) and os.path.exists(os.path.join(svgs, 'radio-tower.svg')) and not os.path.exists(os.path.join(svgs, 'flag.svg')),
           'By Country is Lucide earth, the root row radio-tower, the Pod menu row keeps radio; flag.svg is gone')

FAV_TEXT = ('#EXTM3U\n#M1+:Germany\tMP3\t128\n#EXTINF:-1,Fav One\nhttp://fav.example/1\n#EXTINF:-1,Fav Two\nhttps://fav.example/2\n#M1+:France\tAAC\t64\n#EXTINF:-1,Fav Three\nhttp://fav.example/3\n')
def row(name, url): return f'#EXTINF:-1,{name}\n{url}\n'.encode()
PATH_TOP = '/csv/stations/topvote/100?hidebroken=true'
QUERY = 'order=votes&reverse=true&limit=100&hidebroken=true'

def sites_of(m):
    sites = []
    m.curl_site = lambda url, o: (sites.append(url), {'body': m.answer})[1]
    return sites

def helpers_tests(ctx):
    """7. Shared rp_* helpers (patch/radiopage.c) and rd_fav_move."""
    expect = ctx.expect
    m = machine()
    # menu rows, texts and icons
    rows_buf = m.malloc(32)
    n = m.call(PSYMS['rp_menu_rows'], a0=0, a1=rows_buf, count=4000000)
    ids = list(struct.unpack(f'<{n}i', bytes(m.u.mem_read(rows_buf, 4 * n))))
    expect(ids == [1, 2, 3], f'root menu without recent/playing: My, Recent, Browser ({ids})')
    expect([u8(m.read_cstr(m.call(PSYMS['rp_row_text'], a0=r, count=100000))) for r in ids] == ['My Stations', 'Recently Played', 'Radio Browser'], 'rp_row_text')
    expect([m.read_cstr(m.call(PSYMS['rp_row_icon'], a0=r, count=100000)) for r in ids] == ['pod_ic_rd_stations', 'pod_ic_recent', 'pod_ic_rd_browser'], 'rp_row_icon')
    m.put_text(RECENT, '#EXTM3U\n#EXTINF:-1,Rec One\nhttp://rec.example/1\n')
    n = m.call(PSYMS['rp_menu_rows'], a0=0, a1=rows_buf, count=4000000)
    ids = list(struct.unpack(f'<{n}i', bytes(m.u.mem_read(rows_buf, 4 * n))))
    expect(ids == [0, 1, 2, 3], f'root menu with recent: Now Playing first ({ids})')
    n = m.call(PSYMS['rp_menu_rows'], a0=1, a1=rows_buf, count=4000000)
    ids = list(struct.unpack(f'<{n}i', bytes(m.u.mem_read(rows_buf, 4 * n))))
    expect(ids == [4, 5, 6] and [u8(m.read_cstr(m.call(PSYMS['rp_row_text'], a0=r, count=100000))) for r in ids] == ['Top Stations', 'By Country', 'By Genre'], f'directory menu ({ids})')
    # rp_pick_sort and rp_ranks
    cl = new_list(m, COUNTRIES_CSV, 2)
    m.call(PSYMS['rp_pick_sort'], a0=cl, count=4000000)
    n_c = m.s32(cl + 8)
    names = [m.read_cstr(m.word(cl) + m.word(cl + 16 + 4 * i)) for i in range(n_c)]
    expect(names == ['Austria', 'France', 'The Gambia', 'Germany'], f'rp_pick_sort sorts A-Z ignoring "The " ({names})')
    rk = m.malloc(16)
    m.call(PSYMS['rp_ranks'], a0=cl, a1=n_c, a2=rk, count=4000000)
    ranks = list(m.u.mem_read(rk, n_c))
    expect(ranks[0] < ranks[1] < ranks[2] == ranks[3], f'rp_ranks files The Gambia under G with Germany ({ranks})')
    # rp_err_text
    for code, want in ((E['WIFI'], 'No Wi-Fi'), (E['CLOCK'], 'Set the date first'), (E['EMPTY'], 'No stations'), (E['FAIL'], 'Directory unavailable. Tap to try again.')):
        got = u8(m.read_cstr(m.call(PSYMS['rp_err_text'], a0=code, count=100000)))
        expect(got == want, f'rp_err_text({code}) == {want!r} (got {got!r})')
    # rp_path
    pbuf = m.malloc(256)
    for r, want_k, want_p in ((4, 1, PATH_TOP), (5, 2, '/csv/countries?order=name&hidebroken=true'), (6, 3, '/csv/tags?order=stationcount&reverse=true&limit=60')):
        stack(m, pbuf, 256)
        k = m.call(PSYMS['rp_path'], a0=r, a1=0, a2=0, a3=0, count=200000)
        expect(k == want_k and m.read_cstr(pbuf) == want_p, f'rp_path({r}): ({k}, {m.read_cstr(pbuf)!r})')
    stack(m, pbuf, 256)
    k = m.call(PSYMS['rp_path'], a0=0, a1=cl, a2=0, a3=0, count=400000)
    expect(k == 1 and m.read_cstr(pbuf) == f'/csv/stations/bycountrycodeexact/AT?{QUERY}', f'rp_path country: {m.read_cstr(pbuf)!r}')
    gl = new_list(m, 'name,stationcount\n"drum, bass",12\n', 3)
    stack(m, pbuf, 256)
    k = m.call(PSYMS['rp_path'], a0=0, a1=gl, a2=0, a3=1, count=400000)
    expect(k == 1 and m.read_cstr(pbuf) == f'/csv/stations/bytagexact/drum%2C%20bass?{QUERY}', f'rp_path genre: {m.read_cstr(pbuf)!r}')
    # rp_url_host and rp_url_ok
    hbuf = m.malloc(128)
    for url, want in (('https://stream.example.com:8000/live', 'stream.example.com'), ('http://user:pw@radio.example:8000/x', 'radio.example'),
                      ('http://[2001:db8::1]:8000/live', '2001:db8::1'), ('http://', '')):
        ln = m.call(PSYMS['rp_url_host'], a0=m.buf(url), a1=hbuf, a2=128, count=200000)
        expect(ln == len(want) and m.read_cstr(hbuf) == want, f'rp_url_host({url!r}) == {want!r} ({ln}, {m.read_cstr(hbuf)!r})')
    for ok_u in ('http://a.example/s', 'https://stream.example.com:8000/live', 'http://[2001:db8::1]:8000/live'):
        expect(m.call(PSYMS['rp_url_ok'], a0=m.buf(ok_u), count=200000) == 1, f'rp_url_ok({ok_u!r}) == 1')
    for bad_u in ('ftp://x.example/', 'http://', 'http:///x', 'http://a b', 'http://:80', 'http://a.example/x|y', 'http://a.example/}', 'http://listener@/stream', 'http://[::1/x', 'http://[]/'):
        expect(m.call(PSYMS['rp_url_ok'], a0=m.buf(bad_u), count=200000) == 0, f'rp_url_ok({bad_u!r}) == 0')
    # rp_remove_one, rp_import, rp_clear_recent
    m.put_text(FAVS, FAV_TEXT)
    fl = new_list(m, FAV_TEXT, 0)
    r = m.call(PSYMS['rp_remove_one'], a0=fl, a1=1, count=40000000)
    expect(r == 1 and b'Fav Two' not in m.fs[FAVS] and toasts(m) == ['Removed from My Stations'], f'rp_remove_one ({r}, {toasts(m)})')
    m.put_text(RADIO_DIR + '/jazz.m3u', '#EXTM3U\n#EXTINF:-1,Jazz One\nhttp://jazz.example/1\n')
    r = m.call(PSYMS['rp_import'], count=80000000)
    expect(r == 1 and b'Jazz One' in m.fs[FAVS] and toasts(m) == ['Added 1 station'], f'rp_import ({r}, {toasts(m)})')
    r = m.call(PSYMS['rp_import'], count=80000000)
    expect(r == 0 and toasts(m) == ['No new stations'], f'rp_import dup ({r}, {toasts(m)})')
    m.put_text(RECENT, '#EXTM3U\n#EXTINF:-1,Rec One\nhttp://rec.example/1\n')
    r = m.call(PSYMS['rp_clear_recent'], count=40000000)
    expect(r == 1 and m.fs[RECENT] == b'#EXTM3U\n' and toasts(m) == ['Cleared Recently Played'], f'rp_clear_recent ({r}, {toasts(m)})')
    # rp_art_card
    m = page_machine()
    px_buf = m.malloc(48 * 48 * 4)
    m.call(PSYMS['rp_art_card'], a0=m.window, a1=px_buf, a2=48, count=40000000)
    px = struct.unpack(f'<{48 * 48}I', bytes(m.u.mem_read(px_buf, 48 * 48 * 4)))
    expect(px[0] == 0xff2b2b2b and px[24 * 48 + 24] != 0xff2b2b2b, f'rp_art_card draws grey card with glyph ({px[0]:#x}, {px[24 * 48 + 24]:#x})')
    # rd_fav_move (patch/radio.c)
    m = machine(); m.put_text(FAVS, FAV_TEXT)
    l = new_list(m, FAV_TEXT, 0)
    r = m.call(PSYMS['rd_fav_move'], a0=l, a1=0, a2=2, count=40000000)
    want = b'#EXTM3U\n#EXTINF:-1,Fav Two\nhttps://fav.example/2\n#EXTINF:-1,Fav Three\n#M1+:France\tAAC\t64\nhttp://fav.example/3\n#EXTINF:-1,Fav One\n#M1+:Germany\tMP3\t128\nhttp://fav.example/1\n'
    expect(r == 1 and m.fs[FAVS] == want, f'rd_fav_move moves row 0 to 2 keeping info lines ({r})')
    stale = FAV_TEXT.replace('Fav Two', 'Fav Zwei')
    m.put_text(FAVS, stale)
    r = m.call(PSYMS['rd_fav_move'], a0=l, a1=0, a2=2, count=40000000)
    expect(r & 0xffffffff == 0xffffffff and m.fs[FAVS] == stale.encode(), f'rd_fav_move stale file: -1, untouched ({r})')
    m.put_text(FAVS, FAV_TEXT); l = new_list(m, FAV_TEXT, 0)
    r = m.call(PSYMS['rd_fav_move'], a0=l, a1=1, a2=1, count=40000000)
    expect(r == 0 and m.fs[FAVS] == FAV_TEXT.encode(), 'rd_fav_move from == to: nothing')

def logo_tests(ctx):
    """10b. Station logos: the favicon in the CSV, the worker and the cache."""
    expect = ctx.expect
    m = machine()
    fav = m.malloc(256)
    expect(m.call(PSYMS['rd_favicon'], a0=m.buf('Germany\tMP3\t128\thttps://l.example/a.png'), a1=fav, a2=256, count=100000) == 1 and m.read_cstr(fav) == 'https://l.example/a.png', 'the favicon is the fourth field of the info')
    for info in ('Germany\tMP3\t128', 'Germany\tMP3\t128\t', 'a\tb\tc\tftp://x.example/a.ico', '\t\t\tfile:///etc/x', ''):
        expect(m.call(PSYMS['rd_favicon'], a0=m.buf(info), a1=fav, a2=256, count=100000) == 0 and m.read_cstr(fav) == '', f'no favicon in {info!r}')
    header = 'name,url,url_resolved,favicon,country,codec,bitrate\n'
    csv = header + 'A,http://a.example/s,,https://l.example/a.png,DE,MP3,128\nB,http://b.example/s,,ftp://l.example/b.ico,DE,MP3,128\nC,http://c.example/s,,' + 'http://x/' + 'y' * 300 + ',DE,MP3,128\nD,http://d.example/s,,,DE,MP3,128\n'
    l = new_list(m, csv, 1)
    buf = m.word(l); info = lambda i: m.read_cstr(buf + m.word(l + 16 + 8 * MAXL + 4 * i))
    expect([info(i) for i in range(4)] == ['DE\tMP3\t128\thttps://l.example/a.png', 'DE\tMP3\t128\t', 'DE\tMP3\t128\t', 'DE\tMP3\t128\t'], 'the CSV: only an http(s) address of at most 200 bytes is kept')
    # it survives a favourite
    m.fs.pop(FAVS, None)
    m.call(PSYMS['rd_fav_toggle'], a0=l, a1=0, count=40000000)
    expect(b'#M1+:DE\tMP3\t128\thttps://l.example/a.png\n' in m.fs[FAVS], 'a favourite keeps its logo address in its #M1+: line')
    out = new_list(m)
    m.call(PSYMS['rd_favs_read'], a0=out, a1=0, count=40000000)
    expect(m.read_cstr(m.word(out) + m.word(out + 16 + 8 * MAXL)) == 'DE\tMP3\t128\thttps://l.example/a.png', 'and reads it back')
    # the cache's states
    h = m.call(PSYMS['rd_logo_hash'], a0=m.buf('https://l.example/a.png'), count=100000)
    path = m.malloc(64)
    expect(m.call(PSYMS['rd_logo_file'], a0=h, a1=path, a2=64, count=100000) == 0 and m.read_cstr(path) == f'{RADIO_DIR}/.logos/{h:08x}.jpg', 'not tried: 0, the file is under Radio/.logos')
    m.put(f'{RADIO_DIR}/.logos/{h:08x}.no', b'')
    expect(m.call(PSYMS['rd_logo_file'], a0=h, a1=path, a2=64, count=100000) == 0xffffffff, 'a .no file: -1')
    m.put(f'{RADIO_DIR}/.logos/{h:08x}.jpg', b'x')
    expect(m.call(PSYMS['rd_logo_file'], a0=h, a1=path, a2=64, count=100000) == 1, 'a made logo: 1')
    # the worker
    url = 'https://l.example/b.png'
    h2 = m.call(PSYMS['rd_logo_hash'], a0=m.buf(url), count=100000)
    start = lambda m, u: m.call(PSYMS['rd_logo_start'], a0=m.buf(u), count=40000000)
    def run_logo(site, u=url, **kw):
        mm = machine()
        for k, v in kw.items(): setattr(mm, k, v)
        mm.curl_site = site
        r = start(mm, u)
        calls = list(mm.calls)
        if r: finish(mm)
        return mm, r, calls
    got = []
    mm, r, calls = run_logo(lambda u, o: (got.append(dict(o)), {'body': b'GIF89a......', 'ctype': 'image/gif'})[1])
    hh = h2
    expect(r == 1 and 'pthread_create' in [c[0] for c in calls], 'a logo job starts one worker')
    o = got[0]
    expect(o[10002] == url and o[10065] == CA and o[78] == 5 and o[13] == 10 and o[68] == 3 and o[181] == 3 and o[45] == 1 and o[99] == 1 and 64 not in o and 81 not in o and 20219 in o,
           'its request: the CA bundle, 5 s to connect, 10 s in all, 3 redirects limited to http(s), HTTP errors fail, verification on')
    mm.call(PSYMS['rd_logo_running'], count=100000)
    expect(f'{RADIO_DIR}/.logos/{hh:08x}.no' in mm.fs and f'{RADIO_DIR}/.logos/{hh:08x}.jpg' not in mm.fs and mm.call(PSYMS['rd_logo_file'], a0=hh, a1=path, a2=64, count=100000) == 0xffffffff
           and mm.call(PSYMS['rd_logo_running'], count=100000) == 0 and '/tmp/m1plus-logo.src' not in mm.fs, 'a GIF (or an ICO, an SVG, a page): not decodable here, a .no file, the source removed, the worker joined')
    mm, r, calls = run_logo(lambda u, o: {'code': 404, 'rc': 22})
    expect(f'{RADIO_DIR}/.logos/{hh:08x}.no' in mm.fs, 'an HTTP error: a .no file')
    mm, r, calls = run_logo(lambda u, o: {'rc': 6})
    expect(f'{RADIO_DIR}/.logos/{hh:08x}.no' not in mm.fs and mm.call(PSYMS['rd_logo_file'], a0=hh, a1=path, a2=64, count=100000) == 0xffffffff, 'a network failure: no file, but not tried again this session')
    big = b'\xff\xd8\xff' + bytes(300000)
    mm, r, calls = run_logo(lambda u, o: {'body': big, 'chunk': 65536})
    expect(f'{RADIO_DIR}/.logos/{hh:08x}.no' in mm.fs, 'a body over 256 KB is cut: a .no file')
    from PIL import Image
    import io
    b = io.BytesIO(); Image.new('RGB', (64, 64), (200, 30, 30)).save(b, 'JPEG')
    mm, r, calls = run_logo(lambda u, o: {'body': b.getvalue()})
    expect(f'{RADIO_DIR}/.logos/{hh:08x}.jpg' in mm.fs and f'{RADIO_DIR}/.logos/{hh:08x}.tmp' not in mm.fs and mm.call(PSYMS['rd_logo_file'], a0=hh, a1=path, a2=64, count=100000) == 1,
           'a JPEG: shrunk by the podcast cover code into <hash>.jpg (through a .tmp)')
    b = io.BytesIO(); Image.new('RGBA', (32, 32), (10, 200, 30, 255)).save(b, 'PNG')
    mm, r, calls = run_logo(lambda u, o: {'body': b.getvalue()})
    expect(f'{RADIO_DIR}/.logos/{hh:08x}.jpg' in mm.fs, 'a PNG: the same')
    # the guards
    for what, kw in (('no Wi-Fi', {'wifi': 0}), ('a clock never set', {'wall': 1_600_000_000}), ('the card not mounted', {'card_mounted': False})):
        mm, r, calls = run_logo(lambda u, o: {'body': b'x'}, **kw)
        expect(r == 0 and 'pthread_create' not in [c[0] for c in calls], f'{what}: no logo job')
    mm = machine(); mm.present.discard(CA)
    expect(start(mm, url) == 0, 'no CA bundle: no logo job')
    mm = machine(); mm.put(f'{RADIO_DIR}/.logos/{hh:08x}.no', b'')
    expect(start(mm, url) == 0 and start(mm, 'ftp://x.example/a.ico') == 0 and start(mm, '') == 0, 'a logo that is known to be missing, a bad address, none: nothing started')
    mm = machine(); mm.curl_site = lambda u, o: {'body': b'x'}
    expect(start(mm, url) == 1 and start(mm, 'https://l.example/c.png') == 0, 'one logo at a time')
    # a fresh card has no Radio/ (the card refuses files beneath a missing folder): the worker makes Radio/ and .logos/ itself
    mm = machine(); mm.dirs.discard(RADIO_DIR); mm.curl_site = lambda u, o: {'body': b.getvalue()}
    b = io.BytesIO(); Image.new('RGB', (64, 64), (200, 30, 30)).save(b, 'JPEG')
    start(mm, url); finish(mm); made = [c for c in mm.calls if c[0] == 'mkdir']; mm.call(PSYMS['rd_logo_running'], count=100000)
    expect(f'{RADIO_DIR}/.logos/{hh:08x}.jpg' in mm.fs and mm.call(PSYMS['rd_logo_file'], a0=hh, a1=path, a2=64, count=100000) == 1 and made == [('mkdir', RADIO_DIR), ('mkdir', f'{RADIO_DIR}/.logos')],
           'a fresh card without Radio/: the JPEG logo is cached all the same (Radio/ made before .logos/)')
    # a card that refuses the .no marker: no new download this session for any logo (not 16 and then again); cached ones still answer 1
    nopath = f'{RADIO_DIR}/.logos/{hh:08x}.no'
    mm, r, calls = run_logo(lambda u, o: {'code': 404, 'rc': 22}, fail={('open', nopath)})
    others = [0x1000 + i for i in range(20)]
    mm.put(f'{RADIO_DIR}/.logos/{0x77:08x}.jpg', b'x')
    expect(nopath not in mm.fs and mm.call(PSYMS['rd_logo_file'], a0=hh, a1=path, a2=64, count=100000) == 0xffffffff
           and all(mm.call(PSYMS['rd_logo_file'], a0=o_, a1=path, a2=64, count=100000) == 0xffffffff for o_ in others) and mm.call(PSYMS['rd_logo_file'], a0=0x77, a1=path, a2=64, count=100000) == 1,
           'the card refuses the marker: -1 for that logo and for 20 never-fetched others, a cached one is still 1')
    # the cache is bounded
    mm = machine()
    for i in range(401): mm.put(f'{RADIO_DIR}/.logos/{i:08x}.jpg', b'x')
    mm.curl_site = lambda u, o: {'body': b'GIF89a'}
    start(mm, url); finish(mm); mm.call(PSYMS['rd_logo_running'], count=100000)
    left = [p_ for p_ in mm.fs if p_.startswith(f'{RADIO_DIR}/.logos/')]
    expect(len(left) <= 1, f'past 400 files the folder is emptied before the next logo is kept ({len(left)} left)')
    # the directory fetch is not made to wait behind more than a transfer callback
    mm = machine(); mm.curl_site = lambda u, o: {'body': b'x'}
    start(mm, url)
    r = mm.call(PSYMS['rd_fetch'], a0=mm.buf(PATH_TOP), a1=1, count=40000000)
    expect(r == E['BUSY'], 'a directory fetch asked while a logo job runs: cancels it and answers busy (the page asks again)')
    finish(mm)
    r = mm.call(PSYMS['rd_fetch'], a0=mm.buf(PATH_TOP), a1=1, count=40000000)
    expect(r == 0, 'and starts once the logo worker has ended')
    # a logo job is not started while the directory fetch runs
    mm = machine(); mm.curl_site = lambda u, o: {'body': TOP_CSV.encode()}
    mm.call(PSYMS['rd_fetch'], a0=mm.buf(PATH_TOP), a1=1, count=40000000)
    expect(start(mm, url) == 0, 'no logo job beside the directory fetch')

class EntryRM(RM):
    """RM with LVGL Now Playing entry points trapped (lvplay_open_radio, lvplay_open_page, lvh_player, home_ready)."""
    def __init__(self):
        super().__init__()
        self.radio_rc, self.page_rc, self.lvh_player_ret, self.ready = 0, 0, 0, 1
        for sym in ('lvplay_open_radio', 'lvplay_open_page', 'lvh_player', 'home_ready'):
            self.handlers[PSYMS[sym]] = sym

    def _hook(self, u, address, size, _):
        name = self.handlers.get(address, '')
        if name == 'lvplay_open_radio':
            self.calls.append(('lvplay_open_radio',))
            ret = self.radio_rc
        elif name == 'lvplay_open_page':
            self.calls.append(('lvplay_open_page', u.reg_read(UC_MIPS_REG_A0)))
            ret = self.page_rc
        elif name == 'lvh_player':
            self.calls.append(('lvh_player',))
            ret = self.lvh_player_ret
        elif name == 'home_ready':
            ret = self.ready
        else:
            return super()._hook(u, address, size, _)
        u.reg_write(UC_MIPS_REG_V0, ret & 0xffffffff); u.reg_write(UC_MIPS_REG_PC, u.reg_read(UC_MIPS_REG_RA))

def entry_machine(**kw):
    m = machine(EntryRM)
    for k, v in kw.items(): setattr(m, k, v)
    return m

INFO_CSV = ('name,url,url_resolved,favicon,country,codec,bitrate\nLogo FM,http://a.example/s,,https://l.example/a.png,Germany,MP3,128\n'
            'Bare FM,http://b.example/s,,,,,0\n')

def entry_tests(ctx):
    """12. Stock Now Playing entry hook (patch/radionp.c): rn_open, rn_open_if_active, rn_backtoplayer (hook 17), m1_open_now_playing, m1_on_player and Home Now Playing row."""
    expect = ctx.expect
    import pod_pages
    stock_calls = lambda m: [c for c in m.calls if c[0] == 'on_backtoplayer_onclick']
    lv_calls = lambda m: [c for c in m.calls if c[0] in ('lvplay_open_radio', 'lvplay_open_page')]

    # ---- rn_open(): !home_off() ? lvplay_open_radio() : -1
    m = entry_machine(radio_rc=0)
    expect(m.call(PSYMS['rn_open'], count=4000000) == 0 and lv_calls(m) == [('lvplay_open_radio',)], 'rn_open: calls lvplay_open_radio() and returns 0')
    m = entry_machine(radio_rc=-1)
    expect(m.call(PSYMS['rn_open'], count=4000000) == 0xffffffff and lv_calls(m) == [('lvplay_open_radio',)], 'rn_open: returns -1 when lvplay_open_radio() fails')
    for k in (KILL, KILL_DATA):
        m = entry_machine(radio_rc=0); m.fs[k] = b''
        expect(m.call(PSYMS['rn_open'], count=4000000) == 0xffffffff and not lv_calls(m), f'rn_open: kill switch {k} returns -1 without calling lvplay_open_radio')
    m = entry_machine(radio_rc=0, ready=0)
    expect(m.call(PSYMS['rn_open'], count=4000000) == 0xffffffff and not lv_calls(m), 'rn_open: home_ready()==0 (unready / crash fallback) returns -1 without calling lvplay_open_radio')

    # ---- rn_open_if_active(): rd_running() && rn_open() == 0
    m = entry_machine()
    expect(m.call(PSYMS['rn_open_if_active'], count=4000000) == 0 and not lv_calls(m), 'rn_open_if_active: no station -> 0, lvplay_open_radio not called')
    m = entry_machine(radio_rc=0); play(m)
    expect(m.call(PSYMS['rn_open_if_active'], count=4000000) == 1 and lv_calls(m) == [('lvplay_open_radio',)], 'rn_open_if_active: station connecting -> 1 via lvplay_open_radio')
    m = entry_machine(radio_rc=-1); play(m)
    expect(m.call(PSYMS['rn_open_if_active'], count=4000000) == 0 and lv_calls(m) == [('lvplay_open_radio',)], 'rn_open_if_active: lvplay_open_radio fails -> 0')
    for k in (KILL, KILL_DATA):
        m = entry_machine(radio_rc=0); play(m); m.fs[k] = b''
        expect(m.call(PSYMS['rn_open_if_active'], count=4000000) == 0 and not lv_calls(m), f'rn_open_if_active: kill switch {k} -> 0, lvplay_open_radio not called')
    m = entry_machine(radio_rc=0); play(m); poll(m); m.call(PSYMS['rd_stop'], count=40000000)
    expect(m.call(PSYMS['rn_open_if_active'], count=4000000) == 0 and not lv_calls(m), 'rn_open_if_active: stopped station -> 0')

    # ---- rn_backtoplayer (hook 17): radio -> lvplay_open_radio, active local -> lvplay_open_page(0), AirPlay/DLNA/home_off/idle/failure -> stock trampoline
    def add_local_track(m):
        m.play([m.record(title='Song', artist='Artist', path='/mnt/mmc/a.flac', name='a.flac')], 0)

    m = entry_machine()
    expect(m.call(PSYMS['rn_backtoplayer'], a0=0, a1=0, count=900000000) == 0 and len(stock_calls(m)) == 1 and not lv_calls(m),
           'rn_backtoplayer: no radio, no active track -> stock fallback')
    m = entry_machine(); play(m)
    expect(m.call(PSYMS['rn_backtoplayer'], a0=0, a1=0, count=900000000) == 0 and not stock_calls(m) and lv_calls(m) == [('lvplay_open_radio',)],
           'rn_backtoplayer: radio running -> lvplay_open_radio(), RET_OK, no stock')
    m = entry_machine(radio_rc=-1); play(m)
    m.call(PSYMS['rn_backtoplayer'], a0=0, a1=0, count=900000000)
    expect(len(stock_calls(m)) == 1 and lv_calls(m) == [('lvplay_open_radio',)], 'rn_backtoplayer: radio lvplay_open_radio fails (no local track) -> stock fallback')
    m = entry_machine(); add_local_track(m)
    expect(m.call(PSYMS['rn_backtoplayer'], a0=0, a1=0, count=900000000) == 0 and not stock_calls(m) and lv_calls(m) == [('lvplay_open_page', 0)],
           'rn_backtoplayer: active local track -> lvplay_open_page(0), RET_OK, no stock')
    m = entry_machine(page_rc=-1); add_local_track(m)
    m.call(PSYMS['rn_backtoplayer'], a0=0, a1=0, count=900000000)
    expect(len(stock_calls(m)) == 1 and lv_calls(m) == [('lvplay_open_page', 0)], 'rn_backtoplayer: lvplay_open_page(0) fails -> stock fallback')
    for label, pt in (('AirPlay', O['QP_STREAM_A']), ('DLNA', O['QP_STREAM_B']),
                      ('HiFi', O['QP_STREAM_C']), ('Tidal', O['QP_STREAM_D'])):
        m = entry_machine(); add_local_track(m); m.ptype = pt
        m.call(PSYMS['rn_backtoplayer'], a0=0, a1=0, count=900000000)
        expect(len(stock_calls(m)) == 1 and not lv_calls(m), f'rn_backtoplayer: {label} (play type {pt}) skips LVGL and runs stock')
    for k in (KILL, KILL_DATA):
        m = entry_machine(); add_local_track(m); m.fs[k] = b''
        m.call(PSYMS['rn_backtoplayer'], a0=0, a1=0, count=900000000)
        expect(len(stock_calls(m)) == 1 and not lv_calls(m), f'rn_backtoplayer: kill switch {k} with local track skips LVGL and runs stock')
        m = entry_machine(); play(m); m.fs[k] = b''
        m.call(PSYMS['rn_backtoplayer'], a0=0, a1=0, count=900000000)
        expect(len(stock_calls(m)) == 1 and not lv_calls(m), f'rn_backtoplayer: kill switch {k} with radio skips LVGL and runs stock')
    # crash-guard fallback (home_ready() == 0, e.g. H_OFF after BAD_NOTE): both local and radio go to stock
    m = entry_machine(ready=0); add_local_track(m)
    m.call(PSYMS['rn_backtoplayer'], a0=0, a1=0, count=900000000)
    expect(len(stock_calls(m)) == 1 and not lv_calls(m), 'rn_backtoplayer: home_ready()==0 with local track skips LVGL and runs stock')
    m = entry_machine(ready=0); play(m)
    m.call(PSYMS['rn_backtoplayer'], a0=0, a1=0, count=900000000)
    expect(len(stock_calls(m)) == 1 and not lv_calls(m), 'rn_backtoplayer: home_ready()==0 with radio skips LVGL and runs stock')
    # real home_boot with BAD_NOTE -> H_OFF (untrapped home_ready)
    m = entry_machine(); del m.handlers[PSYMS['home_ready']]
    m.fs['/mnt/data/m1plus-bad'] = b'1\n'
    m.call(PSYMS['home_boot'], a0=0x23000000, count=2000000)
    add_local_track(m); m.calls = []
    m.call(PSYMS['rn_backtoplayer'], a0=0, a1=0, count=900000000)
    expect(len(stock_calls(m)) == 1 and not lv_calls(m), 'rn_backtoplayer: tripped crash guard (BAD_NOTE -> H_OFF) falls back to stock')

    # ---- m1_open_now_playing, m1_on_player, and Home menu Now Playing row
    for fn, kw in (('m1_open_now_playing', {}), ('m1_on_player', {'a0': 0, 'a1': 0})):
        m = entry_machine(); m.call(PSYMS[fn], count=900000000, **kw)
        expect(len(stock_calls(m)) == 1 and not lv_calls(m), f'{fn}: no station, stock Now Playing through the trampoline')
        m = entry_machine(); play(m); r = m.call(PSYMS[fn], count=900000000, **kw)
        expect(not stock_calls(m) and lv_calls(m) == [('lvplay_open_radio',)] and (fn != 'm1_on_player' or r == 0), f'{fn}: a station connecting -> lvplay_open_radio, no stock')
        m = entry_machine(); play(m); poll(m); m.call(PSYMS['rd_stop'], count=40000000); m.call(PSYMS[fn], count=900000000, **kw)
        expect(len(stock_calls(m)) == 1 and not lv_calls(m), f'{fn}: stopped after playing -> stock')
        m = entry_machine(radio_rc=-1); play(m); m.call(PSYMS[fn], count=900000000, **kw)
        expect(len(stock_calls(m)) == 1 and lv_calls(m) == [('lvplay_open_radio',)], f'{fn}: lvplay_open_radio fails -> stock Now Playing')
    # the Home menu's Now Playing row (patch/m1plus.c)
    page = next(p for p in pod_pages.PAGES if p.key == 'm1plus_menu')
    row = next(i for i, r in enumerate(page.rows) if r.action == pod_pages.ACT_PLAYER)
    m = entry_machine(); m.call(PSYMS['on_row'], a0=PSYMS['pod_rows_0'] + 12 * row, count=900000000)
    expect(len(stock_calls(m)) == 1 and not lv_calls(m), 'Home Now Playing row, no station (lvh_player=0): stock')
    m = entry_machine(); play(m); m.call(PSYMS['on_row'], a0=PSYMS['pod_rows_0'] + 12 * row, count=900000000)
    expect(not stock_calls(m) and lv_calls(m) == [('lvplay_open_radio',)], 'Home Now Playing row, a station plays (lvh_player=0): lvplay_open_radio')
    m = entry_machine(lvh_player_ret=1); m.call(PSYMS['on_row'], a0=PSYMS['pod_rows_0'] + 12 * row, count=900000000)
    expect(not stock_calls(m) and not lv_calls(m) and ('lvh_player',) in m.calls, 'Home Now Playing row: lvh_player handled it, no fallback')
    # the hook as built: pinned prologue, `j rn_backtoplayer; nop`, the word the trampoline resumes at is stock's, $gp restored
    A = pod.BACKTOPLAYER
    stock = open(os.path.join(paths.find_stock() or os.path.join(os.path.dirname(WORK), 'stock'), 'rootfs', pod.DEMO), 'rb').read()
    built = built_demo_bytes()
    w = lambda b, a: struct.unpack_from('<I', b, pod.fileoff(b, a))[0]
    expect(A == 0x4cd82c and pod.BACKTOPLAYER_PROLOGUE == (0x3c1c0054, 0x279cad24, 0x0399e021) and tuple(w(stock, A + 4 * i) for i in range(3)) == pod.BACKTOPLAYER_PROLOGUE,
           'stock has the three PIC prologue words the hook pins (on_backtoplayer_onclick)')
    expect(0x540000 - 0x52dc + A == pod.GP, 'the prologue computes $gp = 0xa08550')
    expect((w(built, A), w(built, A + 4), w(built, A + 8)) == (pod.j(PSYMS['rn_backtoplayer']), 0, pod.BACKTOPLAYER_PROLOGUE[2]) and w(built, A + 12) == w(stock, A + 12) == 0x27bdffd0,
           'the built demo has `j rn_backtoplayer; nop` over the first two prologue words and stock\'s addiu sp at the resume point')
    expect(MANIFEST['hook_backtoplayer'] == {'addr': A, 'target': PSYMS['rn_backtoplayer']}, 'the manifest records the hook')
    t = struct.unpack_from('<4I', open(os.path.join(BUILD, 'patch.bin'), 'rb').read(), PSYMS['stock_backtoplayer_trampoline'] - pod.BASE)
    expect(t == (0x3c1c0000 | pod.GP >> 16, 0x379c0000 | pod.GP & 0xffff, pod.j(A + 12), 0), 'the trampoline restores $gp and resumes stock at the 4th instruction')
    expect(any(a == 0x4cd838 for a, *_ in pod.RADIO_PINS), 'the resume word is pinned')

def nowifi_tests(ctx):
    """12. No Wi-Fi: every way a station starts says so at once (the Nowifi event), nothing connects, and the next start after Wi-Fi is back works."""
    expect = ctx.expect
    started = lambda m: [c for c in m.proc if c[0] == 'start']
    # ---- a tap / Retry (rd_play) from Idle: Error "No Wi-Fi", no attempt, local music untouched
    m = machine(); m.wifi = -1
    l, r = play(m)
    names = [c[0] for c in m.after]
    expect(r == 0 and state(m) == ST['ERROR'] and error(m) == 'No Wi-Fi' and not started(m) and 'stop_player' not in names and 'timer_add' not in names and 'mclStop' not in [c[0] for c in m.proc]
           and m.call(PSYMS['rd_running']) == 0, f'Idle, Wi-Fi off: Error "No Wi-Fi" at once, no start, no timer, stock\'s player left alone ({r}, {state(m)}, {names})')
    expect(m.s32(m.call(PSYMS['rd_list']) + 8) >= 1 and m.call(PSYMS['rd_at']) == 0, 'the list and the position are kept, so Retry has a station')
    m.wifi = 4; m.proc = []
    r = m.call(PSYMS['rd_play'], a0=m.call(PSYMS['rd_list']), a1=0, count=40000000)
    expect(r == 1 and state(m) == ST['CONNECTING'] and starts(m) == ['http://one.example/a'], 'Wi-Fi back: the same Retry connects (nobody is stuck in Error)')
    # Wi-Fi level 0 is "no connection" too
    m = machine(); m.wifi = 0
    l, r = play(m)
    expect(state(m) == ST['ERROR'] and error(m) == 'No Wi-Fi' and not started(m), 'get_wifisignal 0: no connection either')
    # ---- from Playing / Connecting: a tap on another station without Wi-Fi stops the stream and says so
    for how in ('up', 'play'):
        m = machine(); (up if how == 'up' else play)(m); m.proc = []; m.wifi = -1
        l, r = play(m, STATIONS, 1)
        expect(state(m) == ST['ERROR'] and error(m) == 'No Wi-Fi' and not started(m) and stops(m) == 1 and m.call(PSYMS['rd_running']) == 0, f'a station started from {how} without Wi-Fi: the stream is stopped, Error "No Wi-Fi"')
        expect(m.call(PSYMS['rd_at']) == 1, 'and the tapped station is the one a Retry plays')
    # ---- from Stopped / Error
    m = machine(); up(m); m.call(PSYMS['rd_stop'], count=4000000); m.wifi = -1; m.proc = []
    play(m)
    expect(state(m) == ST['ERROR'] and error(m) == 'No Wi-Fi' and not started(m), 'from Stopped')
    play(m)
    expect(state(m) == ST['ERROR'] and error(m) == 'No Wi-Fi' and not started(m) and stops(m) == 0, 'from Error: again, the same words')
    # ---- Resume of a paused station without Wi-Fi
    m = machine(); up(m); m.ps = 3; poll(m)
    expect(state(m) == ST['PAUSED'], 'a paused station')
    m.wifi = -1; m.proc = []; m.calls = []
    m.call(PSYMS['rd_resume'], count=4000000)
    expect(state(m) == ST['ERROR'] and error(m) == 'No Wi-Fi' and stops(m) == 1 and ('mclSetResume',) not in m.proc, 'Resume without Wi-Fi: stopped, Error "No Wi-Fi", stock\'s resume not sent')
    m = machine(); up(m); m.ps = 3; poll(m); m.proc = []
    m.call(PSYMS['rd_resume'], count=4000000)
    expect(state(m) == ST['PAUSED'] and m.proc == [('mclSetResume',)], 'Resume with Wi-Fi: stock\'s resume')
    m = machine(); up(m); m.proc = []
    m.call(PSYMS['rd_resume'], count=4000000)
    expect(state(m) == ST['PLAYING'] and not m.proc, 'Resume while playing: nothing')
    # ---- an output change (Reroute, Reroute paused) without Wi-Fi
    for a0, what in ((0, 'Reroute'), (1, 'Reroute paused')):
        for mk in (up, play):
            m = machine(); mk(m)
            m.call(PSYMS['rd_save_stop'], count=4000000)
            m.setword(G_OUT, 1); m.wifi = -1; m.proc = []
            m.call(PSYMS['rd_save_start'], a0=a0, count=40000000)
            expect(state(m) == ST['ERROR'] and error(m) == 'No Wi-Fi' and not started(m), f'{what} without Wi-Fi ({mk.__name__}): Error "No Wi-Fi", no restart')
    m = machine(); up(m); m.ps = 3; poll(m); m.call(PSYMS['rd_save_stop'], count=4000000); m.wifi = -1; m.proc = []
    m.call(PSYMS['rd_save_start'], a0=1, count=40000000)
    expect(state(m) == ST['ERROR'] and error(m) == 'No Wi-Fi' and not started(m), 'Reroute paused from Paused without Wi-Fi: Error')
    # ---- the pages
    m = entry_machine(); m.wifi = -1
    l, r = play(m)
    m.call(PSYMS['rn_open'], count=40000000)
    calls = list(m.calls)
    expect(state(m) == ST['ERROR'] and error(m) == 'No Wi-Fi' and ('lvplay_open_radio',) in calls, 'Radio Now Playing opens on the error (its play button is the Retry)')

def retry_tests(ctx):
    """13. The directory tries again after a network failure; a tap on the failure asks again; our logo job yields and a podcast job is waited for 20 s."""
    expect = ctx.expect
    m = machine()
    def retry(rc, code, attempt): return m.call(PSYMS['rd_fetch_retry'], a0=rc & 0xffffffff, a1=code, a2=attempt, count=200000)
    grid = {(6, 0, 1): 1, (6, 0, 2): 2, (6, 0, 3): 0, (28, 0, 1): 1, (35, 0, 1): 1, (60, 0, 2): 2, (56, 0, 1): 1, (0, 503, 1): 1, (0, 500, 2): 2, (0, 503, 3): 0,
            (0, 404, 1): 0, (0, 400, 1): 0, (0, 200, 1): 0, (0, 301, 1): 0, (42, 0, 1): 0, (23, 0, 1): 0, (6, 0, 0): 0}
    bad = {k: (retry(*k), want) for k, want in grid.items() if retry(*k) != want}
    expect(not bad, f'retry rule (curl code, HTTP status, attempt) -> seconds: network, TLS and 5xx twice at 1 s and 2 s; 4xx, 3xx, 200, cancel (42, 23) and a third try never ({bad})')
    path = '/csv/stations/topvote/100?hidebroken=true'
    def run(site, cancel_on_sleep=None, log=False):
        m = machine()
        if log: m.present.add('/mnt/mmc/m1plus-log')
        r, sites = fetch(m, path, 1, site=site)
        if cancel_on_sleep: m.on_sleep = lambda n: cancel_on_sleep(m, n)
        finish(m)
        performs = [c for c in m.calls if c[0] == 'curl_perform']
        sleeps = [c[1] for c in m.calls if c[0] == 'sleep']
        inits = m.names().count('curl_easy_init'); cleans = m.names().count('curl_easy_cleanup')
        return m, performs, sleeps, inits, cleans
    m, p, sl, i, c = run(lambda url, o: {'rc': 6})
    l = new_list(m); r, err = take(m, l)
    expect(len(p) == 3 and sl == [1, 1, 1] and i == 3 and c == 3 and r == 0 and err == E['FAIL'], f'a network failure: three attempts, 1 s then 2 s apart, a fresh handle each, then a failure ({len(p)}, {sl}, {i}, {c}, {err})')
    n = [0]
    def flaky(url, o):
        n[0] += 1
        return {'rc': 28} if n[0] < 3 else {'body': TOP_CSV.encode()}
    m, p, sl, i, c = run(flaky)
    l = new_list(m); r, err = take(m, l)
    expect(len(p) == 3 and r == 1 and err == 0 and m.s32(l + 8) == 2, 'the third attempt answers: the stations are the list')
    n = [0]
    def once(url, o):
        n[0] += 1
        return {'rc': 35} if n[0] == 1 else {'body': TOP_CSV.encode()}
    m, p, sl, i, c = run(once)
    l = new_list(m); r, err = take(m, l)
    expect(len(p) == 2 and r == 1 and sum(sl) == 1, 'a failure then an answer: one more attempt after 1 s')
    for code in (404, 400, 410):
        m, p, sl, i, c = run(lambda url, o, k=code: {'code': k, 'body': b'x'})
        expect(len(p) == 1 and not sl, f'HTTP {code}: no retry')
    m, p, sl, i, c = run(lambda url, o: {'code': 503, 'body': b'busy'})
    l = new_list(m); r, err = take(m, l)
    expect(len(p) == 3 and r == 0 and err == E['FAIL'], 'HTTP 503 is tried three times, then a failure')
    n = [0]
    def late(url, o):
        n[0] += 1
        return {'code': 502, 'body': b'junk'} if n[0] == 1 else {'body': TOP_CSV.encode()}
    m, p, sl, i, c = run(late)
    l = new_list(m); r, err = take(m, l)
    got = [(m.read_cstr(m.word(l) + m.word(l + 16 + 4 * k))) for k in range(m.s32(l + 8))]
    expect(r == 1 and got == ['Alpha FM', 'Beta Radio'], f'a 502 body is not mixed into the answer of the next try ({got})')
    # the cancel: before the transfer (rc 42), and while the worker waits between tries
    m = machine(); r, sites = fetch(m, path, 1, site=lambda url, o: {'rc': 6})
    m.call(PSYMS['rd_fetch_cancel'], count=100000); finish(m)
    expect(len([c for c in m.calls if c[0] == 'curl_perform']) == 1 and not [c for c in m.calls if c[0] == 'sleep'], 'Back before the transfer ends: one attempt, no wait')
    m, p, sl, i, c = run(lambda url, o: {'rc': 6}, cancel_on_sleep=lambda mm, k: mm.nested(PSYMS['rd_fetch_cancel']))
    expect(len(p) == 1 and sl == [1], f'Back while the worker waits between tries: the wait ends and no further attempt ({len(p)}, {sl})')
    # the log line (opt-in file)
    m, p, sl, i, c = run(lambda url, o: {'rc': 28}, log=True)
    logged = m.fs.get('/mnt/mmc/m1plus.log', b'').decode('latin-1')
    expect('radio: directory' in logged and 'curl 28' in logged and 'attempts 3' in logged and path in logged, f'a failed fetch logs the final curl code, status and attempts when the log file exists ({logged!r})')
    m, p, sl, i, c = run(lambda url, o: {'rc': 28}, log=False)
    expect('/mnt/mmc/m1plus.log' not in m.fs, 'and nothing without it')
    m, p, sl, i, c = run(lambda url, o: {'body': TOP_CSV.encode()}, log=True)
    expect('/mnt/mmc/m1plus.log' not in m.fs, 'a good answer logs nothing')
    m = machine(); m.setword(PSYMS['pn'], 1)
    r, _ = fetch(m, path, 1)
    expect(r == E['PODBUSY'], 'rd_fetch: a podcast job in the way is RD_E_PODBUSY')
    DL = sibling('pcdl')
    m = machine(); m.setword(PSYMS['pn'] + DL.DBUSY, 1)   # an episode download runs, no job
    r, _ = fetch(m, path, 1)
    expect(r == E['OK'] and 'pthread_create' in m.names(), 'rd_fetch: a podcast download running alone (no job) does not refuse the fetch: it starts beside it')

def icy_tests(ctx):
    """21. ICY stream metadata (patch/icy.c, patch/icy.h, patch/radio.c, radionp.c, lvextra_pages.c, minibar.c):
    hciplayer's read-only tap (HTTP mp_msg + HTTPS av_opt_set), pins, parser edge cases, and end-to-end UI."""
    expect = ctx.expect
    import json, mod_player
    PEQ = sibling('peq')
    ICY_FILE, ICY_MAGIC, ICY_RAW = '/tmp/m1plus-icy', b'M1IC001\0', 512
    REC_LEN = 16 + ICY_RAW + 8
    MP_MSG, AV_OPT_SET = 0x44661c, 0x6f9dc0

    # ---- 1. hciplayer binary pins and patches
    stock = open(os.path.join(paths.find_stock(paths.ZIP), 'rootfs', mod_player.REL), 'rb').read()
    built = open(os.path.join(WORK, 'rootfs', mod_player.REL), 'rb').read()
    w = mod_player.word
    manifest = json.load(open(os.path.join(WORK, 'playerbuild', 'manifest.json')))
    for addr, old, name in mod_player.ICY_CALLS:
        fn = manifest['symbols'][name]
        expect(w(stock, addr) == old and w(built, addr) == (0x0c000000 | fn >> 2),
               f'{name} at {addr:#x}: stock {old:#010x} -> jal {fn:#x}')
    pinned = {a for a, _, _ in mod_player.PINS}
    expect({0x4bf620, 0x4bfb7c, 0x4bfb84, 0x44661c, 0x503790, 0x503798, 0x5037a0, 0x6f9dc0} <= pinned,
           'both ICY call sites, their delay slots and both stock prologues are pinned')
    for at, what in ((mod_player.ICY_MP_CALL, 'MPlayer ICY call'), (mod_player.ICY_FF_CALL, 'FFmpeg ICY call'),
                     (0x4bfb84, 'MPlayer delay slot'), (0x5037a0, 'FFmpeg delay slot'),
                     (0x8a8c64, 'ICY Info string'), (0x8b4580, 'icy_metadata_packet string')):
        bad = bytearray(stock); bad[pod.fileoff(bad, at)] ^= 1
        keep = mod_player.PLAYER_SHA
        mod_player.PLAYER_SHA = pod.sha(bytes(bad))
        try:
            mod_player.check_stock(bytes(bad)); refused = False
        except ValueError: refused = True
        finally: mod_player.PLAYER_SHA = keep
        expect(refused, f'{what} ({at:#x}) changed: check_stock refuses it')

    # ---- 2. hciplayer tap under Unicorn (both HTTP and HTTPS hooks)
    class IcyPlayer(PEQ.Player):
        def __init__(self, files=None):
            super().__init__(files)
            self.ih, self.stock_calls, self.av_ret = {}, [], 0
            # trap stock mp_msg and av_opt_set so we verify forwarding and return value without running stock body
            for addr, tag in ((MP_MSG, 'mp_msg'), (AV_OPT_SET, 'av_opt_set')):
                self.traps[addr] = tag
                self.u.hook_add(UC_HOOK_CODE, self._trap, begin=addr, end=addr)

        def _trap(self, u, address, size, user):
            name = self.traps[address]
            a0, a1, a2, a3 = (u.reg_read(r) for r in (UC_MIPS_REG_A0, UC_MIPS_REG_A1, UC_MIPS_REG_A2, UC_MIPS_REG_A3))
            ret = None
            if name == 'mp_msg':
                self.stock_calls.append(('mp_msg', a0, a1, self.read_cstr(a2), self.read_cstr(a3) if a3 else None))
                ret = 0
            elif name == 'av_opt_set':
                self.stock_calls.append(('av_opt_set', a0, self.read_cstr(a1), self.read_cstr(a2) if a2 else None, a3))
                ret = self.av_ret
            elif name == 'fopen' and self.read_cstr(a0).decode() == ICY_FILE:
                if ICY_FILE in self.files:
                    ret = self.malloc(4); self.ih[ret] = 0
                else: ret = 0
            elif name in ('fread', 'fseek', 'fwrite', 'fclose') and (a3 if name in ('fread', 'fwrite') else a0) in self.ih:
                h = a3 if name in ('fread', 'fwrite') else a0
                data = self.files[ICY_FILE]
                if name == 'fread':
                    chunk = bytes(data[self.ih[h]:self.ih[h] + a1 * a2])
                    if chunk: u.mem_write(a0, chunk)
                    self.ih[h] += len(chunk); ret = len(chunk) // a1
                elif name == 'fseek':
                    assert a2 == 0; self.ih[h] = a1; ret = 0
                elif name == 'fwrite':
                    chunk = bytes(u.mem_read(a0, a1 * a2)); pos = self.ih[h]
                    self.files[ICY_FILE] = data = bytearray(data).ljust(pos, b'\0'); data[pos:pos + len(chunk)] = chunk
                    self.ih[h] = pos + len(chunk); ret = len(chunk) // a1
                else:
                    self.ih.pop(h); ret = 0
            if ret is None: return super()._trap(u, address, size, user)
            u.reg_write(UC_MIPS_REG_V0, ret & 0xffffffff)
            u.reg_write(UC_MIPS_REG_PC, u.reg_read(UC_MIPS_REG_RA))

    def unpack_icy(raw):
        assert len(raw) == REC_LEN, len(raw)
        magic, seq, gen, body, seq_end, _ = struct.unpack(f'<8sii{ICY_RAW}sii', raw)
        return magic, seq, gen, body.split(b'\0', 1)[0], seq_end

    def mark_bytes(gen=7, seq=0, raw=b'', magic=ICY_MAGIC, seq_end=None):
        se = seq if seq_end is None else seq_end
        return struct.pack(f'<8sii{ICY_RAW}sii', magic, seq, gen, raw[:ICY_RAW - 1], se, 0)

    mp_fn, ff_fn = manifest['symbols']['icy_mplayer_msg'], manifest['symbols']['icy_av_opt_set']
    # no mark: nothing written, stock still runs and returns its value
    p = IcyPlayer(); p.av_ret = -22
    fmt, kname, pkt = p.cstr(b'\nICY Info: %s\n'), p.cstr(b'icy_metadata_packet'), p.cstr(b"StreamTitle='A - B';")
    p.call(mp_fn, 5, 4, fmt, pkt)
    r = p.call(ff_fn, 0x1234, kname, pkt, 0)
    expect(ICY_FILE not in p.files and r == -22 and len(p.stock_calls) == 2
           and p.stock_calls[0] == ('mp_msg', 5, 4, b'\nICY Info: %s\n', b"StreamTitle='A - B';")
           and p.stock_calls[1] == ('av_opt_set', 0x1234, b'icy_metadata_packet', b"StreamTitle='A - B';", 0),
           'no mark: nothing written, both hooks forward exact args and return value to stock')
    # bad magic and kill switch: neither writes
    p = IcyPlayer({ICY_FILE: bytearray(mark_bytes(magic=b'BADMAG0\0'))})
    p.call(mp_fn, 5, 4, p.cstr(b'\nICY Info: %s\n'), p.cstr(b"StreamTitle='X - Y';"))
    expect(unpack_icy(bytes(p.files[ICY_FILE]))[1] == 0, 'bad magic: nothing written')
    p = IcyPlayer({ICY_FILE: bytearray(mark_bytes(gen=3)), KILL: b''})
    p.call(ff_fn, 0x10, p.cstr(b'icy_metadata_packet'), p.cstr(b"StreamTitle='X - Y';"), 0)
    expect(unpack_icy(bytes(p.files[ICY_FILE]))[1] == 0, 'kill switch: nothing written')
    # valid mark: HTTP writes seq 1, HTTPS bumps seq 2 preserving gen; oversized packet truncates cleanly
    p = IcyPlayer({ICY_FILE: bytearray(mark_bytes(gen=42))}); p.av_ret = 0
    p.call(mp_fn, 5, 4, p.cstr(b'\nICY Info: %s\n'), p.cstr(b"StreamTitle='Daft Punk - Instant Crush';"))
    expect(unpack_icy(bytes(p.files[ICY_FILE])) == (ICY_MAGIC, 1, 42, b"StreamTitle='Daft Punk - Instant Crush';", 1),
           'MPlayer HTTP hook publishes seq 1 with demo gen and seq == seq_end')
    p.call(ff_fn, 0x99, p.cstr(b'icy_metadata_packet'), p.cstr(b"StreamTitle='Air - La Femme d'Argent';"), 0)
    expect(unpack_icy(bytes(p.files[ICY_FILE])) == (ICY_MAGIC, 2, 42, b"StreamTitle='Air - La Femme d'Argent';", 2),
           'FFmpeg HTTPS hook bumps seq 2 and preserves gen')
    huge = b"StreamTitle='" + b'A' * 700 + b"';"
    p.call(ff_fn, 0x99, p.cstr(b'icy_metadata_packet'), p.cstr(huge), 0)
    magic, seq, gen, body, seq_end = unpack_icy(bytes(p.files[ICY_FILE]))
    expect(magic == ICY_MAGIC and seq == 3 and seq_end == 3 and gen == 42 and len(body) == ICY_RAW - 1,
           f'oversized packet truncates safely to {ICY_RAW - 1} bytes without corrupting seq_end')
    huge = b"StreamTitle='x" + '中'.encode() * 200 + b"';"
    p.call(ff_fn, 0x99, p.cstr(b'icy_metadata_packet'), p.cstr(huge), 0)
    body = unpack_icy(bytes(p.files[ICY_FILE]))[3]
    expect(len(body) == 14 + 3 * 165 and body.decode('utf-8').endswith('中'),
           f'oversized CJK packet truncates on a UTF-8 character boundary ({len(body)} bytes)')

    # ---- 3. Pure ICY parser (rd_icy_parse)
    m = machine()
    def parse(raw, station='', line_n=200):
        rb = m.buf(raw); sb = m.buf(station)
        lb, ab, tb = m.malloc(200), m.malloc(128), m.malloc(128)
        stack(m, ab, 128, tb, 128)
        rc = struct.unpack('<i', struct.pack('<I', m.call(PSYMS['rd_icy_parse'], a0=rb, a1=sb, a2=lb, a3=line_n)))[0]
        u8 = lambda a: m.read_cstr(a).encode('latin-1').decode('utf-8')
        return rc, u8(lb), u8(ab), u8(tb)

    expect(parse("StreamTitle='Daft Punk - Instant Crush';StreamUrl='http://x';") == (1, 'Daft Punk – Instant Crush', 'Daft Punk', 'Instant Crush'),
           'standard Artist - Title parsed and formatted with en-dash')
    expect(parse("StreamTitle='Queen - Don't Stop Me Now';StreamUrl='';") == (1, "Queen – Don't Stop Me Now", 'Queen', "Don't Stop Me Now"),
           'unescaped apostrophe inside title preserved')
    expect(parse("StreamTitle='Jean-Michel Jarre - Oxygène';") == (1, 'Jean-Michel Jarre – Oxygène', 'Jean-Michel Jarre', 'Oxygène'),
           'hyphenated artist name and UTF-8 preserved')
    expect(parse("StreamTitle='Radiohead – Paranoid Android';") == (1, 'Radiohead – Paranoid Android', 'Radiohead', 'Paranoid Android'),
           'en-dash separator splits Artist and Title')
    expect(parse("StreamTitle='Morning News Hour';") == (1, 'Morning News Hour', '', 'Morning News Hour'),
           'unsplit single title: artist empty, line == title')
    expect(parse("streamtitle='Björk - Joga';") == (1, 'Björk – Joga', 'Björk', 'Joga'),
           'StreamTitle key matched case-insensitively')
    expect(parse(b"StreamTitle='Caf\xe9 Del Mar - L\x92Amour';") == (1, 'Café Del Mar – L’Amour', 'Café Del Mar', 'L’Amour'),
           'invalid UTF-8 falls back to CP1252/Latin-1 -> UTF-8')
    zh = '中' * 42
    expect(parse("StreamTitle='" + '中' * 43 + " - Song';") == (1, zh + ' – Song', zh, 'Song'),
           'long CJK artist cut on a character boundary (artist and line stay valid UTF-8)')
    expect(parse("StreamTitle='" + '中' * 43 + " - Song';", line_n=20) == (1, '中' * 6, zh, 'Song'),
           'short line buffer cuts the joined line on a character boundary')
    expect(parse("StreamTitle='" + '中' * 80 + "';", line_n=200)[1] == '中' * 66,
           'unsplit long CJK title cut on a character boundary')
    cut = ("StreamTitle='x" + '中' * 82).encode()[:256]
    expect(parse(cut, line_n=200)[1] == 'x' + '中' * 66 and parse(cut)[3] == 'x' + '中' * 42,
           'stock HTTP 256-byte cut mid-character drops the partial tail, no CP1252 fallback')
    expect(parse(b"StreamTitle='Caf\xe9';") == (1, 'Café', '', 'Café'),
           'a lone Latin-1 byte at the end still falls back to CP1252')
    cut = ("StreamTitle='xy" + '中' * 80 + 'é').encode()[:256]
    expect(parse(cut)[1] == 'xy' + '中' * 65,
           'cut after the lead byte of a 2-byte character drops it when the prefix is UTF-8')
    for blank in ("StreamTitle='';", "StreamTitle='   ';", "StreamTitle='-';", "StreamTitle=' – ';", "StreamTitle='logo fm';"):
        expect(parse(blank, 'Logo FM') == (0, '', '', ''), f'blank/placeholder/station-name ({blank!r}) rejected -> 0')
    expect(parse("StreamUrl='http://x.example/';") == (-1, '', '', ''),
           'ICY packet without StreamTitle returns -1 so caller keeps current metadata')

    # ---- 4. End-to-end: boot cleanup, play mark, poll read, metadata accessors, Mini Bar, handover
    m = machine()
    m.fs[ICY_FILE] = b'stale'
    m.call(PSYMS['rd_icy_boot'])
    expect(ICY_FILE not in m.fs, 'rd_icy_boot unlinks a stale ICY mark')
    m = machine()
    lst = new_list(m, INFO_CSV, 1); m.call(PSYMS['rd_play'], a0=lst, a1=0, count=40000000)
    expect(ICY_FILE in m.fs and unpack_icy(m.fs[ICY_FILE])[:2] == (ICY_MAGIC, 0), 'rd_play writes fresh ICY mark (seq 0)')
    gen1 = unpack_icy(m.fs[ICY_FILE])[2]
    expect(gen1 >= 1, f'gen starts positive ({gen1})')
    mb_buf = m.malloc(200)
    def mb_line():
        m.call(PSYMS['mb_radio_line'], a0=mb_buf, a1=200)
        return m.read_cstr(mb_buf).encode('latin-1').decode('utf-8')
    head = lambda: m.read_cstr(m.call(PSYMS['rd_meta_head'], a0=m.buf('Logo FM'))).encode('latin-1').decode('utf-8')
    # packet arrives while Connecting: read by poll, hidden until Playing
    m.fs[ICY_FILE] = mark_bytes(gen=gen1, seq=1, raw=b"StreamTitle='Daft Punk - Instant Crush';")
    poll(m)
    expect((head(), mb_line()) == ('Logo FM', 'Connecting…'), f'while Connecting, the station name and Connecting… take precedence over ICY metadata ({(head(), mb_line())})')
    # transition to Playing -> metadata appears immediately in rd_meta_* and Mini Bar line
    m.clock += 2000; m.hs = 1; poll(m)
    expect((head(), mb_line()) == ('Instant Crush', 'Daft Punk'),
           f'Playing, split: Mini Bar/Lock Screen show the title on top and the artist under it, as a song ({(head(), mb_line())})')
    expect(cstr_of(m, 'rd_meta_title') == 'Instant Crush' and cstr_of(m, 'rd_meta_artist') == 'Daft Punk', 'rd_meta_title / rd_meta_artist report split metadata')
    # torn read and wrong gen are ignored
    m.fs[ICY_FILE] = mark_bytes(gen=gen1, seq=2, seq_end=1, raw=b"StreamTitle='Torn - Read';")
    poll(m)
    expect((cstr_of(m, 'rd_meta_title'), cstr_of(m, 'rd_meta_artist')) == ('Instant Crush', 'Daft Punk'), 'torn read (seq != seq_end) ignored')
    m.fs[ICY_FILE] = mark_bytes(gen=gen1 + 9, seq=2, raw=b"StreamTitle='Wrong - Gen';")
    poll(m)
    expect((cstr_of(m, 'rd_meta_title'), cstr_of(m, 'rd_meta_artist')) == ('Instant Crush', 'Daft Punk'), 'stale/wrong gen ignored')
    # StreamUrl-only packet keeps existing track
    m.fs[ICY_FILE] = mark_bytes(gen=gen1, seq=2, raw=b"StreamUrl='http://a.example/';")
    poll(m)
    expect((cstr_of(m, 'rd_meta_title'), cstr_of(m, 'rd_meta_artist')) == ('Instant Crush', 'Daft Punk'), 'StreamUrl-only packet keeps current track')
    # unsplit single title updates metadata accessors and Mini Bar line
    m.fs[ICY_FILE] = mark_bytes(gen=gen1, seq=3, raw=b"StreamTitle='Late Night Jazz';")
    poll(m)
    expect(cstr_of(m, 'rd_meta_title') == 'Late Night Jazz' and cstr_of(m, 'rd_meta_artist') == '',
           'unsplit metadata sets rd_meta_title and clears rd_meta_artist')
    expect((head(), mb_line()) == ('Logo FM', 'Late Night Jazz'),
           f'unsplit metadata keeps the station name on top with the text under it ({(head(), mb_line())})')
    # empty StreamTitle clears back to station name and "Live"
    m.fs[ICY_FILE] = mark_bytes(gen=gen1, seq=4, raw=b"StreamTitle='';")
    poll(m)
    expect((head(), mb_line()) == ('Logo FM', 'Live') and cstr_of(m, 'rd_meta_title') == '',
           'empty StreamTitle falls back to station name, Live, and clears rd_meta_title')
    # pause hides, resume restores; stop clears and unlinks ICY_FILE
    m.fs[ICY_FILE] = mark_bytes(gen=gen1, seq=5, raw=b"StreamTitle='Boards of Canada - Roygbiv';")
    poll(m)
    expect((cstr_of(m, 'rd_meta_title'), cstr_of(m, 'rd_meta_artist')) == ('Roygbiv', 'Boards of Canada'), 'new track shown')
    m.ps = 3; m.hs = 0; m.clock += 500; poll(m)
    expect((head(), mb_line()) == ('Logo FM', 'Paused') and ICY_FILE in m.fs, 'Paused shows the station name and Paused, keeps ICY mark')
    m.ps = 2; m.hs = 1; m.clock += 500; poll(m)
    expect((head(), mb_line()) == ('Roygbiv', 'Boards of Canada'), 'Resume restores track metadata')
    m.call(PSYMS['rd_stop'], count=40000000)
    expect(ICY_FILE not in m.fs and (head(), mb_line()) == ('Logo FM', 'Stopped') and cstr_of(m, 'rd_meta_title') == '', 'Stop clears metadata and unlinks ICY mark')
    # station switch bumps gen and ignores old gen; local handover clears and unlinks
    l2 = new_list(m, INFO_CSV, 1); m.call(PSYMS['rd_play'], a0=l2, a1=0, count=40000000)
    gen2 = unpack_icy(m.fs[ICY_FILE])[2]
    expect(gen2 > gen1, f'new play bumps gen ({gen1} -> {gen2})')
    m.clock += 2000; m.hs = 1; poll(m)
    m.call(PSYMS['rd_start_player'], count=40000000)
    expect(ICY_FILE not in m.fs, 'local playback handover unlinks ICY mark')

SECTIONS = [parsers_tests, table_tests, play_tests, poll_tests, stop_tests, reroute_tests, fetch_tests, card_tests, asset_tests, helpers_tests, logo_tests, entry_tests, nowifi_tests, retry_tests, icy_tests]
