"""Idle Display in LVGL Now Playing (patch/lvplay.c, patch/lvgl/lvnow.c):
native fullscreen Album Cover (1), native fullscreen Idle Lyrics (4),
and visualizer dispatch for Cassette (2), Vinyl (3) and VU Meter (5),
plus Keep Screen On (idle_keep_awake) and clean teardown."""
from harness import *   # noqa: F401,F403

L = sibling('lvgl')
W, H = L.W, L.H
IDLE_FILE = '/mnt/data/m1plus/nowplaying-idle'
AWAKE_FILE = '/mnt/data/m1plus/nowplaying-awake'
COVER_MODE = pod.DATA['COVER_MODE'][0]
IDLE_TRAPS = ('tape_open_idle', 'vinyl_open_idle', 'vupage_open_idle')


class LVI(L.LVN):
    """LVN with hooks for idle visualizer dispatch and backlight reset tracking."""
    def __init__(self, **kw):
        super().__init__(**kw)
        self.idle_opens = []
        self.awake = []
        for n in IDLE_TRAPS:
            self.handlers[PSYMS[n]] = n

    def _hook(self, u, address, size, _):
        name = self.handlers.get(address, '')
        if name in IDLE_TRAPS:
            self.idle_opens.append(name)
            u.reg_write(UC_MIPS_REG_V0, 0)
            u.reg_write(UC_MIPS_REG_PC, u.reg_read(UC_MIPS_REG_RA))
            return
        r = super()._hook(u, address, size, _)
        if name == 'reset_poweroptions_timer':
            self.awake.append((u.reg_read(UC_MIPS_REG_A0), u.reg_read(UC_MIPS_REG_A1), u.reg_read(UC_MIPS_REG_A2)))
        return r


def set_idle(m, choice):
    """Configure Idle Display: 0 Off, 1 Cover, 2 Cassette, 3 Vinyl, 4 Lyrics, 5 VU."""
    if choice == 0:
        m.u.mem_write(COVER_MODE, b'\x00')
    else:
        m.u.mem_write(COVER_MODE, b'\x01')
        m.fs[IDLE_FILE] = f'{choice - 1}\n'.encode()


def open_np(choice=0, awake=False, lines=(), bare=False):
    """Open LVGL Now Playing on track 1, settled and playing."""
    m = LVI(bare=bare)
    m.lines = list(lines)
    set_idle(m, choice)
    if awake:
        m.fs[AWAKE_FILE] = b'1\n'
    m.album()
    m.tap_at(120, L.NP_ROW)
    m.settle()
    m.reports(1)
    m.tick(80)
    m.settle()
    m.did.clear()
    m.idle_opens.clear()
    m.awake.clear()
    return m


def idle_mode(m): return m.call(PSYMS['lvn_idle_mode'], count=2000)


