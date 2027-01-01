/* M1+ Music Crossfade, demo's side (docs/modules/crossfade.md): persistent settings, smart cross-album decision,
 * runtime tmpfs record (/tmp/m1plus-xfade) and early gapless preload via Hook 36 (rd_auto_change).
 *
 * The user's settings live on flash (XFADE_SET_FILE: one character, 'a'..'l' on with 1..12 s, 'A'..'L' off with the
 * duration kept, missing off with 5 s; XFADE_AUTO_FILE: '0' Always, missing or '1' Keep Albums Gapless). The player never reads flash for crossfade: demo writes the
 * effective per-transition duration (0 when skipped for same-album, DSD, CUE, podcasts, audiobooks, short tracks or
 * off) to tmpfs XFADE_FILE right before triggering stock's gapless preload (0x5d2a9c).
 *
 * When the user has Gapless OFF but Crossfade ON, xfade_auto_change temporarily raises MCL_GAPLESS around the preload
 * call, restoring the user's Gapless byte immediately so the saved Gapless setting is never modified. A track that
 * ends with a preload open is always handed off through mclNextSong(1) (MCL_GAPLESS raised across mclAutoChange).
 */
#include "offsets.inc"
#include "stock.h"
#include "home.h"
#include "common.h"
#include "xfade.h"
#include "i18n.h"
#include "tdapi.h"
#include "sbcache.h"
#include "podcasts.h"

#define S(p, off) (*(const char **)((const char *)(p) + (off)))
#define XF_STOCK_LEFT_S 6 /* stock's own preload opens under this many seconds before the end (0x5d8aa8, 0x5d8ba8) */
#define XF_CHECK_MS \
    500 /* the preload window is looked at this far apart while a track plays (the idle pass runs far more often) */

static struct {
    unsigned char loaded, on, sec, smart;
    unsigned char forced_gapless; /* 1: a preload is open while stock's Gapless switch is off */
    int seq; /* monotonic sequence written into XFADE_FILE */
    int last_pos; /* last playing queue index we saw (resets forced_gapless on track change) */
    int last_rt; /* last runtime seconds written to XFADE_FILE (-1 = unknown) */
    int last_keep; /* and its keep flag */
    int check_pos; /* the queue index + 1 the preload window was last looked at for (0 none) ... */
    unsigned check_at; /* ... and when (time_now_ms) */
    int check_keep; /* what that look found the coming join to be (transition_music) */
    int spd_pos; /* the queue index + 1 block_speed_preload last looked at (0 none) ... */
    unsigned spd_at; /* ... when (time_now_ms) ... */
    int spd_diff; /* ... and whether the next track wanted a different playback speed */
} xf __attribute__((section(".scratch")));

static void xf_load(void) {
    int c;
    if (xf.loaded) return;
    c = set_read(XFADE_SET_FILE, 0);
    xf.on = c >= 'a' && c < 'a' + XFADE_MAX_SEC;
    xf.sec = c >= 'a' && c < 'a' + XFADE_MAX_SEC   ? (unsigned char)(c - 'a' + 1)
             : c >= 'A' && c < 'A' + XFADE_MAX_SEC ? (unsigned char)(c - 'A' + 1)
                                                   : XFADE_DEF_SEC;
    xf.smart = set_read(XFADE_AUTO_FILE, '1') != '0';
    xf.last_pos = -1;
    xf.last_rt = -1;
    xf.loaded = 1;
}

static int xf_save(int on, int sec) {
    char text[3] = {0, '\n', 0};
    text[0] = (char)((on ? 'a' : 'A') + sec - 1);
    return home_write_atomic(XFADE_SET_FILE, text);
}

static int xf_write_runtime(int seconds, int keep) {
    xfade_record r;
    int i, ok;
    memset(&r, 0, sizeof r);
    for (i = 0; i < 8; ++i) r.magic[i] = XFADE_MAGIC[i];
    r.seconds = seconds;
    r.seq = ++xf.seq;
    r.keep = keep;
    ok = m1_save(XFADE_FILE, 0644, &r, sizeof r);
    if (ok) xf.last_rt = seconds, xf.last_keep = keep;
    return ok;
}

int xfade_on(void) {
    xf_load();
    return xf.on;
}

