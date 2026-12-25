/* NetEase Cloud Music cover cache (patch/necover.c; docs/modules/netease.md "Covers"). */
#pragma once
#include "covercache.h"

#define NE_ART_DIR CARD_DIR "/ne-art"
#define NE_CACHE_ART_DIR CARD_DIR "/ne-cache-art"
#define NE_ART_MAX (32u << 20)

/* FNV-1a 32-bit of the original URL. */
unsigned ne_cover_hash(const char *url);
/* 1 cached, 0 queued or downloading, -2 temporary busy/backoff, -1 no URL/card/invalid URL. The file is NE_ART_DIR/<hash8>-250.jpg or -500.jpg. */
int ne_cover_get(const char *url, int big, char *path, unsigned cap);
/* Remove the oldest half of the cache when the folder is over 32 MiB. */
void ne_cover_trim(void);
/* Drop queued general covers not started yet (cached covers stay); the in-flight fetch is left to finish. */
void ne_cover_cancel_queued(void);
/* Cached song covers: same return values as ne_cover_get, one 500 px file NE_CACHE_ART_DIR/<hash8>.jpg, no 32 MiB trim. */
int ne_cached_cover_get(const char *url, char *path, unsigned cap);
/* Unlink the cached cover file for url when the card is mounted and cancel its queued/in-flight cached downloads. */
void ne_cached_cover_remove(const char *url);
/* Delete unreferenced .jpg files and leftover .jpg.tmp files in NE_CACHE_ART_DIR when the card is mounted. */
void ne_cached_cover_prune(const char *const *urls, int n);
