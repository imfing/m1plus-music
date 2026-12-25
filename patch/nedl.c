/* NetEase Cloud Music explicit offline download queue (patch/nedl.c, docs/modules/netease.md "Downloads"):
 * queue metadata and state persist in .m1plus/ne-dl/index, each transfer writes a resumable .part and .part.etag
 * there, and UI adoption moves the completed part into the ne-audio cache (8 GiB shared quota, isolation rules).
 * The UI thread owns the queue and adoption; one detached worker performs one HTTP transfer at a time. */
#include "offsets.inc"
#include "stock.h"
#include "common.h"
#include "home.h"
#include "net.h"
#include "netfile.h"
#include "curlopts.h"
#include "neapi.h"
#include "nequal.h"
#include "neaudio.h"
#include "nestream.h"
#include "nedl.h"

#define NE_DL_LINE 1400
#define NE_DL_INDEX_MAX (1u << 20)
#define NE_DL_TICK_MS 250u
#define NE_DL_CANCELLING 5
#define NE_DL_ETAG_MAGIC "NEDLRS1\0"

typedef struct {
    char song_id[NE_ID], title[NE_TITLE], sub[NE_SUB], album[NE_SUB], art[NE_ART];
    char level[16], type[8];
    unsigned size, dur, got, total;
    int state, error;
} dl_ent_t;

typedef struct {
    volatile int cancel, pause, done;
    volatile int rc;
    volatile unsigned http_code;
    unsigned cap;
    unsigned expected;
    unsigned resume;
    volatile unsigned got;
    volatile unsigned total;
    int full_reserved;
    unsigned long long stream_shrunk;
    char song_id[NE_ID];
    char url[NE_URL_MAX];
    char part[NE_AUDIO_PATH + 32];
    char etag[NE_AUDIO_PATH + 40];
} dl_job_t;

static struct {
    dl_ent_t *e;
    int n, loaded;
    unsigned version, seq, timer, timer_ms;
    unsigned struct_version, retry_at, save_retry_at;
    int req_busy, keep_orphans;
    unsigned req_gen;
    char req_id[NE_ID];
    dl_job_t *job;
    int save_dirty;
} dl __attribute__((section(".scratch")));

typedef struct {
    char magic[8];
    char song_id[NE_ID];
    char etag[128];
} dl_resume_t;

typedef struct {
    dl_job_t *job;
    net_file_t file;
    net_head_t head;
    char type[64];
    unsigned char prefix[8];
    unsigned prefix_used;
    int headers_ok, body_started, reject;
    long long content_length;
    unsigned long long resume_offset;
    char resume_etag[128];
    const char *etag_path;
} dl_sink_t;

static int dl_timer_cb(const void *unused);
static void dl_update_timer(void);

static int dl_id_ok(const char *id) {
    unsigned i = 0;
    if (!id || !id[0]) return 0;
    for (; id[i]; ++i) {
        unsigned char c = (unsigned char)id[i];
        if (i + 1 >= NE_ID ||
            !((c >= '0' && c <= '9') || (c >= 'a' && c <= 'z') || (c >= 'A' && c <= 'Z') || c == '_' || c == '-'))
            return 0;
    }
    return 1;
}

static void dl_copy(char *d, unsigned cap, const char *s) {
    unsigned i = 0;
    if (!cap) return;
    if (s)
        while (s[i] && i + 1 < cap) {
            unsigned char c = (unsigned char)s[i];
            d[i] = (c < 0x20 || c == 0x7f || c == '\t') ? ' ' : (char)c;
            ++i;
        }
    d[i] = 0;
}

static int dl_same(const char *a, const char *b) {
    unsigned i = 0;
    if (!a || !b) return 0;
    while (a[i] && a[i] == b[i]) ++i;
    return a[i] == b[i];
}

static unsigned dl_len(const char *s);

/* A strong validator: a quoted strong ETag, or NetEase CDN's unquoted token ETag. */
static int dl_etag_ok(const char *v) {
    if (net_strong_etag(v)) return 1;
    unsigned n = dl_len(v);
    if (n < 1 || n >= 128) return 0;
    if (n >= 2 && v[0] == 'W' && v[1] == '/') return 0;
    for (unsigned i = 0; i < n; ++i) {
        unsigned char c = (unsigned char)v[i];
        if (c <= 32 || c >= 127 || c == '"' || c == ',') return 0;
    }
    return 1;
}

static unsigned dl_len(const char *s) {
    unsigned n = 0;
    if (s)
        while (s[n]) ++n;
    return n;
}

static void dl_bump(void) {
    ++dl.version;
    if (!dl.version) ++dl.version;
}

static void dl_struct_bump(void) {
    ++dl.struct_version;
    if (!dl.struct_version) ++dl.struct_version;
}

static void dl_stream_restore(unsigned long long shrink, unsigned long long kept) {
    if (shrink <= kept) return;
    shrink -= kept;
    ne_stream_budget_add(shrink > STREAMTAP_TOTAL_MAX ? STREAMTAP_TOTAL_MAX : (unsigned)shrink);
}

static unsigned long long dl_job_kept(const dl_job_t *j, unsigned part_sz) {
    return part_sz > j->resume ? (unsigned long long)(part_sz - j->resume) : 0;
}

static int dl_recoverable(int code) { return code == NE_NOWIFI || code == NE_NOCLOCK || code == NE_NOCERT; }

static int dl_bad_media_file(const char *path) {
    unsigned n = 0;
    char *head = m1_read_file(path, 32, &n);
    if (!head) return 1;
    unsigned i = 0;
    while (i < n && (head[i] == ' ' || head[i] == '\t' || head[i] == '\r' || head[i] == '\n')) ++i;
    int bad = i < n && (head[i] == '<' || head[i] == '{' || head[i] == '[');
    free(head);
    return bad;
}

static void dl_part_path(const char *id, char *out, unsigned cap) { snprintf(out, cap, "%s/%s.part", NE_DL_DIR, id); }

static void dl_etag_path(const char *id, char *out, unsigned cap) {
    snprintf(out, cap, "%s/%s.part.etag", NE_DL_DIR, id);
}

static unsigned dl_file_size(const char *path) {
    if (!m1_card_mounted()) return 0;
    int fd = open(path, O_RDONLY, 0);
    long n = fd >= 0 ? lseek(fd, 0, 2) : -1;
    if (fd >= 0) close(fd);
    return n > 0 ? (unsigned)n : 0;
}

/* Unlink one of the queue's files only while the card is mounted (never touch the internal flash under /mnt/mmc). */
static void dl_unlink(const char *path) {
    if (m1_card_mounted()) unlink(path);
}

static int dl_find(const char *id) {
    if (!id || !id[0]) return -1;
    for (int i = 0; i < dl.n; ++i)
        if (dl_same(dl.e[i].song_id, id)) return i;
    return -1;
}

static int dl_public(int i) { return i >= 0 && i < dl.n && dl.e[i].state != NE_DL_CANCELLING; }

