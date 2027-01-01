/* TIDAL HTTPS, OAuth2, tidal.conf persistence and stream URL resolution (patch/tdnet.h; docs/modules/tidal.md).
 *
 * Reads Shanling's official TIDAL OAuth2 client_id / client_secret at runtime from pinned stock demo rodata
 * (TIDAL_CLIENT_ID / TIDAL_CLIENT_SECRET) and reads/writes /mnt/data/tidal.conf in stock's exact 0xa44-byte layout
 * so sessions are shared seamlessly with untouched stock TIDAL.
 */
#include "offsets.inc"
#include "stock.h"
#include "common.h"
#include "curlopts.h"
#include "net.h"
#include "netfile.h"
#include "sbnet.h"
#include "pccover.h"
#include "tdapi.h"
#include "tdnet.h"

/* Exact field offsets inside stock's 0xa44-byte /mnt/data/tidal.conf (verified in demo.dis). */
#define TDF_TOKEN_TYPE 0x116
#define TDF_ACCESS 0x122
#define TDF_REFRESH 0x522
#define TDF_SESSION 0x929
#define TDF_USER_ID 0x96c
#define TDF_COUNTRY 0x970
#define TDF_USERNAME 0x978
#define TDF_EMAIL 0x9b8
#define TDF_BIRTHDAY 0x9f8

#define TD_AUTH_DEV_URL "https://auth.tidal.com/v1/oauth2/device_authorization"
#define TD_AUTH_TOK_URL "https://auth.tidal.com/v1/oauth2/token"
#define TD_API_ROOT "https://api.tidal.com/"
#define TD_API_BASE TD_API_ROOT "v1"
#define TD_V2_HDR "x-tidal-client-version: 2026.9.15" /* v2 refuses a request without one; any version will do */

static unsigned tdn_u32(const unsigned char *b) {
    return (unsigned)b[0] | ((unsigned)b[1] << 8) | ((unsigned)b[2] << 16) | ((unsigned)b[3] << 24);
}

static void tdn_put32(unsigned char *b, unsigned v) {
    b[0] = (unsigned char)(v & 0xffu);
    b[1] = (unsigned char)((v >> 8) & 0xffu);
    b[2] = (unsigned char)((v >> 16) & 0xffu);
    b[3] = (unsigned char)((v >> 24) & 0xffu);
}

static void tdn_read_str(char *dst, unsigned cap, const unsigned char *buf, unsigned off, unsigned max) {
    unsigned i = 0;
    if (!cap) return;
    while (i + 1 < cap && i < max && buf[off + i]) dst[i] = (char)buf[off + i], ++i;
    dst[i] = 0;
}

static void tdn_write_str(unsigned char *buf, unsigned off, unsigned max, const char *src) {
    unsigned i = 0;
    if (!src) return;
    while (i + 1 < max && src[i]) buf[off + i] = (unsigned char)src[i], ++i;
    buf[off + i] = 0;
}

int tdn_conf_load(td_conf_t *out) {
    unsigned char *raw;
    int fd, n = 0;
    if (!out) return -1;
    memset(out, 0, sizeof *out);
    fd = open(TD_CONF_PATH, O_RDONLY, 0);
    if (fd < 0) return 0;
    raw = (unsigned char *)calloc(1, TD_CONF_SIZE);
    if (!raw) {
        close(fd);
        return -1;
    }
    while (n < TD_CONF_SIZE) {
        int r = read(fd, raw + n, (unsigned)(TD_CONF_SIZE - n));
        if (r <= 0) break;
        n += r;
    }
    close(fd);
    if (n == TD_CONF_SIZE) {
        tdn_read_str(out->token_type, sizeof out->token_type, raw, TDF_TOKEN_TYPE, 12);
        tdn_read_str(out->access_token, sizeof out->access_token, raw, TDF_ACCESS, TD_TOKEN);
        tdn_read_str(out->refresh_token, sizeof out->refresh_token, raw, TDF_REFRESH, TD_TOKEN);
        tdn_read_str(out->session_id, sizeof out->session_id, raw, TDF_SESSION, TD_SESSION);
        out->user_id = tdn_u32(raw + TDF_USER_ID);
        tdn_read_str(out->country_code, sizeof out->country_code, raw, TDF_COUNTRY, 8);
        tdn_read_str(out->username, sizeof out->username, raw, TDF_USERNAME, 64);
        tdn_read_str(out->email, sizeof out->email, raw, TDF_EMAIL, 64);
        tdn_read_str(out->birthday, sizeof out->birthday, raw, TDF_BIRTHDAY, 64);
        if (!out->token_type[0] && out->access_token[0]) td_str_copy(out->token_type, sizeof out->token_type, "Bearer");
    }
    memset(raw, 0, TD_CONF_SIZE);
    free(raw);
    return out->access_token[0] || out->refresh_token[0] ? 1 : 0;
}

