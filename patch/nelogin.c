/* NetEase Cloud Music sign-in and account page (docs/modules/netease.md, "Sign-in"): a white rounded QR card whose 37 x 37 modules the payload paints
 * in ne_qr_code's EVT_AFTER_PAINT, a 250 ms timer that drives the QR key/poll/verify/import/logout worker results and states IDLE, KEY_LOADING, SHOW_QR,
 * SCANNED, EXPIRED, VERIFYING, BLOCKED, ERROR and LOGGED_IN_VIEW. Only the UI timer touches widgets; every request is made by patch/neapi.c. */
#include "offsets.inc"
#include "stock.h"
#include "common.h"
#include "home.h"
#include "i18n.h"
#include "neapi.h"
#include "necode.h"
#include "nelogin.h"
#include "nedl.h"
#include "neplay.h"

#define NL_TICK_MS 250
#define NL_POLL_MS 2000
#define NL_QR_TIMEOUT_MS 180000

static struct {
    void *win;
    void *card, *qr_code, *status, *nick_w, *vip_w, *retry, *import, *logout;
    unsigned timer, timer_ms, gen;
    int state, waiting_kind;
    const char *status_key;
    unsigned qr_start, next_poll;
    int qr_ok, logout_pending;
    unsigned char qr_bits[NEQR_BYTES];
    char unikey[64], nick[96], uid[NE_ID];
    int vip;
} nl __attribute__((section(".scratch")));

int nelogin_state(void) { return nl.state; }

static void nl_show_view(void *w, int on) {
    if (w) widget_set_visible(w, on, 0);
}

static void nl_show_btn(void *w, int on) {
    if (!w) return;
    widget_set_visible(w, on, 0);
    widget_set_sensitive(w, on);
}

static const char *nl_guard_key(int code) {
    if (code == NE_NOWIFI) return "No Wi-Fi";
    if (code == NE_NOCLOCK) return "Set the date first";
    if (code == NE_NOCERT) return "Certificates missing";
    if (code == NE_BLOCKED) return "NetEase requested verification. Import a cookie file.";
    if (code == NE_AUTH) return "Could not sign in";
    return "Could not sign in";
}

static void nl_update(void) {
    if (!nl.win) return;
    int logged = nl.state == NL_LOGGED_IN_VIEW;
    int qr_visible = nl.state == NL_SHOW_QR || nl.state == NL_SCANNED || nl.state == NL_EXPIRED;
    int code_visible = nl.state == NL_SHOW_QR || nl.state == NL_SCANNED;
    nl_show_view(nl.card, qr_visible);
    nl_show_view(nl.qr_code, code_visible);
    if (logged) {
        int err = nl.status_key != 0;
        nl_show_view(nl.status, err);
        nl_show_view(nl.nick_w, !err);
        nl_show_view(nl.vip_w, !err);
        if (err && nl.status) widget_set_tr_text(nl.status, nl.status_key);
        if (nl.nick_w) widget_set_text_utf8(nl.nick_w, nl.nick[0] ? nl.nick : TR("Account"));
        if (nl.vip_w) widget_set_tr_text(nl.vip_w, nl.vip ? "VIP member" : "Standard");
    } else {
        nl_show_view(nl.nick_w, 0);
        nl_show_view(nl.vip_w, 0);
        nl_show_view(nl.status, 1);
        const char *key = nl.status_key;
        if (!key) {
            if (nl.state == NL_KEY_LOADING)
                key = "Loading…";
            else if (nl.state == NL_SHOW_QR || nl.state == NL_IDLE)
                key = "Scan with NetEase Cloud Music";
            else if (nl.state == NL_SCANNED)
                key = "Scanned, confirm on phone";
            else if (nl.state == NL_EXPIRED)
                key = "QR code expired";
            else if (nl.state == NL_VERIFYING)
                key = "Verifying…";
            else if (nl.state == NL_BLOCKED)
                key = "NetEase requested verification. Import a cookie file.";
            else
                key = "Could not sign in";
        }
        if (nl.status) widget_set_tr_text(nl.status, key);
    }
    int busy = nl.state == NL_KEY_LOADING || nl.state == NL_VERIFYING || nl.logout_pending;
    nl_show_btn(nl.retry, !busy);
    nl_show_btn(nl.import, !busy);
    nl_show_btn(nl.logout, logged && !busy);
    if (nl.retry) widget_set_tr_text(nl.retry, logged ? "Scan Again" : "Refresh QR Code");
    if (nl.qr_code && nl.qr_ok) widget_invalidate_force(nl.qr_code, (void *)0);
}

static int nl_fail(int code) {
    nl.waiting_kind = 0;
    nl.state = (code == NE_BLOCKED) ? NL_BLOCKED : NL_ERROR;
    nl.status_key = nl_guard_key(code);
    nl_update();
    return RET_OK;
}

