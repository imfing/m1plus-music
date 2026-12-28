/* LVGL Settings / Grouped Cards stock-side controller (docs/modules/lvgl.md, docs/modules/settings.md):
 *   Renders all declarative Settings, Picker, Slider, Info, Wi-Fi Transfer, Volume, Sleep Timer,
 *   Cache, Settings Files, Scrobbling, Card Script, and Shuffle pages inside one LVGL window with
 *   an internal navigation stack (push/pop with slide animation & left-edge swipe back) and
 *   re-entrant rooted opens for Status Bar Volume / Control Center tiles.
 *   patch/lvgl/lvcard.c draws and animates the UI.
 *
 * Copyright (c) 2026 Xin. MIT licence (see LICENSE). */
#include "offsets.inc"
#include "stock.h"
#include "acts.h"
#include "i18n.h"
#include "home.h"
#include "common.h"
#include "entries.h"
#include "palette.h"
#include "pcregion.h"
#include "durations.h"
#include "xfade.h"
#include "peqout.h"
#include "scrobpage.h"
#include "artsplit.h"
#include "genresplit.h"
#include "tracklamp.h"
#include "podcasts.h"
#include "lvhost.h"
#include "lvset.h"
#include "lvpages.h"
#include "btsync.h"

#define LVSET_DEPTH 10
#define LVSET_POLL_MS 500
#define LVSET_BUFS 8 /* ring of transient formatted strings returned by item() */
#define LVSET_INFO_MAX 96 /* per-page cached pod_info_str rows (invalidated on m.rev) */

#define lightness_word (*(volatile int *)LIGHTNESS)
#define volume_word (*(volatile int *)G_VOLUME)
#define bt_volume (*(volatile int *)BT_VOLUME)
#define max_volume (*(volatile int *)MAX_VOLUME)
#define boot_volume (*(volatile int *)BOOT_VOLUME)
#define boot_volflag (*(volatile unsigned char *)BOOT_VOLFLAG)
#define balance_word (*(volatile int *)BALANCE)
#define headset_output (*(volatile int *)HEADSET_OUTPUT)

/* Accent swatch RGBs in palette picker order (Neutral .. Champagne). */
static const unsigned LVSET_SWATCH[PAL_ACCENTS] = {0x98989D, ACC_RED,    ACC_ORANGE,   ACC_GREEN,
                                                   ACC_TEAL, ACC_PURPLE, ACC_CHAMPAGNE};

typedef struct {
    int page;
    int off;
} lvset_frame;

typedef struct {
    void *win;
    lvc_model m;
    lvset_frame stack[LVSET_DEPTH];
    int sp; /* depth 1..LVSET_DEPTH; top is stack[sp - 1] */
    int open_in_progress;
    int pop_to; /* target page_index + 1 to pop down to when uncovered */
    unsigned poll_at;
    /* Wi-Fi Transfer state */
    int wt_up;
    int wt_qr_on;
    int wt_qr_ok;
    unsigned char wt_qr[QR_BYTES];
    char wt_url[64];
    /* Transient string ring for lvc_item pointers during a draw pass */
    char sbuf[LVSET_BUFS][96];
    char scrob_note[256];
    int snext;
    /* Max Volume drag lowered volume_word before save */
    int maxvol_clamped;
} lvs_state_t;

static lvs_state_t lvs_s __attribute__((section(".scratch")));

/* Active-page info-row cache: avoids re-running DB queries, statfs, file reads and IP ioctls on every paint/scroll
 * frame. Stored outside lvs_s so stacking another lvset instance does not copy it; keyed by (win, page, m.rev). */
static struct {
    void *win;
    int page, rev;
    unsigned char valid[LVSET_INFO_MAX];
    unsigned char flag[LVSET_INFO_MAX];
    char text[LVSET_INFO_MAX][96];
} lvs_ic __attribute__((section(".scratch")));

static int lvs_want_page __attribute__((section(".scratch")));

static char *lvs_str(void) {
    char *b = lvs_s.sbuf[lvs_s.snext];
    lvs_s.snext = (lvs_s.snext + 1) % LVSET_BUFS;
    b[0] = 0;
    return b;
}

