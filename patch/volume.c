/* The Volume page: our full-page volume screen for the status bar tap (docs/modules/volume.md).
 *
 * Copyright (c) 2026 Xin. MIT licence (see LICENSE).
 *
 * Stock opens its volume dialog (dialog/volume_dialog, modal) when the status bar's top strip is tapped (on_wm_tsup_fun 0x4cdb7c, `navigator_to_with_context(name, 2)` at 0x4cdc04). That call becomes vol_tap_open
 * (tools/pod.py VOLUME_SITE, payload hook 33, tap only, never on the boot path): our page is left alone when it is in front, brought to the front (its sub-pages closed) when it is in the stack, opened when it is
 * not, and stock's own call is made when it will not open or when stock's volume dialog is the window in front (its strip, opened by a volume key when the HUD cannot show, keeps stock's behaviour).
 * The hardware volume keys have their own HUD instead of stock's strip (payload hook 46, the Key HUD at the end of this file).
 *
 * The page holds the dialog's widgets by stock's names (vol_label, vol_slider, btn_dec, btn_add) and stock's own handlers are bound to them with the window as their context, as stock's dialog init binds them
 * (VOLUME_PINS): the slider's EVT_VALUE_CHANGING, the two buttons' EVT_CLICK, the window's EVT_KEY_UP (the hardware volume keys; the key handler is wrapped). The steps, the Max Volume cap, the Bluetooth volume,
 * set_devicevolume, the saves and reset_poweroptions_timer are stock's code; nothing of them is repeated here. Stock's refresh (0x47e0c4) writes vol_label and sets the slider from the volume word; the number
 * (pod_volnum) and the grey line (pod_volinfo) are ours, written from the same words after stock's code ran.
 *
 * Two traps of running the dialog's code on another window. Stock's refresh branches on the word volume_showpage (1: the key strip's widgets, otherwise the page's), so the page stores 2 before every refresh (the
 * only write of ours into stock's state). And every stock handler ends in the reset 0x47e88c, which adds the dialog's 3 s auto-close timer to the window (its callback closes the window, id in the property
 * "timer_idex"): our handler is bound to the same events first, so it runs after stock's, and removes that timer with stock's own stop (0x47e458); the key wrapper does it itself because stock's key handler
 * returns RET_STOP. If our handler cannot be bound, stock's is not bound either. The dialog's own timer, 0x12c / 0x12d and pointer-up handlers are never bound.
 *
 * The bar: vol_slider is stock's and invisible (it keeps the touch and the drag); over it pod_volbar, an insensitive view, is painted in its own EVT_BEFORE_PAINT from four baked images (a capsule track, a capsule fill
 * blitted up to the value so its edge is a straight cut, the speaker glyph in white and in black, split at the edge) and a Max tick. Every refresh invalidates it. Under the card, three rows (Max Volume, Equalizer, Volume &
 * Sound) are the generic Settings rows (patch/m1plus.c); volpage_go opens their pages without a second window.
 */
#include "offsets.inc"
#include "stock.h"
#include "common.h"
#include "home.h"
#include "i18n.h"
#include "peqout.h"
#include "entries.h"
#include "lvhost.h"
#include "lvset.h"

#define volume_word (*(volatile int *)G_VOLUME)
#define bt_volume (*(volatile int *)BT_VOLUME)
#define max_volume (*(volatile int *)MAX_VOLUME)
#define headset_output (*(volatile int *)HEADSET_OUTPUT)
#define VOLP_WINDOW "m1plus_volume_page" /* the page's window (the asset's root name) */
#define VOLP_BLUETOOTH 2 /* headset_output: stock's Bluetooth output */

static int vp_value(void) {
    int v = headset_output == VOLP_BLUETOOTH ? bt_volume : volume_word;
    return v < 0 ? 0 : v > 100 ? 100 : v;
}

/* One 1:1 blit of the part [sx, sx + w) of an image of height h at x, y. */
static void vp_blit(void *canvas, void *bmp, int sx, int w, int h, int x, int y) {
    int src[4], dst[4];
    if (!bmp || w <= 0) return;
    src[0] = sx, src[1] = 0, src[2] = w, src[3] = h;
    dst[0] = x, dst[1] = y, dst[2] = w, dst[3] = h;
    canvas_draw_image(canvas, bmp, src, dst);
}

