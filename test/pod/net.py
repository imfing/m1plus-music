"""Connection reuse in patch/net.c (net_conn_t, net_conn_close, net_perform option reset) and across
the background workers (td_worker, sba_main, pcnet jobs/downloads, rd_logo_worker)."""
import json, struct
from harness import *   # noqa: F401,F403

CA = '/etc/m1plus-cacert.pem'
NET_FAIL, NET_NOFOLLOW, NET_HEAD, NET_HTTPS, NET_NODOWNGRADE, NET_FILETIME, NET_IDENTITY, NET_NOENCODING = (
    1, 2, 4, 8, 16, 32, 64, 128)


class NetMachine(Machine):
    """Machine that records every curl_easy_setopt call in order and can fail a chosen option."""

    def __init__(self):
        super().__init__()
        self.setopts = []        # [(handle, opt, val), ...]
        self.fail_opt = None     # opt number for curl_easy_setopt to refuse (returns 2)

    def _hook(self, u, address, size, user):
        if self.handlers.get(address) == 'curl_easy_setopt':
            a0, a1, a2 = (u.reg_read(r) for r in (UC_MIPS_REG_A0, UC_MIPS_REG_A1, UC_MIPS_REG_A2))
            val = (self.read_cstr(a2) if a2 else None) if a1 in (10002, 10007, 10018, 10036, 10065, 10102) else a2
            self.setopts.append((a0, a1, val))
            if self.fail_opt is not None and a1 == self.fail_opt:
                u.reg_write(UC_MIPS_REG_V0, 2)
                u.reg_write(UC_MIPS_REG_PC, u.reg_read(UC_MIPS_REG_RA))
                return
        return super()._hook(u, address, size, user)


def _pack_req(m, **kw):
    """Build a net_req_t (MIPS32 layout of patch/net.h) in scratch memory and return its address."""
    # Offsets (MIPS32, 8-byte aligned long long at end):
    # 0:conn 4:url 8:write 12:wdata 16:header 20:hdata 24:xfer 28:xdata 32:err 36:range 40:headers
    # 44:method 48:post_body 52:post_len 56:type 60:loc 64:type_size 68:loc_size 72:since
    # 76:redirs 80:connect_s 84:total_s 88:low_limit 92:low_time 96:flags
    # 100:h 104:rc 108:http 112:filetime [116:pad] 120:length (total 128)
    buf = m.alloc(128)
    fields = [
        kw.get('conn', 0), kw.get('url', 0), kw.get('write', 0), kw.get('wdata', 0),
        kw.get('header', 0), kw.get('hdata', 0), kw.get('xfer', 0), kw.get('xdata', 0),
        kw.get('err', 0), kw.get('range', 0), kw.get('headers', 0), kw.get('method', 0),
        kw.get('post_body', 0), kw.get('post_len', 0), kw.get('type', 0), kw.get('loc', 0),
        kw.get('type_size', 0), kw.get('loc_size', 0), kw.get('since', 0),
        kw.get('redirs', 0), kw.get('connect_s', 10), kw.get('total_s', 30),
        kw.get('low_limit', 0), kw.get('low_time', 0), kw.get('flags', 0),
    ]
    m.u.mem_write(buf, struct.pack('<25I', *(v & 0xffffffff for v in fields)))
    return buf


def _read_res(m, req):
    rc = m.s32(req + 104)
    http = m.s32(req + 108)
    ft = m.s32(req + 112)
    length = struct.unpack('<q', bytes(m.u.mem_read(req + 120, 8)))[0]
    return rc, http, ft, length


