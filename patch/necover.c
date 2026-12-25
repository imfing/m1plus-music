/* NetEase Cloud Music cover cache (patch/necover.h, docs/modules/netease.md "Covers"): a bounded queue of at most 8 cover URLs and one detached serial worker.
 * A download is a plain HTTPS JPEG fetch (no Cookie, no Referer), appended ?param=250y250 / 500y500, capped at 512 KiB / 2 MiB and written atomically to the card. */
#include "offsets.inc"
#include "stock.h"
#include "common.h"
#include "covercache.h"
#include "fnv.h"
#include "curlopts.h"
#include "net.h"
#include "neparse.h"
#include "necover.h"

#define NE_COV_Q 8
#define NE_COV_BAD 16
#define NE_COV_FAIL_MS 60000u
#define NE_COV_MUTEX(n) (ne_cov_mu[(n)])

static struct {
    unsigned hash;
    unsigned char big;
    unsigned char cached;
    char url[NE_URL_MAX];
} cq[NE_COV_Q] __attribute__((section(".scratch")));
static struct {
    int head, tail, count, running;
    int work, work_cancel;
    unsigned work_hash;
    unsigned char work_cached, work_big;
    struct {
        unsigned hash, until;
        unsigned char big;
        unsigned char cached;
    } bad[NE_COV_BAD];
    int bnext, bcount;
} cs __attribute__((section(".scratch")));
static unsigned ne_cov_mu[8] __attribute__((section(".scratch"), aligned(8)));
static unsigned ne_cov_io_mu[8] __attribute__((section(".scratch"), aligned(8)));

/* Counters of NE_ART_DIR from the last scan; a store rescans only once per boot and after crossing a limit. */
static struct {
    int valid, files;
    unsigned long long bytes;
} ct __attribute__((section(".scratch")));

typedef struct {
    char *p;
    unsigned n, cap;
} cb_t;

static unsigned cov_write(char *data, unsigned size, unsigned nmemb, void *user) {
    cb_t *b = (cb_t *)user;
    unsigned long long total = (unsigned long long)size * nmemb;
    if (!b) return (unsigned)total;
    if (total > b->cap - b->n) return 0;
    if (total) memcpy(b->p + b->n, data, (unsigned)total);
    b->n += (unsigned)total;
    return (unsigned)total;
}

static int cov_html(const char *t) {
    static const char html[] = "text/html";
    if (!t) return 0;
    for (; *t; ++t) {
        unsigned i = 0;
        while (i < 9 && t[i] && (t[i] | 32) == html[i]) ++i;
        if (i == 9) return 1;
    }
    return 0;
}

static int cov_https(const char *u) {
    static const char pre[] = "https://";
    if (!u) return 0;
    for (unsigned i = 0; pre[i]; ++i)
        if ((u[i] | 32) != pre[i]) return 0;
    return 1;
}

static int cov_bad_locked(unsigned hash, int big, int cached, unsigned now) {
    for (int i = 0; i < cs.bcount; ++i)
        if (cs.bad[i].hash == hash && cs.bad[i].cached == (cached ? 1 : 0) &&
            (cached || cs.bad[i].big == (big ? 1 : 0)) && (int)(now - cs.bad[i].until) < 0)
            return 1;
    return 0;
}

static void cov_mark_bad_locked(unsigned hash, int big, int cached, unsigned until) {
    for (int i = 0; i < cs.bcount; ++i)
        if (cs.bad[i].hash == hash && cs.bad[i].cached == (cached ? 1 : 0) &&
            (cached || cs.bad[i].big == (big ? 1 : 0))) {
            cs.bad[i].until = until;
            return;
        }
    int i = cs.bnext;
    cs.bad[i].hash = hash;
    cs.bad[i].big = (unsigned char)(big ? 1 : 0);
    cs.bad[i].cached = (unsigned char)(cached ? 1 : 0);
    cs.bad[i].until = until;
    cs.bnext = (cs.bnext + 1) % NE_COV_BAD;
    if (cs.bcount < NE_COV_BAD) cs.bcount++;
}

static void cov_cancel_cached_locked(unsigned hash) {
    int kept = 0;
    for (int k = 0; k < cs.count; ++k) {
        int idx = (cs.head + k) % NE_COV_Q;
        if (cq[idx].cached && cq[idx].hash == hash) continue;
        int dst = (cs.head + kept) % NE_COV_Q;
        if (dst != idx) cq[dst] = cq[idx];
        kept++;
    }
    cs.tail = (cs.head + kept) % NE_COV_Q;
    cs.count = kept;
}

