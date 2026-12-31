/* M1+ Music Folders: the stock folder state (folder_enter, folder_back, folder_reload; the shown list is *pdeq_showlist)
 * for the page drawn by patch/lvfolders.c (docs/modules/folders.md): a level's index and order, play, delete, the folder
 * sheet, Home pins.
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
#include "entries.h"
#include "selmode.h"
#include "rowmenu.h"
#include "folders.h"
#include "pins.h"

#define FO_CLASS 1 /* the stock folder page's class (loadSongList, batch_delete_file, the picker) */
#define FO_SQL_PATH 300 /* the longest path a library lookup is made for */
/* the most entries a level may have for Date Modified: one statx each, run when the level is read (more: the row is not
   offered there and the level shows by Name) */
#define FO_STAT_MAX 2000
#define FO_AT_FDCWD (-100)
#define FO_STATX_MTIME 0x40u /* STATX_MTIME; stx_mtime.tv_sec is the word at byte 112 of the 256-byte struct statx */

/* The glyphs are the menu rows' images (pod_ic_folders, pod_ic_playlists, pod_ic_cdripper, pod_ic_nowplaying: the wave) and three of ours (tools/mod_icons.py FOLDER_ROWS) */
enum { FO_I_FOLDER, FO_I_SD, FO_I_USB, FO_I_CD, FO_I_LIST, FO_I_FILE, FO_I_WAVE, FO_ICONS };
static const char *const FO_ICON_NAME[FO_ICONS] = {"pod_ic_folders",   "fo_ic_sd",         "pod_ic_usbmode",
                                                   "pod_ic_cdripper",  "pod_ic_playlists", "fo_ic_file",
                                                   "pod_ic_nowplaying"};

#define P(w, off) (*(void **)((char *)(w) + (off)))

/* The level: the stock list as a page shows it, for this page and the LVGL one (patch/lvfolders.c, patch/folders.h). The index is of the stock list as long as that list is still in *pdeq_showlist, as big, and starts with
 * the same record. */
static const fo_level_t *fo_by __attribute__((
    section(".scratch"))); /* the level being sorted or a queue reordered: the comparators take no context */
static unsigned *fo_rk __attribute__((section(".scratch"))); /* the queue's play ranks while fo_reorder runs */

int fol_valid(const fo_level_t *l) { return grid_list_same(*(void **)PDEQ_SHOWLIST, l->list, l->count, l->first); }
static int fol_type(const fo_level_t *l, int rec) { return I(deque_at(l->list, (unsigned)rec), REC_TYPE); }
static const char *fol_name(const fo_level_t *l, int rec) { return cc_str(deque_at(l->list, (unsigned)rec), REC_NAME); }
static const char *fol_url(const fo_level_t *l, int rec) { return cc_str(deque_at(l->list, (unsigned)rec), REC_PATH); }
int fol_root(void) { return *(int *)FOLDER_LAYER <= 1; } /* the list of storages: nothing to select there */
int fol_m3u(void) { return *(char *)FOLDER_M3U != 0; } /* the level is a playlist file's tracks */
/* The root list says "Folders" (the stock title is the singular), a folder its name. */
const char *fol_title(void) { return fol_root() ? TR("Folders") : (const char *)FOLDER_TITLE; }

/* The order (docs/modules/folders.md "Order"): the stock list is never reordered; `vis` (the records shown) is sorted. Folders come before files in every order. Name: the lists' name order
 * (cc_key_cmp: digit runs by value, case folded), Z-A reversed inside each group. Date Modified: newest first, one statx per entry. Type: the extension, then the name; Z-A reverses the extension
 * only, and folders (no type) stay by name. A level of the storages and a playlist file's tracks keep their own order.
 * The tracks of a CUE image (stock's parser @0x5eabdc makes one record per TRACK: the name is the TITLE, the path is the image's for all of them) are ordered as the image file would be
 * (its file name, its type, its date) and stay together in the CUE's order (by start) in every order and direction, as stock's own comparator keeps them (@0x5e1c30: two CUE records of
 * one path are never exchanged, two of different paths go by path). */
static int fo_group(int rec) {
    return fol_type(fo_by, rec) == T_FILE || fol_type(fo_by, rec) == T_LIST;
} /* 0 folders, 1 files */

/* The text after the last dot (the extension; "" for none). */
static const char *fo_ext(const char *name) {
    const char *dot = (const char *)0;
    for (; *name; ++name)
        if (*name == '.') dot = name + 1;
    return dot ? dot : "";
}

