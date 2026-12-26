/* M1+ Music Playlists: the stock playlists for the page and the picker drawn by patch/lvplaylists.c and patch/lvpick.c
 * (docs/modules/playlists.md): a playlist's covers and count, the orders, New Playlist, Import, Export and Delete.
 *
 * Copyright (c) 2026 Xin. MIT licence (see LICENSE).
 */
#include "selmode.h"
#include "offsets.inc"
#include "stock.h"
#include "home.h"
#include "scroll.h"
#include "covercache.h"
#include "common.h"
#include "grid.h"
#include "azlist.h"
#include "i18n.h"
#include "keyboard.h"
#include "picker.h"
#include "libsrc.h"
#include "songops.h"
#include "playlists.h"
#include "fnv.h"
#include "entries.h"
#include "rowmenu.h"
#include "pins.h"
#include "plmeta.h"
#include "palette.h"

#define HOME_PLAYLIST 14
#define PL_PICK_MS 400 /* a new playlist opens after its Done: the keyboard page's close is over */
#define PL_DB "/mnt/data/database.db"

/* A playlist just made on the page (not the picker): its page opens once the keyboard has gone (pl_new_later). */
static struct {
    int id;
    unsigned timer;
    char name[0x100];
    void *win; /* the page it was made on */
} pl_new __attribute__((section(".scratch")));
/* The page that asked for New Playlist (playlists_new). */
static struct {
    void *win;
    void (*changed)(void);
} pl_over __attribute__((section(".scratch")));

/* ---------------------------------------------------------------------------
 * The picker's glyphs
 */

/* The Favourites row's glyph: the star of the Favorites icon (the filled five-point star, outer radius 10.5 px), 4 x 4 samples a pixel into the alpha of a white bitmap
 * (the cross and the chevron are made the same way). Coordinates are eighths of a pixel; the unit vectors are thousandths. */
#define PL_STAR 24
void *playlists_star(void) {
    static const int ox[5] = {0, 951, 588, -588, -951}, oy[5] = {-1000, -309, 809, 809, -309};
    static const int ix[5] = {588, 951, 0, -951, -588}, iy[5] = {-809, 309, 1000, 309, -809};
    int vx[10], vy[10], x, y, i, j, k, n;
    unsigned *px;
    void *b = bitmap_create_ex(PL_STAR, PL_STAR, PL_STAR * 4, BITMAP_RGBA8888);
    if (!b) return b;
    px = (unsigned *)bitmap_lock_buffer_for_write(b);
    if (!px || bitmap_get_line_length(b) != PL_STAR * 4) {
        if (px) bitmap_unlock_buffer(b);
        bitmap_destroy(b);
        return (void *)0;
    }
    for (k = 0; k < 5; ++k) { /* centre (12, 12.5) px: a star's visual centre is a little below its circle's */
        vx[2 * k] = 96 + 84 * ox[k] / 1000, vy[2 * k] = 100 + 84 * oy[k] / 1000;
        vx[2 * k + 1] = 96 + 38 * ix[k] / 1000, vy[2 * k + 1] = 100 + 38 * iy[k] / 1000;
    }
    for (y = 0; y < PL_STAR; ++y)
        for (x = 0; x < PL_STAR; ++x) {
            for (n = 0, i = 0; i < 4; ++i)
                for (j = 0; j < 4; ++j) {
                    int sx = x * 8 + 2 * j + 1, sy = y * 8 + 2 * i + 1, in = 0;
                    for (k = 0; k < 10; ++k) { /* even-odd: the edges a ray to +x crosses */
                        int a = k, c = (k + 1) % 10;
                        if ((vy[a] > sy) != (vy[c] > sy) &&
                            ((sx - vx[a]) * (vy[c] - vy[a]) < (vx[c] - vx[a]) * (sy - vy[a])) == (vy[c] > vy[a]))
                            in ^= 1;
                    }
                    n += in;
                }
            px[y * PL_STAR + x] = (unsigned)(n * 255 / 16) << 24 | (pal_light() ? light_flip(0xffffffu) : 0xffffffu);
        }
    bitmap_unlock_buffer(b);
    return b;
}

