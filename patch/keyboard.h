/* Limits and flags of the LVGL keyboard (patch/lvkb.c) and the Pinyin engine it shares with patch/keyboard.c
 * (docs/modules/keyboard.md).
 */
#pragma once

/* The text of lvkb_prompt_open's field, spaces at both ends removed; called on the UI thread with the page closing. */
typedef void (*kb_done_fn)(const char *text);
#define KB_LITERAL 16 /* spaces are typed as pressed (leading, doubled, trailing; an SSID has them) */
#define KB_PASSWORD \
    8 /* a password field: one letter layer (no language key, no pinyin whatever the setting), starts lowercase, spaces
       * anywhere, the text untrimmed, shown masked, up to KB_PASS_MAX bytes */

int pinyin_hold(void); /* Pair each successful hold (0) with one release. */
void pinyin_release(void); /* The last holder closes only a decoder we opened. */
int lvkb_prompt_open(const char *title, const char *hint, const char *initial, const char *done_word, int max_len,
                     kb_done_fn done);

#define KB_MAX 63 /* bytes of text */
#define KB_MAX_LONG 255 /* ... where a caller asks for more (a feed or stream address) */
#define KB_PASS_MAX 127 /* ... in a KB_PASSWORD field (a WPA3 password; a WPA2 one is 63 bytes or 64 hex digits) */

#define KB_PRED 10 /* predictions asked for after a commit */
#define KB_RAW_MAX 39 /* letters of pinyin the engine takes */
#define KB_CAND_U16 48 /* char16 units given to im_get_candidate, the terminator included */
#define PINYIN_DICT "/release/assets/default/raw/data/gpinyin.dat" /* stock ships it; nothing else loads it */
#define PINYIN_USER "/proc/m1plus/pinyin-user.dat" /* neither readable nor creatable: no learning */