static const char *lvs_info_get(int p, int idx, const lvset_desc_item *di, int *flag_out) {
    int f = 0;
    if (lvs_ic.win != lvs_s.win || lvs_ic.page != p || lvs_ic.rev != lvs_s.m.rev) {
        lvs_ic.win = lvs_s.win;
        lvs_ic.page = p;
        lvs_ic.rev = lvs_s.m.rev;
        memset(lvs_ic.valid, 0, sizeof lvs_ic.valid);
    }
    if (idx >= 0 && idx < LVSET_INFO_MAX) {
        if (!lvs_ic.valid[idx]) {
            pod_info_str(di->action, di->arg, lvs_ic.text[idx], sizeof lvs_ic.text[idx]);
            if (di->action == ACT_SFOLD)
                f = setfiles_old_count() > 0;
            else if (di->action == ACT_CCLIST)
                f = homecover_tappable(di->arg - INFO_CC);
            else if (di->action == ACT_SFDEL)
                f = setfiles_present(di->arg - INFO_SF);
            lvs_ic.flag[idx] = (unsigned char)(f ? 1 : 0);
            lvs_ic.valid[idx] = 1;
        }
        if (flag_out) *flag_out = lvs_ic.flag[idx];
        return lvs_ic.text[idx];
    }
    {
        char *b = lvs_str();
        pod_info_str(di->action, di->arg, b, 96);
        if (flag_out) {
            if (di->action == ACT_SFOLD)
                *flag_out = setfiles_old_count() > 0;
            else if (di->action == ACT_CCLIST)
                *flag_out = homecover_tappable(di->arg - INFO_CC);
            else if (di->action == ACT_SFDEL)
                *flag_out = setfiles_present(di->arg - INFO_SF);
            else
                *flag_out = 0;
        }
        return b;
    }
}

static int lvs_cur_page(void) { return lvs_s.sp > 0 ? lvs_s.stack[lvs_s.sp - 1].page : -1; }

static const char *lvs_tr(const char *s, unsigned char lit) {
    if (!s) return "";
    return lit ? s : TR(s);
}

/* ---------------------------------------------------------------------------
 * Live sliders (Brightness, Volume, Max Volume, Boot Volume, Balance, Crossfade)
 */
int lvset_brightness(int v, int save) {
    if (v < 0) v = 0;
    if (v > 100) v = 100;
    lightness_word = v;
    toolSetBackLight(v + 1);
    if (save) write_int_config(v, "SYSSET", "LIGHTNESS");
    reset_poweroptions_timer(1, 1, 1);
    return v;
}

static int lvs_vol_get(void) {
    int v = headset_output == 2 ? bt_volume : volume_word;
    return v < 0 ? 0 : v > 100 ? 100 : v;
}

static void lvs_vol_set(int v, int save, unsigned ra) {
    if (v < 0) v = 0;
    if (v > 100) v = 100;
    if (headset_output == 2) {
        bt_volume = v;
        btsync_dispatch(v, ra);
        if (save) write_int_config(bt_volume, "PLAYSET", "BTVOLUME");
    } else {
        int lim = max_volume;
        if (lim >= 0 && lim <= 100 && v > lim) v = lim;
        volume_word = v;
        set_devicevolume(v);
        if (save) write_int_config(v, "PLAYSET", "VOLUME");
    }
    reset_poweroptions_timer(1, 1, 1);
}

static void lvs_maxvol_set(int v, int save) {
    if (v < 0) v = 0;
    if (v > 100) v = 100;
    max_volume = v;
    if (v < volume_word) {
        volume_word = v;
        if (headset_output != 2) set_devicevolume(v);
        lvs_s.maxvol_clamped = 1;
    }
    if (save) {
        if (lvs_s.maxvol_clamped) {
            write_int_config(volume_word, "PLAYSET", "VOLUME");
            lvs_s.maxvol_clamped = 0;
        }
        write_int_config(v, "PLAYSET", "MAXVOLUME");
    }
    reset_poweroptions_timer(1, 1, 1);
}

static void lvs_bootvol_set(int v, int save) {
    if (v < 0) v = 0;
    if (v > 100) v = 100;
    boot_volume = v;
    if (save) write_int_config(v, "PLAYSET", "BOOTVOLUME");
    reset_poweroptions_timer(1, 1, 1);
}

static void lvs_balance_set(int v, int save) {
    if (v < 0) v = 0;
    if (v > 20) v = 20;
    balance_word = v;
    if (save) write_int_config(v, "PLAYSET", "BALANCE");
    if (headset_output != 2) set_devicevolume(volume_word);
    reset_poweroptions_timer(1, 1, 1);
}

