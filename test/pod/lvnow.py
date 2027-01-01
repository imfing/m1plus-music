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
                        path='ndq://t5')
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
    # 8. The server's larger file of the playing track lands (sba_cover_gen moves): it replaces the picture in place, without a turn;
    #    while nothing is fetched the file is not looked for again, and a fetch of another cover changes nothing.
    asks, gen = [], [0]
    m5.handlers[PSYMS['sba_cover_gen']] = 'cover_gen_test'
    def gen_hook(u, address, size, user_data):
        name = m5.handlers.get(address, '')
        if name == 'cover_gen_test':
            u.reg_write(UC_MIPS_REG_V0, gen[0]); u.reg_write(UC_MIPS_REG_PC, u.reg_read(UC_MIPS_REG_RA)); return
        if name == 'sba_now_cover_test': asks.append(1)
        return srv_hook(u, address, size, user_data)
    m5._hook = gen_hook
    shown = lambda: m5.word(m5.word(PSYMS['now']) + 12)
    gen[0] = 1; m5.tick(4, us=250_000); m5.settle()
    buf, n = shown(), len(asks)
    m5.tick(20, us=250_000)
    expect(n and len(asks) == n and m5.px(160, cy) == green, f'another cover fetched: looked for once, the picture stays ({n}, {len(asks)})')
    srv_path = '/mnt/mmc/.m1plus/sb/cover/srv-large.jpg'
    m5.fs[srv_path] = b'\xff\xd8' + b'L' * 1800
    m5.images['file://' + srv_path] = (320, 320, bytes((20, 20, 230, 255)) * (320 * 320))
    gen[0] = 2; m5.tick(1, us=250_000); m5.tick(1, us=16_000)
    expect(m5.px(160, cy) == blue and m5.px(40, cy) == blue and m5.px(280, cy) == blue and shown() == buf, f'the larger file is shown at once, in place ({m5.px(160, cy):#x})')
    # a larger file of just as many bytes
    srv_path = '/mnt/mmc/.m1plus/sb/cover/srv-same.jpg'
    m5.fs[srv_path] = b'\xff\xd8' + b'M' * 1800
    m5.images['file://' + srv_path] = (320, 320, bytes((30, 200, 20, 255)) * (320 * 320))
    gen[0] = 3; m5.tick(10, us=250_000); m5.settle()   # (a settled page looks about once a second)
    expect(m5.px(160, cy) == green and shown() == buf, f'also when it has the same length as the one shown ({m5.px(160, cy):#x})')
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


