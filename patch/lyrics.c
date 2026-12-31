/* M1+ Music lyrics hooks and shared LVGL lyrics math/wrapping helpers (docs/modules/lyrics.md).
 */
#include "offsets.inc"
#include "stock.h"
#include "home.h"
#include "lyrics.h"
#include "common.h"
#include "textgamma.h"
#include "covercache.h"
#include "lyrtag.h"

#define LY_SIZES 3
static const struct {
    unsigned char font, lh, gap;
} ly_sizes[LY_SIZES] = {{LY_FONT, LY_LINE_H, LY_GAP}, {26, 29, 10}, {22, 25, 9}};

static unsigned short ly_plain_n __attribute__((section(".scratch")));

#define LY_LRC_CAP 65536
#define LY_LRC_LINE 1000
#define LY_LRC_LINES 5999
#define LY_LRC_TMP "/tmp/m1plus-plain.lrc"

static int ly_lrc_tag(const char *s, const char *end) {
    int d = 0;
    if (*s++ != '[') return 0;
    while (s < end && *s >= '0' && *s <= '9' && d < 4) ++s, ++d;
    return d >= 1 && d <= 3 && s + 1 < end && *s == ':' && s[1] >= '0' && s[1] <= '9';
}

/* A time tag "[m:ss.f]" at s: its length, the time in *ms; 0 when it is none. */
static int ly_lrc_time(const char *s, int *ms) {
    const char *p = s + 1;
    int m = 0, sec = 0, f = 0, unit = 100;
    if (!ly_lrc_tag(s, s + strlen(s))) return 0;
    for (; *p != ':'; ++p) m = m * 10 + *p - '0';
    for (++p; *p >= '0' && *p <= '9' && sec < 100; ++p) sec = sec * 10 + *p - '0';
    if (*p == '.' || *p == ':')
        for (++p; *p >= '0' && *p <= '9'; ++p) f += (*p - '0') * unit, unit /= 10;
    if (*p != ']') return 0;
    *ms = (m * 60 + sec) * 1000 + f;
    return (int)(p + 1 - s);
}

int ly_lrc_rows(char *text, ly_row *row, int max, int *plain) {
    int n = 0, timed = 0, blank = 0, i, k;
    char *p, *next, *end;
    for (p = text; *p && !timed; ++p) timed = ly_lrc_time(p, &i) != 0;
    for (p = text; *p && n < max; p = next) {
        int first = n, len, ms;
        for (end = p; *end && *end != '\n' && *end != '\r'; ++end) {
        }
        next = *end ? end + 1 : end;
        *end = 0;
        while (*p == ' ' || *p == '\t') ++p;
        if (timed) {
            for (; n < max && (len = ly_lrc_time(p, &ms)) != 0; p += len) row[n++].ms = ms;
            for (i = first; i < n; ++i) row[i].text = p;
        } else if (*p) { /* (one blank line is kept between verses) */
            if (blank && n + 1 < max) row[n].ms = n * 1000, row[n++].text = end;
            row[n].ms = n * 1000, row[n++].text = p, blank = 0;
        } else
            blank = n > 0;
    }
    for (i = 1; timed && i < n; ++i) { /* (a line with several times) */
        ly_row r = row[i];
        for (k = i; k > 0 && row[k - 1].ms > r.ms; --k) row[k] = row[k - 1];
        row[k] = r;
    }
    *plain = !timed;
    return n;
}

static int ly_lrc_stamp(char *out, unsigned k) {
    unsigned m = k / 60, s = k % 60;
    out[0] = '[', out[1] = (char)('0' + m / 10), out[2] = (char)('0' + m % 10), out[3] = ':';
    out[4] = (char)('0' + s / 10), out[5] = (char)('0' + s % 10), out[6] = '.', out[7] = out[8] = '0', out[9] = ']';
    return 10;
}

