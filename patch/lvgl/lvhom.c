/* Home drawn by LVGL: the pins, the menu, Daily Mix, Recent Albums and the mini player (docs/modules/lvgl.md). The
 * stock side (patch/lvhome.c) gives the model from the modules of the page drawn by widgets, whose places these are.
 *
 * One object, `view`, draws it all in its draw event, the mini player last: LVGL blurs what is under it, so a change that
 * touches the bar redraws the whole bar (dirty).
 */
#include "lvcore.h"
#include "src/misc/lv_area_private.h" /* lv_area_intersect */

#define ICON_X 16 /* a row: its glyph (24 px), its hairline, its text (tools/mod_icons.py apply_pod_rows) */
#define HAIR_X 56
#define ROW_X 58
#define ROW_END 278
#define HEAD_X 12 /* a section's heading */
#define PRESS_MS 70 /* as the lists (patch/lvgl/lvlist.c) */
#define SHRINK_MS 100
#define SHRINK_PC 96
#define FADE_MS 120
#define SETTLE_MS 180
#define CARRY_PX 10 /* a held pin follows the finger from here on */
#define EASE_MS 45 /* the pins move aside: what is left of the way after this is a third */
#define FOLLOW_MS 18 /* the pin in the hand, the same */
#define BAR_SLOP 12
#define BAR_UP 20 /* the pull up on the bar that opens Now Playing */
#define BAR_SWIPE 56 /* the way across past which a release changes the track */
#define BAR_WAIT_MS 1500 /* the next track's name comes in after its change, or the old one after this */
#define BAR_MS 180
#define BAR_ROLL_MAX 2 /* roll long mini-bar text at most this many rounds while playing, then rest */
#define ARTS 16

/* What a contact began on, after the cells. */
enum { HIT_NONE = -1, HIT_MIX = LVE_CELLS, HIT_MIX_PLAY, HIT_STATS, HIT_PLAY, HIT_NEXT, HIT_STOP, HIT_ROW };

static struct {
    const lve_model *m;
    lv_obj_t *view, *raised; /* the held cover, above the sheet's scrim */
    lv_image_dsc_t art[ARTS], raised_dsc;
    int arts;
    char name[LVE_BAR][96], sub[LVE_BAR][64]; /* cut to their widths */
    lvu_roll bar_title, bar_artist;
    unsigned bar_roll_ms;
    unsigned char bar_rounds;
    int pins_y, rows_y, mix_y, albums_y, stats_y; /* the sections, in the content */
    lvu_scroll s;
    int first_off, drawn, scroll_bar;
    unsigned then, press_at;
    int pressed, lit, out; /* out: the cell whose cover is on its way to a page or back, + 1 */
    int zoom_cell, zoom; /* the pressed cover, + 1, and how far it has shrunk, of 256 */
    const unsigned *had[LVE_BAR]; /* each cell's picture as it was drawn last; a new one fades in */
    unsigned ready[LVE_BAR]; /* when it came, 0 none */
    /* a held pin: drags with the finger to reorder */
    int held, lifting, lift, hand; /* cell + 1; 1 dragging, 2 settling; hand: in the finger's */
    float from[3], to[3], at[3]; /* x, y, side */
    int slot; /* where the pin in the hand would land */
    float px[PIN_MAX], py[PIN_MAX]; /* where the pins are, in their section */
    int x0, y0; /* the contact's beginning */
    /* the mini player */
    int on_bar, across; /* the contact is the bar's: 1, 2 it has done its action; it moves the track's name */
    int bar_x, bar_y; /* the name's way across, and how far down the bar is */
    unsigned bar_wait; /* since the track was asked to change */
    int bar_dir, bar_was; /* its new name comes in from there; the model had a bar */
    /* Cached 304 x 56 composited glass pill backdrop + 2x2 downsample blur scratch. */
    unsigned *bar_buf;
    lv_image_dsc_t bar_dsc;
    int bar_cache_ok, bar_cache_off, bar_cache_lit, bar_cache_light, bar_cache_tinted;
    unsigned bar_cache_accent;
} hom;

void lve_reset(void) {
    if (hom.bar_buf) lvu_host.release(hom.bar_buf);
    hom.bar_buf = NULL;
    hom.bar_cache_ok = 0;
}

static int bar_cache_valid(int lit_bar) {
    return hom.bar_cache_ok && hom.bar_buf && hom.m && hom.m->bar && !hom.bar_y && lvu_alpha == 255 &&
           hom.bar_cache_off == hom.s.off && hom.bar_cache_lit == lit_bar && hom.bar_cache_light == lvu_host.light &&
           hom.bar_cache_tinted == lvu_host.tinted && hom.bar_cache_accent == lvu_pal.accent;
}

static int bar_ensure_buf(void) {
    if (hom.bar_buf) return 1;
    hom.bar_buf = lvu_host.alloc((unsigned)(MB_W * MB_H + 2 * MB_HW * MB_HH) * 4u);
    if (!hom.bar_buf) return 0;
    lvu_image_dsc(&hom.bar_dsc, MB_W, MB_H, hom.bar_buf, 0);
    return 1;
}

/* The layout. */
static int pin_rows(void) { return (hom.m->pins + PIN_COLS - 1) / PIN_COLS; }

/* A slot of the pins, in their section (patch/pins.c pn_x, pn_y). */
static int slot_x(int i) {
    int n = hom.m->pins, x0 = n < PIN_COLS ? (PIN_W - (n * PIN_COVER + (n - 1) * PIN_GAP)) / 2 : PIN_MARGIN;
    return x0 + i % PIN_COLS * (PIN_COVER + PIN_GAP);
}
static int slot_y(int i) { return PIN_TOP + i / PIN_COLS * PIN_PITCH; }

/* The slot of pin t while the held one is over hom.slot. */
static int slot_of(int t) {
    int k;
    if (!hom.hand) return t;
    if (t == hom.held - 1) return hom.slot;
    k = t < hom.held - 1 ? t : t - 1;
    return k < hom.slot ? k : k + 1;
}

static void pins_stand(void) {
    int i;
    for (i = 0; i < PIN_MAX; ++i) hom.px[i] = (float)slot_x(slot_of(i)), hom.py[i] = (float)slot_y(slot_of(i));
}

