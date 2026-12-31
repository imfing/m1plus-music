/* A service's home and sign-in cards on the LVGL card view (docs/modules/lvgl.md): status line, cover shelf, songs, tiles, big hero,
 * account, artist.
 */
#include "lvcore.h"

#define ORIGIN_X 10 /* a card's x, which the touches are relative to */
#define PRESS_MS 55 /* as a row's: a touch that begins a scroll lights nothing */
#define SLOP 8 /* px until a touch is across or down */

#define SHELF_X 12
#define SHELF_PITCH (LVC_SHELF_SIDE + 10)
#define SHELF_HEAD_H 28
#define SHELF_TITLE_Y (SHELF_HEAD_H + LVC_SHELF_SIDE + 4)
#define SHELF_SUB_Y (SHELF_TITLE_Y + 18)
#define SHELF_NOTE_Y (SHELF_SUB_Y + 16)

#define SONG_DOTS_X (RM_MORE_RIGHT - RM_MORE_W + (RM_MORE_W - RM_DOTS_PX) / 2) /* as patch/lvgl/lvlist.c dots_x */
#define SONG_END (SONG_DOTS_X + RM_INK_X - RM_INK_GAP)
#define SONG_BEAT_MS 80

#define CHIP_X 12
#define CHIP_PAD 13
#define CHIP_GAP 8

#define RANK_W 24 /* the songs' numbers, and how far they move the rest */

#define IMGS 64 /* pictures one frame shows: LVGL reads their descriptors after the draw call */

#define TILE_W ((300 - LVC_TILE_GAP) / 2)
#define TILE_R 14
#define TILE_TEXT_X 44

#define HERO_TITLE_H 30
#define HERO_LINE_H 20
#define HERO_LINES 3
#define HERO_GAP 12

static struct {
    const void *card; /* the data of the card under the contact: a page has several, whose cells share their numbers */
    int cell, lit; /* the one pressed, -1 none; it shows it */
    int x0, y0, drawn[LVC_SHELVES];
    unsigned at;
    lvu_scroll s[LVC_SHELVES];
    int wave, wave_y, wave_on, beat; /* the playing song's bars, as they were last drawn */
    unsigned beat_at;
    lv_image_dsc_t img[IMGS];
    unsigned imgs;
} vt = {.cell = -1};

static const lv_image_dsc_t *vt_img(const unsigned *px, int side) {
    lv_image_dsc_t *d = &vt.img[vt.imgs++ % IMGS];
    lvu_image_dsc(d, side, side, px, 1);
    return d;
}

static int vt_press(const void *card, int cell, int rx, int ry) {
    vt.card = card, vt.cell = cell, vt.lit = 0;
    vt.x0 = rx, vt.y0 = ry, vt.at = lvu_host.now_ms();
    return 1;
}

static int vt_lit(const void *card, int cell) { return vt.lit && vt.card == card && vt.cell == cell; }

static int vt_vertical(int rx, int ry) { /* the contact is a scroll of the page */
    int dx = LV_ABS(rx - vt.x0), dy = LV_ABS(ry - vt.y0);
    return dy >= SLOP && dy > dx;
}

static void vt_glyph(lv_layer_t *l, const char *name, int cx, int cy) {
    const lv_image_dsc_t *g = name && *name ? lvu_pic_of(name) : NULL;
    if (g) lvu_put_image(l, g, cx - (int)g->header.w / 2, cy - (int)g->header.h / 2, 256, 255);
}

static void vt_line(lv_layer_t *l, const char *t, int x, int y, int w, int h, unsigned px, unsigned colour) {
    char fit[96];
    if (!t || !*t) return;
    lvu_fit(fit, sizeof fit, t, px, w);
    lvu_put_text(l, fit, x, y, w, h, px, colour, LV_TEXT_ALIGN_LEFT, 1);
}

