/* The LVGL on-screen iOS QWERTY / AZERTY / Pinyin keyboard (docs/modules/lvgl.md).
 *
 * Copyright (c) 2026 Xin. MIT licence (see LICENSE). Uses LVGL (https://github.com/lvgl/lvgl, MIT, Copyright (c) LVGL Kft).
 *
 * Geometry matches patch/keyboard.h and tools/pod_keyboard.py (iPhone OS 1 proportions on 320 px width):
 *   pad      180 px high at the screen's foot, sliding smoothly on show/hide
 *   keys     26 char keys + shift/sym, delete, 123/ABC, optional language key, space, action key; gap touches resolve to
 *            the nearest key
 *   pop-up   46 x 50 balloon + stem above the pressed char key
 *   shift    one-shot; two quick taps lock capitals (the arrow underlined) until the next tap on it
 *   accents  500 ms hold on a/e/i/o/u/c/n/y shows the variant strip; horizontal drag picks, lift types
 *   trackpad 500 ms hold on space blanks the char keys and floats the caret 1:1 with the finger over the field
 *   pinyin   36 px candidate strip directly above the pad with segmented pinyin, horizontally scrollable candidates and
 *            post-commit next-word predictions (via stock callbacks in lvk_cfg.py)
 */
#include "lvcore.h"
#include "src/misc/lv_area_private.h" /* lv_area_intersect */

#define K_W 320
#define K_H 180
#define K_PAD 6
#define K_PITCH 44
#define K_KH 36
#define K_KW 29
#define K_GAP 3
#define K_NUM_KW 41
#define K_FN_W 40
#define K_MODE_W 74
#define K_EDGE 2
#define K_LANG_W 40
#define K_KEYS 26
#define K_MAX_LONG 255
#define K_POP_W 46
#define K_POP_H 50
#define K_POP_GAP 10
#define K_POP_R 10
#define K_STEM_UP 12
#define K_ACC_MS 500
#define K_CAPS_MS 400 /* two taps on shift this close lock capitals */
#define K_TRK_STEP 8
#define K_ACC_CELL 28
#define K_ACC_H 44
#define K_ACC_PAD 4
#define K_ACC_GAP 8
#define K_ACC_MAX 7
#define K_CARET_W 2
#define K_CARET_H 22
#define K_CARET_GAP 2
#define K_FLOAT_UP 3
#define K_CLEAR_W 36
#define K_HOLD_MS 80
#define K_HOLD_FIRST 480
#define K_STRIP_H 36
#define K_PY_X 8
#define K_PY_MAX 120
#define K_CAND_PAD 12
#define K_CAND_MIN 36
#define K_CAND_MAXW 230
#define K_CHL_Y 4
#define K_CHL_H 28
#define K_SEP_Y 8
#define K_SEP_H 20
#define K_DRAG 6
#define K_MAX_CAND 100
#define K_CHUNK 12
#define K_POOL_BYTES 4096
#define K_PRED 10
#define K_RAW_MAX 39
#define K_RIGHT (K_W - 1 - K_FN_W)
#define K_ROW2_Y (K_PAD + 2 * K_PITCH)
#define K_ROW3_Y (K_PAD + 3 * K_PITCH)
#define K_LANG_X (K_EDGE + K_MODE_W + K_GAP)
#define K_GO_X (K_W - 1 - K_MODE_W)
#define K_NRECT (K_KEYS + 7)
#define K_SLIDE_W 0.035f /* pad slide spring, per ms */
#define K_FLAG_PW 8
#define K_FLAG_LIT 16
#define K_FLAG_NOMASK 32

enum { P_LOWER = 0, P_UPPER = 1, P_NUM = 2, P_SYM = 3 };
enum { L_EN = 0, L_ZH = 1, L_FR = 2 };
enum { S_NONE = 0, S_PINYIN = 1, S_PRED = 2 };
enum { ID_DEL = 100, ID_SHIFT, ID_SHIFTON, ID_SYM, ID_MODE, ID_LANG, ID_SPACE, ID_GO };
enum { ZONE_NONE = 0, ZONE_PAD, ZONE_STRIP, ZONE_FIELD, ZONE_CLEAR };

static const char *const K_QWERTY[2][3] = {
    {"qwertyuiop", "asdfghjkl", "zxcvbnm"},
    {"QWERTYUIOP", "ASDFGHJKL", "ZXCVBNM"},
};
static const char *const K_AZERTY[2][3] = {
    {"azertyuiop", "qsdfghjklm", "wxcvbn"},
    {"AZERTYUIOP", "QSDFGHJKLM", "WXCVBN"},
};
static const char *const (*const K_LETTERS[3])[3] = {K_QWERTY, K_QWERTY, K_AZERTY};
static const char *const K_SYMS[2][3] = {
    {"1234567890", "-/:;()$&@\"", ".,?!'"},
    {"[]{}#%^*+=", "_\\|~<>€£¥`", ".,?!'"},
};
static const char *const K_TAGS[3] = {"EN", "中", "FR"};
static const struct {
    char c;
    const char *lo, *up;
} K_ACCENTS[] = {
    {'e', "éèêë", "ÉÈÊË"}, {'a', "àâæáäãå", "ÀÂÆÁÄÃÅ"}, {'c', "ç", "Ç"}, {'u', "ùûüú", "ÙÛÜÚ"},
    {'i', "îïìí", "ÎÏÌÍ"}, {'o', "ôœöòóõø", "ÔŒÖÒÓÕØ"}, {'y', "ÿ", "Ÿ"}, {'n', "ñ", "Ñ"},
};

