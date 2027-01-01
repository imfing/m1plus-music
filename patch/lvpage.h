/* The pages drawn by LVGL (docs/modules/lvgl.md): what the stock side (patch/lvhost.c and a file per page) and the LVGL
 * side (patch/lvgl/lvcore.c and a file per page) share. Neither includes the other's headers: stock.h renames libc's
 * functions, lvgl.h has none of the stock names. */
#pragma once
#include "offsets.inc"

#define LVU_W 320
#define LVU_H 450
#define LVU_FS_H 480
#define LVU_NAV_H 50
#define LVU_OVER 30 /* the status bar above the page: rows -LVU_OVER .. -1, Now Playing's when it hides the bar */
#define LVU_SHOWN 256

/* Shared cover corner radius by display size (px):
 *   <= 52    -> 5  (lists, queue rows, mini bar, search, stats, lyrics/menu/podcast thumbs)
 *   64..96   -> 8  (queue header, control center, playlist picker, home pins, audiobooks, find cover, 3-col wall)
 *   144..160 -> 10 (album/playlist/podcast grids, recent shelf, detail headers)
 *   > 160    -> 12 (Now Playing)
 * Exceptions: artist avatars (circle), Cover Flow / lock screen / fullscreen idle cover (0),
 * and the tight 4-col album wall (GRID_WALL_R = 5, 71 px with 4 px gap). */
static inline int cover_radius(int side) { return side <= 52 ? 5 : side <= 96 ? 8 : side <= 160 ? 10 : 12; }

/* Shared surface corner radii (px); nested radii derive as outer - inset so curves stay concentric. */
#define LVU_R_CARD 12 /* grouped cards, charts, Daily Mix */
#define LVU_R_BUBBLE 14 /* index letter bubble */
#define LVU_R_POP 20 /* popups, modals, top-right "..." menu card */
#define LVU_R_SHEET 24 /* bottom sheets (action/player menu, numpad) */
#define LVU_R_CC 28 /* Control Center sheet */

enum { LVU_DOWN, LVU_MOVE, LVU_UP, LVU_ABORT };
enum {
    LVU_DREW = 1,
    LVU_ACT = 2,
    LVU_AMBIENT = 4
}; /* lvu_tick's result; AMBIENT: what it drew does not wake the host */
#define LVU_BACK 0 /* an action every page has (lvu_page.act); a page's own follow */
#define LVU_TOAST_ACT 254 /* action button tapped inside the floating toast (handled by lvhost.c) */

/* A glyph as the stock font has it: a w x h 8-bit mask, x right of the pen and y down from the baseline. */
typedef struct {
    int x, y, w, h, advance;
    const unsigned char *data;
} lvu_glyph;

/* A picture: R, G, B, A bytes. */
typedef struct {
    int w, h;
    const unsigned *px;
} lvu_pic;

#define LVU_LATE 16

/* What was measured: only frames drawn while something moved. Times in us. */
typedef struct {
    unsigned frames, draw_sum, draw_max; /* LVGL's part of a frame */
    unsigned gaps, gap_sum, gap_max, over20, over33; /* from one such frame to the next */
    unsigned blits, blit_sum, blit_max; /* AWTK drawing the finished frame (lvu_blit) */
    unsigned draw; /* the last frame's */
    struct {
        unsigned at, gap, draw; /* when (ms), the gap, and drawing the frame before it */
    } late[LVU_LATE]; /* the last gaps over 33 ms, a ring by over33 */
} lvu_stats;
#define LVU_STATS 2 /* a page can keep two sets apart (lvu_measure) */

/* Now Playing over a page: `item` is the page's place its cover comes out of and goes back to, -1 none (lvu_view.player). */
typedef struct lvn_model lvn_model;
typedef struct lvd_model lvd_model;

/* A page's LVGL side. */
typedef struct {
    void (*build)(void); /* its objects, on the empty black screen */
    void (*step)(void); /* before every tick's drawing */
    void (*frame)(void); /* as a frame starts to be drawn (may be NULL) */
    int (*moving)(void);
    void (*perf)(const lvu_stats *s); /* the last half second of motion (may be NULL) */
    void (*player)(int item, const lvn_model *m); /* NULL: Now Playing does not open over it */
    void (*album)(int item, const lvd_model *m); /* the same for the album page */
} lvu_view;

/* Hero cover morph across two LVGL windows: source tile rectangle and snapshot of the parked lower page. */
typedef struct {
    int x, y, side; /* source cover rectangle in screen coordinates (LVU_W x LVU_H) */
    const unsigned *under; /* 320 x 450 XRGB8888 frame of the lower page, or NULL */
    int start_open; /* 1: waking from sleep (already at p = 1; only morph back on Back) */
    int w, h; /* optional non-square source size (0: square side x side) */
    unsigned ground; /* 0xRRGGBB left where the picture was; 0: the paper */
    int tile; /* 1: the square picture of a tile, which an artist's round photo fades into */
    int bar_x, bar_y, bar_w, bar_h; /* a bar of the lower page the picture goes under; bar_w 0: none */
} lvu_morph;

/* What the stock side gives. */
typedef struct {
    const lvu_view *view;
    unsigned *fb; /* LVU_W x h pixels, `pitch` pixels a line; the caller keeps it until lvu_close */
    int pitch;
    unsigned (*now_ms)(void);
    unsigned (*now_us)(void); /* wraps: only differences are used */
    void *(*alloc)(unsigned bytes);
    void (*release)(void *p);
    int (*glyph)(unsigned ch, unsigned size, lvu_glyph *g); /* 0 found */
    void (*metrics)(unsigned size, int *ascent, int *descent); /* descent is negative */
    const lvu_pic *(*pic)(const char *name); /* a theme image, kept until the page closes; NULL: none */
    unsigned (*ink)(
        unsigned rgb); /* a colour as the palette has it (patch/palette.h): a dark one on Tinted, a pressed one */
    unsigned accent; /* dark-mode accent 0xRRGGBB; 0: Neutral */
    int accent_id; /* 0 Neutral, 1..ACC_COUNT-1 */
    int light; /* the Light background: LVGL uses its native light semantic palette */
    const char *show_word; /* translated "Show" for password fields (NULL: fallback "Show") */
    const char *hide_word; /* translated "Hide" for password fields (NULL: fallback "Hide") */
    int (*playing)(void); /* 1 while audio is actively playing (animates row equalizer bars) */
    int (*has_now)(void); /* 1 when a track or radio station is active (enables navbar Now Playing) */
    void (*slide)(int dir); /* a view in the page: +1 push, -1 pop, +3 replace; +2 / -2 its parent's snapshot only */
    void (*edge)(int x); /* interactive internal left-edge drag: >=0 px offset, -1 cancel, -2 commit pop */
    lvu_morph morph; /* non-NULL under: hero cover morph from (x, y, side) on lower page */
    int h; /* 0 or LVU_H (450 under status bar), or LVU_FS_H (480 fullscreen) */
    int tinted; /* 1: Tinted switch active (with an accent): subtle pastel surfaces in Light, washed darks in Dark */
} lvu_page;

int lvu_open(const lvu_page *page); /* 0, or -1 with nothing left behind (or another page is open) */
int lvu_morphed(void); /* 1 if the active view accepted lvu_host.morph (host skips horizontal slide-in) */
int lvu_morph_closing(void); /* 1 when close-morph reached p == 0 (host skips slide-out ghost) */
int lvu_tick(int area[4]); /* input, animations and drawing; area: x, y, w, h drawn with LVU_DREW */
void lvu_refr_now(void); /* immediately flush invalidated LVGL areas into the locked framebuffer */
int lvu_acted(int *arg); /* the action asked for in the last tick (LVU_ACT) */
void lvu_touch(int kind, int x, int y, unsigned ms); /* queued for the next tick; ms: when the finger was there */
void lvu_toast(const char *text, const char *btn, unsigned start, unsigned hold,
               unsigned gen); /* non-blocking floating pill toast on lv_layer_top(); optional clickable action button */
void lvu_volhud(int val, int max_vol, unsigned start, unsigned hold,
                unsigned gen); /* non-blocking floating volume HUD capsule on lv_layer_top() */
void lvu_volhud_hide(void); /* hide volume HUD immediately (e.g. on screen lock so unlock never flashes it) */
void lvu_blit(unsigned us); /* the time AWTK took for the last frame */
int lvu_busy(void); /* a finger is down, input or actions are queued, or something moves */
int lvu_moving(void);
const lvu_stats *lvu_stats_of(int set);
void lvu_heap(unsigned *used, unsigned *peak);
void lvu_glyph_clear(void); /* empty the cached glyph masks (e.g. after a coverage gamma switch) */
void lvu_cache_drop(void); /* free the persistent glyph cache when the last LVGL window closes */
void lvu_relight(int light, int tinted, int accent_id,
                 unsigned accent); /* live theme/palette update without tearing down the active view */
void lvu_bold_font(int (*glyph)(unsigned ch, unsigned size, lvu_glyph *g));
void lvu_close(void);
void lvu_player(int item, const lvn_model *m); /* Now Playing over the page that is up */
void lvu_album(int item, const lvd_model *m); /* and an album */
int lvu_gestures(char *line, unsigned size, int part); /* the last gestures, a line each, for the log; 0: no more */

