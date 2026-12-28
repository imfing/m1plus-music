/* NetEase Cloud Music API worker and session (patch/neapi.h, docs/modules/netease.md): one detached serial worker thread, an 8-slot job queue, the cookie jar
 * persisted on the card, and the async commands the pages poll with ne_api_take. The worker only calls libcurl through net_perform, pcjson/neparse helpers and
 * libc; it never touches widgets or stock UI functions. */
#include "offsets.inc"
#include "stock.h"
#include "common.h"
#include "home.h"
#include "curlopts.h"
#include "net.h"
#include "neparse.h"
#include "nequal.h"
#include "nelyric.h"
#include "nelist.h"
#include "neapi.h"

#define NE_COOKIE_MAX 2048
#define NE_JOBS 8
#define NE_RESULTS 8
#define NE_UA "NeteaseMusic 9.0.90/5038 (iPhone; iOS 16.2; zh_CN)"

typedef struct {
    int kind;
    unsigned gen;
    unsigned cancel_mark;
    int scope;
    int area, type;
    int initial;
    int level;
    int like;
    int offset;
    int nids;
    char id[512];
    char unikey[64];
    char ids[NE_BATCH][NE_ID];
} ne_job_t;

static struct {
    ne_job_t jobs[NE_JOBS];
    int head, tail;
    ne_result_t results[NE_RESULTS];
    int rhead, rtail;
    int running, active_kind;
    unsigned active_gen;
    volatile unsigned cancel_seq;
    unsigned auth_gen;
    unsigned login_gen;
    unsigned saved_at;
    int loaded, card_loaded, base_ready, net_ready;
    char jar[NE_COOKIE_MAX];
} ne __attribute__((section(".scratch")));
static unsigned ne_mu[8] __attribute__((section(".scratch"), aligned(8)));

static unsigned ne_strlen(const char *s) {
    unsigned n = 0;
    if (s)
        while (s[n]) ++n;
    return n;
}

static int ne_memcmp(const void *a, const void *b, unsigned n) {
    const unsigned char *x = (const unsigned char *)a, *y = (const unsigned char *)b;
    for (unsigned i = 0; i < n; ++i)
        if (x[i] != y[i]) return (int)x[i] - (int)y[i];
    return 0;
}

static void ne_copy(char *dst, unsigned cap, const char *src, unsigned len) {
    if (!cap) return;
    if (!src) len = 0;
    if (len >= cap) len = cap - 1;
    if (len) memcpy(dst, src, len);
    dst[len] = 0;
}

static void ne_append(char *out, unsigned cap, const char *s) {
    unsigned n = ne_strlen(out), l = ne_strlen(s);
    if (n + 1 >= cap) return;
    unsigned room = cap - 1 - n;
    if (l > room) l = room;
    if (l) memcpy(out + n, s, l);
    out[n + l] = 0;
}

static int ne_cookie_has(const char *jar, const char *key) {
    char tmp[8];
    const char *v = ne_cookie_value(jar, key, tmp, sizeof tmp);
    return v != (const char *)0 && tmp[0] != 0;
}

/* ---- cookie jar --------------------------------------------------------------------------------------------------- */

static int ne_rand(unsigned char *out, unsigned n) {
    int fd = open("/dev/urandom", O_RDONLY, 0);
    if (fd >= 0) {
        int r = read(fd, out, n);
        close(fd);
        if (r == (int)n) return 1;
    }
    static unsigned seed __attribute__((section(".scratch")));
    if (!seed) seed = (unsigned)time((long *)0) ^ 0x9e3779b9u;
    for (unsigned i = 0; i < n; ++i) {
        seed ^= seed << 13;
        seed ^= seed >> 17;
        seed ^= seed << 5;
        out[i] = (unsigned char)(seed >> 24);
    }
    return 0;
}

static void ne_hex(char *dst, const unsigned char *src, unsigned n) {
    static const char hex[] = "0123456789abcdef";
    for (unsigned i = 0; i < n; ++i) dst[2 * i] = hex[src[i] >> 4], dst[2 * i + 1] = hex[src[i] & 15];
    dst[2 * n] = 0;
}

static void ne_u2s(unsigned v, char *out, unsigned cap) {
    char tmp[16];
    int i = 0;
    if (!v) {
        ne_copy(out, cap, "0", 1);
        return;
    }
    while (v && i < (int)sizeof tmp) tmp[i++] = (char)('0' + v % 10), v /= 10;
    char rev[16];
    for (int j = 0; j < i; ++j) rev[j] = tmp[i - 1 - j];
    ne_copy(out, cap, rev, (unsigned)i);
}

/* The device cookies (plan verified list): random hex values generated once and kept in the jar. */
static void ne_build_base(char *out, unsigned cap) {
    unsigned char raw[80];
    char nuid[65], dev[53], wnm[7], nmtid[39];
    char ms[32], sec[16];
    ne_rand(raw, sizeof raw);
    ne_hex(nuid, raw, 32);
    ne_hex(dev, raw + 32, 26);
    ne_hex(wnm, raw + 58, 3);
    ne_hex(nmtid, raw + 61, 19);
    ne_u2s((unsigned)time((long *)0), sec, sizeof sec);
    ne_copy(ms, sizeof ms, sec, ne_strlen(sec));
    ne_append(ms, sizeof ms, "000");
    out[0] = 0;
    ne_append(out, cap, "__remember_me=true; ntes_kaola_ad=1; _ntes_nuid=");
    ne_append(out, cap, nuid);
    ne_append(out, cap, "; _ntes_nnid=");
    ne_append(out, cap, nuid);
    ne_append(out, cap, ",");
    ne_append(out, cap, ms);
    ne_append(out, cap, "; WNMCID=");
    ne_append(out, cap, wnm);
    ne_append(out, cap, ".");
    ne_append(out, cap, ms);
    ne_append(out, cap, ".01.0; WEVNSM=1.0.0; osver=Microsoft-Windows-10-Professional-build-19045-64bit; deviceId=");
    ne_append(out, cap, dev);
    ne_append(out, cap, "; os=pc; channel=netease; appver=3.1.17.204416; NMTID=00O");
    ne_append(out, cap, nmtid);
    ne_append(out, cap, ";");
}

static void ne_ensure_base(char *jar, unsigned cap);

static int ne_cookie_text_ok(const char *s, unsigned n) {
    for (unsigned i = 0; i < n; ++i) {
        unsigned char c = (unsigned char)s[i];
        if (c < 0x20 || c == 0x7f) return 0;
    }
    return 1;
}

static void ne_init_locked(void) {
    if (!ne.loaded) {
        ne.loaded = 1;
        if (!ne.auth_gen) ne.auth_gen = 1;
        ne.jar[0] = 0;
    }
    if (!ne.card_loaded && m1_card_mounted()) {
        int exists = access(NE_COOKIE_FILE, F_OK) == 0;
        unsigned n = 0;
        char *b = exists ? m1_read_file(NE_COOKIE_FILE, NE_COOKIE_MAX + 1, &n) : (char *)0;
        int transient = 0;
        if (exists && !b) {
            int fd = open(NE_COOKIE_FILE, O_RDONLY, 0);
            long sz = fd >= 0 ? lseek(fd, 0, 2) : -1;
            if (fd >= 0) close(fd);
            transient = sz > 0;
        }
        if (!transient) {
            ne.card_loaded = 1;
            if (b && n > 0 && n <= NE_COOKIE_MAX && ne_cookie_text_ok(b, n)) {
                ne_copy(ne.jar, sizeof ne.jar, b, n);
                ne.base_ready = 0;
            }
        }
        if (b) free(b);
    }
    if (!ne.base_ready) {
        if (!ne.jar[0])
            ne_build_base(ne.jar, sizeof ne.jar);
        else
            ne_ensure_base(ne.jar, sizeof ne.jar);
        ne.base_ready = 1;
    }
}

static void ne_cookie_snapshot(char *out, unsigned cap) {
    pthread_mutex_lock(ne_mu);
    ne_init_locked();
    ne_copy(out, cap, ne.jar, ne_strlen(ne.jar));
    pthread_mutex_unlock(ne_mu);
}

static void ne_cookie_header(const char *jar, char *out, unsigned cap) {
    ne_copy(out, cap, jar, ne_strlen(jar));
    if (!ne_cookie_has(out, "os")) ne_append(out, cap, "; os=pc");
    if (!ne_cookie_has(out, "appver")) ne_append(out, cap, "; appver=3.1.17.204416");
}

static int ne_save_jar_locked(const char *jar, int force) {
    if (!m1_card_mounted()) return -1; /* only a mounted card can persist the session */
    unsigned now = (unsigned)time((long *)0);
    if (!force && ne.saved_at && now >= ne.saved_at && now - ne.saved_at < 60) return 0;
    int rc = m1_card_write(CARD_DIR, NE_COOKIE_FILE, jar, ne_strlen(jar), (const void *)0, 0);
    if (rc >= 0) ne.saved_at = now;
    return rc < 0 ? -1 : 0;
}

static int ne_save_locked(int force) { return ne_save_jar_locked(ne.jar, force); }

