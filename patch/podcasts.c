/* M1+ Music Podcasts: the settings, shared rules, helpers and entry points for the LVGL page (patch/lvpods.c) and callers (Now Playing, Home pins, Control Center, Pod).
 *
 * Copyright (c) 2026 Xin. MIT licence (see LICENSE).
 * Resume, played marks and speed per show follow q2-pod; the data is patch/pcmodel.c's.
 */
#include "offsets.inc"
#include "stock.h"
#include "covercache.h"
#include "common.h"
#include "home.h"
#include "i18n.h"
#include "podcasts.h"
#include "pcfeed.h"
#include "pcjson.h"
#include "pcnet.h"
#include "pcnotes.h"
#include "songops.h"
#include "pins.h"
#include "entries.h"
#include "lvhost.h"

#define PG_REC_SIZE 0x58
#define PG_AWAKE_MS 1000 /* the downloads' timer */
#define PG_DLD_MAX 300 /* Saved rows cap (docs/modules/podcasts.md "The Downloaded page") */

enum {
    PG_F_ALL = 0,
    PG_F_UNPLAYED = 1,
    PG_F_LOCAL = 2,
}; /* the Show page's Filter */

/* The downloads' timer (keeps the device awake, starts the queue again): while the Podcasts page is up, in front or not. */
static unsigned pg_awake_id __attribute__((section(".scratch")));

/* Settings > Library > Podcasts > Podcast Discover: "0" = off, anything else or no file = on (the default). */
int pcsearch_setting(void) { return set_read(PCSEARCH_FILE, '1') != '0'; }

/* Settings > Library > Podcasts > Podcast Directory: where the search and the lookup of a show's id go. "1" = Podcast Index, anything else or no file = Apple Podcasts (the default). */
int pcdir_setting(void) { return set_read(PCDIR_FILE, '0') == '1' ? PCDIR_INDEX : PCDIR_APPLE; }

int pcdir_index(void) { return pcdir_setting() == PCDIR_INDEX; }

int pcdir_set(int dir) {
    if (dir != PCDIR_APPLE && dir != PCDIR_INDEX) return -1;
    if (home_write_atomic(PCDIR_FILE, dir == PCDIR_INDEX ? "1\n" : "0\n") != 0) return -1;
    return dir;
}

int pcsearch_toggle(void) {
    int next = !pcsearch_setting();
    if (home_write_atomic(PCSEARCH_FILE, next ? "1\n" : "0\n") != 0) return -1;
    return next;
}

/* Settings > Library > Podcasts > Auto-Delete Played: "1" = on, anything else or no file = off (the default). Read by pc_autodel (patch/pcmodel.c) at a track change. */
int pcdel_setting(void) { return set_read(PCDEL_FILE, '0') == '1'; }

int pcdel_toggle(void) {
    int next = !pcdel_setting();
    if (home_write_atomic(PCDEL_FILE, next ? "1\n" : "0\n") != 0) return -1;
    return next;
}

/* ---------------------------------------------------------------------------
 * Status words, formatting and shared text helpers
 */
static void pg_cat(char *out, unsigned size, const char *s) {
    unsigned o = 0, k;
    while (out[o]) ++o;
    for (k = 0; s[k] && o + 1 < size; ++k) out[o++] = s[k];
    out[o] = 0;
}

/* The words of a feed's state, for its grey line: what the worker found this session, else when it was last refreshed. */
const char *pg_status_word(int code) {
    switch (code) {
    case PN_NOWIFI:
        return TR("No Wi-Fi");
    case PN_NOCLOCK:
        return TR("Set the date first");
    case PN_NOCERT:
        return TR("Certificates missing");
    case PN_CERT:
        return TR("Certificate problem");
    case PN_NET:
        return TR("Can't connect");
    case PN_GONE:
        return TR("Feed not found");
    case PN_HTTP:
        return TR("Server error");
    case PN_NOTFEED:
        return TR("Not a podcast feed");
    case PN_STORAGE:
        return TR("Storage unavailable");
    case PN_NOFEED:
        return TR("Not available");
    default:
        return TR("Not enough memory");
    }
}

/* The See All row's text into out; 1 when the job is on (running for this show: dim, no tap). Running: Loading… and the items written so far once there are some ("Loading… 340").
 * After a failure for this show (pn_arch_failed, kept for the session): the page's word for the reason and the hint. */
int pg_more_text(unsigned h, const char *idle, char *out, unsigned size) {
    unsigned n = 0;
    int run = pn_arch_state() == PN_AR_RUNNING && pn_arch_hash() == h;
    out[0] = 0;
    if (run) {
        pg_cat(out, size, TR("Loading…"));
        n = pn_arch_count();
        if (n) pc_fmt(out + strlen(out), size - (unsigned)strlen(out), " %d", (int)n);
        return 1;
    }
    if (pn_arch_failed(h)) {
        pg_cat(out, size, pg_status_word(pn_arch_failed(h)));
        pg_cat(out, size, " \xc2\xb7 "); /* " · " */
        pg_cat(out, size, TR("Tap to Retry"));
        return 0;
    }
    pg_cat(out, size, idle);
    return 0;
}