static struct {
    lvk_cfg cfg;
    int page, layer, nkeys;
    int caps, tap; /* capitals are locked; a tap on shift may be the first of two, at tap_t */
    unsigned tap_t;
    short kx[K_KEYS], ky[K_KEYS], kw[K_KEYS];
    char lab[K_KEYS][4];
    char buf[K_MAX_LONG + 1];
    unsigned len, pos, off, end;
    int cw, field_tw;
    /* Slide animation: p = 1 shown, 0 hidden. */
    int want, rolling;
    float p, v, behind;
    /* Active contact. */
    int zone, down_id;
    unsigned hold_ms, rep_ms;
    int nclick;
    /* Accents. */
    int acc_on, an, asel, arev, ax, ay;
    char avar[K_ACC_MAX][5];
    /* Spacebar trackpad. */
    int trk, trk_x, fx;
    short bx[K_MAX_LONG + 1];
    /* Chinese pinyin candidate strip. */
    int zh_ready;
    char raw[K_RAW_MAX + 2];
    char py_label[2 * K_RAW_MAX + 4]; /* letters, syllable spaces, optional leading ellipsis */
    unsigned raw_n;
    int src, total, ncand, pool_n, nsp, sx, pyw, strip_dx, strip_sx0, strip_drag, hot;
    short cand_off[K_MAX_CAND + 1], soff[K_MAX_CAND];
    unsigned short sp[K_RAW_MAX + 2];
    char pool[K_POOL_BYTES];
} kb;

static unsigned clen(const char *s) {
    unsigned char c = (unsigned char)*s;
    return c < 0x80 ? 1 : c < 0xe0 ? 2 : c < 0xf0 ? 3 : 4;
}

static unsigned prev_ch(unsigned i) {
    do --i;
    while (i && ((unsigned char)kb.buf[i] & 0xc0) == 0x80);
    return i;
}

static int is_light(void) { return (lvu_pal.bg & 0xff) > 128; }
static int pad_top(void) { return LVU_H - (int)(kb.p * K_H + 0.5f); }
static int strip_on(void) { return kb.want && kb.p > 0.5f && kb.src != S_NONE; }

static int letters_page(void) {
    if (kb.layer == L_ZH) return P_LOWER;
    return !kb.caps && (kb.len || (kb.cfg.flags & K_FLAG_PW)) ? P_LOWER : P_UPPER;
}

static void set_page(int page) {
    int letters = page <= P_UPPER, r, k = 0;
    kb.page = page;
    for (r = 0; r < 3; ++r) {
        const char *row = letters ? K_LETTERS[kb.layer][page][r] : K_SYMS[page - P_NUM][r];
        unsigned i, n = 0, l;
        int w = (r == 2 && !letters) ? K_NUM_KW : K_KW, x;
        for (i = 0; row[i]; i += clen(row + i)) ++n;
        x = (K_W - (int)n * w - ((int)n - 1) * K_GAP + 1) / 2;
        for (i = 0; row[i]; i += l, ++k) {
            unsigned j;
            l = clen(row + i);
            for (j = 0; j < l; ++j) kb.lab[k][j] = row[i + j];
            kb.lab[k][l] = 0;
            kb.kx[k] = (short)x, kb.ky[k] = (short)(K_PAD + r * K_PITCH), kb.kw[k] = (short)w;
            x += w + K_GAP;
        }
    }
    kb.nkeys = k;
}

/* ---------------------------------------------------------------------------
 * Field text windowing and measurement.
 */
static int field_span(unsigned a, unsigned b, int more, char *out, unsigned cap) {
    unsigned k = 0, i, j, l;
    if (a && k + 3 < cap) out[k++] = (char)0xe2, out[k++] = (char)0x80, out[k++] = (char)0xa6;
    for (i = a; i < b && k + 6 < cap; i += l) {
        l = clen(kb.buf + i);
        if ((kb.cfg.flags & K_FLAG_PW) && !(kb.cfg.flags & K_FLAG_NOMASK))
            out[k++] = (char)0xe2, out[k++] = (char)0x80, out[k++] = (char)0xa2;
        else
            for (j = 0; j < l; ++j) out[k++] = kb.buf[i + j];
    }
    if (more && k + 3 < cap) out[k++] = (char)0xe2, out[k++] = (char)0x80, out[k++] = (char)0xa6;
    out[k] = 0;
    return k ? lvu_text_w(out, 18) : 0;
}

static void field_fit(char *shown, unsigned cap) {
    int tw = kb.field_tw > 0 ? kb.field_tw : 178, cw, back = 0;
    unsigned end = kb.len, n;
    if (kb.off > kb.pos) kb.off = kb.pos;
    if (kb.off && kb.off == kb.pos) kb.off = prev_ch(kb.off);
    for (;;) {
        cw = field_span(kb.off, kb.pos, kb.pos < kb.len, shown, cap);
        if (cw <= tw || kb.off >= kb.pos) break;
        kb.off += clen(kb.buf + kb.off);
    }
    while (kb.off && ++back && field_span(prev_ch(kb.off), kb.len, 0, shown, cap) <= tw) kb.off = prev_ch(kb.off);
    if (kb.pos < kb.len || back) {
        cw = field_span(kb.off, kb.pos, 0, shown, cap);
        if (kb.pos < kb.len && field_span(kb.off, kb.len, 0, shown, cap) > tw) {
            for (end = kb.pos; end < kb.len; end = n) {
                n = end + clen(kb.buf + end);
                if (field_span(kb.off, n, n < kb.len, shown, cap) > tw) break;
            }
            field_span(kb.off, end, end < kb.len, shown, cap);
        }
    }
    kb.cw = cw, kb.end = end;
}

static void notify_change(void) {
    char tmp[384];
    if (kb.len == 0 && kb.page == P_LOWER && kb.layer != L_ZH && !(kb.cfg.flags & K_FLAG_PW)) set_page(P_UPPER);
    field_fit(tmp, sizeof tmp);
    lvu_ask(LVK_CHANGE, 0);
}

static void buf_put(const char *s, unsigned n) {
    unsigned i;
    for (i = kb.len + 1; i-- > kb.pos;) kb.buf[i + n] = kb.buf[i];
    for (i = 0; i < n; ++i) kb.buf[kb.pos + i] = s[i];
    kb.pos += n, kb.len += n;
}

static void buf_insert(const char *s) {
    unsigned n = (unsigned)lv_strlen(s);
    if ((int)(kb.len + n) <= kb.cfg.max) buf_put(s, n);
}