/* Merge every KEY=VALUE pair of src into dst. Returns 1 when dst changed. */
static int ne_merge_jar(char *dst, unsigned cap, const char *src) {
    int changed = 0;
    unsigned n = ne_strlen(src), i = 0;
    char line[NE_COOKIE_MAX];
    while (i < n) {
        while (i < n && (src[i] == ';' || src[i] == ' ')) ++i;
        unsigned s = i;
        while (i < n && src[i] != ';') ++i;
        unsigned e = i;
        while (e > s && src[e - 1] == ' ') --e;
        if (e <= s || e - s >= sizeof line) continue;
        ne_copy(line, sizeof line, src + s, e - s);
        if (ne_cookie_merge(dst, cap, line)) changed = 1;
    }
    return changed;
}

/* Add any base cookie missing from jar (a loaded file from an older/manual jar gets the generated device cookies). */
static void ne_add_missing_cookies(char *jar, unsigned cap, const char *src) {
    unsigned n = ne_strlen(src), i = 0;
    while (i < n) {
        while (i < n && (src[i] == ';' || src[i] == ' ')) ++i;
        unsigned s = i;
        while (i < n && src[i] != ';') ++i;
        unsigned e = i;
        while (e > s && src[e - 1] == ' ') --e;
        if (e <= s) continue;
        unsigned eq = s;
        while (eq < e && src[eq] != '=') ++eq;
        if (eq >= e) continue;
        char key[48];
        unsigned kl = eq - s;
        if (kl >= sizeof key) continue;
        ne_copy(key, sizeof key, src + s, kl);
        if (ne_cookie_has(jar, key)) continue;
        if (jar[0]) ne_append(jar, cap, "; ");
        char seg[NE_COOKIE_MAX];
        ne_copy(seg, sizeof seg, src + s, e - s);
        ne_append(jar, cap, seg);
    }
}

static void ne_ensure_base(char *jar, unsigned cap) {
    char base[NE_COOKIE_MAX];
    ne_build_base(base, sizeof base);
    ne_add_missing_cookies(jar, cap, base);
}

static unsigned ne_cookie_hash(const char *jar, const char *key) {
    char v[NE_COOKIE_MAX];
    if (!ne_cookie_value(jar, key, v, sizeof v)) return 0;
    unsigned h = 2166136261u;
    for (unsigned i = 0; v[i]; ++i) h = (h ^ (unsigned char)v[i]) * 16777619u;
    return h ? h : 1;
}

static const char *const ne_whitelist[] = {"MUSIC_U",   "__csrf",    "MUSIC_A", "MUSIC_A_T",    "MUSIC_R_T",
                                           "MUSIC_R_U", "MUSIC_SNS", "NMTID",   (const char *)0};

/* Every whitelisted non-empty cookie in src must have been merged into dst with the same value. */
static int ne_whitelist_merged(const char *src, const char *dst) {
    for (int i = 0; ne_whitelist[i]; ++i) {
        unsigned h = ne_cookie_hash(src, ne_whitelist[i]);
        if (h && ne_cookie_hash(dst, ne_whitelist[i]) != h) return 0;
    }
    return 1;
}

static void ne_apply_fresh(const char *fresh) {
    if (!fresh || !fresh[0]) return;
    pthread_mutex_lock(ne_mu);
    ne_init_locked();
    unsigned old_u = ne_cookie_hash(ne.jar, "MUSIC_U");
    int changed = ne_merge_jar(ne.jar, sizeof ne.jar, fresh);
    if (changed) {
        unsigned new_u = ne_cookie_hash(ne.jar, "MUSIC_U");
        ne_save_locked(old_u != new_u);
    }
    pthread_mutex_unlock(ne_mu);
}

static int ne_is_login_key(const char *k, unsigned kl) {
    static const char *const keys[] = {"MUSIC_U",   "__csrf",    "MUSIC_A",   "MUSIC_A_T",
                                       "MUSIC_R_T", "MUSIC_R_U", "MUSIC_SNS", (const char *)0};
    for (int i = 0; keys[i]; ++i) {
        unsigned l = ne_strlen(keys[i]);
        if (l == kl && !ne_memcmp(k, keys[i], kl)) return 1;
    }
    return 0;
}

/* Copy jar without the login whitelist keys; keep base cookies. */
static void ne_strip_login(const char *in, char *out, unsigned cap) {
    out[0] = 0;
    unsigned n = ne_strlen(in), i = 0;
    while (i < n) {
        while (i < n && (in[i] == ';' || in[i] == ' ')) ++i;
        unsigned s = i;
        while (i < n && in[i] != ';') ++i;
        unsigned e = i;
        while (e > s && in[e - 1] == ' ') --e;
        if (e <= s) continue;
        unsigned eq = s;
        while (eq < e && in[eq] != '=') ++eq;
        unsigned ke = eq;
        while (ke > s && in[ke - 1] == ' ') --ke;
        if (eq < e && ne_is_login_key(in + s, ke - s)) continue;
        if (out[0]) ne_append(out, cap, "; ");
        char seg[NE_COOKIE_MAX];
        ne_copy(seg, sizeof seg, in + s, e - s);
        ne_append(out, cap, seg);
    }
    ne_ensure_base(out, cap);
}

/* Login key/poll requests omit the saved login cookies but keep the generated device cookies. */
static void ne_login_jar(char *out, unsigned cap) {
    char cur[NE_COOKIE_MAX];
    ne_cookie_snapshot(cur, sizeof cur);
    ne_strip_login(cur, out, cap);
}

/* ---- HTTP -------------------------------------------------------------------------------------------------------- */

typedef struct {
    char *buf;
    unsigned n, cap;
    int over;
} ne_buf_t;

typedef struct {
    char jar[NE_COOKIE_MAX];
    int changed;
} ne_hdr_t;

static unsigned ne_write_cb(char *data, unsigned size, unsigned nmemb, void *user) {
    ne_buf_t *b = (ne_buf_t *)user;
    unsigned long long total = (unsigned long long)size * nmemb;
    if (!b) return (unsigned)total;
    if (total > NE_JSON_MAX - b->n) {
        b->over = 1;
        return 0;
    }
    unsigned need = b->n + (unsigned)total;
    if (need > b->cap) {
        unsigned ncap = b->cap ? b->cap : 8192;
        while (ncap < need) ncap = ncap < NE_JSON_MAX / 2 ? ncap * 2 : NE_JSON_MAX;
        char *nb = (char *)calloc(ncap, 1);
        if (!nb) {
            b->over = 1;
            return 0;
        }
        if (b->n) memcpy(nb, b->buf, b->n);
        if (b->buf) free(b->buf);
        b->buf = nb;
        b->cap = ncap;
    }
    if (total) memcpy(b->buf + b->n, data, (unsigned)total);
    b->n = need;
    return (unsigned)total;
}

static unsigned ne_header_cb(char *data, unsigned size, unsigned nmemb, void *user) {
    ne_hdr_t *h = (ne_hdr_t *)user;
    unsigned long long total = (unsigned long long)size * nmemb;
    if (!h || !total) return (unsigned)total;
    char line[NE_COOKIE_MAX];
    unsigned n = total < sizeof(line) ? (unsigned)total : (unsigned)sizeof(line) - 1;
    memcpy(line, data, n);
    line[n] = 0;
    if (ne_cookie_merge(h->jar, sizeof h->jar, line)) h->changed = 1;
    return (unsigned)total;
}

typedef struct {
    unsigned mark;
} ne_cancel_t;

static int ne_xfer_cb(void *user, long long dltotal, long long dlnow, long long ultotal, long long ulnow) {
    ne_cancel_t *c = (ne_cancel_t *)user;
    return c && *(volatile unsigned *)&ne.cancel_seq != c->mark;
}

struct ne_slist {
    char *data;
    struct ne_slist *next;
};

static int ne_fetch(ne_job_t *job, const char *path, const char *form, const char *jar_override, int apply_fresh,
                    char *fresh_out, unsigned fresh_cap, char **out, unsigned *outlen) {
    char url[512];
    int ul = snprintf(url, sizeof url, "%s%s", NE_API_HOST, path);
    if (ul <= 0 || (unsigned)ul >= sizeof url) return NE_ERR;
    char jar[NE_COOKIE_MAX];
    if (jar_override)
        ne_copy(jar, sizeof jar, jar_override, ne_strlen(jar_override));
    else
        ne_cookie_snapshot(jar, sizeof jar);
    char cookie_line[NE_COOKIE_MAX + 32];
    ne_cookie_header(jar, cookie_line, sizeof cookie_line);
    char h_cookie[NE_COOKIE_MAX + 48];
    snprintf(h_cookie, sizeof h_cookie, "Cookie: %s", cookie_line);
    static char h_ct[] = "Content-Type: application/x-www-form-urlencoded";
    static char h_ua[] = "User-Agent: " NE_UA;
    static char h_ref[] = "Referer: https://music.163.com";
    struct ne_slist hd[4];
    hd[0].data = h_ct, hd[0].next = &hd[1];
    hd[1].data = h_ua, hd[1].next = &hd[2];
    hd[2].data = h_ref, hd[2].next = &hd[3];
    hd[3].data = h_cookie, hd[3].next = (struct ne_slist *)0;
    ne_buf_t buf;
    memset(&buf, 0, sizeof buf);
    ne_hdr_t hdr;
    memset(&hdr, 0, sizeof hdr);
    ne_cancel_t cancel;
    cancel.mark = job->cancel_mark;
    char err[160];
    memset(err, 0, sizeof err);
    net_req_t r;
    memset(&r, 0, sizeof r);
    r.url = url;
    r.write = ne_write_cb;
    r.wdata = &buf;
    r.header = ne_header_cb;
    r.hdata = &hdr;
    r.xfer = ne_xfer_cb;
    r.xdata = &cancel;
    r.err = err;
    r.headers = (void *)hd;
    r.flags = NET_FAIL | NET_HTTPS | NET_NODOWNGRADE | NET_NOFOLLOW;
    r.redirs = 0;
    r.connect_s = 10;
    r.total_s = job->kind == NE_KIND_SCROBBLE ? 8 : 25;
    r.post = form ? form : "";
    r.post_len = ne_strlen(r.post);
    int rc = net_perform(&r);
    if (rc != 0) {
        if (buf.buf) free(buf.buf);
        int t = net_tls(rc);
        return t == 1 ? NE_CERT : t == 2 ? NE_NOCERT : NE_ERR;
    }
    if (r.http != 200) {
        if (buf.buf) free(buf.buf);
        return NE_ERR;
    }
    if (fresh_out && fresh_cap) ne_copy(fresh_out, fresh_cap, hdr.jar, ne_strlen(hdr.jar));
    if (apply_fresh && job->cancel_mark == ne.cancel_seq) ne_apply_fresh(hdr.jar);
    *out = buf.buf;
    *outlen = buf.n;
    return NE_OK;
}