int tdn_conf_save(const td_conf_t *in) {
    unsigned char *raw;
    int ok;
    if (!in) return -1;
    raw = (unsigned char *)calloc(1, TD_CONF_SIZE);
    if (!raw) return -1;
    tdn_write_str(raw, TDF_TOKEN_TYPE, 12, in->token_type[0] ? in->token_type : "Bearer");
    tdn_write_str(raw, TDF_ACCESS, TD_TOKEN, in->access_token);
    tdn_write_str(raw, TDF_REFRESH, TD_TOKEN, in->refresh_token);
    tdn_write_str(raw, TDF_SESSION, TD_SESSION, in->session_id);
    tdn_put32(raw + TDF_USER_ID, in->user_id);
    tdn_write_str(raw, TDF_COUNTRY, 8, in->country_code);
    tdn_write_str(raw, TDF_USERNAME, 64, in->username);
    tdn_write_str(raw, TDF_EMAIL, 64, in->email);
    tdn_write_str(raw, TDF_BIRTHDAY, 64, in->birthday);
    ok = m1_save_as(TD_CONF_PATH, TD_CONF_PATH ".tmp", 0600, raw, TD_CONF_SIZE);
    memset(raw, 0, TD_CONF_SIZE);
    free(raw);
    return ok ? 1 : -1;
}

int tdn_conf_clear(void) {
    unlink(TD_CONF_PATH ".tmp");
    if (unlink(TD_CONF_PATH) == 0) return 0;
    return access(TD_CONF_PATH, F_OK) != 0 ? 0 : -1;
}

const char *tda_quality_api(int q) {
    static const char *const names[TD_Q_COUNT] = {"LOW", "HIGH", "LOSSLESS", "HI_RES_LOSSLESS"};
    return q >= 0 && q < TD_Q_COUNT ? names[q] : "LOSSLESS";
}

int tdn_quality_load(void) {
    char buf[16];
    int q;
    memset(buf, 0, sizeof buf);
    if (toolsReadConfig(TD_CONFIG_INI, "SYSSET", "QUALITY", buf, (int)sizeof buf) >= 0 && buf[0] >= '0' &&
        buf[0] <= '3') {
        q = buf[0] - '0';
        *(volatile int *)TIDAL_QUALITY_VAL = q;
        return q;
    }
    q = *(volatile int *)TIDAL_QUALITY_VAL;
    if (q >= 0 && q < TD_Q_COUNT) return q;
    return TD_Q_LOSSLESS;
}

int tdn_quality_save(int q) {
    char buf[4];
    if (q < 0 || q >= TD_Q_COUNT) return -1;
    buf[0] = (char)('0' + q);
    buf[1] = 0;
    *(volatile int *)TIDAL_QUALITY_VAL = q;
    return toolsWriteConfig(TD_CONFIG_INI, "SYSSET", "QUALITY", buf) >= 0 ? 0 : -1;
}

typedef struct td_slist {
    const char *data;
    struct td_slist *next;
} td_slist_t;

static void tdn_slist_add(td_slist_t *nodes, int *cnt, int max, const char *line) {
    if (!line || !line[0] || *cnt >= max) return;
    nodes[*cnt].data = line;
    nodes[*cnt].next = (td_slist_t *)0;
    if (*cnt > 0) nodes[*cnt - 1].next = &nodes[*cnt];
    ++(*cnt);
}

typedef struct {
    char *out;
    unsigned cap;
} td_etag_ctx_t;

static unsigned tdn_etag_hdr(char *data, unsigned size, unsigned nmemb, void *user) {
    td_etag_ctx_t *ctx = (td_etag_ctx_t *)user;
    unsigned n = size * nmemb;
    if (ctx && ctx->out && ctx->cap > 1 && n > 5) {
        char a = data[0] | 32, b = data[1] | 32, c = data[2] | 32, d = data[3] | 32;
        if (a == 'e' && b == 't' && c == 'a' && d == 'g' && data[4] == ':') {
            unsigned i = 5, o = 0;
            while (i < n && (data[i] == ' ' || data[i] == '\t')) ++i;
            while (i < n && data[i] != '\r' && data[i] != '\n' && o + 1 < ctx->cap) ctx->out[o++] = data[i++];
            while (o > 0 && (ctx->out[o - 1] == ' ' || ctx->out[o - 1] == '\t')) --o;
            ctx->out[o] = 0;
        }
    }
    return n;
}

