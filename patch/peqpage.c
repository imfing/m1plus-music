/* M1+ Music Equalizer formatting, APO preset save, and confirm helpers (docs/modules/peq.md).
 *
 * Copyright (c) 2026 Xin. MIT licence (see LICENSE).
 *
 * UI lives in patch/lvpeq.c (LVGL). This file keeps the shared formatting, decibel math,
 * APO preset writer (peq_save_new), and confirm dialog helper (peq_ask).
 */
#include "offsets.inc"
#include "stock.h"
#include "common.h"
#include "home.h"
#include "i18n.h"
#include "peq.h"
#include "peqpage.h"

#define MINUS "\xe2\x88\x92" /* U+2212: the sign of a cut */
#define DOT " \xc2\xb7 "
#define PG_TMP PEQ_DIR "/.save.tmp"

/* 10 * log10(x) to about 1e-5 dB; -120 for x too small. No libm log in the payload. */
__attribute__((noinline)) double pp_db10(double x) {
    int k = 0;
    double z, z2;
    if (!(x > 1e-12)) return -120;
    while (x >= 2) x *= 0.5, ++k;
    while (x < 1) x *= 2, --k;
    z = (x - 1) / (x + 1), z2 = z * z;
    return 4.342944819032518 *
           (2 * z * (1 + z2 * (1.0 / 3 + z2 * (1.0 / 5 + z2 * (1.0 / 7 + z2 * (1.0 / 9))))) + k * 0.6931471805599453);
}

/* v100 (hundredths) as "12", "0.7", "0.89": trailing zeros trimmed. Returns length. */
static unsigned pp_dec(char *s, unsigned v100) {
    unsigned w = v100 / 100, f = v100 % 100, n = 0, d = 0;
    char t[12];
    do t[d++] = (char)('0' + w % 10);
    while ((w /= 10) != 0);
    while (d) s[n++] = t[--d];
    if (f) {
        s[n++] = '.';
        s[n++] = (char)('0' + f / 10);
        if (f % 10) s[n++] = (char)('0' + f % 10);
    }
    s[n] = 0;
    return n;
}

void pp_qtext(char *out, unsigned size, double q) {
    char num[16];
    pp_dec(num, (unsigned)(q * 100 + 0.5));
    snprintf(out, size, "%s", num);
}

__attribute__((noinline)) void pp_freq(char *out, unsigned size, double f) {
    char num[16];
    unsigned hz10 = (unsigned)(f * 10 + 0.5);
    if (hz10 < 10000) {
        pp_dec(num, hz10 * 10);
        snprintf(out, size, "%s Hz", num);
    } else {
        pp_dec(num, (unsigned)(f / 10 + 0.5));
        snprintf(out, size, "%s kHz", num);
    }
}

__attribute__((noinline)) void pp_gain(char *out, unsigned size, double g, int plus) {
    int g10 = (int)(g * 10 + (g < 0 ? -0.5 : 0.5)), a = g10 < 0 ? -g10 : g10;
    snprintf(out, size, "%s%d.%d dB", g10 < 0 ? MINUS : g10 > 0 && plus ? "+" : "", a / 10, a % 10);
}

__attribute__((noinline)) void pp_line(char *out, unsigned size, const peq_band *b) {
    char q[16];
    const char *kind = b->type == 1 ? TR("Low shelf") : b->type == 2 ? TR("High shelf") : TR("Peak");
    pp_dec(q, (unsigned)(b->q * 100 + 0.5));
    snprintf(out, size, "%s" DOT "Q %s%s", kind, q, b->enabled == 2 ? DOT "L" : b->enabled == 3 ? DOT "R" : "");
}

void peq_label_colors(void *w, const char *rgb) {
    static const char *const prop[3] = {"style:normal:text_color", "style:disable:text_color",
                                        "style:focused:text_color"};
    int s;
    for (s = 0; s < 3; ++s) widget_set_prop_str(w, prop[s], rgb);
}

/* The bands that play, in frequency order (OFF filters go). Where band `follow` is now, -1 if it went. */
int peq_tidy(peq_preset *p, int follow) {
    int i, k, n = 0, at = -1;
    for (i = 0; i < p->count; ++i) {
        peq_band b = p->bands[i];
        if (!b.enabled) continue;
        for (k = n; k > 0 && p->bands[k - 1].frequency > b.frequency; --k) p->bands[k] = p->bands[k - 1];
        p->bands[k] = b;
        if (i == follow)
            at = k;
        else if (at >= k)
            ++at;
        ++n;
    }
    p->count = n;
    return at;
}