static unsigned ly_lrc_copy(void *f, const char *p, const char *end) {
    unsigned k = 0, blank = 0;
    char line[10 + LY_LRC_LINE + 1];
    while (p < end && k < LY_LRC_LINES) {
        const char *e = p, *b;
        int o, t, len;
        while (e < end && *e != '\n' && *e != '\r') ++e;
        b = e;
        while (b > p && (b[-1] == ' ' || b[-1] == '\t')) --b;
        len = (int)(b - p);
        if (len > LY_LRC_LINE) {
            len = LY_LRC_LINE;
            while (len > 0 && ((unsigned char)p[len] & 0xc0) == 0x80) --len;
        }
        t = 0;
        while (t < len && (p[t] == ' ' || p[t] == '\t')) ++t;
        if (t == len) {
            blank = k > 0;
        } else {
            if (blank && k + 1 < LY_LRC_LINES) {
                o = ly_lrc_stamp(line, k);
                line[o++] = '\n';
                if (fwrite(line, 1, (unsigned)o, f) != (unsigned)o) return 0;
                ++k;
            }
            blank = 0;
            o = ly_lrc_stamp(line, k);
            for (t = 0; t < len; ++t) line[o++] = p[t] == '[' ? '(' : p[t] == ']' ? ')' : p[t];
            line[o++] = '\n';
            if (fwrite(line, 1, (unsigned)o, f) != (unsigned)o) return 0;
            ++k;
        }
        p = e < end && *e == '\r' && e + 1 < end && e[1] == '\n' ? e + 2 : e + 1;
    }
    return k;
}

static void *ly_lrc_file(const char *path, const char *mode) {
    unsigned n = 0, i, b = 0, k = 0, text = 0;
    char *src;
    void *f;
    ly_plain_n = 0;
    if (!access(KILL_SD, F_OK)) return fopen(path, mode);
    src = m1_read_file(path, LY_LRC_CAP + 3 + 1, &n);
    if (!src) return fopen(path, mode);
    if (n >= 3 && (unsigned char)src[0] == 0xef && (unsigned char)src[1] == 0xbb && (unsigned char)src[2] == 0xbf)
        b = 3;
    for (i = b; i < n && n - b <= LY_LRC_CAP; ++i) {
        if (src[i] == '[' && ly_lrc_tag(src + i, src + n)) break;
        text |= src[i] != ' ' && src[i] != '\t' && src[i] != '\r' && src[i] != '\n';
    }
    if (n - b > LY_LRC_CAP || i < n || !text || !(f = fopen(LY_LRC_TMP, "w"))) {
        free(src);
        return fopen(path, mode);
    }
    k = ly_lrc_copy(f, src + b, src + n);
    free(src);
    if (fclose(f) || !k || !(f = fopen(LY_LRC_TMP, mode))) {
        unlink(LY_LRC_TMP);
        return fopen(path, mode);
    }
    unlink(LY_LRC_TMP);
    ly_plain_n = (unsigned short)k;
    return f;
}

#define LY_EMB_TMP "/tmp/m1plus-embedded.lrc"
static unsigned char ly_emb_live __attribute__((section(".scratch")));

static void ly_emb_drop(void) {
    if (ly_emb_live) unlink(LY_EMB_TMP), ly_emb_live = 0;
}

int ly_lrc_access(char *path, int mode) {
    int r = access(path, mode), raw = 0, ok;
    unsigned n = 0;
    char *t;
    void *f;
    ly_emb_drop();
    if (!r || !access(KILL_SD, F_OK)) return r;
    t = lt_track(cc_playing(), &n, &raw);
    if (!t) return r;
    f = fopen(LY_EMB_TMP, "w");
    ok = f && (raw || fwrite("\xef\xbb\xbf", 1, 3, f) == 3) && fwrite(t, 1, n, f) == n;
    if (f && fclose(f)) ok = 0;
    free(t);
    if (!ok) {
        if (f) unlink(LY_EMB_TMP);
        return r;
    }
    ly_emb_live = 1;
    memcpy(path, LY_EMB_TMP, sizeof LY_EMB_TMP);
    return 0;
}

void *ly_lrc_open(const char *path, const char *mode) {
    void *f = ly_lrc_file(path, mode);
    ly_emb_drop();
    return f;
}

static const short ly_tab[LY_SPRING_MS / 10 + 1] = {
    1024, 1017, 998, 968, 931, 887, 838, 786, 732, 677, 622, 567, 513, 461, 412, 364, 320, 278, 239, 203, 171, 141,
    114,  90,   68,  49,  32,  18,  6,   -5,  -14, -21, -27, -31, -34, -37, -38, -39, -39, -39, -38, -37, -35, -34,
    -32,  -30,  -28, -25, -23, -21, -19, -17, -15, -14, -12, -10, -9,  -7,  -6,  -5,  -4,  -3,  -2,  -2,  -1};

