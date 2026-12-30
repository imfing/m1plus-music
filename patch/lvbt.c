/* LVGL Bluetooth settings suite (docs/modules/bluetooth.md, docs/modules/lvgl.md):
 *   One LVGL window on lvc_view with internal sub-views:
 *     BT_LIST   - collapsing large title "Bluetooth", Bluetooth switch (bs_toggle), Audio Codec value row
 *                 (pushes BT_CODEC), Sync Volume value row (pushes BT_SYNC), player name note (bs_name),
 *                 "My Devices" card (paired devices with connected check + (i) -> pushes BT_DEVICE, tap connects),
 *                 "Other Devices" header with live scan spinner + discovered devices (tap pairs/connects via bs_link)
 *                 + "Search Again" row when idle
 *     BT_DEVICE - paired device detail (Connect / Disconnect, Headset Volume - / + when bs_volume_ok,
 *                 Forget This Device red row -> bs_forget)
 *     BT_CODEC  - Audio Codec radio picker (bs_codec_set(0..7))
 *     BT_SYNC   - Sync Volume switch (btsync_toggle) + Volume Step radio picker (Regular / Fine, btsync_set_fine)
 *
 * Preserves 100% of patch/btpage.c + patch/btset.c protocol, 200 ms bs_tick / 500 ms device poll cadence,
 * and bs_close() scan stop on every exit, sub-view transition, or screen-off. */
#include "offsets.inc"
#include "stock.h"
#include "common.h"
#include "home.h"
#include "i18n.h"
#include "wifictl.h"
#include "btset.h"
#include "btsync.h"
#include "entries.h"
#include "lvhost.h"
#include "lvbt.h"

#define LVBT_MY 8
#define LVBT_OTH 16
#define LVBT_DEVS 32
#define LVBT_TICK_MS 200
#define LVBT_DEV_TICK_MS 500
#define LVBT_ITEMS_MAX 48
#define LVBT_NAME_MAX 256
#define LVBT_BUFS 8

enum { BT_LIST = 0, BT_DEVICE, BT_CODEC, BT_SYNC };

enum {
    LVBT_IT_SWITCH = 0,
    LVBT_IT_CODEC,
    LVBT_IT_SYNC,
    LVBT_IT_NOTE,
    LVBT_IT_HDR_MY,
    LVBT_IT_DEV_PAIRED,
    LVBT_IT_HDR_OTH,
    LVBT_IT_DEV_OTHER,
    LVBT_IT_SEARCH,
    LVBT_IT_GAP,
    LVBT_IT_LINK,
    LVBT_IT_VOL,
    LVBT_IT_FORGET,
    LVBT_IT_CODEC_OPT,
    LVBT_IT_SYNC_SW,
    LVBT_IT_HDR_STEP,
    LVBT_IT_STEP_OPT,
    LVBT_IT_SYNC_NOTE
};

typedef struct {
    unsigned char tag;
    short idx;
} lvbt_row;

static const char *const lvbt_codec_text[8] = {"LDAC HQ",     "LDAC Standard", "LDAC Connection", "btcode_aptxhd",
                                               "btcode_aptx", "btcode_aac",    "btcode_sbchq",    "btcode_sbc"};

static struct {
    void *win;
    lvc_model m;
    int view;
    int list_off;
    lvbt_row rows[LVBT_ITEMS_MAX];
    int nrows;
    char sbuf[LVBT_BUFS][LVBT_NAME_MAX];
    int snext;
    char note[LVBT_NAME_MAX + 64];
    /* Bluetooth list state */
    struct bs_dev dev[LVBT_DEVS];
    int ndev;
    int on, starting, scanning, codec, sync_on, sync_fine;
    unsigned next_tick;
    /* BT_DEVICE state */
    char dev_mac[sizeof(((struct bs_dev *)0)->mac)];
    char dev_title[LVBT_NAME_MAX];
    struct bs_dev cur;
    int vol_on;
    unsigned dev_sig;
} lvbt_s __attribute__((section(".scratch")));

