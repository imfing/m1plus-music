"""Podcasts Discover (patch/pcjson.c pj_chart, patch/pcnet.c "Charts", patch/podcasts.c "Discover", docs/modules/podcasts.md "Discover"): Apple's top 25 shows and top 25 episodes of the Podcast Region.
The extractor against Python's json module on the sample answers (test/data/discover, fetched 2026-11-05), the worker (the request for each region, the retries, the 404 / empty fall back to the United States, the held
answers, the artwork one by one, Cancel, the guards, the lookup in the chart's store), and the level: geometry against tools/pod_show.py discover_layout, the Shows | Episodes control, the grey line under the title,
the lazy fetch of each chart, a tap on a row (show or episode: the lookup, the preview, Back to the chart), Not available, every failure in the page's words, the magnifier, the navbar, the screen-off rule and the
strings in 13 languages. The compiled payload runs under Unicorn; the card is a dict of paths and libcurl is scripted."""
import json, os, random, re
from harness import *   # noqa: F401,F403  (test/patch.py initialises the harness before loading a module)

HERE = os.path.dirname(os.path.abspath(__file__))


SE, PCN = sibling('pcsearch'), sibling('pcnet')
PCP = PCN.PCP
import pcregion   # noqa: E402

PN = SE.PN
DATA = os.path.join(ROOT, 'test', 'data', 'discover')
CHART = 'https://rss.marketingtools.apple.com/api/v2/us/podcasts/top/25/'
LOOKUP, SDIR = SE.LOOKUP, SE.SDIR
REGION_FILE = pcregion.FILE
NAME, AUTHOR, ART = 80, 56, 320
ID = 16
REC = ID + NAME + AUTHOR + ART + ID   # (pj_chart_t: the episode's own id last)
REGION, SIZE = 0x30000000, 0x40000
SHOWS, EPISODES = open(os.path.join(DATA, 'top-shows-us-50.json'), 'rb').read(), open(os.path.join(DATA, 'top-episodes-us-50.json'), 'rb').read()
EP_LOOKUP_BODY = open(os.path.join(DATA, 'lookup-episodes-1611374685.json'), 'rb').read()
EP_ROW0 = '1000799787173'
LOOKUP_DAILY = open(os.path.join(DATA, 'lookup-1200361736.json'), 'rb').read()
FEED_DAILY = 'https://feeds.simplecast.com/Sl5CSM3S'
FEED_WSJ = PCN.feed_bytes('wsj-3items.xml')
NYT_OPINION = 1548604447


def oracle(raw, episodes):
    """[(id, name, author, art)] the documented way, by json.loads: the show's "id" (digits, a string), or for an episode the digits after /id in its url; "" for none; strings cut at their field's size."""
    out = []
    for r in json.loads(raw)['feed']['results']:
        if episodes:
            mm = re.search(r'/id(\d+)', r.get('url', ''))
            ident = mm.group(1) if mm and 0 < len(mm.group(1)) <= 15 and int(mm.group(1)) else ''
        else:
            ident = r['id'] if r.get('id', '').isdigit() and len(r['id']) <= 15 and int(r['id']) else ''
        name, art = cut(r.get('name', ''), NAME), r.get('artworkUrl100', '')
        art = art if len(art.encode('utf-8')) <= ART - 1 else ''
        if name: out.append((ident, name, cut(r.get('artistName', ''), AUTHOR), art))
    return out


class PJC:
    """pj_chart under Unicorn: the input ends at the end of a mapped region (an unmapped page follows), the output array too."""
    def __init__(self):
        self.m = Machine()
        for base in (REGION, REGION + 0x100000):
            self.m.u.mem_map(base, SIZE)

    def run(self, data, episodes=0, mx=50):
        m = self.m
        src = REGION + SIZE - len(data)
        m.u.mem_write(src, data)
        dst = REGION + 0x100000 + SIZE - mx * REC
        m.u.mem_write(dst, bytes([0xAA]) * (mx * REC))
        n = self.call(src, len(data), episodes, dst, mx)
        n = n - (1 << 32) if n >= 1 << 31 else n
        raw = bytes(m.u.mem_read(dst, mx * REC))
        res = []
        for i in range(max(n, 0)):
            r = raw[i * REC:(i + 1) * REC]
            f = lambda off, size: r[off:off + size].split(b'\0')[0].decode('utf-8')
            res.append((f(0, ID), f(ID, NAME), f(ID + NAME, AUTHOR), f(ID + NAME + AUTHOR, ART)))
        return n, res

    def call(self, src, n, episodes, dst, mx):
        m = self.m
        for i, v in enumerate((mx,)): m.setword(STACK + 16 + 4 * i, v)   # o32: the fifth argument is on the stack, above the callee's home space
        return m.call(PSYMS['pj_chart'], a0=src, a1=n, a2=episodes, a3=dst, count=1 << 40)


