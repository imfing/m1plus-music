/* TIDAL's sign-in by phone and its account page (patch/lvtd.h, docs/modules/tidal.md). */
#include "offsets.inc"
#include "stock.h"
#include "common.h"
#include "home.h"
#include "i18n.h"
#include "entries.h"
#include "covercache.h"
#include "grid.h"
#include "keyboard.h"
#include "acache.h"
#include "tdapi.h"
#include "sbapi.h"
#include "libsrc.h"
#include "tdsrc.h"
#include "lvhost.h"
#include "lvextra_pages.h"
#include "lvtd.h"

#define LVTA_TICK_MS 250
#define LVTA_MAX_ITEMS 16

enum { LVTA_V_AUTH = 0, LVTA_V_ACCOUNT, LVTA_V_QSTREAM, LVTA_V_QDL, LVTA_V_CSIZE };
enum {
    LVTA_IT_HERO = 0,
    LVTA_IT_RETRY,
    LVTA_IT_WHO,
    LVTA_IT_QHEAD,
    LVTA_IT_AUTOPLAY,
    LVTA_IT_QSTREAM,
    LVTA_IT_QDL,
    LVTA_IT_Q_SAME,
    LVTA_IT_Q_HIRES,
    LVTA_IT_Q_LOSSLESS,
    LVTA_IT_Q_HIGH,
    LVTA_IT_Q_LOW,
    LVTA_IT_CSIZE,
    LVTA_IT_CACHE,
    LVTA_IT_DHEAD,
    LVTA_IT_DOWNLOADS,
    LVTA_IT_AHEAD,
    LVTA_IT_REFRESH,
    LVTA_IT_SIGNOUT,
    LVTA_IT_SIZE0 /* and AC_SIZES - 1 more */
};

static struct {
    lvc_model m;
    int view, want_auth, modal, off, acc_off;
    unsigned char rows[LVTA_MAX_ITEMS];
    int nrows, cache_cnt, dl_cnt;
    unsigned next_tick, next_poll;
    int polling, refreshing, logging_out, pruning;
    unsigned char qr[QR_BYTES];
    int qr_ok;
    lvc_bighero_data hero;
    const char *err; /* what went wrong, NULL nothing */
    int err_wifi; /* it is the connection */
    char link[128], user[64], region[64], cache_sub[80], dl_sub[80], size_sub[AC_SIZES][AC_SIZE_TEXT];
} lvta __attribute__((section(".scratch")));

static void lvta_add(unsigned char tag) {
    if (lvta.nrows < LVTA_MAX_ITEMS) lvta.rows[lvta.nrows++] = tag;
}

static void lvta_upper_qr(const char *uri, char *out, unsigned cap) {
    static const char pre[] = "HTTPS://";
    unsigned i = 0, o = 0;
    int has_scheme = (uri[0] == 'h' || uri[0] == 'H') && (uri[1] == 't' || uri[1] == 'T');
    if (!has_scheme)
        for (i = 0; pre[i] && o + 1 < cap; ++i) out[o++] = pre[i];
    for (i = 0; uri[i] && o + 1 < cap; ++i) {
        char c = uri[i];
        out[o++] = (c >= 'a' && c <= 'z') ? (char)(c - 32) : c;
    }
    out[o] = 0;
}

static void lvta_sync_dev(void) {
    td_auth_dev_t dev;
    char qr_text[160];
    if (tda_auth_device(&dev)) {
        snprintf(lvta.link, sizeof lvta.link, "%s", dev.verify_uri);
        lvta_upper_qr(dev.verify_uri, qr_text, sizeof qr_text);
        lvta.qr_ok = qr_make(qr_text, -1, lvta.qr) == QR_SIZE;
    } else {
        lvta.link[0] = 0;
        lvta.qr_ok = 0;
    }
}

static const char *lvta_qname(int q) {
    static const char *const qnames[TD_Q_COUNT] = {"Low", "High", "Lossless", "hr"};
    return q == TD_DQ_SAME ? TR("Same as Streaming") : TR(qnames[q >= 0 && q < TD_Q_COUNT ? q : TD_Q_LOSSLESS]);
}

static const char *lvta_size(int i) { return ac_size_text(i, lvta.size_sub[i]); }