def instant_cover_tests(ctx):
    """Two-stage local track switch: instant 168 px cache preview (turn + ambient), then silent in-place 264/320 px upgrade."""
    expect = ctx.expect
    I = sibling('lvidle')
    green = L.rgba(10, 200, 30)
    red = L.rgba(210, 30, 30)
    blue = L.rgba(25, 60, 220)
    cy = O['NP_ART_Y'] + 100

    def cover_ptr(m):
        return m.word(m.word(PSYMS['now']) + 12)

    def stock_finish(m, rec, pixels, w=None, h=None):
        w = w or m.art
        h = h or m.art
        m.setword(pod.DATA['COVER_SRC'][0], O['COVER_SRC_FOLDER'])
        m.u.mem_write(pod.DATA['COVER_PARSED'][0], m.read_cstr(m.word(rec + O['REC_PATH'])).encode() + b'\0')
        m.files[m.COVER] = 5000 + (sum(pixels[:64]) & 0xfff)
        m.present.add(m.COVER)
        m.images['file://' + m.COVER] = (w, h, pixels)

    def cache_art(m, album_name, rgb):
        rec = m.album_tracks[album_name][0]
        art = m.read_cstr(m.word(rec + O['REC_ARTIST']))
        p = L.art_file(L.album_key(art, album_name))
        m.present.add(p)
        m.files[p] = 4096
        m.images['file://' + p] = (168, 168, bytes((*rgb, 255)) * (168 * 168))
        return p

    # 1. Stage 1 -> Stage 2: switching to another cached album while COVER_SRC_BUSY immediately turns cover & fades ambient,
    #    then stock's 264 px cover upgrades in-place without a second slide-in turn animation.
    m = L.playing(lines=())
    cache_art(m, 'E04', (210, 30, 30))
    cache_art(m, 'F05', (25, 60, 220))
    tr_a = m.album_tracks['D03'][1]
    tr_b1, tr_b2 = m.album_tracks['E04'][0], m.album_tracks['E04'][1]
    tr_c = m.album_tracks['F05'][0]
    queue = [tr_a, tr_b1, tr_b2, tr_c]
    m.play(queue, 0)
    stock_finish(m, tr_a, bytes((10, 200, 30, 255)) * (m.art * m.art))
    m.tick(40); m.settle()
    ptr_a = cover_ptr(m)
    amb_a = m.call(PSYMS['lvn_top'], count=10000)
    expect(m.px(160, cy) == green and (amb_a >> 8 & 255) > (amb_a >> 16 & 255),
           f'settled on Album A green ({m.px(160, cy):#x}, amb={amb_a:#x})')

    # Switch to Album B while stock is still BUSY (no /tmp cover yet for track B)
    m.setword(pod.DATA['COVER_SRC'][0], O['COVER_SRC_BUSY'])
    m.play(queue, 1); m.pt = (0, 200, 1)
    frames = L.way_of(m, limit=100)
    both = [(L.box(f, green), L.box(f, red)) for f in frames]
    both = [b for b in both if b[0] and b[1]]
    m.settle()
    ptr_b1 = cover_ptr(m)
    amb_b1 = m.call(PSYMS['lvn_top'], count=10000)
    expect(len(both) >= 4 and all(g[2] < r[0] for g, r in both),
           f'Stage 1: 168 px cache starts cover slide-in immediately while COVER_SRC_BUSY ({len(both)}, {both[:1]})')
    expect(ptr_b1 != ptr_a and m.px(160, cy) == red and (amb_b1 >> 16 & 255) > (amb_b1 >> 8 & 255),
           f'Stage 1: shows red preview and red ambient before stock finishes (px={m.px(160, cy):#x}, amb={amb_b1:#x})')

    # Stock finishes Track B with sharp patterned 264x264 art -> upgrades in-place with ZERO turn animation
    pat_b = I.pattern_rgba(m.art, m.art)
    pat_px = lambda x, y: struct.unpack_from('<I', pat_b, (y * m.art + x) * 4)[0]
    stock_finish(m, tr_b1, pat_b)
    # Check every frame over the next ticks: no horizontal slide (cover stays full width at NP_ART_X)
    moved_ptr = False
    for _ in range(40):
        m.tick()
        if cover_ptr(m) != ptr_b1:
            moved_ptr = True
    m.settle()
    expect(not moved_ptr and cover_ptr(m) == ptr_b1,
           f'Stage 2: stock cover upgrades in-place into same buffer ({cover_ptr(m):#x} vs {ptr_b1:#x})')
    expect(m.px(160, cy) == pat_px(160 - O['NP_ART_X'], cy - O['NP_ART_Y']) and m.px(160, cy) != red,
           f'Stage 2: pixels upgraded to sharp stock cover ({m.px(160, cy):#x})')

    # 2. Same-album skip (tr_b1 -> tr_b2, both E04) while BUSY keeps sharp stock cover (no downgrade to 168 px, no turn)
    m.setword(pod.DATA['COVER_SRC'][0], O['COVER_SRC_BUSY'])
    m.play(queue, 2); m.pt = (0, 200, 1)
    m.tick(40); m.settle()
    expect(cover_ptr(m) == ptr_b1 and m.px(160, cy) == pat_px(160 - O['NP_ART_X'], cy - O['NP_ART_Y']),
           f'same-album skip keeps sharp 264 px cover without downgrading to 168 px cache ({m.px(160, cy):#x})')

    # 3. Previous track direction (back=1) + bounce-back before stock finishes (C preview -> B preview -> B stock)
    m.tap_at(94, 420)   # Prev button sets lvp.back
    m.setword(pod.DATA['COVER_SRC'][0], O['COVER_SRC_BUSY'])
    m.play(queue, 3); m.pt = (0, 200, 1)
    frames_prev = L.way_of(m, limit=100)
    # New blue cover enters from the left while old cover moves right
    blue_boxes = [L.box(f, blue) for f in frames_prev if L.box(f, blue)]
    expect(len(blue_boxes) >= 4 and blue_boxes[0][0] == 0 and blue_boxes[-1][0] == O['NP_ART_X'],
           f'Prev to cached album slides preview in from the left ({blue_boxes[:2]}, {blue_boxes[-1:]})')
    m.settle()
    expect(m.px(160, cy) == blue, f'Prev preview settled on blue ({m.px(160, cy):#x})')

    # Bounce back to tr_b1 (whose cover_of was previously set!) before stock finishes tr_c
    m.play(queue, 1); m.pt = (0, 200, 1)
    m.tick(60); m.settle()
    ptr_back = cover_ptr(m)
    expect(m.px(160, cy) == red, f'bouncing back to Album B previews Album B red ({m.px(160, cy):#x})')
    stock_finish(m, tr_b1, pat_b)
    m.tick(40); m.settle()
    expect(cover_ptr(m) == ptr_back and m.px(160, cy) == pat_px(160 - O['NP_ART_X'], cy - O['NP_ART_Y']),
           'bounced-back track still upgrades in-place once stock finishes')
    m.destroy()
    expect(list(m.owned.values()) == [65536] and not m.bitmaps, f'stage 1/2 clean destroy ({list(m.owned.values())})')

    # 4. Full 3-tier pipeline with Status Bar off (bare=True, 280 px): 168 px preview -> 264 px stock -> 320 px hi-res
    mw = I.open_np_w(choice=0, bare=True)
    cache_art(mw, 'E04', (210, 30, 30))
    tr_w0 = mw.album_tracks['D03'][1]
    tr_w1 = mw.album_tracks['E04'][0]
    mw.play([tr_w0, tr_w1], 0)
    stock_finish(mw, tr_w0, bytes((10, 200, 30, 255)) * (264 * 264), 264, 264)
    mw.tick(40); mw.settle()
    jobs_before = len(mw.w_jobs)
    # Switch to E04 while stock is BUSY -> Stage 1 preview shows red, 320 px worker does NOT start yet
    mw.setword(pod.DATA['COVER_SRC'][0], O['COVER_SRC_BUSY'])
    mw.play([tr_w0, tr_w1], 1); mw.pt = (0, 200, 1)
    mw.tick(60); mw.settle()
    ptr_w1 = cover_ptr(mw)
    expect(mw.px(160, 140) == red and len(mw.w_jobs) == jobs_before,
           f'bare=True Stage 1 shows red preview without starting 320 px worker early (px={mw.px(160, 140):#x}, jobs={len(mw.w_jobs)})')
    # Stage 2: stock 264 px arrives -> upgrades in-place AND queues 320 px worker
    stock_finish(mw, tr_w1, bytes((210, 35, 35, 255)) * (264 * 264), 264, 264)
    mw.tick(40); mw.settle()
    expect(cover_ptr(mw) == ptr_w1 and len(mw.w_jobs) == jobs_before + 1,
           f'bare=True Stage 2 upgrades in-place and starts 320 px worker (ptr={cover_ptr(mw):#x}, jobs={len(mw.w_jobs)})')
    # Stage 3: 320 px hi-res finishes -> upgrades in-place AGAIN with same buffer pointer
    pat320 = I.pattern_rgba(320, 320)
    mw.finish_hi(320, 320, pat320)
    mw.tick(10); mw.settle()
    expect(cover_ptr(mw) == ptr_w1 and mw.px(160, 140) != red and mw.px(80, 90) != mw.px(200, 200),
           f'bare=True Stage 3 upgrades in-place to 320 px pattern (ptr={cover_ptr(mw):#x})')
    mw.destroy()
    expect(list(mw.owned.values()) == [65536] and not mw.bitmaps, 'bare=True 3-tier clean destroy')

    # 5. Unlock while COVER_SRC_BUSY onto a different cached album snaps Stage 1 preview on frame 0,
    #    then Stage 2 upgrades in-place without a turn animation.
    m2 = L.playing(lines=())
    cache_art(m2, 'E04', (210, 30, 30))
    win2 = m2.top_main
    m2.top_main = m2.alloc(0x80)
    m2.tick(1)
    tr_u = m2.album_tracks['E04'][0]
    m2.play([tr_u], 0)
    m2.setword(pod.DATA['COVER_SRC'][0], O['COVER_SRC_BUSY'])
    m2.top_main = win2
    cb = m2.bound.get((win2, O['EVT_WINDOW_TO_FG']))
    m2.call(cb[0], a0=cb[1], a1=0, count=BIG)
    ptr_u = cover_ptr(m2)
    expect(m2.px(160, cy) == red and m2.call(PSYMS['lvn_holding'], count=2000) == 0,
           f'unlock while BUSY snaps cached album preview on frame 0 (px={m2.px(160, cy):#x}, hold={m2.call(PSYMS["lvn_holding"], count=2000)})')
    stock_finish(m2, tr_u, bytes((25, 60, 220, 255)) * (m2.art * m2.art))
    m2.tick(40); m2.settle()
    expect(cover_ptr(m2) == ptr_u and m2.px(160, cy) == blue,
           f'unlock Stage 2 upgrades preview in-place without turn (px={m2.px(160, cy):#x})')
    m2.destroy()
    expect(list(m2.owned.values()) == [65536] and not m2.bitmaps, 'unlock instant cover clean destroy')

    # 6. Light Mode two-stage switch + coverless stock fallback + uncached album fallback
    m3 = L.LVN()
    m3.fs['/mnt/data/m1plus/appearance-background'] = b'2\n'
    L.named(m3)
    m3.album()
    m3.tap_at(120, L.NP_ROW); m3.settle()
    cache_art(m3, 'E04', (210, 30, 30))
    tr3_a = m3.album_tracks['D03'][1]
    tr3_b = m3.album_tracks['E04'][0]
    tr3_nocache = m3.album_tracks['G06'][0]
    # Remove G06's cache file to test uncached album fallback
    g06_art = m3.read_cstr(m3.word(tr3_nocache + O['REC_ARTIST']))
    g06_cache = L.art_file(L.album_key(g06_art, 'G06'))
    m3.present.discard(g06_cache); m3.files.pop(g06_cache, None)
    q3 = [tr3_a, tr3_b, tr3_nocache]
    m3.play(q3, 0)
    stock_finish(m3, tr3_a, bytes((10, 200, 30, 255)) * (m3.art * m3.art))
    m3.tick(40); m3.settle()
    # Switch to E04 while BUSY in Light Mode -> immediate red preview + pale red frosted ambient
    m3.setword(pod.DATA['COVER_SRC'][0], O['COVER_SRC_BUSY'])
    m3.play(q3, 1); m3.pt = (0, 200, 1)
    m3.tick(60); m3.settle()
    ptr3_b = cover_ptr(m3)
    amb3_b = m3.call(PSYMS['lvn_top'], count=10000)
    r3, g3, b3 = amb3_b >> 16 & 255, amb3_b >> 8 & 255, amb3_b & 255
    expect(m3.px(160, cy) == red and r3 > g3 and min(r3, g3, b3) >= 140,
           f'Light Mode Stage 1 shows red preview and light frosted red ambient (px={m3.px(160, cy):#x}, amb=({r3},{g3},{b3}))')
    # Stock finishes E04 with NO cover (COVER_SRC == 0) -> cleanly settles to placeholder in-place
    m3.setword(pod.DATA['COVER_SRC'][0], 0)
    m3.u.mem_write(pod.DATA['COVER_PARSED'][0], m3.read_cstr(m3.word(tr3_b + O['REC_PATH'])).encode() + b'\0')
    m3.tick(40); m3.settle()
    expect(cover_ptr(m3) == ptr3_b and m3.px(160, cy) != red,
           f'coverless stock result replaces Stage 1 preview in-place with placeholder (px={m3.px(160, cy):#x})')
    # Uncached album G06 while BUSY stays on previous cover, then slides in once stock finishes
    snap_before_g06 = m3.px(160, cy)
    m3.setword(pod.DATA['COVER_SRC'][0], O['COVER_SRC_BUSY'])
    m3.play(q3, 2); m3.pt = (0, 200, 1)
    m3.tick(40); m3.settle()
    expect(cover_ptr(m3) == ptr3_b and m3.px(160, cy) == snap_before_g06,
           'uncached album keeps previous cover while stock is BUSY')
    stock_finish(m3, tr3_nocache, bytes((25, 60, 220, 255)) * (m3.art * m3.art))
    m3.tick(60); m3.settle()
    expect(cover_ptr(m3) != ptr3_b and m3.px(160, cy) == blue,
           f'uncached album slides in stock cover once ready (px={m3.px(160, cy):#x})')
    m3.destroy()
    expect(list(m3.owned.values()) == [65536] and not m3.bitmaps, 'Light Mode / fallback clean destroy')

    # 7. P2 regression: B (cached preview -> stock) -> A (stock already ready) -> back to B (BUSY) must preview B again.
    m4 = L.playing(lines=())
    cache_art(m4, 'E04', (210, 30, 30))
    tr4_a = m4.album_tracks['D03'][1]
    tr4_b = m4.album_tracks['E04'][0]
    tr4_c = m4.album_tracks['G06'][0]
    g06_art4 = m4.read_cstr(m4.word(tr4_c + O['REC_ARTIST']))
    g06_cache4 = L.art_file(L.album_key(g06_art4, 'G06'))
    m4.present.discard(g06_cache4); m4.files.pop(g06_cache4, None)
    q4 = [tr4_a, tr4_b, tr4_c]
    m4.play(q4, 0)
    stock_finish(m4, tr4_a, bytes((10, 200, 30, 255)) * (m4.art * m4.art))
    m4.tick(40); m4.settle()
    # B hits cache preview, then upgrades to stock high-res
    m4.setword(pod.DATA['COVER_SRC'][0], O['COVER_SRC_BUSY'])
    m4.play(q4, 1); m4.pt = (0, 200, 1)
    m4.tick(60); m4.settle()
    stock_finish(m4, tr4_b, bytes((210, 40, 40, 255)) * (m4.art * m4.art))
    m4.tick(40); m4.settle()
    # Switch to A with stock cover ALREADY ready (skips lvp_preview)
    stock_finish(m4, tr4_a, bytes((10, 200, 30, 255)) * (m4.art * m4.art))
    m4.play(q4, 0); m4.pt = (0, 200, 1)
    m4.tick(60); m4.settle()
    expect(m4.px(160, cy) == green, f'switched to A with ready stock cover ({m4.px(160, cy):#x})')
    # Switch back to B while stock is BUSY -> preview_tried was reset in lvp_track, so B previews red immediately
    m4.setword(pod.DATA['COVER_SRC'][0], O['COVER_SRC_BUSY'])
    m4.play(q4, 1); m4.pt = (0, 200, 1)
    m4.tick(60); m4.settle()
    ptr4_b = cover_ptr(m4)
    expect(m4.px(160, cy) == red,
           f'returning to B after ready A still previews B immediately (px={m4.px(160, cy):#x})')

    # 8. P2 regression: while B shows preview, switch to uncached C (BUSY) -> when C's stock arrives, it must slide in
    #    (not overwrite B in-place) and update cover_album to C so a subsequent return to B previews B again.
    m4.setword(pod.DATA['COVER_SRC'][0], O['COVER_SRC_BUSY'])
    m4.play(q4, 2); m4.pt = (0, 200, 1)
    m4.tick(40); m4.settle()
    expect(cover_ptr(m4) == ptr4_b and m4.px(160, cy) == red, 'uncached C stays on B preview while BUSY')
    stock_finish(m4, tr4_c, bytes((25, 60, 220, 255)) * (m4.art * m4.art))
    frames_c = L.way_of(m4, limit=100)
    both_c = [(L.box(f, red), L.box(f, blue)) for f in frames_c]
    both_c = [b for b in both_c if b[0] and b[1]]
    m4.settle()
    expect(len(both_c) >= 4 and cover_ptr(m4) != ptr4_b and m4.px(160, cy) == blue,
           f'uncached C after B preview slides in over B instead of overwriting in-place ({len(both_c)}, ptr={cover_ptr(m4):#x})')
    # Switching back to B while BUSY confirms cover_album moved off B to C
    m4.setword(pod.DATA['COVER_SRC'][0], O['COVER_SRC_BUSY'])
    m4.play(q4, 1); m4.pt = (0, 200, 1)
    m4.tick(60); m4.settle()
    expect(m4.px(160, cy) == red,
           f'cover_album updated to C so returning to B previews B again (px={m4.px(160, cy):#x})')

    # 9. P3 regression: missing stock cover file after preview must drop back to 200 ms polling after LVP_NONE_MS.
    m4.setword(pod.DATA['COVER_SRC'][0], O['COVER_SRC_FOLDER'])
    m4.u.mem_write(pod.DATA['COVER_PARSED'][0], m4.read_cstr(m4.word(tr4_b + O['REC_PATH'])).encode() + b'\0')
    m4.present.discard(m4.COVER); m4.files.pop(m4.COVER, None)
    for _ in range(40):
        m4.tick(1, us=200_000)   # advance 8 s past LVP_NONE_MS (2 s)
    before_opens = len([p for p in m4.fopens if p == m4.COVER])
    for _ in range(40):
        m4.tick(1, us=50_000)    # 2 s at 50 ms step: 200 ms polling does ~10 opens, 50 ms would do 40
    after_opens = len([p for p in m4.fopens if p == m4.COVER]) - before_opens
    expect(after_opens <= 12,
           f'missing stock cover after preview drops back to 200 ms polling (opens in 2 s={after_opens})')
    m4.destroy()
    expect(list(m4.owned.values()) == [65536] and not m4.bitmaps, 'review regressions clean destroy')

    # 10. P2 regression: open on A (only small cover, m.cover == NULL), switch to already-ready B before A's stock
    #     arrives, then switch back to A while BUSY -> cover_album must reflect B so returning to A previews A.
    m5 = L.LVN()
    m5.album()
    cache_art(m5, 'D03', (10, 200, 30))
    cache_art(m5, 'E04', (210, 30, 30))
    tr5_a = m5.album_tracks['D03'][1]
    tr5_b = m5.album_tracks['E04'][0]
    m5.tap_at(120, L.NP_ROW); m5.settle()
    expect(cover_ptr(m5) == 0, 'opened on A with small cover only (m.cover == NULL)')
    stock_finish(m5, tr5_b, bytes((25, 60, 220, 255)) * (m5.art * m5.art))
    m5.play([tr5_a, tr5_b], 1); m5.pt = (0, 200, 1)
    m5.tick(60); m5.settle()
    expect(cover_ptr(m5) != 0 and m5.px(160, cy) == blue,
           f'first high-res cover is ready B blue ({m5.px(160, cy):#x})')
    m5.setword(pod.DATA['COVER_SRC'][0], O['COVER_SRC_BUSY'])
    m5.play([tr5_a, tr5_b], 0); m5.pt = (0, 200, 1)
    m5.tick(60); m5.settle()
    expect(m5.px(160, cy) == green,
           f'returning to A after ready B previews A green instead of keeping B ({m5.px(160, cy):#x})')
    m5.destroy()
    expect(list(m5.owned.values()) == [65536] and not m5.bitmaps, 'first-cover album key clean destroy')

    # 11. P2 regression: compilation / guest-artist track with ready stock -> main-artist track on same album while
    #     BUSY must keep the sharp stock cover instead of downgrading to the 168 px cache.
    m6 = L.playing(lines=())
    cache_art(m6, 'E04', (210, 30, 30))
    tr6_main = m6.album_tracks['E04'][0]
    tr6_guest = m6.record(album='E04', artist='Guest Artist; Artist 95',
                          path='/mnt/mmc/m/4/guest.flac', title='Guest Cut', rid=9901)
    m6.present.add('/mnt/mmc/m/4/guest.flac')
    pat_comp = I.pattern_rgba(m6.art, m6.art)
    comp_px = lambda x, y: struct.unpack_from('<I', pat_comp, (y * m6.art + x) * 4)[0]
    # Switch from D03 to guest track on E04 with stock cover ALREADY ready
    stock_finish(m6, tr6_guest, pat_comp)
    m6.play([tr6_guest, tr6_main], 0); m6.pt = (0, 200, 1)
    m6.tick(60); m6.settle()
    ptr6 = cover_ptr(m6)
    expect(m6.px(160, cy) == comp_px(160 - O['NP_ART_X'], cy - O['NP_ART_Y']),
           f'guest track settled on sharp stock cover ({m6.px(160, cy):#x})')
    # Switch to main-artist track on the SAME album E04 while BUSY -> must NOT downgrade to 168 px red cache or turn
    m6.setword(pod.DATA['COVER_SRC'][0], O['COVER_SRC_BUSY'])
    m6.play([tr6_guest, tr6_main], 1); m6.pt = (0, 200, 1)
    m6.tick(60); m6.settle()
    expect(cover_ptr(m6) == ptr6 and m6.px(160, cy) == comp_px(160 - O['NP_ART_X'], cy - O['NP_ART_Y']),
           f'guest -> main track in same compilation keeps sharp cover without downgrade (px={m6.px(160, cy):#x})')
    m6.destroy()
    expect(list(m6.owned.values()) == [65536] and not m6.bitmaps, 'compilation guest->main clean destroy')

    # 12. P2 regression: different albums sharing identical stock cover bytes take the same_file fast path;
    #     cover_album must still update to B so skipping to B's next track while BUSY does not downgrade to 168 px.
    m7 = L.playing(lines=())
    cache_art(m7, 'E04', (210, 30, 30))
    tr7_a = m7.album_tracks['D03'][0]
    tr7_b1, tr7_b2 = m7.album_tracks['E04'][0], m7.album_tracks['E04'][1]
    tr7_c = m7.album_tracks['G06'][0]
    g06_art7 = m7.read_cstr(m7.word(tr7_c + O['REC_ARTIST']))
    g06_cache7 = L.art_file(L.album_key(g06_art7, 'G06'))
    m7.present.discard(g06_cache7); m7.files.pop(g06_cache7, None)
    pat_shared = I.pattern_rgba(m7.art, m7.art)
    sh_px = lambda x, y: struct.unpack_from('<I', pat_shared, (y * m7.art + x) * 4)[0]
    m7.fs[m7.COVER] = b'shared-stock-cover-bytes'
    m7.play([tr7_a, tr7_b1, tr7_b2, tr7_c], 0)
    stock_finish(m7, tr7_a, pat_shared)
    m7.tick(60); m7.settle()
    ptr7 = cover_ptr(m7)
    expect(m7.px(160, cy) == sh_px(160 - O['NP_ART_X'], cy - O['NP_ART_Y']),
           f'Album A settled on shared stock cover ({m7.px(160, cy):#x})')
    # Switch to Album B track 1 with identical cover bytes (already ready -> same_file fast path)
    stock_finish(m7, tr7_b1, pat_shared)
    m7.play([tr7_a, tr7_b1, tr7_b2, tr7_c], 1); m7.pt = (0, 200, 1)
    m7.tick(40); m7.settle()
    expect(cover_ptr(m7) == ptr7 and m7.px(160, cy) == sh_px(160 - O['NP_ART_X'], cy - O['NP_ART_Y']),
           'Album B track 1 reuses identical cover via same_file')
    # Skip to Album B track 2 while BUSY -> must stay on sharp shared cover (NOT downgrade to E04 red 168 px cache)
    m7.setword(pod.DATA['COVER_SRC'][0], O['COVER_SRC_BUSY'])
    m7.play([tr7_a, tr7_b1, tr7_b2, tr7_c], 2); m7.pt = (0, 200, 1)
    m7.tick(40); m7.settle()
    expect(cover_ptr(m7) == ptr7 and m7.px(160, cy) == sh_px(160 - O['NP_ART_X'], cy - O['NP_ART_Y']),
           f'Album B track 2 keeps sharp shared cover after same_file update (px={m7.px(160, cy):#x})')

    # 13. P3 regression: uncached album BUSY -> ready does at most 1 SQL query and 1 cache file probe across
    #     normal track change, first open (lvp_now), and unlock onto another album (EVT_WINDOW_TO_FG).
    def path_probes(m, path):
        return sum(p == path for p in getattr(m, 'xstats', ())) + sum(p == path for p in getattr(m, 'fopens', ()))

    def album_sql(calls):
        return sum(1 for c in calls if c[0] == 'toolsQueryDbTable' and "where album='" in c[2])

    # 13a. Normal track change
    sql_cnt = 0
    probes_before = path_probes(m7, g06_cache7)
    m7.setword(pod.DATA['COVER_SRC'][0], O['COVER_SRC_BUSY'])
    m7.play([tr7_a, tr7_b1, tr7_b2, tr7_c], 3); m7.pt = (0, 200, 1)
    for _ in range(40):
        m7.tick(1)
        sql_cnt += album_sql(m7.calls)
    m7.fs[m7.COVER] = b'uncached-g06-stock-cover-bytes'
    stock_finish(m7, tr7_c, bytes((25, 60, 220, 255)) * (m7.art * m7.art))
    for _ in range(60):
        m7.tick(1)
        sql_cnt += album_sql(m7.calls)
    m7.settle()
    cache_probes = path_probes(m7, g06_cache7) - probes_before
    expect(m7.px(160, cy) == blue and sql_cnt == 1 and cache_probes == 1,
           f'uncached album switch BUSY -> ready does 1 album SQL query and 1 cache probe (sql={sql_cnt}, probes={cache_probes})')

    # 13b. Unlock onto uncached album while BUSY -> ready
    tr7_h = m7.album_tracks['H07'][0]
    h07_art7 = m7.read_cstr(m7.word(tr7_h + O['REC_ARTIST']))
    h07_cache7 = L.art_file(L.album_key(h07_art7, 'H07'))
    m7.present.discard(h07_cache7); m7.files.pop(h07_cache7, None)
    win7 = m7.top_main
    m7.top_main = m7.alloc(0x80); m7.tick(1)
    sql_u = 0
    probes_u0 = path_probes(m7, h07_cache7)
    m7.play([tr7_h], 0); m7.pt = (0, 200, 1)
    m7.setword(pod.DATA['COVER_SRC'][0], O['COVER_SRC_BUSY'])
    m7.top_main = win7
    m7.calls = []
    cb7 = m7.bound.get((win7, O['EVT_WINDOW_TO_FG']))
    m7.call(cb7[0], a0=cb7[1], a1=0, count=BIG)
    sql_u += album_sql(m7.calls)
    for _ in range(20):
        m7.tick(1)
        sql_u += album_sql(m7.calls)
    m7.fs[m7.COVER] = b'uncached-h07-stock-cover-bytes'
    stock_finish(m7, tr7_h, bytes((10, 200, 30, 255)) * (m7.art * m7.art))
    for _ in range(40):
        m7.tick(1)
        sql_u += album_sql(m7.calls)
    m7.settle()
    probes_u = path_probes(m7, h07_cache7) - probes_u0
    expect(m7.px(160, cy) == green and sql_u == 1 and probes_u == 1,
           f'unlock onto uncached album BUSY -> ready does 1 album SQL query and 1 cache probe (sql={sql_u}, probes={probes_u})')
    m7.destroy()
    expect(list(m7.owned.values()) == [65536] and not m7.bitmaps, 'same_file & unlock probe budget clean destroy')

    # 13c. First open (lvp_now) on uncached album while BUSY -> ready
    m8 = L.LVN()
    m8.open(); m8.settle(); m8.tick(60)
    tr8 = m8.album_tracks['G06'][0]
    g06_art8 = m8.read_cstr(m8.word(tr8 + O['REC_ARTIST']))
    g06_cache8 = L.art_file(L.album_key(g06_art8, 'G06'))
    m8.present.discard(g06_cache8); m8.files.pop(g06_cache8, None)
    m8.play([tr8], 0); m8.pt = (0, 200, 1)
    m8.setword(pod.DATA['COVER_SRC'][0], O['COVER_SRC_BUSY'])
    sql_o = 0
    probes_o0 = path_probes(m8, g06_cache8)
    m8.calls = []
    m8.call(PSYMS['lvp_now'], a0=m8.window, a1=0xffffffff, count=BIG)
    sql_o += album_sql(m8.calls)
    for _ in range(30):
        m8.tick(1)
        sql_o += album_sql(m8.calls)
    stock_finish(m8, tr8, bytes((25, 60, 220, 255)) * (m8.art * m8.art))
    for _ in range(40):
        m8.tick(1)
        sql_o += album_sql(m8.calls)
    m8.settle()
    probes_o = path_probes(m8, g06_cache8) - probes_o0
    expect(m8.px(160, cy) == blue and sql_o == 1 and probes_o == 1,
           f'first open on uncached album BUSY -> ready does 1 album SQL query and 1 cache probe (sql={sql_o}, probes={probes_o})')
    m8.destroy()
    expect(list(m8.owned.values()) == [65536] and not m8.bitmaps, 'first-open probe budget clean destroy')

    # 13d. P3 regression: opening a guest-artist track from its compilation album page (lvp_first borrows lvt_cover)
    #      must reuse the resolved representative album key so lvp_preview skips with zero extra SQL or probes.
    m9 = L.LVN()
    d03_guest = m9.record(album='D03', artist='Guest Artist; Artist 96',
                          path='/mnt/mmc/m/3/guest.flac', title='Guest Track', rid=9902)
    m9.present.add('/mnt/mmc/m/3/guest.flac')
    m9.album_tracks['D03'][1] = d03_guest
    d03_rep_cache = L.art_file(L.album_key('Artist 96', 'D03'))
    d03_guest_cache = L.art_file(L.album_key('Guest Artist; Artist 96', 'D03'))
    m9.album()
    sql_g = 0
    g_probes0 = path_probes(m9, d03_guest_cache)
    r_probes0 = path_probes(m9, d03_rep_cache)
    m9.calls = []
    sql_g += album_sql(m9.tap_at(120, L.NP_ROW))
    m9.setword(pod.DATA['COVER_SRC'][0], O['COVER_SRC_BUSY'])
    m9.play(m9.album_tracks['D03'], 1); m9.pt = (0, 200, 1)
    for _ in range(40):
        m9.tick(1)
        sql_g += album_sql(m9.calls)
    m9.settle()
    g_probes = path_probes(m9, d03_guest_cache) - g_probes0
    r_probes = path_probes(m9, d03_rep_cache) - r_probes0
    expect(sql_g == 1 and g_probes == 1 and r_probes == 0,
           f'guest track opened from album page does 1 SQL, 1 guest probe, 0 rep probes (sql={sql_g}, g={g_probes}, r={r_probes})')
    m9.destroy()
    expect(list(m9.owned.values()) == [65536] and not m9.bitmaps, 'guest album-page open clean destroy')