static void vt_status_draw(lv_layer_t *l, int x, int y, int w, int h, const lvc_item *it) {
    int cy = y - 4; /* (up to the title, past the view's own space under it) */
    (void)x, (void)w, (void)h;
    if (it->flags & LVC_F_SPIN)
        lvu_put_spinner(l, SHELF_X + 7, cy, 6, lvu_host.now_ms(), 255);
    else
        vt_glyph(l, it->glyph, SHELF_X + 7, cy);
    vt_line(l, it->title, SHELF_X + 20, cy - 8, LVU_W - (SHELF_X + 20) - 12, 20, 14, lvu_pal.text2);
}

/* A touch on a card of cells: cell is the one under it, -1 none. */
static int vt_cells_touch(int kind, int rx, int ry, const void *card, int cell, int *out_sub) {
    int was;
    if (kind == LVU_DOWN) return cell < 0 ? 0 : vt_press(card, cell, rx, ry);
    if (kind == LVU_MOVE) {
        if (vt_vertical(rx, ry)) {
            vt.cell = -1, vt.lit = 0;
            return -1;
        }
        if (lvu_touch_dragged()) vt.cell = -1;
        return 1;
    }
    was = vt.cell;
    vt.cell = -1, vt.lit = 0;
    if (was < 0 || cell != was) return 0;
    *out_sub = was;
    return 2;
}

/* The grey of a second line: darker on a photo in Light Mode, as a list's. */
static unsigned vt_sub(void) { return lvc_over_photo() && lvu_host.light ? LVU_NP_SUB : lvu_pal.text2; }

/* A heading that opens the whole list (LVC_SHELF_ALL) when chev is non-zero. */
static void vt_heading(lv_layer_t *l, const void *card, const char *word, int x, int y, int chev) {
    char fit[96];
    lvu_fit(fit, sizeof fit, word, 18, LVU_W - x - (chev ? 40 : 12));
    lvu_put_text(l, fit, x, y, LVU_W - x - (chev ? 40 : 12), 24, 18,
                 chev && vt_lit(card, LVC_SHELF_ALL) ? lvu_pal.text2 : lvu_pal.text, LV_TEXT_ALIGN_LEFT, 1);
    if (chev) vt_glyph(l, "pod_chev", LVU_W - 18, y + 12);
}

/* The shelves. */
void lvc_shelf_to(int shelf, int off) {
    lvu_scroll *s = &vt.s[shelf];
    lv_memzero(s, sizeof *s);
    s->across = 1, s->end = off, vt.cell = -1; /* (its real end comes with the first drawing) */
    lvu_scroll_to(s, off);
}

int lvc_shelf_off(int shelf) { return vt.s[shelf].off; }

static void shelf_fit(const lvc_shelf_data *d) {
    lvu_scroll *s = &vt.s[d->at];
    int end = LV_MAX(2 * SHELF_X + d->n * SHELF_PITCH - (SHELF_PITCH - LVC_SHELF_SIDE) - LVU_W, 0);
    s->across = 1, s->view = LVU_W, s->end = end;
    if (s->off > end && !s->down && !s->coast) lvu_scroll_to(s, end);
}

static int shelf_over(const lvc_shelf_data *d) { return d->over ? LVC_SHELF_OVER_H : 0; }

static int shelf_hit(const lvc_shelf_data *d, int x, int ry) {
    int at = x - SHELF_X + vt.s[d->at].off, k;
    if (ry < SHELF_HEAD_H + shelf_over(d)) return d->no_all ? -1 : LVC_SHELF_ALL;
    if (at < 0) return -1;
    k = at / SHELF_PITCH;
    return k < d->n && at % SHELF_PITCH < LVC_SHELF_SIDE ? k : -1;
}

