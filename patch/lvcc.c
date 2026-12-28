/* LVGL Control Center stock-side controller (docs/modules/pulldown.md, docs/modules/lvgl.md):
 *   Replaces stock/AWTK dialog/dropdown_dialog with the native LVGL Liquid Glass Control Center
 *   while preserving 100% of stock/mod tile actions, Page 2 media/shortcuts/pills, brightness
 *   control, kill-switch fallback, and DROPDOWN_STATE / PRESSDOWN_Y invariants.
 *
 * Copyright (c) 2026 Xin. MIT licence (see LICENSE). */
#include "offsets.inc"
#include "stock.h"
#include "i18n.h"
#include "home.h"
#include "common.h"
#include "entries.h"
#include "btset.h"
#include "covercache.h"
#include "minibar.h"
#include "radio.h"
#include "sbapi.h"
#include "peqpage.h"
#include "podcasts.h"
#include "favset.h"
#include "palette.h"
#include "shot.h"
#include "fnv.h"
#include "lvhost.h"
#include "lvhome.h"
#include "lvcc_view.h"
#include "lvcc.h"
#include "lvset.h"

#define LVCC_POLL_MS 500
#define LVCC_DEFER_STOCK_MS 1
#define LVCC_DEFER_LVGL_MS 30

static struct {
    void *win;
    int opened; /* 1 while lvh_open succeeded and lvcc_end has not run */
    int over_lvgl; /* 1 when opened over another LVGL window */
    int modal; /* 1 while a stock confirmation dialog is up */
    int last_page; /* remembered page (0 or 1, memory only) */
    unsigned pending_act; /* action id + 1 to execute after Control Center closes */
    unsigned defer_timer; /* one-shot timer executing pending_act after lvh_free/lvh_wake */
    int defer_tries;
    unsigned poll_at;
    unsigned last_sig;
    lvcc_model m;
    unsigned *bg_px; /* captured /dev/fb0 backdrop when opened over a stock AWTK page */
    unsigned *blur_px; /* pre-blurred 320 x 450 backdrop (~12 px Gaussian), freed on close */
    unsigned *blur_bar_px; /* pre-blurred 320 x 30 status bar strip when under_bar_px is set */
    unsigned under_bar; /* underlying page's status bar RGB (0xRRGGBB), or 0 */
    const unsigned *under_bar_px; /* underlying page's 320 x 30 blurred status bar strip, or NULL */
    int bar_opa; /* last scrim opacity applied to the status bar */
    int light; /* the theme it is drawn in */
    int under_light; /* theme of the current backdrop, which may lag behind the panel */
    /* Media cover & state */
    mb_art_t art;
    unsigned art_gen;
    unsigned track_key;
    unsigned rkey, rser;
    int rpend, saved, favd;
    int eq_tick;
    char title_buf[160];
    char artist_buf[160];
    char el_buf[16];
    char rem_buf[16];
    char eq_buf[64];
    char sl_buf[40];
} lvcc __attribute__((section(".scratch")));

static const char *const LVCC_SPEED_NAME[PC_SPEEDS] = {"1\xc3\x97", "1.25\xc3\x97", "1.5\xc3\x97", "2\xc3\x97"};

static int lvcc_is_server(void *rec) { return rec && sba_rec_track(*(int *)((char *)rec + REC_ID))[0] != 0; }

static int lvcc_speed(int src) {
    int mode = *(volatile int *)PLAYSPEED_MODE;
    return (src == LVCC_SRC_PODCAST || src == LVCC_SRC_BOOK) && mode > 0 && mode < PC_SPEEDS ? mode : 0;
}

static int lvcc_confirm_msg(const char *msg_key) {
    struct {
        int kind, ms;
        char text[MSGINFO_TEXT], text2[MSGINFO_TEXT];
    } info;
    int r;
    memset(&info, 0, sizeof info);
    info.kind = MSGINFO_KIND;
    getFormatString(msg_key, info.text, sizeof info.text);
    lvcc.modal = 1;
    r = pod_confirm_dialog(&info);
    lvcc.modal = 0;
    return r == CONFIRM_YES;
}

/* ---------------------------------------------------------------------------
 * Model builder (Page 1 tiles, brightness, Page 2 media + discs + pills)
 */
static void lvcc_fill_tile(lvcc_tile *out, unsigned id) {
    int lineout = ps_gain_locked();
    out->id = (unsigned char)id;
    out->on = 0;
    out->off = 0;
    out->hold = 0;
    out->icon = "";
    out->label = "";

    switch (id) {
    case PD_WIFI:
        out->on = *(volatile unsigned char *)WIFI_FLAG != 0;
        out->hold = 1;
        out->icon = out->on ? "drop_wifiopen" : "drop_wifi";
        out->label = TR("wifiset_wifi");
        break;
    case PD_BT:
        out->on = *(volatile unsigned char *)BT_FLAG != 0;
        out->hold = 1;
        out->icon = out->on ? "drop_btopen" : "drop_bt";
        out->label = TR("wifiset_bt");
        break;
    case PD_LOCK:
        out->on = (*(volatile unsigned char *)KEY_LOCK_FLAG & 1) != 0;
        out->icon = out->on ? "drop_keylockopen" : "drop_keylock";
        out->label = TR("system_keylock");
        break;
    case PD_GAIN: {
        int hi = ps_gain();
        out->off = (unsigned char)(lineout != 0);
        out->on = (unsigned char)(!lineout && hi);
        out->icon =
            lineout ? (hi ? "drop_highgaindisable" : "drop_lowgaindisable") : (hi ? "drop_highgain" : "drop_lowgain");
        out->label = TR(hi ? "gain_high" : "gain_low");
        break;
    }
    case PD_USB: {
        unsigned m = *(volatile unsigned char *)POWER_FLAG;
        out->icon = m == 2 ? "drop_usbaudio" : m == 1 ? "drop_usbdac" : "drop_usbstorage";
        out->label = TR(m == 2 ? "usbmode_audio" : m == 1 ? "usbmode_dac" : "usbmode_storge");
        break;
    }
    case PD_OUTPUT:
        out->on = (unsigned char)(lineout != 0);
        out->icon = lineout ? "drop_lo" : "drop_po";
        out->label = TR("sset_outputway");
        break;
    case PD_PLAYSET:
        out->icon = "drop_playset";
        out->label = TR("playset");
        break;
    case PD_SYSSET:
        out->icon = "drop_sysset";
        out->label = TR("sysset");
        break;
    case PD_SLEEP:
        out->on = (*(volatile unsigned char *)SLEEP_FLAG != 0 && *(volatile int *)SLEEP_TIME > 0);
        out->icon = out->on ? "drop_sleepopen" : "drop_sleep";
        out->label = TR("powerm_sleep");
        break;
    case PD_SETTINGS:
        out->icon = "drop_settings";
        out->label = TR("Settings");
        break;
    case PD_EQ:
        out->on = *(volatile unsigned char *)EQ_FLAG != 0;
        out->icon = out->on ? "drop_eqopen" : "drop_equalizer";
        out->label = TR("Equalizer");
        break;
    case PD_POWER:
        out->icon = "drop_power";
        out->label = TR("Power Off");
        break;
    case PD_AIRPLAY:
        out->on = *(volatile unsigned char *)AIRPLAY_FLAG != 0;
        out->icon = out->on ? "drop_airplayopen" : "drop_airplay";
        out->label = "AirPlay";
        break;
    case PD_DLNA:
        out->on = *(volatile unsigned char *)DLNA_FLAG != 0;
        out->icon = out->on ? "drop_dlnaopen" : "drop_dlna";
        out->label = "DLNA";
        break;
    case PD_TRANSFER:
        out->icon = "drop_transfer";
        out->label = TR("Wi-Fi Transfer");
        break;
    case PD_SHOT:
        out->icon = "drop_shot";
        out->label = TR("Screenshot");
        break;
    case PD_APPEARANCE:
        out->on = (unsigned char)!pal_light();
        out->icon = out->on ? "drop_darkon" : "drop_dark";
        out->label = TR("Dark Mode");
        break;
    }
}

