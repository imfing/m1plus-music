/* Native LVGL Equalizer / PEQ / 10-Band EQ / AutoEq suite (docs/modules/lvgl.md, docs/modules/peq.md):
 *   Unified single-window LVGL controller on top of lvc_view (patch/lvgl/lvcard.c) + lvkb (patch/lvkb.c)
 *   + custom curve/fader renderers (patch/lvgl/lvpeq_draw.c), covering all EQ screens via an internal
 *   push/pop view stack while reusing 100% of the DSP, parser, preset, per-output and AutoEq backend.
 *
 * Copyright (c) 2026 Xin. MIT licence (see LICENSE). */
#include "offsets.inc"
#include "stock.h"
#include "common.h"
#include "i18n.h"
#include "home.h"
#include "keyboard.h"
#include "podcasts.h"
#include "pcjson.h"
#include "pcnet.h"
#include "peq.h"
#include "peqpage.h"
#include "peqout.h"
#include "lvhost.h"
#include "lvpeq.h"

#define LVEQ_DEPTH 8
#define LVEQ_BUFS 10
#define LVEQ_GRAPH_N 252
#define LVEQ_RATE 48000
#define LVEQ_SEND_MS 150
#define LVEQ_DEBOUNCE_MS 160
#define LVEQ_PATH (sizeof(PEQ_DIR) + PEQ_NAME + 1)
#define LVEQ_TMP PEQ_DIR "/.save.tmp"
#define LVEQ_MINUS "\xe2\x88\x92"
#define LVEQ_DOT " \xc2\xb7 "

/* AutoEq index/search constants (matching patch/autoeq.c) */
#define LVEQ_AE_MAX 20
#define LVEQ_AE_NAME 64
#define LVEQ_AE_SRC 24
#define LVEQ_AE_PATH 200
#define LVEQ_AE_LINE 256
#define LVEQ_AE_TERMS 4
#define LVEQ_AE_TERM 32
#define LVEQ_AE_QMAX 64
#define LVEQ_AE_VARIANTS 9

/* Band slider bounds (matching patch/peqband.c) */
#define LVEQ_FREQ_MIN 20.0
#define LVEQ_FREQ_MAX 20000.0
#define LVEQ_GAIN_SLIDE 12.0
#define LVEQ_Q_MIN 0.1
#define LVEQ_Q_MAX 10.0

enum { LVEQ_AE_LIST = 0, LVEQ_AE_READY = 1, LVEQ_AE_FAIL = 2 };
enum { LVEQ_ROW_NEW = 0, LVEQ_ROW_BUSY = 1, LVEQ_ROW_SAVED = 2 };
enum { LVEQ_NM_RENAME = 0, LVEQ_NM_SAVEAS = 1, LVEQ_NM_TBSAVE = 2 };
enum { LVEQ_ACT_BPREV = 230, LVEQ_ACT_BNEXT = 231, LVEQ_ACT_SAVE_SHEET = 232 };

static const lvu_nav lveq_band_nav[4] = {
    {7, 44, LVC_BACK, "ah_nav_back", "ah_nav_back_down"},
    {NAV_CF_X, NAV_CF_W, LVEQ_ACT_BPREV, "pod_nav_bprev", "pod_nav_bprev_down"},
    {NAV_VIEW_X, NAV_VIEW_W, LVEQ_ACT_BNEXT, "pod_nav_bnext", "pod_nav_bnext_down"},
    {260, 60, LVC_RIGHT, "ah_nav_play", "ah_nav_play_down"},
};

typedef struct {
    int view;
    int off;
} lveq_frame;

typedef struct {
    char name[LVEQ_AE_NAME], src[LVEQ_AE_SRC], tgt[LVEQ_AE_SRC];
    unsigned char form; /* 0 unknown, 1 over-ear, 2 in-ear, 3 earbud */
    unsigned char tier;
    char path[LVEQ_AE_PATH];
} lveq_ae_ent;

typedef struct {
    lveq_ae_ent e;
    char file[PEQ_NAME];
    unsigned char state;
} lveq_ae_row;

static const double lveq_tb_freq[10] = {31, 63, 125, 250, 500, 1000, 2000, 4000, 8000, 16000};
static const char *const lveq_tb_flab[10] = {"31", "63", "125", "250", "500", "1k", "2k", "4k", "8k", "16k"};
static const char *const lveq_ae_form_key[4] = {"", "Over-ear", "In-ear", "Earbud"};
static const char *const lveq_region_key[6] = {"Sub bass · rumble",
                                               "Mid bass · punch and warmth",
                                               "Lower mids · body and fullness",
                                               "Upper mids · shouty if too much",
                                               "Treble · detail and sparkle",
                                               "Air · openness"};
static const unsigned char lveq_region_of[10] = {0, 1, 1, 2, 2, 3, 3, 3, 4, 5};

static struct {
    void *win;
    lvc_model m;
    lveq_frame stack[LVEQ_DEPTH];
    int sp;
    int want_root; /* LVEQ_HUB or LVEQ_TENBAND on next begin() */

    /* Shared audio state & DSP scratch (zero heap alloc during drags) */
    peq_state st;
    peq_engine eng;
    lvc_peqgraph_data graph;
    lvc_tenband_data tb;
    char tb_region[80], tb_auto_val[48], tb_auto_sub[48];
    int tb_active, tb_dragging, tb_dirty, tb_replaced;
    unsigned tb_sent_at;

    /* Hub file listing */
    char hub_files[PQ_ROWS][PEQ_NAME];
    int hub_n, hub_total;

    /* Presets library split into AutoEq vs On Card */
    char lib_ae[PQ_ROWS][PEQ_NAME], lib_card[PQ_ROWS][PEQ_NAME];
    char lib_ae_sub[PQ_ROWS][64];
    int lib_na, lib_nc;

    /* Preset detail & Band editor */
    char pr_file[PEQ_NAME];
    char pr_title[PEQ_NAME];
    char pr_preamp[48];
    peq_preset pr_work, pr_saved;
    unsigned pr_skipped;
    int pr_owner;
    int bd_idx;
    char bd_title[32];
    int bd_dirty;
    unsigned bd_sent_at;
    int leave_how; /* 0 none, 1 Back, 2 Now Playing (kept while Save As LVEQ_NAME is up) */
    char np_init[16], np_range[64];

    /* AutoEq search & download */
    lvk_cfg kb;
    int woke, was_kb_shown;
    char ae_typed[LVEQ_AE_QMAX], ae_prev[LVEQ_AE_QMAX];
    char ae_term[LVEQ_AE_TERMS][LVEQ_AE_TERM];
    int ae_nterms, ae_qn, ae_phase, ae_fail, ae_want, ae_bg, ae_running, ae_nres;
    unsigned ae_wait_at;
    int ae_wait_pending;
    char ae_jobpath[LVEQ_AE_PATH], ae_jobfile[PEQ_NAME], ae_jobstamp[LVEQ_AE_PATH + 16];
    lveq_ae_row ae_rows[LVEQ_AE_MAX];

    /* Native LVGL name input sub-view (Rename / Save As / Save as Preset) */
    int nm_mode;
    char nm_buf[PEQ_NAME];

    /* Transient string ring for lvc_item pointers */
    char sbuf[LVEQ_BUFS][96];
    int snext;
} lveq __attribute__((section(".scratch")));

static char *lveq_str(void) {
    char *b = lveq.sbuf[lveq.snext];
    lveq.snext = (lveq.snext + 1) % LVEQ_BUFS;
    b[0] = 0;
    return b;
}

static int lveq_cur(void) { return lveq.sp > 0 ? lveq.stack[lveq.sp - 1].view : -1; }

static double lveq_clamp_d(double v, double lo, double hi) { return v < lo ? lo : v > hi ? hi : v; }

static int lveq_same_n(const char *a, const char *b, unsigned n) {
    unsigned i;
    for (i = 0; i < n; ++i)
        if (a[i] != b[i]) return 0;
    return 1;
}

static int lveq_lower(int c) { return c >= 'A' && c <= 'Z' ? c + 32 : c; }

/* ---------------------------------------------------------------------------
 * Frequency-response curve evaluation & 10-Band data sync
 */
static void lveq_graph_eval(const peq_preset *p, double band_freq) {
    double top = 0;
    int i;
    memset(&lveq.eng, 0, sizeof lveq.eng);
    lveq.graph.n = LVEQ_GRAPH_N;
    if (peq_compile(p, LVEQ_RATE, &lveq.eng)) {
        for (i = 0; i < LVEQ_GRAPH_N; ++i) {
            double f = 20.0 * pow(1000.0, (double)i / (double)(LVEQ_GRAPH_N - 1));
            double l = 1.0, r = 1.0, d;
            peq_response(&lveq.eng, LVEQ_RATE, f, &l, &r);
            d = pp_db10(l);
            lveq.graph.db[i] = (float)d;
            if (d < 0) d = -d;
            if (d > top) top = d;
        }
    } else {
        for (i = 0; i < LVEQ_GRAPH_N; ++i) lveq.graph.db[i] = 0.0f;
    }
    lveq.graph.range = top <= 12.0 ? 12 : top <= 18.0 ? 18 : 24;
    if (band_freq >= LVEQ_FREQ_MIN)
        lveq.graph.band_x = (int)(lveq_clamp_d(pp_db10(band_freq / 20.0) / 30.0, 0.0, 1.0) * 256.0 + 0.5);
    else
        lveq.graph.band_x = -1;
    if (p == &lveq.pr_work) pp_preamp(lveq.pr_preamp, sizeof lveq.pr_preamp, p);
}

static void lveq_tb_cut_text(char *out, unsigned size, int cut) {
    char num[24];
    m1_fmt(num, sizeof num, TR("%d dB"), cut);
    snprintf(out, size, "%s%s", cut > 0 ? LVEQ_MINUS : "", num);
}

static void lveq_tb_preamp_text(char *out, unsigned size, const peq_state *s) {
    if (s->preamp == PEQ_PREAMP_AUTO)
        snprintf(out, size, "%s", lveq.tb_auto_val);
    else
        lveq_tb_cut_text(out, size, s->preamp);
}

static void lveq_tb_sync(void) {
    peq_preset p;
    double lin;
    int c;
    for (c = 0; c < 10; ++c) {
        float g = lveq.st.gain[c] * 2.0f;
        int gi = (int)(g + (g < 0 ? -0.5f : 0.5f));
        if (gi < -2 * PEQ_GAIN_MAX) gi = -2 * PEQ_GAIN_MAX;
        if (gi > 2 * PEQ_GAIN_MAX) gi = 2 * PEQ_GAIN_MAX;
        lveq.tb.gain[c] = (signed char)gi;
        lveq.tb.freq[c] = lveq_tb_flab[c];
    }
    lveq.tb.active = lveq.tb_active;
    if (lveq.tb_active >= 0 && lveq.tb_active < 10) {
        char fbuf[20], gbuf[20];
        pp_freq(fbuf, sizeof fbuf, lveq_tb_freq[lveq.tb_active]);
        pp_gain(gbuf, sizeof gbuf, lveq.st.gain[lveq.tb_active], 1);
        snprintf(lveq.tb_region, sizeof lveq.tb_region, "%s" LVEQ_DOT "%s" LVEQ_DOT "%s",
                 TR(lveq_region_key[lveq_region_of[lveq.tb_active]]), fbuf, gbuf);
    } else {
        lveq.tb_region[0] = 0;
    }
    lveq.tb.region = lveq.tb_region;
    peq_tenband(&p, lveq.st.gain, 0);
    lveq_graph_eval(&p, lveq.tb_active >= 0 ? lveq_tb_freq[lveq.tb_active] : 0.0);
    p.automatic = 1;
    lin = peq_preamp_gain(&p, LVEQ_RATE);
    pp_gain(lveq.tb_auto_sub, sizeof lveq.tb_auto_sub, pp_db10(lin * lin), 1);
    snprintf(lveq.tb_auto_val, sizeof lveq.tb_auto_val, "%s" LVEQ_DOT "%s", TR("Auto"), lveq.tb_auto_sub);
}

/* ---------------------------------------------------------------------------
 * Preset file helpers (stamp parsing, atomic save, name cleaning)
 */
static void lveq_compact(peq_preset *p) {
    int i, n = 0;
    for (i = 0; i < p->count && n < PEQ_BANDS; ++i)
        if (p->bands[i].enabled) p->bands[n++] = p->bands[i];
    p->count = n;
}