static void lvta_item(int i, lvc_item *out) {
    int q = lvta.view == LVTA_V_QDL ? tda_dl_quality_get() : tda_quality_get();
    unsigned char tag;
    if (i < 0 || i >= lvta.nrows) return;
    tag = lvta.rows[i];
    if (tag >= LVTA_IT_SIZE0) {
        out->kind = LVC_ROW;
        out->title = lvta_size(tag - LVTA_IT_SIZE0);
        out->tail = LVC_TAIL_CHECK;
        out->val = tda_cache_size_get() == tag - LVTA_IT_SIZE0;
        return;
    }
    switch (tag) {
    case LVTA_IT_HERO:
        out->kind = LVC_CUSTOM, out->tail = LVC_CUST_BIGHERO;
        out->extra = &lvta.hero, out->max_v = lvc_bighero_h(&lvta.hero);
        if (!lvta.err) out->flags = LVC_F_SPIN;
        break;
    case LVTA_IT_RETRY:
        out->kind = LVC_PILL, out->min_v = LVTD_PILL_W;
        out->title = TR("Try Again");
        out->flags = LVC_F_ACCENT;
        break;
    case LVTA_IT_WHO:
        out->kind = LVC_CUSTOM, out->tail = LVC_CUST_WHO, out->max_v = LVC_WHO_H;
        out->title = lvta.user[0] ? lvta.user : "TIDAL";
        out->sub = lvta.region;
        out->flags = LVC_F_CARD;
        break;
    case LVTA_IT_QHEAD:
        out->kind = LVC_HDR;
        out->title = TR("Playback");
        break;
    case LVTA_IT_AUTOPLAY:
        out->kind = LVC_ROW;
        out->title = TR("Autoplay");
        out->sub = TR("Similar songs after the queue");
        out->tail = LVC_TAIL_SWITCH;
        out->val = td_autoplay_get();
        break;
    case LVTA_IT_QSTREAM:
        out->kind = LVC_ROW;
        out->title = TR("Streaming Quality");
        out->sub = lvta_qname(tda_quality_get());
        out->tail = LVC_TAIL_CHEVRON;
        break;
    case LVTA_IT_QDL:
        out->kind = LVC_ROW;
        out->title = TR("Download Quality");
        out->sub = lvta_qname(tda_dl_quality_get());
        out->tail = LVC_TAIL_CHEVRON;
        break;
    case LVTA_IT_Q_SAME:
        out->kind = LVC_ROW;
        out->title = TR("Same as Streaming");
        out->sub = lvta_qname(tda_quality_get());
        out->tail = LVC_TAIL_CHECK;
        out->val = q == TD_DQ_SAME;
        break;
    case LVTA_IT_Q_HIRES:
        out->kind = LVC_ROW;
        out->title = TR("hr"), out->sub = TR("Best available");
        out->tail = LVC_TAIL_CHECK;
        out->val = q == TD_Q_HIRES;
        break;
    case LVTA_IT_Q_LOSSLESS:
        out->kind = LVC_ROW;
        out->title = TR("Lossless"), out->sub = "FLAC · 16-bit / 44.1 kHz";
        out->tail = LVC_TAIL_CHECK;
        out->val = q == TD_Q_LOSSLESS;
        break;
    case LVTA_IT_Q_HIGH:
        out->kind = LVC_ROW;
        out->title = TR("High"), out->sub = "AAC · 320 kbps";
        out->tail = LVC_TAIL_CHECK;
        out->val = q == TD_Q_HIGH;
        break;
    case LVTA_IT_Q_LOW:
        out->kind = LVC_ROW;
        out->title = TR("Low"), out->sub = "AAC · 96 kbps";
        out->tail = LVC_TAIL_CHECK;
        out->val = q == TD_Q_LOW;
        break;
    case LVTA_IT_DHEAD:
        out->kind = LVC_HDR;
        out->title = TR("Downloads");
        break;
    case LVTA_IT_CSIZE:
        out->kind = LVC_ROW;
        out->title = TR("Audio Cache Size");
        out->sub = lvta_size(tda_cache_size_get());
        out->tail = LVC_TAIL_CHEVRON;
        break;
    case LVTA_IT_CACHE:
        out->kind = LVC_ROW;
        out->title = TR("Clear Audio Cache");
        out->sub = lvta.cache_sub;
        if (!lvta.cache_cnt) out->flags = LVC_F_DIM;
        break;
    case LVTA_IT_DOWNLOADS:
        out->kind = LVC_ROW;
        out->title = TR("Clear Downloads");
        out->sub = lvta.dl_sub;
        if (!lvta.dl_cnt) out->flags = LVC_F_DIM;
        break;
    case LVTA_IT_AHEAD:
        out->kind = LVC_HDR;
        out->title = TR("Account");
        break;
    case LVTA_IT_REFRESH:
        out->kind = LVC_ROW;
        out->title = TR("Refresh Session");
        out->tail = lvta.refreshing ? LVC_TAIL_SPINNER : LVC_TAIL_NONE;
        if (lvta.refreshing) out->flags = LVC_F_DIM;
        break;
    case LVTA_IT_SIGNOUT:
        out->kind = LVC_ROW;
        out->title = TR("Sign Out");
        out->flags = LVC_F_RED;
        break;
    }
}

/* Every state of the sign-in stands at the same places. */
static void lvta_hero(void) {
    memset(&lvta.hero, 0, sizeof lvta.hero);
    lvta.hero.side = LVC_BIGHERO_QR;
    if (lvta.err) {
        lvta.hero.glyph = lvta.err_wifi ? "pod_es_wifi" : "pod_es_tidal";
        lvta.hero.title = lvta.err;
        lvta.hero.text = lvta.err_wifi ? TR("Check Wi-Fi and try again") : (const char *)0;
    } else if (lvta.link[0]) {
        if (lvta.qr_ok) lvta.hero.qr = lvta.qr, lvta.hero.qr_size = QR_SIZE;
        lvta.hero.title = lvta.link;
        lvta.hero.text = TR("Scan with your phone, or open this address in a browser");
        lvta.hero.status = TR("Waiting for sign-in…");
    } else {
        lvta.hero.text = TR("Getting a code from TIDAL…");
    }
}

static void lvta_fail(const char *what, int wifi) { lvta.err = what, lvta.err_wifi = wifi; }

static void lvta_sync_cache(void) {
    unsigned kb = 0, dkb = 0;
    int cnt = 0, dcnt = 0;
    if (tda_cache_stats(&kb, &cnt)) { /* else what was known stays */
        lvta.cache_cnt = cnt;
        ac_use_text(lvta.cache_sub, sizeof lvta.cache_sub, kb, cnt);
    }
    tda_dl_stats(&dkb, &dcnt);
    lvta.dl_cnt = dcnt;
    ac_use_text(lvta.dl_sub, sizeof lvta.dl_sub, dkb, dcnt);
}