static void vt_shelf_draw(lv_layer_t *l, int x, int y, int w, int h, const lvc_item *it) {
    const lvc_shelf_data *d = (const lvc_shelf_data *)it->extra;
    int k;
    (void)x, (void)w, (void)h;
    if (!d) return;
    shelf_fit(d);
    if (d->over) {
        int tx = d->over_px ? SHELF_X + LVC_SHELF_OVER + 8 : SHELF_X;
        if (d->over_px) lvu_put_image(l, vt_img(d->over_px, LVC_SHELF_OVER), SHELF_X, y + 2, 256, 255);
        vt_line(l, d->over, tx, y, LVU_W - tx - 40, 18, 13, lvu_pal.text2);
        vt_heading(l, d, d->head, tx, y + 16, !d->no_all);
        y += LVC_SHELF_OVER_H;
    } else
        vt_heading(l, d, d->head, SHELF_X, y, !d->no_all);
    for (k = 0; k < d->n; ++k) {
        int cx = SHELF_X + k * SHELF_PITCH - vt.s[d->at].off, cy = y + SHELF_HEAD_H, in = 0;
        if (cx + LVC_SHELF_SIDE <= 0 || cx >= LVU_W) continue;
        if (vt_lit(d, k)) in = 3;
        if (d->cell[k].px) {
            const lv_image_dsc_t *g = vt_img(d->cell[k].px, LVC_SHELF_SIDE);
            if (in)
                lvu_put_cover(l, g, cx + in, cy + in, LVC_SHELF_SIDE - 2 * in, 255);
            else
                lvu_put_image(l, g, cx, cy, 256, 255);
        } else
            lvu_put_fill(l, cx, cy, LVC_SHELF_SIDE, LVC_SHELF_SIDE, lvc_card_rgb(0), 255, cover_radius(LVC_SHELF_SIDE));
        vt_line(l, d->cell[k].title, cx, y + SHELF_TITLE_Y, LVC_SHELF_SIDE, 18, 14, lvu_pal.text);
        vt_line(l, d->cell[k].sub, cx, y + SHELF_SUB_Y, LVC_SHELF_SIDE, 16, 13, vt_sub());
        vt_line(l, d->cell[k].note, cx, y + SHELF_NOTE_Y, LVC_SHELF_SIDE, 16, 12, lvu_pal.text3);
    }
}

static void shelf_let_go(void) { /* the finger went elsewhere, or no release came */
    lvu_scroll *s;
    vt.cell = -1, vt.lit = 0;
    for (s = vt.s; s < vt.s + LVC_SHELVES; ++s) {
        if (!s->down) continue;
        s->down = s->drag = 0;
        if (s->pos < 0 || s->pos > (float)s->end) s->coast = 1;
    }
}

/* A contact on what scrolls sideways by s; hit: the cell under it. */
static int strip_touch(int kind, int rx, int ry, const void *card, lvu_scroll *s, int hit, int *out_sub) {
    int x = rx + ORIGIN_X, cell;
    if (kind == LVU_DOWN) {
        lvu_scroll_press(s, x);
        return vt_press(card, s->caught ? -1 : hit, rx, ry);
    }
    if (kind == LVU_MOVE) {
        if (!s->drag && vt_vertical(rx, ry)) {
            shelf_let_go();
            return -1;
        }
        if (s->drag || LV_ABS(rx - vt.x0) > LV_ABS(ry - vt.y0)) lvu_scroll_move(s, x);
        if (s->drag || lvu_touch_dragged()) vt.cell = -1;
        return 1;
    }
    cell = vt.cell;
    vt.cell = -1, vt.lit = 0;
    if (!lvu_scroll_release(s) || cell < 0 || hit != cell) return 0;
    *out_sub = cell;
    return 2;
}

static int vt_shelf_touch(int kind, int rx, int ry, int w, int h, const lvc_item *it, int *out_sub) {
    const lvc_shelf_data *d = (const lvc_shelf_data *)it->extra;
    (void)w, (void)h;
    if (!d) return 0;
    shelf_fit(d);
    return strip_touch(kind, rx, ry, d, &vt.s[d->at], shelf_hit(d, rx + ORIGIN_X, ry), out_sub);
}

/* The chips. */
static int chip_w(const lvc_chips_data *d, int k) { return lvu_text_w(d->name[k], 15) + 2 * CHIP_PAD; }

