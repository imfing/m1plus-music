/* The LVGL Now Playing page, stock side: the playing track, its cover and what a tap does (docs/modules/lvgl-player.md
 * "Now Playing"). patch/lvgl/lvnow.c draws and moves it.
 *
 * The art page of the stock-drawn Now Playing (patch/nowplaying.c) again, over the LVGL album page (patch/lvalbum.c) or
 * a list drawn by LVGL, in their window. The player is stock's, driven by the calls the mini player bar and the
 * iPod page use. A local track's lyrics and information are the page's other sides (patch/lvlyr.c, patch/lvinfo.c); a server
 * track's, spoken audio, radio and streams are the stock-drawn page's.
 *
 * A tap on a track starts the player, then the page opens: the music does not wait for the cover's way.
 */
#include "offsets.inc"
#include "stock.h"
#include "i18n.h"
#include "home.h"
#include "common.h"
#include "entries.h"
#include "covercache.h"
#include "favset.h"
#include "fnv.h"
#include "grid.h"
#include "libsrc.h"
#include "picker.h"
#include "books.h"
#include "pcfeed.h"
#include "pcnotes.h"
#include "podcasts.h"
#include "minibar.h"
#include "radio.h"
#include "sbapi.h"
#include "sbsrc.h"
#include "tdapi.h"
#include "tdsrc.h"
#include "lvtd.h"
#include "songinfo.h"
#include "songops.h"
#include "lvhost.h"
#include "lvlyr.h"
#include "queueshare.h"

#define LVP_LOOK_MS 200
#define LVP_SOON_MS 50 /* ... and for LVP_SOON_FOR after a tap on a button */
#define LVP_SOON_FOR 700
#define LVP_NOTE_MS 500 /* the listen's clock (recent_note), as the stock-drawn page's tick */
#define LVP_NONE_MS 2000 /* stock starts on a new track's cover within this long: no cover before that means nothing */
#define LVP_DRAWN_MS 500 /* a new cover has turned in by then (patch/lvgl/lvnow.c TURN_MS) */
#define LVP_STALE_MS 6000 /* a cover stock does not say is this track's is another's, for this long */
#define LVP_GAP_MS 2000 /* a track change leaves the player without a length for a moment: the last times stay */
#define LVP_STOP_MS 1200 /* a track change leaves mclGetPlayStatus() at NP_STOPPED for a moment: hold playing/cover */
#define LVP_BACK_MS 2000 /* a track this soon after Previous is the one before */
#define LVP_IDLE_MS 10000 /* Idle Display inactivity timeout */
#define LVP_HI_TMP "/tmp/m1plus-npcover.jpg" /* transient 320 px cover extracted from original art */
#define LVP_HI_TRY_MS 6000 /* how long a track waits for the shared cover worker */
#define LVP_HI_RUN_MS 10000 /* how long a 320 px extraction job may run */
#define LVP_HI_HOLD_MS 3000 /* ... and how long the album's small picture waits for it before stock's file is shown */
/* DONE: the source gives no sharper picture, which holds for every track with the same cover. LATE: the worker was not to be
 * had, or hung, which says nothing of the source: the next track, or this one back in front, asks again. */
enum { LVP_HI_IDLE = 0, LVP_HI_RUN = 1, LVP_HI_READY = 2, LVP_HI_DONE = 3, LVP_HI_LATE = 4 };
#define LVP_AB_MS 250 /* background A-B Repeat check period (active only while state == 2) */
#define LVP_AB_SEEK_MS 500 /* minimum interval between A-B seeks while stock decoder settles */
#define LVP_RD_CARD 0x2e2c2cu /* #2C2C2E, the card behind the radio glyph */
#define LVP_RD_INK 0x93u /* pod_ic_rd_art's ink level */
#define LVP_RD_LOGO 192 /* station logo size on NP_ART */
#define LVP_REC_GENRE 0x1c /* stSongInfo genre pointer (manage_myfav 0x4f00b4) */
#define LVP_ID3_CUE 0x400 /* playsong_id3info offsets (docs/modules/addresses.md) */
#define LVP_ID3_ALBUM 0x404
#define LVP_ID3_ARTIST 0x504
#define LVP_ID3_GENRE 0x604
#define LVP_ID3_TITLE 0x684

/* The Now Playing "..." sheet's rows (lvm_sheet / lvm_sheet_pages, LVN_MORE_PICK). */
enum {
    MORE_ALBUM,
    MORE_ARTIST,
    MORE_ADD,
    MORE_INFO,
    MORE_LYRICS,
    MORE_MODE,
    MORE_SLEEP,
    MORE_SPEED,
    MORE_AB,
    MORE_ART,
    MORE_DELETE,
    MORE_BACK,
    MODE_TAPE,
    MODE_VINYL,
    MODE_VU,
    MODE_LYRICS,
    MORE_GOEP,
    MORE_RD_FAV,
    MORE_RD_INFO,
    MORE_RADIO
};
#define LVP_DEL_FILE 0x14 /* stock confirminfo_dialog answer: delete file too (patch/playmore.c PM_DEL_FILE) */
#define LVP_DEL_PATH 768

static struct {
    void *win;
    int on;
    lvn_model m;
    char title[256], artist[256], idx_codec[24], idx_val[32], ab_val[24], ep_meta[72];
    unsigned *small,
        *art[2]; /* AH_ART squared; NP_ART_TALL squared, m.art of it used: the cover shown (m.cover) and the next or the last one */
    unsigned back; /* when Previous was tapped */
    unsigned track, expect, was,
        since; /* the track shown; the one just started, which the player does not report yet; what played before; when */
    unsigned
        sheet_track; /* track key when the "..." sheet opened, so Delete never targets a track that changed under it */
    unsigned sig, fkey; /* the cover file shown (np_cover_sig), 1 for none; np_file_key of stock's cover file */
    unsigned *fit,
        *last_fit; /* whole non-square or 320 px artwork for idle, including the outgoing track during a turn */
    int need_fit; /* uncropped or > m.art file, not yet requested by Idle Display */
    int small_cover; /* stock's local cover file is smaller than NP_ART: extract ours even at that size */
    unsigned
        scope; /* lvp_scope of the track, when the cover shown is not stock's file or may be replaced by one that is not: only that album shares it. 0: any track with this file */
    unsigned cgen; /* sba_cover_gen when a server track's cover file was last looked for */
    int hi_alternate; /* cc_build_other of LVP_HI_TMP */
    int hi_st, hi_worker, hi_src; /* LVP_HI_*; owns the shared worker; COVER_SRC the 320 px job/file belongs to */
    unsigned hi_track, hi_at; /* track key the hi-res state belongs to; when waiting or extraction began */
    unsigned hi_own; /* lvp_hi_owner's number when LVP_HI_TMP became this page's, 0 never */
    int tile; /* COVER_REAL, or COVER_PLACE_* of the theme lvp.art's p_default was decoded in */
    int small_tile; /* COVER_REAL, or COVER_PLACE_* of the theme lvp.small's p_default was decoded in */
    unsigned tone; /* lvp_colour's, and the theme it was for */
    int light;
    int saw; /* stock was seen at work on this track's cover */
    int snap_cover; /* next decoded cover snaps in place (track changed out of sight while locked/dark) */
    int cover_src; /* COVER_SRC (-2 remote) when cover_of settled, -1 to force a re-check */
    unsigned cover_of, cover_at; /* the track m.cover is known to be of, and since when */
    unsigned cover_album; /* album cache key currently shown (m.cover or initial small), 0 none */
    unsigned track_album_for; /* lvp_key(rec) that track_album / track_album_has belong to */
    unsigned track_album; /* canonical album cache key resolved for track_album_for */
    int track_album_has; /* 1 cache file exists, 0 known missing, -1 unchecked */
    unsigned preview_track; /* track key whose 168 px cache preview is currently in m.cover, 0 none */
    int preview_tried; /* 1 once lvp_preview has been attempted for lvp.track */
    int tags; /* 1 once PLAYSONG_ID3INFO matched the current track */
    int tipw; /* 1 while the first-use close hint (NPTIP_FILE) is still to be shown */
    int rest; /* the page stood still a tick ago */
    unsigned opened, next, note, soon, gap, stop_at;
    int shrink; /* the setting Cover Shrink */
    void *strip; /* the page's rows on the status bar (m.over) */
    int shown; /* they are over it */
    unsigned sum; /* of their pixels */
    char lent[256]; /* lvp_lend's file */
    int item; /* the item of the page below its cover came out of */
    int radio, rd_logo_ok, rd_logo_bad, rd_at, idle; /* Radio Now Playing mode and its logo state; idle: Not Playing */
    unsigned rd_url_h;
    char rd_fav[RD_FAV_MAX + 1];
    char *notes; /* spoken-audio episode notes (heap, PF_NOTE + 1) */
    unsigned idle_at, touched; /* last user activity (ms) and lvn_touched() snapshot */
    unsigned fav_gen; /* sba_gen() when server track's m.fav was last synced */
    int wake_side, wake_full, wake_queue, wake_qoff, wake_strip; /* saved across lvp_sleep/lvp_wake */
    unsigned shows, starts, start_sum, start_max, decodes, decode_sum, decode_max; /* for the log */
} lvp __attribute__((section(".scratch")));

/* Persistent A-B Repeat state (outlives lvp_drop so looping continues when Now Playing closes or the screen sleeps). */
static struct {
    unsigned track, timer, seek_at;
    int state, a, b;
} lvp_ab __attribute__((section(".scratch")));

int lvp_on(void) { return lvp.on; }
int lvp_ab_active(void) { return lvp_ab.state == 2 && lvp_ab.b > lvp_ab.a; }

static unsigned lvp_key(void *rec) {
    unsigned h[2];
    so_song_key(rec, h);
    return h[0] | 1;
}

static void lvp_ab_clear(void) {
    if (lvp_ab.timer) timer_remove(lvp_ab.timer), lvp_ab.timer = 0;
    lvp_ab.track = 0, lvp_ab.seek_at = 0, lvp_ab.state = lvp_ab.a = lvp_ab.b = 0;
    if (lvp.on) lvp.m.ab_state = lvp.m.ab_a = lvp.m.ab_b = 0;
}

static int lvp_ab_sync(void) {
    int st = 0, a = 0, b = 0, changed;
    if (!lvp.on) return 0;
    if (lvp_ab.state && lvp_ab.track == lvp.track) st = lvp_ab.state, a = lvp_ab.a, b = lvp_ab.b;
    changed = lvp.m.ab_state != st || lvp.m.ab_a != a || lvp.m.ab_b != b;
    lvp.m.ab_state = st, lvp.m.ab_a = a, lvp.m.ab_b = b;
    return changed;
}

static int lvp_ab_should_seek(int pos, int len, unsigned now) {
    return lvp_ab.state == 2 && len > 0 && lvp_ab.b > lvp_ab.a && pos >= lvp_ab.b &&
           (!lvp_ab.seek_at || (unsigned)(now - lvp_ab.seek_at) >= LVP_AB_SEEK_MS);
}

static int lvp_ab_check(void) {
    void *rec;
    int pos = 0, len = 0;
    unsigned now;
    if (lvp_ab.state != 2 || lvp_ab.b <= lvp_ab.a) return 0;
    rec = cc_playing();
    if (!rec || lvp_key(rec) != lvp_ab.track) {
        lvp_ab_clear();
        if (lvp.on) lvn_changed(0);
        return 0;
    }
    now = time_now_ms();
    if (mclGetPlayStatus() == MB_PLAYING && get_playtimeandlength(&pos, &len) == 1 &&
        lvp_ab_should_seek(pos, len, now)) {
        lvp_ab.seek_at = now | 1;
        if (lvp.on) lvp.m.pos = lvp_ab.a, lvly_seek(lvp_ab.a), lvn_changed(0);
        seek_time(lvp_ab.a);
    }
    return 1;
}

static int lvp_ab_tick(const void *timer) {
    (void)timer;
    if (!lvp_ab_check()) {
        lvp_ab.timer = 0;
        return RET_OK;
    }
    return RET_REPEAT;
}

static int lvp_kind(void *rec) {
    const char *p = rec ? cc_str(rec, REC_PATH) : "";
    if (pc_is_path(p)) return LVN_PODCAST;
    if (bk_is_path(p)) return LVN_BOOK;
    return LVN_MUSIC;
}
static int lvp_server(void *rec) { return ls_rec_server(rec); }
static int lvp_stream(void) { return sbs_playing_stream() || tda_playing_stream(); }
static int lvp_speed(void) {
    int mode = *(volatile int *)PLAYSPEED_MODE;
    return mode < 0 || mode >= PC_SPEEDS ? 0 : mode;
}