static void buf_insert_fit(const char *s) {
    unsigned n = (unsigned)lv_strlen(s), c = 0, l;
    while (c < n && c + (l = clen(s + c)) <= n && (int)(kb.len + c + l) <= kb.cfg.max) c += l;
    buf_put(s, c);
}

/* ---------------------------------------------------------------------------
 * Chinese Pinyin layer (via lvk_cfg.py stock callbacks).
 */
static void zh_clear(void) {
    kb.ncand = kb.pool_n = kb.sx = 0;
    kb.cand_off[0] = 0;
    kb.hot = -1;
}

static void zh_hide(void) {
    if (kb.src == S_NONE) return;
    kb.src = S_NONE;
    zh_clear();
}

static int zh_add(const char *u8, unsigned len) {
    int w;
    if (kb.ncand >= K_MAX_CAND || kb.pool_n + (int)len + 1 > K_POOL_BYTES) return 0;
    kb.soff[kb.ncand] = (short)kb.pool_n;
    lv_memcpy(kb.pool + kb.pool_n, u8, len + 1);
    kb.pool_n += (int)len + 1;
    w = lvu_text_w(u8, 20) + 2 * K_CAND_PAD;
    w = LV_CLAMP(K_CAND_MIN, w, K_CAND_MAXW);
    kb.cand_off[kb.ncand + 1] = (short)(kb.cand_off[kb.ncand] + w);
    kb.ncand++;
    return 1;
}

static void zh_read_more(void) {
    char u8[160];
    int i = kb.ncand, to = LV_MIN(kb.total, K_MAX_CAND), stop = kb.ncand + K_CHUNK;
    if (!kb.cfg.py.cand) return;
    while (i < to && i < stop) {
        int len = kb.cfg.py.cand(i, u8, sizeof u8);
        if (len <= 0 || !zh_add(u8, (unsigned)len)) {
            kb.total = i;
            break;
        }
        i = kb.ncand;
    }
}

static void zh_label(void) {
    char lab[2 * K_RAW_MAX + 1];
    unsigned i, k = 0, s = 1;
    for (i = 0; i < kb.raw_n; ++i) {
        while (s < (unsigned)kb.nsp && kb.sp[s] < i) ++s;
        if (i && s < (unsigned)kb.nsp && kb.sp[s] == i && kb.raw[i - 1] != '\'') lab[k++] = ' ';
        lab[k++] = kb.raw[i];
    }
    lab[k] = 0;
    kb.pyw = lvu_text_w(lab, 16);
    i = 0;
    if (kb.pyw > K_PY_MAX) {
        kb.pyw += lvu_text_w("…", 16);
        while (i < k && kb.pyw > K_PY_MAX) {
            char glyph[2] = {lab[i++], 0}; /* the composition is ASCII */
            kb.pyw -= lvu_text_w(glyph, 16);
        }
        lv_memcpy(kb.py_label, "…", 3);
    }
    lv_memcpy(kb.py_label + (i ? 3 : 0), lab + i, k - i + 1);
}

static int zh_cands_x(void) { return kb.src == S_PINYIN ? K_PY_X + kb.pyw + K_PY_X : 0; }

static void zh_fit_strip(void) {
    int cw, max;
    if (kb.src == S_NONE) return;
    cw = K_W - zh_cands_x();
    for (;;) {
        int before = kb.ncand;
        if (kb.src == S_PINYIN && kb.ncand < kb.total && kb.ncand < K_MAX_CAND &&
            kb.sx + cw + 160 > kb.cand_off[kb.ncand])
            zh_read_more();
        if (kb.ncand == before) break;
    }
    max = LV_MAX(0, kb.cand_off[kb.ncand] - cw);
    kb.sx = LV_CLAMP(0, kb.sx, max);
}

static void zh_research(void) {
    zh_clear();
    if (!kb.cfg.py.search) return;
    kb.src = S_PINYIN;
    kb.total = kb.cfg.py.search(kb.raw, kb.raw_n, kb.sp, &kb.nsp);
    zh_label();
    zh_fit_strip();
}

static void zh_predict(void) {
    char out[K_PRED][25];
    int n, i;
    zh_clear();
    kb.src = S_NONE;
    if (!kb.cfg.py.predict) return;
    n = kb.cfg.py.predict(kb.buf, kb.pos, out, K_PRED);
    for (i = 0; i < n; ++i) zh_add(out[i], (unsigned)lv_strlen(out[i]));
    if (kb.ncand) kb.src = S_PRED, zh_fit_strip();
}

static unsigned zh_take(int k) {
    char text[160];
    unsigned fixed, used, i, n = 0;
    const char *p = kb.pool + kb.soff[k];
    while (p[n] && n < sizeof text - 1) text[n] = p[n], ++n;
    text[n] = 0;
    fixed = kb.cfg.py.choose ? (unsigned)kb.cfg.py.choose(k) : 0;
    if (!fixed)
        for (i = 0; i < n; i += clen(text + i)) ++fixed;
    if (fixed > (unsigned)kb.nsp) fixed = (unsigned)kb.nsp;
    used = fixed ? kb.sp[fixed] : kb.raw_n;
    if (!used || used > kb.raw_n) used = kb.raw_n;
    buf_insert_fit(text);
    while (used < kb.raw_n && kb.raw[used] == '\'') ++used;
    for (i = used; i < kb.raw_n; ++i) kb.raw[i - used] = kb.raw[i];
    kb.raw_n -= used;
    kb.raw[kb.raw_n] = 0;
    return kb.raw_n;
}

void lvkb_flush(void) {
    unsigned guard = K_RAW_MAX + 2;
    if (!kb.raw_n) {
        zh_hide();
        return;
    }
    while (kb.raw_n && guard--) {
        if (kb.src == S_PINYIN && kb.ncand > 0 && kb.total > 0) {
            if (zh_take(0)) zh_research();
        } else {
            buf_insert_fit(kb.raw);
            kb.raw_n = 0;
        }
    }
    kb.raw[0] = 0;
    zh_hide();
    notify_change();
}

