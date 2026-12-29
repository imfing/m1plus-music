#!/usr/bin/env python3
"""The Listening Stats page's model (patch/lspage.c, docs/modules/listens.md "Page", "Home card"): the chart card's, the Home card's and the Most Played rows' pixels, the period's name and the total's parts, the ranking page's art alpha and row texts, in Python.

test/pod/lspage.py checks the payload's bitmaps and texts against it and tools/preview/preview_settings.py draws the page from it. Pixels are (alpha, red, green, blue), as tools/batthist_model.py's (whose card, coverage and blend this reuses).
"""
import datetime, os, sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import batthist_model as BM

OFF = BM.OFF
W, R = BM.W, BM.R
CH, PY0, PH, STUB = OFF['LSC_H'], OFF['LSC_PY0'], OFF['LSC_PH'], OFF['LSC_STUB']
WBAR, WPITCH, WR, MBAR, MPITCH, MR = (OFF[k] for k in ('LSC_WBAR', 'LSC_WPITCH', 'LSC_WR', 'LSC_MBAR', 'LSC_MPITCH', 'LSC_MR'))
RH, ART, ART_X, ART_Y, ART_R, HAIR_X = (OFF[k] for k in ('LSR_H', 'LSR_ART', 'LSR_ART_X', 'LSR_ART_Y', 'LSR_ART_R', 'LSR_HAIR_X'))
BAR, HOT, DIM, HAIR = (OFF['LSC_BAR_RGB'],) * 3, (255, 255, 255), (0x3A, 0x3A, 0x3C), (51, 51, 51)
MON = ('Jan %d', 'Feb %d', 'Mar %d', 'Apr %d', 'May %d', 'Jun %d', 'Jul %d', 'Aug %d', 'Sep %d', 'Oct %d', 'Nov %d', 'Dec %d')
MONTH = tuple(f'{m} %d' for m in ('January', 'February', 'March', 'April', 'May', 'June', 'July', 'August', 'September', 'October', 'November', 'December'))
WDAY = ('Sun', 'Mon', 'Tue', 'Wed', 'Thu', 'Fri', 'Sat')
import pod_roles
PRESS = tuple(int(pod_roles.RAISED_RGB[i:i + 2], 16) for i in (1, 3, 5))   # a pressed row's or the Home card's fill: RAISED #2C2C2E (patch/lspage.c LSP_PRESS_GREY)
HOLD_MS = OFF['LSP_HOLD_MS']   # patch/offsets.inc LSP_HOLD_MS: a press held this long on a week's chart selects its bar


def card(h, top=True, bot=True, down=False):
    """The card in a W x h bitmap, R corners at the top (top) and at the bottom (bot); down: the pressed fill (PRESS, the Settings cards' pressed grey)."""
    fill = PRESS if down else (BM.CARD, BM.CARD, BM.CARD_BLUE)
    out = []
    for y in range(h):
        line = []
        for x in range(W):
            a = 1.0
            if (x < R or x >= W - R) and ((top and y < R) or (bot and y >= h - R)):
                dx, dy = x + 0.5 - (R if x < R else W - R), y + 0.5 - (R if y < R else h - R)
                a = BM.clamp(R - (dx * dx + dy * dy) ** 0.5 + 0.5, 0, 1)
            line.append((int(a * 255 + 0.5), *fill))
        out.append(line)
    return out


def geometry(days):
    """(bar width, pitch, radius, x of the first bar in the card) of a week (7 days) or a month."""
    bw, pitch, r = (WBAR, WPITCH, WR) if days == 7 else (MBAR, MPITCH, MR)
    return bw, pitch, r, (W - ((days - 1) * pitch + bw)) // 2


def hot_rgb(accent='neutral'):
    """patch/lspage.c lsp_hot: the highlighted bar's colour, the accent's fill (tools/palette.py ACCENT_RGB), white under Neutral."""
    if accent == 'neutral': return HOT
    import palette
    return palette.ACCENT_RGB[accent]