def one_upgrade_tests(ctx):
    """From the album's small picture (the preview of a track change, or the one the page opened with) straight to our 320 px cover: stock's
    file is not shown between the two, and only when ours does not come (the worker busy, nothing extracted, too slow)."""
    expect = ctx.expect
    I = sibling('lvidle')
    red, blue, green = (210, 30, 30), (25, 60, 220), (10, 200, 30)
    flat = lambda rgb, n: bytes((*rgb, 255)) * (n * n)
    shown = lambda m: m.px(160, 140)
    SRC = pod.DATA['COVER_SRC'][0]

    def stock_done(m, rec, rgb, src):
        m.COVER = '/tmp/coverpic.jpg' if src == O['COVER_SRC_EMBEDDED'] else '/tmp/externpic.jpg'
        m.setword(SRC, src)
        m.u.mem_write(pod.DATA['COVER_PARSED'][0], m.read_cstr(m.word(rec + O['REC_PATH'])).encode() + b'\0')
        m.files[m.COVER] = 5000 + sum(rgb); m.present.add(m.COVER)
        m.images['file://' + m.COVER] = (264, 264, flat(rgb, 264))

    def changed(bare=True, flac=False, busy=False):
        """Another album's track, its preview up (red) while stock is at work; then stock's file, another picture (blue)."""
        m = I.open_np_w(choice=0, bare=bare)
        rec = m.album_tracks['E04'][0]
        p = L.art_file(L.album_key(m.read_cstr(m.word(rec + O['REC_ARTIST'])), 'E04'))
        m.present.add(p); m.files[p] = 4096; m.images['file://' + p] = (168, 168, flat(red, 168))
        path = '/mnt/mmc/m/e1.' + ('flac' if flac else 'mp3')
        m.setword(rec + O['REC_PATH'], m.cstr(path)); m.present.add(path)
        m.setword(SRC, O['COVER_SRC_BUSY'])
        m.play([rec], 0); m.pt = (0, 200, 1)
        m.tick(60); m.settle()
        if m.w_held: m.w_held = False   # (the first track's job, dropped)
        m.w_jobs.clear(); m.w_other = busy
        stock_done(m, rec, blue, O['COVER_SRC_EMBEDDED'])
        return m

    def watch(m, ticks):
        seen = []
        for _ in range(ticks):
            m.tick()
            if shown(m) not in seen: seen.append(shown(m))
        return seen

    for label, kw in (('Status Bar off', {}), ("Status Bar on, a FLAC file", {'bare': False, 'flac': True})):
        m = changed(**kw)
        expect(shown(m) == L.rgba(*red), f'{label}: the preview is up')
        seen = watch(m, 40)
        expect(seen == [L.rgba(*red)] and len(m.w_jobs) == 1, f"{label}: it stays while ours is made, stock's file is not shown ({[hex(c) for c in seen]}, {m.w_jobs})")
        m.w_not_stock = True
        m.finish_hi(320, 320, flat(green, 320))
        seen = watch(m, 40)
        expect(seen[-1] == L.rgba(*green) and set(seen) <= {L.rgba(*red), L.rgba(*green)} and not m.w_held,
               f'{label}: then ours, in one step ({[hex(c) for c in seen]})')
        expect(L.box(m.frame(), L.rgba(*green))[0] == (20 if kw == {} else O['NP_ART_X']), f'{label}: in its place, without a turn')
        seen = watch(m, 60)
        expect(seen == [L.rgba(*green)] and len(m.w_jobs) == 1, f'{label}: and it stays ({[hex(c) for c in seen]}, {len(m.w_jobs)})')
        m.destroy()
        expect(list(m.owned.values()) == [65536] and not m.bitmaps, f'{label}: clean destroy')

    m = changed(bare=False)
    seen = watch(m, 40)
    expect(seen[-1] == L.rgba(*blue) and not m.w_jobs, f"Status Bar on, an MP3 file: no cover of ours is due, so stock's is shown ({[hex(c) for c in seen]})")
    m.destroy()

    m = changed(busy=True)
    seen = watch(m, 20)
    expect(seen[-1] == L.rgba(*blue) and not m.w_jobs, f"the worker busy: stock's file at once ({[hex(c) for c in seen]})")
    m.destroy()

    m = changed()
    watch(m, 20); m.w_done = 1
    seen = watch(m, 30)
    expect(seen[-1] == L.rgba(*blue), f"nothing extracted: stock's file ({[hex(c) for c in seen]})")
    m.destroy()

    m = changed()
    watch(m, 20); m.present.add(I.HI_TMP); m.files[I.HI_TMP] = 99; m.w_done = 1   # (a file no decoder reads)
    seen = watch(m, 30)
    expect(seen[-1] == L.rgba(*blue) and I.HI_TMP not in m.present, f"an extracted file that cannot be read: stock's file, no tile ({[hex(c) for c in seen]})")
    m.destroy()

    m = changed()
    I.advance(m, 2000); early = shown(m)
    I.advance(m, 2000); m.tick(20)
    expect(early == L.rgba(*red) and shown(m) == L.rgba(*blue) and m.w_held, f"too slow: stock's file after 3 s, and the job goes on ({early:#x}, {shown(m):#x})")
    m.finish_hi(320, 320, flat(green, 320)); m.tick(20); m.settle()
    expect(shown(m) == L.rgba(*green), f'and ours replaces it once it is there ({shown(m):#x})')
    m.destroy()

    # Stock's file is shown after all, then ours: what the picture shows stays in its place. Both are reduced from the same 600 px one,
    # stock's with the corners on the corners.
    import io
    from PIL import Image
    saw = Image.new('L', (600, 1)); saw.putdata([int(255 * abs((i + 0.5) / 600 * 14 % 2 - 1) + 0.5) for i in range(600)])
    saw = saw.resize((600, 600)).convert('RGB')
    buf = io.BytesIO()
    saw.transform((264, 264), Image.Transform.AFFINE, (599 / 263, 0, 0.5 - 599 / 263 / 2, 0, 1, 0), Image.Resampling.BILINEAR).save(buf, 'JPEG', quality=98, subsampling=0)
    m = changed(busy=True)
    m.contents = {m.COVER: buf.getvalue()}; m.fs[m.COVER] = buf.getvalue(); m.files[m.COVER] = len(buf.getvalue())
    m.tick(40); m.settle()
    before = [m.px(x, 140) & 255 for x in range(20, 300)]
    m.w_other = False; m.tick(20)
    m.finish_hi(320, 320, saw.resize((320, 320), Image.Resampling.BOX).convert('RGBA').tobytes()); m.tick(20); m.settle()
    after = [m.px(x, 140) & 255 for x in range(20, 300)]
    def moved(xs):
        d = [((before[x] - after[x]), (after[x + 1] - after[x - 1]) / 2) for x in xs]
        d = [e / k for e, k in d if abs(k) > 9]
        return sum(d) / len(d)
    left, right = moved(range(4, 60)), moved(range(220, 276))
    expect(before != after and abs(left) < 0.12 and abs(right) < 0.12, f"from stock's file to ours the picture does not move ({left:+.2f} px at the left, {right:+.2f} at the right)")
    m.destroy()

    # The screen off over a small cover of an MP3 file (Status Bar on), and on again at the album's next track, whose cover is large:
    # nothing of ours is due for that one.
    def jpeg(side):
        b = io.BytesIO(); Image.new('RGB', (side, side), blue).save(b, 'JPEG')
        return b.getvalue()
    m = changed(bare=False)
    m.contents = {m.COVER: jpeg(90)}; m.fs[m.COVER] = jpeg(90)
    m.tick(40); m.w_done = 1; m.tick(20); m.settle()
    jobs, win, rec = len(m.w_jobs), m.top_main, m.album_tracks['E04'][1]
    m.setword(rec + O['REC_PATH'], m.cstr('/mnt/mmc/m/e2.mp3')); m.present.add('/mnt/mmc/m/e2.mp3')
    m.top_main = m.alloc(0x80); m.tick(1)
    m.play([rec], 0); m.pt = (0, 200, 1); m.setword(SRC, O['COVER_SRC_BUSY'])
    m.top_main = win; cb = m.bound[(win, O['EVT_WINDOW_TO_FG'])]
    m.call(cb[0], a0=cb[1], a1=0, count=BIG)
    stock_done(m, rec, green, O['COVER_SRC_EMBEDDED'])
    m.contents = {m.COVER: jpeg(264)}; m.fs[m.COVER] = jpeg(264)
    m.tick(40); m.settle()
    expect(jobs == 1 and len(m.w_jobs) == 1, f'back on the next track: the last one\'s small cover starts no extraction ({m.w_jobs})')
    m.destroy()

    # A tap on an album's track: the page opens with the album page's cover, and that one stays until ours is there.
    m = I.LVIW(bare=True); I.set_idle(m, 0); m.album()
    m.tap_at(120, L.NP_ROW); m.settle()
    m.play(m.songs, 1); m.status, m.pt = 2, (0, 200, 1)
    first = shown(m)
    stock_done(m, m.songs[1], blue, O['COVER_SRC_FOLDER'])
    seen = watch(m, 40)
    expect(seen == [first] and first != L.rgba(*blue) and len(m.w_jobs) == 1, f"opened by a tap: the album page's cover stays while ours is made ({[hex(c) for c in seen]}, {m.w_jobs})")
    m.finish_hi(320, 320, flat(green, 320))
    seen = watch(m, 40)
    expect(seen[-1] == L.rgba(*green) and L.rgba(*blue) not in seen, f'opened by a tap: then ours, in one step ({[hex(c) for c in seen]})')
    m.destroy()
    expect(list(m.owned.values()) == [65536] and not m.bitmaps, 'opened by a tap: clean destroy')


