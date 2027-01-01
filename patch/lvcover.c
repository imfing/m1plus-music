/* The LVGL Cover Flow page, stock side (docs/modules/coverflow.md, docs/modules/lvgl.md): owns album/artist lists,
 * sort order, cover cache build (CC_MISSING), nearest-first texture ring, shared coverflow_render (portrait and
 * rotated landscape with glyphs), scrubber bubble/counter, hardware volume buttons, "..." sort/jump menu, album open
 * (cc_open_album -> LVGL Album Detail), and Now Playing layer. patch/lvgl/lvcf.c is the LVGL view.
 */
#include "offsets.inc"
#include "stock.h"
#include "common.h"
#include "home.h"
#include "i18n.h"
#include "entries.h"
#include "covercache.h"
#include "sorttags.h"
#include "artsplit.h"
#include "coverflow.h"
#include "palette.h"
#include "search.h"
#include "nextalbum.h"
#include "lvhost.h"
#include "lvlists.h"

#define LCF_WANTED (CF_RING + 1)
#define LCF_SLOTS 12
#define LCF_TEXELS (ART_SIZE * ART_SIZE * 7 / 4) /* 168x168 base + 84x168 and 42x168 horizontal mipmaps */
#define LCF_BURST 3
#define LCF_DECODE_BUDGET_MS 12u
#define LCF_PLACEHOLDER "p_default"
#define LCF_MAX_ALBUMS 4000
#define LCF_POLL_MS 250
#define LCF_CAP_MAX 64

enum { LCF_M_SEARCH = 100, LCF_M_PLAYING };

typedef struct {
    short x, y;
    unsigned short w, h, advance;
    unsigned char format, pitch;
    const unsigned char *data;
} lcf_glyph_t;

typedef struct {
    void *win;
    void *albums, *artist_row;
    unsigned *order, *years, *keys;
    unsigned count;
    int scoped;
    unsigned scope;
    int sort, rev, land, album;
    unsigned saved_album;
    int owns, orphan_wait;
    unsigned poll_at;
    unsigned *frame, *tex; /* frame: 320x276 or 320x400; tex: LCF_SLOTS + 1 (last is placeholder) */
    int slot_album[LCF_SLOTS]; /* album + 1, 0 empty */
    unsigned char slot_blank[LCF_SLOTS]; /* it has the placeholder */
    int light; /* the theme the placeholder was decoded in */
    int dir, seen, drawn, drawn_c, drawn_frac;
    unsigned drawn_bg;
    int scrubbing, play_at, bub_small;
    unsigned scrub_at;
    int vk_taken;
    lvu_nav nav[3];
    char title[128], status[96], album_txt[160], artist_txt[160], bub_txt[32], cnt_txt[48];
    lvcf_model m;
} lcf_t;

static lcf_t lcf __attribute__((section(".scratch")));
static struct {
    int scoped;
    unsigned scope;
    void *row; /* temporary deque of 1 artist row passed into lcf_begin */
} lcf_want __attribute__((section(".scratch")));

static unsigned *lcf_slot_px(int s) { return lcf.tex + (unsigned)s * LCF_TEXELS; }
static unsigned *lcf_place_px(void) { return lcf.tex + (unsigned)LCF_SLOTS * LCF_TEXELS; }
static void *lcf_album_at(unsigned i) { return lcf.albums && i < lcf.count ? cc_row(lcf.albums, lcf.order, i) : 0; }
static int lcf_is_card(void *r) { return lcf.scoped && r && I(r, REC_ID) == ID_ALL_SONGS; }

static int lcf_has_songs(void) {
    unsigned n = lcf.albums ? deque_size(lcf.albums) : 0;
    return lcf.scoped && n > 0 && I(deque_at(lcf.albums, n - 1), REC_ID) == ID_ALL_SONGS;
}

static unsigned lcf_key_at(unsigned i) {
    void *r = lcf_album_at(i);
    if (!r || lcf_is_card(r)) return 0;
    return lcf.keys ? lcf.keys[lcf.order ? lcf.order[i] : i] : cc_album_key(r);
}

static const cfg_t *lcf_cfg(void) {
    static cfg_t g __attribute__((section(".scratch")));
    g = lcf.land ? cf_land : cf_portrait;
    g.bg = pal_light() ? 0xffffffu : (pal_map(0xff000000u) & 0xffffffu);
    g.smooth = 2;
    return &g;
}

/* Landscape rotated text and bubble (drawn into lcf.frame through the quarter-turn map). */
static unsigned *lcf_turned(unsigned *d, int pitch, int x, int y) {
    return (unsigned)x < CFL_W && (unsigned)y < CFL_H ? d + x * pitch + (CFL_H - 1 - y) : (unsigned *)0;
}