/* The words of a download that failed: for an episode a 404 is "Not found" (a missing feed is another thing). */
const char *pg_dl_word(int code) {
    switch (code) {
    case PN_GONE:
        return TR("Not found");
    case PN_CARDFULL:
        return TR("Card is full");
    case PN_NOTAUDIO:
        return TR("Not audio");
    case PN_QFULL:
        return TR("Queue is full");
    default:
        return pg_status_word(code);
    }
}

/* "Downloading 42%" when the length is known, else "Downloading 12 MB". */
void pg_dl_progress(char *out, unsigned size, unsigned got, unsigned total) {
    char num[24];
    out[0] = 0;
    pg_cat(out, size, TR("Downloading"));
    if (total) {
        unsigned pct = (got >> 10) * 100 / ((total >> 10) ? (total >> 10) : 1);
        pc_fmt(num, sizeof num, " %d%", pct > 100 ? 100 : pct);
    } else
        pc_fmt(num, sizeof num, " %d MB", got >> 20);
    pg_cat(out, size, num);
}

/* The state line of an In Progress row: "42%" ("12 MB" when the length is unknown) while it runs (the download ring is before it: no "Downloading"), Waiting, Failed: <why>, or Paused (a .part from before). */
int pg_dl_line(unsigned key, int part, char *out, unsigned size) {
    int code = 0, st;
    unsigned got = 0, total = 0;
    out[0] = 0;
    st = key ? pn_dl_state(key, &code, &got, &total) : PN_DL_NONE;
    if (st == PN_DL_ACTIVE) {
        char num[24];
        if (total) {
            unsigned pct = (got >> 10) * 100 / ((total >> 10) ? (total >> 10) : 1);
            pc_fmt(num, sizeof num, "%d%", pct > 100 ? 100 : pct);
        } else
            pc_fmt(num, sizeof num, TR("%d MB"), got >> 20);
        pg_cat(out, size, num);
    } else if (st == PN_DL_WAIT)
        pg_cat(out, size, TR("Waiting"));
    else if (st == PN_DL_FAILED) {
        pg_cat(out, size, TR("Failed"));
        pg_cat(out, size, ": ");
        pg_cat(out, size, pg_dl_word(code));
    } else if (part)
        pg_cat(out, size, TR("Paused"));
    return out[0] != 0;
}

/* A size in KB as the pages say it: "48 MB", from a GB "1.4 GB" (one decimal, the language's mark), from 10 GB "18 GB". */
void pg_kb_text(char *out, unsigned size, unsigned kb) {
    out[0] = 0;
    if (kb >= 10u << 20)
        pc_fmt(out, size, TR("%d GB"), (kb + 524288u) >> 20);
    else if (kb >= 1048576u) {
        unsigned tenths = (kb + 52428u) / 104858u;
        pc_fmt2(out, size, TR("%d.%d GB"), tenths / 10, tenths % 10);
    } else
        pc_fmt(out, size, TR("%d MB"), kb ? (kb + 1023) >> 10 : 0);
}

/* What follows the show's name on a Downloaded row's grey line, " · date · size" (a partly played episode says "35m left" for the date). 1 when it is played. */
int pg_dld_tail(unsigned hash, unsigned dur, unsigned pub, unsigned kb, char *tail, unsigned tsize) {
    char mid[56], size[24];
    unsigned pos, len, whole;
    int played = 0;
    mid[0] = 0;
    if (hash) {
        int s = pc_state(hash, &pos, &len);
        whole = len ? len : dur;
        played = s == PC_DONE;
        if (s == PC_PROGRESS && whole > pos) pc_left_text(mid, sizeof mid, whole - pos);
    }
    if (!mid[0] && pub) pc_when(pub, (unsigned)time((long *)0), mid, sizeof mid);
    pg_kb_text(size, sizeof size, kb);
    tail[0] = 0;
    if (mid[0]) pg_cat(tail, tsize, " \xc2\xb7 "), pg_cat(tail, tsize, mid); /* " · " */
    if (kb) pg_cat(tail, tsize, " \xc2\xb7 "), pg_cat(tail, tsize, size);
    return played;
}

/* "Updated 2d ago" in key's words, else the date alone. */
static void pg_dated(const char *key, unsigned date, char *out, unsigned size, int (*fits)(const char *text)) {
    unsigned now = (unsigned)time((long *)0);
    char when[48];
    pc_when(date, now, when, sizeof when);
    snprintf(out, size, key, when);
    if (now - date < 60 || !fits(out)) {
        out[0] = 0;
        pg_cat(out, size, when);
    }
}

/* The grey line of show s in a list in order `sort`: the date it is sorted by, the newest episode's by Title too. */
void pg_caption(const pc_show_t *s, int sort, char *out, unsigned size, int (*fits)(const char *text)) {
    unsigned fresh = 0;
    int code = 0, known = 0;
    out[0] = 0;
    if (!s->feed[0]) {
        char cnt[40];
        pc_fmt(cnt, sizeof cnt, TR(s->count == 1 ? "%d episode" : "%d episodes"), s->count);
        snprintf(out, size, "%s \xc2\xb7 %s", TR("Local"), cnt); /* " · " */
        if (!fits(out)) {
            out[0] = 0;
            pg_cat(out, size, TR("Local"));
        }
        return;
    }
    known = pn_status(pc_hash(s->feed), &code, &fresh);
    if (!s->checked && known && code != PN_OK)
        pg_cat(out, size, pg_status_word(code));
    else if (sort != PC_SORT_REFRESHED && s->newest) {
        pg_dated(TR("Updated %s"), s->newest, out, size, fits);
        if (known && code == PN_OK && fresh) {
            char cnt[40], when[48], both[96];
            pc_fmt(cnt, sizeof cnt, TR("%d new"), fresh);
            pc_when(s->newest, (unsigned)time((long *)0), when, sizeof when);
            snprintf(both, sizeof both, "%s \xc2\xb7 %s", cnt, when);
            snprintf(out, size, "%s", fits(both) ? both : when);
        }
    } else if (s->checked)
        pg_dated(TR("Refreshed %s"), s->checked, out, size, fits);
    else
        pg_cat(out, size, TR("Never refreshed"));
}

