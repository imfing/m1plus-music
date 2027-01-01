/* The LVGL Podcasts page, stock side: every level of Podcasts in one LVGL window — Shows, Show, All Episodes,
 * Episode, All Shows, Subscriptions, Downloaded, Saved, Discover (Apple charts), Directory Search (Apple Podcasts /
 * Podcast Index + feed URLs), Show Preview & Subscribe, In-Show Search, Import from Card, and all three multi-select
 * modes (docs/modules/lvgl.md). patch/lvgl/lvlist.c draws it; patch/pcmodel.c and patch/pcnet.c are the
 * engine.
 */
#include "offsets.inc"
#include "stock.h"
#include "i18n.h"
#include "home.h"
#include "fnv.h"
#include "common.h"
#include "entries.h"
#include "covercache.h"
#include "grid.h"
#include "pins.h"
#include "scrobble.h"
#include "songops.h"
#include "keyboard.h"
#include "search.h"
#include "podcasts.h"
#include "pcfeed.h"
#include "pcjson.h"
#include "pcnet.h"
#include "pcregion.h"
#include "pcdetail.h"
#include "lvlists.h"
#include "lvconfirm.h"

int lvu_text_w(const char *text, unsigned px); /* patch/lvgl/lvcore.c: only while LVGL is up */

enum { LPC_BACK = LVL_OWN, LPC_GLOBE, LPC_MORE, LPC_FIND };
enum { LPC_PULL_DIR = SR_BY + PC_SORT_REFRESHED + 1, LPC_PULL_FIND }; /* pull-to-search LVL_PICK ids, above SR_* */
enum { LPC_SHELF, LPC_SHOWS, LPC_LIB, LPC_NSEC };
enum { LPC_ALL, LPC_DISC, LPC_DLS, LPC_SUBS, LPC_SAVED }; /* the Library rows */
/* The levels: Shows, Show, All Episodes, Episode, Library pages, Discover, Directory Search, In-Show Search. */
enum {
    LPL_SHOWS,
    LPL_SHOW,
    LPL_ALLEPS,
    LPL_EPISODE,
    LPL_ALLSHOWS,
    LPL_SUBS,
    LPL_DLS,
    LPL_SAVED,
    LPL_DISC,
    LPL_SEARCH,
    LPL_FIND
};
enum { LSS_IDLE = 0, LSS_WAIT = 1, LSS_RUN = 2, LSS_DONE = 3 };
enum { LSP_NONE = 0, LSP_SEARCH = 1, LSP_PREVIEW = 2 };

#define LPC_TILES 16
#define LPC_COVER_DIFF 40 /* levels a square's mean may differ between two JPEGs of one picture */
#define LPC_TICK_MS 1000 /* patch/podcasts.c PG_TICK_MS */
#define LPC_ROWS 12
#define LPC_DEPTH 8 /* levels under the one in front */
#define LPC_IP 40 /* patch/podcasts.c PG_IP_MAX */
#define LPC_DLD 300 /* PG_DLD_MAX */
#define LPC_TOAST_W 300
#define LPC_DNA 32

typedef struct {
    unsigned char level, full;
    int off;
    unsigned show, feed, ep;
} lpc_at_t;

typedef struct { /* a row of Downloaded or Saved: the episode, and the folder's hash of its show */
    unsigned show, ep, key, hash, when, kb, dur, pub; /* ep: pg_ep_key; key: the download's */
    char file[PC_FILE], title[PC_TITLE];
} lpc_dl_t;

typedef struct { /* one scan of the card: In Progress in 0 .. nip - 1, Downloaded from LPC_IP on, in the order `ord` */
    lpc_dl_t row[LPC_IP + LPC_DLD];
    unsigned short ord[LPC_DLD];
    unsigned sv_h[LPC_DLD], sv_d[LPC_DLD]; /* the saved episodes' ring keys and shows */
    int level, ready, nip, nd, nsv, free_ok, dirty;
    unsigned n, kb, free_kb;
} lpc_dls_t;

static struct {
    void *win;
    lvl_model m;
    lvs_t art; /* the covers in view */
    lvu_nav nav[4];
    char root[PC_FILE + 20];
    pc_show_t *shows; /* PC_MAX_SHOWS + 1: last slot holds a Preview show */
    int nshows;
    int level, depth, full; /* full: the episodes are the complete list, All Episodes' */
    lpc_at_t back[LPC_DEPTH];
    /* the Shows level */
    pc_cont_t cont[PP_SHELF_MAX];
    int ncont, nlib, saved, search, has_line, has_import;
    int by, turned; /* the shows' order: PC_SORT_*, turned round */
    unsigned char lib[5];
    unsigned start[LPC_NSEC];
    pg_tot_t tot;
    /* a show: si (-1: none) and its episodes */
    int si;
    unsigned show, feed; /* the folder's and the feed address's hashes: a refresh may rename the folder */
    pc_ep_t *eps;
    int neps, nshown, latest, arch, more, more_busy;
    int filt, nvis;
    unsigned short *vis; /* the Filter's rows */
    unsigned aopen, acnt; /* See All's fetch is for this show; the count on its row */
    /* an episode */
    unsigned ep; /* preview: index in the held feed; otherwise pg_ep_key */
    int at, ep_saved, ep_hashed;
    char *notes;
    unsigned *pic;
    unsigned tone;
    int have_pic;
    int light; /* the theme `pic` and the ground were made in */
    /* the episode's own cover: its pixels, held while have_cover; the key asked for, whether the job runs for it, and a picture that came and waits for a page at rest at its top */
    unsigned *cover, cv_key;
    int have_cover, cv_placeholder, cv_ask, cv_new;
    /* All Shows, Subscriptions */
    int order[PC_MAX_SHOWS], norder;
    /* Downloaded, Saved: the rows shown and those of a scan under way (sc: the one scanning, show `scan`; 0 none) */
    lpc_dls_t *dl, *spare, *sc;
    int scan;
    /* a refresh asked here */
    int refreshing, done, part, cancelling;
    unsigned cur_h;
    lvl_modal modal;
    char modal_cnt[32];
    unsigned *under; /* snapshot for in-window cover morph (Shows -> Show) */
    /* the open sheet's subject */
    unsigned tl, key, ring;
    int held_row;
    lvl_choice choice[LPC_ROWS];
    char value[LPC_ROWS][48], label[80];
    int off, keep_off;
    int woke, was_shown;
    char saved_kb[KB_MAX_LONG + 1];
    unsigned gen, dgen, rev, playing, look;
    char note[120], title[PC_TITLE], pill[110], ep_pill[72];
    char sub[160];
    /* Select mode (Downloaded, Subscriptions, Show / All Episodes) */
    m1_sel_t ms;
    lvs_head selhead;
    int selecting;
    /* Discover (LPL_DISC), Directory Search (LPL_SEARCH) and Preview (preview == 1 on LPL_SHOW / LPL_EPISODE) */
    lvk_cfg kb;
    int preview, dtab, doff[2], dtried[2], dfail[2], dpend, dsel, dn;
    unsigned cgen, dna[LPC_DNA];
    int ndna;
    int sstate, scode, spend, loading, pv_disc, srn, rown;
    unsigned sgen, aqh;
    char sq[KB_MAX_LONG + 1], sp_url[PC_URL], sp_id[16], sp_art[PC_URL], sp_eid[32];
    /* In-Show Search (LPL_FIND) */
    int find_open, fnrows, fnterms, fmore;
    unsigned short *frows;
    char fq[KB_MAX + 1], fmline[96];
    /* Control Center shortcut while already open */
    int goto_pend, goto_notes;
    unsigned goto_show;
    char goto_path[PC_FILE * 3 + 24];
} lpc __attribute__((section(".scratch")));
static unsigned lpc_want __attribute__((section(".scratch"))); /* lvpods_open's, for begin */
static int lpc_want_notes __attribute__((section(".scratch")));
static char lpc_want_path[PC_FILE * 3 + 24] __attribute__((section(".scratch")));
static int lpc_began __attribute__((section(".scratch")));

static const pc_show_t *lpc_show(void) { return &lpc.shows[lpc.si]; }
static int lpc_find(unsigned hash) {
    int i;
    for (i = 0; i < lpc.nshows; ++i)
        if (lpc.shows[i].hash == hash) return i;
    return -1;
}
/* The episode of a row: of those the Filter leaves, on the show's page the first PS_SHOW_MAX, then See All. */
static int lpc_ix(int row) { return lpc.vis ? lpc.vis[row] : row; }
static const pc_ep_t *lpc_ep(int row) {
    return row >= 0 && row < lpc.nshown ? &lpc.eps[lpc_ix(row)] : (const pc_ep_t *)0;
}
static lpc_dl_t *lpc_dl(int a) {
    return a < 0 || !lpc.dl               ? (lpc_dl_t *)0
           : a < lpc.dl->nip              ? &lpc.dl->row[a]
           : a < lpc.dl->nip + lpc.dl->nd ? &lpc.dl->row[LPC_IP + lpc.dl->ord[a - lpc.dl->nip]]
                                          : (lpc_dl_t *)0;
}
static int lpc_is_ip(int a) { return lpc.level == LPL_DLS && lpc.dl && a >= 0 && a < lpc.dl->nip; }
static unsigned lpc_playing(void) {
    void *t = cc_playing();
    const char *p = t ? *(const char **)((char *)t + REC_PATH) : (const char *)0;
    return p ? pc_hash(p) : 0;
}

static int lpc_dna(const char *id) {
    unsigned h = pc_hash(id);
    int i;
    for (i = 0; i < lpc.ndna; ++i)
        if (lpc.dna[i] == h) return 1;
    return 0;
}

/* The model. */
static int lpc_cap_fits(const char *text) { return lvu_text_w(text, 15) <= GRID_COVER; }
static int lpc_row_fits(const char *text) { return lvu_text_w(text, 18) <= PP_DL_TEXT_W; }
static int lpc_toast_fits(const char *text) { return lvu_text_w(text, 18) <= LPC_TOAST_W; }
static int lpc_line_fits(const char *text) { return lvu_text_w(text, 15) <= SG_TITLE_W; }

/* The show of an item's cover, -1 for none (a Library row). */
static int lpc_item_show(int i) {
    if (lpc.level == LPL_ALLSHOWS || lpc.level == LPL_SUBS) return lpc.order[i];
    if (lpc.level == LPL_DLS || lpc.level == LPL_SAVED) return lpc_dl(i) ? lpc_find(lpc_dl(i)->show) : -1;
    if (lpc.level != LPL_SHOWS) return -1;
    if (i < (int)lpc.start[LPC_SHOWS]) return lpc.cont[i].show;
    return i < (int)lpc.start[LPC_LIB] ? i - (int)lpc.start[LPC_SHOWS] : -1;
}

static char lpc_path[PC_FILE * 2 + 60] __attribute__((section(".scratch"))); /* a cover's url, longer than lvs's */

static const char *lpc_file(int item, char url[80]) {
    char tp[160];
    int si;
    (void)url;
    if (lpc.level == LPL_DISC) {
        if (!pn_chart_thumb(lpc.dtab, item, tp, sizeof tp)) return (const char *)0;
        snprintf(lpc_path, sizeof lpc_path, "file://%s", tp);
        return lpc_path;
    }
    if (lpc.level == LPL_SEARCH) {
        if (!pn_search_thumb(item, tp, sizeof tp)) return (const char *)0;
        snprintf(lpc_path, sizeof lpc_path, "file://%s", tp);
        return lpc_path;
    }
    si = lpc_item_show(item);
    return si < 0 ? (const char *)0 : pg_cover_url(lpc.root, &lpc.shows[si], lpc_path, sizeof lpc_path);
}

static const unsigned *lpc_cover(int item, int *state) {
    const unsigned *px = lvs_cover(&lpc.art, item, state);
    if (lpc.level != LPL_DISC && lpc.level != LPL_SEARCH && lpc_item_show(item) < 0)
        *state = LVL_ART_NONE, px = (const unsigned *)0; /* (the row's glyph) */
    return px;
}

static void lpc_shows_item(int i, lvl_item *out) {
    static const char *const word[5] = {"See All (%d)", "Discover", "Downloaded", "Subscriptions", "Saved"};
    static const char *const glyph[5] = {0, "pod_ic_discovertile", "pod_ic_dltile", "pod_ic_subtile",
                                         "pod_ic_savetile"};
    int si = lpc_item_show(i), row;
    lpc.sub[0] = 0;
    out->sub = lpc.sub;
    if (i < (int)lpc.start[LPC_SHOWS]) {
        out->title = lpc.cont[i].title;
        pg_cont_left(lpc.cont[i].hash, lpc.sub, sizeof lpc.sub);
    } else if (si >= 0) {
        out->title = lpc.shows[si].title;
        pg_caption(&lpc.shows[si], lpc.by, lpc.sub, sizeof lpc.sub, lpc_cap_fits);
    } else {
        row = lpc.lib[i - (int)lpc.start[LPC_LIB]];
        out->glyph = glyph[row];
        out->flags = row == LPC_ALL ? (LVL_ROW_PLAIN | LVL_ROW_NOHOLD) : (LVL_ROW_CHEVRON | LVL_ROW_NOHOLD);
        if (row == LPC_ALL) {
            snprintf(lpc.label, sizeof lpc.label, TR(word[row]), lpc.nshows);
            out->title = lpc.label;
        } else
            out->title = TR(word[row]);
        if (row == LPC_DISC) snprintf(lpc.sub, sizeof lpc.sub, "%s", TR("Apple Podcasts"));
        if (row == LPC_DLS) pg_lib_dl_sub(lpc.shows, lpc.nshows, &lpc.tot, lpc_row_fits, lpc.sub, sizeof lpc.sub);
        if (row == LPC_SUBS) pg_lib_subs_sub(lpc.shows, lpc.nshows, lpc.sub, sizeof lpc.sub);
        if (row == LPC_SAVED) pg_lib_saved_sub(lpc.saved, lpc.sub, sizeof lpc.sub);
    }
}

static void lpc_dot(const char *word) {
    unsigned n = (unsigned)strlen(lpc.sub);
    if (*word && n < sizeof lpc.sub) snprintf(lpc.sub + n, sizeof lpc.sub - n, "%s%s", n ? " \xc2\xb7 " : "", word);
}

/* A row of All Shows or Subscriptions. */
static void lpc_list_item(int i, lvl_item *out) {
    const pc_show_t *s = &lpc.shows[lpc.order[i]];
    lpc.sub[0] = 0;
    pg_caption(s, lpc.by, lpc.sub, sizeof lpc.sub, lpc_row_fits);
    out->title = s->title, out->sub = lpc.sub;
}

/* s cut with an ellipsis to `room` px at the rows' grey size. */
static void lpc_cut(char *s, int room) {
    unsigned n = (unsigned)strlen(s);
    while (n && lvu_text_w(s, 18) > room) {
        while (n && (s[--n] & 0xC0) == 0x80) {
        }
        memcpy(s + n, "\xe2\x80\xa6", 4);
    }
}

static int lpc_dl_ring(unsigned key) {
    unsigned got = 0, total = 0;
    int code = 0, st = pn_dl_state(key, &code, &got, &total);
    if (st == PN_DL_WAIT) return -1;
    if (st != PN_DL_ACTIVE) return 0;
    if (!total) return -1;
    {
        int pct = (int)((got >> 10) * 100 / ((total >> 10) ? (total >> 10) : 1));
        return 1 + (pct < 0 ? 0 : pct > 100 ? 100 : pct);
    }
}

/* A row of Downloaded or Saved: an In Progress one's state, else "show · date · size", the show's name giving way. */
static void lpc_dl_item(int i, lvl_item *out) {
    const lpc_dl_t *d = lpc_dl(i);
    int si = lpc_find(d->show), room = LIST_TEXT_W;
    char path[PC_FILE * 3 + 24], tail[96], show[PC_TITLE + 3];
    lpc.sub[0] = 0;
    out->title = d->title, out->sub = lpc.sub;
    if (lpc_is_ip(i)) {
        out->ring = lpc_dl_ring(d->key);
        pg_dl_line(d->key, 1, lpc.sub, sizeof lpc.sub);
        return;
    }
    out->flags |= LVL_ROW_NODOTS;
    if (si >= 0 && pg_join_in(lpc.root, path, sizeof path, lpc.shows[si].dir, d->file) && pg_playing(path))
        out->flags |= LVL_ROW_WAVE, room -= 26;
    if (pg_dld_tail(d->hash, d->dur, d->pub, d->kb, tail, sizeof tail))
        out->flags |= LVL_ROW_DIM | LVL_ROW_CHECKED, room -= PS_BADGE_CHECK_W;
    snprintf(show, PC_TITLE, "%s", si >= 0 ? lpc.shows[si].title : "");
    lpc_cut(show, room - lvu_text_w(tail, 18));
    snprintf(lpc.sub, sizeof lpc.sub, "%s%s", show, tail);
}

/* A card of a show (LVL_CARDS): date line, 2-line title, 2-line summary (3 under a one-line title), inline play/download pill, or the plain See All row. */
static void lpc_ep_item(int i, lvl_item *out) {
    const pc_ep_t *e = lpc_ep(i);
    char word[72], path[PC_FILE * 3 + 24];
    int kind, ring;
    if (!e) {
        out->title = lpc.label, out->flags = LVL_ROW_PLAIN | LVL_ROW_NOHOLD | LVL_ROW_NODOTS;
        if (lpc.more_busy) out->ring = -1;
        return;
    }
    lpc.sub[0] = 0;
    if (e->pub) pc_when(e->pub, (unsigned)time((long *)0), lpc.sub, sizeof lpc.sub);
    if (e->dur && e->state != PC_LOCAL) { /* on the card the pill says the length */
        pc_len_text(word, sizeof word, e->dur);
        lpc_dot(word);
    }
    out->title = e->title, out->sub = lpc.sub, out->desc = e->desc;
    if (lpc.preview) {
        out->flags = LVL_ROW_NOHOLD | LVL_ROW_NODOTS;
        return;
    }
    pg_pill_base(lpc_show()->dir, e, &kind, &ring, lpc.ep_pill, sizeof lpc.ep_pill);
    out->pill = lpc.ep_pill;
    if (kind == PK_RING) out->ring = lpc_dl_ring(pn_dl_key(lpc_show()->dir, e->file));
    out->pill_icon = kind == PK_PLAY || kind == PK_RESUME   ? "sg_play"
                     : kind == PK_PAUSED || kind == PK_RING ? "pod_ic_pause"
                     : kind == PK_RETRY                     ? "pc_ic_undo"
                                                            : "pc_ic_down";
    if (kind == PK_PLAY || kind == PK_RESUME) out->flags |= LVL_ROW_PILL_LIGHT;
    if (pg_ep_state(lpc.root, lpc_show()->dir, e) == PC_DONE) out->flags |= LVL_ROW_DIM | LVL_ROW_CHECKED;
    if (e->state == PC_LOCAL) {
        out->flags |= LVL_ROW_LOCAL;
        snprintf(path, sizeof path, "%s/%s/%s", lpc.root, lpc_show()->dir, e->file);
        if (pg_playing(path)) out->flags |= LVL_ROW_WAVE;
    }
}

