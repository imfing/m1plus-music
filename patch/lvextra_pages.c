/* LVGL extra card pages on lvc_view (patch/lvgl/lvcard.c, patch/lvgl/lvcard_extra.c):
 *   - lvbh_open        : Battery History (Since Last Charge, 48-bar level chart, 24-bar activity chart)
 *   - lvplcover_open   : Playlist Cover (6-style progressive thumbnails + Name on Cover)
 *   - lvlockwp_open    : Lock Screen Wallpaper (3-column portrait thumbnails + Custom Wallpaper reader)
 *   - lvupdate_open    : Software Update (Hero status, Check/Download/Install pill, progress bar, Release Notes)
 *   - lvtext_open      : Reusable scrollable text reader (chunked LVC_TEXT paragraphs/lines)
 *   - lvradioinfo_open : Radio Station Info (metadata cards, wrapped URLs, live Status + ICY polling)
 *   - lvsonginfo_open  : Song Info (cover and names, probed audio details card, wrapped Location card)
 *   - lvcovlist_open   : Cover lists (No Art / Missing Covers) & Unsupported Files list */
#include "offsets.inc"
#include "stock.h"
#include "common.h"
#include "home.h"
#include "palette.h"
#include "i18n.h"
#include "entries.h"
#include "durations.h"
#include "podcasts.h"
#include "batthist.h"
#include "plcover.h"
#include "covercache.h"
#include "pccover.h"
#include "grid.h"
#include "pcjson.h"
#include "pcnet.h"
#include "upver.h"
#include "shot.h"
#include "radio.h"
#include "songinfo.h"
#include "tdapi.h"
#include "tdsrc.h"
#include "lvhost.h"
#include "lvextra_pages.h"
#include "lvconfirm.h"

/* Shared helpers (string substitution, corner rounding, portrait area-average decode) */
static void lvx_subst(char *out, unsigned size, const char *tpl, const char *val) {
    unsigned o = 0;
    if (!size) return;
    if (!tpl) {
        out[0] = 0;
        return;
    }
    if (!val) val = "";
    while (*tpl && o + 1 < size) {
        if (tpl[0] == '%' && tpl[1] == 's') {
            const char *v = val;
            while (*v && o + 1 < size) out[o++] = *v++;
            tpl += 2;
        } else {
            out[o++] = *tpl++;
        }
    }
    out[o] = 0;
}

static void lvx_round_rect(unsigned *px, int w, int h, int r) {
    const unsigned char *tab;
    int k, x, y;
    if (r <= 0 || w < 2 * r || h < 2 * r || !(tab = m1_corner_tab((unsigned)r))) return;
    for (k = 0; k < 4; ++k)
        for (y = 0; y < r; ++y)
            for (x = 0; x < r; ++x) {
                unsigned *p = px + (k & 2 ? h - 1 - y : y) * w + (k & 1 ? w - 1 - x : x);
                *p = (*p & 0xffffffu) | (255u - tab[y * r + x]) << 24;
            }
}

/* The no-cover tile, side x side. */
static void lvx_placeholder(void *win, unsigned *buf, int side) {
    int j;
    if (win && cc_decode(win, GRID_PLACEHOLDER, 0, (unsigned)side, 1, buf)) return;
    for (j = 0; j < side * side; ++j) buf[j] = GRID_GREY;
}

typedef struct {
    unsigned *out;
    unsigned row, tw, th;
} lvx_ar_ctx;

static void lvx_ar_emit(void *user, const unsigned char *rgb) {
    lvx_ar_ctx *c = (lvx_ar_ctx *)user;
    unsigned *dst, x;
    if (c->row >= c->th) return;
    dst = c->out + c->row * c->tw;
    for (x = 0; x < c->tw; ++x)
        dst[x] = (unsigned)rgb[3 * x] | (unsigned)rgb[3 * x + 1] << 8 | (unsigned)rgb[3 * x + 2] << 16 | 0xff000000u;
    ++c->row;
}

/* Decode an image (resource name or "file://...") to tw x th RGBA8888 with rounded corners. 1 on success. */
static int lvx_decode_rect(void *win, const char *url, unsigned tw, unsigned th, int r, unsigned *out) {
    static const unsigned char at[4][4] = BITMAP_RGBA_AT;
    unsigned bitmap[32];
    unsigned iw, ih, format, stride, y;
    const unsigned char *data;
    ar_t *ar;
    lvx_ar_ctx ctx;
    int ok = 0;
    if (!win || !url || !*url || !out) return 0;
    if (url[0] == 'f' && url[1] == 'i' && url[2] == 'l' && url[3] == 'e' && url[4] == ':' && url[5] == '/' &&
        url[6] == '/' && pv_decode_rect_jpeg(url + 7, tw, th, out)) {
        lvx_round_rect(out, (int)tw, (int)th, r);
        return 1;
    }
    memset(bitmap, 0, sizeof bitmap);
    if (widget_load_image(win, url, bitmap)) return 0;
    iw = bitmap[0], ih = bitmap[1];
    format = (unsigned)(*(unsigned short *)((char *)bitmap + BITMAP_FORMAT)) - 1u;
    data = format < 4 && iw && ih && iw <= 4096 && ih <= 4096 ? bitmap_lock_buffer_for_read(bitmap)
                                                              : (const unsigned char *)0;
    if (data) {
        stride = bitmap_get_line_length(bitmap);
        ar = calloc(1, sizeof *ar);
        if (ar && ar_init(ar, iw, ih, tw, th)) {
            ctx.out = out, ctx.row = 0, ctx.tw = tw, ctx.th = th;
            for (y = 0; y < ih; ++y)
                ar_push(ar, data + y * stride, 4, at[format][0], at[format][1], at[format][2], at[format][3],
                        lvx_ar_emit, &ctx);
            if (ctx.row == th) {
                lvx_round_rect(out, (int)tw, (int)th, r);
                ok = 1;
            }
        }
        free(ar);
        bitmap_unlock_buffer(bitmap);
    }
    widget_unload_image(win, bitmap);
    return ok;
}

/* 1. Battery History (lvbh_open) */
static struct {
    void *win;
    lvc_model m;
    int off;
    int mode; /* 0 off, 1 on/empty, 2 data */
    int has_sum;
    unsigned seq;
    struct bh_view v;
    lvc_bhsum_data sum;
    lvc_bhlvl_data lvl;
    lvc_bhact_data act;
    char cap[96], total[32], pct_left[32];
    char row_dur[3][40];
    char hlab[4][12];
    char ylab[2][16];
    char lvl_sel[64], act_sel[64];
} lvbh __attribute__((section(".scratch")));

static int lvbh_has(const struct bh_bucket *k) { return !(k->flags & BH_F_GAP); }

static void lvbh_dur(char *out, unsigned size, unsigned secs) {
    unsigned m = (secs + 30) / 60;
    if (m >= 60 && m % 60)
        pc_fmt2(out, size, TR("%d h %d min"), m / 60, m % 60);
    else if (m >= 60)
        pc_fmt(out, size, TR("%d h"), m / 60);
    else
        pc_fmt(out, size, TR("%d min"), m);
}

static void lvbh_clock(char *out, unsigned size, long t) {
    const int *tm = localtime(&t);
    int h = tm ? tm[2] : 0, m = tm ? tm[1] : 0;
    if (dt_24h())
        snprintf(out, size, "%02d:%02d", h, m);
    else
        snprintf(out, size, "%d:%02d %s", h % 12 ? h % 12 : 12, m, h < 12 ? "AM" : "PM");
}

static long lvbh_date(long t, long *d) {
    const int *tm = localtime(&t);
    if (!tm) return -1;
    *d = (long)(tm[5] + 1900) * 10000 + (tm[4] + 1) * 100 + tm[3];
    return (long)tm[2] * 3600 + tm[1] * 60 + tm[0];
}

static void lvbh_when(char *out, unsigned size, long t, long now) {
    long dt, dn, dy, sod = lvbh_date(now, &dn);
    char clock[16];
    lvbh_clock(clock, sizeof clock, t);
    if (lvbh_date(t, &dt) < 0 || sod < 0 || lvbh_date(now - sod - 43200, &dy) < 0 || dt == dn)
        snprintf(out, size, "%s", clock);
    else if (dt == dy)
        dur_subst(out, size, TR("yesterday %s"), 0, clock, (const char *)0);
    else
        snprintf(out, size, "%02d-%02d %s", (int)(dt / 100 % 100), (int)(dt % 100), clock);
}

static void lvbh_fmt_lvl_sel(int idx) {
    if (idx < 0 || idx >= 48) {
        lvbh.lvl.sel = -1;
        lvbh.lvl.sel_text = "";
        return;
    }
    lvbh.lvl.sel = idx;
    {
        long t = ((long)lvbh.v.head - (BH_BUCKETS - 1) + 2 * idx + 1) * BH_SECS;
        char clk[16];
        int lv = (int)lvbh.lvl.level[idx];
        lvbh_clock(clk, sizeof clk, t);
        if (lv < 0)
            snprintf(lvbh.lvl_sel, sizeof lvbh.lvl_sel, "%s \xc2\xb7 --", clk);
        else if (lvbh.lvl.chg[idx])
            snprintf(lvbh.lvl_sel, sizeof lvbh.lvl_sel, "%s \xc2\xb7 %d%% \xc2\xb7 %s", clk, lv, TR("Charging"));
        else
            snprintf(lvbh.lvl_sel, sizeof lvbh.lvl_sel, "%s \xc2\xb7 %d%%", clk, lv);
        lvbh.lvl.sel_text = lvbh.lvl_sel;
    }
}

static void lvbh_fmt_act_sel(int idx) {
    if (idx < 0 || idx >= 24) {
        lvbh.act.sel = -1;
        lvbh.act.sel_text = "";
        return;
    }
    lvbh.act.sel = idx;
    {
        long t = ((long)lvbh.v.head - (BH_BUCKETS - 1) + 4 * idx) * BH_SECS;
        char hr[16], d_on[20], d_pl[20];
        lvbh_clock(hr, sizeof hr, t);
        lvbh_dur(d_on, sizeof d_on, lvbh.act.scr_on[idx]);
        lvbh_dur(d_pl, sizeof d_pl, lvbh.act.play_off[idx]);
        snprintf(lvbh.act_sel, sizeof lvbh.act_sel, "%s \xc2\xb7 %s / %s", hr, d_on, d_pl);
        lvbh.act.sel_text = lvbh.act_sel;
    }
}