static char *lvbt_str(void) {
    char *b = lvbt_s.sbuf[lvbt_s.snext];
    lvbt_s.snext = (lvbt_s.snext + 1) % LVBT_BUFS;
    b[0] = 0;
    return b;
}

static void lvbt_add_row(unsigned char tag, short idx) {
    if (lvbt_s.nrows < LVBT_ITEMS_MAX) {
        lvbt_s.rows[lvbt_s.nrows].tag = tag;
        lvbt_s.rows[lvbt_s.nrows].idx = idx;
        ++lvbt_s.nrows;
    }
}

static int lvbt_dev_read(void) {
    int n, i;
    if (!bs_on()) return 0;
    n = bs_devices(lvbt_s.dev, LVBT_DEVS);
    lvbt_s.ndev = n;
    for (i = 0; i < n; ++i)
        if (strcmp(lvbt_s.dev[i].mac, lvbt_s.dev_mac) == 0) {
            memcpy(&lvbt_s.cur, &lvbt_s.dev[i], sizeof lvbt_s.cur);
            return lvbt_s.cur.paired;
        }
    return 0;
}

static void lvbt_item(int i, lvc_item *out) {
    const lvbt_row *r;
    if (i < 0 || i >= lvbt_s.nrows) return;
    r = &lvbt_s.rows[i];
    out->key_tag = r->tag;
    if ((r->tag == LVBT_IT_DEV_PAIRED || r->tag == LVBT_IT_DEV_OTHER) && r->idx >= 0 && r->idx < lvbt_s.ndev) {
        const struct bs_dev *d = &lvbt_s.dev[r->idx];
        out->key = d->mac, out->key_len = (unsigned char)strlen(d->mac), out->key_mode = d->state;
    }
    switch (r->tag) {
    case LVBT_IT_SWITCH:
        out->kind = LVC_ROW;
        out->title = TR("Bluetooth");
        out->tail = LVC_TAIL_SWITCH;
        out->val = lvbt_s.on;
        break;

    case LVBT_IT_CODEC: {
        int c = lvbt_s.codec;
        if (c < 0 || c >= 8) c = 0;
        out->kind = LVC_ROW;
        out->title = TR("Audio Codec");
        out->value = TR(lvbt_codec_text[c]);
        out->tail = LVC_TAIL_VALUE;
        break;
    }

    case LVBT_IT_SYNC:
        out->kind = LVC_ROW;
        out->title = TR("Sync Volume");
        out->value = TR(!lvbt_s.sync_on ? "Off" : lvbt_s.sync_fine ? "Fine" : "On");
        out->tail = LVC_TAIL_VALUE;
        break;

    case LVBT_IT_NOTE:
        out->kind = LVC_NOTE;
        out->title = lvbt_s.note;
        break;

    case LVBT_IT_HDR_MY:
        out->kind = LVC_HDR;
        out->title = TR("My Devices");
        break;

    case LVBT_IT_HDR_OTH:
        out->kind = LVC_HDR;
        out->title = TR("Other Devices");
        if (lvbt_s.on && (lvbt_s.starting || lvbt_s.scanning)) out->flags |= LVC_F_SPIN;
        break;

    case LVBT_IT_DEV_PAIRED: {
        const struct bs_dev *d;
        char *u;
        if (r->idx < 0 || r->idx >= lvbt_s.ndev) break;
        d = &lvbt_s.dev[r->idx];
        u = lvbt_str();
        wf_utf8((const unsigned char *)d->name, (unsigned)strlen(d->name), u, LVBT_NAME_MAX);
        out->kind = LVC_ROW;
        out->title = u;
        out->tail = LVC_TAIL_WIFI;
        out->val = 16 | (d->state == BS_DEV_CONNECTED ? 32 : d->state == BS_DEV_CONNECTING ? 64 : 0);
        break;
    }

    case LVBT_IT_DEV_OTHER: {
        const struct bs_dev *d;
        char *u;
        if (r->idx < 0 || r->idx >= lvbt_s.ndev) break;
        d = &lvbt_s.dev[r->idx];
        u = lvbt_str();
        wf_utf8((const unsigned char *)d->name, (unsigned)strlen(d->name), u, LVBT_NAME_MAX);
        out->kind = LVC_ROW;
        out->title = u;
        out->tail = LVC_TAIL_WIFI;
        out->val = d->state == BS_DEV_CONNECTING ? 64 : 0;
        break;
    }

    case LVBT_IT_SEARCH:
        out->kind = LVC_ROW;
        out->title = TR("Search Again");
        out->flags = LVC_F_ACCENT;
        out->tail = LVC_TAIL_NONE;
        break;

    case LVBT_IT_GAP:
        out->kind = LVC_GAP;
        break;

    case LVBT_IT_LINK: {
        int conn = lvbt_s.cur.state == BS_DEV_CONNECTED;
        int joining = lvbt_s.cur.state == BS_DEV_CONNECTING;
        out->kind = LVC_ROW;
        out->title = conn ? TR("Disconnect") : TR("Connect");
        out->tail = joining ? LVC_TAIL_SPINNER : LVC_TAIL_NONE;
        if (joining) out->flags = LVC_F_DIM;
        break;
    }

    case LVBT_IT_VOL:
        out->kind = LVC_ROW;
        out->title = TR("Headset Volume");
        out->tail = LVC_TAIL_STEP;
        break;

    case LVBT_IT_FORGET:
        out->kind = LVC_ROW;
        out->title = TR("Forget This Device");
        out->flags = LVC_F_RED;
        out->tail = LVC_TAIL_NONE;
        break;

    case LVBT_IT_CODEC_OPT: {
        int k = r->idx;
        if (k < 0 || k >= 8) break;
        out->kind = LVC_ROW;
        out->title = TR(lvbt_codec_text[k]);
        out->tail = LVC_TAIL_CHECK;
        out->val = lvbt_s.codec == k;
        break;
    }

    case LVBT_IT_SYNC_SW:
        out->kind = LVC_ROW;
        out->title = TR("Sync Volume");
        out->tail = LVC_TAIL_SWITCH;
        out->val = lvbt_s.sync_on;
        break;

    case LVBT_IT_HDR_STEP:
        out->kind = LVC_HDR;
        out->title = TR("Volume Step");
        break;

    case LVBT_IT_STEP_OPT:
        out->kind = LVC_ROW;
        out->title = TR(r->idx ? "Fine" : "Regular");
        out->tail = LVC_TAIL_CHECK;
        out->val = lvbt_s.sync_fine == (r->idx != 0);
        break;

    case LVBT_IT_SYNC_NOTE:
        out->kind = LVC_NOTE;
        out->title =
            TR(lvbt_s.sync_on
                   ? "Regular works with all headsets. Fine uses smaller steps and speeds up when turned quickly."
                   : "Controls headset volume directly while keeping player output at full scale.");
        break;
    }
}