static void lpc_disc_item(int i, lvl_item *out) {
    static char title[192] __attribute__((section(".scratch")));
    const pj_chart_t *r = pn_chart_item(lpc.dtab, i);
    int dim = r && lpc_dna(r->id);
    if (r)
        snprintf(title, sizeof title, "%d. %s", i + 1, r->name);
    else
        title[0] = 0;
    out->title = title;
    out->sub = !r ? "" : dim ? TR("Not available") : lpc.loading && lpc.dsel == i + 1 ? TR("Loading…") : r->author;
    out->flags = LVL_ROW_NOHOLD | (dim ? LVL_ROW_OFF : 0);
}

static void lpc_srch_item(int i, lvl_item *out) {
    const pj_result_t *r = pn_search_result(i);
    int off = !r || !r->feed[0];
    out->title = r ? r->name : "";
    out->sub = !r ? "" : off ? TR("Not available") : r->author;
    out->flags = LVL_ROW_NOHOLD | (off ? LVL_ROW_OFF : 0);
}

static const pc_ep_t *lpc_find_ep(int i) {
    if (i < 0 || i >= lpc.fnrows || !lpc.frows || lpc.frows[i] >= lpc.neps) return (const pc_ep_t *)0;
    return &lpc.eps[lpc.frows[i]];
}

static void lpc_find_item(int i, lvl_item *out) {
    const pc_ep_t *e;
    char date[48];
    lpc.sub[0] = 0;
    out->sub = lpc.sub, out->flags = LVL_ROW_NOHOLD;
    if (i >= lpc.fnrows) {
        out->title = lpc.fmline;
        out->flags |= LVL_ROW_PLAIN | (lpc.fmore == 2 ? LVL_ROW_DIM : 0);
        if (lpc.fmore == 2) out->ring = -1;
        return;
    }
    if (!(e = lpc_find_ep(i))) {
        out->title = "", out->flags |= LVL_ROW_OFF;
        return;
    }
    date[0] = 0;
    if (e->pub) pc_when(e->pub, (unsigned)time((long *)0), date, sizeof date);
    if (e->state == PC_LOCAL)
        snprintf(lpc.sub, sizeof lpc.sub, date[0] ? "%s \xc2\xb7 %s" : "%s%s", date, TR("Downloaded"));
    else
        snprintf(lpc.sub, sizeof lpc.sub, "%s", date);
    out->title = e->title;
    if (pg_ep_state(lpc.root, lpc_show()->dir, e) == PC_DONE) out->flags |= LVL_ROW_DIM;
}

static void lpc_show_heading(int s, char out[LVL_HDR_MAX]) {
    out[0] = 0;
    if (!s && lpc.level == LPL_SHOW && lpc.nshown) snprintf(out, LVL_HDR_MAX, "%s", TR("Episodes"));
}

static void lpc_heading(int s, char out[LVL_HDR_MAX]) {
    int k = s + (LPC_NSEC - lpc.m.nsec);
    out[0] = 0;
    if (k == LPC_SHELF) snprintf(out, LVL_HDR_MAX, "%s", TR("Continue Listening"));
    if (k == LPC_SHOWS && lpc.nshows) snprintf(out, LVL_HDR_MAX, "%s", TR("Shows"));
}

static void lpc_pill_look(int kind) {
    lpc.m.pill[0] = lpc.pill;
    lpc.m.pill_light = 1;
    lpc.m.pill_icon = kind == PK_SUB                         ? ""
                      : kind == PK_PLAY || kind == PK_RESUME ? "ah_play"
                      : kind == PK_PAUSED || kind == PK_RING ? "pod_ic_pause"
                      : kind == PK_RETRY                     ? "pc_ic_undo"
                                                             : "pc_ic_down";
}

static void lpc_navbar(int more, int globe, int search) {
    static const lvu_nav back = {7, 44, LPC_BACK, "ah_nav_back", "ah_nav_back_down"},
                         dots = {NAV_VIEW_X, NAV_VIEW_W, LPC_MORE, "pod_nav_more", "pod_nav_more_down"},
                         mid = {NAV_VIEW_X, NAV_VIEW_W, LPC_MORE, "pod_nav_moremid", "pod_nav_moremid_down"},
                         right = {260, 60, LVL_PLAYER, "ah_nav_play", "ah_nav_play_down"},
                         disc = {260, 60, LVL_PLAYER, "ah_nav_np", "ah_nav_np_down"},
                         gl = {NAV_VIEW_X, NAV_VIEW_W, LPC_GLOBE, "pod_nav_globe", "pod_nav_globe_down"},
                         mag = {NAV_VIEW_X, NAV_VIEW_W, LPC_FIND, "pod_nav_search", "pod_nav_search_down"};
    int n = 0, left = globe || search;
    lpc.nav[n++] = back;
    if (left) {
        lpc.nav[n] = globe ? gl : mag;
        if (more) lpc.nav[n].x = NAV_CF_X;
        ++n;
    }
    if (more) lpc.nav[n++] = left ? mid : dots;
    lpc.nav[n++] = more || left ? right : disc;
    lpc.m.nav = lpc.nav, lpc.m.nnav = n;
    lpc.m.title_end = more && left ? NAV_CF_X : NAV_VIEW_X;
}

/* The heading of Downloaded's first section; the second has none, only its room. */
static void lpc_dl_heading(int s, char out[LVL_HDR_MAX]) {
    out[0] = 0;
    if (!s) snprintf(out, LVL_HDR_MAX, "%s", TR("In Progress"));
}

static void lpc_tint(void) {
    if ((lpc.level == LPL_SHOW && lpc.have_pic) || (lpc.level == LPL_EPISODE && lpc.m.ep_cover)) {
        lpc.m.bg_top = lvh_ground(lpc.tone, 0, AH_TINT_A_TOP, AH_TINT_A_BOT, AH_TINT_ROWS);
        lpc.m.bg_bot = lvh_ground(lpc.tone, AH_TINT_ROWS - 1, AH_TINT_A_TOP, AH_TINT_A_BOT, AH_TINT_ROWS);
    } else
        lpc.m.bg_top = lpc.m.bg_bot = 0;
}

/* Select mode (Show / All Episodes, Downloaded, Subscriptions). */
static int lpc_can(void *ctx, int i) {
    (void)ctx;
    if (lpc.level == LPL_SUBS) return i >= 0 && i < lpc.norder;
    if (lpc.level == LPL_DLS) {
        const lpc_dl_t *d = lpc_dl(i);
        int code = 0, st;
        unsigned got = 0, total = 0;
        if (!d) return 0;
        if (!lpc_is_ip(i)) return 1;
        st = pn_dl_state(d->key, &code, &got, &total);
        return st != PN_DL_ACTIVE;
    }
    if (lpc.level == LPL_SHOW || lpc.level == LPL_ALLEPS) {
        const pc_ep_t *e = lpc_ep(i);
        int code = 0, st;
        unsigned got = 0, total = 0;
        if (!e) return 0;
        if (e->state == PC_LOCAL) return 1;
        if (e->state != PC_PART || !e->file[0]) return 0;
        st = pn_dl_state(pn_dl_key(lpc_show()->dir, e->file), &code, &got, &total);
        return st == PN_DL_NONE || st == PN_DL_FAILED;
    }
    return 0;
}

static int lpc_mark(int i) { return lpc_can((void *)0, i) ? m1_sel_is(&lpc.ms, i) : -1; }

static unsigned lpc_sel_id(int i) {
    if (lpc.level == LPL_SUBS) return i >= 0 && i < lpc.norder ? lpc.shows[lpc.order[i]].hash : 0;
    if (lpc.level == LPL_SHOW || lpc.level == LPL_ALLEPS) {
        const pc_ep_t *e = lpc_ep(i);
        return !e ? 0 : e->file[0] ? pc_hash(e->file) : e->hash ? e->hash : pg_ep_key(e);
    }
    if (lpc.level == LPL_DLS) {
        const lpc_dl_t *d = lpc_dl(i);
        int si;
        if (!d) return 0;
        if (d->key) return d->key;
        si = lpc_find(d->show);
        return si >= 0 ? pn_dl_key(lpc.shows[si].dir, d->file) : 0;
    }
    return 0;
}

static unsigned *lpc_sel_save(int *n) {
    unsigned *ids, k = 0;
    int i;
    *n = 0;
    if (!lpc.selecting || !lpc.ms.nsel) return (unsigned *)0;
    ids = calloc(lpc.ms.nsel, sizeof *ids);
    if (!ids) return (unsigned *)0;
    for (i = 0; i < (int)lpc.ms.count && k < lpc.ms.nsel; ++i)
        if (m1_sel_is(&lpc.ms, i)) {
            unsigned id = lpc_sel_id(i);
            if (id) ids[k++] = id;
        }
    *n = (int)k;
    return ids;
}

static void lpc_sel_restore(const unsigned *ids, int n, int had, int count) {
    int i, j;
    if (!lpc.selecting) return;
    if (had && !ids) {
        lpc.selecting = 0;
        return;
    }
    lpc.ms.can = lpc_can, lpc.ms.ctx = (void *)0;
    if (!m1_sel_reset(&lpc.ms, (unsigned)count) || !lpc.ms.nmark) {
        lpc.selecting = 0;
        return;
    }
    for (i = 0; i < count && n > 0; ++i) {
        unsigned id = lpc_sel_id(i);
        if (!id || !lpc_can((void *)0, i)) continue;
        for (j = 0; j < n; ++j)
            if (ids[j] == id) {
                m1_sel_toggle(&lpc.ms, i);
                break;
            }
    }
    if (had && !lpc.ms.nsel) lpc.selecting = 0;
}

static void lpc_apply_select(void) {
    static const lvl_tool one = LVS_ONE;
    if (!lpc.selecting) return;
    lvs_select(&lpc.m, &lpc.selhead, &lpc.ms, 0, 0);
    lpc.m.mark = lpc_mark, lpc.m.bar[0] = one, lpc.m.bar_on = lpc.ms.nsel != 0;
    lpc.m.tail = LVL_BARE;
}

static void lpc_model_shows(void) {
    int n;
    lpc.nlib = 0;
    if (lpc.nshows > PP_SHOWS_MAX) lpc.lib[lpc.nlib++] = LPC_ALL;
    if (lpc.search) lpc.lib[lpc.nlib++] = LPC_DISC;
    lpc.lib[lpc.nlib++] = LPC_DLS;
    if (lpc.has_line) lpc.lib[lpc.nlib++] = LPC_SUBS;
    lpc.lib[lpc.nlib++] = LPC_SAVED;
    lpc.start[LPC_SHELF] = 0, lpc.start[LPC_SHOWS] = (unsigned)lpc.ncont;
    n = lpc.nshows > PP_SHOWS_MAX ? PP_SHOWS_MAX : lpc.nshows;
    lpc.start[LPC_LIB] = (unsigned)(lpc.ncont + n);
    lpc.m.count = lpc.ncont + n + lpc.nlib;
    lpc.m.shape = LVL_GRID, lpc.m.cols = 2, lpc.m.side = GRID_COVER;
    lpc.m.shelf_mask = 1 << LPC_SHELF, lpc.m.rows_mask = 1 << LPC_LIB, lpc.m.sec_gap = PP_SEC_GAP;
    lpc.m.nsec = LPC_NSEC, lpc.m.start = lpc.start, lpc.m.hdr = PP_HEAD_PITCH, lpc.m.heading = lpc_heading;
    /* (no shelf, no heading for it; no shows, none for them) */
    if (!lpc.ncont && !lpc.nshows)
        lpc.m.nsec = 1, lpc.m.start = lpc.start + 2, lpc.m.shelf_mask = 0, lpc.m.rows_mask = 1 << 0, lpc.m.hdr = 0;
    else if (!lpc.ncont)
        lpc.m.nsec = LPC_NSEC - 1, lpc.m.start = lpc.start + 1, lpc.m.shelf_mask = 0, lpc.m.rows_mask = 1 << 1;
    lpc.art.count = (int)lpc.start[LPC_LIB];
    lpc.m.item = lpc_shows_item, lpc.m.centre = 1;
    lpc.m.title = TR("Podcasts");
    lpc.note[0] = 0;
    if (lpc.has_line) {
        if (pn_busy() && pn_cancelling())
            snprintf(lpc.note, sizeof lpc.note, "%s", TR("Cancelling…"));
        else
            pg_line_text(lpc.shows, lpc.nshows, lpc.note, sizeof lpc.note);
        if (pn_busy()) lpc.m.line_icon = "@spin";
    }
    lpc.m.line = lpc.note;
    // clang-format off: a translation key stays on one line (test/pod/i18n.py reads the source)
    if (!lpc.nshows) lpc.m.notes = TR("No podcasts. Copy a folder for each show into Podcasts on the card, or put subscriptions.txt there and choose Import from Card in the menu at the top right.");
    // clang-format on
    if (lpc.search) lpc.m.search = TR("Search"), lpc.m.search_id = LPC_PULL_DIR;
    lpc_navbar(lpc.has_line || lpc.has_import || lpc.nshows > 1, lpc.search, 0);
}

/* The show's page, Preview and All Episodes. */
static void lpc_model_show(void) {
    const pc_show_t *s = lpc_show();
    int kind, ring, all = lpc.level == LPL_ALLEPS;
    const char *none = TR(lpc.filt == 2 ? "No downloaded episodes" : "No unplayed episodes");
    lpc.nshown = all || lpc.preview || lpc.nvis <= PS_SHOW_MAX ? lpc.nvis : PS_SHOW_MAX;
    /* The last row: See All, for a show without episodes what to do about it, or that the Filter leaves none. */
    lpc.more = !all && !lpc.preview &&
               (!lpc.neps || (lpc.arch ? lpc.arch > lpc.nshown || lpc.filt : lpc.nvis > lpc.nshown || s->feed[0]));
    lpc.more_busy = 0;
    if (lpc.more) {
        if (!lpc.neps)
            snprintf(lpc.label, sizeof lpc.label, "%s", TR(s->feed[0] ? "Refresh Feed" : "No downloaded episodes"));
        else if (s->feed[0] && !lpc.arch)
            lpc.more_busy = pg_more_text(s->hash, TR("See All"), lpc.label, sizeof lpc.label);
        else
            snprintf(lpc.label, sizeof lpc.label, TR("See All (%d)"), lpc.arch ? lpc.arch : lpc.neps);
    } else if (!all && !lpc.preview && !lpc.nshown) {
        snprintf(lpc.label, sizeof lpc.label, "%s", none);
        lpc.more = 1;
    }
    lpc.m.count = lpc.nshown + lpc.more, lpc.m.shape = LVL_CARDS, lpc.m.tail = lpc.preview ? LVL_BARE : LVL_MENU;
    lpc.m.item = lpc_ep_item, lpc.m.centre = 1, lpc.m.nopin = 1;
    lpc.start[0] = 0, lpc.start[1] = (unsigned)lpc.nshown;
    lpc.m.start = lpc.start, lpc.m.heading = lpc_show_heading, lpc.m.hdr = PS_HEAD_H;
    lpc.m.nsec = lpc.more ? 2 : 1;
    if (lpc.more) lpc.m.rows_mask = 1 << 1;
    snprintf(lpc.title, sizeof lpc.title, "%s", s->title);
    lpc.m.title = lpc.title;
    lpc.note[0] = 0;
    if (!lpc.preview && pn_busy() && s->feed[0]) {
        if (pn_cancelling())
            snprintf(lpc.note, sizeof lpc.note, "%s", TR("Cancelling…"));
        else
            pg_line_text(lpc.shows, lpc.nshows, lpc.note, sizeof lpc.note);
    } else if (!all)
        snprintf(lpc.note, sizeof lpc.note, "%s%s%s", s->category, s->category[0] && s->author[0] ? " \xc2\xb7 " : "",
                 s->author);
    lpc.m.line = lpc.note;
    lpc.art.count = 0;
    if (!lpc.preview && lpc.neps > 0) lpc.m.search = TR("Search"), lpc.m.search_id = LPC_PULL_FIND;
    lpc_navbar(!lpc.preview, 0, !lpc.preview && lpc.neps > 0);
    if (all) {
        lpc.m.head = LVL_COMPACT, lpc.m.hdr = 0, lpc.m.nsec = 0;
        lpc.m.empty = lpc.filt ? none : "";
        lpc_apply_select();
        return;
    }
    lpc.m.head = LVL_COVER, lpc.m.pic = lpc.pic, lpc.m.desc = s->desc;
    lpc_tint();
    if (lpc.preview) {
        snprintf(lpc.pill, sizeof lpc.pill, "%s", TR("Subscribe"));
        lpc_pill_look(PK_SUB);
    } else if (lpc.neps) {
        lpc.latest = pc_order_get(s->hash) ? lpc.neps - 1 : 0;
        pg_latest_label(s->dir, &lpc.eps[lpc.latest], &kind, &ring, lpc.pill, sizeof lpc.pill);
        lpc_pill_look(kind);
        if (kind == PK_RING) lpc.m.pill_ring = lpc_dl_ring(pn_dl_key(s->dir, lpc.eps[lpc.latest].file));
    }
    lpc_apply_select();
}

