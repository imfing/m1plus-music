/* M1+ Music Home pins: albums, playlists, artists, radio stations, folders and podcast shows pinned on LVGL Home
 * (docs/modules/pins.md, patch/lvhome.c, patch/lvgl/lvhom.c): PIN_COLS columns of PIN_COVER px covers with the name
 * under each, at most PIN_MAX, in the user's order (a new pin joins the end). No stock function is hooked.
 *
 * The file .m1plus/home-pins on the card (PINS_FILE; no card: no pins, nothing written; tools/pod_pins_home.py is the model the tests compare with), strictly validated when read (anything else shows no pins and is never written over: pn_load, pn.good):
 *     M1P1\n
 *     <a|p|s|r|f|c>\t<key 8 hex>\t<cover key 8 hex> x 4\t<name>\t<path>\n      (one line per pin, in the user's order)
 * An album's key is its title's identity as Recently Played has it (the stock list groups albums by title alone), its first cover key the Cover Flow cache key of the album row and its
 * path a track of the album. A playlist's key is its stock id, its cover keys the (up to four) albums of the mosaic the Playlists page makes, found when it was pinned (so Home runs
 * no query to draw them), its path empty. A folder's key is the FNV-1a of its path (as a song's, no CUE part), its name the folder's own, its path the folder's, under PIN_PATH, no trailing slash, three components or more
 * (a storage cannot be pinned); its cover keys are those of up to four albums of the library's tracks under it (a playlist's mosaic; none: the folder placeholder), found when it was pinned.
 * A podcast show's key is pc_hash of its folder name (its ring key), its name the show's title, its path the folder name, its cover keys all zero (the tile is the show's own picture).
 *
 * The API (patch/pins.h) reads the file fresh, changes it and writes it back. LVGL Home (patch/lvhome.c, patch/lvgl/lvhom.c)
 * owns the pin grid, touch/hold/drag reorder (calling pn_commit to save the new order), and long-press sheet.
 * Cover decoding runs on the Home tick budget (pins_home_warm at open, then one cover or mosaic quarter per tick). */
#include "offsets.inc"
#include "stock.h"
#include "home.h"
#include "covercache.h"
#include "common.h"
#include "grid.h"
#include "fnv.h"
#include "i18n.h"
#include "upnext.h"
#include "rowmenu.h"
#include "songops.h"
#include "picker.h"
#include "entries.h"
#include "artistphoto.h"
#include "artists.h"
#include "albums.h"
#include "coverflow.h"
#include "folders.h"
#include "podcasts.h"
#include "pins.h"
#include "plmeta.h"
#include "scroll.h"
#include "lvhome.h"

#define PN_MAGIC "M1P1\n"
#define PN_MAGIC_LEN 5
#define PN_HEAD 47 /* kind, tab, key, tab, four cover keys each followed by a tab: the bytes before the name */

#if PIN_MAX != PIN_COLS * PIN_ROWS
#error the section shows every pin the file keeps: PIN_MAX = PIN_COLS * PIN_ROWS
#endif

typedef struct {
    char kind; /* a album, p playlist, s song, r artist, f folder, c podcast show */
    unsigned key; /* an album's identity (pn_album_id), a playlist's stock id (from 0); else never 0 */
    unsigned ck[4]; /* cover keys: an album's row key then zeros; a playlist's distinct album keys, then zeros */
    char name[PIN_STR],
        path[PIN_PATH]; /* a song's path is the file's alone; an artist's is its scope ("0" Artists, "1" Album Artists, "" an old line) */
    unsigned
        start; /* a song's CUE start (REC_CUE_START; 0: not a CUE track): the file's tracks share a path and tell apart by it */
} pin_t;

static struct {
    pin_t ent[PIN_MAX];
    unsigned n; /* pins held, in the user's order */
    int good; /* the last pn_load read the file (or found none): pn_save writes nothing else, so an unreadable file is never overwritten */
    void *win;
    unsigned *tmp; /* one quadrant of a mosaic (PIN_COVER / 2 squared words) for grid_mosaic */
    unsigned timer; /* the one-shot or the decode tick, 0 none */
    int fg; /* the window is in front */
    int warm; /* the one-shot after start has run */
    int shown; /* the section is up */
    int checked; /* the library check has run */
    unsigned t0; /* time_now_ms at start: the check waits PIN_CHECK_MS after it */
    grid_t g; /* the tiles (PIN_MAX, tile i shows entry i), the placeholder, the rounded corners: patch/grid.c */
    char tkind[PIN_MAX]; /* the pin each tile was made for: kind, key and cover keys */
    char tph
        [PIN_MAX]; /* an artist's tile that shows the placeholder (no photo yet): it looks again when the menu is in front */
    unsigned tkey[PIN_MAX], tck[PIN_MAX][4];
    unsigned tcov[PIN_MAX]; /* a playlist tile's chosen cover (plc_t.sig), 0 the mosaic */
    char thas[PIN_MAX]; /* a mosaic's cover files that were there when its tile was begun */
    char tagain[PIN_MAX]; /* more files are there now: the tile is made again, what it has shows until then */
} pn __attribute__((section(".scratch")));

/* The file */
static int pn_bad(unsigned char c) { return c < 0x20 || c == 0x7f; }

static int pn_hex(unsigned c) {
    if (c - '0' < 10) return (int)(c - '0');
    if (c - 'a' < 6) return (int)(c - 'a' + 10);
    return -1;
}

/* 8 lowercase hex digits at p as a number; sets *ok to 0 when one is not. */
static unsigned pn_hex8(const char *p, int *ok) {
    unsigned v = 0, k;
    int d;
    for (k = 0; k < 8; ++k) {
        d = pn_hex((unsigned char)p[k]);
        if (d < 0) *ok = 0;
        v = v << 4 | (unsigned)(d < 0 ? 0 : d);
    }
    return v;
}

/* The field at *pp up to the byte `end`, at most max - 1 bytes, no control byte: copied to out, *pp after the end byte; the length, or -1 when it is malformed. */
static int pn_field(const char **pp, const char *stop, char end, char *out, unsigned max) {
    const char *p = *pp;
    unsigned n = 0;
    while (p < stop && *p != end) {
        if (pn_bad((unsigned char)*p) || n + 1 >= max) return -1;
        out[n++] = *p++;
    }
    if (p >= stop) return -1; /* no end byte: the file stops inside the line */
    out[n] = 0;
    *pp = p + 1;
    return (int)n;
}

/* A kind whose tile is a mosaic of up to four cover keys (none allowed): a playlist, a folder. */
static int pn_mosaic(char kind) { return kind == 'p' || kind == 'f'; }

/* A podcast show's folder name as the file holds it: not empty, under PC_FILE bytes, no slash (a name inside the Podcasts folder), not a dot name. */
static int pn_show_dir_ok(const char *dir) {
    unsigned i;
    if (!dir || !dir[0] || dir[0] == '.') return 0;
    for (i = 0; dir[i]; ++i)
        if (dir[i] == '/' || pn_bad((unsigned char)dir[i])) return 0;
    return i < PC_FILE;
}

/* One line at *pp into e; 1 when it is a valid pin. */
static int pn_line(const char **pp, const char *stop, pin_t *e) {
    const char *p = *pp;
    int ok = 1, k, nz = 0;
    if (stop - p < PN_HEAD + 2) return 0;
    e->kind = p[0];
    if ((e->kind != 'a' && e->kind != 'p' && e->kind != 's' && e->kind != 'r' && e->kind != 'f' && e->kind != 'c') ||
        p[1] != '\t' || p[10] != '\t')
        return 0;
    e->key = pn_hex8(p + 2, &ok);
    for (k = 0; k < 4; ++k) {
        e->ck[k] = pn_hex8(p + 11 + 9 * k, &ok);
        if (p[19 + 9 * k] != '\t') return 0;
        if (e->ck[k]) ++nz;
    }
    if (!ok || (!e->key && e->kind != 'p')) return 0; /* (stock playlist ids start at 0) */
    if (e->kind == 'c') {
        if (e->ck[1] || e->ck[2] || e->ck[3])
            return 0; /* a show's cover is its own picture: no cover key; ck[0] is the feed's hash (0 = no feed) */
    } else if (!pn_mosaic(e->kind) && (!e->ck[0] || nz != 1))
        return 0; /* an album's, a song's and an artist's one cover key */
    if (pn_mosaic(e->kind)) { /* the non-zero keys first, then zeros, no key twice */
        for (k = 0; k < 4; ++k)
            if ((k < nz) != (e->ck[k] != 0)) return 0;
        for (k = 1; k < nz; ++k)
            if (e->ck[k] == e->ck[0] || (k > 1 && e->ck[k] == e->ck[1]) || (k > 2 && e->ck[k] == e->ck[2])) return 0;
    }
    p += PN_HEAD;
    if (pn_field(&p, stop, '\t', e->name, PIN_STR) <= 0) return 0;
    if (pn_field(&p, stop, '\n', e->path, PIN_PATH) < 0) return 0;
    e->start = 0;
    if (e->kind == 'p' && *e->path) return 0;
    if (e->kind == 'f' && !pins_folder_ok(e->path)) return 0;
    if (e->kind == 'c' && !pn_show_dir_ok(e->path)) return 0;
    if (e->kind == 'r' && *e->path && ((e->path[0] != '0' && e->path[0] != '1') || e->path[1]))
        return 0; /* the scope, or an old line's none */
    if (e->kind == 's') { /* "/path", or "<CUE start>@/path" (a CUE track: no leading zero, 1 to 9 digits) */
        const char *q = e->path;
        unsigned v = 0, d = 0;
        while (*q >= '0' && *q <= '9' && d < 10) v = v * 10 + (unsigned)(*q++ - '0'), ++d;
        if (*q == '@' && d && d < 10 && e->path[0] != '0' && q[1] == '/') {
            e->start = v;
            for (d = 0, ++q; (e->path[d] = q[d]) != 0; ++d) {
            }
        } else if (e->path[0] != '/')
            return 0;
    }
    *pp = p;
    return 1;
}

/* errno values (the same numbers on MIPS o32): a file or a folder above it that is not there. */
#define PN_ENOENT 2
#define PN_ENOTDIR 20

