/* Text answers of the Subsonic server turned into what the cache keeps (patch/sblyr.c). Pure: no network, no files; json is a response of n bytes, out holds cap bytes and is
 * NUL terminated. The converters return the bytes written (0 = the server has none) or -1 for a body that is not a Subsonic "ok" response. */
#pragma once

#include "sbnet.h"

int sblyr_song(const char *json, unsigned n, char *out,
               unsigned cap); /* getLyricsBySongId: LRC, with word times when sent */
int sblyr_plain(const char *json, unsigned n, char *out, unsigned cap); /* getLyrics: its text as it is */
int sblyr_bio(const char *json, unsigned n, char *out, unsigned cap); /* getArtistInfo2: the biography without markup */
int sblyr_refused(const char *json, unsigned n); /* 1 for a complete "failed" response other than a refused login */
unsigned sblyr_cut(char *text, unsigned len); /* cut to at most len bytes at a UTF-8 boundary: the new length */

/* The requests (patch/sbapi.c), for any worker with a sink of its own: getLyricsBySongId, then getLyrics by name for a
 * server without it. An SBA_* code; out holds SBA_LYRICS_CAP bytes, *n 0: the server has none. */
int sba_lyrics_get(sbn_server_t srv, sbn_sink_t *sink, const char *id, const char *artist, const char *title, char *out,
                   int *n);
