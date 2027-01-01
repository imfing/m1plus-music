/* The albums of a list as the Albums page shows them (patch/lvalbums.c, docs/modules/albums.md): list or grid, the order,
 * the letters and years. The Songs page's albums view (patch/lvsongs.c) has the same. */
#pragma once
#include "azlist.h"
#include "covercache.h"
#include "lvlists.h"

typedef struct {
    int list, cols; /* a list, or a grid of 2, 3 or 4 a row */
    int sort, rev; /* CC_SORT_*, the other direction */
    unsigned *order, *ykey; /* the shown order as rows of the list (NULL: as they are); the Year order's years */
    az_t az; /* the sections; az_prefs once before */
    int decades; /* the sections are decades (the grid), not years */
    char columns[48];
} lva_t;

/* src: a server's rows; plain: no sections (one artist's). m->count is the albums'. */
void lva_order(lva_t *v, void *albums, int src, int plain); /* by v's sort and rev */
void lva_sections(lva_t *v, lvl_model *m, void *albums, int src, int plain); /* the model's headings and rail */
int lva_shape(const lva_t *v, lvl_model *m, lvs_t *t, int fade); /* the model's shape and the tiles; 0 without memory */
void lva_heading(const lva_t *v, int s, char out[LVL_HDR_MAX]);
void lva_rail_text(const lva_t *v, const lvl_model *m, int i, char out[8]);
void lva_swipe(lvl_swipe *out); /* a list row's: Play Next and Add to Playlist */
void lva_free(lva_t *v);

/* The card's rows: Grid and List, then the orders of the mask `sorts`. Their ids: id + CC_SORT_*, LVA_GRID or LVA_LIST. */
enum { LVA_GRID = CC_SORT_MODES, LVA_LIST, LVA_CHOICES };
#define LVA_SORTS ((1u << CC_SORT_MODES) - 1)
int lva_choices(lva_t *v, lvl_choice *c, int id, unsigned sorts, int hair); /* how many, at most LVA_CHOICES */
int lva_view(lva_t *v, int list); /* Grid or List was taken; the ticked Grid is the next size. 1 when it changed */