static void dl_recalc_reserved(void) {
    if (dl.job && !dl.job->done) return; /* the worker accounts its own writes/reservation while running */
    if (!m1_card_mounted()) return; /* keep the last known reservation while the card is out */
    unsigned long long sum = 0;
    for (int i = 0; i < dl.n; ++i) {
        char part[NE_AUDIO_PATH + 32];
        unsigned sz = 0;
        if (dl.e[i].got || dl.e[i].state == NE_DL_ACTIVE || dl.e[i].state == NE_DL_CANCELLING) {
            dl_part_path(dl.e[i].song_id, part, sizeof part);
            sz = dl_file_size(part);
            if (dl.e[i].state != NE_DL_CANCELLING) {
                if (dl.e[i].size && sz > dl.e[i].size)
                    dl.e[i].got = dl.e[i].size;
                else
                    dl.e[i].got = sz;
            }
        }
        sum += sz;
    }
    if (dl.keep_orphans) {
        void *d = opendir(NE_DL_DIR);
        if (d) {
            char *ent;
            while ((ent = readdir(d)) != (char *)0) {
                const char *nm = ent + 11;
                unsigned l = dl_len(nm);
                if (l <= 5 || !dl_same(nm + l - 5, ".part")) continue;
                char id[NE_ID];
                unsigned il = l - 5;
                if (!il || il >= sizeof id) continue;
                memcpy(id, nm, il);
                id[il] = 0;
                if (dl_find(id) >= 0) continue;
                char path[NE_AUDIO_PATH + 64];
                snprintf(path, sizeof path, "%s/%s", NE_DL_DIR, nm);
                sum += dl_file_size(path);
            }
            closedir(d);
        }
    }
    ne_cache_set_reserved(sum);
}

static int dl_parse_u(const char *s, unsigned *out) {
    unsigned v = 0;
    int n = 0;
    if (!s || !s[0] || !out) return 0;
    for (const char *p = s; *p; ++p) {
        if (*p < '0' || *p > '9' || n > 9) return 0;
        unsigned d = (unsigned)(*p - '0');
        if (v > 429496729u || (v == 429496729u && d > 5)) return 0;
        v = v * 10 + d;
        ++n;
    }
    *out = v;
    return 1;
}

static void dl_remove_entry(int i) {
    if (i < 0 || i >= dl.n) return;
    if (i + 1 < dl.n) memmove(&dl.e[i], &dl.e[i + 1], (unsigned)(dl.n - i - 1) * sizeof *dl.e);
    dl.n--;
    memset(&dl.e[dl.n], 0, sizeof dl.e[dl.n]);
    dl_struct_bump();
}

static void dl_cleanup_parts(void) {
    if (!m1_card_mounted()) return;
    void *d = opendir(NE_DL_DIR);
    if (!d) return;
    char *ent;
    while ((ent = readdir(d)) != (char *)0) {
        const char *nm = ent + 11;
        if (!nm[0] || dl_same(nm, ".") || dl_same(nm, "..") || dl_same(nm, "index") || dl_same(nm, "index.tmp"))
            continue;
        unsigned l = dl_len(nm), tail = 0;
        if (l > 5 && dl_same(nm + l - 5, ".part"))
            tail = 5;
        else if (l > 10 && dl_same(nm + l - 10, ".part.etag"))
            tail = 10;
        else
            continue;
        unsigned idl = l - tail;
        char id[NE_ID];
        if (idl == 0 || idl >= sizeof id) continue;
        memcpy(id, nm, idl);
        id[idl] = 0;
        if (dl_find(id) < 0) {
            char path[NE_AUDIO_PATH + 64];
            snprintf(path, sizeof path, "%s/%s", NE_DL_DIR, nm);
            dl_unlink(path);
        }
    }
    closedir(d);
}

static void dl_load(void) {
    if (dl.loaded) return;
    if (!m1_card_mounted()) return;
    if (!dl.e && access(NE_DL_INDEX, F_OK) != 0) {
        dl.loaded = 1;
        dl.n = 0;
        dl.seq = 0;
        dl_cleanup_parts();
        dl_bump();
        dl_struct_bump();
        dl_update_timer();
        return;
    }
    if (!dl.e) {
        dl.e = (dl_ent_t *)calloc(NE_DL_MAX, sizeof *dl.e);
        if (!dl.e) return;
    }
    unsigned len = 0;
    int cleanup = 0, parse_bad = 0;
    char *buf = m1_read_file(NE_DL_INDEX, NE_DL_INDEX_MAX, &len);
    if (!buf) {
        if (access(NE_DL_INDEX, F_OK) != 0)
            cleanup = 1;
        else {
            int fd = open(NE_DL_INDEX, O_RDONLY, 0);
            long sz = fd >= 0 ? lseek(fd, 0, 2) : -1;
            if (fd >= 0) close(fd);
            if (sz > 0) return; /* transient read/OOM: keep loaded=0 and the old index intact */
            parse_bad = 1; /* existed but empty/unreadable: keep partial files */
        }
    } else if (len < 8 || len >= NE_DL_INDEX_MAX)
        parse_bad = 1;
    dl.loaded = 1;
    dl.n = 0;
    dl.seq = 0;
    if (buf && len >= 8 && len < NE_DL_INDEX_MAX) {
        char *p = buf, *end = buf + len;
        char *nl = p;
        while (nl < end && *nl != '\n') ++nl;
        int header_ok = nl < end && (nl - p) >= 6 && p[0] == 'M' && p[1] == '1' && p[2] == 'D' && p[3] == 'L' &&
                        p[4] == '1' && p[5] == ' ';
        if (!header_ok)
            parse_bad = 1;
        else {
            cleanup = 1;
            p = nl + 1;
            while (p < end) {
                nl = p;
                while (nl < end && *nl != '\n') ++nl;
                unsigned ll = (unsigned)(nl - p);
                if (ll > 0) {
                    if (ll >= NE_DL_LINE || dl.n >= NE_DL_MAX)
                        parse_bad = 1;
                    else {
                        char line[NE_DL_LINE];
                        memcpy(line, p, ll);
                        line[ll] = 0;
                        if (line[ll - 1] == '\r') line[--ll] = 0;
                        char *f[12];
                        int nf = 0;
                        f[nf++] = line;
                        for (char *q = line; *q && nf < 12; ++q)
                            if (*q == '\t') {
                                *q = 0;
                                f[nf++] = q + 1;
                            }
                        unsigned err, size, dur;
                        if (nf == 11 && (f[0][0] == 'Q' || f[0][0] == 'P' || f[0][0] == 'F') && f[1][0] &&
                            dl_id_ok(f[6]) && dl_parse_u(f[1], &err) && dl_parse_u(f[2], &size) &&
                            dl_parse_u(f[3], &dur) && dl_find(f[6]) < 0) {
                            dl_ent_t *e = &dl.e[dl.n++];
                            memset(e, 0, sizeof *e);
                            e->state = f[0][0] == 'P' ? NE_DL_PAUSED : f[0][0] == 'F' ? NE_DL_FAILED : NE_DL_QUEUED;
                            e->error = e->state == NE_DL_FAILED ? (int)err : 0;
                            e->size = size;
                            e->dur = dur;
                            e->total = size;
                            dl_copy(e->type, sizeof e->type, f[4]);
                            dl_copy(e->level, sizeof e->level, f[5]);
                            dl_copy(e->song_id, sizeof e->song_id, f[6]);
                            dl_copy(e->title, sizeof e->title, f[7]);
                            dl_copy(e->sub, sizeof e->sub, f[8]);
                            dl_copy(e->album, sizeof e->album, f[9]);
                            dl_copy(e->art, sizeof e->art, f[10]);
                        } else
                            parse_bad = 1;
                    }
                }
                p = nl < end ? nl + 1 : end;
            }
        }
    }
    if (buf) free(buf);
    if (parse_bad) cleanup = 0;
    dl.keep_orphans = parse_bad ? 1 : 0;
    if (cleanup) dl_cleanup_parts();
    for (int i = 0; i < dl.n; ++i) {
        char part[NE_AUDIO_PATH + 32];
        dl_part_path(dl.e[i].song_id, part, sizeof part);
        dl.e[i].got = dl_file_size(part);
        if (!dl.e[i].total) dl.e[i].total = dl.e[i].size;
        if (dl.e[i].got > dl.e[i].size && dl.e[i].size) dl.e[i].got = dl.e[i].size;
    }
    dl_recalc_reserved();
    dl_bump();
    dl_struct_bump();
    dl_update_timer();
}

