/* NetEase Cloud Music playback bridge, URL keep-alive and Hook 51 (patch/neplay.c; docs/modules/netease.md "Playback"). */
#pragma once
#include "neparse.h"

#define NE_REC_ID_BASE 0x60000000
#define NE_LIKE_REC_ID \
    0x7e000000 /* a synthetic record id for liking a browse row (the song id in REC_NAME; no playback slot) */
#define NE_QUEUE_MAX 500
#define NE_URL_AGE_MAX 600000u
#define NE_QUEUE_PENDING 3 /* a URL request for an uncached row is in flight */
#define NE_QUEUE_BUSY 4 /* another start or queue-add request is pending */
#define NE_QUEUE_OFF 5 /* the kill switch refuses new queue work */
/* ne_queue_take_result()'s failure answers below the UPNEXT_* refusals; each maps to an existing toast key. */
#define NE_QUEUE_NOWIFI (-9) /* Connect to Wi-Fi first */
#define NE_QUEUE_NOCLOCK (-10) /* Set the date first */
#define NE_QUEUE_NOCERT (-11) /* Certificates missing */
#define NE_QUEUE_AUTH (-12) /* Could not sign in */
#define NE_QUEUE_BLOCKED (-13) /* NetEase requested verification. Import a cookie file. */
#define NE_QUEUE_FAILED (-14) /* Try Again */

int ne_play_start(const ne_row_t *rows, int n, int start, int shuffle);
int ne_play_start_cached(const ne_row_t *rows, int n, int start, int shuffle);
/* Play Next (after == 0) / Play After (after != 0) for NetEase rows: 0 is refused by ne_queue_refusal(), UPNEXT_* or
 * NE_QUEUE_* status returned; rows keep their order. */
int ne_queue_refusal(void);
int ne_queue_add(const ne_row_t *rows, int n, int after);
/* Takes the completed async queue-add result (0: none; UPNEXT_ADDED or a refusal/error; *after gets 0 Play Next / 1 Play After). */
int ne_queue_take_result(int *after);
/* Drops any pending async queue add and its unconsumed result (page destroy / logout reset). */
void ne_queue_cancel(void);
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
int ne_liked(const char *song_id); /* the current account's liked set (0 unset/unknown/absent) */
int ne_likes_ready(void); /* 1 once the current account's liked set loaded (0 unloaded/fetching/failed) */
unsigned ne_likes_gen(void); /* bumps whenever the liked set or its optimistic state changes */
void ne_likes_need(const char *uid); /* UI-thread: fetch the liked set once per account when it can */
int ne_like_pending(void); /* queued playback + browse like requests waiting for an API result */
void ne_like_quiet(int on); /* suppress the per-request like failure toast (the page's batch toasts once at the end) */
void ne_play_cache_dropped(const char *song_id); /* cache file removed/evicted: invalidate matching playback slots */
int ne_like_toggle(void *rec);
void ne_likes_forget(const char *const *ids, int n); /* clear the liked state after a playlist removal from Favorites */
int ne_start_playqueue(int idx);
void ne_play_step(unsigned now_ms);
int ne_play_timer_active(void);
void ne_play_stop(void); /* explicit stop / logout: drop the session without writing the queue */
