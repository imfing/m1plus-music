/* The LVGL keyboard, stock-side bridge (patch/lvgl/lvkb.c, docs/modules/lvgl.md): reads keyboard settings, persists
 * the last language layer, and wraps stock's Google Pinyin engine for the LVGL keyboard's Chinese layer.
 *
 * Copyright (c) 2026 Xin. MIT licence (see LICENSE).
 */
#include "offsets.inc"
#include "stock.h"
#include "common.h"
#include "home.h"
#include "i18n.h"
#include "keyboard.h"
#include "utf8.h"
#include "lvhost.h"

#define PY_ENGINE_PTR (*(void *volatile *)PY_ENGINE)
#define py_predicts _ZN10ime_pinyin12MatrixSearch12get_predictsEPKtPA8_tj

enum { LK_EN = 0, LK_ZH = 1, LK_FR = 2, LK_N = 3 };

static unsigned lkb_u16_u8(const unsigned short *s, char *out, unsigned cap) {
    unsigned n = 0;
    while (*s) {
        unsigned cp = *s++, k;
        if (cp >= 0xd800 && cp < 0xdc00 && *s >= 0xdc00 && *s < 0xe000)
            cp = 0x10000 + ((cp - 0xd800) << 10) + (unsigned)(*s++ - 0xdc00);
        else if (cp >= 0xd800 && cp < 0xe000)
            cp = 0xfffd;
        k = m1_utf8_len(cp);
        if (n + k + 1 > cap) break;
        n += m1_utf8_put(out + n, cp);
    }
    out[n] = 0;
    return n;
}

static unsigned lkb_u8_u16(const char *s, unsigned n, unsigned short *out, unsigned cap) {
    unsigned i = 0, k = 0;
    while (i < n && k + 1 < cap) {
        unsigned char c = (unsigned char)s[i];
        if (c < 0x80) {
            out[k++] = c;
            i++;
        } else if (c < 0xe0 && i + 1 < n) {
            out[k++] = (unsigned short)(((c & 31) << 6) | (s[i + 1] & 63));
            i += 2;
        } else if (c < 0xf0 && i + 2 < n) {
            out[k++] = (unsigned short)(((c & 15) << 12) | ((s[i + 1] & 63) << 6) | (s[i + 2] & 63));
            i += 3;
        } else
            break;
    }
    out[k] = 0;
    return k;
}

/* One hold for the live keyboard view, including repeated switches to Chinese. */
static int lkb_py_held __attribute__((section(".scratch")));

static int lkb_py_open(void) {
    if (lkb_py_held) return 0;
    if (pinyin_hold() != 0) return -1;
    lkb_py_held = 1;
    return 0;
}

void lvkb_release(void) {
    if (lkb_py_held) pinyin_release();
    lkb_py_held = 0;
}

static int lkb_py_search(const char *raw, unsigned len, unsigned short *sp, int *nsp) {
    const unsigned short *p = (const unsigned short *)0;
    unsigned total, n, i;
    *nsp = 0;
    sp[0] = 0;
    im_reset_search();
    total = im_search(raw, len);
    if (total > 0) {
        n = im_get_spl_start_pos(&p);
        if (p && n <= KB_RAW_MAX) {
            for (i = 0; i <= n; ++i) sp[i] = p[i];
            *nsp = (int)n;
        }
    }
    return (int)total;
}

static int lkb_py_cand(int i, char *out, unsigned cap) {
    unsigned short cb[KB_CAND_U16];
    cb[0] = cb[KB_CAND_U16 - 1] = 0;
    if (!im_get_candidate((unsigned)i, cb, KB_CAND_U16)) return 0;
    cb[KB_CAND_U16 - 1] = 0;
    return (int)lkb_u16_u8(cb, out, cap);
}

static int lkb_py_choose(int k) {
    im_choose((unsigned)k);
    return (int)im_get_fixed_len();
}