static int tdn_http_ex(const char *method, const char *url, const char *auth_hdr, const char *sess_hdr,
                       const char *extra_hdr, const char *post_body, char *etag_out, unsigned etag_cap,
                       sbn_sink_t *sink, long timeout_s) {
    net_req_t req;
    td_slist_t hdrs[5];
    td_etag_ctx_t ectx;
    int nh = 0;
    if (etag_out && etag_cap) etag_out[0] = 0;
    if (!url || !sink) return TD_NET;
    sbn_sink_reset(sink);
    memset(&req, 0, sizeof req);
    /* Non-GET requests (POST/DELETE) use a one-shot handle so libcurl never retries a mutation on keep-alive EOF. */
    req.conn = (!method && !post_body) ? sink->conn : (net_conn_t *)0;
    req.url = url;
    req.write = sbn_mem_write;
    req.wdata = sink;
    if (etag_out && etag_cap > 1) {
        ectx.out = etag_out, ectx.cap = etag_cap;
        req.header = tdn_etag_hdr, req.hdata = &ectx;
    }
    req.redirs = 4;
    req.connect_s = 10;
    req.total_s = (int)(timeout_s > 0 ? timeout_s : 15);
    req.flags = NET_HTTPS | NET_NODOWNGRADE;
    req.method = method;
    req.post_body = post_body;
    if (auth_hdr && auth_hdr[0]) tdn_slist_add(hdrs, &nh, 5, auth_hdr);
    if (sess_hdr && sess_hdr[0]) tdn_slist_add(hdrs, &nh, 5, sess_hdr);
    if (extra_hdr && extra_hdr[0]) tdn_slist_add(hdrs, &nh, 5, extra_hdr);
    if (post_body) tdn_slist_add(hdrs, &nh, 5, "Content-Type: application/x-www-form-urlencoded");
    if (nh > 0) req.headers = &hdrs[0];
    net_perform(&req);
    sink->curl_result = req.rc;
    sink->http_status = req.http;
    if (req.rc != CURLE_OK) return TD_NET;
    if (req.http == 401) return TD_UNAUTH;
    if (req.http == 404) return TD_NOTFOUND;
    if (req.http < 200 || req.http >= 300) return TD_NET;
    return TD_OK;
}

int tdn_http(const char *method, const char *url, const char *auth_hdr, const char *sess_hdr, const char *post_body,
             sbn_sink_t *sink, long timeout_s) {
    return tdn_http_ex(method, url, auth_hdr, sess_hdr, (const char *)0, post_body, (char *)0, 0, sink, timeout_s);
}

static const char *tdn_cid(void) { return (const char *)TIDAL_CLIENT_ID; }
static const char *tdn_csec(void) { return (const char *)TIDAL_CLIENT_SECRET; }

static void tdn_auth_hdr(const td_conf_t *c, char *out, unsigned cap) {
    snprintf(out, cap, "Authorization: %s %s", c->token_type[0] ? c->token_type : "Bearer", c->access_token);
}

static void tdn_sess_hdr(const td_conf_t *c, char *out, unsigned cap) {
    if (c->session_id[0])
        snprintf(out, cap, "X-Tidal-SessionId: %s", c->session_id);
    else
        out[0] = 0;
}

int tdn_device_auth(sbn_sink_t *sink, td_auth_dev_t *out) {
    char body[256];
    int r;
    if (!sink || !out) return TD_NET;
    snprintf(body, sizeof body, "client_id=%s&scope=r_usr+w_usr", tdn_cid());
    r = tdn_http("POST", TD_AUTH_DEV_URL, (const char *)0, (const char *)0, body, sink, 20);
    if (r != TD_OK) return r;
    return tdp_device_auth(sink->data, sink->used, out);
}

int tdn_fetch_session(td_conf_t *conf, sbn_sink_t *sink) {
    char ah[TD_TOKEN + 32];
    int r;
    if (!conf || !sink || !conf->access_token[0]) return TD_UNAUTH;
    tdn_auth_hdr(conf, ah, sizeof ah);
    r = tdn_http((const char *)0, TD_API_BASE "/sessions", ah, (const char *)0, (const char *)0, sink, 20);
    if (r != TD_OK) return r;
    return tdp_session(sink->data, sink->used, conf);
}

int tdn_poll_token(const char *device_code, sbn_sink_t *sink, td_conf_t *conf) {
    char body[640], err[64];
    int r, sub = 0;
    if (!device_code || !device_code[0] || !sink || !conf) return TD_NET;
    snprintf(body, sizeof body,
             "grant_type=urn:ietf:params:oauth:grant-type:device_code&client_id=%s&client_secret=%s&scope=r_usr+w_usr&"
             "device_code=%s",
             tdn_cid(), tdn_csec(), device_code);
    r = tdn_http("POST", TD_AUTH_TOK_URL, (const char *)0, (const char *)0, body, sink, 20);
    if (r == TD_OK) {
        r = tdp_token(sink->data, sink->used, conf, &sub, err, sizeof err);
        if (r != TD_OK) return r;
        if (!conf->session_id[0] || !conf->country_code[0] || !conf->user_id) tdn_fetch_session(conf, sink);
        if (!conf->country_code[0]) td_str_copy(conf->country_code, sizeof conf->country_code, "US");
        return TD_OK;
    }
    if (sink->curl_result == CURLE_OK && sink->http_status == 400 && sink->data && sink->used) {
        td_conf_t dummy;
        memset(&dummy, 0, sizeof dummy);
        tdp_token(sink->data, sink->used, &dummy, &sub, err, sizeof err);
        if (sub == 1002 || sbn_eq(err, sbn_len(err), "authorization_pending") || sbn_eq(err, sbn_len(err), "slow_down"))
            return TD_PENDING;
        if (sub == 1001 || sbn_eq(err, sbn_len(err), "expired_token")) return TD_EXPIRED;
    }
    return r;
}

