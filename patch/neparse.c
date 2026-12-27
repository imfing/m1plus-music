/* NetEase Cloud Music pure helpers (patch/neparse.h, docs/modules/netease.md): bounded pcjson snapshots of the API answers, the cookie jar and its Set-Cookie/import parsers.
 * No network, stock calls or UI; every read is bounded by the given text length and every write by the target size. */
#include "offsets.inc"
#include "stock.h"
#include "pcjson.h"
#include "utf8.h"
#include "neparse.h"

static void ne_copy(char *dst, unsigned cap, const char *src, unsigned len) {
    if (!cap) return;
    if (!src) len = 0;
    if (len >= cap) len = cap - 1;
    if (len) memcpy(dst, src, len);
    dst[len] = 0;
}

static int ne_memcmp(const void *a, const void *b, unsigned n) {
    const unsigned char *x = (const unsigned char *)a, *y = (const unsigned char *)b;
    for (unsigned i = 0; i < n; ++i)
        if (x[i] != y[i]) return (int)x[i] - (int)y[i];
    return 0;
}

static int ne_same(const char *a, const char *b) {
    unsigned i = 0;
    if (!a || !b) return 0;
    while (a[i] && a[i] == b[i]) ++i;
    return a[i] == b[i];
}

static unsigned ne_len(const char *s) {
    unsigned n = 0;
    if (s)
        while (s[n]) ++n;
    return n;
}

/* The span of a member: kind (pj_span's PJ_M_*), raw value bytes and length. */
static int ne_span(const char *j, unsigned n, const char *key, const char **val, unsigned *len) {
    return pj_span(j, n, key, (char *)0, 0, val, len);
}

/* A field into dst as a decoded string; "" when missing or not a string. */
static int ne_str(const char *j, unsigned n, const char *key, char *dst, unsigned cap) {
    if (!cap) return 0;
    int k = pj_member(j, n, key, dst, cap);
    if (k != PJ_M_STRING) dst[0] = 0;
    return k == PJ_M_STRING;
}

/* A boolean member into *out; 1 when present as true/false, 0 when missing or another kind. */
static int ne_bool_member(const char *j, unsigned n, const char *key, int *out) {
    const char *v;
    unsigned l;
    int k = ne_span(j, n, key, &v, &l);
    if (k == PJ_M_TRUE) {
        *out = 1;
        return 1;
    }
    if (k == PJ_M_FALSE) {
        *out = 0;
        return 1;
    }
    return 0;
}

int ne_scope_paged(int scope) {
    return scope == NE_SCOPE_PLAYLISTS || scope == NE_SCOPE_ALBUMS || scope == NE_SCOPE_DJ_SUB ||
           scope == NE_SCOPE_DJ_HOT || scope == NE_SCOPE_DJ_PROGRAMS || scope == NE_SCOPE_ARTISTS ||
           scope == NE_SCOPE_ARTIST_ALBUMS || scope == NE_SCOPE_SEARCH || scope == NE_SCOPE_SEARCH_PLAYLISTS ||
           scope == NE_SCOPE_SEARCH_ALBUMS || scope == NE_SCOPE_SEARCH_ARTISTS;
}

/* A id-like field: a JSON string decoded, or a number's exact digits as text. Keeps ids beyond 32/53 bits. */
static int ne_id(const char *j, unsigned n, const char *key, char *dst, unsigned cap) {
    const char *v;
    unsigned len;
    if (!cap) return 0;
    dst[0] = 0;
    int k = ne_span(j, n, key, &v, &len);
    if (k == PJ_M_NONE) return 0;
    if (k == PJ_M_STRING) return ne_str(j, n, key, dst, cap) && dst[0] != 0;
    if (k != PJ_M_OTHER || !v || !len) return 0;
    unsigned i = 0;
    while (i < len && (v[i] == ' ' || v[i] == '\t' || v[i] == '\n' || v[i] == '\r')) ++i;
    if (i < len && v[i] == '-') ++i;
    unsigned st = i;
    while (i < len && v[i] >= '0' && v[i] <= '9') ++i;
    if (i == st) return 0;
    ne_copy(dst, cap, v + st, i - st);
    return dst[0] != 0;
}

/* A numeric field as an unsigned (digits only; absent/other tokens 0). */
static unsigned ne_uint(const char *j, unsigned n, const char *key) {
    const char *v;
    unsigned len;
    if (ne_span(j, n, key, &v, &len) != PJ_M_OTHER || !v || !len) return 0;
    unsigned i = 0;
    while (i < len && (v[i] == ' ' || v[i] == '\t' || v[i] == '\n' || v[i] == '\r')) ++i;
    unsigned long long x = 0;
    if (i < len && v[i] == '-') return 0;
    unsigned st = i;
    while (i < len && v[i] >= '0' && v[i] <= '9') {
        if (x < 0xffffffffull) x = x * 10 + (unsigned)(v[i] - '0');
        ++i;
    }
    return i == st ? 0 : x > 0xffffffffull ? 0xffffffffu : (unsigned)x;
}

/* A signed numeric field; 1 when present and a whole integer token. */
#define NE_INT_MAX 2147483647L

static int ne_int_take(const char *s, unsigned n, long *out) {
    unsigned i = 0, st;
    int neg = 0;
    long x = 0;
    while (i < n && (s[i] == ' ' || s[i] == '\t' || s[i] == '\n' || s[i] == '\r')) ++i;
    if (i < n && s[i] == '-') neg = 1, ++i;
    st = i;
    while (i < n && s[i] >= '0' && s[i] <= '9') {
        unsigned d = (unsigned)(s[i++] - '0');
        if (x > (NE_INT_MAX - (long)d) / 10)
            x = NE_INT_MAX;
        else
            x = x * 10 + (long)d;
    }
    if (i == st) return 0;
    while (i < n && (s[i] == ' ' || s[i] == '\t' || s[i] == '\n' || s[i] == '\r')) ++i;
    if (i != n) return 0;
    *out = neg ? -x : x;
    return 1;
}

static int ne_int(const char *j, unsigned n, const char *key, long *out) {
    const char *v;
    unsigned len;
    *out = 0;
    int k = ne_span(j, n, key, &v, &len);
    if (k == PJ_M_NONE || !v || !len) return 0;
    if (k == PJ_M_STRING) {
        char tmp[32];
        if (!ne_str(j, n, key, tmp, sizeof tmp)) return 0;
        return ne_int_take(tmp, ne_len(tmp), out);
    }
    if (k != PJ_M_OTHER) return 0;
    return ne_int_take(v, len, out);
}

/* A field whose value is a non-null object or value (freeTrialInfo). */
static int ne_non_null(const char *j, unsigned n, const char *key) {
    const char *v;
    unsigned len;
    int k = ne_span(j, n, key, &v, &len);
    if (k == PJ_M_NONE) return 0;
    if (k == PJ_M_OTHER && v && len == 4 && v[0] == 'n' && v[1] == 'u' && v[2] == 'l' && v[3] == 'l') return 0;
    return 1;
}