static int dl_save(void) {
    if (!m1_card_mounted()) {
        dl.save_dirty = 1;
        return -1;
    }
    unsigned cap = 64 + (unsigned)dl.n * 1024u;
    char *buf = (char *)calloc(cap, 1);
    if (!buf) {
        dl.save_dirty = 1;
        return -1;
    }
    unsigned at = 0;
    at += (unsigned)snprintf(buf + at, cap - at, "M1DL1 1\n");
    for (int i = 0; i < dl.n; ++i) {
        dl_ent_t *e = &dl.e[i];
        if (e->state == NE_DL_CANCELLING) continue;
        const char *st = e->state == NE_DL_PAUSED ? "P" : e->state == NE_DL_FAILED ? "F" : "Q";
        at += (unsigned)snprintf(buf + at, cap - at, "%s\t%d\t%u\t%u\t%s\t%s\t%s\t%s\t%s\t%s\t%s\n", st,
                                 e->state == NE_DL_FAILED ? e->error : 0, e->size, e->dur, e->type, e->level,
                                 e->song_id, e->title, e->sub, e->album, e->art);
    }
    int rc = m1_card_write(NE_DL_DIR, NE_DL_INDEX, buf, at, (const void *)0, 0);
    free(buf);
    if (rc < 0) {
        dl.save_dirty = 1;
        return -1;
    }
    dl.save_dirty = 0;
    return 0;
}

static void dl_fail_entry(dl_ent_t *e, int error) {
    e->state = NE_DL_FAILED;
    e->error = error;
    e->total = e->size;
}

static int dl_resume_load(const char *path, const char *id, char *etag) {
    dl_resume_t r;
    char extra;
    memset(&r, 0, sizeof r);
    memset(&extra, 0, sizeof extra);
    if (!m1_card_mounted()) return 0;
    int fd = open(path, O_RDONLY, 0);
    if (fd < 0) return 0;
    int n = (int)read(fd, &r, sizeof r);
    int tail = (int)read(fd, &extra, 1);
    close(fd);
    if (n != (int)sizeof r || tail != 0) return 0;
    int magic_ok = 1;
    for (int i = 0; i < 8; ++i)
        if (r.magic[i] != NE_DL_ETAG_MAGIC[i]) magic_ok = 0;
    if (!magic_ok || !dl_same(r.song_id, id) || r.etag[sizeof r.etag - 1] || !dl_etag_ok(r.etag)) return 0;
    memcpy(etag, r.etag, sizeof r.etag);
    return 1;
}

static int dl_resume_save(const char *path, const char *id, const char *etag) {
    if (!m1_card_mounted() || !dl_etag_ok(etag)) return 0;
    dl_resume_t r;
    memset(&r, 0, sizeof r);
    memcpy(r.magic, NE_DL_ETAG_MAGIC, 8);
    dl_copy(r.song_id, sizeof r.song_id, id);
    dl_copy(r.etag, sizeof r.etag, etag);
    int fd = open(path, O_WRONLY | O_CREAT | O_TRUNC, 0644);
    if (fd < 0) return 0;
    int ok = m1_write_all(fd, &r, sizeof r) && fsync(fd) == 0;
    if (close(fd) != 0) ok = 0;
    if (!ok) dl_unlink(path);
    return ok;
}

static int dl_headers_valid(dl_sink_t *s) {
    if (net_text_type(s->head.type)) return 0;
    if (!s->resume_offset) return s->head.status == 200;
    if (!net_head_resumes(&s->head, (long long)s->resume_offset)) return 0;
    return dl_etag_ok(s->resume_etag) && dl_same(s->head.etag, s->resume_etag);
}

static unsigned dl_write(char *ptr, unsigned size, unsigned nmemb, void *ctx) {
    dl_sink_t *s = (dl_sink_t *)ctx;
    unsigned n = size * nmemb;
    if (!s || (size && n / size != nmemb)) return 0;
    if (s->job && (s->job->cancel || s->job->pause)) return 0;
    if (s->head.status >= 300 && s->head.status < 400) return n; /* ignore a redirect's body */
    if (!s->headers_ok) {
        s->reject = 1;
        return 0;
    }
    if (!s->body_started) {
        s->body_started = 1;
        if (dl_etag_ok(s->head.etag) && s->etag_path)
            (void)dl_resume_save(s->etag_path, s->job ? s->job->song_id : "", s->head.etag);
    }
    if (!s->resume_offset && s->prefix_used < sizeof s->prefix) {
        unsigned take = (unsigned)sizeof s->prefix - s->prefix_used;
        if (take > n) take = n;
        memcpy(s->prefix + s->prefix_used, ptr, take);
        s->prefix_used += take;
        unsigned k = 0;
        while (k < s->prefix_used &&
               (s->prefix[k] == ' ' || s->prefix[k] == '\t' || s->prefix[k] == '\r' || s->prefix[k] == '\n'))
            ++k;
        if (k < s->prefix_used && (s->prefix[k] == '<' || s->prefix[k] == '{' || s->prefix[k] == '[')) {
            s->reject = 1;
            return 0;
        }
    }
    unsigned w = net_file_write(&s->file, ptr, n);
    if (w == n && s->job) {
        s->job->got = s->job->resume + (unsigned)s->file.written;
        if (!s->job->full_reserved) ne_cache_reserve_add(w);
    }
    return w;
}

/* Read an ETag header line ourselves too: NetEase's CDN sends an unquoted token, which net_head_line
 * (RFC strong quoted only) clears; accept that token as a strong validator for our resume record. */
static void dl_header_etag(net_head_t *h, const char *line, unsigned n) {
    if (n < 5) return;
    const char *k = "etag:";
    for (unsigned i = 0; i < 5; ++i) {
        unsigned char c = (unsigned char)line[i];
        if (c >= 'A' && c <= 'Z') c = (unsigned char)(c + 32);
        if (c != (unsigned char)k[i]) return;
    }
    unsigned i = 5;
    while (i < n && (line[i] == ' ' || line[i] == '\t')) ++i;
    unsigned end = n;
    while (end > i && (line[end - 1] == '\r' || line[end - 1] == '\n' || line[end - 1] == ' ' || line[end - 1] == '\t'))
        --end;
    unsigned len = end - i;
    if (!len || len >= sizeof h->etag) return;
    char v[128];
    memcpy(v, line + i, len);
    v[len] = 0;
    if (!dl_etag_ok(v)) return;
    memcpy(h->etag, v, len + 1);
}