def reuse_reset_tests(ctx):
    """net_perform reuses net_conn_t, resets every mutable option in the right order, discards broken handles,
    and net_conn_close clears callback/error pointers before curl_easy_cleanup."""
    expect = ctx.expect
    m = NetMachine()
    # Dummy write callback: sbn_mem_write isn't needed; body is empty so write callback is never called,
    # just pass a non-zero symbol address as write/header/xfer callback pointers.
    cb_w = PSYMS['net_tls']
    cb_h = PSYMS['net_http_passing']
    cb_x = PSYMS['net_http_passing']
    conn = m.alloc(8)
    errbuf = m.alloc(160)
    slist = m.alloc(8)
    m.setword(slist, m.cstr('X-Test: 1'))
    m.setword(slist + 4, 0)

    seen = []
    m.curl_site = lambda url, o: (seen.append((url, dict(o))), {'code': 200, 'body': b'', 'length': 123, 'filetime': 1700000000})[1]

    # 0. One-shot (conn == NULL): creates and cleans up handle immediately
    r0 = _pack_req(m, url=m.cstr('https://a.example/one'), write=cb_w)
    m.call(PSYMS['net_perform'], a0=r0)
    inits0 = [c for c in m.calls if c[0] == 'curl_easy_init']
    cleans0 = [c for c in m.calls if c[0] == 'curl_easy_cleanup']
    expect(len(inits0) == 1 and len(cleans0) == 1 and len(m.curl) == 0,
           'one-shot request (conn == NULL) creates and frees its own handle')

    # 1. Persistent handle: first request turns on every optional flag and pointer
    m.calls.clear(); m.setopts.clear(); seen.clear()
    r1 = _pack_req(m, conn=conn, url=m.cstr('https://a.example/post'), write=cb_w, wdata=0x1111,
                   header=cb_h, hdata=0x2222, xfer=cb_x, xdata=0x3333, err=errbuf,
                   range=m.cstr('100-'), headers=slist, method=m.cstr('POST'),
                   post_body=m.cstr('a=1&b=2'), since=1799990000, redirs=4,
                   low_limit=512, low_time=15,
                   flags=NET_FAIL | NET_NOFOLLOW | NET_HEAD | NET_HTTPS | NET_FILETIME)
    m.call(PSYMS['net_perform'], a0=r1)
    h1 = m.word(conn)
    inits1 = [c for c in m.calls if c[0] == 'curl_easy_init']
    cleans1 = [c for c in m.calls if c[0] == 'curl_easy_cleanup']
    expect(h1 != 0 and len(inits1) == 1 and len(cleans1) == 0 and len(m.curl) == 1,
           'first request with conn creates and keeps one handle')

    # 2. Second request on the same conn: plain GET with none of the optional fields
    m.calls.clear(); m.setopts.clear()
    r2 = _pack_req(m, conn=conn, url=m.cstr('https://a.example/get'), write=cb_w, wdata=0x4444, redirs=5)
    m.call(PSYMS['net_perform'], a0=r2)
    h2 = m.word(conn)
    inits2 = [c for c in m.calls if c[0] == 'curl_easy_init']
    cleans2 = [c for c in m.calls if c[0] == 'curl_easy_cleanup']
    expect(h2 == h1 and len(inits2) == 0 and len(cleans2) == 0,
           'second request reuses the exact same handle without init or cleanup')
    o = seen[-1][1]
    expect(o[10002] == 'https://a.example/get' and o[10001] == 0x4444
           and o[10015] == 0 and o[60] == 0xffffffff and o[80] == 1 and o[44] == 0 and o[10036] is None
           and o[20079] == 0 and o[10029] == 0 and o[43] == 1 and o[20219] == 0 and o[10057] == 0
           and o[10010] == 0 and o[45] == 0 and o[19] == 0 and o[20] == 0 and o[69] == 0
           and o[33] == 0 and o[34] == 0 and o[10007] is None and o[10023] == 0
           and o[52] == 1 and o[68] == 5 and o[181] == 3 and o[182] == 3
           and o[99] == 1 and o[10065] == CA and o[10018].startswith('M1PlusMusic/')
           and 64 not in o and 81 not in o,
           f'every mutable option is reset to default on reuse while invariants stay set ({o})')
    # Critical libcurl ordering: POSTFIELDS(0) must precede HTTPGET(1) because POSTFIELDS sets HTTPREQ_POST even for NULL
    opts_seq = [(opt, val) for _, opt, val in m.setopts]
    pf_i = opts_seq.index((10015, 0))
    hg_i = opts_seq.index((80, 1))
    expect(pf_i < hg_i, f'CURLOPT_POSTFIELDS(NULL) precedes CURLOPT_HTTPGET(1L) ({pf_i} < {hg_i})')

    # 3. Method transitions on the same handle: DELETE -> POST -> HEAD -> GET
    m.calls.clear(); m.setopts.clear()
    r3 = _pack_req(m, conn=conn, url=m.cstr('https://a.example/del'), write=cb_w, method=m.cstr('DELETE'))
    m.call(PSYMS['net_perform'], a0=r3)
    o3 = seen[-1][1]
    expect(o3[10036] == 'DELETE' and o3[10015] == 0 and o3[80] == 1 and o3[44] == 0,
           'DELETE on reused handle sets CUSTOMREQUEST without POST body')

    m.setopts.clear()
    body_ptr = m.cstr('payload')
    r4 = _pack_req(m, conn=conn, url=m.cstr('https://a.example/p2'), write=cb_w, post_body=body_ptr)
    m.call(PSYMS['net_perform'], a0=r4)
    o4 = seen[-1][1]
    opts4 = [(opt, val) for _, opt, val in m.setopts]
    expect(o4[10015] == body_ptr and o4[60] == 7 and o4[10036] is None and o4[44] == 0
           and opts4.index((80, 1)) < opts4.index((10015, body_ptr)),
           'POST on reused handle sets POSTFIELDS after HTTPGET reset and clears CUSTOMREQUEST')

    m.setopts.clear()
    r5 = _pack_req(m, conn=conn, url=m.cstr('https://a.example/h'), write=cb_w, flags=NET_HEAD)
    m.call(PSYMS['net_perform'], a0=r5)
    o5 = seen[-1][1]
    opts5 = [(opt, val) for _, opt, val in m.setopts]
    expect(o5[44] == 1 and o5[10015] == 0 and opts5.index((80, 1)) < opts5.index((44, 1)),
           'HEAD on reused handle sets NOBODY=1 after HTTPGET reset')
    expect(m.word(conn) == h1 and not [c for c in m.calls if c[0] in ('curl_easy_init', 'curl_easy_cleanup')],
           'all method transitions keep the same single handle')

    # 4. Option refusal on a reused handle: nothing sent, stale info not leaked, broken handle discarded
    m.calls.clear()
    m.fail_opt = 10002   # refuse CURLOPT_URL
    r_bad = _pack_req(m, conn=conn, url=m.cstr('https://a.example/bad'), write=cb_w)
    m.call(PSYMS['net_perform'], a0=r_bad)
    m.fail_opt = None
    rc_b, http_b, ft_b, len_b = _read_res(m, r_bad)
    expect(rc_b == 2 and http_b == 0 and ft_b == -1 and len_b == -1
           and not [c for c in m.calls if c[0] == 'curl_perform']
           and m.word(conn) == 0 and len(m.curl) == 0,
           f'setopt failure aborts before perform, leaves empty result, and discards the handle ({rc_b}, {http_b}, {len_b})')

    # 5. Fresh handle after discard + net_conn_close clears error/progress pointers before cleanup
    m.calls.clear(); m.setopts.clear()
    r6 = _pack_req(m, conn=conn, url=m.cstr('https://a.example/ok'), write=cb_w, err=errbuf, xfer=cb_x, xdata=0x5555)
    m.call(PSYMS['net_perform'], a0=r6)
    h6 = m.word(conn)
    m.calls.clear(); m.setopts.clear()
    m.call(PSYMS['net_conn_close'], a0=conn)
    close_opts = [(opt, val) for _, opt, val in m.setopts]
    expect(h6 != 0 and m.word(conn) == 0 and len(m.curl) == 0
           and (10010, 0) in close_opts and (43, 1) in close_opts and (20219, 0) in close_opts
           and [c[0] for c in m.calls] == ['curl_easy_cleanup'],
           f'net_conn_close clears ERRORBUFFER/NOPROGRESS/XFERINFOFUNCTION before cleanup ({close_opts})')
    # Idempotent and NULL-safe
    m.calls.clear()
    m.call(PSYMS['net_conn_close'], a0=conn)
    m.call(PSYMS['net_conn_close'], a0=0)
    expect(not m.calls, 'net_conn_close on empty or NULL conn is a safe no-op')

    # 6. P2: transport errors and retryable server statuses (5xx/408/429) discard the handle so the next retry
    # drops libcurl's 60 s DNS cache; 4xx, user cancel (42) and write cap (23 on 200) keep it warm
    for label, reply, flags, want_drop in (
        ('connect failed (rc 7)', {'rc': 7, 'code': 0}, 0, True),
        ('DNS failed (rc 6)', {'rc': 6, 'code': 0}, 0, True),
        ('timeout (rc 28)', {'rc': 28, 'code': 0}, 0, True),
        ('TLS connect error (rc 35)', {'rc': 35, 'code': 0}, 0, True),
        ('recv reset (rc 56)', {'rc': 56, 'code': 0}, 0, True),
        ('partial file (rc 18)', {'rc': 18, 'code': 200}, 0, True),
        ('HTTP 503 without NET_FAIL', {'rc': 0, 'code': 503}, 0, True),
        ('HTTP 502 with NET_FAIL', {'rc': 22, 'code': 502}, NET_FAIL, True),
        ('HTTP 408 timeout', {'rc': 0, 'code': 408}, 0, True),
        ('HTTP 429 rate limit', {'rc': 22, 'code': 429}, NET_FAIL, True),
        ('HTTP 404 with NET_FAIL', {'rc': 22, 'code': 404}, NET_FAIL, False),
        ('HTTP 401 without NET_FAIL', {'rc': 0, 'code': 401}, 0, False),
        ('user cancel (rc 42)', {'rc': 42, 'code': 0}, 0, False),
        ('write cap on 200 (rc 23)', {'rc': 23, 'code': 200}, 0, False),
    ):
        # Prime a live handle first
        m.curl_site = lambda url, o: {'rc': 0, 'code': 200, 'body': b''}
        m.call(PSYMS['net_perform'], a0=_pack_req(m, conn=conn, url=m.cstr('https://a.example/warm'), write=cb_w))
        h_before = m.word(conn)
        m.calls.clear()
        m.curl_site = lambda url, o, rep=reply: dict(rep, body=b'')
        m.call(PSYMS['net_perform'], a0=_pack_req(m, conn=conn, url=m.cstr('https://a.example/err'), write=cb_w, flags=flags))
        h_after = m.word(conn)
        if want_drop:
            expect(h_before != 0 and h_after == 0 and len(m.curl) == 0
                   and [c[0] for c in m.calls if c[0] == 'curl_easy_cleanup'] == ['curl_easy_cleanup'],
                   f'{label}: persistent handle is discarded so next retry re-resolves DNS')
        else:
            expect(h_before != 0 and h_after == h_before and len(m.curl) == 1
                   and not [c for c in m.calls if c[0] == 'curl_easy_cleanup'],
                   f'{label}: persistent handle stays warm')
    m.call(PSYMS['net_conn_close'], a0=conn)