static void cov_path(unsigned hash, int big, int cached, char *out, unsigned cap) {
    if (cached)
        snprintf(out, cap, NE_CACHE_ART_DIR "/%08x.jpg", hash);
    else
        snprintf(out, cap, NE_ART_DIR "/%08x-%d.jpg", hash, big ? 500 : 250);
}

static char *cov_fetch(const char *url, int big, int cached, unsigned *out_n) {
    char durl[NE_URL_MAX + 32];
    int big500 = big || cached;
    unsigned ul = 0;
    while (url[ul] && ul + 1 < NE_URL_MAX) ul++;
    if (!ul || url[ul] || ul + 20 >= sizeof durl) return (char *)0;
    for (unsigned i = 0; i < ul; ++i) durl[i] = url[i];
    durl[ul] = 0;
    int q = 0;
    for (unsigned i = 0; i < ul; ++i)
        if (durl[i] == '?') q = 1;
    snprintf(durl + ul, sizeof durl - ul, "%sparam=%s", q ? "&" : "?", big500 ? "500y500" : "250y250");
    unsigned cap = big500 ? (2u << 20) : (512u << 10);
    char *buf = calloc(cap, 1);
    if (!buf) return (char *)0;
    cb_t b = {buf, 0, cap};
    char type[64], err[160];
    net_req_t r;
    memset(&r, 0, sizeof r);
    memset(type, 0, sizeof type);
    r.url = durl;
    r.write = cov_write;
    r.wdata = &b;
    r.type = type;
    r.type_size = sizeof type;
    r.err = err;
    r.flags = NET_FAIL | NET_HTTPS | NET_NODOWNGRADE;
    r.redirs = 3;
    r.connect_s = 10;
    r.total_s = 25;
    int rc = net_perform(&r);
    if (rc == 0 && r.http == 200 && b.n > 0 && !cov_html(type)) {
        if (out_n) *out_n = b.n;
        return buf;
    }
    free(buf);
    return (char *)0;
}

static void cover_trim_keep(const char *keep_path);

static int cov_store_io(unsigned hash, int big, int cached, const char *data, unsigned len) {
    char path[96], base[64];
    cov_path(hash, big || cached, cached, path, sizeof path);
    const char *slash = path;
    for (const char *p = path; *p; ++p)
        if (*p == '/') slash = p;
    unsigned dl = (unsigned)(slash - path);
    if (dl >= sizeof base) dl = sizeof base - 1;
    memcpy(base, path, dl);
    base[dl] = 0;
    int ok = m1_card_write(base, path, data, len, (const void *)0, 0) == 0;
    if (ok && !cached) {
        if (!ct.valid)
            cover_trim_keep(path);
        else {
            ct.files++;
            ct.bytes += len;
            if (ct.bytes > NE_ART_MAX || ct.files > 1024) cover_trim_keep(path);
        }
    }
    return ok;
}

static int cov_store(unsigned hash, int big, int cached, const char *data, unsigned len) {
    pthread_mutex_lock(ne_cov_io_mu);
    int ok = cov_store_io(hash, big, cached, data, len);
    pthread_mutex_unlock(ne_cov_io_mu);
    return ok;
}

static void *cov_worker(void *unused) {
    (void)unused;
    for (;;) {
        pthread_mutex_lock(ne_cov_mu);
        if (!cs.count) {
            cs.running = 0;
            cs.work = 0;
            cs.work_cancel = 0;
            pthread_mutex_unlock(ne_cov_mu);
            return (void *)0;
        }
        unsigned hash = cq[cs.head].hash;
        int big = cq[cs.head].big;
        int cached = cq[cs.head].cached;
        char url[NE_URL_MAX];
        memcpy(url, cq[cs.head].url, sizeof url);
        cs.head = (cs.head + 1) % NE_COV_Q;
        cs.count--;
        char target[96];
        cov_path(hash, big, cached, target, sizeof target);
        if (access(target, F_OK) == 0) {
            pthread_mutex_unlock(ne_cov_mu);
            continue;
        }
        cs.work = 1;
        cs.work_hash = hash;
        cs.work_cached = (unsigned char)(cached ? 1 : 0);
        cs.work_big = (unsigned char)(big ? 1 : 0);
        cs.work_cancel = 0;
        pthread_mutex_unlock(ne_cov_mu);
        unsigned n = 0;
        char *buf = cov_fetch(url, big, cached, &n);
        if (cached) {
            pthread_mutex_lock(ne_cov_mu);
            int canceled = cs.work && cs.work_cached && cs.work_hash == hash && cs.work_cancel;
            int ok = 0;
            if (!canceled && buf) {
                pthread_mutex_lock(ne_cov_io_mu);
                ok = cov_store_io(hash, big, cached, buf, n);
                pthread_mutex_unlock(ne_cov_io_mu);
            }
            if (!canceled && !ok) cov_mark_bad_locked(hash, big, cached, (unsigned)time_now_ms() + NE_COV_FAIL_MS);
            cs.work = 0;
            cs.work_hash = 0;
            cs.work_cached = 0;
            cs.work_big = 0;
            cs.work_cancel = 0;
            pthread_mutex_unlock(ne_cov_mu);
        } else {
            int ok = buf ? cov_store(hash, big, cached, buf, n) : 0;
            pthread_mutex_lock(ne_cov_mu);
            if (!ok) cov_mark_bad_locked(hash, big, cached, (unsigned)time_now_ms() + NE_COV_FAIL_MS);
            cs.work = 0;
            cs.work_hash = 0;
            cs.work_cached = 0;
            cs.work_big = 0;
            cs.work_cancel = 0;
            pthread_mutex_unlock(ne_cov_mu);
        }
        if (buf) free(buf);
    }
}