def doc(*objs, feed=True, tail=''):
    body = '"results":[%s]%s' % (','.join(objs), tail)
    return ('{"feed":{"title":"Top","country":"us",%s}}' % body if feed else '{%s}' % body).encode('utf-8')


def o(**kw): return json.dumps(kw, ensure_ascii=False)


def json_tests(ctx):
    """The two sample answers as json.loads has them; the show chart's id is a string of digits, the episode chart's is the show's in the url; escapes, cuts, missing members, nesting, truncation and fuzzing."""
    expect, P = ctx.expect, PJC()
    for raw, ep, label in ((SHOWS, 0, 'Top Shows'), (EPISODES, 1, 'Top Episodes')):
        want = oracle(raw, ep)
        n, res = P.run(raw, ep)
        expect(n == len(want) == 50 and res == want, f'{label} ({len(raw)} bytes): {n} rows, every id, name, author and artwork as json.loads has them')
        n3, res3 = P.run(raw, ep, 3)
        expect(n3 == 3 and res3 == want[:3], f'{label}: with room for three it keeps the first three')
    n, res = P.run(SHOWS, 0)
    expect(res[0] == ('1200361736', 'The Daily', 'The New York Times', res[0][3]) and res[0][3].endswith('/100x100bb.png') and res[1][1] == 'Pod Save America', 'the first show: The Daily, id 1200361736')
    n, res = P.run(EPISODES, 1)
    expect(res[0][0] == str(NYT_OPINION) and res[0][1] == 'The End of Trumpism' and res[0][2] == 'New York Times Opinion', 'the first episode: its title, its show as the grey line, the show\'s id from the url (not the episode\'s 13 digit one)')
    expect(all(r[0] for r in res) and len({r[0] for r in res}) > 10, 'every episode has a show id')
    # members and shapes
    n, res = P.run(doc(o(id='12', name='a', artistName='b', artworkUrl100='https://x/y.png', url='https://podcasts.apple.com/us/podcast/a/id99?i=5')))
    expect(res == [('12', 'a', 'b', 'https://x/y.png')], 'a show: the "id" string')
    n, res = P.run(doc(o(id='1000000000001', name='a', url='https://podcasts.apple.com/us/podcast/a/id99?i=5')), 1)
    expect(res == [('99', 'a', '', '')], 'an episode: the digits after /id in its url, not its own id')
    for text, want in (('12', '12'), ('4294967295', '4294967295'), ('6804845033', '6804845033'), ('123456789012345', '123456789012345'), ('1234567890123456', ''), ('99999999999999999999', ''), ('0', ''), ('000', ''),
                       ('-5', ''), ('12a', ''), ('', '')):
        n, res = P.run(doc(o(id=text, name='x')))
        expect(n == 1 and res[0][0] == want, f'show id {text!r} is {want!r} (ids pass 32 bits)')
    n, res = P.run(b'{"feed":{"results":[{"id":77,"name":"numeric"}]}}')
    expect(res == [('77', 'numeric', '', '')], 'an id given as a number')
    for url, want in (('https://podcasts.apple.com/us/podcast/x/id1?i=2', '1'), ('https://podcasts.apple.com/us/podcast/x/id', ''), ('https://podcasts.apple.com/us/podcast/x/idabc', ''), ('https://podcasts.apple.com/us/podcast/x', ''),
                      ('https://podcasts.apple.com/us/podcast/x/id6804845033?i=1000799877086', '6804845033'), ('https://podcasts.apple.com/us/podcast/x/id1234567890123456', ''), ('https://podcasts.apple.com/us/podcast/id5/id6?i=1', '5'), ('', '')):
        n, res = P.run(doc(o(name='e', url=url)), 1)
        expect(n == 1 and res[0][0] == want, f'episode url {url!r}: show id {want!r}')
    n, res = P.run(doc(o(id='1', name='a'), o(id='2'), o(id='3', name=''), o(id='4', name='d')))
    expect([r[1] for r in res] == ['a', 'd'], 'a row with no name is not kept')
    n, res = P.run(doc(o(id='1', name='first', artistName='A'), o(id='1', name='second')).replace(b'"first"', b'"first","name":"last"'))
    expect(res[0][1] == 'last', 'a member given twice: the last one')
    n, res = P.run(doc(o(id='1', name='n', genres=[{'name': 'Politics', 'url': 'https://itunes.apple.com/us/genre/id1324', 'genreId': '1324'}], kind='podcasts', url='https://itunes.apple.com/x')))
    expect(res == [('1', 'n', '', '')], 'nested members (genres with their own name and url) are not the row\'s')
    n, res = P.run(doc(o(id='1', name='n', artworkUrl100='https://x/' + 'y' * 310)))
    expect(res[0][3] == '', 'an artwork address that does not fit is none')
    n, res = P.run(doc(o(id='1', name='é' * 60, artistName='中' * 30)))
    expect(len(res[0][1].encode()) <= NAME - 1 and res[0][1] == 'é' * 39 and len(res[0][2].encode()) <= AUTHOR - 1 and res[0][2] == '中' * 18, 'names are cut on a character boundary')
    n, res = P.run(('{"feed":{"results":[{"id":"1","name":"Caf\\u00e9 \\ud83c\\udf99 \\u0026 \\"q\\""}]}}').encode())
    expect(res[0][1] == 'Café \U0001f399 & "q"', 'escapes: \\u, a surrogate pair, \\u0026 and \\"')
    n, res = P.run(b' \n{ "a" : 1 , "feed" : { "x" : [ 1, "]}" ], "results" : [ 1, "s", null, { "id":"7", "name" : "ok" } ] } , "b":3 } ')
    expect(res == [('7', 'ok', '', '')], 'white space, members before the feed, a feed with other members first, a results array of mixed values')
    n, res = P.run(b'{"results":[{"id":"1","name":"top level"}]}')
    expect(n == -1, 'results outside a feed object are not the chart')
    n, res = P.run(b'{"feed":{"results":[]}}')
    expect(n == 0, 'an empty results array is no row')
    for text in (b'', b'  ', b'[]', b'{}', b'{"feed":{}}', b'{"feed":[]}', b'{"feed":{"results":3}}', b'{"feed":3,"results":[{"name":"x"}]}', b'null', b'<html>', b'{"feed":{"results"', b'{"feed":{', b'{"feed"', b'"feed"'):
        n, _ = P.run(text)
        expect(n == -1, f'no feed.results array: {text[:30]!r} is -1')
    n, res = P.run(doc(o(id='1', name='a')), 0, 0)
    expect(n == -1, 'no room: -1')
    n, res = P.run(doc(o(id='1', name='a'), o(id='2', name='b'), o(id='3', name='c')), 0, 2)
    expect(n == 2 and [r[1] for r in res] == ['a', 'b'], 'at most max rows; the output array is not written past it (it ends at an unmapped page)')
    # truncation: a text cut anywhere gives the rows complete before the cut, never a partial one
    want = oracle(SHOWS, 0)
    bad = []
    for cutat in range(0, len(SHOWS) + 1, 53):
        n, res = P.run(SHOWS[:cutat])
        if n >= 0 and res != want[:n]: bad.append((cutat, n))
        if n > 0 and res[-1][1] != want[n - 1][1]: bad.append((cutat, 'last'))
    expect(not bad, f'cut at every 53rd byte: only rows that were whole, as the oracle has them ({bad[:4]})')
    # fuzz: byte flips and cuts never fault
    rnd = random.Random(7)
    for _ in range(300):
        b = bytearray(EPISODES[:12000])
        for _ in range(rnd.randrange(1, 6)): b[rnd.randrange(len(b))] = rnd.randrange(256)
        P.run(bytes(b[:rnd.randrange(len(b))]), rnd.randrange(2))
    expect(True, 'random byte flips and cuts: no read or write outside the buffers (300 runs)')


