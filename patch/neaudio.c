/* NetEase Cloud Music offline audio cache (patch/neaudio.c, docs/modules/netease.md "Offline cache"): a card directory of complete audio files and an atomic text index,
 * an 8 GiB cap with persistent least-recently-used eviction. The UI thread owns the index and all file decisions; hciplayer's stream tap writes parts that are adopted here. */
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
#define NE_CACHE_FIELDS 12

static struct {
    unsigned mu[8];
    char saved_id[NE_ID];
} cw __attribute__((section(".scratch")));

static struct {
    ne_cache_ent_t *ce;
    int *ce_map;
    int cn, cloaded, nprotect, load_failed;
    unsigned next_seq, saved_ms, retry_ms, load_retry_at;
    unsigned long long reserved;
    volatile int rlock;
    int dirty;
    char protect_cur[NE_ID];
    char protect_ids[NE_QUEUE_MAX][NE_ID];
    unsigned short protect_slot[1024];
} cs __attribute__((section(".scratch")));
#define ce cs.ce
#define ce_map cs.ce_map
#define cn cs.cn
#define NE_CACHE_MAP 4096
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

static unsigned c_id_hash(const char *s) {
    unsigned h = 2166136261u;
    while (s && *s) h = (h ^ (unsigned char)*s++) * 16777619u;
    return h;
}

static void cache_map_add(const char *song_id, int idx) {
    if (!ce_map || !song_id) return;
    unsigned h = c_id_hash(song_id) & (NE_CACHE_MAP - 1);
    while (ce_map[h]) h = (h + 1) & (NE_CACHE_MAP - 1);
    ce_map[h] = idx + 1;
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
static int cache_find(const char *song_id);
static void cache_stream_add(unsigned long long bytes);
static int cache_make_room(unsigned long long need, int need_slot, unsigned long long *cap_out);
static void cache_rlock(void) {
    while (__sync_lock_test_and_set(&cs.rlock, 1)) {
    }
}
static void cache_runlock(void) { __sync_lock_release(&cs.rlock); }
void ne_cache_reserve_add(unsigned long long bytes) {
    cache_rlock();
    cs.reserved += bytes;
    cache_runlock();
}
void ne_cache_reserve_sub(unsigned long long bytes) {
    cache_rlock();
    cs.reserved = cs.reserved > bytes ? cs.reserved - bytes : 0;
    cache_runlock();
}
void ne_cache_set_reserved(unsigned long long bytes) {
    cache_rlock();
    cs.reserved = bytes;
    cache_runlock();
}
unsigned long long ne_cache_reserved(void) {
    cache_rlock();
    unsigned long long v = cs.reserved;
    cache_runlock();
    return v;
}
int ne_cache_download_cap(unsigned long long need, unsigned long long *cap_out) {
    cache_load();
    if (!ce || ne_cache_index_unreadable()) return 0;
    unsigned long long before = ne_cache_total();
    int r = cache_make_room(need, 0, cap_out);
    unsigned long long after = ne_cache_total();
    if (before > after) cache_stream_add(before - after);
    return r;
}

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
        unsigned il = 0;
        while (nm[il] && nm[il] != '.' && il + 1 < NE_ID) ++il;
        if (il > 0 && nm[il] == '.') {
            char id[NE_ID];
            memcpy(id, nm, il);
            id[il] = 0;
            int idx = cache_find(id);
            if (idx >= 0 && c_same(ce[idx].file, nm)) found = 1;
        }
        if (!found) unlink(full);
    }
    closedir(d);
}

static int cache_line_fields(char *line, char **f, int want) {
    int n = 0;
    char *p = line;
    f[n++] = p;
    for (; *p; ++p) {
        if (*p == '\t') {
            if (n >= want) return 0;
            *p = 0;
            f[n++] = p + 1;
        } else if ((unsigned char)*p < 0x20 || (unsigned char)*p == 0x7f) {
            return 0;
        }
    }
    return n == want ? n : 0;
}