static int ne_form_add(char *out, unsigned cap, const char *key, const char *val, int *first) {
    unsigned n = ne_strlen(out);
    if (!*first) {
        if (n + 2 >= cap) return 0;
        out[n++] = '&', out[n] = 0;
    }
    unsigned kl = ne_strlen(key);
    if (n + kl + 2 >= cap) return 0;
    memcpy(out + n, key, kl), n += kl;
    out[n++] = '=', out[n] = 0;
    unsigned m = m1_urlenc(out, cap, n, val);
    if (!m && ne_strlen(val)) return 0;
    out[m] = 0;
    *first = 0;
    return 1;
}

static int ne_form_plain(char *out, unsigned cap, const char *text) {
    if (ne_strlen(text) + 1 > cap) return 0;
    ne_copy(out, cap, text, ne_strlen(text));
    return 1;
}

static int ne_build_c_form(const char (*ids)[NE_ID], int n, char *form, unsigned fcap) {
    char json[NE_BATCH * (NE_ID + 12) + 16];
    json[0] = 0;
    ne_append(json, sizeof json, "[");
    for (int i = 0; i < n; ++i) {
        if (i) ne_append(json, sizeof json, ",");
        ne_append(json, sizeof json, "{\"id\":");
        ne_append(json, sizeof json, ids[i]);
        ne_append(json, sizeof json, "}");
    }
    ne_append(json, sizeof json, "]");
    char enc[NE_BATCH * (NE_ID + 12) * 3 + 16];
    unsigned m = m1_urlenc(enc, sizeof enc, 0, json);
    if (!m && json[0]) return 0;
    enc[m] = 0;
    form[0] = 0;
    ne_append(form, fcap, "c=");
    ne_append(form, fcap, enc);
    return ne_strlen(form) + 1 <= fcap;
}

static int ne_same(const char *a, const char *b) {
    unsigned i = 0;
    if (!a || !b) return 0;
    while (a[i] && a[i] == b[i]) ++i;
    return a[i] == b[i];
}

static int ne_id_ok(const char *s, unsigned max) {
    if (!s || !s[0]) return 0;
    for (unsigned i = 0; s[i]; ++i) {
        unsigned char c = (unsigned char)s[i];
        if (i + 1 >= max) return 0;
        if (!((c >= '0' && c <= '9') || (c >= 'a' && c <= 'z') || (c >= 'A' && c <= 'Z') || c == '_' || c == '-'))
            return 0;
    }
    return 1;
}

static int ne_text_ok(const char *s, unsigned max) {
    if (!s || !s[0]) return 0;
    for (unsigned i = 0; s[i]; ++i) {
        unsigned char c = (unsigned char)s[i];
        if (i + 1 >= max || c < 0x20 || c == 0x7f) return 0;
    }
    return 1;
}

static int ne_id_list_ok(const char *s) {
    if (!s || !s[0]) return 0;
    int n = 0;
    unsigned total = 0;
    for (const char *p = s; *p;) {
        char id[NE_ID];
        unsigned k = 0;
        while (*p && *p != ',') {
            if (k + 1 >= sizeof id || ++total >= 512) return 0;
            id[k++] = *p++;
        }
        id[k] = 0;
        if (!ne_id_ok(id, NE_ID)) return 0;
        if (++n > NE_BATCH) return 0;
        if (*p == ',') {
            ++p;
            if (!*p || ++total >= 512) return 0;
        }
    }
    return n > 0;
}

static int ne_rows_id_ok(int scope, const char *id) {
    switch (scope) {
    case NE_SCOPE_SEARCH:
    case NE_SCOPE_SEARCH_PLAYLISTS:
    case NE_SCOPE_SEARCH_ALBUMS:
    case NE_SCOPE_SEARCH_ARTISTS:
        return ne_text_ok(id, 256);
    case NE_SCOPE_SONG_DETAILS:
        return ne_id_list_ok(id);
    case NE_SCOPE_PLAYLISTS:
    case NE_SCOPE_PLAYLIST_TRACKS:
    case NE_SCOPE_ALBUM_TRACKS:
    case NE_SCOPE_DJ_PROGRAMS:
    case NE_SCOPE_ARTIST_SONGS:
    case NE_SCOPE_ARTIST_ALBUMS:
        return ne_id_ok(id, NE_ID);
    case NE_SCOPE_PERSONALIZED:
    case NE_SCOPE_RECOMMEND:
    case NE_SCOPE_RECENT:
    case NE_SCOPE_ALBUMS:
    case NE_SCOPE_DJ_SUB:
    case NE_SCOPE_DJ_HOT:
    case NE_SCOPE_TOPLIST:
    case NE_SCOPE_ARTISTS:
        return 1;
    default:
        return 0;
    }
}

static int ne_biz_error(int biz) {
    if (biz == 301) return NE_AUTH;
    if (biz == -462 || biz == 8821 || biz == 8810) return NE_BLOCKED;
    return NE_ERR;
}

/* ---- row scopes -------------------------------------------------------------------------------------------------- */

static int ne_refill_playlist(ne_job_t *job, const char *body, unsigned len, ne_result_t *res) {
    char (*ids)[NE_ID] = (char (*)[NE_ID])calloc(NE_LIST_MAX, NE_ID);
    if (!ids) return NE_ERR;
    int ic = 0;
    if (!ne_parse_ids(body, len, ids, NE_LIST_MAX, &ic) || ic <= 0) {
        free(ids);
        return NE_OK;
    }
    ne_row_t *fin = (ne_row_t *)calloc((unsigned)ic, sizeof *fin);
    char (*missing)[NE_ID] = (char (*)[NE_ID])calloc(NE_LIST_MAX, NE_ID);
    int *mpos = (int *)calloc((unsigned)ic, sizeof *mpos);
    if (!fin || !missing || !mpos) {
        if (fin) free(fin);
        if (missing) free(missing);
        if (mpos) free(mpos);
        free(ids);
        return NE_ERR;
    }
    int nmiss = 0;
    for (int i = 0; i < ic; ++i) {
        int found = -1;
        for (int k = 0; k < res->rows.n; ++k)
            if (ne_same(res->rows.v[k].id, ids[i])) {
                found = k;
                break;
            }
        if (found >= 0)
            fin[i] = res->rows.v[found];
        else {
            ne_copy(missing[nmiss], NE_ID, ids[i], ne_strlen(ids[i]));
            mpos[nmiss++] = i;
        }
    }
    int err = NE_OK;
    for (int start = 0; start < nmiss && err == NE_OK; start += NE_BATCH) {
        int nb = nmiss - start < NE_BATCH ? nmiss - start : NE_BATCH;
        char form[8192];
        if (!ne_build_c_form((const char (*)[NE_ID])(missing + start), nb, form, sizeof form)) {
            err = NE_ERR;
            break;
        }
        char *db = (char *)0;
        unsigned dl = 0;
        err = ne_fetch(job, "/api/v3/song/detail", form, (const char *)0, 1, (char *)0, 0, &db, &dl);
        if (err != NE_OK) break;
        int biz = ne_parse_login_code(db, dl);
        if (biz != -1 && biz != 200) {
            err = ne_biz_error(biz);
            free(db);
            break;
        }
        ne_rows_t dr;
        memset(&dr, 0, sizeof dr);
        if (!ne_parse_rows(NE_SCOPE_SONG_DETAILS, db, dl, &dr)) {
            free(db);
            err = NE_ERR;
            break;
        }
        for (int j = 0; j < nb; ++j) {
            for (int k = 0; k < dr.n; ++k)
                if (ne_same(dr.v[k].id, missing[start + j])) {
                    fin[mpos[start + j]] = dr.v[k];
                    break;
                }
        }
        ne_rows_free(&dr);
        free(db);
    }
    if (err == NE_OK) {
        int outn = 0;
        for (int i = 0; i < ic; ++i)
            if (fin[i].id[0]) fin[outn++] = fin[i];
        if (res->rows.v) free(res->rows.v);
        res->rows.v = fin;
        res->rows.n = outn;
        fin = (ne_row_t *)0;
    }
    if (fin) free(fin);
    free(ids);
    free(missing);
    free(mpos);
    return err;
}

