/* The LVGL Listening Stats & Ranking page, stock side (docs/modules/listens.md, docs/modules/lvgl.md):
 *   - Dashboard (level 0): async ls_stats_load worker, Week/Month switching, period stepper, hero total,
 *     counts/delta, daily chart (with Week hold-to-inspect), and Most Played card (Top Song/Artist/Album).
 *   - Ranking (level 1): Songs | Artists | Albums over the Dashboard's shown period, async song-path lookup,
 *     lazy row art decoding, song playback directly into LVGL Now Playing, and artist/album navigation.
 * patch/lvgl/lvst.c draws and moves both levels in one LVGL window.
 *
 * Copyright (c) 2026 Xin. MIT licence (see LICENSE). */
#include "offsets.inc"
#include "stock.h"
#include "i18n.h"
#include "home.h"
#include "common.h"
#include "entries.h"
#include "covercache.h"
#include "coverflow.h"
#include "durations.h"
#include "artists.h"
#include "albums.h"
#include "dailymix.h"
#include "lsstats.h"
#include "listens.h"
#include "lvlists.h"

#define LVST_PATH 512

struct lvst_job {
    volatile int done;
    int refs, kind, rc, has[3];
    unsigned gen;
    long day;
    char path[3][LVST_PATH];
    struct ls_stats st;
};

struct lvst_rjob {
    volatile int done;
    int refs, pkind;
    long day;
    int has[LSS_TOP], cue[LSS_TOP];
    char path[LSS_TOP][LVST_PATH];
    struct ls_stats st;
};

static struct {
    void *win;
    lvst_model m;
    int level, kind, rkind, sel, dash_off, off;
    long day;
    unsigned gen;
    struct lvst_job *job, *cur;
    struct lvst_rjob *rjob;
    /* Dashboard strings & art */
    char period[64], tot_n[2][16], tot_u[2][24], counts[112], delta[112], ccap[64], cval[48];
    char rname[3][LSS_NAME], rval[3][48];
    unsigned *dart; /* 3 * LSR_ART^2 */
    int dart_ok[3];
    /* Ranking cached strings & lazy art */
    char rk_val1[LSS_TOP][32], rk_val2[LSS_TOP][32];
    unsigned *rart; /* LSS_TOP * LSR_ART^2 */
    unsigned char rart_st[LSS_TOP]; /* 0 pending, 1 ready, 2 none */
    int play_idx;
} lst_s __attribute__((section(".scratch")));

static void lvst_job_rel(struct lvst_job *j) {
    if (j && __sync_sub_and_fetch(&j->refs, 1) == 0) free(j);
}

static void lvst_rjob_rel(struct lvst_rjob *j) {
    if (j && __sync_sub_and_fetch(&j->refs, 1) == 0) free(j);
}

static void *lvst_dash_work(void *arg) {
    struct lvst_job *j = arg;
    int k;
    j->rc = ls_stats_load(j->kind, j->day, &j->st);
    for (k = LSS_SONG; k <= LSS_ALBUM; k += LSS_ALBUM - LSS_SONG)
        if (!j->rc && j->st.n[k] > 0) {
            int cue;
            j->has[k] = !ls_stats_path(&j->st.top[k][0], j->path[k], LVST_PATH, &cue);
        }
    __sync_synchronize();
    j->done = 1;
    lvst_job_rel(j);
    return (void *)0;
}

static void *lvst_rank_work(void *arg) {
    struct lvst_rjob *j = arg;
    int i;
    for (i = 0; i < j->st.n[LSS_SONG] && i < LSS_TOP; ++i)
        j->has[i] = !ls_stats_path(&j->st.top[LSS_SONG][i], j->path[i], LVST_PATH, &j->cue[i]);
    __sync_synchronize();
    j->done = 1;
    lvst_rjob_rel(j);
    return (void *)0;
}

/* ---------------------------------------------------------------------------
 * Formatting
 */
static const char *lvst_pd(const char *f) {
    for (; *f; ++f)
        if (f[0] == '%' && f[1] == 'd') return f;
    return (const char *)0;
}

static void lvst_cpy(char *out, unsigned size, const char *s, unsigned n) {
    unsigned i;
    for (i = 0; i < n && i + 1 < size && s[i]; ++i) out[i] = s[i];
    out[i] = 0;
}