/* Partial-selection circle (SG_MARK px, 4 x 4 supersampled): #8E8E93 filled disc (radius 11 px) with a centred 10 x 2 px black minus bar. */
void *playlists_partial(void) {
    int x, y, i, j, n, bar;
    unsigned *px;
    void *b = bitmap_create_ex(SG_MARK, SG_MARK, SG_MARK * 4, BITMAP_RGBA8888);
    if (!b) return b;
    px = (unsigned *)bitmap_lock_buffer_for_write(b);
    if (!px || bitmap_get_line_length(b) != SG_MARK * 4) {
        if (px) bitmap_unlock_buffer(b);
        bitmap_destroy(b);
        return (void *)0;
    }
    for (y = 0; y < SG_MARK; ++y)
        for (x = 0; x < SG_MARK; ++x) {
            for (n = 0, bar = 0, i = 0; i < 4; ++i)
                for (j = 0; j < 4; ++j) {
                    int dx = x * 8 + 2 * j + 1 - SG_MARK * 4;
                    int dy = y * 8 + 2 * i + 1 - SG_MARK * 4;
                    if (dx * dx + dy * dy <= 88 * 88) {
                        ++n;
                        if (dx >= -40 && dx <= 40 && dy >= -8 && dy <= 8) ++bar;
                    }
                }
            if (!n)
                px[y * SG_MARK + x] = 0;
            else {
                unsigned a = (unsigned)(n * 255 / 16);
                unsigned k = (unsigned)(n - bar);
                unsigned r = 0x8eu * k / (unsigned)n;
                unsigned g = 0x8eu * k / (unsigned)n;
                unsigned bl = 0x93u * k / (unsigned)n;
                px[y * SG_MARK + x] = a << 24 | bl << 16 | g << 8 | r;
                if (pal_light()) px[y * SG_MARK + x] = light_flip(px[y * SG_MARK + x]);
            }
        }
    bitmap_unlock_buffer(b);
    return b;
}

/* ---------------------------------------------------------------------------
 * Reading a playlist: its track count and the albums for its mosaic
 */

/* Reads playlist i's songs: how many, and from the first PL_SCAN the first four distinct albums that have a cover. The stock query leaves them
 * in *pdeq_showlist, which the next query replaces (the library lookup is therefore loaded first). */

/* The stock playlist id read: its song count and the cover keys of its mosaic; 1 when an album had a key but no cache file.
 * *list_out (may be NULL) gets the songs where the query answered. */
int playlists_scan(int id, void *albums, unsigned key[4], int *nk, int *songs, void **list_out) {
    int miss = 0, got;
    void *list;
    *(int *)(CLASSINFO + 4) = id;
    got = loadLocalClassList(CLASS_PLAYLIST_SONGS);
    list = *(void **)PDEQ_SHOWLIST;
    *songs = list ? (int)deque_size(list) : 0;
    *nk = grid_mosaic_keys(list, albums, key, &miss); /* patch/grid.c: shared with the Songs page's playlist header */
    if (list_out) *list_out = got > 0 ? list : (void *)0;
    return miss;
}

/* ---------------------------------------------------------------------------
 * The state and the orders
 */

/* The database's state: modification time (seconds, nanoseconds) and size of the file and of its WAL and journal (a write may land only in those). Every playlist's
 * songs are rows of that file, so an edit anywhere (the stock picker, our pages, the player's own writes) changes it. 0 when the file cannot be read (no signature:
 * nothing is kept). struct stat (MIPS o32): st_size at +0x30, st_mtime at +0x40, its nanoseconds at +0x44. */
static int pl_dbsig(unsigned sig[PL_SIG]) {
    static const char *const path[3] = {PL_DB, PL_DB "-wal", PL_DB "-journal"};
    unsigned st[40];
    int i;
    for (i = 0; i < 3; ++i) {
        memset(st, 0, sizeof st);
        if (__xstat(3, path[i], st) != 0)
            sig[3 * i] = sig[3 * i + 1] = sig[3 * i + 2] = 0xffffffffu;
        else
            sig[3 * i] = st[0x40 / 4], sig[3 * i + 1] = st[0x44 / 4], sig[3 * i + 2] = st[0x30 / 4];
        if (i == 0 && sig[0] == 0xffffffffu) return 0;
    }
    return 1;
}

/* PLAYLISTS_META_FILE's state, as pl_dbsig takes a file's: all ones when there is none. A date order that moved (a playlist was played, a song added) sorts again. */
static void pl_metasig(unsigned sig[3]) {
    unsigned st[40];
    memset(st, 0, sizeof st);
    if (__xstat(3, PLAYLISTS_META_FILE, st) != 0)
        sig[0] = sig[1] = sig[2] = 0xffffffffu;
    else
        sig[0] = st[0x40 / 4], sig[1] = st[0x44 / 4], sig[2] = st[0x30 / 4];
}

int playlists_sig(unsigned sig[PL_SIG]) { return pl_dbsig(sig); }
void playlists_metasig(unsigned sig[3]) { pl_metasig(sig); }

static int pl_same_str(const char *a, const char *b) {
    while (*a && *a == *b) ++a, ++b;
    return *a == *b;
}