unsigned pp_num(char *out, double v) {
    unsigned n = 0, ip, fr, d, k;
    char t[12];
    int neg = v < 0;
    if (neg) v = -v;
    ip = (unsigned)v;
    fr = (unsigned)((v - ip) * 10000 + 0.5);
    if (fr >= 10000) ++ip, fr -= 10000;
    if (neg && (ip || fr)) out[n++] = '-';
    d = 0;
    do t[d++] = (char)('0' + ip % 10);
    while ((ip /= 10) != 0);
    while (d) out[n++] = t[--d];
    if (fr) {
        out[n++] = '.';
        for (k = 1000; k; k /= 10) {
            out[n++] = (char)('0' + fr / k % 10);
            if (!(fr % k)) break;
        }
    }
    out[n] = 0;
    return n;
}

static unsigned pg_text(char *out, unsigned size, const peq_preset *p, const char *stamp) {
    static const char *const type[3] = {"PK", "LSC", "HSC"};
    char f[16], g[16], q[16];
    unsigned n = 0;
    int i, scope = 1, line = 0;
#define PUT(...) \
    do { \
        int w_ = snprintf(out + n, size - n, __VA_ARGS__); \
        if (w_ < 0 || (unsigned)w_ >= size - n) return 0; \
        n += (unsigned)w_; \
    } while (0)
    if (stamp && stamp[0]) PUT("%s\n", stamp);
    if (p->automatic == 2) {
        pp_num(g, p->preamp);
        PUT("Preamp: %s dB\n", g);
    }
    if (p->balance != 0) { /* (alone, with no Preamp for both sides, it reads back as Auto) */
        pp_num(g, p->balance > 0 ? -p->balance : p->balance);
        PUT("Channel: %s\nPreamp: %s dB\nChannel: all\n", p->balance > 0 ? "L" : "R", g);
    }
    for (i = 0; i < p->count; ++i) {
        const peq_band *b = &p->bands[i];
        if (!b->enabled) continue;
        if (b->enabled != scope) {
            scope = b->enabled;
            PUT("Channel: %s\n", scope == 1 ? "all" : scope == 2 ? "L" : "R");
        }
        pp_num(f, b->frequency);
        pp_num(g, b->gain);
        pp_num(q, b->q);
        PUT("Filter %d: ON %s Fc %s Hz Gain %s dB Q %s\n", ++line, type[b->type >= 0 && b->type < 3 ? b->type : 0], f,
            g, q);
    }
#undef PUT
    return n;
}

/* Write p as APO text to path: a temp file that must parse back (into back), then the rename. */
int peq_store(const char *path, const peq_preset *p, const char *stamp, peq_preset *back) {
    char *text = calloc(1, PEQ_FILE_LIMIT + 1);
    peq_error err;
    unsigned len;
    int fd, ok = 0;
    if (!text) return 0;
    len = pg_text(text, PEQ_FILE_LIMIT, p, stamp);
    if (len) {
        mkdir(PEQ_DIR, 0755);
        fd = open(PG_TMP, O_WRONLY | O_CREAT | O_TRUNC, 0644);
        if (fd >= 0) {
            ok = write(fd, text, len) == (int)len && fsync(fd) == 0;
            ok = close(fd) == 0 && ok;
        }
    }
    free(text);
    ok = ok && peq_import_file(PG_TMP, back, &err) && rename(PG_TMP, path) == 0;
    if (!ok)
        unlink(PG_TMP);
    else
        peq_tidy(back, -1);
    return ok;
}

/* A typed name as a file name without its .txt (out: PEQ_NAME bytes): its length, 0 for none. */
unsigned peq_clean_name(char *out, const char *text) {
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

int peq_save_new(const char *text, const peq_preset *p, char *file, peq_preset *back) {
    char name[PEQ_NAME], path[sizeof(PEQ_DIR) + PEQ_NAME + 1];
    int total = 0;
    unsigned len;
    if (!(len = peq_clean_name(name, text))) return 0;
    memcpy(name + len, ".txt", 5);
    snprintf(path, sizeof path, "%s/%s", PEQ_DIR, name);
    if (access(path, 0) == 0) {
        pod_toast(TR("Name already in use"));
        return 0;
    }
    peq_list((char (*)[PEQ_NAME])0, 0, &total);
    if (total >= PQ_ROWS) {
        pod_toast(TR("Preset limit reached"));
        return 0;
    }
    if (!peq_store(path, p, (const char *)0, back)) {
        pod_toast(TR("Not saved"));
        return 0;
    }
    memcpy(file, name, len + 5);
    return 1;
}

int peq_ask(const char *text) {
    struct {
        int kind, ms;
        char text[MSGINFO_TEXT], text2[MSGINFO_TEXT];
    } info;
    unsigned i;
    memset(&info, 0, sizeof info);
    info.kind = 1;
    for (i = 0; text[i] && i < sizeof info.text - 1; ++i) info.text[i] = text[i];
    return pod_confirm_dialog(&info) == CONFIRM_YES;
}
