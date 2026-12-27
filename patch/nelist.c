/* NetEase Cloud Music list cache (patch/nelist.h, docs/modules/netease.md "Lists cache"): one bounded atomic text file per API list key
 * under CARD_DIR/ne-lists/<hash8>.lst, an owner uid file, and mtime-ordered trimming. Files only live on a mounted card; every failure is a cache miss. */
#include "offsets.inc"
#include "stock.h"
#include "common.h"
#include "covercache.h"
#include "fnv.h"
#include "neparse.h"
#include "nelist.h"

#define NE_LIST_DNAME 11 /* struct dirent (MIPS o32): d_name at 11 */
#define NE_LIST_PATH 160
#define NE_LIST_NAME 64
#define NE_LIST_SCAN 1024
#define NE_LIST_OWNER_READ (NE_ID + 1)
#define NE_LIST_OFFSET_MAX 1000000 /* neapi's offset limit (NE_LIST_MAX * 1000) */
#define NE_LIST_FLAGS_MASK \
    (NE_BADGE_VIP | NE_BADGE_TRIAL | NE_BADGE_PLAYING | NE_ROW_LIKED | NE_ROW_OWNED | NE_ROW_SUBSCRIBED)
#define NE_LIST_MAGIC "M1NL3"

typedef struct {
    char name[NE_LIST_NAME];
    unsigned mt, ns, sz;
} list_ent_t;

static struct {
    int valid, files;
    unsigned long long bytes;
} nl_cap __attribute__((section(".scratch")));
static unsigned nl_mu[8] __attribute__((section(".scratch"), aligned(8)));
static void nl_lock(void) { pthread_mutex_lock(nl_mu); }
static void nl_unlock(void) { pthread_mutex_unlock(nl_mu); }
static int nl_owner_get_locked(char *uid, unsigned cap);
static void nl_clear_locked(void);

static unsigned ls_len(const char *s) {
    unsigned n = 0;
    while (s && s[n]) ++n;
    return n;
}

static int ls_same(const char *a, const char *b) {
    unsigned i = 0;
    if (!a || !b) return 0;
    while (a[i] && a[i] == b[i]) ++i;
    return a[i] == b[i];
}

static int ls_cmp(const char *a, const char *b) {
    unsigned i = 0;
    while (a[i] && a[i] == b[i]) ++i;
    return (int)(unsigned char)a[i] - (int)(unsigned char)b[i];
}

static int ls_ends(const char *s, unsigned n, const char *suffix) {
    unsigned sl = ls_len(suffix);
    if (n < sl) return 0;
    return ls_same(s + n - sl, suffix);
}

static int ls_prefix(const char *s, const char *lit) {
    while (*lit) {
        if (*s != *lit) return 0;
        ++s;
        ++lit;
    }
    return 1;
}

/* The account uid suffix of a page key ("...;uid=<uid>"), or NULL for a public key. */
static const char *list_key_uid(const char *key) {
    const char *uid = (const char *)0;
    if (!key) return uid;
    for (const char *p = key; *p; ++p)
        if (*p == ';' && ls_prefix(p, ";uid=")) uid = p + 5;
    return uid;
}

static void ls_copy(char *d, unsigned cap, const char *s, unsigned n) {
    if (!cap) return;
    if (n >= cap) n = cap - 1;
    for (unsigned i = 0; i < n; ++i) d[i] = s[i];
    d[n] = 0;
}

static int list_key_ok(const char *key) {
    if (!key || !key[0]) return 0;
    for (unsigned i = 0; key[i]; ++i) {
        unsigned char c = (unsigned char)key[i];
        if (i >= NE_LIST_KEY_MAX - 1 || c < 0x20 || c > 0x7e) return 0;
    }
    return 1;
}

static int list_uid_ok(const char *uid) {
    if (!uid || !uid[0]) return 0;
    for (unsigned i = 0; uid[i]; ++i) {
        unsigned char c = (unsigned char)uid[i];
        if (i >= NE_ID - 1 || c < 0x21 || c > 0x7e) return 0;
    }
    return 1;
}

static void list_path(const char *key, char *path, unsigned cap) {
    unsigned h = m1_fnv(FNV_SEED, key);
    snprintf(path, cap, NE_LIST_DIR "/%08x.lst", h);
}