static void lvst_total(long secs) {
    const char *f;
    unsigned m = secs < 0 ? 0 : ((unsigned)secs + 30) / 60;
    int n = 0;
    lst_s.m.ntot = 0;
    if (secs < 0) return;
    f = TR(m >= 60 ? "%d h %d min" : "%d min");
    while (n < 2 && (f = lvst_pd(f)) != (const char *)0) {
        unsigned b, e;
        int k;
        f += 2;
        for (b = 0; f[b] == ' '; ++b) {
        }
        for (e = b; f[e] && !(f[e] == '%' && f[e + 1] == 'd'); ++e) {
        }
        k = (int)e;
        while (k > (int)b && f[k - 1] == ' ') --k;
        lvst_cpy(lst_s.tot_u[n], sizeof lst_s.tot_u[n], f + b, (unsigned)(k - (int)b));
        if (m >= 60)
            snprintf(lst_s.tot_n[n], sizeof lst_s.tot_n[n], n ? "%02d" : "%d", (int)(n ? m % 60 : m / 60));
        else
            snprintf(lst_s.tot_n[n], sizeof lst_s.tot_n[n], "%d", (int)m);
        lst_s.m.tot_num[n] = lst_s.tot_n[n];
        lst_s.m.tot_unit[n] = lst_s.tot_u[n];
        ++n;
    }
    lst_s.m.ntot = n;
}

static void lvst_counts(const struct ls_stats *s) {
    char a[32], b[32], c[32];
    m1_fmt(a, sizeof a, TR(s->plays == 1 ? "%d play" : "%d plays"), (int)s->plays);
    m1_fmt(b, sizeof b, TR(s->songs == 1 ? "%d song" : "%d songs"), (int)s->songs);
    m1_fmt(c, sizeof c, TR(s->artists == 1 ? "%d artist" : "%d artists"), (int)s->artists);
    snprintf(lst_s.counts, sizeof lst_s.counts, "%s \xc2\xb7 %s \xc2\xb7 %s", a, b, c);
}

static void lvst_delta(const struct ls_stats *s) {
    char d[32];
    int week = s->kind == LSS_WEEK;
    unsigned diff = s->secs > s->prev_secs ? s->secs - s->prev_secs : s->prev_secs - s->secs;
    lst_s.delta[0] = 0;
    if (s->prev_plays && (diff + 30) / 60 == 0)
        snprintf(lst_s.delta, sizeof lst_s.delta, "%s",
                 TR(week ? "The same as the week before" : "The same as the month before"));
    else if (s->prev_plays) {
        lsp_dur(d, sizeof d, diff);
        dur_subst(lst_s.delta, sizeof lst_s.delta,
                  TR(s->secs > s->prev_secs
                         ? (week ? "%s more than the week before" : "%s more than the month before")
                         : (week ? "%s less than the week before" : "%s less than the month before")),
                  0, d, (const char *)0);
    }
}

static void lvst_chart_header(const struct ls_stats *s, long first, int days) {
    if (s && lst_s.sel >= 0 && lst_s.sel < days) {
        lsp_dayname(lst_s.ccap, sizeof lst_s.ccap, first + lst_s.sel);
        lsp_dur(lst_s.cval, sizeof lst_s.cval, s->day_secs[lst_s.sel]);
    } else {
        lst_s.sel = -1;
        snprintf(lst_s.ccap, sizeof lst_s.ccap, "%s", TR("Daily average"));
        lst_s.cval[0] = 0;
        if (s) lsp_dur(lst_s.cval, sizeof lst_s.cval, (s->secs + (unsigned)days / 2) / (unsigned)days);
    }
    lst_s.m.chart_cap = lst_s.ccap;
    lst_s.m.chart_val = lst_s.cval;
}

static void lvst_rank_row(int i, lvst_rrow *out) {
    const struct lvst_rjob *j = lst_s.rjob;
    const struct ls_rank *e;
    if (!j || i < 0 || i >= lst_s.m.rcount) return;
    e = &j->st.top[lst_s.rkind][i];
    out->name = e->name;
    out->sub = lst_s.rkind == LSS_ARTIST ? "" : e->sub;
    out->val1 = lst_s.rk_val1[i];
    out->val2 = lst_s.rk_val2[i];
    out->art = lst_s.rart && lst_s.rart_st[i] == 1 ? lst_s.rart + i * LSR_ART * LSR_ART : (const unsigned *)0;
}