int lvp_fav(void *rec) {
    ls_row_t x;
    const char *p;
    const lib_src_t *src;
    if (!rec) return -1;
    p = cc_str(rec, REC_PATH);
    if (bk_is_path(p) || (!pc_is_path(p) && qp_stream())) return -1;
    if (pc_is_path(p)) return checkFavExist(rec) != 0;
    src = ls_rec_source(rec);
    if (!src) return fs_has_rec(rec) != 0;
    memset(&x, 0, sizeof x);
    src->row(src, rec, &x);
    return x.fav != 0;
}

static void lvp_notes_load(void *rec) {
    const char *path = rec ? cc_str(rec, REC_PATH) : "";
    pc_ep_t ep;
    char d[40], l[24];
    free(lvp.notes);
    lvp.notes = (char *)0;
    lvp.m.notes = (const char *)0;
    lvp.ep_meta[0] = 0;
    lvp.m.ep_meta = (const char *)0;
    if (!pc_is_path(path)) return;
    memset(&ep, 0, sizeof ep);
    pc_ep_of(path, &ep);
    d[0] = l[0] = 0;
    if (ep.pub) pc_when(ep.pub, (unsigned)time((long *)0), d, sizeof d);
    if (ep.dur) pc_len_text(l, sizeof l, ep.dur);
    if (d[0] || l[0]) {
        snprintf(lvp.ep_meta, sizeof lvp.ep_meta, "%s%s%s", d, d[0] && l[0] ? " \xc2\xb7 " : "", l);
        lvp.m.ep_meta = lvp.ep_meta;
    }
    lvp.notes = calloc(PF_NOTE + 1, 1);
    if (!lvp.notes) return;
    {
        char f[PC_FILE * 3 + 24];
        const char *q, *name = path;
        unsigned dl;
        for (q = path; *q; ++q)
            if (*q == '/') name = q + 1;
        dl = (unsigned)(name - path);
        if (ep.guid && dl + 8 < sizeof f) {
            memcpy(f, path, dl);
            memcpy(f + dl, ".notes", 7);
            pno_read(f, ep.guid, lvp.notes, PF_NOTE + 1);
        }
        if (!lvp.notes[0] && ep.desc[0]) snprintf(lvp.notes, PF_NOTE + 1, "%s", ep.desc);
    }
    if (lvp.notes[0]) lvp.m.notes = lvp.notes;
}

static void lvp_colour(unsigned tone) {
    lvp.tone = tone, lvp.light = pal_light();
    if (pal_light()) {
        unsigned c = lvh_rgb(tone & 0xffffff) & 0xffffff, hi = 64, i, v = 0;
        for (i = 0; i < 24; i += 8) hi = (c >> i & 255) > hi ? c >> i & 255 : hi;
        for (i = 0; i < 24; i += 8) v |= (c >> i & 255) * 255 / hi << i;
        lvp.m.top = lvh_mix(lvh_paper(), v, 116);
        lvp.m.bottom = lvh_mix(lvh_paper(), v, 68);
        return;
    }
    lvp.m.top = lvh_rgb(m1_shade(tone & 0xffffff, 0, NP_ALPHA_TOP, NP_ALPHA_BOTTOM, NP_WIN_H)) & 0xffffff;
    lvp.m.bottom = lvh_rgb(m1_shade(tone & 0xffffff, NP_WIN_H - 1, NP_ALPHA_TOP, NP_ALPHA_BOTTOM, NP_WIN_H)) & 0xffffff;
}

/* PLAYSONG_ID3INFO (0xa11ffc) if stock's get_id3info has parsed this exact track, else NULL. */
static const char *lvp_id3_for(void *rec) {
    const char *id3 = (const char *)PLAYSONG_ID3INFO, *path;
    if (!rec || lvp_server(rec)) return (const char *)0;
    path = cc_str(rec, REC_PATH);
    if (!path[0] || strcmp(id3, path) != 0 || *(const int *)(id3 + LVP_ID3_CUE) != I(rec, REC_CUE_START))
        return (const char *)0;
    return id3;
}

/* Fill title/artist from rec, falling back to PLAYSONG_ID3INFO for Folder tracks whose records lack tags. */
static int lvp_meta_sync(void *rec) {
    const char *id3 = lvp_id3_for(rec);
    const char *t = cc_str(rec, REC_TITLE), *a = cc_str(rec, REC_ARTIST);
    char nt[sizeof lvp.title], na[sizeof lvp.artist];
    int chg;
    lvp.tags = id3 != (const char *)0;
    if (!t[0] && id3 && id3[LVP_ID3_TITLE]) t = id3 + LVP_ID3_TITLE;
    if (!t[0]) t = lvt_name(rec);
    if (!a[0] && id3 && id3[LVP_ID3_ARTIST]) a = id3 + LVP_ID3_ARTIST;
    snprintf(nt, sizeof nt, "%s", t);
    snprintf(na, sizeof na, "%s", a);
    chg = strcmp(lvp.title, nt) != 0 || strcmp(lvp.artist, na) != 0;
    if (chg) {
        memcpy(lvp.title, nt, sizeof lvp.title);
        memcpy(lvp.artist, na, sizeof lvp.artist);
    }
    return chg;
}

/* LVP_HI_TMP is one file, and players lie over each other (lvh_swap_over puts lvp away): the last one to extract has it.
 * Outside lvp, so it outlives every page. */
static unsigned lvp_hi_owner __attribute__((section(".scratch")));

static int lvp_hi_mine(void) { return lvp.hi_own && lvp.hi_own == lvp_hi_owner; }

static void lvp_hi_unlink(void) { unlink(LVP_HI_TMP), unlink(LVP_HI_TMP ".tmp"); }

static void lvp_hi_drop(void) {
    if (lvp.hi_worker) cc_build_stop();
    if (lvp_hi_mine()) lvp_hi_unlink();
    lvp.hi_worker = 0, lvp.hi_own = 0;
    lvp.hi_st = LVP_HI_IDLE, lvp.hi_src = 0, lvp.hi_track = 0, lvp.hi_at = 0;
}

/* Another track, or the page put away: a result stays, a job or a wait starts over with a full LVP_HI_TRY_MS. */
static void lvp_hi_stop_run(void) {
    if (lvp.hi_st != LVP_HI_READY && lvp.hi_st != LVP_HI_DONE) lvp_hi_drop();
}

/* The page is about this record from now on. */
static void lvp_track(void *rec) {
    unsigned tone;
    lvp_hi_stop_run();
    lvp.track = lvp_key(rec);
    if (lvp_ab.state && lvp_ab.track != lvp.track) lvp_ab_clear();
    lvp_ab_sync();
    lvp.m.kind = lvp_kind(rec);
    lvp.m.speed = lvp_speed();
    lvp.m.notes_none = TR("No description");
    lvp_meta_sync(rec);
    lvp.m.fav = lvp_fav(rec);
    lvp.fav_gen = sba_gen() + tda_gen();
    lvp.m.home = lvt_on() ? lvt_home(rec) : lvp.m.home && !lvp.since; /* (a list lends the cover it opened from) */
    if (*cc_str(rec, REC_ALBUM) && m1_tone_get(cc_album_key(rec), &tone)) lvp_colour(tone);
    lvp.since = time_now_ms() | 1, lvp.saw = 0, lvp.snap_cover = 0, lvp.cover_src = -1, lvp.preview_tried = 0;
    if (lvp.m.playing) lvp.stop_at = lvp.since;
    lvp.m.back = lvp.back && time_now_ms() - lvp.back < LVP_BACK_MS, lvp.back = 0;
    lvp_notes_load(rec);
    lvly_track(&lvp.m.ly);
}

/* The cover: stock's own file of the playing track, as the stock-drawn page has it. */
static int lvp_same(const unsigned *a, const unsigned *b) { /* two covers */
    int i, n = lvp.m.art * lvp.m.art;
    for (i = 0; i < n && a[i] == b[i]; ++i) {
    }
    return i == n;
}

static void lvp_fit(cc_picture_t pic) {
    free(lvp.last_fit);
    lvp.last_fit = lvp.fit;
    lvp.m.fit = lvp.fit = pic.pixels;
    lvp.m.fit_w = pic.w, lvp.m.fit_h = pic.h;
}

static void lvp_cover_known(int done, int src) {
    if (!done) return;
    if (lvp.cover_of != lvp.track) lvp.cover_of = lvp.track, lvp.cover_at = time_now_ms();
    lvp.cover_src = src;
}

int lvp_shows(void *rec) {
    return !lvp.on || lvp.radio || !rec ||
           (!lvp.expect && lvp_key(rec) == lvp.track && lvp.cover_of == lvp.track &&
            time_now_ms() - lvp.cover_at >= LVP_DRAWN_MS);
}

/* src: lvp_hi_src. A FLAC file's own picture is always made: stock's may be another one (a back cover, an icon). */
static int lvp_hi_want(void *rec, int src) {
    return lvp.m.art > NP_ART || lvp.small_cover || lvn_idle_mode() == LVN_IDLE_COVER ||
           (src == COVER_SRC_EMBEDDED && cc_flac_path(cc_str(rec, REC_PATH)));
}

/* Stock's cover source for this exact local track: 2 embedded or 3 folder, else 0. */
static int lvp_hi_src(void *rec) {
    int src = *(volatile int *)COVER_SRC;
    const char *path;
    if (!rec || lvp.radio || lvp.idle || lvp_server(rec)) return 0;
    if (lvp.m.kind == LVN_MUSIC && qp_stream()) return 0;
    if (src != COVER_SRC_EMBEDDED && src != COVER_SRC_FOLDER) return 0;
    path = cc_str(rec, REC_PATH);
    if (*path != '/' || strcmp((const char *)COVER_PARSED, path)) return 0;
    return src;
}

static const char *lvp_hi_file(void *rec) {
    int src = lvp_hi_src(rec);
    return lvp.hi_st == LVP_HI_READY && lvp_hi_mine() && lvp.hi_track == lvp.track && src && src == lvp.hi_src &&
                   access(LVP_HI_TMP, F_OK) == 0
               ? LVP_HI_TMP
               : (const char *)0;
}

static int lvp_cover_live(void) {
    return lvp.m.cover && lvp.tile == COVER_REAL && (lvp.m.cover == lvp.art[0] || lvp.m.cover == lvp.art[1]);
}

/* What a track shares its cover with when the cover is not stock's own file: the album of that name, else the folder. Never 0. */
static unsigned lvp_scope(void *rec) {
    const char *s = cc_str(rec, REC_ALBUM);
    unsigned h = FNV_SEED, dir = h;
    if (*s) return cc_fnv(h, s) | 1;
    for (s = cc_str(rec, REC_PATH); *s; ++s) {
        h = (h ^ (unsigned char)*s) * FNV_PRIME;
        if (*s == '/') dir = h;
    }
    return dir | 1;
}

static int lvp_cover(void *rec);

static void lvp_hi_apply(void *rec) {
    cc_picture_t pic = {0};
    int want_sq = (lvp.m.art > NP_ART || lvp.small_cover || lvp.hi_alternate) && lvp_cover_live();
    unsigned fit = lvn_idle_mode() == LVN_IDLE_COVER ? LVU_W : 0;
    unsigned *tmp = (unsigned *)0;
    if (lvp.hi_alternate) lvp.scope = lvp_scope(rec);
    if (!want_sq && !fit) {
        if (lvp.fit) lvp_fit(pic);
        lvp.need_fit = 1;
        lvp.hi_st = LVP_HI_READY;
        lvn_changed(1); /* (the page lets go of the fitted picture before it is freed) */
        return;
    }
    if (want_sq) {
        tmp = calloc((unsigned)(lvp.m.art * lvp.m.art), 4);
        if (!tmp) {
            lvp_hi_unlink();
            lvp.hi_st = LVP_HI_DONE;
            return;
        }
    }
    if (!cc_decode_cover(lvp.win, "file://" LVP_HI_TMP, 0, want_sq ? (unsigned)lvp.m.art : 0, tmp, fit, &pic) ||
        (!want_sq && !pic.pixels)) {
        free(tmp);
        lvp_hi_unlink();
        lvp.hi_st = LVP_HI_DONE;
        return;
    }
    if (want_sq) {
        memcpy((unsigned *)lvp.m.cover, tmp, (unsigned)(lvp.m.art * lvp.m.art) * 4);
        lvp.small_cover = 0;
        lvp.need_fit = pic.w && !fit;
        lvp_colour(lvh_tone(*cc_str(rec, REC_ALBUM) ? cc_album_key(rec) : 0, tmp, lvp.m.art * lvp.m.art));
        free(tmp);
    }
    if (fit) {
        lvp.need_fit = 0;
        if (pic.pixels) lvp_fit(pic);
    } else if (lvp.fit) {
        lvp_fit(pic);
    }
    lvp.hi_st = LVP_HI_READY;
    lvn_changed(1);
}

