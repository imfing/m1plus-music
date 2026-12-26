/* The LVGL Now Playing page's lyrics, stock side: the playing track's lines and what the page borrows from patch/lyrics.c
 * (docs/modules/lvgl-player.md "Now Playing"). patch/lvgl/lvlyr.c draws and moves them.
 *
 * Copyright (c) 2026 Xin. MIT licence (see LICENSE).
 *
 * As the player starts a track on the device, stock's mclLoadExLyric parses its .lrc (or, by patch/lyrics.c's hooks, its
 * embedded or untimed lyrics) into a deque of (second, text). We copy it once through stock's own readers, which take the
 * deque's lock. A server track's lyrics are in another deque: the stock-drawn page keeps those.
 */
#include "offsets.inc"
#include "stock.h"
#include "i18n.h"
#include "common.h"
#include "entries.h"
#include "fnv.h"
#include "lyrics.h"
#include "lvlyr.h"

#define LVLY_SEEK_MS 1500 /* a seek takes the player a moment, and until then it reports the old place */
#define LVLY_NEAR_S 2
#define LVLY_SETTLE_MS 800 /* stock may still be reading a new track's lyrics until then: they are read once more */

typedef struct {
    short x, y;
    unsigned short w, h, advance;
    unsigned char format, pitch;
    const unsigned char *data;
} lvly_glyph_t; /* AWTK's glyph_t, as patch/lvhost.c has it */

static struct {
    void *block; /* the lines, then their texts */
    void *font; /* the bold face */
    ly_clk ck;
    int to; /* a seek's second, and when */
    unsigned sought;
    unsigned sig, again; /* stock's lines as last seen; when to read them once more, 0 done */
} lvly __attribute__((section(".scratch")));

/* Line i's text without its leading blanks, cut at a character (LY_BUF bytes); its length. */
static unsigned lvly_text(int i, char *out) {
    char t[LY_BUF];
    int p, k, n = 0, lead;
    memset(t, 0, sizeof t);
    mclGetLyricBuffer(i, t, sizeof t);
    while (t[n]) ++n;
    for (k = n; k > 0 && ((unsigned char)t[k - 1] & 0xc0) == 0x80; --k) {
    }
    if (k > 0 && (unsigned char)t[k - 1] >= 0xc0) { /* the last character: cut off? */
        lead = (unsigned char)t[k - 1];
        if (n - k + 1 < (lead >= 0xf0 ? 4 : lead >= 0xe0 ? 3 : 2)) n = k - 1;
    }
    t[n] = 0;
    for (p = ly_lead(t), k = 0; p < n; ++p, ++k) out[k] = t[p];
    out[k] = 0;
    return (unsigned)k;
}

static int lvly_count(void) {
    int n = mclGetLyricSize();
    return n < 0 ? 0 : n > LY_MAX ? LY_MAX : n;
}

/* The number of lines and the first and last one's times: another track's lines give another. */
static unsigned lvly_sig(void) {
    int n = lvly_count();
    unsigned h = (FNV_SEED ^ (unsigned)n) * FNV_PRIME;
    if (n) h = (h ^ (unsigned)mclGetLyricTime(0)) * FNV_PRIME, h = (h ^ (unsigned)mclGetLyricTime(n - 1)) * FNV_PRIME;
    return h;
}

/* Whether the block's n lines are the model's. */
static int lvly_same(const lvn_lyrics *y, const lvn_line *line, const char *text, int n) {
    int i, k;
    if (!y->ready || y->count != n) return 0;
    for (i = 0; i < n; ++i) {
        const char *a = text + line[i].at, *b = y->text + y->line[i].at;
        if (line[i].t != y->line[i].t) return 0;
        for (k = 0; a[k] && a[k] == b[k]; ++k) {
        }
        if (a[k] != b[k]) return 0;
    }
    return 1;
}

