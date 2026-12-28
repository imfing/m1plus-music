"""Manual shots, Daily Mix (chapter 2): the Home section and the Daily Mix page (tools/preview/preview_manual.py). Real frames of the build
(manual_frames.py); the mix is a hand-picked set of the sample library's songs."""
import manual_frames as F, manual_sample as M
from manual_frames import live
from manual_shots_home import home

ALB = {a[0]: a for a in M.ALBUMS}
ARTISTS = ['Miles Davis', 'Radiohead', 'Fleetwood Mac']
TONES = [ALB[n][4] for n in ('Kind of Blue', 'OK Computer', 'Rumours')]
# (album, track index): the mix's songs in play order
PICKS = [('Kind of Blue', 2), ('OK Computer', 2), ('Rumours', 0), ('Blue', 4), ('Abbey Road', 2), ('Random Access Memories', 2), ('The Dark Side of the Moon', 1),
         ('Nevermind', 2), ("What's Going On", 0), ('Pet Sounds', 1)]


def mix(m):
    """Today's mix and its card art on the card."""
    import harness, pod_dailymix as X, pod_mix
    D = harness.sibling('dailymix'); rows = [m.by[a][1][i] for a, i in PICKS]; seed = 0x0badf00d
    m.fs[D.MIX] = D.mix_file(tones=[X.tone_prep(t) for t in TONES], names=ARTISTS, paths=[m.read_cstr(m.word(r + harness.O['REC_PATH'])) for r in rows], aseed=seed)
    art = X.art([X.tone_prep(t) for t in TONES], seed)[0]; m.fs[D.ART] = pod_mix.dump_art([X.rgb565(px) for row in art for px in row], seed)
    m.wall = D.WALL


@live
def daily_mix_home(h):
    """Home scrolled down to the Made for You card."""
    m = home(h, mix=mix); F.drag(m, 380, 150); return F.rest(m)


@live
def daily_mix(h):
    m = home(h, mix=mix, recent=()); X = h.sibling('lvmix')
    m.windows['m1plus_lvgl'] = X.OVER; m.call(h.PSYMS['dailymix_home_tap'], a0=0, count=X.H.BIG); m.top_main = X.OVER; F.rest(m)
    F.drag(m, 380, 260); return F.rest(m)


SHOTS = {'daily-mix-home': daily_mix_home, 'daily-mix': daily_mix}