/* A CUE track (the stock rows' test @0x526848, on an audio file's record). */
static int fo_cue(int rec) {
    void *r = deque_at(fo_by->list, (unsigned)rec);
    return I(r, REC_TYPE) == T_FILE && (I(r, REC_CUE_START) > 0 || I(r, REC_CUE_END) > 0);
}
/* The name a record is ordered by: its own, or for a CUE track the image's file name (the path after its last '/'). */
static const char *fo_key(int rec) {
    const char *p, *base;
    if (!fo_cue(rec)) return fol_name(fo_by, rec);
    for (p = base = fol_url(fo_by, rec); *p; ++p)
        if (*p == '/') base = p + 1;
    return base;
}

static int fo_cmp(unsigned a, unsigned b) {
    int c, g = fo_group((int)a), rev = fo_by->eff_rev, eff = fo_by->eff;
    const char *na = fo_key((int)a), *nb = fo_key((int)b);
    if (g != fo_group((int)b)) return g - fo_group((int)b);
    if (eff == 1 && fo_by->mt && fo_by->mt[a] != fo_by->mt[b]) { /* Newest First; Oldest First reverses it */
        c = fo_by->mt[a] > fo_by->mt[b] ? -1 : 1;
        return rev ? -c : c;
    }
    if (eff == 2 && g && (c = cc_key_cmp(fo_ext(na), fo_ext(nb))) != 0) return rev ? -c : c;
    if ((c = cc_key_cmp(na, nb)) != 0) return eff == 0 && rev ? -c : c;
    if (g && fo_cue((int)a) && fo_cue((int)b) &&
        !strcmp(fol_url(fo_by, (int)a), fol_url(fo_by, (int)b))) { /* one image's tracks: the CUE's order */
        void *ra = deque_at(fo_by->list, a), *rb = deque_at(fo_by->list, b);
        if (I(ra, REC_CUE_START) != I(rb, REC_CUE_START)) return I(ra, REC_CUE_START) < I(rb, REC_CUE_START) ? -1 : 1;
    }
    return a < b ? -1 : a > b;
}

/* The modification time of a path (seconds; 0 when the statx call fails). */
static int fo_mtime(const char *path) {
    unsigned sx[64];
    return ft_statx(FO_AT_FDCWD, path, 0, FO_STATX_MTIME, sx) == 0 && (sx[0] & FO_STATX_MTIME) ? (int)sx[28] : 0;
}

/* The saved order, or Name when this level cannot show it: Date Modified needs one statx per entry, so a level of more than FO_STAT_MAX entries is shown by Name. */
static int fo_date_ok(const fo_level_t *l) { return l->nvis <= FO_STAT_MAX && !fol_m3u(); }

/* Sorts `vis` (the records shown) in the saved order and finds the first audio file in it. */
static void fo_order(fo_level_t *l) {
    unsigned i;
    l->eff = l->sort, l->eff_rev = l->rev;
    free(l->mt);
    l->mt = (int *)0;
    if (fol_root() || fol_m3u())
        l->eff = 0,
        l->eff_rev = 0; /* (the storages are three fixed rows; a playlist file's tracks play in the file's order) */
    else {
        if (l->eff == 1 && (!fo_date_ok(l) || !(l->mt = calloc(l->count, sizeof(int))))) l->eff = 0, l->eff_rev = 0;
        for (i = 0; l->mt && i < l->nvis; ++i) l->mt[l->vis[i]] = fo_mtime(fol_url(l, l->vis[i]));
        fo_by = l;
        if (l->nvis > 1) cc_heapsort((unsigned *)l->vis, l->nvis, fo_cmp);
    }
    for (i = 0, l->first_file = -1; i < l->nvis; ++i)
        if (fol_type(l, l->vis[i]) == T_FILE) {
            l->first_file = l->vis[i];
            break;
        }
}

void fol_free(fo_level_t *l) {
    free(l->vis);
    free(l->mt);
    l->vis = (int *)0, l->mt = (int *)0, l->list = l->first = (void *)0;
    l->count = l->nvis = 0, l->nfile = 0, l->first_file = -1;
}

int fol_index(fo_level_t *l) {
    void *list = *(void **)PDEQ_SHOWLIST;
    unsigned i;
    int ok = 1;
    fol_free(l);
    if (list) l->count = deque_size(list);
    if (l->count) {
        l->vis = calloc(l->count, sizeof(int));
        if (!l->vis) l->count = 0, ok = 0;
    }
    if (l->count) {
        l->list = list, l->first = deque_at(list, 0);
        for (i = 0; i < l->count; ++i) {
            void *rec = deque_at(list, i);
            if (*cc_str(rec, REC_NAME) == '.') continue; /* a dot name (a hidden folder or file) is not shown */
            l->vis[l->nvis++] = (int)i;
            if (I(rec, REC_TYPE) == T_FILE) ++l->nfile;
        }
    }
    fo_order(l);
    return ok;
}

