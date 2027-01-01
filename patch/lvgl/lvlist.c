/* The lists drawn by LVGL: everything they show and how they move (docs/modules/lvgl.md). The page's own file on
 * the stock side gives the model.
 *
 * The list is one LVGL object, `view`, whose draw event draws the cells in view, so 20000 songs cost what ten do. Every
 * shape is the same layout: a head, then sections, each a heading and lines of `per` cells, `pitch` px apart.
 * The rail and the buttons are LVGL objects, the menus are patch/lvgl/lvmenu.c's; the scrolling is patch/lvgl/lvscroll.c.
 */
#include "lvcore.h"
#include "src/misc/lv_area_private.h" /* lv_area_intersect */

#define KB_BAR_H 48 /* pinned search capsule below navbar */
#define FORM_BAR_H 108 /* pinned 2-row form card below navbar */
#define SEG_H 44 /* 2-tab segmented control block height under LVL_TITLE */
#define SEG_PILL_H 32
#define SEG_X 16
#define SEG_W 288
#define LINK_H 48 /* the row in the head (lvl_model.link), */
#define LINK_GAP 8 /* the room under it */
#define LINK_X 10
#define LINK_W 300
#define LINK_R 14
#define VIEW_Y ((lst.m->head == LVL_ART ? 0 : LVU_NAV_H) + top_bar_h()) /* the view's top on the screen */
#define VIEW_H (LVU_H - VIEW_Y)
#define PRESS_MS 70 /* a pressed row lights up after this, so a drag does not flash */
#define HOLD_MS RM_LONG_MS
#define SHRINK_MS 100 /* a pressed cover of a grid shrinks to SHRINK_PC of its side */
#define SHRINK_PC 96
#define FADE_MS 120 /* a cover decoded over its placeholder comes in this long */
#define FADES 32 /* the most at once; one more ends the oldest */
#define PULL_PX 65 /* the band's own travel past which a release opens Search */
#define PULL_HINT 20 /* the gap from which its word shows */
#define PULL_BACK 0.1f /* px a ms: a release on the way up faster than this asks nothing */
#define SWIPE_SLOP 12 /* px across, and 1.5 times the travel down, before a row follows */
#define SWIPE_PX 96 /* the row's travel past which a release acts */
#define SWIPE_MAX 160
#define SWIPE_BACK_MS 180
#define BEND 14 /* px the rail's letter at the finger moves left, less for its neighbours */
#define RELAX_MS 150
#define BUBBLE_X (SG_RAIL_CX - BEND - 20 - SG_BUBBLE) /* beside the bent letters */
#define TEXTS 64
#define CARDS 8 /* visible episode cards */
#define ARTS 64
#define LINE_ART_X 16 /* LVL_NAMES: the picture, and the name beside one or alone (patch/artists.c AR_*) */
#define LINE_TEXT_X 68
#define LINE_BARE_X 24
#define LINE_H 22 /* the head's grey line */
#define NOTES_PX 16
#define NOTES_GAP 14
#define NOTES_LEAD 4 /* between its lines */
#define NOTES_INLINE 32
/* Episode detail layout constants matching patch/pcdetail.h (LVGL side does not include stock headers). */
#define PD_X 16
#define PD_W 288
#define PD_TOP 12
#define PD_DATE_H 22
#define PD_GAP_DATE 4
#define PD_TITLE_PITCH 26
#define PD_TITLE_LINES 5
#define PD_GAP_TITLE 10
#define PD_SHOW_H 40
#define PD_COVER 32
#define PD_SHOW_TEXT_X 58
#define PD_SHOW_TEXT_W 220
#define PD_SHOW_TEXT_H 22
#define PD_CHEV_X 288
#define PD_GAP_SHOW 14
#define PD_GAP_PILL 18
#define PD_PGAP 10
#define LS_MK_GAP 6
#define SG_MARK_UP 1 /* a row's marks sit this much above the second line's middle */
#define SLIDE_MS 200 /* select mode comes and goes */
#define BAR_H 42 /* the bottom bar's capsule, and a pill's width in it */
#define BAR_W 60
#define BAR_PAD 20 /* beside a word in it */
#define CHECK_X (LVU_W - 16 - SG_MARK) /* a row's mark at its end */
#define SCROLL_EDGE 40 /* a lifted row nearer the top or the bar than this runs the list on */
#define RM_SPRING 0.03f /* row deletion slide-out and gap-close spring, identical to lvque.c SHIFT_W */
#define BEAT_MS 80 /* animated playing-row equalizer bars (~12.5 FPS ambient partial redraw) */

/* What a contact began on, below the items: a pill is HIT_PILL - its number; the heading's word; the head's picture and name; a segment is HIT_SEG - i; the head's row. */
enum { HIT_NONE = -1, HIT_PILL = -2, HIT_ACT = -9, HIT_COVER = -10, HIT_NAME = -11, HIT_SEG = -12, HIT_LINK = -16 };

typedef struct {
    int item; /* + 1, 0 none */
    int star, w; /* the title's width */
    const char *glyph;
    int flags, end; /* LVL_ROW_*; where a row's text ends */
    char title[96], sub[96];
    const unsigned *marks;
    int marks_w, ring;
} text_t;

typedef struct {
    int item; /* + 1, 0 none */
    int flags, pill_w, ring;
    const char *pill_icon;
    char date[64], title[2][96], desc[3][128], pill[48];
} card_t;

typedef struct {
    const char *start;
    int y, len;
} note_line;

typedef struct {
    const char *p;
    int y, gap;
} note_cursor;

static unsigned rm_px[LIST_ART * LIST_ART]; /* a removed row's cover, as it leaves */

static struct {
    const lvl_model *m;
    lv_obj_t *bg, *view, *pblur, *hero, *small, *rail, *bubble, *letter, *none; /* none: the empty list's line */
    int tall; /* a cover head's name takes two lines: all under it is that much lower */
    int under; /* the height of the head's grey line, 0 none */
    int desc_lines; /* LVL_COVER: lines of show description (0..2) */
    char desc_line[2][128];
    int ep_lines, ep_show_y, ep_pill_y; /* LVL_EPISODE: title lines and block tops */
    char ep_title[PD_TITLE_LINES][128];
    int notes; /* and of the text under the items, its gap included */
    const char *note_text;
    note_line *lines, short_lines[NOTES_INLINE];
    int nlines, capacity;
    note_cursor uncached; /* remaining text if the line array could not grow */
    lv_image_dsc_t art[ARTS], pic, ep_pic;
    const lv_image_dsc_t *chev;
    int arts;
    text_t text[TEXTS];
    card_t card[CARDS];
    int measured, card_y[PS_SHOW_MAX + 1]; /* show and preview rows, ending at See All */
    /* the layout */
    int per, pitch, cell_h, colp, margin, gap, content;
    int nsec, hdr, count, head_h; /* the laid-out model, so lvl_changed finds the old top item before lay_out */
    unsigned start[SG_MAX_SEC];
    unsigned char has_hdr[SG_MAX_SEC]; /* section s has a non-empty heading */
    int secy[SG_MAX_SEC + 1];
    lvu_scroll s;
    int first_off; /* where it stands as the page is built */
    int drawn; /* the offset the view was last redrawn for */
    unsigned spin_at; /* last ms drawn while spinning */
    int spin_ring; /* 1 if an indeterminate download ring was drawn */
    int pending;
    lv_area_t spin_box; /* the spinners on pending covers */
    lv_image_dsc_t mark;
    int pressed, row_ask, lit, collapsed, speed; /* pressed: an item or HIT_*; row_ask: its control */
    unsigned then, press_at;
    int entry; /* the rail's entry under the finger, + 1 */
    int rail_pitch, rail_pad; /* shared by drawing and hit testing */
    int pull; /* the contact began with the list at rest at its top, one that has Search */
    lvl_swipe swipes;
    int sw_try, swiping, sw_item, sw_x, sw_x0, sw_y0; /* sw_item: + 1, the row moved sw_x px; sw_x0: the press */
    lvu_edge edge;
    int edge_pop;
    struct {
        int pend, on, item, old_count, old_shape, old_h;
        int ghost_y, old_next_y, has_art, art_side, swiped, gap_at;
        text_t text;
        float ghost_x, ghost_v, gap, gap_v;
    } rm;
    int finger_y, bend; /* on the rail: the finger on the screen, and how far the letters bend, of 256 */
    int bar; /* the scroll bar's opacity */
    int out; /* the item whose cover is on its way to the album page or back, + 1 */
    int zoom_item, zoom; /* the grid's pressed cover, + 1, and how far it has shrunk, of 256 */
    struct {
        int item; /* + 1, 0 none */
        unsigned at; /* when it was ready */
    } ready[FADES];
    const unsigned *blank; /* the placeholder of this shape, once one has been drawn */
    lv_obj_t *navbox, *navhit, *pbar, *toolbar, *selall, *kb_top, *kb_pad, *modal;
    const lvu_nav *nav; /* the navbar as built */
    int nnav, selecting, slide, shape_opa, last_shape; /* slide: select mode; shape_opa: List<->Grid 150 ms crossfade */
    int tool; /* the bar's pill under the finger, + 1 */
    int drag, drop_at, grab, fy, dropped; /* the lifted row (-1 none), its place, the finger in it and on the screen */
    int kb_h, form_hit, modal_down; /* keyboard overlay height; inactive form row pressed (+1); modal Cancel pressed */
    struct {
        int on, want, rolling, local, done, back_ask;
        int still; /* closing with the head scrolled away: its picture stays where the page below has it */
        int x, y, side, w, h;
        const unsigned *under;
        float p, v, behind;
    } morph; /* hero cover morph from the parked page or previous level below */
    lv_area_t beat_box;
    unsigned beat_at, beat_bg;
    int beat_has, beat_phase, beat_side, beat_on;
} lst;

/* The layout. */
static int top_bar_h(void) { return lst.m->kb ? (lst.m->form ? FORM_BAR_H : KB_BAR_H) : 0; }
static int has_seg(void) {
    return (lst.m->head == LVL_TITLE || lst.m->head == LVL_COMPACT) && lst.m->seg[0] && lst.m->seg[1];
}
static int seg_y(void) { return (lst.m->head == LVL_COMPACT ? 6 : SG_TITLE_H) + (lst.under ? lst.under : 0) + 2; }
static int has_link(void) { return lst.m->head == LVL_TITLE && lst.m->link; }
static int link_h(void) { return has_link() ? LINK_H + LINK_GAP : 0; }
static int link_y(void) { return SG_TITLE_H + lst.under + (has_seg() ? SEG_H : 0); }
static int sections(void) { return lst.nsec ? lst.nsec : 1; }
static int sec_first(int s) { return lst.nsec ? (int)lst.start[s] : 0; }
static int sec_end(int s) { return s + 1 < lst.nsec ? (int)lst.start[s + 1] : lst.count; }
static int hdr_h(void) { return lst.nsec ? lst.hdr : 0; }
static int sec_hdr_h(int s) { return lst.nsec && lst.hdr && lst.has_hdr[s] ? lst.hdr : 0; }
static int body_y(int s) { return lst.secy[s] + (sec_hdr_h(s) ? sec_hdr_h(s) : s ? 0 : lst.gap); }
static int in_rows(void) { return lst.m->shape != LVL_GRID; }
static int has_bg(void) { return lst.m->head == LVL_CIRCLE && lst.m->pic && amb_bg_ready(); }
static int has_tint(void) { return lst.m->bg_top || lst.m->bg_bot; }
static int tinted_light(void) { return lvu_host.light && (has_bg() || has_tint() || lst.m->head == LVL_ART); }
static unsigned sub_ink(void) { return tinted_light() ? LVU_NP_SUB : lvu_pal.text2; }
static int morph_active(void) { return lst.morph.on && lst.morph.p < 1.0f; }
static int has_pblur(void) {
    return (has_bg() || (has_tint() && !lst.m->tint_fade) || lst.m->head == LVL_ART) && !lst.m->kb;
}
static void put_tint(lv_layer_t *l, int h, int opa) {
    lv_draw_rect_dsc_t d;
    int ramp = LV_MIN(h, AH_TINT_ROWS);
    lv_area_t a = {0, 0, LVU_W - 1, ramp - 1};
    lv_color_t top = lvu_rgb(lst.m->bg_top), foot = lvu_rgb(lst.m->bg_bot);
    if (opa <= 0) return;
    lv_draw_rect_dsc_init(&d);
    d.bg_opa = (lv_opa_t)opa, d.bg_color = top;
    if (lst.m->bg_top != lst.m->bg_bot) {
        d.bg_grad.dir = LV_GRAD_DIR_VER, d.bg_grad.stops_count = 2;
        d.bg_grad.stops[0].color = top;
        d.bg_grad.stops[1].color = lv_color_mix(foot, top, (uint8_t)(ramp * 255 / AH_TINT_ROWS));
        d.bg_grad.stops[0].opa = d.bg_grad.stops[1].opa = LV_OPA_COVER;
        d.bg_grad.stops[0].frac = 0, d.bg_grad.stops[1].frac = 255;
    }
    lv_draw_rect(l, &d, &a);
    if (h > ramp) lvu_put_fill(l, 0, ramp, LVU_W, h - ramp, lst.m->bg_bot, opa, 0);
}
static void sync_bg(void) {
    if (lst.m->head == LVL_CIRCLE && lst.m->pic)
        amb_bg_give(lst.m->pic, AL_PHOTO_D);
    else
        amb_bg_drop();
    amb_pblur_invalidate();
    if (lst.bg) lv_obj_set_hidden(lst.bg, !has_bg() && !has_tint() && !morph_active()), lv_obj_invalidate(lst.bg);
    if (lst.view) {
        int vy = has_pblur() ? 0 : VIEW_Y;
        lv_obj_set_pos(lst.view, 0, vy);
        lv_obj_set_size(lst.view, LVU_W, LVU_H - vy);
    }
    if (lst.pblur) lv_obj_set_hidden(lst.pblur, !(has_pblur() && lst.s.off > 0 && !morph_active()));
}
static unsigned art_foot(void) {
    return lst.m->art && lst.m->art->ground_foot ? lst.m->art->ground_foot : lst.m->art ? lst.m->art->ground : 0;
}
static void put_art_ground(lv_layer_t *l, int oy, int opa) {
    unsigned top = lst.m->art->ground, bot = art_foot();
    int y1, y2, g1, g2;
    if (opa <= 0) return;
    if (top == bot) {
        lvu_put_fill(l, 0, 0, LVU_W, LVU_H, top, opa, 0);
        return;
    }
    y1 = oy + DP_ART_H;
    y2 = oy + (lst.secy[0] > DP_ART_H ? lst.secy[0] : DP_ART_H + 160);
    if (y1 > 0) lvu_put_fill(l, 0, 0, LVU_W, LV_MIN(y1, LVU_H), top, opa, 0);
    g1 = LV_MAX(y1, 0), g2 = LV_MIN(y2, LVU_H);
    if (g2 > g1) {
        lv_draw_rect_dsc_t d;
        lv_area_t a = {0, g1, LVU_W - 1, g2 - 1};
        int span = y2 - y1;
        lv_color_t ct = lvu_rgb(top), cb = lvu_rgb(bot);
        lv_draw_rect_dsc_init(&d);
        d.bg_opa = (lv_opa_t)opa;
        d.bg_grad.dir = LV_GRAD_DIR_VER, d.bg_grad.stops_count = 2;
        d.bg_grad.stops[0].color = lv_color_mix(cb, ct, (uint8_t)((g1 - y1) * 255 / span));
        d.bg_grad.stops[1].color = lv_color_mix(cb, ct, (uint8_t)((g2 - y1) * 255 / span));
        d.bg_grad.stops[0].opa = d.bg_grad.stops[1].opa = LV_OPA_COVER;
        d.bg_grad.stops[0].frac = 0, d.bg_grad.stops[1].frac = 255;
        lv_draw_rect(l, &d, &a);
    }
    if (y2 < LVU_H) lvu_put_fill(l, 0, LV_MAX(y2, 0), LVU_W, LVU_H - LV_MAX(y2, 0), bot, opa, 0);
}
static void on_bg_draw(lv_event_t *e) {
    lv_layer_t *l = lv_event_get_layer(e);
    if (morph_active()) {
        int bg_opa = (int)(clamp01(lst.morph.p / MORPH_SOLID) * 255);
        int fw = lst.morph.still ? 0 : lst.morph.w ? lst.morph.w : lst.morph.side;
        int fh = lst.morph.h ? lst.morph.h : lst.morph.side;
        lvu_put_under_rect(l, lst.morph.under, lst.morph.x, lst.morph.y, fw, fh);
        if (bg_opa > 0) {
            if (lst.m->head == LVL_ART && lst.m->art)
                put_art_ground(l, -lst.s.off, bg_opa);
            else if (has_bg())
                amb_bg_draw_opa(l, bg_opa);
            else if (has_tint())
                put_tint(l, LVU_H, bg_opa);
            else
                lvu_put_fill(l, 0, 0, LVU_W, LVU_H, lvu_pal.bg, bg_opa, 0);
        }
        return;
    }
    if (has_bg())
        amb_bg_draw(l);
    else if (has_tint())
        put_tint(l, LVU_H, 255);
}
static void on_hero_draw(lv_event_t *e) {
    lv_layer_t *l = lv_event_get_layer(e);
    int tside, tx, ty, side, x, y, opa = 255;
    if (!morph_active() || lst.morph.still) return;
    if (lst.m->head == LVL_ART && lst.m->art && lst.m->art->pic) {
        int sw = lst.morph.w ? lst.morph.w : DM_W;
        int sh = lst.morph.h ? lst.morph.h : DM_H;
        int w = mix_i(sw, DP_W, lst.morph.p), h = mix_i(sh, DP_ART_H, lst.morph.p);
        int r = mix_i(DM_R, 0, lst.morph.p);
        x = mix_i(lst.morph.x, 0, lst.morph.p);
        y = mix_i(lst.morph.y, LV_MIN(-lst.s.off, 0), lst.morph.p);
        if (lst.s.off > 0)
            opa = mix_i(255, 255 - LV_MIN(lst.s.off, DP_ART_H + 10) * 255 / (DP_ART_H + 10), lst.morph.p);
        lvu_image_dsc(&lst.pic, DP_W, DP_ART_H, lst.m->art->pic, 0);
        if (opa > 0 && y + h > 0) lvu_put_rect_r(l, &lst.pic, x, y, w, h, r, opa);
        return;
    }
    if (!lst.m->pic) return;
    tside = lst.m->head == LVL_COVER ? PH_COVER : AL_PHOTO_D;
    tx = (LVU_W - tside) / 2;
    ty = VIEW_Y - lst.s.off + (lst.m->head == LVL_COVER ? PH_COVER_Y : AL_PHOTO_Y);
    if (lst.s.off > 0) opa = 255 - LV_MIN(lst.s.off, tside + 10) * 255 / (tside + 10);
    opa = mix_i(255, opa, lst.morph.p);
    side = mix_i(lst.morph.side, tside, lst.morph.p);
    x = mix_i(lst.morph.x, tx, lst.morph.p);
    y = mix_i(lst.morph.y, ty, lst.morph.p);
    lvu_image_dsc(&lst.pic, tside, tside, lst.m->pic, 1);
    if (opa > 0 && y + side > 0) lvu_put_cover(l, &lst.pic, x, y, side, opa);
    if (!lst.morph.local) lvu_put_morph_bar(l, lst.morph.p);
}
static void put_bg_clip(lv_layer_t *l, int x, int y, int w, int h) {
    lv_area_t was = l->_clip_area, a = {x, y, x + w - 1, y + h - 1};
    if (lv_area_intersect(&l->_clip_area, &was, &a)) {
        if (has_bg())
            amb_bg_draw(l);
        else if (has_tint())
            put_tint(l, LVU_H, 255);
    }
    l->_clip_area = was;
}
unsigned lvl_bar(void) {
    unsigned target = has_bg()                               ? amb_bg_top()
                      : has_tint()                           ? lst.m->bg_top
                      : lst.m->head == LVL_ART && lst.m->art ? lst.m->art->ground
                                                             : 0;
    return morph_active() && lst.morph.p < MORPH_SOLID ? lvu_morph_bar(target, lst.morph.p) : target;
}
const unsigned *lvl_bar_px(void) {
    if (morph_active() && lst.morph.p < MORPH_SOLID) return NULL;
    if (has_pblur() && lst.s.off > 0 && amb_pblur_bar()) return amb_pblur_bar();
    return has_bg() ? amb_bg_bar() : NULL;
}
unsigned lvl_bar_gen(void) {
    if (morph_active() && lst.morph.p < MORPH_SOLID) return 0;
    return has_pblur() && lst.s.off > 0 && amb_pblur_bar() ? amb_pblur_gen() : 0;
}
/* Horizontal shelf sections (shelf_mask), plain row sections in a grid or card list (rows_mask), and each section's geometry. */
static int shelf_sec(int s) { return (lst.m->shelf_mask >> s & 1) != 0; }
static int grid_rows(int s) {
    return (lst.m->shape == LVL_GRID || lst.m->shape == LVL_CARDS) && (lst.m->rows_mask >> s & 1) != 0;
}
static int card_sec(int s) { return lst.m->shape == LVL_CARDS && !grid_rows(s) && !shelf_sec(s); }
static int per_of(int s) { return shelf_sec(s) ? PP_SHELF_MAX : grid_rows(s) ? 1 : lst.per; }
static int cell_of(int s) {
    return shelf_sec(s)                                  ? PP_SHELF_PITCH_Y
           : (lst.m->shape == LVL_CARDS && grid_rows(s)) ? PS_MORE_H
           : grid_rows(s)                                ? LIST_ROW_H
                                                         : lst.cell_h;
}
static int pitch_of(int s) {
    return shelf_sec(s)                                  ? PP_SHELF_PITCH_Y
           : (lst.m->shape == LVL_CARDS && grid_rows(s)) ? PS_MORE_H
           : grid_rows(s)                                ? LIST_ROW_H
                                                         : lst.pitch;
}
/* A page that opens with its title in the navbar: how far it stands scrolled then, also while its list is short or
 * still empty. Its pills keep FOLD_GAP from the navbar there. */
#define FOLD_GAP 10
static int folded(void) { return lst.m->folded ? SG_TITLE_H : 0; }
static int fold_gap(void) { return folded() ? FOLD_GAP : 0; }
static unsigned line_px(void) { return lst.m->line_px ? (unsigned)lst.m->line_px : 15; } /* of the head's grey line */