/* Starts the extraction for the playing track, or begins to wait for the worker (LVP_HI_TRY_MS). */
static void lvp_hi_start(void *rec, int src) {
    unsigned now = time_now_ms();
    const char *track = cc_str(rec, REC_PATH);
    if (access(track, F_OK)) return;
    if (!lvp.hi_track) lvp.hi_track = lvp.track, lvp.hi_at = now | 1;
    if (cc_build_busy() || !cc_build_open(1, CC_MISSING)) {
        if ((int)(now - lvp.hi_at) >= LVP_HI_TRY_MS) lvp.hi_src = src, lvp.hi_st = LVP_HI_LATE;
        return;
    }
    lvp_hi_unlink();
    if (!++lvp_hi_owner) ++lvp_hi_owner;
    lvp.hi_own = lvp_hi_owner;
    if (cc_build_add_aspect(track, LVP_HI_TMP, LVU_W, src) != 1 || !cc_build_start()) {
        cc_build_stop();
        lvp.hi_src = src, lvp.hi_st = LVP_HI_LATE;
        return;
    }
    lvp.hi_worker = 1, lvp.hi_src = src, lvp.hi_at = now | 1, lvp.hi_st = LVP_HI_RUN;
}

/* Extract a 320 px cover from the track's own art on the shared worker when displaying above stock's 264 px size
 * (Status Bar off at 280 px, or fullscreen Idle Cover at 320 px) or stock's picture may be the wrong one (lvp_hi_want), then
 * upgrade the shown artwork in place. */
static void lvp_hi_poll(void *rec) {
    unsigned now = time_now_ms();
    int src;
    if (!lvp.on || lvp.radio || lvp.idle || lvp.cover_of != lvp.track) return;
    if (lvp.hi_track && lvp.hi_track != lvp.track) lvp_hi_drop();
    src = lvp_hi_src(rec);
    if (lvp.hi_st == LVP_HI_READY) {
        if (src != lvp.hi_src || !lvp_hi_mine()) lvp_hi_drop();
        return;
    }
    if (lvp.hi_st == LVP_HI_DONE || lvp.hi_st == LVP_HI_LATE) {
        if (src && src != lvp.hi_src) lvp_hi_drop();
        return;
    }
    if (lvp.hi_st == LVP_HI_RUN) {
        if (!src || src != lvp.hi_src) {
            lvp_hi_drop();
            return;
        }
        if (cc_build_done() >= 1) {
            int late = cc_build_stalled(); /* (given up on, which reads as finished) */
            lvp.hi_alternate = cc_build_other();
            cc_build_stop();
            lvp.hi_worker = 0;
            if (access(LVP_HI_TMP, F_OK))
                lvp.hi_st = late ? LVP_HI_LATE : LVP_HI_DONE;
            else if (lvp.sig)
                lvp_hi_apply(rec);
            else
                lvp.hi_st = LVP_HI_READY;
            if (!lvp.sig) lvp_cover(rec); /* (lvp_hold: no file is shown yet; ours is the first, or else stock's) */
            return;
        }
        if ((int)(now - lvp.hi_at) >= LVP_HI_RUN_MS) {
            lvp_hi_drop();
            lvp.hi_track = lvp.track, lvp.hi_src = src, lvp.hi_st = LVP_HI_LATE;
        }
        return;
    }
    if (!src || !lvp_hi_want(rec, src) || !lvp.m.cover || lvp.cover_of != lvp.track || lvp.tile != COVER_REAL) return;
    lvp_hi_start(rec, src);
}

/* Canonical 168 px cache key for a local album track: the track's own key if cached, else the library album row's
 * representative key (for guest/collab tracks), else the track's own key. When url (80 bytes) is non-NULL, fills it
 * with the matching cache URL or sets url[0] = 0 when uncached. *has gets 1 cached, 0 missing, -1 unchecked. */
static unsigned lvp_album_cache_key(void *rec, char *url, int *has) {
    char tmp[80], *out = url ? url : tmp;
    const char *album = rec ? cc_str(rec, REC_ALBUM) : "";
    unsigned key, rep;
    if (url) url[0] = 0;
    *has = 0;
    if (!*album) return 0;
    key = cc_album_key(rec);
    if (cc_url(out, key)) {
        *has = 1;
        return key;
    }
    rep = cc_album_rep_key(album);
    if (rep) {
        if (rep == key) {
            if (url) url[0] = 0;
            return rep;
        }
        if (url) {
            if (cc_url(url, rep))
                *has = 1;
            else
                url[0] = 0;
        } else {
            *has = -1;
        }
        return rep;
    }
    if (url) url[0] = 0;
    return key;
}

/* Cached per rec key so lvp_first, lvp_preview and lvp_cover share one lookup without duplicate probes or SQL. */
static unsigned lvp_track_album_key(void *rec, char *url) {
    unsigned rk = rec ? lvp_key(rec) : 0;
    int has = 0;
    if (url) url[0] = 0;
    if (!rk) return 0;
    if (lvp.track_album_for == rk) {
        if (!url || lvp.track_album_has == 0) return lvp.track_album;
        if (lvp.track_album) {
            lvp.track_album_has = cc_url(url, lvp.track_album) != (const char *)0;
            if (!lvp.track_album_has) url[0] = 0;
        }
        return lvp.track_album;
    }
    if (!url && lvp.cover_album && *cc_str(rec, REC_ALBUM) && cc_album_key(rec) == lvp.cover_album) {
        lvp.track_album_for = rk, lvp.track_album = lvp.cover_album, lvp.track_album_has = -1;
        return lvp.track_album;
    }
    lvp.track_album = lvp_album_cache_key(rec, url, &has);
    lvp.track_album_for = rk, lvp.track_album_has = has;
    return lvp.track_album;
}

/* Two-stage cover upgrade (stage 1): while stock parses a local track's cover, decode the album's 168 px cache with
 * Catmull-Rom upscaling so the cover turn and ambient fade start immediately; stage 2 replaces it in place. */
static int lvp_preview(void *rec) {
    cc_picture_t pic = {0};
    char url[80];
    unsigned key, fit, t, *to;
    int k, side = lvp.m.art, has_art = lvp.m.cover ? lvp.tile == COVER_REAL : lvp.small_tile == COVER_REAL;
    if (lvp.preview_tried) return 0;
    lvp.preview_tried = 1;
    if (!rec || lvp.radio || lvp.idle || lvp_server(rec) || lvp.m.kind != LVN_MUSIC || qp_stream()) return 0;
    if (!*cc_str(rec, REC_ALBUM)) return 0;
    if (has_art && lvp.cover_album &&
        (cc_album_key(rec) == lvp.cover_album ||
         (lvp.track_album_for == lvp.track && lvp.track_album == lvp.cover_album))) {
        if (lvp.track_album_for != lvp.track)
            lvp.track_album_for = lvp.track, lvp.track_album = lvp.cover_album, lvp.track_album_has = -1;
        if (lvp.preview_track) lvp.preview_track = lvp.track;
        return 0;
    }
    key = lvp_track_album_key(rec, url);
    if (!key) return 0;
    if (key == lvp.cover_album && has_art) {
        if (lvp.preview_track) lvp.preview_track = lvp.track;
        return 0;
    }
    if (!url[0]) return 0;
    k = lvp.art[0] && lvp.m.cover == lvp.art[0];
    if (!lvp.art[k]) lvp.art[k] = calloc(NP_ART_TALL * NP_ART_TALL, 4);
    to = lvp.art[k];
    if (!to) return 0;
    t = lvh_us();
    fit = lvn_idle_mode() == LVN_IDLE_COVER ? LVU_W : 0;
    if (!cc_decode_cover(lvp.win, url, 0, (unsigned)side, to, fit, &pic)) return 0;
    t = lvh_us() - t;
    ++lvp.decodes, lvp.decode_sum += t;
    if (t > lvp.decode_max) lvp.decode_max = t;
    lvp_hi_drop();
    lvp.sig = 0, lvp.fkey = 0, lvp.cover_of = 0, lvp.cover_src = -1, lvp.small_cover = 0, lvp.tile = COVER_REAL;
    lvp.preview_track = lvp.track, lvp.cover_album = key;
    lvp.need_fit = pic.w && !fit;
    lvp_colour(lvh_tone(key, to, side * side));
    if (!lvp.m.cover || !lvp_same(to, lvp.m.cover) || (fit && (pic.pixels || lvp.fit))) lvp.m.cover = to;
    lvp_fit(pic);
    lvn_changed(1);
    if (lvp.snap_cover) {
        lvp.snap_cover = 0;
        lvn_snap();
    }
    return 1;
}

/* 1: the page shows the album's small picture (lvp_preview's, or the one it opened with) and the sharp one is being made, so
 * that is the next: stock's file between the two would be one more change, each of which shows, and may be the wrong picture.
 * Not for a page just opening on what plays: nothing is on the screen yet, and stock's file is sharp at once. */
static int lvp_hold(void *rec) {
    int src = lvp_hi_src(rec);
    if (lvp.sig || lvp.hi_st > LVP_HI_RUN || !src || !lvp_hi_want(rec, src) || !np_cover_ready(rec)) return 0;
    if (lvp.m.cover ? !lvp.preview_track : lvp.small_tile != COVER_REAL) return 0;
    if (!lvp.cover_album || lvp_track_album_key(rec, (char *)0) != lvp.cover_album) return 0; /* (the last track's) */
    lvp_cover_known(1, -1);
    if (time_now_ms() - lvp.cover_at >= LVP_HI_HOLD_MS) return 0;
    if (lvp.hi_st == LVP_HI_IDLE) lvp_hi_start(rec, src);
    return lvp.hi_st == LVP_HI_RUN;
}

/* The longer side of a cover file, 0 when it cannot be told. */
static unsigned lvp_long_side(const char *path) {
    unsigned w = 0, h = 0, sof = 0;
    return !pc_pic_info(path, &w, &h, &sof) ? 0 : w > h ? w : h;
}

/* Whether stock has resized the picture of this file of its own. */
static int lvp_resized(void *rec, unsigned long_side) { return long_side == NP_ART && lvp_hi_src(rec); }

