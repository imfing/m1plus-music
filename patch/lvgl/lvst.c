/* The LVGL Listening Stats & Ranking view (docs/modules/listens.md, docs/modules/lvgl.md):
 *   - Level 0 (Dashboard): collapsing large title "Listening Stats", Week | Month segmented control, period stepper,
 *     hero total, counts & delta, interactive bar chart (hold/scrub on Week inspects individual days), empty notes,
 *     and grouped Most Played card (Top Song, Top Artist, Top Album).
 *   - Level 1 (Ranking): "Most Played" navbar title, period subtitle, Songs | Artists | Albums segmented control,
 *     and smooth-scrolling ranked list with lazy art thumbnails and LVGL Now Playing layer.
 * patch/lvstats.c is the stock side.
 *
 * Copyright (c) 2026 Xin. MIT licence (see LICENSE). Uses LVGL (https://github.com/lvgl/lvgl, MIT, Copyright (c) LVGL Kft).
 */
#include "lvcore.h"

#define ST_VIEW_Y LVU_NAV_H
#define ST_VIEW_H (LVU_H - ST_VIEW_Y)
#define ST_PRESS_MS 60
#define ST_NOTE_H 40
#define ST_SEC_H 36
#define ST_BOT_PAD 24
#define ST_ARTS 24
#define ST_BAR_W 0.028f /* critically damped spring for bar heights and hero total, per ms */
#define ST_EDGE 18 /* left-edge swipe back on Ranking level */

enum {
    HIT_NONE = -1,
    HIT_SEG = 100, /* + 0..2 */
    HIT_PREV = 110,
    HIT_NEXT = 111,
    HIT_CHART = 120,
    HIT_ROW = 200 /* + 0..LSS_TOP-1 */
};

static struct {
    const lvst_model *m;
    lv_obj_t *view, *small, *navbox, *navhit;
    const lvu_nav *nav;
    int nnav;
    lvu_scroll s;
    int first_off, drawn, bar, collapsed, content;
    /* Dashboard vertical layout offsets (from content y=0) */
    int head_y, chart_y, note_y, sec_y, rows_y, row_map[3], nrows;
    /* Touch state */
    int pressed, lit, sel_bar, scrub, x0, y0;
    unsigned then, press_at;
    /* Chart bar height & hero total transitions */
    int bar_ready, bar_days, bar_anim;
    float bar_h[31], bar_to[31], bar_v[31];
    unsigned bar_sig;
    int tot_ready, tot_anim;
    float tot_secs, tot_to, tot_v;
    /* Left-edge swipe back on Ranking level */
    int edge_drag, edge_x0, edge_y0, edge_x, edge_last, edge_was;
    unsigned edge_ms, edge_before;
    lv_image_dsc_t art[ST_ARTS];
    int arts;
} st;

static unsigned st_canvas(void) { return lvu_host.light ? lvu_pal.surface : lvu_pal.bg; }
static unsigned st_card_bg(void) { return lvu_host.light ? lvu_pal.bg : lvu_pal.surface; }
static unsigned st_card_press(void) { return lvu_host.light ? lvu_pal.surface2 : lvu_pal.press; }

static void sync_bars(void) {
    const lvst_model *m = st.m;
    int days, i;
    unsigned top = 0, sig = 2166136261u;
    float to[31];
    if (!m || m->level != 0 || m->loading) return;
    days = m->days > 0 ? LV_MIN(m->days, 31) : 7;
    sig = (sig ^ (unsigned)days) * 16777619u;
    sig = (sig ^ (unsigned)m->empty) * 16777619u;
    sig = (sig ^ m->total_secs) * 16777619u;
    for (i = 0; i < days; ++i) {
        sig = (sig ^ m->day_secs[i]) * 16777619u;
        if (m->day_secs[i] > top) top = m->day_secs[i];
    }
    if (st.bar_ready && sig == st.bar_sig) return;
    for (i = 0; i < days; ++i) {
        unsigned v = m->day_secs[i];
        int h = v && top ? (int)((LSC_PH * v + top / 2) / top) : LSC_STUB;
        if (h < LSC_STUB) h = LSC_STUB;
        to[i] = (float)h;
    }
    if (!st.bar_ready) {
        for (i = 0; i < days; ++i) st.bar_h[i] = st.bar_to[i] = to[i], st.bar_v[i] = 0.0f;
        st.bar_anim = 0;
    } else {
        float old_h[31];
        int old_days = st.bar_days > 0 ? st.bar_days : 7;
        lv_memcpy(old_h, st.bar_h, sizeof old_h);
        for (i = 0; i < days; ++i) {
            if (days != old_days) {
                int src = i * old_days / days;
                st.bar_h[i] = old_h[LV_CLAMP(0, src, old_days - 1)];
                st.bar_v[i] = 0.0f;
            }
            st.bar_to[i] = to[i];
        }
        st.bar_anim = 1;
    }
    st.bar_days = days, st.bar_sig = sig, st.bar_ready = 1;
    if (!st.tot_ready) {
        st.tot_secs = st.tot_to = (float)m->total_secs, st.tot_v = 0.0f, st.tot_anim = 0, st.tot_ready = 1;
    } else if (m->total_secs != (unsigned)(st.tot_to + 0.5f)) {
        st.tot_to = (float)m->total_secs, st.tot_anim = 1;
    }
}

