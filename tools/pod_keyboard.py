#!/usr/bin/env python3
"""The geometry of M1+ Music's own QWERTY keyboard (patch/lvgl/lvkb.c, docs/modules/keyboard.md).

lvkb.c has the same arithmetic (x0 = (320 - n w - (n - 1) 3 + 1) / 2) and letters; the tests take a key's place from here.

iPhone OS 1 proportions on the M1 Plus' 320 px screen: the pad is 180 px high at the bottom of the window (450 px under the 30 px status bar: the
bottom of the 480 px screen), 6 px of padding above and under four rows at a 44 px pitch, keys 36 px high. Letter keys are 29 px wide with 3 px
gaps (ten across: 317 px, a margin of 1.5 px: 2 on the left, 1 on the right), rows of nine and seven are centred, shift and delete are 40 wide at the
edges, the bottom row is 123 (74), space (163) and Search (74).
"""
SCREEN_W = 320
KB_PAD, KB_PITCH, KB_KH, KB_KW, KB_GAP = 6, 44, 36, 29, 3
KB_FN_W, KB_MODE_W, KB_NUM_KW = 40, 74, 41   # shift / delete / #+=; 123 / ABC and Search; the keys of the third row on the 123 and #+= pages
KB_EDGE = 2                                  # the left margin of a full row (the right one is 1)
KB_LANG_W = 40                               # the language key of row four (only with more than one keyboard enabled): the space key gives it the room
KB_MAX = 63                                  # bytes of text

WIN_H = 450                                  # the window under the status bar
LANG_TAGS = ('中', 'EN')                     # the language key's label: the layer a tap goes to (Chinese from English, English from Chinese)
FR_TAG = 'FR'                                # ... and the French layer's (the cycle is EN -> FR -> 中 -> EN over the layers that are on)

ROWS = {
    'abc': ('qwertyuiop', 'asdfghjkl', 'zxcvbnm'),
    'ABC': ('QWERTYUIOP', 'ASDFGHJKL', 'ZXCVBNM'),
    '123': ('1234567890', '-/:;()$&@"', ".,?!'"),
    '#+=': ('[]{}#%^*+=', '_\\|~<>€£¥`', ".,?!'"),
}
# The French layer's letter pages (AZERTY): the same 26 char key widgets (10 + 10 + 6), shift and delete as in English. Per-layer letter tables: one entry here and one in lvkb.c K_LETTERS.
FR_ROWS = {
    'abc': ('azertyuiop', 'qsdfghjklm', 'wxcvbn'),
    'ABC': ('AZERTYUIOP', 'QSDFGHJKLM', 'WXCVBN'),
}
# What the keys read: characters and the page switches, the same in every language (not translated: test/pod/i18n.py lets these literals through).
LABELS = frozenset(c for rows in ROWS.values() for row in rows for c in row) | {'#+=', '123', 'ABC'} | set(LANG_TAGS) | {FR_TAG}   # (the Chinese layer's pinyin separator ' is in the 123 page's row already)


def row_x(n, w):
    """The left edge of n keys of width w centred in the 320 px pad (rounded up)."""
    return (SCREEN_W - n * w - (n - 1) * KB_GAP + 1) // 2


def row_y(i): return KB_PAD + i * KB_PITCH


def layout(page, lang=False, zh=False, fr=False):
    """Pad-relative geometry of a page: {'keys': [(label, x, y, w)...] in char key widget order, 'fn': {name: (x, y, w)} for the function keys shown}.
    Function keys: shift (kb_shift or, while on, kb_shifton) on the letter pages, sym (#+= / 123) on the other two, del, mode (123 / ABC), space, go (Search).
    lang: the language key (kb_lang) sits right of 123 and space is that much narrower (more than one keyboard enabled). zh: the Chinese layer's letter page has no shift (no capitals are
    typed) and the pinyin separator ' (kb_sym) in its place. fr: the French layer's AZERTY letter pages (shift as in English)."""
    keys = []
    for r, row in enumerate(FR_ROWS[page] if fr and page in FR_ROWS else ROWS[page]):
        w = KB_NUM_KW if r == 2 and page in ('123', '#+=') else KB_KW
        x0 = row_x(len(row), w)
        keys += [(c, x0 + i * (w + KB_GAP), row_y(r), w) for i, c in enumerate(row)]
    letters = page in ('abc', 'ABC')
    left, right = KB_EDGE, SCREEN_W - 1 - KB_FN_W
    fn = {'sym' if zh and page == 'abc' else 'shift' if letters else 'sym': (left, row_y(2), KB_FN_W), 'del': (right, row_y(2), KB_FN_W), 'mode': (left, row_y(3), KB_MODE_W)}
    sx = left + KB_MODE_W + KB_GAP
    if lang:
        fn['lang'] = (sx, row_y(3), KB_LANG_W)
        sx += KB_LANG_W + KB_GAP
    fn['space'] = (sx, row_y(3), SCREEN_W - 1 - KB_MODE_W - KB_GAP - sx)
    fn['go'] = (SCREEN_W - 1 - KB_MODE_W, row_y(3), KB_MODE_W)
    return {'keys': keys, 'fn': fn}