static int list_join(const char *name, char *out, unsigned cap) {
    unsigned d = ls_len(NE_LIST_DIR), l = ls_len(name);
    if (d + 1 + l + 1 > cap) return 0;
    for (unsigned i = 0; i < d; ++i) out[i] = NE_LIST_DIR[i];
    out[d] = '/';
    for (unsigned i = 0; i < l; ++i) out[d + 1 + i] = name[i];
    out[d + 1 + l] = 0;
    return 1;
}

/* Bounded string length; 0 when it has no NUL within cap bytes. */
static int list_slen(const char *s, unsigned cap, unsigned *out) {
    unsigned i = 0;
    while (i < cap && s[i]) ++i;
    if (i >= cap) return 0;
    if (out) *out = i;
    return 1;
}

static unsigned list_udigits(unsigned v) {
    unsigned n = 1;
    while (v >= 10) v /= 10, ++n;
    return n;
}

static unsigned list_idigits(int v) {
    if (v < 0) return 1 + list_udigits((unsigned)(-(v + 1)) + 1u);
    return list_udigits((unsigned)v);
}

static int list_parse_u(const char *s, unsigned max, unsigned *out) {
    unsigned v = 0;
    if (!s || !s[0]) return 0;
    for (const char *p = s; *p; ++p) {
        if (*p < '0' || *p > '9') return 0;
        unsigned d = (unsigned)(*p - '0');
        if (v > 429496729u || (v == 429496729u && d > 5)) return 0;
        v = v * 10 + d;
    }
    if (v > max) return 0;
    *out = v;
    return 1;
}

static int list_parse_i(const char *s, int lo, int hi, int *out) {
    if (!s || !s[0]) return 0;
    int neg = 0;
    const char *p = s;
    if (*p == '-') neg = 1, ++p;
    if (*p < '0' || *p > '9') return 0;
    unsigned v = 0;
    for (; *p; ++p) {
        if (*p < '0' || *p > '9') return 0;
        unsigned d = (unsigned)(*p - '0');
        if (v > 429496729u || (v == 429496729u && d > 5)) return 0;
        v = v * 10 + d;
    }
    int val;
    if (neg) {
        if (v > 2147483647u) return 0;
        val = -(int)v;
    } else {
        if (v > 2147483647u) return 0;
        val = (int)v;
    }
    if (val < lo || val > hi) return 0;
    *out = val;
    return 1;
}

/* Split a mutable NUL-terminated line of len bytes on tabs (replacing them with NUL); rejects control bytes, NUL inside the line and a wrong field count. */
static int list_fields(char *line, unsigned len, char **f, int want) {
    int n = 0;
    if (want <= 0) return 0;
    f[n++] = line;
    for (unsigned i = 0; i < len; ++i) {
        unsigned char c = (unsigned char)line[i];
        if (c == '\t') {
            if (n >= want) return 0;
            line[i] = 0;
            f[n++] = line + i + 1;
        } else if (c == 0 || c < 0x20 || c == 0x7f) {
            return 0;
        }
    }
    return n == want ? n : 0;
}

static void list_put(char *d, const char *s) {
    unsigned i = 0;
    while (s[i]) d[i] = s[i], ++i;
    d[i] = 0;
}

static int list_row_field(const char *s, unsigned cap) { return list_slen(s, cap, (unsigned *)0); }

static int list_row_parse(char *line, unsigned len, ne_row_t *r) {
    char *f[11];
    if (list_fields(line, len, f, 11) != 11) return 0;
    unsigned kind, flags, dur, plays, tracks, year;
    if (!list_parse_u(f[0], NE_ROW_ARTIST, &kind) || kind < NE_ROW_SONG) return 0;
    if (!list_parse_u(f[1], NE_LIST_FLAGS_MASK, &flags)) return 0;
    if (!list_parse_u(f[2], 0xffffffffu, &dur) || !list_parse_u(f[3], 0xffffffffu, &plays) ||
        !list_parse_u(f[4], 0xffffffffu, &tracks) || !list_parse_u(f[5], 0xffffffffu, &year))
        return 0;
    if (!list_row_field(f[6], NE_ID) || !list_row_field(f[7], NE_TITLE) || !list_row_field(f[8], NE_SUB) ||
        !list_row_field(f[9], NE_SUB) || !list_row_field(f[10], NE_ART))
        return 0;
    memset(r, 0, sizeof *r);
    r->kind = (unsigned char)kind;
    r->flags = (unsigned char)flags;
    r->duration_ms = dur;
    r->play_count = plays;
    r->track_count = tracks;
    r->year = year;
    list_put(r->id, f[6]);
    list_put(r->title, f[7]);
    list_put(r->sub, f[8]);
    list_put(r->album, f[9]);
    list_put(r->art, f[10]);
    return 1;
}

