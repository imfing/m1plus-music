/* TIDAL data, auth, cache and JIT playback layer (patch/tdapi.c, patch/tdparse.c, patch/tdnet.c; docs/modules/tidal.md).
 */
#pragma once

#define TD_ID 40
#define TD_TEXT 128
#define TD_COVER 44
#define TD_COVER_PX 320
#define TD_IMAGE_URL 768 /* a mix's cover address: about 320 characters, more with a long title */
#define TD_IMAGE_ID 'u' /* the first character of its cover id: no UUID starts so */
#define TD_PHOTO_ID 'r' /* and of an artist's whose photo is not known yet: "r-<artist id>", asked for with the cover */
#define TD_URL 1024
#define TD_TOKEN 1024
#define TD_SESSION 67
#define TD_CONF_PATH "/mnt/data/tidal.conf"
#define TD_CONF_SIZE 0xa44
#define TD_CONFIG_INI "/mnt/data/config.ini"
#define TD_DL_Q_FILE "/mnt/data/m1plus/tidal-dl-quality"
#define TD_CACHE_SIZE_FILE "/mnt/data/m1plus/tidal-cache-size" /* a digit: ac_mb */
#define TD_AUTOPLAY_FILE "/mnt/data/m1plus/tidal-autoplay" /* 0 off, else on */
#define TD_TRACKS_SORT_FILE "/mnt/data/m1plus/tidal-tracks-sort"
#define TD_DL_VIEW_FILE "/mnt/data/m1plus/tidal-downloads-view" /* Downloads, as GENRE_VIEW_FILE */
#define TD_SEARCH_HIST_FILE "/mnt/mmc/.m1plus/tidal/search-history"
#define TD_COV_DIR_CARD "/mnt/mmc/.m1plus/tidal/covers"
#define TD_COV_DIR_TMP "/tmp/m1plus-td/covers"

/* Streaming quality levels, matching stock [SYSSET] QUALITY (0..3 -> LOW, HIGH, LOSSLESS, HI_RES). */
enum { TD_DQ_SAME = -1, TD_Q_LOW = 0, TD_Q_HIGH = 1, TD_Q_LOSSLESS = 2, TD_Q_HIRES = 3, TD_Q_COUNT = 4 };

/* Result codes. */
enum {
    TD_OK = 0,
    TD_NOWIFI = -1,
    TD_NOCLOCK = -2,
    TD_UNAUTH = -3, /* not signed in, or refresh failed (re-sign-in needed) */
    TD_PENDING = -4, /* device auth: waiting for user to authorize */
    TD_EXPIRED = -5, /* device auth: code expired */
    TD_NET = -6, /* network / HTTP / TLS failure */
    TD_PARSE = -7, /* bad JSON / unexpected response */
    TD_NOMEM = -8,
    TD_BUSY = -9,
    TD_NONBTS = -10, /* manifest is not direct BTS (e.g. DASH) */
    TD_NOTFOUND = -11,
    TD_CANCELLED = -12 /* the cancel token said stop before the request was made again */
};

/* Request / list state. */
enum { TD_ST_NONE = 0, TD_ST_LOAD, TD_ST_OK, TD_ST_FAIL };

/* List / fetch kinds. */
enum {
    TD_K_SYNC = 0, /* collection sync: fav tracks, albums, artists, playlists, fav ids */
    TD_K_ALBUM, /* album tracks by album id */
    TD_K_PLAYLIST, /* playlist items by playlist uuid */
    TD_K_ARTIST_ALBUMS, /* artist's albums by artist id */
    TD_K_ARTIST_TRACKS, /* artist's top tracks by artist id */
    TD_K_SEARCH, /* search results */
    TD_K_GENRES, /* genres list */
    TD_K_EXPLORE, /* explore lists (new/top/rising/genre albums, tracks, playlists) */
    TD_K_AUTH_START, /* device authorization start */
    TD_K_AUTH_POLL, /* device authorization poll */
    TD_K_REFRESH, /* manual session/token refresh */
    TD_K_LOGOUT, /* logout */
    TD_K_RADIO, /* track / artist radio tracks */
    TD_K_MIX_ITEMS, /* tracks of a mix by mix id */
    TD_K_ARTIST_SIMILAR, /* similar artists by artist id */
    TD_K_ARTIST_BIO, /* artist biography by artist id */
    TD_K_ALBUM_REVIEW, /* album review by album id */
    TD_K_TRACK_CREDITS, /* track credits by track id */
    TD_K_FEED /* a page TIDAL puts together itself, by TD_FEED_FOR_YOU, TD_FEED_STAFF or its v1 path */
};

