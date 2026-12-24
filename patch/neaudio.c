/* NetEase Cloud Music offline audio cache (patch/neaudio.c, docs/modules/netease.md "Offline cache"): a card directory of complete audio files and an atomic text index,
 * a 2 GiB cap with persistent least-recently-used eviction, and one detached serial HTTPS download worker. The UI thread owns the index and all file decisions; the worker
 * only fetches into a .part file and hands the result back through ne_cache_step. */
#include "offsets.inc"
#include "stock.h"
#include "common.h"
#include "home.h"
#include "curlopts.h"
#include "net.h"
#include "netfile.h"
#include "neapi.h"
#include "neplay.h"
#include "neaudio.h"
#include "necover.h"
#include "nestream.h"
#include "streamtap.h"

#define NE_DNAME 11 /* struct dirent (MIPS o32): d_name at 11 */
#define NE_CACHE_LINE 1024
#define NE_CACHE_FIELDS 11

typedef struct {
    ne_cache_ent_t ent;
    unsigned size;
    unsigned long long cap;
    unsigned duration_ms, priority, gen;
    char url[NE_URL_MAX];
    char level[16], type[8], path[NE_AUDIO_PATH], part[NE_AUDIO_PATH + 8];
} cache_job_t;

static struct {
    unsigned mu[8];
    cache_job_t job, want, result;
    unsigned result_size;
    int running, cancel, have_want, have_result, result_ok;
    unsigned gen;
    char fail_id[NE_ID], saved_id[NE_ID];
} cw __attribute__((section(".scratch")));

static struct {
    ne_cache_ent_t *ce;
    int cn, cloaded, nprotect;
    unsigned next_seq;
    char protect_cur[NE_ID];
    char protect_ids[NE_QUEUE_MAX][NE_ID];
} cs __attribute__((section(".scratch")));
#define ce cs.ce
#define cn cs.cn
#define cloaded cs.cloaded
#define next_seq cs.next_seq
#define protect_cur cs.protect_cur
#define protect_ids cs.protect_ids
#define nprotect cs.nprotect

static void c_copy(char *d, unsigned cap, const char *s) {
    unsigned n = 0;
    if (!cap) return;
    if (s)
        while (s[n] && n + 1 < cap) {
            unsigned char c = (unsigned char)s[n];
            if (c < 0x20 || c == 0x7f) c = ' ';
            d[n++] = (char)c;
        }
    d[n] = 0;
}

static unsigned c_len(const char *s) {
    unsigned n = 0;
    while (s && s[n]) ++n;
    return n;
}

static int c_same(const char *a, const char *b) {
    unsigned i = 0;
    if (!a || !b) return 0;
    while (a[i] && a[i] == b[i]) ++i;
    return a[i] == b[i];
}

static int c_has_prefix(const char *s, const char *p) {
    unsigned i = 0;
    if (!s || !p) return 0;
    while (p[i] && s[i] == p[i]) ++i;
    return p[i] == 0;
}

/* The cache worker fetches only https: plain-HTTP NetEase CDN URLs (the endpoint's real answers) are upgraded to https. */
static int c_cache_url(const char *u, char *out, unsigned cap) {
    if (!u || !out || !cap) return 0;
    unsigned n = 0;
    while (u[n]) ++n;
    unsigned skip;
    if (n >= 8 && (u[4] | 32) == 's' && u[5] == ':' && u[6] == '/' && u[7] == '/')
        skip = 8;
    else if (n >= 7 && u[4] == ':' && u[5] == '/' && u[6] == '/')
        skip = 7;
    else
        return 0;
    if ((u[0] | 32) != 'h' || (u[1] | 32) != 't' || (u[2] | 32) != 't' || (u[3] | 32) != 'p') return 0;
    unsigned rest = n - skip;
    if (!rest || rest >= NE_URL_MAX - 8 || rest + 9 > cap) return 0;
    memcpy(out, "https://", 8);
    memcpy(out + 8, u + skip, rest);
    out[8 + rest] = 0;
    return 1;
}

