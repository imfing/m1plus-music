/* The track rows' "..." menu: Play Next, Play After, Add to Playlist, Favorite, Get Info (docs/modules/rowmenu.md).
 *
 * The rows a sheet has and what each one does. The page's view shows them (rowmenu_bind_view) and hands a tapped row back
 * (rowmenu_tap): Play Next / Play After run on a one-row deque holding a copy of the row's stSongInfo (upnext_add,
 * patch/upnext.c), Add to Playlist goes back to the page (its one-row selection and the picker). No hook, no timer.
 */
#include "offsets.inc"
#include "stock.h"
#include "home.h"
#include "common.h"
#include "covercache.h"
#include "palette.h"
#include "i18n.h"
#include "upnext.h"
#include "songinfo.h"
#include "albums.h"
#include "entries.h"
#include "sbsrc.h"
#include "tdsrc.h"
#include "lvtd.h"
#include "rowmenu.h"
#include "songops.h"
#include "pins.h"
#include "favset.h"

/* A glyph as a size x size bitmap: the image is white on transparent (cc_decode flattens it over black, so the red channel is
 * the coverage), the bitmap's alpha is that coverage and its colour rgb. */
void *rowmenu_make_bmp(void *win, const char *image, unsigned size, unsigned rgb) {
    unsigned *px, i;
    void *b = bitmap_create_ex(size, size, size * 4, BITMAP_RGBA8888);
    int ok;
    if (!b) return b;
    px = (unsigned *)bitmap_lock_buffer_for_write(b);
    if (!px || bitmap_get_line_length(b) != size * 4) {
        if (px) bitmap_unlock_buffer(b);
        bitmap_destroy(b);
        return (void *)0;
    }
    if (pal_light()) rgb = light_flip(rgb);
    ok = cc_decode(win, image, 1, size, pal_light() ? 3 : 1, px); /* (Light has the image dark: its alpha) */
    for (i = 0; ok && i < size * size; ++i) px[i] = (px[i] & 0xff) << 24 | rgb;
    bitmap_unlock_buffer(b);
    if (!ok) {
        bitmap_destroy(b);
        return (void *)0;
    }
    return b;
}

void rowmenu_close(rowmenu_t *rm) {
    if (rm->open) rm->show((const rowmenu_row_t *)0, 0, rm->popup);
    rm->open = 0;
    rm->add = (rowmenu_add_fn)0;
    rm->queue = (rowmenu_queue_fn)0;
    if (rm->rows) deque_destroy(rm->rows);
    rm->rows = (void *)0;
    rm->src = (const lib_src_t *)0;
}

/* The toast of each refusal, translated (UPNEXT_*, docs/modules/queue.md); keys in tools/pod_i18n.py. A row whose file is not found: "File not found" with the card
 * in, "Storage unavailable" without it (so_missing). */
static const char *rm_refusal(int r) {
    if (r == UPNEXT_MISSING) return so_missing();
    return TR(r == UPNEXT_STREAM    ? "Not available while streaming"
              : r == UPNEXT_FOLDER  ? "Not available for folder playback"
              : r == UPNEXT_PODCAST ? "Not available for podcasts"
              : r == UPNEXT_FULL    ? "Queue is full"
              : r == UPNEXT_MEMORY  ? "Not enough memory"
              : r == UPNEXT_DLNA    ? "Not available while DLNA is on"
                                    : "msg_addfailed"); /* UPNEXT_EMPTY: nothing to add (the stock "Adding Failed") */
}

void rowmenu_upnext_toast(int r, int after) {
    if (r == UPNEXT_ADDED)
        pod_toast(TR(after ? "Added to Queue" : "Playing Next"));
    else if (r < 0)
        pod_toast(rm_refusal(r)); /* (UPNEXT_STARTED: playback started, nothing to say and nothing to open) */
}

/* The stock star of a record turned over; returns how it was. */
static int rm_star(void *rec) {
    int was = checkFavExist(rec) != 0;
    if (was)
        deleteMusicFromFav(rec);
    else
        addMyFav(rec);
    fs_dirty(); /* (the page's row shows or loses its star) */
    return was;
}

