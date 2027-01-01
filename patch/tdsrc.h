/* TIDAL as a lib_src_t (patch/tdsrc.c; docs/modules/tidal.md).
 */
#pragma once
#include "libsrc.h"
#include "tdapi.h"

extern const lib_src_t lib_td;

const char *tds_cover_url(char *out, unsigned key);
void *
tds_album_row(const td_album_t *a); /* a list of that album alone (caller destroys the deque), NULL without memory */
void *tds_tracks_list(const td_track_t *v, int n); /* as LS_SONGS lists them (caller destroys the deque) */
void *tds_playlist_row(const td_album_t *a); /* a playlist held as one (lvtd_shelf) */
void tds_album_cover(void *rec, char *out, unsigned cap); /* its image id, "" none */
int tds_album_has_artist(void *rec);
void *tds_album_artist(void *rec);
int tds_track_has_album(void *rec);
int tds_track_has_artist(void *rec);
void *tds_track_album(void *rec);
void *tds_track_artist(void *rec);
int tds_album_hires(void *rec);
int tds_track_hires(void *rec);
void tds_open_radio(int artist, const char *id, const char *title); /* open Track (0) or Artist (1) radio playlist */
void tds_open_mix(const char *id, const char *title, const char *sub, const char *cover);
void tds_open_similar_artists(const char *id, const char *name);
int tds_is_own_playlist(void *scope);
int tds_is_mix_scope(void *scope);
int tds_is_radio_scope(void *scope);
int tds_is_dl_album(void *scope);
int tds_track_place(void *rec); /* where the row stood in its source's own order (a sort moves it); -1: not a track's */
void *tds_dl_albums(void); /* deque of downloaded albums (meta 'D'), newest first; NULL when none */
void *tds_artist_row(const char *id, const char *name, const char *picture);
int tds_playing(const char *id);
void *tds_queue_list(void *list); /* ls_queue_list */
void *tds_queue_rows(
    const td_track_t *v,
    int n); /* n records for the play queue, noted with tda_queue_add (caller destroys the deque); NULL without memory */
int tds_track(void *rec, td_track_t *out); /* a list's row or a queue record; 0: not a TIDAL track */
void tds_note_recent(int kind, void *rec);
void tds_recent_next(int kind, void *rec); /* one-shot Recent Activity target for the next td_play */

/* Make a synthetic explore scope record (caller destroys deque) so albums/songs/playlists pages can open Explore feeds. */
void *tds_explore_scope(int ex_kind, const char *genre_path, const char *title);
/* The same of an artist: its releases of one TD_AG_* (an album list's) and its top tracks (a song list's). */
void *tds_artist_releases(const char *id, const char *name, int group, const char *title);
void *tds_artist_tracks(const char *id, const char *name);
int tds_is_releases(void *scope);
/* A page opens on a scope: a failure that may pass, or an answer that is old, is asked for again (tda_reopen). */
void tds_on_open(int which, void *scope);
int tds_is_cut(int which, void *scope); /* tda_cut of a scope */
/* A playlist's own cover as the one key of a mosaic (sbs_mosaic_keys): 1, or 0 without; miss: still on its way. */
int tds_playlist_key(void *rec, unsigned *key, int *miss);