def worker_reuse_tests(ctx):
    """End-to-end verification that td_worker, sba_main, pcnet (jobs + downloads) and rd_logo_worker reuse handles."""
    expect = ctx.expect

    # 1. pcnet chart job: 1 chart + 25 covers -> 1 curl_easy_init, cleaned up at job end
    PCD = sibling('pcdiscover')
    m = PCD.machine(PCD.chart_site())
    r, th = PCD.start(m, 0)
    m.calls.clear()
    PCD.PCN.work(m, th)
    inits = [c for c in m.calls if c[0] == 'curl_easy_init']
    cleans = [c for c in m.calls if c[0] == 'curl_easy_cleanup']
    perfs = [c for c in m.calls if c[0] == 'curl_perform']
    expect(r == 0 and len(perfs) == 26 and len(inits) == 1 and len(cleans) == 1 and len(m.curl) == 0,
           f'pcnet chart job (26 requests): 1 handle created, reused across all 26, cleaned up at end ({len(perfs)}, {len(inits)}, {len(cleans)})')

    # 2. pcnet episode download worker: 2 queued episodes -> 1 curl_easy_init, cleaned up when worker exits
    DL = sibling('pcdl')
    m = DL.machine(site=lambda u, o: {'body': DL.DATA, 'ctype': 'audio/mpeg', 'length': len(DL.DATA)})
    r, th = DL.add(m); DL.add(m, 'b.mp3')
    m.calls.clear()
    calls = DL.work(m, th)
    inits = [c for c in calls if c[0] == 'curl_easy_init']
    cleans = [c for c in calls if c[0] == 'curl_easy_cleanup']
    perfs = [c for c in calls if c[0] == 'curl_perform']
    expect(r == 0 and len(perfs) == 2 and len(inits) == 1 and len(cleans) == 1 and len(m.curl) == 0,
           f'pcnet download worker (2 episodes): 1 handle reused, cleaned up at exit ({len(perfs)}, {len(inits)}, {len(cleans)})')

    # 3. Radio logo worker: consecutive rd_logo_start runs reuse 1 persistent handle; rd_logo_cancel cleans it up
    R = sibling('radio')
    m = R.machine()
    m.curl_site = lambda u, o: {'body': b'GIF89a......', 'ctype': 'image/gif'}
    inits_all = cleans_all = perfs_all = 0
    for u in ('https://l.example/1.png', 'https://l.example/2.png', 'https://l.example/3.png'):
        m.calls.clear()
        ok = m.call(PSYMS['rd_logo_start'], a0=m.buf(u), count=40000000)
        expect(ok == 1, f'rd_logo_start succeeded for {u}')
        R.finish(m)
        inits_all += len([c for c in m.calls if c[0] == 'curl_easy_init'])
        cleans_all += len([c for c in m.calls if c[0] == 'curl_easy_cleanup'])
        perfs_all += len([c for c in m.calls if c[0] == 'curl_perform'])
        m.call(PSYMS['rd_logo_running'], count=100000)
    expect(perfs_all == 3 and inits_all == 1 and cleans_all == 0 and len(m.curl) == 1,
           f'rd_logo_worker reuses 1 handle across 3 logo fetches ({perfs_all}, {inits_all}, {cleans_all})')
    m.calls.clear()
    m.call(PSYMS['rd_logo_cancel'], count=100000)
    expect(len([c for c in m.calls if c[0] == 'curl_easy_cleanup']) == 1 and len(m.curl) == 0,
           'rd_logo_cancel releases the persistent logo handle when idle')

    # 4. TIDAL td_worker: reuses 1 handle across GET runs, uses one-shot handle for POST mutations, closes on logout
    TD = sibling('tidal')
    m = TD.LVTD(signed_in=True)
    m.curl_site = lambda u, o: {'code': 200, 'body': json.dumps({'uuid': 'pl-new', 'title': 'Mix', 'totalNumberOfItems': 0, 'items': []}).encode()}
    inits_all = cleans_all = perfs_all = 0
    for step in range(2):
        m.thread = None; m.calls.clear()
        if step == 0:
            m.call(PSYMS['tda_sync'], count=TD.BIG)
        else:
            m.call(PSYMS['tda_fetch_playlist'], a0=m.cstr('pl-reuse'), count=TD.BIG)
        if m.thread:
            m.call(m.thread[0], a0=m.thread[1], count=TD.BIG)
        inits_all += len([c for c in m.calls if c[0] == 'curl_easy_init'])
        cleans_all += len([c for c in m.calls if c[0] == 'curl_easy_cleanup'])
        perfs_all += len([c for c in m.calls if c[0] == 'curl_perform'])
    expect(perfs_all >= 2 and inits_all == 1 and cleans_all == 0 and len(m.curl) == 1,
           f'td_worker reuses 1 handle across separate GET runs ({perfs_all}, {inits_all}, {cleans_all})')
    warm_h = next(iter(m.curl))
    # P1: POST playlist create uses its own one-shot handle (never reuses keep-alive connection) and preserves warm_h
    m.thread = None; m.calls.clear()
    m.call(PSYMS['tda_playlist_create'], a0=m.cstr('Mix'), a1=0, count=TD.BIG)
    if m.thread:
        m.call(m.thread[0], a0=m.thread[1], count=TD.BIG)
    p_inits = [c for c in m.calls if c[0] == 'curl_easy_init']
    p_cleans = [c for c in m.calls if c[0] == 'curl_easy_cleanup']
    expect(len(p_inits) == 1 and len(p_cleans) == 1 and list(m.curl) == [warm_h],
           f'TIDAL POST playlist create uses a fresh one-shot handle and keeps td_conn intact ({len(p_inits)}, {len(p_cleans)}, {list(m.curl)})')
    # Logout uses one-shot handle for POST /logout AND closes the persistent handle
    m.thread = None; m.calls.clear()
    m.call(PSYMS['tda_logout'], count=TD.BIG)
    if m.thread:
        m.call(m.thread[0], a0=m.thread[1], count=TD.BIG)
    expect(len([c for c in m.calls if c[0] == 'curl_easy_cleanup']) == 2 and len(m.curl) == 0,
           'td_worker uses one-shot handle for POST /logout and closes td_conn on logout')

    # 5. Subsonic sba_main: reuses 1 handle across GET runs; P1: scrobble uses one-shot handle and keeps sba_conn
    SA = sibling('sbapi')
    site = SA.Site(ping={'body': SA.ok_json()}, getAlbum={'body': SA.ok_json(album={'id': 'al1', 'song': []})},
                   scrobble={'body': SA.ok_json()})
    m = SA.machine(site=site)
    inits_all = cleans_all = perfs_all = 0
    r1, th1 = SA.ping_saved(m)
    m.calls.clear()
    SA.drain(m, th1)
    inits_all += len([c for c in m.calls if c[0] == 'curl_easy_init'])
    cleans_all += len([c for c in m.calls if c[0] == 'curl_easy_cleanup'])
    perfs_all += len([c for c in m.calls if c[0] == 'curl_perform'])
    r2, th2 = SA.ask(m, 'sba_fetch_album', 'al1')
    m.calls.clear()
    SA.drain(m, th2)
    inits_all += len([c for c in m.calls if c[0] == 'curl_easy_init'])
    cleans_all += len([c for c in m.calls if c[0] == 'curl_easy_cleanup'])
    perfs_all += len([c for c in m.calls if c[0] == 'curl_perform'])
    expect(r1 == 0 and r2 == 0 and perfs_all == 2 and inits_all == 1 and cleans_all == 0 and len(m.curl) == 1,
           f'sba_main reuses 1 handle across separate GET runs ({perfs_all}, {inits_all}, {cleans_all})')
    sb_warm_h = next(iter(m.curl))
    r3, th3 = SA.ask(m, 'sba_scrobble', 'tr1')
    m.calls.clear()
    SA.drain(m, th3)
    s_inits = [c for c in m.calls if c[0] == 'curl_easy_init']
    s_cleans = [c for c in m.calls if c[0] == 'curl_easy_cleanup']
    expect(r3 == 0 and len(s_inits) == 1 and len(s_cleans) == 1 and list(m.curl) == [sb_warm_h],
           f'Subsonic scrobble uses a fresh one-shot handle and keeps sba_conn intact ({len(s_inits)}, {len(s_cleans)}, {list(m.curl)})')


SECTIONS = [reuse_reset_tests, worker_reuse_tests]