static void lvcc_refresh_radio_cover(const rd_list_t *l, int at) {
    char fav[RD_FAV_MAX + 1], path[48];
    unsigned key = cc_fnv(FNV_SEED, at < l->n ? rd_url(l, at) : "") | 1;
    int redo = key != lvcc.track_key;
    if (!redo && lvcc.rpend && at < l->n) {
        rd_favicon(rd_info(l, at), fav, sizeof fav);
        if (fav[0]) {
            redo = rd_logo_file(rd_logo_hash(fav), path, sizeof path) != 0;
            if (!redo && !rd_logo_running()) rd_logo_start(fav);
        }
    }
    if (!redo) return;
    lvcc.track_key = key;
    if (mb_radio_art(&lvcc.art, lvcc.win, &lvcc.rpend)) ++lvcc.art_gen;
}

static void lvcc_refresh_radio_saved(const rd_list_t *l, int at) {
    unsigned key = cc_fnv(FNV_SEED, at < l->n ? rd_url(l, at) : "") | 1, ser = rd_serial();
    if (key == lvcc.rkey && ser == lvcc.rser) return;
    lvcc.rkey = key, lvcc.rser = ser;
    lvcc.saved = at < l->n && rd_fav_has(rd_url(l, at));
}

static void lvcc_refresh_media(void) {
    static const char *const pm_img[4] = {"drop_cc_pm_order", "drop_cc_pm_one", "drop_cc_pm_shuffle", "drop_cc_pm_all"};
    lvcc_media *md = &lvcc.m.media;
    void *t = (void *)0;
    int src = LVCC_SRC_NONE, server = 0, pos = 0, len = 0;
    int eq = *(volatile unsigned char *)EQ_FLAG != 0;
    int sl = *(volatile unsigned char *)SLEEP_FLAG != 0 && *(volatile int *)SLEEP_TIME > 0;
    int pm = pod_play_mode() & 3;

    if (mb_radio_active()) {
        src = LVCC_SRC_RADIO;
    } else if ((t = cc_playing()) != (void *)0) {
        const char *path = cc_str(t, REC_PATH);
        src = pc_is_path(path) ? LVCC_SRC_PODCAST : bk_is_path(path) ? LVCC_SRC_BOOK : LVCC_SRC_MUSIC;
    }

    if (src != md->src) {
        lvcc.track_key = 0;
        lvcc.rkey = 0;
        lvcc.rpend = 0;
    }

    memset(md, 0, sizeof *md);
    md->src = src;

    if (src == LVCC_SRC_RADIO) {
        const rd_list_t *l = rd_list();
        int at = rd_at();
        const char *name = l->n && at < l->n ? rd_name(l, at) : "";
        snprintf(lvcc.title_buf, sizeof lvcc.title_buf, "%s", rd_meta_head(name[0] ? name : TR("Radio")));
        mb_radio_line(lvcc.artist_buf, sizeof lvcc.artist_buf);
        md->title = lvcc.title_buf;
        md->artist = lvcc.artist_buf;
        md->playing = mb_radio_playing();
        md->live = rd_running() && rd_state() != RD_PAUSED;
        md->live_word = TR("LIVE");
        md->play_icon = md->playing ? "drop_cc_stop" : "drop_cc_play";
        lvcc_refresh_radio_cover(l, at);
        lvcc_refresh_radio_saved(l, at);
        md->cover = lvh_pixels(lvcc.art.bmp);
        md->disc_icon[0] = "drop_cc_rd_my";
        md->disc_icon[1] = "drop_cc_rd_recent";
        md->disc_icon[2] = "drop_cc_rd_info";
        md->disc_icon[3] = "drop_cc_rd_search";
        md->disc_en[0] = md->disc_en[1] = md->disc_en[2] = md->disc_en[3] = 1;
        md->pill_title[0] = TR("Station");
        md->pill_sub[0] = TR(lvcc.saved ? "Saved" : "Not Saved");
        md->pill_icon[0] = lvcc.saved ? "drop_cc_station_on" : "drop_cc_station";
        md->pill_on[0] = (unsigned char)(lvcc.saved != 0);
    } else if (src != LVCC_SRC_NONE && t) {
        const char *title = cc_str(t, REC_TITLE), *sub = cc_str(t, REC_ARTIST);
        const char *id3 = (const char *)PLAYSONG_ID3INFO, *path = cc_str(t, REC_PATH);
        unsigned key;
        if (!lvcc_is_server(t) && path[0] && strcmp(id3, path) == 0 &&
            *(const int *)(id3 + 0x400) == I(t, REC_CUE_START)) {
            if (!*title && id3[0x684]) title = id3 + 0x684;
            if (!*sub && id3[0x504]) sub = id3 + 0x504;
        }
        if (!*title) title = cc_str(t, REC_NAME);
        if (src == LVCC_SRC_BOOK && *sub) {
            const char *book = sub;
            sub = title;
            title = book;
        }
        snprintf(lvcc.title_buf, sizeof lvcc.title_buf, "%s", title);
        snprintf(lvcc.artist_buf, sizeof lvcc.artist_buf, "%s", sub);
        md->title = lvcc.title_buf;
        md->artist = lvcc.artist_buf;
        server = lvcc_is_server(t);
        key = mb_track_key(t);
        if (key != lvcc.track_key) {
            lvcc.track_key = key;
            lvcc.favd = !server && checkFavExist(t) != 0;
            if (mb_art_cover(&lvcc.art, lvcc.win, t, 1)) ++lvcc.art_gen;
        } else if (lvcc.art.settle > 0) {
            if (mb_art_settle(&lvcc.art, lvcc.win, t)) ++lvcc.art_gen;
        }
        md->cover = lvh_pixels(lvcc.art.bmp);
        md->playing = mclGetPlayStatus() == MB_PLAYING;
        md->has_skip = 1;
        md->play_icon = md->playing ? "drop_cc_pause" : "drop_cc_play";
        if (get_playtimeandlength(&pos, &len) == 1 && len > 0) {
            if (pos < 0) pos = 0;
            if (pos > len) pos = len;
            md->pos = pos;
            md->len = len;
            snprintf(lvcc.el_buf, sizeof lvcc.el_buf, "%d:%02d", pos / 60, pos % 60);
            snprintf(lvcc.rem_buf, sizeof lvcc.rem_buf, "-%d:%02d", (len - pos) / 60, (len - pos) % 60);
            md->el_txt = lvcc.el_buf;
            md->rem_txt = lvcc.rem_buf;
        } else {
            md->el_txt = md->rem_txt = "";
        }

        if (src == LVCC_SRC_PODCAST || src == LVCC_SRC_BOOK) {
            int spd = lvcc_speed(src);
            md->prev_icon = "drop_cc_back15";
            md->next_icon = "drop_cc_fwd30";
            md->disc_icon[0] = src == LVCC_SRC_PODCAST ? "drop_cc_podhome" : "drop_cc_bkhome";
            md->disc_icon[1] = "drop_cc_queue";
            md->disc_icon[2] = "drop_cc_notes";
            md->disc_icon[3] = "drop_cc_nextep";
            md->disc_en[0] = md->disc_en[1] = md->disc_en[2] = md->disc_en[3] = 1;
            md->pill_title[0] = TR("Speed");
            md->pill_sub[0] = LVCC_SPEED_NAME[spd];
            md->pill_icon[0] = spd ? "drop_cc_speed_on" : "drop_cc_speed";
            md->pill_on[0] = (unsigned char)(spd != 0);
        } else {
            md->prev_icon = "drop_cc_prev";
            md->next_icon = "drop_cc_next";
            md->has_fav = !server;
            md->fav = lvcc.favd;
            md->fav_icon = lvcc.favd ? "drop_cc_fav_on" : "drop_cc_fav";
            md->disc_icon[0] = pm_img[pm];
            md->disc_on[0] = (unsigned char)(pm != 0);
            md->disc_icon[1] = "drop_cc_upnext";
            md->disc_icon[2] = "drop_cc_artist";
            md->disc_icon[3] = "drop_cc_album";
            md->disc_en[0] = md->disc_en[1] = md->disc_en[2] = md->disc_en[3] = 1;
        }
    } else {
        md->title = TR("Not Playing");
        md->artist = "";
        md->el_txt = md->rem_txt = "";
        md->has_skip = 1;
        md->prev_icon = "drop_cc_prev_off";
        md->play_icon = "drop_cc_play_off";
        md->next_icon = "drop_cc_next_off";
        md->fav_icon = "drop_cc_fav_off";
        md->disc_icon[0] = "drop_cc_pm_off";
        md->disc_icon[1] = "drop_cc_upnext_off";
        md->disc_icon[2] = "drop_cc_artist_off";
        md->disc_icon[3] = "drop_cc_album_off";
    }

    /* Equalizer pill for Music / None */
    if (src == LVCC_SRC_NONE || src == LVCC_SRC_MUSIC) {
        md->pill_title[0] = TR("Equalizer");
        md->pill_icon[0] = eq ? "drop_cc_eq_on" : "drop_cc_eq";
        md->pill_on[0] = (unsigned char)(eq != 0);
        if (!eq) {
            md->pill_sub[0] = TR("Off");
        } else {
            if (lvcc.eq_tick++ % 4 == 0 || !lvcc.eq_buf[0]) {
                char buf[64];
                if (peq_playing_name(buf, sizeof buf))
                    snprintf(lvcc.eq_buf, sizeof lvcc.eq_buf, "%s", TR(buf));
                else
                    snprintf(lvcc.eq_buf, sizeof lvcc.eq_buf, "%s", TR("Off"));
            }
            md->pill_sub[0] = lvcc.eq_buf;
        }
    }

    /* Sleep Timer pill (always shown) */
    md->pill_title[1] = TR("Sleep");
    md->pill_icon[1] = sl ? "drop_cc_sleep_on" : "drop_cc_sleep";
    md->pill_on[1] = (unsigned char)(sl != 0);
    if (sl) {
        pc_left_text(lvcc.sl_buf, sizeof lvcc.sl_buf, (unsigned)*(volatile int *)SLEEP_TIME);
        md->pill_sub[1] = lvcc.sl_buf;
    } else {
        md->pill_sub[1] = TR("Off");
    }
}