static int lvta_sub_view(void) {
    return lvta.view == LVTA_V_QSTREAM || lvta.view == LVTA_V_QDL || lvta.view == LVTA_V_CSIZE;
}

static void lvta_rebuild(void) {
    int rev = lvta.m.rev;
    lvta.nrows = 0;
    memset(&lvta.m, 0, sizeof lvta.m);
    lvta.m.item = lvta_item;
    lvta.m.right_kind = lvta.view != LVTA_V_AUTH ? 1 : 0;
    if (lvta.view == LVTA_V_AUTH) {
        lvta.m.title = TR("Sign In");
        lvta.m.large_title = 0;
        lvta_sync_dev();
        lvta_hero();
        lvta_add(LVTA_IT_HERO);
        if (lvta.err) lvta_add(LVTA_IT_RETRY);
    } else if (lvta.view == LVTA_V_QSTREAM || lvta.view == LVTA_V_QDL) {
        lvta.m.title = TR(lvta.view == LVTA_V_QDL ? "Download Quality" : "Streaming Quality");
        lvta.m.large_title = 1;
        lvta.m.can_edge_pop = 1;
        if (lvta.view == LVTA_V_QDL) lvta_add(LVTA_IT_Q_SAME);
        lvta_add(LVTA_IT_Q_HIRES);
        lvta_add(LVTA_IT_Q_LOSSLESS);
        lvta_add(LVTA_IT_Q_HIGH);
        lvta_add(LVTA_IT_Q_LOW);
    } else if (lvta.view == LVTA_V_CSIZE) {
        int i;
        lvta.m.title = TR("Audio Cache Size");
        lvta.m.large_title = 1;
        lvta.m.can_edge_pop = 1;
        for (i = 0; i < AC_SIZES; ++i) lvta_add((unsigned char)(LVTA_IT_SIZE0 + i));
    } else {
        td_conf_t c;
        tda_conf_get(&c);
        snprintf(lvta.user, sizeof lvta.user, "%s", c.username);
        lvta.region[0] = 0;
        if (c.country_code[0]) snprintf(lvta.region, sizeof lvta.region, "%s · %s", TR("Region"), c.country_code);
        lvta.pruning = tda_cache_pruning(); /* before the size is read: lvta_work reads it again when they are gone */
        lvta_sync_cache();
        lvta.m.title = TR("Settings");
        lvta.m.large_title = 1;
        lvta_add(LVTA_IT_WHO);
        lvta_add(LVTA_IT_QHEAD);
        lvta_add(LVTA_IT_AUTOPLAY);
        lvta_add(LVTA_IT_QSTREAM);
        lvta_add(LVTA_IT_CSIZE);
        lvta_add(LVTA_IT_CACHE);
        lvta_add(LVTA_IT_DHEAD);
        lvta_add(LVTA_IT_QDL);
        lvta_add(LVTA_IT_DOWNLOADS);
        lvta_add(LVTA_IT_AHEAD);
        lvta_add(LVTA_IT_REFRESH);
        lvta_add(LVTA_IT_SIGNOUT);
    }
    lvta.m.count = lvta.nrows;
    lvta.m.rev = rev + 1;
}

static void lvta_start_auth(void) {
    int r;
    lvta.err = (const char *)0;
    lvta.link[0] = 0;
    lvta.qr_ok = 0;
    lvta.polling = 0;
    tda_auth_reset();
    r = tda_auth_start();
    if (r == TD_NOWIFI)
        lvta_fail(TR("Not Connected"), 1);
    else if (r != TD_OK)
        lvta_fail(TR("Can't connect to TIDAL"), 1);
}

