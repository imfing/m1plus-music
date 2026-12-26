/* Home drawn by LVGL (patch/lvhome.c, docs/modules/lvgl.md "Home"): what the modules of the page drawn by widgets give it.
 * They stay the page's data: each fills its part of the model, does what a tap asks, and says lvhome_changed. */
#pragma once
#include "lvpage.h"
#include "rowmenu.h"

int lvhome_open(int as_home); /* opens LVGL Home directly; -1 on failure (caller falls back to Shanling Home) */
int lvhome_on(void);
void lvhome_changed(void);
int lvhome_album(unsigned cls,
                 void *row); /* lvalbum_open's: 1 opened over Home, -2 the list is replaced, 0 not Home's */
int lvhome_play(void *queue, int idx, int cls); /* pod_start_player's: 1 the page that plays has taken it */

/* patch/menu.c: the rows, and which section is first */
void menu_home(lve_model *m);
void menu_home_tap(int row);
/* the Extras page's items by group (patch/lvextras.c); group, start: each group's number and first item */
int menu_extras_items(unsigned char id[POD_MENU_ITEMS], unsigned start[POD_EXTRAS_GROUPS],
                      unsigned char group[POD_EXTRAS_GROUPS], int *groups);
/* patch/m1plus.c: a row of the menu page (an item's id, POD_MENU_ITEMS: Extras) */
const char *pod_menu_word(unsigned id, const char **icon);
void pod_menu_tap(unsigned id);
/* patch/pins.c */
void pins_home(lve_model *m);
const unsigned *pins_home_pic(int i);
int pins_home_kind(int i); /* its type's letter in the file */
void pins_home_open(int i);
int pins_home_rows(int i, rowmenu_row_t out[RM_ROWS + RM_HAIRS]); /* the long press's sheet */
void pins_home_act(int i, int act);
void pins_home_move(int from, int to);
void pins_home_warm(unsigned budget_ms);
/* patch/recent.c */
void recent_home(lve_model *m);
const unsigned *recent_home_pic(int i);
void recent_home_open(int i);
int recent_home_rows(int i, rowmenu_row_t out[RM_ROWS + RM_HAIRS]);
void recent_home_act(int i, int act);
void recent_home_warm(unsigned budget_ms);
/* patch/dailymix.c */
void dailymix_home(lve_model *m);
void dailymix_home_tap(int play);
/* patch/minibar.c */
void minibar_home(lve_model *m);
const unsigned *minibar_home_pic(void);
int minibar_home_radio(void);
void minibar_home_card(void), minibar_home_play(void), minibar_home_skip(int back);
/* patch/homecover.c */
void homecover_home(lve_model *m);
void homecover_home_stop(void);
/* patch/lspage.c: the Home Listening Stats card */
void lshome_home(lve_model *m);
/* An album or Now Playing is over Home (1), as another window would be, or not any more. */
void pins_home_over(int on), recent_home_over(int on), dailymix_home_over(int on), homecover_home_over(int on);

const unsigned *lvh_pixels(void *bitmap); /* a bitmap's words, NULL without one */
int lvh_busy(void); /* LVGL is actively handling touch, scroll, slide or fade */