/* ---------------------------------------------------------------------------
 * Wi-Fi Transfer lifecycle
 */
static void lvs_wt_refresh(void) {
    char url[64], text[80];
    wt_url_text(url, sizeof url);
    if (!lvs_s.wt_qr_ok || strcmp(url, lvs_s.wt_url) != 0) {
        snprintf(lvs_s.wt_url, sizeof lvs_s.wt_url, "%s", url);
        snprintf(text, sizeof text, "HTTP://%s", url);
        lvs_s.wt_qr_ok = url[0] != '-' && qr_make(text, -1, lvs_s.wt_qr) == QR_SIZE;
    }
    if (!lvs_s.wt_qr_ok) lvs_s.wt_qr_on = 0;
}

static void lvs_wt_start(int stop) {
    lvs_s.wt_qr_on = 0;
    lvs_s.wt_qr_ok = 0;
    lvs_s.wt_url[0] = 0;
    lvs_wt_refresh();
    if (!lvs_s.wt_up) {
        if (stop) stop_player();
        switch_wifitransport(1);
        lvs_s.wt_up = 1;
    }
}

static void lvs_wt_stop(void) {
    if (lvs_s.wt_up) {
        switch_wifitransport(0);
        lvs_s.wt_up = 0;
    }
}

/* ---------------------------------------------------------------------------
 * Page enter / exit side effects (identical to patch/m1plus.c open_page)
 */
static void lvs_enter_page(int p) {
    lvs_s.maxvol_clamped = 0;
    if (p == POD_FILES_PAGE) setfiles_open();
    if (p == POD_DTDATE_PAGE || p == POD_DTTIME_PAGE) dt_edit_start();
    if (p == POD_CACHE_PAGE) {
        dur_stat_open();
        homecover_cache_open(lvs_s.win, POD_CACHE_PAGE);
    }
    if (p == POD_CARDRUN_PAGE) cardrun_watch();
    if (p == POD_SCROBBLING_PAGE || p == POD_LB_PAGE || p == POD_LF_PAGE)
        lb_opened((void *)0, p == POD_LB_PAGE ? 1 : p == POD_LF_PAGE ? 2 : 0);
    if (p == POD_WIFITRANSFER_PAGE) lvs_wt_start(1);
}

static void lvs_leave_page(int p) {
    if (p == POD_WIFITRANSFER_PAGE) lvs_wt_stop();
    if (p == POD_CACHE_PAGE && homecover_cache_for(lvs_s.win)) homecover_cache_close();
    if (p == POD_SCROBBLING_PAGE || p == POD_LB_PAGE || p == POD_LF_PAGE)
        lb_closed(p == POD_LB_PAGE ? 1 : p == POD_LF_PAGE ? 2 : 0);
    lvs_s.maxvol_clamped = 0;
}

/* ---------------------------------------------------------------------------
 * Dynamic item builder from POD_LVSET_PAGES[cur]
 */