/* What a source's playlist row carries besides its id and name (the cover, the song count, the length: the row's REC_META); "" for a stock row. */
static const char *pl_meta(const lib_src_t *src, void *rec) { return src ? cc_str(rec, REC_META) : ""; }

/* The freshly read list is the page's: as many rows, the same id, name and content in each (a rename, delete, add, reorder or a changed song count or cover changes one). */
static int pl_same_rows(const lib_src_t *src, void *old, unsigned oldn, void *fresh, unsigned n) {
    unsigned i;
    if (!old || !fresh || oldn != n) return 0;
    for (i = 0; i < n; ++i) {
        void *a = deque_at(old, i), *b = deque_at(fresh, i);
        if (src ? !pl_same_str(src->rec_id(src, a), src->rec_id(src, b)) : I(a, REC_DISC) != I(b, REC_DISC)) return 0;
        if (!pl_same_str(cc_str(a, REC_TITLE), cc_str(b, REC_TITLE))) return 0;
        if (!pl_same_str(pl_meta(src, a), pl_meta(src, b))) return 0;
    }
    return 1;
}

int playlists_same(void *old, void *fresh, unsigned n) {
    return old && pl_same_rows((const lib_src_t *)0, old, deque_size(old), fresh, n);
}

/* The order (the card's rows): pl.ord[k] = the stock playlist shown at position k. Title compares names as the Artist order does (cc_name_keys / cc_key_cmp: digit runs by value, ASCII case
 * folded, a CJK name by its pinyin initials; ties keep the stock order); Z-A is the whole order reversed. A date order puts the newest first (Oldest First reversed) by the time patch/plmeta.c keeps
 * for the playlist (stock id and name); ties go by Title A-Z. A playlist with no such time: Last Played puts it after all the others in both directions; Date Added and Updated rank it by a key of the
 * stock table (pl_keys) below every stamped playlist, so Oldest First is the exact reverse of Newest First. A source's playlists are Title only.
 * The stock list is never reordered. No memory: NULL (the stock order). */
static const char **pl_key __attribute__((section(".scratch")));
static unsigned *pl_when
    __attribute__((section(".scratch"))); /* the time of each stock playlist for the date order, 0 = none */
static unsigned *pl_fb __attribute__((
    section(".scratch"))); /* its key from the stock table when it has no time (Date Added, Updated); NULL: none read */
static unsigned *pl_kmin __attribute__((section(
    ".scratch"))); /* pl_keys' answer by stock row: the lowest and the highest row id of the playlist's songs, 0 = none (an empty playlist) */
static unsigned *pl_kmax __attribute__((section(".scratch")));
static void *pl_kpls __attribute__((section(".scratch"))); /* the list pl_keys is reading for */
static unsigned pl_kn __attribute__((section(".scratch"))); /* how many stock rows they are for */
static unsigned pl_kat __attribute__((
    section(".scratch"))); /* the stock row after the last answer's: both come in id order, so the next one is there */

static int pl_desc __attribute__((section(".scratch"))); /* playlists_order's direction, for pl_cmp */

static int pl_cmp(unsigned a, unsigned b) {
    int d, rev = pl_desc;
    if (pl_when) {
        unsigned ta = pl_when[a], tb = pl_when[b];
        if (pl_fb && (!ta || !tb)) {
            if (ta || tb) return (ta != 0) != rev ? -1 : 1; /* a stamp is newer than a key */
            if (pl_fb[a] != pl_fb[b]) return (pl_fb[a] > pl_fb[b]) != rev ? -1 : 1;
        } else if (ta != tb) {
            if (!ta || !tb) return ta ? -1 : 1;
            return (ta > tb) != rev ? -1 : 1;
        }
    }
    d = cc_key_cmp(pl_key[a], pl_key[b]);
    return d ? d : a < b ? -1 : a > b;
}

static const char *pl_ntext(const void *ctx, unsigned i) { return cc_str(deque_at((void *)ctx, i), REC_TITLE); }

/* One row of pl_keys' query: cd_num, min(id), max(id) as text. A row of another shape, or of a playlist the list does not have, is skipped. */
static unsigned pl_num(const char *s) {
    unsigned v = 0;
    if (!s || !*s) return ~0u;
    for (; *s; ++s) {
        if (*s < '0' || *s > '9' || v > 0x0ccccccc) return ~0u;
        v = v * 10 + (unsigned)(*s - '0');
    }
    return v;
}
static int pl_key_row(void *arg, int n, char **v, char **names) {
    unsigned id, lo, hi, i;
    (void)arg, (void)names;
    if (n != 3 || !pl_kmin || !pl_kmax) return 0;
    id = pl_num(v[0]), lo = pl_num(v[1]), hi = pl_num(v[2]);
    if (id == ~0u || lo == ~0u || hi == ~0u) return 0;
    for (i = 0; i < pl_kn; ++i) {
        unsigned at = (pl_kat + i) % pl_kn;
        if ((unsigned)I(deque_at(pl_kpls, at), REC_DISC) != id) continue;
        pl_kmin[at] = lo, pl_kmax[at] = hi, pl_kat = at + 1;
        break;
    }
    return 0;
}