void fol_sort_load(fo_level_t *l) {
    int c = set_read(FOLDERS_SORT_FILE, '0');
    l->sort = c >= '0' && c <= '2' ? c - '0' : c >= 'a' && c <= 'c' ? c - 'a' : 0;
    l->rev = c >= 'a' && c <= 'c';
}

int fol_sort_pick(fo_level_t *l, int k) {
    int rev = k == l->eff ? !l->eff_rev : 0; /* the ticked row reverses it */
    char text[3];
    if (k < 0 || k > 2 || fol_m3u()) return 0;
    text[0] = (char)((rev ? 'a' : '0') + k), text[1] = '\n', text[2] = 0;
    if (home_write_atomic(FOLDERS_SORT_FILE, text) != 0) return 0;
    l->sort = k, l->rev = rev;
    return 1;
}

/* The folder this level lists, for Pin Folder: the parent directory of the first record's url (every record of a level is a child of it; a CUE image's tracks carry the image's path, in the same folder). The stock path buffer
 * is not read. Copied to out and 1 when it can be pinned (pins_folder_ok); else out is "": the root, a playlist file's tracks, a level with no record, a storage's own listing. */
int fol_level_path(const fo_level_t *l, char *out, unsigned size) {
    const char *u, *cut;
    out[0] = 0;
    if (fol_root() || fol_m3u() || !l->list || !l->count) return 0;
    u = fol_url(l, 0), cut = strrchr(u, '/');
    if (!cut || cut == u || (unsigned)(cut - u) >= size) return 0;
    memcpy(out, u, (unsigned)(cut - u)), out[cut - u] = 0;
    if (pins_folder_ok(out)) return 1;
    out[0] = 0;
    return 0;
}

/* Pin Folder / Unpin Folder for the folder at path, by what the pins file says now. */
void fol_pin_toggle(const char *path) {
    if (pins_has_folder(path))
        pins_unpin_folder(path);
    else
        pins_pin_folder(path);
}

/* The rows the "..." card offers on this level: Select, Pin Folder / Unpin Folder (slot 8, where the level's folder can be pinned) and the three orders (Date Modified only where fo_date_ok); a playlist file's tracks have no order. */
unsigned fol_offers(const fo_level_t *l) {
    char path[PIN_PATH];
    unsigned m = VS_WITH_SELECT;
    if (!fol_m3u()) m |= 1u << 0 | 1u << 2 | (fo_date_ok(l) ? 1u << 1 : 0);
    if (fol_level_path(l, path, sizeof path)) m |= VS_WITH_ACT2;
    return m;
}

/* The queue loadSongList built (the folder's audio files in the stock order) put in the order shown: each record takes the place of the row with its path and CUE start (a binary search
 * over the rows by both: the tracks of a CUE image share the path); a file the page does not show (a dot name) goes last. Returns where `pick` is now, -1 with nothing changed when memory is short. In place: the records are exchanged by cycles. */
static int fo_start(int rec) { return I(deque_at(fo_by->list, (unsigned)rec), REC_CUE_START); }
static int fo_path_cmp(unsigned a, unsigned b) {
    int c = strcmp(fol_url(fo_by, fo_by->vis[a]), fol_url(fo_by, fo_by->vis[b]));
    if (!c && fo_start(fo_by->vis[a]) != fo_start(fo_by->vis[b]))
        c = fo_start(fo_by->vis[a]) < fo_start(fo_by->vis[b]) ? -1 : 1;
    return c ? c : a < b ? -1 : a > b;
}

static int fo_rank_cmp(unsigned a, unsigned b) {
    return fo_rk[a] != fo_rk[b] ? (fo_rk[a] < fo_rk[b] ? -1 : 1) : a < b ? -1 : a > b;
}

