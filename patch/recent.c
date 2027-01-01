/* M1+ Music Recently Played: the albums played last, recorded by the payload, and a shelf of their covers at the foot of the Home instance
 * of the menu (docs/modules/recent.md): the Albums grid's cells (patch/grid.c) for the six albums the file keeps, 2 x 1..3.
 *
 * No stock function is hooked. LVGL Home (patch/lvhome.c, patch/lvgl/lvhom.c) draws the shelf from recent_home and recent_home_pic; everything here
 * runs from the Home window's events and one page-scoped timer, started by recent_start.
 *
 * Recording. recent_note(track) is called by the places that already see the playing track on a timer: the mini player bar's tick
 * (patch/minibar.c, the Home menu in front) and Now Playing's tick (patch/nowplaying.c). The album's IDENTITY is its title, ASCII case
 * folded (rc_id: the stock list groups albums by title alone), compared with the most recent one held in RAM first: nothing is read or
 * written while it is the same. An empty album tag is not recorded. A new album goes to the front of RECENT_FILE, an album already in
 * it moves there, at most RC_MAX are kept, and the file (on the card, m1_card_write) is written only then, from a fresh read of it (a card swap never carries a list over). The file (tools/pod_recent.py is the
 * model the tests compare with), strictly validated when read (anything else is an empty list):
 *     M1R2\n
 *     <id 8 hex>\t<cover key 8 hex>\t<0|1>\t<album>\t<artist>\t<path>\n      (one line per album, the most recent first)
 * The cover key is the Cover Flow cache key of the album ROW (rc_resolve loads the stock album list: only from the menu's to-foreground at
 * least RC_RESOLVE_MS after the menu opened, one entry each); until then the playing track's.
 *
 * The shelf shows when the list holds an album and the Settings > Home Screen switch (SHELF_FILE) is on.
 *   cells    cell i shows entry i, a GRID_COVER px cover with GRID_R px rounded corners in the bitmap's own alpha, a shared placeholder.
 *   decode   ONE cover per RC_TICK_MS tick on the page's timer, the first RC_FIRST_MS after the menu opened; paint never decodes.
 *   refresh  EVT_WINDOW_TO_FG reads the file and the switch again and redoes only the tiles whose album changed (a tile that moved to another
 *            cell keeps its cover); the mini bar's tick calls recent_refresh when it recorded a new album under a menu in front.
 *   open     the stock album list is loaded and copied (cc_albums), the row found by the cover key, else the title, else the
 *            recorded track path, and opened through the Albums grid's sequence (cc_open_album). Not found: nothing happens.
 */
#include "offsets.inc"
#include "stock.h"
#include "home.h"
#include "covercache.h"
#include "common.h"
#include "grid.h"
#include "podcasts.h"
#include "fnv.h"
#include "scrobble.h"
#include "rowmenu.h"
#include "pins.h"
#include "lvhome.h"
#include "i18n.h"

#if SH_TILES != GRID_COLS * SH_ROWS || SH_TILES != RC_MAX
#error the shelf shows every album the file keeps: SH_TILES = GRID_COLS * SH_ROWS = RC_MAX
#endif

#define RC_MAGIC "M1R2\n"
#define RC_MAGIC_LEN 5

typedef struct {
    unsigned
        key; /* the album's identity (rc_id: its title, ASCII case folded, as getAllAlbum groups albums), never 0 */
    unsigned
        ckey; /* the Cover Flow cache key of its cover (cc_album_key): the album row's once res, else the playing track's */
    int res; /* ckey (and the artist) come from the stock album row */
    char album[RC_STR], artist[RC_STR], path[RC_PATH];
} ent_t;