/* The lowest and the highest row id of every playlist's songs, in ONE read-only statement through the hooked toolsQueryDbTable (our row callback, no argument; it clears *tools_pdeq_directory and
 * touches no list; the Library filter passes a statement that does not read songtable). Rows of a playlist are numbered upward through the table (a new song takes the highest id + 1), so these order
 * the playlists that have no time: Date Added by the lowest, Updated by the highest, an empty one by its own id. 0 when the query failed or there is no memory (the keys stay unread). */
static int pl_keys(void *pls, unsigned n) {
    free(pl_kmin);
    pl_kmin = calloc(2 * n, sizeof *pl_kmin);
    pl_kmax = pl_kmin ? pl_kmin + n : (unsigned *)0;
    pl_kpls = pls, pl_kn = n, pl_kat = 0;
    if (!pl_kmin) return 0;
    if (toolsQueryDbTable(STOCK_DB_PATH, "select cd_num,min(id),max(id) from playlist where id<>cd_num group by cd_num",
                          (void *)pl_key_row, 0) >= 0) {
        pl_kpls = (void *)0;
        return 1;
    }
    pl_kpls = (void *)0;
    free(pl_kmin);
    pl_kmin = pl_kmax = (unsigned *)0;
    return 0;
}

/* The order of the n playlists of pls (sort 0..3, rev the other direction): the stock row at each position, the caller's to free; NULL: the stock order. *unplayed: Last Played, and no playlist
 * had been played. */
unsigned *playlists_order(void *pls, unsigned n, int sort, int rev, int *unplayed) {
    unsigned *ord, i;
    int title_rev = !sort && rev;
    *unplayed = 0;
    if (n == 1 && pls &&
        sort == PLM_PLAYED) { /* (one playlist: nothing to order, but the card still says it was never played) */
        plm_read();
        *unplayed = !plm_get(I(deque_at(pls, 0), REC_DISC), cc_str(deque_at(pls, 0), REC_TITLE), sort);
    }
    if (n < 2 || !pls) return (unsigned *)0;
    pl_desc = rev != 0;
    ord = calloc(n, sizeof *ord);
    pl_key = ord ? cc_name_keys(n, pl_ntext, pls) : (const char **)0;
    pl_when = sort && pl_key ? calloc(n, sizeof *pl_when) : (unsigned *)0;
    pl_fb = (unsigned *)0;
    if (sort && !pl_when) sort = 0; /* no memory for the times: Title */
    if (!ord || !pl_key) {
        free(ord);
        ord = (unsigned *)0;
    } else {
        if (sort) {
            unsigned any = 0, miss = 0;
            plm_read();
            for (i = 0; i < n; ++i)
                any |= pl_when[i] = plm_get(I(deque_at(pls, i), REC_DISC), cc_str(deque_at(pls, i), REC_TITLE), sort),
                       miss |= !pl_when[i];
            *unplayed = sort == PLM_PLAYED && !any;
            if (sort != PLM_PLAYED && miss && pl_keys(pls, n))
                pl_fb /* (every playlist stamped: no query) */ = calloc(n, sizeof *pl_fb);
            for (i = 0; pl_fb && i < n; ++i) {
                unsigned id = (unsigned)I(deque_at(pls, i), REC_DISC);
                pl_fb[i] = !pl_kmax[i] ? id : sort == PLM_ADDED ? pl_kmin[i] : pl_kmax[i];
            }
        }
        for (i = 0; i < n; ++i) ord[i] = i;
        cc_heapsort(ord, n, pl_cmp);
        for (i = 0; title_rev && i < n / 2; ++i) {
            unsigned t = ord[i];
            ord[i] = ord[n - 1 - i], ord[n - 1 - i] = t;
        }
    }
    free(pl_when);
    free(pl_fb);
    free(pl_kmin);
    pl_when = pl_fb = pl_kmin = pl_kmax = (unsigned *)0;
    free((void *)pl_key);
    pl_key = (const char **)0;
    return ord;
}

/* The saved order (PLAYLISTS_SORT_FILE: '0'..'3', 'a'..'d' for the other direction). */
int playlists_sort_read(int *rev) {
    int c = set_read(PLAYLISTS_SORT_FILE, '0');
    *rev = c >= 'a' && c <= 'd';
    return c >= '0' && c <= '3' ? c - '0' : c >= 'a' && c <= 'd' ? c - 'a' : 0;
}

