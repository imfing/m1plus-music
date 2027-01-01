"""Persisted play queue (patch/qsave.c, docs/modules/queue-restore.md):
saving the active local play queue and position on the SD card, debounced ticks and 16-byte
checkpoints, Standby/Power-Off/Reboot flushes, boot restore with batched songtable + folder +
synthetic fallback, missing-file skipping and position remapping, Shuffle orig preservation without
reshuffling, mixed stream filtering, size-cap unlink, and kill-switch / Memory Playback Off fallback."""
import struct
from harness import *   # noqa: F401,F403  (test/patch.py initialises the harness before loading a module)
import qsave_model as QM

BK = sibling('bkmodel')

QFILE = '/mnt/mmc/.m1plus/queue'
PFILE = '/mnt/mmc/.m1plus/queue-pos'
SHUFFLE_FILE = '/mnt/data/m1plus/playback-shuffle'
MEMORY_PLAY = pod.DATA['MEMORY_PLAY'][0]
CAR_MODE = pod.DATA['CAR_MODE'][0]
G_MEMORY_INFO = pod.DATA['G_MEMORY_INFO'][0]
PLAY_QUEUE = pod.DATA['PLAY_QUEUE'][0]
DIRTY_MS = O['QSAVE_DIRTY_MS']
POS_MS = O['QSAVE_POS_MS']
PLAY_MS = O['QSAVE_PLAY_MS']
POLL_MS = O['QSAVE_POLL_MS']


class QSaveMachine(Machine):
    """Machine with SD card mounted, Memory Playback configurable, and optional routing of
    save_memoryplay_info through qsave_poweroff (to test qsave_reboot end to end)."""
    route_savemem = False

    def __init__(self, mem=2, car=0, mounted=True):
        super().__init__()
        self.setword(MEMORY_PLAY, mem)
        self.u.mem_write(CAR_MODE, bytes([car]))
        self.play_type = O['CLASS_ALL_SONGS']
        self.play_pos = 0
        self.play_time = (0, 240)
        self.play_status = 2
        self.clock = 10000
        self.mounted = mounted
        if mounted:
            self.present.add('/tmp/mmc_add')
            self.dirs.update(('/mnt/mmc', '/mnt/mmc/.m1plus'))
        self.dir_rows = {}
        self.stock_memory_ret = -1
        self.start_seek = None
        self.ui_busy = False
        self.handlers[PSYMS['stock_save_stop_trampoline']] = 'stock_save_stop'

    def _hook(self, u, address, size, _):
        name = self.handlers.get(address, '')
        if name == 'mclGetPlayType':
            self.calls.append(('mclGetPlayType',))
            u.reg_write(UC_MIPS_REG_V0, self.play_type & 0xffffffff)
            u.reg_write(UC_MIPS_REG_PC, u.reg_read(UC_MIPS_REG_RA))
            return
        if name == 'read_memory_from_file':   # stock's memoryfile reader: the record when the file exists, else -1
            self.calls.append(('read_memory_from_file',))
            rec = getattr(self, 'memfile', None)
            if rec is not None:
                u.mem_write(u.reg_read(UC_MIPS_REG_A0), rec)
            u.reg_write(UC_MIPS_REG_V0, 1 if rec is not None else 0xffffffff)
            u.reg_write(UC_MIPS_REG_PC, u.reg_read(UC_MIPS_REG_RA))
            return
        if name == '_deque_push_back':
            a0, a1 = u.reg_read(UC_MIPS_REG_A0), u.reg_read(UC_MIPS_REG_A1)
            rec = bytearray(bytes(u.mem_read(a1, O['REC_SIZE'])))
            for off in range(4, 0x30, 4):
                p = struct.unpack_from('<I', rec, off)[0]
                if p:
                    t = self.read_cstr(p).encode('latin-1')
                    a = self.malloc(len(t) + 1)
                    u.mem_write(a, t + b'\0')
                    struct.pack_into('<I', rec, off, a)
            c = self.malloc(O['REC_SIZE'])
            u.mem_write(c, bytes(rec))
            self.deques.setdefault(a0, []).append(c)
            self.calls.append(('_deque_push_back', a0, c))
            u.reg_write(UC_MIPS_REG_PC, u.reg_read(UC_MIPS_REG_RA))
            return
        if name == 'stock_save_stop':
            self.calls.append(('stock_save_stop',))
            u.reg_write(UC_MIPS_REG_V0, 1)
            u.reg_write(UC_MIPS_REG_PC, u.reg_read(UC_MIPS_REG_RA))
            return
        if name == 'save_memoryplay_info' and self.route_savemem:
            self.calls.append(('save_memoryplay_info',))
            u.reg_write(UC_MIPS_REG_PC, PSYMS['qsave_poweroff'])
            return
        if name == 'lvh_busy':
            u.reg_write(UC_MIPS_REG_V0, 1 if self.ui_busy else 0)
            u.reg_write(UC_MIPS_REG_PC, u.reg_read(UC_MIPS_REG_RA))
            return
        super()._hook(u, address, size, _)


def mk_song(m, path, title='', artist='Artist', album='Album', cue_start=0, cue_end=0, cls=0xF001, present=True):
    name = path.rsplit('/', 1)[-1]
    r = m.record(album=album, artist=artist, path=path, title=title or name, name=name)
    m.setword(r + O['REC_TYPE'], 8)
    m.setword(r + O['REC_CLASS'], cls)
    m.setword(r + O['REC_CUE_START'], cue_start)
    m.setword(r + O['REC_CUE_END'], cue_end)
    if present:
        m.present.add(path)
    return r


def set_queue(m, recs, pos=0, cls=0xF001, elapsed=0, status=2):
    dq = m.new_deque(list(recs))
    m.setword(PLAY_QUEUE, dq)
    m.play_pos = pos
    m.play_type = cls
    m.play_time = (elapsed, 300)
    m.play_status = status
    return dq