/* ---------------------------------------------------------------------------
 * Episode keys, states, filter and pills
 */
int pg_join_in(const char *root, char *out, unsigned size, const char *dir, const char *file) {
    unsigned n = 0, k;
    const char *parts[3];
    int p;
    parts[0] = root, parts[1] = dir, parts[2] = file;
    for (p = 0; p < 3; ++p) {
        if (p) out[n++] = '/';
        for (k = 0; parts[p][k]; ++k) {
            if (n + 2 >= size) return 0;
            out[n++] = parts[p][k];
        }
    }
    out[n] = 0;
    return 1;
}

unsigned pg_ep_key(const pc_ep_t *e) { return e->guid ? e->guid : pc_hash(e->file[0] ? e->file : e->title); }

/* The ring key of an episode: its file's, else the one its name would have (a played mark and a place belong to the path, so they survive a download and a removal). 0: no name. */
unsigned pg_ep_hash(const char *root, const char *dir, const pc_ep_t *e) {
    char path[PC_FILE * 3 + 24];
    if (e->hash) return e->hash;
    if (!e->file[0] || !pg_join_in(root, path, sizeof path, dir, e->file)) return 0;
    return pc_hash(path);
}

/* An episode's played state (PC_NEW / PC_PROGRESS / PC_DONE), also for one that is not on the card. */
int pg_ep_state(const char *root, const char *dir, const pc_ep_t *e) {
    unsigned h = pg_ep_hash(root, dir, e), pos, len;
    return h ? pc_state(h, &pos, &len) : PC_NEW;
}

/* The episodes Filter f (1 Unplayed, 2 Downloaded) leaves, into vis; their count. */
int pg_filter_vis(const char *root, const char *dir, const pc_ep_t *eps, int n, int f, unsigned short *vis) {
    int i, m = 0;
    for (i = 0; i < n; ++i)
        if (f == PG_F_LOCAL ? eps[i].state == PC_LOCAL : pg_ep_state(root, dir, &eps[i]) != PC_DONE)
            vis[m++] = (unsigned short)i;
    return m;
}

/* The kind and the words of an episode's state pill (the table in docs/modules/podcasts.md). */
void pg_pill_base(const char *dir, const pc_ep_t *e, int *kind, int *ring, char *out, unsigned size) {
    int code = 0, st;
    unsigned got = 0, total = 0, key;
    out[0] = 0;
    *ring = 0;
    if (e->state == PC_LOCAL) {
        unsigned pos, len, whole;
        int s = pc_state(e->hash, &pos, &len);
        whole = len ? len : e->dur;
        if (s == PC_PROGRESS && whole > pos) {
            *kind = PK_RESUME;
            pc_left_text(out, size, whole - pos);
        } else {
            *kind = PK_PLAY;
            if (whole)
                pc_len_text(out, size, whole);
            else
                pg_cat(out, size, TR("Play"));
        }
        return;
    }
    key = e->file[0] ? pn_dl_key(dir, e->file) : 0;
    st = key ? pn_dl_state(key, &code, &got, &total) : PN_DL_NONE;
    if (st == PN_DL_ACTIVE) {
        *kind = PK_RING;
        if (total && total >= got) {
            unsigned pct = (got >> 10) * 100 / ((total >> 10) ? (total >> 10) : 1);
            if (pct > 100) pct = 100;
            *ring = (int)(pct * PA_RING_N / 100);
            if (*ring > PA_RING_N - 1) *ring = PA_RING_N - 1;
            pc_fmt(out, size, "%d%", pct);
        } else
            pc_fmt(out, size, TR("%d MB"), got >> 20);
    } else if (st == PN_DL_WAIT) {
        *kind = PK_RING;
        pg_cat(out, size, TR("Waiting"));
    } else if (st == PN_DL_FAILED) {
        *kind = PK_RETRY;
        pg_cat(out, size, TR("Retry"));
    } else if (e->state == PC_PART) {
        *kind = PK_PAUSED;
        pg_cat(out, size, TR("Paused"));
    } else {
        *kind = PK_DOWN;
        if (e->length)
            pc_fmt(out, size, TR("%d MB"), (e->length + 1048575) >> 20);
        else
            pg_cat(out, size, TR("Download"));
    }
}

/* The Latest Episode pill's words and kind for episode e (the newest). */
void pg_latest_label(const char *dir, const pc_ep_t *e, int *kind, int *ring, char *label, unsigned size) {
    char base[72];
    pg_pill_base(dir, e, kind, ring, base, sizeof base);
    label[0] = 0;
    pg_cat(label, size, TR("Latest Episode"));
    if (e->state == PC_LOCAL)
        *kind = PK_PLAY;
    else {
        pg_cat(label, size, " \xc2\xb7 "); /* " · " */
        pg_cat(label, size, base);
    }
}

