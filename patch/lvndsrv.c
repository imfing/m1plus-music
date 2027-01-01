/* LVGL Subsonic Server & Sign-In suite (docs/modules/subsonic.md, docs/modules/lvgl.md):
 *   On lvc_view + lvkb:
 *     lvndsrv_open()   - Settings page (URL / Username / Password rows tapping into Sign In, Autoplay, the audio cache,
 *                        Sync Now with live spinner/status, Sign Out red row with confirm -> sba_conf_clear)
 *     lvndlogin_open() - Sign In page (3 LVC_FIELD rows: URL with LVK_NOMASK, Username, Password with
 *                        LVC_F_PASS eye toggle + embedded lvkb Next -> Next -> Sign In; validates with
 *                        sba_conf_check, pings via sba_ping_try with live LVC_TAIL_SPINNER "Connecting..."
 *                        row, saves & starts sba_sync on success)
 *
 * Preserves 100% of patch/ndserver.c's validation, trial ping tracking (sba_trial_id / sba_trial_state),
 * password-keep semantics, error messages, sign-out cleanup, and secret wiping. */
#include "offsets.inc"
#include "stock.h"
#include "common.h"
#include "home.h"
#include "i18n.h"
#include "keyboard.h"
#include "sbapi.h"
#include "sbsrc.h"
#include "sbauto.h"
#include "sbcache.h"
#include "entries.h"
#include "lvhost.h"
#include "lvndsrv.h"

#define LVNS_SRV_TICK_MS 500
#define LVNS_FORCE_TICKS 8
#define LVNS_PING_TICK_MS 250
#define LVNS_WAIT 160 /* 40 s trial ping timeout */
#define LVNS_MAX KB_PASS_MAX
#define LVNS_SCHEME "http://"
#define LVNS_ITEMS_MAX 12
_Static_assert(AC_SIZES <= LVNS_ITEMS_MAX, "a row a size");

enum { LVNS_VIEW_SERVER = 0, LVNS_VIEW_LOGIN, LVNS_VIEW_SIZE };

enum {
    LVNS_IT_URL = 0,
    LVNS_IT_USER,
    LVNS_IT_PASS,
    LVNS_IT_GAP,
    LVNS_IT_HEAD,
    LVNS_IT_AUTOPLAY,
    LVNS_IT_CSIZE,
    LVNS_IT_CACHE,
    LVNS_IT_SYNC,
    LVNS_IT_OUT,
    LVNS_IT_F_URL,
    LVNS_IT_F_USER,
    LVNS_IT_F_PASS,
    LVNS_IT_BUSY,
    LVNS_IT_ERR,
    LVNS_IT_SIZE0 /* and AC_SIZES - 1 more */
};

typedef struct {
    unsigned char tag;
} lvns_row;

static struct {
    void *win;
    lvc_model m;
    lvk_cfg kb;
    int view;
    int standalone; /* 1: opened directly via lvndlogin_open(), 0: Server page with Sign In pushed */
    int want_login; /* next begin() starts directly on Sign In */
    int srv_off, off;
    lvns_row rows[LVNS_ITEMS_MAX];
    int nrows;
    /* Server view polling */
    unsigned gen, srv_ticks, next_tick;
    int modal;
    char sync_text[64];
    int cached, pruning, cache_old; /* cache_old: the folder is to be read, all its files: not at every rebuild */
    unsigned cgen; /* sbc_gen */
    char cache_sub[80], size_sub[AC_SIZES][AC_SIZE_TEXT];
    /* Login view state */
    char text[3][LVNS_MAX + 1];
    char snap[3][LVNS_MAX + 1];
    int focus, shown, saved_pw, touched;
    int connecting, wait_ticks;
    unsigned rid;
    int kb_sync;
    char err[128];
} lvns_s __attribute__((section(".scratch")));

