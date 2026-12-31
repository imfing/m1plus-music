/* Shared worker primitives: mailbox, cancel token helpers and task handle (patch/m1job.h).
 * Only demo's own libc imports are used (pthread_create, pthread_detach, sleep, usleep). */
#include "offsets.inc"
#include "m1job.h"

/* ---- Mailbox ---- */

int m1_job_post_arg(m1_job_t *j, m1_msg_t *msg, void *(*main)(void *), void *arg) {
    unsigned long th = 0;
    int start;
    if (!j || !msg || !main) return -1;
    msg->next = (m1_msg_t *)0;
    m1_job_lock(j);
    if (j->tail)
        j->tail->next = msg;
    else
        j->head = msg;
    j->tail = msg;
    start = !j->busy;
    if (start) j->busy = 1;
    m1_job_unlock(j);
    if (!start) return 0;
    if (pthread_create(&th, (const void *)0, main, arg)) {
        m1_job_lock(j);
        j->head = j->tail = (m1_msg_t *)0; /* (no worker ran, so the box held this message only) */
        j->busy = 0;
        m1_job_unlock(j);
        return -1;
    }
    pthread_detach(th);
    return 0;
}

int m1_job_drain(m1_job_t *j, void (*apply)(m1_msg_t *msg, void *ctx), void (*release)(m1_msg_t *msg, void *ctx),
                 void *ctx) {
    m1_msg_t *m;
    int n = 0;
    if (!j) return 0;
    while ((m = m1_job_first(j))) {
        if (apply) apply(m, ctx);
        m1_job_done(j);
        if (release) release(m, ctx);
        ++n;
    }
    return n;
}

/* ---- Cancel token ---- */

int m1_ctok_xfer(void *user, long long dltotal, long long dlnow, long long ultotal, long long ulnow) {
    const m1_ctok_t *t = (const m1_ctok_t *)user;
    (void)dltotal;
    (void)dlnow;
    (void)ultotal;
    (void)ulnow;
    return m1_ctok_cancelled(t) ? 1 : 0;
}

int m1_ctok_wait_s(const m1_ctok_t *t, unsigned secs) {
    unsigned i;
    for (i = 0; i < secs; ++i) {
        if (m1_ctok_cancelled(t)) return 0;
        sleep(1);
    }
    return !m1_ctok_cancelled(t);
}

int m1_ctok_wait_ms(const m1_ctok_t *t, unsigned ms) {
    while (ms > 0) {
        unsigned step = ms > 50u ? 50u : ms;
        if (m1_ctok_cancelled(t)) return 0;
        usleep(step * 1000u);
        ms -= step;
    }
    return !m1_ctok_cancelled(t);
}

/* ---- Task handle ---- */

static void m1_run_bind(m1_run_t *run, m1_task_t *t, m1_tid_t id, unsigned cgen, const m1_cancel_t *scope) {
    run->task = t;
    run->id = id;
    run->cancel.gen = &t->cancel.gen;
    run->cancel.mine = cgen;
    run->cancel.parent = (const volatile unsigned *)0;
    run->cancel.pmine = 0;
    if (scope) {
        __sync_synchronize();
        run->cancel.parent = &scope->gen;
        run->cancel.pmine = scope->gen;
    }
}

static m1_tid_t m1_task_next_id_locked(m1_task_t *t) {
    m1_tid_t id = ++t->next_id;
    if (!id) id = ++t->next_id;
    return id;
}

static m1_tid_t m1_task_fail(int *err, int code) {
    if (err) *err = code;
    return M1_TID_NONE;
}