# ---------------------------------------------------------------------------
def fn(m, name, *a, count=1 << 40):
    for i, v in enumerate(a[4:]): m.setword(STACK + 16 + 4 * i, v)
    return m.call(PSYMS[name], **dict(zip(('a0', 'a1', 'a2', 'a3'), a)), count=count)


def machine(site=None, region=None, **kw):
    m = PCN.machine(site=site, **kw)
    m.jinit()
    m.dirs.add('/mnt/mmc')
    m.slept = []
    m.on_sleep = lambda k, m=m: m.slept.append(1)
    if region: m.fs[REGION_FILE] = region
    return m


def start(m, kind):
    m.thread = None
    r = fn(m, 'pn_chart', kind)
    return r, m.thread


def status(m, kind):
    return dict(state=fn(m, 'pn_chart_state', kind), code=fn(m, 'pn_chart_code', kind), count=fn(m, 'pn_chart_count', kind), held=fn(m, 'pn_chart_held', kind),
                pending=fn(m, 'pn_chart_pending', kind), gen=fn(m, 'pn_chart_gen'), busy=fn(m, 'pn_job_busy'))


def country(m, kind): return m.read_cstr(fn(m, 'pn_chart_country', kind))


def item(m, kind, i):
    p = fn(m, 'pn_chart_item', kind, i)
    if not p: return None
    raw = bytes(m.u.mem_read(p, REC))
    f = lambda off, size: raw[off:off + size].split(b'\0')[0].decode('utf-8')
    return (f(0, ID), f(ID, NAME), f(ID + NAME, AUTHOR), f(ID + NAME + AUTHOR, ART))


