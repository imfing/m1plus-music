"""The listening history (patch/listens.c and its caller patch/scrobble.c, docs/modules/listens.md): on by default and apart from Scrobbling; a listen's line (the
play's start, the zone's offset, the seconds heard, the length, the tags, the path) in the local month's file; the seconds heard after it as "+" lines (the track left,
repeat one); local songs only; what writes nothing and is tried again; the switch; the boot hook. Read back through tools/listens_model.py. The compiled payload runs
under Unicorn with the stock calls mocked (scrobble.py's machines)."""
from harness import *   # noqa: F401,F403  (test/patch.py initialises the harness before loading a module)
import calendar
import listens_model as LM

SC = sibling('scrobble')
MB = sibling('minibar')
podcasts = SC.podcasts
SETTING, LOG, WALL = SC.HISTORY, SC.LOG, SC.WALL
DIR = '/mnt/mmc/.m1plus/listens'
PATH = '/mnt/mmc/Music/Kind of Blue/02 Freddie.flac'
note, play, song, tick = SC.note, SC.play, SC.song, SC.tick


def machine(cls=None, scrobbling=False, history=True, read=True):
    """Scrobbling off unless asked; the history's file absent (its default, on), or "0" when history is False; both read (as the first poll would) unless read
    is False."""
    m = SC.machine(cls, on=scrobbling, history=history)
    if read: m.call(PSYMS['listens_setting'], count=200000); m.calls = []
    return m