static int lveq_same_preset(const peq_preset *a, const peq_preset *b) {
    int i;
    if (a->count != b->count || a->preamp != b->preamp || a->balance != b->balance || a->automatic != b->automatic)
        return 0;
    for (i = 0; i < a->count; ++i) {
        const peq_band *x = &a->bands[i], *y = &b->bands[i];
        if (x->enabled != y->enabled || x->type != y->type || x->frequency != y->frequency || x->gain != y->gain ||
            x->q != y->q)
            return 0;
    }
    return 1;
}

static int lveq_pr_edited(void) { return lveq.pr_file[0] && !lveq_same_preset(&lveq.pr_work, &lveq.pr_saved); }

static unsigned lveq_pre_len(const char *s, const char *pre) {
    unsigned i = 0;
    while (pre[i] && s[i] == pre[i]) ++i;
    return pre[i] ? 0 : i;
}

/* AutoEq stamp parser matching patch/peqlib.c lb_stamp. */
static int lveq_lib_stamp(const char *file, char *sub, unsigned size) {
    static const char *const word[3] = {"over-ear", "in-ear", "earbud"};
    static const char *const shown[3] = {"Over-ear", "In-ear", "Earbud"};
    static const unsigned kinds[3] = {8, 6, 6};
    char path[LVEQ_PATH], buf[272];
    const char *p;
    unsigned n, a, b, dn, o = 0, k;
    int fd, got, i;
    snprintf(path, sizeof path, "%s/%s", PEQ_DIR, file);
    fd = open(path, O_RDONLY, 0);
    if (fd < 0) return 0;
    got = read(fd, buf, sizeof buf - 1);
    close(fd);
    if (got < (int)sizeof(PEQ_STAMP) + 2) return 0;
    buf[got] = 0;
    k = lveq_pre_len(buf, PEQ_STAMP_EDITED);
    if (!k) k = lveq_pre_len(buf, PEQ_STAMP);
    if (!k) return 0;
    p = buf + k;
    for (n = 0; p[n] && p[n] != '\r' && p[n] != '\n'; ++n) {
    }
    for (a = 0; a < n && p[a] != '/'; ++a) {
    }
    for (b = a + 1; b < n && p[b] != '/'; ++b) {
    }
    if (a == 0 || b >= n || b == a + 1) return 0;
    dn = b - a - 1;
    for (i = 0; i < 3; ++i) {
        unsigned kn = kinds[i];
        if (dn >= kn && lveq_same_n(p + b - kn, word[i], kn)) break;
    }
    o = m1_url_decode(sub, size, p, a);
    for (k = o; k > 0 && ((unsigned char)sub[k - 1] & 0xc0) == 0x80; --k) {
    }
    if (k > 0) {
        unsigned char lead = (unsigned char)sub[k - 1];
        unsigned need = lead >= 0xf0 ? 4 : lead >= 0xe0 ? 3 : lead >= 0xc0 ? 2 : 1;
        if (need > o - (k - 1)) o = k - 1;
    }
    if (i < 3) {
        const char *w = TR(shown[i]);
        for (k = 0; k < 4 && o + 1 < size; ++k) sub[o++] = LVEQ_DOT[k];
        for (k = 0; w[k] && o + 1 < size; ++k) sub[o++] = w[k];
    }
    sub[o] = 0;
    return 1;
}

static unsigned lveq_clean_name(char *out, const char *text) {
    unsigned n = 0, i = 0;
    while (text[i] == ' ') ++i;
    for (; text[i] && n < PEQ_NAME - 5; ++i) {
        unsigned char c = (unsigned char)text[i];
        out[n++] = (char)(c < 0x20 || c == '\\' || c == '/' || c == ':' || c == '*' || c == '?' || c == '"' ||
                                  c == '<' || c == '>' || c == '|'
                              ? '-'
                              : c);
    }
    if (text[i] && ((unsigned char)text[i] & 0xc0) == 0x80) {
        while (n && ((unsigned char)out[n - 1] & 0xc0) == 0x80) --n;
        if (n) --n;
    }
    for (;;) {
        while (n && (out[n - 1] == ' ' || out[n - 1] == '.')) --n;
        out[n] = 0;
        if (n >= 4 && !strcasecmp(out + n - 4, ".txt"))
            n -= 4;
        else
            break;
    }
    if (n && out[0] == '.') out[0] = '_';
    out[n] = 0;
    return n;
}

static unsigned lveq_format_apo(char *out, unsigned size, const peq_preset *p, const char *stamp) {
    static const char *const type[3] = {"PK", "LSC", "HSC"};
    char f[16], g[16], q[16];
    unsigned n = 0;
    int i, scope = 1, line = 0;
#define LVEQ_PUT(...) \
    do { \
        int w_ = snprintf(out + n, size - n, __VA_ARGS__); \
        if (w_ < 0 || (unsigned)w_ >= size - n) return 0; \
        n += (unsigned)w_; \
    } while (0)
    if (stamp && stamp[0]) LVEQ_PUT("%s\n", stamp);
    if (p->automatic == 2) {
        pp_num(g, p->preamp);
        LVEQ_PUT("Preamp: %s dB\n", g);
        if (p->balance != 0) {
            pp_num(g, p->balance > 0 ? -p->balance : p->balance);
            LVEQ_PUT("Channel: %s\nPreamp: %s dB\nChannel: all\n", p->balance > 0 ? "L" : "R", g);
        }
    }
    for (i = 0; i < p->count; ++i) {
        const peq_band *b = &p->bands[i];
        if (!b->enabled) continue;
        if (b->enabled != scope) {
            scope = b->enabled;
            LVEQ_PUT("Channel: %s\n", scope == 1 ? "all" : scope == 2 ? "L" : "R");
        }
        pp_num(f, b->frequency);
        pp_num(g, b->gain);
        pp_num(q, b->q);
        LVEQ_PUT("Filter %d: ON %s Fc %s Hz Gain %s dB Q %s\n", ++line, type[b->type >= 0 && b->type < 3 ? b->type : 0],
                 f, g, q);
    }
#undef LVEQ_PUT
    return n;
}

static void lveq_read_edited_stamp(const char *path, char *out, unsigned size) {
    char buf[260];
    unsigned n, i, o = 0, from;
    void *f = fopen(path, "rb");
    out[0] = 0;
    if (!f) return;
    n = fread(buf, 1, sizeof buf - 1, f);
    fclose(f);
    buf[n] = 0;
    from = lveq_pre_len(buf, PEQ_STAMP);
    if (!from) from = lveq_pre_len(buf, PEQ_STAMP_EDITED);
    if (!from) return;
    o = (unsigned)snprintf(out, size, PEQ_STAMP_EDITED);
    for (i = from; buf[i] && buf[i] != '\n' && buf[i] != '\r' && o < size - 1; ++i) out[o++] = buf[i];
    out[o] = 0;
}

static int lveq_store_preset(const char *path, const peq_preset *p, const char *stamp, peq_preset *back) {
    char *text = calloc(1, PEQ_FILE_LIMIT + 1);
    peq_error err;
    unsigned len;
    int fd, ok = 0;
    if (!text) return 0;
    len = lveq_format_apo(text, PEQ_FILE_LIMIT, p, stamp);
    if (len) {
        mkdir(PEQ_DIR, 0755);
        fd = open(LVEQ_TMP, O_WRONLY | O_CREAT | O_TRUNC, 0644);
        if (fd >= 0) {
            ok = write(fd, text, len) == (int)len && fsync(fd) == 0;
            ok = close(fd) == 0 && ok;
        }
    }
    free(text);
    ok = ok && peq_import_file(LVEQ_TMP, back, &err) && rename(LVEQ_TMP, path) == 0;
    if (!ok)
        unlink(LVEQ_TMP);
    else
        lveq_compact(back);
    return ok;
}

/* ---------------------------------------------------------------------------
 * Equalizer switch & live commit helpers
 */
static void lveq_set_flag(int on) {
    *(volatile unsigned char *)EQ_FLAG = (unsigned char)on;
    write_int_config(on, "PLAYSET", "EQFLAG");
    set_equalizer_value(*(volatile int *)EQ_MODE);
}

static int lveq_pr_commit(int play) {
    peq_state s;
    if (!lveq.pr_file[0]) return 0;
    peq_state_load(&s);
    s.mode = PEQ_FILE;
    s.preset = lveq.pr_work;
    memset(s.name, 0, sizeof s.name);
    memcpy(s.name, lveq.pr_file, strlen(lveq.pr_file) + 1);
    if (!play) {
        int ok = peq_record(&s);
        if (ok) lveq.st = s;
        return ok;
    }
    if (!peq_commit(&s)) return 0;
    lveq.st = s;
    lveq.pr_owner = peqout_session();
    return 1;
}

static int lveq_pr_save_file(void) {
    char path[LVEQ_PATH], stamp[300];
    peq_preset back, work = lveq.pr_work, saved = lveq.pr_saved;
    unsigned skipped = lveq.pr_skipped;
    if (!lveq.pr_file[0]) return 0;
    snprintf(path, sizeof path, "%s/%s", PEQ_DIR, lveq.pr_file);
    lveq_read_edited_stamp(path, stamp, sizeof stamp);
    if (!lveq_store_preset(path, &lveq.pr_work, stamp, &back)) {
        pod_toast(TR("Not saved"));
        return 0;
    }
    lveq.pr_saved = lveq.pr_work = back;
    lveq.pr_skipped = 0;
    if (!peqout_away(lveq.pr_owner)) {
        if (!lveq_pr_commit(0)) {
            lveq.pr_work = work, lveq.pr_saved = saved, lveq.pr_skipped = skipped;
            return 0;
        }
        lveq.pr_owner = 0;
        return 1;
    }
    if (!peqout_session_filed(lveq.pr_owner, lveq.pr_file, lveq.pr_file, &lveq.pr_work)) {
        pod_toast(TR("Not saved"));
        lveq.pr_work = work, lveq.pr_saved = saved, lveq.pr_skipped = skipped;
        return 0;
    }
    lveq.pr_owner = 0;
    return peqout_playing_filed(lveq.pr_file, &lveq.pr_work);
}

static int lveq_pr_revert(void) {
    char path[LVEQ_PATH];
    peq_error err;
    peq_preset p, prev_work = lveq.pr_work, prev_saved = lveq.pr_saved;
    unsigned prev_skipped = lveq.pr_skipped;
    int ok;
    if (!lveq.pr_file[0]) return 0;
    snprintf(path, sizeof path, "%s/%s", PEQ_DIR, lveq.pr_file);
    if (!peq_import_file(path, &p, &err)) {
        pod_toast(TR("Cannot read this preset"));
        return 0;
    }
    lveq_compact(&p);
    lveq.pr_saved = lveq.pr_work = p;
    lveq.pr_skipped = err.skipped;
    if (!peqout_away(lveq.pr_owner))
        ok = lveq_pr_commit(0);
    else
        ok = peqout_session_filed(lveq.pr_owner, lveq.pr_file, lveq.pr_file, &lveq.pr_work);
    if (!ok) {
        lveq.pr_work = prev_work, lveq.pr_saved = prev_saved, lveq.pr_skipped = prev_skipped;
        pod_toast(TR("Not saved"));
        return 0;
    }
    lveq.pr_owner = 0;
    lveq_graph_eval(&lveq.pr_work, 0.0);
    return 1;
}

/* ---------------------------------------------------------------------------
 * Hub & Library scans
 */
static void lveq_scan_hub(void) {
    peqout_sync(0);
    peq_state_load(&lveq.st);
    lveq.hub_n = peq_list(lveq.hub_files, PQ_ROWS, &lveq.hub_total);
}

static void lveq_scan_lib(void) {
    char all[PQ_ROWS][PEQ_NAME];
    char sub[64];
    int n, i;
    peq_state_load(&lveq.st);
    n = peq_list(all, PQ_ROWS, (int *)0);
    lveq.lib_na = lveq.lib_nc = 0;
    for (i = 0; i < n; ++i) {
        if (lveq_lib_stamp(all[i], sub, sizeof sub)) {
            memcpy(lveq.lib_ae[lveq.lib_na], all[i], PEQ_NAME);
            snprintf(lveq.lib_ae_sub[lveq.lib_na], sizeof lveq.lib_ae_sub[0], "%s", sub);
            ++lveq.lib_na;
        } else {
            memcpy(lveq.lib_card[lveq.lib_nc++], all[i], PEQ_NAME);
        }
    }
}