/* An object member: *val / *len its raw text, 1 when it is an object. */
static int ne_obj(const char *j, unsigned n, const char *key, const char **val, unsigned *len) {
    const char *v;
    unsigned l;
    int k = ne_span(j, n, key, &v, &l);
    if (k != PJ_M_OTHER || !v || !l || v[0] != '{') return 0;
    *val = v;
    *len = l;
    return 1;
}

/* An array member of the object (or of outer when outer is not NULL): *val / *len its raw text. */
static int ne_arr(const char *j, unsigned n, const char *key, const char **val, unsigned *len) {
    const char *v;
    unsigned l;
    int k = ne_span(j, n, key, &v, &l);
    if (k != PJ_M_OTHER || !v || !l || v[0] != '[') return 0;
    *val = v;
    *len = l;
    return 1;
}

static int ne_arr_in(const char *j, unsigned n, const char *outer, const char *key, const char **val, unsigned *len) {
    const char *ov;
    unsigned ol;
    if (!ne_obj(j, n, outer, &ov, &ol)) return 0;
    return ne_arr(ov, ol, key, val, len);
}

static void ne_u2s(unsigned v, char *out, unsigned cap) {
    char tmp[16];
    int i = 0;
    if (!v) {
        ne_copy(out, cap, "0", 1);
        return;
    }
    while (v && i < (int)sizeof tmp) tmp[i++] = (char)('0' + v % 10), v /= 10;
    char rev[16];
    for (int j = 0; j < i; ++j) rev[j] = tmp[i - 1 - j];
    ne_copy(out, cap, rev, (unsigned)i);
}

static void ne_append(char *dst, unsigned cap, const char *src, unsigned slen) {
    unsigned n = ne_len(dst);
    if (n + 1 >= cap) return;
    unsigned room = cap - 1 - n;
    if (slen > room) slen = room;
    if (slen) memcpy(dst + n, src, slen);
    dst[n + slen] = 0;
}

static void ne_artists(const char *o, unsigned ol, char *out, unsigned cap) {
    out[0] = 0;
    static const char *const keys[2] = {"ar", "artists"};
    for (int k = 0; k < 2; ++k) {
        const char *arr;
        unsigned al;
        if (!ne_arr(o, ol, keys[k], &arr, &al)) continue;
        unsigned at = 0;
        const char *ev;
        unsigned el;
        while (pj_next(arr, al, &at, &ev, &el)) {
            char name[NE_SUB];
            if (ne_str(ev, el, "name", name, sizeof name) && name[0]) {
                if (out[0]) ne_append(out, cap, ", ", 2);
                ne_append(out, cap, name, ne_len(name));
            }
        }
        if (out[0]) return;
    }
    ne_str(o, ol, "artist", out, cap);
}

static int ne_cover_url(const char *o, unsigned ol, const char *key, char *dst, unsigned cap);
static int ne_url_ok(const char *url, unsigned len);

/* A song object (daily songs, playlist tracks, recent, album tracks, song details). */
static int ne_song_row(const char *o, unsigned ol, ne_row_t *r) {
    memset(r, 0, sizeof *r);
    r->kind = NE_ROW_SONG;
    if (!ne_id(o, ol, "id", r->id, sizeof r->id)) return 0;
    ne_str(o, ol, "name", r->title, sizeof r->title);
    if (!r->title[0]) ne_str(o, ol, "title", r->title, sizeof r->title);
    ne_artists(o, ol, r->sub, sizeof r->sub);
    const char *al;
    unsigned all;
    if (ne_obj(o, ol, "al", &al, &all) || ne_obj(o, ol, "album", &al, &all)) {
        ne_str(al, all, "name", r->album, sizeof r->album);
        ne_cover_url(al, all, "picUrl", r->art, sizeof r->art);
    }
    if (!r->art[0]) ne_cover_url(o, ol, "coverUrl", r->art, sizeof r->art);
    r->duration_ms = ne_uint(o, ol, "dt");
    if (!r->duration_ms) r->duration_ms = ne_uint(o, ol, "duration");
    unsigned fee = ne_uint(o, ol, "fee");
    if (fee == 1 || fee == 4) r->flags |= NE_BADGE_VIP;
    if (ne_non_null(o, ol, "freeTrialInfo")) r->flags |= NE_BADGE_TRIAL;
    return 1;
}

/* A bounded non-negative count: absent, negative, malformed or overflowing values become 0. */
static unsigned ne_count(const char *o, unsigned ol, const char *key) {
    const char *v;
    unsigned len;
    if (ne_span(o, ol, key, &v, &len) != PJ_M_OTHER || !v || !len) return 0;
    unsigned i = 0;
    while (i < len && (v[i] == ' ' || v[i] == '\t' || v[i] == '\n' || v[i] == '\r')) ++i;
    if (i < len && v[i] == '-') return 0;
    unsigned st = i;
    unsigned long long x = 0;
    while (i < len && v[i] >= '0' && v[i] <= '9') {
        unsigned d = (unsigned)(v[i++] - '0');
        if (x > (0xffffffffull - d) / 10) return 0;
        x = x * 10 + d;
    }
    while (i < len && (v[i] == ' ' || v[i] == '\t' || v[i] == '\n' || v[i] == '\r')) ++i;
    return i == len && i > st ? (unsigned)x : 0;
}

/* A cover URL member: http(s) only, controls/userinfo/unsafe characters refused, plain HTTP upgraded to https. */
static int ne_cover_url(const char *o, unsigned ol, const char *key, char *dst, unsigned cap) {
    const char *v;
    unsigned vl;
    if (ne_span(o, ol, key, &v, &vl) != PJ_M_STRING) return 0;
    unsigned raw = vl >= 2 ? vl - 2 : 0;
    if (raw >= NE_URL_MAX) return 0;
    char u[NE_URL_MAX];
    if (pj_member(o, ol, key, u, sizeof u) != PJ_M_STRING) return 0;
    unsigned n = ne_len(u);
    int https;
    if (n >= 8 && (u[4] | 32) == 's' && u[5] == ':' && u[6] == '/' && u[7] == '/')
        https = 1;
    else if (n >= 7 && u[4] == ':' && u[5] == '/' && u[6] == '/')
        https = 0;
    else
        return 0;
    if ((u[0] | 32) != 'h' || (u[1] | 32) != 't' || (u[2] | 32) != 't' || (u[3] | 32) != 'p') return 0;
    unsigned hs = https ? 8 : 7, he = hs;
    while (he < n && u[he] != '/' && u[he] != '?') {
        if (u[he] == '@' || u[he] == ':') return 0;
        ++he;
    }
    if (he == hs) return 0;
    for (unsigned i = 0; i < n; ++i) {
        unsigned char c = (unsigned char)u[i];
        if (c < 0x20 || c == 0x7f || c == ' ' || c == '"' || c == '<' || c == '>' || c == '\\' || c == '^' ||
            c == '`' || c == '|' || c == '{' || c == '}' || c == '#')
            return 0;
    }
    char tmp[NE_URL_MAX];
    unsigned tl;
    if (https) {
        if (n >= NE_URL_MAX) return 0;
        ne_copy(tmp, sizeof tmp, u, n);
        tl = n;
    } else {
        unsigned rest = n - 7;
        if (rest + 9 > NE_URL_MAX || rest + 9 > cap) return 0;
        memcpy(tmp, "https://", 8);
        memcpy(tmp + 8, u + 7, rest);
        tmp[8 + rest] = 0;
        tl = 8 + rest;
    }
    if (!ne_url_ok(tmp, tl)) return 0;
    if (tl + 1 > cap) return 0;
    ne_copy(dst, cap, tmp, tl);
    return 1;
}