static void lvbt_rebuild(void) {
    char nm[LVBT_NAME_MAX];
    int i, np = 0, no = 0, busy;
    lvbt_s.nrows = 0;
    lvbt_s.on = bs_on();
    lvbt_s.starting = bs_starting();
    lvbt_s.scanning = bs_scanning();
    lvbt_s.codec = bs_codec();
    lvbt_s.sync_on = btsync_on();
    lvbt_s.sync_fine = btsync_fine();

    if (lvbt_s.view == BT_LIST) {
        lvbt_s.ndev = lvbt_s.on ? bs_devices(lvbt_s.dev, LVBT_DEVS) : 0;
        busy = lvbt_s.on && (lvbt_s.starting || lvbt_s.scanning);
        lvbt_add_row(LVBT_IT_SWITCH, 0);
        if (lvbt_s.on) {
            lvbt_add_row(LVBT_IT_CODEC, 0);
            lvbt_add_row(LVBT_IT_SYNC, 0);
        }
        wf_utf8((const unsigned char *)bs_name(), (unsigned)strlen(bs_name()), nm, sizeof nm);
        if (lvbt_s.on && nm[0]) {
            wk_subst(lvbt_s.note, sizeof lvbt_s.note, TR("This player is shown as “%s”"), nm);
            lvbt_add_row(LVBT_IT_NOTE, 0);
        } else {
            lvbt_s.note[0] = 0;
        }
        if (lvbt_s.on) {
            for (i = 0; i < lvbt_s.ndev; ++i)
                if (lvbt_s.dev[i].paired && np < LVBT_MY) ++np;
            if (np > 0) {
                int added = 0;
                lvbt_add_row(LVBT_IT_HDR_MY, 0);
                for (i = 0; i < lvbt_s.ndev && added < LVBT_MY; ++i)
                    if (lvbt_s.dev[i].paired) lvbt_add_row(LVBT_IT_DEV_PAIRED, (short)i), ++added;
            }
            lvbt_add_row(LVBT_IT_HDR_OTH, 0);
            for (i = 0; i < lvbt_s.ndev && no < LVBT_OTH; ++i)
                if (!lvbt_s.dev[i].paired) lvbt_add_row(LVBT_IT_DEV_OTHER, (short)i), ++no;
            if (!busy) lvbt_add_row(LVBT_IT_SEARCH, 0);
        }
        lvbt_s.m.title = TR("Bluetooth");
        lvbt_s.m.large_title = 1;
        lvbt_s.m.can_edge_pop = 0;
    } else if (lvbt_s.view == BT_DEVICE) {
        lvbt_s.vol_on = lvbt_s.cur.state == BS_DEV_CONNECTED && bs_volume_ok();
        lvbt_s.dev_sig = 1 + (unsigned)lvbt_s.cur.state + 4 * (unsigned)lvbt_s.vol_on;
        lvbt_add_row(LVBT_IT_LINK, 0);
        if (lvbt_s.vol_on) {
            lvbt_add_row(LVBT_IT_GAP, 0);
            lvbt_add_row(LVBT_IT_VOL, 0);
        }
        lvbt_add_row(LVBT_IT_GAP, 0);
        lvbt_add_row(LVBT_IT_FORGET, 0);
        lvbt_s.m.title = lvbt_s.dev_title;
        lvbt_s.m.large_title = 0;
        lvbt_s.m.can_edge_pop = 1;
    } else if (lvbt_s.view == BT_SYNC) {
        lvbt_add_row(LVBT_IT_SYNC_SW, 0);
        if (lvbt_s.sync_on) {
            lvbt_add_row(LVBT_IT_HDR_STEP, 0);
            lvbt_add_row(LVBT_IT_STEP_OPT, 0);
            lvbt_add_row(LVBT_IT_STEP_OPT, 1);
        }
        lvbt_add_row(LVBT_IT_SYNC_NOTE, 0);
        lvbt_s.m.title = TR("Sync Volume");
        lvbt_s.m.large_title = 0;
        lvbt_s.m.can_edge_pop = 1;
    } else { /* BT_CODEC */
        for (i = 0; i < 8; ++i) lvbt_add_row(LVBT_IT_CODEC_OPT, (short)i);
        lvbt_s.m.title = TR("Audio Codec");
        lvbt_s.m.large_title = 0;
        lvbt_s.m.can_edge_pop = 1;
    }
    lvbt_s.m.right_kind = 1;
    lvbt_s.m.right_text = (const char *)0;
    lvbt_s.m.count = lvbt_s.nrows;
    lvbt_s.m.item = lvbt_item;
    lvbt_s.m.kb = (const lvk_cfg *)0;
    ++lvbt_s.m.rev;
}