static void lvbh_refresh(void) {
    int i, j, m, k;
    int prev_lvl_sel = lvbh.lvl.sel, prev_act_sel = lvbh.act.sel;
    lvbh.seq = bh_seq();
    lvbh.mode = 0;
    lvbh.has_sum = 0;
    memset(&lvbh.v, 0, sizeof lvbh.v);
    if (bh_setting()) {
        if (bh_snapshot(&lvbh.v)) {
            lvbh.mode = 1;
            for (i = 0; i < BH_BUCKETS - 1; ++i)
                if (lvbh_has(&lvbh.v.b[i])) {
                    lvbh.mode = 2;
                    break;
                }
        } else {
            lvbh.mode = 1;
        }
    }

    if (lvbh.mode == 2) {
        const struct bh_view *v = &lvbh.v;
        long now = time((long *)0);

        /* 4 evenly spaced x-axis labels (at bucket 0, 24, 48, 72) */
        for (k = 0; k < 4; ++k) {
            long tk = ((long)v->head - (BH_BUCKETS - 1) + k * 24) * BH_SECS;
            lvbh_clock(lvbh.hlab[k], sizeof lvbh.hlab[k], tk);
            lvbh.lvl.hour_lab[k] = lvbh.hlab[k];
            lvbh.act.hour_lab[k] = lvbh.hlab[k];
        }

        /* Since Last Charge summary */
        lvbh.has_sum = v->unplug_at != 0;
        if (lvbh.has_sum) {
            char when[40], lvl[8], d[24];
            unsigned rest = v->sc_total > v->sc_on + v->sc_play ? v->sc_total - v->sc_on - v->sc_play : 0;
            lvbh_when(when, sizeof when, v->unplug_at, now);
            snprintf(lvl, sizeof lvl, "%u%%", v->unplug_lvl);
            if (v->chg) {
                snprintf(lvl, sizeof lvl, "%u%%", v->level);
                if (v->level <= 100)
                    dur_subst(lvbh.cap, sizeof lvbh.cap, TR("Charging, %s"), 0, lvl, (const char *)0);
                else
                    snprintf(lvbh.cap, sizeof lvbh.cap, "%s", TR("Charging"));
            } else if (v->unplug_lvl <= 100) {
                dur_subst(lvbh.cap, sizeof lvbh.cap,
                          v->since_on ? TR("Recording since %s, %s") : TR("Unplugged %s, %s"), 0, when, lvl);
            } else {
                dur_subst(lvbh.cap, sizeof lvbh.cap, v->since_on ? TR("Recording since %s") : TR("Unplugged %s"), 0,
                          when, (const char *)0);
            }
            lvbh_dur(lvbh.total, sizeof lvbh.total, v->sc_total);
            lvbh.pct_left[0] = 0;
            if (v->level <= 100) {
                snprintf(lvl, sizeof lvl, "%u%%", v->level);
                dur_subst(lvbh.pct_left, sizeof lvbh.pct_left, TR("%s left"), 0, lvl, (const char *)0);
            }
            lvbh.sum.caption = lvbh.cap;
            lvbh.sum.total = lvbh.total;
            lvbh.sum.pct_left = lvbh.pct_left;
            lvbh.sum.row_name[0] = TR("Screen On");
            lvbh.sum.row_name[1] = TR("Playing, Screen Off");
            lvbh.sum.row_name[2] = TR("Standby");
            lvbh.sum.secs[0] = v->sc_on;
            lvbh.sum.secs[1] = v->sc_play;
            lvbh.sum.secs[2] = rest;

            lvbh_dur(d, sizeof d, v->sc_on);
            snprintf(lvbh.row_dur[0], sizeof lvbh.row_dur[0], "%s \xc2\xb7 ~%u%%", d, v->sc_d_on);
            lvbh_dur(d, sizeof d, v->sc_play);
            snprintf(lvbh.row_dur[1], sizeof lvbh.row_dur[1], "%s \xc2\xb7 ~%u%%", d, v->sc_d_play);
            lvbh_dur(d, sizeof d, rest);
            snprintf(lvbh.row_dur[2], sizeof lvbh.row_dur[2], "%s \xc2\xb7 ~%u%%", d, v->sc_d_idle);
            for (k = 0; k < 3; ++k) lvbh.sum.row_dur[k] = lvbh.row_dur[k];
        }

        /* 48-bar level chart */
        for (j = 0; j < 48; ++j) {
            const struct bh_bucket *e = &v->b[2 * j], *l = &v->b[2 * j + 1];
            int lv = lvbh_has(l) && l->level <= 100 ? l->level : lvbh_has(e) && e->level <= 100 ? e->level : -1;
            int chg = (lvbh_has(e) && (e->flags & BH_F_CHG)) || (lvbh_has(l) && (l->flags & BH_F_CHG));
            lvbh.lvl.level[j] = (signed char)lv;
            lvbh.lvl.chg[j] = (unsigned char)chg;
        }
        lvbh_fmt_lvl_sel(prev_lvl_sel);

        /* 24-bar hourly activity chart */
        for (m = 0; m < 24; ++m) {
            unsigned on = 0, play = 0;
            for (i = 4 * m; i < 4 * m + 4; ++i)
                if (lvbh_has(&v->b[i])) on += v->b[i].on * 8u, play += v->b[i].play * 8u;
            lvbh.act.scr_on[m] = (unsigned short)(on > 3600u ? 3600u : on);
            lvbh.act.play_off[m] = (unsigned short)(play > 3600u ? 3600u : play);
        }
        pc_fmt(lvbh.ylab[0], sizeof lvbh.ylab[0], TR("%dm"), 60);
        pc_fmt(lvbh.ylab[1], sizeof lvbh.ylab[1], TR("%dm"), 30);
        lvbh.act.y_lab[0] = lvbh.ylab[0];
        lvbh.act.y_lab[1] = lvbh.ylab[1];
        lvbh.act.leg_on = TR("Screen On");
        lvbh.act.leg_play = TR("Playing, Screen Off");
        lvbh_fmt_act_sel(prev_act_sel);
    } else {
        lvbh.lvl.sel = -1, lvbh.lvl.sel_text = "";
        lvbh.act.sel = -1, lvbh.act.sel_text = "";
    }

    /* Update model item count */
    lvbh.m.title = TR("Battery History");
    lvbh.m.large_title = 1;
    lvbh.m.right_kind = 1;
    lvbh.m.right_text = (const char *)0;
    if (lvbh.mode == 0)
        lvbh.m.count = 2;
    else if (lvbh.mode == 1)
        lvbh.m.count = 3;
    else
        lvbh.m.count = lvbh.has_sum ? 9 : 6;
    ++lvbh.m.rev;
}

static void lvbh_item(int i, lvc_item *out) {
    if (i == 0) {
        out->kind = LVC_ROW;
        out->tail = LVC_TAIL_SWITCH;
        out->title = TR("Battery History");
        out->val = bh_setting();
        return;
    }
    if (lvbh.mode == 0) {
        out->kind = LVC_NOTE;
        out->title = TR("Keeps the last 24 hours of battery level and use. Turning it off deletes them.");
        return;
    }
    if (i == 1) {
        out->kind = LVC_NOTE;
        out->title = TR("Turning it off deletes the history.");
        return;
    }
    if (lvbh.mode == 1) {
        out->kind = LVC_NOTE;
        out->flags = LVC_F_CENTER;
        out->title = TR("Battery history appears after the first 15 minutes.");
        return;
    }
    /* mode == 2: data */
    if (lvbh.has_sum) {
        if (i == 2) {
            out->kind = LVC_HDR;
            out->title = TR("Since Last Charge");
            return;
        }
        if (i == 3) {
            out->kind = LVC_CUSTOM;
            out->tail = LVC_CUST_BHSUM;
            out->flags = LVC_F_CARD;
            out->max_v = 256;
            out->extra = &lvbh.sum;
            return;
        }
        if (i == 4) {
            out->kind = LVC_NOTE;
            out->title = TR("Estimated from the battery gauge.");
            return;
        }
        i -= 3;
    }
    if (i == 2) {
        out->kind = LVC_HDR;
        out->title = TR("Last 24 Hours");
    } else if (i == 3) {
        out->kind = LVC_CUSTOM;
        out->tail = LVC_CUST_BHLVL;
        out->flags = LVC_F_CARD;
        out->max_v = 166;
        out->extra = &lvbh.lvl;
    } else if (i == 4) {
        out->kind = LVC_HDR;
        out->title = TR("Activity");
    } else if (i == 5) {
        out->kind = LVC_CUSTOM;
        out->tail = LVC_CUST_BHACT;
        out->flags = LVC_F_CARD;
        out->max_v = 176;
        out->extra = &lvbh.act;
    }
}

static int lvbh_begin(void *win) {
    memset(&lvbh, 0, sizeof lvbh);
    lvbh.win = win;
    lvbh.lvl.sel = -1;
    lvbh.act.sel = -1;
    lvbh.m.item = lvbh_item;
    lvc_extra_init();
    bh_request();
    lvbh_refresh();
    lvc_give(&lvbh.m, -1);
    return 0;
}

static void lvbh_act(int what, int arg) {
    if (lvp_act(what, arg)) return;
    if (what == LVU_BACK || what == LVC_BACK || what == LVC_BACK_POP) {
        lvh_back();
        return;
    }
    if (what == LVC_RIGHT) {
        if (!lvh_player()) m1_open_now_playing();
        return;
    }
    if (what == LVC_TAP && (arg & 0xFFF) == 0) {
        int on = bh_toggle();
        if (on > 0) bh_request();
        lvbh_refresh();
        lvc_redraw();
        return;
    }
    if (what == LVC_CUSTOM_TAP && lvbh.mode == 2) {
        int idx = (arg >> 12) & 0xFF, sub = arg & 0xFFF;
        int lvl_idx = lvbh.has_sum ? 6 : 3;
        int act_idx = lvbh.has_sum ? 8 : 5;
        if (idx == lvl_idx) {
            lvbh_fmt_lvl_sel(sub == 0xFF ? -1 : sub);
            lvc_redraw();
        } else if (idx == act_idx) {
            lvbh_fmt_act_sel(sub == 0xFF ? -1 : sub);
            lvc_redraw();
        }
    }
}

static int lvbh_work(void) {
    if (lvp_on()) return lvp_work();
    if (bh_seq() != lvbh.seq) {
        lvbh_refresh();
        lvc_redraw();
        return 1;
    }
    return 0;
}

static void lvbh_front(void) {
    if (lvp_front()) return;
    bh_request();
    lvbh_refresh();
    lvc_redraw();
}

static lvh_park_mode lvbh_park(void) {
    if (lvc_custom_busy()) return LVH_PARK_BLOCKED;
    return LVH_PARK_READY;
}

static void lvbh_suspend(void) { lvbh.off = lvc_off(); }

static void lvbh_wake(void) {
    lvc_extra_init();
    lvc_give(&lvbh.m, lvbh.off);
}

static void lvbh_end(void) {
    lvp_drop();
    lvbh.win = (void *)0;
}

static const lvh_page lvbh_page = {
    .name = "batthist",
    .view = &lvc_view,
    .begin = lvbh_begin,
    .act = lvbh_act,
    .work = lvbh_work,
    .front = lvbh_front,
    .end = lvbh_end,
    .dark = lvp_dark,
    .park = lvbh_park,
    .suspend = lvbh_suspend,
    .wake = lvbh_wake,
    .player = 1,
};

int lvbh_open(void) { return lvh_open(&lvbh_page); }

/* 2. Playlist Cover (lvplcover_open) */
static struct {
    int id, nk;
    unsigned key[4];
    char name[PLC_NAME_MAX];
} lvpc_want __attribute__((section(".scratch")));

static struct {
    void *win;
    lvc_model m;
    int off;
    int id, nk, style, nt, tones_done, gen_k, mos_qi, mos_ok, tile;
    unsigned flags, key[4], tones[3], seed;
    char name[PLC_NAME_MAX];
    unsigned *px[6];
    unsigned *tmp;
    lvc_plcov_data cov;
} lvpc __attribute__((section(".scratch")));

static void lvpc_collect(void) {
    int i;
    if (lvpc.tones_done) return;
    lvpc.tones_done = 1, lvpc.nt = 0;
    for (i = 0; i < lvpc.nk && lvpc.nt < 3; ++i) {
        unsigned tone, p;
        char url[80];
        const char *file;
        if (!lvpc.key[i]) continue;
        if (m1_tone_get(lvpc.key[i], &tone)) {
            lvpc.tones[lvpc.nt++] = tone;
        } else if (lvpc.win && (file = cc_url(url, lvpc.key[i])) != (const char *)0 &&
                   cc_decode(lvpc.win, file, 1, 1, 1, &p)) {
            tone = m1_tone(p & 255u, p >> 8 & 255u, p >> 16 & 255u);
            m1_tone_put(lvpc.key[i], tone);
            lvpc.tones[lvpc.nt++] = tone;
        }
    }
}

static void lvpc_fill_placeholder(unsigned *buf) {
    lvx_placeholder(lvpc.win, buf, PLP_T);
    lvpc.tile = cover_place_kind();
}

static int lvpc_relight(void) {
    if (!lvpc.px[0] || !cover_place_stale(lvpc.tile)) return 0;
    lvpc_fill_placeholder(lvpc.px[0]);
    lvh_round(lvpc.px[0], PLP_T, PLP_R);
    return 1;
}

static int lvpc_store(int style, unsigned flags) {
    lvpc_collect();
    if (plc_set(lvpc.id, lvpc.name, style, flags, lvpc.tones, lvpc.nt) < 0) {
        pod_toast(TR("Can't change cover"));
        return -1;
    }
    return 0;
}

static void lvpc_item(int i, lvc_item *out) {
    if (i == 0) {
        out->kind = LVC_CUSTOM;
        out->tail = LVC_CUST_PLCOV;
        out->flags = LVC_F_CARD;
        out->max_v = 252;
        out->extra = &lvpc.cov;
    } else if (i == 1) {
        out->kind = LVC_GAP;
    } else if (i == 2) {
        out->kind = LVC_ROW;
        out->tail = LVC_TAIL_SWITCH;
        out->title = TR("Name on Cover");
        out->val = lvpc.style != 0 && (lvpc.flags & PLC_FLAG_NAME) != 0;
        if (lvpc.style == 0) out->flags |= LVC_F_DIM;
    } else if (i == 3) {
        out->kind = LVC_NOTE;
        out->title = TR("Colours come from the albums in this playlist.");
    }
}