/* A cover URL member bounded to cap and NE_URL_MAX, with plain-HTTP NetEase URLs upgraded to https. */
static int ne_secure_art(const char *o, unsigned ol, const char *key, char *dst, unsigned cap) {
    const char *v;
    unsigned vl;
    if (ne_span(o, ol, key, &v, &vl) != PJ_M_STRING) return 0;
    unsigned raw = vl >= 2 ? vl - 2 : 0;
    if (raw >= NE_URL_MAX) return 0;
    char u[NE_URL_MAX];
    if (pj_member(o, ol, key, u, sizeof u) != PJ_M_STRING) return 0;
    unsigned n = ne_len(u), skip;
    if (n >= 8 && (u[4] | 32) == 's' && u[5] == ':' && u[6] == '/' && u[7] == '/')
        skip = 8;
    else if (n >= 7 && u[4] == ':' && u[5] == '/' && u[6] == '/')
        skip = 7;
    else
        return 0;
    if ((u[0] | 32) != 'h' || (u[1] | 32) != 't' || (u[2] | 32) != 't' || (u[3] | 32) != 'p') return 0;
    unsigned rest = n - skip;
    if (!rest || rest >= NE_URL_MAX - 8 || rest + 9 > cap) return 0;
    char tmp[NE_URL_MAX];
    memcpy(tmp, "https://", 8);
    memcpy(tmp + 8, u + skip, rest);
    tmp[8 + rest] = 0;
    if (!ne_url_ok(tmp, 8 + rest)) return 0;
    ne_copy(dst, cap, tmp, 8 + rest);
    return 1;
}

/* One decoded string of alias[] (wrapped as an object so pcjson decodes escapes). */
static int ne_alias_value(const char *ev, unsigned el, char *dst, unsigned cap) {
    if (!ev || el < 2 || el > NE_ART || cap < 2) return 0;
    char obj[NE_ART + 8];
    memcpy(obj, "{\"a\":", 5);
    memcpy(obj + 5, ev, el);
    obj[5 + el] = '}';
    return pj_member(obj, el + 6, "a", dst, cap) == PJ_M_STRING;
}

static int ne_artist_row(const char *o, unsigned ol, ne_row_t *r) {
    memset(r, 0, sizeof *r);
    r->kind = NE_ROW_ARTIST;
    if (!ne_id(o, ol, "id", r->id, sizeof r->id)) return 0;
    ne_str(o, ol, "name", r->title, sizeof r->title);
    const char *arr;
    unsigned al;
    if (ne_arr(o, ol, "alias", &arr, &al)) {
        unsigned at = 0;
        const char *ev;
        unsigned el;
        while (pj_next(arr, al, &at, &ev, &el)) {
            char alias[NE_SUB];
            if (!ne_alias_value(ev, el, alias, sizeof alias) || !alias[0]) continue;
            if (r->sub[0]) ne_append(r->sub, sizeof r->sub, ", ", 2);
            ne_append(r->sub, sizeof r->sub, alias, ne_len(alias));
        }
    }
    if (!ne_secure_art(o, ol, "img1v1Url", r->art, sizeof r->art))
        ne_secure_art(o, ol, "picUrl", r->art, sizeof r->art);
    return 1;
}

/* A chart object from /api/toplist list[]: id/name/frequency/cover as a playlist row. */
static int ne_chart_row(const char *o, unsigned ol, ne_row_t *r) {
    memset(r, 0, sizeof *r);
    r->kind = NE_ROW_PLAYLIST;
    if (!ne_id(o, ol, "id", r->id, sizeof r->id)) return 0;
    if (!ne_str(o, ol, "name", r->title, sizeof r->title) || !r->title[0]) return 0;
    ne_str(o, ol, "updateFrequency", r->sub, sizeof r->sub);
    ne_secure_art(o, ol, "coverImgUrl", r->art, sizeof r->art);
    r->play_count = ne_count(o, ol, "playCount");
    r->track_count = ne_count(o, ol, "trackCount");
    return 1;
}

static int ne_playlist_row(const char *o, unsigned ol, ne_row_t *r, int personalized, const char *uid) {
    memset(r, 0, sizeof *r);
    r->kind = NE_ROW_PLAYLIST;
    if (!ne_id(o, ol, "id", r->id, sizeof r->id)) return 0;
    ne_str(o, ol, "name", r->title, sizeof r->title);
    ne_str(o, ol, "copywriter", r->sub, sizeof r->sub);
    r->track_count = ne_count(o, ol, "trackCount");
    r->play_count = ne_count(o, ol, "playCount");
    if (!r->sub[0] && r->track_count) ne_u2s(r->track_count, r->sub, sizeof r->sub);
    ne_cover_url(o, ol, "picUrl", r->art, sizeof r->art);
    if (personalized) return 1;
    unsigned st = ne_uint(o, ol, "specialType");
    const char *v;
    unsigned len;
    int subscribed = 0;
    if (ne_span(o, ol, "subscribed", &v, &len) != PJ_M_NONE && v && len == 4 && v[0] == 't' && v[1] == 'r' &&
        v[2] == 'u' && v[3] == 'e')
        subscribed = 1;
    char owner[NE_ID];
    owner[0] = 0;
    int has_uid = uid && uid[0];
    if (has_uid) ne_id(o, ol, "userId", owner, sizeof owner);
    int mine = has_uid && owner[0] && ne_same(owner, uid);
    if (st == 5)
        r->flags |= NE_ROW_LIKED | NE_ROW_OWNED;
    else if (subscribed && (!has_uid || !mine))
        r->flags |= NE_ROW_SUBSCRIBED;
    else
        r->flags |= NE_ROW_OWNED;
    return 1;
}

/* A playlist search result: creator nickname (or the track count fallback) as sub, coverImgUrl/picUrl cover. */
static int ne_search_playlist_row(const char *o, unsigned ol, ne_row_t *r) {
    memset(r, 0, sizeof *r);
    r->kind = NE_ROW_PLAYLIST;
    if (!ne_id(o, ol, "id", r->id, sizeof r->id)) return 0;
    ne_str(o, ol, "name", r->title, sizeof r->title);
    const char *cr;
    unsigned crl;
    if (ne_obj(o, ol, "creator", &cr, &crl)) ne_str(cr, crl, "nickname", r->sub, sizeof r->sub);
    r->track_count = ne_count(o, ol, "trackCount");
    r->play_count = ne_count(o, ol, "playCount");
    if (!r->sub[0] && r->track_count) ne_u2s(r->track_count, r->sub, sizeof r->sub);
    if (!ne_cover_url(o, ol, "coverImgUrl", r->art, sizeof r->art))
        ne_cover_url(o, ol, "picUrl", r->art, sizeof r->art);
    return 1;
}