static void lvta_act(int what, int arg) {
    if (lvta.modal || lvp_act(what, arg)) return;
    if (what == LVU_BACK || what == LVC_BACK || what == LVC_BACK_POP) {
        if (lvta_sub_view()) {
            lvta.view = LVTA_V_ACCOUNT;
            lvta_rebuild();
            lvc_reload(&lvta.m, lvta.acc_off, -1);
            return;
        }
        lvh_back();
        return;
    }
    if (what == LVC_RIGHT && lvta.view != LVTA_V_AUTH) {
        if (!lvh_player()) m1_open_now_playing();
        return;
    }
    if (what != LVC_TAP || arg < 0 || arg >= lvta.nrows) return;
    if (lvta.rows[arg] >= LVTA_IT_SIZE0) {
        if (tda_cache_size_set(lvta.rows[arg] - LVTA_IT_SIZE0) != 0) pod_toast(TR("Failed"));
        lvc_redraw();
        return;
    }
    switch (lvta.rows[arg]) {
    case LVTA_IT_RETRY:
        lvta_start_auth();
        lvta_rebuild();
        lvc_reload(&lvta.m, 0, 0);
        break;
    case LVTA_IT_AUTOPLAY:
        if (td_autoplay_set(!td_autoplay_get()) != 0) pod_toast(TR("Failed"));
        lvc_redraw();
        break;
    case LVTA_IT_QSTREAM:
    case LVTA_IT_QDL:
    case LVTA_IT_CSIZE:
        lvta.acc_off = lvc_off();
        lvta.view = lvta.rows[arg] == LVTA_IT_QDL     ? LVTA_V_QDL
                    : lvta.rows[arg] == LVTA_IT_CSIZE ? LVTA_V_CSIZE
                                                      : LVTA_V_QSTREAM;
        lvta_rebuild();
        lvc_reload(&lvta.m, 0, +1);
        break;
    case LVTA_IT_Q_SAME:
    case LVTA_IT_Q_HIRES:
    case LVTA_IT_Q_LOSSLESS:
    case LVTA_IT_Q_HIGH:
    case LVTA_IT_Q_LOW: {
        int q = lvta.rows[arg] == LVTA_IT_Q_SAME       ? TD_DQ_SAME
                : lvta.rows[arg] == LVTA_IT_Q_HIRES    ? TD_Q_HIRES
                : lvta.rows[arg] == LVTA_IT_Q_LOSSLESS ? TD_Q_LOSSLESS
                : lvta.rows[arg] == LVTA_IT_Q_HIGH     ? TD_Q_HIGH
                                                       : TD_Q_LOW;
        if (lvta.view == LVTA_V_QDL)
            tda_dl_quality_set(q);
        else
            tda_quality_set(q);
        lvta_rebuild();
        lvc_redraw();
        break;
    }
    case LVTA_IT_CACHE:
        if (lvta.cache_cnt > 0) {
            pod_toast(TR(tda_cache_clear() ? "Audio cache cleared" : "Failed"));
            lvta_rebuild();
            lvc_redraw();
        }
        break;
    case LVTA_IT_DOWNLOADS:
        if (lvta.dl_cnt > 0) {
            lvta.modal = 1;
            if (pod_confirm_code(TR("Clear all downloads?")) == CONFIRM_YES) {
                int r = tda_dl_clear();
                pod_toast(TR(r == 0 ? "Downloads cleared" : "Failed"));
                lvta_rebuild();
                lvc_redraw();
            }
            lvta.modal = 0;
        }
        break;
    case LVTA_IT_REFRESH:
        if (!lvta.refreshing) {
            int r = tda_refresh_session();
            if (r == TD_NOWIFI)
                pod_toast(TR("Connect to Wi-Fi first"));
            else if (r == TD_OK)
                lvta.refreshing = 1;
            else
                pod_toast(TR("Failed"));
            lvta_rebuild();
            lvc_redraw();
        }
        break;
    case LVTA_IT_SIGNOUT:
        lvta.modal = 1;
        if (pod_confirm_code(TR("Sign out of TIDAL?")) == CONFIRM_YES) {
            if (tda_logout() == TD_OK)
                lvta.logging_out = 1;
            else
                pod_toast(TR("Failed"));
        }
        lvta.modal = 0;
        break;
    }
}

static int lvta_work(void) {
    unsigned now = time_now_ms();
    if (lvp_on()) return lvp_work();
    if (lvta.modal || (int)(now - lvta.next_tick) < 0) return 0;
    lvta.next_tick = now + LVTA_TICK_MS;

    if (lvta.logging_out) {
        int st = tda_state(TD_K_LOGOUT, "", (int *)0);
        if (st == TD_ST_OK && !tda_signed_in()) {
            lvta.logging_out = 0;
            pod_toast(TR("Signed out"));
            lvh_back();
            return 1;
        }
        if (st == TD_ST_FAIL) {
            lvta.logging_out = 0;
            pod_toast(TR("Failed"));
            lvta_rebuild();
            lvc_redraw();
            return 1;
        }
        return 0;
    }

    if (lvta.view == LVTA_V_ACCOUNT) {
        int pruning = tda_cache_pruning();
        if (lvta.pruning && !pruning)
            lvta_rebuild(), lvc_redraw(); /* (the size under Clear Audio Cache) */
        else
            lvta.pruning = pruning;
        if (lvta.refreshing) {
            int code = TD_OK, st = tda_state(TD_K_REFRESH, "", &code);
            if (st != TD_ST_LOAD && st != TD_ST_NONE) {
                lvta.refreshing = 0;
                pod_toast(TR(st == TD_ST_OK      ? "Session refreshed"
                             : code == TD_UNAUTH ? "Session expired"
                                                 : "Can't connect to the server"));
                lvta_rebuild();
                lvc_redraw();
                return 1;
            }
        }
        return 0;
    }

    /* Auth view polling */
    {
        int acode = TD_OK, ast = tda_state(TD_K_AUTH_START, "", &acode);
        if (ast == TD_ST_FAIL && !lvta.err) {
            lvta_fail(acode == TD_NOWIFI ? TR("Not Connected") : TR("Can't connect to TIDAL"), 1);
            lvta_rebuild();
            lvc_reload(&lvta.m, 0, 0);
            return 1;
        }
        if (ast == TD_ST_OK && !lvta.link[0]) {
            td_auth_dev_t dev;
            lvta_rebuild();
            lvc_reload(&lvta.m, 0, 0);
            if (tda_auth_device(&dev)) lvta.next_poll = now + (dev.interval ? dev.interval : 5u) * 1000u;
            return 1;
        }
    }

    if (lvta.link[0] && !lvta.err) {
        if (lvta.polling) {
            int pcode = TD_OK, pst = tda_state(TD_K_AUTH_POLL, "", &pcode);
            if (pst == TD_ST_OK && tda_signed_in()) {
                lvta.polling = 0;
                pod_toast(TR("Signed in"));
                tda_sync();
                lvh_back();
                return 1;
            }
            if (pst == TD_ST_FAIL) {
                td_auth_dev_t dev;
                unsigned iv = tda_auth_device(&dev) && dev.interval ? dev.interval : 5u;
                lvta.polling = 0;
                if (pcode == TD_EXPIRED) {
                    lvta_fail(TR("Code expired"), 0);
                    lvta_rebuild();
                    lvc_reload(&lvta.m, 0, 0);
                    return 1;
                }
                lvta.next_poll = now + iv * 1000u;
            }
        } else if ((int)(now - lvta.next_poll) >= 0) {
            if (tda_auth_poll() == TD_OK)
                lvta.polling = 1;
            else
                lvta.next_poll = now + 5000u;
        }
    }
    return 0;
}

