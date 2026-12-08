#!/usr/bin/env python3
"""The listening history's reader (patch/listens.c, docs/modules/listens.md): one month file's text into plays, in Python.

A file is the magic line, then one line a listen and "+" lines with the seconds heard after it:
    <start>\\t<zone offset, minutes>\\t<heard s>\\t<length s>\\t<artist>\\t<album>\\t<title>\\t<path>\\t<track>\\t<CUE start>
    +<start>\\t<more heard s>
A "+" line adds to the latest listen of that start before it; a play has any number of them. A listen is a line of eight fields or more: the fields after the
path may be missing (0), and fields this reader does not know, added at the end later, are ignored. Anything else (a cut last line, a line the writer closed after a cut write, a broken line, a "+" without its listen) is skipped, so a
reader always gets the whole lines.

stats() is Listening Stats' reader (patch/lsstats.c) on top of parse: a calendar week's or month's totals, time per day and rankings.
"""
import dataclasses, datetime, os, sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import cdefs   # noqa: E402

MAGIC = 'M1L1'


@dataclasses.dataclass
class Play:
    start: int          # Unix time of the play's second 0
    offset: int         # the zone's offset at the start, minutes east of UTC
    heard: int          # seconds heard, the "+" lines added
    length: int         # the track's length, seconds
    artist: str
    album: str
    title: str
    path: str           # '' when it was too long or had a control byte
    track: int = 0      # the track number, 0 none
    cue: int = 0        # the CUE track's start as the library holds it, 0 for a plain file (a CUE image's tracks share one path)

    def local(self):
        """The play's start on the local wall clock of its zone."""
        return datetime.datetime.fromtimestamp(self.start, datetime.timezone(datetime.timedelta(minutes=self.offset)))


def month_name(start, offset):
    """The file a play goes into: its local calendar month, "2026-11"."""
    t = datetime.datetime.fromtimestamp(start, datetime.timezone(datetime.timedelta(minutes=offset)))
    return f'{t.year:04d}-{t.month:02d}'


def broken(line):
    """A line the writer closed after a cut write ("\\x18" and the newline): no field holds a control byte but the tab."""
    return any(c < ' ' and c != '\t' for c in line)


def parse(data):
    """The plays of one month file (bytes or str), in file order; [] without the magic line."""
    text = data.decode('utf-8', 'replace') if isinstance(data, bytes) else data
    lines = text.split('\n')
    if not lines or (lines[0] != MAGIC and not broken(lines[0])): return []   # (a magic line cut by the power going off: the lines after it still stand)
    plays = []
    for line in lines[1:-1]:   # (the last piece follows the last newline: empty, or a cut line)
        f = line.split('\t')
        if broken(line): continue
        try:
            if line.startswith('+') and len(f) == 2:
                start, more = int(f[0][1:]), int(f[1])
                p = next((p for p in reversed(plays) if p.start == start), None)
                if p and more > 0: p.heard += more
            elif len(f) >= 8 and not line.startswith('+'):
                plays.append(Play(int(f[0]), int(f[1]), int(f[2]), int(f[3]), *f[4:8], *(int(x) for x in f[8:10])))
        except ValueError:
            pass
    return plays