/* ---------------------------------------------------------------------------
 * Band slider math (exact match to patch/peqband.c)
 */
static double lveq_bd_t(int r, const peq_band *b) {
    if (r == 0) return lveq_clamp_d(pp_db10(b->frequency / LVEQ_FREQ_MIN) / 30.0, 0.0, 1.0);
    if (r == 1) return lveq_clamp_d((b->gain + LVEQ_GAIN_SLIDE) / (2.0 * LVEQ_GAIN_SLIDE), 0.0, 1.0);
    return lveq_clamp_d(pp_db10(b->q / LVEQ_Q_MIN) / 20.0, 0.0, 1.0);
}

static double lveq_bd_val(int r, double t) {
    t = lveq_clamp_d(t, 0.0, 1.0);
    if (r == 0) {
        double f = LVEQ_FREQ_MIN * pow(1000.0, t);
        double step = f < 100 ? 0.1 : f < 1000 ? 1 : f < 10000 ? 10 : 100;
        return lveq_clamp_d((int)(f / step + 0.5) * step, LVEQ_FREQ_MIN, LVEQ_FREQ_MAX);
    }
    if (r == 1) {
        double g = (2.0 * t - 1.0) * LVEQ_GAIN_SLIDE * 10.0;
        return (int)(g + (g < 0 ? -0.5 : 0.5)) / 10.0;
    }
    return lveq_clamp_d((int)(LVEQ_Q_MIN * pow(100.0, t) * 100.0 + 0.5) / 100.0, LVEQ_Q_MIN, LVEQ_Q_MAX);
}

/* ---------------------------------------------------------------------------
 * AutoEq streaming index search & download (matching patch/autoeq.c)
 */
static const char *lveq_ae_word(int code) {
    switch (code) {
    case PN_NOWIFI:
        return "No Wi-Fi";
    case PN_NOCLOCK:
        return "Set the date first";
    case PN_NOCERT:
        return "Certificates missing";
    case PN_CERT:
        return "Certificate problem";
    case PN_HTTP:
    case PN_GONE:
    case PN_NOTFEED:
    case PN_NOFEED:
        return "Server error";
    case PN_STORAGE:
    case PN_CARDFULL:
        return "Storage unavailable";
    case PN_MEM:
        return "Not enough memory";
    default:
        return "Can't connect";
    }
}

static int lveq_ae_parse(const char *l, unsigned n, lveq_ae_ent *e) {
    unsigned i, j, k, nameend, p0, p1, s0, s1, slashes = 0, sl0 = 0, sl1 = 0;
    memset(e, 0, sizeof *e);
    while (n && (l[n - 1] == '\r' || l[n - 1] == ' ')) --n;
    if (n < 12 || l[0] != '-' || l[1] != ' ' || l[2] != '[') return 0;
    for (i = 3; i + 3 < n && !(l[i] == ']' && l[i + 1] == '(' && l[i + 2] == '.' && l[i + 3] == '/'); ++i) {
    }
    if (i + 3 >= n || i == 3) return 0;
    nameend = i, p0 = i + 4;
    for (j = p0;
         j + 5 <= n && !(l[j] == ')' && l[j + 1] == ' ' && l[j + 2] == 'b' && l[j + 3] == 'y' && l[j + 4] == ' ');
         ++j) {
    }
    if (j + 5 > n || j == p0 || j - p0 >= LVEQ_AE_PATH) return 0;
    p1 = j, s0 = j + 5, s1 = n;
    for (k = s0; k + 4 <= n; ++k)
        if (l[k] == ' ' && l[k + 1] == 'o' && l[k + 2] == 'n' && l[k + 3] == ' ') {
            s1 = k;
            break;
        }
    if (s1 == s0 || s1 - s0 >= LVEQ_AE_SRC || (s1 < n && n - (s1 + 4) >= LVEQ_AE_SRC)) return 0;
    for (k = p0; k < p1; ++k)
        if (l[k] == '/') {
            if (++slashes == 1) sl0 = k;
            sl1 = k;
        }
    if (slashes != 2) return 0;
    memcpy(e->path, l + p0, p1 - p0);
    memcpy(e->src, l + s0, s1 - s0);
    if (s1 < n) memcpy(e->tgt, l + s1 + 4, n - (s1 + 4));
    k = nameend - 3;
    if (k >= LVEQ_AE_NAME) {
        k = LVEQ_AE_NAME - 1;
        while (k && ((unsigned char)l[3 + k] & 0xc0) == 0x80) --k;
    }
    memcpy(e->name, l + 3, k);
    {
        const char *dir = e->path + (sl0 - p0) + 1;
        unsigned dn = sl1 - sl0 - 1;
        static const struct {
            const char *s;
            unsigned char f;
        } kinds[] = {{"over-ear", 1}, {"in-ear", 2}, {"earbud", 3}};
        for (k = 0; k < 3; ++k) {
            unsigned kn = (unsigned)strlen(kinds[k].s);
            if (dn >= kn && lveq_same_n(dir + dn - kn, kinds[k].s, kn)) e->form = kinds[k].f;
        }
    }
    return 1;
}

static void lveq_ae_set_terms(const char *q) {
    int t = 0, o = 0;
    lveq.ae_nterms = 0, lveq.ae_qn = 0;
    memset(lveq.ae_term, 0, sizeof lveq.ae_term);
    for (; *q && t < LVEQ_AE_TERMS; ++q) {
        if (*q == ' ' || *q == '\t') {
            if (o) ++t, o = 0;
            continue;
        }
        if (o < LVEQ_AE_TERM - 1) lveq.ae_term[t][o++] = (char)lveq_lower((unsigned char)*q);
    }
    lveq.ae_nterms = o ? t + 1 : t;
    for (t = 0; t < lveq.ae_nterms; ++t) lveq.ae_qn += (int)strlen(lveq.ae_term[t]) + (t ? 1 : 0);
}

static int lveq_ae_has(const char *name, unsigned n, const char *term) {
    unsigned i, j;
    for (i = 0; i < n; ++i) {
        for (j = 0; term[j] && i + j < n && lveq_lower((unsigned char)name[i + j]) == (unsigned char)term[j]; ++j) {
        }
        if (!term[j]) return 1;
    }
    return 0;
}

static int lveq_ae_tier(const char *name) {
    unsigned n = (unsigned)strlen(name), i, k;
    int t;
    if ((int)n == lveq.ae_qn) {
        for (t = 0, i = 0; t < lveq.ae_nterms; ++t) {
            unsigned j;
            if (t && lveq_lower((unsigned char)name[i++]) != ' ') break;
            for (j = 0; lveq.ae_term[t][j]; ++j, ++i)
                if (lveq_lower((unsigned char)name[i]) != (unsigned char)lveq.ae_term[t][j]) break;
            if (lveq.ae_term[t][j]) break;
        }
        if (t == lveq.ae_nterms) return 0;
    }
    for (k = 0; lveq.ae_term[0][k]; ++k)
        if (lveq_lower((unsigned char)name[k]) != (unsigned char)lveq.ae_term[0][k]) return 2;
    return 1;
}

static void lveq_ae_consider(const char *l, unsigned n) {
    lveq_ae_ent t;
    int tier, pos, k;
    unsigned i;
    for (i = 3; i + 3 < n && !(l[i] == ']' && l[i + 1] == '(' && l[i + 2] == '.' && l[i + 3] == '/'); ++i) {
    }
    if (n < 12 || l[0] != '-' || i + 3 >= n) return;
    for (k = 0; k < lveq.ae_nterms; ++k)
        if (!lveq_ae_has(l + 3, i - 3, lveq.ae_term[k])) return;
    if (!lveq_ae_parse(l, n, &t)) return;
    for (k = 0; k < lveq.ae_nterms; ++k)
        if (!lveq_ae_has(t.name, (unsigned)strlen(t.name), lveq.ae_term[k])) return;
    tier = lveq_ae_tier(t.name);
    for (pos = lveq.ae_nres; pos > 0 && lveq.ae_rows[pos - 1].e.tier > tier; --pos) {
    }
    if (pos >= LVEQ_AE_MAX) return;
    if (lveq.ae_nres < LVEQ_AE_MAX) ++lveq.ae_nres;
    for (k = lveq.ae_nres - 1; k > pos; --k) lveq.ae_rows[k] = lveq.ae_rows[k - 1];
    memset(&lveq.ae_rows[pos], 0, sizeof lveq.ae_rows[pos]);
    lveq.ae_rows[pos].e = t;
    lveq.ae_rows[pos].e.tier = (unsigned char)tier;
}

static int lveq_ae_scan(void) {
    char buf[2048], line[LVEQ_AE_LINE];
    unsigned ll = 0;
    int fd, r, k, over = 0;
    lveq.ae_nres = 0;
    fd = open(PN_EQ_INDEX, O_RDONLY, 0);
    if (fd < 0) return -1;
    while ((r = read(fd, buf, sizeof buf)) > 0)
        for (k = 0; k < r; ++k) {
            if (buf[k] == '\n') {
                if (!over) lveq_ae_consider(line, ll);
                ll = 0, over = 0;
            } else if (ll < sizeof line)
                line[ll++] = buf[k];
            else
                over = 1;
        }
    if (ll && !over) lveq_ae_consider(line, ll);
    close(fd);
    return lveq.ae_nres;
}

static void lveq_ae_cand(const lveq_ae_ent *e, int k, char *out) {
    char suf[LVEQ_AE_SRC + 8], base[PEQ_NAME];
    unsigned room, i, o = 0;
    suf[0] = 0;
    if (k == 1)
        snprintf(suf, sizeof suf, " (%s)", e->src);
    else if (k > 1)
        snprintf(suf, sizeof suf, " (%s %d)", e->src, k);
    room = PEQ_NAME - 1 - 4 - (unsigned)strlen(suf);
    for (i = 0; e->name[i] && o < room; ++i) {
        unsigned char c = (unsigned char)e->name[i];
        if (c < ' ' || c == '/' || c == '\\' || c == ':' || c == '*' || c == '?' || c == '"' || c == '<' || c == '>' ||
            c == '|')
            c = '-';
        if (!o && c == '.') c = '_';
        base[o++] = (char)c;
    }
    if (e->name[i]) {
        while (o && ((unsigned char)e->name[o] & 0xc0) == 0x80) --o;
    }
    while (o && (base[o - 1] == ' ' || base[o - 1] == '.')) --o;
    base[o] = 0;
    snprintf(out, PEQ_NAME, "%s%s.txt", base, suf);
}

static void lveq_ae_stamp(const lveq_ae_ent *e, char *out, unsigned size) {
    snprintf(out, size, PEQ_STAMP "%s", e->path);
}

static int lveq_ae_stamped(const char *file, const lveq_ae_ent *e) {
    char path[LVEQ_PATH], want[LVEQ_AE_PATH + 16], buf[LVEQ_AE_PATH + 32];
    int fd, n;
    unsigned w;
    snprintf(path, sizeof path, "%s/%s", PEQ_DIR, file);
    lveq_ae_stamp(e, want, sizeof want);
    w = (unsigned)strlen(want);
    fd = open(path, O_RDONLY, 0);
    if (fd < 0) return 0;
    n = read(fd, buf, sizeof buf);
    close(fd);
    return n >= (int)w && lveq_same_n(buf, want, w) && ((int)w == n || buf[w] == '\n' || buf[w] == '\r');
}

static void lveq_ae_resolve(int r) {
    lveq_ae_row *w = &lveq.ae_rows[r];
    char path[LVEQ_PATH], cand[PEQ_NAME], first[PEQ_NAME];
    int k, have_free = 0;
    w->state = LVEQ_ROW_NEW, w->file[0] = 0;
    if ((lveq.ae_running == 2 || lveq.ae_want == 2) && !strcmp(lveq.ae_jobpath, w->e.path)) {
        w->state = LVEQ_ROW_BUSY;
        memcpy(w->file, lveq.ae_jobfile, sizeof w->file);
        return;
    }
    for (k = 0; k < LVEQ_AE_VARIANTS; ++k) {
        lveq_ae_cand(&w->e, k, cand);
        snprintf(path, sizeof path, "%s/%s", PEQ_DIR, cand);
        if (access(path, F_OK)) {
            if (!have_free) have_free = 1, memcpy(first, cand, sizeof first);
        } else if (lveq_ae_stamped(cand, &w->e)) {
            w->state = LVEQ_ROW_SAVED;
            memcpy(w->file, cand, sizeof w->file);
            return;
        }
    }
    if (have_free) memcpy(w->file, first, sizeof w->file);
}