static int lcf_glyph_adv(void *font, unsigned size, unsigned ch, lcf_glyph_t *g) {
    return font_get_glyph(font, ch, size, g) ? 4 : g->advance + 1;
}

static void lcf_land_text(unsigned *d, int pitch, const char *text, unsigned size, int y, unsigned rgb) {
    void *fm = font_manager(), *font = fm ? font_manager_get_font(fm, "default", 0) : (void *)0;
    unsigned cp[LCF_CAP_MAX], n = 0;
    int adv[LCF_CAP_MAX], len = 0, i, w = 0, x, ascent;
    short vm[4] = {0, 0, 0, 0};
    lcf_glyph_t g;
    if (!font || !text || !*text) return;
    while (text[n] && n < 255) ++n;
    tk_utf8_to_utf16_ex(text, n, cp, LCF_CAP_MAX - 1);
    cp[LCF_CAP_MAX - 1] = 0;
    while (cp[len]) ++len;
    if (!len) return;
    for (i = 0; i < len; ++i) w += adv[i] = lcf_glyph_adv(font, size, cp[i], &g);
    if (w > CFL_CAP_W) {
        int ell = lcf_glyph_adv(font, size, ELLIPSIS, &g);
        for (w = 0, i = 0; i < len && w + adv[i] + ell <= CFL_CAP_W; ++i) w += adv[i];
        cp[i] = ELLIPSIS, adv[i] = ell, len = i + 1, w += ell;
    }
    font_get_vmetrics(vm, font, size);
    ascent = vm[0] > 0 ? vm[0] : (int)size;
    x = (CFL_W - w) / 2;
    for (i = 0; i < len; x += adv[i++]) {
        int r, c;
        if (font_get_glyph(font, cp[i], size, &g) || !g.data || g.format != GLYPH_FORMAT_ALPHA) continue;
        for (r = 0; r < g.h; ++r)
            for (c = 0; c < g.w; ++c) {
                unsigned a = g.data[r * g.w + c];
                unsigned *px = a ? lcf_turned(d, pitch, x + g.x + c, y + g.y + ascent + r) : (unsigned *)0;
                if (px) *px = m1_mix(*px, rgb, a);
            }
    }
}

static int lcf_round_cov(int x, int y, int n, int r) {
    int dx = 0, dy = 0, d, v;
    if ((unsigned)x >= (unsigned)n || (unsigned)y >= (unsigned)n) return 0;
    if (x < r)
        dx = 4 * (r - x) - 2;
    else if (x >= n - r)
        dx = 4 * (x - (n - r)) + 2;
    if (y < r)
        dy = 4 * (r - y) - 2;
    else if (y >= n - r)
        dy = 4 * (y - (n - r)) + 2;
    d = (int)m1_isqrt((unsigned)(dx * dx + dy * dy));
    v = 128 + 64 * (4 * r - d);
    return v < 0 ? 0 : v > 255 ? 255 : v;
}

static void lcf_land_overlay(unsigned *d, int pitch) {
    unsigned ink = pal_light() ? 0x111111u : 0xffffffu;
    unsigned sub = pal_light() ? 0x6e6e73u : 0xaaaaaau;
    lcf_land_text(d, pitch, lcf.album_txt, 22, CFL_ALBUM_Y, lvh_rgb(ink) & 0xffffffu);
    lcf_land_text(d, pitch, lcf.artist_txt, 18, CFL_ARTIST_Y, lvh_rgb(sub) & 0xffffffu);
    if (lcf.scrubbing && *lcf.bub_txt) {
        int n = SG_BUBBLE, x0 = CFL_CX - n / 2, y0 = CFL_TOP + ART_SIZE / 2 - n / 2, x, y;
        int px = lcf.bub_small ? SG_BUBBLE_PX_YEAR : SG_BUBBLE_PX;
        unsigned rim = pal_light() ? 0xd0d0d5u : (pal_map(0xff3a3a3au) & 0xffffffu);
        unsigned fill = pal_light() ? 0xf5f5f9u : (pal_map(0xff262626u) & 0xffffffu);
        for (y = 0; y < n; ++y)
            for (x = 0; x < n; ++x) {
                unsigned *p = lcf_turned(d, pitch, x0 + x, y0 + y);
                int o = lcf_round_cov(x, y, n, CFL_BUBBLE_R), i = lcf_round_cov(x - 1, y - 1, n - 2, CFL_BUBBLE_R - 1);
                if (!p) continue;
                if (o) *p = m1_mix(*p, rim, (unsigned)o);
                if (i) *p = m1_mix(*p, fill, (unsigned)i);
            }
        lcf_land_text(d, pitch, lcf.bub_txt, (unsigned)px, y0 + (n - px) / 2, lvh_rgb(ink) & 0xffffffu);
    }
    if (lcf.scrubbing && *lcf.cnt_txt)
        lcf_land_text(d, pitch, lcf.cnt_txt, CF_COUNT_PX, CFL_COUNT_Y, lvh_rgb(sub) & 0xffffffu);
}