static int ne_release_year(const char *o, unsigned ol);

static int ne_album_row(const char *o, unsigned ol, ne_row_t *r) {
    memset(r, 0, sizeof *r);
    r->kind = NE_ROW_ALBUM;
    if (!ne_id(o, ol, "id", r->id, sizeof r->id)) return 0;
    ne_str(o, ol, "name", r->title, sizeof r->title);
    const char *ar;
    unsigned arol;
    if (ne_obj(o, ol, "artist", &ar, &arol)) {
        ne_str(ar, arol, "name", r->sub, sizeof r->sub);
        ne_cover_url(ar, arol, "picUrl", r->art, sizeof r->art);
    } else {
        const char *arr;
        unsigned al;
        if (ne_arr(o, ol, "artists", &arr, &al)) {
            unsigned at = 0;
            const char *ev;
            unsigned el;
            if (pj_next(arr, al, &at, &ev, &el)) {
                ne_str(ev, el, "name", r->sub, sizeof r->sub);
                ne_cover_url(ev, el, "picUrl", r->art, sizeof r->art);
            }
        }
    }
    if (!r->art[0] && !ne_cover_url(o, ol, "picUrl", r->art, sizeof r->art))
        ne_cover_url(o, ol, "coverImgUrl", r->art, sizeof r->art);
    r->play_count = ne_count(o, ol, "playCount");
    r->year = (unsigned)ne_release_year(o, ol);
    return 1;
}

/* The 4-digit release year from a publishTime millisecond epoch; 0 when absent, malformed or outside 1000..2999. */
static int ne_release_year(const char *o, unsigned ol) {
    const char *v;
    unsigned vl;
    if (ne_span(o, ol, "publishTime", &v, &vl) != PJ_M_OTHER || !v || !vl) return 0;
    unsigned i = 0, st;
    while (i < vl && (v[i] == ' ' || v[i] == '\t' || v[i] == '\n' || v[i] == '\r')) ++i;
    st = i;
    unsigned days = 0, rem = 0;
    int nonzero = 0;
    while (i < vl && v[i] >= '0' && v[i] <= '9') {
        unsigned d = (unsigned)(v[i++] - '0');
        if (d) nonzero = 1;
        rem = rem * 10 + d;
        unsigned q = rem / 86400000u;
        rem -= q * 86400000u;
        if (days > 40000) return 0;
        days = days * 10 + q;
    }
    if (i == st) return 0;
    while (i < vl && (v[i] == ' ' || v[i] == '\t' || v[i] == '\n' || v[i] == '\r')) ++i;
    if (i != vl || !nonzero || days > 400000) return 0;
    unsigned z = days + 719468;
    unsigned era = z / 146097;
    unsigned doe = z - era * 146097;
    unsigned yoe = (doe - doe / 1460 + doe / 36524 - doe / 146096) / 365;
    int y = (int)yoe + (int)era * 400;
    unsigned doy = doe - (365 * yoe + yoe / 4 - yoe / 100);
    unsigned mp = (5 * doy + 2) / 153;
    y += mp >= 10;
    return y >= 1000 && y <= 2999 ? y : 0;
}

/* Artist albums carry the release year in sub instead of the (redundant) artist name. */
static int ne_artist_album_row(const char *o, unsigned ol, ne_row_t *r) {
    if (!ne_album_row(o, ol, r)) return 0;
    r->sub[0] = 0;
    if (r->year) ne_u2s(r->year, r->sub, sizeof r->sub);
    return 1;
}

static int ne_podcast_row(const char *o, unsigned ol, ne_row_t *r) {
    memset(r, 0, sizeof *r);
    r->kind = NE_ROW_PODCAST;
    if (!ne_id(o, ol, "id", r->id, sizeof r->id)) return 0;
    ne_str(o, ol, "name", r->title, sizeof r->title);
    const char *dj;
    unsigned djol;
    if (ne_obj(o, ol, "dj", &dj, &djol)) ne_str(dj, djol, "nickname", r->sub, sizeof r->sub);
    if (!r->sub[0]) ne_str(o, ol, "category", r->sub, sizeof r->sub);
    ne_cover_url(o, ol, "picUrl", r->art, sizeof r->art);
    return 1;
}

static int ne_program_row(const char *o, unsigned ol, ne_row_t *r) {
    memset(r, 0, sizeof *r);
    r->kind = NE_ROW_PROGRAM;
    const char *ms;
    unsigned mslen;
    if (!ne_id(o, ol, "mainTrackId", r->id, sizeof r->id) || ne_same(r->id, "0")) {
        if (!ne_obj(o, ol, "mainSong", &ms, &mslen) || !ne_id(ms, mslen, "id", r->id, sizeof r->id) ||
            ne_same(r->id, "0"))
            return 0;
    }
    ne_str(o, ol, "name", r->title, sizeof r->title);
    const char *rd;
    unsigned rdlen;
    if (ne_obj(o, ol, "radio", &rd, &rdlen)) {
        ne_str(rd, rdlen, "name", r->sub, sizeof r->sub);
        ne_cover_url(rd, rdlen, "picUrl", r->art, sizeof r->art);
    }
    if (!r->sub[0]) {
        const char *dj;
        unsigned djol;
        if (ne_obj(o, ol, "dj", &dj, &djol)) ne_str(dj, djol, "nickname", r->sub, sizeof r->sub);
    }
    char cv[NE_ART];
    if (ne_cover_url(o, ol, "coverUrl", cv, sizeof cv) && cv[0]) ne_copy(r->art, sizeof r->art, cv, ne_len(cv));
    r->duration_ms = ne_uint(o, ol, "duration");
    return 1;
}

typedef struct {
    ne_rows_t *out;
    int cap;
    const char *uid;
    int raw;
} ne_acc_t;

static int ne_add(ne_acc_t *a, const ne_row_t *r) {
    ne_rows_t *o = a->out;
    if (o->n >= NE_ROWS_MAX) {
        o->truncated = 1;
        return 0;
    }
    if (o->n >= a->cap) {
        int ncap = a->cap ? a->cap * 2 : 16;
        if (ncap > NE_ROWS_MAX) ncap = NE_ROWS_MAX;
        ne_row_t *nv = (ne_row_t *)calloc((unsigned)ncap, sizeof *nv);
        if (!nv) return -1;
        if (o->v && o->n) memcpy(nv, o->v, (unsigned)o->n * sizeof *nv);
        if (o->v) free(o->v);
        o->v = nv;
        a->cap = ncap;
    }
    o->v[o->n++] = *r;
    return 1;
}

static int ne_has_id(const ne_rows_t *o, const char *id) {
    for (int i = 0; i < o->n; ++i)
        if (ne_same(o->v[i].id, id)) return 1;
    return 0;
}

