/* The Podcasts episode page's layout (docs/modules/podcasts.md "Pages and controls"): content y from the list's top (window row 50). tools/pod_show.py `detail_layout`
 * reads these numbers; patch/lvgl/lvlist.c has the ones it draws with.
 *
 * Copyright (c) 2026 Xin. MIT licence (see LICENSE).
 */
#pragma once

#define PD_X 16 /* the texts' left edge and width */
#define PD_W 288
#define PD_TOP 12 /* the content's top to the date line (no cover above it) */
#define PD_DATE_H 22
#define PD_GAP_DATE 4
#define PD_TITLE_PITCH 26
#define PD_TITLE_LINES 5
#define PD_GAP_TITLE 10 /* the title's last line to the show row */
#define PD_SHOW_H 40 /* the show row: a rounded cover, the show's name, a chevron */
#define PD_COVER 32 /* the show row's cover, at x PD_X, centred in the row */
#define PD_COVER_R 5
#define PD_SHOW_TEXT_X 58 /* the show's name: x and width (it ends at x 278, 10 px before the shared chevron) */
#define PD_SHOW_TEXT_W 220
#define PD_SHOW_TEXT_H 22 /* the name's line, centred in the row */
#define PD_CHEV_X 288 /* the shared chevron's left edge (LIST_CHEV_X) */
#define PD_GAP_SHOW 14 /* the show row to the pill row (or to the description when there is no pill) */
#define PD_PILL_ROW 30
#define PD_GAP_PILL 18
#define PD_PITCH 22 /* the description's lines */
#define PD_PGAP 10 /* extra air between paragraphs */
#define PD_BOTTOM 28
#define PD_LINES 320 /* lines kept of the description (a 4 KB text needs about 100 of them) */
