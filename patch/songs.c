/* M1+ Music Songs: what the Songs page (patch/lvsongs.c, docs/modules/songs.md) asks of stock: the lists and their
 * classes, sort, play, a playlist's edits and Clean Up; and the openers the other pages call. The stock list is never
 * copied; the browsing record (classinfo) is put back before every query and play.
 */
#include "offsets.inc"
#include "stock.h"
#include "home.h"
#include "scroll.h"
#include "covercache.h"
#include "common.h"
#include "grid.h"
#include "azlist.h"
#include "i18n.h"
#include "songops.h"
#include "rowmenu.h"
#include "libsrc.h"
#include "fnv.h"
#include "entries.h"
#include "artsplit.h"
#include "genresplit.h"
#include "pins.h"
#include "selmode.h"
#include "lift.h"
#include "keyboard.h"
#include "plmeta.h"
#include "sorttags.h"
#include "songs.h"

/* The text of a record: its title, else its file name. */
static const char *sg_name(void *rec) {
    const char *t = cc_str(rec, REC_TITLE);
    return *t ? t : cc_str(rec, REC_NAME);
}
const char *songs_name(void *rec) { return sg_name(rec); }

/* The stock list and its index */

/* The section rank of a record, in the order the stock Title sort puts them (toolsQueryDbTable's title comparator 0x5e44d8: digits and most symbols before the
 * letters): 0 "#" (the Initial '*', a title that starts with a digit, or '#', anything else), 1..26 'A'..'Z'. From the Initial the scan stored; 0 (never written: a
 * database older than the column) takes the title's first character. */
unsigned char songs_rank(void *rec, int flipped) {
    int c = B(rec, REC_INITIAL), k;
    if (!c) c = (unsigned char)*sg_name(rec);
    k = az_rank_of(c);
    if (flipped) k = az_flip_rank(k); /* Z-A (as the Artists page) */
    return (unsigned char)k;
}

unsigned char songs_title_rank(void *rec, int flipped) {
    int k = az_rank_of(cc_name_initial(st_title(sg_name(rec))));
    if (flipped) k = az_flip_rank(k);
    return (unsigned char)k;
}

/* The stock list in the other order, in place: the records (REC_SIZE bytes, as the queue reversal of so_play_dir and the shuffle's swaps) are exchanged. */
void songs_reverse_from(void *list, unsigned from) {
    unsigned n = list ? deque_size(list) : 0, i;
    char tmp[REC_SIZE];
    if (from >= n) return;
    for (i = 0; i < (n - from) / 2; ++i) {
        void *a = deque_at(list, from + i), *b = deque_at(list, n - 1 - i);
        memcpy(tmp, a, REC_SIZE), memcpy(a, b, REC_SIZE), memcpy(b, tmp, REC_SIZE);
    }
}

void songs_reverse(void *list) { songs_reverse_from(list, 0); }

/* The songs being sorted, their name keys (Title: one a song; else the artist's, then the album's), optional per-row
 * disc numbers (local playlists store the playlist id in REC_DISC), and the order. */
static void **sg_rec __attribute__((section(".scratch")));
static const char **sg_key __attribute__((section(".scratch")));
static int *sg_disc __attribute__((section(".scratch")));
static unsigned sg_n __attribute__((section(".scratch")));
static int sg_asc __attribute__((section(".scratch")));
static int sg_by __attribute__((section(".scratch"))), sg_rev __attribute__((section(".scratch")));
static int sg_tags __attribute__((section(".scratch")));

static int sg_disc_row(void *arg, int argc, char **argv, char **names) {
    int id, disc;
    (void)arg, (void)names;
    if (argc != 2 || !sg_disc || !sg_rec || !argv[0] || !argv[1]) return 0;
    id = atoi(argv[0]), disc = atoi(argv[1]);
    if (disc <= 0) return 0;
    if (sg_asc) {
        unsigned lo = 0, hi = sg_n;
        while (lo < hi) {
            unsigned mid = lo + (hi - lo) / 2;
            int mid_id = I(sg_rec[mid], REC_ID);
            if (mid_id < id)
                lo = mid + 1;
            else if (mid_id > id)
                hi = mid;
            else {
                sg_disc[mid] = disc;
                break;
            }
        }
    } else {
        unsigned i;
        for (i = 0; i < sg_n; ++i)
            if (I(sg_rec[i], REC_ID) == id) {
                sg_disc[i] = disc;
                break;
            }
    }
    return 0;
}

/* Real disc numbers for a local playlist's rows: stock stores the playlist id in playlist.cd_num (REC_DISC), so read
 * songtable.cd_num in one join without touching *pdeq_showlist or mutating REC_DISC. CROSS JOIN puts songtable on the
 * outer loop so SQLite builds the transient index over this playlist's rows instead of all of songtable; qualifying
 * main.songtable keeps pq_filter from adding per-row LIKE checks across the whole library. */
