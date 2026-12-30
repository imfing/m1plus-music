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
    expect(L.kept(m) == [65536] and not m.bitmaps,
           f'destroy while in idle cover frees everything ({L.kept(m)}, {m.bitmaps})')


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
    expect(L.kept(m2) == [65536] and not m2.bitmaps,
           f'destroy in idle lyrics frees everything ({L.kept(m2)}, {m2.bitmaps})')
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


HI_TMP = '/tmp/m1plus-npcover.jpg'
WORKER_SYMS = ('cc_build_open', 'cc_build_add_aspect', 'cc_build_add_dur', 'cc_build_dur', 'cc_build_start',
               'cc_build_done', 'cc_build_total', 'cc_build_stop', 'cc_build_busy', 'cc_build_stalled')


class LVIW(LVI):
    """LVI with a scripted shared cover worker to test 320 px extraction for 280 px and fullscreen covers."""
    def __init__(self, dur=False, **kw):
        super().__init__(**kw)
        for n in WORKER_SYMS:
            self.handlers[PSYMS[n]] = n
        self.w_held = self.w_other = self.w_stalled = False
        self.w_dur = dur
        if dur:
            self.handlers[PSYMS['dur_song']] = 'dur_song'
            self.present.add('/tmp/mmc_add')
        self.w_done = self.w_total = 0
        self.w_jobs = []
        self.w_stops = 0

    def _hook(self, u, address, size, _):
        name = self.handlers.get(address, '')
        if name == 'dur_song':
            u.reg_write(UC_MIPS_REG_V0, 0xffffffff)
            u.reg_write(UC_MIPS_REG_PC, u.reg_read(UC_MIPS_REG_RA))
            return
        if name not in WORKER_SYMS:
            return super()._hook(u, address, size, _)
        a0, a1, a2, a3 = (u.reg_read(r) for r in (UC_MIPS_REG_A0, UC_MIPS_REG_A1, UC_MIPS_REG_A2, UC_MIPS_REG_A3))
        ret = 0
        if name == 'cc_build_busy':
            ret = int(self.w_held or self.w_other)
        elif name == 'cc_build_open':
            if not (self.w_held or self.w_other):
                self.w_held, self.w_done, self.w_total, ret = True, 0, 0, 1
                self.w_stalled = False
        elif name == 'cc_build_add_aspect':
            if self.w_held and a3 in (2, 3):
                self.w_jobs.append((self.read_cstr(a0), self.read_cstr(a1), a2, a3))
                self.w_total, ret = 1, 1
        elif name == 'cc_build_add_dur':
            if self.w_held and self.w_dur:
                self.w_total += 1
                ret = 1
        elif name == 'cc_build_dur':
            ret = 0
        elif name == 'cc_build_start':
            ret = int(self.w_held and self.w_total > 0)
            if not ret:
                self.w_held = False
        elif name == 'cc_build_done':
            ret = self.w_done
        elif name == 'cc_build_total':
            ret = self.w_total
        elif name == 'cc_build_stalled':
            ret = int(self.w_stalled)
        elif name == 'cc_build_stop':
            self.w_stops += 1
            self.w_held, self.w_done, self.w_total = False, 0, 0
        u.reg_write(UC_MIPS_REG_V0, ret & 0xffffffff)
        u.reg_write(UC_MIPS_REG_PC, u.reg_read(UC_MIPS_REG_RA))

    def finish_hi(self, w, h, pixels):
        """Publish a finished 320 px transient image from the scripted worker."""
        self.present.add(HI_TMP)
        self.files[HI_TMP] = len(pixels)
        self.images['file://' + HI_TMP] = (w, h, pixels)
        self.w_done = 1


def pattern_rgba(w, h):
    """High-contrast 1 px pattern so any unintended scaling/blur is detectable bit-for-bit."""
    out = bytearray(w * h * 4)
    for y in range(h):
        for x in range(w):
            i = (y * w + x) * 4
            out[i] = (x * 7 + y * 3) & 255
            out[i + 1] = (x * 5 + y * 11) & 255
            out[i + 2] = (x ^ y) & 255
            out[i + 3] = 255
    return bytes(out)