static void lvs_item(int i, lvc_item *out) {
    int p = lvs_cur_page();
    const lvset_desc_page *dp;
    const lvset_desc_item *di;
    if (p < 0 || p >= POD_PAGE_COUNT) return;
    dp = &POD_LVSET_PAGES[p];
    if (!dp->supported || i < 0 || i >= (int)dp->count) return;
    di = &dp->items[i];

    /* Page-specific dynamic visibility for Crossfade (items after switch hidden when off) */
    if (p == POD_PSXFADE_PAGE && i > 0 && !xfade_on()) {
        out->kind = LVC_GAP;
        out->flags = LVC_F_HIDDEN;
        return;
    }

    /* Home Screen > Regenerate Daily Mix + its trailing note hidden when !dailymix_can_regen() */
    if (p == POD_HOMESET_PAGE && !dailymix_can_regen()) {
        if ((di->kind == LVP_ROW && di->action == ACT_REGEN) ||
            (di->kind == LVP_NOTE && i > 0 && dp->items[i - 1].kind == LVP_ROW &&
             dp->items[i - 1].action == ACT_REGEN)) {
            out->kind = LVC_GAP;
            out->flags = LVC_F_HIDDEN;
            return;
        }
    }

    switch (di->kind) {
    case LVP_HDR:
        out->kind = LVC_HDR;
        out->title = lvs_tr(di->text, di->flags & LVPF_LITERAL);
        break;

    case LVP_NOTE:
        out->kind = LVC_NOTE;
        if (di->flags & LVPF_CENTER) out->flags |= LVC_F_CENTER;
        if (p == POD_RGB_THEME_PAGE && i == 0)
            out->title = TR(pod_rgb_note_text());
        else if (p == POD_SCROBBLING_PAGE && i == dp->count - 1) {
            lvs_s.scrob_note[0] = 0;
            lb_note_str(lvs_s.scrob_note, sizeof lvs_s.scrob_note);
            out->title = lvs_s.scrob_note[0] ? lvs_s.scrob_note : lvs_tr(di->text, di->flags & LVPF_LITERAL);
        } else {
            out->title = lvs_tr(di->text, di->flags & LVPF_LITERAL);
        }
        break;

    case LVP_GAP:
        out->kind = LVC_GAP;
        break;

    case LVP_BRIGHT:
        out->kind = LVC_SLIDER;
        out->tail = LVC_SL_BRIGHT;
        out->val = lightness_word < 0 ? 0 : lightness_word > 100 ? 100 : lightness_word;
        out->min_v = 0, out->max_v = 100, out->step = 5;
        break;

    case LVP_VOLCARD: {
        char *b = lvs_str();
        out->kind = LVC_SLIDER;
        out->tail = LVC_SL_STEPPER;
        out->step = 1;
        if (di->arg == 0) { /* Max Volume */
            out->val = max_volume < 0 ? 0 : max_volume > 100 ? 100 : max_volume;
            out->min_v = 0, out->max_v = 100;
            snprintf(b, 96, "%d", out->val);
        } else if (di->arg == 1) { /* Boot Volume */
            out->val = boot_volume < 0 ? 0 : boot_volume > 100 ? 100 : boot_volume;
            out->min_v = 0, out->max_v = 100;
            snprintf(b, 96, "%d", out->val);
            if (boot_volflag) out->flags |= LVC_F_HIDDEN;
        } else { /* Channel Balance */
            int bal = balance_word < 0 ? 0 : balance_word > 20 ? 20 : balance_word;
            out->val = bal;
            out->min_v = 0, out->max_v = 20;
            out->flags |= LVC_F_CENTER;
            if (bal < 10)
                snprintf(b, 96, "L%d", 10 - bal);
            else if (bal > 10)
                snprintf(b, 96, "R%d", bal - 10);
            else
                snprintf(b, 96, "0");
        }
        out->value = b;
        break;
    }

    case LVP_VOLUME: {
        char *sub = lvs_str();
        int bt = headset_output == 2;
        int out_mode = peqout_current();
        const char *name = bt                       ? TR("Bluetooth")
                           : out_mode == PO_LINEOUT ? TR("Line Out")
                           : out_mode == PO_USB     ? TR("USB DAC")
                                                    : TR("Headphones");
        int n = snprintf(sub, 96, "%s", name);
        if (n > 0 && n < 80 && !bt && max_volume >= 0 && max_volume < 100)
            snprintf(sub + n, 96 - (unsigned)n, " \xc2\xb7 %s %d", TR("Max"), max_volume);
        out->kind = LVC_SLIDER;
        out->tail = LVC_SL_VOLUME;
        out->sub = sub;
        out->val = lvs_vol_get();
        out->min_v = 0, out->max_v = 100;
        out->step = bt ? 0 : max_volume;
        break;
    }

    case LVP_XFADE: {
        char *vb = lvs_str();
        int sec = xfade_sec();
        snprintf(vb, 96, "%d s", sec);
        out->kind = LVC_SLIDER;
        out->tail = LVC_SL_PLAIN;
        out->flags |= LVC_F_TICKS;
        out->title = TR("Crossfade Duration");
        out->value = vb;
        out->val = sec;
        out->min_v = XFADE_MIN_SEC;
        out->max_v = XFADE_MAX_SEC;
        out->step = 1;
        break;
    }

    case LVP_HERO:
        out->kind = LVC_HERO;
        out->title = lvs_tr(di->text, di->flags & LVPF_LITERAL);
        out->sub = di->sub ? TR(di->sub) : "";
        out->glyph = di->glyph;
        if (p == POD_WIFITRANSFER_PAGE && lvs_s.wt_qr_on && lvs_s.wt_qr_ok) {
            out->qr = lvs_s.wt_qr;
            out->qr_size = QR_SIZE;
        }
        break;

    case LVP_BIGCARD:
        out->kind = LVC_BIGCARD;
        out->title = p == POD_WIFITRANSFER_PAGE ? lvs_s.wt_url : "";
        break;

    case LVP_QRPILL:
        out->kind = LVC_PILL;
        if (p == POD_WIFITRANSFER_PAGE && !lvs_s.wt_qr_ok) {
            out->flags = LVC_F_HIDDEN;
        } else {
            out->title = (p == POD_WIFITRANSFER_PAGE && lvs_s.wt_qr_on) ? TR("Hide QR Code") : TR("Show QR Code");
        }
        break;

    case LVP_ROW: {
        int sw = pod_switch_get(di->action);
        out->kind = LVC_ROW;
        out->glyph = di->glyph;
        out->title = lvs_tr(di->text, di->flags & LVPF_LITERAL);
        if (di->flags & LVPF_RED) out->flags |= LVC_F_RED;
        if (di->flags & LVPF_NOTAP) out->flags |= LVC_F_NOTAP;
        if (di->flags & LVPF_SWATCH) {
            out->flags |= LVC_F_SWATCH;
            out->swatch_rgb = (di->arg >= 0 && di->arg < PAL_ACCENTS) ? LVSET_SWATCH[di->arg] : 0x98989D;
        }

        /* Dynamic visibility & labels */
        if (di->action == ACT_RGBROW && tl_led() != 3) {
            out->flags |= LVC_F_HIDDEN;
            return;
        }
        if (di->action == ACT_SLEEPLEFT) {
            char *b = lvs_str();
            if (!st_left_text(b, 96)) {
                out->flags |= LVC_F_HIDDEN;
                return;
            }
            out->tail = LVC_TAIL_INFO;
            out->value = b;
            out->flags |= LVC_F_NOTAP;
            return;
        }
        if (di->action == ACT_CRRUN) out->title = cardrun_pid() ? TR("Stop") : TR("Run Now");
        if (di->action == ACT_REGIONSET && di->arg == 0) {
            char *b = lvs_str();
            pcregion_auto_label(b, 96);
            out->title = b;
        }

        /* Dynamic dimming */
        if ((di->action == ACT_PCDIR || di->action == ACT_REGION) && !pcsearch_setting()) out->flags |= LVC_F_DIM;
        if (di->action >= ACT_ASSEP0 && di->action <= ACT_ASSEP9 && !as_setting()) out->flags |= LVC_F_DIM;
        if (di->action >= ACT_GSSEP0 && di->action <= ACT_GSSEP7 && !gs_setting()) out->flags |= LVC_F_DIM;
        if (di->action == ACT_GAIN && ps_gain_locked()) out->flags |= LVC_F_DIM;
        if (di->action == ACT_TINT && !pal_accent_saved()) out->flags |= LVC_F_DIM;
        if ((di->action == ACT_KB_EN || di->action == ACT_KB_FR || di->action == ACT_KB_ZH) &&
            pod_kb_only_on(di->action))
            out->flags |= LVC_F_DIM;
        if ((di->action == ACT_DTDATE || di->action == ACT_DTTIME) && dt_auto()) out->flags |= LVC_F_DIM;

        /* Accessory */
        if (sw >= 0) {
            out->tail = LVC_TAIL_SWITCH;
            out->val = sw;
        } else if (pod_pick_is(di->action)) {
            out->tail = LVC_TAIL_CHECK;
            out->val = pod_pick_checked(di->action, di->arg);
        } else if (di->action == ACT_CCLIST || di->action == ACT_SFOLD) {
            int on = 0;
            out->value = lvs_info_get(p, i, di, &on);
            out->tail = on ? LVC_TAIL_VALUE : LVC_TAIL_INFO;
            if (!on) out->flags |= LVC_F_NOTAP;
        } else if (di->action == ACT_INFO || di->action == ACT_SFDEL) {
            int present = 0;
            out->value = lvs_info_get(p, i, di, &present);
            out->tail = LVC_TAIL_INFO;
            if (di->action == ACT_INFO || (di->action == ACT_SFDEL && !present)) out->flags |= LVC_F_NOTAP;
        } else {
            char *b = lvs_str();
            if (pod_value_str(di->action, di->arg, b, 96)) {
                out->value = b;
                out->tail = LVC_TAIL_VALUE;
            } else if (di->flags & LVPF_ACTION) {
                out->tail = LVC_TAIL_NONE;
            } else {
                out->tail = LVC_TAIL_CHEVRON;
            }
        }
        break;
    }
    }
}

