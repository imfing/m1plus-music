/* TIDAL HTTP, OAuth2 and stock-compatible tidal.conf persistence (patch/tdnet.c; docs/modules/tidal.md).
 */
#pragma once
#include "m1job.h"
#include "sbnet.h"
#include "tdapi.h"

/* Load/save/clear /mnt/data/tidal.conf in the exact 0xa44-byte stock layout. 1 loaded/saved, 0 missing/empty, -1 error. */
int tdn_conf_load(td_conf_t *out);
int tdn_conf_save(const td_conf_t *in);
int tdn_conf_clear(void);

/* Streaming quality (0..3), synced with stock /mnt/data/config.ini [SYSSET] QUALITY. */
int tdn_quality_load(void);
int tdn_quality_save(int q);

/* Low-level HTTPS request over net.c (NET_HTTPS | NET_NODOWNGRADE). Returns TD_OK on HTTP 2xx, else TD_* error. */
int tdn_http(const char *method, const char *url, const char *auth_hdr, const char *sess_hdr, const char *post_body,
             sbn_sink_t *sink, long timeout_s);

/* OAuth2 flows (reading stock client_id/client_secret from pinned demo rodata). */
int tdn_device_auth(sbn_sink_t *sink, td_auth_dev_t *out);
int tdn_poll_token(const char *device_code, sbn_sink_t *sink, td_conf_t *conf);
int tdn_fetch_session(td_conf_t *conf, sbn_sink_t *sink);
int tdn_refresh_token(td_conf_t *conf, sbn_sink_t *sink);
int tdn_logout(const td_conf_t *conf, sbn_sink_t *sink);

/* Authenticated TIDAL v1 API call; auto-refreshes access_token once on HTTP 401 when refresh_token is present. */
int tdn_api(td_conf_t *conf, const char *method, const char *path_query, const char *post_body, sbn_sink_t *sink,
            int *refreshed);
/* Extended API call supporting If-None-Match request header and ETag response header capture (for playlist edits). */
int tdn_api_ex(td_conf_t *conf, const char *method, const char *path_query, const char *post_body,
               const char *if_none_match, char *etag_out, unsigned etag_cap, sbn_sink_t *sink, int *refreshed);

/* Download a cover image to path (via temp + rename). 1 ok, -1 error. */
int tdn_download_cover(const char *url, const char *final_path, sbn_sink_t *sink);

typedef void (*tdn_prog_fn)(int pct, void *user);

/* What an interrupted download left on the card, so that the next try goes on from there. Kept in memory only and used
 * by one thread; tmp is "" when there is nothing. */
typedef struct {
    char tmp[160]; /* the .part file */
    long long bytes, total; /* its size; the whole file's (0 for DASH) */
    unsigned segs, next_seg; /* DASH: the segments in all (0: a plain file) and the first one missing */
} tdn_part_t;
/* Delete the .part file and forget it. */
void tdn_part_drop(tdn_part_t *part);

/* Stream-download an audio file directly to final_path via .part + atomic rename, honoring SD space and cancel (may be
 * NULL). With part, a transfer that was cut off is recorded there and the next call for the same file resumes it.
 * 1 ok, 0 aborted, -1 error. */
int tdn_download_audio(const char *url, const char *final_path, const char *dir, const m1_ctok_t *cancel);
int tdn_download_audio_prog(const char *url, const char *final_path, const char *dir, const m1_ctok_t *cancel,
                            tdn_prog_fn prog, void *prog_user, tdn_part_t *part, net_conn_t *conn);
/* Download and remux a DASH FLAC stream (init.mp4 dfLa + .m4s mdat segments) into a standard .flac file, resuming at
 * a segment. 1 ok, 0 aborted, -1 error. */
int tdn_download_dash_flac(const td_dash_t *dash, const char *final_path, const char *dir, const m1_ctok_t *cancel,
                           tdn_prog_fn prog, void *prog_user, tdn_part_t *part, net_conn_t *conn);

/* Resolve a track's stream URL and audio specs via playbackinfopostpaywall (falls back from HI_RES_LOSSLESS to LOSSLESS if non-BTS,
 * unless cancel, which may be NULL, says stop). Nor is a request made again with a renewed token then: TD_CANCELLED. */
int tdn_playback_info(td_conf_t *conf, const char *track_id, int quality, sbn_sink_t *sink, char *url_out,
                      unsigned url_cap, td_stream_info_t *info_out, int *refreshed, const m1_ctok_t *cancel);
/* Resolve a track's HI_RES_LOSSLESS DASH FLAC manifest (or direct BTS URL into url_out if BTS is returned).
 * Returns 2 if DASH parsed into dash_out, 1 if direct BTS into url_out, else <= 0 (TD_* error). cancel as above. */
int tdn_playback_hires(td_conf_t *conf, const char *track_id, sbn_sink_t *sink, char *url_out, unsigned url_cap,
                       td_dash_t *dash_out, td_stream_info_t *info_out, int *refreshed, const m1_ctok_t *cancel);
int tdn_playback_url(td_conf_t *conf, const char *track_id, int quality, sbn_sink_t *sink, char *url_out,
                     unsigned url_cap, int *refreshed);
