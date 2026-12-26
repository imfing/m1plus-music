/* M1+ Music Listening Stats shared helpers (used by patch/lvstats.c) and the Listening Stats card on Home
 * (docs/modules/listens.md "Home card"). The Listening Stats dashboard and ranking pages are drawn by LVGL
 * (patch/lvstats.c, patch/lvgl/lvst.c).
 *
 * Copyright (c) 2026 Xin. MIT licence (see LICENSE).
 */
#include "offsets.inc"
#include "stock.h"
#include "common.h"
#include "i18n.h"
#include "entries.h"
#include "home.h"
#include "grid.h"
#include "peqpage.h"
#include "lyrics.h"
#include "podcasts.h"
#include "covercache.h"
#include "artistphoto.h"
#include "lsstats.h"
#include "listens.h"
#include "lvhome.h"

#define LSP_CARD_GREY 28
#define LSP_DIM 0x3c3a3au /* a day without a listen: #3A3A3C (r, g, b bytes) */
#define LSP_PRESS_GREY \
    44 /* a pressed card: RAISED #2C2C2E (the Settings cards' pressed piece; patch/lupick.c LP_PRESS_RGB), blue 2 above */

/* ---------------------------------------------------------------------------
 * The texts (shared with patch/lvstats.c)
 */
/* "4 h 18 min", "2 h", "45 min": rounded to the minute (patch/bhpage.c's). */
void lsp_dur(char *out, unsigned size, unsigned secs) {
    unsigned m = (secs + 30) / 60;
    if (m >= 60 && m % 60)
        pc_fmt2(out, size, TR("%d h %d min"), m / 60, m % 60);
    else if (m >= 60)
        pc_fmt(out, size, TR("%d h"), m / 60);
    else
        pc_fmt(out, size, TR("%d min"), m);
}

/* The calendar date of a day number (days since 1970-01-01). */
static void lsp_civil(long z, int *y, int *m, int *d) {
    long era, doe, yoe, doy, mp;
    z += 719468;
    era = (z >= 0 ? z : z - 146096) / 146097;
    doe = z - era * 146097;
    yoe = (doe - doe / 1460 + doe / 36524 - doe / 146096) / 365;
    doy = doe - (365 * yoe + yoe / 4 - yoe / 100);
    mp = (5 * doy + 2) / 153;
    *d = (int)(doy - (153 * mp + 2) / 5 + 1);
    *m = (int)(mp < 10 ? mp + 3 : mp - 9);
    *y = (int)(yoe + era * 400 + (*m <= 2));
}

/* The first "%d" of f, 0 when none. */
static const char *lsp_pd(const char *f) {
    for (; *f; ++f)
        if (f[0] == '%' && f[1] == 'd') return f;
    return (const char *)0;
}

/* The n bytes of s (fewer when out is shorter), NUL ended. */
static void lsp_cpy(char *out, unsigned size, const char *s, unsigned n) {
    unsigned i;
    for (i = 0; i < n && i + 1 < size && s[i]; ++i) out[i] = s[i];
    out[i] = 0;
}

static const char *const lsp_mon[12] = {"Jan %d", "Feb %d", "Mar %d", "Apr %d", "May %d", "Jun %d",
                                        "Jul %d", "Aug %d", "Sep %d", "Oct %d", "Nov %d", "Dec %d"};
static const char *const lsp_month[12] = {"January %d",   "February %d", "March %d",    "April %d",
                                          "May %d",       "June %d",     "July %d",     "August %d",
                                          "September %d", "October %d",  "November %d", "December %d"};
static const char *const lsp_wday[7] = {"Sun", "Mon", "Tue", "Wed", "Thu", "Fri", "Sat"};