static void nl_verify(void) {
    int r = ne_api_verify(nl.gen);
    if (r == NE_OK) {
        nl.waiting_kind = NE_KIND_VERIFY;
        nl.state = NL_VERIFYING;
        nl.status_key = 0;
        nl_update();
    } else {
        nl_fail(r);
    }
}

static void nl_drop_wait(void) {
    if (nl.waiting_kind == NE_KIND_LOGOUT) return;
    if (nl.waiting_kind && nl.gen) ne_api_drop(nl.waiting_kind, nl.gen);
    nl.waiting_kind = 0;
}

static void nl_start_key(void) {
    if (nl.logout_pending) return;
    nl_drop_wait();
    nl.gen++;
    nl.status_key = 0;
    nl.qr_ok = 0;
    nl.qr_start = nl.next_poll = 0;
    nl.unikey[0] = 0;
    nl.state = NL_KEY_LOADING;
    nl_update();
    int g = ne_api_guard();
    if (g != NE_OK) {
        nl_fail(g);
        return;
    }
    int r = ne_api_key(nl.gen);
    if (r != NE_OK) {
        nl_fail(r);
        return;
    }
    nl.waiting_kind = NE_KIND_KEY;
    nl_update();
}

static void nl_start_import(void) {
    if (!nl.win || nl.logout_pending) return;
    nl_drop_wait();
    nl.gen++;
    nl.status_key = 0;
    nl.state = NL_VERIFYING;
    nl_update();
    int r = ne_api_import(nl.gen);
    if (r != NE_OK) {
        nl.state = NL_ERROR;
        nl.status_key = r == NE_ERR ? "Import failed" : nl_guard_key(r);
        nl_update();
        return;
    }
    nl.waiting_kind = NE_KIND_IMPORT;
}

static void nl_start_logout(void) {
    if (!nl.win || nl.logout_pending) return;
    nl_drop_wait();
    nl.gen++;
    nl.status_key = 0;
    int r = ne_api_logout(nl.gen);
    if (r != NE_OK) {
        nl_fail(r);
        return;
    }
    nl.waiting_kind = NE_KIND_LOGOUT;
    nl.logout_pending = 1;
    nl.status_key = "Loading…";
    nl_update();
}

static int nl_on_retry(void *ctx, void *e) {
    (void)ctx;
    (void)e;
    if (!nl.win) return RET_OK;
    nl_start_key();
    return RET_OK;
}

static int nl_on_import(void *ctx, void *e) {
    (void)ctx;
    (void)e;
    nl_start_import();
    return RET_OK;
}

static int nl_on_logout(void *ctx, void *e) {
    (void)ctx;
    (void)e;
    if (!nl.win) return RET_OK;
    if (!pod_confirm(TR("Sign out of NetEase Cloud Music?"))) return RET_OK;
    if (ne_playing_ours()) stop_player();
    ne_play_stop();
    ne_dl_clear();
    nl_start_logout();
    return RET_OK;
}