static void rm_star_toast(int was, int now) {
    pod_toast(TR(now == was ? "msg_addfailed" : now ? "Added to Favorites" : "Removed from Favorites"));
}

void rowmenu_song_favorite(void *rec) {
    int was = rm_star(rec);
    rm_star_toast(was, checkFavExist(rec) != 0);
}

void rowmenu_song_next(void *rec) {
    void *rows = so_row_deque(rec);
    int r = rows ? upnext_add(rows, 0) : UPNEXT_EMPTY;
    if (rows) deque_destroy(rows);
    rowmenu_upnext_toast(r, 0);
}

/* Favorite / Undo Favorite: stock's own star calls (manage_myfav 0x4eff4c: checkFavExist, then deleteMusicFromFav or addMyFav, on the record; Now Playing's star and the Playlists page's Favorites
 * list read the same myfav table) on the row's copy. The answer is read again: a call that changed nothing is "Adding Failed". */
static void rm_favorite(rowmenu_t *rm) {
    void *rows = rm->rows, *rec = rows ? deque_at(rows, 0) : (void *)0;
    int was, now;
    if (!rec) {
        rowmenu_close(rm);
        return;
    }
    if (rm->src) { /* a source's track: its own star (the label the menu opened with says which way it goes), the row re-paints from the source's gen */
        const lib_src_t *src = rm->src;
        was = rm->fav;
        rm->rows =
            (void
                 *)0; /* the record lives until the act has read it (rowmenu_close would destroy it), like the download action */
        rowmenu_close(rm);
        ls_favorite(src, rec, was);
        deque_destroy(rows);
        return;
    }
    was = rm_star(rec);
    now = checkFavExist(rec) != 0;
    rowmenu_close(rm);
    rm_star_toast(was, now);
}

/* The third row of a source's sheet: Download, Cancel Download, Remove Download through the source (the row's state changes with its gen). */
static void rm_download(rowmenu_t *rm) {
    void *rows = rm->rows, *rec = rows ? deque_at(rows, 0) : (void *)0;
    const lib_src_t *src = rm->src;
    int what = rm->dl;
    rm->rows = (void *)0;
    rowmenu_close(rm);
    if (rec && src && src->act) {
        if (what == LS_ACT_DELETE_DL)
            ls_remove_dl(src, rec);
        else
            src->act(src, rec, what);
    }
    if (rows) deque_destroy(rows);
}

/* Play Next / Play After for a source's row: its queue record (a stream address or the local file) through upnext_add; an undownloaded DSD row asks to be downloaded instead. */
static void rm_queue_src(rowmenu_t *rm, int after) {
    void *rows = rm->rows, *rec = rows ? deque_at(rows, 0) : (void *)0, *q;
    const lib_src_t *src = rm->src;
    ls_row_t x;
    int r;
    rm->rows = (void *)0;
    rowmenu_close(rm);
    if (!rec || !src || !src->queue_row) {
        if (rows) deque_destroy(rows);
        return;
    }
    memset(&x, 0, sizeof x);
    if (src->row) src->row(src, rec, &x);
    if (x.dsd && x.dl != LS_DL_DONE) { /* DSD plays from the card only */
        ls_dsd_confirm(src, rows, 0);
        deque_destroy(rows);
        return;
    }
    q = src->queue_row(src, rec); /* (it shows why when it cannot) */
    deque_destroy(rows);
    if (!q) return;
    r = upnext_add(q, after);
    deque_destroy(q);
    rowmenu_upnext_toast(r, after);
}

/* Pin Song / Unpin Song on the row's copy. The pins' own toast says when six are pinned already. */
static void rm_pin_song(rowmenu_t *rm) {
    void *rows = rm->rows, *rec = rows ? deque_at(rows, 0) : (void *)0;
    if (rec) {
        if (pins_has_song(cc_str(rec, REC_PATH), I(rec, REC_CUE_START)))
            pins_unpin_song(cc_str(rec, REC_PATH), I(rec, REC_CUE_START));
        else
            pins_pin_song(rec);
    }
    rowmenu_close(rm);
}