static int lkb_py_predict(const char *buf, unsigned pos, char out[][25], int max) {
    unsigned short hist[8], pred[KB_PRED][8];
    unsigned at = pos, chars = 0, n, i;
    int got = 0;
    if (!PY_ENGINE_PTR) return 0;
    while (at >= 3 && chars < 7 && ((unsigned char)buf[at - 3] & 0xf0) == 0xe0) at -= 3, chars++;
    if (!chars) return 0;
    lkb_u8_u16(buf + at, pos - at, hist, 8);
    memset(pred, 0, sizeof pred);
    n = py_predicts(PY_ENGINE_PTR, hist, pred, KB_PRED);
    for (i = 0; i < n && i < KB_PRED && got < max; ++i) {
        pred[i][7] = 0;
        if (lkb_u16_u8(pred[i], out[got], 25)) ++got;
    }
    return got;
}

static void lkb_save_layer(int layer) { home_set_digit(KBLAST_FILE, layer, LK_N - 1); }

void lvkb_sync_layer(lvk_cfg *c) {
    int want, i;
    if (!c || c->layers <= 0) return;
    want = set_read(KBLAST_FILE, 0);
    want = want >= '0' && want < '0' + LK_N ? want - '0' : -1;
    for (i = 0; i < c->layers; ++i)
        if (c->order[i] == want) {
            c->layer = want;
            return;
        }
}

/* Populate an lvk_cfg from Settings > General > Keyboards and KBLAST_FILE. */
void lvkb_config(lvk_cfg *c, const char *hint, const char *go_word, int max, unsigned flags) {
    int want, i, have = 0;
    memset(c, 0, sizeof *c);
    c->hint = hint ? hint : "";
    c->go_word = go_word ? go_word : TR("Search");
    c->space_word = TR("space");
    c->max = max > 0 && max <= KB_MAX_LONG ? max : KB_MAX;
    c->flags = flags;
    if (kb_en_setting()) c->order[c->layers++] = LK_EN;
    if (kb_fr_setting()) c->order[c->layers++] = LK_FR;
    if (flags & KB_PASSWORD)
        c->layers = c->layers > 0;
    else if (kb_zh_setting() && access(PINYIN_DICT, 0) == 0)
        c->order[c->layers++] = LK_ZH;
    if (!c->layers) c->order[c->layers++] = LK_EN;
    want = set_read(KBLAST_FILE, 0);
    want = want >= '0' && want < '0' + LK_N ? want - '0' : -1;
    for (i = 0; i < c->layers; ++i) have |= c->order[i] == want;
    if (!have) {
        if (want >= 0 && !(flags & KB_PASSWORD)) unlink(KBLAST_FILE);
        want = c->order[0];
    }
    c->layer = want;
    c->py.open = lkb_py_open;
    c->py.search = lkb_py_search;
    c->py.cand = lkb_py_cand;
    c->py.choose = lkb_py_choose;
    c->py.predict = lkb_py_predict;
    c->py.save_layer = lkb_save_layer;
}

/* ---------------------------------------------------------------------------
 * Reusable single-field LVGL text-prompt page (lvc_view + LVC_FIELD + lvk_cfg).
 */
typedef struct {
    const char *title, *hint, *initial, *done_word;
    int max_len;
    kb_done_fn done;
} lkp_req;

static struct {
    void *win;
    lvc_model m;
    lvk_cfg kb;
    kb_done_fn done;
    int kb_sync, was_shown;
    char title[64], hint[64], done_word[32], text[KB_MAX_LONG + 1];
} lkp __attribute__((section(".scratch")));

static lkp_req lkp_want __attribute__((section(".scratch")));

static int lkp_has_text(const char *s) {
    while (s && *s == ' ') ++s;
    return s && *s != 0;
}

static unsigned lkp_trim(const char *s, char *out, unsigned cap) {
    unsigned a = 0, b, n;
    if (!s) {
        if (cap) out[0] = 0;
        return 0;
    }
    while (s[a] == ' ') ++a;
    b = a;
    while (s[b]) ++b;
    while (b > a && s[b - 1] == ' ') --b;
    n = b - a;
    if (n >= cap) n = cap ? cap - 1 : 0;
    if (n) memcpy(out, s + a, n);
    if (cap) out[n] = 0;
    return n;
}

static void lkp_item(int i, lvc_item *out) {
    if (i != 0) return;
    out->kind = LVC_FIELD;
    out->title = "";
    out->sub = lkp.hint;
    out->value = lkp.text;
    out->flags = LVC_F_ACTIVE;
}

