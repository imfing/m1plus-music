/* The favourite songs as a set (patch/favset.c, docs/modules/favset.md): which songs are in stock's myfav table, for the small star after a favourite's title in the list rows.
 *
 * A song is in the set when stock's own check (checkFavExist) would find it: the file name, the path and the CUE start and end times. The set is read with one query
 * (the music favourites only: the Library filter drops the Podcasts and Audiobooks rows) and kept as hashes. Nothing here runs SQL per row or per paint.
 */
#pragma once
#include "grid.h"

/* 1 when (name, path, cue_start, cue_end) is a favourite: the fields of a stock song record (REC_NAME, REC_PATH, REC_CUE_START, REC_CUE_END). Reads the set first when it is dirty; 0 when
 * the query failed, there is no memory, or the set was full when the song's row came (FS_MAX). */
int fs_has(const char *name, const char *path, int cue_start, int cue_end);
/* The same for a stock song record. */
int fs_has_rec(void *rec);
/* A favourite was added or removed: marks the set stale and advances fs_epoch(). */
void fs_dirty(void);
/* Check whether the database changed since the last read; marks stale only when it moved (or could not be stat'd). */
void fs_check(void);
/* Monotonic counter bumped by every fs_dirty(), for pages that need to notice in-process favourite edits. */
unsigned fs_epoch(void);