static void nl_handle(ne_result_t *r) {
    if (!nl.win || r->gen != nl.gen || r->kind != nl.waiting_kind) return;
    nl.waiting_kind = 0;
    if (r->kind == NE_KIND_KEY) {
        if (r->code != NE_OK) {
            nl_fail(r->code);
            return;
        }
        char text[160];
        snprintf(text, sizeof text, "https://music.163.com/login?codekey=%s", r->unikey);
        if (neqr_make(text, nl.qr_bits) != NEQR_SIDE) {
            nl_fail(NE_ERR);
            return;
        }
        nl.qr_ok = 1;
        unsigned i = 0;
        while (r->unikey[i] && i + 1 < sizeof nl.unikey) nl.unikey[i] = r->unikey[i], ++i;
        nl.unikey[i] = 0;
        unsigned now = time_now_ms();
        nl.qr_start = now;
        nl.next_poll = now + NL_POLL_MS;
        nl.state = NL_SHOW_QR;
        nl.status_key = 0;
        nl_update();
        return;
    }
    if (r->kind == NE_KIND_POLL) {
        if (r->code == NE_BLOCKED) {
            nl_fail(NE_BLOCKED);
            return;
        }
        if (r->code != NE_OK) {
            nl_fail(r->code);
            return;
        }
        if (r->login_code == 803) {
            nl.state = NL_VERIFYING;
            nl.status_key = 0;
            nl_update();
            nl_verify();
        } else if (r->login_code == 801) {
            nl.state = NL_SHOW_QR;
            nl.status_key = 0;
            nl.next_poll = time_now_ms() + NL_POLL_MS;
            nl_update();
        } else if (r->login_code == 802) {
            nl.state = NL_SCANNED;
            nl.status_key = 0;
            nl.next_poll = time_now_ms() + NL_POLL_MS;
            nl_update();
        } else if (r->login_code == 800) {
            nl.state = NL_EXPIRED;
            nl.status_key = 0;
            nl.qr_ok = 0;
            nl_update();
        } else {
            nl_fail(r->login_code == -462 || r->login_code == 8821 || r->login_code == 8810 ? NE_BLOCKED : NE_ERR);
        }
        return;
    }
    if (r->kind == NE_KIND_VERIFY) {
        if (r->code == NE_OK) {
            navigator_back();
        } else if (ne_api_logged_in()) {
            nl.state = NL_LOGGED_IN_VIEW;
            nl.status_key = nl_guard_key(r->code);
            nl_update();
        } else {
            nl_fail(r->code);
        }
        return;
    }
    if (r->kind == NE_KIND_IMPORT) {
        if (r->code == NE_OK) {
            navigator_back();
        } else {
            nl.waiting_kind = 0;
            nl.state = r->code == NE_BLOCKED ? NL_BLOCKED : NL_ERROR;
            nl.status_key = r->code == NE_BLOCKED ? nl_guard_key(r->code) : "Import failed";
            nl_update();
        }
        return;
    }
    if (r->kind == NE_KIND_ACCOUNT || r->kind == NE_KIND_ACCOUNT_LOGIN) {
        if (r->code == NE_OK) {
            unsigned i = 0;
            while (r->nick[i] && i + 1 < sizeof nl.nick) nl.nick[i] = r->nick[i], ++i;
            nl.nick[i] = 0;
            for (i = 0; r->uid[i] && i + 1 < sizeof nl.uid; ++i) nl.uid[i] = r->uid[i];
            nl.uid[i] = 0;
            nl.vip = r->vip;
            nl.status_key = 0;
            nl_update();
        } else if (nl.state == NL_LOGGED_IN_VIEW) {
            nl.status_key = nl_guard_key(r->code);
            nl_update();
        }
        return;
    }
    if (r->kind == NE_KIND_LOGOUT) {
        nl.logout_pending = 0;
        if (r->code != NE_OK) {
            nl.status_key = nl_guard_key(r->code);
            nl_update();
            return;
        }
        nl.nick[0] = 0;
        nl.vip = 0;
        ne_dl_clear();
        navigator_back();
        return;
    }
}

static int nl_on_paint(void *ctx, void *e) {
    (void)ctx;
    void *canvas = e ? *(void **)((char *)e + EVENT_PAINT_CANVAS) : (void *)0;
    if (!canvas || !nl.win || !nl.qr_ok) return RET_OK;
    canvas_set_fill_color(canvas, 0xffffffffu);
    canvas_fill_rect(canvas, 0, 0, NEQR_VIEW, NEQR_VIEW);
    canvas_set_fill_color(canvas, 0xff000000u);
    for (int y = 0; y < NEQR_SIDE; ++y) {
        for (int x = 0; x < NEQR_SIDE;) {
            int i = y * NEQR_SIDE + x, n = 0;
            while (x + n < NEQR_SIDE && (nl.qr_bits[(i + n) >> 3] >> (7 - ((i + n) & 7)) & 1)) ++n;
            if (n)
                canvas_fill_rect(canvas, (NEQR_QUIET + x) * NEQR_PX, (NEQR_QUIET + y) * NEQR_PX, n * NEQR_PX, NEQR_PX);
            x += n ? n : 1;
        }
    }
    return RET_OK;
}

static int nl_tick(const void *timer);

static unsigned nl_want_ms(void) { return m1_screen_lit() ? NL_TICK_MS : POD_DARK_MS; }

static void nl_retime(unsigned want) {
    if (nl.timer && nl.timer_ms != want && timer_modify(nl.timer, want) == RET_OK) nl.timer_ms = want;
}

static int nl_arm(void) {
    if (!nl.win) return 0;
    if (!nl.timer) {
        nl.timer_ms = nl_want_ms();
        nl.timer = timer_add(nl_tick, (void *)0, nl.timer_ms);
    }
    return nl.timer != 0;
}