static int lvpc_begin(void *win) {
    static const char *const style_names[6] = {"Albums", "Solid", "Mesh", "Sunburst", "Stripes", "Band"};
    plc_t c;
    int i;
    memset(&lvpc, 0, sizeof lvpc);
    lvpc.win = win;
    lvpc.id = lvpc_want.id;
    lvpc.nk = lvpc_want.nk;
    snprintf(lvpc.name, sizeof lvpc.name, "%s", lvpc_want.name);
    for (i = 0; i < lvpc.nk; ++i) lvpc.key[i] = lvpc_want.key[i];
    if (plc_get(lvpc.id, lvpc.name, &c)) lvpc.style = c.style, lvpc.flags = c.flags;
    lvpc.seed = plc_seed(lvpc.id, lvpc.name);
    lvpc.tmp = calloc((PLP_T / 2) * (PLP_T / 2), 4);
    lvpc.cov.side = PLP_T;
    lvpc.cov.chosen = lvpc.style;
    for (i = 0; i < 6; ++i) lvpc.cov.name[i] = TR(style_names[i]);

    lvpc.m.title = TR("Playlist Cover");
    lvpc.m.large_title = 0;
    lvpc.m.right_kind = 1;
    lvpc.m.count = 4;
    lvpc.m.item = lvpc_item;
    lvpc.m.rev = 1;

    lvc_extra_init();
    lvc_give(&lvpc.m, 0);
    return 0;
}

static int lvpc_work(void) {
    if (lvp_on()) return lvp_work();
    if (lvpc_relight()) {
        lvc_redraw();
        return 1;
    }
    if (!lvpc.tones_done) {
        lvpc_collect();
        return 1;
    }
    if (lvpc.gen_k >= 6) return 0;

    if (lvpc.gen_k == 0) {
        /* Albums thumbnail (placeholder, single cover, or 2x2 mosaic one quadrant per tick) */
        if (!lvpc.px[0]) {
            int j;
            lvpc.px[0] = calloc(PLP_T * PLP_T, 4);
            if (!lvpc.px[0]) {
                lvpc.gen_k = 1;
                return 1;
            }
            for (j = 0; j < PLP_T * PLP_T; ++j) lvpc.px[0][j] = GRID_GREY;
            lvpc.mos_qi = 0, lvpc.mos_ok = 0, lvpc.tile = COVER_REAL;
        }
        if (lvpc.nk == 0) {
            lvpc_fill_placeholder(lvpc.px[0]);
            lvh_round(lvpc.px[0], PLP_T, PLP_R);
            lvpc.cov.thumb[0] = lvpc.px[0];
            lvpc.gen_k = 1;
        } else if (lvpc.nk == 1) {
            char url[80];
            const char *file = cc_url(url, lvpc.key[0]);
            if (!file || !cc_decode(lvpc.win, file, 1, PLP_T, 1, lvpc.px[0])) lvpc_fill_placeholder(lvpc.px[0]);
            lvh_round(lvpc.px[0], PLP_T, PLP_R);
            lvpc.cov.thumb[0] = lvpc.px[0];
            lvpc.gen_k = 1;
        } else {
            char url[80];
            const char *file = cc_url(url, lvpc.key[lvpc.mos_qi]);
            if (lvpc.tmp) lvpc.mos_ok += grid_quad(lvpc.win, file, lvpc.px[0], PLP_T, lvpc.nk, lvpc.mos_qi, lvpc.tmp);
            ++lvpc.mos_qi;
            if (lvpc.mos_qi >= lvpc.nk) {
                if (!lvpc.mos_ok) lvpc_fill_placeholder(lvpc.px[0]);
                lvh_round(lvpc.px[0], PLP_T, PLP_R);
                lvpc.cov.thumb[0] = lvpc.px[0];
                lvpc.gen_k = 1;
            }
        }
        lvc_redraw();
        return 1;
    }

    /* Styles 1..5 via plc_art */
    {
        int k = lvpc.gen_k;
        if (!lvpc.px[k]) lvpc.px[k] = calloc(PLP_T * PLP_T, 4);
        if (lvpc.px[k]) {
            plc_art(lvpc.px[k], PLP_T, k, lvpc.tones, lvpc.nt, lvpc.seed);
            lvh_round(lvpc.px[k], PLP_T, PLP_R);
            lvpc.cov.thumb[k] = lvpc.px[k];
        }
        ++lvpc.gen_k;
        lvc_redraw();
        return 1;
    }
}

static void lvpc_act(int what, int arg) {
    if (lvp_act(what, arg)) return;
    if (what == LVU_BACK || what == LVC_BACK || what == LVC_BACK_POP) {
        lvh_back();
        return;
    }
    if (what == LVC_RIGHT) {
        if (!lvh_player()) m1_open_now_playing();
        return;
    }
    if (what == LVC_CUSTOM_TAP && ((arg >> 12) & 0xFF) == 0) {
        int k = arg & 0xFFF;
        if (k < 0 || k >= 6) return;
        if (lvpc_store(k, k ? lvpc.flags : 0) < 0) return;
        lvpc.style = k;
        lvpc.cov.chosen = k;
        if (k == 0) {
            unsigned nseed = plc_seed(lvpc.id, lvpc.name);
            lvpc.flags = 0;
            if (nseed != lvpc.seed) {
                int j;
                lvpc.seed = nseed;
                for (j = 1; j < 6; ++j) lvpc.cov.thumb[j] = (const unsigned *)0;
                if (lvpc.gen_k > 1) lvpc.gen_k = 1;
            }
        }
        ++lvpc.m.rev;
        lvc_redraw();
        return;
    }
    if (what == LVC_TAP && (arg & 0xFFF) == 2) {
        unsigned nf;
        plc_t c;
        if (lvpc.style == 0) return;
        nf = lvpc.flags ^ PLC_FLAG_NAME;
        if (!plc_get(lvpc.id, lvpc.name, &c)) {
            if (lvpc_store(lvpc.style, nf) < 0) return;
        } else if (plc_set(lvpc.id, lvpc.name, c.style, nf, c.tones, c.nt) < 0) {
            pod_toast(TR("Can't change cover"));
            return;
        }
        lvpc.flags = nf;
        ++lvpc.m.rev;
        lvc_redraw();
    }
}

static lvh_park_mode lvpc_park(void) {
    if (lvc_custom_busy()) return LVH_PARK_BLOCKED;
    return LVH_PARK_READY;
}

static void lvpc_suspend(void) { lvpc.off = lvc_off(); }

static void lvpc_wake(void) {
    lvpc_relight();
    lvc_extra_init();
    lvc_give(&lvpc.m, lvpc.off);
}

static void lvpc_end(void) {
    int i;
    for (i = 0; i < 6; ++i) free(lvpc.px[i]), lvpc.px[i] = (unsigned *)0;
    free(lvpc.tmp), lvpc.tmp = (unsigned *)0;
    lvp_drop();
    lvpc.win = (void *)0;
}

static const lvh_page lvpc_page = {
    .name = "plcover",
    .view = &lvc_view,
    .begin = lvpc_begin,
    .act = lvpc_act,
    .work = lvpc_work,
    .end = lvpc_end,
    .dark = lvp_dark,
    .park = lvpc_park,
    .suspend = lvpc_suspend,
    .wake = lvpc_wake,
    .player = 1,
};

int lvplcover_open(int id, const char *name, const unsigned *key, int nk) {
    int i;
    if (!name || !*name || nk < 0 || nk > 4 || (nk && !key)) return -1;
    memset(&lvpc_want, 0, sizeof lvpc_want);
    lvpc_want.id = id;
    lvpc_want.nk = nk;
    snprintf(lvpc_want.name, sizeof lvpc_want.name, "%s", name);
    for (i = 0; i < nk; ++i) lvpc_want.key[i] = key[i];
    return lvh_open(&lvpc_page);
}

/* 3. Lock Screen Wallpaper (lvlockwp_open) */
#define LVLW_N 6
#define LVLW_PATH 208
#define LVLW_W 86
#define LVLW_H 129
#define LVLW_R 10
#define LVLW_CONFIG "/mnt/data/config.ini"
#define LVLW_DEFAULT "screensaver_default"
#define LVLW_PICTURE_SIZE 0x100

static struct {
    void *win;
    lvc_model m;
    int off;
    int n, next;
    char path[LVLW_N][LVLW_PATH];
    unsigned *px[LVLW_N];
    lvc_lockwp_data wp;
} lvlw __attribute__((section(".scratch")));

static int lvlw_chosen(void) {
    int i;
    for (i = 0; i < lvlw.n; ++i)
        if (strcmp(lvlw.path[i], (const char *)LOCK_PICTURE) == 0) return i;
    return -1;
}

static void lvlw_decode_one(int i) {
    char url[LVLW_PATH + 8];
    const char *src;
    if (i < 0 || i >= lvlw.n || !lvlw.win) return;
    if (!lvlw.px[i]) lvlw.px[i] = calloc(LVLW_W * LVLW_H, 4);
    if (!lvlw.px[i]) return;
    if (i == 0) {
        src = lvlw.path[0];
    } else {
        snprintf(url, sizeof url, "file://%s", lvlw.path[i]);
        src = url;
    }
    if (lvx_decode_rect(lvlw.win, src, LVLW_W, LVLW_H, LVLW_R, lvlw.px[i])) {
        lvlw.wp.thumb[i] = lvlw.px[i];
    } else {
        free(lvlw.px[i]);
        lvlw.px[i] = (unsigned *)0;
        lvlw.wp.thumb[i] = (const unsigned *)0;
    }
}

static void lvlw_item(int i, lvc_item *out) {
    if (i == 0) {
        out->kind = LVC_CUSTOM;
        out->tail = LVC_CUST_LOCKWP;
        out->flags = LVC_F_CARD;
        out->max_v = lvlw.wp.count > 3 ? 292 : 152;
        out->extra = &lvlw.wp;
    } else if (i == 1) {
        out->kind = LVC_GAP;
    } else if (i == 2) {
        out->kind = LVC_ROW;
        out->tail = LVC_TAIL_CHEVRON;
        out->title = TR("Add Your Own Pictures");
    }
}

static int lvlw_begin(void *win) {
    void *list;
    int i, n;
    memset(&lvlw, 0, sizeof lvlw);
    lvlw.win = win;
    get_screensaver_image();
    list = *(void **)LOCK_LIST;
    n = list ? (int)deque_size(list) : 0;
    if (n > LVLW_N) n = LVLW_N;
    for (i = 0; i < n; ++i) {
        const char *s = (const char *)deque_at(list, (unsigned)i);
        snprintf(lvlw.path[i], LVLW_PATH, "%s", s ? s : "");
    }
    if (n < 1) {
        n = 1;
        snprintf(lvlw.path[0], LVLW_PATH, "%s", LVLW_DEFAULT);
    }
    lvlw.n = n;
    lvlw.next = 0;
    lvlw.wp.w = LVLW_W;
    lvlw.wp.h = LVLW_H;
    lvlw.wp.count = n;
    lvlw.wp.chosen = lvlw_chosen();

    lvlw.m.title = TR("Wallpaper");
    lvlw.m.large_title = 0;
    lvlw.m.right_kind = 1;
    lvlw.m.count = 3;
    lvlw.m.item = lvlw_item;
    lvlw.m.rev = 1;

    lvc_extra_init();
    lvc_give(&lvlw.m, 0);
    return 0;
}

static int lvlw_work(void) {
    if (lvp_on()) return lvp_work();
    if (lvlw.next < lvlw.n) {
        lvlw_decode_one(lvlw.next++);
        lvc_redraw();
        return 1;
    }
    return 0;
}

static void lvlw_act(int what, int arg) {
    if (lvp_act(what, arg)) return;
    if (what == LVU_BACK || what == LVC_BACK || what == LVC_BACK_POP) {
        lvh_back();
        return;
    }
    if (what == LVC_RIGHT) {
        if (!lvh_player()) m1_open_now_playing();
        return;
    }
    if (what == LVC_CUSTOM_TAP && ((arg >> 12) & 0xFF) == 0) {
        int i = arg & 0xFFF, old;
        if (i < 0 || i >= lvlw.n) return;
        old = lvlw_chosen();
        if (i == old) return;
        snprintf((char *)LOCK_PICTURE, LVLW_PICTURE_SIZE, "%s", lvlw.path[i]);
        toolsWriteConfig(LVLW_CONFIG, "SYSSET", "SCREENSAVERPATH", (const char *)LOCK_PICTURE);
        lvlw.wp.chosen = i;
        ++lvlw.m.rev;
        lvc_redraw();
        return;
    }
    if (what == LVC_TAP && (arg & 0xFFF) == 2) {
        char text[3 * 240 + 4];
        snprintf(text, sizeof text, "%s\n\n%s\n\n%s",
                 TR("Copy pictures to a folder named lockscreenimage at the top level of the card."),
                 TR("JPG or PNG, exactly 320 x 480 pixels, under 1 MB each."),
                 TR("Up to 5 pictures. Choose one in Wallpaper."));
        lvtext_open(TR("Custom Wallpaper"), TR("Add Your Own Pictures"), text, 0);
    }
}

