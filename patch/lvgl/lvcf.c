/* The LVGL Cover Flow view (docs/modules/coverflow.md, docs/modules/lvgl.md): portrait and 90-degree landscape
 * 3D cover carousel, rubber-band drag/fling/cubic-ease snap, tap-to-open / tap-side-to-center, Gaussian scrubber
 * with bubble and counter, portrait marquee captions, preparing screen, and unified Liquid Glass navbar / menu.
 * patch/lvcover.c is the stock side.
 */
#include "lvcore.h"

#define CFV_H CF_VIEW_H /* shelf offset units per album (matches coverflow.c) */
#define CFV_ONE 65536
#define CFV_SAMPLES 8
#define CFV_CAP_X 16
#define CFV_CAP_W (LVU_W - 2 * CFV_CAP_X)
#define CFV_ALBUM_Y (CF_COVER_Y + 229) /* 318 */
#define CFV_ARTIST_Y (CFV_ALBUM_Y + 34) /* 352 */
#define CFV_TITLE_X 60
#define CFV_CANCEL_W 124
#define CFV_CANCEL_H 42
#define CFV_CANCEL_X ((LVU_W - CFV_CANCEL_W) / 2)
#define CFV_CANCEL_Y 248
#define CFV_BUB_HW (SG_BUBBLE >> 1)

static const unsigned char cfv_bell_tab[49] = {
    255, 226, 199, 176, 155, 137, 121, 107, 94, 83, 73, 65, 57, 50, 44, 39, 35, 31, 27, 24, 21, 19, 16, 14, 13,
    11,  10,  9,   8,   7,   6,   5,   5,   4,  4,  3,  3,  3,  2,  2,  2,  2,  1,  1,  1,  1,  1,  1,  1};

typedef char cfv_tick_pitch_check
    [(CF_TICK_X1 - CF_TICK_X0) % (CF_TICKS - 1) == 0 && (CFL_TICK_X1 - CFL_TICK_X0) % (CF_TICKS - 1) == 0 ? 1 : -1];

static struct {
    const lvcf_model *m;
    lv_obj_t *root, *nav;
    lvu_roll album_roll, artist_roll;
    unsigned roll_t0;
    int val, off; /* committed album index; drag/snap offset in CFV_H units per album */
    int drag, active, interrupted, scrub, cancel_down;
    int down_x, down_y, origin, base_off, reach;
    int sx[CFV_SAMPLES], st[CFV_SAMPLES], sample, samples;
    int snapping, snap_from, snap_to, snap_ms;
    unsigned snap_t0;
    int scrub_pop, scrub_x, scrub_x_to, scrub_has_x; /* scrubber bloom 0..256 & smooth x */
    unsigned scrub_then;
    char last_bub[24], last_cnt[32];
    int last_bub_small;
    int roll_on;
    char title_fit[96];
    /* Cached SG_BUBBLE x SG_BUBBLE composited scrub bubble glass + 2x2 blur scratch. */
    unsigned *bub_buf;
    lv_image_dsc_t bub_dsc;
    int bub_cache_ok, bub_cache_c, bub_cache_frac, bub_cache_by, bub_cache_light, bub_cache_tinted;
    unsigned bub_cache_accent;
} cfv;

void lvcf_reset(void) {
    if (cfv.bub_buf) lvu_host.release(cfv.bub_buf);
    cfv.bub_buf = NULL;
    cfv.bub_cache_ok = 0;
}

static int cfv_bub_ensure_buf(void) {
    if (cfv.bub_buf) return 1;
    cfv.bub_buf = lvu_host.alloc((unsigned)(SG_BUBBLE * SG_BUBBLE + 2 * CFV_BUB_HW * CFV_BUB_HW) * 4u);
    if (!cfv.bub_buf) return 0;
    lvu_image_dsc(&cfv.bub_dsc, SG_BUBBLE, SG_BUBBLE, cfv.bub_buf, 0);
    return 1;
}

