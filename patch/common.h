/* Small helpers every page of the payload shares (patch/common.c).
 */
#pragma once
#include "palette.h" /* Light Mode: ui_ink, ui_fill_color (every page that paints its own colours includes this file) */

#define ELLIPSIS 0x2026 /* U+2026 HORIZONTAL ELLIPSIS, the wide char texts are cut with */
#define POD_DARK_MS 1000

/* A stock object's field at a byte offset (the offsets are patch/offsets.inc's): an int, a byte. */
#define I(w, off) (*(int *)((char *)(w) + (off)))
#define B(w, off) (*(unsigned char *)((char *)(w) + (off)))

/* The widget's text as UTF-8 in buf (size bytes, cut at a character boundary, always NUL terminated). Returns the length the whole text needs: it fitted when the result is below
 * size; -1 when the widget has no text. Use this, never stock widget_get_text_utf8, which ignores size for a wide text (docs/modules/payload.md). */
int m1_text_utf8(void *widget, char *buf, unsigned size);
/* The n bytes at in with each %XX decoded to its byte, into out (size bytes, always NUL terminated, never written past; a malformed '%' stays). Returns the length written. */
unsigned m1_url_decode(char *out, unsigned size, const char *in, unsigned n);
/* Up to cap bytes of a file in a heap buffer (a NUL after them, the caller frees it), *n the length; NULL when it is missing, empty or there is no memory. */
char *m1_read_file(const char *path, unsigned cap, unsigned *n);
/* The end of an atomic write: fd (the open tmp; ok: all of it was written) fsynced and closed, tmp renamed onto path. 1 on success; any failure removes tmp. */
int m1_commit(int fd, int ok, const char *tmp, const char *path);
/* data (n bytes) into path atomically: written to path + ".tmp" (created with mode), then m1_commit. 1 on success; a failure (a path too long for its temp name too) leaves no
 * temp file (the directory is not fsynced: m1_card_write does that for the card's own files). */
int m1_save(const char *path, unsigned mode, const void *data, unsigned n);
/* m1_save through a temp file of the caller's choosing, for a name that is not path + ".tmp". */
int m1_save_as(const char *path, const char *tmp, unsigned mode, const void *data, unsigned n);
/* fsync of a directory, so the renames in it survive a power cut. 1 on success. */
int m1_sync_dir(const char *dir);
int m1_screen_lit(void); /* stock backlight state */

int m1_on_back(void *ctx, void *e); /* click handler: navigator_back() */
void m1_open_now_playing(void); /* Radio Now Playing while a station plays, else the stock player */
int m1_on_player(void *ctx, void *e); /* click handler: the stock "back to the player" button */
int m1_scan_dir(
    const char *name,
    const char *
        dot); /* the library scan's strcmp(name, ".") replacement: 0 for any name starting with '.' (docs/modules/payload.md hook 5) */
/* One artist of an artist field: a slice of the caller's string, never a copy. */
typedef struct {
    const char *p;
    unsigned n;
} m1_artist_span;
/* The separators m1_artist_split may split on (a bitmask the caller picks). Symbols split with or without spaces, in their ASCII and full-width / CJK forms; the word ones need a space (or an opening bracket) before and a space after. */
#define M1_SPLIT_SEMICOLON 0x001u /* ; and the full-width semicolon */
#define M1_SPLIT_SLASH 0x002u /* / and the full-width solidus */
#define M1_SPLIT_AMPERSAND 0x004u /* & and the full-width ampersand */
#define M1_SPLIT_COMMA 0x008u /* , the full-width comma and the ideographic comma */
#define M1_SPLIT_FEAT 0x010u /* feat, ft, featuring (a full stop may follow; any case) */
#define M1_SPLIT_VS 0x020u /* vs, versus (a full stop may follow; any case) */
#define M1_SPLIT_X 0x040u /* the word x (lower case only, so "Malcolm X" stays whole) and the multiplication sign */
#define M1_SPLIT_PLUS 0x080u /* + and the full-width plus */
#define M1_SPLIT_WITH 0x100u /* with (any case) */
#define M1_SPLIT_AND 0x200u /* and (any case) */
#define M1_SPLIT_DEFAULT (M1_SPLIT_SEMICOLON | M1_SPLIT_SLASH | M1_SPLIT_AMPERSAND | M1_SPLIT_FEAT)
/* What the caller chooses: the separators (M1_SPLIT_*) and names that never split (a NULL-terminated array, matched ASCII case-insensitively wherever they occur in the field; NULL: none). */
typedef struct {
    unsigned mask;
    const char *const *except;
} m1_split_opts;
/* The built-in names that never split ("AC/DC", "Simon & Garfunkel", ...), NULL-terminated, for m1_split_opts.except. */
const char *const *m1_artist_split_exceptions(void);
/* The names in an artist field, in the order they appear, at most max into out: split on the separators opts allows (NULL opts: M1_SPLIT_DEFAULT, no exceptions), each part trimmed (spaces, and
 * the bracket a cut leaves behind: "A (feat. B)" gives "A" and "B"), empty and repeated parts dropped. Inside () and [] only feat/ft/featuring/vs/versus split, and a symbol splits there only after
 * one of them in the same brackets. Returns the count (1 for a field with no separator, 0 when there is nothing to share). Reads `field` only: the spans must not outlive it. docs/modules/artist-split.md "Separators". */