static void lvlw_front(void) {
    if (lvp_front()) return;
    lvlw.wp.chosen = lvlw_chosen();
    ++lvlw.m.rev;
    lvc_redraw();
}

static lvh_park_mode lvlw_park(void) {
    if (lvc_custom_busy()) return LVH_PARK_BLOCKED;
    return LVH_PARK_READY;
}

static void lvlw_suspend(void) { lvlw.off = lvc_off(); }

static void lvlw_wake(void) {
    lvc_extra_init();
    lvlw.wp.chosen = lvlw_chosen();
    lvc_give(&lvlw.m, lvlw.off);
}

static void lvlw_end(void) {
    int i;
    for (i = 0; i < LVLW_N; ++i) free(lvlw.px[i]), lvlw.px[i] = (unsigned *)0;
    lvp_drop();
    lvlw.win = (void *)0;
}

static const lvh_page lvlw_page = {
    .name = "lockwp",
    .view = &lvc_view,
    .begin = lvlw_begin,
    .act = lvlw_act,
    .work = lvlw_work,
    .front = lvlw_front,
    .end = lvlw_end,
    .dark = lvp_dark,
    .park = lvlw_park,
    .suspend = lvlw_suspend,
    .wake = lvlw_wake,
    .player = 1,
};

int lvlockwp_open(void) { return lvh_open(&lvlw_page); }

/* 4. Software Update (lvupdate_open) */
enum { LVUA_NONE = 0, LVUA_CHECK, LVUA_ASK, LVUA_RETRY, LVUA_INSTALL, LVUA_NOTES, LVUA_CANCEL };

static struct {
    void *win;
    lvc_model m;
    int off;
    unsigned poll_at, awake_at, awake, sig;
    int want, cancelling, fetched, tries;
    int pending, pend_ticks; /* deferred modal confirm: waits for cleared frame to render & paint first */
    int act, act2, downloading, checking;
    const char *glyph, *pill, *pill2;
    char title[96], text[160], pop_title[96], prog_sub[32];
    lvc_update_data ui;
} lvup __attribute__((section(".scratch")));

static unsigned lvup_sig(void) {
    return (unsigned)pn_up_state() | (unsigned)pn_up_code() << 4 | (unsigned)pn_up_result() << 9 |
           (unsigned)pn_up_stage() << 11 | (unsigned)lvup.want << 13 | (unsigned)lvup.cancelling << 16 |
           (pn_up_state() == PN_U_DOWNLOADING ? pn_up_pct() << 17 : 0);
}

static void lvup_fail(int code, int stage) {
    int retry = 1;
    switch (code) {
    case PN_NOWIFI:
        lvup.glyph = "pod_es_wifi";
        snprintf(lvup.title, sizeof lvup.title, "%s", TR("Connect to Wi-Fi first"));
        snprintf(lvup.text, sizeof lvup.text, "%s", TR("Turn on Wi-Fi and try again."));
        break;
    case PN_NOCLOCK:
        lvup.glyph = "pod_es_calendar";
        snprintf(lvup.title, sizeof lvup.title, "%s", TR("Set the date first"));
        snprintf(lvup.text, sizeof lvup.text, "%s", TR("Secure connections need the right date."));
        break;
    case PN_NOCERT:
        lvup.glyph = "pod_es_lock";
        snprintf(lvup.title, sizeof lvup.title, "%s", TR("Certificates missing"));
        snprintf(lvup.text, sizeof lvup.text, "%s", TR("This device has no certificate bundle."));
        retry = 0;
        break;
    case PN_CERT:
        lvup.glyph = "pod_es_lock";
        snprintf(lvup.title, sizeof lvup.title, "%s", TR("Certificate problem"));
        snprintf(lvup.text, sizeof lvup.text, "%s", TR("The server's certificate was not accepted."));
        break;
    case PN_UPCHECK:
        lvup.glyph = "pod_es_info";
        snprintf(lvup.title, sizeof lvup.title, "%s", TR("Can't check for updates"));
        snprintf(lvup.text, sizeof lvup.text, "%s", TR("GitHub did not name a release. Try again later."));
        break;
    case PN_UPBAD:
        lvup.glyph = "pod_es_info";
        snprintf(lvup.title, sizeof lvup.title, "%s", TR("Download doesn't match"));
        snprintf(lvup.text, sizeof lvup.text, "%s", TR("The file was not the version offered. Nothing was changed."));
        break;
    case PN_CARDFULL:
        lvup.glyph = "pod_es_card";
        snprintf(lvup.title, sizeof lvup.title, "%s", TR("Card is full"));
        snprintf(lvup.text, sizeof lvup.text, "%s", TR("Free at least 110 MB on the card."));
        break;
    case PN_STORAGE:
        lvup.glyph = "pod_es_card";
        snprintf(lvup.title, sizeof lvup.title, "%s", TR("Can't write to the card"));
        snprintf(lvup.text, sizeof lvup.text, "%s", TR("Check the TF card and try again."));
        break;
    case PN_MEM:
        lvup.glyph = "pod_es_drive";
        snprintf(lvup.title, sizeof lvup.title, "%s", TR("Not enough memory"));
        lvup.text[0] = 0;
        break;
    case PN_CANCELLED:
        lvup.glyph = "pod_es_download";
        snprintf(lvup.title, sizeof lvup.title, "%s", TR("Download cancelled"));
        lvup.text[0] = 0;
        lvup.pill = TR("Download and Install");
        lvup.act = LVUA_ASK;
        return;
    default:
        lvup.glyph = "pod_es_plug";
        snprintf(lvup.title, sizeof lvup.title, "%s", TR("Can't reach GitHub"));
        snprintf(lvup.text, sizeof lvup.text, "%s", TR("Check your Wi-Fi connection."));
        break;
    }
    if (retry) lvup.pill = TR("Try Again"), lvup.act = stage == 2 ? LVUA_RETRY : LVUA_CHECK;
}

static void lvup_sync(void) {
    int st = pn_up_state();
    unsigned pct = 0u;
    lvup.glyph = "pod_es_download";
    lvup.pill = lvup.pill2 = (const char *)0;
    lvup.title[0] = lvup.text[0] = lvup.pop_title[0] = lvup.prog_sub[0] = 0;
    lvup.act = lvup.act2 = LVUA_NONE;
    lvup.checking = lvup.downloading = 0;

    if (lvup.want == LVUA_CHECK || st == PN_U_CHECKING) {
        lvup.checking = 1;
        lvup.glyph = (const char *)0;
        snprintf(lvup.title, sizeof lvup.title, "%s", TR("Checking…"));
    } else if (lvup.want == LVUA_RETRY || st == PN_U_DOWNLOADING) {
        pct = lvup.want ? 0u : pn_up_pct();
        lvup.downloading = 1;
        /* Offer block stays visible behind the frosted download popup (matching patch/update.c). */
        lvx_subst(lvup.title, sizeof lvup.title, TR("Version %s available"), pn_up_tag());
        lvx_subst(lvup.text, sizeof lvup.text, TR("Current version: %s"), M1PLUS_TAG);
        lvx_subst(lvup.pop_title, sizeof lvup.pop_title, TR("Downloading %s"), pn_up_tag());
        if (lvup.cancelling)
            snprintf(lvup.prog_sub, sizeof lvup.prog_sub, "%s", TR("Cancelling…"));
        else
            snprintf(lvup.prog_sub, sizeof lvup.prog_sub, "%u%%", pct);
    } else if (st == PN_U_CHECKED && pn_up_result() == PN_U_AVAILABLE) {
        lvx_subst(lvup.title, sizeof lvup.title, TR("Version %s available"), pn_up_tag());
        lvx_subst(lvup.text, sizeof lvup.text, TR("Current version: %s"), M1PLUS_TAG);
        lvup.pill = TR("Download and Install");
        lvup.act = LVUA_ASK;
        if (pn_up_notes()[0]) lvup.pill2 = TR("Release Notes"), lvup.act2 = LVUA_NOTES;
    } else if (st == PN_U_CHECKED) {
        lvup.glyph = "pod_es_check";
        snprintf(lvup.title, sizeof lvup.title, "%s", TR("Up to Date"));
        snprintf(lvup.text, sizeof lvup.text, "%s", TR("You have the latest version."));
        lvup.pill = TR("Check for Update");
        lvup.act = LVUA_CHECK;
    } else if (st == PN_U_DOWNLOADED) {
        lvup.glyph = "pod_es_check";
        snprintf(lvup.title, sizeof lvup.title, "%s", TR("Update Downloaded"));
        lvx_subst(lvup.text, sizeof lvup.text, TR("Version %s is ready to install."), pn_up_tag());
        lvup.pill = TR("Install");
        lvup.act = LVUA_INSTALL;
        lvup.pill2 = TR("Check Again");
        lvup.act2 = LVUA_CHECK;
    } else if (st == PN_U_FAILED) {
        lvup_fail(pn_up_code(), pn_up_stage());
    } else {
        snprintf(lvup.title, sizeof lvup.title, "M1+ Music");
        lvx_subst(lvup.text, sizeof lvup.text, TR("Version %s"), M1PLUS_TAG);
        lvup.pill = TR("Check for Update");
        lvup.act = LVUA_CHECK;
    }

    lvup.ui.glyph = lvup.glyph;
    lvup.ui.title = lvup.title;
    lvup.ui.text = lvup.text;
    lvup.ui.pill = lvup.pill;
    lvup.ui.pill2 = lvup.pill2;
    lvup.ui.checking = lvup.checking;
    lvup.ui.popup = lvup.downloading;
    lvup.ui.pct = (int)pct;
    lvup.ui.cancelling = lvup.cancelling;
    lvup.ui.pop_title = lvup.pop_title;
    lvup.ui.pop_sub = TR("This may take a few minutes.");
    lvup.ui.pop_count = lvup.prog_sub;
    lvup.ui.pop_cancel = TR("Cancel");

    lvup.m.title = TR("Software Update");
    lvup.m.large_title = 0;
    lvup.m.right_kind = 1;
    lvup.m.count = 1;
    lvup.sig = lvup_sig();
    ++lvup.m.rev;
}

static void lvup_start(void) {
    int kind = lvup.want, rc;
    if (!kind) return;
    if (pn_busy() || pn_job_busy()) return;
    rc = kind == LVUA_CHECK ? pn_up_check() : pn_up_download();
    if (rc == PN_BUSY) return;
    lvup.want = 0;
    lvup.fetched = kind == LVUA_RETRY && rc == 0;
}

static void lvup_cancel(void) {
    if (lvup.want)
        lvup.want = 0;
    else if (!lvup.cancelling)
        lvup.cancelling = 1, lvup.fetched = 0, pn_cancel(PN_K_UPDATE);
    if (!lvup.win || !m1_is_top(lvup.win)) return;
    lvup_sync();
    lvc_redraw();
}

static int lvup_relabel(const void *timer) {
    void *wm = window_manager(), *dlg = wm ? widget_lookup(wm, SHOT_DIALOG, 1) : (void *)0, *b;
    (void)timer;
    if (!dlg) return ++lvup.tries < SHOT_RELABEL_TRIES ? RET_REPEAT : RET_OK;
    if ((b = widget_lookup(dlg, SHOT_BTN_SHORT, 1)) != (void *)0) widget_set_text_utf8(b, TR("Cancel"));
    if ((b = widget_lookup(dlg, SHOT_BTN_LONG, 1)) != (void *)0) widget_set_text_utf8(b, TR("Download"));
    return RET_OK;
}

static void lvup_defer(int act) {
    lvup.ui.hide = 1;
    ++lvup.m.rev;
    lvc_redraw();
    lvup.pending = act;
    lvup.pend_ticks = 2; /* render cleared frame on tick 1, let AWTK paint it, open modal on tick 2 */
}

static void lvup_ask(void) {
    char text[200];
    int code;
    lvx_subst(text, sizeof text, TR("Download %s (55 MB)? It replaces update.bin on the card."), pn_up_tag());
    lvup.tries = 0;
    lvconfirm_labels(TR("Cancel"), TR("Download"), 0);
    timer_add(lvup_relabel, (void *)0, SHOT_RELABEL_MS); /* a refused timer only leaves the buttons Yes / No */
    code = pod_confirm_code(text);
    lvup.ui.hide = 0;
    if (code == CONFIRM_YES) {
        lvup.want = LVUA_RETRY, lvup.cancelling = 0;
        lvup_start();
    }
    if (!lvup.win || !m1_is_top(lvup.win)) return;
    lvup_sync();
    lvc_redraw();
}

