/* Worker primitives: ordered mailbox (m1_job_t), generation-based cancel token (m1_cancel_t / m1_ctok_t),
 * and single-slot task handle (m1_task_t / m1_run_t). Zero-initialised structs in .scratch or calloc are valid.
 *
 * 1. Mailbox (m1_job_t):
 *    Single-producer (UI thread), single-consumer (worker thread) ordered box. The UI thread never changes what the
 *    worker owns: it posts a message (m1_job_post / m1_job_post_arg) and returns. The worker takes messages in FIFO
 *    order (m1_job_first -> apply -> m1_job_done -> free, or m1_job_drain), so a UI reader that walks the box first and
 *    the worker's state second misses nothing, and ends only when the box is empty (m1_job_end). A message starts with
 *    m1_msg_t; the worker frees it after m1_job_done (the box never allocates or frees). Single-producer is required
 *    so a failed pthread_create can roll back head/tail safely. The lock is a short spin lock; callers may take
 *    m1_job_lock to guard small state and walk from head.
 *
 * 2. Cancel token (m1_cancel_t / m1_ctok_t):
 *    A cancel source is a monotonic generation counter. Bumping it (m1_cancel_bump) invalidates every token minted
 *    earlier and never leaves a stale flag for later work. A token may also carry an optional parent scope (e.g. Sign
 *    Out) via m1_ctok_attach so one token works for both per-task and scope-wide cancellation, including as a libcurl
 *    xferinfo callback (m1_ctok_xfer) and cancellable retry waits (m1_ctok_wait_s / m1_ctok_wait_ms).
 *
 * 3. Task handle (m1_task_t / m1_run_t):
 *    One-shot, queued-latest or replaceable background tasks on a slot. Every launch returns a non-zero m1_tid_t
 *    handle (0 = refused or failed). Exclusive tasks (m1_task_start) refuse while any worker is still unwinding;
 *    exclusive-with-pending tasks (m1_task_queue) cancel the running job and hold at most one pending latest run for
 *    the same worker thread to pick up via m1_task_finish_next; replaceable tasks (m1_task_replace) cancel the active
 *    run immediately and spawn a new worker (capped at M1_TASK_MAX_INFLIGHT). m1_task_cancel(t, id) only cancels that
 *    id. m1_task_finish reports whether the run's result was committed (1) or discarded (0).
 */
#pragma once
#include "stock.h"

/* ---- Mailbox ---- */

typedef struct m1_msg {
    struct m1_msg *next;
    int op;
} m1_msg_t;

typedef struct {
    volatile int lock;
    int busy; /* a worker thread runs (or is being made); offset +4 poked by test/pod/sbapi.py */
    m1_msg_t *head, *tail;
} m1_job_t;

static inline void m1_job_lock(m1_job_t *j) {
    while (__sync_lock_test_and_set(&j->lock, 1)) {
    }
}
static inline void m1_job_unlock(m1_job_t *j) { __sync_lock_release(&j->lock); }

static inline int m1_job_busy(const m1_job_t *j) {
    __sync_synchronize();
    return *(const volatile int *)&j->busy;
}

/* UI thread: msg goes to the end of the box; `main(arg)` is started detached when no worker runs.
 * Returns 0 on success, or -1 if pthread_create failed (msg is removed again and remains the caller's;
 * no worker runs then, so the caller may run the message's work itself). */
int m1_job_post_arg(m1_job_t *j, m1_msg_t *msg, void *(*main)(void *), void *arg);

static inline int m1_job_post(m1_job_t *j, m1_msg_t *msg, void *(*main)(void *)) {
    return m1_job_post_arg(j, msg, main, (void *)0);
}

/* Worker: the oldest message, still in the box; NULL when there is none. */
static inline m1_msg_t *m1_job_first(m1_job_t *j) {
    m1_msg_t *m;
    m1_job_lock(j);
    m = j->head;
    m1_job_unlock(j);
    return m;
}

/* Worker: the oldest message is applied: out of the box. It is the worker's to free (or keep). */
static inline void m1_job_done(m1_job_t *j) {
    m1_msg_t *m;
    m1_job_lock(j);
    m = j->head;
    if (m) {
        j->head = m->next;
        if (!j->head) j->tail = (m1_msg_t *)0;
    }
    m1_job_unlock(j);
}

/* Worker: 1 when the box is empty: the worker is marked ended and must return without touching its state again;
 * 0 when a message came meanwhile. */
static inline int m1_job_end(m1_job_t *j) {
    int end;
    m1_job_lock(j);
    end = !j->head;
    if (end) j->busy = 0;
    m1_job_unlock(j);
    return end;
}

/* Worker: drain every pending message in FIFO order. Calls apply(msg, ctx) while msg is still at head,
 * pops it with m1_job_done, then calls release(msg, ctx) (optional, safe to free msg). Returns drained count. */
