/* Get Info: a track's details page (patch/songinfo.c, docs/modules/songinfo.md).
 *
 * Copyright (c) 2026 Xin. MIT licence (see LICENSE).
 */
#pragma once

typedef struct {
    char title[200], artist[200], album[200], path[1100];
    char fmt[16], rate[32], bits[16], br[24], dur[16], size[24];
} songinfo_meta_t;

/* Extracts and probes track metadata for rec (local, CUE, or Navidrome remote/downloaded).
 * 0 on success, -1 on NULL rec or OOM. */
int songinfo_probe(void *rec, songinfo_meta_t *out);

/* Opens the Get Info page for the track whose stSongInfo is rec (the title, artist, album, path and CUE fields are copied at once: rec may be destroyed after the call).
 * 0 opened (or already up), -1 not (no record, window or memory). */
int songinfo_open(void *rec);
