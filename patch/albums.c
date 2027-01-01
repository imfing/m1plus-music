/* M1+ Music Albums and the album page: the openers the other pages call, and an artist's photo and its recheck. The pages
 * are patch/lvalbums.c and patch/lvalbum.c (docs/modules/albums.md, album-page.md).
 */
#include "offsets.inc"
#include "stock.h"
#include "home.h"
#include "scroll.h"
#include "covercache.h"
#include "common.h"
#include "grid.h"
#include "azlist.h"
#include "songops.h"
#include "libsrc.h"
#include "albums.h"
#include "artistphoto.h"
#include "entries.h"
#include "rowmenu.h"
#include "pins.h"
#include "tdsrc.h"
#include "sbsrc.h"
#include "lvtd.h"

/* An artist's page of the library (not a composer's, a source's or Unknown Artist's): the "..." card has Find Artist Photo. */
int albums_can_find(void *artist_row) {
    const char *name = cc_str(deque_at(artist_row, 0), REC_TITLE);
    return I(deque_at(artist_row, 0), REC_ID) != -1 && ap_key(name) && ap_key(name) != ap_key("Unknown Artist");
}

int albums_photo_url(void *artist_row, char *url) {
    int st = ap_lookup(cc_str(deque_at(artist_row, 0), REC_TITLE), AP_HEAD, url);
    return st == AP_PHOTO || st == AP_LEAD;
}

/* The artist's photo is looked at again by the cover worker (never the UI thread): once, after the page's own cover build, and only when the worker is free (otherwise Home's pass covers it). The albums' first
 * tracks are what the page has. The page's build timer polls it as it does the cover build. */
#define AL_RC_BUF 4096
int albums_recheck(void *albums, void *artist_row) {
    char *buf;
    unsigned i, n = 0;
    int started;
    buf = calloc(1, AL_RC_BUF);
    if (!buf) return 0;
    for (i = 0; i < (unsigned)deque_size(albums); ++i) {
        void *r = deque_at(albums, i);
        const char *path = r && I(r, REC_ID) != ID_ALL_SONGS ? cc_str(r, REC_PATH) : "";
        unsigned len = 0;
        while (path[len]) ++len;
        if (!len) continue;
        if (n + len + 2 > AL_RC_BUF) break;
        memcpy(buf + n, path, len);
        n += len;
        buf[n++] = '\n';
    }
    buf[n] = 0;
    started = n && ap_recheck(cc_str(deque_at(artist_row, 0), REC_TITLE), buf);
    free(buf);
    return started;
}

/* The menu's Albums row; a window that will not open leaves the stock Albums list. */
int albums_open(void) { return lvalbums_open() ? pod_home_open(HOME_ALBUM) : 0; }

int albums_open_src(const lib_src_t *src, void *artist) {
    if ((src == &lib_td || src == &lib_nd) && artist && !ls_is_feed(artist)) return lvtd_artist_open(src, artist);
    if (!src || src == &lib_stock) return artist ? lvalbums_artist_open(artist, CLASS_ARTISTS) : albums_open();
    return artist ? lvalbums_artist_open_src(src, artist) : lvalbums_open_src(src);
}

int albums_open_artist(void *artists, unsigned index, unsigned scope) {
    if (!artists || index >= deque_size(artists)) return -1;
    return lvalbums_artist_open(deque_at(artists, index), scope == CLASS_COMPOSERS ? CLASS_COMPOSERS : CLASS_ARTISTS);
}

int album_open(unsigned cls, void *row) { return lvalbum_open(cls, row); }

int album_open_src(const lib_src_t *src, unsigned cls, void *row) {
    return src && src != &lib_stock ? lvalbum_open_src(src, row) : album_open(cls, row);
}
