/* TIDAL as a lib_src_t (patch/tdsrc.h, patch/libsrc.h; docs/modules/tidal.md).
 *
 * Exposes TIDAL's My Collection, Album/Artist/Playlist details, Explore feeds and Search through the shared
 * lib_src_t seam so every LVGL library page (Albums, Album, Artists, Songs, Playlists, Search) works natively.
 */
#include "offsets.inc"
#include "stock.h"
#include "common.h"
#include "home.h"
#include "i18n.h"
#include "fnv.h"
#include "songops.h"
#include "entries.h"
#include "libsrc.h"
#include "artists.h"
#include "playlists.h"
#include "tdapi.h"
#include "sbapi.h"
#include "sbsrc.h"
#include "tdsrc.h"
#include "tdexport.h"

static int tdl_dlq __attribute__((section(".scratch")));
static int tdl_rec_kind __attribute__((section(".scratch")));
static void *tdl_rec_ctx __attribute__((section(".scratch")));

#define P(r, off) (*(char **)((char *)(r) + (off)))
#define REC_ALBUMARTIST 0x24
#define REC_RESERVED_A 0x1c
#define REC_RESERVED_B 0x20
#define TD_QUEUE_MAX SBA_QUEUE_MAX

static const char *tdl_meta(void *rec) {
    const char *m = rec ? P(rec, REC_META) : (const char *)0;
    return m ? m : "";
}

static void tdl_field(const char *m, int col, char *out, unsigned cap) {
    int c = 0;
    unsigned n = 0;
    out[0] = 0;
    while (*m && c < col)
        if (*m++ == '\t') ++c;
    while (*m && *m != '\t' && n + 1 < cap) out[n++] = *m++;
    out[n] = 0;
}

static unsigned tdl_num(const char *m, int col) {
    char buf[16];
    unsigned v = 0, i;
    tdl_field(m, col, buf, sizeof buf);
    for (i = 0; buf[i] >= '0' && buf[i] <= '9'; ++i) v = v * 10u + (unsigned)(buf[i] - '0');
    return v;
}

static int tdl_rid(const char *id) {
    int h = (int)(m1_fnv(FNV_SEED, id ? id : "") & 0x0fffffffu);
    return -3 - h;
}

static void *tdl_new(void) {
    void *q = _create_deque("stSongInfo");
    if (q) deque_init(q);
    return q;
}

static void *tdl_done(void *q) {
    if (q && !deque_size(q)) {
        deque_destroy(q);
        return (void *)0;
    }
    return q;
}

static int tdl_push_raw(void *q, const char *path, const char *title, const char *album, const char *artist,
                        const char *meta, int rid, int type, int track, int disc, int year) {
    unsigned rec[REC_SIZE / 4], n = deque_size(q);
    memset(rec, 0, sizeof rec);
    I(rec, REC_ID) = rid;
    P(rec, REC_NAME) = (char *)(title ? title : "");
    P(rec, REC_PATH) = (char *)(path ? path : "");
    P(rec, REC_TITLE) = (char *)(title ? title : "");
    P(rec, REC_ALBUM) = (char *)(album ? album : "");
    P(rec, REC_ARTIST) = (char *)(artist ? artist : "");
    P(rec, REC_ALBUMARTIST) = (char *)(artist ? artist : "");
    P(rec, REC_META) = (char *)(meta ? meta : "");
    P(rec, REC_RESERVED_A) = (char *)"";
    P(rec, REC_RESERVED_B) = (char *)"";
    I(rec, REC_TRACK) = track;
    I(rec, REC_DISC) = disc;
    I(rec, REC_YEAR) = year;
    I(rec, REC_TYPE) = type;
    _deque_push_back(q, rec);
    return deque_size(q) > n;
}

/* Meta layouts:
 *   track:    "t\t<sec>\t<cover>\t<album_id>\t<artist_id>\t<hires>\t<place>"
 *   album:    "a\t<cover>\t<artist_id>\t<tracks>\t<sec>\t<hires>"
 *   artist:   "r\t<picture>"
 *   playlist: "p\t<cover>\t<tracks>\t<sec>\t<own>"
 *   explore:  "x\t<ex_kind>\t<genre_path>"
 *   releases: "g\t<TD_AG_*>", an artist's albums or singles
 */
static int tdl_push_track(void *q, const td_track_t *t, int place) {
    char path[TD_ID + 8], meta[TD_COVER + TD_ID * 2 + 48];
    snprintf(path, sizeof path, "td://%s", t->id);
    snprintf(meta, sizeof meta, "t\t%u\t%s\t%s\t%s\t%u\t%d", t->seconds, t->cover, t->album_id, t->artist_id,
             (unsigned)t->hires, place);
    return tdl_push_raw(q, path, t->title, t->album, t->artist, meta, tdl_rid(t->id), 8, t->track, t->disc, t->year);
}

static int tdl_push_album_kind(void *q, const td_album_t *a, char kind) {
    char path[TD_ID + 8], meta[TD_COVER + TD_ID + 48];
    snprintf(path, sizeof path, "td://%s", a->id);
    snprintf(meta, sizeof meta, "%s\t%s\t%s\t%u\t%u\t%u", kind == 'D' ? "D" : "a", a->cover, a->artist_id, a->tracks,
             a->seconds, (unsigned)a->hires);
    return tdl_push_raw(q, path, a->title, a->title, a->artist, meta, tdl_rid(a->id), 4, 0, 0, a->year);
}

static int tdl_push_album(void *q, const td_album_t *a) { return tdl_push_album_kind(q, a, 'a'); }

