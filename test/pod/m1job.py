"""Shared worker primitives (patch/m1job.h, patch/m1job.c): ordered mailbox (m1_job_t),
generation-based cancel token (m1_cancel_t / m1_ctok_t) with xferinfo and cancellable waits,
and single-slot task handle (m1_task_t / m1_run_t) for exclusive and replaceable runs.
Executes the compiled MIPS payload under Unicorn."""
import struct
from harness import *   # noqa: F401,F403

# Struct layouts (MIPS o32, 4-byte aligned; verified against patch/m1job.h):
#   m1_msg_t:    next(+0), op(+4) -> 8 bytes
#   m1_job_t:    lock(+0), busy(+4), head(+8), tail(+12) -> 16 bytes
#   m1_cancel_t: gen(+0) -> 4 bytes
#   m1_ctok_t:   gen(+0), mine(+4), parent(+8), pmine(+12) -> 16 bytes
#   m1_task_t:   lock(+0), cancel.gen(+4), gen(+8), id(+12), next_id(+16), state(+20), code(+24), inflight(+28), pending(+32) -> 36 bytes
#   m1_run_t:    task(+0), id(+4), cancel(+8..+23) -> 24 bytes
JOB_SIZE, MSG_SIZE, CTOK_SIZE, TASK_SIZE, RUN_SIZE = 16, 8, 16, 36, 24
ST_IDLE, ST_RUNNING, ST_CANCELLING, ST_DONE, ST_FAILED, ST_CANCELLED = 0, 1, 2, 3, 4, 5
FL_EXCLUSIVE, FL_REPLACE = 0, 1
ERR_OK, ERR_INVAL, ERR_BUSY, ERR_NOMEM = 0, 1, 2, 3
MAX_INFLIGHT = 4


class JM(Machine):
    """Machine with programmable callback stubs for m1_job_drain."""
    cb_events = None
    job_addr = 0

    def add_cb(self, name):
        addr = self.alloc(8)
        self.u.mem_write(addr, struct.pack('<II', 0x03e00008, 0))   # jr $ra; nop
        self.handlers[addr] = name
        return addr

    def _hook(self, u, address, size, _):
        name = self.handlers.get(address, '')
        if name in ('apply', 'release'):
            msg = u.reg_read(UC_MIPS_REG_A0)
            ctx = u.reg_read(UC_MIPS_REG_A1)
            op = self.word(msg + 4)
            head = self.word(self.job_addr + 8) if self.job_addr else 0
            self.cb_events.append((name, msg, op, ctx, head))
            u.reg_write(UC_MIPS_REG_PC, u.reg_read(UC_MIPS_REG_RA))
            return
        return super()._hook(u, address, size, _)


def mk_machine():
    m = JM()
    m.cb_events = []
    return m


def task_fields(m, t):
    return struct.unpack('<9I', bytes(m.u.mem_read(t, TASK_SIZE)))


def run_fields(m, r):
    return struct.unpack('<6I', bytes(m.u.mem_read(r, RUN_SIZE)))


def launch(m, t, r, fn_addr, flags=FL_EXCLUSIVE, scope=0, err_out=False):
    m.thread = None
    ep = m.alloc(4)
    m.setword(ep, 99)
    m.setword(STACK + 16, scope)   # 5th argument on MIPS o32 stack (m.call resets SP to STACK)
    m.setword(STACK + 20, ep)      # 6th argument (`err`)
    tid = m.call(PSYMS['m1_task_launch'], a0=t, a1=r, a2=fn_addr, a3=flags, count=200000)
    return (tid, m.thread, m.word(ep)) if err_out else (tid, m.thread)


