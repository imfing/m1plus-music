"""LVGL Now Playing sleep/wake state preservation across Control Center pull-down:
   Lyrics view, Fullscreen Lyrics, Track Info, Queue (including scroll offset),
   and clean reset on fresh open after lvp_drop()."""
from harness import *   # noqa: F401,F403

L = sibling('lvgl')
BIG = 200000000
LYRICS = [(0, 'First line of lyrics'), (5, 'Second line of lyrics'), (10, 'Third line of lyrics'),
          (15, 'Fourth line of lyrics'), (20, 'Fifth line of lyrics')]


def open_cc_and_dismiss(m):
    """Open LVGL Control Center overlay over the current page, then dismiss it and wake the page below."""
    cc_win = m.alloc(0x80)
    m.u.mem_write(cc_win, bytes(0x80))
    m.setword(cc_win + 8, 320)
    m.setword(cc_win + 12, 450)
    m.windows['m1plus_lvgl'] = cc_win
    r = m.call(PSYMS['pd_open_dialog'], a0=m.cstr('dialog/dropdown_dialog'), count=BIG)
    m.top_main = cc_win
    m.settle()
    cc_up = m.call(PSYMS['lvcc_is_open'], count=100000)
    m.call(PSYMS['lvh_on_destroy'], a0=cc_win, a1=0, count=20000000)
    m.window = m.top_main = L.WIN
    m.tick(2)
    return r, cc_up


def sleep_wake_lyrics_tests(ctx):
    """Sleep/wake across Control Center preserves Lyrics, Fullscreen Lyrics, and Track Info without slide animation."""
    expect = ctx.expect
    m = L.playing(lines=LYRICS)
    # 1. Swipe to Lyrics (side 1, not fullscreen)
    m.swipe(270, 50, 8, y=200)
    m.settle()
    expect(m.call(PSYMS['lvn_side'], count=10000) == 1 and m.call(PSYMS['lvn_full'], count=10000) == 0,
           'swiped to Lyrics side 1')
    # No hard-edged dark scrim step across the lyrics viewport top boundary (y 77 -> 78, left margin x=4)
    ly_f = m.frame()
    ly_jump = max(abs(ly_f[(77 * 320 + 4) * 4 + c] - ly_f[(78 * 320 + 4) * 4 + c]) for c in range(3))
    expect(ly_jump <= 6, f'no dark scrim edge step at top of lyrics viewport (jump={ly_jump})')

    r, cc_up = open_cc_and_dismiss(m)
    expect(r == 0 and cc_up == 1, f'Control Center opened over Lyrics ({r}, {cc_up})')
    expect(m.up() == 1 and m.call(PSYMS['lvn_side'], count=10000) == 1
           and m.call(PSYMS['lvn_full'], count=10000) == 0,
           f'wake restores Lyrics side 1 immediately (up={m.up()}, side={m.call(PSYMS["lvn_side"], count=10000)}, full={m.call(PSYMS["lvn_full"], count=10000)})')

    # 2. Tap fullscreen lyrics toggle (MORE_X=254..298, DISC_Y=306..350 -> (276, 328))
    m.settle()
    m.tap_at(276, 328)
    m.settle()
    expect(m.call(PSYMS['lvn_side'], count=10000) == 1 and m.call(PSYMS['lvn_full'], count=10000) == 1,
           'entered Fullscreen Lyrics')

    r, cc_up = open_cc_and_dismiss(m)
    expect(r == 0 and cc_up == 1, f'Control Center opened over Fullscreen Lyrics ({r}, {cc_up})')
    expect(m.up() == 1 and m.call(PSYMS['lvn_side'], count=10000) == 1
           and m.call(PSYMS['lvn_full'], count=10000) == 1,
           f'wake restores Fullscreen Lyrics immediately (side={m.call(PSYMS["lvn_side"], count=10000)}, full={m.call(PSYMS["lvn_full"], count=10000)})')

    # 3. Exit fullscreen lyrics by tapping body, swipe to Track Info (side 2)
    m.settle()
    m.tap_at(160, 200)
    m.settle()
    m.swipe(270, 50, 8, y=200)
    m.settle()
    expect(m.call(PSYMS['lvn_side'], count=10000) == 2 and m.call(PSYMS['lvn_full'], count=10000) == 0,
           'swiped to Track Info side 2')

    r, cc_up = open_cc_and_dismiss(m)
    expect(r == 0 and cc_up == 1, f'Control Center opened over Track Info ({r}, {cc_up})')
    expect(m.up() == 1 and m.call(PSYMS['lvn_side'], count=10000) == 2
           and m.call(PSYMS['lvn_full'], count=10000) == 0,
           f'wake restores Track Info side 2 immediately (side={m.call(PSYMS["lvn_side"], count=10000)})')

    # 4. Dismiss Now Playing -> lvp_drop() clears saved wake state; fresh open starts on cover (side 0)
    m.settle()
    m.tap_at(160, 20)
    m.settle()
    expect(m.up() == 0, 'Now Playing closed cleanly')
    m.tap_at(290, 25)
    m.settle()
    expect(m.up() == 1 and m.call(PSYMS['lvn_side'], count=10000) == 0
           and m.call(PSYMS['lvn_full'], count=10000) == 0,
           f'fresh Now Playing open starts on cover (side={m.call(PSYMS["lvn_side"], count=10000)})')
    m.destroy()
    expect(not m.bitmaps, f'Lyrics sleep/wake frees all bitmaps ({m.bitmaps})')