def thumb(m, kind, i):
    buf = m.alloc(200)
    return m.read_cstr(buf) if fn(m, 'pn_chart_thumb', kind, i, buf, 200) else None


def chart_site(log=None, **extra):
    """A scripted store: the two sample charts for any region's address, pictures; extra: url -> reply."""
    log = [] if log is None else log

    def site(url, opts):
        log.append((url, dict(opts)))
        if url in extra: return extra[url](url, opts) if callable(extra[url]) else extra[url]
        if re.fullmatch(r'https://rss\.marketingtools\.apple\.com/api/v2/[a-z]{2}/podcasts/top/25/podcasts\.json', url): return {'body': SHOWS, 'chunk': 8192}
        if re.fullmatch(r'https://rss\.marketingtools\.apple\.com/api/v2/[a-z]{2}/podcasts/top/25/podcast-episodes\.json', url): return {'body': EPISODES, 'chunk': 8192}
        if url.startswith('https://is1-ssl.mzstatic.com/'): return {'body': SE.ART, 'chunk': 1500}   # (the harness' scratch is 1 MB: each request takes its chunk)
        return {'rc': 22, 'code': 404}
    site.log = log
    return site


def urls(site): return [u if isinstance(u, str) else u[0] for u in site.log]


def net_tests(ctx):
    """The request for each region and chart, the options, the answer, the artwork one by one, the held answer, a changed region."""
    expect = ctx.expect
    site = chart_site()
    m = machine(site)
    r, th = start(m, 0)
    expect(r == 0 and th and th[0] == PSYMS['pn_cmain'] and ('curl_global_init', 3) in m.calls and [c[0] for c in m.calls].count('pthread_create') == 1, 'a chart starts one detached worker, curl initialised on the UI thread first')
    expect(status(m, 0)['state'] == 1 and status(m, 0)['busy'] == 1 and fn(m, 'pn_busy') == 0 and fn(m, 'pn_job_busy') == 1, 'while it fetches: state 1, a job is busy, a refresh is not')
    expect(fn(m, 'pn_chart', 1) == PN['BUSY'] and fn(m, 'pn_search', m.cstr('x')) == PN['BUSY'] and fn(m, 'pn_dl_start') == 0 and fn(m, 'pn_dl_running') == 0, 'a second job while one runs: PN_BUSY; the downloads do not start')
    gen0 = status(m, 0)['gen']
    PCN.work(m, th)
    st = status(m, 0)
    expect(st['state'] == 2 and st['code'] == 0 and st['count'] == 25 and st['held'] == 1 and st['busy'] == 0 and st['gen'] > gen0 and st['pending'] == 0, f'the worker ends: answered, OK, 25 rows, held, every picture tried ({st})')
    url, opts = site.log[0]
    expect(url == CHART + 'podcasts.json' and country(m, 0) == 'US', f'the Top Shows request: the default region (en_US, the stock time zone) is the United States ({url})')
    expect(opts[10065] == PCN.CA and opts[52] == 1 and opts[68] == 16 and opts[181] == 3 and opts[182] == 3 and opts[45] == 1 and opts[99] == 1 and opts[78] == 20 and opts[13] == 20 and opts[10018].startswith('M1PlusMusic/')
           and 64 not in opts and 81 not in opts, 'the same libcurl options as a feed\'s (the firmware CA bundle, verification never off, 16 redirects, fail on HTTP error), a 20 second time-out for the chart')
    want = oracle(SHOWS, 0)[:25]
    expect([item(m, 0, i) for i in range(25)] == want and item(m, 0, 25) is None and item(m, 0, -1) is None and item(m, 1, 0) is None, 'the 25 rows are the oracle\'s, in rank order; none past the last; the other chart has none yet')
    art = [u for u in urls(site)[1:]]
    expect(art == [w[3] for w in want], 'the artwork of each row fetched one by one in order, after the answer')
    paths = [thumb(m, 0, i) for i in range(25)]
    expect(all(p == f'{SDIR}/c0_{i}.jpg' for i, p in enumerate(paths)) and all(m.fs.get(p) == SE.ART for p in paths) and not [p for p in m.fs if p.endswith('.src')] and len(m.curl) == 0,
           'each picture is c0_<n>.jpg in the search directory, whole; no download file and no handle left')
    expect(thumb(m, 1, 0) is None and thumb(m, 0, 25) is None, 'no picture for the other chart or past the end')
    # held: asking again fetches nothing of the answer, and (every picture tried) no picture either
    site.log.clear()
    r, th = start(m, 0); PCN.work(m, th)
    expect(r == 0 and not site.log and status(m, 0)['held'] == 1, 'a chart that is held is not fetched again')
    # the episodes: their own request, show ids from the urls
    r, th = start(m, 1); PCN.work(m, th)
    expect(urls(site)[0] == CHART + 'podcast-episodes.json' and status(m, 1)['count'] == 25 and [item(m, 1, i) for i in range(25)] == oracle(EPISODES, 1)[:25] and status(m, 0)['count'] == 25, 'Top Episodes: its own address, 25 rows, the show ids of the urls; the shows stay held')
    # a changed region asks again: the address has the region's two letters in lower case
    for region, cc in ((b'GB\n', 'gb'), (b'JP\n', 'jp'), (b'ZA\n', 'za')):
        site.log.clear(); m.fs[REGION_FILE] = region
        expect(status(m, 0)['held'] == 0, f'{region[:2].decode()}: the held answer is of another region: no longer held')
        r, th = start(m, 0); PCN.work(m, th)
        expect(urls(site)[0] == f'https://rss.marketingtools.apple.com/api/v2/{cc}/podcasts/top/25/podcasts.json' and country(m, 0) == region[:2].decode() and status(m, 0)['count'] == 25,
               f'{region[:2].decode()}: the request has it in lower case and the answer is of it')
    # the pictures that were not tried (the job was cancelled) are the next job's
    site2 = chart_site()
    m = machine(site2)
    r, th = start(m, 0)
    got = []
    orig = site2

    def stopper(url, opts):
        if url.startswith('https://is1-ssl'):
            got.append(url)
            if len(got) == 3: SE.cancel(m)
        return orig(url, opts)
    m.curl_site = stopper
    PCN.work(m, th)
    st = status(m, 0)
    expect(len(got) == 3 and st['held'] == 1 and st['pending'] == 22 and st['busy'] == 0 and thumb(m, 0, 2) is None, f'Cancel during the pictures: the third is not kept, 22 rows have none tried ({st})')
    m.curl_site = orig
    orig.log.clear()
    r, th = start(m, 0); PCN.work(m, th)
    expect(status(m, 0)['pending'] == 0 and CHART + 'podcasts.json' not in urls(orig) and len([u for u in urls(orig) if 'mzstatic' in u]) == 22, 'the next job fetches only the pictures that were not tried (the answer is held): 22')
    # clean: the files go, the answers stay, the pictures are untried
    fn(m, 'pn_chart_clean')
    expect(not [p for p in m.fs if p.startswith(SDIR + '/c')] and status(m, 0)['held'] == 1 and status(m, 0)['pending'] == 25 and thumb(m, 0, 0) is None, 'pn_chart_clean: the picture files are removed, the answers stay, every picture is untried again')


