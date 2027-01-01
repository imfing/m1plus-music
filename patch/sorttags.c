/* Sort tags (patch/sorttags.h, docs/modules/sorttags.md).
 *
 * Stock's scan keeps no sort names. Its insert path reads a file's tags with toolsGetMusicInfo, which opens the file with TagLib: st_scan_info stands in for that call and st_tag_close for the
 * taglib_file_free at its end, where the file is still open and the names are already in the caller's record. TagLib's property map gives one key per sort tag for every format (ID3v2 TSOP / TSO2 / TSOA / TSOT,
 * MP4 soar / soaa / soal / sonm, Vorbis ARTISTSORT / ALBUMARTISTSORT / ALBUMSORT / TITLESORT). Demo does not import the property calls: they are found from its bound slot of taglib_file_new, as patch/shuffle.c
 * cstl_pop_back finds deque_pop_back. toolsGetMusicInfo also runs for the player, on another thread: only a call below st_scan_info's own stack frame is the scan's.
 */
#include "offsets.inc"
#include "stock.h"
#include "home.h"
#include "common.h"
#include "entries.h"
#include "fnv.h"
#include "sorttags.h"

#define ST_MAGIC 0x4e53314du /* "M1SN" */
#define ST_HDR 16
#define ST_MAX 65536u /* entries */
#define ST_POOL (2048u * 1024u) /* bytes of sort names */
#define ST_NAME 96u /* a sort name is cut here (on a character) */
#define ST_FRAME 0x400u /* toolsGetMusicInfo's frame (0x150) and st_tag_close's, with room */
#define ST_PERSON 1u
#define ST_ALBUM 2u
#define ST_TITLE 3u

typedef struct {
    unsigned h1, h2; /* two FNV-1a of the kind and the name, ASCII case folded (the library groups names NOCASE) */
    unsigned off; /* the sort name in the pool; 0: the name sorts as it is */
} st_ent_t;

typedef struct {
    st_ent_t *ent;
    char *pool;
    unsigned n, used;
} st_tab_t;

static void st_hash(unsigned kind, const char *name, unsigned h[2]) {
    h[0] = m1_fnv_fold((FNV_SEED ^ kind) * FNV_PRIME, name);
    h[1] = m1_fnv_fold((0x9e3779b9u ^ kind) * FNV_PRIME, name);
}

static int st_before(const st_ent_t *a, unsigned h1, unsigned h2) { return a->h1 != h1 ? a->h1 < h1 : a->h2 < h2; }

static unsigned st_sum(const void *data, unsigned n) {
    const unsigned char *p = data;
    unsigned h = FNV_SEED;
    while (n--) h = (h ^ *p++) * FNV_PRIME;
    return h;
}

/* The file */
static int st_same(const unsigned a[4], const unsigned b[4]) {
    return a[0] == b[0] && a[1] == b[1] && a[2] == b[2] && a[3] == b[3];
}

static int st_head(unsigned h[4]) {
    int fd = m1_card_mounted() ? open(ST_FILE, O_RDONLY, 0) : -1, ok;
    if (fd < 0) return 0;
    ok = read(fd, h, ST_HDR) == ST_HDR && h[0] == ST_MAGIC && h[1] && h[1] <= ST_MAX && h[2] && h[2] <= ST_POOL;
    close(fd);
    return ok;
}

/* The file whose header st_head just read into h, whole and checked, as one block (free it); t points into it. NULL: not ours; or, with *lost set, it may be good but could not be read (no memory). */
static void *st_read(st_tab_t *t, const unsigned h[4], int *lost) {
    unsigned n, i;
    char *buf;
    *lost = 0;
    n = ST_HDR + h[1] * (unsigned)sizeof(st_ent_t) + h[2];
    buf = m1_read_file(ST_FILE, n + 1, &i);
    if (!buf) {
        *lost = 1;
        return (void *)0;
    }
    t->ent = (st_ent_t *)(buf + ST_HDR), t->n = h[1];
    t->pool = (char *)(t->ent + h[1]), t->used = h[2];
    if (i == n && st_same((const unsigned *)buf, h) && st_sum(buf + ST_HDR, n - ST_HDR) == h[3] && !t->pool[h[2] - 1]) {
        for (i = 0; i < t->n && t->ent[i].off < t->used; ++i)
            if (i && !st_before(&t->ent[i - 1], t->ent[i].h1, t->ent[i].h2)) break;
        if (i == t->n) return buf;
    }
    free(buf);
    return (void *)0;
}

/* The pages */
static struct {
    void *buf;
    st_tab_t t;
    unsigned h[4];
} st_mem __attribute__((section(".scratch")));

int st_setting(void) { return set_read(SORTTAGS_FILE, '0') == '1'; }