/* Half the tick's length in pixel column c of a w x h capsule: h / 2 - inset in the straight part; in the half circles of the capsule's ends (radius h / 2) the half chord at the column's centre, less 1 px, so the tick
 * stays inside the outline. 0: none fits. */
static int vp_chord(int c, int w, int h2, int inset) {
    int r = h2 / 2, half = r - inset, d = c < w - 1 - c ? c : w - 1 - c, dx2, v, h = 0;
    if (d >= r) return half;
    dx2 = 2 * r - (2 * d + 1); /* twice the distance from the circle's centre */
    v = r * r - dx2 * dx2 / 4; /* the half chord squared (floor) */
    while ((h + 1) * (h + 1) <= v) h++;
    return h - 1 < half ? h - 1 : half;
}

/* The Max tick on a w x h capsule (VB_TICK_W wide, inset short of the top and bottom, shortened in the ends) at max_volume * w / 100, kept inside; none on Bluetooth (stock does not apply Max Volume there) or at 100. */
static void vol_tick(void *canvas, int w, int h, int inset) {
    int tx, half, h2;
    if (headset_output == VOLP_BLUETOOTH || max_volume < 0 || max_volume >= 100) return;
    tx = max_volume * w / 100 - VB_TICK_W / 2;
    tx = tx < 0 ? 0 : tx > w - VB_TICK_W ? w - VB_TICK_W : tx;
    half = vp_chord(tx, w, h, inset), h2 = vp_chord(tx + VB_TICK_W - 1, w, h, inset);
    half = h2 < half ? h2 : half; /* (the shorter of the tick's columns: it stays inside the capsule's end) */
    if (half <= 0) return;
    ui_fill_color(canvas, VB_TICK);
    canvas_fill_rect(canvas, tx, h / 2 - half, VB_TICK_W, 2 * half);
}

/* The second card's rows (k: 0 Max Volume, 1 Equalizer, 2 Volume & Sound; the generic row handler of patch/m1plus.c calls this for the Volume page's rows): the target page by its window, as the pull-down's tiles do: in the stack, its
 * sub-pages are closed and it is restacked; else it is opened. */
void volpage_go(int k) {
    if (k == 0)
        pd_open_page("m1plus_psmaxvol_page", pod_open_psmaxvol, 0);
    else if (k == 1)
        pd_open_page("m1plus_peq_page", pod_open_peq, 0);
    else if (k == 2)
        pd_open_page("m1plus_psvolume_page", pod_open_psvolume, 0);
}

static int vp_top_is(const char *name) {
    void *wm = window_manager(), *top = wm ? window_manager_get_top_window(wm) : (void *)0;
    const char *nm = top ? *(const char **)((char *)top + WIDGET_NAME) : (const char *)0;
    return nm && !strcmp(nm, name);
}

/* Tap for Volume (VOLTAP_FILE, ours): 0 off, anything else on (the default). */
int vol_tap_on(void) { return set_read(VOLTAP_FILE, '1') != '0'; }

int vol_tap_toggle(void) { return home_set_digit(VOLTAP_FILE, !vol_tap_on(), 1); }

/* The hook at on_wm_tsup_fun's navigator_to_with_context("dialog/volume_dialog", 2) (the arguments are stock's: the delay slot still loads the name).
 * Stock's strip in front: stock's call. Tap for Volume off, or a page that has the bar's place: nothing. Else our page, or stock's call if it will not open. */
int vol_tap_open(const char *name, int ctx) {
    if (vp_top_is("volume_dialog")) return navigator_to_with_context(name, (const void *)(long)ctx);
    if (!vol_tap_on() || lvh_own_top()) return RET_OK;
    if (pd_open_page(VOLP_WINDOW, pod_open_volume, 1)) return RET_OK;
    return navigator_to_with_context(name, (const void *)(long)ctx);
}

/* The Key HUD (docs/modules/volume.md "Key HUD"): a hardware volume key steps the volume and shows a capsule just under the status bar for VH_MS after the last press, instead of stock's modal strip (which freezes the page
 * under it). The HUD is a view added as the top main window's last child (as pod_confirm_dialog's scrim), insensitive, painted in its own EVT_BEFORE_PAINT like the Volume page's bar (Max tick included) from two baked capsules and the page's
 * glyphs, with the number a label child. One at a time (vh); a press on another top window moves it. The step is stock's: VOLP_ADD / VOLP_DEC with the view as the window (their refresh looks up the dialog's widget names
 * in it and finds none, so no page's own widget of those names is touched), then VOLP_STOP removes the 3 s auto-close timer they add to it. The timer only hides the view; it is destroyed with its window. */
