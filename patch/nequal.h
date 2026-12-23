/* NetEase audio quality choice (patch/nequal.c; docs/modules/netease.md "Quality"). */
#pragma once

#define NEQUAL_FILE "/mnt/data/m1plus/netease-quality" /* one digit 0..5, default 3 (lossless) */
#define NE_QUALITY_N 6

/* Saved quality index 0..5 (standard, higher, exhigh, lossless, hires, jymaster); bad/missing reads as 3. */
int ne_quality_get(void);
/* Saves v (0..5) as one digit; v or -1 when refused. */
int ne_quality_set(int v);
/* The NetEase request value ("standard".."jymaster") for a saved index. */
const char *ne_quality_level(int v);
/* The English display / i18n key for a saved index ("Standard".."Master"). */
const char *ne_quality_label(int v);
/* The display key for the level string a url response actually returned (also jyeffect etc.). */
const char *ne_level_label(const char *level);