/* ---------------------------------------------------------------------------
 * Layout
 */
static int dash_bars_x0(int days, int *bw, int *pitch) {
    *bw = days == 7 ? LSC_WBAR : LSC_MBAR;
    *pitch = days == 7 ? LSC_WPITCH : LSC_MPITCH;
    return BHC_X + (BHC_W - ((days - 1) * *pitch + *bw)) / 2;
}

static int dash_bar_at(int x) {
    int bw, pitch, x0 = dash_bars_x0(7, &bw, &pitch);
    int t = x - x0 + (pitch - bw) / 2, i = t < 0 ? 0 : t / pitch;
    return LV_CLAMP(0, i, 6);
}

static void lay_out(void) {
    const lvst_model *m = st.m;
    int y = 0, k;
    st.nrows = 0;
    if (!m) {
        st.content = 0, st.s.view = ST_VIEW_H, st.s.end = 0;
        return;
    }
    if (m->level == 0) {
        y = SG_TITLE_H;
        st.head_y = y, y += LSH_H;
        st.chart_y = y, y += LSC_H;
        st.note_y = y;
        if (m->empty && m->empty_note && *m->empty_note) y += ST_NOTE_H;
        st.sec_y = y;
        for (k = 0; k < 3; ++k)
            if (m->has_row[k]) st.row_map[st.nrows++] = k;
        if (st.nrows) y += ST_SEC_H;
        st.rows_y = y;
        y += st.nrows * LSR_H + ST_BOT_PAD;
    } else {
        st.head_y = 0, y = LKH_H;
        st.note_y = y;
        if (!m->rcount && m->empty_note && *m->empty_note) y += ST_NOTE_H;
        st.rows_y = y;
        y += m->rcount * LKR_H + ST_BOT_PAD;
    }
    st.content = y;
    st.s.view = ST_VIEW_H, st.s.end = LV_MAX(y - ST_VIEW_H, 0), st.s.tap_v = 0.2f;
}

static int inside(int x, int y, int x0, int y0, int w, int h) { return x >= x0 && x < x0 + w && y >= y0 && y < y0 + h; }

static int hit_at(int x, int y) {
    const lvst_model *m = st.m;
    int cy = y - ST_VIEW_Y + st.s.off;
    if (!m || y < ST_VIEW_Y) return HIT_NONE;
    if (m->level == 0) {
        if (inside(x, cy, BHC_X, st.head_y, BHC_W, LSH_SEG_H))
            return HIT_SEG + LV_CLAMP(0, (x - BHC_X) * m->nseg / BHC_W, m->nseg - 1);
        if (cy >= st.head_y + LSH_STEP_Y && cy < st.head_y + LSH_STEP_Y + LSH_STEP_H) {
            if (x < 72) return m->earlier ? HIT_PREV : HIT_NONE;
            if (x >= LVU_W - 72) return m->later ? HIT_NEXT : HIT_NONE;
        }
        if (m->days == 7 && !m->loading && !m->empty && inside(x, cy, BHC_X, st.chart_y, BHC_W, LSC_H))
            return HIT_CHART;
        if (st.nrows && inside(x, cy, BHC_X, st.rows_y, BHC_W, st.nrows * LSR_H)) {
            int r = (cy - st.rows_y) / LSR_H;
            if (r >= 0 && r < st.nrows) return HIT_ROW + st.row_map[r];
        }
    } else {
        if (inside(x, cy, BHC_X, LKH_SEG_Y, BHC_W, LKH_SEG_H))
            return HIT_SEG + LV_CLAMP(0, (x - BHC_X) * m->nseg / BHC_W, m->nseg - 1);
        if (m->rcount && cy >= st.rows_y && cy < st.rows_y + m->rcount * LKR_H) {
            int r = (cy - st.rows_y) / LKR_H;
            if (r >= 0 && r < m->rcount) return HIT_ROW + r;
        }
    }
    return HIT_NONE;
}

/* ---------------------------------------------------------------------------
 * Drawing helpers
 */
static void put_seg(lv_layer_t *l, int x, int y, int w, int h, const char *const *lab, int n, int at) {
    lvu_put_seg(l, x, y, w, h, lab, n, at);
}

static void put_chev_dir(lv_layer_t *l, int cx, int cy, int right, int enabled) {
    /* Draw a clean 7x12 chevron glyph using pod_chev (or simple crisp lines for left arrow). */
    const lv_image_dsc_t *g = lvu_pic_of("pod_chev");
    int opa = enabled ? 220 : 60;
    if (right && g) {
        lvu_put_image(l, g, cx - (int)g->header.w / 2, cy - (int)g->header.h / 2, 256, opa);
        return;
    }
    /* Left arrow (or fallback): crisp 2-segment polyline */
    {
        lv_draw_line_dsc_t d;
        lv_draw_line_dsc_init(&d);
        d.color = lvu_rgb(enabled ? lvu_pal.text2 : lvu_pal.text3);
        d.width = 2, d.opa = (lv_opa_t)opa, d.round_start = 1, d.round_end = 1;
        int dx = right ? 4 : -4;
        d.p1.x = cx - dx / 2, d.p1.y = cy - 6, d.p2.x = cx + dx, d.p2.y = cy;
        lv_draw_line(l, &d);
        d.p1.x = cx + dx, d.p1.y = cy, d.p2.x = cx - dx / 2, d.p2.y = cy + 6;
        lv_draw_line(l, &d);
    }
}