def queue_tracks(m, dq=None):
    if dq is None:
        dq = m.word(PLAY_QUEUE)
    return [(m.read_cstr(m.word(r + O['REC_PATH'])), m.s32(r + O['REC_CUE_START']), m.s32(r + O['REC_CUE_END']))
            for r in m.deques[dq]]


def tick(m, dt=1000):
    m.clock += dt
    m.call(PSYMS['qsave_tick'], count=80000000)


def save_roundtrip_tests(ctx):
    """Snapshot + checkpoint encoding matches Python model; boot restore rebuilds exact custom queue,
    CUE spans, position, play type and seek time."""
    expect = ctx.expect
    m = QSaveMachine(mem=2)
    tracks = [
        ('/mnt/mmc/Music/Alpha/01 One.flac', 0, 0),
        ('/mnt/mmc/Music/Beta/disc.flac', 120, 340),
        ('/mnt/mmc/Music/Beta/disc.flac', 340, 580),
        ("/mnt/mmc/Music/O'Brien/03 Song.mp3", 0, 0),
    ]
    recs = [mk_song(m, p, title=f'T{i}', cue_start=cs, cue_end=ce) for i, (p, cs, ce) in enumerate(tracks)]
    set_queue(m, recs, pos=2, cls=0xF001, elapsed=77, status=2)
    m.call(PSYMS['qsave_mark_dirty'])
    m.call(PSYMS['qsave_poweroff'], count=80000000)

    expect(QFILE in m.fs and PFILE in m.fs, 'poweroff wrote both queue snapshot and 16-byte checkpoint')
    expect(('stock_savemem',) in m.calls, 'poweroff still falls through to stock save_memoryplay_info')
    snap = QM.decode_snapshot(m.fs[QFILE])
    cp = QM.decode_pos(m.fs[PFILE])
    expect(snap['tracks'] == tracks, f'snapshot tracks match exact custom order ({snap["tracks"]})')
    expect((snap['pos'], snap['elapsed'], snap['type'], snap['orig']) == (2, 77, 0xF001, None), f'header fields match ({snap})')
    expect((cp['snapshot'], cp['pos'], cp['elapsed']) == (snap['checksum'], 2, 77), f'checkpoint matches snapshot ({cp})')

    # Fresh boot machine with library rows in different order (simulates SQLite query order)
    b = QSaveMachine(mem=2)
    b.fs[QFILE] = m.fs[QFILE]
    b.fs[PFILE] = m.fs[PFILE]
    b.class_lists[0xF001] = [mk_song(b, p, title=f'T{i}', cue_start=cs, cue_end=ce)
                             for i, (p, cs, ce) in reversed(list(enumerate(tracks)))]
    out = b.new_deque([])
    pos = b.call(PSYMS['qsave_restore'], a0=out, count=80000000)
    expect(pos == 2, f'restore returned saved position 2 (got {pos})')
    expect(queue_tracks(b, out) == tracks, f'restored queue keeps exact custom order and CUE ranges ({queue_tracks(b, out)})')
    expect(b.word(G_MEMORY_INFO) == 0xF001, 'g_memory_info[0] holds the restored play type')
    expect(b.start_seek == 77, f'Memory Playback Location restores elapsed 77 s (got {b.start_seek})')
    expect(all(c[0] != 'stock_memory' for c in b.calls), 'stock memeory_startplayer was not needed')

    # Stock's memoryfile record is loaded into g_memory_info, then word 0 is ours
    b_mem = QSaveMachine(mem=2)
    b_mem.fs[QFILE] = m.fs[QFILE]
    b_mem.fs[PFILE] = m.fs[PFILE]
    b_mem.class_lists[0xF001] = [mk_song(b_mem, p, cue_start=cs, cue_end=ce) for p, cs, ce in tracks]
    rec = bytearray(O['QSAVE_MEMREC'])
    struct.pack_into('<I', rec, 0, 1)
    rec[0x8] = ord('A')
    rec[0x208] = ord('B')
    rec[0x300] = 0x5a
    b_mem.memfile = bytes(rec)
    b_mem.call(PSYMS['qsave_restore'], a0=b_mem.new_deque([]), count=80000000)
    expect(b_mem.word(G_MEMORY_INFO) == 0xF001 and b_mem.u.mem_read(G_MEMORY_INFO + 0x300, 1)[0] == 0x5a,
           'restore leaves stock browse record in g_memory_info, word 0 is the restored type')
    b_nomem = QSaveMachine(mem=2)
    b_nomem.fs[QFILE] = m.fs[QFILE]
    b_nomem.fs[PFILE] = m.fs[PFILE]
    b_nomem.class_lists[0xF001] = [mk_song(b_nomem, p, cue_start=cs, cue_end=ce) for p, cs, ce in tracks]
    expect(b_nomem.call(PSYMS['qsave_restore'], a0=b_nomem.new_deque([]), count=80000000) == 2,
           'restore still succeeds without a stock memoryfile')

    # Memory Playback = Track (1): same queue & pos, seek time 0
    b2 = QSaveMachine(mem=1)
    b2.fs[QFILE] = m.fs[QFILE]
    b2.fs[PFILE] = m.fs[PFILE]
    b2.class_lists[0xF001] = [mk_song(b2, p, cue_start=cs, cue_end=ce) for p, cs, ce in tracks]
    out2 = b2.new_deque([])
    pos2 = b2.call(PSYMS['qsave_restore'], a0=out2, count=80000000)
    expect(pos2 == 2 and b2.start_seek == 0, f'Memory Playback Track restores track 2 at 0 s ({pos2}, {b2.start_seek})')

    # Multi-batch restore (> QSAVE_BATCH tracks) with a duplicate entry
    n_many = O['QSAVE_BATCH'] + 40
    many = [(f'/mnt/mmc/Music/m{i:03d}.flac', 0, 0) for i in range(n_many)]
    many.append(many[5])   # duplicate song in custom queue
    blob, checksum = QM.encode_snapshot(many, pos=n_many - 1, elapsed=42, play_type=0xF001)
    b3 = QSaveMachine(mem=2)
    b3.fs[QFILE] = blob
    b3.fs[PFILE] = QM.encode_pos(checksum, n_many - 1, 42)
    b3.class_lists[0xF001] = [mk_song(b3, p) for p, _, _ in many[:-1]]
    out3 = b3.new_deque([])
    pos3 = b3.call(PSYMS['qsave_restore'], a0=out3, count=200000000)
    expect(pos3 == n_many - 1 and queue_tracks(b3, out3) == many,
           f'multi-batch restore ({len(many)} tracks + duplicate) succeeded (pos={pos3}, got={len(b3.deques[out3])})')
    expect(len(b3.queries) == 2, f'batched into 2 songtable IN queries (got {len(b3.queries)})')