def files(m): return sorted(p for p in m.fs if p.startswith(DIR + '/'))
def plays(m, month): return LM.parse(m.fs.get(f'{DIR}/{month}', b''))
def month(t=WALL, tz=0): return LM.month_name(t, tz // 60)
def heard(m, r, ln=300, upto=160):
    note(m, r, 0, ln); play(m, r, 1, upto, ln)


def line_tests(ctx):
    """On by default; the line at the listen; the rest heard as a "+" line; Scrobbling's log untouched."""
    expect = ctx.expect
    m = machine(); r = song(m)
    expect(m.call(PSYMS['listens_setting'], count=200000) == 1, 'no setting file: on (the default)')
    note(m, r, 0, 300); play(m, r, 1, 149, 300)
    expect(not files(m), '149 s of 300: nothing yet')
    note(m, r, 150, 300, 1000)
    f = f'{DIR}/{month()}'
    expect(files(m) == [f] and m.fs[f].decode() == f'M1L1\n{WALL}\t0\t150\t300\tMiles Davis\tKind of Blue\tFreddie Freeloader\t{PATH}\t2\t0\n',
           f'at the listen (half of it): the magic line, then the line in the start\'s month ({files(m)}, {m.fs.get(f)!r})')
    expect(LOG not in m.fs, 'Scrobbling off: no scrobble log')
    play(m, r, 151, 300, 300)
    expect(m.fs[f].decode().count('\n') == 2, 'the rest of the track: nothing written while it plays')
    r2 = song(m, path='/mnt/mmc/Music/b.flac', title='Next'); note(m, r2, 0, 200, 1000)
    expect(m.fs[f].decode().endswith(f'\n+{WALL}\t150\n') and [(p.heard, p.title) for p in plays(m, month())] == [(300, 'Freddie Freeloader')],
           f'the next track: the 150 s heard after the line as one "+" line; the model sums 300 ({m.fs[f]!r})')
    # repeat one: the play before is over at the start again
    m = machine(); r = song(m); heard(m, r, 300, 200)
    note(m, r, 0, 300, 1000); again = m.wall; play(m, r, 1, 151, 300)
    ps = plays(m, month())
    expect([(p.start, p.heard) for p in ps] == [(WALL, 200), (again, 150)], f'back to the start mid-track: the first play gets its 50 s more, the second its own line ({ps})')
    m = machine(); r = song(m); heard(m, r, 300, 200); play(m, r, 201, 291, 300, step=10)
    note(m, r, 1, 300, 15000); again = m.wall - 1; play(m, r, 2, 151, 300)
    ps = plays(m, month())
    expect([(p.start, p.heard) for p in ps] == [(WALL, 300), (again, 150)], f'repeat one, looked at 9 s before the end and 1 s into the next play: the first play heard to its end ({ps})')
    # scrobbling on too: both, each once
    m = machine(scrobbling=True); r = song(m); heard(m, r)
    expect(len(SC.lines(m)) == 1 and len(plays(m, month())) == 1, 'Scrobbling on as well: one log line and one history line')
    # a seek, a pause: not heard
    m = machine(); r = song(m); note(m, r, 0, 300); play(m, r, 1, 150, 300); note(m, r, 290, 300, 1000); m.status = 3; note(m, r, 290, 300, 600000)
    r2 = song(m, path='/mnt/mmc/Music/b.flac'); note(m, r2, 0, 200, 1000)
    expect([p.heard for p in plays(m, month())] == [150] and m.fs[f'{DIR}/{month()}'].decode().count('+') == 0,
           'a seek to the end and ten minutes paused there: nothing more heard, no "+" line')
    # a pause, the queue's end: what was heard so far goes to the card then (a player switched off from there loses nothing)
    m = machine(); r = song(m); heard(m, r, 300, 200); f = f'{DIR}/{month()}'
    m.status = 3; note(m, r, 200, 300, 1000)
    expect(m.fs[f].decode().endswith(f'\n+{WALL}\t50\n'), f'a pause 50 s after the line: a "+" line with them ({m.fs[f]!r})')
    note(m, r, 200, 300, 60000); note(m, r, 200, 300, 60000)
    expect(m.fs[f].decode().count('+') == 1, 'still paused: nothing more written')
    m.status = 2; play(m, r, 201, 250, 300); note(m, 0, dt=1000)
    expect([p.heard for p in plays(m, month())] == [250] and m.fs[f].decode().count('+') == 2, f'played on, then no track (the queue\'s end): one more "+" line, 250 s in all ({m.fs[f]!r})')
    r2 = song(m, path='/mnt/mmc/Music/b.flac'); note(m, r2, 0, 200, 1000)
    expect(m.fs[f].decode().count('+') == 2, 'the next track after that: nothing left to add')
    # the queue's end with only Home's bar ticking (patch/minibar.c): its tick passes no track on too
    class HM(MB.BM, podcasts.PM): pass
    m = machine(HM); m.status = 2; r = song(m); m.start(); m.first(); heard(m, r, 300, 200); f = f'{DIR}/{month()}'
    m.play([], 0); tick(m, 1000); m.tick()
    expect(m.fs[f].decode().endswith(f'\n+{WALL}\t50\n'), f'Home\'s bar at the queue\'s end: the 50 s after the line go to the card ({m.fs.get(f)!r})')
    m = machine(); r = song(m); heard(m, r, 300, 200); f = f'{DIR}/{month()}'
    m.fail.add(('write', f)); m.status = 3; note(m, r, 200, 300, 1000); m.fail.discard(('write', f))
    m.status = 2; play(m, r, 201, 220, 300); m.status = 3; note(m, r, 220, 300, 1000)
    expect([p.heard for p in plays(m, month())] == [220] and m.fs[f].decode().endswith(f'\n+{WALL}\t70\n'), f'a "+" line that could not be written: its seconds go with the next one ({m.fs[f]!r})')
    # the track number and the CUE track's start: a CUE image's tracks share one path
    m = machine(); r = song(m, track=5, cue=1234); heard(m, r)
    expect([(p.track, p.cue) for p in plays(m, month())] == [(5, 1234)], f'track 5 of a CUE image: its number and its start in the line ({plays(m, month())})')
    m = machine(); r = song(m, track=0); heard(m, r)
    expect([(p.track, p.cue) for p in plays(m, month())] == [(0, 0)], 'no track number, a plain file: 0 and 0')
    # a file left without its last newline (a cut write): the next line still stands alone
    m = machine(); f = f'{DIR}/{month()}'; m.dirs.update(('/mnt/mmc/.m1plus', DIR)); m.fs[f] = b'M1L1\n123\t0\t15'
    r = song(m); heard(m, r)
    expect(m.fs[f].startswith(b'M1L1\n123\t0\t15\x18\n') and [p.heard for p in plays(m, month())] == [150], f'a cut line before: closed with the mark and a newline first, the listen kept ({m.fs[f]!r})')
    m = machine(); m.dirs.update(('/mnt/mmc/.m1plus', DIR)); m.fs[f] = b'M1L'
    r = song(m); heard(m, r)
    expect(m.fs[f].startswith(b'M1L\x18\n') and [p.heard for p in plays(m, month())] == [150], f'a cut magic line: closed the same way, the listens after it read ({m.fs[f]!r})')
    # the tag reader's start: the track before it extrapolated to its end (scrobble.py's rule) and its rest added
    m = machine(podcasts.ID3); pa, pb = '/mnt/mmc/Music/a/1.flac', '/mnt/mmc/Music/a/2.flac'
    ra = song(m, path=pa); m.parse(pa, record=ra, title='A', artist='Art', album='Alb'); note(m, ra, 150, 300, 150000)
    f = f'{DIR}/{month()}'; before = m.fs[f]; m.calls = []
    rb = song(m, path=pb); tick(m, 300000); m.parse(pb, record=rb, title='B', artist='Art', album='Alb')
    expect(m.fs[f] == before and not [c for c in m.calls if c[0] == 'open' and c[1] == f], 'the tag reader\'s start: its "+" line is left for the next poll (no file written under the hook)')
    note(m, rb, 0, 200, 1000)
    ps = plays(m, month())
    expect([(p.title, p.heard, p.path) for p in ps] == [('A', 300, pa)], f'first seen at 150 s, the next start 300 s later: the line at 150 s, then at the next poll 150 s to its end ({ps})')


def zone_tests(ctx):
    """The local calendar month and the zone's offset."""
    expect = ctx.expect
    jan31 = 1801436400   # 2027-01-31 23:00 UTC
    for tz, name, off in ((8 * 3600, '2027-02', 480), (-5 * 3600, '2027-01', -300), (0, '2027-01', 0), (int(5.5 * 3600), '2027-02', 330), (-12 * 3600, '2027-01', -720), (14 * 3600, '2027-02', 840)):
        m = machine(); m.wall = jan31; m.tz = tz; r = song(m); heard(m, r)
        ps = plays(m, name)
        expect(files(m) == [f'{DIR}/{name}'] and [(p.start, p.offset) for p in ps] == [(jan31, off)] and LM.month_name(jan31, off) == name,
               f'2027-01-31 23:00 UTC at UTC{off / 60:+g}: the file {name}, offset {off} min ({files(m)}, {ps})')
    m = machine(); m.wall = jan31 + 3540; r = song(m)   # 23:59 UTC
    note(m, r, 0, 300); play(m, r, 1, 160, 300)
    r2 = song(m, path='/mnt/mmc/Music/b.flac'); note(m, r2, 0, 300, 200000)
    expect(files(m) == [f'{DIR}/2027-01'] and [p.heard for p in plays(m, '2027-01')] == [300], 'a play over the month\'s end: its "+" line goes to the month of its start')


def skip_tests(ctx):
    """Local songs only; a short track; what is kept that the scrobble log refuses; what writes nothing and is tried again."""
    expect = ctx.expect
    for what, path in (('a podcast', '/mnt/mmc/Podcasts/Show/ep.mp3'), ('an audiobook', '/mnt/mmc/Audiobooks/Book/01.mp3'), ('a stream address', 'http://host/rest/stream.view?id=1&t=x'),
                       ('a downloaded Subsonic song', '/mnt/mmc/Subsonic/Artist/Album/01 Song.flac')):
        m = machine(); r = song(m, path=path); heard(m, r)
        expect(not files(m), f'{what}: not kept ({files(m)})')
    m = machine(); r = song(m); note(m, r, 0, 30); play(m, r, 1, 30, 30)
    expect(not files(m), 'a 30 s track heard to its end: not a listen')
    m = machine(); f = f'{DIR}/{month()}'; m.fail.add(('write', f)); r = song(m); tries = 0
    for p in range(0, 159):
        note(m, r, p, 300, 1000); tries += len([c for c in m.calls if c[0] == 'open' and c[1] == f])
        if p == 155: seen = tries
    expect(1 <= seen <= 2 and tries == seen, f'a line that cannot be written: not tried at every look ({seen} tries by 155 s, {tries} by 158 s)')
    m.fail.discard(('write', f)); play(m, r, 159, 175, 300)
    expect([p.heard for p in plays(m, month())] and len(plays(m, month())) == 1, 'LS_RETRY seconds later it is written, once')
    m = machine(); m.fail.add(('write', f)); r = song(m); note(m, r, 0, 300); play(m, r, 1, 155, 300)
    m.fail.discard(('write', f)); r2 = song(m, path='/mnt/mmc/Music/b.flac'); note(m, r2, 0, 200, 1000)
    expect([p.heard >= 155 for p in plays(m, month())] == [True], f'the play over before LS_RETRY has passed: a last try then ({plays(m, month())})')
    m = machine(); m.fail.add(('write', f)); r = song(m); note(m, r, 0, 300); play(m, r, 1, 155, 300); m.status = 3; note(m, r, 155, 300, 1000)
    m.fail.discard(('write', f)); m.status = 2; r2 = song(m, path='/mnt/mmc/Music/b.flac'); note(m, r2, 0, 200, 1000)
    expect([p.heard for p in plays(m, month())] == [155], f'paused, then the next track before LS_RETRY: a last try too, nothing added for the pause ({plays(m, month())})')
    for a in ('', 'Unknown'):
        m = machine(); r = song(m, artist=a); heard(m, r)
        expect([p.artist for p in plays(m, month())] == [a], f'artist {a!r}: kept (only scrobblers refuse it)')
    m = machine(); r = song(m, path='/mnt/mmc/Music/x\ty.flac', title='', artist='A\tB'); heard(m, r)
    expect([(p.artist, p.title, p.path) for p in plays(m, month())] == [('A B', 'x y', '')], f'a tab in a tag is a space; a path with one is written as "" ({plays(m, month())})')
    long = '/mnt/mmc/' + 'd/' * 600 + 'x.flac'
    m = machine(); r = song(m, path=long); heard(m, r)
    expect([p.path for p in plays(m, month())] == [''], 'a path over LS_PATH: ""')
    m = machine(); m.wall = 1000000; r = song(m); heard(m, r)
    expect(not files(m), 'a clock before 2020: nothing')
    m.wall = WALL; note(m, r, 161, 300, 11000)
    expect([p.start for p in plays(m, month())] == [WALL - 160], 'the clock set: the next look writes it, the start the wall clock less the time since second 0')
    for what in ('the kill switch', 'no card', 'the file cannot be opened', 'nothing written'):
        m = machine(); f = f'{DIR}/{month()}'
        if what == 'the kill switch': m.present.add('/mnt/mmc/m1plus-off')
        if what == 'no card': m.card_mounted = False
        if what == 'the file cannot be opened': m.fail.add(('open', f))
        if what == 'nothing written': m.fail.add(('write', f))
        r = song(m); heard(m, r)
        expect(not plays(m, month()), f'{what}: nothing kept, nothing crashes')
        m.present.discard('/mnt/mmc/m1plus-off'); m.card_mounted = True; m.fail.discard(('open', f)); m.fail.discard(('write', f))
        note(m, r, 161, 300, 11000); note(m, r, 162, 300, 1000)
        expect([p.heard for p in plays(m, month())] == [161], f'{what}, then fixed: written at the next look after LS_RETRY, once ({plays(m, month())})')


def setting_tests(ctx):
    """Settings > Library > Listening Stats: on by default, off writes nothing, saved atomically, read with Scrobbling's by the first poll."""
    expect = ctx.expect
    expect(pod_pages.ACT_LISTENS in pod_pages.SWITCH_ACTIONS and 'listening-history' in pod_pages.SETTING_FILES, 'a switch row, its file listed on Settings Files')
    m = machine(history=False); r = song(m)
    expect(m.call(PSYMS['listens_setting'], count=200000) == 0, '"0": off')
    m.calls = []; heard(m, r)
    expect(not files(m) and LOG not in m.fs, 'both off: no listen is written (the poll still asks the player, for Queue History: test/pod/qhist.py)')
    expect(m.call(PSYMS['listens_toggle'], count=3000000) == 1 and m.fs.get(SETTING) == b'1\n' and ('rename', SETTING + '.tmp', SETTING) in m.calls, 'the switch: on, saved atomically')
    note(m, r, 200, 300, 1000); play(m, r, 201, 351, 300)
    expect(len(plays(m, month())) == 1, 'on: from the first look after it, a listen')
    expect(m.call(PSYMS['listens_toggle'], count=3000000) == 0 and m.fs.get(SETTING) == b'0\n', 'again: off, saved as "0"')
    for data, on in ((b'0', 0), (b'0\n', 0), (b'1\n', 1), (b'', 1), (b'x', 1), (b'00', 1)):
        m = machine(read=False); m.fs[SETTING] = data
        expect(m.call(PSYMS['listens_setting'], count=200000) == on, f'{data!r}: {"on" if on else "off"} (only "0" or "0\\n" is off)')
    # off while Scrobbling is on: the play goes on for the log; the history writes nothing
    m = machine(scrobbling=True); r = song(m); note(m, r, 0, 300); play(m, r, 1, 100, 300)
    m.call(PSYMS['listens_toggle'], count=3000000); play(m, r, 101, 160, 300)
    expect(len(SC.lines(m)) == 1 and not files(m), 'History off mid-track, Scrobbling on: the track is still logged for scrobbling, nothing in the history')
    # off after the line, on again: only the seconds heard while it was on
    m = machine(scrobbling=True); r = song(m); heard(m, r, 300, 200); f = f'{DIR}/{month()}'
    m.call(PSYMS['listens_toggle'], count=3000000)
    expect(m.fs[f].decode().endswith(f'\n+{WALL}\t50\n'), f'History off 50 s after the line: those 50 s written first ({m.fs[f]!r})')
    play(m, r, 201, 260, 300); m.call(PSYMS['listens_toggle'], count=3000000); play(m, r, 261, 280, 300); m.status = 3; note(m, r, 280, 300, 1000)
    r2 = song(m, path='/mnt/mmc/Music/b.flac'); m.status = 2; note(m, r2, 0, 200, 1000)
    expect([p.heard for p in plays(m, month())] == [200] and m.fs[f].decode().count('+') == 1, f'off for 60 s, on again for 20 s, a pause, the next track: none of them added ({m.fs[f]!r})')
    # off with a stretch since the last look: that stretch is heard too (the next look would have counted it)
    m = machine(); r = song(m); heard(m, r, 300, 200); f = f'{DIR}/{month()}'
    tick(m, 30000); m.call(PSYMS['listens_toggle'], count=3000000)
    expect(m.fs[f].decode().endswith(f'\n+{WALL}\t80\n'), f'History off 30 s after the last look: the 30 s are in the "+" line ({m.fs[f]!r})')
    # off before the listen, on again: that play stays out, the next one is in
    m = machine(scrobbling=True); r = song(m); note(m, r, 0, 300); play(m, r, 1, 100, 300)
    m.call(PSYMS['listens_toggle'], count=3000000); play(m, r, 101, 140, 300); m.call(PSYMS['listens_toggle'], count=3000000); play(m, r, 141, 300, 300)
    expect(not files(m) and len(SC.lines(m)) == 1, 'History off and on again before the listen: that play is not in the history (its seconds count the time off)')
    r2 = song(m, path='/mnt/mmc/Music/b.flac', title='Next'); note(m, r2, 0, 200); play(m, r2, 1, 100, 200)
    expect([p.title for p in plays(m, month())] == ['Next'], 'the next track: in the history')
    # the same with Scrobbling off (the default): the play is kept, not counted again from the first look
    m = machine(); r = song(m, path='/mnt/mmc/Music/long.flac'); note(m, r, 0, 1200); play(m, r, 1, 250, 1200); f = f'{DIR}/{month()}'
    m.call(PSYMS['listens_toggle'], count=3000000); note(m, r, 260, 1200, 10000)
    m.call(PSYMS['listens_toggle'], count=3000000); play(m, r, 300, 600, 1200, step=10)
    ps = plays(m, month())
    expect([p.heard for p in ps] == [250], f'Scrobbling off, 1200 s: the line at 240 s, off at 250, on at 300, on to 600: one play of 250 s, no second line ({m.fs.get(f)!r})')
    m = machine(); r = song(m); note(m, r, 0, 300); play(m, r, 1, 20, 300)
    m.call(PSYMS['listens_toggle'], count=3000000); play(m, r, 21, 40, 300); m.call(PSYMS['listens_toggle'], count=3000000); play(m, r, 41, 300, 300)
    expect(not files(m), 'Scrobbling off, History off at 20 s and on at 40: that play is not in the history (as with Scrobbling on)')
    r2 = song(m, path='/mnt/mmc/Music/b.flac', title='Next'); note(m, r2, 0, 200); play(m, r2, 1, 100, 200)
    expect([p.title for p in plays(m, month())] == ['Next'], 'the next track: in the history')
    # Scrobbling on mid-play with the history on: that play is not logged, the next one is
    m = machine(); r = song(m); note(m, r, 0, 300); play(m, r, 1, 180, 300)
    m.call(PSYMS['scrobble_toggle'], count=3000000); play(m, r, 181, 300, 300)
    expect(not SC.lines(m) and len(plays(m, month())) == 1, 'Scrobbling on at 180 s of 300: no log line for that play')
    r2 = song(m, path='/mnt/mmc/Music/b.flac', title='Next'); note(m, r2, 0, 200); play(m, r2, 1, 100, 200)
    expect(len(SC.lines(m)) == 1 and 'Next' in SC.lines(m)[0], 'the next track: logged')
    m = machine(); r = song(m); note(m, r, 0, 300); play(m, r, 1, 60, 300)
    m.call(PSYMS['scrobble_toggle'], count=3000000); play(m, r, 61, 200, 300)
    expect(not SC.lines(m), 'Scrobbling on at 60 s, the listen at 150 s: not logged either (the seconds count the time before)')
    # Scrobbling off mid-track with the history on: the play goes on
    m = machine(scrobbling=True); r = song(m); note(m, r, 0, 300); play(m, r, 1, 100, 300)
    m.call(PSYMS['scrobble_toggle'], count=3000000); play(m, r, 101, 160, 300)
    expect(not SC.lines(m) and [p.heard for p in plays(m, month())] == [150], 'Scrobbling off mid-track, the history on: the play keeps its seconds, no log line')
    m = machine(); r = song(m); note(m, r, 0, 300); m.calls = []; play(m, r, 1, 20, 300)
    expect(not [c for c in m.calls if c[0] == 'open' and c[1] == SETTING], 'the file is read once, not by every poll')
    # the boot hook before any poll: nothing at all
    m = machine(podcasts.ID3, read=False); ra = song(m)
    m.parse('/mnt/mmc/Music/a/1.flac', record=ra, title='A', artist='Art', album='Alb')
    expect(not [c for c in m.calls if c[0] == 'open' and c[1] in (SETTING, SC.SETTING)] and not files(m), 'the tag reader\'s hook reads no file and writes nothing (it runs at boot)')


def model_tests(ctx):
    """tools/listens_model.py reads whole lines only."""
    expect = ctx.expect
    good = f'{WALL}\t60\t150\t300\tA\tB\tC\t/p\n'
    expect(LM.parse('') == [] and LM.parse('M1L2\n' + good) == [], 'no magic line: nothing')
    expect([p.path for p in LM.parse('M1L1\n' + good[:-3] + '\x18\n' + f'+{WALL}\t1\x18\n' + good)] == ['/p'] and [p.heard for p in LM.parse('M1\x18\n' + good)] == [150],
           'a line closed with the mark after a cut write (a listen, a "+"): skipped, however many fields it kept; a cut magic line: the lines after it read')
    expect([p.heard for p in LM.parse('M1L1\n' + good + f'+{WALL}\t20\n+{WALL + 1}\t5\nbroken\n+x\t1\n' + good[:-5])] == [170],
           'a "+" adds to its listen; one without a listen, a broken line and a cut last line are skipped')
    ps = LM.parse('M1L1\n' + good + good[:-1] + '\t7\t4410\n' + good[:-1] + '\t7\t4410\tlater\tfields\n')
    expect([(p.path, p.track, p.cue) for p in ps] == [('/p', 0, 0), ('/p', 7, 4410), ('/p', 7, 4410)], f'eight fields or more: the track and CUE start default to 0, later fields are ignored ({ps})')
    p = LM.parse('M1L1\n' + good)[0]
    expect(p.local().hour == (WALL // 3600 + 1) % 24 and LM.month_name(WALL, 60) == '2027-01', 'the start on the zone\'s wall clock')


RANK = 16 + 2 * O['LSS_NAME']   # struct ls_rank: secs, plays, month, off, name, sub
HEAD = 44 + 4 * 31 + 12         # struct ls_stats up to top[][]
STATS = HEAD + 3 * O['LSS_TOP'] * RANK
DAY = 86400


def utc(y, mo, d, h=0, mi=0): return calendar.timegm((y, mo, d, h, mi, 0))
def dayno(y, mo, d): return utc(y, mo, d) // DAY
def ln(start, off, heard, artist, album, title, path, length=300, track=0, cue=0):
    return f'{start}\t{off}\t{heard}\t{length}\t{artist}\t{album}\t{title}\t{path}\t{track}\t{cue}\n'


def reader(fs, card=True, kill=False):
    """A machine with the month files in fs ({"2026-11": text}) on the card, and files in the folder that are not month files."""
    m = podcasts.PM(); m.wall, m.clock = WALL, 1000
    for k, v in fs.items(): m.fs[f'{DIR}/{k}'] = v.encode() if isinstance(v, str) else v
    m.dirs.update(('/mnt/mmc/.m1plus', DIR)); m.fs[f'{DIR}/2031-01.tmp'] = m.fs[f'{DIR}/2031-1'] = m.fs[f'{DIR}/1999-x1'] = b'M1L1\n'
    m.card_mounted = card
    if kill: m.present.add('/mnt/mmc/m1plus-off')
    return m


def load(m, kind, day):
    """ls_stats_load's return and its struct as the model's dict."""
    out = m.alloc(STATS); m.u.mem_write(out, b'\xff' * STATS)
    ret = m.call(PSYMS['ls_stats_load'], a0=kind, a1=day, a2=out, count=400000000)
    w = lambda i: m.word(out + 4 * i)
    s32 = lambda v: v - (1 << 32) if v >> 31 else v
    d = dict(kind=w(0), first=s32(w(1)), days=w(2), flags=w(3), secs=w(4), plays=w(5), songs=w(6), artists=w(7), albums=w(8), prev_secs=w(9), prev_plays=w(10))
    d['day_secs'] = [w(11 + i) for i in range(31)]
    n = [w(42 + k) for k in range(3)]
    name = lambda a: bytes(m.u.mem_read(a, O['LSS_NAME'])).split(b'\0')[0].decode()
    d['top'], d['refs'] = [], []
    for k in range(3):
        rows = [out + HEAD + (k * O['LSS_TOP'] + j) * RANK for j in range(min(n[k], O['LSS_TOP']))]
        d['top'].append([(m.word(a), m.word(a + 4), name(a + 16), name(a + 16 + O['LSS_NAME'])) for a in rows])
        d['refs'].append(rows)
    return ret, d


def same(expect, m, fs, kind, day, what):
    """The payload's load against the model's on the same files; the result."""
    ret, got = load(m, kind, day)
    want = LM.stats({k: v.encode() if isinstance(v, str) else v for k, v in fs.items()}, kind, day)
    want['day_secs'] += [0] * (31 - want['days'])
    diff = [k for k in want if got[k] != want[k]]
    expect(ret == 0 and got['kind'] == kind and not diff, f'{what}: the payload as the model (differs: {[(k, got[k], want[k]) for k in diff]})')
    return got


def week_fixture():
    """The week of Monday 2026-11-30 to Sunday 2026-12-06 across two month files, the week before, a month of ranking cases."""
    a, b = '/mnt/mmc/Music/Kind of Blue/01 So What.flac', '/mnt/mmc/Music/Kind of Blue/02 Freddie.flac'
    cue = '/mnt/mmc/Music/Live/live.flac'
    t = utc(2026, 11, 30, 10)
    nov = ('M1L1\n'
           + ln(utc(2026, 11, 20, 9), 0, 200, 'Miles Davis', 'Kind of Blue', 'So What', a)                        # two weeks before: earlier data
           + ln(utc(2026, 11, 24, 9), 60, 180, 'Miles Davis', 'Kind of Blue', 'So What', a) + f'+{utc(2026, 11, 24, 9)}\t40\n'   # the week before
           + ln(utc(2026, 11, 29, 23, 30), 60, 150, 'Bill Evans', 'Waltz', 'Waltz for Debby', '/mnt/mmc/Music/Waltz/01.flac')   # Sunday UTC, Monday 00:30 at UTC+1
           + ln(utc(2026, 11, 29, 22), -60, 170, 'Bill Evans', 'Waltz', 'My Foolish Heart', '/mnt/mmc/Music/Waltz/02.flac')     # Sunday at UTC-1: the week before
           + ln(t, 0, 150, 'Miles Davis', 'Kind of Blue', 'So What', a) + ln(t + 400, 0, 160, 'Miles Davis', 'Kind of Blue', 'Freddie Freeloader', b)
           + f'+{t}\t150\n' + f'+{t + 400}\t1\n' + f'+{t + 400}\t-5\n' + f'+{t + 999}\t50\n'                        # "+" lines: to their listen, none without one, nothing negative
           + ln(t + 900, 0, 150, 'Miles Davis', 'Kind of Blue', 'So What', a)[:-9] + '\x18\n'                       # closed after a cut write
           + ln(t + 1000, 0, 120, 'Miles Davis', 'Live', 'Track 1', cue, cue=0) + ln(t + 1200, 0, 120, 'Miles Davis', 'Live', 'Track 2', cue, cue=44100 * 300)
           + ln(t + 1400, 0, 120, 'Miles Davis', 'Live', 'Track 1', cue, cue=0)                                     # a CUE image's tracks: path and CUE start
           + ln(t + 1600, 0, 200, '', '', 'no tags', '')                                                            # no artist, no album, no path
           + ln(t + 1800, 0, 100, 'Unknown', 'Unknown', 'Long path', '') + ln(t + 2000, 0, 100, 'Unknown', 'Unknown', 'Long path', '')   # the empty path: artist and title
           + ln(t + 2200, 0, 90, 'Various', 'Hits', 'Song A', '/mnt/mmc/Music/Hits/a.flac') + ln(t + 2400, 0, 90, 'Other', 'Hits', 'Song B', '/mnt/mmc/Music/Hits/b.flac')   # one folder: one album
           + ln(t + 2600, 0, 90, 'Third', 'Hits', 'Song C', '/mnt/mmc/Music/Other Hits/c.flac'))                   # the same name in another folder: another album
    cjk = '很长的歌名' * 20
    dec = ('M1L1\n'
           + ln(utc(2026, 12, 2, 8), 480, 310, '周杰伦', '范特西', cjk, '/mnt/mmc/Music/周杰伦/范特西/01.flac', track=1)
           + ln(utc(2026, 12, 6, 23), -300, 200, 'Tie', 'T', 'Tie A', '/mnt/mmc/Music/T/a.flac')                       # Monday UTC, Sunday 18:00 at UTC-5
           + ln(utc(2026, 12, 6, 10), 0, 200, 'Tie', 'T', 'Tie B', '/mnt/mmc/Music/T/b.flac')                          # same seconds, same plays: first added first
           + ln(utc(2026, 12, 6, 11), 0, 100, 'Tie', 'T', 'Tie C', '/mnt/mmc/Music/T/c.flac') + ln(utc(2026, 12, 6, 12), 0, 100, 'Tie', 'T', 'Tie C', '/mnt/mmc/Music/T/c.flac')   # same seconds, more plays: ahead
           + ln(utc(2026, 12, 7, 9), 0, 200, 'Next', 'N', 'Next week', '/mnt/mmc/Music/N/n.flac')                      # later data
           + ln(utc(2026, 12, 9, 9), 0, 200, 'Next', 'N', 'Cut', '/mnt/mmc/Music/N/c.flac')[:-20])                    # a cut last line
    return {'2026-11': nov, '2026-12': dec}


def stats_tests(ctx):
    """Listening Stats' reader (patch/lsstats.c) against tools/listens_model.py stats: a week across two month files, the week and month before, "+" lines, a cut
    line, zone offsets that move a listen to another local day, the empty path, CUE tracks, albums by folder, ties, long names, never a write."""
    expect = ctx.expect
    fs = week_fixture()
    m = reader(fs)
    for d in range(7):
        got = same(expect, m, fs, LM.WEEK, dayno(2026, 11, 30) + d, f'the week of Monday 2026-11-30, from day {d}')
    expect(got['first'] == dayno(2026, 11, 30) and got['days'] == 7 and got['flags'] == LM.EARLIER | LM.LATER, f'Monday to Sunday, data before and after ({got["first"]}, {got["flags"]})')
    secs = 150 + 150 + 150 + 161 + 120 * 3 + 200 + 100 * 2 + 90 * 3 + 310 + 200 + 200 + 200
    expect(got['secs'] == secs and got['plays'] == 17 and got['prev_secs'] == 180 + 40 + 170 and got['prev_plays'] == 2,
           f'the totals: "+" lines added, the cut line left out; the week before ({got["secs"]} of {secs}, {got["plays"]}, {got["prev_secs"]})')
    expect(got['day_secs'][0] == 150 + 150 + 150 + 161 + 360 + 200 + 200 + 270 and got['day_secs'][6] == 600 and got['day_secs'][2] == 310,
           f'per day: the UTC+1 listen on Monday, the UTC-5 one on Sunday ({got["day_secs"][:7]})')
    songs = [(s, p, n) for s, p, n, _ in got['top'][LM.SONG]]
    expect(songs[:3] == [(240, 2, 'Track 1'), (200, 2, 'Long path'), (200, 2, 'Tie C')] and songs[3] == (310, 1, LM.cut('很长的歌名' * 20)) and len(songs[3][2].encode()) <= O['LSS_NAME'] - 1 and songs[4] == (300, 1, 'So What'),
           f'songs by plays: two short plays ahead of one long one; a tie on plays: more seconds first; a long name cut on a character; a listen and its "+" line in one song ({songs[:5]})')
    expect([n for _, _, n in songs].index('Tie A') < [n for _, _, n in songs].index('Tie B'), f'a tie on plays and seconds: the first heard first ({songs})')
    artists = [(s, p, n) for s, p, n, _ in got['top'][LM.ARTIST]]
    expect(artists == sorted(artists, key=lambda a: (-a[0], -a[1])), f'artists by seconds heard ({artists})')
    expect(('Long path' in [n for _, _, n in songs]) and [(s, p) for s, p, n in songs if n == 'Long path'] == [(200, 2)] and [(s, p) for s, p, n in songs if n == 'Track 1'] == [(240, 2)],
           'the empty path: one song by artist and title; a CUE track by path and CUE start')
    albums = [(n, sub, s) for s, _, n, sub in got['top'][LM.ALBUM]]
    expect(got['albums'] == 7 and [s for n, _, s in albums if n == 'Hits'] == [180, 90] and not [a for a in albums if a[0] in ('', 'Unknown')],
           f'albums by tag and folder; empty and "Unknown" not one ({albums})')
    expect(got['artists'] == 7 and got['songs'] == 14, f'distinct artists and songs ({got["artists"]}, {got["songs"]})')
    for d in (dayno(2026, 11, 1), dayno(2026, 11, 30), dayno(2026, 12, 15), dayno(2026, 12, 31), dayno(2026, 10, 9)):
        same(expect, m, fs, LM.MONTH, d, f'the month of day {d}')
    for d in (dayno(2026, 11, 23), dayno(2026, 12, 7), dayno(2026, 11, 16), dayno(2026, 12, 14)):
        same(expect, m, fs, LM.WEEK, d, f'the week of day {d}')
    expect(not [c for c in m.calls if c[0] in ('write', 'rename', 'unlink', 'mkdir') or (c[0] == 'open' and c[2] & 3)] and all(m.fs[f'{DIR}/{k}'] == v.encode() for k, v in fs.items()),
           'read only: no file opened for writing, none changed')
    # the path of a ranking entry (its cover)
    ret, got = load(m, LM.WEEK, dayno(2026, 11, 30))
    buf = m.alloc(O['LS_PATH']); cue = m.alloc(4)
    paths = []
    for name in ('Track 2', 'Long path', 'Freddie Freeloader'):
        j = [n for _, _, n, _ in got['top'][LM.SONG]].index(name)
        r = m.call(PSYMS['ls_stats_path'], a0=got['refs'][LM.SONG][j], a1=buf, a2=O['LS_PATH'], a3=cue, count=2000000)
        paths.append((r, m.read_cstr(buf) if r == 0 else '', m.word(cue)))
    expect(paths == [(0, '/mnt/mmc/Music/Live/live.flac', 44100 * 300), ((1 << 32) - 1, '', 0), (0, '/mnt/mmc/Music/Kind of Blue/02 Freddie.flac', 0)],
           f'ls_stats_path: a CUE track\'s path and start; none for an empty path field ({paths})')


def period_tests(ctx):
    """Weeks from Monday, calendar months, the steps between them, today."""
    expect = ctx.expect
    m = reader({})
    bad = []
    for day in list(range(dayno(2027, 12, 20), dayno(2028, 3, 10))) + [dayno(2026, 11, 30), dayno(2100, 2, 28)]:
        for kind in (LM.WEEK, LM.MONTH):
            for d in (-1, 1):
                got, want = m.call(PSYMS['ls_stats_step'], a0=kind, a1=day, a2=d & 0xffffffff, count=20000), LM.step(kind, day, d)
                if got != want: bad.append((kind, day, d, got, want))
    expect(not bad, f'ls_stats_step as the model across years and a leap February ({bad[:4]})')
    expect(LM.period(LM.WEEK, dayno(2026, 12, 6)) == (dayno(2026, 11, 30), 7) and LM.period(LM.MONTH, dayno(2028, 2, 10)) == (dayno(2028, 2, 1), 29),
           'the model: Sunday 2026-12-06 in the week from Monday 11-30; February 2028 has 29 days')
    expect(LM.period(LM.LAST7, dayno(2026, 12, 7)) == (dayno(2026, 12, 1), 7) and LM.period(LM.LAST7, dayno(2026, 3, 2)) == (dayno(2026, 2, 24), 7), 'the model: the last 7 days end on the given day, across a month')
    for tz, want in ((0, WALL // DAY), (14 * 3600, (WALL + 14 * 3600) // DAY), (-12 * 3600, (WALL - 12 * 3600) // DAY)):
        m.tz = tz
        expect(m.call(PSYMS['ls_stats_today'], count=20000) == want, f'today at UTC{tz / 3600:+g}: the local day number')


def edge_tests(ctx):
    """An empty period, no card, the kill switch, a table past its cap, a broken file."""
    expect = ctx.expect
    day = dayno(2026, 11, 30)
    m = reader({})
    got = same(expect, m, {}, LM.MONTH, day, 'no files at all')
    expect(got['secs'] == got['plays'] == got['flags'] == 0 and got['top'] == [[], [], []], 'nothing, no earlier or later period')
    fs = {'2026-09': 'M1L1\n' + ln(utc(2026, 9, 2), 0, 100, 'A', 'B', 'C', '/p')}
    got = same(expect, reader(fs), fs, LM.WEEK, day, 'only an older month file')
    expect(got['flags'] == LM.EARLIER and got['secs'] == 0, f'an empty week with an earlier file ({got["flags"]})')
    fs = {'2027-03': 'M1L1\n'}
    got = same(expect, reader(fs), fs, LM.MONTH, day, 'only a later (empty) month file')
    expect(got['flags'] == LM.LATER, 'a later file: later')
    fs = {'2026-11': 'M1L2\n' + ln(utc(2026, 11, 30, 9), 0, 100, 'A', 'B', 'C', '/p'), '2026-12': 'M1\x18\n' + ln(utc(2026, 12, 1, 9), 0, 100, 'A', 'B', 'C', '/p') + 'x' * 3000 + '\n' + ln(utc(2026, 12, 1, 10), 0, 50, 'A', 'B', 'C', '/p')}
    got = same(expect, reader(fs), fs, LM.WEEK, day, 'a file without the magic line, a cut magic line, a line no writer writes')
    for what, kw in (('no card', dict(card=False)), ('the kill switch', dict(kill=True))):
        m = reader(week_fixture(), **kw)
        ret, got = load(m, LM.WEEK, day)
        expect(ret == (1 << 32) - 1 and got['secs'] == got['plays'] == got['flags'] == 0 and got['first'] == day and got['days'] == 7 and got['top'] == [[], [], []]
               and not [c for c in m.calls if c[0] in ('opendir', 'calloc') or (c[0] == 'open' and c[1].startswith(DIR))], f'{what}: -1, the struct cleared (its period set), no file looked at')
    m = reader({}); m.calloc_fail = True
    ret, got = load(m, LM.WEEK, day)
    expect(ret == (1 << 32) - 1 and got['secs'] == 0, 'no memory: -1')
    # past the artists' cap: the totals exact, the late new artists left out
    cap = O['LSS_ARTISTS']; t = utc(2026, 11, 2, 8)
    text = 'M1L1\n' + ''.join(ln(t + i * 60, 0, 100 + (i % 7), f'Artist {i}', 'One', f'Song {i}', f'/mnt/mmc/Music/One/{i}.flac') for i in range(cap + 6)) + ln(t + 99999, 0, 5000, 'Artist 3', 'One', 'Song 3', '/mnt/mmc/Music/One/3.flac') + ln(t + 99999 + 600, 0, 9000, 'Artist late', 'One', 'Late', '/mnt/mmc/Music/One/late.flac')
    fs = {'2026-11': text}
    got = same(expect, reader(fs), fs, LM.MONTH, day, f'{cap + 7} artists')
    expect(got['flags'] & LM.CAPPED and got['artists'] == cap and got['plays'] == cap + 8 and got['songs'] == cap + 7 and got['top'][LM.ARTIST][0][2] == 'Artist 3' and 'Artist late' not in [n for _, _, n, _ in got['top'][LM.ARTIST]]
           and [n for _, _, n, _ in got['top'][LM.SONG][:2]] == ['Song 3', 'Late'], f'the artists\' table full: capped, the totals and songs exact, an old artist still adds, a late one is left out ({got["artists"]}, {got["flags"]})')


SECTIONS = [line_tests, zone_tests, skip_tests, setting_tests, model_tests, stats_tests, period_tests, edge_tests]
