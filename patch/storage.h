/* What is on the card (patch/storage.c, docs/modules/storage.md): how much each kind of content takes and the size of every
 * folder, from a walk of the card on a thread of its own. UI thread only. */
#pragma once

#define STORAGE_ROOT "/mnt/mmc"
#define STORAGE_PATH 1024 /* the longest path followed */

enum { STO_MUSIC, STO_PODCASTS, STO_BOOKS, STO_SUBSONIC, STO_OTHER, STO_KINDS };

typedef struct {
    unsigned total_kb, free_kb; /* now */
    int known; /* kb[] is there (of the last walk; other is what the rest of the used space comes to) */
    int failed; /* the card could not be read since: kb[] may be old. Until a walk succeeds. */
    unsigned kb[STO_KINDS];
} storage_sum;

/* A page that shows sizes opens and closes: the last walk's result is read, and the card walked again when it no longer
 * fits. The walk ends with the last page, so nothing holds the card open behind the user's back. */
void storage_open(void);
void storage_close(void);
int storage_poll(
    void); /* once a tick of such a page: 1 when the result changed, the walk was given up, or the card came or went */
int storage_busy(void); /* the card is being walked, or about to be */
unsigned storage_seen(void); /* the files counted so far */
void storage_rescan(
    unsigned card); /* the page changes that card (storage_card): its kept result goes. Another one's stays. */
void storage_retry(void); /* after a failed walk */
void storage_halt(void); /* standby unmounts the card: the walk lets go of it (it starts again with the page) */

/* The card that is in, a new number each time one is mounted; 0: none; STORAGE_UNSURE: one that cannot be told from another.
 * Any thread. What was read or asked with one number is not done with another: a second card can have the same paths. */
enum { STORAGE_UNSURE = 1 };
unsigned storage_card(void);
int storage_same(unsigned card); /* 1: that card is in for certain. Asked before anything is written or deleted. */

int storage_sum_get(storage_sum *s); /* 0: no card */
int storage_dir(const char *path, unsigned *kb, unsigned *items); /* the folder's as last walked; 0: not known */

int storage_hidden(const char *name);
int storage_audio(const char *name); /* a sound file by its extension */
int storage_ext(const char *name, const char *list); /* name ends in one of "a b c" (lower case), whatever its case */
/* statx of path: *dir, *kb (rounded up), *mtime (seconds). 0 when it is not there. on_card: the room it takes, not its length. */
int storage_stat(const char *path, int *dir, unsigned *kb, int *mtime, int on_card);
void storage_size(char *out, unsigned size, unsigned kb); /* "2 KB", "28.4 MB", "340 MB", "31.9 GB" */