static struct {
    ent_t ent[RC_MAX];
    unsigned n; /* albums held, most recent first */
    int loaded; /* ent holds the file's content (the first note reads it) */
    int dirty; /* ent[] has an unsaved update deferred while UI animations/gestures were active */
    unsigned dirty_ms;
    unsigned card_id[3]; /* statfs(SHOT_CARD) f_blocks, f_fsid[0..1] when rc.ent was loaded/saved */
    int file_len; /* RECENT_FILE byte length at last load/save (-1 if missing) */
    unsigned file_hash; /* FNV-1a of RECENT_FILE bytes at last load/save */
    void *win;
    unsigned timer; /* the one-shot or the decode tick, 0 none */
    int fg; /* the window is in front */
    int warm; /* the one-shot after start has run */
    int on; /* Settings > Home Screen > Recent Albums */
    int shown; /* the shelf is up */
    unsigned t0; /* time_now_ms at start: the album list is not loaded for covers before RC_RESOLVE_MS after it */
    unsigned tried[RC_MAX],
        tried_n; /* identities the album list had no row for (not asked again while the page lives) */
    grid_t g; /* the tiles (SH_TILES, cell i shows entry i), the placeholder, the rounded corners: patch/grid.c */
    unsigned id[SH_TILES]; /* the identity of the album each tile was made for */
} rc __attribute__((section(".scratch")));

/* The file */
static int rc_bad(unsigned char c) { return c < 0x20 || c == 0x7f; }

static int rc_hex(unsigned c) {
    if (c - '0' < 10) return (int)(c - '0');
    if (c - 'a' < 6) return (int)(c - 'a' + 10);
    return -1;
}

/* 8 lowercase hex digits at p as a number; 0 when one is not (the caller refuses a zero key anyway). */
static unsigned rc_hex8(const char *p) {
    unsigned v = 0, k;
    int d;
    for (k = 0; k < 8; ++k) {
        d = rc_hex((unsigned char)p[k]);
        if (d < 0) return 0;
        v = v << 4 | (unsigned)d;
    }
    return v;
}

/* The field at *pp up to the byte `end` (a tab or a newline), at most max - 1 bytes, no control byte: copied to out, *pp after the end
 * byte; the length, or -1 when it is malformed. */
static int rc_field(const char **pp, const char *stop, char end, char *out, unsigned max) {
    const char *p = *pp;
    unsigned n = 0;
    while (p < stop && *p != end) {
        if (rc_bad((unsigned char)*p) || n + 1 >= max) return -1;
        out[n++] = *p++;
    }
    if (p >= stop) return -1; /* no end byte: the file stops inside the line */
    out[n] = 0;
    *pp = p + 1;
    return (int)n;
}

/* 1 for a stream address (Subsonic or TIDAL track's path). */
static int rc_is_stream(const char *p) {
    static const char *const pre[] = {"http://", "https://", "nd://", "ndq://", "td://"};
    unsigned k, j;
    for (k = 0; k < sizeof pre / sizeof pre[0]; ++k) {
        for (j = 0; pre[k][j] && p[j] == pre[k][j]; ++j) {
        }
        if (!pre[k][j]) return 1;
    }
    return 0;
}

static unsigned rc_fnv_bytes(const char *buf, int n) {
    unsigned h = FNV_SEED;
    int i;
    for (i = 0; i < n; ++i) h = (h ^ (unsigned char)buf[i]) * FNV_PRIME;
    return h;
}

static void rc_card_stat(unsigned out[3]) { m1_card_id(out); }

static int rc_card_matches(void) {
    char buf[RC_FILE_MAX + 1];
    unsigned cid[3];
    int fd, n = -1;
    unsigned h = 0;
    rc_card_stat(cid);
    if (cid[0] != rc.card_id[0] || cid[1] != rc.card_id[1] || cid[2] != rc.card_id[2]) return 0;
    fd = open(RECENT_FILE, O_RDONLY, 0);
    if (fd >= 0) {
        n = read(fd, buf, sizeof buf);
        close(fd);
        if (n < 0)
            n = -1;
        else
            h = rc_fnv_bytes(buf, n);
    }
    return n == rc.file_len && h == rc.file_hash;
}