static int cfv_clamp(int v, int lo, int hi) { return v < lo ? lo : v > hi ? hi : v; }
static int cfv_fdiv(int a, int b) { return a / b - (a % b < 0); }
static int cfv_drag_px(void) { return cfv.m->land ? CFL_DRAG_PX : DRAG_PX; }
static int cfv_tick_x0(void) { return cfv.m->land ? CFL_TICK_X0 : CF_TICK_X0; }
static int cfv_tick_span(void) { return (cfv.m->land ? CFL_TICK_X1 : CF_TICK_X1) - cfv_tick_x0(); }
static int cfv_tick_pitch(void) { return cfv_tick_span() / (CF_TICKS - 1); }

static int cfv_bell(int d, int sigma) {
    int k = d * d * 8 / (sigma * sigma);
    return k < (int)sizeof cfv_bell_tab ? cfv_bell_tab[k] : 0;
}

/* Visual centre album and fractional offset in [-CFV_ONE/2, CFV_ONE/2]. */
static int cfv_visual(int *c, int *frac) {
    int n = cfv.m ? cfv.m->count : 0, p, k, f;
    if (n <= 0) return 0;
    p = cfv.val * CFV_ONE - (int)((int64_t)cfv.off * CFV_ONE / CFV_H);
    k = cfv_fdiv(p + CFV_ONE / 2, CFV_ONE);
    if (k < 0) k = 0;
    if (k > n - 1) k = n - 1;
    f = p - k * CFV_ONE;
    if (f < -CFV_ONE / 2) f = -CFV_ONE / 2;
    if (f > CFV_ONE / 2) f = CFV_ONE / 2;
    *c = k, *frac = f;
    return 1;
}

static int cfv_bound(int albums) {
    int n = cfv.m ? cfv.m->count : 0;
    if (n <= 0) return 0;
    return cfv_clamp(albums, cfv.val - (n - 1), cfv.val);
}

static int cfv_rubber(int off) {
    int lo = cfv_bound(-0x7fff) * CFV_H, hi = cfv_bound(0x7fff) * CFV_H;
    int m = CFV_H * OVER_NUM / OVER_DEN, x;
    if (off > hi)
        x = off - hi, off = hi + m * x / (x + 2 * m);
    else if (off < lo)
        x = lo - off, off = lo - m * x / (x + 2 * m);
    return off;
}

static int cfv_unrubber(int off) {
    int lo = cfv_bound(-0x7fff) * CFV_H, hi = cfv_bound(0x7fff) * CFV_H;
    int m = CFV_H * OVER_NUM / OVER_DEN, s;
    if (off > hi)
        s = off - hi, off = hi + (s >= m ? 64 * m : 2 * m * s / (m - s));
    else if (off < lo)
        s = lo - off, off = lo - (s >= m ? 64 * m : 2 * m * s / (m - s));
    return off;
}

static void cfv_sync_captions(void) {
    int show = cfv.m && cfv.m->screen == LVCF_SCR_COVERS && !cfv.m->land && cfv.m->count > 0;
    int changed = 0;
    lv_obj_set_hidden(cfv.album_roll.o, !show);
    lv_obj_set_hidden(cfv.artist_roll.o, !show);
    if (!show) {
        cfv.roll_on = 0;
        return;
    }
    changed |= lvu_roll_set(&cfv.album_roll, cfv.m->album ? cfv.m->album : "");
    changed |= lvu_roll_set(&cfv.artist_roll, cfv.m->artist ? cfv.m->artist : "");
    if (changed) cfv.roll_t0 = lvu_host.now_ms(), cfv.roll_on = 1;
}

static void cfv_commit(void) {
    int n = cfv.m ? cfv.m->count : 0, q, v;
    if (n <= 0) return;
    q = cfv.snap_to / CFV_H;
    v = cfv_clamp(cfv.val - q, 0, n - 1);
    cfv.off = 0, cfv.snapping = 0, cfv.val = v;
    lvu_ask(LVCF_COMMIT, v);
    if (cfv.root) lv_obj_invalidate(cfv.root);
}