static void lvst_fill_dash(const struct lvst_job *j) {
    static const lvu_nav nav[2] = {{7, 44, LVST_BACK, "ah_nav_back", "ah_nav_back_down"},
                                   {260, 60, LVST_PLAYER, "ah_nav_np", "ah_nav_np_down"}};
    static const char *const wday[7] = {"Sun", "Mon", "Tue", "Wed", "Thu", "Fri", "Sat"};
    static const char *const klabel[3] = {"Top Song", "Top Artist", "Top Album"};
    const struct ls_stats *s = j && !j->rc ? &j->st : (const struct ls_stats *)0;
    int days, k, empty = j && (!s || !s->plays);
    long first = ls_stats_period(lst_s.kind, lst_s.day, &days);
    memset(&lst_s.m, 0, sizeof lst_s.m);
    lst_s.m.level = 0;
    lst_s.m.title = TR("Listening Stats");
    lst_s.m.seg[0] = TR("Week"), lst_s.m.seg[1] = TR("Month"), lst_s.m.nseg = 2, lst_s.m.seg_at = lst_s.kind;
    lsp_name(lst_s.period, sizeof lst_s.period, lst_s.kind, first, days);
    lst_s.m.period = lst_s.period;
    lst_s.m.earlier = s && (s->flags & LSS_EARLIER);
    lst_s.m.later = s && (s->flags & LSS_LATER) && ls_stats_step(lst_s.kind, lst_s.day, 1) <= ls_stats_today();
    lst_s.m.loading = !j;
    lst_s.m.empty = empty;
    lst_s.m.days = days;
    lst_s.m.total_secs = s ? s->secs : 0;
    lst_s.m.nav = nav, lst_s.m.nnav = 2, lst_s.m.title_end = 260;
    lvst_total(j ? (long)(s ? s->secs : 0) : -1);
    lst_s.counts[0] = lst_s.delta[0] = 0;
    if (s && s->plays) lvst_counts(s);
    if (s) lvst_delta(s);
    lst_s.m.counts = lst_s.counts, lst_s.m.delta = lst_s.delta;
    if (s) memcpy(lst_s.m.day_secs, s->day_secs, (unsigned)days * sizeof(unsigned));
    for (k = 0; k < 7; ++k) {
        if (days == 7)
            snprintf(lst_s.m.day_lab[k], sizeof lst_s.m.day_lab[k], "%s", TR(wday[((first + 4 + k) % 7 + 7) % 7]));
        else if (k <= 4 && 7 * k < days)
            snprintf(lst_s.m.day_lab[k], sizeof lst_s.m.day_lab[k], "%d", 7 * k + 1);
    }
    lvst_chart_header(s, first, days);
    lst_s.m.empty_note = TR(lst_s.kind == LSS_WEEK ? "No listening this week" : "No listening this month");
    lst_s.m.most_head = TR("Most Played");
    for (k = 0; k < 3; ++k) {
        int show = s && s->plays && s->n[k] > 0;
        lst_s.m.has_row[k] = show;
        lst_s.dart_ok[k] = 0;
        if (!show) continue;
        lst_s.m.row_kind[k] = TR(klabel[k]);
        snprintf(lst_s.rname[k], sizeof lst_s.rname[k], "%s", s->top[k][0].name);
        if (k == LSS_SONG)
            m1_fmt(lst_s.rval[k], sizeof lst_s.rval[k], TR(s->top[k][0].plays == 1 ? "%d play" : "%d plays"),
                   (int)s->top[k][0].plays);
        else
            lsp_dur(lst_s.rval[k], sizeof lst_s.rval[k], s->top[k][0].secs);
        lst_s.m.row_name[k] = lst_s.rname[k];
        lst_s.m.row_val[k] = lst_s.rval[k];
        if (lst_s.dart && lst_s.win) {
            unsigned *px = lst_s.dart + k * LSR_ART * LSR_ART;
            if (lsp_art(lst_s.win, &s->top[k][0], k, j->has[k] ? j->path[k] : (const char *)0, px)) {
                if (k != LSS_ARTIST) lvh_round(px, LSR_ART, LSR_ART_R);
                lst_s.dart_ok[k] = 1;
                lst_s.m.row_art[k] = px;
            }
        }
    }
}