__attribute__((noinline)) int ly_spring(int o0, int elapsed) {
    int idx, g, v;
    if (elapsed <= 0) return o0;
    if (elapsed >= LY_SPRING_MS) return 0;
    idx = elapsed / 10;
    g = ly_tab[idx] + (ly_tab[idx + 1] - ly_tab[idx]) * (elapsed % 10) / 10;
    v = (int)((long long)o0 * g / 1024);
    if (o0 > 0 && v < -LY_OVERSHOOT_MAX) v = -LY_OVERSHOOT_MAX;
    if (o0 < 0 && v > LY_OVERSHOOT_MAX) v = LY_OVERSHOOT_MAX;
    return v;
}

__attribute__((noinline)) int ly_delay(int i, int c) {
    int r = i - (c - 1), d = 0, s = LY_DELAY_MS;
    if (r > LY_POOL) r = LY_POOL;
    while (r-- > 0) {
        d += s;
        s = s * 20 / 21;
    }
    return d;
}

int ly_lead(const char *s) {
    const unsigned char *u = (const unsigned char *)s;
    int p = 0;
    for (;;) {
        if (u[p] == ' ' || u[p] == '\t')
            p += 1;
        else if (u[p] == 0xc2 && u[p + 1] == 0xa0)
            p += 2;
        else if (u[p] == 0xe2 && u[p + 1] == 0x80 && ((u[p + 2] >= 0x80 && u[p + 2] <= 0x8b) || u[p + 2] == 0xaf))
            p += 3;
        else if (u[p] == 0xe3 && u[p + 1] == 0x80 && u[p + 2] == 0x80)
            p += 3;
        else if (u[p] == 0xef && u[p + 1] == 0xbb && u[p + 2] == 0xbf)
            p += 3;
        else
            return p;
    }
}

/* A word tag at s: <m:ss>, with .f or :f to six digits. Its length, 0 none; *ms its time. */
static int ly_tag(const char *s, int *ms) {
    const char *p = s + 1;
    int m = 0, sec = 0, frac = 0, unit = 100, d;
    if (*s != '<') return 0;
    for (d = 0; d < 3 && *p >= '0' && *p <= '9'; ++d) m = m * 10 + (*p++ - '0');
    if (!d || *p++ != ':') return 0;
    for (d = 0; d < 2 && *p >= '0' && *p <= '9'; ++d) sec = sec * 10 + (*p++ - '0');
    if (!d || sec > 59) return 0;
    if (*p == '.' || *p == ':') {
        ++p;
        for (d = 0; d < 6 && *p >= '0' && *p <= '9'; ++d) frac += (*p++ - '0') * unit, unit /= 10;
        if (!d) return 0;
    }
    if (*p != '>') return 0;
    *ms = (m * 60 + sec) * 1000 + frac;
    return (int)(p + 1 - s);
}

int ly_words(const char *raw, char *out, int cap, lvn_word *w, int max) {
    int o = 0, n = 0, from = 0, t = -1, ms = 0, seen = 0, full = 0, k;
    raw += ly_lead(raw);
    for (;;) {
        k = ly_tag(raw, &ms);
        if (k || !*raw) { /* a piece ends, its blanks belong to none */
            int a = from, b = o;
            while (a < b && out[a] == ' ') ++a;
            while (b > a && out[b - 1] == ' ') --b;
            if (b > a && (k || seen) && max > 0) {
                if (n < max) w[n].at = (unsigned short)a, w[n].t0 = t, ++n;
                w[n - 1].end = (unsigned short)b, w[n - 1].t1 = k ? ms : -1;
            }
            if (!k) break;
            raw += k, seen = 1, t = ms, from = o;
            if (!o)
                raw += ly_lead(raw);
            else if (out[o - 1] == ' ') /* a tag between two blanks leaves one */
                while (*raw == ' ') ++raw;
            continue;
        }
        for (k = 1; ((unsigned char)raw[k] & 0xc0) == 0x80;) ++k;
        if (o + k >= cap) full = 1;
        if (full)
            raw += k;
        else
            while (k--) out[o++] = *raw++;
    }
    if (seen)
        while (o && out[o - 1] == ' ') --o;
    out[o] = 0;
    return n;
}

