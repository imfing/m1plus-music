/* The LVGL Queue: a layer of LVGL Now Playing with the playing track, the pills and Up Next (docs/modules/lvgl-player.md
 * "Queue"). patch/lvqueue.c is the stock side.
 *
 * One LVGL object draws the page. How far it is up is one number, que.p: a spring takes it to 1 or 0, a finger that
 * pulls the page down holds it, and the page is (1 - p) screens further down. Once it stands, Now Playing under it is
 * not drawn. Places are the AWTK Queue's (patch/offsets.inc QP_*), in content px from the top of the list.
 *
 * A press on a row's handle lifts it: it follows the finger, the rows between its place and the finger's stand one
 * pitch aside (springs, kept for the rows in view) and the list runs on near the top and bottom edges. The stock side
 * moves it at the drop and it settles into the place it got. A row swiped left past SWIPE_PX goes out, the gap below it
 * closes and the stock side removes it; the rules that tell a swipe from a scroll are the lists' (lvlist.c).
 */
#include "lvcore.h"
#include "src/misc/lv_area_private.h" /* lv_area_intersect */

#define SPRING 0.025f /* critically damped, per ms, as Now Playing's */
#define SNAP_W 0.022f /* magnetic snap-back spring to the Queue home offset */
#define PULL_SLOP 5 /* matches lvscroll.c SLOP so slow pulls in the dismiss block never lose to scrolling */
#define PRESS_MS 60 /* a row lights after this long */
#define HANDLE_MS 80 /* hold before a handle press lifts the row (fast vertical flicks scroll instead) */
#define FADE_MS 150 /* Up Next row fade-in after Shuffle reorder */
#define ROW LIST_ROW_H
#define Q_GRAB_H 26 /* top grabber bar height */
#define Q_HIST_H 34 /* sticky History / Clear title bar height */
#define Q_HIST_TAIL 18 /* History bottom tucks behind grabber at rest, leaving 12 px above Now Playing cover */
#define Q_BLOCK_Y (Q_GRAB_H + Q_HIST_H) /* first History row below sticky header */
#define Q_COVER LYQ_COVER /* the cover, title and artist stand as a row's, in the rows' columns */
#define Q_COVER_X LIST_ART_X
#define Q_COVER_Y BY(NP_ART_Y, 32) /* aligns top edge with Now Playing cover (y=28 bar, screen y=32 whole) */
#define Q_TEXT_X LIST_TEXT_X
#define Q_NP_TEXT_X BY(84, 76) /* Now Playing page 2/3 HEAD_X: where the morph takes the texts from */
#define Q_FAV_X 240 /* 32 px disc at 240..272, clear of Lyrics morph x=84..240 */
#define Q_MORE_X 278 /* 32 px disc at 278..310, right-aligned with Clear & drag handles */
#define Q_BTN_W 32
#define Q_TITLE_Y (Q_COVER_Y + LIST_TITLE_Y - LIST_ART_Y) /* 18 px, as Now Playing page 2/3 */
#define Q_TITLE_H 24
#define Q_ARTIST_Y (Q_COVER_Y + LIST_SUB_Y - LIST_ART_Y) /* 15 px, as Now Playing page 2/3 */
#define Q_ARTIST_H 20
#define Q_PILL_Y (Q_COVER_Y + 66)
#define Q_DISMISS_Y (Q_PILL_Y + SG_PILL_H + 8) /* whole upper block (grabber + Now Playing + pills) dismisses Queue */
#define Q_HEAD_Y (Q_COVER_Y + 120)
#define Q_CLEAR_UP 6 /* Clear is taller than its line */
#define Q_TOP (Q_COVER_Y + 154)
#define TEXT_N 16 /* rows whose cut texts are kept: more than can be in view */
#define ART_N 16
#define SHIFT_W 0.03f /* the rows' spring as they make room, and a dropped one's, per ms */
#define EDGE_UP 100 /* a lifted row nearer the top or the foot than this runs the list on */
#define EDGE_DOWN 70
#define EDGE_SPEED 0.6f /* px a ms at the very edge */
#define DROP_MS 500 /* the stock side answers a drop at once; it did not by now: the row goes back */
#define SWIPE_EDGE 18 /* as the lists' (lvlist.c): nearer to the left edge a contact is no swipe */
#define SWIPE_SLOP 12
#define SWIPE_PX 96

/* The page is the screen, from its top: the frame's, or lvu_over rows above it (lvn_over). */
#define VIEW (LVU_H + lvu_over)
#define TOP (-lvu_over)

enum { ON_NONE, ON_LIST, ON_PULL, ON_SORT, ON_SWIPE };
enum { H_NONE, H_BACK, H_HEAD, H_FAV, H_MORE, H_ROW, H_HANDLE, H_SHUFFLE, H_REPEAT, H_CLEAR, H_HCLEAR };

/* A row's texts, cut, as last drawn. */
typedef struct {
    int a, w, star;
    unsigned gen;
    char t[128], u[128];
} text_t;

static unsigned ghost_px[LIST_ART * LIST_ART]; /* a removed row's cover, as it leaves */

static struct {
    const lyq_model *m;
    lv_obj_t *root;
    int up, want, rolling;
    float p, v, behind;
    unsigned then, press_at, gen;
    lvu_scroll s;
    int what, hit, row, lit; /* the contact, what it began on (row: H_ROW, H_HANDLE), and whether it shows */
    int x0, y0, y1, off0; /* where it began; where a pull began; scroll offset at press */
    float p0;
    int snap; /* magnetic snap back to Queue home (que.h) */
    float snap_to, snap_v, snap_behind;
    int drawn, bar; /* the offset and the bar's opacity last drawn */
    int h; /* the block's height above the header, 0 without it: the page opens scrolled past it */
    int drag, to, grab, fy; /* the lifted row (-1 none), its place now, the finger in it and on the screen */
    int dropping; /* ... let go, the stock side not yet heard */
    unsigned drop_at;
    float scroll_left; /* px of the run at an edge not yet made */
    int land_row; /* the row on its way into its place (-1 none), from `land` px off it */
    float land, land_v;
    struct {
        int a;
        float off, v;
    } shift[TEXT_N]; /* how far rows stand aside */
    int shifting;
    int sw_try, sw_row; /* a contact that may swipe; the row that is swiped (-1 none) */
    float sw_x, sw_v; /* how far it stands left (negative) */
    int removing; /* let go past the threshold, the stock side not yet heard */
    int gone; /* a removed row's ghost is on its way out, in row gap_at's place */
    text_t ghost;
    float ghost_x, ghost_v, gap, gap_v; /* what the rows from gap_at on are still lower by */
    int gap_at;
    int fading;
    unsigned fade_at;
    char head[2][256]; /* the playing track's title and artist, cut */
    char block[200]; /* the block's heading, cut */
    text_t text[TEXT_N];
    lv_image_dsc_t art[ART_N], cover;
    int arts;
} que;

