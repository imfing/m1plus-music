/* The LVGL Search page, stock side (docs/modules/lvgl.md, docs/modules/search.md): uses patch/search.c's shared
 * matching, folding, Pinyin initials, Navidrome search and history engine, and drives patch/lvgl/lvsrch.c +
 * patch/lvgl/lvkb.c.
 */
#include "offsets.inc"
#include "stock.h"
#include "common.h"
#include "home.h"
#include "i18n.h"
#include "entries.h"
#include "covercache.h"
#include "artistphoto.h"
#include "albums.h"
#include "coverflow.h"
#include "favset.h"
#include "grid.h"
#include "keyboard.h"
#include "libsrc.h"
#include "palette.h"
#include "sbapi.h"
#include "sbsrc.h"
#include "tdapi.h"
#include "tdsrc.h"
#include "pins.h"
#include "picker.h"
#include "rowmenu.h"
#include "search.h"
#include "songops.h"
#include "lvhost.h"
#include "lvlists.h"

#define LVSE_TILES 16
#define LVSE_BURST_MS 12u /* stationary visible-tile decode budget per tick */
#define LVSE_BURST_MAX 6 /* cap per tick when stationary */

int lvsr_off(void);
void lvsr_scroll(int off);

static struct {
    void *win;
    const lib_src_t *src;
    int scope;
    lvsr_model m;
    unsigned *tex; /* LVSE_TILES cover tiles + 2 placeholders (square, artist circle) of SE_ART x SE_ART */
    int slot[LVSE_TILES], st[LVSE_TILES]; /* item + 1, LVL_ART_* */
    int light;
    char typed[64];
    int wait_ms; /* debounce countdown; 0 none */
    unsigned tick_at;
    int hold_kind, hold_idx;
    char r_title[160], r_sub[160];
    char sh_title[160], sh_sub[160];
    char st_buf[160];
    ls_cpoll_t covers;
    unsigned cgen;
    int woke, was_shown, off, framed;
    char saved_text[64];
} lvse __attribute__((section(".scratch")));

static void lvse_art_clear(void) {
    memset(lvse.slot, 0, sizeof lvse.slot);
    memset(lvse.st, 0, sizeof lvse.st);
}

static unsigned *lvse_tile(int k) { return lvse.tex + (unsigned)k * SE_ART * SE_ART; }

static void lvse_make_blanks(void) {
    unsigned *sq = lvse_tile(LVSE_TILES), *ar = lvse_tile(LVSE_TILES + 1);
    void *b;
    int i;
    if (!lvse.tex) return;
    lvse.light = pal_light();
    for (i = 0; i < SE_ART * SE_ART; ++i) sq[i] = GRID_GREY;
    cc_decode(lvse.win, GRID_PLACEHOLDER, 0, SE_ART, 1, sq);
    lvh_round(sq, SE_ART, SE_ART_R);
    b = ap_placeholder(lvse.win, SE_ART);
    if (b) {
        const unsigned *px = (const unsigned *)bitmap_lock_buffer_for_read(b);
        if (px) {
            memcpy(ar, px, SE_ART * SE_ART * 4);
            bitmap_unlock_buffer(b);
        } else {
            memcpy(ar, sq, SE_ART * SE_ART * 4);
            lvh_round(ar, SE_ART, SE_ART / 2);
        }
        bitmap_destroy(b);
    } else {
        memcpy(ar, sq, SE_ART * SE_ART * 4);
        lvh_round(ar, SE_ART, SE_ART / 2);
    }
}

static int lvse_pending_scope __attribute__((section(".scratch")));
static const lib_src_t *lvse_pending_src __attribute__((section(".scratch")));

static unsigned lvse_cgen(void) { return lvse.src == &lib_td ? tda_cover_gen() : sba_cover_gen(); }

