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
    char url[NE_URL_MAX];
} cq[NE_COV_Q] __attribute__((section(".scratch")));
static struct {
    int head, tail, count, running;
    struct {
        unsigned hash, until;
        unsigned char big;
    } bad[NE_COV_BAD];
    int bnext, bcount;
} cs __attribute__((section(".scratch")));
static unsigned ne_cov_mu[8] __attribute__((section(".scratch"), aligned(8)));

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

static int cov_bad_locked(unsigned hash, int big, unsigned now) {
    for (int i = 0; i < cs.bcount; ++i)
        if (cs.bad[i].hash == hash && cs.bad[i].big == (big ? 1 : 0) && (int)(now - cs.bad[i].until) < 0) return 1;
    return 0;
}

static void cov_mark_bad_locked(unsigned hash, int big, unsigned until) {
    for (int i = 0; i < cs.bcount; ++i)
        if (cs.bad[i].hash == hash && cs.bad[i].big == (big ? 1 : 0)) {
            cs.bad[i].until = until;
            return;
        }
    int i = cs.bnext;
    cs.bad[i].hash = hash;
    cs.bad[i].big = (unsigned char)(big ? 1 : 0);
    cs.bad[i].until = until;
    cs.bnext = (cs.bnext + 1) % NE_COV_BAD;
    if (cs.bcount < NE_COV_BAD) cs.bcount++;
}

static void cov_path(unsigned hash, int big, char *out, unsigned cap) {
    snprintf(out, cap, NE_ART_DIR "/%08x-%d.jpg", hash, big ? 500 : 250);
}

static int cov_do(unsigned hash, int big, const char *url) {
    char durl[NE_URL_MAX + 32], path[96], base[64];
    unsigned ul = 0;
    while (url[ul] && ul + 1 < NE_URL_MAX) ul++;
    if (!ul || url[ul] || ul + 20 >= sizeof durl) return 0;
    for (unsigned i = 0; i < ul; ++i) durl[i] = url[i];
    durl[ul] = 0;
    int q = 0;
    for (unsigned i = 0; i < ul; ++i)
        if (durl[i] == '?') q = 1;
    snprintf(durl + ul, sizeof durl - ul, "%sparam=%s", q ? "&" : "?", big ? "500y500" : "250y250");
    unsigned cap = big ? (2u << 20) : (512u << 10);
    char *buf = calloc(cap, 1);
    if (!buf) return 0;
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
    int ok = 0;
    if (rc == 0 && r.http == 200 && b.n > 0 && !cov_html(type)) {
        cov_path(hash, big, path, sizeof path);
        const char *slash = path;
        for (const char *p = path; *p; ++p)
            if (*p == '/') slash = p;
        unsigned dl = (unsigned)(slash - path);
        if (dl >= sizeof base) dl = sizeof base - 1;
        memcpy(base, path, dl);
        base[dl] = 0;
        if (m1_card_write(base, path, buf, b.n, (const void *)0, 0) == 0) {
            ne_cover_trim();
            ok = 1;
        }
    }
    free(buf);
    return ok;
}

static void *cov_worker(void *unused) {
    (void)unused;
    for (;;) {
        pthread_mutex_lock(ne_cov_mu);
        if (!cs.count) {
            cs.running = 0;
            pthread_mutex_unlock(ne_cov_mu);
            return (void *)0;
        }
        unsigned hash = cq[cs.head].hash;
        int big = cq[cs.head].big;
        char url[NE_URL_MAX];
        memcpy(url, cq[cs.head].url, sizeof url);
        cs.head = (cs.head + 1) % NE_COV_Q;
        cs.count--;
        pthread_mutex_unlock(ne_cov_mu);
        if (!cov_do(hash, big, url)) {
            pthread_mutex_lock(ne_cov_mu);
            cov_mark_bad_locked(hash, big, (unsigned)time_now_ms() + NE_COV_FAIL_MS);
            pthread_mutex_unlock(ne_cov_mu);
        }
    }
}

unsigned ne_cover_hash(const char *url) { return m1_fnv(FNV_SEED, url ? url : ""); }

int ne_cover_get(const char *url, int big, char *path, unsigned cap) {
    if (!url || !url[0] || !path || !cap || !m1_card_mounted() || !cov_https(url)) return -1;
    unsigned hash = ne_cover_hash(url);
    char full[96];
    cov_path(hash, big, full, sizeof full);
    if (strlen(full) >= cap) return -1;
    memcpy(path, full, strlen(full) + 1);
    if (!access(path, F_OK)) return 1;
    unsigned n = 0;
    while (url[n] && n + 1 < NE_URL_MAX) n++;
    if (n + 1 >= NE_URL_MAX) return -1;
    int start = 0, ok = 0;
    pthread_mutex_lock(ne_cov_mu);
    if (cov_bad_locked(hash, big, (unsigned)time_now_ms())) {
        pthread_mutex_unlock(ne_cov_mu);
        return -1;
    }
    for (int i = cs.head, k = 0; k < cs.count; i = (i + 1) % NE_COV_Q, ++k)
        if (cq[i].hash == hash && cq[i].big == (big ? 1 : 0)) ok = 1;
    if (!ok && cs.count < NE_COV_Q) {
        cq[cs.tail].hash = hash;
        cq[cs.tail].big = (unsigned char)(big ? 1 : 0);
        memset(cq[cs.tail].url, 0, NE_URL_MAX);
        memcpy(cq[cs.tail].url, url, n + 1);
        cs.tail = (cs.tail + 1) % NE_COV_Q;
        cs.count++;
        ok = 1;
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

void ne_cover_trim(void) {
    if (!m1_card_mounted()) return;
    void *d = opendir(NE_ART_DIR);
    if (!d) return;
    struct ent {
        char name[64];
        unsigned mt, sz;
    };
    struct ent *v = calloc(1024, sizeof *v);
    int n = 0;
    unsigned total = 0;
    char *e;
    if (v) {
        while (n < 1024 && (e = readdir(d)) != (char *)0) {
            const char *nm = e + 11;
            unsigned l = 0;
            while (nm[l] && l < sizeof v[n].name - 1) v[n].name[l] = nm[l], ++l;
            v[n].name[l] = 0;
            if (l < 5 || v[n].name[l - 4] != '.' || v[n].name[l - 3] != 'j' || v[n].name[l - 2] != 'p' ||
                v[n].name[l - 1] != 'g')
                continue;
            char p[128];
            snprintf(p, sizeof p, NE_ART_DIR "/%s", v[n].name);
            unsigned st[40];
            memset(st, 0, sizeof st);
            if (__xstat(3, p, st)) continue;
            v[n].sz = st[0x30 / 4], v[n].mt = st[0x40 / 4];
            total += v[n].sz;
            ++n;
        }
    }
    closedir(d);
    if (v && total > NE_ART_MAX && n > 0) {
        for (int i = 0; i < n; ++i)
            for (int j = i + 1; j < n; ++j)
                if (v[j].mt < v[i].mt) {
                    struct ent t = v[i];
                    v[i] = v[j];
                    v[j] = t;
                }
        int kill = n / 2;
        if (kill < 1) kill = 1;
        for (int i = 0; i < kill; ++i) {
            char p[128];
            snprintf(p, sizeof p, NE_ART_DIR "/%s", v[i].name);
            unlink(p);
        }
    }
    if (v) free(v);
}