static void lvup_install(void) {
    void *win = (void *)0, *scrim = pod_scrim_push(&win);
    tf_update_click((void *)0, (void *)0);
    pod_scrim_pop(win, scrim);
    lvh_after_modal();
    lvup.ui.hide = 0;
    if (!lvup.win || !m1_is_top(lvup.win)) return;
    lvup_sync();
    lvc_redraw();
}

static void lvup_do(int act) {
    if (act == LVUA_CANCEL) {
        if (lvup.downloading) lvup_cancel();
        return;
    }
    if (lvup.pending || lvup.want || pn_up_state() == PN_U_CHECKING || pn_up_state() == PN_U_DOWNLOADING) return;
    if (act == LVUA_CHECK) {
        lvup.want = LVUA_CHECK, lvup.cancelling = 0;
        lvup_start();
    } else if (act == LVUA_RETRY) {
        lvup.want = LVUA_RETRY, lvup.cancelling = 0;
        lvup_start();
    } else if (act == LVUA_ASK) {
        lvup_defer(LVUA_ASK);
        return;
    } else if (act == LVUA_INSTALL) {
        lvup_defer(LVUA_INSTALL);
        return;
    } else if (act == LVUA_NOTES) {
        const char *notes = pn_up_notes();
        if (notes && notes[0]) {
            char head[48];
            lvx_subst(head, sizeof head, TR("Version %s"), pn_up_tag());
            lvtext_open(TR("Release Notes"), head, notes, 0);
            return;
        }
    }
    if (!lvup.win || !m1_is_top(lvup.win)) return;
    lvup_sync();
    lvc_redraw();
}

static void lvup_item(int i, lvc_item *out) {
    (void)i;
    out->kind = LVC_CUSTOM;
    out->tail = LVC_CUST_UPDATE;
    out->flags = lvup.checking ? LVC_F_SPIN : 0;
    out->max_v = 376; /* 60 + 376 + 14 (C_BOT_PAD) = 450 -> exact client fit, no scroll */
    out->extra = &lvup.ui;
}

static int lvup_awake_cb(const void *unused) {
    int st = pn_up_state();
    (void)unused;
    if (st == PN_U_CHECKING || st == PN_U_DOWNLOADING) reset_poweroptions_timer(1, 1, 0);
    return RET_REPEAT;
}

static int lvup_begin(void *win) {
    int st;
    memset(&lvup, 0, sizeof lvup);
    lvup.win = win;
    lvup.m.item = lvup_item;
    lvup.poll_at = lvup.awake_at = time_now_ms();
    lvup.awake = timer_add(lvup_awake_cb, (void *)0, 1000u);
    st = pn_up_state();
    lvup.cancelling = (st == PN_U_CHECKING || st == PN_U_DOWNLOADING);
    if (!lvup.cancelling) pn_up_reset();
    lvc_extra_init();
    lvup_sync();
    lvc_give(&lvup.m, 0);
    return 0;
}

static void lvup_act(int what, int arg) {
    if (lvp_act(what, arg)) return;
    if (what == LVU_BACK || what == LVC_BACK || what == LVC_BACK_POP) {
        if (lvup.downloading) {
            lvup_cancel();
            return;
        }
        lvup.pending = lvup.pend_ticks = 0;
        lvup.ui.hide = 0;
        lvh_back();
        return;
    }
    if (what == LVC_RIGHT) {
        if (!lvh_player()) m1_open_now_playing();
        return;
    }
    if (what == LVC_CUSTOM_TAP && ((arg >> 12) & 0xFF) == 0) {
        int sub = arg & 0xFFF;
        if (lvup.pending) return;
        if (sub == 2 && lvup.downloading)
            lvup_do(LVUA_CANCEL);
        else if (!lvup.downloading && !lvup.checking) {
            if (sub == 0 && lvup.act != LVUA_NONE)
                lvup_do(lvup.act);
            else if (sub == 1 && lvup.act2 != LVUA_NONE)
                lvup_do(lvup.act2);
        }
    }
}

static void lvup_keep_awake(unsigned now) {
    int st = pn_up_state();
    if ((st == PN_U_CHECKING || st == PN_U_DOWNLOADING) && now - lvup.awake_at >= 1000u) {
        lvup.awake_at = now;
        reset_poweroptions_timer(1, 1, 0);
    }
}

static void lvup_dark(void) {
    lvp_dark();
    lvup_keep_awake(time_now_ms());
}

static int lvup_work(void) {
    unsigned now = time_now_ms();
    int st;
    lvup_keep_awake(now);
    if (lvp_on()) return lvp_work();
    if (lvup.pending) {
        if (lvup.pend_ticks > 0 && --lvup.pend_ticks > 0) return 1;
        {
            int act = lvup.pending;
            lvup.pending = lvup.pend_ticks = 0;
            if (!lvup.win || !m1_is_top(lvup.win)) {
                lvup.ui.hide = 0;
                return 0;
            }
            if (act == LVUA_ASK)
                lvup_ask();
            else if (act == LVUA_INSTALL)
                lvup_install();
        }
        return 1;
    }
    if (now - lvup.poll_at < 250u) return 0;
    lvup.poll_at = now;
    if (lvup.want) lvup_start();
    st = pn_up_state();
    if (lvup.cancelling && !pn_job_busy()) lvup.cancelling = 0;
    if (lvup.sig != lvup_sig()) {
        lvup_sync();
        if (lvup.fetched && st == PN_U_DOWNLOADED) {
            lvup.fetched = 0;
            lvup_defer(LVUA_INSTALL);
        } else {
            if (lvup.fetched && st != PN_U_DOWNLOADING) lvup.fetched = 0;
            lvc_redraw();
        }
        return 1;
    }
    return 0;
}

static void lvup_front(void) {
    if (lvp_front()) return;
    if (!lvup.win || !m1_is_top(lvup.win)) return;
    lvup.pending = lvup.pend_ticks = 0;
    lvup.ui.hide = 0;
    lvup_sync();
    lvc_redraw();
}

static void lvup_suspend(void) {
    lvup.pending = lvup.pend_ticks = 0;
    lvup.ui.hide = 0;
    lvup.off = lvc_off();
}

static void lvup_wake(void) {
    lvc_extra_init();
    lvup_sync();
    lvc_give(&lvup.m, lvup.off);
}

static void lvup_end(void) {
    m1_timer_stop(&lvup.awake);
    if (pn_up_state() == PN_U_CHECKING || pn_up_state() == PN_U_DOWNLOADING) pn_cancel(PN_K_UPDATE);
    lvp_drop();
    lvup.win = (void *)0;
}

static const lvh_page lvup_page = {
    .name = "update",
    .view = &lvc_view,
    .begin = lvup_begin,
    .act = lvup_act,
    .work = lvup_work,
    .front = lvup_front,
    .end = lvup_end,
    .dark = lvup_dark,
    .suspend = lvup_suspend,
    .wake = lvup_wake,
    .player = 1,
};

int lvupdate_open(void) { return lvh_open(&lvup_page); }

/* 5. Reusable Scrollable Text Reader (lvtext_open) */
#define LVTX_MAX_CHUNKS 156

static struct {
    const char *title;
    const char *head;
    const char *text;
    int mono;
} lvtx_want __attribute__((section(".scratch")));

static struct {
    void *win;
    lvc_model m;
    int off, mono;
    char title[64], head[64];
    char *buf;
    const char *chunk[LVTX_MAX_CHUNKS];
    int nchunks;
} lvtx __attribute__((section(".scratch")));

/* Split arbitrary UTF-8 text into LVC_TEXT chunks (bounded lines & bytes per chunk so C_MAX_LINES never truncates).
 * A log opened at the bottom keeps the newest chunks. When cont is non-NULL (and !tail), cont[i] is 1 when chunk i
 * continues the preceding paragraph without a blank-line break. mono: 0 normal, 1 mono, 2 editorial body (15 px). */
int lvtext_split_para(const char *src, int mono, int tail, char **out, const char **chunk, unsigned char *cont,
                      int limit) {
    char *buf;
    int nchunks = 0;
    unsigned len, cap, o = 0;
    const char *p = src ? src : "";
    const char *ring[LVTX_MAX_CHUNKS];
    int max_bytes = mono == 2 ? 340 : mono ? 240 : 280;
    int max_lines = mono == 2 ? 10 : mono ? 8 : 6;
    int total = 0, i, keep, first, is_para = 1;
    *out = (char *)0;
    if (limit <= 0 || limit > LVTX_MAX_CHUNKS) return 0;
    len = (unsigned)strlen(p);
    cap = len * 2 + 16;
    *out = buf = calloc(cap, 1);
    if (!buf) return 0;

    while (*p && (tail || nchunks < limit)) {
        unsigned start, last_nl = 0, last_sp = 0;
        const char *last_nl_p = (const char *)0, *last_sp_p = (const char *)0;
        int lines = 0, next_para = 0;
        /* Skip leading blank lines */
        while (*p == '\r' || *p == '\n') ++p;
        if (!*p) break;
        start = o;
        while (*p && o + 4 < cap) {
            if (*p == '\r') {
                ++p;
                continue;
            }
            if (*p == '\n') {
                if (p[1] == '\n' || (p[1] == '\r' && p[2] == '\n')) {
                    next_para = 1;
                    ++p;
                    break;
                }
                ++lines;
                if (lines >= max_lines) {
                    ++p;
                    break;
                }
                last_nl = o;
                last_nl_p = p;
                buf[o++] = *p++;
                continue;
            }
            if (*p == '\t') {
                last_sp = o;
                last_sp_p = p;
                buf[o++] = ' ';
                ++p;
            } else {
                unsigned char c = (unsigned char)*p;
                int clen = (c & 0x80) == 0 ? 1 : (c & 0xE0) == 0xC0 ? 2 : (c & 0xF0) == 0xE0 ? 3 : 4;
                if ((int)(o - start) + clen > max_bytes) {
                    if (last_nl > start && last_nl_p) {
                        o = last_nl;
                        p = last_nl_p + 1;
                    } else if (last_sp > start && last_sp_p) {
                        o = last_sp;
                        p = last_sp_p + 1;
                    }
                    break;
                }
                if (c == ' ') last_sp = o, last_sp_p = p;
                while (clen-- > 0 && *p) buf[o++] = *p++;
            }
        }
        /* Trim trailing spaces/newlines of chunk */
        while (o > start && (buf[o - 1] == ' ' || buf[o - 1] == '\n')) --o;
        buf[o++] = 0;
        if (buf[start]) {
            if (tail)
                ring[total++ % limit] = &buf[start];
            else {
                if (cont) cont[nchunks] = (unsigned char)!is_para;
                chunk[nchunks++] = &buf[start];
            }
        }
        is_para = next_para;
    }
    if (tail) {
        keep = total < limit ? total : limit;
        first = total > limit ? total - limit : 0;
        for (i = 0; i < keep; ++i) chunk[i] = ring[(first + i) % limit];
        nchunks = keep;
    }
    return nchunks;
}

int lvtext_split(const char *src, int mono, int tail, char **out, const char **chunk, int limit) {
    return lvtext_split_para(src, mono, tail, out, chunk, (unsigned char *)0, limit);
}

static void lvtx_item(int i, lvc_item *out) {
    out->kind = LVC_TEXT;
    if (lvtx.mono) out->flags |= LVC_F_MONO;
    if (i == 0 && lvtx.head[0]) out->title = lvtx.head;
    if (i >= 0 && i < lvtx.nchunks) out->sub = lvtx.chunk[i];
}

static int lvtx_begin(void *win) {
    const char *title = lvtx_want.title ? lvtx_want.title : "";
    const char *head = lvtx_want.head ? lvtx_want.head : "";
    const char *text = lvtx_want.text ? lvtx_want.text : "";
    int flags = lvtx_want.mono;
    memset(&lvtx, 0, sizeof lvtx);
    lvtx.win = win;
    lvtx.mono = (flags & 1) != 0;
    snprintf(lvtx.title, sizeof lvtx.title, "%s", title);
    snprintf(lvtx.head, sizeof lvtx.head, "%s", head);
    lvtx.nchunks = lvtext_split(text, lvtx.mono, (flags & 2) != 0, &lvtx.buf, lvtx.chunk, LVTX_MAX_CHUNKS);

    lvtx.m.title = lvtx.title;
    lvtx.m.large_title = 0;
    lvtx.m.right_kind = 1;
    lvtx.m.count = lvtx.nchunks > 0 ? lvtx.nchunks : (lvtx.head[0] ? 1 : 0);
    lvtx.m.item = lvtx_item;
    lvtx.m.rev = 1;

    lvc_give(&lvtx.m, (flags & 2) ? 0x3fffffff : 0);
    return 0;
}

