/* The Artists page (patch/artists.c; docs/modules/artists.md). */
#pragma once
#include "azlist.h"
#include "libsrc.h"

int artists_open(int home); /* 0 Artists, HOME_GENRE, HOME_COMPOSER; 0 once up, -1 if it could not open */
/* The artist `name` as the Artists page lists it (the first name of the field with the artist split on, else the row of the stock Artists / Album Artists list, ASCII case aside; the Unknown Artist row never) as a deque of one
 * stSongInfo the caller destroys; NULL when there is none. Loads the stock list: never from a paint or a tick. */
void *artists_find(const char *name);
int artists_open_src(
    const lib_src_t *src); /* the Artists page fed by src->list(LS_ARTISTS); NULL or &lib_stock = artists_open(0) */
int artists_open_src_in(const lib_src_t *src, void *scope, const char *title);

/* What its LVGL form (patch/lvartists.c) shares with it; cls: CLASS_ARTISTS, CLASS_GENRES or CLASS_COMPOSERS. */
void *artists_rows(unsigned cls, int *split); /* the library's rows, the caller's deque; split: one row per name */
unsigned *artists_order(void *rows, unsigned count, unsigned cls, int rev,
                        int tags); /* NULL: as they are; tags: the library's artists, by their sort tags (sorttags.h) */
void artists_sections(az_t *al, void *rows, const unsigned *order, unsigned count, int rev,
                      int tags); /* al->count set */
int artists_changed(unsigned cls, int split, void *rows, unsigned count); /* asked again, the list is another one */
void artists_tap(void *rows, unsigned row, unsigned cls);
const char *artists_sort_file(unsigned cls);
int artists_set_type(int type); /* 1 Album Artists, 0 Artists, as the stock switch; 0: it is that already */
int artists_pinnable(void *rec);
void artists_pin_toggle(void *rec);