def checkpoint_and_debounce_tests(ctx):
    """Dirty debounce coalesces edits; track changes and 30 s playback update only the 16-byte
    checkpoint; Standby (rd_save_stop) and Reboot (qsave_reboot) flush immediately."""
    expect = ctx.expect
    m = QSaveMachine(mem=2)
    recs = [mk_song(m, f'/mnt/mmc/Music/{i}.flac') for i in range(4)]
    set_queue(m, recs, pos=0, elapsed=5, status=2)
    m.call(PSYMS['qsave_mark_dirty'])

    tick(m, 1000)   # stamps dirty_at
    expect(QFILE not in m.fs, 'first tick stamps dirty_at without writing immediately')
    tick(m, DIRTY_MS - 1000)
    expect(QFILE not in m.fs, 'still debouncing before QSAVE_DIRTY_MS')
    tick(m, 1000)
    expect(QFILE in m.fs and PFILE in m.fs, 'dirty snapshot written after QSAVE_DIRTY_MS')
    snap_bytes = m.fs[QFILE]
    snap_sum = QM.decode_snapshot(snap_bytes)['checksum']

    # Track advances: only queue-pos changes, queue file bytes stay identical
    m.play_pos = 1
    m.play_time = (12, 240)
    m.calls.clear()
    pos_before = m.fs[PFILE]
    tick(m, POLL_MS)
    expect(m.fs[PFILE] == pos_before, 'a track change is not written on the first poll that sees it')
    m.play_pos = 2   # holding Next: the position keeps moving, so nothing is written
    tick(m, POLL_MS)
    m.play_pos = 1
    expect(m.fs[PFILE] == pos_before, 'a position that keeps changing never writes the checkpoint')
    tick(m, POLL_MS)
    expect(m.fs[PFILE] == pos_before, 'the new position is only noted, not yet stable')
    tick(m, max(POS_MS, POLL_MS))
    cp = QM.decode_pos(m.fs[PFILE])
    expect(m.fs[QFILE] == snap_bytes, 'track change does not rewrite the full queue snapshot')
    expect((cp['snapshot'], cp['pos'], cp['elapsed']) == (snap_sum, 1, 12), f'checkpoint updated to pos 1 @ 12 s ({cp})')

    # Steady playback: updates checkpoint after QSAVE_PLAY_MS
    m.play_time = (45, 240)
    tick(m, PLAY_MS)
    cp2 = QM.decode_pos(m.fs[PFILE])
    expect((cp2['pos'], cp2['elapsed']) == (1, 45), f'30 s playback updates checkpoint ({cp2})')

    # Standby (rd_save_stop) flushes immediately before stock_save_stop
    m.play_pos = 2
    m.play_time = (88, 240)
    m.calls.clear()
    m.call(PSYMS['rd_save_stop'], count=80000000)
    cp3 = QM.decode_pos(m.fs[PFILE])
    expect((cp3['pos'], cp3['elapsed']) == (2, 88), f'Standby rd_save_stop flushed pos 2 @ 88 s ({cp3})')

    # Reboot (qsave_reboot) saves via save_memoryplay_info before stock_reboot
    m.route_savemem = True
    m.play_pos = 3
    m.play_time = (19, 240)
    m.calls.clear()
    m.call(PSYMS['qsave_reboot'], count=80000000)
    cp4 = QM.decode_pos(m.fs[PFILE])
    expect((cp4['pos'], cp4['elapsed']) == (3, 19), f'Reboot flushed pos 3 @ 19 s ({cp4})')
    expect(('save_memoryplay_info',) in m.calls and ('stock_savemem',) in m.calls and ('stock_reboot',) in m.calls,
           f'Reboot called save_memoryplay_info and stock_reboot ({m.calls})')

    # Restoring uses the newer checkpoint's pos/elapsed over the snapshot header
    b = QSaveMachine(mem=2)
    b.fs[QFILE] = m.fs[QFILE]
    b.fs[PFILE] = m.fs[PFILE]
    b.class_lists[0xF001] = [mk_song(b, f'/mnt/mmc/Music/{i}.flac') for i in range(4)]
    out = b.new_deque([])
    pos = b.call(PSYMS['qsave_restore'], a0=out, count=80000000)
    expect(pos == 3 and b.start_seek == 19, f'restore picked up checkpoint pos 3 @ 19 s ({pos}, {b.start_seek})')

    # Paused right after boot (mclGetPlayTime reports 0 before unpause): immediate poweroff keeps 19 s
    set_queue(b, b.deques[out], pos=3, cls=0xF001, elapsed=0, status=3)
    b.call(PSYMS['qsave_poweroff'], count=80000000)
    cp5 = QM.decode_pos(b.fs[PFILE])
    expect(cp5['elapsed'] == 19, f'poweroff while still paused after boot keeps resumed 19 s ({cp5})')

    # Replacing the playing track at the same index (without mclLoadPlayList) must NOT inherit 19 s
    b_alt = QSaveMachine(mem=2)
    b_alt.fs[QFILE] = m.fs[QFILE]
    b_alt.fs[PFILE] = m.fs[PFILE]
    b_alt.class_lists[0xF001] = [mk_song(b_alt, f'/mnt/mmc/Music/{i}.flac') for i in range(4)]
    out_alt = b_alt.new_deque([])
    expect(b_alt.call(PSYMS['qsave_restore'], a0=out_alt, count=80000000) == 3, 'boot restore at pos 3 @ 19 s')
    other = [mk_song(b_alt, f'/mnt/mmc/Other/{i}.flac') for i in range(4)]
    set_queue(b_alt, other, pos=3, cls=0xF001, elapsed=0, status=3)
    b_alt.call(PSYMS['qsave_poweroff'], count=80000000)
    cp_alt = QM.decode_pos(b_alt.fs[PFILE])
    expect(cp_alt['pos'] == 3 and cp_alt['elapsed'] == 0,
           f'different track at same index 3 does not inherit resumed 19 s ({cp_alt})')

    # Loading a new queue via sh_load_playlist (even with the same file at index 3) must NOT inherit 19 s
    b_load = QSaveMachine(mem=2)
    b_load.fs[QFILE] = m.fs[QFILE]
    b_load.fs[PFILE] = m.fs[PFILE]
    same_rows = [mk_song(b_load, f'/mnt/mmc/Music/{i}.flac') for i in range(4)]
    b_load.class_lists[0xF001] = same_rows
    out_load = b_load.new_deque([])
    expect(b_load.call(PSYMS['qsave_restore'], a0=out_load, count=80000000) == 3, 'boot restore for load test')
    # First sh_load_playlist consumes the boot restore; second is a user-started new queue
    b_load.call(PSYMS['sh_load_playlist'], a0=out_load, a1=3, a2=0xF001, count=80000000)
    new_dq = b_load.new_deque(same_rows)
    b_load.call(PSYMS['sh_load_playlist'], a0=new_dq, a1=3, a2=0xF001, count=80000000)
    b_load.play_time = (0, 240)
    b_load.play_status = 3
    b_load.call(PSYMS['qsave_poweroff'], count=80000000)
    cp_load = QM.decode_pos(b_load.fs[PFILE])
    expect(cp_load['pos'] == 3 and cp_load['elapsed'] == 0,
           f'new queue loaded via sh_load_playlist does not inherit resumed 19 s ({cp_load})')