static int fo_reorder(void *queue, void *pick) {
    unsigned n = deque_size(queue), i, lo, hi;
    unsigned *byp = (unsigned *)calloc(fo_by->nvis + 1, sizeof(unsigned)),
             *ord = (unsigned *)calloc(n + 1, sizeof(unsigned));
    unsigned char *done = (unsigned char *)calloc(n + 1, 1);
    const char *want =
        cc_str(pick, REC_PATH); /* (the record may be one of the queue's: kept before the records move) */
    int want_start = I(pick, REC_CUE_START), ret = -1;
    fo_rk = (unsigned *)calloc(n + 1, sizeof(unsigned));
    if (!byp || !ord || !done || !fo_rk) goto out;
    for (i = 0; i < fo_by->nvis; ++i) byp[i] = i;
    cc_heapsort(byp, fo_by->nvis, fo_path_cmp);
    for (i = 0; i < n; ++i) {
        const char *path = cc_str(deque_at(queue, i), REC_PATH);
        int start = I(deque_at(queue, i), REC_CUE_START);
        lo = 0, hi = fo_by->nvis, fo_rk[i] = fo_by->nvis + i; /* (not shown: after the rows, in the stock order) */
        while (lo < hi) {
            unsigned mid = (lo + hi) / 2;
            int c = strcmp(fol_url(fo_by, fo_by->vis[byp[mid]]), path);
            if (!c && fo_start(fo_by->vis[byp[mid]]) != start) c = fo_start(fo_by->vis[byp[mid]]) < start ? -1 : 1;
            if (!c) {
                fo_rk[i] = byp[mid];
                break;
            }
            if (c < 0)
                lo = mid + 1;
            else
                hi = mid;
        }
        ord[i] = i;
    }
    cc_heapsort(ord, n, fo_rank_cmp); /* ord[k] = the queue record that goes to place k */
    for (i = 0; i < n; ++i) { /* the cycles of the permutation */
        unsigned j = i;
        char tmp[REC_SIZE];
        if (done[i]) continue;
        memcpy(tmp, deque_at(queue, i), REC_SIZE);
        for (;;) {
            unsigned src = ord[j];
            done[j] = 1;
            if (src == i) {
                memcpy(deque_at(queue, j), tmp, REC_SIZE);
                break;
            }
            memcpy(deque_at(queue, j), deque_at(queue, src), REC_SIZE);
            j = src;
        }
    }
    for (i = 0, ret = -1; i < n; ++i)
        if (!strcmp(cc_str(deque_at(queue, i), REC_PATH), want) && I(deque_at(queue, i), REC_CUE_START) == want_start) {
            ret = (int)i;
            break;
        }
out:
    free(byp);
    free(ord);
    free(done);
    free(fo_rk);
    fo_rk = (unsigned *)0;
    return ret;
}

int fol_play(const fo_level_t *l, int rec, int how, void (*open)(void *queue, int idx, int cls)) {
    fo_by = l;
    return so_play_with(FO_CLASS, l->list, rec, how, open, 0,
                        fol_m3u() ? (so_reorder_fn)0 : fo_reorder); /* the queue plays in the order shown */
}

int fol_random(const fo_level_t *l) {
    unsigned k, r;
    if (l->first_file < 0) return -1;
    k = pod_rand((unsigned)l->nfile);
    for (r = 0; r < l->nvis; ++r)
        if (fol_type(l, l->vis[r]) == T_FILE && !k--) return l->vis[r];
    return -1;
}

/* The record's glyph: the storage's (the CD Library, the Ripper folder of the card, has its disc), the folder's, the playlist file's or the audio file's. */
static int fo_glyph_of(const fo_level_t *l, int rec_i) {
    void *rec = deque_at(l->list, (unsigned)rec_i);
    int type = I(rec, REC_TYPE), i;
    static const char ripper[] = "/mnt/mmc/Ripper";
    const char *url = cc_str(rec, REC_PATH);
    if (type == T_SD) {
        for (i = 0; ripper[i] && url[i] == ripper[i]; ++i) {
        }
        return ripper[i] || url[i] ? FO_I_SD : FO_I_CD;
    }
    return type == T_OTG ? FO_I_USB : type == T_DIR ? FO_I_FOLDER : type == T_LIST ? FO_I_LIST : FO_I_FILE;
}
const char *fol_glyph(const fo_level_t *l, int rec) { return FO_ICON_NAME[fo_glyph_of(l, rec)]; }

/* Whether the record plays: an audio file by the stock row's question (class 1, its cue start, name and url), a folder by is_folderplaying(url). */
int fol_playing(const fo_level_t *l, int rec_i) {
    void *rec = deque_at(l->list, (unsigned)rec_i);
    int type = I(rec, REC_TYPE);
    if (type == T_FILE)
        return is_playing(FO_CLASS, I(rec, REC_CUE_START), (const char *)P(rec, REC_NAME),
                          (const char *)P(rec, REC_PATH));
    if (type == T_SD || type == T_OTG || type == T_DIR) return is_folderplaying((const char *)P(rec, REC_PATH));
    return 0;
}