int ly_plain_lines(int n, int (*time)(int i)) {
    int i;
    if (!ly_plain_n || (n != ly_plain_n && !(n == LY_MAX && ly_plain_n > LY_MAX))) return 0;
    if (mclGetLyricSize() != (int)ly_plain_n) return 0;
    for (i = 0; i < n; ++i)
        if (time(i) != i) return 0;
    return 1;
}

static const unsigned short ly_bold[][2] = {
    {0x20, 0x7e},     {0xa0, 0xac},     {0xae, 0x148},    {0x14a, 0x1c3},   {0x1c5, 0x24f},   {0x374, 0x376},
    {0x37a, 0x37f},   {0x384, 0x38a},   {0x38c, 0x38c},   {0x38e, 0x3a1},   {0x3a3, 0x3d7},   {0x3dc, 0x3dd},
    {0x3f0, 0x3f6},   {0x3f9, 0x3fa},   {0x3fc, 0x479},   {0x480, 0x49d},   {0x4a0, 0x4ff},   {0x52f, 0x52f},
    {0x1e00, 0x1e9b}, {0x1e9d, 0x1eff}, {0x2000, 0x200a}, {0x2010, 0x2027}, {0x202f, 0x2055}, {0x2057, 0x2057},
    {0x205f, 0x205f}, {0x2070, 0x2071}, {0x2074, 0x208e}, {0x2090, 0x209c}, {0x20a0, 0x20af}, {0x20b1, 0x20b5},
    {0x20b8, 0x20ba}, {0x20bc, 0x20c0}, {0x2116, 0x2116}, {0x2122, 0x2122}};

__attribute__((noinline)) int ly_latin(const char *s) {
    const unsigned char *p = (const unsigned char *)s;
    while (*p) {
        unsigned c = *p++;
        if (c >= 0x80) {
            int n = c >= 0xf0 ? 3 : c >= 0xe0 ? 2 : c >= 0xc2 ? 1 : -1;
            if (n < 0 || c >= 0xf8) return 0;
            c &= 0x3f >> n;
            while (n--) {
                if ((*p & 0xc0) != 0x80) return 0;
                c = c << 6 | (*p++ & 0x3f);
            }
        }
        {
            unsigned k;
            for (k = 0; k < sizeof ly_bold / sizeof ly_bold[0]; ++k)
                if (c >= ly_bold[k][0] && c <= ly_bold[k][1]) break;
            if (k == sizeof ly_bold / sizeof ly_bold[0]) return 0;
        }
    }
    return 1;
}

/* The gamma goes on a font object once: a glyph miss comes here, and tg_apply looks for the kill switch's files. */
void *ly_font(void) {
    void *fm = font_manager();
    unsigned char *f = fm ? font_manager_get_font(fm, "lyrics", 0) : (void *)0;
    if (f && !tg_on(f)) tg_apply(fm, f);
    return f;
}

void ly_metrics(int size, int *font, int *pitch, int *gap) {
    int k = 2 - size;
    if (k < 0 || k >= LY_SIZES) k = 0;
    *font = ly_sizes[k].font, *pitch = ly_sizes[k].lh, *gap = ly_sizes[k].gap;
}

int ly_split(const char *s, unsigned char *bk, int (*span)(void *ctx, const char *s, int n), void *ctx) {
    int len = 0, w, sp, mk, rows = 1, rs = 0, x = 0, p = 0, k;
    while (s[len]) ++len;
    for (k = 0; k < LY_LINES_MAX; ++k) bk[k] = 0;
    w = span(ctx, s, len);
    if (!w) return 0;
    if (w <= LY_FIT_W) return 1;
    sp = span(ctx, " ", 1);
    if (!sp) return 0;
    mk = span(ctx, LY_MARK, sizeof LY_MARK - 1);
#define LY_LIM (rows == LY_LINES_MAX ? LY_ROW_W - mk : LY_ROW_W)
    for (;;) {
        int e = p, tw = 0;
        while (s[e] && s[e] != ' ') ++e;
        if (e > p && !(tw = span(ctx, s + p, e - p))) return 0;
        if (p > rs && x + sp + tw > LY_LIM) {
            if (rows == LY_LINES_MAX) {
                int rest = span(ctx, s + p, len - p);
                if (!rest) return 0;
                if (x + sp + rest > LY_ROW_W) bk[LY_LINES_MAX - 1] = (unsigned char)(p - 1);
                return rows;
            }
            bk[rows++ - 1] = (unsigned char)(p - 1), rs = p, x = 0;
        }
        if (p > rs) x += sp;
        if (x + tw <= LY_LIM) {
            x += tw;
        } else {
            int q = p;
            while (q < e) {
                int n = 1, cw;
                while (q + n < e && (s[q + n] & 0xc0) == 0x80) ++n;
                if (!(cw = span(ctx, s + q, n))) return 0;
                if (x && x + cw > LY_LIM) {
                    if (rows == LY_LINES_MAX) {
                        int rest = span(ctx, s + q, len - q);
                        if (!rest) return 0;
                        if (x + rest > LY_ROW_W) bk[LY_LINES_MAX - 1] = (unsigned char)q;
                        return rows;
                    }
                    bk[rows++ - 1] = (unsigned char)q, rs = q, x = 0;
                }
                x += cw, q += n;
            }
        }
        if (!s[e]) return rows;
        p = e + 1;
    }
#undef LY_LIM
}