void pg_note(const char *root, const char *dir, const pc_ep_t *e, char *out) {
    char path[PC_FILE * 3 + 24];
    out[0] = 0;
    if (e->guid && pg_join_in(root, path, sizeof path, dir, ".notes")) pno_read(path, e->guid, out, PF_NOTE + 1);
    if (!out[0]) pg_cat(out, PF_NOTE + 1, e->desc); /* (a feed refreshed before the notes existed, a local show) */
}

/* ---------------------------------------------------------------------------
 * Shows-level and Library-row texts, totals scan and Saved episodes
 */
static int pg_last_checked(const pc_show_t *shows, int n) {
    unsigned last = 0;
    int i;
    for (i = 0; i < n; ++i)
        if (shows[i].feed[0] && shows[i].checked > last) last = shows[i].checked;
    return (int)last;
}

/* The refresh line from the worker's state: "Refreshing 2/5…" while it runs, else "Refreshed 1h ago" (or "Never refreshed"). */
void pg_line_text(const pc_show_t *shows, int n, char *buf, unsigned size) {
    unsigned last = (unsigned)pg_last_checked(shows, n);
    if (pn_busy()) {
        int done, total;
        pn_progress(&done, &total);
        pc_fmt2(buf, size, TR("Refreshing %d/%d…"), (unsigned)done, (unsigned)total);
    } else if (!last) {
        buf[0] = 0;
        pg_cat(buf, size, TR("Never refreshed"));
    } else {
        char when[48];
        pc_when(last, (unsigned)time((long *)0), when, sizeof when);
        snprintf(buf, size, TR("Refreshed %s"), when);
    }
}

/* The "35m left" of a Continue Listening item, read from the ring; "Play" for an item no longer partly played. */
void pg_cont_left(unsigned hash, char *out, unsigned size) {
    unsigned pos, len;
    out[0] = 0;
    if (pc_state(hash, &pos, &len) == PC_PROGRESS && len > pos)
        pc_left_text(out, size, len - pos);
    else
        pg_cat(out, size, TR("Play"));
}

/* The Downloads row's grey line. */
void pg_lib_dl_sub(const pc_show_t *shows, int nshows, const pg_tot_t *t, int (*fits)(const char *), char *out,
                   unsigned size) {
    unsigned got = 0, total = 0, files = 0, failed = 0, key;
    int waiting = pn_dl_waiting(), code = 0, i;
    char dir[PC_FILE], file[PC_FILE];
    out[0] = 0;
    if (pn_dl_current(&got, &total)) {
        pg_dl_progress(out, size, got, total);
        return;
    }
    if (waiting > 0) {
        pc_fmt(out, size, TR("%d waiting"), (unsigned)waiting);
        return;
    }
    for (i = 0; (key = pn_dl_listed(i, dir, file, &code)) != 0; ++i)
        failed += pn_dl_state(key, &code, &got, &total) == PN_DL_FAILED;
    if (t->parts + failed) {
        pc_fmt(out, size, TR("%d paused"), t->parts + failed);
        return;
    }
    for (i = 0; i < nshows; ++i) files += shows[i].count;
    if (!files) {
        pg_cat(out, size, TR("No downloads"));
        return;
    }
    pc_fmt(out, size, TR(files == 1 ? "%d episode" : "%d episodes"), files);
    if (t->ok && t->kb) {
        char sz[24], full[96];
        pg_kb_text(sz, sizeof sz, t->kb);
        snprintf(full, sizeof full, "%s \xc2\xb7 %s", out, sz); /* " · " */
        if (fits(full)) out[0] = 0, pg_cat(out, size, full);
    }
}

/* The Subscriptions row's grey line: "8 shows" (the shows with a feed address). */
void pg_lib_subs_sub(const pc_show_t *shows, int nshows, char *out, unsigned size) {
    unsigned n = 0;
    int i;
    for (i = 0; i < nshows; ++i) n += shows[i].feed[0] != 0;
    pc_fmt(out, size, TR(n == 1 ? "%d show" : "%d shows"), n);
}

/* The Saved row's grey line: how many episodes. */
void pg_lib_saved_sub(int saved, char *out, unsigned size) {
    out[0] = 0;
    if (!saved)
        pg_cat(out, size, TR("No saved episodes"));
    else
        pc_fmt(out, size, TR(saved == 1 ? "%d episode" : "%d episodes"), (unsigned)saved);
}

/* The Downloads page's storage line: "12 episodes · 1.4 GB · 18 GB free", shortened where it does not fit. */
void pg_store_line(unsigned n, unsigned kb, int done, int free_ok, unsigned free_kb, int (*fits)(const char *text),
                   char *out, unsigned size) {
    int k;
    for (k = 0; k < 3; ++k) {
        char part[48];
        out[0] = 0;
        if (k < 1 && n && done) {
            pc_fmt(part, sizeof part, TR(n == 1 ? "%d episode" : "%d episodes"), n);
            pg_cat(out, size, part);
        }
        if (k < 2 && kb && done) {
            if (out[0]) pg_cat(out, size, " \xc2\xb7 "); /* " · " */
            pg_kb_text(part, sizeof part, kb);
            pg_cat(out, size, part);
        }
        if (free_ok) {
            char gb[24];
            if (out[0]) pg_cat(out, size, " \xc2\xb7 ");
            pg_kb_text(gb, sizeof gb, free_kb);
            snprintf(part, sizeof part, TR("%s free"), gb);
            pg_cat(out, size, part);
        }
        if (fits(out)) return;
    }
}