static void chips_fit(const lvc_chips_data *d) {
    lvu_scroll *s = &vt.s[d->at];
    int end = 2 * CHIP_X - CHIP_GAP - LVU_W, k;
    for (k = 0; k < d->n; ++k) end += chip_w(d, k) + CHIP_GAP;
    s->across = 1, s->view = LVU_W, s->end = LV_MAX(end, 0);
    if (s->off > s->end && !s->down && !s->coast) lvu_scroll_to(s, s->end);
}

static void vt_chips_draw(lv_layer_t *l, int x, int y, int w, int h, const lvc_item *it) {
    const lvc_chips_data *d = (const lvc_chips_data *)it->extra;
    int k, cw;
    (void)w, (void)h;
    if (!d) return;
    chips_fit(d);
    x = CHIP_X - vt.s[d->at].off;
    for (k = 0; k < d->n; ++k, x += cw + CHIP_GAP) {
        cw = chip_w(d, k);
        if (x + cw <= 0 || x >= LVU_W) continue;
        lvu_put_fill(l, x, y, cw, LVC_CHIPS_H, lvc_card_rgb(vt_lit(d, k)), 255, LVC_CHIPS_H / 2);
        lvu_put_text(l, d->name[k], x, y, cw, LVC_CHIPS_H, 15, lvu_pal.text, LV_TEXT_ALIGN_CENTER, 1);
    }
}

static int vt_chips_touch(int kind, int rx, int ry, int w, int h, const lvc_item *it, int *out_sub) {
    const lvc_chips_data *d = (const lvc_chips_data *)it->extra;
    int k, hit = -1, x;
    (void)w, (void)h;
    if (!d) return 0;
    chips_fit(d);
    x = rx + ORIGIN_X - CHIP_X + vt.s[d->at].off;
    for (k = 0; k < d->n && hit < 0; ++k) {
        int cw = chip_w(d, k);
        if (x >= 0 && x < cw) hit = k;
        x -= cw + CHIP_GAP;
    }
    return strip_touch(kind, rx, ry, d, &vt.s[d->at], hit, out_sub);
}

/* The songs: the rows of the Songs page (patch/lvgl/lvlist.c put_row_data), at its places. */
static int songs_hit(const lvc_songs_data *d, int x, int ry) {
    int k = (ry - LVC_SONGS_HEAD_H) / LIST_ROW_H;
    if (ry < LVC_SONGS_HEAD_H) return d->no_all ? -1 : LVC_SHELF_ALL;
    if (k >= d->n) return -1;
    return x >= SONG_DOTS_X - (RM_MORE_W - RM_DOTS_PX) / 2 ? k + LVC_SONGS_DOTS : k;
}