m1_tid_t m1_task_launch(m1_task_t *t, m1_run_t *run, void *(*fn)(void *), unsigned flags, const m1_cancel_t *scope,
                        int *err) {
    unsigned long th = 0;
    m1_tid_t id, prev_id;
    int prev_state, prev_code, was_active = 0;
    unsigned cgen;
    if (err) *err = M1_ERR_OK;
    if (!t || !run || !fn) return m1_task_fail(err, M1_ERR_INVAL);
    m1_task_lock(t);
    if (flags & M1_TASK_REPLACE) {
        if (t->inflight >= M1_TASK_MAX_INFLIGHT) {
            m1_task_unlock(t);
            return m1_task_fail(err, M1_ERR_BUSY);
        }
        was_active = t->state == M1_TASK_RUNNING || t->state == M1_TASK_CANCELLING;
        cgen = was_active ? m1_cancel_bump(&t->cancel) : t->cancel.gen;
    } else {
        if (t->inflight > 0) {
            m1_task_unlock(t);
            return m1_task_fail(err, M1_ERR_BUSY);
        }
        cgen = t->cancel.gen;
    }
    prev_id = t->id;
    prev_state = t->state;
    prev_code = t->code;
    id = m1_task_next_id_locked(t);
    t->id = id;
    t->state = M1_TASK_RUNNING;
    t->code = 0;
    ++t->inflight;
    m1_task_bump(t);
    m1_run_bind(run, t, id, cgen, scope);
    m1_task_unlock(t);
    if (pthread_create(&th, (const void *)0, fn, (void *)run)) {
        m1_task_lock(t);
        if (t->inflight > 0) --t->inflight;
        if (t->id == id) {
            if (was_active) {
                /* Previous run's cancel token was already bumped; keep `id` so it cannot overwrite the slot. */
                t->state = M1_TASK_IDLE;
                t->code = 0;
            } else {
                t->id = prev_id;
                t->state = prev_state;
                t->code = prev_code;
            }
            m1_task_bump(t);
        }
        m1_task_unlock(t);
        run->task = (m1_task_t *)0;
        run->id = M1_TID_NONE;
        return m1_task_fail(err, M1_ERR_NOMEM);
    }
    pthread_detach(th);
    return id;
}

m1_tid_t m1_task_queue(m1_task_t *t, m1_run_t *run, void *(*fn)(void *), const m1_cancel_t *scope, m1_run_t **dropped,
                       int *err) {
    unsigned long th = 0;
    m1_tid_t id, prev_id;
    int prev_state, prev_code;
    unsigned cgen;
    if (err) *err = M1_ERR_OK;
    if (dropped) *dropped = (m1_run_t *)0;
    if (!t || !run || !fn) return m1_task_fail(err, M1_ERR_INVAL);
    m1_task_lock(t);
    if (t->inflight > 0) {
        m1_run_t *old = t->pending;
        if (old && !dropped) {
            m1_task_unlock(t);
            return m1_task_fail(err, M1_ERR_INVAL);
        }
        cgen = m1_cancel_bump(&t->cancel);
        id = m1_task_next_id_locked(t);
        t->id = id;
        t->state = M1_TASK_RUNNING;
        t->code = 0;
        t->pending = run;
        m1_task_bump(t);
        m1_run_bind(run, t, id, cgen, scope);
        if (old) {
            old->task = (m1_task_t *)0;
            old->id = M1_TID_NONE;
            *dropped = old;
        }
        m1_task_unlock(t);
        return id;
    }
    prev_id = t->id;
    prev_state = t->state;
    prev_code = t->code;
    cgen = t->cancel.gen;
    id = m1_task_next_id_locked(t);
    t->id = id;
    t->state = M1_TASK_RUNNING;
    t->code = 0;
    t->inflight = 1;
    m1_task_bump(t);
    m1_run_bind(run, t, id, cgen, scope);
    m1_task_unlock(t);
    if (pthread_create(&th, (const void *)0, fn, (void *)run)) {
        m1_task_lock(t);
        if (t->inflight > 0) --t->inflight;
        if (t->id == id) {
            t->id = prev_id;
            t->state = prev_state;
            t->code = prev_code;
            m1_task_bump(t);
        }
        m1_task_unlock(t);
        run->task = (m1_task_t *)0;
        run->id = M1_TID_NONE;
        return m1_task_fail(err, M1_ERR_NOMEM);
    }
    pthread_detach(th);
    return id;
}