static void lpc_model_episode(void) {
    const pc_show_t *s = lpc_show();
    const pc_ep_t *e = &lpc.eps[lpc.at];
    char word[72], len[24];
    unsigned got = 0, total = 0;
    int kind, ring, code = 0;
    lpc.m.count = 0, lpc.m.shape = LVL_NAMES, lpc.m.air = PD_BOTTOM;
    snprintf(lpc.title, sizeof lpc.title, "%s", e->title);
    lpc.m.title = lpc.title, lpc.m.head = LVL_EPISODE, lpc.m.pic = lpc.pic, lpc.m.desc = s->title;
    lpc.m.head_flags = lpc.preview ? 0
                                   : ((pg_ep_state(lpc.root, s->dir, e) == PC_DONE ? LVL_ROW_CHECKED : 0) |
                                      (e->state == PC_LOCAL ? LVL_ROW_LOCAL : 0));
    lpc.note[0] = len[0] = 0;
    if (e->pub) pc_when(e->pub, (unsigned)time((long *)0), lpc.note, sizeof lpc.note);
    if (e->dur) pc_len_text(len, sizeof len, e->dur);
    if (lpc.preview && len[0]) { /* no pill to say it */
        unsigned n = (unsigned)strlen(lpc.note);
        snprintf(lpc.note + n, sizeof lpc.note - n, "%s%s", n ? " \xc2\xb7 " : "", len);
    }
    lpc.m.line = lpc.note;
    if (lpc.have_cover)
        lpc.m.ep_cover = lpc.cover;
    else if (lpc.cv_placeholder)
        lpc.m.ep_cover = lpc.pic;
    lpc_tint();
    lpc.m.notes = lpc.notes && *lpc.notes ? lpc.notes : TR("No description");
    if (!lpc.preview) {
        pg_pill_base(s->dir, e, &kind, &ring, word, sizeof word);
        if (kind == PK_DOWN && len[0]) /* "3h 40m · 202 MB": the arrow says Download */
            snprintf(lpc.pill, sizeof lpc.pill, "%s%s%s", len, e->length ? " \xc2\xb7 " : "", e->length ? word : "");
        else if (kind == PK_RING && pn_dl_state(pn_dl_key(s->dir, e->file), &code, &got, &total) == PN_DL_ACTIVE)
            pg_dl_progress(lpc.pill, sizeof lpc.pill, got, total);
        else
            snprintf(lpc.pill, sizeof lpc.pill, "%s", word);
        lpc_pill_look(kind);
        if (kind == PK_RING) lpc.m.pill_ring = lpc_dl_ring(pn_dl_key(s->dir, e->file));
    }
    lpc.art.count = 0;
    lpc_navbar(!lpc.preview, 0, 0);
}

/* The Library rows' pages. */
static void lpc_model_lib(void) {
    static const char *const word[4] = {"Shows", "Subscriptions", "Downloaded", "Saved"};
    const lpc_dls_t *d = lpc.dl;
    lpc.m.shape = LVL_ROWS, lpc.m.side = LIST_ART, lpc.m.tail = LVL_CHEVRON;
    lpc.m.title = TR(word[lpc.level - LPL_ALLSHOWS]);
    if (lpc.level <= LPL_SUBS) {
        lpc.m.count = lpc.norder, lpc.m.item = lpc_list_item;
        if (lpc.level == LPL_SUBS) lpc.m.empty = TR("No subscriptions");
    } else {
        lpc.m.count = d ? d->nip + d->nd : 0, lpc.m.item = lpc_dl_item;
        lpc.m.tail = lpc.level == LPL_DLS && d && d->nip ? LVL_MENU : LVL_BARE;
        if (d && d->ready) lpc.m.empty = TR(lpc.level == LPL_DLS ? "No downloads" : "No saved episodes");
        if (lpc.level == LPL_DLS && d) {
            lpc.note[0] = 0;
            pg_store_line(d->n, d->kb, d->ready, d->free_ok, d->free_kb, lpc_line_fits, lpc.note, sizeof lpc.note);
            lpc.m.line = lpc.note;
        }
        if (lpc.level == LPL_DLS && d && d->nip) {
            lpc.start[0] = 0, lpc.start[1] = (unsigned)d->nip;
            lpc.m.nsec = d->nd ? 2 : 1, lpc.m.start = lpc.start, lpc.m.hdr = PP_HEAD_PITCH;
            lpc.m.heading = lpc_dl_heading, lpc.m.sec_gap = PP_SEC_GAP, lpc.m.nopin = 1;
        }
    }
    lpc.art.count = lpc.m.count;
    lpc_navbar(lpc.level == LPL_SUBS || lpc.level == LPL_DLS, 0, 0);
    lpc_apply_select();
}

static void lpc_model_disc(void) {
    int t = lpc.dtab, cnt = pn_chart_count(t), code = pn_chart_code(t), busy = 0;
    const char *hint = "",
               *cc = pn_chart_state(t) == 2 && pn_chart_country(t)[0] ? pn_chart_country(t) : pcregion_code();
    lpc.m.shape = LVL_ROWS, lpc.m.side = LIST_ART, lpc.m.tail = LVL_CHEVRON, lpc.m.centre = 1;
    lpc.m.title = TR("Discover"), lpc.m.item = lpc_disc_item;
    snprintf(lpc.note, sizeof lpc.note, TR(t ? "Top 25 Episodes in %s" : "Top 25 Shows in %s"), pcregion_name(cc));
    lpc.m.line = lpc.note;
    lpc.m.seg[0] = TR("Shows"), lpc.m.seg[1] = TR("Episodes"), lpc.m.seg_at = t;
    if (pn_chart_held(t))
        lpc.m.count = cnt;
    else if (lpc.dfail[t])
        hint = pg_status_word(lpc.dfail[t]);
    else if (pn_chart_state(t) == 2 && !lpc.dpend && lpc.dtried[t] && code != PN_OK)
        hint = pg_status_word(code);
    else if (pn_chart_state(t) == 2 && !lpc.dpend && lpc.dtried[t] && !cnt)
        hint = TR("No results");
    else
        hint = TR("Loading…"), busy = 1;
    lpc.m.empty = hint, lpc.m.spin = busy;
    lpc.art.count = lpc.m.count;
    if (lpc.search && !lpc.loading) lpc.m.search = TR("Search"), lpc.m.search_id = LPC_PULL_DIR;
    lpc_navbar(0, 0, 1);
}

static void lpc_model_search(void) {
    const char *hint = "";
    int busy = 0;
    lpc.m.head = LVL_COMPACT, lpc.m.shape = LVL_ROWS, lpc.m.side = LIST_ART, lpc.m.tail = LVL_CHEVRON, lpc.m.centre = 1;
    lpc.m.title = TR(pcdir_index() ? "Podcast Index" : "Apple Podcasts");
    lpc.m.kb = &lpc.kb, lpc.m.item = lpc_srch_item;
    if (lpc.loading)
        hint = TR("Loading…"), busy = 1;
    else if (lpc.sstate == LSS_WAIT || lpc.sstate == LSS_RUN)
        hint = TR("Searching…"), busy = 1;
    else if (lpc.sstate == LSS_DONE && lpc.scode != PN_CANCELLED) {
        if (lpc.scode != PN_OK)
            hint = pg_status_word(lpc.scode);
        else if (!lpc.srn)
            hint = TR("No results");
    }
    lpc.m.count = lpc.loading || busy ? 0 : lpc.srn;
    lpc.m.empty = hint, lpc.m.spin = busy;
    lpc.art.count = lpc.m.count;
    lpc_navbar(0, 0, 0);
}

static void lpc_model_find(void) {
    lpc.m.head = LVL_COMPACT, lpc.m.shape = LVL_ROWS, lpc.m.tail = LVL_BARE, lpc.m.centre = 1;
    lpc.m.text_x = 16, lpc.m.text_end = 304;
    snprintf(lpc.title, sizeof lpc.title, "%s", lpc.si >= 0 ? lpc_show()->title : "");
    lpc.m.title = lpc.title, lpc.m.kb = &lpc.kb, lpc.m.item = lpc_find_item;
    lpc.m.count = lpc.fnrows + (lpc.fmore != 0);
    lpc.m.empty = !lpc.m.count && lpc.fnterms ? TR("No results") : "";
    lpc.art.count = 0;
    lpc_navbar(0, 0, 0);
}

/* The level from what was loaded. Nothing of LVGL's: the page may be asleep. */
static void lpc_model(void) {
    memset(&lpc.m, 0, sizeof lpc.m);
    lpc.m.empty = "", lpc.m.foot = "", lpc.m.air = PP_BOTTOM, lpc.m.cover = lpc_cover;
    if (lpc.level == LPL_SHOWS)
        lpc_model_shows();
    else if (lpc.level == LPL_EPISODE)
        lpc_model_episode();
    else if (lpc.level == LPL_DISC)
        lpc_model_disc();
    else if (lpc.level == LPL_SEARCH)
        lpc_model_search();
    else if (lpc.level == LPL_FIND)
        lpc_model_find();
    else if (lpc.level >= LPL_ALLSHOWS)
        lpc_model_lib();
    else
        lpc_model_show();
    if (lpc.refreshing && pn_busy() && !lpc.preview &&
        (lpc.level == LPL_SHOWS || lpc.level == LPL_SHOW || lpc.level == LPL_ALLSHOWS || lpc.level == LPL_SUBS)) {
        int done = 0, total = 0, i;
        unsigned cur = pn_current();
        const char *sname = "";
        pn_progress(&done, &total);
        for (i = 0; cur && i < lpc.nshows; ++i)
            if (lpc.shows[i].feed[0] && pc_hash(lpc.shows[i].feed) == cur) {
                sname = lpc.shows[i].title;
                break;
            }
        lpc.modal.title = TR("Refreshing Podcasts");
        lpc.modal.sub = sname;
        if (pn_cancelling())
            snprintf(lpc.modal_cnt, sizeof lpc.modal_cnt, "%s", TR("Cancelling…"));
        else if (total > 0)
            snprintf(lpc.modal_cnt, sizeof lpc.modal_cnt, "%d/%d", done, total);
        else
            lpc.modal_cnt[0] = 0;
        lpc.modal.count = lpc.modal_cnt;
        lpc.modal.cancel = TR("Cancel");
        lpc.modal.cancelling = pn_cancelling();
        lpc.modal.banner = 1;
        lpc.modal.pct = total > 0 ? (done * 1000 + pn_part()) / total : 0;
        if (lpc.modal.pct > 1000) lpc.modal.pct = 1000;
        lpc.m.modal = &lpc.modal;
    }
    lpc.m.can_edge_pop = lpc.depth > 0 && !lpc.selecting;
}

/* Loading. */
static void lpc_free_eps(void) {
    free(lpc.eps);
    free(lpc.vis);
    lpc.eps = (pc_ep_t *)0, lpc.vis = (unsigned short *)0, lpc.neps = lpc.nvis = 0;
}

static void lpc_free_dls(void) {
    free(lpc.dl);
    free(lpc.spare);
    lpc.dl = lpc.spare = lpc.sc = (lpc_dls_t *)0;
}

static void lpc_blank(void) {
    cc_decode(lpc.win, GRID_PLACEHOLDER, 0, PH_COVER, 1, lpc.pic);
    lvh_round(lpc.pic, PH_COVER, PH_COVER_R);
}

/* A repeated guid cannot identify a preview item, either in the cache or in the store's results. */
static unsigned lpc_cover_guid(void) {
    unsigned guid = lpc.eps[lpc.at].guid;
    if (lpc.preview)
        for (int i = 0; i < lpc.neps; ++i)
            if (i != lpc.at && lpc.eps[i].guid == guid) return 0;
    return guid;
}

/* The key of the episode's own cover: the feed's and the episode's. 0 when none is looked for: no feed, or Podcast
 * Discover is off. */
static unsigned lpc_cover_key(void) {
    unsigned key;
    if (lpc.level != LPL_EPISODE || !lpc.search || !lpc_show()->feed[0] || lpc.at >= lpc.neps) return 0;
    key = pg_ep_key(&lpc.eps[lpc.at]);
    if (lpc.preview && !lpc_cover_guid()) {
        const pf_parser_t *p = pn_preview_parser();
        const pf_item_t *it = p && lpc.at < pf_items(p) ? pf_item(p, lpc.at) : (const pf_item_t *)0;
        if (!it) return 0;
        key = pc_guid_hash(it->url, strlen(it->url)) * FNV_PRIME ^ pc_hash(it->title);
    }
    return pc_hash(lpc_show()->feed) * FNV_PRIME ^ key;
}

/* Whether two PH_COVER pictures are one: no 16 px square inside the rounded corners differs in its mean colour. The
 * store gives the show's picture for an episode without its own. */
static int lpc_same_pic(const unsigned *a, const unsigned *b) {
    int bx, by, x, y, k;
    for (by = 16; by < PH_COVER - 16; by += 16)
        for (bx = 16; bx < PH_COVER - 16; bx += 16) {
            int d[3] = {0, 0, 0};
            for (y = by; y < by + 16; ++y)
                for (x = bx; x < bx + 16; ++x)
                    for (k = 0; k < 3; ++k)
                        d[k] += (int)(a[y * PH_COVER + x] >> 8 * k & 255) - (int)(b[y * PH_COVER + x] >> 8 * k & 255);
            for (k = 0; k < 3; ++k)
                if (d[k] > LPC_COVER_DIFF * 256 || d[k] < -LPC_COVER_DIFF * 256) return 0;
        }
    return 1;
}

/* The episode's own cover from its file, with the ground's colour. */
static void lpc_ep_picture(void) {
    unsigned key = lpc_cover_key();
    char file[80] = "file://";
    lpc.have_cover = 0;
    if (!key) return;
    if (!pn_ep_cover_file(key, file + 7, sizeof file - 7)) {
        if (lpc.have_pic && lpc.eps[lpc.at].own_image) lpc.cv_placeholder = !pcdir_index() && pn_guard() == PN_OK;
        return;
    }
    if (!lpc.cover && !(lpc.cover = calloc(PH_COVER * PH_COVER, 4))) return;
    if (!cc_decode(lpc.win, file, 1, PH_COVER, 1, lpc.cover)) return;
    if (lpc.have_pic && lpc_same_pic(lpc.cover, lpc.pic)) return;
    lpc.have_cover = 1;
    lpc.tone = lvh_tone(key, lpc.cover, PH_COVER * PH_COVER) & 0xffffffu;
    lvh_round(lpc.cover, PH_COVER, PH_COVER_R);
}

/* The look for an episode's cover ends with its page: the job slot is free for the next level's. */
static void lpc_cover_drop(void) {
    if (lpc.cv_ask) pn_cancel(PN_K(PN_KIND_EPCOVER));
    lpc.cv_ask = lpc.cv_new = 0, lpc.cv_key = 0;
}

/* Replace the show cover in place. A compact page keeps its layout until the next visit. */
static int lpc_ep_cover(void) {
    unsigned key = lpc_cover_key(), gen = pn_gen();
    char file[80];
    if (key != lpc.cv_key) {
        lpc_cover_drop();
        if (key && !pn_ep_cover_file(key, file, sizeof file)) {
            const pc_ep_t *e = &lpc.eps[lpc.at];
            int r = pn_ep_cover(key, lpc_cover_guid(), e->title, lpc_show()->title, lpc_show()->feed);
            if (r == PN_BUSY) return 0;
            lpc.cv_ask = r == PN_OK;
            if (lpc.gen == gen) lpc.gen = pn_gen(); /* (the job's start changed nothing on the card) */
        }
        lpc.cv_key = key;
    }
    if (lpc.cv_ask && !pn_ep_cover_busy())
        lpc.cv_ask = 0, lpc.cv_new = lpc.m.ep_cover && pn_ep_cover_file(key, file, sizeof file);
    if (!lpc.cv_new || lvl_off() || lvu_moving() || lvm_up()) return 0;
    lpc.cv_new = 0;
    lpc_ep_picture();
    if (!lpc.have_cover) return 0;
    lpc.m.ep_cover = lpc.cover;
    lpc_tint();
    lvl_redraw();
    return 1;
}

/* The show's picture for the head, the placeholder without one; an episode's own over it. */
static void lpc_picture(void) {
    const char *file;
    lpc.have_cover = lpc.cv_placeholder = 0, lpc.have_pic = 0, lpc.tone = 0, lpc.light = pal_light();
    if (lpc.level != LPL_SHOW && lpc.level != LPL_EPISODE) return;
    if (lpc.preview)
        file = pn_preview_cover() ? "file://" PN_PREVIEW_COVER : (const char *)0;
    else
        file = pg_cover_url(lpc.root, lpc_show(), lpc_path, sizeof lpc_path);
    if (!lpc.pic && !(lpc.pic = calloc(PH_COVER * PH_COVER, 4))) return;
    if (file && cc_decode(lpc.win, file, 1, PH_COVER, 1, lpc.pic)) {
        lpc.tone = lvh_tone(lpc_show()->hash, lpc.pic, PH_COVER * PH_COVER) & 0xffffffu;
        lpc.have_pic = 1;
        lvh_round(lpc.pic, PH_COVER, PH_COVER_R);
    } else
        lpc_blank();
    lpc_ep_picture();
}

/* The head in another theme: its placeholder and its ground. 1 when it changed. */
static int lpc_relight(void) {
    if (lpc.light == pal_light()) return 0;
    lpc.light = pal_light();
    if ((lpc.level != LPL_SHOW && lpc.level != LPL_EPISODE) || !lpc.pic) return 0;
    if (!lpc.have_pic) lpc_blank();
    lpc_tint();
    return 1;
}

/* The covers' tiles at the level's size. 0 without memory. */
static int lpc_tiles(void) {
    int rows, side;
    if (lpc.level == LPL_SHOW || lpc.level == LPL_ALLEPS || lpc.level == LPL_EPISODE || lpc.level == LPL_FIND)
        return lpc.art.tex != (unsigned *)0 || lvs_alloc(&lpc.art, LPC_TILES, GRID_COVER, GRID_R, 1);
    rows = lpc.level != LPL_SHOWS, side = rows ? LIST_ART : GRID_COVER;
    if (lpc.art.tex && lpc.art.side == side) return 1;
    return lvs_alloc(&lpc.art, LPC_TILES, side, rows ? LIST_R : GRID_R, 1);
}

/* The Filter's rows of the episodes loaded. */
static void lpc_filter(void) {
    free(lpc.vis);
    lpc.vis = (unsigned short *)0;
    lpc.nvis = lpc.neps;
    if (!lpc.filt || lpc.neps <= 0) return;
    if (!(lpc.vis = calloc((unsigned)lpc.neps, sizeof *lpc.vis))) {
        lpc.filt = 0;
        pod_toast(TR("Not enough memory"));
    } else
        lpc.nvis = pg_filter_vis(lpc.root, lpc_show()->dir, lpc.eps, lpc.neps, lpc.filt, lpc.vis);
}