static void vt_songs_draw(lv_layer_t *l, int x, int y, int w, int h, const lvc_item *it) {
    const lvc_songs_data *d = (const lvc_songs_data *)it->extra;
    const lv_image_dsc_t *g;
    char fit[160];
    int k, tx;
    (void)w, (void)h;
    if (!d) return;
    x = d->rank ? RANK_W : 0, tx = LIST_TEXT_X + x;
    vt_heading(l, d, d->head, SHELF_X, y, !d->no_all);
    for (k = 0; k < d->n; ++k) {
        int ry = y + LVC_SONGS_HEAD_H + k * LIST_ROW_H, end = SONG_END;
        if (ry + LIST_ROW_H <= -LVU_OVER || ry >= LVU_H) continue;
        if (vt_lit(d, k)) lvu_put_press(l, 0, ry, LVU_W, LIST_ROW_H, lvc_over_photo());
        if (d->row[k].px) {
            lvu_put_image(l, vt_img(d->row[k].px, LIST_ART), LIST_ART_X + x, ry + LIST_ART_Y, 256, 255);
        }
        if (d->rank) {
            lv_snprintf(fit, sizeof fit, "%d", k + 1);
            lvu_put_text(l, fit, LIST_ART_X - 4, ry, RANK_W, LIST_ROW_H, 17, vt_sub(), LV_TEXT_ALIGN_CENTER, 1);
        }
        lvu_put_hair(l, tx, ry + LIST_ROW_H - 1, LIST_HAIR_END - tx, lvc_over_photo());
        if (k == d->playing) {
            end -= AB_WAVE + 6;
            vt.wave = 1, vt.wave_y = ry + (LIST_ROW_H - AB_WAVE) / 2;
            vt.wave_on = lvu_host.playing && lvu_host.playing();
            lvu_put_bars(l, end + 4, vt.wave_y, AB_WAVE, vt.wave_on ? vt.beat : -1, 255);
        }
        lvu_fit(fit, sizeof fit, d->row[k].title, 20, end - tx - (d->row[k].star ? FS_STAR_GAP + FS_STAR : 0));
        lvu_put_text(l, fit, tx, ry + LIST_TITLE_Y, LVU_W - tx, LIST_TITLE_H, 20, lvu_pal.text, LV_TEXT_ALIGN_LEFT, 1);
        if (d->row[k].star && (g = lvu_pic_of("sg_star")) != NULL)
            lvu_put_image(l, g, tx + lvu_text_w(fit, 20) + FS_STAR_GAP,
                          ry + LIST_TITLE_Y + (LIST_TITLE_H - FS_STAR) / 2 + FS_STAR_DY, 256, 142);
        vt_line(l, d->row[k].sub, tx, ry + LIST_SUB_Y, end - tx, LIST_SUB_H, 18, vt_sub());
        if ((g = lvu_pic_of("rm_dots")) != NULL)
            lvu_put_image(l, g, SONG_DOTS_X, ry + (LIST_ROW_H - RM_DOTS_PX) / 2, 256, 140);
    }
}

static int vt_songs_touch(int kind, int rx, int ry, int w, int h, const lvc_item *it, int *out_sub) {
    const lvc_songs_data *d = (const lvc_songs_data *)it->extra;
    (void)w, (void)h;
    return d ? vt_cells_touch(kind, rx, ry, d, songs_hit(d, rx + ORIGIN_X, ry), out_sub) : 0;
}

static int songs_step(unsigned now) { /* the bars alone are drawn again */
    int on;
    if (!vt.wave || lvc_custom_busy() || lvn_shown()) return 0;
    on = lvu_host.playing && lvu_host.playing();
    if (on == vt.wave_on && (!on || now - vt.beat_at < SONG_BEAT_MS)) return 0;
    vt.beat_at = now, vt.beat += on, vt.wave_on = on;
    vt.wave = 0; /* (until they are drawn: a row out of view has none) */
    lvc_redraw_box(SONG_END - AB_WAVE - 2, vt.wave_y, AB_WAVE, AB_WAVE);
    lvu_ambient();
    return 1;
}

/* The tiles. */
static int tile_base(unsigned px) { /* a line's baseline, from the middle of its box */
    const lv_font_t *f = lvu_font_of(px);
    return f->line_height - f->line_height / 2 - f->base_line;
}

static int tile_h(const lvc_tiles_data *d) { return d->pics ? LVC_PIC_H : LVC_TILE_H; }

static int tile_hit(const lvc_tiles_data *d, int rx, int ry) {
    int col = rx >= TILE_W + LVC_TILE_GAP / 2, k = ry / (tile_h(d) + LVC_TILE_GAP) * 2 + col;
    return rx >= 0 && rx < 300 && ry >= 0 && k < d->n ? k : -1;
}

/* Its picture on the left, its name on one line or two. */
static void put_pic_tile(lv_layer_t *l, const lvc_tile *t, int x, int y, int w) {
    int tx = x + LVC_PIC_H + 9, tw = w - LVC_PIC_H - 17, i, cut = 0;
    char one[96];
    if (t->px) lvu_put_image(l, vt_img(t->px, LVC_PIC_H), x, y, 256, 255);
    if (lvu_text_w(t->name, 14) <= tw) {
        vt_line(l, t->name, tx, y, tw, LVC_PIC_H, 14, lvu_pal.text);
        return;
    }
    for (i = 0; t->name[i] && i < (int)sizeof one - 1; ++i) { /* the last space the first line has room for */
        one[i] = t->name[i], one[i + 1] = 0;
        if (t->name[i] != ' ') continue;
        one[i] = 0;
        if (lvu_text_w(one, 14) > tw) break;
        cut = i, one[i] = ' ';
    }
    if (!cut) {
        vt_line(l, t->name, tx, y, tw, LVC_PIC_H, 14, lvu_pal.text);
        return;
    }
    lv_strlcpy(one, t->name, (size_t)cut + 1);
    vt_line(l, one, tx, y + 6, tw, 18, 14, lvu_pal.text);
    vt_line(l, t->name + cut + 1, tx, y + 24, tw, 18, 14, lvu_pal.text);
}