static void lvcc_refresh(void) {
    unsigned char ord[PD_N];
    unsigned n, i;
    int br = *(volatile int *)LIGHTNESS;
    n = pd_load_order(ord);
    if (n > LVCC_MAX_TILES) n = LVCC_MAX_TILES;
    lvcc.m.ntiles = (int)n;
    for (i = 0; i < n; ++i) lvcc_fill_tile(&lvcc.m.tiles[i], ord[i]);
    lvcc.m.labels = pd_labels_setting();
    lvcc.m.blocked = pd_is_blocked();
    lvcc.m.brightness = br < 0 ? 0 : br > 100 ? 100 : br;
    lvcc.m.start_page = lvcc.last_page;
    lvcc_refresh_media();
}

static unsigned lvcc_sig(void);

static void lvcc_push(void) {
    lvcc.last_sig = lvcc_sig();
    ++lvcc.m.rev;
    lvcc_redraw();
}

/* ---------------------------------------------------------------------------
 * Deferred post-dismiss navigation execution
 */
static void lvcc_exec_deferred(unsigned act) {
    if (act == PD_ACT_PLAYSET)
        pd_open_settings("playset/playset_page");
    else if (act == PD_ACT_SYSSET)
        pd_open_settings("systemset/sysset_page");
    else
        pd_exec_action(act);
    lvp_morph_clear();
}