/* Explore feed identifiers (passed as key to TD_K_EXPLORE). */
enum {
    TD_EX_NEW_ALBUMS = 0,
    TD_EX_NEW_TRACKS,
    TD_EX_NEW_PLAYLISTS,
    TD_EX_TOP_ALBUMS,
    TD_EX_TOP_TRACKS,
    TD_EX_RISING_ALBUMS,
    TD_EX_RISING_TRACKS,
    TD_EX_GENRE_ALBUMS,
    TD_EX_GENRE_TRACKS,
    TD_EX_GENRE_PLAYLISTS,
    /* All of a feed's group: the path is td_group_t.more. */
    TD_EX_MORE_ALBUMS,
    TD_EX_MORE_TRACKS,
    TD_EX_MORE_PLAYLISTS,
    TD_EX_MORE_MIXES
};

#define TD_FEED_FOR_YOU "for_you"
#define TD_FEED_STAFF "staff"
#define TD_PATH 120 /* a page of TIDAL's API; "v2/" in front: not v1's */
#define TD_EX_KEY (TD_PATH + 16) /* td_explore_key */

/* Favorite resource kinds (matching /users/{uid}/favorites/ids keys). */
enum { TD_FAV_TRACK = 0, TD_FAV_ALBUM, TD_FAV_ARTIST, TD_FAV_PLAYLIST, TD_FAV_KINDS };

/* Stream audio specs returned by playbackinfopostpaywall (0 / "" when absent). */
typedef struct {
    unsigned sample_rate;
    unsigned short bit_depth;
    char quality[20];
    char codec[16];
} td_stream_info_t;

/* Parsed DASH FLAC SegmentTemplate manifest (application/dash+xml). */
typedef struct {
    char init_url[TD_URL];
    char media_url[TD_URL];
    unsigned start_num;
    unsigned seg_count;
    unsigned sample_rate;
    char codec[16];
} td_dash_t;

/* Recent Activity entry kinds (persisted to SD card). TD_REC_LINK is only a feed's: a page, its path as the artist. */
enum { TD_REC_ALBUM = 0, TD_REC_PLAYLIST = 1, TD_REC_ARTIST = 2, TD_REC_MIX = 3, TD_REC_LINK = 4 };

typedef struct {
    unsigned char kind;
    char id[TD_ID];
    char title[TD_TEXT];
    char sub[TD_TEXT];
    char cover[TD_COVER];
    unsigned tracks;
    unsigned short year;
} td_recent_t;

/* Stock-compatible session record (serialized into TD_CONF_PATH at exact stock offsets). */
typedef struct {
    char token_type[12];
    char access_token[TD_TOKEN];
    char refresh_token[TD_TOKEN];
    char session_id[TD_SESSION];
    unsigned user_id;
    char country_code[8];
    char username[64];
    char email[64];
    char birthday[64];
} td_conf_t;

typedef struct {
    char device_code[140];
    char user_code[24];
    char verify_uri[128];
    unsigned expires_in;
    unsigned interval;
} td_auth_dev_t;

typedef struct {
    char id[TD_ID];
    char title[TD_TEXT];
    char artist[TD_TEXT];
    char artist_id[TD_ID];
    char album[TD_TEXT];
    char album_id[TD_ID];
    char cover[TD_COVER];
    unsigned seconds;
    unsigned short track, disc, year;
    unsigned char explicit_flag, hires;
} td_track_t;

/* Album flags (td_album_t.flags): low 3 bits quality/mode, bits 3..4 discography group (TD_AG_*). */
enum {
    TD_AF_EXPLICIT = 1u << 0,
    TD_AF_NONSTEREO = 1u << 1,
    TD_AF_LOSSLESS = 1u << 2,
    TD_AF_GROUP_SHIFT = 3,
    TD_AF_GROUP_MASK = 3u << 3
};
enum { TD_AG_ALBUM, TD_AG_SINGLE };
#define td_album_group(a) ((int)(((unsigned)(a)->flags & TD_AF_GROUP_MASK) >> TD_AF_GROUP_SHIFT))

typedef struct {
    char id[TD_ID];
    char title[TD_TEXT];
    char artist[TD_TEXT];
    char artist_id[TD_ID];
    char cover[TD_COVER];
    unsigned tracks, seconds;
    unsigned short year;
    unsigned char hires, flags;
} td_album_t;