int tdn_refresh_token(td_conf_t *conf, sbn_sink_t *sink) {
    char *body;
    char err[64];
    int r, sub = 0;
    if (!conf || !sink || !conf->refresh_token[0]) return TD_UNAUTH;
    body = (char *)calloc(1, 1536);
    if (!body) return TD_NOMEM;
    snprintf(body, 1536, "refresh_token=%s&client_id=%s&client_secret=%s&scope=r_usr+w_usr&grant_type=refresh_token",
             conf->refresh_token, tdn_cid(), tdn_csec());
    r = tdn_http("POST", TD_AUTH_TOK_URL, (const char *)0, (const char *)0, body, sink, 20);
    memset(body, 0, 1536);
    free(body);
    if (r != TD_OK) /* only an answer that refuses the token ends the session: a failure that may pass is asked again */
        return sink->curl_result == CURLE_OK && sink->http_status >= 400 && !net_http_passing(sink->http_status)
                   ? TD_UNAUTH
                   : r;
    r = tdp_token(sink->data, sink->used, conf, &sub, err, sizeof err);
    if (r != TD_OK) return r;
    if (!conf->session_id[0] || !conf->country_code[0] || !conf->user_id) tdn_fetch_session(conf, sink);
    if (!conf->country_code[0]) td_str_copy(conf->country_code, sizeof conf->country_code, "US");
    tdn_conf_save(conf);
    return TD_OK;
}

int tdn_logout(const td_conf_t *conf, sbn_sink_t *sink) {
    char ah[TD_TOKEN + 32], sh[TD_SESSION + 32];
    if (conf && conf->access_token[0] && sink) {
        tdn_auth_hdr(conf, ah, sizeof ah);
        tdn_sess_hdr(conf, sh, sizeof sh);
        tdn_http("POST", TD_API_BASE "/logout", ah, sh, "", sink, 10);
    }
    return tdn_conf_clear();
}

static int tdn_api_run(td_conf_t *conf, const char *method, const char *path_query, const char *post_body,
                       const char *if_none_match, char *etag_out, unsigned etag_cap, sbn_sink_t *sink, int *refreshed,
                       const m1_ctok_t *cancel) {
    char url[512], ah[TD_TOKEN + 32], sh[TD_SESSION + 32], inm[160];
    int r, v2;
    if (refreshed) *refreshed = 0;
    if (etag_out && etag_cap) etag_out[0] = 0;
    if (!conf || !path_query || !sink || !conf->access_token[0]) return TD_UNAUTH;
    v2 = sbn_prefix(path_query, "v2/");
    snprintf(url, sizeof url, "%s%s", v2 ? TD_API_ROOT : TD_API_BASE, path_query);
    tdn_auth_hdr(conf, ah, sizeof ah);
    tdn_sess_hdr(conf, sh, sizeof sh);
    if (if_none_match && if_none_match[0])
        snprintf(inm, sizeof inm, "If-None-Match: %s", if_none_match);
    else
        td_str_copy(inm, sizeof inm, v2 ? TD_V2_HDR : "");
    r = tdn_http_ex(method, url, ah, sh, inm[0] ? inm : (const char *)0, post_body, etag_out, etag_cap, sink, 15);
    if (r == TD_UNAUTH && conf->refresh_token[0]) {
        r = tdn_refresh_token(conf, sink);
        if (r == TD_OK) {
            if (refreshed) *refreshed = 1;
            if (m1_ctok_cancelled(cancel)) return TD_CANCELLED; /* (no TD_UNAUTH: the track was not refused) */
            tdn_auth_hdr(conf, ah, sizeof ah);
            tdn_sess_hdr(conf, sh, sizeof sh);
            r = tdn_http_ex(method, url, ah, sh, inm[0] ? inm : (const char *)0, post_body, etag_out, etag_cap, sink,
                            15);
        }
    }
    return r;
}

int tdn_api_ex(td_conf_t *conf, const char *method, const char *path_query, const char *post_body,
               const char *if_none_match, char *etag_out, unsigned etag_cap, sbn_sink_t *sink, int *refreshed) {
    return tdn_api_run(conf, method, path_query, post_body, if_none_match, etag_out, etag_cap, sink, refreshed,
                       (const m1_ctok_t *)0);
}