def sleep_wake_queue_tests(ctx):
    """Sleep/wake across Control Center preserves Queue open state and scroll offset snapped immediately."""
    expect = ctx.expect
    m = L.playing(tracks=24)
    m.install_libcstl()
    # Open Queue via Queue button at (288, 420)
    m.tap_at(288, 420)
    m.settle()
    expect(m.call(PSYMS['lvk_on'], count=10000) == 1 and m.call(PSYMS['lyq_up'], count=10000) == 1,
           'Queue opened over Now Playing')

    # Scroll Queue down and let it settle
    m.drag(400, 120, 10, hold=8)
    m.settle()
    saved_off = m.call(PSYMS['lyq_off'], count=10000)
    expect(saved_off > 60, f'Queue scrolled down before Control Center ({saved_off})')

    # Pull down Control Center and dismiss it
    r, cc_up = open_cc_and_dismiss(m)
    expect(r == 0 and cc_up == 1, f'Control Center opened over Queue ({r}, {cc_up})')
    woke_on = m.call(PSYMS['lvk_on'], count=10000)
    woke_up = m.call(PSYMS['lyq_up'], count=10000)
    woke_shown = m.call(PSYMS['lyq_shown'], count=10000)
    woke_off = m.call(PSYMS['lyq_off'], count=10000)
    expect(m.up() == 1 and woke_on == 1 and woke_up == 1 and woke_shown == 256 and abs(woke_off - saved_off) <= 2,
           f'wake restores Queue snapped open at saved offset (on={woke_on}, up={woke_up}, shown={woke_shown}, off={woke_off} vs {saved_off})')

    # Close Queue & Now Playing, reopen fresh -> Queue stays closed
    m.settle()
    m.tap_at(160, 12)
    m.settle()
    m.tap_at(160, 20)
    m.settle()
    expect(m.up() == 0 and m.call(PSYMS['lvk_on'], count=10000) == 0, 'Queue and Now Playing closed')
    m.tap_at(290, 25)
    m.settle()
    expect(m.up() == 1 and m.call(PSYMS['lvk_on'], count=10000) == 0 and m.call(PSYMS['lyq_up'], count=10000) == 0,
           'fresh Now Playing open does not reopen Queue')
    m.destroy()
    expect(not m.bitmaps, f'Queue sleep/wake frees all bitmaps ({m.bitmaps})')