static int ne_rows_page_limit(int scope) {
    return scope == NE_SCOPE_DJ_HOT || scope == NE_SCOPE_ARTISTS || scope == NE_SCOPE_ARTIST_ALBUMS ? 30 : 50;
}

static int ne_scope_known(int scope) { return scope >= NE_SCOPE_PERSONALIZED && scope <= NE_SCOPE_SEARCH_ARTISTS; }

static const char *ne_search_type(int scope) {
    if (scope == NE_SCOPE_SEARCH_PLAYLISTS) return "1000";
    if (scope == NE_SCOPE_SEARCH_ALBUMS) return "10";
    if (scope == NE_SCOPE_SEARCH_ARTISTS) return "100";
    return "1";
}

static int ne_artist_area_ok(int area) {
    return area == -1 || area == 0 || area == 7 || area == 8 || area == 16 || area == 96;
}

static int ne_artist_type_ok(int type) { return type == -1 || type == 1 || type == 2 || type == 3; }

static int ne_artist_initial_ok(int initial) {
    return initial == -1 || initial == 0 || (initial >= 65 && initial <= 90);
}

static int ne_id_path(char *path, unsigned cap, const char *prefix, const char *id) {
    char enc[160];
    unsigned el = m1_urlenc(enc, sizeof enc, 0, id);
    if ((!el && id[0]) || el >= sizeof enc - 16) return 0;
    enc[el] = 0;
    int n = snprintf(path, cap, "%s%s", prefix, enc);
    return n > 0 && (unsigned)n < cap;
}

static int ne_rows_form_page(char *form, unsigned cap, int scope, int offset, int *first) {
    char num[16];
    int limit = ne_rows_page_limit(scope);
    ne_u2s((unsigned)limit, num, sizeof num);
    if (!ne_form_add(form, cap, "limit", num, first)) return 0;
    ne_u2s((unsigned)offset, num, sizeof num);
    return ne_form_add(form, cap, "offset", num, first);
}

static int ne_rows_request(ne_job_t *job, ne_result_t *res) {
    char path[512], form[8192];
    const char *id = job->id;
    if (ne_scope_paged(job->scope) && (job->offset < 0 || job->offset > NE_LIST_MAX * 1000)) return NE_ERR;
    switch (job->scope) {
    case NE_SCOPE_PERSONALIZED:
        ne_copy(path, sizeof path, "/api/personalized/playlist", ne_strlen("/api/personalized/playlist"));
        ne_copy(form, sizeof form, "limit=30&total=true&n=1000", ne_strlen("limit=30&total=true&n=1000"));
        break;
    case NE_SCOPE_RECOMMEND:
        ne_copy(path, sizeof path, "/api/v3/discovery/recommend/songs", ne_strlen("/api/v3/discovery/recommend/songs"));
        form[0] = 0;
        break;
    case NE_SCOPE_PLAYLISTS: {
        ne_copy(path, sizeof path, "/api/user/playlist", ne_strlen("/api/user/playlist"));
        int first = 1;
        form[0] = 0;
        if (!ne_form_add(form, sizeof form, "uid", id, &first) ||
            !ne_rows_form_page(form, sizeof form, job->scope, job->offset, &first))
            return NE_ERR;
        break;
    }
    case NE_SCOPE_PLAYLIST_TRACKS: {
        ne_copy(path, sizeof path, "/api/v6/playlist/detail", ne_strlen("/api/v6/playlist/detail"));
        int first = 1;
        form[0] = 0;
        if (!ne_form_add(form, sizeof form, "id", id, &first) ||
            !ne_form_plain(form + ne_strlen(form), sizeof form - ne_strlen(form), "&n=1000"))
            return NE_ERR;
        break;
    }
    case NE_SCOPE_RECENT:
        ne_copy(path, sizeof path, "/api/play-record/song/list", ne_strlen("/api/play-record/song/list"));
        ne_copy(form, sizeof form, "limit=1000", ne_strlen("limit=1000"));
        break;
    case NE_SCOPE_ALBUMS: {
        ne_copy(path, sizeof path, "/api/album/sublist", ne_strlen("/api/album/sublist"));
        int first = 1;
        form[0] = 0;
        if (!ne_rows_form_page(form, sizeof form, job->scope, job->offset, &first)) return NE_ERR;
        break;
    }
    case NE_SCOPE_ALBUM_TRACKS: {
        char enc[160];
        unsigned el = m1_urlenc(enc, sizeof enc, 0, id);
        if ((!el && id[0]) || el >= sizeof enc - 16) return NE_ERR;
        enc[el] = 0;
        int n = snprintf(path, sizeof path, "/api/v1/album/%s", enc);
        if (n <= 0 || (unsigned)n >= sizeof path) return NE_ERR;
        form[0] = 0;
        break;
    }
    case NE_SCOPE_DJ_SUB: {
        ne_copy(path, sizeof path, "/api/djradio/get/subed", ne_strlen("/api/djradio/get/subed"));
        int first = 1;
        form[0] = 0;
        if (!ne_rows_form_page(form, sizeof form, job->scope, job->offset, &first)) return NE_ERR;
        break;
    }
    case NE_SCOPE_DJ_HOT: {
        ne_copy(path, sizeof path, "/api/djradio/hot/v1", ne_strlen("/api/djradio/hot/v1"));
        int first = 1;
        form[0] = 0;
        if (!ne_rows_form_page(form, sizeof form, job->scope, job->offset, &first)) return NE_ERR;
        break;
    }
    case NE_SCOPE_DJ_PROGRAMS: {
        ne_copy(path, sizeof path, "/api/dj/program/byradio", ne_strlen("/api/dj/program/byradio"));
        int first = 1;
        form[0] = 0;
        if (!ne_form_add(form, sizeof form, "radioId", id, &first) ||
            !ne_rows_form_page(form, sizeof form, job->scope, job->offset, &first))
            return NE_ERR;
        break;
    }
    case NE_SCOPE_SONG_DETAILS: {
        char ids[NE_BATCH][NE_ID];
        int n = 0;
        unsigned i = 0, il = ne_strlen(id);
        while (i < il && n < NE_BATCH) {
            unsigned st = i;
            while (i < il && id[i] != ',') ++i;
            if (i > st) {
                ne_copy(ids[n], NE_ID, id + st, i - st);
                ++n;
            }
            if (i < il && id[i] == ',') ++i;
        }
        if (!n || !ne_build_c_form((const char (*)[NE_ID])ids, n, form, sizeof form)) return NE_ERR;
        ne_copy(path, sizeof path, "/api/v3/song/detail", ne_strlen("/api/v3/song/detail"));
        break;
    }
    case NE_SCOPE_TOPLIST:
        ne_copy(path, sizeof path, "/api/toplist", ne_strlen("/api/toplist"));
        form[0] = 0;
        break;
    case NE_SCOPE_ARTISTS: {
        if (!ne_artist_area_ok(job->area) || !ne_artist_type_ok(job->type) || !ne_artist_initial_ok(job->initial))
            return NE_ERR;
        ne_copy(path, sizeof path, "/api/v1/artist/list", ne_strlen("/api/v1/artist/list"));
        int n = snprintf(form, sizeof form, "type=%d&area=%d&initial=%d&limit=%d&offset=%d", job->type, job->area,
                         job->initial, ne_rows_page_limit(job->scope), job->offset);
        if (n <= 0 || (unsigned)n >= sizeof form) return NE_ERR;
        break;
    }
    case NE_SCOPE_ARTIST_SONGS:
        if (!ne_id_path(path, sizeof path, "/api/artist/", id)) return NE_ERR;
        form[0] = 0;
        break;
    case NE_SCOPE_ARTIST_ALBUMS: {
        if (!ne_id_path(path, sizeof path, "/api/artist/albums/", id)) return NE_ERR;
        int first = 1;
        form[0] = 0;
        if (!ne_rows_form_page(form, sizeof form, job->scope, job->offset, &first)) return NE_ERR;
        break;
    }
    case NE_SCOPE_SEARCH:
    case NE_SCOPE_SEARCH_PLAYLISTS:
    case NE_SCOPE_SEARCH_ALBUMS:
    case NE_SCOPE_SEARCH_ARTISTS: {
        ne_copy(path, sizeof path, "/api/search/get", ne_strlen("/api/search/get"));
        int first = 1;
        form[0] = 0;
        if (!ne_form_add(form, sizeof form, "s", id, &first) ||
            !ne_form_add(form, sizeof form, "type", ne_search_type(job->scope), &first) ||
            !ne_rows_form_page(form, sizeof form, job->scope, job->offset, &first))
            return NE_ERR;
        break;
    }
    default:
        return NE_ERR;
    }
    char *body = (char *)0;
    unsigned len = 0;
    int e = ne_fetch(job, path, form, (const char *)0, 1, (char *)0, 0, &body, &len);
    if (e != NE_OK) return e;
    int biz = ne_parse_login_code(body, len);
    if (biz != -1 && biz != 200) {
        free(body);
        return ne_biz_error(biz);
    }
    const char *uid = job->scope == NE_SCOPE_PLAYLISTS ? job->id : (const char *)0;
    if (!ne_parse_rows_uid(job->scope, body, len, &res->rows, uid)) {
        free(body);
        return NE_ERR;
    }
    if (job->scope == NE_SCOPE_PLAYLIST_TRACKS) {
        e = ne_refill_playlist(job, body, len, res);
        if (e != NE_OK) {
            free(body);
            ne_rows_free(&res->rows);
            return e;
        }
    }
    if (ne_scope_paged(job->scope)) {
        int limit = ne_rows_page_limit(job->scope);
        int more = res->rows.more;
        if (more < 0) more = res->rows.raw_n >= limit;
        if (res->rows.raw_n <= 0) more = 0;
        res->rows.more = more ? 1 : 0;
        int advance = res->rows.raw_n;
        if (job->scope == NE_SCOPE_PLAYLISTS && job->offset == 0 && res->rows.v && res->rows.n > 0 &&
            (res->rows.v[0].flags & NE_ROW_LIKED) && advance > 1)
            --advance;
        res->next_offset = job->offset + advance;
    } else {
        res->rows.more = 0;
        res->rows.raw_n = 0;
        res->next_offset = 0;
    }
    free(body);
    return NE_OK;
}