/* The path of a show's cover picture as a file:// url. */
const char *pg_cover_url(const char *root, const pc_show_t *s, char *url, unsigned size) {
    char path[PC_FILE * 2 + 40];
    unsigned n = 0, k;
    if (!s->cover[0]) return (const char *)0;
    for (k = 0; root[k] && n < sizeof path - 1; ++k) path[n++] = root[k];
    path[n++] = '/';
    for (k = 0; s->dir[k] && n < sizeof path - 1; ++k) path[n++] = s->dir[k];
    path[n++] = '/';
    for (k = 0; s->cover[k] && n < sizeof path - 1; ++k) path[n++] = s->cover[k];
    path[n] = 0;
    if (!pc_cover_ok(path) || n + 8 > size) return (const char *)0;
    memcpy(url, "file://", 7);
    memcpy(url + 7, path, n + 1);
    return url;
}

struct pg_tctx {
    char dir[PC_FILE];
    unsigned kb, parts;
};

static void pg_tscan_cb(void *ctx, const char *name, unsigned kb, int part) {
    struct pg_tctx *c = ctx;
    char base[PC_FILE];
    unsigned n = 0, got, total;
    int code;
    if (!part) {
        c->kb += kb;
        return;
    }
    while (name[n] && n < PC_FILE - 1) base[n] = name[n], ++n;
    base[n] = 0;
    if (n > 5) base[n - 5] = 0;
    if (pn_dl_state(pn_dl_key(c->dir, base), &code, &got, &total) == PN_DL_NONE)
        ++c->parts; /* (paused: nothing holds it) */
}

void pg_tot_start(pg_tot_t *t, int nshows) {
    t->next = t->sum_kb = t->sum_parts = 0;
    t->on = nshows > 0;
    t->gen = pn_gen();
}

int pg_tot_step(pg_tot_t *t, const char *root, const pc_show_t *shows, int nshows) {
    struct pg_tctx c;
    if (!t->on) return 0;
    if (t->next < nshows) {
        memset(&c, 0, sizeof c);
        pg_cat(c.dir, sizeof c.dir, shows[t->next].dir);
        pc_walk(root, c.dir, pg_tscan_cb, &c);
        t->sum_kb += c.kb, t->sum_parts += c.parts;
    }
    if (++t->next < nshows) return 0;
    t->kb = t->sum_kb, t->parts = t->sum_parts, t->ok = 1, t->on = 0;
    return 1;
}

/* The Saved episodes: the myfav rows under the Podcasts folder, last saved first, whose files exist on the card (at most PG_DLD_MAX). */
int pg_saved_read(const char *dir_root, unsigned *h, unsigned *d) {
    void *list;
    unsigned i, n, root = 0;
    int saved = 0;
    while (dir_root[root]) ++root;
    pc_saved_scope = 1;
    list = loadLocalClassList(CLASS_FAV) > 0 ? *(void **)PDEQ_SHOWLIST : (void *)0;
    pc_saved_scope = 0;
    n = list ? deque_size(list) : 0;
    for (i = 0; i < n && saved < PG_DLD_MAX; ++i) {
        const char *p = cc_str(deque_at(list, i), REC_PATH);
        char dir[PC_FILE];
        unsigned k;
        if (!pc_is_path(p) || access(p, F_OK)) continue;
        for (k = 0; k <= root && p[k]; ++k) {
        }
        if (k != root + 1 || !p[root + 1]) continue;
        for (k = 0; p[root + 1 + k] && p[root + 1 + k] != '/' && k < (unsigned)PC_FILE - 1; ++k)
            dir[k] = p[root + 1 + k];
        dir[k] = 0;
        if (h) h[saved] = pc_hash(p), d[saved] = pc_hash(dir);
        ++saved;
    }
    return saved;
}

/* ---------------------------------------------------------------------------
 * Refresh, playback queue, downloads and sheet actions
 */
/* How a refresh that has ended went, one line into msg; "" for nothing to say. */
void pg_refresh_result(char *msg, unsigned size) {
    unsigned ok, failed;
    int cancelled;
    pn_summary(&ok, &failed, &cancelled);
    msg[0] = 0;
    if (cancelled) {
        if (ok)
            pc_fmt(msg, size, TR("Cancelled, %d updated"), ok);
        else
            pg_cat(msg, size, TR("Cancelled"));
    } else if (!ok && !failed)
        return;
    else if (!failed)
        pc_fmt(msg, size, TR("%d updated"), ok);
    else if (!ok)
        pc_fmt(msg, size, TR("%d failed"), failed);
    else
        pc_fmt2(msg, size, TR("%d updated, %d failed"), ok, failed);
}

static void pg_toast_code(int code) {
    if (code != PN_OK && code != PN_BUSY) pod_toast(pg_status_word(code));
}

int pg_refresh_start(const char *root, const pc_show_t *shows, int nshows, int only_new, int one) {
    int idx[PC_MAX_SHOWS], n = 0, i, r;
    if (one >= 0)
        idx[n++] = one;
    else
        for (i = 0; i < nshows; ++i)
            if (shows[i].feed[0] && (!only_new || !shows[i].checked)) idx[n++] = i;
    r = pn_refresh(root, shows, idx, n);
    pg_toast_code(r);
    return r;
}