typedef struct {
    char id[TD_ID];
    char name[TD_TEXT];
    char picture[TD_COVER];
} td_artist_t;

typedef struct {
    char id[TD_ID];
    char title[TD_TEXT];
    char creator[TD_TEXT];
    char cover[TD_COVER];
    unsigned creator_id, tracks, seconds;
} td_playlist_t;

typedef struct {
    char name[64];
    char path[64];
    char image[TD_COVER];
} td_genre_t;

typedef struct {
    td_track_t *v;
    int n;
} td_tracks_t;
typedef struct {
    td_album_t *v;
    int n;
} td_albums_t;
typedef struct {
    td_artist_t *v;
    int n;
} td_artists_t;
typedef struct {
    td_playlist_t *v;
    int n;
} td_playlists_t;
#define TD_MAX_GENRES 64
typedef struct {
    td_genre_t *v;
    int n;
} td_genres_t;

/* A page TIDAL puts together itself: its groups in its own order, each a run of item or of track (TD_FG_TRACKS). */
#define TD_FEED_GROUPS 24
#define TD_GROUP_MAX 15
#define TD_LINKS_MAX 40
enum { TD_FG_SHELF = 0, TD_FG_TILES, TD_FG_TRACKS, TD_FG_LINKS };
typedef struct {
    char title[TD_TEXT];
    char about[TD_TEXT], about_cover[TD_COVER]; /* what it goes on from ("Because you liked"): title says how */
    char more[TD_PATH]; /* all of it, for TD_EX_MORE_*; "": there is no more, or no one list can show it */
    unsigned char look, kinds; /* TD_FG_*; a bit per TD_REC_* */
    short first, n;
} td_group_t;
typedef struct {
    td_group_t *group;
    td_album_t *item; /* a playlist, mix or artist held as one */
    unsigned char *kind; /* TD_REC_* per item */
    td_track_t *track;
    int groups, items, tracks, group_cap, item_cap, track_cap;
} td_feed_t;

#define TD_MAX_CREDITS 16
typedef struct {
    char role[48];
    char names[192];
} td_credit_t;
typedef struct {
    td_credit_t *v;
    int n;
} td_credits_t;

/* Bounded NUL-terminated string copy shared across pure parser and runtime TIDAL files. */
static inline void td_str_copy(char *dst, unsigned cap, const char *src) {
    unsigned i = 0;
    if (!cap) return;
    if (src)
        while (src[i] && i + 1 < cap) dst[i] = src[i], ++i;
    dst[i] = 0;
}

/* Pure parsers (patch/tdparse.c). */
int tdp_base64_decode(const char *in, unsigned in_len, char *out, unsigned out_cap);
int tdp_cover_url(const char *uuid, int px, char *out, unsigned cap);
int tdp_device_auth(const char *json, unsigned n, td_auth_dev_t *out);
int tdp_token(const char *json, unsigned n, td_conf_t *out, int *sub_status, char *err, unsigned err_cap);
int tdp_session(const char *json, unsigned n, td_conf_t *out);
int tdp_playback_info(const char *json, unsigned n, char *url, unsigned url_cap, char *mime, unsigned mime_cap,
                      td_stream_info_t *info);
int tdp_playback_url(const char *json, unsigned n, char *url, unsigned url_cap, char *mime, unsigned mime_cap);
int tdp_playback_dash(const char *json, unsigned n, td_dash_t *dash, td_stream_info_t *info);
int tdp_mp4_dfla(const unsigned char *buf, unsigned len, unsigned char *out, unsigned out_cap);
int tdp_mp4_mdat(const unsigned char *buf, unsigned len, unsigned *off_out, unsigned *sz_out);
int tdp_flac_info(const unsigned char *buf, unsigned len, td_stream_info_t *out);
int tdp_audio_header_ok(const unsigned char *buf, unsigned len, int is_flac);
int tdp_bio_text(const char *json, unsigned n, char *text_out, unsigned text_cap, char *src_out, unsigned src_cap);
int tdp_credits(const char *json, unsigned n, td_credit_t *out, int max);
/* Single-pass paged parsers: also report raw items consumed in *consumed (NULL if unneeded). */
int tdp_tracks_page(const char *json, unsigned n, td_track_t *out, int max, int *total, int *consumed);
int tdp_tracks_page_idx(const char *json, unsigned n, td_track_t *out, int *idx_out, int max, int *total,
                        int *consumed);