static void vt_tiles_draw(lv_layer_t *l, int x, int y, int w, int h, const lvc_item *it) {
    const lvc_tiles_data *d = (const lvc_tiles_data *)it->extra;
    int k;
    (void)w, (void)h;
    for (k = 0; d && k < d->n; ++k) {
        int tx = x + (k & 1) * (TILE_W + LVC_TILE_GAP), ty = y + k / 2 * (tile_h(d) + LVC_TILE_GAP);
        int tx0 = d->tile[k].glyph ? TILE_TEXT_X : 16, room = TILE_W - tx0 - 10, vw = 0, px;
        const char *v = d->tile[k].value;
        if (ty + tile_h(d) <= 0 || ty >= LVU_H) continue;
        lvu_put_fill(l, tx, ty, TILE_W, tile_h(d), lvc_card_rgb(vt_lit(d, k)), 255, d->pics ? LVC_PIC_R : TILE_R);
        if (d->pics) {
            put_pic_tile(l, &d->tile[k], tx, ty, TILE_W);
            continue;
        }
        vt_glyph(l, d->tile[k].glyph, tx + 24, ty + LVC_TILE_H / 2);
        if (v && *v) {
            vw = lvu_text_w(v, 14) + 2;
            room -= vw + 6;
        }
        px = lvu_text_w(d->tile[k].name, 17) <= room ? 17 : lvu_text_w(d->tile[k].name, 15) <= room ? 15 : 13;
        if (vw)
            lvu_put_text(l, v, tx + TILE_W - 12 - vw, ty + tile_base(px) - tile_base(14), vw, LVC_TILE_H, 14,
                         lvu_pal.text2, LV_TEXT_ALIGN_RIGHT, 1);
        vt_line(l, d->tile[k].name, tx + tx0, ty, room, LVC_TILE_H, px, lvu_pal.text);
    }
}

static int vt_tiles_touch(int kind, int rx, int ry, int w, int h, const lvc_item *it, int *out_sub) {
    const lvc_tiles_data *d = (const lvc_tiles_data *)it->extra;
    (void)w, (void)h;
    return d ? vt_cells_touch(kind, rx, ry, d, tile_hit(d, rx, ry), out_sub) : 0;
}

int lvc_tiles_box(const lvc_item *it, int sub, int *x, int *y, int *side, int *card) {
    if (sub < 0 || !it->extra) return 0;
    if (it->tail == LVC_CUST_SHELF) {
        const lvc_shelf_data *d = (const lvc_shelf_data *)it->extra;
        if (sub >= d->n) return 0;
        *x = SHELF_X + sub * SHELF_PITCH - vt.s[d->at].off, *y = SHELF_HEAD_H + shelf_over(d);
        *side = LVC_SHELF_SIDE, *card = 0;
        return 1;
    }
    if (it->tail == LVC_CUST_TILES) {
        const lvc_tiles_data *d = (const lvc_tiles_data *)it->extra;
        if (!d->pics || sub >= d->n) return 0;
        *x = ORIGIN_X + (sub & 1) * (TILE_W + LVC_TILE_GAP), *y = sub / 2 * (LVC_PIC_H + LVC_TILE_GAP);
        *side = LVC_PIC_H, *card = 1;
        return 1;
    }
    return 0;
}