static int tdl_push_artist(void *q, const td_artist_t *a) {
    char path[TD_ID + 8], meta[TD_COVER + 8];
    snprintf(path, sizeof path, "td://%s", a->id);
    snprintf(meta, sizeof meta, "r\t%s", a->picture);
    return tdl_push_raw(q, path, a->name, "", a->name, meta, tdl_rid(a->id), 4, 0, 0, 0);
}

static int tdl_push_playlist_kind(void *q, const td_playlist_t *p, char kind) {
    char path[TD_ID + 8], meta[TD_COVER + 40];
    td_conf_t c;
    int own = kind == 'p' && p->creator_id && tda_conf_get(&c) && c.user_id == p->creator_id;
    snprintf(path, sizeof path, "td://%s", p->id);
    snprintf(meta, sizeof meta, "%s\t%s\t%u\t%u\t%d", kind == 'm' ? "m" : "p", p->cover, p->tracks, p->seconds, own);
    return tdl_push_raw(q, path, p->title, "", p->creator, meta, tdl_rid(p->id), 4, 0, 0, 0);
}

static int tdl_push_playlist(void *q, const td_playlist_t *p) { return tdl_push_playlist_kind(q, p, 'p'); }

static int tdl_is_mix(void *rec) { return rec && tdl_meta(rec)[0] == 'm'; }
static int tdl_is_dl_album(void *rec) { return rec && tdl_meta(rec)[0] == 'D'; }
static int tdl_is_similar(void *rec, char *aid, unsigned cap) {
    const char *m = tdl_meta(rec);
    if (!rec || m[0] != 'S') return 0;
    if (aid && cap) tdl_field(m, 1, aid, cap);
    return 1;
}

void *tds_explore_scope(int ex_kind, const char *genre_path, const char *title) {
    void *q = tdl_new();
    char meta[TD_EX_KEY];
    if (!q) return (void *)0;
    snprintf(meta, sizeof meta, "x\t%d\t%s", ex_kind, genre_path ? genre_path : "");
    if (!tdl_push_raw(q, "td://explore", title ? title : "", title ? title : "", "", meta, LS_ID_FEED, 4, 0, 0, 0)) {
        deque_destroy(q);
        return (void *)0;
    }
    return q;
}

static void *tdl_artist_scope(const char *id, const char *name, const char *title, const char *meta, int rid) {
    void *q = id && id[0] ? tdl_new() : (void *)0;
    char path[TD_ID + 8];
    snprintf(path, sizeof path, "td://%s", id ? id : "");
    if (q) tdl_push_raw(q, path, title, title, name, meta, rid, 4, 0, 0, 0);
    return tdl_done(q);
}

void *tds_artist_releases(const char *id, const char *name, int group, const char *title) {
    char meta[16];
    snprintf(meta, sizeof meta, "g\t%d", group);
    return tdl_artist_scope(id, name, title, meta, LS_ID_FEED);
}

void *tds_artist_tracks(const char *id, const char *name) { return tdl_artist_scope(id, name, "", "a", ID_ALL_SONGS); }

int tds_is_releases(void *scope) { return scope && tdl_meta(scope)[0] == 'g'; }

static int tdl_is_explore(void *rec, int *ex_kind, char *gpath, unsigned gcap) {
    const char *m = tdl_meta(rec);
    if (m[0] != 'x') return 0;
    if (ex_kind) *ex_kind = (int)tdl_num(m, 1);
    if (gpath && gcap) tdl_field(m, 2, gpath, gcap);
    return 1;
}

static int tdl_is_radio(void *rec, int *artist, char *rid, unsigned cap) {
    const char *m = tdl_meta(rec);
    if (m[0] != 'R') return 0;
    if (artist) *artist = (int)tdl_num(m, 1);
    if (rid && cap) tdl_field(m, 2, rid, cap);
    return 1;
}

static const char *td_rec_id(const lib_src_t *s, void *rec) {
    const char *path = rec ? cc_str(rec, REC_PATH) : "";
    (void)s;
    return td_is_path(path) ? path + 5 : "";
}

static void tdl_from_rec(void *rec, td_track_t *out) {
    const char *m = tdl_meta(rec);
    memset(out, 0, sizeof *out);
    td_str_copy(out->id, sizeof out->id, td_rec_id(&lib_td, rec));
    td_str_copy(out->title, sizeof out->title, cc_str(rec, REC_TITLE));
    td_str_copy(out->album, sizeof out->album, cc_str(rec, REC_ALBUM));
    td_str_copy(out->artist, sizeof out->artist, cc_str(rec, REC_ARTIST));
    out->track = (unsigned short)I(rec, REC_TRACK);
    out->disc = (unsigned short)I(rec, REC_DISC);
    out->year = (unsigned short)I(rec, REC_YEAR);
    if (m[0] == 't') {
        out->seconds = tdl_num(m, 1);
        tdl_field(m, 2, out->cover, sizeof out->cover);
        tdl_field(m, 3, out->album_id, sizeof out->album_id);
        tdl_field(m, 4, out->artist_id, sizeof out->artist_id);
        out->hires = (unsigned char)tdl_num(m, 5);
    }
}

int tds_track(void *rec, td_track_t *out) {
    if (!rec || !td_is_path(cc_str(rec, REC_PATH))) return 0;
    tdl_from_rec(rec, out);
    (void)tda_rec_row(I(rec, REC_ID), out);
    return 1;
}

/* Lists */
static void *tdl_tracks_q(const td_track_t *v, int n) {
    void *q = tdl_new();
    int i;
    for (i = 0; q && i < n; ++i)
        if (!tdl_push_track(q, &v[i], i)) break;
    return tdl_done(q);
}

void *tds_tracks_list(const td_track_t *v, int n) { return tdl_tracks_q(v, n); }

