/* What the LVGL side's pages share (patch/lvgl/lvcore.c, docs/modules/lvgl.md). */
#pragma once
#include "lvgl.h"
#include "lvpage.h"
#include "offsets.inc"

extern lvu_page lvu_host; /* what the stock side gave */
extern lv_indev_t *lvu_indev;
extern int lvu_h; /* active display height: LVU_H (450) or LVU_FS_H (480) */
extern int
    lvu_over; /* the rows above y 0 that Now Playing and the Queue have too: LVU_OVER, or 0 under the status bar */
#define BY(bar, whole) (lvu_over ? (whole) : (bar)) /* a place of theirs under the status bar, or on the whole screen */

typedef struct {
    unsigned bg; /* page canvas */
    unsigned surface; /* cards, pills, search, placeholders */
    unsigned surface2; /* secondary surfaces: edit bar, swipe strip, bubble, raised row */
    unsigned press; /* pressed list row */
    unsigned pill_down; /* pressed pill */
    unsigned pair; /* the two equal Play / Shuffle pills of a list page */
    unsigned pair_down; /* one of them pressed */
    unsigned hair; /* 1 px hairline divider */
    unsigned text; /* primary text */
    unsigned text2; /* secondary text */
    unsigned text3; /* tertiary / disabled text */
    unsigned red; /* destructive action text */
    unsigned accent; /* accent tuned for this background, or 0 for Neutral */
    unsigned rail; /* index rail letter */
    unsigned rail_disc; /* index rail active disc */
    unsigned scroll; /* scrollbar thumb */
} lvu_pal_t;

extern lvu_pal_t lvu_pal;

/* Now Playing's own foreground colours (independent of lvu_pal): crisp white/light-grey on Dark, dark ink on Light. */
#define LVU_NP_FG (lvu_host.light ? 0x111111u : 0xFFFFFFu)
#define LVU_NP_SUB (lvu_host.light ? 0x424246u : 0xC8C8C8u)

unsigned lvu_ink(unsigned rgb); /* one of the page's own dark colours, for the background and the accent in use */
#define LVU_LIT 56 /* the opacity of the accent on a pressed row over glass or a cover's colour (ACC_SHEET_A) */
unsigned lvu_accent(unsigned neutral); /* the accent, or this without one */
unsigned lvu_on_rgb(unsigned rgb); /* #141414 or #FFFFFF for readable contrast over rgb */
lv_color_t lvu_rgb(unsigned hex); /* 0xRRGGBB; the frame comes out red first (lv_conf.h) */
const lv_font_t *lvu_font_of(unsigned px); /* the stock font at a size */
#define LVU_BOLD 0x80 /* added to a size under 128: the face lvu_bold_font gave */
void lvu_bold_font(int (*glyph)(unsigned ch, unsigned size, lvu_glyph *g));
int lvu_text_w(const char *text, unsigned px);
void lvu_fit(char *out, unsigned size, const char *text, unsigned px, int w); /* cut with an ellipsis to w pixels */
/* The first line (size bytes), broken at spaces or next to CJK glyphs, keeping punctuation with its text.
 * Returns the byte offset of the rest, 0 when all of it fits. */
int lvu_break(char *one, unsigned size, const char *t, unsigned px, int w);
/* The text in up to two lines (one, two: size bytes each), broken as lvu_break does, the second cut with an ellipsis; 1 when it takes two. */
int lvu_wrap2(char *one, char *two, unsigned size, const char *t, unsigned px, int w);
void lvu_ask(int what, int arg); /* an action for the stock side, made after LVGL has returned */
void lvu_point(lv_point_t *p); /* the finger, above the frame too */
/* `draw` on the rows y -rows .. -1, which are px. */
void lvu_draw_over(unsigned *px, int rows, void (*draw)(lv_layer_t *l));
void lvu_flush_layer(lv_layer_t *l);
void lvu_ambient(void); /* in a step: what this tick draws is a small loop, which the host's timer need not follow */
void lvu_measure(int set); /* the set the next frames count in */
/* The contact now, or the last one, by the times of its own samples. */
float lvu_touch_speed(void); /* px a ms, up is positive: over its last SPEED_MS; 0 when it stood still at the end */
float lvu_touch_fling(void); /* the same for a list's momentum: none from a rested finger that shifts as it lifts */
float lvu_touch_fling_x(void); /* ... across: left is positive */
int lvu_touch_dragged(void); /* reached SC_DRAG_PX on either axis, even if the finger came back */
int lvu_touch_dy(void), lvu_touch_dx(void), lvu_touch_ms(void),
    lvu_touch_frames(void); /* the travel (up and left are positive), the time, the samples */