/* The period's name: "November 2026"; a week "Nov 23 – 29" (one month: the day's own text once, round both days: "11月23日 – 29日", "23. – 29. Nov."), "Nov 30 – Dec 6" over two. */
void lsp_name(char *out, unsigned size, int kind, long first, int days) {
    int y, m, d, y2, m2, d2;
    char a[48], b[48];
    lsp_civil(first, &y, &m, &d);
    if (kind == LSS_MONTH) {
        m1_fmt(out, size, TR(lsp_month[m - 1]), y);
        return;
    }
    lsp_civil(first + days - 1, &y2, &m2, &d2);
    if (m == m2) {
        const char *f = TR(lsp_mon[m - 1]), *at = lsp_pd(f);
        if (at) {
            unsigned pre = (unsigned)(at - f), dl = 0;
            const char *s = at + 2;
            if (pre) { /* the month first: "Nov 23 – 29", "11月23日 – 29日" */
                lsp_cpy(a, sizeof a, f, pre);
                snprintf(out, size, "%s%d%s \xe2\x80\x93 %d%s", a, d, s, d2, s);
                return;
            }
            while (s[dl] && s[dl] != ' ') ++dl; /* the day first: its own mark ("." in German), then the month */
            lsp_cpy(a, sizeof a, s, dl);
            snprintf(out, size, "%d%s \xe2\x80\x93 %d%s", d, a, d2, s);
            return;
        }
    }
    m1_fmt(a, sizeof a, TR(lsp_mon[m - 1]), d);
    m1_fmt(b, sizeof b, TR(lsp_mon[m2 - 1]), d2);
    snprintf(out, size, "%s \xe2\x80\x93 %s", a, b);
}

/* A day's date with its weekday in the language's short form ("Sun, Nov 29", "11月29日 周日", "So., 29. Nov."): the lock screen's date format "W, MMM D" as translated (W the weekday, MMM the month's name, M its number, D the
 * day; tools/pod_i18n.py _LOCK_DATE), its names the same keys ("Sun", "Nov"). */
static const char *const lsp_mname[12] = {"Jan", "Feb", "Mar", "Apr", "May", "Jun",
                                          "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"};
void lsp_dayname(char *out, unsigned size, long day) {
    const char *f = TR("W, MMM D");
    unsigned n = 0;
    int y, m, d;
    lsp_civil(day, &y, &m, &d);
    out[0] = 0;
    for (; *f && n + 1 < size; ++f) {
        char part[32];
        part[0] = f[0], part[1] = 0;
        if (f[0] == 'W')
            snprintf(part, sizeof part, "%s", TR(lsp_wday[((day + 4) % 7 + 7) % 7]));
        else if (f[0] == 'M' && f[1] == 'M' && f[2] == 'M')
            snprintf(part, sizeof part, "%s", TR(lsp_mname[m - 1])), f += 2;
        else if (f[0] == 'M')
            snprintf(part, sizeof part, "%d", m);
        else if (f[0] == 'D')
            snprintf(part, sizeof part, "%d", d);
        n += (unsigned)snprintf(out + n, size - n, "%s", part);
    }
    if (n >= size) out[size - 1] = 0;
}

/* ---------------------------------------------------------------------------
 * Ranking art (shared with patch/lvstats.c)
 */

/* The art of ranking entry r of kind k into out (LSR_ART px square) from the cover cache (a song's album from its line's path, NULL: none) or the artist's photo (cut to a circle); 1 when there is one (else the placeholder: 2; 0
 * none). The UI thread (the window win decodes), never on paint. */
int lsp_art(void *win, const struct ls_rank *r, int k, const char *path, unsigned *out) {
    char url[80], album[LSS_NAME];
    const char *file = (const char *)0;
    if (k == LSS_ARTIST) {
        int got = ap_lookup(r->name, AP_LIST, url);
        if ((got == AP_PHOTO || got == AP_LEAD) && cc_decode(win, url, 1, LSR_ART, 1, out)) {
            ap_circle(out, LSR_ART);
            return 1;
        }
    } else {
        const char *name = r->name;
        if (k == LSS_SONG) name = path && fo_album_of(path, 0, album, sizeof album) ? album : "";
        if (*name) {
            unsigned key = cc_key_of(r->sub, name);
            file = key ? cc_url(url, key) : (const char *)0;
            if (!file && (key = cc_album_rep_key(name)) != 0) file = cc_url(url, key);
        }
        if (file && cc_decode(win, file, 1, LSR_ART, 1, out)) return 1;
    }
    if (k == LSS_ARTIST) {
        void *b = ap_placeholder(win, LSR_ART);
        const unsigned *p = b ? (const unsigned *)bitmap_lock_buffer_for_read(b) : (const unsigned *)0;
        if (p) {
            memcpy(out, p, LSR_ART * LSR_ART * 4);
            bitmap_unlock_buffer(b);
        }
        if (b) bitmap_destroy(b);
        if (p) return 2;
    } else if (cc_decode(win, "albumcover_s", 1, LSR_ART, 1, out))
        return 2;
    return 0;
}