static void lay_out(void) {
    const lve_model *m = hom.m;
    int y = HOME_PAD + (m->pill ? HC_H : 0), k, i;
    hom.pins_y = y;
    if (m->pins) y += PIN_H(pin_rows());
    hom.rows_y = y;
    y += m->rows * AB_ROW_H;
    for (k = 0; k < 3; ++k) {
        int s = m->sec_order[0] != m->sec_order[1] ? m->sec_order[k]
                : k == 0                           ? (m->mix_first ? 0 : 1)
                : k == 1                           ? (m->mix_first ? 1 : 0)
                                                   : 2;
        if (s == 0) {
            hom.mix_y = y;
            if (m->mix) y += DM_SEC_H;
        } else if (s == 1) {
            hom.albums_y = y;
            if (m->albums)
                y += SH_TOP +
                     (m->albums + GRID_COLS - 1) / GRID_COLS *
                         (GRID_COVER + GRID_TITLE_GAP + GRID_TITLE_H + GRID_SUB_H + GRID_ROW_GAP) -
                     GRID_ROW_GAP + SH_BOTTOM;
        } else {
            hom.stats_y = y;
            if (m->stats) y += LHC_SEC_H;
        }
    }
    y += (m->bar ? MB_PAD : 0) + HOME_PAD;
    hom.s.view = LVU_H, hom.s.end = LV_MAX(y - LVU_H, 0), hom.s.tap_v = 0.3f; /* (its things are large) */
    for (i = 0; i < m->pins; ++i) lvu_fit(hom.name[i], sizeof hom.name[i], m->cell[i].name, PIN_TEXT_PX, PIN_COVER);
    for (i = LVE_ALBUMS; i < LVE_ALBUMS + m->albums; ++i) {
        lvu_fit(hom.name[i], sizeof hom.name[i], m->cell[i].name, 18, GRID_COVER);
        lvu_fit(hom.sub[i], sizeof hom.sub[i], m->cell[i].sub, 15, GRID_COVER);
    }
    hom.bar_title.w = hom.bar_artist.w = MB_TEXT_W - 4;
    hom.bar_title.px = 17, hom.bar_artist.px = 16;
    hom.bar_title.align = hom.bar_artist.align = LV_TEXT_ALIGN_LEFT;
    if (lvu_roll_set(&hom.bar_title, m->title) | lvu_roll_set(&hom.bar_artist, m->artist))
        hom.bar_roll_ms = 0, hom.bar_rounds = 0;
}

static int side_of(int cell) { return cell < LVE_ALBUMS ? PIN_COVER : cell < LVE_BAR ? GRID_COVER : MB_ART; }

/* A cell's cover on the screen; 0 when it is not in view. */
static int place(int cell, int *x, int *y) {
    if (cell == LVE_BAR) {
        *x = MB_X + MB_ART_X, *y = MB_Y + MB_ART_Y + hom.bar_y;
        return hom.m->bar;
    }
    if (cell < LVE_ALBUMS)
        *x = (int)(hom.px[cell] + 0.5f), *y = hom.pins_y + (int)(hom.py[cell] + 0.5f);
    else
        *x = GRID_MARGIN + (cell - LVE_ALBUMS) % GRID_COLS * (GRID_COVER + GRID_GAP),
        *y = hom.albums_y + SH_TOP +
             (cell - LVE_ALBUMS) / GRID_COLS * (GRID_COVER + GRID_TITLE_GAP + GRID_TITLE_H + GRID_SUB_H + GRID_ROW_GAP);
    *y -= hom.s.off;
    return *y + side_of(cell) > 0 && *y < LVU_H;
}

static int text_h(int cell) {
    return cell < LVE_ALBUMS ? PIN_TGAP + PIN_TH : GRID_TITLE_GAP + GRID_TITLE_H + GRID_SUB_H;
}

static int inside(int x, int y, int x0, int y0, int w, int h) { return x >= x0 && x < x0 + w && y >= y0 && y < y0 + h; }

static int hit_at(int x, int y) {
    const lve_model *m = hom.m;
    int i, cx, cy, oy = -hom.s.off;
    if (m->bar && inside(x, y, MB_X, MB_Y, MB_W, MB_H)) {
        if (inside(x, y, MB_X + MB_PLAY_X, MB_Y, MB_BTN_W, MB_H)) return HIT_PLAY;
        if (inside(x, y, MB_X + MB_NEXT_X, MB_Y, MB_BTN_W, MB_H)) return m->no_next ? HIT_NONE : HIT_NEXT;
        return LVE_BAR;
    }
    if (m->pill && inside(x, y, HC_X + HC_XX, oy + HC_Y + HC_XY, HC_XW, HC_PH)) return HIT_STOP;
    for (i = 0; i < LVE_BAR; ++i)
        if (i < LVE_ALBUMS ? i < m->pins : i < LVE_ALBUMS + m->albums) {
            place(i, &cx, &cy);
            if (inside(x, y, cx, cy, side_of(i), side_of(i) + text_h(i))) return i;
        }
    if (m->mix) {
        if (inside(x, y, DM_X + DM_DISC_X, oy + hom.mix_y + DM_TOP + DM_DISC_Y, DM_DISC, DM_DISC)) return HIT_MIX_PLAY;
        if (inside(x, y, DM_X, oy + hom.mix_y + DM_TOP, DM_W, DM_H)) return HIT_MIX;
    }
    if (m->stats && inside(x, y, BHC_X, oy + hom.stats_y + LHC_TOP, BHC_W, LHC_H)) return HIT_STATS;
    y -= oy + hom.rows_y;
    return y >= 0 && y < m->rows * AB_ROW_H ? HIT_ROW + y / AB_ROW_H : HIT_NONE;
}

/* Drawing. (oy: the screen y of content y 0) */
static lv_image_dsc_t *art_of(const unsigned *px, int w, int h, int alpha) {
    lv_image_dsc_t *d = &hom.art[hom.arts++ % ARTS];
    lvu_image_dsc(d, w, h, px, alpha);
    return d;
}

static void put_name(lv_layer_t *l, const char *name, int x, int y, int side) { /* patch/grid.c grid_name_at */
    int in = side * 8 / 100, room = side - 2 * in, line = side >= 120 ? 22 : 18;
    unsigned px = side < 120 ? PIN_TEXT_PX : 18;
    char one[128], two[128];
    lvu_wrap2(one, two, sizeof one, name, px, room);
    lvu_put_text(l, one, x + in, y + in, room, line, px, 0xFFFFFF, LV_TEXT_ALIGN_LEFT, 1);
    lvu_put_text(l, two, x + in, y + in + line, room, line, px, 0xFFFFFF, LV_TEXT_ALIGN_LEFT, 1);
}

static int shrunk(int cell) { /* the side its cover is drawn at */
    int side = side_of(cell);
    return hom.zoom_cell != cell + 1 ? side : side - (side * (100 - SHRINK_PC) * hom.zoom + 100 * 128) / (100 * 256);
}

static void put_cell(lv_layer_t *l, int cell) {
    int x, y, side = side_of(cell), d = shrunk(cell), pin = cell < LVE_ALBUMS, opa = 255;
    const unsigned *px;
    if (!place(cell, &x, &y) && y + side + text_h(cell) <= 0) return;
    if (y >= LVU_H) return;
    if (hom.out != cell + 1 && !(hom.lifting && hom.held == cell + 1) && (px = hom.m->pic(cell)) != NULL) {
        if (hom.ready[cell]) opa = LV_MIN((int)(lvu_host.now_ms() - hom.ready[cell]) * 255 / FADE_MS, 255);
        if (opa < 0) opa = 0;
        lvu_put_cover(l, art_of(px, side, side, 1), x + (side - d) / 2, y + (side - d) / 2, d, opa);
        if (hom.m->cell[cell].named) put_name(l, hom.m->cell[cell].name, x, y, side);
    }
    if (hom.hand && hom.held == cell + 1) return;
    if (pin)
        lvu_put_text(l, hom.name[cell], x, y + side + PIN_TGAP, side, PIN_TH, PIN_TEXT_PX, lvu_pal.text,
                     LV_TEXT_ALIGN_CENTER, 1);
    else {
        y += side + GRID_TITLE_GAP;
        lvu_put_text(l, hom.name[cell], x, y, side, GRID_TITLE_H, 18, lvu_pal.text, LV_TEXT_ALIGN_LEFT, 1);
        lvu_put_text(l, hom.sub[cell], x, y + GRID_TITLE_H, side, GRID_SUB_H, 15, lvu_pal.text2, LV_TEXT_ALIGN_LEFT, 1);
    }
}