def inplace_cover_tests(ctx):
    """Writing new pixels in-place into the same cover pointer + lvn_changed(1) rebuilds thumb and ambient background."""
    expect = ctx.expect
    m = L.playing()
    m.reports(1); m.tick(40); m.settle()
    # Read current cover pointer directly from lvp.m.cover (now.m->cover)
    cover_ptr = m.word(m.word(PSYMS['now']) + 12)   # lvn_model: title(0), artist(4), small(8), cover(12)
    art_side = m.word(m.word(PSYMS['now']) + 20)    # lvn_model: side(16), art(20)
    expect(cover_ptr != 0 and art_side > 0, f'Now Playing has active cover buffer ({cover_ptr:#x}, {art_side})')
    def thumb_center():
        return struct.unpack('<I', bytes(m.u.mem_read(PSYMS['lvn_thumb'] + (22 * 44 + 22) * 4, 4)))[0]
    # Overwrite cover pixels IN-PLACE with bright red, call lvn_changed(1)
    m.u.mem_write(cover_ptr, bytes((230, 20, 20, 255)) * (art_side * art_side))
    m.call(PSYMS['lvn_changed'], a0=1, count=BIG)
    m.tick(40); m.settle()
    amb_r, th_r = m.call(PSYMS['lvn_top'], count=10000), thumb_center()
    # Overwrite the EXACT SAME cover_ptr IN-PLACE with bright blue, call lvn_changed(1)
    m.u.mem_write(cover_ptr, bytes((20, 20, 230, 255)) * (art_side * art_side))
    m.call(PSYMS['lvn_changed'], a0=1, count=BIG)
    m.tick(40); m.settle()
    amb_b, th_b = m.call(PSYMS['lvn_top'], count=10000), thumb_center()
    expect(amb_r != amb_b and th_r != th_b and (amb_b & 0xff) > (amb_b >> 16 & 0xff) and (amb_r >> 16 & 0xff) > (amb_r & 0xff),
           f'in-place cover rewrite updates ambient & thumb (red={amb_r:#x}/{th_r:#x}, blue={amb_b:#x}/{th_b:#x})')
    # Cover corners: rounded (r=12) on normal Now Playing, square (r=0) on fullscreen Idle Cover (320x320 at y=33)
    blue = struct.unpack('<I', bytes((20, 20, 230, 255)))[0]
    expect(m.px(28, O['NP_ART_Y']) != blue and m.px(160, O['NP_ART_Y'] + 100) == blue,
           f'normal Now Playing cover clips rounded corners ({m.px(28, O["NP_ART_Y"]):#x})')
    m.call(PSYMS['lvn_idle_set'], a0=1, count=BIG); m.tick(40); m.settle()
    expect(m.px(0, 33) == blue and m.px(319, 33) == blue,
           f'fullscreen Idle Cover has square 0 px corners flush to screen edges ({m.px(0, 33):#x}, {m.px(319, 33):#x})')
    m.destroy()