/* Texture ring (nearest-first decode) and coverflow_render bridge. */
static int lcf_around(int c, int k) {
    int a = c + k;
    return a >= 0 && a < (int)lcf.count ? a : -1;
}

static int lcf_wanted(int c, int k) {
    int d = lcf.dir < 0 ? -1 : 1;
    if (!k) return c;
    if (k == CF_RING) return lcf_around(c, d * (CF_REACH + 1));
    return lcf_around(c, (k & 1 ? d : -d) * ((k + 1) / 2));
}

/* The placeholder in the theme as it is, in the slots that show it too. */
static void lcf_place(void) {
    int i;
    lcf.light = pal_light();
    cc_decode(lcf.win, LCF_PLACEHOLDER, 0, ART_SIZE, 1, lcf_place_px());
    coverflow_mip(lcf_place_px(), ART_SIZE);
    for (i = 0; i < LCF_SLOTS; ++i)
        if (lcf.slot_album[i] && lcf.slot_blank[i]) memcpy(lcf_slot_px(i), lcf_place_px(), LCF_TEXELS * 4);
}

static int lcf_resident(int a) {
    int i;
    for (i = 0; i < LCF_SLOTS; ++i)
        if (lcf.slot_album[i] == a + 1) return i;
    return -1;
}

static void lcf_decode_slot(int a, int c) {
    int i, j, slot = -1, far = -1;
    char url[80];
    unsigned key = lcf_key_at((unsigned)a);
    const char *file = key ? cc_url(url, key) : (const char *)0;
    for (i = 0; i < LCF_SLOTS; ++i) {
        if (!lcf.slot_album[i]) {
            slot = i;
            break;
        }
        for (j = 0; j < LCF_WANTED; ++j)
            if (lcf_wanted(c, j) == lcf.slot_album[i] - 1) break;
        if (j < LCF_WANTED) continue;
        if (m1_abs(lcf.slot_album[i] - 1 - c) > far) far = m1_abs(lcf.slot_album[i] - 1 - c), slot = i;
    }
    if (slot < 0) return;
    lcf.slot_blank[slot] = !file || !cc_decode(lcf.win, file, 1, ART_SIZE, 1, lcf_slot_px(slot));
    if (lcf.slot_blank[slot])
        memcpy(lcf_slot_px(slot), lcf_place_px(), LCF_TEXELS * 4);
    else
        coverflow_mip(lcf_slot_px(slot), ART_SIZE);
    lcf.slot_album[slot] = a + 1;
    lcf.drawn = 0;
}

static int lcf_ring_fill(int c, const unsigned *ring[CF_RING]) {
    int k, miss = 0;
    for (k = 0; k < CF_RING; ++k) {
        int a = lcf_around(c, k - CF_REACH);
        int s = a >= 0 ? lcf_resident(a) : -1;
        ring[k] = a < 0 ? (const unsigned *)0 : s >= 0 ? lcf_slot_px(s) : lcf_place_px();
        if (a >= 0 && s < 0) miss = 1;
    }
    return miss;
}

static int lcf_tex_step(int c, int budget) {
    unsigned t0 = budget > 1 ? time_now_ms() : 0;
    int k, done = 0;
    if (!lcf.tex || !lcf.count) return 0;
    for (k = 0; k < LCF_WANTED; ++k) {
        int a = lcf_wanted(c, k);
        if (a < 0 || lcf_resident(a) >= 0) continue;
        lcf_decode_slot(a, c);
        if (++done >= budget || (budget > 1 && time_now_ms() - t0 >= LCF_DECODE_BUDGET_MS)) return 1;
    }
    return done > 0;
}

static const unsigned *lcf_render(int c, int frac, int *fw, int *fh) {
    const cfg_t *g = lcf_cfg();
    const unsigned *ring[CF_RING];
    int pw = g->rot ? g->h : g->w, ph = g->rot ? g->w : g->h;
    *fw = pw, *fh = ph;
    if (!lcf.frame || !lcf.tex || !lcf.count) return (const unsigned *)0;
    if (lcf.seen && c != lcf.seen - 1) lcf.dir = c < lcf.seen - 1 ? -1 : 1;
    lcf.seen = c + 1;
    lcf_ring_fill(c, ring);
    if (!lcf.drawn || c != lcf.drawn_c || frac != lcf.drawn_frac || g->bg != lcf.drawn_bg) {
        coverflow_render(g, lcf.frame, pw, frac, ring);
        if (lcf.land) lcf_land_overlay(lcf.frame, pw);
        lcf.drawn = 1, lcf.drawn_c = c, lcf.drawn_frac = frac, lcf.drawn_bg = g->bg;
    }
    return lcf.frame;
}