static int lvcc_defer_cb(const void *info) {
    unsigned act = lvcc.pending_act;
    (void)info;
    if (act && lvh_unready() && lvcc.defer_tries++ < 30) return RET_REPEAT;
    lvcc.defer_timer = 0;
    lvcc.defer_tries = 0;
    lvcc.pending_act = 0;
    if (act) lvcc_exec_deferred(act - 1);
    return RET_OK;
}

static void lvcc_dismiss_then(unsigned act) {
    if (pd_is_blocked()) return;
    lvcc.pending_act = act + 1;
    lvh_back();
}

/* ---------------------------------------------------------------------------
 * Tile & Media actions
 */
static void lvcc_toggle_wifi(void) {
    if (lvcc.modal || *(volatile signed char *)WIFI_INITSTATUS) return;
    if (!*(volatile unsigned char *)WIFI_FLAG && *(volatile unsigned char *)BT_FLAG) {
        lvcc.modal = 1;
        int yes = pod_confirm(TR("msg_wifi_open"));
        lvcc.modal = 0;
        if (!yes) return;
    }
    wifi_switch(1);
}

static void lvcc_toggle_output(void) {
    volatile unsigned char *lo = (volatile unsigned char *)LINEOUT_FLAG;
    if (lvcc.modal) return;
    if (!*lo) {
        if (!lvcc_confirm_msg("msg_lowarn")) return;
        mclSetGainMode(1, 0);
        *lo = 1;
        write_int_config(1, "SYSSET", "OUTPUTWAY");
    } else {
        mclSetGainMode(mclGetGainMode(), 0);
        *lo = 0;
        write_int_config(0, "SYSSET", "OUTPUTWAY");
    }
    if (*(volatile int *)HEADSET_OUTPUT != 2) set_devicevolume(*(volatile int *)G_VOLUME);
}

static void lvcc_cycle_usb(void) {
    volatile unsigned char *um = (volatile unsigned char *)POWER_FLAG;
    unsigned char next = (unsigned char)(*um + 1);
    if (next >= 3) next = 0;
    *um = next;
    *(volatile unsigned char *)SAVEUSB_MODE = next;
    toolsGpioSetValue("PA11", next == 2 ? 1 : 0);
    write_int_config(next, "SYSSET", "USBMODE");
}

static void lvcc_sync_bar(int force);
static void lvcc_frost(void);

/* Two toggles while busy can leave the original backdrop current again. */
static int lvcc_under(void) {
    int r;
    if (lvcc.under_light == lvcc.light) return 0;
    r = lvh_under_relight();
    if (!r) return 0;
    if (r < 0 && lvcc.bg_px && lvcc.m.backdrop == lvcc.bg_px) lvh_turn(lvcc.bg_px, LVU_W * LVU_H);
    lvcc.under_light = lvcc.light;
    lvcc_frost();
    lvcc_redraw(); /* a deferred blur can change without a change to the tiles */
    lvcc_sync_bar(1);
    return 1;
}

/* The theme changed under Control Center: its colours, the no-cover tile and the page below are the new one's. */
static void lvcc_relight(void) {
    lvcc.light = pal_light();
    lvcc.track_key = 0;
    lvh_relight();
    if (lvcc_under()) return;
    lvh_under_bar(&lvcc.under_bar, &lvcc.under_bar_px);
    lvcc_sync_bar(1);
}

static void lvcc_on_tile_tap(unsigned id) {
    if (pd_is_blocked()) return;
    switch (id) {
    case PD_WIFI:
        lvcc_toggle_wifi();
        break;
    case PD_BT:
        bs_toggle();
        break;
    case PD_LOCK: {
        unsigned char next = (*(volatile unsigned char *)KEY_LOCK_FLAG ^ 1) & 1;
        *(volatile unsigned char *)KEY_LOCK_FLAG = next;
        write_int_config(next, "SYSSET", "LOCKFLAG");
        break;
    }
    case PD_GAIN:
        if (!ps_gain_locked()) ps_gain_set(!ps_gain());
        break;
    case PD_USB:
        lvcc_cycle_usb();
        break;
    case PD_OUTPUT:
        lvcc_toggle_output();
        break;
    case PD_PLAYSET:
        lvcc_dismiss_then(PD_ACT_PLAYSET);
        return;
    case PD_SYSSET:
        lvcc_dismiss_then(PD_ACT_SYSSET);
        return;
    case PD_AIRPLAY:
    case PD_DLNA:
        pd_toggle_net(id);
        break;
    case PD_APPEARANCE: {
        int want = pal_light() ? 0 : 2;
        if (pal_bg_set(want) < 0) return;
        lvcc_relight();
        break;
    }
    case PD_SLEEP:
    case PD_SETTINGS:
    case PD_EQ:
    case PD_POWER:
    case PD_TRANSFER:
    case PD_SHOT:
        lvcc_dismiss_then(id);
        return;
    default:
        return;
    }
    lvcc_refresh();
    lvcc_push();
}

static void lvcc_skip_track(int next) {
    unsigned ev[4];
    int src = lvcc.m.media.src;
    if (src == LVCC_SRC_NONE || src == LVCC_SRC_RADIO) return;
    if (src == LVCC_SRC_PODCAST || src == LVCC_SRC_BOOK) {
        np_spoken_seek(next);
        return;
    }
    memset(ev, 0, sizeof ev);
    ev[2] = time_now_ms();
    if (next)
        next_quick_click(ev, 0);
    else
        prev_quick_click(ev, 0);
}

static void lvcc_next_raw(void) {
    unsigned ev[4];
    memset(ev, 0, sizeof ev);
    ev[2] = time_now_ms();
    next_quick_click(ev, 0);
}