int playlists_sort_write(int sort, int rev) {
    char text[3];
    text[0] = (char)((rev ? 'a' : '0') + sort), text[1] = '\n', text[2] = 0;
    return home_write_atomic(PLAYLISTS_SORT_FILE, text);
}

/* The stock playlists, the caller's own copy; NULL with none. */
void *playlists_stock_list(void) {
    void *list, *copy = (void *)0;
    if (loadLocalClassList(CLASS_PLAYLISTS) > 0) {
        list = *(void **)PDEQ_PLAYLIST;
        if (list && deque_size(list)) copy = cc_copy_list(list);
    }
    picker_restore();
    return copy;
}

static void pl_new_later(void *win, int id, const char *name);

/* Our Songs page on the playlist, else the stock songs page as the stock Playlists page opens it. */
void playlists_open_songs(int id, const char *name) {
    if (songs_open_playlist(id, name) != -1) return;
    snprintf((char *)NAV_TITLE, 0x200, "%s", name);
    *(int *)(CLASSINFO + 4) = id;
    navigator_to_with_context("allmusic_page", (const void *)CLASS_PLAYLIST_SONGS);
}

/* ---------------------------------------------------------------------------
 * New Playlist, Import, Export, Delete Playlists: the stock code
 */

/* One-line playlist toast: non-blocking LVGL glass pill on LVGL pages, stock msginfo_dialog fallback elsewhere. */
static void pl_toast(const char *text) { pod_toast_ms(text, MSGINFO_MS); }

/* The id of a new playlist (payload hook 54, the pod_plid_site stub in createPlayListItem @0x4ef430): stock takes `low`, the lowest free id, and is full at 100 playlists. Here an id
 * below PL_STOCK_IDS is stock's answer; when those are all taken it is the highest id of the table + 1 (songs are numbered the same way from PL_STOCK_IDS + 1, so none has it). A playlist
 * is told from a song by cd_num = id, not by the number (tools/plrows.py). -1, stock's "full": PL_MAX playlists, or a highest id that cannot be right (the statement failed). */
int pl_new_id(int low, int count) {
    int mx;
    if (count >= PL_MAX) return -1;
    if (low < PL_STOCK_IDS) return low;
    mx = getPlayListMaxId();
    return mx >= PL_STOCK_IDS - 1 && mx < 0x7fffffff ? mx + 1 : -1;
}

/* Done on our keyboard (patch/keyboard.c; not modal: it calls this after the keyboard page was told to close, the name trimmed, 1 to 63 bytes): the
 * stock create handler's tail (@0x5404e4): the stock list is read first, createPlayListItem adds the playlist to the database (-1 full, -2 exists),
 * the stock message box for those two, and this page, which is in front again (or about to be: the other order only reads twice), reads its list again. */
int playlists_make(const char *name) {
    int r;
    loadLocalClassList(CLASS_PLAYLISTS);
    r = createPlayListItem(*(void **)PDEQ_PLAYLIST, name);
    picker_restore();
    if (r >= 0) plm_added(r, name); /* its Date Added (a failed write only leaves it without one) */
    if (r == -1)
        pl_toast(TR("msg_playlistfull"));
    else if (r == -2)
        pl_toast(TR("msg_playlistexist"));
    return r;
}

/* What stock Import reads (importPlayList @0x4efa5c through toolsGetDirectoryM3u8 @0x5ed5e0): the regular files (d_type 8) of this folder ending .m3u8 or .m3u, any case, in readdir
 * order. Each is made a playlist by createPlayListItem @0x4ef370, named after the file without its last extension cut to PL_IMPORT_NAME bytes (snprintf into 0x40; an empty one is
 * "Playlist<its id>"), at the id pl_new_id gives. Before that checkPlayListByName @0x4ef9ac deletes, with its songs, the playlist whose name is the whole uncut one: so a file whose name
 * is longer is never a replacement, each Import makes another playlist of the cut name. createPlayListItem returns -1 only at PL_MAX playlists (pl_new_id): Import stops there, returning 1. */
#define PL_IMPORT_DIR "/mnt/mmc/_explaylist_data"
#define PL_DT_REG 8
#define PL_IMPORT_NAME 63

/* name is the text from fn up to (not including) end. */
static int pl_same_span(const char *name, const char *fn, const char *end) {
    while (fn < end && *name == *fn) ++name, ++fn;
    return fn == end && !*name;
}