static int zh_compose(int c) {
    if (c >= 'A' && c <= 'Z') c += 'a' - 'A';
    if (!((c >= 'a' && c <= 'z') || (c == '\'' && kb.raw_n && kb.raw[kb.raw_n - 1] != '\''))) return 0;
    if (kb.raw_n >= K_RAW_MAX) return 1;
    kb.raw[kb.raw_n++] = (char)c;
    kb.raw[kb.raw_n] = 0;
    zh_research();
    return 1;
}

static void zh_tap(int k) {
    if (k < 0 || k >= kb.ncand) return;
    if (kb.src == S_PINYIN) {
        unsigned left = zh_take(k);
        notify_change();
        if (left)
            zh_research();
        else
            zh_predict();
    } else if (kb.src == S_PRED) {
        buf_insert_fit(kb.pool + kb.soff[k]);
        notify_change();
        zh_predict();
    }
}

/* ---------------------------------------------------------------------------
 * Accents, trackpad, key actions.
 */
static const char *variants_of(int id) {
    unsigned i;
    char c;
    if (id < 0 || id >= kb.nkeys || kb.page > P_UPPER || kb.layer == L_ZH || kb.lab[id][1]) return NULL;
    c = (char)(kb.lab[id][0] | 0x20);
    for (i = 0; i < sizeof K_ACCENTS / sizeof K_ACCENTS[0]; ++i)
        if (K_ACCENTS[i].c == c) return kb.page == P_UPPER ? K_ACCENTS[i].up : K_ACCENTS[i].lo;
    return NULL;
}

static void acc_open(int id) {
    const char *v = variants_of(id);
    int n = 0, sw, sx;
    if (!v) return;
    while (*v && n < K_ACC_MAX) {
        unsigned l = clen(v), j;
        for (j = 0; j < l; ++j) kb.avar[n][j] = v[j];
        kb.avar[n++][l] = 0;
        v += l;
    }
    kb.an = n;
    sw = n * K_ACC_CELL + 2 * K_ACC_PAD;
    kb.arev = kb.kx[id] + kb.kw[id] / 2 >= K_W / 2;
    sx = kb.arev ? kb.kx[id] + kb.kw[id] + K_ACC_PAD - sw : kb.kx[id] - K_ACC_PAD;
    kb.ax = LV_CLAMP(1, sx, K_W - 1 - sw);
    kb.ay = pad_top() + kb.ky[id] - K_ACC_GAP - K_ACC_H;
    kb.asel = 0, kb.acc_on = 1, kb.nclick = 1;
}

static void acc_move(int x) {
    int t = x - kb.ax - K_ACC_PAD, slot = t < 0 ? 0 : t / K_ACC_CELL;
    slot = LV_CLAMP(0, slot, kb.an - 1);
    kb.asel = kb.arev ? kb.an - 1 - slot : slot;
}

static void trk_table(void) {
    char s[384];
    unsigned i;
    for (i = kb.off;; i += clen(kb.buf + i)) {
        kb.bx[i - kb.off] = (short)field_span(kb.off, i, 0, s, sizeof s);
        if (i >= kb.end) break;
    }
}

static void trk_move(int x) {
    unsigned pos, i, n = 0;
    int lo, hi, d, best = -1, in = 0;
    if (kb.trk == 1) {
        kb.trk_x = x;
        return;
    }
    if (kb.trk != 2 || x == kb.trk_x) return;
    kb.fx += x - kb.trk_x;
    kb.trk_x = x;
    lo = kb.bx[0], hi = kb.bx[kb.end - kb.off];
    if (kb.off && kb.fx <= lo - K_TRK_STEP)
        pos = kb.off, kb.fx = lo, in = -1;
    else if (kb.end < kb.len && kb.fx >= hi + K_TRK_STEP)
        pos = kb.end + clen(kb.buf + kb.end), in = 1;
    else {
        if (!kb.off && kb.fx < lo) kb.fx = lo;
        if (kb.end >= kb.len && kb.fx > hi) kb.fx = hi;
        i = kb.off;
        if (i) i += clen(kb.buf + i);
        for (pos = i;; i = n) {
            d = LV_ABS(kb.bx[i - kb.off] - kb.fx);
            if (best >= 0 && d >= best) break;
            best = d, pos = i;
            if (i >= kb.end) break;
            n = i + clen(kb.buf + i);
        }
    }
    if (pos != kb.pos) {
        char tmp[384];
        kb.pos = pos;
        zh_hide();
        if (in) {
            field_fit(tmp, sizeof tmp);
            trk_table();
            if (in > 0) kb.fx = kb.cw;
        } else
            kb.cw = kb.bx[pos - kb.off];
    }
}

static void do_delete(void) {
    unsigned p, i, n;
    if (kb.layer == L_ZH) {
        if (kb.raw_n) {
            kb.raw[--kb.raw_n] = 0;
            if (kb.raw_n)
                zh_research();
            else
                zh_hide();
            return;
        }
        zh_hide();
    }
    if (!kb.pos) return;
    p = prev_ch(kb.pos), n = kb.pos - p;
    for (i = p; i + n <= kb.len; ++i) kb.buf[i] = kb.buf[i + n];
    kb.len -= n, kb.pos = p;
    notify_change();
}

static int next_layer(int cur) {
    int i;
    for (i = 0; i < kb.cfg.layers; ++i)
        if (kb.cfg.order[i] == cur) return kb.cfg.order[(i + 1) % kb.cfg.layers];
    return kb.cfg.order[0];
}

static void switch_layer(void) {
    while (kb.cfg.layers > 1) {
        int to = next_layer(kb.layer), i, n = 0;
        if (to == L_ZH && !kb.zh_ready) {
            if (!kb.cfg.py.open || kb.cfg.py.open() != 0) {
                for (i = 0; i < kb.cfg.layers; ++i)
                    if (kb.cfg.order[i] != L_ZH) kb.cfg.order[n++] = kb.cfg.order[i];
                kb.cfg.layers = n;
                continue;
            }
            kb.zh_ready = 1;
        }
        lvkb_flush();
        kb.layer = to, kb.caps = 0;
        if (kb.cfg.py.save_layer) kb.cfg.py.save_layer(to);
        set_page(letters_page());
        return;
    }
}

