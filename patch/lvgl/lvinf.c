/* The track information of the LVGL Now Playing page, its third side (docs/modules/lvgl-player.md "Now Playing"): rows of a label and
 * a value under the small cover, drawn in the root's draw event. patch/lvinfo.c is the stock side, patch/lvgl/lvnow.c the page. */
#include "lvcore.h"
#include "src/misc/lv_area_private.h" /* lv_area_intersect */
#include "src/misc/lv_text_private.h" /* lv_text_get_next_line */

#define PX NPI_ROW_PX
#define X LYV_X
#define W (LVU_W - 2 * X)
#define PITCH NPI_ROW_PITCH
#define LINES 8 /* of the folder's path */
#define LINE_H NPI_LOC_LH
#define FADE 16

static struct {
    const lvn_model *m;
    unsigned gen, track;
    int drawn; /* the offset last drawn */
    lvu_scroll s;
    char val[LVI_ROWS][160]; /* the values, cut to fit */
    int val_x; /* where the Format value begins */
    int lines;
    unsigned at[LINES + 1]; /* the path's lines */
} inf;

#define I (&inf.m->info)

/* The model's rows cut and broken to fit; the content's height is the scroll's range. */
static void lay_out(void) {
    lv_text_attributes_t t = {0};
    int r, h = I->n * PITCH;
    if (inf.gen == I->gen) return;
    inf.gen = I->gen;
    for (r = 0; r < I->n; ++r) {
        int room = W - lvu_text_w(I->key[r], PX) - NPI_KEY_GAP;
        const char *v = I->alt && I->alt_row == r && lvu_text_w(I->val[r], PX) > room ? I->alt : I->val[r];
        lvu_fit(inf.val[r], sizeof inf.val[r], v, PX, LV_MAX(room, 0));
    }
    inf.val_x = I->n ? X + W - lvu_text_w(inf.val[0], PX) : 0;
    t.max_width = W;
    for (inf.lines = 0; I->place && inf.lines < LINES && I->place[inf.at[inf.lines]]; ++inf.lines)
        inf.at[inf.lines + 1] = inf.at[inf.lines] + lv_text_get_next_line(I->place + inf.at[inf.lines], LV_TEXT_LEN_MAX,
                                                                          lvu_font_of(PX), NULL, &t);
    if (inf.lines) h += NPI_LOC_Y + inf.lines * LINE_H + NPI_FOOT;
    inf.s.view = LYV_H, inf.s.end = LV_MAX(0, h - LYV_H);
    if (inf.track != I->track || (!inf.s.drag && !inf.s.coast && inf.s.off > inf.s.end))
        lvu_scroll_to(&inf.s, inf.track != I->track ? 0 : inf.s.end);
    inf.track = I->track;
}

void inf_reset(const lvn_model *m) {
    lv_memzero(&inf, sizeof inf);
    inf.m = m, inf.gen = ~0u;
}

int inf_step(unsigned dt, int shown) {
    int changed = inf.gen != I->gen;
    if (!shown) {
        lvu_scroll_to(&inf.s, 0); /* the next look begins at its top */
        return 0;
    }
    lay_out();
    lvu_scroll_step(&inf.s, dt);
    changed |= inf.s.off != inf.drawn;
    inf.drawn = inf.s.off;
    return changed;
}

int inf_moving(void) { return inf.s.coast || inf.s.drag; }
int inf_at_top(void) { return inf.s.off <= 0; }

/* A line of text `at` px down the view, `h` high: it fades at the view's ends. */
static void put(lv_layer_t *l, const char *t, int x, int y, int at, int h, unsigned rgb, lv_text_align_t align,
                float a) {
    int mid = at + h / 2, e = LV_CLAMP(0, LV_MIN(mid, LYV_H - mid), FADE);
    int op = (int)(a * (float)(e * 255 / FADE));
    if (op) lvu_put_text(l, t, x, y + LYV_Y + at, W, h, PX, rgb | (unsigned)(255 - op) << 24, align, 1);
}

void inf_draw(lv_layer_t *l, int x, int y, float a) {
    lv_area_t was = l->_clip_area, box = {0, y + LYV_Y, LVU_W - 1, y + LYV_Y + LYV_H - 1};
    const lv_image_dsc_t *g = I->badge == 2 ? lvu_pic_of("np_i_badge_dsd") : lvu_pic_of("np_i_badge_hires");
    int r, at;
    char line[256];
    lay_out();
    if (!lv_area_intersect(&l->_clip_area, &was, &box)) {
        l->_clip_area = was;
        return;
    }
    for (r = 0, at = -inf.s.off; r < I->n + (inf.lines > 0); ++r, at += PITCH) {
        int badge = !r && I->badge && g, bx = inf.val_x - NPI_BADGE_GAP - (g ? (int)g->header.w : 0);
        if (r) lvu_put_fill(l, x + X, y + LYV_Y + at, W, 1, LVU_NP_FG, (int)(a * 30), 0);
        put(l, r < I->n ? I->key[r] : I->place_key, x + X, y, at, PITCH, LVU_NP_SUB, LV_TEXT_ALIGN_LEFT, a);
        if (r < I->n) put(l, inf.val[r], x + X, y, at, PITCH, LVU_NP_FG, LV_TEXT_ALIGN_RIGHT, a);
        if (badge && bx > X + lvu_text_w(I->key[0], PX) + 4)
            lvu_put_image(l, g, x + bx, y + LYV_Y + at + (PITCH - (int)g->header.h) / 2, 256, (int)(a * 255));
    }
    for (r = 0, at += NPI_LOC_Y - PITCH; r < inf.lines; ++r, at += LINE_H) {
        unsigned n = LV_MIN(inf.at[r + 1] - inf.at[r], sizeof line - 1);
        lv_memcpy(line, I->place + inf.at[r], n);
        line[n] = 0;
        put(l, line, x + X, y, at, LINE_H, LVU_NP_FG, LV_TEXT_ALIGN_LEFT, a);
    }
    l->_clip_area = was;
}

void inf_press(int y) { lvu_scroll_press(&inf.s, y); }
void inf_move(int y) { lvu_scroll_move(&inf.s, y); }
void inf_release(void) { lvu_scroll_release(&inf.s); }
void inf_cancel(void) {
    inf.s.down = inf.s.drag = 0;
    lvu_scroll_to(&inf.s, inf.s.off);
}