static int lveq_ae_stale(void) {
    char b[24];
    unsigned t = 0, now = (unsigned)time((long *)0), i;
    int fd = open(PN_EQ_STAMP, O_RDONLY, 0), n;
    if (now < PN_MIN_EPOCH) return 0;
    if (fd < 0) return 1;
    n = read(fd, b, sizeof b - 1);
    close(fd);
    for (i = 0; n > 0 && i < (unsigned)n && b[i] >= '0' && b[i] <= '9'; ++i) t = t * 10 + (unsigned)(b[i] - '0');
    return !i || t > now || now - t > PN_EQ_MAX_AGE;
}

static void lveq_sync_model(void);

static void lveq_ae_apply(void) {
    int r, reset = strcmp(lveq.ae_typed, lveq.ae_prev) != 0;
    snprintf(lveq.ae_prev, sizeof lveq.ae_prev, "%s", lveq.ae_typed);
    lveq_ae_set_terms(lveq.ae_typed);
    lveq.ae_nres = 0;
    if (lveq.ae_phase == LVEQ_AE_READY && lveq.ae_nterms && lveq_ae_scan() < 0) {
        lveq.ae_nres = 0;
        lveq.ae_phase = LVEQ_AE_LIST, lveq.ae_want = 1, lveq.ae_bg = 0;
        lvkb_show(0);
    }
    for (r = 0; r < lveq.ae_nres; ++r) lveq_ae_resolve(r);
    lveq_sync_model();
    if (reset) lvc_scroll_to(0);
    lvc_redraw();
}

static void lveq_ae_installed(void) {
    peq_preset p;
    peq_error err;
    char dest[LVEQ_PATH];
    int ok;
    snprintf(dest, sizeof dest, "%s/%s", PEQ_DIR, lveq.ae_jobfile);
    ok = peq_import_file(PN_EQ_PRESET, &p, &err);
    if (!ok) {
        pod_toast(TR("Cannot read this preset"));
    } else {
        mkdir(PEQ_DIR, 0755);
        if (rename(PN_EQ_PRESET, dest)) {
            ok = 0;
            pod_toast(TR("Storage unavailable"));
        }
    }
    if (!ok)
        unlink(PN_EQ_PRESET);
    else if (peq_select(lveq.ae_jobfile))
        peq_state_load(&lveq.st);
}

static void lveq_ae_start_job(void) {
    int g = lveq.ae_want == 1 ? pn_eq_index() : pn_eq_get(lveq.ae_jobpath, lveq.ae_jobstamp);
    if (g == PN_BUSY) return;
    if (g) {
        if (lveq.ae_want == 1 && !lveq.ae_bg) {
            lveq.ae_phase = LVEQ_AE_FAIL, lveq.ae_fail = g;
            lvkb_show(0);
        } else if (lveq.ae_want == 2) {
            if (g != PN_CANCELLED) pod_toast(TR(lveq_ae_word(g)));
            lveq.ae_jobpath[0] = 0;
        }
        lveq.ae_want = 0, lveq.ae_bg = 0;
        lveq_ae_apply();
        return;
    }
    lveq.ae_running = lveq.ae_want, lveq.ae_want = 0;
}

static void lveq_ae_poll(void) {
    int st = pn_eq_state(), mode, code;
    if (st == PN_E_RUNNING) return;
    mode = pn_eq_mode(), code = pn_eq_code();
    pn_eq_reset();
    lveq.ae_running = 0;
    if (mode == 0) {
        if (st == PN_E_DONE) {
            lveq.ae_phase = LVEQ_AE_READY;
            if (!lveq.ae_bg) lvkb_show(1);
        } else if (!lveq.ae_bg) {
            lveq.ae_phase = LVEQ_AE_FAIL, lveq.ae_fail = code;
        }
        lveq.ae_bg = 0;
    } else {
        if (st == PN_E_DONE)
            lveq_ae_installed();
        else if (code != PN_CANCELLED)
            pod_toast(TR(lveq_ae_word(code)));
        lveq.ae_jobpath[0] = 0;
    }
    lveq_ae_apply();
}

/* ---------------------------------------------------------------------------
 * Item builder for all 9 sub-views
 */
static int lveq_preset_count(void) {
    int nb = lveq.pr_work.count;
    int edited = lveq_pr_edited();
    /* graph(0), gap(1), use(2), preamp(3), hdr(4), nb bands, [skipped note], gap, [save, saveas, revert], rename, del */
    return 5 + nb + (lveq.pr_skipped ? 1 : 0) + 1 + (edited ? 3 : 0) + 2;
}

