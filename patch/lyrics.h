/* Shared lyrics helpers and hooks (patch/lyrics.c, used by LVGL lyrics patch/lvlyr.c).
 *
 * Copyright (c) 2026 Xin. MIT licence (see LICENSE).
 */
#pragma once

typedef struct {
    int ok, pos, playing, est;
    unsigned t;
} ly_clk;
void ly_clock(ly_clk *c, int pos, unsigned now, int playing);
int ly_lead(const char *s);
int ly_plain_lines(int n, int (*time)(int i));
void ly_metrics(int size, int *font, int *pitch, int *gap);
int ly_split(const char *s, unsigned char *bk, int (*span)(void *ctx, const char *s, int n), void *ctx);
void ly_join(const char *s, const unsigned char *bk, int rows, char *out);
unsigned ly_opacity(int dist);
unsigned ly_dot_op(int k, int el, int len);
int ly_spring(int o0, int elapsed);
int ly_delay(int i, int c);
int ly_latin(const char *s);
void ly_font(void);
int ly_size(void);
int ly_size_set(int size);