/* The pills' y in the content, and where the head ends. */
static int pill_y(void) {
    int h = lst.m->head;
    if (h == LVL_COMPACT) return 8 + (lst.under ? lst.under : 0);
    if (h == LVL_ART) return DP_BTN_Y + (DP_BTN_H - SG_PILL_H) / 2;
    if (h == LVL_EPISODE) return lst.ep_pill_y;
    return h == LVL_COVER    ? PH_PILL_Y + lst.tall + (lst.desc_lines ? 0 : lst.under)
           : h == LVL_CIRCLE ? AL_HEAD_PILL_Y
           : h == LVL_NAME   ? AL_HEAD_PILL_Y - PH_SHIFT
                             : SG_PILL_Y + fold_gap() + lst.under + (has_seg() ? SEG_H : 0) + link_h();
}
static int ep_top(void) { return lst.m->ep_cover ? PH_COVER_Y + PH_COVER : 0; } /* what the cover moves down */
static int head_end(void) {
    int h = lst.m->head;
    if (h == LVL_COMPACT) {
        int y = lst.under ? 6 + lst.under : 0;
        if (lst.m->pill[0]) y = pill_y() + SG_PILL_H + 8;
        if (has_seg()) y = seg_y() + SEG_H;
        return y;
    }
    if (h == LVL_ART) return DP_ROWS_Y;
    if (h == LVL_EPISODE) return lst.ep_pill_y + (lst.m->pill[0] ? SG_PILL_H + PD_GAP_PILL : 0);
    if (h == LVL_COVER) {
        int base = (lst.m->pill[0] ? PH_TOP : PH_TOP - PH_EDIT_UP) + lst.tall;
        if (lst.desc_lines)
            return base + PS_DESC_GAP + lst.desc_lines * PS_DESC_PITCH + (lst.under ? PS_META_GAP + PS_META_PITCH : 0) +
                   6;
        return base + lst.under;
    }
    if (h == LVL_CIRCLE || h == LVL_NAME)
        return (h == LVL_NAME ? AL_HEAD_END - PH_SHIFT : AL_HEAD_END) - (lst.m->pill[0] ? 0 : SG_PILL_H + AL_PILL_GAP) -
               (!in_rows() && lst.m->cols == 2 ? GRID_ROW_GAP - LIST_ART_Y : 0);
    return (lst.m->pill[0]     ? SG_TOP + fold_gap()
            : lst.m->plain_top ? lst.m->plain_top
                               : SG_TITLE_H) +
           lst.under + (has_seg() ? SEG_H : 0) + link_h();
}
static int collapse_at(void) {
    int h = lst.m->head;
    if (h == LVL_COMPACT) return 0;
    if (h == LVL_ART) return 0x7fffffff; /* (no navbar to take the title) */
    if (h == LVL_EPISODE) return LV_MAX(lst.ep_show_y - 12, 1);
    return h == LVL_COVER    ? PH_COLLAPSE + lst.tall
           : h == LVL_CIRCLE ? AL_HEAD_COLLAPSE
           : h == LVL_NAME   ? AL_HEAD_COLLAPSE - PH_SHIFT
                             : SG_COLLAPSE;
}

static int notes_x(void) { return lst.m->head == LVL_EPISODE ? PD_X : SG_HDR_X; }

static int next_note(note_cursor *c, note_line *row, int height) {
    char line[256];
    int n;
    while (*c->p == ' ' || *c->p == '\n') {
        if (*c->p == '\n' && c->y) c->gap = PD_PGAP;
        ++c->p;
    }
    if (!*c->p) return 0;
    row->start = c->p;
    row->y = c->y + c->gap;
    n = lvu_break(line, sizeof line, c->p, NOTES_PX, LVU_W - 2 * notes_x());
    row->len = (int)lv_strlen(line);
    c->y = row->y + height;
    c->gap = n && c->p[n - 1] == '\n' ? PD_PGAP : NOTES_LEAD;
    c->p = n ? c->p + n : "";
    return 1;
}

static void drop_notes(void) {
    if (lst.lines && lst.lines != lst.short_lines) lvu_host.release(lst.lines);
    lst.lines = NULL;
}

static int layout_notes(const char *text) {
    note_cursor c = {text, 0, 0};
    note_line row;
    int height = lvu_font_of(NOTES_PX)->line_height;
    lst.uncached.p = NULL;
    lst.nlines = 0;
    while (next_note(&c, &row, height)) {
        if (lst.nlines == lst.capacity) {
            note_line *lines = lvu_host.alloc(2 * lst.capacity * sizeof *lines);
            if (!lines) {
                /* Keep the full scroll range even if the tail must be wrapped on demand. */
                lst.uncached = (note_cursor){row.start, row.y, 0};
                while (next_note(&c, &row, height)) {
                }
                break;
            }
            lv_memcpy(lines, lst.lines, lst.nlines * sizeof *lines);
            drop_notes();
            lst.lines = lines;
            lst.capacity *= 2;
        }
        lst.lines[lst.nlines++] = row;
    }
    return c.y;
}

static const card_t *card_of(int a);

static int card_height(int a) { return a < lst.measured ? lst.card_y[a + 1] - lst.card_y[a] : lst.cell_h; }

static int card_pill_y(int a) { return card_height(a) - (PS_CELL_H - PS_PILL_Y); }

static void lay_out(void) {
    const lvl_model *m = lst.m;
    char one[128], two[128];
    int s, y, space = m->cols == 2 ? GRID_GAP : m->cols == 3 ? GRID_WALL_GAP3 : GRID_WALL_GAP4;
    lst.tall = m->head == LVL_COVER && lvu_wrap2(one, two, sizeof one, m->title, 22, PH_NAME_W) ? AH_TITLE_LH : 0;
    lst.desc_lines = 0;
    if (m->head == LVL_COVER && m->desc && *m->desc)
        lst.desc_lines =
            1 + lvu_wrap2(lst.desc_line[0], lst.desc_line[1], sizeof lst.desc_line[0], m->desc, 15, PS_DESC_W);
    lst.ep_lines = 0, lst.ep_show_y = lst.ep_pill_y = 0;
    if (m->head == LVL_EPISODE) {
        const char *title = m->title;
        while (*title == ' ') ++title;
        for (;;) {
            int n, r = lst.ep_lines++;
            if (r == PD_TITLE_LINES - 2) {
                lst.ep_lines +=
                    lvu_wrap2(lst.ep_title[r], lst.ep_title[r + 1], sizeof lst.ep_title[0], title, 22, PD_W);
                break;
            }
            n = lvu_break(lst.ep_title[r], sizeof lst.ep_title[0], title, 22, PD_W);
            if (!n) break;
            title += n;
        }
        lst.ep_show_y = ep_top() + PD_TOP + PD_DATE_H + PD_GAP_DATE + lst.ep_lines * PD_TITLE_PITCH + PD_GAP_TITLE;
        lst.ep_pill_y = lst.ep_show_y + PD_SHOW_H + PD_GAP_SHOW;
    }
    lst.under = 0;
    if (m->line && *m->line && m->head != LVL_EPISODE) {
        lv_point_t p;
        lv_text_get_size(&p, m->line, lvu_font_of(line_px()), 0, 0, SG_TITLE_W, LV_TEXT_FLAG_NONE);
        lst.under = m->head == LVL_COVER ? LINE_H : m->line_px ? p.y + 12 : LINE_H;
    }
    lst.nsec = m->nsec < SG_MAX_SEC ? m->nsec : SG_MAX_SEC;
    lst.hdr = m->hdr, lst.count = m->count, lst.head_h = head_end();
    if (lst.nsec && m->start) lv_memcpy(lst.start, m->start, (size_t)lst.nsec * sizeof *lst.start);
    lv_memzero(lst.has_hdr, sizeof lst.has_hdr);
    for (s = 0; s < lst.nsec; ++s) {
        char ht[32] = "";
        if (m->heading && lst.hdr) m->heading(s, ht);
        lst.has_hdr[s] = ht[0] != 0;
    }
    y = lst.head_h;
    lst.per = 1, lst.margin = 0, lst.colp = LVU_W, lst.gap = 0;
    lst.cell_h = m->shape == LVL_NAMES   ? LVL_LINE_H
                 : m->shape == LVL_CARDS ? (m->tail == LVL_BARE ? PS_PCELL_H : PS_CELL_H)
                                         : LIST_ROW_H;
    if (!in_rows()) {
        lst.per = m->cols, lst.colp = m->side + space;
        lst.margin = (LVU_W - m->cols * m->side - (m->cols - 1) * space) / 2;
        lst.cell_h = m->cols == 2 ? m->side + GRID_TITLE_GAP + GRID_TITLE_H + GRID_SUB_H : m->side;
        lst.gap = m->cols == 2 ? GRID_ROW_GAP : space;
    }
    lst.pitch = lst.cell_h + lst.gap;
    lst.measured = 0;
    lv_memzero(lst.card, sizeof lst.card);
    for (s = 0; s < sections(); ++s) {
        int cnt = sec_end(s) - sec_first(s);
        int lines = cnt > 0 ? (cnt + per_of(s) - 1) / per_of(s) : 0;
        if (s && m->sec_gap) y += m->sec_gap;
        lst.secy[s] = y;
        y = body_y(s);
        if (!s && card_sec(s) && m->head == LVL_COVER && cnt > 0 && cnt <= PS_SHOW_MAX) {
            /* Only the bounded show list. All Episodes keeps a fixed pitch for large archives. */
            lst.measured = cnt;
            lst.card_y[0] = y;
            for (int a = 0; a < cnt; ++a) {
                const card_t *c = card_of(a);
                int unused = c->title[1][0] ? 2 : 3;
                for (int i = 0; i < 3 && c->desc[i][0]; ++i) --unused;
                y += lst.cell_h - unused * PS_CDESC_PITCH;
                lst.card_y[a + 1] = y;
            }
        } else
            y += lines * pitch_of(s);
    }
    lst.secy[s] = y;
    lst.notes = 0;
    lst.note_text = m->notes;
    if (m->notes && *m->notes) {
        int nh = layout_notes(m->notes);
        if (nh) y += lst.notes = nh + (m->head == LVL_EPISODE ? 0 : NOTES_GAP);
    }
    if (m->count && *m->foot) y += SG_FOOT_H;
    if (m->count || lst.notes) y += m->air;
    if (m->select || m->bar_word[0]) y += SG_BAR_H;
    lst.content = y;
    lst.s.view = VIEW_H, lst.s.end = LV_MAX(y + (m->kb ? lvkb_bar_h() : 0) - VIEW_H, folded());
    lv_memzero(lst.text, sizeof lst.text);
    lst.zoom_item = lst.zoom = lst.bend = 0;
    lv_memzero(lst.ready, sizeof lst.ready);
    lst.blank = NULL; /* (another shape has another) */
}

static int sec_of(int a) {
    int s = sections() - 1;
    while (s && a < sec_first(s)) --s;
    return s;
}

static int row_item(int a) {
    int s = sec_of(a);
    return !shelf_sec(s) && (in_rows() || grid_rows(s));
}

static void cell(int a, int *x, int *y) {
    int s = sec_of(a), i = a - sec_first(s);
    if (shelf_sec(s)) {
        *x = PP_SHELF_X + i % PP_SHELF_MAX * PP_SHELF_PITCH;
        *y = body_y(s) + i / PP_SHELF_MAX * pitch_of(s);
        return;
    }
    *x = grid_rows(s) ? 0 : lst.margin + i % lst.per * lst.colp;
    *y = a < lst.measured ? lst.card_y[a] : body_y(s) + i / per_of(s) * pitch_of(s);
}

/* The first item of the line at content y, or below it. */
static int line_at(int y) {
    int s = sections() - 1, r, a;
    if (!lst.count) return 0;
    while (s && y < lst.secy[s]) --s;
    if (!s && lst.measured) {
        for (a = 0; a + 1 < lst.measured && y >= lst.card_y[a + 1]; ++a) {
        }
        return a;
    }
    r = (y - body_y(s)) / pitch_of(s);
    a = sec_first(s) + (r < 0 ? 0 : r) * per_of(s);
    if (a >= sec_end(s)) a = s + 1 < sections() ? sec_first(s + 1) : lst.count - 1;
    return LV_MIN(a, lst.count - 1);
}

/* The heading that stays at the top: its section (-1 none) and its y in the view, pushed up by the next one. */
static int pinned(int *y) {
    int s = sections() - 1;
    if (!hdr_h() || lst.m->rows_mask || lst.m->shelf_mask || lst.m->nopin || lst.m->sec_gap || lst.s.off < lst.secy[0])
        return -1;
    while (s && lst.s.off < lst.secy[s]) --s;
    if (!lst.has_hdr[s]) return -1;
    *y = s + 1 < sections() ? LV_MIN(0, lst.secy[s + 1] - lst.s.off - hdr_h()) : 0;
    return s;
}

/* Where the pills are across the screen: the head's of a cover are the album page's disc and pill, by their touch boxes. */
static void pill_at(int i, int *x, int *w) {
    if (lst.m->head == LVL_ART)
        *x = i == 2 ? DP_ADD_X : i ? DP_SHUF_X : DP_PLAY_X, *w = i == 2 ? DP_ADD_W : i ? DP_SHUF_W : DP_PLAY_W;
    else if (lst.m->pill_icon) {
        const char *word = lst.m->pill[i];
        int has_g = *lst.m->pill_icon != 0 || (!i && lst.m->pill_ring != 0),
            gw = has_g ? SG_PILL_GLYPH + SG_PILL_GAP : 0;
        int maxw = LVU_W - 2 * SG_HDR_X, minw = lst.m->head == LVL_EPISODE ? 120 : 160;
        int tw = word ? lvu_text_w(word, 18) : 0;
        if (tw > maxw - PS_LATEST_PADL - gw - PS_LATEST_PADR) tw = word ? lvu_text_w(word, SG_PILL_PX_SMALL) : 0;
        *w = LV_CLAMP(minw, PS_LATEST_PADL + gw + tw + PS_LATEST_PADR, maxw);
        *x = lst.m->head == LVL_EPISODE ? PD_X : (LVU_W - *w) / 2;
    } else if (lst.m->head == LVL_COVER)
        *x = i ? AH_SHUF_X : lst.m->pill[1] ? AH_PLAY_X : (LVU_W - AH_PLAY_W) / 2, *w = i ? AH_SHUF_W : AH_PLAY_W;
    else if (lst.m->wide)
        *x = i ? AL_SHUFFLE_X : AL_PLAY_X, *w = i ? AL_SHUFFLE_W : AL_PLAY_W;
    else
        *x = i ? SG_PILL_X1 : SG_PILL_X0, *w = SG_PILL_W;
}

/* The head's picture or name, where they can be changed, or LVL_EPISODE's show row. */
static int head_hit(int x, int y) {
    y += lst.s.off;
    if (lst.m->head == LVL_EPISODE) return y >= lst.ep_show_y && y < lst.ep_show_y + PD_SHOW_H ? HIT_COVER : HIT_NONE;
    if (!lst.m->edit) return HIT_NONE;
    if (x >= PH_COVER_X && x < PH_COVER_X + PH_COVER && y >= PH_COVER_Y && y < PH_COVER_Y + PH_COVER) return HIT_COVER;
    return y >= PH_NAME_Y - 4 && y < PH_NAME_Y + lst.tall + PH_NAME_H + 4 ? HIT_NAME : HIT_NONE;
}

static int pill_hit(int x, int y) {
    int i, px, w, py;
    if (lst.m->select) return head_hit(x, y); /* (the pills are dead) */
    if (has_seg()) {
        int sy = y + lst.s.off - seg_y();
        if (sy >= -4 && sy < SEG_PILL_H + 4 && x >= SEG_X && x < SEG_X + SEG_W)
            return HIT_SEG - (x >= SEG_X + SEG_W / 2 ? 1 : 0);
    }
    if (has_link()) {
        int ly = y + lst.s.off - link_y();
        if (ly >= 0 && ly < LINK_H && x >= LINK_X && x < LINK_X + LINK_W) return HIT_LINK;
    }
    py = y + lst.s.off - pill_y();
    if (py >= 0 && py < SG_PILL_H) {
        for (i = 0; lst.m->head == LVL_ART ? i < 3 : i < 2 && lst.m->pill[i]; ++i) {
            pill_at(i, &px, &w);
            if (x >= px && x < px + w) return HIT_PILL - i;
        }
    }
    return head_hit(x, y);
}

/* The heading's word: the first section's, where it stands or pinned. */
static int act_hit(int x, int y) {
    int py;
    if (!lst.m->act || !hdr_h() || x < LVU_W - SG_HDR_X - lvu_text_w(lst.m->act, 18) - 12) return 0;
    if (pinned(&py) == 0) return y >= py && y < py + hdr_h();
    y += lst.s.off - lst.secy[0];
    return y >= 0 && y < hdr_h();
}

/* What is under a point of the view: an item, HIT_PILL - i, HIT_ACT, HIT_NONE. */
static int item_at(int x, int y) {
    int a, s, cx, cy, py;
    if (lst.m->count && act_hit(x, y)) return HIT_ACT;
    if (lst.m->count && pinned(&py) >= 0 && y < py + hdr_h()) return HIT_NONE;
    if (y + lst.s.off < head_end()) return pill_hit(x, y);
    if (!lst.m->count) return HIT_NONE;
    y += lst.s.off;
    a = line_at(y);
    s = sec_of(a);
    cell(a, &cx, &cy);
    if (y < cy || y >= cy + (card_sec(s) ? card_height(a) : cell_of(s))) return HIT_NONE;
    if (shelf_sec(s)) {
        if (x < PP_SHELF_X) return HIT_NONE;
        cx = (x - PP_SHELF_X) / PP_SHELF_PITCH;
        if (cx >= PP_SHELF_MAX || (x - PP_SHELF_X) % PP_SHELF_PITCH >= PP_SHELF_W || a + cx >= sec_end(s))
            return HIT_NONE;
        return a + cx;
    }
    if (row_item(a)) return a;
    if (x < lst.margin) return HIT_NONE;
    cx = (x - lst.margin) / lst.colp;
    if (cx >= lst.per || (x - lst.margin) % lst.colp >= lst.m->side || a + cx >= sec_end(s)) return HIT_NONE;
    return a + cx;
}

static void window_at(int off, int *first, int *last) {
    *first = line_at(off);
    int a = line_at(off + VIEW_H - 1);
    *last = LV_MIN(a + per_of(sec_of(a)) - 1, lst.m->count - 1);
}

int lvl_window(int *first, int *last) {
    window_at(lst.s.off, first, last);
    return lst.speed;
}

int lvl_landing(int *first, int *last) {
    if (!lst.s.coast) return 0;
    window_at(lvu_scroll_landing(&lst.s), first, last);
    return 1;
}

int lvl_off(void) { return LV_CLAMP(0, lst.s.off, lst.s.end); }

/* Drawing. (oy: the screen y of content y 0) */
static int rail_w(void) { return lst.m->nrail ? SG_RAIL_INSET : 0; } /* the rows give up this much */

/* The left edge of a row's "...", and where a row's text begins and ends. */
static int dots_x(void) {
    return (lst.m->nrail ? RM_MORE_RIGHT_RAIL : RM_MORE_RIGHT) - RM_MORE_W + (RM_MORE_W - RM_DOTS_PX) / 2;
}
static int text_x(void) {
    return lst.m->text_x               ? lst.m->text_x
           : lst.m->shape != LVL_NAMES ? LIST_TEXT_X
           : lst.m->side               ? LINE_TEXT_X
                                       : LINE_BARE_X;
}
static int art_x(void) { return lst.m->art_x ? lst.m->art_x : LINE_ART_X; }
static int sel_dx(void) { return SG_SEL_COL * lst.slide / 256; } /* how far the rows have moved for the marks */
static int text_end(void) {
    return lst.m->select == 2           ? SG_HANDLE_X
           : lst.m->text_end            ? lst.m->text_end
           : lst.m->select              ? LIST_TEXT_X + LIST_TEXT_W - rail_w()
           : lst.m->tail == LVL_MENU    ? dots_x() + RM_INK_X - RM_INK_GAP
           : lst.m->tail == LVL_CHEVRON ? LIST_TEXT_X + LIST_TEXT_W_CHEV - rail_w()
                                        : LIST_TEXT_X + LIST_TEXT_W - rail_w();
}

static int left_check_row(int flags, const char *glyph) {
    return (flags & LVL_ROW_CHECK) && lst.m->shape == LVL_NAMES && !lst.m->side && !glyph;
}

static unsigned row_px(void) { return lst.m->shape == LVL_NAMES && !lst.m->side && lst.m->text_x >= 56 ? 21 : 20; }

static const text_t *text_of(int a) {
    text_t *t = &lst.text[a % TEXTS];
    lvl_item it = {.title = "", .sub = ""};
    int s = sec_of(a), shelf = shelf_sec(s), row = row_item(a), w, px = shelf ? 14 : row ? (int)row_px() : 18;
    int both = LVL_ROW_CHEVRON | LVL_ROW_WAVE, lc;
    if (t->item == a + 1) return t;
    lst.m->item(a, &it);
    t->item = a + 1, t->star = it.star, t->glyph = it.glyph, t->flags = it.flags;
    lc = left_check_row(it.flags, it.glyph);
    t->end = text_end() - ((it.flags & both) == both ? 8 : 0); /* (the wave sits before the chevron) */
    if (lst.m->tail == LVL_MENU && !lst.m->text_end && (it.flags & LVL_ROW_NODOTS))
        t->end = LIST_TEXT_X + LIST_TEXT_W - rail_w(); /* (no "..." to stop short of) */
    if ((it.flags & LVL_ROW_WAVE) && !lst.m->select) {
        if (lst.m->tail == LVL_MENU && !(it.flags & LVL_ROW_NODOTS))
            t->end -= AB_WAVE + 8; /* animated bars sit right of text, left of "..." */
        else if (lst.m->head == LVL_ART ||
                 ((lst.m->tail == LVL_BARE || (lst.m->tail == LVL_MENU && (it.flags & LVL_ROW_NODOTS))) &&
                  !lst.m->text_end))
            t->end -= 26; /* animated bars sit cleanly at the row's right margin */
    }
    if ((it.flags & LVL_ROW_CHECK) && !lc) t->end = CHECK_X - 10;
    if (lc && (it.flags & LVL_ROW_CHEVRON)) t->end = LIST_CHEV_X - RM_INK_GAP - rail_w();
    if (it.flags & (LVL_ROW_PLUS | LVL_ROW_ADDED)) t->end = dots_x() + RM_INK_X - RM_INK_GAP;
    if (it.flags & LVL_ROW_PLAIN) t->end = LVU_W - SG_HDR_X;
    w = shelf ? PP_SHELF_W
        : row ? t->end - (it.flags & LVL_ROW_PLAIN ? SG_HDR_X : text_x()) - (lst.m->select ? SG_SEL_COL : 0)
              : lst.m->side;
    t->marks = it.marks, t->marks_w = it.marks ? it.marks_w : 0, t->ring = it.ring;
    lvu_fit(t->title, sizeof t->title, it.title, (unsigned)px,
            w - (it.star ? FS_STAR_ROOM : 0) -
                (!shelf && lst.m->shape == LVL_NAMES && t->marks_w ? t->marks_w + LS_MK_GAP : 0));
    lvu_fit(t->sub, sizeof t->sub, it.sub,
            shelf ? 13
            : row ? 18
                  : 15,
            w - (t->marks_w ? t->marks_w + LS_MK_GAP : 0) - (t->ring ? 16 + LS_MK_GAP : 0) -
                (it.flags & LVL_ROW_CHECKED ? PS_BADGE_CHECK_W : 0));
    t->w = it.star ? lvu_text_w(t->title, (unsigned)px) : 0;
    return t;
}