static int c_id_ok(const char *id) {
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

static void c_app(char *b, unsigned cap, unsigned *at, const char *s) {
    if (!b || !at) return;
    while (s && *s && *at + 1 < cap) b[(*at)++] = *s++;
    if (*at < cap) b[*at] = 0;
}

static void c_app_u(char *b, unsigned cap, unsigned *at, unsigned v) {
    char t[12];
    int n = 0;
    if (!v) {
        c_app(b, cap, at, "0");
        return;
    }
    while (v && n < (int)sizeof t) t[n++] = (char)('0' + v % 10), v /= 10;
    while (n > 0 && *at + 1 < cap) b[(*at)++] = t[--n];
    if (*at < cap) b[*at] = 0;
}

static int c_parse_u(const char *s, unsigned *out) {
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

int ne_cache_mode(void) {
    int c = set_read(NE_CACHE_FILE, '1');
    if (c == '0' || c == '1' || c == '2') return c - '0';
    return NE_CACHE_BACKGROUND;
}

const char *ne_cache_mode_key(int mode) {
    if (mode == NE_CACHE_OFF) return "Off";
    if (mode == NE_CACHE_BEFORE) return "Before Play";
    return "While Playing";
}

static int cache_save(void);
static void cache_load(void);
static int cache_make_room(unsigned long long need, int need_slot, unsigned long long *cap_out);
static int work_spawn(void);

int ne_cache_set(int mode) {
    if (mode < NE_CACHE_OFF || mode > NE_CACHE_BEFORE) return -1;
    int old = ne_cache_mode();
    if (home_set_digit(NE_CACHE_FILE, mode, NE_CACHE_BEFORE) < 0) return -1;
    if (mode != old) ne_cache_cancel();
    return mode;
}

int ne_cache_path_for(const char *song_id, const char *type, char *out, unsigned cap) {
    char ext[8];
    unsigned en = 0, i;
    if (!out || !cap || !c_id_ok(song_id)) return 0;
    if (type) {
        for (i = 0; type[i] && en < sizeof ext - 1; ++i) {
            unsigned char c = (unsigned char)type[i];
            if (c >= 'A' && c <= 'Z') c = (unsigned char)(c + 32);
            if ((c >= 'a' && c <= 'z') || (c >= '0' && c <= '9'))
                ext[en++] = (char)c;
            else
                break;
        }
    }
    if (!en) {
        ext[en++] = 'm';
        ext[en++] = 'p';
        ext[en++] = '3';
    }
    ext[en] = 0;
    unsigned at = 0;
    c_app(out, cap, &at, NE_AUDIO_DIR "/");
    c_app(out, cap, &at, song_id);
    c_app(out, cap, &at, ".");
    c_app(out, cap, &at, ext);
    if (at == 0 || at >= cap || at >= NE_AUDIO_PATH) {
        out[0] = 0;
        return 0;
    }
    return 1;
}

int ne_cache_path_ours(const char *path) {
    if (!path || !c_has_prefix(path, NE_AUDIO_DIR "/")) return 0;
    const char *name = path + c_len(NE_AUDIO_DIR) + 1;
    if (!name[0]) return 0;
    for (const char *p = name; *p; ++p)
        if (*p == '/') return 0;
    return !c_same(name, "index") && !c_same(name, "index.tmp");
}

static void cache_cleanup_orphans(void) {
    if (!m1_card_mounted()) return;
    void *d = opendir(NE_AUDIO_DIR);
    if (!d) return;
    char *e;
    while ((e = readdir(d)) != (char *)0) {
        const char *nm = e + NE_DNAME;
        if (!nm[0] || c_same(nm, ".") || c_same(nm, "..") || c_same(nm, "index") || c_same(nm, "index.tmp")) continue;
        unsigned l = c_len(nm);
        char full[NE_AUDIO_PATH + 64];
        unsigned at = 0;
        c_app(full, sizeof full, &at, NE_AUDIO_DIR "/");
        c_app(full, sizeof full, &at, nm);
        if (l > 5 && c_same(nm + l - 5, ".part")) {
            unlink(full);
            continue;
        }
        int found = 0;
        for (int i = 0; i < cn; ++i)
            if (c_same(ce[i].file, nm)) {
                found = 1;
                break;
            }
        if (!found) unlink(full);
    }
    closedir(d);
}

static int cache_line_fields(char *line, char **f) {
    int n = 0;
    char *p = line;
    f[n++] = p;
    for (; *p; ++p) {
        if (*p == '\t') {
            if (n >= NE_CACHE_FIELDS) return 0;
            *p = 0;
            f[n++] = p + 1;
        } else if ((unsigned char)*p < 0x20 || (unsigned char)*p == 0x7f) {
            return 0;
        }
    }
    return n == NE_CACHE_FIELDS ? n : 0;
}

static int cache_parse_line(char *line) {
    char *f[NE_CACHE_FIELDS];
    if (cache_line_fields(line, f) != NE_CACHE_FIELDS) return 0;
    unsigned last_used, saved_seq, size, dur;
    if (!c_parse_u(f[0], &last_used) || !c_parse_u(f[1], &saved_seq) || !c_parse_u(f[2], &size) ||
        !c_parse_u(f[3], &dur) || !c_id_ok(f[4]) || !f[5][0])
        return 0;
    char path[NE_AUDIO_PATH];
    if (!ne_cache_path_for(f[4], f[10], path, sizeof path) || access(path, F_OK) != 0) return 0;
    for (int i = 0; i < cn; ++i)
        if (c_same(ce[i].song_id, f[4])) return 0;
    if (cn >= NE_AUDIO_MAX_ENTRIES) return 0;
    ne_cache_ent_t *en = &ce[cn];
    memset(en, 0, sizeof *en);
    c_copy(en->song_id, sizeof en->song_id, f[4]);
    c_copy(en->title, sizeof en->title, f[5]);
    c_copy(en->sub, sizeof en->sub, f[6]);
    c_copy(en->album, sizeof en->album, f[7]);
    c_copy(en->art, sizeof en->art, f[8]);
    c_copy(en->level, sizeof en->level, f[9]);
    c_copy(en->type, sizeof en->type, f[10]);
    c_copy(en->path, sizeof en->path, path);
    const char *base = en->path;
    for (const char *p = en->path; *p; ++p)
        if (*p == '/') base = p + 1;
    c_copy(en->file, sizeof en->file, base);
    en->size = size;
    en->duration_ms = dur;
    en->last_used = last_used;
    en->saved_seq = saved_seq;
    if (last_used + 1 > next_seq && last_used < 0xfffffff0u) next_seq = last_used + 1;
    if (saved_seq + 1 > next_seq && saved_seq < 0xfffffff0u) next_seq = saved_seq + 1;
    cn++;
    return 1;
}

static void cache_prune_covers(void) {
    if (!ce || cn <= 0) {
        ne_cached_cover_prune((const char *const *)0, 0);
        return;
    }
    const char **urls = (const char **)calloc((unsigned)cn, sizeof *urls);
    if (!urls) return;
    int n = 0;
    for (int i = 0; i < cn; ++i)
        if (ce[i].art[0]) urls[n++] = ce[i].art;
    ne_cached_cover_prune((const char *const *)urls, n);
    free(urls);
}

static void cache_load(void) {
    if (cloaded) return;
    if (!m1_card_mounted()) return;
    cloaded = 1;
    cn = 0;
    next_seq = 1;
    ce = (ne_cache_ent_t *)calloc(NE_AUDIO_MAX_ENTRIES, sizeof *ce);
    if (!ce) {
        cloaded = 0;
        return;
    }
    unsigned n = 0;
    char *buf = m1_read_file(NE_AUDIO_INDEX, NE_AUDIO_INDEX_MAX, &n);
    int dirty = buf != (char *)0;
    if (buf && n > 0 && n < NE_AUDIO_INDEX_MAX) {
        char *p = buf, *end = buf + n;
        char *nl = p;
        while (nl < end && *nl != '\n') ++nl;
        int header_ok = 0;
        if (nl < end && (unsigned)(nl - p) >= 6 && p[0] == 'M' && p[1] == '1' && p[2] == 'N' && p[3] == 'A' &&
            p[4] == '1' && p[5] == ' ') {
            char *q = p + 6;
            unsigned ns = 0;
            header_ok = 1;
            while (q < nl) {
                if (*q < '0' || *q > '9' || ns > 429496729u) {
                    header_ok = 0;
                    break;
                }
                ns = ns * 10 + (unsigned)(*q - '0');
                ++q;
            }
            if (header_ok && ns > next_seq) next_seq = ns;
        }
        if (header_ok) {
            p = nl + 1;
            while (p < end) {
                nl = p;
                while (nl < end && *nl != '\n') ++nl;
                unsigned len = (unsigned)(nl - p);
                if (len > 0 && len < NE_CACHE_LINE) {
                    char line[NE_CACHE_LINE];
                    memcpy(line, p, len);
                    line[len] = 0;
                    if (len && line[len - 1] == '\r') line[len - 1] = 0;
                    cache_parse_line(line);
                }
                p = nl < end ? nl + 1 : end;
            }
        }
    }
    if (buf) free(buf);
    cache_cleanup_orphans();
    cache_prune_covers();
    if (dirty) cache_save();
}

static int cache_save(void) {
    if (!cloaded || !ce) return -1;
    if (!m1_card_mounted()) return -1;
    unsigned cap = 64u + (unsigned)cn * 900u;
    if (cap > NE_AUDIO_INDEX_MAX) return -1;
    char *buf = (char *)calloc(cap, 1);
    if (!buf) return -1;
    unsigned at = 0;
    c_app(buf, cap, &at, "M1NA1 ");
    c_app_u(buf, cap, &at, next_seq);
    c_app(buf, cap, &at, "\n");
    for (int i = 0; i < cn; ++i) {
        ne_cache_ent_t *e = &ce[i];
        c_app_u(buf, cap, &at, e->last_used);
        c_app(buf, cap, &at, "\t");
        c_app_u(buf, cap, &at, e->saved_seq);
        c_app(buf, cap, &at, "\t");
        c_app_u(buf, cap, &at, e->size);
        c_app(buf, cap, &at, "\t");
        c_app_u(buf, cap, &at, e->duration_ms);
        c_app(buf, cap, &at, "\t");
        c_app(buf, cap, &at, e->song_id);
        c_app(buf, cap, &at, "\t");
        c_app(buf, cap, &at, e->title);
        c_app(buf, cap, &at, "\t");
        c_app(buf, cap, &at, e->sub);
        c_app(buf, cap, &at, "\t");
        c_app(buf, cap, &at, e->album);
        c_app(buf, cap, &at, "\t");
        c_app(buf, cap, &at, e->art);
        c_app(buf, cap, &at, "\t");
        c_app(buf, cap, &at, e->level);
        c_app(buf, cap, &at, "\t");
        c_app(buf, cap, &at, e->type);
        c_app(buf, cap, &at, "\n");
    }
    if (at == 0 || at >= cap) {
        free(buf);
        return -1;
    }
    int rc = m1_card_write(NE_AUDIO_DIR, NE_AUDIO_INDEX, buf, at, (const void *)0, 0);
    free(buf);
    return rc < 0 ? -1 : 0;
}

static int cache_find(const char *song_id) {
    if (!song_id || !song_id[0]) return -1;
    for (int i = 0; i < cn; ++i)
        if (c_same(ce[i].song_id, song_id)) return i;
    return -1;
}

static void cache_drop(int i) {
    if (i < 0 || i >= cn) return;
    char art[NE_ART];
    c_copy(art, sizeof art, ce[i].art);
    for (int k = i + 1; k < cn; ++k) ce[k - 1] = ce[k];
    cn--;
    if (art[0]) {
        int used = 0;
        for (int k = 0; k < cn; ++k)
            if (c_same(ce[k].art, art)) {
                used = 1;
                break;
            }
        if (!used) ne_cached_cover_remove(art);
    }
}

int ne_cache_lookup(const char *song_id, ne_cache_ent_t *out) {
    cache_load();
    if (!ce || !song_id || !song_id[0] || !m1_card_mounted()) return 0;
    int i = cache_find(song_id);
    if (i < 0) return 0;
    if (access(ce[i].path, F_OK) != 0) {
        cache_drop(i);
        cache_save();
        return 0;
    }
    if (out) *out = ce[i];
    return 1;
}

int ne_cache_touch(const char *song_id) {
    cache_load();
    if (!ce || !m1_card_mounted()) return 0;
    int i = cache_find(song_id);
    if (i < 0) return 0;
    ce[i].last_used = next_seq++;
    if (next_seq == 0) next_seq = 1;
    return cache_save() == 0 ? 1 : 0;
}

unsigned long long ne_cache_total(void) {
    cache_load();
    if (!ce || !m1_card_mounted()) return 0;
    unsigned long long total = 0;
    for (int i = 0; i < cn; ++i) total += ce[i].size;
    return total;
}

int ne_cache_remove(const char *song_id) {
    cache_load();
    if (!ce || !m1_card_mounted()) return 0;
    int i = cache_find(song_id);
    if (i < 0) return 0;
    unlink(ce[i].path);
    cache_drop(i);
    cache_save();
    return 1;
}

int ne_cache_rows(ne_rows_t *out) {
    if (!out) return 0;
    out->v = (ne_row_t *)0;
    out->n = 0;
    out->truncated = 0;
    out->more = 0;
    out->raw_n = 0;
    cache_load();
    if (!ce || !m1_card_mounted()) return 0;
    int dropped = 0;
    for (int i = 0; i < cn;) {
        if (access(ce[i].path, F_OK) != 0) {
            cache_drop(i);
            dropped = 1;
        } else
            ++i;
    }
    if (dropped) cache_save();
    for (int i = 1; i < cn; ++i) {
        ne_cache_ent_t e = ce[i];
        int j = i - 1;
        while (j >= 0 &&
               (ce[j].last_used < e.last_used || (ce[j].last_used == e.last_used && ce[j].saved_seq < e.saved_seq))) {
            ce[j + 1] = ce[j];
            --j;
        }
        ce[j + 1] = e;
    }
    if (cn <= 0) return 0;
    out->v = (ne_row_t *)calloc((unsigned)cn, sizeof *out->v);
    if (!out->v) return 0;
    out->n = cn;
    for (int i = 0; i < cn; ++i) {
        ne_row_t *r = &out->v[i];
        memset(r, 0, sizeof *r);
        r->kind = NE_ROW_SONG;
        c_copy(r->id, sizeof r->id, ce[i].song_id);
        c_copy(r->title, sizeof r->title, ce[i].title);
        c_copy(r->sub, sizeof r->sub, ce[i].sub);
        c_copy(r->album, sizeof r->album, ce[i].album);
        c_copy(r->art, sizeof r->art, ce[i].art);
        r->duration_ms = ce[i].duration_ms;
    }
    return out->n;
}

void ne_cache_protect_set(const char *current_id, const char *const *ids, int n) {
    protect_cur[0] = 0;
    if (current_id) c_copy(protect_cur, sizeof protect_cur, current_id);
    nprotect = 0;
    if (!ids || n <= 0) return;
    for (int i = 0; i < n && nprotect < NE_QUEUE_MAX; ++i) {
        if (!ids[i] || !ids[i][0]) continue;
        int dup = 0;
        for (int k = 0; k < nprotect; ++k)
            if (c_same(protect_ids[k], ids[i])) {
                dup = 1;
                break;
            }
        if (!dup) c_copy(protect_ids[nprotect++], sizeof protect_ids[0], ids[i]);
    }
}

static int cache_protected(const char *id) {
    if (!id || !id[0]) return 0;
    if (protect_cur[0] && c_same(protect_cur, id)) return 1;
    for (int i = 0; i < nprotect; ++i)
        if (c_same(protect_ids[i], id)) return 1;
    return 0;
}

static int cache_evict_one(void) {
    int victim = -1;
    for (int i = 0; i < cn; ++i) {
        if (cache_protected(ce[i].song_id)) continue;
        if (victim < 0 || ce[i].last_used < ce[victim].last_used ||
            (ce[i].last_used == ce[victim].last_used && ce[i].saved_seq < ce[victim].saved_seq))
            victim = i;
    }
    if (victim < 0) return 0;
    unlink(ce[victim].path);
    cache_drop(victim);
    return 1;
}

static int cache_make_room(unsigned long long need, int need_slot, unsigned long long *cap_out) {
    cache_load();
    if (!ce) return 0;
    if (need > NE_AUDIO_FILE_MAX) return 0;
    unsigned long long total = ne_cache_total();
    int removed = 0;
    while (total >= NE_AUDIO_MAX || need > (unsigned long long)NE_AUDIO_MAX - total ||
           (need_slot && cn >= NE_AUDIO_MAX_ENTRIES)) {
        if (!cache_evict_one()) {
            if (removed) cache_save();
            return 0;
        }
        removed = 1;
        total = ne_cache_total();
    }
    if (removed && cache_save() != 0) return 0;
    unsigned long long cap = (unsigned long long)NE_AUDIO_MAX - total;
    if (cap > NE_AUDIO_FILE_MAX) cap = NE_AUDIO_FILE_MAX;
    if (cap == 0) return 0;
    if (cap_out) *cap_out = cap;
    return 1;
}

static void cache_adopt_cleanup(const char *part_path, const char *done_path) {
    if (part_path) unlink(part_path);
    if (done_path) unlink(done_path);
}

int ne_cache_adopt_stream(const ne_cache_ent_t *meta, const char *url, const streamtap_done_t *done,
                          const char *part_path, const char *done_path) {
    char path[NE_AUDIO_PATH];
    if (!meta || !url || !url[0] || !done || !part_path || !done_path) {
        cache_adopt_cleanup(part_path, done_path);
        return 0;
    }
    if (!m1_card_mounted() || !c_id_ok(meta->song_id) || !meta->song_id[0] ||
        !ne_cache_path_for(meta->song_id, meta->type, path, sizeof path))
        goto fail;
    int magic_ok = 1;
    for (unsigned i = 0; i < sizeof done->magic; ++i)
        if (done->magic[i] != STREAMTAP_DONE_MAGIC[i]) {
            magic_ok = 0;
            break;
        }
    if (!magic_ok || !done->gen || !done->size || done->size > NE_AUDIO_FILE_MAX ||
        done->url_hash != st_url_hash(url) || done->url[STREAMTAP_URL_MAX - 1] != 0 || !c_same(done->url, url) ||
        (meta->size && meta->size != done->size))
        goto fail;
    if (ne_cache_lookup(meta->song_id, (ne_cache_ent_t *)0)) goto fail;
    unsigned n = 0;
    char *head = m1_read_file(part_path, 4, &n);
    int bad = !head || !n || head[0] == '<' || head[0] == '{' || head[0] == '[';
    if (head) free(head);
    if (bad) goto fail;
    int pfd = open(part_path, O_RDONLY, 0);
    long actual = pfd >= 0 ? lseek(pfd, 0, 2) : -1;
    if (pfd >= 0) close(pfd);
    if (actual < 0 || (unsigned long long)actual != done->size) goto fail;
    cache_load();
    unsigned long long before = ne_cache_total(), cap = 0;
    int room = cache_make_room(done->size, 1, &cap);
    unsigned long long after = ne_cache_total();
    if (before > after) ne_stream_budget_add((unsigned)(before - after));
    if (!room || done->size > cap) goto fail;
    if (rename(part_path, path) != 0) goto fail;
    net_sync_dir(NE_AUDIO_DIR);
    if (!ce || cn >= NE_AUDIO_MAX_ENTRIES) {
        unlink(path);
        goto fail;
    }
    ne_cache_ent_t *e = &ce[cn];
    memset(e, 0, sizeof *e);
    c_copy(e->song_id, sizeof e->song_id, meta->song_id);
    c_copy(e->title, sizeof e->title, meta->title);
    c_copy(e->sub, sizeof e->sub, meta->sub);
    c_copy(e->album, sizeof e->album, meta->album);
    c_copy(e->art, sizeof e->art, meta->art);
    c_copy(e->level, sizeof e->level, meta->level);
    c_copy(e->type, sizeof e->type, meta->type);
    c_copy(e->path, sizeof e->path, path);
    const char *base = e->path;
    for (const char *p = e->path; *p; ++p)
        if (*p == '/') base = p + 1;
    c_copy(e->file, sizeof e->file, base);
    e->size = done->size;
    e->duration_ms = meta->duration_ms;
    e->saved_seq = next_seq++;
    e->last_used = next_seq++;
    if (next_seq == 0) next_seq = 1;
    cn++;
    if (cache_save() != 0) {
        cn--;
        unlink(path);
        goto fail;
    }
    pthread_mutex_lock(cw.mu);
    c_copy(cw.saved_id, sizeof cw.saved_id, e->song_id);
    pthread_mutex_unlock(cw.mu);
    char cover_path[96];
    ne_cached_cover_get(e->art, cover_path, sizeof cover_path);
    unlink(done_path);
    return 1;
fail:
    cache_adopt_cleanup(part_path, done_path);
    return 0;
}

static void cache_job_from(cache_job_t *j, const ne_cache_ent_t *m, const char *url, const char *type,
                           unsigned url_size, unsigned prio) {
    memset(j, 0, sizeof *j);
    c_copy(j->ent.song_id, sizeof j->ent.song_id, m->song_id);
    c_copy(j->ent.title, sizeof j->ent.title, m->title);
    c_copy(j->ent.sub, sizeof j->ent.sub, m->sub);
    c_copy(j->ent.album, sizeof j->ent.album, m->album);
    c_copy(j->ent.art, sizeof j->ent.art, m->art);
    c_copy(j->type, sizeof j->type, type ? type : "");
    c_copy(j->level, sizeof j->level, m->level);
    c_copy(j->ent.level, sizeof j->ent.level, m->level);
    c_copy(j->ent.type, sizeof j->ent.type, j->type);
    j->ent.duration_ms = m->duration_ms;
    j->duration_ms = m->duration_ms;
    j->size = url_size;
    j->priority = prio;
    c_copy(j->url, sizeof j->url, url);
    ne_cache_path_for(m->song_id, type, j->path, sizeof j->path);
    unsigned at = 0;
    c_app(j->part, sizeof j->part, &at, j->path);
    c_app(j->part, sizeof j->part, &at, ".part");
    c_copy(j->ent.path, sizeof j->ent.path, j->path);
    const char *base = j->path;
    for (const char *p = j->path; *p; ++p)
        if (*p == '/') base = p + 1;
    c_copy(j->ent.file, sizeof j->ent.file, base);
}

typedef struct {
    net_file_t f;
    net_req_t *r;
    int first, bad;
} audio_sink_t;

static unsigned audio_write(char *data, unsigned size, unsigned nmemb, void *user) {
    audio_sink_t *s = (audio_sink_t *)user;
    unsigned long long total = (unsigned long long)size * nmemb;
    if (!s || !total || total > 0xffffffffull) return 0;
    if (net_text_type(net_type(s->r))) {
        s->bad = 1;
        return 0;
    }
    if (s->first) {
        s->first = 0;
        unsigned char c = (unsigned char)data[0];
        if (c == '<' || c == '{' || c == '[') {
            s->bad = 1;
            return 0;
        }
    }
    return net_file_write(&s->f, data, (unsigned)total);
}

static int audio_xfer(void *user, long long dltotal, long long dlnow, long long ultotal, long long ulnow) {
    (void)user;
    (void)dltotal;
    (void)dlnow;
    (void)ultotal;
    (void)ulnow;
    pthread_mutex_lock(cw.mu);
    int cancel = cw.cancel;
    pthread_mutex_unlock(cw.mu);
    return cancel;
}

static void *cache_worker(void *unused) {
    (void)unused;
    cache_job_t j;
    pthread_mutex_lock(cw.mu);
    j = cw.job;
    unsigned gen = j.gen;
    pthread_mutex_unlock(cw.mu);
    int ok = 0;
    unsigned size = 0;
    int fd = -1;
    if (m1_card_mounted()) {
        mkdir(CARD_DIR, 0755);
        mkdir(NE_AUDIO_DIR, 0755);
        if (net_room(NE_AUDIO_DIR, 0) == NET_W_NONE) fd = open(j.part, O_WRONLY | O_CREAT | O_TRUNC, 0644);
    }
    if (fd < 0)
        unlink(j.part);
    else {
        audio_sink_t sink;
        memset(&sink, 0, sizeof sink);
        sink.f.fd = fd;
        sink.f.cap = (unsigned)j.cap;
        sink.f.room = NE_AUDIO_DIR;
        sink.first = 1;
        net_req_t r;
        memset(&r, 0, sizeof r);
        sink.r = &r;
        char type[64];
        memset(type, 0, sizeof type);
        r.url = j.url;
        r.write = audio_write;
        r.wdata = &sink;
        r.xfer = audio_xfer;
        r.xdata = &sink;
        r.type = type;
        r.type_size = sizeof type;
        r.redirs = 3;
        r.connect_s = 10;
        r.total_s = 0;
        r.low_limit = 1;
        r.low_time = 60;
        r.flags = NET_FAIL | NET_HTTPS | NET_NODOWNGRADE;
        int rc = net_perform(&r);
        ok = rc == 0 && r.http == 200 && !sink.bad && sink.f.why == NET_W_NONE && sink.f.written > 0 &&
             !net_text_type(type) && (r.length < 0 || sink.f.written == r.length) &&
             sink.f.written <= (long long)j.cap && sink.f.written <= (long long)NE_AUDIO_FILE_MAX;
        size = ok ? (unsigned)sink.f.written : 0;
        if (!net_file_close(&sink.f)) ok = 0;
        if (!ok) unlink(j.part);
    }
    pthread_mutex_lock(cw.mu);
    cw.result = j;
    cw.result_size = size;
    cw.result_ok = ok;
    cw.running = 0;
    cw.cancel = 0;
    if (gen == cw.gen)
        cw.have_result = 1;
    else
        unlink(j.part);
    pthread_mutex_unlock(cw.mu);
    return (void *)0;
}

static int work_spawn(void) {
    unsigned long th = 0;
    net_init();
    if (pthread_create(&th, (const void *)0, cache_worker, (void *)0)) {
        pthread_mutex_lock(cw.mu);
        cw.running = 0;
        cw.cancel = 0;
        c_copy(cw.fail_id, sizeof cw.fail_id, cw.job.ent.song_id);
        pthread_mutex_unlock(cw.mu);
        return 0;
    }
    pthread_detach(th);
    return 1;
}

int ne_cache_request(const ne_cache_ent_t *meta, const char *url, const char *type, unsigned url_size,
                     unsigned priority) {
    char secure_url[NE_URL_MAX];
    if (!meta || !c_id_ok(meta->song_id) || !url || c_len(url) >= NE_URL_MAX ||
        !c_cache_url(url, secure_url, sizeof secure_url))
        return 0;
    if (ne_cache_mode() == NE_CACHE_OFF || home_off() || !m1_card_mounted() || get_wifisignal() <= 0 ||
        ne_api_guard() != NE_OK)
        return 0;
    if (url_size > NE_AUDIO_FILE_MAX) return 0;
    if (ne_cache_lookup(meta->song_id, (ne_cache_ent_t *)0)) return 0;
    cache_job_t j;
    cache_job_from(&j, meta, secure_url, type, url_size, priority);
    if (!j.path[0]) return 0;
    unsigned long long cap = 0;
    if (!cache_make_room(url_size, 1, &cap)) return 0;
    j.cap = cap;
    pthread_mutex_lock(cw.mu);
    if (cw.running) {
        if (c_same(cw.job.ent.song_id, meta->song_id)) {
            if (priority > cw.job.priority) cw.job.priority = priority;
            pthread_mutex_unlock(cw.mu);
            return 1;
        }
        if (priority >= cw.job.priority) {
            cw.cancel = 1;
            cw.gen++;
            if (cw.gen == 0) cw.gen = 1;
            cw.want = j;
            cw.have_want = 1;
            pthread_mutex_unlock(cw.mu);
            return 1;
        }
        if (!cw.have_want || priority >= cw.want.priority) {
            cw.want = j;
            cw.have_want = 1;
        }
        pthread_mutex_unlock(cw.mu);
        return 1;
    }
    j.gen = cw.gen;
    cw.job = j;
    cw.running = 1;
    cw.cancel = 0;
    pthread_mutex_unlock(cw.mu);
    if (!work_spawn()) return 0;
    return 1;
}

void ne_cache_step(unsigned now_ms) {
    (void)now_ms;
    cache_load();
    cache_job_t res;
    int have = 0, ok = 0;
    unsigned size = 0;
    pthread_mutex_lock(cw.mu);
    if (cw.have_result) {
        res = cw.result;
        ok = cw.result_ok;
        size = cw.result_size;
        cw.have_result = 0;
        have = 1;
    }
    unsigned gen = cw.gen;
    pthread_mutex_unlock(cw.mu);
    if (have) {
        int applied = 0;
        if (res.gen == gen) {
            if (ok && ce && cache_find(res.ent.song_id) < 0) {
                unsigned long long total = ne_cache_total();
                if ((unsigned long long)size <= NE_AUDIO_MAX && total <= (unsigned long long)NE_AUDIO_MAX - size &&
                    cn < NE_AUDIO_MAX_ENTRIES) {
                    if (rename(res.part, res.path) == 0) {
                        net_sync_dir(NE_AUDIO_DIR);
                        ne_cache_ent_t *e = &ce[cn];
                        *e = res.ent;
                        e->size = size;
                        e->saved_seq = next_seq++;
                        e->last_used = next_seq++;
                        if (next_seq == 0) next_seq = 1;
                        cn++;
                        if (cache_save() == 0) {
                            applied = 1;
                            pthread_mutex_lock(cw.mu);
                            c_copy(cw.saved_id, sizeof cw.saved_id, res.ent.song_id);
                            pthread_mutex_unlock(cw.mu);
                            char cover_path[96];
                            ne_cached_cover_get(e->art, cover_path, sizeof cover_path);
                        } else {
                            cn--;
                            unlink(res.path);
                        }
                    }
                }
            }
            if (!applied) {
                unlink(res.part);
                pthread_mutex_lock(cw.mu);
                c_copy(cw.fail_id, sizeof cw.fail_id, res.ent.song_id);
                pthread_mutex_unlock(cw.mu);
            }
        } else {
            unlink(res.part);
        }
    }
    pthread_mutex_lock(cw.mu);
    int want_ready = !cw.running && cw.have_want;
    cache_job_t wj;
    if (want_ready) {
        wj = cw.want;
        cw.have_want = 0;
    }
    pthread_mutex_unlock(cw.mu);
    if (want_ready && !ne_cache_lookup(wj.ent.song_id, (ne_cache_ent_t *)0)) {
        unsigned long long cap = 0;
        int can = cache_make_room(wj.size, 1, &cap);
        if (can) {
            wj.cap = cap;
            pthread_mutex_lock(cw.mu);
            wj.gen = cw.gen;
            cw.job = wj;
            cw.cancel = 0;
            cw.running = 1;
            pthread_mutex_unlock(cw.mu);
            if (!work_spawn()) {
                pthread_mutex_lock(cw.mu);
                cw.running = 0;
                c_copy(cw.fail_id, sizeof cw.fail_id, wj.ent.song_id);
                pthread_mutex_unlock(cw.mu);
            }
        } else {
            pthread_mutex_lock(cw.mu);
            c_copy(cw.fail_id, sizeof cw.fail_id, wj.ent.song_id);
            pthread_mutex_unlock(cw.mu);
        }
    }
}

void ne_cache_cancel(void) {
    char drop[NE_AUDIO_PATH + 8];
    int had = 0;
    drop[0] = 0;
    pthread_mutex_lock(cw.mu);
    cw.gen++;
    if (cw.gen == 0) cw.gen = 1;
    cw.cancel = 1;
    cw.have_want = 0;
    if (cw.running) {
        c_copy(drop, sizeof drop, cw.job.part);
        had = 1;
    }
    if (cw.have_result) {
        if (!had) c_copy(drop, sizeof drop, cw.result.part);
        had = 1;
        cw.have_result = 0;
        cw.result_ok = 0;
    }
    cw.fail_id[0] = 0;
    cw.saved_id[0] = 0;
    pthread_mutex_unlock(cw.mu);
    if (had && drop[0]) unlink(drop);
    ne_stream_disable();
}

int ne_cache_take_failed(char *song_id, unsigned cap) {
    if (!song_id || !cap) return 0;
    song_id[0] = 0;
    pthread_mutex_lock(cw.mu);
    int has = cw.fail_id[0] != 0;
    if (has) {
        c_copy(song_id, cap, cw.fail_id);
        cw.fail_id[0] = 0;
    }
    pthread_mutex_unlock(cw.mu);
    return has;
}

int ne_cache_take_saved(char *song_id, unsigned cap) {
    if (!song_id || !cap) return 0;
    song_id[0] = 0;
    pthread_mutex_lock(cw.mu);
    int has = cw.saved_id[0] != 0;
    if (has) {
        c_copy(song_id, cap, cw.saved_id);
        cw.saved_id[0] = 0;
    }
    pthread_mutex_unlock(cw.mu);
    return has;
}