/* 1 when the open that just failed means the file is not there (nothing else: a card that is busy or erroring says nothing about it). */
static int pn_absent(void) {
    int e = *__errno_location();
    return e == PN_ENOENT || e == PN_ENOTDIR;
}

/* PINS_FILE into pn.ent. 0: the list is in pn (the file absent, or empty, is no pins). -1: the file is there but could not be read (open, read) or is not a list we understand (magic, a field, a
 * seventh pin, too big, an unknown kind from a later version): pn.n is 0 (a display shows no pins; an unreadable one keeps the list it had) and pn.good is 0, so nothing is written over the file. */
static int pn_load(void) {
    char buf[PIN_FILE_MAX + 1];
    const char *p = buf, *stop;
    int fd, n = 0, r = 1, ok = 1;
    unsigned i, j;
    pn.good = 0;
    if (!m1_card_mounted()) { /* the pins belong to the card: no card, no pins (a write fails on its own) */
        pn.n = 0;
        return 0;
    }
    fd = open(PINS_FILE, O_RDONLY, 0);
    if (fd < 0) {
        if (!pn_absent()) return -1; /* an error is not "no pins" */
        pn.n = 0, pn.good = 1;
        return 0;
    }
    while (n < (int)sizeof buf && (r = read(fd, buf + n, sizeof buf - (unsigned)n)) > 0) n += r;
    close(fd);
    if (r < 0) return -1;
    pn.n = 0;
    if (!n) { /* a file with nothing in it holds nothing to lose */
        pn.good = 1;
        return 0;
    }
    if (n < PN_MAGIC_LEN || n > PIN_FILE_MAX) return -1;
    stop = buf + n;
    for (i = 0; i < PN_MAGIC_LEN; ++i)
        if (buf[i] != PN_MAGIC[i]) return -1;
    p += PN_MAGIC_LEN;
    while (ok && p < stop) {
        pin_t *e = &pn.ent[pn.n];
        if (pn.n >= PIN_MAX || !pn_line(&p, stop, e)) {
            ok = 0;
            break;
        }
        for (j = 0; j < pn.n; ++j)
            if (pn.ent[j].kind == e->kind && pn.ent[j].key == e->key) ok = 0;
        if (ok) ++pn.n;
    }
    if (!ok) {
        pn.n = 0;
        return -1;
    }
    pn.good = 1;
    return 0;
}

static void pn_put(char **o, const char *end, const char *s) {
    while (*s && *o < end) *(*o)++ = *s++;
}

static void pn_puthex(char **o, const char *end, unsigned v) {
    char hex[9];
    unsigned k;
    for (k = 0; k < 8; ++k) hex[k] = "0123456789abcdef"[v >> (28 - 4 * k) & 15];
    hex[8] = 0;
    pn_put(o, end, hex);
}

/* The decimal digits of v. */
static void pn_putdec(char **o, const char *end, unsigned v) {
    char d[11];
    unsigned n = 0;
    do d[n++] = (char)('0' + v % 10), v /= 10;
    while (v);
    while (n) {
        if (*o < end)
            *(*o)++ = d[--n];
        else
            --n;
    }
}

/* The list as the file holds it, on the card; 0 when it was written. -1 and nothing written while the last pn_load did not read the file: the list in memory is not the file's, and the file may be one
 * that is only unreadable now (a card that errors, a list written by a later version), so it is left as it is. */
static int pn_save(void) {
    char buf[PIN_FILE_MAX + 1], *o = buf, kind[2];
    const char *end = buf + PIN_FILE_MAX;
    unsigned i, k;
    if (!pn.good) return -1;
    pn_put(&o, end, PN_MAGIC);
    kind[1] = 0;
    for (i = 0; i < pn.n; ++i) {
        kind[0] = pn.ent[i].kind;
        pn_put(&o, end, kind);
        pn_put(&o, end, "\t");
        pn_puthex(&o, end, pn.ent[i].key);
        pn_put(&o, end, "\t");
        for (k = 0; k < 4; ++k) {
            pn_puthex(&o, end, pn.ent[i].ck[k]);
            pn_put(&o, end, "\t");
        }
        pn_put(&o, end, pn.ent[i].name);
        pn_put(&o, end, "\t");
        if (pn.ent[i].kind == 's' && pn.ent[i].start) {
            pn_putdec(&o, end, pn.ent[i].start);
            pn_put(&o, end, "@");
        }
        pn_put(&o, end, pn.ent[i].path);
        pn_put(&o, end, "\n");
    }
    return m1_card_write(CARD_DIR, PINS_FILE, buf, (unsigned)(o - buf), (const void *)0,
                         0); /* -1 and nothing written while the card is out */
}

/* s into out (size bytes with the NUL), control bytes as spaces, cut before a UTF-8 continuation byte that would be split. */
static void pn_copy(char *out, unsigned size, const char *s) {
    unsigned n = 0, j;
    while (s[n]) ++n;
    if (n >= size) {
        n = size - 1;
        while (n && ((unsigned char)s[n] & 0xc0) == 0x80) --n;
    }
    for (j = 0; j < n; ++j) out[j] = pn_bad((unsigned char)s[j]) ? ' ' : s[j];
    out[n] = 0;
}

/* The album's identity: FNV-1a of its title with ASCII letters folded to lower case, never 0 (Recently Played's rc_id; the stock album list groups albums by title alone). */
static unsigned pn_album_id(const char *album) {
    unsigned h = m1_fnv_fold(FNV_SEED, album);
    return h | !h;
}

static int pn_at(char kind, unsigned key) {
    unsigned i;
    for (i = 0; i < pn.n; ++i)
        if (pn.ent[i].kind == kind && pn.ent[i].key == key) return (int)i;
    return -1;
}

/* The API (patch/pins.h) */
/* e to the end of the file's list: the others keep their places. A playlist pin of the same id and another name is a deleted playlist's (stock reuses the ids): it is replaced in place. A write that fails puts the list in memory back
 * as the file has it, so a section redone from it keeps what the file keeps. */
static int pn_pin(const pin_t *e) {
    pin_t old[PIN_MAX];
    unsigned on;
    int at;
    if (pn_load() < 0) { /* the file is there and cannot be read: the new list would replace it */
        pod_toast(TR("Can't update pins"));
        return PINS_FAIL;
    }
    at = pn_at(e->kind, e->key);
    if (at >= 0 && (e->kind != 'p' || !strcmp(pn.ent[at].name, e->name))) return PINS_OK;
    if (at < 0 && pn.n >= PIN_MAX) {
        pod_toast(TR("Unpin an item first"));
        return PINS_FULL;
    }
    memcpy(old, pn.ent, sizeof old);
    on = pn.n;
    if (at < 0) at = (int)pn.n++;
    memcpy(&pn.ent[at], e, sizeof *e); /* (an explicit call: the payload links no compiler-made memcpy) */
    if (pn_save() == 0) return PINS_OK;
    memcpy(pn.ent, old, sizeof old);
    pn.n = on;
    pod_toast(TR("Can't update pins"));
    return PINS_FAIL;
}

/* Removes the pin of kind and key (a playlist's also by `name` when given: a replacement playlist is not the deleted one's pin). loud: a pin the user asked to remove (the toast when the file cannot be read or written); not loud: one the
 * library no longer has (nothing is said, the pin stays until the file reads and writes). A write that fails puts the pin back in memory: 0 then, as when there was none. */
static int pn_unpin(char kind, unsigned key, const char *name, int loud) {
    pin_t old[PIN_MAX];
    unsigned i, on;
    int at;
    if (pn_load() < 0) {
        if (loud) pod_toast(TR("Can't update pins"));
        return 0;
    }
    at = pn_at(kind, key);
    if (at >= 0 && name && strcmp(pn.ent[at].name, name)) at = -1;
    if (at < 0) return 0;
    memcpy(old, pn.ent, sizeof old);
    on = pn.n;
    for (i = (unsigned)at; i + 1 < pn.n; ++i) memcpy(&pn.ent[i], &pn.ent[i + 1], sizeof pn.ent[0]);
    --pn.n;
    if (pn_save() == 0) return 1;
    memcpy(pn.ent, old, sizeof old);
    pn.n = on;
    if (loud) pod_toast(TR("Can't update pins"));
    return 0;
}

int pins_pin_album(const char *album, unsigned ckey, const char *path) {
    pin_t e;
    if (!album || !*album || !ckey) return PINS_FAIL;
    memset(&e, 0, sizeof e);
    e.kind = 'a';
    e.key = pn_album_id(album);
    e.ck[0] = ckey;
    pn_copy(e.name, sizeof e.name, album);
    pn_copy(e.path, sizeof e.path, path ? path : "");
    if (!*e.name) return PINS_FAIL;
    return pn_pin(&e);
}

int pins_pin_playlist(int id, const char *name, const unsigned *keys, unsigned nk) {
    pin_t e;
    unsigned i, j, m = 0;
    if (id < 0 || !name || !*name) return PINS_FAIL;
    memset(&e, 0, sizeof e);
    e.kind = 'p';
    e.key = (unsigned)id;
    for (i = 0; keys && i < nk && m < 4; ++i) { /* the distinct non-zero keys, in order */
        for (j = 0; j < m && e.ck[j] != keys[i]; ++j) {
        }
        if (keys[i] && j == m) e.ck[m++] = keys[i];
    }
    pn_copy(e.name, sizeof e.name, name);
    if (!*e.name) return PINS_FAIL;
    return pn_pin(&e);
}

int pins_has_album(const char *album) {
    if (!album || !*album) return 0;
    pn_load();
    return pn_at('a', pn_album_id(album)) >= 0;
}

/* The playlist's pin: its id and its name as the file keeps it (a replacement playlist reuses a deleted one's id: another name is another playlist). -1 when there is none. */
static int pn_pl_at(int id, const char *name) {
    char nm[PIN_STR];
    int at;
    if (id < 0 || !name || !*name) return -1;
    pn_copy(nm, sizeof nm, name);
    at = pn_at('p', (unsigned)id);
    return at >= 0 && !strcmp(pn.ent[at].name, nm) ? at : -1;
}

int pins_has_playlist(int id, const char *name) {
    pn_load();
    return pn_pl_at(id, name) >= 0;
}

const char *pins_label_playlist(int id, const char *name) {
    return pins_has_playlist(id, name) ? "Unpin Playlist" : "Pin Playlist";
}