static int cache_parse_line(char *line, int fields) {
    char *f[NE_CACHE_FIELDS];
    if (cache_line_fields(line, f, fields) != fields) return 0;
    unsigned last_used, saved_seq, size, dur, plays = 0;
    if (!c_parse_u(f[0], &last_used) || !c_parse_u(f[1], &saved_seq) || !c_parse_u(f[2], &size) ||
        !c_parse_u(f[3], &dur) || !c_id_ok(f[4]) || !f[5][0] || (fields == 12 && !c_parse_u(f[11], &plays)))
        return 0;
    if (!size || size > NE_AUDIO_FILE_MAX) return 0;
    char path[NE_AUDIO_PATH];
    if (!ne_cache_path_for(f[4], f[10], path, sizeof path)) return 0;
    if (cache_find(f[4]) >= 0) return 0;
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
    en->play_count = plays;
    if (last_used + 1 > next_seq && last_used < 0xfffffff0u) next_seq = last_used + 1;
    if (saved_seq + 1 > next_seq && saved_seq < 0xfffffff0u) next_seq = saved_seq + 1;
    cn++;
    cache_map_add(en->song_id, cn - 1);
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
    unsigned now = (unsigned)time_now_ms();
    if (cs.load_retry_at && (int)(now - cs.load_retry_at) < 0) return;
    unsigned n = 0;
    int idx_exists = access(NE_AUDIO_INDEX, F_OK) == 0;
    char *buf = m1_read_file(NE_AUDIO_INDEX, NE_AUDIO_INDEX_MAX, &n);
    if (!buf && idx_exists) {
        /* An existing index that cannot be read (I/O error, OOM or an empty transient file) must not
         * make every audio file look like an orphan: leave the disk untouched and retry later. */
        cs.load_failed = 1;
        cs.load_retry_at = now + 5000;
        return;
    }
    ne_cache_ent_t *nev = (ne_cache_ent_t *)calloc(NE_AUDIO_MAX_ENTRIES, sizeof *nev);
    if (!nev) {
        if (buf) free(buf);
        cs.load_failed = 1;
        cs.load_retry_at = now + 5000;
        return;
    }
    ce = nev;
    if (!ce_map) ce_map = (int *)calloc(NE_CACHE_MAP, sizeof *ce_map);
    cn = 0;
    next_seq = 1;
    cloaded = 1;
    cs.load_failed = 0;
    cs.load_retry_at = 0;
    int dirty = 0;
    if (buf) {
        dirty = n == 0 || n >= NE_AUDIO_INDEX_MAX;
        if (!dirty) {
            char *p = buf, *end = buf + n;
            char *nl = p;
            while (nl < end && *nl != '\n') ++nl;
            int header_ok = 0, v1 = 0;
            if (nl < end && (unsigned)(nl - p) >= 6 && p[0] == 'M' && p[1] == '1' && p[2] == 'N' && p[3] == 'A' &&
                (p[4] == '1' || p[4] == '2') && p[5] == ' ') {
                v1 = p[4] == '1';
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
                            if (!cache_parse_line(line, v1 ? 11 : 12)) bad = 1;
                        }
                    }
                    p = nl < end ? nl + 1 : end;
                }
                dirty = bad || v1;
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
    c_app(buf, cap, &at, "M1NA2 ");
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
        c_app(buf, cap, &at, "\t");
        c_app_u(buf, cap, &at, e->play_count);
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
    if (ce_map) {
        unsigned h = c_id_hash(song_id) & (NE_CACHE_MAP - 1);
        while (ce_map[h]) {
            int idx = ce_map[h] - 1;
            if (idx >= 0 && idx < cn && c_same(ce[idx].song_id, song_id)) return idx;
            h = (h + 1) & (NE_CACHE_MAP - 1);
        }
        return -1;
    }
    for (int i = 0; i < cn; ++i)
        if (c_same(ce[i].song_id, song_id)) return i;
    return -1;
}

/* Size/existence is checked when an entry is used, not for every line at index load; a stale entry is dropped and
 * its mismatched file removed. */