int m1_task_cancel(m1_task_t *t, m1_tid_t id) {
    int hit = 0;
    if (!t || id == M1_TID_NONE) return 0;
    m1_task_lock(t);
    if (t->id == id && t->state == M1_TASK_RUNNING) {
        m1_cancel_bump(&t->cancel);
        t->state = M1_TASK_CANCELLING;
        m1_task_bump(t);
        hit = 1;
    }
    m1_task_unlock(t);
    return hit;
}

int m1_task_cancel_any(m1_task_t *t) {
    int hit = 0;
    if (!t) return 0;
    m1_task_lock(t);
    if (t->state == M1_TASK_RUNNING) {
        m1_cancel_bump(&t->cancel);
        t->state = M1_TASK_CANCELLING;
        m1_task_bump(t);
        hit = 1;
    }
    m1_task_unlock(t);
    return hit;
}

int m1_task_finish_locked(m1_run_t *run, int code) {
    m1_task_t *t;
    int committed = 0;
    if (!run || !run->task) return 0;
    t = run->task;
    run->task = (m1_task_t *)0;
    if (t->inflight > 0) --t->inflight;
    if (t->id == run->id && (t->state == M1_TASK_RUNNING || t->state == M1_TASK_CANCELLING)) {
        if (m1_ctok_cancelled(&run->cancel)) {
            t->state = M1_TASK_CANCELLED;
            t->code = code;
        } else if (code == 0) {
            t->state = M1_TASK_DONE;
            t->code = 0;
            committed = 1;
        } else {
            t->state = M1_TASK_FAILED;
            t->code = code;
            committed = 1;
        }
        m1_task_bump(t);
    }
    return committed;
}

int m1_task_finish(m1_run_t *run, int code) {
    m1_task_t *t;
    int committed;
    if (!run || !run->task) return 0;
    t = run->task;
    m1_task_lock(t);
    committed = m1_task_finish_locked(run, code);
    m1_task_unlock(t);
    return committed;
}

m1_run_t *m1_task_finish_next_locked(m1_run_t *run, int code, int *committed) {
    m1_task_t *t;
    int c;
    if (committed) *committed = 0;
    if (!run || !run->task) return (m1_run_t *)0;
    t = run->task;
    if (t->pending) {
        m1_run_t *next = t->pending;
        t->pending = (m1_run_t *)0;
        run->task = (m1_task_t *)0;
        return next;
    }
    c = m1_task_finish_locked(run, code);
    if (committed) *committed = c;
    return (m1_run_t *)0;
}

m1_run_t *m1_task_finish_next(m1_run_t *run, int code, int *committed) {
    m1_task_t *t;
    m1_run_t *next;
    if (committed) *committed = 0;
    if (!run || !run->task) return (m1_run_t *)0;
    t = run->task;
    m1_task_lock(t);
    next = m1_task_finish_next_locked(run, code, committed);
    m1_task_unlock(t);
    return next;
}

int m1_task_query(m1_task_t *t, m1_tid_t id, int *code) {
    int st;
    if (code) *code = 0;
    if (!t || id == M1_TID_NONE) return M1_TASK_IDLE;
    m1_task_lock(t);
    if (t->id == id) {
        st = t->state;
        if (code) *code = t->code;
    } else {
        st = M1_TASK_CANCELLED;
    }
    m1_task_unlock(t);
    return st;
}

int m1_task_status(m1_task_t *t, m1_tid_t *id, int *code) {
    int st;
    if (id) *id = M1_TID_NONE;
    if (code) *code = 0;
    if (!t) return M1_TASK_IDLE;
    m1_task_lock(t);
    st = t->state;
    if (id) *id = t->id;
    if (code) *code = t->code;
    m1_task_unlock(t);
    return st;
}

int m1_task_reset(m1_task_t *t, m1_tid_t id) {
    int done = 0;
    if (!t) return 0;
    m1_task_lock(t);
    if ((id == M1_TID_NONE || t->id == id) && t->state != M1_TASK_RUNNING && t->state != M1_TASK_CANCELLING &&
        t->state != M1_TASK_IDLE) {
        t->state = M1_TASK_IDLE;
        t->code = 0;
        m1_task_bump(t);
        done = 1;
    }
    m1_task_unlock(t);
    return done;
}