int tdn_api(td_conf_t *conf, const char *method, const char *path_query, const char *post_body, sbn_sink_t *sink,
            int *refreshed) {
    return tdn_api_ex(conf, method, path_query, post_body, (const char *)0, (char *)0, 0, sink, refreshed);
}

int tdn_playback_hires(td_conf_t *conf, const char *track_id, sbn_sink_t *sink, char *url_out, unsigned url_cap,
                       td_dash_t *dash_out, td_stream_info_t *info_out, int *refreshed, const m1_ctok_t *cancel) {
    char path[192], mime[64];
    int r;
    if (url_out && url_cap) url_out[0] = 0;
    if (dash_out) memset(dash_out, 0, sizeof *dash_out);
    if (info_out) memset(info_out, 0, sizeof *info_out);
    if (!conf || !track_id || !track_id[0] || !sink) return TD_PARSE;
    snprintf(
        path, sizeof path,
        "/tracks/%s/playbackinfopostpaywall?playbackmode=STREAM&assetpresentation=FULL&audioquality=HI_RES_LOSSLESS",
        track_id);
    r = tdn_api_run(conf, (const char *)0, path, (const char *)0, (const char *)0, (char *)0, 0, sink, refreshed,
                    cancel);
    if (r != TD_OK) return r;
    if (url_out && url_cap &&
        tdp_playback_info(sink->data, sink->used, url_out, url_cap, mime, sizeof mime, info_out) == TD_OK)
        return 1;
    if (dash_out && tdp_playback_dash(sink->data, sink->used, dash_out, info_out) == TD_OK) return 2;
    return TD_NONBTS;
}

int tdn_playback_info(td_conf_t *conf, const char *track_id, int quality, sbn_sink_t *sink, char *url_out,
                      unsigned url_cap, td_stream_info_t *info_out, int *refreshed, const m1_ctok_t *cancel) {
    char path[192], mime[64];
    int r, q = quality >= 0 && quality < TD_Q_COUNT ? quality : TD_Q_LOSSLESS;
    if (info_out) memset(info_out, 0, sizeof *info_out);
    if (!conf || !track_id || !track_id[0] || !sink || !url_out || !url_cap) return TD_PARSE;
    if (refreshed) *refreshed = 0;
    for (;;) {
        int renewed = 0;
        snprintf(path, sizeof path,
                 "/tracks/%s/playbackinfopostpaywall?playbackmode=STREAM&assetpresentation=FULL&audioquality=%s",
                 track_id, tda_quality_api(q));
        r = tdn_api_run(conf, (const char *)0, path, (const char *)0, (const char *)0, (char *)0, 0, sink, &renewed,
                        cancel);
        if (renewed && refreshed) *refreshed = 1;
        /* A 401 after renewal applies to this track. Keep session and temporary errors distinct. */
        if ((r == TD_UNAUTH && renewed) || (r == TD_NET && sink->curl_result == CURLE_OK && sink->http_status >= 400 &&
                                            sink->http_status < 500 && !net_http_passing(sink->http_status)))
            return TD_NOTFOUND;
        if (r != TD_OK) return r;
        r = tdp_playback_info(sink->data, sink->used, url_out, url_cap, mime, sizeof mime, info_out);
        if (r != TD_NONBTS || q <= TD_Q_LOSSLESS || m1_ctok_cancelled(cancel)) return r;
        q = TD_Q_LOSSLESS; /* Hi-Res DASH: retry once for a direct FLAC stream. */
    }
}

int tdn_playback_url(td_conf_t *conf, const char *track_id, int quality, sbn_sink_t *sink, char *url_out,
                     unsigned url_cap, int *refreshed) {
    return tdn_playback_info(conf, track_id, quality, sink, url_out, url_cap, (td_stream_info_t *)0, refreshed,
                             (const m1_ctok_t *)0);
}

int tdn_download_cover(const char *url, const char *final_path, sbn_sink_t *sink) {
    char tmp[128];
    int r, fd, ok;
    if (!url || !final_path || !sink) return -1;
    r = tdn_http((const char *)0, url, (const char *)0, (const char *)0, (const char *)0, sink, 15);
    if (r != TD_OK || !sink->data || sink->used < 64) return -1;
    snprintf(tmp, sizeof tmp, "%s.part", final_path);
    fd = open(tmp, O_WRONLY | O_CREAT | O_TRUNC, 0644);
    if (fd < 0) return -1;
    ok = m1_write_all(fd, sink->data, sink->used);
    if (close(fd) != 0) ok = 0;
    if (ok) pv_colour(tmp, sink->data, sink->used, TD_COVER_PX);
    if (ok && rename(tmp, final_path) == 0) return 1;
    unlink(tmp);
    return -1;
}