static int cache_entry_ok(int i) {
    if (i < 0 || i >= cn) return 0;
    if (access(ce[i].path, F_OK) != 0) return 0;
    unsigned st[40];
    memset(st, 0, sizeof st);
    if (__xstat(3, ce[i].path, st) == 0 && st[0x30 / 4] != ce[i].size) {
        unlink(ce[i].path);
        return 0;
    }
    return 1;
}

static void cache_map_del(const char *song_id, int idx) {
    if (!ce_map || !song_id) return;
    const unsigned mask = NE_CACHE_MAP - 1;
    unsigned h = c_id_hash(song_id) & mask;
    while (ce_map[h] && ce_map[h] != idx + 1) h = (h + 1) & mask;
    if (!ce_map[h]) return;
    unsigned hole = h, j = (h + 1) & mask;
    while (ce_map[j]) {
        int eidx = ce_map[j] - 1;
        unsigned home = c_id_hash(ce[eidx].song_id) & mask;
        if (((j - home) & mask) >= ((hole - home) & mask)) {
            ce_map[hole] = ce_map[j];
            hole = j;
        }
        j = (j + 1) & mask;
    }
    ce_map[hole] = 0;
}

static void cache_map_retarget(const char *song_id, int old_idx, int new_idx) {
    if (!ce_map || !song_id) return;
    const unsigned mask = NE_CACHE_MAP - 1;
    unsigned h = c_id_hash(song_id) & mask;
    while (ce_map[h]) {
        if (ce_map[h] == old_idx + 1) {
            ce_map[h] = new_idx + 1;
            return;
        }
        h = (h + 1) & mask;
    }
}

static void cache_drop(int i) {
    if (i < 0 || i >= cn) return;
    char art[NE_ART], song[NE_ID], moved[NE_ID];
    c_copy(art, sizeof art, ce[i].art);
    c_copy(song, sizeof song, ce[i].song_id);
    int swap_last = i != cn - 1;
    if (swap_last) c_copy(moved, sizeof moved, ce[cn - 1].song_id);
    cache_map_del(song, i);
    if (swap_last) {
        cache_map_retarget(moved, cn - 1, i);
        memcpy(&ce[i], &ce[cn - 1], sizeof ce[i]);
    }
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
    ne_play_cache_dropped(song);
}