int xfade_sec(void) {
    xf_load();
    return xf.sec;
}

int xfade_seconds(void) { return xfade_on() ? xf.sec : 0; }

int xfade_on_toggle(void) {
    int next = !xfade_on();
    if (xf_save(next, xf.sec) != 0) return -1;
    xf.on = (unsigned char)next;
    if (!next) {
        xf_write_runtime(0, 0);
        if (xf.forced_gapless && *(volatile int *)MCL_PRELOAD == 1 && *(volatile unsigned char *)MCL_GAPLESS == 0) {
            mclSetGaplessMode(0); /* closes our preload without changing user's off setting */
        }
        xf.forced_gapless = 0;
    }
    return next;
}

int xfade_sec_set(int sec) {
    if (sec < XFADE_MIN_SEC || sec > XFADE_MAX_SEC) return -1;
    if (sec == xfade_sec()) return sec;
    if (xf_save(xf.on, sec) != 0) return -1;
    xf.sec = (unsigned char)sec;
    return sec;
}

int xfade_auto(void) {
    xf_load();
    return xf.smart;
}

int xfade_auto_toggle(void) {
    int next = !xfade_auto();
    if (home_write_atomic(XFADE_AUTO_FILE, next ? "1\n" : "0\n") != 0) return -1;
    xf.smart = (unsigned char)next;
    return next;
}

void xfade_boot(void) {
    unlink(XFADE_FILE);
    unlink(XFADE_FILE ".tmp");
    unlink(XFOUT_FILE);
}

int xfade_out_rate(void) {
    xfout_record r;
    void *f;
    unsigned n;
    if (!*(volatile unsigned char *)HCI_RUNNING) return 0; /* a player that went away left its record */
    f = fopen(XFOUT_FILE, "rb");
    if (!f) return 0;
    n = fread(&r, 1, sizeof r, f);
    fclose(f);
    return n == sizeof r && r.magic == XFOUT_MAGIC && r.rate >= 8000 && r.rate <= 384000 ? r.rate : 0;
}

void xfade_on_preload_cancel(void) {
    xf.forced_gapless = 0;
    xf.spd_pos = 0;
    xf_write_runtime(0, 0);
}

static int ci_eq(const char *a, const char *b) {
    while (*a && *b) {
        int ca = (unsigned char)*a++, cb = (unsigned char)*b++;
        if (ca >= 'A' && ca <= 'Z') ca += 32;
        if (cb >= 'A' && cb <= 'Z') cb += 32;
        if (ca != cb) return 0;
    }
    return *a == *b;
}

/* pre is lower case; ASCII case is ignored (the card's file system does not tell "Podcasts" from "podcasts"). */
static int has_prefix(const char *s, const char *pre) {
    while (*pre) {
        int c = (unsigned char)*s++;
        if (c >= 'A' && c <= 'Z') c += 32;
        if (c != *pre++) return 0;
    }
    return 1;
}

/* Not music, or not crossfade's to join: streams (radio, a server's or a feed's audio), everything under the Podcasts
 * and Audiobooks folders (the Library filter's rule, patch/pcmodel.c PQ_MUSIC) and DSD. */
static int path_excluded(const char *p) {
    const char *dot;
    if (!p || !*p) return 1;
    if (has_prefix(p, "http://") || has_prefix(p, "https://")) return 1;
    if (has_prefix(p, "/mnt/mmc/podcasts/") || has_prefix(p, "/mnt/mmc/audiobooks/")) return 1;
    if (td_is_path(p) || sbc_is_path(p)) return 1; /* (rec_excluded looks closer) */
    dot = strrchr(p, '.');
    if (dot && (ci_eq(dot, ".dsf") || ci_eq(dot, ".dff") || ci_eq(dot, ".iso"))) return 1;
    return 0;
}

/* A TIDAL or Subsonic track counts as music when it plays from its file on the card, and is a stream else. */
static int rec_excluded(void *rec, int playing) {
    return !td_joinable(rec, playing) && !sbc_joinable(rec, playing) && path_excluded(S(rec, REC_PATH));
}

/* Next queue index matching stock's 0x5d2a9c rules: mode 0 (List) -> pos + 1 if < size; mode 3 (Repeat All) -> wraps
 * unless folder skip handles end; mode 1 (Repeat Track) or anything else -> -1. */