static void put_icon(lv_layer_t *l, const char *name, int x, int y, int w, int h) { /* centred in the box */
    const lv_image_dsc_t *g = lvu_pic_of(name);
    if (g) lvu_put_image(l, g, x + (w - (int)g->header.w) / 2, y + (h - (int)g->header.h) / 2, 256, 255);
}

static void put_rows(lv_layer_t *l, int y) {
    const lv_image_dsc_t *chev = lvu_pic_of("pod_chev");
    char t[96];
    int i;
    for (i = 0; i < hom.m->rows; ++i, y += AB_ROW_H) {
        if (y + AB_ROW_H <= 0 || y >= LVU_H) continue;
        if (hom.lit && hom.pressed == HIT_ROW + i) lvu_put_fill(l, 0, y, LVU_W, AB_ROW_H, lvu_pal.press, 255, 0);
        lvu_fit(t, sizeof t, hom.m->row[i], 21, ROW_END - ROW_X);
        put_icon(l, hom.m->icon[i], ICON_X, y, 24, AB_ROW_H);
        lvu_put_text(l, t, ROW_X, y, LVU_W - ROW_X, AB_ROW_H, 21, lvu_pal.text, LV_TEXT_ALIGN_LEFT, 1);
        if (chev) lvu_put_image(l, chev, LIST_CHEV_X, y + (AB_ROW_H - 1 - (int)chev->header.h) / 2, 256, 255);
        lvu_put_fill(l, HAIR_X, y + AB_ROW_H - 1, SH_W - HAIR_X, 1, lvu_pal.hair, 255, 0);
    }
}

static void put_head(lv_layer_t *l, const char *t, int y) {
    lvu_put_text(l, t, HEAD_X, y + SH_HEAD_TOP, 260, SH_HEAD_H, SH_HEAD_PX, lvu_pal.text, LV_TEXT_ALIGN_LEFT, 1);
}

/* The Daily Mix card (patch/dailymix.c dm_on_paint). */
static void put_mix(lv_layer_t *l, int y) {
    const lve_model *m = hom.m;
    const unsigned *px;
    const char *sp = m->mix_title;
    char one[128], two[128];
    int i, lines, lit = hom.lit && hom.pressed == HIT_MIX_PLAY;
    unsigned title_c = lvu_host.light ? lvu_pal.text : 0xFFFFFF, sub_c = lvu_host.light ? LVU_NP_SUB : 0xEBEBEB;
    put_head(l, m->mix_head, y);
    if (m->mix_busy) put_icon(l, "dm_sync", DM_BUSY_X, y + DM_BUSY_Y, 16, 16);
    y += DM_TOP;
    px = m->mix_art();
    if (px && lvu_host.light) { /* Light pastel blob card matching dp_art inside Daily Mix */
        lv_draw_image_dsc_t d;
        lv_area_t a = {DM_X, y, DM_X + DM_W - 1, y + DM_H - 1};
        lv_draw_image_dsc_init(&d);
        d.src = art_of(px, DM_W, DM_H, 0), d.clip_radius = DM_R;
        lv_draw_image(l, &d, &a);
    } else if (px)
        lvu_put_image(l, art_of(px, DM_W, DM_H, 0), DM_X, y, 256, 255);
    else
        lvu_put_fill(l, DM_X, y, DM_W, DM_H, lvu_host.light ? lvu_pal.surface : 0x2B2B2B, 255, DM_R);
    while (*sp && *sp != ' ') ++sp; /* two lines of a word, or one on the lower line */
    if (*sp) {
        lv_snprintf(one, sizeof one, "%.*s", (int)(sp - m->mix_title), m->mix_title);
        lvu_put_text(l, one, DM_X + DM_PAD, y + DM_TITLE_Y1, DM_TITLE_W, DM_TITLE_PITCH, DM_TITLE_PX, title_c,
                     LV_TEXT_ALIGN_LEFT, 1);
        ++sp;
    } else
        sp = m->mix_title;
    lvu_put_text(l, sp, DM_X + DM_PAD, y + DM_TITLE_Y2, DM_TITLE_W, DM_TITLE_PITCH, DM_TITLE_PX, title_c,
                 LV_TEXT_ALIGN_LEFT, 1);
    for (i = 0; i < DM_MAX_NAMES && m->mix_names[i]; ++i) { /* the most names that fit whole */
        lines = lvu_wrap2(one, two, sizeof one, m->mix_names[i], DM_SUB_PX, DM_SUB_W);
        if (!lines || lv_strlen(one) + lv_strlen(two) + 1 >= lv_strlen(m->mix_names[i])) break;
    }
    if (i || m->mix_names[0]) {
        lvu_put_text(l, one, DM_X + DM_PAD, y + DM_SUB_Y, DM_SUB_W, DM_SUB_PITCH, DM_SUB_PX, sub_c, LV_TEXT_ALIGN_LEFT,
                     1);
        lvu_put_text(l, two, DM_X + DM_PAD, y + DM_SUB_Y + DM_SUB_PITCH, DM_SUB_W, DM_SUB_PITCH, DM_SUB_PX, sub_c,
                     LV_TEXT_ALIGN_LEFT, 1);
    }
    if (lvu_host.light) {
        const lv_image_dsc_t *g = lvu_pic_of("sg_play");
        int dx = DM_X + DM_DISC_X, dy = y + DM_DISC_Y;
        lvu_put_glass(l, dx, dy, DM_DISC, DM_DISC, DM_DISC / 2, 232, lit, 0, 12, 3, 28);
        if (g) {
            int sc = g->header.w ? 20 * 256 / (int)g->header.w : 256;
            int gw = (int)g->header.w * sc / 256, gh = (int)g->header.h * sc / 256;
            lvu_put_image(l, g, dx + (DM_DISC - gw) / 2 + 1, dy + (DM_DISC - gh) / 2, sc, 255);
        }
    } else
        put_icon(l, lit ? "dm_disc_down" : "dm_disc", DM_X + DM_DISC_X, y + DM_DISC_Y, DM_DISC, DM_DISC);
}