static void sg_load_discs(int pl_id, unsigned n) {
    char sql[224];
    unsigned i;
    sg_disc = calloc(n, sizeof *sg_disc);
    if (!sg_disc) return;
    sg_n = n, sg_asc = 1;
    for (i = 1; i < n; ++i)
        if (I(sg_rec[i], REC_ID) <= I(sg_rec[i - 1], REC_ID)) {
            sg_asc = 0;
            break;
        }
    snprintf(sql, sizeof sql,
             "select p.id,s.cd_num from main.songtable s cross join playlist p on s.fileurl=p.fileurl and "
             "s.time=p.time and s.time_end=p.time_end where p.cd_num=%d and p.id<>p.cd_num and s.cd_num>0",
             pl_id);
    if (toolsQueryDbTable(STOCK_DB_PATH, sql, (void *)sg_disc_row, 0) < 0) {
        free(sg_disc);
        sg_disc = (int *)0;
    }
}

static const char *sg_text(const void *ctx, unsigned i) {
    void *const *rec = (void *const *)ctx;
    if (sg_by == SONGS_BY_TITLE) {
        const char *t = sg_name(rec[i]);
        return sg_tags ? st_title(t) : t;
    }
    if (i & 1) {
        const char *al = cc_str(rec[i / 2], REC_ALBUM);
        return sg_tags ? st_album(al) : al;
    }
    {
        const char *ar = cc_str(rec[i / 2], REC_ARTIST);
        return sg_tags ? st_person(ar) : ar;
    }
}

/* Names a and b by their keys, one that is not there last in either direction. */
static int sg_names(const char *a, const char *b, int rev) {
    int d;
    if (!*a || !*b) return !*a - !*b;
    d = cc_key_cmp(a, b);
    return rev ? -d : d;
}

static int sg_year(void *rec) {
    int y = I(rec, REC_YEAR);
    return y >= 1000 && y <= 2999 ? y : 0;
}

static int sg_cmp(unsigned a, unsigned b) {
    void *ra = sg_rec[a], *rb = sg_rec[b];
    int d;
    if (sg_by == SONGS_BY_CREATED) {
        unsigned ca = (unsigned)I(ra, REC_TIME_CREATE), cb = (unsigned)I(rb, REC_TIME_CREATE);
        if (!ca || !cb)
            d = !ca - !cb;
        else
            d = sg_rev ? (ca > cb) - (ca < cb) : (cb > ca) - (cb < ca);
    } else if (sg_by == SONGS_BY_YEAR) {
        int ya = sg_year(ra), yb = sg_year(rb);
        if (!ya || !yb)
            d = !ya - !yb; /* songs without a valid year stay last in both directions */
        else
            d = sg_rev ? ya - yb : yb - ya;
    } else if (sg_by == SONGS_BY_TITLE)
        d = sg_names(sg_key[a], sg_key[b], sg_rev);
    else {
        d = sg_by == SONGS_BY_ARTIST ? sg_names(sg_key[2 * a], sg_key[2 * b], sg_rev) : 0;
        if (!d) d = sg_names(sg_key[2 * a + 1], sg_key[2 * b + 1], sg_by == SONGS_BY_ALBUM && sg_rev);
        if (!d) d = cc_nocase(cc_str(ra, REC_ALBUM), cc_str(rb, REC_ALBUM)); /* ("Wall" and "The Wall") */
        if (!d) {
            int da = sg_disc ? sg_disc[a] : I(ra, REC_DISC), db = sg_disc ? sg_disc[b] : I(rb, REC_DISC);
            d = (da > db) - (da < db);
        }
        if (!d) d = I(ra, REC_TRACK) - I(rb, REC_TRACK);
    }
    return d ? d : a < b ? -1 : a > b;
}