/* ---- commands ---------------------------------------------------------------------------------------------------- */

static int ne_run_key(ne_job_t *job, ne_result_t *res) {
    char *body = (char *)0;
    unsigned len = 0;
    char jar[NE_COOKIE_MAX];
    ne_login_jar(jar, sizeof jar);
    int e = ne_fetch(job, "/api/login/qrcode/unikey", "type=3", jar, 1, (char *)0, 0, &body, &len);
    if (e != NE_OK) return e;
    int biz = ne_parse_login_code(body, len);
    res->login_code = biz;
    if (biz == -462 || biz == 8821 || biz == 8810) {
        free(body);
        return NE_BLOCKED;
    }
    if (biz != 200 || !ne_parse_qr_key(body, len, res->unikey, sizeof res->unikey)) {
        free(body);
        return NE_ERR;
    }
    free(body);
    return NE_OK;
}

static int ne_run_poll(ne_job_t *job, ne_result_t *res) {
    char form[256];
    int first = 1;
    form[0] = 0;
    char jar[NE_COOKIE_MAX];
    pthread_mutex_lock(ne_mu);
    int current = job->gen == ne.login_gen;
    pthread_mutex_unlock(ne_mu);
    if (!current) return NE_ERR;
    ne_login_jar(jar, sizeof jar);
    if (!ne_form_add(form, sizeof form, "key", job->unikey, &first) ||
        !ne_form_plain(form + ne_strlen(form), sizeof form - ne_strlen(form), "&type=3"))
        return NE_ERR;
    char fresh[NE_COOKIE_MAX];
    fresh[0] = 0;
    char *body = (char *)0;
    unsigned len = 0;
    int e = ne_fetch(job, "/api/login/qrcode/client/login", form, jar, 0, fresh, sizeof fresh, &body, &len);
    if (e != NE_OK) return e;
    int biz = ne_parse_login_code(body, len);
    free(body);
    res->login_code = biz;
    if (biz == 803) {
        char v[16];
        const char *got = ne_cookie_value(fresh, "MUSIC_U", v, sizeof v);
        if (!got || !v[0]) return NE_ERR;
        char cand[NE_COOKIE_MAX];
        pthread_mutex_lock(ne_mu);
        ne_init_locked();
        if (job->gen != ne.login_gen || job->cancel_mark != ne.cancel_seq) {
            pthread_mutex_unlock(ne_mu);
            return NE_ERR;
        }
        ne_strip_login(ne.jar, cand, sizeof cand);
        ne_merge_jar(cand, sizeof cand, fresh);
        if (!ne_cookie_hash(cand, "MUSIC_U") || !ne_whitelist_merged(fresh, cand)) {
            pthread_mutex_unlock(ne_mu);
            return NE_ERR;
        }
        int saved = ne_save_jar_locked(cand, 1);
        if (saved >= 0) {
            ne_copy(ne.jar, sizeof ne.jar, cand, ne_strlen(cand));
            ne.auth_gen++;
        }
        pthread_mutex_unlock(ne_mu);
        return saved < 0 ? NE_ERR : NE_OK;
    }
    if (fresh[0] && job->cancel_mark == ne.cancel_seq) ne_apply_fresh(fresh);
    if (biz == 801 || biz == 802 || biz == 800) return NE_OK;
    if (biz == 301) return NE_AUTH;
    if (biz == -462 || biz == 8821 || biz == 8810) return NE_BLOCKED;
    return NE_ERR;
}

static int ne_run_account(ne_job_t *job, ne_result_t *res) {
    char *body = (char *)0;
    unsigned len = 0;
    int e = ne_fetch(job, "/api/nuser/account/get", "", (const char *)0, 1, (char *)0, 0, &body, &len);
    if (e != NE_OK) return e;
    int biz = ne_parse_login_code(body, len);
    if (biz != -1 && biz != 200) {
        free(body);
        return ne_biz_error(biz);
    }
    int ok = ne_parse_account(body, len, res->uid, sizeof res->uid, res->nick, sizeof res->nick, &res->vip);
    free(body);
    if (!ok) return biz == 200 ? NE_AUTH : NE_ERR;
    if (job->cancel_mark == ne.cancel_seq) ne_list_owner_set(res->uid);
    return NE_OK;
}

static int ne_run_import(ne_job_t *job, ne_result_t *res) {
    unsigned fn = 0;
    char *txt = m1_read_file(NE_COOKIE_IMPORT, 16385, &fn);
    if (!txt || !fn) {
        if (txt) free(txt);
        return NE_ERR;
    }
    if (fn > 16384) {
        free(txt);
        return NE_ERR;
    }
    char imp[NE_COOKIE_MAX];
    int ip = ne_cookie_parse_import(txt, fn, imp, sizeof imp);
    free(txt);
    if (ip <= 0) return NE_ERR;
    char current[NE_COOKIE_MAX];
    ne_cookie_snapshot(current, sizeof current);
    char cand[NE_COOKIE_MAX];
    ne_strip_login(current, cand, sizeof cand);
    ne_merge_jar(cand, sizeof cand, imp);
    if (!ne_whitelist_merged(imp, cand)) return NE_ERR;
    char *body = (char *)0;
    unsigned len = 0;
    int e = ne_fetch(job, "/api/nuser/account/get", "", cand, 0, (char *)0, 0, &body, &len);
    if (e != NE_OK) return e;
    int biz = ne_parse_login_code(body, len);
    if (biz != -1 && biz != 200) {
        free(body);
        return ne_biz_error(biz);
    }
    int ok = ne_parse_account(body, len, res->uid, sizeof res->uid, res->nick, sizeof res->nick, &res->vip);
    free(body);
    if (!ok) return biz == 200 ? NE_AUTH : NE_ERR;
    pthread_mutex_lock(ne_mu);
    if (job->cancel_mark != ne.cancel_seq) {
        pthread_mutex_unlock(ne_mu);
        return NE_ERR;
    }
    ne_init_locked();
    int saved = ne_save_jar_locked(cand, 1);
    if (saved >= 0) {
        ne_copy(ne.jar, sizeof ne.jar, cand, ne_strlen(cand));
        ne.auth_gen++;
    }
    pthread_mutex_unlock(ne_mu);
    if (saved < 0) return NE_ERR;
    unlink(NE_COOKIE_IMPORT);
    ne_list_owner_set(res->uid);
    return NE_OK;
}

static int ne_run_logout(ne_job_t *job, ne_result_t *res) {
    (void)res;
    char *body = (char *)0;
    unsigned len = 0;
    int e = ne_fetch(job, "/api/logout", "", (const char *)0, 0, (char *)0, 0, &body, &len);
    if (body) free(body);
    (void)e;
    if (!m1_card_mounted()) return NE_ERR;
    if (access(NE_COOKIE_FILE, F_OK) == 0 && unlink(NE_COOKIE_FILE) != 0) return NE_ERR;
    if (access(NE_COOKIE_FILE ".tmp", F_OK) == 0 && unlink(NE_COOKIE_FILE ".tmp") != 0) return NE_ERR;
    pthread_mutex_lock(ne_mu);
    ne_init_locked();
    ne_build_base(ne.jar, sizeof ne.jar);
    ne.auth_gen++;
    ne.saved_at = 0;
    ne.base_ready = 1;
    pthread_mutex_unlock(ne_mu);
    ne_list_clear();
    return NE_OK;
}

