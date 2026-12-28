/* LVGL Wi-Fi settings suite (docs/modules/wifi.md, docs/modules/lvgl.md):
 *   One LVGL window on lvc_view + lvkb with internal sub-views:
 *     WF_LIST  - collapsing large title "Wi-Fi", Wi-Fi switch, connected network, "My Networks",
 *                "Other Networks" with live scan spinner + discovered networks + "Other..."
 *     WF_INFO  - network info (Forget This Network with confirm, Security/IP/Router, Auto-Join / Join)
 *     WF_PASS  - embedded LVGL keyboard (KB_PASSWORD), masked field with eye toggle, error note, connects & saves
 *     WF_OTHER - join hidden network (Name, Security picker row, Password with eye toggle, embedded lvkb)
 *     WF_SEC   - Security picker (None, WPA2/WPA3, WPA3)
 *
 * Preserves 100% of patch/wifipage.c's wpa_supplicant control protocol, config splitting (wf_split),
 * scan/poll cadence, coex/forget/disconnect confirmations, and wrong-password recovery.
 *
 * Copyright (c) 2026 Xin. MIT licence (see LICENSE). */
#include "offsets.inc"
#include "stock.h"
#include "common.h"
#include "home.h"
#include "i18n.h"
#include "wifictl.h"
#include "keyboard.h"
#include "fnv.h"
#include "entries.h"
#include "lvhost.h"
#include "lvwifi.h"

#define LVWI_TICK_MS 250
#define LVWI_POLL 4 /* ticks between STATUS / LIST_NETWORKS (1 s) */
#define LVWI_SCAN_IDLE 48 /* ticks between idle scans (12 s) */
#define LVWI_SCAN_LEN 16 /* ticks a scan's spinner runs (4 s) */
#define LVWI_WANT 80 /* ticks a connect may take (20 s) */
#define LVWI_KNOWN 16
#define LVWI_NETS (WF_MAX + LVWI_KNOWN)
#define LVWI_CONF_MAX 12288
#define LVWI_ROUTE "/proc/net/route"
#define LVWI_ITEMS_MAX 96
#define LVWI_BUFS 8

enum { WF_LIST = 0, WF_INFO, WF_PASS, WF_OTHER, WF_SEC };

enum {
    LVWI_IT_SWITCH = 0,
    LVWI_IT_NET,
    LVWI_IT_HDR_MY,
    LVWI_IT_HDR_NET,
    LVWI_IT_OTHER,
    LVWI_IT_GAP,
    LVWI_IT_FORGET,
    LVWI_IT_INFO_SEC,
    LVWI_IT_INFO_IP,
    LVWI_IT_INFO_GW,
    LVWI_IT_AUTO,
    LVWI_IT_JOIN,
    LVWI_IT_PASS_PROMPT,
    LVWI_IT_PASS_FIELD,
    LVWI_IT_PASS_ERR,
    LVWI_IT_OTH_NAME,
    LVWI_IT_OTH_SEC,
    LVWI_IT_OTH_PASS,
    LVWI_IT_OTH_ERR,
    LVWI_IT_SEC_ROW
};

typedef struct {
    unsigned char tag;
    short idx;
} lvwi_row;

static struct {
    void *win;
    lvc_model m;
    lvk_cfg kb;
    int view;
    int list_off;
    /* Flattened item list for current sub-view */
    lvwi_row rows[LVWI_ITEMS_MAX];
    int nrows;
    /* Transient UTF-8 formatting ring for item() */
    char sbuf[LVWI_BUFS][WF_SSID_MAX * 4 + 4];
    int snext;
    /* Supplicant & scan state (identical to patch/wifipage.c) */
    wf_net scan[LVWI_NETS], known[LVWI_KNOWN], nets[LVWI_NETS + LVWI_KNOWN];
    struct {
        int id;
        unsigned char sec;
    } ksec[LVWI_KNOWN];
    unsigned char offmap[WF_OFF_IDS / 8];
    int snapped;
    int nscan, nknown, n, nsec;
    wf_status st;
    unsigned tick, sig, next_tick;
    int on, alive, caps, cap_sae, cap_owe;
    int scan_t, idle_t;
    int want_id, want_t, cur;
    int modal;
    int want_pw, want_hid, pwhid;
    wf_net pwnet;
    /* WF_INFO state */
    wf_net info_net;
    int info_conn;
    char info_title[WF_SSID_MAX * 4 + 1];
    char info_ip[20], info_gw[20];
    /* WF_PASS state */
    wf_net pass_net;
    char pass_prompt[WF_SSID_MAX * 4 + 120];
    char pass_buf[KB_PASS_MAX + 1];
    int pass_shown, pass_bad, pass_from_info;
    /* WF_OTHER / WF_SEC state */
    unsigned char oth_ssid[KB_MAX + 1];
    unsigned oth_len;
    char oth_pass[KB_PASS_MAX + 1];
    int oth_sec, oth_focus, oth_shown, oth_bad;
    int kb_sync;
} lvwi_s __attribute__((section(".scratch")));

static char *lvwi_str(void) {
    char *b = lvwi_s.sbuf[lvwi_s.snext];
    lvwi_s.snext = (lvwi_s.snext + 1) % LVWI_BUFS;
    b[0] = 0;
    return b;
}

static int lvwi_wifi_on(void) { return *(volatile unsigned char *)WIFI_FLAG != 0; }

static int lvwi_bars(int level) { return level >= 4 ? 3 : level == 3 ? 2 : level > 0 ? 1 : 0; }

static int lvwi_same(const wf_net *a, const wf_net *b) {
    unsigned i;
    if (a->len != b->len) return 0;
    for (i = 0; i < a->len; ++i)
        if (a->ssid[i] != b->ssid[i]) return 0;
    return 1;
}

static int lvwi_yes(const char *text) {
    int yes;
    lvwi_s.modal = 1;
    yes = pod_confirm(text);
    lvwi_s.modal = 0;
    return yes;
}

/* ---------------------------------------------------------------------------
 * Supplicant protocol & config splitting (100% parity with patch/wifipage.c)
 */
static int lvwi_num(const char *cmd) {
    char r[32];
    int n, v = 0, i;
    n = wf_cmd(cmd, r, sizeof r);
    if (n < 1 || r[0] < '0' || r[0] > '9') return -1;
    for (i = 0; i < n && r[i] >= '0' && r[i] <= '9'; ++i) v = v * 10 + (r[i] - '0');
    return v;
}

static int lvwi_ksec(int id) {
    char c[32], r[96];
    int i;
    for (i = 0; i < lvwi_s.nsec; ++i)
        if (lvwi_s.ksec[i].id == id) return lvwi_s.ksec[i].sec;
    snprintf(c, sizeof c, "GET_NETWORK %d key_mgmt", id);
    if (wf_cmd(c, r, sizeof r) < 0) return WF_PSK;
    if (lvwi_s.nsec < LVWI_KNOWN) {
        lvwi_s.ksec[lvwi_s.nsec].id = id;
        lvwi_s.ksec[lvwi_s.nsec].sec = (unsigned char)wf_security_keymgmt(r);
        ++lvwi_s.nsec;
    }
    return wf_security_keymgmt(r);
}