static void pg_record_of(unsigned *rec, const char *show, const char *file, const char *title, const char *path) {
    memset(rec, 0, PG_REC_SIZE);
    *(char **)((char *)rec + REC_NAME) = strdup(file);
    *(char **)((char *)rec + REC_PATH) = strdup(path);
    *(char **)((char *)rec + REC_TITLE) = strdup(title);
    *(char **)((char *)rec + REC_ALBUM) = strdup(show);
    *(char **)((char *)rec + REC_ARTIST) = strdup(show);
    *(int *)((char *)rec + REC_TYPE) = 8;
    *(int *)((char *)rec + REC_CLASS) = CLASS_ALL_SONGS;
}

static void pg_record(unsigned *rec, const pc_show_t *s, const pc_ep_t *e, const char *path) {
    pg_record_of(rec, s->title, e->file, e->title, path);
}

static void pg_record_free(unsigned *rec) {
    static const int field[] = {REC_NAME, REC_PATH, REC_TITLE, REC_ALBUM, REC_ARTIST};
    unsigned i;
    for (i = 0; i < sizeof field / sizeof *field; ++i) free(*(char **)((char *)rec + field[i]));
}

/* A queue of the local episodes of show s (in eps's order) with episode `at` as the one to start: the queue (*idx its place in it), the resume
 * and the speed set as an episode start does, List play; NULL (a toast said why) when that episode is not on the card. */
void *pg_episode_queue(const char *root, const pc_show_t *s, const pc_ep_t *eps, int neps, int at, int *idx) {
    void *queue;
    int i, ok = 0, start = 0;
    char path[PC_FILE * 2 + 40];
    if (at < 0 || at >= neps || eps[at].state != PC_LOCAL ||
        !pg_join_in(root, path, sizeof path, s->dir, eps[at].file) || access(path, F_OK)) {
        pod_toast(TR("Storage unavailable"));
        return (void *)0;
    }
    queue = _create_deque("stSongInfo");
    if (!queue) return queue;
    deque_init(queue);
    for (i = 0; i < neps; ++i) {
        unsigned rec[PG_REC_SIZE / 4];
        char p[PC_FILE * 2 + 40];
        if (eps[i].state != PC_LOCAL || !pg_join_in(root, p, sizeof p, s->dir, eps[i].file)) continue;
        if (i == at) start = ok;
        pg_record(rec, s, &eps[i], p);
        _deque_push_back(queue, rec);
        pg_record_free(rec);
        ++ok;
    }
    if (!ok) {
        deque_destroy(queue);
        pod_toast(TR("Storage unavailable"));
        return (void *)0;
    }
    pc_restart(eps[at].hash);
    pc_speed_apply(s->hash);
    pod_set_in_order_for_queue();
    *idx = start;
    return queue;
}

/* A tap on an episode that is not on the card: a queued or running download is cancelled (its .part stays, a later tap resumes it); anything else (not downloaded, Paused, Failed) is queued. */
void pg_dl_toggle(const char *root, const char *dir, const char *file) {
    unsigned key, got, total;
    int code, st, r;
    if (!file[0]) return;
    key = pn_dl_key(dir, file);
    st = pn_dl_state(key, &code, &got, &total);
    if (st == PN_DL_WAIT || st == PN_DL_ACTIVE)
        pn_dl_cancel(key);
    else {
        r = pn_dl_add(root, dir, file);
        if (r != PN_OK) pod_toast(pg_dl_word(r));
        pg_awake_arm();
    }
}

/* A download taken away: it leaves the queue (or is told to stop), its .part goes (and the file `path` too when whole), its failure is forgotten. */
void pg_dl_discard(unsigned key, char *path, unsigned size, int whole) {
    pn_dl_drop(key);
    if (whole) unlink(path);
    pg_cat(path, size, ".part");
    unlink(path);
    pn_dl_clear(key);
}

/* Whether the player has this file (the stock playing record's path). */
int pg_playing(const char *path) {
    void *t = cc_playing();
    const char *p = t ? *(const char **)((char *)t + REC_PATH) : (const char *)0;
    return p && !strcasecmp(p, path);
}

/* What Delete Played Episodes says: how many went and how much space that freed. fits: one line of the stock toast. */
void pg_deleted_toast(int n, int kept, unsigned freed, int (*fits)(const char *text)) {
    char msg[96], sz[24];
    if (!n) {
        if (kept) pod_toast(TR("The playing episode was kept"));
        return;
    }
    pg_kb_text(sz, sizeof sz, freed);
    snprintf(msg, sizeof msg, TR("%d deleted, %s freed"), n, sz);
    if (!fits(msg)) {
        msg[0] = 0;
        pc_fmt(msg, sizeof msg, TR("%d deleted"), (unsigned)n);
    }
    pod_toast(msg);
}

const char *pg_order_name(int oldest) { return TR(oldest ? "Oldest First" : "Newest First"); }
const char *pg_filter_name(int f) {
    return TR(f == PG_F_UNPLAYED ? "Unplayed" : f == PG_F_LOCAL ? "Downloaded" : "All");
}

const char *const pg_speed_name[PC_SPEEDS] = {"1\xc3\x97", "1.25\xc3\x97", "1.5\xc3\x97",
                                              "2\xc3\x97"}; /* "1x" with the multiplication sign U+00D7 */

