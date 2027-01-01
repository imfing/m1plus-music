/* M1+ Music Queue shared helpers (patch/queueshare.h, used by LVGL Queue patch/lvqueue.c).
 */
#include "offsets.inc"
#include "stock.h"
#include "home.h"
#include "covercache.h"
#include "common.h"
#include "i18n.h"
#include "podcasts.h"
#include "books.h"
#include "sbapi.h"
#include "sbauto.h"
#include "libsrc.h"
#include "entries.h"
#include "rowmenu.h"
#include "songops.h"
#include "upnext.h"
#include "qhist.h"
#include "nextalbum.h"
#include "tdapi.h"
#include "queueshare.h"

/* The text of a track as the stock drawer shows it (@0x47a83c): the file name for a CUE track, else the title, else the file name. */
const char *qp_text(void *rec) {
    const char *t;
    if (I(rec, REC_CUE_START) > 0 || I(rec, REC_CUE_END) > 0) return cc_str(rec, REC_NAME);
    t = cc_str(rec, REC_TITLE);
    return *t ? t : cc_str(rec, REC_NAME);
}

static void qp_log(const cc_cmap_stat_t *st, unsigned ms, unsigned queued) {
    char line[120];
    int fd, n;
    if (access(LOG_ENABLE, F_OK)) return;
    fd = open(LOG_FILE, O_WRONLY | O_APPEND | O_CREAT, 0644);
    if (fd < 0) return;
    n = snprintf(line, sizeof line, "queue: cover map %u ms, %u albums, %u kept, %u ambiguous, %u queued\n", ms,
                 st->rows, st->kept, st->ambiguous, queued);
    if (n > 0 && n < (int)sizeof line) write(fd, line, (unsigned)n);
    close(fd);
}

static unsigned qp_key_of(qp_art_t *a, unsigned own, const char *name) {
    unsigned key, t0;
    char url[80];
    if (cc_url(url, own)) return own;
    if (!a->map_tried) {
        cc_cmap_stat_t st;
        a->map_tried = 1;
        t0 = (unsigned)time_now_ms();
        a->map = cc_cmap_build(&st);
        qp_log(&st, (unsigned)time_now_ms() - t0, a->queued);
    }
    key = cc_cmap_key(a->map, name);
    return key ? key : own;
}

unsigned qp_key(qp_art_t *a, void *rec, int fold) {
    unsigned own = cc_album_key(rec);
    char album[256];
    const char *name = cc_str(rec, REC_ALBUM);
    if (!*name) {
        char url[80];
        int untagged = fold || (!*cc_str(rec, REC_ARTIST) && !*cc_str(rec, REC_TITLE));
        if (cc_url(url, own) || !untagged || !fo_album_of(cc_str(rec, REC_PATH), 0, album, sizeof album)) return own;
        name = album;
    }
    return qp_key_of(a, own, name);
}

unsigned qp_hkey(qp_art_t *a, const qh_entry *e) { return *e->album ? qp_key_of(a, e->ckey, e->album) : e->ckey; }

const char *qp_ep_url(qp_art_t *a, void *rec) {
    const char *path = cc_str(rec, REC_PATH);
    unsigned show = pc_show_of(path);
    if (!show) return (const char *)0;
    if (show != a->pshow) a->pshow = show, a->purl_ok = pc_show_cover(path, a->purl, sizeof a->purl) != (const char *)0;
    return a->purl_ok ? a->purl : (const char *)0;
}

const char *qp_book_url(qp_art_t *a, void *rec) {
    const char *path = cc_str(rec, REC_PATH);
    unsigned book = bk_book_of(path);
    if (!book) return (const char *)0;
    if (book != a->pbook) a->pbook = book, a->burl_ok = bk_art_cover(path, a->burl, sizeof a->burl) != (const char *)0;
    return a->burl_ok ? a->burl : (const char *)0;
}

int qp_srv(void *rec) { return ls_rec_server(rec); }

const char *qp_htext(const qh_entry *e) {
    const char *name = strrchr(e->path, '/');
    return *e->title ? e->title : name ? name + 1 : e->path;
}

int qp_stream(void) {
    int t = mclGetPlayType();
    return t == QP_STREAM_A || t == QP_STREAM_B || t == QP_STREAM_C || t == QP_STREAM_D;
}

int qp_can_edit(unsigned n) { return n != 0 && !qp_stream() && mclGetPlayType() != 1 && pod_clear_ready(); }

void qp_next_repeat(void) {
    int mode = mclGetPlayMode();
    pod_set_repeat(mode == MODE_REPEAT_ALL ? MODE_REPEAT_ONE : mode == MODE_REPEAT_ONE ? MODE_ORDER : MODE_REPEAT_ALL);
}

int qp_do_clear(void) {
    int r = pod_clear_upnext(1);
    if (r == 1) na_drop_source(), td_autoplay_stop(1), sb_autoplay_stop(1);
    return r;
}

int qp_fold_row(void *list, int row) {
    const char *path;
    if (row < 0 || !list || mclGetPlayType() != 1) return 0;
    path = cc_str(deque_at(list, (unsigned)row), REC_PATH);
    return !pc_is_path(path) && !bk_is_path(path);
}

