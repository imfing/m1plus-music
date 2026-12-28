/* M1+ Music Equalizer formatting, save, list, and confirm helpers (patch/peqpage.c, patch/peq_ui.c).
 *
 * Copyright (c) 2026 Xin. MIT licence (see LICENSE).
 */
#pragma once

#include "peq.h"

int peq_list(char (*names)[PEQ_NAME], int max, int *total);
int peq_delete(const char *file);
int peq_select(const char *file, peq_state *s, unsigned *skipped);
enum { PEQ_KEEP_SWITCH, PEQ_TURN_ON };
int peq_apply_file(peq_state *s, const char *file, int enable);
int peq_open(void);
void peq_set_flag(int on);
int peq_commit(const peq_state *s);
int peq_record(const peq_state *s);
void peq_renamed(const char *from, const char *to);
const char *peq_curve_key(int curve);
int peq_playing_name(char *buf, unsigned size);
void peq_shown(char *out, unsigned size, const char *file);
void peq_label_colors(void *w, const char *rgb);
void pp_gain(char *out, unsigned size, double g, int plus);
void pp_freq(char *out, unsigned size, double f);
void pp_qtext(char *out, unsigned size, double q);
void pp_line(char *out, unsigned size, const peq_band *b);
unsigned pp_num(char *out, double v);
int peq_ask(const char *text);
double pp_db10(double x);
int peq_save_new(const char *text, const peq_preset *p, char *file, peq_preset *back);
int peq_tidy(peq_preset *p, int follow); /* the bands that play, in frequency order; where band `follow` went */
int peq_store(const char *path, const peq_preset *p, const char *stamp, peq_preset *back);
unsigned peq_clean_name(char *out, const char *text);