static int ne_parse_array(int scope, const char *arr, unsigned al, ne_acc_t *a) {
    unsigned at = 0;
    const char *ev;
    unsigned el;
    while (pj_next(arr, al, &at, &ev, &el)) {
        ++a->raw;
        ne_row_t r;
        int ok = 0;
        if (scope == NE_SCOPE_RECOMMEND || scope == NE_SCOPE_PLAYLIST_TRACKS || scope == NE_SCOPE_ALBUM_TRACKS ||
            scope == NE_SCOPE_SONG_DETAILS || scope == NE_SCOPE_ARTIST_SONGS || scope == NE_SCOPE_SEARCH)
            ok = ne_song_row(ev, el, &r);
        else if (scope == NE_SCOPE_PERSONALIZED || scope == NE_SCOPE_PLAYLISTS)
            ok = ne_playlist_row(ev, el, &r, scope == NE_SCOPE_PERSONALIZED, a->uid);
        else if (scope == NE_SCOPE_SEARCH_PLAYLISTS)
            ok = ne_search_playlist_row(ev, el, &r);
        else if (scope == NE_SCOPE_ALBUMS)
            ok = ne_album_row(ev, el, &r);
        else if (scope == NE_SCOPE_SEARCH_ALBUMS)
            ok = ne_album_row(ev, el, &r);
        else if (scope == NE_SCOPE_ARTIST_ALBUMS)
            ok = ne_artist_album_row(ev, el, &r);
        else if (scope == NE_SCOPE_DJ_SUB || scope == NE_SCOPE_DJ_HOT)
            ok = ne_podcast_row(ev, el, &r);
        else if (scope == NE_SCOPE_DJ_PROGRAMS)
            ok = ne_program_row(ev, el, &r);
        else if (scope == NE_SCOPE_TOPLIST)
            ok = ne_chart_row(ev, el, &r);
        else if (scope == NE_SCOPE_ARTISTS || scope == NE_SCOPE_SEARCH_ARTISTS)
            ok = ne_artist_row(ev, el, &r);
        if (!ok) continue;
        if (ne_add(a, &r) < 0) return 0;
    }
    return 1;
}

static int ne_recent_loop(const char *arr, unsigned al, ne_acc_t *a) {
    unsigned at = 0;
    const char *ev;
    unsigned el;
    while (pj_next(arr, al, &at, &ev, &el)) {
        const char *so = ev;
        unsigned sol = el;
        const char *dn;
        unsigned dl;
        if (ne_obj(ev, el, "data", &dn, &dl)) so = dn, sol = dl;
        ne_row_t r;
        if (!ne_song_row(so, sol, &r)) continue;
        if (ne_has_id(a->out, r.id)) continue;
        if (ne_add(a, &r) < 0) return -1;
    }
    return 1;
}

void ne_rows_free(ne_rows_t *r) {
    if (!r) return;
    if (r->v) free(r->v);
    r->v = (ne_row_t *)0;
    r->n = 0;
    r->truncated = 0;
    r->more = -1;
    r->raw_n = 0;
}

int ne_parse_login_code(const char *j, unsigned n) {
    long code;
    if (!j || !ne_int(j, n, "code", &code)) return -1;
    return (int)code;
}

int ne_parse_qr_key(const char *j, unsigned n, char *unikey, unsigned cap) {
    if (!j || !unikey || !cap) return 0;
    unikey[0] = 0;
    const char *v;
    unsigned len;
    if (ne_span(j, n, "unikey", &v, &len) != PJ_M_STRING) return 0;
    char tmp[256];
    if (pj_member(j, n, "unikey", tmp, sizeof tmp) != PJ_M_STRING) return 0;
    unsigned tl = ne_len(tmp);
    if (!tl || tl >= 128 || tl >= cap) return 0;
    ne_copy(unikey, cap, tmp, tl);
    return 1;
}

int ne_parse_account(const char *j, unsigned n, char *uid, unsigned cap, char *nick, unsigned ncap, int *vip) {
    if (!j || !uid || !cap || !nick || !ncap || !vip) return 0;
    uid[0] = 0;
    nick[0] = 0;
    *vip = 0;
    long code;
    if (ne_int(j, n, "code", &code) && code != 200) return 0;
    const char *pr;
    unsigned prl;
    if (!ne_obj(j, n, "profile", &pr, &prl)) return 0;
    if (!ne_id(pr, prl, "userId", uid, cap) || !uid[0]) {
        const char *ac;
        unsigned acl;
        if (ne_obj(j, n, "account", &ac, &acl)) ne_id(ac, acl, "id", uid, cap);
    }
    if (!uid[0]) return 0;
    ne_str(pr, prl, "nickname", nick, ncap);
    *vip = ne_uint(pr, prl, "vipType") > 0 ? 1 : 0;
    return 1;
}

int ne_parse_ids(const char *j, unsigned n, char ids[][NE_ID], int max, int *count) {
    if (!j || !ids || !count || max <= 0) return 0;
    *count = 0;
    const char *pl;
    unsigned pll;
    const char *src = j;
    unsigned sl = n;
    if (ne_obj(j, n, "playlist", &pl, &pll)) src = pl, sl = pll;
    const char *arr;
    unsigned al;
    if (!ne_arr(src, sl, "trackIds", &arr, &al)) return 0;
    unsigned at = 0;
    const char *ev;
    unsigned el;
    while (pj_next(arr, al, &at, &ev, &el)) {
        if (*count >= max) break;
        if (ne_id(ev, el, "id", ids[*count], NE_ID)) ++*count;
    }
    return 1;
}

int ne_parse_likes(const char *j, unsigned n, unsigned long long *ids, int max) {
    if (!j || !ids || max < 0) return -1;
    const char *arr;
    unsigned al;
    if (!ne_arr(j, n, "ids", &arr, &al)) return -1;
    unsigned at = 0;
    const char *ev;
    unsigned el;
    int count = 0;
    while (pj_next(arr, al, &at, &ev, &el)) {
        if (count >= max) break;
        unsigned i = 0;
        while (i < el && (ev[i] == ' ' || ev[i] == '\t' || ev[i] == '\n' || ev[i] == '\r')) ++i;
        unsigned e = el;
        while (e > i && (ev[e - 1] == ' ' || ev[e - 1] == '\t' || ev[e - 1] == '\n' || ev[e - 1] == '\r')) --e;
        if (i < e && ev[i] == '"') {
            if (e - i < 2 || ev[e - 1] != '"') continue;
            ++i;
            --e;
        }
        if (i >= e) continue;
        unsigned d = i;
        while (d < e && ev[d] >= '0' && ev[d] <= '9') ++d;
        if (d != e) continue;
        while (i < e && ev[i] == '0') ++i;
        if (i >= e) continue;
        unsigned sig = e - i;
        int over = sig > 20;
        if (sig == 20) {
            static const char umax[] = "18446744073709551615";
            for (unsigned k = 0; k < 20; ++k) {
                if (ev[i + k] != umax[k]) {
                    if (ev[i + k] > umax[k]) over = 1;
                    break;
                }
            }
        }
        if (over) continue;
        unsigned long long x = 0;
        for (; i < e; ++i) x = x * 10 + (unsigned)(ev[i] - '0');
        if (!x || x == ~0ULL) continue; /* 0 and UINT64_MAX (the set's tombstone) are not usable ids */
        int dup = 0;
        for (int k = 0; k < count; ++k)
            if (ids[k] == x) {
                dup = 1;
                break;
            }
        if (!dup) ids[count++] = x;
    }
    return count;
}