int qp_hshow_row(void *list, int row, int fold) {
    void *rec;
    const char *path;
    if (fold || row < 0 || !list || qp_stream()) return 0;
    rec = deque_at(list, (unsigned)row);
    path = cc_str(rec, REC_PATH);
    return !pc_is_path(path) && !bk_is_path(path) && !qp_srv(rec);
}

qh_entry *qp_hread(void *list, int row, int *count) {
    void *rec;
    const char *path;
    qh_entry *he;
    int n, i, k, cue;
    *count = 0;
    he = qhist_load(&n);
    if (!he) return (qh_entry *)0;
    rec = deque_at(list, (unsigned)row);
    path = cc_str(rec, REC_PATH), cue = I(rec, REC_CUE_START);
    for (i = k = 0; i < n; ++i) {
        if (he[i].cue == cue && !strcmp(he[i].path, path)) continue;
        if (k != i) he[k] = he[i];
        ++k;
    }
    if (!k) {
        qhist_free(he);
        return (qh_entry *)0;
    }
    *count = k;
    return he;
}

static int qp_is_dir(const char *path, unsigned e, const char *dir) {
    unsigned i;
    for (i = 0; dir[i] && i < e && path[i] == dir[i]; ++i) {
    }
    return !dir[i] && i == e;
}

void qp_folder(const char *path, char *out, unsigned size) {
    unsigned e = (unsigned)strlen(path), p, n;
    const char *name;
    while (e && path[e - 1] != '/') --e;
    if (e) --e;
    p = e;
    while (p && path[p - 1] != '/') --p;
    name = path + p, n = e - p;
    if (qp_is_dir(path, e, "/mnt/mmc")) name = "SD", n = 2;
    if (qp_is_dir(path, e, "/mnt/usb")) name = "OTG", n = 3;
    if (n > size - 1) n = size - 1;
    memcpy(out, name, n);
    out[n] = 0;
}

static void *qp_hist_lookup(const qh_entry *e, int quiet) {
    static const char head[] = "select * from songtable where fileurl=";
    unsigned i;
    char *sql;
    void *dq = (void *)0, *row = (void *)0, *one;
    sql = calloc(sizeof head + 2 * strlen(e->path) + 2, 1);
    if (!sql) {
        if (!quiet) pod_toast(TR("Not enough memory"));
        return (void *)0;
    }
    memcpy(sql, head, sizeof head - 1);
    *so_quoted(sql + sizeof head - 1, e->path) = 0;
    if (toolsQueryDbTable(STOCK_DB_PATH, sql, STOCK_SONG_ROW, 0) >= 0) dq = *(void **)PDEQ_TOOLS_TMP;
    free(sql);
    for (i = 0; dq && i < deque_size(dq) && !row; ++i)
        if (I(deque_at(dq, i), REC_CUE_START) == e->cue) row = deque_at(dq, i);
    one = row ? so_row_deque(row) : (void *)0;
    if (dq) deque_clear(dq);
    if (!row || !one) {
        if (!quiet) pod_toast(TR(row ? "Not enough memory" : "Not found"));
        return (void *)0;
    }
    return one;
}

void *qp_hist_find(const qh_entry *e) { return qp_hist_lookup(e, 0); }

void *qp_hist_find_quiet(const qh_entry *e) { return qp_hist_lookup(e, 1); }

int qp_hist_play(void *list, unsigned count, const qh_entry *e) {
    unsigned i;
    int r, at = -1;
    void *one, *q;
    for (i = 0; i < count && at < 0; ++i) {
        void *rec = deque_at(list, i);
        if (I(rec, REC_CUE_START) == e->cue && !strcmp(cc_str(rec, REC_PATH), e->path)) at = (int)i;
    }
    if (at < 0) {
        one = qp_hist_find(e);
        if (!one) return 0;
        r = upnext_add(one, 0);
        deque_destroy(one);
        if (r < 0) {
            rowmenu_upnext_toast(r, 0);
            return 0;
        }
        q = *(void **)PLAY_QUEUE;
        at = mclGetPlayPos() + 1;
        if (r != UPNEXT_ADDED || !q || (unsigned)at >= deque_size(q) ||
            I(deque_at(q, (unsigned)at), REC_CUE_START) != e->cue ||
            strcmp(cc_str(deque_at(q, (unsigned)at), REC_PATH), e->path))
            return 1;
    }
    start_playqueue(at);
    *(unsigned char *)FORCE_REFRESH = 1;
    return 1;
}

void qp_edit_toast(int r) {
    if (r == POD_EDIT_DLNA) pod_toast(TR("Not available while DLNA is on"));
}

int qp_row_act(unsigned at, unsigned base, unsigned count, unsigned n, int act) {
    int r = act == RMQ_NEXT    ? pod_queue_move(at, base)
            : act == RMQ_AFTER ? pod_queue_move(at, count - 1)
                               : pod_queue_remove(at, 1);
    qp_edit_toast(r);
    if (act == RMQ_REMOVE && r == POD_EDIT_OK && n == 1) na_drop_source(), td_autoplay_stop(1), sb_autoplay_stop(1);
    return r;
}