def queue_task(m, t, r, fn_addr, scope=0, drop_ptr=None, err_out=False):
    m.thread = None
    dp = m.alloc(4) if drop_ptr is None else drop_ptr
    ep = m.alloc(4)
    if dp: m.setword(dp, 0xdeadbeef)
    m.setword(ep, 99)
    m.setword(STACK + 16, dp)   # 5th argument (`dropped`) on MIPS o32 stack
    m.setword(STACK + 20, ep)   # 6th argument (`err`)
    tid = m.call(PSYMS['m1_task_queue'], a0=t, a1=r, a2=fn_addr, a3=scope, count=200000)
    return (tid, m.thread, (m.word(dp) if dp else 0), m.word(ep)) if err_out else (tid, m.thread, (m.word(dp) if dp else 0))


def finish_next(m, r, code=0):
    comm = m.alloc(4)
    m.setword(comm, 0xbad)
    nxt = m.call(PSYMS['m1_task_finish_next'], a0=r, a1=code, a2=comm, count=200000)
    return nxt, m.word(comm)


def query(m, t, tid):
    code = m.alloc(4)
    st = m.call(PSYMS['m1_task_query'], a0=t, a1=tid, a2=code, count=200000)
    return st, m.word(code)


def status(m, t):
    tid, code = m.alloc(4), m.alloc(4)
    st = m.call(PSYMS['m1_task_status'], a0=t, a1=tid, a2=code, count=200000)
    return st, m.word(tid), m.word(code)


def xfer(m, tok):
    return m.call(PSYMS['m1_ctok_xfer'], a0=tok, count=200000)


def mailbox_tests(ctx):
    """m1_job_post_arg and m1_job_drain: FIFO order, single worker start, visibility invariant and rollback."""
    expect = ctx.expect
    m = mk_machine()
    j = m.alloc(JOB_SIZE)
    m.job_addr = j
    worker = 0x00b01234
    arg = 0xdeadbeef

    # Null arguments safely rejected
    expect(m.call(PSYMS['m1_job_post_arg'], a0=0, a1=0, a2=0, a3=0) == 0xffffffff, 'null args return -1')

    # Failed pthread_create rolls back box and busy flag
    m1 = m.alloc(MSG_SIZE); m.setword(m1 + 4, 11)
    m.thread_ok = False
    r = m.call(PSYMS['m1_job_post_arg'], a0=j, a1=m1, a2=worker, a3=arg)
    expect(r == 0xffffffff and m.word(j + 4) == 0 and m.word(j + 8) == 0 and m.word(j + 12) == 0,
           'pthread_create failure rolls back head, tail and busy')

    # First post spawns detached worker with (fn, arg); subsequent posts only append
    m.thread_ok = True
    m.calls = []
    r1 = m.call(PSYMS['m1_job_post_arg'], a0=j, a1=m1, a2=worker, a3=arg)
    expect(r1 == 0 and m.thread == (worker, arg) and m.word(j + 4) == 1 and m.word(j + 8) == m1 and m.word(j + 12) == m1,
           'first post starts worker with arg and sets busy at +4')
    expect(('pthread_detach', 0x1234) in m.calls, 'worker thread is detached')

    m2 = m.alloc(MSG_SIZE); m.setword(m2 + 4, 22)
    m3 = m.alloc(MSG_SIZE); m.setword(m3 + 4, 33)
    m.thread = None
    r2 = m.call(PSYMS['m1_job_post_arg'], a0=j, a1=m2, a2=worker, a3=arg)
    r3 = m.call(PSYMS['m1_job_post_arg'], a0=j, a1=m3, a2=worker, a3=arg)
    expect(r2 == 0 and r3 == 0 and m.thread is None and m.word(j + 8) == m1 and m.word(j + 12) == m3,
           'posts while busy append in FIFO order without spawning a second thread')

    # m1_job_drain: apply sees msg still at head; release runs only after m1_job_done popped it
    cb_apply = m.add_cb('apply')
    cb_release = m.add_cb('release')
    n = m.call(PSYMS['m1_job_drain'], a0=j, a1=cb_apply, a2=cb_release, a3=0x55aa)
    expect(n == 3 and m.word(j + 8) == 0 and m.word(j + 12) == 0, 'drain processes all 3 messages and empties box')
    expect(m.cb_events == [
        ('apply', m1, 11, 0x55aa, m1), ('release', m1, 11, 0x55aa, m2),
        ('apply', m2, 22, 0x55aa, m2), ('release', m2, 22, 0x55aa, m3),
        ('apply', m3, 33, 0x55aa, m3), ('release', m3, 33, 0x55aa, 0),
    ], f'apply runs while msg is still head; release runs after pop ({m.cb_events})')

    # Drain with NULL release still pops everything cleanly
    m.cb_events = []
    m.setword(j + 4, 1)
    m.call(PSYMS['m1_job_post_arg'], a0=j, a1=m1, a2=worker, a3=0)
    n2 = m.call(PSYMS['m1_job_drain'], a0=j, a1=cb_apply, a2=0, a3=7)
    expect(n2 == 1 and m.word(j + 8) == 0 and m.cb_events == [('apply', m1, 11, 7, m1)], 'drain with NULL release')