static int list_header_parse(char *line, unsigned len, const char *key, ne_list_cache_t *c, unsigned *row_count) {
    char *f[9];
    if (list_fields(line, len, f, 9) != 9) return 0;
    if (!ls_same(f[0], NE_LIST_MAGIC)) return 0;
    unsigned first_n, offset, trunc, rc, saved;
    int first_more, more;
    if (!list_parse_u(f[1], NE_ROWS_MAX, &first_n) || !list_parse_i(f[2], -1, 1, &first_more) ||
        !list_parse_i(f[3], -1, 1, &more) || !list_parse_u(f[4], NE_LIST_OFFSET_MAX, &offset) ||
        !list_parse_u(f[5], 1, &trunc) || !list_parse_u(f[6], NE_ROWS_MAX, &rc) ||
        !list_parse_u(f[7], 0xffffffffu, &saved))
        return 0;
    if (first_n > rc || !list_key_ok(f[8]) || !ls_same(f[8], key)) return 0;
    c->first_n = (int)first_n;
    c->first_more = first_more;
    c->more = more;
    c->offset = (int)offset;
    c->truncated = (int)trunc;
    c->saved = saved;
    *row_count = rc;
    return 1;
}

/* One open per cache read: the bytes and the file length come from the same descriptor, so a partial read is
 * detected without reopening the file. *total is the lseek length (-1 when open failed). */
static char *list_read(const char *path, unsigned cap, unsigned *n, long *total) {
    *n = 0;
    *total = -1;
    int fd = open(path, O_RDONLY, 0);
    if (fd < 0) return (char *)0;
    char *buf = (char *)calloc(cap + 1, 1);
    if (!buf) {
        *total = lseek(fd, 0, 2);
        close(fd);
        return (char *)0;
    }
    unsigned got = 0;
    int r;
    while (got < cap && (r = read(fd, buf + got, cap - got)) > 0) got += (unsigned)r;
    long sz = lseek(fd, 0, 2);
    close(fd);
    *total = sz;
    if (!got) {
        free(buf);
        return (char *)0;
    }
    *n = got;
    return buf;
}

static int nl_load_locked(const char *key, ne_list_cache_t *out) {
    if (!out) return 0;
    memset(out, 0, sizeof *out);
    if (!list_key_ok(key) || !m1_card_mounted()) return 0;
    const char *key_uid = list_key_uid(key);
    if (key_uid) {
        char owner[NE_ID];
        if (!nl_owner_get_locked(owner, sizeof owner) || !ls_same(owner, key_uid)) return 0;
    }
    char path[NE_LIST_PATH];
    list_path(key, path, sizeof path);
    unsigned n = 0;
    long sz = -1;
    char *buf = list_read(path, NE_LIST_FILE_MAX + 1, &n, &sz);
    if (!buf) {
        /* Empty/corrupt files are removed; an unreadable non-empty file (I/O or OOM) is left for a retry. */
        if (sz == 0) unlink(path);
        return 0;
    }
    if (n <= NE_LIST_FILE_MAX && sz > (long)n) {
        free(buf);
        return 0; /* partial read after an I/O error: keep the file for a retry */
    }
    ne_list_cache_t tmp;
    memset(&tmp, 0, sizeof tmp);
    unsigned row_count = 0, p = 0;
    int bad = 0, oom = 0;
    if (n == 0 || n > NE_LIST_FILE_MAX)
        bad = 1;
    else {
        unsigned ll = 0;
        while (p + ll < n && buf[p + ll] != '\n') ++ll;
        if (p + ll >= n) {
            bad = 1;
        } else {
            buf[p + ll] = 0;
            if (!list_header_parse(buf + p, ll, key, &tmp, &row_count)) {
                bad = 1;
            } else {
                p += ll + 1;
                if (row_count > 0) {
                    tmp.rows.v = (ne_row_t *)calloc(row_count, sizeof *tmp.rows.v);
                    if (!tmp.rows.v) oom = 1;
                }
            }
        }
    }
    if (!bad && !oom) {
        for (unsigned i = 0; i < row_count; ++i) {
            if (p >= n) {
                bad = 1;
                break;
            }
            unsigned ll = 0;
            while (p + ll < n && buf[p + ll] != '\n') ++ll;
            if (p + ll >= n) {
                bad = 1;
                break;
            }
            buf[p + ll] = 0;
            if (!list_row_parse(buf + p, ll, &tmp.rows.v[i])) {
                bad = 1;
                break;
            }
            p += ll + 1;
        }
        if (!bad && p != n) bad = 1;
    }
    free(buf);
    if (bad || oom) {
        if (tmp.rows.v) free(tmp.rows.v);
        if (bad) unlink(path);
        return 0;
    }
    tmp.rows.n = (int)row_count;
    tmp.rows.truncated = tmp.truncated;
    tmp.rows.more = tmp.more;
    tmp.rows.raw_n = (int)row_count;
    *out = tmp;
    return 1;
}