/* Covers (stock's Folder cover switch): a file's cover is its album's, a folder's the album of the first library track under it. The library is asked one path at a time, one row a tick, for
 * the rows in view (never from a paint): `select * from songtable where fileurl=<path>` for a file, and for a folder the first path of the range <path>/ .. <path>0 (`order by fileurl
 * limit 1`: one record, a scan of the table with no sort and no list kept). The record lands in *tools_pdeq_directory (the Daily Mix's way) and is cleared at once; *pdeq_showlist, the
 * page's list, is not touched. The album's cover file comes from the cover map (cc_cmap_build: one getAllAlbum query, 8 bytes an album, made on the first lookup). Nothing is built or written. */
int fo_album_of(const char *path, int dir, char *out, unsigned n) {
    static const char file_head[] = "select * from songtable where fileurl='",
                      dir_head[] = "select * from songtable where fileurl>='";
    char sql[4 * FO_SQL_PATH + 96],
        *o = sql; /* a folder's query holds the path twice, and each apostrophe is doubled */
    const char *p;
    void *dq = (void *)0;
    unsigned len = 0;
    *out = 0;
    for (p = path; *p; ++p)
        if (p - path >= FO_SQL_PATH) return 0;
    if (!*path) return 0;
    memcpy(o, dir ? dir_head : file_head, dir ? sizeof dir_head - 1 : sizeof file_head - 1);
    o += dir ? sizeof dir_head - 1 : sizeof file_head - 1;
    for (p = path; *p; ++p) {
        if (*p == '\'') *o++ = '\'';
        *o++ = *p;
    }
    if (dir) {
        memcpy(o, "/' and fileurl<'", 16), o += 16;
        for (p = path; *p; ++p) {
            if (*p == '\'') *o++ = '\'';
            *o++ = *p;
        }
        memcpy(o, "0' order by fileurl limit 1", 28);
    } else
        memcpy(o, "' limit 1", 10);
    if (toolsQueryDbTable(STOCK_DB_PATH, sql, STOCK_SONG_ROW, 0) >= 0) dq = *(void **)PDEQ_TOOLS_TMP;
    if (dq && deque_size(dq)) {
        p = cc_str(deque_at(dq, 0), REC_ALBUM);
        while (p[len] && len < n - 1) out[len] = p[len], ++len;
        out[len] = 0;
    }
    if (dq) deque_clear(dq);
    return len != 0;
}

static struct {
    const fo_level_t *l;
    cc_cmap_t *cmap;
    unsigned *keys, *idx, m, dir_len, last_len;
    unsigned char *seen;
    int last_dir;
    char dir[FO_SQL_PATH + 1];
    char last_name[256];
} fo_cov __attribute__((section(".scratch")));

static int fo_eq(const char *a, const char *b, unsigned n) {
    unsigned k;
    for (k = 0; k < n; ++k)
        if (a[k] != b[k]) return 0;
    return 1;
}

static int fo_has_dir(const char *path, const char *dir, unsigned dlen) {
    return fo_eq(path, dir, dlen) && path[dlen] == '/';
}

static int fo_cov_cmp(unsigned a, unsigned b) {
    int ta = fol_type(fo_cov.l, (int)a) == T_DIR, tb = fol_type(fo_cov.l, (int)b) == T_DIR;
    const char *na = fol_url(fo_cov.l, (int)a) + fo_cov.dir_len + 1;
    const char *nb = fol_url(fo_cov.l, (int)b) + fo_cov.dir_len + 1;
    int c = strcmp(na, nb);
    if (c) return c;
    if (ta != tb) return ta - tb;
    return a < b ? -1 : a > b;
}

static int fo_cov_match(unsigned pos, const char *name, unsigned len, int is_dir) {
    int rec = (int)fo_cov.idx[pos];
    int td = fol_type(fo_cov.l, rec) == T_DIR;
    const char *s = fol_url(fo_cov.l, rec) + fo_cov.dir_len + 1;
    unsigned k = 0;
    while (k < len && s[k] && s[k] == name[k]) ++k;
    if (k < len) return (unsigned char)s[k] < (unsigned char)name[k] ? -1 : 1;
    if (s[len]) return 1;
    return td != is_dir ? (td < is_dir ? -1 : 1) : 0;
}