/* Whether the first n playlists of list have one with this id and this name. */
static int pl_has_pair(void *list, unsigned n, int id, const char *name) {
    unsigned i;
    for (i = 0; i < n; ++i)
        if (I(deque_at(list, i), REC_DISC) == id && pl_same_str(cc_str(deque_at(list, i), REC_TITLE), name)) return 1;
    return 0;
}

/* Takes for a file the first playlist Import made that is not taken yet and has the name stock gave it: fn up to end, or for an empty one (fn == end) "Playlist<its id>". */
static int pl_take_made(void *list, unsigned m, const unsigned char *made, unsigned char *used, const char *fn,
                        const char *end) {
    char gen[20]; /* ("Playlist2147483647") */
    unsigned i;
    for (i = 0; i < m; ++i) {
        const char *nm = cc_str(deque_at(list, i), REC_TITLE);
        if (!made[i] || used[i]) continue;
        if (fn == end) snprintf(gen, sizeof gen, "Playlist%d", I(deque_at(list, i), REC_DISC));
        if (fn == end ? pl_same_str(nm, gen) : pl_same_span(nm, fn, end)) return used[i] = 1, (int)i;
    }
    return -1;
}

/* After importPlayList ran: the stock list read again against this page's copy, read before (nothing else changes the list in between). A playlist (id, name) the copy did not have is
 * one Import made: new (its Date Added), or the replacement of the copy's playlist of that name that is gone (its times move to the new id). One the copy had is as it was, unless
 * its file was imported and stock made it again under the same id (Updated). One write.
 * *files is how many files the folder has for Import and *done how many of them stock took before it stopped. 1 when the list is full now.
 * A replaced playlist's cover and Home pin go to its new id too. Not inlined: its arrays (PL_MAX) are 10 KB of stack. */
static __attribute__((noinline)) int pl_stamp_imported(void *before, int *done, int *files) {
    void *list, *d;
    char *ent;
    int id[PL_MAX], was[PL_MAX], from[PL_MAX];
    const char *name[PL_MAX];
    unsigned char made[PL_MAX], used[PL_MAX], hit[PL_MAX], took[PL_MAX];
    unsigned i, j, n = 0, m, old = before ? deque_size(before) : 0;
    int k, stop = 0, full;
    *done = *files = 0;
    if (loadLocalClassList(CLASS_PLAYLISTS) < 0) return 0;
    list = *(void **)PDEQ_PLAYLIST;
    m = list ? deque_size(list) : 0;
    full = m >= PL_MAX;
    if (m > PL_MAX) m = PL_MAX;
    if (old > PL_MAX) old = PL_MAX;
    memset(used, 0, sizeof used), memset(hit, 0, sizeof hit), memset(took, 0, sizeof took);
    for (i = 0; i < m; ++i) from[i] = -1;
    for (i = 0; i < m; ++i)
        made[i] = !pl_has_pair(before, old, I(deque_at(list, i), REC_DISC), cc_str(deque_at(list, i), REC_TITLE));
    /* The folder once, in stock's order, each file taking what stock did with it, to find where stock stopped and which playlists it made again under their own id. Every file stock
     * reached has its playlist now (made empty when its songs are not found); the first that has none is where it stopped (PL_MAX playlists): it and the files after it were not
     * imported. A cut or empty name is never a replacement: its file takes one playlist Import made. A whole name takes the copy's playlist of that name that is gone (deleted, made
     * again under another id: one playlist Import made), else one still there (made again under its own id: Updated), else one playlist Import made. */
    if ((d = opendir(PL_IMPORT_DIR)) != (void *)0) {
        while ((ent = readdir(d)) != (char *)0) {
            const char *fn = ent + 11, *dot = strrchr(fn, '.'); /* (struct dirent: d_type at 10, d_name at 11) */
            if ((unsigned char)ent[10] != PL_DT_REG || !dot || (strcasecmp(dot, ".m3u8") && strcasecmp(dot, ".m3u")))
                continue;
            ++*files;
            if (stop) continue; /* (only counted) */
            if (dot == fn || dot - fn > PL_IMPORT_NAME) {
                stop = pl_take_made(list, m, made, used, fn, dot == fn ? fn : fn + PL_IMPORT_NAME) < 0;
                *done += !stop;
                continue;
            }
            for (i = 0; i < m && !pl_same_span(cc_str(deque_at(list, i), REC_TITLE), fn, dot); ++i) {
            }
            stop = i == m;
            *done += !stop;
            if (stop) continue;
            for (j = 0; j < old; ++j) {
                void *o = deque_at(before, j);
                if (!took[j] && pl_same_span(cc_str(o, REC_TITLE), fn, dot) &&
                    !pl_has_pair(list, m, I(o, REC_DISC), cc_str(o, REC_TITLE)))
                    break;
            }
            if (j < old) { /* the copy's playlist of this name is gone: the playlist this file made replaces it */
                took[j] = 1;
                if ((k = pl_take_made(list, m, made, used, fn, dot)) >= 0) from[k] = I(deque_at(before, j), REC_DISC);
                continue;
            }
            for (i = 0; i < m && (made[i] || hit[i] || !pl_same_span(cc_str(deque_at(list, i), REC_TITLE), fn, dot));
                 ++i) {
            }
            if (i < m)
                hit[i] = 1;
            else
                pl_take_made(list, m, made, used, fn, dot);
        }
        closedir(d);
    }
    for (i = 0; i < m; ++i) {
        void *r = deque_at(list, i);
        const char *nm = cc_str(r, REC_TITLE);
        int w = -1;
        if (!made[i] && !hit[i]) continue; /* there before and not imported: as it was */
        if (hit[i])
            w = I(r, REC_DISC);
        else if (from[i] >= 0)
            w = from[i]; /* the playlist its file replaced */
        else
            for (j = 0; j < old && w < 0; ++j) { /* (a file the folder walk did not see) */
                void *o = deque_at(before, j);
                if (took[j] || !pl_same_str(cc_str(o, REC_TITLE), nm) || pl_has_pair(list, m, I(o, REC_DISC), nm))
                    continue;
                took[j] = 1,
                w = I(o, REC_DISC); /* the copy's playlist of this name, gone and not taken by a file: replaced */
            }
        id[n] = I(r, REC_DISC), name[n] = nm, was[n++] = w;
    }
    plm_imported(n, id, name, was);
    for (i = 0; i < n; ++i) /* (in id order: an id that one of them gives up is free before the next one takes it) */
        if (was[i] >= 0 && was[i] != id[i]) {
            plc_move(was[i], name[i], id[i]);
            pins_move_playlist(was[i], name[i], id[i]);
        }
    return full;
}