static unsigned dl_header(char *ptr, unsigned size, unsigned nmemb, void *ctx) {
    dl_sink_t *s = (dl_sink_t *)ctx;
    unsigned n = size * nmemb;
    if (!s || (size && n / size != nmemb)) return 0;
    int end = net_head_line(&s->head, ptr, n);
    if (end == 0) dl_header_etag(&s->head, ptr, n);
    memcpy(s->type, s->head.type, sizeof s->type);
    if (end == 2) {
        s->headers_ok = 0;
        s->reject = 0;
    }
    if (end == 1) s->headers_ok = dl_headers_valid(s);
    return n;
}

static int dl_xfer(void *user, long long dltotal, long long dlnow, long long ultotal, long long ulnow) {
    dl_sink_t *s = (dl_sink_t *)user;
    (void)dltotal;
    (void)dlnow;
    (void)ultotal;
    (void)ulnow;
    if (s && s->job && (s->job->cancel || s->job->pause)) return 1;
    return 0;
}

static void dl_sink_reset(dl_sink_t *s, dl_job_t *j, int fd) {
    memset(s, 0, sizeof *s);
    s->job = j;
    s->file.fd = fd;
    s->file.room = "/mnt/mmc";
    s->file.cap = j->cap;
    s->head.range_start = s->head.range_end = s->head.range_total = -1;
    s->etag_path = j->etag;
}

struct dl_hdr {
    char *data;
    struct dl_hdr *next;
};

static int dl_http(dl_job_t *j, dl_sink_t *s, const char *range) {
    net_req_t r;
    char if_range[144];
    struct dl_hdr h;
    memset(&r, 0, sizeof r);
    r.url = j->url;
    r.write = dl_write;
    r.wdata = s;
    r.header = dl_header;
    r.hdata = s;
    r.xfer = dl_xfer;
    r.xdata = s;
    r.type = s->type;
    r.type_size = sizeof s->type;
    r.flags = NET_FAIL | NET_NODOWNGRADE | NET_NOENCODING;
    r.redirs = 5;
    r.connect_s = 12;
    r.total_s = 0;
    r.low_limit = 512;
    r.low_time = 45;
    if (range && range[0]) r.range = range;
    if (s->resume_offset && dl_etag_ok(s->resume_etag) &&
        snprintf(if_range, sizeof if_range, "If-Range: %s", s->resume_etag) < (int)sizeof if_range) {
        h.data = if_range, h.next = (struct dl_hdr *)0;
        r.headers = &h;
    }
    int rc = net_perform(&r);
    j->http_code = (unsigned)r.http;
    s->content_length = r.length;
    return rc;
}

static int dl_error_from_sink(const dl_sink_t *s, int rc) {
    if (s->file.why == NET_W_SPACE || s->file.why == NET_W_CAP) return NE_DL_ERR_SPACE;
    if (s->file.why == NET_W_CARD || s->file.why == NET_W_IO) return NE_DL_ERR_STORAGE;
    if (net_tls(rc) == 2) return NE_NOCERT;
    if (net_tls(rc)) return NE_CERT;
    if (s->head.status == 404 || s->head.status == 410) return NE_DL_ERR_PLAY;
    if (s->head.status >= 400 && s->head.status < 500) return NE_DL_ERR_NET;
    if (s->head.status >= 500) return NE_DL_ERR_NET;
    if (s->reject) return NE_DL_ERR_NOTMEDIA;
    if (!s->headers_ok) return s->head.status ? NE_DL_ERR_NOTMEDIA : NE_DL_ERR_NET;
    if (rc == 0) return NE_DL_ERR_NOTMEDIA;
    return NE_DL_ERR_NET;
}

static void dl_job_mark_done(dl_job_t *j) {
    __sync_synchronize();
    j->done = 1;
}

static void *dl_worker(void *arg) {
    dl_job_t *j = (dl_job_t *)arg;
    dl_sink_t *s = (dl_sink_t *)calloc(1, sizeof *s);
    if (!s) {
        j->rc = NE_DL_ERR_MEM;
        j->got = 0;
        dl_job_mark_done(j);
        return (void *)0;
    }
    int fd = -1;
    long long offset = 0;
    if (j->cancel || j->pause) {
        if (j->cancel) {
            dl_unlink(j->part);
            dl_unlink(j->etag);
            j->got = 0;
            j->resume = 0;
        } else {
            j->got = dl_file_size(j->part);
            if (!j->total) j->total = j->expected;
        }
        j->rc = NE_DL_ERR_NET;
        goto done;
    }
    if (!m1_card_mounted()) {
        j->rc = NE_DL_ERR_STORAGE;
        goto done;
    }
    mkdir(CARD_DIR, 0755);
    mkdir(NE_DL_DIR, 0755);
    fd = open(j->part, O_RDWR | O_CREAT, 0644);
    offset = fd >= 0 ? lseek(fd, 0, 2) : -1;
    if (fd >= 0 && offset < 0) {
        close(fd);
        fd = open(j->part, O_RDWR | O_CREAT | O_TRUNC, 0644);
        offset = 0;
        if (j->expected) j->cap = j->expected;
    }
    if (fd >= 0 && j->expected && (unsigned long long)offset > (unsigned long long)j->expected) {
        if (offset > 0 && !j->full_reserved) ne_cache_reserve_sub((unsigned long long)offset);
        close(fd);
        fd = open(j->part, O_RDWR | O_CREAT | O_TRUNC, 0644);
        dl_unlink(j->etag);
        offset = 0;
        if (j->expected) j->cap = j->expected;
    }
    if (fd < 0) {
        j->rc = NE_DL_ERR_STORAGE;
        goto done;
    }
    if (j->expected && offset == (long long)j->expected) {
        int synced = fsync(fd) == 0;
        close(fd);
        fd = -1;
        dl_unlink(j->etag);
        j->got = j->total = (unsigned)offset;
        j->rc = synced ? 0 : NE_DL_ERR_STORAGE;
        goto done;
    }
    char etag[128];
    etag[0] = 0;
    if (offset > 0) {
        if (!dl_resume_load(j->etag, j->song_id, etag) || !dl_etag_ok(etag)) {
            /* Without the identity/ETag record a partial cannot be safely spliced: restart from zero. */
            if (!j->full_reserved) ne_cache_reserve_sub((unsigned long long)offset);
            close(fd);
            fd = open(j->part, O_RDWR | O_CREAT | O_TRUNC, 0644);
            dl_unlink(j->etag);
            if (j->expected)
                j->cap = j->expected;
            else {
                unsigned long long nc = (unsigned long long)j->cap + (unsigned long long)offset;
                if (nc > NE_AUDIO_FILE_MAX) nc = NE_AUDIO_FILE_MAX;
                j->cap = (unsigned)nc;
            }
            offset = 0;
            if (fd < 0) {
                j->rc = NE_DL_ERR_STORAGE;
                goto done;
            }
        }
    } else
        dl_unlink(j->etag);
    dl_sink_reset(s, j, fd);
    fd = -1; /* the sink owns the descriptor from here on */
    s->resume_offset = (unsigned long long)offset;
    dl_copy(s->resume_etag, sizeof s->resume_etag, etag);
    j->resume = (unsigned)offset;
    j->got = (unsigned)offset;
    char range[40];
    range[0] = 0;
    if (offset > 0) snprintf(range, sizeof range, "%u-", (unsigned)offset);
    int rc = dl_http(j, s, range);
    int http = s->head.status ? s->head.status : (int)j->http_code;
    if (offset > 0 && !j->cancel && !j->pause && (http == 200 || http == 416 || (http == 206 && !s->headers_ok))) {
        if (s->file.fd >= 0) close(s->file.fd);
        s->file.fd = -1;
        dl_unlink(j->etag);
        int nfd = open(j->part, O_RDWR | O_CREAT | O_TRUNC, 0644);
        if (nfd < 0) {
            j->rc = NE_DL_ERR_STORAGE;
            goto done;
        }
        if (!j->full_reserved) ne_cache_reserve_sub((unsigned long long)offset);
        if (j->expected)
            j->cap = j->expected;
        else {
            unsigned long long nc = (unsigned long long)j->cap + (unsigned long long)offset;
            if (nc > NE_AUDIO_FILE_MAX) nc = NE_AUDIO_FILE_MAX;
            j->cap = (unsigned)nc;
        }
        offset = 0;
        dl_sink_reset(s, j, nfd); /* restarted fresh: the cap bounds the whole new file */
        j->resume = 0;
        j->got = 0;
        rc = dl_http(j, s, (const char *)0);
        http = s->head.status ? s->head.status : (int)j->http_code;
    }
    long long written = s->file.written;
    unsigned long long total_now = (unsigned long long)offset + (unsigned long long)written;
    int ok = !j->cancel && !j->pause && rc == 0 && s->headers_ok && !s->reject && s->body_started && written > 0 &&
             (http == 200 || http == 206);
    if (ok && j->expected && total_now != j->expected) ok = 0;
    if (ok && http == 206 && s->head.range_total > 0 && total_now != (unsigned long long)s->head.range_total) ok = 0;
    if (ok && http == 200 && s->content_length >= 0 &&
        (unsigned long long)s->content_length != (unsigned long long)written)
        ok = 0;
    if (!j->total) {
        if (http == 206 && s->head.range_total > 0)
            j->total = s->head.range_total <= 0xffffffffLL ? (unsigned)s->head.range_total : 0;
        else if (http == 200 && s->content_length > 0 && s->content_length <= 0xffffffffLL)
            j->total = (unsigned)s->content_length;
    }
    if (ok) {
        int closed = net_file_close(&s->file);
        if (!closed) {
            j->rc = NE_DL_ERR_STORAGE;
        } else {
            dl_unlink(j->etag);
            j->got = (unsigned)total_now;
            if (!j->total) j->total = j->got;
            j->rc = 0;
        }
    } else if (j->cancel || j->pause) {
        if (s->file.fd >= 0) {
            close(s->file.fd);
            s->file.fd = -1;
        }
        if (j->cancel) {
            dl_unlink(j->part);
            dl_unlink(j->etag);
            j->got = 0;
        } else {
            j->got = dl_file_size(j->part);
            if (!j->total) j->total = j->expected;
        }
        j->rc = NE_DL_ERR_NET;
    } else {
        int keep = 0;
        if (offset > 0 && !s->body_started)
            keep = 1; /* a pre-body failure leaves the old partial and its ETag untouched */
        else if (s->headers_ok && !s->reject && (offset > 0 || written > 0) &&
                 ((s->file.why == NET_W_SPACE || s->file.why == NET_W_CAP) ||
                  (rc != 0 && (http == 0 || http >= 500 || http == 408 || http == 429 || rc == CURLE_PARTIAL_FILE ||
                               rc == CURLE_OPERATION_TIMEDOUT || rc == CURLE_WRITE_ERROR))))
            keep = 1;
        if (s->file.fd >= 0) {
            close(s->file.fd);
            s->file.fd = -1;
        }
        j->rc = dl_error_from_sink(s, rc);
        if (keep) {
            j->got = dl_file_size(j->part);
        } else {
            dl_unlink(j->part);
            dl_unlink(j->etag);
            j->got = 0;
        }
    }
done:
    if (fd >= 0) close(fd);
    if (!j->total && j->rc == 0) j->total = j->got;
    dl_job_mark_done(j);
    free(s);
    return (void *)0;
}