static void lvbt_pop_to_list(void) {
    lvbt_s.view = BT_LIST;
    lvbt_s.next_tick = time_now_ms() + LVBT_TICK_MS;
    lvbt_rebuild();
    lvc_reload(&lvbt_s.m, lvbt_s.list_off, -1);
}

static void lvbt_push_device(const char *mac) {
    lvbt_s.list_off = lvc_off();
    bs_close();
    snprintf(lvbt_s.dev_mac, sizeof lvbt_s.dev_mac, "%s", mac);
    if (!lvbt_dev_read()) {
        lvbt_rebuild();
        lvc_redraw();
        return;
    }
    wf_utf8((const unsigned char *)lvbt_s.cur.name, (unsigned)strlen(lvbt_s.cur.name), lvbt_s.dev_title,
            sizeof lvbt_s.dev_title);
    lvbt_s.view = BT_DEVICE;
    lvbt_s.next_tick = time_now_ms() + LVBT_DEV_TICK_MS;
    lvbt_rebuild();
    lvc_reload(&lvbt_s.m, 0, +1);
}

static void lvbt_push_codec(void) {
    if (bs_init_guard()) return;
    lvbt_s.list_off = lvc_off();
    bs_close();
    lvbt_s.view = BT_CODEC;
    lvbt_rebuild();
    lvc_reload(&lvbt_s.m, 0, +1);
}