static void lvst_fill_rank(void) {
    static const lvu_nav nav[2] = {{7, 44, LVST_BACK, "ah_nav_back", "ah_nav_back_down"},
                                   {260, 60, LVST_PLAYER, "ah_nav_np", "ah_nav_np_down"}};
    const struct lvst_rjob *j = lst_s.rjob;
    int days, r, k = lst_s.rkind;
    memset(&lst_s.m, 0, sizeof lst_s.m);
    lst_s.m.level = 1;
    lst_s.m.title = TR("Most Played");
    lst_s.m.seg[0] = TR("Songs"), lst_s.m.seg[1] = TR("Artists"), lst_s.m.seg[2] = TR("Albums");
    lst_s.m.nseg = 3, lst_s.m.seg_at = k;
    lsp_name(lst_s.period, sizeof lst_s.period, j->pkind, ls_stats_period(j->pkind, j->day, &days), days);
    lst_s.m.period = lst_s.period;
    lst_s.m.empty_note = TR(j->pkind == LSS_WEEK ? "No listening this week" : "No listening this month");
    lst_s.m.rcount = j->st.n[k] < LSS_TOP ? j->st.n[k] : LSS_TOP;
    lst_s.m.rartist = k == LSS_ARTIST;
    lst_s.m.rank_row = lvst_rank_row;
    lst_s.m.nav = nav, lst_s.m.nnav = 2, lst_s.m.title_end = 260;
    memset(lst_s.rart_st, 0, sizeof lst_s.rart_st);
    for (r = 0; r < lst_s.m.rcount; ++r) {
        const struct ls_rank *e = &j->st.top[k][r];
        if (k == LSS_SONG) {
            m1_fmt(lst_s.rk_val1[r], sizeof lst_s.rk_val1[r], TR(e->plays == 1 ? "%d play" : "%d plays"),
                   (int)e->plays);
            lsp_dur(lst_s.rk_val2[r], sizeof lst_s.rk_val2[r], e->secs);
        } else {
            lsp_dur(lst_s.rk_val1[r], sizeof lst_s.rk_val1[r], e->secs);
            m1_fmt(lst_s.rk_val2[r], sizeof lst_s.rk_val2[r], TR(e->plays == 1 ? "%d play" : "%d plays"),
                   (int)e->plays);
        }
    }
}

static void lvst_start_dash(int reload, int keep) {
    struct lvst_job *j;
    unsigned long tid;
    lvst_job_rel(lst_s.job);
    lst_s.job = (struct lvst_job *)0;
    ++lst_s.gen;
    lst_s.sel = -1;
    if (!keep || !lst_s.cur || lst_s.cur->kind != lst_s.kind || lst_s.cur->day != lst_s.day) {
        lvst_fill_dash((const struct lvst_job *)0);
        if (reload) lvst_redraw();
    }
    j = calloc(1, sizeof *j);
    if (!j) return;
    j->refs = 2, j->gen = lst_s.gen, j->kind = lst_s.kind, j->day = lst_s.day;
    if (pthread_create(&tid, (const void *)0, lvst_dash_work, j)) {
        free(j);
        return;
    }
    pthread_detach(tid);
    lst_s.job = j;
}

static void lvst_open_rank(int kind) {
    struct lvst_rjob *j;
    unsigned long tid;
    if (!lst_s.cur || lst_s.cur->rc) return;
    j = calloc(1, sizeof *j);
    if (!j) return;
    memcpy(&j->st, &lst_s.cur->st, sizeof j->st);
    j->pkind = lst_s.kind, j->day = lst_s.day, j->refs = 2;
    if (pthread_create(&tid, (const void *)0, lvst_rank_work, j))
        j->refs = 1, j->done = 1;
    else
        pthread_detach(tid);
    lvst_rjob_rel(lst_s.rjob);
    lst_s.rjob = j;
    lst_s.dash_off = lvst_off();
    lst_s.level = 1, lst_s.rkind = kind;
    if (!lst_s.rart) lst_s.rart = calloc(LSS_TOP, LSR_ART * LSR_ART * 4);
    lvst_fill_rank();
    lvst_reload_slide(&lst_s.m, 0, 1);
}

/* ---------------------------------------------------------------------------
 * Ranking actions
 */