int lvc_tiles_step(unsigned dt) {
    int dirty = 0, k, down = vt.cell >= 0;
    for (k = 0; k < LVC_SHELVES; ++k) down |= vt.s[k].down;
    if (down && !lvc_custom_busy()) shelf_let_go(), dirty = 1; /* (lvc_reload ended the press) */
    songs_step(lvu_host.now_ms());
    for (k = 0; k < LVC_SHELVES; ++k) {
        lvu_scroll_step(&vt.s[k], dt);
        if (vt.s[k].off != vt.drawn[k]) vt.drawn[k] = vt.s[k].off, dirty = 1;
    }
    if (vt.cell >= 0 && !vt.lit && lvu_host.now_ms() - vt.at >= PRESS_MS) vt.lit = 1, dirty = 1;
    return dirty;
}

int lvc_tiles_moving(void) {
    int k, moving = 0;
    for (k = 0; k < LVC_SHELVES; ++k) moving |= vt.s[k].drag || vt.s[k].coast;
    return moving;
}

/* The big hero. */
int lvc_bighero_h(const lvc_bighero_data *d) {
    return d->side + HERO_GAP + HERO_TITLE_H + HERO_LINES * HERO_LINE_H + (d->status ? HERO_LINE_H + 8 : 0);
}

static void vt_bighero_draw(lv_layer_t *l, int x, int y, int w, int h, const lvc_item *it) {
    const lvc_bighero_data *d = (const lvc_bighero_data *)it->extra;
    int cx = x + w / 2, cy, ty;
    char fit[96];
    (void)h;
    if (!d) return;
    cy = y + d->side / 2, ty = y + d->side + HERO_GAP;
    if (d->qr) {
        lvc_put_qr(l, cx, cy, d->qr, d->qr_size, d->side - 8);
    } else {
        lvu_put_fill(l, cx - d->side / 2, y, d->side, d->side, lvc_card_rgb(0), 255, d->side > 100 ? 12 : 20);
        if (d->glyph)
            vt_glyph(l, d->glyph, cx, cy);
        else
            lvu_put_spinner(l, cx, cy, 14, lvu_host.now_ms(), 255);
    }
    if (d->title) {
        unsigned px = lvu_text_w(d->title, 22) <= w ? 22 : 18;
        lvu_fit(fit, sizeof fit, d->title, px, w);
        lvu_put_text(l, fit, x, ty, w, HERO_TITLE_H, px, lvu_pal.text, LV_TEXT_ALIGN_CENTER, 1);
    }
    ty += HERO_TITLE_H + 2;
    if (d->text)
        lvc_put_wrapped(l, d->text, x + 35, ty, w - 70, 15, HERO_LINE_H, lvu_pal.text2, LV_TEXT_ALIGN_CENTER,
                        HERO_LINES);
    if (d->status) {
        int tw;
        ty += HERO_LINES * HERO_LINE_H + 4;
        lvu_fit(fit, sizeof fit, d->status, 15, w - 24);
        tw = lvu_text_w(fit, 15) + 22;
        lvu_put_spinner(l, cx - tw / 2 + 7, ty + HERO_LINE_H / 2, 6, lvu_host.now_ms(), 255);
        lvu_put_text(l, fit, cx - tw / 2 + 22, ty, tw, HERO_LINE_H, 15, lvu_pal.text2, LV_TEXT_ALIGN_LEFT, 1);
    }
}

static void vt_who_draw(lv_layer_t *l, int x, int y, int w, int h, const lvc_item *it) {
    const char *t = it->title ? it->title : "";
    char one[5] = "";
    int n = (*t & 0xE0) == 0xC0 ? 2 : (*t & 0xF0) == 0xE0 ? 3 : (*t & 0xF8) == 0xF0 ? 4 : 1, k, d = 48;
    int tx = x + 12 + d + 14, tw = x + w - 14 - tx;
    for (k = 0; k < n && t[k]; ++k) one[k] = t[k];
    if (*one >= 'a' && *one <= 'z') *one -= 32;
    lvu_put_fill(l, x + 12, y + (h - d) / 2, d, d, lvu_pal.surface2, 255, d / 2);
    lvu_put_text(l, one, x + 12, y + (h - d) / 2, d, d, 22, lvu_pal.text, LV_TEXT_ALIGN_CENTER, 1);
    vt_line(l, t, tx, y + h / 2 - 25, tw, 26, 20, lvu_pal.text);
    vt_line(l, it->sub, tx, y + h / 2 + 2, tw, 20, 15, lvu_pal.text2);
}