static void lcf_touch_hint(int bottom, int top) {
    if (bottom) *(volatile int *)BEFORE_PRESS_Y = 0;
    if (top) *(volatile int *)PRESSDOWN_Y = 480;
}

/* Order, captions, scrubber labels, navigation bar, and preparing screen. */
static void lcf_order_load(void) {
    free(lcf.order);
    free(lcf.years);
    lcf.order = lcf.years = (unsigned *)0;
    if (!lcf.count || lcf.count > LCF_MAX_ALBUMS) return;
    if (lcf.scoped)
        lcf.order = cc_album_order_mode(lcf.albums, cc_scoped_sort(), cc_sort_rev());
    else
        lcf.order = lcf.sort == CC_SORT_YEAR ? cc_album_order_years(lcf.albums, lcf.rev, &lcf.years)
                                             : cc_album_order_mode(lcf.albums, lcf.sort, lcf.rev);
}

static int lcf_find_playing(void) {
    void *t = cc_playing();
    const char *album = t ? cc_str(t, REC_ALBUM) : "";
    unsigned key, i;
    if (!*album) return -1;
    key = cc_album_key(t);
    for (i = 0; i < lcf.count; ++i)
        if (lcf_key_at(i) == key) return (int)i;
    for (i = 0; i < lcf.count; ++i)
        if (!lcf_is_card(lcf_album_at(i)) && !cc_nocase(cc_str(lcf_album_at(i), REC_ALBUM), album)) return (int)i;
    return -1;
}

static void lcf_pick_start(void) {
    unsigned i;
    int mode = lcf.scoped ? CF_START_PLAYING : coverflow_start();
    int playing = mode == CF_START_PLAYING ? lcf_find_playing() : -1;
    lcf.album = 0;
    if (playing >= 0) {
        lcf.album = playing;
        return;
    }
    for (i = 0; mode != CF_START_FIRST && lcf.saved_album && i < lcf.count; ++i)
        if (lcf_key_at(i) == lcf.saved_album) lcf.album = (int)i;
}

static void lcf_set_captions(int i) {
    void *r = lcf_album_at((unsigned)i);
    if (!r) {
        lcf.album_txt[0] = lcf.artist_txt[0] = 0;
        return;
    }
    lcf.album = i;
    if (!lcf.scoped) lcf.saved_album = cc_album_key(r);
    snprintf(lcf.album_txt, sizeof lcf.album_txt, "%s", lcf_is_card(r) ? TR("All albums") : cc_str(r, REC_ALBUM));
    snprintf(lcf.artist_txt, sizeof lcf.artist_txt, "%s", cc_str(r, REC_ARTIST));
    if (lcf.land) lcf.drawn = 0;
}

static void lcf_set_scrub_labels(int i, int on) {
    void *r = on ? lcf_album_at((unsigned)i) : (void *)0;
    lcf.bub_txt[0] = lcf.cnt_txt[0] = 0;
    lcf.bub_small = 0;
    if (r) {
        if (lcf.sort == CC_SORT_YEAR) {
            unsigned y = lcf.years ? lcf.years[lcf.order ? lcf.order[i] : (unsigned)i] : 0;
            if (y) snprintf(lcf.bub_txt, sizeof lcf.bub_txt, "%u", y), lcf.bub_small = lcf.bub_txt[1] != 0;
        } else if (lcf.sort != CC_SORT_RECENT) {
            int artist = lcf.sort == CC_SORT_ARTIST, c;
            const char *name = cc_str(r, artist ? REC_ARTIST : REC_ALBUM);
            if (lcf.order) name = artist ? st_person(name) : st_album(name); /* (as the order files it) */
            c = cc_name_initial(name);
            lcf.bub_txt[0] = (char)(c >= 'a' && c <= 'z' ? c - 'a' + 'A' : c >= 'A' && c <= 'Z' ? c : '#');
            lcf.bub_txt[1] = 0;
        }
        snprintf(lcf.cnt_txt, sizeof lcf.cnt_txt, TR("%d of %d"), i + 1, (int)lcf.count);
    }
    lcf.m.bub_small = lcf.bub_small;
    if (lcf.land) lcf.drawn = 0;
}

