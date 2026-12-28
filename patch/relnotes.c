/* M1+ Music text-viewer entries (Release Notes, Custom Wallpaper, Card Script Log/Source).
 *
 * Copyright (c) 2026 Xin. MIT licence (see LICENSE).
 *
 * UI lives in patch/lvextra_pages.c (lvtext_open).
 */
#include "offsets.inc"
#include "stock.h"
#include "common.h"
#include "i18n.h"
#include "lvextra_pages.h"

#define CR_LOG_MAX 16384 /* bytes of the card script's log shown */

int cardrun_log(char *out, unsigned cap);
int cardrun_src(char *out, unsigned cap);

int lockinfo_open(void) {
    char text[3 * 240 + 4];
    snprintf(text, sizeof text, "%s\n\n%s\n\n%s",
             TR("Copy pictures to a folder named lockscreenimage at the top level of the card."),
             TR("JPG or PNG, exactly 320 x 480 pixels, under 1 MB each."),
             TR("Up to 5 pictures. Choose one in Wallpaper."));
    return lvtext_open(TR("Custom Wallpaper"), TR("Add Your Own Pictures"), text, 0);
}

int cardlog_open(void) {
    char *text = calloc(CR_LOG_MAX + 1, 1);
    int r;
    if (!text) return -1;
    if (cardrun_log(text, CR_LOG_MAX + 1) <= 0) snprintf(text, CR_LOG_MAX + 1, "%s", TR("No log yet"));
    r = lvtext_open(TR("Card Script Log"), "", text, 3);
    free(text);
    return r;
}

int cardsrc_open(void) {
    char *text = calloc(CR_LOG_MAX + 1, 1);
    int r;
    if (!text) return -1;
    if (cardrun_src(text, CR_LOG_MAX + 1) <= 0)
        snprintf(text, CR_LOG_MAX + 1, "%s", TR("No m1plus-run.sh on the card"));
    r = lvtext_open("m1plus-run.sh", "", text, 1);
    free(text);
    return r;
}