/* The new playlist's own page (empty: its Add Songs row, patch/songs.c), as a tap on its row opens it; PL_PICK_MS after the keyboard's Done, .
 * Nothing when the Playlists page is not the front window by then. */
static int pl_new_fire(const void *unused) {
    (void)unused;
    pl_new.timer = 0;
    if (m1_is_top(pl_new.win)) songs_open_playlist(pl_new.id, pl_new.name);
    return RET_OK;
}

static void pl_new_later(void *win, int id, const char *name) {
    if (pl_new.timer) return;
    pl_new.win = win, pl_new.id = id;
    snprintf(pl_new.name, sizeof pl_new.name, "%s", name);
    pl_new.timer = timer_add(pl_new_fire, (void *)0, PL_PICK_MS);
}

static void pl_keyboard(kb_done_fn done) {
    lvkb_prompt_open(TR("playlist_create"), TR("msg_newplaylists"), (const char *)0, TR("Done"), KB_MAX, done);
}

static void pl_named_over(const char *name) {
    int r = playlists_make(name);
    if (pl_over.changed) pl_over.changed();
    if (r >= 0 && pl_over.win) pl_new_later(pl_over.win, r, name);
}

/* New Playlist for another page: changed() after Done (the list may be another), then the new playlist's page opens over
 * win. playlists_over_end: that page is going. */
void playlists_new(void *win, void (*changed)(void)) {
    pl_over.win = win, pl_over.changed = changed;
    pl_keyboard(pl_named_over);
}

void playlists_over_end(void) {
    if (pl_over.win && pl_new.win == pl_over.win) m1_timer_stop(&pl_new.timer);
    pl_over.win = (void *)0;
    pl_over.changed = 0;
}

