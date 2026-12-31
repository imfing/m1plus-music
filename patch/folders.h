/* The Folders page's calls for the Home pins of folders (patch/pins.c kind f, patch/folders.c, docs/modules/pins.md "Folder pins").
 * A pinned folder is its full path (under PIN_PATH bytes, no trailing slash). The calls take the path alone: the Folders page need not be open.
 */
#pragma once
#include "covercache.h"
#include "rowmenu.h"

enum { T_LIST = 1, T_SD = 2, T_OTG = 3, T_DIR = 4, T_FILE = 8 }; /* a record's type (+0x34) */

/* The stock list as a page shows it (patch/folders.c), for patch/lvfolders.c. */
typedef struct {
    void *list; /* the stock list the index is of (*pdeq_showlist when valid) */
    void *first; /* its first record: with the size, tells a list another query replaced */
    unsigned count; /* its records */
    int *vis; /* the records shown, in order: the stock list without the dot names */
    unsigned nvis;
    int nfile; /* audio files among them */
    int first_file; /* the record of the first one in the order shown, -1 for none */
    int sort, rev; /* the saved order (FOLDERS_SORT_FILE): 0 Name, 1 Date Modified, 2 Type; rev = Z-A / Oldest First */
    int eff, eff_rev; /* the order this level is shown in: the saved one, or Name when it cannot show that */
    int *mt; /* the modification times by record while Date Modified shows (count ints), else NULL */
} fo_level_t;

int fol_index(fo_level_t *l); /* of *pdeq_showlist, in the saved order; 0 without memory (then it is empty) */
void fol_free(fo_level_t *l);
int fol_valid(const fo_level_t *l); /* the list is still the one indexed */
int fol_root(void), fol_m3u(void); /* the stock level: the storages; a playlist file's tracks */
const char *fol_title(void);
void fol_sort_load(fo_level_t *l);
int fol_sort_pick(fo_level_t *l, int sort); /* the card's row: saved, 1 when the level is to be indexed again */
unsigned fol_offers(const fo_level_t *l); /* the "..." card's rows: a mask of VS_WITH_* and sort bits */
int fol_level_path(const fo_level_t *l, char *out, unsigned size); /* 1: the level's folder can be pinned */
void fol_pin_toggle(const char *path);
const char *fol_glyph(const fo_level_t *l, int rec); /* the row's image */
int fol_playing(const fo_level_t *l, int rec);
int fol_play(const fo_level_t *l, int rec, int how, void (*open)(void *queue, int idx, int cls)); /* 0: started */
int fol_random(const fo_level_t *l); /* an audio file's record, -1 none */
int fol_enter(const fo_level_t *l, int rec, int off); /* 1 entered, -1 to be read again, 0 */
int fol_walk(const fo_level_t *l, const char *path, int (*enter)(int rec));
void *fol_listed_files(const char *url, unsigned *n);
#define FOL_DIR_ROWS 8
int fol_dir_rows(const char *url, int no_next, rowmenu_row_t *rows);
int fol_delete(const fo_level_t *l, const unsigned char *bits, unsigned nsel); /* 1: the mode ends, read again */
/* Batch-fills keys[0..l->count-1] with each row's album cover key from one songtable prefix scan. 1 on success, 0 to
 * fall back to per-row fo_album_of (e.g. M3U playlist tracks or path over FO_SQL_PATH). */
int fol_dir_covers(const fo_level_t *l, cc_cmap_t *cmap, unsigned *keys);

/* Opens the Folders page at `path` (the folder's own listing): the stock state walked from the root by the stock enter. Back at that level leaves to Home. 0 once the page opened (a level the walk could not enter says why
 * and the page stays on the deepest one reached); -1 with no window when the folder is not there (gone, or the card is out): the caller says "Not found" and the pin stays. */
int folders_open_pin(const char *path);
/* The direct audio files of the folder at `path` (no sub folders, no dot names) in the listing order, as a NEW deque of stSongInfo the caller destroys (deque_destroy); *n is their count. NULL when there is none (or the folder is not there, or no memory). With the Folders page open its level is read again afterwards; closed, nothing of the stock folder state is touched. */
void *folders_pin_files(const char *path, unsigned *n);
/* Plays the folder's direct audio files in order (shuffle 0) or shuffled (1) as the Folders page's Play / Shuffle pills do, on the page opened at the folder (folders_open_pin; it stays under Now Playing). 0 when it was handled
 * (started, or said why: "No music in this folder", or the walk's toast); -1 when the folder is not there (the caller says "Can't play"). */
int folders_play_pin(const char *path, int shuffle);