static float part(float x) { return LV_CLAMP(0.0f, x, 1.0f); }

/* ---------------------------------------------------------------------------
 * The layout.
 */
static int block_h(void) { return que.m->hist ? Q_BLOCK_Y + que.m->hist * ROW - Q_HIST_TAIL : 0; }
static int row_y(int a) { /* in content px */
    return a < 0 ? Q_BLOCK_Y + (a + que.m->hist) * ROW : que.h + Q_TOP + a * ROW;
}
static int content(void) { return que.h + Q_TOP + que.m->n * ROW + QP_BOTTOM; }
static int morph_active(void) {
    int dy;
    if (!que.up || que.p >= 1.0f || !lvn_cover_info(NULL, NULL, NULL, NULL)) return 0;
    dy = TOP + que.h + Q_COVER_Y - que.s.off;
    return dy >= TOP - 20 && dy < LVU_H;
}

int lyq_morphing(void) {
    if (!morph_active()) return 0;
    return que.s.off == que.h && lvn_in_header() ? 2 : 1;
}

static int top_y(void) {
    return morph_active() ? TOP + (int)((1 - part(que.p)) * 36.0f + 0.5f)
                          : TOP + (int)((1 - part(que.p)) * (float)VIEW + 0.5f);
} /* the page's on the screen */
static int screen_y(int c) { return top_y() + c - que.s.off; }
static int hist_vis(void) { return que.h > 0 ? LV_MAX(0, que.h - que.s.off) : 0; }
static int hist_slide(void) { return LV_CLAMP(0, hist_vis() - Q_GRAB_H, Q_HIST_H); }
static int hist_alpha(void) { return LV_CLAMP(0, (hist_vis() - Q_GRAB_H) * 255 / Q_HIST_H, 255); }

/* The "Queue" line stays under the grabber once Up Next scrolls past it: Clear in reach, and a bar to pull down. */
static int head_stuck(void) { return que.s.off - que.h > Q_HEAD_Y - Q_GRAB_H; }

/* Pull and Clear follow the same strip as it scrolls up to the grabber. */
static int on_queue_line(int sy) {
    int top = LV_MAX(Q_GRAB_H, que.h + Q_HEAD_Y - que.s.off) - Q_CLEAR_UP;
    return sy >= top && sy < top + QP_CLEAR_H;
}

int lyq_up(void) { return que.up; }
int lyq_shown(void) { return que.up ? (int)(part(que.p) * LVU_SHOWN) : 0; }

/* The rows that touch the view: the block's, then Up Next's (the header between them has none). */
int lyq_window(int *first, int *last) {
    int s = que.s.off, e = s + VIEW - 1, top = que.h + Q_TOP, hend = que.h ? que.h + Q_HIST_TAIL : 0, a, b;
    if (!que.up) return 0;
    a = s >= que.h       ? (s <= top ? 0 : (s - top) / ROW)
        : s <= Q_BLOCK_Y ? -que.m->hist
                         : (s - Q_BLOCK_Y) / ROW - que.m->hist;
    b = e < Q_BLOCK_Y ? -que.m->hist - 1
        : e < hend    ? LV_MIN((e - Q_BLOCK_Y) / ROW - que.m->hist, -1)
        : e < top     ? -1
                      : (e - top) / ROW;
    b = LV_MIN(b, que.m->n - 1);
    if (a > b) return 0;
    *first = a, *last = b;
    return 1;
}

static int total(void) { /* with a block at least a screen below it, so that the page can open at the header */
    int c = content();
    return que.h && c < que.h + VIEW ? que.h + VIEW : c;
}

static void measure(void) {
    int h = total() + (int)que.gap + (que.removing ? ROW : 0); /* (the list does not jump as it shrinks) */
    que.s.view = VIEW, que.s.end = LV_MAX(h - VIEW, 0);
}

/* ---------------------------------------------------------------------------
 * Drawing.
 */
/* Up Next rows that can be edited end at their handle. */
static int editable(int a) { return que.m->edit && a >= 0; }
static int text_end(int a) { return editable(a) ? SG_HANDLE_X : QP_TEXT_END; }

/* Where row a stands aside to while another is lifted. */
static int aside(int a) {
    if (que.drag < 0) return 0;
    if (que.drag < a && a <= que.to) return -ROW;
    return que.to <= a && a < que.drag ? ROW : 0;
}

static int shift_of(int a) {
    int k = (a % TEXT_N + TEXT_N) % TEXT_N;
    return que.shift[k].a == a ? (int)(que.shift[k].off + (que.shift[k].off < 0 ? -0.5f : 0.5f)) : aside(a);
}

static void shift_reset(void) {
    int i;
    for (i = 0; i < TEXT_N; ++i) que.shift[i].a = -0x7fffffff;
    que.shifting = 0;
}

static int lifted_y(void) { return que.fy - que.grab; } /* on the screen */

static void put_bg(lv_layer_t *l, int x, int y, int w, int h) {
    lv_area_t was = l->_clip_area, box = {x, y, x + w - 1, y + h - 1};
    if (!lv_area_intersect(&l->_clip_area, &was, &box)) {
        l->_clip_area = was;
        return;
    }
    if (amb_draw(l, 255))
        lvu_put_fill(l, x, y, w, h, lvu_host.light ? 0xFFFFFF : 0x000000, lvu_host.light ? 44 : 56, 0);
    else
        lvu_put_fill(l, x, y, w, h, lvu_pal.bg, 255, 0);
    l->_clip_area = was;
}

