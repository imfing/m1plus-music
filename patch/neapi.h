/* NetEase Cloud Music API worker and session (patch/neapi.c; docs/modules/netease.md): one detached serial worker, an 8-slot job queue, cookie jar on the card, and the
 * async commands the pages poll with ne_api_take. Only the worker touches libcurl and pcjson; the UI timer owns each ne_result_t it takes. */
#pragma once
#include "covercache.h"
#include "neparse.h"

#define NE_API_HOST "https://interface.music.163.com"
#define NE_COOKIE_FILE CARD_DIR "/netease-cookie"
#define NE_COOKIE_IMPORT CARD_DIR "/netease-cookie-import.txt"
#define NE_JSON_MAX (2u << 20)
#define NE_BATCH 32
#define NE_LIST_MAX 1000

enum { NE_OK = 0, NE_ERR, NE_NOWIFI, NE_NOCLOCK, NE_NOCERT, NE_CERT, NE_AUTH, NE_BLOCKED, NE_NOLYRICS };
enum {
    NE_KIND_KEY = 1,
    NE_KIND_POLL,
    NE_KIND_VERIFY,
    NE_KIND_IMPORT,
    NE_KIND_LOGOUT,
    NE_KIND_ACCOUNT,
    NE_KIND_ROWS,
    NE_KIND_URLS,
    NE_KIND_LIKE,
    NE_KIND_SCROBBLE,
    NE_KIND_ACCOUNT_LOGIN,
    NE_KIND_LYRIC,
    NE_KIND_DL_URLS,
    NE_KIND_ALBUM_SUB,
    NE_KIND_ALBUM_UNSUB,
    NE_KIND_LIKES,
    NE_KIND_PLAYLIST_EDIT
};

typedef struct {
    int kind;
    unsigned gen;
    int code;
    int login_code;
    int vip;
    char unikey[64];
    char uid[NE_ID];
    char nick[96];
    ne_rows_t rows;
    ne_url_t *urls;
    int nurls;
    char song_id[NE_ID];
    int next_offset; /* paged row scopes: the offset of the next page */
    unsigned long long *likes; /* NE_KIND_LIKES: the account's liked song ids (allocated, freed with the result) */
    int nlikes;
} ne_result_t;

void ne_result_free(ne_result_t *r);

int ne_api_start(void);
int ne_api_guard(void);
int ne_api_key(unsigned gen);
int ne_api_poll_qr(const char *unikey, unsigned gen);
int ne_api_verify(unsigned gen);
int ne_api_import(unsigned gen);
int ne_api_logout(unsigned gen);
int ne_api_account(unsigned gen);
int ne_api_account_login(unsigned gen);
void ne_api_login_invalidate(void);
int ne_api_rows(int scope, const char *id, int offset, unsigned gen);
int ne_api_artists(int area, int type, int initial, int offset, unsigned gen);
int ne_api_urls(const char *const *ids, int nids, int level, unsigned gen);
int ne_api_dl_urls(const char *const *ids, int nids, int level, unsigned gen);
int ne_api_album_sub(const char *id, unsigned gen);
int ne_api_album_unsub(const char *id, unsigned gen);
/* Add (add != 0) or remove (add == 0) up to NE_BATCH song ids to/from one playlist (/api/playlist/manipulate/tracks). */
int ne_api_playlist_edit(const char *pid, int add, const char *const *ids, int nids, unsigned gen);
int ne_api_like(const char *id, int like, unsigned gen);
int ne_api_likes(const char *uid, unsigned gen);
int ne_api_scrobble(const char *id, unsigned gen);
int ne_api_lyric(const char *id, unsigned gen);
int ne_api_take(ne_result_t *out);
int ne_api_take_kind(int kind, ne_result_t *out); /* take the first result of one kind, leaving other results queued */
int ne_api_take_match(
    int kind, unsigned gen,
    ne_result_t *out); /* take the first result of kind and gen (gen 0: any); other results stay queued */
void ne_api_drop(int kind, unsigned gen); /* free queued results of kind and gen (gen 0: any) */
int ne_api_step(void);
unsigned ne_auth_gen(void);
int ne_api_logged_in(void);
void ne_api_cancel_all(void);
