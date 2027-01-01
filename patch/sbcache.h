/* A Subsonic song in the play queue and its audio cache on the card (docs/modules/subsonic.md "Playback and the queue").
 * UI thread, but for sbc_xfer and where noted.
 *
 * A record of a song that is not downloaded has ndq://<account>/<track id> for its path: no address with the login token stands in
 * the queue, and the song plays from whatever is there when it starts (a download, the cache, the server). A page's row has
 * nd://<id> (patch/libsrc.h): that it is a row of the queue is told by the path.
 */
#pragma once

#include "acache.h"

int sbc_is_path(const char *path);
const char *sbc_path_id(const char *path); /* the track id of an ndq:// path; "" for any other and for one of another
                                            * account (sba_account), which then has no file, address or lyrics */
int sbc_make_path(char *out, unsigned cap, const char *id); /* SBC_PATH bytes do; 0: it does not fit */
#define SBC_PATH (SBA_ID + 16)

/* Around stock's start of the playing record (patch/radio.c rd_start_player): its result. */
int sbc_start_player(int (*stock)(void));
void sbc_left(void); /* another source's song starts */
int sbc_active(void); /* a ndq:// path was made in this run */
/* As td_joinable, td_local_path and td_went_on (patch/tdapi.h), for patch/xfadeset.c. */
int sbc_joinable(void *rec, int playing);
int sbc_local_path(void *rec, char *out, unsigned cap);
void sbc_went_on(void);

void sbc_tick(void); /* about once a second while a Subsonic song plays: fetches the next song, then this one */
int sbc_xfer(void *sink); /* any thread: 1 when this transfer is the prefetch's and is not wanted any more */

/* A ndq:// record's file on the card. 1: out is a file that is there; 0: there is none, out is "". */
int sbc_file(void *rec, char *out, unsigned cap);
int sbc_has(const char *id); /* in memory: the song is in the cache */
acache_t *sbc_cache(void); /* for its size and its use (patch/acache.h); cleared only by sbc_clear */
int sbc_clear(void); /* every cached song goes, and the fetch that runs; 0: files may be left */
unsigned sbc_gen(void); /* moves when songs came or went */