static void lcf_setup_nav(void) {
    int n = 0;
    lcf.nav[n++] =
        (lvu_nav){7, 44, lcf.m.screen == LVCF_SCR_PREP ? LVCF_CANCEL : LVU_BACK, "ah_nav_back", "ah_nav_back_down"};
    if (lcf.m.screen == LVCF_SCR_COVERS && lcf.count > 0) {
        if (lcf.scoped && lcf_has_songs()) {
            lcf.nav[n++] = (lvu_nav){NAV_VIEW_X, NAV_VIEW_W, LVCF_SONGS, "pod_nav_listl", "pod_nav_listl_down"};
            lcf.nav[n++] = (lvu_nav){260, 60, LVCF_PLAYER, "ah_nav_play", "ah_nav_play_down"};
            lcf.m.title_end = NAV_VIEW_X;
        } else if (!lcf.scoped) {
            lcf.nav[n++] = (lvu_nav){NAV_VIEW_X, NAV_VIEW_W, LVCF_MORE, "pod_nav_more", "pod_nav_more_down"};
            lcf.nav[n++] = (lvu_nav){260, 60, LVCF_PLAYER, "ah_nav_play", "ah_nav_play_down"};
            lcf.m.title_end = NAV_VIEW_X;
        } else {
            lcf.nav[n++] = (lvu_nav){268, 44, LVCF_PLAYER, "ah_nav_play_solo", "ah_nav_play_solo_down"};
            lcf.m.title_end = 264;
        }
    } else if (lcf.m.screen == LVCF_SCR_EMPTY) {
        lcf.nav[n++] = (lvu_nav){268, 44, LVCF_PLAYER, "ah_nav_play_solo", "ah_nav_play_solo_down"};
        lcf.m.title_end = 264;
    } else {
        lcf.m.title_end = 310;
    }
    lcf.m.nav = lcf.nav, lcf.m.nnav = n;
}

static void lcf_build_end(void) {
    if (lcf.owns) cc_build_stop();
    lcf.owns = lcf.orphan_wait = 0;
}

static int lcf_enter_covers(int live) {
    const cfg_t *g;
    lcf.m.screen = LVCF_SCR_COVERS;
    lcf.land = coverflow_landscape();
    g = lcf_cfg();
    lcf.m.land = lcf.land;
    lcf.m.count = (int)lcf.count;
    lcf.m.start = lcf.album;
    lcf.m.has_scrub = !lcf.scoped && coverflow_bar() && lcf.count >= CF_SCRUB_MIN;
    lcf.m.play_at = -1;
    lcf.m.side_far_px = coverflow_side_far(g);
    if (!lcf.frame) lcf.frame = calloc((unsigned)(LVU_W * (lcf.land ? CFL_W : CF_VIEW_H)), 4);
    if (!lcf.tex) {
        lcf.tex = calloc((unsigned)((LCF_SLOTS + 1) * LCF_TEXELS), 4);
        if (lcf.tex) lcf_place();
    }
    if (!lcf.frame || !lcf.tex) return -1;
    memset(lcf.slot_album, 0, sizeof lcf.slot_album);
    lcf.drawn = lcf.seen = 0;
    lcf.scrubbing = 0;
    lcf.m.play_at = -1;
    lcf_set_scrub_labels(lcf.album, 0);
    lcf_set_captions(lcf.album);
    lcf_setup_nav();
    lcf_tex_step(lcf.album, 1); /* centre cover ready for first frame */
    if (live) lvcf_reload(lcf.album, 1);
    return 0;
}

static int lcf_start_build(void) {
    unsigned i;
    if (!cc_build_open(lcf.count, CC_MISSING)) {
        if (!cc_build_orphan()) return 0;
        lcf.orphan_wait = 1, lcf.poll_at = time_now_ms();
        lcf.m.screen = LVCF_SCR_PREP;
        snprintf(lcf.status, sizeof lcf.status, "%s", TR("Preparing covers..."));
        lcf_setup_nav();
        return 1;
    }
    lcf.owns = 1;
    for (i = 0; i < lcf.count; ++i)
        if (cc_build_add(cc_str(lcf_album_at(i), REC_PATH), lcf_key_at(i)) < 0) break;
    if (!cc_build_start()) {
        lcf.owns = 0;
        return 0;
    }
    lcf.poll_at = time_now_ms();
    lcf.m.screen = LVCF_SCR_PREP;
    snprintf(lcf.status, sizeof lcf.status, "%s", TR("Preparing covers..."));
    lcf_setup_nav();
    return 1;
}