def cancel_tests(ctx):
    """m1_ctok_xfer, m1_ctok_wait_s and m1_ctok_wait_ms: primary, parent scope and mid-wait cancellation."""
    expect = ctx.expect
    m = mk_machine()
    src = m.alloc(4)
    scope = m.alloc(4)
    tok = m.alloc(CTOK_SIZE)

    # NULL and empty token are never cancelled
    expect(xfer(m, 0) == 0 and xfer(m, tok) == 0, 'NULL and empty token do not abort xfer')

    # Primary source + parent scope
    m.setword(src, 5); m.setword(scope, 9)
    m.u.mem_write(tok, struct.pack('<4I', src, 5, scope, 9))
    expect(xfer(m, tok) == 0, 'matching primary and parent generations: live')
    m.setword(src, 6)
    expect(xfer(m, tok) == 1, 'bumped primary source aborts xfer')
    m.u.mem_write(tok, struct.pack('<4I', src, 6, scope, 9))
    expect(xfer(m, tok) == 0, 'fresh snapshot after bump is live again (no stale flag)')
    m.setword(scope, 10)
    expect(xfer(m, tok) == 1, 'bumped parent scope aborts xfer even when primary matches')

    # m1_ctok_wait_s: full wait, zero wait, already cancelled, mid-wait cancel, last-second cancel
    m.u.mem_write(tok, struct.pack('<4I', src, 6, scope, 10))
    m.calls = []
    expect(m.call(PSYMS['m1_ctok_wait_s'], a0=tok, a1=3) == 1 and [c for c in m.calls if c[0] == 'sleep'] == [('sleep', 1)] * 3,
           'wait_s sleeps 3x1s and returns 1 when uncancelled')
    m.calls = []
    expect(m.call(PSYMS['m1_ctok_wait_s'], a0=tok, a1=0) == 1 and not m.calls, 'wait_s(0) returns 1 when live')

    m.setword(src, 7); m.calls = []
    expect(m.call(PSYMS['m1_ctok_wait_s'], a0=tok, a1=5) == 0 and not m.calls, 'already-cancelled wait_s sleeps 0 times')

    m.setword(src, 6); m.calls = []
    m.on_sleep = lambda n: m.setword(src, 7) if n == 2 else None
    expect(m.call(PSYMS['m1_ctok_wait_s'], a0=tok, a1=5) == 0 and [c for c in m.calls if c[0] == 'sleep'] == [('sleep', 1)] * 2,
           'cancel during sleep 2 cuts 5s wait short and returns 0')

    m.setword(src, 6); m.calls = []
    m.on_sleep = lambda n: m.setword(src, 7) if n == 2 else None
    expect(m.call(PSYMS['m1_ctok_wait_s'], a0=tok, a1=2) == 0, 'cancel during the final second still returns 0')
    m.on_sleep = None

    # m1_ctok_wait_ms: 50ms slices and early stop
    m.setword(src, 6); m.calls = []
    expect(m.call(PSYMS['m1_ctok_wait_ms'], a0=tok, a1=120) == 1 and
           [c[1] for c in m.calls if c[0] == 'usleep'] == [50000, 50000, 20000],
           'wait_ms(120) slices into 50, 50, 20 ms and returns 1')

    m.calls = []
    m.on_usleep = lambda n: m.setword(scope, 11) if n == 1 else None
    expect(m.call(PSYMS['m1_ctok_wait_ms'], a0=tok, a1=200) == 0 and
           [c[1] for c in m.calls if c[0] == 'usleep'] == [50000],
           'parent scope bump during slice 1 cuts wait_ms short')
    m.on_usleep = None