/* RECENT_FILE into rc.ent; anything malformed reads as an empty list. */
static void rc_load(void) {
    char buf[RC_FILE_MAX + 1];
    const char *p = buf, *stop;
    int fd, n, ok = 1;
    unsigned i, j, key, ckey;
    rc.n = 0;
    rc.loaded = 1;
    rc.file_len = -1, rc.file_hash = 0;
    rc.card_id[0] = rc.card_id[1] = rc.card_id[2] = 0;
    if (!m1_card_mounted()) return; /* the list belongs to the card: no card, no list */
    rc_card_stat(rc.card_id);
    fd = open(RECENT_FILE, O_RDONLY, 0);
    if (fd < 0) return;
    n = read(fd, buf, sizeof buf);
    close(fd);
    if (n >= 0) rc.file_len = n, rc.file_hash = rc_fnv_bytes(buf, n);
    if (n < RC_MAGIC_LEN || n > RC_FILE_MAX) return;
    stop = buf + n;
    for (i = 0; i < RC_MAGIC_LEN; ++i)
        if (buf[i] != RC_MAGIC[i]) return;
    p += RC_MAGIC_LEN;
    while (ok && p < stop) {
        ent_t *e = &rc.ent[rc.n];
        if (rc.n >= RC_MAX || stop - p < 21) {
            ok = 0;
            break;
        }
        key = rc_hex8(p); /* identity, tab, cover key, tab, 0 or 1, tab */
        ckey = rc_hex8(p + 9);
        if (!key || !ckey || p[8] != '\t' || p[17] != '\t' || (p[18] != '0' && p[18] != '1') || p[19] != '\t') {
            ok = 0;
            break;
        }
        for (j = 0; j < rc.n; ++j)
            if (rc.ent[j].key == key) ok = 0;
        e->res = p[18] == '1';
        p += 20;
        e->key = key;
        e->ckey = ckey;
        ok = ok && rc_field(&p, stop, '\t', e->album, RC_STR) > 0 && rc_field(&p, stop, '\t', e->artist, RC_STR) >= 0 &&
             rc_field(&p, stop, '\n', e->path, RC_PATH) >= 0;
        if (ok && !rc_is_stream(e->path)) ++rc.n;
    }
    if (!ok) rc.n = 0;
}

static void rc_put(char **o, const char *end, const char *s) {
    while (*s && *o < end) *(*o)++ = *s++;
}

static void rc_puthex(char **o, const char *end, unsigned v) {
    char hex[9];
    unsigned k;
    for (k = 0; k < 8; ++k) hex[k] = "0123456789abcdef"[v >> (28 - 4 * k) & 15];
    hex[8] = 0;
    rc_put(o, end, hex);
}

/* The list as the file holds it, on the card (m1_card_write); 0 when it was written. */
static int rc_save(void) {
    char buf[RC_FILE_MAX + 1], *o = buf;
    const char *end = buf + RC_FILE_MAX;
    unsigned i;
    rc_put(&o, end, RC_MAGIC);
    for (i = 0; i < rc.n; ++i) {
        rc_puthex(&o, end, rc.ent[i].key);
        rc_put(&o, end, "\t");
        rc_puthex(&o, end, rc.ent[i].ckey);
        rc_put(&o, end, rc.ent[i].res ? "\t1\t" : "\t0\t");
        rc_put(&o, end, rc.ent[i].album);
        rc_put(&o, end, "\t");
        rc_put(&o, end, rc.ent[i].artist);
        rc_put(&o, end, "\t");
        rc_put(&o, end, rc.ent[i].path);
        rc_put(&o, end, "\n");
    }
    *o = 0;
    {
        unsigned len = (unsigned)(o - buf);
        int r = m1_card_write(CARD_DIR, RECENT_FILE, buf, len, (const void *)0, 0);
        if (r >= 0) {
            rc_card_stat(rc.card_id);
            rc.file_len = (int)len;
            rc.file_hash = rc_fnv_bytes(buf, (int)len);
        }
        return r;
    }
}