/* Remove from Playlist: the page removes the row the copy is of (its own row id, not an index of a list that may have been read again), then the copy goes. */
static void rm_remove(rowmenu_t *rm) {
    void *rows = rm->rows, *rec = rows ? deque_at(rows, 0) : (void *)0;
    rowmenu_remove_fn fn = rm->rm_row ? rm->remove : (rowmenu_remove_fn)0;
    rm->rows = (void *)0;
    rowmenu_close(rm);
    if (rec && fn) fn(rec);
    if (rows) deque_destroy(rows);
}

/* Get Info: the page opens on the row's copy (it copies what it shows), then the copy goes. */
static void rm_info(rowmenu_t *rm) {
    void *rows = rm->rows, *rec = rows ? deque_at(rows, 0) : (void *)0;
    rm->rows = (void *)0;
    rowmenu_close(rm);
    if (rec) songinfo_open(rec);
    if (rows) deque_destroy(rows);
}

/* Add to Playlist for a server track: the picker of the user's own playlists there. */
static void rm_pl_add(rowmenu_t *rm) {
    void *rows = rm->rows, *rec = rows ? deque_at(rows, 0) : (void *)0;
    const lib_src_t *src = rm->src;
    char id[64];
    id[0] = 0;
    if (rec && ls_pl(src) && src->rec_id) snprintf(id, sizeof id, "%s", src->rec_id(src, rec));
    rm->rows = (void *)0;
    rowmenu_close(rm);
    if (rows) deque_destroy(rows);
    if (id[0]) ls_pl_pick(src, id, "");
}

/* Go to Track Radio for a server's track. */
static void rm_radio(rowmenu_t *rm) {
    void *rows = rm->rows, *rec = rows ? deque_at(rows, 0) : (void *)0;
    const lib_src_t *src = rm->src;
    char id[SBA_ID], title[SBA_TEXT];
    id[0] = title[0] = 0;
    if (rec && (src == &lib_td || src == &lib_nd) && src->rec_id) {
        snprintf(id, sizeof id, "%s", src->rec_id(src, rec));
        snprintf(title, sizeof title, "%s", cc_str(rec, REC_TITLE));
    }
    rm->rows = (void *)0;
    rowmenu_close(rm);
    if (rows) deque_destroy(rows);
    if (id[0]) {
        if (src == &lib_nd)
            sbs_open_radio(id, title);
        else
            tds_open_radio(0, id, title);
    }
}

/* Go to Album (artist=0) / Go to Artist (artist=1). */
static void rm_goto(rowmenu_t *rm, int artist) {
    void *rows = rm->rows, *rec = rows ? deque_at(rows, 0) : (void *)0, *d = (void *)0;
    const lib_src_t *src = rm->src;
    rm->rows = (void *)0;
    rowmenu_close(rm);
    if (rec && !src) {
        int ok = pm_goto_names(cc_str(rec, REC_ALBUM), cc_str(rec, REC_ARTIST), artist);
        deque_destroy(rows);
        if (!ok) pod_toast(TR("Not found"));
        return;
    }
    if (rec && src == &lib_td)
        d = artist ? tds_track_artist(rec) : tds_track_album(rec);
    else if (rec && src == &lib_nd)
        d = artist ? sbs_track_artist(rec) : sbs_track_album(rec);
    if (rows) deque_destroy(rows);
    if (!d) {
        pod_toast(TR("Not found"));
        return;
    }
    if (artist)
        albums_open_src(src, deque_at(d, 0));
    else
        album_open_src(src, 0, deque_at(d, 0));
    deque_destroy(d);
}