static void cfv_snap(int albums) {
    int d;
    cfv.snap_from = cfv.off;
    cfv.snap_to = cfv_bound(albums) * CFV_H;
    d = LV_ABS(cfv.snap_to - cfv.snap_from);
    if (!d) {
        cfv_commit();
        return;
    }
    cfv.snap_ms = SNAP_BASE_MS + SNAP_ALBUM_MS * d / CFV_H;
    if (cfv.snap_ms > SNAP_MAX_MS) cfv.snap_ms = SNAP_MAX_MS;
    cfv.snap_t0 = lvu_host.now_ms();
    cfv.snapping = 1;
    if (cfv.root) lv_obj_invalidate(cfv.root);
}

static void cfv_track(int lx, int ly, int t) {
    int dx = lx - cfv.down_x, dy = ly - cfv.down_y;
    if (LV_ABS(dx) > cfv.reach) cfv.reach = LV_ABS(dx);
    if (LV_ABS(dy) > cfv.reach) cfv.reach = LV_ABS(dy);
    if (!cfv.active && LV_ABS(dx) >= DRAG_START && LV_ABS(dx) >= LV_ABS(dy))
        cfv.active = 1, cfv.origin = cfv.down_x + (dx > 0 ? DRAG_START : -DRAG_START);
    if (cfv.active) {
        int off = cfv.base_off + (lx - cfv.origin) * CFV_H / cfv_drag_px();
        cfv.off = cfv_rubber(off);
    }
    cfv.sample = (cfv.sample + 1) % CFV_SAMPLES;
    cfv.sx[cfv.sample] = lx, cfv.st[cfv.sample] = t;
    if (cfv.samples < CFV_SAMPLES) ++cfv.samples;
}

static int cfv_fling(void) {
    int newest = cfv.sample, old = newest, k, dt;
    for (k = 1; k < cfv.samples; ++k) {
        int j = (newest - k + CFV_SAMPLES) % CFV_SAMPLES;
        if (cfv.st[newest] - cfv.st[j] > FLING_WINDOW) break;
        old = j;
    }
    dt = cfv.st[newest] - cfv.st[old];
    if (dt <= 0) return 0;
    return cfv_clamp((cfv.sx[newest] - cfv.sx[old]) * FLING_MS * CFV_H / (dt * cfv_drag_px()), -3 * CFV_H, 3 * CFV_H);
}

static int cfv_index_at(int x) {
    int n = cfv.m ? cfv.m->count : 0, x0 = cfv_tick_x0(), span = cfv_tick_span();
    return n < 2 ? 0 : cfv_clamp(((x - x0) * (n - 1) + span / 2) / span, 0, n - 1);
}

static int cfv_tick_pos(int p256) {
    int n = cfv.m ? cfv.m->count : 0, x0 = cfv_tick_x0(), span = cfv_tick_span();
    return n < 2 ? x0 : x0 + cfv_clamp(p256 * span / ((n - 1) * 256), 0, span);
}

static unsigned cfv_blend(unsigned bg, unsigned ink, int a) {
    unsigned c = 0;
    int s;
    for (s = 0; s < 24; s += 8) {
        int b = (int)(bg >> s & 0xff), i = (int)(ink >> s & 0xff);
        c |= (unsigned)(b + (i - b) * a / 255) << s;
    }
    return c;
}

static void cfv_band_fill(lv_layer_t *l, int x, int y, int w, int h, unsigned col) {
    if (cfv.m->land)
        lvu_put_fill(l, CFL_SCRUB_H - y - h, CFL_Y + x, h, w, col, 255, 0);
    else
        lvu_put_fill(l, x, CF_SCRUB_Y + y, w, h, col, 255, 0);
}

static void cfv_set_pop(void *o, int32_t v) {
    (void)o;
    cfv.scrub_pop = v;
    if (cfv.root) lv_obj_invalidate(cfv.root);
}

static void cfv_anim_pop(int to, int ms) {
    lv_anim_t a;
    lv_anim_delete(&cfv.scrub_pop, NULL);
    lv_anim_init(&a);
    lv_anim_set_var(&a, &cfv.scrub_pop);
    lv_anim_set_exec_cb(&a, cfv_set_pop);
    lv_anim_set_values(&a, cfv.scrub_pop, to);
    lv_anim_set_duration(&a, (uint32_t)ms);
    lv_anim_set_path_cb(&a, lv_anim_path_ease_out);
    lv_anim_start(&a);
}