static void *tdl_albums_q(const td_album_t *v, int n, int group) { /* group: TD_AG_*, -1 all */
    void *q = tdl_new();
    int i;
    for (i = 0; q && i < n; ++i)
        if ((group < 0 || td_album_group(&v[i]) == group) && !tdl_push_album(q, &v[i])) break;
    return tdl_done(q);
}

static void *tdl_playlists_q(const td_playlist_t *v, int n, int mixes) {
    void *q = tdl_new();
    int i;
    for (i = 0; q && i < n; ++i)
        if (!tdl_push_playlist_kind(q, &v[i], mixes ? 'm' : 'p')) break;
    return tdl_done(q);
}

/* Fetch, readiness and retry must all refer to the same worker entry. Search and
 * Downloads are local snapshots and have no detail request. */
typedef struct {
    int kind, rows, arg;
    char key[TD_EX_KEY], path[TD_PATH];
} td_scope_t;

static td_scope_t td_resolve(int which, void *scope) {
    const char *id = td_rec_id(&lib_td, scope);
    td_scope_t x = {.kind = -1, .rows = which};
    if (tdl_is_dl_album(scope) && id[0]) {
        x.kind = -2; /* local downloaded-album snapshot */
        x.rows = LS_SONGS;
        td_str_copy(x.key, sizeof x.key, id);
    } else if (tdl_is_mix(scope) && id[0]) {
        x.kind = TD_K_MIX_ITEMS;
        x.rows = LS_SONGS;
        td_str_copy(x.key, sizeof x.key, id);
    } else if (scope && tdl_is_similar(scope, x.key, sizeof x.key) && x.key[0]) {
        x.kind = TD_K_ARTIST_SIMILAR;
        x.rows = LS_ARTISTS;
    } else if (scope && tdl_is_radio(scope, &x.arg, x.path, sizeof x.path)) {
        x.kind = TD_K_RADIO;
        x.rows = LS_SONGS;
        td_radio_key(x.arg, x.path, x.key, sizeof x.key);
    } else if (scope && tdl_is_explore(scope, &x.arg, x.path, sizeof x.path)) {
        x.kind = TD_K_EXPLORE;
        td_explore_key(x.arg, x.path, x.key, sizeof x.key);
    } else if (!id[0]) {
        if (which == LS_ALBUMS || which == LS_ARTISTS || which == LS_SONGS || which == LS_PLAYLISTS) x.kind = TD_K_SYNC;
    } else {
        td_str_copy(x.key, sizeof x.key, id);
        if (which == LS_PLAYLISTS) {
            x.kind = TD_K_PLAYLIST;
            x.rows = LS_SONGS;
        } else if (which == LS_ALBUMS) {
            x.kind = TD_K_ARTIST_ALBUMS;
            x.arg = tds_is_releases(scope) ? (int)tdl_num(tdl_meta(scope), 1) : -1;
        } else if (which == LS_SONGS)
            x.kind = I(scope, REC_ID) == ID_ALL_SONGS ? TD_K_ARTIST_TRACKS : TD_K_ALBUM;
    }
    return x;
}

static int td_need_request(const td_scope_t *x) {
    int code = TD_OK, st;
    if (x->kind < 0) return 0;
    st = tda_state(x->kind, x->key, &code);
    if (st == TD_ST_OK) return x->kind == TD_K_SYNC && tda_sync_due();
    /* Only the collection retries by itself; another list is asked for again when reopened. */
    if (st == TD_ST_FAIL && code != TD_NOWIFI && x->kind != TD_K_SYNC) return 0;
    return tda_may_fetch(x->kind, x->key);
}

static void td_request(const td_scope_t *x) {
    if (!td_need_request(x)) return;
    switch (x->kind) {
    case TD_K_SYNC:
        tda_sync();
        break;
    case TD_K_MIX_ITEMS:
        tda_fetch_mix_items(x->key);
        break;
    case TD_K_ARTIST_SIMILAR:
        tda_fetch_artist_similar(x->key);
        break;
    case TD_K_RADIO:
        tda_fetch_radio(x->arg, x->path);
        break;
    case TD_K_EXPLORE:
        tda_fetch_explore(x->arg | TD_EX_WHOLE, x->path);
        break;
    case TD_K_ARTIST_ALBUMS:
        tda_fetch_artist_albums(x->key);
        break;
    case TD_K_ARTIST_TRACKS:
        tda_fetch_artist_tracks(x->key);
        break;
    case TD_K_ALBUM:
        tda_fetch_album(x->key);
        break;
    case TD_K_PLAYLIST:
        tda_fetch_playlist(x->key);
        break;
    }
}