/* Downloaded and Saved: the card read a show a tick. A first scan shows its rows as they come; a later one replaces the
 * rows when it is done. */
static lpc_dl_t *lpc_dl_fill(lpc_dl_t *d, const pc_show_t *s, const char *file, const char *title) {
    memset(d, 0, sizeof *d);
    d->show = s->hash;
    snprintf(d->file, sizeof d->file, "%s", file);
    snprintf(d->title, sizeof d->title, "%s", title);
    return d;
}

static int lpc_rank(const lpc_dls_t *d, unsigned hash) {
    int i;
    for (i = 0; i < d->nsv; ++i)
        if (d->sv_h[i] == hash) return i;
    return -1;
}

typedef struct {
    unsigned *ids;
    int nsel, changed;
} lpc_scan_change_t;

/* Save marks once, just before the first change to the displayed rows. */
static void lpc_scan_changing(lpc_scan_change_t *change) {
    if (change->changed) return;
    change->changed = 1;
    if (lpc.selecting) change->ids = lpc_sel_save(&change->nsel);
}

/* A Downloaded row, the newest first; past LPC_DLD the oldest goes. */
static void lpc_dl_insert(lpc_dls_t *d, const pc_show_t *s, const pc_ep_t *e, unsigned when, unsigned kb,
                          lpc_scan_change_t *change) {
    lpc_dl_t *r;
    int pos, slot;
    ++d->n, d->kb += kb;
    if (d->nd >= LPC_DLD && when <= d->row[LPC_IP + d->ord[d->nd - 1]].when) return;
    if (d == lpc.dl) lpc_scan_changing(change);
    if (d->nd >= LPC_DLD)
        slot = d->ord[--d->nd];
    else
        slot = d->nd;
    for (pos = 0; pos < d->nd && d->row[LPC_IP + d->ord[pos]].when >= when; ++pos) {
    }
    memmove(&d->ord[pos + 1], &d->ord[pos], (unsigned)(d->nd - pos) * sizeof *d->ord);
    d->ord[pos] = (unsigned short)slot, ++d->nd;
    r = lpc_dl_fill(&d->row[LPC_IP + slot], s, e->file, e->title);
    r->ep = pg_ep_key(e), r->hash = e->hash, r->when = when, r->kb = kb, r->dur = e->dur, r->pub = e->pub;
}

static void lpc_scan_show(lpc_dls_t *d, const pc_show_t *s, lpc_scan_change_t *change) {
    int m = 0, k, j, saved = d->level == LPL_SAVED;
    pc_ep_t *all;
    for (k = 0; saved && k < d->nsv && d->sv_d[k] != s->hash; ++k) {
    }
    if (saved && k == d->nsv) return;
    if (!(all = pc_load_recent(s, &m))) return;
    for (k = 0; k < m; ++k) {
        const pc_ep_t *e = &all[k];
        unsigned mt, kb;
        if (!e->file[0]) continue;
        if (e->state == PC_LOCAL) {
            int rank = saved ? lpc_rank(d, e->hash) : 0;
            if (rank >= 0 && pc_stat(lpc.root, s->dir, e->file, &mt, &kb))
                lpc_dl_insert(d, s, e, saved ? ~0u - (unsigned)rank : mt ? mt : e->pub, kb, change);
            continue;
        }
        if (saved) continue;
        for (j = 0; j < d->nip && (d->row[j].show != s->hash || strcmp(d->row[j].file, e->file)); ++j) {
        }
        if (j == d->nip && (e->state != PC_PART || d->nip >= LPC_IP)) continue;
        if (d == lpc.dl) lpc_scan_changing(change);
        if (j == d->nip) { /* (a paused one: the worker does not hold it) */
            lpc_dl_fill(&d->row[d->nip++], s, e->file, e->title)->key = pn_dl_key(s->dir, e->file);
        } else
            snprintf(d->row[j].title, sizeof d->row[j].title, "%s", e->title);
        d->row[j].ep = pg_ep_key(e);
    }
    free(all);
}

/* A scan begins: the worker's downloads listed. */
static void lpc_scan_start(void) {
    char dir[PC_FILE], file[PC_FILE];
    int i, k, code;
    unsigned key;
    lpc_dls_t *d;
    if (lpc.dl && lpc.dl->level != lpc.level) lpc_free_dls();
    if (lpc.dl && lpc.dl->ready) {
        if (!lpc.spare) lpc.spare = calloc(1, sizeof *d);
        d = lpc.spare;
    } else {
        if (!lpc.dl) lpc.dl = calloc(1, sizeof *d);
        d = lpc.dl;
    }
    lpc.sc = d, lpc.scan = 0;
    if (!d) {
        pod_toast(TR("Not enough memory"));
        return;
    }
    d->level = lpc.level, d->ready = d->dirty = d->nip = d->nd = d->nsv = d->free_ok = 0, d->n = d->kb = 0;
    if (d->level == LPL_SAVED) {
        d->nsv = pg_saved_read(lpc.root, d->sv_h, d->sv_d);
        return;
    }
    for (i = 0; d->nip < LPC_IP && (key = pn_dl_listed(i, dir, file, &code)); ++i) {
        for (k = 0; k < lpc.nshows && strcmp(lpc.shows[k].dir, dir); ++k) {
        }
        if (k < lpc.nshows) lpc_dl_fill(&d->row[d->nip++], &lpc.shows[k], file, file)->key = key;
    }
    d->free_ok = pn_free_kb(lpc.root, &d->free_kb);
}

/* Publish row changes every eight shows, immediately while selecting, and always finish the storage line. */
static void lpc_scan_step(void) {
    lpc_dls_t *d = lpc.sc;
    lpc_scan_change_t change = {0};
    if (lpc.scan < lpc.nshows) lpc_scan_show(d, &lpc.shows[lpc.scan++], &change);
    if (lpc.scan >= lpc.nshows) {
        d->ready = 1, lpc.sc = (lpc_dls_t *)0;
        if (d != lpc.dl) {
            lpc_scan_changing(&change);
            lpc.spare = lpc.dl, lpc.dl = d;
        }
    }
    d->dirty |= change.changed;
    if (!d->ready && (!d->dirty || (!lpc.selecting && (lpc.scan & 7)))) return;
    if (change.changed && lpc.selecting) lpc_sel_restore(change.ids, change.nsel, lpc.ms.nsel > 0, d->nip + d->nd);
    free(change.ids);
    lpc_model();
    if (d->dirty) lvs_empty(&lpc.art);
    d->dirty = 0;
    lvl_changed(1);
}

/* Back to the level under this one, without loading it; 0 when there is none. */
static int lpc_pop(void) {
    const lpc_at_t *a;
    if (!lpc.depth) return 0;
    lpc_cover_drop();
    a = &lpc.back[--lpc.depth];
    lpc.level = a->level, lpc.full = a->full, lpc.off = a->off, lpc.show = a->show, lpc.feed = a->feed, lpc.ep = a->ep;
    lpc.keep_off = -1;
    return 1;
}

/* The episode of the episode page, in the list it was opened from (else the complete one). 0 when it is gone. */
static int lpc_load_episode(void) {
    const pc_show_t *s = lpc_show();
    int m = 0, k = 0;
    for (;;) {
        lpc.eps = pc_load_fit(s, &m, lpc.full);
        for (k = 0; lpc.eps && k < m && pg_ep_key(&lpc.eps[k]) != lpc.ep; ++k) {
        }
        if ((lpc.eps && k < m) || lpc.full) break;
        free(lpc.eps);
        lpc.full = 1;
    }
    if (!lpc.eps || k == m) {
        lpc_free_eps();
        return 0;
    }
    lpc.neps = lpc.nvis = m, lpc.at = k;
    lpc_filter();
    lpc.ep_saved = pg_save_state(lpc.root, s, &lpc.eps[k]);
    lpc.ep_hashed = pg_ep_hash(lpc.root, s->dir, &lpc.eps[k]) != 0;
    if (!lpc.notes) lpc.notes = calloc(PF_NOTE + 1, 1);
    if (lpc.notes) pg_note(lpc.root, s->dir, &lpc.eps[k], lpc.notes);
    return 1;
}

static void lpc_find_close(void);
static void lpc_find_match(void);
static void lpc_find_hold(void);

/* The card read again for the level. A show or an episode that is gone leaves for a level under it. */
static void lpc_load(void) {
    int i, m;
    lpc.gen = pn_gen(), lpc.dgen = pn_dl_gen(), lpc.rev = pc_rev(), lpc.playing = lpc_playing();
    lpc.nshows = pc_scan_shows(lpc.shows, PC_MAX_SHOWS);
    lpc.by = pc_sort_read(&lpc.turned);
    lpc.search = pcsearch_setting();
    lpc.has_line = 0;
    for (i = 0; i < lpc.nshows; ++i) lpc.has_line |= lpc.shows[i].feed[0] != 0;
    if (lpc.preview && (lpc.level == LPL_SHOW || lpc.level == LPL_EPISODE)) {
        lpc.si = PC_MAX_SHOWS;
        if (lpc.level == LPL_EPISODE) {
            const pf_parser_t *p = pn_preview_parser();
            lpc.at = lpc.ep < (unsigned)lpc.neps ? (int)lpc.ep : 0;
            if (!lpc.notes) lpc.notes = calloc(PF_NOTE + 1, 1);
            if (lpc.notes) {
                const char *nt = p && lpc.at < pf_items(p) ? pf_note(p, lpc.at) : "";
                const pf_item_t *it = p && lpc.at < pf_items(p) ? pf_item(p, lpc.at) : (const pf_item_t *)0;
                snprintf(lpc.notes, PF_NOTE + 1, "%s",
                         nt[0]               ? nt
                         : it && it->desc[0] ? it->desc
                                             : lpc.eps[lpc.at].desc);
            }
        }
        return;
    }
    if (lpc.level == LPL_DISC || lpc.level == LPL_SEARCH) return;
again:
    lpc.si = -1;
    lpc_free_eps();
    if ((lpc.level >= LPL_SHOW && lpc.level <= LPL_EPISODE) || lpc.level == LPL_FIND) {
        lpc.si = lpc_find(lpc.show);
        for (i = 0; lpc.si < 0 && lpc.feed && i < lpc.nshows; ++i)
            if (lpc.shows[i].feed[0] && pc_hash(lpc.shows[i].feed) == lpc.feed) lpc.si = i;
        if (lpc.si >= 0) {
            const pc_show_t *s = lpc_show();
            lpc.show = s->hash, lpc.feed = s->feed[0] ? pc_hash(s->feed) : 0;
            if (lpc.level == LPL_EPISODE) {
                if (lpc_load_episode()) return;
            } else {
                int full = lpc.level == LPL_ALLEPS || (lpc.level == LPL_FIND && pc_has_archive(s));
                m = 0;
                lpc.eps = full ? pc_load_fit(s, &m, 1) : pc_load_recent(s, &m);
                if (lpc.eps) {
                    lpc.neps = m, lpc.arch = pc_has_archive(s) ? pc_count_all(s) : 0;
                    if (lpc.level == LPL_FIND) {
                        lpc_find_hold();
                        lpc_find_match();
                    } else
                        lpc_filter();
                    return;
                }
                pod_toast(TR("Not enough memory"));
            }
        }
        if (lpc.level == LPL_FIND) lpc_find_close();
        if (!lpc_pop()) lpc.level = LPL_SHOWS;
        goto again;
    }
    if (lpc.level == LPL_SHOWS) {
        lpc.depth = 0, lpc.show = lpc.feed = 0, lpc.filt = 0, lpc.preview = 0;
        lpc_free_dls();
        lpc.saved = pg_saved_read(lpc.root, (unsigned *)0, (unsigned *)0);
        lpc.has_import = pn_import_found(lpc.root) > 0;
        lpc.ncont = pc_continue(lpc.shows, lpc.nshows, lpc.cont, PP_SHELF_MAX);
        /* A partial scan's next index belongs to the previous order. Sorting leaves pn_gen unchanged. */
        if (lpc.tot.on || !lpc.tot.ok || lpc.tot.gen != lpc.gen) pg_tot_start(&lpc.tot, lpc.nshows);
    } else if (lpc.level == LPL_ALLSHOWS) {
        for (i = 0; i < lpc.nshows; ++i) lpc.order[i] = i;
        lpc.norder = lpc.nshows;
    } else if (lpc.level == LPL_SUBS) {
        for (i = lpc.norder = 0; i < lpc.nshows; ++i)
            if (lpc.shows[i].feed[0]) lpc.order[lpc.norder++] = i;
    } else
        lpc_scan_start();
}

static void lpc_morph_drop(void) {
    lvl_morph_drop();
    free(lpc.under);
    lpc.under = (unsigned *)0;
}

/* Loaded and built again, standing at `off`. */
static void lpc_redo_slide(int off, int dir) {
    int was = lpc.level, nsel = 0, had = lpc.selecting && lpc.ms.nsel > 0;
    int keep_art = lpc.level == LPL_SHOWS && lpc.art.tex && lpc.art.side == GRID_COVER;
    unsigned prev_gen = lpc.gen;
    int prev_nshows = lpc.nshows, prev_ncont = lpc.ncont, i;
    pc_cont_t prev_cont[PP_SHELF_MAX];
    unsigned *ids = lpc.selecting ? lpc_sel_save(&nsel) : (unsigned *)0;
    if (keep_art && prev_ncont > 0) memcpy(prev_cont, lpc.cont, (unsigned)prev_ncont * sizeof prev_cont[0]);
    lpc_morph_drop();
    lpc.keep_off = -1;
    lpc_load();
    if (lpc.level != was) lpc.selecting = 0;
    if (keep_art) {
        if (lpc.level != LPL_SHOWS || lpc.gen != prev_gen || lpc.nshows != prev_nshows || lpc.ncont != prev_ncont)
            keep_art = 0;
        for (i = 0; keep_art && i < prev_ncont; ++i)
            if (lpc.cont[i].hash != prev_cont[i].hash || lpc.cont[i].show != prev_cont[i].show) keep_art = 0;
    }
    lpc_picture();
    lpc_tiles();
    if (!keep_art) lvs_empty(&lpc.art);
    lpc_model();
    if (lpc.selecting) {
        lpc_sel_restore(ids, nsel, had, lpc.m.count);
        lpc_model();
    }
    free(ids);
    lvl_again_slide(&lpc.m, off, dir);
}

static void lpc_redo(int off) { lpc_redo_slide(off, 0); }

/* The same level, the card read again: the objects stay while the level is the same, so gestures and sheets are not torn down. */
static void lpc_reload(void) {
    int count = lpc.m.count, nnav = lpc.m.nnav, level = lpc.level, pill = lpc.m.pill[0] != 0;
    int off = lpc.keep_off >= 0 ? lpc.keep_off : lvl_off();
    int nsec = lpc.m.nsec, mask = lpc.m.rows_mask, shelf = lpc.m.shelf_mask, line = lpc.m.line && *lpc.m.line;
    int sel = lpc.selecting, nsel = 0, had = sel && lpc.ms.nsel > 0;
    unsigned *ids;
    if (lpc.level == LPL_DISC || lpc.level == LPL_SEARCH || lpc.preview) return;
    if (lpc.level == LPL_FIND) {
        lpc_load();
        if (lpc.level == LPL_FIND) {
            lpc_model();
            lvl_changed(0);
        } else
            lpc_redo(0);
        return;
    }
    ids = sel ? lpc_sel_save(&nsel) : (unsigned *)0;
    lpc_load();
    if (level != lpc.level) lpc.selecting = 0;
    lpc_model();
    if (lpc.selecting) {
        lpc_sel_restore(ids, nsel, had, lpc.m.count);
        lpc_model();
    }
    free(ids);
    if (level != lpc.level) {
        lpc_morph_drop();
        lpc.keep_off = -1;
        lpc_picture();
        lpc_tiles();
        lvs_empty(&lpc.art);
        lvl_again_slide(&lpc.m, 0, -1);
    } else if (level != LPL_SHOW && level != LPL_EPISODE && sel == lpc.selecting && count == lpc.m.count &&
               nnav == lpc.m.nnav && pill == (lpc.m.pill[0] != 0) && nsec == lpc.m.nsec && mask == lpc.m.rows_mask &&
               shelf == lpc.m.shelf_mask && line == (lpc.m.line && *lpc.m.line)) {
        lpc.keep_off = -1;
        lvs_empty(&lpc.art);
        lvl_redraw();
    } else if (!lvm_up()) {
        lpc.keep_off = -1;
        lvs_empty(&lpc.art);
        if (lpc.level == LPL_ALLEPS)
            lvl_again(&lpc.m, off);
        else
            lvl_changed(1);
    } else { /* (once the sheet has closed) */
        if (lpc.level == LPL_ALLEPS && lpc.keep_off < 0) lpc.keep_off = off;
        lvl_changed(1), lpc.gen = pn_gen() - 1;
    }
}

/* The level in front goes under the next one. */
static void lpc_push(void) {
    lpc_at_t *a;
    lpc_cover_drop();
    if (lpc.depth == LPC_DEPTH) /* (the oldest but the shows goes) */
        memmove(&lpc.back[1], &lpc.back[2], (LPC_DEPTH - 2) * sizeof *lpc.back), --lpc.depth;
    a = &lpc.back[lpc.depth++];
    a->level = (unsigned char)lpc.level, a->full = (unsigned char)lpc.full, a->off = lvl_off();
    a->show = lpc.show, a->feed = lpc.feed, a->ep = lpc.ep;
}

/* A level over this one: of the same show, or a Library row's. */
static void lpc_go(int level) {
    lpc_push();
    lpc.level = level;
    if (level == LPL_ALLEPS) lpc.full = 1;
    lpc_redo_slide(0, 1);
}

/* A show's page, or an episode's (`ep`), over this one. */
static void lpc_goto_show(int level, unsigned show, unsigned ep) {
    lpc_push();
    lpc.full = level == LPL_EPISODE && (lpc.level == LPL_ALLEPS || (lpc.level == LPL_FIND && lpc.arch));
    lpc.level = level, lpc.show = show, lpc.feed = 0, lpc.ep = ep;
    lpc_redo_slide(0, 1);
}

static void lpc_open_show(int si) {
    if (lpc.show != lpc.shows[si].hash) lpc.filt = 0;
    lpc_goto_show(LPL_SHOW, lpc.shows[si].hash, 0);
}

