/* Sort tags: the names artists and albums are ordered by when a file's tags say so (docs/modules/sorttags.md).
 *
 * Copyright (c) 2026 Xin. MIT licence (see LICENSE).
 */
#pragma once
#include "covercache.h"

/* On the card: a 16 byte header {magic, entries, pool bytes, FNV-1a of what follows}, the entries sorted by hash, the pool of sort names. Holds only names whose sort name differs. */
#define ST_FILE CARD_DIR "/sort-names"

/* Settings > Library > Use Sort Tags (off by default) */
int st_setting(void);
int st_toggle(void); /* flip it, saved atomically; the new state, or -1 when it could not be saved */

/* The pages (UI thread). st_begin before a list is ordered: the table is read when the switch is on and the card's file is not the one in memory, and dropped when the switch is off.
 * st_person (artists and album artists) and st_album: the sort name, or the name itself. The answer lives until the next st_begin.
 * artists_order and cc_album_order_* call st_begin; a page asks for a letter only for a list they ordered. */
void st_begin(void);
const char *st_person(const char *name);
const char *st_album(const char *name);

/* The scan (its worker thread, payload hook 58) */
void st_scan_commit(
    int full); /* the scan reached its commit: full, the table becomes what was read; else (Choose Folders) that is merged into it */
void st_scan_drop(void); /* the scan is over: what a scan without a commit read is dropped */