static void lkp_sync_kb(void) {
    lkp.kb_sync = 0;
    lvkb_set_text(lkp.text);
    lvkb_set_go(lkp.done_word, lkp_has_text(lkp.text));
    lvc_redraw();
}

static void lkp_submit(void) {
    char out[KB_MAX_LONG + 1];
    kb_done_fn fn;
    lvkb_flush();
    if (!lkp_trim(lvkb_text(), out, sizeof out)) return;
    fn = lkp.done;
    lkp.done = (kb_done_fn)0;
    lvh_back();
    if (fn) fn(out);
}

static void lkp_act(int what, int arg) {
    (void)arg;
    if (what == LVU_BACK || what == LVC_BACK || what == LVC_BACK_POP) {
        lvh_back();
    } else if (what == LVK_CHANGE) {
        snprintf(lkp.text, sizeof lkp.text, "%s", lvkb_text());
        lvkb_set_go(lkp.done_word, lkp_has_text(lkp.text));
        lvc_redraw();
    } else if (what == LVK_GO || what == LVC_RIGHT) {
        lkp_submit();
    } else if (what == LVC_TAP) {
        if (!lvkb_shown()) lvkb_show(1);
    }
}

static int lkp_work(void) {
    if (lkp.kb_sync) {
        lkp_sync_kb();
        return 1;
    }
    return 0;
}

static void lkp_front(void) {
    if (lkp.kb_sync) lkp_sync_kb();
}

static void lkp_suspend(void) {
    snprintf(lkp.text, sizeof lkp.text, "%s", lvkb_text());
    lkp.was_shown = lvkb_shown();
}

static void lkp_wake(void) {
    lkp.kb.start_hidden = !lkp.was_shown;
    lkp.kb.go_off = !lkp_has_text(lkp.text);
    lkp.kb_sync = 1;
    lvc_give(&lkp.m, 0);
}

static void lkp_end(void) { memset(&lkp, 0, sizeof lkp); }

static int lkp_begin(void *win) {
    lkp_req r = lkp_want;
    memset(&lkp_want, 0, sizeof lkp_want);
    memset(&lkp, 0, sizeof lkp);
    lkp.win = win;
    lkp.done = r.done;
    snprintf(lkp.title, sizeof lkp.title, "%s", r.title && r.title[0] ? r.title : TR("Keyboard"));
    snprintf(lkp.hint, sizeof lkp.hint, "%s", r.hint ? r.hint : "");
    snprintf(lkp.done_word, sizeof lkp.done_word, "%s", r.done_word && r.done_word[0] ? r.done_word : TR("Done"));
    if (r.initial && r.initial[0]) snprintf(lkp.text, sizeof lkp.text, "%s", r.initial);
    lvkb_config(&lkp.kb, lkp.hint, lkp.done_word, r.max_len, 0);
    lkp.kb.go_off = !lkp_has_text(lkp.text);
    lkp.m.title = lkp.title;
    lkp.m.large_title = 0;
    lkp.m.right_kind = 2;
    lkp.m.right_text = lkp.done_word;
    lkp.m.count = 1;
    lkp.m.item = lkp_item;
    lkp.m.kb = &lkp.kb;
    lkp.kb_sync = 1;
    lvc_give(&lkp.m, 0);
    return 0;
}

int lvkb_prompt_open(const char *title, const char *hint, const char *initial, const char *done_word, int max_len,
                     kb_done_fn done) {
    static const lvh_page page = {
        .name = "LVGL Keyboard",
        .view = &lvc_view,
        .begin = lkp_begin,
        .act = lkp_act,
        .work = lkp_work,
        .front = lkp_front,
        .end = lkp_end,
        .suspend = lkp_suspend,
        .wake = lkp_wake,
    };
    int r;
    if (lkp.win) return -1;
    lkp_want.title = title, lkp_want.hint = hint, lkp_want.initial = initial;
    lkp_want.done_word = done_word, lkp_want.max_len = max_len, lkp_want.done = done;
    r = lvh_open(&page);
    if (r != 0) {
        memset(&lkp_want, 0, sizeof lkp_want);
        return r;
    }
    if (lkp.kb_sync) lkp_sync_kb();
    return 0;
}