def shuffle_restore_tests(ctx):
    """Restored queue with Shuffle ON is not reshuffled by sh_load_playlist, and keeps sh.orig so
    turning Shuffle OFF after reboot restores the original unshuffled order."""
    expect = ctx.expect
    m = QSaveMachine(mem=2)
    m.fs[SHUFFLE_FILE] = b'1\n'
    paths = [f'/mnt/mmc/Music/{i}.flac' for i in range(6)]
    orig_order = [2, 5, 0, 4, 1, 3]
    # Simulate a shuffled queue: slot s holds original track orig_order[s]
    shuffled_tracks = [(paths[orig_order[s]], 0, 0) for s in range(6)]
    blob, checksum = QM.encode_snapshot(shuffled_tracks, pos=1, elapsed=33, play_type=0xF001, orig=orig_order)
    m.fs[QFILE] = blob
    m.fs[PFILE] = QM.encode_pos(checksum, 1, 33)
    m.class_lists[0xF001] = [mk_song(m, p) for p in paths]

    out = m.new_deque([])
    pos = m.call(PSYMS['qsave_restore'], a0=out, count=80000000)
    expect(pos == 1, f'restore pos == 1 ({pos})')
    # Simulate home_page_init -> playing_page_init -> start_player -> mclLoadPlayList (sh_load_playlist)
    m.call(PSYMS['sh_load_playlist'], a0=out, a1=pos, a2=0xF001, count=80000000)
    expect(queue_tracks(m) == shuffled_tracks and m.play_pos == 1,
           f'sh_load_playlist preserved exact saved shuffled order and pos 1 ({queue_tracks(m)}, pos={m.play_pos})')

    m.install_libcstl()
    expect(m.call(PSYMS['pod_clear_upnext'], a0=1, count=80000000) == 1 and queue_tracks(m) == shuffled_tracks[:2],
           'Clear after reboot keeps the playing track and history')
    expect(m.call(PSYMS['pod_queue_undo'], count=80000000) == 1 and queue_tracks(m) == shuffled_tracks,
           'Undo after reboot restores the shuffled queue')

    # Turning Shuffle OFF restores the original unshuffled order and follows the playing track (orig_order[1] == 5)
    m.call(PSYMS['pod_set_shuffle'], a0=0, count=80000000)
    expect([p for p, _, _ in queue_tracks(m)] == paths and m.play_pos == 5,
           f'Shuffle OFF after reboot restored original order and moved pos to 5 ({[p for p, _, _ in queue_tracks(m)]}, pos={m.play_pos})')

    # Powering off while still paused after toggling Shuffle keeps the boot-resumed 33 s at the new index 5
    m.play_time = (0, 240)
    m.play_status = 3
    m.call(PSYMS['qsave_poweroff'], count=80000000)
    cp = QM.decode_pos(m.fs[PFILE])
    expect(cp['pos'] == 5 and cp['elapsed'] == 33,
           f'toggling Shuffle while paused preserves pending 33 s resume time at new pos 5 ({cp})')


def put_book(m, path, samples=1000, avail=60000):
    """An MP4 of that many samples on the card, and the memory the guard (bk_mp4_fits) finds."""
    m.fs[path] = BK.FTYP + BK.MDAT + BK.moov(BK.stsz(samples))
    m.fs[BK.MEMINFO] = f'MemAvailable: {avail} kB\n'.encode()