static void type_str(const char *s) {
    zh_hide();
    buf_insert(s);
    if (kb.page == P_UPPER && !kb.caps) set_page(P_LOWER);
    notify_change();
}

/* A tap on shift: capitals on or off. A second one within K_CAPS_MS (no other touch between them) locks capitals,
 * whichever way the first went (an empty field starts with shift on); a tap while they are locked ends that, and is not
 * the first of two. */
static void shift_tap(void) {
    unsigned now = lvu_host.now_ms();
    int was = kb.caps;
    kb.caps = !was && kb.tap && now - kb.tap_t <= K_CAPS_MS;
    kb.tap = !was && !kb.caps, kb.tap_t = now;
    set_page(kb.caps || kb.page == P_LOWER ? P_UPPER : P_LOWER);
}

static void key_click(int id) {
    if ((id < K_KEYS || id == ID_SPACE) && kb.nclick) return;
    if (id < K_KEYS) {
        if (kb.layer == L_ZH && kb.page == P_LOWER && zh_compose(kb.lab[id][0])) return;
        type_str(kb.lab[id]);
    } else if (id == ID_SHIFT || id == ID_SHIFTON) {
        shift_tap();
    } else if (id == ID_SYM) {
        if (kb.page == P_LOWER) {
            if (kb.layer == L_ZH) zh_compose('\'');
        } else
            set_page(kb.page == P_NUM ? P_SYM : P_NUM);
    } else if (id == ID_MODE) {
        lvkb_flush();
        set_page(kb.page <= P_UPPER ? P_NUM : letters_page());
    } else if (id == ID_LANG) {
        switch_layer();
    } else if (id == ID_SPACE) {
        if (kb.layer == L_ZH && kb.raw_n) {
            lvkb_flush();
            zh_predict();
            return;
        }
        zh_hide();
        if ((kb.cfg.flags & (K_FLAG_PW | K_FLAG_LIT)) || (kb.pos && kb.buf[kb.pos - 1] != ' ')) {
            buf_insert(" ");
            notify_change();
        }
    } else if (id == ID_GO) {
        if (kb.cfg.go_off && !kb.raw_n) return;
        lvkb_flush();
        lvu_ask(LVK_GO, 0);
    }
}

static int pad_rects(int *id, int *x, int *y, int *w) {
    int n = 0, i, sx = kb.cfg.layers > 1 ? K_LANG_X + K_LANG_W + K_GAP : K_LANG_X;
    for (i = 0; i < kb.nkeys; ++i) id[n] = i, x[n] = kb.kx[i], y[n] = kb.ky[i], w[n++] = kb.kw[i];
    id[n] = kb.page == P_UPPER ? ID_SHIFTON : kb.page == P_LOWER && kb.layer != L_ZH ? ID_SHIFT : ID_SYM;
    x[n] = K_EDGE, y[n] = K_ROW2_Y, w[n++] = K_FN_W;
    id[n] = ID_DEL, x[n] = K_RIGHT, y[n] = K_ROW2_Y, w[n++] = K_FN_W;
    id[n] = ID_MODE, x[n] = K_EDGE, y[n] = K_ROW3_Y, w[n++] = K_MODE_W;
    if (kb.cfg.layers > 1) id[n] = ID_LANG, x[n] = K_LANG_X, y[n] = K_ROW3_Y, w[n++] = K_LANG_W;
    id[n] = ID_SPACE, x[n] = sx, y[n] = K_ROW3_Y, w[n++] = K_GO_X - K_GAP - sx;
    id[n] = ID_GO, x[n] = K_GO_X, y[n] = K_ROW3_Y, w[n++] = K_MODE_W;
    return n;
}

static int nearest_key(int px, int py) {
    int id[K_NRECT], x[K_NRECT], y[K_NRECT], w[K_NRECT], n = pad_rects(id, x, y, w), i, best = -1, bd = 0x7fffffff;
    for (i = 0; i < n; ++i) {
        int dx = px < x[i] ? x[i] - px : px >= x[i] + w[i] ? px - (x[i] + w[i] - 1) : 0;
        int dy = py < y[i] ? y[i] - py : py >= y[i] + K_KH ? py - (y[i] + K_KH - 1) : 0;
        int d = dx * dx + dy * dy;
        if (d < bd) bd = d, best = id[i];
    }
    return best;
}

/* ---------------------------------------------------------------------------
 * Public API: lifecycle, step, touch, draw.
 */
void lvkb_init(const lvk_cfg *cfg) {
    lv_memzero(&kb, sizeof kb);
    kb.cfg = *cfg;
    kb.layer = cfg->layer;
    kb.want = !cfg->start_hidden, kb.p = (float)kb.want, kb.down_id = -1, kb.hot = -1;
    if (kb.layer == L_ZH) {
        if (kb.cfg.py.open && kb.cfg.py.open() == 0)
            kb.zh_ready = 1;
        else
            kb.layer = kb.cfg.order[0] == L_ZH ? L_EN : kb.cfg.order[0];
    }
    set_page(letters_page());
}

void lvkb_show(int on) {
    on = on != 0;
    if (on == kb.want) return;
    kb.want = on;
    if (!on) lvkb_cancel();
    lvu_ask(LVK_HIDE, on);
}

int lvkb_shown(void) { return kb.want; }
int lvkb_bar_h(void) { return (int)(kb.p * K_H + 0.5f) + (strip_on() ? K_STRIP_H : 0); }
int lvkb_moving(void) { return kb.p != (float)kb.want || kb.v != 0 || kb.down_id >= 0; }
int lvkb_tracking(void) { return kb.trk == 2; }
const char *lvkb_text(void) { return kb.buf; }