static void lvs_sync_model(void) {
    int p = lvs_cur_page();
    const lvset_desc_page *dp;
    if (p < 0 || p >= POD_PAGE_COUNT) return;
    dp = &POD_LVSET_PAGES[p];
    lvs_s.m.title = lvs_tr(dp->title, dp->title_lit);
    lvs_s.m.large_title = dp->large_title;
    lvs_s.m.right_kind = 1; /* Now Playing button */
    lvs_s.m.right_text = (const char *)0;
    lvs_s.m.count = dp->count;
    lvs_s.m.item = lvs_item;
    lvs_s.m.can_edge_pop = lvs_s.sp > 1;
    lvs_s.m.kb = (const lvk_cfg *)0;
    ++lvs_s.m.rev;
}

static void lvs_pop(void) {
    int cur = lvs_cur_page();
    if (lvs_s.sp <= 1) {
        lvh_back();
        return;
    }
    lvs_leave_page(cur);
    --lvs_s.sp;
    lvs_sync_model();
    lvc_reload(&lvs_s.m, lvs_s.stack[lvs_s.sp - 1].off, -1);
}

/* ---------------------------------------------------------------------------
 * Hardware key handler (Volume keys on Volume page; media key filter on Wi-Fi Transfer)
 */
static int lvs_on_key(void *ctx, void *e) {
    int p = lvs_cur_page(), key;
    if (ctx != lvs_s.win || !e) return RET_OK;
    key = *(int *)((char *)e + EV_KEY);
    if (p == POD_WIFITRANSFER_PAGE) return (unsigned)(key - 0xd5) < 3 ? RET_STOP : RET_OK;
    if (p == POD_VOLUME_PAGE && (key == 0xdc || key == 0xdd)) {
        int cur = lvs_vol_get(), up = (key == 0xdc);
        if ((up && cur < 100) || (!up && cur > 0)) {
            lvs_vol_set(cur + (up ? 1 : -1), 1, up ? BSY_RA_UP : BSY_RA_DOWN);
            ++lvs_s.m.rev;
            lvc_redraw();
        }
        return RET_STOP;
    }
    return RET_OK;
}