int tdp_albums_page(const char *json, unsigned n, td_album_t *out, int max, int *total, int *consumed);
int tdp_artists_page(const char *json, unsigned n, td_artist_t *out, int max, int *total, int *consumed);
int tdp_playlists_page(const char *json, unsigned n, td_playlist_t *out, int max, int *total, int *consumed);
int tdp_playlist_one(const char *json, unsigned n, td_playlist_t *out);
/* A mix's cover: the address behind the id. Called by the parsers, on the worker. */
void td_image_note(const char *id, const char *url);
int tdp_mixes_page(const char *json, unsigned n, td_playlist_t *out, int max);
/* Adds a v2 feed's or a v1 page's groups to f; the rest of a v2 feed is behind cursor ("": that was all). */
int tdp_feed(const char *json, unsigned n, td_feed_t *f, char *cursor, unsigned cap);
int tdp_genres(const char *json, unsigned n, td_genre_t *out, int max);
/* The timed text (LRC), else the plain one, into out (n + 1 bytes): its length, 0 none. */
int tdp_lyrics(const char *json, unsigned n, char *out);
int tdp_artist_picture(const char *json, unsigned n, char *out, unsigned cap);
/* Parse a named ID array from /favorites/ids: >=0 count, -2 key absent in valid object, -1 malformed. */
int tdp_fav_ids_of(const char *json, unsigned n, const char *key, char (*out)[TD_ID], int max);
int tdp_fav_ids(const char *json, unsigned n, char (*out)[TD_ID], int max);
int tdp_search(const char *json, unsigned n, td_tracks_t *tracks, int max_t, td_albums_t *albums, int max_a,
               td_artists_t *artists, int max_ar, td_playlists_t *playlists, int max_p);

/* Data & worker API (patch/tdapi.c). */
int tda_signed_in(void);
int tda_conf_get(td_conf_t *out);
int tda_quality_get(void);
int tda_quality_set(int q);
int tda_dl_quality_get(void); /* TD_DQ_SAME (-1) or TD_Q_* */
int tda_dl_quality_eff(void); /* always 0..TD_Q_COUNT-1 */
int tda_dl_quality_set(int q);
const char *tda_quality_api(int q);

unsigned tda_gen(void);
/* Refresh card and connectivity state on the UI thread before querying rows from memory. */
unsigned tda_list_gen(void);
int tda_download_row(const char *id, int *pct, int *offline);
unsigned tda_gen_rows(void); /* the same without the stars and the quality: a list is read again when it moves */
unsigned tda_cover_gen(void);
int tda_state(int kind, const char *key, int *code);
/* A page opens on (kind, key): a failure that may pass, or an answer that is old (td_keep_s), is asked for again. What was
 * or came in part (tda_cut) too. What was there stays on the page until the new one is. Only at an open, so that no list changes under a finger. */
void tda_reopen(int kind, const char *key);
int tda_cut(int kind, const char *key); /* a mix or a radio that came in part */
/* The user's Refresh: every list that can change is asked for again when it is opened next. */
void tda_refresh_lists(void);
/* Whether a page may ask for (kind, key) unprompted: never asked, or an old answer, or failed for want of Wi-Fi that is
 * back, or a network or parse failure old enough to try again. */
int tda_may_fetch(int kind, const char *key);

/* Auth & account operations. */
int tda_auth_start(void);
int tda_auth_poll(void);
int tda_auth_device(td_auth_dev_t *out);
void tda_auth_reset(void);
int tda_refresh_session(void);
int tda_logout(void);