lv_obj_t *lvu_box(lv_obj_t *parent, int x, int y, int w, int h); /* transparent, not clickable, not scrollable */
lv_obj_t *lvu_label(lv_obj_t *parent, int x, int y, int w, unsigned px, unsigned colour, lv_text_align_t align);
/* A line of text that goes round when it is longer than its room: always to the left, a second copy behind it, its speed
 * rising and falling smoothly, its ends faded. */
typedef struct {
    lv_obj_t *o;
    char text[256];
    int w, len, off; /* its room, its length, how far it has gone */
    unsigned px, colour;
    int opa;
    lv_text_align_t align; /* of one that fits */
} lvu_roll;
void lvu_roll_build(lvu_roll *r, lv_obj_t *parent, int x, int y, int w, unsigned px, unsigned colour,
                    lv_text_align_t a);
void lvu_roll_room(lvu_roll *r, int w);
int lvu_roll_set(lvu_roll *r, const char *text); /* 1: another text, which stands at its start */
int lvu_roll_step(lvu_roll *r, unsigned ms); /* ms into a round, the rest before it included; 0: it is over */
void lvu_roll_draw(lv_layer_t *l, const lvu_roll *r, int x, int y, int h, unsigned colour, int opa);
void lvu_image_dsc(lv_image_dsc_t *d, int w, int h, const unsigned *px, int alpha);
lv_obj_t *lvu_icon(lv_obj_t *parent, const char *name, int x, int y, int w, int h); /* centred in the box; NULL: none */
void lvu_icon_set(lv_obj_t *icon, const char *name);
const lv_image_dsc_t *lvu_pic_of(const char *name); /* a theme image; name: a literal */
const lv_image_dsc_t *lvu_glyph_of(const char *name); /* bare glyph extracted from a glass button PNG */

/* The navbar's buttons; `tap` is called with `ask`. */
void lvu_nav_build(lv_obj_t *parent, const lvu_nav *n, int count, void (*tap)(int ask)); /* n: static */

/* Drawing in an object's draw event. */
void lvu_put_text(lv_layer_t *l, const char *t, int x, int y, int w, int h, unsigned px, unsigned colour,
                  lv_text_align_t align, int lines); /* one line is centred in h; the colour's top byte: transparency */
void lvu_put_fill(lv_layer_t *l, int x, int y, int w, int h, unsigned colour, int opa, int radius);
void lvu_put_top_fade(lv_layer_t *l, int y, int h, unsigned rgb, int off, int max_opa);
void lvu_put_glass(lv_layer_t *l, int x, int y, int w, int h, int radius, int opa, int pressed, int blur, int shadow_w,
                   int shadow_y, int shadow_opa);
/* Liquid Glass using 2x2 downsampled separable box blur (lvu_blur_2x) instead of full-res lv_draw_blur.
 * `buf` holds w*h + 2*(w/2)*(h/2) pixels; `dsc` points at (w, h, buf). Returns 1 when `capture` saved the composited
 * pill back into `buf` for lvu_put_glass_cached. Falls back to lvu_put_glass when frozen or without a draw_buf. */
int lvu_put_glass_2x(lv_layer_t *l, int x, int y, int w, int h, int radius, int opa, int pressed, int blur_opa,
                     int shadow_w, int shadow_y, int shadow_opa, unsigned *buf, const lv_image_dsc_t *dsc, int capture);