def open_np_w(choice=1, bare=False):
    m = LVIW(bare=bare)
    set_idle(m, choice)
    m.album()
    m.w_stops = 0
    m.tap_at(120, L.NP_ROW)
    m.settle()
    m.reports(1)
    m.tick(40)
    m.settle()
    return m


def hires_cover_tests(ctx):
    """320 px background cover extraction sharpens Status Bar off (280 px) and Idle Display Album Cover (320 px)."""
    expect = ctx.expect
    pat320 = pattern_rgba(320, 320)
    pat_px = lambda x, y: struct.unpack_from('<I', pat320, (y * 320 + x) * 4)[0]

    # 1. Status Bar OFF (bare=True, 280 px): starts 320 px worker during normal Now Playing, upgrades 280 px cover
    #    in-place (no slide-in turn), and reuses the same file for 1:1 320x320 fullscreen Idle Cover without re-running.
    m = open_np_w(choice=1, bare=True)
    expect(len(m.w_jobs) == 1 and m.w_jobs[0][1:] == (HI_TMP, 320, O['COVER_SRC_FOLDER']),
           f'bare=True (280 px) requests 320 px cover immediately ({m.w_jobs})')
    m.finish_hi(320, 320, pat320)
    m.tick(5)
    early_l, early_r = m.px(20, 140), m.px(299, 140)
    m.settle()
    green = L.rgba(10, 200, 30)
    expect(not m.w_held and m.w_stops == 1 and early_l == m.px(20, 140) and early_r == m.px(299, 140) and early_l != green,
           f'worker stopped and upgraded in-place without a slide-in turn ({early_l:#x}/{early_r:#x})')
    expect(m.px(160, 140) != green and m.px(80, 90) != m.px(200, 200),
           f'280 px cover upgraded in-place from 320 px source ({m.px(160, 140):#x})')
    # Enter Idle Cover: reuses HI_TMP without starting another worker job and renders bit-exact 320x320 1:1 pixels
    advance(m, 10500); m.settle()
    expect(idle_mode(m) == 1 and len(m.w_jobs) == 1,
           f'entering Idle Cover reuses 320 px file without re-running worker (jobs={len(m.w_jobs)})')
    # With Status Bar off, IDLE_COVER_Y = 50 -> cover spans y=50..369, x=0..319
    samples = [(0, 0), (1, 0), (159, 159), (160, 160), (319, 0), (319, 319)]
    bad = [(x, y, m.px(x, 50 + y), pat_px(x, y)) for x, y in samples if m.px(x, 50 + y) != pat_px(x, y)]
    expect(not bad, f'bare=True fullscreen Idle Cover is 1:1 bit-exact 320x320 ({bad[:2]})')
    m.destroy()
    expect(HI_TMP not in m.present and list(m.owned.values()) == [65536] and not m.bitmaps,
           f'destroy cleans up transient file and heap ({HI_TMP in m.present}, {list(m.owned.values())})')

    # 2. Status Bar ON (bare=False, 264 px): does NOT run worker during normal playback, runs on entering Idle Cover,
    #    and upgrades fullscreen cover to bit-exact 320x320 1:1 pixels at y=65..384.
    m = open_np_w(choice=1, bare=False)
    expect(not m.w_jobs, f'bare=False (264 px 1:1) does not start 320 px worker during normal playback ({m.w_jobs})')
    advance(m, 10500); m.settle()
    expect(idle_mode(m) == 1 and len(m.w_jobs) == 1 and m.w_jobs[0][1:] == (HI_TMP, 320, O['COVER_SRC_FOLDER']),
           f'entering Idle Cover starts 320 px worker ({m.w_jobs})')
    m.finish_hi(320, 320, pat320)
    m.tick(10); m.settle()
    bad = [(x, y, m.px(x, 65 + y), pat_px(x, y)) for x, y in samples if m.px(x, 65 + y) != pat_px(x, y)]
    expect(not bad, f'bare=False fullscreen Idle Cover upgrades to 1:1 bit-exact 320x320 ({bad[:2]})')

    # Non-square 320x240 hi-res art on track change in Idle Cover renders 1:1 centred (y=105..344)
    pat240 = pattern_rgba(320, 240)
    p240 = lambda x, y: struct.unpack_from('<I', pat240, (y * 320 + x) * 4)[0]
    L.alone(m, 2)
    L.change(m, 2, (200, 20, 30))
    m.tick(40); m.settle()
    expect(len(m.w_jobs) == 2 and HI_TMP not in m.present, 'track change unlinks old 320 px file and queues new track')
    m.finish_hi(320, 240, pat240)
    m.tick(10); m.settle()
    bad2 = [(x, y, m.px(x, 105 + y), p240(x, y)) for x, y in ((0, 0), (160, 120), (319, 239))
            if m.px(x, 105 + y) != p240(x, y)]
    expect(not bad2, f'non-square 320x240 Idle Cover renders 1:1 centred ({bad2[:2]})')
    m.destroy()
    expect(list(m.owned.values()) == [65536] and not m.bitmaps, 'clean destroy after non-square hi-res idle cover')

    # 3. Busy worker: waits without stopping the other page's worker, then runs once free.
    m = LVIW(bare=True)
    m.w_other = True
    set_idle(m, 0)
    m.album(); m.tap_at(120, L.NP_ROW); m.settle(); m.reports(1); m.tick(40); m.settle()
    expect(not m.w_jobs and m.w_stops == 0, 'busy worker: waits and never stops another page\'s worker')
    m.w_other = False
    m.tick(30); m.settle()
    expect(len(m.w_jobs) == 1, f'starts 320 px job once worker becomes free ({m.w_jobs})')

    # Track change mid-job stops our worker without leaking, and same-track sig change drops stale file.
    m.finish_hi(320, 320, pat320)
    m.tick(10); m.settle()
    expect(HI_TMP in m.present, 'hi-res file present after finish')
    # Simulate Find Cover & Lyrics replacing stock's /tmp/externpic.jpg (same track, different file size)
    m.files[m.COVER] = 9999
    m.images['file://' + m.COVER] = (264, 264, bytes((10, 30, 220, 255)) * (264 * 264))
    m.tick(30); m.settle()
    expect(len(m.w_jobs) == 2 and HI_TMP not in m.present,
           f'same-track cover replacement drops stale 320 px file and re-extracts ({len(m.w_jobs)})')

    # Source 5 (.downpic cache): never starts a 320 px job
    L.alone(m, 2)
    m.setword(pod.DATA['COVER_SRC'][0], 5)
    m.parsed(2)
    m.tick(40); m.settle()
    expect(len(m.w_jobs) == 2 and not m.w_held, 'source 5 (.downpic): stops old job and starts no 320 px job')

    # Small art (worker finishes with no file): stops cleanly and does not retry endlessly
    L.alone(m, 1)
    m.reports(1, (10, 200, 30))
    m.tick(40); m.settle()
    expect(len(m.w_jobs) == 3, 'track 1 queues 320 px job')
    m.w_done = 1   # finished with no HI_TMP written (source < 320 px)
    m.tick(40); m.settle()
    expect(not m.w_held and len(m.w_jobs) == 3, 'small art: stops cleanly and does not keep retrying')
    m.destroy()
    expect(list(m.owned.values()) == [65536] and not m.bitmaps, 'clean destroy after edge-case checks')

    # 4. Album page's CC_DURATIONS job finishes while Now Playing stands over it -> lvt_worker_poll() reaps it and
    #    releases the shared worker so Now Playing gets its 320 px cover.
    m = LVIW(bare=True, dur=True)
    set_idle(m, 0)
    m.album(); m.tick(40)
    expect(m.w_held and m.w_total > 0 and not m.w_jobs,
           f'album page holds shared worker for durations (held={m.w_held}, total={m.w_total})')
    m.tap_at(120, L.NP_ROW); m.settle(); m.reports(1); m.tick(40); m.settle()
    expect(not m.w_jobs and m.w_held, 'while album durations run, Now Playing waits for the worker')
    m.w_done = m.w_total   # duration worker completes while Now Playing is on top
    m.tick(30); m.settle()
    expect(len(m.w_jobs) == 1 and m.w_jobs[0][1:] == (HI_TMP, 320, O['COVER_SRC_FOLDER']),
           f'finished album duration job is reaped under Now Playing and 320 px cover starts ({m.w_jobs})')
    m.finish_hi(320, 320, pat320)
    m.tick(10); m.settle()
    expect(m.px(160, 140) != green and not m.w_held, 'Now Playing upgrades to 320 px cover after reaping album worker')
    m.destroy()
    expect(list(m.owned.values()) == [65536] and not m.bitmaps, 'clean destroy after album duration handoff')

    # 5. Same-album track change with identical stock cover bytes keeps the 320 px cover without triggering a slide-in
    #    turn animation or redundant extraction (both at 280 px normal and 320 px fullscreen Idle Cover).
    m = LVIW(bare=True)
    set_idle(m, 1)
    m.album(); m.w_stops = 0
    m.tap_at(120, L.NP_ROW); m.settle()
    m.fs[m.COVER] = b'same-album-cover-bytes-v1'
    m.reports(1); m.tick(40); m.settle()
    m.finish_hi(320, 320, pat320)
    m.tick(10); m.settle()
    ptr_before = m.word(m.word(PSYMS['now']) + 12)
    px_before = (m.px(80, 90), m.px(160, 140), m.px(240, 200))
    expect(len(m.w_jobs) == 1 and px_before[1] != green, 'track 1 upgraded to sharp 320->280 cover')
    # Track 2 of the same album: stock writes the exact same bytes (flat green 264x264 in image cache)
    L.alone(m, 2)
    m.reports(2, (10, 200, 30))
    m.tick(40); m.settle()
    expect(m.word(m.word(PSYMS['now']) + 12) == ptr_before and (m.px(80, 90), m.px(160, 140), m.px(240, 200)) == px_before,
           'same-album track change keeps sharp 280 px buffer with zero slide-in turn animation')
    expect(len(m.w_jobs) == 1 and HI_TMP in m.present,
           f'same-album track change reuses 320 px file without re-running worker (jobs={len(m.w_jobs)})')
    # Enter Idle Cover on track 2: reuses HI_TMP bit-exact 1:1
    advance(m, 10500); m.settle()
    bad = [(x, y, m.px(x, 50 + y), pat_px(x, y)) for x, y in samples if m.px(x, 50 + y) != pat_px(x, y)]
    expect(idle_mode(m) == 1 and not bad and len(m.w_jobs) == 1,
           f'idle cover on same-album track 2 renders 1:1 without re-extraction ({bad[:2]}, jobs={len(m.w_jobs)})')
    # Track 3 of the same album while ALREADY in Idle Cover: stays bit-exact 1:1 with zero turn animation
    L.alone(m, 3)
    m.reports(3, (10, 200, 30))
    m.tick(40); m.settle()
    bad3 = [(x, y, m.px(x, 50 + y), pat_px(x, y)) for x, y in samples if m.px(x, 50 + y) != pat_px(x, y)]
    expect(m.word(m.word(PSYMS['now']) + 12) == ptr_before and not bad3 and len(m.w_jobs) == 1,
           f'same-album track 3 in Idle Cover keeps 1:1 cover with zero turn ({bad3[:2]}, jobs={len(m.w_jobs)})')
    # Track 4 with DIFFERENT cover bytes: drops old HI_TMP, switches cover, and starts a new 320 px job
    m.fs[m.COVER] = b'different-album-cover-bytes-v2'
    L.alone(m, 4)
    m.reports(4, (200, 20, 30))
    m.tick(40); m.settle()
    expect(m.word(m.word(PSYMS['now']) + 12) != ptr_before and HI_TMP not in m.present and len(m.w_jobs) == 2,
           f'different cover bytes drop old 320 px file, switch cover, and queue new job (jobs={len(m.w_jobs)})')
    m.destroy()
    expect(list(m.owned.values()) == [65536] and not m.bitmaps, 'clean destroy after same-album track change checks')