static void lvwi_route(char *out) {
    char *t = calloc(2048, 1);
    int fd, n = -1;
    out[0] = 0;
    if (!t) return;
    fd = open(LVWI_ROUTE, O_RDONLY, 0);
    if (fd >= 0) n = read(fd, t, 2047), close(fd);
    if (n > 0) wf_parse_route(t, out, 20);
    free(t);
}

static int lvwi_files(void) {
    int copy = access(WF_COPY, F_OK) == 0, fd, n, m = 0, r = -1;
    unsigned ns = 0, no = 0, k;
    char *in = calloc(LVWI_CONF_MAX, 4), *stock, *ours, *old;
    if (!in) return -1;
    stock = in + LVWI_CONF_MAX, ours = stock + LVWI_CONF_MAX, old = ours + LVWI_CONF_MAX;
    fd = open(copy ? WF_COPY : WF_CONF, O_RDONLY, 0);
    n = fd >= 0 ? read(fd, in, LVWI_CONF_MAX - 1) : -1;
    if (fd >= 0) close(fd);
    if (n > 0 && n < LVWI_CONF_MAX - 1 && wf_split(in, (unsigned)n, stock, &ns, ours, &no, LVWI_CONF_MAX) == 0 && ns) {
        if (!copy) {
            fd = open(WIFINET_FILE, O_RDONLY, 0);
            m = fd >= 0 ? read(fd, old, LVWI_CONF_MAX - 1) : 0;
            if (fd >= 0) close(fd);
            if (m < 0 || (unsigned)m + no >= LVWI_CONF_MAX) goto out;
            for (k = 0; k < no; ++k) old[(unsigned)m + k] = ours[k];
            old[(unsigned)m + no] = 0;
            ours = old, no += (unsigned)m;
        }
        if ((copy || no) && home_write_atomic(WIFINET_FILE, ours) != 0) goto out;
        if (home_write_atomic(WF_CONF, stock) == 0) r = 0;
    }
out:
    free(in);
    return r;
}

static int lvwi_save(void) {
    if (!wf_ok("SAVE_CONFIG")) return -1;
    return lvwi_files();
}

static int lvwi_prio(void) { return (int)(time((long *)0) / 60); }

static int lvwi_set(int id, const char *key, const char *val) {
    char c[256];
    snprintf(c, sizeof c, "SET_NETWORK %d %s %s", id, key, val);
    return wf_ok(c);
}

static void lvwi_snap_off(void) {
    char r[WF_REPLY];
    lvwi_s.snapped = wf_list_off(r, sizeof r, lvwi_s.offmap) >= 0;
}

static void lvwi_reenable(int sel) {
    char c[40];
    unsigned i;
    if (!lvwi_s.snapped) return;
    wf_ok("ENABLE_NETWORK all");
    for (i = 0; i < WF_OFF_IDS; ++i)
        if ((lvwi_s.offmap[i >> 3] >> (i & 7) & 1) && (int)i != sel) {
            snprintf(c, sizeof c, "DISABLE_NETWORK %u", i);
            wf_ok(c);
        }
}

static int lvwi_join(const unsigned char *ssid, unsigned len, int sec, const char *pass, int hidden) {
    char c[300], hex[WF_SSID_MAX * 2 + 1], q[WF_SAE_MAX + 4];
    int id, ok;
    if ((sec == WF_PSK || sec == WF_TRANS || sec == WF_SAE) && !wf_pass_ok(pass, sec)) return -1;
    id = lvwi_num("ADD_NETWORK");
    if (id < 0) return -1;
    wf_hex(ssid, len, hex);
    ok = lvwi_set(id, "ssid", hex);
    if (hidden && ok) ok = lvwi_set(id, "scan_ssid", "1");
    if (sec == WF_OPEN && ok) ok = lvwi_set(id, "key_mgmt", "NONE");
    if (sec == WF_OWE && ok) ok = lvwi_set(id, "key_mgmt", "OWE") && lvwi_set(id, "ieee80211w", "2");
    if ((sec == WF_PSK || sec == WF_TRANS) && ok) {
        snprintf(q, sizeof q, wf_pass_hex(pass) ? "%s" : "\"%s\"", pass);
        ok = lvwi_set(id, "psk", q);
        if (ok && sec == WF_TRANS && lvwi_s.cap_sae && !wf_pass_hex(pass))
            ok = lvwi_set(id, "key_mgmt", "WPA-PSK SAE") && lvwi_set(id, "ieee80211w", "1");
        else if (ok)
            ok = lvwi_set(id, "key_mgmt", "WPA-PSK");
    }
    if (sec == WF_SAE && ok) {
        snprintf(q, sizeof q, "\"%s\"", pass);
        ok = lvwi_set(id, "sae_password", q) && lvwi_set(id, "key_mgmt", "SAE") && lvwi_set(id, "ieee80211w", "2");
    }
    if (ok) {
        snprintf(q, sizeof q, "%d", lvwi_prio());
        ok = lvwi_set(id, "priority", q);
    }
    if (ok) {
        snprintf(c, sizeof c, "ENABLE_NETWORK %d", id);
        ok = wf_ok(c);
    }
    if (!ok) {
        snprintf(c, sizeof c, "REMOVE_NETWORK %d", id);
        wf_ok(c);
        return -1;
    }
    lvwi_save();
    lvwi_snap_off();
    snprintf(c, sizeof c, "SELECT_NETWORK %d", id);
    if (!wf_ok(c)) {
        snprintf(c, sizeof c, "REMOVE_NETWORK %d", id);
        wf_ok(c);
        lvwi_save();
        return -1;
    }
    lvwi_reenable(id);
    lvwi_s.want_id = id, lvwi_s.want_t = (int)lvwi_s.tick, lvwi_s.want_pw = 0, lvwi_s.want_hid = 0;
    return 0;
}

static int lvwi_join_known(int id) {
    char c[96], q[16];
    snprintf(q, sizeof q, "%d", lvwi_prio());
    lvwi_set(id, "priority", q);
    snprintf(c, sizeof c, "ENABLE_NETWORK %d", id);
    wf_ok(c);
    lvwi_save();
    lvwi_snap_off();
    snprintf(c, sizeof c, "SELECT_NETWORK %d", id);
    if (!wf_ok(c)) return -1;
    lvwi_reenable(id);
    lvwi_s.want_id = id, lvwi_s.want_t = (int)lvwi_s.tick, lvwi_s.want_pw = 0, lvwi_s.want_hid = 0;
    return 0;
}

static int lvwi_can(const wf_net *w) {
    if (w->sec == WF_EAP) {
        pod_toast(TR("Enterprise isn't supported yet"));
        return 0;
    }
    if (w->sec == WF_WEP) {
        pod_toast(TR("WEP isn't supported"));
        return 0;
    }
    if ((w->sec == WF_SAE && !lvwi_s.cap_sae) || (w->sec == WF_OWE && !lvwi_s.cap_owe)) {
        pod_toast(TR("This network isn't supported"));
        return 0;
    }
    return 1;
}