static void lveq_item(int i, lvc_item *out) {
    int v = lveq_cur();
    switch (v) {
    case LVEQ_HUB: {
        int n = lveq.hub_n;
        if (i == 0) {
            out->kind = LVC_ROW;
            out->tail = LVC_TAIL_SWITCH;
            out->title = TR("Equalizer");
            out->val = *(volatile unsigned char *)EQ_FLAG ? 1 : 0;
        } else if (i == 1) {
            out->kind = LVC_NOTE;
            out->title = TR(peqout_key(peqout_current()));
        } else if (i == 2) {
            out->kind = LVC_ROW;
            out->tail = LVC_TAIL_CHECK;
            out->title = TR("10-Band EQ");
            out->sub = TR(peq_curve_key(lveq.st.curve));
            out->val = (lveq.st.mode == PEQ_TENBAND_MODE);
        } else if (i < 3 + n) {
            int k = i - 3;
            char *b = lveq_str();
            peq_shown(b, 96, lveq.hub_files[k]);
            out->kind = LVC_ROW;
            out->tail = LVC_TAIL_CHECK;
            out->title = b;
            out->val = (lveq.st.mode == PEQ_FILE && !strcmp(lveq.st.name, lveq.hub_files[k]));
        } else if (i == 3 + n) {
            if (n == 0) {
                out->kind = LVC_NOTE;
                out->title = TR("Download headphone presets in Presets, or copy APO .txt files into EQ on the card.");
            } else {
                out->kind = LVC_GAP;
            }
        } else if (i == 4 + n) {
            out->kind = LVC_ROW;
            out->tail = LVC_TAIL_VALUE;
            out->title = TR("Edit 10-Band EQ");
            out->value = TR(peq_curve_key(lveq.st.curve));
        } else if (i == 5 + n) {
            char *b = lveq_str();
            snprintf(b, 96, "%d", lveq.hub_total);
            out->kind = LVC_ROW;
            out->tail = LVC_TAIL_VALUE;
            out->title = TR("Presets");
            out->value = b;
        } else if (i == 6 + n) {
            char *b = lveq_str();
            if (!*(volatile unsigned char *)EQ_FLAG) {
                snprintf(b, 96, "%s", TR("Equalizer is off"));
            } else if (lveq.st.mode == PEQ_FILE && lveq.st.name[0]) {
                char shown[PEQ_NAME];
                peq_shown(shown, sizeof shown, lveq.st.name);
                snprintf(b, 96, "%s" LVEQ_DOT "%s", TR("In use"), shown);
            } else {
                snprintf(b, 96, "%s" LVEQ_DOT "%s (%s)", TR("In use"), TR("10-Band EQ"),
                         TR(peq_curve_key(lveq.st.curve)));
            }
            out->kind = LVC_NOTE;
            out->title = b;
        } else {
            out->kind = LVC_NOTE;
            out->title = TR("EQ is not applied to DSD.");
        }
        break;
    }

    case LVEQ_LIB: {
        int cur = 0;
        if (i == cur++) {
            out->kind = LVC_ROW;
            out->tail = LVC_TAIL_CHEVRON;
            out->flags = LVC_F_ACCENT;
            out->title = TR("Download from AutoEq");
            return;
        }
        if (lveq.lib_na > 0) {
            if (i == cur++) {
                out->kind = LVC_HDR;
                out->title = TR("AutoEq");
                return;
            }
            if (i < cur + lveq.lib_na) {
                int k = i - cur;
                char *t = lveq_str();
                peq_shown(t, 96, lveq.lib_ae[k]);
                out->kind = LVC_ROW;
                out->tail = LVC_TAIL_CHEVRON;
                out->title = t;
                out->sub = lveq.lib_ae_sub[k];
                return;
            }
            cur += lveq.lib_na;
        }
        if (lveq.lib_nc > 0) {
            if (i == cur++) {
                out->kind = LVC_HDR;
                out->title = TR("On Card");
                return;
            }
            if (i < cur + lveq.lib_nc) {
                int k = i - cur;
                char *t = lveq_str();
                peq_shown(t, 96, lveq.lib_card[k]);
                out->kind = LVC_ROW;
                out->tail = LVC_TAIL_CHEVRON;
                out->title = t;
                out->sub = TR("On card");
                return;
            }
            cur += lveq.lib_nc;
        }
        if (lveq.lib_na == 0 && lveq.lib_nc == 0) {
            if (i == cur++) {
                out->kind = LVC_GAP;
                return;
            }
            out->kind = LVC_NOTE;
            out->flags = LVC_F_CENTER;
            out->title = TR("No presets on card");
        }
        break;
    }

    case LVEQ_AUTOEQ: {
        if (i == 0) {
            out->kind = LVC_FIELD;
            out->flags = LVC_F_ACTIVE;
            out->sub = TR("Search");
            out->value = lveq.ae_typed;
            return;
        }
        if (lveq.ae_phase == LVEQ_AE_LIST) {
            if (i == 1) {
                out->kind = LVC_GAP;
                return;
            }
            out->kind = LVC_ROW;
            out->tail = LVC_TAIL_SPINNER;
            out->flags = LVC_F_NOTAP;
            out->title = TR("Downloading List…");
            return;
        }
        if (lveq.ae_phase == LVEQ_AE_FAIL) {
            if (i == 1) {
                out->kind = LVC_GAP;
                return;
            }
            if (i == 2) {
                out->kind = LVC_NOTE;
                out->flags = LVC_F_CENTER;
                out->title = TR(lveq_ae_word(lveq.ae_fail));
                return;
            }
            out->kind = LVC_PILL;
            out->flags = LVC_F_ACCENT;
            out->title = TR("Try Again");
            return;
        }
        if (lveq.ae_nres > 0) {
            if (i == 1) {
                out->kind = LVC_HDR;
                out->title = TR("AutoEq");
                return;
            }
            {
                int r = i - 2;
                const lveq_ae_row *w;
                char *sub = lveq_str();
                if (r < 0 || r >= lveq.ae_nres) return;
                w = &lveq.ae_rows[r];
                if (w->state == LVEQ_ROW_BUSY) {
                    snprintf(sub, 96, "%s", TR("Downloading…"));
                    out->tail = LVC_TAIL_SPINNER;
                } else if (w->state == LVEQ_ROW_SAVED) {
                    int use = lveq.st.mode == PEQ_FILE && !strcmp(lveq.st.name, w->file);
                    snprintf(sub, 96, "%s", use ? TR("In use") : TR("Saved to EQ · Tap to use"));
                    out->tail = LVC_TAIL_CHECK;
                    out->val = 1;
                } else {
                    const char *fk = w->e.form ? TR(lveq_ae_form_key[w->e.form]) : "";
                    int o = snprintf(sub, 96, "%s", w->e.src);
                    if (*fk && o < 95) o += snprintf(sub + o, 96 - (unsigned)o, LVEQ_DOT "%s", fk);
                    if (w->e.tgt[0] && o < 95) snprintf(sub + o, 96 - (unsigned)o, LVEQ_DOT "%s", w->e.tgt);
                    out->tail = LVC_TAIL_PLUS;
                }
                out->kind = LVC_ROW;
                out->title = w->e.name;
                out->sub = sub;
            }
            return;
        }
        if (i == 1) {
            out->kind = LVC_GAP;
            return;
        }
        out->kind = LVC_NOTE;
        out->flags = LVC_F_CENTER;
        out->title = lveq.ae_nterms ? TR("No Results") : TR("Search");
        break;
    }

    case LVEQ_PRESET: {
        int nb = lveq.pr_work.count, edited = lveq_pr_edited(), cur = 0;
        if (i == cur++) {
            out->kind = LVC_CUSTOM;
            out->tail = LVC_CUST_PEQGRAPH;
            out->flags = LVC_F_CARD;
            out->max_v = 136;
            out->extra = &lveq.graph;
            return;
        }
        if (i == cur++) {
            out->kind = LVC_GAP;
            return;
        }
        if (i == cur++) {
            out->kind = LVC_ROW;
            out->tail = LVC_TAIL_CHECK;
            out->title = TR("Use Preset");
            out->val = (lveq.st.mode == PEQ_FILE && !strcmp(lveq.st.name, lveq.pr_file));
            return;
        }
        if (i == cur++) {
            out->kind = LVC_ROW;
            out->tail = LVC_TAIL_INFO;
            out->flags = LVC_F_NOTAP;
            out->title = TR("Preamp");
            out->value = lveq.pr_preamp;
            return;
        }
        if (i == cur++) {
            out->kind = LVC_HDR;
            out->title = TR("Bands");
            return;
        }
        if (i < cur + nb) {
            int bi = i - cur;
            const peq_band *b = &lveq.pr_work.bands[bi];
            char *tf = lveq_str(), *ts = lveq_str(), *tv = lveq_str();
            pp_freq(tf, 96, b->frequency);
            pp_line(ts, 96, b);
            pp_gain(tv, 96, b->gain, 1);
            out->kind = LVC_ROW;
            out->tail = LVC_TAIL_VALUE;
            out->title = tf;
            out->sub = ts;
            out->value = tv;
            return;
        }
        cur += nb;
        if (lveq.pr_skipped) {
            if (i == cur++) {
                char *b = lveq_str();
                m1_fmt(b, 96,
                       TR(lveq.pr_skipped == 1 ? "%d line not supported was skipped."
                                               : "%d lines not supported were skipped."),
                       (int)lveq.pr_skipped);
                out->kind = LVC_NOTE;
                out->title = b;
                return;
            }
        }
        if (i == cur++) {
            out->kind = LVC_GAP;
            return;
        }
        if (edited) {
            if (i == cur++) {
                out->kind = LVC_ROW;
                out->tail = LVC_TAIL_NONE;
                out->flags = LVC_F_ACCENT;
                out->title = TR("Save");
                return;
            }
            if (i == cur++) {
                out->kind = LVC_ROW;
                out->tail = LVC_TAIL_NONE;
                out->title = TR("Save As");
                return;
            }
            if (i == cur++) {
                out->kind = LVC_ROW;
                out->tail = LVC_TAIL_NONE;
                out->title = TR("Don't Save");
                return;
            }
        }
        if (i == cur++) {
            out->kind = LVC_ROW;
            out->tail = LVC_TAIL_NONE;
            out->title = TR("Rename Preset");
            return;
        }
        out->kind = LVC_ROW;
        out->tail = LVC_TAIL_NONE;
        out->flags = LVC_F_RED;
        out->title = TR("Delete Preset");
        break;
    }

    case LVEQ_BAND: {
        const peq_band *b = (lveq.bd_idx >= 0 && lveq.bd_idx < lveq.pr_work.count) ? &lveq.pr_work.bands[lveq.bd_idx]
                                                                                   : (const peq_band *)0;
        if (!b) return;
        if (i == 0) {
            out->kind = LVC_CUSTOM;
            out->tail = LVC_CUST_PEQGRAPH;
            out->flags = LVC_F_CARD;
            out->max_v = 136;
            out->extra = &lveq.graph;
        } else if (i == 1) {
            out->kind = LVC_SEG;
            out->title = TR("Peak");
            out->sub = TR("Low shelf");
            out->value = TR("High shelf");
            out->val = b->type;
        } else if (i == 2) {
            char *vb = lveq_str();
            pp_freq(vb, 96, b->frequency);
            out->kind = LVC_SLIDER;
            out->tail = LVC_SL_PLAIN;
            out->flags = LVC_F_VALTAP;
            out->title = TR("Frequency");
            out->value = vb;
            out->min_v = 0, out->max_v = 1000, out->step = 10;
            out->val = (int)(lveq_bd_t(0, b) * 1000.0 + 0.5);
        } else if (i == 3) {
            char *vb = lveq_str();
            int gv = (int)((b->gain + LVEQ_GAIN_SLIDE) * 10.0 + 0.5);
            if (gv < 0) gv = 0;
            if (gv > 240) gv = 240;
            pp_gain(vb, 96, b->gain, 1);
            out->kind = LVC_SLIDER;
            out->tail = LVC_SL_PLAIN;
            out->flags = LVC_F_VALTAP;
            out->title = TR("Gain");
            out->value = vb;
            out->min_v = 0, out->max_v = 240, out->step = 5;
            out->val = gv;
        } else if (i == 4) {
            char *vb = lveq_str();
            pp_qtext(vb, 96, b->q);
            out->kind = LVC_SLIDER;
            out->tail = LVC_SL_PLAIN;
            out->flags = LVC_F_VALTAP;
            out->title = "Q";
            out->value = vb;
            out->min_v = 0, out->max_v = 1000, out->step = 10;
            out->val = (int)(lveq_bd_t(2, b) * 1000.0 + 0.5);
        } else {
            out->kind = LVC_NOTE;
            out->title = TR("Tap a value to type it exactly.");
        }
        break;
    }

    case LVEQ_TENBAND:
        if (i == 0) {
            out->kind = LVC_ROW;
            out->tail = LVC_TAIL_VALUE;
            out->title = TR("Curve");
            out->value = TR(peq_curve_key(lveq.st.curve));
        } else if (i == 1) {
            out->kind = LVC_CUSTOM;
            out->tail = LVC_CUST_PEQGRAPH;
            out->flags = LVC_F_CARD;
            out->max_v = 124;
            out->extra = &lveq.graph;
        } else if (i == 2 || i == 4 || i == 6) {
            out->kind = LVC_GAP;
        } else if (i == 3) {
            out->kind = LVC_CUSTOM;
            out->tail = LVC_CUST_TENBAND;
            out->flags = LVC_F_CARD;
            out->max_v = 192;
            out->extra = &lveq.tb;
        } else if (i == 5) {
            char *b = lveq_str();
            lveq_tb_preamp_text(b, 96, &lveq.st);
            out->kind = LVC_ROW;
            out->tail = LVC_TAIL_VALUE;
            out->title = TR("Preamp");
            out->value = b;
        } else if (i == 7) {
            out->kind = LVC_ROW;
            out->tail = LVC_TAIL_NONE;
            out->title = TR("Save as Preset");
        } else if (i == 8) {
            out->kind = LVC_ROW;
            out->tail = LVC_TAIL_NONE;
            out->flags = LVC_F_RED;
            out->title = TR("Reset");
        } else {
            out->kind = LVC_NOTE;
            out->title = TR("EQ is not applied to DSD.");
        }
        break;

    case LVEQ_TENCURVE:
        out->kind = LVC_ROW;
        out->tail = LVC_TAIL_CHECK;
        out->title = TR(peq_curve_key(i));
        out->val = (lveq.st.curve == i);
        break;

    case LVEQ_TENPREAMP:
        if (i == 0) {
            out->kind = LVC_ROW;
            out->tail = LVC_TAIL_CHECK;
            out->title = TR("Auto");
            out->sub = lveq.tb_auto_sub;
            out->val = (lveq.st.preamp == PEQ_PREAMP_AUTO);
        } else if (i == 1) {
            out->kind = LVC_NOTE;
            out->title = TR("Auto reduces the level to help prevent distortion from EQ boosts.");
        } else {
            char *b = lveq_str();
            out->kind = LVC_ROW;
            out->tail = LVC_TAIL_CHECK;
            lveq_tb_cut_text(b, 96, i - 2);
            out->title = b;
            out->val = (lveq.st.preamp == i - 2);
        }
        break;

    case LVEQ_NAME:
        if (i == 0) {
            out->kind = LVC_FIELD;
            out->flags = LVC_F_ACTIVE;
            out->sub = TR("Preset name");
            out->value = lveq.nm_buf;
        } else {
            out->kind = LVC_NOTE;
            out->title = lveq.nm_mode == LVEQ_NM_RENAME ? TR("Enter a new name for this preset.")
                                                        : TR("Enter a name for the preset file.");
        }
        break;
    }
}

/* ---------------------------------------------------------------------------
 * Model sync & internal stack push / pop
 */
static void lveq_sync_model(void) {
    int v = lveq_cur();
    lvc_model *m = &lveq.m;
    m->item = lveq_item;
    m->can_edge_pop = lveq.sp > 1;
    m->kb = (const lvk_cfg *)0;
    m->large_title = 0;
    m->right_kind = 1;
    m->right_text = (const char *)0;
    m->nav = (const lvu_nav *)0;
    m->nnav = 0;
    m->title_end = 0;
    switch (v) {
    case LVEQ_HUB:
        m->title = TR("Equalizer");
        m->large_title = 1;
        m->count = 8 + lveq.hub_n;
        break;
    case LVEQ_LIB:
        m->title = TR("Presets");
        m->count = 1 + (lveq.lib_na ? 1 + lveq.lib_na : 0) + (lveq.lib_nc ? 1 + lveq.lib_nc : 0) +
                   (!lveq.lib_na && !lveq.lib_nc ? 2 : 0);
        break;
    case LVEQ_AUTOEQ:
        m->title = TR("Download from AutoEq");
        m->right_kind = 0;
        m->kb = &lveq.kb;
        m->count = lveq.ae_phase == LVEQ_AE_LIST   ? 3
                   : lveq.ae_phase == LVEQ_AE_FAIL ? 4
                   : lveq.ae_nres > 0              ? 2 + lveq.ae_nres
                                                   : 3;
        break;
    case LVEQ_PRESET:
        peq_shown(lveq.pr_title, sizeof lveq.pr_title, lveq.pr_file);
        m->title = lveq.pr_title;
        if (lveq_pr_edited()) {
            m->right_kind = 2;
            m->right_text = TR("Save");
        }
        m->count = lveq_preset_count();
        break;
    case LVEQ_BAND:
        m1_fmt(lveq.bd_title, sizeof lveq.bd_title, TR("Band %d"), lveq.bd_idx + 1);
        m->title = lveq.bd_title;
        m->nav = lveq_band_nav;
        m->nnav = 4;
        m->title_end = NAV_CF_X;
        m->count = 6;
        break;
    case LVEQ_TENBAND:
        m->title = TR("10-Band EQ");
        m->count = 10;
        break;
    case LVEQ_TENCURVE:
        m->title = TR("Curve");
        m->count = PEQ_CURVES;
        break;
    case LVEQ_TENPREAMP:
        m->title = TR("Preamp");
        m->count = 15;
        break;
    case LVEQ_NAME:
        m->title = lveq.nm_mode == LVEQ_NM_RENAME ? TR("Rename Preset") : TR("Save As");
        m->right_kind = 2;
        m->right_text = TR("Done");
        m->kb = &lveq.kb;
        m->count = 2;
        break;
    }
    ++m->rev;
}