def book_guard_tests(ctx):
    """An audiobook file the MP4 memory guard refuses is not queued at boot, by us or by stock's resume."""
    expect = ctx.expect
    d = '/mnt/mmc/Audiobooks/Long'
    small, big, last = f'{d}/1.m4b', f'{d}/2.m4a', f'{d}/3.mp3'
    song = '/mnt/mmc/Music/long.m4a'

    def boot(paths, pos, known=()):
        b = QSaveMachine(mem=2)
        blob, checksum = QM.encode_snapshot([(p, 0, 0) for p in paths], pos=pos, elapsed=55, play_type=0xF001)
        b.fs[QFILE], b.fs[PFILE] = blob, QM.encode_pos(checksum, pos, 55)
        put_book(b, small)
        for p in (big, song): put_book(b, p, samples=4_000_000)
        b.present.add(last)
        b.class_lists[0xF001] = [mk_song(b, p, present=False) for p in known]
        b.stock_memory_ret = 7
        out = b.new_deque([])
        r = b.call(PSYMS['qsave_restore'], a0=out, count=80000000)
        return b, r, [p for p, _, _ in queue_tracks(b, out)], ('stock_memory', out) in b.calls
    b, r, got, _ = boot([small, big, last], 0)
    expect((r, got, b.start_seek) == (0, [small, last], 55), f'the refused part is left out, the rest stays ({r}, {got}, {b.start_seek})')
    b, r, got, _ = boot([small, big, last], 1, known=[big])
    expect((r, got, b.start_seek) == (1, [small, last], 0), f'refused while playing, though in songtable: the next one from its start ({r}, {got}, {b.start_seek})')
    b, r, got, stock = boot([big], 0, known=[big])
    expect((r, got, stock) == (0xFFFFFFFF, [], False), f"nothing left: nothing resumes, stock's resume is not asked for the same file ({r}, {got}, {stock})")
    b, r, got, _ = boot([song], 0, known=[song])
    expect((r, got) == (0, [song]), f'a song outside Audiobooks is not guarded ({r}, {got})')


def missing_and_fallback_tests(ctx):
    """Missing files are skipped; missing playing track advances to next survivor with elapsed 0;
    unscanned folder files (toolsLoadDirectory) and synthetic fallback (.m4b) restore cleanly."""
    expect = ctx.expect
    b = QSaveMachine(mem=2)
    tracks = [
        ('/mnt/mmc/Music/gone0.flac', 0, 0),
        ('/mnt/mmc/Music/gone1.flac', 0, 0),
        ('/mnt/mmc/Podcasts/ShowA/ep1.mp3', 0, 0),
        ('/mnt/mmc/Audiobooks/BookB/part1.m4b', 0, 0),
        ('/mnt/mmc/Music/ok4.flac', 0, 0),
    ]
    blob, checksum = QM.encode_snapshot(tracks, pos=1, elapsed=55, play_type=0xF001)
    b.fs[QFILE] = blob
    b.fs[PFILE] = QM.encode_pos(checksum, 1, 55)

    # ok4 is in songtable; ep1 is only in toolsLoadDirectory; part1.m4b is on disk only (synthetic fallback); gone0/gone1 absent
    b.class_lists[0xF001] = [mk_song(b, '/mnt/mmc/Music/ok4.flac', title='OK4')]
    ep1 = mk_song(b, '/mnt/mmc/Podcasts/ShowA/ep1.mp3', title='Ep 1')
    b.dir_rows['/mnt/mmc/Podcasts/ShowA'] = [ep1]
    put_book(b, '/mnt/mmc/Audiobooks/BookB/part1.m4b')

    out = b.new_deque([])
    pos = b.call(PSYMS['qsave_restore'], a0=out, count=80000000)
    got = [p for p, _, _ in queue_tracks(b, out)]
    expect(got == ['/mnt/mmc/Podcasts/ShowA/ep1.mp3', '/mnt/mmc/Audiobooks/BookB/part1.m4b', '/mnt/mmc/Music/ok4.flac'],
           f'survivors restored via songtable + toolsLoadDirectory + synth ({got})')
    expect(pos == 0 and b.start_seek == 0,
           f'missing playing track advanced to first survivor after it (ep1 -> index 0) at 0 s ({pos}, {b.start_seek})')
    expect(all(b.word(r + O['REC_CLASS']) == 0xF001 for r in b.deques[out]),
           'restored records carry the saved class (Podcast/Audiobook stays 0xf001)')

    # Alternating unindexed folders: each unique folder is scanned once via toolsLoadDirectory, order preserved
    b2 = QSaveMachine(mem=2)
    dir_a, dir_b = '/mnt/mmc/Podcasts/DirA', '/mnt/mmc/Podcasts/DirB'
    rows_a = [mk_song(b2, f'{dir_a}/a{i:02d}.mp3', title=f'A{i}') for i in range(20)]
    rows_b = [mk_song(b2, f'{dir_b}/b{i:02d}.mp3', title=f'B{i}') for i in range(20)]
    b2.dir_rows[dir_a] = rows_a
    b2.dir_rows[dir_b] = rows_b
    alt_tracks = []
    for i in range(20):
        alt_tracks.append((f'{dir_a}/a{i:02d}.mp3', 0, 0))
        alt_tracks.append((f'{dir_b}/b{i:02d}.mp3', 0, 0))
    blob2, sum2 = QM.encode_snapshot(alt_tracks, pos=5, elapsed=12, play_type=0xF001)
    b2.fs[QFILE] = blob2
    b2.fs[PFILE] = QM.encode_pos(sum2, 5, 12)
    out2 = b2.new_deque([])
    pos2 = b2.call(PSYMS['qsave_restore'], a0=out2, count=80000000)
    dir_calls = [c for c in b2.calls if c[0] == 'toolsLoadDirectory']
    expect(pos2 == 5 and queue_tracks(b2, out2) == alt_tracks,
           f'alternating unindexed tracks restored in exact order ({pos2}, n={len(b2.deques[out2])})')
    expect(len(dir_calls) == 2, f'alternating 2-folder queue called toolsLoadDirectory twice, not 40x ({len(dir_calls)})')

    # Many unindexed folders (including CUE tracks past the cap): toolsLoadDirectory is capped at
    # QSAVE_DIR_MAX, and remaining tracks (with CUE offsets) still restore via synthetic records
    b3 = QSaveMachine(mem=2)
    n_dirs = O['QSAVE_DIR_MAX'] + 5
    many_tracks = []
    for i in range(n_dirs):
        d = f'/mnt/mmc/Unscanned/F{i:03d}'
        p = f'{d}/album.flac'
        cs, ce = (i * 100, i * 100 + 95) if i >= O['QSAVE_DIR_MAX'] else (0, 0)
        b3.dir_rows[d] = [mk_song(b3, p, title=f'F{i}', cue_start=cs, cue_end=ce)]
        many_tracks.append((p, cs, ce))
    blob3, sum3 = QM.encode_snapshot(many_tracks, pos=n_dirs - 1, elapsed=7, play_type=0xF001)
    b3.fs[QFILE] = blob3
    b3.fs[PFILE] = QM.encode_pos(sum3, n_dirs - 1, 7)
    out3 = b3.new_deque([])
    pos3 = b3.call(PSYMS['qsave_restore'], a0=out3, count=80000000)
    dir_calls3 = [c for c in b3.calls if c[0] == 'toolsLoadDirectory']
    expect(len(dir_calls3) == O['QSAVE_DIR_MAX'],
           f'toolsLoadDirectory capped at QSAVE_DIR_MAX={O["QSAVE_DIR_MAX"]} (got {len(dir_calls3)})')
    expect(pos3 == n_dirs - 1 and b3.start_seek == 7 and queue_tracks(b3, out3) == many_tracks,
           f'CUE and plain tracks past QSAVE_DIR_MAX restored via synth ({pos3}, seek={b3.start_seek}, n={len(b3.deques[out3])})')


