/* NetEase Cloud Music offline audio cache (patch/neaudio.c, docs/modules/netease.md "Offline cache"): a card directory of complete audio files and an atomic text index,
 * a 2 GiB cap with persistent least-recently-used eviction. The UI thread owns the index and all file decisions; hciplayer's stream tap writes parts that are adopted here. */
#include "offsets.inc"
#include "stock.h"
#include "common.h"
#include "home.h"
#include "netfile.h"
#include "neplay.h"
#include "neaudio.h"
#include "necover.h"
#include "nestream.h"
#include "streamtap.h"

#define NE_DNAME 11 /* struct dirent (MIPS o32): d_name at 11 */
#define NE_CACHE_LINE 1024
#define NE_CACHE_FIELDS 11

static struct {
    unsigned mu[8];
    char saved_id[NE_ID];
} cw __attribute__((section(".scratch")));

static struct {
    ne_cache_ent_t *ce;
    int cn, cloaded, nprotect;
    unsigned next_seq, saved_ms, retry_ms;
    int dirty;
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
#define cache_dirty cs.dirty
#define cache_saved_ms cs.saved_ms
#define cache_retry_ms cs.retry_ms
#define NE_CACHE_FLUSH_MS 60000u
#define NE_CACHE_FAIL_MS 5000u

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
    if (c == '0') return NE_CACHE_OFF;
    if (c == '1' || c == '2')
        return NE_CACHE_BACKGROUND; /* 2: released Before Play, kept as While Playing (temporary, drop later) */
    return NE_CACHE_BACKGROUND;
}

const char *ne_cache_mode_key(int mode) {
    if (mode == NE_CACHE_OFF) return "Off";
    return "While Playing";
}

static int cache_save(void);
static void cache_load(void);
static int cache_make_room(unsigned long long need, int need_slot, unsigned long long *cap_out);