int pg_any_unplayed(const char *root, const char *dir, const pc_ep_t *eps, const unsigned short *vis, int n) {
    int i;
    for (i = 0; i < n; ++i) {
        const pc_ep_t *e = &eps[vis ? vis[i] : i];
        if (pg_ep_hash(root, dir, e) && pg_ep_state(root, dir, e) != PC_DONE) return 1;
    }
    return 0;
}

static int pg_save_rec(const char *root, const pc_show_t *s, const pc_ep_t *e, unsigned *rec) {
    char path[PC_FILE * 2 + 40];
    if (e->state != PC_LOCAL || !pg_join_in(root, path, sizeof path, s->dir, e->file)) return 0;
    pg_record(rec, s, e, path);
    return 1;
}

int pg_save_state(const char *root, const pc_show_t *s, const pc_ep_t *e) {
    unsigned rec[PG_REC_SIZE / 4];
    int on;
    if (!pg_save_rec(root, s, e, rec)) return -1;
    on = checkFavExist(rec) != 0;
    pg_record_free(rec);
    return on;
}

static int pg_rec_toggle(unsigned *rec) {
    int on = checkFavExist(rec) == 0;
    if (on) {
        addMyFav(rec);
        pod_toast(TR("Saved"));
    } else
        deleteMusicFromFav(rec);
    pg_record_free(rec);
    return on;
}

void pg_save_toggle(const char *root, const pc_show_t *s, const pc_ep_t *e) {
    unsigned rec[PG_REC_SIZE / 4];
    if (pg_save_rec(root, s, e, rec)) pg_rec_toggle(rec);
}

/* The sheets' rows, in order, into rows; their count. */
int pg_rows_show(int *rows, int filter, int feed, int select, int unplayed, int pin) {
    int n = 0;
    rows[n++] = SR_SPEED;
    rows[n++] = SR_ORDER;
    if (filter) rows[n++] = SR_FILTER;
    if (feed) rows[n++] = SR_REFRESH;
    if (select) rows[n++] = SR_SELECT;
    if (unplayed) rows[n++] = SR_MARKALL;
    if (pin) rows[n++] = SR_PIN;
    if (feed) rows[n++] = SR_UNSUB;
    return n;
}

int pg_rows_ep(int *rows, const pc_ep_t *e, int saved, int hashed, int done, int file) {
    int n = 0;
    if (e->state == PC_LOCAL) rows[n++] = SR_PLAY;
    if (!file) rows[n++] = e->state == PC_REMOTE ? SR_DL : SR_RM;
    if (saved >= 0) rows[n++] = SR_SAVE;
    if (hashed) rows[n++] = done ? SR_UNMARK : SR_MARK;
    if (file) rows[n++] = SR_GOSHOW, rows[n++] = SR_RM;
    return n;
}

int pg_rows_tile(int *rows, int latest, int feed, int unplayed) {
    int n = 0;
    if (latest) rows[n++] = SR_PLAYLATEST;
    if (feed) rows[n++] = SR_REFRESH;
    if (unplayed) rows[n++] = SR_MARKALL;
    rows[n++] = SR_PIN;
    if (feed) rows[n++] = SR_UNSUB;
    return n;
}

/* "Download · 48 MB" */
void pg_dl_label(const pc_ep_t *e, char *out, unsigned size) {
    out[0] = 0;
    pg_cat(out, size, TR("Download"));
    if (e->length) {
        char mb[24];
        pg_cat(out, size, " \xc2\xb7 ");
        pc_fmt(mb, sizeof mb, TR("%d MB"), (e->length + 1048575) >> 20);
        pg_cat(out, size, mb);
    }
}

void pg_pin_toggle(const pc_show_t *s) {
    if (pins_has_show(s->dir))
        pins_unpin_show(s->dir);
    else
        pins_pin_show(s->dir, s->title, s->feed);
}

int pg_speed_next(unsigned show) {
    if (!pc_speed_set(show, (pc_speed_get(show) + 1) % PC_SPEEDS)) pod_toast(TR("Storage unavailable"));
    pc_speed_apply(show);
    return pc_speed_get(show);
}

int pg_remove_ep(const char *root, const char *dir, const pc_ep_t *e) {
    char path[PC_FILE * 3 + 24];
    unsigned key, hash;
    if (!e->file[0] || !pg_join_in(root, path, sizeof path - 6, dir, e->file)) return 0;
    if (e->state == PC_LOCAL && pg_playing(path)) {
        pod_toast(TR("The playing episode was kept"));
        return 0;
    }
    key = pn_dl_key(dir, e->file);
    hash = e->state == PC_LOCAL ? e->hash : 0;
    pg_dl_discard(key, path, sizeof path, 1);
    if (hash) pc_mark(hash, 0);
    pc_flush();
    return 1;
}

void pg_mark_list(const char *root, const char *dir, const pc_ep_t *eps, const unsigned short *vis, int n) {
    int i;
    for (i = n - 1; i >= 0; --i) {
        const pc_ep_t *e = &eps[vis ? vis[i] : i];
        unsigned hash = pg_ep_hash(root, dir, e);
        if (hash && pg_ep_state(root, dir, e) != PC_DONE) pc_mark_hold(hash, 1);
    }
    pc_flush();
}