static void lvcc_on_disc(int idx) {
    int src = lvcc.m.media.src;
    if (src == LVCC_SRC_RADIO) {
        static const unsigned rd_acts[4] = {PD_ACT_RD_MY, PD_ACT_RD_RECENT, PD_ACT_RD_INFO, PD_ACT_RD_SEARCH};
        lvcc_dismiss_then(rd_acts[idx]);
        return;
    }
    if (src == LVCC_SRC_PODCAST || src == LVCC_SRC_BOOK) {
        if (idx == 0)
            lvcc_dismiss_then(src == LVCC_SRC_PODCAST ? PD_ACT_PODS : PD_ACT_BOOKS);
        else if (idx == 1)
            lvcc_dismiss_then(PD_ACT_QUEUE);
        else if (idx == 2)
            lvcc_dismiss_then(PD_ACT_NOTES);
        else if (idx == 3) {
            lvcc_next_raw();
            lvcc_refresh();
            lvcc_push();
        }
        return;
    }
    if (src == LVCC_SRC_MUSIC) {
        if (idx == 0) {
            int next = (pod_play_mode() + 1) & 3;
            pod_set_mode(next);
            lvcc_refresh();
            lvcc_push();
            if (pod_play_mode() == next) lvh_toast(TR(ps_value_key(PS_CTL_MODE)), 1000);
        } else if (idx == 1) {
            lvcc_dismiss_then(PD_ACT_QUEUE);
        } else if (idx == 2) {
            lvcc_dismiss_then(PD_ACT_ARTIST);
        } else if (idx == 3) {
            lvcc_dismiss_then(PD_ACT_ALBUM);
        }
    }
}

static void lvcc_on_pill(int idx) {
    int src = lvcc.m.media.src;
    if (idx == 1) {
        lvcc_dismiss_then(PD_SLEEP);
        return;
    }
    if (src == LVCC_SRC_PODCAST || src == LVCC_SRC_BOOK) {
        np_speed_step();
        lvcc_refresh();
        lvcc_push();
    } else if (src == LVCC_SRC_RADIO) {
        const rd_list_t *l = rd_list();
        if (l->n && rd_at() < l->n) {
            int r = rd_fav_toggle(l, rd_at());
            pod_toast(TR(r < 0 ? "Could not save My Stations"
                         : r   ? "Added to My Stations"
                               : "Removed from My Stations"));
            lvcc.rkey = 0;
        }
        lvcc_refresh();
        lvcc_push();
    } else {
        lvcc_dismiss_then(PD_EQ);
    }
}

static unsigned lvcc_fb_chan(unsigned px, unsigned off, unsigned len) {
    unsigned c = (px >> off) & ((1u << len) - 1);
    return len == 8 ? c : (c << (8 - len)) | (c >> (2 * len - 8));
}

/* Capture the 320 x 450 client area (below the 30 px status bar) from /dev/fb0 when opening over a stock AWTK page. */
static void lvcc_grab_fb(void) {
    unsigned v[FBV_WORDS], f[FBF_WORDS], w, h, bpp, line, yoff, len, i, bytes, y0, x, y;
    const unsigned char *map, *src;
    unsigned *dst;
    int fd;
    free(lvcc.bg_px);
    lvcc.bg_px = (unsigned *)0;
    memset(v, 0, sizeof v);
    memset(f, 0, sizeof f);
    fd = open(SHOT_FB, O_RDONLY, 0);
    if (fd < 0) return;
    if (ioctl(fd, FBIOGET_VSCREENINFO, v) || ioctl(fd, FBIOGET_FSCREENINFO, f)) {
        close(fd);
        return;
    }
    w = v[FBV_XRES], h = v[FBV_YRES], bpp = v[FBV_BPP];
    line = f[FBF_LINE_LENGTH], yoff = v[FBV_YOFFSET], len = f[FBF_SMEM_LEN];
    for (i = 0; i < 3; ++i) {
        unsigned off = v[FBV_RED + 3 * i], n = v[FBV_RED + 3 * i + 1];
        if (n < 4 || n > 8 || off + n > bpp) {
            close(fd);
            return;
        }
    }
    if (w < LVU_W || h < LVU_H || w > SHOT_MAX_DIM || h > SHOT_MAX_DIM || (bpp != 16 && bpp != 24 && bpp != 32) ||
        line < w * (bpp / 8) || yoff + h > v[FBV_YRES_VIRTUAL] || (unsigned long long)(yoff + h) * line > len) {
        close(fd);
        return;
    }
    map = mmap((void *)0, len, PROT_READ, MAP_SHARED, fd, 0);
    close(fd);
    if (map == (const unsigned char *)MAP_FAILED) return;
    dst = calloc(LVU_W * LVU_H, 4);
    if (dst) {
        bytes = bpp / 8;
        y0 = h - LVU_H;
        for (y = 0; y < LVU_H; ++y) {
            src = map + (yoff + y0 + y) * line;
            for (x = 0; x < LVU_W; ++x, src += bytes) {
                unsigned px =
                    src[0] | (src[1] << 8) | (bytes > 2 ? src[2] << 16 : 0) | (bytes > 3 ? (unsigned)src[3] << 24 : 0);
                unsigned r = lvcc_fb_chan(px, v[FBV_RED], v[FBV_RED + 1]);
                unsigned g = lvcc_fb_chan(px, v[FBV_GREEN], v[FBV_GREEN + 1]);
                unsigned b = lvcc_fb_chan(px, v[FBV_BLUE], v[FBV_BLUE + 1]);
                dst[y * LVU_W + x] = r | (g << 8) | (b << 16) | 0xff000000u;
            }
        }
        lvcc.bg_px = dst;
    }
    munmap((void *)map, len);
}

static inline unsigned lvcc_avg_lo(unsigned a, unsigned b) { return (a & b) + (((a ^ b) & 0xfefefefeu) >> 1); }
static inline unsigned lvcc_avg_hi(unsigned a, unsigned b) { return (a | b) - (((a ^ b) & 0xfefefefeu) >> 1); }

/* Offline 1/4-scale 3-pass separable box blur + row-incremental dyadic 4x upsample (~12 px Gaussian at full scale).
 * Runs when Control Center opens and when the theme changes; returns NULL on OOM so the view falls back cleanly to dim-only. */