static int lvwi_forget(int id) {
    char c[40];
    if (!lvwi_yes(TR("msg_wificancelsave"))) return 0;
    snprintf(c, sizeof c, "REMOVE_NETWORK %d", id);
    wf_ok(c);
    lvwi_save();
    if (lvwi_s.want_id == id) lvwi_s.want_id = -1;
    lvwi_s.nsec = 0;
    return 1;
}

static void lvwi_caps(void) {
    char r[256];
    int i;
    if (wf_cmd("GET_CAPABILITY key_mgmt", r, sizeof r) < 0) return;
    lvwi_s.cap_sae = 0, lvwi_s.cap_owe = 0;
    for (i = 0; r[i]; ++i) {
        if (r[i] == 'S' && r[i + 1] == 'A' && r[i + 2] == 'E') lvwi_s.cap_sae = 1;
        if (r[i] == 'O' && r[i + 1] == 'W' && r[i + 2] == 'E') lvwi_s.cap_owe = 1;
    }
    lvwi_s.caps = 1;
}

static unsigned lvwi_sig(void) {
    unsigned h = FNV_SEED, i, k;
    h = (h ^ (unsigned)lvwi_s.on ^ (unsigned)(lvwi_s.scan_t >= 0) << 1) * FNV_PRIME;
    h = (h ^ (unsigned)lvwi_s.st.state ^ (unsigned)lvwi_s.st.ip << 4) * FNV_PRIME;
    for (i = 0; lvwi_s.on && i < (unsigned)lvwi_s.n; ++i) {
        const wf_net *w = &lvwi_s.nets[i];
        h = (h ^ (unsigned)w->id) * FNV_PRIME;
        h = (h ^ w->len ^ (unsigned)w->sec << 8 ^ (unsigned)w->level << 12 ^ (unsigned)w->known << 16 ^
             (unsigned)w->current << 17 ^ (unsigned)w->off << 18) *
            FNV_PRIME;
        for (k = 0; k < w->len; ++k) h = (h ^ w->ssid[k]) * FNV_PRIME;
    }
    return h;
}

static void lvwi_info_sync(void) {
    int j;
    if (!lvwi_s.on || !lvwi_s.alive) return;
    for (j = 0; j < lvwi_s.n && !lvwi_same(&lvwi_s.nets[j], &lvwi_s.info_net); ++j) {
    }
    if (j < lvwi_s.n)
        memcpy(&lvwi_s.info_net, &lvwi_s.nets[j], sizeof lvwi_s.info_net);
    else
        lvwi_s.info_net.known = 0, lvwi_s.info_net.current = 0, lvwi_s.info_net.off = 0, lvwi_s.info_net.id = -1,
        lvwi_s.info_net.level = 0;
    lvwi_s.info_conn = lvwi_s.info_net.current && lvwi_s.st.state == WF_ST_CONNECTED && lvwi_s.st.ipaddr[0];
    memset(lvwi_s.info_ip, 0, sizeof lvwi_s.info_ip);
    if (lvwi_s.info_conn) {
        memcpy(lvwi_s.info_ip, lvwi_s.st.ipaddr, sizeof lvwi_s.info_ip - 1);
        lvwi_route(lvwi_s.info_gw);
    } else {
        lvwi_s.info_gw[0] = 0;
    }
}

static void lvwi_merge(void) {
    int i;
    for (i = 0; i < lvwi_s.nscan; ++i) memcpy(&lvwi_s.nets[i], &lvwi_s.scan[i], sizeof lvwi_s.nets[i]);
    lvwi_s.n = lvwi_s.nscan;
    wf_merge(lvwi_s.nets, &lvwi_s.n, WF_MAX, lvwi_s.known, lvwi_s.nknown, lvwi_s.cur);
    if (lvwi_s.view == WF_INFO) lvwi_info_sync();
}

static int lvwi_joining(void) {
    int i;
    if (!lvwi_s.on) return 0;
    for (i = 0; i < lvwi_s.n; ++i)
        if (lvwi_s.nets[i].current && !(lvwi_s.st.state == WF_ST_CONNECTED && lvwi_s.st.ip)) return 1;
    return 0;
}

static void lvwi_push_pass(const wf_net *w, int bad, int from_info);
static void lvwi_push_other(const wf_net *again);
static void lvwi_rebuild(void);

static void lvwi_poll(void) {
    char r[WF_REPLY];
    int i, cur;
    if (!lvwi_s.on) return;
    if (wf_cmd("STATUS", r, sizeof r) < 0) {
        lvwi_s.alive = 0, lvwi_s.caps = 0;
        memset(&lvwi_s.st, 0, sizeof lvwi_s.st);
        lvwi_s.st.id = -1;
        lvwi_s.nknown = 0;
    } else {
        lvwi_s.alive = 1;
        wf_parse_status(r, &lvwi_s.st);
        if (!lvwi_s.caps) lvwi_caps();
        if (wf_cmd("LIST_NETWORKS", r, sizeof r) >= 0) {
            lvwi_s.nknown = wf_parse_list(r, lvwi_s.known, LVWI_KNOWN);
            for (i = 0; i < lvwi_s.nknown; ++i) lvwi_s.known[i].sec = (unsigned char)lvwi_ksec(lvwi_s.known[i].id);
        }
    }
    cur = lvwi_s.st.state >= WF_ST_CONNECTING ? lvwi_s.st.id : -1;
    if (lvwi_s.want_id >= 0) {
        int bad = 0;
        for (i = 0; i < lvwi_s.nknown; ++i)
            if (lvwi_s.known[i].id == lvwi_s.want_id && lvwi_s.known[i].bad) bad = 1;
        if (lvwi_s.st.state == WF_ST_CONNECTED && lvwi_s.st.id == lvwi_s.want_id) {
            lvwi_s.want_id = -1;
            lvwi_s.want_pw = 0;
            lvwi_s.want_hid = 0;
        } else if (bad || lvwi_s.tick - (unsigned)lvwi_s.want_t > LVWI_WANT) {
            int id = lvwi_s.want_id, pw = lvwi_s.want_pw, hid = lvwi_s.want_hid;
            lvwi_s.want_id = -1;
            lvwi_s.want_pw = 0;
            lvwi_s.want_hid = 0;
            if (pw || hid) {
                char c[40];
                snprintf(c, sizeof c, "REMOVE_NETWORK %d", id);
                wf_ok(c);
                lvwi_save();
                lvwi_s.nsec = 0;
            }
            if (pw && lvwi_s.view == WF_LIST && !lvwi_s.modal) {
                if (lvwi_s.pwhid)
                    lvwi_push_other(&lvwi_s.pwnet);
                else
                    lvwi_push_pass(&lvwi_s.pwnet, 1, 0);
            } else {
                pod_toast(TR("Couldn't connect"));
            }
        } else if (cur < 0) {
            cur = lvwi_s.want_id;
        }
    }
    lvwi_s.cur = cur;
    lvwi_merge();
}