/* Rows arrive ordered by fileurl: the first row under each direct child matches fo_album_of's order-by-fileurl limit 1. */
static int fo_cov_row(void *arg, int argc, char **argv, char **names) {
    const char *url, *album, *rest;
    unsigned clen = 0, lo, hi, key;
    int is_dir;
    (void)arg, (void)names;
    if (argc < 2 || !argv[0]) return 0;
    url = argv[0], album = argv[1];
    if (!fo_has_dir(url, fo_cov.dir, fo_cov.dir_len)) return 0;
    rest = url + fo_cov.dir_len + 1;
    while (rest[clen] && rest[clen] != '/') ++clen;
    if (!clen) return 0;
    is_dir = rest[clen] == '/';
    if (clen == fo_cov.last_len && is_dir == fo_cov.last_dir && clen < sizeof fo_cov.last_name &&
        fo_eq(rest, fo_cov.last_name, clen))
        return 0;
    if (clen < sizeof fo_cov.last_name) {
        memcpy(fo_cov.last_name, rest, clen);
        fo_cov.last_len = clen;
        fo_cov.last_dir = is_dir;
    } else {
        fo_cov.last_len = 0;
    }
    lo = 0, hi = fo_cov.m;
    while (lo < hi) {
        unsigned mid = lo + (hi - lo) / 2;
        if (fo_cov_match(mid, rest, clen, is_dir) < 0)
            lo = mid + 1;
        else
            hi = mid;
    }
    if (lo >= fo_cov.m || fo_cov_match(lo, rest, clen, is_dir) != 0 || fo_cov.seen[lo]) return 0;
    key = album && *album ? cc_cmap_raw(fo_cov.cmap, album) : 0;
    while (lo < fo_cov.m && fo_cov_match(lo, rest, clen, is_dir) == 0) {
        fo_cov.seen[lo] = 1;
        fo_cov.keys[fo_cov.idx[lo]] = key;
        ++lo;
    }
    return 0;
}

int fol_dir_covers(const fo_level_t *l, cc_cmap_t *cmap, unsigned *keys) {
    static const char head[] = "select fileurl,album from songtable where fileurl>='";
    char sql[4 * FO_SQL_PATH + 128], *o = sql;
    const char *u = (const char *)0, *cut, *p;
    unsigned i, dlen, m = 0;
    int ok = 0;
    if (!l || !cmap || !keys || !l->list || !l->nvis || fol_root() || fol_m3u()) return 0;
    for (i = 0; i < l->nvis; ++i) {
        int t = fol_type(l, l->vis[i]);
        if (t == T_FILE || t == T_DIR) {
            u = fol_url(l, l->vis[i]);
            break;
        }
    }
    if (!u) return 1;
    cut = strrchr(u, '/');
    if (!cut || cut == u) return 0;
    dlen = (unsigned)(cut - u);
    if (dlen >= FO_SQL_PATH) return 0;
    memset(&fo_cov, 0, sizeof fo_cov);
    fo_cov.l = l, fo_cov.cmap = cmap, fo_cov.keys = keys, fo_cov.dir_len = dlen;
    memcpy(fo_cov.dir, u, dlen);
    fo_cov.dir[dlen] = 0;
    fo_cov.idx = calloc(l->nvis, sizeof(unsigned));
    fo_cov.seen = calloc(l->nvis, 1);
    if (!fo_cov.idx || !fo_cov.seen) goto out;
    for (i = 0; i < l->nvis; ++i) {
        int rec = l->vis[i], t = fol_type(l, rec);
        const char *path;
        if (t != T_FILE && t != T_DIR) continue;
        path = fol_url(l, rec);
        if (!fo_has_dir(path, fo_cov.dir, dlen) || !path[dlen + 1]) continue;
        fo_cov.idx[m++] = (unsigned)rec;
    }
    if (!m) {
        ok = 1;
        goto out;
    }
    fo_cov.m = m;
    if (m > 1) cc_heapsort(fo_cov.idx, m, fo_cov_cmp);
    memcpy(o, head, sizeof head - 1), o += sizeof head - 1;
    for (p = fo_cov.dir; *p; ++p) {
        if (*p == '\'') *o++ = '\'';
        *o++ = *p;
    }
    memcpy(o, "/' and fileurl<'", 16), o += 16;
    for (p = fo_cov.dir; *p; ++p) {
        if (*p == '\'') *o++ = '\'';
        *o++ = *p;
    }
    memcpy(o, "0' order by fileurl", 20);
    ok = toolsQueryDbTable(STOCK_DB_PATH, sql, (void *)fo_cov_row, 0) >= 0;
out:
    free(fo_cov.idx);
    free(fo_cov.seen);
    memset(&fo_cov, 0, sizeof fo_cov);
    return ok;
}

/* Levels: the stock functions on the stock state */
/* Into record rec (a folder, a storage, a playlist file): folder_enter says what happened; the stock messages for a card that is not there. -1 for a folder or a storage is
 * toolsLoadDirectory returning 0 (nothing in it to list; folder_enter strips the path again and leaves the layer and the shown list as they were; stock says "File Not Found"):
 * ours says what it is. A playlist file keeps the stock message. 1 when the level was entered; -1: the failed load emptied the folder deque 0xa08070 (batch_delete_file's class 1 source): the caller reads the level
 * again, as the stock page does when the message closes. */