static void dl_update_timer(void) {
    int need = 0, queued = 0, immediate = 0;
    unsigned want = NE_DL_TICK_MS, due = 0, now = (unsigned)time_now_ms();
    if (dl.loaded) {
        if (dl.job || dl.req_busy)
            need = 1; /* reap/pause an active transfer */
        else if (!home_off()) {
            for (int i = 0; i < dl.n && !queued; ++i)
                if (dl.e[i].state == NE_DL_QUEUED) queued = 1;
            if (queued) {
                need = 1;
                if (dl.retry_at && (int)(now - dl.retry_at) < 0)
                    due = dl.retry_at;
                else
                    immediate = 1;
            }
            if (dl.save_dirty) {
                need = 1;
                if (dl.save_retry_at && (int)(now - dl.save_retry_at) < 0) {
                    if (!due || (int)(dl.save_retry_at - due) < 0) due = dl.save_retry_at;
                } else
                    immediate = 1;
            }
            if (!immediate && due) {
                unsigned rem = due - now;
                if (rem < NE_DL_TICK_MS) rem = NE_DL_TICK_MS;
                if (rem > 60000u) rem = 60000u;
                want = rem;
            }
        }
    }
    if (!need) {
        if (dl.timer) m1_timer_stop(&dl.timer);
        dl.timer_ms = 0;
    } else if (!dl.timer) {
        dl.timer = timer_add(dl_timer_cb, (void *)0, want);
        dl.timer_ms = dl.timer ? want : 0;
    } else if (dl.timer_ms != want && timer_modify(dl.timer, want) == RET_OK) {
        dl.timer_ms = want;
    }
}

