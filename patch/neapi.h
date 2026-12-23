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

enum { NE_OK = 0, NE_ERR, NE_NOWIFI, NE_NOCLOCK, NE_NOCERT, NE_CERT, NE_AUTH, NE_BLOCKED };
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
    NE_KIND_SCROBBLE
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
int ne_api_rows(int scope, const char *id, unsigned gen);
int ne_api_urls(const char *const *ids, int nids, int level, unsigned gen);
int ne_api_like(const char *id, int like, unsigned gen);
int ne_api_scrobble(const char *id, unsigned gen);
int ne_api_take(ne_result_t *out);
int ne_api_take_kind(int kind,
                     ne_result_t *out); /* playback takes URL/like results without stealing the pages' result queue */
int ne_api_step(void);
unsigned ne_auth_gen(void);
int ne_api_logged_in(void);
void ne_api_cancel_all(void);