/* ---------------------------------------------------------------------------
 * lvh_page callbacks
 */
static int lvs_begin(void *win) {
    int p = lvs_want_page;
    lvs_want_page = -1;
    if (p < 0 || p >= POD_PAGE_COUNT || !POD_LVSET_PAGES[p].supported) return -1;
    memset(&lvs_s, 0, sizeof lvs_s);
    lvs_s.win = win;
    lvs_s.stack[0].page = p;
    lvs_s.stack[0].off = 0;
    lvs_s.sp = 1;
    lvs_s.poll_at = time_now_ms();
    widget_on(win, EVT_KEY_UP, lvs_on_key, win);
    lvs_enter_page(p);
    lvs_sync_model();
    lvc_give(&lvs_s.m, -1);
    return 0;
}

static void lvs_act(int what, int arg) {
    int p = lvs_cur_page();
    const lvset_desc_page *dp;
    if (lvp_act(what, arg)) {
        if (p == POD_WIFITRANSFER_PAGE && !lvp_on() && !lvs_s.wt_up) {
            lvs_wt_start(0);
            ++lvs_s.m.rev;
            lvc_redraw();
        }
        return;
    }
    if (what == LVU_BACK || what == LVC_BACK || what == LVC_BACK_POP) {
        lvs_pop();
        return;
    }
    if (what == LVC_RIGHT) {
        if (p == POD_WIFITRANSFER_PAGE) lvs_wt_stop();
        if (!lvh_player()) m1_open_now_playing();
        return;
    }
    if (p < 0 || p >= POD_PAGE_COUNT) return;
    dp = &POD_LVSET_PAGES[p];

    if (what == LVC_SLIDE || what == LVC_SLIDE_END) {
        int idx = (arg >> 12) & 0xFF, val = arg & 0xFFF, save = (what == LVC_SLIDE_END);
        if (idx < 0 || idx >= (int)dp->count) return;
        const lvset_desc_item *di = &dp->items[idx];
        if (di->kind == LVP_BRIGHT)
            lvset_brightness(val, save);
        else if (di->kind == LVP_VOLUME)
            lvs_vol_set(val, save, BSY_RA_SLIDER);
        else if (di->kind == LVP_VOLCARD) {
            if (di->arg == 0)
                lvs_maxvol_set(val, save);
            else if (di->arg == 1)
                lvs_bootvol_set(val, save);
            else
                lvs_balance_set(val, save);
        } else if (di->kind == LVP_XFADE)
            xfade_sec_set(val);
        ++lvs_s.m.rev;
        lvc_redraw();
        return;
    }

    if (what == LVC_TAP) {
        int idx = arg & 0xFFF;
        if (idx < 0 || idx >= (int)dp->count) return;
        const lvset_desc_item *di = &dp->items[idx];
        if (di->kind == LVP_QRPILL && p == POD_WIFITRANSFER_PAGE) {
            lvs_s.wt_qr_on = !lvs_s.wt_qr_on;
            ++lvs_s.m.rev;
            lvc_redraw();
            return;
        }
        if (di->kind != LVP_ROW) return;
        if (pod_switch_get(di->action) >= 0) {
            pod_switch_toggle(di->action);
            ++lvs_s.m.rev;
            lvc_redraw();
            return;
        }
        if (pod_pick_is(di->action)) {
            if (pod_pick_choose(di->action, di->arg) >= 0) {
                lvs_sync_model(); /* (a new language frees the old title; the page stays until an idle closes it) */
                lvc_redraw();
            }
            return;
        }
        if (di->action == ACT_DTAPPLY) {
            if (dt_apply(di->arg) == 0) lvs_pop();
            return;
        }
        if (di->row_idx >= 0) {
            void *win = lvs_s.win;
            lvs_s.open_in_progress = 1;
            pod_row_exec(p, di->row_idx);
            if (lvs_s.win == win) lvs_s.open_in_progress = 0;
            if (lvs_s.win == win && m1_is_top(win) && lvs_cur_page() == p) {
                ++lvs_s.m.rev;
                lvc_redraw();
            }
        }
    }
}