int ne_parse_rows_uid(int scope, const char *j, unsigned n, ne_rows_t *out, const char *uid) {
    if (!out) return 0;
    out->v = (ne_row_t *)0;
    out->n = 0;
    out->truncated = 0;
    out->more = -1;
    out->raw_n = 0;
    if (!j) return 0;
    ne_acc_t a = {out, 0, uid, 0};
    const char *arr;
    unsigned al;
    int ok = 0;
    if (scope == NE_SCOPE_PERSONALIZED) {
        if (ne_arr(j, n, "result", &arr, &al)) ok = ne_parse_array(scope, arr, al, &a) > 0;
    } else if (scope == NE_SCOPE_RECOMMEND) {
        if (ne_arr_in(j, n, "data", "dailySongs", &arr, &al)) ok = ne_parse_array(scope, arr, al, &a) > 0;
    } else if (scope == NE_SCOPE_PLAYLISTS) {
        if (ne_arr(j, n, "playlist", &arr, &al)) {
            ok = ne_parse_array(scope, arr, al, &a) > 0;
            /* the specialType 5 liked list is first in the created list */
            for (int i = 0; i < out->n; ++i)
                if (out->v[i].flags & NE_ROW_LIKED) {
                    if (i) {
                        ne_row_t tmp = out->v[i];
                        for (int k = i; k > 0; --k) out->v[k] = out->v[k - 1];
                        out->v[0] = tmp;
                    }
                    break;
                }
        }
    } else if (scope == NE_SCOPE_PLAYLIST_TRACKS) {
        const char *pl;
        unsigned pll;
        if (ne_obj(j, n, "playlist", &pl, &pll)) {
            unsigned tc = ne_uint(pl, pll, "trackCount");
            if (tc > NE_ROWS_MAX) out->truncated = 1;
            if (ne_arr(pl, pll, "tracks", &arr, &al))
                ok = ne_parse_array(scope, arr, al, &a) > 0;
            else if (ne_arr(pl, pll, "songs", &arr, &al))
                ok = ne_parse_array(scope, arr, al, &a) > 0;
        }
    } else if (scope == NE_SCOPE_RECENT) {
        const char *list;
        unsigned ll;
        if (ne_arr_in(j, n, "data", "list", &list, &ll)) ok = ne_recent_loop(list, ll, &a) > 0;
    } else if (scope == NE_SCOPE_ALBUMS) {
        if (ne_arr(j, n, "data", &arr, &al)) ok = ne_parse_array(scope, arr, al, &a) > 0;
    } else if (scope == NE_SCOPE_ALBUM_TRACKS) {
        if (ne_arr(j, n, "songs", &arr, &al))
            ok = ne_parse_array(scope, arr, al, &a) > 0;
        else if (ne_arr_in(j, n, "album", "songs", &arr, &al))
            ok = ne_parse_array(scope, arr, al, &a) > 0;
    } else if (scope == NE_SCOPE_DJ_SUB || scope == NE_SCOPE_DJ_HOT) {
        if (ne_arr(j, n, "djRadios", &arr, &al)) ok = ne_parse_array(scope, arr, al, &a) > 0;
    } else if (scope == NE_SCOPE_DJ_PROGRAMS) {
        if (ne_arr(j, n, "programs", &arr, &al)) ok = ne_parse_array(scope, arr, al, &a) > 0;
    } else if (scope == NE_SCOPE_SONG_DETAILS) {
        if (ne_arr(j, n, "songs", &arr, &al)) ok = ne_parse_array(scope, arr, al, &a) > 0;
    } else if (scope == NE_SCOPE_TOPLIST) {
        if (ne_arr(j, n, "list", &arr, &al)) ok = ne_parse_array(scope, arr, al, &a) > 0;
    } else if (scope == NE_SCOPE_ARTISTS) {
        if (ne_arr(j, n, "artists", &arr, &al)) ok = ne_parse_array(scope, arr, al, &a) > 0;
    } else if (scope == NE_SCOPE_ARTIST_SONGS) {
        if (ne_arr(j, n, "hotSongs", &arr, &al)) ok = ne_parse_array(scope, arr, al, &a) > 0;
    } else if (scope == NE_SCOPE_ARTIST_ALBUMS) {
        if (ne_arr(j, n, "hotAlbums", &arr, &al)) ok = ne_parse_array(scope, arr, al, &a) > 0;
    } else if (scope == NE_SCOPE_SEARCH || scope == NE_SCOPE_SEARCH_PLAYLISTS || scope == NE_SCOPE_SEARCH_ALBUMS ||
               scope == NE_SCOPE_SEARCH_ARTISTS) {
        const char *res;
        unsigned rl;
        const char *key = scope == NE_SCOPE_SEARCH             ? "songs"
                          : scope == NE_SCOPE_SEARCH_PLAYLISTS ? "playlists"
                          : scope == NE_SCOPE_SEARCH_ALBUMS    ? "albums"
                                                               : "artists";
        if (ne_obj(j, n, "result", &res, &rl) && ne_arr(res, rl, key, &arr, &al))
            ok = ne_parse_array(scope, arr, al, &a) > 0;
    }
    if (!ok) {
        ne_rows_free(out);
        return 0;
    }
    if (ne_scope_paged(scope)) {
        out->raw_n = a.raw;
        int m;
        int search = scope == NE_SCOPE_SEARCH || scope == NE_SCOPE_SEARCH_PLAYLISTS ||
                     scope == NE_SCOPE_SEARCH_ALBUMS || scope == NE_SCOPE_SEARCH_ARTISTS;
        if (search) {
            const char *res;
            unsigned rl;
            if (ne_obj(j, n, "result", &res, &rl) &&
                (ne_bool_member(res, rl, "hasMore", &m) || ne_bool_member(res, rl, "more", &m)))
                out->more = m;
        } else if (ne_bool_member(j, n, "hasMore", &m) || ne_bool_member(j, n, "more", &m))
            out->more = m;
    }
    return 1;
}

int ne_parse_rows(int scope, const char *j, unsigned n, ne_rows_t *out) {
    return ne_parse_rows_uid(scope, j, n, out, (const char *)0);
}

static int ne_host_ok(const char *h, unsigned len) {
    static const char *const suffixes[] = {"music.126.net", "music.163.com", "126.net",
                                           "163.com",       "netease.com",   (const char *)0};
    if (!len || len > 128) return 0;
    for (unsigned i = 0; i < len; ++i) {
        unsigned char c = (unsigned char)h[i];
        if (!((c >= 'a' && c <= 'z') || (c >= 'A' && c <= 'Z') || (c >= '0' && c <= '9') || c == '-' || c == '.'))
            return 0;
        if (i == 0 && (c == '-' || c == '.')) return 0;
        if (i + 1 == len && (c == '-' || c == '.')) return 0;
    }
    for (int s = 0; suffixes[s]; ++s) {
        unsigned sl = ne_len(suffixes[s]);
        if (len < sl) continue;
        int same = 1;
        for (unsigned i = 0; i < sl; ++i)
            if ((h[len - sl + i] | 32) != (suffixes[s][i] | 32)) {
                same = 0;
                break;
            }
        if (same && (len == sl || h[len - sl - 1] == '.')) return 1;
    }
    return 0;
}