static void dl_complete_job(void) {
    dl_job_t *j = dl.job;
    if (!j || !j->done) return;
    __sync_synchronize();
    int idx = dl_find(j->song_id);
    dl_ent_t *e = idx >= 0 ? &dl.e[idx] : (dl_ent_t *)0;
    int cancel = j->cancel || (e && e->state == NE_DL_CANCELLING) || !e;
    if (cancel) {
        char part[NE_AUDIO_PATH + 32], etag[NE_AUDIO_PATH + 40];
        dl_part_path(j->song_id, part, sizeof part);
        dl_etag_path(j->song_id, etag, sizeof etag);
        dl_unlink(part);
        dl_unlink(etag);
        if (e && e->state != NE_DL_CANCELLING) {
            /* The user cancelled and re-added the same song before the old worker ended: keep its new state. */
            e->got = e->total = e->size = 0;
            e->error = 0;
        } else if (e)
            dl_remove_entry(idx);
        dl.job = (dl_job_t *)0;
        dl_stream_restore(j->stream_shrunk, 0);
        dl_recalc_reserved();
        dl_save();
        dl_bump();
        free(j);
        return;
    }
    char part[NE_AUDIO_PATH + 32];
    dl_part_path(j->song_id, part, sizeof part);
    if (e && (e->state == NE_DL_PAUSED || (j->pause && e->state != NE_DL_QUEUED))) {
        e->got = dl_file_size(part);
        e->state = NE_DL_PAUSED;
        e->error = 0;
        dl.job = (dl_job_t *)0;
        dl_stream_restore(j->stream_shrunk, dl_job_kept(j, e->got));
        dl_recalc_reserved();
        dl_save();
        dl_bump();
        free(j);
        return;
    }
    if (e && j->pause && e->state == NE_DL_QUEUED) {
        /* Paused then resumed before the old worker ended: keep the user's queued state. */
        e->got = dl_file_size(part);
        e->error = 0;
        dl.job = (dl_job_t *)0;
        dl_stream_restore(j->stream_shrunk, dl_job_kept(j, e->got));
        dl_recalc_reserved();
        dl_save();
        dl_bump();
        free(j);
        return;
    }
    if (j->rc == 0 && j->got > 0) {
        unsigned part_sz = dl_file_size(part);
        ne_cache_reserve_sub(part_sz);
        ne_cache_ent_t meta;
        memset(&meta, 0, sizeof meta);
        dl_copy(meta.song_id, sizeof meta.song_id, e->song_id);
        dl_copy(meta.title, sizeof meta.title, e->title);
        dl_copy(meta.sub, sizeof meta.sub, e->sub);
        dl_copy(meta.album, sizeof meta.album, e->album);
        dl_copy(meta.art, sizeof meta.art, e->art);
        dl_copy(meta.level, sizeof meta.level, e->level);
        dl_copy(meta.type, sizeof meta.type, e->type);
        meta.size = part_sz;
        meta.duration_ms = e->dur;
        int adopted = ne_cache_adopt_download(&meta, part);
        dl.job = (dl_job_t *)0;
        if (adopted) {
            dl_stream_restore(j->stream_shrunk, dl_job_kept(j, part_sz));
            dl_remove_entry(idx);
            dl_recalc_reserved();
            dl_save();
            dl_bump();
        } else if (ne_cache_lookup(e->song_id, (ne_cache_ent_t *)0)) {
            dl_stream_restore(j->stream_shrunk, 0);
            char etag[NE_AUDIO_PATH + 40];
            dl_etag_path(e->song_id, etag, sizeof etag);
            dl_unlink(part);
            dl_unlink(etag);
            dl_remove_entry(idx);
            dl_recalc_reserved();
            dl_save();
            dl_bump();
        } else {
            int bad = dl_bad_media_file(part);
            if (bad) {
                char etag[NE_AUDIO_PATH + 40];
                dl_etag_path(e->song_id, etag, sizeof etag);
                dl_unlink(part);
                dl_unlink(etag);
                e->got = e->total = 0;
                dl_stream_restore(j->stream_shrunk, 0);
                dl_fail_entry(e, NE_DL_ERR_NOTMEDIA);
            } else {
                e->got = part_sz;
                dl_stream_restore(j->stream_shrunk, dl_job_kept(j, part_sz));
                dl_fail_entry(e, NE_DL_ERR_SPACE);
            }
            dl_recalc_reserved();
            dl_save();
            dl_bump();
        }
        free(j);
        return;
    }
    if (e) {
        e->got = dl_file_size(part);
        if (e->state == NE_DL_PAUSED) {
            e->state = NE_DL_PAUSED;
            e->error = 0;
        } else
            dl_fail_entry(e, j->rc ? j->rc : NE_DL_ERR_NET);
    }
    dl.job = (dl_job_t *)0;
    dl_stream_restore(j->stream_shrunk, dl_job_kept(j, dl_file_size(part)));
    dl_recalc_reserved();
    dl_save();
    dl_bump();
    free(j);
}

static void dl_start_failed(dl_ent_t *e, int error) {
    dl.job = (dl_job_t *)0;
    dl_fail_entry(e, error);
    dl_recalc_reserved();
    dl_save();
    dl_bump();
    dl_update_timer();
}

static void dl_start_transfer(dl_ent_t *e, const ne_url_t *u) {
    if (!e || !u) return;
    if (home_off()) {
        e->state = NE_DL_PAUSED;
        e->error = 0;
        dl_save();
        dl_bump();
        return;
    }
    if (u->size > NE_AUDIO_FILE_MAX) {
        dl_start_failed(e, NE_DL_ERR_SPACE);
        return;
    }
    char part[NE_AUDIO_PATH + 32], etag[NE_AUDIO_PATH + 40];
    dl_part_path(e->song_id, part, sizeof part);
    dl_etag_path(e->song_id, etag, sizeof etag);
    if (!m1_card_mounted()) {
        dl_start_failed(e, NE_DL_ERR_STORAGE);
        return;
    }
    unsigned old_size = e->size;
    char old_type[8];
    dl_copy(old_type, sizeof old_type, e->type);
    if ((old_size && u->size && old_size != u->size) || (old_type[0] && u->type[0] && !dl_same(old_type, u->type))) {
        /* Quality/type or expected size changed: the old bytes do not belong to this file. */
        dl_unlink(part);
        dl_unlink(etag);
    }
    dl_copy(e->type, sizeof e->type, u->type);
    dl_copy(e->level, sizeof e->level, u->level);
    if (u->size) e->size = u->size;
    e->total = e->size;
    unsigned got = dl_file_size(part);
    if ((e->size && got > e->size) || got > NE_AUDIO_FILE_MAX) {
        dl_unlink(part);
        dl_unlink(etag);
        got = 0;
    }
    if (ne_cache_lookup(e->song_id, (ne_cache_ent_t *)0)) {
        dl_unlink(part);
        dl_unlink(etag);
        int idx = dl_find(e->song_id);
        if (idx >= 0) dl_remove_entry(idx);
        dl_recalc_reserved();
        dl_save();
        dl_bump();
        return;
    }
    e->got = got;
    if (e->size && got == e->size) e->total = e->size;
    int room = net_room("/mnt/mmc", 0);
    if (room != NET_W_NONE) {
        dl_start_failed(e, room == NET_W_CARD ? NE_DL_ERR_STORAGE : NE_DL_ERR_SPACE);
        return;
    }
    dl_recalc_reserved();
    int known = e->size > 0 ? 1 : 0;
    int complete = known && got == e->size ? 1 : 0;
    unsigned long long need = known ? (complete ? 0 : (unsigned long long)(e->size - got)) : 1;
    if (need > NE_AUDIO_FILE_MAX || (e->size && e->size > NE_AUDIO_FILE_MAX)) {
        dl_start_failed(e, NE_DL_ERR_SPACE);
        return;
    }
    unsigned long long cap = 0;
    if (!complete && !ne_cache_download_cap(need, &cap)) {
        dl_start_failed(e, NE_DL_ERR_SPACE);
        return;
    }
    if (cap > 0xffffffffull) cap = 0xffffffffull;
    if (known && !complete && cap > need) cap = need;
    if (!known && cap > (unsigned long long)NE_AUDIO_FILE_MAX - got)
        cap = (unsigned long long)NE_AUDIO_FILE_MAX - got;
    if (!complete && cap == 0) {
        dl_start_failed(e, NE_DL_ERR_SPACE);
        return;
    }
    dl_job_t *j = (dl_job_t *)calloc(1, sizeof *j);
    if (!j) {
        dl_start_failed(e, NE_DL_ERR_MEM);
        return;
    }
    if (known && !complete && need) ne_cache_reserve_add(need);
    dl_copy(j->song_id, sizeof j->song_id, e->song_id);
    dl_copy(j->url, sizeof j->url, u->url);
    dl_copy(j->part, sizeof j->part, part);
    dl_copy(j->etag, sizeof j->etag, etag);
    j->expected = e->size;
    j->cap = (unsigned)cap;
    j->got = got;
    j->resume = got;
    j->total = e->size ? e->size : 0;
    j->full_reserved = known ? 1 : 0;
    dl.job = j;
    e->state = NE_DL_ACTIVE;
    e->error = 0;
    dl_bump();
    if (!net_init()) {
        if (known && !complete && need) ne_cache_reserve_sub(need);
        free(j);
        dl_start_failed(e, NE_DL_ERR_NET);
        return;
    }
    unsigned long long shrink_req = !complete ? (known ? need : cap) : 0;
    unsigned long long shrink = shrink_req ? ne_stream_budget_shrink(shrink_req) : 0;
    j->stream_shrunk = shrink;
    unsigned long th = 0;
    if (pthread_create(&th, (const void *)0, dl_worker, j) != 0) {
        if (shrink) ne_stream_budget_add(shrink > STREAMTAP_TOTAL_MAX ? STREAMTAP_TOTAL_MAX : (unsigned)shrink);
        if (known && !complete && need) ne_cache_reserve_sub(need);
        free(j);
        dl_start_failed(e, NE_DL_ERR_IO);
        return;
    }
    pthread_detach(th);
}