/* A row at (x, y): its texts, cover (or NULL) and end. */
static void put_cells(lv_layer_t *l, const text_t *text, const unsigned *art, int x, int y) {
    lv_image_dsc_t *d = &que.art[que.arts++ % ART_N];
    const lv_image_dsc_t *g;
    int end = text_end(text->a);
    if (art) {
        lvu_image_dsc(d, LIST_ART, LIST_ART, art, 1);
        lvu_put_cover(l, d, x + LIST_ART_X, y + LIST_ART_Y, LIST_ART, 255);
    }
    lvu_put_text(l, text->t, x + LIST_TEXT_X, y + LIST_TITLE_Y, end - LIST_TEXT_X, LIST_TITLE_H, 20, LVU_NP_FG,
                 LV_TEXT_ALIGN_LEFT, 1);
    lvu_put_text(l, text->u, x + LIST_TEXT_X, y + LIST_SUB_Y, end - LIST_TEXT_X, LIST_SUB_H, 16, LVU_NP_SUB,
                 LV_TEXT_ALIGN_LEFT, 1);
    if (text->star && (g = lvu_pic_of("sg_star")) != NULL)
        lvu_put_image(l, g, x + LIST_TEXT_X + text->w + FS_STAR_GAP,
                      y + LIST_TITLE_Y + (LIST_TITLE_H - FS_STAR) / 2 + FS_STAR_DY, 256 * FS_STAR / (int)g->header.w,
                      142);
    if (editable(text->a) && (g = lvu_pic_of("sg_handle")) != NULL)
        lvu_put_image(l, g, x + SG_HANDLE_X + (SG_HANDLE_W - (int)g->header.w) / 2, y + (ROW - (int)g->header.h) / 2,
                      256, 142); /* SG_HANDLE_RGB */
    if (text->a != -1)
        lvu_put_fill(l, x + LIST_TEXT_X, y + ROW - 1, QP_TEXT_END - LIST_TEXT_X, 1, LVU_NP_FG, lvu_host.light ? 24 : 28,
                     0);
}

/* Row a's texts, kept; its record is read. art: its cover. */
static const text_t *text_of(int a, const unsigned **art) {
    lyq_row r;
    text_t *t = &que.text[(a % TEXT_N + TEXT_N) % TEXT_N];
    int end = text_end(a);
    que.m->row(a, &r);
    *art = r.art;
    if (t->gen != que.gen || t->a != a) {
        t->gen = que.gen, t->a = a, t->star = r.star;
        lvu_fit(t->t, sizeof t->t, r.title, 20, end - LIST_TEXT_X - (r.star ? FS_STAR_ROOM : 0));
        lvu_fit(t->u, sizeof t->u, r.sub, 16, end - LIST_TEXT_X);
        t->w = lvu_text_w(t->t, 20);
    }
    return t;
}

static void put_row(lv_layer_t *l, int a, int y) {
    const unsigned *art;
    const text_t *t = text_of(a, &art);
    if (que.lit && que.hit == H_ROW && que.row == a)
        lvu_put_fill(l, 0, y, LVU_W, ROW - 1, LVU_NP_FG, lvu_host.light ? 22 : 34, 0);
    put_cells(l, t, art, 0, y);
}

/* The swiped row over its strip: left = Remove (red), right = Play Next (accent). */
static void put_swiped(lv_layer_t *l, int a, int y) {
    int x = (int)que.sw_x, right = x > 0;
    const lv_image_dsc_t *g = lvu_pic_of(right ? "rm_ic_next" : "pod_ic_remove_red");
    const unsigned *art;
    const text_t *t = text_of(a, &art);
    unsigned strip = right ? lvu_accent(lvu_host.light ? 0x1C1C1E : 0xFFFFFF) : lvu_pal.red;
    int gx = right ? SWIPE_PX / 2 : LVU_W - SWIPE_PX / 2;
    lvu_put_fill(l, 0, y, LVU_W, ROW - 1, strip, lvu_host.light ? 36 : 48, 0);
    if (g)
        lvu_put_image(l, g, gx - (int)g->header.w / 2, y + (ROW - (int)g->header.h) / 2, 256,
                      LV_ABS(x) >= SWIPE_PX ? 255 : 110);
    put_bg(l, x, y, LVU_W, ROW);
    put_cells(l, t, art, x, y);
}

static void put_pill(lv_layer_t *l, int x, int y, int on, int hit, const char *icon, const char *icon_on) {
    int lit = que.lit && que.hit == hit;
    unsigned fill = on ? (lvu_host.light ? (lit ? 0x3A3A3C : 0x1C1C1E) : (lit ? 0xA8A8A8 : 0xC8C8C8)) : LVU_NP_FG;
    int opa = on ? (lvu_host.light ? 220 : 210) : (lvu_host.light ? (lit ? 42 : 24) : (lit ? 64 : 38));
    const lv_image_dsc_t *g = lvu_pic_of(on ? icon_on : icon);
    lvu_put_fill(l, x, y, QP_PILL_W, SG_PILL_H, fill, opa, SG_PILL_R);
    if (g)
        lvu_put_image(l, g, x + (QP_PILL_W - (int)g->header.w) / 2, y + (SG_PILL_H - (int)g->header.h) / 2, 256, 255);
}

/* A row off the list: lifted, or settling. */
static void put_raised(lv_layer_t *l, int a, int y) {
    put_bg(l, 0, y, LVU_W, ROW - 1);
    lvu_put_fill(l, 0, y, LVU_W, ROW - 1, LVU_NP_FG, lvu_host.light ? 26 : 38, 0);
    put_row(l, a, y);
}

static int head_tw(void) {
    int right = que.m->fav >= 0 ? Q_FAV_X : que.m->more ? Q_MORE_X : 310;
    return right - Q_TEXT_X - 6;
}

/* The "Queue" line at screen y: the count, and Clear or the place in the folder. */
static void put_head(lv_layer_t *l, int y) {
    const lyq_model *m = que.m;
    int qw = lvu_text_w(m->queue_word, 20), max_w = QP_CLEAR_X - SG_HDR_X - 4;
    lvu_put_text(l, m->queue_word, SG_HDR_X, y, max_w, QP_HEAD_H, 20, LVU_NP_FG, LV_TEXT_ALIGN_LEFT, 1);
    if (m->n > 0 && qw + 12 < max_w) {
        const lv_font_t *f20 = lvu_font_of(20), *f16 = lvu_font_of(16);
        int bl20 = y + (QP_HEAD_H - f20->line_height) / 2 + f20->line_height - f20->base_line;
        int y16 = bl20 - (f16->line_height - f16->base_line);
        char cnt[16];
        lv_snprintf(cnt, sizeof cnt, "%d", m->n);
        lvu_put_text(l, cnt, SG_HDR_X + qw + 8, y16, max_w - qw - 8, f16->line_height, 16, LVU_NP_SUB,
                     LV_TEXT_ALIGN_LEFT, 1);
    }
    if (m->clear)
        lvu_put_text(l, m->clear_word, QP_CLEAR_X, y - Q_CLEAR_UP, QP_CLEAR_W, QP_CLEAR_H, 17,
                     LVU_NP_SUB | (unsigned)(que.lit && que.hit == H_CLEAR ? 135 : 0) << 24, LV_TEXT_ALIGN_RIGHT, 1);
    if (m->place)
        lvu_put_text(l, m->place, QP_CLEAR_X, y - Q_CLEAR_UP, QP_CLEAR_W, QP_CLEAR_H, 17, LVU_NP_SUB,
                     LV_TEXT_ALIGN_RIGHT, 1);
}