/* The lists: patch/lvgl/lvlist.c draws them all; the page's own file on the stock side gives the model (patch/lvalbums.c). */
enum {
    LVL_COVERFLOW = LVU_BACK + 1,
    LVL_PLAYER,
    LVL_MORE, /* the navbar's "...": the answer is lvm_card */
    LVL_OPEN, /* arg: the item */
    LVL_HOLD, /* arg: the item held; the answer is lvm_sheet */
    LVL_DOTS, /* arg: the item whose "..." was tapped; the same */
    LVL_PILL, /* arg: 0 the left one, 1 the right one */
    LVL_PICK, /* arg: the id of the row taken in the card or the sheet */
    LVL_SWIPE_RIGHT, /* arg: the row swiped past the threshold */
    LVL_SWIPE_LEFT,
    LVL_MARK, /* select mode: arg the item tapped */
    LVL_SELALL,
    LVL_SELEND, /* the navbar's x or check */
    LVL_BAR, /* arg: the bottom bar's pill, 0 or 1 */
    LVL_DROP, /* a row lifted by its grip was let go (lvl_drag) */
    LVL_HEAD, /* lvl_model.edit: arg 0 the head's picture, 1 its name */
    LVL_OWN /* a page's own from here to LVL_ITEM_PILL */
};
#define LVL_SEG 56 /* segmented control tap (arg: 0 or 1) */
#define LVL_FORM 57 /* 2-row form tap on inactive row (arg: 0 or 1) */
#define LVL_ITEM_PILL 58 /* tap on an LVL_CARDS row's inline action pill (arg: item); keeps LVL_OWN = 17 */
#define LVL_MODAL_CANCEL 59 /* tap on lvl_model.modal Cancel button; below LVM_ROW (60) */
enum {
    LVL_GRID,
    LVL_ROWS,
    LVL_NAMES,
    LVL_CARDS
}; /* covers `cols` a row; LIST_ROW_H rows of a cover and two lines; one-line rows; episode cards up to PS_CELL_H */
enum { LVL_BARE, LVL_CHEVRON, LVL_MENU }; /* what a row ends with */
enum {
    LVL_TITLE,
    LVL_COVER,
    LVL_CIRCLE,
    LVL_NAME,
    LVL_ART,
    LVL_COMPACT,
    LVL_EPISODE
}; /* the head: large title; cover+name; artist circle; name alone; lvl_art; navbar-only compact; episode detail */
enum { LVL_ART_SOON, LVL_ART_YES, LVL_ART_NONE, LVL_ART_PENDING }; /* untried, decoded, absent, awaiting a server */
#define LVL_LINE_H 52 /* a row of LVL_NAMES, AR_ROW */
#define LVL_CHOICES 12

/* A row's own end and hold (lvl_item.flags): a chevron whatever the list's tail, the now-playing wave, no long press,
 * a grey title, no "...". */
enum { LVL_ROW_CHEVRON = 1, LVL_ROW_WAVE = 2, LVL_ROW_NOHOLD = 4, LVL_ROW_DIM = 8, LVL_ROW_NODOTS = 16 };
#define LVL_ROW_OFF 32 /* a server's row that cannot play: both lines grey */
/* At the row's end: a plus, a tick in a circle, or a select mark (lvl_model.mark: 0 no, 1 yes, 2 some). */
enum { LVL_ROW_PLUS = 64, LVL_ROW_ADDED = 128, LVL_ROW_CHECK = 256 };
/* Plain left-aligned row (See All), local-file dot, filled inline pill, played check badge, no reorder handle. */
enum {
    LVL_ROW_PLAIN = 512,
    LVL_ROW_LOCAL = 1024,
    LVL_ROW_PILL_LIGHT = 2048,
    LVL_ROW_CHECKED = 4096,
    LVL_ROW_NOHANDLE = 8192
};

/* A pill of select mode's bottom bar: its picture, pressed and dim. */
typedef struct {
    const char *up, *down, *off;
} lvl_tool;

typedef struct {
    const char *title, *sub; /* sub: "" none */
    int star;
    int named; /* a grid of 2: the title on the picture too, as a chosen playlist cover has it */
    const char *glyph; /* LVL_NAMES: the image at x 16 while the row has no picture (a literal); NULL none */
    int flags; /* LVL_ROW_* */
    const unsigned *marks; /* marks_w x PA_DSD_H, before the second line; NULL none */
    int marks_w;
    /* LVL_CARDS only (appended so existing lvl_item offsets 0..31 stay unchanged). */
    const char *desc; /* 2-line summary; NULL none */
    const char *pill; /* inline action pill label; NULL none */
    const char *pill_icon; /* inline action pill glyph (literal); NULL none */
    int ring; /* download progress ring: 0 none, -1 queued/indeterminate, 1..101 for 0..100% */
} lvl_item;

/* A row's swipe actions, [0] to the right and [1] to the left: a theme image (a literal) and its word. */
typedef struct {
    const char *icon[2], *word[2];
} lvl_swipe;

/* A row of the "..." card or of the sheet. Copied, but for the strings: they stay until the next one opens. */
enum { LVM_ROW_VAL = 1, LVM_ROW_STAY = 2, LVM_ROW_CHEV = 4, LVM_ROW_PRIMARY = 8 };
typedef struct {
    const char *label, *sub, *icon; /* sub, icon: NULL none; icon is a literal */
    short id;
    unsigned char tick, hair; /* tick: 1 it has the room of one, 2 it is ticked; hair: a line above it */
    unsigned char red; /* 1: destructive red, 2: dimmed/disabled */
    unsigned char flags; /* LVM_ROW_*: right-aligned value in `sub`, keep sheet open, right chevron */
} lvl_choice;

/* A navbar button: a glass picture, another while pressed. */
typedef struct {
    short x, w, ask;
    const char *up, *down;
} lvu_nav;

/* LVL_ART: the page from the screen's top on its own colour, without a navbar (nav[0] floats over it). The head is a
 * picture across it, the title and two centred lines, Shuffle, the pills' Play and an Add disc (LVL_PILL 2), two lines of
 * text. */
typedef struct {
    const unsigned *pic; /* DP_W x DP_ART_H, or NULL */
    const char *sub, *upd, *about;
    unsigned ground, ground_foot, bar_top, grey, accent; /* 0xRRGGBB: title ground, list ground, art top, text2, upd */
    int added; /* the disc is a check */
} lvl_art;

typedef struct lvk_cfg lvk_cfg;

/* Optional 2-row input form pinned below the navbar (e.g. Radio Add by URL). */
typedef struct {
    const char *hint[2], *val[2];
    int active; /* 0 or 1: the row bound to the embedded keyboard */
} lvl_form;

/* Optional centred empty-state block when count == 0 (e.g. Subsonic signed out): pills ask LVL_PILL 0 / 1. */
typedef struct {
    const char *icon, *title, *text;
    const char *pill[2];
} lvl_empty;

/* Optional frosted progress modal over the list (e.g. Refreshing Podcasts): Cancel asks LVL_MODAL_CANCEL. */
typedef struct {
    const char *title, *sub, *count, *cancel;
    int pct; /* 0..1000 */
    int cancelling;
    unsigned char banner; /* 1: thin non-blocking progress bar below navbar instead of blocking modal */
} lvl_modal;