static void put_dash(lv_layer_t *l, int oy) {
    const lvst_model *m = st.m;
    const lv_image_dsc_t *chev = lvu_pic_of("pod_chev");
    char fit[96];
    int y, i, k;
    /* Large title */
    if (oy + SG_TITLE_H > ST_VIEW_Y) {
        lvu_fit(fit, sizeof fit, m->title ? m->title : "", 32, SG_TITLE_W);
        lvu_put_text(l, fit, SG_TITLE_X, oy, SG_TITLE_W, SG_TITLE_H, 32, lvu_pal.text, LV_TEXT_ALIGN_LEFT, 1);
    }
    /* Head: segmented control, stepper, hero total, counts & delta */
    y = oy + st.head_y;
    if (y + LSH_H > ST_VIEW_Y && y < LVU_H) {
        put_seg(l, BHC_X, y, BHC_W, LSH_SEG_H, m->seg, m->nseg, m->seg_at);
        put_chev_dir(l, LSH_CHEV_L + 4, y + LSH_STEP_CY, 0, m->earlier);
        put_chev_dir(l, LSH_CHEV_R + 4, y + LSH_STEP_CY, 1, m->later);
        if (m->period && *m->period) {
            lvu_fit(fit, sizeof fit, m->period, 20, 210);
            lvu_put_text(l, fit, 55, y + LSH_STEP_CY - 13, 210, 26, 20, lvu_pal.text, LV_TEXT_ALIGN_CENTER, 1);
        }
        /* Hero total on one baseline (LSH_BASE) */
        if (!m->loading && m->ntot > 0) {
            int tx = LSH_X;
            char anim_n[2][16];
            unsigned show_m = ((unsigned)LV_MAX(0.0f, st.tot_secs) + 30u) / 60u;
            for (k = 0; k < m->ntot; ++k) {
                const char *num = m->tot_num[k];
                if (st.tot_anim) {
                    if (m->ntot == 2)
                        lv_snprintf(anim_n[k], sizeof anim_n[k], k ? "%02u" : "%u", k ? show_m % 60u : show_m / 60u);
                    else
                        lv_snprintf(anim_n[k], sizeof anim_n[k], "%u", show_m);
                    num = anim_n[k];
                }
                if (num && *num) {
                    int w = lvu_text_w(num, LSH_NUM_PX) + 2;
                    lvu_put_text(l, num, tx, y + LSH_BASE - LSH_NUM_ASC, w, LSH_NUM_PX, LSH_NUM_PX, lvu_pal.text,
                                 LV_TEXT_ALIGN_LEFT, 1);
                    tx += w + LSH_NUM_GAP;
                }
                if (m->tot_unit[k] && *m->tot_unit[k]) {
                    int w = lvu_text_w(m->tot_unit[k], LSH_UNIT_PX) + 2;
                    lvu_put_text(l, m->tot_unit[k], tx, y + LSH_BASE - LSH_UNIT_ASC, w, LSH_UNIT_PX, LSH_UNIT_PX,
                                 lvu_pal.text2, LV_TEXT_ALIGN_LEFT, 1);
                    tx += w + LSH_UNIT_GAP;
                }
            }
        }
        if (m->counts && *m->counts) {
            lvu_fit(fit, sizeof fit, m->counts, 16, BHC_W - 28);
            lvu_put_text(l, fit, LSH_X, y + LSH_SUB_CY - 11, BHC_W - 28, 22, 16, lvu_pal.text2, LV_TEXT_ALIGN_LEFT, 1);
        }
        if (m->delta && *m->delta) {
            lvu_fit(fit, sizeof fit, m->delta, 15, BHC_W - 28);
            lvu_put_text(l, fit, LSH_X, y + LSH_DELTA_CY - 10, BHC_W - 28, 20, 15, lvu_pal.text2, LV_TEXT_ALIGN_LEFT,
                         1);
        }
    }
    /* Chart card */
    y = oy + st.chart_y;
    if (y + LSC_H > ST_VIEW_Y && y < LVU_H) {
        int days = m->days > 0 ? m->days : 7, bw, pitch, x0 = dash_bars_x0(days, &bw, &pitch), most = -1;
        unsigned top = 0, hot = lvu_accent(lvu_host.light ? 0x1C1C1E : 0xFFFFFF);
        unsigned grey = lvu_host.light ? 0xAEAEB2 : (LSC_BAR_RGB * 0x010101u);
        unsigned stub = lvu_host.light ? 0xD1D1D6 : 0x3A3A3C;
        int hot_i;
        lvu_put_fill(l, BHC_X, y, BHC_W, LSC_H, st_card_bg(), 255, BHC_R);
        if (m->chart_cap && *m->chart_cap)
            lvu_put_text(l, m->chart_cap, BHC_X + 14, y + LSC_TOP_CY - 10, 180, 20, 15, lvu_pal.text2,
                         LV_TEXT_ALIGN_LEFT, 1);
        if (m->chart_val && *m->chart_val)
            lvu_put_text(l, m->chart_val, BHC_X + BHC_W - 14 - 110, y + LSC_TOP_CY - 10, 110, 20, 15,
                         st.sel_bar >= 0 ? lvu_accent(lvu_pal.text) : lvu_pal.text, LV_TEXT_ALIGN_RIGHT, 1);
        if (!m->loading || st.bar_ready) {
            int draw_days = m->loading ? st.bar_days : days;
            int dbw, dpitch, dx0 = dash_bars_x0(draw_days, &dbw, &dpitch);
            int drbar = draw_days == 7 ? LSC_WR : LSC_MR;
            if (!m->loading) {
                for (i = 0; i < days; ++i)
                    if (m->day_secs[i] > top) top = m->day_secs[i], most = i;
            }
            hot_i = m->loading ? -1 : st.sel_bar >= 0 ? st.sel_bar : most;
            for (i = 0; i < draw_days; ++i) {
                unsigned v = m->loading ? 0 : m->day_secs[i];
                unsigned col = i == hot_i ? hot : (v || (m->loading && st.bar_h[i] > LSC_STUB + 1)) ? grey : stub;
                int h = st.bar_ready && i < st.bar_days ? (int)(st.bar_h[i] + 0.5f)
                        : v && top                      ? (int)((LSC_PH * v + top / 2) / top)
                                                        : LSC_STUB;
                int bx = dx0 + i * dpitch, rr;
                if (h < LSC_STUB) h = LSC_STUB;
                if (h > LSC_PH) h = LSC_PH;
                rr = drbar < h / 2 ? drbar : h / 2;
                lvu_put_fill(l, bx, y + LSC_PY0 + LSC_PH - h, dbw, h, col, 255, rr);
            }
        }
        /* Day labels */
        for (k = 0; k < 7; ++k) {
            int idx = days == 7 ? k : 7 * k;
            if (!m->day_lab[k][0] || idx >= days) continue;
            lvu_put_text(l, m->day_lab[k], x0 + idx * pitch + bw / 2 - 18, y + LSC_LAB_CY - 9, 36, 18, 12,
                         days == 7 && st.sel_bar == k ? lvu_pal.text : lvu_pal.text2, LV_TEXT_ALIGN_CENTER, 1);
        }
    }
    /* Empty note */
    if (m->empty && m->empty_note && *m->empty_note) {
        y = oy + st.note_y;
        lvu_put_text(l, m->empty_note, 16, y + 10, LVU_W - 32, 24, 16, lvu_pal.text2, LV_TEXT_ALIGN_CENTER, 1);
    }
    /* Most Played section & grouped card */
    if (st.nrows) {
        int card_y = oy + st.rows_y, card_h = st.nrows * LSR_H;
        y = oy + st.sec_y;
        if (m->most_head)
            lvu_put_text(l, m->most_head, SG_HDR_X, y + 8, 260, 26, 20, lvu_pal.text, LV_TEXT_ALIGN_LEFT, 1);
        if (card_y + card_h > ST_VIEW_Y && card_y < LVU_H) {
            lvu_put_fill(l, BHC_X, card_y, BHC_W, card_h, st_card_bg(), 255, BHC_R);
            for (i = 0; i < st.nrows; ++i) {
                int kind = st.row_map[i], ry = card_y + i * LSR_H, vw = 0, room;
                if (st.lit && st.pressed == HIT_ROW + kind) {
                    if (st.nrows == 1) {
                        lvu_put_fill(l, BHC_X, ry, BHC_W, LSR_H, st_card_press(), 255, BHC_R);
                    } else if (i == 0) {
                        lvu_put_fill(l, BHC_X, ry, BHC_W, LSR_H, st_card_press(), 255, BHC_R);
                        lvu_put_fill(l, BHC_X, ry + LSR_H - BHC_R, BHC_W, BHC_R, st_card_press(), 255, 0);
                    } else if (i == st.nrows - 1) {
                        lvu_put_fill(l, BHC_X, ry, BHC_W, LSR_H, st_card_press(), 255, BHC_R);
                        lvu_put_fill(l, BHC_X, ry, BHC_W, BHC_R, st_card_press(), 255, 0);
                    } else {
                        lvu_put_fill(l, BHC_X, ry, BHC_W, LSR_H, st_card_press(), 255, 0);
                    }
                }
                if (m->row_art[kind]) {
                    lv_image_dsc_t *d = &st.art[st.arts++ % ST_ARTS];
                    lvu_image_dsc(d, LSR_ART, LSR_ART, m->row_art[kind], 1);
                    lvu_put_image(l, d, BHC_X + LSR_ART_X, ry + LSR_ART_Y, 256, 255);
                }
                if (m->row_kind[kind])
                    lvu_put_text(l, m->row_kind[kind], LSR_TEXT_X, ry + LSR_KIND_CY - 9, 180, 18, 13, lvu_pal.text2,
                                 LV_TEXT_ALIGN_LEFT, 1);
                if (m->row_val[kind] && *m->row_val[kind]) {
                    vw = lvu_text_w(m->row_val[kind], 15);
                    lvu_put_text(l, m->row_val[kind], LSR_TIME_R - vw - 4, ry + LSR_NAME_CY - 10, vw + 4, 20, 15,
                                 lvu_pal.text2, LV_TEXT_ALIGN_RIGHT, 1);
                }
                if (m->row_name[kind]) {
                    room = LSR_TIME_R - (vw ? vw + 12 : 0) - LSR_TEXT_X;
                    lvu_fit(fit, sizeof fit, m->row_name[kind], 17, LV_MAX(room, 40));
                    lvu_put_text(l, fit, LSR_TEXT_X, ry + LSR_NAME_CY - 11, LV_MAX(room, 40), 22, 17, lvu_pal.text,
                                 LV_TEXT_ALIGN_LEFT, 1);
                }
                if (chev) lvu_put_image(l, chev, LIST_CHEV_X, ry + (LSR_H - (int)chev->header.h) / 2, 256, 255);
                if (i < st.nrows - 1)
                    lvu_put_fill(l, BHC_X + LSR_HAIR_X, ry + LSR_H - 1, BHC_W - LSR_HAIR_X, 1, lvu_pal.hair, 255, 0);
            }
        }
    }
}