/* The header, its top at screen y. */
static void put_header(lv_layer_t *l, int y, int skip_cover, int skip_text) {
    const lyq_model *m = que.m;
    int tw = head_tw();
    if (!skip_cover && m->cover) {
        lvu_image_dsc(&que.cover, Q_COVER, Q_COVER, m->cover, 1);
        lvu_put_cover(l, &que.cover, Q_COVER_X, y + Q_COVER_Y, Q_COVER, 255);
    }
    if (!skip_text) {
        lvu_put_text(l, que.head[0], Q_TEXT_X, y + Q_TITLE_Y, tw, Q_TITLE_H, 18, LVU_NP_FG, LV_TEXT_ALIGN_LEFT, 1);
        lvu_put_text(l, que.head[1], Q_TEXT_X, y + Q_ARTIST_Y, tw, Q_ARTIST_H, 15, LVU_NP_SUB, LV_TEXT_ALIGN_LEFT, 1);
    }
    if (m->fav >= 0) {
        int down = que.lit && que.hit == H_FAV;
        const char *pic = down ? (m->podcast ? "np_unsave_down" : "np_unfav_down")
                               : (m->podcast ? (m->fav ? "np_save" : "np_unsave") : (m->fav ? "np_fav" : "np_unfav"));
        const lv_image_dsc_t *g = lvu_pic_of(pic);
        if (g)
            lvu_put_image(l, g, Q_FAV_X + (Q_BTN_W - (int)g->header.w) / 2,
                          y + Q_COVER_Y + (Q_COVER - (int)g->header.h) / 2, 256, 255);
    }
    if (m->more) {
        const lv_image_dsc_t *g = lvu_pic_of(que.lit && que.hit == H_MORE ? "np_more_down" : "np_more");
        if (g)
            lvu_put_image(l, g, Q_MORE_X + (Q_BTN_W - (int)g->header.w) / 2,
                          y + Q_COVER_Y + (Q_COVER - (int)g->header.h) / 2, 256, 255);
    }
    put_pill(l, QP_PILL_X0, y + Q_PILL_Y, m->shuffle, H_SHUFFLE, "sg_shuffle", "sg_shuffle_on");
    put_pill(l, QP_PILL_X1, y + Q_PILL_Y, m->repeat != 0, H_REPEAT, m->repeat == 2 ? "sg_repeat1" : "sg_repeat",
             m->repeat == 2 ? "sg_repeat1_on" : "sg_repeat_on");
    if (!head_stuck()) put_head(l, y + Q_HEAD_Y);
    if (!m->n)
        lvu_put_text(l, m->empty_word, 16, y + Q_TOP + QP_EMPTY_Y, LVU_W - 32, QP_EMPTY_H, 16, LVU_NP_SUB,
                     LV_TEXT_ALIGN_CENTER, 1);
}

/* Sticky top chrome: Now Playing's grabber, and below it the sliding History/Clear title line or, with Up
 * Next scrolled under it, the "Queue" line. */
static void put_chrome(lv_layer_t *l, int y0, int hs, int ha, int morph) {
    const lyq_model *m = que.m;
    const lv_image_dsc_t *g = lvu_pic_of(que.lit && que.hit == H_BACK ? "np_grabber_down" : "np_grabber");
    if (hs > 0 && ha > 0) {
        int hy = y0 + Q_GRAB_H - (Q_HIST_H - hs);
        unsigned tr = (unsigned)(255 - ha) << 24;
        unsigned ctr = (unsigned)(255 - (que.lit && que.hit == H_HCLEAR ? ha / 2 : ha)) << 24;
        lv_area_t was = l->_clip_area, strip = {0, y0 + Q_GRAB_H, LVU_W - 1, y0 + Q_GRAB_H + hs - 1};
        if (!morph) put_bg(l, 0, y0 + Q_GRAB_H, LVU_W, hs);
        if (lv_area_intersect(&l->_clip_area, &was, &strip)) {
            lvu_put_text(l, que.block, SG_HDR_X, hy, 310 - SG_HDR_X, QP_HEAD_H, 20, LVU_NP_FG | tr, LV_TEXT_ALIGN_LEFT,
                         1);
            if (m->history)
                lvu_put_text(l, m->clear_word, QP_CLEAR_X, hy - 6, QP_CLEAR_W, QP_CLEAR_H, 17, LVU_NP_SUB | ctr,
                             LV_TEXT_ALIGN_RIGHT, 1);
        }
        l->_clip_area = was;
    }
    if (head_stuck()) put_head(l, y0 + Q_GRAB_H);
    if (!morph) put_bg(l, 0, y0, LVU_W, Q_GRAB_H);
    if (g)
        lvu_put_image(l, g, (LVU_W - (int)g->header.w) / 2, y0 + BY(0, 2), 256, 255); /* Now Playing's, in its place */
}