static void cfv_draw_scrubber(lv_layer_t *l, int c, int frac) {
    int x0 = cfv_tick_x0(), pitch = cfv_tick_pitch(), ty = cfv.m->land ? CFL_TICK_Y : CF_TICK_Y;
    int dy = cfv.m->land ? CFL_DOT_DY : CF_DOT_DY, pop = cfv.scrub_pop, i;
    int px_album = cfv_tick_pos(c * 256 + (frac >> 8));
    int px0 = cfv.scrub_has_x ? px_album + (cfv.scrub_x - px_album) * pop / 256 : px_album;
    int xc = x0 + cfv_clamp((px0 - x0 + pitch / 2) / pitch, 0, CF_TICKS - 1) * pitch;
    int sigma = CF_REST_SIGMA + (CF_DRAG_SIGMA - CF_REST_SIGMA) * pop / 256;
    int base_h = CF_REST_H + (CF_DRAG_H - CF_REST_H) * pop / 256;
    int bump_h = CF_REST_BUMP + (CF_DRAG_BUMP - CF_REST_BUMP) * pop / 256;
    int base_a = CF_REST_A + (CF_DRAG_A - CF_REST_A) * pop / 256;
    int bump_a = CF_REST_DA + (CF_DRAG_DA - CF_REST_DA) * pop / 256;
    unsigned bg = lvu_pal.bg, ink = lvu_pal.text, acc = cfv_blend(ink, lvu_accent(ink), pop * 255 / 256);
    for (i = 0; i < CF_TICKS; ++i) {
        int x = x0 + i * pitch, g = cfv_bell(LV_ABS(x - xc), sigma);
        int h = base_h + (bump_h * g + 128) / 256;
        int a = base_a + (bump_a * g + 128) / 256;
        unsigned col = cfv_blend(bg, cfv_blend(ink, acc, g), a);
        cfv_band_fill(l, x - 1, ty - h / 2, CF_TICK_W, h, col);
    }
    if (pop > 0) {
        int nh = CF_REST_H + (CF_NEEDLE_H - CF_REST_H) * pop / 256;
        cfv_band_fill(l, px0 - 1, ty - nh / 2, CF_NEEDLE_W, nh, cfv_blend(bg, ink, pop * 255 / 256));
        if (cfv.m->play_at >= 0) {
            int dx = cfv_tick_pos(cfv.m->play_at * 256), y = ty - dy;
            unsigned dc = cfv_blend(bg, ink, CF_DOT_A * pop / 256);
            cfv_band_fill(l, dx - CF_DOT / 2, y + 1, CF_DOT, CF_DOT - 2, dc);
            cfv_band_fill(l, dx - CF_DOT / 2 + 1, y, CF_DOT - 2, CF_DOT, dc);
        }
    }
}