def guard_and_corruption_tests(ctx):
    """Kill switch, Memory Playback Off, corrupt/truncated snapshots, all-missing files, streams,
    mixed Subsonic rows, and over-cap queues all behave safely."""
    expect = ctx.expect

    # 1. Corrupt checksum -> stock fallback
    for label, mutate in (
        ('bad checksum', lambda d: d[:12] + struct.pack('<I', 0xDEADBEEF) + d[16:]),
        ('truncated', lambda d: d[:-3]),
        ('trailing byte', lambda d: d + b'X'),
        ('bad magic', lambda d: b'XXXX' + d[4:]),
    ):
        b = QSaveMachine(mem=2)
        b.stock_memory_ret = 7
        raw, _ = QM.encode_snapshot([('/mnt/mmc/Music/a.flac', 0, 0)], pos=0, elapsed=10)
        b.fs[QFILE] = mutate(raw)
        out = b.new_deque([])
        r = b.call(PSYMS['qsave_restore'], a0=out, count=80000000)
        expect(r == 7 and ('stock_memory', out) in b.calls, f'{label}: fell back to stock_memory ({r})')

    # 2. Kill switch -> stock fallback (no card read)
    b = QSaveMachine(mem=2)
    b.stock_memory_ret = 4
    b.present.add('/mnt/mmc/m1plus-off')
    raw, _ = QM.encode_snapshot([('/mnt/mmc/Music/a.flac', 0, 0)], pos=0, elapsed=10)
    b.fs[QFILE] = raw
    b.class_lists[0xF001] = [mk_song(b, '/mnt/mmc/Music/a.flac')]
    out = b.new_deque([])
    expect(b.call(PSYMS['qsave_restore'], a0=out, count=80000000) == 4 and ('stock_memory', out) in b.calls,
           'kill switch falls back to stock_memory')

    b.route_savemem = True
    b.fs[PFILE] = checkpoint = bytes(range(16))
    set_queue(b, [mk_song(b, '/mnt/mmc/Music/b.flac')])
    for entry, stock in [('qsave_poweroff', 'stock_savemem'), ('rd_save_stop', 'stock_save_stop'),
                         ('qsave_reboot', 'stock_reboot')]:
        b.calls.clear()
        b.call(PSYMS[entry], count=80000000)
        expect(b.fs.get(QFILE) == raw and b.fs.get(PFILE) == checkpoint and (stock,) in b.calls
               and ('save_memoryplay_info',) not in b.calls,
               f'kill switch preserves both queue files and runs only the stock path on {entry}')

    # 3. Memory Playback Off and Car Mode Off -> stock fallback and no saves
    b = QSaveMachine(mem=0, car=0)
    b.stock_memory_ret = -1
    b.fs[QFILE] = raw
    out = b.new_deque([])
    expect(b.call(PSYMS['qsave_restore'], a0=out, count=80000000) == 0xFFFFFFFF and ('stock_memory', out) in b.calls,
           'Memory Playback Off falls back to stock')
    recs = [mk_song(b, '/mnt/mmc/Music/a.flac')]
    set_queue(b, recs, pos=0, elapsed=10)
    b.fs.pop(QFILE, None)
    b.call(PSYMS['qsave_mark_dirty'])
    b.call(PSYMS['qsave_flush'], count=80000000)
    expect(QFILE not in b.fs, 'Memory Playback Off writes nothing')

    # 4. Mixed local + Subsonic HTTP rows -> only local rows saved, pos remapped; playing HTTP resets elapsed
    m = QSaveMachine(mem=2)
    r0 = mk_song(m, 'http://nas/rest/stream?id=1', present=False)
    r1 = mk_song(m, '/mnt/mmc/Music/local1.flac')
    r2 = mk_song(m, '/mnt/mmc/Music/local2.flac')
    set_queue(m, [r0, r1, r2], pos=2, elapsed=15)
    m.call(PSYMS['qsave_mark_dirty'])
    m.call(PSYMS['qsave_flush'], count=80000000)
    snap = QM.decode_snapshot(m.fs[QFILE])
    expect(snap['tracks'] == [('/mnt/mmc/Music/local1.flac', 0, 0), ('/mnt/mmc/Music/local2.flac', 0, 0)] and snap['pos'] == 1,
           f'HTTP stream row skipped and pos remapped 2 -> 1 ({snap})')

    # Switching from local2 (raw 2 -> local 1) to local1 (raw 1 -> local 0) must still trigger a checkpoint
    # even though raw index 1 equals the previously saved local index 1
    m.play_pos = 1
    m.play_time = (15, 300)
    tick(m, POLL_MS)
    tick(m, max(POS_MS, POLL_MS))
    cp_mix = QM.decode_pos(m.fs[PFILE])
    expect(cp_mix['pos'] == 0 and cp_mix['elapsed'] == 15,
           f'mixed queue switch raw 2 -> raw 1 updated checkpoint to local pos 0 ({cp_mix})')

    # Playing row is the HTTP stream @ 90 s: selects next local track (index 0) with elapsed reset to 0 s
    set_queue(m, [r0, r1, r2], pos=0, elapsed=90)
    m.call(PSYMS['qsave_mark_dirty'])
    m.call(PSYMS['qsave_flush'], count=80000000)
    cp_http = QM.decode_pos(m.fs[PFILE])
    expect(cp_http['pos'] == 0 and cp_http['elapsed'] == 0,
           f'playing HTTP stream @ 90 s resets elapsed to 0 for next local song ({cp_http})')

    # Playing row is a trailing HTTP stream @ 90 s: wraps to first local track with elapsed reset to 0 s
    set_queue(m, [r1, r0], pos=1, elapsed=90)
    m.call(PSYMS['qsave_mark_dirty'])
    m.call(PSYMS['qsave_flush'], count=80000000)
    cp_http2 = QM.decode_pos(m.fs[PFILE])
    expect(cp_http2['pos'] == 0 and cp_http2['elapsed'] == 0,
           f'trailing HTTP stream @ 90 s resets elapsed to 0 ({cp_http2})')

    # 5. Over-cap queue (> QSAVE_MAX) unlinks previous snapshot so stock resume takes over
    big_rec = mk_song(m, '/mnt/mmc/Music/big.flac')
    set_queue(m, [big_rec] * (O['QSAVE_MAX'] + 1), pos=0, elapsed=1)
    m.call(PSYMS['qsave_mark_dirty'])
    m.call(PSYMS['qsave_flush'], count=80000000)
    expect(QFILE not in m.fs and PFILE not in m.fs, 'queue past QSAVE_MAX unlinks old snapshot files')

    # 6. Unhooked stock queue mutation (e.g. More sheet Delete song) detected by hash poll
    m = QSaveMachine(mem=2)
    r_a = mk_song(m, '/mnt/mmc/Music/a.flac')
    r_b = mk_song(m, '/mnt/mmc/Music/b.flac')
    dq = set_queue(m, [r_a, r_b], pos=0, elapsed=10)
    m.call(PSYMS['qsave_mark_dirty'])
    m.call(PSYMS['qsave_flush'], count=80000000)
    expect(len(QM.decode_snapshot(m.fs[QFILE])['tracks']) == 2, 'initial 2-song queue saved')
    m.deques[dq].pop()   # stock removed track b without calling qsave_mark_dirty
    tick(m, POLL_MS)
    expect(QM.decode_snapshot(m.fs[QFILE])['tracks'] == [('/mnt/mmc/Music/a.flac', 0, 0)],
           'hash poll detected unhooked stock queue deletion and rewrote snapshot')