static int ne_run_urls(ne_job_t *job, ne_result_t *res) {
    if (job->nids <= 0 || job->nids > NE_BATCH) return NE_ERR;
    char idlist[NE_BATCH * (NE_ID + 2) + 8];
    idlist[0] = 0;
    ne_append(idlist, sizeof idlist, "[");
    for (int i = 0; i < job->nids; ++i) {
        if (i) ne_append(idlist, sizeof idlist, ",");
        ne_append(idlist, sizeof idlist, job->ids[i]);
    }
    ne_append(idlist, sizeof idlist, "]");
    char enc[NE_BATCH * (NE_ID + 2) * 3 + 32];
    unsigned m = m1_urlenc(enc, sizeof enc, 0, idlist);
    if (!m || m >= sizeof enc) return NE_ERR;
    enc[m] = 0;
    char form[4096];
    int first = 0;
    if (!ne_form_plain(form, sizeof form, "ids=")) return NE_ERR;
    ne_append(form, sizeof form, enc);
    if (ne_strlen(form) != 4 + ne_strlen(enc)) return NE_ERR;
    if (!ne_form_add(form, sizeof form, "level", ne_quality_level(job->level), &first)) return NE_ERR;
    if (!ne_form_add(form, sizeof form, "encodeType", "flac", &first)) return NE_ERR;
    char *body = (char *)0;
    unsigned len = 0;
    int e = ne_fetch(job, "/api/song/enhance/player/url/v1", form, (const char *)0, 1, (char *)0, 0, &body, &len);
    if (e != NE_OK) return e;
    int biz = ne_parse_login_code(body, len);
    if (biz != -1 && biz != 200) {
        free(body);
        return ne_biz_error(biz);
    }
    ne_url_t *raw = (ne_url_t *)calloc((unsigned)job->nids, sizeof *raw);
    ne_url_t *out = (ne_url_t *)calloc((unsigned)job->nids, sizeof *out);
    if (!raw || !out) {
        if (raw) free(raw);
        if (out) free(out);
        free(body);
        return NE_ERR;
    }
    int cnt = ne_parse_urls(body, len, raw, job->nids);
    free(body);
    if (cnt < 0) {
        free(raw);
        free(out);
        return NE_ERR;
    }
    for (int i = 0; i < job->nids; ++i) {
        ne_copy(out[i].id, sizeof out[i].id, job->ids[i], ne_strlen(job->ids[i]));
        for (int k = 0; k < cnt; ++k)
            if (ne_same(raw[k].id, job->ids[i])) {
                out[i] = raw[k];
                break;
            }
    }
    free(raw);
    res->urls = out;
    res->nurls = job->nids;
    return NE_OK;
}

static int ne_run_album_sub(ne_job_t *job, ne_result_t *res) {
    (void)res;
    char form[128];
    int first = 1;
    form[0] = 0;
    if (!ne_form_add(form, sizeof form, "id", job->id, &first) || !ne_form_add(form, sizeof form, "t", "1", &first))
        return NE_ERR;
    char *body = (char *)0;
    unsigned len = 0;
    int e = ne_fetch(job, "/api/album/sub", form, (const char *)0, 1, (char *)0, 0, &body, &len);
    if (e != NE_OK) return e;
    int biz = ne_parse_login_code(body, len);
    free(body);
    if (biz != -1 && biz != 200) return ne_biz_error(biz);
    return NE_OK;
}

static int ne_run_album_unsub(ne_job_t *job, ne_result_t *res) {
    (void)res;
    char form[128];
    int first = 1;
    form[0] = 0;
    if (!ne_form_add(form, sizeof form, "id", job->id, &first)) return NE_ERR;
    char *body = (char *)0;
    unsigned len = 0;
    int e = ne_fetch(job, "/api/album/unsub", form, (const char *)0, 1, (char *)0, 0, &body, &len);
    if (e != NE_OK) return e;
    int biz = ne_parse_login_code(body, len);
    free(body);
    if (biz != -1 && biz != 200) return ne_biz_error(biz);
    return NE_OK;
}

static int ne_run_like(ne_job_t *job, ne_result_t *res) {
    (void)res;
    char form[256];
    int first = 1;
    form[0] = 0;
    if (!ne_form_add(form, sizeof form, "alg", "itembased", &first) ||
        !ne_form_add(form, sizeof form, "trackId", job->id, &first) ||
        !ne_form_add(form, sizeof form, "like", job->like ? "true" : "false", &first) ||
        !ne_form_add(form, sizeof form, "time", "3", &first))
        return NE_ERR;
    char *body = (char *)0;
    unsigned len = 0;
    int e = ne_fetch(job, "/api/radio/like", form, (const char *)0, 1, (char *)0, 0, &body, &len);
    if (e != NE_OK) return e;
    int biz = ne_parse_login_code(body, len);
    free(body);
    if (biz != -1 && biz != 200) return ne_biz_error(biz);
    return NE_OK;
}

static int ne_run_playlist_edit(ne_job_t *job, ne_result_t *res) {
    (void)res;
    char json[NE_BATCH * (NE_ID + 4) + 8];
    unsigned jl = 0;
    json[jl++] = '[';
    for (int i = 0; i < job->nids; ++i) {
        if (i) {
            if (jl + 2 >= sizeof json) return NE_ERR;
            json[jl++] = ',';
        }
        if (jl + ne_strlen(job->ids[i]) + 4 >= sizeof json) return NE_ERR;
        json[jl++] = '"';
        unsigned l = ne_strlen(job->ids[i]);
        memcpy(json + jl, job->ids[i], l);
        jl += l;
        json[jl++] = '"';
    }
    if (jl + 2 >= sizeof json) return NE_ERR;
    json[jl++] = ']';
    json[jl] = 0;
    char form[8192];
    int first = 1;
    form[0] = 0;
    char jar[NE_COOKIE_MAX];
    ne_cookie_snapshot(jar, sizeof jar);
    char csrf[160];
    const char *csrf_v = ne_cookie_value(jar, "__csrf", csrf, sizeof csrf);
    if (!ne_form_add(form, sizeof form, "op", job->like ? "add" : "del", &first) ||
        !ne_form_add(form, sizeof form, "pid", job->id, &first) ||
        !ne_form_add(form, sizeof form, "trackIds", json, &first) ||
        !ne_form_add(form, sizeof form, "imme", "true", &first))
        return NE_ERR;
    if (csrf_v && csrf[0] && !ne_form_add(form, sizeof form, "csrf_token", csrf, &first)) return NE_ERR;
    char *body = (char *)0;
    unsigned len = 0;
    int e = ne_fetch(job, "/api/playlist/manipulate/tracks", form, (const char *)0, 1, (char *)0, 0, &body, &len);
    if (e != NE_OK) return e;
    int biz = ne_parse_login_code(body, len);
    free(body);
    if (biz != -1 && biz != 200) return ne_biz_error(biz);
    return NE_OK;
}

static int ne_run_likes(ne_job_t *job, ne_result_t *res) {
    char form[128];
    int first = 1;
    form[0] = 0;
    if (!ne_form_add(form, sizeof form, "uid", job->id, &first)) return NE_ERR;
    char *body = (char *)0;
    unsigned len = 0;
    int e = ne_fetch(job, "/api/song/like/get", form, (const char *)0, 1, (char *)0, 0, &body, &len);
    if (e != NE_OK) return e;
    int biz = ne_parse_login_code(body, len);
    if (biz != -1 && biz != 200) {
        free(body);
        return ne_biz_error(biz);
    }
    unsigned long long *likes = (unsigned long long *)calloc(NE_LIKES_SET_MAX, sizeof *likes);
    if (!likes) {
        free(body);
        return NE_ERR;
    }
    int n = ne_parse_likes(body, len, likes, NE_LIKES_SET_MAX);
    free(body);
    if (n < 0) {
        free(likes);
        return NE_ERR;
    }
    if (!n) {
        free(likes);
        return NE_OK;
    }
    res->likes = likes;
    res->nlikes = n;
    return NE_OK;
}

static int ne_run_scrobble(ne_job_t *job, ne_result_t *res) {
    (void)res;
    static const char *const actions[2] = {"startplay", "play"};
    int err = NE_OK;
    for (int i = 0; i < 2; ++i) {
        char logs[512], enc[2048], form[2100];
        snprintf(logs, sizeof logs, "[{\"action\":\"%s\",\"json\":{\"id\":\"%s\",\"type\":\"song\"}}]", actions[i],
                 job->id);
        unsigned m = m1_urlenc(enc, sizeof enc, 0, logs);
        if (!m) return NE_ERR;
        enc[m] = 0;
        ne_copy(form, sizeof form, "logs=", ne_strlen("logs="));
        ne_append(form, sizeof form, enc);
        char *body = (char *)0;
        unsigned len = 0;
        int e = ne_fetch(job, "/api/feedback/weblog", form, (const char *)0, 1, (char *)0, 0, &body, &len);
        if (e != NE_OK) {
            err = e;
            break;
        }
        int biz = ne_parse_login_code(body, len);
        free(body);
        if (biz != -1 && biz != 200) {
            err = ne_biz_error(biz);
            break;
        }
    }
    return err;
}

static int ne_run_lyric(ne_job_t *job, ne_result_t *res) {
    if (!job->id[0] || !m1_card_mounted()) return NE_ERR;
    char form[256];
    int first = 1;
    form[0] = 0;
    if (!ne_form_add(form, sizeof form, "id", job->id, &first) ||
        !ne_form_plain(form + ne_strlen(form), sizeof form - ne_strlen(form), "&lv=1&kv=1&tv=-1"))
        return NE_ERR;
    char *body = (char *)0;
    unsigned len = 0;
    int e = ne_fetch(job, "/api/song/lyric", form, (const char *)0, 1, (char *)0, 0, &body, &len);
    if (e != NE_OK) return e;
    int biz = ne_parse_login_code(body, len);
    if (biz != -1 && biz != 200) {
        free(body);
        return ne_biz_error(biz);
    }
    char *text = (char *)calloc(NE_LYRIC_CAP + 1, 1);
    if (!text) {
        free(body);
        return NE_ERR;
    }
    int n = ne_parse_lyric(body, len, text, NE_LYRIC_CAP + 1);
    free(body);
    if (n < 0) {
        free(text);
        return NE_ERR;
    }
    if (n == 0) {
        free(text);
        return NE_NOLYRICS;
    }
    char path[96];
    ne_lyric_cache_path(job->id, path, sizeof path);
    static const char bom[] = "\xef\xbb\xbf";
    int saved = m1_card_write(NE_LYRIC_DIR, path, bom, 3, text, (unsigned)n);
    free(text);
    if (saved < 0) return NE_ERR;
    ne_lyric_trim_keep(path);
    return NE_OK;
}