/* The Listening Stats card (patch/lspage.c lhc_*). */
static void put_stats(lv_layer_t *l, int y) {
    const lve_model *m = hom.m;
    const lv_image_dsc_t *chev = lvu_pic_of("pod_chev");
    int cy = y + LHC_TOP, i, most = -1;
    unsigned top = 0, hot = lvu_accent(lvu_host.light ? 0x1C1C1E : 0xFFFFFF);
    unsigned grey = lvu_host.light ? 0xAEAEB2 : (LSC_BAR_RGB * 0x010101u);
    unsigned stub = lvu_host.light ? 0xD1D1D6 : 0x3A3A3C;
    if (m->stats_head) put_head(l, m->stats_head, y);
    lvu_put_fill(l, BHC_X, cy, BHC_W, LHC_H, hom.lit && hom.pressed == HIT_STATS ? lvu_pal.press : lvu_pal.surface, 255,
                 BHC_R);
    if (m->stats_cap)
        lvu_put_text(l, m->stats_cap, LHC_TEXT_X, cy + LHC_CAP_CY - 10, LHC_TEXT_W, 20, LHC_CAP_PX, lvu_pal.text2,
                     LV_TEXT_ALIGN_LEFT, 1);
    if (m->stats_total)
        lvu_put_text(l, m->stats_total, LHC_TEXT_X, cy + LHC_TOT_CY - 13, LHC_TEXT_W, 26, LHC_TOT_PX, lvu_pal.text,
                     LV_TEXT_ALIGN_LEFT, 1);
    for (i = 0; i < 7; ++i)
        if (m->stats_days[i] > top) top = m->stats_days[i], most = i;
    for (i = 0; i < 7; ++i) {
        unsigned v = m->stats_days[i], col = i == most ? hot : v ? grey : stub;
        int h = v && top ? (int)((LHC_PH * v + top / 2) / top) : LSC_STUB;
        int bx = BHC_X + LHC_BX + i * LHC_PITCH, rr;
        if (h < LSC_STUB) h = LSC_STUB;
        rr = LHC_R < h / 2 ? LHC_R : h / 2;
        lvu_put_fill(l, bx, cy + LHC_PY0 + LHC_PH - h, LHC_BAR, h, col, 255, rr);
    }
    if (chev) lvu_put_image(l, chev, LIST_CHEV_X, cy + (LHC_H - (int)chev->header.h) / 2, 256, 255);
}

/* What is being prepared (patch/homecover.c). */
static void put_pill(lv_layer_t *l, int y) {
    lvu_put_fill(l, HC_X, y, HC_W, HC_PH, lvu_pal.surface, 255, HC_PH / 2);
    lvu_put_text(l, hom.m->pill, HC_X + HC_TX, y + HC_TY, HC_BW, HC_TH, HC_PX, lvu_pal.text2, LV_TEXT_ALIGN_LEFT, 1);
    lvu_put_fill(l, HC_X + HC_TX, y + HC_BY, HC_BW, HC_BH, lvu_host.light ? lvu_pal.hair : 0xFFFFFF,
                 lvu_host.light ? 255 : 51, HC_BH / 2);
    if (hom.m->pill_w)
        lvu_put_fill(l, HC_X + HC_TX, y + HC_BY, hom.m->pill_w, HC_BH,
                     lvu_accent(lvu_host.light ? lvu_pal.text : 0xEBEBEB), 255, HC_BH / 2);
    put_icon(l, hom.lit && hom.pressed == HIT_STOP ? "pod_cache_x_down" : "pod_cache_x", HC_X + HC_XX, y + HC_XY, HC_XW,
             HC_PH);
}

/* The mini player: blurred Liquid Glass, and on that the track.
 * Uses a cached composited pill backdrop while Home is stationary (marquee/swipe/button presses blit with zero blur
 * and zero background redraw) and a 2x2 downsampled separable box blur while scrolling or rebuilding. */
static void put_bar(lv_layer_t *l) {
    const lve_model *m = hom.m;
    lv_area_t a = {MB_X, MB_Y + hom.bar_y, MB_X + MB_W - 1, MB_Y + hom.bar_y + MB_H - 1}, sa = a, was = l->_clip_area,
              in;
    const unsigned *px;
    int x = MB_X + hom.bar_x, y = a.y1, lit = hom.lit ? hom.pressed : HIT_NONE, lit_bar = lit == LVE_BAR;
    int gone = LV_MIN(LV_ABS(hom.bar_x) * 255 / MB_TEXT_W, 255);
    sa.x1 -= 16, sa.y1 -= 16, sa.x2 += 16, sa.y2 += 20;
    if (!lv_area_intersect(&in, &was, &sa)) return;
    if (bar_cache_valid(lit_bar)) {
        if (was.x1 < MB_X || was.y1 < MB_Y || was.x2 >= MB_X + MB_W || was.y2 >= MB_Y + MB_H) {
            int sh_opa = lvu_host.light ? 28 : 64;
            lv_draw_box_shadow_dsc_t s;
            lv_draw_box_shadow_dsc_init(&s);
            s.color = lvu_rgb(0x000000);
            s.width = 16, s.ofs_y = 4, s.opa = (lv_opa_t)sh_opa, s.radius = MB_R, s.bg_cover = false;
            lv_draw_box_shadow(l, &s, &a);
        }
        lvu_put_image(l, &hom.bar_dsc, MB_X, y, 256, 255);
    } else if (!lvu_freeze_active() && l->draw_buf && l->draw_buf->data && bar_ensure_buf()) {
        int pitch = (int)(l->draw_buf->header.stride / 4);
        int sh_opa = lvu_host.light ? 28 : 64;
        unsigned *fb = (unsigned *)l->draw_buf->data - l->buf_area.y1 * pitch - l->buf_area.x1;
        if (lvu_alpha < 255) sh_opa = sh_opa * lvu_alpha / 255;
        if (sh_opa > 0) {
            lv_draw_box_shadow_dsc_t s;
            lv_draw_box_shadow_dsc_init(&s);
            s.color = lvu_rgb(0x000000);
            s.width = 16, s.ofs_y = 4, s.opa = (lv_opa_t)sh_opa, s.radius = MB_R, s.bg_cover = false;
            lv_draw_box_shadow(l, &s, &a);
        }
        lvu_flush_layer(l);
        lvu_blur_2x(hom.bar_buf, fb, pitch, LVU_W, LVU_H, MB_X, y, MB_W, MB_H, hom.bar_buf + MB_W * MB_H,
                    hom.bar_buf + MB_W * MB_H + MB_HW * MB_HH);
        {
            lv_draw_image_dsc_t img;
            lv_draw_image_dsc_init(&img);
            img.src = &hom.bar_dsc;
            img.opa = (lv_opa_t)lvu_alpha;
            img.clip_radius = MB_R;
            lv_draw_image(l, &img, &a);
        }
        lvu_put_glass(l, MB_X, y, MB_W, MB_H, MB_R, lvu_host.light ? 218 : 188, lit_bar, 0, 0, 0, 0);
        if (!hom.bar_y && lvu_alpha == 255 && l->buf_area.x1 <= MB_X && l->buf_area.y1 <= MB_Y &&
            l->buf_area.x2 >= MB_X + MB_W - 1 && l->buf_area.y2 >= MB_Y + MB_H - 1 && was.x1 <= MB_X &&
            was.y1 <= MB_Y && was.x2 >= MB_X + MB_W - 1 && was.y2 >= MB_Y + MB_H - 1) {
            int row;
            lvu_flush_layer(l);
            for (row = 0; row < MB_H; ++row)
                lv_memcpy(hom.bar_buf + row * MB_W, fb + (MB_Y + row) * pitch + MB_X, MB_W * 4);
            hom.bar_cache_ok = 1;
            hom.bar_cache_off = hom.s.off;
            hom.bar_cache_lit = lit_bar;
            hom.bar_cache_light = lvu_host.light;
            hom.bar_cache_tinted = lvu_host.tinted;
            hom.bar_cache_accent = lvu_pal.accent;
        }
    } else {
        lvu_put_bar_glass(l, MB_X, y, MB_W, MB_H, lit_bar);
    }
    px = hom.out == LVE_BAR + 1 ? NULL : m->pic(LVE_BAR);
    if (px) lvu_put_image(l, art_of(px, MB_ART, MB_ART, 1), MB_X + MB_ART_X, y + MB_ART_Y, 256, 255);
    a.x1 = MB_X + MB_TEXT_X, a.x2 = MB_X + MB_PLAY_X - 1; /* only title/artist slide, behind cover and play button */
    if (lv_area_intersect(&in, &was, &a)) {
        l->_clip_area = in;
        lvu_roll_draw(l, &hom.bar_title, x + MB_TEXT_X + 2, y + MB_TITLE_Y, MB_TITLE_H, lvu_pal.text, 255 - gone);
        lvu_roll_draw(l, &hom.bar_artist, x + MB_TEXT_X + 2, y + MB_ARTIST_Y, MB_ARTIST_H,
                      lvu_host.light ? lvu_pal.text2 : 0xD0D0D0, 255 - gone);
        l->_clip_area = was;
    }
    put_icon(l,
             m->playing        ? m->stop ? (lit == HIT_PLAY ? "mb_stop_down" : "mb_stop")
                                         : (lit == HIT_PLAY ? "mb_pause_down" : "mb_pause")
             : lit == HIT_PLAY ? "mb_play_down"
                               : "mb_play",
             MB_X + MB_PLAY_X, y, MB_BTN_W, MB_H);
    put_icon(l,
             m->no_next        ? "mb_next_off"
             : lit == HIT_NEXT ? "mb_next_down"
                               : "mb_next",
             MB_X + MB_NEXT_X, y, MB_BTN_W, MB_H);
}