def edit_integration_tests(ctx):
    """Play Next / Play After, Queue move / remove / Clear mark queue dirty and survive a simulated
    power-off + reboot."""
    expect = ctx.expect
    m = QSaveMachine(mem=2)
    m.install_libcstl()
    a = mk_song(m, '/mnt/mmc/Music/a.flac', title='A')
    b = mk_song(m, '/mnt/mmc/Music/b.flac', title='B')
    c = mk_song(m, '/mnt/mmc/Music/c.flac', title='C')
    d = mk_song(m, '/mnt/mmc/Music/d.flac', title='D')
    set_queue(m, [a, b], pos=0, elapsed=25)
    m.call(PSYMS['qsave_flush'], count=80000000)

    # Play Next: insert c at pos+1 -> [a, c, b]
    ins = m.new_deque([c])
    expect(m.call(PSYMS['pod_queue_insert'], a0=ins, a1=0, count=80000000) == 1, 'Play Next succeeded')
    # Play After: append d -> [a, c, b, d]
    ins2 = m.new_deque([d])
    expect(m.call(PSYMS['pod_queue_insert'], a0=ins2, a1=1, count=80000000) == 1, 'Play After succeeded')
    # Remove b (index 2) -> [a, c, d]
    expect(m.call(PSYMS['pod_queue_remove'], a0=2, count=80000000) == 1, 'Remove succeeded')

    # Power off flushes dirty queue immediately
    m.call(PSYMS['qsave_poweroff'], count=80000000)
    snap = QM.decode_snapshot(m.fs[QFILE])
    expect([p for p, _, _ in snap['tracks']] == ['/mnt/mmc/Music/a.flac', '/mnt/mmc/Music/c.flac', '/mnt/mmc/Music/d.flac'],
           f'Play Next + Play After + Remove persisted ({snap["tracks"]})')

    # Clear Up Next -> only [a] remains and persists
    expect(m.call(PSYMS['pod_clear_upnext'], count=80000000) == 1, 'Clear Up Next succeeded')
    m.call(PSYMS['qsave_poweroff'], count=80000000)
    snap2 = QM.decode_snapshot(m.fs[QFILE])
    expect([p for p, _, _ in snap2['tracks']] == ['/mnt/mmc/Music/a.flac'],
           f'Clear Up Next persisted as 1-song queue ({snap2["tracks"]})')