static void lvta_front(void) {
    if (lvp_front()) return;
    lvta.next_tick = time_now_ms() + LVTA_TICK_MS;
    lvta_rebuild();
    lvc_redraw();
}

static void lvta_suspend(void) { lvta.off = lvc_off(); }

static void lvta_wake(void) {
    lvc_tiles_init();
    lvta_rebuild();
    lvc_give(&lvta.m, lvta.off);
}

static void lvta_end(void) {
    lvp_drop();
    if (lvta.view == LVTA_V_AUTH) tda_auth_reset();
    memset(&lvta, 0, sizeof lvta);
}

static int lvta_begin(void *win) {
    int want = lvta.want_auth;
    memset(&lvta, 0, sizeof lvta);
    (void)win;
    lvta.view = want ? LVTA_V_AUTH : LVTA_V_ACCOUNT;
    if (lvta.view == LVTA_V_AUTH) lvta_start_auth();
    lvta.next_tick = time_now_ms() + LVTA_TICK_MS;
    lvc_tiles_init();
    lvta_rebuild();
    lvc_give(&lvta.m, -1);
    return 0;
}

static const lvh_page lvta_page = {
    .name = "tidal_auth",
    .view = &lvc_view,
    .begin = lvta_begin,
    .act = lvta_act,
    .work = lvta_work,
    .front = lvta_front,
    .end = lvta_end,
    .suspend = lvta_suspend,
    .wake = lvta_wake,
    .dark = lvp_dark,
    .player = 1,
};

int lvtd_auth_open(void) {
    lvta.want_auth = 1;
    return lvh_open(&lvta_page);
}

int lvtd_account_open(void) {
    lvta.want_auth = 0;
    return lvh_open(&lvta_page);
}

/* ---- Add to Playlist picker for the user's own playlists on a server (patch/libsrc.h ls_pl) ---- */

static struct {
    lvc_model m;
    lvu_nav nav[1];
    const ls_pl_t *pl;
    ls_plrow_t *pls;
    int npls;
    char *ids; /* the tracks to add, "1,2,3" */
    char name[KB_MAX + 1];
    char subs[32][32];
    int off;
} lvtp __attribute__((section(".scratch")));

static struct {
    const ls_pl_t *pl;
    char *ids; /* lvtp_begin takes them */
    char name[KB_MAX + 1]; /* a copy: the caller's page is put away before lvtp_begin */
} lvtp_want __attribute__((section(".scratch")));

static void lvtp_create_done(const char *text) {
    if (!text || !text[0]) return;
    lvtp.pl->create(text, lvtp.ids);
    lvh_back();
}

static void lvtp_item(int i, lvc_item *out) {
    int idx;
    if (i == 0) {
        out->kind = LVC_ROW;
        out->title = TR("New Playlist");
        out->tail = LVC_TAIL_CHEVRON;
        return;
    }
    idx = i - 1;
    if (idx < 0 || idx >= lvtp.npls) return;
    out->kind = LVC_ROW;
    out->title = lvtp.pls[idx].name;
    if (idx < 32 && lvtp.pls[idx].songs) {
        m1_fmt(lvtp.subs[idx], sizeof lvtp.subs[idx], TR(lvtp.pls[idx].songs == 1 ? "%d track" : "%d tracks"),
               (int)lvtp.pls[idx].songs);
        out->sub = lvtp.subs[idx];
    }
}

static void lvtp_act(int what, int arg) {
    if (what == LVU_BACK || what == LVC_BACK || what == LVC_BACK_POP) {
        lvh_back();
        return;
    }
    if (what == LVC_TAP && arg == 0) {
        lvkb_prompt_open(TR("New Playlist"), TR("Playlist name"), lvtp.name, TR("Create"), KB_MAX, lvtp_create_done);
        return;
    }
    if (what == LVC_TAP && arg > 0 && arg - 1 < lvtp.npls) {
        lvtp.pl->add(lvtp.pls[arg - 1].id, lvtp.ids);
        lvh_back();
    }
}

static int lvtp_work(void) { return 0; }
static void lvtp_suspend(void) { lvtp.off = lvc_off(); }
static void lvtp_wake(void) { lvc_give(&lvtp.m, lvtp.off); }

static void lvtp_end(void) {
    free(lvtp.pls);
    free(lvtp.ids);
    memset(&lvtp, 0, sizeof lvtp);
}

static int lvtp_begin(void *win) {
    (void)win;
    memset(&lvtp, 0, sizeof lvtp);
    lvtp.pl = lvtp_want.pl, lvtp.ids = lvtp_want.ids, lvtp_want.ids = (char *)0;
    td_str_copy(lvtp.name, sizeof lvtp.name, lvtp_want.name);
    lvtp.npls = lvtp.pl->list(&lvtp.pls);
    lvtp.nav[0] = (lvu_nav){7, 44, LVC_BACK, "ah_nav_back", "ah_nav_back_down"};
    lvtp.m.title = TR("Add to Playlist");
    lvtp.m.nav = lvtp.nav, lvtp.m.nnav = 1, lvtp.m.title_end = 308;
    lvtp.m.item = lvtp_item;
    lvtp.m.count = lvtp.npls + 1;
    lvtp.m.rev = 1;
    lvc_give(&lvtp.m, -1);
    return 0;
}