int pins_unpin_album(const char *album) {
    return album && *album && pn_unpin('a', pn_album_id(album), (const char *)0, 1);
}

int pins_unpin_playlist(int id, const char *name) {
    char nm[PIN_STR];
    if (id < 0 || !name || !*name) return 0;
    pn_copy(nm, sizeof nm, name);
    return pn_unpin('p', (unsigned)id, nm, 1);
}

int pins_rename_playlist(int id, const char *old, const char *name) {
    char nm[PIN_STR];
    pin_t keep;
    int at;
    if (id < 0 || !old || !*old || !name || !*name || pn_load() < 0) return 0;
    at = pn_pl_at(id, old);
    if (at < 0) return 0;
    pn_copy(nm, sizeof nm, name);
    if (!*nm) return 0;
    memcpy(&keep, &pn.ent[at], sizeof keep);
    memcpy(pn.ent[at].name, nm, sizeof nm);
    if (pn_save() == 0) return 1;
    memcpy(&pn.ent[at], &keep, sizeof keep);
    pod_toast(TR("Can't update pins"));
    return 0;
}

int pins_move_playlist(int id, const char *name, int to) {
    int at;
    if (id < 0 || to < 0 || id == to || pn_load() < 0 || pn_pl_at(id, name) < 0) return 0;
    if (pn_at('p', (unsigned)to) >= 0) { /* a pin of a playlist that is gone, whose id this one has now */
        pn_unpin('p', (unsigned)to, (const char *)0, 0);
        if (pn_load() < 0) return 0;
    }
    at = pn_pl_at(id, name);
    if (at < 0 || pn_at('p', (unsigned)to) >= 0) return 0;
    pn.ent[at].key = (unsigned)to;
    if (pn_save() == 0) return 1;
    pn.ent[at].key = (unsigned)id;
    pod_toast(TR("Can't update pins"));
    return 0;
}

/* A song's identity: FNV-1a of its path (case as written: the card's names are), then its CUE start (the tracks of a CUE image share the file: 0, a plain file, leaves the hash as it was), never 0. */
static unsigned pn_song_id(const char *path, unsigned start) {
    unsigned h = m1_fnv(FNV_SEED, path);
    if (start) h = (h ^ start) * 16777619u;
    return h | !h;
}

/* A CUE start as a pin keeps it: the record's REC_CUE_START when it is above 0 and fits 9 digits, else 0. */
static unsigned pn_start(int cue) { return cue > 0 && cue < 1000000000 ? (unsigned)cue : 0; }

/* A path and a CUE start the file can hold: the path absolute, the line's path field (with "<start>@" for a CUE track) under PIN_PATH bytes. */
int pins_song_ok(const char *path, int cue) {
    unsigned extra = 0, v = pn_start(cue);
    for (; v; v /= 10) ++extra;
    if (extra) ++extra; /* the "@" */
    return path && path[0] == '/' && strlen(path) + extra < PIN_PATH;
}

int pins_pin_song(void *rec) {
    pin_t e;
    const char *path, *title, *base;
    unsigned ckey;
    if (!rec) return PINS_FAIL;
    path = cc_str(rec, REC_PATH);
    if (!pins_song_ok(path, I(rec, REC_CUE_START))) return PINS_FAIL;
    title = cc_str(rec, REC_TITLE);
    if (!*title) { /* no title tag: the file's name */
        for (base = path; *base; ++base)
            if (*base == '/' && base[1]) title = base + 1;
    }
    ckey = cc_album_rep_key(cc_str(
        rec,
        REC_ALBUM)); /* the cover of the library album of that name (one targeted query), else the record's own key */
    if (!ckey) ckey = cc_album_key(rec);
    memset(&e, 0, sizeof e);
    e.kind = 's';
    e.start = pn_start(I(rec, REC_CUE_START));
    e.key = pn_song_id(path, e.start);
    e.ck[0] = ckey;
    pn_copy(e.name, sizeof e.name, title);
    pn_copy(e.path, sizeof e.path, path);
    if (!*e.name || !ckey) return PINS_FAIL;
    return pn_pin(&e);
}

int pins_has_song(const char *path, int cue) {
    if (!pins_song_ok(path, cue)) return 0;
    pn_load();
    return pn_at('s', pn_song_id(path, pn_start(cue))) >= 0;
}

int pins_unpin_song(const char *path, int cue) {
    return pins_song_ok(path, cue) && pn_unpin('s', pn_song_id(path, pn_start(cue)), (const char *)0, 1);
}

/* The artist list the Artists page shows now: 1 Album Artists (the stock artist_type switch), 0 Artists. */
static int pn_type(void) { return *(volatile int *)ARTIST_TYPE == 1; }

/* An artist's identity: FNV-1a of the name as the Artists page lists it, ASCII letters folded (as an album's title), never 0; 0 when the name cannot be pinned (blank, no photo key, too long for the file). The cover key is
 * the artist photo's cache key (ap_key). */
static unsigned pn_artist_id(const char *name) {
    return name && *name && ap_key(name) && strlen(name) < PIN_STR ? pn_album_id(name) : 0;
}

int pins_pin_artist(const char *name) {
    pin_t e;
    if (!pn_artist_id(name)) return PINS_FAIL;
    memset(&e, 0, sizeof e);
    e.kind = 'r';
    e.key = pn_artist_id(name);
    e.ck[0] = ap_key(name);
    e.path[0] =
        pn_type() ? '1' : '0'; /* the list it was pinned from: a guest artist is in Artists and not in Album Artists */
    pn_copy(e.name, sizeof e.name, name);
    if (!*e.name) return PINS_FAIL;
    return pn_pin(&e);
}

int pins_has_artist(const char *name) {
    if (!pn_artist_id(name)) return 0;
    pn_load();
    return pn_at('r', pn_artist_id(name)) >= 0;
}

int pins_unpin_artist(const char *name) {
    return pn_artist_id(name) && pn_unpin('r', pn_artist_id(name), (const char *)0, 1);
}

/* A folder's path as the file holds it: absolute, no control byte (the line's tab and newline), no empty component, no trailing slash, under PIN_PATH bytes, at least three components (a storage, "/mnt/mmc", is not a folder to pin). */
int pins_folder_ok(const char *path) {
    unsigned i, n, comps = 0;
    if (!path || path[0] != '/') return 0;
    for (i = 0; path[i]; ++i) {
        if (pn_bad((unsigned char)path[i]) || (path[i] == '/' && path[i + 1] == '/')) return 0;
        if (path[i] != '/' && path[i - 1] == '/')
            ++comps; /* (a component starts after a slash; the first byte is one, so i is 1 or more here) */
    }
    n = i;
    return n < PIN_PATH && path[n - 1] != '/' && comps >= 3;
}

/* The folder's cover keys: the distinct keys of the first (up to) four albums of the library's tracks under it that have a cover file, into key[4] (zeros after), and how many. ONE targeted query as the Folders page's covers make
 * it (the album list's statement over the folder's range of paths, `fileurl>='<path>/' and fileurl<'<path>0'`, the quotes doubled), the album rows in the list's order, then grid_mosaic_keys as the Playlists page's mosaic has them;
 * *pdeq_showlist is untouched. A failed query or no cover: 0, the placeholder. */
static unsigned pn_folder_keys(const char *path, unsigned *key) {
    static const char head[] = STOCK_ALBUM_HEAD " where fileurl>='", mid[] = "/' and fileurl<'",
                      tail[] = "0'" STOCK_ALBUM_GROUP;
    char sql[sizeof head + sizeof mid + sizeof tail + 4 * PIN_PATH], *o = sql;
    const char *p;
    void *dq = (void *)0;
    unsigned nk = 0;
    memset(key, 0, 4 * sizeof *key);
    memcpy(o, head, sizeof head - 1), o += sizeof head - 1;
    for (p = path; *p; ++p) {
        if (*p == '\'') *o++ = '\'';
        *o++ = *p;
    }
    memcpy(o, mid, sizeof mid - 1), o += sizeof mid - 1;
    for (p = path; *p; ++p) {
        if (*p == '\'') *o++ = '\'';
        *o++ = *p;
    }
    memcpy(o, tail, sizeof tail);
    if (toolsQueryDbTable(STOCK_DB_PATH, sql, STOCK_ALBUM_ROW, 0) >= 0) dq = *(void **)PDEQ_TOOLS_TMP;
    if (dq) {
        if (deque_size(dq)) nk = (unsigned)grid_mosaic_keys(dq, (void *)0, key, (int *)0);
        deque_clear(dq);
    }
    return nk;
}

/* A folder's identity: FNV-1a of its path, case as written (a song's, with no CUE part). */
static unsigned pn_folder_id(const char *path) { return pn_song_id(path, 0); }

int pins_pin_folder(const char *path) {
    pin_t e;
    const char *base, *p;
    if (!pins_folder_ok(path)) return PINS_FAIL;
    memset(&e, 0, sizeof e);
    e.kind = 'f';
    e.key = pn_folder_id(path);
    for (base = p = path; *p; ++p)
        if (*p == '/') base = p + 1; /* the folder's own name: the last component */
    pn_copy(e.name, sizeof e.name, base);
    pn_copy(e.path, sizeof e.path, path);
    if (!*e.name) return PINS_FAIL;
    if (pn_load() >= 0 && pn_at('f', e.key) < 0 && pn.n < PIN_MAX) /* (a pin that is there, or no room: no query) */
        pn_folder_keys(e.path, e.ck);
    return pn_pin(&e);
}

int pins_has_folder(const char *path) {
    if (!pins_folder_ok(path)) return 0;
    pn_load();
    return pn_at('f', pn_folder_id(path)) >= 0;
}

int pins_unpin_folder(const char *path) {
    return pins_folder_ok(path) && pn_unpin('f', pn_folder_id(path), (const char *)0, 1);
}