static void load_text(const char *s) {
    char tmp[384];
    kb.raw_n = 0, kb.raw[0] = 0;
    zh_hide();
    kb.len = kb.pos = kb.off = 0, kb.buf[0] = 0;
    if (s && *s) buf_insert_fit(s);
    set_page(letters_page());
    field_fit(tmp, sizeof tmp);
}

void lvkb_set_text(const char *s) { /* a page's text: another field, capitals not locked */
    kb.caps = kb.tap = 0;
    load_text(s);
}

void lvkb_set_go(const char *word, int ok) {
    if (word) kb.cfg.go_word = word;
    kb.cfg.go_off = !ok;
}

void lvkb_cancel(void) {
    kb.zone = ZONE_NONE, kb.down_id = -1, kb.acc_on = 0, kb.trk = 0, kb.hot = -1, kb.strip_drag = 0;
}

void lvkb_step(unsigned dt) {
    unsigned go;
    if (kb.p != (float)kb.want || kb.v != 0) {
        if (!kb.rolling) kb.behind = 1000.0f / 60 - (float)dt;
        kb.rolling = 1;
        for (go = lvu_paced(&kb.behind, dt); go; --go) {
            kb.v -= K_SLIDE_W * K_SLIDE_W * (kb.p - (float)kb.want) + 2 * K_SLIDE_W * kb.v;
            kb.p += kb.v;
        }
        if (LV_ABS(kb.p - (float)kb.want) < 0.004f || kb.p < 0) kb.p = (float)kb.want, kb.v = 0, kb.rolling = 0;
    }
    if (kb.zone == ZONE_PAD && kb.down_id >= 0) {
        kb.hold_ms += dt;
        if (kb.down_id == ID_DEL && kb.hold_ms >= K_HOLD_FIRST) {
            kb.rep_ms += dt;
            while (kb.rep_ms >= K_HOLD_MS) kb.rep_ms -= K_HOLD_MS, do_delete();
        } else if (kb.down_id < K_KEYS && !kb.acc_on && kb.hold_ms >= K_ACC_MS && variants_of(kb.down_id)) {
            acc_open(kb.down_id);
        } else if (kb.down_id == ID_SPACE && kb.trk == 1 && kb.hold_ms >= K_ACC_MS) {
            kb.trk = 2, kb.nclick = 1, kb.fx = kb.cw;
            trk_table();
        }
    }
}

static int strip_item_at(int x) {
    int k;
    x += kb.sx;
    for (k = 0; k < kb.ncand; ++k)
        if (x >= kb.cand_off[k] && x < kb.cand_off[k + 1]) return k;
    return -1;
}

int lvkb_touch(int kind, int x, int y, int fx, int fy, int fw, int fh, int text_x, int text_w) {
    int top = pad_top(), st_y = top - K_STRIP_H;
    kb.field_tw = text_w;
    if (kind == LVU_DOWN) {
        int tap = kb.tap;
        lvkb_cancel();
        kb.tap = 0; /* any touch but one on shift comes between two taps */
        if (y >= fy && y < fy + fh && x >= fx && x < fx + fw) {
            if (kb.len && x >= fx + fw - K_CLEAR_W) {
                kb.zone = ZONE_CLEAR;
                return 1;
            }
            kb.zone = ZONE_FIELD;
            return 1;
        }
        if (strip_on() && y >= st_y && y < top) {
            int cx = zh_cands_x();
            kb.zone = ZONE_STRIP, kb.strip_dx = x - cx, kb.strip_sx0 = kb.sx, kb.strip_drag = 0;
            kb.hot = x >= cx ? strip_item_at(x - cx) : -1;
            return 1;
        }
        if (kb.want && kb.p > 0.5f && y >= top) {
            int id = nearest_key(x, y - top);
            kb.zone = ZONE_PAD, kb.down_id = id, kb.hold_ms = 0, kb.rep_ms = 0, kb.nclick = 0;
            if (id == ID_SHIFT || id == ID_SHIFTON) kb.tap = tap;
            if (id == ID_DEL) do_delete();
            if (id == ID_SPACE && !(kb.layer == L_ZH && kb.raw_n)) kb.trk = 1, kb.trk_x = x;
            return 1;
        }
        return 0;
    }
    if (kb.zone == ZONE_NONE) return 0;
    if (kind == LVU_MOVE) {
        if (kb.zone == ZONE_PAD) {
            if (kb.acc_on) acc_move(x);
            if (kb.trk) trk_move(x);
        } else if (kb.zone == ZONE_STRIP) {
            int dx = (x - zh_cands_x()) - kb.strip_dx;
            if (!kb.strip_drag && LV_ABS(dx) >= K_DRAG) kb.strip_drag = 1, kb.hot = -1;
            if (kb.strip_drag) kb.sx = kb.strip_sx0 - dx, zh_fit_strip();
        }
        return 1;
    }
    /* LVU_UP */
    if (kb.zone == ZONE_CLEAR) {
        if (y >= fy && y < fy + fh && x >= fx + fw - K_CLEAR_W && x < fx + fw) {
            load_text(kb.cfg.clear_val ? kb.cfg.clear_val : "");
            notify_change();
        }
    } else if (kb.zone == ZONE_FIELD) {
        if (y >= fy && y < fy + fh && x >= fx && x < fx + fw) {
            if (!kb.want) {
                lvkb_show(1);
            } else if (!kb.raw_n) {
                char s[384];
                int w0 = field_span(kb.off, kb.off, 0, s, sizeof s), w;
                unsigned i, n;
                for (i = kb.off; i < kb.len; i = n, w0 = w) {
                    n = i + clen(kb.buf + i);
                    w = field_span(kb.off, n, 0, s, sizeof s);
                    if (x - (fx + text_x) < (w0 + w) / 2 || w > text_w) break;
                }
                if (i != kb.pos) kb.pos = i, zh_hide(), field_fit(s, sizeof s);
            }
        }
    } else if (kb.zone == ZONE_STRIP) {
        int k = kb.hot, tap = !kb.strip_drag;
        kb.hot = -1, kb.strip_drag = 0;
        if (tap && k >= 0) zh_tap(k);
    } else if (kb.zone == ZONE_PAD) {
        int id = kb.down_id;
        if (kb.acc_on)
            type_str(kb.avar[kb.asel]);
        else if (id >= 0 && id != ID_DEL)
            key_click(id);
    }
    lvkb_cancel();
    return 1;
}