/* s into out (size bytes with the NUL), control bytes as spaces, cut before a UTF-8 continuation byte that would be split. */
static void rc_copy(char *out, unsigned size, const char *s) {
    unsigned n = 0, j;
    while (s[n]) ++n;
    if (n >= size) {
        n = size - 1;
        while (n && ((unsigned char)s[n] & 0xc0) == 0x80) --n;
    }
    for (j = 0; j < n; ++j) out[j] = rc_bad((unsigned char)s[j]) ? ' ' : s[j];
    out[n] = 0;
}

/* The album's identity: FNV-1a of its title with ASCII letters folded to lower case, never 0. The stock album list (getAllAlbum @0x4eaa04:
 * "select id,album,songer,fileurl from %s group by album COLLATE NOCASE") groups albums by title alone, NOCASE, whatever the artists of
 * the tracks are, so this is the same album exactly when the stock list has one row for both: a compilation's every track is one album. */
static unsigned rc_id(const char *album) {
    unsigned h = m1_fnv_fold(FNV_SEED, album);
    return h | !h;
}

#define RC_DEFER_MS 5000u

static int rc_ui_busy(void) { return m1_screen_lit() && lvh_busy(); }

static void rc_flush_dirty(int force) {
    if (!rc.dirty) return;
    if (!force && rc_ui_busy() && (unsigned)(time_now_ms() - rc.dirty_ms) < RC_DEFER_MS) return;
    rc.dirty = 0;
    if (!m1_card_mounted()) {
        rc.loaded = 0;
        return;
    }
    if (!rc_card_matches()) {
        /* A different card (or external edit) is in the slot: never overwrite it with the old card's list. */
        rc_load();
        return;
    }
    rc_save();
}

/* The track the player is on: its album to the front of the list. 1 when the list changed (and was written or queued). */
int recent_note(void *t) {
    const char *album;
    unsigned key, i, at;
    ent_t e;
    pc_note(
        t); /* Podcasts: the place, the played mark, the speed (patch/pcmodel.c); every page that sees the playing track on a timer calls this */
    scrobble_note(t); /* the seconds heard, a listen to the scrobble log (patch/scrobble.c) */
    rc_flush_dirty(0);
    if (!t) return 0;
    if (pc_spoken_path(cc_str(t, REC_PATH))) return 0; /* an episode or a book part is not an album of the shelf */
    if (rc_is_stream(cc_str(t, REC_PATH)))
        return 0; /* a server track's path is its stream address (a credential, dead on the shelf): never written to the card */
    album = cc_str(t, REC_ALBUM);
    if (!*album) return 0; /* an untagged album is not recorded */
    key = rc_id(album);
    if (rc.loaded && rc.n && rc.ent[0].key == key) return 0; /* the common case: nothing changed, nothing read */
    if (!m1_card_mounted()) {
        rc.dirty = 0;
        return 0; /* the list lives on the card: no card, nothing recorded */
    }
    if (!rc.dirty || !rc_card_matches()) {
        rc.dirty = 0;
        rc_load(); /* a change is rare: start from what the card in the slot holds now, never from a list kept from another card */
    }
    if (rc.n && rc.ent[0].key == key) return 0;
    for (at = 0; at < rc.n && rc.ent[at].key != key; ++at) {
    }
    if (at <
        rc.n) { /* an album already in the list moves to the front as it is (a resolved cover key and artist stay) */
        memcpy(&e, &rc.ent[at], sizeof e);
    } else {
        e.key = key;
        e.ckey = cc_album_key(t); /* the track's own key until the stock album row says better (rc_resolve) */
        e.res = 0;
        rc_copy(e.album, sizeof e.album, album);
        rc_copy(e.artist, sizeof e.artist, cc_str(t, REC_ARTIST));
        rc_copy(e.path, sizeof e.path, cc_str(t, REC_PATH));
    }
    if (at == rc.n) { /* a new album: the oldest one goes when the list is full */
        if (rc.n < RC_MAX) ++rc.n;
        at = rc.n - 1;
    }
    for (i = at; i > 0; --i)
        memcpy(&rc.ent[i], &rc.ent[i - 1],
               sizeof e); /* (an explicit call: the payload links no compiler-made memcpy) */
    memcpy(&rc.ent[0], &e, sizeof e);
    if (rc_ui_busy()) {
        if (!rc.dirty) rc.dirty_ms = time_now_ms();
        rc.dirty = 1;
    } else {
        rc.dirty = 0;
        rc_save(); /* a failed write loses nothing but this entry: the list in RAM is current until the next read */
    }
    return 1;
}

