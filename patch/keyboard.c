/* The keyboard settings (Settings > General > Keyboards) and the lifetime of stock's Pinyin engine, used by the LVGL keyboard
 * (patch/lvkb.c) and Search. docs/modules/keyboard.md.
 */
#include "offsets.inc"
#include "stock.h"
#include "common.h"
#include "home.h"
#include "keyboard.h"

#define PY_ENGINE_PTR \
    (*(void *volatile *) \
         PY_ENGINE) /* the engine's global MatrixSearch*; its first byte is inited_ (docs/modules/addresses.md) */

enum { L_EN = 0, L_ZH = 1, L_FR = 2, L_N = 3 }; /* layer ids (KBLAST_FILE's digit) */

/* ---- the engine ---- */
/* Open the engine, or find it open: 0 when it is ready; *own says whether this call opened it (and so whoever asked must close it). */
static int kb_engine_open(int *own) {
    void *eng = PY_ENGINE_PTR;
    *own = 0;
    if (eng && *(volatile unsigned char *)
                   eng) /* an engine somebody else opened and initialised: use it as it is, leave it open */
        return 0;
    if (access(PINYIN_DICT, 0) != 0) {
        return -1;
    }
    if (eng)
        im_close_decoder(); /* stock's keyboard left an object that was never initialised (its dictionary is not there): ours replaces it */
    im_open_decoder(PINYIN_DICT, PINYIN_USER);
    eng = PY_ENGINE_PTR;
    if (!eng || !*(volatile unsigned char *)eng) {
        im_close_decoder();
        return -1;
    }
    *own = 1;
    return 0;
}

static int py_own __attribute__((section(".scratch")));
static int py_holds __attribute__((section(".scratch")));

/* The engine held open for as long as any holder wants it (the keyboard's Chinese layer, Search's matcher). 0 when it is ready. */
int pinyin_hold(void) {
    if (!py_holds && kb_engine_open(&py_own) != 0) return -1;
    ++py_holds;
    return 0;
}

/* The search matcher can outlive several LVGL keyboard views. */
void pinyin_release(void) {
    if (!py_holds || --py_holds) return;
    if (py_own) im_close_decoder();
    py_own = 0;
}

/* Settings > General > Keyboards: English is on unless its file says "0"; French (AZERTY) and Chinese (Pinyin) are on when theirs says "1".
 * Any of them may be turned off except the last one on (its row is dimmed, patch/m1plus.c kb_only_on; a toggle that would leave none keeps it on). */
int kb_en_setting(void) { return set_read(KBEN_FILE, '1') != '0'; }
int kb_fr_setting(void) { return set_read(KBFR_FILE, 0) == '1'; }
int kb_zh_setting(void) { return set_read(KBZH_FILE, 0) == '1'; }

/* The layer the language key last chose, kept across restarts (KBLAST_FILE, one digit: L_EN, L_ZH, L_FR); -1 for none. */
static int kb_last(void) {
    int c = set_read(KBLAST_FILE, 0);
    return c >= '0' && c < '0' + L_N ? c - '0' : -1;
}

static int kb_toggle(const char *file, int on, int layer) {
    if (on && kb_en_setting() + kb_fr_setting() + kb_zh_setting() == 1) return 1; /* the last keyboard on */
    if (home_set_digit(file, !on, 1) < 0) return -1;
    if (on && kb_last() == layer)
        unlink(KBLAST_FILE); /* off: forgotten, so turned on again it waits for the language key */
    return !on;
}

int kb_en_toggle(void) { return kb_toggle(KBEN_FILE, kb_en_setting(), L_EN); }
int kb_fr_toggle(void) { return kb_toggle(KBFR_FILE, kb_fr_setting(), L_FR); }
int kb_zh_toggle(void) { return kb_toggle(KBZH_FILE, kb_zh_setting(), L_ZH); }