static void on_draw(lv_layer_t *l) {
    const lve_model *m = hom.m;
    int oy = -hom.s.off, i, h, y, lit_bar = hom.lit && hom.pressed == LVE_BAR;
    hom.arts = 0;
    if (bar_cache_valid(lit_bar) && l->_clip_area.x1 >= MB_X && l->_clip_area.y1 >= MB_Y &&
        l->_clip_area.x2 < MB_X + MB_W && l->_clip_area.y2 < MB_Y + MB_H) {
        put_bar(l);
        return;
    }
    if (m->pill && oy + HC_Y + HC_PH > 0) put_pill(l, oy + HC_Y);
    for (i = 0; i < m->pins; ++i) put_cell(l, i);
    put_rows(l, oy + hom.rows_y);
    if (m->mix && oy + hom.mix_y < LVU_H && oy + hom.mix_y + DM_SEC_H > 0) put_mix(l, oy + hom.mix_y);
    if (m->albums) {
        put_head(l, m->albums_head, oy + hom.albums_y);
        for (i = 0; i < m->albums; ++i) put_cell(l, LVE_ALBUMS + i);
    }
    if (m->stats && oy + hom.stats_y < LVU_H && oy + hom.stats_y + LHC_SEC_H > 0) put_stats(l, oy + hom.stats_y);
    if (hom.scroll_bar && hom.s.end) {
        h = LV_MAX((LVU_H - 8) * LVU_H / (hom.s.end + LVU_H), 28);
        y = LV_CLAMP(0, (LVU_H - 8 - h) * hom.s.off / hom.s.end, LVU_H - 8 - h);
        lvu_put_fill(l, LVU_W - 5, 4 + y, 3, h, lvu_pal.scroll, hom.scroll_bar, 1);
    }
    if (m->bar || hom.bar_y) put_bar(l);
}

/* That box is drawn again, with the whole bar when it reaches it. */
static void dirty(int x, int y, int w, int h) {
    int pad = 18;
    lv_area_t a = {x, y, x + w - 1, y + h - 1};
    lv_area_t b = {LV_MAX(MB_X - pad, 0), LV_MAX(MB_Y - pad, 0), LV_MIN(MB_X + MB_W - 1 + pad, LVU_W - 1), LVU_H - 1},
              both;
    if (hom.m->bar && lv_area_intersect(&both, &a, &b)) {
        hom.bar_cache_ok = 0;
        a.x1 = LV_MIN(a.x1, b.x1), a.y1 = LV_MIN(a.y1, b.y1), a.x2 = LV_MAX(a.x2, b.x2), a.y2 = LV_MAX(a.y2, b.y2);
    }
    lv_obj_invalidate_area(hom.view, &a);
}

static void dirty_bar(void) {
    int pad = 18;
    hom.bar_cache_ok = 0;
    dirty(LV_MAX(MB_X - pad, 0), LV_MAX(MB_Y - pad, 0), LV_MIN(MB_W + 2 * pad, LVU_W), LVU_H - LV_MAX(MB_Y - pad, 0));
}

static void dirty_bar_inner(void) {
    if (bar_cache_valid(hom.lit && hom.pressed == LVE_BAR)) {
        lv_area_t a = {MB_X, MB_Y, MB_X + MB_W - 1, MB_Y + MB_H - 1};
        lv_obj_invalidate_area(hom.view, &a);
    } else
        dirty_bar();
}

static void dirty_bar_text(void) {
    if (bar_cache_valid(hom.lit && hom.pressed == LVE_BAR)) {
        lv_area_t a = {MB_X + MB_TEXT_X, MB_Y, MB_X + MB_PLAY_X - 1, MB_Y + MB_H - 1};
        lv_obj_invalidate_area(hom.view, &a);
    } else
        dirty_bar();
}

static void dirty_cell(int cell) {
    int x, y;
    if (cell >= 0 && place(cell, &x, &y)) dirty(x, y, side_of(cell), side_of(cell));
}

static void animate(void *var, lv_anim_exec_xcb_t set, int from, int to, int ms, lv_anim_completed_cb_t done) {
    lv_anim_t a;
    lv_anim_delete(var, NULL);
    lv_anim_init(&a);
    lv_anim_set_var(&a, var);
    lv_anim_set_exec_cb(&a, set);
    lv_anim_set_values(&a, from, to);
    lv_anim_set_duration(&a, (uint32_t)ms);
    lv_anim_set_path_cb(&a, lv_anim_path_ease_out);
    lv_anim_set_completed_cb(&a, done);
    lv_anim_start(&a);
}

