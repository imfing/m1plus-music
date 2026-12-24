/* NetEase Cloud Music playback bridge, URL keep-alive and Hook 51 (patch/neplay.c; docs/modules/netease.md "Playback"). */
#pragma once
#include "neparse.h"

#define NE_REC_ID_BASE 0x60000000
#define NE_LIKE_REC_ID \
    0x7e000000 /* a synthetic record id for liking a browse row (the song id in REC_NAME; no playback slot) */
#define NE_QUEUE_MAX 500
#define NE_URL_AGE_MAX 600000u

int ne_play_start(const ne_row_t *rows, int n, int start, int shuffle);
int ne_play_start_cached(const ne_row_t *rows, int n, int start, int shuffle);
unsigned ne_play_gen(void);
int ne_rec_ours(void *rec);
int ne_playing_ours(void);
int ne_rec_cover(void *rec, char *path, unsigned cap);
int ne_rec_thumb(void *rec, char *path, unsigned cap);
int ne_rec_size(void *rec);
int ne_rec_level(void *rec, char *out, unsigned cap);
const char *
ne_now_cover(void *rec); /* cached file path of the playing NetEase record's cover, NULL until it lands or when none */
int ne_rec_song_id(void *rec, char *out,
                   unsigned cap); /* copies the stable NetEase song id of a queue record; 1 when written */
int ne_rec_liked(void *rec);
int ne_like_toggle(void *rec);
int ne_start_playqueue(int idx);
int ne_cache_before_start(
    void); /* hook 16 helper: 1 when the current record is a Before Play cache path still missing (deferred) */
void ne_play_step(unsigned now_ms);
void ne_play_stop(void); /* explicit stop / logout: drop the session without writing the queue */
