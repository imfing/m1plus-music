/* The LVGL Now Playing page's lyrics, stock side: the playing track's lines and what the page borrows from patch/lyrics.c
 * (docs/modules/lvgl-player.md "Now Playing"). patch/lvgl/lvlyr.c draws and moves them.
 *
 * As the player starts a track on the device, stock's mclLoadExLyric parses its .lrc (or, by patch/lyrics.c's hooks, its
 * embedded or untimed lyrics) into a deque of (second, text). We copy it once through stock's own readers, which take the
 * deque's lock. The lines of a TIDAL or Subsonic stream come from lt_track: stock reads
 * nothing for its path.
 */
#include "offsets.inc"
#include "stock.h"
#include "i18n.h"
#include "common.h"
#include "entries.h"
#include "covercache.h"
#include "fnv.h"
#include "lyrics.h"
#include "lvlyr.h"
#include "lyrtag.h"
#include "tdapi.h"
#include "sbapi.h"
#include "sbsrc.h"
#include "sbcache.h"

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
    void *block; /* the lines, their words, their texts */
    ly_clk ck;
    int to; /* a seek's second, and when */
    unsigned sought;
    unsigned sig, again; /* the lines as last seen; when to read them once more, 0 done */
    ly_row *row; /* a TIDAL song's, only while they are read */
    char *lrc;
    int nrow, row_plain;
} lvly __attribute__((section(".scratch")));

static int lvly_count(void) {
    int n = lvly.row ? lvly.nrow : mclGetLyricSize();
    return n < 0 ? 0 : n > LY_MAX ? LY_MAX : n;
}

static int lvly_at(int i) { return lvly.row ? lvly.row[i].ms : mclGetLyricTime(i) * 1000; }

static int lvly_streamed(void) { return tda_playing_stream() || sbs_playing_stream(); }

static void lvly_rows_begin(void) {
    unsigned n = 0;
    int raw;
    if (!lvly_streamed() || !(lvly.lrc = lt_track(cc_playing(), &n, &raw))) return;
    lvly.row = calloc(LY_MAX, sizeof *lvly.row);
    if (lvly.row) lvly.nrow = ly_lrc_rows(lvly.lrc, lvly.row, LY_MAX, &lvly.row_plain);
}

static void lvly_rows_end(void) {
    free(lvly.row);
    free(lvly.lrc);
    lvly.row = (ly_row *)0, lvly.lrc = (char *)0;
}

/* Line i's text (LY_BUF bytes, whole characters) and its timed pieces (LY_WORDS): the text's length, their number in *nw. */
static unsigned lvly_line(int i, char *out, lvn_word *w, int *nw) {
    char raw[LY_RAW_BUF];
    unsigned n = 0, k;
    memset(raw, 0, sizeof raw);
    if (lvly.row)
        snprintf(raw, sizeof raw, "%s", lvly.row[i].text);
    else
        mclGetLyricBuffer(i, raw, sizeof raw);
    while (raw[n]) ++n;
    for (k = n; k > 0 && ((unsigned char)raw[k - 1] & 0xc0) == 0x80; --k) {
    }
    if (k > 0 && (unsigned char)raw[k - 1] >= 0xc0) { /* the last character: cut off? */
        unsigned char lead = (unsigned char)raw[k - 1];
        if (n - k + 1 < (unsigned)(lead >= 0xf0 ? 4 : lead >= 0xe0 ? 3 : 2)) raw[k - 1] = 0;
    }
    *nw = ly_words(raw, out, LY_BUF, w, LY_WORDS);
    for (n = 0; out[n]; ++n) {
    }
    return n;
}

/* The times the tags leave open: a line starts with its first word (stock keeps the line's whole second only), text before
 * the first tag with the line, and a last word without an end lasts about as long as the others, at most to the next line. */
static void lvly_times(lvn_line *line, lvn_word *word, int n) {
    int i, k;
    for (i = 0; i < n; ++i) {
        const lvn_word *w = word + line[i].word;
        if (line[i].words && w->t0 >= 0 && w->t0 >= line[i].ms - 1000 && w->t0 < line[i].ms + 2000) line[i].ms = w->t0;
        if (i && line[i].ms < line[i - 1].ms) line[i].ms = line[i - 1].ms;
    }
    for (i = 0; i < n; ++i) {
        lvn_word *w = word + line[i].word;
        int m = line[i].words, len = LY_WORD_MS, next;
        if (!m) continue;
        if (w->t0 < 0) w->t0 = w->t1 >= 0 ? m1_min(line[i].ms, w->t1) : line[i].ms;
        w += m - 1;
        if (w->t1 < 0) {
            if (m > 1) len = m1_max(LY_WORD_MIN, m1_min((w->t0 - w[1 - m].t0) / (m - 1) * 3 / 2, LY_WORD_MAX));
            next = i + 1 < n ? line[i + 1].ms - w->t0 : len;
            w->t1 = w->t0 + m1_max(0, m1_min(len, next));
        }
        for (k = 0; k < m; ++k, --w)
            if (w->t1 < w->t0) w->t1 = w->t0;
    }
}