static void put_rank(lv_layer_t *l, int oy) {
    const lvst_model *m = st.m;
    char fit[96], rnum[12];
    int first, last, r;
    /* Head: period caption + 3-way segmented control */
    if (oy + LKH_H > ST_VIEW_Y) {
        if (m->period && *m->period)
            lvu_put_text(l, m->period, 16, oy + LKH_CAP_CY - 10, LVU_W - 32, 20, 14, lvu_pal.text2,
                         LV_TEXT_ALIGN_CENTER, 1);
        put_seg(l, BHC_X, oy + LKH_SEG_Y, BHC_W, LKH_SEG_H, m->seg, m->nseg, m->seg_at);
    }
    if (!m->rcount) {
        if (m->empty_note && *m->empty_note)
            lvu_put_text(l, m->empty_note, 16, oy + st.note_y + 12, LVU_W - 32, 24, 16, lvu_pal.text2,
                         LV_TEXT_ALIGN_CENTER, 1);
        return;
    }
    if (!lvst_window(&first, &last)) return;
    for (r = first; r <= last; ++r) {
        lvst_rrow rw = {0};
        int ry = oy + st.rows_y + r * LKR_H, w1 = 0, w2 = 0, room1, room2;
        if (m->rank_row) m->rank_row(r, &rw);
        if (st.lit && st.pressed == HIT_ROW + r) lvu_put_fill(l, 0, ry, LVU_W, LKR_H, lvu_pal.press, 255, 0);
        lv_snprintf(rnum, sizeof rnum, "%d", r + 1);
        lvu_put_text(l, rnum, LKR_RANK_X, ry, LKR_RANK_W, LKR_H, 16, r < 3 ? lvu_accent(lvu_pal.text) : lvu_pal.text2,
                     LV_TEXT_ALIGN_CENTER, 1);
        if (rw.art) {
            lv_image_dsc_t *d = &st.art[st.arts++ % ST_ARTS];
            lvu_image_dsc(d, LSR_ART, LSR_ART, rw.art, 1);
            lvu_put_image(l, d, LKR_ART_X, ry + LKR_ART_Y, 256, 255);
        } else {
            lvu_put_fill(l, LKR_ART_X, ry + LKR_ART_Y, LSR_ART, LSR_ART,
                         lvu_host.light ? lvu_pal.surface2 : lvu_pal.surface, 255,
                         m->rartist ? LSR_ART / 2 : LSR_ART_R);
        }
        if (rw.val1 && *rw.val1) {
            w1 = lvu_text_w(rw.val1, 15);
            lvu_put_text(l, rw.val1, LKR_R - w1 - 4, ry + LKR_NAME_CY - 10, w1 + 4, 20, 15, lvu_pal.text,
                         LV_TEXT_ALIGN_RIGHT, 1);
        }
        if (rw.val2 && *rw.val2) {
            w2 = lvu_text_w(rw.val2, 13);
            lvu_put_text(l, rw.val2, LKR_R - w2 - 4, ry + LKR_SUB_CY - 9, w2 + 4, 18, 13, lvu_pal.text2,
                         LV_TEXT_ALIGN_RIGHT, 1);
        }
        room1 = LV_MAX(LKR_R - w1 - LKR_GAP - LKR_TEXT_X, 40);
        room2 = LV_MAX(LKR_R - w2 - LKR_GAP - LKR_TEXT_X, 40);
        if (rw.name) {
            lvu_fit(fit, sizeof fit, rw.name, 17, room1);
            lvu_put_text(l, fit, LKR_TEXT_X, ry + (m->rartist ? LKR_H / 2 - 11 : LKR_NAME_CY - 11), room1, 22, 17,
                         lvu_pal.text, LV_TEXT_ALIGN_LEFT, 1);
        }
        if (!m->rartist && rw.sub && *rw.sub) {
            lvu_fit(fit, sizeof fit, rw.sub, 14, room2);
            lvu_put_text(l, fit, LKR_TEXT_X, ry + LKR_SUB_CY - 9, room2, 18, 14, lvu_pal.text2, LV_TEXT_ALIGN_LEFT, 1);
        }
        if (r < m->rcount - 1) lvu_put_fill(l, LKR_TEXT_X, ry + LKR_H - 1, LVU_W - LKR_TEXT_X, 1, lvu_pal.hair, 255, 0);
    }
}