static void *td_list(const lib_src_t *s, int which, void *scope) {
    td_scope_t x = td_resolve(which, scope);
    void *q;
    (void)s;
    td_request(&x);
    switch (x.rows) {
    case LS_SEARCH_ALBUMS:
    case LS_ALBUMS: {
        td_albums_t a;
        int artist = x.kind == TD_K_ARTIST_ALBUMS;
        if (artist)
            tda_artist_albums(x.key, &a);
        else if (x.kind == TD_K_EXPLORE)
            tda_explore_albums(x.arg, x.path, &a);
        else if (x.rows == LS_SEARCH_ALBUMS)
            tda_search_albums(&a);
        else
            tda_col_albums(&a);
        q = tdl_albums_q(a.v, a.n, artist ? x.arg : -1);
        tda_free_albums(&a);
        return q;
    }
    case LS_SEARCH_ARTISTS:
    case LS_ARTISTS: {
        td_artists_t a;
        int i;
        if (x.kind == TD_K_ARTIST_SIMILAR)
            tda_artist_similar(x.key, &a);
        else if (x.rows == LS_SEARCH_ARTISTS)
            tda_search_artists(&a);
        else
            tda_col_artists(&a);
        q = tdl_new();
        for (i = 0; q && i < a.n; ++i)
            if (!tdl_push_artist(q, &a.v[i])) break;
        tda_free_artists(&a);
        return tdl_done(q);
    }
    case LS_SEARCH_PLAYLISTS:
    case LS_PLAYLISTS: {
        td_playlists_t p;
        if (x.kind == TD_K_EXPLORE)
            tda_explore_playlists(x.arg, x.path, &p);
        else if (x.rows == LS_SEARCH_PLAYLISTS)
            tda_search_playlists(&p);
        else
            tda_col_playlists(&p);
        q = tdl_playlists_q(p.v, p.n, x.kind == TD_K_EXPLORE && x.arg == TD_EX_MORE_MIXES);
        tda_free_playlists(&p);
        return q;
    }
    case LS_SEARCH_SONGS:
    case LS_DOWNLOADED:
    case LS_DOWNLOADING:
    case LS_SONGS: {
        td_tracks_t t;
        tda_dl_check();
        (void)tda_list_gen();
        if (x.kind == -2)
            tda_dl_album_tracks(x.key, &t);
        else if (x.kind == TD_K_MIX_ITEMS)
            tda_mix_tracks(x.key, &t);
        else if (x.kind == TD_K_RADIO)
            tda_radio_tracks(x.arg, x.path, &t);
        else if (x.kind == TD_K_EXPLORE)
            tda_explore_tracks(x.arg, x.path, &t);
        else if (x.kind == TD_K_ARTIST_TRACKS)
            tda_artist_tracks(x.key, &t);
        else if (x.kind == TD_K_ALBUM)
            tda_album_tracks(x.key, &t);
        else if (x.kind == TD_K_PLAYLIST)
            tda_playlist_tracks(x.key, &t);
        else if (x.rows == LS_DOWNLOADED)
            tdl_dlq = 0, tda_dl_done_tracks(&t);
        else if (x.rows == LS_DOWNLOADING)
            tdl_dlq = tda_dl_queue_tracks(&t);
        else if (x.rows == LS_SEARCH_SONGS)
            tda_search_tracks(&t);
        else
            tda_col_tracks(&t);
        q = tdl_tracks_q(t.v, t.n);
        tda_free_tracks(&t);
        return q;
    }
    }
    return (void *)0;
}

/* Cover, seconds, row extras, actions, state, play */
static int td_cover(const lib_src_t *s, void *rec, unsigned key, char *path, unsigned cap) {
    const char *m = tdl_meta(rec);
    char cov[TD_COVER];
    int col = m[0] == 't' ? 2 : (m[0] == 'a' || m[0] == 'D' || m[0] == 'r' || m[0] == 'p' || m[0] == 'm') ? 1 : -1;
    (void)key;
    if (col < 0) return -1;
    tdl_field(m, col, cov, sizeof cov);
    if (!cov[0] && m[0] == 'r') tda_artist_picture(td_rec_id(s, rec), cov, sizeof cov);
    return tda_cover_get(cov, path, cap);
}

static unsigned td_seconds(const lib_src_t *s, void *rec) {
    const char *m = tdl_meta(rec);
    (void)s;
    return m[0] == 't' ? tdl_num(m, 1) : (m[0] == 'a' || m[0] == 'D') ? tdl_num(m, 4) : m[0] == 'p' ? tdl_num(m, 3) : 0;
}

static void td_row(const lib_src_t *s, void *rec, ls_row_t *out) {
    const char *id = td_rec_id(s, rec), *m = tdl_meta(rec);
    memset(out, 0, sizeof *out);
    if (!rec) return;
    if (I(rec, REC_TYPE) == 8) {
        int pct, dl;
        if (!id[0]) id = tda_rec_track(I(rec, REC_ID));
        out->fav = id[0] ? tda_is_fav_track(id) : 0;
        dl = tda_download_row(id, &pct, &out->offline);
        out->dl = dl == TD_DL_DONE     ? LS_DL_DONE
                  : dl == TD_DL_ACTIVE ? LS_DL_ACTIVE
                  : dl == TD_DL_WAIT   ? LS_DL_WAIT
                                       : LS_DL_NONE;
        out->pct = pct;
    } else if (m[0] == 'a' || m[0] == 'D') {
        out->fav = id[0] ? tda_is_fav(TD_FAV_ALBUM, id) : 0;
    } else if (m[0] == 'r') {
        out->fav = id[0] ? tda_is_fav(TD_FAV_ARTIST, id) : 0;
    } else if (m[0] == 'p') {
        out->fav = tdl_num(m, 4) ? -1 : id[0] ? tda_is_fav(TD_FAV_PLAYLIST, id) : 0;
    } else if (m[0] == 'm' || m[0] == 'R') {
        out->fav = -1;
    }
}