static const card_t *card_of(int a) {
    card_t *c = &lst.card[a % CARDS];
    lvl_item it = {.title = "", .sub = ""};
    int dx = 0, cw = PS_CELL_W - (lst.m->select ? SG_SEL_COL : 0);
    if (c->item == a + 1) return c;
    lst.m->item(a, &it);
    c->item = a + 1, c->flags = it.flags, c->pill_icon = it.pill_icon, c->ring = it.ring;
    if (it.flags & LVL_ROW_CHECKED) dx += PS_BADGE_CHECK_W;
    if (it.flags & LVL_ROW_LOCAL) dx += PS_BADGE_DISC_W;
    lvu_fit(c->date, sizeof c->date, it.sub ? it.sub : "", 14, cw - dx);
    c->title[0][0] = c->title[1][0] = 0;
    lvu_wrap2(c->title[0], c->title[1], sizeof c->title[0], it.title ? it.title : "", 18, cw);
    c->desc[0][0] = c->desc[1][0] = c->desc[2][0] = 0;
    if (it.desc) { /* a one-line title leaves its second line's room to the description: a third line */
        int n = 0, cut, last = c->title[1][0] ? 1 : 2;
        const char *t = it.desc;
        while (n < last && (cut = lvu_break(c->desc[n], sizeof c->desc[0], t, 15, cw)) != 0) t += cut, ++n;
        if (n == last) lvu_fit(c->desc[n], sizeof c->desc[0], t, 15, cw);
    }
    c->pill[0] = 0, c->pill_w = 0;
    if (it.pill && *it.pill) {
        int tw;
        lvu_fit(c->pill, sizeof c->pill, it.pill, 14, cw - 72);
        tw = lvu_text_w(c->pill, 14);
        c->pill_w = PS_PILL_PADL + (it.pill_icon || it.ring || (it.flags & LVL_ROW_WAVE) ? PA_G_PX + PS_PILL_GAP : 0) +
                    tw + PS_PILL_PADR;
    }
    return c;
}

/* Crisp circular download progress ring (ring: -1 queued/indeterminate, 1..101 for 0..100%). */
static void put_ring(lv_layer_t *l, int cx, int cy, int r, int ring, unsigned fg, int opa) {
    lv_draw_arc_dsc_t d;
    int start, end;
    lv_draw_arc_dsc_init(&d);
    d.center.x = cx, d.center.y = cy, d.radius = (uint16_t)r, d.width = 2;
    d.color = lvu_rgb(fg), d.opa = (lv_opa_t)(opa / 4), d.start_angle = 0, d.end_angle = 360;
    lv_draw_arc(l, &d);
    if (ring < 0) {
        lst.spin_ring = 1;
        start = (int)((lvu_host.now_ms() % 1000u) * 360u / 1000u), end = (start + 100) % 360;
    } else {
        int pct = LV_CLAMP(0, ring - 1, 100);
        start = 270, end = 270 + LV_MAX(pct * 360 / 100, 14);
    }
    d.opa = (lv_opa_t)opa, d.rounded = 1, d.start_angle = (lv_value_precise_t)start,
    d.end_angle = (lv_value_precise_t)end;
    lv_draw_arc(l, &d);
    if (ring >= 1) lvu_put_fill(l, cx - 2, cy - 2, 4, 4, fg, opa, 1);
}

/* The digits of a 14 px date sit above the centre of the line box. */
static int date_mid(int y, int h) { return y + h / 2 - 2; }

/* Draws the played checkmark badge (14 px) and/or local dot badge; returns x advanced past them. */
static int put_badges(lv_layer_t *l, int flags, int x, int mid_y) {
    const lv_image_dsc_t *g;
    if ((flags & LVL_ROW_CHECKED) && (g = lvu_pic_of("pc_ic_check")) != NULL) {
        int sc = g->header.w ? 14 * 256 / (int)g->header.w : 256;
        lvu_put_image(l, g, x, mid_y - 7, sc, 180);
        x += PS_BADGE_CHECK_W;
    }
    if (flags & LVL_ROW_LOCAL) {
        /* 13 px crisp downloaded disc with pixel-snapped downward arrow (high contrast in both Light & Dark). */
        int cx = x + 6;
        unsigned fg = lvu_host.light ? 0xFFFFFFu : lvu_pal.bg;
        lvu_put_fill(l, x, mid_y - 6, 13, 13, lvu_host.light ? 0x5A5A60u : lvu_pal.text2, lvu_host.light ? 245 : 215,
                     7);
        lvu_put_fill(l, cx, mid_y - 3, 1, 4, fg, 255, 0);
        lvu_put_fill(l, cx - 2, mid_y, 5, 1, fg, 255, 0);
        lvu_put_fill(l, cx - 1, mid_y + 1, 3, 1, fg, 255, 0);
        lvu_put_fill(l, cx, mid_y + 2, 1, 1, fg, 255, 0);
        x += PS_BADGE_DISC_W;
    }
    return x;
}

/* A theme image centred on (cx, cy). */
static void put_at(lv_layer_t *l, const char *name, int cx, int cy, int opa) {
    const lv_image_dsc_t *g = lvu_pic_of(name);
    if (g) lvu_put_image(l, g, cx - (int)g->header.w / 2, cy - (int)g->header.h / 2, 256, opa);
}

static void put_mark(lv_layer_t *l, int state, int x, int y, int opa) {
    put_at(l, state == 2 ? "@partial" : state ? "@selected" : "@unselect", x + SG_MARK / 2, y + SG_MARK / 2, opa);
}

/* An episode card (LVL_CARDS). */
static void put_card(lv_layer_t *l, int a, int y) {
    const card_t *c = card_of(a);
    const lv_image_dsc_t *g;
    int dark_tint = (has_bg() || has_tint()) && !lvu_host.light, lt = tinted_light();
    unsigned sub = sub_ink();
    int sdx = sel_dx(), mark = lst.slide && lst.m->mark ? lst.m->mark(a) : -1;
    int cx = PS_CELL_X + sdx, cw = PS_CELL_W - sdx, ch = card_height(a);
    int dx, py = y + card_pill_y(a), lit = lst.lit && lst.pressed == a;
    int lit_body = lit && lst.row_ask != LVL_ITEM_PILL && lst.row_ask != LVL_DOTS;
    int lit_pill = lit && lst.row_ask == LVL_ITEM_PILL;
    if (lit_body)
        lvu_put_fill(l, 0, y, LVU_W, ch - 1,
                     dark_tint ? 0xFFFFFF
                     : lt      ? 0x000000
                               : lvu_pal.press,
                     dark_tint ? DP_PRESS >> 24
                     : lt      ? 22
                               : 255,
                     0);
    if (mark >= 0 && lst.m->select) {
        if (mark) lvu_put_fill(l, 0, y, LVU_W, ch - 1, lvu_pal.text, LIST_SEL_FILL >> 24, 0);
        put_mark(l, mark, SG_MARK_X - SG_SEL_COL + sdx, y + (ch - SG_MARK) / 2, 255);
    }
    dx = put_badges(l, c->flags, cx, date_mid(y + PS_DATE_Y, PS_DATE_H));
    lvu_put_text(l, c->date, dx, y + PS_DATE_Y, cx + cw - dx, PS_DATE_H, 14, sub, LV_TEXT_ALIGN_LEFT, 1);
    lvu_put_text(l, c->title[0], cx, y + PS_TITLE_Y, cw, PS_TITLE_PITCH, 18,
                 c->flags & LVL_ROW_DIM ? sub : lvu_pal.text, LV_TEXT_ALIGN_LEFT, 1);
    if (c->title[1][0])
        lvu_put_text(l, c->title[1], cx, y + PS_TITLE_Y + PS_TITLE_PITCH, cw, PS_TITLE_PITCH, 18,
                     c->flags & LVL_ROW_DIM ? sub : lvu_pal.text, LV_TEXT_ALIGN_LEFT, 1);
    for (int i = 0, dy = y + PS_CDESC_Y - (c->title[1][0] ? 0 : PS_TITLE_PITCH); i < 3; ++i, dy += PS_CDESC_PITCH)
        lvu_put_text(l, c->desc[i], cx, dy, cw, PS_CDESC_PITCH, 15, sub, LV_TEXT_ALIGN_LEFT, 1);
    if (!lst.m->select && c->pill_w) {
        int filled = (c->flags & LVL_ROW_PILL_LIGHT) != 0;
        lv_draw_rect_dsc_t d;
        lv_area_t pa = {cx, py, cx + c->pill_w - 1, py + PS_PILL_H - 1};
        int gx = cx + PS_PILL_PADL;
        lv_draw_rect_dsc_init(&d);
        d.radius = PS_PILL_H / 2;
        if (filled) {
            /* Light mode uses Apple's vibrant translucent dark fill so downloaded pills stay crisp on pale pastel or
             * white surfaces instead of disappearing into the background. */
            d.bg_color = lvu_rgb(lvu_host.light ? 0x000000
                                 : dark_tint    ? 0xFFFFFF
                                                : (lit_pill ? lvu_pal.pill_down : lvu_pal.surface));
            d.bg_opa = (lv_opa_t)(lvu_host.light ? (lit_pill ? 52 : 28)
                                  : dark_tint    ? (lit_pill ? 92 : PA_FILL_A)
                                                 : 255);
        } else {
            d.bg_color = lvu_rgb(dark_tint ? 0xFFFFFF : lt ? 0x000000 : lvu_pal.pill_down);
            d.bg_opa = (lv_opa_t)(lit_pill ? (dark_tint ? 56 : lt ? 28 : 180) : 0);
            d.border_color = lvu_rgb(dark_tint ? 0xFFFFFF : lt ? 0x000000 : lvu_pal.text3);
            d.border_width = 1;
            d.border_opa = (lv_opa_t)(dark_tint ? PA_RING_A : lt ? 72 : 150);
        }
        lv_draw_rect(l, &d, &pa);
        if (c->flags & LVL_ROW_WAVE) {
            int playing = lvu_host.playing && lvu_host.playing();
            int bx = gx + 1, by = py + (PS_PILL_H - 14) / 2;
            lvu_put_bars(l, bx, by, 14, playing ? lst.beat_phase : -1, 255);
            if (!morph_active() && by >= VIEW_Y && by + 14 <= LVU_H) {
                lst.beat_has = 2, lst.beat_side = 14, lst.beat_on = playing;
                lst.beat_box.x1 = bx, lst.beat_box.y1 = by, lst.beat_box.x2 = bx + 13, lst.beat_box.y2 = by + 13;
            }
            gx += PA_G_PX + PS_PILL_GAP;
        } else if (c->ring) {
            put_ring(l, gx + PA_G_PX / 2, py + PS_PILL_H / 2, 7, c->ring, lvu_accent(lvu_pal.text), 255);
            gx += PA_G_PX + PS_PILL_GAP;
        } else if (c->pill_icon && (g = lvu_pic_of(c->pill_icon)) != NULL) {
            int sc = g->header.w > PA_G_PX ? PA_G_PX * 256 / (int)g->header.w : 256;
            int gw = (int)g->header.w * sc / 256, gh = (int)g->header.h * sc / 256;
            lvu_put_image(l, g, gx + (PA_G_PX - gw) / 2, py + (PS_PILL_H - gh) / 2, sc, 255);
            gx += PA_G_PX + PS_PILL_GAP;
        }
        lvu_put_text(l, c->pill, gx, py, cx + c->pill_w - gx, PS_PILL_H, 14,
                     c->flags & LVL_ROW_WAVE ? lvu_accent(lvu_pal.text) : lvu_pal.text, LV_TEXT_ALIGN_LEFT, 1);
    }
    if (!lst.m->select && !(c->flags & LVL_ROW_NODOTS) && (g = lvu_pic_of("rm_dots")) != NULL)
        lvu_put_image(l, g, PS_DOTS_CX - RM_DOTS_PX / 2, py + (PS_PILL_H - RM_DOTS_PX) / 2, 256,
                      lit && lst.row_ask == LVL_DOTS ? 255 : 140);
    lvu_put_fill(l, cx, y + ch - 1, cw, 1,
                 dark_tint ? 0xFFFFFF
                 : lt      ? 0x000000
                           : lvu_pal.hair,
                 dark_tint ? DP_HAIR >> 24
                 : lt      ? 24
                           : 255,
                 0);
}

static void put_pending(lv_layer_t *l, int x, int y) {
    lv_area_t *b = &lst.spin_box;
    if (!lst.pending) *b = (lv_area_t){x, y, x, y};
    b->x1 = LV_MIN(b->x1, x - 10), b->x2 = LV_MAX(b->x2, x + 10);
    b->y1 = LV_MIN(b->y1, y - 10), b->y2 = LV_MAX(b->y2, y + 10);
    lst.pending = 1;
    lvu_put_spinner(l, x, y, 8, lvu_host.now_ms(), 255);
}

static void put_row_data(lv_layer_t *l, int a, const text_t *t, int ox, int y, const lv_image_dsc_t *art, int opa,
                         int h, int pending) {
    const lvl_model *m = lst.m;
    const lv_image_dsc_t *g;
    int dx = sel_dx(), mark = a >= 0 && lst.slide && m->mark ? m->mark(a) : -1, plain = (t->flags & LVL_ROW_PLAIN) != 0;
    int tx = (plain ? SG_HDR_X : text_x()) + ox + dx, two = m->shape != LVL_NAMES && !plain;
    int end = rail_w() - ox, over = has_bg() || has_tint() || m->head == LVL_ART;
    int scaled = !in_rows(); /* (a grid's cover, in a row of it) */
    int ty = two && !(m->centre && !*t->sub) ? y + LIST_TITLE_Y : y + (h - 1 - LIST_TITLE_H) / 2;
    if (a >= 0 && lst.lit && lst.pressed == a) lvu_put_press(l, ox, y, LVU_W, h, over);
    if (mark >= 0 && m->select) {
        if (mark && (m->select == 1 || m->bar[0].up))
            lvu_put_fill(l, 0, y, LVU_W, h - 1, lvu_pal.text, LIST_SEL_FILL >> 24, 0);
        put_mark(l, mark, SG_MARK_X - SG_SEL_COL + dx, y + (h - SG_MARK) / 2, 255);
    }
    if (art && !plain) {
        int side = a < 0 ? lst.rm.art_side : m->side;
        int ax = (two ? LIST_ART_X : art_x()) + ox + dx, ay = two ? y + LIST_ART_Y : y + (h - side) / 2;
        if (a >= 0 && opa < 255 && lst.blank) {
            lv_image_dsc_t *under = &lst.art[lst.arts++ % ARTS];
            lvu_image_dsc(under, m->side, m->side, lst.blank, !scaled || has_bg() || lvu_host.light);
            if (scaled)
                lvu_put_cover(l, under, ax, ay, LIST_ART, 255);
            else
                lvu_put_image(l, under, ax, ay, 256, 255);
        }
        if (scaled)
            lvu_put_cover(l, art, ax, ay, LIST_ART, opa);
        else
            lvu_put_image(l, art, ax, ay, 256, opa);
        if (pending) {
            int d = scaled ? LIST_ART : side;
            put_pending(l, ax + d / 2, ay + d / 2);
        }
    } else if (!plain && t->glyph && (g = lvu_pic_of(t->glyph)) != NULL)
        lvu_put_image(l, g, (two ? LIST_ART_X + (LIST_ART - (int)g->header.w) / 2 : LINE_ART_X) + ox + dx,
                      y + (h - (int)g->header.h) / 2, 256, 255);
    if (a >= 0 && (t->flags & LVL_ROW_WAVE) && !m->select) {
        int playing = lvu_host.playing && lvu_host.playing();
        int wx = (m->tail == LVL_MENU && !(t->flags & LVL_ROW_NODOTS)) ? t->end + 4 + ox : t->end + 6 + ox;
        int wy = y + (h - AB_WAVE) / 2;
        lvu_put_bars(l, wx, wy, AB_WAVE, playing ? lst.beat_phase : -1, 255);
        if (!ox && !morph_active() && wy >= VIEW_Y && wy + AB_WAVE <= LVU_H) {
            lst.beat_has = 1, lst.beat_side = AB_WAVE, lst.beat_on = playing;
            lst.beat_box.x1 = wx, lst.beat_box.y1 = wy;
            lst.beat_box.x2 = wx + AB_WAVE - 1, lst.beat_box.y2 = wy + AB_WAVE - 1;
            lst.beat_bg = m->head == LVL_ART ? art_foot() : lvu_pal.bg;
        }
    }
    if (plain && t->ring) {
        put_ring(l, tx + 7, y + h / 2, 6, t->ring, lvu_pal.text2, 255);
        tx += 16 + LS_MK_GAP;
    }
    lvu_put_text(l, t->title, tx, ty, LVU_W + ox - tx, LIST_TITLE_H, row_px(),
                 t->flags & LVL_ROW_OFF   ? lvu_pal.text3
                 : t->flags & LVL_ROW_DIM ? lvu_pal.text2
                                          : lvu_pal.text,
                 LV_TEXT_ALIGN_LEFT, 1);
    if (t->star && (g = lvu_pic_of("sg_star")) != NULL)
        lvu_put_image(l, g, tx + t->w + FS_STAR_GAP, ty + (LIST_TITLE_H - FS_STAR) / 2 + FS_STAR_DY, 256, 142);
    int pre = two && t->marks_w ? t->marks_w + LS_MK_GAP : 0;
    if (pre) {
        lvu_image_dsc(&lst.mark, t->marks_w, PA_DSD_H, t->marks, 1);
        lvu_put_image(l, &lst.mark, tx, y + LIST_SUB_Y + (LIST_SUB_H - PA_DSD_H) / 2 - SG_MARK_UP, 256, 255);
    } else if (!two && !plain && t->marks_w) {
        lvu_image_dsc(&lst.mark, t->marks_w, PA_DSD_H, t->marks, 1);
        lvu_put_image(l, &lst.mark, t->end - t->marks_w + ox, y + (h - 1 - PA_DSD_H) / 2, 256, 255);
    }
    if (two && t->ring) {
        put_ring(l, tx + pre + 7, y + LIST_SUB_Y + LIST_SUB_H / 2 - 1, 6, t->ring, lvu_accent(lvu_pal.text), 255);
        pre += 16 + LS_MK_GAP;
    }
    if (two && (t->flags & LVL_ROW_CHECKED))
        pre = put_badges(l, LVL_ROW_CHECKED, tx + pre, y + LIST_SUB_Y + LIST_SUB_H / 2) - tx;
    if (two)
        lvu_put_text(l, t->sub, tx + pre, y + LIST_SUB_Y, LVU_W + ox - tx - pre, LIST_SUB_H, 18,
                     t->flags & LVL_ROW_OFF ? lvu_pal.text3
                     : m->head == LVL_ART   ? m->art->grey
                                            : sub_ink(),
                     LV_TEXT_ALIGN_LEFT, 1);
    if ((m->tail == LVL_CHEVRON || (t->flags & LVL_ROW_CHEVRON)) && lst.chev)
        lvu_put_image(l, lst.chev, LIST_CHEV_X - end, y + (h - (int)lst.chev->header.h) / 2, 256, 255);
    if (m->tail == LVL_MENU && !m->select && !(t->flags & LVL_ROW_NODOTS) && (g = lvu_pic_of("rm_dots")) != NULL)
        lvu_put_image(l, g, dots_x() + ox, y + (h - RM_DOTS_PX) / 2, 256, 140); /* RM_DOTS_RGB */
    if (m->select == 2 && !(t->flags & LVL_ROW_NOHANDLE)) put_at(l, "@handle", SG_HANDLE_CX + ox, y + h / 2, 255);
    if (t->flags & (LVL_ROW_PLUS | LVL_ROW_ADDED))
        put_at(l, t->flags & LVL_ROW_PLUS ? "@padd" : "@pdone", dots_x() + RM_DOTS_PX / 2 + ox, y + h / 2, 255);
    if (a >= 0 && (t->flags & LVL_ROW_CHECK)) {
        if (left_check_row(t->flags, t->glyph))
            put_mark(l, m->mark(a), LINE_ART_X + ox, y + (h - 1 - SG_MARK) / 2, t->flags & LVL_ROW_DIM ? 115 : 255);
        else
            put_mark(l, m->mark(a), CHECK_X + ox, y + (h - 1 - SG_MARK) / 2, 255);
    }
    lvu_put_hair(l, tx, y + h - 1, LIST_HAIR_END - end - tx, over);
}