void rowmenu_tap(rowmenu_t *rm, int k) {
    if (!rm->open || k < 0 || k >= RM_SLOTS) return;
    if (rm->alt) { /* a page's own rows: the page does the act once the sheet is gone */
        rowmenu_queue_fn fn = rm->queue;
        int row = rm->row, act = rm->act[k];
        rowmenu_close(rm);
        if (fn) fn(row, act);
        return;
    }
    if (k == RM_REMOVE_ROW) {
        rm_remove(rm);
    } else if (k == RM_TD_ADD_ROW) {
        rm_pl_add(rm);
    } else if (k == RM_RADIO_ROW) {
        rm_radio(rm);
    } else if (k == RM_ALBUM_ROW || k == RM_ARTIST_ROW) {
        rm_goto(rm, k == RM_ARTIST_ROW);
    } else if (k == RM_PIN_ROW) {
        if (rm->pin) rm_pin_song(rm);
    } else if (rm->src && k == 2) {
        rm_download(rm);
    } else if (rm->src && k < 2) {
        rm_queue_src(rm, k);
    } else if (k == 3) {
        rm_favorite(rm);
    } else if (k == 4) {
        rm_info(rm);
    } else if (k == 2) { /* Add to Playlist: the page's one-row selection and picker, once the menu is gone */
        rowmenu_add_fn add = rm->add;
        int row = rm->row;
        rowmenu_close(rm);
        if (add) add(row);
    } else { /* Play Next / Play After: the row's copy through upnext_add, the deque destroyed, the menu closed, then the toast */
        void *rows = rm->rows;
        int r;
        rm->rows = (void *)0;
        r = rows ? upnext_add(rows, k) : UPNEXT_EMPTY;
        if (rows) deque_destroy(rows);
        rowmenu_close(rm);
        rowmenu_upnext_toast(r, k);
    }
}

/* Shows the rows of `seq`, top to bottom: row indices, RM_BREAK between two groups, RM_NEW_PAGE between two pages. */
#define RM_BREAK (-1)
#define RM_NEW_PAGE (-2)

static void rm_layout(rowmenu_t *rm, const signed char *seq, int len) {
    rowmenu_row_t rows[2 * RM_SLOTS] = {{(const char *)0, (const char *)0, 0}};
    int i;
    for (i = 0; i < len; ++i)
        if (seq[i] >= 0)
            rows[i] = (rowmenu_row_t){TR(rm->text[(int)seq[i]]), rm->glyph[(int)seq[i]], seq[i]};
        else
            rows[i].act = seq[i] == RM_NEW_PAGE ? RM_PAGE : -1;
    rm->show(rows, len, rm->popup);
}

/* Row k's words and glyph. */
static void rm_words(rowmenu_t *rm, int k, const char *text, const char *glyph) {
    rm->text[k] = text, rm->glyph[k] = glyph;
}

int rowmenu_open_rows(rowmenu_t *rm, int row, const rowmenu_row_t *rows, int n, rowmenu_queue_fn fn) {
    signed char seq[2 * RM_SLOTS];
    int i, k = 0, len = 0;
    if (!rm->on || rm->open || !fn) return 0;
    for (i = 0; i < n && len < (int)sizeof seq; ++i) {
        if (!rows[i].text) {
            seq[len++] = RM_BREAK;
            continue;
        }
        if (k >= RM_SLOTS) break;
        rm_words(rm, k, rows[i].text, rows[i].glyph);
        rm->act[k] = (signed char)rows[i].act;
        seq[len++] = (signed char)k++;
    }
    if (!k) return 0;
    rm_layout(rm, seq, len);
    rm->alt = 1, rm->src = (const lib_src_t *)0;
    rm->row = row, rm->queue = fn, rm->open = 1;
    return 1;
}

static int rm_item_rows(const char *pin, int pinned, rowmenu_row_t out[RM_PLAYLIST_ROWS]) {
    const rowmenu_row_t rows[RM_PLAYLIST_ROWS] = {{"Play", "rm_ic_pplay", RMA_PLAY},
                                                  {"Shuffle", "rm_ic_pshuffle", RMA_SHUFFLE},
                                                  RM_GROUP,
                                                  {pin, pinned ? "rm_ic_unpin" : "rm_ic_pin", RMA_PIN},
                                                  {"Add to Playlist", "rm_ic_add", RMA_ADD},
                                                  RM_GROUP,
                                                  {"Play Next", "rm_ic_next", RMA_NEXT},
                                                  {"Play After", "rm_ic_after", RMA_AFTER}};
    memcpy(out, rows, sizeof rows);
    return RM_PLAYLIST_ROWS;
}