static void lveq_enter(int v) {
    if (v == LVEQ_HUB) {
        lveq_scan_hub();
    } else if (v == LVEQ_LIB) {
        lveq_scan_lib();
    } else if (v == LVEQ_AUTOEQ) {
        lveq.ae_typed[0] = lveq.ae_prev[0] = 0;
        lveq.ae_nterms = lveq.ae_qn = lveq.ae_nres = 0;
        lveq.ae_want = lveq.ae_bg = lveq.ae_running = lveq.ae_wait_pending = 0;
        lveq.ae_jobpath[0] = 0;
        lvkb_config(&lveq.kb, TR("Search"), TR("Search"), LVEQ_AE_QMAX - 1, 0);
        peq_state_load(&lveq.st);
        pn_eq_reset();
        if (!access(PN_EQ_INDEX, F_OK)) {
            lveq.ae_phase = LVEQ_AE_READY;
            if (lveq_ae_stale()) lveq.ae_want = 1, lveq.ae_bg = 1;
        } else {
            lveq.ae_phase = LVEQ_AE_LIST;
            lveq.ae_want = 1, lveq.ae_bg = 0;
            lveq.kb.start_hidden = 1;
        }
    } else if (v == LVEQ_PRESET) {
        peq_state_load(&lveq.st);
        lveq_graph_eval(&lveq.pr_work, 0.0);
    } else if (v == LVEQ_BAND) {
        if (lveq.bd_idx >= 0 && lveq.bd_idx < lveq.pr_work.count) {
            lveq.bd_dirty = 0;
            lveq_graph_eval(&lveq.pr_work, lveq.pr_work.bands[lveq.bd_idx].frequency);
        }
    } else if (v == LVEQ_TENBAND) {
        peqout_sync(0);
        peq_state_load(&lveq.st);
        lveq.tb_active = -1;
        lveq.tb_dragging = lveq.tb_dirty = lveq.tb_replaced = 0;
        lveq_tb_sync();
    } else if (v == LVEQ_TENCURVE || v == LVEQ_TENPREAMP) {
        peq_state_load(&lveq.st);
    } else if (v == LVEQ_NAME) {
        lvkb_config(&lveq.kb, TR("Preset name"), TR("Done"), PEQ_NAME - 5, 0);
    }
}

static void lveq_leave(int v) {
    if (v == LVEQ_AUTOEQ) {
        if (lveq.ae_running && pn_job_busy()) pn_cancel(PN_K_EQ);
        lveq.ae_running = lveq.ae_want = lveq.ae_wait_pending = 0;
    } else if (v == LVEQ_TENBAND && lveq.tb_dirty) {
        lveq.tb_dirty = 0;
        lveq.st.mode = PEQ_TENBAND_MODE;
        memset(lveq.st.name, 0, sizeof lveq.st.name);
        peq_commit(&lveq.st);
    }
}

static void lveq_push(int v) {
    if (lveq.sp >= LVEQ_DEPTH) return;
    if (lveq.sp > 0) lveq.stack[lveq.sp - 1].off = lvc_off();
    lveq.stack[lveq.sp].view = v;
    lveq.stack[lveq.sp].off = 0;
    ++lveq.sp;
    lveq_enter(v);
    lveq_sync_model();
    lvc_reload(&lveq.m, -1, +1);
    if (v == LVEQ_NAME) lvkb_set_text(lveq.nm_buf);
}

static void lveq_do_leave(void);

static void lveq_pop(void) {
    int cur = lveq_cur(), prev;
    if (lveq.sp <= 1) {
        lvh_back();
        return;
    }
    lveq_leave(cur);
    --lveq.sp;
    prev = lveq_cur();
    /* Refresh underlying view's data after popping back from child screen */
    if (prev == LVEQ_HUB)
        lveq_scan_hub();
    else if (prev == LVEQ_LIB)
        lveq_scan_lib();
    else if (prev == LVEQ_PRESET)
        peq_state_load(&lveq.st), lveq_graph_eval(&lveq.pr_work, 0.0);
    else if (prev == LVEQ_BAND) {
        peq_state_load(&lveq.st);
        if (lveq.pr_work.count > 0) {
            if (lveq.bd_idx >= lveq.pr_work.count) lveq.bd_idx = lveq.pr_work.count - 1;
            lveq_graph_eval(&lveq.pr_work, lveq.pr_work.bands[lveq.bd_idx].frequency);
        }
    } else if (prev == LVEQ_TENBAND)
        peq_state_load(&lveq.st), lveq.tb_active = -1, lveq_tb_sync();
    if (cur == LVEQ_NAME && lveq.leave_how) {
        if (!lveq_pr_edited()) {
            if (lveq.leave_how == 1) {
                lveq_do_leave();
                return;
            }
            lveq_sync_model();
            lvc_reload(&lveq.m, lveq.stack[lveq.sp - 1].off, -1);
            lveq_do_leave();
            return;
        }
        lveq.leave_how = 0;
    }
    lveq_sync_model();
    lvc_reload(&lveq.m, lveq.stack[lveq.sp - 1].off, -1);
}

static int lveq_open_preset(const char *file) {
    char path[LVEQ_PATH];
    peq_error err;
    peq_preset p;
    peq_state st;
    if (!file || !file[0] || strlen(file) >= PEQ_NAME) return 0;
    snprintf(path, sizeof path, "%s/%s", PEQ_DIR, file);
    if (!peq_import_file(path, &p, &err)) {
        pod_toast(TR("Cannot read this preset"));
        return 0;
    }
    lveq_compact(&p);
    memcpy(lveq.pr_file, file, strlen(file) + 1);
    lveq.pr_saved = lveq.pr_work = p;
    lveq.pr_skipped = err.skipped;
    lveq.pr_owner = 0;
    if (peq_state_load(&st) && st.mode == PEQ_FILE && !strcmp(st.name, file)) {
        lveq_compact(&st.preset);
        if (!lveq_same_preset(&st.preset, &lveq.pr_saved)) {
            lveq.pr_work = st.preset;
            lveq.pr_owner = peqout_session();
        }
    }
    lveq_push(LVEQ_PRESET);
    return 1;
}

static void lveq_push_name(int mode, const char *initial) {
    lveq.nm_mode = mode;
    snprintf(lveq.nm_buf, sizeof lveq.nm_buf, "%s", initial ? initial : "");
    lveq_push(LVEQ_NAME);
}

static void lveq_finish_name(const char *text) {
    if (lveq.nm_mode == LVEQ_NM_RENAME) {
        char name[PEQ_NAME], from[LVEQ_PATH], to[LVEQ_PATH];
        unsigned len = lveq_clean_name(name, text);
        if (!len) {
            lveq_pop();
            return;
        }
        memcpy(name + len, ".txt", 5);
        if (!strcmp(name, lveq.pr_file)) {
            lveq_pop();
            return;
        }
        snprintf(from, sizeof from, "%s/%s", PEQ_DIR, lveq.pr_file);
        snprintf(to, sizeof to, "%s/%s", PEQ_DIR, name);
        if (strcasecmp(name, lveq.pr_file) != 0 && access(to, 0) == 0) {
            pod_toast(TR("Name already in use"));
            return;
        }
        if (rename(from, to) != 0) {
            pod_toast(TR("Not saved"));
            return;
        }
        peq_renamed(lveq.pr_file, name);
        memcpy(lveq.pr_file, name, strlen(name) + 1);
        lveq_pop();
    } else if (lveq.nm_mode == LVEQ_NM_SAVEAS) {
        char file[PEQ_NAME], prev[PEQ_NAME], path[LVEQ_PATH];
        peq_preset back, work = lveq.pr_work, saved = lveq.pr_saved;
        unsigned skipped = lveq.pr_skipped;
        if (!peq_save_new(text, &lveq.pr_work, file, &back)) return;
        memcpy(prev, lveq.pr_file, strlen(lveq.pr_file) + 1);
        memcpy(lveq.pr_file, file, strlen(file) + 1);
        lveq.pr_saved = lveq.pr_work = back;
        lveq.pr_skipped = 0;
        if (!peqout_away(lveq.pr_owner)) {
            if (!lveq_pr_commit(0)) {
                snprintf(path, sizeof path, "%s/%s", PEQ_DIR, file);
                unlink(path);
                memcpy(lveq.pr_file, prev, strlen(prev) + 1);
                lveq.pr_work = work, lveq.pr_saved = saved, lveq.pr_skipped = skipped;
                return;
            }
            lveq.pr_owner = 0;
        } else if (!peqout_session_filed(lveq.pr_owner, prev, lveq.pr_file, &lveq.pr_work)) {
            pod_toast(TR("Not saved"));
            snprintf(path, sizeof path, "%s/%s", PEQ_DIR, file);
            unlink(path);
            memcpy(lveq.pr_file, prev, strlen(prev) + 1);
            lveq.pr_work = work, lveq.pr_saved = saved, lveq.pr_skipped = skipped;
            return;
        } else {
            lveq.pr_owner = 0;
        }
        lveq_pop();
    } else { /* LVEQ_NM_TBSAVE */
        peq_state s;
        peq_preset p, back;
        char file[PEQ_NAME];
        peq_state_load(&s);
        peq_tenband(&p, s.gain, s.preamp);
        if (peq_save_new(text, &p, file, &back)) {
            pod_toast(TR("Saved as Preset"));
            lveq_pop();
        }
    }
}

/* ---------------------------------------------------------------------------
 * Action dispatch: unsaved-changes sheet, band prev/next & numeric keypad
 */
static void lveq_do_leave(void) {
    int how = lveq.leave_how;
    lveq.leave_how = 0;
    if (how == 2) {
        if (!lvh_player()) m1_open_now_playing();
    } else {
        lveq_pop();
    }
}

static void lveq_ask_save(int how) {
    lvl_choice c[4];
    if (lveq.bd_dirty) {
        lveq.bd_dirty = 0;
        lveq_pr_commit(1);
    }
    if (!lveq_pr_edited()) {
        lveq.leave_how = how;
        lveq_do_leave();
        return;
    }
    if (lvm_up()) return;
    lveq.leave_how = how;
    peq_shown(lveq.pr_title, sizeof lveq.pr_title, lveq.pr_file);
    memset(c, 0, sizeof c);
    c[0].label = TR("Save");
    c[0].id = 0;
    c[0].flags = LVM_ROW_PRIMARY;
    c[1].label = TR("Save As");
    c[1].id = 1;
    c[2].label = TR("Don't Save");
    c[2].id = 2;
    c[2].red = 1;
    c[3].label = TR("Cancel");
    c[3].id = 3;
    lvm_head(TR("Save Changes?"), lveq.pr_title, (const unsigned *)0, 0);
    lvm_alert(c, 4, LVEQ_ACT_SAVE_SHEET);
}

static void lveq_bd_goto(int dir) {
    if (lveq.pr_work.count <= 0) return;
    if (lveq.bd_dirty) {
        lveq.bd_dirty = 0;
        lveq_pr_commit(1);
    }
    lveq.bd_idx = (lveq.bd_idx + dir + lveq.pr_work.count) % lveq.pr_work.count;
    lveq_graph_eval(&lveq.pr_work, lveq.pr_work.bands[lveq.bd_idx].frequency);
    lveq_sync_model();
    lvc_redraw();
}

static void lveq_bd_open_numpad(int r) {
    peq_band *b;
    lvc_numpad_cfg cfg;
    double v;
    int khz, neg;
    if (r < 0 || r > 2 || lveq.bd_idx < 0 || lveq.bd_idx >= lveq.pr_work.count) return;
    b = &lveq.pr_work.bands[lveq.bd_idx];
    v = r == 0 ? b->frequency : r == 1 ? b->gain : b->q;
    khz = (r == 0 && v >= 1000.0);
    neg = (v < 0.0);
    if (v < 0.0) v = -v;
    if (khz) v /= 1000.0;
    pp_num(lveq.np_init, v);
    snprintf(lveq.np_range, sizeof lveq.np_range, "%s %s", TR("Range"),
             r == 0   ? "20 Hz \xe2\x80\x93 20 kHz"
             : r == 1 ? LVEQ_MINUS "24 \xe2\x80\x93 +24 dB"
                      : "0.1 \xe2\x80\x93 10");
    memset(&cfg, 0, sizeof cfg);
    cfg.tag = r;
    cfg.flags = r == 0 ? LVC_NP_KHZ : r == 1 ? LVC_NP_SIGN : 0;
    cfg.title = r == 0 ? TR("Frequency") : r == 1 ? TR("Gain") : "Q";
    cfg.range = lveq.np_range;
    cfg.unit = r == 1 ? "dB" : "";
    cfg.cancel_word = TR("Cancel");
    cfg.done_word = TR("Done");
    cfg.initial = lveq.np_init;
    cfg.neg = neg;
    cfg.khz = khz;
    lvc_numpad_open(&cfg);
}