/* ---------------------------------------------------------------------------
 * The Listening Stats card on Home (docs/modules/listens.md "Home card"): a section of the menu's Home instance (tools/pod_ui.py lsweek: pod_lsweek, by default after the Recently Played shelf (Settings > Home Screen > Sections orders it), hidden and insensitive),
 * "Last 7 Days" (pod_lw_cap) over the last seven days' total (pod_lw_total, bold), seven day bars and the chevron, one BHC_W x LHC_H card bitmap (tools/lspage_model.py home_card) and the shared chevron blitted in the section's
 * EVT_BEFORE_PAINT. A tap on the card opens the Listening Stats page (on Week, this week). Shown while Settings > Home Screen > Sections > Listening Stats (LSHOME_FILE) is on and the history has a listen, whether recording is on or off.
 *
 * The week's numbers are kept in memory across Home windows (lhc_cache: the day they were read for, the total, the listens, the seven days, and listens_writes() at the load's start). Home's start and each return
 * to the front load them again only when the ledger moved (listens_writes) or the day changed: on a worker thread (ls_stats_load, its 176 KB freed by the reader; the ~20 KB result calloc'd by the worker and
 * freed after the copy), started from the section's LHC_MS timer, never on the UI thread, and the timer takes it when done. The job is shared as the page's (two references, the last frees it), so a worker that
 * outlives Home frees its own and touches nothing else. The card shows the cache until a newer load lands; a cache of another seven days is not shown.
 */
struct lhc_job {
    volatile int done; /* set by the worker, last */
    int refs, rc;
    unsigned seen; /* listens_writes() when it started */
    long day, first; /* today when it started; the window's first day (today - 6) */
    unsigned secs, plays, day_secs[7];
    int earlier; /* a listen before the window (LSS_EARLIER) */
};

static struct {
    void *win;
    unsigned timer;
    struct lhc_job *job;
    int fg, on, shown;
} lhc __attribute__((section(".scratch")));

static struct {
    int valid;
    unsigned seen;
    long day, first;
    unsigned secs, plays, day_secs[7];
    int earlier;
} lhc_cache __attribute__((section(".scratch")));

int lshome_setting(void) { return set_read(LSHOME_FILE, '1') != '0'; }

int lshome_toggle(void) {
    int next = !lshome_setting();
    return home_write_atomic(LSHOME_FILE, next ? "1\n" : "0\n") == 0 ? next : -1;
}

static void lhc_release(struct lhc_job *j) {
    if (j && __sync_sub_and_fetch(&j->refs, 1) == 0) free(j);
}

static void *lhc_work(void *arg) {
    struct lhc_job *j = arg;
    struct ls_stats *s = calloc(1, sizeof *s);
    j->rc = s ? ls_stats_load(LSS_LAST7, j->day, s) : -1;
    if (s && !j->rc) {
        j->first = s->first, j->secs = s->secs, j->plays = s->plays, j->earlier = s->flags & LSS_EARLIER;
        memcpy(j->day_secs, s->day_secs, sizeof j->day_secs);
    }
    free(s);
    __sync_synchronize();
    j->done = 1;
    lhc_release(j);
    return (void *)0;
}

/* The card is wanted at all: its own switch on (the recording switch does not hide it: the listens already kept stay in reach). */
static int lhc_wanted(void) { return lhc.on; }

/* The cache is stale: none, the ledger written since, or another day. */
static int lhc_stale(void) {
    return !lhc_cache.valid || lhc_cache.seen != listens_writes() || lhc_cache.day != ls_stats_today();
}

/* The section as the switches and the cache say: shown with the last 7 days' numbers once the history has a listen (in them, or before them: an empty window shows 0 min with a stub a day). */
static void lhc_apply(void) {
    int days, want;
    want = lhc_wanted() && lhc_cache.valid && (lhc_cache.plays > 0 || lhc_cache.earlier) &&
           lhc_cache.first == ls_stats_period(LSS_LAST7, ls_stats_today(), &days);
    lhc.shown = want;
    lvhome_changed();
}