int fol_enter(const fo_level_t *l, int rec, int off) {
    int type = fol_type(l, rec), r = folder_enter(rec, off);
    if (r == -2)
        pod_toast(TR("msg_nottf"));
    else if (r == -3)
        pod_toast(TR("msg_nototg"));
    else if (r == -1 && type == T_LIST)
        pod_toast(TR("msg_notfile"));
    else if (r == -1)
        pod_toast(TR("No music in this folder"));
    return r == 1 ? 1 : r == -1 ? -1 : 0;
}

/* Play, a queue in the order shown */

/* The stock confirm dialog (the folder handler's kind 1: a yes / no question): modal, Yes returns CONFIRM_YES. */
static int fo_ask(const char *text) {
    struct {
        int kind, ms;
        char text[MSGINFO_TEXT], text2[MSGINFO_TEXT];
    } info;
    unsigned i;
    memset(&info, 0, sizeof info);
    info.kind = 1;
    for (i = 0; text[i] && i < sizeof info.text - 1; ++i) info.text[i] = text[i];
    return pod_confirm_dialog(&info) == CONFIRM_YES;
}

/* Delete: the stock folder handler's sequence (@0x5340d0): nothing marked is a message; the confirm dialog (it says so
 * when a marked record is a folder, which stock removes with rm -rf); a playlist file's list cannot be removed from;
 * then batch_delete_file(1, the shown list, the selection, 0, 1) (the files too, as the stock page always does) and the
 * message. 1: the mode is to end and the level to be read again. */
int fol_delete(const fo_level_t *l, const unsigned char *bits, unsigned nsel) {
    int rec, dir = 0;
    if (!nsel) {
        pod_toast(TR("msg_delfilefailed"));
        return 0;
    }
    for (rec = 0; rec < (int)l->count; ++rec)
        if (bits[rec >> 3] >> (rec & 7) & 1 && fol_type(l, rec) == T_DIR) dir = 1;
    if (!fo_ask(TR(dir ? "Delete folder and everything in it?" : "msg_delfile"))) return 0;
    if (*(char *)FOLDER_M3U) {
        pod_toast(TR("msg_notsupportdel"));
        return 0;
    }
    if (!fol_valid(l) || !so_selection(l->count, bits)) return 1;
    batch_delete_file(FO_CLASS, l->list, *(void **)SEL_VEC, 0, 1);
    pod_toast(TR("msg_delfilesuccess"));
    return 1;
}

/* The long press sheets (docs/modules/folders.md "Long press"): an audio file's row opens the track sheet (patch/rowmenu.c rowmenu_open_src), a folder's the rows Play, Shuffle | Add to
 * Playlist | Play Next, Play After on the same widgets (rowmenu_open_rows). Play Next and Play After are left out while upnext_add would refuse (folder playback, a stream, Radio). A folder's rows act on its
 * direct audio files only, as stock's Add does. */

/* The direct audio files of the listing toolsLoadDirectory(url) just left in the tools deque (the names a page shows: no dot names) as a new deque of stSongInfo in the listing order, NULL when there are none, the folder
 * is not there or memory is short. *n is the files' count. The caller puts the stock state back (the listing replaced the tools deque, which holds the level's records for the stock Delete and Add). */
void *fol_listed_files(const char *url, unsigned *n) {
    void *d = (void *)0, *tmp;
    unsigned i;
    *n = 0;
    if (toolsLoadDirectory(url) > 0 && (tmp = *(void **)PDEQ_TOOLS_TMP)) {
        d = _create_deque("stSongInfo");
        if (d) {
            deque_init(d);
            for (i = 0; i < deque_size(tmp); ++i) {
                void *r = deque_at(tmp, i);
                if (I(r, REC_TYPE) == T_FILE && *cc_str(r, REC_NAME) != '.') _deque_push_back(d, r);
            }
            *n = deque_size(d);
            if (!*n) deque_destroy(d), d = (void *)0;
        }
    }
    return d;
}