typedef struct {
    int count, shape, cols; /* the items; LVL_GRID has 2, 3, 4 columns, the last two without names */
    int side; /* the pictures' pixels in this shape, 0 none (LVL_NAMES) */
    int hdr, nsec, nrail; /* the section headers' height, 0 none; sections and the rail's entries (0: none) */
    int tail;
    int art_x, text_x, text_end; /* LVL_NAMES: where the picture, the name and its cut are; 0: the shape's own */
    int plain_top, air; /* the first item under a title with no pills (0: SG_TITLE_H); room under the last */
    const unsigned *start; /* the first item of each section */
    const unsigned char *rail; /* the section an entry goes to */
    void (*heading)(int section, char out[32]);
    void (*rail_text)(int entry, char out[8]);
    const unsigned *(*cover)(int item, int *state); /* side x side pixels, the placeholder unless LVL_ART_YES */
    void (*item)(int item, lvl_item *out); /* its texts; asked once and kept (lvl_redraw asks again) */
    const char *title, *empty, *foot; /* foot: "" none */
    const char *line; /* a grey line under the large title or a cover head's name; NULL or "" none */
    int line_px; /* its size, wrapped under a large title; 0: 15 px, one line */
    const char *pill[2]; /* the head's two buttons: Play and Shuffle; NULL none */
    int head, wide; /* wide: the pills across the screen, not left of the rail */
    const lvl_art *art; /* LVL_ART's */
    const unsigned *pic; /* the head's: PH_COVER or AL_PHOTO_D squared, its corners cut in the alpha */
    const char *on_pic; /* a name drawn on the head's picture, or NULL */
    int centre; /* an LVL_ROWS row without a second line has its first in the middle */
    const lvu_nav *nav;
    int nnav, title_end; /* where the navbar's title ends */
    const char *search; /* the word of a pull past the top, or NULL: the "..." card has no Search */
    int search_id; /* that row's id: the pull asks LVL_PICK with it */
    int (*swipe)(int item, lvl_swipe *out); /* rows only; 0: this one has no actions (may be NULL) */
    int empty_ask; /* a tap on the empty list asks this; 0: nothing */
    int rows_mask; /* LVL_GRID: the sections (by bit) that are LVL_ROWS rows, their covers scaled to fit */
    const char *pill_icon; /* one pill alone, across the screen, with this image; NULL: the usual ones */
    int pill_light; /* that one is solid: white, black in Light Mode; its glyph takes the ink */
    const char *notes; /* a wrapped grey text under the last item (the caller keeps it), or NULL */
    int spin; /* no items yet: they are on their way */
    const char *act; /* a word at the right end of the first heading, or NULL; a tap asks act_ask */
    int act_ask;
    /* Select mode, 1 with marks, 2 with reorder grips too: the rows move right, the bar rises. nav is the caller's. */
    int select;
    int (*mark)(int item); /* 0 no, 1 yes, 2 some, below 0 the row has no mark */
    lvl_tool bar[2]; /* up NULL: none */
    int bar_on; /* bit k: pill k is live */
    const char *seltitle, *selall; /* the navbar's title, which then always shows, and its capsule; NULL: none */
    int edit; /* a cover head that can be changed: a badge on the picture, a pencil after the name */
    /* Appended so existing lvl_model offsets (words 0..57) stay unchanged. */
    int shelf_mask; /* sections (by bit) drawn as horizontal PP_SHELF_MAX-wide 92 px Continue Listening cards */
    int shelf_side; /* shelf covers' source pixel side (0: use `side`) */
    int sec_gap; /* extra vertical gap between sections (e.g. PP_SEC_GAP) */
    int nopin; /* 1: section headings scroll naturally and do not pin to the navbar */
    const char *desc; /* LVL_COVER: 2-line description under the pill; LVL_EPISODE: show row title */
    unsigned bg_top, bg_bot; /* 0xRRGGBB cover-tinted vertical gradient behind the page (0: default lvu_pal.bg) */
    int head_flags; /* LVL_EPISODE: LVL_ROW_CHECKED / LVL_ROW_LOCAL badges on the date line */
    const lvk_cfg *kb; /* non-NULL: embedded LVGL keyboard + pinned search bar (or 2-row form when `form` is set) */
    const lvl_form *form; /* non-NULL with `kb`: 2-row form card below navbar */
    const char *seg[2]; /* non-NULL pair: 2-tab segmented control under LVL_TITLE */
    int seg_at; /* active segment: 0 or 1 */
    const char *line_icon; /* LVL_TITLE: 14 px glyph before `line`, or "@spin" for animated wf_spin0..7 */
    const lvl_empty *empty_box; /* count == 0: centred icon, title, text and up to two pills */
    int pill_ring; /* head pill download progress ring: 0 none, -1 queued/indeterminate, 1..101 for 0..100% */
    unsigned char hdr_caption; /* 1: section headings use 18 px grey group caption style (Extras / Edit pages) */
    const lvl_modal *modal; /* non-NULL: frosted progress modal over the list body (below navbar) */
    unsigned char tint_fade; /* 1: tinted list uses Album Detail's soft navbar fade instead of progressive blur */
    unsigned char can_edge_pop; /* 1: left-edge drag right pops an internal sub-level instead of closing window */
    unsigned char folded; /* 1: LVL_TITLE, the page opens (lvl_give at SG_TITLE_H) with its title in the navbar */
    const unsigned *ep_cover; /* LVL_EPISODE: its own cover over the texts, as `pic` (the show row's); NULL none */
    const char *bar_word[2]; /* the bottom bar with words instead of pictures, up without select mode too; NULL: none */
    /* LVL_TITLE: a row of its own under the title that opens a page; NULL none. link_icon before it. */
    const char *link, *link_val, *link_icon;
    int link_ask; /* what a tap on it asks */
} lvl_model;

extern const lvu_view lvl_view;
void lvl_give(const lvl_model *m, int off); /* before lvu_open: the caller keeps it; off: where the list stands */
void lvl_changed(int keep); /* the model changed: keep the first item in view (1) or go to the top (0) */
void lvl_removing(int item); /* snapshot single row before deleting it so lvl_changed(1) animates gap close */
void lvl_again(const lvl_model *m, int off); /* another model for the page that is up (a level of folders) */
void lvl_again_slide(const lvl_model *m, int off, int dir); /* lvl_again with in-window push (+1) / pop (-1) slide */
void lvl_morph_again(const lvl_model *m, int off, int x, int y, int side,
                     const unsigned *under); /* lvl_again with in-window hero cover morph from (x, y, side) */
void lvl_morph_drop(void); /* cancel any active in-window morph before leaving or mutating */
void lvl_redraw(void); /* the items' texts or marks changed, or the head's picture; not where they are */
int lvl_off(void);
int lvl_shade(void); /* 0..255 opacity of a list fullscreen modal overlay scrim */
int lvl_selecting(void);
void lvl_drag(int *from, int *to); /* LVL_DROP's rows */
unsigned lvl_bar(void); /* the top row's colour of a blurred list background, 0xRRGGBB, or 0 none */
const unsigned *lvl_bar_px(void); /* 320 x LVU_OVER RGBA8888 top strip of blurred background, or NULL */
unsigned lvl_bar_gen(void); /* increments when lvl_bar_px() buffer contents change in place */
int lvl_window(int *first, int *last); /* the items in view; the scroll speed in px a second */
int lvl_landing(int *first, int *last); /* 1: the list coasts, and these will be in view where it stops */
int lvl_item_box(int item, int *x, int *y, int *side); /* item's cover box on screen; 0 if out of view / no cover */
int lvl_morph_close(void); /* 1: started reverse hero morph (will send LVU_BACK when p == 0); 0: not morphed */
void lvl_cover_ready(int item);
#define LVL_FAST 400 /* px a second: the decoder does not follow a list that moves faster */

/* The menus of the lists, the album page and Now Playing: patch/lvgl/lvmenu.c. A row taken makes the action `ask` with the
 * row's id, the row menu's (LVM_ROW) and an alert's also when it is closed, with LVM_NONE. */
#define LVM_NONE (-1)
#define LVM_ROW 60 /* (below LVD_PLAY, above every page's own) */
void lvm_build(void); /* over everything the page has built */
void lvm_reset(void); /* clear static menu pointers when LVGL tears down */
void lvm_card(const lvl_choice *c, int n, int ask); /* under the navbar's "..." */
void lvm_sheet(const lvl_choice *c, int n, int ask); /* from the foot of the screen; a pull down closes it */
void lvm_sheet_held(const lvl_choice *c, int n,
                    int ask); /* the same; the page goes on getting the contact that asked */
void lvm_sheet_pages(const lvl_choice *p0, int n0, const lvl_choice *p1, int n1,
                     int ask); /* 2-page horizontal swipe sheet (like Control Center) */
void lvm_sheet_refresh(const lvl_choice *p0, int n0, const lvl_choice *p1,
                       int n1); /* update rows/values of an open sheet in place without closing or changing page */
void lvm_alert(const lvl_choice *c, int n, int ask); /* centered Liquid Glass alert with stacked pill buttons */
void lvm_head(const char *title, const char *sub, const unsigned *cover,
              int side); /* optional compact header row with rounded cover for the next sheet (NULL clears) */
void lvm_close(void);
int lvm_snap_close(void); /* immediately hides an open or closing menu without animation; 1 if anything was visible */
int lvm_up(void), lvm_moving(void);
int lvm_shade(void); /* the opacity of its scrim, 0..255 */

/* The album page: patch/lvalbum.c, patch/lvgl/lvdet.c. Over a list, or a page of its own (lvd_view). */
enum {
    LVD_PLAY = 64, /* (after every page's own actions) */
    LVD_SHUFFLE,
    LVD_TRACK, /* arg: the track */
    LVD_MENU, /* arg: the track */
    LVD_MORE, /* the navbar's "..." */
    LVD_PLAYER,
    LVD_CLOSED, /* it is gone from over the list */
    LVD_SWIPE_R, /* arg: track swiped right (Play Next) */
    LVD_SWIPE_L /* arg: track swiped left (Favorite toggle) */
};

typedef struct {
    const char *text;
    short num, disc; /* its number in its disc; the disc headings above it, 0 for one list */
    unsigned char playing, star;
    const unsigned *marks; /* as lvl_item's, at the title's end */
    short marks_w;
    unsigned char off; /* it cannot play now: grey */
} lvd_track;

struct lvd_model {
    const char *title, *artist, *meta, *foot, *play; /* foot "": none; play: the pill's word */
    const char *disc[AB_DISC_MAX]; /* the headings */
    int count;
    const lvd_track *track;
    const unsigned *cover; /* AH_ART x AH_ART pixels, its corners cut in the alpha */
    unsigned top, bottom; /* 0xRRGGBB: the page's colour at the top, and from AH_TINT_ROWS on */
    int on; /* the player plays: the playing track's bars move */
    int have; /* the cover is a picture, not the placeholder */
    int pending; /* the server's cover is on its way */
    const char *empty; /* the line under the header with no track */
    int spin; /* they are on their way */
    unsigned char swipe; /* bit 0: right (Play Next), bit 1: left (Favorite) */
    unsigned char no_more; /* its "..." would have nothing: no button */
    const char *sw_next, *sw_fav, *sw_unfav;
};

extern const lvu_view lvd_view; /* the page alone: lvd_give before lvu_open */
void lvd_give(const lvd_model *m);
/* Over another page. from: where the cover comes out of and goes back to, 0 when that is not in view; closed: it is back. */
void lvd_build(void);
void lvd_show(const lvd_model *m, int (*from)(int *x, int *y, int *side), void (*closed)(void));
void lvd_step(void);
int lvd_moving(void);
void lvd_close(void);
void lvd_changed(int what); /* the model changed: 1 also its rows' heights or its texts */
int lvd_off(void); /* where its tracks stand; -1: it is not open, or closing */
void lvd_stand(int off); /* it is open at once, there */
int lvd_shown(void); /* 0..LVU_SHOWN: how far it is open */
void lvl_open(int item, const lvd_model *m); /* a list opens it from that item's cover; -1: from nowhere */