static void dl_process_url(unsigned now_ms) {
    if (!dl.req_busy) return;
    ne_result_t r;
    if (!ne_api_take_match(NE_KIND_DL_URLS, dl.req_gen, &r)) return;
    dl.req_busy = 0;
    dl.req_gen = 0;
    int idx = dl_find(dl.req_id);
    if (idx >= 0) {
        dl_ent_t *e = &dl.e[idx];
        if (r.code != NE_OK) {
            if (dl_recoverable(r.code)) {
                e->state = NE_DL_QUEUED;
                e->error = 0;
                dl.retry_at = now_ms + 5000;
            } else {
                dl_fail_entry(e, r.code);
            }
            dl_save();
            dl_bump();
        } else if (home_off()) {
            e->state = NE_DL_PAUSED;
            e->error = 0;
            dl_save();
            dl_bump();
        } else if (r.nurls < 1 || !r.urls || !r.urls[0].valid || r.urls[0].trial || !r.urls[0].url[0]) {
            dl_fail_entry(e, NE_DL_ERR_PLAY);
            dl_save();
            dl_bump();
        } else {
            ne_url_t u = r.urls[0];
            dl_start_transfer(e, &u);
        }
    }
    ne_result_free(&r);
}

static void dl_maybe_start(unsigned now_ms) {
    if (dl.job || dl.req_busy || home_off()) return;
    if (dl.retry_at && (int)(now_ms - dl.retry_at) < 0) return;
    int idx = -1;
    for (int i = 0; i < dl.n; ++i)
        if (dl.e[i].state == NE_DL_QUEUED) {
            idx = i;
            break;
        }
    if (idx < 0) return;
    int g = ne_api_guard();
    if (g != NE_OK) {
        if (dl_recoverable(g)) {
            dl.retry_at = now_ms + 5000;
            return;
        }
        for (int i = 0; i < dl.n; ++i)
            if (dl.e[i].state == NE_DL_QUEUED) dl_fail_entry(&dl.e[i], g);
        dl_save();
        dl_bump();
        return;
    }
    dl.retry_at = 0;
    dl_ent_t *e = &dl.e[idx];
    unsigned gen = ++dl.seq;
    if (!gen) gen = ++dl.seq;
    const char *ids[1];
    ids[0] = e->song_id;
    int r = ne_api_dl_urls(ids, 1, ne_quality_get(), gen);
    if (r != NE_OK) {
        if (dl_recoverable(r)) {
            dl.retry_at = now_ms + 5000;
            return;
        }
        dl_fail_entry(e, r);
        dl_save();
        dl_bump();
        return;
    }
    dl.req_busy = 1;
    dl.req_gen = gen;
    dl_copy(dl.req_id, sizeof dl.req_id, e->song_id);
    e->state = NE_DL_ACTIVE;
    e->error = 0;
    dl_save();
    dl_bump();
}

void ne_dl_step(unsigned now_ms) {
    (void)now_ms;
    dl_load();
    if (!dl.loaded) return;
    if (home_off()) {
        if (dl.job && !dl.job->cancel && !dl.job->pause) {
            dl.job->pause = 1;
            int idx = dl_find(dl.job->song_id);
            if (idx >= 0 && dl.e[idx].state == NE_DL_ACTIVE) {
                dl.e[idx].state = NE_DL_PAUSED;
                dl.e[idx].error = 0;
            }
            dl_save();
            dl_bump();
        }
        if (dl.req_busy) {
            ne_api_drop(NE_KIND_DL_URLS, dl.req_gen);
            int idx = dl_find(dl.req_id);
            if (idx >= 0 && dl.e[idx].state == NE_DL_ACTIVE) {
                dl.e[idx].state = NE_DL_PAUSED;
                dl.e[idx].error = 0;
            }
            dl.req_busy = 0;
            dl.req_gen = 0;
            dl_save();
            dl_bump();
        }
        if (dl.job && dl.job->done) dl_complete_job();
        dl_update_timer();
        return;
    }
    dl_process_url(now_ms);
    if (dl.job) {
        int idx = dl_find(dl.job->song_id);
        if (idx >= 0 && dl.e[idx].state == NE_DL_ACTIVE) {
            unsigned g = dl.job->got;
            if (g != dl.e[idx].got) {
                dl.e[idx].got = g;
                dl_bump();
            }
            unsigned t = dl.job->total;
            if (t && dl.e[idx].total != t) {
                dl.e[idx].total = t;
                dl.e[idx].size = t;
                dl_bump();
            }
        }
        if (dl.job->done) dl_complete_job();
    }
    dl_maybe_start(now_ms);
    if (dl.save_dirty && (!dl.save_retry_at || (int)(now_ms - dl.save_retry_at) >= 0)) {
        if (dl_save() != 0)
            dl.save_retry_at = now_ms + 5000;
        else
            dl.save_retry_at = 0;
    }
    dl_update_timer();
}

static int dl_timer_cb(const void *unused) {
    (void)unused;
    dl.timer = 0;
    dl.timer_ms = 0;
    ne_dl_step((unsigned)time_now_ms());
    return RET_OK;
}

int ne_dl_add(const ne_row_t *rows, int n) {
    if (!rows || n <= 0) return 0;
    if (!m1_card_mounted()) return -1;
    dl_load();
    if (!dl.loaded) return -2;
    if (!dl.e) {
        dl.e = (dl_ent_t *)calloc(NE_DL_MAX, sizeof *dl.e);
        if (!dl.e) return -2;
    }
    int added = 0;
    for (int i = 0; i < n && dl.n < NE_DL_MAX; ++i) {
        const ne_row_t *r = &rows[i];
        if (r->kind != NE_ROW_SONG && r->kind != NE_ROW_PROGRAM) continue;
        if (!dl_id_ok(r->id)) continue;
        int existing = dl_find(r->id);
        if (existing >= 0) {
            if (dl.e[existing].state == NE_DL_CANCELLING) {
                dl_ent_t *e = &dl.e[existing];
                memset(e, 0, sizeof *e);
                dl_copy(e->song_id, sizeof e->song_id, r->id);
                dl_copy(e->title, sizeof e->title, r->title[0] ? r->title : r->id);
                dl_copy(e->sub, sizeof e->sub, r->sub);
                dl_copy(e->album, sizeof e->album, r->album);
                dl_copy(e->art, sizeof e->art, r->art);
                e->dur = r->duration_ms;
                e->state = NE_DL_QUEUED;
                dl_struct_bump();
                ++added;
            }
            continue;
        }
        if (ne_cache_lookup(r->id, (ne_cache_ent_t *)0)) continue;
        dl_ent_t *e = &dl.e[dl.n++];
        memset(e, 0, sizeof *e);
        dl_copy(e->song_id, sizeof e->song_id, r->id);
        dl_copy(e->title, sizeof e->title, r->title[0] ? r->title : r->id);
        dl_copy(e->sub, sizeof e->sub, r->sub);
        dl_copy(e->album, sizeof e->album, r->album);
        dl_copy(e->art, sizeof e->art, r->art);
        e->dur = r->duration_ms;
        e->state = NE_DL_QUEUED;
        dl_struct_bump();
        ++added;
    }
    if (added) {
        dl.retry_at = 0;
        dl_save();
        dl_bump();
        dl_update_timer();
    }
    return added;
}