def failure_tests(ctx):
    """The retries, the fall back to the United States, every failure, the guards, Cancel while asking, the lookup in the chart's store."""
    expect = ctx.expect
    sleeps = lambda m: m.slept
    # the shows chart was seen to fail with timeouts and 502: asked again, up to three requests
    n = {'k': 0}

    def flaky(url, o_):
        n['k'] += 1
        return {'rc': 22, 'code': 502} if n['k'] <= 2 else {'body': SHOWS}
    m = machine(chart_site(**{CHART + 'podcasts.json': flaky}))
    r, th = start(m, 0); PCN.work(m, th)
    expect(n['k'] == 3 and status(m, 0)['code'] == 0 and status(m, 0)['count'] == 25 and len(sleeps(m)) == 2, f'two 502s then the answer: three requests, a second between them, the chart is there ({n["k"]} requests, {len(sleeps(m))} waits)')
    n['k'] = -100
    m = machine(chart_site(**{CHART + 'podcasts.json': {'rc': 22, 'code': 503}}))
    r, th = start(m, 0); PCN.work(m, th)
    st = status(m, 0)
    expect(st['state'] == 2 and st['code'] == PN['HTTP'] and st['count'] == 0 and st['held'] == 0 and len([u for u, _ in m.curl_site.log if 'podcasts.json' in u]) == 3 and len(sleeps(m)) == 2,
           f'three 503s: Server error after three requests, no rows ({st})')
    for label, reply, want, tries in (('a time-out', {'rc': 28}, PN['NET'], 3), ('no connection', {'rc': 6}, PN['NET'], 3), ('a certificate error', {'rc': 60}, PN['CERT'], 1),
                                      ('an HTML page', {'body': b'<html>x</html>'}, PN['HTTP'], 3), ('a 404 for the United States', {'rc': 22, 'code': 404}, PN['GONE'], 1)):
        m = machine(chart_site(**{CHART + 'podcasts.json': reply}))
        r, th = start(m, 0); PCN.work(m, th)
        k = len([u for u, _ in m.curl_site.log if 'podcasts.json' in u])
        expect(status(m, 0)['code'] == want and status(m, 0)['count'] == 0 and k == tries, f'{label}: code {want}, {tries} request(s) ({k})')
    # a retry that helps is not repeated after the answer; the next ask after a failure fetches again
    m = machine(chart_site(**{CHART + 'podcasts.json': {'rc': 6}}))
    r, th = start(m, 0); PCN.work(m, th)
    m.curl_site.log.clear(); m.curl_site = chart_site()
    r, th = start(m, 0)
    expect(r == 0 and status(m, 0)['state'] == 1, 'asked again after a failure: it fetches again')
    PCN.work(m, th)
    expect(status(m, 0)['held'] == 1, 'and the chart is there')
    # the fall back: a storefront with no such chart (404) or an empty one answers with the United States', silently, and says so
    log = []
    gb = 'https://rss.marketingtools.apple.com/api/v2/gb/podcasts/top/25/podcasts.json'
    m = machine(chart_site(log, **{gb: {'rc': 22, 'code': 404}}), region=b'GB\n')
    r, th = start(m, 0); PCN.work(m, th)
    st = status(m, 0)
    expect([u for u in urls(m.curl_site) if 'podcasts.json' in u] == [gb, CHART + 'podcasts.json'] and st['code'] == 0 and st['count'] == 25 and country(m, 0) == 'US' and st['held'] == 1,
           f'a 404 for GB: the United States\' chart is asked next and its 25 rows shown, the answer says US ({st}, {country(m, 0)})')
    expect(status(m, 0)['held'] == 1, 'the answer is held for the region asked (GB): it is not asked for again')
    jp = 'https://rss.marketingtools.apple.com/api/v2/jp/podcasts/top/25/podcasts.json'
    m = machine(chart_site(**{jp: {'body': json.dumps({'feed': {'results': []}}).encode()}}), region=b'JP\n')
    r, th = start(m, 0); PCN.work(m, th)
    expect([u for u in urls(m.curl_site) if 'podcasts.json' in u] == [jp, CHART + 'podcasts.json'] and status(m, 0)['count'] == 25 and country(m, 0) == 'US', 'an answer with no rows for JP: the United States\' chart too')
    m = machine(chart_site(**{jp: {'rc': 22, 'code': 500}}), region=b'JP\n')
    r, th = start(m, 0); PCN.work(m, th)
    expect([u for u in urls(m.curl_site) if 'podcasts.json' in u] == [jp] * 3 and status(m, 0)['code'] == PN['HTTP'] and status(m, 0)['count'] == 0, 'a server error for JP is not a missing chart: three requests, the error, no fall back')
    m = machine(chart_site(**{CHART + 'podcasts.json': {'body': json.dumps({'feed': {'results': []}}).encode()}}))
    r, th = start(m, 0); PCN.work(m, th)
    expect(status(m, 0)['state'] == 2 and status(m, 0)['code'] == 0 and status(m, 0)['count'] == 0 and status(m, 0)['held'] == 0, 'an empty United States chart: answered OK with no rows (the page says No results)')
    # the guards
    for label, setup, code in (('no Wi-Fi', lambda m: setattr(m, 'wifi', -1), PN['NOWIFI']), ('a clock never set', lambda m: setattr(m, 'wall', 1700000000), PN['NOCLOCK']),
                               ('no CA bundle', lambda m: m.present.discard(PCN.CA), PN['NOCERT']), ('no card', lambda m: setattr(m, 'card_mounted', False), PN['STORAGE'])):
        m = machine(chart_site()); setup(m)
        r, th = start(m, 0)
        expect(r == code and th is None and status(m, 0)['state'] == 0, f'{label}: pn_chart returns {code}, no worker, no state')
    # Cancel while asking: nothing is held, the state is none (the page asks again)
    m = machine(chart_site())
    r, th = start(m, 0)
    SE.cancel(m)
    PCN.work(m, th)
    expect(status(m, 0)['state'] == 0 and status(m, 0)['held'] == 0 and status(m, 0)['busy'] == 0 and not [u for u, _ in m.curl_site.log if 'mzstatic' in u], 'Cancel while asking: state none, no picture fetched')
    # the lookup of a chart row is made in the store the chart is of
    site = chart_site(**{LOOKUP + '1200361736&country=US': {'body': LOOKUP_DAILY}, LOOKUP + '1200361736': {'body': LOOKUP_DAILY}, FEED_DAILY: {'body': FEED_WSJ}})
    m = machine(site)
    m.thread = None
    r = fn(m, 'pn_preview_chart', m.cstr('1200361736'), m.cstr('US'), m.cstr(''))
    PCN.work(m, m.thread)
    expect(r == 0 and urls(site)[:2] == [LOOKUP + '1200361736&country=US', FEED_DAILY] and fn(m, 'pn_preview_state') == 2 and fn(m, 'pn_preview_code') == 0, f'pn_preview_chart: the lookup has &country=US, then the feed it names ({urls(site)[:2]})')
    m.thread = None
    r = fn(m, 'pn_preview', m.cstr(''), m.cstr('1200361736'), m.cstr(''))
    PCN.work(m, m.thread)
    expect([u for u in urls(site) if u in (LOOKUP + '1200361736', FEED_DAILY)][1:] == [LOOKUP + '1200361736', FEED_DAILY], f'an Apple link\'s lookup (pn_preview) is as before: no country ({urls(site)})')


