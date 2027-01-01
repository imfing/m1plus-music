/* The Navidrome library source (patch/sbsrc.c; docs/modules/subsonic.md "The seam"): records for the pages, the stock queue for a play, the row extras and the row-menu actions.
 *
 * Records (stSongInfo, see patch/libsrc.h): REC_PATH "nd://<server id>", REC_ID synthetic <= -3 (a hash of the id; -2 stays ID_ALL_SONGS; the queue records of a play carry sba_queue_note's ids, <= -2, below), REC_TITLE / REC_ALBUM / REC_ARTIST the texts,
 * REC_TRACK / REC_DISC / REC_YEAR / REC_TIME_CREATE the numbers, REC_TYPE 8 for a track and 4 for an album, artist, playlist or All Songs row; REC_NAME and the other strings are NULL
 * (cc_str reads them as ""). One more string, at +0x28, is the row's own data (tab separated, a leading letter t / a / r / p for the kind): a track's length, file suffix, favourite flag,
 * coverArt id and album id, an album's cover, artist id, track count, length and favourite flag, an artist's or playlist's cover and counts. rec_id / cover / seconds / row / act / play read it,
 * so a record needs nothing else to be played or acted on, even when it was copied.
 *
 * The queue records a play builds are not these: their REC_PATH is the stream address (or the local file) and their REC_ID the synthetic id sba_queue_note gives, so the stock player and
 * Now Playing work on them. The playing marker is therefore sbs_playing(rec_id), never a REC_PATH comparison.
 */
#pragma once
#include "libsrc.h"
#include "sbapi.h"

#define SBS_SONGS_MAX \
    10000 /* rows of the Songs list held as records (about 3.4 MB with 36 character ids); songs.idx may hold more, the list stops here and is then complete */

extern const lib_src_t
    lib_nd; /* the Navidrome source; lib_navidrome() (patch/libsrc.h) hands it out while a server is saved */

extern const ls_pl_t sbs_pl; /* the server's playlists the user owns (patch/libsrc.h ls_pl) */

/* The words (translated, valid until the next call) for an SBA_* failure of a download (sbs_message) or of a request, a sync or a ping (sbs_request_message); status is the HTTP status for SBA_HTTP (else 0). */
const char *sbs_message(int code, int status);
/* The same words for a request, a sync or a ping that failed: SBA_NET reads "Can't connect to the server" (sbs_message's "Download interrupted" is a download's). */
const char *sbs_request_message(int code, int status);
/* 1 when the stock player is on the Navidrome track with this server id (a streamed or a downloaded file): the playing marker of a page with a Navidrome source. */
int sbs_playing(const char *id);
void sbs_dl_resume(
    void); /* the Subsonic root page (its open, and Wi-Fi coming back while it is up): downloads that wait with no worker running start again (sba_dl_resume), with the keep-awake timer */
void sbs_awake(void); /* a Subsonic song starts: the keep-awake tick runs (it also scrobbles and fetches ahead) */
void sbs_dl_cancel_all(
    void); /* every waiting download goes, and the tracks an album's or a playlist's Download has yet to queue (Clear, Sign Out, another server or user) */
void *sbs_playlist_scan(
    const lib_src_t *s,
    void *
        rec); /* a playlist row's tracks like src->list, but a cached playlist is not asked for again (the Playlists page's scan of all of them) */
/* Now Playing's Go to Album / Go to Artist (patch/playmore.c) for a track of ours. sbs_playing_ours: 1 when the player is on a track a Navidrome page queued (a stream or its downloaded file; a
 * downloaded file played from the card's own library is the card's, 0). sbs_playing_album / sbs_playing_artist: that track's album / artist as a list of one record of lib_nd (the caller destroys it) for
 * album_open_src / albums_open_src; NULL when it is not known (a track without an album id; an artist the sync has not listed). Files only, no request. */
int sbs_playing_ours(void);
int sbs_playing_stream(
    void); /* the player is on a Subsonic song that was queued as one of the server's (a downloaded file does not count); told by the path, so it holds without the queue map */
void *sbs_playing_album(void);
void *sbs_playing_artist(void);
int sbs_album_has_artist(void *rec);
void *sbs_album_artist(void *rec);
int sbs_track_has_album(void *rec);
int sbs_track_has_artist(void *rec);
void *sbs_track_album(void *rec);
void *sbs_track_artist(void *rec);
/* The full track a record stands for (Get Info, a download, a star): the record's own data, completed from the album's cache file when that has the track (sizes, bit rate). 1 for a track record, else 0. */
int sbs_track(void *rec, sba_track_t *out);
/* A cover file of the source by key (the 8 hex digits of its name, sba_cover_hash): "file://<path>" in out (80 bytes) when the file is there with a picture, else NULL. grid_t.url for a page whose tiles hold such keys. */
const char *sbs_cover_url(char *out, unsigned key);
/* The cover keys of a list of tracks for a mosaic (the Playlists page, a playlist's header): the first four distinct cover files among the first PL_SCAN tracks, as sbs_cover_url keys, into key (4). src->cover is
 * asked for each track's album (the files that are missing are fetched). *miss (NULL ok) is set when a cover was asked for and is not there yet. The number of keys. */
int sbs_mosaic_keys(const lib_src_t *src, void *list, unsigned *key, int *miss);
/* A Shuffle's walk over a list of `count` rows, longer than a queue: row (start + k * stride) % count for k = 0, 1, ... The stride is random and coprime with the count, so the walk visits every row once,
 * spread over the whole list and not one run. When no stride in 2 .. count - 2 is coprime (count 6, say) it is 1: the list in order. */
unsigned sbs_stride(unsigned count, int shuffle);

/* An album as a list of one record of lib_nd, for album_open_src; and the scope that opens a genre's albums with
 * albums_open_src. The caller destroys the deque. */
void *sbs_album_row(const sba_album_t *a);
void *sbs_genre_scope(const char *name);
/* The queue record of a track, local file or stream, to the end of q and its id to the queue map: 1, or 0 for a DSD
 * file that is not downloaded, a full map or no memory. */
int sbs_push_track(void *q, const sba_track_t *t);
/* The server's id of a queue record, "" for another source's. The path names a song that is not downloaded; only a
 * downloaded file needs the queue map. */
const char *sbs_queue_id(void *rec);
/* Track Radio: the songs similar to the track `id` as a songs page of lib_nd. The scope row of that page is told by
 * sbs_is_radio_scope. */
void sbs_open_radio(const char *id, const char *title);
int sbs_is_radio_scope(void *scope);
void sbs_open_artist_radio(const char *id, const char *name); /* the same from an artist */
/* The scope of an artist's top songs for lib_nd's LS_SONGS, as a list of one record; the caller destroys it. */
void *sbs_artist_top_scope(const char *id, const char *name);
void sbs_rec_cover_id(void *rec, char *out, unsigned cap); /* an album or artist row's coverArt id */

/* A Folders level by key (patch/sbapi.h SBA_FOLDER_*; NULL or "" = the root) as records, the list(LS_FOLDERS) rows: directories (type 4, REC_TITLE the name, REC_ALBUM the root index letter, cover in the row's data) and songs (type 8, as every track list);
 * the caller destroys the deque; NULL when the level is not cached or empty. Asks the server for a refresh once a run. sbs_folder_state: LS_ST_* of the level (LOADING, FAILED, OFFLINE, READY). */
void *sbs_folder_list(const char *key);
int sbs_folder_state(const char *key);