int m1_job_drain(m1_job_t *j, void (*apply)(m1_msg_t *msg, void *ctx), void (*release)(m1_msg_t *msg, void *ctx),
                 void *ctx);

/* ---- Cancel token ---- */

typedef struct {
    volatile unsigned gen;
} m1_cancel_t;

typedef struct {
    const volatile unsigned *gen;
    unsigned mine;
    const volatile unsigned *parent;
    unsigned pmine;
} m1_ctok_t;

/* Invalidate every token minted from `c` before this call; returns the new generation. */
static inline unsigned m1_cancel_bump(m1_cancel_t *c) { return __sync_add_and_fetch(&c->gen, 1u); }

/* Snapshot `c` into `t` (NULL `c` gives a token that is never cancelled). */
static inline void m1_ctok_init(m1_ctok_t *t, const m1_cancel_t *c) {
    t->gen = t->parent = (const volatile unsigned *)0;
    t->mine = t->pmine = 0;
    if (c) {
        __sync_synchronize();
        t->gen = &c->gen;
        t->mine = c->gen;
    }
}

/* Attach an outer cancel scope (e.g. Sign Out) to `t`. If `t` had no primary source, uses that slot. */
static inline void m1_ctok_attach(m1_ctok_t *t, const m1_cancel_t *scope) {
    if (!scope) return;
    __sync_synchronize();
    if (!t->gen) {
        t->gen = &scope->gen;
        t->mine = scope->gen;
    } else {
        t->parent = &scope->gen;
        t->pmine = scope->gen;
    }
}

/* 1 if either source on `t` was bumped since `t` was minted, 0 otherwise. */
static inline int m1_ctok_cancelled(const m1_ctok_t *t) {
    if (!t || (!t->gen && !t->parent)) return 0;
    __sync_synchronize();
    if (t->gen && *t->gen != t->mine) return 1;
    if (t->parent && *t->parent != t->pmine) return 1;
    return 0;
}

/* libcurl CURLOPT_XFERINFOFUNCTION callback (net_req_t.xfer) whose xdata is a const m1_ctok_t *.
 * Returns 1 to abort when cancelled, 0 to continue. */
int m1_ctok_xfer(void *user, long long dltotal, long long dlnow, long long ultotal, long long ulnow);

/* Sleep up to `secs` seconds in 1 s steps (sleep(1)), stopping early if `t` is cancelled.
 * Returns 1 if the full wait elapsed without cancellation, 0 if cancelled. */
int m1_ctok_wait_s(const m1_ctok_t *t, unsigned secs);

/* Sleep up to `ms` milliseconds in <= 50 ms steps (usleep), stopping early if `t` is cancelled.
 * Returns 1 if the full wait elapsed without cancellation, 0 if cancelled. */
int m1_ctok_wait_ms(const m1_ctok_t *t, unsigned ms);

/* ---- Task handle ---- */

typedef unsigned m1_tid_t;
#define M1_TID_NONE 0u
#define M1_TASK_MAX_INFLIGHT 4u

enum {
    M1_TASK_IDLE = 0,
    M1_TASK_RUNNING = 1,
    M1_TASK_CANCELLING = 2,
    M1_TASK_DONE = 3,
    M1_TASK_FAILED = 4,
    M1_TASK_CANCELLED = 5,
};

enum {
    M1_TASK_EXCLUSIVE = 0, /* refuse while any worker on this slot is still unwinding */
    M1_TASK_REPLACE = 1, /* cancel any active run and start a new one immediately */
};

enum {
    M1_ERR_OK = 0,
    M1_ERR_INVAL = 1, /* NULL required argument, or NULL dropped while a pending run already waits */
    M1_ERR_BUSY = 2, /* exclusive slot busy, or replaceable inflight cap reached */
    M1_ERR_NOMEM = 3, /* pthread_create failed */
};

typedef struct m1_task m1_task_t;
typedef struct m1_run m1_run_t;

struct m1_task {
    volatile int lock;
    m1_cancel_t cancel;
    volatile unsigned gen;
    m1_tid_t id;
    m1_tid_t next_id;
    volatile int state;
    int code;
    volatile unsigned inflight;
    m1_run_t *pending; /* latest queued run waiting for the active worker (m1_task_queue) */
};

/* Per-run header embedded in the caller's job struct. Owned by the worker once launch/queue succeeds,
 * or remains the caller's if launch/queue returns M1_TID_NONE (or when returned via *dropped). */
struct m1_run {
    m1_task_t *task;
    m1_tid_t id;
    m1_ctok_t cancel;
};

static inline void m1_task_lock(m1_task_t *t) {
    while (__sync_lock_test_and_set(&t->lock, 1)) {
    }
}
static inline void m1_task_unlock(m1_task_t *t) { __sync_lock_release(&t->lock); }

