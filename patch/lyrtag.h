/* Embedded lyrics: the lyrics an audio file carries in its own tags, read with a few small reads (patch/lyrtag.c, docs/modules/lyrics.md "Embedded lyrics").
 */
#pragma once

#define LT_CAP 65536 /* the most bytes of lyrics handed back: a longer text is cut at its last line break inside */

/* The lyrics in the audio file at path: ID3v2.2 / 2.3 / 2.4 USLT (ULT) at the file start (an MP3, or before a FLAC stream), FLAC Vorbis comments LYRICS / UNSYNCEDLYRICS, MP4
 * moov.udta.meta.ilst.(c)lyr. A heap text (NUL terminated, *n bytes, 1..LT_CAP, lines ended by '\n', no blank lines at the end); *raw is 0 for UTF-8, 1 for the bytes
 * as the tag has them: ID3 text in encoding 0 that reads as GBK / GB18030 (encoding 0 that is valid UTF-8 is UTF-8, any other is decoded as Latin-1). NULL: nothing embedded, an unknown format or any failure. */
char *lt_read(const char *path, unsigned *n, int *raw);
/* lt_read for the stSongInfo rec: NULL for none, a CUE track (its file's tags are the whole image's) or a path that is not a file on the device. */
char *lt_track(void *rec, unsigned *n, int *raw);
/* The .lrc (or .LRC) beside the audio file at path, as lt_read hands a text back; UTF-16 with a BOM becomes UTF-8. */
char *lt_beside(const char *path, unsigned *n, int *raw);
