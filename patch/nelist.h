/* NetEase Cloud Music list cache (patch/nelist.c; docs/modules/netease.md "Lists cache"): bounded atomic text files under CARD_DIR/ne-lists
 * keyed by the page key's FNV-1a, one owner uid file, and least-recently-used trimming by mtime. */
#pragma once
#include "covercache.h"
#include "neparse.h"

#define NE_LIST_DIR CARD_DIR "/ne-lists"
#define NE_LIST_FILE_MAX (1u << 20)
#define NE_LIST_MAX_ENTRIES 256
#define NE_LIST_MAX_TOTAL (16u << 20)
#define NE_LIST_KEY_MAX 128

typedef struct {
    ne_rows_t rows;
    int more, offset, truncated, first_n, first_more;
    unsigned saved; /* wall-clock save time (or 0 to stamp now) */
} ne_list_cache_t;

/* Load key's list cache into out (zeroed on a miss); 1 valid cache (even with no rows), 0 miss/corrupt/invalid. Corrupt/unreadable-over-cap files are removed. */
int ne_list_load(const char *key, ne_list_cache_t *out);
/* Save in atomically as NE_LIST_DIR/<fnv1a(key):08x>.lst and trim the cache; 0 success, -1 invalid/no card/over cap/write failure. */
int ne_list_save(const char *key, const ne_list_cache_t *in);
/* Release out's rows and zero the struct. */
void ne_list_free(ne_list_cache_t *c);
/* Read the persisted owner uid into uid (cap bytes); 1 valid nonempty uid, 0 absent/invalid/no card. */
int ne_list_owner_get(char *uid, unsigned cap);
/* Persist uid atomically; a different existing owner clears the cache first; same uid is not rewritten; 0 success, -1 invalid/no card/write failure. */
int ne_list_owner_set(const char *uid);
/* Remove key's list file when the card is mounted; no-op otherwise. */
void ne_list_remove(const char *key);
/* Remove every file in NE_LIST_DIR when the card is mounted; no-op otherwise. */
void ne_list_clear(void);