/* What a moved row uncovers: the action's picture and word, dim until a release would run it. */
static void put_strip(lv_layer_t *l, int y) {
    int left = lst.sw_x < 0, past = LV_ABS(lst.sw_x) >= SWIPE_PX, h = lst.cell_h - 1;
    int cx = left ? LVU_W - rail_w() - SWIPE_PX / 2 : SWIPE_PX / 2, w = SWIPE_PX - 4, opa = past ? 255 : 110;
    const lv_image_dsc_t *g = lvu_pic_of(lst.swipes.icon[left]);
    int lines, lh = 17, gh = g ? (int)g->header.h : 0, top;
    unsigned colour = (unsigned)(255 - opa) << 24 | lvu_pal.text;
    char one[64], two[64];
    lines = 1 + lvu_wrap2(one, two, sizeof one, lst.swipes.word[left], 14, w);
    top = y + (h - gh - lines * lh) / 2;
    lvu_put_fill(l, 0, y, LVU_W, h, lvu_pal.surface2, 255, 0);
    if (g) lvu_put_image(l, g, cx - (int)g->header.w / 2, top, 256, opa);
    lvu_put_text(l, one, cx - w / 2, top + gh, w, lh, 14, colour, LV_TEXT_ALIGN_CENTER, 1);
    lvu_put_text(l, two, cx - w / 2, top + gh + lh, w, lh, 14, colour, LV_TEXT_ALIGN_CENTER, 1);
}

/* A name on a picture: white, up to two lines from its top left corner (patch/grid.c grid_name_at). */
static void put_name(lv_layer_t *l, const char *name, int x, int y, int side) {
    int in = side * 8 / 100, room = side - 2 * in, line = lvu_font_of(18)->line_height;
    char one[128], two[128];
    lvu_wrap2(one, two, sizeof one, name, 18, room);
    lvu_put_text(l, one, x + in, y + in, room, line, 18, 0xFFFFFF, LV_TEXT_ALIGN_LEFT, 1);
    lvu_put_text(l, two, x + in, y + in + line, room, line, 18, 0xFFFFFF, LV_TEXT_ALIGN_LEFT, 1);
}

/* A grid or shelf cover as it is drawn: `base` px, less while it is pressed, about the cell's centre. */
static int cover_side(int a) {
    int side = shelf_sec(sec_of(a)) ? PP_SHELF_ART : lst.m->side;
    if (lst.zoom_item != a + 1) return side;
    return side - (side * (100 - SHRINK_PC) * lst.zoom + 100 * 128) / (100 * 256);
}

/* A cover's opacity: it fades in over its placeholder. */
static int cover_opa(int a) {
    int i;
    for (i = 0; i < FADES; ++i)
        if (lst.ready[i].item == a + 1) return LV_MIN((int)(lvu_host.now_ms() - lst.ready[i].at) * 255 / FADE_MS, 255);
    return 255;
}

/* A wall has no names: a cover without a picture shows its own. */
static void put_wall_name(lv_layer_t *l, int a, int x, int y, int side) {
    lvl_item it = {.title = "", .sub = ""};
    unsigned size = lst.m->cols == 3 ? 15 : 12;
    lv_point_t p;
    int h = lvu_font_of(size)->line_height;
    lst.m->item(a, &it);
    lv_text_get_size(&p, it.title, lvu_font_of(size), 0, 0, side - 10, LV_TEXT_FLAG_NONE);
    h = p.y > h ? 2 * h : h;
    lvu_put_text(l, it.title, x + 5, y + (side - h) / 2, side - 10, h, size, lvu_pal.text, LV_TEXT_ALIGN_CENTER, 2);
}

static void put_shelf_cell(lv_layer_t *l, int a, int x, int y, const lv_image_dsc_t *art, int opa) {
    const text_t *t = text_of(a);
    const lv_image_dsc_t *g;
    int d = cover_side(a), at = (PP_SHELF_ART - d) / 2;
    if (art) {
        if (opa < 255 && lst.blank) {
            int bs = lst.m->shelf_side ? lst.m->shelf_side : lst.m->side;
            lv_image_dsc_t *under = &lst.art[lst.arts++ % ARTS];
            lvu_image_dsc(under, bs, bs, lst.blank, 1);
            lvu_put_cover(l, under, x + at, y + at, d, 255);
        }
        lvu_put_cover(l, art, x + at, y + at, d, opa);
        /* Bottom-right play disc over the cover (matching PA_PLAYB_PX = 28). */
        {
            int bx = x + at + d - PP_SHELF_PLAY_INSET - PA_PLAYB_PX;
            int by = y + at + d - PP_SHELF_PLAY_INSET - PA_PLAYB_PX;
            lv_draw_rect_dsc_t rd;
            lv_area_t ba = {bx, by, bx + PA_PLAYB_PX - 1, by + PA_PLAYB_PX - 1};
            lv_draw_rect_dsc_init(&rd);
            rd.radius = PA_PLAYB_PX / 2, rd.bg_color = lvu_rgb(0x000000), rd.bg_opa = 175;
            rd.border_color = lvu_rgb(0xFFFFFF), rd.border_width = 1, rd.border_opa = 95;
            lv_draw_rect(l, &rd, &ba);
            if ((g = lvu_pic_of("!sg_play")) != NULL)
                lvu_put_image(l, g, bx + (PA_PLAYB_PX - (int)g->header.w) / 2 + 1,
                              by + (PA_PLAYB_PX - (int)g->header.h) / 2, 256, 255);
        }
    }
    lvu_put_text(l, t->title, x, y + PP_SHELF_TITLE_Y, PP_SHELF_W, PP_SHELF_TITLE_H, 14, lvu_pal.text,
                 LV_TEXT_ALIGN_LEFT, 1);
    lvu_put_text(l, t->sub, x, y + PP_SHELF_LEFT_Y, PP_SHELF_W, PP_SHELF_LEFT_H, 13, lvu_pal.text2, LV_TEXT_ALIGN_LEFT,
                 1);
}

static void put_cell(lv_layer_t *l, int a, int x, int y) {
    const lvl_model *m = lst.m;
    int s = sec_of(a), shelf = shelf_sec(s);
    int state = LVL_ART_SOON, side = shelf && m->shelf_side ? m->shelf_side : m->side;
    const unsigned *px = card_sec(s) ? NULL : side ? m->cover(a, &state) : NULL;
    lv_image_dsc_t *art = &lst.art[lst.arts++ % ARTS];
    int opa;
    if (card_sec(s)) {
        put_card(l, a, y);
        return;
    }
    if (lst.out == a + 1) /* (the album page draws it) */
        px = NULL, state = LVL_ART_SOON;
    if (px && state != LVL_ART_YES) lst.blank = px;
    if (px) lvu_image_dsc(art, side, side, px, 1);
    opa = state == LVL_ART_YES ? cover_opa(a) : 255;
    if (shelf) {
        put_shelf_cell(l, a, x, y, px ? art : NULL, opa);
        return;
    }
    if (row_item(a)) {
        int ox = lst.sw_item == a + 1 ? lst.sw_x : 0;
        if (lst.sw_item == a + 1 && ox) {
            put_strip(l, y);
            if (has_bg() || has_tint())
                put_bg_clip(l, ox, y, LVU_W, lst.cell_h);
            else
                lvu_put_fill(l, ox, y, LVU_W, lst.cell_h, m->head == LVL_ART ? art_foot() : lvu_pal.bg, 255, 0);
        }
        put_row_data(l, a, text_of(a), ox, y, px ? art : NULL, opa, cell_of(s), state == LVL_ART_PENDING);
        return;
    }
    if (px) {
        int d = cover_side(a), at = (side - d) / 2;
        if (opa < 255 && lst.blank) {
            lv_image_dsc_t *under = &lst.art[lst.arts++ % ARTS];
            lvu_image_dsc(under, side, side, lst.blank, 1);
            lvu_put_cover(l, under, x + at, y + at, d, 255);
        }
        lvu_put_cover(l, art, x + at, y + at, d, opa);
        if (state == LVL_ART_PENDING) put_pending(l, x + side / 2, y + side / 2);
    }
    if (m->select && m->mark) put_mark(l, m->mark(a), x + side - SG_MARK - 6, y + side - SG_MARK - 6, 255);
    if (m->cols == 2) {
        const text_t *t = text_of(a);
        lvl_item it = {.title = "", .sub = ""};
        if (state == LVL_ART_YES) m->item(a, &it);
        if (it.named) put_name(l, it.title, x, y, side);
        lvu_put_text(l, t->title, x, y + side + GRID_TITLE_GAP, side, GRID_TITLE_H, 18, lvu_pal.text,
                     LV_TEXT_ALIGN_LEFT, 1);
        lvu_put_text(l, t->sub, x, y + side + GRID_TITLE_GAP + GRID_TITLE_H, side, GRID_SUB_H, 15, lvu_pal.text2,
                     LV_TEXT_ALIGN_LEFT, 1);
    } else if (state == LVL_ART_NONE)
        put_wall_name(l, a, x, y, side);
}

static void put_heading(lv_layer_t *l, int s, int y) {
    char t[32];
    int hx;
    lst.m->heading(s, t);
    if (lst.m->hdr_caption) {
        lvu_put_text(l, t, 18, y + 14, LVU_W - 36, 22, 18, lvu_pal.text2, LV_TEXT_ALIGN_LEFT, 1);
        return;
    }
    hx = card_sec(s)                                                       ? PS_CELL_X
         : (lst.m->shape == LVL_GRID || lst.m->shelf_mask || lst.m->nopin) ? SG_TITLE_X
                                                                           : SG_HDR_X;
    lvu_put_text(l, t, hx, y, 200, hdr_h(), 20, lvu_pal.text, LV_TEXT_ALIGN_LEFT, 1);
    if (!s && lst.m->act)
        lvu_put_text(l, lst.m->act, LVU_W / 2, y, LVU_W / 2 - hx, hdr_h(), 18,
                     lst.lit && lst.pressed == HIT_ACT ? lvu_pal.text3 : lvu_accent(lvu_pal.text2), LV_TEXT_ALIGN_RIGHT,
                     1);
}

static void put_spin(lv_layer_t *l, int top) {
    int bot = LVU_H - (lst.m->kb ? lvkb_bar_h() : 0), dy = *lst.m->empty ? -16 : 0;
    lvu_put_spinner(l, LVU_W / 2, (top + bot) / 2 + dy, 12, lvu_host.now_ms(), 255);
}

/* The solid action pill: white with dark words, the other way round in Light Mode. */
static unsigned solid_fill(int lit) {
    return lvu_host.light ? (lit ? 0x3A3A3C : 0x1C1C1E) : (lit ? 0xCCCCCC : 0xFFFFFF);
}

static unsigned solid_ink(void) { return lvu_host.light ? 0xFFFFFF : 0x141414; }

static void put_pill(lv_layer_t *l, int i, int y) {
    int lit = lst.lit && lst.pressed == HIT_PILL - i, x, w;
    unsigned ink;
    int one = lst.m->pill_icon != NULL, disc = lst.m->head == LVL_COVER && !one, light = one && lst.m->pill_light;
    int ring = !i && lst.m->pill_ring != 0, has_g = !one || *lst.m->pill_icon != 0 || ring;
    const lv_image_dsc_t *g;
    pill_at(i, &x, &w);
    if (disc) { /* the album page's: a picture each */
        g = lvu_pic_of(i ? (lit ? "ah_shuffle_down" : "ah_shuffle") : lit ? "ah_pill_down" : "ah_pill");
        if (g) lvu_put_image(l, g, x + (w - (int)g->header.w) / 2, y + (SG_PILL_H - (int)g->header.h) / 2, 256, 255);
        if (i) return;
    } else if (has_bg() || (!light && !one))
        lvu_put_pair_fill(l, x, y, w, lit, has_bg());
    else
        lvu_put_fill(l, x, y, w, SG_PILL_H,
                     light ? solid_fill(lit)
                     : lit ? lvu_pal.pill_down
                           : lvu_pal.surface,
                     255, SG_PILL_R);
    ink = disc || light ? solid_ink() : lvu_pal.text;
    g = has_g && !ring ? lvu_pic_of(one ? lst.m->pill_icon : disc ? "ah_play" : i ? "sg_shuffle" : "sg_play") : NULL;
    x = lvu_put_pill_word(l, lst.m->pill[i], g, has_g, x, y, w, ink, light);
    if (ring)
        put_ring(l, x + SG_PILL_GLYPH / 2, y + SG_PILL_H / 2, 7, lst.m->pill_ring,
                 disc || light ? ink : lvu_accent(ink), 255);
}

/* LVL_ART's head. Pulled down past the top, the picture grows into the gap. */
static void put_art_head(lv_layer_t *l, int oy) {
    const lvl_model *m = lst.m;
    const lvl_art *h = m->art;
    const lv_image_dsc_t *g;
    char one[128], two[128];
    int i, x, w, tw, lit;
    if (h->pic && !morph_active()) {
        int scale = lst.s.off < 0 ? (DP_ART_H - lst.s.off) * 256 / DP_ART_H : 256;
        lvu_image_dsc(&lst.pic, DP_W, DP_ART_H, h->pic, 0);
        lvu_put_image(l, &lst.pic, (LVU_W - DP_W * scale / 256) / 2, LV_MIN(oy, 0), scale, 255);
    }
    lvu_fit(one, sizeof one, m->title, DP_TITLE_PX, DP_TEXT_W);
    lvu_put_text(l, one, DP_TEXT_X, oy + DP_TITLE_Y, DP_TEXT_W, DP_TITLE_PX, DP_TITLE_PX, lvu_pal.text,
                 LV_TEXT_ALIGN_CENTER, 1);
    lvu_fit(one, sizeof one, h->sub, DP_SUB_PX, DP_TEXT_W);
    lvu_put_text(l, one, DP_TEXT_X, oy + DP_SUB_Y, DP_TEXT_W, DP_SUB_PX, DP_SUB_PX, lvu_pal.text, LV_TEXT_ALIGN_CENTER,
                 1);
    lvu_fit(one, sizeof one, h->upd, DP_UPD_PX, DP_TEXT_W);
    lvu_put_text(l, one, DP_TEXT_X, oy + DP_UPD_Y, DP_TEXT_W, DP_UPD_PX, DP_UPD_PX, h->accent, LV_TEXT_ALIGN_CENTER, 1);
    for (i = 0; i < 3; ++i) {
        lit = lst.lit && lst.pressed == HIT_PILL - i;
        g = lvu_pic_of(i == 0     ? (lit ? "dp_pill_down" : "dp_pill")
                       : i == 1   ? (lit ? "ah_shuffle_down" : "ah_shuffle")
                       : h->added ? (lit ? "dp_added_down" : "dp_added")
                                  : (lit ? "dp_add_down" : "dp_add"));
        pill_at(i, &x, &w);
        if (g)
            lvu_put_image(l, g, x + (w - (int)g->header.w) / 2, oy + DP_BTN_Y + (DP_BTN_H - (int)g->header.h) / 2, 256,
                          255);
    }
    tw = LV_MIN(lvu_text_w(m->pill[0], 18), DP_PLAY_W - 2 * (DP_PILL_GLYPH + DP_PILL_GAP));
    x = DP_PLAY_X + (DP_PLAY_W - DP_PILL_GLYPH - DP_PILL_GAP - tw) / 2;
    g = lvu_pic_of("ah_play");
    if (g) lvu_put_image(l, g, x, oy + DP_BTN_Y + (DP_BTN_H - DP_PILL_GLYPH) / 2, 256, 255);
    lvu_put_text(l, m->pill[0], x + DP_PILL_GLYPH + DP_PILL_GAP, oy + pill_y(), tw + 4, SG_PILL_H, 18,
                 lvu_host.light ? 0xFFFFFF : DP_PILL_INK, LV_TEXT_ALIGN_LEFT, 1);
    lvu_wrap2(one, two, sizeof one, h->about, DP_DESC_PX, DP_TEXT_W);
    lvu_put_text(l, one, DP_TEXT_X, oy + DP_DESC_Y, DP_TEXT_W, DP_DESC_PITCH, DP_DESC_PX, h->grey, LV_TEXT_ALIGN_LEFT,
                 1);
    lvu_put_text(l, two, DP_TEXT_X, oy + DP_DESC_Y + DP_DESC_PITCH, DP_TEXT_W, DP_DESC_PITCH, DP_DESC_PX, h->grey,
                 LV_TEXT_ALIGN_LEFT, 1);
}

static void put_episode_head(lv_layer_t *l, int oy) {
    const lvl_model *m = lst.m;
    int r, y, top = oy + ep_top() + PD_TOP, dx = put_badges(l, m->head_flags, PD_X, date_mid(top, PD_DATE_H));
    if (m->ep_cover) {
        lvu_image_dsc(&lst.ep_pic, PH_COVER, PH_COVER, m->ep_cover, 1);
        lvu_put_image(l, &lst.ep_pic, PH_COVER_X, oy + PH_COVER_Y, 256, 255);
    }
    if (m->line && *m->line)
        lvu_put_text(l, m->line, dx, top, PD_X + PD_W - dx, PD_DATE_H, 14, sub_ink(), LV_TEXT_ALIGN_LEFT, 1);
    for (r = 0, y = top + PD_DATE_H + PD_GAP_DATE; r < lst.ep_lines; ++r, y += PD_TITLE_PITCH) {
        lvu_put_text(l, lst.ep_title[r], PD_X, y, PD_W, PD_TITLE_PITCH, 22, lvu_pal.text, LV_TEXT_ALIGN_LEFT, 1);
    }
    y = oy + lst.ep_show_y;
    if (lst.lit && lst.pressed == HIT_COVER) lvu_put_fill(l, 0, y, LVU_W, PD_SHOW_H, lvu_pal.press, 255, 0);
    if (m->pic) {
        lvu_image_dsc(&lst.pic, PH_COVER, PH_COVER, m->pic, 1);
        lvu_put_cover_r(l, &lst.pic, PD_X, y + (PD_SHOW_H - PD_COVER) / 2, PD_COVER, cover_radius(PD_COVER), 255);
    }
    if (m->desc && *m->desc) {
        char line[256];
        lvu_fit(line, sizeof line, m->desc, 18, PD_SHOW_TEXT_W);
        lvu_put_text(l, line, PD_SHOW_TEXT_X, y + (PD_SHOW_H - PD_SHOW_TEXT_H) / 2, PD_SHOW_TEXT_W, PD_SHOW_TEXT_H, 18,
                     sub_ink(), LV_TEXT_ALIGN_LEFT, 1);
    }
    if (lst.chev) lvu_put_image(l, lst.chev, PD_CHEV_X, y + (PD_SHOW_H - (int)lst.chev->header.h) / 2, 256, 255);
    if (m->pill[0]) put_pill(l, 0, oy + lst.ep_pill_y);
}

static void put_link(lv_layer_t *l, int y) {
    const lvl_model *m = lst.m;
    const lv_image_dsc_t *g = m->link_icon ? lvu_pic_of(m->link_icon) : NULL;
    int end = LIST_CHEV_X - 6, vw = m->link_val ? lvu_text_w(m->link_val, 16) + 2 : 0, tx = LINK_X + 40;
    char fit[96];
    lvu_put_fill(l, LINK_X, y, LINK_W, LINK_H, lst.lit && lst.pressed == HIT_LINK ? lvu_pal.press : lvu_pal.surface,
                 255, LINK_R);
    if (g)
        lvu_put_image(l, g, LINK_X + 21 - (int)g->header.w / 2, y + (LINK_H - (int)g->header.h) / 2, 256, 255);
    else
        lvu_put_spinner(l, LINK_X + 21, y + LINK_H / 2, 7, lvu_host.now_ms(), 255);
    lvu_fit(fit, sizeof fit, m->link, 18, end - vw - 8 - tx);
    lvu_put_text(l, fit, tx, y, end - vw - 8 - tx, LINK_H, 18, lvu_pal.text, LV_TEXT_ALIGN_LEFT, 1);
    if (vw) lvu_put_text(l, m->link_val, end - vw, y, vw, LINK_H, 16, lvu_pal.text2, LV_TEXT_ALIGN_RIGHT, 1);
    if (lst.chev) lvu_put_image(l, lst.chev, LIST_CHEV_X, y + (LINK_H - (int)lst.chev->header.h) / 2, 256, 255);
}