static int sg_sort(void *list, unsigned from, int by, int rev, int pl_id, int tags) {
    unsigned total = list ? deque_size(list) : 0, n = from < total ? total - from : 0, i, *v;
    char tmp[REC_SIZE];
    int need_keys = by != SONGS_BY_YEAR && by != SONGS_BY_CREATED;
    int need_discs = pl_id >= 0 && (by == SONGS_BY_ARTIST || by == SONGS_BY_ALBUM);
    int st_ok = 1, ok;
    if (n < 2) return 1;
    v = calloc(n, sizeof *v);
    sg_rec = calloc(n, sizeof *sg_rec);
    sg_key = (const char **)0;
    sg_disc = (int *)0;
    sg_by = by, sg_rev = rev, sg_tags = tags;
    if (v && sg_rec) {
        for (i = 0; i < n; ++i) v[i] = i, sg_rec[i] = deque_at(list, from + i);
        if (need_keys) {
            if (tags) st_ok = st_begin();
            sg_key = cc_name_keys(by == SONGS_BY_TITLE ? n : 2 * n, sg_text, sg_rec);
        }
        if (need_discs && (!need_keys || sg_key)) sg_load_discs(pl_id, n);
    }
    ok = st_ok && v != (unsigned *)0 && sg_rec != (void **)0 && (!need_keys || sg_key != (const char **)0) &&
         (!need_discs || sg_disc != (int *)0);
    if (v && sg_rec && (!need_keys || sg_key)) {
        cc_heapsort(v, n, sg_cmp);
        for (i = 0; i < n; ++i) { /* place i gets record v[i], a cycle at a time; a place that is done names itself */
            unsigned at = i;
            if (v[i] == i) continue;
            memcpy(tmp, sg_rec[i], REC_SIZE);
            while (v[at] != i) {
                unsigned from = v[at];
                memcpy(sg_rec[at], sg_rec[from], REC_SIZE);
                v[at] = at, at = from;
            }
            memcpy(sg_rec[at], tmp, REC_SIZE);
            v[at] = at;
        }
    }
    free(v);
    free(sg_rec);
    free((void *)sg_key);
    free(sg_disc);
    sg_rec = (void **)0, sg_key = (const char **)0, sg_disc = (int *)0, sg_n = 0;
    return ok;
}

int songs_sort(void *list, int by, int rev) { return sg_sort(list, 0, by, rev, -1, 1); }
int songs_sort_src(void *list, int by, int rev) { return sg_sort(list, 0, by, rev, -1, 0); }
int songs_sort_src_from(void *list, unsigned from, int by, int rev) { return sg_sort(list, from, by, rev, -1, 0); }
int songs_sort_playlist(void *list, int by, int rev, int pl_id) { return sg_sort(list, 0, by, rev, pl_id, 1); }

/* What a genre's stock row tap leaves in the browsing record (@0x53784c): classinfo[0] = 0xff09, the name (0x80 bytes, cut as snprintf cuts it) at + 0x30d, the byte + 0xc. */
static void sg_genre_info(const char *name, int unknown) { songs_genre_record(name, unknown); }

/* The browsing record a stock genre row tap leaves: sg_genre_info and the genre split's per-tag queries (patch/genresplit.c) write it the same way. */
void songs_genre_record(const char *name, int unknown) {
    unsigned char *ci = (unsigned char *)CLASSINFO;
    unsigned i;
    *(int *)ci = CLASS_GENRE_SONGS;
    memset(ci + CLASSINFO_GENRE, 0, CLASSINFO_GENRE_SIZE);
    for (i = 0; name[i] && i < CLASSINFO_GENRE_SIZE - 1; ++i) ci[CLASSINFO_GENRE + i] = (unsigned char)name[i];
    ci[CLASSINFO_GENRE_UNKNOWN] = unknown != 0;
}

/* The browsing record as the class listed needs it (another page's query may have changed it): a playlist's id in classinfo[1], a genre's name, an artist's whole
 * record. */
void songs_classinfo(const songs_list_t *l) {
    if (l->cls == CLASS_PLAYLIST_SONGS)
        *(int *)(CLASSINFO + CLASSINFO_ARG) = l->pl_id;
    else if (l->cls == CLASS_GENRE_SONGS)
        sg_genre_info(l->name, l->pl_id);
    else if (l->cls == CLASS_ARTIST_SONGS || l->cls == CLASS_14)
        memcpy((void *)CLASSINFO, l->ci, CLASSINFO_SIZE);
}

/* The stock query of the class listed (into *pdeq_showlist), the browsing record put back first. */
int songs_query(const songs_list_t *l) {
    if (l->album) return loadAlbumdetailList((int)l->from, l->album);
    songs_classinfo(l);
    if (l->gsplit)
        return gs_fill(
            l->name, l->pl_id); /* every tag that names it, asked through the stock genre query (patch/genresplit.c) */
    if (l->split)
        return as_fill(
            l->name,
            l->pl_id); /* the browsing record is as songs_open_artist left it; the list is the artist's songs */
    return loadLocalClassList(l->cls);
}

/* The grey line of a record in a list of class cls. */
const char *songs_sub(void *rec, int cls, char *buf, unsigned size) {
    const char *sub =
        cc_str(rec, cls == CLASS_ARTIST_SONGS
                        ? REC_ALBUM
                        : REC_ARTIST); /* an artist's list: the artist is the title, the album the grey line */
    if (cls ==
        CLASS_OFTEN) { /* Most Played: "12 plays · Artist" (the count first, a long artist is the part that is cut); REC_TRACK = plays - 1 */
        int plays = I(rec, REC_TRACK) + 1;
        char count[48];
        m1_fmt(count, sizeof count, TR(plays == 1 ? "%d play" : "%d plays"), plays);
        snprintf(buf, size, "%s%s%s", count, sub[0] ? " \xc2\xb7 " : "", sub);
        sub = buf;
    }
    return sub;
}