static void lvbt_push_sync(void) {
    lvbt_s.list_off = lvc_off();
    bs_close();
    lvbt_s.view = BT_SYNC;
    lvbt_rebuild();
    lvc_reload(&lvbt_s.m, 0, +1);
}

static void lvbt_dev_refresh(void) {
    unsigned sig;
    if (!lvbt_dev_read()) {
        lvbt_pop_to_list();
        return;
    }
    lvbt_s.vol_on = lvbt_s.cur.state == BS_DEV_CONNECTED && bs_volume_ok();
    sig = 1 + (unsigned)lvbt_s.cur.state + 4 * (unsigned)lvbt_s.vol_on;
    if (sig != lvbt_s.dev_sig) {
        lvbt_rebuild();
        lvc_redraw();
    }
}

/* Action handler & lvh_page lifecycle */
static void lvbt_act(int what, int arg) {
    if (lvp_act(what, arg)) return;
    if (what == LVU_BACK || what == LVC_BACK || what == LVC_BACK_POP) {
        if (lvbt_s.view == BT_LIST) {
            bs_close();
            lvh_back();
        } else {
            lvbt_pop_to_list();
        }
        return;
    }
    if (what == LVC_RIGHT) {
        bs_close();
        if (!lvh_player()) m1_open_now_playing();
        return;
    }
    if (what != LVC_TAP || bs_modal()) return;

    {
        int idx = arg & 0xFFF;
        int info = (arg & LVC_INFO_BIT) != 0;
        const lvbt_row *r;
        if (idx < 0 || idx >= lvbt_s.nrows) return;
        r = &lvbt_s.rows[idx];
        switch (r->tag) {
        case LVBT_IT_SWITCH:
            bs_toggle();
            if (!bs_on()) bs_close();
            lvbt_rebuild();
            lvc_redraw();
            break;

        case LVBT_IT_CODEC:
            if (lvbt_s.on) lvbt_push_codec();
            break;

        case LVBT_IT_SYNC:
            if (lvbt_s.on) lvbt_push_sync();
            break;

        case LVBT_IT_SYNC_SW:
            btsync_toggle();
            lvbt_rebuild();
            lvc_redraw();
            break;

        case LVBT_IT_STEP_OPT:
            btsync_set_fine(r->idx != 0);
            lvbt_rebuild();
            lvc_redraw();
            break;

        case LVBT_IT_DEV_PAIRED: {
            char mac[sizeof lvbt_s.dev[0].mac];
            if (!lvbt_s.on || r->idx < 0 || r->idx >= lvbt_s.ndev) break;
            snprintf(mac, sizeof mac, "%s", lvbt_s.dev[r->idx].mac);
            if (info) {
                lvbt_push_device(mac);
            } else {
                bs_link(mac);
                lvbt_rebuild();
                lvc_redraw();
            }
            break;
        }

        case LVBT_IT_DEV_OTHER: {
            char mac[sizeof lvbt_s.dev[0].mac];
            if (!lvbt_s.on || r->idx < 0 || r->idx >= lvbt_s.ndev) break;
            snprintf(mac, sizeof mac, "%s", lvbt_s.dev[r->idx].mac);
            bs_link(mac);
            lvbt_rebuild();
            lvc_redraw();
            break;
        }

        case LVBT_IT_SEARCH:
            if (!lvbt_s.on) break;
            bs_search();
            lvbt_rebuild();
            lvc_redraw();
            break;

        case LVBT_IT_LINK: {
            char mac[sizeof lvbt_s.dev_mac];
            if (lvbt_s.cur.state == BS_DEV_CONNECTING) break;
            snprintf(mac, sizeof mac, "%s", lvbt_s.dev_mac);
            bs_link(mac);
            lvbt_dev_refresh();
            break;
        }

        case LVBT_IT_VOL:
            if (!lvbt_s.vol_on || bs_init_guard()) break;
            bs_volume(info ? 1 : 0);
            lvbt_dev_refresh();
            break;

        case LVBT_IT_FORGET: {
            char mac[sizeof lvbt_s.dev_mac];
            snprintf(mac, sizeof mac, "%s", lvbt_s.dev_mac);
            bs_forget(mac);
            lvbt_dev_refresh();
            break;
        }

        case LVBT_IT_CODEC_OPT:
            if (bs_init_guard()) break;
            bs_codec_set(r->idx);
            lvbt_rebuild();
            lvc_redraw();
            break;
        }
    }
}