/* The number of lines and the first and last one's times: another track's lines give another. */
static unsigned lvly_sig(void) {
    int n = lvly_count();
    unsigned h = (FNV_SEED ^ (unsigned)n) * FNV_PRIME;
    if (lvly_streamed()) /* (sbc_gen: a cached file may hold lyrics the server does not send) */
        return (((h ^ tda_lyrics_gen()) * FNV_PRIME ^ sba_lyrics_gen()) * FNV_PRIME ^ sbc_gen()) * FNV_PRIME;
    if (n) h = (h ^ (unsigned)mclGetLyricTime(0)) * FNV_PRIME, h = (h ^ (unsigned)mclGetLyricTime(n - 1)) * FNV_PRIME;
    return h;
}

/* Whether the block's n lines are the model's. */
static int lvly_same(const lvn_lyrics *y, const lvn_line *line, const lvn_word *word, const char *text, int n) {
    int i, k;
    if (!y->ready || y->count != n) return 0;
    for (i = 0; i < n; ++i) {
        const char *a = text + line[i].at, *b = y->text + y->line[i].at;
        const lvn_word *v = word + line[i].word, *w = y->word + y->line[i].word;
        if (line[i].ms != y->line[i].ms || line[i].words != y->line[i].words) return 0;
        for (k = 0; k < line[i].words; ++k)
            if (v[k].at != w[k].at || v[k].end != w[k].end || v[k].t0 != w[k].t0 || v[k].t1 != w[k].t1) return 0;
        for (k = 0; a[k] && a[k] == b[k]; ++k) {
        }
        if (a[k] != b[k]) return 0;
    }
    return 1;
}

static int lvly_read(lvn_lyrics *y) {
    int n = lvly_count(), i, k, nw, font, pitch, gap, size = ly_size(), plain;
    unsigned total = 0, at = 0, len, words = 0, nword = 0;
    char buf[LY_BUF];
    lvn_word w[LY_WORDS], *word = (lvn_word *)0;
    lvn_line *line = (lvn_line *)0;
    char *text = (char *)0;
    for (i = 0; i < n; ++i) total += lvly_line(i, buf, w, &nw) + 1, words += (unsigned)nw;
    if (n) line = (lvn_line *)calloc(1, (unsigned)n * sizeof *line + words * sizeof *word + total);
    if (!line) n = 0;
    if (n) word = (lvn_word *)(line + n), text = (char *)(word + words);
    for (i = 0; i < n; ++i) {
        len = lvly_line(i, buf, w, &nw);
        if (at + len + 1 > total || nword + (unsigned)nw > words)
            break; /* (another track's since the sizes were taken) */
        memcpy(text + at, buf, len);
        for (k = 0; k < nw; ++k) word[nword + (unsigned)k] = w[k];
        line[i].ms = lvly_at(i), line[i].at = at;
        line[i].word = nword, line[i].words = (unsigned short)nw;
        at += len + 1, nword += (unsigned)nw;
    }
    n = i;
    plain = n && (lvly.row ? lvly.row_plain : ly_plain_lines(n, mclGetLyricTime));
    if (plain)
        for (i = 0; i < n; ++i) line[i].words = 0;
    lvly_times(line, word, n);
    ly_metrics(size, &font, &pitch, &gap);
    if (y->plain == plain && y->font == font && lvly_same(y, line, word, text, n)) {
        free(line);
        return 0;
    }
    free(lvly.block);
    lvly.block = line;
    y->line = line, y->word = word, y->text = text, y->count = n, y->plain = plain, y->ready = 1;
    y->font = font, y->pitch = pitch, y->gap = gap, y->bold_font = size > 0;
    ++y->gen;
    return 1;
}

void lvly_seek(int to) {
    unsigned now = time_now_ms();
    lvly.to = to, lvly.sought = now | 1;
    ly_clock_at(&lvly.ck, to, now);
}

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
    void *font = ly_font();
    if (!font || font_get_glyph(font, ch, size, &g)) return -1;
    out->x = g.x, out->y = g.y, out->w = g.w, out->h = g.h, out->advance = g.advance;
    out->data = g.format == GLYPH_FORMAT_ALPHA ? g.data : (const unsigned char *)0;
    return 0;
}

void lvly_open(lvn_lyrics *y) {
    y->ms = lvly_ms, y->glyph = lvly_glyph, y->latin = ly_latin, y->split = ly_split, y->join = ly_join;
    y->spring = ly_spring, y->delay = ly_delay, y->opacity = ly_opacity, y->dot_op = ly_dot_op;
    y->none = TR("player_nolyric"), y->find_word = TR("Find Lyrics");
}

void lvly_track(lvn_lyrics *y) {
    free(lvly.block);
    lvly.block = (void *)0;
    y->line = (lvn_line *)0, y->word = (const lvn_word *)0, y->text = (const char *)0,
    y->count = y->plain = y->ready = y->find = 0;
    ++y->gen;
    lvly.ck.ok = 0, lvly.sought = 0;
    lvly.again = (time_now_ms() + LVLY_SETTLE_MS) | 1;
}

int lvly_look(lvn_lyrics *y, int again) {
    int changed = 0, find;
    unsigned sig;
    if (lvly.again && (int)(time_now_ms() - lvly.again) >= 0) lvly.again = 0, again = 1;
    sig = lvly_sig();
    if (!y->ready || again || sig != lvly.sig) {
        lvly_rows_begin();
        lvly.sig = sig, changed = lvly_read(y);
        lvly_rows_end();
    }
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