int pins_moved(int (*to)(const char *path, char *out, unsigned size)) {
    pin_t old[PIN_MAX];
    char path[PIN_PATH];
    unsigned i, changed = 0;
    if (pn_load() < 0 || !pn.n) return 0;
    memcpy(old, pn.ent, sizeof old);
    for (i = 0; i < pn.n; ++i) {
        pin_t *e = &pn.ent[i];
        unsigned key = e->key;
        if ((e->kind != 's' && e->kind != 'f' && e->kind != 'a') || !to(e->path, path, sizeof path)) continue;
        if (e->kind == 's') {
            if (!pins_song_ok(path, (int)e->start)) continue;
            key = pn_song_id(path, e->start);
        } else if (e->kind == 'f') {
            if (!pins_folder_ok(path)) continue;
            key = pn_folder_id(path);
        }
        if (key != e->key && pn_at(e->kind, key) >= 0) continue; /* (a stale pin of what was there before) */
        if (e->kind == 'f') pn_copy(e->name, sizeof e->name, strrchr(path, '/') + 1);
        e->key = key;
        pn_copy(e->path, sizeof e->path, path);
        ++changed;
    }
    if (!changed || pn_save() == 0) return (int)changed;
    memcpy(pn.ent, old, sizeof old);
    pod_toast(TR("Can't update pins"));
    return 0;
}

const char *pins_label_folder(const char *path) { return pins_has_folder(path) ? "Unpin Folder" : "Pin Folder"; }

int pins_pin_show(const char *dir, const char *title, const char *feed) {
    pin_t e;
    if (!pn_show_dir_ok(dir)) return PINS_FAIL;
    memset(&e, 0, sizeof e);
    e.kind = 'c';
    e.key = pc_hash(dir);
    e.ck[0] = feed && *feed ? pc_hash(feed) : 0; /* the show's identity across the folder's first rename */
    pn_copy(e.name, sizeof e.name, title && *title ? title : dir);
    pn_copy(e.path, sizeof e.path, dir);
    if (!*e.name) return PINS_FAIL;
    return pn_pin(&e);
}

/* A show pin whose folder is gone (an import's temporary name, renamed by the first refresh) follows its feed: the folder with the same feed hash that no pin holds takes the pin's key, path and name, one write for all. A failed write puts the
 * list back and stays quiet (the card still holds the stale pins: the next call tries again). Returns the pins changed. UI thread only. */
int pins_heal_shows(void) {
    pin_t old[PIN_MAX];
    pc_show_t *probe, *all;
    unsigned i, stale = 0, changed = 0, on;
    int n, k;
    if (pn_load() < 0) return 0;
    probe = (pc_show_t *)calloc(1, sizeof *probe);
    if (!probe) return 0;
    for (i = 0; i < pn.n; ++i) /* bit i: pin i's own folder is gone (only those move) */
        if (pn.ent[i].kind == 'c' && pn.ent[i].ck[0] && !pc_show_find(pn.ent[i].key, probe)) stale |= 1u << i;
    free(probe);
    if (!stale) return 0;
    all = (pc_show_t *)calloc(PC_MAX_SHOWS, sizeof *all);
    if (!all) return 0;
    n = pc_scan_shows(all, PC_MAX_SHOWS);
    memcpy(old, pn.ent, sizeof old);
    on = pn.n;
    for (i = 0; i < pn.n; ++i) {
        pin_t *e = &pn.ent[i];
        if (!(stale & 1u << i) || pn_at('c', e->key) != (int)i) continue;
        for (k = 0; k < n; ++k)
            if (all[k].feed[0] && pc_hash(all[k].feed) == e->ck[0] && all[k].hash != e->key &&
                pn_at('c', all[k].hash) < 0) {
                if (pc_hash(all[k].dir) != all[k].hash || !pn_show_dir_ok(all[k].dir)) continue;
                e->key = all[k].hash;
                pn_copy(e->path, sizeof e->path, all[k].dir);
                pn_copy(e->name, sizeof e->name, all[k].title[0] ? all[k].title : all[k].dir);
                ++changed;
                break;
            }
    }
    free(all);
    if (!changed) return 0;
    if (pn_save() == 0) return (int)changed;
    memcpy(pn.ent, old, sizeof old);
    pn.n = on;
    return 0;
}

int pins_has_show(const char *dir) {
    if (!pn_show_dir_ok(dir)) return 0;
    pn_load();
    return pn_at('c', pc_hash(dir)) >= 0;
}

int pins_unpin_show(const char *dir) { return pn_show_dir_ok(dir) && pn_unpin('c', pc_hash(dir), (const char *)0, 1); }

const char *pins_label_show(const char *dir) { return pins_has_show(dir) ? "Unpin Show" : "Pin Show"; }

/* Tiles (the grid's, patch/grid.c: tile i shows entry i) */
static int pn_cells(void) { return pn.n < PIN_MAX ? (int)pn.n : PIN_MAX; }

static int pn_same_ck(const unsigned *a, const unsigned *b) {
    return a[0] == b[0] && a[1] == b[1] && a[2] == b[2] && a[3] == b[3];
}

/* A playlist pin's chosen cover (patch/plcover.h): its sig, 0 for none (c filled). */
static unsigned pn_cover(const pin_t *e, plc_t *c) {
    return e->kind == 'p' && plc_get((int)e->key, e->name, c) ? c->sig : 0;
}

/* A tile made for pin e: its cover keys (an album's one key; a playlist's up to four, the mosaic, one only when there is no room for the quadrant buffer). */
static void pn_set(grid_tile_t *t, const pin_t *e) {
    unsigned nk = 0;
    plc_t c;
    t->ckey = pn_mosaic(e->kind) || e->kind == 'c' ? 0 : e->ck[0];
    if (!pn_mosaic(e->kind)) return;
    while (nk < 4 && e->ck[nk]) ++nk;
    t->nq = nk > 1 && !pn.tmp ? 1 : (int)nk;
    t->qi = 0;
    memcpy(t->qkey, e->ck, sizeof t->qkey);
    t->cov = pn_cover(e, &c);
    if (!nk && !t->cov && e->kind == 'p')
        t->art = 2; /* no album with a cover: the placeholder (a folder's own, pn_make) */
}

/* How many of a mosaic tile's cover files are there. */
static int pn_files(const grid_tile_t *t) {
    char url[80];
    int q, n = 0;
    for (q = 0; q < t->nq; ++q) n += cc_url(url, t->qkey[q]) != (const char *)0;
    return n;
}

/* Tile i (made for pin e) is finished (or a mosaic mid-decode) without all its pictures: make it again when there is more to show now. */
static void pn_retry(unsigned i, const pin_t *e) {
    const grid_tile_t *t = &pn.g.tiles[i];
    char url[80];
    int st;
    if (!t->art && (!pn_mosaic(e->kind) || !t->qi)) return;
    if (e->kind == 'r') {
        st = pn.tph[i] ? ap_lookup(e->name, AP_HEAD, url) : AP_NONE;
        if (st == AP_PHOTO || st == AP_LEAD) pn.tagain[i] = 1;
    } else if (pn_mosaic(e->kind)) {
        if (!pn.tcov[i] && pn.thas[i] < t->nq && pn_files(t) > pn.thas[i]) pn.tagain[i] = 1;
    } else if (t->art == 2 && (e->kind == 'c' || cc_url(url, e->ck[0])))
        pn.tagain[i] = 1; /* (a show may have a picture now: only the decode tells) */
}

/* The tiles for the pins. A tile whose pin (and cover keys) moved to another place keeps its cover and takes the pin's name again; the others are made again; a tile whose cover was only the placeholder
 * tries again when its cache file exists now (pn_retry). */
static void pn_tiles(void) {
    grid_tile_t old[PIN_MAX];
    char okind[PIN_MAX], oph[PIN_MAX], ohas[PIN_MAX], oagain[PIN_MAX];
    unsigned okey[PIN_MAX], ock[PIN_MAX][4], ocov[PIN_MAX], i, j, used = 0;
    plc_t pc;
    if (!pn.g.tiles) return;
    memcpy(old, pn.g.tiles, sizeof old);
    memcpy(okind, pn.tkind, sizeof okind);
    memcpy(oph, pn.tph, sizeof oph);
    memcpy(okey, pn.tkey, sizeof okey);
    memcpy(ock, pn.tck, sizeof ock);
    memcpy(ocov, pn.tcov, sizeof ocov);
    memcpy(ohas, pn.thas, sizeof ohas);
    memcpy(oagain, pn.tagain, sizeof oagain);
    memset(pn.g.tiles, 0, sizeof old);
    memset(pn.tkind, 0, sizeof pn.tkind);
    memset(pn.tph, 0, sizeof pn.tph);
    memset(pn.tkey, 0, sizeof pn.tkey);
    memset(pn.tck, 0, sizeof pn.tck);
    memset(pn.tcov, 0, sizeof pn.tcov);
    memset(pn.thas, 0, sizeof pn.thas);
    memset(pn.tagain, 0, sizeof pn.tagain);
    for (i = 0; i < PIN_MAX && i < pn.n; ++i) {
        const pin_t *e = &pn.ent[i];
        for (j = 0; j < PIN_MAX; ++j)
            if (!(used >> j & 1) && okey[j] == e->key && okind[j] == e->kind && pn_same_ck(ock[j], e->ck) &&
                ocov[j] == pn_cover(e, &pc)) {
                used |= 1u << j;
                memcpy(&pn.g.tiles[i], &old[j], sizeof old[j]);
                pn.tph[i] = oph[j], pn.thas[i] = ohas[j], pn.tagain[i] = oagain[j];
                break;
            }
        if (j == PIN_MAX) pn_set(&pn.g.tiles[i], e);
        pn.g.tiles[i].album = (int)i + 1;
        pn.tkind[i] = e->kind;
        pn.tkey[i] = e->key;
        memcpy(pn.tck[i], e->ck, sizeof pn.tck[i]);
        pn.tcov[i] = pn.g.tiles[i].cov;
        pn_retry(i, e);
    }
    for (j = 0; j < PIN_MAX; ++j)
        if (!(used >> j & 1)) grid_free_art(&old[j]); /* the bitmaps of the tiles that were not kept */
}

static int pn_pin_of(int i, pin_t *out);

/* Tile i of an artist: the -168 photo of its key (or the lead artist's, ap_lookup; the Artists page's cache, nothing is fetched here) decoded to the cell's size, a portrait cut from its top third, as a circle; no photo, or one that
 * does not decode: the Artists page's own circle placeholder (ap_placeholder), tph set so that the tile looks again later. */