int pg_unsub_ok(const pc_show_t *s) { return s->feed[0] && !pn_busy() && pn_arch_state() != PN_AR_RUNNING; }

int pg_unsub_core(const char *root, const pc_show_t *s, pc_ep_t *eps, int neps, char *dir) {
    char path[PC_FILE * 3 + 24];
    int i, m = 0, left = 0, own_all = 1;
    pc_ep_t *all;
    static const char *const own[] = {".show", ".episodes", ".archive", ".notes", "cover.jpg"};
    memcpy(dir, s->dir, PC_FILE);
    if (!pn_unsubscribe(root, s)) {
        pod_toast(TR("Storage unavailable"));
        return -1;
    }
    if (pins_has_show(dir)) pins_unpin_show(dir);
    all = pc_load_fit(s, &m, 1);
    if (!all) all = eps, m = neps, own_all = 0;
    for (i = 0; i < m; ++i) {
        const pc_ep_t *e = &all[i];
        unsigned key;
        if (!e->file[0]) continue;
        key = pn_dl_key(dir, e->file);
        pn_dl_drop(key);
        if (pg_join_in(root, path, sizeof path - 6, dir, e->file)) {
            if (e->state != PC_LOCAL && !access(path, F_OK)) ++left;
            pg_cat(path, sizeof path, ".part");
            unlink(path);
        }
        pn_dl_clear(key);
        left += e->state == PC_LOCAL;
    }
    if (own_all) free(all);
    if (!left) {
        for (i = 0; i < (int)(sizeof own / sizeof *own); ++i)
            if (pg_join_in(root, path, sizeof path, dir, own[i])) unlink(path);
        if (pg_join_in(root, path, sizeof path, dir, "")) {
            unsigned n = 0;
            while (path[n]) ++n;
            if (n && path[n - 1] == '/') path[n - 1] = 0;
            rmdir(path);
        }
    }
    return left;
}

void pg_export_shows(const char *root, const pc_show_t *shows, int nshows) {
    char msg[96];
    int n = 0;
    if (!pn_export(root, shows, nshows, &n)) {
        pod_toast(TR("Storage unavailable"));
        return;
    }
    pc_fmt(msg, sizeof msg, TR(n == 1 ? "Exported %d show" : "Exported %d shows"), (unsigned)n);
    pod_toast(msg);
}

/* ---------------------------------------------------------------------------
 * Downloads keep-awake timer and page entry points
 */
/* The downloads' timer (1 s), kept while the Podcasts page is up (in front or not): calls stock's reset_poweroptions_timer(1, 1, 0) while a download or archive fetch runs, restarts a stalled queue, and resets finished archive jobs. */
static int pg_awake_tick(const void *timer) {
    int st;
    (void)timer;
    if (!lvpods_up()) {
        pg_awake_id = 0;
        return RET_OK;
    }
    if (pn_dl_running() || pn_arch_state() == PN_AR_RUNNING) reset_poweroptions_timer(1, 1, 0);
    st = pn_arch_state();
    if ((st == PN_AR_DONE || st == PN_AR_FAILED) && !pn_job_busy()) pn_arch_reset();
    if (pn_dl_waiting() && !pn_dl_running()) pn_dl_start();
    if (!pn_dl_count() && pn_arch_state() != PN_AR_RUNNING) {
        pg_awake_id = 0;
        return RET_OK;
    }
    return RET_REPEAT;
}

void pg_awake_arm(void) {
    if (lvpods_up() && !pg_awake_id && (pn_dl_count() > 0 || pn_arch_state() == PN_AR_RUNNING))
        pg_awake_id = timer_add(pg_awake_tick, (void *)0, PG_AWAKE_MS);
}

int podcasts_open(void) { return lvpods_up() ? -1 : lvpods_open(0); }

extern int lvpods_goto(const char *path, int notes);

int podcasts_go(void) {
    void *w = lvpods_up();
    if (w) {
        m1_uncover(w);
        return 0;
    }
    return podcasts_open();
}

int podcasts_open_show(unsigned hash) {
    pc_show_t s;
    pins_heal_shows();
    if (lvpods_up() || !pc_show_find(hash, &s)) return -1;
    return lvpods_open(hash);
}

int podcasts_play_latest(unsigned hash) {
    pc_show_t s;
    pc_ep_t *eps;
    char root[PC_FILE + 20], url[PC_FILE * 2 + 60];
    int n = 0, k, i, at = -1, idx = 0;
    void *queue;
    if (!pc_show_find(hash, &s) || !pc_root(root) || !(eps = pc_load_recent(&s, &n))) return -1;
    for (k = 0; k < n && at < 0; ++k) { /* the newest end of the show's order */
        i = pc_order_get(s.hash) ? n - 1 - k : k;
        if (eps[i].state == PC_LOCAL) at = i;
    }
    queue = at >= 0 ? pg_episode_queue(root, &s, eps, n, at, &idx) : (void *)0;
    free(eps);
    if (!queue) return -1;
    *(int *)G_CLASS_TYPE = CLASS_ALL_SONGS;
    if (lvh_is_top() && pg_cover_url(root, &s, url, sizeof url)) lvp_lend(url);
    pod_start_player(queue, idx, CLASS_ALL_SONGS);
    if (!lvp_on()) lvp_lend("");
    deque_destroy(queue);
    return 0;
}

int podcasts_goto(const char *path, int notes) { return lvpods_goto(path, notes); }