static void put_head(lv_layer_t *l, int oy) {
    const lvl_model *m = lst.m;
    int i, y = m->head == LVL_COVER ? PH_NAME_Y : m->head == LVL_CIRCLE ? AL_NAME_Y : AL_NAME_Y - PH_SHIFT;
    char name[128];
    if (m->head == LVL_COMPACT) {
        if (lst.under) {
            int lx = SG_TITLE_X, lw = SG_TITLE_W, ly = oy + 6;
            if (m->line_icon && *m->line_icon) {
                if (!lv_strcmp(m->line_icon, "@spin"))
                    lvu_put_spinner(l, lx + 7, ly + lst.under / 2, 6, lvu_host.now_ms(), 255);
                else {
                    const lv_image_dsc_t *g = lvu_pic_of(m->line_icon);
                    if (g) lvu_put_image(l, g, lx, ly + (lst.under - (int)g->header.h) / 2, 256, 255);
                }
                lx += 20, lw -= 20;
            }
            lvu_put_text(l, m->line, lx, ly, lw, lst.under, line_px(), lvu_pal.text2, LV_TEXT_ALIGN_LEFT,
                         m->line_px ? 4 : 1);
        }
        for (i = 0; i < 2 && m->pill[i]; ++i) put_pill(l, i, oy + pill_y());
        if (has_seg()) lvu_put_seg(l, SEG_X, oy + seg_y(), SEG_W, SEG_PILL_H, m->seg, 2, m->seg_at ? 1 : 0);
        return;
    }
    if (m->head == LVL_ART) {
        put_art_head(l, oy);
        return;
    }
    if (m->head == LVL_EPISODE) {
        put_episode_head(l, oy);
        return;
    }
    if (m->head == LVL_TITLE) {
        lvu_fit(name, sizeof name, m->title, 32, SG_TITLE_W);
        lvu_put_text(l, name, SG_TITLE_X, oy, SG_TITLE_W, SG_TITLE_H, 32, lvu_pal.text, LV_TEXT_ALIGN_LEFT, 1);
    } else if (m->head == LVL_COVER) { /* (its name may take two lines) */
        char two[128];
        lvu_wrap2(name, two, sizeof name, m->title, 22, PH_NAME_W);
        lvu_put_text(l, name, PH_NAME_X, oy + y, PH_NAME_W, PH_NAME_H, 22, lvu_pal.text, LV_TEXT_ALIGN_CENTER, 1);
        lvu_put_text(l, two, PH_NAME_X, oy + y + AH_TITLE_LH, PH_NAME_W, PH_NAME_H, 22, lvu_pal.text,
                     LV_TEXT_ALIGN_CENTER, 1);
    } else {
        lvu_fit(name, sizeof name, m->title, 22, PH_NAME_W);
        lvu_put_text(l, name, PH_NAME_X, oy + y, PH_NAME_W, PH_NAME_H, 22, lvu_pal.text, LV_TEXT_ALIGN_CENTER, 1);
    }
    if (lst.under && m->head == LVL_COVER && !lst.desc_lines)
        lvu_put_text(l, m->line, PH_NAME_X, oy + PH_NAME_Y + PH_NAME_H + 2 + lst.tall, PH_NAME_W, 20, line_px(),
                     sub_ink(), LV_TEXT_ALIGN_CENTER, 1);
    else if (lst.under && m->head != LVL_COVER) {
        int lx = SG_TITLE_X, lw = SG_TITLE_W, ly = oy + SG_TITLE_H - (m->line_px ? 0 : 4);
        if (m->line_icon && *m->line_icon) {
            if (!lv_strcmp(m->line_icon, "@spin")) {
                lvu_put_spinner(l, lx + 7, ly + lst.under / 2, 6, lvu_host.now_ms(), 255);
            } else {
                const lv_image_dsc_t *g = lvu_pic_of(m->line_icon);
                if (g) lvu_put_image(l, g, lx, ly + (lst.under - (int)g->header.h) / 2, 256, 255);
            }
            lx += 20, lw -= 20;
        }
        lvu_put_text(l, m->line, lx, ly, lw, lst.under, line_px(), lvu_pal.text2, LV_TEXT_ALIGN_LEFT,
                     m->line_px ? 4 : 1);
    }
    if (m->pic && m->head != LVL_TITLE && m->head != LVL_NAME && !morph_active()) {
        int side = m->head == LVL_COVER ? PH_COVER : AL_PHOTO_D;
        lvu_image_dsc(&lst.pic, side, side, m->pic, 1);
        lvu_put_image(l, &lst.pic, (LVU_W - side) / 2, oy + (m->head == LVL_COVER ? PH_COVER_Y : AL_PHOTO_Y), 256, 255);
        if (m->on_pic) put_name(l, m->on_pic, (LVU_W - side) / 2, oy + PH_COVER_Y, side);
    }
    if (m->edit && m->head == LVL_COVER) {
        char one[128], two[128];
        int lines = lvu_wrap2(one, two, sizeof one, m->title, 22, PH_NAME_W);
        put_at(l, "sg_cbadge", PH_COVER_X + PH_COVER - SG_CBADGE_IN - SG_CBADGE / 2,
               oy + PH_COVER_Y + PH_COVER - SG_CBADGE_IN - SG_CBADGE / 2, 255);
        put_at(l, "sg_pencil", LV_MIN((LVU_W + lvu_text_w(lines ? two : one, 22)) / 2 + 16, LVU_W - 10),
               oy + PH_NAME_Y + lst.tall + PH_NAME_H / 2, 255);
    }
    for (i = 0; i < 2 && m->pill[i]; ++i) put_pill(l, i, oy + pill_y());
    if (has_link()) put_link(l, oy + link_y());
    if (has_seg()) {
        int sy = oy + seg_y(), at = m->seg_at ? 1 : 0;
        lvu_put_seg(l, SEG_X, sy, SEG_W, SEG_PILL_H, m->seg, 2, at);
    }
    if (m->head == LVL_COVER && lst.desc_lines) {
        int dy = oy + (m->pill[0] ? PH_TOP : PH_TOP - PH_EDIT_UP) + lst.tall + PS_DESC_GAP;
        for (i = 0; i < lst.desc_lines; ++i)
            lvu_put_text(l, lst.desc_line[i], PS_DESC_X, dy + i * PS_DESC_PITCH, PS_DESC_W, PS_DESC_PITCH, 15,
                         lvu_host.light ? 0x3C3C43 : 0xD0D0D4, LV_TEXT_ALIGN_LEFT, 1);
        if (lst.under) {
            lvu_fit(name, sizeof name, m->line, line_px(), PS_DESC_W);
            lvu_put_text(l, name, PS_DESC_X, dy + lst.desc_lines * PS_DESC_PITCH + PS_META_GAP, PS_DESC_W,
                         PS_META_PITCH, line_px(), sub_ink(), LV_TEXT_ALIGN_LEFT, 1);
        }
    }
}

static void empty_box_ys(const lvl_empty *eb, int *iy, int *ty, int *xy, int *py) {
    int h = (eb->icon ? 40 + 14 : 0) + 26 + (eb->text && *eb->text ? 4 + 40 : 0) + (eb->pill[0] ? 18 + 36 : 0);
    int y = 260 - h / 2 - VIEW_Y;
    *iy = *ty = *xy = *py = -1;
    if (eb->icon) *iy = y, y += 40 + 14;
    *ty = y, y += 26;
    if (eb->text && *eb->text) y += 4, *xy = y, y += 40;
    if (eb->pill[0]) *py = y + 18;
}

static void put_empty_box(lv_layer_t *l, int oy) {
    const lvl_empty *eb = lst.m->empty_box;
    int iy, ty, xy, py, i;
    const lv_image_dsc_t *g;
    empty_box_ys(eb, &iy, &ty, &xy, &py);
    if (eb->icon && (g = lvu_pic_of(eb->icon)) != NULL)
        lvu_put_image(l, g, (LVU_W - (int)g->header.w) / 2, oy + iy + (40 - (int)g->header.h) / 2, 256, 255);
    if (eb->title && *eb->title)
        lvu_put_text(l, eb->title, 16, oy + ty, 288, 26, 18, lvu_pal.text, LV_TEXT_ALIGN_CENTER, 1);
    if (eb->text && *eb->text)
        lvu_put_text(l, eb->text, (LVU_W - 260) / 2, oy + xy, 260, 40, 14, lvu_pal.text2, LV_TEXT_ALIGN_CENTER, 2);
    for (i = 0; i < 2 && eb->pill[i]; ++i) {
        int px = (LVU_W - 168) / 2, y = oy + py + i * (36 + 12);
        int lit = lst.lit && lst.pressed == HIT_PILL - i;
        lvu_put_fill(l, px, y, 168, 36, !i ? solid_fill(lit) : lit ? lvu_pal.pill_down : lvu_pal.surface, 255, 18);
        lvu_put_text(l, eb->pill[i], px + 8, y + 1, 152, 36, 16, i ? lvu_pal.text : solid_ink(), LV_TEXT_ALIGN_CENTER,
                     1);
    }
}

static void put_notes(lv_layer_t *l, int y) {
    int x = notes_x(), height = lvu_font_of(NOTES_PX)->line_height;
    int episode = lst.m->head == LVL_EPISODE, i = 0, end = lst.nlines;
    unsigned col = episode ? (lvu_host.light ? 0x3C3C43 : 0xD0D0D4) : lvu_pal.text2;
    lv_text_align_t align = episode ? LV_TEXT_ALIGN_LEFT : LV_TEXT_ALIGN_CENTER;
    note_cursor tail = lst.uncached;
    note_line row;
    char line[256];
    while (i < end) {
        int mid = (i + end) / 2;
        if (y + lst.lines[mid].y + height <= VIEW_Y)
            i = mid + 1;
        else
            end = mid;
    }
    for (;;) {
        if (i < lst.nlines)
            row = lst.lines[i++];
        else if (!tail.p || !next_note(&tail, &row, height))
            break;
        if (y + row.y >= LVU_H) break;
        if (y + row.y + height <= VIEW_Y) continue;
        lv_memcpy(line, row.start, row.len);
        line[row.len] = 0;
        lvu_put_text(l, line, x, y + row.y, LVU_W - 2 * x, height, NOTES_PX, col, align, 1);
    }
}

/* In the gap a pull opens under the navbar: a magnifier and Search, fading in; full once a release would open it. */
static void put_pull(lv_layer_t *l) {
    int gap = -lst.s.off, opa, tw, w, x;
    const lv_image_dsc_t *g = lvu_pic_of("pod_ic_vssearch");
    if (!lst.pull || !lst.m->search || gap < PULL_HINT) return;
    opa = gap > PULL_PX ? 255 : (gap - PULL_HINT + 5) * 130 / (PULL_PX - PULL_HINT + 5);
    tw = lvu_text_w(lst.m->search, 18);
    w = (g ? (int)g->header.w + 8 : 0) + tw;
    x = (LVU_W - w) / 2;
    if (g) lvu_put_image(l, g, x, LVU_NAV_H + (gap - (int)g->header.h) / 2, 256, opa);
    lvu_put_text(l, lst.m->search, x + w - tw, LVU_NAV_H + gap / 2 - 11, tw + 4, 22, 18,
                 (unsigned)(255 - opa) << 24 | lvu_pal.text, LV_TEXT_ALIGN_LEFT, 1);
}

static void put_rm_ghost(lv_layer_t *l, int oy, int top_y, int bot_y) {
    int gy, gx;
    lv_image_dsc_t *art = NULL;
    if (!lst.rm.on || lst.rm.ghost_x <= -LVU_W + 2) return;
    gy = oy + lst.rm.ghost_y;
    if (gy + lst.rm.old_h <= top_y || gy >= bot_y) return;
    gx = (int)(lst.rm.ghost_x - 0.5f);
    if (lst.rm.swiped) {
        int a = lst.rm.old_h > 0 ? LV_CLAMP(0, (int)(lst.rm.gap * 255.0f / (float)lst.rm.old_h), 255) : 0;
        if (a > 0) lvu_put_fill(l, 0, gy, LVU_W, lst.rm.old_h - 1, lvu_pal.surface2, a, 0);
    }
    if (has_bg() || has_tint())
        put_bg_clip(l, gx, gy, LVU_W, lst.rm.old_h);
    else
        lvu_put_fill(l, gx, gy, LVU_W, lst.rm.old_h, lst.m->head == LVL_ART ? art_foot() : lvu_pal.bg, 255, 0);
    if (lst.rm.has_art && lst.rm.art_side > 0) {
        art = &lst.art[lst.arts++ % ARTS];
        lvu_image_dsc(art, lst.rm.art_side, lst.rm.art_side, rm_px, 1);
    }
    put_row_data(l, -1, &lst.rm.text, gx, gy, art, 255, lst.rm.old_h, 0);
}

static void draw_items(lv_layer_t *l, int top_y, int bot_y, int rise) {
    int oy = VIEW_Y - lst.s.off + rise, min_c = top_y - oy, max_c = bot_y - oy;
    int first, last, a, s, x, y, gap_px = lst.rm.on ? (int)(lst.rm.gap + 0.5f) : 0;
    if (min_c < head_end() && max_c > 0) put_head(l, oy);
    put_rm_ghost(l, oy, top_y, bot_y);
    if (!lst.m->count) return;
    for (s = 0; hdr_h() && s < sections(); ++s) {
        int hy = lst.secy[s] + (gap_px && sec_first(s) >= lst.rm.gap_at ? gap_px : 0);
        if (lst.has_hdr[s] && hy + hdr_h() > min_c && hy < max_c) put_heading(l, s, oy + hy);
    }
    lvl_window(&first, &last);
    if (top_y < VIEW_Y) {
        int f2 = line_at(LV_MAX(0, min_c));
        if (f2 < first) first = f2;
    }
    if (lst.drag >= 0) first = LV_MAX(first - 1, 0), last = LV_MIN(last + 1, lst.m->count - 1);
    for (a = first; a <= last; ++a) {
        cell(a, &x, &y);
        if (gap_px && a >= lst.rm.gap_at) y += gap_px;
        if (lst.drag >= 0) { /* the others stand aside for the lifted row */
            if (a == lst.drag) continue;
            y += lst.drag < a && a <= lst.drop_at ? -lst.pitch : lst.drop_at <= a && a < lst.drag ? lst.pitch : 0;
        }
        if (y + cell_of(sec_of(a)) > min_c && y < max_c) put_cell(l, a, x, oy + y);
    }
}

static void draw_pblur_over(lv_layer_t *l) { draw_items(l, -LVU_OVER, 0, 0); }

static void on_pblur_draw(lv_event_t *e) {
    int ramp;
    unsigned fill;
    if (!has_pblur() || lst.s.off <= 0 || morph_active()) return;
    ramp = LV_CLAMP(0, lst.s.off * 256 / 48, 256);
    if (lst.m->head == LVL_ART && lst.m->art) {
        unsigned c0, c1;
        int k;
        if (lst.s.off < DP_ART_H) {
            c0 = lst.m->art->bar_top ? lst.m->art->bar_top : lst.m->art->ground;
            c1 = lst.m->art->ground;
            k = lst.s.off * 256 / DP_ART_H;
        } else {
            int span = DP_ROWS_Y > DP_ART_H ? DP_ROWS_Y - DP_ART_H : 1;
            c0 = lst.m->art->ground;
            c1 = art_foot();
            k = LV_CLAMP(0, (lst.s.off - DP_ART_H) * 256 / span, 256);
        }
        fill = (((c0 >> 16 & 255u) * (unsigned)(256 - k) + (c1 >> 16 & 255u) * (unsigned)k) >> 8) << 16 |
               (((c0 >> 8 & 255u) * (unsigned)(256 - k) + (c1 >> 8 & 255u) * (unsigned)k) >> 8) << 8 |
               (((c0 & 255u) * (unsigned)(256 - k) + (c1 & 255u) * (unsigned)k) >> 8);
    } else {
        fill = has_tint() ? lst.m->bg_top : lvu_pal.bg;
    }
    amb_pblur_run(lv_event_get_layer(e), ramp, fill, draw_pblur_over);
}

static void on_view_draw(lv_event_t *e) {
    lv_layer_t *l = lv_event_get_layer(e);
    const lv_area_t *clip = &l->_clip_area, *b = &lst.beat_box;
    int rise = 0, oy, s, x, y, h;
    int top_y = has_pblur() && lst.s.off > 0 && !morph_active() ? 0 : VIEW_Y;
    if (!morph_active() && lst.beat_has == 1 && !lst.lit && b->x2 > b->x1 && clip->x1 >= b->x1 && clip->x2 <= b->x2 &&
        clip->y1 >= b->y1 && clip->y2 <= b->y2) {
        int bw = b->x2 - b->x1 + 1, bh = b->y2 - b->y1 + 1;
        if (has_bg() || has_tint())
            put_bg_clip(l, b->x1, b->y1, bw, bh);
        else
            lvu_put_fill(l, b->x1, b->y1, bw, bh, lst.beat_bg, 255, 0);
        lvu_put_bars(l, b->x1, b->y1, lst.beat_side, lst.beat_on ? lst.beat_phase : -1, 255);
        return;
    }
    if (morph_active()) {
        lvu_alpha = lvu_morph_words(lst.morph.p);
        if (lvu_alpha <= 0) {
            lvu_alpha = 255;
            return;
        }
        rise = (int)((1.0f - clamp01(lst.morph.p)) * MORPH_RISE);
    } else if (lst.shape_opa > 0 && lst.shape_opa < 255) {
        lvu_alpha = lst.shape_opa;
    }
    oy = VIEW_Y - lst.s.off + rise;
    lst.arts = 0, lst.spin_ring = 0, lst.pending = 0, lst.beat_has = 0;
    if (lst.m->head == LVL_ART && !morph_active()) put_art_ground(l, oy, 255);
    if (lst.s.off < 0) put_pull(l);
    draw_items(l, top_y, LVU_H, rise);
    if (!lst.m->count) {
        if (lst.m->empty_box)
            put_empty_box(l, oy);
        else if (lst.m->spin)
            put_spin(l, LV_MAX(oy + head_end(), VIEW_Y));
        if (lst.notes) put_notes(l, oy + lst.head_h + (lst.m->head == LVL_EPISODE ? 0 : NOTES_GAP));
        if (lst.bar && lst.content > VIEW_H) {
            h = LV_MAX((VIEW_H - 8) * VIEW_H / lst.content, 28);
            y = (int)((long long)(VIEW_H - 8 - h) * lst.s.off / lst.s.end);
            y = LV_CLAMP(0, y, VIEW_H - 8 - h);
            lvu_put_fill(l, LVU_W - 5, VIEW_Y + 4 + y, 3, h, lvu_pal.scroll, lst.bar, 1);
        }
        lvu_alpha = 255;
        return;
    }
    if (lst.notes) put_notes(l, oy + lst.secy[sections()] + NOTES_GAP);
    if (lst.drag >= 0 && lst.drag < lst.m->count) {
        cell(lst.dropped ? lst.drop_at : lst.drag, &x, &y);
        y = lst.dropped ? oy + y : lst.fy - lst.grab;
        lvu_put_fill(l, 0, y, LVU_W, lst.pitch - 1, lvu_pal.surface, 255, 0);
        put_cell(l, lst.drag, x, y);
    }
    if (*lst.m->foot && lst.content - SG_FOOT_H < lst.s.off + VIEW_H)
        lvu_put_text(l, lst.m->foot, SG_HDR_X, oy + lst.content - SG_FOOT_H + SG_FOOT_GAP, 300, SG_FOOT_TEXT_H,
                     SG_FOOT_PX, lvu_pal.text2, LV_TEXT_ALIGN_LEFT, 1);
    s = pinned(&y);
    if (s >= 0) {
        if (has_bg())
            put_bg_clip(l, 0, LVU_NAV_H + y, LVU_W, hdr_h());
        else
            lvu_put_fill(l, 0, LVU_NAV_H + y, LVU_W, hdr_h(), lvu_pal.bg, 255, 0);
        put_heading(l, s, LVU_NAV_H + y);
    }
    if (lst.bar && !lst.m->nrail && lst.content > VIEW_H) { /* (the rail is in its place) */
        h = LV_MAX((VIEW_H - 8) * VIEW_H / lst.content, 28);
        y = (int)((long long)(VIEW_H - 8 - h) * lst.s.off / lst.s.end);
        y = LV_CLAMP(0, y, VIEW_H - 8 - h);
        lvu_put_fill(l, LVU_W - 5, VIEW_Y + 4 + y, 3, h, lvu_pal.scroll, lst.bar, 1);
    }
    if (has_tint() && lst.m->tint_fade && lst.s.off > 0 && !morph_active()) {
        int top_opa = LV_CLAMP(0, lst.s.off * 255 / 12, 255);
        lv_draw_rect_dsc_t fd;
        lv_area_t fa = {0, VIEW_Y, LVU_W - 1, VIEW_Y + 20 - 1};
        lv_color_t top = lvu_rgb(lst.m->bg_top), foot = lvu_rgb(lst.m->bg_bot);
        lv_color_t at_nav =
            lst.m->bg_top != lst.m->bg_bot ? lv_color_mix(foot, top, (uint8_t)(VIEW_Y * 255 / AH_TINT_ROWS)) : top;
        lv_draw_rect_dsc_init(&fd);
        fd.bg_opa = LV_OPA_COVER;
        fd.bg_grad.dir = LV_GRAD_DIR_VER, fd.bg_grad.stops_count = 2;
        fd.bg_grad.stops[0].color = fd.bg_grad.stops[1].color = at_nav;
        fd.bg_grad.stops[0].frac = 0, fd.bg_grad.stops[1].frac = 255;
        fd.bg_grad.stops[0].opa = (lv_opa_t)top_opa, fd.bg_grad.stops[1].opa = 0;
        lv_draw_rect(l, &fd, &fa);
    } else if (!has_bg() && !has_tint() && lst.m->head != LVL_ART && !morph_active() && lst.s.off > folded() &&
               pinned(&y) < 0) {
        lvu_put_top_fade(l, VIEW_Y, 20, lvu_pal.bg, lst.s.off - folded(), 255);
    }
    lvu_alpha = 255;
}

static int art_side(int item) {
    int s = sec_of(item);
    return shelf_sec(s) ? PP_SHELF_ART : !in_rows() && grid_rows(s) ? LIST_ART : lst.m->side;
}

/* An item's picture on the screen; 0 when it is not in view. */
static int picture_at(int item, int *x, int *y) {
    int s, top = has_pblur() && lst.s.off > 0 && !morph_active() ? -LVU_OVER : VIEW_Y;
    if (item < 0 || item >= lst.m->count || !lst.m->side) return 0;
    s = sec_of(item);
    cell(item, x, y);
    *y += VIEW_Y - lst.s.off;
    if (!shelf_sec(s) && (lst.m->shape == LVL_ROWS || grid_rows(s))) *x = LIST_ART_X, *y += LIST_ART_Y;
    if (lst.m->shape == LVL_NAMES) *x = art_x(), *y += (LVL_LINE_H - lst.m->side) / 2;
    return *y + art_side(item) > top && *y < LVU_H;
}

int lvl_item_box(int item, int *x, int *y, int *side) {
    if (!lst.m || item < 0 || item >= lst.m->count) return 0;
    *side = art_side(item);
    return *side > 0 && picture_at(item, x, y);
}

/* The box of an item's picture alone is drawn again. */
static void redraw_cover(int item) {
    lv_area_t a;
    int x, y, side = art_side(item);
    if (!picture_at(item, &x, &y)) return;
    a.x1 = x, a.y1 = y, a.x2 = x + side - 1, a.y2 = y + side - 1;
    lv_obj_invalidate_area(lst.view, &a);
    if (has_pblur() && lst.s.off > 0 && !morph_active() && y < PBLUR_WIN_H) {
        lv_area_t top = {0, 0, LVU_W - 1, PBLUR_WIN_H - 1};
        lv_obj_invalidate_area(lst.view, &top);
    }
}

/* Its placeholder is on the screen: it fades in, unless the list moves too fast for its covers to keep up. */
void lvl_cover_ready(int item) {
    int i, to = 0, state = LVL_ART_SOON, x, y;
    unsigned now = lvu_host.now_ms();
    if (!picture_at(item, &x, &y)) return;
    redraw_cover(item);
    if (lst.blank && lst.speed <= LVL_FAST && lst.out != item + 1) lst.m->cover(item, &state);
    if (state != LVL_ART_YES) return;
    for (i = 0; i < FADES; ++i) {
        if (!lst.ready[i].item || lst.ready[i].item == item + 1) {
            to = i;
            break;
        }
        if (now - lst.ready[i].at > now - lst.ready[to].at) to = i;
    }
    if (lst.ready[to].item) redraw_cover(lst.ready[to].item - 1); /* (the oldest is at its end at once) */
    lst.ready[to].item = item + 1, lst.ready[to].at = now;
}

static void fade_step(unsigned now) {
    int i;
    for (i = 0; i < FADES; ++i)
        if (lst.ready[i].item) {
            redraw_cover(lst.ready[i].item - 1);
            if (now - lst.ready[i].at >= FADE_MS) lst.ready[i].item = 0;
        }
}