static void lvtx_act(int what, int arg) {
    if (lvp_act(what, arg)) return;
    if (what == LVU_BACK || what == LVC_BACK || what == LVC_BACK_POP) {
        lvh_back();
        return;
    }
    if (what == LVC_RIGHT) {
        if (!lvh_player()) m1_open_now_playing();
    }
}

static int lvtx_work(void) { return lvp_on() ? lvp_work() : 0; }

static void lvtx_front(void) { lvp_front(); }

static void lvtx_suspend(void) { lvtx.off = lvc_off(); }

static void lvtx_wake(void) { lvc_give(&lvtx.m, lvtx.off); }

static void lvtx_end(void) {
    free(lvtx.buf), lvtx.buf = (char *)0;
    lvp_drop();
    lvtx.win = (void *)0;
}

static const lvh_page lvtx_page = {
    .name = "text",
    .view = &lvc_view,
    .begin = lvtx_begin,
    .act = lvtx_act,
    .work = lvtx_work,
    .front = lvtx_front,
    .end = lvtx_end,
    .dark = lvp_dark,
    .suspend = lvtx_suspend,
    .wake = lvtx_wake,
    .data = &lvtx,
    .size = sizeof lvtx,
    .player = 1,
};

int lvtext_open(const char *title, const char *head, const char *text, int mono) {
    lvtx_want.title = title;
    lvtx_want.head = head;
    lvtx_want.text = text;
    lvtx_want.mono = mono;
    return lvh_open(&lvtx_page);
}

/* 6. Radio Station Info (lvradioinfo_open) */
typedef struct {
    unsigned char kind, tail;
    unsigned short flags;
    const char *title, *sub, *value;
} lvx_row;

static void lvx_push(lvx_row *rows, int *n, int cap, unsigned char kind, unsigned char tail, unsigned short flags,
                     const char *title, const char *sub, const char *value) {
    if (*n >= cap) return;
    rows[*n].kind = kind;
    rows[*n].tail = tail;
    rows[*n].flags = flags;
    rows[*n].title = title;
    rows[*n].sub = sub;
    rows[*n].value = value;
    ++(*n);
}

static void lvx_emit(const lvx_row *rows, int n, int i, lvc_item *out) {
    if (i < 0 || i >= n) return;
    out->kind = rows[i].kind;
    out->tail = rows[i].tail;
    out->flags = rows[i].flags;
    out->title = rows[i].title;
    out->sub = rows[i].sub;
    out->value = rows[i].value;
}

#define LVRI_MAX_ROWS 20

static struct {
    void *win;
    lvc_model m;
    int off;
    unsigned poll_at, meta_serial;
    int meta_on;
    char name[RD_NAME_MAX + 1], url[1100], logo[RD_FAV_MAX + 1];
    char country[64], codec[32], rate[24];
    const char *source;
    char stat[200], meta_line[200], meta_artist[128], meta_title[128];
    lvx_row rows[LVRI_MAX_ROWS];
    int nrows;
} lvri __attribute__((section(".scratch")));

static void lvri_status(char *out, unsigned n) {
    switch (rd_state()) {
    case RD_CONNECTING:
        snprintf(out, n, "%s", TR("Connecting…"));
        break;
    case RD_PLAYING:
        snprintf(out, n, "%s", TR("Playing"));
        break;
    case RD_PAUSED:
        snprintf(out, n, "%s", TR("Paused"));
        break;
    case RD_ERROR:
        snprintf(out, n, "%s", rd_error()[0] ? rd_error() : TR("Can't play"));
        break;
    default:
        snprintf(out, n, "%s", TR("Stopped"));
        break;
    }
}

static void lvri_field(const char *info, int idx, char *out, unsigned n) {
    unsigned q = 0;
    int i;
    for (i = 0; i < idx; ++i) {
        while (*info && *info != '\t') ++info;
        if (*info == '\t') ++info;
    }
    while (*info && *info != '\t') {
        if (q + 1 < n) out[q++] = *info;
        ++info;
    }
    out[q] = 0;
}

static void lvri_rebuild(void) {
    int n = 0;
    lvx_push(lvri.rows, &n, LVRI_MAX_ROWS, LVC_BIGCARD, LVC_TAIL_NONE, LVC_F_NOTAP, lvri.name, (const char *)0,
             (const char *)0);
    lvx_push(lvri.rows, &n, LVRI_MAX_ROWS, LVC_GAP, 0, 0, (const char *)0, (const char *)0, (const char *)0);
    lvx_push(lvri.rows, &n, LVRI_MAX_ROWS, LVC_ROW, LVC_TAIL_INFO, LVC_F_NOTAP, TR("Status"), (const char *)0,
             lvri.stat);
    if (lvri.country[0])
        lvx_push(lvri.rows, &n, LVRI_MAX_ROWS, LVC_ROW, LVC_TAIL_INFO, LVC_F_NOTAP, TR("Country"), (const char *)0,
                 lvri.country);
    if (lvri.codec[0])
        lvx_push(lvri.rows, &n, LVRI_MAX_ROWS, LVC_ROW, LVC_TAIL_INFO, LVC_F_NOTAP, TR("Codec"), (const char *)0,
                 lvri.codec);
    if (lvri.rate[0])
        lvx_push(lvri.rows, &n, LVRI_MAX_ROWS, LVC_ROW, LVC_TAIL_INFO, LVC_F_NOTAP, TR("Bitrate"), (const char *)0,
                 lvri.rate);
    lvx_push(lvri.rows, &n, LVRI_MAX_ROWS, LVC_ROW, LVC_TAIL_INFO, LVC_F_NOTAP, TR("Source"), (const char *)0,
             lvri.source);
    if (lvri.meta_on) {
        lvx_push(lvri.rows, &n, LVRI_MAX_ROWS, LVC_HDR, 0, 0, TR("Now Playing"), (const char *)0, (const char *)0);
        if (lvri.meta_artist[0] && lvri.meta_title[0]) {
            lvx_push(lvri.rows, &n, LVRI_MAX_ROWS, LVC_ROW, LVC_TAIL_NONE, LVC_F_NOTAP, lvri.meta_title, TR("Title"),
                     (const char *)0);
            lvx_push(lvri.rows, &n, LVRI_MAX_ROWS, LVC_ROW, LVC_TAIL_NONE, LVC_F_NOTAP, lvri.meta_artist, TR("Artist"),
                     (const char *)0);
        } else {
            lvx_push(lvri.rows, &n, LVRI_MAX_ROWS, LVC_ROW, LVC_TAIL_NONE, LVC_F_NOTAP, lvri.meta_line,
                     TR("Now Playing"), (const char *)0);
        }
    }
    if (lvri.url[0]) {
        lvx_push(lvri.rows, &n, LVRI_MAX_ROWS, LVC_HDR, 0, 0, TR("Stream URL"), (const char *)0, (const char *)0);
        lvx_push(lvri.rows, &n, LVRI_MAX_ROWS, LVC_TEXT, 0, LVC_F_CARD | LVC_F_NOTAP, (const char *)0, lvri.url,
                 (const char *)0);
    }
    if (lvri.logo[0]) {
        lvx_push(lvri.rows, &n, LVRI_MAX_ROWS, LVC_HDR, 0, 0, TR("Logo URL"), (const char *)0, (const char *)0);
        lvx_push(lvri.rows, &n, LVRI_MAX_ROWS, LVC_TEXT, 0, LVC_F_CARD | LVC_F_NOTAP, (const char *)0, lvri.logo,
                 (const char *)0);
    }
    lvri.nrows = n;
    lvri.m.count = n;
    ++lvri.m.rev;
}

static int lvri_sync_live(int force) {
    char now_stat[sizeof lvri.stat];
    const char *line = rd_meta_line(), *artist = rd_meta_artist(), *title = rd_meta_title();
    unsigned ser = rd_meta_serial();
    int on = line[0] != 0;
    lvri_status(now_stat, sizeof now_stat);
    if (!force && strcmp(now_stat, lvri.stat) == 0 && ser == lvri.meta_serial && on == lvri.meta_on) return 0;
    snprintf(lvri.stat, sizeof lvri.stat, "%s", now_stat);
    lvri.meta_serial = ser;
    lvri.meta_on = on;
    snprintf(lvri.meta_line, sizeof lvri.meta_line, "%s", line);
    snprintf(lvri.meta_artist, sizeof lvri.meta_artist, "%s", artist);
    snprintf(lvri.meta_title, sizeof lvri.meta_title, "%s", title);
    lvri_rebuild();
    return 1;
}

static void lvri_item(int i, lvc_item *out) { lvx_emit(lvri.rows, lvri.nrows, i, out); }

static int lvri_begin(void *win) {
    const rd_list_t *l = rd_list();
    int at = rd_at();
    const char *nm, *info;
    if (!l || !l->n || at < 0 || at >= l->n) return -1;
    memset(&lvri, 0, sizeof lvri);
    lvri.win = win;
    nm = rd_name(l, at);
    info = rd_info(l, at);
    snprintf(lvri.name, sizeof lvri.name, "%s", nm[0] ? nm : TR("Radio"));
    snprintf(lvri.url, sizeof lvri.url, "%s", rd_url(l, at));
    rd_favicon(info, lvri.logo, sizeof lvri.logo);
    lvri_field(info, 0, lvri.country, sizeof lvri.country);
    lvri_field(info, 1, lvri.codec, sizeof lvri.codec);
    lvri_field(info, 2, lvri.rate, sizeof lvri.rate);
    if (!strcmp(lvri.rate, "0")) lvri.rate[0] = 0;
    if (lvri.rate[0]) snprintf(lvri.rate + strlen(lvri.rate), sizeof lvri.rate - strlen(lvri.rate), " kbps");
    lvri.source = info[0] ? TR("Radio Browser") : TR("Imported");
    lvri.poll_at = time_now_ms();
    lvri.m.title = TR("Station Info");
    lvri.m.large_title = 0;
    lvri.m.right_kind = 1;
    lvri.m.item = lvri_item;
    lvri_sync_live(1);
    lvc_give(&lvri.m, 0);
    return 0;
}

static void lvri_act(int what, int arg) {
    if (lvp_act(what, arg)) return;
    if (what == LVU_BACK || what == LVC_BACK || what == LVC_BACK_POP) {
        lvh_back();
        return;
    }
    if (what == LVC_RIGHT) {
        if (!lvh_player()) m1_open_now_playing();
    }
}

static int lvri_work(void) {
    unsigned now;
    if (lvp_on()) return lvp_work();
    now = time_now_ms();
    if (now - lvri.poll_at < 500u) return 0;
    lvri.poll_at = now;
    if (lvri_sync_live(0)) {
        lvc_redraw();
        return 1;
    }
    return 0;
}

static void lvri_front(void) {
    if (lvp_front()) return;
    if (lvri_sync_live(0)) lvc_redraw();
}

static void lvri_suspend(void) { lvri.off = lvc_off(); }

static void lvri_wake(void) {
    lvri_sync_live(0);
    lvc_give(&lvri.m, lvri.off);
}

static void lvri_end(void) {
    lvp_drop();
    lvri.win = (void *)0;
}

static const lvh_page lvri_page = {
    .name = "radioinfo",
    .view = &lvc_view,
    .begin = lvri_begin,
    .act = lvri_act,
    .work = lvri_work,
    .front = lvri_front,
    .end = lvri_end,
    .dark = lvp_dark,
    .suspend = lvri_suspend,
    .wake = lvri_wake,
    .data = &lvri,
    .size = sizeof lvri,
    .player = 1,
};

int lvradioinfo_open(void) {
    const rd_list_t *l = rd_list();
    int at = rd_at();
    if (lvri.win && m1_is_top(lvri.win)) return 0;
    if (!l || !l->n || at < 0 || at >= l->n) return -1;
    return lvh_open(&lvri_page);
}

/* 7. Song Info (lvsonginfo_open) */
#define LVSI_MAX_ROWS 48
#define LVSI_LOOK_MS 500
#define LVSI_VERSES 150
enum { LVSI_DETAILS, LVSI_LYRICS, LVSI_FILE, LVSI_TABS };

static struct {
    void *rec;
} lvsi_want __attribute__((section(".scratch")));