static void lvwi_fetch(void) {
    char r[WF_REPLY];
    if (wf_cmd("SCAN_RESULTS", r, sizeof r) < 0) return;
    lvwi_s.nscan = wf_parse_scan(r, lvwi_s.scan, LVWI_NETS);
    lvwi_merge();
}

static void lvwi_scan(void) {
    char r[32];
    lvwi_s.idle_t = 0;
    if (wf_cmd("SCAN", r, sizeof r) < 0) {
        lvwi_s.scan_t = -1;
        lvwi_s.idle_t = LVWI_SCAN_IDLE - 4;
        return;
    }
    lvwi_s.scan_t = 0;
}

static void lvwi_after(void) {
    lvwi_s.scan_t = -1;
    lvwi_s.idle_t = 0;
    lvwi_poll();
    lvwi_rebuild();
    lvc_redraw();
}

/* ---------------------------------------------------------------------------
 * Sub-view model & item builders
 */
static void lvwi_add_row(unsigned char tag, short idx) {
    if (lvwi_s.nrows < LVWI_ITEMS_MAX) {
        lvwi_s.rows[lvwi_s.nrows].tag = tag;
        lvwi_s.rows[lvwi_s.nrows].idx = idx;
        ++lvwi_s.nrows;
    }
}

static int lvwi_oth_name_ok(void) { return lvwi_s.oth_len >= 1 && lvwi_s.oth_len <= WF_SSID_MAX; }

static int lvwi_oth_can_go(void) {
    return lvwi_oth_name_ok() && (!lvwi_s.oth_focus || wf_pass_ok(lvwi_s.oth_pass, lvwi_s.oth_sec));
}

static void lvwi_item(int i, lvc_item *out) {
    const lvwi_row *r;
    if (i < 0 || i >= lvwi_s.nrows) return;
    r = &lvwi_s.rows[i];
    out->key_tag = r->tag;
    switch (r->tag) {
    case LVWI_IT_SWITCH:
        out->kind = LVC_ROW;
        out->title = TR("Wi-Fi");
        out->tail = LVC_TAIL_SWITCH;
        out->val = lvwi_s.on;
        break;

    case LVWI_IT_NET: {
        const wf_net *w;
        char *u;
        int joining, conn, locked, bars;
        if (r->idx < 0 || r->idx >= lvwi_s.n) break;
        w = &lvwi_s.nets[r->idx];
        out->key = w->ssid, out->key_len = w->len, out->key_id = w->id;
        out->key_mode = w->sec | (w->current << 7);
        u = lvwi_str();
        wf_utf8(w->ssid, w->len, u, WF_SSID_MAX * 4 + 1);
        joining = w->current && !(lvwi_s.st.state == WF_ST_CONNECTED && lvwi_s.st.ip);
        conn = w->current && !joining;
        locked = w->sec != WF_OPEN && w->sec != WF_OWE;
        bars = lvwi_bars(w->level);
        out->kind = LVC_ROW;
        out->title = u;
        out->tail = LVC_TAIL_WIFI;
        out->val = (bars & 3) | 4 | (locked ? 8 : 0) | 16 | (conn ? 32 : 0) | (joining ? 64 : 0);
        break;
    }

    case LVWI_IT_HDR_MY:
        out->kind = LVC_HDR;
        out->title = TR("My Networks");
        break;

    case LVWI_IT_HDR_NET:
        out->kind = LVC_HDR;
        out->title = TR("Networks");
        if (lvwi_s.on && lvwi_s.scan_t >= 0) out->flags |= LVC_F_SPIN;
        break;

    case LVWI_IT_OTHER:
        out->kind = LVC_ROW;
        out->title = TR("Other…");
        out->tail = LVC_TAIL_WIFI;
        out->val = 0;
        break;

    case LVWI_IT_GAP:
        out->kind = LVC_GAP;
        break;

    case LVWI_IT_FORGET:
        out->kind = LVC_ROW;
        out->title = TR("Forget This Network");
        out->flags = LVC_F_RED;
        out->tail = LVC_TAIL_NONE;
        break;

    case LVWI_IT_INFO_SEC:
        out->kind = LVC_ROW;
        out->title = TR("Security");
        out->value = TR(wf_sec_label(lvwi_s.info_net.sec));
        out->tail = LVC_TAIL_INFO;
        out->flags = LVC_F_NOTAP;
        break;

    case LVWI_IT_INFO_IP:
        out->kind = LVC_ROW;
        out->title = TR("IP Address");
        out->value = lvwi_s.info_ip;
        out->tail = LVC_TAIL_INFO;
        out->flags = LVC_F_NOTAP;
        break;

    case LVWI_IT_INFO_GW:
        out->kind = LVC_ROW;
        out->title = TR("Router");
        out->value = lvwi_s.info_gw;
        out->tail = LVC_TAIL_INFO;
        out->flags = LVC_F_NOTAP;
        break;

    case LVWI_IT_AUTO:
        out->kind = LVC_ROW;
        out->title = TR("Auto-Join");
        out->tail = LVC_TAIL_SWITCH;
        out->val = !lvwi_s.info_net.off;
        break;

    case LVWI_IT_JOIN:
        out->kind = LVC_ROW;
        out->title = TR("Join");
        out->flags = LVC_F_ACCENT;
        out->tail = LVC_TAIL_NONE;
        break;

    case LVWI_IT_PASS_PROMPT:
        out->kind = LVC_NOTE;
        out->title = lvwi_s.pass_prompt;
        break;

    case LVWI_IT_PASS_FIELD:
        out->kind = LVC_FIELD;
        out->title = "";
        out->sub = TR("Password");
        out->value = lvwi_s.pass_buf;
        out->flags = LVC_F_ACTIVE | LVC_F_PASS | (lvwi_s.pass_shown ? LVC_F_PASS_SHOW : 0);
        break;

    case LVWI_IT_PASS_ERR:
        out->kind = LVC_NOTE;
        out->title = TR("Incorrect password");
        break;

    case LVWI_IT_OTH_NAME:
        out->kind = LVC_FIELD;
        out->title = "";
        out->sub = TR("Network Name");
        out->value = (const char *)lvwi_s.oth_ssid;
        out->flags = lvwi_s.oth_focus == 0 ? LVC_F_ACTIVE : 0;
        break;

    case LVWI_IT_OTH_SEC:
        out->kind = LVC_ROW;
        out->title = TR("Security");
        out->value = TR(lvwi_s.oth_sec == WF_OPEN ? "None" : lvwi_s.oth_sec == WF_TRANS ? "WPA2/WPA3" : "WPA3");
        out->tail = LVC_TAIL_VALUE;
        break;

    case LVWI_IT_OTH_PASS:
        out->kind = LVC_FIELD;
        out->title = "";
        out->sub = TR("Password");
        out->value = lvwi_s.oth_pass;
        out->flags = LVC_F_PASS | (lvwi_s.oth_shown ? LVC_F_PASS_SHOW : 0) | (lvwi_s.oth_focus == 1 ? LVC_F_ACTIVE : 0);
        break;

    case LVWI_IT_OTH_ERR:
        out->kind = LVC_NOTE;
        out->title = TR("Incorrect password");
        break;

    case LVWI_IT_SEC_ROW: {
        static const char *const sec_names[3] = {"None", "WPA2/WPA3", "WPA3"};
        static const int sec_vals[3] = {WF_OPEN, WF_TRANS, WF_SAE};
        int k = r->idx;
        if (k < 0 || k > 2) break;
        out->kind = LVC_ROW;
        out->title = TR(sec_names[k]);
        out->tail = LVC_TAIL_CHECK;
        out->val = lvwi_s.oth_sec == sec_vals[k];
        break;
    }
    }
}