# ---------------------------------------------------------------------------
EPU, EPD = O['PC_URL'], 32   # pj_ep_t: the url, the release date
REC_E = ID + EPU + NAME + EPD


class PJE:
    """pj_episodes under Unicorn (as PJC): the records with a trackId, the output array at the end of a mapped region."""
    def __init__(self):
        self.m = Machine()
        for base in (REGION, REGION + 0x100000):
            self.m.u.mem_map(base, SIZE)

    def run(self, data, mx=50):
        m = self.m
        src = REGION + SIZE - len(data)
        m.u.mem_write(src, data)
        dst = REGION + 0x100000 + SIZE - mx * REC_E
        m.u.mem_write(dst, bytes([0xAA]) * (mx * REC_E))
        n = m.call(PSYMS['pj_episodes'], a0=src, a1=len(data), a2=dst, a3=mx, count=1 << 40)
        n = n - (1 << 32) if n >= 1 << 31 else n
        raw = bytes(m.u.mem_read(dst, mx * REC_E))
        res = []
        for i in range(max(n, 0)):
            r = raw[i * REC_E:(i + 1) * REC_E]
            f = lambda off, size: r[off:off + size].split(b'\0')[0].decode('utf-8')
            res.append((f(0, ID), f(ID, EPU), f(ID + EPU, NAME), f(ID + EPU + NAME, EPD)))
        return n, res