int rowmenu_album_rows(int pinned, rowmenu_row_t out[RM_PLAYLIST_ROWS]) {
    return rm_item_rows(pinned ? "Unpin Album" : "Pin Album", pinned, out);
}

int rowmenu_playlist_rows(int pinned, rowmenu_row_t out[RM_PLAYLIST_ROWS]) {
    return rm_item_rows(pinned ? "Unpin Playlist" : "Pin Playlist", pinned, out);
}

int rowmenu_open_album(rowmenu_t *rm, int row, int pinned, rowmenu_queue_fn fn) {
    rowmenu_row_t rows[RM_PLAYLIST_ROWS];
    return rowmenu_open_rows(rm, row, rows, rowmenu_album_rows(pinned, rows), fn);
}

int rowmenu_open_playlist(rowmenu_t *rm, int row, int pinned, rowmenu_queue_fn fn) {
    rowmenu_row_t rows[RM_PLAYLIST_ROWS];
    return rowmenu_open_rows(rm, row, rows, rowmenu_playlist_rows(pinned, rows), fn);
}

void rowmenu_bind_view(rowmenu_t *rm, int popup, rowmenu_show_fn show) {
    memset(rm, 0, sizeof *rm);
    rm->show = show, rm->popup = popup;
    rm->on = rm->alt = 1; /* (alt: the track sheet's words are set as it first opens) */
    rm_words(rm, RM_REMOVE_ROW, "Remove from Playlist", RM_RED_GLYPH);
    rm_words(rm, RM_RADIO_ROW, "Go to Track Radio", "pod_ic_sh_radio");
    rm_words(rm, RM_ALBUM_ROW, "Go to Album", "player_albuminfo");
    rm_words(rm, RM_ARTIST_ROW, "Go to Artist", "player_songerinfo");
    rm_words(rm, RM_TD_ADD_ROW, "Add to Playlist", "rm_ic_add");
}

void rowmenu_free(rowmenu_t *rm) {
    if (rm->rows) deque_destroy(rm->rows);
    memset(rm, 0, sizeof *rm);
}

int rowmenu_red(const char *glyph) {
    return glyph &&
           (!strcmp(glyph, RM_RED_GLYPH) || !strcmp(glyph, RM_TRASH_GLYPH) || !strcmp(glyph, RM_TRASH_CARD_GLYPH));
}

/* The third row's words and glyph: Add to Playlist for the stock library; for a source Download, Cancel Download (waiting or running) or Remove Download (on the card). */
static void rm_third(rowmenu_t *rm, const ls_row_t *x) {
    const char *text = "Add to Playlist", *icon = "rm_ic_add";
    if (rm->src) {
        if (x->dl == LS_DL_DONE)
            text = "Remove Download", icon = RM_TRASH_GLYPH, rm->dl = LS_ACT_DELETE_DL;
        else if (x->dl == LS_DL_WAIT || x->dl == LS_DL_ACTIVE)
            text = "Cancel Download", icon = "rm_ic_cxdl", rm->dl = LS_ACT_CANCEL_DL;
        else
            text = "Download", icon = "rm_ic_dl", rm->dl = LS_ACT_DOWNLOAD;
    }
    rm_words(rm, 2, text, icon);
}