/* The cover of the playing track, once stock has written it (not the last track's). */
static int lvp_cover(void *rec) {
    cc_picture_t pic = {0};
    char url[NP_COVER_URL];
    int busy = 0, k, side = lvp.m.art, same_file, inplace, ok = 0;
    int remote = lvp_server(rec);
    int cur_src = remote ? -2 : *(volatile int *)COVER_SRC;
    int settled,
        fresh = remote && lvp.cgen != sba_cover_gen(); /* a cover was fetched: a larger one of this track's, maybe */
    if (fresh) lvp.cgen = sba_cover_gen();
    if (cur_src == COVER_SRC_BUSY) lvp.cover_src = -1;
    /* Settled with a confirmed real cover for this track and source: skip fopen/fseek/ftell on the 200 ms poll. */
    settled = lvp.cover_of == lvp.track && lvp.m.cover && lvp.tile == COVER_REAL && lvp.sig &&
              lvp.cover_src == cur_src && cur_src != COVER_SRC_BUSY;
    if (settled && !fresh && !(lvp.need_fit && lvn_idle_mode() == LVN_IDLE_COVER)) return 1;
    /* Until then a tile (or another file) only stands in for it. Asked before the file is looked for: it may land in between. */
    int ready = np_cover_ready(rec);
    int done = lvp.cover_of == lvp.track || ready || (!remote && (int)(time_now_ms() - lvp.since) >= LVP_STALE_MS);
    const char *server = remote ? ls_now_cover(rec) : (const char *)0;
    if (settled && remote && !server) return 1; /* (its file went: the picture stays) */
    const char *path = server ? server : np_cover_resolve(&busy, (const char *)0);
    const char *hi = !server ? lvp_hi_file(rec) : (const char *)0;
    int confirmed = remote ? server != (const char *)0 : ready;
    unsigned sig, fkey = 0, fit, t, *to, now = time_now_ms(), long_side = 0;
    if (busy) lvp.saw = 1;
    if (busy) return lvp_preview(rec);
    if (!server && (path && !remote && (lvp.m.kind != LVN_MUSIC || !qp_stream())
                        ? *(volatile int *)COVER_SRC && !np_cover_parsed(cc_str(rec, REC_PATH)) &&
                              (int)(now - lvp.since) < LVP_STALE_MS
                        : !lvp.saw && (int)(now - lvp.since) < LVP_NONE_MS))
        return lvp_preview(rec); /* (the last track's still) */
    sig = path ? np_cover_sig(path, server ? 0 : *(volatile int *)COVER_SRC) : 1;
    if (!sig) return 1;
    same_file = sig == lvp.sig;
    if (!same_file && path && lvp.m.cover && lvp.tile == COVER_REAL && lvp.fkey) {
        fkey = np_file_key(path);
        same_file = fkey != 0 && fkey == lvp.fkey;
    }
    if (same_file && lvp.tile == COVER_REAL && lvp.scope && lvp.scope != lvp_scope(rec))
        same_file = 0; /* (two albums whose files start with the same small icon) */
    if (same_file && !cover_place_stale(lvp.tile)) {
        if (sig != lvp.sig) {
            int src = lvp_hi_src(rec);
            lvp.sig = sig;
            if (lvp.hi_st == LVP_HI_READY || lvp.hi_st == LVP_HI_DONE) {
                if (src && (lvp.hi_src == src || !lvp.hi_src))
                    lvp.hi_track = lvp.track, lvp.hi_src = src;
                else
                    lvp_hi_drop();
            }
            hi = !server ? lvp_hi_file(rec) : (const char *)0;
        }
        if (lvp.tile == COVER_REAL)
            lvp.cover_album = !remote && lvp.m.kind == LVN_MUSIC && !qp_stream() && *cc_str(rec, REC_ALBUM)
                                  ? lvp_track_album_key(rec, (char *)0)
                                  : 0;
        lvp_cover_known(done, confirmed ? cur_src : -1);
        if ((hi || path) && lvp.need_fit && lvn_idle_mode() == LVN_IDLE_COVER) {
            lvp.need_fit = 0;
            snprintf(url, sizeof url, "file://%s", hi ? hi : path);
            if (cc_decode_cover(lvp.win, url, !hi && !server && lvp_resized(rec, lvp_long_side(path)), 0, (unsigned *)0,
                                LVU_W, &pic) &&
                pic.pixels) {
                lvp_fit(pic);
                lvn_changed(1);
            }
        }
        return 1;
    }
    inplace =
        lvp_cover_live() &&
        ((settled && remote) || /* (a server track's larger file) */
         (lvp.preview_track && (lvp.preview_track == lvp.track ||
                                (lvp.cover_album && !remote && lvp.m.kind == LVN_MUSIC && !qp_stream() &&
                                 *cc_str(rec, REC_ALBUM) && lvp_track_album_key(rec, (char *)0) == lvp.cover_album))));
    if (lvp.sig) lvp_hi_drop(), hi = (const char *)0;
    k = lvp.art[0] && lvp.m.cover == lvp.art[0]; /* (not the one on the screen) */
    if (!lvp.art[k]) lvp.art[k] = calloc(NP_ART_TALL * NP_ART_TALL, 4);
    to = lvp.art[k];
    if (!to) return 0;
    lvp.sig = sig, lvp.tile = COVER_REAL;
    t = lvh_us();
    fit = lvn_idle_mode() == LVN_IDLE_COVER ? LVU_W : 0;
    if (hi && !(ok = cc_decode_cover(lvp.win, "file://" LVP_HI_TMP, 0, (unsigned)side, to, fit, &pic)))
        lvp_hi_unlink(), lvp.hi_st = LVP_HI_DONE, hi = (const char *)0;
    if (!ok && path) {
        if (!server) long_side = lvp_long_side(path);
        snprintf(url, sizeof url, "file://%s", path);
        ok = cc_decode_cover(lvp.win, url, lvp_resized(rec, long_side), (unsigned)side, to, fit, &pic);
    }
    if (ok) {
        lvp.fkey = path ? (fkey ? fkey : np_file_key(path)) : 0;
        lvp.small_cover = long_side && long_side < NP_ART;
        lvp.scope = lvp.small_cover || (hi && lvp.hi_alternate) ? lvp_scope(rec) : 0;
        lvp_colour(lvh_tone(*cc_str(rec, REC_ALBUM) ? cc_album_key(rec) : 0, to, side * side));
        if (!inplace)
            lvp.cover_album = !remote && lvp.m.kind == LVN_MUSIC && !qp_stream() && *cc_str(rec, REC_ALBUM)
                                  ? lvp_track_album_key(rec, (char *)0)
                                  : 0;
    } else {
        cc_decode(lvp.win, GRID_PLACEHOLDER, 0, (unsigned)side, 1, to);
        lvp.tile = cover_place_kind();
        lvp.fkey = 0;
        lvp.small_cover = 0, lvp.scope = 0;
        lvp.cover_album = 0;
        lvp_colour(NP_NEUTRAL);
    }
    t = lvh_us() - t;
    ++lvp.decodes, lvp.decode_sum += t;
    if (t > lvp.decode_max) lvp.decode_max = t;
    lvp.preview_track = 0;
    lvp.need_fit = pic.w && !fit;
    if (inplace)
        memcpy((unsigned *)lvp.m.cover, to, (unsigned)(side * side) * 4);
    else if (!lvp.m.cover || !lvp_same(to, lvp.m.cover) || (fit && (pic.pixels || lvp.fit)))
        lvp.m.cover = to;
    lvp_fit(pic);
    lvp_cover_known(done, confirmed ? cur_src : -1);
    lvn_changed(1);
    if (lvp.snap_cover) {
        lvp.snap_cover = 0;
        lvn_snap();
    }
    return 1;
}

void lvp_lend(const char *url) { snprintf(lvp.lent, sizeof lvp.lent, "%s", url); }

/* What the page opens with: the album page's cover, else the album's cache file (by the album's own key when the track's,
 * a guest's on it, has none). */
static void lvp_first(void *rec) {
    const unsigned *px = !rec || lvt_home(rec) ? lvt_cover() : (const unsigned *)0;
    char url[80];
    const char *file = (const char *)0;
    unsigned key = 0;
    lvp.small_tile = COVER_REAL;
    lvp.cover_album = 0;
    if (px) {
        memcpy(lvp.small, px, AH_ART * AH_ART * 4);
        if (rec && !lvp_server(rec) && lvp_kind(rec) == LVN_MUSIC && !qp_stream())
            lvp.cover_album = lvp_track_album_key(rec, (char *)0);
        return;
    }
    if (*lvp.lent) {
        file = lvp.lent;
        if (rec && !lvp_server(rec) && lvp_kind(rec) == LVN_MUSIC && !qp_stream())
            key = lvp_track_album_key(rec, (char *)0);
    } else if (rec && !lvp_server(rec)) {
        key = lvp_track_album_key(rec, url);
        if (key && url[0]) file = url;
    }
    if (!file || !cc_decode(lvp.win, file, 1, AH_ART, 1, lvp.small)) {
        cc_decode(lvp.win, GRID_PLACEHOLDER, 0, AH_ART, 1, lvp.small);
        lvp.small_tile = cover_place_kind();
    } else if (lvp_kind(rec) == LVN_MUSIC && !qp_stream())
        lvp.cover_album = key;
}

static int lvp_relight_small(void) {
    if (!lvp.small || !cover_place_stale(lvp.small_tile)) return 0;
    cc_decode(lvp.win, GRID_PLACEHOLDER, 0, AH_ART, 1, lvp.small);
    lvp.small_tile = cover_place_kind();
    return 1;
}

/* The player. */
static int lvp_small(int status) { return lvp.shrink && (status == NP_PAUSED || status == NP_STOPPED); }
static int lvp_starting(void) { return !lvp.radio && tda_resolving(); }

/* Visual playing icon and cover-shrink state: holds full size through TIDAL URL resolution and a brief
 * LVP_STOP_MS window after a track switch, while lvp.m.stopped and A-B seek always use the real player status. */
static void lvp_play_state(int st, int wait, int may_arm, unsigned now, int *playing, int *small) {
    if (wait || lvp_starting() || st == MB_PLAYING) {
        lvp.stop_at = 0;
        *playing = 1, *small = 0;
    } else if (st == NP_PAUSED) {
        lvp.stop_at = 0;
        *playing = 0, *small = lvp.shrink;
    } else {
        if (may_arm && !lvp.stop_at) lvp.stop_at = now | 1;
        if (lvp.stop_at && (int)(now - lvp.stop_at) < LVP_STOP_MS)
            *playing = 1, *small = 0;
        else
            lvp.stop_at = 0, *playing = 0, *small = lvp_small(st);
    }
}

static int lvp_info(void *rec, int again) {
    return lvin_update(&lvp.m, np_pos_setting(), lvp.idx_codec, lvp.idx_val, rec, again);
}

static void lvp_look(void) {
    void *rec = cc_playing();
    unsigned now = time_now_ms(), key = rec ? lvp_key(rec) : 0;
    int st = mclGetPlayStatus(), wait, pos = 0, len = 0, what = 0, playing, small, mode = ps_playmode(), info = 0;
    if (now - lvp.note >= LVP_NOTE_MS) lvp.note = now, info = 1, recent_note(rec);
    wait = lvp.expect && key != lvp.expect && (!key || key == lvp.was) &&
           (int)(now - lvp.since) < IP_NP_PEND_MS; /* (start_player returns before it moves) */
    if (!wait && lvp.expect) lvp.expect = lvp.was = 0, lvp.since = now | 1; /* (stock begins on its cover now) */
    if (!wait && !rec) { /* the queue is over and gone */
        if (lvp_ab.state) lvp_ab_clear();
        if (lvp.idle) {
            if (lvp_relight_small()) lvn_changed(1);
            return;
        }
        lvn_close();
        return;
    }
    if (lvp.idle && rec) lvp.idle = 0, lvp.m.empty = 0;
    if (!wait && key != lvp.track)
        lvp_track(rec), what = info = 1;
    else if (!wait && !lvp.tags && lvp_meta_sync(rec))
        what = info = 1;
    if (!wait && lvp_server(rec)) {
        unsigned g = sba_gen() + tda_gen();
        if (g != lvp.fav_gen) {
            int fv = lvp_fav(rec);
            lvp.fav_gen = g;
            if (fv != lvp.m.fav) lvp.m.fav = fv, what = 1;
        }
    }
    if (!wait && lvp_ab_sync()) what = 1;
    lvp_play_state(st, wait, lvp.m.playing, now, &playing, &small);
    if (lvp.m.kind != LVN_MUSIC) {
        int sp = lvp_speed();
        if (sp != lvp.m.speed) lvp.m.speed = sp, what = 1;
    }
    if (playing != lvp.m.playing || small != lvp.m.shrunk || mode != lvp.m.mode) what = 1;
    lvp.m.playing = playing, lvp.m.shrunk = small, lvp.m.mode = mode, lvp.m.stopped = !wait && st == NP_STOPPED;
    if (!wait && get_playtimeandlength(&pos, &len) == 1 && len > 0)
        lvp.gap = 0;
    else if (!lvp.gap)
        lvp.gap = now | 1;
    pos = lvly_sought(pos);
    if (!lvp.gap || (int)(now - lvp.gap) >= LVP_GAP_MS) {
        pos = pos < 0 ? 0 : pos > len ? len : pos;
        if (!wait && lvp_ab.track == lvp.track && st == MB_PLAYING && lvp_ab_should_seek(pos, len, now)) {
            pos = lvp_ab.a;
            lvp_ab.seek_at = now | 1;
            lvly_seek(pos);
            seek_time(pos);
        }
        if (what || pos != lvp.m.pos || len != lvp.m.len) {
            lvp.m.pos = pos, lvp.m.len = len > 0 ? len : 0;
            lvn_changed(what);
        }
    } else if (what)
        lvn_changed(1);
    if (lvp_relight_small()) lvn_changed(1);
    if (!wait && !lvp_hold(rec)) lvp_cover(rec);
    if (!wait) lvp_hi_poll(rec);
    if (!wait && lvp_info(info ? rec : (void *)0, 0)) lvn_changed(0);
    if (!wait && lvp.m.kind == LVN_MUSIC && lvly_look(&lvp.m.ly, 0)) lvn_changed(1);
}

/* Radio Now Playing (patch/radio.c). */
static unsigned lvp_rd_tone(const unsigned *px, unsigned n) {
    unsigned long r = 0, g = 0, b = 0;
    unsigned i, k = 0;
    for (i = 0; i < n; ++i) {
        unsigned c = px[i], cr = c & 255, cg = c >> 8 & 255, cb = c >> 16 & 255,
                 hi = cr > cg ? (cr > cb ? cr : cb) : (cg > cb ? cg : cb),
                 lo = cr < cg ? (cr < cb ? cr : cb) : (cg < cb ? cg : cb);
        if ((c >> 24) < 128 || lo > 232 || hi < 24) continue;
        r += cr, g += cg, b += cb, ++k;
    }
    if (k < n / 50 || !k) return NP_NEUTRAL;
    return m1_tone((unsigned)(r / k), (unsigned)(g / k), (unsigned)(b / k));
}

static unsigned *lvp_rd_buf(void) {
    int k = lvp.art[0] && lvp.m.cover == lvp.art[0];
    if (!lvp.art[k]) lvp.art[k] = calloc(NP_ART_TALL * NP_ART_TALL, 4);
    return lvp.art[k];
}