/* ---------------------------------------------------------------------------
 * Drawing.
 */
void lvkb_draw_field(lv_layer_t *l, int x, int y, int w, int h, int text_x, int text_w, int caret_y) {
    char shown[384];
    const lv_image_dsc_t *mag = text_x >= 28 ? lvu_pic_of("qk_mag") : NULL, *clr = lvu_pic_of("qk_clear");
    kb.field_tw = text_w;
    if (mag) lvu_put_image(l, mag, x + 12, y + (h - (int)mag->header.h) / 2, 256, 255);
    if (!kb.len) {
        lvu_put_text(l, kb.cfg.hint, x + text_x, y, text_w, h, 18, lvu_pal.text2, LV_TEXT_ALIGN_LEFT, 1);
    } else {
        field_fit(shown, sizeof shown);
        lvu_put_text(l, shown, x + text_x, y, text_w + 4, h, 18, lvu_pal.text, LV_TEXT_ALIGN_LEFT, 1);
        if (is_light()) {
            int cx = x + w - K_CLEAR_W / 2, cy = y + h / 2;
            lv_draw_line_dsc_t xd;
            lvu_put_fill(l, cx - 8, cy - 8, 16, 16, kb.zone == ZONE_CLEAR ? 0x8E8E93 : 0xAEAEB2, 255, 8);
            lv_draw_line_dsc_init(&xd);
            xd.color = lvu_rgb(0xFFFFFF);
            xd.width = 2, xd.opa = 255, xd.round_start = 1, xd.round_end = 1;
            xd.p1.x = cx - 3, xd.p1.y = cy - 3, xd.p2.x = cx + 3, xd.p2.y = cy + 3;
            lv_draw_line(l, &xd);
            xd.p1.x = cx + 3, xd.p1.y = cy - 3, xd.p2.x = cx - 3, xd.p2.y = cy + 3;
            lv_draw_line(l, &xd);
        } else if (clr) {
            lvu_put_image(l, clr, x + w - K_CLEAR_W + (K_CLEAR_W - (int)clr->header.w) / 2,
                          y + (h - (int)clr->header.h) / 2, 256, 255);
        }
    }
    if (kb.want && kb.p > 0.2f) {
        int cx = x + text_x, cy = y + caret_y, cw = K_CARET_W, ch = K_CARET_H;
        unsigned col = lvu_accent(lvu_pal.text);
        if (kb.trk == 2) {
            cx += kb.fx - K_CARET_W / 2, cy -= K_FLOAT_UP, ch += 2 * K_FLOAT_UP;
            if (cx < x + text_x) cx = x + text_x;
        } else if (kb.pos >= kb.len) {
            cx += kb.cw ? kb.cw + K_CARET_GAP : 0;
        } else {
            cw = 1;
            cx += kb.cw ? kb.cw - 1 : 0;
        }
        lvu_put_fill(l, cx, cy, cw, ch, col, 255, 1);
    }
}

static void draw_strip(lv_layer_t *l, int top) {
    int light = is_light(), tinted = lvu_host.tinted && lvu_pal.accent != 0;
    int y = top - K_STRIP_H, cx = zh_cands_x(), k;
    unsigned bg = light ? (tinted ? lvu_pal.surface : 0xDCDFE5) : lvu_ink(0x2A2A2C),
             sep = light ? (tinted ? lvu_pal.hair : 0xB8BCC4) : lvu_ink(0x48484A),
             hl = light ? (tinted ? lvu_pal.press : 0xC7C7CC) : lvu_ink(0x4A4A4E), ink = light ? 0x000000 : 0xFFFFFF,
             py_ink = light ? 0x6C6C70 : 0xAEAEB2;
    lv_area_t was = l->_clip_area, box = {cx, y, K_W - 1, top - 1};
    lvu_put_fill(l, 0, y, K_W, K_STRIP_H, bg, 255, 0);
    lvu_put_fill(l, 0, y, K_W, 1, sep, 255, 0);
    if (kb.src == S_PINYIN) {
        lvu_put_text(l, kb.py_label, K_PY_X, y, K_PY_MAX, K_STRIP_H, 16, py_ink, LV_TEXT_ALIGN_LEFT, 1);
        lvu_put_fill(l, cx - K_PY_X / 2, y + K_SEP_Y, 1, K_SEP_H, sep, 255, 0);
    }
    if (!lv_area_intersect(&l->_clip_area, &was, &box)) {
        l->_clip_area = was;
        return;
    }
    for (k = 0; k < kb.ncand; ++k) {
        int x0 = cx + kb.cand_off[k] - kb.sx, w = kb.cand_off[k + 1] - kb.cand_off[k];
        if (x0 + w <= cx) continue;
        if (x0 >= K_W) break;
        if (k == kb.hot) lvu_put_fill(l, x0 + 2, y + K_CHL_Y, w - 4, K_CHL_H, hl, 255, 5);
        lvu_put_text(l, kb.pool + kb.soff[k], x0 + K_CAND_PAD, y, w - K_CAND_PAD, K_STRIP_H, 20, ink,
                     LV_TEXT_ALIGN_LEFT, 1);
    }
    l->_clip_area = was;
}

static void draw_key_icon(lv_layer_t *l, const char *name, int x, int y, int w, int h) {
    const lv_image_dsc_t *g = lvu_pic_of(name);
    if (g) lvu_put_image(l, g, x + (w - (int)g->header.w) / 2, y + (h - (int)g->header.h) / 2, 256, 255);
}