static int td_act(const lib_src_t *s, void *rec, int what) {
    if (what == LS_ACT_CANCEL_ALL_DL) {
        tda_dl_cancel_all();
        pod_toast(TR("Downloads cleared"));
        return 0;
    }
    if (what == LS_ACT_DOWNLOAD_ALL) {
        unsigned n = rec ? deque_size(rec) : 0, i;
        int added = 0, already = 0, last_err = TD_OK, k = 0;
        td_track_t *tv = n ? (td_track_t *)calloc(n, sizeof *tv) : (td_track_t *)0;
        if (tv) {
            for (i = 0; i < n; ++i) {
                void *r = deque_at(rec, i);
                if (r && I(r, REC_TYPE) == 8 && tds_track(r, &tv[k]) && tv[k].id[0]) ++k;
            }
            last_err = tda_dl_add_batch(tv, k, &added, &already);
            free(tv);
        } else if (n) {
            last_err = TD_NOMEM;
        }
        if (added > 0) {
            char msg[64];
            m1_fmt(msg, sizeof msg, TR(added == 1 ? "Downloading 1 track" : "Downloading %d tracks"), added);
            pod_toast(msg);
            return 0;
        }
        if (last_err == TD_NOWIFI)
            pod_toast(TR("Connect to Wi-Fi first"));
        else if (last_err == TD_BUSY)
            pod_toast(TR("Download queue is full"));
        else if (already > 0)
            pod_toast(TR("Already downloaded"));
        else
            pod_toast(TR("Can't connect to the server"));
        return -1;
    }
    {
        const char *id = td_rec_id(s, rec), *m = tdl_meta(rec);
        int kind = TD_FAV_TRACK;
        if (!id[0] && rec) id = tda_rec_track(I(rec, REC_ID));
        if (!id[0]) return -1;
        if (what == LS_ACT_DOWNLOAD) {
            td_track_t tr;
            int rc;
            if (!tds_track(rec, &tr)) return -1;
            rc = tda_dl_add(&tr);
            if (rc == TD_OK) {
                pod_toast(TR(tda_dl_state(tr.id, (int *)0) == TD_DL_DONE ? "Downloaded" : "Downloading"));
                return 0;
            }
            pod_toast(TR(rc == TD_NOWIFI ? "Connect to Wi-Fi first"
                         : rc == TD_BUSY ? "Download queue is full"
                                         : "Can't connect to the server"));
            return -1;
        }
        if (what == LS_ACT_CANCEL_DL) {
            tda_dl_cancel(id);
            pod_toast(TR("Download cancelled"));
            return 0;
        }
        if (what == LS_ACT_EXPORT) {
            return m[0] == 'D' ? lvtdx_open(id) : -1;
        }
        if (what == LS_ACT_DELETE_DL) {
            int ok = m[0] == 'D' ? tda_dl_remove_album(id) > 0 : tda_dl_remove(id) == 0;
            if (ok) {
                pod_toast(TR("Download removed"));
                return 0;
            }
            pod_toast(TR("Failed"));
            return -1;
        }
        if (rec && I(rec, REC_TYPE) != 8) {
            if (m[0] == 'a' || m[0] == 'D')
                kind = TD_FAV_ALBUM;
            else if (m[0] == 'r')
                kind = TD_FAV_ARTIST;
            else if (m[0] == 'p')
                kind = TD_FAV_PLAYLIST;
            else
                return -1;
        }
        if (what == LS_ACT_FAVORITE || what == LS_ACT_UNFAVORITE) {
            int on = what == LS_ACT_FAVORITE;
            int r = kind == TD_FAV_TRACK ? tda_star_track(id, on) : tda_star(kind, id, on);
            if (r != TD_OK) pod_toast(TR(r == TD_NOWIFI ? "Connect to Wi-Fi first" : "Can't connect to the server"));
            return r == TD_OK ? 0 : -1;
        }
    }
    return -1;
}

static unsigned td_gen(const lib_src_t *s) {
    (void)s;
    return tda_list_gen() + tda_dl_gen();
}

static unsigned td_dl_rows(const lib_src_t *s, int *queued) {
    (void)s;
    if (queued) *queued = tdl_dlq;
    return tda_dl_rows_gen();
}

static unsigned td_gen_rows(const lib_src_t *s) {
    (void)s;
    return tda_gen_rows();
}

static int td_playing_fn(const lib_src_t *s, void *rec) { return tds_playing(td_rec_id(s, rec)); }

static int td_count(const lib_src_t *s, int which, void *rec) {
    const char *m;
    (void)s;
    if (which != LS_PLAYLISTS || !rec) return 0;
    m = tdl_meta(rec);
    return m[0] == 'p' ? (int)tdl_num(m, 2) : 0;
}

static int td_map_state(int kind, const char *key) {
    int code = TD_OK, st = tda_state(kind, key, &code);
    if (st == TD_ST_FAIL) return code == TD_NOWIFI ? LS_ST_OFFLINE : LS_ST_FAILED;
    if (st == TD_ST_OK) return LS_ST_READY;
    if (st == TD_ST_NONE && get_wifisignal() <= 0) return LS_ST_OFFLINE;
    return LS_ST_LOADING;
}

static int td_state_fn(const lib_src_t *s, int which, void *rec) {
    td_scope_t x = td_resolve(which, rec);
    (void)s;
    return x.kind < 0 ? LS_ST_READY : td_map_state(x.kind, x.key);
}

/* A track row that can start now: any with the Wi-Fi up, else one that is on the card. */
static int td_playable(const lib_src_t *s, void *rec, int online) {
    int offline;
    const char *id = td_rec_id(s, rec);
    if (I(rec, REC_TYPE) != 8 || !id[0]) return 0;
    if (online) return 1;
    tda_download_row(id, (int *)0, &offline);
    return !offline;
}

static int tdl_push_queue_item(void *q, const td_track_t *t, int rid) {
    char path[TD_ID + 8];
    snprintf(path, sizeof path, "td://%s", t->id);
    return tdl_push_raw(q, path, t->title, t->album, t->artist, "", rid, 8, t->track, t->disc, t->year);
}