int ne_dl_pause(const char *song_id) {
    dl_load();
    int i = dl_find(song_id);
    if (i < 0) return 0;
    dl_ent_t *e = &dl.e[i];
    if (e->state == NE_DL_QUEUED) {
        e->state = NE_DL_PAUSED;
        e->error = 0;
        dl_save();
        dl_bump();
        dl_update_timer();
        return 1;
    }
    if (e->state == NE_DL_ACTIVE) {
        if (dl.job && dl_same(dl.job->song_id, song_id)) {
            dl.job->pause = 1;
        } else if (dl.req_busy && dl_same(dl.req_id, song_id)) {
            ne_api_drop(NE_KIND_DL_URLS, dl.req_gen);
            dl.req_busy = 0;
            dl.req_gen = 0;
        }
        e->state = NE_DL_PAUSED;
        e->error = 0;
        dl_save();
        dl_bump();
        dl_update_timer();
        return 1;
    }
    return 0;
}

int ne_dl_resume(const char *song_id) {
    dl_load();
    int i = dl_find(song_id);
    if (i < 0) return 0;
    dl_ent_t *e = &dl.e[i];
    if (e->state != NE_DL_PAUSED && e->state != NE_DL_FAILED) return 0;
    e->state = NE_DL_QUEUED;
    e->error = 0;
    dl_save();
    dl_bump();
    dl_update_timer();
    return 1;
}

int ne_dl_cancel(const char *song_id) {
    dl_load();
    int i = dl_find(song_id);
    if (i < 0 || !dl_public(i)) return 0;
    dl_ent_t *e = &dl.e[i];
    char part[NE_AUDIO_PATH + 32], etag[NE_AUDIO_PATH + 40];
    dl_part_path(e->song_id, part, sizeof part);
    dl_etag_path(e->song_id, etag, sizeof etag);
    if (e->state == NE_DL_ACTIVE && dl.job && dl_same(dl.job->song_id, song_id)) {
        dl.job->cancel = 1;
        e->state = NE_DL_CANCELLING;
        dl_struct_bump();
        dl_save();
        dl_bump();
        dl_update_timer();
        return 1;
    }
    if (e->state == NE_DL_ACTIVE && dl.req_busy && dl_same(dl.req_id, song_id)) {
        ne_api_drop(NE_KIND_DL_URLS, dl.req_gen);
        dl.req_busy = 0;
        dl.req_gen = 0;
    }
    unsigned psz = dl_file_size(part);
    dl_unlink(part);
    dl_unlink(etag);
    dl_remove_entry(i);
    if (psz) ne_cache_reserve_sub(psz);
    dl_recalc_reserved();
    dl_save();
    dl_bump();
    dl_update_timer();
    return 1;
}

int ne_dl_state(const char *song_id) {
    dl_load();
    int i = dl_find(song_id);
    return dl_public(i) ? dl.e[i].state : 0;
}

int ne_dl_error(const char *song_id) {
    dl_load();
    int i = dl_find(song_id);
    return dl_public(i) ? dl.e[i].error : 0;
}

int ne_dl_progress(const char *song_id, unsigned *got, unsigned *total) {
    dl_load();
    int i = dl_find(song_id);
    if (!dl_public(i)) return 0;
    dl_ent_t *e = &dl.e[i];
    if (dl.job && dl_same(dl.job->song_id, song_id)) {
        if (got) *got = dl.job->got;
        if (total) *total = dl.e[i].total ? dl.e[i].total : dl.job->total;
        return 1;
    }
    if (got) *got = e->got;
    if (total) *total = e->total ? e->total : e->size;
    return 1;
}

int ne_dl_rows(ne_rows_t *out) {
    if (!out) return 0;
    out->v = (ne_row_t *)0;
    out->n = 0;
    out->truncated = 0;
    out->more = 0;
    out->raw_n = 0;
    dl_load();
    int count = ne_dl_count();
    if (count <= 0) return 0;
    out->v = (ne_row_t *)calloc((unsigned)count, sizeof *out->v);
    if (!out->v) return 0;
    for (int i = 0; i < dl.n; ++i) {
        if (dl.e[i].state == NE_DL_CANCELLING) continue;
        ne_row_t *r = &out->v[out->n++];
        memset(r, 0, sizeof *r);
        r->kind = NE_ROW_SONG;
        dl_copy(r->id, sizeof r->id, dl.e[i].song_id);
        dl_copy(r->title, sizeof r->title, dl.e[i].title);
        dl_copy(r->sub, sizeof r->sub, dl.e[i].sub);
        dl_copy(r->album, sizeof r->album, dl.e[i].album);
        dl_copy(r->art, sizeof r->art, dl.e[i].art);
        r->duration_ms = dl.e[i].dur;
    }
    return out->n;
}

int ne_dl_count(void) {
    dl_load();
    int n = 0, queued = 0;
    for (int i = 0; i < dl.n; ++i) {
        if (dl.e[i].state != NE_DL_CANCELLING) ++n;
        if (dl.e[i].state == NE_DL_QUEUED) queued = 1;
    }
    if (queued && !dl.timer && !home_off()) dl_update_timer();
    return n;
}

unsigned ne_dl_version(void) { return dl.version; }

unsigned ne_dl_struct_version(void) { return dl.struct_version; }

void ne_dl_boot(void) {
    if (home_off()) return;
    dl_load();
    if (!dl.loaded) return;
    dl_bump();
    dl_update_timer();
}

void ne_dl_clear(void) {
    dl_load();
    if (!dl.loaded || !dl.e) return;
    if (dl.job) dl.job->cancel = 1;
    if (dl.req_busy) {
        ne_api_drop(NE_KIND_DL_URLS, dl.req_gen);
        dl.req_busy = 0;
        dl.req_gen = 0;
    }
    for (int i = 0; i < dl.n; ++i) {
        char part[NE_AUDIO_PATH + 32], etag[NE_AUDIO_PATH + 40];
        dl_part_path(dl.e[i].song_id, part, sizeof part);
        dl_etag_path(dl.e[i].song_id, etag, sizeof etag);
        dl_unlink(part);
        dl_unlink(etag);
    }
    if (dl.job) {
        int idx = dl_find(dl.job->song_id);
        for (int i = dl.n - 1; i >= 0; --i)
            if (i != idx) dl_remove_entry(i);
        dl.n = idx >= 0 ? 1 : 0;
        if (dl.n) dl.e[0].state = NE_DL_CANCELLING;
    } else {
        dl.n = 0;
    }
    dl_struct_bump();
    dl_recalc_reserved();
    dl_save();
    dl_bump();
    dl_update_timer();
}