int st_toggle(void) {
    int next = !st_setting();
    return home_write_atomic(SORTTAGS_FILE, next ? "1\n" : "0\n") != 0 ? -1 : next;
}

void st_sig(unsigned sig[4]) {
    if (!st_setting() || !st_head(sig)) memset(sig, 0, 4 * sizeof *sig);
}

int st_begin(void) {
    unsigned h[4];
    int on = st_setting() && st_head(h), lost = 0;
    if (on && st_mem.buf && st_same(h, st_mem.h)) return 1;
    free(st_mem.buf);
    memset(&st_mem, 0, sizeof st_mem);
    if (!on) return 1;
    memcpy(st_mem.h, h, sizeof h);
    st_mem.buf = st_read(&st_mem.t, h, &lost);
    return !lost;
}

static st_ent_t *st_lookup(const st_tab_t *t, const unsigned h[2]) {
    unsigned lo = 0, hi = t->n;
    while (lo < hi) {
        unsigned mid = (lo + hi) / 2;
        if (st_before(&t->ent[mid], h[0], h[1]))
            lo = mid + 1;
        else
            hi = mid;
    }
    if (lo < t->n && t->ent[lo].h1 == h[0] && t->ent[lo].h2 == h[1]) return &t->ent[lo];
    return (st_ent_t *)0;
}

static const char *st_name(unsigned kind, const char *name) {
    unsigned h[2];
    st_ent_t *e;
    if (!st_mem.buf || !*name) return name;
    st_hash(kind, name, h);
    e = st_lookup(&st_mem.t, h);
    return e ? st_mem.t.pool + e->off : name;
}

const char *st_person(const char *name) { return st_name(ST_PERSON, name); }
const char *st_album(const char *name) { return st_name(ST_ALBUM, name); }
const char *st_title(const char *name) { return st_name(ST_TITLE, name); }

/* The scan: names in the order met, the first sort name of a name wins. slot is an open-addressed index of ent (entry + 1). */
static struct {
    volatile unsigned frame; /* st_scan_info's frame while it runs, else 0 */
    const char *info; /* the record toolsGetMusicInfo fills */
    st_tab_t t;
    unsigned cap, pcap, slots;
    unsigned *slot;
    st_tab_t old;
    void *old_buf;
    unsigned old_head[4];
    int checked, touched;
    int bad; /* no memory: the card's table stays as it is */
    int off; /* the kill switch, read once a scan (Auto Update scans with nobody asking): 0 unread, 1 absent, 2 present */
    int props; /* prop: 0 not looked for yet, 1 found, -1 the library is not the pinned one */
    st_prop_t prop;
} st_new __attribute__((section(".scratch")));

static int sc_off(void) {
    if (!st_new.off) st_new.off = home_off() ? 2 : 1;
    return st_new.off == 2;
}

static unsigned sc_slot(unsigned h1, unsigned h2) {
    unsigned i = h1 & (st_new.slots - 1);
    for (; st_new.slot[i]; i = (i + 1) & (st_new.slots - 1)) {
        const st_ent_t *e = &st_new.t.ent[st_new.slot[i] - 1];
        if (e->h1 == h1 && e->h2 == h2) break;
    }
    return i;
}

/* Scan mode is known only at commit. Cross scanned names off a private copy of the old table, so an
 * untagged name costs no new slot and a later file can still supply its first sort tag. */
static int sc_want(unsigned kind, const char *name) {
    unsigned h[2];
    st_ent_t *e;
    if (!st_new.checked) {
        st_new.checked = 1;
        if (st_head(st_new.old_head)) st_new.old_buf = st_read(&st_new.old, st_new.old_head, &st_new.bad);
    }
    if (!st_new.slots && !st_new.old_buf) return 1;
    st_hash(kind, name, h);
    if (st_new.slots && st_new.slot[sc_slot(h[0], h[1])]) return 0;
    if (st_new.old_buf && (e = st_lookup(&st_new.old, h))) e->off = 0, st_new.touched = 1;
    return 1;
}

/* Twice the room (no realloc in the payload's libc table). 0: no memory. */
static int sc_grow(void) {
    if (st_new.t.n == st_new.cap) {
        unsigned cap = st_new.cap ? st_new.cap * 2 : 256, i;
        st_ent_t *e = calloc(cap, sizeof *e);
        unsigned *s = calloc(cap * 2, sizeof *s);
        if (!e || !s) {
            free(e);
            free(s);
            return 0;
        }
        if (st_new.t.n) memcpy(e, st_new.t.ent, st_new.t.n * sizeof *e);
        free(st_new.t.ent);
        free(st_new.slot);
        st_new.t.ent = e, st_new.slot = s, st_new.cap = cap, st_new.slots = cap * 2;
        for (i = 0; i < st_new.t.n; ++i) s[sc_slot(e[i].h1, e[i].h2)] = i + 1;
    }
    if (st_new.t.used + ST_NAME + 1 > st_new.pcap) {
        unsigned cap = st_new.pcap ? st_new.pcap * 2 : 4096;
        char *p = calloc(1, cap);
        if (!p) return 0;
        if (st_new.t.used) memcpy(p, st_new.t.pool, st_new.t.used);
        free(st_new.t.pool);
        st_new.t.pool = p, st_new.pcap = cap;
        if (!st_new.t.used) st_new.t.used = 1; /* offset 0 is the empty string: "sorts as it is" */
    }
    return 1;
}

