/* NetEase Cloud Music synced lyrics (patch/nelyric.c; docs/modules/netease.md "Lyrics"): an asynchronous fetch of the playing track's
 * timestamped LRC through patch/neapi.c, cached on the card for hook 49 to hand the stock lyric reader, and the UI-side reload trigger. */
#pragma once
#include "covercache.h"

#define NE_LYRIC_DIR CARD_DIR "/ne-lyrics"
#define NE_LYRIC_CAP 65532u /* text bytes (the stored file adds the 3-byte UTF-8 BOM; the reader's cap is 64 KiB) */

/* CARD_DIR/ne-lyrics/<hash8>.lrc: the cached synced lyrics file for a NetEase song id. */
void ne_lyric_cache_path(const char *song_id, char *path, unsigned cap);
/* 1 when that cache file exists on a mounted card. */
int ne_lyric_cache_exists(const char *song_id);
/* Hook 49 helper: for a NetEase session record with cached lyrics, writes the cache path into path (cap bytes) and answers 1. */
int ne_lyric_access(void *rec, char *path, unsigned cap);
/* UI timer step: follow the playing NetEase song, request its lyrics when missing, and reload stock's rows when they arrive. */
void ne_lyric_step(unsigned now_ms);
/* Mark the playing NetEase song as wanting lyrics (the lyrics page is shown or stock asked for its .lrc). */
void ne_lyric_request_current(void);
/* Clear that wish when the lyrics UI is left, covered or dark; stops background retries until asked again. */
void ne_lyric_clear_want(void);
/* Remove the oldest half of the lyric cache when it has more than 2048 files or holds over 128 MiB. */
void ne_lyric_trim(void);
/* The same, never deleting keep_path (the file just written); NULL protects nothing. */
void ne_lyric_trim_keep(const char *keep_path);
