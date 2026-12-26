/* The LVGL Now Playing page's lyrics and track information, stock side (patch/lvlyr.c, patch/lvinfo.c, docs/modules/lvgl-player.md "Now Playing").
 *
 * Copyright (c) 2026 Xin. MIT licence (see LICENSE). */
#pragma once
#include "lvpage.h"

void lvly_open(lvn_lyrics *y); /* a page opens */
void lvly_track(lvn_lyrics *y); /* another track: its lines are not read yet */
/* The lines of the track that plays: read when not yet, when stock's have changed or with `again`. 1: the model changed. */
int lvly_look(lvn_lyrics *y, int again);
/* A seek: until the player reports a position near `to`, or for a second and a half, the position is `to`. */
void lvly_seek(int to);
int lvly_sought(int pos); /* pos in seconds as the player has it: what to show */
void lvly_drop(void); /* the lines are freed */
void *lvly_data(unsigned *size); /* as lvt_data (patch/lvhost.h) */

/* The information on the playing record. 1: the model changed. */
int lvin_look(lvn_info *i, void *rec, int again);
int lvin_center(int mode, char codec[24], char val[32], int *gold, int *lit);
void lvin_drop(void);
void *lvin_data(unsigned *size);
