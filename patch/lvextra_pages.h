/* LVGL extra card pages (Battery History, Playlist Cover, Lock Wallpaper, Software Update, Text Reader,
 * Radio Station Info, Song Info, Cover/Unsupported Files List):
 * stock-side controllers on lvc_view (patch/lvextra_pages.c, patch/lvgl/lvcard_extra.c). */
#pragma once

int lvbh_open(void);
int lvplcover_open(int id, const char *name, const unsigned *key, int nk);
int lvlockwp_open(void);
int lvupdate_open(void);
/* Each UTF-8 chunk points into *buf. The caller frees that single allocation. */
int lvtext_split(const char *src, int mono, int tail, char **buf, const char **chunk, int limit);
int lvtext_split_para(const char *src, int mono, int tail, char **buf, const char **chunk, unsigned char *cont,
                      int limit);
int lvtext_open(const char *title, const char *head, const char *text, int mono);
int lvradioinfo_open(void);
int lvsonginfo_open(void *rec);
int lvcovlist_open(int kind, const unsigned short *idx, unsigned n);

/* LVGL-side custom card registration (patch/lvgl/lvcard_extra.c). */
void lvc_extra_init(void);