static int ne_url_ok(const char *url, unsigned len) {
    if (!url || !len || len >= NE_URL_MAX) return 0;
    int https = len >= 8 && (url[4] | 32) == 's';
    unsigned need = https ? 8u : 7u;
    if (len < need || (url[0] | 32) != 'h' || (url[1] | 32) != 't' || (url[2] | 32) != 't' || (url[3] | 32) != 'p')
        return 0;
    if (!https && url[4] != ':') return 0;
    if (https && (url[4] | 32) != 's') return 0;
    unsigned colon = https ? 5u : 4u;
    if (url[colon] != ':' || url[colon + 1] != '/' || url[colon + 2] != '/') return 0;
    for (unsigned i = 0; i < len; ++i) {
        unsigned char c = (unsigned char)url[i];
        if (c < 0x20 || c == 0x7f || c == ' ' || c == '"' || c == '<' || c == '>' || c == '\\' || c == '^' ||
            c == '`' || c == '|' || c == '{' || c == '}' || c == '#')
            return 0;
    }
    unsigned hs = need, he = hs;
    while (he < len && url[he] != '/' && url[he] != '?') {
        if (url[he] == '@' || url[he] == ':') return 0;
        ++he;
    }
    return ne_host_ok(url + hs, he - hs);
}

int ne_parse_urls(const char *j, unsigned n, ne_url_t *out, int max) {
    if (!j || !out || max <= 0) return -1;
    const char *arr;
    unsigned al;
    if (!ne_arr(j, n, "data", &arr, &al)) return -1;
    unsigned at = 0;
    const char *ev;
    unsigned el;
    int count = 0;
    while (pj_next(arr, al, &at, &ev, &el)) {
        if (count >= max) break;
        ne_url_t *u = &out[count];
        memset(u, 0, sizeof *u);
        ne_id(ev, el, "id", u->id, sizeof u->id);
        const char *v;
        unsigned vl;
        int k = ne_span(ev, el, "url", &v, &vl);
        if (k == PJ_M_STRING) {
            /* reject an over-long URL before pj_member cuts it silently */
            unsigned raw = vl >= 2 ? vl - 2 : 0;
            if (raw < NE_URL_MAX)
                pj_member(ev, el, "url", u->url, sizeof u->url);
            else
                u->url[0] = 0;
        }
        ne_str(ev, el, "level", u->level, sizeof u->level);
        ne_str(ev, el, "type", u->type, sizeof u->type);
        u->br = ne_uint(ev, el, "br");
        u->sr = ne_uint(ev, el, "sr");
        u->size = ne_uint(ev, el, "size");
        u->expi_sec = ne_uint(ev, el, "expi");
        if (!u->expi_sec) u->expi_sec = 1200;
        u->trial = (unsigned char)(ne_non_null(ev, el, "freeTrialInfo") ? 1 : 0);
        long code;
        int has_code = ne_int(ev, el, "code", &code);
        u->valid = (unsigned char)((ne_url_ok(u->url, ne_len(u->url)) && (!has_code || code == 200)) ? 1 : 0);
        ++count;
    }
    return count;
}

int ne_parse_lyric(const char *j, unsigned n, char *out, unsigned cap) {
    if (!j || !out || !cap) return -1;
    out[0] = 0;
    const char *lv;
    unsigned ll = 0;
    int lk = ne_span(j, n, "lrc", &lv, &ll);
    if (lk == PJ_M_NONE) {
        char tiny[8];
        return pj_member(j, n, "code", tiny, sizeof tiny) == PJ_M_NONE ? -1 : 0;
    }
    if (lk != PJ_M_OTHER || !lv || !ll) return -1;
    if (ll == 4 && lv[0] == 'n' && lv[1] == 'u' && lv[2] == 'l' && lv[3] == 'l') return 0;
    if (lv[0] != '{') return -1;
    int k = pj_member_nl(lv, ll, "lyric", out, cap);
    if (k == PJ_M_NONE) return 0;
    if (k != PJ_M_STRING) return -1;
    unsigned len = ne_len(out), i = 0;
    while (i < len && (out[i] == ' ' || out[i] == '\t' || out[i] == '\r' || out[i] == '\n')) ++i;
    return i < len ? (int)len : 0;
}

/* --------------------------------------------------------------------------- cookie jar */

static const char *const ne_cookie_keys[] = {"MUSIC_U",   "__csrf",    "MUSIC_A", "MUSIC_A_T",    "MUSIC_R_T",
                                             "MUSIC_R_U", "MUSIC_SNS", "NMTID",   (const char *)0};

static int ne_cookie_key_ok(const char *key, unsigned n) {
    for (int i = 0; ne_cookie_keys[i]; ++i) {
        unsigned l = ne_len(ne_cookie_keys[i]);
        if (l == n) {
            unsigned j = 0;
            while (j < l && key[j] == ne_cookie_keys[i][j]) ++j;
            if (j == l) return 1;
        }
    }
    return 0;
}

static int ne_has_ctl(const char *s, unsigned n) {
    for (unsigned i = 0; i < n; ++i)
        if ((unsigned char)s[i] < 0x20 || (unsigned char)s[i] == 0x7f) return 1;
    return 0;
}

/* Key/value bounds of the exact key in jar (or none). */
static int ne_jar_find(const char *jar, const char *key, unsigned kl, unsigned *vs, unsigned *ve) {
    unsigned n = ne_len(jar), i = 0;
    while (i < n) {
        while (i < n && (jar[i] == ';' || jar[i] == ' ')) ++i;
        unsigned ks = i;
        while (i < n && jar[i] != '=' && jar[i] != ';') ++i;
        unsigned ke = i;
        while (ke > ks && jar[ke - 1] == ' ') --ke;
        if (i < n && jar[i] == '=') {
            unsigned s = ++i;
            while (i < n && jar[i] != ';') ++i;
            if (ke - ks == kl && !ne_memcmp(jar + ks, key, kl)) {
                unsigned e = i;
                while (e > s && jar[e - 1] == ' ') --e;
                *vs = s;
                *ve = e;
                return 1;
            }
        }
        while (i < n && jar[i] != ';') ++i;
    }
    return 0;
}