void lyq_draw(lv_layer_t *l) {
    int morph = morph_active();
    int hdr = morph && que.s.off == que.h ? lvn_in_header() : 0;
    int y0 = top_y(), hs = hist_slide(), ha = hist_alpha(), first, last, a, h, y;
    int clip_top = (hdr ? TOP : y0) + Q_GRAB_H + (head_stuck() ? Q_HIST_H : hs);
    int prev_a = lvu_alpha;
    lv_area_t was = l->_clip_area, body = {0, clip_top, LVU_W - 1, LVU_H - 1};
    if (!morph) put_bg(l, 0, y0, LVU_W, LVU_H - y0);
    if (morph) lvu_alpha = prev_a * (int)(part((que.p - 0.2f) / 0.8f) * 255) / 255;
    if (lvu_alpha > 0 && lv_area_intersect(&l->_clip_area, &was, &body)) {
        if (screen_y(que.h + Q_TOP) > clip_top) put_header(l, screen_y(que.h), morph, hdr > 0);
        if (que.gone) put_cells(l, &que.ghost, ghost_px, (int)que.ghost_x, screen_y(row_y(que.gap_at)));
        if (lyq_window(&first, &last)) {
            int base_a = lvu_alpha;
            int fade_a = que.fading ? LV_CLAMP(0, (int)(lvu_host.now_ms() - que.fade_at) * 255 / FADE_MS, 255) : 255;
            for (a = LV_MAX(first - 1, -que.m->hist); a <= LV_MIN(last + 1, que.m->n - 1);
                 ++a) { /* (one may stand aside into view) */
                if (a == que.drag || a == que.land_row) continue;
                y = screen_y(row_y(a)) + shift_of(a) + (a >= 0 && a >= que.gap_at ? (int)que.gap : 0);
                if (y >= LVU_H || y + ROW <= clip_top) continue;
                lvu_alpha = a >= 0 ? base_a * fade_a / 255 : base_a;
                if (a == que.sw_row)
                    put_swiped(l, a, y);
                else {
                    if (que.gap > 0 && a >= que.gap_at) /* (it comes up over the ghost) */
                        put_bg(l, 0, y, LVU_W, ROW);
                    put_row(l, a, y);
                }
            }
            lvu_alpha = base_a;
        }
        if (que.land_row >= 0 && que.land_row < que.m->n)
            put_raised(l, que.land_row, screen_y(row_y(que.land_row)) + (int)que.land);
        if (que.drag >= 0 && que.drag < que.m->n) put_raised(l, que.drag, lifted_y());
    }
    l->_clip_area = was;
    if (lvu_alpha > 0) put_chrome(l, hdr ? TOP : y0, hs, ha, morph);
    if (!morph && que.bar && que.s.end) {
        h = LV_MAX((VIEW - 8) * VIEW / total(), 28);
        y = (VIEW - 8 - h) * LV_CLAMP(0, que.s.off, que.s.end) / que.s.end;
        lvu_put_fill(l, LVU_W - 5, y0 + 4 + y, 3, h, LVU_NP_FG, que.bar * 140 / 255, 1);
    }
    lvu_alpha = prev_a;
    if (morph) {
        int sx, sy, sside, sr;
        const lv_image_dsc_t *cov = lvn_cover_info(&sx, &sy, &sside, &sr);
        float t = part(que.p);
        int rest_y = TOP + que.h - que.s.off;
        if (hdr > 0) {
            /* from Now Playing's places: the title 0 and the artist 24 px under the cover's top, with an album -3 and 17 */
            float k = 1.0f - t;
            int dy0 = (int)(k * (float)(Q_TITLE_Y - Q_COVER_Y + (hdr == 2 ? 3 : 0)) + 0.5f);
            int dy1 = (int)(k * (float)(Q_ARTIST_Y - Q_COVER_Y - (hdr == 2 ? 17 : 24)) + 0.5f);
            int tw = head_tw(), tx = Q_TEXT_X + (int)(k * (float)(Q_NP_TEXT_X - Q_TEXT_X) + 0.5f);
            lvu_put_text(l, que.head[0], tx, rest_y + Q_TITLE_Y - dy0, tw, Q_TITLE_H, 18, LVU_NP_FG, LV_TEXT_ALIGN_LEFT,
                         1);
            lvu_put_text(l, que.head[1], tx, rest_y + Q_ARTIST_Y - dy1, tw, Q_ARTIST_H, 15, LVU_NP_SUB,
                         LV_TEXT_ALIGN_LEFT, 1);
        }
        if (cov) {
            int dx = Q_COVER_X, dy = rest_y + Q_COVER_Y;
            int cx = sx + (int)((float)(dx - sx) * t + 0.5f);
            int cy = sy + (int)((float)(dy - sy) * t + 0.5f);
            int cs = sside + (int)((float)(Q_COVER - sside) * t + 0.5f);
            int cr = sr + (int)((float)(cover_radius(Q_COVER) - sr) * t + 0.5f);
            lvu_put_cover_r(l, cov, cx, cy, cs, cr, 255);
        }
    }
}

/* ---------------------------------------------------------------------------
 * The finger.
 */
static int hit_at(int x, int y, int *row) {
    int sy = y - TOP, c = sy + que.s.off, h = c - que.h, a, hs = hist_slide();
    int clear_x = x >= QP_CLEAR_X && x < QP_CLEAR_X + QP_CLEAR_W;
    if (sy < Q_GRAB_H && x >= 60 && x < LVU_W - 60) return H_BACK;
    if (hs > Q_HIST_H / 2 && sy < Q_GRAB_H + hs) {
        if (que.m->history && clear_x) return H_HCLEAR;
        return H_NONE;
    }
    if (que.m->clear && clear_x && on_queue_line(sy)) return H_CLEAR;
    if (head_stuck() && sy < Q_GRAB_H + Q_HIST_H) return H_NONE;
    if (que.h && c < que.h + Q_HIST_TAIL) { /* the block */
        if (c < Q_BLOCK_Y) return H_NONE;
        *row = (c - Q_BLOCK_Y) / ROW - que.m->hist;
        return H_ROW;
    }
    if (h >= Q_COVER_Y && h < Q_COVER_Y + Q_COVER) {
        if (que.m->more && x >= Q_MORE_X - 3 && x < LVU_W) return H_MORE;
        if (que.m->fav >= 0 && x >= Q_FAV_X - 3 && x < (que.m->more ? Q_MORE_X - 3 : LVU_W)) return H_FAV;
        if (x >= Q_COVER_X && x < (que.m->fav >= 0 ? Q_FAV_X - 3 : que.m->more ? Q_MORE_X - 3 : 310)) return H_HEAD;
    }
    if (h >= Q_PILL_Y && h < Q_PILL_Y + SG_PILL_H) {
        if (x >= QP_PILL_X0 && x < QP_PILL_X0 + QP_PILL_W) return H_SHUFFLE;
        if (x >= QP_PILL_X1 && x < QP_PILL_X1 + QP_PILL_W) return H_REPEAT;
    }
    if (h < Q_TOP) return H_NONE;
    {
        int rel = h - Q_TOP;
        if (que.gap > 0) {
            int gtop = que.gap_at * ROW, g = (int)que.gap;
            if (rel >= gtop && rel < gtop + g) return H_NONE;
            if (rel >= gtop + g) rel -= g;
        }
        a = rel / ROW;
    }
    if (a >= que.m->n) return H_NONE;
    *row = a;
    return que.m->edit && x >= SG_HANDLE_X && x < SG_HANDLE_X + SG_HANDLE_W ? H_HANDLE : H_ROW;
}

static int same_hit(void) {
    lv_point_t p;
    int row = que.row;
    lvu_point(&p);
    return que.hit != H_NONE && hit_at(p.x, p.y, &row) == que.hit && row == que.row;
}

static void light(int on) {
    if (on == que.lit) return;
    que.lit = on;
    lv_obj_invalidate(que.root);
}

static void tap(void) {
    if (que.hit == H_BACK || que.hit == H_HEAD)
        lyq_close();
    else if (que.hit == H_FAV)
        lvu_ask(LYQ_FAV, 0);
    else if (que.hit == H_MORE)
        lvu_ask(LYQ_MORE, 0);
    else if (que.hit == H_SHUFFLE)
        lvu_ask(LYQ_SHUFFLE, 0);
    else if (que.hit == H_REPEAT)
        lvu_ask(LYQ_REPEAT, 0);
    else if (que.hit == H_CLEAR)
        lvu_ask(LYQ_CLEAR, 0);
    else if (que.hit == H_HCLEAR)
        lvu_ask(LYQ_HCLEAR, 0);
    else if (que.hit == H_ROW)
        lvu_ask(LYQ_ROW, que.row);
}