/* The held cover. */
static void on_raised(lv_event_t *e) {
    int cell = hom.held - 1, side = cell < 0 ? 0 : side_of(cell);
    const unsigned *px = cell < 0 ? NULL : hom.m->pic(cell);
    if (!px) return;
    lvu_image_dsc(&hom.raised_dsc, side, side, px, 1);
    lvu_put_cover(lv_event_get_layer(e), &hom.raised_dsc, (int)hom.at[0], (int)hom.at[1], (int)hom.at[2], 255);
    if (hom.m->cell[cell].named && (int)hom.at[2] > 56)
        put_name(lv_event_get_layer(e), hom.m->cell[cell].name, (int)hom.at[0] + 4, (int)hom.at[1] + 4, side);
}

static void show_raised(void) {
    int d = (int)hom.at[2];
    dirty(lv_obj_get_x(hom.raised), lv_obj_get_y(hom.raised), d, d);
    lv_obj_set_pos(hom.raised, (int)hom.at[0], (int)hom.at[1]);
    lv_obj_set_size(hom.raised, d, d);
    dirty((int)hom.at[0], (int)hom.at[1], d, d);
    lv_obj_invalidate(hom.raised);
}

static void set_lift(void *o, int32_t v) {
    int i;
    (void)o;
    hom.lift = v;
    for (i = 0; i < 3; ++i) hom.at[i] = hom.from[i] + (hom.to[i] - hom.from[i]) * (float)v / 256;
    show_raised();
}

static void drop(void) { /* the cover is its cell's again */
    int cell = hom.held - 1;
    if (!hom.held) return;
    lv_anim_delete(&hom.lift, NULL);
    lv_obj_set_hidden(hom.raised, 1);
    hom.held = hom.lifting = hom.hand = 0;
    pins_stand();
    dirty_cell(cell);
}

static void dropped(lv_anim_t *a) {
    (void)a;
    drop();
}

static void lift_down(void) {
    int cell = hom.held - 1, i, slot = hom.hand && cell < LVE_ALBUMS ? hom.slot : -1, x, y;
    if (!place(cell, &x, &y)) {
        drop();
        return;
    }
    if (slot >= 0) x = slot_x(slot), y = hom.pins_y + slot_y(slot) - hom.s.off;
    for (i = 0; i < 3; ++i) hom.from[i] = hom.at[i];
    hom.to[0] = (float)x, hom.to[1] = (float)y, hom.to[2] = (float)side_of(cell);
    hom.lifting = 2;
    animate(&hom.lift, set_lift, 0, 256, SETTLE_MS, dropped);
}

/* The slot under a point of the screen: the nearest one (patch/pins.c pn_slot). */
static int slot_at(int x, int y) {
    int cx = x - slot_x(0), cy = y + hom.s.off - hom.pins_y - PIN_TOP, col, row;
    col = LV_CLAMP(0, cx / (PIN_COVER + PIN_GAP), PIN_COLS - 1);
    row = LV_CLAMP(0, cy / PIN_PITCH, pin_rows() - 1);
    return LV_MIN(row * PIN_COLS + col, hom.m->pins - 1);
}

/* The finger moves with a pin held: the sheet closes, the pin comes along, the others close up round its slot. */
static void hand_move(int x, int y) {
    int side = PIN_COVER + 2 * PIN_LIFT;
    if (!hom.hand) {
        int cell = hom.held - 1, cx, cy;
        if (hom.held > hom.m->pins || (LV_ABS(x - hom.x0) < CARRY_PX && LV_ABS(y - hom.y0) < CARRY_PX)) return;
        if (!place(cell, &cx, &cy)) return;
        lvm_close();
        lv_anim_delete(&hom.zoom, NULL);
        hom.zoom_cell = hom.zoom = 0;
        hom.at[0] = (float)cx, hom.at[1] = (float)cy, hom.at[2] = (float)PIN_COVER;
        hom.lifting = 1, hom.hand = 1, hom.slot = cell;
        lv_obj_set_hidden(hom.raised, 0);
        show_raised();
        dirty(0, hom.pins_y - hom.s.off, PIN_W, PIN_H(pin_rows()));
    }
    hom.to[0] = (float)(x - side / 2), hom.to[1] = (float)(y - side / 2), hom.to[2] = (float)side;
    hom.slot = slot_at(x, y);
}

static void hand_release(int x, int y, int cancel) {
    int from = hom.held - 1, top = hom.pins_y - hom.s.off, to;
    if (cancel || !inside(x, y, 0, top, PIN_W, PIN_H(pin_rows()))) hom.slot = from;
    to = hom.slot;
    lift_down();
    if (from >= 0 && from < hom.m->pins && to >= 0 && to < hom.m->pins && to != from)
        lvu_ask(LVE_MOVE, LVE_CELLS * from + to);
}

static float nearer(float from, float to, unsigned dt, int ms) {
    float d = (to - from) * (float)dt / (float)(dt + (unsigned)ms);
    return LV_ABS(to - from) < 0.5f ? to : from + d;
}

/* The pins on their way to their slots: 1 while one moves. */
static int pins_step(unsigned dt) {
    int i, moved = 0;
    for (i = 0; i < hom.m->pins; ++i) {
        float x = (float)slot_x(slot_of(i)), y = (float)slot_y(slot_of(i));
        if (hom.px[i] == x && hom.py[i] == y) continue;
        hom.px[i] = nearer(hom.px[i], x, dt, EASE_MS), hom.py[i] = nearer(hom.py[i], y, dt, EASE_MS), moved = 1;
    }
    if (moved) dirty(0, hom.pins_y - hom.s.off, PIN_W, PIN_H(pin_rows()));
    return moved;
}

static void lift_step(unsigned dt) {
    int i;
    if (!hom.hand || hom.lifting != 1) return;
    if (hom.at[0] != hom.to[0] || hom.at[1] != hom.to[1] || hom.at[2] != hom.to[2]) {
        for (i = 0; i < 3; ++i) hom.at[i] = nearer(hom.at[i], hom.to[i], dt, FOLLOW_MS);
        show_raised();
    }
}

/* The mini player's motion. */
static void set_bar_x(void *o, int32_t v) {
    (void)o;
    hom.bar_x = v;
    dirty_bar_text();
}

static void set_bar_y(void *o, int32_t v) {
    (void)o;
    hom.bar_y = v;
    hom.bar_cache_ok = 0;
    lv_obj_invalidate(hom.view); /* (the bar was elsewhere) */
}

/* The track that was asked for is there, or did not come: its name comes in from the other side. */
static void bar_arrive(void) {
    if (!hom.bar_wait) return;
    hom.bar_wait = 0;
    animate(&hom.bar_x, set_bar_x, hom.bar_dir * MB_TEXT_W / 2, 0, BAR_MS, NULL);
}

static void bar_move(int dx, int dy) {
    if (hom.on_bar == 2) return;
    if (!hom.across && -dy >= BAR_UP && -dy > LV_ABS(dx)) {
        hom.on_bar = 2;
        lvu_ask(LVE_BAR_OPEN, 0);
    } else if (hom.across || (!hom.m->no_next && LV_ABS(dx) > BAR_SLOP && 2 * LV_ABS(dx) > 3 * LV_ABS(dy))) {
        lv_anim_delete(&hom.bar_x, NULL);
        hom.across = 1;
        set_bar_x(NULL, dx - LV_CLAMP(-BAR_SLOP, dx, BAR_SLOP));
    }
}

