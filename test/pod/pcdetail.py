"""The Podcasts episode page and its long descriptions (patch/pcdetail.c, patch/pcnotes.c, patch/pcfeed.c, patch/podcasts.c, docs/modules/podcasts.md "Pages and controls", "The notes file").
Parser: an item's long plain text (up to 4 KB: HTML to paragraphs, entities, CDATA, the cut on a UTF-8 boundary, the element preferred) against an independent oracle on synthetic feeds and the real
fixtures. The notes file: its format, the atomic write, only the kept items, old notes dropped, the bounded read of one episode. The page: opened from a subscribed show, a local show and a search preview,
its layout against tools/pod_show.py, the pill and the sheet working on it, Back keeping the list's place, the strings' widths and kinsoku, and the screen-off rule. The compiled payload runs under Unicorn."""
import os, re, sys
from harness import *   # noqa: F401,F403  (test/patch.py initialises the harness before loading a module)

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(HERE)), 'tools'))


PF, PCP = sibling('pcfeed'), sibling('podcasts')
import pod_show, pod_i18n   # noqa: E402

NOTE_MAX = 4096
PD = pod_show.PD
BOUNDARY_NOT_TD = PF.BOUNDARY - {'td'}




# ---------------------------------------------------------------------------
# The oracle: the documented long text of a description, by regular expressions and one pass, not the C byte machine.

def note_oracle(s):
    """The documented long plain text: tags dropped (p br li ul ol div tr h1-h6 hr blockquote make a paragraph break, td a space), entities decoded once more, runs of white space (and U+00A0) one space or, when the run
    holds a break tag or a blank line (two newlines), one paragraph break, the ends trimmed, at most 4096 bytes cut before a split UTF-8 character."""
    def rep(m):
        if m.group(1): return ''
        if m.group(2):
            nm = re.match(r'</?([A-Za-z0-9]*)', m.group(2)).group(1).lower()
            return ' ' if nm == 'td' else '\x01' if nm in BOUNDARY_NOT_TD else ''
        cp = PF.ent_cp(m.group(3)[1:-1])
        return chr(cp) if cp else m.group(3)
    t = PF.TOKEN.sub(rep, s)
    out, pending, nl = [], 0, 0
    for ch in PF.ZERO_W.sub('', t):
        if ch == '\x01' or ord(ch) <= 32 or PF.UNI_WS.match(ch):
            if not out: continue
            lvl = 2 if ch in '\x01\u2028\u2029' else 1
            if ch == '\n':
                nl += 1
                if nl >= 2: lvl = 2
            pending = max(pending, lvl)
        else:
            if pending: out.append('\n' if pending == 2 else ' ')
            pending, nl = 0, 0
            out.append(ch)
    return PF.cut_utf8(''.join(out), NOTE_MAX).rstrip(' \n')


def item_note(it):
    """The note of an item as the oracle has it: the first of itunes:summary, description, content:encoded whose 200 byte text is not empty (the choice x= makes)."""
    for tag in (PF.ITUNES + 'summary', 'description', PF.CONTENT + 'encoded'):
        raw = it.findtext(tag) or ''
        if PF.plain(raw): return note_oracle(raw)
    return ''


def flat(note):
    """x= from a note: its paragraph breaks are spaces, at most 200 bytes cut before a split character."""
    return PF.cut_utf8(note.replace('\n', ' '), 200)


def feed(*items, show='Show'):
    """A feed whose items are (guid, pubDate, description xml) tuples."""
    body = ''.join(f'<item><title>T {g}</title><guid>{g}</guid><pubDate>{d}</pubDate><enclosure url="https://x.example/{g}.mp3" length="9" type="audio/mpeg"/>{x}</item>' for g, d, x in items)
    return ('<?xml version="1.0"?><rss xmlns:itunes="http://www.itunes.com/dtds/podcast-1.0.dtd" xmlns:content="http://purl.org/rss/1.0/modules/content/">'
            f'<channel><title>{show}</title>{body}</channel></rss>').encode()


