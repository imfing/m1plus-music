/* NetEase audio quality setting (patch/nequal.h, docs/modules/netease.md "Quality"). Pure/small: the saved index lives in one digit file under the settings folder; the request level and
 * display labels are fixed tables. */
#include "nequal.h"
#include "home.h"

static const char *const levels[NE_QUALITY_N] = {"standard", "higher", "exhigh", "lossless", "hires", "jymaster"};
static const char *const labels[NE_QUALITY_N] = {"Standard", "Higher", "Very High", "Lossless", "Hi-Res", "Master"};

static int same(const char *a, const char *b) {
    unsigned i = 0;
    if (!a || !b) return 0;
    while (a[i] && a[i] == b[i]) ++i;
    return a[i] == b[i];
}

int ne_quality_get(void) {
    int c = set_read(NEQUAL_FILE, '3');
    return c >= '0' && c <= '5' ? c - '0' : 3;
}

int ne_quality_set(int v) { return home_set_digit(NEQUAL_FILE, v, NE_QUALITY_N - 1); }

const char *ne_quality_level(int v) { return v >= 0 && v < NE_QUALITY_N ? levels[v] : levels[3]; }

const char *ne_quality_label(int v) { return v >= 0 && v < NE_QUALITY_N ? labels[v] : labels[3]; }

const char *ne_level_label(const char *level) {
    unsigned i;
    if (!level || !level[0]) return labels[3];
    for (i = 0; i < NE_QUALITY_N; ++i)
        if (same(level, levels[i])) return labels[i];
    if (same(level, "jyeffect")) return "HD Effect";
    if (same(level, "sky")) return "Immersive";
    if (same(level, "vivid")) return "Panorama";
    if (same(level, "dolby")) return "Dolby";
    return level;
}