void lvu_put_glass_cached(lv_layer_t *l, int x, int y, int w, int h, int radius, int shadow_w, int shadow_y,
                          int shadow_opa, const lv_image_dsc_t *dsc);
extern int lvu_alpha; /* 0..255 global opacity multiplier for lvu_put_* during hero morph */
extern int lvu_morph_accepted, lvu_morph_closed;
/* A page that comes out of a picture of the one below (lvu_host.morph), p from 0 to 1: its ground is solid at MORPH_SOLID, its
 * words come from MORPH_TEXT_FROM on, MORPH_RISE px from below. */
#define MORPH_SOLID 0.55f
#define MORPH_TEXT_FROM 0.35f
#define MORPH_RISE 28
static inline int mix_i(int a, int b, float t) { return a + (int)((float)(b - a) * t + (b > a ? 0.5f : -0.5f)); }
static inline float clamp01(float x) { return LV_CLAMP(0.0f, x, 1.0f); }
int lvu_morph_spring(float *p, float *v, float *behind, int want, unsigned dt); /* 1: it is there */
void lvu_put_morph_bar(lv_layer_t *l, float p); /* the lower page's bar over the picture, as visible as that page */
int lvu_morph_words(float p); /* the opacity of what the page says */
int lvu_morph_nav(float p, int want); /* the navbar's opacity: gone early on the way back */
unsigned lvu_morph_bar(unsigned target, float p); /* the status bar on the way to the page's colour; 0 as at rest */
void lvu_put_under(lv_layer_t *l, const unsigned *under, int fx, int fy, int fside);
void lvu_put_under_rect(lv_layer_t *l, const unsigned *under, int fx, int fy, int fw, int fh);
/* A head's pills, SG_PILL_H high: the ground of a pair (glass: over a picture), and the word with its glyph (g; NULL none,
 * room: its place is kept), both in the middle; tint: the glyph in ink too. Returns the x of the glyph's place. */
void lvu_put_pair_fill(lv_layer_t *l, int x, int y, int w, int lit, int glass);
int lvu_put_pill_word(lv_layer_t *l, const char *word, const lv_image_dsc_t *g, int room, int x, int y, int w,
                      unsigned ink, int tint);
/* A pressed row, and the line under a row; over: on a picture or a cover's colour. */
void lvu_put_press(lv_layer_t *l, int x, int y, int w, int h, int over);
void lvu_put_hair(lv_layer_t *l, int x, int y, int w, int over);
/* The glass rail of Search's chips and every segmented control:LVU_RAIL_H high, the selected part's pill LVU_RAIL_PAD inside. */
#define LVU_RAIL_H 30
#define LVU_RAIL_PAD 3
void lvu_put_rail(lv_layer_t *l, int x, int y, int w);
void lvu_put_rail_pill(lv_layer_t *l, int x, int y, int w); /* y: the rail's */
void lvu_put_rail_word(lv_layer_t *l, const char *t, int x, int y, int w, int on);
void lvu_put_seg(lv_layer_t *l, int x, int y, int w, int h, const char *const *lab, int n,
                 int at); /* the rail is centred in h */
void lvu_put_image(lv_layer_t *l, const lv_image_dsc_t *src, int x, int y, int scale, int opa); /* scale: 256 is 1 */
void lvu_put_glyph(lv_layer_t *l, const lv_image_dsc_t *src, int x, int y,
                   unsigned colour); /* its shape in one colour */
void lvu_put_cover(lv_layer_t *l, const lv_image_dsc_t *src, int x, int y, int side,
                   int opa); /* a square at any size */
void lvu_put_cover_r(lv_layer_t *l, const lv_image_dsc_t *src, int x, int y, int side, int radius,
                     int opa); /* a square at any size clipped to an exact display corner radius */
void lvu_put_rect_r(lv_layer_t *l, const lv_image_dsc_t *src, int x, int y, int w, int h, int radius,
                    int opa); /* an arbitrary rectangle scaled via fast bilinear sampler and clipped to radius */