/* File sizes go through 32-bit off_t. No limit on the whole transfer: a stall ends it (low_limit, low_time). */
#define TDN_AUDIO_CAP 0x7fffffffu
#define TDN_WBUF (128u * 1024u) /* batch small curl writes into larger SD card writes */

typedef struct {
    net_file_t f;
    net_req_t *req;
    const m1_ctok_t *cancel;
    tdn_prog_fn prog;
    void *prog_user;
    int last_pct;
    int checked_hdr, refused; /* refused: the server did not go on from `at` */
    unsigned char head[42];
    unsigned head_n;
    long long at, total; /* resumed: the bytes on the card already, and the whole file's size */
    net_head_t hd;
    char *wbuf;
    unsigned wlen;
} td_dl_ctx_t;

void tdn_part_drop(tdn_part_t *part) {
    if (part->tmp[0]) unlink(part->tmp);
    memset(part, 0, sizeof *part);
}

/* The .part file for tmp: at its end with *at set when part describes it, else new and empty. part is cleared; the
 * caller fills it again if the transfer is cut off. */
static int tdn_part_open(const char *tmp, tdn_part_t *part, unsigned segs, long long *at) {
    int fd;
    *at = 0;
    if (part && part->tmp[0]) {
        if (!strcmp(part->tmp, tmp) && part->segs == segs && (fd = open(tmp, O_RDWR, 0)) >= 0) {
            if (lseek(fd, 0, 2) == (long)part->bytes) {
                *at = part->bytes;
                part->tmp[0] = 0;
                return fd;
            }
            close(fd);
        }
        tdn_part_drop(part);
    }
    return open(tmp, O_WRONLY | O_CREAT | O_TRUNC, 0644);
}

static unsigned tdn_audio_header(char *data, unsigned size, unsigned nmemb, void *user) {
    (void)net_head_line(&((td_dl_ctx_t *)user)->hd, data, size * nmemb);
    return size * nmemb;
}

static int tdn_audio_flush(td_dl_ctx_t *ctx) {
    unsigned n = ctx->wlen;
    if (!n) return 1;
    ctx->wlen = 0;
    return net_file_write(&ctx->f, ctx->wbuf, n) == n;
}

static unsigned tdn_audio_write(char *data, unsigned size, unsigned nmemb, void *user) {
    td_dl_ctx_t *ctx = (td_dl_ctx_t *)user;
    unsigned n = size * nmemb;
    if (!n) return 0;
    if (m1_ctok_cancelled(ctx->cancel)) return 0;
    if (!ctx->checked_hdr) {
        long st = net_status(ctx->req);
        if (st >= 300 && st < 400) return n; /* redirect body: wait for the target response headers */
        ctx->checked_hdr = 1;
        if ((st && (st < 200 || st >= 300)) || net_text_type(net_type(ctx->req))) {
            ctx->f.why = NET_W_RESPONSE;
            return 0;
        }
        if (ctx->at && (!net_head_resumes(&ctx->hd, ctx->at) || ctx->hd.range_total != ctx->total)) {
            ctx->refused = 1;
            return 0;
        }
    }
    if (ctx->head_n < sizeof ctx->head) {
        unsigned take = sizeof ctx->head - ctx->head_n;
        if (take > n) take = n;
        memcpy(ctx->head + ctx->head_n, data, take);
        ctx->head_n += take;
    }
    if (!ctx->wbuf) return net_file_write(&ctx->f, data, n);
    {
        unsigned left = n;
        const char *p = data;
        while (left > 0) {
            unsigned room = TDN_WBUF - ctx->wlen;
            unsigned take = left < room ? left : room;
            memcpy(ctx->wbuf + ctx->wlen, p, take);
            ctx->wlen += take, p += take, left -= take;
            if (ctx->wlen == TDN_WBUF && !tdn_audio_flush(ctx)) return 0;
        }
    }
    return n;
}

static int tdn_audio_xfer(void *user, long long dltotal, long long dlnow, long long ultotal, long long ulnow) {
    td_dl_ctx_t *ctx = (td_dl_ctx_t *)user;
    (void)ultotal, (void)ulnow;
    if (m1_ctok_cancelled(ctx->cancel) || get_wifisignal() <= 0 || !m1_card_mounted()) return 1;
    if (ctx->prog && dltotal > 0) {
        int pct = (int)(((ctx->at + dlnow) * 100) / (ctx->at + dltotal));
        if (pct > 100) pct = 100;
        if (pct < 0) pct = 0;
        if (pct != ctx->last_pct) {
            ctx->last_pct = pct;
            ctx->prog(pct, ctx->prog_user);
        }
    }
    return 0;
}