static int fading(void) {
    int i;
    for (i = 0; i < FADES; ++i)
        if (lst.ready[i].item) return 1;
    return 0;
}

static void set_opa(void *o, int32_t v) { lv_obj_set_style_opa(o, (lv_opa_t)v, 0); }

static void animate(void *o, lv_anim_exec_xcb_t set, int from, int to, int ms, lv_anim_completed_cb_t done) {
    lv_anim_t a;
    lv_anim_init(&a);
    lv_anim_set_var(&a, o);
    lv_anim_set_exec_cb(&a, set);
    lv_anim_set_values(&a, from, to);
    lv_anim_set_duration(&a, (uint32_t)ms);
    lv_anim_set_path_cb(&a, lv_anim_path_ease_out);
    lv_anim_set_completed_cb(&a, done);
    lv_anim_start(&a);
}

static void sync_mode(void);

void lvl_redraw(void) {
    if (!lvu_indev || lvu_host.view != &lvl_view) return;
    if (lst.note_text != lst.m->notes) {
        lvl_changed(1);
        return;
    }
    sync_bg();
    lst.drag = -1, lst.dropped = 0;
    lv_memzero(lst.text, sizeof lst.text);
    lv_memzero(lst.card, sizeof lst.card);
    sync_mode();
    lv_obj_invalidate(lst.view);
    if (lst.kb_top && lst.m->kb) lv_obj_invalidate(lst.kb_top);
    if (lst.kb_pad && lst.m->kb) lv_obj_invalidate(lst.kb_pad);
}

int lvl_selecting(void) { return lst.m && (lst.m->select || lst.m->seltitle); }

void lvl_drag(int *from, int *to) { *from = lst.drag, *to = lst.drop_at; }

static void light(int on);

/* A row swiped across: it follows the finger, and past the threshold a release asks for its action. */
static void set_swipe(void *o, int32_t v) {
    lv_area_t a;
    int x, y;
    (void)o;
    lst.sw_x = v;
    if (!lst.sw_item) return;
    cell(lst.sw_item - 1, &x, &y);
    y += VIEW_Y - lst.s.off;
    a.x1 = 0, a.x2 = LVU_W - 1, a.y1 = y, a.y2 = y + cell_of(sec_of(lst.sw_item - 1)) - 1;
    lv_obj_invalidate_area(lst.view, &a);
}

/* The row is in its place again. */
static void swipe_drop(void) {
    lv_anim_delete(&lst.sw_x, NULL);
    set_swipe(NULL, 0);
    lst.sw_item = lst.swiping = lst.sw_try = 0;
}

static void swiped_back(lv_anim_t *a) {
    (void)a;
    swipe_drop();
}

/* The contact so far: 1 when it is a swipe, and so not the list's to scroll. Decided once. */
static int swipe_move(int x, int y) {
    int dx = x - lst.sw_x0, dy = y - lst.sw_y0;
    if (!lst.swiping) {
        if (!lst.sw_try || lst.s.drag || LV_ABS(dx) <= SWIPE_SLOP || 2 * LV_ABS(dx) <= 3 * LV_ABS(dy)) return 0;
        light(0);
        lst.swiping = 1, lst.sw_item = lst.pressed + 1;
        lst.pressed = HIT_NONE, lst.s.down = 0;
    }
    dx -= LV_CLAMP(-SWIPE_SLOP, dx, SWIPE_SLOP);
    dx = LV_CLAMP(-SWIPE_MAX, dx, SWIPE_MAX);
    if (dx != lst.sw_x) set_swipe(NULL, dx);
    return 1;
}

static void swipe_release(int released) {
    if (released && LV_ABS(lst.sw_x) >= SWIPE_PX)
        lvu_ask(lst.sw_x > 0 ? LVL_SWIPE_RIGHT : LVL_SWIPE_LEFT, lst.sw_item - 1);
    lst.swiping = 0;
    animate(&lst.sw_x, set_swipe, lst.sw_x, 0, SWIPE_BACK_MS, swiped_back);
}

/* The motion. */
/* The list stands at pos: redrawn when that is another pixel, with the small title and the shade under the navbar. */
static void settle(void) {
    int gone = lst.m->seltitle || lst.m->head == LVL_COMPACT || lst.s.off >= collapse_at();
    if (lst.s.off != lst.drawn) {
        lst.drawn = lst.s.off;
        lv_obj_invalidate(lst.view);
    }
    if (gone != lst.collapsed) {
        lst.collapsed = gone;
        animate(lst.small, set_opa, lv_obj_get_style_opa(lst.small, 0), gone ? 255 : 0, 150, NULL);
    }
    if (lst.pblur) lv_obj_set_hidden(lst.pblur, !(has_pblur() && lst.s.off > 0 && !morph_active()));
    if (has_bg() && lst.s.off <= 0) amb_pblur_invalidate();
}

static void go_to(int off) {
    lvu_scroll_to(&lst.s, off);
    settle();
}

static void set_zoom(void *o, int32_t v) {
    (void)o;
    lst.zoom = v;
    redraw_cover(lst.zoom_item - 1);
}

/* The pressed thing lights up: a row or a pill takes a fill, a grid's cover shrinks. */
static void light(int on) {
    if (on == lst.lit || (on && lst.m->select)) return;
    lst.lit = on;
    if (lst.pressed <= HIT_PILL || (lst.pressed >= 0 && row_item(lst.pressed))) {
        lv_obj_invalidate(lst.view);
        return;
    }
    if (on && lst.zoom_item != lst.pressed + 1) {
        redraw_cover(lst.zoom_item - 1); /* (one still on its way back) */
        lst.zoom_item = lst.pressed + 1, lst.zoom = 0;
    }
    animate(&lst.zoom, set_zoom, lst.zoom, on ? 256 : 0, SHRINK_MS, NULL);
}

/* Select mode's reorder: a press on a row's grip lifts it; it follows the finger and the others stand aside. */
static void lift_move(void) {
    int s = sec_of(lst.drag), lo = sec_first(s), hi = sec_end(s) - 1;
    int y = lst.fy - lst.grab - VIEW_Y + lst.s.off - body_y(s) + lst.pitch / 2;
    lst.drop_at = LV_CLAMP(lo, lo + y / lst.pitch, hi);
    lv_obj_invalidate(lst.view);
}

static int grip(int x, int y) {
    int cx, cy;
    if (lst.m->select != 2 || lst.pressed < 0 || x < SG_HANDLE_X || x >= SG_HANDLE_X + SG_HANDLE_W) return 0;
    if (text_of(lst.pressed)->flags & LVL_ROW_NOHANDLE) return 0;
    cell(lst.pressed, &cx, &cy);
    lst.drag = lst.drop_at = lst.pressed, lst.dropped = 0;
    lst.fy = y, lst.grab = y - (cy + VIEW_Y - lst.s.off);
    lst.pressed = HIT_NONE, lst.s.down = 0;
    lv_obj_invalidate(lst.view);
    return 1;
}

static void lift_run(unsigned dt) {
    int d = 0;
    if (lst.drag < 0 || lst.dropped) return;
    if (lst.fy < VIEW_Y + SCROLL_EDGE) d = -(int)dt / 2;
    if (lst.fy > LVU_H - SG_BAR_H - SCROLL_EDGE) d = (int)dt / 2;
    d = LV_CLAMP(0, lst.s.off + d, lst.s.end);
    if (d == lst.s.off) return;
    lvu_scroll_to(&lst.s, d);
    lift_move();
}

static void morph_sync(void);

static int row_ask(int a, lv_point_t p) {
    if (lst.m->select) return LVL_MARK;
    if (card_sec(sec_of(a))) {
        int cx, cy, ry;
        const card_t *cd = card_of(a);
        cell(a, &cx, &cy);
        ry = p.y - VIEW_Y + lst.s.off - cy - card_pill_y(a);
        if (lst.m->tail != LVL_BARE && ry >= -8 && ry <= PS_PILL_H + 8) {
            if (p.x >= PS_DOTS_CX - PS_DOTS_HIT / 2) return LVL_DOTS;
            if (cd->pill_w && p.x >= PS_CELL_X - 4 && p.x <= PS_CELL_X + cd->pill_w + 12) return LVL_ITEM_PILL;
        }
    } else if (in_rows()) {
        const text_t *tx = text_of(a);
        if (lst.m->tail == LVL_MENU && p.x >= dots_x() - (RM_MORE_W - RM_DOTS_PX) / 2 && !(tx->flags & LVL_ROW_NODOTS))
            return LVL_DOTS;
        if (left_check_row(tx->flags, tx->glyph) && p.x < text_x()) return LVL_MARK;
    }
    return LVL_OPEN;
}

static void on_view(lv_event_t *e) {
    lv_event_code_t c = lv_event_get_code(e);
    unsigned now = lvu_host.now_ms();
    lv_point_t p;
    if (c == LV_EVENT_DELETE) {
        drop_notes();
        return;
    }
    if (c == LV_EVENT_DRAW_MAIN) {
        on_view_draw(e);
        return;
    }
    if (lst.morph.on && !lst.morph.want) return;
    if (c == LV_EVENT_PRESSED && lst.m->can_edge_pop && !lst.m->select && !(lst.m->modal && !lst.m->modal->banner) &&
        !lvm_up()) {
        lv_indev_get_point(lvu_indev, &p);
        if (p.y >= VIEW_Y && p.x < LVU_EDGE_W)
            lvu_edge_press(&lst.edge, p, now, LVU_EDGE_PENDING);
        else
            lst.edge.state = LVU_EDGE_IDLE;
    } else if (c == LV_EVENT_PRESSING && lst.edge.state) {
        lv_indev_get_point(lvu_indev, &p);
        if (lvu_edge_move(&lst.edge, p, now)) {
            lst.s.down = 0, lst.pressed = HIT_NONE, lst.pull = 0, lst.sw_try = 0;
            light(0);
        }
        if (lst.edge.state == LVU_EDGE_DRAG) {
            if (lvu_host.edge) lvu_host.edge(LV_MAX(lst.edge.dx, 0));
            return;
        }
    } else if ((c == LV_EVENT_RELEASED || c == LV_EVENT_PRESS_LOST) && lst.edge.state) {
        if (lst.edge.state == LVU_EDGE_DRAG) {
            int pop = lvu_edge_release(&lst.edge, now, c == LV_EVENT_RELEASED);
            if (pop && lst.morph.on && lst.morph.local) lst.edge_pop = 1, lst.morph.on = 0;
            if (lvu_host.edge) lvu_host.edge(pop ? -2 : -1);
            if (pop) lvu_ask(lst.m->nav && lst.m->nnav > 0 ? lst.m->nav[0].ask : LVU_BACK, 0);
            return;
        }
        lst.edge.state = LVU_EDGE_IDLE;
    }
    if (!lst.m->count && !lst.m->edit && lst.m->head != LVL_EPISODE && !lst.notes) {
        lv_indev_get_point(lvu_indev, &p);
        if (!lst.m->empty_box &&
            (lst.pressed <= HIT_PILL || (c == LV_EVENT_PRESSED && p.y >= VIEW_Y && p.y - VIEW_Y < head_end() &&
                                         pill_hit(p.x, p.y - VIEW_Y) != HIT_NONE))) {
            /* Header controls (e.g. Discover segmented tabs) stay interactive while empty or loading. */
        } else {
            if (lst.m->empty_box) {
                const lvl_empty *eb = lst.m->empty_box;
                int iy, ty, xy, py, i, hit = HIT_NONE;
                empty_box_ys(eb, &iy, &ty, &xy, &py);
                for (i = 0; i < 2 && eb->pill[i]; ++i) {
                    int y = VIEW_Y + py + i * (36 + 12);
                    if (p.x >= (LVU_W - 168) / 2 && p.x < (LVU_W + 168) / 2 && p.y >= y && p.y < y + 36)
                        hit = HIT_PILL - i;
                }
                if (c == LV_EVENT_PRESSED) {
                    lst.pressed = hit, lst.lit = hit != HIT_NONE;
                    if (lst.lit) lv_obj_invalidate(lst.view);
                } else if (c == LV_EVENT_PRESSING) {
                    int lit = hit == lst.pressed && hit != HIT_NONE;
                    if (lit != lst.lit) lst.lit = lit, lv_obj_invalidate(lst.view);
                } else if (c == LV_EVENT_RELEASED || c == LV_EVENT_PRESS_LOST) {
                    int act =
                        c == LV_EVENT_RELEASED && lst.pressed <= HIT_PILL && hit == lst.pressed ? HIT_PILL - hit : -1;
                    if (lst.lit) lv_obj_invalidate(lst.view);
                    lst.pressed = HIT_NONE, lst.lit = 0;
                    if (act >= 0) lvu_ask(LVL_PILL, act);
                }
                return;
            }
            if (lst.m->empty_ask && !lst.m->spin) {
                if (c == LV_EVENT_PRESSED)
                    set_opa(lst.none, 130);
                else if (c == LV_EVENT_RELEASED || c == LV_EVENT_PRESS_LOST)
                    set_opa(lst.none, 255);
                if (c == LV_EVENT_CLICKED) lvu_ask(lst.m->empty_ask, 0);
            }
            return;
        }
    }
    if (c != LV_EVENT_PRESSED && lst.drag >= 0 && !lst.dropped) {
        if (c == LV_EVENT_PRESSING) {
            lv_indev_get_point(lvu_indev, &p);
            if (p.y != lst.fy) lst.fy = p.y, lift_move();
        } else if (c == LV_EVENT_RELEASED && lst.drop_at != lst.drag) {
            lst.dropped = 1; /* it stays in its place until the page has the new order */
            lvu_ask(LVL_DROP, 0);
            lv_obj_invalidate(lst.view);
        } else if (c == LV_EVENT_RELEASED || c == LV_EVENT_PRESS_LOST) {
            lst.drag = -1;
            lv_obj_invalidate(lst.view);
        }
        return;
    }
    if (c == LV_EVENT_PRESSED) {
        lvm_head(NULL, NULL, NULL, 0);
        lv_indev_get_point(lvu_indev, &p);
        if (p.y < VIEW_Y) {
            lst.pressed = HIT_NONE, lst.s.down = 0, lst.pull = 0, lst.sw_try = 0;
            return;
        }
        lvu_scroll_press(&lst.s, p.y);
        lst.pull = lst.m->search && !lst.m->select && !lst.s.off && lvu_scroll_settled(&lst.s);
        lst.press_at = now;
        lst.pressed = lvu_scroll_settled(&lst.s) ? item_at(p.x, p.y - VIEW_Y) : HIT_NONE;
        if (grip(p.x, p.y)) return;
        lst.row_ask = lst.pressed >= 0 ? row_ask(lst.pressed, p) : LVL_OPEN;
        swipe_drop(); /* (one on its way back) */
        lst.sw_x0 = p.x, lst.sw_y0 = p.y;
        lst.sw_try = lst.pressed >= 0 && in_rows() && !lst.m->select && p.x >= LVU_EDGE_W && lst.m->swipe &&
                     lst.m->swipe(lst.pressed, &lst.swipes);
    }
    if (c == LV_EVENT_PRESSING) {
        lv_indev_get_point(lvu_indev, &p);
        if (swipe_move(p.x, p.y)) return;
    } else if ((c == LV_EVENT_RELEASED || c == LV_EVENT_PRESS_LOST) && lst.swiping) {
        swipe_release(c == LV_EVENT_RELEASED);
        return;
    }
    if (c == LV_EVENT_PRESSED || c == LV_EVENT_PRESSING) {
        if (!lst.s.down) return;
        lv_indev_get_point(lvu_indev, &p);
        if (lvu_scroll_move(&lst.s, p.y)) {
            light(0);
            if (lst.m->kb && lvkb_shown()) lvkb_show(0);
        }
        if (lst.s.drag) {
            if (morph_active() && lst.morph.want)
                lst.morph.p = 1.0f, lst.morph.v = 0.0f, lst.morph.rolling = 0, morph_sync();
            settle();
        } else if (lvu_touch_dragged())
            light(0); /* keep the row for a swipe that has not yet reached SWIPE_SLOP */
        else if (lst.pressed != HIT_NONE && lst.row_ask != LVL_DOTS && now - lst.press_at >= PRESS_MS)
            light(1);
    } else if (c == LV_EVENT_LONG_PRESSED) {
        if (lvu_scroll_holding(&lst.s) && !lst.m->select && lst.pressed >= 0 &&
            !(text_of(lst.pressed)->flags & LVL_ROW_NOHOLD)) {
            if (!row_item(lst.pressed)) {
                lvl_item it = {.title = "", .sub = ""};
                int state = LVL_ART_SOON;
                int s = sec_of(lst.pressed), side = shelf_sec(s) && lst.m->shelf_side ? lst.m->shelf_side : lst.m->side;
                const unsigned *px = side ? lst.m->cover(lst.pressed, &state) : NULL;
                lst.m->item(lst.pressed, &it);
                lvm_head(it.title, it.sub, px, side);
            }
            lvu_ask(LVL_HOLD, lst.pressed);
            light(0);
            lst.pressed = HIT_NONE, lst.s.down = 0;
        }
    } else if (c == LV_EVENT_RELEASED || c == LV_EVENT_PRESS_LOST) {
        int search = c == LV_EVENT_RELEASED && lst.pull && lst.m->search && lst.s.drag && -lst.s.off > PULL_PX &&
                     lvu_touch_speed() <= PULL_BACK;
        int tap = lst.s.down && lvu_scroll_release(&lst.s);
        light(0);
        if (search) {
            go_to(0);
            lst.pull = 0;
            lvu_ask(LVL_PICK, lst.m->search_id);
        }
        int hit = lst.pressed;
        lst.pressed = HIT_NONE;
        if (!tap || c != LV_EVENT_RELEASED || hit == HIT_NONE) return;
        lvu_point(&p);
        if (p.y < VIEW_Y || item_at(p.x, p.y - VIEW_Y) != hit) return;
        if (hit == HIT_ACT)
            lvu_ask(lst.m->act_ask, 0);
        else if (hit >= 0) {
            if (row_ask(hit, p) == lst.row_ask) lvu_ask(lst.row_ask, hit);
        } else if (hit == HIT_LINK)
            lvu_ask(lst.m->link_ask, 0);
        else if (hit <= HIT_SEG)
            lvu_ask(LVL_SEG, HIT_SEG - hit);
        else if (hit <= HIT_COVER)
            lvu_ask(LVL_HEAD, HIT_COVER - hit);
        else if (hit <= HIT_PILL)
            lvu_ask(LVL_PILL, HIT_PILL - hit);
    }
}

static void put_empty(void);
static void sync_kb_pad(void);

static void morph_sync(void) {
    int act = morph_active();
    int na = act ? lvu_morph_nav(lst.morph.p, lst.morph.want) : 255;
    if (lst.navbox) lv_obj_set_style_opa(lst.navbox, (lv_opa_t)na, 0), lv_obj_set_hidden(lst.navbox, na == 0);
    if (lst.collapsed && lst.small) set_opa(lst.small, na);
    if (lst.none) set_opa(lst.none, act ? lvu_morph_words(lst.morph.p) : 255);
    if (lst.hero) lv_obj_set_hidden(lst.hero, !act);
    if (lst.bg) lv_obj_set_hidden(lst.bg, !has_bg() && !has_tint() && !act);
    if (lst.pblur) lv_obj_set_hidden(lst.pblur, !(has_pblur() && lst.s.off > 0 && !act));
    lv_obj_invalidate(lv_screen_active());
}

static int morph_cover_visible(void) {
    if (lst.m->head == LVL_ART) return lst.s.off < DP_ART_H;
    if (lst.m->head == LVL_COVER) return lst.s.off < PH_COVER_Y + PH_COVER;
    if (lst.m->head == LVL_CIRCLE) return lst.s.off < AL_PHOTO_Y + AL_PHOTO_D;
    return 0;
}

int lvl_morph_close(void) {
    if (!lst.morph.on || lst.morph.done) return 0;
    if (lst.morph.want) {
        lst.morph.want = 0, lst.morph.rolling = 1, lst.morph.still = !morph_cover_visible();
        lst.s.coast = lst.s.down = lst.s.drag = 0;
        light(0);
        morph_sync();
    }
    return 1;
}

