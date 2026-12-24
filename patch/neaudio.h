/* NetEase Cloud Music offline audio cache (patch/neaudio.c; docs/modules/netease.md "Offline cache"). */
#pragma once
#include "covercache.h"
#include "neparse.h"
#include "streamtap.h"

#define NE_CACHE_FILE "/mnt/data/m1plus/netease-cache"
#define NE_AUDIO_DIR CARD_DIR "/ne-audio"
#define NE_AUDIO_INDEX NE_AUDIO_DIR "/index"
#define NE_AUDIO_MAX (2u << 30)
#define NE_AUDIO_FILE_MAX (512u << 20)
#define NE_AUDIO_MAX_ENTRIES 2048
#define NE_AUDIO_INDEX_MAX (2u << 20)
#define NE_AUDIO_PATH 96

enum { NE_CACHE_OFF = 0, NE_CACHE_BACKGROUND = 1, NE_CACHE_BEFORE = 2 };

typedef struct {
    char song_id[NE_ID], title[NE_TITLE], sub[NE_SUB], album[NE_SUB], art[NE_ART];
    char file[64], level[16], type[8], path[NE_AUDIO_PATH];
    unsigned size, duration_ms, last_used, saved_seq;
} ne_cache_ent_t;

/* Saved mode 0/1/2; missing/invalid reads 1 (While Playing). */
int ne_cache_mode(void);
/* Save 0/1/2; returns the saved mode, or -1 when refused/failed. */
int ne_cache_set(int mode);
/* Translation key of a mode ("Off", "While Playing", "Before Play"). */
const char *ne_cache_mode_key(int mode);
/* 1 when path is a file directly in NE_AUDIO_DIR (a cache-owned path). */
int ne_cache_path_ours(const char *path);
/* Cache file path for a song id/type; 1 when valid and written. */
int ne_cache_path_for(const char *song_id, const char *type, char *out, unsigned cap);
/* 1 when a complete cached file exists for song_id; fills out. */
int ne_cache_lookup(const char *song_id, ne_cache_ent_t *out);
/* Update last access sequence and save the index; 1 on success. */
int ne_cache_touch(const char *song_id);
/* Local rows (NE_ROW_SONG) of valid cached songs, sorted most recently used first. */
int ne_cache_rows(ne_rows_t *out);
/* Total bytes of valid cached files. */
unsigned long long ne_cache_total(void);
/* Remove a cache entry and its file (used by tests / maintenance); 1 when removed. */
int ne_cache_remove(const char *song_id);

/* Queue a background download; priority 1 current, 0 prefetch. 1 accepted/active, 0 refused. */
int ne_cache_request(const ne_cache_ent_t *meta, const char *url, const char *type, unsigned url_size,
                     unsigned priority);
/* UI timer: apply completed worker results, update index/eviction, start pending work. */
void ne_cache_step(unsigned now_ms);
/* Cancel running + pending downloads and remove partial files. */
void ne_cache_cancel(void);
/* Take one failure notification (song id), 1 when present. */
int ne_cache_take_failed(char *song_id, unsigned cap);
/* Take one newly saved song id (applied by the last step), 1 when present. */
int ne_cache_take_saved(char *song_id, unsigned cap);
/* Protected song ids for eviction (current playing + active NetEase queue). */
void ne_cache_protect_set(const char *current_id, const char *const *ids, int n);
/* Hooks for Before Play hook 16: current queue record's local cache path. */
int ne_cache_before_start(void);
/* Adopt a completed hciplayer stream piece into the offline cache; 1 when renamed/indexed, 0 after cleaning part/done. */
int ne_cache_adopt_stream(const ne_cache_ent_t *meta, const char *url, const streamtap_done_t *done,
                          const char *part_path, const char *done_path);
