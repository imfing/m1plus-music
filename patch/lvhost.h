/* The stock side the pages drawn by LVGL share (patch/lvhost.c, docs/modules/lvgl.md). */
#pragma once
#include "lvpage.h"
#include "rowmenu.h"

typedef enum {
    LVH_PARK_INTERNAL = -1, /* may be covered, but handles its own left edge */
    LVH_PARK_BLOCKED = 0,
    LVH_PARK_READY = 1
} lvh_park_mode;

typedef struct {
    const char *name; /* in the log */
    const lvu_view *view;
    int (*begin)(void *win); /* the page's data, before LVGL starts: 0, or -1 (end is called) */
    void (*act)(int what, int arg); /* an action of the page's own */
    int (*work)(void); /* once a tick, the page in front: 1 when it did something */
    void (*front)(void); /* in front again after another window (may be NULL) */
    void (*leave)(void); /* the window ends, LVGL still up (may be NULL) */
    int (*log)(char *line, unsigned size,
               int part); /* the page's own lines, part 0, 1, ...; 0: no more (may be NULL) */
    void (*end)(void); /* frees the page's data; LVGL is down */
    int (*menu)(void); /* 1 while a widget over LVGL's view has the touches (may be NULL) */
    void (*dark)(void); /* four times a second while the screen is off and the page in front (may be NULL) */
    lvh_park_mode (*park)(void); /* read-only, may be probed during a gesture. Defaults to READY with wake. */
    void (*suspend)(void); /* save view state and release transient resources before LVGL goes down */
    void (*wake)(void); /* in front again, before LVGL starts: the view gets its model back; `front` follows */
    /* Home's (NULL: a page in a window of its own): LVGL could not start again, the window's own widgets show. */
    void (*lost)(void);
    /* A page that opens over itself, for another artist or list: its own data, put away meanwhile. NULL: the one that is
     * open is shown again instead. */
    void *data;
    unsigned size;
    int player; /* 1: page dispatches lvp_act / lvp_work / lvp_front / lvp_drop */
} lvh_page;

int lvh_open(const lvh_page *page); /* 0 once it is up (or already in front), -1: not, and nothing changed */
int lvh_open_sheet(const lvh_page *page); /* same, with vertical slide-up / slide-down modal transition */
int lvh_open_overlay(const lvh_page *page); /* floating overlay: no horizontal slide in/out, exposes lvh_under_pixels */
/* Explicit opens always go through the host, even with a live window: it may be parked under another page. */
int lvh_open_fullscreen(const lvh_page *page); /* 320 x 480 without the status bar */
int lvh_home(const lvh_page *page, void *win); /* over the widgets of Home's window: 0, or -1 and nothing changed */
int lvh_uncover_match(const lvh_page *page, int (*match)(void *data, int ctx),
                      int ctx); /* uncover topmost matching open instance: 2 front awake, 1 waking/parked, 0 none;
                                 * match: 0 no, 1 yes, 2 yes and it comes back on another view than it left */
void lvh_on_sleep(void (*fn)(void)); /* optional hook fired when this page is actually covered (never speculative) */
void lvh_back(void); /* closes the front LVGL page without flashing the one under it */
void lvh_after_modal(void); /* drops stale touches after a synchronous modal dialog closes */
void lvh_on_dark(void); /* screen off (patch/battery.c bp_light_off): mark active LVGL window away */
void lvh_on_wake(
    void); /* screen on (patch/battery.c bp_light_on): refresh top LVGL window synchronously before paint */