int xfade_next_index(void *q, int pos, int mode) {
    unsigned n = deque_size(q);
    if (pos < 0 || (unsigned)pos >= n || n == 0) return -1;
    if (mode == 0) return (unsigned)(pos + 1) < n ? pos + 1 : -1;
    if (mode == 3) return (unsigned)(pos + 1) < n ? pos + 1 : (n > 1 ? 0 : -1);
    return -1;
}

/* The join cur -> nxt is one crossfade has a part in: Crossfade on, two music files, no CUE track. */
static int transition_music(void *cur, void *nxt) {
    if (xfade_seconds() <= 0 || !cur || !nxt) return 0;
    /* CUE track inside a single file: keep gapless. */
    if (I(cur, REC_CUE_END) > 0 || I(cur, REC_CUE_START) > 0 || I(nxt, REC_CUE_START) > 0 || I(nxt, REC_CUE_END) > 0)
        return 0;
    return !rec_excluded(cur, 1) && !rec_excluded(nxt, 0);
}

/* Effective crossfade seconds for the transition cur -> nxt (transition_music), or 0 when this join should stay
 * gapless / clean. */
static int transition_seconds(void *cur, void *nxt, int total_s) {
    int sec = xfade_seconds();
    const char *ca, *na;
    int max_eff;
    if (total_s < 10) return 0;
    /* Smart cross-album mode: keep consecutive tracks of the same album gapless. */
    if (xfade_auto()) {
        ca = S(cur, REC_ALBUM);
        na = S(nxt, REC_ALBUM);
        if (ca && *ca && na && *na && strcmp(ca, na) == 0) return 0;
    }
    max_eff = (total_s - 4) / 2;
    if (max_eff < 1) return 0;
    return sec > max_eff ? max_eff : sec;
}

/* Zero the shared play time under stock's mutex, as mclNextSong(1) does itself (0x5d7ea0..0x5d7ec8).
 * Stock's mclAutoChange copies (cur, total) to its stack before mclNextSong(1) and then runs its preload test
 * (0x5d8b58..0x5d8bc4) on that copy: Track A's last time. When that is short of the total (the last report before
 * a faded end), it preloads Track C at 0:00 of Track B, with Track A -> B's record still in the runtime file. */
static void clear_play_time(void) {
    pthread_mutex_lock((void *)MCL_TIME_MUTEX);
    *(volatile int *)((char *)MCL_PLAYINFO + 8) = 0;
    *(volatile int *)((char *)MCL_PLAYINFO + 12) = 0;
    pthread_mutex_unlock((void *)MCL_TIME_MUTEX);
}

/* Stock's preload of nxt, the next record. It sends the record's path as it is and takes the join for granted, but the
 * player cannot open td://<id> or ndq://<id>: it gets the track's file on the card. Without one the state is stock's own for a track it
 * does not preload (-1, as for DSD), so the track starts through mclStartPlayer when this one ends. */
static void preload(void *nxt) {
    char file[512];
    const char *own;
    int r = td_local_path(nxt, file, sizeof file);
    if (r < 0) r = sbc_local_path(nxt, file, sizeof file);
    if (!r) {
        *(volatile int *)MCL_PRELOAD = -1;
        return;
    }
    own = S(nxt, REC_PATH);
    if (r > 0) S(nxt, REC_PATH) = file;
    mcl_gapless_preload();
    S(nxt, REC_PATH) = own;
}

/* A queue of this run may hold td:// or ndq:// paths. */
static int streamed_queue(void) { return td_active() || sbc_active(); }

/* Just before stock's own preload into a TIDAL or Subsonic track, on the pass that would open it: ours takes its place. */
static void preload_streamed(void) {
    int cur = 0, total = 0, pt, pos, i;
    void *q, *nxt;
    if (!streamed_queue() || !*(volatile unsigned char *)MCL_GAPLESS || *(volatile int *)MCL_PRELOAD != 0 ||
        !*(volatile unsigned char *)HCI_RUNNING)
        return;
    if (!mclGetPlayTime(&cur, &total) || total <= 0 || total - cur > XF_STOCK_LEFT_S) return;
    pt = mclGetPlayType();
    if (pt == 2 || pt == 0xf0 || pt == 0xf1) return;
    q = *(void **)PLAY_QUEUE;
    pos = mclGetPlayPos();
    i = q ? xfade_next_index(q, pos, mclGetPlayMode()) : -1;
    nxt = i >= 0 ? deque_at(q, (unsigned)i) : (void *)0;
    if (nxt && (td_is_path(S(nxt, REC_PATH)) || sbc_is_path(S(nxt, REC_PATH))) && !home_off()) preload(nxt);
}