/* Three 2 px bars in a side x side box, the playing track's mark: phase steps them; below 0 they stand, low. */
void lvu_put_bars(lv_layer_t *l, int x, int y, int side, int phase, int opa);
/* Unified smooth arc loading spinner (270 deg sweep, 1000 ms/rev, rounded stroke proportional to r). */
#define LVU_SPIN_STEP 50 /* ms between ambient spinner redraws (20 FPS) */
void lvu_put_spinner(lv_layer_t *l, int cx, int cy, int r, unsigned ms, int opa);
/* Shared horizontal capsule slider (38x24 resting capsule, 42x26 pressed, 6 px track, soft shadow, thumb stays inside track). */
#define LVU_SL_W 38
#define LVU_SL_H 24
#define LVU_SL_HALF (LVU_SL_W / 2)
void lvu_put_slider(lv_layer_t *l, int x, int y, int w, int val, int min_v, int max_v, int center, int active, int opa);
/* Shared brightness sun glyph (drop_lighticon0 / drop_lighticon1, with geometric fallback). */
void lvu_put_sun(lv_layer_t *l, int cx, int cy, int big, int opa);

/* Left-edge back gesture. Cards reserve the strip until a rightward or vertical move.
 * Lists and Stats also abandon a pending gesture on a leftward move. */
#define LVU_EDGE_W 18
enum { LVU_EDGE_IDLE, LVU_EDGE_PENDING, LVU_EDGE_RESERVED, LVU_EDGE_DRAG };
typedef struct {
    int state, x0, y0, dx, prev_dx;
    unsigned ms, prev_ms;
} lvu_edge;
void lvu_edge_press(lvu_edge *e, lv_point_t p, unsigned now, int state);
int lvu_edge_move(lvu_edge *e, lv_point_t p, unsigned now); /* 1 as a drag starts */
int lvu_edge_release(lvu_edge *e, unsigned now, int released); /* 1 to pop */

/* A list's scrolling (patch/lvgl/lvscroll.c). The owner sets view and end, passes the finger on, steps it once a tick
 * and draws the content `off` px up. */
typedef struct {
    int view, end; /* the px in view, the furthest offset */
    int across; /* it goes sideways: the finger's x is passed on */
    int off; /* where it stands; below 0 and above end while it gives */
    float pos, v; /* the same, and the speed in px a ms */
    int down, drag, coast, caught,
        top_go; /* a finger is down; it drags; the list coasts; the finger stopped it; tap-to-top */
    unsigned moved_at; /* when off last changed, 0 never */
    int raw0, y0, touch_y, streak, rolling;
    float caught_v, flick_v, behind;
    float tap_v; /* px a ms, the owner's: a tap counts while the list goes slower than this */
    unsigned flick_at, still_at; /* the last flick; when a finger last moved or stopped it */
} lvu_scroll;
void lvu_scroll_to(lvu_scroll *s, int off); /* it stands there */
void lvu_scroll_top(lvu_scroll *s); /* smooth ease-out scroll back to 0 */
void lvu_scroll_press(lvu_scroll *s, int y);
int lvu_scroll_settled(const lvu_scroll *s); /* after a press: it may open what is under it */
int lvu_scroll_holding(const lvu_scroll *s); /* a press still eligible for a tap or long press */
int lvu_scroll_move(lvu_scroll *s, int y); /* 1 as a drag starts */
int lvu_scroll_release(lvu_scroll *s); /* 1 for a tap, never after a drag on either axis */
void lvu_scroll_step(lvu_scroll *s, unsigned dt);
int lvu_scroll_landing(const lvu_scroll *s); /* where it will stop */
int lvu_scroll_bar(const lvu_scroll *s); /* the scroll bar's opacity now */
unsigned lvu_paced(float *behind, unsigned dt); /* dt as whole frames of the panel; behind: what is left over */