# ---- Listening Stats' reader (patch/lsstats.c): a calendar week's or month's totals, time per day and rankings
WEEK, MONTH, LAST7 = 0, 1, 2
SONG, ARTIST, ALBUM = 0, 1, 2
EARLIER, LATER, CAPPED = 1, 2, 4
_C = cdefs.defines(os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', 'patch', 'offsets.inc'))
TOP, NAME, WEEK_FIRST = _C['LSS_TOP'], _C['LSS_NAME'], _C['LSS_WEEK_FIRST']
CAPS = (_C['LSS_SONGS'], _C['LSS_ARTISTS'], _C['LSS_ALBUMS'])
EPOCH = datetime.date(1970, 1, 1)


def day_of(p):
    """A play's local day number: days since 1970-01-01 on its zone's wall clock at the start."""
    return (p.start + p.offset * 60) // 86400


def period(kind, day):
    """(first day, number of days) of the week (from WEEK_FIRST, 0 Sunday) or calendar month that holds day, or (LAST7) the seven days ending on it."""
    if kind == LAST7:
        return day - 6, 7   # the seven days ending on day
    if kind == WEEK:
        return day - (day + 4 - WEEK_FIRST) % 7, 7   # (1970-01-01 was a Thursday)
    d = EPOCH + datetime.timedelta(days=day)
    first = datetime.date(d.year, d.month, 1)
    nxt = datetime.date(d.year + d.month // 12, d.month % 12 + 1, 1)
    return (first - EPOCH).days, (nxt - first).days


def step(kind, day, d):
    """The first day of the period before (d < 0) or after the one that holds day."""
    first, n = period(kind, day)
    return period(kind, first - 1)[0] if d < 0 else first + n


def known(tag):
    """An artist or album tag that names something: not empty, not "Unknown"."""
    return tag not in ('', 'Unknown')


def keys(p):
    """A play's song, artist and album keys (None: not counted as one). A song is its path and CUE start, or its artist and title when the path field is empty;
    an album is its tag and the path's folder (a compilation stays one album), or its tag and the artist without a path."""
    song = ('p', p.path, p.cue) if p.path else ('t', p.artist, p.title)
    artist = ('a', p.artist) if known(p.artist) else None
    album = None
    if known(p.album):
        album = ('d', p.album, p.path.rsplit('/', 1)[0] if '/' in p.path else '') if p.path else ('b', p.album, p.artist)
    return song, artist, album


def cut(s):
    """A name as the reader keeps it: NAME - 1 bytes at most, cut on a UTF-8 boundary."""
    b = s.encode()
    if len(b) > NAME - 1:
        n = NAME - 1
        while n and b[n] & 0xc0 == 0x80: n -= 1
        b = b[:n]
    return b.decode()


def month_of(day):
    d = EPOCH + datetime.timedelta(days=day)
    return d.year * 100 + d.month


def stats(files, kind, day, caps=CAPS):
    """patch/lsstats.c ls_stats_load on files ({"2026-11": bytes} for the month files present): a dict of the C struct's fields. A table that is full leaves new keys
    out (CAPPED); the totals stay exact."""
    first, n = period(kind, day)
    end, pfirst = first + n, period(kind, first - 1)[0]
    lo, hi = month_of(pfirst), month_of(end - 1)
    out = dict(first=first, days=n, flags=0, secs=0, plays=0, prev_secs=0, prev_plays=0, day_secs=[0] * n)
    tabs = [{}, {}, {}]   # key -> [secs, plays, play that added it] (insertion order: the first added first)
    months = sorted({month_of(d) for d in (pfirst, first - 1, first, end - 1)})
    for mo in months:
        for p in parse(files.get(f'{mo // 100:04d}-{mo % 100:02d}', b'')):
            d = day_of(p)
            if first <= d < end:
                out['secs'] += p.heard; out['plays'] += 1; out['day_secs'][d - first] += p.heard
                for k, key in enumerate(keys(p)):
                    if key is None: continue
                    if key not in tabs[k]:
                        if len(tabs[k]) >= caps[k]: out['flags'] |= CAPPED; continue
                        tabs[k][key] = [0, 0, p]
                    tabs[k][key][0] += p.heard; tabs[k][key][1] += 1
            elif pfirst <= d < first:
                out['prev_secs'] += p.heard; out['prev_plays'] += 1; out['flags'] |= EARLIER
            else:
                out['flags'] |= EARLIER if d < pfirst else LATER
    for name in files:
        mo = int(name[:4]) * 100 + int(name[5:]) if len(name) == 7 and name[4] == '-' and (name[:4] + name[5:]).isdigit() else None
        if mo is None: continue
        if mo < lo: out['flags'] |= EARLIER
        if mo > hi: out['flags'] |= LATER
    out['songs'], out['artists'], out['albums'] = (len(t) for t in tabs)
    out['top'] = []
    for k, t in enumerate(tabs):
        ranked = sorted(t.values(), key=lambda e: (-e[1], -e[0]) if k == SONG else (-e[0], -e[1]))[:TOP]   # songs by plays then seconds, artists and albums by seconds then plays (stable: a tie stays in the order first added)
        out['top'].append([(e[0], e[1], cut((e[2].title, e[2].artist, e[2].album)[k]), '' if k == ARTIST else cut(e[2].artist)) for e in ranked])
    return out