static void lveq_bd_numpad_done(int r) {
    peq_band *b;
    const char *txt;
    int neg = 0, khz = 0, chg = 0;
    double v = 0.0;
    if (r < 0 || r > 2 || lveq.bd_idx < 0 || lveq.bd_idx >= lveq.pr_work.count) return;
    txt = lvc_numpad_result(&neg, &khz);
    if (!txt || !txt[0] || !peq_number(txt, &v)) return;
    if (neg) v = -v;
    if (r == 0 && khz) v *= 1000.0;
    b = &lveq.pr_work.bands[lveq.bd_idx];
    if (r == 0) {
        v = lveq_clamp_d(v, LVEQ_FREQ_MIN, LVEQ_FREQ_MAX);
        if (b->frequency != v) b->frequency = v, chg = 1;
    } else if (r == 1) {
        v = lveq_clamp_d(v, -24.0, 24.0);
        if (b->gain != v) b->gain = v, chg = 1;
    } else {
        v = lveq_clamp_d(v, LVEQ_Q_MIN, LVEQ_Q_MAX);
        if (b->q != v) b->q = v, chg = 1;
    }
    if (!chg) return;
    lveq.bd_dirty = 0;
    lveq_graph_eval(&lveq.pr_work, b->frequency);
    lveq_pr_commit(1);
    ++lveq.m.rev;
    lvc_redraw();
}

static void lveq_act_band(int what, int arg) {
    peq_band *b =
        (lveq.bd_idx >= 0 && lveq.bd_idx < lveq.pr_work.count) ? &lveq.pr_work.bands[lveq.bd_idx] : (peq_band *)0;
    if (!b) return;
    if (what == LVC_SEG_ACT) {
        int seg = arg & 0xFF;
        if (seg >= 0 && seg <= 2 && b->type != seg) {
            b->type = seg;
            lveq.bd_dirty = 0;
            lveq_graph_eval(&lveq.pr_work, b->frequency);
            lveq_pr_commit(1);
            ++lveq.m.rev;
            lvc_redraw();
        }
        return;
    }
    if (what == LVC_SLIDE || what == LVC_SLIDE_END) {
        int idx = (arg >> 12) & 0xFF, val = arg & 0xFFF;
        int end = (what == LVC_SLIDE_END);
        unsigned now = time_now_ms();
        int chg = 0;
        if (idx == 2) {
            double nv = lveq_bd_val(0, val / 1000.0);
            if (b->frequency != nv) b->frequency = nv, chg = 1;
        } else if (idx == 3) {
            double nv = ((int)val - 120) / 10.0;
            nv = lveq_clamp_d(nv, -LVEQ_GAIN_SLIDE, LVEQ_GAIN_SLIDE);
            if (b->gain != nv) b->gain = nv, chg = 1;
        } else if (idx == 4) {
            double nv = lveq_bd_val(2, val / 1000.0);
            if (b->q != nv) b->q = nv, chg = 1;
        }
        if (chg) {
            lveq.bd_dirty = 1;
            lveq_graph_eval(&lveq.pr_work, b->frequency);
            if (end || !lveq.bd_sent_at || now - lveq.bd_sent_at >= LVEQ_SEND_MS) {
                lveq.bd_sent_at = now;
                lveq.bd_dirty = 0;
                lveq_pr_commit(1);
            }
            ++lveq.m.rev;
            lvc_redraw();
        } else if (end && lveq.bd_dirty) {
            lveq.bd_sent_at = now;
            lveq.bd_dirty = 0;
            lveq_pr_commit(1);
        }
        return;
    }
    if (what == LVC_TAP && (arg & LVC_VAL_BIT)) {
        int idx = arg & 0xFFF;
        if (idx >= 2 && idx <= 4) lveq_bd_open_numpad(idx - 2);
    }
}

static void lveq_act_tenband_custom(int sub) {
    int b = (sub >> 8) & 0xF;
    int g2 = (sub & 0xFF) - 2 * PEQ_GAIN_MAX;
    float gf;
    int busy = lvc_custom_busy();
    unsigned now = time_now_ms();
    if (b < 0 || b >= PEQ_TENBAND) return;
    if (g2 < -2 * PEQ_GAIN_MAX) g2 = -2 * PEQ_GAIN_MAX;
    if (g2 > 2 * PEQ_GAIN_MAX) g2 = 2 * PEQ_GAIN_MAX;
    gf = (float)g2 * 0.5f;

    if (!lveq.tb_dragging) {
        peq_state_load(&lveq.st);
        lveq.tb_dragging = 1;
        lveq.tb_sent_at = 0;
    }
    if (lveq.st.gain[b] != gf) {
        if (lveq.st.curve != PEQ_CUSTOM) {
            int k;
            for (k = 0; k < PEQ_TENBAND; ++k) lveq.st.custom[k] = lveq.st.gain[k];
            lveq.st.curve = PEQ_CUSTOM;
        }
        if (lveq.st.mode == PEQ_FILE && lveq.st.name[0]) lveq.tb_replaced = 1;
        lveq.st.gain[b] = lveq.st.custom[b] = gf;
        lveq.tb_dirty = 1;
    }
    if (busy) {
        lveq.tb_active = b;
        if (lveq.tb_dirty && (!lveq.tb_sent_at || now - lveq.tb_sent_at >= LVEQ_SEND_MS)) {
            lveq.tb_sent_at = now;
            lveq.tb_dirty = 0;
            lveq.st.mode = PEQ_TENBAND_MODE;
            memset(lveq.st.name, 0, sizeof lveq.st.name);
            peq_commit(&lveq.st);
        }
    } else {
        lveq.tb_active = -1;
        lveq.tb_dragging = 0;
        if (lveq.tb_dirty) {
            lveq.tb_dirty = 0;
            lveq.st.mode = PEQ_TENBAND_MODE;
            memset(lveq.st.name, 0, sizeof lveq.st.name);
            if (!peq_commit(&lveq.st)) peq_state_load(&lveq.st);
        }
        if (lveq.tb_replaced) {
            if (lveq.st.mode == PEQ_TENBAND_MODE) pod_toast(TR("Switched to 10-Band EQ"));
            lveq.tb_replaced = 0;
        }
    }
    lveq_tb_sync();
    ++lveq.m.rev;
    lvc_redraw();
}

static void lveq_act_autoeq_tap(int idx) {
    if (idx == 0) {
        if (lveq.ae_phase == LVEQ_AE_READY && !lvkb_shown()) lvkb_show(1);
        return;
    }
    if (lveq.ae_phase == LVEQ_AE_FAIL && idx == 3) {
        lveq.ae_phase = LVEQ_AE_LIST, lveq.ae_want = 1, lveq.ae_bg = 0;
        lveq_sync_model();
        lvc_redraw();
        return;
    }
    if (lveq.ae_phase == LVEQ_AE_READY && idx >= 2 && idx < 2 + lveq.ae_nres) {
        int r = idx - 2;
        lveq_ae_row *w = &lveq.ae_rows[r];
        if (w->state == LVEQ_ROW_BUSY) return;
        if (w->state == LVEQ_ROW_SAVED) {
            if (peq_select(w->file)) {
                peq_state_load(&lveq.st);
                ++lveq.m.rev;
                lvc_redraw();
            }
            return;
        }
        if (!w->file[0]) {
            pod_toast(TR("Storage unavailable"));
            return;
        }
        if (lveq.ae_want == 2 || lveq.ae_running == 2) return;
        lveq.ae_want = 2, lveq.ae_bg = 0;
        snprintf(lveq.ae_jobpath, sizeof lveq.ae_jobpath, "%s", w->e.path);
        snprintf(lveq.ae_jobfile, sizeof lveq.ae_jobfile, "%s", w->file);
        lveq_ae_stamp(&w->e, lveq.ae_jobstamp, sizeof lveq.ae_jobstamp);
        w->state = LVEQ_ROW_BUSY;
        ++lveq.m.rev;
        lvc_redraw();
    }
}