/* Collection, detail, explore and search fetches. */
int tda_sync(void);
int tda_sync_due(void);
int tda_fetch_album(const char *id);
int tda_fetch_playlist(const char *uuid);
int tda_fetch_artist_albums(const char *id);
int tda_fetch_artist_tracks(const char *id);
int tda_fetch_artist_similar(const char *id);
int tda_fetch_artist_bio(const char *id);
int tda_fetch_album_review(const char *id);
int tda_fetch_track_credits(const char *id);
int tda_fetch_radio(int artist, const char *id);
int tda_fetch_mix_items(const char *mix_id);
int tda_fetch_feed(const char *key);
int tda_fetch_genres(void);
#define TD_EX_WHOLE 0x100 /* added to ex_kind: all of the list, not its first page alone */
int tda_fetch_explore(int ex_kind, const char *genre_path);
/* The list page of a feed comes up: what its first page left out is asked for. */
void tda_explore_rest(int ex_kind, const char *genre_path);
int tda_search(const char *query);
int tda_search_is(const char *query);
int tda_star(int kind, const char *id, int on);
int tda_is_fav(int kind, const char *id);
int tda_star_track(const char *id, int on);
int tda_is_fav_track(const char *id);
int tda_playlist_add_tracks(const char *uuid, const char *ids); /* ids: one track or more, "1,2,3" */
int tda_playlist_remove_track(const char *uuid, int index, const char *track_id, unsigned expect_ver);
unsigned tda_playlist_ver(const char *uuid);
int tda_playlist_create(const char *title, const char *ids); /* with these tracks, "" none */
int tda_playlist_rename(const char *uuid, const char *title);
int tda_playlist_delete(const char *uuid);
int tda_tracks_total(const char *playlist_uuid); /* >loaded count when capped at TD_MAX_TRACKS, else 0 */
void tda_ensure_dir(void);

/* Cached reads (caller frees with tda_free_*). */
int tda_col_tracks(td_tracks_t *out);
int tda_col_albums(td_albums_t *out);
int tda_col_artists(td_artists_t *out);
int tda_col_playlists(td_playlists_t *out);
unsigned tda_playlist_creator_id(const char *uuid);
/* How many songs, albums, artists and playlists; the newest albums are copied to recent: their number. */
int tda_col_summary(int count[4], td_album_t *recent, int max);
int tda_album_tracks(const char *id, td_tracks_t *out);
int tda_playlist_tracks(const char *uuid, td_tracks_t *out);
int tda_artist_albums(const char *id, td_albums_t *out);
int tda_artist_picture(const char *id, char *out, unsigned cap);
int tda_artist_tracks(const char *id, td_tracks_t *out);
int tda_artist_similar(const char *id, td_artists_t *out);
int tda_artist_bio(const char *id, char *text_out, unsigned text_cap, char *src_out, unsigned src_cap);
int tda_album_review(const char *id, char *text_out, unsigned text_cap, char *src_out, unsigned src_cap);
int tda_track_credits(const char *id, td_credits_t *out);
void tda_free_credits(td_credits_t *x);
void td_radio_key(int artist, const char *id, char *out, unsigned cap);
int tda_radio_tracks(int artist, const char *id, td_tracks_t *out);
int tda_radio_state(int artist, const char *id, int *code);
int tda_mix_tracks(const char *mix_id, td_tracks_t *out);
unsigned tda_feed_ver(const char *key); /* another number: another feed; 0 none */
int tda_feed(const char *key, td_feed_t *out); /* its groups; tda_free_feed */
void tda_free_feed(td_feed_t *x);
int tda_own_playlists(td_playlists_t *out);
int tda_recent_list(td_recent_t *out, int max);
void tda_recent_note(int kind, const char *id, const char *title, const char *sub, const char *cover, unsigned tracks,
                     unsigned short year);
int tda_genres(td_genres_t *out);
void td_explore_key(int ex_kind, const char *genre_path, char *out, unsigned cap);
int tda_explore_tracks(int ex_kind, const char *genre_path, td_tracks_t *out);
int tda_explore_albums(int ex_kind, const char *genre_path, td_albums_t *out);
int tda_explore_playlists(int ex_kind, const char *genre_path, td_playlists_t *out);
int tda_search_tracks(td_tracks_t *out);
int tda_search_albums(td_albums_t *out);
int tda_search_artists(td_artists_t *out);
int tda_search_playlists(td_playlists_t *out);

void tda_free_tracks(td_tracks_t *x);
void tda_free_albums(td_albums_t *x);
void tda_free_artists(td_artists_t *x);
void tda_free_playlists(td_playlists_t *x);
void tda_free_genres(td_genres_t *x);

/* Cover cache. */
int tda_cover_get(const char *uuid, char *path, unsigned cap);
int tda_cover_url(unsigned key, char *url, unsigned cap);