int tdn_download_audio_prog(const char *url, const char *final_path, const char *dir, const m1_ctok_t *cancel,
                            tdn_prog_fn prog, void *prog_user, tdn_part_t *part, net_conn_t *conn) {
    char tmp[160], range[32];
    td_dl_ctx_t ctx;
    net_req_t req;
    long long at, total = part ? part->total : 0;
    int rc, ok, good, aborted, is_flac;
    unsigned flen;
    if (!url || !final_path || !dir || !m1_card_mounted()) return -1;
    if (m1_ctok_cancelled(cancel)) return 0;
    if (net_room(dir, 16384u) != NET_W_NONE) return -1;
    flen = (unsigned)strlen(final_path);
    is_flac = flen >= 5u && !strcmp(final_path + flen - 5u, ".flac");
    snprintf(tmp, sizeof tmp, "%s.part", final_path);
    memset(&ctx, 0, sizeof ctx);
    ctx.f.fd = tdn_part_open(tmp, part, 0, &at);
    if (ctx.f.fd < 0) return -1;
    if (at) {
        if (lseek(ctx.f.fd, 0, 0) == 0 && read(ctx.f.fd, ctx.head, sizeof ctx.head) == (int)sizeof ctx.head)
            ctx.head_n = sizeof ctx.head;
        (void)lseek(ctx.f.fd, 0, 2);
        ctx.at = ctx.f.written = ctx.f.checked = at;
        ctx.total = total;
    }
    ctx.f.cap = TDN_AUDIO_CAP;
    ctx.f.room = dir;
    ctx.req = &req;
    ctx.cancel = cancel;
    ctx.prog = prog;
    ctx.prog_user = prog_user;
    ctx.last_pct = -1;
    ctx.wbuf = (char *)calloc(1, TDN_WBUF);
    memset(&req, 0, sizeof req);
    req.conn = conn;
    req.url = url;
    req.write = tdn_audio_write, req.wdata = &ctx;
    req.header = tdn_audio_header, req.hdata = &ctx;
    req.xfer = tdn_audio_xfer, req.xdata = &ctx;
    req.redirs = 5, req.connect_s = 10;
    req.low_limit = 4096, req.low_time = 15;
    /* TIDAL audio CDN URLs can be plain http:// (e.g. lgf.audio.tidal.com); NET_NODOWNGRADE still protects https://. */
    req.flags = NET_NODOWNGRADE | NET_FAIL | NET_IDENTITY;
    if (at) {
        snprintf(range, sizeof range, "%u-", (unsigned)at);
        req.range = range;
    }
    rc = net_perform(&req);
    if (!ctx.f.why) (void)tdn_audio_flush(&ctx);
    free(ctx.wbuf), ctx.wbuf = (char *)0;
    aborted = m1_ctok_cancelled(cancel) || rc == CURLE_ABORTED_BY_CALLBACK;
    good = ctx.f.written >= 4096 && !ctx.f.why && tdp_audio_header_ok(ctx.head, ctx.head_n, is_flac);
    ok = good && rc == CURLE_OK && req.http >= 200 && req.http < 300 && !aborted &&
         (!at || (req.http == 206 && ctx.f.written == total)) && (req.length <= 0 || ctx.f.written == at + req.length);
    if (ok) {
        if (net_file_close(&ctx.f) && net_publish(tmp, final_path, dir)) return 1;
        unlink(tmp);
        return -1;
    }
    if (ctx.f.fd >= 0) close(ctx.f.fd);
    if (at && !aborted && (ctx.refused || req.http == 416)) { /* another file than the one begun: once more from 0 */
        unlink(tmp);
        return tdn_download_audio_prog(url, final_path, dir, cancel, prog, prog_user, part, conn);
    }
    if (!at) total = req.length;
    if (part && good && total > ctx.f.written) {
        td_str_copy(part->tmp, sizeof part->tmp, tmp);
        part->bytes = ctx.f.written, part->total = total;
        part->segs = part->next_seg = 0;
    } else
        unlink(tmp);
    return aborted ? 0 : -1;
}

int tdn_download_audio(const char *url, const char *final_path, const char *dir, const m1_ctok_t *cancel) {
    return tdn_download_audio_prog(url, final_path, dir, cancel, (tdn_prog_fn)0, (void *)0, (tdn_part_t *)0,
                                   (net_conn_t *)0);
}

static int tdn_dash_seg_url(const char *tmpl, unsigned num, char *out, unsigned cap) {
    const char *p = tmpl;
    unsigned o = 0;
    while (*p) {
        if (sbn_prefix(p, "$Number$")) {
            char nb[16];
            int n = snprintf(nb, sizeof nb, "%u", num);
            if (n <= 0 || o + (unsigned)n >= cap) return 0;
            memcpy(out + o, nb, (unsigned)n);
            o += (unsigned)n;
            p += 8;
        } else {
            if (o + 1 >= cap) return 0;
            out[o++] = *p++;
        }
    }
    out[o] = 0;
    return o > 0;
}