static void lvse_sync_model(int top) {
    int i, n = se_eng_nrec(), nrows = se_eng_nrows(), nterms = se_eng_nterms(), srch = se_eng_srch();
    lvse.m.lo = se_eng_lo(), lvse.m.hi = se_eng_hi(), lvse.m.chip = se_eng_chip_now();
    lvse.m.count = nrows;
    lvse.m.recent = nterms == 0 && nrows == 0 && n > 0;
    lvse.m.nrec = n;
    for (i = 0; i < n && i < 5; ++i) lvse.m.rec[i] = se_eng_rec(i);
    lvse.m.spin = lvse.src && srch && nrows == 0;
    lvse.m.status = (const char *)0;
    if (nrows == 0 && nterms != 0 && !srch) {
        int rc = se_eng_rc();
        if (lvse.src && rc != SBA_OK && rc != SBA_CANCELLED) {
            snprintf(lvse.st_buf, sizeof lvse.st_buf, "%s",
                     rc == SBA_NOTFOUND ? TR("Can't connect to the server") : sbs_request_message(rc, 0));
            lvse.m.status = lvse.st_buf;
        } else
            lvse.m.status = TR("No Results");
    }
    if (lvse.src) {
        /* Pending tiles share the generation from before the first lookup. */
        ls_cover_reset(&lvse.covers);
        lvse.cgen = lvse_cgen();
    }
    lvse_art_clear();
    lvsr_changed(top);
}

static void lvse_row(int i, lvsr_row *out) {
    int kind = 2, star = 0;
    lvse.r_title[0] = lvse.r_sub[0] = 0;
    se_eng_row(i, &kind, (unsigned *)0, lvse.r_title, lvse.r_sub, &star);
    out->title = lvse.r_title, out->sub = lvse.r_sub, out->kind = kind, out->star = star;
}

/* Keep decoded tiles. Only a cover generation change can satisfy a pending lookup. */
static void lvse_retry(void) {
    unsigned gen = lvse_cgen();
    int k, changed = !se_eng_srch() && gen != lvse.cgen;
    if (!changed && ls_cover_wait(&lvse.covers)) return;
    if (changed) lvse.cgen = gen;
    for (k = 0; k < LVSE_TILES; ++k) {
        if (lvse.st[k] != LVL_ART_PENDING) continue;
        if (changed)
            lvse.slot[k] = 0;
        else
            lvse.st[k] = LVL_ART_NONE;
    }
}

static const unsigned *lvse_cover(int item, int *state) {
    int k = item % LVSE_TILES, kind = 2;
    if (!lvse.tex || item < 0) {
        *state = LVL_ART_NONE;
        return (const unsigned *)0;
    }
    if (lvse.slot[k] == item + 1 && lvse.st[k] == LVL_ART_YES) {
        *state = LVL_ART_YES;
        return lvse_tile(k);
    }
    *state = lvse.slot[k] == item + 1 ? lvse.st[k] : LVL_ART_SOON;
    se_eng_row(item, &kind, (unsigned *)0, (char *)0, (char *)0, (int *)0);
    return lvse_tile(kind == 0 ? LVSE_TILES + 1 : LVSE_TILES);
}

static int lvse_cover_step(int first, int last) {
    int i;
    if (!lvse.tex) return 0;
    for (i = first; i <= last + 2 && i < lvse.m.count; ++i) {
        int k = i % LVSE_TILES, asked = 0, kind = 2;
        char url[80];
        unsigned *px;
        if (lvse.slot[k] == i + 1) continue;
        lvse.slot[k] = i + 1;
        px = lvse_tile(k);
        se_eng_row(i, &kind, (unsigned *)0, (char *)0, (char *)0, (int *)0);
        if (se_eng_cover(i, url, &asked) && cc_decode(lvse.win, url, 1, SE_ART, 1, px)) {
            lvh_round(px, SE_ART, kind == 0 ? SE_ART / 2 : SE_ART_R);
            lvse.st[k] = LVL_ART_YES;
        } else {
            lvse.st[k] = asked && lvse.src && ls_cover_wait(&lvse.covers) ? LVL_ART_PENDING : LVL_ART_NONE;
        }
        lvsr_cover_ready(i);
        return 1;
    }
    return 0;
}

static void lvse_play_song_cb(void *queue, int idx, int cls) {
    (void)cls;
    start_player(queue, idx, CLASS_ALL_SONGS, PLAY_MODE);
}

static int lvse_play_start(int want, int how, void (*open)(void *queue, int idx, int cls)) {
    void *list = se_eng_list(2), *q;
    (void)how;
    if (!list || (unsigned)want >= deque_size(list)) return -1;
    q = _create_deque("stSongInfo");
    if (!q) return -1;
    deque_init(q);
    _deque_push_back(q, deque_at(list, (unsigned)want));
    if (deque_size(q) != 1) {
        deque_destroy(q);
        return -1;
    }
    so_play_own(q, 0, SO_KEEP, open);
    deque_destroy(q);
    return 0;
}