static void on_view_draw(lv_layer_t *l) {
    int oy = ST_VIEW_Y - st.s.off, h, y;
    st.arts = 0;
    lvu_put_fill(l, 0, ST_VIEW_Y, LVU_W, ST_VIEW_H, st_canvas(), 255, 0);
    if (!st.m) return;
    if (st.m->level == 0)
        put_dash(l, oy);
    else
        put_rank(l, oy);
    lvu_put_top_fade(l, ST_VIEW_Y, 20, st_canvas(), st.s.off, 255);
    if (st.bar && st.s.end > 0) {
        h = LV_MAX((ST_VIEW_H - 8) * ST_VIEW_H / st.content, 28);
        y = LV_CLAMP(0, (int)((long long)(ST_VIEW_H - 8 - h) * st.s.off / st.s.end), ST_VIEW_H - 8 - h);
        lvu_put_fill(l, LVU_W - 5, ST_VIEW_Y + 4 + y, 3, h, lvu_pal.scroll, st.bar, 1);
    }
}

/* ---------------------------------------------------------------------------
 * Motion & touch
 */
static void set_opa(void *o, int32_t v) { lv_obj_set_style_opa(o, (lv_opa_t)v, 0); }

static void settle(void) {
    int gone = !st.m || st.m->level != 0 || st.s.off >= SG_COLLAPSE;
    if (st.s.off != st.drawn) st.drawn = st.s.off, lv_obj_invalidate(st.view);
    if (gone != st.collapsed) {
        lv_anim_t a;
        st.collapsed = gone;
        lv_anim_init(&a);
        lv_anim_set_var(&a, st.small);
        lv_anim_set_exec_cb(&a, set_opa);
        lv_anim_set_values(&a, lv_obj_get_style_opa(st.small, 0), gone ? 255 : 0);
        lv_anim_set_duration(&a, 150);
        lv_anim_set_path_cb(&a, lv_anim_path_ease_out);
        lv_anim_start(&a);
    }
}