static void lvwi_rebuild(void) {
    int i, cur_idx = -1, my_cnt = 0;
    lvwi_s.nrows = 0;
    lvwi_s.sig = lvwi_sig();
    if (lvwi_s.view == WF_LIST) {
        lvwi_add_row(LVWI_IT_SWITCH, 0);
        if (lvwi_s.on) {
            for (i = 0; i < lvwi_s.n; ++i)
                if (lvwi_s.nets[i].current) {
                    cur_idx = i;
                    break;
                }
            if (cur_idx >= 0) lvwi_add_row(LVWI_IT_NET, (short)cur_idx);
            for (i = 0; i < lvwi_s.n; ++i)
                if (!lvwi_s.nets[i].current && lvwi_s.nets[i].known) ++my_cnt;
            if (my_cnt > 0) {
                lvwi_add_row(LVWI_IT_HDR_MY, 0);
                for (i = 0; i < lvwi_s.n; ++i)
                    if (!lvwi_s.nets[i].current && lvwi_s.nets[i].known) lvwi_add_row(LVWI_IT_NET, (short)i);
            }
            lvwi_add_row(LVWI_IT_HDR_NET, 0);
            for (i = 0; i < lvwi_s.n; ++i)
                if (!lvwi_s.nets[i].current && !lvwi_s.nets[i].known) lvwi_add_row(LVWI_IT_NET, (short)i);
            lvwi_add_row(LVWI_IT_OTHER, 0);
        }
        lvwi_s.m.title = TR("Wi-Fi");
        lvwi_s.m.large_title = 1;
        lvwi_s.m.right_kind = 1;
        lvwi_s.m.can_edge_pop = 0;
        lvwi_s.m.kb = (const lvk_cfg *)0;
    } else if (lvwi_s.view == WF_INFO) {
        if (lvwi_s.info_net.known) {
            lvwi_add_row(LVWI_IT_FORGET, 0);
            lvwi_add_row(LVWI_IT_GAP, 0);
        }
        lvwi_add_row(LVWI_IT_INFO_SEC, 0);
        if (lvwi_s.info_conn) {
            lvwi_add_row(LVWI_IT_INFO_IP, 0);
            if (lvwi_s.info_gw[0]) lvwi_add_row(LVWI_IT_INFO_GW, 0);
        }
        lvwi_add_row(LVWI_IT_GAP, 0);
        if (lvwi_s.info_net.known)
            lvwi_add_row(LVWI_IT_AUTO, 0);
        else
            lvwi_add_row(LVWI_IT_JOIN, 0);
        lvwi_s.m.title = lvwi_s.info_title;
        lvwi_s.m.large_title = 0;
        lvwi_s.m.right_kind = 1;
        lvwi_s.m.can_edge_pop = 1;
        lvwi_s.m.kb = (const lvk_cfg *)0;
    } else if (lvwi_s.view == WF_PASS) {
        lvwi_add_row(LVWI_IT_PASS_PROMPT, 0);
        lvwi_add_row(LVWI_IT_PASS_FIELD, 0);
        if (lvwi_s.pass_bad) lvwi_add_row(LVWI_IT_PASS_ERR, 0);
        lvwi_s.m.title = TR("Enter Password");
        lvwi_s.m.large_title = 0;
        lvwi_s.m.right_kind = 0;
        lvwi_s.m.can_edge_pop = 1;
        lvwi_s.m.kb = &lvwi_s.kb;
    } else if (lvwi_s.view == WF_OTHER) {
        lvwi_add_row(LVWI_IT_OTH_NAME, 0);
        lvwi_add_row(LVWI_IT_GAP, 0);
        lvwi_add_row(LVWI_IT_OTH_SEC, 0);
        if (lvwi_s.oth_sec != WF_OPEN) {
            lvwi_add_row(LVWI_IT_OTH_PASS, 0);
            if (lvwi_s.oth_bad) lvwi_add_row(LVWI_IT_OTH_ERR, 0);
        }
        lvwi_s.m.title = TR("Join Wi-Fi Network");
        lvwi_s.m.large_title = 0;
        lvwi_s.m.right_kind = 0;
        lvwi_s.m.can_edge_pop = 1;
        lvwi_s.m.kb = &lvwi_s.kb;
    } else { /* WF_SEC */
        lvwi_add_row(LVWI_IT_SEC_ROW, 0);
        lvwi_add_row(LVWI_IT_SEC_ROW, 1);
        lvwi_add_row(LVWI_IT_SEC_ROW, 2);
        lvwi_s.m.title = TR("Security");
        lvwi_s.m.large_title = 0;
        lvwi_s.m.right_kind = 0;
        lvwi_s.m.can_edge_pop = 1;
        lvwi_s.m.kb = (const lvk_cfg *)0;
    }
    lvwi_s.m.right_text = (const char *)0;
    lvwi_s.m.count = lvwi_s.nrows;
    lvwi_s.m.item = lvwi_item;
    ++lvwi_s.m.rev;
}

/* ---------------------------------------------------------------------------
 * Sub-view navigation & keyboard binding
 */
static void lvwi_pass_kb(int reinit) {
    unsigned flags = KB_PASSWORD | (lvwi_s.pass_shown ? LVK_NOMASK : 0);
    lvkb_config(&lvwi_s.kb, TR("Password"), TR("Join"), KB_PASS_MAX, flags);
    lvwi_s.kb.go_off = !wf_pass_ok(lvwi_s.pass_buf, lvwi_s.pass_net.sec);
    if (reinit) {
        lvkb_init(&lvwi_s.kb);
        lvkb_set_text(lvwi_s.pass_buf);
    }
}

static void lvwi_oth_kb(int reinit) {
    const char *go = (lvwi_s.oth_focus || lvwi_s.oth_sec == WF_OPEN) ? TR("Join") : TR("Next");
    if (lvwi_s.oth_focus == 0) {
        lvkb_config(&lvwi_s.kb, TR("Network Name"), go, KB_MAX, KB_LITERAL);
    } else {
        unsigned flags = KB_PASSWORD | (lvwi_s.oth_shown ? LVK_NOMASK : 0);
        lvkb_config(&lvwi_s.kb, TR("Password"), go, KB_PASS_MAX, flags);
    }
    lvwi_s.kb.go_off = !lvwi_oth_can_go();
    if (reinit) {
        lvkb_init(&lvwi_s.kb);
        lvkb_set_text(lvwi_s.oth_focus ? lvwi_s.oth_pass : (const char *)lvwi_s.oth_ssid);
    }
}

