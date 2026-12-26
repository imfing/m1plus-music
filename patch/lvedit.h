/* LVGL Edit / Reorder pages and Update Library Folder Picker (patch/lvedit.c):
 *   - lvedit_mainmenu_open: Settings > Home Screen > Main Menu
 *   - lvedit_extras_open:   Settings > Home Screen > Extras
 *   - lvedit_sections_open: Settings > Home Screen > Sections
 *   - lvedit_pulldown_open: Settings > Appearance > Control Center
 *   - lvlupick_open:        Update Library > Choose Folders
 *
 * Copyright (c) 2026 Xin. MIT licence (see LICENSE). */
#pragma once

int lvedit_mainmenu_open(void);
int lvedit_extras_open(void);
int lvedit_sections_open(void);
int lvedit_pulldown_open(void);
int lvlupick_open(void);
void lvlupick_scan_done(void); /* free scan deque once scanSpecFolder finishes (patch/libupdate.c lu_scan_finish) */