static void lvns_add_row(unsigned char tag) {
    if (lvns_s.nrows < LVNS_ITEMS_MAX) lvns_s.rows[lvns_s.nrows++].tag = tag;
}

static int lvns_prefix(const char *s, const char *p) {
    while (*p)
        if (*s++ != *p++) return 0;
    return 1;
}

static int lvns_url_ok(const char *u) {
    int i = lvns_prefix(u, "https://") ? 8 : lvns_prefix(u, "http://") ? 7 : 0;
    if (!i || !u[i] || u[i] == '/' || u[i] == ':') return 0;
    for (; u[i]; ++i)
        if ((unsigned char)u[i] <= ' ' || u[i] == 127 || u[i] == '?' || u[i] == '#' || u[i] == '|') return 0;
    return 1;
}

static int lvns_field_ok(int f) {
    const char *t = lvns_s.text[f];
    int i;
    if (f == 0) return lvns_url_ok(t);
    if (!t[0]) return f == 2 && lvns_s.saved_pw && !lvns_s.touched;
    if (f == 1)
        for (i = 0; t[i]; ++i)
            if (t[i] == '|') return 0;
    return 1;
}

static int lvns_all_ok(void) { return lvns_field_ok(0) && lvns_field_ok(1) && lvns_field_ok(2); }

static int lvns_can_go(void) {
    return !lvns_s.connecting && (lvns_all_ok() || (lvns_s.focus < 2 && lvns_field_ok(lvns_s.focus)));
}

static const char *lvns_go_word(void) { return lvns_all_ok() ? TR("Sign In") : TR("Next"); }

static const char *lvns_message(int code, const char *bad) {
    switch (code) {
    case SBA_PARSE:
        return bad ? bad : TR("Can't connect to the server");
    case SBA_AUTH:
        return TR("Incorrect username or password");
    case SBA_NOWIFI:
        return TR("Connect to Wi-Fi first");
    case SBA_NOCLOCK:
        return TR("Set the date and time first");
    case SBA_CERT:
    case SBA_NOCERT:
        return TR("Server certificate not trusted");
    case SBA_STORAGE:
        return TR("Could not save settings");
    default:
        return TR("Can't connect to the server");
    }
}

static void lvns_wipe_login(void) {
    memset(lvns_s.text, 0, sizeof lvns_s.text);
    memset(lvns_s.snap, 0, sizeof lvns_s.snap);
    lvns_s.connecting = 0;
    lvns_s.err[0] = 0;
    lvkb_set_text("");
}

static int lvns_snap_same(void) {
    const char *a = &lvns_s.snap[0][0], *b = &lvns_s.text[0][0];
    unsigned i;
    for (i = 0; i < sizeof lvns_s.snap; ++i)
        if (a[i] != b[i]) return 0;
    return 1;
}

static void lvns_setup_kb(int reinit) {
    const char *hint = lvns_s.focus == 0                    ? TR("URL")
                       : lvns_s.focus == 1                  ? TR("Username")
                       : lvns_s.saved_pw && !lvns_s.touched ? TR("Leave empty to keep")
                                                            : TR("Password");
    unsigned flags = lvns_s.focus == 0   ? (KB_PASSWORD | LVK_NOMASK)
                     : lvns_s.focus == 1 ? KB_LITERAL
                                         : (KB_PASSWORD | (lvns_s.shown ? LVK_NOMASK : 0));
    lvkb_config(&lvns_s.kb, hint, lvns_go_word(), LVNS_MAX, flags);
    if (lvns_s.focus == 0) lvns_s.kb.clear_val = LVNS_SCHEME;
    lvns_s.kb.go_off = !lvns_can_go();
    if (reinit) {
        lvkb_init(&lvns_s.kb);
        lvkb_set_text(lvns_s.text[lvns_s.focus]);
    }
}