int ne_cache_set(int mode) {
    if (mode < NE_CACHE_OFF || mode > NE_CACHE_BACKGROUND) return -1;
    int old = ne_cache_mode();
    if (home_set_digit(NE_CACHE_FILE, mode, NE_CACHE_BACKGROUND) < 0) return -1;
    if (mode != old) {
        ne_cache_flush((unsigned)time_now_ms(), 1);
        ne_cache_cancel();
    }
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
    int dirty = 0;
    if (buf) {
        dirty = n == 0 || n >= NE_AUDIO_INDEX_MAX;
        if (!dirty) {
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
            if (!header_ok)
                dirty = 1;
            else {
                int bad = 0;
                p = nl + 1;
                while (p < end) {
                    nl = p;
                    while (nl < end && *nl != '\n') ++nl;
                    unsigned len = (unsigned)(nl - p);
                    if (len > 0) {
                        if (len >= NE_CACHE_LINE) {
                            bad = 1;
                        } else {
                            char line[NE_CACHE_LINE];
                            memcpy(line, p, len);
                            line[len] = 0;
                            if (line[len - 1] == '\r') line[len - 1] = 0;
                            if (!cache_parse_line(line)) bad = 1;
                        }
                    }
                    p = nl < end ? nl + 1 : end;
                }
                dirty = bad;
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
    if (i != cn - 1) memcpy(&ce[i], &ce[cn - 1], sizeof ce[i]);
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
        cache_dirty = 0;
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
    int rc = cache_save();
    if (rc == 0) {
        cache_dirty = 0;
        cache_saved_ms = (unsigned)time_now_ms();
        cache_retry_ms = 0;
    } else {
        cache_dirty = 1;
        cache_retry_ms = (unsigned)time_now_ms() + NE_CACHE_FAIL_MS;
    }
    return rc == 0 ? 1 : 0;
}

int ne_cache_touch_lazy(const char *song_id) {
    cache_load();
    if (!ce || !m1_card_mounted()) return 0;
    int i = cache_find(song_id);
    if (i < 0) return 0;
    ce[i].last_used = next_seq++;
    if (next_seq == 0) next_seq = 1;
    cache_dirty = 1;
    return 1;
}

void ne_cache_flush(unsigned now_ms, int force) {
    if (!cache_dirty || !cloaded || !ce || !m1_card_mounted()) return;
    if (!force && cache_saved_ms && (unsigned)(now_ms - cache_saved_ms) < NE_CACHE_FLUSH_MS) return;
    if (!force && cache_retry_ms && (int)(now_ms - cache_retry_ms) < 0) return;
    if (cache_save() == 0) {
        cache_saved_ms = now_ms;
        cache_retry_ms = 0;
        cache_dirty = 0;
    } else {
        cache_retry_ms = now_ms + NE_CACHE_FAIL_MS;
    }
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
    unsigned size = ce[i].size;
    unlink(ce[i].path);
    cache_drop(i);
    cache_save();
    cache_dirty = 0;
    if (size) ne_stream_budget_add(size);
    return 1;
}

int ne_cache_clear(void) {
    if (!m1_card_mounted()) return -1;
    cache_load();
    if (!ce) return -1;
    unsigned long long before = 0;
    int removed = cn;
    for (int i = 0; i < cn; ++i) {
        before += ce[i].size;
        unlink(ce[i].path);
        if (ce[i].art[0]) ne_cached_cover_remove(ce[i].art);
    }
    cn = 0;
    cache_prune_covers();
    cache_saved_ms = 0;
    cache_retry_ms = 0;
    if (cache_save() != 0) return -1;
    cache_dirty = 0;
    if (before) ne_stream_budget_add((unsigned)before);
    return removed;
}

static int cache_row_cmp(unsigned a, unsigned b) {
    if (ce[a].last_used != ce[b].last_used) return ce[a].last_used > ce[b].last_used ? -1 : 1;
    if (ce[a].saved_seq != ce[b].saved_seq) return ce[a].saved_seq > ce[b].saved_seq ? -1 : 1;
    return a < b ? -1 : a > b ? 1 : 0;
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
    if (dropped) {
        cache_save();
        cache_dirty = 0;
    }
    if (cn <= 0) return 0;
    unsigned *idx = (unsigned *)calloc((unsigned)cn, sizeof *idx);
    if (!idx) return 0;
    for (int i = 0; i < cn; ++i) idx[i] = (unsigned)i;
    cc_heapsort(idx, (unsigned)cn, cache_row_cmp);
    out->v = (ne_row_t *)calloc((unsigned)cn, sizeof *out->v);
    if (!out->v) {
        free(idx);
        return 0;
    }
    out->n = cn;
    for (int i = 0; i < cn; ++i) {
        ne_cache_ent_t *e = &ce[idx[i]];
        ne_row_t *r = &out->v[i];
        memset(r, 0, sizeof *r);
        r->kind = NE_ROW_SONG;
        c_copy(r->id, sizeof r->id, e->song_id);
        c_copy(r->title, sizeof r->title, e->title);
        c_copy(r->sub, sizeof r->sub, e->sub);
        c_copy(r->album, sizeof r->album, e->album);
        c_copy(r->art, sizeof r->art, e->art);
        r->duration_ms = e->duration_ms;
    }
    free(idx);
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

static int cache_evict_one(unsigned *freed) {
    int victim = -1;
    for (int i = 0; i < cn; ++i) {
        if (cache_protected(ce[i].song_id)) continue;
        if (victim < 0 || ce[i].last_used < ce[victim].last_used ||
            (ce[i].last_used == ce[victim].last_used && ce[i].saved_seq < ce[victim].saved_seq))
            victim = i;
    }
    if (victim < 0) return 0;
    unlink(ce[victim].path);
    if (freed) *freed = ce[victim].size;
    cache_drop(victim);
    return 1;
}

static int cache_make_room(unsigned long long need, int need_slot, unsigned long long *cap_out) {
    cache_load();
    if (!ce) return 0;
    if (need > NE_AUDIO_FILE_MAX) return 0;
    unsigned long long total = 0;
    for (int i = 0; i < cn; ++i) total += ce[i].size;
    int removed = 0;
    while (total >= NE_AUDIO_MAX || need > (unsigned long long)NE_AUDIO_MAX - total ||
           (need_slot && cn >= NE_AUDIO_MAX_ENTRIES)) {
        unsigned freed = 0;
        if (!cache_evict_one(&freed)) {
            if (removed) {
                cache_save();
                cache_dirty = 0;
            }
            return 0;
        }
        removed = 1;
        if (freed <= total)
            total -= freed;
        else
            total = 0;
    }
    if (removed && cache_save() != 0) return 0;
    if (removed) cache_dirty = 0;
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
    cache_dirty = 0;
    cache_saved_ms = (unsigned)time_now_ms();
    cache_retry_ms = 0;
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

void ne_cache_cancel(void) {
    ne_cache_flush((unsigned)time_now_ms(), 1);
    pthread_mutex_lock(cw.mu);
    cw.saved_id[0] = 0;
    pthread_mutex_unlock(cw.mu);
    ne_stream_disable();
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