static void lveq_act(int what, int arg) {
    int v = lveq_cur();
    if (lvp_act(what, arg)) return;

    /* Embedded LVGL keyboard events (AutoEq search & Name input) */
    if (what == LVK_CHANGE) {
        const char *txt = lvkb_text();
        if (v == LVEQ_AUTOEQ && lveq.ae_phase == LVEQ_AE_READY) {
            snprintf(lveq.ae_typed, sizeof lveq.ae_typed, "%s", txt ? txt : "");
            lveq.ae_wait_pending = 1;
            lveq.ae_wait_at = time_now_ms();
        } else if (v == LVEQ_NAME) {
            snprintf(lveq.nm_buf, sizeof lveq.nm_buf, "%s", txt ? txt : "");
        }
        return;
    }
    if (what == LVK_GO) {
        if (v == LVEQ_AUTOEQ) {
            if (lveq.ae_phase == LVEQ_AE_FAIL) {
                lveq.ae_phase = LVEQ_AE_LIST, lveq.ae_want = 1, lveq.ae_bg = 0;
                lveq_sync_model();
                lvc_redraw();
            } else {
                const char *txt = lvkb_text();
                snprintf(lveq.ae_typed, sizeof lveq.ae_typed, "%s", txt ? txt : "");
                lveq.ae_wait_pending = 0;
                lveq_ae_apply();
                lvkb_show(0);
            }
        } else if (v == LVEQ_NAME) {
            const char *txt = lvkb_text();
            lveq_finish_name(txt ? txt : lveq.nm_buf);
        }
        return;
    }
    if (what == LVK_HIDE) return;

    /* Unsaved-changes bottom sheet (Save / Save As / Don't Save / Cancel) */
    if (what == LVEQ_ACT_SAVE_SHEET) {
        if (arg == 0) {
            if (lveq_pr_save_file())
                lveq_do_leave();
            else
                lveq.leave_how = 0;
        } else if (arg == 1) {
            char shown[PEQ_NAME], init[PEQ_NAME + 24];
            peq_shown(shown, sizeof shown, lveq.pr_file);
            snprintf(init, sizeof init, "%s (%s)", shown, TR("Edited"));
            lveq_push_name(LVEQ_NM_SAVEAS, init);
        } else if (arg == 2) {
            if (lveq_pr_revert()) {
                if (v == LVEQ_BAND && lveq.pr_work.count > 0) {
                    if (lveq.bd_idx >= lveq.pr_work.count) lveq.bd_idx = lveq.pr_work.count - 1;
                    lveq_graph_eval(&lveq.pr_work, lveq.pr_work.bands[lveq.bd_idx].frequency);
                    lveq_sync_model();
                    lvc_redraw();
                }
                lveq_do_leave();
            } else
                lveq.leave_how = 0;
        } else {
            lveq.leave_how = 0;
        }
        return;
    }

    /* Numeric keypad sheet completion / cancel */
    if (what == LVC_NUMPAD_DONE) {
        if (v == LVEQ_BAND) lveq_bd_numpad_done(arg);
        return;
    }
    if (what == LVC_NUMPAD_CANCEL) return;

    /* Prev / Next band navbar capsule */
    if (what == LVEQ_ACT_BPREV || what == LVEQ_ACT_BNEXT) {
        if (v == LVEQ_BAND) lveq_bd_goto(what == LVEQ_ACT_BPREV ? -1 : 1);
        return;
    }

    /* Back / edge-pop */
    if (what == LVU_BACK || what == LVC_BACK || what == LVC_BACK_POP) {
        if (lvc_numpad_up()) {
            lvc_numpad_close();
            return;
        }
        if (lvm_up()) {
            lvm_close();
            lveq.leave_how = 0;
            return;
        }
        if (v == LVEQ_BAND || v == LVEQ_PRESET) {
            lveq_ask_save(1);
            return;
        }
        lveq_pop();
        return;
    }

    /* Navbar right button */
    if (what == LVC_RIGHT) {
        if (v == LVEQ_BAND) {
            lveq_ask_save(2);
            return;
        }
        if (v == LVEQ_PRESET && lveq_pr_edited()) {
            if (lveq_pr_save_file()) {
                lveq_sync_model();
                lvc_redraw();
            }
            return;
        }
        if (v == LVEQ_NAME) {
            const char *txt = lvkb_text();
            lveq_finish_name(txt ? txt : lveq.nm_buf);
            return;
        }
        if (!lvh_player()) m1_open_now_playing();
        return;
    }

    /* Band editor sliders / segment / pills */
    if (v == LVEQ_BAND) {
        lveq_act_band(what, arg);
        return;
    }

    /* 10-Band interactive fader bank */
    if (v == LVEQ_TENBAND && what == LVC_CUSTOM_TAP) {
        int idx = (arg >> 12) & 0xFF, sub = arg & 0xFFF;
        if (idx == 3) lveq_act_tenband_custom(sub);
        return;
    }

    if (what != LVC_TAP) return;
    {
        int idx = arg & 0xFFF;
        switch (v) {
        case LVEQ_HUB: {
            int n = lveq.hub_n;
            if (idx == 0) {
                lveq_set_flag(!*(volatile unsigned char *)EQ_FLAG);
                ++lveq.m.rev;
                lvc_redraw();
            } else if (idx == 2) {
                peq_state s;
                peq_state_load(&s);
                s.mode = PEQ_TENBAND_MODE;
                memset(s.name, 0, sizeof s.name);
                if (peq_commit(&s)) lveq.st = s;
                ++lveq.m.rev;
                lvc_redraw();
            } else if (idx >= 3 && idx < 3 + n) {
                if (peq_select(lveq.hub_files[idx - 3])) peq_state_load(&lveq.st);
                ++lveq.m.rev;
                lvc_redraw();
            } else if (idx == 4 + n) {
                lveq_push(LVEQ_TENBAND);
            } else if (idx == 5 + n) {
                lveq_push(LVEQ_LIB);
            }
            break;
        }

        case LVEQ_LIB: {
            int cur = 0;
            if (idx == cur++) {
                lveq_push(LVEQ_AUTOEQ);
                return;
            }
            if (lveq.lib_na > 0) {
                ++cur; /* AutoEq header */
                if (idx >= cur && idx < cur + lveq.lib_na) {
                    lveq_open_preset(lveq.lib_ae[idx - cur]);
                    return;
                }
                cur += lveq.lib_na;
            }
            if (lveq.lib_nc > 0) {
                ++cur; /* On Card header */
                if (idx >= cur && idx < cur + lveq.lib_nc) {
                    lveq_open_preset(lveq.lib_card[idx - cur]);
                    return;
                }
            }
            break;
        }

        case LVEQ_AUTOEQ:
            lveq_act_autoeq_tap(idx);
            break;

        case LVEQ_PRESET: {
            int nb = lveq.pr_work.count, edited = lveq_pr_edited(), cur = 2;
            lveq.leave_how = 0;
            if (idx == cur++) { /* Use Preset */
                if (edited) {
                    lveq_pr_commit(1);
                } else if (peq_select(lveq.pr_file)) {
                    peq_state_load(&lveq.st);
                }
                ++lveq.m.rev;
                lvc_redraw();
                return;
            }
            ++cur; /* Preamp */
            ++cur; /* Bands hdr */
            if (idx >= cur && idx < cur + nb) {
                lveq.bd_idx = idx - cur;
                lveq_push(LVEQ_BAND);
                return;
            }
            cur += nb;
            if (lveq.pr_skipped) ++cur;
            ++cur; /* gap */
            if (edited) {
                if (idx == cur++) { /* Save */
                    if (lveq_pr_save_file()) {
                        lveq_sync_model();
                        lvc_redraw();
                    }
                    return;
                }
                if (idx == cur++) { /* Save As New */
                    char shown[PEQ_NAME], init[PEQ_NAME + 24];
                    peq_shown(shown, sizeof shown, lveq.pr_file);
                    snprintf(init, sizeof init, "%s (%s)", shown, TR("Edited"));
                    lveq_push_name(LVEQ_NM_SAVEAS, init);
                    return;
                }
                if (idx == cur++) { /* Revert */
                    if (lveq_pr_revert()) {
                        lveq_sync_model();
                        lvc_redraw();
                    }
                    return;
                }
            }
            if (idx == cur++) { /* Rename */
                char shown[PEQ_NAME];
                peq_shown(shown, sizeof shown, lveq.pr_file);
                lveq_push_name(LVEQ_NM_RENAME, shown);
                return;
            }
            if (idx == cur) { /* Delete */
                if (!peq_ask(TR("Delete Preset?"))) return;
                if (!peq_delete(lveq.pr_file)) {
                    pod_toast(TR("Failed To Delete Preset"));
                    return;
                }
                lveq.pr_file[0] = 0;
                lveq_pop();
            }
            break;
        }

        case LVEQ_TENBAND:
            if (idx == 0) {
                lveq_push(LVEQ_TENCURVE);
            } else if (idx == 5) {
                lveq_push(LVEQ_TENPREAMP);
            } else if (idx == 7) {
                lveq_push_name(LVEQ_NM_TBSAVE, TR(peq_curve_key(lveq.st.curve)));
            } else if (idx == 8) {
                int k;
                if (lveq.st.curve == PEQ_CUSTOM) {
                    if (!peq_ask(TR("Reset 10-Band EQ?"))) return;
                    for (k = 0; k < PEQ_TENBAND; ++k) lveq.st.custom[k] = 0;
                }
                lveq.st.curve = PEQ_FLAT;
                lveq.st.preamp = PEQ_PREAMP_AUTO;
                for (k = 0; k < PEQ_TENBAND; ++k) lveq.st.gain[k] = 0;
                lveq.st.mode = PEQ_TENBAND_MODE;
                memset(lveq.st.name, 0, sizeof lveq.st.name);
                if (!peq_commit(&lveq.st)) peq_state_load(&lveq.st);
                lveq_tb_sync();
                ++lveq.m.rev;
                lvc_redraw();
            }
            break;

        case LVEQ_TENCURVE:
            if (idx >= 0 && idx < PEQ_CURVES) {
                peq_state s;
                peq_state_load(&s);
                peq_set_curve(&s, idx);
                s.mode = PEQ_TENBAND_MODE;
                memset(s.name, 0, sizeof s.name);
                if (peq_commit(&s)) {
                    lveq.st = s;
                    lveq_pop();
                }
            }
            break;

        case LVEQ_TENPREAMP:
            if (idx == 0 || (idx >= 2 && idx < 15)) {
                peq_state s;
                peq_state_load(&s);
                s.preamp = idx ? idx - 2 : PEQ_PREAMP_AUTO;
                s.mode = PEQ_TENBAND_MODE;
                memset(s.name, 0, sizeof s.name);
                if (peq_commit(&s)) {
                    lveq.st = s;
                    lveq_pop();
                }
            }
            break;

        case LVEQ_NAME:
            if (idx == 0 && !lvkb_shown()) lvkb_show(1);
            break;
        }
    }
}

/* ---------------------------------------------------------------------------
 * Periodic work & lvh_page lifecycle
 */
static int lveq_work(void) {
    int v = lveq_cur();
    if (lvp_on()) return lvp_work();
    if (v == LVEQ_TENBAND && lveq.tb_dragging && !lvc_custom_busy()) {
        /* Gesture aborted without release event: flush pending drag cleanly */
        lveq.tb_dragging = 0;
        lveq.tb_active = -1;
        if (lveq.tb_dirty) {
            lveq.tb_dirty = 0;
            lveq.st.mode = PEQ_TENBAND_MODE;
            memset(lveq.st.name, 0, sizeof lveq.st.name);
            if (!peq_commit(&lveq.st)) peq_state_load(&lveq.st);
        }
        lveq_tb_sync();
        ++lveq.m.rev;
        lvc_redraw();
        return 1;
    }
    if (v == LVEQ_AUTOEQ) {
        int did = 0;
        if (lveq.ae_want && !(pn_busy() || pn_job_busy())) lveq_ae_start_job(), did = 1;
        if (lveq.ae_running) lveq_ae_poll(), did = 1;
        if (lveq.ae_wait_pending && time_now_ms() - lveq.ae_wait_at >= LVEQ_DEBOUNCE_MS) {
            lveq.ae_wait_pending = 0;
            lveq_ae_apply();
            did = 1;
        }
        return did;
    }
    return 0;
}

static void lveq_front(void) {
    int v = lveq_cur();
    if (lveq.woke) {
        lveq.woke = 0;
        if (v == LVEQ_NAME)
            lvkb_set_text(lveq.nm_buf);
        else if (v == LVEQ_AUTOEQ)
            lvkb_set_text(lveq.ae_typed);
    }
    if (lvp_front()) return;
    if (v == LVEQ_HUB)
        lveq_scan_hub();
    else if (v == LVEQ_LIB)
        lveq_scan_lib();
    else if (v == LVEQ_TENBAND)
        peq_state_load(&lveq.st), lveq_tb_sync();
    else if (v == LVEQ_PRESET)
        peq_state_load(&lveq.st), lveq_graph_eval(&lveq.pr_work, 0.0);
    else if (v == LVEQ_BAND && lveq.bd_idx >= 0 && lveq.bd_idx < lveq.pr_work.count)
        peq_state_load(&lveq.st), lveq_graph_eval(&lveq.pr_work, lveq.pr_work.bands[lveq.bd_idx].frequency);
    else if (v == LVEQ_AUTOEQ)
        peq_state_load(&lveq.st);
    lveq_sync_model();
    lvc_redraw();
}

static lvh_park_mode lveq_park(void) {
    if (lvc_custom_busy()) return LVH_PARK_BLOCKED;
    return (lvp_on() || lveq.sp > 1) ? LVH_PARK_INTERNAL : LVH_PARK_READY;
}

static void lveq_suspend(void) {
    int v = lveq_cur();
    if (lveq.sp > 0) lveq.stack[lveq.sp - 1].off = lvc_off();
    if (v == LVEQ_NAME) {
        const char *t = lvkb_text();
        snprintf(lveq.nm_buf, sizeof lveq.nm_buf, "%s", t ? t : "");
        lveq.was_kb_shown = lvkb_shown();
    } else if (v == LVEQ_AUTOEQ) {
        const char *t = lvkb_text();
        snprintf(lveq.ae_typed, sizeof lveq.ae_typed, "%s", t ? t : "");
        lveq.was_kb_shown = lvkb_shown();
    }
}

static void lveq_sleep(void) { lveq.leave_how = 0; }

static void lveq_wake(void) {
    int v = lveq_cur();
    lveq.woke = 1;
    lveq_sync_model();
    if (v == LVEQ_NAME || v == LVEQ_AUTOEQ) {
        lvkb_sync_layer(&lveq.kb);
        lveq.kb.start_hidden = !lveq.was_kb_shown;
    }
    lvc_give(&lveq.m, lveq.sp > 0 ? lveq.stack[lveq.sp - 1].off : 0);
}

static void lveq_end(void) {
    while (lveq.sp > 0) {
        lveq_leave(lveq.stack[lveq.sp - 1].view);
        --lveq.sp;
    }
    lvp_drop();
    lveq.win = (void *)0;
}

static int lveq_begin(void *win) {
    int root = lveq.want_root == LVEQ_TENBAND ? LVEQ_TENBAND : LVEQ_HUB;
    memset(&lveq, 0, sizeof lveq);
    lveq.win = win;
    lveq.tb_active = -1;
    lvh_on_sleep(lveq_sleep);
    lvc_peq_init();
    lveq.stack[0].view = root;
    lveq.stack[0].off = 0;
    lveq.sp = 1;
    lveq_enter(root);
    lveq_sync_model();
    lvc_give(&lveq.m, -1);
    return 0;
}

static const lvh_page lveq_page = {
    .name = "equalizer",
    .view = &lvc_view,
    .begin = lveq_begin,
    .act = lveq_act,
    .work = lveq_work,
    .front = lveq_front,
    .end = lveq_end,
    .dark = lvp_dark,
    .park = lveq_park,
    .suspend = lveq_suspend,
    .wake = lveq_wake,
    .player = 1,
};

/* ---------------------------------------------------------------------------
 * Public API
 */
int lvpeq_open(void) {
    if (lveq.win && m1_is_top(lveq.win)) {
        while (lveq.sp > 1) lveq_pop();
        return 0;
    }
    lveq.want_root = LVEQ_HUB;
    return lvh_open(&lveq_page);
}

int lvpeq_tenband_open(void) {
    if (lveq.win && m1_is_top(lveq.win)) {
        if (lveq_cur() != LVEQ_TENBAND) lveq_push(LVEQ_TENBAND);
        return 0;
    }
    lveq.want_root = LVEQ_TENBAND;
    return lvh_open(&lveq_page);
}

int lvpeq_active_view(void) { return lveq.win && m1_is_top(lveq.win) ? lveq_cur() : -1; }

void lvpeq_output_changed(void) {
    int v = lvpeq_active_view();
    if (v < 0) return;
    peq_state_load(&lveq.st);
    if (v == LVEQ_HUB)
        lveq_scan_hub();
    else if (v == LVEQ_TENBAND)
        lveq_tb_sync();
    lveq_sync_model();
    lvc_redraw();
}