static void sc_add(unsigned h1, unsigned h2, const char *sort) {
    unsigned n = 0, at;
    if (st_new.bad || st_new.t.n >= ST_MAX || st_new.t.used + ST_NAME + 1 > ST_POOL) return;
    if (!sc_grow()) {
        st_new.bad = 1;
        return;
    }
    at = sc_slot(h1, h2);
    if (st_new.slot[at]) return;
    while (sort[n] && n < ST_NAME) ++n;
    if (sort[n])
        while (n && m1_utf8_cont(sort, n)) --n; /* not inside a character */
    st_new.t.ent[st_new.t.n].h1 = h1, st_new.t.ent[st_new.t.n].h2 = h2;
    st_new.t.ent[st_new.t.n].off = n ? st_new.t.used : 0;
    if (n) {
        memcpy(st_new.t.pool + st_new.t.used, sort, n); /* (the pool is zeroed: the NUL is there) */
        st_new.t.used += n + 1;
    }
    st_new.slot[at] = ++st_new.t.n;
}

static void sc_name(unsigned kind, const char *name, const char *sort) {
    unsigned h[2];
    while (*sort == ' ' || (*sort >= '\t' && *sort <= '\r')) ++sort;
    if (!*name || !*sort) return;
    st_hash(kind, name, h);
    sc_add(h[0], h[1], cc_nocase(name, sort) ? sort : "");
}

/* libtag_c's property calls at the addresses the pinned library has them (tools/pod.py check_libtag_c). */
static int st_find_props(st_prop_t *p) {
    static const unsigned off[4] = {TAGC_NEW_OFF, TAGC_KEYS_OFF, TAGC_GET_OFF, TAGC_FREE_OFF};
    static const unsigned words[4][TAGC_WORDS] = {TAGC_NEW_WORDS, TAGC_KEYS_WORDS, TAGC_GET_WORDS, TAGC_FREE_WORDS};
    unsigned base = *(volatile unsigned *)GOT_TAGLIB_FILE_NEW, i, k;
    if ((base & 3) || base <= STOCK_IMAGE_END) return 0;
    base -= off[0];
    for (i = 0; i < 4; ++i)
        for (k = 0; k < TAGC_WORDS; ++k)
            if (((const unsigned *)(base + off[i]))[k] != words[i][k]) return 0;
    p->keys = (char **(*)(const void *))(base + off[1]);
    p->get = (char **(*)(const void *, const char *))(base + off[2]);
    p->free = (void (*)(char **))(base + off[3]);
    return 1;
}

/* The calls, compared once a scan; NULL: read no sort tags. */
static const st_prop_t *st_props(void) {
    if (!st_new.props) st_new.props = st_find_props(&st_new.prop) ? 1 : -1;
    return st_new.props > 0 ? &st_new.prop : (const st_prop_t *)0;
}

static unsigned st_count(char **v) {
    unsigned n = 0;
    while (v && v[n]) ++n;
    return n;
}

/* The open file's sort tags. A file whose artist, album and title are all already seen asks TagLib for nothing; otherwise one property map is read. A field of several values (ARTIST twice, ARTISTSORT twice) also
 * gives each name its own sort name, for Split Artists; the joined field sorts by the first. */
static void st_tags(void *file) {
    static const char *const tag[4] = {"ARTISTSORT", "ALBUMARTISTSORT", "ALBUMSORT", "TITLESORT"};
    static const char *const field[2] = {"ARTIST", "ALBUMARTIST"};
    static const unsigned kind[4] = {ST_PERSON, ST_PERSON, ST_ALBUM, ST_TITLE};
    const char *name[4];
    unsigned want = 0, have = 0, i, k, n;
    const st_prop_t *p;
    char **v, **names;
    name[0] = st_new.info + TAGINFO_ARTIST, name[1] = st_new.info + TAGINFO_ALBUM_ARTIST,
    name[2] = st_new.info + TAGINFO_ALBUM, name[3] = st_new.info + TAGINFO_TITLE;
    if (st_new.bad || !(p = st_props())) return;
    for (k = 0; k < 4; ++k)
        if (*name[k] && sc_want(kind[k], name[k])) want |= 1u << k;
    if (!want || st_new.bad || !(v = p->keys(file))) return;
    for (i = 0; v[i]; ++i)
        for (k = 0; k < 4; ++k)
            if (!strcmp(v[i], tag[k])) have |= 1u << k;
    p->free(v);
    for (k = 0; k < 4; ++k) {
        if (!(want & have & 1u << k) || !(v = p->get(file, tag[k]))) continue;
        n = st_count(v);
        if (k < 2 && n > 1 && (names = p->get(file, field[k]))) {
            if (st_count(names) == n)
                for (i = 0; i < n; ++i) sc_name(ST_PERSON, names[i], v[i]);
            p->free(names);
        }
        if (n) sc_name(kind[k], name[k], v[0]);
        p->free(v);
    }
}