static void list_app_ch(char *b, unsigned cap, unsigned *at, char c) {
    if (!b || !at || *at + 1 >= cap) return;
    b[(*at)++] = c;
    b[*at] = 0;
}

static void list_app_str(char *b, unsigned cap, unsigned *at, const char *s) {
    if (!b || !at) return;
    while (s && *s && *at + 1 < cap) {
        unsigned char c = (unsigned char)*s++;
        if (c < 0x20 || c == 0x7f) c = ' ';
        b[(*at)++] = (char)c;
    }
    if (*at < cap) b[*at] = 0;
}

static void list_app_u(char *b, unsigned cap, unsigned *at, unsigned v) {
    char t[12];
    int n = 0;
    if (!v) {
        list_app_ch(b, cap, at, '0');
        return;
    }
    while (v && n < (int)sizeof t) t[n++] = (char)('0' + v % 10), v /= 10;
    while (n > 0) list_app_ch(b, cap, at, t[--n]);
}

static void list_app_i(char *b, unsigned cap, unsigned *at, int v) {
    if (v < 0) {
        list_app_ch(b, cap, at, '-');
        list_app_u(b, cap, at, (unsigned)(-(v + 1)) + 1u);
    } else {
        list_app_u(b, cap, at, (unsigned)v);
    }
}

static int list_ent_before(const list_ent_t *a, const list_ent_t *b) {
    if (a->mt != b->mt) return a->mt < b->mt;
    if (a->ns != b->ns) return a->ns < b->ns;
    return ls_cmp(a->name, b->name) < 0;
}

static void list_ent_sift(list_ent_t *v, int n, int i) {
    for (;;) {
        int c = 2 * i + 1;
        if (c >= n) break;
        if (c + 1 < n && list_ent_before(&v[c], &v[c + 1])) ++c;
        if (!list_ent_before(&v[i], &v[c])) break;
        list_ent_t t = v[i];
        v[i] = v[c];
        v[c] = t;
        i = c;
    }
}

static void list_ent_sort(list_ent_t *v, int n) {
    for (int i = n / 2 - 1; i >= 0; --i) list_ent_sift(v, n, i);
    for (int end = n - 1; end > 0; --end) {
        list_ent_t t = v[0];
        v[0] = v[end];
        v[end] = t;
        list_ent_sift(v, end, 0);
    }
}

