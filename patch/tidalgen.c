/* The stock Tidal > Genres list refuses an answer that is not a genre list (docs/modules/tidalkb.md "Genres guard").
 *
 * Copyright (c) 2026 Xin. MIT licence (see LICENSE).
 *
 * The Genres page's thread (tidalGenresThd 0x51ba0c) only downloads https://api.tidal.com/v1/genres to /tmp/tidal_<thread>; the page's timer (0x4b9224) then calls
 * parseTidalGenresJson (0x51bb64) at 0x4b92e8. The parser walks the root with cJSON_GetArraySize / cJSON_GetArrayItem whatever its type and pushes a { name, path, image }
 * record onto *deqTidalGenre for every child, leaving a field NULL when the child has no string of that name. An error answer (an object such as
 * {"status":401,"subStatus":11003,"userMessage":"..."}) parses, so each of its members becomes a record with every field NULL; the timer's list build then runs
 * strlen(record->name) (0x4b95f8) and the row tap strcpy(.., record->path) (0x4b98e8) with no check, demo dies on the NULL and the watchdog reboots the player.
 * The call site `jalr parseTidalGenresJson` is now `jal tidal_genres_parse` (the lw t9 and the delay slot `lw a0` stay stock's). Stock's parser runs first; a list with a
 * record lacking its name or path is cleared and answered -1, so the timer takes its own failure path (the "Load Failure" dialog, then back), as for an answer
 * that does not parse. A good list goes through untouched. Tap-only (the Genres page), never at boot, no allocation.
 */
#include "offsets.inc"
#include "stock.h"
#include "entries.h"

int tidal_genres_parse(const char *path) {
    int r = parseTidalGenresJson(path);
    void *dq = *(void **)DEQ_TIDAL_GENRE;
    unsigned i, n;
    if (r <= 0 || !dq) return r;
    n = deque_size(dq);
    for (i = 0; i < n; ++i) {
        const char *const *rec = (const char *const *)deque_at(dq, i);
        if (!rec || !rec[0] || !rec[1]) {
            deque_clear(dq);
            return -1;
        }
    }
    return r;
}