int ls_pl_pick(const lib_src_t *src, const char *ids, const char *name) {
    static const lvh_page page = {
        .name = "tidal_pl_pick",
        .view = &lvc_view,
        .begin = lvtp_begin,
        .act = lvtp_act,
        .work = lvtp_work,
        .end = lvtp_end,
        .suspend = lvtp_suspend,
        .wake = lvtp_wake,
    };
    unsigned n;
    int r;
    if (!ls_pl(src) || !ids || !ids[0]) return -1;
    if (get_wifisignal() <= 0) {
        pod_toast(TR("Connect to Wi-Fi first"));
        return -1;
    }
    lvtp_want.pl = ls_pl(src);
    lvtp_want.ids = strdup(ids);
    if (!lvtp_want.ids) {
        pod_toast(TR("Not enough memory"));
        return -1;
    }
    n = strlen(name);
    if (n > KB_MAX)
        for (n = KB_MAX; n && m1_utf8_cont(name, n);) --n;
    memcpy(lvtp_want.name, name, n), lvtp_want.name[n] = 0;
    r = lvh_open(&page);
    free(lvtp_want.ids); /* (a page that did not open) */
    memset(&lvtp_want, 0, sizeof lvtp_want);
    return r;
}

/* ---- Artist Info (bio) & Album Info (review) reader page ---- */
#define LVTI_MAX_CHUNKS 32
#define LVTI_MAX_ROWS (LVTI_MAX_CHUNKS + 4)

static struct {
    int is_album, nd; /* nd: a Subsonic artist's biography */
    char id[SBA_ID], title[SBA_TEXT], sub[TD_TEXT], cover[SBA_ID];
} lvti_want __attribute__((section(".scratch")));

static struct {
    void *win;
    lvc_model m;
    lvu_nav nav[2];
    int is_album, nd, again, off, head_h, loaded, loading, err_wifi, nchunks, nrows, cov_ok; /* again: a full queue */
    unsigned gen, cgen, next;
    char id[SBA_ID], title[SBA_TEXT], sub[TD_TEXT], cover_uuid[SBA_ID], src[48], src_line[72];
    char *buf;
    const char *chunks[LVTI_MAX_CHUNKS];
    unsigned char cont[LVTI_MAX_CHUNKS];
    unsigned *cover_px, *blur_px;
    lvc_infohead_data head;
    unsigned char row_kind[LVTI_MAX_ROWS];
    int row_idx[LVTI_MAX_ROWS];
} lvti __attribute__((section(".scratch")));

enum { LVTI_R_HEAD = 0, LVTI_R_SPIN, LVTI_R_GAP, LVTI_R_NOTE, LVTI_R_TEXT, LVTI_R_SRC };

static void lvti_decode_cover(void) {
    enum { SIDE = LVC_INFOHEAD_SIDE };
    char url[96];
    int r, rad = lvti.is_album ? cover_radius(SIDE) : SIDE / 2;
    if (!lvti.cover_px) lvti.cover_px = (unsigned *)calloc(SIDE * SIDE, 4);
    if (!lvti.cover_px) return;
    url[0] = 0;
    if (lvti.cover_uuid[0]) {
        r = (lvti.nd ? sba_cover_get : tda_cover_get)(lvti.cover_uuid, url + 7, sizeof url - 7);
        if (r == 1) {
            memcpy(url, "file://", 7);
            if (cc_decode(lvti.win, url, 1, SIDE, lvti.is_album ? 1 : 2, lvti.cover_px)) {
                lvh_round(lvti.cover_px, SIDE, rad);
                if (!lvti.blur_px) lvti.blur_px = (unsigned *)calloc(AL_PHOTO_D * AL_PHOTO_D, 4);
                if (lvti.blur_px && !cc_decode(lvti.win, url, 1, AL_PHOTO_D, lvti.is_album ? 1 : 2, lvti.blur_px))
                    free(lvti.blur_px), lvti.blur_px = (unsigned *)0;
                lvti.cov_ok = 1;
                return;
            }
        }
    }
    if (!cc_decode(lvti.win, GRID_PLACEHOLDER, 0, SIDE, 1, lvti.cover_px)) {
        int i;
        for (i = 0; i < SIDE * SIDE; ++i) lvti.cover_px[i] = GRID_GREY;
    }
    lvh_round(lvti.cover_px, SIDE, rad);
}

static unsigned lvti_gen(void) { return lvti.nd ? sba_gen() : tda_gen(); }
static unsigned lvti_cover_gen(void) { return lvti.nd ? sba_cover_gen() : tda_cover_gen(); }

/* The text's TD_ST_*, *offline when it is not to be had for want of Wi-Fi. A cached Subsonic biography stands,
 * whatever a request of this run did. */
