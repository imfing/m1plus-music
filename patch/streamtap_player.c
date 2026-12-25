/* M1+ Music stream cache tap: hciplayer's read-only wrapper around stock stream_read_internal (0x4a6014)
 * (docs/modules/streamtap.md).
 *
 * Copyright (c) 2026 Xin. MIT licence (see LICENSE).
 *
 * Six stock stream_read_internal call sites (tools/mod_player.py STREAM_READ_CALLS) become streamtap_read, which
 * calls stock first and always returns stock's value and buffer unchanged. While demo's control file is valid and
 * not killed, reads of an http(s) URL whose host is the control host or its subdomain are also copied to
 * STREAMTAP_DIR/<url-hash>-<gen>.part; a successful EOF writes the matching .done record for demo to adopt.
 * State lives in .data (no .bss); a static mutex serialises the tap.
 */
#include "streamtap.h"
#include "peq.h"

#define STREAM_READ 0x4a6014u
#define STREAMTAP_SLOTS 4
#define STREAMTAP_RECHECK_MS 1000

static unsigned long long tap_mutex[8] __attribute__((section(".data")));

static struct {
    int loaded, valid;
    unsigned gen, max_file, max_total, used_total;
    long long last_check_ms;
    char host[STREAMTAP_HOST_MAX];
} ctl __attribute__((section(".data")));

static unsigned seq __attribute__((section(".data")));

typedef struct {
    void *stream;
    void *file;
    unsigned active, hash, gen, expected, last_used;
    char url[STREAMTAP_URL_MAX];
} tap_slot;

static tap_slot slots[STREAMTAP_SLOTS] __attribute__((section(".data")));

static long long now_ms(void) {
    struct {
        int sec, nsec;
    } ts;
    return clock_gettime(1, &ts) ? -1 : (long long)ts.sec * 1000 + ts.nsec / 1000000;
}

static void tap_lock(void) { pthread_mutex_lock((void *)tap_mutex); }
static void tap_unlock(void) { pthread_mutex_unlock((void *)tap_mutex); }

/* stream_t fields (tools/mod_player.py pins the stock reads/writes). */
static int stream_type(void *s) { return *(volatile int *)((char *)s + 0x18); }
static int stream_type_ok(void *s) {
    int t = stream_type(s);
    return t == 2 || t == 8; /* native HTTP streaming and lavf/FFmpeg HTTPS */
}
static unsigned long long stream_pos(void *s) {
    unsigned lo = *(volatile unsigned *)((char *)s + 0x30);
    unsigned hi = *(volatile unsigned *)((char *)s + 0x34);
    return (unsigned long long)lo | ((unsigned long long)hi << 32);
}
static int stream_eof(void *s) { return *(volatile int *)((char *)s + 0x48); }
static const char *stream_url(void *s) { return *(const char *volatile *)((char *)s + 0x5c); }

static int url_bounded_len(const char *url, unsigned *out) {
    unsigned n = 0;
    if (!url) return 0;
    while (n < STREAMTAP_URL_MAX) {
        if (!url[n]) {
            *out = n;
            return 1;
        }
        ++n;
    }
    return 0;
}

static int ci_eq(const char *a, const char *b, unsigned n) {
    unsigned i;
    for (i = 0; i < n; ++i) {
        unsigned char x = (unsigned char)a[i], y = (unsigned char)b[i];
        if (x >= 'A' && x <= 'Z') x = (unsigned char)(x - 'A' + 'a');
        if (y >= 'A' && y <= 'Z') y = (unsigned char)(y - 'A' + 'a');
        if (x != y) return 0;
    }
    return 1;
}

static int ci_prefix(const char *s, const char *p) {
    while (*p) {
        unsigned char x = (unsigned char)*s++;
        if (x >= 'A' && x <= 'Z') x = (unsigned char)(x - 'A' + 'a');
        if (x != (unsigned char)*p++) return 0;
    }
    return 1;
}

