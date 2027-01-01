/* Get Info: a track's details page (patch/songinfo.c, docs/modules/songinfo.md).
 */
#pragma once

enum {
    GI_ALBUM_ARTIST,
    GI_COMPOSER,
    GI_LYRICIST,
    GI_CONDUCTOR,
    GI_PRODUCER,
    GI_REMIXER,
    GI_GENRE,
    GI_YEAR,
    GI_TRACK,
    GI_DISC,
    GI_BPM,
    GI_GROUPING,
    GI_COMPILATION,
    GI_LABEL,
    GI_SOURCE, /* a server's track: where it comes from */
    GI_CHANNELS,
    GI_SORT_TITLE,
    GI_SORT_ARTIST,
    GI_SORT_ALBUM,
    GI_SORT_ALBUM_ARTIST,
    GI_SORT_COMPOSER,
    GI_ADDED,
    GI_MODIFIED,
    GI_COMMENTS,
    GI_COPYRIGHT,
    GI_TEXTS
};

typedef struct {
    char title[200], artist[200], album[200], path[1100];
    char fmt[16], rate[32], bits[16], br[24], dur[16], size[24];
    char file
        [1100]; /* the song's own file (a server's once downloaded), its path as it is; "" none, a CUE track or spoken audio */
    char cover[208]; /* the cover's picture ("file://..."), "" none */
    unsigned short at[GI_TEXTS], used; /* songinfo_text's places in pool */
    char pool[5120]; /* every text at its longest */
} songinfo_meta_t; /* path: as songinfo_place writes it */

/* One of the GI_* texts, "" when the track has none. */
static inline const char *songinfo_text(const songinfo_meta_t *m, int id) { return m->pool + m->at[id]; }

/* The texts both information pages share (this one and Now Playing's, patch/lvinfo.c): "36.4 MB" in decimal units,
 * and a file's place, "SD:/Music/..." or "OTG:/...". */
void songinfo_size(char out[24], unsigned bytes);
void songinfo_place(char *out, unsigned n, const char *path);

/* Extracts and probes track metadata for rec (local, CUE, or Navidrome remote/downloaded).
 * 0 on success, -1 on NULL rec or OOM. */
int songinfo_probe(void *rec, songinfo_meta_t *out);

/* The words of path's lyrics, a heap text in UTF-8: the .lrc beside it, else the file's own, without times; blank lines between
 * verses stay. NULL for none. */
char *songinfo_lyrics(const char *path);
/* The same of what a TIDAL or Navidrome track's server has sent, kept in memory or on the card; nothing is asked for. own: the song has
 * a file of its own, which is left to songinfo_lyrics. */
char *songinfo_sent(void *rec, int own);

/* Opens the Get Info page for the track whose stSongInfo is rec (the title, artist, album, path and CUE fields are copied at once: rec may be destroyed after the call).
 * 0 opened (or already up), -1 not (no record, window or memory). */
int songinfo_open(void *rec);