static int tdn_fetch_seg(const char *url, sbn_sink_t *sink, const m1_ctok_t *cancel) {
    net_req_t req;
    td_dl_ctx_t ctx;
    int rc;
    sbn_sink_reset(sink);
    memset(&ctx, 0, sizeof ctx);
    ctx.cancel = cancel;
    memset(&req, 0, sizeof req);
    req.conn = sink->conn;
    req.url = url;
    req.write = sbn_mem_write, req.wdata = sink;
    req.xfer = tdn_audio_xfer, req.xdata = &ctx;
    req.redirs = 4, req.connect_s = 10;
    req.low_limit = 4096, req.low_time = 15;
    /* TIDAL audio CDN URLs can be plain http:// (e.g. lgf.audio.tidal.com); NET_NODOWNGRADE still protects https://. */
    req.flags = NET_NODOWNGRADE | NET_FAIL | NET_IDENTITY;
    rc = net_perform(&req);
    if (m1_ctok_cancelled(cancel)) return 0;
    if (rc == CURLE_ABORTED_BY_CALLBACK) return 0;
    return rc == CURLE_OK && req.http >= 200 && req.http < 300 && sink->data && sink->used > 0 ? 1 : -1;
}

int tdn_download_dash_flac(const td_dash_t *dash, const char *final_path, const char *dir, const m1_ctok_t *cancel,
                           tdn_prog_fn prog, void *prog_user, tdn_part_t *part, net_conn_t *conn) {
    char tmp[160], url[TD_URL];
    unsigned char hdr[512];
    sbn_sink_t *seg;
    net_conn_t local_conn;
    net_file_t f;
    long long at;
    unsigned i, first = part ? part->next_seg : 0, moff = 0, msz = 0;
    int r = 1, hlen, ok = 1, bad = 0;
    if (!dash || !dash->init_url[0] || !dash->media_url[0] || !dash->seg_count || !final_path || !dir ||
        !m1_card_mounted())
        return -1;
    if (m1_ctok_cancelled(cancel)) return 0;
    if (net_room(dir, 16384u) != NET_W_NONE) return -1;
    seg = (sbn_sink_t *)calloc(1, sizeof *seg);
    if (!seg) return -1;
    local_conn.h = (void *)0;
    seg->conn = conn ? conn : &local_conn;
    snprintf(tmp, sizeof tmp, "%s.part", final_path);
    memset(&f, 0, sizeof f);
    f.fd = tdn_part_open(tmp, part, dash->seg_count, &at);
    f.cap = TDN_AUDIO_CAP;
    f.room = dir;
    f.written = f.checked = at;
    if (f.fd < 0)
        ok = 0, r = -1;
    else if (!at) {
        first = 0;
        r = tdn_fetch_seg(dash->init_url, seg, cancel);
        hlen = r == 1 ? tdp_mp4_dfla((const unsigned char *)seg->data, seg->used, hdr, sizeof hdr) : 0;
        if (r != 1)
            ok = 0, bad = 1;
        else if (hlen < 42 || net_file_write(&f, (const char *)hdr, (unsigned)hlen) != (unsigned)hlen)
            ok = 0, bad = 1, r = -1;
    }
    for (i = first; ok && i < dash->seg_count; ++i) {
        if (m1_ctok_cancelled(cancel) || get_wifisignal() <= 0 || !m1_card_mounted()) {
            ok = 0;
            r = 0;
            break;
        }
        if (!tdn_dash_seg_url(dash->media_url, dash->start_num + i, url, sizeof url)) {
            ok = 0;
            r = -1;
            break;
        }
        r = tdn_fetch_seg(url, seg, cancel);
        if (r != 1) {
            ok = 0;
            break;
        }
        if (!tdp_mp4_mdat((const unsigned char *)seg->data, seg->used, &moff, &msz) || !msz ||
            net_file_write(&f, seg->data + moff, msz) != msz) {
            ok = 0, bad = 1;
            r = -1;
            break;
        }
        if (prog) prog((int)(((i + 1u) * 100u) / dash->seg_count), prog_user);
        sbn_sink_trim(seg, 65536u);
    }
    net_conn_close(&local_conn);
    sbn_sink_free(seg);
    free(seg);
    if (ok) { /* (an abort after the last segment has nothing left to stop) */
        if (net_file_close(&f) && net_publish(tmp, final_path, dir)) return 1;
        unlink(tmp);
        return -1;
    }
    if (f.fd >= 0) close(f.fd);
    if (part && !bad && i > 0 && f.fd >= 0) {
        td_str_copy(part->tmp, sizeof part->tmp, tmp);
        part->bytes = f.written, part->total = 0;
        part->segs = dash->seg_count, part->next_seg = i;
    } else
        unlink(tmp);
    return m1_ctok_cancelled(cancel) || r == 0 ? 0 : -1;
}