static void lvp_rd_glyph(unsigned *to, int side) {
    int gs = side * 96 / NP_ART, o = (side - gs) / 2, i, x, y;
    unsigned *gl;
    for (i = 0; i < side * side; ++i) to[i] = 0xff000000u | LVP_RD_CARD;
    gl = calloc((unsigned)(gs * gs), 4);
    if (gl && cc_decode(lvp.win, "pod_ic_rd_art", 1, (unsigned)gs, 1, gl)) {
        for (y = 0; y < gs; ++y)
            for (x = 0; x < gs; ++x) {
                unsigned c = gl[y * gs + x], m = c & 255, ch = 0, cov;
                int sh;
                if ((c >> 8 & 255) > m) m = c >> 8 & 255;
                if ((c >> 16 & 255) > m) m = c >> 16 & 255;
                if (!m) continue;
                cov = m * 255 / LVP_RD_INK;
                if (cov > 255) cov = 255;
                for (sh = 0; sh < 24; sh += 8)
                    ch |= (((c >> sh & 255) + (LVP_RD_CARD >> sh & 255) * (255 - cov) / 255) & 255) << sh;
                to[(y + o) * side + x + o] = 0xff000000u | ch;
            }
    }
    free(gl);
    lvp_colour(NP_NEUTRAL);
}

static int lvp_rd_logo_card(unsigned *to, int side, const char *path) {
    int gs = side * LVP_RD_LOGO / NP_ART, o = (side - gs) / 2, i, y;
    unsigned *lg = calloc((unsigned)(gs * gs), 4);
    char url[80];
    snprintf(url, sizeof url, "file://%s", path);
    if (!lg || !cc_decode(lvp.win, url, 1, (unsigned)gs, 4, lg)) {
        free(lg);
        return 0;
    }
    for (i = 0; i < side * side; ++i) to[i] = 0xffffffffu;
    for (y = 0; y < gs; ++y) memcpy(to + (y + o) * side + o, lg + y * gs, (unsigned)gs * 4);
    lvp_colour(lvp_rd_tone(lg, (unsigned)(gs * gs)));
    free(lg);
    return 1;
}

static void lvp_rd_line(char *out, unsigned n, const rd_list_t *l, int at) {
    int st = rd_state();
    out[0] = 0;
    if (st == RD_ERROR)
        snprintf(out, n, rd_error()[0] ? "%s: %s" : "%s", TR("Can't play"), rd_error());
    else if (st == RD_CONNECTING)
        snprintf(out, n, "%s", TR("Connecting…"));
    else if (st == RD_PAUSED)
        snprintf(out, n, "%s", TR("Paused"));
    else if (st != RD_PLAYING)
        snprintf(out, n, "%s", TR("Stopped"));
    else if (rd_meta_sub()[0])
        snprintf(out, n, "%s", rd_meta_sub());
    else if (l->n && at < l->n)
        rd_caption(rd_info(l, at), out, n);
}

static void lvp_radio_look(int init) {
    const rd_list_t *l = rd_list();
    int at = rd_at(), running = rd_running() && rd_state() != RD_PAUSED, small = lvp.shrink && !running, what = 0;
    const char *station = l->n && at < l->n ? rd_name(l, at) : "";
    const char *url = l->n && at < l->n ? rd_url(l, at) : "";
    unsigned url_h = url[0] ? pc_hash(url) : 0;
    const char *head = rd_meta_head(station[0] ? station : TR("Radio")), *live = running ? TR("LIVE") : (const char *)0;
    char line[200], fav[RD_FAV_MAX + 1], path[48];
    unsigned *to;
    int switched;
    if (!init && !rd_running() && !rd_owns_bar()) {
        lvn_close();
        return;
    }
    lvp_rd_line(line, sizeof line, l, at);
    if (init || strcmp(lvp.title, head)) snprintf(lvp.title, sizeof lvp.title, "%s", head), what = 1;
    if (init || strcmp(lvp.artist, line)) snprintf(lvp.artist, sizeof lvp.artist, "%s", line), what = 1;
    if (init || running != lvp.m.playing || small != lvp.m.shrunk || live != lvp.m.live)
        lvp.m.playing = running, lvp.m.shrunk = small, lvp.m.live = live, what = 1;
    fav[0] = 0;
    if (l->n && at < l->n) rd_favicon(rd_info(l, at), fav, sizeof fav);
    switched = init || at != lvp.rd_at || url_h != lvp.rd_url_h || strcmp(fav, lvp.rd_fav);
    if (switched) {
        lvp.rd_at = at, lvp.rd_url_h = url_h;
        snprintf(lvp.rd_fav, sizeof lvp.rd_fav, "%s", fav);
        lvp.rd_logo_ok = lvp.rd_logo_bad = 0;
    }
    if (fav[0] && !lvp.rd_logo_ok && !lvp.rd_logo_bad) {
        int st = rd_logo_file(rd_logo_hash(fav), path, sizeof path);
        if (st == 1 && pc_cover_ok(path)) {
            if ((to = lvp_rd_buf()) != (unsigned *)0 && lvp_rd_logo_card(to, lvp.m.art, path))
                lvp.rd_logo_ok = 1, lvp.m.cover = to, what = 1;
            else
                lvp.rd_logo_bad = 1;
        } else if (st == 0) {
            if (!rd_logo_running()) rd_logo_start(fav);
        } else
            lvp.rd_logo_bad = 1;
    }
    if (switched && !lvp.rd_logo_ok && (to = lvp_rd_buf()) != (unsigned *)0)
        lvp_rd_glyph(to, lvp.m.art), lvp.m.cover = to, what = 1;
    if (!init && what) lvn_changed(1);
}

/* The queue is made: the player gets it, and until it reports the track the page shows the record itself. */
static void lvp_started(void *queue, int idx, int cls) {
    void *old = cc_playing(), *rec = deque_at(queue, (unsigned)idx);
    lvp.was = old ? lvp_key(old) : 0;
    start_player(queue, idx, cls, PLAY_MODE);
    *(unsigned char *)FORCE_REFRESH = 1;
    if (!lvp.track) lvp_first(rec); /* (a shuffle) */
    if (lvp_key(rec) != lvp.track) lvp_track(rec);
    lvp.expect = lvp.track, lvp.since = time_now_ms() | 1, lvp.saw = 0, lvp.stop_at = 0;
    lvp.idle = 0, lvp.m.empty = 0, lvp.m.playing = 1, lvp.m.shrunk = 0, lvp.m.stopped = 0;
    lvp.m.pos = lvp.m.len = 0;
}

static int lvp_go(lvp_start_t start, int at, int how) {
    unsigned t = lvh_us();
    if (start(at, how, lvp_started)) return 0; /* (it has said why) */
    t = lvh_us() - t;
    ++lvp.starts, lvp.start_sum += t;
    if (t > lvp.start_max) lvp.start_max = t;
    return 1;
}

/* Opening, a tick, closing. */
void lvp_drop(void) {
    if (!lvp.on) return;
    lvp_hi_drop();
    lvn_idle_set(LVN_IDLE_OFF);
    lvh_bar_over(0, 0);
    m1_bar_over(lvp.win, (m1_bar_paint_t)0);
    if (lvp.strip) bitmap_destroy(lvp.strip);
    free(lvp.small);
    free(lvp.art[0]);
    free(lvp.art[1]);
    free(lvp.fit);
    free(lvp.last_fit);
    free(lvp.notes);
    lvly_drop();
    lvin_drop();
    lvk_drop();
    memset(&lvp, 0, (unsigned)((char *)&lvp.shows - (char *)&lvp)); /* (the log's numbers stay) */
}

/* With the status bar, or on the whole screen: its place, and the cover's size with it. */
static void lvp_shape(void) {
    int side = lvp.m.art, bare = !np_bar_setting();
    if (bare && !lvp.strip) lvp.strip = bitmap_create_ex(LVU_W, LVU_OVER, LVU_W * 4, BITMAP_RGBA8888);
    lvp.m.over = bare && lvp.strip ? (unsigned *)bitmap_lock_buffer_for_write(lvp.strip) : (unsigned *)0;
    if (lvp.m.over) bitmap_unlock_buffer(lvp.strip); /* (a heap block: the same address at every lock) */
    lvp.m.art = lvp.m.over ? NP_ART_TALL : NP_ART;
    if (lvp.m.art != side)
        lvp.m.cover = (const unsigned *)0, lvp.sig = 0, lvp.preview_track = 0, lvp.preview_tried = 0,
        lvp.cover_album = 0, lvp.track_album_for = 0;
}

static struct {
    int on, x, y, side;
} lvp_mf __attribute__((section(".scratch")));

void lvp_morph_from(int x, int y, int side) {
    lvp_mf.on = side > 0;
    lvp_mf.x = x, lvp_mf.y = y, lvp_mf.side = side;
}

void lvp_morph_clear(void) { lvp_mf.on = 0; }

static void lvp_show(void) {
    if (lvp_mf.on) {
        lvn_morph_from(lvp_mf.x, lvp_mf.y, lvp_mf.side);
        lvp_mf.on = 0;
    }
    if (lvt_on())
        lvd_player(&lvp.m);
    else
        lvu_player(lvp.item, &lvp.m);
}

static struct {
    int opening, starting, radio;
} lvp_solo __attribute__((section(".scratch")));

/* start: a tap to play, NULL with what plays already. 0: the page cannot open; -1: nothing started. */
static int lvp_open_state(void *win, void *rec, int item, lvp_start_t start, int at, int how, int show) {
    if (lvp.on || (!lvp_solo.opening && navigator_window_is_exist("playing_page")))
        return 0; /* (that page closes first, or it is that page's) */
    lvp.small = calloc(AH_ART * AH_ART, 4);
    if (!lvp.small) return 0;
    lvp.win = win, lvp.on = 1, lvp.item = item;
    lvp.opened = time_now_ms();
    lvp.tipw = set_read(NPTIP_FILE, '0') == '0';
    lvp_colour(NP_NEUTRAL);
    lvp.m.title = lvp.title, lvp.m.artist = lvp.artist;
    lvp.m.idx_codec = lvp.idx_codec, lvp.m.idx_val = lvp.idx_val;
    lvp.m.small = lvp.small, lvp.m.side = AH_ART;
    lvp.m.home = 1, lvp.m.fav = -1, lvp.m.playing = 1, lvp.m.mode = ps_playmode();
    lvp.shrink = np_shrink_setting();
    lvp_shape();
    lvly_open(&lvp.m.ly);
    if (rec) {
        lvp_first(rec);
        lvp_track(rec);
        if (!start) { /* (it plays already: mostly its cover is there) */
            lvp_cover(rec);
            lvp_info(rec, 1);
        }
    } else if (!start) {
        lvp.idle = 1;
        lvp.m.empty = 1;
        lvp_first((void *)0);
        snprintf(lvp.title, sizeof lvp.title, "%s", TR("Not Playing"));
        lvp.artist[0] = 0;
        lvp.m.home = 0, lvp.m.playing = 0, lvp.m.shrunk = lvp.shrink, lvp.m.stopped = 1;
        lvp.m.pos = lvp.m.len = 0;
    }
    if (start && !lvp_go(start, at, how)) {
        lvp_drop();
        return -1;
    }
    ++lvp.shows;
    lvp.next = lvp.note = lvp.idle_at = time_now_ms();
    if (show) {
        lvp_show();
        lvp.touched = lvn_touched();
    }
    return 1;
}

static int lvp_open(void *win, void *rec, int item, lvp_start_t start, int at, int how) {
    return lvp_open_state(win, rec, item, start, at, how, 1);
}

void *lvp_data(unsigned *size) {
    *size = sizeof lvp;
    return &lvp;
}

void lvp_sleep(int overlay) {
    (void)overlay;
    if (!lvp.on) return;
    if (!lvn_open()) { /* (it was closing) */
        lvp_drop();
        return;
    }
    lvp_hi_stop_run();
    lvn_idle_set(LVN_IDLE_OFF);
    lvp.wake_side = lvn_side();
    lvp.wake_full = lvn_full();
    lvp.wake_qoff = lvk_on() ? lyq_off() : -1;
    lvp.wake_queue = lvp.wake_qoff >= 0;
    lvk_drop();
    lvp.wake_strip = lvp.shown;
    m1_bar_over(lvp.win, (m1_bar_paint_t)0);
    lvp.shown = 0;
}