static unsigned *lvcc_blur_rect(const unsigned *src, int sw, int sh, int rx, int ry) {
    int dw = (sw + 3) / 4, dh = (sh + 3) / 4;
    unsigned *dst, *a, *b, row2[LVU_W / 4];
    unsigned rec_x = rx == 3 ? 9363u : rx == 2 ? 13108u : 0u;
    unsigned rec_y = ry == 3 ? 9363u : ry == 2 ? 13108u : 0u;
    unsigned win_x = (unsigned)(2 * rx + 1), win_y = (unsigned)(2 * ry + 1);
    int x, y, dx, dy, pass;
    if (!src || sw <= 0 || sh <= 0 || dw <= 0 || dh <= 0 || dw > LVU_W / 4) return (unsigned *)0;
    dst = calloc((unsigned)(sw * sh), 4u);
    a = calloc((unsigned)(dw * dh), 4u);
    b = calloc((unsigned)(dw * dh), 4u);
    if (!dst || !a || !b) {
        free(dst);
        free(a);
        free(b);
        return (unsigned *)0;
    }
    /* Fast 4x4 SWAR box downsample (full 4x4 rows, plus exact tail if sh not divisible by 4) */
    for (dy = 0; dy < sh / 4; ++dy) {
        const unsigned *r0 = src + (dy * 4 + 0) * sw;
        const unsigned *r1 = src + (dy * 4 + 1) * sw;
        const unsigned *r2 = src + (dy * 4 + 2) * sw;
        const unsigned *r3 = src + (dy * 4 + 3) * sw;
        unsigned *o = a + dy * dw;
        for (dx = 0; dx < dw; ++dx) {
            int sx = dx * 4;
            unsigned t0 = lvcc_avg_lo(lvcc_avg_hi(r0[sx], r0[sx + 1]), lvcc_avg_hi(r0[sx + 2], r0[sx + 3]));
            unsigned t1 = lvcc_avg_lo(lvcc_avg_hi(r1[sx], r1[sx + 1]), lvcc_avg_hi(r1[sx + 2], r1[sx + 3]));
            unsigned t2 = lvcc_avg_lo(lvcc_avg_hi(r2[sx], r2[sx + 1]), lvcc_avg_hi(r2[sx + 2], r2[sx + 3]));
            unsigned t3 = lvcc_avg_lo(lvcc_avg_hi(r3[sx], r3[sx + 1]), lvcc_avg_hi(r3[sx + 2], r3[sx + 3]));
            o[dx] = lvcc_avg_lo(lvcc_avg_hi(t0, t1), lvcc_avg_hi(t2, t3));
        }
    }
    if (sh & 3) {
        int y0 = (sh / 4) * 4, rows = sh - y0;
        unsigned *o = a + (sh / 4) * dw;
        for (dx = 0; dx < dw; ++dx) {
            unsigned sr = 0, sg = 0, sb = 0, cnt = (unsigned)(rows * 4);
            for (y = y0; y < sh; ++y)
                for (x = dx * 4; x < dx * 4 + 4; ++x) {
                    unsigned p = src[y * sw + x];
                    sr += p & 255u, sg += (p >> 8) & 255u, sb += (p >> 16) & 255u;
                }
            o[dx] = (sr / cnt) | ((sg / cnt) << 8) | ((sb / cnt) << 16) | 0xff000000u;
        }
    }
    /* 3-pass separable box blur with division-free reciprocal multiply */
    for (pass = 0; pass < 3; ++pass) {
        for (dy = 0; dy < dh; ++dy) {
            const unsigned *row = a + dy * dw;
            unsigned *out = b + dy * dw;
            unsigned srb = 0, sg = 0;
            int k;
            for (k = -rx; k <= rx; ++k) {
                unsigned p = row[k < 0 ? 0 : k >= dw ? dw - 1 : k];
                srb += p & 0x00ff00ffu, sg += (p >> 8) & 255u;
            }
            for (dx = 0; dx < dw; ++dx) {
                int lo = dx - rx, hi = dx + rx + 1;
                unsigned pl = row[lo < 0 ? 0 : lo], ph = row[hi >= dw ? dw - 1 : hi];
                unsigned r = rec_x ? (((srb & 0xffffu) * rec_x) >> 16) : ((srb & 0xffffu) / win_x);
                unsigned g = rec_x ? ((sg * rec_x) >> 16) : (sg / win_x);
                unsigned bl = rec_x ? (((srb >> 16) * rec_x) >> 16) : ((srb >> 16) / win_x);
                out[dx] = r | (g << 8) | (bl << 16) | 0xff000000u;
                srb += (ph & 0x00ff00ffu) - (pl & 0x00ff00ffu);
                sg += ((ph >> 8) & 255u) - ((pl >> 8) & 255u);
            }
        }
        for (dx = 0; dx < dw; ++dx) {
            unsigned srb = 0, sg = 0;
            int k;
            for (k = -ry; k <= ry; ++k) {
                unsigned p = b[(k < 0 ? 0 : k >= dh ? dh - 1 : k) * dw + dx];
                srb += p & 0x00ff00ffu, sg += (p >> 8) & 255u;
            }
            for (dy = 0; dy < dh; ++dy) {
                int lo = dy - ry, hi = dy + ry + 1;
                unsigned pl = b[(lo < 0 ? 0 : lo) * dw + dx], ph = b[(hi >= dh ? dh - 1 : hi) * dw + dx];
                unsigned r = rec_y ? (((srb & 0xffffu) * rec_y) >> 16) : ((srb & 0xffffu) / win_y);
                unsigned g = rec_y ? ((sg * rec_y) >> 16) : (sg / win_y);
                unsigned bl = rec_y ? (((srb >> 16) * rec_y) >> 16) : ((srb >> 16) / win_y);
                a[dy * dw + dx] = r | (g << 8) | (bl << 16) | 0xff000000u;
                srb += (ph & 0x00ff00ffu) - (pl & 0x00ff00ffu);
                sg += ((ph >> 8) & 255u) - ((pl >> 8) & 255u);
            }
        }
    }
    /* Row-by-row vertical SWAR + dyadic 4x horizontal upsample (exact 1/8, 3/8, 5/8, 7/8 weights) */
    for (y = 0; y < sh; ++y) {
        int fy = (y << 6) - 96, y0, y1;
        unsigned wy, iwy;
        unsigned *out = dst + y * sw;
        const unsigned *r0, *r1;
        if (fy < 0) fy = 0;
        if (fy > ((dh - 1) << 8)) fy = (dh - 1) << 8;
        y0 = fy >> 8;
        y1 = y0 + 1 < dh ? y0 + 1 : dh - 1;
        wy = (unsigned)(fy & 255), iwy = 256u - wy;
        r0 = a + y0 * dw, r1 = a + y1 * dw;
        for (dx = 0; dx < dw; ++dx) {
            unsigned p0 = r0[dx], p1 = r1[dx];
            unsigned rb = (((p0 & 0x00ff00ffu) * iwy + (p1 & 0x00ff00ffu) * wy) >> 8) & 0x00ff00ffu;
            unsigned g = (((p0 & 0x0000ff00u) * iwy + (p1 & 0x0000ff00u) * wy) >> 8) & 0x0000ff00u;
            row2[dx] = 0xff000000u | rb | g;
        }
        out[0] = out[1] = row2[0];
        for (dx = 0; dx < dw - 1; ++dx) {
            unsigned p0 = row2[dx], p1 = row2[dx + 1];
            unsigned m = lvcc_avg_lo(p0, p1);
            unsigned q1 = lvcc_avg_hi(p0, m);
            unsigned q3 = lvcc_avg_hi(p1, m);
            out[4 * dx + 2] = lvcc_avg_lo(p0, q1);
            out[4 * dx + 3] = lvcc_avg_lo(m, q1);
            out[4 * dx + 4] = lvcc_avg_lo(m, q3);
            out[4 * dx + 5] = lvcc_avg_lo(p1, q3);
        }
        out[sw - 2] = out[sw - 1] = row2[dw - 1];
    }
    free(a);
    free(b);
    return dst;
}