/* The setting (Settings > Home Screen > Recent Albums): the file holds "0" for off, anything else or no file is on. */
int recent_setting(void) { return set_read(SHELF_FILE, '1') != '0'; }

int recent_toggle(void) {
    int next = !recent_setting();
    return home_write_atomic(SHELF_FILE, next ? "1\n" : "0\n") == 0 ? next : -1;
}

/* Tiles (the grid's, patch/grid.c: cell i shows entry i) */
static const ent_t *rc_ent(unsigned key) {
    unsigned i;
    for (i = 0; key && i < rc.n; ++i)
        if (rc.ent[i].key == key) return &rc.ent[i];
    return (const ent_t *)0;
}

static int rc_cells(void) { return rc.n < SH_TILES ? (int)rc.n : SH_TILES; }

/* The tiles for the first SH_TILES albums of the list. A tile whose album (and cover key) moved to another place keeps its cover; the
 * others are made again (its key; a tick makes the cover); a tile whose cover was only the placeholder tries again when its
 * cache file exists now. */
static void rc_tiles(void) {
    grid_tile_t old[SH_TILES];
    unsigned oid[SH_TILES], i, j, used = 0;
    char url[80];
    if (!rc.g.tiles) return;
    memcpy(old, rc.g.tiles, sizeof old);
    memcpy(oid, rc.id, sizeof oid);
    memset(rc.g.tiles, 0, sizeof old);
    memset(rc.id, 0, sizeof rc.id);
    for (i = 0; i < SH_TILES && i < rc.n; ++i) {
        const ent_t *e = &rc.ent[i];
        for (j = 0; j < SH_TILES; ++j)
            if (!(used >> j & 1) && oid[j] == e->key && old[j].ckey == e->ckey) {
                used |= 1u << j;
                memcpy(&rc.g.tiles[i], &old[j], sizeof old[j]);
                if (old[j].art == 2 && cc_url(url, e->ckey)) rc.g.tiles[i].art = 0; /* the cover exists now */
                break;
            }
        if (j == SH_TILES) rc.g.tiles[i].ckey = e->ckey;
        rc.g.tiles[i].album = (int)i + 1;
        rc.id[i] = e->key;
    }
    for (j = 0; j < SH_TILES; ++j)
        if (!(used >> j & 1)) grid_free_art(&old[j]); /* the bitmaps of the tiles that were not kept */
}

/* The cover of tile i (patch/grid.c: the album's cache file box-reduced to the cell's size, else the placeholder). */
static void rc_make(unsigned i) {
    grid_art(&rc.g, &rc.g.tiles[i]);
    if (rc.g.tiles[i].art == 2 && !rc.g.placeholder)
        grid_placeholder(
            &rc.g); /* the disc is made when a tile needs it (one bitmap shared by the tiles without a cover) */
    lvhome_changed();
}

static int rc_next(void) {
    unsigned i;
    if (!rc.shown) return -1; /* a shelf that is not shown needs no covers */
    for (i = 0; i < SH_TILES; ++i)
        if (rc.g.tiles && rc.g.tiles[i].album && !rc.g.tiles[i].art) return (int)i;
    return -1;
}

/* The timer: a one-shot after start, then one tile per tick until none is left */
static void rc_unarm(void) { m1_timer_stop(&rc.timer); }

/* The one thing the timer does: the next waiting tile's cover. 1 while another waits. */
static int rc_work(void) {
    int i = rc_next();
    if (i >= 0) rc_make((unsigned)i);
    return rc_next() >= 0;
}

static int rc_dark(const void *timer);