def idle_lyrics_fallback_tests(ctx):
    """Idle Display Lyrics falls back to Idle Cover when track has no lyrics, and exits cleanly after track change."""
    expect = ctx.expect
    COVER_MODE = pod.DATA['COVER_MODE'][0]
    IDLE_FILE = '/mnt/data/m1plus/nowplaying-idle'

    def advance(m, ms, step=250):
        for _ in range(ms // step):
            m.tick(1, us=step * 1000)

    # 1. Track with no lyrics: Idle Display Lyrics (4) falls back to LVN_IDLE_COVER (1)
    m = L.playing(lines=())
    m.u.mem_write(COVER_MODE, b'\x01')
    m.fs[IDLE_FILE] = b'3\n'   # IDLE_LYRICS -> idle_choice() == 4
    advance(m, 10500); m.settle()
    expect(m.call(PSYMS['lvn_idle_mode'], count=2000) == 1,
           f'no-lyrics track falls back to LVN_IDLE_COVER ({m.call(PSYMS["lvn_idle_mode"], count=2000)})')
    m.tap_at(160, 260); m.settle()
    expect(m.call(PSYMS['lvn_idle_mode'], count=2000) == 0 and m.up() == 1,
           'tap exits fallback idle cover cleanly')
    m.destroy()

    # 2. Track with lyrics enters LVN_IDLE_LYRICS (2); changing to a track without lyrics keeps idle & tap exits cleanly
    m2 = L.playing(lines=LYRICS)
    m2.u.mem_write(COVER_MODE, b'\x01')
    m2.fs[IDLE_FILE] = b'3\n'
    advance(m2, 10500); m2.settle()
    expect(m2.call(PSYMS['lvn_idle_mode'], count=2000) == 2,
           f'track with lyrics enters LVN_IDLE_LYRICS ({m2.call(PSYMS["lvn_idle_mode"], count=2000)})')
    m2.lines = []
    L.alone(m2, 2)
    L.change(m2, 2, (200, 20, 30))
    m2.tick(40); m2.settle()
    expect(m2.call(PSYMS['lvn_idle_mode'], count=2000) == 2,
           'track change without lyrics keeps LVN_IDLE_LYRICS cleanly')
    m2.tap_at(160, 260); m2.settle()
    expect(m2.call(PSYMS['lvn_idle_mode'], count=2000) == 0
           and m2.call(PSYMS['lvn_side'], count=10000) == 0
           and m2.call(PSYMS['lvn_full'], count=10000) == 0,
           'tap exits idle lyrics cleanly back to cover after track change')
    m2.destroy()

    # 3. Screen off for >10 s while playing must NOT pop Idle Display immediately on wake
    m3 = L.playing(lines=())
    m3.u.mem_write(COVER_MODE, b'\x01')
    m3.fs[IDLE_FILE] = b'0\n'   # IDLE_COVER (idle_choice() == 1 -> LVN_IDLE_COVER)
    m3.screen(False)
    advance(m3, 12000, step=500)
    m3.screen(True)
    advance(m3, 1000, step=250)
    expect(m3.call(PSYMS['lvn_idle_mode'], count=2000) == 0,
           f'waking after 12 s screen-off does not immediately fire Idle Display ({m3.call(PSYMS["lvn_idle_mode"], count=2000)})')
    m3.destroy()


def unlock_snap_tests(ctx):
    """Returning from lock screen or waking from dark after a track change snaps immediately to the new cover with no turn animation."""
    expect = ctx.expect
    red = struct.unpack('<I', bytes((220, 20, 20, 255)))[0]
    blue = struct.unpack('<I', bytes((20, 20, 230, 255)))[0]
    green = struct.unpack('<I', bytes((30, 200, 20, 255)))[0]
    cy = O['NP_ART_Y'] + 100

    def fg(m, win):
        cb = m.bound.get((win, O['EVT_WINDOW_TO_FG']))
        if cb:
            m.call(cb[0], a0=cb[1], a1=0, count=BIG)

    # 1. Lock screen covered Now Playing (bare=True, ambient strip over status bar): track changed while locked -> EVT_WINDOW_TO_FG snaps cover AND status bar strip on frame 0
    m = L.playing(lines=(), bare=True)
    L.change(m, 0, (220, 20, 20))
    m.tick(40); m.settle()
    win = m.top_main
    strip_before = L.over_page(m)
    expect(m.px(160, cy) == red and strip_before is not None,
           f'initial track shows red cover and ambient strip ({m.px(160, cy):#x})')
    lock_win = m.alloc(0x80)
    m.top_main = lock_win
    m.tick(1)
    L.alone(m, 2)
    L.change(m, 2, (20, 20, 230))
    m.top_main = win
    fg(m, win)
    strip_after = L.over_page(m)
    row = L.W * 4
    near = lambda a, b: max(abs(p - q) for p, q in zip(a, b)) <= 12
    expect(m.px(160, cy) == blue and m.call(PSYMS['lvn_holding'], count=2000) == 0,
           f'unlock with ready cover renders new cover on frame 0 without turn animation (px={m.px(160, cy):#x}, hold={m.call(PSYMS["lvn_holding"], count=2000)})')
    expect(strip_after is not None and strip_after != strip_before and near(strip_after[29 * row:], m.frame()[:row]),
           'unlock updates status bar ambient strip synchronously to match new song top row')
    m.destroy()

    # 2. Stock cover still BUSY on unlock -> old red cover gone immediately, and full-res arrival snaps with no turn animation
    m2 = L.playing(lines=())
    L.change(m2, 0, (220, 20, 20))
    m2.tick(40); m2.settle()
    win2 = m2.top_main
    lock_win2 = m2.alloc(0x80)
    m2.top_main = lock_win2
    m2.tick(1)
    L.alone(m2, 2)
    m2.play(m2.songs, 2)
    m2.setword(pod.DATA['COVER_SRC'][0], O['COVER_SRC_BUSY'])
    m2.top_main = win2
    fg(m2, win2)
    expect(m2.px(160, cy) != red and m2.call(PSYMS['lvn_holding'], count=2000) == 0,
           f'unlock while cover busy clears stale red cover without animation (px={m2.px(160, cy):#x})')
    m2.reports(2, (30, 200, 20))
    m2.tick(2, us=250_000)
    expect(m2.px(160, cy) == green and m2.call(PSYMS['lvn_holding'], count=2000) == 0,
           f'deferred cover arrival snaps in place with no turn animation (px={m2.px(160, cy):#x}, hold={m2.call(PSYMS["lvn_holding"], count=2000)})')
    m2.destroy()

    # 3. Screen off -> track changes -> wake without lock screen (lvh_on_dark / lvh_on_wake) snaps before first paint
    m3 = L.playing(lines=())
    L.change(m3, 0, (220, 20, 20))
    m3.tick(40); m3.settle()
    m3.call(PSYMS['lvh_on_dark'], count=10_000)
    m3.screen(False)
    L.alone(m3, 2)
    L.change(m3, 2, (20, 20, 230))
    m3.call(PSYMS['lvh_on_wake'], count=BIG)
    m3.screen(True)
    expect(m3.px(160, cy) == blue and m3.call(PSYMS['lvn_holding'], count=2000) == 0,
           f'direct wake without lock screen renders new cover on frame 0 without turn animation (px={m3.px(160, cy):#x})')
    m3.destroy()

    # 4. Shuffle / Play button passing rec=NULL to lvp_play starts full-size playing on frame 0 (never shrunk/paused)
    m4 = L.LVN()
    m4.fs['/mnt/data/m1plus/nowplaying-shrink'] = b'1\n'
    m4.status = 0   # player not reporting MB_PLAYING yet: frame 0 state must come from lvp_open_state / lvp_started
    m4.album()
    m4.point('down', O['AH_SHUF_X'] + 22, O['AH_BTN_Y'] + 22); m4.tick(2)
    m4.point('up', O['AH_SHUF_X'] + 22, O['AH_BTN_Y'] + 22); m4.tick(2)
    now_m = m4.word(PSYMS['now'])
    playing0, shrunk0, stopped0 = m4.word(now_m + 40), m4.word(now_m + 44), m4.word(now_m + 64)
    expect(now_m != 0 and playing0 == 1 and shrunk0 == 0 and stopped0 == 0,
           f'shuffle with Cover Shrink opens immediately in playing full-size state on frame 0 (playing={playing0}, shrunk={shrunk0}, stopped={stopped0})')
    m4.destroy()

    # 5. Back-to-back coverless tracks unlocked while BUSY still decode full-res placeholder once BUSY clears
    m6 = L.playing(lines=())
    m6.setword(pod.DATA['COVER_SRC'][0], 0)
    m6.tick(4, us=600_000); m6.settle()
    now6 = m6.word(PSYMS['now'])
    expect(m6.word(now6 + 12) != 0, 'first coverless track decoded full-res placeholder into lvp.m.cover')
    win6 = m6.top_main
    m6.top_main = m6.alloc(0x80); m6.tick(1)
    L.alone(m6, 2)
    m6.play(m6.songs, 2)
    m6.setword(pod.DATA['COVER_SRC'][0], O['COVER_SRC_BUSY'])
    m6.top_main = win6
    fg(m6, win6)
    expect(m6.word(now6 + 12) == 0, 'unlock while BUSY temporarily clears lvp.m.cover')
    m6.setword(pod.DATA['COVER_SRC'][0], 0)
    m6.tick(4, us=250_000)
    expect(m6.word(now6 + 12) != 0,
           'second coverless track decodes full-res placeholder once BUSY ends instead of staying on blurry small cover')
    m6.destroy()

    # 6. Direct screen wake (lvh_on_dark / lvh_on_wake) on a non-Now-Playing list does NOT run page->front(),
    #    backs off to 4000 ms idle dark period without reading the touch panel, uses 1000 ms while playing,
    #    and immediately retimes back to LVH_TICK_MS (8 ms) on wake.
    m7 = L.LVG()
    m7.fs[L.PANEL] = b''
    m7.playlist()
    m7.play_status = 3  # paused / not playing
    m7.call(PSYMS['lvh_on_dark'], count=10_000)
    m7.screen(False)
    m7.calls = []
    m7.tick(1)
    expect(m7._lvh_period == 4000,
           f'idle screen-off tick backs off lvh timer to 4000 ms ({m7._lvh_period})')
    expect(not any(c[0] == 'read' for c in m7.calls),
           f'idle screen-off tick does not read touch panel ({m7.calls})')
    m7.play_status = O['MB_PLAYING']
    m7.tick(1)
    expect(m7._lvh_period == 1000,
           f'playing screen-off tick uses 1000 ms dark period ({m7._lvh_period})')
    m7.play_status = 3
    m7.tick(1)
    expect(m7._lvh_period == 4000,
           f'paused screen-off tick returns to 4000 ms idle dark period ({m7._lvh_period})')
    m7.calls = []
    m7.call(PSYMS['lvh_on_wake'], count=BIG)
    wake_calls = list(m7.calls)
    wake_period = m7._lvh_period
    expect(not any(c[0] in ('loadLocalClassList', 'toolsQueryDbTable') for c in wake_calls),
           f'direct screen wake on playlist without Now Playing does not re-query SQLite ({wake_calls[:6]})')
    expect(wake_period == 8,
           f'direct screen wake on non-Now-Playing page retimes timer to 8 ms ({wake_period})')
    m7.screen(True)
    m7.tick(2)
    # Covered LVGL page (e.g. fullscreen Vinyl under Lock Screen): lvh_on_wake restores timer even while !m1_is_top
    win7 = m7.top_main
    m7.top_main = m7.alloc(0x80)
    m7.call(PSYMS['lvh_on_dark'], count=10_000)
    m7.screen(False)
    m7.tick(1)
    expect(m7._lvh_period == 4000, f'covered screen-off LVGL page enters 4000 ms dark period ({m7._lvh_period})')
    m7.call(PSYMS['lvh_on_wake'], count=BIG)
    expect(m7._lvh_period == 8, f'lvh_on_wake restores LVGL timer even while lock screen still covers it ({m7._lvh_period})')
    m7.top_main = win7
    m7.screen(True)
    m7.destroy()

    # 6b. Late (> 6 s) cover arrival with same COVER_SRC & transient BUSY both refresh cover instead of staying stale
    m8 = L.playing(lines=())
    L.change(m8, 0, (220, 20, 20))
    m8.tick(40); m8.settle()
    expect(m8.px(160, cy) == red, f'track 0 starts red ({m8.px(160, cy):#x})')
    # Switch to track 2 while COVER_PARSED stays on track 0 and COVER_SRC stays COVER_SRC_FOLDER for > 6 s
    L.alone(m8, 2)
    m8.play(m8.songs, 2)
    m8.tick(2, us=250_000)
    m8.us += 7_000_000
    m8.tick(2, us=250_000)
    # Stock finally finishes track 2 cover (> 6 s later) with the same COVER_SRC_FOLDER
    m8.reports(2, (30, 200, 20))
    m8.tick(4, us=250_000); m8.settle()
    expect(m8.px(160, cy) == green,
           f'late (> 6 s) track cover arrival with same COVER_SRC replaces old cover (px={m8.px(160, cy):#x})')
    # Transient COVER_SRC_BUSY -> same COVER_SRC_FOLDER invalidates settled cover cache
    m8.setword(pod.DATA['COVER_SRC'][0], O['COVER_SRC_BUSY'])
    m8.tick(2, us=250_000)
    m8.reports(2, (20, 20, 230))
    m8.tick(4, us=250_000); m8.settle()
    expect(m8.px(160, cy) == blue,
           f'COVER_SRC_BUSY invalidates cover cache so same-source reload shows new blue cover (px={m8.px(160, cy):#x})')
    m8.destroy()

    # 7. Server track with cached cover decodes immediately without waiting LVP_NONE_MS (2 s)
    m5 = L.playing(lines=())
    srv_path = '/mnt/mmc/.m1plus/sb/cover/srv-cached.jpg'
    m5.fs[srv_path] = b'\xff\xd8' + b'S' * 600
    m5.images['file://' + srv_path] = (240, 240, bytes((30, 200, 20, 255)) * (240 * 240))
    srv_rec = m5.record(title='Stream', artist='SrvArtist', album='SrvAlbum', rid=-5,
                        path='http://nd.example:4533/rest/stream.view?id=t5')
    orig_hook5 = m5._hook
    m5.handlers[PSYMS['sba_now_cover']] = 'sba_now_cover_test'
    def srv_hook(u, address, size, user_data):
        name = m5.handlers.get(address, '')
        if name == 'sba_rec_track':
            rid = u.reg_read(UC_MIPS_REG_A0)
            rid = rid - (1 << 32) if rid >= 1 << 31 else rid
            u.reg_write(UC_MIPS_REG_V0, m5.cstr('t5' if rid == -5 else ''))
            u.reg_write(UC_MIPS_REG_PC, u.reg_read(UC_MIPS_REG_RA))
            return
        if name == 'sba_now_cover_test':
            u.reg_write(UC_MIPS_REG_V0, m5.cstr(srv_path))
            u.reg_write(UC_MIPS_REG_PC, u.reg_read(UC_MIPS_REG_RA))
            return
        return orig_hook5(u, address, size, user_data)
    m5._hook = srv_hook
    m5.setword(pod.DATA['COVER_SRC'][0], 0)
    m5.play([srv_rec], 0)
    m5.tick(20); m5.settle()
    expect(m5.px(160, cy) == green,
           f'cached server track cover decodes immediately without 2 s wait (px={m5.px(160, cy):#x})')
    m5.destroy()


def track_switch_shrink_tests(ctx):
    """Now Playing holds cover size through transient NP_STOPPED (including wake) while keeping real stopped/seek gates."""
    expect = ctx.expect

    def state(m):
        now_m = m.word(PSYMS['now'])
        return m.word(now_m + 40), m.word(now_m + 44), m.word(now_m + 64)  # playing, shrunk, stopped

    def step_ms(m, ms, step=50):
        for _ in range(ms // step):
            m.tick(1, us=step * 1000)

    # 1. Next button tap -> transient NP_STOPPED (1) + real track switch to track 2: never shrinks, stopped stays 1
    m = L.playing(lines=LYRICS)
    m.fs['/mnt/data/m1plus/nowplaying-shrink'] = b'1\n'
    m.call(PSYMS['lvp_front'], count=BIG)
    m.settle()
    expect(state(m) == (1, 0, 0), f'starts full-size playing ({state(m)})')
    m.tap_at(226, 420)  # LVN_NEXT
    m.status = O['NP_STOPPED']
    saw_shrink = False
    for _ in range(8):  # 400 ms
        m.tick(1, us=50_000)
        if state(m)[1]:
            saw_shrink = True
    expect(not saw_shrink and state(m) == (1, 0, 1),
           f'transient NP_STOPPED after Next keeps full cover while reporting stopped=1 ({saw_shrink}, {state(m)})')
    # Screen off -> wake (lvp_front) during the grace window must NOT shrink the cover
    m.call(PSYMS['lvh_on_dark'], count=10_000)
    m.screen(False)
    m.tick(1, us=100_000)
    m.call(PSYMS['lvh_on_wake'], count=BIG)
    m.screen(True)
    expect(state(m) == (1, 0, 1), f'wake during track-switch grace keeps full cover and stopped=1 ({state(m)})')
    # Real switch to track 2 and resume MB_PLAYING
    L.alone(m, 2)
    m.play(m.songs, 2)
    m.status = O['MB_PLAYING']
    step_ms(m, 200)
    expect(m.play_pos == 2 and state(m) == (1, 0, 0),
           f'switches to track 2 and resumes full-size playing (pos={m.play_pos}, {state(m)})')

    # 2. Hardware / auto-advance real track switch to track 3 -> transient NP_STOPPED for 500 ms: never shrinks
    L.alone(m, 3)
    m.play(m.songs, 3)
    m.status = O['NP_STOPPED']
    saw_shrink = False
    for _ in range(10):  # 500 ms
        m.tick(1, us=50_000)
        if state(m)[1]:
            saw_shrink = True
    expect(m.play_pos == 3 and not saw_shrink and state(m) == (1, 0, 1),
           f'transient NP_STOPPED on real track switch keeps full cover and stopped=1 (pos={m.play_pos}, {saw_shrink}, {state(m)})')
    m.status = O['MB_PLAYING']
    step_ms(m, 200)

    # 3. During NP_STOPPED grace window, neither A-B repeat past B nor lyrics tap calls seek_time
    m.pt = (10, 180, 1)
    step_ms(m, 250)
    # Arm A-B repeat (A=10, B=15) on the current track via lvp_act(LVN_MORE_PICK=107, MORE_AB=8)
    m.call(PSYMS['lvp_act'], a0=107, a1=8, count=BIG)  # set A=10
    m.pt = (15, 180, 1)
    step_ms(m, 250)
    m.call(PSYMS['lvp_act'], a0=107, a1=8, count=BIG)  # set B=15 (state=2, arms 500 ms seek_at)
    step_ms(m, 600)  # clear LVP_AB_SEEK_MS while still playing
    m.pt = (20, 180, 1)  # past B
    m.status = O['NP_STOPPED']
    m.did.clear()
    step_ms(m, 250)
    seeks_ab = [c for c in m.did if c[0] == 'seek_time']
    expect(not seeks_ab and state(m) == (1, 0, 1),
           f'A-B repeat does not call seek_time during NP_STOPPED grace (seeks={seeks_ab}, state={state(m)})')
    # Clear A-B, verify lyrics tap does not seek during NP_STOPPED grace
    m.call(PSYMS['lvp_act'], a0=107, a1=8, count=BIG)  # clear A-B
    m.status = O['MB_PLAYING']
    m.pt = (0, 180, 1)
    step_ms(m, 250)
    m.swipe(270, 50, 8, y=200); m.settle()
    m.status = O['NP_STOPPED']
    step_ms(m, 250)
    m.did.clear()
    m.tap_at(100, 220); m.tick(4)
    seeks_ly = [c for c in m.did if c[0] == 'seek_time']
    expect(not seeks_ly and state(m) == (1, 0, 1),
           f'lyrics tap does not call seek_time during NP_STOPPED grace (seeks={seeks_ly}, state={state(m)})')
    m.swipe(50, 270, 8, y=200); m.settle()
    m.status = O['MB_PLAYING']
    step_ms(m, 250)

    # 4. Explicit pause (NP_PAUSED = 3) shrinks immediately
    m.status = O['NP_PAUSED']
    step_ms(m, 250)
    expect(state(m) == (0, 1, 0), f'explicit pause shrinks immediately ({state(m)})')
    m.status = O['MB_PLAYING']
    step_ms(m, 250)
    m.settle()
    expect(state(m) == (1, 0, 0), f'resume grows back ({state(m)})')

    # 5. Persistent real stop (NP_STOPPED past grace window) settles to shrunk/stopped
    m.status = O['NP_STOPPED']
    step_ms(m, 1600, step=100)
    expect(state(m) == (0, 1, 1), f'persistent NP_STOPPED settles to shrunk/stopped ({state(m)})')

    # 5b. Stopped while screen off (no active switch grace): waking shows shrunk/stopped immediately
    m.status = O['MB_PLAYING']
    step_ms(m, 250); m.settle()
    m.call(PSYMS['lvh_on_dark'], count=10_000)
    m.screen(False)
    m.status = O['NP_STOPPED']
    m.us += 10_000_000
    m.call(PSYMS['lvh_on_wake'], count=BIG)
    m.screen(True)
    expect(state(m) == (0, 1, 1), f'wake after stopping while dark shows shrunk/stopped immediately ({state(m)})')

    # 6. TIDAL stream resolving (tda_resolving() == 1) holds full-size cover past LVP_STOP_MS while stopped stays 1
    m.status = O['MB_PLAYING']
    step_ms(m, 250); m.settle()
    resolving = [1]
    orig_hook = m._hook
    m.handlers[PSYMS['tda_resolving']] = 'tda_resolving_test'
    def res_hook(u, address, size, user_data):
        if m.handlers.get(address) == 'tda_resolving_test':
            u.reg_write(UC_MIPS_REG_V0, resolving[0])
            u.reg_write(UC_MIPS_REG_PC, u.reg_read(UC_MIPS_REG_RA))
            return
        return orig_hook(u, address, size, user_data)
    m._hook = res_hook
    m.status = O['NP_STOPPED']
    step_ms(m, 2000, step=100)
    expect(state(m) == (1, 0, 1), f'TIDAL stream resolve holds full cover past LVP_STOP_MS with stopped=1 ({state(m)})')
    resolving[0] = 0
    step_ms(m, 1600, step=100)
    expect(state(m) == (0, 1, 1), f'after TIDAL resolve ends while still stopped, settles to shrunk ({state(m)})')
    m.destroy()


SECTIONS = [sleep_wake_lyrics_tests, sleep_wake_queue_tests, inplace_cover_tests, idle_lyrics_fallback_tests, unlock_snap_tests, track_switch_shrink_tests]