/* Recently Added's albums (docs/modules/recent-albums.md) */
/* sort_flag of "Time added (descending)": getAllMusic runs sort_time_desc, `select * from songtable ORDER BY time_create desc` */
#define RV_SORT_TIME_DESC 3

typedef struct {
    unsigned hash, row; /* top bit of row marks an album already emitted into rows[] */
} sg_rv_t;

static int sg_rv_less(const sg_rv_t *a, const sg_rv_t *b) {
    return a->hash != b->hash ? a->hash < b->hash : a->row < b->row;
}

/* The albums of the newest songs: the full `time_create desc` query (stock's "Time added (descending)" order, sort_flag 3 of getAllMusic, the flag put back at once),
 * each song resolved to the library album row of its album name (getAllAlbum groups by album COLLATE NOCASE, so a compilation's tracks all find the row of the album, and
 * so does its cover key), the first SONGS_RV_MAX distinct rows in order; a song with no album is skipped. Uses a hash-sorted index over albums for O((M + N) log M) matching
 * (exact cc_nocase verification on hash hits, linear fallback on OOM). The query replaces *pdeq_showlist: the songs view reads its list again when it comes back. */
unsigned songs_recent_albums(void *albums, int cls, unsigned *rows) {
    static const unsigned gap[] = {3937, 1750, 701, 301, 132, 57, 23, 10, 4, 1};
    void *list;
    unsigned i, j, g, n, m = 0, rn = 0, nlib = albums ? deque_size(albums) : 0;
    int flag = *(int *)SORT_FLAG;
    sg_rv_t *idx;
    *(int *)SORT_FLAG = RV_SORT_TIME_DESC;
    list = loadLocalClassList(CLASS_ALL_SONGS) > 0 ? *(void **)PDEQ_SHOWLIST : (void *)0;
    *(int *)SORT_FLAG = flag;
    *(int *)G_CLASS_TYPE = cls;
    n = list && nlib ? deque_size(list) : 0;
    if (!n) return 0;
    idx = calloc(nlib, sizeof *idx);
    if (idx) {
        for (i = 0; i < nlib; ++i) {
            void *r = deque_at(albums, i);
            const char *a = cc_str(r, REC_ALBUM);
            if (I(r, REC_ID) == -1 || !*a) continue;
            idx[m].hash = m1_fnv_fold(FNV_SEED, a);
            idx[m].row = i;
            ++m;
        }
        for (g = 0; m > 1 && g < sizeof gap / sizeof gap[0]; ++g)
            for (i = gap[g]; i < m; ++i) {
                sg_rv_t x = idx[i];
                for (j = i; j >= gap[g] && sg_rv_less(&x, &idx[j - gap[g]]); j -= gap[g]) idx[j] = idx[j - gap[g]];
                idx[j] = x;
            }
        for (i = 0; m && i < n && rn < SONGS_RV_MAX; ++i) {
            const char *album = cc_str(deque_at(list, i), REC_ALBUM);
            unsigned h, lo = 0, hi = m;
            if (!*album) continue;
            h = m1_fnv_fold(FNV_SEED, album);
            while (lo < hi) {
                unsigned mid = (lo + hi) / 2;
                if (idx[mid].hash < h)
                    lo = mid + 1;
                else
                    hi = mid;
            }
            for (; lo < m && idx[lo].hash == h; ++lo) {
                unsigned r = idx[lo].row & 0x7fffffffu;
                if (!cc_nocase(cc_str(deque_at(albums, r), REC_ALBUM), album)) {
                    if (!(idx[lo].row & 0x80000000u)) {
                        idx[lo].row |= 0x80000000u;
                        rows[rn++] = r;
                    }
                    break;
                }
            }
        }
        free(idx);
        return rn;
    }
    for (i = 0; i < n && rn < SONGS_RV_MAX; ++i) {
        const char *album = cc_str(deque_at(list, i), REC_ALBUM);
        if (!*album) continue;
        for (j = 0; j < rn && cc_nocase(cc_str(deque_at(albums, rows[j]), REC_ALBUM), album); ++j) {
        }
        if (j < rn) continue; /* an album already in */
        for (j = 0; j < nlib; ++j) {
            void *r = deque_at(albums, j);
            if (I(r, REC_ID) != -1 && !cc_nocase(cc_str(r, REC_ALBUM), album)) {
                rows[rn++] = j;
                break;
            }
        }
    }
    return rn;
}

/* Playing: the stock Songs row's handler (@0x529208: loadSongList of the shown list, then Now Playing at the row), as Shuffle Songs does it (patch/shuffle.c) */