/* The handle was pressed: the row is off the list. */
static void lift(int y) {
    que.what = ON_SORT, que.s.down = 0, que.hit = H_NONE;
    que.drag = que.to = que.row, que.dropping = 0, que.land_row = -1, que.scroll_left = 0;
    que.fy = y, que.grab = y - screen_y(row_y(que.row));
    shift_reset();
    lvu_ask(LYQ_GRAB, que.row);
    lv_obj_invalidate(que.root);
}

/* From the lifted place into row a's. */
static void land(int a) {
    que.land_row = a, que.land_v = 0;
    que.land = a >= 0 ? (float)(lifted_y() - screen_y(row_y(a))) : 0;
    que.drag = -1, que.dropping = 0;
    lv_obj_invalidate(que.root);
}

int lyq_drop_to(void) { return que.to; }

void lyq_dropped(int a, int moved) {
    if (!que.up || !que.dropping) return;
    if (moved) shift_reset(); /* (the rows that stood aside have those places now) */
    land(a >= 0 && a < que.m->n ? a : -1);
    if (moved) que.shifting = 0;
}

/* The contact is a swipe: the row follows it. */
static void swipe_begin(void) {
    if (que.gone || que.gap != 0) {
        que.gone = 0, que.gap = que.gap_v = 0;
        measure();
        if (que.s.off > que.s.end) lvu_scroll_to(&que.s, que.s.end);
    }
    que.what = ON_SWIPE, que.s.down = 0, que.hit = H_NONE;
    que.sw_row = que.row, que.sw_x = que.sw_v = 0;
    light(0);
    lvu_ask(LYQ_GRAB, que.row);
}

/* Let go past the threshold: the row is kept as it looks, for its way out. */
static void swipe_remove(void) {
    const unsigned *art;
    que.ghost = *text_of(que.sw_row, &art);
    if (art) lv_memcpy(ghost_px, art, sizeof ghost_px);
    que.removing = 1, que.drop_at = lvu_host.now_ms();
    lvu_ask(LYQ_REMOVE, que.sw_row);
}

void lyq_removed(int gone) {
    if (!que.up || !que.removing) return;
    que.removing = 0;
    if (gone) {
        que.gone = 1, que.gap_at = que.sw_row, que.gap = ROW, que.gap_v = 0;
        que.ghost_x = que.sw_x, que.ghost_v = 0;
        que.sw_row = -1, que.sw_x = 0;
    }
    measure();
    lv_obj_invalidate(que.root);
}

static void on_root(lv_event_t *e) {
    lv_event_code_t c = lv_event_get_code(e);
    lv_point_t p;
    if (c == LV_EVENT_DRAW_MAIN) lyq_draw(lv_event_get_layer(e));
    if (c == LV_EVENT_COVER_CHECK && que.p >= 1) lvu_cover(e);
    if (!que.up || !que.want) return; /* (on its way out) */
    if (c == LV_EVENT_PRESSED) {
        if (que.dropping || que.removing) {
            que.what = ON_NONE;
            return;
        }
        lvu_point(&p);
        que.snap = 0, que.off0 = que.s.off;
        lvu_scroll_press(&que.s, p.y);
        que.what = ON_LIST, que.x0 = p.x, que.y0 = p.y, que.press_at = lvu_host.now_ms();
        que.hit = lvu_scroll_settled(&que.s) && que.p >= 0.97f ? hit_at(p.x, p.y, &que.row) : H_NONE;
        light(que.hit == H_BACK);
        que.sw_try = que.hit == H_ROW && editable(que.row) && p.x >= SWIPE_EDGE && que.sw_row < 0;
    } else if (c == LV_EVENT_PRESSING) {
        int dx, dy;
        lvu_point(&p);
        dx = p.x - que.x0, dy = p.y - que.y0;
        if (que.what == ON_SORT) {
            if (p.y != que.fy) que.fy = p.y, lv_obj_invalidate(que.root);
        } else if (que.what == ON_SWIPE) {
            int adj = dx > SWIPE_SLOP ? dx - SWIPE_SLOP : dx < -SWIPE_SLOP ? dx + SWIPE_SLOP : 0;
            float x = (float)LV_CLAMP(-LVU_W, adj, que.sw_row > 0 ? 128 : 0);
            if (x != que.sw_x) que.sw_x = x, lv_obj_invalidate(que.root);
        } else if (que.what == ON_LIST) {
            int sy0 = que.y0 - TOP, hs = hist_slide();
            int top_bar = Q_GRAB_H + (hs > 0 ? hs : 12);
            int in_dismiss = que.s.off <= 0 || sy0 < top_bar || (que.s.off == que.h && sy0 < Q_DISMISS_Y);
            /* With History in view the Queue line scrolls the list, even at the first row. */
            if (on_queue_line(sy0)) in_dismiss = que.s.off >= que.h;
            if (!que.s.down) return;
            if (que.hit == H_HANDLE && que.s.off <= 0 && !que.s.drag && dy >= PULL_SLOP && dy >= LV_ABS(dx)) {
                lift(p.y);
                return;
            }
            if (!que.s.drag && !que.s.caught && in_dismiss && dy >= PULL_SLOP && dy >= LV_ABS(dx)) {
                que.what = ON_PULL, que.s.down = 0, que.hit = H_NONE, que.y1 = p.y, que.p0 = que.p, que.rolling = 0;
                light(0);
                return;
            }
            if (que.sw_try && !que.s.drag &&
                ((dx < -SWIPE_SLOP && -2 * dx > 3 * LV_ABS(dy)) ||
                 (que.row > 0 && dx > SWIPE_SLOP && 2 * dx > 3 * LV_ABS(dy)))) {
                swipe_begin();
                return;
            }
            if (LV_ABS(dx) > SWIPE_SLOP) que.hit = H_NONE, light(0);
            if (in_dismiss && !que.s.drag && dy > 0) return;
            if (lvu_scroll_move(&que.s, p.y)) que.hit = H_NONE, light(0);
            if (que.hit == H_HANDLE && !que.s.drag && lvu_host.now_ms() - que.press_at >= HANDLE_MS) {
                lift(p.y);
                return;
            }
            if (que.hit != H_NONE && que.hit != H_HANDLE && lvu_host.now_ms() - que.press_at >= PRESS_MS) light(1);
        } else if (que.what == ON_PULL) {
            que.p = part(que.p0 - (float)(p.y - que.y1) / (float)VIEW), que.v = 0;
            lv_obj_invalidate(que.root);
            if (que.p < 1) {
                lvn_under(0);
                lvn_queue_morph(morph_active() ? part(que.p) : 0.0f);
            }
        }
    } else if (c == LV_EVENT_LONG_PRESSED) {
        if (que.what != ON_LIST || !lvu_scroll_holding(&que.s) || que.hit != H_ROW || !same_hit()) return;
        if (que.row < 0 ? !que.m->history : !que.m->edit) return;
        lvu_ask(LYQ_MENU, que.row);
        que.what = ON_NONE, que.hit = H_NONE, que.s.down = 0;
        light(0);
    } else if (c == LV_EVENT_RELEASED || c == LV_EVENT_PRESS_LOST) {
        if (que.what == ON_SORT) {
            if (c == LV_EVENT_RELEASED && que.to != que.drag) {
                que.dropping = 1, que.drop_at = lvu_host.now_ms();
                lvu_ask(LYQ_MOVE, que.drag);
            } else
                land(que.drag);
        } else if (que.what == ON_SWIPE) {
            if (c == LV_EVENT_RELEASED && -que.sw_x >= SWIPE_PX)
                swipe_remove();
            else if (c == LV_EVENT_RELEASED && que.sw_x >= SWIPE_PX && que.sw_row > 0) {
                int row = que.sw_row;
                que.sw_row = -1, que.sw_x = que.sw_v = 0;
                lvu_ask(LYQ_NEXT, row);
                lv_obj_invalidate(que.root);
            }
        } else if (que.what == ON_PULL) {
            float down = -lvu_touch_speed();
            que.v = -down / (float)VIEW;
            if (c == LV_EVENT_RELEASED && (down > 0.25f || (que.p < 0.75f && down > -0.1f))) lyq_close();
        } else if (que.what == ON_LIST && que.s.down) {
            if (lvu_scroll_release(&que.s) && c == LV_EVENT_RELEASED && same_hit())
                tap();
            else if (c == LV_EVENT_RELEASED && que.h > 0) {
                int land_off = lvu_scroll_landing(&que.s);
                float v = que.s.v; /* > 0: scrolling down toward Queue; < 0: scrolling up into History */
                int from_hist = que.off0 < que.h;
                int in_hist = que.s.off < que.h;
                int snap_back =
                    (in_hist && ((que.off0 >= que.h && que.h - que.s.off < 55 && v >= -0.25f) ||
                                 (v > 0.32f && land_off >= que.h - 140) || (que.h - que.s.off < 110 && v >= -0.15f) ||
                                 (land_off >= que.h - 70 && v > 0))) ||
                    (from_hist && !in_hist && que.s.off - que.h < 70 && land_off < que.h + 140);
                if (snap_back) {
                    que.s.coast = 0, que.s.v = 0;
                    que.snap = 1, que.snap_to = (float)que.h, que.snap_v = v, que.snap_behind = 0;
                }
            }
        }
        que.what = ON_NONE;
        light(0);
    }
}