static void select_bar(int b) {
    if (b == st.sel_bar) return;
    st.sel_bar = b;
    lvu_ask(LVST_BAR, b);
    lv_obj_invalidate(st.view);
}

static void on_view(lv_event_t *e) {
    lv_event_code_t c = lv_event_get_code(e);
    unsigned now = lvu_host.now_ms();
    lv_point_t p;
    if (c == LV_EVENT_DRAW_MAIN) {
        on_view_draw(lv_event_get_layer(e));
        return;
    }
    if (c != LV_EVENT_PRESSED && c != LV_EVENT_PRESSING && c != LV_EVENT_RELEASED && c != LV_EVENT_PRESS_LOST) return;
    lv_indev_get_point(lvu_indev, &p);
    if (c == LV_EVENT_PRESSED) {
        st.x0 = p.x, st.y0 = p.y, st.press_at = now, st.scrub = 0, st.lit = 0, st.edge_drag = 0;
        if (st.m && st.m->level == 1 && p.y >= ST_VIEW_Y && p.x < ST_EDGE) {
            st.edge_drag = 1, st.edge_x0 = st.edge_last = st.edge_was = p.x, st.edge_y0 = p.y;
            st.edge_x = 0, st.edge_ms = st.edge_before = now;
        }
        lvu_scroll_press(&st.s, p.y);
        st.pressed = lvu_scroll_settled(&st.s) ? hit_at(p.x, p.y) : HIT_NONE;
    } else if (c == LV_EVENT_PRESSING) {
        if (st.edge_drag) {
            int dx = p.x - st.edge_x0, dy = LV_ABS(p.y - st.edge_y0);
            if (st.edge_drag == 1 && (LV_ABS(dx) > 10 || dy > 10)) {
                if (dx > dy)
                    st.edge_drag = 2, st.s.down = 0, st.pressed = HIT_NONE, st.lit = 0;
                else
                    st.edge_drag = 0;
            }
            if (st.edge_drag == 2) {
                st.edge_before = st.edge_ms, st.edge_was = st.edge_last;
                st.edge_ms = now, st.edge_last = p.x;
                st.edge_x = dx > 0 ? dx : 0;
                if (lvu_host.edge) lvu_host.edge(st.edge_x);
                return;
            }
        }
        if (st.scrub) {
            select_bar(dash_bar_at(p.x));
            return;
        }
        if (st.pressed == HIT_CHART && !st.s.drag) {
            int dx = LV_ABS(p.x - st.x0), dy = LV_ABS(p.y - st.y0);
            if ((dx > 10 && dx > dy) || now - st.press_at >= LSP_HOLD_MS) {
                st.scrub = 1, st.s.down = 0;
                select_bar(dash_bar_at(p.x));
                return;
            }
        }
        if (!st.s.down) return;
        if (lvu_scroll_move(&st.s, p.y)) {
            if (st.lit) st.lit = 0, lv_obj_invalidate(st.view);
        }
        if (st.s.drag)
            settle();
        else if (st.pressed >= HIT_ROW && !st.lit && now - st.press_at >= ST_PRESS_MS)
            st.lit = 1, lv_obj_invalidate(st.view);
    } else {
        int ok = c == LV_EVENT_RELEASED, tap;
        if (st.edge_drag == 2) {
            int speed = (st.edge_last - st.edge_was) * 1000 /
                        (int)(st.edge_ms > st.edge_before ? st.edge_ms - st.edge_before : 12);
            int pop = ok && (st.edge_x > LVU_W / 3 || (now - st.edge_ms < 100 && speed > 300 && st.edge_x > 24));
            st.edge_drag = 0, st.edge_x = 0;
            if (lvu_host.edge) lvu_host.edge(pop ? -2 : -1);
            if (pop) lvu_ask(LVST_BACK, 0);
            st.pressed = HIT_NONE;
            return;
        }
        st.edge_drag = 0;
        if (st.scrub) {
            st.scrub = 0;
            select_bar(-1);
            st.pressed = HIT_NONE;
            return;
        }
        tap = st.s.down && lvu_scroll_release(&st.s);
        if (st.lit) st.lit = 0, lv_obj_invalidate(st.view);
        if (ok && tap && st.pressed != HIT_NONE) {
            if (st.pressed >= HIT_ROW)
                lvu_ask(LVST_ROW, st.pressed - HIT_ROW);
            else if (st.pressed >= HIT_SEG && st.pressed < HIT_SEG + 3)
                lvu_ask(LVST_SEG, st.pressed - HIT_SEG);
            else if (st.pressed == HIT_PREV)
                lvu_ask(LVST_STEP, -1);
            else if (st.pressed == HIT_NEXT)
                lvu_ask(LVST_STEP, 1);
        }
        st.pressed = HIT_NONE;
    }
}

