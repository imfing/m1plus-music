/* NetEase Cloud Music cover cache (patch/necover.c; docs/modules/netease.md "Covers"). */
#pragma once
#include "covercache.h"

#define NE_ART_DIR CARD_DIR "/ne-art"
#define NE_ART_MAX (32u << 20)

/* FNV-1a 32-bit of the original URL. */
unsigned ne_cover_hash(const char *url);
/* 1 cached, 0 queued or downloading, -1 no URL/card/failed or non-HTTPS. The file is NE_ART_DIR/<hash8>-250.jpg or -500.jpg. */
int ne_cover_get(const char *url, int big, char *path, unsigned cap);
/* Remove the oldest half of the cache when the folder is over 32 MiB. */
void ne_cover_trim(void);