/* Now Playing's ground (patch/lvgl/lvamb.c): the cover blurred. Without memory for it there is none (amb_ready). */
void amb_give(const unsigned *px, int side, int fade); /* the cover from now on: fades to it, or is it at once */
int amb_step(unsigned dt); /* 1: the ground changed */
int amb_dim(int dim); /* 0..256ths taken from every colour, 1: it changed */
int amb_draw(lv_layer_t *l, int opa); /* 0: there is none */
void amb_fit(void); /* lvu_over changed */
int amb_ready(void), amb_moving(void);
unsigned amb_top(void); /* its first row's colour, 0xRRGGBB */
void amb_drop(void);
/* A static full-screen blurred background (e.g. an artist's photo behind a list), independent of Now Playing's `amb`. */
void amb_bg_give(const unsigned *px, int side);
int amb_bg_draw(lv_layer_t *l);
int amb_bg_draw_opa(lv_layer_t *l, int opa);
unsigned amb_bg_at(int x, int y); /* its colour there, on the screen */
int amb_bg_ready(void);
unsigned amb_bg_top(void);
const unsigned *amb_bg_bar(void);
void amb_bg_drop(void);
/* Progressive top blur + top scrim over a scrolling blurred-bg list (window y 0..PBLUR_WIN_H-1 + status bar). */
#define PBLUR_WIN_H 66
void amb_pblur_run(lv_layer_t *l, int ramp, unsigned bar_fill, void (*draw_over)(lv_layer_t *l));
const unsigned *amb_pblur_bar(void);
unsigned amb_pblur_gen(void);
void amb_pblur_invalidate(void);
void amb_pblur_drop(void);
/* Fast 32-bit SWAR blend handler and -O2 bilinear scaler (patch/lvgl/lvfast.c). */
void lvu_fast_blend_init(void);
void lvu_scale_rect(unsigned *to, const unsigned *from, int sw, int sh, int dw, int dh);
/* Mark a full-screen custom-drawn box as opaque during LV_EVENT_COVER_CHECK (overrides lv_obj's transparent bg check). */
void lvu_cover(lv_event_t *e);
/* Shared frozen backdrop + pre-blurred glass source for menus, numpad, and progress modals (patch/lvgl/lvamb.c). */
int lvu_freeze_ready(const void *owner);
int lvu_freeze_active(void);
void lvu_freeze_set_scrim(int opa);
int lvu_freeze_scrim(void);
int lvu_freeze_capture(lv_layer_t *l, const void *owner, int y0, int h);
void lvu_freeze_draw_crisp(lv_layer_t *l);
int lvu_freeze_draw_glass_bg(lv_layer_t *l, int x, int y, int w, int h, int radius, int blur_opa);
void lvu_freeze_drop(const void *owner);
/* Fast 2x2 downsampled 3-pass separable box blur of framebuffer rect (x, y, w, h) into dst (w x h); a, b are (w/2)*(h/2) scratch. */
void lvu_blur_2x(unsigned *dst, const unsigned *fb, int pitch, int fb_w, int fb_h, int x, int y, int w, int h,
                 unsigned *a, unsigned *b);
void lve_reset(void);
void lvcf_reset(void);
void lvc_update_sync(const lvc_update_data *d, lv_obj_t *after);

/* For the rows above Now Playing: the Queue drawn there too, and hero cover morph between them. */
void lyq_draw(lv_layer_t *l);
int lyq_morphing(void);
const lv_image_dsc_t *lvn_cover_info(int *x, int *y, int *side, int *r);
int lvn_in_header(void); /* 0: cover page/idle; 1: page 2/3 2-line header; 2: page 2/3 3-line podcast header */
void lvn_queue_morph(float p);

/* The LVGL keyboard (patch/lvgl/lvkb.c). */
void lvkb_draw(lv_layer_t *l);
void lvkb_draw_field(lv_layer_t *l, int x, int y, int w, int h, int text_x, int text_w, int caret_y);