def advance(m, ms, step=250):
    """Advance wall clock by `ms` milliseconds in `step` ms ticks."""
    for _ in range(ms // step):
        m.tick(1, us=step * 1000)


def off_tests(ctx):
    """idle_choice() == 0 (Off): 12 s of playback stays in normal Now Playing."""
    expect = ctx.expect
    m = open_np(choice=0)
    before = m.frame()
    advance(m, 12000)
    expect(idle_mode(m) == 0 and not m.idle_opens and m.frame() == before,
           f'Off: stays normal after 12 s (mode={idle_mode(m)}, opens={m.idle_opens})')
    m.destroy()
    expect(list(m.owned.values()) == [65536] and not m.bitmaps, f'Off: clean destroy ({list(m.owned.values())})')


def cover_tests(ctx):
    """idle_choice() == 1 (Album Cover): gating, 320x320 render, keep-awake, track change, tap exit, touch reset."""
    expect = ctx.expect
    green = L.rgba(10, 200, 30)
    red = L.rgba(200, 20, 30)

    # 1. Does NOT trigger when paused
    m = open_np(choice=1, awake=True)
    m.status = 3   # paused
    m.tick(30); m.settle()
    advance(m, 12000)
    expect(idle_mode(m) == 0 and not m.awake, f'paused: does not trigger idle cover (mode={idle_mode(m)})')

    # 2. Touch before 10 s resets countdown
    m.status = 2   # resume playing
    m.tick(30); m.settle()
    normal = m.frame()
    advance(m, 7000)
    expect(idle_mode(m) == 0, 'at 7 s playing: still normal')
    m.tap_at(160, 200)   # touch cover (resets idle timer)
    advance(m, 6000)
    expect(idle_mode(m) == 0, '6 s after touch (13 s total): touch reset the 10 s countdown')

    # 3. Triggers after 10 s of uninterrupted playing -> fullscreen 320x320 centered cover
    advance(m, 5000)
    m.settle()
    expect(idle_mode(m) == 1, f'after 10 s idle playing: enters LVN_IDLE_COVER (mode={idle_mode(m)})')
    f = m.frame()
    b = L.box(f, green)
    expect(f != normal and b and b[0] == 0 and b[2] == W - 1 and 65 <= b[1] <= 75 and 375 <= b[3] <= 385,
           f'renders centered 320x320 cover at y=65..384 ({b})')
    expect(m.px(160, 20) != L.rgba(255, 255, 255) and m.px(160, 420) != L.rgba(255, 255, 255),
           'grabber and controls are hidden')

    # 4. Keep Screen On resets backlight countdown while in idle cover
    advance(m, 2500)
    expect((0, 0, 1) in m.awake, f'Keep Screen On resets screen-off timer ({m.awake})')

    # 5. Rests without burning 60 FPS even as track position advances
    m.areas = []
    m.pt = (45, 200, 1)
    quiet = 0
    for _ in range(15):
        m.tick()
        quiet += not m.areas
    expect(quiet == 15 and not m.moving(), f'settled idle cover rests without redundant draws ({quiet}/15)')

    # 6. Wide art with the same green centre crop as track 1 must still reveal both red edges.
    L.alone(m, 2)
    L.change(m, 2, (200, 20, 30))
    edge = struct.pack('<I', red) * 50
    row = edge + struct.pack('<I', green) * 200 + edge
    m.images['file://' + m.COVER] = (300, 200, row * 200)
    m.tick(40); m.settle()
    f = m.frame()
    edges, centre = L.box(f, red), L.box(f, green)
    expect(idle_mode(m) == 1 and edges == (0, 118, 319, 330) and centre == (54, 118, 265, 330),
           f'idle track change fits the whole 3:2 cover ({edges}, {centre})')

    # 7. Tap anywhere (even over play button / grabber) exits cleanly without pressing buttons
    m.did.clear()
    m.tap_at(160, 420)
    m.settle()
    expect(idle_mode(m) == 0 and m.up() == 1 and not m.did,
           f'tap over play button exits idle cover without triggering play/pause (mode={idle_mode(m)}, did={m.did})')
    b_back = L.box(m.frame(), green)
    expect(not L.box(m.frame(), red) and b_back and b_back[0] == O['NP_ART_X'] and b_back[2] < W - 20,
           f'cover returns smoothly to normal Now Playing placement ({b_back})')

    # 8. Keep Screen On disabled: does not call reset_poweroptions_timer
    m.fs[AWAKE_FILE] = b'0\n'
    m.awake.clear()
    advance(m, 11000); m.settle()
    advance(m, 2500)
    expect(idle_mode(m) == 1 and not m.awake, f'Keep Screen On off: no backlight reset ({m.awake})')
    expect(L.box(m.frame(), red) == (0, 118, 319, 330), 're-entering idle restores the full wide cover')

    # Portrait art first loaded during normal playback: fit it only once idle begins.
    m.tap_at(160, 200); m.settle()
    L.change(m, 1, (10, 200, 30))
    ends = struct.pack('<I', red) * (200 * 50)
    m.images['file://' + m.COVER] = (200, 300, ends + struct.pack('<I', green) * (200 * 200) + ends)
    m.tick(40); m.settle()
    expect(not L.box(m.frame(), red), 'normal playback still uses the square centre crop')
    advance(m, 12000); m.settle()
    b = L.box(m.frame(), red)
    expect(idle_mode(m) == 1 and b == (53, 65, 265, 384), f'idle fits portrait art loaded before entry ({b})')

    # 9. Destroy while in idle cover: zero bitmap/heap leaks
    m.destroy()
    expect(list(m.owned.values()) == [65536] and not m.bitmaps,
           f'destroy while in idle cover frees everything ({list(m.owned.values())}, {m.bitmaps})')


def lyrics_tests(ctx):
    """idle_choice() == 4 (Lyrics): triggers after 10 s, vertical drag browses, short tap exits cleanly."""
    expect = ctx.expect
    green = L.rgba(10, 200, 30)

    m = open_np(choice=4, awake=True, lines=L.LINES)
    m.pt = (23, 200, 1); m.tick(40); m.settle()
    normal = m.frame()
    advance(m, 10500)
    m.settle()
    expect(idle_mode(m) == 2, f'after 10 s idle playing: enters LVN_IDLE_LYRICS (mode={idle_mode(m)})')
    f = m.frame()
    expect(f != normal and L.box(f, green) == (28, 28, 71, 71) and L.current(m) > 0,
           f'compact 44 px header + synced lyrics visible (cover={L.box(f, green)}, cur={L.current(m)})')
    advance(m, 2500)
    expect((0, 0, 1) in m.awake, f'Keep Screen On active in idle lyrics ({m.awake})')

    # Vertical drag browses lyrics without exiting idle lyrics
    before_drag = m.frame()
    L.drag(m, 160, 300, 140)
    m.point('up', 160, 140)
    m.tick(5)
    expect(idle_mode(m) == 2 and m.frame() != before_drag and not m.did,
           f'vertical drag browses lyrics without exiting or seeking (mode={idle_mode(m)}, did={m.did})')
    m.settle()

    # Short tap exits idle lyrics cleanly back to normal Now Playing without seeking
    m.did.clear()
    m.tap_at(160, 260)
    m.settle()
    expect(idle_mode(m) == 0 and m.up() == 1 and not m.did and L.box(m.frame(), green)[0] == O['NP_ART_X'],
           f'short tap exits idle lyrics back to cover without seeking (mode={idle_mode(m)}, did={m.did})')

    # Track without lyrics falls back to LVN_IDLE_COVER (instead of fullscreen "No lyrics"), tap exits cleanly
    m2 = open_np(choice=4, lines=())
    advance(m2, 10500); m2.settle()
    expect(idle_mode(m2) == 1, f'track without lyrics falls back to LVN_IDLE_COVER (mode={idle_mode(m2)})')
    m2.tap_at(160, 260); m2.settle()
    expect(idle_mode(m2) == 0 and m2.up() == 1, 'tap exits no-lyrics idle cover cleanly')

    # Destroy while in fallback idle cover: zero bitmap/heap leaks
    advance(m2, 10500); m2.settle()
    expect(idle_mode(m2) == 1, 're-entered fallback idle cover before destroy')
    m2.destroy()
    expect(list(m2.owned.values()) == [65536] and not m2.bitmaps,
           f'destroy in idle lyrics frees everything ({list(m2.owned.values())}, {m2.bitmaps})')
    m.destroy()
    expect(list(m.owned.values()) == [65536] and not m.bitmaps,
           f'clean destroy after idle lyrics exit ({list(m.owned.values())}, {m.bitmaps})')


def dispatch_tests(ctx):
    """idle_choice() == 2, 3, 5: dispatches Cassette, Vinyl, VU Meter after 10 s without spamming."""
    expect = ctx.expect
    for choice, fn in ((2, 'tape_open_idle'), (3, 'vinyl_open_idle'), (5, 'vupage_open_idle')):
        m = open_np(choice=choice)
        m.tap_at(160, 200); m.settle()
        advance(m, 9000)
        expect(not m.idle_opens, f'choice {choice}: nothing opened before 10 s ({m.idle_opens})')
        advance(m, 1500)
        expect(m.idle_opens == [fn], f'choice {choice}: dispatches {fn} after 10 s ({m.idle_opens})')
        # Subsequent ticks do not spam (idle_at was reset)
        advance(m, 5000)
        expect(m.idle_opens == [fn], f'choice {choice}: does not spam {fn} ({m.idle_opens})')
        m.destroy()
        expect(list(m.owned.values()) == [65536] and not m.bitmaps,
               f'choice {choice}: clean destroy ({list(m.owned.values())})')


SECTIONS = [off_tests, cover_tests, lyrics_tests, dispatch_tests]