/* The stock confirm dialog of the stock delete handler (@0x53f878: kind 1, the text at +8, msg_delplaylist): modal; 0xa (CONFIRM_YES) is Yes, anything else ends it (@0x53f8c0). */
static int pl_ask(const char *text) {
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

/* Import: the stock row's handler (@0x53fadc) run here, so the page knows the answer: the stock confirm (msg_importplaylist; Yes 0xa), importPlayList, then its message box (-2
 * msg_nottf, -6 msg_notplaylist, else msg_importsuccess, or how many of the files it took when it stopped before the last). No, or nothing imported, stamps nothing. */
void playlists_import(void *before) { /* before: the caller's copy of the stock list */
    int r, done = 0, files = 0, full = 0;
    char msg[160];
    if (!pl_ask(TR("msg_importplaylist"))) return;
    r = importPlayList();
    if (r != -2 && r != -6) full = pl_stamp_imported(before, &done, &files);
    if (done < files) {
        if (full)
            snprintf(msg, sizeof msg, TR("Imported %d of %d playlists (limit %d)"), done, files, PL_MAX);
        else
            snprintf(msg, sizeof msg, TR("Imported %d of %d playlists"), done, files);
        pl_toast(msg);
        return;
    }
    pl_toast(TR(r == -2 ? "msg_nottf" : r == -6 ? "msg_notplaylist" : "msg_importsuccess"));
}

void playlists_export(void) {
    *(int *)NAVIGATION_STATUS = 0; /* the stock pages' normal (not multi-select) mode: export all */
    stock_playlist_export((void *)0, (void *)0);
}

/* The marked stock positions into the stock selection: a vector of ints as long as *pdeq_playlist, 1 for each selected row. The stock list is read first (another page's
 * query may have replaced it) and must be what the page shows (`shown`: as many playlists, the same ids in the same order): else nothing is selected. */
static int pl_stock_selection(void *shown, const unsigned char *slots) {
    void *list;
    unsigned i, n;
    if (loadLocalClassList(CLASS_PLAYLISTS) <= 0 || !*(void **)SEL_VEC) return 0;
    list = *(void **)PDEQ_PLAYLIST;
    n = list ? deque_size(list) : 0;
    if (!n || !shown || n != deque_size(shown) || n > PL_MAX) return 0;
    for (i = 0; i < n; ++i)
        if (I(deque_at(list, i), REC_DISC) != I(deque_at(shown, i), REC_DISC))
            return 0; /* (stock positions: the page may show them in the name order) */
    select_recordinit((int)n);
    for (i = 0; i < n; ++i)
        if (slots[i >> 3] >> (i & 7) & 1) set_selectindex((int)i);
    return 1;
}

/* The selected playlists the stock delete took out: their chosen covers and their times go (a playlist the stock list still
 * has stays). */
static void pl_forget_deleted(void *shown, const unsigned char *slots) {
    int id[PL_MAX];
    const char *name[PL_MAX];
    void *list;
    unsigned i, j, n, old = deque_size(shown), gone = 0;
    if (loadLocalClassList(CLASS_PLAYLISTS) < 0) return;
    list = *(void **)PDEQ_PLAYLIST;
    n = list ? deque_size(list) : 0;
    for (i = 0; i < old && gone < PL_MAX; ++i) {
        void *rec = deque_at(shown, i);
        if (!(slots[i >> 3] >> (i & 7) & 1)) continue;
        for (j = 0; j < n && I(deque_at(list, j), REC_DISC) != I(rec, REC_DISC); ++j) {
        }
        if (j < n) continue;
        id[gone] = I(rec, REC_DISC), name[gone] = cc_str(rec, REC_TITLE);
        plc_forget(id[gone], name[gone]);
        ++gone;
    }
    plm_forget_many(gone, id, name);
}
/* Delete: the stock handler's sequence (@0x53f7cc): nothing selected is the message msg_delplaylistfailed; the confirm dialog (msg_delplaylist; Yes 0xa); then
 * batch_delete_file(0xf00b, *pdeq_playlist, the selection, 0, 0), which runs deletePlaylist and deleteAllMusicByPlaylist for each selected row; the message
 * msg_delplaylistsuccess. The stock page rebuilds its list afterwards: the page reads it again. */
/* Delete Playlists, both pages': the stock handler's sequence on the marked positions of `shown`, after its confirm.
 * 1: the list is to be read again. */
int playlists_delete(void *shown, const unsigned char *slots, unsigned nsel) {
    if (!nsel) {
        pl_toast(TR("msg_delplaylistfailed"));
        return 0;
    }
    if (!pl_ask(TR("msg_delplaylist"))) return 0;
    if (pl_stock_selection(shown, slots)) {
        batch_delete_file(CLASS_PLAYLISTS, *(void **)PDEQ_PLAYLIST, *(void **)SEL_VEC, 0, 0);
        pl_forget_deleted(shown, slots);
        pl_toast(TR("msg_delplaylistsuccess"));
    }
    return 1;
}

/* ---------------------------------------------------------------------------
 * The openers
 */
int playlists_use_grid(void) { return set_read(PLAYLISTS_FILE, '1') != '0'; }

/* The M1+ Music menu's Playlists row. A window that will not open leaves the stock Playlists page, through the Home dispatcher. 0 once something is requested. */
int playlists_open(void) { return lvplaylists_open() ? pod_home_open(HOME_PLAYLIST) : 0; }

/* The page over a library source; NULL or &lib_stock is the stock playlists. */
int playlists_open_src(const lib_src_t *src) {
    return src && src != &lib_stock ? lvplaylists_open_src(src) : playlists_open();
}

int playlists_pick(void) { return lvpick_open(); }