static void lpc_open_show_morph(int si, int x, int y, int side, unsigned *snap) {
    if (!snap || side <= 0) {
        free(snap);
        lpc_open_show(si);
        return;
    }
    if (lpc.show != lpc.shows[si].hash) lpc.filt = 0;
    lpc_push();
    lpc.full = 0, lpc.level = LPL_SHOW, lpc.show = lpc.shows[si].hash, lpc.feed = 0, lpc.ep = 0;
    lpc_morph_drop();
    lpc.keep_off = -1;
    lpc_load();
    if (lpc.level != LPL_SHOW) {
        free(snap);
        lpc.selecting = 0;
        lpc_picture();
        lpc_tiles();
        lvs_empty(&lpc.art);
        lpc_model();
        lvl_again(&lpc.m, 0);
        return;
    }
    lpc_picture();
    lpc_tiles();
    lpc_model();
    lpc.under = snap;
    lvl_morph_again(&lpc.m, 0, x, y, side, snap);
}

/* Discover, Directory Search, Show Preview and Subscribe. */
static void lpc_srch_leave(void) {
    lpc.spend = LSP_NONE, lpc.dpend = 0, lpc.loading = 0;
    if (lpc.sstate == LSS_WAIT) lpc.sstate = LSS_IDLE;
    pn_cancel(PN_K_PODCASTS);
}

static void lpc_srch_fail(int code) {
    char msg[128];
    snprintf(msg, sizeof msg, "%s: %s", TR("Can't subscribe"), pg_status_word(code));
    if (!lpc_toast_fits(msg)) {
        snprintf(msg, sizeof msg, "%s", pg_status_word(code));
        if (!lpc_toast_fits(msg)) snprintf(msg, sizeof msg, "%s", TR("Can't subscribe"));
    }
    pod_toast(msg);
}

static void lpc_preview_fail(int code) {
    lpc.loading = 0;
    if (lpc.level == LPL_DISC && code == PN_NOFEED && lpc.dsel && lpc.ndna < LPC_DNA) {
        const pj_chart_t *r = pn_chart_item(lpc.dtab, lpc.dsel - 1);
        if (r) lpc.dna[lpc.ndna++] = pc_hash(r->id);
        lpc.dsel = 0;
        lpc_model();
        lvl_redraw();
        return;
    }
    lpc.dsel = 0;
    lpc_srch_fail(code);
    lpc_model();
    lvl_changed(0);
}

static void lpc_srch_apply(void) {
    int n = 0;
    if (lpc.level != LPL_SEARCH) return;
    if (lpc.sstate == LSS_DONE && lpc.scode == PN_OK)
        n = pn_search_count(); /* (also while a preview loads: Back shows them again) */
    if (n != lpc.srn) lvs_empty(&lpc.art);
    lpc.srn = n;
    lpc_model();
    lvl_changed(0);
    lvs_retry(&lpc.art);
}

static void lpc_disc_apply(void) {
    int n, was_n = lpc.m.count, was_spin = lpc.m.spin;
    const char *was_empty = lpc.m.empty;
    char was_note[120];
    int new_set;
    if (lpc.level != LPL_DISC) return;
    snprintf(was_note, sizeof was_note, "%s", lpc.note);
    n = pn_chart_held(lpc.dtab) ? pn_chart_count(lpc.dtab) : 0;
    new_set = n != lpc.dn;
    if (new_set) lpc.dn = n, lvs_empty(&lpc.art);
    lpc.cgen = pn_chart_gen();
    lpc_model();
    if (new_set || lpc.m.count != was_n || lpc.m.spin != was_spin || lpc.m.empty != was_empty ||
        strcmp(lpc.note, was_note))
        lvl_changed(0);
    else
        lvs_retry(&lpc.art);
}

static void lpc_srch_pump(void) {
    int r, job = lpc.spend;
    if (!job) return;
    if (pn_busy() || pn_job_busy()) {
        pn_cancel(PN_K_PODCASTS);
        return;
    }
    r = job == LSP_SEARCH ? pn_search(lpc.sq)
        : lpc.pv_disc     ? pn_preview_chart(lpc.sp_id, pn_chart_country(lpc.dtab), lpc.sp_eid)
                          : pn_preview(lpc.sp_url, lpc.sp_id, lpc.sp_art);
    if (r == PN_BUSY) return;
    lpc.spend = LSP_NONE;
    if (job == LSP_SEARCH) {
        lpc.sstate = r == PN_OK ? LSS_RUN : LSS_DONE;
        lpc.scode = r;
        lpc.sgen = pn_search_gen();
        lpc_srch_apply();
    } else if (r != PN_OK)
        lpc_preview_fail(r);
    else if (lpc.level == LPL_SEARCH)
        lpc_srch_apply();
    else
        lvl_redraw();
}

static int lpc_open_subscribed(const char *feed) {
    int i;
    for (i = 0; i < lpc.nshows; ++i)
        if (lpc.shows[i].feed[0] && !strcasecmp(lpc.shows[i].feed, feed)) {
            lpc_srch_leave();
            lpc_open_show(i);
            return 1;
        }
    return 0;
}

static void lpc_open_preview(void) {
    const pf_parser_t *p = pn_preview_parser();
    pc_show_t *s = &lpc.shows[PC_MAX_SHOWS];
    pc_ep_t *all;
    int i, n, match;
    lpc.loading = 0, lpc.dsel = 0;
    if (!p) {
        lpc_srch_fail(PN_NOTFEED);
        lpc_model(), lvl_changed(0);
        return;
    }
    all = calloc(PF_KEEP + 1, sizeof *all);
    if (!all) {
        lpc_srch_fail(PN_MEM);
        lpc_model(), lvl_changed(0);
        return;
    }
    memset(s, 0, sizeof *s);
    snprintf(s->title, sizeof s->title, "%s", pf_title(p)[0] ? pf_title(p) : pn_preview_feed());
    snprintf(s->feed, sizeof s->feed, "%s", pn_preview_feed());
    snprintf(s->image, sizeof s->image, "%s", pf_image(p));
    snprintf(s->author, sizeof s->author, "%s", pf_author(p));
    snprintf(s->category, sizeof s->category, "%s", pf_category(p));
    snprintf(s->desc, sizeof s->desc, "%s", pf_summary(p));
    pc_fmt(s->dir, sizeof s->dir, ".pv%d", pc_hash(s->feed));
    if (pn_preview_cover()) snprintf(s->cover, sizeof s->cover, "preview.jpg");
    s->hash = pc_hash(s->dir);
    if (lpc_open_subscribed(s->feed)) {
        free(all);
        pn_preview_drop();
        return;
    }
    n = pf_items(p);
    for (i = 0; i < n; ++i) {
        const pf_item_t *it = pf_item(p, i);
        pc_ep_t *e = &all[i];
        snprintf(e->title, sizeof e->title, "%s", it->title);
        snprintf(e->desc, sizeof e->desc, "%s", it->desc);
        e->guid = pc_guid_hash(it->guid, strlen(it->guid)); /* (as a subscribed show's: it keeps the episode's cover) */
        e->own_image = pf_own_image(p, it);
        e->pub = it->pub, e->dur = it->dur, e->length = it->length, e->state = PC_REMOTE;
    }
    lpc_srch_leave();
    lpc_free_eps();
    lpc_push();
    lpc.preview = 1, lpc.si = PC_MAX_SHOWS, lpc.level = LPL_SHOW, lpc.filt = 0;
    lpc.eps = all, lpc.neps = lpc.nvis = n, lpc.arch = 0;
    lpc.show = s->hash, lpc.feed = pc_hash(s->feed);
    lpc_picture();
    lpc_model();
    match = pn_preview_match();
    lvl_again_slide(&lpc.m, 0, match >= 0 && match < lpc.neps ? 0 : 1);
    if (match >= 0 && match < lpc.neps) lpc_goto_show(LPL_EPISODE, lpc.show, (unsigned)match);
}

static void lpc_preview_sync(void) {
    if (lpc.loading && !lpc.spend && !pn_job_busy() && pn_preview_state() == 2) {
        if (pn_preview_code() == PN_OK)
            lpc_open_preview();
        else
            lpc_preview_fail(pn_preview_code());
    }
}

static void lpc_subscribe(void) {
    char dir[PC_FILE];
    int r, i;
    if (!lpc.preview) return;
    if (lpc.nshows >= PC_MAX_SHOWS) {
        pod_toast(TR("Too many shows"));
        return;
    }
    r = pn_subscribe(lpc.root, lpc.shows, lpc.nshows, dir, sizeof dir);
    if (r != PN_OK) {
        lpc_srch_fail(r);
        return;
    }
    lpc.preview = 0;
    pn_preview_drop();
    lpc.nshows = pc_scan_shows(lpc.shows, PC_MAX_SHOWS);
    for (i = 0; i < lpc.nshows && strcmp(lpc.shows[i].dir, dir); ++i) {
    }
    if (i < lpc.nshows) {
        lpc.show = lpc.shows[i].hash, lpc.feed = 0;
        lpc_redo(0);
    } else {
        lpc.level = LPL_SHOWS;
        lpc_redo(0);
    }
}

static void lpc_disc_pump(void) {
    int r;
    if (!lpc.dpend) return;
    if (pn_busy() || pn_job_busy()) {
        pn_cancel(PN_K_PODCASTS);
        return;
    }
    r = pn_chart(lpc.dtab);
    if (r == PN_BUSY) return;
    lpc.dpend = 0, lpc.dfail[lpc.dtab] = r;
    lpc_disc_apply();
}

static void lpc_disc_sync(void) {
    int t = lpc.dtab;
    if (lpc.spend) lpc_srch_pump();
    if (lpc.dpend) lpc_disc_pump();
    if (!lpc.dpend && !lpc.spend && !lpc.loading && !pn_job_busy() && !pn_busy() && !lpc.dtried[t] &&
        (!pn_chart_held(t) || pn_chart_pending(t))) {
        lpc.dtried[t] = 1, lpc.dfail[t] = 0, lpc.dpend = 1;
        lpc_disc_pump();
    }
    if (!lpc.dpend && !lpc.spend && !pn_job_busy() && !pn_chart_held(t) && pn_chart_state(t) == 0 && !lpc.dfail[t])
        lpc.dtried[t] = 0;
    if (pn_chart_gen() != lpc.cgen) lpc_disc_apply();
    lpc_preview_sync();
}

static void lpc_disc_enter(void) {
    if (!lpc.search) return;
    lpc_push();
    lpc.level = LPL_DISC, lpc.dtab = lpc.doff[0] = lpc.doff[1] = 0;
    lpc.dtried[0] = lpc.dtried[1] = lpc.dfail[0] = lpc.dfail[1] = 0;
    lpc.dpend = lpc.dsel = lpc.loading = lpc.spend = 0, lpc.dn = -1;
    lpc_redo_slide(0, 1);
    lpc_disc_sync();
}

static void lpc_disc_tab(int t) {
    if (lpc.level != LPL_DISC || t == lpc.dtab || lpc.loading) return;
    lpc.doff[lpc.dtab] = lvl_off();
    lpc.dtab = t, lpc.dsel = 0, lpc.dtried[t] = lpc.dfail[t] = 0, lpc.dn = -1;
    lvs_empty(&lpc.art);
    lpc_model();
    lvl_again(&lpc.m, lpc.doff[t]);
    lpc_disc_sync();
}

static void lpc_srch_dir_sync(void) {
    char id[16];
    if (!lpc.rown || lpc.rown - 1 == pcdir_index()) return;
    if (lpc.spend == LSP_SEARCH) lpc.spend = LSP_NONE;
    if (pn_search_state() == PN_S_QUERY || pn_search_state() == PN_S_THUMBS)
        pn_cancel(PN_K_PODCASTS);
    else
        pn_search_clean();
    lpc.sstate = LSS_IDLE, lpc.scode = PN_OK, lpc.rown = 0, lpc.srn = 0;
    if (pn_classify(lpc.sq, id, sizeof id) == 0) lpc.aqh = 0;
}

static void lpc_search_cfg(int hidden) {
    lvkb_config(&lpc.kb, TR(pcdir_index() ? "Search Podcast Index" : "Search Apple Podcasts"), TR("Search"),
                KB_MAX_LONG, 0);
    lpc.kb.start_hidden = hidden;
}

static void lpc_search_enter(void) {
    if (!lpc.search || lpc.loading) return;
    if (lpc.level == LPL_DISC) lpc.doff[lpc.dtab] = lvl_off();
    lpc_srch_leave();
    lpc_push();
    lpc.level = LPL_SEARCH, lpc.pv_disc = 0;
    lpc_srch_dir_sync();
    lpc_search_cfg(lpc.sq[0] != 0);
    lpc_redo_slide(0, 1);
    if (lpc.sq[0]) lvkb_set_text(lpc.sq);
}

static void lpc_search_submit(const char *text) {
    char id[16];
    int kind;
    if (lpc.level != LPL_SEARCH || !text[0]) return;
    snprintf(lpc.sq, sizeof lpc.sq, "%s", text);
    lpc.aqh = pc_hash(text);
    kind = pn_classify(text, id, sizeof id);
    lpc.loading = 0, lpc.pv_disc = 0;
    if (kind == 1 && lpc_open_subscribed(text)) return;
    if (kind == 0) {
        lpc.rown = 1 + pcdir_index();
        lpc.spend = LSP_SEARCH, lpc.sstate = LSS_WAIT, lpc.scode = PN_OK, lpc.srn = 0;
        lvs_empty(&lpc.art);
    } else {
        lpc.spend = LSP_PREVIEW, lpc.loading = 1;
        snprintf(lpc.sp_url, sizeof lpc.sp_url, "%s", kind == 1 ? text : "");
        snprintf(lpc.sp_id, sizeof lpc.sp_id, "%s", kind == 2 ? id : "");
        lpc.sp_art[0] = lpc.sp_eid[0] = 0;
    }
    lpc_srch_apply();
    lpc_srch_pump();
}

static void lpc_srch_sync(void) {
    if (lpc.spend) lpc_srch_pump();
    if (lpc.sstate == LSS_RUN && pn_search_state() >= PN_S_THUMBS) {
        lpc.sstate = LSS_DONE, lpc.scode = pn_search_code(), lpc.sgen = pn_search_gen();
        lvs_empty(&lpc.art);
        lpc_srch_apply();
    } else if (lpc.sstate == LSS_DONE && pn_search_gen() != lpc.sgen) {
        lpc.sgen = pn_search_gen();
        lvs_retry(&lpc.art);
    }
    lpc_preview_sync();
}

/* In-Show Search (LPL_FIND). */
static void lpc_find_close(void) {
    if (lpc.find_open) search_titles_close(), lpc.find_open = 0;
    free(lpc.frows);
    lpc.frows = (unsigned short *)0, lpc.fnrows = lpc.fnterms = lpc.fmore = 0;
}

static void lpc_find_hold(void) {
    int i, hz = 0;
    for (i = 0; i < lpc.neps && !hz; ++i) hz = search_titles_hanzi(lpc.eps[i].title);
    if (hz) search_titles_hold();
}

static int lpc_find_more(void) {
    const pc_show_t *s;
    if (!lpc.fnterms || lpc.si < 0) return lpc.fmore = 0, lpc.fmline[0] = 0, 0;
    s = lpc_show();
    if (!s->feed[0] || lpc.arch) return lpc.fmore = 0, lpc.fmline[0] = 0, 0;
    lpc.fmore = pg_more_text(s->hash, TR("Search All Episodes"), lpc.fmline, sizeof lpc.fmline) ? 2 : 1;
    return lpc.fmore;
}

static void lpc_find_match(void) {
    int i;
    lpc.fnrows = 0;
    lpc.fnterms = search_titles_query(lpc.fq);
    lpc_find_more();
    if (lpc.fnterms && lpc.frows)
        for (i = 0; i < lpc.neps && lpc.fnrows < PC_LIST_MAX; ++i)
            if (search_titles_match(lpc.eps[i].title)) lpc.frows[lpc.fnrows++] = (unsigned short)i;
}

static void lpc_find_enter(void) {
    if (lpc.si < 0 || !lpc.neps || lpc.preview || lpc.selecting) return;
    if (!lpc.find_open && search_titles_open() != 0) return;
    lpc.find_open = 1;
    if (!lpc.frows && !(lpc.frows = calloc(PC_LIST_MAX, sizeof *lpc.frows))) {
        lpc_find_close();
        pod_toast(TR("Not enough memory"));
        return;
    }
    lpc_push();
    lpc.level = LPL_FIND, lpc.fq[0] = 0, lpc.fnrows = lpc.fnterms = lpc.fmore = 0;
    lvkb_config(&lpc.kb, TR("Search Episodes"), TR("Search"), KB_MAX, 0);
    lpc_redo_slide(0, 1);
}

/* Acts. */
static void lpc_select(int on) {
    int off = lvl_off();
    if (on == lpc.selecting) return;
    if (on) {
        /* The scan may have added rows between the batched updates. */
        int count = lpc.level == LPL_DLS && lpc.dl ? lpc.dl->nip + lpc.dl->nd : lpc.m.count;
        lpc_morph_drop();
        lpc.ms.can = lpc_can, lpc.ms.ctx = (void *)0;
        if (!m1_sel_reset(&lpc.ms, (unsigned)count) || !lpc.ms.nmark) return;
        lpc.selecting = 1;
    } else
        lpc.selecting = 0;
    lpc_model();
    if (lpc.level == LPL_ALLEPS)
        lvl_again(&lpc.m, off);
    else
        lvl_changed(1);
}

