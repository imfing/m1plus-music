/* The Equalizer page (docs/modules/peq.md, docs/modules/lvgl.md): one LVGL window on the card view (patch/lvgl/lvcard.c, its
 * curve and faders in patch/lvgl/lvpeq_draw.c, the keyboard in patch/lvkb.c) with a stack of views of its own, LVEQ_*.
 *
 * lveq.st is the record (patch/peq.h): the editor always works on what plays, and every change goes through lveq_commit, so it
 * is heard at once. A changed built-in curve becomes Custom. A changed file stays in the record until it is saved: lveq.saved
 * is the file's own copy.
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
#define LVEQ_ROWS 160 /* the card view's own limit (patch/lvgl/lvcard.c C_MAX_ITEMS) */
#define LVEQ_GRAPH_N 252
#define LVEQ_RATE 48000
#define LVEQ_SEND_MS 150
#define LVEQ_DEBOUNCE_MS 160
#define LVEQ_PATH (sizeof(PEQ_DIR) + PEQ_NAME + 1)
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

/* A band's sliders; a typed gain may be twice as far */
#define LVEQ_FREQ_MIN 20.0
#define LVEQ_FREQ_MAX 20000.0
#define LVEQ_GAIN_SLIDE 12.0
#define LVEQ_Q_MIN 0.1
#define LVEQ_Q_MAX 10.0

enum { LVEQ_AE_LIST = 0, LVEQ_AE_READY = 1, LVEQ_AE_FAIL = 2 };
enum { LVEQ_ROW_NEW = 0, LVEQ_ROW_BUSY = 1, LVEQ_ROW_SAVED = 2 };
enum { LVEQ_NP_BASS = 3, LVEQ_NP_TREBLE = 4 };
enum { LVEQ_NM_RENAME = 0, LVEQ_NM_SAVEAS = 1, LVEQ_NM_NEW = 2 };
enum { LVEQ_ACT_BPREV = 230, LVEQ_ACT_BNEXT, LVEQ_ACT_SAVE_SHEET, LVEQ_ACT_HOLD_SHEET };
enum { LVEQ_STAY = 0, LVEQ_GO_BACK, LVEQ_GO_PICK }; /* what follows Save Changes? */

/* What a row is: lveq.row[], which lveq_put_rows fills for the item, tap, drag and hold functions. */
enum {
    R_GAP = 1,
    R_GAP_S,
    R_DSD,
    R_SWITCH, /* the hub */
    R_PRESET,
    R_MINI,
    R_BASS,
    R_TREBLE,
    R_EDIT,
    R_GET, /* Presets */
    R_NEW,
    R_MY,
    R_CUSTOM,
    R_BUILTIN,
    R_HINT,
    R_GRAPH, /* the editor */
    R_TABS,
    R_FADERS,
    R_ADD,
    R_PREAMP,
    R_SKIPPED,
    R_SAVE,
    R_REVERT,
    R_SAVEAS,
    R_RENAME,
    R_DELETE,
    R_RESET,
    R_TYPE, /* a band */
    R_FREQ,
    R_GAIN,
    R_Q,
    R_DELBAND,
    R_EXACT,
    R_AUTO, /* Preamp */
    R_AUTONOTE,
    R_OWN,
    R_FILE = 0x100, /* + its number, as the ones below */
    R_CURVE = 0x200,
    R_BAND = 0x300,
    R_CUT = 0x400
};
#define R_KIND(r) ((r) >= R_FILE ? (r) & ~0xff : (r))
#define R_NUM(r) ((r) & 0xff)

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

static const char *const lveq_ae_form_key[4] = {"", "Over-ear", "In-ear", "Earbud"};

static struct {
    void *win;
    lvc_model m;
    lveq_frame stack[LVEQ_DEPTH];
    int sp;
    unsigned short row[LVEQ_ROWS];
    int nrow;

    /* What plays, and the playing file's own bands */
    peq_state st;
    peq_preset saved;
    int have_saved; /* saved is st.name's; 0: a built-in curve, or a changed file that cannot be read now */
    unsigned skipped; /* its lines the parser left out */
    int dirty; /* st has a change the player was not told yet */
    unsigned sent_at;
    unsigned switches; /* peqout_switches when st was read */
    int owner; /* and whose record it is, PO_* */

    /* Drawing */
    peq_engine eng;
    lvc_peqgraph_data graph;
    float base[LVC_PEQ_GRAPH_MAX];
    lvc_faders_data fd;
    char region[80], name[PEQ_NAME], title[PEQ_NAME + 24], preamp[48], automatic[48];

    /* Presets */
    char lib[PQ_ROWS][PEQ_NAME], lib_sub[PQ_ROWS][64];
    int nlib;
    char held[PEQ_NAME]; /* the file its sheet is about */

    /* The editor */
    int tab; /* 0 Sliders, 1 Bands */
    int fd_first; /* the first band on the faders */
    int bd_idx;
    int leave, leave_pick; /* LVEQ_GO_*, and the Presets row that asked */
    char np_init[16], np_range[64];

    /* AutoEq search & download */
    lvk_cfg kb;
    int woke, was_kb_shown;
    int ae_quiet; /* the output switched since the download was asked for: it is kept, and does not play */
    char ae_typed[LVEQ_AE_QMAX], ae_prev[LVEQ_AE_QMAX];
    char ae_term[LVEQ_AE_TERMS][LVEQ_AE_TERM];
    int ae_nterms, ae_qn, ae_phase, ae_fail, ae_want, ae_bg, ae_running, ae_nres;
    unsigned ae_wait_at;
    int ae_wait_pending;
    char ae_jobpath[LVEQ_AE_PATH], ae_jobfile[PEQ_NAME], ae_jobstamp[LVEQ_AE_PATH + 16];
    lveq_ae_row ae_rows[LVEQ_AE_MAX];

    /* The name entry (Rename, Save As, New Preset) */
    int nm_mode;
    char nm_file[PEQ_NAME]; /* Rename's file */
    char nm_buf[PEQ_NAME];

    /* Transient string ring for lvc_item pointers */
    char sbuf[LVEQ_BUFS][96];
    int snext;
} lveq __attribute__((section(".scratch")));

static void lveq_refresh(void);
static void lveq_update(void);
static void lveq_moved(void);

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

static int lveq_on(void) { return *(volatile unsigned char *)EQ_FLAG != 0; }

/* ---------------------------------------------------------------------------
 * What plays: the record, the playing file, and one way to change them
 */
static void lveq_file_path(char *out, const char *file) { snprintf(out, LVEQ_PATH, "%s/%s", PEQ_DIR, file); }

/* The output switched since st was read (by whichever thread): st belongs to the other one. */
static int lveq_stale(void) { return lveq.switches != peqout_switches(); }

static void lveq_load(void) {
    char path[LVEQ_PATH], was[PEQ_NAME];
    peq_error err;
    int had = lveq.have_saved && lveq.st.mode == PEQ_FILE;
    memcpy(was, lveq.st.name, sizeof was);
    peqout_hold();
    peq_state_load(&lveq.st);
    had = had && !lveq_stale();
    lveq.switches = peqout_switches(), lveq.owner = peqout_owner();
    peqout_release();
    peq_tidy(&lveq.st.preset, -1);
    lveq.dirty = lveq.have_saved = 0, lveq.skipped = 0;
    if (lveq.st.mode != PEQ_FILE) return;
    lveq_file_path(path, lveq.st.name);
    if (peq_import_file(path, &lveq.saved, &err)) {
        peq_tidy(&lveq.saved, -1);
        lveq.have_saved = 1, lveq.skipped = err.skipped;
    } else if (!lveq.st.edited) { /* the file is gone or damaged: the record still has its bands */
        lveq.saved = lveq.st.preset, lveq.have_saved = 1;
    } else {
        lveq.have_saved = had && !strcmp(was, lveq.st.name); /* (the same output's: saved is as it was) */
    }
}

/* st is the record again. The look and the read are under one hold, so that no switch comes between them unseen: 1 when the page
 * followed one. */