void lvp_wake(void) {
    if (!lvp.on) return;
    lvp_mf.on = 0;
    if (lvp.light != pal_light()) lvp_colour(lvp.tone);
    lvp_relight_small();
    lvp_ab_sync();
    lvp_show();
    lvn_stand();
    if (lvp.wake_side || lvp.wake_full) lvn_restore(lvp.wake_side, lvp.wake_full);
    if (lvp.wake_queue && !lvk_open(lvp.win)) lyq_stand(lvp.wake_qoff);
    lvp.wake_side = lvp.wake_full = lvp.wake_queue = lvp.wake_strip = 0;
    lvp.wake_qoff = -1;
    lvp.idle_at = time_now_ms();
    lvp.touched = lvn_touched();
}

int lvp_play(void *win, void *rec, int item, lvp_start_t start, int at, int how) {
    int r = lvp_open(win, rec, item, start, at, how);
    if (r > 0 && !lvt_on()) lvp.m.home = item >= 0;
    lvp.lent[0] = 0;
    return r != 0;
}

static int lvp_radio_open_state(void *win, int item) {
    if (lvp.on || (!lvp_solo.opening && navigator_window_is_exist("playing_page")) || !rd_list()->n) return 0;
    if (lvp_ab.state) lvp_ab_clear();
    lvp.win = win, lvp.on = 1, lvp.radio = 1, lvp.item = item;
    lvp_colour(NP_NEUTRAL);
    lvp.m.title = lvp.title, lvp.m.artist = lvp.artist;
    lvp.m.kind = LVN_RADIO, lvp.m.fav = -1, lvp.m.home = item >= 0;
    lvp.shrink = np_shrink_setting();
    lvp_shape();
    lvp_radio_look(1);
    ++lvp.shows;
    lvp.next = lvp.note = lvp.idle_at = time_now_ms();
    return 1;
}

int lvp_radio(void *win, int item) {
    if (!lvp_radio_open_state(win, item)) return 0;
    lvp_show();
    lvn_settle();
    lvp.touched = lvn_touched();
    return 1;
}

int lvp_has_now(void) {
    void *q = *(void **)PLAY_QUEUE;
    return (q && deque_size(q) > 0) || rd_running() || mb_radio_active();
}

int lvp_now(void *win, int item) {
    void *rec = cc_playing();
    int st;
    if (rd_running() || mb_radio_active()) return lvp_radio(win, item);
    if (!rec) {
        if (!lvp_open(win, (void *)0, -1, (lvp_start_t)0, 0, 0)) return 0;
        lvn_settle();
        return 1;
    }
    st = mclGetPlayStatus();
    if (!lvp_open(win, rec, item, (lvp_start_t)0, 0, 0)) return 0;
    if (!lvt_on()) lvp.m.home = item >= 0;
    {
        int res = lvp_starting();
        lvp.stop_at = 0;
        lvp.m.playing = res || st == MB_PLAYING, lvp.m.shrunk = !res && lvp_small(st), lvp.m.stopped = st == NP_STOPPED;
    }
    if (get_playtimeandlength(&lvp.m.pos, &lvp.m.len) != 1) lvp.m.pos = lvp.m.len = 0;
    lvn_settle();
    return 1;
}

static void lvp_strip_paint(void *canvas, int w, int h) {
    int r[4] = {0, 0, w, h < LVU_OVER ? h : LVU_OVER};
    if (lvp.strip) canvas_draw_image(canvas, lvp.strip, r, r);
}

int lvp_over(void) { return lvp.on && lvp.m.over; }

/* The rows LVGL drew above the page, on the status bar, as open as the page is. */
static void lvp_strip(void) {
    unsigned *px = lvp.m.over, a = (unsigned)lvn_over_opa(), sum = a, i;
    if (!px || !a) {
        if (lvp.shown) m1_bar_over(lvp.win, (m1_bar_paint_t)0);
        lvp.shown = 0;
        return;
    }
    if (!lvn_over_new() && lvp.shown) return;
    for (i = 0; i < LVU_W * LVU_OVER; ++i) sum = sum * 31 + (px[i] = (px[i] & 0xffffff) | a << 24);
    if (lvp.shown && sum == lvp.sum) return;
    lvp.shown = 1, lvp.sum = sum;
    m1_bar_over(lvp.win, lvp_strip_paint);
}

/* The status bar goes from the colour of the page below to this one's (and Queue's subtle blurred wash). */
static void lvp_bar(void) {
    int ns = lvn_shown(), qs = lyq_shown();
    if (!ns && !qs) {
        lvh_bar_over(0, 0);
        lvp_strip();
        return;
    }
    {
        unsigned a = lvt_top(), base = a ? a : lvh_bar_base();
        unsigned over = lvh_mix(base, lvn_top(), (unsigned)ns);
        unsigned q = lvh_mix(lvn_top(), pal_light() ? 0xFFFFFFu : 0x000000u, pal_light() ? 44u : 56u);
        lvh_bar_over(lvh_mix(over, q, (unsigned)qs), 1);
    }
    lvp_strip();
}

void lvp_bar_sync(void) {
    if (lvp.on) lvp_bar();
}

void lvp_bar_rearm(void) {
    if (lvp.on && lvp.wake_strip && lvp.strip && lvp.m.over) {
        lvp.shown = 1;
        m1_bar_over(lvp.win, lvp_strip_paint);
    }
}

const unsigned *lvp_under_strip(void) { return lvp.on && lvp.wake_strip ? lvp.m.over : (const unsigned *)0; }

void *lvp_under_strip_bmp(void) { return lvp.on && lvp.wake_strip ? lvp.strip : (void *)0; }

/* Idle Display (Settings > Now Playing > Idle Display): native fullscreen Album Cover / Idle Lyrics,
 * or Cassette / Vinyl / VU Meter after LVP_IDLE_MS of uninterrupted playback. */
static void lvp_idle(unsigned now) {
    unsigned t = lvn_touched();
    int ch;
    if (t != lvp.touched) lvp.touched = t, lvp.idle_at = now;
    if (lvn_idle_mode() != LVN_IDLE_OFF || lvn_full()) {
        idle_keep_awake();
        lvp.idle_at = now;
        return;
    }
    if (!lvp.on || !lvn_up() || lvp.radio || !m1_screen_lit() || mclGetPlayStatus() != MB_PLAYING || lvm_up() ||
        lyq_shown()) {
        lvp.idle_at = now;
        return;
    }
    if ((unsigned)(now - lvp.idle_at) < LVP_IDLE_MS) return;
    ch = idle_choice();
    if (ch == 1)
        lvn_idle_set(LVN_IDLE_COVER);
    else if (ch == 2) {
        lvp.idle_at = now;
        tape_open_idle();
    } else if (ch == 3) {
        lvp.idle_at = now;
        vinyl_open_idle();
    } else if (ch == 4) {
        if (lvp.m.kind == LVN_MUSIC && !lvp.m.ly.ready) lvly_look(&lvp.m.ly, 0);
        lvn_idle_set(lvp.m.kind == LVN_MUSIC && lvp.m.ly.count > 0 ? LVN_IDLE_LYRICS : LVN_IDLE_COVER);
    } else if (ch == 5) {
        lvp.idle_at = now;
        vupage_open_idle();
    }
    if (lvn_idle_mode() == LVN_IDLE_COVER) {
        void *rec = cc_playing();
        if (rec && !lvp.expect && lvp_key(rec) == lvp.track) {
            if (lvp.need_fit) lvp_cover(rec);
            lvp_hi_poll(rec);
        }
    }
}

static void lvp_tip_poll(unsigned now) {
    if (!lvp.tipw || lvp.radio || !m1_screen_lit() || !lvn_open() || lvn_moving() || lvm_up() || lyq_shown() ||
        lvn_side() != 0 || (unsigned)(now - lvp.opened) < 500u)
        return;
    lvp.tipw = 0;
    if (home_set_digit(NPTIP_FILE, 1, 1) < 0) return;
    lvh_toast(TR("Tap the bar to go back"), 3000);
}

int lvp_work(void) {
    unsigned now = time_now_ms();
    if (!lvn_up()) {
        lvp_drop();
        return 1;
    }
    lvp_bar();
    if (lvn_holding()) {
        if (!lvp.radio && lvn_shown() == LVU_SHOWN && !lyq_shown() && (int)(lvp.soon - now) > 0) {
            void *rec = cc_playing();
            unsigned key = rec ? lvp_key(rec) : 0;
            int wait =
                lvp.expect && key != lvp.expect && (!key || key == lvp.was) && (int)(now - lvp.since) < IP_NP_PEND_MS;
            if (!wait && key && key != lvp.track) {
                if (lvp.expect) lvp.expect = lvp.was = 0;
                lvp_track(rec);
                lvp.m.pos = lvp.m.len = 0;
                lvn_changed(1);
            }
        }
        lvp.rest = 0;
        return 0;
    }
    /* lvn_holding includes the cover turn: its outgoing picture is now off screen. */
    if (lvp.last_fit) free(lvp.last_fit), lvp.last_fit = (unsigned *)0;
    if (!lvp.rest) { /* the last frame gets to the screen before anything that takes long */
        lvp.rest = 1;
        return 1;
    }
    if (lvk_work()) return 1;
    if ((int)(now - lvp.next) < 0) return 0;
    lvp.next =
        now + ((int)(lvp.soon - now) > 0 || lvp.hi_st == LVP_HI_RUN ||
                       (lvp.preview_track && lvp.preview_track == lvp.track && (int)(now - lvp.since) < LVP_NONE_MS)
                   ? LVP_SOON_MS
                   : LVP_LOOK_MS);
    if (lvp.radio)
        lvp_radio_look(0);
    else {
        lvp_look();
        lvp_tip_poll(now);
        lvp_idle(now);
    }
    return 0;
}

/* The screen is off: A-B Repeat keeps looping and the listen goes on being noted, as the stock-drawn page does. */
void lvp_dark(void) {
    unsigned now = time_now_ms();
    if (lvp.on) lvp.idle_at = now;
    if (lvp_ab.state == 2) lvp_ab_check();
    if (!lvp.on || lvp.radio || now - lvp.note < POD_DARK_MS) return;
    lvp.note = now;
    recent_note(cc_playing());
}

int lvp_front(void) {
    void *rec;
    if (!lvp.on) return 0;
    lvp.shown = 0; /* (the window in front took it off) */
    lvp.cover_src = -1; /* re-verify once on return (e.g. after Cover & Lyrics) */
    lvp.track_album_for = 0;
    if (lvp.hi_st != LVP_HI_RUN) lvp_hi_stop_run(); /* (a job goes on with the screen off, and may be done by now) */
    lvp.shrink = np_shrink_setting();
    lvp_shape();
    lvp.next = lvp.idle_at = time_now_ms();
    lvp.touched = lvn_touched();
    if (lvp.radio) {
        lvp_radio_look(0);
        lvn_changed(1);
        lvn_snap();
        return 1;
    }
    rec = cc_playing();
    if (rec) {
        int st = mclGetPlayStatus(), pos = 0, len = 0;
        unsigned key = lvp_key(rec);
        if (lvp.expect && (key == lvp.expect || key != lvp.was)) /* the player has moved since (lvp_look) */
            lvp.expect = lvp.was = 0, lvp.since = time_now_ms() | 1;
        lvp.m.fav = lvp_fav(rec);
        lvp.fav_gen = sba_gen() + tda_gen();
        lvp.m.speed = lvp_speed();
        lvp.m.mode = ps_playmode();
        lvp_play_state(st, lvp.expect != 0, 0, lvp.next, &lvp.m.playing, &lvp.m.shrunk);
        lvp.m.stopped = !lvp.expect && st == NP_STOPPED;
        if (!lvp.expect && get_playtimeandlength(&pos, &len) == 1 && len > 0) {
            pos = lvly_sought(pos);
            lvp.m.pos = pos < 0 ? 0 : pos > len ? len : pos;
            lvp.m.len = len;
            lvp.gap = 0;
        }
        if (!lvp.expect &&
            lvp_key(rec) != lvp.track) { /* another track since: the first frame has it, and stock its cover */
            lvp_track(rec), lvp.saw = 1;
            if (!lvp_cover(rec)) {
                lvp_hi_drop();
                lvp.lent[0] = 0;
                lvp_first(rec);
                lvp.m.cover = (const unsigned *)0;
                lvp.sig = 0, lvp.fkey = 0, lvp.small_cover = 0;
                lvp.preview_track = 0;
                lvp.snap_cover = 1;
            }
        } else if (!lvp.expect && !lvp.tags)
            lvp_meta_sync(rec);
        /* Put away between the new title and its cover: the last track's is still there, or a tile. */
        if (!lvp.expect && lvp.m.cover && (lvp.cover_of != lvp.track || lvp.tile != COVER_REAL) && np_cover_ready(rec))
            lvp.saw = 1, lvp_cover(rec);
        /* A parked page can come back again after its temporary frame, without an intervening lvp_work. */
        if (!lvp.expect && ((!lvp.m.cover && (!lvp.snap_cover || np_cover_parsed(cc_str(rec, REC_PATH)))) ||
                            (cover_place_stale(lvp.tile) && !lvp.snap_cover)))
            lvp_cover(rec);
        if (!lvp.expect) lvp_info(rec, 1);
        if (!lvp.expect && lvp.m.kind == LVN_MUSIC)
            lvly_look(&lvp.m.ly, 1); /* (Find Lyrics saved some, or the text size changed) */
    }
    lvk_front();
    lvn_changed(1);
    lvn_settle();
    lvn_snap(); /* (what changed out of sight does not move) */
    return 1;
}