/* When Gapless is on and the next queued track wants a different speed (podcast/book <-> music, or two shows at
 * different speeds), decline stock's gapless preload (-1) in its 6 s window so the transition goes through
 * mclStartPlayer -> pc_speed_sync and updates speed before hciplayer opens the track. For normal music with no
 * override active (or a same-speed join): no play-time read and no file or kill-switch checks; queue reads are
 * throttled to XF_CHECK_MS when Crossfade is off. */
static void block_speed_preload(int got_time, int cur_s, int total_s) {
    int pt, pos, i;
    unsigned now;
    void *q, *nxt;
    const char *path;
    if (!*(volatile unsigned char *)MCL_GAPLESS || *(volatile int *)MCL_PRELOAD != 0 ||
        !*(volatile unsigned char *)HCI_RUNNING)
        return;
    if (got_time && (total_s <= 0 || total_s - cur_s > XF_STOCK_LEFT_S)) return;
    pos = mclGetPlayPos();
    now = (unsigned)time_now_ms();
    if (!got_time && xf.spd_pos == pos + 1 && now - xf.spd_at < XF_CHECK_MS) {
        if (!xf.spd_diff) return;
    } else {
        xf.spd_pos = pos + 1, xf.spd_at = now, xf.spd_diff = 0;
        pt = mclGetPlayType();
        if (pt == 2 || pt == 0xf0 || pt == 0xf1) return;
        q = *(void **)PLAY_QUEUE;
        i = q ? xfade_next_index(q, pos, mclGetPlayMode()) : -1;
        nxt = i >= 0 ? deque_at(q, (unsigned)i) : (void *)0;
        if (!nxt) return;
        path = S(nxt, REC_PATH);
        if (!pc_speed_override() && !pc_spoken_path(path)) return;
        if (!pc_speed_differs(path)) return;
        xf.spd_diff = 1;
    }
    if (!got_time && (!mclGetPlayTime(&cur_s, &total_s) || total_s <= 0 || total_s - cur_s > XF_STOCK_LEFT_S)) return;
    if (!home_off()) *(volatile int *)MCL_PRELOAD = -1;
}

/* The playing track ended (running == 0) with a preload open (preload == 1). hciplayer swaps to the preloaded
 * track on its own, so demo has to take mclNextSong(1)'s handoff, whatever the Gapless setting is and whether or
 * not this file remembers opening the preload: with Gapless off stock would call mclStartPlayer, which mutes the
 * DAC and sends set-songurl; a playing hciplayer only notes that for later and, with the output kept open, never
 * reopens it, so nothing unmutes (playback goes on in silence until a pause). MCL_GAPLESS is raised across the
 * call only. The play time is cleared first, in the cases where stock goes on to the handoff (clear_play_time). */
static int hand_off(void) {
    int r, pt = mclGetPlayType();
    unsigned char saved_gap;
    if (mclGetPlayStatus() != 1 && pt != 2 && pt != 0xf0 && pt != 0xf1) clear_play_time();
    saved_gap = *(volatile unsigned char *)MCL_GAPLESS;
    if (!saved_gap) *(volatile unsigned char *)MCL_GAPLESS = 1;
    r = mclAutoChange();
    if (!saved_gap) *(volatile unsigned char *)MCL_GAPLESS = 0;
    /* Still open (stock did not hand off this pass), or opened again: the next pass comes here too. */
    xf.forced_gapless = !saved_gap && *(volatile int *)MCL_PRELOAD == 1;
    if (*(volatile int *)MCL_PRELOAD != 1) td_went_on(), sbc_went_on();
    return r;
}