static void lvse_open_row(int i) {
    int kind = 2;
    unsigned idx = 0;
    void *rec = se_eng_row(i, &kind, &idx, (char *)0, (char *)0, (int *)0);
    if (!rec) return;
    se_eng_rec_add(se_eng_query());
    if (kind == 0 || kind == 1 || kind == 3) {
        int x, y, side;
        if (lvsr_row_box(i, &x, &y, &side)) lvh_morph_arm(x, y, side);
    }
    if (lvse.src && kind == 0) {
        albums_open_src(lvse.src, rec);
        lvh_morph_clear();
        return;
    }
    if (lvse.src && kind == 1) {
        album_open_src(lvse.src, 0, rec);
        lvh_morph_clear();
        return;
    }
    if (lvse.src && kind == 3) {
        songs_open_src_in(lvse.src, LS_PLAYLISTS, rec, cc_str(rec, REC_TITLE));
        lvh_morph_clear();
        return;
    }
    if (kind == 0) {
        if (albums_open_artist(se_eng_list(0), idx, CLASS_ARTISTS) == -1)
            coverflow_artist(se_eng_list(0), idx, CLASS_ARTISTS);
        lvh_morph_clear();
    } else if (kind == 1) {
        cc_open_album((void *)0, 0, (int)idx);
        lvh_morph_clear();
    } else if (kind == 3) {
        if (songs_open_playlist(I(rec, REC_DISC), cc_str(rec, REC_TITLE)) == -1) {
            snprintf((char *)NAV_TITLE, 0x200, "%s", cc_str(rec, REC_TITLE));
            *(int *)(CLASSINFO + 4) = I(rec, REC_DISC);
            navigator_to_with_context("allmusic_page", (const void *)CLASS_PLAYLIST_SONGS);
        }
        lvh_morph_clear();
    } else {
        if (lvse.src) {
            void *list = se_eng_list(2);
            if (so_play_src(lvse.src, CLASS_ALL_SONGS, list, (int)idx, SO_KEEP, pod_start_player) == -2)
                ls_dsd_confirm(lvse.src, list, (int)idx);
            return;
        }
        if (!se_eng_valid()) {
            lvse.wait_ms = 1;
            return;
        }
        {
            char u[80];
            if (se_eng_cover(i, u, (int *)0)) lvp_lend(u);
        }
        if (!lvp_play(lvse.win, rec, i, lvse_play_start, (int)idx, 0)) lvse_play_start((int)idx, 0, lvse_play_song_cb);
    }
}

/* Long-press sheet (local library only). */
static void lvse_add_song(int idx) {
    void *list = se_eng_list(2);
    if (list && se_eng_valid() && (unsigned)idx < deque_size(list)) {
        if (picker_open_rec(CLASS_ALL_SONGS, deque_at(list, (unsigned)idx)) < 0) pod_toast(TR("msg_addfailed"));
    }
}

static void lvse_sheet_cb(int idx, int act) {
    void *win = lvse.win;
    se_eng_sheet_act(lvse.hold_kind, idx, act);
    if (lvse.win == win && m1_is_top(win)) lvse_sync_model(0);
}