int lvp_log(char *line, unsigned size) {
    int n = snprintf(line, size,
                     "Now Playing opened %u times; the player started %u: avg %u us, max %u us; covers %u: avg %u us, "
                     "max %u us\n",
                     lvp.shows, lvp.starts, lvp.starts ? lvp.start_sum / lvp.starts : 0, lvp.start_max, lvp.decodes,
                     lvp.decodes ? lvp.decode_sum / lvp.decodes : 0, lvp.decode_max);
    memset(&lvp.shows, 0, (unsigned)((char *)(&lvp + 1) - (char *)&lvp.shows));
    return n;
}

/* What a tap does. */
/* Like stock manage_myfav (0x4f0030): fill empty title/album/artist/genre from PLAYSONG_ID3INFO before addMyFav. */
void lvp_fav_add(void *rec) {
    const char *id3 = lvp_id3_for(rec);
    if (id3) {
        static const unsigned short map[4][2] = {{REC_TITLE, LVP_ID3_TITLE},
                                                 {REC_ALBUM, LVP_ID3_ALBUM},
                                                 {REC_ARTIST, LVP_ID3_ARTIST},
                                                 {LVP_REC_GENRE, LVP_ID3_GENRE}};
        unsigned char copy[REC_SIZE];
        int i;
        memcpy(copy, rec, REC_SIZE);
        for (i = 0; i < 4; ++i) {
            const char *cur = *(const char *const *)(copy + map[i][0]);
            if ((!cur || !cur[0]) && id3[map[i][1]]) *(const char **)(copy + map[i][0]) = id3 + map[i][1];
        }
        addMyFav(copy);
        return;
    }
    addMyFav(rec);
}

static void lvp_star(void *rec) {
    const lib_src_t *src = ls_rec_source(rec);
    if (src) {
        int was = lvp_fav(rec);
        if (was < 0) return;
        ls_favorite(src, rec, was);
    } else { /* stock's manage_myfav */
        if (checkFavExist(rec))
            deleteMusicFromFav(rec);
        else
            lvp_fav_add(rec);
        fs_dirty();
    }
    lvp.m.fav = lvp_fav(rec);
    lvp.fav_gen = sba_gen() + tda_gen();
    lvn_changed(1);
}

static const char *const lvp_spd_name[PC_SPEEDS] = {"1\xc3\x97", "1.25\xc3\x97", "1.5\xc3\x97", "2\xc3\x97"};

static void lvp_ab_label(void) {
    if (lvp.m.ab_state == 1)
        snprintf(lvp.ab_val, sizeof lvp.ab_val, "A %d:%02d", lvp.m.ab_a / 60, lvp.m.ab_a % 60);
    else if (lvp.m.ab_state == 2)
        snprintf(lvp.ab_val, sizeof lvp.ab_val, "%d:%02d\xe2\x80\x93%d:%02d", lvp.m.ab_a / 60, lvp.m.ab_a % 60,
                 lvp.m.ab_b / 60, lvp.m.ab_b % 60);
    else
        snprintf(lvp.ab_val, sizeof lvp.ab_val, "%s", TR("Off"));
}

static int lvp_speed_blocked(void) {
    int in[PLAYINFO_SIZE / 4];
    char *fmt = (char *)in + PLAYINFO_FMT;
    memset(in, 0, sizeof in);
    mclGetInfo(in);
    fmt[PLAYINFO_BITS - PLAYINFO_FMT - 1] = 0;
    if (in[PLAYINFO_RATE / 4] > 48000) return 1;
    if ((fmt[0] == 'D' || fmt[0] == 'd') && (fmt[1] == 'S' || fmt[1] == 's') && (fmt[2] == 'D' || fmt[2] == 'd'))
        return 1;
    return 0;
}

static int lvp_set_speed(int mode) {
    int st;
    if (mode < 0 || mode >= PC_SPEEDS) return 0;
    if (mode != 0 && lvp_speed_blocked()) {
        pod_toast(TR("player_msgmul"));
        return 0;
    }
    if (lvp.m.kind != LVN_MUSIC) return np_speed_set(mode);
    if (mode == lvp_speed()) return 1;
    *(volatile int *)PLAYSPEED_MODE = mode;
    mclSetPlaySpeed(mode);
    write_int_config(mode, "PLAYSET", "PLAYSPEED");
    st = mclGetPlayStatus();
    if (st == MB_PLAYING || st == NP_PAUSED) {
        save_stop_player();
        save_start_player(mclGetSavePlayStatus() == NP_PAUSED);
    }
    return 1;
}

static void lvp_delete_song(void *rec) {
    struct {
        int kind, ms;
        char text[0x400];
    } info;
    char path[LVP_DEL_PATH];
    const char *text;
    void *cur;
    unsigned i;
    int id, cue, ans;
    if (!rec || lvp_stream() || lvp_kind(rec) != LVN_MUSIC || (lvp.sheet_track && lvp_key(rec) != lvp.sheet_track)) {
        pod_toast(TR("msg_delsongfailed"));
        return;
    }
    id = *(int *)((char *)rec + REC_ID);
    cue = *(int *)((char *)rec + REC_CUE_START);
    text = cc_str(rec, REC_PATH);
    for (i = 0; text[i] && i < sizeof path - 1; ++i) path[i] = text[i];
    path[i] = 0;
    if (text[i]) {
        pod_toast(TR("msg_delsongfailed"));
        return;
    }
    memset(&info, 0, sizeof info);
    info.kind = 3;
    text = TR("msg_delsong");
    for (i = 0; text[i] && i < 0x200 - 1; ++i) info.text[i] = text[i];
    ans = pod_confirm_dialog(&info);
    if (ans != CONFIRM_YES && ans != LVP_DEL_FILE) return;
    cur = cc_playing();
    if (!cur || lvp_kind(cur) != LVN_MUSIC || *(int *)((char *)cur + REC_ID) != id ||
        *(int *)((char *)cur + REC_CUE_START) != cue || strcmp(cc_str(cur, REC_PATH), path) || lvp_stream()) {
        pod_toast(TR("msg_delsongfailed"));
        return;
    }
    delete_playqueue_file(ans == LVP_DEL_FILE);
    pod_toast(TR("msg_delsongsuccess"));
    *(unsigned char *)FORCE_REFRESH = 1;
}

static void lvp_add_row(lvl_choice *dst, int *n, const char *label, const char *sub, const char *icon, int id, int hair,
                        int red, int flags) {
    lvl_choice *c = &dst[(*n)++];
    memset(c, 0, sizeof *c);
    c->label = label, c->sub = sub, c->icon = icon, c->id = (short)id;
    c->hair = (unsigned char)hair, c->red = (unsigned char)red, c->flags = (unsigned char)flags;
}

static void lvp_build_sheet(void *rec, int brief, lvl_choice *p0, int *n0, lvl_choice *p1, int *n1) {
    *n0 = *n1 = 0;
    lvp_ab_sync();
    lvp_ab_label();
    if (lvp.radio) {
        const rd_list_t *l = rd_list();
        int has = l->n ? rd_fav_has(rd_url(l, rd_at())) : 0;
        if (!l->n) return;
        lvp_add_row(p0, n0, TR(has ? "Remove from My Stations" : "Add to My Stations"), (const char *)0,
                    has ? "pod_ic_rd_remove" : "pod_ic_rd_add", MORE_RD_FAV, 0, 0, 0);
        lvp_add_row(p0, n0, TR("Station Info"), (const char *)0, "rm_ic_info", MORE_RD_INFO, 0, 0, 0);
        return;
    }
    if (lvp.m.kind == LVN_PODCAST || lvp.m.kind == LVN_BOOK) {
        if (lvp.m.kind == LVN_PODCAST)
            lvp_add_row(p0, n0, TR("Go to Podcasts"), (const char *)0, "pod_ic_podcasts", MORE_GOEP, 0, 0, 0);
        else if (!brief)
            lvp_add_row(p0, n0, TR("Display Mode"), (const char *)0, "pod_ic_mode", MORE_MODE, 0, 0, LVM_ROW_CHEV);
        if (!brief) {
            lvp_add_row(p0, n0, TR("Playback Speed"), lvp_spd_name[lvp_speed()], "pc_ic_speed", MORE_SPEED, 0, 0,
                        LVM_ROW_VAL | LVM_ROW_STAY);
            lvp_add_row(p0, n0, TR("player_abrepeat"), lvp.ab_val, "p_abrepeat", MORE_AB, 0, 0,
                        LVM_ROW_VAL | LVM_ROW_STAY);
            lvp_add_row(p0, n0, TR("powerm_sleep"), (const char *)0, "pod_ic_sleep", MORE_SLEEP, 0, 0, 0);
        }
        return;
    }
    /* Music: 2 swipeable pages on Now Playing, or a trimmed single page from Queue header */
    {
        int st = qp_stream(), sb_st = lvp_stream(), srv = rec && lvp_server(rec);
        int can_art = get_wifisignal() > 0 && !srv && !st;
        int no_file = st || sb_st;
        /* Page 1: everyday actions */
        if (!st) {
            lvp_add_row(p0, n0, TR("Go to Album"), (const char *)0, "player_albuminfo", MORE_ALBUM, 0, 0, 0);
            lvp_add_row(p0, n0, TR("Go to Artist"), (const char *)0, "player_songerinfo", MORE_ARTIST, 0, 0, 0);
            if (srv) {
                lvp_add_row(p0, n0, TR("Go to Track Radio"), (const char *)0, "pod_ic_sh_radio", MORE_RADIO, 1, 0, 0);
                lvp_add_row(p0, n0, TR("Add to Playlist"), (const char *)0, "rm_ic_add", MORE_ADD, 0, 0, 0);
            } else
                lvp_add_row(p0, n0, TR("Add to Playlist"), (const char *)0, "rm_ic_add", MORE_ADD, 1, sb_st ? 2 : 0, 0);
        }
        if (brief) return;
        lvp_add_row(p0, n0, TR("Display Mode"), (const char *)0, "pod_ic_mode", MORE_MODE, !st, 0, LVM_ROW_CHEV);
        lvp_add_row(p0, n0, TR("powerm_sleep"), (const char *)0, "pod_ic_sleep", MORE_SLEEP, 0, 0, 0);
        /* Page 2: playback tools & track management */
        lvp_add_row(p1, n1, TR("Playback Speed"), lvp_spd_name[lvp_speed()], "pc_ic_speed", MORE_SPEED, 0, 0,
                    LVM_ROW_VAL | LVM_ROW_STAY);
        lvp_add_row(p1, n1, TR("player_abrepeat"), lvp.ab_val, "p_abrepeat", MORE_AB, 0, 0, LVM_ROW_VAL | LVM_ROW_STAY);
        lvp_add_row(p1, n1, TR("Cover & Lyrics"), (const char *)0, "pod_ic_art", MORE_ART, 1, can_art ? 0 : 2, 0);
        lvp_add_row(p1, n1, TR("Get Info"), (const char *)0, "rm_ic_info", MORE_INFO, 0, no_file && !srv ? 2 : 0, 0);
        lvp_add_row(p1, n1, TR("Delete"), (const char *)0, "pod_ic_trash_red", MORE_DELETE, 1, no_file ? 2 : 1, 0);
    }
}

static void lvp_more_open(void *rec, int brief) {
    lvl_choice p0[LVL_CHOICES], p1[LVL_CHOICES];
    int n0, n1;
    lvp.sheet_track = rec ? lvp_key(rec) : 0;
    lvp_build_sheet(rec, brief, p0, &n0, p1, &n1);
    if (!n0) return;
    if (n1)
        lvm_sheet_pages(p0, n0, p1, n1, LVN_MORE_PICK);
    else
        lvm_sheet(p0, n0, LVN_MORE_PICK);
}

static void lvp_more(void *rec) { lvp_more_open(rec, 0); }

static void lvp_more_refresh(void *rec) {
    lvl_choice p0[LVL_CHOICES], p1[LVL_CHOICES];
    int n0, n1;
    lvp_build_sheet(rec, 0, p0, &n0, p1, &n1);
    if (n0) lvm_sheet_refresh(p0, n0, p1, n1);
}