static void lpc_sel_bar(void) {
    int i, kept = 0, files = 0, failed = 0;
    if (!lpc.selecting || !lpc.ms.nsel) return;
    if (lpc.level == LPL_SUBS) {
        if (pn_busy() || !pod_confirm(TR("Unsubscribe from these shows?"))) return;
        if (!lpc.selecting || !lpc.ms.nsel || lpc.level != LPL_SUBS) return;
        for (i = 0; i < lpc.norder; ++i)
            if (m1_sel_is(&lpc.ms, i)) {
                const pc_show_t *s = &lpc.shows[lpc.order[i]];
                char dir[PC_FILE];
                memcpy(dir, s->dir, PC_FILE);
                if (!pn_unsubscribe_show(lpc.root, s))
                    ++failed;
                else if (pins_has_show(dir))
                    pins_unpin_show(dir);
            }
        lpc.selecting = 0;
        lpc_reload();
        if (failed) pod_toast(TR("Storage unavailable"));
        return;
    }
    if (lpc.level == LPL_DLS) {
        for (i = lpc.dl ? lpc.dl->nip : 0; lpc.dl && i < lpc.dl->nip + lpc.dl->nd; ++i) files |= m1_sel_is(&lpc.ms, i);
        if (!(files ? lvconfirm_ask(TR("Delete the selected episodes?"), TR("Delete"))
                    : lvconfirm_ask(TR("Remove the selected downloads?"), TR("Remove"))))
            return;
        if (!lpc.selecting || !lpc.ms.nsel || lpc.level != LPL_DLS) return;
        for (i = 0; lpc.dl && i < lpc.dl->nip + lpc.dl->nd; ++i) {
            const lpc_dl_t *d = lpc_dl(i);
            int si = d ? lpc_find(d->show) : -1, dld = !lpc_is_ip(i);
            char path[PC_FILE * 3 + 24];
            if (!m1_sel_is(&lpc.ms, i) || !lpc_can((void *)0, i) || si < 0 ||
                !pg_join_in(lpc.root, path, sizeof path - 6, lpc.shows[si].dir, d->file))
                continue;
            if (dld && pg_playing(path)) {
                ++kept;
                continue;
            }
            pg_dl_discard(dld ? pn_dl_key(lpc.shows[si].dir, d->file) : d->key, path, sizeof path, dld);
            if (dld && d->hash) pc_mark(d->hash, 0);
        }
    } else if (lpc.level == LPL_SHOW || lpc.level == LPL_ALLEPS) {
        if (!lvconfirm_ask(TR("Delete the selected episodes?"), TR("Delete"))) return;
        if (!lpc.selecting || !lpc.ms.nsel || (lpc.level != LPL_SHOW && lpc.level != LPL_ALLEPS)) return;
        for (i = 0; i < lpc.nshown; ++i) {
            const pc_ep_t *e = lpc_ep(i);
            char path[PC_FILE * 3 + 24];
            if (!e || !m1_sel_is(&lpc.ms, i) || !lpc_can((void *)0, i) ||
                !pg_join_in(lpc.root, path, sizeof path - 6, lpc_show()->dir, e->file))
                continue;
            if (pg_playing(path)) {
                ++kept;
                continue;
            }
            pg_dl_discard(pn_dl_key(lpc_show()->dir, e->file), path, sizeof path, 1);
            if (e->state == PC_LOCAL && e->hash) pc_mark(e->hash, 0);
        }
    }
    pc_flush();
    lpc.selecting = 0;
    lpc_reload();
    if (kept) pod_toast(TR("The playing episode was kept"));
}

static void lpc_import(void) {
    int n;
    char msg[64];
    if (lpc.nshows >= PC_MAX_SHOWS) {
        pod_toast(TR("Too many shows"));
        return;
    }
    n = pn_import(lpc.root, lpc.shows, lpc.nshows);
    if (n < 0) {
        pod_toast(TR("Storage unavailable"));
        return;
    }
    if (!n) {
        pod_toast(TR("Nothing new to import"));
        return;
    }
    pc_fmt(msg, sizeof msg, TR("%d added"), (unsigned)n);
    pod_toast(msg);
    lpc_reload();
    if (pg_refresh_start(lpc.root, lpc.shows, lpc.nshows, 1, -1) == PN_OK && pn_busy())
        lpc.refreshing = 1, lpc.done = 0;
    lpc_reload();
}

static void *lpc_play_q __attribute__((section(".scratch")));
static int lpc_play_go(int idx, int how, void (*open)(void *queue, int idx, int cls)) {
    (void)how;
    if (!lpc_play_q) return -1;
    open(lpc_play_q, idx, CLASS_ALL_SONGS);
    return 0;
}

static void lpc_start(void *queue, int idx, const pc_show_t *s, int item) {
    const char *url;
    if (!queue) return;
    *(int *)G_CLASS_TYPE = CLASS_ALL_SONGS;
    if (s && (url = pg_cover_url(lpc.root, s, lpc_path, sizeof lpc_path)) != (const char *)0) lvp_lend(url);
    lpc_play_q = queue;
    if (!lvp_play(lpc.win, deque_at(queue, (unsigned)idx), item, lpc_play_go, idx, 0))
        pod_start_player(queue, idx, CLASS_ALL_SONGS);
    lpc_play_q = (void *)0;
    deque_destroy(queue);
}

/* Resume the episode already loaded in the player without restarting from 0:00, when its progress is still active. */
static int lpc_resume_loaded(const pc_show_t *s, const pc_ep_t *e, int item) {
    char path[PC_FILE * 2 + 40];
    unsigned pos, len;
    int st;
    if (!s || !e || e->state != PC_LOCAL || !pg_join_in(lpc.root, path, sizeof path, s->dir, e->file)) return 0;
    if (!pg_playing(path) || pc_state(e->hash, &pos, &len) != PC_PROGRESS) return 0;
    st = mclGetPlayStatus();
    if (st != MB_PLAYING && st != NP_PAUSED) return 0;
    if (st == NP_PAUSED) playpause_quick_click();
    {
        const char *url = pg_cover_url(lpc.root, s, lpc_path, sizeof lpc_path);
        if (url) lvp_lend(url);
    }
    if (!lvp_now(lpc.win, item)) m1_open_now_playing();
    return 1;
}

/* The episode of show si with ring key `ring` plays from its place, the show's local episodes its queue. */
static void lpc_play(int si, unsigned ring, int item) {
    int m = 0, k, at = -1, idx = 0;
    pc_ep_t *all = pc_load_recent(&lpc.shows[si], &m);
    for (k = 0; all && k < m; ++k)
        if (all[k].state == PC_LOCAL && all[k].hash == ring) at = k;
    if (at >= 0) {
        if (!lpc_resume_loaded(&lpc.shows[si], &all[at], item))
            lpc_start(pg_episode_queue(lpc.root, &lpc.shows[si], all, m, at, &idx), idx, &lpc.shows[si], item);
    } else
        pod_toast(TR("Storage unavailable"));
    free(all);
}

/* Play episode `at` of the open show, queuing only the filtered list when a Filter is active on the show's list. */
static void lpc_play_show_ep(int at) {
    int idx = 0;
    void *q = (void *)0;
    int from_list = lpc.level == LPL_SHOW || lpc.level == LPL_ALLEPS ||
                    (lpc.level == LPL_EPISODE && lpc.depth &&
                     (lpc.back[lpc.depth - 1].level == LPL_SHOW || lpc.back[lpc.depth - 1].level == LPL_ALLEPS));
    if (lpc.si >= 0 && at >= 0 && at < lpc.neps && lpc_resume_loaded(lpc_show(), &lpc.eps[at], -1)) return;
    if (from_list && lpc.filt && lpc.vis && lpc.nvis > 0) {
        pc_ep_t *fe = calloc((unsigned)lpc.nvis, sizeof *fe);
        int k, fat = -1;
        for (k = 0; fe && k < lpc.nvis; ++k) {
            fe[k] = lpc.eps[lpc.vis[k]];
            if (lpc.vis[k] == at) fat = k;
        }
        if (fe && fat >= 0) q = pg_episode_queue(lpc.root, lpc_show(), fe, lpc.nvis, fat, &idx);
        free(fe);
    }
    if (!q) q = pg_episode_queue(lpc.root, lpc_show(), lpc.eps, lpc.neps, at, &idx);
    lpc_start(q, idx, lpc_show(), -1);
}

/* The pill: the newest episode, the episode page's, or a card's inline pill plays, or downloads, pauses, resumes, retries. */
static void lpc_ep_pill(int at) {
    const pc_ep_t *e;
    if (lpc.si < 0 || at < 0 || at >= lpc.neps) return;
    e = &lpc.eps[at];
    if (e->state == PC_LOCAL)
        lpc_play_show_ep(at);
    else {
        pg_dl_toggle(lpc.root, lpc_show()->dir, e->file);
        lpc_reload();
    }
}

static void lpc_pill(void) {
    if (lpc.preview && lpc.level == LPL_SHOW)
        lpc_subscribe();
    else if (!lpc.preview)
        lpc_ep_pill(lpc.level == LPL_EPISODE ? lpc.at : lpc.latest);
}

/* The sheet: the rows' words and glyphs by id (the AWTK sheets have them in their asset). */
static int lpc_fill_sheet(const int *rows, int n, int off, const pc_show_t *s, const pc_ep_t *e, int saved) {
    static const char *const word[SR_PIN + 1] = {[SR_SPEED] = "Playback Speed",
                                                 [SR_REFRESH] = "Refresh Feed",
                                                 [SR_SELECT] = "Select Episodes",
                                                 [SR_MARKALL] = "Mark All as Played",
                                                 [SR_UNSUB] = "Unsubscribe",
                                                 [SR_RM] = "Remove Download",
                                                 [SR_MARK] = "Mark as Played",
                                                 [SR_UNMARK] = "Mark as Unplayed",
                                                 [SR_IMPORT] = "Import from Card",
                                                 [SR_ORDER] = "Episode Order",
                                                 [SR_FILTER] = "Filter",
                                                 [SR_PLAY] = "Play",
                                                 [SR_GOSHOW] = "Go to Show",
                                                 [SR_PLAYLATEST] = "Play Latest",
                                                 [SR_DELPLAYED] = "Delete Played Episodes",
                                                 [SR_EXPORT] = "Export OPML",
                                                 [SR_PAUSE] = "Pause",
                                                 [SR_RESUME] = "Resume",
                                                 [SR_RETRY] = "Retry",
                                                 [SR_CANCEL] = "Cancel Download"};
    static const char *const glyph[SR_PIN + 1] = {
        [SR_SPEED] = "pc_ic_speed",      [SR_REFRESH] = "pc_ic_refresh", [SR_SELECT] = "pc_ic_select",
        [SR_MARKALL] = "pc_ic_check",    [SR_UNSUB] = "pc_ic_unsub",     [SR_DL] = "pc_ic_down",
        [SR_RM] = "pod_ic_trash_red",    [SR_MARK] = "pc_ic_check",      [SR_UNMARK] = "pc_ic_undo",
        [SR_IMPORT] = "pc_ic_import",    [SR_SAVE] = "pod_ic_save",      [SR_ORDER] = "pod_ic_order",
        [SR_FILTER] = "pod_ic_filter",   [SR_PLAY] = "pod_ic_play",      [SR_GOSHOW] = "pod_ic_podcasts",
        [SR_PLAYLATEST] = "pod_ic_play", [SR_PIN] = "rm_ic_pin",         [SR_DELPLAYED] = "pod_ic_trash_red",
        [SR_EXPORT] = "pod_ic_export",   [SR_PAUSE] = "pod_ic_pause",    [SR_RESUME] = "pod_ic_play",
        [SR_RETRY] = "pc_ic_undo",       [SR_CANCEL] = "pod_ic_cancel"};
    int i;
    for (i = 0; i < n && off + i < LPC_ROWS; ++i) {
        lvl_choice *c = &lpc.choice[off + i];
        int id = rows[i];
        char *value = lpc.value[off + i];
        memset(c, 0, sizeof *c);
        value[0] = 0;
        c->id = (short)id, c->icon = glyph[id], c->red = id == SR_UNSUB || id == SR_DELPLAYED || id == SR_RM;
        c->label = word[id] ? TR(word[id]) : "";
        if (id == SR_SELECT && lpc.level == LPL_DLS) c->label = TR("Select");
        if (id == SR_SELECT && lpc.level == LPL_SUBS) c->label = TR("Select Shows");
        if (id == SR_SPEED) snprintf(value, 48, "%s", pg_speed_name[pc_speed_get(s->hash)]);
        if (id == SR_ORDER) snprintf(value, 48, "%s", pg_order_name(pc_order_get(s->hash)));
        if (id == SR_FILTER) snprintf(value, 48, "%s", pg_filter_name(lpc.filt));
        if (id == SR_SPEED || id == SR_ORDER || id == SR_FILTER) c->flags = LVM_ROW_VAL | LVM_ROW_STAY;
        if (id == SR_REFRESH) {
            if (s) c->hair = 1;
            if (pn_busy()) {
                c->label = TR(pn_cancelling() ? "Cancelling…" : "Cancel");
                c->icon = "pod_ic_cancel";
                c->red = pn_cancelling() ? 2 : 1;
                if (lpc.note[0]) snprintf(value, 48, "%s", lpc.note);
            } else {
                unsigned checked = s ? s->checked : 0;
                int k;
                for (k = 0; !s && k < lpc.nshows; ++k)
                    if (lpc.shows[k].feed[0] && lpc.shows[k].checked > checked) checked = lpc.shows[k].checked;
                if (!s) c->label = TR("Refresh All");
                if (checked)
                    pc_when(checked, (unsigned)time((long *)0), value, 48);
                else
                    snprintf(value, 48, "%s", TR("Never refreshed"));
            }
        }
        if (id == SR_UNSUB || id == SR_RM) c->hair = i > 0;
        if (id == SR_DL) pg_dl_label(e, value, 48), c->label = value, value = (char *)"";
        if (id == SR_SAVE) c->label = TR(saved ? "Unsave Episode" : "Save Episode");
        if (id == SR_PIN) {
            c->label = TR(pins_label_show(s->dir));
            if (pins_has_show(s->dir)) c->icon = "rm_ic_unpin";
        }
        if (*value) c->sub = value;
    }
    return i;
}

static void lpc_sheet(const int *rows, int n, const pc_show_t *s, const pc_ep_t *e, int saved) {
    int k = lpc_fill_sheet(rows, n, 0, s, e, saved);
    lvm_sheet(lpc.choice, k, LVL_PICK);
}

static void lpc_show_sheet_do(int refresh) {
    const pc_show_t *s;
    int rows[LPC_ROWS], p0[LPC_ROWS], p1[LPC_ROWS], i, select = 0, n, n0 = 0, n1 = 0;
    if (lpc.si < 0 || lpc.preview) return;
    s = lpc_show();
    for (i = 0; i < lpc.nshown; ++i) select |= lpc_can((void *)0, i);
    n = pg_rows_show(rows, lpc.neps > 0 || lpc.filt, s->feed[0] && lpc.level != LPL_ALLEPS, select,
                     pg_any_unplayed(lpc.root, s->dir, lpc.eps, lpc.vis, lpc.nvis), 1);
    for (i = 0; i < n; ++i) {
        if (rows[i] == SR_SPEED || rows[i] == SR_ORDER || rows[i] == SR_FILTER || rows[i] == SR_REFRESH)
            p0[n0++] = rows[i];
        else
            p1[n1++] = rows[i];
    }
    lpc.tl = s->hash, lpc.key = lpc.ring = 0;
    n0 = lpc_fill_sheet(p0, n0, 0, s, (const pc_ep_t *)0, 0);
    n1 = lpc_fill_sheet(p1, n1, n0, s, (const pc_ep_t *)0, 0);
    if (refresh)
        lvm_sheet_refresh(lpc.choice, n0, lpc.choice + n0, n1);
    else if (n1)
        lvm_sheet_pages(lpc.choice, n0, lpc.choice + n0, n1, LVL_PICK);
    else
        lvm_sheet(lpc.choice, n0, LVL_PICK);
}

static void lpc_show_sheet(void) { lpc_show_sheet_do(0); }

/* The "..." of Downloaded (Select, Delete Played Episodes) and of Subscriptions (Select Shows, Export OPML). */
static void lpc_lib_sheet(void) {
    int rows[2], n = 0, a;
    unsigned pos, len;
    if (lpc.level == LPL_SUBS && lpc.norder) rows[n++] = SR_SELECT, rows[n++] = SR_EXPORT;
    if (lpc.level == LPL_DLS && lpc.dl && lpc.dl->nip + lpc.dl->nd) {
        rows[n++] = SR_SELECT;
        for (a = lpc.dl->nip; lpc.dl->ready && a < lpc.dl->nip + lpc.dl->nd; ++a)
            if (lpc_dl(a)->hash && pc_state(lpc_dl(a)->hash, &pos, &len) == PC_DONE) {
                rows[n++] = SR_DELPLAYED;
                break;
            }
    }
    lpc.tl = lpc.key = lpc.ring = 0;
    if (n) lpc_sheet(rows, n, (const pc_show_t *)0, (const pc_ep_t *)0, 0);
}

/* The "..." of the Shows level: Refresh All, Import from Card, then the shows' order. */
static void lpc_home_card(void) {
    static const char *const word[3] = {"Latest Episode", "Title", "Last Refreshed"};
    int rows[2], n = 0, i;
    if (lpc.has_line) rows[n++] = SR_REFRESH;
    if (lpc.has_import) rows[n++] = SR_IMPORT;
    lpc.tl = lpc.key = lpc.ring = 0;
    lpc_fill_sheet(rows, n, 0, (const pc_show_t *)0, (const pc_ep_t *)0, 0);
    for (i = 0; i < n; ++i)
        lpc.choice[i].icon = rows[i] == SR_IMPORT ? "pod_ic_vsimport"
                             : pn_busy()          ? "pod_ic_vscancel"
                                                  : "pod_ic_vsrefresh";
    for (i = 0; i < 3 && lpc.nshows > 1; ++i) {
        lvl_choice *c = &lpc.choice[n];
        if (i == PC_SORT_REFRESHED && !lpc.has_line && lpc.by != i) continue;
        memset(c, 0, sizeof *c);
        c->label = TR(word[i]), c->id = (short)(SR_BY + i), c->tick = (unsigned char)(1 + (i == lpc.by));
        c->hair = n && !i;
        if (i == lpc.by)
            c->sub =
                i == PC_SORT_TITLE ? TR(lpc.turned ? "Z–A" : "A–Z") : TR(lpc.turned ? "Oldest First" : "Newest First");
        ++n;
    }
    if (n) lvm_card(lpc.choice, n, LVL_PICK);
}

/* The ticked order again turns it round. */
static void lpc_sorted(int sort) {
    if (pc_sort_write(sort, sort == lpc.by && !lpc.turned)) pod_toast(TR("Storage unavailable"));
    lpc_reload();
}

/* A show tile's. */
static void lpc_tile_sheet(int si) {
    const pc_show_t *s = &lpc.shows[si];
    int rows[LPC_ROWS], m = 0, i, latest = 0, n;
    pc_ep_t *all = pc_load_recent(s, &m);
    if (!all) return;
    for (i = 0; i < m; ++i) latest |= all[i].state == PC_LOCAL;
    n = pg_rows_tile(rows, latest, s->feed[0] != 0,
                     pg_any_unplayed(lpc.root, s->dir, all, (const unsigned short *)0, m));
    free(all);
    lpc.tl = s->hash, lpc.key = lpc.ring = 0;
    lpc_sheet(rows, n, s, (const pc_ep_t *)0, 0);
}