static void lvse_hold(int i) {
    int kind = 2, st = LVL_ART_NONE;
    unsigned idx = 0;
    void *rec;
    const unsigned *px;
    rec = se_eng_row(i, &kind, &idx, lvse.sh_title, lvse.sh_sub, (int *)0);
    if (!rec) return;
    if (lvse.src) {
        if (kind != 2) return;
        px = lvse_cover(i, &st);
        lvm_head(lvse.sh_title, lvse.sh_sub, st == LVL_ART_YES ? px : (const unsigned *)0, SE_ART);
        rowmenu_open_src(lvt_sheet(lvse.win), (int)idx, rec, (rowmenu_add_fn)0, lvse.src);
        return;
    }
    if (kind == 2 && !se_eng_valid()) return;
    lvse.hold_kind = kind, lvse.hold_idx = (int)idx;
    px = lvse_cover(i, &st);
    lvm_head(lvse.sh_title, lvse.sh_sub, st == LVL_ART_YES ? px : (const unsigned *)0, SE_ART);
    if (kind == 2) {
        rowmenu_open_src(lvt_sheet(lvse.win), (int)idx, rec, lvse_add_song, (const lib_src_t *)0);
    } else if (kind == 1) {
        if (I(rec, REC_ID) != -1 && *cc_str(rec, REC_ALBUM))
            rowmenu_open_album(lvt_sheet(lvse.win), (int)idx, pins_has_album(cc_str(rec, REC_ALBUM)), lvse_sheet_cb);
        else
            lvm_head((const char *)0, (const char *)0, (const unsigned *)0, 0);
    } else if (kind == 3) {
        rowmenu_open_playlist(lvt_sheet(lvse.win), (int)idx,
                              pins_has_playlist(I(rec, REC_DISC), cc_str(rec, REC_TITLE)), lvse_sheet_cb);
    } else {
        int has = pins_has_artist(cc_str(rec, REC_TITLE));
        const rowmenu_row_t rows[] = {
            {"Play", "rm_ic_pplay", RMA_PLAY},
            {"Shuffle", "rm_ic_pshuffle", RMA_SHUFFLE},
            RM_GROUP,
            {has ? "Unpin Artist" : "Pin Artist", has ? "rm_ic_unpin" : "rm_ic_pin", RMA_PIN}};
        rowmenu_open_rows(lvt_sheet(lvse.win), (int)idx, rows, se_eng_artist_pinnable(rec) ? 4 : 2, lvse_sheet_cb);
    }
}

/* Page callbacks. */
static void lvse_act(int what, int arg) {
    if (what == LVK_CHANGE) {
        const char *t = lvkb_text();
        if (strcmp(t, lvse.typed)) {
            snprintf(lvse.typed, sizeof lvse.typed, "%s", t);
            lvse.wait_ms = (lvse.src ? SE_DEBOUNCE_SRC : SE_DEBOUNCE) * SE_TICK_MS;
        }
        return;
    }
    if (what == LVK_GO) {
        se_eng_rec_add(lvkb_text());
        if (lvse.wait_ms > 0) {
            lvse.wait_ms = 0;
            se_eng_apply(lvse.typed);
            lvse_sync_model(1);
        }
        lvkb_show(0);
        return;
    }
    if (what == LVK_HIDE) return;
    if (what == LVS_CHIP) {
        se_eng_chip(arg);
        lvse_sync_model(1);
        return;
    }
    if (what == LVS_REC) {
        char q[64];
        snprintf(q, sizeof q, "%s", se_eng_rec(arg));
        snprintf(lvse.typed, sizeof lvse.typed, "%s", q);
        lvkb_set_text(q);
        lvse.wait_ms = 0;
        se_eng_apply(q);
        lvse_sync_model(1);
        return;
    }
    if (what == LVS_REC_DEL) {
        se_eng_rec_remove(arg);
        lvse_sync_model(0);
        return;
    }
    if (what == LVS_ROW) {
        lvse_open_row(arg);
        return;
    }
    if (what == LVS_HOLD) {
        lvse_hold(arg);
        return;
    }
    lvp_act(what, arg);
}

static int lvse_work(void) {
    int did, first = 0, last = -1, speed;
    unsigned now = time_now_ms(), dt = now - lvse.tick_at;
    lvse.tick_at = now;
    if (lvs_layers(&did)) return did;
    if (lvse.wait_ms > 0) {
        lvse.wait_ms -= dt > 100 ? 100 : (int)dt;
        if (lvse.wait_ms <= 0) {
            lvse.wait_ms = 0;
            se_eng_apply(lvse.typed);
            lvse_sync_model(1);
            return 1;
        }
    }
    if (se_eng_poll()) {
        lvse_sync_model(1);
        return 1;
    }
    if (!lvse.src && !se_eng_loaded()) {
        if (!lvse.framed) {
            lvse.framed = 1;
            return 1;
        }
        if (!lvh_busy() && se_eng_warm_step()) return 1;
    }
    if (lvse.m.recent || lvse.m.count <= 0) return 0;
    speed = lvsr_window(&first, &last);
    if (speed > LVL_FAST) {
        if (!lvsr_landing(&first, &last)) return 0;
    }
    {
        unsigned t0 = speed ? 0 : time_now_ms();
        int n = 0, got = lvse_cover_step(first, last);
        if (!speed)
            while (got && ++n < LVSE_BURST_MAX && time_now_ms() - t0 < LVSE_BURST_MS) {
                if (!lvse_cover_step(first, last)) break;
            }
        if (got) return 1;
    }
    if (lvse.src && ls_cover_due(&lvse.covers)) lvse_retry();
    return 0;
}