static void list_trim(const char *keep_path, unsigned keep_size) {
    if (!m1_card_mounted()) return;
    nl_cap.valid = 0;
    list_ent_t *v = (list_ent_t *)calloc(NE_LIST_SCAN, sizeof *v);
    if (!v) return;
    for (int pass = 0; pass < 32; ++pass) {
        void *d = opendir(NE_LIST_DIR);
        if (!d) break;
        int n = 0, more = 0, seen_keep = 0, removed = 0;
        unsigned long long total = 0;
        char *e;
        while ((e = readdir(d)) != (char *)0) {
            const char *nm = e + NE_LIST_DNAME;
            unsigned l = ls_len(nm);
            if (!l || ls_same(nm, ".") || ls_same(nm, "..") || ls_same(nm, "owner")) continue;
            if (ls_ends(nm, l, ".lst.tmp")) {
                char full[NE_LIST_PATH];
                if (list_join(nm, full, sizeof full)) unlink(full);
                continue;
            }
            if (!ls_ends(nm, l, ".lst")) continue;
            if (l >= NE_LIST_NAME) {
                char full[NE_LIST_PATH];
                if (list_join(nm, full, sizeof full)) unlink(full);
                continue;
            }
            if (n >= NE_LIST_SCAN) {
                more = 1;
                continue;
            }
            ls_copy(v[n].name, sizeof v[n].name, nm, l);
            char full[NE_LIST_PATH];
            if (!list_join(v[n].name, full, sizeof full)) continue;
            int is_keep = keep_path && ls_same(full, keep_path);
            if (is_keep) seen_keep = 1;
            unsigned st[40];
            memset(st, 0, sizeof st);
            unsigned mt, ns, sz;
            if (__xstat(3, full, st) == 0) {
                sz = st[0x30 / 4], mt = st[0x40 / 4], ns = st[0x44 / 4];
            } else if (is_keep) {
                sz = keep_size, mt = 0xffffffffu, ns = 0xffffffffu;
            } else {
                continue;
            }
            v[n].mt = mt, v[n].ns = ns, v[n].sz = sz;
            total += sz;
            ++n;
        }
        closedir(d);
        if (keep_path && !seen_keep) {
            const char *base = keep_path;
            for (const char *q = keep_path; *q; ++q)
                if (*q == '/') base = q + 1;
            unsigned bl = ls_len(base);
            if (n >= NE_LIST_SCAN || bl >= NE_LIST_NAME) {
                more = 1;
            } else {
                ls_copy(v[n].name, sizeof v[n].name, base, bl);
                v[n].mt = 0xffffffffu, v[n].ns = 0xffffffffu, v[n].sz = keep_size;
                total += keep_size;
                ++n;
            }
        }
        if (!more && n <= NE_LIST_MAX_ENTRIES && total <= NE_LIST_MAX_TOTAL) {
            nl_cap.valid = 1;
            nl_cap.files = n;
            nl_cap.bytes = total;
            break;
        }
        list_ent_sort(v, n);
        if (more) {
            int kill = n / 2;
            if (kill < 1) kill = 1;
            for (int i = 0; i < n && removed < kill; ++i) {
                char full[NE_LIST_PATH];
                if (!list_join(v[i].name, full, sizeof full)) continue;
                if (keep_path && ls_same(full, keep_path)) continue;
                unlink(full);
                ++removed;
            }
        } else {
            int left = n;
            unsigned long long tot = total;
            for (int i = 0; i < n; ++i) {
                if (left <= NE_LIST_MAX_ENTRIES && tot <= NE_LIST_MAX_TOTAL) break;
                char full[NE_LIST_PATH];
                if (!list_join(v[i].name, full, sizeof full)) continue;
                if (keep_path && ls_same(full, keep_path)) continue;
                unlink(full);
                tot -= v[i].sz;
                --left;
                ++removed;
            }
        }
        if (!removed) break;
    }
    free(v);
}