static void cfv_on_draw(lv_layer_t *l) {
    const lvcf_model *m = cfv.m;
    lvu_put_fill(l, 0, 0, LVU_W, LVU_H, lvu_pal.bg, 255, 0);
    if (!m) return;
    if (m->screen == LVCF_SCR_COVERS && m->count > 0) {
        int c = 0, frac = 0, fw = 0, fh = 0;
        if (cfv_visual(&c, &frac) && m->render) {
            const unsigned *px = m->render(c, frac, &fw, &fh);
            if (px && fw > 0 && fh > 0) {
                lv_image_dsc_t d;
                lvu_image_dsc(&d, fw, fh, px, 0);
                lvu_put_image(l, &d, 0, m->land ? CFL_Y : CF_COVER_Y, 256, 255);
            }
        }
        if (m->has_scrub) {
            cfv_draw_scrubber(l, c, frac);
            if (cfv.scrub_pop > 0 && !m->land) {
                const char *bub = cfv.scrub ? (m->bub ? m->bub : "") : cfv.last_bub;
                const char *cnt = cfv.scrub ? (m->cnt ? m->cnt : "") : cfv.last_cnt;
                int bsmall = cfv.scrub ? m->bub_small : cfv.last_bub_small;
                int pop = cfv.scrub_pop, fade = (256 - pop) * 255 / 256;
                if (cfv.scrub) {
                    lv_strlcpy(cfv.last_bub, bub, sizeof cfv.last_bub), cfv.last_bub_small = m->bub_small;
                    lv_strlcpy(cfv.last_cnt, cnt, sizeof cfv.last_cnt);
                }
                if (*bub) {
                    int bx = (LVU_W - SG_BUBBLE) / 2;
                    int by = CF_COVER_Y + CF_TOP + (ART_SIZE - SG_BUBBLE) / 2 + (256 - pop) * 8 / 256;
                    int blur_opa = pop > 24 ? pop * 255 / 256 : 0;
                    if (cfv.bub_cache_ok && cfv.bub_buf && pop == 256 && lvu_alpha == 255 && !lvu_freeze_active() &&
                        cfv.bub_cache_c == c && cfv.bub_cache_frac == frac && cfv.bub_cache_by == by &&
                        cfv.bub_cache_light == lvu_host.light && cfv.bub_cache_tinted == lvu_host.tinted &&
                        cfv.bub_cache_accent == lvu_pal.accent) {
                        lvu_put_glass_cached(l, bx, by, SG_BUBBLE, SG_BUBBLE, CFL_BUBBLE_R, 14, 4, 34, &cfv.bub_dsc);
                    } else {
                        cfv.bub_cache_ok = 0; /* lvu_put_glass_2x overwrites cfv.bub_buf before any capture */
                        if (lvu_put_glass_2x(l, bx, by, SG_BUBBLE, SG_BUBBLE, CFL_BUBBLE_R, 232 * pop / 256, 0,
                                             blur_opa, 14, 4, 34 * pop / 256,
                                             blur_opa > 0 && cfv_bub_ensure_buf() ? cfv.bub_buf : NULL, &cfv.bub_dsc,
                                             pop == 256)) {
                            cfv.bub_cache_ok = 1;
                            cfv.bub_cache_c = c;
                            cfv.bub_cache_frac = frac;
                            cfv.bub_cache_by = by;
                            cfv.bub_cache_light = lvu_host.light;
                            cfv.bub_cache_tinted = lvu_host.tinted;
                            cfv.bub_cache_accent = lvu_pal.accent;
                        }
                    }
                    lvu_put_text(l, bub, bx, by, SG_BUBBLE, SG_BUBBLE, bsmall ? SG_BUBBLE_PX_YEAR : SG_BUBBLE_PX,
                                 ((unsigned)fade << 24) | lvu_pal.text, LV_TEXT_ALIGN_CENTER, 1);
                }
                if (*cnt)
                    lvu_put_text(l, cnt, 0, CF_COUNT_Y, LVU_W, CF_COUNT_H, CF_COUNT_PX,
                                 ((unsigned)fade << 24) | lvu_pal.text2, LV_TEXT_ALIGN_CENTER, 1);
            }
        }
    } else if (m->screen == LVCF_SCR_PREP) {
        if (m->status && *m->status)
            lvu_put_text(l, m->status, 16, 188, LVU_W - 32, 28, 18, lvu_pal.text2, LV_TEXT_ALIGN_CENTER, 1);
        lvu_put_glass(l, CFV_CANCEL_X, CFV_CANCEL_Y, CFV_CANCEL_W, CFV_CANCEL_H, CFV_CANCEL_H / 2, 236, cfv.cancel_down,
                      0, 12, 3, 28);
        if (m->cancel && *m->cancel)
            lvu_put_text(l, m->cancel, CFV_CANCEL_X, CFV_CANCEL_Y, CFV_CANCEL_W, CFV_CANCEL_H, 17, lvu_pal.text,
                         LV_TEXT_ALIGN_CENTER, 1);
    } else if (m->status && *m->status) {
        lvu_put_text(l, m->status, 16, 204, LVU_W - 32, 28, 18, lvu_pal.text2, LV_TEXT_ALIGN_CENTER, 1);
    }
    /* Navbar title */
    if (*cfv.title_fit)
        lvu_put_text(l, cfv.title_fit, CFV_TITLE_X, 0, m->title_end - CFV_TITLE_X - 8, LVU_NAV_H, 20, lvu_pal.text,
                     LV_TEXT_ALIGN_LEFT, 1);
}