def task_exclusive_tests(ctx):
    """Exclusive m1_task_t: launch, busy guard, finish (done/failed/idempotent), cancel, scope, reset, spawn rollback."""
    expect = ctx.expect
    m = mk_machine()
    t = m.alloc(TASK_SIZE)
    r1, r2 = m.alloc(RUN_SIZE), m.alloc(RUN_SIZE)
    scope = m.alloc(4); m.setword(scope, 3)
    fn = 0x00b05678

    expect(status(m, t) == (ST_IDLE, 0, 0) and query(m, t, 0) == (ST_IDLE, 0), 'zeroed task is IDLE')

    # Null arguments report M1_ERR_INVAL
    id_inv, _, err_inv = launch(m, 0, r1, fn, FL_EXCLUSIVE, 0, err_out=True)
    expect(id_inv == 0 and err_inv == ERR_INVAL, 'NULL slot returns M1_ERR_INVAL')

    # Launch exclusive task with scope
    id1, th, err1 = launch(m, t, r1, fn, FL_EXCLUSIVE, scope, err_out=True)
    expect(id1 == 1 and th == (fn, r1) and err1 == ERR_OK, 'exclusive launch returns id=1, ERR_OK and spawns fn(run)')
    expect(status(m, t) == (ST_RUNNING, 1, 0) and query(m, t, 1) == (ST_RUNNING, 0), 'slot is RUNNING for id=1')
    _, _, gen1, _, _, _, _, infl, _ = task_fields(m, t)
    expect(gen1 == 1 and infl == 1, 'gen bumped and inflight == 1')
    expect(xfer(m, r1 + 8) == 0, 'run cancel token starts live')

    # Second exclusive launch while running is refused with M1_ERR_BUSY
    id_busy, th2, err_busy = launch(m, t, r2, fn, FL_EXCLUSIVE, 0, err_out=True)
    expect(id_busy == 0 and th2 is None and err_busy == ERR_BUSY and task_fields(m, t)[7] == 1,
           'second exclusive launch refused with M1_ERR_BUSY while running')

    # Finish with success commits DONE and is idempotent on double-finish
    expect(m.call(PSYMS['m1_task_finish'], a0=r1, a1=0) == 1, 'finish(0) returns 1 (committed)')
    expect(status(m, t) == (ST_DONE, 1, 0) and task_fields(m, t)[7] == 0, 'slot is DONE and inflight == 0')
    expect(m.call(PSYMS['m1_task_finish'], a0=r1, a1=0) == 0 and task_fields(m, t)[7] == 0,
           'double finish is a safe no-op')

    # Reset works for matching id and 0, ignores wrong id
    expect(m.call(PSYMS['m1_task_reset'], a0=t, a1=99) == 0 and status(m, t)[0] == ST_DONE, 'reset ignores wrong id')
    expect(m.call(PSYMS['m1_task_reset'], a0=t, a1=1) == 1 and status(m, t)[0] == ST_IDLE, 'reset clears DONE to IDLE')

    # Launch -> FAILED with caller error code
    id2, _ = launch(m, t, r1, fn, FL_EXCLUSIVE, 0)
    expect(id2 == 2 and m.call(PSYMS['m1_task_finish'], a0=r1, a1=17) == 1, 'finish(17) commits failure')
    expect(query(m, t, id2) == (ST_FAILED, 17), 'query returns FAILED with error code 17')

    # pthread_create failure on exclusive launch reports M1_ERR_NOMEM and restores prior FAILED(id2, 17)
    m.thread_ok = False
    id_fail, th_fail, err_fail = launch(m, t, r2, fn, FL_EXCLUSIVE, 0, err_out=True)
    expect(id_fail == 0 and th_fail is None and err_fail == ERR_NOMEM and status(m, t) == (ST_FAILED, id2, 17) and
           task_fields(m, t)[7] == 0, 'pthread_create failure reports M1_ERR_NOMEM and rolls back exclusive slot')
    expect(run_fields(m, r2)[0] == 0 and run_fields(m, r2)[1] == 0, 'failed launch clears run.task and run.id')
    m.thread_ok = True

    # Cancel by handle: wrong id ignored, right id moves RUNNING -> CANCELLING, double cancel no-op
    id3, _ = launch(m, t, r1, fn, FL_EXCLUSIVE, 0)
    expect(m.call(PSYMS['m1_task_cancel'], a0=t, a1=id2) == 0 and xfer(m, r1 + 8) == 0,
           'cancelling stale id2 does not affect active id3')
    expect(m.call(PSYMS['m1_task_cancel'], a0=t, a1=id3) == 1 and query(m, t, id3)[0] == ST_CANCELLING and xfer(m, r1 + 8) == 1,
           'cancelling id3 sets CANCELLING and invalidates its token')
    expect(m.call(PSYMS['m1_task_cancel'], a0=t, a1=id3) == 0, 'double cancel is idempotent')
    expect(m.call(PSYMS['m1_task_reset'], a0=t, a1=0) == 0, 'reset refuses while CANCELLING')
    expect(launch(m, t, r2, fn, FL_EXCLUSIVE, 0)[0] == 0, 'exclusive launch still refused while unwinding')
    expect(m.call(PSYMS['m1_task_finish'], a0=r1, a1=0) == 0 and query(m, t, id3) == (ST_CANCELLED, 0) and task_fields(m, t)[7] == 0,
           'worker finishing with code=0 after cancel is NOT committed and lands in CANCELLED')

    # Scoped cancel (outer scope bumped without calling m1_task_cancel)
    id4, _ = launch(m, t, r1, fn, FL_EXCLUSIVE, scope)
    expect(xfer(m, r1 + 8) == 0, 'scoped task live before scope bump')
    m.setword(scope, 4)
    expect(xfer(m, r1 + 8) == 1, 'scope bump cancels task token immediately')
    expect(m.call(PSYMS['m1_task_finish'], a0=r1, a1=0) == 0 and query(m, t, id4)[0] == ST_CANCELLED,
           'scoped cancel stops worker from committing DONE')


