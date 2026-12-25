/* NetEase Cloud Music offline audio cache (patch/neaudio.c; docs/modules/netease.md "Offline cache"). */
#pragma once
#include "covercache.h"
#include "neparse.h"
#include "streamtap.h"

#define NE_CACHE_FILE "/mnt/data/m1plus/netease-cache"
#define NE_AUDIO_DIR CARD_DIR "/ne-audio"
#define NE_AUDIO_INDEX NE_AUDIO_DIR "/index"
#define NE_AUDIO_MAX (8ull << 30)
#define NE_AUDIO_FILE_MAX (512u << 20)
#define NE_AUDIO_MAX_ENTRIES 2048
#define NE_AUDIO_INDEX_MAX (2u << 20)
#define NE_AUDIO_PATH 96

enum { NE_CACHE_OFF = 0, NE_CACHE_BACKGROUND = 1 };

typedef struct {
    char song_id[NE_ID], title[NE_TITLE], sub[NE_SUB], album[NE_SUB], art[NE_ART];
    char file[64], level[16], type[8], path[NE_AUDIO_PATH];
    unsigned size, duration_ms, last_used, saved_seq, play_count;
} ne_cache_ent_t;

/* Saved mode 0/1; missing/invalid reads 1 (While Playing). Released builds wrote 2 (Before Play): it reads While Playing (temporary, drop later). */
int ne_cache_mode(void);
/* Save 0/1; returns the saved mode, or -1 when refused/failed. */
int ne_cache_set(int mode);
/* Translation key of a mode ("Off", "While Playing"). */
const char *ne_cache_mode_key(int mode);
/* 1 when path is a file directly in NE_AUDIO_DIR (a cache-owned path). */
int ne_cache_path_ours(const char *path);
/* Cache file path for a song id/type; 1 when valid and written. */
int ne_cache_path_for(const char *song_id, const char *type, char *out, unsigned cap);
/* 1 when a complete cached file exists for song_id; fills out. */
int ne_cache_lookup(const char *song_id, ne_cache_ent_t *out);
/* Update last access sequence and save the index; 1 on success. */
int ne_cache_touch(const char *song_id);
/* Update last access sequence in memory only; flushed by ne_cache_flush (coalesces playback LRU writes). */
int ne_cache_touch_lazy(const char *song_id);
/* Save a pending lazy touch when due (at least 60 s since the last flush) or always with force. */
void ne_cache_flush(unsigned now_ms, int force);
/* Local rows (NE_ROW_SONG) of valid cached songs, sorted most recently used first. */
int ne_cache_rows(ne_rows_t *out);
/* Total bytes of valid cached files. */
unsigned long long ne_cache_total(void);
/* 1 when the cache index exists but could not be read/parsed; files are left untouched and retried later. */
int ne_cache_index_unreadable(void);
/* Remove a cache entry and its file; 1 when removed. */
int ne_cache_remove(const char *song_id);
/* Remove every cached audio file and cached cover; returns removed count, or -1 without a card / on index failure. */
int ne_cache_clear(void);

/* Stop the stream tap and clear the pending saved notification. */
void ne_cache_cancel(void);
/* Take one newly saved song id (applied after adoption), 1 when present. */
int ne_cache_take_saved(char *song_id, unsigned cap);
/* Protected song ids for eviction (current playing + active NetEase queue). */
void ne_cache_protect_set(const char *current_id, const char *const *ids, int n);
/* Adopt a completed hciplayer stream piece into the offline cache; 1 when renamed/indexed, 0 after cleaning part/done. */
int ne_cache_adopt_stream(const ne_cache_ent_t *meta, const char *url, const streamtap_done_t *done,
                          const char *part_path, const char *done_path);
/* Adopt an explicit download .part (already complete and closed) into the cache; 1 when renamed/indexed, 0 refused (part left). */
int ne_cache_adopt_download(const ne_cache_ent_t *meta, const char *part_path);
/* Bytes in active download .part files reserved against the 8 GiB cache quota (serialized; the download worker adds as it writes). */
void ne_cache_reserve_add(unsigned long long bytes);
void ne_cache_reserve_sub(unsigned long long bytes);
void ne_cache_set_reserved(unsigned long long bytes);
unsigned long long ne_cache_reserved(void);
/* Make room for an explicit download: extra complete cache bytes needed beyond the current reservation; sets the cap for
 * the file's remaining bytes. 1 and *cap_out when room (evicting unprotected LRU entries), 0 when none. */
int ne_cache_download_cap(unsigned long long need, unsigned long long *cap_out);
