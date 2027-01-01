/* A folder of cached audio files on the card: what is in it, its size limit and what eviction leaves (patch/acache.c).
 * One instance per source, in .scratch or calloc (zeroed is valid). A file is <stem>.<ext>.
 */
#pragma once

#define AC_STEM 72 /* bytes of a file's name without its extension, NUL included */
#define AC_SIZES 6

typedef struct {
    char keep[2][AC_STEM]; /* first: see ac_keep */
    unsigned keep_mutex[8] __attribute__((aligned(8)));
    unsigned prune_mutex[8] __attribute__((aligned(8)));
    const char *dir, *size_file; /* set once before use; the folder is the owner's to make */
    void (*changed)(void); /* after files went or came: not for ac_add and ac_del, whose caller knows */
    volatile int lock; /* of the set: short, never held over card I/O */
    int ready;
    unsigned *set;
    int n, cap;
    volatile int size, pruning,
        prune_seq; /* size: ac_size_get's, plus 1, 0: not read yet; prune_seq: a size was chosen */
    unsigned card[3]; /* m1_card_id of the card the set was read from */
    unsigned looked; /* when the card was asked who it is */
} acache_t;

/* 1: a finished song's file name (an audio extension in any case); .part, .tmp, .etag, .lrc and dot files are not */
int ac_song(const char *name);
void ac_scan(acache_t *c); /* reads the folder once a card (again after an I/O error); cheap enough for every row */
int ac_has(acache_t *c, const char *stem); /* in memory only, for painting */
void ac_add(acache_t *c, const char *stem);
void ac_del(acache_t *c, const char *stem);
void ac_forget(acache_t *c); /* the set is empty and read again */
int ac_stats(acache_t *c, unsigned *kb, int *count); /* 0: the card does not tell */
int ac_clear(acache_t *c); /* every file of the folder goes; 0: files may be left, which still count */
/* The playing song (0) and the one handed to the player ahead (1): eviction leaves files named <stem>_... or <stem>....
 * "": none. Setting 0 clears 1. Call it before the song's file is looked for. */
void ac_keep(acache_t *c, int ahead, const char *stem);
/* Move cached file `src` (basename `name`) to `dst` unless kept by the player. 1 moved, 0 kept or rename failed. */
int ac_take(acache_t *c, const char *name, const char *src, const char *dst);
void ac_prune(acache_t *c); /* oldest files go past the size */
int ac_mb(int i); /* 512 << i; out of range: the default (1 GB) */
int ac_size_get(acache_t *c);
int ac_size_set(acache_t *c, int i); /* -1 not saved; a smaller size is applied at once on a thread */
int ac_pruning(acache_t *c);
/* For a settings page: "1 GB", and "12 MB · 3 tracks". */
#define AC_SIZE_TEXT 16
const char *ac_size_text(int i, char out[AC_SIZE_TEXT]);
void ac_use_text(char *out, unsigned cap, unsigned kb, int count);