def task_replace_tests(ctx):
    """Replaceable m1_task_t: superseding, out-of-order finish, inflight cap, cancel_any, id wrap-around."""
    expect = ctx.expect
    m = mk_machine()
    t = m.alloc(TASK_SIZE)
    runs = [m.alloc(RUN_SIZE) for _ in range(5)]
    fn = 0x00b09abc

    # Task 1 replaced by Task 2 while still running
    id1, _ = launch(m, t, runs[0], fn, FL_REPLACE, 0)
    id2, _ = launch(m, t, runs[1], fn, FL_REPLACE, 0)
    expect(id1 == 1 and id2 == 2 and task_fields(m, t)[7] == 2, 'replace runs id2 alongside unwinding id1 (inflight=2)')
    expect(xfer(m, runs[0] + 8) == 1 and xfer(m, runs[1] + 8) == 0, 'id1 token cancelled; id2 token stays live')
    expect(query(m, t, id1)[0] == ST_CANCELLED and query(m, t, id2)[0] == ST_RUNNING,
           'query(id1) is CANCELLED while query(id2) is RUNNING')

    # Cancelling superseded id1 must NOT touch id2
    expect(m.call(PSYMS['m1_task_cancel'], a0=t, a1=id1) == 0 and xfer(m, runs[1] + 8) == 0,
           'cancel(id1) is a no-op after id2 took over')

    # Out-of-order finish: id2 commits DONE first, then superseded id1 finishes with error 99
    expect(m.call(PSYMS['m1_task_finish'], a0=runs[1], a1=0) == 1 and status(m, t) == (ST_DONE, id2, 0),
           'id2 commits DONE while id1 still unwinds')
    gen_after_id2 = task_fields(m, t)[2]
    expect(m.call(PSYMS['m1_task_finish'], a0=runs[0], a1=99) == 0 and status(m, t) == (ST_DONE, id2, 0) and
           task_fields(m, t)[2] == gen_after_id2 and task_fields(m, t)[7] == 0,
           'late superseded id1 neither overwrites id2 DONE nor bumps gen, and drops inflight to 0')

    # Inflight cap (M1_TASK_MAX_INFLIGHT == 4) reports M1_ERR_BUSY
    ids = [launch(m, t, runs[i], fn, FL_REPLACE, 0)[0] for i in range(MAX_INFLIGHT)]
    expect(all(ids) and task_fields(m, t)[7] == MAX_INFLIGHT, '4 overlapping replaceable launches succeed')
    id_cap, _, err_cap = launch(m, t, runs[4], fn, FL_REPLACE, 0, err_out=True)
    expect(id_cap == 0 and err_cap == ERR_BUSY and status(m, t) == (ST_RUNNING, ids[3], 0),
           '5th launch refused with M1_ERR_BUSY at MAX_INFLIGHT without disturbing active 4th run')
    expect(m.call(PSYMS['m1_task_finish'], a0=runs[0], a1=0) == 0 and task_fields(m, t)[7] == MAX_INFLIGHT - 1,
           'old run exits and frees an inflight slot')
    id5, _ = launch(m, t, runs[4], fn, FL_REPLACE, 0)
    expect(id5 > ids[3] and xfer(m, runs[3] + 8) == 1 and xfer(m, runs[4] + 8) == 0, '5th launch now succeeds')

    # cancel_any cancels current active run regardless of id
    expect(m.call(PSYMS['m1_task_cancel_any'], a0=t) == 1 and status(m, t)[0] == ST_CANCELLING and xfer(m, runs[4] + 8) == 1,
           'cancel_any cancels current run')
    for r in runs[1:]:
        m.call(PSYMS['m1_task_finish'], a0=r, a1=0)
    expect(task_fields(m, t)[7] == 0 and status(m, t)[0] == ST_CANCELLED, 'all workers drained cleanly')

    # Replace pthread_create failure when a task was active: cancels old run, leaves slot IDLE (not stuck)
    id6, _ = launch(m, t, runs[0], fn, FL_REPLACE, 0)
    m.thread_ok = False
    id_bad, _ = launch(m, t, runs[1], fn, FL_REPLACE, 0)
    expect(id_bad == 0 and xfer(m, runs[0] + 8) == 1 and status(m, t)[0] == ST_IDLE and task_fields(m, t)[7] == 1,
           'failed replace cancels active run and leaves slot IDLE (not stuck RUNNING)')
    expect(m.call(PSYMS['m1_task_finish'], a0=runs[0], a1=0) == 0 and status(m, t)[0] == ST_IDLE and task_fields(m, t)[7] == 0,
           'cancelled run unwinding after failed replace does not resurrect old state')

    # Replace pthread_create failure when slot was DONE preserves DONE
    m.thread_ok = True
    id7, _ = launch(m, t, runs[0], fn, FL_REPLACE, 0)
    m.call(PSYMS['m1_task_finish'], a0=runs[0], a1=0)
    m.thread_ok = False
    expect(launch(m, t, runs[1], fn, FL_REPLACE, 0)[0] == 0 and status(m, t) == (ST_DONE, id7, 0),
           'failed replace over idle/DONE slot preserves prior DONE result')
    m.thread_ok = True

    # next_id wrap-around skips 0 (M1_TID_NONE)
    m.setword(t + 16, 0xffffffff)
    id_wrap, _ = launch(m, t, runs[0], fn, FL_EXCLUSIVE, 0)
    expect(id_wrap == 1, 'next_id wraps from 0xffffffff straight to 1, skipping M1_TID_NONE')
    m.call(PSYMS['m1_task_finish'], a0=runs[0], a1=0)