static void lvwi_wipe_secrets(void) {
    memset(lvwi_s.pass_buf, 0, sizeof lvwi_s.pass_buf);
    memset(lvwi_s.oth_pass, 0, sizeof lvwi_s.oth_pass);
    lvkb_set_text("");
}

static void lvwi_pop_to_list(void) {
    if (lvwi_s.view == WF_PASS || lvwi_s.view == WF_OTHER) lvwi_wipe_secrets();
    lvwi_s.view = WF_LIST;
    lvwi_rebuild();
    lvc_reload(&lvwi_s.m, lvwi_s.list_off, -1);
}

static void lvwi_push_info(const wf_net *w) {
    if (lvwi_s.view == WF_LIST) lvwi_s.list_off = lvc_off();
    memcpy(&lvwi_s.info_net, w, sizeof lvwi_s.info_net);
    wf_utf8(w->ssid, w->len, lvwi_s.info_title, sizeof lvwi_s.info_title);
    lvwi_s.info_conn = 0;
    lvwi_s.info_ip[0] = 0, lvwi_s.info_gw[0] = 0;
    lvwi_s.view = WF_INFO;
    lvwi_info_sync();
    lvwi_rebuild();
    lvc_reload(&lvwi_s.m, 0, +1);
}

static void lvwi_push_pass(const wf_net *w, int bad, int from_info) {
    char u[WF_SSID_MAX * 4 + 1];
    if (lvwi_s.view == WF_LIST) lvwi_s.list_off = lvc_off();
    memcpy(&lvwi_s.pass_net, w, sizeof lvwi_s.pass_net);
    memset(lvwi_s.pass_buf, 0, sizeof lvwi_s.pass_buf);
    lvwi_s.pass_shown = 0;
    lvwi_s.pass_bad = bad;
    lvwi_s.pass_from_info = from_info;
    wf_utf8(w->ssid, w->len, u, sizeof u);
    wk_subst(lvwi_s.pass_prompt, sizeof lvwi_s.pass_prompt, TR("Enter the password for “%s”"), u);
    lvwi_s.view = WF_PASS;
    lvwi_pass_kb(0);
    lvwi_rebuild();
    lvc_reload(&lvwi_s.m, 0, +1);
}

static void lvwi_push_other(const wf_net *again) {
    if (lvwi_s.view == WF_LIST) lvwi_s.list_off = lvc_off();
    memset(lvwi_s.oth_ssid, 0, sizeof lvwi_s.oth_ssid);
    memset(lvwi_s.oth_pass, 0, sizeof lvwi_s.oth_pass);
    lvwi_s.oth_len = 0;
    lvwi_s.oth_sec = WF_TRANS;
    lvwi_s.oth_focus = 0;
    lvwi_s.oth_shown = 0;
    lvwi_s.oth_bad = 0;
    if (again) {
        memcpy(lvwi_s.oth_ssid, again->ssid, again->len);
        lvwi_s.oth_len = again->len;
        lvwi_s.oth_sec = again->sec;
        lvwi_s.oth_focus = again->sec != WF_OPEN ? 1 : 0;
        lvwi_s.oth_bad = 1;
    }
    lvwi_s.view = WF_OTHER;
    lvwi_oth_kb(0);
    lvwi_rebuild();
    lvc_reload(&lvwi_s.m, 0, +1);
    if (lvwi_s.oth_focus == 0 && lvwi_s.oth_len) lvkb_set_text((const char *)lvwi_s.oth_ssid);
}

static void lvwi_push_sec(void) {
    lvwi_s.view = WF_SEC;
    lvwi_rebuild();
    lvc_reload(&lvwi_s.m, 0, +1);
}

static int lvwi_connect(const wf_net *w, int from_info) {
    if (w->known) {
        if (lvwi_join_known(w->id) != 0) pod_toast(TR("Couldn't connect"));
        return 1;
    }
    if (!lvwi_can(w)) return 0;
    if (w->sec != WF_OPEN && w->sec != WF_OWE) {
        lvwi_push_pass(w, 0, from_info);
        return 0;
    }
    if (lvwi_join(w->ssid, w->len, w->sec, "", 0) != 0) pod_toast(TR("Couldn't connect"));
    return 1;
}

static void lvwi_back(void) {
    if (lvwi_s.view == WF_LIST) {
        lvh_back();
    } else if (lvwi_s.view == WF_SEC) {
        lvwi_s.view = WF_OTHER;
        lvwi_oth_kb(0);
        lvwi_rebuild();
        lvc_reload(&lvwi_s.m, 0, -1);
        lvkb_set_text(lvwi_s.oth_focus ? lvwi_s.oth_pass : (const char *)lvwi_s.oth_ssid);
    } else if (lvwi_s.view == WF_PASS && lvwi_s.pass_from_info) {
        lvwi_wipe_secrets();
        lvwi_s.view = WF_INFO;
        lvwi_info_sync();
        lvwi_rebuild();
        lvc_reload(&lvwi_s.m, 0, -1);
    } else {
        lvwi_pop_to_list();
    }
}

/* ---------------------------------------------------------------------------
 * Action & keyboard handlers
 */
static void lvwi_on_kb_change(void) {
    const char *t = lvkb_text();
    unsigned i;
    if (lvwi_s.view == WF_PASS) {
        for (i = 0; t[i] && i < KB_PASS_MAX; ++i) lvwi_s.pass_buf[i] = t[i];
        memset(lvwi_s.pass_buf + i, 0, sizeof lvwi_s.pass_buf - i);
        if (lvwi_s.pass_buf[0] && lvwi_s.pass_bad) {
            lvwi_s.pass_bad = 0;
            lvwi_rebuild();
        }
        lvkb_set_go((const char *)0, wf_pass_ok(lvwi_s.pass_buf, lvwi_s.pass_net.sec));
        lvc_redraw();
    } else if (lvwi_s.view == WF_OTHER) {
        if (lvwi_s.oth_focus) {
            for (i = 0; t[i] && i < KB_PASS_MAX; ++i) lvwi_s.oth_pass[i] = t[i];
            memset(lvwi_s.oth_pass + i, 0, sizeof lvwi_s.oth_pass - i);
            if (lvwi_s.oth_pass[0] && lvwi_s.oth_bad) {
                lvwi_s.oth_bad = 0;
                lvwi_rebuild();
            }
        } else {
            for (i = 0; t[i] && i < KB_MAX; ++i) lvwi_s.oth_ssid[i] = (unsigned char)t[i];
            lvwi_s.oth_len = i;
            memset(lvwi_s.oth_ssid + i, 0, sizeof lvwi_s.oth_ssid - i);
        }
        lvkb_set_go((lvwi_s.oth_focus || lvwi_s.oth_sec == WF_OPEN) ? TR("Join") : TR("Next"), lvwi_oth_can_go());
        lvc_redraw();
    }
}