void ly_join(const char *s, const unsigned char *bk, int rows, char *out) {
    int p, o = 0, k = 0, cut = rows > 1 ? bk[LY_LINES_MAX - 1] : 0;
    for (p = 0; s[p] && !(cut && p == cut); ++p) {
        if (k < rows - 1 && p == bk[k]) {
            out[o++] = '\n', ++k;
            if (s[p] == ' ') continue;
        }
        out[o++] = s[p];
    }
    if (cut)
        for (p = 0; p < (int)sizeof LY_MARK - 1; ++p) out[o++] = LY_MARK[p];
    out[o] = 0;
}

__attribute__((noinline)) unsigned ly_opacity(int dist) {
    static const unsigned char table[5] = {255, 115, 82, 61, 46};
    if (dist < 0) dist = -dist;
    return table[dist > 4 ? 4 : dist];
}

__attribute__((noinline)) unsigned ly_dot_op(int k, int el, int len) {
    int f, op, tri, left, fl = len - LY_DOT_FADE_MS;
    if (len <= 0) return 0;
    if (fl < 1) fl = 1;
    if (el < 0) el = 0;
    f = el * 3 - k * fl;
    f = f < 0 ? 0 : f > fl ? fl : f;
    op = LY_DOT_DIM + (255 - LY_DOT_DIM) * f / fl;
    tri = el % LY_DOT_BREATH_MS;
    if (tri > LY_DOT_BREATH_MS / 2) tri = LY_DOT_BREATH_MS - tri;
    op = op * (255 - (255 - LY_DOT_BREATH_MIN) * tri / (LY_DOT_BREATH_MS / 2)) / 255;
    left = len - el;
    if (left < LY_DOT_FADE_MS) op = left <= 0 ? 0 : op * left / LY_DOT_FADE_MS;
    return (unsigned)op;
}

/* The player gives whole seconds, and a new one is seen up to LY_LATE_MS after it began: the earliest look at one is the
 * best, so between two the monotonic clock goes on and only a second seen earlier than it says moves it. */
void ly_clock(ly_clk *c, int pos, unsigned now, int playing) {
    int dt = (int)(now - c->t), at = pos * 1000, lim;
    c->t = now;
    if (!c->ok || pos < c->pos || pos > c->pos + 1)
        c->est = at + 500, c->sure = 0;
    else {
        int was = c->est;
        if (playing && c->playing && dt > 0) c->est += dt;
        if (playing && !c->playing) c->sure = 0;
        if (pos > c->pos) {
            if (!c->sure || c->est < at)
                c->est = m1_max(at, was), c->sure = playing;
            else
                c->sure = playing && c->est <= at + LY_LATE_MS;
        }
        lim = at + 999 + (c->sure ? LY_LATE_MS : 0);
        if (c->est > lim) c->est = m1_max(lim, was);
    }
    c->ok = 1, c->pos = pos, c->playing = playing;
}

void ly_clock_at(ly_clk *c, int pos, unsigned now) {
    c->ok = 1, c->pos = pos, c->est = pos * 1000, c->t = now, c->sure = 0;
}

int ly_size(void) {
    int c = set_read(LYRSIZE_FILE, '2');
    return c == '0' ? 0 : c == '1' ? 1 : 2;
}

int ly_size_set(int size) { return home_set_digit(LYRSIZE_FILE, size, LY_SIZES - 1); }