/* Actions: menu, sort, open album, Songs, Now Playing, volume keys. */
static void lcf_open_menu(void) {
    static const char *const word[VS_SORTS] = {"Title", "Artist", "Recently Added", "Year"};
    lvl_choice c[VS_SORTS + 2];
    int i, n = 0;
    memset(c, 0, sizeof c);
    c[n++] = (lvl_choice)LVS_CHOICE("Search Albums", "pod_ic_vssearch", LCF_M_SEARCH, 0, 0);
    c[n++] = (lvl_choice)LVS_CHOICE("Playing Album", "pod_ic_vslocate", LCF_M_PLAYING, 0, 0);
    for (i = 0; i < VS_SORTS; ++i) {
        lvl_choice *k = &c[n++];
        k->label = TR(word[i]), k->sub = k->icon = (const char *)0;
        k->id = (short)i, k->tick = (unsigned char)(1 + (i == lcf.sort)), k->red = 0, k->hair = !i;
        if (i == lcf.sort)
            k->sub = i < 2 ? (lcf.rev ? TR("Z–A") : TR("A–Z")) : (lcf.rev ? TR("Oldest First") : TR("Newest First"));
    }
    lvm_card(c, n, LVCF_PICK);
}

static void lcf_resort(void) {
    unsigned key = lcf_key_at((unsigned)lcf.album), i;
    int at = 0;
    lcf_order_load();
    for (i = 0; i < lcf.count; ++i)
        if (lcf_key_at(i) == key) {
            at = (int)i;
            break;
        }
    memset(lcf.slot_album, 0, sizeof lcf.slot_album);
    lcf.drawn = lcf.seen = 0;
    lcf.scrubbing = 0;
    lcf.m.play_at = -1;
    lcf_set_scrub_labels(at, 0);
    lcf_set_captions(at);
    lcf_tex_step(at, 1);
    lvcf_reload(at, 0);
}

static void lcf_open_album(int index) {
    void *r = lcf_album_at((unsigned)index);
    if (!r) return;
    lcf.album = index;
    if (lcf_is_card(r) && lcf_has_songs() && songs_open_artist(deque_at(lcf.artist_row, 0), lcf.scope) != -1) return;
    if (!lcf.scoped) lcf.saved_album = cc_album_key(r);
    if (!lcf.land) lvh_morph_arm(CF_CX - ART_SIZE / 2, CF_COVER_Y + CF_TOP, ART_SIZE);
    na_note_albums(lcf.albums, lcf.order, lcf.count, lcf.scoped ? lcf.scope : 0,
                   lcf.scoped ? lcf.artist_row : (void *)0);
    if (lcf.scoped && lcf.scope != CLASS_COMPOSERS && as_is_row(deque_at(lcf.artist_row, 0)))
        as_open_album(r);
    else
        cc_open_album(lcf.scoped ? lcf.artist_row : (void *)0, lcf.scope,
                      (int)(lcf.order ? lcf.order[index] : (unsigned)index));
    lvh_morph_clear();
    na_note_drop();
}

static void lcf_act(int what, int arg) {
    if (what == LVCF_CANCEL) {
        if (lcf.m.screen == LVCF_SCR_PREP) {
            lcf_build_end();
            lcf_enter_covers(1);
        }
        return;
    }
    if (what == LVCF_OPEN) {
        lcf_open_album(arg);
        return;
    }
    if (what == LVCF_MORE) {
        if (!lcf.scoped && lcf.m.screen == LVCF_SCR_COVERS && !lcf.scrubbing) lcf_open_menu();
        return;
    }
    if (what == LVCF_SONGS) {
        if (lcf.scoped && lcf.count && lcf_has_songs() &&
            songs_open_artist(deque_at(lcf.artist_row, 0), lcf.scope) == -1)
            cc_open_album(lcf.artist_row, lcf.scope, (int)deque_size(lcf.albums) - 1);
        return;
    }
    if (what == LVCF_PLAYER) {
        lvs_player(lcf.win, -1);
        return;
    }
    if (what == LVCF_PICK) {
        if (arg == LCF_M_SEARCH) {
            if (search_open_in(SEARCH_ALBUMS) < 0) search_open();
        } else if (arg == LCF_M_PLAYING) {
            int p = lcf_find_playing();
            if (p < 0) {
                pod_toast(TR("Not Playing"));
            } else {
                lcf_set_captions(p);
                lcf_tex_step(p, 1);
                lvcf_reload(p, 0);
            }
        } else if (arg >= 0 && arg < VS_SORTS) {
            int rev = arg == lcf.sort ? !lcf.rev : 0;
            if (cc_sort_mode_set(arg, rev) == arg) {
                lcf.sort = arg, lcf.rev = rev;
                lcf_resort();
            }
        }
        return;
    }
    if (what == LVCF_COMMIT) {
        lcf_set_captions(arg);
        lvcf_redraw();
        return;
    }
    if (what == LVCF_SCRUB_START) {
        lcf.scrubbing = 1;
        lcf.scrub_at = time_now_ms();
        lcf.play_at = lcf.sort == CC_SORT_RECENT ? -1 : lcf_find_playing();
        lcf.m.play_at = lcf.play_at;
        lcf_set_captions(arg);
        lcf_set_scrub_labels(arg, 1);
        lvcf_redraw();
        return;
    }
    if (what == LVCF_SCRUB_MOVE) {
        lcf.scrub_at = time_now_ms();
        lcf_set_captions(arg);
        lcf_set_scrub_labels(arg, 1);
        lvcf_redraw();
        return;
    }
    if (what == LVCF_SCRUB_END) {
        lcf.scrubbing = 0;
        lcf.m.play_at = -1;
        lcf_set_captions(arg);
        lcf_set_scrub_labels(arg, 0);
        lvcf_redraw();
        return;
    }
    lvp_act(what, arg);
}