static struct {
    void *win;
    lvc_model m;
    int off;
    songinfo_meta_t meta;
    lvc_songhead_data head;
    int head_h;
    unsigned *cover;
    int tile;
    unsigned look; /* a cover still on its way: when to look again */
    char td_id[TD_ID];
    unsigned td_gen;
    int td_cred_loaded;
    td_credits_t credits;
    lvx_row rows[LVSI_MAX_ROWS];
    int nrows, tab;
    int tabs[LVSI_TABS], ntab; /* the tabs this track has, 0: one page with all of it */
    char *lyr; /* the words, once lyr_cut what verse points into */
    int lyr_cut;
    const char *verse[LVSI_VERSES];
    unsigned char verse_val[LVSI_VERSES]; /* LVC_TXT_FIRST .. */
    int nverse;
} lvsi __attribute__((section(".scratch")));

static void lvsi_item(int i, lvc_item *out) {
    if (i >= lvsi.nrows && i < lvsi.nrows + lvsi.nverse) {
        out->kind = LVC_TEXT, out->tail = LVC_TXT_BODY, out->flags = LVC_F_CARD | LVC_F_NOTAP;
        out->sub = lvsi.verse[i - lvsi.nrows], out->val = lvsi.verse_val[i - lvsi.nrows];
        return;
    }
    lvx_emit(lvsi.rows, lvsi.nrows, i, out);
    if (out->kind == LVC_ROW || out->kind == LVC_HDR || out->kind == LVC_TEXT) out->flags |= LVC_F_SMALL;
    if (out->kind == LVC_ROW && out->tail == LVC_TAIL_INFO && !lvc_info_fits(out->title, out->value))
        out->sub = out->value, out->value = (const char *)0, out->tail = LVC_TAIL_NONE;
    if (out->kind == LVC_SEG)
        for (out->val = 0; out->val + 1 < lvsi.ntab && lvsi.tabs[out->val] != lvsi.tab;) ++out->val;
    if (out->kind == LVC_GAP && i == 2 &&
        lvsi.ntab) /* (the tabs have room of their own; an empty tab's note stands lower) */
        out->max_v = lvsi.nrows > i + 1 && lvsi.rows[i + 1].kind == LVC_NOTE ? 84 : 8;
    if (out->kind == LVC_NOTE) out->flags |= LVC_F_CENTER;
    if (out->kind != LVC_CUSTOM) return;
    if (!lvsi.head_h) lvsi.head_h = lvc_songhead_h(&lvsi.head); /* (not in begin: the fonts are not set yet) */
    out->max_v = lvsi.head_h, out->extra = &lvsi.head;
}

/* The head's cover: the album's cache file, else the no-cover tile. */
static void lvsi_cover(void) {
    enum { SIDE = LVC_SONGHEAD_SIDE };
    unsigned *px = calloc(SIDE * SIDE, 4);
    if (!px) return;
    lvsi.tile = COVER_REAL;
    if (!lvsi.meta.cover[0] || !cc_decode(lvsi.win, lvsi.meta.cover, 1, SIDE, 1, px)) {
        lvx_placeholder(lvsi.win, px, SIDE);
        lvsi.tile = cover_place_kind();
    }
    lvh_round(px, SIDE, cover_radius(SIDE));
    lvsi.cover = px;
}

static int lvsi_relight(void) {
    enum { SIDE = LVC_SONGHEAD_SIDE };
    if (!lvsi.cover || !cover_place_stale(lvsi.tile)) return 0;
    lvx_placeholder(lvsi.win, lvsi.cover, SIDE);
    lvh_round(lvsi.cover, SIDE, cover_radius(SIDE));
    lvsi.tile = cover_place_kind();
    return 1;
}

/* A server's cover that was not there as the page opened. */
static int lvsi_late(void) {
    enum { SIDE = LVC_SONGHEAD_SIDE };
    unsigned now = time_now_ms();
    int ok;
    if (!lvsi.cover || lvsi.tile == COVER_REAL || !lvsi.meta.cover[0] || (int)(now - lvsi.look) < 0) return 0;
    lvsi.look = now + LVSI_LOOK_MS;
    if (cc_file_size(lvsi.meta.cover + 7) <= 0) return 0;
    ok = cc_decode(lvsi.win, lvsi.meta.cover, 1, SIDE, 1, lvsi.cover);
    if (ok)
        lvsi.tile = COVER_REAL;
    else
        lvsi.meta.cover[0] = 0, lvx_placeholder(lvsi.win, lvsi.cover, SIDE); /* (no picture: not again) */
    lvh_round(lvsi.cover, SIDE, cover_radius(SIDE));
    return 1;
}

static const char *lvsi_text(int id) { return songinfo_text(&lvsi.meta, id); }

/* A card of the texts from..to that the track has: under a heading, or a gap. */
static void lvsi_texts(int *n, const char *hdr, int from, int to) {
    static const char *const label[GI_TEXTS] = {
        [GI_ALBUM_ARTIST] = "Album Artist",
        [GI_COMPOSER] = "Composer",
        [GI_LYRICIST] = "Lyricist",
        [GI_CONDUCTOR] = "Conductor",
        [GI_PRODUCER] = "Producer",
        [GI_REMIXER] = "Remixer",
        [GI_GENRE] = "Genre",
        [GI_YEAR] = "Year",
        [GI_TRACK] = "Track",
        [GI_DISC] = "Disc",
        [GI_BPM] = "BPM",
        [GI_GROUPING] = "Grouping",
        [GI_COMPILATION] = "Compilation",
        [GI_LABEL] = "Label",
        [GI_SORT_TITLE] = "Title",
        [GI_SORT_ARTIST] = "Artist",
        [GI_SORT_ALBUM] = "album",
        [GI_SORT_ALBUM_ARTIST] = "Album Artist",
        [GI_SORT_COMPOSER] = "Composer",
        [GI_ADDED] = "Date Added",
        [GI_MODIFIED] = "Date Modified",
    };
    int i, any = 0;
    for (i = from; i <= to; ++i) {
        if (!lvsi_text(i)[0]) continue;
        if (!any++)
            lvx_push(lvsi.rows, n, LVSI_MAX_ROWS, hdr ? LVC_HDR : LVC_GAP, 0, 0, hdr, (const char *)0, (const char *)0);
        lvx_push(lvsi.rows, n, LVSI_MAX_ROWS, LVC_ROW, LVC_TAIL_INFO, LVC_F_NOTAP, TR(label[i]), (const char *)0,
                 lvsi_text(i));
    }
}

static void lvsi_para(int *n, const char *hdr, const char *text) {
    if (!text[0]) return;
    lvx_push(lvsi.rows, n, LVSI_MAX_ROWS, LVC_HDR, 0, 0, hdr, (const char *)0, (const char *)0);
    lvx_push(lvsi.rows, n, LVSI_MAX_ROWS, LVC_TEXT, 0, LVC_F_CARD | LVC_F_NOTAP, (const char *)0, text,
             (const char *)0);
}

/* The lyrics in blocks the page shows whole. Once a page. */
static void lvsi_lyrics(void) {
    char *text = lvsi.lyr;
    int i;
    if (lvsi.lyr_cut) return;
    lvsi.lyr_cut = 1, lvsi.lyr = (char *)0;
    if (!text) text = songinfo_lyrics(lvsi.meta.file);
    if (!text) return;
    lvsi.nverse = lvtext_split_para(text, 2, 0, &lvsi.lyr, lvsi.verse, lvsi.verse_val, LVSI_VERSES);
    free(text);
    for (i = 0; i < lvsi.nverse; ++i)
        lvsi.verse_val[i] =
            (i ? lvsi.verse_val[i] ? 0 : LVC_TXT_PARA : LVC_TXT_FIRST) | (i == lvsi.nverse - 1 ? LVC_TXT_LAST : 0);
}

static void lvsi_build_audio(int *n) {
    int at = *n;
    lvx_push(lvsi.rows, n, LVSI_MAX_ROWS, LVC_GAP, 0, 0, (const char *)0, (const char *)0, (const char *)0);
    if (lvsi_text(GI_SOURCE)[0])
        lvx_push(lvsi.rows, n, LVSI_MAX_ROWS, LVC_ROW, LVC_TAIL_INFO, LVC_F_NOTAP, TR("Source"), (const char *)0,
                 lvsi_text(GI_SOURCE));
    if (lvsi.meta.fmt[0])
        lvx_push(lvsi.rows, n, LVSI_MAX_ROWS, LVC_ROW, LVC_TAIL_INFO, LVC_F_NOTAP, TR("Format"), (const char *)0,
                 lvsi.meta.fmt);
    if (lvsi.meta.rate[0])
        lvx_push(lvsi.rows, n, LVSI_MAX_ROWS, LVC_ROW, LVC_TAIL_INFO, LVC_F_NOTAP, TR("Sample Rate"), (const char *)0,
                 lvsi.meta.rate);
    if (lvsi.meta.bits[0])
        lvx_push(lvsi.rows, n, LVSI_MAX_ROWS, LVC_ROW, LVC_TAIL_INFO, LVC_F_NOTAP, TR("Bit Depth"), (const char *)0,
                 lvsi.meta.bits);
    if (lvsi_text(GI_CHANNELS)[0])
        lvx_push(lvsi.rows, n, LVSI_MAX_ROWS, LVC_ROW, LVC_TAIL_INFO, LVC_F_NOTAP, TR("Channels"), (const char *)0,
                 lvsi_text(GI_CHANNELS));
    if (lvsi.meta.br[0])
        lvx_push(lvsi.rows, n, LVSI_MAX_ROWS, LVC_ROW, LVC_TAIL_INFO, LVC_F_NOTAP, TR("Bitrate"), (const char *)0,
                 lvsi.meta.br);
    if (lvsi.meta.dur[0])
        lvx_push(lvsi.rows, n, LVSI_MAX_ROWS, LVC_ROW, LVC_TAIL_INFO, LVC_F_NOTAP, TR("Duration"), (const char *)0,
                 lvsi.meta.dur);
    if (lvsi.meta.size[0])
        lvx_push(lvsi.rows, n, LVSI_MAX_ROWS, LVC_ROW, LVC_TAIL_INFO, LVC_F_NOTAP, TR("File Size"), (const char *)0,
                 lvsi.meta.size);
    if (*n == at + 1) *n = at;
}

static void lvsi_build_place(int *n) {
    lvsi_texts(n, 0, GI_ADDED, GI_MODIFIED);
    lvsi_para(n, TR("player_location"), lvsi.meta.path);
}

/* A song's own file has a File tab; without one the same cards stand among the details. */
static void lvsi_build_details(int *n) {
    int i, all = !lvsi.meta.file[0];
    lvsi_texts(n, 0, GI_ALBUM_ARTIST, GI_LABEL);
    if (all) lvsi_build_audio(n);
    if (lvsi.credits.n > 0) {
        lvx_push(lvsi.rows, n, LVSI_MAX_ROWS, LVC_HDR, 0, 0, TR("Credits"), (const char *)0, (const char *)0);
        for (i = 0; i < lvsi.credits.n; ++i)
            lvx_push(lvsi.rows, n, LVSI_MAX_ROWS, LVC_ROW, LVC_TAIL_NONE, LVC_F_NOTAP, lvsi.credits.v[i].role,
                     lvsi.credits.v[i].names, (const char *)0);
    }
    lvsi_texts(n, TR("Sort As"), GI_SORT_TITLE, GI_SORT_COMPOSER);
    if (all) lvsi_build_place(n);
    lvsi_para(n, TR("Comments"), lvsi_text(GI_COMMENTS));
    lvsi_para(n, TR("Copyright"), lvsi_text(GI_COPYRIGHT));
}

/* A song with a file: Details (when it has tags), Lyrics, File. Else Details and the lyrics a server's track has in memory. */
static void lvsi_pick_tabs(void) {
    int n = 0, file = lvsi.meta.file[0] != 0;
    lvsi.ntab = 0;
    if (file) lvsi_build_details(&n);
    if (!file || n) lvsi.tabs[lvsi.ntab++] = LVSI_DETAILS;
    if (file && !n) lvsi.tabs[lvsi.ntab++] = LVSI_FILE; /* (no tags: the file comes first) */
    if (file || lvsi.lyr) lvsi.tabs[lvsi.ntab++] = LVSI_LYRICS;
    if (file && n) lvsi.tabs[lvsi.ntab++] = LVSI_FILE;
    lvsi.tab = lvsi.tabs[0];
    if (lvsi.ntab == 1) lvsi.ntab = 0;
}