static struct {
    void *win, *view, *label, *track, *fill, *ink, *glyph;
    unsigned timer, gen;
} vh __attribute__((section(".scratch")));

static unsigned vh_gen __attribute__((section(".scratch")));

void vol_relight(void) { ++vh_gen; }

static void vh_free(void) {
    if (vh.track) bitmap_destroy(vh.track);
    if (vh.fill) bitmap_destroy(vh.fill);
    if (vh.ink) bitmap_destroy(vh.ink);
    if (vh.glyph) bitmap_destroy(vh.glyph);
    memset(&vh, 0, sizeof vh);
}

/* The window under it went (children are destroyed with it): the images are freed and the timer ends. Called directly before the destroy of a HUD on another window (the destroy's own event then finds ctx != vh.view). */
static int vh_gone(void *ctx, void *e) {
    (void)e;
    if (ctx != vh.view) return RET_OK;
    if (vh.timer) widget_remove_timer(ctx, vh.timer);
    vh_free();
    return RET_OK;
}

/* The timer ends: the view is only hidden (hidden, it paints nothing and takes no touch); it, its label and the images stay until the window goes (vh_gone), and the next press on the same window shows it again. */
static int vh_tick(const void *timer) {
    (void)timer;
    vh.timer = 0;
    if (vh.view) widget_set_visible(vh.view, 0, 0);
    return RET_REMOVE;
}

/* vh.view's EVT_BEFORE_PAINT: the track, the fill up to the value (a straight cut), the Max tick, the glyph dark over the fill and white over the track, as vp_paint's. */
static int vh_paint(void *ctx, void *e) {
    void *canvas = e ? *(void **)((char *)e + EVENT_PAINT_CANVAS) : (void *)0;
    int fw, ix = VH_ICON_CX - VB_ICON / 2, iy = (VH_H - VB_ICON) / 2, cut;
    if (!canvas || ctx != vh.view || !vh.track || !vh.fill) return RET_OK;
    fw = vp_value() * VH_W / 100;
    vp_blit(canvas, vh.track, 0, VH_W, VH_H, 0, 0);
    vp_blit(canvas, vh.fill, 0, fw, VH_H, 0, 0);
    vol_tick(canvas, VH_W, VH_H, VH_TICK_INSET);
    cut = fw - ix < 0 ? 0 : fw - ix > VB_ICON ? VB_ICON : fw - ix;
    vp_blit(canvas, vh.ink, 0, cut, VB_ICON, ix, iy);
    vp_blit(canvas, vh.glyph, cut, VB_ICON - cut, VB_ICON, ix + cut, iy);
    return RET_OK;
}

/* The number, right aligned inside the right cap: the label is as wide as its text, so its alignment does not matter. */
static void vh_number(void) {
    char buf[16];
    int tw;
    snprintf(buf, sizeof buf, "%d", vp_value());
    widget_set_text_utf8(vh.label, buf);
    tw = m1_text_w(vh.label, widget_get_text(vh.label));
    widget_move(vh.label, VH_NUM_R - tw - 1, 0);
    widget_resize(vh.label, tw + 2, VH_H);
}

static void vh_style(void *w, const char *prop, unsigned val) {
    static const char *const state[3] = {"normal", "disable", "focused"};
    unsigned v[4]; /* value_t: type at 0, the uint32 at 8 */
    char name[32];
    int i;
    for (i = 0; i < 3; ++i) {
        memset(v, 0, sizeof v);
        value_set_uint32(v, val);
        snprintf(name, sizeof name, "%s:%s", state[i], prop);
        widget_set_style(w, name, v);
    }
}