/* The stock list as the queue: loadSongList runs the class query again and keeps classinfo for the memory playback. */
int songs_play(const songs_list_t *l, void *list, int at, int how, void (*open)(void *queue, int idx, int cls),
               int flipped) {
    int r;
    songs_classinfo(l);
    if (l->split || l->gsplit ||
        l->own) /* a split's songs and a list the page has sorted are the queue as they are (patch/songops.c so_play_own); the stock genre query on a split name finds nothing */
        r = so_play_own(list, at, how, open);
    else
        r = so_play_dir(l->cls, list, at, how, open, flipped);
    if (r == 0 && l->cls == CLASS_PLAYLIST_SONGS) plm_played(l->pl_id, l->name); /* (nothing started: no Last Played) */
    return r;
}

/* A playlist's edits */

/* Remove from Playlist, a stock playlist's select mode trash (docs/modules/playlists.md "Remove from Playlist"): the stock delete (so_delete) would take each song out of every playlist that holds it
 * and offers to delete the file, so this playlist's marked rows leave by their own row ids instead (so_remove_ids), after a confirm. The ids are taken before the dialog (it is modal: the page may
 * read its list again under it); no file is ever deleted from here. */
int songs_remove_marked(int pl_id, const char *name, void *list, unsigned count, const unsigned char *bits, unsigned n,
                        int valid) {
    char buf[200];
    unsigned done = 0;
    int *ids, yes;
    if (!n) {
        pod_toast(TR("msg_delsongfailed"));
        return 0;
    }
    if (!valid) return 1; /* (another page's query replaced the list: the marks are of rows no longer shown) */
    ids = so_marked_ids(list, count, bits, n);
    if (!ids) return 0;
    m1_fmt(buf, sizeof buf, TR(n == 1 ? "Remove %d song from this playlist?" : "Remove %d songs from this playlist?"),
           (int)n);
    yes = pod_confirm(buf);
    if (yes) done = so_remove_ids(ids, n);
    free(ids);
    if (!yes) return 0;
    if (done) plm_updated(pl_id, name);
    pod_toast(TR(done ? "Removed from Playlist" : "Can't remove from playlist"));
    return 1;
}

/* Remove from Playlist for one row (the sheet's last row on a stock playlist): the row leaves by the row id of the menu's copy (so a list read again under the sheet cannot point it at another
 * row; a copy of another playlist's row is refused), no dialog, then the toast and the list read again with its scroll offset. */
int songs_remove(int pl_id, const char *name, void *rec) {
    int id = I(rec, REC_ID);
    unsigned done;
    if (I(rec, REC_DISC) != pl_id || !PL_SONG_ROW(rec)) return 0;
    done = so_remove_ids(&id, 1);
    if (done) plm_updated(pl_id, name);
    pod_toast(TR(done ? "Removed from Playlist" : "Can't remove from playlist"));
    return done != 0;
}

/* Row `from` dropped on slot `to`: the rows of that range take their ids in the new order (so_reorder_rows). A write that
 * did not run says so and changes nothing. */
int songs_reorder(int pl_id, const char *name, void *list, int from, int to) {
    int lo = from < to ? from : to, hi = from < to ? to : from, i, ok = 0;
    unsigned n = (unsigned)(hi - lo + 1);
    int *ids = calloc(n, sizeof *ids);
    if (ids) {
        ok = 1;
        for (i = lo; i <= hi; ++i) {
            void *rec = deque_at(list, (unsigned)i);
            ids[i - lo] = I(rec, REC_ID);
            if (I(rec, REC_DISC) != pl_id) ok = 0;
        }
        ok = ok && so_reorder_rows(pl_id, ids, n, (unsigned)(from - lo), (unsigned)(to - lo));
        free(ids);
    }
    if (!ok) {
        pod_toast(TR("Can't reorder playlist"));
        return 0;
    }
    plm_updated(pl_id, name);
    return 1;
}

/* The sort: the stock sort_flag and [SYSSET] SORTSELECT, as the stock dialog's row handler sets them */

static void sg_set_flag(int flag) {
    *(int *)SORT_FLAG = flag;
    write_int_config(flag, "SYSSET", "SORTSELECT");
}

/* Clean Up Playlist (the card's row on a playlist; docs/modules/playlists.md "Clean Up Playlist"). Stock Update Library never touches the playlist table, so a song
 * whose file left the card (deleted, or moved to another folder) stays in the playlist with its old path. The row checks this playlist's songs against the card
 * (sg_gone: so_gone_mark, only paths under /mnt/mmc/). First the repair, unasked (so_relink: nothing is lost by it): a missing row whose song is in the library
 * under another path gets that path, and the list is read again. Then, for the rows still missing, a confirm and the removal (so_clean: this playlist's rows by their
 * own ids, never a file, never another playlist). Guards, nothing written: no card (/tmp/mmc_add, the stock "No TF Card Found"); a card that is in but not mounted
 * (m1_card_mounted: every path would look missing); nothing missing. The page's select bitset holds the marks (the page is not in select mode) and is cleared again;
 * the rows are marked again after the dialog (it is modal: the page may have read its list again under it) and only those that were asked about (their row ids,
 * so_marked_ids / so_keep_ids) and are still missing are removed: a file that went under the dialog is left for the next clean-up. */