static int lvly_read(lvn_lyrics *y) {
    int n = lvly_count(), i, font, pitch, gap, size = ly_size(), plain;
    unsigned total = 0, at = 0, len;
    char buf[LY_BUF];
    lvn_line *line = (lvn_line *)0;
    char *text = (char *)0;
    for (i = 0; i < n; ++i) total += lvly_text(i, buf) + 1;
    if (n) line = (lvn_line *)calloc(1, (unsigned)n * sizeof *line + total);
    if (!line) n = 0;
    if (n) text = (char *)(line + n);
    for (i = 0; i < n; ++i) {
        len = lvly_text(i, buf);
        if (at + len + 1 > total) break; /* (another track's since the sizes were taken) */
        memcpy(text + at, buf, len);
        line[i].t = mclGetLyricTime(i), line[i].at = at;
        at += len + 1;
    }
    n = i;
    plain = n && ly_plain_lines(n, mclGetLyricTime);
    ly_metrics(size, &font, &pitch, &gap);
    if (y->plain == plain && y->font == font && lvly_same(y, line, text, n)) {
        free(line);
        return 0;
    }
    free(lvly.block);
    lvly.block = line;
    y->line = line, y->text = text, y->count = n, y->plain = plain, y->ready = 1;
    y->font = font, y->pitch = pitch, y->gap = gap, y->bold_font = size > 0;
    ++y->gen;
    return 1;
}

void lvly_seek(int to) { lvly.to = to, lvly.sought = time_now_ms() | 1; }

int lvly_sought(int pos) {
    if (!lvly.sought) return pos;
    if (m1_abs(pos - lvly.to) > LVLY_NEAR_S && (int)(time_now_ms() - lvly.sought) < LVLY_SEEK_MS) return lvly.to;
    lvly.sought = 0;
    return pos;
}

static int lvly_ms(void) {
    int st = mclGetPlayStatus(), pos = st == 1 ? 0 : get_playtime();
    if (pos < 0) return -1;
    pos = lvly_sought(pos);
    ly_clock(&lvly.ck, pos, time_now_ms(), st == MB_PLAYING);
    return lvly.ck.est;
}

static int lvly_glyph(unsigned ch, unsigned size, lvu_glyph *out) {
    lvly_glyph_t g;
    if (!lvly.font || font_get_glyph(lvly.font, ch, size, &g)) return -1;
    out->x = g.x, out->y = g.y, out->w = g.w, out->h = g.h, out->advance = g.advance;
    out->data = g.format == GLYPH_FORMAT_ALPHA ? g.data : (const unsigned char *)0;
    return 0;
}

void lvly_open(lvn_lyrics *y) {
    void *fm = font_manager();
    ly_font(); /* the face is loaded, with its gamma */
    lvly.font = fm ? font_manager_get_font(fm, "lyrics", 0) : (void *)0;
    y->ms = lvly_ms, y->glyph = lvly_glyph, y->latin = ly_latin, y->split = ly_split, y->join = ly_join;
    y->spring = ly_spring, y->delay = ly_delay, y->opacity = ly_opacity, y->dot_op = ly_dot_op;
    y->none = TR("player_nolyric"), y->find_word = TR("Find Lyrics");
}

void lvly_track(lvn_lyrics *y) {
    free(lvly.block);
    lvly.block = (void *)0;
    y->line = (lvn_line *)0, y->text = (const char *)0, y->count = y->plain = y->ready = y->find = 0;
    ++y->gen;
    lvly.ck.ok = 0, lvly.sought = 0;
    lvly.again = (time_now_ms() + LVLY_SETTLE_MS) | 1;
}

int lvly_look(lvn_lyrics *y, int again) {
    int changed = 0, find;
    unsigned sig;
    if (lvly.again && (int)(time_now_ms() - lvly.again) >= 0) lvly.again = 0, again = 1;
    sig = lvly_sig();
    if (!y->ready || again || sig != lvly.sig) lvly.sig = sig, changed = lvly_read(y);
    find = !y->count && get_wifisignal() > 0 && onlineart_can();
    if (find != y->find) y->find = find, changed = 1, ++y->gen;
    return changed;
}

void *lvly_data(unsigned *size) {
    *size = sizeof lvly;
    return &lvly;
}

void lvly_drop(void) {
    free(lvly.block);
    memset(&lvly, 0, sizeof lvly);
}