DATE = 'Thu, 30 Oct 2025 11:00:00 GMT'


class Notes:
    """The parser under Unicorn (test/pod/pcfeed.py's Feeds) with the long text's accessors."""
    def __init__(self):
        self.F = PF.Feeds()
        self.m = self.F.m

    def parse(self, data, chunk=0): return self.F.parse(data, chunk)
    def note(self, p, i): return utf8(self.m.read_cstr(self.F.call('pf_note', p, i)))

    def x_of(self, p):
        return [g.get('x', '') for g in PF.lines_of(self.F.render(p)[0])]


# ---------------------------------------------------------------------------

def parser_tests(ctx):
    """An item's long description: HTML to paragraphs, entities, CDATA, white space, the 4 KB cut, the element preferred, real feeds against the oracle, x= unchanged."""
    expect = ctx.expect
    N = Notes()

    def one(desc_xml, chunk=0):
        p = N.parse(feed(('g1', DATE, desc_xml)), chunk)
        assert N.F.call('pf_items', p) == 1
        return N.note(p, 0), N.x_of(p)[0]

    html = '<p>One &amp; two</p><p>Second<br/>third <a href="http://a.example/x?y=1&amp;z=2">link</a></p><ul><li>a</li><li>b</li></ul>'
    for chunk in (0, 1, 7):
        n, x = one(f'<description><![CDATA[{html}]]></description>', chunk)
        expect(n == 'One & two\nSecond\nthird link\na\nb' and x == 'One & two Second third link a b', f'CDATA HTML: paragraphs for p, br and li, a link keeps its text, entities decoded, x= the same text on one line (chunk {chunk}): {n!r} / {x!r}')
    n, x = one('<description>&lt;p&gt;A&lt;/p&gt;&lt;p&gt;B &amp;amp; C&lt;/p&gt;</description>')
    expect(n == 'A\nB & C' and x == 'A B & C', f'escaped HTML (the usual feed): the same paragraphs, a double-encoded entity decoded once more ({n!r})')
    n, x = one('<itunes:summary>Line one\nstill one\n\nPara two\n \n \nPara three</itunes:summary>')
    expect(n == 'Line one still one\nPara two\nPara three' and x == 'Line one still one Para two Para three', f'plain text: a single newline is a space, a blank line a paragraph break ({n!r})')
    n, _ = one('<description>a&nbsp;&nbsp;b &#160; c&#x1F600;d <b>bold</b>x</description>')
    expect(n == 'a b c\U0001F600d boldx', f'U+00A0 and its entities are one space, an emoji from a numeric entity, an inline tag is nothing ({n!r})')
    for chunk in (0, 1, 7):
        for d in ('ZBOMFirstZLSSecond', 'First\nZIDS\nSecond', 'First\nZZWS\nSecond', 'First\n&#160;\n ZIDS Second', 'First\n\xa0ZIDS\r\nSecond', '<![CDATA[<p>ZIDS</p><p>First</p><p>&#8203;</p><p>ZIDSZIDSSecondZPS</p>]]>', '&lt;p&gt;ZZWS&lt;/p&gt;FirstZPSZWJSecond&lt;br&gt;ZBOM'):
            for k, v in (('ZBOM', 0xfeff), ('ZLS', 0x2028), ('ZPS', 0x2029), ('ZIDS', 0x3000), ('ZZWS', 0x200b), ('ZWJ', 0x2060)): d = d.replace(k, chr(v))
            n, x = one(f'<description>{d}</description>', chunk)
            expect(n == 'First\nSecond' and x == 'First Second', f'no blank first line from a BOM or a paragraph of an ideographic or zero width space; a paragraph\'s indent goes, U+2028 and U+2029 are breaks (chunk {chunk}): {n!r} / {x!r}')
    n, _ = one('<description><![CDATA[<table><tr><td>a</td><td>b</td></tr><tr><td>c</td></tr></table>]]></description>')
    expect(n == 'a b\nc', f'a table row is a paragraph, a cell a space ({n!r})')
    n, _ = one('<description><![CDATA[<!-- a comment <p> -->only<p></p><p></p>this]]></description>')
    expect(n == 'only\nthis', f'a comment is skipped whole, empty paragraphs make one break ({n!r})')
    n, x = one('<description>an <b>XHTML</b> child <p>of the element</p></description>')
    expect(n == 'an XHTML child of the element', f'an element nested in the description is not a boundary: its text is joined ({n!r})')
    n, _ = one('<description>   </description><itunes:summary>S</itunes:summary>')
    expect(n == 'S', 'an empty element is not a description')
    # the element: itunes:summary, else description, else content:encoded (the choice x= makes; the same element gives the note)
    s_, d_, c_ = '<itunes:summary>S sum</itunes:summary>', '<description>D desc</description>', '<content:encoded><![CDATA[<p>C one</p><p>C two</p>]]></content:encoded>'
    for order in ((c_, d_, s_), (s_, d_, c_), (d_, c_, s_)):
        expect(one(''.join(order))[0] == 'S sum', 'all three: itunes:summary wins in any order')
    expect(one(c_ + d_)[0] == 'D desc' and one(d_ + c_)[0] == 'D desc', 'no summary: description wins over content:encoded in any order')
    n, x = one(c_)
    expect(n == 'C one\nC two' and x == 'C one C two', 'only content:encoded: its paragraphs')
    expect(one('<itunes:summary> </itunes:summary>' + d_)[0] == 'D desc', 'a blank summary falls to the next element')
    # the 4 KB cut: bytes, never inside a character
    for name, unit in (('Latin', 'word '), ('CJK (3 bytes)', '汉'), ('emoji (4 bytes)', '\U0001F600'), ('mixed 1 and 3 bytes', 'a汉')):
        text = unit * (6000 // len(unit.encode()) + 10)
        n, x = one(f'<description>{text}</description>', 997)
        b = n.encode()
        expect(len(b) <= NOTE_MAX and len(b) >= NOTE_MAX - 4 and b.decode('utf-8') == text.rstrip(' ')[:len(n)] and n == note_oracle(text), f'{name}: cut at {len(b)} bytes (at most {NOTE_MAX}) on a character boundary, a prefix of the text')
        expect(x == flat(n) and len(x.encode()) <= 200 and x == PF.plain(text), f'{name}: x= is its first 200 bytes ({len(x.encode())})')
    para = '<p>' + '</p><p>'.join(f'Paragraph {i} ' + 'word ' * 30 for i in range(80)) + '</p>'
    n, _ = one(f'<description><![CDATA[{para}]]></description>', 5000)
    expect(len(n.encode()) <= NOTE_MAX and n == note_oracle(para) and n.count('\n') > 20 and not n.endswith(('\n', ' ')), 'a long text with 80 paragraphs: cut at 4 KB, no trailing break')
    huge = '<p>' + 'lorem ipsum dolor <b>sit</b> amet &amp; more </p>' * 6000   # 300 KB in one element
    n, x = one(f'<description><![CDATA[{huge}]]></description>', 60000)
    expect(len(n.encode()) <= NOTE_MAX and n.startswith('lorem ipsum dolor sit amet & more\nlorem') and x == flat(n), 'an element of 300 KB costs nothing after the cut: the first 4 KB are kept')
    # the kept items own their notes: items arrive oldest first, the 20 newest stay, each with its own text
    items = [(f'g{i:02d}', email_date(i), f'<description><![CDATA[note-{i:02d} <p>x</p>y{i}]]></description>') for i in range(30)]
    p = N.parse(feed(*items), 100)
    got = [N.note(p, i) for i in range(N.F.call('pf_items', p))]
    expect(N.F.call('pf_items', p) == PF.KEEP and got == [f'note-{i:02d}\nx\ny{i}' for i in range(29, 9, -1)], f'30 items oldest first: the 20 newest kept, newest first, each with its own note ({got[:2]}...)')
    expect(N.note(p, 20) == '' and N.note(p, -1) == '', 'no note outside the kept items')
    # the real fixtures: every kept item's note and x= against the oracle, in chunks
    longest = 0
    for name in sorted(os.listdir(PF.DATA)):
        raw = open(os.path.join(PF.DATA, name), 'rb').read()
        _, _, kept, _ = PF.oracle(raw)
        root = PF.ET.fromstring(raw)
        its = {}
        for it in root.find('channel').findall('item'):
            enc = it.find('enclosure')
            if enc is None or not enc.get('url') or (enc.get('type') or ' ')[0] in 'it': continue
            guid = PF.norm(it.findtext('guid') or '', PF.GUID) or PF.norm(PF.norm(enc.get('url'), PF.URL), PF.GUID)
            its[guid] = it
        want = [item_note(its[k[0]]) for k in kept]
        longest = max([longest] + [len(w.encode()) for w in want])
        for chunk in (0, 1, 64, 1000):
            p = N.parse(raw, chunk)
            have = [N.note(p, i) for i in range(N.F.call('pf_items', p))]
            xs = N.x_of(p)
            expect(have == want and xs == [k[7] for k in kept] and all(x == flat(h) for x, h in zip(xs, have)),
                   f'{name} in chunks of {chunk or "all"}: {len(kept)} notes equal the oracle\'s and x= stays what it was ({sum(1 for w in want if w)} with a note)')
    expect(longest > 200, f'the real feeds have descriptions longer than the cells\' 200 bytes ({longest})')


def email_date(i):
    import datetime, email.utils
    return email.utils.format_datetime(datetime.datetime(2025, 1, 1, tzinfo=datetime.timezone.utc) + datetime.timedelta(days=i))


# ---------------------------------------------------------------------------

def decode_note_line(line):
    """The text of a .notes line as a reader gives it: \\\\ is a backslash, \\n a paragraph break."""
    guid, text = line.split('\t', 1)
    out, i = [], 0
    while i < len(text):
        c = text[i]
        if c == '\\' and i + 1 < len(text):
            out.append('\n' if text[i + 1] == 'n' else text[i + 1]); i += 2
        else:
            out.append(c); i += 1
    return guid[2:], ''.join(out)


def notes_file_tests(ctx):
    """.notes: the format, the atomic write, only the kept items, old notes dropped, the bounded read of one episode, a missing or damaged file."""
    expect = ctx.expect
    N = Notes()
    m, F = N.m, N.F
    path, tmp = '/mnt/mmc/Podcasts/S/.notes', '/mnt/mmc/Podcasts/S/.notes.tmp'

    def save(p, pth=path, t=tmp): return F.call('pno_save', m.cstr(pth), m.cstr(t), p)

    def read(guid, cap=NOTE_MAX + 1, pth=path):
        out = m.alloc(cap + 8)
        n = F.call('pno_read', m.cstr(pth), PCP.guid_hash(guid), out, cap)
        return n, utf8(m.read_cstr(out)) if n else ''

    items = [(f'guid-{i}', email_date(i), f'<description><![CDATA[Item {i}: back\\slash and <p>paragraph two of {i}</p><p>汉字 {i}</p>]]></description>') for i in range(24)]
    p = N.parse(feed(*items), 300)
    m.calls = []
    expect(save(p) == 1, 'pno_save: written')
    text = m.fs[path].decode('utf-8')
    lines = text.split('\n')
    expect(lines[0] == 'M1PLUS-NOTES 1' and lines[-1] == '' and len(lines) == 2 + PF.KEEP and all(l.count('\t') == 1 for l in lines[1:-1]) and '\r' not in text,
           f'the format: the header, then one line per kept item (20 of 24), one tab each, no raw newline inside a text ({len(lines) - 2} lines)')
    dec = [decode_note_line(l) for l in lines[1:-1]]
    want = [(f'guid-{i}', f'Item {i}: back\\slash and\nparagraph two of {i}\n汉字 {i}') for i in range(23, 3, -1)]
    expect(dec == want and 'back\\\\slash' in lines[1] and '\\n' in lines[1], 'the kept items only, newest first; a backslash is written \\\\ and a paragraph break \\n; the text decodes back')
    expect('guid-0\t' not in text and 'guid-3\t' not in text, 'the items the feed window dropped have no line')
    c = m.calls
    iw = [i for i, x in enumerate(c) if x[0] == 'open' and x[1] == tmp]
    ifs = [i for i, x in enumerate(c) if x[0] == 'fsync' and x[1] == tmp]
    ir = [i for i, x in enumerate(c) if x[0] == 'rename' and x[1] == tmp and x[2] == path]
    expect(iw and ifs and ir and iw[0] < ifs[0] < ir[0] and tmp not in m.fs, 'atomic: a temp file is written and fsynced, then renamed over .notes; none is left')
    # failures leave the old file alone and no temp file
    before = m.fs[path]
    p2 = N.parse(feed(('new-1', DATE, '<description>new</description>')))
    for what in (('open', tmp), ('write', tmp), ('fsync', tmp), ('rename', path)):
        m.fail.add(what)
        expect(save(p2) == 0 and m.fs[path] == before and tmp not in m.fs, f'{what[0]} fails: nothing is written, the old file stays, no temp file')
        m.fail.discard(what)
    # old notes are dropped with their lines: a refresh whose items are others writes only those
    expect(save(p2) == 1 and m.fs[path].decode() == 'M1PLUS-NOTES 1\ng=new-1\tnew\n', 'a second write replaces the file: the old items\' notes are gone')
    p3 = N.parse(feed(('plain-1', DATE, '')))
    expect(save(p3) == 1 and path not in m.fs, 'a feed with no description for any kept item: the old file is removed')
    expect(read('new-1')[0] == 0, 'a missing file: no note')
    # the bounded read of one episode
    big = [(f'big-{i}', email_date(i), f'<description>{"w" * 3 + chr(0x6c49) * 1300 if i % 2 else "latin " * 700}{i}</description>') for i in range(20)]
    p4 = N.parse(feed(*big), 4000)
    save(p4)
    size = len(m.fs[path])
    for gid in ('big-19', 'big-10', 'big-0'):
        m.calls = []
        n, t = read(gid)
        i = int(gid[4:])
        reads = len([c for c in m.calls if c[0] == 'read'])
        at = m.fs[path].find(b'\ng=' + gid.encode() + b'\t')
        end = m.fs[path].find(b'\n', at + 1 + 3)
        expect(n == len(t.encode()) and t == N.note(p4, 19 - i) and reads == end // 1024 + 1,
               f'{gid}: its note ({n} bytes) is read with {reads} reads of 1 KB of a {size} byte file: up to the end of its line ({end}), no further')
    m.calls = []
    n, t = read('big-1', cap=100)
    expect(0 < n < 100 and len(t.encode()) == n and t == N.note(p4, 18).encode()[:n].decode('utf-8', 'ignore') and N.note(p4, 18).encode().startswith(t.encode()), f'a small buffer: the note is cut on a character boundary ({n} bytes)')
    n, t = read('big-1', cap=2)
    expect(n <= 1, 'a buffer of two bytes: one byte at most')
    expect(read('no-such-guid')[0] == 0, 'a guid with no line: no note')
    m.fs[path] = b'not a notes file\ng=big-1\tx\n'
    expect(read('big-1')[0] == 0, 'a file with another header: no note')
    m.fs[path] = b'M1PLUS-NOTES 1\njunk line\ng=a\tfirst\ng=a\tsecond\ng=b\nno tab\n\ng=c\tlast with no newline'
    expect(read('a') == (5, 'first') and read('b')[0] == 0 and read('c') == (20, 'last with no newline'), 'damaged lines are skipped, the first line of a guid wins, a last line without a newline is read')
    m.fs[path] = b'M1PLUS-NOTES 1\ng=e\ta\\\\b\\nc\\xd\n'
    expect(read('e') == (7, 'a\\b\nc' + 'xd'), 'escapes: \\\\ is a backslash, \\n a break, another escaped character is itself')
    # a file longer than the scan limit is not read past it
    m.fs[path] = b'M1PLUS-NOTES 1\n' + b'g=pad\t' + b'x' * 300000 + b'\ng=late\ttext\n'
    m.calls = []
    expect(read('late')[0] == 0 and len([c for c in m.calls if c[0] == 'read']) <= 256 + 1, 'a line past 256 KB is not looked for (the scan is bounded)')


# ---------------------------------------------------------------------------
# ---------------------------------------------------------------------------

def detail_tests(ctx):
    """Shared text helper in patch/pcdetail.c: pd_date."""
    expect = ctx.expect
    m = PCP.PM()
    out = m.alloc(96)
    for when, dur, length, want in (
        ('Oct 28', 2880, 48 << 20, 'Oct 28 · 48m · 48 MB'),
        ('Oct 28', 0, 48 << 20, 'Oct 28 · 48 MB'),
        ('', 600, 0, '10m'),
        ('', 0, 0, ''),
    ):
        m.setword(STACK + 16, length)
        m.call(PSYMS['pd_date'], a0=out, a1=96, a2=m.cstr(when), a3=dur, count=4000000)
        got = utf8(m.read_cstr(out))
        expect(got == want, f'pd_date({when!r}, {dur}, {length}) == {want!r} ({got!r})')


def width_tests(ctx):
    """The date line (the longest date, a year, the length and the size, after both badges) and the hint in the 13 languages, in the real font: one line each."""
    expect = ctx.expect
    fnt = pod_show.Font(pod_show.font_path(WORK))
    worst = {}
    months = ('Jan %d', 'Feb %d', 'Mar %d', 'Apr %d', 'May %d', 'Jun %d', 'Jul %d', 'Aug %d', 'Sep %d', 'Oct %d', 'Nov %d', 'Dec %d')
    for loc in pod_i18n.LOCALES:
        t = pod_i18n.table_for(loc)
        tr = lambda key, *n, t=t: _fmt(pod_i18n.TEXT[key][t], n)
        dates = [tr(k, 30) + tr(', %d', 2025) for k in months] + [tr('Just now')] + [tr(k, 59) for k in ('%dm ago', '%dh ago', '%dd ago')]
        lines = [pod_show.detail_date(d, 999 << 20, pod_i18n.TEXT['%d MB'][t], 999 * 60, pod_i18n.TEXT['%dm'][t]) for d in dates]
        worst[loc] = dict(date=max(fnt.width(x, 15) for x in lines), hint=fnt.width(tr('No description'), 15))
    print('  widest per language (px):', {k: max(v[k] for v in worst.values()) for k in worst['en_US']}, 'in', {k: max(worst, key=lambda loc: worst[loc][k]) for k in worst['en_US']})
    bad = lambda k, room: [(loc, w[k]) for loc, w in worst.items() if w[k] > room]
    room = PD['PD_W'] - O['PS_BADGE_CHECK_W'] - O['PS_BADGE_DISC_W']
    expect(not bad('date', room), f'the date line ("Dec 30, 2025 · 999m · 999 MB") fits after both badges ({room} px) in every language ({bad("date", room)})')
    expect(not bad('hint', PD['PD_W']), f'"No description" fits a line in every language ({bad("hint", PD["PD_W"])})')


def _fmt(s, nums):
    for n in nums: s = s.replace('%d', str(n), 1)
    return s


SECTIONS = [parser_tests, notes_file_tests, detail_tests, width_tests]