TSMOVE, BAR_H = 0x4cda28, 30   # on_wm_tsmove_fun; the status bar's height


def pull_start_tests(ctx):
    """A pull over Now Playing that begins on the status bar opens Control Center at any speed; one that begins on the page never does."""
    expect = ctx.expect

    def player(cls):
        class Pull(cls):
            opened = 0

            def _hook(self, u, address, size, _):
                name = self.handlers.get(address)
                if name not in ('pull_open', 'pull_zero'): return super()._hook(u, address, size, _)
                self.opened += name == 'pull_open'
                u.reg_write(UC_MIPS_REG_V0, 0); u.reg_write(UC_MIPS_REG_PC, u.reg_read(UC_MIPS_REG_RA))

        m = Pull(); m.album(); m.tap_at(120, L.NP_ROW); m.settle(); m.reports(1); m.tick(80)
        m.handlers[PSYMS['pd_open_dialog']] = 'pull_open'
        for a in (0x5d1834, 0x4d816c): m.handlers[a] = 'pull_zero'   # airplayGetFlag, reset_poweroptions_timer
        for a in (0xa0a100, 0xa0b470, 0xa0a0fc, 0xa0a114, 0xa0a1dc, 0xa08d05, 0x98116c, 0xa0a154, pod.DATA['LOCK_PAGEFLAG'][0]):
            m.setword(a, 0)   # the other gates of stock's two handlers: open
        m.setword(m.widgets['lv_view'] + 4, BAR_H)   # the touches below carry screen coordinates
        return m

    def stock(m, fn, y):
        e = m.alloc(0x30); m.u.mem_write(e, bytes(0x30)); m.setword(e + O['PE_X'], 200); m.setword(e + O['PE_Y'], y)
        m.call(fn, a0=0, a1=e, count=2000000)

    def pull(m, y0, step):
        """Stock's order: the widget under the finger (or the one that grabbed the press), then the window manager's handler."""
        m.setword(pod.DATA['DROPDOWN_STATE'][0], 0); m.opened = 0
        page = y0 >= BAR_H
        if page: m.point('down', 200, y0)
        stock(m, pod.TSDOWN, y0)
        for y in range(y0 + step, y0 + 12 * step + 1, step):
            if page or y >= BAR_H: m.point('move', 200, y)
            stock(m, TSMOVE, y)
            if m.opened: break
        if page: m.point('abort', 200, y)
        return m.opened

    for what, cls in (('Status Bar on', L.LVN), ("Status Bar off, the panel's own events", L.LVNP)):
        m = player(cls)
        lost = [(y, s) for s in (2, 8, 24) for y in (2, 10, 18, BAR_H - 1) if pull(m, y, s) != 1]
        expect(not lost, f'{what}: a pull from the status bar opens Control Center (lost: {lost})')
        took = [(y, s) for s in (2, 8, 24) for y in (BAR_H, 50, 80) if pull(m, y, s)]
        expect(not took and m.up() == 1, f"{what}: a pull from the page stays the page's (opened: {took})")


SECTIONS = [sleep_wake_lyrics_tests, sleep_wake_queue_tests, inplace_cover_tests, idle_lyrics_fallback_tests,
            unlock_snap_tests, track_switch_shrink_tests, instant_cover_tests, one_upgrade_tests,
            pull_start_tests]
