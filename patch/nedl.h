/* NetEase Cloud Music explicit offline download queue (patch/nedl.c, docs/modules/netease.md "Downloads"). */
#pragma once
#include "neparse.h"

#define NE_DL_DIR CARD_DIR "/ne-dl"
#define NE_DL_INDEX NE_DL_DIR "/index"
#define NE_DL_MAX 500

enum { NE_DL_QUEUED = 1, NE_DL_ACTIVE, NE_DL_PAUSED, NE_DL_FAILED };
enum {
    NE_DL_ERR_SPACE = 100,
    NE_DL_ERR_STORAGE,
    NE_DL_ERR_NOTMEDIA,
    NE_DL_ERR_NET,
    NE_DL_ERR_PLAY,
    NE_DL_ERR_IO,
    NE_DL_ERR_MEM
};

/* Queue song/program rows (duplicates/cached rows skip); returns added count, -1 without card, -2 without memory. */
int ne_dl_add(const ne_row_t *rows, int n);
/* 1 when an entry changed: pause a queued/active entry (the active transfer keeps its .part), resume a paused/failed one, cancel/remove. */
int ne_dl_pause(const char *song_id);
int ne_dl_resume(const char *song_id);
int ne_dl_cancel(const char *song_id);
/* 0 when not queued, else NE_DL_* (an active transfer being cancelled hides as gone). */
int ne_dl_state(const char *song_id);
int ne_dl_error(const char *song_id);
/* 1 when queued; bytes on disk and the expected/final total (0 when unknown). */
int ne_dl_progress(const char *song_id, unsigned *got, unsigned *total);
/* Rows of the queue in insertion order (caller frees with ne_rows_free). */
int ne_dl_rows(ne_rows_t *out);
int ne_dl_count(void);
unsigned ne_dl_version(void);
/* Changes when queue rows are added/removed or hidden (not on progress/state-only updates). */
unsigned ne_dl_struct_version(void);
/* UI timer tick: takes URL results, advances the worker/adoption, arms/stops the download timer. */
void ne_dl_step(unsigned now_ms);
/* Boot: load the persisted queue (queued/active resume; paused/failed wait for Retry). */
void ne_dl_boot(void);
/* Logout: cancel and remove every queued entry and partial file (completed cached songs stay). */
void ne_dl_clear(void);