/* The artist: x is a card's, the places are the list head's (patch/lvgl/lvlist.c put_head). */
static int artist_pill(const lvc_artist_data *d, int k, int *w) { /* its x; a pill alone stands in the middle */
    *w = k ? AL_SHUFFLE_W : AL_PLAY_W;
    return !d->pill[!k] ? (LVU_W - *w) / 2 : k ? AL_SHUFFLE_X : AL_PLAY_X;
}

static int artist_hit(const lvc_artist_data *d, int x, int ry) {
    int py = AL_HEAD_PILL_Y - AL_PHOTO_Y, k, px, pw;
    if (ry < py || ry >= py + SG_PILL_H) return -1;
    for (k = 0; k < 2; ++k) {
        px = artist_pill(d, k, &pw);
        if (d->pill[k] && x >= px && x < px + pw) return k;
    }
    return -1;
}

static void vt_artist_draw(lv_layer_t *l, int x, int y, int w, int h, const lvc_item *it) {
    static lv_image_dsc_t img;
    const lvc_artist_data *d = (const lvc_artist_data *)it->extra;
    char name[128];
    int k;
    (void)x, (void)w, (void)h;
    if (!d) return;
    y -= AL_PHOTO_Y;
    if (d->pic && !lvc_morphing()) {
        lvu_image_dsc(&img, AL_PHOTO_D, AL_PHOTO_D, d->pic, 1);
        lvu_put_image(l, &img, AL_PHOTO_X, y + AL_PHOTO_Y, 256, 255);
    }
    lvu_fit(name, sizeof name, it->title, 22, PH_NAME_W);
    lvu_put_text(l, name, PH_NAME_X, y + AL_NAME_Y, PH_NAME_W, PH_NAME_H, 22, lvu_pal.text, LV_TEXT_ALIGN_CENTER, 1);
    for (k = 0; k < 2; ++k) {
        int pw, px = artist_pill(d, k, &pw);
        if (!d->pill[k]) continue;
        lvu_put_pair_fill(l, px, y + AL_HEAD_PILL_Y, pw, vt_lit(d, k), lvc_over_photo());
        lvu_put_pill_word(l, d->pill[k], lvu_pic_of(d->glyph[k]), 1, px, y + AL_HEAD_PILL_Y, pw, lvu_pal.text, 0);
    }
}

static int vt_artist_touch(int kind, int rx, int ry, int w, int h, const lvc_item *it, int *out_sub) {
    const lvc_artist_data *d = (const lvc_artist_data *)it->extra;
    (void)w, (void)h;
    return d ? vt_cells_touch(kind, rx, ry, d, artist_hit(d, rx + ORIGIN_X, ry), out_sub) : 0;
}

void lvc_tiles_init(void) {
    lvc_register_custom(LVC_CUST_STATUS, vt_status_draw, NULL);
    lvc_register_custom(LVC_CUST_SHELF, vt_shelf_draw, vt_shelf_touch);
    lvc_register_custom(LVC_CUST_CHIPS, vt_chips_draw, vt_chips_touch);
    lvc_register_custom(LVC_CUST_TILES, vt_tiles_draw, vt_tiles_touch);
    lvc_register_custom(LVC_CUST_BIGHERO, vt_bighero_draw, NULL);
    lvc_register_custom(LVC_CUST_WHO, vt_who_draw, NULL);
    lvc_register_custom(LVC_CUST_SONGS, vt_songs_draw, vt_songs_touch);
    lvc_register_custom(LVC_CUST_ARTIST, vt_artist_draw, vt_artist_touch);
}
