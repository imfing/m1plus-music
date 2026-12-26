/* LVGL Control Center stock-side entry points and pulldown bridges (patch/lvcc.c, patch/pulldown.c).
 *
 * Copyright (c) 2026 Xin. MIT licence (see LICENSE). */
#pragma once

int lvcc_open(void); /* 0 once open (or already open), -1 to fall back to stock dropdown_dialog */
int lvcc_is_open(void); /* 1 while LVGL Control Center is currently open */

/* Pulldown helpers exposed by patch/pulldown.c for patch/lvcc.c. */
unsigned pd_load_order(unsigned char *ord);
int pd_is_blocked(void);
void pd_exec_action(unsigned id);
void pd_toggle_net(unsigned id);
int pd_open_settings(const char *name);
int pd_labels_setting(void);