/* The scan's call of toolsGetMusicInfo (toolsInsertDbTable, 0x5f1d9c). */
int st_scan_info(int props, void *info, const char *path) {
    int r;
    if (sc_off()) return toolsGetMusicInfo(props, info, path);
    st_new.info = info;
    st_new.frame = (unsigned)__builtin_frame_address(0);
    r = toolsGetMusicInfo(props, info, path);
    st_new.frame = 0;
    return r;
}

static struct {
    volatile unsigned frame; /* st_look's frame while it runs, else 0; any thread's st_tag_close reads it */
    void (*seen)(void *file, const st_prop_t *p, void *arg);
    void *arg;
} st_ui __attribute__((section(".scratch")));

void st_look(const char *path, void *info, void (*seen)(void *file, const st_prop_t *p, void *arg), void *arg) {
    st_ui.seen = seen, st_ui.arg = arg;
    st_ui.frame = (unsigned)__builtin_frame_address(0);
    toolsGetMusicInfo(1, info, path);
    st_ui.frame = 0;
}

/* toolsGetMusicInfo's taglib_file_free (0x5f0dcc), for every caller: two comparisons, then stock's call, unless this is the
 * scan's or st_look's. */
void st_tag_close(void *file) {
    unsigned at = (unsigned)__builtin_frame_address(0);
    if (st_new.frame - at - 1u < ST_FRAME) st_tags(file);
    if (st_ui.frame - at - 1u < ST_FRAME) {
        st_prop_t p;
        st_ui.seen(file, st_find_props(&p) ? &p : (const st_prop_t *)0, st_ui.arg);
    }
    taglib_file_free(file);
}

/* Shell sort by hash (the hashes are distinct). */
static void sc_sort(st_ent_t *v, unsigned n) {
    unsigned gap, i, j;
    for (gap = n / 2; gap; gap /= 2)
        for (i = gap; i < n; ++i) {
            st_ent_t t = v[i];
            for (j = i; j >= gap && st_before(&t, v[j - gap].h1, v[j - gap].h2); j -= gap) v[j] = v[j - gap];
            v[j] = t;
        }
}

void st_scan_drop(void) {
    free(st_new.old_buf);
    free(st_new.t.ent);
    free(st_new.t.pool);
    free(st_new.slot);
    memset(&st_new, 0, sizeof st_new);
}

void st_scan_commit(int full) {
    unsigned h[4], old[4], i, n = 0;
    st_tab_t *t = &st_new.old;
    char *body = (char *)0;
    int valid = st_new.old_buf != 0;
    if (sc_off() || st_new.bad || (!full && !st_new.t.n && !st_new.touched)) {
        st_scan_drop();
        return;
    }
    if (!full && valid)
        for (i = 0; i < t->n; ++i)
            if (t->ent[i].off) sc_add(t->ent[i].h1, t->ent[i].h2, t->pool + t->ent[i].off);
    free(st_new.old_buf);
    st_new.old_buf = (void *)0;
    for (i = 0; i < st_new.t.n; ++i)
        if (st_new.t.ent[i].off) st_new.t.ent[n++] = st_new.t.ent[i];
    free(st_new.slot); /* not used again: room for the body */
    st_new.slot = (unsigned *)0, st_new.slots = 0;
    if (st_new.bad) {
        st_scan_drop();
        return;
    }
    if (!n) {
        if (m1_card_mounted()) unlink(ST_FILE);
    } else if ((body = calloc(1, n * (unsigned)sizeof(st_ent_t) + st_new.t.used))) {
        unsigned size = n * (unsigned)sizeof(st_ent_t);
        sc_sort(st_new.t.ent, n);
        memcpy(body, st_new.t.ent, size);
        memcpy(body + size, st_new.t.pool, st_new.t.used);
        size += st_new.t.used;
        h[0] = ST_MAGIC, h[1] = n, h[2] = st_new.t.used, h[3] = st_sum(body, size);
        if (!valid || !st_same(st_new.old_head, h) || !st_head(old) || !st_same(old, h))
            m1_card_write(CARD_DIR, ST_FILE, h, ST_HDR, body, size);
        free(body);
    }
    st_scan_drop();
}