static void lvse_front(void) {
    if (lvse.woke) {
        lvse.woke = 0;
        lvkb_set_text(lvse.saved_text);
    }
    if (lvs_layers_front()) return;
    fs_check();
    if (!se_eng_valid()) {
        lvse.wait_ms = 0;
        if (lvse.typed[0]) {
            se_eng_apply(lvse.typed);
            lvse_sync_model(0);
        } else {
            se_eng_invalidate();
            lvse.framed = 0;
            lvse_sync_model(1);
        }
    } else {
        if (lvse.src) {
            int k;
            for (k = 0; k < LVSE_TILES; ++k)
                if (lvse.slot[k] && lvse.st[k] != LVL_ART_YES) lvse.slot[k] = 0, lvse.st[k] = LVL_ART_SOON;
            ls_cover_reset(&lvse.covers);
            lvse.cgen = lvse_cgen();
        }
        lvsr_redraw();
    }
}

static lvh_park_mode lvse_park(void) {
    if (lvd_shown()) return LVH_PARK_BLOCKED;
    return lvp_on() || lvkb_shown() ? LVH_PARK_INTERNAL : LVH_PARK_READY;
}

static void lvse_suspend(void) {
    snprintf(lvse.saved_text, sizeof lvse.saved_text, "%s", lvkb_text());
    lvse.was_shown = lvkb_shown();
    lvse.off = lvsr_off();
}

static void lvse_wake(void) {
    lvse.woke = 1;
    lvse.framed = 0;
    if (lvse.light != pal_light()) lvse_make_blanks();
    lvkb_sync_layer(&lvse.m.kb);
    lvse.m.kb.start_hidden = !lvse.was_shown;
    lvsr_give(&lvse.m);
    lvsr_scroll(lvse.off);
}

static int lvse_begin(void *win) {
    static const char *const chip_key[SE_CHIPS] = {"Top Results", "Artists", "Albums", "Songs", "Playlists"};
    int i;
    memset(&lvse, 0, sizeof lvse);
    lvse.win = win, lvse.scope = lvse_pending_scope, lvse.src = lvse_pending_src;
    if (se_eng_open(lvse.scope, lvse.src) != 0) return -1;
    lvse.tex = calloc((LVSE_TILES + 2) * SE_ART * SE_ART, 4);
    if (!lvse.tex) {
        se_eng_close();
        return -1;
    }
    lvse_make_blanks();
    lvse.m.lo = se_eng_lo(), lvse.m.hi = se_eng_hi(), lvse.m.chip = se_eng_chip_now();
    for (i = lvse.m.lo; i < lvse.m.hi; ++i) lvse.m.chip_word[i] = TR(ls_song_key(lvse.src, chip_key[i]));
    lvse.m.rec_head = TR("Recently Searched");
    lvse.m.row = lvse_row, lvse.m.cover = lvse_cover;
    lvkb_config(&lvse.m.kb, lvse.src == &lib_td ? TR("Search in Tidal") : TR("Search"), TR("Search"), KB_MAX, 0);
    lvse.m.nrec = se_eng_nrec();
    lvse.m.recent = lvse.m.nrec > 0;
    for (i = 0; i < lvse.m.nrec && i < 5; ++i) lvse.m.rec[i] = se_eng_rec(i);
    fs_check();
    lvse.tick_at = time_now_ms();
    lvsr_give(&lvse.m);
    return 0;
}

static void lvse_end(void) {
    lvt_end(lvse.win);
    free(lvse.tex);
    se_eng_close();
    memset(&lvse, 0, sizeof lvse);
}

int lvsearch_open(int scope, const lib_src_t *src) {
    static const lvh_page page = {
        .name = "LVGL Search",
        .view = &lvsr_view,
        .begin = lvse_begin,
        .act = lvse_act,
        .work = lvse_work,
        .front = lvse_front,
        .leave = lvs_leave,
        .end = lvse_end,
        .dark = lvp_dark,
        .park = lvse_park,
        .suspend = lvse_suspend,
        .wake = lvse_wake,
        .player = 1,
    };
    if (lvse.win || scope < SEARCH_ALL || scope >= se_chip_count(src)) return -1;
    lvse_pending_scope = scope, lvse_pending_src = src;
    return lvh_open_sheet(&page);
}