int m1_artist_split(const char *field, m1_artist_span *out, int max, const m1_split_opts *opts);
int m1_card_mounted(
    void); /* the SD card is mounted (statfs: /mnt/mmc is another file system than /mnt); never write under /mnt/mmc otherwise */
/* a (na bytes) then b (nb) into path in dir (CARD_DIR or a folder in it) on the card, atomically (path + ".tmp", fsync, rename, fsync of dir);
 * the folders made first. 0 on success; 1 replaced but the directory's fsync failed; -1 path untouched (as with the card not mounted). */
int m1_card_write(const char *dir, const char *path, const void *a, unsigned na, const void *b, unsigned nb);
/* write() all n bytes of data to fd; 1 on success, 0 on a failed or empty write. */
int m1_write_all(int fd, const void *data, unsigned n);
#define M1_CA \
    "/etc/m1plus-cacert.pem" /* the CA bundle libcurl verifies with: Mozilla's roots, in the firmware (tools/mod_cacerts.py; stock's /etc/ssl/certs is empty) */
#define M1_MIN_EPOCH \
    1750000000u /* a clock before this (mid 2025, before the firmware existed) was never set: certificates would not verify */
/* Percent-escape s into out at offset used (RFC 3986 unreserved characters pass, every other byte is %XX); returns the new length, or 0 when s is NULL or the result does not fit
 * (a terminator's room is kept, none is written). */
unsigned m1_urlenc(char *out, unsigned cap, unsigned used, const char *s);
/* KB free for a non-root user on the file system of path (statfs); 0 when it fails (*kb is then not set). */
int m1_free_kb(const char *path, unsigned *kb);
/* The topmost opened window called name (the asset's root name, not the navigator_to path) brought to the front by stock's own restack, nothing closed. The window, or NULL (no such window, it is closing, or stock refused) with the stack as it was. */
void *m1_restack_window(const char *name);
/* The opened windows above win closed (top first, dialogs stay), so win is in front once they go. */
void m1_uncover(void *win);
/* A stock page: its opened window called window (the asset's root name; NULL: none) restacked as m1_restack_window does, else stock's navigator_to(path) (always, for NULL: a page whose init a restack would not redo). RET_OK, or navigator_to's result. */
int m1_open_stock(const char *path, const char *window);
int m1_is_type(void *w, const char *type); /* w is a widget of exactly this type name */
/* w shown or hidden, and in or out of the hit test with it (this AWTK's widget_find_target ignores visible); a NULL w is left alone. */
void m1_show(void *w, int on);
/* The timer *t removed (0: there is none) and *t cleared. */
void m1_timer_stop(unsigned *t);
/* The width of the text t in widget w's own font, rounded up to whole px (0 or less: it cannot be measured). */
int m1_text_w(void *w, const unsigned *t);
/* 1 when byte i of v continues a UTF-8 character. */
static inline int m1_utf8_cont(const char *v, unsigned i) { return ((unsigned char)v[i] & 0xc0) == 0x80; }
/* Select All on a page's mark bits (count rows, nsel marked) over the rows can(ctx, i) accepts (NULL: all): nmark of them; all marked when nsel >= nmark, then none. Returns the new number marked. */
unsigned m1_sel_all_can(unsigned char *sel, unsigned count, unsigned nsel, unsigned nmark, int (*can)(void *ctx, int i),
                        void *ctx);
static inline int m1_abs(int v) { return v < 0 ? -v : v; }
static inline int m1_min(int a, int b) { return a < b ? a : b; }
static inline int m1_max(int a, int b) { return a > b ? a : b; }
/* The translated text f ("%d tracks") with n where it has its %d, into out (size bytes). */
void m1_fmt(char *out, unsigned size, const char *f, int n);
/* Bind fn to EVT_CLICK of the widget called name in win (ctx passed through); returns the widget, NULL if
 * the page has none (or fn is NULL). */

/* Cover tint, shared by Now Playing and the album page (patch/common.c). */
/* A dark, slightly desaturated tone of a cover's average colour (r, g, b bytes), a color_t word (0xAABBGGRR, alpha ff). */
unsigned m1_tone(unsigned r, unsigned g, unsigned b);
/* The tone cache (RAM, TONE_CACHE_N entries, least recently used out): the tone word of an album key (cc_album_key).
 * get: 1 and *tone when cached. put: insert or replace. A key of 0 is never stored or found. */