static void lvp_open_modes(void) {
    lvl_choice c[6];
    int n = 0;
    lvp_add_row(c, &n, TR("Display Mode"), (const char *)0, "%ah_nav_back", MORE_BACK, 0, 0, 0);
    lvp_add_row(c, &n, TR("Cassette Mode"), (const char *)0, "pod_ic_tape", MODE_TAPE, 1, 0, 0);
    lvp_add_row(c, &n, TR("Vinyl Mode"), (const char *)0, "pod_ic_vinyl", MODE_VINYL, 0, 0, 0);
    lvp_add_row(c, &n, TR("VU Meter Mode"), (const char *)0, "pod_ic_vu", MODE_VU, 0, 0, 0);
    if (lvp.m.kind == LVN_MUSIC) {
        if (!lvp.m.ly.ready) lvly_look(&lvp.m.ly, 0);
        lvp_add_row(c, &n, TR("Lyrics Mode"), (const char *)0, "pod_ic_lyrics", MODE_LYRICS, 0,
                    lvp.m.ly.count > 0 ? 0 : 2, 0);
    }
    lvm_sheet(c, n, LVN_MORE_PICK);
}

static void lvp_more_act(int act) {
    void *rec;
    if (!lvp.on) return;
    if (act == MORE_RD_FAV) {
        if (rd_list()->n) {
            int r = rd_fav_toggle(rd_list(), rd_at());
            pod_toast(TR(r < 0 ? "Could not save My Stations"
                         : r   ? "Added to My Stations"
                               : "Removed from My Stations"));
        }
        return;
    }
    if (act == MORE_RD_INFO) {
        sinfo_open();
        return;
    }
    rec = cc_playing();
    if (!rec) return;
    if (act == MORE_BACK)
        lvp_more(rec);
    else if (act == MORE_ALBUM && lvt_home(rec))
        lvn_close(); /* it is under this page */
    else if (act == MORE_ALBUM || act == MORE_ARTIST) {
        if (!pm_goto(act == MORE_ARTIST)) pod_toast(TR("Not found"));
    } else if (act == MORE_ADD) {
        if (rec && ls_rec_source(rec) == &lib_td) {
            td_track_t t;
            if (tds_track(rec, &t) && t.id[0]) lvtd_pl_pick(t.id, "");
            return;
        }
        if (ls_rec_source(rec) == &lib_nd) {
            ls_pl_pick(&lib_nd, sbs_queue_id(rec), "");
            return;
        }
        if (lvp_stream()) return;
        if (player_addplayList() < 0 || picker_open_rec(CLASS_ALL_SONGS, rec) < 0) pod_toast(TR("msg_addfailed"));
    } else if (act == MORE_RADIO) {
        td_track_t t;
        if (ls_rec_source(rec) == &lib_nd)
            sbs_open_radio(sbs_queue_id(rec), cc_str(rec, REC_TITLE));
        else if (tds_track(rec, &t) && t.id[0])
            tds_open_radio(0, t.id, t.title);
    } else if (act == MORE_INFO)
        songinfo_open(rec);
    else if (act == MORE_LYRICS)
        lvn_lyrics_open();
    else if (act == MORE_GOEP) {
        if (lvpods_up() == lvp.win)
            lvn_close();
        else
            podcasts_go();
    } else if (act == MORE_SPEED) {
        if (lvp_set_speed((lvp_speed() + 1) % PC_SPEEDS)) {
            lvp.m.speed = lvp_speed();
            lvn_changed(1);
            lvp_more_refresh(rec);
        }
    } else if (act == MORE_AB) {
        int pos = lvp.m.pos, len = lvp.m.len;
        lvp_ab_sync();
        if (lvp.m.ab_state == 0 && len > 0) {
            lvp_ab.track = lvp.track, lvp_ab.a = pos, lvp_ab.b = 0, lvp_ab.state = 1;
            if (lvp_ab.timer) timer_remove(lvp_ab.timer), lvp_ab.timer = 0;
            lvp_ab_sync();
        } else if (lvp.m.ab_state == 1 && len > 0 && pos > lvp.m.ab_a) {
            lvp_ab.track = lvp.track, lvp_ab.b = pos, lvp_ab.state = 2, lvp_ab.seek_at = time_now_ms() | 1;
            lvp_ab_sync();
            lvp.m.pos = lvp.m.ab_a;
            lvly_seek(lvp.m.ab_a);
            seek_time(lvp.m.ab_a);
            if (!lvp_ab.timer) lvp_ab.timer = timer_add(lvp_ab_tick, (void *)0, LVP_AB_MS);
        } else {
            lvp_ab_clear();
        }
        lvn_changed(0);
        lvp_more_refresh(rec);
    } else if (act == MORE_ART) {
        if (get_wifisignal() > 0 && !lvp_server(rec) && !qp_stream()) onlineart_open();
    } else if (act == MORE_DELETE) {
        lvp_delete_song(rec);
    } else if (act == MORE_MODE)
        lvp_open_modes();
    else if (act == MORE_SLEEP)
        pod_open_sleeptimer();
    else if (act == MODE_TAPE)
        tape_open();
    else if (act == MODE_VINYL)
        vinyl_open();
    else if (act == MODE_VU)
        vupage_open();
    else if (act == MODE_LYRICS) {
        if (lvp.m.ly.count > 0) lvn_idle_set(LVN_IDLE_LYRICS);
    }
}

static void lvp_radio_act(int what) {
    const rd_list_t *l = rd_list();
    if (what == LVN_PLAY) {
        if (rd_state() == RD_PAUSED)
            rd_resume();
        else if (rd_running())
            rd_stop();
        else if (l->n)
            rd_play(l, rd_at());
        lvp_radio_look(0);
    } else if (what == LVN_MORE)
        lvp_more((void *)0);
}

int lvp_act(int what, int arg) {
    unsigned ev[4] = {0, 0, time_now_ms(), 0}; /* a click event: next_quick_click reads its time */
    void *rec;
    if (what >= LYQ_ROW && what < LYQ_END) {
        if (lvp.on) {
            lvp.idle_at = lvp.next = lvp.soon = ev[2], lvp.soon += LVP_SOON_FOR;
            if (what == LYQ_FAV || what == LYQ_MORE) {
                rec = cc_playing();
                if (rec) {
                    if (what == LYQ_FAV) {
                        lvp_star(rec);
                        lvk_front();
                    } else
                        lvp_more_open(rec, 1);
                }
            } else
                lvk_act(what, arg);
        }
        return 1;
    }
    if (what < LVN_PLAY || what > LVN_MORE_PICK) return 0;
    if (!lvp.on) return 1;
    lvp.idle_at = ev[2], lvp.touched = lvn_touched();
    if (what == LVN_IDLE_EXIT) {
        lvn_idle_set(LVN_IDLE_OFF);
        return 1;
    }
    if (what == LVN_MORE_PICK) {
        lvp_more_act(arg);
        return 1;
    }
    if (lvp.radio) {
        lvp.next = ev[2], lvp.soon = ev[2] + LVP_SOON_FOR;
        lvp_radio_act(what);
        return 1;
    }
    rec = cc_playing();
    if (!rec) return 1;
    lvp.next = ev[2], lvp.soon = ev[2] + LVP_SOON_FOR;
    if (what == LVN_PLAY)
        playpause_quick_click();
    else if (what == LVN_NEXT || what == LVN_PREV) {
        if (lvp.m.kind != LVN_MUSIC) {
            int fwd = what == LVN_NEXT, pos = lvp.m.pos, len = lvp.m.len, to;
            if (np_spoken_seek(fwd) && len > 0) {
                to =
                    fwd ? (pos + 30 > len - 5 ? (len - 5 > pos ? len - 5 : pos) : pos + 30) : (pos > 15 ? pos - 15 : 0);
                lvp.m.pos = to, lvly_seek(to), lvn_changed(0);
            }
        } else if (what == LVN_NEXT) {
            if (lvp.m.playing) lvp.stop_at = ev[2] | 1;
            lvp.expect = lvp.was = 0, lvp.back = 0, next_quick_click(ev, 0);
        } else {
            if (lvp.m.playing) lvp.stop_at = ev[2] | 1;
            lvp.expect = lvp.was = 0, lvp.back = ev[2] | 1, prev_quick_click(ev, 0);
        }
    } else if (what == LVN_MODE) {
        if (lvp.m.kind != LVN_MUSIC) {
            if (np_speed_step()) lvp.m.speed = lvp_speed(), lvn_changed(1);
        } else {
            int next = (ps_playmode() + 1) & 3;
            ps_playmode_set(next);
            if (ps_playmode() == next) lvh_toast(TR(ps_value_key(PS_CTL_MODE)), 1000);
        }
    } else if (what == LVN_QUEUE) {
        if (lvk_open(lvp.win)) navigator_to("dialog/playqueue_dialog");
    } else if (what == LVN_FAV)
        lvp_star(rec);
    else if (what == LVN_MORE)
        lvp_more(rec);
    else if (what == LVN_FIND) {
        if (get_wifisignal() > 0 && onlineart_can()) onlineart_open_lyrics(); /* (as the stock-drawn page's link) */
    } else if (what == LVN_SEEK) {
        lvp.m.pos = arg;
        lvn_changed(0);
        lvly_seek(arg);
        seek_time(arg);
    }
    return 1;
}

/* Standalone LVGL Now Playing window (for stock pages such as Tidal and stock Now Playing buttons). */
static int lvp_solo_begin(void *win) {
    void *rec;
    int st;
    if (lvp_solo.radio) {
        if (!lvp_radio_open_state(win, -1)) return -1;
        lvn_give(&lvp.m);
        return 0;
    }
    rec = cc_playing();
    if (!rec) {
        if (!lvp_open_state(win, (void *)0, -1, (lvp_start_t)0, 0, 0, 0)) return -1;
    } else {
        st = mclGetPlayStatus();
        if (!lvp_open_state(win, rec, -1, (lvp_start_t)0, 0, 0, 0)) return -1;
        lvp.m.home = 0;
        if (lvp_solo.starting) {
            lvp.expect = lvp.track;
            lvp.m.playing = 1, lvp.m.shrunk = 0, lvp.m.stopped = 0;
            lvp.m.pos = lvp.m.len = 0;
        } else {
            int res = lvp_starting();
            lvp.stop_at = 0;
            lvp.m.playing = res || st == MB_PLAYING, lvp.m.shrunk = !res && lvp_small(st),
            lvp.m.stopped = st == NP_STOPPED;
            if (get_playtimeandlength(&lvp.m.pos, &lvp.m.len) != 1) lvp.m.pos = lvp.m.len = 0;
        }
    }
    lvn_give(&lvp.m);
    return 0;
}

static void lvp_solo_act(int what, int arg) { lvp_act(what, arg); }

static int lvp_solo_work(void) {
    if (!lvp.on || !lvn_open()) {
        lvp_drop();
        lvh_back();
        return 0;
    }
    return lvp_work();
}

static void lvp_solo_front(void) { lvp_front(); }
static void lvp_solo_leave(void) { lvp_drop(); }
static void lvp_solo_end(void) { lvp_drop(); }
static lvh_park_mode lvp_solo_park(void) { return LVH_PARK_INTERNAL; }
static void lvp_solo_wake(void) { lvn_give((const lvn_model *)0); }

static int lvp_solo_log(char *line, unsigned size, int part) {
    return part ? lvu_gestures(line, size, part - 1) : lvp_log(line, size);
}

static int lvp_solo_open(int starting, int radio) {
    static const lvh_page page = {
        .name = "LVGL Now Playing",
        .view = &lvn_view,
        .begin = lvp_solo_begin,
        .act = lvp_solo_act,
        .work = lvp_solo_work,
        .front = lvp_solo_front,
        .leave = lvp_solo_leave,
        .log = lvp_solo_log,
        .end = lvp_solo_end,
        .dark = lvp_dark,
        .park = lvp_solo_park,
        .wake = lvp_solo_wake,
        .player = 1,
    };
    int r;
    lvp_solo.opening = 1, lvp_solo.starting = starting != 0, lvp_solo.radio = radio != 0;
    r = lvh_open(&page);
    lvp_solo.opening = lvp_solo.starting = lvp_solo.radio = 0;
    return r;
}

int lvplay_open_page(int starting) { return lvp_solo_open(starting, 0); }
int lvplay_open_radio(void) { return lvp_solo_open(0, 1); }

int lvplay_open_queue(void) {
    int pt;
    if (!home_ready() || home_off() || rd_running() || !cc_playing()) return -1;
    pt = mclGetPlayType();
    if (pt == QP_STREAM_A || pt == QP_STREAM_B || pt == QP_STREAM_C || pt == QP_STREAM_D) return -1;
    if (lvp_solo_open(0, 0) != 0) return -1;
    if (lvk_open(lvp.win) != 0) {
        lvh_back();
        return -1;
    }
    return 0;
}