static void bar_release(int released) {
    if (!hom.across) return;
    hom.across = 0;
    if (!released || LV_ABS(hom.bar_x) < BAR_SWIPE) {
        animate(&hom.bar_x, set_bar_x, hom.bar_x, 0, BAR_MS, NULL);
        return;
    }
    hom.bar_dir = hom.bar_x < 0 ? 1 : -1;
    hom.bar_wait = lvu_host.now_ms() | 1;
    animate(&hom.bar_x, set_bar_x, hom.bar_x, -hom.bar_dir * MB_TEXT_W, BAR_MS / 2, NULL);
    lvu_ask(hom.bar_dir > 0 ? LVE_BAR_NEXT : LVE_BAR_PREV, 0);
}

/* The finger. */
static void set_zoom(void *o, int32_t v) {
    (void)o;
    hom.zoom = v;
    dirty_cell(hom.zoom_cell - 1);
}

/* The pressed thing lights up: a cover shrinks, the rest has another look. */
static void light(int on) {
    if (on == hom.lit) return;
    hom.lit = on;
    if (hom.pressed < 0 || hom.pressed >= LVE_BAR) {
        if (hom.pressed == HIT_PLAY || hom.pressed == HIT_NEXT)
            dirty_bar_inner();
        else if (hom.pressed == LVE_BAR)
            dirty_bar();
        else {
            hom.bar_cache_ok = 0;
            lv_obj_invalidate(hom.view);
        }
        return;
    }
    if (on && hom.zoom_cell != hom.pressed + 1) {
        dirty_cell(hom.zoom_cell - 1); /* (one still on its way back) */
        hom.zoom_cell = hom.pressed + 1, hom.zoom = 0;
    }
    animate(&hom.zoom, set_zoom, hom.zoom, on ? 256 : 0, SHRINK_MS, NULL);
}

static void tapped(int hit) {
    if (hit >= HIT_ROW)
        lvu_ask(LVE_ROW, hit - HIT_ROW);
    else if (hit >= 0 && hit < LVE_BAR)
        lvu_ask(LVE_OPEN, hit);
    else if (hit == LVE_BAR)
        lvu_ask(LVE_BAR_OPEN, 0);
    else if (hit == HIT_PLAY)
        lvu_ask(LVE_BAR_PLAY, 0);
    else if (hit == HIT_NEXT)
        lvu_ask(LVE_BAR_NEXT, 0);
    else if (hit == HIT_MIX)
        lvu_ask(LVE_MIX, 0);
    else if (hit == HIT_MIX_PLAY)
        lvu_ask(LVE_MIX_PLAY, 0);
    else if (hit == HIT_STATS)
        lvu_ask(LVE_STATS, 0);
    else if (hit == HIT_STOP)
        lvu_ask(LVE_PILL_STOP, 0);
}

static void settle(void) {
    if (hom.s.off == hom.drawn) return;
    hom.drawn = hom.s.off;
    hom.bar_cache_ok = 0;
    lv_obj_invalidate(hom.view);
}

static void on_view(lv_event_t *e) {
    lv_event_code_t c = lv_event_get_code(e);
    unsigned now = lvu_host.now_ms();
    int up = c == LV_EVENT_RELEASED || c == LV_EVENT_PRESS_LOST, tap;
    lv_point_t p;
    if (c == LV_EVENT_DRAW_MAIN) {
        on_draw(lv_event_get_layer(e));
        return;
    }
    if (c != LV_EVENT_PRESSED && c != LV_EVENT_PRESSING && c != LV_EVENT_LONG_PRESSED && !up) return;
    lvu_point(&p);
    if (c == LV_EVENT_PRESSED) {
        if (hom.held) drop();
        lvm_head(NULL, NULL, NULL, 0);
        hom.x0 = p.x, hom.y0 = p.y, hom.press_at = now;
        hom.on_bar = hom.m->bar && inside(p.x, p.y, MB_X, MB_Y, MB_W, MB_H);
        hom.across = 0;
        if (!hom.on_bar) lvu_scroll_press(&hom.s, p.y);
        hom.pressed = lvu_scroll_settled(&hom.s) || (hom.m->bar && p.y >= MB_Y) ? hit_at(p.x, p.y) : HIT_NONE;
        if (hom.on_bar) light(1);
    } else if (c == LV_EVENT_LONG_PRESSED) {
        if (hom.on_bar || !lvu_scroll_holding(&hom.s) || hom.pressed < 0 || hom.pressed >= LVE_BAR ||
            hit_at(p.x, p.y) != hom.pressed)
            return;
        lvm_head(hom.m->cell[hom.pressed].name, hom.m->cell[hom.pressed].sub, hom.m->pic(hom.pressed),
                 side_of(hom.pressed));
        lvu_ask(LVE_HOLD, hom.pressed);
        drop();
        if (hom.pressed < hom.m->pins) hom.held = hom.pressed + 1;
        light(0);
        hom.pressed = HIT_NONE, hom.s.down = 0;
    } else if (hom.held) {
        if (!up)
            hand_move(p.x, p.y);
        else if (hom.hand && hom.lifting == 1)
            hand_release(p.x, p.y, c == LV_EVENT_PRESS_LOST);
        else
            hom.held = 0;
    } else if (hom.on_bar) {
        if (!up) {
            bar_move(p.x - hom.x0, p.y - hom.y0);
            if (hom.across || hom.on_bar == 2 || LV_ABS(p.y - hom.y0) > BAR_SLOP) light(0);
            return;
        }
        light(0);
        if (c == LV_EVENT_RELEASED && !hom.across && hom.on_bar == 1 && !lvu_touch_dragged() &&
            hit_at(p.x, p.y) == hom.pressed)
            tapped(hom.pressed);
        bar_release(c == LV_EVENT_RELEASED);
        hom.on_bar = 0, hom.pressed = HIT_NONE;
    } else if (!hom.s.down) {
        return;
    } else if (!up) {
        if (lvu_scroll_move(&hom.s, p.y) || lvu_touch_dragged()) {
            light(0);
            hom.pressed = HIT_NONE;
        }
        if (hom.s.drag)
            settle();
        else if (hom.pressed != HIT_NONE && now - hom.press_at >= PRESS_MS)
            light(1);
    } else {
        tap = lvu_scroll_release(&hom.s);
        light(0);
        if (tap && c == LV_EVENT_RELEASED && hit_at(p.x, p.y) == hom.pressed) tapped(hom.pressed);
        hom.pressed = HIT_NONE;
    }
}