static void ne_execute(const ne_job_t *job, ne_result_t *res) {
    memset(res, 0, sizeof *res);
    res->kind = job->kind;
    res->gen = job->gen;
    if (job->kind == NE_KIND_LYRIC) ne_copy(res->song_id, sizeof res->song_id, job->id, ne_strlen(job->id));
    int e;
    switch (job->kind) {
    case NE_KIND_KEY:
        e = ne_run_key((ne_job_t *)job, res);
        break;
    case NE_KIND_POLL:
        e = ne_run_poll((ne_job_t *)job, res);
        break;
    case NE_KIND_VERIFY:
    case NE_KIND_ACCOUNT:
    case NE_KIND_ACCOUNT_LOGIN:
        e = ne_run_account((ne_job_t *)job, res);
        break;
    case NE_KIND_IMPORT:
        e = ne_run_import((ne_job_t *)job, res);
        break;
    case NE_KIND_LOGOUT:
        e = ne_run_logout((ne_job_t *)job, res);
        break;
    case NE_KIND_ROWS:
        e = ne_rows_request((ne_job_t *)job, res);
        break;
    case NE_KIND_URLS:
        e = ne_run_urls((ne_job_t *)job, res);
        break;
    case NE_KIND_LIKE:
        e = ne_run_like((ne_job_t *)job, res);
        break;
    case NE_KIND_SCROBBLE:
        e = ne_run_scrobble((ne_job_t *)job, res);
        break;
    case NE_KIND_LYRIC:
        e = ne_run_lyric((ne_job_t *)job, res);
        break;
    case NE_KIND_DL_URLS:
        e = ne_run_urls((ne_job_t *)job, res);
        break;
    case NE_KIND_ALBUM_SUB:
        e = ne_run_album_sub((ne_job_t *)job, res);
        break;
    case NE_KIND_ALBUM_UNSUB:
        e = ne_run_album_unsub((ne_job_t *)job, res);
        break;
    case NE_KIND_LIKES:
        e = ne_run_likes((ne_job_t *)job, res);
        break;
    case NE_KIND_PLAYLIST_EDIT:
        e = ne_run_playlist_edit((ne_job_t *)job, res);
        break;
    default:
        e = NE_ERR;
        break;
    }
    res->code = e;
    if (e != NE_OK) {
        if (res->rows.v) ne_rows_free(&res->rows);
        if (res->urls) free(res->urls), res->urls = (ne_url_t *)0, res->nurls = 0;
        if (res->likes) free(res->likes), res->likes = (unsigned long long *)0, res->nlikes = 0;
    }
}

void ne_result_free(ne_result_t *r) {
    if (!r) return;
    ne_rows_free(&r->rows);
    if (r->urls) free(r->urls);
    if (r->likes) free(r->likes);
    memset(r, 0, sizeof *r);
}

int ne_api_guard(void) {
    if (home_off()) return NE_ERR;
    if (get_wifisignal() <= 0) return NE_NOWIFI;
    if ((unsigned)time((long *)0) < M1_MIN_EPOCH) return NE_NOCLOCK;
    if (access(M1_CA, 0)) return NE_NOCERT;
    return NE_OK;
}

static void *ne_worker(void *arg);

int ne_api_start(void) {
    pthread_mutex_lock(ne_mu);
    if (ne.running) {
        pthread_mutex_unlock(ne_mu);
        return NE_OK;
    }
    if (!ne.net_ready) {
        net_init();
        ne.net_ready = 1;
    }
    unsigned long th = 0;
    if (pthread_create(&th, (const void *)0, ne_worker, (void *)0)) {
        pthread_mutex_unlock(ne_mu);
        return NE_ERR;
    }
    ne.running = 1;
    pthread_detach(th);
    pthread_mutex_unlock(ne_mu);
    return NE_OK;
}

static int ne_enqueue(ne_job_t *job, int guard) {
    if (home_off()) return NE_ERR;
    if (guard) {
        int g = ne_api_guard();
        if (g != NE_OK) return g;
    }
    pthread_mutex_lock(ne_mu);
    if ((ne.tail + 1) % NE_JOBS == ne.head) {
        pthread_mutex_unlock(ne_mu);
        return NE_ERR;
    }
    ne.jobs[ne.tail] = *job;
    int slot = ne.tail;
    ne.tail = (ne.tail + 1) % NE_JOBS;
    if (!ne.running) {
        if (!ne.net_ready) {
            net_init();
            ne.net_ready = 1;
        }
        unsigned long th = 0;
        if (pthread_create(&th, (const void *)0, ne_worker, (void *)0)) {
            ne.tail = slot;
            pthread_mutex_unlock(ne_mu);
            return NE_ERR;
        }
        ne.running = 1;
        pthread_detach(th);
    }
    pthread_mutex_unlock(ne_mu);
    return NE_OK;
}

int ne_api_step(void) {
    pthread_mutex_lock(ne_mu);
    if (home_off()) {
        ne.head = ne.tail = 0;
        ne.cancel_seq++;
        pthread_mutex_unlock(ne_mu);
        return 0;
    }
    if (ne.head == ne.tail) {
        pthread_mutex_unlock(ne_mu);
        return 0;
    }
    ne_job_t job = ne.jobs[ne.head];
    ne.head = (ne.head + 1) % NE_JOBS;
    job.cancel_mark = ne.cancel_seq;
    ne.active_kind = job.kind;
    ne.active_gen = job.gen;
    pthread_mutex_unlock(ne_mu);
    ne_result_t res;
    ne_execute(&job, &res);
    pthread_mutex_lock(ne_mu);
    ne.active_kind = 0;
    ne.active_gen = 0;
    if (home_off() || job.cancel_mark != ne.cancel_seq ||
        ((job.kind == NE_KIND_KEY || job.kind == NE_KIND_POLL) && job.gen != ne.login_gen)) {
        ne_result_free(&res);
        pthread_mutex_unlock(ne_mu);
        return 1;
    }
    if ((ne.rtail + 1) % NE_RESULTS == ne.rhead) { /* keep the newest result: evict the oldest queued one */
        ne_result_free(&ne.results[ne.rhead]);
        memset(&ne.results[ne.rhead], 0, sizeof(ne_result_t));
        ne.rhead = (ne.rhead + 1) % NE_RESULTS;
    }
    ne.results[ne.rtail] = res;
    ne.rtail = (ne.rtail + 1) % NE_RESULTS;
    pthread_mutex_unlock(ne_mu);
    return 1;
}

static void *ne_worker(void *arg) {
    (void)arg;
    for (;;) {
        if (ne_api_step()) continue;
        usleep(20000);
        pthread_mutex_lock(ne_mu);
        int empty = ne.head == ne.tail;
        if (empty) ne.running = 0;
        pthread_mutex_unlock(ne_mu);
        if (empty) return (void *)0;
    }
}

int ne_api_take(ne_result_t *out) {
    if (!out) return 0;
    memset(out, 0, sizeof *out);
    pthread_mutex_lock(ne_mu);
    if (ne.rhead == ne.rtail) {
        pthread_mutex_unlock(ne_mu);
        return 0;
    }
    *out = ne.results[ne.rhead];
    memset(&ne.results[ne.rhead], 0, sizeof(ne_result_t));
    ne.rhead = (ne.rhead + 1) % NE_RESULTS;
    pthread_mutex_unlock(ne_mu);
    return 1;
}

unsigned ne_auth_gen(void) {
    pthread_mutex_lock(ne_mu);
    ne_init_locked();
    unsigned g = ne.auth_gen;
    pthread_mutex_unlock(ne_mu);
    return g;
}

int ne_api_logged_in(void) {
    char jar[NE_COOKIE_MAX];
    ne_cookie_snapshot(jar, sizeof jar);
    char v[16];
    const char *got = ne_cookie_value(jar, "MUSIC_U", v, sizeof v);
    return got != (const char *)0 && v[0] != 0;
}

void ne_api_cancel_all(void) {
    pthread_mutex_lock(ne_mu);
    ne.cancel_seq++;
    ne.head = ne.tail = 0;
    while (ne.rhead != ne.rtail) {
        ne_result_free(&ne.results[ne.rhead]);
        ne.rhead = (ne.rhead + 1) % NE_RESULTS;
    }
    pthread_mutex_unlock(ne_mu);
}

static int ne_make_job(ne_job_t *j, int kind, unsigned gen) {
    memset(j, 0, sizeof *j);
    j->kind = kind;
    j->gen = gen;
    j->initial = -1;
    return NE_OK;
}

int ne_api_key(unsigned gen) {
    ne_job_t j;
    ne_make_job(&j, NE_KIND_KEY, gen);
    pthread_mutex_lock(ne_mu);
    ne.login_gen = gen;
    pthread_mutex_unlock(ne_mu);
    return ne_enqueue(&j, 1);
}

int ne_api_poll_qr(const char *unikey, unsigned gen) {
    if (!unikey || !unikey[0] || ne_strlen(unikey) >= 64) return NE_ERR;
    ne_job_t j;
    ne_make_job(&j, NE_KIND_POLL, gen);
    ne_copy(j.unikey, sizeof j.unikey, unikey, ne_strlen(unikey));
    pthread_mutex_lock(ne_mu);
    if (!ne.login_gen) ne.login_gen = gen;
    pthread_mutex_unlock(ne_mu);
    return ne_enqueue(&j, 1);
}

