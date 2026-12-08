/* M1+ Music Listening Stats page: the Listening Stats card of Home, a calendar week's or month's totals, a bar a day and the top song, artist and album, and behind a Most Played row the whole ranking (the ranking page
 * after it; docs/modules/listens.md "Page"), and the Listening Stats card on Home (the last part of this file, "Home card").
 *
 * Copyright (c) 2026 Xin. MIT licence (see LICENSE).
 *
 * The page (tools/pod_pages.py LISTENS_PAGE) is the head (pod_lshead: Week | Month, the period stepper, the total, the counts and the difference), the chart card (pod_lschart), two notes for an empty period (under its chart of stubs; pod_note0 a week, pod_note1 a
 * month), Most Played (pod_sec0) and its three rows (pod_lsrow0..2: song, artist, album); the recording switch is on Settings > Library, not here. lspage_show (m1plus.c page_refresh: as the page opens and each time it is back in front) loads the period shown again.
 *
 * The load (ls_stats_load, some 100 ms on the card) runs on a worker thread the page starts, one a load: a job (the struct ls_stats and the paths of the top song's and album's lines) shared by the page and the worker, each holding a
 * reference; the last to let go frees it, so a page closed under a running load touches nothing of it again and the worker frees it when it ends. The worker touches no widget. A 100 ms timer of the page looks for the job's end;
 * a job that is no longer the page's newest (its generation) is dropped. Until a job lands the page shows the loading state: the layout as it was, the period's name, no numbers, both arrows dim.
 *
 * The control is m1_segmented painted in the head's EVT_BEFORE_PAINT with the stepper's chevrons (m1_make_chevron, the left one mirrored; #3A3A3C when the arrow cannot move). The chart card and the rows are bitmaps painted into
 * views the width of the list (as patch/bhpage.c): tools/lspage_model.py is the model test/pod/lspage.py compares them with. The head paints the total itself on one baseline (LSH_BASE); a week's chart takes a hold: the bar under the finger is selected while it is down (lsp_chart_down / _move / _up); a month's takes no touch. A row and the Home card show the pressed card fill while a finger is on them. A row's art is decoded on the UI thread as the job lands: the song's and the album's from the cover cache
 * (cc_key_of the line's artist and album, else the library album of that name), the artist's photo (ap_lookup, the Artists page's -44 file, cut to a circle) or its placeholder.
 */
#include "offsets.inc"
#include "stock.h"
#include "common.h"
#include "i18n.h"
#include "entries.h"
#include "home.h"
#include "grid.h"
#include "azlist.h"
#include "peqpage.h"
#include "lyrics.h"
#include "durations.h"
#include "podcasts.h"
#include "covercache.h"
#include "artistphoto.h"
#include "lsstats.h"
#include "listens.h"
#include "scrobble.h"
#include "artists.h"
#include "albums.h"
#include "coverflow.h"

#define LSP_MS 100 /* the timer that looks for the job's end */
#define LSP_PATH 512
#define LSP_CARD_GREY 28
#define LSP_HAIR 51 /* a row's hairline (#333333) */
#define LSP_DIM 0x3c3a3au /* an arrow that cannot move, a day without a listen: #3A3A3C (r, g, b bytes) */
#define LSP_PRESS_GREY \
    44 /* a pressed card row: RAISED #2C2C2E (the Settings cards' pressed piece; patch/lupick.c LP_PRESS_RGB), blue 2 above */

enum { I_NOTE_W, I_NOTE_M, I_SEC, I_ROW0, I_ROW1, I_ROW2, I_CHART, I_COUNT };

struct lsp_job {
    volatile int done; /* set by the worker, last */
    int refs; /* the page's and the worker's: the last to let go frees it */
    unsigned gen;
    int kind, rc, has[3];
    long day;
    char path[3][LSP_PATH]; /* the top song's and album's lines' paths (has[k]); none for the artist */
    struct ls_stats st;
};

static struct {
    void *win, *head, *item[I_COUNT];
    void *son, *soff, *period, *num[2], *unit[2], *sub, *delta, *cap, *avg, *dlab[7], *name[3], *time[3];
    void *chart, *row[3], *chev[2]; /* the bitmaps: the chart card, the rows, the stepper's chevrons (left, right) */
    unsigned wl[2][24]; /* "Week", "Month" as wide chars, and their lengths */
    int wn[2];
    int kind, earlier, later;
    long day; /* a day of the period shown (the stepper moves it by ls_stats_step) */
    unsigned gen, timer;
    struct lsp_job *job, *cur; /* the load running, the one shown */
    m1_tap_t tap;
    int down; /* the head's pressed zone + 1 (1, 2 a segment, 3 back, 4 forward), a row's + 5 (the row drawn pressed) */
    int sel; /* the chart's selected day, -1 none */
    int cdown, chold,
        cx; /* a touch on a week's chart: down (with data), the selection live (held or slid sideways), the finger's x in the chart */
    unsigned hold; /* the hold timer: the selection starts LSP_HOLD_MS after the press */
    void *title, *sv,
        *fade; /* the navbar's small title, the scroll view, the fade under the bar (the large title's collapse) */
    int title_on, noscroll;
    unsigned tot
        [4]
        [12]; /* the total's runs as wide chars (a number, its unit, a number, its unit), their lengths, x and widths */
    int tn[4], tx[4], tw[4];
    int rtop[3], rbot[3],
        rart[3]; /* each row's card corners and its art (lsp_art's result), for a bake again (pressed, released) */
    unsigned *arts; /* the rows' art, LSR_ART px square each (heap, the window's) */
} lsp __attribute__((section(".scratch")));

static void lsp_release(struct lsp_job *j) {
    if (j && __sync_sub_and_fetch(&j->refs, 1) == 0) free(j);
}

static void *lsp_work(void *arg) {
    struct lsp_job *j = arg;
    int k;
    j->rc = ls_stats_load(j->kind, j->day, &j->st);
    for (k = LSS_SONG; k <= LSS_ALBUM; k += LSS_ALBUM - LSS_SONG)
        if (!j->rc && j->st.n[k] > 0) {
            int cue;
            j->has[k] = !ls_stats_path(&j->st.top[k][0], j->path[k], LSP_PATH, &cue);
        }
    __sync_synchronize();
    j->done = 1;
    lsp_release(j);
    return (void *)0;
}

/* The period's first day and length for the page's kind and day. */
static long lsp_period(int *days) { return ls_stats_period(lsp.kind, lsp.day, days); }

/* ---------------------------------------------------------------------------
 * The texts
 */