/* ---------------------------------------------------------------------------
 * Rising and going.
 */
void lyq_reset(void) { lv_memzero(&que, sizeof que); }

void lyq_build(void) {
    lv_memzero(&que, sizeof que);
    que.root = lvu_box(lv_screen_active(), 0, 0, LVU_W, LVU_H);
    lv_obj_set_clickable(que.root, true);
    lv_obj_add_event_cb(que.root, on_root, LV_EVENT_ALL, NULL);
    lv_obj_set_hidden(que.root, 1);
}

static void cut_head(void) {
    int tw = head_tw();
    lvu_fit(que.head[0], sizeof que.head[0], que.m->title, 18, tw);
    lvu_fit(que.head[1], sizeof que.head[1], que.m->artist, 15, tw);
    que.block[0] = 0;
    if (que.m->hist)
        lvu_fit(que.block, sizeof que.block, que.m->head, 20, (que.m->history ? QP_CLEAR_X : 310) - SG_HDR_X);
}

void lyq_show(const lyq_model *m) {
    lv_obj_t *root = que.root;
    lv_memzero(&que, sizeof que);
    que.root = root, que.m = m;
    que.up = que.want = 1, que.then = lvu_host.now_ms(), que.gen = 1;
    que.drag = que.land_row = que.sw_row = -1;
    shift_reset();
    cut_head();
    que.h = block_h();
    measure();
    lvu_scroll_to(&que.s, que.h);
    lv_obj_set_hidden(root, 0);
    lv_obj_invalidate(root);
    lvn_queue_morph(0.0f);
}

void lyq_close(void) {
    if (!que.up || !que.want) return;
    que.want = 0, que.what = ON_NONE, que.lit = 0, que.snap = 0, que.s.coast = que.s.down = que.s.drag = 0;
    que.drag = que.land_row = que.sw_row = -1, que.dropping = que.removing = que.gone = 0;
    que.gap = 0;
    shift_reset();
    lvn_under(0);
    lvn_queue_morph(morph_active() ? part(que.p) : 0.0f);
}

void lyq_drop(void) {
    if (!que.up) return;
    que.up = 0, que.p = que.v = 0;
    lv_obj_set_hidden(que.root, 1);
    lvn_queue_morph(0.0f);
    lvn_under(0);
}

int lyq_off(void) { return que.up && que.want ? LV_CLAMP(0, que.s.off, que.s.end) : -1; }

void lyq_stand(int off) {
    if (!que.up) return;
    que.p = 1, que.v = 0, que.rolling = 0;
    if (off >= 0) lvu_scroll_to(&que.s, LV_CLAMP(0, off, que.s.end));
    que.drawn = que.s.off;
    lvn_under(1);
    lv_obj_invalidate(que.root);
}

void lyq_changed(int keep) {
    int off;
    if (!que.up) return;
    ++que.gen;
    cut_head();
    if (que.drag >= que.m->n) que.drag = -1, que.dropping = 0, shift_reset();
    if (que.to >= que.m->n) que.to = que.m->n - 1;
    if (que.land_row >= que.m->n) que.land_row = -1, que.land = que.land_v = 0;
    if (que.sw_row >= que.m->n) que.sw_row = -1, que.sw_x = que.sw_v = 0, que.removing = 0;
    if (que.gap_at > que.m->n) que.gap_at = que.m->n, que.gap = que.gap_v = 0, que.gone = 0;
    off = keep ? que.s.off - que.h : 0;
    que.h = block_h();
    off += que.h;
    measure();
    if (!que.s.down) lvu_scroll_to(&que.s, off);
    lv_obj_invalidate(que.root);
}

void lyq_redraw(void) {
    if (que.up) lv_obj_invalidate(que.root);
}