typedef void (*lvh_undo_fn)(void);
int lvh_toast(const char *text, int ms); /* non-blocking LVGL toast if an LVGL window is active (1 shown, 0 fallback) */
/* The caller replaces its own previous backup first. Exactly one of run or drop consumes the new one. */
void lvh_toast_undo(const char *text, lvh_undo_fn run, lvh_undo_fn drop);
void *lvh_volhud_target(void *win); /* lvh.view when win is the active LVGL window (no fs calls), else NULL */
void lvh_volhud(int val, int max_vol, int ms); /* non-blocking LVGL volume key HUD on lv_layer_top() */
int lvh_is_top(void); /* an LVGL page is currently the top window */
int lvh_is_covered(void); /* a dialog or modal currently covers the active LVGL page */
int lvh_unready(void); /* an overlay can open in a moment: a page is closing, or the one in front is waking */
int lvh_busy(void); /* an LVGL page is actively handling touch, scroll, slide or fade */
const unsigned *lvh_under_pixels(void); /* 320 x 450 XRGB8888 frame of the directly parked LVGL page, or NULL */
int lvh_under_shows(void *rec); /* 0: that page is Now Playing, and its frame is not (all of) this track's */
int lvh_under_aged(void); /* that frame was drawn in another theme or accent */
int lvh_under_refresh(void); /* draws that page again when it is Now Playing: 1 done, 0 not now, -1 cannot */
int lvh_under_relight(void); /* any page under Control Center in the new theme, crossfading: 1, 0 later, -1 none */
void lvh_turn(unsigned *px, int n); /* a stock page's picture from the other theme into this one */
int lvh_own_top(void); /* the page in front has the status bar's place too */
int lvh_player(void); /* open LVGL Now Playing over the front LVGL page (1 opened, 0 fall back to stock) */
int lvh_player_radio(void); /* open LVGL Radio Now Playing over the front LVGL page (1 opened, 0 fall back to stock) */
int lvh_queue(void); /* open LVGL Queue (over Now Playing) on the front LVGL page (1 opened, 0 fall back to stock) */
int lvh_play_queue(void *queue, int idx, int cls); /* play queue in LVGL Now Playing over front LVGL page */
unsigned lvh_us(void);
void lvh_bar(unsigned rgb); /* the status bar shown in this colour (0xRRGGBB), 0 as at rest: said at every tick */
void lvh_bar_over(unsigned rgb, int on); /* temporary overlay bar tint (Now Playing / Queue); leaves page bar intact */
unsigned lvh_bar_base(void); /* active page's rest status bar RGB (0xF2F2F7 on Light Settings, else paper/said) */
void lvh_bar_px(const unsigned *px); /* 320 x LVU_OVER RGBA8888 strip behind status bar, auto-dimmed with lvm_shade */
void lvh_bar_px_gen(const unsigned *px, unsigned gen); /* same with content generation counter for in-place updates */
void lvh_bar_px_dim(const unsigned *px, int dim); /* same with explicit 0..255 black dim (Control Center overlay) */
void lvh_seed(const unsigned *px); /* seed overlay lvh.bitmap before first paint (eliminates black open frame) */
void lvh_relight(void); /* refresh LVGL palette and cached theme images in place after a live theme change */
void lvh_morph_arm(int x, int y,
                   int side); /* next direct lvh_open morphs cover from (x, y, side) if view supports it */
void lvh_morph_arm_from(const lvu_morph *from); /* the same with all lvu_morph says of the page that is left */
void lvh_morph_clear(void); /* cancel an unused morph arm after a failed or non-LVGL open */
unsigned *lvh_snap(void); /* copy current LVGL frame into a newly allocated LVU_W x LVU_H buffer (caller frees) */
void lvh_under_bar(unsigned *rgb, const unsigned **bar_px); /* underlying page's status bar rgb or 320x30 strip */
unsigned lvh_paper(void); /* what the page stands on: black, or Light's paper */
unsigned lvh_mix(unsigned a, unsigned b, unsigned k); /* from a to b, k of LVU_SHOWN */
/* Row y of a page in a cover's colour (lvh_tone's) as it is shown: darker as m1_shade has it, or in Light a pale one. */
unsigned lvh_ground(unsigned bgr, unsigned y, unsigned a_top, unsigned a_bot, unsigned rows);
unsigned lvh_rgb(unsigned bgr); /* a colour word (red in the low byte) as 0xRRGGBB, or back */
void lvh_round(unsigned *px, int side, int r); /* a picture's corners cut in its alpha */
unsigned lvh_tone(unsigned key, const unsigned *px, int n); /* the album's colour, from n pixels unless it is known */

/* The album page's stock side (patch/lvalbum.c), for the page it opens over, which says fs_check when another window was in
 * front. */
void lvt_from(int item); /* the item whose cover the album page came out of */
int lvt_sleep(void), lvt_wake(void); /* another LVGL page opens over it; it is back: 1 when it is open */
void *lvt_data(unsigned *size); /* what is put away meanwhile: the same for the modules below */
void lvt_key_hint(unsigned key); /* the next lvt_load uses this cover key (cleared on load) */
void lvt_src_hint(const lib_src_t *src); /* the next lvt_load's row is this server's (cleared on load) */
int lvt_queried(void); /* the last lvt_load ran loadAlbumdetailList */
const lvd_model *lvt_load(void *win, unsigned cls,
                          void *row); /* row: not of the stock list; NULL: not an album it can show */
