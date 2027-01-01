/* The favourite songs as a set (patch/favset.h, docs/modules/favset.md).
 *
 * One read-only statement through the hooked toolsQueryDbTable fills the set: stock's own getAllFav text, `select * from myfav`, which the Library filter (patch/pcmodel.c pq_filter)
 * rewrites to the music rows (no Podcasts, no Audiobooks). Our row callback takes the four columns of stock's key (checkFavExist: filename, fileurl, time, time_end; the columns the
 * song row callback 0x4e9698 reads as argv[1], argv[2], argv[12], argv[13] of the table's 18) and keeps two 32-bit hashes of them per row, in an open-addressing table: no record is built
 * and no list is touched (the query clears *tools_pdeq_directory, which nothing of ours keeps; *pdeq_showlist, which the open page may be showing, is left alone).
 *
 * The table is FS_SLOTS entries of two words, from the heap on the first read and kept; at most FS_MAX songs are read, a row past that has no star. A failed query or no memory leaves
 * the set empty (no stars) and is not retried until fs_dirty. A hash pair is 64 bits of the key, so a wrong star needs two different songs with the same name, path and CUE span
 * hash: not in practice.
 */
#include "offsets.inc"
#include "stock.h"
#include "common.h"
#include "covercache.h"
#include "favset.h"

#define FS_SLOTS 8192 /* a power of two, twice FS_MAX: a probe finds a free slot soon */
#define FS_MAX 4096 /* songs kept: the table (FS_SLOTS entries of 8 bytes, 64 KB) is half full at most */
#define FS_COLS 14 /* the columns the key needs (up to time_end, 13) */

typedef struct {
    unsigned a, b; /* the key's two hashes; b is never 0 in a used slot */
} fs_ent_t;

static struct {
    fs_ent_t *tab; /* FS_SLOTS slots, heap; 0 until the first read */
    unsigned n; /* songs in the table */
    int ok; /* the table is what myfav holds (it was read since the last fs_dirty) */
    unsigned db[LIB_DB_SIG]; /* database signature at the last successful read */
    int db_ok;
    unsigned epoch; /* bumped by every fs_dirty() */
} fs __attribute__((section(".scratch")));

/* One byte into both hashes: FNV-1a, and a rotate-xor-multiply of its own. */
static void fs_byte(unsigned *a, unsigned *b, unsigned c) {
    *a = (*a ^ c) * 16777619u;
    *b = ((*b << 5 | *b >> 27) ^ c) * 0x2c1b3c6du;
}

/* The key of a song as stock's check matches it: the file name, the path, both CUE times (a NULL string is empty). */
static void fs_key(const char *name, const char *path, int cue_start, int cue_end, unsigned *a, unsigned *b) {
    unsigned h = 2166136261u, g = 0x9e3779b9u, i;
    unsigned cue[2];
    cue[0] = (unsigned)cue_start, cue[1] = (unsigned)cue_end;
    for (; name && *name; ++name) fs_byte(&h, &g, (unsigned char)*name);
    fs_byte(&h, &g, 0); /* (a file name has no NUL: the two strings cannot run into each other) */
    for (; path && *path; ++path) fs_byte(&h, &g, (unsigned char)*path);
    fs_byte(&h, &g, 0);
    for (i = 0; i < 8; ++i) fs_byte(&h, &g, cue[i >> 2] >> (i & 3) * 8 & 255);
    *a = h;
    *b = g ? g : 1;
}

/* The slot a key is in or would go to: the first one on its probe path that is free or has it. */
static fs_ent_t *fs_slot(unsigned a, unsigned b) {
    unsigned i = (a ^ a >> 16) & (FS_SLOTS - 1), n;
    for (n = 0; n < FS_SLOTS; ++n, i = (i + 1) & (FS_SLOTS - 1))
        if (!fs.tab[i].b || (fs.tab[i].a == a && fs.tab[i].b == b)) return &fs.tab[i];
    return (fs_ent_t *)0;
}

/* A column as the stock row callback reads it (atoi): the CUE times are text in the table. */
static int fs_int(const char *s) { return s ? atoi(s) : 0; }

/* The query's row callback: one song into the table. 0: go on (sqlite3_exec stops at any other value). */
static int fs_row(void *arg, int argc, char **argv, char **names) {
    unsigned a, b;
    fs_ent_t *e;
    (void)arg, (void)names;
    if (argc < FS_COLS || !fs.tab || fs.n >= FS_MAX) return 0;
    fs_key(argv[1], argv[2], fs_int(argv[12]), fs_int(argv[13]), &a, &b);
    e = fs_slot(a, b);
    if (e && !e->b) e->a = a, e->b = b, ++fs.n;
    return 0;
}

static void fs_clear(void) {
    if (fs.tab) memset(fs.tab, 0, FS_SLOTS * sizeof *fs.tab);
    fs.n = 0;
}

/* Reads the set. Marked read first: a failed query leaves it empty and fs_dirty (or fs_check) asks again. */
static void fs_load(void) {
    unsigned db[LIB_DB_SIG];
    int db_ok;
    fs.ok = 1;
    fs.db_ok = 0;
    if (!fs.tab) fs.tab = calloc(FS_SLOTS, sizeof *fs.tab);
    fs_clear();
    if (!fs.tab) return;
    db_ok = lib_db_sig(db);
    if (toolsQueryDbTable(STOCK_DB_PATH, "select * from myfav", (void *)fs_row, 0) < 0) {
        fs_clear();
        return;
    }
    if (db_ok) memcpy(fs.db, db, sizeof fs.db);
    fs.db_ok = db_ok;
}

void fs_dirty(void) {
    fs.ok = 0;
    ++fs.epoch;
}

void fs_check(void) {
    unsigned db[LIB_DB_SIG];
    if (!fs.ok) return;
    if (!fs.db_ok || !lib_db_sig(db) || !lib_db_same(db, fs.db)) fs.ok = 0;
}

unsigned fs_epoch(void) { return fs.epoch; }

int fs_has(const char *name, const char *path, int cue_start, int cue_end) {
    unsigned a, b;
    fs_ent_t *e;
    if (!fs.ok) fs_load();
    if (!fs.n) return 0;
    fs_key(name, path, cue_start, cue_end, &a, &b);
    e = fs_slot(a, b);
    return e && e->b;
}

int fs_has_rec(void *rec) {
    return rec && fs_has(cc_str(rec, REC_NAME), cc_str(rec, REC_PATH), I(rec, REC_CUE_START), I(rec, REC_CUE_END));
}