int ne_cookie_merge(char *jar, unsigned cap, const char *line) {
    if (!jar || !cap || !line) return 0;
    const char *p = line;
    unsigned n = ne_len(line);
    while (n && (p[n - 1] == '\r' || p[n - 1] == '\n' || p[n - 1] == ' ' || p[n - 1] == '\t')) --n;
    if (n >= 11) {
        static const char sc[] = "set-cookie:";
        unsigned i = 0;
        while (i < 11 && (p[i] | 32) == sc[i]) ++i;
        if (i == 11) {
            p += 11;
            n -= 11;
            while (n && (*p == ' ' || *p == '\t')) ++p, --n;
        }
    }
    if (!n || ne_has_ctl(p, n)) return 0;
    const char *semi = 0;
    for (unsigned i = 0; i < n; ++i)
        if (p[i] == ';') {
            semi = p + i;
            break;
        }
    unsigned pair = semi ? (unsigned)(semi - p) : n;
    const char *eq = 0;
    for (unsigned i = 0; i < pair; ++i)
        if (p[i] == '=') {
            eq = p + i;
            break;
        }
    if (!eq) return 0;
    const char *ks = p, *ke = eq;
    while (ks < ke && (*ks == ' ' || *ks == '\t')) ++ks;
    while (ke > ks && (ke[-1] == ' ' || ke[-1] == '\t')) --ke;
    const char *vs = eq + 1, *ve = p + pair;
    while (vs < ve && (*vs == ' ' || *vs == '\t')) ++vs;
    while (ve > vs && (ve[-1] == ' ' || ve[-1] == '\t')) --ve;
    unsigned kl = (unsigned)(ke - ks), vl = (unsigned)(ve - vs);
    if (!kl || !ne_cookie_key_ok(ks, kl)) return 0;
    char *key = (char *)calloc(kl + 1, 1);
    if (!key) return 0;
    memcpy(key, ks, kl);
    key[kl] = 0;
    unsigned olds, olde;
    if (ne_jar_find(jar, key, kl, &olds, &olde) && olde - olds == vl && !ne_memcmp(jar + olds, vs, vl)) {
        free(key);
        return 0;
    }
    char *buf = (char *)calloc(cap, 1);
    if (!buf) {
        free(key);
        return 0;
    }
    unsigned jl = ne_len(jar), used = 0;
    int found = 0;
    /* rebuild preserving existing order; replace the target in place or append it */
    unsigned i = 0;
    while (i < jl) {
        while (i < jl && (jar[i] == ';' || jar[i] == ' ')) ++i;
        unsigned ss = i;
        while (i < jl && jar[i] != ';') ++i;
        unsigned se = i;
        while (se > ss && jar[se - 1] == ' ') --se;
        if (se > ss) {
            unsigned es = ss;
            while (es < se && jar[es] && jar[es] != '=') ++es;
            unsigned eke = es;
            while (eke > ss && jar[eke - 1] == ' ') --eke;
            int is_t = eke - ss == kl && !ne_memcmp(jar + ss, key, kl);
            if (used && used + 2 < cap) buf[used++] = ';', buf[used++] = ' ', buf[used] = 0;
            if (is_t) {
                found = 1;
                if (used + kl + 1 + vl + 1 > cap) {
                    free(buf);
                    free(key);
                    return 0;
                }
                memcpy(buf + used, key, kl), used += kl;
                buf[used++] = '=';
                memcpy(buf + used, vs, vl), used += vl;
                buf[used] = 0;
            } else {
                unsigned seglen = se - ss;
                if (used + seglen + 1 > cap) {
                    free(buf);
                    free(key);
                    return 0;
                }
                memcpy(buf + used, jar + ss, seglen), used += seglen;
                buf[used] = 0;
            }
        }
    }
    if (!found) {
        if (used && used + 2 < cap) buf[used++] = ';', buf[used++] = ' ', buf[used] = 0;
        if (used + kl + 1 + vl + 1 > cap) {
            free(buf);
            free(key);
            return 0;
        }
        memcpy(buf + used, key, kl), used += kl;
        buf[used++] = '=';
        memcpy(buf + used, vs, vl), used += vl;
        buf[used] = 0;
    }
    memcpy(jar, buf, used + 1);
    free(buf);
    free(key);
    return 1;
}

const char *ne_cookie_value(const char *jar, const char *key, char *out, unsigned cap) {
    if (out && cap) out[0] = 0;
    if (!jar || !key || !out || !cap) return (const char *)0;
    unsigned kl = ne_len(key), vs, ve;
    if (!ne_jar_find(jar, key, kl, &vs, &ve)) return (const char *)0;
    ne_copy(out, cap, jar + vs, ve - vs);
    return out;
}

int ne_cookie_parse_import(const char *txt, unsigned n, char *out, unsigned cap) {
    if (!txt || !out || !cap || !n || n > 16384) return -1;
    out[0] = 0;
    for (unsigned i = 0; i < n; ++i) {
        unsigned char c = (unsigned char)txt[i];
        if (c == 0 || (c < 0x20 && c != '\r' && c != '\n' && c != '\t') || c == 0x7f) return -1;
    }
    unsigned pos = 0;
    while (pos < n && (txt[pos] == ' ' || txt[pos] == '\t' || txt[pos] == '\r' || txt[pos] == '\n')) ++pos;
    if (n - pos >= 7) {
        static const char co[] = "cookie:";
        unsigned i = 0;
        while (i < 7 && (txt[pos + i] | 32) == co[i]) ++i;
        if (i == 7) {
            pos += 7;
            while (pos < n && (txt[pos] == ' ' || txt[pos] == '\t')) ++pos;
        }
    }
    int any = 0;
    while (pos < n) {
        while (pos < n &&
               (txt[pos] == ';' || txt[pos] == ' ' || txt[pos] == '\t' || txt[pos] == '\r' || txt[pos] == '\n'))
            ++pos;
        if (pos >= n) break;
        unsigned st = pos;
        while (pos < n && txt[pos] != ';' && txt[pos] != '\r' && txt[pos] != '\n') ++pos;
        unsigned en = pos;
        while (en > st && (txt[en - 1] == ' ' || txt[en - 1] == '\t')) --en;
        while (st < en && (txt[st] == ' ' || txt[st] == '\t')) ++st;
        if (st == en) continue;
        const char *tok = txt + st;
        unsigned tl = en - st;
        const char *eq = 0;
        for (unsigned i = 0; i < tl; ++i)
            if (tok[i] == '=') {
                eq = tok + i;
                break;
            }
        if (!eq) {
            out[0] = 0;
            return -1;
        }
        unsigned ks = 0, ke = (unsigned)(eq - tok);
        while (ke > ks && tok[ke - 1] == ' ') --ke;
        const char *vs = eq + 1;
        unsigned vl = tl - (unsigned)(vs - tok);
        while (vs[0] == ' ' && vl) ++vs, --vl;
        while (vl && vs[vl - 1] == ' ') --vl;
        if (!ke || !ne_cookie_key_ok(tok, ke)) continue;
        /* fold through a temporary Set-Cookie line */
        char *line = (char *)calloc(ke + 1 + vl + 1, 1);
        if (!line) {
            out[0] = 0;
            return -1;
        }
        memcpy(line, tok, ke);
        line[ke] = '=';
        memcpy(line + ke + 1, vs, vl);
        line[ke + 1 + vl] = 0;
        char kname[32], newv[NE_URL_MAX], oldv[NE_URL_MAX];
        ne_copy(kname, sizeof kname, tok, ke);
        ne_copy(newv, sizeof newv, vs, vl);
        const char *old = ne_cookie_value(out, kname, oldv, sizeof oldv);
        int same_old = old && ne_same(oldv, newv);
        int ch = ne_cookie_merge(out, cap, line);
        free(line);
        if (!ch && !same_old) {
            out[0] = 0;
            return -1;
        }
        any = 1;
    }
    return any ? 1 : 0;
}