static int nl_save_locked(const char *key, const ne_list_cache_t *in) {
    if (!in || !list_key_ok(key) || !m1_card_mounted()) return -1;
    const char *key_uid = list_key_uid(key);
    if (key_uid) {
        char owner[NE_ID];
        if (!nl_owner_get_locked(owner, sizeof owner) || !ls_same(owner, key_uid)) return -1;
    }
    int rn = in->rows.n;
    if (rn < 0 || rn > NE_ROWS_MAX || (rn > 0 && !in->rows.v)) return -1;
    if (in->first_n < 0 || in->first_n > rn) return -1;
    if (in->first_more < -1 || in->first_more > 1) return -1;
    if (in->more < -1 || in->more > 1) return -1;
    if (in->offset < 0 || in->offset > NE_LIST_OFFSET_MAX) return -1;
    if (in->truncated != 0 && in->truncated != 1) return -1;
    unsigned keylen = ls_len(key);
    unsigned saved = in->saved ? in->saved : (unsigned)time((long *)0);
    unsigned need = 6 + list_udigits((unsigned)in->first_n) + 1 + list_idigits(in->first_more) + 1 +
                    list_idigits(in->more) + 1 + list_udigits((unsigned)in->offset) + 1 + 1 + 1 +
                    list_udigits((unsigned)rn) + 1 + list_udigits(saved) + 1 + keylen + 1;
    for (int i = 0; i < rn; ++i) {
        const ne_row_t *r = &in->rows.v[i];
        if (r->kind < NE_ROW_SONG || r->kind > NE_ROW_ARTIST) return -1;
        if (((unsigned)r->flags & ~NE_LIST_FLAGS_MASK) != 0) return -1;
        unsigned l;
        if (!list_slen(r->id, NE_ID, &l) || !list_slen(r->title, NE_TITLE, &l) || !list_slen(r->sub, NE_SUB, &l) ||
            !list_slen(r->album, NE_SUB, &l) || !list_slen(r->art, NE_ART, &l))
            return -1;
        need += list_udigits(r->kind) + 1 + list_udigits(r->flags) + 1 + list_udigits(r->duration_ms) + 1 +
                list_udigits(r->play_count) + 1 + list_udigits(r->track_count) + 1 + list_udigits(r->year) + 1 +
                ls_len(r->id) + 1 + ls_len(r->title) + 1 + ls_len(r->sub) + 1 + ls_len(r->album) + 1 + ls_len(r->art) +
                1;
        if (need > NE_LIST_FILE_MAX) return -1;
    }
    char *buf = (char *)calloc(need + 1, 1);
    if (!buf) return -1;
    unsigned at = 0, cap = need + 1;
    list_app_str(buf, cap, &at, NE_LIST_MAGIC);
    list_app_ch(buf, cap, &at, '\t');
    list_app_u(buf, cap, &at, (unsigned)in->first_n);
    list_app_ch(buf, cap, &at, '\t');
    list_app_i(buf, cap, &at, in->first_more);
    list_app_ch(buf, cap, &at, '\t');
    list_app_i(buf, cap, &at, in->more);
    list_app_ch(buf, cap, &at, '\t');
    list_app_u(buf, cap, &at, (unsigned)in->offset);
    list_app_ch(buf, cap, &at, '\t');
    list_app_u(buf, cap, &at, (unsigned)in->truncated);
    list_app_ch(buf, cap, &at, '\t');
    list_app_u(buf, cap, &at, (unsigned)rn);
    list_app_ch(buf, cap, &at, '\t');
    list_app_u(buf, cap, &at, saved);
    list_app_ch(buf, cap, &at, '\t');
    list_app_str(buf, cap, &at, key);
    list_app_ch(buf, cap, &at, '\n');
    for (int i = 0; i < rn; ++i) {
        const ne_row_t *r = &in->rows.v[i];
        list_app_u(buf, cap, &at, r->kind);
        list_app_ch(buf, cap, &at, '\t');
        list_app_u(buf, cap, &at, r->flags);
        list_app_ch(buf, cap, &at, '\t');
        list_app_u(buf, cap, &at, r->duration_ms);
        list_app_ch(buf, cap, &at, '\t');
        list_app_u(buf, cap, &at, r->play_count);
        list_app_ch(buf, cap, &at, '\t');
        list_app_u(buf, cap, &at, r->track_count);
        list_app_ch(buf, cap, &at, '\t');
        list_app_u(buf, cap, &at, r->year);
        list_app_ch(buf, cap, &at, '\t');
        list_app_str(buf, cap, &at, r->id);
        list_app_ch(buf, cap, &at, '\t');
        list_app_str(buf, cap, &at, r->title);
        list_app_ch(buf, cap, &at, '\t');
        list_app_str(buf, cap, &at, r->sub);
        list_app_ch(buf, cap, &at, '\t');
        list_app_str(buf, cap, &at, r->album);
        list_app_ch(buf, cap, &at, '\t');
        list_app_str(buf, cap, &at, r->art);
        list_app_ch(buf, cap, &at, '\n');
    }
    if (at != need) {
        free(buf);
        return -1;
    }
    char path[NE_LIST_PATH];
    list_path(key, path, sizeof path);
    int existed = 0;
    unsigned oldsz = 0;
    if (nl_cap.valid) {
        unsigned st[40];
        memset(st, 0, sizeof st);
        if (__xstat(3, path, st) == 0) {
            existed = 1;
            oldsz = st[0x30 / 4];
        }
    }
    int rc = m1_card_write(NE_LIST_DIR, path, buf, at, (const void *)0, 0);
    free(buf);
    if (rc < 0) {
        nl_cap.valid = 0;
        return -1;
    }
    if (nl_cap.valid) {
        int files = nl_cap.files + (existed ? 0 : 1);
        unsigned long long bytes = nl_cap.bytes - (existed && oldsz <= nl_cap.bytes ? oldsz : 0) + at;
        if (files <= NE_LIST_MAX_ENTRIES && bytes <= NE_LIST_MAX_TOTAL) {
            nl_cap.files = files;
            nl_cap.bytes = bytes;
            return 0;
        }
    }
    list_trim(path, at);
    return 0;
}

