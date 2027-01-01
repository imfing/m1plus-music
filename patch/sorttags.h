/* Sort tags: the names artists, albums and songs are ordered by when a file's tags say so (docs/modules/sorttags.md).
 */
#pragma once
#include "covercache.h"

/* On the card: a 16 byte header {magic, entries, pool bytes, FNV-1a of what follows}, the entries sorted by hash, the pool of sort names. Holds only names whose sort name differs. */
#define ST_FILE CARD_DIR "/sort-names"

/* Settings > Library > Use Sort Tags (off by default) */
int st_setting(void);
int st_toggle(void); /* flip it, saved atomically; the new state, or -1 when it could not be saved */
/* Current Sort Tags signature: all zeroes when off, unmounted or no valid table, else the 16-byte header. */
void st_sig(unsigned sig[4]);

/* The pages (UI thread). st_begin before a list is ordered: the table is read when the switch is on and the card's file is not the one in memory, and dropped when the switch is off.
 * Returns 1 when ready (off, absent, already loaded, or read cleanly), 0 when a valid table could not be read (no memory).
 * st_person (artists and album artists), st_album and st_title: the sort name, or the name itself. The answer lives until the next st_begin.
 * artists_order, cc_album_order_* and songs_sort* call st_begin; a page asks for a letter only for a list they ordered. */
int st_begin(void);
const char *st_person(const char *name);
const char *st_album(const char *name);
const char *st_title(const char *name);

/* libtag_c's property calls: one key per tag in every format, NULL-ended lists. */
typedef struct {
    char **(*keys)(const void *);
    char **(*get)(const void *, const char *);
    void (*free)(char **);
} st_prop_t;

/* Stock's tag reader on path (info: a zeroed TAGINFO_SIZE record), with seen called while the file is still open. UI thread.
 * p is NULL when the library is not the pinned one. */
void st_look(const char *path, void *info, void (*seen)(void *file, const st_prop_t *p, void *arg), void *arg);

/* The scan (its worker thread, payload hook 58) */
void st_scan_commit(
    int full); /* the scan reached its commit: full, the table becomes what was read; else (Choose Folders) that is merged into it */
void st_scan_drop(void); /* the scan is over: what a scan without a commit read is dropped */