static void lvns_item(int i, lvc_item *out) {
    if (i < 0 || i >= lvns_s.nrows) return;
    if (lvns_s.rows[i].tag >= LVNS_IT_SIZE0) {
        int k = lvns_s.rows[i].tag - LVNS_IT_SIZE0;
        out->kind = LVC_ROW;
        out->title = ac_size_text(k, lvns_s.size_sub[k]);
        out->tail = LVC_TAIL_CHECK;
        out->val = ac_size_get(sbc_cache()) == k;
        return;
    }
    switch (lvns_s.rows[i].tag) {
    case LVNS_IT_URL:
        out->kind = LVC_ROW;
        out->title = TR("URL");
        out->value = sba_host();
        out->tail = LVC_TAIL_VALUE;
        break;

    case LVNS_IT_USER:
        out->kind = LVC_ROW;
        out->title = TR("Username");
        out->value = sba_user();
        out->tail = LVC_TAIL_VALUE;
        break;

    case LVNS_IT_PASS:
        out->kind = LVC_ROW;
        out->title = TR("Password");
        out->value = sba_password_saved() ? "\xe2\x80\xa2\xe2\x80\xa2\xe2\x80\xa2\xe2\x80\xa2" : "";
        out->tail = LVC_TAIL_VALUE;
        break;

    case LVNS_IT_GAP:
        out->kind = LVC_GAP;
        break;

    case LVNS_IT_HEAD:
        out->kind = LVC_HDR;
        out->title = TR("Playback");
        break;

    case LVNS_IT_AUTOPLAY:
        out->kind = LVC_ROW;
        out->title = TR("Autoplay");
        out->sub = TR("Similar songs after the queue");
        out->tail = LVC_TAIL_SWITCH;
        out->val = sb_autoplay_get();
        break;

    case LVNS_IT_CSIZE: {
        int k = ac_size_get(sbc_cache());
        out->kind = LVC_ROW;
        out->title = TR("Audio Cache Size");
        out->sub = ac_size_text(k, lvns_s.size_sub[k]);
        out->tail = LVC_TAIL_CHEVRON;
        break;
    }

    case LVNS_IT_CACHE:
        out->kind = LVC_ROW;
        out->title = TR("Clear Audio Cache");
        out->sub = lvns_s.cache_sub;
        if (!lvns_s.cached) out->flags = LVC_F_DIM;
        break;

    case LVNS_IT_SYNC: {
        int busy = sba_configured() && sba_state(SBA_K_SYNC, "", (int *)0) == SBA_ST_LOAD;
        out->kind = LVC_ROW;
        out->title = TR("Sync Now");
        if (busy) {
            out->sub = TR("Syncing…");
            out->tail = LVC_TAIL_SPINNER;
            out->flags = LVC_F_DIM;
        } else {
            out->value = lvns_s.sync_text;
            out->tail = LVC_TAIL_INFO;
        }
        break;
    }

    case LVNS_IT_OUT:
        out->kind = LVC_ROW;
        out->title = TR("Sign Out");
        out->flags = LVC_F_RED;
        out->tail = LVC_TAIL_NONE;
        break;

    case LVNS_IT_F_URL:
        out->kind = LVC_FIELD;
        out->title = "";
        out->sub = TR("URL");
        out->value = strcmp(lvns_s.text[0], LVNS_SCHEME) == 0 ? "" : lvns_s.text[0];
        out->flags = lvns_s.focus == 0 ? LVC_F_ACTIVE : 0;
        break;

    case LVNS_IT_F_USER:
        out->kind = LVC_FIELD;
        out->title = "";
        out->sub = TR("Username");
        out->value = lvns_s.text[1];
        out->flags = lvns_s.focus == 1 ? LVC_F_ACTIVE : 0;
        break;

    case LVNS_IT_F_PASS: {
        int kept = !lvns_s.text[2][0] && lvns_s.saved_pw && !lvns_s.touched;
        out->kind = LVC_FIELD;
        out->title = "";
        out->sub = kept ? TR("Leave empty to keep") : TR("Password");
        out->value = kept ? "\xe2\x80\xa2\xe2\x80\xa2\xe2\x80\xa2\xe2\x80\xa2" : lvns_s.text[2];
        out->flags = (lvns_s.focus == 2 ? LVC_F_ACTIVE : 0) | (lvns_s.text[2][0] ? LVC_F_PASS : 0) |
                     (lvns_s.shown ? LVC_F_PASS_SHOW : 0);
        break;
    }

    case LVNS_IT_BUSY:
        out->kind = LVC_ROW;
        out->title = TR("Connecting…");
        out->tail = LVC_TAIL_SPINNER;
        out->flags = LVC_F_NOTAP;
        break;

    case LVNS_IT_ERR:
        out->kind = LVC_NOTE;
        out->title = lvns_s.err;
        break;
    }
}