void lvt_act(int what, int arg); /* LVD_* */
int lvt_work(void), lvt_front(void);
void lvt_worker_poll(void); /* reap a finished album worker job while Now Playing stands over the album page */
int lvt_menu(void); /* a row menu of the page is open */
void lvt_pick(int row); /* LVM_ROW */
/* For Now Playing over it. */
const char *lvt_name(void *rec); /* the track's title, or its file name */
int lvt_start(int at, int how, void (*open)(void *queue, int idx, int cls)); /* plays; not 0: nothing started */
int lvt_on(void); /* an album page is open (standalone or over a list) */
int lvt_home(void *rec); /* the open album is that track's */
unsigned lvt_top(void); /* the open album page's first row, 0xRRGGBB; 0 with none */
const unsigned *lvt_cover(void); /* its cover, AH_ART squared; NULL: none, or not yet */
rowmenu_t *lvt_sheet(void *win); /* the window's track sheet */
/* A server's album `rec`, for its page's card and a list's sheet: the rows (`songs`: its tracks are there), and what a taken one does, `list` its tracks. lvt_srv_act is 1 when the download was removed. */
#define LVT_SRV_ROWS 12
int lvt_srv_rows(const lib_src_t *src, void *rec, int songs, int sheet, rowmenu_row_t *rows);
int lvt_srv_act(const lib_src_t *src, void *rec, void *list, int act);

/* Now Playing over an LVGL page (patch/lvplay.c). */
typedef int (*lvp_start_t)(int at, int how, void (*open)(void *queue, int idx, int cls)); /* as lvt_start */
/* Plays by `start`, then opens on rec (NULL: the track that started); item: its place in the list, -1 none. 0: it can not. */
int lvp_play(void *win, void *rec, int item, lvp_start_t start, int at, int how);
int lvp_now(void *win, int item); /* on the playing track; item: as above. 0: it can not */
int lvp_radio(void *win, int item); /* on the radio engine's station; item: as above. 0: it can not */
int lvplay_open_page(int starting); /* standalone LVGL Now Playing window (0 opened, -1 fallback to stock) */
int lvplay_open_radio(void); /* standalone LVGL Radio Now Playing window (0 opened, -1 fallback) */
int lvplay_open_queue(void); /* standalone LVGL Now Playing + Queue window (0 opened, -1 fallback to stock) */
void lvp_morph_from(int x, int y, int side); /* arm one-shot cover morph start box for next Now Playing open */
void lvp_morph_clear(void);
/* The next opening takes its first cover from this file ("file://...", "" none), as the row shows it. */
void lvp_lend(const char *url);
int lvp_on(void), lvp_work(void);
int lvp_ab_active(void); /* 1 while A-B Repeat loop is armed and active */
int lvp_fav(void *rec); /* playing track favorite/saved state (-1 hidden, 0 off, 1 on) */
void lvp_fav_add(void *rec); /* addMyFav with PLAYSONG_ID3INFO tag fill for Folder tracks */
int lvp_has_now(void); /* 1 when a track or radio station is active */
int lvp_over(void); /* open, without the status bar: the screen's top is its own */
int lvp_front(void); /* in front again; 1 when it is open */
int lvp_shows(void *rec); /* the track and its own cover have been on the page long enough to be drawn */
void lvp_bar_sync(void); /* sync status bar tint & ambient strip after an immediate redraw */
void lvp_bar_rearm(void); /* re-bind Now Playing's status-bar cover strip before the first uncovered paint */
const unsigned *lvp_under_strip(void); /* parked Now Playing's read-only 320x30 strip, or NULL */
void *lvp_under_strip_bmp(void); /* parked Now Playing's 320x30 strip bitmap_t for pre-destroy bar cover */
int lvp_act(int what, int arg); /* 1 when it was its own (LVN_*) */
void lvp_dark(void), lvp_drop(void);
void lvp_sleep(int overlay), lvp_wake(void);
void *lvp_data(unsigned *size);
int lvp_log(char *line, unsigned size);
void lvt_shut(void *win); /* closes any open row menu bound to this window */
void lvt_drop(void), lvt_end(void *win); /* the album is closed; the window ends */
void lvkb_config(lvk_cfg *c, const char *hint, const char *go_word, int max, unsigned flags);
void lvkb_release(void);
void lvkb_sync_layer(lvk_cfg *c);