/* Where the song leads, where it can go and the queue on the first page, the rest on the second, what removes it last. Every list has these pages, whatever rows a song lacks. */
static void rm_track_rows(rowmenu_t *rm, void *rec) {
    const lib_src_t *src = rm->src;
    const char *path = cc_str(rec, REC_PATH);
    signed char seq[2 * RM_SLOTS];
    int len = 0, td = src == &lib_td, nd = src == &lib_nd;
    int dl = src && src->caps & LS_CAP_DOWNLOAD, gone = dl && rm->dl == LS_ACT_DELETE_DL;
    int id = (td || nd) && src->rec_id(src, rec)[0];
    int album = td ? tds_track_has_album(rec) : nd ? sbs_track_has_album(rec) : !src && *cc_str(rec, REC_ALBUM);
    int artist = td ? tds_track_has_artist(rec) : nd ? sbs_track_has_artist(rec) : !src && *cc_str(rec, REC_ARTIST);
    rm->pin = !src && pins_song_ok(path, I(rec, REC_CUE_START));
    rm->rm_row = rm->remove && ((!src && PL_SONG_ROW(rec)) || ls_pl(src));
    if (album && !rm->no_album) seq[len++] = RM_ALBUM_ROW;
    if (artist) seq[len++] = RM_ARTIST_ROW;
    if (!src)
        seq[len++] = 2;
    else if (ls_pl(src) && id)
        seq[len++] = RM_TD_ADD_ROW;
    seq[len++] = 3;
    if (!rm->no_next) seq[len++] = RM_BREAK, seq[len++] = 0, seq[len++] = 1;
    seq[len++] = RM_NEW_PAGE;
    if (rm->pin) { /* (a song of the card whose path the pins can hold) */
        int has = pins_has_song(path, I(rec, REC_CUE_START));
        rm_words(rm, RM_PIN_ROW, has ? "Unpin Song" : "Pin Song", has ? "rm_ic_unpin" : "rm_ic_pin");
        seq[len++] = RM_PIN_ROW;
    }
    if (id) seq[len++] = RM_RADIO_ROW;
    if (dl && !gone) seq[len++] = 2;
    seq[len++] = 4;
    if (gone || rm->rm_row) seq[len++] = RM_BREAK;
    if (gone) seq[len++] = 2;
    if (rm->rm_row) seq[len++] = RM_REMOVE_ROW;
    rm_layout(rm, seq, len);
}

void rowmenu_set_remove(rowmenu_t *rm, rowmenu_remove_fn fn) { rm->remove = fn; }

int rowmenu_open_src(rowmenu_t *rm, int row, void *rec, rowmenu_add_fn add, const lib_src_t *src) {
    void *d;
    ls_row_t x;
    if (src == &lib_stock) src = (const lib_src_t *)0;
    if (!rm->on || rm->open || !rec) return 0;
    if (rm->alt) { /* rowmenu_open_rows was the last: the track sheet's words again (rows 2, 3 and 5 are set below at every open) */
        rm_words(rm, 0, "Play Next", "rm_ic_next");
        rm_words(rm, 1, "Play After", "rm_ic_after");
        rm_words(rm, 4, "Get Info", "rm_ic_info");
        rm_words(rm, RM_RADIO_ROW, "Go to Track Radio", "pod_ic_sh_radio");
        rm_words(rm, RM_ALBUM_ROW, "Go to Album", "player_albuminfo");
        rm_words(rm, RM_ARTIST_ROW, "Go to Artist", "player_songerinfo");
        rm_words(rm, RM_TD_ADD_ROW, "Add to Playlist", "rm_ic_add");
        rm->alt = 0;
    }
    d = so_row_deque(rec); /* a copy (the page's list may be replaced while the menu is open) */
    if (!d) return 0;
    if (deque_size(d) != 1) {
        deque_destroy(d);
        return 0;
    }
    memset(&x, 0, sizeof x);
    if (src && src->row) src->row(src, rec, &x);
    rm->src = src;
    rm->fav = src ? x.fav != 0 : checkFavExist(rec) != 0; /* (the sheet shows the state of this row now) */
    rm_third(rm, &x);
    rm_words(rm, 3, ls_fav_word(src, rm->fav), rm->fav ? "rm_ic_unfav" : "rm_ic_fav");
    rm_track_rows(rm, rec);
    rm->rows = d, rm->row = row, rm->add = add, rm->open = 1;
    return 1;
}