static void cfv_on_nav(int ask) { lvu_ask(ask, 0); }

static void cfv_rebuild_nav(void) {
    const lvcf_model *m = cfv.m;
    if (!cfv.nav || !m) return;
    lv_obj_clean(cfv.nav);
    lvu_nav_build(cfv.nav, m->nav, m->nnav, cfv_on_nav);
    lvu_fit(cfv.title_fit, sizeof cfv.title_fit, m->title ? m->title : "", 20,
            LV_MAX(40, m->title_end - CFV_TITLE_X - 8));
}

static int cfv_in_cancel(int x, int y) {
    return x >= CFV_CANCEL_X && x < CFV_CANCEL_X + CFV_CANCEL_W && y >= CFV_CANCEL_Y && y < CFV_CANCEL_Y + CFV_CANCEL_H;
}

static int cfv_in_scrub(int x, int y) {
    if (!cfv.m || !cfv.m->has_scrub || cfv.m->screen != LVCF_SCR_COVERS) return 0;
    return cfv.m->land ? (x >= 0 && x < CFL_SCRUB_H && y >= CFL_Y) : (y >= CF_SCRUB_Y);
}

static void cfv_where(int px, int py, int *lx, int *ly) {
    if (cfv.m->land)
        *lx = py - CFL_Y, *ly = CFL_H - 1 - px;
    else
        *lx = px, *ly = py;
}

static void cfv_on_root(lv_event_t *e) {
    lv_event_code_t c = lv_event_get_code(e);
    const lvcf_model *m = cfv.m;
    lv_point_t p;
    if (c == LV_EVENT_DRAW_MAIN) {
        cfv_on_draw(lv_event_get_layer(e));
        return;
    }
    if (c == LV_EVENT_COVER_CHECK) {
        lvu_cover(e);
        return;
    }
    if (!m || (c != LV_EVENT_PRESSED && c != LV_EVENT_PRESSING && c != LV_EVENT_RELEASED && c != LV_EVENT_PRESS_LOST))
        return;
    lvu_point(&p);
    if (c == LV_EVENT_PRESSED) {
        cfv.drag = cfv.scrub = cfv.cancel_down = 0;
        if (m->screen == LVCF_SCR_PREP) {
            if (cfv_in_cancel(p.x, p.y)) cfv.cancel_down = 1, lv_obj_invalidate(cfv.root);
            return;
        }
        if (m->screen != LVCF_SCR_COVERS || m->count <= 0 || p.y < LVU_NAV_H) return;
        if (cfv_in_scrub(p.x, p.y)) {
            int sx = m->land ? p.y - CFL_Y : p.x, idx = cfv_index_at(sx);
            int x0 = cfv_tick_x0(), clamped = cfv_clamp(sx, x0, x0 + cfv_tick_span());
            if (m->touch_hint) m->touch_hint(1, m->land);
            cfv.snapping = 0, cfv.scrub = 1, cfv.val = idx, cfv.off = 0;
            cfv.last_bub[0] = cfv.last_cnt[0] = 0, cfv.last_bub_small = 0;
            cfv.scrub_x = cfv.scrub_x_to = clamped, cfv.scrub_has_x = 1, cfv.scrub_then = lvu_host.now_ms();
            cfv_anim_pop(256, 130);
            lvu_ask(LVCF_SCRUB_START, idx);
            lv_obj_invalidate(cfv.root);
            return;
        }
        if (p.y >= (m->land ? CFL_Y : CF_COVER_Y)) {
            int lx, ly;
            cfv_where(p.x, p.y, &lx, &ly);
            cfv.interrupted = cfv.snapping, cfv.snapping = 0;
            cfv.drag = 1, cfv.active = 0, cfv.reach = 0;
            cfv.down_x = lx, cfv.down_y = ly, cfv.base_off = cfv_unrubber(cfv.off);
            cfv.sample = 0, cfv.samples = 1, cfv.sx[0] = lx, cfv.st[0] = (int)lvu_host.now_ms();
        }
    } else if (c == LV_EVENT_PRESSING) {
        if (cfv.cancel_down) {
            int in = cfv_in_cancel(p.x, p.y);
            if (in != cfv.cancel_down) cfv.cancel_down = in, lv_obj_invalidate(cfv.root);
        } else if (cfv.scrub) {
            int sx = m->land ? p.y - CFL_Y : p.x, idx = cfv_index_at(sx);
            int x0 = cfv_tick_x0(), clamped = cfv_clamp(sx, x0, x0 + cfv_tick_span());
            if (m->land && m->touch_hint) m->touch_hint(0, 1);
            if (clamped != cfv.scrub_x_to) cfv.scrub_x_to = clamped, lv_obj_invalidate(cfv.root);
            if (idx != cfv.val || cfv.off) {
                cfv.val = idx, cfv.off = 0;
                lvu_ask(LVCF_SCRUB_MOVE, idx);
                lv_obj_invalidate(cfv.root);
            }
        } else if (cfv.drag) {
            int lx, ly;
            cfv_where(p.x, p.y, &lx, &ly);
            cfv_track(lx, ly, (int)lvu_host.now_ms());
            if (cfv.active) lv_obj_invalidate(cfv.root);
        }
    } else {
        int ok = c == LV_EVENT_RELEASED;
        if (cfv.cancel_down) {
            cfv.cancel_down = 0;
            if (ok && cfv_in_cancel(p.x, p.y)) lvu_ask(LVCF_CANCEL, 0);
            lv_obj_invalidate(cfv.root);
        } else if (cfv.scrub) {
            cfv.scrub = 0;
            cfv_anim_pop(0, 160);
            lvu_ask(LVCF_SCRUB_END, cfv.val);
            lv_obj_invalidate(cfv.root);
        } else if (cfv.drag) {
            int lx, ly, off;
            cfv_where(p.x, p.y, &lx, &ly);
            if (ok) cfv_track(lx, ly, (int)lvu_host.now_ms());
            cfv.drag = 0;
            if (ok && !cfv.active && !cfv.interrupted && cfv.reach <= TAP_SLOP) {
                int cx = m->land ? CFL_CX : CF_CX, d = lx - cx;
                if (LV_ABS(d) < ART_SIZE / 2) {
                    if (!cfv.off) lvu_ask(LVCF_OPEN, cfv.val);
                } else {
                    int far = 16 * LV_ABS(d) > m->side_far_px ? 2 : 1;
                    cfv_snap(d < 0 ? far : -far);
                }
                return;
            }
            off = cfv.off + (ok && cfv.active ? cfv_fling() : 0);
            cfv_snap((off >= 0 ? off + CFV_H / 2 : off - CFV_H / 2) / CFV_H);
        }
    }
}