static int lcf_on_volkey(void *ctx, void *e) {
    int type, key;
    if (!e || ctx != lcf.win) return RET_OK;
    type = *(int *)e, key = *(int *)((char *)e + EV_KEY);
    if (key != KEY_VOL_UP && key != KEY_VOL_DOWN) return RET_OK;
    if (type == EVT_KEY_UP) {
        if (!lcf.vk_taken) return RET_OK;
        lcf.vk_taken = 0;
        return RET_STOP;
    }
    if (type != EVT_KEY_DOWN) return RET_OK;
    if (*(volatile int *)ROTATEMODE == 1) key = key == KEY_VOL_UP ? KEY_VOL_DOWN : KEY_VOL_UP;
    if (!m1_screen_lit() || !m1_is_top(lcf.win) || lcf.m.screen != LVCF_SCR_COVERS || !lcf.count || lvcf_busy() ||
        lvm_up() || lvp_on() || !coverflow_volkeys())
        return RET_OK;
    lvcf_step_key(key == KEY_VOL_DOWN ? -1 : 1);
    lcf.vk_taken = 1;
    reset_poweroptions_timer(1, 1, 1);
    return RET_STOP;
}

/* Host lifecycle. */
static int lcf_work(void) {
    int did, c = 0, frac = 0;
    if (lvs_layers(&did)) return did;
    if (lcf.m.screen == LVCF_SCR_PREP) {
        unsigned now = time_now_ms();
        if (now - lcf.poll_at < LCF_POLL_MS) return 0;
        lcf.poll_at = now;
        if (lcf.orphan_wait) {
            lcf.orphan_wait = 0;
            if (!lcf_start_build()) lcf_enter_covers(1);
            return 1;
        }
        if (cc_build_done() >= cc_build_total()) {
            lcf_build_end();
            lcf_enter_covers(1);
            return 1;
        }
        snprintf(lcf.status, sizeof lcf.status, "%s %d/%d", TR("Preparing covers..."), cc_build_done(),
                 cc_build_total());
        lvcf_redraw();
        return 1;
    }
    if (lcf.m.screen != LVCF_SCR_COVERS || !lcf.count) return 0;
    if (lcf.scrubbing && time_now_ms() - lcf.scrub_at < CF_SCRUB_SETTLE_MS) return 0;
    lvcf_pos(&c, &frac);
    if (lcf_tex_step(c, lvcf_busy() || frac ? 1 : LCF_BURST)) {
        lvcf_redraw();
        return 1;
    }
    return 0;
}

static void lcf_front(void) {
    if (lvs_layers_front()) return;
    if (lcf.m.screen == LVCF_SCR_COVERS && lcf.count) {
        int bar = !lcf.scoped && coverflow_bar() && lcf.count >= CF_SCRUB_MIN;
        if (!lcf.scoped) {
            int rev = 0, sort = cc_sort_both(&rev);
            if (sort != lcf.sort || rev != lcf.rev) {
                lcf.sort = sort, lcf.rev = rev;
                lcf_resort();
            }
        }
        lcf.m.has_scrub = bar;
        lcf.drawn = 0;
        lvcf_redraw();
    }
}

static lvh_park_mode lcf_park(void) {
    if (lcf.m.screen == LVCF_SCR_PREP) return LVH_PARK_BLOCKED;
    return LVH_PARK_INTERNAL;
}

static void lcf_suspend(void) {
    int c = 0;
    lvcf_pos(&c, (int *)0);
    lcf.album = c;
}

static void lcf_wake(void) {
    if (lcf.tex && lcf.light != pal_light()) lcf_place();
    lcf.drawn = 0;
    lcf.m.start = lcf.album;
    lvcf_give(&lcf.m);
}