/* Now Playing: patch/lvplay.c, patch/lvgl/lvnow.c. Over the album page or a list; it has no window of its own. */
enum {
    LVN_PLAY = 96, /* (after the album page's) */
    LVN_PREV,
    LVN_NEXT,
    LVN_MODE,
    LVN_QUEUE,
    LVN_FAV,
    LVN_MORE,
    LVN_SEEK, /* arg: the second */
    LVN_FIND, /* Find Lyrics */
    LVN_FULL, /* the page's own: the lyrics take the screen */
    LVN_IDLE_EXIT, /* user tapped to leave native idle display */
    LVN_MORE_PICK /* Now Playing "..." sheet row id */
};
enum { LVN_IDLE_OFF, LVN_IDLE_COVER, LVN_IDLE_LYRICS };

/* A timed piece of a lyric line, a word or a syllable: bytes at .. end of its text, sung from t0 to t1 (ms). */
typedef struct {
    unsigned short at, end;
    int t0, t1;
} lvn_word;

/* A lyric line. The stock side gives its time and text; how it wraps is the LVGL side's. */
typedef struct {
    int ms; /* its start: a whole second, or its first word's */
    unsigned at; /* its text in lvn_lyrics.text */
    unsigned word; /* its pieces in lvn_lyrics.word */
    unsigned short words;
    unsigned char rows, bold, brk[LY_LINES_MAX];
} lvn_line;

/* The lyrics page's model. The functions are patch/lyrics.c's, so that both lyrics pages break, fade and move alike. */
typedef struct {
    int ready; /* the lines were read: count 0 is then "no lyrics" */
    unsigned gen; /* another with every change of the lines or the size */
    int count, plain; /* plain: unsynced */
    lvn_line *line;
    const lvn_word *word;
    const char *text; /* the lines, each NUL-terminated */
    int font, pitch, gap; /* the text size */
    int bold_font; /* this size draws Latin lines bold */
    int find; /* the Find Lyrics link shows */
    const char *none, *find_word;
    int (*ms)(void); /* the position in ms, -1 unknown */
    int (*glyph)(unsigned ch, unsigned size, lvu_glyph *g); /* the bold face's */
    int (*latin)(const char *s); /* the bold face has all of it */
    int (*split)(const char *s, unsigned char *bk, int (*span)(void *ctx, const char *s, int n), void *ctx);
    void (*join)(const char *s, const unsigned char *bk, int rows, char *out);
    int (*spring)(int o0, int elapsed);
    int (*delay)(int i, int c);
    unsigned (*opacity)(int dist);
    unsigned (*dot_op)(int k, int el, int len);
} lvn_lyrics;

/* The track information: rows of a label and a value, then the file's folder. */
#define LVI_ROWS 8
typedef struct {
    int n, badge; /* badge: on the first row, 1 HI-RES, 2 DSD */
    const char *key[LVI_ROWS], *val[LVI_ROWS];
    const char *alt; /* a shorter value of row alt_row, or NULL */
    int alt_row;
    const char *place_key, *place; /* place: NULL none */
    unsigned gen, track; /* another with every change; the file's own */
} lvn_info;

enum { LVN_MUSIC, LVN_PODCAST, LVN_BOOK, LVN_RADIO };

struct lvn_model {
    const char *title, *artist;
    const unsigned *small, *cover; /* side x side pixels to begin with, art x art or NULL; corners cut in the alpha */
    int side, art;
    unsigned *over; /* LVU_W x LVU_OVER pixels for the rows above the page; NULL: the status bar shows */
    unsigned top, bottom; /* 0xRRGGBB: the page's first row and its last */
    int home; /* the cover is the one of the page below, where it comes from and goes back to */
    int playing, shrunk, mode, fav; /* fav: -1 no star */
    int pos, len; /* seconds; len 0: not known */
    int stopped;
    const char *idx_codec, *idx_val; /* Center Info between the times: "" when off */
    int idx_gold, idx_lit; /* Audio Quality: gold for Hi-Res / DSD, lit for standard */
    lvn_lyrics ly;
    lvn_info info;
    int back; /* this track was asked for with Previous: its cover comes in from the left */
    int kind; /* LVN_MUSIC, LVN_PODCAST, LVN_BOOK, LVN_RADIO */
    int speed; /* spoken audio: 0..3 (np_speed0..3) */
    const char *live; /* radio: "LIVE" while running, else NULL */
    const char *notes, *notes_none; /* spoken audio: episode notes (NULL: none), "No description" */
    int ab_state, ab_a, ab_b; /* A-B repeat: 0 off, 1 A set, 2 looping A..B (seconds) */
    const char *ep_meta; /* podcast episode date & length ("Oct 14 · 159m"), or NULL */
    int empty; /* 1: nothing queued ("Not Playing" placeholder, controls & side swipes disabled) */
    const unsigned *fit; /* whole non-square artwork for Idle Display, NULL to use the regular cover */
    int fit_w, fit_h;
};

void lvn_build(void), lvn_step(void), lvn_reset(void);
void lvn_give(const lvn_model *m); /* standalone Now Playing page: call before lvu_open */
extern const lvu_view lvn_view; /* standalone Now Playing window (e.g. opened from Tidal / stock pages) */
void lvn_show(const lvn_model *m, int (*from)(int *x, int *y, int *side), void (*closed)(void)); /* as lvd_show's */
void lvn_morph_from(int x, int y, int side); /* one-shot cover morph start box for the next lvn_show */
void lvn_close(void);
int lvn_open(void); /* and not closing */
void lvn_stand(void); /* it is open at once */
int lvn_side(void); /* 0 cover, 1 lyrics, 2 info */
int lvn_full(void); /* 1 fullscreen lyrics */
void lvn_restore(int side, int full); /* snap side and fullscreen lyrics immediately */
void lvn_settle(void); /* the cover takes its size (shrunk) at once */
void lvn_snap(void); /* the colours and the cover are the model's at once */
unsigned lvn_top(void); /* the colour of its first row as it is now, 0xRRGGBB */
void lvn_lyrics_open(void); /* it slides to the lyrics */
void lvn_changed(int what); /* the model changed: 0 only its times */
int lvn_up(void), lvn_moving(void);
int lvn_holding(void); /* a finger or a page move: the stock side waits */
int lvn_shown(void); /* 0..LVU_SHOWN: how far it is open */
int lvn_lent(void); /* it draws the cover of the page below */
void lvn_over(void); /* the rows above the page are drawn (lvu_tick) */
int lvn_over_new(void); /* 1 once after that */
int lvn_over_opa(void); /* how much they cover the status bar, 0..255 */
void lvn_under(int under); /* the queue hides it (1) or not */
void lvn_idle_set(int mode); /* native idle display: LVN_IDLE_OFF, LVN_IDLE_COVER, LVN_IDLE_LYRICS */
int lvn_idle_mode(void);
unsigned lvn_touched(void); /* increments on touch activity on Now Playing */
void lvd_player(const lvn_model *m); /* the album page opens it, from its own cover */

/* Home: patch/lvhome.c, patch/lvgl/lvhom.c. Its places are the widgets' (tools/pod_ui.py, PIN_*, SH_*, DM_*, MB_*, HC_*). */
enum {
    LVE_ROW = LVU_BACK + 1, /* arg: the row */
    LVE_OPEN, /* arg: the cell */
    LVE_HOLD, /* arg: the cell held; the answer is lvm_sheet_held */
    LVE_PICK, /* arg: the id of the sheet's row */
    LVE_MOVE, /* arg: LVE_CELLS * the pin's place + its new one */
    LVE_MIX, /* the Daily Mix card */
    LVE_MIX_PLAY,
    LVE_BAR_OPEN, /* the mini player */
    LVE_BAR_PLAY,
    LVE_BAR_NEXT,
    LVE_BAR_PREV,
    LVE_PILL_STOP,
    LVE_STATS /* the Listening Stats card */
};
enum { LVE_PINS, LVE_ALBUMS = PIN_MAX, LVE_BAR = PIN_MAX + SH_TILES, LVE_CELLS }; /* the cells: a cover each */
#define LVE_ROWS 32

typedef struct {
    int rows, pins, albums;
    const char *row[LVE_ROWS], *icon[LVE_ROWS]; /* the menu, top to bottom */
    struct {
        const char *name, *sub;
        int named; /* its name on the cover too */
    } cell[LVE_BAR];
    const unsigned *(*pic)(
        int cell); /* PIN_COVER, GRID_COVER or MB_ART squared, its corners in the alpha; NULL none yet */
    int mix, mix_first, mix_busy; /* the card shows; above Recent Albums; a new mix is being made */
    const unsigned *(*mix_art)(void); /* DM_W x DM_H, or NULL */
    const char *mix_head, *mix_title, *mix_names[DM_MAX_NAMES]; /* the longest line first */
    const char *albums_head;
    int bar, playing, stop, no_next; /* the mini player shows; its glyph; a station's stop square and dim next */
    const char *title, *artist;
    const char *pill; /* what is being prepared, or NULL */
    int pill_w; /* how much of its HC_BW is done; 0: not known */
    unsigned char sec_order[3]; /* 0 Daily Mix, 1 Recent Albums, 2 Listening Stats */
    int stats; /* Listening Stats card shows */
    const char *stats_head, *stats_cap, *stats_total;
    unsigned stats_days[7];
} lve_model;