int ne_cache_lookup(const char *song_id, ne_cache_ent_t *out) {
    cache_load();
    if (!ce || !song_id || !song_id[0] || !m1_card_mounted()) return 0;
    int i = cache_find(song_id);
    if (i < 0) return 0;
    if (!cache_entry_ok(i)) {
        cache_drop(i);
        if (cache_save() == 0)
            cache_dirty = 0;
        else
            cache_dirty = 1;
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
    if (!cache_entry_ok(i)) {
        cache_drop(i);
        if (cache_save() == 0) {
            cache_dirty = 0;
            cache_saved_ms = (unsigned)time_now_ms();
            cache_retry_ms = 0;
        } else {
            cache_dirty = 1;
            cache_retry_ms = (unsigned)time_now_ms() + NE_CACHE_FAIL_MS;
        }
        return 0;
    }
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
    if (!cache_entry_ok(i)) {
        cache_drop(i);
        cache_dirty = 1;
        return 0;
    }
    ce[i].last_used = next_seq++;
    if (next_seq == 0) next_seq = 1;
    if (ce[i].play_count < 0xffffffffu) ++ce[i].play_count;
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

int ne_cache_index_unreadable(void) { return cs.load_failed && !cloaded ? 1 : 0; }

static void cache_stream_add(unsigned long long bytes) {
    if (!bytes) return;
    ne_stream_budget_add(bytes > STREAMTAP_TOTAL_MAX ? STREAMTAP_TOTAL_MAX : (unsigned)bytes);
}

int ne_cache_remove(const char *song_id) {
    cache_load();
    if (!ce || !m1_card_mounted()) return 0;
    int i = cache_find(song_id);
    if (i < 0) return 0;
    if (!cache_entry_ok(i)) {
        cache_drop(i);
        if (cache_save() != 0)
            cache_dirty = 1;
        else
            cache_dirty = 0;
        return 0;
    }
    unsigned size = ce[i].size;
    if (unlink(ce[i].path) != 0 && access(ce[i].path, F_OK) == 0) return 0;
    cache_drop(i);
    cache_stream_add(size);
    if (cache_save() != 0)
        cache_dirty = 1;
    else
        cache_dirty = 0;
    return 1;
}

int ne_cache_clear(void) {
    if (!m1_card_mounted()) return -1;
    cache_load();
    if (!ce) return -1;
    unsigned long long freed = 0;
    int removed = 0;
    for (int i = 0; i < cn;) {
        if (!cache_entry_ok(i)) {
            cache_drop(i);
            continue;
        }
        if (unlink(ce[i].path) != 0 && access(ce[i].path, F_OK) == 0) {
            ++i;
            continue;
        }
        freed += ce[i].size;
        cache_drop(i);
        ++removed;
    }
    cache_prune_covers();
    cache_saved_ms = 0;
    cache_retry_ms = 0;
    cache_stream_add(freed);
    if (cache_save() != 0) {
        cache_dirty = 1;
        return removed;
    }
    cache_dirty = 0;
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
        if (!cache_entry_ok(i)) {
            cache_drop(i);
            dropped = 1;
        } else
            ++i;
    }
    if (dropped) {
        if (cache_save() == 0)
            cache_dirty = 0;
        else
            cache_dirty = 1;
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
        r->play_count = e->play_count;
    }
    free(idx);
    return out->n;
}

static unsigned protect_hash(const char *s) {
    unsigned h = 2166136261u;
    while (*s) h = (h ^ (unsigned char)*s++) * 16777619u;
    return h & 1023u;
}

void ne_cache_protect_set(const char *current_id, const char *const *ids, int n) {
    protect_cur[0] = 0;
    if (current_id) c_copy(protect_cur, sizeof protect_cur, current_id);
    nprotect = 0;
    memset(cs.protect_slot, 0, sizeof cs.protect_slot);
    if (!ids || n <= 0) return;
    for (int i = 0; i < n && nprotect < NE_QUEUE_MAX; ++i) {
        if (!ids[i] || !ids[i][0]) continue;
        unsigned h = protect_hash(ids[i]);
        int dup = 0;
        while (cs.protect_slot[h]) {
            if (c_same(protect_ids[cs.protect_slot[h] - 1], ids[i])) {
                dup = 1;
                break;
            }
            h = (h + 1) & 1023u;
        }
        if (dup) continue;
        c_copy(protect_ids[nprotect], sizeof protect_ids[0], ids[i]);
        ++nprotect;
        cs.protect_slot[h] = (unsigned short)nprotect;
    }
}

static int cache_protected(const char *id) {
    if (!id || !id[0]) return 0;
    if (protect_cur[0] && c_same(protect_cur, id)) return 1;
    unsigned h = protect_hash(id);
    while (cs.protect_slot[h]) {
        if (c_same(protect_ids[cs.protect_slot[h] - 1], id)) return 1;
        h = (h + 1) & 1023u;
    }
    return 0;
}

static int cache_evict_cmp(unsigned a, unsigned b) {
    if (ce[a].last_used != ce[b].last_used) return ce[a].last_used < ce[b].last_used ? -1 : 1;
    if (ce[a].saved_seq != ce[b].saved_seq) return ce[a].saved_seq < ce[b].saved_seq ? -1 : 1;
    return a < b ? -1 : a > b ? 1 : 0;
}

static int cache_idx_desc_cmp(unsigned a, unsigned b) { return a > b ? -1 : a < b ? 1 : 0; }

static int cache_over(unsigned long long total, unsigned long long res, unsigned long long need) {
    if (total >= NE_AUDIO_MAX || res >= (unsigned long long)NE_AUDIO_MAX - total) return 1;
    return need > (unsigned long long)NE_AUDIO_MAX - total - res;
}

/* other: bytes outside the index that share the 8 GiB quota (active stream parts except an adopted one). */
static int cache_make_room_other(unsigned long long need, int need_slot, unsigned long long *cap_out,
                                 unsigned long long other) {
    cache_load();
    if (!ce) return 0;
    if (need > NE_AUDIO_FILE_MAX) return 0;
    unsigned long long total = other;
    for (int i = 0; i < cn; ++i) total += ce[i].size;
    unsigned long long res = ne_cache_reserved();
    if (cache_over(total, res, need) || (need_slot && cn >= NE_AUDIO_MAX_ENTRIES)) {
        unsigned long long evict_bytes = 0;
        int evict_n = 0;
        for (int i = 0; i < cn; ++i)
            if (!cache_protected(ce[i].song_id)) {
                evict_bytes += ce[i].size;
                ++evict_n;
            }
        unsigned long long remain = total > evict_bytes ? total - evict_bytes : 0;
        if (cache_over(remain, res, need) || (need_slot && cn - evict_n >= NE_AUDIO_MAX_ENTRIES)) return 0;
    }
    int removed = 0, failed = 0;
    if (cache_over(total, res, need) || (need_slot && cn >= NE_AUDIO_MAX_ENTRIES)) {
        unsigned *cand = (unsigned *)calloc((unsigned)cn, sizeof *cand);
        unsigned *sel = (unsigned *)calloc((unsigned)cn, sizeof *sel);
        int nc = 0, ns = 0;
        if (!cand || !sel) {
            if (cand) free(cand);
            if (sel) free(sel);
            return 0; /* nothing evicted: room was not confirmed */
        }
        for (int i = 0; i < cn; ++i)
            if (!cache_protected(ce[i].song_id)) cand[nc++] = (unsigned)i;
        cc_heapsort(cand, (unsigned)nc, cache_evict_cmp);
        for (int k = 0; k < nc && (cache_over(total, res, need) || (need_slot && cn - ns >= NE_AUDIO_MAX_ENTRIES));
             ++k) {
            int v = (int)cand[k];
            if (unlink(ce[v].path) != 0 && access(ce[v].path, F_OK) == 0) {
                failed = 1;
                break;
            }
            unsigned freed = ce[v].size;
            if (freed <= total)
                total -= freed;
            else
                total = 0;
            sel[ns++] = (unsigned)v;
        }
        if (ns > 1) cc_heapsort(sel, (unsigned)ns, cache_idx_desc_cmp);
        for (int k = 0; k < ns; ++k) {
            cache_drop((int)sel[k]);
            removed = 1;
        }
        free(cand);
        free(sel);
    }
    if (removed && cache_save() != 0) {
        cache_dirty = 1;
        return 0;
    }
    if (removed) cache_dirty = 0;
    if (failed) return 0;
    unsigned long long cap = (unsigned long long)NE_AUDIO_MAX - total - res;
    if (cap > NE_AUDIO_FILE_MAX) cap = NE_AUDIO_FILE_MAX;
    if (cap == 0) return 0;
    if (cap_out) *cap_out = cap;
    return 1;
}

static int cache_make_room(unsigned long long need, int need_slot, unsigned long long *cap_out) {
    return cache_make_room_other(need, need_slot, cap_out, ne_stream_disk_bytes());
}

static void cache_adopt_cleanup(const char *part_path, const char *done_path) {
    if (part_path) {
        int fd = open(part_path, O_RDONLY, 0);
        long sz = fd >= 0 ? lseek(fd, 0, 2) : -1;
        if (fd >= 0) close(fd);
        int gone = unlink(part_path) == 0 || access(part_path, F_OK) != 0;
        if (gone && sz > 0) cache_stream_add((unsigned long long)sz);
    }
    if (done_path) unlink(done_path);
}

static int cache_media_head_ok(const char *part_path) {
    unsigned n = 0;
    char *head = m1_read_file(part_path, 32, &n);
    if (!head || !n) {
        if (head) free(head);
        return 0;
    }
    unsigned i = 0;
    while (i < n && (head[i] == ' ' || head[i] == '\t' || head[i] == '\r' || head[i] == '\n')) ++i;
    int ok = !(i < n && (head[i] == '<' || head[i] == '{' || head[i] == '['));
    free(head);
    return ok;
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
    if (ne_cache_index_unreadable()) return 0;
    if (!cache_media_head_ok(part_path)) goto fail;
    int pfd = open(part_path, O_RDONLY, 0);
    long actual = pfd >= 0 ? lseek(pfd, 0, 2) : -1;
    if (pfd >= 0) close(pfd);
    if (actual < 0 || (unsigned long long)actual != done->size) goto fail;
    cache_load();
    unsigned long long before = ne_cache_total(), cap = 0;
    unsigned long long disk = ne_stream_disk_bytes();
    unsigned long long other = disk > done->size ? disk - done->size : 0;
    int room = cache_make_room_other(done->size, 1, &cap, other);
    unsigned long long after = ne_cache_total();
    if (before > after) cache_stream_add(before - after);
    if (!room || done->size > cap) goto fail;
    if (rename(part_path, path) != 0) goto fail;
    int sfd = open(path, O_RDWR, 0);
    int synced = sfd >= 0 && fsync(sfd) == 0;
    if (sfd >= 0) close(sfd);
    if (!synced) {
        unlink(path);
        cache_stream_add(done->size);
        goto fail;
    }
    net_sync_dir(NE_AUDIO_DIR);
    if (!ce || cn >= NE_AUDIO_MAX_ENTRIES) {
        unlink(path);
        cache_stream_add(done->size);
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
        cache_stream_add(done->size);
        goto fail;
    }
    cache_map_add(e->song_id, cn - 1);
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

int ne_cache_adopt_download(const ne_cache_ent_t *meta, const char *part_path) {
    char path[NE_AUDIO_PATH];
    if (!meta || !meta->song_id[0] || !part_path || !part_path[0] || !m1_card_mounted()) return 0;
    if (!ne_cache_path_for(meta->song_id, meta->type, path, sizeof path)) return 0;
    if (ne_cache_lookup(meta->song_id, (ne_cache_ent_t *)0)) return 0;
    int pfd = open(part_path, O_RDONLY, 0);
    long actual = pfd >= 0 ? lseek(pfd, 0, 2) : -1;
    if (pfd >= 0) close(pfd);
    if (actual <= 0 || (unsigned long long)actual > NE_AUDIO_FILE_MAX) return 0;
    if (!cache_media_head_ok(part_path)) return 0;
    cache_load();
    if (ne_cache_index_unreadable()) return 0;
    unsigned long long before = ne_cache_total(), cap = 0;
    int room = cache_make_room((unsigned long long)actual, 1, &cap);
    unsigned long long after = ne_cache_total();
    if (before > after) cache_stream_add(before - after);
    if (!room || (unsigned long long)actual > cap) return 0;
    if (rename(part_path, path) != 0) return 0;
    net_sync_dir(NE_AUDIO_DIR);
    if (!ce || cn >= NE_AUDIO_MAX_ENTRIES) {
        if (rename(path, part_path) != 0) unlink(path);
        return 0;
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
    e->size = (unsigned)actual;
    e->duration_ms = meta->duration_ms;
    e->saved_seq = next_seq++;
    e->last_used = next_seq++;
    if (next_seq == 0) next_seq = 1;
    cn++;
    if (cache_save() != 0) {
        cn--;
        if (rename(path, part_path) != 0) unlink(path);
        return 0;
    }
    cache_map_add(e->song_id, cn - 1);
    cache_dirty = 0;
    cache_saved_ms = (unsigned)time_now_ms();
    cache_retry_ms = 0;
    pthread_mutex_lock(cw.mu);
    c_copy(cw.saved_id, sizeof cw.saved_id, e->song_id);
    pthread_mutex_unlock(cw.mu);
    char cover_path[96];
    ne_cached_cover_get(e->art, cover_path, sizeof cover_path);
    return 1;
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
