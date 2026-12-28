/* LVGL Settings / Grouped Cards controller (patch/lvset.c, patch/lvgl/lvcard.c).
 *
 * Copyright (c) 2026 Xin. MIT licence (see LICENSE). */
#pragma once

int lvset_handles(int page_index); /* 1 if lvset renders POD_PAGES[page_index] */
int lvset_open(int page_index); /* 0 once open (pushed onto active lvset stack or new LVGL window), -1 fallback */
int lvset_open_rooted(int page_index); /* opens in a fresh LVGL window (Control Center / Status Bar Volume) */
void lvset_refresh(int page_index); /* re-read values when page_index is currently shown */
void lvset_refresh_volume(void); /* re-read Volume page when it is currently shown */
int lvset_brightness(int value, int save); /* shared with Control Center, returns the applied value */
int lvset_active_page(void); /* currently displayed POD_*_PAGE index, or -1 */

/* Clean Settings backend helpers exposed by patch/m1plus.c so lvset shares 100% of Settings logic. */
int pod_switch_get(int action); /* -1 if not a switch, else 0/1 */
int pod_switch_toggle(int action); /* toggles and returns new state, or -1 */
int pod_value_str(int action, int arg, char *buf, unsigned size); /* 1 if action has a right-side value */
void pod_info_str(int action, int arg, char *buf, unsigned size);
int pod_pick_is(int action); /* 1 if picker check row */
int pod_pick_checked(int action, int arg);
int pod_pick_choose(int action, int arg); /* >= 0 on success */
void pod_row_exec(int page_index, int row_index);
void pod_stock_front_clear(void);
const char *pod_rgb_note_text(void);
int pod_kb_only_on(int action);