extern const lvu_view lve_view;
void lve_give(const lve_model *m, int off); /* before lvu_open */
void lve_changed(void); /* anything of the model */
int lve_cell_box(int cell, int *x, int *y, int *side); /* screen box of a pin or recent album cover; 0 if out of view */
int lve_mix_box(int *x, int *y, int *w, int *h); /* screen box of the Daily Mix card; 0 if out of view */
int lve_off(void), lve_resting(void), lve_scrolling(void); /* where it stands; at rest; user scroll/drag/layer move */
void lve_album(int cell, const lvd_model *m); /* the album page opens from that cover; -1: from nowhere */
int lve_open_up(void); /* the sheet, or a tile in the finger's hand */

/* The queue: patch/lvqueue.c, patch/lvgl/lvque.c. A layer of Now Playing, which it rises over from the screen's foot. */
enum {
    LYQ_ROW = 128, /* (after Now Playing's) arg: the row, 0.. Up Next */
    LYQ_MENU, /* arg: the row held, or whose "..." was tapped */
    LYQ_PICK, /* arg: the sheet's RMQ_* */
    LYQ_SHUFFLE,
    LYQ_REPEAT,
    LYQ_CLEAR,
    LYQ_HCLEAR, /* History's Clear */
    LYQ_GRAB, /* arg: the row lifted or swiped: who it is */
    LYQ_MOVE, /* arg: it, dropped at lyq_drop_to() */
    LYQ_REMOVE, /* arg: it, swiped out */
    LYQ_NEXT, /* arg: it, swiped right to Play Next */
    LYQ_FAV, /* playing track header star */
    LYQ_MORE, /* playing track header "..." */
    LYQ_END
};

typedef struct {
    const char *title, *sub; /* used at once: they are the player's own strings */
    int star;
    const unsigned *art; /* LIST_ART squared, its corners cut in the alpha */
} lyq_row;

#define LYQ_COVER LIST_ART /* the playing track's cover is a row's */
#define LYQ_COVER_R LIST_R

typedef struct {
    const char *title, *artist; /* the playing track */
    const unsigned *cover; /* its, LYQ_COVER squared, or NULL */
    int shuffle, repeat; /* repeat: 0 off, 1 all, 2 one */
    int fav, podcast, more; /* playing track header star (-1 hidden, 0/1), podcast bookmark, "..." menu shown */
    int n; /* Up Next rows: 0.. */
    int hist; /* the block above the header: rows -hist .. -1, 0 none */
    int history; /* it is History, with its own Clear; else the folder's earlier tracks, with `place` */
    const char *head, *place; /* the block's heading; "5 of 17" in Clear's slot, or NULL */
    int clear, edit; /* Clear shows; the rows can be edited */
    const char *queue_word, *clear_word, *empty_word;
    void (*row)(int a, lyq_row *out);
} lyq_model;

void lyq_build(void), lyq_step(void), lyq_reset(void);
void lyq_show(const lyq_model *m); /* it rises */
void lyq_close(void); /* it goes down */
void lyq_drop(void); /* it is gone at once */
int lyq_off(void); /* scroll offset while open and not closing; -1 otherwise */
void lyq_stand(int off); /* open at once at off */
void lyq_changed(int keep); /* the model changed: keep the place, or go to the header */
void lyq_redraw(void); /* a picture changed */
void lyq_fade(void); /* cross-fade Up Next rows (e.g. Shuffle toggle) */
int lyq_up(void), lyq_moving(void), lyq_holding(void);
int lyq_shown(void); /* 0..LVU_SHOWN: how far it is up */
int lyq_window(int *first, int *last); /* the rows in view; 0 with none */
int lyq_drop_to(void); /* the row where the lifted one was let go */
/* The answer to LYQ_MOVE: the lifted row is row a now (-1: gone), moved or not. It settles there. */
void lyq_dropped(int a, int moved);
void lyq_removed(int gone); /* the answer to LYQ_REMOVE: the gap closes, or the row comes back */

/* The stock side's, for patch/lvplay.c. */
int lvk_on(void);
int lvk_open(void *win); /* 0, or -1: the stock-drawn Queue opens instead */
int lvk_work(void); /* 1 when it did something */
void lvk_act(int what, int arg); /* LYQ_* */
void lvk_front(void), lvk_drop(void);

/* The LVGL keyboard (patch/lvgl/lvkb.c, stock bridge patch/lvkb.c): reusable across Search and future LVGL pages. */
enum {
    LVK_CHANGE = 160, /* field text changed (read lvkb_text()) */
    LVK_GO, /* action key pressed */
    LVK_HIDE /* pad visibility changed (arg: 0 hidden, 1 shown) */
};

typedef struct {
    int (*open)(void); /* open pinyin engine (0 ready) */
    int (*search)(const char *raw, unsigned len, unsigned short *sp, int *nsp); /* total candidates */
    int (*cand)(int i, char *out, unsigned cap); /* candidate i -> UTF-8 length, 0 none */
    int (*choose)(int k); /* fixed syllable count */
    int (*predict)(const char *buf, unsigned pos, char out[][25], int max); /* next-word count */
    void (*save_layer)(int layer); /* persist KBLAST_FILE */
} lvk_pinyin;

#define LVK_NOMASK 32 /* with KB_PASSWORD: English-only lowercase without bullet masking (e.g. URL input) */

struct lvk_cfg {
    const char *hint; /* placeholder when empty */
    const char *go_word; /* action key ("Search" / "Done") */
    const char *space_word; /* "space" */
    unsigned char order[3]; /* enabled layer ids (0 EN, 1 ZH, 2 FR) */
    int layers, layer; /* count; starting layer */
    int max; /* byte limit (63 or 255) */
    unsigned flags; /* KB_PASSWORD / KB_LITERAL / LVK_NOMASK */
    int start_hidden; /* 1: open with pad hidden (park/wake restore) */
    lvk_pinyin py;
    const char *clear_val; /* text restored by clear button (NULL: "") */
    int go_off; /* 1: action key dimmed and disabled */
};

void lvkb_init(const lvk_cfg *cfg);
void lvkb_show(int on);
int lvkb_shown(void);
int lvkb_bar_h(void); /* current visible height of pad + candidate strip */
int lvkb_moving(void);
int lvkb_tracking(void); /* 1 while spacebar trackpad is active (blocks swipe-up-to-Home) */
void lvkb_step(unsigned dt);
const char *lvkb_text(void);
void lvkb_set_text(const char *s);
void lvkb_set_go(const char *word, int ok);
void lvkb_flush(void);
int lvkb_touch(int kind, int x, int y, int fx, int fy, int fw, int fh, int text_x, int text_w);
void lvkb_cancel(void);

/* The LVGL Search page (patch/lvsearch.c, patch/lvgl/lvsrch.c). */
enum {
    LVS_CHIP = 170, /* arg: chip index */
    LVS_ROW, /* arg: result row tapped */
    LVS_HOLD, /* arg: result row held (long press) */
    LVS_REC, /* arg: recent row tapped */
    LVS_REC_DEL, /* arg: recent row x tapped */
    LVS_PICK /* arg: menu choice id */
};

typedef struct {
    const char *title, *sub;
    int kind; /* 0 artist, 1 album, 2 song, 3 playlist */
    int star;
} lvsr_row;

typedef struct {
    int lo, hi, chip; /* chip range [lo, hi) and active chip */
    const char *chip_word[5];
    int count; /* result rows */
    int recent; /* 1: showing recent searches instead of results */
    int nrec;
    const char *rec_head;
    const char *rec[5];
    const char *status; /* "No Results" or server error, or NULL */
    int spin; /* loading spinner active */
    void (*row)(int i, lvsr_row *out);
    const unsigned *(*cover)(int i, int *state); /* SE_ART squared; NULL placeholder */
    lvk_cfg kb;
} lvsr_model;

extern const lvu_view lvsr_view;
void lvsr_give(const lvsr_model *m);
void lvsr_changed(int top); /* 1: scroll to top */
void lvsr_redraw(void);
int lvsr_window(int *first, int *last);
int lvsr_row_box(int row, int *x, int *y, int *side); /* search result row art box on screen; 0 if out of view */
int lvsr_landing(int *first, int *last);
void lvsr_cover_ready(int item);

/* The LVGL Cover Flow page (patch/lvcover.c, patch/lvgl/lvcf.c). */
enum {
    LVCF_OPEN = 180, /* arg: centre album index tapped */
    LVCF_MORE, /* navbar "..." */
    LVCF_SONGS, /* artist navbar Songs */
    LVCF_PLAYER, /* navbar Now Playing */
    LVCF_CANCEL, /* preparing screen Cancel */
    LVCF_PICK, /* arg: "..." card choice id */
    LVCF_COMMIT, /* arg: album index committed on shelf */
    LVCF_SCRUB_START, /* arg: album index on scrubber down */
    LVCF_SCRUB_MOVE, /* arg: album index on scrubber move */
    LVCF_SCRUB_END /* scrubber released */
};

enum { LVCF_SCR_COVERS = 0, LVCF_SCR_PREP, LVCF_SCR_EMPTY };

typedef struct {
    int screen; /* LVCF_SCR_* */
    int land; /* 1: 90-degree rotated landscape in body */
    int count; /* albums on shelf */
    int start; /* initial committed album index */
    int has_scrub; /* 1: show scrubber (main, coverflow_bar(), count >= CF_SCRUB_MIN) */
    int play_at; /* playing album index for scrubber dot (-1: none or Recently Added) */
    int side_far_px; /* 16 * |dx| threshold beyond which a side tap jumps 2 covers */
    const char *title; /* navbar title ("Cover Flow" or artist name) */
    const char *status; /* empty / preparing message */
    const char *cancel; /* "Cancel" */
    const char *album; /* current centre album title */
    const char *artist; /* current centre artist */
    const char *bub; /* scrubber bubble text ("" when none) */
    int bub_small; /* 1: 4-digit year size */
    const char *cnt; /* scrubber counter text "%d of %d" */
    const lvu_nav *nav;
    int nnav, title_end;
    const unsigned *(*render)(int album, int frac, int *fw, int *fh);
    void (*touch_hint)(int bottom, int top);
} lvcf_model;