def episode_json_tests(ctx):
    """The store's episode lookup (pj_episodes) as json.loads has it: the records with a trackId (the show's own too), their fields, nesting, wrong members, cuts, room."""
    expect, P = ctx.expect, PJE()

    def want_of(raw):
        out = []
        for r in json.loads(raw)['results']:
            if 'trackId' not in r: continue
            url = r.get('episodeUrl', '')
            out.append((str(r['trackId']) if str(r['trackId']).isdigit() else '', url if len(url.encode('utf-8')) < EPU else '', cut(r.get('trackName', ''), NAME), cut(r.get('releaseDate', ''), EPD)))
        return [w for w in out if w[0]]
    n, res = P.run(EP_LOOKUP_BODY)
    want = want_of(EP_LOOKUP_BODY)
    expect(n == len(want) == 4 and res == want, f'the fixture: {n} records, the show and three episodes, each as json.loads has them ({res[:1]})')
    expect(res[1][0] == EP_ROW0 and res[1][1] == 'https://pdst.fm/e/traffic.megaphone.fm/GLT8924049806.mp3' and res[1][2] == "Can the Democrats Capitalise on Trump's Midterm Disaster?" and res[1][3] == '2026-11-04T13:17:00Z',
           'the first episode: its trackId, its enclosure (the feed\'s), its title and its releaseDate')
    cases = [
        ([{'trackId': 5, 'trackName': 'y'}, {'trackName': 'no id'}, {'trackId': 0, 'trackName': 'zero'}, {'trackId': '6', 'trackName': 's'}], [('5', '', 'y', ''), ('6', '', 's', '')]),
        ([{'trackId': 9, 'trackName': 'n', 'genres': [{'trackId': 10, 'trackName': 'inner'}]}], [('9', '', 'n', '')]),
        ([{'trackId': 1, 'episodeUrl': 'https://x/' + 'y' * 400}], [('1', '', '', '')]),
        ([{'trackId': 12345678901234567890, 'trackName': 'big'}], []),
        ([{'trackId': 3, 'trackName': 'Café \U0001f399', 'releaseDate': '2026-11-04T13:17:00Z'}], [('3', '', 'Café \U0001f399', '2026-11-04T13:17:00Z')]),
    ]
    for objs, want_case in cases:
        n, res = P.run(json.dumps({'resultCount': len(objs), 'results': objs}, ensure_ascii=False).encode('utf-8'))
        expect(n == len(want_case) and res == want_case, f'records {json.dumps(objs, ensure_ascii=False)[:60]}: {res} (want {want_case})')
    for text, want_n in ((b'{"resultCount":0}', -1), (b'{"results":3}', -1), (b'', -1), (b'[]', -1), (b'{"results":[]}', 0), (b'{"results":[{"trackId":1,"trackName"', 0)):
        n, _ = P.run(text)
        expect(n == want_n, f'{text[:30]!r}: {n}')
    bad = []
    for cutat in range(0, len(EP_LOOKUP_BODY) + 1, 97):
        n, res = P.run(EP_LOOKUP_BODY[:cutat])
        if n >= 0 and res != want[:n]: bad.append((cutat, n))
    expect(not bad, f'cut at every 97th byte: only whole records, as json.loads has them ({bad[:3]})')
    n, res = P.run(EP_LOOKUP_BODY, 2)
    expect(n == 2 and res == want[:2], 'at most max records; the output array is not written past it')


def pf_iso_tests(ctx):
    """pf_iso: the store's releaseDate (ISO 8601 with Z or none, seconds optional), seconds since 1970; anything else is 0."""
    import calendar
    expect, m = ctx.expect, machine()
    t = calendar.timegm((2026, 11, 4, 13, 17, 0))
    for text, want in (('2026-11-04T13:17:00Z', t), ('2026-11-04T13:17:00', t), ('2026-11-04T13:17Z', t), ('2026-11-04 13:17:00', t), ('1970-01-01T00:00:00Z', 0),
                       ('1969-12-31T23:59:59Z', 0), ('2026-13-01T00:00:00Z', 0), ('2026-11-04', 0), ('2026-11-04T13:17:00+01:00', 0), ('Wed, 04 Nov 2026 13:17:00 -0000', 0), ('', 0)):
        got = fn(m, 'pf_iso', m.cstr(text))
        expect(got == want, f'pf_iso {text!r}: {got} (want {want})')


SECTIONS = [json_tests, episode_json_tests, pf_iso_tests, net_tests, failure_tests]