static int rc_tick(const void *timer) {
    (void)timer;
    if (!rc.win || !rc.fg) {
        rc.timer = 0;
        return RET_OK;
    }
    if (!m1_screen_lit()) {
        rc.timer = timer_add(rc_dark, (void *)0, POD_DARK_MS);
        return RET_OK;
    }
    if (lvh_busy()) return RET_REPEAT;
    if (!rc_work()) {
        rc.timer = 0;
        return RET_OK;
    } /* nothing left: the timer ends with the return */
    return RET_REPEAT;
}

static int rc_dark(const void *timer) {
    (void)timer;
    rc.timer = 0;
    if (!rc.win || !rc.fg) return RET_OK;
    if (!m1_screen_lit()) {
        rc.timer = timer_add(rc_dark, (void *)0, POD_DARK_MS);
    } else if (rc_next() >= 0) {
        rc.timer = timer_add(rc_tick, (void *)0, RC_TICK_MS);
        if (rc.timer && !rc_work()) rc_unarm();
    }
    return RET_OK;
}

static int rc_first(const void *timer) {
    (void)timer;
    rc.timer = 0; /* this one ends with the return */
    if (!rc.win || !rc.fg) return RET_OK;
    if (lvh_busy()) {
        rc.timer = timer_add(rc_first, (void *)0, 100);
        return RET_OK;
    }
    rc.warm = 1;
    if (rc_next() < 0) return RET_OK;
    if (!m1_screen_lit())
        rc.timer = timer_add(rc_dark, (void *)0, POD_DARK_MS);
    else {
        rc.timer = timer_add(rc_tick, (void *)0, RC_TICK_MS);
        if (rc.timer && !rc_work()) rc_unarm();
    }
    return RET_OK;
}

/* Arms the timer when a tile waits for its cover and none runs: the one-shot before the first work (nothing is decoded while the menu
 * paints for the first time), then the tick itself. */
static void rc_kick(void) {
    if (rc.timer || !rc.win || !rc.fg || rc_next() < 0) return;
    rc.timer = rc.warm ? timer_add(rc_tick, (void *)0, RC_TICK_MS) : timer_add(rc_first, (void *)0, RC_FIRST_MS);
}

/* The shelf as the list and the switch say */
static void rc_apply(void) {
    int want = rc.on && rc.n > 0;
    rc_tiles();
    rc.shown = want;
    lvhome_changed();
    if (want) rc_kick();
}

void recent_refresh(void) {
    if (rc.win && rc.fg) rc_apply();
}

/* The stock row of the album: by the key, else the title (ASCII case aside; the "Unknown Album" row never), else the recorded track
 * path. -1 when the library has none. */
static int rc_find(void *albums, const ent_t *e, int by_key) {
    unsigned n = deque_size(albums), i;
    for (i = 0; by_key && i < n; ++i)
        if (cc_album_key(deque_at(albums, i)) == e->ckey) return (int)i;
    for (i = 0; i < n; ++i) {
        void *r = deque_at(albums, i);
        if (*(int *)((char *)r + REC_ID) != -1 && !cc_nocase(cc_str(r, REC_ALBUM), e->album)) return (int)i;
    }
    for (i = 0; *e->path && i < n; ++i)
        if (!strcmp(cc_str(deque_at(albums, i), REC_PATH), e->path)) return (int)i;
    return -1;
}

/* Opens tile i's album the way the Albums grid does. Only here is the stock album list loaded. */
static void rc_open(int i) {
    const ent_t *e = rc_ent(rc.id[i]);
    void *albums;
    int row;
    if (!e) return;
    albums = cc_albums();
    if (!albums) return;
    row = rc_find(albums, e, 1);
    deque_destroy(albums);
    if (row >= 0) cc_open_album((void *)0, 0, row);
}