static void lvns_read_cache(void) {
    unsigned kb = 0;
    int n = 0;
    if (!lvns_s.cache_old && sbc_gen() == lvns_s.cgen && ac_pruning(sbc_cache()) == lvns_s.pruning) return;
    lvns_s.pruning = ac_pruning(sbc_cache()); /* (before the size: lvns_work reads it again when they are gone) */
    lvns_s.cgen = sbc_gen();
    lvns_s.cache_old = !ac_stats(sbc_cache(), &kb, &n);
    if (lvns_s.cache_old && lvns_s.cache_sub[0]) return;
    lvns_s.cached = n;
    ac_use_text(lvns_s.cache_sub, sizeof lvns_s.cache_sub, kb, n);
}

static void lvns_rebuild(void) {
    lvns_s.nrows = 0;
    if (lvns_s.view == LVNS_VIEW_SERVER) {
        int conf = sba_configured();
        lvns_s.sync_text[0] = 0;
        if (conf) nd_synced_line(lvns_s.sync_text, sizeof lvns_s.sync_text), lvns_read_cache();
        lvns_add_row(LVNS_IT_URL);
        lvns_add_row(LVNS_IT_USER);
        lvns_add_row(LVNS_IT_PASS);
        if (conf) {
            lvns_add_row(LVNS_IT_HEAD);
            lvns_add_row(LVNS_IT_AUTOPLAY);
            lvns_add_row(LVNS_IT_CSIZE);
            lvns_add_row(LVNS_IT_CACHE);
            lvns_add_row(LVNS_IT_GAP);
            lvns_add_row(LVNS_IT_SYNC);
            lvns_add_row(LVNS_IT_OUT);
        }
        lvns_s.m.title = TR("Settings");
        lvns_s.m.large_title = 1;
        lvns_s.m.right_kind = 1;
        lvns_s.m.can_edge_pop = 0;
        lvns_s.m.kb = (const lvk_cfg *)0;
    } else if (lvns_s.view == LVNS_VIEW_SIZE) {
        int k;
        for (k = 0; k < AC_SIZES; ++k) lvns_add_row((unsigned char)(LVNS_IT_SIZE0 + k));
        lvns_s.m.title = TR("Audio Cache Size");
        lvns_s.m.large_title = 1;
        lvns_s.m.right_kind = 1;
        lvns_s.m.can_edge_pop = 1;
        lvns_s.m.kb = (const lvk_cfg *)0;
    } else {
        lvns_add_row(LVNS_IT_F_URL);
        lvns_add_row(LVNS_IT_F_USER);
        lvns_add_row(LVNS_IT_F_PASS);
        if (lvns_s.connecting) {
            lvns_add_row(LVNS_IT_GAP);
            lvns_add_row(LVNS_IT_BUSY);
        } else if (lvns_s.err[0]) {
            lvns_add_row(LVNS_IT_ERR);
        }
        lvns_s.m.title = TR("Sign In");
        lvns_s.m.large_title = 0;
        lvns_s.m.right_kind = 0;
        lvns_s.m.can_edge_pop = !lvns_s.standalone;
        lvns_s.m.kb = &lvns_s.kb;
    }
    lvns_s.m.right_text = (const char *)0;
    lvns_s.m.count = lvns_s.nrows;
    lvns_s.m.item = lvns_item;
    ++lvns_s.m.rev;
}