def day_bars(im, vals, x0, bw, pitch, r, py0, ph, sel=-1, hot=HOT):
    """patch/lspage.c lsp_daybars: a bar a value from x0 (bw wide, pitch apart) up from py0 + ph, the tallest ph; the selected one (sel >= 0), else the most heard (the first of equal ones), in hot,
    the others grey, a zero a STUB px stub (#3A3A3C, or hot when it is the highlighted one)."""
    top = max(vals)
    sel = sel if sel >= 0 else vals.index(top) if top else -1
    for i, v in enumerate(vals):
        h = max(STUB, (ph * v + top // 2) // top) if v else STUB
        BM.rrect(im, x0 + i * pitch, py0 + ph - h, bw, h, min(r, h // 2), hot if i == sel else DIM if not v else BAR)
    return im


def chart(day_secs, days, sel=-1, hot=HOT):
    """The chart card: with day_secs (None: the card alone) one bar a day, the tallest the most heard day (hot: white, or the accent; the first of equal ones), a day without a listen a STUB px stub.
    sel >= 0 (a week's day held): that day hot instead (a stub too), every other bar grey, the stubs #3A3A3C."""
    im = card(CH)
    if day_secs is None: return im
    bw, pitch, r, x0 = geometry(days)
    return day_bars(im, list(day_secs[:days]), x0, bw, pitch, r, PY0, PH, sel, hot)


HC_H, HC_BX, HC_BAR, HC_PITCH, HC_R, HC_PY0, HC_PH = (OFF[k] for k in ('LHC_H', 'LHC_BX', 'LHC_BAR', 'LHC_PITCH', 'LHC_R', 'LHC_PY0', 'LHC_PH'))


def home_card(day_secs, hot=HOT, down=False):
    """patch/lspage.c lhc_bake: the Home card's W x LHC_H bitmap, the card (down: pressed) and the week's seven bars (the most heard day hot), LHC_BAR wide LHC_PITCH apart from LHC_BX, up to LHC_PH."""
    return day_bars(card(HC_H, down=down), list(day_secs[:7]), HC_BX, HC_BAR, HC_PITCH, HC_R, HC_PY0, HC_PH, -1, hot)


def bar_at(x):
    """patch/lspage.c lsp_bar_at: the day of a week's bar under the chart item's x, the nearest (each bar owns its pitch, the gap split round it); beside the bars the first or the last. A month's chart takes no touch."""
    bw, pitch, _, x0 = geometry(7)
    t = x - OFF['BHC_X'] - x0 + (pitch - bw) // 2
    return min(max(t // pitch if t >= 0 else 0, 0), 6)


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


def row(top, bot, down=False):
    """A Most Played row without its art: its slice of the card (corners where it is the first or last row shown; down: the pressed fill) and the hairline on its last px row unless it is the last."""
    im = card(RH, top, bot, down)
    if not bot:
        for x in range(HAIR_X, W): im[RH - 1][x] = (255, *HAIR)
    return im


def art_box(x, y):
    """The pixel (x, y) of a row's bitmap is in the art's square."""
    return ART_X <= x < ART_X + ART and ART_Y <= y < ART_Y + ART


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


def total(tr, secs):
    """The total's (number, unit) pairs: "%d h %d min" cut at its %d's (the minutes two digits), or "%d min" under an hour."""
    m = (secs + 30) // 60
    f = tr('%d h %d min' if m >= 60 else '%d min')
    units = [u.strip(' ') for u in f.split('%d')[1:3]]
    nums = [str(m // 60), f'{m % 60:02d}'] if m >= 60 else [str(m)]
    return list(zip(nums, units))


def dur(tr, secs):
    """patch/lspage.c lsp_dur: "4 h 18 min", "2 h", "45 min" (to the minute)."""
    m = (secs + 30) // 60
    if m >= 60 and m % 60: return tr('%d h %d min').replace('%d', str(m // 60), 1).replace('%d', str(m % 60), 1)
    return fill(tr('%d h'), m // 60) if m >= 60 else fill(tr('%d min'), m)


def delta(tr, kind, secs, prev_secs, prev_plays):
    """The difference line: "1 h 20 min more than the week before", "… less than …", "The same as …"; "" when the period before has no listen."""
    if not prev_plays: return ''
    span = 'week' if kind == 0 else 'month'
    diff = abs(secs - prev_secs)
    if (diff + 30) // 60 == 0: return tr(f'The same as the {span} before')
    return tr(f'%s {"more" if secs > prev_secs else "less"} than the {span} before').replace('%s', dur(tr, diff))


def rank_alpha(x, y, a=255):
    """patch/lspage.c lsk_round: the alpha of pixel (x, y) of a song's or an album's art on the ranking page, its own alpha a cut by the ART_R rounded square (an artist's art comes round already)."""
    return int(a * BM.cover(x, y, 0, 0, ART, ART, ART_R) + 0.5)


def rank_row_at(y, n, row_h):
    """patch/lspage.c lsk_row_at: the ranking's row under y in the list's own coordinates (the scroll offset included) with n rows of row_h; -1 above, below or in an empty list."""
    return -1 if y < 0 or y >= n * row_h else y // row_h


def rank_queue(has, tapped):
    """patch/lspage.c lsk_play: the song ranks queued, in the ranked order (a song whose path was not read is left out), and whether the tapped rank is one of them."""
    return [i for i, h in enumerate(has) if h], bool(has[tapped])


def rank_rows(tr, top, song=False):
    """patch/lspage.c lsk_render's texts of a ranking (entries (secs, plays, name, sub)): a (rank, name, sub line, the figure in ink, the grey one under it) a row: the time heard over the plays, and for the
    songs (song: ranked by plays) the plays over the time heard; an artist's sub is ""."""
    rows = [(str(i + 1), name, sub, dur(tr, secs), fill(tr('%d play' if plays == 1 else '%d plays'), plays)) for i, (secs, plays, name, sub) in enumerate(top)]
    return [(r, n, s, b, a) if song else (r, n, s, a, b) for r, n, s, a, b in rows]


def days_labels(tr, first, days):
    """The day labels and the x of their centre in the item: a week's weekdays, a month's 1, 8, 15, 22, 29."""
    bw, pitch, _, x0 = geometry(days)
    idx = range(7) if days == 7 else [i for i in (0, 7, 14, 21, 28) if i < days]
    return [(tr(WDAY[(first + 4 + i) % 7]) if days == 7 else str(i + 1), BM.OFF['BHC_X'] + x0 + i * pitch + bw // 2) for i in idx]