/* "4 h 18 min", "2 h", "45 min": rounded to the minute (patch/bhpage.c's). */
static void lsp_dur(char *out, unsigned size, unsigned secs) {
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

static const char *lsp_pd(const char *f);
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
static void lsp_name(char *out, unsigned size, int kind, long first, int days) {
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
static void lsp_dayname(char *out, unsigned size, long day) {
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

/* The first "%d" of f, 0 when none. */
static const char *lsp_pd(const char *f) {
    for (; *f; ++f)
        if (f[0] == '%' && f[1] == 'd') return f;
    return (const char *)0;
}

static void lsp_text(void *w, const char *s) {
    if (w) widget_set_text_utf8(w, s);
}

static int lsp_tw(void *w, const char *s) { return w && *s ? m1_text_wn(w, 0, s, strlen(s)) : 0; }

/* The total: the numbers bold, the units grey, from LSH_X ("9 h 53 min": the translated "%d h %d min" cut at its %d's; "45 min"). secs < 0: none (loading). The runs are kept as wide chars with their x and widths (measured
 * in their style labels, the numbers' face set by ly_title_face) and painted by the head on one baseline (lsp_on_head_paint); the labels only carry the styles. */
static void lsp_total(long secs) {
    char num[2][12], unit[2][24];
    const char *f;
    unsigned m = secs < 0 ? 0 : ((unsigned)secs + 30) / 60;
    int n = 0, k, x = LSH_X;
    if (secs >= 0) {
        f = TR(m >= 60 ? "%d h %d min" : "%d min");
        while (n < 2 && (f = lsp_pd(f)) != (const char *)0) {
            unsigned b, e;
            f += 2;
            for (b = 0; f[b] == ' '; ++b) {
            }
            for (e = b; f[e] && !(f[e] == '%' && f[e + 1] == 'd'); ++e) {
            }
            k = (int)e;
            while (k > (int)b && f[k - 1] == ' ') --k;
            lsp_cpy(unit[n], sizeof unit[n], f + b, (unsigned)(k - (int)b));
            if (m >= 60)
                snprintf(num[n], sizeof num[n], n ? "%02d" : "%d", (int)(n ? m % 60 : m / 60));
            else
                snprintf(num[n], sizeof num[n], "%d", (int)m);
            ++n;
        }
    }
    for (k = 0; k < 4; ++k) {
        const char *t = k & 1 ? unit[k / 2] : num[k / 2];
        void *st = k & 1 ? lsp.unit[k / 2] : lsp.num[k / 2];
        lsp.tn[k] = 0;
        if (k / 2 >= n) continue;
        if (!(k & 1)) ly_title_face(st, t);
        tk_utf8_to_utf16_ex(t, strlen(t), lsp.tot[k], 11);
        while (lsp.tn[k] < 11 && lsp.tot[k][lsp.tn[k]]) ++lsp.tn[k];
        lsp.tx[k] = x;
        lsp.tw[k] = lsp_tw(st, t) + 2;
        x += lsp.tw[k] + (k & 1 ? LSH_UNIT_GAP : LSH_NUM_GAP);
    }
    widget_invalidate_force(lsp.head, (void *)0);
}

/* "96 plays · 41 songs · 17 artists". */
static void lsp_counts(const struct ls_stats *s) {
    char a[32], b[32], c[32], line[112];
    m1_fmt(a, sizeof a, TR(s->plays == 1 ? "%d play" : "%d plays"), (int)s->plays);
    m1_fmt(b, sizeof b, TR(s->songs == 1 ? "%d song" : "%d songs"), (int)s->songs);
    m1_fmt(c, sizeof c, TR(s->artists == 1 ? "%d artist" : "%d artists"), (int)s->artists);
    snprintf(line, sizeof line, "%s \xc2\xb7 %s \xc2\xb7 %s", a, b, c);
    lsp_text(lsp.sub, line);
}

/* "1 h 20 min more than the week before", "… less than …", "The same as …" (to the minute); nothing when the period before has no listen. */
static void lsp_delta(const struct ls_stats *s) {
    char d[32], line[112];
    int week = s->kind == LSS_WEEK;
    unsigned diff = s->secs > s->prev_secs ? s->secs - s->prev_secs : s->prev_secs - s->secs;
    line[0] = 0;
    if (s->prev_plays && (diff + 30) / 60 == 0)
        snprintf(line, sizeof line, "%s", TR(week ? "The same as the week before" : "The same as the month before"));
    else if (s->prev_plays) {
        lsp_dur(d, sizeof d, diff);
        dur_subst(line, sizeof line,
                  TR(s->secs > s->prev_secs
                         ? (week ? "%s more than the week before" : "%s more than the month before")
                         : (week ? "%s less than the week before" : "%s less than the month before")),
                  0, d, (const char *)0);
    }
    lsp_text(lsp.delta, line);
}

/* ---------------------------------------------------------------------------
 * The bitmaps (tools/lspage_model.py)
 */
static unsigned lsp_px(unsigned a, unsigned r, unsigned g, unsigned b) { return a << 24 | b << 16 | g << 8 | r; }

static double lsp_clamp(double v, double lo, double hi) { return v < lo ? lo : v > hi ? hi : v; }

/* The coverage of the pixel (x, y) by the rounded rectangle x0, y0, w, h of radius r (patch/bhpage.c bhp_cover). */
static double lsp_cover(int x, int y, int x0, int y0, int w, int h, int r) {
    double cx = lsp_clamp(x + 0.5, x0 + r, x0 + w - r), cy = lsp_clamp(y + 0.5, y0 + r, y0 + h - r), dx = x + 0.5 - cx,
           dy = y + 0.5 - cy;
    return lsp_clamp(r - __builtin_sqrt(dx * dx + dy * dy) + 0.5, 0, 1);
}

/* The colour rgb (r, g, b bytes of a word) over the opaque pixel p with coverage a. */
static void lsp_blend(unsigned *p, unsigned rgb, double a) {
    unsigned o = *p, r, g, b;
    if (a <= 0) return;
    r = (unsigned)((rgb & 255) * a + (o & 255) * (1 - a) + 0.5);
    g = (unsigned)((rgb >> 8 & 255) * a + (o >> 8 & 255) * (1 - a) + 0.5);
    b = (unsigned)((rgb >> 16 & 255) * a + (o >> 16 & 255) * (1 - a) + 0.5);
    *p = lsp_px(255, r, g, b);
}

/* The card in a BHC_W x h bitmap: its fill (down: the pressed fill), BHC_R corners in the alpha at the top (top) and at the bottom (bot). */
static void lsp_card(unsigned *px, int h, int top, int bot, int down) {
    int x, y;
    for (y = 0; y < h; ++y)
        for (x = 0; x < BHC_W; ++x) {
            double a = 1;
            if ((x < BHC_R || x >= BHC_W - BHC_R) && ((top && y < BHC_R) || (bot && y >= h - BHC_R))) {
                double dx = x + 0.5 - (x < BHC_R ? BHC_R : BHC_W - BHC_R),
                       dy = y + 0.5 - (y < BHC_R ? BHC_R : h - BHC_R);
                a = lsp_clamp(BHC_R - __builtin_sqrt(dx * dx + dy * dy) + 0.5, 0, 1);
            }
            px[y * BHC_W + x] =
                down ? lsp_px((unsigned)(a * 255 + 0.5), LSP_PRESS_GREY, LSP_PRESS_GREY, LSP_PRESS_GREY + 2)
                     : tb_cpx(LSP_CARD_GREY, a);
        }
}

/* The x of the first bar in the card, the bars' width and pitch of a period of days. */
static int lsp_bars(int days, int *bw, int *pitch) {
    *bw = days == 7 ? LSC_WBAR : LSC_MBAR, *pitch = days == 7 ? LSC_WPITCH : LSC_MPITCH;
    return (BHC_W - ((days - 1) * *pitch + *bw)) / 2;
}

/* The highlighted bar's colour (r, g, b bytes): the accent fill, white under Neutral (tb_acc, the EQ parts' rule; read at each bake, so a change shows at the next one). */
static unsigned lsp_hot(void) {
    unsigned a = tb_acc();
    return a ? a & 0xffffffu : 0xffffffu;
}

/* n day bars into a BHC_W wide card: from x x0 (bw wide, pitch apart, radius r) up from py0 + ph, the tallest ph; bar hot (-1: the most heard day, the first of equal ones) in the hot colour, the others grey, a day
 * without a listen a LSC_STUB px stub (#3A3A3C, or the hot colour when it is the hot one). */
static void lsp_daybars(unsigned *px, const unsigned *v, int n, int x0, int bw, int pitch, int r, int py0, int ph,
                        int hot) {
    int i, x, y, most = -1;
    unsigned top = 0, hc = lsp_hot();
    for (i = 0; i < n; ++i)
        if (v[i] > top) top = v[i], most = i;
    if (hot < 0) hot = most;
    for (i = 0; i < n; ++i) {
        unsigned c = i == hot ? hc : !v[i] ? LSP_DIM : LSC_BAR_RGB * 0x010101u;
        int h = v[i] ? (int)((ph * v[i] + top / 2) / top) : LSC_STUB, bx = x0 + i * pitch, rr;
        if (h < LSC_STUB) h = LSC_STUB;
        rr = r < h / 2 ? r : h / 2;
        for (y = py0 + ph - h; y < py0 + ph; ++y)
            for (x = bx; x < bx + bw; ++x)
                lsp_blend(&px[y * BHC_W + x], c, lsp_cover(x, y, bx, py0 + ph - h, bw, h, rr));
    }
}

/* The chart: the card, and with data one bar a day (the most heard day in the hot colour, or with a selected day sel >= 0 that day and the others grey; a day without a listen a stub). */
static void lsp_chart(unsigned *px, const struct ls_stats *s, int days, int sel) {
    int bw, pitch, x0 = lsp_bars(days, &bw, &pitch);
    lsp_card(px, LSC_H, 1, 1, 0);
    if (s) lsp_daybars(px, s->day_secs, days, x0, bw, pitch, days == 7 ? LSC_WR : LSC_MR, LSC_PY0, LSC_PH, sel);
}

/* Row k's slice of the card: corners where it is the first (lsp.rtop) or last (lsp.rbot) row shown, the pressed fill while the finger is on it, the hairline unless it is the last, and its art (lsp.arts, LSR_ART px
 * square, its alpha used) when it has one: rounded (radius LSR_ART_R) or, for the artist, as its alpha cuts it. */
static void lsp_rowcard(unsigned *px, int k) {
    int x, y, bot = lsp.rbot[k];
    const unsigned *art = lsp.arts + k * LSR_ART * LSR_ART;
    lsp_card(px, LSR_H, lsp.rtop[k], bot, lsp.down == k + 5);
    if (!bot)
        for (x = LSR_HAIR_X; x < BHC_W; ++x) px[(LSR_H - 1) * BHC_W + x] = lsp_px(255, LSP_HAIR, LSP_HAIR, LSP_HAIR);
    if (!lsp.rart[k] || !lsp.arts) return;
    for (y = 0; y < LSR_ART; ++y)
        for (x = 0; x < LSR_ART; ++x) {
            unsigned a = art[y * LSR_ART + x];
            double k2 = (a >> 24) / 255.0;
            if (k != LSS_ARTIST) k2 *= lsp_cover(x, y, 0, 0, LSR_ART, LSR_ART, LSR_ART_R);
            lsp_blend(&px[(LSR_ART_Y + y) * BHC_W + LSR_ART_X + x], a & 0xffffffu, k2);
        }
}

/* The bitmap *b (w x h) locked for writing, made the first time; 0 with no memory. */
static unsigned *lsp_lock(void **b, int w, int h) {
    unsigned *px;
    void *n = *b ? *b : bitmap_create_ex(w, h, w * 4, BITMAP_RGBA8888);
    if (!n) return (unsigned *)0;
    px = (unsigned *)bitmap_lock_buffer_for_write(n);
    if (!px || bitmap_get_line_length(n) != (unsigned)(w * 4)) {
        if (px) bitmap_unlock_buffer(n);
        if (!*b) bitmap_destroy(n);
        return (unsigned *)0;
    }
    *b = n;
    return px;
}

/* Row k's bitmap baked again (its art kept in lsp.arts) and repainted. */
static void lsp_bake_row(int k) {
    unsigned *px = lsp_lock(&lsp.row[k], BHC_W, LSR_H);
    if (px) {
        lsp_rowcard(px, k);
        bitmap_unlock_buffer(lsp.row[k]);
    }
    widget_invalidate_force(lsp.item[I_ROW0 + k], (void *)0);
}

/* The pressed zone (lsp.down) set to down: a row that gains or loses the press is baked again in its pressed or rest fill. */
static void lsp_press(int down) {
    int was = lsp.down;
    lsp.down = down;
    if (was == down) return;
    if (was >= 5) lsp_bake_row(was - 5);
    if (down >= 5) lsp_bake_row(down - 5);
}

/* The stepper's chevrons: grey, or #3A3A3C for an arrow that cannot move (their alpha kept). */
static void lsp_chevrons(void) {
    int k, i;
    for (k = 0; k < 2; ++k) {
        unsigned *px, c = (k ? lsp.later : lsp.earlier) ? POD_CHEV_RGB : LSP_DIM;
        if (!lsp.chev[k]) continue;
        px = (unsigned *)bitmap_lock_buffer_for_write(lsp.chev[k]);
        if (!px) continue;
        for (i = 0; i < POD_CHEV_W * POD_CHEV_H; ++i) px[i] = (px[i] & 0xff000000u) | (c & 0xffffffu);
        bitmap_unlock_buffer(lsp.chev[k]);
    }
    widget_invalidate_force(lsp.head, (void *)0);
}

/* The art of ranking entry r of kind k into out (LSR_ART px square) from the cover cache (a song's album from its line's path, NULL: none) or the artist's photo (cut to a circle); 1 when there is one (else the placeholder: 2; 0
 * none). The UI thread (the window win decodes), never on paint. */
static int lsp_art(void *win, const struct ls_rank *r, int k, const char *path, unsigned *out) {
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

/* The art of row k (the first of its ranking) into its place in lsp.arts; 0 without that buffer. */
static int lsp_find_art(const struct lsp_job *j, int k) {
    if (!lsp.arts) return 0;
    return lsp_art(lsp.win, &j->st.top[k][0], k, j->has[k] ? j->path[k] : (const char *)0,
                   lsp.arts + k * LSR_ART * LSR_ART);
}

/* ---------------------------------------------------------------------------
 * The states
 */
static void lsp_show(int i, int on) {
    if ((i >= I_ROW0 && i <= I_ROW2) || i == I_CHART)
        m1_show(lsp.item[i], on); /* a row and the chart take the touch: hidden, out of the hit test */
    else
        widget_set_visible(lsp.item[i], on, 0);
}

/* The day labels under the bars: a week's weekdays, a month's 1, 8, 15, 22, 29. */
static void lsp_days(long first, int days) {
    int week = days == 7, bw = week ? LSC_WBAR : LSC_MBAR, pitch = week ? LSC_WPITCH : LSC_MPITCH,
        x0 = BHC_X + (BHC_W - ((days - 1) * pitch + bw)) / 2, k;
    char buf[8];
    for (k = 0; k < 7; ++k) {
        int i = week ? k : 7 * k;
        if (!week && (k > 4 || i >= days)) {
            lsp_text(lsp.dlab[k], "");
            continue;
        }
        if (week)
            snprintf(buf, sizeof buf, "%s", TR(lsp_wday[(first + 4 + k) % 7]));
        else
            snprintf(buf, sizeof buf, "%d", i + 1);
        lsp_text(lsp.dlab[k], buf);
        widget_move(lsp.dlab[k], x0 + i * pitch + bw / 2 - 18, LSC_LAB_CY - 9);
    }
}

/* The chart card for s (NULL: the card alone) and the selected day lsp.sel: its header line ("Daily average" and the period's seconds over its days; with a day selected that day's date and its time heard) and the bitmap. */
static void lsp_chart_show(const struct ls_stats *s, long first, int days) {
    char buf[64];
    unsigned *px;
    if (s && lsp.sel >= 0 && lsp.sel < days) {
        lsp_dayname(buf, sizeof buf, first + lsp.sel);
        lsp_text(lsp.cap, buf);
        lsp_dur(buf, sizeof buf, s->day_secs[lsp.sel]);
    } else {
        lsp.sel = -1;
        lsp_text(lsp.cap, TR("Daily average"));
        buf[0] = 0;
        if (s) lsp_dur(buf, sizeof buf, (s->secs + days / 2) / days);
    }
    lsp_text(lsp.avg, buf);
    if ((px = lsp_lock(&lsp.chart, BHC_W, LSC_H)) != (unsigned *)0) {
        lsp_chart(px, s, days, lsp.sel);
        bitmap_unlock_buffer(lsp.chart);
    }
    widget_invalidate_force(lsp.item[I_CHART], (void *)0);
}

/* The shown period's stats when it has a listen (the chart has bars), else NULL. */
static const struct ls_stats *lsp_shown(void) {
    return lsp.cur && !lsp.cur->rc && lsp.cur->st.plays ? &lsp.cur->st : (const struct ls_stats *)0;
}

/* The day of a week's bar under the chart's x (item coordinates): the nearest, each bar owning its pitch; any x (beside the bars: the first or the last). */
static int lsp_bar_at(int x) {
    int bw, pitch, t = x - BHC_X - lsp_bars(7, &bw, &pitch) + (pitch - bw) / 2, i = t < 0 ? 0 : t / pitch;
    return i > 6 ? 6 : i;
}

/* The selected day i (-1 none): the header line and the chart bitmap again. */
static void lsp_select(int i) {
    int days;
    long first = lsp_period(&days);
    if (i == lsp.sel) return;
    lsp.sel = i;
    lsp_chart_show(lsp_shown(), first, days);
}

/* The page for the period shown: s NULL while it loads (the layout kept, no numbers, both arrows dim). */
static void lsp_render(const struct lsp_job *j) {
    const struct ls_stats *s = j && !j->rc ? &j->st : (const struct ls_stats *)0;
    char buf[64];
    int days, k, n = 0, shown[3], last = -1, empty = j && (!s || !s->plays);
    long first = lsp_period(&days);
    lsp_name(buf, sizeof buf, lsp.kind, first, days);
    lsp_text(lsp.period, buf);
    lsp.earlier = s && (s->flags & LSS_EARLIER);
    lsp.later = s && (s->flags & LSS_LATER) && ls_stats_step(lsp.kind, lsp.day, 1) <= ls_stats_today();
    lsp_chevrons();
    lsp_total(j ? (long)(s ? s->secs : 0) : -1);
    if (s && s->plays)
        lsp_counts(s);
    else
        lsp_text(lsp.sub, "");
    if (s)
        lsp_delta(s);
    else
        lsp_text(lsp.delta, "");
    lsp_show(I_NOTE_W, empty && lsp.kind == LSS_WEEK);
    lsp_show(I_NOTE_M, empty && lsp.kind == LSS_MONTH);
    lsp_show(I_CHART, 1); /* an empty period keeps its chart: a stub a day, its note under it */
    lsp_days(first, days);
    lsp_chart_show(s, first, days);
    if (!j) { /* loading: the rows as they were, without their texts and art */
        for (k = 0; k < 3; ++k) shown[k] = widget_get_visible(lsp.item[I_ROW0 + k]);
    } else
        for (k = 0; k < 3; ++k) shown[k] = s && s->plays && s->n[k] > 0;
    for (k = 0; k < 3; ++k)
        if (shown[k]) last = k, ++n;
    lsp_show(I_SEC, n > 0);
    for (k = 0; k < 3; ++k) {
        int first_row = 1, i;
        lsp_show(I_ROW0 + k, shown[k]);
        if (!shown[k]) continue;
        for (i = 0; i < k; ++i)
            if (shown[i]) first_row = 0;
        lsp.rtop[k] = first_row, lsp.rbot[k] = k == last, lsp.rart[k] = 0;
        lsp_text(lsp.name[k], "");
        lsp_text(lsp.time[k], "");
        if (s) {
            int room;
            if (k == LSS_SONG) /* the songs rank by plays */
                m1_fmt(buf, sizeof buf, TR(s->top[k][0].plays == 1 ? "%d play" : "%d plays"), (int)s->top[k][0].plays);
            else
                lsp_dur(buf, sizeof buf, s->top[k][0].secs);
            lsp_text(lsp.time[k], buf);
            room = LSR_TIME_R - lsp_tw(lsp.time[k], buf) - 12 - LSR_TEXT_X;
            m1_fit(lsp.name[k], s->top[k][0].name, room);
            lsp.rart[k] = lsp_find_art(j, k);
        }
        lsp_bake_row(k);
    }
}

static void lsp_open_rank(int kind); /* the ranking page (below) */

/* ---------------------------------------------------------------------------
 * The load
 */
static int lsp_tick(const void *timer) {
    struct lsp_job *j = lsp.job;
    (void)timer;
    if (!lsp.win || !j) {
        lsp.timer = 0;
        return RET_OK;
    }
    if (!j->done) return RET_REPEAT;
    __sync_synchronize();
    lsp.job = (struct lsp_job *)0;
    lsp.timer = 0;
    if (j->gen != lsp.gen) { /* (never: a newer load replaces lsp.job) */
        lsp_release(j);
        return RET_OK;
    }
    lsp_release(lsp.cur);
    lsp.cur = j;
    lsp_render(j);
    return RET_OK;
}

/* A load of the period shown: the loading state, then the worker; an older load still running is let go (its worker frees it). */
static void lsp_start(void) {
    struct lsp_job *j;
    unsigned long tid;
    lsp_release(lsp.job);
    lsp.job = (struct lsp_job *)0;
    ++lsp.gen;
    m1_timer_stop(&lsp.hold);
    lsp.sel = -1, lsp.cdown = lsp.chold = 0; /* a new period, Week | Month or a reload: no day selected */
    lsp_render((const struct lsp_job *)0);
    j = calloc(1, sizeof *j);
    if (!j) return;
    j->refs = 2, j->gen = lsp.gen, j->kind = lsp.kind, j->day = lsp.day;
    if (pthread_create(&tid, (const void *)0, lsp_work, j)) { /* no worker: the page stays in its loading state */
        free(j);
        return;
    }
    pthread_detach(tid);
    lsp.job = j;
    if (!lsp.timer) lsp.timer = timer_add(lsp_tick, (void *)0, LSP_MS);
}

/* ---------------------------------------------------------------------------
 * The page
 */
static int lsp_on_head_paint(void *ctx, void *e) {
    void *canvas = e ? *(void **)((char *)e + EVENT_PAINT_CANVAS) : (void *)0;
    const unsigned *label[2];
    int k;
    (void)ctx;
    if (!lsp.win || !canvas) return RET_OK;
    label[0] = lsp.wl[0], label[1] = lsp.wl[1];
    m1_segmented(canvas, LSH_H, BHC_X, 0, BHC_W, LSH_SEG_H, 2, lsp.kind, lsp.son, lsp.soff, label, lsp.wn);
    for (k = 0; k < 2; ++k)
        if (lsp.chev[k])
            peq_blit(canvas, lsp.chev[k], POD_CHEV_W, POD_CHEV_H, k ? LSH_CHEV_R : LSH_CHEV_L,
                     LSH_STEP_CY - POD_CHEV_H / 2);
    for (
        k = 0; k < 4;
        ++k) { /* the total on LSH_BASE: each run's line box (its px high, so the middle alignment adds nothing) starts its ascent above the baseline */
        int rect[4], unit = k & 1;
        if (!lsp.tn[k]) continue;
        widget_prepare_text_style(unit ? lsp.unit[k / 2] : lsp.num[k / 2], canvas);
        rect[0] = lsp.tx[k], rect[1] = LSH_BASE - (unit ? LSH_UNIT_ASC : LSH_NUM_ASC), rect[2] = lsp.tw[k],
        rect[3] = unit ? LSH_UNIT_PX : LSH_NUM_PX;
        canvas_draw_text_in_rect(canvas, lsp.tot[k], (unsigned)lsp.tn[k], rect);
    }
    return RET_OK;
}

static int lsp_on_paint(void *ctx, void *e) {
    void *canvas = e ? *(void **)((char *)e + EVENT_PAINT_CANVAS) : (void *)0, *b;
    int k = (int)(long)ctx;
    if (!lsp.win || !canvas) return RET_OK;
    b = k < 3 ? lsp.row[k] : lsp.chart;
    if (b) peq_blit(canvas, b, BHC_W, k < 3 ? LSR_H : LSC_H, BHC_X, 0);
    return RET_OK;
}

/* The head's zone at pt: 1 Week, 2 Month, 3 back, 4 forward; 0 none (an arrow that cannot move is none). */
static int lsp_zone(const int *pt) {
    if (pt[1] >= 0 && pt[1] < LSH_SEG_H && pt[0] >= BHC_X && pt[0] < BHC_X + BHC_W)
        return pt[0] < BHC_X + BHC_W / 2 ? 1 : 2;
    if (pt[1] >= LSH_STEP_Y && pt[1] < LSH_STEP_Y + LSH_STEP_H) {
        if (pt[0] < 100 && lsp.earlier) return 3;
        if (pt[0] >= 220 && lsp.later) return 4;
    }
    return 0;
}

/* A press on the head (ctx 3) or on row ctx: a row shows its pressed fill until the release, an abort (the list's scroll takes the drag) or the page going to the background. */
static int lsp_on_down(void *ctx, void *e) {
    int pt[2], k = (int)(long)ctx;
    if (!e || !lsp.win) return RET_OK;
    if (k < 3)
        lsp_press(k + 5);
    else {
        grid_ev_local(lsp.head, e, pt);
        lsp_press(lsp_zone(pt));
    }
    m1_tap_at(&lsp.tap, e);
    return RET_OK;
}

static int lsp_on_abort(void *ctx, void *e) {
    (void)ctx;
    (void)e;
    if (lsp.win) lsp_press(0);
    return RET_OK;
}

static int lsp_on_up(void *ctx, void *e) {
    int pt[2], k = (int)(long)ctx, z = lsp.down;
    if (!lsp.win) return RET_OK;
    lsp_press(0);
    if (!z || !e || !lsp.win || !m1_tap_near(&lsp.tap, e)) return RET_OK;
    if (k < 3) {
        if (z == k + 5 && lsp.cur) lsp_open_rank(k);
        return RET_OK;
    }
    grid_ev_local(lsp.head, e, pt);
    if (lsp_zone(pt) != z) return RET_OK;
    if (z <= 2 &&
        z - 1 != lsp.kind) { /* the other kind: the period that holds today if the one shown does, else its first day */
        int days;
        long first = lsp_period(&days), today = ls_stats_today();
        lsp.day = today >= first && today < first + days ? today : first;
        lsp.kind = z - 1;
    } else if (z >= 3)
        lsp.day = ls_stats_step(lsp.kind, lsp.day, z == 3 ? -1 : 1);
    else
        return RET_OK;
    widget_invalidate_force(lsp.head, (void *)0);
    lsp_start();
    return RET_OK;
}

/* A week's chart takes a hold: LSP_HOLD_MS after the press (or at once on a sideways slide past SC_DRAG_PX) the bar under the finger is selected and follows it sideways; the release, an abort, a mostly
 * vertical move (the list's scroll) or the background clear it back to the period's overview. A month's chart takes no touch. */
static void lsp_chart_end(void) {
    m1_timer_stop(&lsp.hold);
    lsp.cdown = lsp.chold = 0;
    lsp_select(-1);
}

static int lsp_hold_tick(const void *timer) {
    (void)timer;
    lsp.hold = 0;
    if (lsp.win && lsp.cdown && !lsp.chold && lsp_shown()) {
        lsp.chold = 1;
        lsp_select(lsp_bar_at(lsp.cx));
    }
    return RET_OK;
}

static int lsp_chart_down(void *ctx, void *e) {
    int pt[2];
    (void)ctx;
    if (!lsp.win) return RET_OK;
    lsp_chart_end();
    if (!e || lsp.kind != LSS_WEEK || !lsp_shown()) return RET_OK;
    grid_ev_local(lsp.item[I_CHART], e, pt);
    m1_tap_at(&lsp.tap, e);
    lsp.cdown = 1, lsp.cx = pt[0];
    lsp.hold = timer_add(lsp_hold_tick, (void *)0, LSP_HOLD_MS);
    return RET_OK;
}

static int lsp_chart_move(void *ctx, void *e) {
    int pt[2], dx, dy;
    (void)ctx;
    if (!lsp.cdown || !e || !lsp.win) return RET_OK;
    dx = I(e, PE_X) - lsp.tap.x, dy = I(e, PE_Y) - lsp.tap.y;
    dx = dx < 0 ? -dx : dx, dy = dy < 0 ? -dy : dy;
    if (dy >= SC_DRAG_PX && dy >= dx) { /* the list's scroll */
        lsp_chart_end();
        return RET_OK;
    }
    grid_ev_local(lsp.item[I_CHART], e, pt);
    lsp.cx = pt[0];
    if (!lsp.chold && dx >= SC_DRAG_PX) {
        m1_timer_stop(&lsp.hold);
        lsp.chold = 1;
    }
    if (lsp.chold && lsp_shown()) lsp_select(lsp_bar_at(lsp.cx));
    return RET_OK;
}

static int lsp_chart_up(void *ctx, void *e) {
    (void)ctx;
    (void)e;
    if (lsp.win) lsp_chart_end();
    return RET_OK;
}

/* The page behind another: no row pressed, no day held. */
static int lsp_on_background(void *ctx, void *e) {
    (void)e;
    if (!lsp.win || ctx != lsp.win) return RET_OK;
    lsp_press(0);
    lsp_chart_end();
    return RET_OK;
}

/* The navbar's small title once the large one has scrolled away (m1_title_gone, the rule every large-title page shares); the fade shows while the list is scrolled. */
static void lsp_title_update(void) {
    int off = grid_sv_off(lsp.sv);
    m1_title_set(lsp.title, &lsp.title_on, lsp.noscroll || m1_title_gone(off, 0));
    if (lsp.fade) grid_fade(lsp.fade, off > 0);
}

static int lsp_on_scroll(void *ctx, void *e) {
    (void)ctx;
    (void)e;
    if (lsp.win) lsp_title_update();
    return RET_OK;
}

static int lsp_on_destroy(void *ctx, void *e) {
    int k;
    (void)e;
    if (ctx != lsp.win) return RET_OK;
    m1_timer_stop(&lsp.timer);
    m1_timer_stop(&lsp.hold);
    free(lsp.arts);
    lsp_release(lsp.job);
    lsp_release(lsp.cur);
    for (k = 0; k < 3; ++k)
        if (lsp.row[k]) bitmap_destroy(lsp.row[k]);
    for (k = 0; k < 2; ++k)
        if (lsp.chev[k]) bitmap_destroy(lsp.chev[k]);
    if (lsp.chart) bitmap_destroy(lsp.chart);
    memset(&lsp, 0, sizeof lsp);
    return RET_OK;
}

static void *lsp_find(void *win, const char *name) { return widget_lookup(win, name, 1); }

/* The left chevron: the right one mirrored. */
static void lsp_mirror(void *b) {
    unsigned *px = b ? (unsigned *)bitmap_lock_buffer_for_write(b) : (unsigned *)0;
    int x, y;
    if (!px) return;
    for (y = 0; y < POD_CHEV_H; ++y)
        for (x = 0; x < POD_CHEV_W / 2; ++x) {
            unsigned t = px[y * POD_CHEV_W + x];
            px[y * POD_CHEV_W + x] = px[y * POD_CHEV_W + POD_CHEV_W - 1 - x];
            px[y * POD_CHEV_W + POD_CHEV_W - 1 - x] = t;
        }
    bitmap_unlock_buffer(b);
}

/* The page's widgets, bound once a window; 0 when the asset is not ours. */
static int lsp_init(void *win) {
    static const char *const items[I_COUNT] = {"pod_note0",  "pod_note1",  "pod_sec0",   "pod_lsrow0",
                                               "pod_lsrow1", "pod_lsrow2", "pod_lschart"};
    char nm[16];
    int k;
    memset(&lsp, 0, sizeof lsp);
    for (k = 0; k < I_COUNT; ++k)
        if (!(lsp.item[k] = lsp_find(win, items[k]))) goto bad;
    lsp.head = lsp_find(win, "pod_lshead");
    lsp.son = lsp_find(win, "pod_ls_son");
    lsp.soff = lsp_find(win, "pod_ls_soff");
    lsp.period = lsp_find(win, "pod_ls_period");
    lsp.sub = lsp_find(win, "pod_ls_sub");
    lsp.delta = lsp_find(win, "pod_ls_delta");
    lsp.avg = lsp_find(win, "pod_lc_avg");
    lsp.cap = lsp_find(win, "pod_lc_cap");
    if (!lsp.head || !lsp.son || !lsp.soff || !lsp.period || !lsp.sub || !lsp.delta || !lsp.avg || !lsp.cap) goto bad;
    for (k = 0; k < 2; ++k) {
        snprintf(nm, sizeof nm, "pod_ls_n%d", k);
        lsp.num[k] = lsp_find(win, nm);
        snprintf(nm, sizeof nm, "pod_ls_u%d", k);
        if (!(lsp.unit[k] = lsp_find(win, nm)) || !lsp.num[k]) goto bad;
    }
    for (k = 0; k < 7; ++k) {
        snprintf(nm, sizeof nm, "pod_lc_d%d", k);
        if (!(lsp.dlab[k] = lsp_find(win, nm))) goto bad;
    }
    for (k = 0; k < 3; ++k) {
        snprintf(nm, sizeof nm, "pod_ls_m%d", k);
        lsp.name[k] = lsp_find(win, nm);
        snprintf(nm, sizeof nm, "pod_ls_t%d", k);
        if (!(lsp.time[k] = lsp_find(win, nm)) || !lsp.name[k]) goto bad;
    }
    lsp.win = win;
    lsp.kind = LSS_WEEK;
    lsp.day = ls_stats_today();
    lsp.sel = -1;
    for (k = 0; k < 2; ++k) {
        const char *t = TR(k ? "Month" : "Week");
        unsigned n = 0;
        while (t[n] && n < 4u * 23u) ++n;
        tk_utf8_to_utf16_ex(t, n, lsp.wl[k], 23);
        while (lsp.wn[k] < 23 && lsp.wl[k][lsp.wn[k]]) ++lsp.wn[k];
        lsp.chev[k] = m1_make_chevron();
    }
    lsp_mirror(lsp.chev[0]);
    widget_on(lsp.head, EVT_BEFORE_PAINT, lsp_on_head_paint, (void *)0);
    widget_on(lsp.head, EVT_POINTER_DOWN, lsp_on_down, (void *)3L);
    widget_on(lsp.head, EVT_POINTER_UP, lsp_on_up, (void *)3L);
    widget_on(lsp.item[I_CHART], EVT_BEFORE_PAINT, lsp_on_paint, (void *)3L);
    widget_on(lsp.item[I_CHART], EVT_POINTER_DOWN, lsp_chart_down, (void *)0);
    widget_on(lsp.item[I_CHART], EVT_POINTER_MOVE, lsp_chart_move, (void *)0);
    widget_on(lsp.item[I_CHART], EVT_POINTER_UP, lsp_chart_up, (void *)0);
    widget_on(lsp.item[I_CHART], EVT_POINTER_ABORT, lsp_chart_up, (void *)0);
    widget_on(lsp.head, EVT_POINTER_ABORT, lsp_on_abort, (void *)0);
    for (k = 0; k < 3; ++k) {
        widget_on(lsp.item[I_ROW0 + k], EVT_BEFORE_PAINT, lsp_on_paint, (void *)(long)k);
        widget_on(lsp.item[I_ROW0 + k], EVT_POINTER_DOWN, lsp_on_down, (void *)(long)k);
        widget_on(lsp.item[I_ROW0 + k], EVT_POINTER_UP, lsp_on_up, (void *)(long)k);
        widget_on(lsp.item[I_ROW0 + k], EVT_POINTER_ABORT, lsp_on_abort, (void *)0);
    }
    lsp.arts = calloc(3, LSR_ART * LSR_ART * 4); /* (none: the rows without art) */
    widget_on(win, EVT_DESTROY, lsp_on_destroy, win);
    widget_on(win, EVT_WINDOW_TO_BG, lsp_on_background, win);
    /* The large title (pod_title_t) scrolls with the cards; the navbar's small title (hidden in the asset) shows once it has gone, or always without the scroll events. */
    lsp.title = lsp_find(win, "label_title");
    lsp.fade = lsp_find(win, "img_nb_fade");
    lsp.sv = lsp_find(win, "pod_scrollview");
    lsp.title_on = -1;
    lsp.noscroll = !lsp.sv || grid_scroll_bind(lsp.sv, lsp_on_scroll, (void *)0, (int *)0);
    lsp_title_update();
    return 1;
bad: /* an asset that is not ours */
    memset(&lsp, 0, sizeof lsp);
    return 0;
}

void lspage_show(void *win) {
    if (lsp.win != win && !lsp_init(win)) return;
    lsp_start(); /* as the page opens, and each time it is back in front: the listens since */
}

/* ---------------------------------------------------------------------------
 * The ranking page (tools/pod_pages.py LSRANK_PAGE): a Most Played row's tap. Songs | Artists | Albums over the whole ranking of the period the dashboard shows (the songs by plays, the artists and albums by time heard), under the period's name.
 *
 * The rankings are copied from the dashboard's shown load as the row is tapped (the dashboard's job goes with its window), into a job of this page's own; a worker reads the songs' paths again
 * (ls_stats_path, for their albums' covers) and the page shares the job with it as the dashboard does (two references, the last frees it). Switching the kind reads nothing from the card.
 * The rows are painted by one view, pod_lklist, sized to them: only the rows in view, from the grid's tiles (the texts, cut once) and this page's row texts; nothing is decoded in paint.
 * The art is made on a timer, one row a tick, the rows in view first, none while the list moves; a song's waits for its path. LSS_TOP bitmaps of LSR_ART px at most (some 190 KB); a kind's
 * are dropped when another is shown.
 */
#define LK_MS 30 /* the art's timer: one row a tick */
#define LK_VIEW_H 450 /* the window's height: the rows in view when the scroll_view gives none */
#define LK_TEXT 24 /* the wide chars of a rank, a time or a plays text, the NUL included */

enum {
    LK_RANK,
    LK_RANK_DIM,
    LK_NAME,
    LK_SUB,
    LK_TIME,
    LK_PLAYS,
    LK_ST
}; /* the text styles, one pass each (tools/pod_ui.py LK_STYLES) */

struct lsk_job {
    volatile int done; /* the worker has read the paths (set last) */
    int refs; /* the page's and the worker's */
    int kind, pkind; /* the kind first shown; the period's (LSS_WEEK / LSS_MONTH) */
    long day;
    int has[LSS_TOP], cue[LSS_TOP];
    char path[LSS_TOP][LSP_PATH]; /* the songs' lines' paths (has[i]) and CUE starts */
    struct ls_stats st;
};

struct lsk_row {
    unsigned text
        [3]
        [LK_TEXT]; /* the rank, the figure the kind ranks by (a song: the plays, else the time heard), the other one */
    int len[3];
    int room[2]; /* the name's and the sub line's widths: to the two figures */
};

static struct {
    void *win, *head, *list, *sv, *period, *note[2], *son, *soff, *st[LK_ST];
    unsigned wl[3][24]; /* "Songs", "Artists", "Albums" as wide chars, and their lengths */
    int wn[3];
    int kind, n, down, rdown; /* the head's pressed segment + 1; the list's pressed row + 1 */
    unsigned timer;
    struct lsk_job *job, *pend; /* the page's; the one a tap made for the window being opened */
    struct lsk_row *rows; /* LSS_TOP, heap */
    grid_t g; /* LSS_TOP tiles keyed by the row: the name and the sub line, the art */
    m1_tap_t tap;
} lsk __attribute__((section(".scratch")));

static void lsk_release(struct lsk_job *j) {
    if (j && __sync_sub_and_fetch(&j->refs, 1) == 0) free(j);
}

static void *lsk_work(void *arg) {
    struct lsk_job *j = arg;
    int i;
    for (i = 0; i < j->st.n[LSS_SONG] && i < LSS_TOP; ++i)
        j->has[i] = !ls_stats_path(&j->st.top[LSS_SONG][i], j->path[i], LSP_PATH, &j->cue[i]);
    __sync_synchronize();
    j->done = 1;
    lsk_release(j);
    return (void *)0;
}

/* A Most Played row's tap: the dashboard's shown rankings copied into a job (the worker reading the songs' paths started), then the page; the window's page_refresh takes the job (lsrank_show). */
static void lsp_open_rank(int kind) {
    struct lsk_job *j;
    unsigned long tid;
    if (!lsp.cur || lsp.cur->rc) return;
    j = calloc(1, sizeof *j);
    if (!j) return;
    memcpy(&j->st, &lsp.cur->st, sizeof j->st);
    j->kind = kind, j->pkind = lsp.kind, j->day = lsp.day, j->refs = 2;
    if (pthread_create(&tid, (const void *)0, lsk_work, j)) /* no worker: no paths, the songs get the placeholder */
        j->refs = 1, j->done = 1;
    else
        pthread_detach(tid);
    lsk_release(lsk.pend);
    lsk.pend = j;
    pod_open_lsrank();
    lsk_release(lsk.pend); /* (not taken: no window) */
    lsk.pend = (struct lsk_job *)0;
}

static int lsk_tick(const void *timer);

static int lsk_wide(unsigned *out, const char *s) {
    int n = 0;
    tk_utf8_to_utf16_ex(s, strlen(s), out, LK_TEXT - 1);
    while (n < LK_TEXT - 1 && out[n]) ++n;
    return n;
}

/* The rows of the kind shown (none in an empty ranking): the texts, the list's height, the scroll position at the top, the art's timer. */
static void lsk_render(void) {
    const struct lsk_job *j = lsk.job;
    char buf[64];
    int r, days, fresh, h = 0, i, n, k = lsk.kind;
    lsk.n = j->st.n[k] < LSS_TOP ? j->st.n[k] : LSS_TOP;
    lsp_name(buf, sizeof buf, j->pkind, ls_stats_period(j->pkind, j->day, &days), days);
    lsp_text(lsk.period, buf);
    grid_drop(&lsk.g);
    for (r = 0; r < lsk.n; ++r) {
        const struct ls_rank *e = &j->st.top[k][r];
        struct lsk_row *w = &lsk.rows[r];
        grid_set(grid_tile(&lsk.g, r, 0, LSS_TOP - 1, &fresh), e->name, k == LSS_ARTIST ? "" : e->sub, 0);
        snprintf(buf, sizeof buf, "%d", r + 1);
        w->len[0] = lsk_wide(w->text[0], buf);
        for (
            i = 0; i < 2;
            ++i) { /* the figure the kind ranks by (a song: its plays; else the time heard) in ink, the other grey under it */
            if ((k == LSS_SONG) == !i)
                m1_fmt(buf, sizeof buf, TR(e->plays == 1 ? "%d play" : "%d plays"), (int)e->plays);
            else
                lsp_dur(buf, sizeof buf, e->secs);
            w->len[1 + i] = lsk_wide(w->text[1 + i], buf);
            w->room[i] = LKR_R - lsp_tw(lsk.st[i ? LK_PLAYS : LK_TIME], buf) - LKR_GAP - LKR_TEXT_X;
        }
    }
    widget_set_visible(lsk.note[0], !lsk.n && j->pkind == LSS_WEEK, 0);
    widget_set_visible(lsk.note[1], !lsk.n && j->pkind == LSS_MONTH, 0);
    m1_show(lsk.list, lsk.n > 0); /* (it takes the rows' taps: hidden, out of the hit test) */
    widget_resize(lsk.list, BHC_LIST_W, (lsk.n ? lsk.n : 1) * LKR_H);
    if (lsk.sv) { /* the list_view layouter sums the visible children too, at the next layout */
        for (n = widget_count_children(lsk.sv), i = 0; i < n; ++i) {
            void *c = widget_get_child(lsk.sv, i);
            if (c && widget_get_visible(c)) h += c == lsk.list ? lsk.n * LKR_H : I(c, W_H);
        }
        widget_set_prop_int(lsk.sv, "virtual_h", h);
        widget_set_prop_int(lsk.sv, "yoffset", 0);
    }
    widget_invalidate_force(lsk.head, (void *)0);
    widget_invalidate_force(lsk.list, (void *)0);
    if (lsk.n && !lsk.timer) lsk.timer = timer_add(lsk_tick, (void *)0, LK_MS);
}

/* The rows in view: [*r0, *r1] (empty when *r1 < *r0). */
static void lsk_span(int *r0, int *r1) {
    int top = grid_sv_off(lsk.sv) - I(lsk.list, W_Y), h = lsk.sv ? I(lsk.sv, W_H) : 0;
    if (h <= 0) h = LK_VIEW_H;
    *r0 = top < 0 ? 0 : top / LKR_H;
    *r1 = (top + h) / LKR_H;
    if (*r1 > lsk.n - 1) *r1 = lsk.n - 1;
}

/* A row's art cut in the alpha: rounded (LSR_ART_R) for a song or an album; an artist's photo and placeholder are already round. */
static void lsk_round(unsigned *px) {
    int x, y;
    for (y = 0; y < LSR_ART; ++y)
        for (x = 0; x < LSR_ART; ++x) {
            unsigned p = px[y * LSR_ART + x];
            double a = (p >> 24) * lsp_cover(x, y, 0, 0, LSR_ART, LSR_ART, LSR_ART_R);
            px[y * LSR_ART + x] = (unsigned)(a + 0.5) << 24 | (p & 0xffffffu);
        }
}

/* Row r's art into its tile (art 1), or none (art 2). */
static void lsk_art(int r) {
    grid_tile_t *t = grid_find(&lsk.g, r);
    const struct lsk_job *j = lsk.job;
    unsigned *px;
    int got = 0;
    if (!t) return;
    t->art = 2;
    if ((px = lsp_lock(&t->bmp, LSR_ART, LSR_ART)) != (unsigned *)0) {
        got = lsp_art(lsk.win, &j->st.top[lsk.kind][r], lsk.kind,
                      lsk.kind == LSS_SONG && j->has[r] ? j->path[r] : (const char *)0, px);
        if (got && lsk.kind != LSS_ARTIST) lsk_round(px);
        bitmap_unlock_buffer(t->bmp);
    }
    if (got)
        t->art = 1;
    else
        grid_free_art(t);
}

/* The next row to make the art of: the first in view without, else the first without; -1 none left, -2 a song's path is not read yet. */
static int lsk_next(void) {
    int r0, r1, r;
    grid_tile_t *t;
    if (lsk.kind == LSS_SONG && !lsk.job->done) return -2;
    __sync_synchronize();
    lsk_span(&r0, &r1);
    for (r = r0; r <= r1; ++r)
        if ((t = grid_find(&lsk.g, r)) != (grid_tile_t *)0 && !t->art) return r;
    for (r = 0; r < lsk.n; ++r)
        if ((t = grid_find(&lsk.g, r)) != (grid_tile_t *)0 && !t->art) return r;
    return -1;
}

static int lsk_tick(const void *timer) {
    int r;
    (void)timer;
    if (!lsk.win || !lsk.job) {
        lsk.timer = 0;
        return RET_OK;
    }
    if (grid_moving(lsk.sv)) return RET_REPEAT;
    r = lsk_next();
    if (r == -2) return RET_REPEAT;
    if (r < 0) {
        lsk.timer = 0;
        return RET_OK;
    }
    lsk_art(r);
    widget_invalidate_force(lsk.list, (void *)0);
    return RET_REPEAT;
}

/* The rows in view: the art and the hairlines, then one pass a text style. Coordinates are the list's (the scroll_view's clip cuts a row at the window's edges). */
static int lsk_on_paint(void *ctx, void *e) {
    void *canvas = e ? *(void **)((char *)e + EVENT_PAINT_CANVAS) : (void *)0;
    int r0, r1, r, pass, rect[4], artist = lsk.kind == LSS_ARTIST;
    (void)ctx;
    if (!lsk.win || !canvas || !lsk.job || lsk.n <= 0) return RET_OK;
    lsk_span(&r0, &r1);
    for (r = r0; r <= r1; ++r) {
        grid_tile_t *t = grid_find(&lsk.g, r);
        int y = r * LKR_H;
        if (t && t->art == 1) peq_blit(canvas, t->bmp, LSR_ART, LSR_ART, LKR_ART_X, y + LKR_ART_Y);
        if (r < lsk.n - 1)
            az_fill_h(canvas, LKR_TEXT_X, y + LKR_H - 1, y + LKR_H, BHC_LIST_W - LKR_TEXT_X, CARD_HAIR, lsk.n * LKR_H);
    }
    for (pass = 0; pass < LK_ST; ++pass) {
        if (!lsk.st[pass] || (pass == LK_SUB && artist)) continue;
        widget_prepare_text_style(lsk.st[pass], canvas);
        for (r = r0; r <= r1; ++r) {
            const struct lsk_row *w = &lsk.rows[r];
            grid_tile_t *t = grid_find(&lsk.g, r);
            int y = r * LKR_H, line = pass == LK_SUB || pass == LK_PLAYS ? LKR_SUB_CY : LKR_NAME_CY, f;
            if (pass == LK_NAME || pass == LK_SUB) {
                if (t)
                    grid_text(canvas, t, pass == LK_SUB, LKR_TEXT_X, y + (artist ? LKR_H / 2 : line) - 12,
                              w->room[pass == LK_SUB], 24, 0);
                continue;
            }
            if ((pass == LK_RANK && r >= 3) || (pass == LK_RANK_DIM && r < 3)) continue;
            f = pass == LK_TIME ? 1 : pass == LK_PLAYS ? 2 : 0;
            rect[0] = f ? LKR_R - 120 : LKR_RANK_X, rect[1] = y + (f ? line : LKR_H / 2) - 12,
            rect[2] = f ? 120 : LKR_RANK_W, rect[3] = 24;
            if (w->len[f]) canvas_draw_text_in_rect(canvas, w->text[f], (unsigned)w->len[f], rect);
        }
    }
    return RET_OK;
}

static int lsk_on_head_paint(void *ctx, void *e) {
    void *canvas = e ? *(void **)((char *)e + EVENT_PAINT_CANVAS) : (void *)0;
    const unsigned *label[3];
    (void)ctx;
    if (!lsk.win || !canvas) return RET_OK;
    label[0] = lsk.wl[0], label[1] = lsk.wl[1], label[2] = lsk.wl[2];
    m1_segmented(canvas, LKH_H, BHC_X, LKH_SEG_Y, BHC_W, LKH_SEG_H, 3, lsk.kind, lsk.son, lsk.soff, label, lsk.wn);
    return RET_OK;
}

/* The segment at the head's point pt + 1; 0 none. */
static int lsk_zone(const int *pt) {
    if (pt[1] < LKH_SEG_Y || pt[1] >= LKH_SEG_Y + LKH_SEG_H || pt[0] < BHC_X || pt[0] >= BHC_X + BHC_W) return 0;
    return 1 + (pt[0] - BHC_X) * 3 / BHC_W;
}

static int lsk_on_down(void *ctx, void *e) {
    int pt[2];
    (void)ctx;
    lsk.down = 0;
    if (!e || !lsk.win) return RET_OK;
    grid_ev_local(lsk.head, e, pt);
    lsk.down = lsk_zone(pt);
    m1_tap_at(&lsk.tap, e);
    return RET_OK;
}

static int lsk_on_up(void *ctx, void *e) {
    int pt[2], z = lsk.down;
    (void)ctx;
    lsk.down = 0;
    if (!z || !e || !lsk.win || !lsk.job || !m1_tap_near(&lsk.tap, e)) return RET_OK;
    grid_ev_local(lsk.head, e, pt);
    if (lsk_zone(pt) != z || z - 1 == lsk.kind) return RET_OK;
    lsk.kind = z - 1;
    lsk_render(); /* the rankings are held: nothing is read again */
    return RET_OK;
}

/* The row under the list's y (the list's own coordinates, the scroll offset included); -1 none. */
static int lsk_row_at(int y) { return y < 0 || y >= lsk.n * LKR_H ? -1 : y / LKR_H; }

/* A song's tap: the ranking's songs as the queue in the ranked order from the tapped one (the Daily Mix's start, patch/dailymix.c); a file that is gone is left out. Its path is read by the page's worker. */
static void lsk_play(int r) {
    const struct lsk_job *j = lsk.job;
    const char *paths[LSS_TOP];
    unsigned np = 0;
    int i, ok = 0;
    if (!j->done) return; /* (the paths are not read yet) */
    __sync_synchronize();
    for (i = 0; i < lsk.n; ++i)
        if (j->has[i]) paths[np++] = j->path[i];
    if (j->has[r]) ok = !dailymix_play_paths(paths, np, j->path[r], j->cue[r]);
    if (!ok) pod_toast(TR("Not in Library"));
}

/* An artist's tap: the library's Albums page of that artist (what the Artists list and Home pins open; Cover Flow if that window will not open). */
static void lsk_artist(const char *name) {
    void *one = artists_find(name);
    if (one && cc_nocase(cc_str(deque_at(one, 0), REC_TITLE),
                         name)) { /* (Split Artists: the first name of a joined one is not this artist) */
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

/* An album's tap: the library's album page of that name (the library lists one album a name). */
static void lsk_album(const char *name) {
    int row = cc_find_album(name);
    if (row < 0 || cc_open_album((void *)0, 0, row) < 0) pod_toast(TR("Not in Library"));
}

static int lsk_on_list_down(void *ctx, void *e) {
    int pt[2];
    (void)ctx;
    lsk.rdown = 0;
    if (!e || !lsk.win) return RET_OK;
    grid_ev_local(lsk.list, e, pt);
    lsk.rdown = lsk_row_at(pt[1]) + 1;
    m1_tap_at(&lsk.tap, e);
    return RET_OK;
}

static int lsk_on_list_up(void *ctx, void *e) {
    int pt[2], r = lsk.rdown - 1;
    (void)ctx;
    lsk.rdown = 0;
    if (r < 0 || !e || !lsk.win || !lsk.job || !m1_tap_near(&lsk.tap, e))
        return RET_OK; /* (a drag of the scroll_view is not a tap) */
    grid_ev_local(lsk.list, e, pt);
    if (lsk_row_at(pt[1]) != r) return RET_OK;
    if (lsk.kind == LSS_SONG)
        lsk_play(r);
    else if (lsk.kind == LSS_ARTIST)
        lsk_artist(lsk.job->st.top[LSS_ARTIST][r].name);
    else
        lsk_album(lsk.job->st.top[LSS_ALBUM][r].name);
    return RET_OK;
}

static int lsk_on_abort(void *ctx, void *e) {
    (void)ctx;
    (void)e;
    lsk.rdown = 0;
    return RET_OK;
}

static void lsk_free(void) {
    m1_timer_stop(&lsk.timer);
    lsk_release(lsk.job);
    grid_free(&lsk.g);
    free(lsk.rows);
}

static int lsk_on_destroy(void *ctx, void *e) {
    struct lsk_job *pend = lsk.pend;
    (void)e;
    if (ctx != lsk.win) return RET_OK;
    lsk_free();
    memset(&lsk, 0, sizeof lsk);
    lsk.pend = pend;
    return RET_OK;
}

/* The page's widgets and the tapped row's job, bound once a window; 0 when the asset is not ours or there is no job (or no memory). */
static int lsk_init(void *win) {
    static const char *const st[LK_ST] = {"pod_lk_rk", "pod_lk_rg", "pod_lk_nm", "pod_lk_sb", "pod_lk_tm", "pod_lk_pl"};
    struct lsk_job *j = lsk.pend;
    int k;
    if (lsk.win) lsk_free(); /* (the window before, not destroyed yet) */
    memset(&lsk, 0, sizeof lsk);
    if (!j) return 0;
    lsk.head = lsp_find(win, "pod_lkhead");
    lsk.list = lsp_find(win, "pod_lklist");
    lsk.sv = lsp_find(win, "pod_scrollview");
    lsk.period = lsp_find(win, "pod_lk_period");
    lsk.note[0] = lsp_find(win, "pod_note0");
    lsk.note[1] = lsp_find(win, "pod_note1");
    lsk.son = lsp_find(win, "pod_lk_son");
    lsk.soff = lsp_find(win, "pod_lk_soff");
    for (k = 0; k < LK_ST; ++k) lsk.st[k] = lsp_find(win, st[k]);
    if (!lsk.head || !lsk.list || !lsk.period || !lsk.note[0] || !lsk.note[1] || !lsk.son || !lsk.soff ||
        !lsk.st[LK_NAME] || !lsk.st[LK_TIME] || !lsk.st[LK_PLAYS])
        goto bad;
    if (!(lsk.rows = calloc(LSS_TOP, sizeof *lsk.rows)) || !grid_init(&lsk.g, win, LSS_TOP, LSR_ART, 0)) {
        free(lsk.rows);
        grid_free(&lsk.g);
        goto bad;
    }
    lsk.win = win, lsk.job = j, lsk.kind = j->kind; /* (the pending reference is the page's now) */
    for (k = 0; k < 3; ++k) {
        static const char *const w[3] = {"Songs", "Artists", "Albums"};
        const char *t = TR(w[k]);
        unsigned n = 0;
        while (t[n] && n < 4u * 23u) ++n;
        tk_utf8_to_utf16_ex(t, n, lsk.wl[k], 23);
        while (lsk.wn[k] < 23 && lsk.wl[k][lsk.wn[k]]) ++lsk.wn[k];
    }
    widget_on(lsk.head, EVT_BEFORE_PAINT, lsk_on_head_paint, (void *)0);
    widget_on(lsk.head, EVT_POINTER_DOWN, lsk_on_down, (void *)0);
    widget_on(lsk.head, EVT_POINTER_UP, lsk_on_up, (void *)0);
    widget_on(lsk.list, EVT_BEFORE_PAINT, lsk_on_paint, (void *)0);
    widget_on(lsk.list, EVT_POINTER_DOWN, lsk_on_list_down, (void *)0);
    widget_on(lsk.list, EVT_POINTER_UP, lsk_on_list_up, (void *)0);
    widget_on(lsk.list, EVT_POINTER_ABORT, lsk_on_abort, (void *)0);
    widget_on(win, EVT_DESTROY, lsk_on_destroy, win);
    return 1;
bad: /* an asset that is not ours, or no memory: the job stays the tap's (lsp_open_rank lets it go) */
    memset(&lsk, 0, sizeof lsk);
    lsk.pend = j;
    return 0;
}

void lsrank_show(void *win) {
    if (lsk.win == win || !lsk_init(win)) return;
    lsk.pend = (struct lsk_job *)0;
    lsk_render();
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
    void *win, *sec, *cap, *total, *card, *chev;
    unsigned timer;
    struct lhc_job *job;
    int fg, on, shown, down;
    m1_tap_t tap;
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

/* The card bitmap: the card and the seven day bars (tools/lspage_model.py home_card). */
static void lhc_bake(void) {
    unsigned *px = lsp_lock(&lhc.card, BHC_W, LHC_H);
    if (!px) return;
    lsp_card(px, LHC_H, 1, 1, lhc.down);
    lsp_daybars(px, lhc_cache.day_secs, 7, LHC_BX, LHC_BAR, LHC_PITCH, LHC_R, LHC_PY0, LHC_PH, -1);
    bitmap_unlock_buffer(lhc.card);
}

/* The section as the switches and the cache say: shown with the last 7 days' numbers once the history has a listen (in them, or before them: an empty window shows 0 min with a stub a day), else hidden (and insensitive: menu_lsweek). */
static void lhc_apply(void) {
    int days, want;
    want = lhc_wanted() && lhc_cache.valid && (lhc_cache.plays > 0 || lhc_cache.earlier) &&
           lhc_cache.first == ls_stats_period(LSS_LAST7, ls_stats_today(), &days);
    if (want) {
        char buf[48];
        lsp_dur(buf, sizeof buf, lhc_cache.secs);
        ly_title_face(lhc.total, buf);
        lsp_text(lhc.total, buf);
        lhc_bake();
        widget_invalidate_force(lhc.sec, (void *)0);
    }
    if (want != lhc.shown) menu_lsweek(lhc.win, want);
    lhc.shown = want;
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

static int lhc_on_paint(void *ctx, void *e) {
    void *canvas = e ? *(void **)((char *)e + EVENT_PAINT_CANVAS) : (void *)0;
    (void)ctx;
    if (!canvas || !lhc.win || !lhc.shown) return RET_OK;
    if (lhc.card) peq_blit(canvas, lhc.card, BHC_W, LHC_H, BHC_X, LHC_TOP);
    if (lhc.chev) peq_blit(canvas, lhc.chev, POD_CHEV_W, POD_CHEV_H, LIST_CHEV_X, LHC_TOP + (LHC_H - POD_CHEV_H) / 2);
    return RET_OK;
}

/* The card's rectangle holds the section point of the event. */
static int lhc_in(void *e) {
    int pt[2];
    grid_ev_local(lhc.sec, e, pt);
    return pt[0] >= BHC_X && pt[0] < BHC_X + BHC_W && pt[1] >= LHC_TOP && pt[1] < LHC_TOP + LHC_H;
}

/* The card pressed (on) or not: baked again in the pressed or rest fill and repainted when that changes. */
static void lhc_press(int on) {
    if (lhc.down == on) return;
    lhc.down = on;
    if (!lhc.shown) return;
    lhc_bake();
    widget_invalidate_force(lhc.sec, (void *)0);
}

/* Touch: never consumed (the list takes every drag); the card shows the pressed fill from the press to the release or an abort (the list's scroll); a press and a release near it, both on the card, open the
 * page. */
static int lhc_on_down(void *ctx, void *e) {
    (void)ctx;
    if (!lhc.win) return RET_OK;
    lhc_press(e && lhc.shown && lhc_in(e));
    if (lhc.down) m1_tap_at(&lhc.tap, e);
    return RET_OK;
}

static int lhc_on_up(void *ctx, void *e) {
    int was = lhc.down;
    (void)ctx;
    if (!lhc.win) return RET_OK;
    lhc_press(0);
    if (was && e && lhc.shown && m1_tap_near(&lhc.tap, e) && lhc_in(e)) pod_open_listens();
    return RET_OK;
}

static int lhc_on_abort(void *ctx, void *e) {
    (void)ctx;
    (void)e;
    if (lhc.win) lhc_press(0);
    return RET_OK;
}

static void lhc_stop(void) {
    m1_timer_stop(&lhc.timer);
    lhc_release(lhc.job); /* a load still running is its worker's now */
    if (lhc.card) bitmap_destroy(lhc.card);
    if (lhc.chev) bitmap_destroy(lhc.chev);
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
    lhc_press(0);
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

/* The Home instance of the menu is up (patch/home.c): the section bound, the cache shown at once, a load from the timer when it is stale. Any widget or registration missing: nothing is shown. */
void lshome_start(void *win) {
    if (!win) return;
    if (lhc.win) lhc_stop(); /* an earlier window that never said it was gone */
    lhc.sec = widget_lookup(win, "pod_lsweek", 1);
    lhc.cap = widget_lookup(win, "pod_lw_cap", 1);
    lhc.total = widget_lookup(win, "pod_lw_total", 1);
    if (!lhc.sec || !lhc.cap || !lhc.total) {
        memset(&lhc, 0, sizeof lhc);
        return;
    }
    lhc.win = win;
    lhc.fg = 1;
    if (!widget_on(win, EVT_DESTROY, lhc_on_destroy, win) ||
        !widget_on(win, EVT_WINDOW_TO_BG, lhc_on_background, win) ||
        !widget_on(win, EVT_WINDOW_TO_FG, lhc_on_foreground, win) ||
        !widget_on(lhc.sec, EVT_BEFORE_PAINT, lhc_on_paint, (void *)0) ||
        !widget_on(lhc.sec, EVT_POINTER_DOWN, lhc_on_down, (void *)0) ||
        !widget_on(lhc.sec, EVT_POINTER_UP, lhc_on_up, (void *)0) ||
        !widget_on(lhc.sec, EVT_POINTER_ABORT, lhc_on_abort, (void *)0)) {
        lhc_stop(); /* a handler that was registered finds no window of ours any more */
        return;
    }
    lhc.chev = m1_make_chevron();
    lhc.on = lshome_setting();
    lhc_apply();
    lhc_kick();
}