static void list_step(void) {
    unsigned now = lvu_host.now_ms(), dt = now - lst.then;
    int was = lst.s.off, bar;
    lst.then = now;
    lvd_step();
    if (dt > 64) dt = 64; /* (the screen was off, or another window was in front) */
    if (lst.morph.on && (lst.morph.p != (float)lst.morph.want || lst.morph.v != 0)) {
        if (!lst.morph.rolling) lst.morph.behind = 1000.0f / 60 - (float)dt;
        lst.morph.rolling = !lvu_morph_spring(&lst.morph.p, &lst.morph.v, &lst.morph.behind, lst.morph.want, dt);
        morph_sync();
        if (!lst.morph.want && lst.morph.p <= 0) {
            int ask = lst.morph.local ? lst.morph.back_ask : LVU_BACK;
            if (!lst.morph.done) {
                /* Keep morph.on and under alive for this tick's render so the final p=0 frame shows `under`
                 * instead of a 1-frame blank flash before the back handler swaps the level/window. */
                lst.morph.done = 1;
                if (!lst.morph.local) lvu_morph_closed = 1;
                lvu_ask(ask, 0);
            }
            return;
        }
    }
    if (lst.beat_has && !morph_active() && !lst.s.down && !lst.s.coast && !lvn_shown() && !lvd_shown()) {
        int playing = lvu_host.playing && lvu_host.playing();
        if (playing != lst.beat_on) {
            lst.beat_on = playing;
            lv_obj_invalidate_area(lst.view, &lst.beat_box);
            lvu_ambient();
        } else if (playing && now - lst.beat_at >= BEAT_MS) {
            lst.beat_at = now, ++lst.beat_phase;
            lv_obj_invalidate_area(lst.view, &lst.beat_box);
            lvu_ambient();
        }
    }
    if (now - lst.spin_at >= LVU_SPIN_STEP) {
        int full = (lst.m->spin && !lst.m->count) || (lst.m->line_icon && !lv_strcmp(lst.m->line_icon, "@spin")) ||
                   (has_link() && !lst.m->link_icon) || lst.spin_ring;
        if (full || lst.pending) {
            lst.spin_at = now;
            if (full)
                lv_obj_invalidate(lst.view);
            else
                lv_obj_invalidate_area(lst.view, &lst.spin_box);
            lvu_ambient();
        }
    }
    fade_step(now);
    if (lst.m->kb) {
        int kh;
        lvkb_step(dt);
        kh = lvkb_bar_h();
        if (kh != lst.kb_h) {
            lst.kb_h = kh;
            sync_kb_pad();
            lst.s.end = LV_MAX(lst.content + kh - VIEW_H, 0);
            if (!lst.s.drag && !lst.s.coast && lst.s.off > lst.s.end) go_to(lst.s.end);
            put_empty();
            lv_obj_invalidate(lst.view);
        }
        if (lvkb_moving()) lv_obj_invalidate(lst.kb_pad), lv_obj_invalidate(lst.kb_top);
    }
    lift_run(dt);
    if (lst.rm.on) {
        unsigned ms;
        float way = lst.rm.ghost_x + (float)LVU_W;
        int going = 0;
        if (way > 2.0f) {
            for (ms = dt; ms; --ms) {
                lst.rm.ghost_v -= RM_SPRING * RM_SPRING * way + 2.0f * RM_SPRING * lst.rm.ghost_v;
                way += lst.rm.ghost_v;
            }
            if (way <= 2.0f || (LV_ABS(way) <= 0.5f && LV_ABS(lst.rm.ghost_v) <= 0.02f))
                way = 0.0f, lst.rm.ghost_v = 0.0f;
            else
                going = 1;
            lst.rm.ghost_x = way - (float)LVU_W;
        }
        if (lst.rm.gap != 0.0f || lst.rm.gap_v != 0.0f) {
            for (ms = dt; ms; --ms) {
                lst.rm.gap_v -= RM_SPRING * RM_SPRING * lst.rm.gap + 2.0f * RM_SPRING * lst.rm.gap_v;
                lst.rm.gap += lst.rm.gap_v;
            }
            if (LV_ABS(lst.rm.gap) <= 0.5f && LV_ABS(lst.rm.gap_v) <= 0.02f)
                lst.rm.gap = 0.0f, lst.rm.gap_v = 0.0f;
            else
                going = 1;
        }
        lst.s.end = LV_MAX(lst.content + (int)(lst.rm.gap + 0.5f) + (lst.m->kb ? lvkb_bar_h() : 0) - VIEW_H, 0);
        if (!lst.s.down && lst.s.off > lst.s.end) lvu_scroll_to(&lst.s, lst.s.end);
        if (!going) lst.rm.on = 0;
        lv_obj_invalidate(lst.view);
    }
    lvu_scroll_step(&lst.s, dt), settle();
    if (dt)
        lst.speed = lst.s.coast  ? LV_ABS((int)(lst.s.v * 1000))
                    : lst.s.drag ? LV_ABS((lst.s.off - was) * 1000 / (int)dt)
                                 : 0;
    if (lst.s.drag) lst.speed = (int)(LV_ABS(lvu_touch_speed()) * 1000) + 1;
    bar = lvu_scroll_bar(&lst.s);
    if (bar != lst.bar) {
        lv_area_t a = {LVU_W - 5, VIEW_Y, LVU_W - 1, LVU_H - 1};
        lst.bar = bar;
        lv_obj_invalidate_area(lst.view, &a);
    }
}

static int list_moving(void) {
    return lvd_moving() || lst.morph.rolling || lst.s.drag || lst.s.coast || lst.entry || lvm_moving() ||
           lv_anim_get(&lst.zoom, NULL) || lv_anim_get(&lst.bend, NULL) || lst.swiping ||
           lv_anim_get(&lst.sw_x, NULL) || lv_anim_get(&lst.shape_opa, NULL) || fading() ||
           (lst.drag >= 0 && !lst.dropped) || lv_anim_get(&lst.slide, NULL) || lst.rm.on ||
           lst.edge.state == LVU_EDGE_DRAG || (lst.m->kb && lvkb_moving());
}

/* The list's own animations are on its state, which another model takes over. */
static void stop_anims(void) {
    lv_anim_delete(&lst.zoom, NULL);
    lv_anim_delete(&lst.bend, NULL);
    lv_anim_delete(&lst.slide, NULL);
    lv_anim_delete(&lst.shape_opa, NULL);
    lst.shape_opa = 255;
    lst.edge.state = LVU_EDGE_IDLE;
    lst.rm.on = lst.rm.pend = 0, lst.rm.gap = lst.rm.gap_v = 0.0f;
    swipe_drop();
}

/* The rail: one entry a section (a decade in the Year order); the finger's entry in the bubble, the list at its section.
 * The letters near the finger bend away from it, and the bubble goes up and down with it. */
static int rail_top(void) { return lv_obj_get_y(lst.rail) + lst.rail_pad; } /* the first entry, on the screen */

/* How far left the entry whose middle is at y stands: BEND at the finger, none four entries away. */
static int bent(int y) {
    int mid = lst.rail_pitch / 2, last = rail_top() + (lst.m->nrail - 1) * lst.rail_pitch + mid;
    int d = LV_ABS(y - LV_CLAMP(rail_top() + mid, lst.finger_y, last)), reach = 4 * lst.rail_pitch, q;
    if (d >= reach || !lst.bend) return 0;
    q = 256 - d * d * 256 / (reach * reach);
    return (BEND * lst.bend * (q * q >> 8) + 32768) >> 16;
}

static void set_bend(void *o, int32_t v) {
    (void)o;
    lst.bend = v;
    lv_obj_invalidate(lst.rail);
}
static void on_rail(lv_event_t *e) {
    lv_event_code_t c = lv_event_get_code(e);
    int n = lst.m->nrail, i, x, y;
    char t[8];
    lv_point_t p;
    if (c == LV_EVENT_REFR_EXT_DRAW_SIZE) {
        lv_event_set_ext_draw_size(e, BEND + 8); /* (a bent letter is left of the touch column) */
        return;
    }
    if (!n) return;
    if (c == LV_EVENT_DRAW_MAIN) {
        lv_layer_t *l = lv_event_get_layer(e);
        for (i = 0; i < n; ++i) {
            int left;
            y = rail_top() + i * lst.rail_pitch;
            left = bent(y + lst.rail_pitch / 2);
            lst.m->rail_text(i, t);
            x = lvu_text_w(t, 12);
            if (lst.entry == i + 1) {
                int w = LV_MAX(x + 9, SG_RAIL_DISC);
                lvu_put_fill(l, LV_MIN(SG_RAIL_CX - w / 2, LVU_W - w) - left, y + (lst.rail_pitch - SG_RAIL_DISC) / 2,
                             w, SG_RAIL_DISC, lvu_pal.rail_disc, 255, SG_RAIL_DISC / 2);
            }
            lvu_put_text(l, t, LV_MIN(SG_RAIL_CX - 20, LVU_W - 20 - x / 2 - 1) - left, y, 40, lst.rail_pitch, 12,
                         lst.entry == i + 1 ? lvu_pal.bg : lvu_pal.rail, LV_TEXT_ALIGN_CENTER, 1);
        }
        return;
    }
    if (c == LV_EVENT_PRESSED || c == LV_EVENT_PRESSING) {
        lv_indev_get_point(lvu_indev, &p);
        if (!lst.entry || lst.finger_y != p.y) {
            lv_anim_delete(&lst.bend, NULL);
            lst.finger_y = p.y;
            set_bend(NULL, 256);
            lv_obj_set_y(lst.bubble, LV_CLAMP(LVU_NAV_H, p.y - SG_BUBBLE / 2, LVU_H - SG_BUBBLE));
        }
        i = LV_CLAMP(0, (p.y - rail_top()) / lst.rail_pitch, n - 1);
        if (lst.entry == i + 1) return;
        lst.entry = i + 1;
        lst.m->rail_text(i, t);
        lv_label_set_text(lst.letter, t);
        x = t[1] ? SG_BUBBLE_PX_YEAR : SG_BUBBLE_PX;
        lv_obj_set_style_text_font(lst.letter, lvu_font_of((unsigned)x), 0);
        lv_obj_set_height(lst.letter, lvu_font_of((unsigned)x)->line_height);
        lv_obj_set_y(lst.letter, (SG_BUBBLE - lvu_font_of((unsigned)x)->line_height) / 2);
        lv_anim_delete(lst.bubble, NULL);
        lv_obj_set_hidden(lst.bubble, 0);
        set_opa(lst.bubble, 255);
        lv_obj_invalidate(lst.rail);
        go_to(lst.secy[lst.m->rail[i]]);
    } else if (c == LV_EVENT_RELEASED || c == LV_EVENT_PRESS_LOST) {
        lst.entry = 0;
        animate(&lst.bend, set_bend, lst.bend, 0, RELAX_MS, NULL);
        animate(lst.bubble, set_opa, 255, 0, 200, NULL);
    }
}

static void fit_rail(void) {
    int n = lst.m->nrail, top = LV_MAX(LVU_NAV_H, VIEW_Y);
    int room = LVU_H - top - (lst.m->select ? SG_BAR_H : 0), h;
    lv_obj_set_hidden(lst.rail, !n);
    if (!n) return;
    /* Keep every section reachable between Select All and the toolbar, even with # and all 26 letters. */
    lst.rail_pitch = LV_MIN(SG_RAIL_PITCH, room / n);
    lst.rail_pad = LV_MIN(SG_RAIL_PAD, (room - n * lst.rail_pitch) / 2);
    h = n * lst.rail_pitch + 2 * lst.rail_pad;
    lv_obj_set_height(lst.rail, h);
    lv_obj_set_y(lst.rail, top + (room - h) / 2);
}

/* The page. */
static void on_nav(int ask) {
    if (lst.morph.on && ask == lst.morph.back_ask && lvl_morph_close()) return;
    if (lst.morph.on && !lst.morph.want) return;
    lvu_ask(ask, 0);
}

static void put_title(void) { /* the navbar's */
    char name[128];
    const char *t = lst.m->seltitle ? lst.m->seltitle : lst.m->title;
    lvu_fit(name, sizeof name, t, 20, lst.m->title_end - NAV_TITLE_X - 4);
    lv_obj_set_width(lst.small, lst.m->title_end - NAV_TITLE_X);
    lv_label_set_text(lst.small, name);
}

static void put_empty(void) {
    int spin = lst.m->spin && !lst.m->count;
    int top = LV_MAX(VIEW_Y + lst.head_h, VIEW_Y), bot = LVU_H - (lst.m->kb ? lvkb_bar_h() : 0);
    lv_label_set_text_static(lst.none, lst.m->empty);
    set_opa(lst.none, 255);
    lv_obj_set_y(lst.none, spin        ? (top + bot) / 2 + 12
                           : lst.m->kb ? (top + bot) / 2 - 12
                                       : LV_MAX(235, VIEW_Y + lst.head_h + 24));
    lv_obj_set_hidden(lst.none, lst.m->count != 0 || !*lst.m->empty || lst.m->empty_box != NULL);
}

/* Embedded LVGL keyboard overlay (pinned search capsule or 2-row form + sliding keyboard pad). */
static void sync_kb_pad(void) {
    int kh = lst.m->kb ? lvkb_bar_h() : 0;
    if (!lst.kb_pad) return;
    lv_obj_set_hidden(lst.kb_pad, kh <= 0);
    if (kh > 0) {
        lv_obj_set_pos(lst.kb_pad, 0, LVU_H - kh);
        lv_obj_set_size(lst.kb_pad, LVU_W, kh);
        lv_obj_invalidate(lst.kb_pad);
    }
}

static void on_kb_top(lv_event_t *e) {
    lv_event_code_t c = lv_event_get_code(e);
    lv_point_t p;
    if (!lst.m->kb) return;
    if (c == LV_EVENT_DRAW_MAIN) {
        lv_layer_t *l = lv_event_get_layer(e);
        lvu_put_fill(l, 0, LVU_NAV_H, LVU_W, top_bar_h(), lvu_pal.bg, 255, 0);
        if (lst.m->form) {
            const lvl_form *f = lst.m->form;
            int y0 = LVU_NAV_H + 6, i;
            lvu_put_fill(l, 12, y0, 296, 96, lvu_pal.surface, 255, 12);
            lvu_put_fill(l, 24, y0 + 48, 272, 1, lvu_pal.hair, 255, 0);
            for (i = 0; i < 2; ++i) {
                int ry = y0 + i * 48;
                if (i == f->active)
                    lvkb_draw_field(l, 12, ry + 6, 296, 36, 12, 236, 7);
                else {
                    const char *t = f->val[i] && *f->val[i] ? f->val[i] : f->hint[i];
                    char fit[160];
                    lvu_fit(fit, sizeof fit, t ? t : "", 18, 260);
                    lvu_put_text(l, fit, 24, ry, 260, 48, 18, f->val[i] && *f->val[i] ? lvu_pal.text : lvu_pal.text2,
                                 LV_TEXT_ALIGN_LEFT, 1);
                }
            }
        } else {
            lvu_put_glass(l, 12, LVU_NAV_H + 6, 296, 36, 18, lvu_host.light ? 236 : 204, 0, 0, 12, 2,
                          lvu_host.light ? 24 : 56);
            lvkb_draw_field(l, 12, LVU_NAV_H + 6, 296, 36, 36, 224, 7);
        }
        return;
    }
    if (c != LV_EVENT_PRESSED && c != LV_EVENT_PRESSING && c != LV_EVENT_RELEASED && c != LV_EVENT_PRESS_LOST) return;
    lvu_point(&p);
    if (lst.m->form) {
        int a = lst.m->form->active, y0 = LVU_NAV_H + 6, ay = y0 + a * 48 + 6;
        if (c == LV_EVENT_PRESSED) {
            int r = (p.y - y0) >= 48 ? 1 : 0;
            lst.form_hit = r != a && p.y >= y0 && p.y < y0 + 96 ? r + 1 : 0;
            if (!lst.form_hit) lvkb_touch(LVU_DOWN, p.x, p.y, 12, ay, 296, 36, 12, 236);
        } else if (c == LV_EVENT_PRESSING) {
            if (!lst.form_hit) lvkb_touch(LVU_MOVE, p.x, p.y, 12, ay, 296, 36, 12, 236);
        } else {
            int hit = lst.form_hit - 1;
            lst.form_hit = 0;
            if (hit >= 0) {
                if (c == LV_EVENT_RELEASED && p.y >= y0 && p.y < y0 + 96 && ((p.y - y0) >= 48 ? 1 : 0) == hit)
                    lvu_ask(LVL_FORM, hit);
            } else if (c == LV_EVENT_RELEASED)
                lvkb_touch(LVU_UP, p.x, p.y, 12, ay, 296, 36, 12, 236);
            else
                lvkb_cancel();
        }
    } else {
        if (c == LV_EVENT_PRESS_LOST)
            lvkb_cancel();
        else
            lvkb_touch(c == LV_EVENT_PRESSED    ? LVU_DOWN
                       : c == LV_EVENT_PRESSING ? LVU_MOVE
                                                : LVU_UP,
                       p.x, p.y, 12, LVU_NAV_H + 6, 296, 36, 36, 224);
    }
    lv_obj_invalidate(lst.kb_top);
    if (lst.kb_pad) lv_obj_invalidate(lst.kb_pad);
}

static void on_kb_pad(lv_event_t *e) {
    lv_event_code_t c = lv_event_get_code(e);
    lv_point_t p;
    if (!lst.m->kb) return;
    if (c == LV_EVENT_REFR_EXT_DRAW_SIZE) {
        lv_event_set_ext_draw_size(e, 72);
        return;
    }
    if (c == LV_EVENT_DRAW_MAIN) {
        lvkb_draw(lv_event_get_layer(e));
        return;
    }
    if (c != LV_EVENT_PRESSED && c != LV_EVENT_PRESSING && c != LV_EVENT_RELEASED && c != LV_EVENT_PRESS_LOST) return;
    lvu_point(&p);
    if (c == LV_EVENT_PRESS_LOST)
        lvkb_cancel();
    else
        lvkb_touch(c == LV_EVENT_PRESSED    ? LVU_DOWN
                   : c == LV_EVENT_PRESSING ? LVU_MOVE
                                            : LVU_UP,
                   p.x, p.y, 0, -100, 0, 0, 0, lst.m->form ? 236 : 224);
    lv_obj_invalidate(lst.kb_pad);
    lv_obj_invalidate(lst.kb_top);
}

/* Select mode's chrome: the navbar's capsule and the bar at the foot, which rises as the rows move right. */
static void toolbar_up(void) {
    int word = lst.m && lst.m->bar_word[0], v = word ? 256 : lst.slide;
    lv_obj_set_y(lst.toolbar, LVU_H - SG_BAR_H * v / 256 + (SG_BAR_H - BAR_H) / 2);
    lv_obj_set_hidden(lst.toolbar, !v || !lst.m || (!word && !lst.m->bar[0].up));
}

static void set_slide(void *o, int32_t v) {
    (void)o;
    lst.slide = v;
    toolbar_up();
    lv_obj_invalidate(lst.view);
}

static int tools(void) { return lst.m->bar_word[0] ? 1 + (lst.m->bar_word[1] != NULL) : lst.m->bar[1].up ? 2 : 1; }

/* Where pill k starts in the bar; tool_x(tools()) is its width. */
static int tool_x(int k) {
    int i, x = 0;
    for (i = 0; i < k; ++i) x += lst.m->bar_word[0] ? lvu_text_w(lst.m->bar_word[i], 17) + 2 * BAR_PAD : BAR_W;
    return x;
}

static void on_toolbar(lv_event_t *e) {
    lv_event_code_t c = lv_event_get_code(e);
    lv_area_t a;
    lv_point_t p;
    int k;
    if (c == LV_EVENT_REFR_EXT_DRAW_SIZE) {
        lv_event_set_ext_draw_size(e, 20);
        return;
    }
    lv_obj_get_coords(lst.toolbar, &a);
    if (c == LV_EVENT_DRAW_MAIN) {
        lv_layer_t *l = lv_event_get_layer(e);
        int n = tools();
        lvu_put_glass(l, a.x1, a.y1, tool_x(n), BAR_H, BAR_H / 2, lvu_host.light ? 236 : 216, 0, 0, 12, 3,
                      lvu_host.light ? 26 : 56);
        for (k = 0; k < n && lst.m->bar_word[0]; ++k) {
            int on = lst.m->bar_on >> k & 1, x = a.x1 + tool_x(k), w = tool_x(k + 1) - tool_x(k);
            if (on && lst.tool == k + 1)
                lvu_put_fill(l, x + 3, a.y1 + 3, w - 6, BAR_H - 6, lvu_host.light ? 0x000000 : 0xFFFFFF,
                             lvu_host.light ? 18 : 36, BAR_H / 2 - 3);
            lvu_put_text(l, lst.m->bar_word[k], x, a.y1, w, BAR_H, 17, on ? lvu_pal.text : lvu_pal.text3,
                         LV_TEXT_ALIGN_CENTER, 1);
        }
        for (k = 0; k < n && !lst.m->bar_word[0] && lst.m->bar[k].up; ++k) {
            const lvl_tool *t = &lst.m->bar[k];
            int on = lst.m->bar_on >> k & 1;
            const lv_image_dsc_t *g = lvu_glyph_of(on ? t->up : t->off);
            if (on && lst.tool == k + 1)
                lvu_put_fill(l, a.x1 + k * BAR_W + BAR_W / 2 - 18, a.y1 + BAR_H / 2 - 18, 36, 36,
                             lvu_host.light ? 0x000000 : 0xFFFFFF, lvu_host.light ? 18 : 36, 18);
            if (g)
                lvu_put_image(l, g, a.x1 + k * BAR_W + (BAR_W - (int)g->header.w) / 2,
                              a.y1 + (BAR_H - (int)g->header.h) / 2, 256, 255);
        }
        return;
    }
    if (c != LV_EVENT_PRESSED && c != LV_EVENT_RELEASED && c != LV_EVENT_PRESS_LOST) return;
    lv_indev_get_point(lvu_indev, &p);
    k = tools() > 1 && p.x - a.x1 >= tool_x(1);
    if (c == LV_EVENT_PRESSED)
        lst.tool = k + 1;
    else {
        if (c == LV_EVENT_RELEASED && lst.tool == k + 1 && (lst.m->bar_on >> k & 1) && p.y >= a.y1 && p.y <= a.y2)
            lvu_ask(LVL_BAR, k);
        lst.tool = 0;
    }
    lv_obj_invalidate(lst.toolbar);
}

static void on_selall(lv_event_t *e) {
    lv_event_code_t c = lv_event_get_code(e);
    lv_area_t a;
    if (c == LV_EVENT_REFR_EXT_DRAW_SIZE) {
        lv_event_set_ext_draw_size(e, 20);
        return;
    }
    lv_obj_get_coords(lst.selall, &a);
    if (c == LV_EVENT_PRESSED || c == LV_EVENT_RELEASED || c == LV_EVENT_PRESS_LOST) lv_obj_invalidate(lst.selall);
    if (c == LV_EVENT_CLICKED) lvu_ask(LVL_SELALL, 0);
    if (c != LV_EVENT_DRAW_MAIN || !lst.m->selall) return;
    lvu_put_glass(lv_event_get_layer(e), a.x1, a.y1, a.x2 - a.x1 + 1, SG_SELALL_H, SG_SELALL_H / 2,
                  lvu_host.light ? 236 : 216, lv_obj_has_state(lst.selall, LV_STATE_PRESSED), 0, 12, 3,
                  lvu_host.light ? 26 : 56);
    lvu_put_text(lv_event_get_layer(e), lst.m->selall, a.x1, a.y1, a.x2 - a.x1 + 1, SG_SELALL_H, 17, lvu_pal.text,
                 LV_TEXT_ALIGN_CENTER, 1);
}

#define MODAL_W 280
#define MODAL_H 178
#define MODAL_Y 136
#define MODAL_R 30
#define MODAL_CANCEL_Y (MODAL_Y + 128)

int lvl_shade(void) {
    return lvu_indev && lst.m && lst.m->modal && !lst.m->modal->banner && lst.modal && !lv_obj_is_hidden(lst.modal)
               ? (lvu_host.light ? 112 : 130)
               : 0;
}

static void on_pbar_draw(lv_event_t *e) {
    const lvl_modal *md = lst.m ? lst.m->modal : NULL;
    lv_layer_t *l = lv_event_get_layer(e);
    int pct, fw;
    if (!md || !md->banner) return;
    pct = LV_CLAMP(0, md->pct, 1000);
    fw = pct * LVU_W / 1000;
    if (fw < 24) fw = 24;
    lvu_put_fill(l, 0, LVU_NAV_H, LVU_W, 3, lvu_pal.hair, 200, 0);
    lvu_put_fill(l, 0, LVU_NAV_H, fw, 3, lvu_accent(lvu_host.light ? 0x1C1C1E : 0xFFFFFF), 255, 0);
}

