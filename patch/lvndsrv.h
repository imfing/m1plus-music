/* LVGL Subsonic Server & Sign-In suite (patch/lvndsrv.c, patch/lvgl/lvcard.c).
 *
 * Copyright (c) 2026 Xin. MIT licence (see LICENSE). */
#pragma once

int lvndsrv_open(void); /* Subsonic Server settings page in LVGL; 0 once up, -1 fallback */
int lvndlogin_open(void); /* Subsonic Sign In page in LVGL (standalone); 0 once up, -1 fallback */
