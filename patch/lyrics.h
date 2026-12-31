/* Shared lyrics helpers and hooks (patch/lyrics.c, used by LVGL lyrics patch/lvlyr.c).
 */
#pragma once
#include "lvpage.h"

typedef struct {
    int ok, pos, playing, est;
    unsigned t;
    int sure; /* a second was seen to begin since the last start or seek */
} ly_clk;
void ly_clock(ly_clk *c, int pos, unsigned now, int playing);
void ly_clock_at(ly_clk *c, int pos, unsigned now); /* a seek to the second pos */
int ly_lead(const char *s);
/* A line's text without its leading blanks and its word tags (<mm:ss.xx>) into out (cap bytes, may be raw), and up to max
 * timed pieces into w: t0 is -1 for text before the first tag, t1 is -1 for a last one without an end. Their number. */
int ly_words(const char *raw, char *out, int cap, lvn_word *w, int max);
int ly_plain_lines(int n, int (*time)(int i));
typedef struct {
    int ms;
    const char *text;
} ly_row;
/* The lines of LRC or plain text (*plain: a line a second), cut in place, at most max. Their number. */
int ly_lrc_rows(char *text, ly_row *row, int max, int *plain);
void ly_metrics(int size, int *font, int *pitch, int *gap);
int ly_split(const char *s, unsigned char *bk, int (*span)(void *ctx, const char *s, int n), void *ctx);
void ly_join(const char *s, const unsigned char *bk, int rows, char *out);
unsigned ly_opacity(int dist);
unsigned ly_dot_op(int k, int el, int len);
int ly_spring(int o0, int elapsed);
int ly_delay(int i, int c);
int ly_latin(const char *s);
void *ly_font(void); /* the bold face with its gamma, or 0; not to be kept (patch/lvhost.c lvh_font) */
int ly_size(void);
int ly_size_set(int size);