static int lveq_reload(void) {
    int moved;
    peqout_hold();
    moved = lveq_stale();
    if (moved)
        lveq_moved();
    else
        lveq_load();
    peqout_release();
    return moved;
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

/* A file's bands with a change that no file has. */
static int lveq_edited(void) {
    return lveq.st.mode == PEQ_FILE && !(lveq.have_saved && lveq_same_preset(&lveq.st.preset, &lveq.saved));
}

/* Before any change: 1 with the output held until peqout_release, so no switch comes between this and the write. 0, saying no: the
 * output changed and its EQ could not come (the storage), so what plays is not its own to change, and st is the record again. */
static int lveq_take_file(const char *no) {
    peqout_sync(1);
    peqout_hold();
    if (!peqout_failed()) return 1;
    if (lveq_stale())
        lvpeq_output_changed();
    else
        lveq_load();
    pod_toast(no);
    peqout_release();
    return 0;
}

/* Before st is written, as lveq_take_file (which is enough for a file: it is the same one on every output). 0 also when st was
 * stale, and the page has followed. */
static int lveq_take(void) {
    if (!lveq_take_file(TR("Not saved"))) return 0;
    if (!lveq_stale()) return 1;
    lvpeq_output_changed();
    peqout_release();
    return 0;
}

/* Tell the player. 0: the change is gone (not saved, or the output switched meanwhile), and st is the record again. */
static int lveq_commit(void) {
    int ok;
    lveq.dirty = 0;
    lveq.sent_at = time_now_ms();
    if (!lveq_take()) return 0;
    if (lveq.st.mode == PEQ_BUILTIN && lveq.st.curve == PEQ_CUSTOM) lveq.st.custom = lveq.st.preset;
    lveq.st.edited = lveq_edited();
    ok = peq_commit(&lveq.st);
    if (!ok) lveq_load();
    peqout_release();
    return ok;
}

/* The bands or the preamp changed under the user's hand. */
static void lveq_edited_now(void) {
    if (lveq.st.mode == PEQ_BUILTIN) lveq.st.curve = PEQ_CUSTOM;
    lveq.dirty = 1;
}

/* A drag: the player hears it every LVEQ_SEND_MS, and its end at once. 0 as lveq_commit. */
static int lveq_send(int end) {
    if (!lveq.dirty || (!end && time_now_ms() - lveq.sent_at < LVEQ_SEND_MS)) return 1;
    return lveq_commit();
}

/* The playing preset as shown. */
static void lveq_playing_name(char *out, unsigned size) {
    if (lveq.st.mode == PEQ_FILE)
        peq_shown(out, size, lveq.st.name);
    else
        snprintf(out, size, "%s", TR(peq_curve_key(lveq.st.curve)));
}

/* ---------------------------------------------------------------------------
 * The curves and the faders
 */
/* p's response in dB without its preamp, added to what db holds. */
static void lveq_sample(const peq_preset *p, float *db) {
    static double hz[LVEQ_GRAPH_N] __attribute__((section(".scratch"))); /* the same log grid on every drag */
    int i;
    memset(&lveq.eng, 0, sizeof lveq.eng);
    if (!peq_compile(p, LVEQ_RATE, &lveq.eng) || !lveq.eng.used) return;
    if (!hz[0])
        for (i = 0; i < LVEQ_GRAPH_N; ++i)
            hz[i] = LVEQ_FREQ_MIN * pow(LVEQ_FREQ_MAX / LVEQ_FREQ_MIN, (double)i / (LVEQ_GRAPH_N - 1));
    for (i = 0; i < LVEQ_GRAPH_N; ++i) {
        double l = 1.0, r = 1.0;
        peq_response(&lveq.eng, LVEQ_RATE, hz[i], &l, &r);
        db[i] += (float)pp_db10(l);
    }
}

/* The dB range that holds both curves. */
static void lveq_graph_range(void) {
    float top = 0;
    int i;
    lveq.graph.n = LVEQ_GRAPH_N;
    for (i = 0; i < 2 * LVEQ_GRAPH_N; ++i) {
        float d = i < LVEQ_GRAPH_N ? lveq.graph.db[i] : lveq.base[i - LVEQ_GRAPH_N];
        if (d < 0) d = -d;
        if (d > top) top = d;
    }
    lveq.graph.range = top <= 12.0f ? 12 : top <= 18.0f ? 18 : 24;
}

/* What is heard: Bass and Treble on top of the preset (lveq.base), which shows in grey under them. */
static void lveq_graph_tone(void) {
    peq_preset p;
    int tone = lveq.st.bass || lveq.st.treble;
    memcpy(lveq.graph.db, lveq.base, sizeof lveq.base);
    if (tone) {
        peq_default(&p);
        p.bypass = 0, p.count = 0;
        p.bass = lveq.st.bass, p.treble = lveq.st.treble;
        lveq_sample(&p, lveq.graph.db);
    }
    lveq_graph_range();
    lveq.graph.base = tone ? lveq.base : (const float *)0;
    lveq.graph.dim = lveq.graph.mini && !lveq_on();
}

/* The hub's graph (mini), or the editor's with a mark at a band's frequency (0: none). */
static void lveq_graph(int mini, double mark) {
    memset(&lveq.graph, 0, sizeof lveq.graph);
    memset(lveq.base, 0, sizeof lveq.base);
    lveq.graph.mini = mini;
    lveq.graph.band_x = mark >= LVEQ_FREQ_MIN ? (int)(pp_db10(mark / 20.0) / 30.0 * 256.0 + 0.5) : -1;
    lveq_sample(&lveq.st.preset, lveq.base);
    lveq_graph_tone();
}

static const char *lveq_region_key(double f) {
    static const short top[5] = {45, 180, 700, 5600, 11300};
    static const char *const key[6] = {"Sub bass · rumble",
                                       "Mid bass · punch and warmth",
                                       "Lower mids · body and fullness",
                                       "Upper mids · shouty if too much",
                                       "Treble · detail and sparkle",
                                       "Air · openness"};
    int i = 0;
    while (i < 5 && f >= top[i]) ++i;
    return key[i];
}

/* A fader's label: 31, 1.1k. */
static void lveq_fader_hz(char out[8], double f) {
    int hz = (int)(f + 0.5);
    char num[16];
    if (hz < 1000) {
        snprintf(out, 8, "%d", hz);
        return;
    }
    pp_num(num, (int)(f / 100.0 + 0.5) / 10.0);
    snprintf(out, 8, "%sk", num);
}

/* Return the frequency to mark on the graph, or zero between drags. */
static double lveq_faders(void) {
    const peq_preset *p = &lveq.st.preset;
    int c, last = p->count - LVC_FADERS;
    if (lveq.fd_first > last) lveq.fd_first = last;
    if (lveq.fd_first < 0) lveq.fd_first = 0;
    lveq.fd.n = last > 0 ? LVC_FADERS : p->count;
    for (c = 0; c < lveq.fd.n; ++c) {
        const peq_band *b = &p->bands[lveq.fd_first + c];
        lveq.fd.gain[c] = (short)(b->gain * 10.0 + (b->gain < 0 ? -0.5 : 0.5));
        lveq_fader_hz(lveq.fd.freq[c], b->frequency);
    }
    lveq.region[0] = 0;
    lveq.fd.region = lveq.region;
    if (lveq.fd.active >= 0 && lveq.fd.active < lveq.fd.n) {
        const peq_band *b = &p->bands[lveq.fd_first + lveq.fd.active];
        char f[20], g[20];
        pp_freq(f, sizeof f, b->frequency);
        pp_gain(g, sizeof g, b->gain, 1);
        snprintf(lveq.region, sizeof lveq.region, "%s" LVEQ_DOT "%s" LVEQ_DOT "%s", TR(lveq_region_key(b->frequency)),
                 f, g);
        return b->frequency;
    }
    return 0;
}

/* Calculate only the visible label: Auto scans the whole response. */
static void lveq_preamp_text(void) {
    peq_preset p;
    int editor = lveq_cur() == LVEQ_EDIT;
    double lin;
    if (editor && lveq.st.preset.automatic != 1) {
        pp_gain(lveq.preamp, sizeof lveq.preamp, lveq.st.preset.preamp, 1);
        return;
    }
    peq_playing(&lveq.st, &p);
    p.automatic = 1;
    lin = peq_preamp_gain(&p, LVEQ_RATE);
    pp_gain(lveq.automatic, sizeof lveq.automatic, pp_db10(lin * lin), 1);
    if (editor) snprintf(lveq.preamp, sizeof lveq.preamp, "%s" LVEQ_DOT "%s", TR("Auto"), lveq.automatic);
}

static void lveq_cut_text(char *out, unsigned size, int cut) {
    char num[24];
    m1_fmt(num, sizeof num, TR("%d dB"), cut);
    snprintf(out, size, "%s%s", cut > 0 ? LVEQ_MINUS : "", num);
}

/* The preset with a given preamp the Preamp page's whole numbers do not have, or NULL. */
static const peq_preset *lveq_own_preamp(void) {
    const peq_preset *p = lveq.have_saved ? &lveq.saved : &lveq.st.preset;
    int k;
    if (p->automatic != 2) return (const peq_preset *)0;
    k = (int)-p->preamp;
    return p->preamp > 0 || k > PEQ_GAIN_MAX || p->preamp != -k ? p : (const peq_preset *)0;
}

/* ---------------------------------------------------------------------------
 * Preset files
 */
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

/* Under the same output hold as the write. A successful commit already has the
 * file's parsed bands. Only a failed write needs to recover from disk. */
static int lveq_file_result(int ok, const peq_state *next, unsigned skipped) {
    if (ok) {
        lveq.st = *next;
        lveq.saved = next->preset;
        lveq.have_saved = 1, lveq.skipped = skipped, lveq.dirty = 0;
    } else
        lveq_load();
    return ok;
}

static int lveq_apply_file(const char *file, const peq_preset *p, unsigned skipped, int enable) {
    peq_state next = lveq.st;
    next.preset = *p;
    return lveq_file_result(peq_apply_file(&next, file, enable), &next, skipped);
}

/* Save: the playing bands into their file. */
static int lveq_save_file(void) {
    char path[LVEQ_PATH], stamp[300];
    peq_preset back;
    int ok;
    if (!lveq_take()) return 0;
    lveq_file_path(path, lveq.st.name);
    lveq_read_edited_stamp(path, stamp, sizeof stamp);
    ok = peq_store(path, &lveq.st.preset, stamp, &back);
    if (ok)
        ok = lveq_apply_file(lveq.st.name, &back, 0, PEQ_KEEP_SWITCH);
    else
        pod_toast(TR("Not saved"));
    peqout_release();
    return ok;
}

/* Don't Save: the file's own bands play again. */
static int lveq_revert(void) {
    int ok = 1;
    if (!lveq_take()) return 0;
    if (lveq.have_saved) { /* (else there is nothing to go back to: the bands play until another preset is chosen) */
        lveq.st.preset = lveq.saved, lveq.st.edited = 0;
        ok = peq_record(&lveq.st);
        if (!ok) lveq_load();
    }
    peqout_release();
    return ok;
}

/* Save As: a new file of the playing bands, which plays from now on. */
static int lveq_save_as(const char *text) {
    char file[PEQ_NAME], path[LVEQ_PATH];
    peq_preset back;
    int ok;
    if (!lveq_take()) return 0;
    ok = peq_save_new(text, &lveq.st.preset, file, &back);
    if (ok) {
        ok = lveq_apply_file(file, &back, 0, PEQ_KEEP_SWITCH);
        if (!ok) {
            lveq_file_path(path, file);
            unlink(path);
        } else
            pod_toast(TR("Saved as Preset"));
    }
    peqout_release();
    return ok;
}

static int lveq_select(const char *file) {
    peq_state next;
    unsigned skipped = 0;
    int ok;
    if (!lveq_take()) return 0;
    ok = peq_select(file, &next, &skipped);
    lveq_file_result(ok, &next, skipped);
    peqout_release();
    return ok;
}

static void lveq_scan_lib(void) {
    int i;
    lveq.nlib = peq_list(lveq.lib, PQ_ROWS, (int *)0);
    for (i = 0; i < lveq.nlib; ++i)
        if (!lveq_lib_stamp(lveq.lib[i], lveq.lib_sub[i], sizeof lveq.lib_sub[0]))
            snprintf(lveq.lib_sub[i], sizeof lveq.lib_sub[0], "%s", TR("On card"));
}

/* ---------------------------------------------------------------------------
 * A band's sliders: t 0..1 along the track. Gain uses tenths of a dB.
 */
static int lveq_bd_max(int r) { return r == R_GAIN ? (int)(20 * LVEQ_GAIN_SLIDE) : 1000; }

static double lveq_bd_t(int r, const peq_band *b) {
    if (r == R_FREQ) return lveq_clamp_d(pp_db10(b->frequency / LVEQ_FREQ_MIN) / 30.0, 0.0, 1.0);
    if (r == R_GAIN) return lveq_clamp_d((b->gain + LVEQ_GAIN_SLIDE) / (2.0 * LVEQ_GAIN_SLIDE), 0.0, 1.0);
    return lveq_clamp_d(pp_db10(b->q / LVEQ_Q_MIN) / 20.0, 0.0, 1.0);
}

static double lveq_bd_val(int r, int val) {
    double t = lveq_clamp_d((double)val / lveq_bd_max(r), 0.0, 1.0);
    if (r == R_FREQ) {
        double f = LVEQ_FREQ_MIN * pow(LVEQ_FREQ_MAX / LVEQ_FREQ_MIN, t);
        double step = f < 100 ? 0.1 : f < 1000 ? 1 : f < 10000 ? 10 : 100;
        return lveq_clamp_d((int)(f / step + 0.5) * step, LVEQ_FREQ_MIN, LVEQ_FREQ_MAX);
    }
    if (r == R_GAIN) {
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
    lveq_refresh();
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
    else if (!lveq.ae_quiet && lveq_take()) {
        peq_tidy(&p, -1);
        lveq_apply_file(lveq.ae_jobfile, &p, err.skipped, PEQ_TURN_ON);
        peqout_release();
    }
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
 * Rows
 */
static void lveq_row(int r) {
    if (lveq.nrow < LVEQ_ROWS) lveq.row[lveq.nrow++] = (unsigned short)r;
}

static void lveq_put_rows(int v) {
    const peq_preset *p = &lveq.st.preset;
    int i, file = lveq.st.mode == PEQ_FILE;
    lveq.nrow = 0;
    switch (v) {
    case LVEQ_HUB:
        lveq_row(R_SWITCH);
        lveq_row(R_GAP_S);
        lveq_row(R_PRESET);
        lveq_row(R_MINI);
        lveq_row(R_GAP_S);
        lveq_row(R_BASS);
        lveq_row(R_TREBLE);
        lveq_row(R_GAP_S);
        lveq_row(R_EDIT);
        lveq_row(R_DSD);
        break;
    case LVEQ_LIB:
        lveq_row(R_GET);
        lveq_row(R_NEW);
        lveq_row(R_MY);
        lveq_row(R_CUSTOM);
        for (i = 0; i < lveq.nlib; ++i) lveq_row(R_FILE + i);
        lveq_row(R_BUILTIN);
        for (i = PEQ_FLAT; i < PEQ_CUSTOM; ++i) lveq_row(R_CURVE + i);
        lveq_row(R_HINT);
        break;
    case LVEQ_EDIT:
        lveq_row(R_GRAPH);
        lveq_row(R_TABS);
        if (!lveq.tab && p->count) {
            lveq_row(R_FADERS);
        } else {
            for (i = 0; i < p->count; ++i) lveq_row(R_BAND + i);
            lveq_row(R_ADD);
        }
        lveq_row(R_GAP);
        lveq_row(R_PREAMP);
        if (lveq.skipped) lveq_row(R_SKIPPED);
        lveq_row(R_GAP);
        if (lveq_edited()) {
            lveq_row(R_SAVE);
            if (lveq.have_saved) lveq_row(R_REVERT);
        }
        lveq_row(R_SAVEAS);
        if (file) {
            lveq_row(R_RENAME);
            lveq_row(R_DELETE);
        } else if (lveq.st.curve == PEQ_CUSTOM) {
            lveq_row(R_RESET);
        }
        lveq_row(R_DSD);
        break;
    case LVEQ_BAND:
        lveq_row(R_GRAPH);
        lveq_row(R_TYPE);
        lveq_row(R_FREQ);
        lveq_row(R_GAIN);
        lveq_row(R_Q);
        if (p->count > 1) {
            lveq_row(R_GAP);
            lveq_row(R_DELBAND);
        }
        lveq_row(R_EXACT);
        break;
    case LVEQ_PREAMP:
        lveq_row(R_AUTO);
        lveq_row(R_AUTONOTE);
        if (lveq_own_preamp()) lveq_row(R_OWN);
        for (i = 0; i <= PEQ_GAIN_MAX; ++i) lveq_row(R_CUT + i);
        break;
    }
}

/* 1: the Presets row is what plays. */
static int lveq_plays(int r) {
    if (R_KIND(r) == R_FILE) return lveq.st.mode == PEQ_FILE && !strcmp(lveq.st.name, lveq.lib[R_NUM(r)]);
    if (r != R_CUSTOM && R_KIND(r) != R_CURVE) return 0;
    return lveq.st.mode == PEQ_BUILTIN && lveq.st.curve == (r == R_CUSTOM ? PEQ_CUSTOM : R_NUM(r));
}

static void lveq_bands_text(char *out, int n) { m1_fmt(out, 96, TR(n == 1 ? "%d band" : "%d bands"), n); }

static void lveq_as_row(lvc_item *out, int tail, const char *title, const char *value) {
    out->kind = LVC_ROW, out->tail = (unsigned char)tail;
    out->title = title, out->value = value;
}

static void lveq_as_note(lvc_item *out, const char *text) { out->kind = LVC_NOTE, out->title = text; }

static void lveq_as_custom(lvc_item *out, int kind, int h, const void *data) {
    out->kind = LVC_CUSTOM, out->tail = (unsigned char)kind, out->flags = LVC_F_CARD;
    out->max_v = h, out->extra = data;
}

static void lveq_as_tone(lvc_item *out, const char *title, int tenths) {
    char *b = lveq_str();
    pp_gain(b, 96, tenths / 10.0, 1);
    out->kind = LVC_SLIDER, out->tail = LVC_SL_FINE;
    out->flags = LVC_F_CENTER | LVC_F_VALTAP | (lveq_on() ? 0 : LVC_F_DIM);
    out->title = title, out->value = b;
    out->max_v = 2 * PEQ_TONE_MAX, out->step = 1; /* tenths of a dB */
    out->val = tenths + PEQ_TONE_MAX;
}

static void lveq_as_band_slider(lvc_item *out, int r, const char *title, const peq_band *b) {
    char *v = lveq_str();
    out->kind = LVC_SLIDER, out->tail = LVC_SL_SLIM, out->flags = LVC_F_VALTAP;
    out->title = title, out->value = v;
    out->max_v = lveq_bd_max(r), out->step = r == R_GAIN ? 5 : 10;
    out->val = (int)(lveq_bd_t(r, b) * out->max_v + 0.5);
    if (r == R_FREQ) {
        pp_freq(v, 96, b->frequency);
    } else if (r == R_Q) {
        pp_qtext(v, 96, b->q);
    } else {
        pp_gain(v, 96, b->gain, 1);
        out->flags |= LVC_F_CENTER;
    }
}

static void lveq_ae_item(int i, lvc_item *out) {
    if (i == 0) {
        out->kind = LVC_FIELD;
        out->flags = LVC_F_ACTIVE;
        out->sub = TR("Search");
        out->value = lveq.ae_typed;
        return;
    }
    if (i == 1 && !(lveq.ae_phase == LVEQ_AE_READY && lveq.ae_nres > 0)) {
        out->kind = LVC_GAP;
        return;
    }
    if (lveq.ae_phase == LVEQ_AE_LIST) {
        lveq_as_row(out, LVC_TAIL_SPINNER, TR("Downloading List…"), (const char *)0);
        out->flags = LVC_F_NOTAP;
    } else if (lveq.ae_phase == LVEQ_AE_FAIL && i == 2) {
        lveq_as_note(out, TR(lveq_ae_word(lveq.ae_fail)));
        out->flags = LVC_F_CENTER;
    } else if (lveq.ae_phase == LVEQ_AE_FAIL) {
        out->kind = LVC_PILL;
        out->flags = LVC_F_ACCENT;
        out->title = TR("Try Again");
    } else if (lveq.ae_nres <= 0) {
        lveq_as_note(out, lveq.ae_nterms ? TR("No Results") : TR("Search"));
        out->flags = LVC_F_CENTER;
    } else if (i == 1) {
        out->kind = LVC_HDR;
        out->title = TR("AutoEq");
    } else if (i - 2 < lveq.ae_nres) {
        const lveq_ae_row *w = &lveq.ae_rows[i - 2];
        char *sub = lveq_str();
        lveq_as_row(out, LVC_TAIL_PLUS, w->e.name, (const char *)0);
        out->sub = sub;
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
        }
    }
}

static void lveq_item(int i, lvc_item *out) {
    int v = lveq_cur(), r, n;
    const peq_preset *p = &lveq.st.preset;
    const peq_band *b = &p->bands[lveq.bd_idx];
    if (v == LVEQ_AUTOEQ) {
        lveq_ae_item(i, out);
        return;
    }
    if (v == LVEQ_NAME) {
        if (i) {
            lveq_as_note(out, lveq.nm_mode == LVEQ_NM_RENAME ? TR("Enter a new name for this preset.")
                                                             : TR("Enter a name for the preset file."));
            return;
        }
        out->kind = LVC_FIELD;
        out->flags = LVC_F_ACTIVE;
        out->sub = TR("Preset name");
        out->value = lveq.nm_buf;
        return;
    }
    if (i < 0 || i >= lveq.nrow) return;
    r = lveq.row[i], n = R_NUM(r);
    switch (R_KIND(r)) {
    case R_GAP:
    case R_GAP_S:
        out->kind = LVC_GAP;
        out->max_v = r == R_GAP_S ? 10 : 0;
        break;
    case R_DSD:
        lveq_as_note(out, TR("EQ is not applied to DSD."));
        break;

    case R_SWITCH:
        lveq_as_row(out, LVC_TAIL_SWITCH, TR("Equalizer"), (const char *)0);
        out->sub = TR(peqout_key(lveq.owner));
        out->glyph = "pod_ci_sliders_vertical";
        out->val = lveq_on();
        break;
    case R_PRESET:
        lveq_as_row(out, LVC_TAIL_VALUE, TR("Preset"), lveq.title);
        break;
    case R_MINI:
        lveq_as_custom(out, LVC_CUST_PEQGRAPH, 76, &lveq.graph);
        out->flags |= LVC_F_VALTAP;
        break;
    case R_BASS:
        lveq_as_tone(out, TR("Bass"), lveq.st.bass);
        break;
    case R_TREBLE:
        lveq_as_tone(out, TR("Treble"), lveq.st.treble);
        break;
    case R_EDIT: {
        char *t = lveq_str();
        lveq_bands_text(t, p->count);
        lveq_as_row(out, LVC_TAIL_VALUE, TR("Edit Bands"), t);
        break;
    }

    case R_GET:
        lveq_as_row(out, LVC_TAIL_CHEVRON, TR("Download from AutoEq"), (const char *)0);
        out->glyph = "pod_ci_download";
        break;
    case R_NEW:
        lveq_as_row(out, LVC_TAIL_NONE, TR("New Preset"), (const char *)0);
        out->glyph = "pod_ci_plus";
        break;
    case R_MY:
    case R_BUILTIN:
        out->kind = LVC_HDR;
        out->title = r == R_MY ? TR("My Presets") : TR("Built-in");
        break;
    case R_CUSTOM: {
        char *t = lveq_str();
        lveq_bands_text(t, lveq.st.custom.count);
        lveq_as_row(out, LVC_TAIL_CHECK, TR("Custom"), (const char *)0);
        out->sub = t;
        out->val = lveq_plays(r);
        break;
    }
    case R_FILE: {
        char *t = lveq_str();
        peq_shown(t, 96, lveq.lib[n]);
        lveq_as_row(out, LVC_TAIL_CHECK, t, (const char *)0);
        out->sub = lveq.lib_sub[n];
        out->val = lveq_plays(r);
        break;
    }
    case R_CURVE:
        lveq_as_row(out, LVC_TAIL_CHECK, TR(peq_curve_key(n)), (const char *)0);
        out->val = lveq_plays(r);
        break;
    case R_HINT:
        lveq_as_note(out, lveq.nlib ? TR("Hold a preset to rename or delete it.")
                                    : TR("Copy APO .txt files into EQ on the card to add presets."));
        break;

    case R_GRAPH:
        lveq_as_custom(out, LVC_CUST_PEQGRAPH, 136, &lveq.graph);
        break;
    case R_TABS:
        out->kind = LVC_SEG;
        out->title = TR("Sliders");
        out->sub = TR("Bands");
        out->val = lveq.tab;
        break;
    case R_FADERS:
        lveq_as_custom(out, LVC_CUST_FADERS, 192, &lveq.fd);
        break;
    case R_BAND: {
        char *f = lveq_str(), *s = lveq_str(), *g = lveq_str();
        pp_freq(f, 96, p->bands[n].frequency);
        pp_line(s, 96, &p->bands[n]);
        pp_gain(g, 96, p->bands[n].gain, 1);
        lveq_as_row(out, LVC_TAIL_VALUE, f, g);
        out->sub = s;
        break;
    }
    case R_ADD:
        lveq_as_row(out, LVC_TAIL_NONE, TR("Add Band"), (const char *)0);
        out->glyph = "pod_ci_plus";
        if (p->count >= PEQ_BANDS) out->flags = LVC_F_DIM;
        break;
    case R_PREAMP:
        lveq_as_row(out, LVC_TAIL_VALUE, TR("Preamp"), lveq.preamp);
        break;
    case R_SKIPPED: {
        char *t = lveq_str();
        m1_fmt(t, 96,
               TR(lveq.skipped == 1 ? "%d line not supported was skipped." : "%d lines not supported were skipped."),
               (int)lveq.skipped);
        lveq_as_note(out, t);
        break;
    }
    case R_SAVE:
        lveq_as_row(out, LVC_TAIL_NONE, TR("Save"), (const char *)0);
        out->flags = LVC_F_ACCENT;
        break;
    case R_REVERT:
        lveq_as_row(out, LVC_TAIL_NONE, TR("Don't Save"), (const char *)0);
        break;
    case R_SAVEAS:
        lveq_as_row(out, LVC_TAIL_NONE, TR("Save as New Preset"), (const char *)0);
        break;
    case R_RENAME:
        lveq_as_row(out, LVC_TAIL_NONE, TR("Rename Preset"), (const char *)0);
        break;
    case R_DELETE:
    case R_RESET:
    case R_DELBAND:
        lveq_as_row(out, LVC_TAIL_NONE,
                    r == R_DELETE  ? TR("Delete Preset")
                    : r == R_RESET ? TR("Reset")
                                   : TR("Delete Band"),
                    (const char *)0);
        out->flags = LVC_F_RED;
        break;

    case R_TYPE:
        out->kind = LVC_SEG;
        out->title = TR("Peak");
        out->sub = TR("Low shelf");
        out->value = TR("High shelf");
        out->val = b->type;
        break;
    case R_FREQ:
        lveq_as_band_slider(out, r, TR("Frequency"), b);
        break;
    case R_GAIN:
        lveq_as_band_slider(out, r, TR("Gain"), b);
        break;
    case R_Q:
        lveq_as_band_slider(out, r, "Q", b);
        break;
    case R_EXACT:
        lveq_as_note(out, TR("Tap a value to type it exactly."));
        break;

    case R_AUTO:
        lveq_as_row(out, LVC_TAIL_CHECK, TR("Auto"), (const char *)0);
        out->sub = lveq.automatic;
        out->val = p->automatic == 1;
        break;
    case R_AUTONOTE:
        lveq_as_note(out, TR("Auto reduces the level to help prevent distortion from EQ boosts."));
        break;
    case R_OWN: {
        const peq_preset *own = lveq_own_preamp();
        char *t = lveq_str();
        if (!own) break;
        pp_gain(t, 96, own->preamp, 1);
        lveq_as_row(out, LVC_TAIL_CHECK, t, (const char *)0);
        out->val = p->automatic != 1 && p->preamp == own->preamp;
        break;
    }
    case R_CUT: {
        char *t = lveq_str();
        lveq_cut_text(t, 96, n);
        lveq_as_row(out, LVC_TAIL_CHECK, t, (const char *)0);
        out->val = p->automatic != 1 && p->preamp == -n;
        break;
    }
    }
}

static int lveq_can_hold(int i) {
    return lveq_cur() == LVEQ_LIB && i >= 0 && i < lveq.nrow && R_KIND(lveq.row[i]) == R_FILE;
}

/* ---------------------------------------------------------------------------
 * The model, and the stack of views
 */
static void lveq_sync_model(void) {
    int v = lveq_cur();
    lvc_model *m = &lveq.m;
    m->item = lveq_item;
    m->hold = lveq_can_hold;
    m->can_edge_pop = lveq.sp > 1;
    m->kb = (const lvk_cfg *)0;
    m->large_title = 0;
    m->right_kind = 1;
    m->right_text = (const char *)0;
    m->nav = (const lvu_nav *)0;
    m->nnav = 0;
    m->title_end = 0;
    lveq_put_rows(v);
    m->count = lveq.nrow;
    lveq_playing_name(lveq.name, sizeof lveq.name);
    snprintf(lveq.title, sizeof lveq.title, "%s", lveq.name);
    switch (v) {
    case LVEQ_HUB:
        if (lveq_edited()) snprintf(lveq.title, sizeof lveq.title, "%s (%s)", lveq.name, TR("Edited"));
        m->title = TR("Equalizer");
        m->large_title = 1;
        break;
    case LVEQ_LIB:
        m->title = TR("Presets");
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
    case LVEQ_EDIT:
    case LVEQ_BAND:
        m->title = lveq.title;
        if (v == LVEQ_BAND) m1_fmt(lveq.title, sizeof lveq.title, TR("Band %d"), lveq.bd_idx + 1);
        if (v == LVEQ_BAND || (!lveq.tab && lveq.st.preset.count > LVC_FADERS)) {
            m->nav = lveq_band_nav;
            m->nnav = 4;
            m->title_end = NAV_CF_X;
        }
        break;
    case LVEQ_PREAMP:
        m->title = TR("Preamp");
        break;
    case LVEQ_NAME:
        m->title = lveq.nm_mode == LVEQ_NM_RENAME ? TR("Rename Preset")
                   : lveq.nm_mode == LVEQ_NM_NEW  ? TR("New Preset")
                                                  : TR("Save As");
        m->right_kind = 2;
        m->right_text = TR("Done");
        m->kb = &lveq.kb;
        m->count = 2;
        break;
    }
    ++m->rev;
}

/* What the view shows, worked out again from st. */
static void lveq_refresh(void) {
    int n = lveq.st.preset.count;
    switch (lveq_cur()) {
    case LVEQ_HUB:
        lveq_graph(1, 0);
        break;
    case LVEQ_LIB:
        lveq_scan_lib();
        break;
    case LVEQ_EDIT:
        lveq_graph(0, lveq_faders());
        if (lveq.fd.active < 0) lveq_preamp_text(); /* below the faders: not while one is dragged */
        break;
    case LVEQ_BAND:
        if (lveq.bd_idx >= n) lveq.bd_idx = n - 1;
        if (lveq.bd_idx < 0) lveq.bd_idx = 0;
        lveq_graph(0, lveq.st.preset.bands[lveq.bd_idx].frequency);
        break;
    case LVEQ_PREAMP:
        lveq_preamp_text();
        break;
    }
    lveq_sync_model();
}

static void lveq_update(void) {
    lveq_refresh();
    lvc_redraw();
}

/* The same with a new navbar, where the view stands. */
static void lveq_rebuild(void) {
    lveq_refresh();
    lvc_reload(&lveq.m, lvc_off(), 0);
}

static void lveq_leave_view(int v) {
    if (v == LVEQ_AUTOEQ) {
        if (lveq.ae_running && pn_job_busy()) pn_cancel(PN_K_EQ);
        lveq.ae_running = lveq.ae_want = lveq.ae_wait_pending = 0;
    }
}

static void lveq_enter(int v) {
    if (v == LVEQ_NAME) {
        lvkb_config(&lveq.kb, TR("Preset name"), TR("Done"), PEQ_NAME - 5, 0);
    } else if (v == LVEQ_EDIT) {
        lveq.fd_first = 0, lveq.fd.active = -1;
    } else if (v == LVEQ_AUTOEQ) {
        lveq.ae_typed[0] = lveq.ae_prev[0] = 0;
        lveq.ae_nterms = lveq.ae_qn = lveq.ae_nres = 0;
        lveq.ae_want = lveq.ae_bg = lveq.ae_running = lveq.ae_wait_pending = 0;
        lveq.ae_jobpath[0] = 0;
        lvkb_config(&lveq.kb, TR("Search"), TR("Search"), LVEQ_AE_QMAX - 1, 0);
        pn_eq_reset();
        if (!access(PN_EQ_INDEX, F_OK)) {
            lveq.ae_phase = LVEQ_AE_READY;
            if (lveq_ae_stale()) lveq.ae_want = 1, lveq.ae_bg = 1;
        } else {
            lveq.ae_phase = LVEQ_AE_LIST;
            lveq.ae_want = 1, lveq.ae_bg = 0;
            lveq.kb.start_hidden = 1;
        }
    }
}

/* Nothing opens over the name entry: v takes its place. */
static void lveq_push(int v) {
    int over = lveq_cur() == LVEQ_NAME, i;
    if (over)
        --lveq.sp;
    else if (lveq.sp >= LVEQ_DEPTH)
        return;
    else if (lveq.sp > 0)
        lveq.stack[lveq.sp - 1].off = lvc_off();
    lveq.stack[lveq.sp].view = v;
    lveq.stack[lveq.sp].off = 0;
    ++lveq.sp;
    lveq_enter(v);
    lveq_refresh();
    lvc_reload(&lveq.m, -1, over ? +3 : +1);
    if (v == LVEQ_NAME) lvkb_set_text(lveq.nm_buf);
    if (v == LVEQ_LIB)
        for (i = 0; i < lveq.nrow; ++i)
            if (lveq_plays(lveq.row[i])) lvc_show_item(i);
}

static void lveq_pop(void) {
    if (lveq.sp <= 1) {
        lvh_back();
        return;
    }
    lveq_leave_view(lveq_cur());
    --lveq.sp;
    lveq_refresh();
    lvc_reload(&lveq.m, lveq.stack[lveq.sp - 1].off, -1);
}

/* The view under the name entry closes, unseen. */
static void lveq_drop_under(void) {
    --lveq.sp;
    lveq.stack[lveq.sp - 1] = lveq.stack[lveq.sp];
    lvc_reload(&lveq.m, 0, -2);
}

/* The list or the editor closes, and the name entry over it. */
static void lveq_close(void) {
    if (lveq_cur() == LVEQ_NAME) lveq_drop_under();
    lveq_pop();
}

static void lveq_push_name(int mode, const char *initial) {
    lveq.nm_mode = mode;
    snprintf(lveq.nm_buf, sizeof lveq.nm_buf, "%s", initial);
    lveq_push(LVEQ_NAME);
}

/* The output switched: st belongs to the other one. What was open on its bands closes, a drag ends, and a preset on its way in
 * does not play here: New Preset closes, a download is only kept. AutoEq stays open unless this output's bands are changed (its
 * presets play without a question, which the list asks first). */
static void lveq_moved(void) {
    int v = lveq_cur();
    lveq.leave = LVEQ_STAY, lveq.fd.active = -1;
    if (lvc_numpad_up()) lvc_numpad_close();
    if (lvm_up()) lvm_close();
    lveq_load();
    lveq.ae_quiet = 1;
    if (v == LVEQ_BAND || v == LVEQ_PREAMP || (v == LVEQ_NAME && lveq.nm_mode != LVEQ_NM_RENAME) ||
        (v == LVEQ_AUTOEQ && lveq_edited()))
        lveq_pop();
    else if (v == LVEQ_NAME || v == LVEQ_AUTOEQ)
        lveq_update();
    else
        lveq_rebuild();
}

/* ---------------------------------------------------------------------------
 * Presets: choosing, saving, renaming, deleting
 */
static void lveq_pick(int r) {
    int k = R_KIND(r), ok = 1;
    if (k == R_GET) {
        lveq_push(LVEQ_AUTOEQ);
        return;
    }
    if (k == R_NEW) {
        lveq_push_name(LVEQ_NM_NEW, TR("New Preset"));
        return;
    }
    if (lveq_plays(r)) {
        if (!lveq_on() && (ok = lveq_take())) {
            peq_set_flag(1);
            peqout_release();
        }
    } else if (k == R_FILE) {
        ok = lveq_select(lveq.lib[R_NUM(r)]);
    } else {
        peq_set_curve(&lveq.st, k == R_CUSTOM ? PEQ_CUSTOM : R_NUM(r));
        lveq.have_saved = 0, lveq.skipped = 0;
        ok = lveq_commit();
    }
    if (ok)
        lveq_close();
    else if (lveq_cur() == LVEQ_NAME)
        lveq_pop();
    else
        lveq_rebuild();
}

static void lveq_go(void) {
    int how = lveq.leave;
    lveq.leave = LVEQ_STAY;
    if (how == LVEQ_GO_PICK)
        lveq_pick(lveq.leave_pick);
    else if (how == LVEQ_GO_BACK)
        lveq_close();
}

/* Leave the playing bands, by Back or for another preset: a changed file asks first (Back only when it can be undone: the
 * bands play on). */
static void lveq_leave(int how, int pick) {
    lvl_choice c[4];
    if (lvm_up()) return;
    if (lveq.dirty && !lveq_commit()) return;
    lveq.leave = how, lveq.leave_pick = pick;
    if (!lveq_edited() || (how == LVEQ_GO_PICK ? lveq_plays(pick) : !lveq.have_saved)) {
        lveq_go();
        return;
    }
    memset(c, 0, sizeof c);
    c[0].label = TR("Save");
    c[0].flags = LVM_ROW_PRIMARY;
    c[1].label = TR("Save As");
    c[1].id = 1;
    c[2].label = TR("Don't Save");
    c[2].id = 2;
    c[2].red = 1;
    c[3].label = TR("Cancel");
    c[3].id = 3;
    lvm_head(TR("Save Changes?"), lveq.name, (const unsigned *)0, 0);
    lvm_alert(c, 4, LVEQ_ACT_SAVE_SHEET);
}

static void lveq_ask_save_as(void) {
    char init[PEQ_NAME + 24];
    if (lveq_edited())
        snprintf(init, sizeof init, "%s (%s)", lveq.name, TR("Edited"));
    else
        snprintf(init, sizeof init, "%s%s", lveq.name, lveq.st.mode == PEQ_FILE ? " 2" : "");
    lveq_push_name(LVEQ_NM_SAVEAS, init);
}

static void lveq_save_answer(int id) { /* LVM_NONE: closed by a tap beside it */
    if (id == 1) {
        lveq_ask_save_as();
        return;
    }
    if (id == 0 ? lveq_save_file() : id == 2 ? lveq_revert() : 0) {
        lveq_go();
        return;
    }
    lveq.leave = LVEQ_STAY;
    lveq_update();
}

static void lveq_ask_rename(const char *file) {
    char shown[PEQ_NAME];
    snprintf(lveq.nm_file, sizeof lveq.nm_file, "%s", file);
    peq_shown(shown, sizeof shown, file);
    lveq_push_name(LVEQ_NM_RENAME, shown);
}

/* 1: the name is taken, or there is nothing to do. */
static int lveq_rename(const char *text) {
    char name[PEQ_NAME], from[LVEQ_PATH], to[LVEQ_PATH];
    unsigned len = peq_clean_name(name, text);
    int ok;
    if (!len) return 1;
    memcpy(name + len, ".txt", 5);
    if (!strcmp(name, lveq.nm_file)) return 1;
    lveq_file_path(from, lveq.nm_file);
    lveq_file_path(to, name);
    if (strcasecmp(name, lveq.nm_file) != 0 && access(to, 0) == 0) {
        pod_toast(TR("Name already in use"));
        return 0;
    }
    if (!lveq_take_file(TR("Not saved"))) return 0;
    ok = rename(from, to) == 0;
    if (ok) {
        peq_renamed(lveq.nm_file, name);
        lveq_reload();
    } else
        pod_toast(TR("Not saved"));
    peqout_release();
    return ok;
}

/* New Preset: a file of ten flat bands, which plays, with its editor over the hub. */
static void lveq_new(const char *text) {
    static const float flat[PEQ_TENBAND];
    char file[PEQ_NAME];
    peq_preset p, back;
    int ok;
    peq_tenband(&p, flat, PEQ_PREAMP_AUTO);
    if (!lveq_take()) return;
    ok = peq_save_new(text, &p, file, &back) ? lveq_apply_file(file, &back, 0, PEQ_TURN_ON) : -1;
    peqout_release();
    if (ok < 0) return;
    if (!ok) {
        lveq_pop();
        return;
    }
    lveq_drop_under();
    lveq_push(LVEQ_EDIT);
}

static void lveq_name_done(void) {
    const char *t = lvkb_text();
    if (!t) t = lveq.nm_buf;
    if (lveq.nm_mode == LVEQ_NM_NEW) {
        lveq_new(t);
    } else if (lveq.nm_mode == LVEQ_NM_RENAME) {
        if (lveq_rename(t)) lveq_pop();
    } else if (lveq_save_as(t)) {
        if (lveq.leave)
            lveq_go();
        else
            lveq_pop();
    }
}

static int lveq_delete(const char *name) {
    char file[PEQ_NAME]; /* (st.name is the other output's if that switches under the question) */
    int ok;
    snprintf(file, sizeof file, "%s", name);
    if (!peq_ask(TR("Delete Preset?")) || !lveq_take_file(TR("Failed To Delete Preset"))) return 0;
    ok = peq_delete(file);
    if (ok)
        lveq_reload();
    else
        pod_toast(TR("Failed To Delete Preset"));
    peqout_release();
    return ok;
}

static void lveq_hold(int r) {
    lvl_choice c[2];
    memset(c, 0, sizeof c);
    snprintf(lveq.held, sizeof lveq.held, "%s", lveq.lib[R_NUM(r)]);
    c[0].label = TR("Rename Preset");
    c[0].icon = "pod_ic_vsrename";
    c[1].label = TR("Delete Preset");
    c[1].icon = "pod_ic_trash_red";
    c[1].id = 1;
    c[1].red = 1;
    {
        char shown[PEQ_NAME];
        peq_shown(shown, sizeof shown, lveq.held);
        lvm_head(shown, lveq.lib_sub[R_NUM(r)], (const unsigned *)0, 0);
    }
    lvm_sheet(c, 2, LVEQ_ACT_HOLD_SHEET);
}

/* ---------------------------------------------------------------------------
 * Editing: Bass and Treble, the faders, a band, the preamp
 */
static peq_band *lveq_band(void) {
    return lveq.bd_idx >= 0 && lveq.bd_idx < lveq.st.preset.count ? &lveq.st.preset.bands[lveq.bd_idx] : (peq_band *)0;
}

static void lveq_slide_tone(int r, int val, int end) {
    short *t = r == R_BASS ? &lveq.st.bass : &lveq.st.treble, tenths = (short)(val - PEQ_TONE_MAX);
    if (*t != tenths) *t = tenths, lveq.dirty = 1;
    if (!lveq_send(end)) {
        lveq_update();
        return;
    }
    lveq_graph_tone();
    ++lveq.m.rev;
    lvc_redraw();
}

static void lveq_slide_band(int r, int val, int end) {
    peq_band *b = lveq_band();
    double *to, value;
    if (!b) return;
    to = r == R_FREQ ? &b->frequency : r == R_GAIN ? &b->gain : &b->q;
    value = lveq_bd_val(r, val);
    if (*to != value) {
        *to = value;
        lveq_edited_now();
    }
    if (end) lveq.bd_idx = peq_tidy(&lveq.st.preset, lveq.bd_idx);
    lveq_send(end);
    lveq_update();
}

static void lveq_fader(int sub) {
    int busy = lvc_custom_busy(), b = lveq.fd_first + (sub >> 8 & 0xf);
    double g = ((sub & 0xff) - 2 * PEQ_GAIN_MAX) * 0.5;
    if (b >= lveq.st.preset.count || g < -PEQ_GAIN_MAX || g > PEQ_GAIN_MAX) return;
    if (lveq.st.preset.bands[b].gain != g) {
        lveq.st.preset.bands[b].gain = g;
        lveq_edited_now();
    }
    lveq.fd.active = busy ? b - lveq.fd_first : -1;
    lveq_send(!busy);
    lveq_update();
}

/* The navbar's < and >: the bands of the faders ten at a time, or the band before or after. */
static void lveq_step(int dir) {
    int n = lveq.st.preset.count, last = n - LVC_FADERS;
    if (n <= 0) return;
    if (lveq.dirty && !lveq_commit()) return;
    if (lveq_cur() == LVEQ_BAND) {
        lveq.bd_idx = (lveq.bd_idx + dir + n) % n;
    } else if (last > 0) {
        int to = lveq.fd_first + dir * LVC_FADERS;
        if (dir > 0)
            lveq.fd_first = lveq.fd_first >= last ? 0 : to > last ? last : to;
        else
            lveq.fd_first = !lveq.fd_first ? last : to < 0 ? 0 : to;
    }
    lveq_update();
}

static void lveq_add_band(void) {
    peq_preset *p = &lveq.st.preset;
    peq_band *b;
    if (p->count >= PEQ_BANDS) return;
    b = &p->bands[p->count++];
    memset(b, 0, sizeof *b);
    b->enabled = 1;
    b->frequency = 1000.0;
    b->q = 1.41;
    lveq.bd_idx = peq_tidy(p, p->count - 1);
    lveq_edited_now();
    if (lveq_commit())
        lveq_push(LVEQ_BAND);
    else
        lveq_update();
}

static void lveq_delete_band(void) {
    peq_preset *p = &lveq.st.preset;
    int i;
    if (p->count < 2 || !lveq_band()) return;
    for (i = lveq.bd_idx; i + 1 < p->count; ++i) p->bands[i] = p->bands[i + 1];
    --p->count;
    lveq_edited_now();
    if (lveq_commit())
        lveq_pop();
    else
        lveq_update();
}

static void lveq_reset(void) {
    static const float flat[PEQ_TENBAND];
    unsigned was = lveq.switches;
    if (!peq_ask(TR("Reset Custom?")) || was != peqout_switches()) return;
    peq_tenband(&lveq.st.preset, flat, PEQ_PREAMP_AUTO);
    lveq_edited_now();
    lveq_commit();
    lveq_rebuild();
}

static void lveq_set_preamp(int r) {
    peq_preset *p = &lveq.st.preset;
    const peq_preset *own = r == R_OWN ? lveq_own_preamp() : (const peq_preset *)0;
    double preamp = own ? own->preamp : -R_NUM(r);
    if (r == R_AUTO ? p->automatic == 1 : p->automatic != 1 && p->preamp == preamp) { /* the ticked row */
        lveq_pop();
        return;
    }
    if (r == R_AUTO)
        p->automatic = 1, p->preamp = 0;
    else
        p->automatic = 2, p->preamp = preamp;
    lveq_edited_now();
    if (lveq_commit())
        lveq_pop();
    else
        lveq_update();
}

/* which: a band's frequency, gain or Q; LVEQ_NP_BASS, LVEQ_NP_TREBLE */
static void lveq_numpad_open(int which) {
    const peq_band *b = lveq_band();
    lvc_numpad_cfg cfg;
    double v;
    if (which >= LVEQ_NP_BASS)
        v = (which == LVEQ_NP_BASS ? lveq.st.bass : lveq.st.treble) / 10.0;
    else if (b)
        v = which == 0 ? b->frequency : which == 1 ? b->gain : b->q;
    else
        return;
    memset(&cfg, 0, sizeof cfg);
    cfg.neg = v < 0.0;
    cfg.khz = which == 0 && v >= 1000.0;
    if (cfg.neg) v = -v;
    if (cfg.khz) v /= 1000.0;
    pp_num(lveq.np_init, v);
    snprintf(lveq.np_range, sizeof lveq.np_range, "%s %s", TR("Range"),
             which == 0   ? "20 Hz \xe2\x80\x93 20 kHz"
             : which == 1 ? LVEQ_MINUS "24 \xe2\x80\x93 +24 dB"
             : which == 2 ? "0.1 \xe2\x80\x93 10"
                          : LVEQ_MINUS "12 \xe2\x80\x93 +12 dB");
    cfg.tag = which;
    cfg.flags = which == 0 ? LVC_NP_KHZ : which == 2 ? 0 : LVC_NP_SIGN;
    cfg.title = which == 0              ? TR("Frequency")
                : which == 1            ? TR("Gain")
                : which == 2            ? "Q"
                : which == LVEQ_NP_BASS ? TR("Bass")
                                        : TR("Treble");
    cfg.range = lveq.np_range;
    cfg.unit = which == 0 || which == 2 ? "" : "dB";
    cfg.cancel_word = TR("Cancel");
    cfg.done_word = TR("Done");
    cfg.initial = lveq.np_init;
    lvc_numpad_open(&cfg);
}

static void lveq_numpad_tone(int which) {
    short *t = which == LVEQ_NP_BASS ? &lveq.st.bass : &lveq.st.treble, tenths;
    int neg = 0, khz = 0;
    double v = 0.0;
    const char *txt = lvc_numpad_result(&neg, &khz);
    if (!txt || !txt[0] || !peq_number(txt, &v)) return;
    v = lveq_clamp_d(v * 10.0, 0.0, PEQ_TONE_MAX);
    tenths = (short)(v + 0.5);
    if (neg) tenths = (short)-tenths;
    if (*t == tenths) return;
    *t = tenths;
    lveq_commit();
    lveq_update();
}

static void lveq_numpad_done(int which) {
    peq_band *b = lveq_band();
    const char *txt;
    int neg = 0, khz = 0;
    double v = 0.0, *to;
    if (!b || which < 0 || which > 2) return;
    txt = lvc_numpad_result(&neg, &khz);
    if (!txt || !txt[0] || !peq_number(txt, &v)) return;
    to = which == 0 ? &b->frequency : which == 1 ? &b->gain : &b->q;
    if (!strcmp(txt, lveq.np_init) && neg == (*to < 0.0) && khz == (which == 0 && *to >= 1000.0))
        return; /* as it opened: the text is rounded */
    if (neg) v = -v;
    if (which == 0 && khz) v *= 1000.0;
    v = which == 0   ? lveq_clamp_d(v, LVEQ_FREQ_MIN, LVEQ_FREQ_MAX)
        : which == 1 ? lveq_clamp_d(v, -24.0, 24.0)
                     : lveq_clamp_d(v, LVEQ_Q_MIN, LVEQ_Q_MAX);
    if (*to == v) return;
    *to = v;
    lveq.bd_idx = peq_tidy(&lveq.st.preset, lveq.bd_idx);
    lveq_edited_now();
    lveq_commit();
    lveq_update();
}

/* ---------------------------------------------------------------------------
 * Actions
 */
static void lveq_act_autoeq_tap(int idx) {
    if (idx == 0) {
        if (lveq.ae_phase == LVEQ_AE_READY && !lvkb_shown()) lvkb_show(1);
        return;
    }
    if (lveq.ae_phase == LVEQ_AE_FAIL && idx == 3) {
        lveq.ae_phase = LVEQ_AE_LIST, lveq.ae_want = 1, lveq.ae_bg = 0;
        lveq_update();
        return;
    }
    if (lveq.ae_phase == LVEQ_AE_READY && idx >= 2 && idx < 2 + lveq.ae_nres) {
        int r = idx - 2;
        lveq_ae_row *w = &lveq.ae_rows[r];
        if (w->state == LVEQ_ROW_BUSY) return;
        if (w->state == LVEQ_ROW_SAVED) {
            lveq_select(w->file);
            lveq_update();
            return;
        }
        if (!w->file[0]) {
            pod_toast(TR("Storage unavailable"));
            return;
        }
        if (lveq.ae_want == 2 || lveq.ae_running == 2) return;
        lveq.ae_want = 2, lveq.ae_bg = lveq.ae_quiet = 0;
        snprintf(lveq.ae_jobpath, sizeof lveq.ae_jobpath, "%s", w->e.path);
        snprintf(lveq.ae_jobfile, sizeof lveq.ae_jobfile, "%s", w->file);
        lveq_ae_stamp(&w->e, lveq.ae_jobstamp, sizeof lveq.ae_jobstamp);
        w->state = LVEQ_ROW_BUSY;
        ++lveq.m.rev;
        lvc_redraw();
    }
}

static void lveq_tap(int r) {
    switch (R_KIND(r)) {
    case R_SWITCH:
        if (lveq_take()) {
            peq_set_flag(!lveq_on());
            peqout_release();
        }
        lveq_update();
        break;
    case R_PRESET:
        lveq_push(LVEQ_LIB);
        break;
    case R_MINI:
    case R_EDIT:
        lveq_push(LVEQ_EDIT);
        break;
    case R_GET:
    case R_NEW:
    case R_CUSTOM:
    case R_FILE:
    case R_CURVE:
        lveq_leave(LVEQ_GO_PICK, r);
        break;
    case R_BAND:
        lveq.bd_idx = R_NUM(r);
        lveq_push(LVEQ_BAND);
        break;
    case R_ADD:
        lveq_add_band();
        break;
    case R_PREAMP:
        lveq_push(LVEQ_PREAMP);
        break;
    case R_SAVE:
        lveq_save_file();
        lveq_update();
        break;
    case R_REVERT:
        lveq_revert();
        lveq_rebuild();
        break;
    case R_SAVEAS:
        lveq_ask_save_as();
        break;
    case R_RENAME:
        lveq_ask_rename(lveq.st.name);
        break;
    case R_DELETE:
        if (lveq_delete(lveq.st.name)) lveq_pop();
        break;
    case R_RESET:
        lveq_reset();
        break;
    case R_DELBAND:
        lveq_delete_band();
        break;
    case R_AUTO:
    case R_OWN:
    case R_CUT:
        lveq_set_preamp(r);
        break;
    }
}

static void lveq_segment(int r, int seg) {
    peq_band *b = lveq_band();
    if (r == R_TABS && lveq.tab != seg) {
        lveq.tab = seg;
        lveq_rebuild();
    } else if (r == R_TYPE && b && b->type != seg) {
        b->type = seg;
        lveq_edited_now();
        lveq_commit();
        lveq_update();
    }
}

static void lveq_act(int what, int arg) {
    int v = lveq_cur(), r;
    if (lvp_act(what, arg)) return;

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
        if (v == LVEQ_NAME) {
            lveq_name_done();
        } else if (v == LVEQ_AUTOEQ && lveq.ae_phase == LVEQ_AE_FAIL) {
            lveq.ae_phase = LVEQ_AE_LIST, lveq.ae_want = 1, lveq.ae_bg = 0;
            lveq_update();
        } else if (v == LVEQ_AUTOEQ) {
            const char *txt = lvkb_text();
            snprintf(lveq.ae_typed, sizeof lveq.ae_typed, "%s", txt ? txt : "");
            lveq.ae_wait_pending = 0;
            lveq_ae_apply();
            lvkb_show(0);
        }
        return;
    }
    if (what == LVK_HIDE) return;

    if (what == LVEQ_ACT_SAVE_SHEET) {
        lveq_save_answer(arg);
        return;
    }
    if (what == LVEQ_ACT_HOLD_SHEET) {
        if (arg == 0)
            lveq_ask_rename(lveq.held);
        else if (arg == 1 && lveq_delete(lveq.held))
            lveq_update();
        return;
    }
    if (what == LVC_NUMPAD_DONE) {
        if (v == LVEQ_BAND && arg < LVEQ_NP_BASS)
            lveq_numpad_done(arg);
        else if (v == LVEQ_HUB && arg >= LVEQ_NP_BASS)
            lveq_numpad_tone(arg);
        return;
    }
    if (what == LVC_NUMPAD_CANCEL) return;
    if (what == LVEQ_ACT_BPREV || what == LVEQ_ACT_BNEXT) {
        lveq_step(what == LVEQ_ACT_BPREV ? -1 : 1);
        return;
    }

    if (what == LVU_BACK || what == LVC_BACK || what == LVC_BACK_POP) {
        if (lvc_numpad_up()) {
            lvc_numpad_close();
        } else if (lvm_up()) {
            lvm_close();
            lveq.leave = LVEQ_STAY;
        } else if (v == LVEQ_EDIT) {
            lveq_leave(LVEQ_GO_BACK, 0);
        } else {
            if (v == LVEQ_NAME) lveq.leave = LVEQ_STAY;
            if (lveq.dirty && !lveq_commit()) return;
            lveq_pop();
        }
        return;
    }
    if (what == LVC_RIGHT) {
        if (v == LVEQ_NAME)
            lveq_name_done();
        else if (!lvh_player())
            m1_open_now_playing();
        return;
    }

    if (v == LVEQ_AUTOEQ) {
        if (what == LVC_TAP) lveq_act_autoeq_tap(arg & 0xFFF);
        return;
    }
    if (v == LVEQ_NAME) {
        if (what == LVC_TAP && !(arg & 0xFFF) && !lvkb_shown()) lvkb_show(1);
        return;
    }
    if (what == LVC_SLIDE || what == LVC_SLIDE_END || what == LVC_CUSTOM_TAP)
        r = arg >> 12 & 0xFF;
    else if (what == LVC_SEG_ACT)
        r = arg >> 8;
    else
        r = arg & 0xFFF;
    if (r >= lveq.nrow) return;
    r = lveq.row[r];
    if (what == LVC_TAP && (arg & LVC_VAL_BIT)) {
        if (r == R_FREQ || r == R_GAIN || r == R_Q)
            lveq_numpad_open(r - R_FREQ);
        else if (r == R_BASS || r == R_TREBLE)
            lveq_numpad_open(LVEQ_NP_BASS + r - R_BASS);
    } else if (what == LVC_TAP) {
        lveq_tap(r);
    } else if (what == LVC_HOLD) {
        if (R_KIND(r) == R_FILE) lveq_hold(r);
    } else if (what == LVC_SEG_ACT) {
        lveq_segment(r, arg & 0xFF);
    } else if (what == LVC_CUSTOM_TAP) {
        if (r == R_FADERS) lveq_fader(arg & 0xFFF);
    } else if (what != LVC_SLIDE && what != LVC_SLIDE_END) {
        return;
    } else if (r == R_BASS || r == R_TREBLE) {
        lveq_slide_tone(r, arg & 0xFFF, what == LVC_SLIDE_END);
    } else if (r == R_FREQ || r == R_GAIN || r == R_Q) {
        lveq_slide_band(r, arg & 0xFFF, what == LVC_SLIDE_END);
    }
}

/* ---------------------------------------------------------------------------
 * The page's life (patch/lvhost.h lvh_page)
 */
static int lveq_work(void) {
    if (lvp_on()) return lvp_work();
    if ((lveq.dirty || lveq.fd.active >= 0) && !lvc_custom_busy()) { /* a drag that ended without its release */
        lveq.fd.active = -1;
        if (lveq_cur() == LVEQ_BAND) lveq.bd_idx = peq_tidy(&lveq.st.preset, lveq.bd_idx);
        lveq_send(1);
        lveq_update();
        return 1;
    }
    if (lveq_cur() == LVEQ_AUTOEQ) {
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
    peqout_sync(1);
    if (!lveq_reload()) lveq_update();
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

static void lveq_sleep(void) {
    lveq.leave = LVEQ_STAY;
    if (lveq.dirty) lveq_commit();
}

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
    lveq.win = (void *)0;
    if (lveq.dirty) lveq_commit();
    while (lveq.sp > 0) lveq_leave_view(lveq.stack[--lveq.sp].view);
    lvp_drop();
}

static int lveq_begin(void *win) {
    peqout_sync(1);
    memset(&lveq, 0, sizeof lveq);
    lveq.win = win;
    lveq.fd.active = -1;
    lvh_on_sleep(lveq_sleep);
    lvc_peq_init();
    lveq.stack[0].view = LVEQ_HUB;
    lveq.sp = 1;
    lveq_load();
    lveq_refresh();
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

int lvpeq_open(void) {
    if (lveq.win && m1_is_top(lveq.win)) {
        while (lveq.sp > 1) lveq_pop();
        return 0;
    }
    return lvh_open(&lveq_page);
}

int lvpeq_active_view(void) { return lveq.win && m1_is_top(lveq.win) ? lveq_cur() : -1; }

void lvpeq_output_changed(void) {
    if (lvpeq_active_view() >= 0 && lveq_stale()) lveq_moved();
}