/* The page. */
static void home_step(void) {
    unsigned now = lvu_host.now_ms(), dt = LV_MIN(now - hom.then, 64);
    int bar, i;
    hom.then = now;
    lvd_step();
    for (i = 0; i < LVE_BAR; ++i)
        if (hom.ready[i]) {
            dirty_cell(i);
            if ((int)(now - hom.ready[i]) >= FADE_MS) hom.ready[i] = 0;
        }
    lift_step(dt);
    pins_step(dt);
    if (hom.bar_wait && (int)(now - hom.bar_wait) > BAR_WAIT_MS) bar_arrive();
    if (!hom.m->bar || !hom.m->playing || hom.on_bar || hom.bar_x || hom.bar_y || hom.bar_wait) {
        if (hom.bar_title.off || hom.bar_artist.off) hom.bar_title.off = hom.bar_artist.off = 0, dirty_bar_text();
        hom.bar_roll_ms = 0;
        if (!hom.m->playing) hom.bar_rounds = 0;
    } else if (hom.bar_rounds < BAR_ROLL_MAX && !lvd_shown() && !lvn_up() && !lvm_up() && !hom.s.drag && !hom.s.coast &&
               !hom.held && (hom.bar_title.len > hom.bar_title.w || hom.bar_artist.len > hom.bar_artist.w)) {
        int ot = hom.bar_title.off, oa = hom.bar_artist.off;
        hom.bar_roll_ms += dt;
        if (!(lvu_roll_step(&hom.bar_title, hom.bar_roll_ms) | lvu_roll_step(&hom.bar_artist, hom.bar_roll_ms))) {
            hom.bar_roll_ms = 0;
            ++hom.bar_rounds;
        }
        if (hom.bar_title.off != ot || hom.bar_artist.off != oa) dirty_bar_text();
    }
    lvu_scroll_step(&hom.s, dt), settle();
    bar = lvu_scroll_bar(&hom.s);
    if (bar != hom.scroll_bar) hom.scroll_bar = bar, dirty(LVU_W - 5, 0, 5, LVU_H);
}

static int home_moving(void) {
    int i;
    for (i = 0; i < LVE_BAR; ++i)
        if (hom.ready[i]) return 1;
    for (i = 0; i < hom.m->pins; ++i)
        if (hom.px[i] != (float)slot_x(slot_of(i)) || hom.py[i] != (float)slot_y(slot_of(i))) return 1;
    return lvd_moving() || hom.s.drag || hom.s.coast || lvm_moving() || hom.across || hom.hand ||
           lv_anim_get(&hom.zoom, NULL) || lv_anim_get(&hom.lift, NULL) || lv_anim_get(&hom.bar_x, NULL) ||
           lv_anim_get(&hom.bar_y, NULL);
}

static void note_pics(int fade) {
    int i;
    for (i = 0; i < LVE_BAR; ++i) {
        const unsigned *px = i < LVE_ALBUMS                   ? i < hom.m->pins ? hom.m->pic(i) : NULL
                             : i < LVE_ALBUMS + hom.m->albums ? hom.m->pic(i)
                                                              : NULL;
        if (px && !hom.had[i] && fade) hom.ready[i] = lvu_host.now_ms() | 1;
        hom.had[i] = px;
    }
}

static void home_build(void) {
    lv_obj_t *scr = lv_screen_active();
    lvu_measure(0);
    lvd_give(NULL);
    lv_indev_set_long_press_time(lvu_indev, RM_LONG_MS);
    hom.view = lvu_box(scr, 0, 0, LVU_W, LVU_H);
    lv_obj_set_clickable(hom.view, true);
    lv_obj_add_event_cb(hom.view, on_view, LV_EVENT_ALL, NULL);
    lvd_build();
    lvm_build();
    hom.raised = lvu_box(scr, 0, 0, 1, 1);
    lv_obj_set_hidden(hom.raised, 1);
    lv_obj_add_event_cb(hom.raised, on_raised, LV_EVENT_DRAW_MAIN, NULL);
    lay_out();
    pins_stand();
    note_pics(0);
    lvu_scroll_to(&hom.s, hom.first_off);
    hom.s.moved_at = 0; /* (no scroll bar as it opens) */
}

void lve_give(const lve_model *m, int off) {
    lve_reset();
    lv_memzero(&hom, sizeof hom);
    hom.m = m, hom.pressed = HIT_NONE, hom.first_off = off, hom.bar_was = m->bar;
}

void lve_changed(void) {
    char title[sizeof hom.bar_title.text];
    lv_strlcpy(title, hom.bar_title.text, sizeof title);
    lay_out();
    if (hom.hand && hom.lifting == 2) { /* the order is the model's now */
        if (hom.slot < hom.m->pins)
            hom.held = hom.slot + 1, hom.hand = 0;
        else
            drop();
    } else if (hom.held && !hom.hand &&
               (!lvm_up() ||
                (hom.held - 1 < LVE_ALBUMS ? hom.held > hom.m->pins : hom.held - 1 - LVE_ALBUMS >= hom.m->albums)))
        drop(); /* (a pin was unpinned or the section shrank: do not settle a stale cell) */
    if (!hom.hand) pins_stand();
    if (hom.s.off > hom.s.end && !hom.s.down) lvu_scroll_to(&hom.s, hom.s.end);
    note_pics(1);
    if (lv_strcmp(title, hom.bar_title.text)) bar_arrive();
    if (hom.bar_was != hom.m->bar) {
        hom.bar_was = hom.m->bar;
        animate(&hom.bar_y, set_bar_y, hom.bar_was ? LVU_H - MB_Y : 0, hom.bar_was ? 0 : LVU_H - MB_Y, BAR_MS, NULL);
    }
    hom.bar_cache_ok = 0;
    lv_obj_invalidate(hom.view);
}

int lve_off(void) { return LV_CLAMP(0, hom.s.off, hom.s.end); }
int lve_resting(void) { return !hom.s.down && !hom.held && !hom.on_bar && !home_moving(); }
int lve_scrolling(void) {
    return hom.s.down || hom.s.drag || hom.s.coast || hom.held || hom.on_bar || hom.across || hom.hand ||
           lvd_moving() || lvm_moving();
}
int lve_open_up(void) { return lvm_up() || hom.held; }

int lve_cell_box(int cell, int *x, int *y, int *side) {
    if (!hom.m || cell < 0 || cell >= LVE_BAR) return 0;
    *side = side_of(cell);
    return *side > 0 && place(cell, x, y);
}

int lve_mix_box(int *x, int *y, int *w, int *h) {
    int sy;
    if (!hom.m || !hom.m->mix) return 0;
    sy = hom.mix_y + DM_TOP - hom.s.off;
    if (sy + DM_H <= 0 || sy >= LVU_H) return 0;
    *x = DM_X, *y = sy, *w = DM_W, *h = DM_H;
    return 1;
}

static int cover_at(int *x, int *y, int *side) {
    *side = side_of(hom.out - 1);
    return place(hom.out - 1, x, y);
}

static void back_in(void) {
    hom.out = 0;
    hom.bar_cache_ok = 0;
    lv_obj_invalidate(hom.view);
}

void lve_album(int cell, const lvd_model *m) {
    hom.out = cell + 1;
    hom.bar_cache_ok = 0;
    lv_obj_invalidate(hom.view);
    lvd_show(m, cell < 0 ? NULL : cover_at, back_in);
}

static void lve_player(int cell, const lvn_model *m) {
    hom.out = cell + 1;
    hom.bar_cache_ok = 0;
    lv_obj_invalidate(hom.view);
    lvn_show(m, cell < 0 ? NULL : cover_at, back_in);
}

const lvu_view lve_view = {home_build, home_step, NULL, home_moving, NULL, lve_player, lve_album};