static unsigned songs_gone(const songs_clean_t *c) {
    void *list;
    unsigned n, checked;
    unsigned char *bits;
    return c->get(&list, &n, &bits) && n && bits ? so_gone_mark(list, n, bits, &checked) : 0;
}

void songs_clean(const songs_clean_t *c) {
    char buf[200];
    unsigned gone, fixed, done = 0, n;
    unsigned char *bits;
    void *list;
    if (!so_card()) {
        pod_toast(TR("msg_nottf"));
        return;
    }
    if (!c->get(&list, &n, &bits))
        c->reload(); /* (another page's query replaced the stock list: read again, then check what is shown) */
    gone = songs_gone(c);
    if (!gone) {
        pod_toast(TR("All songs are on the card"));
        return;
    }
    c->get(&list, &n, &bits);
    if (!m1_card_mounted()) {
        memset(bits, 0, (n + 7) / 8);
        pod_toast(TR("Card not readable, nothing removed"));
        return;
    }
    fixed = so_relink(list, n, bits);
    if (fixed) c->reload(); /* the rows with their new paths (the marks go with the old list) */
    gone = songs_gone(c);
    if (gone) {
        m1_fmt(buf, sizeof buf,
               TR(gone == 1 ? "Remove %d missing song from this playlist?"
                            : "Remove %d missing songs from this playlist?"),
               (int)gone);
        c->get(&list, &n, &bits);
        int *ids = so_marked_ids(list, n, bits, gone); /* the rows the dialog's count is of */
        if (ids && pod_confirm(buf) && so_card() && m1_card_mounted() && songs_gone(c)) {
            c->get(&list, &n, &bits);
            if (so_keep_ids(list, n, bits, ids, gone)) done = so_clean(list, n, bits);
        }
        free(ids);
    }
    c->get(&list, &n, &bits);
    if (bits && n) memset(bits, 0, (n + 7) / 8);
    if (done || fixed) plm_updated(c->pl_id, c->name);
    if (done) {
        pod_toast(TR("Playlist cleaned up"));
        c->reload();
    } else if (fixed) {
        m1_fmt(buf, sizeof buf, TR(fixed == 1 ? "%d song updated" : "%d songs updated"), (int)fixed);
        pod_toast(buf);
    }
}

/* The stock list of playlists (getAllPlayList into *pdeq_playlist, as New Playlist reads it) has another playlist called name: 1. A list that cannot be read is no duplicate (the statement still
 * names one row). The stock read writes "Playlists" into nagvation_title: the title is put back whatever the read gave. */
static int sg_pl_taken(int id, const char *name) {
    char title[NAV_TITLE_SIZE];
    void *list;
    unsigned i, n;
    int got;
    memcpy(title, (void *)NAV_TITLE, sizeof title);
    got = loadLocalClassList(CLASS_PLAYLISTS);
    memcpy((void *)NAV_TITLE, title, sizeof title);
    if (got <= 0) return 0;
    list = *(void **)PDEQ_PLAYLIST;
    n = list ? deque_size(list) : 0;
    for (i = 0; i < n; ++i) {
        void *r = deque_at(list, i);
        if (I(r, REC_DISC) != id && (!strcmp(cc_str(r, REC_TITLE), name) || !strcmp(cc_str(r, REC_NAME), name)))
            return 1;
    }
    return 0;
}

/* Done: an unchanged name does nothing; another playlist's name is stock's "already exists" message; else one statement renames the header row (so_rename_pl). Then stock's
 * nagvation_title when it held the old name, and a Home pin of this playlist (pins_rename_playlist) follow; the Playlists page reads its list again when it is
 * back in front (the database changed). A statement that did not run changes nothing and says so. */
int songs_rename(int pl_id, char *name, unsigned size, const char *to) {
    char old[0x100];
    if (!to || !*to || strlen(to) > KB_MAX || !strcmp(to, name)) return 0;
    if (sg_pl_taken(pl_id, to)) {
        pod_toast(TR("msg_playlistexist"));
        return 0;
    }
    if (!so_rename_pl(pl_id, to)) {
        pod_toast(TR("Can't rename playlist"));
        return 0;
    }
    snprintf(old, sizeof old, "%s", name);
    plm_rename(pl_id, old, to); /* its times follow the name (and it is updated) */
    snprintf(name, size, "%s", to);
    if (!strcmp((const char *)NAV_TITLE, old)) snprintf((char *)NAV_TITLE, 0x200, "%s", to);
    pins_rename_playlist(pl_id, old, to);
    plc_rename(pl_id, old, to);
    return 1;
}