static void pn_artist_art(unsigned i) {
    grid_tile_t *t = &pn.g.tiles[i];
    pin_t e;
    char url[80];
    unsigned *px;
    void *b;
    int st;
    t->art = 2;
    if (!pn_pin_of((int)i, &e)) return;
    st = ap_lookup(e.name, AP_HEAD, url);
    if ((st == AP_PHOTO || st == AP_LEAD) && (b = ap_bitmap(PIN_COVER, &px))) {
        int ok = cc_decode(pn.g.win, url, 1, PIN_COVER, 2, px);
        if (ok)
            ap_circle(px, PIN_COVER); /* the circle cut in the alpha, as every pin tile's corners (see pins_start) */
        bitmap_unlock_buffer(b);
        if (ok) {
            t->bmp = b, t->art = 1, pn.tph[i] = 0;
            return;
        }
        bitmap_destroy(b);
    }
    b = ap_placeholder(pn.g.win, PIN_COVER); /* already a circle in the alpha */
    if (!b) return;
    t->bmp = b, t->art = 1, pn.tph[i] = 1;
}

/* The picture of the show folder `dir` (the Podcasts page's choice, pc_show_cover over a path inside it) as a file:// url, NULL when there is none or it is too big to decode. */
static const char *pn_show_url(const char *dir, char *url, unsigned size) {
    char path[PC_FILE + 20 + PC_FILE + 4];
    unsigned n;
    if (!pc_root(path)) return (const char *)0;
    n = (unsigned)strlen(path);
    if (n + 1 + strlen(dir) + 2 >= sizeof path) return (const char *)0;
    path[n++] = '/';
    memcpy(path + n, dir, strlen(dir) + 1);
    n += (unsigned)strlen(dir);
    memcpy(path + n, "/x", 3);
    return pc_show_cover(path, url, size);
}

/* The next step of tile i's cover: an album's cache file box-reduced to the tile's size, a playlist's one mosaic source, a show's picture file; else the placeholder. */
static void pn_make(unsigned i) {
    grid_tile_t *t = &pn.g.tiles[i];
    plc_t pc;
    int again = pn.tagain[i];
    if (again) {
        grid_free_art(t);
        t->art = t->qi = t->qok = 0;
        pn.tagain[i] = pn.tph[i] = 0;
    }
    if (pn_mosaic(pn.tkind[i]) && !t->qi) pn.thas[i] = (char)pn_files(t);
    if (pn.tkind[i] == 'p' && pn.tcov[i] && plc_get((int)pn.ent[i].key, pn.ent[i].name, &pc))
        grid_plc(&pn.g, t, &pc);
    else if (pn.tkind[i] == 'p')
        grid_mosaic(&pn.g, t, pn.tmp);
    else if (pn.tkind[i] ==
             'f') { /* the mosaic of its albums; no cover (or none that decodes): the folder placeholder */
        if (pn.tck[i][0]) grid_mosaic(&pn.g, t, pn.tmp);
    } else if (pn.tkind[i] == 'r')
        pn_artist_art(i);
    else if (
        pn.tkind[i] ==
        'c') { /* the show's own picture (decoded now, one a tick); none, or one that does not decode: the shared placeholder */
        char url[PC_FILE * 2 + 60];
        pin_t e;
        grid_art_url(&pn.g, t, pn_pin_of((int)i, &e) ? pn_show_url(e.path, url, sizeof url) : (const char *)0);
    } else
        grid_art(&pn.g, t);
    while (again && !t->art) grid_mosaic(&pn.g, t, pn.tmp); /* all its quarters now: it showed a cover a moment ago */
    if (pn.tkind[i] == 'f' && t->art != 1 && !t->bmp) grid_art_res(&pn.g, t, GRID_FOLDER);
    if (t->art != 1 && !pn.g.placeholder)
        grid_placeholder(
            &pn.g); /* one bitmap shared by the tiles without a cover (a mosaic's unfinished tile shows it too) */
    lvhome_changed();
}

static int pn_next(void) {
    unsigned i;
    if (!pn.shown || !pn.g.tiles) return -1; /* a section that is not shown needs no covers */
    for (i = 0; i < PIN_MAX; ++i)
        if (pn.g.tiles[i].album && (!pn.g.tiles[i].art || pn.tagain[i])) return (int)i;
    return -1;
}

/* The timer: a one-shot after start, then one step per tick until none is left */
static void pn_unarm(void) { m1_timer_stop(&pn.timer); }

static int pn_work(void) {
    int i = pn_next();
    if (i >= 0) pn_make((unsigned)i);
    return pn_next() >= 0;
}

static int pn_dark(const void *timer);

static int pn_tick(const void *timer) {
    (void)timer;
    if (!pn.win || !pn.fg) {
        pn.timer = 0;
        return RET_OK;
    }
    if (!m1_screen_lit()) {
        pn.timer = timer_add(pn_dark, (void *)0, POD_DARK_MS);
        return RET_OK;
    }
    if (lvh_busy()) return RET_REPEAT;
    if (!pn_work()) {
        pn.timer = 0;
        return RET_OK;
    } /* nothing left: the timer ends with the return */
    return RET_REPEAT;
}

static int pn_dark(const void *timer) {
    (void)timer;
    pn.timer = 0;
    if (!pn.win || !pn.fg) return RET_OK;
    if (!m1_screen_lit()) {
        pn.timer = timer_add(pn_dark, (void *)0, POD_DARK_MS);
    } else if (pn_next() >= 0) {
        pn.timer = timer_add(pn_tick, (void *)0, PIN_TICK_MS);
        if (pn.timer && !pn_work()) pn_unarm();
    }
    return RET_OK;
}

static int pn_first(const void *timer) {
    (void)timer;
    pn.timer = 0; /* this one ends with the return */
    if (!pn.win || !pn.fg) return RET_OK;
    if (lvh_busy()) {
        pn.timer = timer_add(pn_first, (void *)0, 100);
        return RET_OK;
    }
    pn.warm = 1;
    if (pn_next() < 0) return RET_OK;
    if (!m1_screen_lit())
        pn.timer = timer_add(pn_dark, (void *)0, POD_DARK_MS);
    else {
        pn.timer = timer_add(pn_tick, (void *)0, PIN_TICK_MS);
        if (pn.timer && !pn_work()) pn_unarm();
    }
    return RET_OK;
}

/* Arms the timer when a tile waits for its cover and none runs: the one-shot before the first work, then the tick itself. */
static void pn_kick(void) {
    if (pn.timer || !pn.win || !pn.fg || pn_next() < 0) return;
    pn.timer = pn.warm ? timer_add(pn_tick, (void *)0, PIN_TICK_MS) : timer_add(pn_first, (void *)0, PIN_FIRST_MS);
}

/* The section as the file says */
static void pn_apply(void) {
    int want = pn.n > 0;
    pn_tiles();
    pn.shown = want;
    lvhome_changed();
    if (want) pn_kick();
}

void pins_refresh(void) {
    pin_t e;
    int i;
    if (!pn.win || !pn.fg || !pn.shown || !pn.g.tiles) return;
    for (i = 0; i < PIN_MAX; ++i)
        if (pn.tkind[i] != 'c' && pn_pin_of(i, &e)) /* (a show's picture is not the cover build's) */
            pn_retry((unsigned)i, &e);
    pn_kick();
}

int pins_rows(void *albums, unsigned *rows) {
    int at[PINS_ROWS], n = 0;
    unsigned count = albums ? deque_size(albums) : 0, i, k;
    for (k = 0; k < PINS_ROWS; ++k) at[k] = -1;
    for (i = 0; pn.win && pn.n && i < count; ++i) {
        unsigned key = cc_album_key(deque_at(albums, i));
        for (k = 0; key && k < 4 * pn.n; ++k) {
            const pin_t *e = &pn.ent[k / 4];
            if (at[k] < 0 && e->kind != 'r' && e->kind != 'c' && !pn.tcov[k / 4] && e->ck[k % 4] == key) at[k] = (int)i;
        }
    }
    for (k = 0; k < PINS_ROWS; ++k)
        if (at[k] >= 0) rows[n++] = (unsigned)at[k];
    return n;
}

/* The library: finding the pinned item, opening it, playing it */
/* The stock row of the album in a stock album list: by the cover key, else the title (ASCII case aside; the "Unknown Album" row never), else the track path. -1 when none. A song's album is
 * first looked for by what its own library record has now (rtitle, "" for none; `untagged`: the record has no album tag, so its album is the "Unknown Album" row, REC_ID -1): the album's representative track
 * and cover key change when the library does, the song's file does not. */
static int pn_find(void *albums, const pin_t *e, const char *rtitle, int untagged) {
    unsigned n = deque_size(albums), i;
    for (i = 0; untagged && i < n; ++i)
        if (*(int *)((char *)deque_at(albums, i) + REC_ID) == -1) return (int)i;
    for (i = 0; *rtitle && i < n; ++i) {
        void *r = deque_at(albums, i);
        if (*(int *)((char *)r + REC_ID) != -1 && !cc_nocase(cc_str(r, REC_ALBUM), rtitle)) return (int)i;
    }
    for (i = 0; i < n; ++i)
        if (cc_album_key(deque_at(albums, i)) == e->ck[0]) return (int)i;
    for (i = 0; e->kind == 'a' && i < n; ++i) { /* (a song's name is its title, not its album's) */
        void *r = deque_at(albums, i);
        if (*(int *)((char *)r + REC_ID) != -1 && !cc_nocase(cc_str(r, REC_ALBUM), e->name)) return (int)i;
    }
    for (i = 0; *e->path && i < n; ++i)
        if (!strcmp(cc_str(deque_at(albums, i), REC_PATH), e->path)) return (int)i;
    return -1;
}

#define PN_TAG 512 /* room for an album tag (the whole tag is compared: a cut one would match nothing) */

/* The album tag the library has for the song now (`select * from songtable where fileurl='<path>'`, the rows of a CUE image told apart by their start: one query as the Folders page's covers
 * make it, *pdeq_showlist untouched), whole, into out (PN_TAG bytes). 1 when the library has the record (out is "" when it has no album tag: the Unknown Album row), 0 when it has none (no row, a failed query, a path that does not
 * fit, a tag longer than out: nothing is told). */