/* ---------------------------------------------------------------------------
 * lvh_page callbacks
 */
static void lvcc_sync_bar(int force) {
    int opa = lvcc_scrim_opa();
    if (!force && opa == lvcc.bar_opa) return;
    lvcc.bar_opa = opa;
    if (lvcc.under_bar_px) {
        lvh_bar_px_dim(opa > 0 && lvcc.blur_bar_px ? lvcc.blur_bar_px : lvcc.under_bar_px, opa);
    } else {
        unsigned base = lvcc.under_bar ? lvcc.under_bar : lvh_paper();
        lvh_bar(opa > 0 ? lvh_mix(base, 0, (unsigned)opa * LVU_SHOWN / 255) : lvcc.under_bar);
    }
}

static unsigned lvcc_hash_u(unsigned h, unsigned v) { return (h ^ v) * FNV_PRIME; }

static unsigned lvcc_hash_s(unsigned h, const char *s) { return m1_fnv(h ^ 0x9eu, s ? s : ""); }

static unsigned lvcc_sig(void) {
    const lvcc_media *md = &lvcc.m.media;
    unsigned h = FNV_SEED;
    int i;
    h = lvcc_hash_u(h, (unsigned)lvcc.m.ntiles);
    h = lvcc_hash_u(h, (unsigned)lvcc.m.labels);
    h = lvcc_hash_u(h, (unsigned)lvcc.m.blocked);
    h = lvcc_hash_u(h, (unsigned)lvcc.m.brightness);
    h = lvcc_hash_u(h, (unsigned)lvcc.m.start_page);
    h = lvcc_hash_u(h, lvcc.art_gen);
    for (i = 0; i < lvcc.m.ntiles; ++i) {
        const lvcc_tile *t = &lvcc.m.tiles[i];
        h = lvcc_hash_u(h, (unsigned)t->id | ((unsigned)t->on << 8) | ((unsigned)t->off << 16) |
                               ((unsigned)t->hold << 24));
        h = lvcc_hash_s(h, t->icon);
        h = lvcc_hash_s(h, t->label);
    }
    h = lvcc_hash_u(h, (unsigned)md->src);
    h = lvcc_hash_u(h, (unsigned)md->playing | ((unsigned)md->has_skip << 2) | ((unsigned)md->has_fav << 4) |
                           ((unsigned)md->fav << 6) | ((unsigned)md->live << 8) | ((md->cover != (void *)0) << 10));
    h = lvcc_hash_u(h, (unsigned)md->pos);
    h = lvcc_hash_u(h, (unsigned)md->len);
    h = lvcc_hash_s(h, md->title);
    h = lvcc_hash_s(h, md->artist);
    h = lvcc_hash_s(h, md->el_txt);
    h = lvcc_hash_s(h, md->rem_txt);
    h = lvcc_hash_s(h, md->prev_icon);
    h = lvcc_hash_s(h, md->play_icon);
    h = lvcc_hash_s(h, md->next_icon);
    h = lvcc_hash_s(h, md->fav_icon);
    h = lvcc_hash_s(h, md->live_word);
    for (i = 0; i < 4; ++i) {
        h = lvcc_hash_u(h, (unsigned)md->disc_on[i] | ((unsigned)md->disc_en[i] << 8));
        h = lvcc_hash_s(h, md->disc_icon[i]);
    }
    for (i = 0; i < 2; ++i) {
        h = lvcc_hash_u(h, (unsigned)md->pill_on[i]);
        h = lvcc_hash_s(h, md->pill_title[i]);
        h = lvcc_hash_s(h, md->pill_sub[i]);
        h = lvcc_hash_s(h, md->pill_icon[i]);
    }
    return h;
}

/* The page below and its status bar, blurred. */
static void lvcc_frost(void) {
    free(lvcc.blur_px);
    free(lvcc.blur_bar_px);
    lvcc.blur_px = lvcc.m.backdrop ? lvcc_blur_rect(lvcc.m.backdrop, LVU_W, LVU_H, 3, 3) : (unsigned *)0;
    lvcc.m.blur_backdrop = lvcc.blur_px;
    lvh_under_bar(&lvcc.under_bar, &lvcc.under_bar_px);
    lvcc.blur_bar_px = lvcc.under_bar_px ? lvcc_blur_rect(lvcc.under_bar_px, LVU_W, LVU_OVER, 3, 2) : (unsigned *)0;
}

static int lvcc_begin(void *win) {
    const unsigned *under = lvh_under_pixels();
    lvcc.win = win;
    lvcc.modal = 0;
    lvcc.pending_act = 0;
    lvcc.track_key = 0;
    lvcc.rkey = lvcc.rser = 0;
    lvcc.rpend = 0;
    lvcc.eq_tick = 0;
    lvcc.eq_buf[0] = 0;
    lvcc.poll_at = time_now_ms();
    lvcc.m.backdrop = under ? under : lvcc.bg_px;
    lvcc_frost();
    lvh_seed(lvcc.m.backdrop);
    lvcc.bar_opa = -1;
    lvcc.under_light = lvcc.light = pal_light();
    mb_art_size(&lvcc.art, LVCC_COVER_PX, LVCC_COVER_R);
    lvcc_refresh();
    lvcc.last_sig = lvcc_sig();
    ++lvcc.m.rev;
    lvcc_give(&lvcc.m);
    lvcc_sync_bar(1);
    return 0;
}