/* http(s) URL whose authority host is host or a subdomain of it (case-insensitive, host boundary). */
static int url_host_ok(const char *url, const char *host) {
    const char *p, *auth_end, *host_start, *host_end, *q, *at;
    unsigned hlen, clen;
    if (!url || !host || !host[0]) return 0;
    if (ci_prefix(url, "http://"))
        p = url + 7;
    else if (ci_prefix(url, "https://"))
        p = url + 8;
    else
        return 0;
    auth_end = p;
    while (*auth_end && *auth_end != '/' && *auth_end != '?' && *auth_end != '#') ++auth_end;
    host_start = p;
    at = 0;
    for (q = p; q < auth_end; ++q)
        if (*q == '@') at = q;
    if (at) host_start = at + 1;
    host_end = host_start;
    while (host_end < auth_end && *host_end != ':') ++host_end;
    hlen = (unsigned)(host_end - host_start);
    clen = 0;
    while (host[clen]) ++clen;
    if (!clen || !hlen) return 0;
    if (hlen == clen) return ci_eq(host_start, host, clen);
    if (hlen > clen + 1 && host_start[hlen - clen - 1] == '.' && ci_eq(host_start + hlen - clen, host, clen)) return 1;
    return 0;
}

static void slot_drop_locked(tap_slot *slot, int unlink_part, int free_bytes) {
    char path[128];
    void *f = slot->file;
    slot->file = 0;
    if (f) fclose(f);
    if (unlink_part && slot->active && st_stream_path(path, sizeof path, slot->hash, slot->gen, 0)) unlink(path);
    if (free_bytes && slot->active) {
        if (ctl.used_total >= slot->expected)
            ctl.used_total -= slot->expected;
        else
            ctl.used_total = 0;
    }
    memset(slot, 0, sizeof *slot);
}

static void slot_abort_locked(tap_slot *slot) { slot_drop_locked(slot, 1, 1); }

static void ctl_invalid_locked(void) {
    int i;
    for (i = 0; i < STREAMTAP_SLOTS; ++i)
        if (slots[i].active) slot_abort_locked(&slots[i]);
    ctl.used_total = 0;
    ctl.valid = 0;
    ctl.gen = 0;
    ctl.max_file = 0;
    ctl.max_total = 0;
    ctl.host[0] = 0;
}

/* Re-read the control file at most every 1000 ms unless forced. A missing/invalid/killed control or a generation
 * change aborts every active slot and resets used_total; the same generation only updates max_file/max_total/host. */
static void ctl_load_locked(int force) {
    long long now = now_ms();
    streamtap_ctl_t c;
    void *f, *kf;
    int i, good = 0, host_len = 0;
    unsigned cap;
    if (!force && ctl.loaded && now >= 0 && ctl.last_check_ms >= 0 && now >= ctl.last_check_ms &&
        now - ctl.last_check_ms < STREAMTAP_RECHECK_MS)
        return;
    ctl.loaded = 1;
    ctl.last_check_ms = now;
    kf = fopen(STREAMTAP_KILL, "rb");
    if (kf) {
        fclose(kf);
        ctl_invalid_locked();
        return;
    }
    f = fopen(STREAMTAP_CTL, "rb");
    if (!f) {
        ctl_invalid_locked();
        return;
    }
    memset(&c, 0, sizeof c);
    if (fread(&c, 1, sizeof c, f) != sizeof c) {
        fclose(f);
        ctl_invalid_locked();
        return;
    }
    fclose(f);
    if (!memcmp(c.magic, STREAMTAP_MAGIC, 8) && c.gen && c.max_file && c.max_total) {
        for (host_len = 0; host_len < STREAMTAP_HOST_MAX; ++host_len) {
            unsigned char ch = (unsigned char)c.host[host_len];
            if (!ch) break;
            if (ch < 0x20 || ch > 0x7e) {
                host_len = -1;
                break;
            }
        }
        if (host_len > 0 && host_len < STREAMTAP_HOST_MAX) good = 1;
    }
    if (!good) {
        ctl_invalid_locked();
        return;
    }
    cap = c.max_total < STREAMTAP_FILE_MAX ? c.max_total : STREAMTAP_FILE_MAX;
    if (c.max_file > cap) c.max_file = cap;
    if (ctl.valid && ctl.gen == c.gen) {
        ctl.max_file = c.max_file;
        ctl.max_total = c.max_total;
        memcpy(ctl.host, c.host, STREAMTAP_HOST_MAX);
        return;
    }
    for (i = 0; i < STREAMTAP_SLOTS; ++i)
        if (slots[i].active) slot_abort_locked(&slots[i]);
    ctl.used_total = 0;
    ctl.valid = 1;
    ctl.gen = c.gen;
    ctl.max_file = c.max_file;
    ctl.max_total = c.max_total;
    memcpy(ctl.host, c.host, STREAMTAP_HOST_MAX);
}