static void lvsi_build_rows(void) {
    static const char *const name[LVSI_TABS] = {"Details", "Lyrics", "File"};
    int n = 0, top;
    lvx_push(lvsi.rows, &n, LVSI_MAX_ROWS, LVC_CUSTOM, LVC_CUST_SONGHEAD, LVC_F_NOTAP, (const char *)0, (const char *)0,
             (const char *)0);
    if (lvsi.ntab)
        lvx_push(lvsi.rows, &n, LVSI_MAX_ROWS, LVC_SEG, 0, 0, TR(name[lvsi.tabs[0]]), TR(name[lvsi.tabs[1]]),
                 lvsi.ntab > 2 ? TR(name[lvsi.tabs[2]]) : (const char *)0);
    top = n;
    if (lvsi.tab == LVSI_DETAILS)
        lvsi_build_details(&n);
    else if (lvsi.tab == LVSI_FILE)
        lvsi_build_audio(&n), lvsi_build_place(&n);
    else
        lvsi_lyrics();
    if (lvsi.tab == LVSI_LYRICS && lvsi.nverse)
        lvx_push(lvsi.rows, &n, LVSI_MAX_ROWS, LVC_GAP, 0, 0, (const char *)0, (const char *)0, (const char *)0);
    else if (n == top) {
        lvx_push(lvsi.rows, &n, LVSI_MAX_ROWS, LVC_GAP, 0, 0, (const char *)0, (const char *)0, (const char *)0);
        lvx_push(lvsi.rows, &n, LVSI_MAX_ROWS, LVC_NOTE, 0, 0,
                 lvsi.tab == LVSI_LYRICS ? TR("player_nolyric") : TR("No info available"), (const char *)0,
                 (const char *)0);
    }
    lvsi.nrows = n;
    lvsi.m.count = n + (lvsi.tab == LVSI_LYRICS ? lvsi.nverse : 0);
    ++lvsi.m.rev;
}

static int lvsi_begin(void *win) {
    void *rec = lvsi_want.rec;
    td_track_t tr;
    lvsi_want.rec = (void *)0;
    memset(&lvsi, 0, sizeof lvsi);
    lvsi.win = win;
    if (!rec || songinfo_probe(rec, &lvsi.meta) < 0) return -1;

    lvc_extra_init();
    lvsi_cover();
    lvsi.head.cover = lvsi.cover;
    lvsi.head.title = lvsi.meta.title[0] ? lvsi.meta.title : TR("Unknown");
    lvsi.head.artist = lvsi.meta.artist, lvsi.head.album = lvsi.meta.album;
    if (lvsi_text(GI_SOURCE)[0])
        lvsi.lyr = songinfo_sent(rec, lvsi.meta.file[0] != 0); /* (a file's wait for the tab) */
    lvsi_pick_tabs();
    if (tds_track(rec, &tr) && tr.id[0]) {
        td_str_copy(lvsi.td_id, sizeof lvsi.td_id, tr.id);
        tda_reopen(TD_K_TRACK_CREDITS, lvsi.td_id);
        if (tda_state(TD_K_TRACK_CREDITS, lvsi.td_id, (int *)0) == TD_ST_OK) {
            tda_track_credits(lvsi.td_id, &lvsi.credits);
            lvsi.td_cred_loaded = 1;
        } else if (tda_state(TD_K_TRACK_CREDITS, lvsi.td_id, (int *)0) == TD_ST_NONE) {
            tda_fetch_track_credits(lvsi.td_id);
        }
        lvsi.td_gen = tda_gen();
    }
    lvsi.m.title = TR("Get Info");
    lvsi.m.large_title = 0;
    lvsi.m.right_kind = 1;
    lvsi.m.item = lvsi_item;
    lvsi_build_rows();
    lvc_give(&lvsi.m, 0);
    return 0;
}

static void lvsi_act(int what, int arg) {
    if (lvp_act(what, arg)) return;
    if (what == LVU_BACK || what == LVC_BACK || what == LVC_BACK_POP) {
        lvh_back();
        return;
    }
    if (what == LVC_SEG_ACT && (arg & 0xff) < lvsi.ntab && lvsi.tabs[arg & 0xff] != lvsi.tab) {
        lvsi.tab = lvsi.tabs[arg & 0xff];
        lvsi_build_rows();
        lvc_reload(&lvsi.m, lvc_off(), 0);
        return;
    }
    if (what == LVC_RIGHT) {
        if (!lvh_player()) m1_open_now_playing();
    }
}

static int lvsi_work(void) {
    if (lvp_on()) return lvp_work();
    if (lvsi.td_id[0] && !lvsi.td_cred_loaded && tda_gen() != lvsi.td_gen) {
        lvsi.td_gen = tda_gen();
        if (tda_state(TD_K_TRACK_CREDITS, lvsi.td_id, (int *)0) == TD_ST_OK) {
            lvsi.td_cred_loaded = 1;
            tda_free_credits(&lvsi.credits);
            if (tda_track_credits(lvsi.td_id, &lvsi.credits) > 0) {
                lvsi_build_rows();
                lvc_reload(&lvsi.m, lvc_off(), 0);
                return 1;
            }
        }
    }
    if (lvsi_relight() || lvsi_late()) {
        lvc_redraw();
        return 1;
    }
    return 0;
}

static void lvsi_front(void) { lvp_front(); }

static void lvsi_suspend(void) { lvsi.off = lvc_off(); }

static void lvsi_wake(void) {
    lvsi_relight();
    lvc_extra_init();
    lvc_give(&lvsi.m, lvsi.off);
}

static void lvsi_end(void) {
    lvp_drop();
    tda_free_credits(&lvsi.credits);
    free(lvsi.cover), lvsi.cover = (unsigned *)0;
    free(lvsi.lyr), lvsi.lyr = (char *)0;
    lvsi.win = (void *)0;
}

static const lvh_page lvsi_page = {
    .name = "songinfo",
    .view = &lvc_view,
    .begin = lvsi_begin,
    .act = lvsi_act,
    .work = lvsi_work,
    .front = lvsi_front,
    .end = lvsi_end,
    .dark = lvp_dark,
    .suspend = lvsi_suspend,
    .wake = lvsi_wake,
    .data = &lvsi,
    .size = sizeof lvsi,
    .player = 1,
};

int lvsonginfo_open(void *rec) {
    if (!rec) return -1;
    if (lvsi.win && m1_is_top(lvsi.win)) return 0;
    lvsi_want.rec = rec;
    return lvh_open(&lvsi_page);
}

/* 8. Cover & Unsupported Files List (lvcovlist_open, virtualized lvl_view — no row cap) */
static struct {
    int kind;
    const unsigned short *idx;
    unsigned n;
} lvcl_want __attribute__((section(".scratch")));

static struct {
    void *win;
    lvl_model m;
    int off;
    void *albums;
    unsigned *order;
    unsigned short *idx;
    unsigned n;
    int kind, files;
    char row_title[96], row_sub[96];
} lvcl __attribute__((section(".scratch")));

static void lvcl_item(int i, lvl_item *out) {
    if (i < 0 || (unsigned)i >= lvcl.n) return;
    out->flags = LVL_ROW_NOHOLD;
    if (lvcl.files) {
        char path[96], *base = (char *)0, *p;
        setfiles_old_name(lvcl.idx[i], path, sizeof path);
        for (p = path; *p; ++p)
            if (*p == '/') base = p;
        if (base) {
            unsigned dlen = (unsigned)(base - path);
            if (dlen >= sizeof lvcl.row_sub) dlen = sizeof lvcl.row_sub - 1;
            memcpy(lvcl.row_sub, path, dlen);
            lvcl.row_sub[dlen] = 0;
            snprintf(lvcl.row_title, sizeof lvcl.row_title, "%s", base + 1);
        } else {
            snprintf(lvcl.row_title, sizeof lvcl.row_title, "%s", path);
            lvcl.row_sub[0] = 0;
        }
        out->title = lvcl.row_title;
        out->sub = lvcl.row_sub;
    } else {
        void *rec = cc_row(lvcl.albums, lvcl.order, lvcl.idx[i]);
        out->title = cc_str(rec, REC_ALBUM);
        out->sub = cc_str(rec, REC_ARTIST);
    }
}

static int lvcl_begin(void *win) {
    static const lvu_nav nav[] = {{7, 44, LVU_BACK, "ah_nav_back", "ah_nav_back_down"},
                                  {260, 60, LVL_PLAYER, "ah_nav_play", "ah_nav_play_down"}};
    int kind = lvcl_want.kind;
    const unsigned short *idx = lvcl_want.idx;
    unsigned n = lvcl_want.n, i, m;
    lvcl_want.idx = (const unsigned short *)0, lvcl_want.n = 0;
    memset(&lvcl, 0, sizeof lvcl);
    lvcl.win = win;
    lvcl.kind = kind;
    lvcl.files = kind == 2;

    if (lvcl.files) {
        unsigned total = setfiles_old_n();
        lvcl.idx = total ? calloc(total, sizeof *lvcl.idx) : (unsigned short *)0;
        for (i = 0; lvcl.idx && i < total; ++i)
            if (setfiles_old_present(i)) lvcl.idx[lvcl.n++] = (unsigned short)i;
    } else {
        lvcl.albums = cc_albums();
        lvcl.order = cc_album_order(lvcl.albums);
        m = lvcl.albums ? deque_size(lvcl.albums) : 0;
        lvcl.idx = n ? calloc(n, sizeof *lvcl.idx) : (unsigned short *)0;
        for (i = 0; lvcl.idx && i < n; ++i)
            if (idx[i] < m) lvcl.idx[lvcl.n++] = idx[i];
    }

    lvcl.m.title = kind == 2 ? TR("Unsupported Files") : kind ? TR("Missing Covers") : TR("No Art");
    lvcl.m.head = LVL_COMPACT;
    lvcl.m.shape = LVL_ROWS;
    lvcl.m.side = 0;
    lvcl.m.text_x = 16;
    lvcl.m.centre = 1;
    lvcl.m.tail = lvcl.files ? LVL_BARE : LVL_CHEVRON;
    lvcl.m.nopin = 1;
    lvcl.m.nav = nav;
    lvcl.m.nnav = 2;
    lvcl.m.title_end = 260;
    lvcl.m.empty = lvcl.files ? TR("No unsupported files") : TR("No albums");
    lvcl.m.foot = "";
    lvcl.m.item = lvcl_item;
    lvcl.m.count = (int)lvcl.n;
    lvl_give(&lvcl.m, 0);
    return 0;
}

static void lvcl_act(int what, int arg) {
    if (lvp_act(what, arg)) return;
    if (what == LVU_BACK) {
        lvh_back();
        return;
    }
    if (what == LVL_PLAYER) {
        if (!lvh_player()) m1_open_now_playing();
        return;
    }
    if (what == LVL_OPEN && arg >= 0 && (unsigned)arg < lvcl.n) {
        if (lvcl.files) {
            unsigned i;
            if (!pod_confirm(TR("Delete this unsupported file?"))) return;
            if (setfiles_old_delete(lvcl.idx[arg]) != 0) {
                pod_toast(TR("Storage unavailable"));
                return;
            }
            for (i = (unsigned)arg; i + 1 < lvcl.n; ++i) lvcl.idx[i] = lvcl.idx[i + 1];
            --lvcl.n;
            lvcl.m.count = (int)lvcl.n;
            lvl_changed(1);
        } else {
            unsigned d = lvcl.idx[arg];
            cc_open_album((void *)0, 0, (int)(lvcl.order ? lvcl.order[d] : d));
        }
    }
}

static int lvcl_work(void) { return lvp_on() ? lvp_work() : 0; }

static void lvcl_front(void) { lvp_front(); }

static void lvcl_suspend(void) { lvcl.off = lvl_off(); }

static void lvcl_wake(void) { lvl_give(&lvcl.m, lvcl.off); }

static void lvcl_end(void) {
    if (lvcl.albums) deque_destroy(lvcl.albums), lvcl.albums = (void *)0;
    free(lvcl.order), lvcl.order = (unsigned *)0;
    free(lvcl.idx), lvcl.idx = (unsigned short *)0;
    lvp_drop();
    lvcl.win = (void *)0;
}

static const lvh_page lvcl_page = {
    .name = "covlist",
    .view = &lvl_view,
    .begin = lvcl_begin,
    .act = lvcl_act,
    .work = lvcl_work,
    .front = lvcl_front,
    .end = lvcl_end,
    .dark = lvp_dark,
    .suspend = lvcl_suspend,
    .wake = lvcl_wake,
    .player = 1,
};

int lvcovlist_open(int kind, const unsigned short *idx, unsigned n) {
    lvcl_want.kind = kind;
    lvcl_want.idx = idx;
    lvcl_want.n = n;
    return lvh_open(&lvcl_page);
}