void lyq_fade(void) {
    if (!que.up) return;
    que.fading = 1, que.fade_at = lvu_host.now_ms();
    lv_obj_invalidate(que.root);
}

static int springing(void) { return que.what != ON_PULL && (que.p != (float)que.want || que.v != 0); }

/* The lifted row's place, and the list run on while it is near an edge. */
static void sort_step(unsigned dt) {
    int depth = que.fy < TOP + EDGE_UP       ? que.fy - TOP - EDGE_UP
                : que.fy > LVU_H - EDGE_DOWN ? que.fy - (LVU_H - EDGE_DOWN)
                                             : 0;
    int to, by;
    if (depth) {
        que.scroll_left += EDGE_SPEED * (float)depth / (float)(depth < 0 ? EDGE_UP : EDGE_DOWN) * (float)dt;
        by = (int)que.scroll_left, que.scroll_left -= (float)by;
        if (by) lvu_scroll_to(&que.s, LV_MAX(que.s.off + by, LV_MIN(que.s.off, que.h))); /* (not into the block) */
    }
    if (que.m->n <= 0) return;
    to = lifted_y() - screen_y(que.h + Q_TOP) + ROW / 2;
    to = LV_CLAMP(0, to < 0 ? 0 : to / ROW, que.m->n - 1);
    if (to != que.to) que.to = to, lv_obj_invalidate(que.root);
}

/* A spring to 0 by the ms: 1 while it goes. */
static int settle(float *x, float *v, unsigned dt) {
    for (; dt; --dt) {
        *v -= SHIFT_W * SHIFT_W * *x + 2 * SHIFT_W * *v;
        *x += *v;
    }
    if (LV_ABS(*x) > 0.5f || LV_ABS(*v) > 0.02f) return 1;
    *x = *v = 0;
    return 0;
}

/* The rows in view go to their places beside the lifted one; one that comes into view is there already. */
static void shift_step(unsigned dt) {
    int first, last, a, k;
    que.shifting = 0;
    if (lyq_window(&first, &last))
        for (a = LV_MAX(first - 1, 0); a <= LV_MIN(last + 1, que.m->n - 1); ++a) {
            float to = (float)aside(a), x;
            k = a % TEXT_N;
            if (que.shift[k].a != a) que.shift[k].a = a, que.shift[k].off = to, que.shift[k].v = 0;
            x = que.shift[k].off - to;
            if (x == 0 && que.shift[k].v == 0) continue;
            que.shifting |= settle(&x, &que.shift[k].v, dt);
            que.shift[k].off = to + x;
            lv_obj_invalidate(que.root);
        }
    if (que.land_row >= 0) {
        if (!settle(&que.land, &que.land_v, dt)) que.land_row = -1;
        lv_obj_invalidate(que.root);
    }
}

/* The swiped row back into its place, a removed one out, and the gap closing. */
static void swipe_step(unsigned dt) {
    if (que.removing && lvu_host.now_ms() - que.drop_at >= DROP_MS) lyq_removed(0);
    if (que.sw_row >= 0 && que.what != ON_SWIPE && !que.removing) {
        if (!settle(&que.sw_x, &que.sw_v, dt)) que.sw_row = -1;
        lv_obj_invalidate(que.root);
    }
    if (que.gone) {
        float way = que.ghost_x + LVU_W;
        if (!settle(&way, &que.ghost_v, dt) || way < 2) que.gone = 0;
        que.ghost_x = way - LVU_W;
        lv_obj_invalidate(que.root);
    }
    if (que.gap != 0) {
        settle(&que.gap, &que.gap_v, dt);
        measure();
        if (que.s.off > que.s.end && !que.s.down) lvu_scroll_to(&que.s, que.s.end);
        lv_obj_invalidate(que.root);
    }
}

void lyq_step(void) {
    unsigned t = lvu_host.now_ms(), dt = LV_MIN(t - que.then, 64), go;
    int bar;
    if (!que.up) return;
    que.then = t;
    if (springing()) {
        if (!que.rolling) que.behind = 1000.0f / 60 - (float)dt;
        que.rolling = 1;
        for (go = lvu_paced(&que.behind, dt); go; --go) {
            que.v -= SPRING * SPRING * (que.p - (float)que.want) + 2 * SPRING * que.v;
            que.p += que.v;
        }
        if (LV_ABS(que.p - (float)que.want) < 0.004f || que.p < 0) que.p = (float)que.want, que.v = 0, que.rolling = 0;
        lv_obj_invalidate(que.root);
        if (!que.want && que.p <= 0) {
            lyq_drop();
            return;
        }
        if (que.p >= 1) {
            lvn_queue_morph(0.0f);
            lvn_under(1);
        } else {
            lvn_under(0);
            lvn_queue_morph(morph_active() ? part(que.p) : 0.0f);
        }
    }
    if (que.snap) {
        for (go = lvu_paced(&que.snap_behind, dt); go; --go) {
            float d = que.s.pos - que.snap_to;
            que.snap_v -= SNAP_W * SNAP_W * d + 2 * SNAP_W * que.snap_v;
            que.s.pos += que.snap_v;
        }
        que.s.off = (int)(que.s.pos + (que.s.pos < 0 ? -0.5f : 0.5f));
        if (LV_ABS(que.s.pos - que.snap_to) < 0.5f && LV_ABS(que.snap_v) < 0.02f) {
            que.snap = 0, que.snap_v = 0;
            lvu_scroll_to(&que.s, (int)que.snap_to);
        }
        lv_obj_invalidate(que.root);
    } else
        lvu_scroll_step(&que.s, dt);
    if (que.what == ON_LIST && que.hit == H_HANDLE && !que.s.drag && t - que.press_at >= HANDLE_MS) lift(que.y0);
    if (que.fading) {
        if (t - que.fade_at >= FADE_MS) que.fading = 0;
        lv_obj_invalidate(que.root);
    }
    if (que.dropping && t - que.drop_at >= DROP_MS) land(que.drag);
    if (que.drag >= 0 && !que.dropping) sort_step(dt);
    shift_step(dt);
    swipe_step(dt);
    bar = lvu_scroll_bar(&que.s);
    if (que.s.off != que.drawn || bar != que.bar) lv_obj_invalidate(que.root);
    que.drawn = que.s.off, que.bar = bar;
}

int lyq_holding(void) {
    return que.up && (que.rolling || springing() || que.snap || que.what != ON_NONE || que.s.coast || que.dropping ||
                      que.shifting || que.land_row >= 0 || que.sw_row >= 0 || que.gone || que.gap != 0 || que.fading);
}

int lyq_moving(void) { return lyq_holding(); }
