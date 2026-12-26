/* LVGL v9.6.1's configuration for the LVGL pages (tools/lvgl.py, docs/modules/lvgl.md). Anything not set here
 * has the default of lv_conf_internal.h.
 *
 * Copyright (c) 2026 Xin. MIT licence (see LICENSE). */
#pragma once

/* 32-bit pixels. The page hands LVGL its colours and covers with red in the low byte (lvcore.c lvu_rgb), so the frame
 * it draws is AWTK's RGBA8888 as it is, with no swap per frame. */
#define LV_COLOR_FORMAT_DEFAULT LV_COLOR_FORMAT_XRGB8888
#define LV_DRAW_SW_SUPPORT_RGB565 0
#define LV_DRAW_SW_SUPPORT_RGB565_SWAPPED 0
#define LV_DRAW_SW_SUPPORT_RGB565A8 0
#define LV_DRAW_SW_SUPPORT_RGB888 0
#define LV_DRAW_SW_SUPPORT_ARGB8888_PREMULTIPLIED 0
#define LV_DRAW_SW_SUPPORT_L8 0
#define LV_DRAW_SW_SUPPORT_AL88 0
#define LV_DRAW_SW_SUPPORT_I1 0
#define LV_DRAW_SW_SHADOW_CACHE_SIZE 48 /* cache glass/card shadow corners (width 18 + radius 24 = 42 <= 48) */

/* LVGL's heap is one block of the page's, taken as it opens and freed as it closes (lvcore.c lvu_pool). */
void *lvu_pool(unsigned size);
#define LV_MEM_SIZE (64 * 1024U)
#define LV_MEM_POOL_ALLOC lvu_pool
#define LV_INTTYPES_INCLUDE "lv_inttypes.h"

#define LV_DEF_REFR_PERIOD 1 /* every tick draws: one that moved the list and did not draw makes its frame late */
#define LV_USE_LOG 0
#define LV_USE_ASSERT_NULL 0
#define LV_USE_ASSERT_MALLOC 0
#define LV_ASSERT_HANDLER __builtin_trap(); /* (the default is an endless loop: the UI would hang with no restart) */

#define LV_FONT_MONTSERRAT_14 0
#define LV_FONT_CUSTOM_DECLARE LV_FONT_DECLARE(lvu_font)
#define LV_FONT_DEFAULT &lvu_font

#define LV_USE_THEME_DEFAULT 0
#define LV_USE_THEME_SIMPLE 0
#define LV_USE_THEME_MONO 0
#define LV_USE_OBSERVER 0
#define LV_USE_SNAPSHOT 0
#define LV_USE_GRID 0
#define LV_USE_FLEX 0
#define LV_BUILD_EXAMPLES 0

/* The widgets of the page: label, image, line, bar, slider. */
#define LV_USE_ANIMIMG 0
#define LV_USE_ARC 0
#define LV_USE_ARCLABEL 0
#define LV_USE_BUTTON 0
#define LV_USE_BUTTONMATRIX 0
#define LV_USE_CALENDAR 0
#define LV_USE_CANVAS 0
#define LV_USE_CHART 0
#define LV_USE_CHECKBOX 0
#define LV_USE_DROPDOWN 0
#define LV_USE_IMAGEBUTTON 0
#define LV_USE_KEYBOARD 0
#define LV_USE_LED 0
#define LV_USE_LIST 0
#define LV_USE_MENU 0
#define LV_USE_MSGBOX 0
#define LV_USE_ROLLER 0
#define LV_USE_SCALE 0
#define LV_USE_SPAN 0
#define LV_USE_SPINBOX 0
#define LV_USE_SPINNER 0
#define LV_USE_SWITCH 0
#define LV_USE_TABLE 0
#define LV_USE_TABVIEW 0
#define LV_USE_TEXTAREA 0
#define LV_USE_TILEVIEW 0
#define LV_USE_WIN 0