static void lvns_init_login_fields(int focus) {
    memset(lvns_s.text, 0, sizeof lvns_s.text);
    memset(lvns_s.snap, 0, sizeof lvns_s.snap);
    snprintf(lvns_s.text[0], sizeof lvns_s.text[0], "%s", sba_url()[0] ? sba_url() : LVNS_SCHEME);
    snprintf(lvns_s.text[1], sizeof lvns_s.text[1], "%s", sba_user());
    lvns_s.saved_pw = sba_password_saved();
    lvns_s.touched = 0;
    lvns_s.shown = 0;
    lvns_s.connecting = 0;
    lvns_s.wait_ticks = 0;
    lvns_s.err[0] = 0;
    lvns_s.focus = focus >= 0 && focus <= 2 ? focus : 0;
}

static void lvns_push_login(int focus) {
    lvns_s.srv_off = lvc_off();
    lvns_init_login_fields(focus);
    lvns_s.view = LVNS_VIEW_LOGIN;
    lvns_setup_kb(0);
    lvns_rebuild();
    lvc_reload(&lvns_s.m, 0, +1);
    lvkb_set_text(lvns_s.text[lvns_s.focus]);
}

static void lvns_to_server(void) {
    lvns_s.view = LVNS_VIEW_SERVER;
    lvns_s.gen = sba_gen();
    lvns_s.next_tick = time_now_ms() + LVNS_SRV_TICK_MS;
    lvns_rebuild();
    lvc_reload(&lvns_s.m, lvns_s.srv_off, -1);
}

static void lvns_pop_login(void) {
    lvns_wipe_login();
    if (lvns_s.standalone)
        lvh_back();
    else
        lvns_to_server();
}

static void lvns_fail(int code, const char *bad) {
    lvns_s.connecting = 0;
    snprintf(lvns_s.err, sizeof lvns_s.err, "%s", lvns_message(code, bad));
    lvkb_set_go(lvns_go_word(), lvns_can_go());
    lvns_rebuild();
    lvc_redraw();
}

/* Save the login. The downloads that wait are ids of the server they were asked from: another address or user cancels them, as Sign Out does (also when a later part of the save fails). The hold keeps the download worker from the new login until they are cancelled. */
static int lvns_save(void) {
    char url[SBA_CONF_URL], user[SBA_CONF_USER];
    int rc, playing = sbs_playing_stream();
    snprintf(url, sizeof url, "%s", sba_url());
    snprintf(user, sizeof user, "%s", sba_user());
    sba_dl_hold();
    rc = sba_conf_url_set(lvns_s.text[0]);
    if (rc == SBA_OK) rc = sba_conf_user_set(lvns_s.text[1]);
    if (rc == SBA_OK && lvns_s.text[2][0]) rc = sba_conf_password_set(lvns_s.text[2]);
    if ((url[0] && strcmp(url, sba_url())) || (user[0] && strcmp(user, sba_user()))) {
        sbs_dl_cancel_all();
        if (playing) stop_player(); /* (the rest of its queue is the other account's) */
    }
    if (sba_dl_release() != SBA_OK)
        pod_toast(sbs_message(SBA_MEM, 0)); /* (told here: the pages after this one do not read sba_dl_failure) */
    return rc;
}