static int lvs_work(void) {
    int p = lvs_cur_page();
    unsigned now = time_now_ms();
    if (lvp_on()) return lvp_work();
    if (p == POD_WIFITRANSFER_PAGE && !lvs_s.wt_up) {
        lvs_wt_start(0);
        lvs_s.poll_at = now;
        ++lvs_s.m.rev;
        lvc_redraw();
        return 1;
    }
    if (now - lvs_s.poll_at < LVSET_POLL_MS) return 0;
    lvs_s.poll_at = now;
    if (p == POD_SLEEPTIMER_PAGE || p == POD_VOLUME_PAGE || p == POD_CARDRUN_PAGE || p == POD_CACHE_PAGE ||
        p == POD_SCROBBLING_PAGE || p == POD_LB_PAGE || p == POD_LF_PAGE) {
        ++lvs_s.m.rev;
        lvc_redraw();
        return 1;
    }
    if (p == POD_WIFITRANSFER_PAGE) {
        lvs_wt_refresh();
        ++lvs_s.m.rev;
        lvc_redraw();
        return 1;
    }
    return 0;
}

static void lvs_front(void) {
    int p = lvs_cur_page();
    pod_stock_front_clear();
    if (lvp_front()) return;
    if (p == POD_WIFITRANSFER_PAGE) {
        lvs_wt_refresh();
        if (!lvs_s.wt_up) {
            switch_wifitransport(1);
            lvs_s.wt_up = 1;
        }
    }
    if (p == POD_CACHE_PAGE && !homecover_cache_for(lvs_s.win)) {
        dur_stat_open();
        homecover_cache_open(lvs_s.win, POD_CACHE_PAGE);
    }
    if (p == POD_SCROBBLING_PAGE || p == POD_LB_PAGE || p == POD_LF_PAGE) lb_on_front();
    if (p == POD_CARDRUN_PAGE) cardrun_watch();
    lvs_sync_model();
    lvc_redraw();
}

static lvh_park_mode lvs_park(void) {
    if (lvc_custom_busy()) return LVH_PARK_BLOCKED;
    return lvs_s.sp > 1 ? LVH_PARK_INTERNAL : LVH_PARK_READY;
}

static void lvs_suspend(void) {
    if (lvs_s.sp > 0) lvs_s.stack[lvs_s.sp - 1].off = lvc_off();
}

static int lvs_match_page(void *data, int page_index) {
    lvs_state_t *s = (lvs_state_t *)data;
    int i;
    if (!s) return 0;
    for (i = s->sp - 1; i >= 0; --i) {
        if (s->stack[i].page == page_index) {
            s->pop_to = page_index + 1;
            return 1;
        }
    }
    return 0;
}