/* An episode's: of the show's row (file 0), or a Continue Listening item's (1). */
static void lpc_ep_sheet(const pc_show_t *s, const pc_ep_t *e, int file) {
    int rows[LPC_ROWS], n, saved = pg_save_state(lpc.root, s, e);
    int hashed = pg_ep_hash(lpc.root, s->dir, e) != 0;
    n = pg_rows_ep(rows, e, saved, hashed, hashed && pg_ep_state(lpc.root, s->dir, e) == PC_DONE, file);
    lpc.tl = s->hash, lpc.key = pg_ep_key(e), lpc.ring = file ? e->hash : 0;
    lpc_sheet(rows, n, s, e, saved > 0);
}

static void lpc_cont_sheet(int i) {
    int m = 0, k;
    const pc_show_t *s = &lpc.shows[lpc.cont[i].show];
    pc_ep_t *all = pc_load_recent(s, &m);
    for (k = 0; all && k < m; ++k)
        if (all[k].state == PC_LOCAL && all[k].hash == lpc.cont[i].hash) break;
    if (all && k < m)
        lpc_ep_sheet(s, &all[k], 1);
    else
        lpc_reload();
    free(all);
}

/* A Downloaded or Saved row's: an In Progress row's Pause, Resume or Retry and Cancel, else the episode-file sheet. */
static void lpc_dl_sheet(int a) {
    const lpc_dl_t *d = lpc_dl(a);
    int m = 0, k, si = d ? lpc_find(d->show) : -1, rows[2], code = 0, st;
    unsigned got = 0, total = 0;
    pc_ep_t *all;
    if (si < 0) return;
    lpc.held_row = a;
    if (lpc_is_ip(a)) {
        st = pn_dl_state(d->key, &code, &got, &total);
        rows[0] = st == PN_DL_ACTIVE || st == PN_DL_WAIT ? SR_PAUSE : st == PN_DL_FAILED ? SR_RETRY : SR_RESUME;
        rows[1] = SR_CANCEL;
        lpc.tl = 0, lpc.ring = 0, lpc.key = d->key;
        lpc_sheet(rows, 2, (const pc_show_t *)0, (const pc_ep_t *)0, 0);
        return;
    }
    all = pc_load_recent(&lpc.shows[si], &m);
    for (k = 0; all && k < m && (all[k].state != PC_LOCAL || all[k].hash != d->hash); ++k) {
    }
    if (all && k < m)
        lpc_ep_sheet(&lpc.shows[si], &all[k], 1);
    else
        lpc_reload();
    free(all);
}

/* The In Progress row with download key lpc.key. */
static void lpc_ip_act(int id) {
    const lpc_dl_t *d;
    char path[PC_FILE * 3 + 24];
    int a, si, code = 0, st;
    unsigned got = 0, total = 0;
    for (a = 0; lpc_is_ip(a) && lpc_dl(a)->key != lpc.key; ++a) {
    }
    if (!lpc_is_ip(a) || (si = lpc_find((d = lpc_dl(a))->show)) < 0) return;
    st = pn_dl_state(d->key, &code, &got, &total);
    if (id == SR_CANCEL) {
        if (lpc.level == LPL_DLS) lvl_removing(a);
        if (pg_join_in(lpc.root, path, sizeof path - 6, lpc.shows[si].dir, d->file))
            pg_dl_discard(d->key, path, sizeof path, 0);
    } else if ((st == PN_DL_ACTIVE || st == PN_DL_WAIT) == (id == SR_PAUSE))
        pg_dl_toggle(lpc.root, lpc.shows[si].dir, d->file);
    lpc_reload();
}

static void lpc_delete_played(void) {
    int a, si, n = 0, kept = 0;
    unsigned freed = 0, pos, len;
    char path[PC_FILE * 3 + 24];
    if (!lpc.dl || !lpc.dl->ready || !pod_confirm(TR("Delete all played episodes?"))) return;
    for (a = lpc.dl->nip; a < lpc.dl->nip + lpc.dl->nd; ++a) {
        const lpc_dl_t *d = lpc_dl(a);
        if (!d->hash || pc_state(d->hash, &pos, &len) != PC_DONE || (si = lpc_find(d->show)) < 0 ||
            !pg_join_in(lpc.root, path, sizeof path, lpc.shows[si].dir, d->file))
            continue;
        if (pg_playing(path)) {
            ++kept;
            continue;
        }
        unlink(path);
        pc_mark(d->hash, 0);
        freed += d->kb, ++n;
    }
    pc_flush();
    lpc_reload();
    pg_deleted_toast(n, kept, freed, lpc_toast_fits);
}

/* pg_remove_ep keeps the playing episode and says so: nothing to ask then. */
static int lpc_ep_plays(const char *dir, const pc_ep_t *e) {
    char path[PC_FILE * 3 + 24];
    return e->state == PC_LOCAL && pg_join_in(lpc.root, path, sizeof path, dir, e->file) && pg_playing(path);
}

/* A row of an episode's sheet: the episode is found again by its key. */
static void lpc_ep_act(int id, int si) {
    const pc_show_t *s = &lpc.shows[si];
    int m = 0, k, idx = 0;
    unsigned hash;
    int full = lpc.level == LPL_ALLEPS;
    pc_ep_t *all, *e;
    for (;;) {
        all = pc_load_fit(s, &m, full);
        for (k = 0; all && k < m && (lpc.ring ? all[k].hash != lpc.ring : pg_ep_key(&all[k]) != lpc.key); ++k) {
        }
        if ((all && k < m) || full) break;
        free(all);
        full = 1;
    }
    if (!all || k == m) {
        free(all);
        return;
    }
    e = &all[k];
    hash = pg_ep_hash(lpc.root, s->dir, e);
    if (id == SR_PLAY && e->state == PC_LOCAL) {
        if ((lpc.level == LPL_SHOW || lpc.level == LPL_ALLEPS) && lpc.si == si && lpc.filt && lpc.vis) {
            int r;
            for (r = 0; r < lpc.neps && (lpc.ring ? lpc.eps[r].hash != lpc.ring : pg_ep_key(&lpc.eps[r]) != lpc.key);
                 ++r) {
            }
            if (r < lpc.neps)
                lpc_play_show_ep(r);
            else
                lpc_start(pg_episode_queue(lpc.root, s, all, m, k, &idx), idx, s, -1);
        } else
            lpc_start(pg_episode_queue(lpc.root, s, all, m, k, &idx), idx, s, -1);
    } else if (id == SR_DL)
        pg_dl_toggle(lpc.root, s->dir, e->file);
    else if (id == SR_RM) {
        char dir[PC_FILE];
        const lpc_dl_t *d;
        memcpy(dir, s->dir, sizeof dir); /* the shows and the rows are read again while the question is up */
        if (!lpc_ep_plays(dir, e) && !lvconfirm_ask(TR("Remove this download?"), TR("Remove"))) {
            free(all);
            return;
        }
        if (pg_remove_ep(lpc.root, dir, e) && lpc.level == LPL_DLS && (d = lpc_dl(lpc.held_row)) != 0 &&
            d->hash == e->hash)
            lvl_removing(lpc.held_row);
    } else if (id == SR_SAVE) {
        if (lpc.level == LPL_SAVED) lvl_removing(lpc.held_row);
        pg_save_toggle(lpc.root, s, e);
    } else if ((id == SR_MARK || id == SR_UNMARK) && hash)
        pc_mark(hash, id == SR_MARK), pc_flush();
    free(all);
    if (id == SR_GOSHOW)
        lpc_open_show(si);
    else if (id != SR_PLAY)
        lpc_reload();
}

static void lpc_unsub(int si) {
    char dir[PC_FILE];
    int m = 0;
    pc_ep_t *all;
    if (!pg_unsub_ok(&lpc.shows[si]) || !pod_confirm(TR("Unsubscribe from this show?"))) return;
    si = lpc_find(lpc.tl); /* (read again while the question was up) */
    if (si < 0 || !pg_unsub_ok(&lpc.shows[si]) || !(all = pc_load_recent(&lpc.shows[si], &m))) return;
    pg_unsub_core(lpc.root, &lpc.shows[si], all, m, dir);
    free(all);
    lpc_reload(); /* (gone with no episode left: the level under it) */
}

/* Refresh All (one -1) or one show's feed; while refreshing, cancels it. */
static void lpc_refresh(int one) {
    if (pn_busy()) {
        if (!pn_cancelling()) pn_cancel(PN_K_REFRESH);
        lpc_reload();
        return;
    }
    if (pg_refresh_start(lpc.root, lpc.shows, lpc.nshows, 0, one) == PN_OK && pn_busy())
        lpc.refreshing = 1, lpc.done = 0;
    lpc_reload();
}

static void lpc_mark_all(int si) {
    int m = 0;
    pc_ep_t *all;
    if (si == lpc.si && lpc.level != LPL_EPISODE)
        pg_mark_list(lpc.root, lpc_show()->dir, lpc.eps, lpc.vis, lpc.nvis);
    else if ((all = pc_load_recent(&lpc.shows[si], &m)))
        pg_mark_list(lpc.root, lpc.shows[si].dir, all, (const unsigned short *)0, m), free(all);
    lpc_reload();
}

static void lpc_pick(int id) {
    int si;
    if (id == LPC_PULL_DIR) {
        lpc_search_enter();
        return;
    }
    if (id == LPC_PULL_FIND) {
        lpc_find_enter();
        return;
    }
    si = lpc.tl ? lpc_find(lpc.tl) : -1;
    if (id == SR_PAUSE || id == SR_RESUME || id == SR_RETRY || id == SR_CANCEL) {
        lpc_ip_act(id);
        return;
    }
    if (!lpc.tl) {
        if (id == SR_REFRESH)
            lpc_refresh(-1);
        else if (id == SR_IMPORT && !pn_busy())
            lpc_import();
        else if (id == SR_SELECT)
            lpc_select(1);
        else if (id == SR_EXPORT)
            pg_export_shows(lpc.root, lpc.shows, lpc.nshows);
        else if (id == SR_DELPLAYED)
            lpc_delete_played();
        else if (id >= SR_BY && id <= SR_BY + PC_SORT_REFRESHED)
            lpc_sorted(id - SR_BY);
        return;
    }
    if (si < 0) return;
    if (lpc.key || lpc.ring) {
        lpc_ep_act(id, si);
        return;
    }
    switch (id) {
    case SR_SPEED: /* the sheet stays */
        pg_speed_next(lpc.tl);
        lpc_show_sheet_do(1);
        break;
    case SR_ORDER:
        if (!pc_order_set(lpc.tl, !pc_order_get(lpc.tl))) pod_toast(TR("Storage unavailable"));
        lpc_reload();
        lpc_show_sheet_do(1);
        break;
    case SR_FILTER: /* from the top; the sheet stays */
        lpc.filt = (lpc.filt + 1) % 3;
        lpc_filter();
        lpc_model();
        lvl_changed(0);
        lpc_show_sheet_do(1);
        break;
    case SR_SELECT:
        lpc_select(1);
        break;
    case SR_REFRESH:
        lpc_refresh(si);
        break;
    case SR_MARKALL:
        lpc_mark_all(si);
        break;
    case SR_PIN:
        pg_pin_toggle(&lpc.shows[si]);
        break;
    case SR_PLAYLATEST:
        if (podcasts_play_latest(lpc.tl)) pod_toast(TR("Storage unavailable"));
        break;
    case SR_UNSUB:
        lpc_unsub(si);
        break;
    default:
        break;
    }
}

/* The last row of a show: See All, or Refresh Feed. A subscription without an archive fetches it first. */
static void lpc_more(void) {
    const pc_show_t *s = lpc_show();
    int r;
    if (!lpc.neps) {
        if (s->feed[0]) lpc_refresh(lpc.si);
    } else if (!s->feed[0] || lpc.arch) {
        if (lpc.arch || lpc.nvis > lpc.nshown) lpc_go(LPL_ALLEPS);
    } else if (pn_arch_state() != PN_AR_RUNNING && !pn_busy() && !pn_job_busy()) {
        r = pn_arch_start(lpc.root, s);
        if (r != PN_OK && r != PN_BUSY) pod_toast(pg_status_word(r));
        if (r == PN_OK) lpc.aopen = s->hash, lpc.acnt = 0, pg_awake_arm();
        lpc_reload();
    }
}

/* Tapping the Show row on the episode detail page. */
static void lpc_goshow(void) {
    if (lpc.si < 0) return;
    if (lpc.depth && lpc.back[lpc.depth - 1].level == LPL_SHOW && lpc.back[lpc.depth - 1].show == lpc.show)
        lpc_pop(), lpc_redo_slide(lpc.off, -1);
    else if (!lpc.preview && lpc.depth &&
             (lpc.back[lpc.depth - 1].level == LPL_DLS || lpc.back[lpc.depth - 1].level == LPL_SAVED)) {
        lpc.filt = 0, lpc.full = 0, lpc.level = LPL_SHOW, lpc.ep = 0;
        lpc_redo_slide(0, 1);
    } else if (!lpc.preview)
        lpc_open_show(lpc.si);
}

static void lpc_open_item(int i) {
    static const int level[5] = {LPL_ALLSHOWS, LPL_SHOWS, LPL_DLS, LPL_SUBS, LPL_SAVED};
    int si, row;
    if (lpc.level == LPL_EPISODE) return;
    if (lpc.level == LPL_DISC) {
        const pj_chart_t *r = pn_chart_item(lpc.dtab, i);
        if (!r || lpc_dna(r->id) || lpc.loading) return;
        lpc.doff[lpc.dtab] = lvl_off();
        lpc.pv_disc = 1, lpc.dsel = i + 1, lpc.loading = 1, lpc.spend = LSP_PREVIEW;
        lpc.m.search = (const char *)0;
        lpc.sp_url[0] = lpc.sp_art[0] = 0;
        snprintf(lpc.sp_id, sizeof lpc.sp_id, "%s", r->id);
        snprintf(lpc.sp_eid, sizeof lpc.sp_eid, "%s", lpc.dtab ? r->eid : "");
        lvl_redraw();
        lpc_srch_pump();
        return;
    }
    if (lpc.level == LPL_SEARCH) {
        const pj_result_t *r = pn_search_result(i);
        if (!r || !r->feed[0] || lpc.loading) return;
        if (lpc_open_subscribed(r->feed)) return;
        lpc.pv_disc = 0, lpc.loading = 1, lpc.spend = LSP_PREVIEW;
        snprintf(lpc.sp_url, sizeof lpc.sp_url, "%s", r->feed);
        snprintf(lpc.sp_art, sizeof lpc.sp_art, "%s", r->art6);
        lpc.sp_id[0] = lpc.sp_eid[0] = 0;
        lpc_srch_apply();
        lpc_srch_pump();
        return;
    }
    if (lpc.level == LPL_FIND) {
        const pc_ep_t *e = lpc_find_ep(i);
        if (i == lpc.fnrows && lpc.fmore == 1) {
            if (pn_arch_state() != PN_AR_RUNNING && !pn_busy() && !pn_job_busy()) {
                int r = pn_arch_start(lpc.root, lpc_show());
                if (r != PN_OK && r != PN_BUSY) pod_toast(pg_status_word(r));
                if (r == PN_OK) lpc.aopen = lpc_show()->hash, lpc.acnt = 0, pg_awake_arm();
                lpc_find_more();
                lpc_model(), lvl_redraw();
            }
            return;
        }
        if (e) lpc_goto_show(LPL_EPISODE, lpc.show, pg_ep_key(e));
        return;
    }
    if (lpc.level == LPL_SHOW || lpc.level == LPL_ALLEPS) {
        const pc_ep_t *e = lpc_ep(i);
        if (e)
            lpc_goto_show(LPL_EPISODE, lpc.show, lpc.preview ? (unsigned)lpc_ix(i) : pg_ep_key(e));
        else
            lpc_more();
        return;
    }
    if (lpc.level == LPL_DLS || lpc.level == LPL_SAVED) {
        const lpc_dl_t *d = lpc_dl(i);
        if (!d || (si = lpc_find(d->show)) < 0) return;
        if (lpc_is_ip(i)) {
            pg_dl_toggle(lpc.root, lpc.shows[si].dir, d->file);
            lpc_reload();
        } else
            lpc_goto_show(LPL_EPISODE, d->show, d->ep);
        return;
    }
    si = lpc_item_show(i);
    if (lpc.level == LPL_SHOWS && i < (int)lpc.start[LPC_SHOWS])
        lpc_play(si, lpc.cont[i].hash, i);
    else if (si >= 0) {
        int mx = 0, my = 0, mside = 0;
        unsigned *snap = lvl_item_box(i, &mx, &my, &mside) ? lvh_snap() : (unsigned *)0;
        lpc_open_show_morph(si, mx, my, mside, snap);
    } else if ((row = lpc.lib[i - (int)lpc.start[LPC_LIB]]) == LPC_DISC)
        lpc_disc_enter();
    else
        lpc_go(level[row]);
}

static void lpc_hold(int i) {
    if (lpc.preview || lpc.selecting || lpc.level >= LPL_DISC) return;
    if (lpc.level == LPL_SHOW || lpc.level == LPL_ALLEPS) {
        const pc_ep_t *e = lpc_ep(i);
        if (e) lpc_ep_sheet(lpc_show(), e, 0);
    } else if (lpc.level == LPL_DLS || lpc.level == LPL_SAVED)
        lpc_dl_sheet(i);
    else if (lpc.level == LPL_SHOWS && i < (int)lpc.start[LPC_SHOWS])
        lpc_cont_sheet(i);
    else if (lpc.level != LPL_EPISODE && lpc_item_show(i) >= 0)
        lpc_tile_sheet(lpc_item_show(i));
}