static int td_play(const lib_src_t *s, void *list, int at, int how, void (*open)(void *queue, int idx, int cls),
                   int cls) {
    unsigned count = list ? deque_size(list) : 0, i, n = 0, idx = 0, before = 0, total = 0, stride = 1, start = 0;
    unsigned cap = count < TD_QUEUE_MAX ? count : TD_QUEUE_MAX, k, skip = 0;
    int online = get_wifisignal() > 0, shuffle = at < 0;
    int rec_kind = tdl_rec_kind;
    void *rec_ctx = tdl_rec_ctx;
    td_track_t *tv;
    int *ids;
    void *q;
    tdl_rec_kind = 0, tdl_rec_ctx = (void *)0;
    if (!count) return -1;
    if (!online) (void)tda_list_gen();
    if (at < 0) { /* Shuffle. Offline: the first row from the random pick on (wrapping) that can play */
        unsigned pick = pod_rand(count);
        at = (int)pick;
        for (k = 0; !online && k < count; ++k)
            if (td_playable(s, deque_at(list, (pick + k) % count), 0)) {
                at = (int)((pick + k) % count);
                break;
            }
    } else if (!online && how == LS_PLAY_ORDER && at < (int)count && !td_playable(s, deque_at(list, (unsigned)at), 0)) {
        for (k = (unsigned)at + 1; k < count; ++k) /* the Play pill, not a row: the first from there that can play */
            if (td_playable(s, deque_at(list, k), 0)) {
                at = (int)k;
                break;
            }
    }
    if (at >= (int)count) return -1;
    if (I(deque_at(list, (unsigned)at), REC_TYPE) != 8 || !td_rec_id(s, deque_at(list, (unsigned)at))[0]) return -1;
    if (!td_playable(s, deque_at(list, (unsigned)at), online)) {
        pod_toast(TR("Connect to Wi-Fi first"));
        return -1;
    }
    tv = (td_track_t *)calloc(cap, sizeof *tv);
    ids = (int *)calloc(cap, sizeof *ids);
    if (!tv || !ids) {
        free(tv), free(ids);
        pod_toast(TR("Not enough memory"));
        return -1;
    }
    for (i = 0; i < count; ++i)
        if (td_playable(s, deque_at(list, i), online)) before += i < (unsigned)at, ++total;
    if (total > TD_QUEUE_MAX && shuffle) /* tracks from all over the list, not a run of neighbours */
        start = (unsigned)at, stride = sbs_stride(count, 1);
    else if (total > TD_QUEUE_MAX) /* a window from the row on; `skip` of the tracks that can play stay out in front */
        skip = before < total - TD_QUEUE_MAX ? before : total - TD_QUEUE_MAX;
    for (k = 0; k < count && n < cap; ++k) {
        void *r = deque_at(list, i = (start + k * stride) % count);
        if (td_playable(s, r, online)) {
            if (skip) {
                --skip;
                continue;
            }
            if (i == (unsigned)at) idx = n;
            tdl_from_rec(r, &tv[n++]);
        }
    }
    if (!n || tda_queue_note(tv, (int)n, ids) != 0) {
        free(tv), free(ids);
        pod_toast(TR("Not enough memory"));
        return -1;
    }
    q = tdl_new();
    for (i = 0; q && i < n; ++i)
        if (!tdl_push_queue_item(q, &tv[i], ids[i])) break;
    if (!q || deque_size(q) != n) {
        tda_queue_undo();
        if (q) deque_destroy(q);
        free(tv), free(ids);
        pod_toast(TR("Not enough memory"));
        return -1;
    }
    tda_queue_keep();
    if (how == LS_PLAY_ORDER)
        pod_set_in_order_for_queue();
    else if (how == LS_PLAY_SHUFFLE)
        pod_set_mode_for_queue(MODE_SHUFFLE);
    *(int *)G_CLASS_TYPE = cls;
    if (rec_ctx && !tdl_is_radio(rec_ctx, (int *)0, (char *)0, 0))
        tds_note_recent(rec_kind, rec_ctx);
    else if (tv[idx].album_id[0] && tv[idx].album[0])
        tda_recent_note(TD_REC_ALBUM, tv[idx].album_id, tv[idx].album, tv[idx].artist, tv[idx].cover, 0, tv[idx].year);
    open(q, (int)idx, cls);
    deque_destroy(q);
    free(tv), free(ids);
    return 0;
}

static void *td_queue_row(const lib_src_t *s, void *rec) {
    td_track_t t;
    void *q;
    int rid;
    (void)s;
    if (!rec || I(rec, REC_TYPE) != 8 || !td_rec_id(&lib_td, rec)[0]) return (void *)0;
    {
        const char *pid = td_rec_id(&lib_td, rec);
        if (get_wifisignal() <= 0 && tda_dl_state(pid, (int *)0) != TD_DL_DONE && !tda_audio_cached(pid)) {
            pod_toast(TR("Connect to Wi-Fi first"));
            return (void *)0;
        }
    }
    tdl_from_rec(rec, &t);
    rid = tda_queue_add(&t);
    q = rid ? tdl_new() : (void *)0;
    if (!q || !tdl_push_queue_item(q, &t, rid) || deque_size(q) != 1) {
        if (q) deque_destroy(q);
        pod_toast(TR("Not enough memory"));
        return (void *)0;
    }
    return q;
}

void *tds_queue_rows(const td_track_t *v, int n) {
    void *q = tdl_new();
    int i, rid;
    for (i = 0; q && i < n; ++i) {
        if (!(rid = tda_queue_add(&v[i]))) break;
        if (!tdl_push_queue_item(q, &v[i], rid) || deque_size(q) != (unsigned)i + 1) {
            ++i;
            break;
        }
    }
    if (q && deque_size(q) == (unsigned)n) return q;
    tda_queue_trim(i);
    if (q) deque_destroy(q);
    return (void *)0;
}