static int lvst_start_song(int at, int how, void (*open)(void *queue, int idx, int cls)) {
    const struct lvst_rjob *j = lst_s.rjob;
    const char *paths[LSS_TOP];
    unsigned np = 0;
    int i, r = lst_s.play_idx;
    (void)at;
    (void)how;
    if (!j || !j->done || r < 0 || r >= lst_s.m.rcount || !j->has[r]) return -1;
    __sync_synchronize();
    for (i = 0; i < lst_s.m.rcount; ++i)
        if (j->has[i]) paths[np++] = j->path[i];
    return dailymix_play_paths_open(paths, np, j->path[r], j->cue[r], open);
}

static void lvst_play_rank(int r) {
    const struct lvst_rjob *j = lst_s.rjob;
    if (!j || !j->done) return;
    __sync_synchronize();
    if (r < 0 || r >= lst_s.m.rcount || !j->has[r]) {
        pod_toast(TR("Not in Library"));
        return;
    }
    lst_s.play_idx = r;
    if (!lvp_play(lst_s.win, (void *)0, -1, lvst_start_song, r, 0)) {
        const char *paths[LSS_TOP];
        unsigned np = 0;
        int i;
        for (i = 0; i < lst_s.m.rcount; ++i)
            if (j->has[i]) paths[np++] = j->path[i];
        if (dailymix_play_paths(paths, np, j->path[r], j->cue[r])) pod_toast(TR("Not in Library"));
    }
}

static void lvst_open_artist(const char *name) {
    void *one = artists_find(name);
    if (one && cc_nocase(cc_str(deque_at(one, 0), REC_TITLE), name)) {
        deque_destroy(one);
        one = (void *)0;
    }
    if (!one) {
        pod_toast(TR("Not in Library"));
        return;
    }
    if (albums_open_artist(one, 0, CLASS_ARTISTS) == -1) coverflow_artist(one, 0, CLASS_ARTISTS);
    deque_destroy(one);
}

static void lvst_open_album(const char *name) {
    int row = cc_find_album(name);
    if (row < 0 || cc_open_album((void *)0, 0, row) < 0) pod_toast(TR("Not in Library"));
}

/* ---------------------------------------------------------------------------
 * Page callbacks
 */
static void lvst_act(int what, int arg) {
    if (what == LVST_BACK) {
        if (lst_s.level == 1) {
            lst_s.level = 0;
            lvst_rjob_rel(lst_s.rjob);
            lst_s.rjob = (struct lvst_rjob *)0;
            lvst_fill_dash(lst_s.cur);
            lvst_reload_slide(&lst_s.m, lst_s.dash_off, -1);
        } else {
            lvh_back();
        }
    } else if (what == LVST_PLAYER) {
        lvs_player(lst_s.win, -1);
    } else if (what == LVST_SEG) {
        if (lst_s.level == 0) {
            if (arg >= 0 && arg <= 1 && arg != lst_s.kind) {
                int days;
                long first = ls_stats_period(lst_s.kind, lst_s.day, &days), today = ls_stats_today();
                lst_s.day = today >= first && today < first + days ? today : first;
                lst_s.kind = arg;
                lvst_start_dash(1, 0);
            }
        } else if (arg >= 0 && arg <= 2 && arg != lst_s.rkind) {
            lst_s.rkind = arg;
            lvst_fill_rank();
            lvst_reload(&lst_s.m, 0);
        }
    } else if (what == LVST_STEP) {
        if (lst_s.level == 0 && (arg == -1 || arg == 1)) {
            long next = ls_stats_step(lst_s.kind, lst_s.day, arg);
            if (arg < 0 ? lst_s.m.earlier : lst_s.m.later && next <= ls_stats_today()) {
                lst_s.day = next;
                lvst_start_dash(1, 0);
            }
        }
    } else if (what == LVST_BAR) {
        if (lst_s.level == 0 && lst_s.cur && !lst_s.cur->rc) {
            int days;
            long first = ls_stats_period(lst_s.kind, lst_s.day, &days);
            lst_s.sel = arg;
            lvst_chart_header(&lst_s.cur->st, first, days);
            lvst_redraw();
        }
    } else if (what == LVST_ROW) {
        if (lst_s.level == 0) {
            if (arg >= 0 && arg < 3) lvst_open_rank(arg);
        } else if (lst_s.rjob && arg >= 0 && arg < lst_s.m.rcount) {
            if (lst_s.rkind == LSS_SONG)
                lvst_play_rank(arg);
            else {
                int x, y, side;
                if (lvst_row_box(arg, &x, &y, &side)) lvh_morph_arm(x, y, side);
                if (lst_s.rkind == LSS_ARTIST)
                    lvst_open_artist(lst_s.rjob->st.top[LSS_ARTIST][arg].name);
                else
                    lvst_open_album(lst_s.rjob->st.top[LSS_ALBUM][arg].name);
                lvh_morph_clear();
            }
        }
    } else {
        lvt_act(what, arg);
    }
}