static void lvcc_act(int what, int arg) {
    if (what == LVU_BACK || what == LVCC_DISMISS) {
        lvh_back();
        return;
    }
    if (what == LVCC_PAGE) {
        lvcc.last_page = arg ? 1 : 0;
        lvcc.m.start_page = lvcc.last_page;
        lvcc.last_sig = lvcc_sig();
        return;
    }
    if (what == LVCC_BRIGHT_SLIDE || what == LVCC_BRIGHT_END) {
        lvcc.m.brightness = lvset_brightness(arg, what == LVCC_BRIGHT_END);
        return;
    }
    if (what == LVCC_TILE_TAP) {
        lvcc_on_tile_tap((unsigned)arg);
        return;
    }
    if (what == LVCC_TILE_HOLD) {
        if (arg == PD_WIFI)
            lvcc_dismiss_then(PD_ACT_WIFI);
        else if (arg == PD_BT)
            lvcc_dismiss_then(PD_ACT_BT);
        return;
    }
    if (what == LVCC_MEDIA_OPEN) {
        if (lvcc.over_lvgl && lvcc.m.media.cover) lvp_morph_from(LVCC_COV_SCREEN_X, LVCC_COV_SCREEN_Y, LVCC_COVER_PX);
        lvcc_dismiss_then(lvcc.m.media.src == LVCC_SRC_RADIO ? PD_ACT_RD_NP : PD_ACT_NP);
        return;
    }
    if (what == LVCC_MEDIA_PLAY) {
        if (lvcc.m.media.src == LVCC_SRC_RADIO)
            mb_radio_play_click();
        else if (lvcc.m.media.src != LVCC_SRC_NONE)
            playpause_quick_click();
        lvcc_refresh();
        lvcc_push();
        return;
    }
    if (what == LVCC_MEDIA_PREV || what == LVCC_MEDIA_NEXT) {
        lvcc_skip_track(what == LVCC_MEDIA_NEXT);
        lvcc_refresh();
        lvcc_push();
        return;
    }
    if (what == LVCC_MEDIA_FAV) {
        void *t = cc_playing();
        if (lvcc.m.media.src == LVCC_SRC_MUSIC && t && !lvcc_is_server(t)) {
            if (checkFavExist(t))
                deleteMusicFromFav(t);
            else
                lvp_fav_add(t);
            fs_dirty();
            lvcc.favd = checkFavExist(t) != 0;
            lvcc_refresh();
            lvcc_push();
        }
        return;
    }
    if (what == LVCC_DISC && arg >= 0 && arg < 4) {
        lvcc_on_disc(arg);
        return;
    }
    if (what == LVCC_PILL && (arg == 0 || arg == 1)) {
        lvcc_on_pill(arg);
        return;
    }
}

/* Control Center does NOT host lvp overlay — never call lvp_work(). */
static int lvcc_work(void) {
    unsigned now = time_now_ms(), sig;
    int turned = lvcc.light != pal_light(); /* Auto, at 07:00 or 19:00 */
    if (turned)
        lvcc_relight();
    else if (lvcc.under_light != lvcc.light)
        lvcc_under();
    lvcc_sync_bar(0);
    if (lvcc.modal) return 0;
    if (!turned && now - lvcc.poll_at < LVCC_POLL_MS) return 0;
    lvcc.poll_at = now;
    lvcc_refresh();
    sig = lvcc_sig();
    if (sig == lvcc.last_sig) return 0;
    lvcc.last_sig = sig;
    ++lvcc.m.rev;
    lvcc_redraw();
    return 1;
}

static void lvcc_front(void) {
    lvcc_refresh();
    lvcc_push();
}

/* The page below had LVGL for a frame: open as before, at once. */
static void lvcc_wake(void) { lvcc_stand(); }

static lvh_park_mode lvcc_park(void) { return LVH_PARK_BLOCKED; }

static void lvcc_end(void) {
    unsigned act = lvcc.pending_act;
    int over = lvcc.over_lvgl;
    mb_art_free(&lvcc.art);
    free(lvcc.bg_px);
    free(lvcc.blur_px);
    free(lvcc.blur_bar_px);
    lvcc.bg_px = lvcc.blur_px = lvcc.blur_bar_px = (unsigned *)0;
    lvcc.m.backdrop = lvcc.m.blur_backdrop = (const unsigned *)0;
    lvcc.win = (void *)0;
    lvcc.modal = 0;
    if (lvcc.opened) {
        lvcc.opened = 0;
        *(volatile int *)DROPDOWN_STATE = 0;
        *(volatile int *)PRESSDOWN_Y = 480;
    }
    if (act) {
        unsigned delay = over ? LVCC_DEFER_LVGL_MS : LVCC_DEFER_STOCK_MS;
        m1_timer_stop(&lvcc.defer_timer);
        lvcc.defer_tries = 0;
        lvcc.defer_timer = timer_add(lvcc_defer_cb, (void *)0, delay);
        if (!lvcc.defer_timer) {
            lvcc.pending_act = 0;
            lvcc_exec_deferred(act - 1);
        }
    }
}

static const lvh_page lvcc_page = {
    .name = "control_center",
    .view = &lvcc_view,
    .begin = lvcc_begin,
    .act = lvcc_act,
    .work = lvcc_work,
    .front = lvcc_front,
    .end = lvcc_end,
    .park = lvcc_park,
    .wake = lvcc_wake,
};

/* ---------------------------------------------------------------------------
 * Public API
 */
int lvcc_is_open(void) { return lvcc.opened != 0; }

static int lvcc_top_is_lvgl(void) {
    void *top = pd_front_window();
    const char *nm = top ? *(const char **)((char *)top + W_NAME) : (const char *)0;
    if (nm && (!strcmp(nm, "m1plus_lvgl_page") || !strcmp(nm, "m1plus_lvgl_fs_page"))) return 1;
    if (nm && !strcmp(nm, "home_page") && lvhome_on()) return 1;
    return 0;
}

int lvcc_open(void) {
    int over;
    if (lvcc.opened) return 0;
    m1_timer_stop(&lvcc.defer_timer);
    lvcc.pending_act = 0;
    over = lvcc_top_is_lvgl();
    lvcc.over_lvgl = over;
    if (!lvh_is_top()) lvcc_grab_fb();
    if (lvh_open_overlay(&lvcc_page) != 0) {
        free(lvcc.bg_px);
        lvcc.bg_px = (unsigned *)0;
        return -1;
    }
    lvcc.opened = 1;
    *(volatile int *)DROPDOWN_STATE = 2;
    *(volatile int *)PRESSDOWN_Y = 480;
    return 0;
}