/* The folder sheet's rows, the album sheet's layout: Play, Shuffle | Pin Folder / Unpin Folder, Add to Playlist | Play Next, Play After. */
int fol_dir_rows(const char *url, int no_next, rowmenu_row_t *rows) {
    int pin = pins_folder_ok(url), has = pin && pins_has_folder(url), n = 0;
    rows[n++] = (rowmenu_row_t){"Play", "rm_ic_pplay", RMA_PLAY};
    rows[n++] = (rowmenu_row_t){"Shuffle", "rm_ic_pshuffle", RMA_SHUFFLE};
    rows[n++] = (rowmenu_row_t)RM_GROUP;
    if (pin)
        rows[n++] = (rowmenu_row_t){has ? "Unpin Folder" : "Pin Folder", has ? "rm_ic_unpin" : "rm_ic_pin", RMA_PIN};
    rows[n++] = (rowmenu_row_t){"Add to Playlist", "rm_ic_add", RMA_ADD};
    if (!no_next) {
        rows[n++] = (rowmenu_row_t)RM_GROUP;
        rows[n++] = (rowmenu_row_t){"Play Next", "rm_ic_next", RMA_NEXT};
        rows[n++] = (rowmenu_row_t){"Play After", "rm_ic_after", RMA_AFTER};
    }
    return n;
}

/* The M1+ Music menu's Folders row. A window that will not open leaves the stock folder page, through the Home dispatcher. 0 once something is requested. */
int folders_open(int home) { return lvfolders_open((const char *)0) ? pod_home_open(home) : 0; }

/* Home pins of folders (patch/folders.h, patch/pins.c kind f, docs/modules/pins.md "Folder pins"): the page opened at a path, and the folder's direct audio files without the page. */
/* The length of `dir` when it is path or the folder path is in (a prefix that ends at a component), else 0. */
static unsigned fo_under(const char *path, const char *dir) {
    unsigned n = 0;
    while (dir[n] && path[n] == dir[n]) ++n;
    return !dir[n] && n && (!path[n] || path[n] == '/') ? n : 0;
}

/* 1 when the folder is positively not there: no card for a path on it, or open() says ENOENT / ENOTDIR (any other failure, EIO or a busy card, lets the walk find out). */
static int fo_gone(const char *path) {
    int fd, e;
    if (fo_under(path, "/mnt/mmc") && !so_card()) return 1;
    fd = open(path, O_RDONLY, 0);
    if (fd >= 0) {
        close(fd);
        return 0;
    }
    e = *__errno_location();
    return e == 2 || e == 20; /* ENOENT, ENOTDIR */
}

/* The record of the level (any, dot names too) that is a folder called name (len bytes, compared in place: any length a pinned path holds); -1 when there is none. */
static int fo_find_dir(const fo_level_t *l, const char *name, unsigned len) {
    unsigned i, k;
    if (!fol_valid(l)) return -1;
    for (i = 0; i < l->count; ++i) {
        const char *s = fol_name(l, (int)i);
        if (fol_type(l, (int)i) != T_DIR) continue;
        for (k = 0; k < len && s[k] == name[k]; ++k) {
        }
        if (k == len && !s[len]) return (int)i;
    }
    return -1;
}

/* Walks the stock state from the root to path: the storage whose url is the longest prefix of it, then each component as the folder record of that name in the level's list, each by `enter` (the stock enter, after
 * which `l` is indexed again). 1 when the end is reached. A storage or a folder that cannot be entered has said why (fol_enter's toast); a component the level lacks says "Not found". The page stays on the deepest level
 * reached. */
int fol_walk(const fo_level_t *l, const char *path, int (*enter)(int rec)) {
    unsigned i, best = 0;
    int rec = -1;
    const char *p;
    if (!fol_valid(l) || !fol_root()) return 0;
    for (i = 0; i < l->count; ++i) {
        unsigned n;
        if (fol_type(l, (int)i) != T_SD && fol_type(l, (int)i) != T_OTG) continue;
        n = fo_under(path, fol_url(l, (int)i));
        if (n > best) rec = (int)i, best = n;
    }
    if (rec < 0) {
        pod_toast(TR("Not found"));
        return 0;
    }
    p = path + best;
    if (!enter(rec)) return 0;
    while (*p == '/') {
        unsigned len = 0;
        ++p;
        while (p[len] && p[len] != '/') ++len;
        rec = fo_find_dir(l, p, len);
        if (rec < 0) {
            pod_toast(TR("Not found"));
            return 0;
        }
        if (!enter(rec)) return 0;
        p += len;
    }
    return 1;
}

int folders_open_pin(const char *path) { return fo_gone(path) ? -1 : lvfolders_open(path); }

void *folders_pin_files(const char *path, unsigned *n) {
    void *d = fol_listed_files(path, n);
    lvfolders_relisted(); /* (the page open, in front or not: the listing replaced the tools deque it reads) */
    /* Not open: the stock folder state is cleared (layer 0) and the tools deque is scratch every query refills; the listing touched nothing else, so there is nothing to restore */
    return d;
}

int folders_play_pin(const char *path, int shuffle) {
    if (folders_open_pin(path) < 0) return -1;
    lvfolders_play_pin(shuffle);
    return 0;
}