int m1_tone_get(unsigned key, unsigned *tone);
void m1_tone_put(unsigned key, unsigned tone);
/* The black gradient's alpha on row y of `rows`: a_top on the first row to a_bot on the last (rows past it: a_bot). */
unsigned m1_alpha(unsigned y, unsigned a_top, unsigned a_bot, unsigned rows);
/* color (0x..BBGGRR) as it shows on row y under that gradient. */
unsigned m1_shade(unsigned color, unsigned y, unsigned a_top, unsigned a_bot, unsigned rows);
/* The top left corner's coverage (0..255) outside a quarter circle of radius r, r * r bytes. */
void m1_corner_fill(unsigned char *tab, unsigned r);
/* Cached read-only corner table (1..64 px) in .scratch; UI thread only. NULL when r is out of range. */
const unsigned char *m1_corner_tab(unsigned r);
/* The status bar in a page's top-edge colour (Now Playing, the album page). color is 0x..BBGGRR as the page shows it on row 0;
 * m1_bar_color darkens it until the bar's white glyphs keep 4.5:1 (luminance cap NP_BAR_LUM_MAX) and returns a color_t word.
 * m1_bar_tint: the bar takes it and win owns the bar; 1 on success, 0 (nothing owed) when there is no bar or the style call fails.
 * m1_bar_black: the stock black, only if win is the owner (so a page that lost the bar to the next page leaves it alone).
 * m1_is_top: win is the window manager's top normal window. */
unsigned m1_bar_color(unsigned color);
int m1_bar_tint(void *win, unsigned color);
void m1_bar_black(void *win);
int m1_is_top(void *win);
/* The dim behind sheets and dialogs (tools/pod_ui.py PL_DIM) as a color_t word: AWTK's colour, alpha in the top byte. */
#define M1_SCRIM_COLOR 0x82000000u
/* A dialog's scrim (patch/m1plus.c pod_confirm_dialog's view) shown or hidden: the status bar (a window of its own, above the page's) is dimmed with it while win is in front. */
void m1_bar_scrim(void *win, void *scrim, int on);
/* The status bar covered while win is in front: `paint` draws over all of it, w x h, under the scrims. Called again when that
 * changes; NULL: win's cover is off. m1_bar_under draws behind the clock and icons (EVT_BEFORE_PAINT with clear bar bg). */
typedef void (*m1_bar_paint_t)(void *canvas, int w, int h);
void m1_bar_over(void *win, m1_bar_paint_t paint);
void m1_bar_under(void *win, m1_bar_paint_t paint);
/* The status bar's 1 s tick (patch/lineout.c, the real bar): repaints the bar once when its paints drew another number of scrim layers than the window in front has now.
 * Nothing until a scrim has been shown. */
void m1_bar_scrim_tick(void *bar);
/* A select mark: the stock image called name (the multi-select's unselect / selected, SG_MARK px) as an opaque bitmap, NULL when it cannot be made. win: any widget of the page. */
void *m1_make_mark(void *win, const char *name);

/* The grey chevron at the end of a list row that opens a page. */
#define POD_CHEV_W 10
#define POD_CHEV_H 16
#define POD_CHEV_RGB 0x8a8a8a
/* A POD_CROSS px square bitmap of a grey x (the Search page's recent searches remove it), made as the chevron; NULL when it cannot be made. */
#define POD_CROSS 12
void *m1_make_cross(void);
/* c over v by a (of 255), opaque result: w = a + (a >> 7), both colour lanes at once. */
static inline __attribute__((always_inline)) unsigned m1_mix(unsigned v, unsigned c, unsigned a) {
    unsigned w = a + (a >> 7);
    return 0xff000000u | (((v & 0xff00ffu) * (256 - w) + (c & 0xff00ffu) * w) >> 8 & 0xff00ffu) |
           (((v & 0xff00u) * (256 - w) + (c & 0xff00u) * w) >> 8 & 0xff00u);
}
/* The integer square root of v (the largest s with s * s <= v). */
unsigned m1_isqrt(unsigned v);
int m1_cat(char *out, unsigned size, const char *s);
/* A bitmap of ours from the asset `name` of win, w x h as the image is stored, as RGBA8888 whatever order the decoder gave (premultiplied when pm). NULL when it cannot be loaded or has another size. */
void *m1_asset_rgba(void *win, const char *name, unsigned w, unsigned h, int pm);
/* Stock SQLite database signature: mtime (sec, nsec) and size of database.db, -wal and -journal (3 words each).
 * Returns 1 when database.db was stat'd, 0 when unreadable (nothing cached/skipped). */
#define LIB_DB_SIG 9
int lib_db_sig(unsigned sig[LIB_DB_SIG]);
int lib_db_same(const unsigned a[LIB_DB_SIG], const unsigned b[LIB_DB_SIG]);
/* Mounted card identity: statfs("/mnt/mmc") f_blocks and f_fsid[0..1]. Returns 1 when mounted, 0 otherwise. */
int m1_card_id(unsigned out[3]);