unsigned ne_cover_hash(const char *url) { return m1_fnv(FNV_SEED, url ? url : ""); }

/* Reuse one 500 px cover cache file for the other: no second download and no duplicate request. */
static int cov_reuse(unsigned hash, int big, int cached, const char *src) {
    if (access(src, F_OK) != 0) return 0;
    unsigned n = 0;
    char *data = m1_read_file(src, (2u << 20) + 1, &n);
    if (!data) return 0;
    int ok = 0;
    if (n > 0 && n <= (2u << 20)) ok = cov_store(hash, big, cached, data, n);
    free(data);
    return ok;
}

static int cov_get(const char *url, int big, int cached, char *path, unsigned cap) {
    if (!url || !url[0] || !path || !cap || !m1_card_mounted() || !cov_https(url)) return -1;
    if (cached) big = 1;
    unsigned hash = ne_cover_hash(url);
    char full[96];
    cov_path(hash, big, cached, full, sizeof full);
    if (strlen(full) >= cap) return -1;
    memcpy(path, full, strlen(full) + 1);
    if (!access(path, F_OK)) return 1;
    if (cached || big) {
        char alt[96];
        cov_path(hash, 1, cached ? 0 : 1, alt, sizeof alt);
        if (cov_reuse(hash, big, cached, alt)) return 1;
    }
    unsigned n = 0;
    while (url[n] && n + 1 < NE_URL_MAX) n++;
    if (n + 1 >= NE_URL_MAX) return -1;
    int start = 0, ok = 0;
    pthread_mutex_lock(ne_cov_mu);
    if (cov_bad_locked(hash, big, cached, (unsigned)time_now_ms())) {
        pthread_mutex_unlock(ne_cov_mu);
        return -2;
    }
    for (int i = cs.head, k = 0; k < cs.count; i = (i + 1) % NE_COV_Q, ++k)
        if (cq[i].hash == hash && cq[i].cached == (cached ? 1 : 0) && (cached || cq[i].big == (big ? 1 : 0))) ok = 1;
    if (!ok && cs.work && !cs.work_cancel && cs.work_hash == hash && cs.work_cached == (cached ? 1 : 0) &&
        (cached || cs.work_big == (big ? 1 : 0)))
        ok = 1;
    if (!ok && cs.count < NE_COV_Q) {
        cq[cs.tail].hash = hash;
        cq[cs.tail].big = (unsigned char)(big ? 1 : 0);
        cq[cs.tail].cached = (unsigned char)(cached ? 1 : 0);
        memset(cq[cs.tail].url, 0, NE_URL_MAX);
        memcpy(cq[cs.tail].url, url, n + 1);
        cs.tail = (cs.tail + 1) % NE_COV_Q;
        cs.count++;
        ok = 1;
    }
    if (!ok) {
        pthread_mutex_unlock(ne_cov_mu);
        return -2;
    }
    if (!cs.running) {
        cs.running = 1;
        start = 1;
    }
    pthread_mutex_unlock(ne_cov_mu);
    if (start) {
        net_init();
        unsigned long th = 0;
        if (pthread_create(&th, (const void *)0, cov_worker, (void *)0)) {
            pthread_mutex_lock(ne_cov_mu);
            cs.running = 0;
            pthread_mutex_unlock(ne_cov_mu);
            return -1;
        }
        pthread_detach(th);
    }
    return 0;
}

int ne_cover_get(const char *url, int big, char *path, unsigned cap) { return cov_get(url, big, 0, path, cap); }