static void lvns_connect(void) {
    int rc = sba_conf_check(0, lvns_s.text[0]);
    const char *bad = TR("Enter a valid server address");
    if (rc == SBA_OK) {
        rc = sba_conf_check(1, lvns_s.text[1]);
        bad = TR("Enter a valid username");
    }
    if (rc == SBA_OK && lvns_s.text[2][0]) {
        rc = sba_conf_check(2, lvns_s.text[2]);
        bad = TR("Enter a valid password");
    }
    if (rc == SBA_OK) rc = sba_ping_try(lvns_s.text[0], lvns_s.text[1], lvns_s.text[2]);
    if (rc != SBA_OK) {
        lvns_fail(rc, bad);
        return;
    }
    lvns_s.connecting = 1;
    lvns_s.rid = sba_trial_id();
    memcpy(lvns_s.snap, lvns_s.text, sizeof lvns_s.snap);
    lvns_s.wait_ticks = 0;
    lvns_s.err[0] = 0;
    lvns_s.next_tick = time_now_ms() + LVNS_PING_TICK_MS;
    lvkb_set_go(lvns_go_word(), 0);
    lvns_rebuild();
    lvc_redraw();
}

static void lvns_sign_out(void) {
    int playing, yes;
    if (!sba_host()[0] && !sba_user()[0] && !sba_password_saved()) {
        pod_toast(TR("Add a server first"));
        return;
    }
    lvns_s.modal = 1;
    yes = pod_confirm(TR("Sign out of Subsonic? Downloaded songs stay on the card."));
    lvns_s.modal = 0;
    if (!yes) return;
    playing = sbs_playing_stream();
    if (sba_conf_clear() != SBA_OK) {
        pod_toast(TR("Could not save settings"));
        lvns_rebuild();
        lvc_redraw();
        return;
    }
    sbs_dl_cancel_all();
    if (playing) stop_player();
    lvh_back();
}

/* Action handler & lvh_page lifecycle */
static void lvns_on_kb_change(void) {
    const char *t = lvkb_text();
    char *d = lvns_s.text[lvns_s.focus];
    unsigned i;
    int same = 1;
    for (i = 0; t[i] && i < LVNS_MAX; ++i)
        if (d[i] != t[i]) same = 0;
    if (d[i]) same = 0;
    if (same) {
        lvkb_set_go(lvns_go_word(), lvns_can_go());
        return;
    }
    for (i = 0; t[i] && i < LVNS_MAX; ++i) d[i] = t[i];
    memset(d + i, 0, LVNS_MAX + 1 - i);
    if (lvns_s.focus == 2 && d[0]) lvns_s.touched = 1;
    if (lvns_s.connecting) lvns_s.connecting = 0;
    lvns_s.err[0] = 0;
    lvkb_set_go(lvns_go_word(), lvns_can_go());
    lvns_rebuild();
    lvc_redraw();
}

static void lvns_on_kb_go(void) {
    if (!lvns_can_go() || lvns_s.connecting) return;
    if (lvns_all_ok()) {
        lvns_connect();
    } else if (lvns_s.focus < 2) {
        lvns_s.focus++;
        lvns_setup_kb(1);
        lvns_rebuild();
        lvc_redraw();
    }
}