void ne_list_free(ne_list_cache_t *c) {
    if (!c) return;
    ne_rows_free(&c->rows);
    memset(c, 0, sizeof *c);
}

static int nl_owner_get_locked(char *uid, unsigned cap) {
    if (uid && cap) uid[0] = 0;
    if (!uid || !cap || !m1_card_mounted()) return 0;
    unsigned n = 0;
    char *buf = m1_read_file(NE_LIST_DIR "/owner", NE_LIST_OWNER_READ, &n);
    if (!buf) return 0;
    if (n == 0 || n > NE_ID) {
        free(buf);
        return 0;
    }
    if (buf[n - 1] == '\n') --n;
    if (n == 0 || n >= NE_ID) {
        free(buf);
        return 0;
    }
    for (unsigned i = 0; i < n; ++i) {
        unsigned char c = (unsigned char)buf[i];
        if (c < 0x21 || c > 0x7e) {
            free(buf);
            return 0;
        }
    }
    if (n + 1 > cap) {
        free(buf);
        return 0;
    }
    for (unsigned i = 0; i < n; ++i) uid[i] = buf[i];
    uid[n] = 0;
    free(buf);
    return 1;
}

static int nl_owner_set_locked(const char *uid) {
    if (!list_uid_ok(uid) || !m1_card_mounted()) return -1;
    char old[NE_ID];
    if (nl_owner_get_locked(old, sizeof old)) {
        if (ls_same(old, uid)) return 0;
        nl_clear_locked();
    }
    int rc = m1_card_write(NE_LIST_DIR, NE_LIST_DIR "/owner", uid, ls_len(uid), "\n", 1);
    return rc < 0 ? -1 : 0;
}

static void nl_clear_locked(void) {
    nl_cap.valid = 0;
    if (!m1_card_mounted()) return;
    void *d = opendir(NE_LIST_DIR);
    if (!d) return;
    char *e;
    while ((e = readdir(d)) != (char *)0) {
        const char *nm = e + NE_LIST_DNAME;
        if (!nm[0] || ls_same(nm, ".") || ls_same(nm, "..")) continue;
        char p[NE_LIST_PATH];
        if (list_join(nm, p, sizeof p)) unlink(p);
    }
    closedir(d);
}

int ne_list_load(const char *key, ne_list_cache_t *out) {
    if (!out) return 0;
    nl_lock();
    int r = nl_load_locked(key, out);
    nl_unlock();
    return r;
}

int ne_list_save(const char *key, const ne_list_cache_t *in) {
    nl_lock();
    int r = nl_save_locked(key, in);
    nl_unlock();
    return r;
}

int ne_list_owner_get(char *uid, unsigned cap) {
    nl_lock();
    int r = nl_owner_get_locked(uid, cap);
    nl_unlock();
    return r;
}

int ne_list_owner_set(const char *uid) {
    nl_lock();
    int r = nl_owner_set_locked(uid);
    nl_unlock();
    return r;
}

void ne_list_remove(const char *key) {
    if (!key || !key[0]) return;
    nl_lock();
    char path[NE_LIST_PATH];
    list_path(key, path, sizeof path);
    if (m1_card_mounted()) unlink(path);
    nl_cap.valid = 0;
    nl_unlock();
}

void ne_list_clear(void) {
    nl_lock();
    nl_clear_locked();
    nl_unlock();
}