/* Pins the playlist to the top of Home, or takes the pin away (patch/pins.c): its id and name, and the mosaic's album keys from the list the page holds (grid_mosaic_keys, as the header's tile). */
void songs_pin(int pl_id, const char *name, void *list, unsigned count, void *albums) {
    unsigned key[4];
    int nk;
    if (pins_has_playlist(
            pl_id,
            name)) { /* (an unreadable pins file: has is 0 and the pin below refuses with the toast, said once) */
        pins_unpin_playlist(pl_id, name);
        return;
    }
    memset(key, 0, sizeof key);
    nk = count ? grid_mosaic_keys(list, albums, key, (int *)0) : 0;
    pins_pin_playlist(pl_id, name, key, (unsigned)nk);
}

int songs_sort_pick(int k, int sort, int *rev) {
    if (k == (sort > 3 ? 3 : sort)) {
        if (k == 3) { /* Recently Added: Newest First <-> Oldest First */
            sg_set_flag(sort == 3 ? 4 : 3);
        } else { /* Title, File Name, Format: A-Z <-> Z-A, saved first (a save that fails changes nothing) */
            int r = !*rev;
            if (home_write_atomic(SONGS_SORT_FILE, r ? "a\n" : "0\n") != 0) return 0;
            *rev = r;
        }
    } else { /* another order, in its default direction */
        if (*rev && home_write_atomic(SONGS_SORT_FILE, "0\n") == 0) *rev = 0;
        sg_set_flag(k);
    }
    return 1;
}

/* The openers */

static int sg_split_next
    __attribute__((section(".scratch"))); /* songs_open_artist: the page about to open is an artist split's */
static int gs_split_next
    __attribute__((section(".scratch"))); /* songs_open_genre_split: the page about to open is a genre split's */

/* The page of a local list (patch/lvsongs.c); home: the tile whose stock page opens where it cannot, or -1. */
static int sg_open(int cls, int pl_id, const char *key, const char *name, int home) {
    songs_list_t l = {cls, pl_id, sg_split_next, gs_split_next, name, (const unsigned char *)CLASSINFO, (void *)0,
                      0,   0};
    int r = lvsongs_open(&l, key);
    sg_split_next = gs_split_next = 0;
    return r && home >= 0 ? pod_home_open(home) : r;
}

/* The M1+ Music menu's Songs row. A window that will not open leaves the stock Songs page, through the Home dispatcher. 0 once something is requested. */
int songs_open(void) { return sg_open(CLASS_ALL_SONGS, 0, (const char *)0, "", HOME_MYMUSIC); }

/* The lists the menu's rows open on this page (tools/pod_pages.py ACT_LIST, the row's argument is the stock Home tile): the tile, its class, the title's key (the row's text). */
static const struct {
    int home, cls;
    const char *key;
} SG_LISTS[] = {
    {HOME_FAV, CLASS_FAV, "Favorites"},
    {HOME_RECENTADD, CLASS_RECENTADD, "Recently Added"},
    {HOME_RECENT, CLASS_RECENT, "Recently Played"},
    {HOME_MOST, CLASS_OFTEN, "Most Played"},
    {HOME_HIRES, CLASS_HIRES, "hr"},
};

/* A list row of the menu. A window that will not open, or a tile that is not one of the lists, leaves the tile's stock page. */
int songs_open_list(int home) {
    unsigned i;
    for (i = 0; i < sizeof SG_LISTS / sizeof SG_LISTS[0]; ++i)
        if (SG_LISTS[i].home == home) return sg_open(SG_LISTS[i].cls, 0, SG_LISTS[i].key, "", home);
    return pod_home_open(home);
}

/* The Playlists page's tap on playlist `id` called `name`: -1 when the page did not open (the caller opens the stock songs page). */
int songs_open_playlist(int id, const char *name) {
    return sg_open(CLASS_PLAYLIST_SONGS, id, (const char *)0, name, -1);
}

/* The Genres page's tap on the genre `name` (unknown: its Unknown Genre row): the genre's songs, titled with the name. A window that will not open leaves the stock row tap's
 * own sequence (@0x53784c: the browsing record, then allmusic_page with 0xff09; the stock query sets the page's title), so the stock Songs page opens. */
int songs_open_genre(const char *name, int unknown) {
    int r = sg_open(CLASS_GENRE_SONGS, unknown != 0, (const char *)0, name, -1);
    if (r) {
        sg_genre_info(name, unknown);
        navigator_to_with_context("allmusic_page", (const void *)CLASS_GENRE_SONGS);
    }
    return r;
}

/* A genre row the genre split made (patch/genresplit.c gs_is_row): its songs are the songs of every tag that names it, answered by gs_fill. No fallback to the stock page: the stock query on a
 * split name finds nothing, so it would open an empty list. -1 when the page did not open. */
