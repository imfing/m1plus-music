#!/usr/bin/env python3
"""The Listening Stats texts (patch/lspage.c, docs/modules/listens.md "Page"): the period's name, a day's name and a time heard, which test/pod/lspage.py checks the payload against."""
import datetime

MON = ('Jan %d', 'Feb %d', 'Mar %d', 'Apr %d', 'May %d', 'Jun %d', 'Jul %d', 'Aug %d', 'Sep %d', 'Oct %d', 'Nov %d', 'Dec %d')
MONTH = tuple(f'{m} %d' for m in ('January', 'February', 'March', 'April', 'May', 'June', 'July', 'August', 'September', 'October', 'November', 'December'))
WDAY = ('Sun', 'Mon', 'Tue', 'Wed', 'Thu', 'Fri', 'Sat')


def day_name(tr, day):
    """patch/lspage.c lsp_dayname: the day's date with its weekday in the language's short form, the lock screen's date format 'W, MMM D' as translated (W weekday, MMM month name, M month number, D day)."""
    y, m, d = civil(day)
    f, out, i = tr('W, MMM D'), '', 0
    while i < len(f):
        if f[i] == 'W': out += tr(WDAY[(day + 4) % 7])
        elif f.startswith('MMM', i): out += tr(MON[m - 1].split(' ')[0]); i += 2
        elif f[i] == 'M': out += str(m)
        elif f[i] == 'D': out += str(d)
        else: out += f[i]
        i += 1
    return out


def civil(day):
    d = datetime.date(1970, 1, 1) + datetime.timedelta(days=day)
    return d.year, d.month, d.day


def fill(f, n): return f.replace('%d', str(n))


def name(tr, kind, first, days):
    """The period's name in the language of tr (key -> text): a month "November 2026"; a week "Nov 23 – 29" (one month: round both days, the month text once), else "Nov 30 – Dec 6"."""
    y, m, d = civil(first)
    if kind == 1: return fill(tr(MONTH[m - 1]), y)
    y2, m2, d2 = civil(first + days - 1)
    f = tr(MON[m - 1])
    if m == m2 and '%d' in f:
        pre, s = f.split('%d', 1)
        if pre: return f'{pre}{d}{s} – {d2}{s}'
        mark = s.split(' ', 1)[0]
        return f'{d}{mark} – {d2}{s}'
    return f'{fill(f, d)} – {fill(tr(MON[m2 - 1]), d2)}'


def dur(tr, secs):
    """patch/lspage.c lsp_dur: "4 h 18 min", "2 h", "45 min" (to the minute)."""
    m = (secs + 30) // 60
    if m >= 60 and m % 60: return tr('%d h %d min').replace('%d', str(m // 60), 1).replace('%d', str(m % 60), 1)
    return fill(tr('%d h'), m // 60) if m >= 60 else fill(tr('%d min'), m)