void lvkb_draw(lv_layer_t *l) {
    int light = is_light(), tinted = lvu_host.tinted && lvu_pal.accent != 0;
    int top = pad_top(), id[K_NRECT], rx[K_NRECT], ry[K_NRECT], rw[K_NRECT], n, i;
    unsigned bg = light ? (tinted ? lvu_pal.surface2 : 0xD1D3D9) : lvu_ink(0x1C1C1E),
             kbg = light ? 0xFFFFFF : lvu_ink(0x4A4A4E),
             kdown = light ? (tinted ? lvu_pal.press : 0xC7C7CC) : lvu_ink(0x6E6E73),
             fn = light ? (tinted ? lvu_pal.press : 0xAEB3BE) : lvu_ink(0x2E2E32),
             fdown = light ? (tinted ? lvu_pal.hair : 0x959BA8) : lvu_ink(0x4A4A4E), on = light ? 0xFFFFFF : 0xE5E5EA,
             ondown = light ? 0xE5E5EA : 0xC7C7CC, pop = light ? 0xFFFFFF : lvu_ink(0x6E6E73),
             ink = light ? 0x000000 : 0xFFFFFF;
    if (kb.p <= 0.004f) return;
    if (strip_on()) draw_strip(l, top);
    lvu_put_fill(l, 0, top, K_W, K_H, bg, 255, 0);
    n = pad_rects(id, rx, ry, rw);
    for (i = 0; i < n; ++i) {
        int k = id[i], x = rx[i], y = top + ry[i], w = rw[i], down = kb.down_id == k && kb.zone == ZONE_PAD;
        unsigned col = k < K_KEYS || k == ID_SPACE ? (down ? kdown : kbg)
                       : k == ID_SHIFTON           ? (down ? ondown : on)
                                                   : (down ? fdown : fn);
        if (k == ID_GO && lvu_host.accent && !(kb.cfg.go_off && !kb.raw_n))
            col = down ? lvu_pal.pill_down : lvu_host.accent;
        lvu_put_fill(l, x, y, w, K_KH, col, 255, 5);
        if (k < K_KEYS) {
            if (kb.trk != 2) lvu_put_text(l, kb.lab[k], x, y, w, K_KH, 20, ink, LV_TEXT_ALIGN_CENTER, 1);
        } else if (k == ID_SHIFT) {
            draw_key_icon(l, "qk_shift", x, y, w, K_KH);
        } else if (k == ID_SHIFTON) {
            draw_key_icon(l, kb.caps ? "qk_shiftlock" : "qk_shifton", x, y, w, K_KH);
        } else if (k == ID_DEL) {
            draw_key_icon(l, "qk_delete", x, y, w, K_KH);
        } else if (k == ID_SYM) {
            const char *t = kb.page == P_LOWER ? "'" : kb.page == P_NUM ? "#+=" : "123";
            lvu_put_text(l, t, x, y, w, K_KH, 15, ink, LV_TEXT_ALIGN_CENTER, 1);
        } else if (k == ID_MODE) {
            lvu_put_text(l, kb.page <= P_UPPER ? "123" : "ABC", x, y, w, K_KH, 15, ink, LV_TEXT_ALIGN_CENTER, 1);
        } else if (k == ID_LANG) {
            lvu_put_text(l, K_TAGS[next_layer(kb.layer)], x, y, w, K_KH, 18, ink, LV_TEXT_ALIGN_CENTER, 1);
        } else if (k == ID_SPACE) {
            lvu_put_text(l, kb.cfg.space_word, x, y, w, K_KH, 15, ink, LV_TEXT_ALIGN_CENTER, 1);
        } else if (k == ID_GO) {
            int go_off = kb.cfg.go_off && !kb.raw_n;
            unsigned gink = go_off ? lvu_pal.text3 : lvu_host.accent ? lvu_on_rgb(col) : ink;
            lvu_put_text(l, kb.cfg.go_word, x, y, w, K_KH, 15, gink, LV_TEXT_ALIGN_CENTER, 1);
        }
    }
    /* Key pop-up balloon or accent strip. */
    if (kb.zone == ZONE_PAD && kb.down_id >= 0 && kb.down_id < K_KEYS) {
        if (kb.acc_on) {
            int sw = kb.an * K_ACC_CELL + 2 * K_ACC_PAD, slot = kb.arev ? kb.an - 1 - kb.asel : kb.asel;
            unsigned ahl = lvu_accent(light ? 0x1C1C1E : 0xEEEEEC);
            lvu_put_fill(l, kb.ax, kb.ay, sw, K_ACC_H, pop, 255, K_POP_R);
            lvu_put_fill(l, kb.ax + K_ACC_PAD + slot * K_ACC_CELL, kb.ay + K_ACC_PAD, K_ACC_CELL,
                         K_ACC_H - 2 * K_ACC_PAD, ahl, 255, K_POP_R - K_ACC_PAD);
            for (i = 0; i < kb.an; ++i) {
                int idx = kb.arev ? kb.an - 1 - i : i;
                unsigned c = idx == kb.asel ? (lvu_pal.accent || light ? 0xFFFFFF : 0x111111) : ink;
                lvu_put_text(l, kb.avar[idx], kb.ax + K_ACC_PAD + i * K_ACC_CELL, kb.ay, K_ACC_CELL, K_ACC_H, 20, c,
                             LV_TEXT_ALIGN_CENTER, 1);
            }
        } else {
            int k = kb.down_id, ky = top + kb.ky[k];
            int bx = LV_CLAMP(1, kb.kx[k] + kb.kw[k] / 2 - K_POP_W / 2, K_W - 1 - K_POP_W);
            int by = ky - K_POP_GAP - K_POP_H, sy = by + K_POP_H - K_STEM_UP;
            lvu_put_fill(l, kb.kx[k], sy, kb.kw[k], ky + K_KH - sy, pop, 255, 5);
            lvu_put_fill(l, bx, by, K_POP_W, K_POP_H, pop, 255, K_POP_R);
            lvu_put_text(l, kb.lab[k], bx, by, K_POP_W, K_POP_H, 34, ink, LV_TEXT_ALIGN_CENTER, 1);
        }
    }
}