static int pn_song_album(const pin_t *e, char *out) {
    static const char head[] = "select * from songtable where fileurl='";
    char sql[2 * PIN_PATH + sizeof head + 2], *o = sql;
    const char *p;
    void *dq = (void *)0;
    unsigned i, rows, len;
    int found = 0;
    *out = 0;
    memcpy(o, head, sizeof head - 1), o += sizeof head - 1;
    for (p = e->path; *p; ++p) {
        if (*p == '\'') *o++ = '\'';
        *o++ = *p;
    }
    *o++ = '\'';
    *o = 0;
    if (toolsQueryDbTable(STOCK_DB_PATH, sql, STOCK_SONG_ROW, 0) >= 0) dq = *(void **)PDEQ_TOOLS_TMP;
    rows = dq ? deque_size(dq) : 0;
    for (i = 0; i < rows; ++i) {
        void *r = deque_at(dq, i);
        if (strcmp(cc_str(r, REC_PATH), e->path) || pn_start(I(r, REC_CUE_START)) != e->start) continue;
        p = cc_str(r, REC_ALBUM);
        for (len = 0; p[len] && len < PN_TAG; ++len) out[len] = p[len];
        if (len < PN_TAG)
            out[len] = 0, found = 1;
        else
            *out = 0;
        break;
    }
    if (dq) deque_clear(dq);
    return found;
}

/* The playlist's row in the stock list *pdeq_playlist (id and name as pinned), loaded now; -1 when it is not there, -2 when the list could not be told (empty or failed). */
static int pn_pl_find(const pin_t *e) {
    void *list;
    unsigned n, i;
    char name[PIN_STR];
    if (loadLocalClassList(CLASS_PLAYLISTS) <= 0) return -2;
    list = *(void **)PDEQ_PLAYLIST;
    n = list ? deque_size(list) : 0;
    for (i = 0; i < n; ++i) {
        void *r = deque_at(list, i);
        pn_copy(name, sizeof name, cc_str(r, REC_TITLE));
        if (I(r, REC_DISC) == (int)e->key && !strcmp(name, e->name)) return (int)i;
    }
    return n ? -1 : -2;
}

/* The sheet's Unpin: the user asked, so a file that cannot be written says "Can't update pins" and the tile stays. */
static void pn_remove(char kind, unsigned key) {
    pn_unpin(kind, key, (const char *)0, 1);
    if (pn.win && pn.fg) pn_apply();
}

/* Our album page on the album (the Albums grid's own sequence). Not in the list, or no list (empty or failed: not told apart): "Not found", the pin stays (only the user unpins: a library
 * mid-scan lists fewer). */
static void pn_open_album(const pin_t *e) {
    void *albums = cc_albums();
    int row;
    if (!albums) {
        pod_toast(TR("Not found"));
        return;
    }
    row = pn_find(albums, e, "", 0);
    deque_destroy(albums);
    if (row >= 0)
        cc_open_album((void *)0, 0, row);
    else
        pod_toast(TR("Not found"));
}

/* Our Songs page on the playlist, as the Playlists page's tap opens it; the stock page if ours will not open. Not in the list, or no list (empty or failed): "Not found", the pin stays. */
static void pn_open_playlist(const pin_t *e) {
    if (pn_pl_find(e) < 0) {
        pod_toast(TR("Not found"));
        return;
    }
    if (songs_open_playlist((int)e->key, e->name) != -1) return;
    snprintf((char *)NAV_TITLE, 0x200, "%s", e->name);
    *(int *)(CLASSINFO + CLASSINFO_ARG) = (int)e->key;
    navigator_to_with_context("allmusic_page", (const void *)CLASS_PLAYLIST_SONGS);
}

/* The artist's row as the Artists page lists it (artists_find) in the list the pin was made from (0 Artists, 1 Album Artists; an old line has none: the list shown now, then the other), one-row deque to
 * destroy. The stock artist_type is left at the list the row came from (the stock queries that follow, the artist's albums and songs, read it) and *prev is what it was: pn_scope_end puts it back.
 * NULL when no list shows the artist as a row of its own now (gone, Split Artists turned on since, the library mid-scan or unreadable): the caller says so and the pin stays. */
static void *pn_artist_row(const pin_t *e, int *prev) {
    int cur = pn_type(), sc = e->path[0] == '1' ? 1 : e->path[0] == '0' ? 0 : -1, k, t;
    void *one = (void *)0;
    *prev = cur;
    for (k = 0; k < (sc < 0 ? 2 : 1) && !one; ++k) {
        t = sc >= 0 ? sc : k ? !cur : cur;
        if (t != pn_type()) {
            *(volatile int *)ARTIST_TYPE = t;
            *(volatile unsigned char *)ARTIST_RELOAD = 1; /* (as the Show group does: the stock list is built again) */
        }
        one = artists_find(e->name);
        if (one &&
            cc_nocase(
                cc_str(deque_at(one, 0), REC_TITLE),
                e->name)) { /* Split Artists turned on since the pin: artists_find splits the name and answers with its first one ("Lead; Guest" gives Lead's row), not the artist the tile names */
            deque_destroy(one);
            one = (void *)0;
        }
    }
    if (!one && pn_type() != cur) { /* nothing found: back to the list shown */
        *(volatile int *)ARTIST_TYPE = cur;
        *(volatile unsigned char *)ARTIST_RELOAD = 1;
    }
    return one;
}

/* Gives the stock artist_type back after a play (the artist's list is not the user's choice of what the Artists page shows). */
static void pn_scope_end(int prev) {
    if (pn_type() == prev) return;
    *(volatile int *)ARTIST_TYPE = prev;
    *(volatile unsigned char *)ARTIST_RELOAD = 1;
}

/* Our Albums page on the artist, as a tap on the Artists row (Cover Flow if that window will not open). The page reads its albums by the stock artist_type each time it loads, so a pin made in
 * the other list switches the setting to its own, as the Show group does (saved, the Artists page follows). No row: "Not found", the pin stays. */
static void pn_open_artist(const pin_t *e) {
    int prev;
    void *one = pn_artist_row(e, &prev);
    if (!one) {
        pod_toast(TR("Not found"));
        return;
    }
    if (pn_type() != prev) write_int_config(pn_type(), "PLAYSET", "ARTISTTYPE");
    if (albums_open_artist(one, 0, CLASS_ARTISTS) == -1) coverflow_artist(one, 0, CLASS_ARTISTS);
    deque_destroy(one);
}

/* All the artist's songs, in order or shuffled: the scoped Albums page's Play and Shuffle (songs_play_artist), read in the list the pin was made from. No row or no play: "Can't play", the pin stays. */
static void pn_play_artist(const pin_t *e, int how) {
    int prev, r = -1;
    void *one = pn_artist_row(e, &prev);
    if (one) {
        r = songs_play_artist(deque_at(one, 0), CLASS_ARTISTS, how);
        deque_destroy(one);
        pn_scope_end(prev);
    }
    if (r < 0) pod_toast(TR("Can't play"));
}

/* The Folders page at the folder, as a tap on the tile (patch/folders.c folders_open_pin). A folder that is not there: "Not found", the pin stays. */
static void pn_open_folder(const pin_t *e) {
    if (folders_open_pin(e->path) < 0) pod_toast(TR("Not found"));
}

/* The Podcasts page at the show's page, as a tap on the tile (patch/podcasts.c podcasts_open_show). A show that is not on the card: "Not found", the pin stays. */
static void pn_open_show(const pin_t *e) {
    if (podcasts_open_show(e->key) < 0) pod_toast(TR("Not found"));
}

/* A row of a folder's sheet: Play, Shuffle (the folder's direct audio files, folders_play_pin; "Can't play" when it cannot), Play Next, Play After (the same files via upnext_add; "No music in this folder" when there are none). */
static void pn_folder_run(const pin_t *e, int act) {
    unsigned n;
    void *files;
    int r;
    if (act == RMA_PLAY || act == RMA_SHUFFLE) {
        if (folders_play_pin(e->path, act == RMA_SHUFFLE) < 0) pod_toast(TR("Can't play"));
        return;
    }
    if (act != RMA_NEXT && act != RMA_AFTER) return;
    files = folders_pin_files(e->path, &n);
    if (!files) {
        pod_toast(TR("No music in this folder"));
        return;
    }
    r = upnext_add(files, act == RMA_AFTER);
    deque_destroy(files);
    rowmenu_upnext_toast(r, act == RMA_AFTER);
}

/* Loads the album's tracks into *PDEQ_SHOWLIST in album order (disc, then track): the stock album list, loadAlbumdetailList on the matched row, loadLocalClassList on the class it leaves.
 * NULL when the album is not in the library or has no tracks. */
static void *pn_album_tracks(const pin_t *e, const char *rtitle, int untagged, int *cls_out) {
    void *list;
    int at, cls;
    loadAlbumList(CLASS_ALBUMS, (void *)0);
    list = *(void **)PDEQ_SHOWLIST;
    at = list ? pn_find(list, e, rtitle, untagged) : -1;
    if (at < 0) return (void *)0;
    loadAlbumdetailList(CLASS_ALBUMS, deque_at(list, (unsigned)at));
    cls = *(int *)CLASSINFO;
    if (loadLocalClassList(cls) <= 0) return (void *)0;
    list = *(void **)PDEQ_SHOWLIST;
    if (!list || !deque_size(list)) return (void *)0;
    if (cls_out) *cls_out = cls;
    return list;
}

/* The whole album as the queue, from the first song (SO_IN_ORDER) or a random one in the stock Shuffle mode (SO_SHUFFLE), then Now Playing: the album page's Play pill and
 * Shuffle disc (patch/lvalbum.c) without the page: the stock album list, loadAlbumdetailList on the row, loadLocalClassList on the class it leaves, so_play. */
static int pn_play_album(const pin_t *e, int how) {
    void *list;
    int cls = 0, from = how == SO_SHUFFLE ? -1 : 0;
    unsigned i, n;
    char rtitle[PN_TAG];
    int untagged = 0;
    rtitle[0] = 0;
    if (e->kind == 's') /* (before the album list: the query leaves *pdeq_showlist alone either way) */
        untagged = pn_song_album(e, rtitle) && !*rtitle;
    list = pn_album_tracks(e, rtitle, untagged, &cls);
    if (!list) return -1;
    if (e->kind == 's') { /* a song: the album from that track on, as a tap on the track of the album page */
        n = deque_size(list);
        for (i = 0; i < n && (strcmp(cc_str(deque_at(list, i), REC_PATH), e->path) ||
                              pn_start(I(deque_at(list, i), REC_CUE_START)) != e->start);
             ++i) { /* the path and the CUE start: a CUE image's tracks share the file */
        }
        if (i == n) return -1;
        from = (int)i;
    }
    *(int *)G_CLASS_TYPE = cls;
    so_play(cls, list, from, how, pod_open_player);
    return 0;
}