def task_pending_tests(ctx):
    """Exclusive + pending (m1_task_queue / m1_task_finish_next): single-worker handoff, coalescing and cancel races."""
    expect = ctx.expect
    m = mk_machine()
    t = m.alloc(TASK_SIZE)
    r1, r2, r3 = m.alloc(RUN_SIZE), m.alloc(RUN_SIZE), m.alloc(RUN_SIZE)
    scope = m.alloc(4); m.setword(scope, 1)
    fn = 0x00b0cdef

    # 1. Idle queue spawns one worker; finish_next with no pending commits DONE
    id1, th1, drop1 = queue_task(m, t, r1, fn)
    expect(id1 == 1 and th1 == (fn, r1) and drop1 == 0 and task_fields(m, t)[7] == 1 and task_fields(m, t)[8] == 0,
           'idle m1_task_queue spawns worker with inflight=1 and pending=0')
    nxt, comm = finish_next(m, r1, 0)
    expect(nxt == 0 and comm == 1 and status(m, t) == (ST_DONE, id1, 0) and task_fields(m, t)[7] == 0,
           'finish_next with no pending commits DONE and drops inflight to 0')

    # 2. Failed pthread_create on idle queue reports M1_ERR_NOMEM and rolls back to prior DONE state
    m.thread_ok = False
    id_bad, th_bad, drop_bad, err_bad = queue_task(m, t, r2, fn, err_out=True)
    expect(id_bad == 0 and th_bad is None and drop_bad == 0 and err_bad == ERR_NOMEM and status(m, t) == (ST_DONE, id1, 0) and
           task_fields(m, t)[7] == 0 and run_fields(m, r2)[0] == 0,
           'pthread_create failure reports M1_ERR_NOMEM and rolls back idle queue to prior DONE state')
    m.thread_ok = True

    # 3. Queue while running: cancels r1, stores r2 as pending, spawns no second thread, hands off on finish_next
    id2, th2, _ = queue_task(m, t, r1, fn)
    id3, th3, drop3 = queue_task(m, t, r2, fn)
    expect(id2 == 3 and th2 == (fn, r1) and id3 == 4 and th3 is None and drop3 == 0,
           'queue while busy returns new id without spawning a second thread')
    expect(task_fields(m, t)[7] == 1 and task_fields(m, t)[8] == r2, 'inflight stays 1 and r2 sits in pending')
    expect(xfer(m, r1 + 8) == 1 and xfer(m, r2 + 8) == 0, 'r1 cancelled; r2 stays live')
    expect(query(m, t, id2)[0] == ST_CANCELLED and query(m, t, id3)[0] == ST_RUNNING,
           'query(r1) is CANCELLED while query(r2) is RUNNING')
    nxt, comm = finish_next(m, r1, 0)
    expect(nxt == r2 and comm == 0 and task_fields(m, t)[7] == 1 and task_fields(m, t)[8] == 0 and
           status(m, t) == (ST_RUNNING, id3, 0),
           'finish_next(r1) hands off r2 on same worker (committed=0, inflight=1)')
    nxt2, comm2 = finish_next(m, r2, 0)
    expect(nxt2 == 0 and comm2 == 1 and status(m, t) == (ST_DONE, id3, 0) and task_fields(m, t)[7] == 0,
           'r2 finishes and commits DONE')

    # 4. Coalescing: r3 replaces pending r2; NULL dropped refused; non-NULL returns r2 for caller to free
    id4, _, _ = queue_task(m, t, r1, fn)
    id5, _, drop5 = queue_task(m, t, r2, fn)
    expect(drop5 == 0 and task_fields(m, t)[8] == r2, 'r2 pending behind r1')
    id_refused, _, _, err_refused = queue_task(m, t, r3, fn, drop_ptr=0, err_out=True)
    expect(id_refused == 0 and err_refused == ERR_INVAL and task_fields(m, t)[8] == r2 and
           status(m, t) == (ST_RUNNING, id5, 0),
           'NULL dropped safely refuses replacing an existing pending run with M1_ERR_INVAL')
    id6, th6, drop6 = queue_task(m, t, r3, fn)
    expect(id6 == 7 and th6 is None and drop6 == r2 and run_fields(m, r2)[0] == 0 and run_fields(m, r2)[1] == 0,
           'r3 replaces r2 in pending and returns detached r2 via *dropped')
    expect(query(m, t, id4)[0] == ST_CANCELLED and query(m, t, id5)[0] == ST_CANCELLED and
           query(m, t, id6)[0] == ST_RUNNING and xfer(m, r3 + 8) == 0,
           'r1 and r2 both superseded; only r3 is live')
    nxt, comm = finish_next(m, r1, 0)
    expect(nxt == r3 and comm == 0, 'r1 skips dropped r2 and hands straight off to r3')
    nxt, comm = finish_next(m, r3, 23)
    expect(nxt == 0 and comm == 1 and query(m, t, id6) == (ST_FAILED, 23) and task_fields(m, t)[7] == 0,
           'r3 commits FAILED(23)')

    # 5. Cancel while r2 is still pending: r2 still handed off to worker so it can be freed, then lands in CANCELLED
    id7, _, _ = queue_task(m, t, r1, fn)
    id8, _, _ = queue_task(m, t, r2, fn)
    expect(m.call(PSYMS['m1_task_cancel'], a0=t, a1=id8) == 1 and status(m, t) == (ST_CANCELLING, id8, 0) and
           xfer(m, r2 + 8) == 1, 'cancelling pending id8 marks CANCELLING and cancels r2 token')
    nxt, comm = finish_next(m, r1, 0)
    expect(nxt == r2 and comm == 0 and status(m, t)[0] == ST_CANCELLING and task_fields(m, t)[7] == 1,
           'r1 still hands r2 to worker loop for cleanup')
    nxt2, comm2 = finish_next(m, r2, 0)
    expect(nxt2 == 0 and comm2 == 0 and status(m, t) == (ST_CANCELLED, id8, 0) and task_fields(m, t)[7] == 0,
           'cancelled pending r2 does not commit and ends in CANCELLED')

    # 6. Re-queue while previous task is CANCELLING: succeeds immediately without PN_BUSY
    id9, _, _ = queue_task(m, t, r1, fn)
    expect(m.call(PSYMS['m1_task_cancel'], a0=t, a1=id9) == 1 and status(m, t)[0] == ST_CANCELLING, 'id9 cancelling')
    id10, th10, drop10 = queue_task(m, t, r2, fn, scope=scope)
    expect(id10 == 11 and th10 is None and drop10 == 0 and status(m, t) == (ST_RUNNING, id10, 0) and
           xfer(m, r2 + 8) == 0, 'queue during CANCELLING accepts id10 with live token')
    # Scope bump cancels pending r2 before handoff
    m.setword(scope, 2)
    expect(xfer(m, r2 + 8) == 1, 'scope bump invalidates pending r2')
    nxt, _ = finish_next(m, r1, 0)
    expect(nxt == r2, 'r1 hands off to scope-cancelled r2')
    # Test m1_task_finish_next_locked directly
    comm_p = m.alloc(4)
    nxt2 = m.call(PSYMS['m1_task_finish_next_locked'], a0=r2, a1=0, a2=comm_p)
    expect(nxt2 == 0 and m.word(comm_p) == 0 and status(m, t) == (ST_CANCELLED, id10, 0) and task_fields(m, t)[7] == 0,
           'finish_next_locked detects scope cancellation and finishes cleanly')


SECTIONS = [mailbox_tests, cancel_tests, task_exclusive_tests, task_replace_tests, task_pending_tests]