/* The view on win (the screen rectangle VH_X, VH_Y, converted by the window's own position), its label and images; 0 and nothing left behind when any of them fails. */
static int vh_make(void *win) {
    void *view = view_create(win, VH_X - *(int *)((char *)win + W_X), VH_Y - *(int *)((char *)win + W_Y), VH_W, VH_H);
    if (!view) return 0;
    memset(&vh, 0, sizeof vh);
    vh.win = win, vh.view = view, vh.gen = vh_gen;
    if (!widget_on(view, EVT_DESTROY, (void *)vh_gone, view)) {
        vh_free();
        widget_destroy(view);
        return 0;
    }
    widget_set_name(view, "pod_volhud");
    widget_set_sensitive(view, 0);
    vh.label = label_create(view, 0, 0, VH_W, VH_H);
    vh.track = m1_asset_rgba(win, "pod_volhud_track", VH_W, VH_H, 0);
    vh.fill = m1_asset_rgba(win, "pod_volhud_fill", VH_W, VH_H, 0);
    vh.ink = m1_asset_rgba(win, "pod_vol_ink", VB_ICON, VB_ICON, 0);
    vh.glyph = m1_asset_rgba(win, "pod_ci_volume", VB_ICON, VB_ICON, 0);
    if (!vh.label || !vh.track || !vh.fill || !vh.ink || !vh.glyph ||
        !widget_on(view, EVT_BEFORE_PAINT, (void *)vh_paint, view)) {
        /* the images freed and the state clear before the destroy, as for a HUD on another window */
        vh_gone(view, (void *)0);
        widget_destroy(view);
        return 0;
    }
    widget_set_sensitive(vh.label, 0);
    vh_style(vh.label, "font_size", VH_NUM_PX);
    vh_style(vh.label, "text_color", VH_NUM);
    return 1;
}

static int vh_stock(int ctx) { return navigator_to_with_context((const char *)VOLKEY_NAME, (const void *)(long)ctx); }

/* The hook at on_wm_keyup_fun's navigator_to_with_context("dialog/volume_dialog", 1) (tools/pod.py VOLKEY_SITE, payload hook 46; a press of a key, never the boot path): a0 is the key event (stock's loads of a0 are nopped),
 * a1 = 1. Anything but a volume key over the top main window itself (a dialog or a popup in front would hold the HUD under its snapshot, stock's own strip is one) or a HUD that cannot be made: stock's call, no step. */
int vol_key_open(void *event, int ctx) {
    void *wm = window_manager(), *win, *lv_tgt;
    int key = event ? *(int *)((char *)event + EV_KEY) : 0;
    unsigned n;
    if (!wm || (key != KEY_VOL_UP && key != KEY_VOL_DOWN)) return vh_stock(ctx);
    win = window_manager_get_top_main_window(wm);
    if (!win || window_manager_get_top_window(wm) != win) return vh_stock(ctx);
    if ((lv_tgt = lvh_volhud_target(win)) != (void *)0) {
        if (vh.view) {
            void *old = vh.view;
            vh_gone(old, (void *)0);
            widget_destroy(old);
        }
        ((int (*)(void *, void *))(key == KEY_VOL_UP ? VOLP_ADD : VOLP_DEC))(lv_tgt, (void *)0);
        ((void (*)(void *))VOLP_STOP)(lv_tgt);
        if (m1_screen_lit()) {
            lvh_volhud(vp_value(), headset_output == VOLP_BLUETOOTH ? 0 : max_volume, VH_MS);
            lvset_refresh_volume();
        }
        return RET_OK;
    }
    if (vh.view && (vh.win != win || vh.gen != vh_gen)) {
        void *old =
            vh.view; /* a HUD on another window or stale theme: destroyed here (the window manager's key handler, not one of its own callbacks); vh_gone first so the state is clear whatever the destroy does */
        vh_gone(old, (void *)0);
        widget_destroy(old);
    }
    if (!vh.view && !vh_make(win)) return vh_stock(ctx);
    n = widget_count_children(win);
    if (n > 1 && widget_get_child(win, n - 1) != vh.view)
        widget_restack(vh.view, n - 1); /* over a child the window made after the HUD */
    widget_set_visible(vh.view, 1, 0); /* (hidden by the timer) */
    ((int (*)(void *, void *))(key == KEY_VOL_UP ? VOLP_ADD : VOLP_DEC))(vh.view, (void *)0);
    ((void (*)(void *))VOLP_STOP)(vh.view);
    vh_number();
    widget_invalidate_force(vh.view, (void *)0);
    if (vh.timer) widget_remove_timer(vh.view, vh.timer);
    vh.timer = widget_add_timer(vh.view, vh_tick, VH_MS);
    if (!vh.timer) widget_set_visible(vh.view, 0, 0); /* (nothing would hide it) */
    return RET_OK;
}