static int nl_tick(const void *timer) {
    (void)timer;
    if (!nl.win) return RET_OK;
    if (!m1_screen_lit()) {
        nl_retime(POD_DARK_MS);
        return RET_REPEAT;
    }
    nl_retime(NL_TICK_MS);
    if (nl.waiting_kind) {
        ne_result_t r;
        while (nl.waiting_kind && ne_api_take_match(nl.waiting_kind, nl.gen, &r)) {
            nl_handle(&r);
            ne_result_free(&r);
            if (!nl.win) return RET_OK;
        }
    }
    if (!nl.win) return RET_OK;
    unsigned now = time_now_ms();
    if ((nl.state == NL_SHOW_QR || nl.state == NL_SCANNED) && nl.qr_start &&
        (unsigned)(now - nl.qr_start) >= NL_QR_TIMEOUT_MS) {
        nl_drop_wait();
        ne_api_login_invalidate();
        nl.gen++;
        nl.state = NL_EXPIRED;
        nl.qr_ok = 0;
        nl.status_key = 0;
        nl_update();
        return RET_REPEAT;
    }
    if ((nl.state == NL_SHOW_QR || nl.state == NL_SCANNED) && !nl.waiting_kind && nl.qr_ok && now >= nl.next_poll) {
        int r = ne_api_poll_qr(nl.unikey, nl.gen);
        if (r == NE_OK) {
            nl.waiting_kind = NE_KIND_POLL;
            nl.next_poll = now + NL_POLL_MS;
        } else {
            nl_fail(r);
        }
    }
    return RET_REPEAT;
}

static int nl_on_fg(void *ctx, void *e) {
    (void)ctx;
    (void)e;
    if (!nl.win) return RET_OK;
    nl_arm();
    nl_update();
    return RET_OK;
}

static int nl_on_bg(void *ctx, void *e) {
    (void)ctx;
    (void)e;
    if (!nl.win) return RET_OK;
    m1_timer_stop(&nl.timer);
    nl.timer_ms = 0;
    return RET_OK;
}

static int nl_on_destroy(void *ctx, void *e) {
    (void)e;
    if (ctx != nl.win) return RET_OK;
    /* A confirmed logout must still clear the session even if its page is closed while the request
     * runs; other pending requests are safe to cancel with the page. */
    if (nl.waiting_kind != NE_KIND_LOGOUT) nl_drop_wait();
    m1_timer_stop(&nl.timer);
    memset(&nl, 0, sizeof nl);
    return RET_OK;
}

static void nl_fetch_account(void) {
    int g = ne_api_guard();
    if (g != NE_OK) {
        nl.state = NL_ERROR;
        nl.status_key = nl_guard_key(g);
        nl_update();
        return;
    }
    nl.gen++;
    int r = ne_api_account_login(nl.gen);
    if (r == NE_OK) {
        nl.waiting_kind = NE_KIND_ACCOUNT_LOGIN;
    } else {
        nl.state = NL_ERROR;
        nl.status_key = nl_guard_key(r);
        nl_update();
    }
}

int nelogin_open(void) {
    if (nl.win) {
        m1_restack_window("m1plus_nelogin");
        return 0;
    }
    if (m1_restack_window("m1plus_nelogin")) return 0;
    memset(&nl, 0, sizeof nl);
    nl.state = NL_IDLE;
    nl.win = window_open("m1plus_nelogin");
    if (!nl.win) {
        memset(&nl, 0, sizeof nl);
        return -1;
    }
    widget_on(nl.win, EVT_DESTROY, nl_on_destroy, nl.win);
    widget_on(nl.win, EVT_WINDOW_TO_FG, nl_on_fg, (void *)0);
    widget_on(nl.win, EVT_WINDOW_TO_BG, nl_on_bg, (void *)0);
    m1_bind(nl.win, "btn_return", m1_on_back, (void *)0);
    m1_bind(nl.win, "btn_backtoplayer", m1_on_player, (void *)0);
    nl.card = widget_lookup(nl.win, "ne_qr_card", 1);
    nl.qr_code = widget_lookup(nl.win, "ne_qr_code", 1);
    nl.status = widget_lookup(nl.win, "ne_login_status", 1);
    nl.nick_w = widget_lookup(nl.win, "ne_login_nick", 1);
    nl.vip_w = widget_lookup(nl.win, "ne_login_vip", 1);
    nl.retry = m1_bind(nl.win, "ne_login_retry", nl_on_retry, (void *)0);
    nl.import = m1_bind(nl.win, "ne_login_import", nl_on_import, (void *)0);
    nl.logout = m1_bind(nl.win, "ne_login_logout", nl_on_logout, (void *)0);
    if (!nl.card || !nl.qr_code || !nl.status || !nl.nick_w || !nl.vip_w || !nl.retry || !nl.import || !nl.logout ||
        !widget_on(nl.qr_code, EVT_AFTER_PAINT, nl_on_paint, (void *)0)) {
        memset(&nl, 0, sizeof nl);
        navigator_back();
        return -1;
    }
    if (nl.status) label_set_line_wrap(nl.status, 1);
    if (!nl_arm()) {
        memset(&nl, 0, sizeof nl);
        navigator_back();
        return -1;
    }
    if (ne_api_logged_in()) {
        nl.state = NL_LOGGED_IN_VIEW;
        nl.status_key = 0;
        nl_update();
        nl_fetch_account();
    } else {
        nl_start_key();
    }
    return 0;
}