def same_cover(m, i):
    """The player goes on to track i, whose cover file has the same bytes."""
    L.alone(m, i); m.reports(i); m.tick(40); m.settle()


def open_busy(busy):
    m = LVIW(bare=True)
    m.w_other = busy
    set_idle(m, 0)
    m.album(); m.tap_at(120, L.NP_ROW); m.settle()
    m.fs[m.COVER] = b'same-album-cover-bytes-v1'
    m.reports(1); m.tick(40); m.settle()
    return m


def hires_wait_tests(ctx):
    """A track that never got the worker says nothing about the next one's cover; a source without a sharper picture does."""
    expect = ctx.expect
    m = open_busy(True)
    advance(m, 8000); m.w_other = False
    m.tick(40)
    expect(not m.w_jobs, 'the worker busy for 8 s: this track keeps the cover it has')
    same_cover(m, 2)
    expect(len(m.w_jobs) == 1, f'the next track with the same cover asks again ({m.w_jobs})')
    m.w_done = 1   # (finished without a file: the source is small)
    m.tick(40); same_cover(m, 3)
    expect(len(m.w_jobs) == 1 and not m.w_held, f'a source without a sharper picture is not read again for the next ({m.w_jobs})')


def hires_stall_tests(ctx):
    """An extraction given up on says nothing about the source: the next track with the same cover asks again."""
    expect = ctx.expect
    for watchdog in (True, False):
        what = "the worker's watchdog" if watchdog else "the page's own limit"
        m = open_busy(False)
        if watchdog:
            m.w_stalled, m.w_done = True, m.w_total   # (a stalled set reads as finished)
            m.tick(40)
        else:
            advance(m, 11000)
        expect(len(m.w_jobs) == 1 and not m.w_held, f'{what} ends the job, and the same track does not start another ({m.w_jobs})')
        same_cover(m, 2)
        expect(len(m.w_jobs) == 2, f'{what}: the next track with the same cover asks again ({m.w_jobs})')
        m.destroy()