int ne_cached_cover_get(const char *url, char *path, unsigned cap) { return cov_get(url, 1, 1, path, cap); }

void ne_cached_cover_remove(const char *url) {
    if (!url || !url[0] || !cov_https(url)) return;
    unsigned hash = ne_cover_hash(url);
    pthread_mutex_lock(ne_cov_mu);
    cov_cancel_cached_locked(hash);
    if (cs.work && cs.work_cached && cs.work_hash == hash) cs.work_cancel = 1;
    pthread_mutex_lock(ne_cov_io_mu);
    if (m1_card_mounted()) {
        char path[96];
        cov_path(hash, 1, 1, path, sizeof path);
        unlink(path);
    }
    pthread_mutex_unlock(ne_cov_io_mu);
    pthread_mutex_unlock(ne_cov_mu);
}

static int cov_hex8(const char *s, unsigned *out) {
    unsigned v = 0;
    for (int i = 0; i < 8; ++i) {
        char c = s[i];
        unsigned d;
        if (c >= '0' && c <= '9')
            d = (unsigned)(c - '0');
        else if (c >= 'a' && c <= 'f')
            d = (unsigned)(c - 'a' + 10);
        else if (c >= 'A' && c <= 'F')
            d = (unsigned)(c - 'A' + 10);
        else
            return 0;
        v = (v << 4) | d;
    }
    *out = v;
    return 1;
}

static int cov_ends(const char *s, const char *suf) {
    unsigned l = 0, k = 0;
    while (s[l]) l++;
    while (suf[k]) k++;
    if (k > l) return 0;
    for (unsigned i = 0; i < k; ++i)
        if (s[l - k + i] != suf[i]) return 0;
    return 1;
}

void ne_cover_cancel_queued(void) {
    pthread_mutex_lock(ne_cov_mu);
    int kept = 0;
    for (int k = 0; k < cs.count; ++k) {
        int idx = (cs.head + k) % NE_COV_Q;
        if (!cq[idx].cached) continue;
        int dst = (cs.head + kept) % NE_COV_Q;
        if (dst != idx) cq[dst] = cq[idx];
        kept++;
    }
    cs.tail = (cs.head + kept) % NE_COV_Q;
    cs.count = kept;
    pthread_mutex_unlock(ne_cov_mu);
}

static int cov_hash_cmp(unsigned a, unsigned b) { return a < b ? -1 : a > b ? 1 : 0; }

static int cov_has_hash(const unsigned *v, int n, unsigned h) {
    int lo = 0, hi = n - 1;
    while (lo <= hi) {
        int mid = lo + (hi - lo) / 2;
        if (v[mid] == h) return 1;
        if (v[mid] < h)
            lo = mid + 1;
        else
            hi = mid - 1;
    }
    return 0;
}

void ne_cached_cover_prune(const char *const *urls, int n) {
    if (!m1_card_mounted()) return;
    unsigned *hashes = (unsigned *)0;
    int nh = 0;
    if (urls && n > 0) {
        hashes = (unsigned *)calloc((unsigned)n, sizeof *hashes);
        if (!hashes) return;
        for (int i = 0; i < n; ++i)
            if (urls[i] && urls[i][0]) hashes[nh++] = ne_cover_hash(urls[i]);
        if (nh > 1) cc_heapsort(hashes, (unsigned)nh, cov_hash_cmp);
    }
    pthread_mutex_lock(ne_cov_io_mu);
    void *d = opendir(NE_CACHE_ART_DIR);
    if (!d) {
        pthread_mutex_unlock(ne_cov_io_mu);
        if (hashes) free(hashes);
        return;
    }
    char *e;
    while ((e = readdir(d)) != (char *)0) {
        const char *nm = e + 11;
        if (cov_ends(nm, ".jpg.tmp")) {
            char p[128];
            snprintf(p, sizeof p, NE_CACHE_ART_DIR "/%s", nm);
            unlink(p);
            continue;
        }
        unsigned h;
        if (!cov_hex8(nm, &h) || !cov_ends(nm, ".jpg")) continue;
        int keep = hashes ? cov_has_hash(hashes, nh, h) : 0;
        if (!keep) {
            char p[128];
            snprintf(p, sizeof p, NE_CACHE_ART_DIR "/%s", nm);
            unlink(p);
        }
    }
    closedir(d);
    pthread_mutex_unlock(ne_cov_io_mu);
    if (hashes) free(hashes);
}