/* Adds every track of the album in order to the playing queue (Play Next: after == 0; Play After: after != 0) via upnext_add and toasts the outcome.
 * When the library has no such album (or no tracks), toasts "Not found" and returns 0. */
static int pn_queue_album(const pin_t *e, int after) {
    void *list = pn_album_tracks(e, "", 0, (int *)0);
    int r;
    if (!list) {
        pod_toast(TR("Not found"));
        return 0;
    }
    r = upnext_add(list, after);
    rowmenu_upnext_toast(r, after);
    return r;
}

/* The whole album to a playlist: its tracks (pn_album_tracks, in *PDEQ_SHOWLIST) all marked, our picker over the page (patch/picker.c, which copies the list and the marks). */
static void pn_add_album(const pin_t *e) {
    int cls = 0;
    unsigned n, bytes;
    unsigned char *sel;
    void *list = pn_album_tracks(e, "", 0, &cls);
    if (!list) {
        pod_toast(TR("Not found"));
        return;
    }
    n = deque_size(list), bytes = (n + 7) / 8;
    sel = (unsigned char *)calloc(bytes, 1);
    if (sel) memset(sel, 0xff, bytes); /* (the bits past n are never read: so_selection stops at the count) */
    if (!sel || picker_open(cls, n, sel) < 0) pod_toast(TR("msg_addfailed"));
    free(sel);
}

/* An album of the library as a pin (kind 'a', its cover key, title and a track path) for the album actions without a pin. */
static void pn_album_of(pin_t *e, const char *album, unsigned ckey, const char *path) {
    memset(e, 0, sizeof *e);
    e->kind = 'a';
    e->ck[0] = ckey;
    pn_copy(e->name, sizeof e->name, album);
    pn_copy(e->path, sizeof e->path, path ? path : "");
}

void pins_album_act(const char *album, unsigned ckey, const char *path, int act) {
    pin_t e;
    if (!album || !*album) return;
    if (act == RMA_PIN) {
        if (pins_has_album(album))
            pins_unpin_album(album);
        else
            pins_pin_album(album, ckey, path);
        return;
    }
    pn_album_of(&e, album, ckey, path);
    if (act == RMA_ADD)
        pn_add_album(&e);
    else if (act == RMA_NEXT || act == RMA_AFTER)
        pn_queue_album(&e, act == RMA_AFTER);
    else if (pn_play_album(&e, act == RMA_SHUFFLE ? SO_SHUFFLE : SO_IN_ORDER) < 0)
        pod_toast(TR("Can't play"));
}

/* 1 when the card is in and the file is positively not there (ENOENT, ENOTDIR); 0 when it opens, or when it fails for another reason (EIO, a card that is busy: the file may well be there). */
static int pn_missing(const char *path) {
    int fd;
    if (!so_card()) return 0; /* no card in: nothing is told (the files are not gone) */
    fd = open(path, O_RDONLY, 0);
    if (fd >= 0) {
        close(fd);
        return 0;
    }
    return pn_absent();
}

/* A song tile's tap and Play: the album from the pinned track on. A file that is gone (the card is in) says so, one that fails to open for another reason or an album the library cannot find
 * says "Can't play"; the pin stays either way (only the user unpins). */
static void pn_play_song(const pin_t *e) {
    if (so_card() && pn_missing(e->path)) {
        pod_toast(so_missing());
        return;
    }
    if (pn_play_album(e, SO_IN_ORDER) < 0) pod_toast(TR("Can't play"));
}

/* The playlist's songs in *PDEQ_SHOWLIST (the Songs page's list: classinfo[1] the playlist id, loadLocalClassList). NULL when it is not in the list, has no list (empty or failed) or no songs. */
static void *pn_playlist_tracks(const pin_t *e) {
    void *list;
    if (pn_pl_find(e) < 0) return (void *)0;
    *(int *)(CLASSINFO + CLASSINFO_ARG) = (int)e->key;
    if (loadLocalClassList(CLASS_PLAYLIST_SONGS) <= 0) return (void *)0;
    list = *(void **)PDEQ_SHOWLIST;
    if (!list || !deque_size(list)) return (void *)0;
    return list;
}

/* The whole playlist the same way (the Songs page's Play and Shuffle: so_play on pn_playlist_tracks). -1 when nothing plays: not in the list, no list (empty or failed), no songs. */
static int pn_start_playlist(const pin_t *e, int how, so_open_fn open) { /* 1: so_play started nothing */
    void *list = pn_playlist_tracks(e);
    if (!list) return -1;
    *(int *)G_CLASS_TYPE = CLASS_PLAYLIST_SONGS;
    if (so_play(CLASS_PLAYLIST_SONGS, list, how == SO_SHUFFLE ? -1 : 0, how, open) != 0)
        return 1; /* so_play said why */
    plm_played((int)e->key, e->name); /* its Last Played (patch/plmeta.c) */
    return 0;
}
static int pn_play_playlist(const pin_t *e, int how) { return pn_start_playlist(e, how, pod_open_player) < 0 ? -1 : 0; }

/* The playlist's songs in order to the playing queue (Play Next: after == 0; Play After: after != 0), as pn_queue_album ("Not found" when the playlist is gone or empty). */
static int pn_queue_playlist(const pin_t *e, int after) {
    void *list = pn_playlist_tracks(e);
    int r;
    if (!list) {
        pod_toast(TR("Not found"));
        return 0;
    }
    r = upnext_add(list, after);
    rowmenu_upnext_toast(r, after);
    return r;
}

/* The whole playlist to another playlist: its songs all marked, our picker over the page, as pn_add_album. */
static void pn_add_playlist(const pin_t *e) {
    unsigned n, bytes;
    unsigned char *sel;
    void *list = pn_playlist_tracks(e);
    if (!list) {
        pod_toast(TR("Not found"));
        return;
    }
    n = deque_size(list), bytes = (n + 7) / 8;
    sel = (unsigned char *)calloc(bytes, 1);
    if (sel) memset(sel, 0xff, bytes);
    if (!sel || picker_open(CLASS_PLAYLIST_SONGS, n, sel) < 0) pod_toast(TR("msg_addfailed"));
    free(sel);
}

/* The playlist `id` called `name` as a pin (kind 'p') for the playlist actions without a pin. */
static void pn_playlist_of(pin_t *e, int id, const char *name) {
    memset(e, 0, sizeof *e);
    e->kind = 'p';
    e->key = (unsigned)id;
    pn_copy(e->name, sizeof e->name, name ? name : "");
}

/* One act of a playlist sheet (RMA_*; the sheet has closed) on a pin: Add to Playlist, Play Next / Play After, else Play / Shuffle ("Can't play" when nothing plays). */
static void pn_playlist_run(const pin_t *e, int act) {
    if (act == RMA_ADD)
        pn_add_playlist(e);
    else if (act == RMA_NEXT || act == RMA_AFTER)
        pn_queue_playlist(e, act == RMA_AFTER);
    else if (pn_play_playlist(e, act == RMA_SHUFFLE ? SO_SHUFFLE : SO_IN_ORDER) < 0)
        pod_toast(TR("Can't play")); /* not in the library now (or it could not be read): the pin stays */
}

int pins_start_playlist(int id, const char *name, int how, so_open_fn open) {
    pin_t e;
    pn_playlist_of(&e, id, name);
    return pn_start_playlist(&e, how, open);
}

void pins_playlist_act(int id, const char *name, int act) {
    pin_t e;
    if (act == RMA_PIN) return;
    pn_playlist_of(&e, id, name);
    pn_playlist_run(&e, act);
}

/* Once, the first to-foreground after PIN_CHECK_MS: an album pin whose row now has another cover key takes it (as Recently Played re-keys). Nothing is ever dropped here: the library can be
 * mid-scan (Auto Update rebuilds songtable after a card insert or a USB transfer, and a list read then is short) or unreadable, so a pin leaves only by the user's Unpin. */
static void pn_check(void) {
    void *albums = (void *)0;
    pin_t old[PIN_MAX];
    unsigned i, changed = 0;
    if (pn_load() < 0) return; /* an unreadable file is not checked (nor written): the next to-foreground tries again */
    pn.checked = 1;
    for (i = 0; i < pn.n && pn.ent[i].kind != 'a'; ++i) {
    }
    if (i == pn.n || !(albums = cc_albums())) return;
    memcpy(old, pn.ent, sizeof old);
    for (i = 0; i < pn.n; ++i) {
        pin_t *e = &pn.ent[i];
        int at;
        if (e->kind != 'a' || (at = pn_find(albums, e, "", 0)) < 0) continue;
        if (cc_album_key(deque_at(albums, (unsigned)at)) != e->ck[0]) {
            e->ck[0] = cc_album_key(deque_at(albums, (unsigned)at));
            changed = 1;
        }
    }
    deque_destroy(albums);
    if (changed && pn_save() != 0)
        memcpy(pn.ent, old, sizeof old); /* not written: the list is the file's still (the next menu checks again) */
}

/* Tile actions */
/* The pin tile i was made for, copied (the file may have been read again since). 0 when it is not there any more. */
static int pn_pin_of(int i, pin_t *out) {
    int at;
    if (i < 0 || i >= PIN_MAX) return 0;
    at = pn_at(pn.tkind[i], pn.tkey[i]);
    if (at < 0) return 0;
    memcpy(out, &pn.ent[at], sizeof *out);
    return 1;
}

static void pn_open(int i) {
    pin_t e;
    if (i >= 0 && i < PIN_MAX && pn.tkind[i] == 'c' && pins_heal_shows() && pn.win)
        pn_apply(); /* (a renamed show's pin follows it) */
    if (!pn_pin_of(i, &e)) return;
    if (e.kind == 'a')
        pn_open_album(&e);
    else if (e.kind == 's')
        pn_play_song(&e);
    else if (e.kind == 'r')
        pn_open_artist(&e);
    else if (e.kind == 'f')
        pn_open_folder(&e);
    else if (e.kind == 'c')
        pn_open_show(&e);
    else
        pn_open_playlist(&e);
}