static void on_nav_title(lv_event_t *e) {
    (void)e;
    if (lst.s.off > 0) lvu_scroll_top(&lst.s);
}

static void set_shape_opa(void *p, int32_t v) {
    (void)p;
    lst.shape_opa = (int)v;
    if (lst.view) lv_obj_invalidate(lst.view);
}

static int modal_cancel_hit(int x, int y) {
    int px = (LVU_W - MODAL_W) / 2;
    return x >= px && x < px + MODAL_W && y >= MODAL_CANCEL_Y && y < MODAL_Y + MODAL_H;
}

static void on_modal(lv_event_t *e) {
    lv_event_code_t c = lv_event_get_code(e);
    const lvl_modal *md = lst.m ? lst.m->modal : NULL;
    if (!md) return;
    if (c == LV_EVENT_COVER_CHECK) {
        if (lvu_freeze_ready(&lst.modal)) lvu_cover(e);
        return;
    }
    if (c == LV_EVENT_DRAW_MAIN) {
        lv_layer_t *l = lv_event_get_layer(e);
        int px = (LVU_W - MODAL_W) / 2, py = MODAL_Y;
        int bx = px + 18, bw = MODAL_W - 36, by = py + 82, bh = 6;
        int pct = LV_CLAMP(0, md->pct, 1000), fw = pct * bw / 1000;
        int sopa = lvu_host.light ? 112 : 130;
        char fit[96];
        if (!lvu_freeze_ready(&lst.modal))
            lvu_freeze_capture(l, &lst.modal, 0, LVU_H);
        else
            lvu_freeze_draw_crisp(l);
        lvu_freeze_set_scrim(sopa);
        lvu_put_fill(l, 0, 0, LVU_W, LVU_H, 0x000000, sopa, 0);
        lvu_put_glass(l, px, py, MODAL_W, MODAL_H, MODAL_R, lvu_host.light ? 242 : 228, 0, 10, 18, 6,
                      lvu_host.light ? 44 : 96);
        if (md->title && *md->title) {
            lvu_fit(fit, sizeof fit, md->title, 20, bw);
            lvu_put_text(l, fit, bx, py + 18, bw, 26, 20, lvu_pal.text, LV_TEXT_ALIGN_LEFT, 1);
        }
        if (md->sub && *md->sub) {
            lvu_fit(fit, sizeof fit, md->sub, 15, bw);
            lvu_put_text(l, fit, bx, py + 48, bw, 20, 15, lvu_pal.text2, LV_TEXT_ALIGN_LEFT, 1);
        }
        lvu_put_fill(l, bx, by, bw, bh,
                     lvu_host.light ? (lvu_host.tinted && lvu_pal.accent ? lvu_pal.surface2 : 0xD8D8DF) : 0x48484A, 255,
                     3);
        if (fw > 0)
            lvu_put_fill(l, bx, by, LV_MAX(fw, bh), bh, lvu_accent(lvu_host.light ? 0x1C1C1E : 0xFFFFFF), 255, 3);
        if (md->count && *md->count)
            lvu_put_text(l, md->count, bx, py + 96, bw, 20, 15, lvu_pal.text2, LV_TEXT_ALIGN_LEFT, 1);
        {
            int lit = lst.modal_down && !md->cancelling;
            unsigned cbg = lvu_host.light ? 0x000000u : 0xFFFFFFu;
            int copa = lit ? (lvu_host.light ? 34 : 52) : (lvu_host.light ? 18 : 30);
            lvu_put_fill(l, px + 10, py + 128, MODAL_W - 20, 40, cbg, copa, 20);
        }
        if (md->cancel && *md->cancel)
            lvu_put_text(l, md->cancel, px + 18, py + 128, MODAL_W - 36, 40, 16,
                         md->cancelling ? lvu_pal.text3 : lvu_pal.text, LV_TEXT_ALIGN_CENTER, 1);
        return;
    }
    if (c == LV_EVENT_PRESSED || c == LV_EVENT_PRESSING || c == LV_EVENT_RELEASED || c == LV_EVENT_PRESS_LOST) {
        lv_point_t p;
        int hit;
        lv_indev_get_point(lvu_indev, &p);
        hit = !md->cancelling && modal_cancel_hit(p.x, p.y);
        if (c == LV_EVENT_PRESSED)
            lst.modal_down = hit;
        else if (c == LV_EVENT_PRESSING) {
            if (lst.modal_down && !hit) lst.modal_down = 0;
        } else {
            if (c == LV_EVENT_RELEASED && lst.modal_down && hit) lvu_ask(LVL_MODAL_CANCEL, 0);
            lst.modal_down = 0;
        }
        lv_obj_invalidate(lst.modal);
    }
}

/* The navbar, the capsule and the bar as the model has them now. */
static void sync_mode(void) {
    const lvl_model *m = lst.m;
    int on = m->select != 0;
    if (m->nav != lst.nav || m->nnav != lst.nnav) {
        lst.nav = m->nav, lst.nnav = m->nnav;
        lv_obj_clean(lst.navbox);
        lvu_nav_build(lst.navbox, m->nav, m->nnav, on_nav);
    }
    lv_obj_set_hidden(lst.selall, !m->selall);
    if (m->selall) {
        int w = lvu_text_w(m->selall, 17) + 2 * SG_SELALL_PAD;
        lv_obj_set_pos(lst.selall, SG_SELALL_R - w, SG_SELALL_Y);
        lv_obj_set_width(lst.selall, w);
        lv_obj_invalidate(lst.selall);
    }
    lv_obj_set_size(lst.toolbar, tool_x(tools()), BAR_H);
    lv_obj_set_x(lst.toolbar, (LVU_W - tool_x(tools())) / 2);
    toolbar_up();
    lv_obj_invalidate(lst.toolbar);
    put_title();
    if (on != lst.selecting) {
        int off = lvl_off();
        lst.selecting = on;
        lay_out();
        fit_rail();
        go_to(LV_MIN(off, lst.s.end));
        animate(&lst.slide, set_slide, lst.slide, on ? 256 : 0, SLIDE_MS, NULL);
    } else if (!lv_anim_get(&lst.slide, NULL) && lst.slide != (on ? 256 : 0)) {
        set_slide(NULL, on ? 256 : 0);
    }
    if (lst.navhit) {
        int show = m->head != LVL_ART && m->title_end > NAV_TITLE_X + 20;
        lv_obj_set_hidden(lst.navhit, !show);
        if (show) {
            lv_obj_set_pos(lst.navhit, NAV_TITLE_X, 0);
            lv_obj_set_size(lst.navhit, m->title_end - NAV_TITLE_X, LVU_NAV_H);
        }
    }
    if (lst.pbar) {
        int show = m->modal && m->modal->banner;
        lv_obj_set_hidden(lst.pbar, !show);
        if (show) lv_obj_invalidate(lst.pbar);
    }
    if (lst.modal) {
        int show = m->modal && !m->modal->banner;
        lv_obj_set_hidden(lst.modal, !show);
        if (show)
            lv_obj_invalidate(lst.modal);
        else {
            lst.modal_down = 0;
            lvu_freeze_drop(&lst.modal);
        }
    }
    settle();
}

static void list_build(void) {
    lv_obj_t *scr = lv_screen_active();
    lvu_measure(0);
    lvd_give(NULL);
    lv_indev_set_long_press_time(lvu_indev, HOLD_MS);
    lst.bg = lvu_box(scr, 0, 0, LVU_W, LVU_H);
    lv_obj_add_event_cb(lst.bg, on_bg_draw, LV_EVENT_DRAW_MAIN, NULL);
    lv_obj_set_hidden(lst.bg, 1);
    lst.view = lvu_box(scr, 0, VIEW_Y, LVU_W, VIEW_H);
    lv_obj_set_clickable(lst.view, true);
    lv_obj_add_event_cb(lst.view, on_view, LV_EVENT_ALL, NULL);
    lst.pblur = lvu_box(scr, 0, 0, LVU_W, PBLUR_WIN_H);
    lv_obj_add_event_cb(lst.pblur, on_pblur_draw, LV_EVENT_DRAW_MAIN, NULL);
    lv_obj_set_hidden(lst.pblur, 1);
    lst.hero = lvu_box(scr, 0, 0, LVU_W, LVU_H);
    lv_obj_add_event_cb(lst.hero, on_hero_draw, LV_EVENT_DRAW_MAIN, NULL);
    lv_obj_set_hidden(lst.hero, 1);
    lst.rail = lvu_box(scr, SG_RAIL_X, LVU_NAV_H, SG_RAIL_W, 10);
    lv_obj_set_clickable(lst.rail, true);
    lv_obj_add_event_cb(lst.rail, on_rail, LV_EVENT_ALL, NULL);
    lst.bubble = lvu_box(scr, BUBBLE_X, LVU_NAV_H, SG_BUBBLE, SG_BUBBLE);
    lv_obj_set_style_bg_color(lst.bubble, lvu_rgb(lvu_host.light ? lvu_pal.surface2 : lvu_ink(0x262626)), 0);
    lv_obj_set_style_bg_opa(lst.bubble, LV_OPA_COVER, 0);
    lv_obj_set_style_radius(lst.bubble, LVU_R_BUBBLE, 0);
    lv_obj_set_hidden(lst.bubble, 1);
    lst.letter = lvu_label(lst.bubble, 0, 0, SG_BUBBLE, SG_BUBBLE_PX, lvu_pal.text, LV_TEXT_ALIGN_CENTER);
    lst.navbox = lvu_box(scr, 0, 0, LVU_W, LVU_NAV_H);
    lst.nav = lst.m->nav, lst.nnav = lst.m->nnav;
    lvu_nav_build(lst.navbox, lst.nav, lst.nnav, on_nav);
    lst.small = lvu_label(scr, NAV_TITLE_X, (LVU_NAV_H - lvu_font_of(20)->line_height) / 2,
                          lst.m->title_end - NAV_TITLE_X, 20, lvu_pal.text, LV_TEXT_ALIGN_LEFT);
    lst.navhit = lvu_box(scr, NAV_TITLE_X, 0, LV_MAX(40, lst.m->title_end - NAV_TITLE_X), LVU_NAV_H);
    lv_obj_set_clickable(lst.navhit, true);
    lv_obj_add_event_cb(lst.navhit, on_nav_title, LV_EVENT_CLICKED, NULL);
    lst.pbar = lvu_box(scr, 0, LVU_NAV_H, LVU_W, 3);
    lv_obj_add_event_cb(lst.pbar, on_pbar_draw, LV_EVENT_DRAW_MAIN, NULL);
    lv_obj_set_hidden(lst.pbar, 1);
    lst.shape_opa = 255, lst.last_shape = lst.m->shape;
    put_title();
    lst.collapsed = lst.m->head == LVL_COMPACT;
    set_opa(lst.small, lst.collapsed ? 255 : 0);
    lst.none = lvu_label(scr, 16, 235, LVU_W - 32, 16, lvu_pal.text2, LV_TEXT_ALIGN_CENTER);
    lv_label_set_long_mode(lst.none, LV_LABEL_LONG_MODE_WRAP);
    lv_obj_set_height(lst.none, LV_SIZE_CONTENT);
    lst.chev = lvu_pic_of("pod_chev");
    lst.selall = lvu_box(scr, 0, SG_SELALL_Y, 1, SG_SELALL_H);
    lv_obj_set_clickable(lst.selall, true);
    lv_obj_add_event_cb(lst.selall, on_selall, LV_EVENT_ALL, NULL);
    lv_obj_set_hidden(lst.selall, 1);
    lst.toolbar = lvu_box(scr, 0, LVU_H, BAR_W, BAR_H);
    lv_obj_set_clickable(lst.toolbar, true);
    lv_obj_add_event_cb(lst.toolbar, on_toolbar, LV_EVENT_ALL, NULL);
    lv_obj_set_hidden(lst.toolbar, 1);
    if (lst.m->kb) {
        lvkb_init(lst.m->kb);
        lst.kb_h = lvkb_bar_h();
        lst.kb_top = lvu_box(scr, 0, LVU_NAV_H, LVU_W, top_bar_h());
        lv_obj_set_clickable(lst.kb_top, true);
        lv_obj_add_event_cb(lst.kb_top, on_kb_top, LV_EVENT_ALL, NULL);
        lst.kb_pad = lvu_box(scr, 0, LVU_H, LVU_W, 1);
        lv_obj_set_clickable(lst.kb_pad, true);
        lv_obj_add_event_cb(lst.kb_pad, on_kb_pad, LV_EVENT_ALL, NULL);
        sync_kb_pad();
    }
    lst.modal = lvu_box(scr, 0, 0, LVU_W, LVU_H);
    lv_obj_set_clickable(lst.modal, true);
    lv_obj_add_event_cb(lst.modal, on_modal, LV_EVENT_ALL, NULL);
    lv_obj_set_hidden(lst.modal, !lst.m->modal);
    lvd_build();
    lvm_build();
    lay_out();
    put_empty();
    sync_bg();
    fit_rail();
    if (lst.m->select) lst.selecting = 1, set_slide(NULL, 256); /* (back from a page over it: it is in already) */
    sync_mode();
    if (lst.first_off) {
        if (lst.first_off >= collapse_at()) lst.collapsed = 1, set_opa(lst.small, 255);
        go_to(lst.first_off);
    }
    if (lvu_host.morph.under && (((lst.m->head == LVL_CIRCLE || lst.m->head == LVL_COVER) && lst.m->pic) ||
                                 (lst.m->head == LVL_ART && lst.m->art && lst.m->art->pic))) {
        lst.morph.on = 1, lst.morph.want = 1, lst.morph.local = 0;
        lst.morph.back_ask = lst.m->nav && lst.m->nnav > 0 ? lst.m->nav[0].ask : LVU_BACK;
        lst.morph.x = lvu_host.morph.x, lst.morph.y = lvu_host.morph.y, lst.morph.side = lvu_host.morph.side;
        lst.morph.w = lvu_host.morph.w ? lvu_host.morph.w : lvu_host.morph.side;
        lst.morph.h = lvu_host.morph.h ? lvu_host.morph.h : lvu_host.morph.side;
        lst.morph.under = lvu_host.morph.under;
        lst.morph.p = lvu_host.morph.start_open ? 1.0f : 0.0f;
        lst.morph.rolling = !lvu_host.morph.start_open;
        lst.then = lvu_host.now_ms();
        lvu_morph_accepted = 1;
        morph_sync();
    }
}

void lvl_give(const lvl_model *m, int off) {
    amb_bg_drop();
    lvu_freeze_drop(NULL);
    drop_notes();
    lv_memzero(&lst, sizeof lst);
    lst.lines = lst.short_lines;
    lst.capacity = NOTES_INLINE;
    lst.m = m, lst.pressed = HIT_NONE, lst.first_off = off, lst.drag = -1;
}

void lvl_again(const lvl_model *m, int off) {
    stop_anims();
    lv_obj_clean(lv_screen_active());
    lvl_give(m, off);
    list_build();
}

void lvl_again_slide(const lvl_model *m, int off, int dir) {
    int d = dir ? dir : lst.edge_pop ? -1 : 0;
    lst.edge_pop = 0;
    if (d && lvu_host.slide) lvu_host.slide(d);
    lvl_again(m, off);
}

void lvl_removing(int item) {
    int cx, cy, state = LVL_ART_SOON;
    const unsigned *px;
    if (!lvu_indev || lvu_host.view != &lvl_view || !lst.m || item < 0 || item >= lst.m->count) return;
    if (!row_item(item) || card_sec(sec_of(item))) return;
    lst.rm.text = *text_of(item);
    lst.rm.has_art = 0, lst.rm.art_side = 0;
    if (lst.m->side > 0 && lst.m->side <= LIST_ART && lst.m->cover) {
        px = lst.m->cover(item, &state);
        if (px && state == LVL_ART_YES) {
            lv_memcpy(rm_px, px, (size_t)(lst.m->side * lst.m->side * 4));
            lst.rm.has_art = 1, lst.rm.art_side = lst.m->side;
        }
    }
    cell(item, &cx, &cy);
    lst.rm.ghost_y = cy;
    if (item + 1 < lst.m->count)
        cell(item + 1, &cx, &lst.rm.old_next_y);
    else
        lst.rm.old_next_y = lst.secy[sections()];
    lst.rm.old_count = lst.m->count, lst.rm.old_shape = lst.m->shape, lst.rm.old_h = cell_of(sec_of(item));
    lst.rm.item = item;
    if (lst.sw_item == item + 1 && lst.sw_x < 0) {
        lst.rm.ghost_x = (float)lst.sw_x, lst.rm.ghost_v = -0.25f, lst.rm.swiped = 1;
        swipe_drop();
    } else {
        lst.rm.ghost_x = 0.0f, lst.rm.ghost_v = -0.45f, lst.rm.swiped = 0;
    }
    lst.rm.pend = 1;
}

void lvl_morph_again(const lvl_model *m, int off, int x, int y, int side, const unsigned *under) {
    if (under && side > 0 && (m->head == LVL_CIRCLE || m->head == LVL_COVER) && m->pic && lvu_host.slide)
        lvu_host.slide(2);
    lvl_again(m, off);
    if (under && side > 0 && (m->head == LVL_CIRCLE || m->head == LVL_COVER) && m->pic) {
        lst.morph.on = 1, lst.morph.want = 1, lst.morph.local = 1, lst.morph.done = 0;
        lst.morph.still = 0;
        lst.morph.back_ask = m->nav && m->nnav > 0 ? m->nav[0].ask : LVU_BACK;
        lst.morph.x = x, lst.morph.y = y, lst.morph.side = side, lst.morph.w = side, lst.morph.h = side;
        lst.morph.under = under;
        lst.morph.p = 0.0f, lst.morph.v = 0.0f, lst.morph.rolling = 1;
        lst.then = lvu_host.now_ms();
        morph_sync();
    }
}

void lvl_morph_drop(void) {
    if (!lst.morph.on || !lst.morph.local) return;
    if (!lst.edge_pop && lvu_host.slide) lvu_host.slide(-2);
    lst.morph.on = 0, lst.morph.want = 0, lst.morph.rolling = 0, lst.morph.local = 0, lst.morph.done = 0;
    lst.morph.p = 1.0f, lst.morph.v = 0.0f, lst.morph.under = NULL;
    morph_sync();
}

/* The picture of the item that is open, on the screen; 0 when it is not in view. */
static int cover_at(int *x, int *y, int *side) {
    if (!picture_at(lst.out - 1, x, y)) return 0;
    *side = art_side(lst.out - 1);
    return 1;
}

static void back_in(void) {
    lst.out = 0;
    lv_obj_invalidate(lst.view);
}

void lvl_open(int item, const lvd_model *m) {
    lst.out = item + 1;
    lv_obj_invalidate(lst.view);
    lvd_show(m, item < 0 ? NULL : cover_at, back_in);
}

static void lvl_player(int item, const lvn_model *m) {
    lst.out = item + 1;
    lv_obj_invalidate(lst.view);
    lvn_show(m, item < 0 ? NULL : cover_at, back_in);
}

/* `keep` preserves the exact pixel offset when layout geometry is unchanged, or finds the old top item when the caller
 * changed the shape (e.g. List <-> Grid). */
void lvl_changed(int keep) {
    int old_off = lst.s.off, old_cell_h = lst.cell_h, old_per = lst.per, old_hdr = lst.hdr, old_shape = lst.last_shape;
    int kept = keep && lst.s.off > 0 && lst.s.off >= lst.head_h && lst.count;
    int a = kept ? line_at(lst.s.off + hdr_h()) : 0, x, y = 0, same_geom;
    int rm_pend = lst.rm.pend, none = !lst.count;
    if (rm_pend) lst.rm.pend = 0;
    lv_anim_delete(&lst.zoom, NULL);
    lv_anim_delete(&lst.bend, NULL);
    lv_anim_delete(&lst.slide, NULL);
    set_slide(NULL, lst.m->select ? 256 : 0);
    lv_anim_delete(&lst.shape_opa, NULL);
    lst.shape_opa = 255;
    lst.edge.state = LVU_EDGE_IDLE;
    if (!rm_pend) lst.rm.on = 0, lst.rm.gap = lst.rm.gap_v = 0.0f;
    swipe_drop();
    lst.drag = -1, lst.dropped = 0, lst.nnav = -1;
    lay_out();
    lst.last_shape = lst.m->shape;
    if (keep && old_shape && lst.m->shape != old_shape) animate(&lst.shape_opa, set_shape_opa, 40, 255, 150, NULL);
    sync_bg();
    fit_rail();
    sync_mode();
    put_empty();
    if (rm_pend && lst.m->count == lst.rm.old_count - 1 && lst.m->shape == lst.rm.old_shape) {
        int new_next_y, delta;
        if (lst.rm.item < lst.m->count)
            cell(lst.rm.item, &x, &new_next_y);
        else
            new_next_y = lst.secy[sections()];
        delta = lst.rm.old_next_y - new_next_y;
        if (delta > 0 && delta <= 200) {
            lst.rm.on = 1, lst.rm.gap_at = lst.rm.item;
            lst.rm.gap = (float)delta, lst.rm.gap_v = 0.0f;
            lst.s.end = LV_MAX(lst.content + delta + (lst.m->kb ? lvkb_bar_h() : 0) - VIEW_H, 0);
        }
    }
    same_geom = keep && old_cell_h && lst.cell_h == old_cell_h && lst.per == old_per && lst.hdr == old_hdr;
    if (same_geom) {
        y = LV_CLAMP(0, old_off, lst.s.end);
    } else if (kept) {
        if (a >= lst.m->count) a = lst.m->count - 1;
        if (a >= 0) {
            cell(a, &x, &y);
            y -= sec_hdr_h(sec_of(a)) ? sec_hdr_h(sec_of(a)) : in_rows() ? 0 : lst.gap;
        }
    }
    lst.s.moved_at = lvu_host.now_ms(); /* (the scroll bar shows) */
    lst.s.down = lst.s.drag = 0;
    go_to(same_geom || kept ? y : none ? LV_MIN(old_off, folded()) : 0);
    lv_obj_invalidate(lst.view);
}

const lvu_view lvl_view = {list_build, list_step, NULL, list_moving, NULL, lvl_player, lvl_open};