static int lcf_log(char *line, unsigned size, int part) {
    if (!part) return snprintf(line, size, "%u albums, %s\n", lcf.count, lcf.land ? "landscape" : "portrait");
    if (part == 1) return lvp_log(line, size);
    return lvu_gestures(line, size, part - 2);
}

static void lcf_end(void) {
    lcf_build_end();
    if (lcf.saved_album && !lcf.scoped) coverflow_position_save(lcf.saved_album);
    free(lcf.frame);
    free(lcf.tex);
    free(lcf.order);
    free(lcf.years);
    free(lcf.keys);
    if (lcf.albums) deque_destroy(lcf.albums);
    if (lcf.artist_row) deque_destroy(lcf.artist_row);
    memset(&lcf, 0, sizeof lcf);
}

static int lcf_begin(void *win) {
    memset(&lcf, 0, sizeof lcf);
    lcf.win = win, lcf.scoped = lcf_want.scoped, lcf.scope = lcf_want.scope, lcf.artist_row = lcf_want.row;
    lcf_want.row = (void *)0;
    widget_on(win, EVT_KEY_DOWN, lcf_on_volkey, win);
    widget_on(win, EVT_KEY_UP, lcf_on_volkey, win);
    lcf.m.title = lcf.title, lcf.m.status = lcf.status, lcf.m.cancel = TR("Cancel");
    lcf.m.album = lcf.album_txt, lcf.m.artist = lcf.artist_txt, lcf.m.bub = lcf.bub_txt, lcf.m.cnt = lcf.cnt_txt;
    lcf.m.render = lcf_render, lcf.m.touch_hint = lcf_touch_hint;
    if (lcf.scoped && lcf.artist_row) {
        snprintf(lcf.title, sizeof lcf.title, "%s", cc_str(deque_at(lcf.artist_row, 0), REC_TITLE));
        lcf.count = (unsigned)coverflow_artist_albums(lcf.artist_row, lcf.scope, 1, &lcf.albums, &lcf.keys);
        lcf_order_load();
    } else {
        snprintf(lcf.title, sizeof lcf.title, "%s", TR("Cover Flow"));
        lcf.albums = cc_albums();
        lcf.count = lcf.albums ? deque_size(lcf.albums) : 0;
        lcf.sort = cc_sort_both(&lcf.rev);
        lcf_order_load();
    }
    if (!lcf.count || lcf.count > LCF_MAX_ALBUMS) {
        lcf.m.screen = LVCF_SCR_EMPTY;
        snprintf(lcf.status, sizeof lcf.status, "%s",
                 TR(lcf.count > LCF_MAX_ALBUMS ? "Library too large"
                    : lcf.scoped               ? "No albums"
                                               : "Update Library first"));
        lcf_setup_nav();
        lvcf_give(&lcf.m);
        return 0;
    }
    if (!lcf.scoped) lcf.saved_album = coverflow_position();
    lcf_pick_start();
    if (!lcf_start_build() && lcf_enter_covers(0) < 0) return -1;
    lvcf_give(&lcf.m);
    return 0;
}

static const lvh_page lcf_page = {
    .name = "LVGL Cover Flow",
    .view = &lvcf_view,
    .begin = lcf_begin,
    .act = lcf_act,
    .work = lcf_work,
    .front = lcf_front,
    .leave = lvs_leave,
    .log = lcf_log,
    .end = lcf_end,
    .dark = lvp_dark,
    .park = lcf_park,
    .suspend = lcf_suspend,
    .wake = lcf_wake,
    .data = &lcf,
    .size = sizeof lcf,
    .player = 1,
};

int lvcover_open(void) {
    lcf_want.scoped = 0, lcf_want.scope = 0, lcf_want.row = (void *)0;
    return lvh_open(&lcf_page);
}

int lvcover_artist(void *artists, unsigned index, unsigned scope) {
    void *row = artists && index < deque_size(artists) ? deque_at(artists, index) : (void *)0, *copy;
    int r;
    if (!row) return -1;
    copy = _create_deque("stSongInfo");
    if (!copy) return -1;
    deque_init(copy);
    _deque_push_back(copy, row);
    lcf_want.scoped = 1, lcf_want.scope = scope == CLASS_COMPOSERS ? CLASS_COMPOSERS : CLASS_ARTISTS;
    lcf_want.row = copy;
    r = lvh_open(&lcf_page);
    if (lcf_want.row) deque_destroy(lcf_want.row), lcf_want.row = (void *)0;
    return r;
}

void *lvcover_artist_page(void) { return lcf.win && lcf.scoped ? lcf.win : (void *)0; }