static void lvbt_sleep(void) {
    if (bs_scanning()) bs_close();
}

static int lvbt_begin(void *win) {
    memset(&lvbt_s, 0, sizeof lvbt_s);
    lvbt_s.win = win;
    lvbt_s.view = BT_LIST;
    lvbt_s.next_tick = time_now_ms() + LVBT_TICK_MS;
    lvh_on_sleep(lvbt_sleep);
    bs_open();
    lvbt_rebuild();
    lvc_give(&lvbt_s.m, -1);
    return 0;
}

static int lvbt_work(void) {
    unsigned now;
    if (lvp_on()) return lvp_work();
    if (bs_modal()) return 0;
    now = time_now_ms();
    if ((int)(now - lvbt_s.next_tick) < 0) return 0;
    if (lvbt_s.view == BT_LIST) {
        lvbt_s.next_tick = now + LVBT_TICK_MS;
        if ((bs_tick() & BS_T_REBUILD) || lvbt_s.on != bs_on() || lvbt_s.starting != bs_starting() ||
            lvbt_s.scanning != bs_scanning()) {
            lvbt_rebuild();
            lvc_redraw();
            return 1;
        }
    } else if (lvbt_s.view == BT_DEVICE) {
        lvbt_s.next_tick = now + LVBT_DEV_TICK_MS;
        lvbt_dev_refresh();
        return 1;
    } else {
        lvbt_s.next_tick = now + LVBT_DEV_TICK_MS;
        if (!bs_on()) {
            lvbt_pop_to_list();
            return 1;
        }
    }
    return 0;
}

static void lvbt_front(void) {
    if (lvp_front()) return;
    if (lvbt_s.view == BT_DEVICE)
        lvbt_dev_refresh();
    else {
        lvbt_rebuild();
        lvc_redraw();
    }
}

static void lvbt_leave(void) { bs_close(); }

static void lvbt_dark(void) {
    lvp_dark();
    if (bs_scanning()) bs_close();
}

static lvh_park_mode lvbt_park(void) {
    return (lvbt_s.view != BT_LIST || lvp_on()) ? LVH_PARK_INTERNAL : LVH_PARK_READY;
}

static void lvbt_suspend(void) {
    if (lvbt_s.view == BT_LIST) lvbt_s.list_off = lvc_off();
}

static void lvbt_wake(void) {
    lvbt_rebuild();
    lvc_give(&lvbt_s.m, lvbt_s.view == BT_LIST ? lvbt_s.list_off : 0);
}

static void lvbt_end(void) {
    bs_close();
    lvp_drop();
    memset(&lvbt_s, 0, sizeof lvbt_s);
}

static const lvh_page lvbt_page = {
    .name = "bluetooth",
    .view = &lvc_view,
    .begin = lvbt_begin,
    .act = lvbt_act,
    .work = lvbt_work,
    .front = lvbt_front,
    .leave = lvbt_leave,
    .end = lvbt_end,
    .dark = lvbt_dark,
    .park = lvbt_park,
    .suspend = lvbt_suspend,
    .wake = lvbt_wake,
    .player = 1,
};

int lvbt_open(void) { return lvh_open(&lvbt_page); }