/* Queue map & JIT stream playback. */
#define TD_RID_BASE (-0x20000000)
int td_is_path(const char *path);
int tda_queue_note(const td_track_t *tracks, int n, int *ids);
void tda_queue_keep(void);
void tda_queue_undo(void);
int tda_queue_add(const td_track_t *track);
void tda_queue_trim(int n); /* the last n added are not in the queue after all */
const char *tda_rec_track(int rec_id);
int tda_rec_row(int rec_id, td_track_t *out); /* the ids, cover, length and quality; out's texts stay */
int tda_rec_cover(void *rec, char *path, unsigned cap);
int tda_stream_info(const char *id, td_stream_info_t *out);
int tda_audio_cached(const char *id);
int tda_audio_path(const char *id, int quality, char *out, unsigned cap);
int tda_cache_stats(unsigned *kb_out, int *count_out); /* 0: the card does not tell */
int tda_cache_clear(void); /* 0: files may be left, which still count as cached */
/* The most the audio cache holds, one of AC_SIZES sizes. A smaller one is applied at once, on a thread. */
int tda_cache_size_get(void);
int tda_cache_size_set(int i);
int tda_cache_pruning(void);
/* Offline downloads (pinned on SD card under /mnt/mmc/.m1plus/tidal/downloads/, never LRU-evicted). */
enum { TD_DL_NONE = 0, TD_DL_WAIT, TD_DL_ACTIVE, TD_DL_DONE };
unsigned tda_dl_gen(void); /* moves with the queue and every download percent */
unsigned tda_dl_rows_gen(void); /* moves when the queue or finished list changes rows (not progress) */
unsigned tda_dl_done_gen(void); /* only when a finished download comes or goes */
void tda_dl_check(void); /* check dl.idx / dlq.idx freshness on card when opening or reading a list */
void tda_dl_stats(unsigned *kb_out, int *count_out);
int tda_dl_clear(void);
int tda_dl_state(const char *id, int *pct_out);
/* 1: the finished download's file. One that is not as it was saved is removed, with its entry and lyrics. */
int tda_dl_path(const char *id, char *out, unsigned cap);
int tda_dl_file(const char *id, char *out, unsigned cap); /* the same, and removes nothing */
int tda_dl_add(const td_track_t *track);
/* Queue a batch (album / playlist) on the UI thread without per-track card I/O; the worker promotes cached tracks. */
int tda_dl_add_batch(const td_track_t *tracks, int n, int *added_out, int *already_out);
int tda_dl_cancel(const char *id);
int tda_dl_cancel_all(void);
int tda_dl_remove(const char *id);
int tda_dl_remove_album(const char *album_id);
int tda_dl_tracks(td_tracks_t *out, int *queued_out);
int tda_dl_done_tracks(td_tracks_t *out);
int tda_dl_albums(td_albums_t *out);
int tda_dl_album_tracks(const char *album_id, td_tracks_t *out);
int tda_dl_queue_tracks(td_tracks_t *out); /* the running one first */
int tda_dl_queued(void);
/* For the export (patch/tdexport.c), any thread: where a download's cover and lyrics are, when it has them; the artist of an
 * album in the lists in memory (1). */
void tda_cover_file(const char *uuid, char *out, unsigned cap);
void tda_lyrics_file(const char *id, char *out, unsigned cap);
int tda_album_artist(const char *album_id, char *out, unsigned cap);
int tda_playing_stream(void);
int tda_resolving(void);
/* The lyrics of the song that was started last: a copy of LRC or plain text, *n bytes and a NUL; NULL when it is another
 * song's id, has none or is not there yet. The number changes with the text. UI thread. */
char *tda_lyrics(const char *id, unsigned *n);
unsigned tda_lyrics_gen(void);

/* Hooks from patch/radio.c (mclStartPlayer, mclAutoChange, save_stop_player, save_start_player, rd_play). */
void tda_cancel_play(void);
int td_start_player(void);
int td_auto_hold(void);
/* Gapless and Crossfade over TIDAL tracks (patch/xfadeset.c). td_active: one was queued in this run. td_joinable: a queue
 * record the player can go on from (playing) or into without a gap, from memory. td_local_path: 1 its file on the card,
 * 0 none, -1 not a TIDAL track. td_went_on: the player went into the next track by itself. */
int td_active(void);
int td_joinable(void *rec, int playing);
int td_local_path(void *rec, char *out, unsigned cap);
void td_went_on(void);
int td_save_stop(void);
int td_save_start(int paused);

/* Autoplay (patch/tdauto.c). tick: once a second while a TIDAL track plays; 1 when songs were added to the queue's end.
 * stop: the user ended the queue there (1), or took that back (0); on_load: another queue is loaded. */
int td_autoplay_get(void);
int td_autoplay_set(int on);
int td_autoplay_tick(void);
void td_autoplay_stop(int stop);
void td_autoplay_on_load(void);