static tap_slot *find_slot_locked(void *s) {
    int i;
    for (i = 0; i < STREAMTAP_SLOTS; ++i)
        if (slots[i].active && slots[i].stream == s) return &slots[i];
    return 0;
}

static tap_slot *pick_slot_locked(int *evict) {
    int i;
    tap_slot *oldest = 0;
    for (i = 0; i < STREAMTAP_SLOTS; ++i)
        if (!slots[i].active) {
            *evict = 0;
            return &slots[i];
        }
    for (i = 0; i < STREAMTAP_SLOTS; ++i)
        if (!oldest || slots[i].last_used < oldest->last_used) oldest = &slots[i];
    *evict = oldest != 0;
    return oldest;
}

static void slot_finish_locked(tap_slot *slot, void *s) {
    char part[128], done[128];
    streamtap_done_t d;
    void *f, *df;
    unsigned written;
    int fail = 0;
    (void)s;
    if (!slot || !slot->active) return;
    if (!st_stream_path(part, sizeof part, slot->hash, slot->gen, 0) ||
        !st_stream_path(done, sizeof done, slot->hash, slot->gen, 1)) {
        slot_abort_locked(slot);
        return;
    }
    f = slot->file;
    slot->file = 0;
    if (f && fclose(f)) fail = 1;
    if (!fail) {
        memset(&d, 0, sizeof d);
        memcpy(d.magic, STREAMTAP_DONE_MAGIC, 8);
        d.url_hash = slot->hash;
        d.gen = slot->gen;
        d.size = slot->expected;
        memcpy(d.url, slot->url, sizeof d.url);
        df = fopen(done, "wb");
        if (!df)
            fail = 1;
        else {
            written = fwrite(&d, 1, sizeof d, df);
            if (written != (unsigned)sizeof d) fail = 1;
            if (fclose(df)) fail = 1;
        }
    }
    if (fail) {
        unlink(done);
        slot_drop_locked(slot, 1, 1);
    } else {
        slot_drop_locked(slot, 0, 0);
    }
}