static int lvti_state(int *offline) {
    int code = 0, st;
    if (lvti.nd) {
        char head[8];
        *offline = 0;
        if (sba_bio(lvti.id, head, sizeof head)) return TD_ST_OK;
        st = sba_state(SBA_K_BIO, lvti.id, &code);
        if (lvti.again || st == SBA_ST_LOAD) return TD_ST_LOAD;
        if (st == SBA_ST_OK) return TD_ST_OK;
        *offline = get_wifisignal() <= 0 || (st == SBA_ST_FAIL && code == SBA_NOWIFI);
        return TD_ST_NONE;
    }
    st = tda_state(lvti.is_album ? TD_K_ALBUM_REVIEW : TD_K_ARTIST_BIO, lvti.id, &code);
    *offline = st == TD_ST_FAIL && code == TD_NOWIFI;
    return st;
}

static void lvti_rebuild(void) {
    int n = 0, i, st = lvti_state(&lvti.err_wifi);
    char *buf;
    lvti.loading = st == TD_ST_LOAD;
    if (!lvti.loaded && st == TD_ST_OK) {
        buf = (char *)calloc(1, 4096);
        if (buf) {
            int ok = lvti.nd         ? sba_bio(lvti.id, buf, 4096)
                     : lvti.is_album ? tda_album_review(lvti.id, buf, 4096, lvti.src, sizeof lvti.src)
                                     : tda_artist_bio(lvti.id, buf, 4096, lvti.src, sizeof lvti.src);
            if (ok && buf[0])
                lvti.nchunks = lvtext_split_para(buf, 2, 0, &lvti.buf, lvti.chunks, lvti.cont, LVTI_MAX_CHUNKS);
            free(buf);
        }
        lvti.loaded = 1;
    }
    lvti.row_kind[n] = LVTI_R_HEAD, lvti.row_idx[n++] = 0;
    if (lvti.loading) {
        lvti.row_kind[n] = LVTI_R_SPIN, lvti.row_idx[n++] = 0;
    } else if (lvti.nchunks > 0) {
        for (i = 0; i < lvti.nchunks && n < LVTI_MAX_ROWS - 1; ++i)
            lvti.row_kind[n] = LVTI_R_TEXT, lvti.row_idx[n++] = i;
        if (lvti.src[0] && n < LVTI_MAX_ROWS) {
            snprintf(lvti.src_line, sizeof lvti.src_line, "%s: %s", TR("Source"), lvti.src);
            lvti.row_kind[n] = LVTI_R_SRC, lvti.row_idx[n++] = 0;
        }
    } else {
        lvti.row_kind[n] = LVTI_R_GAP, lvti.row_idx[n++] = 0;
        lvti.row_kind[n] = LVTI_R_NOTE, lvti.row_idx[n++] = 0;
    }
    lvti.m.photo = lvti.cov_ok ? lvti.blur_px : (const unsigned *)0;
    lvti.nrows = n;
    lvti.m.count = n;
    ++lvti.m.rev;
}

static void lvti_item(int i, lvc_item *out) {
    if (i < 0 || i >= lvti.nrows) return;
    switch (lvti.row_kind[i]) {
    case LVTI_R_HEAD:
        out->kind = LVC_CUSTOM, out->tail = LVC_CUST_INFOHEAD, out->flags = LVC_F_NOTAP;
        if (!lvti.head_h) lvti.head_h = lvc_infohead_h(&lvti.head);
        out->max_v = lvti.head_h, out->extra = &lvti.head;
        break;
    case LVTI_R_SPIN:
        out->kind = LVC_GAP, out->max_v = 80, out->flags = LVC_F_SPIN;
        break;
    case LVTI_R_GAP:
        out->kind = LVC_GAP, out->max_v = 72;
        break;
    case LVTI_R_TEXT: {
        int idx = lvti.row_idx[i], val = 0;
        if (idx == 0)
            val |= LVC_TXT_FIRST;
        else if (!lvti.cont[idx])
            val |= LVC_TXT_PARA;
        if (idx == lvti.nchunks - 1 && !lvti.src[0]) val |= LVC_TXT_LAST;
        out->kind = LVC_TEXT, out->tail = LVC_TXT_BODY, out->flags = LVC_F_CARD | LVC_F_NOTAP;
        out->val = val;
        out->sub = lvti.chunks[idx];
        break;
    }
    case LVTI_R_SRC:
        out->kind = LVC_TEXT, out->tail = LVC_TXT_FOOT, out->flags = LVC_F_CARD | LVC_F_NOTAP;
        out->title = lvti.src_line;
        break;
    case LVTI_R_NOTE:
        out->kind = LVC_NOTE, out->flags = LVC_F_CENTER;
        out->title = TR(lvti.err_wifi ? "Connect to Wi-Fi first" : "No info available");
        break;
    }
}

static void lvti_act(int what, int arg) {
    if (lvp_act(what, arg)) return;
    if (what == LVU_BACK || what == LVC_BACK || what == LVC_BACK_POP)
        lvh_back();
    else if (what == LVC_RIGHT) {
        if (!lvh_player()) m1_open_now_playing();
    }
}

static int lvti_work(void) {
    unsigned now = time_now_ms();
    const unsigned *bar;
    if (lvp_on()) return lvp_work();
    if ((bar = lvc_bar_px()) != (const unsigned *)0)
        lvh_bar_px_gen(bar, lvc_bar_gen());
    else
        lvh_bar(0);
    if ((int)(now - lvti.next) < 0) return 0;
    lvti.next = now + 250u;
    if (!lvti.cov_ok && lvti_cover_gen() != lvti.cgen) {
        lvti.cgen = lvti_cover_gen();
        lvti_decode_cover();
        lvti.m.photo = lvti.cov_ok ? lvti.blur_px : (const unsigned *)0;
        ++lvti.m.rev;
        lvc_reload(&lvti.m, lvc_off(), 0);
        return 1;
    }
    if (lvti_gen() != lvti.gen || (lvti.again && (lvti.again = sba_fetch_bio(lvti.id) == SBA_QFULL) == 0)) {
        lvti.gen = lvti_gen();
        lvti_rebuild();
        lvc_reload(&lvti.m, lvc_off(), 0);
        return 1;
    }
    return 0;
}