static inline unsigned m1_task_gen(const m1_task_t *t) {
    __sync_synchronize();
    return t->gen;
}
static inline unsigned m1_task_bump(m1_task_t *t) { return __sync_add_and_fetch(&t->gen, 1u); }

/* 1 while any worker thread is still alive on `t` (current or superseded unwinding). */
static inline int m1_task_busy(const m1_task_t *t) {
    __sync_synchronize();
    return t->inflight != 0;
}

/* 1 while the current handle on `t` is RUNNING or CANCELLING. */
static inline int m1_task_running(const m1_task_t *t) {
    int s;
    __sync_synchronize();
    s = t->state;
    return s == M1_TASK_RUNNING || s == M1_TASK_CANCELLING;
}

/* UI: launch `fn(run)` detached on slot `t`, optionally linked to an outer cancel `scope`.
 * Returns a non-zero m1_tid_t on success, or M1_TID_NONE on failure (with optional *err set to M1_ERR_*). */
m1_tid_t m1_task_launch(m1_task_t *t, m1_run_t *run, void *(*fn)(void *), unsigned flags, const m1_cancel_t *scope,
                        int *err);

static inline m1_tid_t m1_task_start(m1_task_t *t, m1_run_t *run, void *(*fn)(void *), int *err) {
    return m1_task_launch(t, run, fn, M1_TASK_EXCLUSIVE, (const m1_cancel_t *)0, err);
}

static inline m1_tid_t m1_task_replace(m1_task_t *t, m1_run_t *run, void *(*fn)(void *), int *err) {
    return m1_task_launch(t, run, fn, M1_TASK_REPLACE, (const m1_cancel_t *)0, err);
}

/* UI: exclusive-with-pending launch on slot `t` (at most one worker thread runs at a time).
 * If idle, spawns detached `fn(run)`. If a worker is already running, bumps `t->cancel` and queues `run`
 * as the single latest pending run for that worker to pick up via m1_task_finish_next (all runs queued on
 * the same slot must be handled by `fn`'s loop). If an older pending run was replaced, it is returned via
 * *dropped (caller frees it; passing NULL refuses with M1_ERR_INVAL when a pending run is already waiting).
 * Returns a non-zero m1_tid_t on success, or M1_TID_NONE on failure (with optional *err set to M1_ERR_*). */
m1_tid_t m1_task_queue(m1_task_t *t, m1_run_t *run, void *(*fn)(void *), const m1_cancel_t *scope, m1_run_t **dropped,
                       int *err);

/* UI: cancel handle `id` (or whichever run is active for m1_task_cancel_any).
 * Returns 1 if a RUNNING task was moved to CANCELLING, 0 otherwise (no-op for stale or finished ids). */
int m1_task_cancel(m1_task_t *t, m1_tid_t id);
int m1_task_cancel_any(m1_task_t *t);

/* Worker (caller holds m1_task_lock(run->task)): 1 if `run` is still the live, uncancelled owner of the slot.
 * Use to swap shared result pointers atomically before m1_task_finish_locked. */
static inline int m1_task_active_locked(const m1_run_t *run) {
    return run && run->task && run->task->id == run->id && run->task->state == M1_TASK_RUNNING &&
           !m1_ctok_cancelled(&run->cancel);
}

/* Worker: finish `run` (`code == 0` -> DONE, non-zero -> FAILED; cancelled -> CANCELLED; superseded -> untouched).
 * Returns 1 if the outcome was committed as DONE or FAILED, 0 if cancelled, superseded or already finished. */
int m1_task_finish_locked(m1_run_t *run, int code);
int m1_task_finish(m1_run_t *run, int code);

/* Worker: finish `run` and hand off any pending run queued by m1_task_queue on the same worker thread.
 * If a pending run is waiting, pops and returns it (keeping inflight unchanged and setting *committed = 0).
 * Otherwise finishes `run` like m1_task_finish_locked / m1_task_finish and returns NULL. */
m1_run_t *m1_task_finish_next_locked(m1_run_t *run, int code, int *committed);
m1_run_t *m1_task_finish_next(m1_run_t *run, int code, int *committed);

/* UI: query handle `id` (IDLE if id == 0; CANCELLED if superseded; else slot's M1_TASK_* and optional *code). */
int m1_task_query(m1_task_t *t, m1_tid_t id, int *code);
/* UI: query the slot's current handle, state and optional *id / *code. */
int m1_task_status(m1_task_t *t, m1_tid_t *id, int *code);
/* UI: clear a finished state (DONE / FAILED / CANCELLED) back to IDLE. If id != 0, only when slot holds id.
 * Never affects RUNNING or CANCELLING. Returns 1 if reset. */
int m1_task_reset(m1_task_t *t, m1_tid_t id);