static void lvwi_on_kb_go(void) {
    if (lvwi_s.modal) return;
    if (lvwi_s.view == WF_PASS) {
        char pass[KB_PASS_MAX + 1];
        unsigned i;
        int r;
        const char *t = lvkb_text();
        if (!wf_pass_ok(t, lvwi_s.pass_net.sec)) return;
        for (i = 0; t[i] && i < KB_PASS_MAX; ++i) pass[i] = t[i];
        pass[i] = 0;
        r = lvwi_join(lvwi_s.pass_net.ssid, lvwi_s.pass_net.len, lvwi_s.pass_net.sec, pass, 0);
        memset(pass, 0, sizeof pass);
        if (r != 0) {
            pod_toast(TR("Couldn't connect"));
            return;
        }
        lvwi_s.want_pw = 1;
        memcpy(&lvwi_s.pwnet, &lvwi_s.pass_net, sizeof lvwi_s.pwnet);
        lvwi_s.pwhid = 0;
        lvwi_pop_to_list();
        lvwi_after();
    } else if (lvwi_s.view == WF_OTHER) {
        wf_net w;
        if (!lvwi_oth_can_go()) return;
        if (!lvwi_s.oth_focus && lvwi_s.oth_sec != WF_OPEN) {
            lvwi_s.oth_focus = 1;
            lvwi_oth_kb(1);
            lvwi_rebuild();
            lvc_redraw();
            return;
        }
        memset(&w, 0, sizeof w);
        memcpy(w.ssid, lvwi_s.oth_ssid, lvwi_s.oth_len);
        w.len = (unsigned char)lvwi_s.oth_len;
        w.sec = (unsigned char)lvwi_s.oth_sec;
        w.id = -1;
        if (!lvwi_can(&w)) return;
        if (lvwi_join(w.ssid, w.len, lvwi_s.oth_sec, lvwi_s.oth_sec == WF_OPEN ? "" : lvwi_s.oth_pass, 1) != 0) {
            pod_toast(TR("Couldn't connect"));
            return;
        }
        if (lvwi_s.oth_sec == WF_OPEN)
            lvwi_s.want_hid = 1;
        else
            lvwi_s.want_pw = 1;
        memcpy(&lvwi_s.pwnet, &w, sizeof lvwi_s.pwnet);
        lvwi_s.pwhid = 1;
        lvwi_pop_to_list();
        lvwi_after();
    }
}

static void lvwi_on_switch(void) {
    if (lvwi_s.modal) return;
    if (!lvwi_wifi_on() && *(volatile unsigned char *)BT_FLAG && !lvwi_yes(TR("msg_wifi_open"))) return;
    wifi_switch(1);
    lvwi_s.on = lvwi_wifi_on();
    lvwi_s.alive = 0, lvwi_s.caps = 0, lvwi_s.nscan = 0, lvwi_s.nknown = 0, lvwi_s.n = 0, lvwi_s.nsec = 0;
    lvwi_s.want_id = -1, lvwi_s.cur = -1, lvwi_s.scan_t = -1, lvwi_s.idle_t = 0;
    memset(&lvwi_s.st, 0, sizeof lvwi_s.st);
    lvwi_s.st.id = -1;
    lvwi_rebuild();
    lvc_redraw();
}

static void lvwi_act(int what, int arg) {
    if (lvp_act(what, arg)) return;
    if (what == LVU_BACK || what == LVC_BACK || what == LVC_BACK_POP) {
        lvwi_back();
        return;
    }
    if (what == LVC_RIGHT) {
        if (!lvh_player()) m1_open_now_playing();
        return;
    }
    if (what == LVK_CHANGE) {
        lvwi_on_kb_change();
        return;
    }
    if (what == LVK_GO) {
        lvwi_on_kb_go();
        return;
    }
    if (what == LVK_HIDE) return;
    if (what != LVC_TAP || lvwi_s.modal) return;

    {
        int idx = arg & 0xFFF;
        int info = (arg & LVC_INFO_BIT) != 0;
        int eye = (arg & LVC_EYE_BIT) != 0;
        const lvwi_row *r;
        if (idx < 0 || idx >= lvwi_s.nrows) return;
        r = &lvwi_s.rows[idx];
        switch (r->tag) {
        case LVWI_IT_SWITCH:
            lvwi_on_switch();
            break;

        case LVWI_IT_NET: {
            wf_net w;
            if (!lvwi_s.on || r->idx < 0 || r->idx >= lvwi_s.n) break;
            memcpy(&w, &lvwi_s.nets[r->idx], sizeof w);
            if (info) {
                lvwi_push_info(&w);
            } else if (w.current && lvwi_s.st.state >= WF_ST_CONNECTING) {
                if (!lvwi_yes(TR("msg_wifidisconnect"))) break;
                wf_ok("DISCONNECT");
                lvwi_s.want_id = -1;
                lvwi_after();
            } else if (lvwi_connect(&w, 0)) {
                lvwi_after();
            }
            break;
        }

        case LVWI_IT_OTHER:
            if (lvwi_s.on) lvwi_push_other((const wf_net *)0);
            break;

        case LVWI_IT_FORGET:
            if (!lvwi_s.info_net.known) break;
            if (lvwi_forget(lvwi_s.info_net.id)) {
                lvwi_pop_to_list();
                lvwi_after();
            }
            break;

        case LVWI_IT_AUTO: {
            char c[40];
            if (!lvwi_s.info_net.known) break;
            snprintf(c, sizeof c, lvwi_s.info_net.off ? "ENABLE_NETWORK %d" : "DISABLE_NETWORK %d", lvwi_s.info_net.id);
            if (wf_ok(c)) lvwi_save();
            if (lvwi_s.info_net.off == 0 && lvwi_s.want_id == lvwi_s.info_net.id) lvwi_s.want_id = -1;
            lvwi_poll();
            lvwi_rebuild();
            lvc_redraw();
            break;
        }

        case LVWI_IT_JOIN: {
            wf_net w;
            if (lvwi_s.info_net.known) break;
            memcpy(&w, &lvwi_s.info_net, sizeof w);
            if (lvwi_connect(&w, 1)) {
                lvwi_pop_to_list();
                lvwi_after();
            }
            break;
        }

        case LVWI_IT_PASS_FIELD:
            if (eye) {
                lvwi_s.pass_shown = !lvwi_s.pass_shown;
                lvwi_pass_kb(1);
                lvwi_rebuild();
                lvc_redraw();
            }
            break;

        case LVWI_IT_OTH_NAME:
            if (lvwi_s.oth_focus != 0) {
                lvwi_s.oth_focus = 0;
                lvwi_oth_kb(1);
                lvwi_rebuild();
                lvc_redraw();
            }
            break;

        case LVWI_IT_OTH_SEC:
            lvwi_push_sec();
            break;

        case LVWI_IT_OTH_PASS:
            if (eye) {
                lvwi_s.oth_shown = !lvwi_s.oth_shown;
                if (lvwi_s.oth_focus == 1) lvwi_oth_kb(1);
                lvwi_rebuild();
                lvc_redraw();
            } else if (lvwi_s.oth_focus != 1 && lvwi_s.oth_sec != WF_OPEN) {
                lvwi_s.oth_focus = 1;
                lvwi_oth_kb(1);
                lvwi_rebuild();
                lvc_redraw();
            }
            break;

        case LVWI_IT_SEC_ROW: {
            static const int sec_vals[3] = {WF_OPEN, WF_TRANS, WF_SAE};
            wf_net w;
            if (r->idx < 0 || r->idx > 2) break;
            memset(&w, 0, sizeof w);
            w.sec = (unsigned char)sec_vals[r->idx];
            w.id = -1;
            if (!lvwi_can(&w)) break;
            lvwi_s.oth_sec = w.sec;
            if (lvwi_s.oth_sec == WF_OPEN && lvwi_s.oth_focus) lvwi_s.oth_focus = 0;
            lvwi_s.view = WF_OTHER;
            lvwi_oth_kb(0);
            lvwi_rebuild();
            lvc_reload(&lvwi_s.m, 0, -1);
            lvkb_set_text(lvwi_s.oth_focus ? lvwi_s.oth_pass : (const char *)lvwi_s.oth_ssid);
            break;
        }
        }
    }
}