def put_away(m, how):
    """Out of sight for a minute: LVGL off (another page in front), or the screen off and on again."""
    if how == 'page':
        m.call(PSYMS['lvp_sleep'], a0=0, count=20000000)
        m.us += 60000000
        m.call(PSYMS['lvp_wake'], count=200000000)
    else:
        m.screen(False); advance(m, 60000, step=1000); m.screen(True)


def hires_sleep_tests(ctx):
    """The wait for the worker starts over after the page was put away or the screen was off."""
    expect = ctx.expect
    for how, busy, what in (('page', False, 'a job stopped'), ('page', True, 'a wait cut'), ('screen', True, 'a wait cut')):
        m = open_busy(busy)
        jobs = len(m.w_jobs)
        put_away(m, how)
        m.w_other = True
        advance(m, 1500); m.w_other = False
        m.tick(60)
        expect(len(m.w_jobs) == jobs + 1, f'{how}: {what}: the worker busy for a moment after it is waited for ({jobs}, {len(m.w_jobs)})')
    m = open_busy(True)
    advance(m, 8000); put_away(m, 'screen'); m.w_other = False
    m.tick(60)
    expect(len(m.w_jobs) == 1, f'a wait that ended before the screen went off starts over after it ({m.w_jobs})')
    m = open_busy(False)
    m.screen(False); m.tick(5)
    m.finish_hi(320, 320, pattern_rgba(320, 320)); advance(m, 60000, step=1000)
    m.screen(True); m.tick(60); m.settle()
    expect(len(m.w_jobs) == 1 and not m.w_held and m.px(160, 140) != L.rgba(10, 200, 30),
           f'a job that finished with the screen off is shown, not run again ({m.w_jobs})')