static int cov_ent_before(const char *an, unsigned amt, unsigned ans, const char *bn, unsigned bmt, unsigned bns) {
    if (amt != bmt) return amt < bmt;
    if (ans != bns) return ans < bns;
    for (unsigned i = 0;; ++i) {
        unsigned char a = (unsigned char)an[i], b = (unsigned char)bn[i];
        if (a != b) return a < b;
        if (!a) return 0;
    }
}

static int cov_is_keep(const char *path, const char *keep_path) {
    if (!keep_path) return 0;
    unsigned i = 0;
    while (path[i] && path[i] == keep_path[i]) ++i;
    return path[i] == keep_path[i];
}

typedef struct {
    char name[64];
    unsigned mt, ns, sz;
} cov_ent_t;

static void cov_ent_sift(cov_ent_t *v, int n, int i) {
    for (;;) {
        int c = 2 * i + 1;
        if (c >= n) break;
        if (c + 1 < n && cov_ent_before(v[c].name, v[c].mt, v[c].ns, v[c + 1].name, v[c + 1].mt, v[c + 1].ns)) ++c;
        if (!cov_ent_before(v[i].name, v[i].mt, v[i].ns, v[c].name, v[c].mt, v[c].ns)) break;
        cov_ent_t t = v[i];
        v[i] = v[c];
        v[c] = t;
        i = c;
    }
}

static void cov_ent_sort(cov_ent_t *v, int n) {
    for (int i = n / 2 - 1; i >= 0; --i) cov_ent_sift(v, n, i);
    for (int end = n - 1; end > 0; --end) {
        cov_ent_t t = v[0];
        v[0] = v[end];
        v[end] = t;
        cov_ent_sift(v, end, 0);
    }
}

static void cover_trim_keep(const char *keep_path) {
    ct.valid = 0;
    if (!m1_card_mounted()) return;
    cov_ent_t *v = calloc(1024, sizeof *v);
    if (!v) return;
    for (int pass = 0; pass < 32; ++pass) {
        void *d = opendir(NE_ART_DIR);
        if (!d) break;
        int n = 0, more = 0;
        unsigned long long total = 0;
        char *e;
        while ((e = readdir(d)) != (char *)0) {
            const char *nm = e + 11;
            unsigned l = 0;
            while (nm[l] && l < sizeof v[n].name - 1) ++l;
            if (l < 5 || nm[l - 4] != '.' || nm[l - 3] != 'j' || nm[l - 2] != 'p' || nm[l - 1] != 'g') continue;
            if (n >= 1024) {
                more = 1;
                continue;
            }
            for (unsigned k = 0; k <= l; ++k) v[n].name[k] = k < l ? nm[k] : 0;
            char p[128];
            snprintf(p, sizeof p, NE_ART_DIR "/%s", v[n].name);
            unsigned st[40];
            memset(st, 0, sizeof st);
            if (__xstat(3, p, st)) continue;
            v[n].sz = st[0x30 / 4], v[n].mt = st[0x40 / 4], v[n].ns = st[0x44 / 4];
            total += v[n].sz;
            ++n;
        }
        closedir(d);
        if (!more && total <= NE_ART_MAX) {
            ct.valid = 1;
            ct.files = n;
            ct.bytes = (unsigned)total;
            break;
        }
        cov_ent_sort(v, n);
        int left = n, removed = 0;
        if (more) {
            int kill = n / 2;
            if (kill < 1) kill = 1;
            for (int i = 0; i < n && removed < kill; ++i) {
                char p[128];
                snprintf(p, sizeof p, NE_ART_DIR "/%s", v[i].name);
                if (cov_is_keep(p, keep_path)) continue;
                if (unlink(p) == 0) {
                    total = total > v[i].sz ? total - v[i].sz : 0;
                    --left;
                    ++removed;
                }
            }
        } else {
            for (int i = 0; i < n && (left > 1024 || total > NE_ART_MAX); ++i) {
                char p[128];
                snprintf(p, sizeof p, NE_ART_DIR "/%s", v[i].name);
                if (cov_is_keep(p, keep_path)) continue;
                if (unlink(p) == 0) {
                    total = total > v[i].sz ? total - v[i].sz : 0;
                    --left;
                    ++removed;
                }
            }
        }
        if (!more && left <= 1024 && total <= NE_ART_MAX) {
            ct.valid = 1;
            ct.files = left;
            ct.bytes = (unsigned)total;
            break;
        }
        if (!removed) break;
    }
    free(v);
}

void ne_cover_trim(void) {
    pthread_mutex_lock(ne_cov_io_mu);
    cover_trim_keep((const char *)0);
    pthread_mutex_unlock(ne_cov_io_mu);
}