static void lvs_apply_pop_to(int reload) {
    int target;
    if (lvs_s.pop_to <= 0) return;
    target = lvs_s.pop_to - 1;
    lvs_s.pop_to = 0;
    if (lvp_on()) {
        if (reload)
            lvn_close();
        else
            lvp_drop();
    }
    if (lvs_cur_page() == target) return;
    while (lvs_s.sp > 1 && lvs_cur_page() != target) {
        lvs_leave_page(lvs_cur_page());
        --lvs_s.sp;
    }
    lvs_sync_model();
    if (reload) lvc_reload(&lvs_s.m, lvs_s.stack[lvs_s.sp - 1].off, -1);
}

static void lvs_wake(void) {
    lvs_apply_pop_to(0);
    if (lvs_cur_page() == POD_CACHE_PAGE && !homecover_cache_for(lvs_s.win)) {
        dur_stat_open();
        homecover_cache_open(lvs_s.win, POD_CACHE_PAGE);
    }
    lvs_sync_model();
    lvc_give(&lvs_s.m, lvs_s.sp > 0 ? lvs_s.stack[lvs_s.sp - 1].off : 0);
}

static void lvs_end(void) {
    if (lvs_ic.win == lvs_s.win) lvs_ic.win = (void *)0;
    while (lvs_s.sp > 0) {
        lvs_leave_page(lvs_s.stack[lvs_s.sp - 1].page);
        --lvs_s.sp;
    }
    lvp_drop();
    lvs_s.win = (void *)0;
}

static const lvh_page lvset_page = {
    .name = "settings",
    .view = &lvc_view,
    .begin = lvs_begin,
    .act = lvs_act,
    .work = lvs_work,
    .front = lvs_front,
    .end = lvs_end,
    .dark = lvp_dark,
    .park = lvs_park,
    .suspend = lvs_suspend,
    .wake = lvs_wake,
    .data = &lvs_s,
    .size = sizeof lvs_s,
    .player = 1,
};

/* ---------------------------------------------------------------------------
 * Public API
 */
int lvset_handles(int page_index) {
    return page_index >= 0 && page_index < POD_PAGE_COUNT && POD_LVSET_PAGES[page_index].supported != 0;
}

__attribute__((noinline)) int lvset_open_rooted(int page_index) {
    int m;
    if (!lvset_handles(page_index)) return -1;
    m = lvh_uncover_match(&lvset_page, lvs_match_page, page_index);
    if (m) {
        if (m == 2) lvs_apply_pop_to(1);
        return 0;
    }
    lvs_want_page = page_index;
    return lvh_open(&lvset_page);
}

int lvset_open(int page_index) {
    if (!lvset_handles(page_index)) return -1;
    /* Wi-Fi Transfer owns a single HTTP server lifecycle: always reuse an already-open instance. */
    if (page_index == POD_WIFITRANSFER_PAGE) {
        int m = lvh_uncover_match(&lvset_page, lvs_match_page, page_index);
        if (m) {
            if (m == 2) lvs_apply_pop_to(1);
            return 0;
        }
    }
    /* If lvset is currently the active front window and opened via a child row, push onto internal stack! */
    if (lvs_s.win && m1_is_top(lvs_s.win) && lvs_s.open_in_progress && lvs_s.sp > 0 && lvs_s.sp < LVSET_DEPTH) {
        if (lvs_cur_page() == page_index) return 0;
        lvs_s.stack[lvs_s.sp - 1].off = lvc_off();
        lvs_s.stack[lvs_s.sp].page = page_index;
        lvs_s.stack[lvs_s.sp].off = 0;
        ++lvs_s.sp;
        lvs_enter_page(page_index);
        lvs_sync_model();
        lvc_reload(&lvs_s.m, -1, +1);
        return 0;
    }
    return lvset_open_rooted(page_index);
}

void lvset_refresh(int page_index) {
    if (lvs_s.win && m1_is_top(lvs_s.win) && lvs_cur_page() == page_index) {
        ++lvs_s.m.rev;
        lvc_redraw();
    }
}

void lvset_refresh_volume(void) { lvset_refresh(POD_VOLUME_PAGE); }

int lvset_active_page(void) { return lvs_s.win && m1_is_top(lvs_s.win) ? lvs_cur_page() : -1; }