static void lpc_back(void) {
    int was = lpc.level, morphed = lpc.under != (unsigned *)0;
    if (lpc.selecting) {
        lpc_select(0);
        return;
    }
    if (morphed && was == LPL_SHOW && lvl_morph_close()) return;
    lpc_morph_drop();
    if (was == LPL_DISC || was == LPL_SEARCH) lpc_srch_leave();
    if (was == LPL_FIND) lpc_find_close();
    if (lpc.preview && was == LPL_SHOW) {
        lpc.preview = 0;
        pn_preview_drop();
    }
    if (!lpc_pop()) {
        if (!lvl_morph_close()) lvh_back();
        return;
    }
    if (lpc.level == LPL_SEARCH) lpc_search_cfg(1);
    if (lpc.level == LPL_FIND) {
        if (!lpc.find_open && search_titles_open() == 0) lpc.find_open = 1;
        if (lpc.find_open && !lpc.frows) lpc.frows = calloc(PC_LIST_MAX, sizeof *lpc.frows);
        lvkb_config(&lpc.kb, TR("Search Episodes"), TR("Search"), KB_MAX, 0);
        lpc.kb.start_hidden = 1;
    }
    lpc_redo_slide(lpc.off, morphed ? 0 : -1);
    lvh_bar(lvl_bar());
    if (lpc.level == LPL_SEARCH && lpc.sq[0]) lvkb_set_text(lpc.sq);
    if (lpc.level == LPL_FIND) lvkb_set_text(lpc.fq);
    if (lpc.level == LPL_DISC) lpc_disc_sync();
}

static void lpc_act(int what, int arg) {
    switch (what) {
    case LPC_BACK:
        lpc_back();
        break;
    case LVL_PLAYER:
        lvs_player(lpc.win, -1);
        break;
    case LPC_GLOBE:
        lpc_search_enter();
        break;
    case LPC_FIND:
        if (lpc.level == LPL_DISC)
            lpc_search_enter();
        else if (lpc.level == LPL_SHOW || lpc.level == LPL_ALLEPS)
            lpc_find_enter();
        break;
    case LPC_MORE:
        if (lpc.level == LPL_SHOWS)
            lpc_home_card();
        else if (lpc.level == LPL_EPISODE && !lpc.preview && lpc.si >= 0 && lpc.at < lpc.neps)
            lpc_ep_sheet(lpc_show(), &lpc.eps[lpc.at], 0);
        else if (lpc.level >= LPL_ALLSHOWS && lpc.level < LPL_DISC)
            lpc_lib_sheet();
        else if (lpc.level == LPL_SHOW || lpc.level == LPL_ALLEPS)
            lpc_show_sheet();
        break;
    case LVL_HEAD:
        if (lpc.level == LPL_EPISODE) lpc_goshow();
        break;
    case LVL_ITEM_PILL:
        if ((lpc.level == LPL_SHOW || lpc.level == LPL_ALLEPS) && !lpc.preview && lpc_ep(arg)) lpc_ep_pill(lpc_ix(arg));
        break;
    case LVL_OPEN:
        lpc_open_item(arg);
        break;
    case LVL_HOLD:
    case LVL_DOTS:
        lpc_hold(arg);
        break;
    case LVL_PILL:
        lpc_pill();
        break;
    case LVL_PICK:
        lpc_pick(arg);
        break;
    case LVL_SEG:
        if (lpc.level == LPL_DISC) lpc_disc_tab(arg);
        break;
    case LVL_MARK:
        if (lpc.selecting && m1_sel_toggle(&lpc.ms, arg)) lpc_model(), lvl_redraw();
        break;
    case LVL_SELALL:
        if (lpc.selecting) m1_sel_toggle_all(&lpc.ms), lpc_model(), lvl_redraw();
        break;
    case LVL_SELEND:
        if (lpc.selecting) lpc_select(0);
        break;
    case LVL_BAR:
        lpc_sel_bar();
        break;
    case LVL_MODAL_CANCEL:
        if (pn_busy() && !pn_cancelling()) lpc_refresh(-1);
        break;
    case LVK_CHANGE:
        if (lpc.level == LPL_FIND) {
            snprintf(lpc.fq, sizeof lpc.fq, "%s", lvkb_text());
            lpc_find_match();
            lpc_model();
            lvl_changed(0);
        } else if (lpc.level == LPL_SEARCH && !lvkb_text()[0] && lpc.sq[0]) {
            lpc.sq[0] = 0, lpc.aqh = 0, lpc.rown = 0, lpc.sstate = LSS_IDLE, lpc.srn = 0;
            lpc_srch_leave();
            lvs_empty(&lpc.art);
            lpc_srch_apply();
        }
        break;
    case LVK_GO:
        if (lpc.level == LPL_SEARCH) {
            const char *t = lvkb_text();
            if (t[0]) lvkb_show(0), lpc_search_submit(t);
        } else if (lpc.level == LPL_FIND) {
            lvkb_show(0);
        }
        break;
    case LVK_HIDE:
        break;
    default:
        lvp_act(what, arg);
        break;
    }
}

/* The words and marks again from what is loaded; the card is read again when Continue Listening's items change. */
static void lpc_retext(void) {
    int i;
    lpc.dgen = pn_dl_gen(), lpc.rev = pc_rev(), lpc.playing = lpc_playing();
    if (lpc.level == LPL_DISC || lpc.level == LPL_SEARCH || lpc.preview) return;
    if (lpc.level == LPL_FIND) {
        if (lpc_find_more()) lpc_model(), lvl_redraw();
        return;
    }
    if (lpc.level == LPL_SHOWS) {
        pc_cont_t fresh[PP_SHELF_MAX];
        int nf = pc_continue(lpc.shows, lpc.nshows, fresh, PP_SHELF_MAX), same = nf == lpc.ncont;
        for (i = 0; same && i < nf; ++i)
            if (fresh[i].hash != lpc.cont[i].hash || fresh[i].show != lpc.cont[i].show) same = 0;
        if (!same) {
            if (nf == lpc.ncont) {
                for (i = 0; i < nf; ++i)
                    if (fresh[i].show != lpc.cont[i].show) lvs_drop(&lpc.art, i);
                memcpy(lpc.cont, fresh, (unsigned)nf * sizeof fresh[0]);
                lpc_model();
                lvl_redraw();
                return;
            }
            lpc_reload();
            return;
        }
    }
    lpc_model();
    lvl_redraw();
}

/* A refresh asked here, and See All's fetch: their ends. */
static int lpc_jobs(void) {
    int done = 0, total = 0, did = 0;
    if (lpc.refreshing && !pn_busy()) {
        char msg[96];
        lpc.refreshing = 0;
        pg_refresh_result(msg, sizeof msg);
        pins_heal_shows(); /* (the refresh may have renamed an import's folder) */
        lpc_reload();
        if (msg[0]) pod_toast(msg);
        did = 1;
    } else if (pn_busy()) {
        int part = pn_part(), canc = pn_cancelling();
        unsigned cur = pn_current();
        pn_progress(&done, &total);
        if (done != lpc.done || part != lpc.part || cur != lpc.cur_h || canc != lpc.cancelling)
            lpc.done = done, lpc.part = part, lpc.cur_h = cur, lpc.cancelling = canc, lpc_retext(), did = 1;
    }
    if (!lpc.aopen) return did;
    if (pn_arch_state() == PN_AR_RUNNING) {
        if (pn_arch_count() != lpc.acnt) lpc.acnt = pn_arch_count(), lpc_retext(), did = 1;
    } else if (!pn_job_busy()) {
        unsigned h = lpc.aopen;
        int code = pn_arch_failed(h), here = (lpc.level == LPL_SHOW || lpc.level == LPL_FIND) && lpc.show == h;
        lpc.aopen = 0;
        lpc_reload();
        if (here && code && code != PN_CANCELLED) pod_toast(pg_status_word(code));
        if (here && lpc.level == LPL_SHOW && !code && lpc.arch && !lvm_up()) lpc_go(LPL_ALLEPS);
        did = 1;
    }
    return did;
}

static int lpc_match_ep(const pc_ep_t *eps, int n, const char *base, unsigned hash) {
    int k;
    for (k = 0; k < n; ++k)
        if ((hash && eps[k].hash == hash) || (base[0] && eps[k].file[0] && !strcasecmp(eps[k].file, base))) return k;
    return -1;
}

/* Resolve an episode path against the currently loaded show (recent list, then archive if present). */
static unsigned lpc_resolve_ep(const char *path, int *full_out) {
    const char *p, *base = path;
    unsigned h = path && path[0] ? pc_hash(path) : 0;
    int k;
    *full_out = 0;
    if (lpc.si < 0 || !path || !path[0]) return 0;
    for (p = path; *p; ++p)
        if (*p == '/') base = p + 1;
    k = lpc_match_ep(lpc.eps, lpc.neps, base, h);
    if (k >= 0) return pg_ep_key(&lpc.eps[k]);
    if (pc_has_archive(lpc_show())) {
        int m = 0;
        pc_ep_t *all = pc_load_fit(lpc_show(), &m, 1);
        if (all) {
            unsigned key = 0;
            k = lpc_match_ep(all, m, base, h);
            if (k >= 0) key = pg_ep_key(&all[k]), *full_out = 1;
            free(all);
            return key;
        }
    }
    return 0;
}

static void lpc_apply_goto(void) {
    unsigned show = lpc.goto_show;
    int notes = lpc.goto_notes;
    char path[PC_FILE * 3 + 24];
    snprintf(path, sizeof path, "%s", lpc.goto_path);
    lpc.goto_pend = lpc.goto_notes = 0, lpc.goto_show = 0, lpc.goto_path[0] = 0;
    lpc_srch_leave();
    lpc_find_close();
    if (lpc.preview) lpc.preview = 0, pn_preview_drop();
    lpc.selecting = 0;
    lpc.depth = 0;
    if (!show) {
        lpc.level = LPL_SHOWS, lpc.show = lpc.feed = lpc.ep = 0, lpc.filt = 0;
        lpc_redo(0);
        return;
    }
    lpc.back[lpc.depth++] = (lpc_at_t){LPL_SHOWS, 0, 0, 0, 0, 0};
    lpc.level = LPL_SHOW, lpc.show = show, lpc.feed = 0, lpc.ep = 0, lpc.filt = 0, lpc.full = 0;
    lpc_load();
    if (notes && lpc.level == LPL_SHOW && lpc.si >= 0) {
        int full = 0;
        unsigned ep = lpc_resolve_ep(path, &full);
        if (ep) {
            lpc.back[lpc.depth++] = (lpc_at_t){LPL_SHOW, 0, 0, lpc.show, lpc.feed, 0};
            lpc.level = LPL_EPISODE, lpc.ep = ep, lpc.full = full;
        }
    }
    lpc_redo(0);
}

/* Downloads, new episodes, places and the playing track, at the AWTK page's pace. */
static int lpc_work(void) {
    int did;
    if (!lvs_free_to_park()) {
        lvs_layers(&did);
        if (lpc.goto_pend) lvn_close();
        return did;
    }
    if (lpc.goto_pend) {
        lpc_apply_goto();
        return 1;
    }
    if (lpc_relight()) lvl_redraw();
    {
        const unsigned *bp = lvl_bar_px();
        if (bp)
            lvh_bar_px_gen(bp, lvl_bar_gen());
        else
            lvh_bar(lvl_bar());
    }
    did = lpc.sc && lpc.sc == lpc.dl ? 0 : lvs_work(&lpc.art);
    if (lpc.level == LPL_SHOWS && pg_tot_step(&lpc.tot, lpc.root, lpc.shows, lpc.nshows)) lvl_redraw(), did = 1;
    if (!m1_screen_lit()) return did;
    if (lpc.sc && (lpc.level == LPL_DLS || lpc.level == LPL_SAVED)) {
        lpc_scan_step();
        did = 1;
    }
    if ((int)(time_now_ms() - lpc.look) < 0) return did;
    lpc.look = time_now_ms() + LPC_TICK_MS;
    pc_note(cc_playing());
    scrobble_note(cc_playing());
    if (lpc.level == LPL_DISC) lpc_disc_sync();
    if (lpc.level == LPL_SEARCH) lpc_srch_sync();
    did |= lpc_jobs();
    did |= lpc_ep_cover();
    if (!lpc.selecting && lpc.gen != pn_gen())
        lpc_reload();
    else if (lpc.dgen != pn_dl_gen() || lpc.rev != pc_rev() || lpc.playing != lpc_playing())
        lpc_retext();
    else
        return did;
    return 1;
}

/* The page. */
static void lpc_front(void) {
    if (lpc.woke) {
        lpc.woke = 0;
        if (lpc.level == LPL_SEARCH || lpc.level == LPL_FIND) {
            lvkb_set_text(lpc.saved_kb);
            lvl_redraw();
        }
    }
    if (lvs_layers_front()) return;
    if (lpc.goto_pend) {
        lpc_apply_goto();
        pg_awake_arm();
        return;
    }
    if (lpc.level == LPL_DISC) {
        if (!pcsearch_setting()) {
            lpc_back();
            return;
        }
        if (!lpc.loading) lpc_disc_apply(), lpc_disc_sync();
        return;
    }
    if (lpc.level == LPL_SEARCH || lpc.preview) {
        if (!pcsearch_setting()) {
            while (lpc.depth && (lpc.level == LPL_SEARCH || lpc.level == LPL_DISC || lpc.preview)) lpc_back();
            return;
        }
        return;
    }
    if (lpc.level == LPL_FIND) {
        lpc.search = pcsearch_setting();
        if (lpc.gen != pn_gen()) lpc_reload();
        return;
    }
    if (lpc.gen != pn_gen() || lpc.search != pcsearch_setting() || lpc.level == LPL_SAVED) {
        lpc.off = lvl_off();
        lpc_redo(lpc.off);
    } else if (lpc.dgen != pn_dl_gen() || lpc.rev != pc_rev() || lpc.playing != lpc_playing()) {
        lpc_retext();
    } else if (lpc.level == LPL_SHOWS) {
        int sv = pg_saved_read(lpc.root, (unsigned *)0, (unsigned *)0);
        if (sv != lpc.saved) {
            lpc.saved = sv;
            lpc_model();
            lvl_redraw();
        }
    }
    pg_awake_arm();
}

static lvh_park_mode lpc_park(void) { return lpc.depth || lpc.selecting ? LVH_PARK_INTERNAL : LVH_PARK_READY; }

static void lpc_suspend(void) {
    lpc_morph_drop();
    lpc.off = lvl_off();
    if (lpc.level == LPL_SEARCH || lpc.level == LPL_FIND) {
        snprintf(lpc.saved_kb, sizeof lpc.saved_kb, "%s", lvkb_text());
        lpc.was_shown = lvkb_shown();
    }
}

static void lpc_wake(void) {
    lpc_relight();
    if (lpc.level == LPL_SEARCH || lpc.level == LPL_FIND) {
        lpc.woke = 1;
        lvkb_sync_layer(&lpc.kb);
        lpc.kb.start_hidden = !lpc.was_shown;
    }
    lvl_give(&lpc.m, lpc.off);
}

static int lpc_log(char *line, unsigned size, int part) {
    if (part == 1) return lvp_log(line, size);
    if (part) return lvu_gestures(line, size, part - 2);
    return lvs_log(&lpc.art, line, size);
}

static void lpc_end(void) {
    lpc_srch_leave();
    if (lpc.preview || pn_preview_parser()) pn_preview_drop();
    if (!pn_job_busy()) pn_search_clean(), pn_chart_clean();
    lpc_find_close();
    m1_sel_free(&lpc.ms);
    lvs_free(&lpc.art);
    lvt_end(lpc.win);
    lpc_free_eps();
    lpc_free_dls();
    free(lpc.shows);
    free(lpc.pic);
    free(lpc.cover);
    free(lpc.notes);
    free(lpc.under);
    pc_flush();
    memset(&lpc, 0, sizeof lpc);
}

static int lpc_begin(void *win) {
    unsigned want = lpc_want;
    int want_notes = lpc_want_notes;
    char want_path[PC_FILE * 3 + 24];
    snprintf(want_path, sizeof want_path, "%s", lpc_want_path);
    lpc_began = 1, lpc_want = 0, lpc_want_notes = 0, lpc_want_path[0] = 0;
    memset(&lpc, 0, sizeof lpc);
    lpc.win = lpc.art.win = win, lpc.art.file = lpc_file, lpc.si = -1, lpc.keep_off = -1;
    lpc.shows = calloc(PC_MAX_SHOWS + 1, sizeof *lpc.shows);
    if (!lpc.shows) return -1;
    pc_root(lpc.root);
    lpc.show = want, lpc.level = want ? LPL_SHOW : LPL_SHOWS;
    lpc_load();
    if (want && want_notes && lpc.level == LPL_SHOW && lpc.si >= 0) {
        int full = 0;
        unsigned ep = lpc_resolve_ep(want_path, &full);
        if (ep) {
            lpc.back[lpc.depth++] = (lpc_at_t){LPL_SHOW, 0, 0, lpc.show, lpc.feed, 0};
            lpc.level = LPL_EPISODE, lpc.ep = ep, lpc.full = full;
            lpc_load();
        }
    }
    if (!lpc_tiles()) return -1;
    lpc_picture();
    lpc_model();
    lvl_give(&lpc.m, 0);
    pg_awake_arm();
    return 0;
}

void *lvpods_up(void) { return lpc.win; }

static int lpc_open_page(unsigned show, const char *path, int notes) {
    static const lvh_page page = {
        .name = "LVGL Podcasts",
        .view = &lvl_view,
        .begin = lpc_begin,
        .act = lpc_act,
        .work = lpc_work,
        .front = lpc_front,
        .leave = lvs_leave,
        .log = lpc_log,
        .end = lpc_end,
        .dark = lvp_dark,
        .park = lpc_park,
        .suspend = lpc_suspend,
        .wake = lpc_wake,
        .player = 1,
    };
    pins_heal_shows(); /* (a show pinned under an import's temporary name follows its rename) */
    lpc_want = show, lpc_want_notes = show && notes, lpc_began = 0;
    snprintf(lpc_want_path, sizeof lpc_want_path, "%s", path ? path : "");
    return lvh_open(&page) || (show && !lpc_began) ? -1 : 0;
}

int lvpods_open(unsigned show) { return lpc_open_page(show, (const char *)0, 0); }

int lvpods_goto(const char *path, int notes) {
    unsigned show = path && pc_is_path(path) ? pc_show_of(path) : 0;
    if (lpc.win) {
        lpc.goto_pend = 1;
        lpc.goto_show = show;
        lpc.goto_notes = show && notes != 0;
        snprintf(lpc.goto_path, sizeof lpc.goto_path, "%s", show && path ? path : "");
        m1_uncover(lpc.win);
        return 0;
    }
    return lpc_open_page(show, path, notes);
}