/* View lifecycle & public API. */
void lvcf_give(const lvcf_model *m) {
    lvcf_reset();
    lv_memzero(&cfv, sizeof cfv);
    cfv.m = m;
}

static void cfv_build(void) {
    const lvcf_model *m = cfv.m;
    lvcf_reset();
    lv_memzero(&cfv, sizeof cfv);
    cfv.m = m;
    cfv.val = m && m->count > 0 ? cfv_clamp(m->start, 0, m->count - 1) : 0;
    cfv.root = lvu_box(lv_screen_active(), 0, 0, LVU_W, LVU_H);
    lv_obj_set_clickable(cfv.root, true);
    lv_obj_add_event_cb(cfv.root, cfv_on_root, LV_EVENT_ALL, NULL);
    lvu_roll_build(&cfv.album_roll, cfv.root, CFV_CAP_X, CFV_ALBUM_Y, CFV_CAP_W, 22, lvu_pal.text,
                   LV_TEXT_ALIGN_CENTER);
    lvu_roll_build(&cfv.artist_roll, cfv.root, CFV_CAP_X, CFV_ARTIST_Y, CFV_CAP_W, 18, lvu_pal.text2,
                   LV_TEXT_ALIGN_CENTER);
    cfv.nav = lvu_box(cfv.root, 0, 0, LVU_W, LVU_NAV_H + 20);
    cfv_rebuild_nav();
    cfv_sync_captions();
    lvd_build();
    lvm_build();
}