def motion_defer_tests(ctx):
    """qsave_tick defers synchronous card fsync while m1_screen_lit() && lvh_busy() up to 5 s,
    flushing on the first idle tick; screen off and qsave_flush (Standby/Power Off/Reboot) write at once."""
    expect = ctx.expect
    m = QSaveMachine(mem=2)
    m.handlers[PSYMS['lvh_busy']] = 'lvh_busy'
    recs = [mk_song(m, f'/mnt/mmc/Music/{i}.flac') for i in range(4)]
    set_queue(m, recs, pos=0, elapsed=10, status=2)
    m.call(PSYMS['qsave_mark_dirty'])

    # 1. Dirty queue snapshot deferred while lit & busy, flushed on first idle tick
    m.ui_busy = True
    tick(m, 1000)   # stamps dirty_at
    m.calls.clear()
    tick(m, DIRTY_MS + 1000)
    expect(QFILE not in m.fs and not any(c[0] == 'fsync' for c in m.calls),
           'dirty snapshot write is deferred while UI is busy')
    m.ui_busy = False
    tick(m, 1000)
    expect(QFILE in m.fs and PFILE in m.fs, 'deferred dirty snapshot flushes on first idle tick')

    # 2. Track change checkpoint deferred while busy, flushed on very next 1 s idle tick (no extra POLL_MS wait)
    m.play_pos = 1
    m.play_time = (22, 240)
    tick(m, POLL_MS)   # notes chg_pos = 1
    m.ui_busy = True
    m.calls.clear()
    pos_before = m.fs[PFILE]
    tick(m, max(POS_MS, POLL_MS))
    expect(m.fs[PFILE] == pos_before and not any(c[0] == 'fsync' for c in m.calls),
           'track-change checkpoint is deferred while UI is busy')
    m.ui_busy = False
    tick(m, 1000)
    cp = QM.decode_pos(m.fs[PFILE])
    expect((cp['pos'], cp['elapsed']) == (1, 22), f'deferred track-change checkpoint flushed on first idle tick ({cp})')

    # 2b. Track change while another deferred track change is pending still respects QSAVE_POS_MS debounce
    m.play_pos = 2
    m.play_time = (8, 240)
    tick(m, POLL_MS)   # notes chg_pos = 2
    m.ui_busy = True
    pos_before = m.fs[PFILE]
    tick(m, max(POS_MS, POLL_MS))   # defers pos=2 (qs.pend = 1)
    expect(m.fs[PFILE] == pos_before, 'pos=2 checkpoint deferred while busy')
    m.play_pos = 3   # skip to track 3 @ 0 s while deferred
    m.play_time = (0, 240)
    m.ui_busy = False
    tick(m, 1000)   # must NOT bypass debounce and write track 3 @ 0 s immediately
    expect(m.fs[PFILE] == pos_before, 'resuming from deferral re-checks track stability instead of writing new track at 0 s')
    tick(m, max(POS_MS, POLL_MS))
    cp_deb = QM.decode_pos(m.fs[PFILE])
    expect((cp_deb['pos'], cp_deb['elapsed']) == (3, 0), f'track 3 written once stable for QSAVE_POS_MS ({cp_deb})')
    # Reset back to pos=1 for subsequent periodic check
    m.play_pos = 1
    m.play_time = (22, 240)
    m.call(PSYMS['qsave_flush'], count=80000000)

    # 3. Periodic playback checkpoint deferred while busy, force-flushed at 5 s deferral cap
    m.play_time = (55, 240)
    m.ui_busy = True
    m.calls.clear()
    pos_before = m.fs[PFILE]
    tick(m, PLAY_MS)
    expect(m.fs[PFILE] == pos_before and not any(c[0] == 'fsync' for c in m.calls),
           'periodic checkpoint is deferred while UI is busy')
    for _ in range(4):
        tick(m, 1000)
    expect(m.fs[PFILE] == pos_before, 'periodic checkpoint remains deferred under 5 s cap')
    tick(m, 1000)
    cp2 = QM.decode_pos(m.fs[PFILE])
    expect((cp2['pos'], cp2['elapsed']) == (1, 55), f'5 s deferral cap force-flushes checkpoint even while busy ({cp2})')
    m.ui_busy = False
    tick(m, 1000)   # idle tick resets deferral timer for subsequent gestures

    # 4. Screen off writes immediately even if lvh_busy() reports 1
    m.play_time = (95, 240)
    m.ui_busy = True
    m.screen(0)
    tick(m, PLAY_MS)
    cp3 = QM.decode_pos(m.fs[PFILE])
    expect((cp3['pos'], cp3['elapsed']) == (1, 95), f'screen off writes checkpoint immediately ({cp3})')
    m.screen(1)

    # 5. Standby / Power Off / Reboot flush immediately even while lit & busy
    m.ui_busy = True
    m.play_pos = 2
    m.play_time = (11, 240)
    m.call(PSYMS['rd_save_stop'], count=80000000)
    cp4 = QM.decode_pos(m.fs[PFILE])
    expect((cp4['pos'], cp4['elapsed']) == (2, 11), f'Standby rd_save_stop flushes immediately while busy ({cp4})')

    m.play_pos = 3
    m.play_time = (33, 240)
    m.call(PSYMS['qsave_poweroff'], count=80000000)
    cp5 = QM.decode_pos(m.fs[PFILE])
    expect((cp5['pos'], cp5['elapsed']) == (3, 33), f'Power Off flushes immediately while busy ({cp5})')

    m.route_savemem = True
    m.play_time = (44, 240)
    m.call(PSYMS['qsave_reboot'], count=80000000)
    cp6 = QM.decode_pos(m.fs[PFILE])
    expect((cp6['pos'], cp6['elapsed']) == (3, 44), f'Reboot flushes immediately while busy ({cp6})')


SECTIONS = (
    save_roundtrip_tests,
    checkpoint_and_debounce_tests,
    shuffle_restore_tests,
    book_guard_tests,
    missing_and_fallback_tests,
    guard_and_corruption_tests,
    edit_integration_tests,
    motion_defer_tests,
)