void *tds_queue_list(void *list) {
    unsigned count = list ? deque_size(list) : 0, i, n = 0;
    int online = get_wifisignal() > 0;
    td_track_t *v = count ? (td_track_t *)calloc(count, sizeof *v) : (td_track_t *)0;
    void *q = (void *)0;
    if (count && !v) {
        pod_toast(TR("Not enough memory"));
        return (void *)0;
    }
    if (!online) (void)tda_list_gen();
    for (i = 0; i < count; ++i)
        if (td_playable(&lib_td, deque_at(list, i), online)) tdl_from_rec(deque_at(list, i), &v[n++]);
    if (n) q = tds_queue_rows(v, (int)n);
    if (!q) pod_toast(TR(n ? "Not enough memory" : "Connect to Wi-Fi first"));
    free(v);
    return q;
}

int tds_playing(const char *id) {
    void *rec = cc_playing();
    return id && id[0] && rec && !strcmp(tda_rec_track(I(rec, REC_ID)), id);
}

void *tds_album_row(const td_album_t *a) {
    void *q = tdl_new();
    if (q) tdl_push_album(q, a);
    return tdl_done(q);
}

void *tds_playlist_row(const td_album_t *a) {
    td_playlist_t p;
    void *q = tdl_new();
    memset(&p, 0, sizeof p);
    td_str_copy(p.id, sizeof p.id, a->id);
    td_str_copy(p.title, sizeof p.title, a->title);
    td_str_copy(p.cover, sizeof p.cover, a->cover);
    p.tracks = a->tracks;
    p.creator_id = tda_playlist_creator_id(a->id);
    if (q) tdl_push_playlist(q, &p);
    return tdl_done(q);
}

void *tds_track_album(void *rec) {
    td_track_t t;
    td_album_t a;
    if (!tds_track(rec, &t) || !t.album_id[0]) return (void *)0;
    memset(&a, 0, sizeof a);
    td_str_copy(a.id, sizeof a.id, t.album_id);
    td_str_copy(a.title, sizeof a.title, t.album);
    td_str_copy(a.artist, sizeof a.artist, t.artist);
    td_str_copy(a.artist_id, sizeof a.artist_id, t.artist_id);
    td_str_copy(a.cover, sizeof a.cover, t.cover);
    return tds_album_row(&a);
}

static void *tdl_artist_one(const char *id, const char *name) {
    td_artist_t a;
    void *q;
    if (!id || !id[0]) return (void *)0;
    memset(&a, 0, sizeof a);
    td_str_copy(a.id, sizeof a.id, id);
    td_str_copy(a.name, sizeof a.name, name ? name : "");
    tda_artist_picture(id, a.picture, sizeof a.picture);
    q = tdl_new();
    if (q) tdl_push_artist(q, &a);
    return tdl_done(q);
}

void *tds_track_artist(void *rec) {
    td_track_t t;
    if (!tds_track(rec, &t)) return (void *)0;
    return tdl_artist_one(t.artist_id, t.artist);
}

int tds_track_has_album(void *rec) {
    td_track_t t;
    return tds_track(rec, &t) && t.album_id[0] != 0;
}

int tds_track_has_artist(void *rec) {
    td_track_t t;
    return tds_track(rec, &t) && t.artist_id[0] != 0;
}

int tds_album_hires(void *rec) {
    const char *m = rec ? tdl_meta(rec) : "";
    return (m[0] == 'a' || m[0] == 'D') && tdl_num(m, 5) != 0;
}

int tds_track_hires(void *rec) {
    const char *m = rec ? tdl_meta(rec) : "";
    return m[0] == 't' && tdl_num(m, 5) != 0;
}

void tds_open_radio(int artist, const char *id, const char *title) {
    void *q;
    char meta[TD_ID + 16];
    const char *label, *sub;
    if (!id || !id[0]) {
        pod_toast(TR("Not found"));
        return;
    }
    label = title && title[0] ? title : TR("Radio");
    sub = TR(artist ? "Artist Radio" : "Track Radio");
    q = tdl_new();
    if (!q) {
        pod_toast(TR("Not enough memory"));
        return;
    }
    snprintf(meta, sizeof meta, "R\t%d\t%s", artist ? 1 : 0, id);
    if (tdl_push_raw(q, "td://radio", label, label, sub, meta, tdl_rid(meta), 4, 0, 0, 0)) {
        void *scope = deque_at(q, 0);
        tds_on_open(LS_PLAYLISTS, scope);
        songs_open_src_in(&lib_td, LS_PLAYLISTS, scope, label);
    }
    deque_destroy(q);
}

void tds_open_mix(const char *id, const char *title, const char *sub, const char *cover) {
    td_playlist_t p;
    void *q;
    if (!id || !id[0]) return;
    memset(&p, 0, sizeof p);
    td_str_copy(p.id, sizeof p.id, id);
    td_str_copy(p.title, sizeof p.title, title ? title : "");
    td_str_copy(p.creator, sizeof p.creator, sub ? sub : "");
    td_str_copy(p.cover, sizeof p.cover, cover ? cover : "");
    q = tdl_new();
    if (!q) return;
    if (tdl_push_playlist_kind(q, &p, 'm')) {
        void *scope = deque_at(q, 0);
        tds_on_open(LS_PLAYLISTS, scope);
        songs_open_src_in(&lib_td, LS_PLAYLISTS, scope, p.title);
    }
    deque_destroy(q);
}

void tds_open_similar_artists(const char *id, const char *name) {
    void *q;
    char meta[TD_ID + 8], label[TD_TEXT + 32];
    if (!id || !id[0]) return;
    q = tdl_new();
    if (!q) return;
    snprintf(meta, sizeof meta, "S\t%s", id);
    snprintf(label, sizeof label, "%s", TR("Similar Artists"));
    (void)name;
    if (tdl_push_raw(q, "td://similar", label, label, "", meta, LS_ID_FEED, 4, 0, 0, 0)) {
        void *scope = deque_at(q, 0);
        tds_on_open(LS_ARTISTS, scope);
        artists_open_src_in(&lib_td, scope, label);
    }
    deque_destroy(q);
}