def hires_stack_tests(ctx):
    """Now Playing over Now Playing: the 320 px file is of one of them, and the other neither shows nor removes it."""
    expect = ctx.expect
    over = 0x24310000
    pat320 = pattern_rgba(320, 320)
    samples = [(0, 0), (159, 159), (319, 319)]
    exact = lambda m: all(m.px(x, 50 + y) == struct.unpack_from('<I', pat320, (y * 320 + x) * 4)[0] for x, y in samples)

    def push(m):
        m.windows['m1plus_lvgl'] = over
        r = m.call(PSYMS['lvplay_open_page'], a0=0, count=L.BIG)
        m.top_main = over; m.tick(40); m.settle(); m.tick(40)
        return r

    def end(m, win):
        fn, cx = m.bound[(win, O['EVT_DESTROY'])]
        m.call(fn, a0=cx, a1=0, count=L.BIG)

    m = open_np_w(choice=1, bare=True)
    m.finish_hi(320, 320, pat320); m.tick(10); m.settle()
    expect(push(m) == 0 and len(m.w_jobs) == 2, f'a second player over the first asks for its own ({m.w_jobs})')
    m.finish_hi(320, 320, pat320); m.tick(10); m.settle()
    end(m, over); m.top_main = L.WIN; m.tick(40); m.settle(); m.tick(40)
    expect(len(m.w_jobs) == 3, f'closed, it took the file along: the first asks again ({m.w_jobs})')
    m.finish_hi(320, 320, pat320); m.tick(10); m.settle()
    advance(m, 10500); m.settle()
    expect(idle_mode(m) == 1 and exact(m), 'and its Album Cover is sharp')
    m.destroy()

    m = open_np_w(choice=1, bare=True)
    m.finish_hi(320, 320, pat320); m.tick(10); m.settle()
    push(m); m.finish_hi(320, 320, pat320); m.tick(10); m.settle()
    end(m, L.WIN)
    expect(HI_TMP in m.present, 'the first closed under the second leaves the file of the second')
    advance(m, 10500); m.settle()
    expect(idle_mode(m) == 1 and exact(m) and len(m.w_jobs) == 2, f'whose Album Cover is sharp ({m.w_jobs})')
    end(m, over)
    expect(HI_TMP not in m.present, 'and which removes it')