/* The cover key from the stock album row: the Cover Flow cache files are named by the album ROW's key (the artist of the album's first
 * track), which a track of a compilation or with a featured artist does not give. Loads the stock album list (cc_albums: getAllAlbum, the
 * query plus a copy; it grows with the library, so it is never done at boot, in a tick or in paint) only from the menu's to-foreground,
 * one entry each, 5 s after the menu opened or later. Never with another page in front: the query leaves the album list in *pdeq_showlist
 * (and its title in nagvation_title), which a stock song list under Now Playing draws its rows from and plays.
 * An album the library does not list is not asked again while the page lives (rc.tried). The entry gets the row's key and artist and the
 * file is written once more. */
static int rc_tried(unsigned id) {
    unsigned i;
    for (i = 0; i < RC_MAX; ++i)
        if (rc.tried[i] == id) return 1;
    return 0;
}

static void rc_resolve(unsigned i) {
    ent_t *e = &rc.ent[i];
    void *albums, *row;
    int at;
    if (e->res || rc_tried(e->key)) return;
    rc.tried[rc.tried_n++ % RC_MAX] = e->key;
    albums = cc_albums();
    if (!albums) return;
    at = rc_find(albums, e, 0);
    row = at >= 0 ? deque_at(albums, (unsigned)at) : (void *)0;
    if (row) {
        e->ckey = cc_album_key(row);
        e->res = 1;
        rc_copy(e->artist, sizeof e->artist, cc_str(row, REC_ARTIST));
    }
    deque_destroy(albums);
    if (row) rc_save();
}

/* The cover keys checked against an album list someone else loaded (patch/homecover.c's scan, from the menu's to-foreground): every entry
 * gets its row's key and artist, resolved or not. A key resolved under an earlier row rule (the album's first track since V2.1qH) or the
 * playing track's key names a file the builder never makes, so the tile kept the placeholder while a tap (by title) opened the album.
 * rows gets the shelf's albums as indices into albums, most recent first (the build queues them first); returns their count. */
int recent_rekey(void *albums, unsigned *rows) {
    unsigned i, changed = 0;
    int n = 0;
    if (!albums) return 0;
    if (!m1_card_mounted()) {
        rc.dirty = 0, rc.loaded = 0, rc.n = 0;
        return 0;
    }
    if (!rc.loaded || !rc_card_matches()) {
        rc.dirty = 0;
        rc_load();
    }
    for (i = 0; i < rc.n; ++i) {
        ent_t *e = &rc.ent[i];
        int at = rc_find(albums, e, 0);
        void *row = at >= 0 ? deque_at(albums, (unsigned)at) : (void *)0;
        if (!row) continue;
        if (rows && i < SH_TILES) rows[n++] = (unsigned)at;
        if (e->res && e->ckey == cc_album_key(row)) continue;
        e->ckey = cc_album_key(row);
        e->res = 1;
        rc_copy(e->artist, sizeof e->artist, cc_str(row, REC_ARTIST));
        changed = 1;
    }
    if (changed || rc.dirty) {
        rc.dirty = 0;
        rc_save();
        recent_refresh();
    }
    return n;
}

/* The window's events */
static void rc_stop(void) {
    rc_flush_dirty(1);
    rc_unarm();
    grid_free(&rc.g);
    memset(&rc, 0, sizeof rc);
}

static int rc_on_destroy(void *ctx, void *e) {
    (void)e;
    if (ctx == rc.win) rc_stop(); /* an earlier window's end leaves the new one alone */
    return RET_OK;
}

static int rc_on_background(void *ctx, void *e) {
    (void)e;
    if (!rc.win || ctx != rc.win) return RET_OK;
    rc.fg = 0;
    rc_flush_dirty(1);
    rc_unarm();
    return RET_OK;
}

/* The menu is in front again: the list and the switch are read again, and only the tiles whose album changed are redone. */
static int rc_on_foreground(void *ctx, void *e) {
    (void)e;
    if (!rc.win || ctx != rc.win) return RET_OK;
    rc.fg = 1;
    rc_flush_dirty(1);
    rc_load();
    rc.on = recent_setting();
    rc_apply();
    if (rc.on && (unsigned)time_now_ms() - rc.t0 >=
                     RC_RESOLVE_MS) { /* one unresolved album per to-foreground, never in the boot window */
        unsigned i;
        for (i = 0; i < rc.n && i < SH_TILES; ++i)
            if (!rc.ent[i].res && !rc_tried(rc.ent[i].key)) {
                rc_resolve(i);
                rc_apply();
                break;
            }
    }
    return RET_OK;
}