extern const lvu_view lvcf_view;
void lvcf_give(const lvcf_model *m);
void lvcf_reload(int album, int rebuild_nav);
void lvcf_redraw(void);
void lvcf_step_key(int dir); /* volume button step: -1 next (right), +1 prev (left) */
int lvcf_busy(void); /* 1 while dragging or scrubbing */
void lvcf_pos(int *album, int *frac); /* current visual shelf position */

/* The LVGL Listening Stats & Ranking page (patch/lvstats.c, patch/lvgl/lvst.c). */
enum {
    LVST_BACK = 200,
    LVST_PLAYER,
    LVST_SEG, /* arg: segment index (0..1 Dash, 0..2 Rank) */
    LVST_STEP, /* arg: -1 earlier, +1 later */
    LVST_ROW, /* arg: 0..2 Most Played row on Dash, or rank row on Rank */
    LVST_BAR /* arg: 0..6 selected weekday bar on Week chart, or -1 released */
};

typedef struct {
    const char *name, *sub;
    const char *val1, *val2; /* primary metric (ink), secondary metric (grey) */
    const unsigned *art; /* LSR_ART squared RGBA, or NULL while decoding */
} lvst_rrow;

typedef struct {
    int level; /* 0 Dashboard, 1 Ranking */
    const char *title;
    const char *seg[3];
    int nseg, seg_at;
    const char *period;
    int earlier, later;
    /* Dashboard */
    int loading, empty;
    const char *tot_num[2], *tot_unit[2];
    int ntot;
    const char *counts, *delta;
    const char *chart_cap, *chart_val;
    int days; /* 7 or 28..31 */
    unsigned day_secs[31];
    char day_lab[7][12];
    const char *empty_note;
    const char *most_head;
    int has_row[3];
    const char *row_kind[3], *row_name[3], *row_val[3];
    const unsigned *row_art[3]; /* LSR_ART squared RGBA, or NULL */
    /* Ranking */
    int rcount, rartist;
    void (*rank_row)(int i, lvst_rrow *out);
    /* Navbar */
    const lvu_nav *nav;
    int nnav, title_end;
    unsigned total_secs; /* Dashboard total listening seconds (for smooth counter transition) */
} lvst_model;

extern const lvu_view lvst_view;
void lvst_give(const lvst_model *m, int off);
void lvst_reload(const lvst_model *m, int off);
void lvst_reload_slide(const lvst_model *m, int off, int slide_dir);
void lvst_redraw(void);
int lvst_off(void);
int lvst_window(int *first, int *last); /* visible rank rows; 0 when none */
int lvst_row_box(int row, int *x, int *y, int *side); /* ranking row art box on screen; 0 if out of view */

/* The LVGL Settings / Grouped Cards view (patch/lvgl/lvcard.c, stock side patch/lvset.c and feature pages):
 *   Powers Settings, Pickers, Sliders (Brightness, Volume, Max/Boot Vol, Balance, Crossfade),
 *   Wi-Fi Transfer (Hero + QR), Battery History, Playlist Cover, Lock Wallpaper, Software Update,
 *   Text Readers, Wi-Fi, Bluetooth, Subsonic Server, and Equalizer. */
enum {
    LVC_TAP = 210, /* arg: item index tapped (or item | LVC_INFO_BIT for info button, item | LVC_EYE_BIT for eye) */
    LVC_SLIDE, /* arg: (item << 12) | (val & 0xFFF): continuous drag update, or a held -/+ */
    LVC_SLIDE_END, /* arg: (item << 12) | (val & 0xFFF): final value on release or -/+ button */
    LVC_SEG_ACT, /* arg: (item << 8) | seg_idx: segmented control tap */
    LVC_RIGHT, /* navbar right button (Now Playing or custom right pill) */
    LVC_CUSTOM_TAP, /* arg: (item << 12) | (sub & 0xFFF): custom card tap / drag */
    LVC_BACK, /* navbar Back button (page decides whether to pop internal stack or call lvh_back) */
    LVC_BACK_POP, /* left-edge swipe pop when model->can_edge_pop is set */
    LVC_NUMPAD_DONE, /* arg: keypad tag; read result via lvc_numpad_result() */
    LVC_NUMPAD_CANCEL, /* arg: keypad tag */
    LVC_HOLD, /* arg: the row held RM_LONG_MS, when model->hold takes it */
    LVC_TAB /* arg: another tab of model->tabs (a tap on the one shown scrolls to the top by itself) */
};
#define LVC_INFO_BIT 0x4000
#define LVC_EYE_BIT 0x2000
#define LVC_VAL_BIT 0x1000

enum {
    LVC_ROW = 0, /* grouped card row (52 px, or 60 px when sub non-empty) */
    LVC_HDR, /* section header above a card (min_v: x, 0 the card inset) */
    LVC_NOTE, /* wrapping note (left or centered) */
    LVC_GAP, /* vertical spacer between cards (max_v: its height, 0 the usual); LVC_F_SPIN: a spinner in its middle */
    LVC_SLIDER, /* interactive capsule slider card (tail = LVC_SL_*) */
    LVC_HERO, /* centered rounded icon + title + wrapping text, or QR matrix when qr != NULL */
    LVC_BIGCARD, /* tall 60 px card with large centered bold text */
    LVC_PILL, /* centered capsule action button (min_v: its least width) */
    LVC_PROGRESS, /* rounded progress bar (val 0..1000, sub = status text) */
    LVC_SEG, /* 2- or 3-option segmented control (val = active index, title/sub/value = labels) */
    LVC_FIELD, /* text input row inside a card (integrates with embedded lvkb) */
    LVC_TEXT, /* scrollable multi-line text block (title = optional bold heading, sub = body); LVC_F_CARD: on a card */
    LVC_CUSTOM /* custom card (custom_kind in tail, height in max_v, data pointer in extra) */
};

enum {
    LVC_TAIL_NONE = 0,
    LVC_TAIL_CHEVRON,
    LVC_TAIL_VALUE, /* right-aligned value + chevron */
    LVC_TAIL_SWITCH, /* animated iOS pill switch (val = 0/1) */
    LVC_TAIL_CHECK, /* accent checkmark (val = 0/1) */
    LVC_TAIL_INFO, /* right-aligned value, no chevron */
    LVC_TAIL_SPINNER, /* rotating arc spinner */
    LVC_TAIL_WIFI, /* val: bars(0..3) | (lock<<3) | (info<<4) | (check<<5) */
    LVC_TAIL_PLUS, /* trailing + mark */
    LVC_TAIL_STEP /* trailing - / + rounded pills (Headset Volume: LVC_TAP / LVC_TAP | LVC_INFO_BIT) */
};

enum {
    LVC_SL_PLAIN = 0, /* label + right value + horizontal capsule slider */
    LVC_SL_BRIGHT, /* small sun + horizontal capsule slider + large sun */
    LVC_SL_STEPPER, /* big centered value + (- slider +), center zero mark when LVC_F_CENTER */
    LVC_SL_VOLUME, /* big 48 px number + sub info + 44 px speaker capsule + optional max tick (step) */
    LVC_SL_SLIM, /* LVC_SL_PLAIN in a row's height; the value in a pill while it is dragged */
    LVC_SL_FINE /* LVC_SL_SLIM with - / + at its ends: one step each, held they repeat; a drag moves five steps at a time;
                   with LVC_F_CENTER a value off the centre has a glyph that takes it back (LVC_SLIDE_END) */
};

enum {
    LVC_TXT_PLAIN = 0, /* default 18 px / 24 px */
    LVC_TXT_BODY, /* editorial 15 px / 22 px reading text; val bitmask LVC_TXT_FIRST / _PARA / _LAST */
    LVC_TXT_FOOT /* card footer: thin top hairline + 13 px text3 line (in title) */
};
enum { LVC_TXT_FIRST = 1, LVC_TXT_PARA = 2, LVC_TXT_LAST = 4 };

enum {
    LVC_CUST_NONE = 0,
    LVC_CUST_BHSUM, /* Battery History Since Last Charge stacked summary card */
    LVC_CUST_BHLVL, /* Battery History 48-bar level chart */
    LVC_CUST_BHACT, /* Battery History 24-bar activity chart */
    LVC_CUST_PLCOV, /* Playlist Cover 6-thumbnail grid */
    LVC_CUST_LOCKWP, /* Lock Screen Wallpaper 3-column grid */
    LVC_CUST_UPDATE, /* Software Update fixed-position hero/pills + download modal popup */
    LVC_CUST_PEQGRAPH, /* Equalizer frequency response curve */
    LVC_CUST_FADERS, /* Equalizer vertical faders, one per band */
    LVC_CUST_SONGHEAD, /* Get Info: the cover with the title, artist and album beside it */
    LVC_CUST_STATUS, /* a grey line under the large title: glyph (or LVC_F_SPIN) and title */
    LVC_CUST_SHELF, /* a row of covers that scrolls sideways, under a heading that opens all of them */
    LVC_CUST_TILES, /* two columns of tiles: icon, name, count */
    LVC_CUST_BIGHERO, /* a tile or a QR code over a title, a text and a status, each at a fixed place */
    LVC_CUST_WHO, /* an account: its initial in a disc, name (title) and a line (sub) */
    LVC_CUST_SONGS, /* a few songs as a list's rows, under a heading that opens all of them */
    LVC_CUST_ARTIST, /* an artist: the round photo, the name (title) and two pills */
    LVC_CUST_INFOHEAD, /* Artist/Album Info: centered 96 px photo/cover, title and subtitle */
    LVC_CUST_CHIPS, /* a row of words that scrolls sideways */
    LVC_CUST_STORAGE, /* Storage: the card's room and what fills it, as one bar */
    LVC_CUST_PICTURE, /* Files: a picture, across the page */
    LVC_CUST_KINDS
};