static void lvns_act(int what, int arg) {
    if (lvp_act(what, arg)) return;
    if (what == LVU_BACK || what == LVC_BACK || what == LVC_BACK_POP) {
        if (lvns_s.view == LVNS_VIEW_LOGIN)
            lvns_pop_login();
        else if (lvns_s.view == LVNS_VIEW_SIZE)
            lvns_to_server();
        else
            lvh_back();
        return;
    }
    if (what == LVC_RIGHT) {
        if (!lvh_player()) m1_open_now_playing();
        return;
    }
    if (what == LVK_CHANGE) {
        lvns_on_kb_change();
        return;
    }
    if (what == LVK_GO) {
        lvns_on_kb_go();
        return;
    }
    if (what == LVK_HIDE) return;
    if (what != LVC_TAP || lvns_s.modal) return;

    {
        int idx = arg & 0xFFF;
        int eye = (arg & LVC_EYE_BIT) != 0;
        if (idx < 0 || idx >= lvns_s.nrows) return;
        if (lvns_s.rows[idx].tag >= LVNS_IT_SIZE0) {
            if (ac_size_set(sbc_cache(), lvns_s.rows[idx].tag - LVNS_IT_SIZE0) != 0) pod_toast(TR("Failed"));
            lvc_redraw();
            return;
        }
        switch (lvns_s.rows[idx].tag) {
        case LVNS_IT_URL:
            lvns_push_login(0);
            break;
        case LVNS_IT_USER:
            lvns_push_login(1);
            break;
        case LVNS_IT_PASS:
            lvns_push_login(2);
            break;
        case LVNS_IT_AUTOPLAY:
            if (sb_autoplay_set(!sb_autoplay_get()) != 0) pod_toast(TR("Failed"));
            lvc_redraw();
            break;
        case LVNS_IT_CSIZE:
            lvns_s.srv_off = lvc_off();
            lvns_s.view = LVNS_VIEW_SIZE;
            lvns_rebuild();
            lvc_reload(&lvns_s.m, 0, +1);
            break;
        case LVNS_IT_CACHE:
            if (!lvns_s.cached) break;
            pod_toast(TR(sbc_clear() ? "Audio cache cleared" : "Failed"));
            lvns_rebuild();
            lvc_redraw();
            break;
        case LVNS_IT_SYNC:
            nd_sync_now();
            lvns_rebuild();
            lvc_redraw();
            break;
        case LVNS_IT_OUT:
            lvns_sign_out();
            break;
        case LVNS_IT_F_URL:
            if (lvns_s.focus != 0) {
                lvns_s.focus = 0;
                lvns_setup_kb(1);
                lvns_rebuild();
                lvc_redraw();
            }
            break;
        case LVNS_IT_F_USER:
            if (lvns_s.focus != 1) {
                lvns_s.focus = 1;
                lvns_setup_kb(1);
                lvns_rebuild();
                lvc_redraw();
            }
            break;
        case LVNS_IT_F_PASS:
            if (eye && lvns_s.text[2][0]) {
                lvns_s.shown = !lvns_s.shown;
                if (lvns_s.focus == 2) lvns_setup_kb(1);
                lvns_rebuild();
                lvc_redraw();
            } else if (lvns_s.focus != 2) {
                lvns_s.focus = 2;
                lvns_setup_kb(1);
                lvns_rebuild();
                lvc_redraw();
            }
            break;
        }
    }
}

static int lvns_begin(void *win) {
    int want = lvns_s.want_login;
    memset(&lvns_s, 0, sizeof lvns_s);
    lvns_s.win = win;
    lvns_s.cache_old = 1;
    lvns_s.standalone = want;
    lvns_s.view = want ? LVNS_VIEW_LOGIN : LVNS_VIEW_SERVER;
    lvns_s.gen = sba_gen();
    if (want) {
        lvns_init_login_fields(0);
        lvns_setup_kb(0);
        lvns_rebuild();
        lvns_s.kb_sync = 1;
        lvc_give(&lvns_s.m, -1);
    } else {
        lvns_s.next_tick = time_now_ms() + LVNS_SRV_TICK_MS;
        lvns_rebuild();
        lvc_give(&lvns_s.m, -1);
    }
    return 0;
}