def hires_fit_tests(ctx):
    """Album Cover left while the 320 px job runs (status bar on): the page lets go of the fitted picture that is freed."""
    expect = ctx.expect
    m = open_np_w(choice=1, bare=False)
    m.images['file://' + m.COVER] = (264, 198, bytes((10, 200, 30, 255)) * (264 * 198))
    L.alone(m, 2); m.files[m.COVER] = 7777
    m.setword(m.songs[2] + O['REC_ALBUM'], m.alloc(4)); m.play(m.songs, 2); m.parsed(2)
    m.tick(40); m.settle()
    advance(m, 10500); m.settle()
    fits = [a for a, n in m.owned.items() if n == 320 * 240 * 4]
    holds = lambda p: any(m.word(PSYMS['now'] + o) == p for o in range(0, 1024, 4))
    expect(idle_mode(m) == 1 and len(m.w_jobs) == 1 and len(fits) == 1 and holds(fits[0]), f'Album Cover shows the fitted picture ({fits}, {m.w_jobs})')
    m.tap_at(160, 200); m.settle()
    m.finish_hi(320, 240, pattern_rgba(320, 240))
    m.tick(40); m.settle()
    expect(fits[0] not in m.owned and not holds(fits[0]), 'the picture is freed and the page does not point to it')


SECTIONS = [off_tests, cover_tests, lyrics_tests, dispatch_tests, hires_cover_tests, hires_wait_tests, hires_stall_tests,
            hires_sleep_tests, hires_stack_tests, hires_fit_tests]