enum {
    LVC_F_HIDDEN = 1 << 0,
    LVC_F_DIM = 1 << 1, /* dimmed and insensitive */
    LVC_F_RED = 1 << 2, /* destructive red label */
    LVC_F_CENTER = 1 << 3, /* centered note / centered slider zero mark */
    LVC_F_ACCENT = 1 << 4, /* accent-filled pill / highlighted text */
    LVC_F_SPIN = 1 << 5, /* trailing spinner on header or row */
    LVC_F_PASS = 1 << 6, /* masked password field (LVC_F_PASS_SHOW unmasks) */
    LVC_F_PASS_SHOW = 1 << 7, /* password field currently unmasked */
    LVC_F_ACTIVE = 1 << 8, /* focused field / active item */
    LVC_F_MONO = 1 << 9, /* tighter monospace-like text block */
    LVC_F_SMALL =
        LVC_F_MONO, /* LVC_ROW, LVC_HDR: smaller type and a lower row, for a page that is only read; LVC_TEXT: as LVC_F_MONO */
    LVC_F_SWATCH = 1 << 10, /* leading colored circle swatch (color in swatch_rgb) */
    LVC_F_CARD = 1 << 11, /* draw card surface behind LVC_CUSTOM or LVC_TEXT */
    LVC_F_NOTAP = 1 << 12, /* non-interactive row (no press highlight) */
    LVC_F_NOSEP = 1 << 13, /* suppress hairline below this item */
    LVC_F_VALTAP = 1
        << 14, /* LVC_SL_PLAIN, _SLIM, _FINE: a tap on the label or value is LVC_TAP | LVC_VAL_BIT; LVC_CUSTOM: the card taps as a row */
    LVC_F_TICKS = 1 << 15 /* LVC_SL_PLAIN: tick dots and min/max end labels (Crossfade Duration) */
};

typedef struct lvc_item {
    unsigned char kind, tail;
    unsigned short flags;
    const char *title;
    const char *sub;
    const char *value;
    const char *glyph; /* optional icon image name */
    unsigned swatch_rgb; /* LVC_F_SWATCH: 0xRRGGBB circle color */
    int val, min_v, max_v,
        step; /* switch/check/slider/progress/custom height; LVC_F_SWATCH: step 1 a small dot, low row */
    const unsigned char *qr; /* LVC_HERO: packed QR bits (NULL for icon hero) */
    int qr_size;
    const void *extra; /* LVC_CUSTOM: kind-specific pure-C data struct */
    /* Optional tap identity for rows replaced by asynchronous scans. Never retain the pointer. */
    const void *key;
    int key_id;
    unsigned char key_len, key_tag, key_mode;
} lvc_item;

/* The bar at the bottom that switches between a page's main views (patch/lvgl/lvcard_tabs.c): Home's mini player's glass
 * at its place. It leaves as the page is scrolled down and comes back with a little scroll up. */
#define LVC_TABS_MAX 4
typedef struct {
    int n, at;
    const char *glyph[LVC_TABS_MAX]; /* literals */
} lvc_tabs;

typedef struct {
    const char *title;
    int large_title; /* 1: collapsing large title; 0: compact navbar title */
    int right_kind; /* 0: none, 1: Now Playing, 2: text pill (right_text) */
    const char *right_text;
    int count;
    void (*item)(int i, lvc_item *out);
    int can_edge_pop; /* 1: left-edge drag pops internal stack instead of closing window */
    const lvk_cfg *kb; /* optional embedded LVGL keyboard */
    int rev; /* bump whenever structure/values change */
    const lvu_nav *nav; /* optional custom navbar buttons (replaces default back/right when nnav > 0) */
    int nnav;
    int title_end; /* where navbar title ends when nav is used */
    int (*hold)(int i); /* 1: row i has a menu, asked for with LVC_HOLD (NULL: no row has) */
    /* An AL_PHOTO_D square, blurred behind the page as behind a list's LVL_CIRCLE head (another picture: another
     * pointer); the page then hands lvc_bar_px to lvh_bar_px_gen. NULL: the plain canvas. */
    const unsigned *photo;
    int title_at; /* > 0: the navbar title stays away until the page has scrolled this far */
    const lvc_tabs *tabs; /* NULL: no bar */
} lvc_model;

enum {
    LVC_NP_SIGN = 1 << 0, /* enable +/- sign toggle key (Gain) */
    LVC_NP_KHZ = 1 << 1 /* enable Hz / kHz unit toggle key (Frequency) */
};

typedef struct {
    int tag; /* echoed as arg of LVC_NUMPAD_DONE / LVC_NUMPAD_CANCEL */
    unsigned flags; /* LVC_NP_SIGN / LVC_NP_KHZ */
    const char *title;
    const char *range;
    const char *unit; /* fixed unit when !(flags & LVC_NP_KHZ), e.g. "dB" or "" */
    const char *cancel_word;
    const char *done_word;
    const char *initial; /* initial unsigned decimal string */
    int neg;
    int khz;
} lvc_numpad_cfg;

void lvc_numpad_open(const lvc_numpad_cfg *cfg);
void lvc_numpad_close(void);
int lvc_numpad_up(void);
int lvc_numpad_moving(void);
void lvc_numpad_reset(void);
const char *lvc_numpad_result(int *neg, int *khz);

extern const lvu_view lvc_view;
void lvc_give(const lvc_model *m, int off);
void lvc_reload(const lvc_model *m, int off, int slide_dir); /* slide_dir: 0 the same view, or lvu_host.slide's */
void lvc_redraw(void);
void lvc_redraw_box(int x, int y, int w, int h); /* on the screen */
int lvc_off(void);
void lvc_scroll_to(int off);
int lvc_item_near(int i, int margin); /* 1: some of item i is in the view, or no farther than margin from it */
void lvc_show_item(int i); /* item i in the middle of the view, unless all of it shows already */
/* Where the picture LVC_CUSTOM_TAP's arg names is; 0: it names none, or it is out of the view. */
int lvc_cell_box(int arg, lvu_morph *out);
int lvc_morph_close(void); /* 1: an artist goes back into the picture it came out of; LVU_BACK follows at the end */
unsigned lvc_bar(void); /* the status bar's colour while lvc_bar_px gives none */
const unsigned *lvc_bar_px(void); /* a photo page's strip behind the status bar, as lvl_bar_px; NULL: none */
unsigned lvc_bar_gen(void);
int lvc_custom_busy(void);
int lvc_shade(void);
/* 0..255 opacity of a card-page fullscreen overlay scrim (e.g. Software Update popup) */ /* 1 while dragging a slider or custom control */

/* Pure-C data structs passed via lvc_item.extra for LVC_CUST_* custom cards (zero stock/LVGL header overlap). */
typedef struct {
    const char *caption; /* e.g. "Unplugged 4h ago" */
    const char *total; /* e.g. "4h 12m" */
    const char *pct_left; /* e.g. "62%" */
    const char *row_name[3]; /* Screen On, Playing Screen Off, Standby */
    const char *row_dur[3];
    unsigned secs[3]; /* for stacked horizontal bar proportions */
} lvc_bhsum_data;

typedef struct {
    signed char level[48]; /* -1 empty, else 0..100 */
    unsigned char chg[48]; /* 1 charging during bucket */
    const char *hour_lab[4]; /* x-axis tick labels */
    int sel; /* -1 none, else 0..47 highlighted bar */
    const char *sel_text; /* inspected bar readout when sel >= 0 */
} lvc_bhlvl_data;

typedef struct {
    unsigned short scr_on[24]; /* seconds 0..3600 */
    unsigned short play_off[24]; /* seconds 0..3600 */
    const char *hour_lab[4];
    const char *y_lab[2]; /* translated "60m" / "30m" right-axis labels */
    const char *leg_on, *leg_play;
    int sel; /* -1 none, else 0..23 */
    const char *sel_text;
} lvc_bhact_data;

typedef struct {
    const unsigned *thumb[6]; /* 6 square RGBA8888 thumbnails (side x side), NULL while rendering */
    int side;
    const char *name[6];
    int chosen; /* 0..5 */
} lvc_plcov_data;

typedef struct {
    const unsigned *thumb[6]; /* up to 6 portrait RGBA8888 thumbnails (w x h) */
    int w, h, count, chosen;
} lvc_lockwp_data;

typedef struct {
    const char *glyph; /* 48 px icon name, or NULL */
    const char *title;
    const char *text;
    const char *pill;
    const char *pill2;
    int checking; /* 1: centered spinner at glyph slot */
    int hide; /* 1: cleared while stock modal dialog is up */
    int popup; /* 1: frosted download popup over offer block */
    int pct; /* 0..100 */
    int cancelling; /* 1: Cancel row dimmed */
    const char *pop_title;
    const char *pop_sub;
    const char *pop_count;
    const char *pop_cancel;
} lvc_update_data;