/* Called from rd_auto_change (Hook 36) on every idle pass when Radio does not own the player.
 * Handles early preload (total - cur <= eff + 5), writes /tmp/m1plus-xfade, and bridges MCL_GAPLESS during
 * seamless handoff if the user had Gapless off. Always finishes by calling stock mclAutoChange(). */
int xfade_auto_change(void) {
    int sec, pos, mode, pt, cur_s = 0, total_s = 0, got_time = 0, next_i, eff, preload_st, keep = 0;
    unsigned char running, saved_gap;
    void *q;
    sec = xfade_seconds();
    if (sec <= 0 && !xf.forced_gapless) { /* Crossfade off: no file checks on the idle pass */
        if (streamed_queue() && !*(volatile unsigned char *)HCI_RUNNING && *(volatile int *)MCL_PRELOAD == 1 &&
            !home_off())
            return hand_off();
        block_speed_preload(0, 0, 0);
        preload_streamed();
        return mclAutoChange();
    }
    if (home_off()) return mclAutoChange();
    running = *(volatile unsigned char *)HCI_RUNNING;
    preload_st = *(volatile int *)MCL_PRELOAD;
    pos = mclGetPlayPos();
    if (pos != xf.last_pos) {
        xf.last_pos = pos;
        if (preload_st == 0) xf.forced_gapless = 0;
    }
    if (!running && preload_st == 1) return hand_off();
    /* Playing a local track with Crossfade enabled and no preload sent yet (preload == 0). The play time (a locked copy of two words, which
     * stock's mclAutoChange reads on every pass too) is read on every pass; the queue records are looked at XF_CHECK_MS apart while the track is
     * further from its end than the longest fade's window (sec + 5 s), and on every pass inside it or on another track. A seek into the last
     * seconds is so seen before stock's own preload (about 5 s before the end) opens without the fade's duration. Between two looks the last keep
     * stands. */
    if (sec > 0 && running && preload_st == 0 && mclGetPlayStatus() == 2) {
        unsigned now = (unsigned)time_now_ms();
        int timed;
        got_time = mclGetPlayTime(&cur_s, &total_s) != 0;
        timed = got_time && total_s >= 10 && cur_s >= 0 && cur_s < total_s;
        if (xf.check_pos != pos + 1 || now - xf.check_at >= XF_CHECK_MS || (timed && total_s - cur_s <= sec + 5)) {
            xf.check_pos = pos + 1, xf.check_at = now, xf.check_keep = 0;
            pt = mclGetPlayType();
            if (pt != 2 && pt != 0xf0 && pt != 0xf1) { /* not DLNA / stream modes stock skips */
                q = *(void **)PLAY_QUEUE;
                mode = mclGetPlayMode();
                next_i = q ? xfade_next_index(q, pos, mode) : -1;
                void *cur = next_i >= 0 ? deque_at(q, (unsigned)pos) : 0;
                void *nxt = next_i >= 0 ? deque_at(q, (unsigned)next_i) : 0;
                xf.check_keep = keep = transition_music(cur, nxt);
                if (keep && timed) {
                    eff = transition_seconds(cur, nxt, total_s);
                    if (eff > 0 && total_s - cur_s <= eff + 5) {
                        xf_write_runtime(eff, 1);
                        saved_gap = *(volatile unsigned char *)MCL_GAPLESS;
                        if (!saved_gap) *(volatile unsigned char *)MCL_GAPLESS = 1;
                        preload(nxt);
                        if (*(volatile int *)MCL_PRELOAD != 1) xf_write_runtime(0, 0); /* no join: nothing to fade */
                        if (!saved_gap) {
                            *(volatile unsigned char *)MCL_GAPLESS = 0;
                            if (*(volatile int *)MCL_PRELOAD == 1) xf.forced_gapless = 1;
                        }
                        return mclAutoChange();
                    }
                }
            }
        }
        keep = xf.check_keep;
    }
    /* No active preload: clear any stale runtime duration so short, excluded or same-album tracks never inherit one.
     * The record still says whether the coming join is between two music tracks (keep). */
    if (preload_st == 0 && (running ? xf.last_rt != 0 || xf.last_keep != keep : xf.last_rt > 0 || xf.last_keep > 0))
        xf_write_runtime(0, keep);
    block_speed_preload(got_time, cur_s, total_s);
    preload_streamed();
    return mclAutoChange();
}