static void cfv_step(void) {
    unsigned now = lvu_host.now_ms(), dt = LV_MIN(now - cfv.scrub_then, 64);
    cfv.scrub_then = now;
    if (cfv.scrub && cfv.scrub_x != cfv.scrub_x_to) {
        int d = cfv.scrub_x_to - cfv.scrub_x;
        int step = (int)((int64_t)d * (int)dt / (int)(dt + 20));
        if (!step) step = d > 0 ? 1 : -1;
        cfv.scrub_x = LV_ABS(d) <= 1 ? cfv.scrub_x_to : cfv.scrub_x + step;
        lv_obj_invalidate(cfv.root);
    } else if (!cfv.scrub && !cfv.scrub_pop) {
        cfv.scrub_has_x = 0;
    }
    if (cfv.snapping) {
        unsigned el = now - cfv.snap_t0;
        if (el >= (unsigned)cfv.snap_ms) {
            cfv.off = cfv.snap_to;
            cfv_commit();
        } else {
            int q = 256 - (int)(el * 256 / (unsigned)cfv.snap_ms);
            int e = 4096 - (q * q * q >> 12);
            int off = cfv.snap_from + (cfv.snap_to - cfv.snap_from) * e / 4096;
            if (off != cfv.off) cfv.off = off, lv_obj_invalidate(cfv.root);
        }
    } else if (cfv.roll_on && cfv.m && cfv.m->screen == LVCF_SCR_COVERS && !cfv.m->land && !cfv.drag && !cfv.scrub &&
               !lvn_shown() && !lvm_up()) {
        int a = lvu_roll_step(&cfv.album_roll, now - cfv.roll_t0);
        int b = lvu_roll_step(&cfv.artist_roll, now - cfv.roll_t0);
        if (!a && !b)
            cfv.roll_t0 = now;
        else
            lvu_ambient();
    }
    lvd_step();
}

static int cfv_moving(void) {
    return cfv.snapping || cfv.drag || cfv.scrub || lv_anim_get(&cfv.scrub_pop, NULL) != NULL ||
           (cfv.scrub && cfv.scrub_x != cfv.scrub_x_to) || lvd_moving() || lvn_moving() || lvm_moving();
}

static void cfv_player(int item, const lvn_model *m) {
    (void)item;
    lvn_show(m, NULL, NULL);
}

void lvcf_reload(int album, int rebuild_nav) {
    if (!lvu_indev || lvu_host.view != &lvcf_view || !cfv.root || !cfv.m) return;
    lv_anim_delete(&cfv.scrub_pop, NULL);
    cfv.snapping = 0, cfv.off = 0, cfv.scrub = 0, cfv.scrub_pop = 0, cfv.scrub_has_x = 0;
    cfv.last_bub[0] = cfv.last_cnt[0] = 0, cfv.last_bub_small = 0;
    cfv.bub_cache_ok = 0;
    if (album >= 0 && cfv.m->count > 0) cfv.val = cfv_clamp(album, 0, cfv.m->count - 1);
    if (rebuild_nav) cfv_rebuild_nav();
    cfv_sync_captions();
    lv_obj_invalidate(cfv.root);
}

void lvcf_redraw(void) {
    if (!lvu_indev || lvu_host.view != &lvcf_view || !cfv.root) return;
    cfv.bub_cache_ok = 0;
    cfv_sync_captions();
    lv_obj_invalidate(cfv.root);
}

void lvcf_step_key(int dir) {
    if (!lvu_indev || lvu_host.view != &lvcf_view || !cfv.root || !cfv.m || cfv.m->screen != LVCF_SCR_COVERS ||
        cfv.m->count <= 0)
        return;
    cfv_snap((cfv.snapping ? cfv.snap_to / CFV_H : 0) + dir);
}

int lvcf_busy(void) { return cfv.drag || cfv.scrub; }

void lvcf_pos(int *album, int *frac) {
    int c = 0, f = 0;
    if (cfv_visual(&c, &f)) {
        if (album) *album = c;
        if (frac) *frac = f;
    } else {
        if (album) *album = cfv.val;
        if (frac) *frac = 0;
    }
}

const lvu_view lvcf_view = {cfv_build, cfv_step, NULL, cfv_moving, NULL, cfv_player, NULL};