int tds_is_own_playlist(void *scope) {
    const char *m = tdl_meta(scope);
    return scope && m[0] == 'p' && tdl_num(m, 4) != 0;
}

int tds_is_mix_scope(void *scope) { return tdl_is_mix(scope); }
int tds_is_radio_scope(void *scope) { return scope && tdl_is_radio(scope, (int *)0, (char *)0, 0); }
int tds_is_dl_album(void *scope) { return tdl_is_dl_album(scope); }

int tds_track_place(void *rec) {
    const char *m = tdl_meta(rec);
    return m[0] == 't' ? (int)tdl_num(m, 6) : -1;
}

void *tds_dl_albums(void) {
    td_albums_t a;
    void *q;
    int i;
    (void)tda_list_gen();
    tda_dl_albums(&a);
    q = tdl_new();
    for (i = 0; q && i < a.n; ++i)
        if (!tdl_push_album_kind(q, &a.v[i], 'D')) break;
    tda_free_albums(&a);
    return tdl_done(q);
}

void *tds_artist_row(const char *id, const char *name, const char *picture) {
    td_artist_t a;
    void *q;
    if (!id || !id[0]) return (void *)0;
    memset(&a, 0, sizeof a);
    td_str_copy(a.id, sizeof a.id, id);
    td_str_copy(a.name, sizeof a.name, name ? name : "");
    if (picture && picture[0])
        td_str_copy(a.picture, sizeof a.picture, picture);
    else
        tda_artist_picture(id, a.picture, sizeof a.picture);
    q = tdl_new();
    if (q) tdl_push_artist(q, &a);
    return tdl_done(q);
}

void tds_recent_next(int kind, void *rec) { tdl_rec_kind = kind, tdl_rec_ctx = rec; }

void tds_note_recent(int kind, void *rec) {
    const char *id, *m;
    char cov[TD_COVER];
    if (!rec) return;
    id = td_rec_id(&lib_td, rec);
    if (!id[0]) return;
    m = tdl_meta(rec);
    if (m[0] == 'R') return;
    cov[0] = 0;
    if (m[0] == 'a' || m[0] == 'D' || m[0] == 'p' || m[0] == 'm' || m[0] == 'r') tdl_field(m, 1, cov, sizeof cov);
    if (kind == TD_REC_ALBUM)
        tda_recent_note(TD_REC_ALBUM, id, cc_str(rec, REC_ALBUM), cc_str(rec, REC_ARTIST), cov, tdl_num(m, 3),
                        (unsigned short)I(rec, REC_YEAR));
    else if (kind == TD_REC_PLAYLIST)
        tda_recent_note(m[0] == 'm' ? TD_REC_MIX : TD_REC_PLAYLIST, id, cc_str(rec, REC_TITLE), cc_str(rec, REC_ARTIST),
                        cov, tdl_num(m, 2), 0);
    else if (kind == TD_REC_ARTIST) {
        if (!cov[0]) tda_artist_picture(id, cov, sizeof cov);
        tda_recent_note(TD_REC_ARTIST, id, cc_str(rec, REC_TITLE), "", cov, 0, 0);
    }
}

int tds_album_has_artist(void *rec) {
    const char *m = tdl_meta(rec);
    char aid[TD_ID];
    if (!rec || (m[0] != 'a' && m[0] != 'D')) return 0;
    tdl_field(m, 2, aid, sizeof aid);
    return aid[0] != 0;
}

void tds_album_cover(void *rec, char *out, unsigned cap) {
    const char *m = tdl_meta(rec);
    out[0] = 0;
    if (m[0] == 'a' || m[0] == 'D') tdl_field(m, 1, out, cap);
}

void *tds_album_artist(void *rec) {
    const char *m = tdl_meta(rec);
    char aid[TD_ID];
    if (!rec || (m[0] != 'a' && m[0] != 'D')) return (void *)0;
    tdl_field(m, 2, aid, sizeof aid);
    return tdl_artist_one(aid, cc_str(rec, REC_ARTIST));
}

void tds_on_open(int which, void *scope) {
    td_scope_t x;
    if (!scope) return;
    x = td_resolve(which, scope);
    if (x.kind >= 0) tda_reopen(x.kind, x.key);
    if (x.kind == TD_K_EXPLORE) tda_explore_rest(x.arg, x.path);
}

int tds_is_cut(int which, void *scope) {
    td_scope_t x;
    if (!scope) return 0;
    x = td_resolve(which, scope);
    return x.kind >= 0 && tda_cut(x.kind, x.key);
}

int tds_playlist_key(void *rec, unsigned *key, int *miss) {
    char path[80];
    int c = rec ? td_cover(&lib_td, rec, 0, path, sizeof path) : -1;
    unsigned file = c == 1 ? sba_cover_hash(path) : 0;
    *miss = c == 0;
    if (file) *key = file;
    return file != 0;
}

const char *tds_cover_url(char *out, unsigned key) {
    return key && tda_cover_url(key, out, 80) && cc_file_size(out + 7) > 0 ? out : (const char *)0;
}

const lib_src_t lib_td = {"tidal",
                          td_list,
                          td_rec_id,
                          td_play,
                          td_cover,
                          td_seconds,
                          td_row,
                          td_act,
                          td_gen,
                          (void *)0,
                          td_playing_fn,
                          td_queue_row,
                          LS_CAP_SEARCH | LS_CAP_FAV_ITEM | LS_CAP_SEARCH_PLAYLISTS | LS_CAP_DOWNLOAD,
                          td_count,
                          td_state_fn,
                          td_gen_rows,
                          td_dl_rows};