static void on_nav(int ask) { lvu_ask(ask, 0); }

static void sync_chrome(void) {
    const lvst_model *m = st.m;
    char fit[96];
    if (!m) return;
    if (m->nav != st.nav || m->nnav != st.nnav) {
        st.nav = m->nav, st.nnav = m->nnav;
        lv_obj_clean(st.navbox);
        lvu_nav_build(st.navbox, m->nav, m->nnav, on_nav);
    }
    lvu_fit(fit, sizeof fit, m->title ? m->title : "", 20, LV_MAX(40, m->title_end - NAV_TITLE_X - 4));
    lv_obj_set_width(st.small, LV_MAX(40, m->title_end - NAV_TITLE_X));
    lv_label_set_text(st.small, fit);
    if (st.navhit) {
        lv_obj_set_pos(st.navhit, NAV_TITLE_X, 0);
        lv_obj_set_size(st.navhit, LV_MAX(40, m->title_end - NAV_TITLE_X), LVU_NAV_H);
    }
    st.collapsed = m->level != 0 || st.s.off >= SG_COLLAPSE;
    lv_anim_delete(st.small, NULL);
    set_opa(st.small, st.collapsed ? 255 : 0);
}

/* ---------------------------------------------------------------------------
 * View lifecycle & public API
 */
static void on_title_tap(lv_event_t *e) {
    (void)e;
    if (st.s.off > 0) lvu_scroll_top(&st.s);
}

static void st_build(void) {
    lv_obj_t *scr = lv_screen_active();
    lvu_measure(0);
    lvd_give(NULL);
    lv_obj_set_style_bg_color(scr, lvu_rgb(st_canvas()), 0);
    lv_obj_set_style_bg_opa(scr, LV_OPA_COVER, 0);
    st.view = lvu_box(scr, 0, ST_VIEW_Y, LVU_W, ST_VIEW_H);
    lv_obj_set_clickable(st.view, true);
    lv_obj_add_event_cb(st.view, on_view, LV_EVENT_ALL, NULL);
    st.small = lvu_label(scr, NAV_TITLE_X, (LVU_NAV_H - lvu_font_of(20)->line_height) / 2, 200, 20, lvu_pal.text,
                         LV_TEXT_ALIGN_LEFT);
    st.navbox = lvu_box(scr, 0, 0, LVU_W, LVU_NAV_H + 20);
    st.navhit = lvu_box(scr, NAV_TITLE_X, 0, 200, LVU_NAV_H);
    lv_obj_set_clickable(st.navhit, true);
    lv_obj_add_event_cb(st.navhit, on_title_tap, LV_EVENT_CLICKED, NULL);
    lvd_build();
    lvm_build();
    lay_out();
    sync_bars();
    lvu_scroll_to(&st.s, LV_CLAMP(0, st.first_off, st.s.end));
    st.drawn = st.s.off;
    st.s.moved_at = 0;
    sync_chrome();
}