void lshome_home(lve_model *m) {
    static char total[48] __attribute__((section(".scratch")));
    m->stats = lhc.shown != 0;
    if (!m->stats) return;
    lsp_dur(total, sizeof total, lhc_cache.secs);
    m->stats_head = TR("Stats");
    m->stats_cap = TR("Last 7 Days");
    m->stats_total = total;
    memcpy(m->stats_days, lhc_cache.day_secs, sizeof m->stats_days);
}

/* A load on a worker; 0 when none could start. */
static int lhc_spawn(void) {
    unsigned long tid;
    struct lhc_job *j = calloc(1, sizeof *j);
    if (!j) return 0;
    j->refs = 2, j->seen = listens_writes(), j->day = ls_stats_today();
    if (pthread_create(&tid, (const void *)0, lhc_work, j)) {
        free(j);
        return 0;
    }
    pthread_detach(tid);
    lhc.job = j;
    return 1;
}

/* The timer: with no load running, one starts when the card is wanted and the cache stale (Home in front); a running one is taken when done. */
static int lhc_tick(const void *timer) {
    struct lhc_job *j = lhc.job;
    (void)timer;
    if (!lhc.win) {
        lhc.timer = 0;
        return RET_OK;
    }
    if (!j) {
        if (lhc.fg && lhc_wanted() && lhc_stale() && lhc_spawn()) return RET_REPEAT;
        lhc.timer = 0;
        return RET_OK;
    }
    if (!j->done) return RET_REPEAT;
    __sync_synchronize();
    lhc.job = (struct lhc_job *)0;
    lhc.timer = 0;
    if (!j->rc) {
        lhc_cache.valid = 1, lhc_cache.seen = j->seen, lhc_cache.day = j->day, lhc_cache.first = j->first;
        lhc_cache.secs = j->secs, lhc_cache.plays = j->plays, lhc_cache.earlier = j->earlier;
        memcpy(lhc_cache.day_secs, j->day_secs, sizeof lhc_cache.day_secs);
    } else
        lhc_cache.valid = 0; /* no card, the kill switch, no memory: hidden; the next return to the front tries again */
    lhc_release(j);
    if (lhc.fg) lhc_apply();
    return RET_OK;
}

static void lhc_kick(void) {
    if (!lhc.timer && lhc.win && lhc.fg && lhc_wanted() && (lhc.job || lhc_stale()))
        lhc.timer = timer_add(lhc_tick, (void *)0, LHC_MS);
}

static void lhc_stop(void) {
    m1_timer_stop(&lhc.timer);
    lhc_release(lhc.job); /* a load still running is its worker's now */
    memset(&lhc, 0, sizeof lhc); /* (the cache stays for the next Home) */
}

static int lhc_on_destroy(void *ctx, void *e) {
    (void)e;
    if (ctx == lhc.win) lhc_stop(); /* an earlier window's end leaves the new one alone */
    return RET_OK;
}

static int lhc_on_background(void *ctx, void *e) {
    (void)e;
    if (!lhc.win || ctx != lhc.win) return RET_OK;
    lhc.fg = 0;
    return RET_OK;
}

/* Home in front again: the switch read again, the cache shown, a load when it is stale. */
static int lhc_on_foreground(void *ctx, void *e) {
    (void)e;
    if (!lhc.win || ctx != lhc.win) return RET_OK;
    lhc.fg = 1;
    lhc.on = lshome_setting();
    lhc_apply();
    lhc_kick();
    return RET_OK;
}

/* Home is up (patch/lvhome.c): the cache shown at once, a load from the timer when it is stale. */
void lshome_start(void *win) {
    if (!win) return;
    if (lhc.win) lhc_stop(); /* an earlier window that never said it was gone */
    lhc.win = win;
    lhc.fg = 1;
    if (!widget_on(win, EVT_DESTROY, lhc_on_destroy, win) ||
        !widget_on(win, EVT_WINDOW_TO_BG, lhc_on_background, win) ||
        !widget_on(win, EVT_WINDOW_TO_FG, lhc_on_foreground, win)) {
        lhc_stop();
        return;
    }
    lhc.on = lshome_setting();
    lhc_apply();
    lhc_kick();
}