static int lvst_decode_one(void) {
    int first, last, r, pick = -1;
    const struct lvst_rjob *j = lst_s.rjob;
    if (!lst_s.rart || !j || (lst_s.rkind == LSS_SONG && !j->done)) return 0;
    __sync_synchronize();
    if (lvst_window(&first, &last)) {
        for (r = first; r <= last; ++r)
            if (!lst_s.rart_st[r]) {
                pick = r;
                break;
            }
    }
    if (pick < 0) {
        for (r = 0; r < lst_s.m.rcount; ++r)
            if (!lst_s.rart_st[r]) {
                pick = r;
                break;
            }
    }
    if (pick < 0) return 0;
    {
        unsigned *px = lst_s.rart + pick * LSR_ART * LSR_ART;
        int got = lsp_art(lst_s.win, &j->st.top[lst_s.rkind][pick], lst_s.rkind,
                          lst_s.rkind == LSS_SONG && j->has[pick] ? j->path[pick] : (const char *)0, px);
        if (got && lst_s.rkind != LSS_ARTIST) lvh_round(px, LSR_ART, LSR_ART_R);
        lst_s.rart_st[pick] = got ? 1 : 2;
    }
    lvst_redraw();
    return 1;
}

static int lvst_work(void) {
    int did;
    if (lvs_layers(&did)) return did;
    if (lst_s.job && lst_s.job->done) {
        struct lvst_job *j = lst_s.job;
        __sync_synchronize();
        lst_s.job = (struct lvst_job *)0;
        if (j->gen == lst_s.gen) {
            lvst_job_rel(lst_s.cur);
            lst_s.cur = j;
            if (lst_s.level == 0) {
                lvst_fill_dash(j);
                lvst_redraw();
            }
        } else {
            lvst_job_rel(j);
        }
        return 1;
    }
    if (lst_s.level == 1 && !lvu_moving()) return lvst_decode_one();
    return 0;
}

static void lvst_front(void) {
    lvs_layers_front();
    if (lst_s.level == 0) lvst_start_dash(1, 1);
}

static int lvst_park(void) {
    if (lvd_shown()) return 0;
    lst_s.off = lvst_off();
    return lst_s.level || lvp_on() ? -1 : 1;
}

static void lvst_wake(void) { lvst_give(&lst_s.m, lst_s.off); }

static int lvst_log(char *line, unsigned size, int part) {
    return part ? lvu_gestures(line, size, part - 1) : lvp_log(line, size);
}

static void lvst_end(void) {
    lvt_end(lst_s.win);
    lvst_job_rel(lst_s.job);
    lvst_job_rel(lst_s.cur);
    lvst_rjob_rel(lst_s.rjob);
    free(lst_s.dart);
    free(lst_s.rart);
    memset(&lst_s, 0, sizeof lst_s);
}

static int lvst_begin(void *win) {
    lvst_end();
    lst_s.win = win;
    lst_s.kind = LSS_WEEK;
    lst_s.day = ls_stats_today();
    lst_s.sel = -1;
    lst_s.dart = calloc(3, LSR_ART * LSR_ART * 4);
    lvst_start_dash(0, 0);
    lvst_give(&lst_s.m, 0);
    return 0;
}

int lvstats_open(void) {
    static const lvh_page page = {"LVGL Listening Stats",
                                  &lvst_view,
                                  lvst_begin,
                                  lvst_act,
                                  lvst_work,
                                  lvst_front,
                                  lvs_leave,
                                  lvst_log,
                                  lvst_end,
                                  0,
                                  lvp_dark,
                                  lvst_park,
                                  lvst_wake,
                                  0,
                                  0,
                                  0,
                                  1};
    return lvh_open(&page);
}