/* Home drawn by LVGL (patch/lvhome.c) */
void recent_home(lve_model *m) {
    int i;
    m->albums_head = TR("Recently Played");
    m->albums = rc.win && rc.shown && rc.g.tiles ? rc_cells() : 0;
    for (i = 0; i < m->albums; ++i)
        m->cell[LVE_ALBUMS + i].name = rc.ent[i].album, m->cell[LVE_ALBUMS + i].sub = rc.ent[i].artist;
}

const unsigned *recent_home_pic(int i) {
    const grid_tile_t *t = rc.g.tiles && i >= 0 && i < rc_cells() ? &rc.g.tiles[i] : (const grid_tile_t *)0;
    if (!t) return (const unsigned *)0;
    return lvh_pixels(t->art == 1 && t->bmp ? t->bmp : rc.g.placeholder);
}

void recent_home_open(int i) {
    if (i >= 0 && i < SH_TILES) rc_open(i);
}

int recent_home_rows(int i, rowmenu_row_t out[RM_ROWS + RM_HAIRS]) {
    const ent_t *e = i >= 0 && i < SH_TILES ? rc_ent(rc.id[i]) : (const ent_t *)0;
    return e ? rowmenu_album_rows(pins_has_album(e->album), out) : 0;
}

void recent_home_act(int i, int act) {
    const ent_t *e = i >= 0 && i < SH_TILES ? rc_ent(rc.id[i]) : (const ent_t *)0;
    char album[RC_STR], path[RC_PATH];
    if (!e) return;
    memcpy(album, e->album, sizeof album), memcpy(path, e->path, sizeof path); /* (the list can change under a query) */
    pins_album_act(album, e->ckey, path, act);
    if (act == RMA_PIN) pins_home_over(0);
}

void recent_home_warm(unsigned budget_ms) {
    unsigned t0, steps = 0;
    if (!rc.win || !rc.fg || !rc.shown || !m1_screen_lit()) return;
    t0 = (unsigned)time_now_ms();
    while (rc_next() >= 0 && steps < SH_TILES && (unsigned)time_now_ms() - t0 < budget_ms) {
        rc_work();
        ++steps;
    }
    rc.warm = 1;
    rc_unarm();
    if (rc_next() >= 0) rc_kick();
}

void recent_home_over(int on) { (on ? rc_on_background : rc_on_foreground)(rc.win, (void *)0); }

/* Home is up (patch/lvhome.c). */
void recent_start(void *win) {
    if (!win) return;
    if (rc.win) rc_stop(); /* an earlier window that never said it was gone */
    rc.win = win;
    rc.fg = 1;
    if (!widget_on(win, EVT_DESTROY, rc_on_destroy, win) || !widget_on(win, EVT_WINDOW_TO_BG, rc_on_background, win) ||
        !widget_on(win, EVT_WINDOW_TO_FG, rc_on_foreground, win)) {
        rc_stop(); /* a handler that was registered finds no window of ours any more */
        return;
    }
    rc.timer = timer_add(rc_first, (void *)0, RC_FIRST_MS);
    if (!rc.timer) {
        rc_stop();
        return;
    }
    rc.t0 = (unsigned)time_now_ms();
    if (!grid_init(&rc.g, win, SH_TILES, GRID_COVER,
                   GRID_R)) { /* the Albums grid's cells, the covers' corners rounded (GRID_R px) */
        rc_stop();
        return;
    }
    grid_shape(&rc.g, GRID_COVER, GRID_R, 1); /* (the corners in the alpha: LVGL's Home lifts a held cover) */
    rc_load();
    rc.on = recent_setting();
    rc_apply(); /* the shelf is up (with its texts) from the first paint; the covers come with the ticks */
}