static void lvti_suspend(void) { lvti.off = lvc_off(); }
static void lvti_wake(void) {
    lvc_extra_init();
    lvc_give(&lvti.m, lvti.off);
}
static void lvti_end(void) {
    lvp_drop();
    free(lvti.buf);
    free(lvti.cover_px);
    free(lvti.blur_px);
    memset(&lvti, 0, sizeof lvti);
}

static int lvti_begin(void *win) {
    int kind;
    memset(&lvti, 0, sizeof lvti);
    lvti.win = win;
    lvti.is_album = lvti_want.is_album, lvti.nd = lvti_want.nd;
    td_str_copy(lvti.id, sizeof lvti.id, lvti_want.id);
    td_str_copy(lvti.title, sizeof lvti.title, lvti_want.title);
    td_str_copy(lvti.sub, sizeof lvti.sub, lvti_want.sub);
    td_str_copy(lvti.cover_uuid, sizeof lvti.cover_uuid, lvti_want.cover);
    if (!lvti.nd && !lvti.is_album && !lvti.cover_uuid[0])
        tda_artist_picture(lvti.id, lvti.cover_uuid, sizeof lvti.cover_uuid);
    lvc_extra_init();
    lvti_decode_cover();
    lvti.head.cover = lvti.cover_px;
    lvti.head.title = lvti.title[0] ? lvti.title : TR("Unknown");
    lvti.head.sub = lvti.is_album ? lvti.sub : "";
    lvti.head.is_album = lvti.is_album;
    if (lvti.nd) {
        char head[8];
        int st = sba_state(SBA_K_BIO, lvti.id, (int *)0);
        if (!sba_bio(lvti.id, head, sizeof head) && st != SBA_ST_LOAD && st != SBA_ST_OK)
            lvti.again = sba_fetch_bio(lvti.id) == SBA_QFULL;
    } else {
        kind = lvti.is_album ? TD_K_ALBUM_REVIEW : TD_K_ARTIST_BIO;
        tda_reopen(kind, lvti.id);
        if (tda_state(kind, lvti.id, (int *)0) == TD_ST_NONE) {
            if (lvti.is_album)
                tda_fetch_album_review(lvti.id);
            else
                tda_fetch_artist_bio(lvti.id);
        }
    }
    lvti.gen = lvti_gen();
    lvti.cgen = lvti_cover_gen();
    lvti.next = time_now_ms() + 250u;
    lvti.nav[0] = (lvu_nav){7, 44, LVC_BACK, "ah_nav_back", "ah_nav_back_down"};
    lvti.nav[1] = (lvu_nav){260, 60, LVC_RIGHT, "ah_nav_play", "ah_nav_play_down"};
    lvti.m.title = lvti.title[0] ? lvti.title : TR(lvti.is_album ? "Album Info" : "Artist Info");
    lvti.m.title_at = 110;
    lvti.m.nav = lvti.nav, lvti.m.nnav = 2, lvti.m.title_end = 260;
    lvti.m.right_kind = 1;
    lvti.m.item = lvti_item;
    lvti_rebuild();
    lvc_give(&lvti.m, 0);
    return 0;
}

static void lvti_front(void) { lvp_front(); }

static const lvh_page lvti_page = {
    .name = "tidal_info",
    .view = &lvc_view,
    .begin = lvti_begin,
    .act = lvti_act,
    .work = lvti_work,
    .front = lvti_front,
    .end = lvti_end,
    .dark = lvp_dark,
    .suspend = lvti_suspend,
    .wake = lvti_wake,
    .data = &lvti, /* Info of another item opens over this one */
    .size = sizeof lvti,
    .player = 1,
};

int lvtd_info_open(int is_album, const char *id, const char *title, const char *sub, const char *cover_uuid) {
    if (!id || !id[0]) return -1;
    lvti_want.is_album = is_album != 0, lvti_want.nd = 0;
    td_str_copy(lvti_want.id, sizeof lvti_want.id, id);
    td_str_copy(lvti_want.title, sizeof lvti_want.title, title ? title : "");
    td_str_copy(lvti_want.sub, sizeof lvti_want.sub, sub ? sub : "");
    td_str_copy(lvti_want.cover, sizeof lvti_want.cover, cover_uuid ? cover_uuid : "");
    return lvh_open(&lvti_page);
}

int lvtd_info_open_nd(const char *artist_id, const char *name, const char *cover) {
    if (!artist_id || !artist_id[0]) return -1;
    memset(&lvti_want, 0, sizeof lvti_want);
    lvti_want.nd = 1;
    td_str_copy(lvti_want.id, sizeof lvti_want.id, artist_id);
    td_str_copy(lvti_want.title, sizeof lvti_want.title, name);
    td_str_copy(lvti_want.cover, sizeof lvti_want.cover, cover);
    return lvh_open(&lvti_page);
}

int lvtd_pl_pick(const char *ids, const char *name) { return ls_pl_pick(&lib_td, ids, name); }