static void st_step(void) {
    unsigned now = lvu_host.now_ms(), dt = LV_MIN(now - st.then, 64), ms;
    int bar, i;
    st.then = now;
    lvd_step();
    if (st.bar_anim) {
        int going = 0;
        for (i = 0; i < st.bar_days; ++i) {
            float d = st.bar_h[i] - st.bar_to[i];
            if (d == 0.0f && st.bar_v[i] == 0.0f) continue;
            for (ms = dt; ms; --ms) {
                d = st.bar_h[i] - st.bar_to[i];
                st.bar_v[i] -= ST_BAR_W * ST_BAR_W * d + 2.0f * ST_BAR_W * st.bar_v[i];
                st.bar_h[i] += st.bar_v[i];
            }
            if (LV_ABS(st.bar_h[i] - st.bar_to[i]) < 0.35f && LV_ABS(st.bar_v[i]) < 0.02f)
                st.bar_h[i] = st.bar_to[i], st.bar_v[i] = 0.0f;
            else
                going = 1;
        }
        st.bar_anim = going;
        lv_obj_invalidate(st.view);
    }
    if (st.tot_anim) {
        for (ms = dt; ms; --ms) {
            float d = st.tot_secs - st.tot_to;
            st.tot_v -= ST_BAR_W * ST_BAR_W * d + 2.0f * ST_BAR_W * st.tot_v;
            st.tot_secs += st.tot_v;
        }
        if (LV_ABS(st.tot_secs - st.tot_to) < 30.0f && LV_ABS(st.tot_v) < 1.0f)
            st.tot_secs = st.tot_to, st.tot_v = 0.0f, st.tot_anim = 0;
        lv_obj_invalidate(st.view);
    }
    if (st.pressed == HIT_CHART && !st.scrub && !st.s.drag && st.s.down && now - st.press_at >= LSP_HOLD_MS) {
        st.scrub = 1, st.s.down = 0;
        select_bar(dash_bar_at(st.x0));
    }
    lvu_scroll_step(&st.s, dt), settle();
    bar = lvu_scroll_bar(&st.s);
    if (bar != st.bar) {
        lv_area_t a = {LVU_W - 5, ST_VIEW_Y, LVU_W - 1, LVU_H - 1};
        st.bar = bar;
        lv_obj_invalidate_area(st.view, &a);
    }
}

static int st_moving(void) {
    return lvd_moving() || lvn_moving() || lvm_moving() || st.s.drag || st.s.coast || st.scrub || st.bar_anim ||
           st.tot_anim || st.edge_drag == 2 || lv_anim_get(st.small, NULL) != NULL;
}

static void st_player(int item, const lvn_model *m) {
    (void)item;
    lvn_show(m, NULL, NULL);
}

static void st_album(int item, const lvd_model *m) {
    (void)item;
    lvd_show(m, NULL, NULL);
}

void lvst_give(const lvst_model *m, int off) {
    lv_memzero(&st, sizeof st);
    st.m = m, st.first_off = off, st.pressed = HIT_NONE, st.sel_bar = -1;
}

void lvst_reload(const lvst_model *m, int off) {
    st.m = m, st.pressed = HIT_NONE, st.lit = 0, st.scrub = 0, st.sel_bar = -1, st.edge_drag = 0, st.edge_x = 0;
    lay_out();
    sync_bars();
    lvu_scroll_to(&st.s, LV_CLAMP(0, off, st.s.end));
    st.drawn = st.s.off;
    sync_chrome();
    if (st.view) lv_obj_invalidate(st.view);
}

void lvst_reload_slide(const lvst_model *m, int off, int slide_dir) {
    if (slide_dir && lvu_host.slide) lvu_host.slide(slide_dir);
    lvst_reload(m, off);
}

void lvst_redraw(void) {
    if (!lvu_indev || lvu_host.view != &lvst_view) return;
    lay_out();
    sync_bars();
    if (st.s.off > st.s.end && !st.s.down) lvu_scroll_to(&st.s, st.s.end);
    st.drawn = st.s.off;
    sync_chrome();
    if (st.view) lv_obj_invalidate(st.view);
}

int lvst_off(void) { return LV_CLAMP(0, st.s.off, st.s.end); }

int lvst_window(int *first, int *last) {
    int top, f, l;
    if (!st.m || st.m->level != 1 || st.m->rcount <= 0) return 0;
    top = st.s.off - st.rows_y;
    f = LV_CLAMP(0, top / LKR_H, st.m->rcount - 1);
    l = LV_CLAMP(0, (top + ST_VIEW_H) / LKR_H, st.m->rcount - 1);
    *first = f, *last = l;
    return l >= f;
}

int lvst_row_box(int row, int *x, int *y, int *side) {
    int ry;
    if (!st.m || st.m->level != 1 || row < 0 || row >= st.m->rcount) return 0;
    ry = ST_VIEW_Y - st.s.off + st.rows_y + row * LKR_H + LKR_ART_Y;
    if (ry + LSR_ART <= ST_VIEW_Y || ry >= LVU_H) return 0;
    *x = LKR_ART_X, *y = ry, *side = LSR_ART;
    return 1;
}

const lvu_view lvst_view = {st_build, st_step, NULL, st_moving, NULL, st_player, st_album};