/* Now Playing's lyrics (patch/lvgl/lvlyr.c), on the page's root. Places are the screen's; x: how far right of its place it is. */
void lyv_reset(const lvn_model *m); /* a page opens */
int lyv_step(unsigned dt, int shown); /* 1: the lyrics changed their look; 2: only in lyv_box (as the line is sung) */
const lv_area_t *lyv_box(void); /* on the screen, the page at its place */
void lyv_draw(lv_layer_t *l, int x, int y, float a);
void lyv_press(int x, int y);
void lyv_move(int y); /* a vertical drag */
void lyv_release(int x, int y);
void lyv_cancel(void); /* the contact is not the lines' */
int lyv_moving(void), lyv_coasting(void);
void lyv_height(int h); /* the view grows down from LYV_Y: LYV_H beside the controls, LYV_FULL_H without them */
int lyv_bottom(void);

/* Its track information (patch/lvgl/lvinf.c), in the lyrics' view. */
void inf_reset(const lvn_model *m);
int inf_step(unsigned dt, int shown); /* 1: it changed its look */
void inf_draw(lv_layer_t *l, int x, int y, float a);
void inf_press(int y), inf_move(int y), inf_release(void), inf_cancel(void);
int inf_moving(void), inf_at_top(void);
#define LYV_FULL_H (LVU_H - LYV_Y)
#define LYV_X BY(28, 20)

/* Custom card renderers for patch/lvgl/lvcard.c (Wave 2: Battery History, Playlist Cover, Lock Wallpaper, PEQ). */
typedef void (*lvc_cust_draw_fn)(lv_layer_t *l, int x, int y, int w, int h, const lvc_item *it);
typedef int (*lvc_cust_touch_fn)(int kind, int rx, int ry, int w, int h, const lvc_item *it, int *out_sub);
void lvc_register_custom(int custom_kind, lvc_cust_draw_fn draw, lvc_cust_touch_fn touch);
unsigned lvc_card_rgb(int lit); /* a card's surface, or a pressed row's */
int lvc_over_photo(void); /* the page stands on its blurred photo (lvc_model.photo) */
void lvc_put_qr(lv_layer_t *l, int cx, int cy, const unsigned char *bits, int n, int box); /* modules in box px */
void lvc_put_wrapped(lv_layer_t *l, const char *text, int x, int y, int w, unsigned px, int line_h, unsigned colour,
                     lv_text_align_t align, int max_lines);
int lvc_tiles_step(unsigned dt); /* patch/lvgl/lvcard_tiles.c */
int lvc_tiles_moving(void);
/* Picture sub of a card of them: x on the screen, y in the card; card: it lies on a tile, not on the page. 0: none. */
int lvc_tiles_box(const lvc_item *it, int sub, int *x, int *y, int *side, int *card);
int lvc_morphing(void); /* the artist's photo is on its way: the page draws it */
void lvc_tabs_reset(void); /* patch/lvgl/lvcard_tabs.c */
void lvc_tabs_invalidate(void);
int lvc_tabs_cache_only(const lv_layer_t *l, const lvc_tabs *t, int off);
void lvc_tabs_dirty(lv_obj_t *view, const lvc_tabs *t, int off);
void lvc_tabs_draw(lv_layer_t *l, const lvc_tabs *t, int off);
/* A contact's event; 0: not the bar's. LVC_TABS_HIT + k: tab k was tapped. */
#define LVC_TABS_HIT 2
int lvc_tabs_touch(int kind, int x, int y, const lvc_tabs *t);
int lvc_tabs_step(unsigned dt, const lvc_tabs *t, int off, int end); /* 1: bar moved; 2: pill only */
int lvc_tabs_moving(void);
void lvc_tabs_box(const lvc_tabs *t, int *x, int *y, int *w, int *h); /* on the screen; w 0: it has left */
int lvc_tabs_reach(lv_area_t *a); /* a box to draw again takes the whole bar in when it touches it: it is blurred */
void lvc_peq_reset(void);
int lvc_peq_step(unsigned dt);
int lvc_peq_moving(void);
#define LYV_Y BY(78, 52) /* below the small cover's header (SMALL_Y + 44 + 6) */
/* ... down to where the stock-drawn page's view ends, its current line where that one has it */
#define LYV_H (28 + LY_VIEW_H - LYV_Y)
#define LYV_ANCHOR (28 + LY_ANCHOR - LYV_Y)