int songs_open_genre_split(const char *name, int unknown) {
    int r;
    gs_split_next = 1;
    r = sg_open(CLASS_GENRE_SONGS, unknown != 0, (const char *)0, name, -1);
    gs_split_next = 0;
    return r;
}

/* The artist's (scope CLASS_ARTISTS) or composer's (CLASS_COMPOSERS) songs as the stock All songs card gets them (the two queries songs_open_artist runs, no page):
 * loadAlbumList(0xf004 / 0xf005, row) fills the browsing record and the albums, the last one the All songs row (getAlbumByArtist and getAlbumByComposer both append it),
 * and loadAlbumdetailList(0xff01 / 0xff02, that row) turns the record into class 0xff11's / 0xff14's and lists the songs. Returns that stock list (in *pdeq_showlist,
 * good until the next query), or NULL when there is no All songs row. */
void *songs_artist_list(void *artist, unsigned scope) {
    void *list, *row;
    unsigned n;
    int comp = scope == CLASS_COMPOSERS;
    if (!artist) return (void *)0;
    if (!comp && as_is_row(artist)) return as_load(artist); /* the artist split's row: its songs, patch/artsplit.c */
    loadAlbumList(comp ? CLASS_COMPOSERS : CLASS_ARTISTS, artist);
    list = *(void **)PDEQ_SHOWLIST;
    n = list ? deque_size(list) : 0;
    row = n ? deque_at(list, n - 1) : (void *)0;
    if (!row || I(row, REC_ID) != ID_ALL_SONGS) return (void *)0;
    loadAlbumdetailList(comp ? CLASS_COMPOSER_ALBUMS : CLASS_ARTIST_ALBUMS, row);
    return *(void **)PDEQ_SHOWLIST;
}

/* Cover Flow's artist page and the scoped Albums page's All Songs tile (`artist`: the Artists row, the name in REC_TITLE; scope CLASS_ARTISTS, or CLASS_COMPOSERS for
 * a composer's row): every song of the artist or composer (songs_artist_list), class 0xff11 or 0xff14. The page keeps the record. -1 when the page did not open or there
 * is no All songs row (the caller opens the stock page). */
int songs_open_artist(void *artist, unsigned scope) {
    int split = scope != CLASS_COMPOSERS && as_is_row(artist), unknown = split && I(artist, REC_ID) == -1;
    if (!artist || !songs_artist_list(artist, scope)) return -1;
    sg_split_next = split;
    return sg_open(scope == CLASS_COMPOSERS ? CLASS_14 : CLASS_ARTIST_SONGS, unknown, (const char *)0,
                   cc_str(artist, REC_TITLE), -1);
}

/* The artist's (or composer's: scope CLASS_COMPOSERS) albums page's Play (how SO_IN_ORDER: the songs in order from the first) and Shuffle (SO_SHUFFLE: the stock Shuffle
 * mode from a random song), the way this page's pills play the list: the two queries, then so_play on class 0xff11 (a composer's 0xff14, the class the stock All songs
 * row leaves; the record is fresh). -1 when there is nothing to play. */
int songs_play_artist(void *artist, unsigned scope, int how) {
    return songs_play_artist_to(artist, scope, how, pod_start_player);
}

int songs_play_artist_to(void *artist, unsigned scope, int how, void (*open)(void *queue, int idx, int cls)) {
    void *list = songs_artist_list(artist, scope);
    if (!list || !deque_size(list)) return -1;
    if (scope != CLASS_COMPOSERS && as_is_row(artist)) { /* the artist split's songs are the queue as they are */
        so_play_own(list, how == SO_SHUFFLE ? -1 : 0, how, open);
        return 0;
    }
    so_play(scope == CLASS_COMPOSERS ? CLASS_14 : CLASS_ARTIST_SONGS, list, how == SO_SHUFFLE ? -1 : 0, how, open);
    return 0;
}

/* A library source's list (patch/libsrc.h), titled `title`: LS_SONGS, LS_FAVORITES or LS_DOWNLOADED; with scope, a row of the
 * source: LS_PLAYLISTS its tracks, LS_SONGS an artist's songs. src NULL or &lib_stock: today's page of LS_SONGS or
 * LS_FAVORITES. -1 when it did not open. */
int songs_open_src_in(const lib_src_t *src, int which, void *scope, const char *title) {
    if (!src || src == &lib_stock) {
        if (which == LS_SONGS) return songs_open();
        return which == LS_FAVORITES ? songs_open_list(HOME_FAV) : -1;
    }
    if (which != LS_SONGS && which != LS_FAVORITES && which != LS_DOWNLOADED && which != LS_DOWNLOADING &&
        which != LS_PLAYLISTS)
        return -1;
    if (which == LS_PLAYLISTS && !scope) return -1;
    return lvsongs_open_src(src, which, scope, title ? title : "");
}

int songs_open_src(const lib_src_t *src, int which, const char *title) {
    return songs_open_src_in(src, which, (void *)0, title);
}