/* A row of the long press sheet (the sheet has closed): Play, Shuffle, (Add to Playlist, Play Next, Play After for an album or a playlist), Unpin for the tile it was opened on. */
static void pn_sheet(int tile, int act) {
    pin_t e;
    if (tile >= 0 && tile < PIN_MAX && pn.tkind[tile] == 'c' && pins_heal_shows() && pn.win) pn_apply();
    if (!pn_pin_of(tile, &e)) return;
    if (act == RMA_PIN) {
        pn_remove(e.kind, e.key);
        return;
    }
    if (e.kind == 's') { /* a song's sheet: Play | Unpin Song */
        pn_play_song(&e);
        return;
    }
    if (e.kind == 'a') {
        if (act == RMA_ADD)
            pn_add_album(&e);
        else if (act == RMA_NEXT || act == RMA_AFTER)
            pn_queue_album(&e, act == RMA_AFTER);
        else if (pn_play_album(&e, act == RMA_SHUFFLE ? SO_SHUFFLE : SO_IN_ORDER) < 0)
            pod_toast(TR("Can't play")); /* not in the library now (or it could not be read): the pin stays */
        return;
    }
    if (e.kind == 'r') {
        pn_play_artist(&e, act == RMA_SHUFFLE ? SO_SHUFFLE : SO_IN_ORDER);
        return;
    }
    if (e.kind == 'f') {
        pn_folder_run(&e, act);
        return;
    }
    if (e.kind == 'c') { /* Play Latest */
        if (podcasts_play_latest(e.key) < 0) pod_toast(TR("Can't play"));
        return;
    }
    pn_playlist_run(&e, act);
}

static int pn_rows_of(rowmenu_row_t *out, const rowmenu_row_t *rows, int n) {
    memcpy(out, rows, (unsigned)n * sizeof *rows);
    return n;
}

/* The sheet's rows for tile `row`, by its type: an album has the album sheet (Play, Shuffle | Unpin Album, Add to Playlist | Play Next, Play After), a playlist the same with Unpin Playlist, an artist
 * Play, Shuffle | Unpin Artist, a song Play | Unpin Song, a show Play Latest | Unpin Show; a folder Play, Shuffle | Unpin Folder | Play Next, Play After when it has files (and the queue takes them),
 * else Unpin Folder alone. */
static int pn_rows(int row, rowmenu_row_t out[RM_ROWS + RM_HAIRS]) {
    const rowmenu_row_t song[] = {{"Play", "rm_ic_pplay", RMA_PLAY}, RM_GROUP, {"Unpin Song", "rm_ic_unpin", RMA_PIN}};
    const rowmenu_row_t artist[] = {{"Play", "rm_ic_pplay", RMA_PLAY},
                                    {"Shuffle", "rm_ic_pshuffle", RMA_SHUFFLE},
                                    RM_GROUP,
                                    {"Unpin Artist", "rm_ic_unpin", RMA_PIN}};
    const rowmenu_row_t folder[] = {{"Play", "rm_ic_pplay", RMA_PLAY},
                                    {"Shuffle", "rm_ic_pshuffle", RMA_SHUFFLE},
                                    RM_GROUP,
                                    {"Unpin Folder", "rm_ic_unpin", RMA_PIN},
                                    RM_GROUP,
                                    {"Play Next", "rm_ic_next", RMA_NEXT},
                                    {"Play After", "rm_ic_after", RMA_AFTER}};
    const rowmenu_row_t show[] = {
        {"Play Latest", "rm_ic_pplay", RMA_PLAY}, RM_GROUP, {"Unpin Show", "rm_ic_unpin", RMA_PIN}};
    pin_t e;
    unsigned n = 0;
    void *files;
    switch (pn.tkind[row]) {
    case 'a':
        return rowmenu_album_rows(1, out);
    case 'p':
        return rowmenu_playlist_rows(1, out);
    case 's':
        return pn_rows_of(out, song, 3);
    case 'c':
        return pn_rows_of(out, show, 3);
    case 'f':
        files = pn_pin_of(row, &e) ? folders_pin_files(e.path, &n) : (void *)0;
        if (!files) return pn_rows_of(out, folder + 3, 1);
        deque_destroy(files);
        return pn_rows_of(out, folder, upnext_refusal() ? 4 : 7);
    default:
        return pn_rows_of(out, artist, 4);
    }
}

/* The new order on release: tile `from` to slot `to`, saved; a failed save puts the old order back. */
static void pn_commit(int from, int to) {
    pin_t old[PIN_MAX], tmp;
    int at;
    unsigned k;
    if (from < 0 || from >= PIN_MAX || to < 0) return;
    pn_load(); /* the file as it is: the lifted tile by its pin */
    at = pn_at(pn.tkind[from], pn.tkey[from]);
    if (at >= 0 && to >= (int)pn.n) to = (int)pn.n - 1;
    if (at >= 0 && to != at) {
        memcpy(old, pn.ent, sizeof old);
        memcpy(&tmp, &pn.ent[at], sizeof tmp);
        if (to > at)
            for (k = (unsigned)at; k < (unsigned)to; ++k) memcpy(&pn.ent[k], &pn.ent[k + 1], sizeof tmp);
        else
            for (k = (unsigned)at; k > (unsigned)to; --k) memcpy(&pn.ent[k], &pn.ent[k - 1], sizeof tmp);
        memcpy(&pn.ent[to], &tmp, sizeof tmp);
        if (pn_save() != 0) memcpy(pn.ent, old, sizeof old); /* not written: the old order stays */
    }
    pn_apply();
}

/* The window's events */
static void pn_stop(void) {
    pn_unarm();
    grid_free(&pn.g);
    free(pn.tmp);
    memset(&pn, 0, sizeof pn);
}

static int pn_on_destroy(void *ctx, void *e) {
    (void)e;
    if (ctx == pn.win) pn_stop(); /* an earlier window's end leaves the new one alone */
    return RET_OK;
}

static int pn_on_background(void *ctx, void *e) {
    (void)e;
    if (!pn.win || ctx != pn.win) return RET_OK;
    pn.fg = 0;
    pn_unarm();
    return RET_OK;
}

/* The menu is in front again: the file is read again and only the tiles whose pin changed are redone. */
static int pn_on_foreground(void *ctx, void *e) {
    (void)e;
    if (!pn.win || ctx != pn.win) return RET_OK;
    pn.fg = 1;
    if (!pn.checked && pn.n && (unsigned)time_now_ms() - pn.t0 >= PIN_CHECK_MS)
        pn_check(); /* once, never in the boot window */
    else
        pn_load();
    pn_apply();
    return RET_OK;
}

/* Home drawn by LVGL (patch/lvhome.c) */
void pins_home(lve_model *m) {
    int i;
    m->pins = pn.win && pn.shown && pn.g.tiles ? pn_cells() : 0;
    for (i = 0; i < m->pins; ++i) {
        m->cell[LVE_PINS + i].name = pn.ent[i].name;
        m->cell[LVE_PINS + i].named = pn.tkind[i] == 'p' && pn.g.tiles[i].nm && pn.g.tiles[i].art == 1;
    }
}

const unsigned *pins_home_pic(int i) { /* the tile's cover, else the placeholder; none before the tiles are made */
    const grid_tile_t *t = pn.g.tiles && i >= 0 && i < pn_cells() ? &pn.g.tiles[i] : (const grid_tile_t *)0;
    if (!t) return (const unsigned *)0;
    return lvh_pixels(t->art == 1 && t->bmp ? t->bmp : pn.g.placeholder);
}

int pins_home_kind(int i) { return i >= 0 && i < PIN_MAX ? pn.tkind[i] : 0; }
void pins_home_open(int i) { pn_open(i); }
int pins_home_rows(int i, rowmenu_row_t out[RM_ROWS + RM_HAIRS]) { return pins_home_kind(i) ? pn_rows(i, out) : 0; }
void pins_home_act(int i, int act) { pn_sheet(i, act); }
void pins_home_move(int from, int to) {
    if (pins_home_kind(from)) pn_commit(from, to);
}
void pins_home_warm(unsigned budget_ms) {
    unsigned t0, steps = 0;
    if (!pn.win || !pn.fg || !pn.shown || !m1_screen_lit()) return;
    t0 = (unsigned)time_now_ms();
    while (pn_next() >= 0 && steps < PIN_MAX * 4 && (unsigned)time_now_ms() - t0 < budget_ms) {
        pn_work();
        ++steps;
    }
    pn.warm = 1;
    pn_unarm();
    if (pn_next() >= 0) pn_kick();
}
void pins_home_over(int on) { (on ? pn_on_background : pn_on_foreground)(pn.win, (void *)0); }

/* Home is up (patch/lvhome.c). */
void pins_start(void *win) {
    if (!win) return;
    if (pn.win) pn_stop(); /* an earlier window that never said it was gone */
    pn.win = win;
    pn.fg = 1;
    if (!widget_on(win, EVT_DESTROY, pn_on_destroy, win) || !widget_on(win, EVT_WINDOW_TO_BG, pn_on_background, win) ||
        !widget_on(win, EVT_WINDOW_TO_FG, pn_on_foreground, win)) {
        pn_stop(); /* a handler that was registered finds no window of ours any more */
        return;
    }
    pn.timer = timer_add(pn_first, (void *)0, PIN_FIRST_MS);
    if (!pn.timer) {
        pn_stop();
        return;
    }
    pn.t0 = (unsigned)time_now_ms();
    if (!grid_init(&pn.g, win, PIN_MAX, PIN_COVER,
                   PIN_R)) { /* the grid's cells at the pins' size, the corners rounded (PIN_R px) */
        pn_stop();
        return;
    }
    grid_shape(
        &pn.g, PIN_COVER, PIN_R,
        1); /* the corners cut in the alpha, not blended into black: a lifted tile is drawn over its neighbours, and black corners (an artist's black square) would show there */
    pn.tmp = (unsigned *)calloc((PIN_COVER / 2) * (PIN_COVER / 2),
                                sizeof(unsigned)); /* (none: a mosaic is its first cover alone) */
    pn_load();
    pn_apply(); /* the section is up (with its names) from the first paint; the covers come with the ticks */
}
