/* NetEase Cloud Music browse pages (patch/nepage.c, docs/modules/netease.md): the m1plus_nemusic window. */
#pragma once
int nemusic_open(void);
int nemusic_active(void);
/* The View & Sort group of a list level (NP_LIST_*), or -1 for an excluded level. */
int np_list_group(int kind);