#define LVC_SONGHEAD_SIDE 96

typedef struct {
    const unsigned *cover; /* LVC_SONGHEAD_SIDE square RGBA8888, corners cut; NULL: a plain tile */
    const char *title, *artist, *album; /* the title at most three lines, the others one; "" none */
} lvc_songhead_data;

int lvc_songhead_h(const lvc_songhead_data *d); /* the card's height (lvc_item.max_v) */
#define LVC_SMALL_PX 17 /* an LVC_F_SMALL row's label; its value 1 px less */
#define LVC_SMALL_H 38
int lvc_info_fits(const char *title,
                  const char *value); /* an LVC_F_SMALL row with LVC_TAIL_INFO shows both in full; neither is NULL */

#define LVC_STORAGE_PARTS 5
#define LVC_STORAGE_H 92
typedef struct {
    const char *name, *total, *left, *used;
    unsigned kb[LVC_STORAGE_PARTS], total_kb; /* part k in lvc_storage_rgb(k); total: the whole bar */
    int parts; /* 0: only that kb[0] is used, not by what */
} lvc_storage_data;
unsigned lvc_storage_rgb(int part);

typedef struct {
    const unsigned *px; /* w x h RGBA8888, at most LVU_W wide; NULL: none */
    int w, h;
} lvc_picture_data;

#define LVC_INFOHEAD_SIDE 96

typedef struct {
    const unsigned *cover; /* LVC_INFOHEAD_SIDE square RGBA8888, corners cut; NULL: a plain tile */
    const char *title, *sub; /* title up to two centered lines, sub one centered line; "" none */
    int is_album; /* 1: rounded cover; 0: circular photo */
} lvc_infohead_data;

int lvc_infohead_h(const lvc_infohead_data *d); /* the hero's height (lvc_item.max_v) */

/* patch/lvgl/lvcard_tiles.c */
#define LVC_STATUS_H 16
#define LVC_WHO_H 72
#define LVC_SHELF_MAX 15
#define LVC_SHELVES 32 /* on one page, and its rows of chips */
#define LVC_SHELF_SIDE 106
#define LVC_SHELF_H 180
#define LVC_SHELF_NOTE_H 16 /* more with a line under each artist */
#define LVC_SHELF_OVER_H 18 /* more with a line over the heading */
#define LVC_SHELF_OVER 36 /* the picture beside the two */
#define LVC_SHELF_ALL 0xFE /* LVC_CUSTOM_TAP's sub for the heading, else the cover's number */
#define LVC_TILE_H 54
#define LVC_TILE_GAP 6
#define LVC_TILES_H(n) (((n) + 1) / 2 * (LVC_TILE_H + LVC_TILE_GAP) - LVC_TILE_GAP)
#define LVC_PIC_H 48
#define LVC_PIC_R 10
#define LVC_PICS_H(n) (((n) + 1) / 2 * (LVC_PIC_H + LVC_TILE_GAP) - LVC_TILE_GAP)
#define LVC_CHIPS_H 34
#define LVC_BIGHERO_QR 182 /* the box of a QR code, and of what stands in for it */

typedef struct {
    int at; /* which of the page's shelves: below LVC_SHELVES */
    const char *head;
    int n;
    unsigned char no_all; /* non-zero: heading is static (no chevron or tap-all) */
    const char *over; /* a small line over the heading, a picture beside both; NULL none */
    const unsigned *over_px; /* LVC_SHELF_OVER squared; NULL none */
    struct {
        const unsigned *px; /* LVC_SHELF_SIDE square RGBA8888, corners cut */
        const char *title, *sub;
        const char *note; /* a small line under the artist; NULL none */
    } cell[LVC_SHELF_MAX];
} lvc_shelf_data;

#define LVC_SONGS_MAX 5
#define LVC_SONGS_HEAD_H (28 - LIST_ART_Y) /* the first cover as far under its heading as a shelf's */
#define LVC_SONGS_H(n) (LVC_SONGS_HEAD_H + (n) * LIST_ROW_H + 10) /* room to what follows */
#define LVC_SONGS_DOTS 0x40 /* added to LVC_CUSTOM_TAP's row: its "..."; LVC_SHELF_ALL: the heading */
typedef struct {
    const char *head;
    int n, playing; /* playing: a row, or -1 */
    unsigned char rank, no_all; /* rank: its number before each; no_all: as a shelf's */
    struct {
        const unsigned *px; /* LIST_ART square RGBA8888, corners cut */
        const char *title, *sub;
        int star;
    } row[LVC_SONGS_MAX];
} lvc_songs_data;

/* The head of an artist's list page (LVL_CIRCLE), at its places. */
#define LVC_ARTIST_H (AL_HEAD_END - AL_PHOTO_Y)
typedef struct {
    const unsigned *pic; /* AL_PHOTO_D squared, cut to the circle; NULL none */
    const char *pill[2], *glyph[2]; /* LVC_CUSTOM_TAP's sub: which */
} lvc_artist_data;

typedef struct {
    const char *glyph, *name, *value; /* glyph, value: NULL none */
    const unsigned *px; /* LVC_PIC_H squared, its left corners cut, in a card of pictures */
} lvc_tile;

typedef struct {
    const lvc_tile *tile; /* LVC_CUSTOM_TAP's sub: its number */
    int n;
    int pics; /* 1: tiles of LVC_PIC_H, each with its picture, the name on two lines */
} lvc_tiles_data;

#define LVC_CHIPS_MAX 8
typedef struct {
    int at, n; /* at: as a shelf's. LVC_CUSTOM_TAP's sub: which */
    const char *name[LVC_CHIPS_MAX];
} lvc_chips_data;

typedef struct {
    int side; /* the box's */
    const unsigned char *qr; /* in the box, else the glyph, else a spinner */
    int qr_size;
    const char *glyph, *title, *text, *status; /* status: beside a small spinner; NULL none */
} lvc_bighero_data;

int lvc_bighero_h(const lvc_bighero_data *d);
void lvc_tiles_init(void); /* registers these cards */
/* Where a shelf (lvc_shelf_data's `at`) stands. All pages share them: begin sets 0, suspend keeps lvc_shelf_off for wake. */
void lvc_shelf_to(int shelf, int off);
int lvc_shelf_off(int shelf);

#define LVC_PEQ_GRAPH_MAX 256

typedef struct {
    float db[LVC_PEQ_GRAPH_MAX]; /* sampled frequency response in dB across log 20 Hz..20 kHz */
    int n; /* number of samples (<= LVC_PEQ_GRAPH_MAX) */
    int range; /* 12, 18, or 24 dB */
    int band_x; /* >= 0: vertical highlight x fraction (0..256) of active band */
    const float *base; /* n samples of a second curve, drawn grey under the first; NULL none */
    int mini; /* no labels: the Equalizer page's small graph */
    int dim; /* the curve in grey: the Equalizer is off */
} lvc_peqgraph_data;

#define LVC_FADERS 10

typedef struct {
    short gain[LVC_FADERS]; /* tenths of a dB; past +-12 dB the thumb stays at the end. A drag moves in half dB */
    char freq[LVC_FADERS][8]; /* "31", "1.1k" */
    int n; /* faders shown, 1..LVC_FADERS */
    int active; /* -1 none, else the one dragged */
    const char *region; /* e.g. "Sub bass · 63 Hz · +3 dB" */
} lvc_faders_data;

/* Fullscreen software pixel-canvas view (patch/lvgl/lvpix.c): Tape, Vinyl, VU Meter (and future Pod View).
 * Draws a caller-owned RGBA8888 frame buffer on dirty rects, plus optional LVGL single-line ellipsis labels,
 * and forwards pointer events as LVPIX_* actions with arg = (y << 16) | (x & 0xffff). */
#define LVPIX_MAX_LABELS 4

enum {
    LVPIX_DOWN = 900,
    LVPIX_MOVE,
    LVPIX_UP,
    LVPIX_ABORT,
};

typedef struct {
    short x, y, w, h;
    unsigned char px, bold;
    unsigned rgb; /* 0xRRGGBB */
    const char *text; /* caller-owned UTF-8 string */
} lvpix_label;

typedef struct {
    const unsigned *frame; /* w x h RGBA8888 (red-first, same as lvh.bitmap) */
    int w, h;
    int want_move; /* 1: also emit LVPIX_MOVE while pressed */
    short ox,
        oy; /* the frame moved by one of them: ox either way (Tape's deck), oy down with its labels (patch/pagepull.c) */
    unsigned bg; /* 0xRRGGBB deck background fill shown behind a shifted frame when show_under is 0 */
    const unsigned *under; /* optional 320 x 450 parked page pixels (rows 30..479) shown behind a shifted frame */
    const unsigned *under_bar; /* optional 320 x 30 status bar strip (rows 0..29) */
    unsigned under_bar_rgb; /* fallback 0xRRGGBB for rows 0..29 when under_bar is NULL */
    unsigned char under_dim, show_under; /* black scrim 0..255 over exposed underlay; 1 to show underlay */
    const unsigned *fade_from; /* optional w x h old frame shown beneath frame during a crossfade */
    unsigned char fade_opa; /* 0..255 opacity of frame over fade_from when fade_from != NULL */
    int n_labels;
    lvpix_label label[LVPIX_MAX_LABELS];
} lvpix_model;

extern const lvu_view lvpix_view;
void lvpix_give(const lvpix_model *m);
void lvpix_reset(void);
void lvpix_dirty(int x, int y, int w, int h);
void lvpix_full(void);
unsigned lvu_touch_time(void);