static int lvns_work(void) {
    unsigned now;
    if (lvp_on()) return lvp_work();
    if (lvns_s.modal) return 0;
    if (lvns_s.kb_sync && lvns_s.view == LVNS_VIEW_LOGIN) {
        lvns_s.kb_sync = 0;
        lvkb_set_text(lvns_s.text[lvns_s.focus]);
        lvc_redraw();
        return 1;
    }
    now = time_now_ms();
    if (lvns_s.view == LVNS_VIEW_SERVER) {
        unsigned g;
        if ((int)(now - lvns_s.next_tick) < 0) return 0;
        lvns_s.next_tick = now + LVNS_SRV_TICK_MS;
        g = sba_gen();
        if (g != lvns_s.gen || sbc_gen() != lvns_s.cgen || ac_pruning(sbc_cache()) != lvns_s.pruning ||
            ++lvns_s.srv_ticks % LVNS_FORCE_TICKS == 0) {
            lvns_s.gen = g;
            lvns_rebuild();
            lvc_redraw();
            return 1;
        }
        return 0;
    }
    if (!lvns_s.connecting || (int)(now - lvns_s.next_tick) < 0) return 0;
    lvns_s.next_tick = now + LVNS_PING_TICK_MS;
    {
        int code = 0, st = sba_trial_state(lvns_s.rid, &code);
        if (st == SBA_ST_OK) {
            int rc;
            lvns_s.connecting = 0;
            if (!lvns_snap_same()) {
                lvkb_set_go(lvns_go_word(), lvns_can_go());
                lvns_rebuild();
                lvc_redraw();
                return 1;
            }
            rc = lvns_save();
            if (rc != SBA_OK) {
                lvns_fail(rc, (const char *)0);
                return 1;
            }
            sba_sync();
            lvns_pop_login();
            return 1;
        }
        if (st == SBA_ST_FAIL || st == SBA_ST_NONE || ++lvns_s.wait_ticks >= LVNS_WAIT) {
            lvns_fail(st == SBA_ST_FAIL && code ? code : SBA_NET, (const char *)0);
            return 1;
        }
    }
    return 0;
}

static void lvns_front(void) {
    if (lvp_front()) return;
    if (lvns_s.kb_sync && lvns_s.view == LVNS_VIEW_LOGIN) {
        lvns_s.kb_sync = 0;
        lvkb_set_text(lvns_s.text[lvns_s.focus]);
        lvc_redraw();
        return;
    }
    if (lvns_s.view != LVNS_VIEW_LOGIN) {
        lvns_s.cache_old = 1;
        lvns_rebuild();
        lvc_redraw();
    }
}

static void lvns_leave(void) {
    if (lvns_s.view == LVNS_VIEW_LOGIN) lvns_wipe_login();
}

static lvh_park_mode lvns_park(void) {
    return lvns_s.view == LVNS_VIEW_SIZE || (lvns_s.view == LVNS_VIEW_LOGIN && !lvns_s.standalone) ? LVH_PARK_INTERNAL
                                                                                                   : LVH_PARK_READY;
}

static void lvns_suspend(void) { lvns_s.off = lvc_off(); }

static void lvns_wake(void) {
    lvns_s.cache_old = 1;
    lvns_rebuild();
    lvc_give(&lvns_s.m, lvns_s.view == LVNS_VIEW_LOGIN ? 0 : lvns_s.off);
    if (lvns_s.view == LVNS_VIEW_LOGIN) lvns_s.kb_sync = 1;
}

static void lvns_end(void) {
    lvp_drop();
    memset(&lvns_s, 0, sizeof lvns_s);
}

static const lvh_page lvns_page = {
    .name = "ndserver",
    .view = &lvc_view,
    .begin = lvns_begin,
    .act = lvns_act,
    .work = lvns_work,
    .front = lvns_front,
    .leave = lvns_leave,
    .end = lvns_end,
    .dark = lvp_dark,
    .park = lvns_park,
    .suspend = lvns_suspend,
    .wake = lvns_wake,
    .player = 1,
};

int lvndsrv_open(void) {
    lvns_s.want_login = 0;
    return lvh_open(&lvns_page);
}

int lvndlogin_open(void) {
    int r;
    lvns_s.want_login = 1;
    r = lvh_open(&lvns_page);
    if (r == 0 && lvns_s.kb_sync && lvns_s.view == LVNS_VIEW_LOGIN) {
        lvns_s.kb_sync = 0;
        lvkb_set_text(lvns_s.text[lvns_s.focus]);
        lvc_redraw();
    }
    return r;
}