/* ---------------------------------------------------------------------------
 * Lifecycle callbacks (lvh_page)
 */
static int lvwi_begin(void *win) {
    memset(&lvwi_s, 0, sizeof lvwi_s);
    lvwi_s.win = win;
    lvwi_s.view = WF_LIST;
    lvwi_s.want_id = -1, lvwi_s.cur = -1, lvwi_s.scan_t = -1;
    lvwi_s.st.id = -1;
    lvwi_s.on = lvwi_wifi_on();
    lvwi_s.next_tick = time_now_ms() + LVWI_TICK_MS;
    if (lvwi_s.on) {
        lvwi_poll();
        if (lvwi_s.alive) {
            lvwi_fetch();
            lvwi_scan();
        }
    }
    lvwi_rebuild();
    lvc_give(&lvwi_s.m, -1);
    return 0;
}

static int lvwi_work(void) {
    unsigned now;
    int on, changed = 0;
    if (lvp_on()) return lvp_work();
    if (lvwi_s.modal) return 0;
    now = time_now_ms();
    if ((int)(now - lvwi_s.next_tick) < 0) return 0;
    lvwi_s.next_tick = now + LVWI_TICK_MS;
    ++lvwi_s.tick;

    on = lvwi_wifi_on();
    if (on != lvwi_s.on) {
        lvwi_s.on = on;
        lvwi_s.alive = 0, lvwi_s.caps = 0, lvwi_s.nscan = 0, lvwi_s.nknown = 0, lvwi_s.n = 0, lvwi_s.nsec = 0;
        lvwi_s.want_id = -1, lvwi_s.cur = -1, lvwi_s.scan_t = -1, lvwi_s.idle_t = 0;
        memset(&lvwi_s.st, 0, sizeof lvwi_s.st);
        lvwi_s.st.id = -1;
        if (!lvwi_s.on && lvwi_s.view != WF_LIST) {
            lvwi_pop_to_list();
            return 1;
        }
        changed = 1;
    }
    if (!lvwi_s.on) {
        if (changed) lvwi_rebuild(), lvc_redraw();
        return changed;
    }

    if (lvwi_s.scan_t >= 0) {
        ++lvwi_s.scan_t;
        if (lvwi_s.scan_t == LVWI_SCAN_LEN / 2) lvwi_fetch();
        if (lvwi_s.scan_t >= LVWI_SCAN_LEN) {
            lvwi_fetch();
            lvwi_s.scan_t = -1;
            lvwi_s.idle_t = 0;
            changed = 1;
        }
    } else if (++lvwi_s.idle_t >= LVWI_SCAN_IDLE && lvwi_s.view == WF_LIST && lvwi_s.st.state != WF_ST_CONNECTING &&
               lvwi_s.want_id < 0) {
        lvwi_scan();
        changed = 1;
    }

    if (lvwi_s.tick % LVWI_POLL == 0) {
        int was = lvwi_s.alive;
        lvwi_poll();
        if (lvwi_s.alive && !was) {
            lvwi_scan();
            lvwi_fetch();
        } else if (lvwi_s.alive && lvwi_joining() && lvwi_s.scan_t < 0) {
            lvwi_fetch();
        }
    }

    if (changed || lvwi_sig() != lvwi_s.sig) {
        lvwi_rebuild();
        lvc_redraw();
        return 1;
    }
    return 0;
}

static void lvwi_front(void) {
    if (lvp_front()) return;
    if (lvwi_s.kb_sync) {
        lvwi_s.kb_sync = 0;
        if (lvwi_s.view == WF_PASS)
            lvkb_set_text(lvwi_s.pass_buf);
        else if (lvwi_s.view == WF_OTHER)
            lvkb_set_text(lvwi_s.oth_focus ? lvwi_s.oth_pass : (const char *)lvwi_s.oth_ssid);
        lvc_redraw();
    }
    lvwi_s.idle_t = LVWI_SCAN_IDLE - 4;
    lvwi_s.next_tick = time_now_ms();
}

static void lvwi_leave(void) {
    if (lvwi_s.view == WF_PASS || lvwi_s.view == WF_OTHER) lvwi_wipe_secrets();
}

static void lvwi_dark(void) {
    lvp_dark();
    if (!lvwi_s.on || lvwi_s.modal) return;
    if (lvwi_s.want_id >= 0 || lvwi_joining()) {
        ++lvwi_s.tick;
        if (lvwi_s.tick % LVWI_POLL == 0) lvwi_poll();
    }
}

static lvh_park_mode lvwi_park(void) { return lvwi_s.view != WF_LIST || lvp_on() ? LVH_PARK_INTERNAL : LVH_PARK_READY; }

static void lvwi_suspend(void) {
    if (lvwi_s.view == WF_LIST) lvwi_s.list_off = lvc_off();
}

static void lvwi_wake(void) {
    lvwi_rebuild();
    lvc_give(&lvwi_s.m, lvwi_s.view == WF_LIST ? lvwi_s.list_off : 0);
    if (lvwi_s.view == WF_PASS || lvwi_s.view == WF_OTHER) lvwi_s.kb_sync = 1;
}

static void lvwi_end(void) {
    lvp_drop();
    memset(&lvwi_s, 0, sizeof lvwi_s);
}

static const lvh_page lvwi_page = {
    .name = "wifi",
    .view = &lvc_view,
    .begin = lvwi_begin,
    .act = lvwi_act,
    .work = lvwi_work,
    .front = lvwi_front,
    .leave = lvwi_leave,
    .end = lvwi_end,
    .dark = lvwi_dark,
    .park = lvwi_park,
    .suspend = lvwi_suspend,
    .wake = lvwi_wake,
    .player = 1,
};

int lvwifi_open(void) { return lvh_open(&lvwi_page); }