int ne_api_verify(unsigned gen) {
    ne_job_t j;
    ne_make_job(&j, NE_KIND_VERIFY, gen);
    return ne_enqueue(&j, 1);
}

int ne_api_import(unsigned gen) {
    ne_job_t j;
    ne_make_job(&j, NE_KIND_IMPORT, gen);
    return ne_enqueue(&j, 1);
}

int ne_api_logout(unsigned gen) {
    ne_job_t j;
    ne_make_job(&j, NE_KIND_LOGOUT, gen);
    return ne_enqueue(&j, 0);
}

int ne_api_account(unsigned gen) {
    ne_job_t j;
    ne_make_job(&j, NE_KIND_ACCOUNT, gen);
    return ne_enqueue(&j, 1);
}

int ne_api_account_login(unsigned gen) {
    ne_job_t j;
    ne_make_job(&j, NE_KIND_ACCOUNT_LOGIN, gen);
    return ne_enqueue(&j, 1);
}

void ne_api_login_invalidate(void) {
    pthread_mutex_lock(ne_mu);
    ne.login_gen = 0xffffffffu;
    pthread_mutex_unlock(ne_mu);
}

int ne_api_rows(int scope, const char *id, int offset, unsigned gen) {
    if (!ne_scope_known(scope) || offset < 0 || offset > NE_LIST_MAX * 1000 || !ne_rows_id_ok(scope, id)) return NE_ERR;
    ne_job_t j;
    ne_make_job(&j, NE_KIND_ROWS, gen);
    j.scope = scope;
    j.area = -1;
    j.type = -1;
    j.initial = -1;
    j.offset = offset;
    if (id) ne_copy(j.id, sizeof j.id, id, ne_strlen(id));
    return ne_enqueue(&j, 1);
}

int ne_api_artists(int area, int type, int initial, int offset, unsigned gen) {
    if (offset < 0 || offset > NE_LIST_MAX * 1000 || !ne_artist_area_ok(area) || !ne_artist_type_ok(type) ||
        !ne_artist_initial_ok(initial))
        return NE_ERR;
    ne_job_t j;
    ne_make_job(&j, NE_KIND_ROWS, gen);
    j.scope = NE_SCOPE_ARTISTS;
    j.area = area;
    j.type = type;
    j.initial = initial;
    j.offset = offset;
    return ne_enqueue(&j, 1);
}

int ne_api_urls(const char *const *ids, int nids, int level, unsigned gen) {
    if (!ids || nids <= 0 || nids > NE_BATCH) return NE_ERR;
    ne_job_t j;
    ne_make_job(&j, NE_KIND_URLS, gen);
    j.nids = nids;
    j.level = level;
    for (int i = 0; i < nids; ++i) {
        if (!ne_id_ok(ids[i], NE_ID)) return NE_ERR;
        ne_copy(j.ids[i], NE_ID, ids[i], ne_strlen(ids[i]));
    }
    return ne_enqueue(&j, 1);
}

int ne_api_dl_urls(const char *const *ids, int nids, int level, unsigned gen) {
    if (!ids || nids <= 0 || nids > NE_BATCH) return NE_ERR;
    ne_job_t j;
    ne_make_job(&j, NE_KIND_DL_URLS, gen);
    j.nids = nids;
    j.level = level;
    for (int i = 0; i < nids; ++i) {
        if (!ne_id_ok(ids[i], NE_ID)) return NE_ERR;
        ne_copy(j.ids[i], NE_ID, ids[i], ne_strlen(ids[i]));
    }
    return ne_enqueue(&j, 1);
}

int ne_api_like(const char *id, int like, unsigned gen) {
    if (!ne_id_ok(id, NE_ID)) return NE_ERR;
    ne_job_t j;
    ne_make_job(&j, NE_KIND_LIKE, gen);
    ne_copy(j.id, sizeof j.id, id, ne_strlen(id));
    j.like = like ? 1 : 0;
    return ne_enqueue(&j, 1);
}

int ne_api_likes(const char *uid, unsigned gen) {
    if (!ne_id_ok(uid, NE_ID)) return NE_ERR;
    ne_job_t j;
    ne_make_job(&j, NE_KIND_LIKES, gen);
    ne_copy(j.id, sizeof j.id, uid, ne_strlen(uid));
    return ne_enqueue(&j, 1);
}

int ne_api_album_sub(const char *id, unsigned gen) {
    if (!ne_id_ok(id, NE_ID)) return NE_ERR;
    ne_job_t j;
    ne_make_job(&j, NE_KIND_ALBUM_SUB, gen);
    ne_copy(j.id, sizeof j.id, id, ne_strlen(id));
    return ne_enqueue(&j, 1);
}

int ne_api_album_unsub(const char *id, unsigned gen) {
    if (!ne_id_ok(id, NE_ID)) return NE_ERR;
    ne_job_t j;
    ne_make_job(&j, NE_KIND_ALBUM_UNSUB, gen);
    ne_copy(j.id, sizeof j.id, id, ne_strlen(id));
    return ne_enqueue(&j, 1);
}

int ne_api_playlist_edit(const char *pid, int add, const char *const *ids, int nids, unsigned gen) {
    if (!ne_id_ok(pid, NE_ID) || !ids || nids <= 0 || nids > NE_BATCH) return NE_ERR;
    ne_job_t j;
    ne_make_job(&j, NE_KIND_PLAYLIST_EDIT, gen);
    ne_copy(j.id, sizeof j.id, pid, ne_strlen(pid));
    j.like = add ? 1 : 0;
    j.nids = nids;
    for (int i = 0; i < nids; ++i) {
        if (!ne_id_ok(ids[i], NE_ID)) return NE_ERR;
        ne_copy(j.ids[i], NE_ID, ids[i], ne_strlen(ids[i]));
    }
    return ne_enqueue(&j, 1);
}

int ne_api_scrobble(const char *id, unsigned gen) {
    if (!ne_id_ok(id, NE_ID)) return NE_ERR;
    ne_job_t j;
    ne_make_job(&j, NE_KIND_SCROBBLE, gen);
    ne_copy(j.id, sizeof j.id, id, ne_strlen(id));
    return ne_enqueue(&j, 1);
}

int ne_api_lyric(const char *id, unsigned gen) {
    if (!ne_id_ok(id, NE_ID)) return NE_ERR;
    ne_job_t j;
    ne_make_job(&j, NE_KIND_LYRIC, gen);
    ne_copy(j.id, sizeof j.id, id, ne_strlen(id));
    return ne_enqueue(&j, 1);
}

static void ne_result_remove_locked(int idx) {
    for (int i = idx; i != ne.rtail; i = (i + 1) % NE_RESULTS) {
        int nx = (i + 1) % NE_RESULTS;
        ne.results[i] = ne.results[nx];
    }
    ne.rtail = (ne.rtail + NE_RESULTS - 1) % NE_RESULTS;
    memset(&ne.results[ne.rtail], 0, sizeof(ne_result_t));
}

/* Take the first result matching kind (and gen when gen is non-zero), leaving other results in order. */
int ne_api_take_match(int kind, unsigned gen, ne_result_t *out) {
    if (!out) return 0;
    memset(out, 0, sizeof *out);
    pthread_mutex_lock(ne_mu);
    int idx = -1;
    for (int i = ne.rhead; i != ne.rtail; i = (i + 1) % NE_RESULTS)
        if (ne.results[i].kind == kind && (!gen || ne.results[i].gen == gen)) {
            idx = i;
            break;
        }
    if (idx < 0) {
        pthread_mutex_unlock(ne_mu);
        return 0;
    }
    *out = ne.results[idx];
    ne_result_remove_locked(idx);
    pthread_mutex_unlock(ne_mu);
    return 1;
}

/* Take the first result of one kind, leaving other results in their order (the playback session polls URL and like results while the pages poll theirs). */
int ne_api_take_kind(int kind, ne_result_t *out) { return ne_api_take_match(kind, 0, out); }

/* Drop queued results, queued jobs and an in-flight request of kind (and gen when non-zero). */
void ne_api_drop(int kind, unsigned gen) {
    pthread_mutex_lock(ne_mu);
    int i = ne.rhead;
    while (i != ne.rtail) {
        if (ne.results[i].kind == kind && (!gen || ne.results[i].gen == gen)) {
            ne_result_free(&ne.results[i]);
            ne_result_remove_locked(i);
        } else
            i = (i + 1) % NE_RESULTS;
    }
    int n = (ne.tail - ne.head + NE_JOBS) % NE_JOBS;
    int kept = 0;
    for (int k = 0; k < n; ++k) {
        int src = (ne.head + k) % NE_JOBS;
        ne_job_t job = ne.jobs[src];
        if (job.kind == kind && (!gen || job.gen == gen)) continue;
        int dst = (ne.head + kept) % NE_JOBS;
        if (dst != src) memcpy(&ne.jobs[dst], &job, sizeof job);
        ++kept;
    }
    ne.tail = (ne.head + kept) % NE_JOBS;
    if (ne.active_kind == kind && (!gen || ne.active_gen == gen)) ne.cancel_seq++;
    pthread_mutex_unlock(ne_mu);
}