static void tee(void *s, const char *buf, int ret, unsigned long long pos0) {
    tap_slot *slot, *candidate;
    const char *url;
    char path[128], done_path[128];
    unsigned hash, ulen, written;
    unsigned long long effective;
    void *f;
    int i, evict;
    if (!s || !buf || ret <= 0) return;
    if (!stream_type_ok(s)) return;
    tap_lock();
    slot = find_slot_locked(s);
    ctl_load_locked(slot ? 0 : (pos0 == 0));
    slot = find_slot_locked(s);
    if (slot) {
        if (pos0 == 0) {
            url = stream_url(s);
            if (!url || !url_bounded_len(url, &ulen) || !ulen || !url_host_ok(url, ctl.host) ||
                memcmp(url, slot->url, ulen + 1) != 0) {
                /* The stream pointer now carries a different URL (or a disallowed one): drop the old slot and
                 * handle this read as a new stream start, never writing new content into the old path. */
                slot_abort_locked(slot);
                slot = 0;
                ctl_load_locked(1);
            } else {
                void *oldf = slot->file;
                slot->file = 0;
                if (oldf) fclose(oldf);
                if (ctl.used_total >= slot->expected)
                    ctl.used_total -= slot->expected;
                else
                    ctl.used_total = 0;
                slot->expected = 0;
                if (!st_stream_path(path, sizeof path, slot->hash, slot->gen, 0)) {
                    slot_abort_locked(slot);
                    tap_unlock();
                    return;
                }
                mkdir(STREAMTAP_DIR, 0755);
                oldf = fopen(path, "wb");
                if (!oldf) {
                    slot_abort_locked(slot);
                    tap_unlock();
                    return;
                }
                slot->file = oldf;
            }
        } else if (pos0 != (unsigned long long)slot->expected) {
            slot_abort_locked(slot);
            tap_unlock();
            return;
        }
        if (slot) {
            if ((unsigned long long)slot->expected + (unsigned long long)ret > ctl.max_file ||
                (unsigned long long)ctl.used_total + (unsigned long long)ret > ctl.max_total) {
                slot_abort_locked(slot);
                tap_unlock();
                return;
            }
            written = fwrite(buf, 1, (unsigned)ret, slot->file);
            if (written != (unsigned)ret) {
                slot_abort_locked(slot);
                tap_unlock();
                return;
            }
            slot->expected += (unsigned)ret;
            ctl.used_total += (unsigned)ret;
            slot->last_used = ++seq;
            tap_unlock();
            return;
        }
    }
    if (pos0 != 0 || !ctl.valid || !ctl.gen) {
        tap_unlock();
        return;
    }
    url = stream_url(s);
    if (!url || !url_bounded_len(url, &ulen) || !ulen || !url_host_ok(url, ctl.host)) {
        tap_unlock();
        return;
    }
    hash = st_url_hash(url);
    for (i = 0; i < STREAMTAP_SLOTS; ++i)
        if (slots[i].active && slots[i].hash == hash && slots[i].gen == ctl.gen) {
            tap_unlock();
            return;
        }
    if (st_stream_path(done_path, sizeof done_path, hash, ctl.gen, 1)) {
        void *df = fopen(done_path, "rb");
        if (df) {
            fclose(df);
            tap_unlock();
            return;
        }
    }
    candidate = pick_slot_locked(&evict);
    if (!candidate) {
        tap_unlock();
        return;
    }
    effective = ctl.used_total;
    if (evict) {
        if (effective >= candidate->expected)
            effective -= candidate->expected;
        else
            effective = 0;
    }
    if ((unsigned long long)ret > ctl.max_file || effective + (unsigned long long)ret > ctl.max_total) {
        tap_unlock();
        return;
    }
    if (!st_stream_path(path, sizeof path, hash, ctl.gen, 0)) {
        tap_unlock();
        return;
    }
    mkdir(STREAMTAP_DIR, 0755);
    f = fopen(path, "wb");
    if (!f) {
        tap_unlock();
        return;
    }
    written = fwrite(buf, 1, (unsigned)ret, f);
    if (written != (unsigned)ret) {
        fclose(f);
        unlink(path);
        tap_unlock();
        return;
    }
    if (evict) slot_abort_locked(candidate);
    slot = candidate;
    slot->stream = s;
    slot->file = f;
    slot->active = 1;
    slot->hash = hash;
    slot->gen = ctl.gen;
    slot->expected = (unsigned)ret;
    slot->last_used = ++seq;
    memcpy(slot->url, url, ulen + 1);
    ctl.used_total += (unsigned)ret;
    tap_unlock();
}

static void tap_eof(void *s, int ret) {
    tap_slot *slot;
    if (!s) return;
    tap_lock();
    slot = find_slot_locked(s);
    if (!slot) {
        tap_unlock();
        return;
    }
    ctl_load_locked(1);
    slot = find_slot_locked(s);
    if (!slot) {
        tap_unlock();
        return;
    }
    if (ret == 0 && stream_eof(s) && slot->expected > 0)
        slot_finish_locked(slot, s);
    else if (ret < 0 || (ret == 0 && stream_eof(s)))
        slot_abort_locked(slot);
    tap_unlock();
}

int streamtap_read(void *s, char *buf, int len) {
    unsigned long long pos0 = 0;
    int ret;
    if (s) pos0 = stream_pos(s);
    ret = ((int (*)(void *, char *, int))STREAM_READ)(s, buf, len);
    if (s) {
        if (ret > 0 && buf && ret <= len)
            tee(s, buf, ret, pos0);
        else if (ret <= 0)
            tap_eof(s, ret);
    }
    return ret;
}
