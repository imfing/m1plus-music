/* Pure TIDAL v1 JSON and Base64 parsers (declared in patch/tdapi.h; docs/modules/tidal.md).
 *
 * No network, no files, no allocation, no stock calls. Reuses the bounded JSON walker of patch/sbnet.c.
 */
#include "offsets.inc"
#include "sbnet.h"
#include "tdapi.h"
#include "fnv.h"

static void tp_zero(void *p, unsigned n) {
    unsigned char *b = (unsigned char *)p;
    while (n--) *b++ = 0;
}

static int tp_digit(int c) { return c >= '0' && c <= '9'; }

static void tp_text(char *dst, unsigned cap, const char *obj, const char *end, const char *key) {
    dst[0] = 0;
    if (sbn_member_truncate(obj, end, key, dst, cap) <= 0) dst[0] = 0;
}

/* Find the raw JSON value pointer for member `key` in object `obj..end`. NULL if absent or malformed. */
static const char *tp_find(const char *obj, const char *end, const char *key) {
    const char *p = sbn_ws(obj, end);
    char k[64];
    if (!p || p >= end || *p != '{') return (const char *)0;
    p = sbn_ws(p + 1, end);
    while (p && p < end && *p != '}') {
        const char *q;
        if (*p != '"') return (const char *)0;
        q = sbn_string(p, end, k, sizeof k);
        if (!q) {
            q = sbn_string(p, end, (char *)0, 0);
            if (!q) return (const char *)0;
            k[0] = 0;
        }
        p = sbn_ws(q, end);
        if (!p || p >= end || *p != ':') return (const char *)0;
        p = sbn_ws(p + 1, end);
        if (!p || p >= end) return (const char *)0;
        if (k[0] && sbn_eq(k, sbn_len(k), key)) return p;
        p = sbn_skip(p, end);
        if (!p) return (const char *)0;
        p = sbn_ws(p, end);
        if (p && p < end && *p == ',') p = sbn_ws(p + 1, end);
    }
    return (const char *)0;
}

static unsigned tp_num(const char *obj, const char *end, const char *key) {
    const char *v = tp_find(obj, end, key);
    unsigned n = 0;
    if (!v || v >= end) return 0;
    if (*v == '"') ++v;
    if (v >= end || !tp_digit(*v)) return 0;
    while (v < end && tp_digit(*v)) {
        unsigned d = (unsigned)(*v - '0');
        if (n <= (0xffffffffu - d) / 10u) n = n * 10u + d;
        ++v;
    }
    return n;
}

/* Read a string or arbitrary-width integer ID (supports 64-bit numeric track IDs and 36-char UUIDs). 1 ok, 0 absent. */
static int tp_id(char *dst, unsigned cap, const char *obj, const char *end, const char *key) {
    const char *v = tp_find(obj, end, key);
    unsigned n = 0;
    dst[0] = 0;
    if (!v || v >= end || !cap) return 0;
    if (*v == '"') {
        if (!sbn_string(v, end, dst, cap) || !dst[0]) {
            dst[0] = 0;
            return 0;
        }
        return 1;
    }
    if (tp_digit(*v)) {
        while (v < end && tp_digit(*v)) {
            if (n + 1 >= cap) {
                dst[0] = 0;
                return 0;
            }
            dst[n++] = *v++;
        }
        dst[n] = 0;
        return n > 0;
    }
    return 0;
}

/* Parse "YYYY-MM-DD" year prefix into uint16; 0 if absent. */
static unsigned short tp_year(const char *obj, const char *end, const char *key) {
    char s[16];
    unsigned y = 0;
    int i;
    tp_text(s, sizeof s, obj, end, key);
    if (sbn_len(s) < 4) return 0;
    for (i = 0; i < 4; ++i) {
        if (!tp_digit(s[i])) return 0;
        y = y * 10u + (unsigned)(s[i] - '0');
    }
    return y >= 1900 && y <= 2100 ? (unsigned short)y : 0;
}

static int tp_low(int c) { return c >= 'A' && c <= 'Z' ? c + 32 : c; }

static int tp_ci_eq(const char *a, const char *b) {
    while (*a && *b) {
        if (tp_low((unsigned char)*a) != tp_low((unsigned char)*b)) return 0;
        ++a, ++b;
    }
    return *a == 0 && *b == 0;
}

static int tp_ci_has(const char *hay, const char *ndl) {
    unsigned i, j;
    if (!ndl[0]) return 1;
    for (i = 0; hay[i]; ++i) {
        for (j = 0; ndl[j] && hay[i + j] && tp_low((unsigned char)hay[i + j]) == tp_low((unsigned char)ndl[j]); ++j) {
        }
        if (!ndl[j]) return 1;
    }
    return 0;
}

static unsigned char tp_hires(const char *obj, const char *end) {
    char q[32];
    const char *mm, *arr = (const char *)0;
    tp_text(q, sizeof q, obj, end, "audioQuality");
    if (sbn_prefix(q, "HI_RES")) return 1;
    mm = sbn_object(obj, end, "mediaMetadata");
    if (mm && sbn_array_member(mm, end, "tags", &arr) == 1) {
        const char *p = sbn_ws(arr, end);
        while (p && p < end && *p != ']') {
            char tag[32];
            if (*p == '"') {
                const char *nxt = sbn_string(p, end, tag, sizeof tag);
                if (!nxt) nxt = sbn_skip(p, end);
                if (nxt && sbn_prefix(tag, "HIRES")) return 1;
                p = nxt;
            } else
                p = sbn_skip(p, end);
            if (!p) break;
            p = sbn_ws(p, end);
            if (p && p < end && *p == ',') p = sbn_ws(p + 1, end);
        }
    }
    return 0;
}

/* 1 when "audioModes" is present as a non-empty array without "STEREO" (e.g. Dolby Atmos / 360RA-only editions). */
static int tp_nonstereo(const char *obj, const char *end) {
    const char *arr = (const char *)0, *p;
    int any = 0;
    if (sbn_array_member(obj, end, "audioModes", &arr) != 1) return 0;
    p = sbn_ws(arr, end);
    while (p && p < end && *p != ']') {
        char mode[32];
        if (*p == '"') {
            const char *nxt = sbn_string(p, end, mode, sizeof mode);
            if (!nxt) nxt = sbn_skip(p, end);
            any = 1;
            if (nxt && sbn_eq(mode, sbn_len(mode), "STEREO")) return 0;
            p = nxt;
        } else
            p = sbn_skip(p, end);
        if (!p) break;
        p = sbn_ws(p, end);
        if (p && p < end && *p == ',') p = sbn_ws(p + 1, end);
    }
    return any;
}

static unsigned char tp_album_flags(const char *obj, const char *end, unsigned char hires) {
    unsigned char f = 0;
    char q[32];
    if (sbn_bool(obj, end, "explicit")) f |= TD_AF_EXPLICIT;
    if (tp_nonstereo(obj, end)) f |= TD_AF_NONSTEREO;
    if (hires)
        f |= TD_AF_LOSSLESS;
    else {
        tp_text(q, sizeof q, obj, end, "audioQuality");
        if (sbn_eq(q, sbn_len(q), "LOSSLESS") || sbn_prefix(q, "HI_RES")) f |= TD_AF_LOSSLESS;
    }
    return f;
}

/* Extract artist name and id from either "artist": {...} or first element of "artists": [{...}]. */
static void tp_artist_ref(const char *obj, const char *end, char *name, unsigned name_cap, char *id, unsigned id_cap) {
    const char *a = sbn_object(obj, end, "artist"), *arr = (const char *)0;
    name[0] = 0;
    if (id && id_cap) id[0] = 0;
    if (!a && sbn_array_member(obj, end, "artists", &arr) == 1) {
        arr = sbn_ws(arr, end);
        if (arr && arr < end && *arr == '{') a = arr;
    }
    if (!a) return;
    tp_text(name, name_cap, a, end, "name");
    if (id && id_cap) tp_id(id, id_cap, a, end, "id");
}

/* RFC 4648 standard alphabet; white space is skipped. */
static int tp_b64val(int c) {
    if (c >= 'A' && c <= 'Z') return c - 'A';
    if (c >= 'a' && c <= 'z') return c - 'a' + 26;
    if (c >= '0' && c <= '9') return c - '0' + 52;
    if (c == '+') return 62;
    if (c == '/') return 63;
    return -1;
}

int tdp_base64_decode(const char *in, unsigned in_len, char *out, unsigned out_cap) {
    unsigned i = 0, o = 0, acc = 0, bits = 0;
    if (!in || !out || !out_cap) return -1;
    for (i = 0; i < in_len; ++i) {
        unsigned char c = (unsigned char)in[i];
        int v;
        if (c == ' ' || c == '\t' || c == '\r' || c == '\n') continue;
        if (c == '=') break;
        v = tp_b64val(c);
        if (v < 0) return -1;
        acc = (acc << 6) | (unsigned)v;
        bits += 6;
        if (bits >= 8) {
            bits -= 8;
            if (o + 1 >= out_cap) return -1;
            out[o++] = (char)((acc >> bits) & 0xffu);
        }
    }
    out[o] = 0;
    return (int)o;
}

/* Convert cover UUID "a1b2c3d4-e5f6-..." to "https://resources.tidal.com/images/a1b2c3d4/e5f6/.../<px>x<px>.jpg". */
int tdp_cover_url(const char *uuid, int px, char *out, unsigned cap) {
    static const char pre[] = "https://resources.tidal.com/images/";
    unsigned i = 0, o = 0, n;
    char tail[24];
    int tlen = 0;
    if (!uuid || !uuid[0] || !out || cap < 64 || px <= 0) return -1;
    for (i = 0; pre[i] && o + 1 < cap; ++i) out[o++] = pre[i];
    for (i = 0; uuid[i]; ++i) {
        char c = uuid[i];
        int ok = (c >= '0' && c <= '9') || (c >= 'a' && c <= 'f') || (c >= 'A' && c <= 'F') || c == '-';
        if (!ok || o + 1 >= cap) return -1;
        out[o++] = c == '-' ? '/' : c;
    }
    /* format "/<px>x<px>.jpg" without snprintf so tdparse stays pure */
    tail[tlen++] = '/';
    {
        char digits[12];
        int dn = 0, p = px;
        while (p > 0 && dn < 10) digits[dn++] = (char)('0' + p % 10), p /= 10;
        for (n = 0; n < (unsigned)dn; ++n) tail[tlen++] = digits[dn - 1 - (int)n];
        tail[tlen++] = 'x';
        for (n = 0; n < (unsigned)dn; ++n) tail[tlen++] = digits[dn - 1 - (int)n];
    }
    tail[tlen++] = '.', tail[tlen++] = 'j', tail[tlen++] = 'p', tail[tlen++] = 'g', tail[tlen] = 0;
    if (o + (unsigned)tlen + 1 > cap) return -1;
    for (i = 0; i < (unsigned)tlen; ++i) out[o++] = tail[i];
    out[o] = 0;
    return 0;
}

int tdp_device_auth(const char *json, unsigned n, td_auth_dev_t *out) {
    const char *p, *end;
    if (!json || !n || !out) return TD_PARSE;
    tp_zero(out, sizeof *out);
    end = json + n;
    p = sbn_ws(json, end);
    if (!p || p >= end || *p != '{' || !sbn_skip(p, end)) return TD_PARSE;
    tp_text(out->device_code, sizeof out->device_code, p, end, "deviceCode");
    tp_text(out->user_code, sizeof out->user_code, p, end, "userCode");
    tp_text(out->verify_uri, sizeof out->verify_uri, p, end, "verificationUriComplete");
    if (!out->verify_uri[0]) tp_text(out->verify_uri, sizeof out->verify_uri, p, end, "verificationUri");
    out->expires_in = tp_num(p, end, "expiresIn");
    out->interval = tp_num(p, end, "interval");
    if (!out->interval) out->interval = 5;
    if (!out->device_code[0] || !out->verify_uri[0]) return TD_PARSE;
    return TD_OK;
}

int tdp_token(const char *json, unsigned n, td_conf_t *out, int *sub_status, char *err, unsigned err_cap) {
    const char *p, *end, *u;
    if (sub_status) *sub_status = 0;
    if (err && err_cap) err[0] = 0;
    if (!json || !n || !out) return TD_PARSE;
    end = json + n;
    p = sbn_ws(json, end);
    if (!p || p >= end || *p != '{' || !sbn_skip(p, end)) return TD_PARSE;
    if (sub_status) *sub_status = (int)tp_num(p, end, "sub_status");
    if (sub_status && !*sub_status) *sub_status = (int)tp_num(p, end, "subStatus");
    if (err && err_cap) {
        tp_text(err, err_cap, p, end, "error");
        if (!err[0]) tp_text(err, err_cap, p, end, "userMessage");
    }
    {
        char tok[TD_TOKEN], rtok[TD_TOKEN], ttype[12];
        tp_text(tok, sizeof tok, p, end, "access_token");
        if (!tok[0]) return TD_PARSE;
        td_str_copy(out->access_token, sizeof out->access_token, tok);
        tp_text(rtok, sizeof rtok, p, end, "refresh_token");
        if (rtok[0]) td_str_copy(out->refresh_token, sizeof out->refresh_token, rtok);
        tp_text(ttype, sizeof ttype, p, end, "token_type");
        td_str_copy(out->token_type, sizeof out->token_type, ttype[0] ? ttype : "Bearer");
    }
    u = sbn_object(p, end, "user");
    if (u) {
        unsigned uid = tp_num(u, end, "userId");
        char cc[8], uname[64], em[64];
        if (uid) out->user_id = uid;
        tp_text(cc, sizeof cc, u, end, "countryCode");
        if (cc[0]) td_str_copy(out->country_code, sizeof out->country_code, cc);
        tp_text(uname, sizeof uname, u, end, "username");
        if (uname[0]) td_str_copy(out->username, sizeof out->username, uname);
        tp_text(em, sizeof em, u, end, "email");
        if (em[0]) td_str_copy(out->email, sizeof out->email, em);
    }
    return TD_OK;
}

int tdp_session(const char *json, unsigned n, td_conf_t *out) {
    const char *p, *end;
    char sid[TD_SESSION], cc[8];
    unsigned uid;
    if (!json || !n || !out) return TD_PARSE;
    end = json + n;
    p = sbn_ws(json, end);
    if (!p || p >= end || *p != '{' || !sbn_skip(p, end)) return TD_PARSE;
    tp_text(sid, sizeof sid, p, end, "sessionId");
    if (!sid[0]) return TD_PARSE;
    td_str_copy(out->session_id, sizeof out->session_id, sid);
    uid = tp_num(p, end, "userId");
    if (uid) out->user_id = uid;
    tp_text(cc, sizeof cc, p, end, "countryCode");
    if (cc[0]) td_str_copy(out->country_code, sizeof out->country_code, cc);
    return TD_OK;
}

static int tp_playable_url(const char *u) {
    unsigned i;
    if (!sbn_http_url(u)) return 0;
    for (i = 0; u[i]; ++i)
        if (u[i] == '|' || u[i] == '}' || (unsigned char)u[i] < 0x20u) return 0;
    return 1;
}

static void tp_codec_name(const char *codecs, const char *mime, char *out, unsigned cap) {
    char low[32];
    unsigned i = 0;
    out[0] = 0;
    for (i = 0; codecs && codecs[i] && i + 1 < sizeof low; ++i) {
        char c = codecs[i];
        low[i] = c >= 'A' && c <= 'Z' ? (char)(c + 32) : c;
    }
    low[i] = 0;
    if (sbn_prefix(low, "flac"))
        td_str_copy(out, cap, "FLAC");
    else if (sbn_prefix(low, "mp4a") || sbn_prefix(low, "aac"))
        td_str_copy(out, cap, "AAC");
    else if (sbn_prefix(low, "alac"))
        td_str_copy(out, cap, "ALAC");
    else if (sbn_prefix(low, "mqa"))
        td_str_copy(out, cap, "MQA");
    else if (mime && sbn_prefix(mime, "audio/flac"))
        td_str_copy(out, cap, "FLAC");
    else if (mime && (sbn_prefix(mime, "audio/mp4") || sbn_prefix(mime, "audio/aac")))
        td_str_copy(out, cap, "AAC");
}

int tdp_playback_info(const char *json, unsigned n, char *url, unsigned url_cap, char *mime, unsigned mime_cap,
                      td_stream_info_t *info) {
    const char *p, *end, *arr = (const char *)0, *mend, *mp;
    char b64[2048], dec[1536], mtype[64], codecs[32], amime[32];
    int dlen;
    if (url && url_cap) url[0] = 0;
    if (mime && mime_cap) mime[0] = 0;
    if (info) tp_zero(info, sizeof *info);
    if (!json || !n || !url || !url_cap) return TD_PARSE;
    end = json + n;
    p = sbn_ws(json, end);
    if (!p || p >= end || *p != '{' || !sbn_skip(p, end)) return TD_PARSE;
    tp_text(mtype, sizeof mtype, p, end, "manifestMimeType");
    if (mime && mime_cap) td_str_copy(mime, mime_cap, mtype);
    if (mtype[0] && !sbn_eq(mtype, sbn_len(mtype), "application/vnd.tidal.bts")) return TD_NONBTS;
    b64[0] = 0;
    if (sbn_member(p, end, "manifest", b64, sizeof b64, (unsigned *)0) != 1 || !b64[0]) return TD_PARSE;
    dlen = tdp_base64_decode(b64, sbn_len(b64), dec, sizeof dec);
    if (dlen <= 0) return TD_PARSE;
    mend = dec + (unsigned)dlen;
    mp = sbn_ws(dec, mend);
    if (!mp || mp >= mend || *mp != '{') return TD_NONBTS;
    if (sbn_array_member(mp, mend, "urls", &arr) != 1) return TD_PARSE;
    arr = sbn_ws(arr, mend);
    if (!arr || arr >= mend || *arr != '"') return TD_PARSE;
    if (!sbn_string(arr, mend, url, url_cap) || !tp_playable_url(url)) {
        url[0] = 0;
        return TD_PARSE;
    }
    if (info) {
        info->sample_rate = tp_num(p, end, "sampleRate");
        info->bit_depth = (unsigned short)tp_num(p, end, "bitDepth");
        tp_text(info->quality, sizeof info->quality, p, end, "audioQuality");
        tp_text(codecs, sizeof codecs, mp, mend, "codecs");
        tp_text(amime, sizeof amime, mp, mend, "mimeType");
        tp_codec_name(codecs, amime, info->codec, sizeof info->codec);
    }
    return TD_OK;
}

int tdp_playback_url(const char *json, unsigned n, char *url, unsigned url_cap, char *mime, unsigned mime_cap) {
    return tdp_playback_info(json, n, url, url_cap, mime, mime_cap, (td_stream_info_t *)0);
}

/* XML attribute value reader inside [tag, tag_end), unescaping &amp; -> &. 1 found, 0 absent. */
static int tp_xml_attr(const char *tag, const char *end, const char *attr, char *out, unsigned cap) {
    unsigned alen = sbn_len(attr);
    const char *p = tag;
    if (!cap) return 0;
    out[0] = 0;
    while (p < end) {
        if ((unsigned)(end - p) > alen + 2 && sbn_prefix(p, attr) && p[alen] == '=' &&
            (p[alen + 1] == '"' || p[alen + 1] == '\'')) {
            int boundary = p == tag || p[-1] == ' ' || p[-1] == '\t' || p[-1] == '\r' || p[-1] == '\n';
            if (boundary) {
                char q = p[alen + 1];
                const char *v = p + alen + 2;
                unsigned o = 0;
                while (v < end && *v != q) {
                    if (v + 5 <= end && sbn_prefix(v, "&amp;")) {
                        if (o + 1 >= cap) return 0;
                        out[o++] = '&';
                        v += 5;
                    } else {
                        if (o + 1 >= cap) return 0;
                        out[o++] = *v++;
                    }
                }
                if (v >= end || *v != q) return 0;
                out[o] = 0;
                return o > 0;
            }
        }
        ++p;
    }
    return 0;
}

static unsigned tp_parse_uint(const char *s) {
    unsigned v = 0;
    while (s && tp_digit(*s)) {
        unsigned d = (unsigned)(*s - '0');
        if (v <= (0xffffffffu - d) / 10u) v = v * 10u + d;
        ++s;
    }
    return v;
}

static const char *tp_find_substr(const char *p, const char *end, const char *ndl) {
    unsigned nlen = sbn_len(ndl);
    if (!nlen) return p;
    while (p + nlen <= end) {
        if (sbn_prefix(p, ndl)) return p;
        ++p;
    }
    return (const char *)0;
}

int tdp_playback_dash(const char *json, unsigned n, td_dash_t *dash, td_stream_info_t *info) {
    const char *p, *end, *st, *ste, *tl, *tle, *sp;
    char *b64 = (char *)0;
    char mtype[64], codecs[32], numbuf[24];
    /* Stack buffer for DASH MPD (typically 600-3000 bytes; cap at 8 KiB). */
    char raw_b64[6144], xml[4608];
    int dlen;
    unsigned segs = 0;
    (void)b64;
    if (dash) tp_zero(dash, sizeof *dash);
    if (info) tp_zero(info, sizeof *info);
    if (!json || !n || !dash) return TD_PARSE;
    end = json + n;
    p = sbn_ws(json, end);
    if (!p || p >= end || *p != '{' || !sbn_skip(p, end)) return TD_PARSE;
    tp_text(mtype, sizeof mtype, p, end, "manifestMimeType");
    if (!sbn_eq(mtype, sbn_len(mtype), "application/dash+xml")) return TD_NONBTS;
    raw_b64[0] = 0;
    if (sbn_member(p, end, "manifest", raw_b64, sizeof raw_b64, (unsigned *)0) != 1 || !raw_b64[0]) return TD_PARSE;
    dlen = tdp_base64_decode(raw_b64, sbn_len(raw_b64), xml, sizeof xml);
    if (dlen <= 0) return TD_PARSE;
    {
        const char *xend = xml + (unsigned)dlen;
        const char *rep = tp_find_substr(xml, xend, "<Representation");
        const char *repe = rep ? tp_find_substr(rep, xend, ">") : (const char *)0;
        codecs[0] = 0;
        if (rep && repe) {
            tp_xml_attr(rep, repe, "codecs", codecs, sizeof codecs);
            if (tp_xml_attr(rep, repe, "audioSamplingRate", numbuf, sizeof numbuf))
                dash->sample_rate = tp_parse_uint(numbuf);
        }
        if (!codecs[0]) {
            const char *as = tp_find_substr(xml, xend, "<AdaptationSet");
            const char *ase = as ? tp_find_substr(as, xend, ">") : (const char *)0;
            if (as && ase) tp_xml_attr(as, ase, "codecs", codecs, sizeof codecs);
        }
        tp_codec_name(codecs, "", dash->codec, sizeof dash->codec);
        if (!sbn_eq(dash->codec, sbn_len(dash->codec), "FLAC")) return TD_NONBTS;
        st = tp_find_substr(xml, xend, "<SegmentTemplate");
        ste = st ? tp_find_substr(st, xend, ">") : (const char *)0;
        if (!st || !ste) return TD_PARSE;
        if (!tp_xml_attr(st, ste, "initialization", dash->init_url, sizeof dash->init_url) ||
            !tp_xml_attr(st, ste, "media", dash->media_url, sizeof dash->media_url))
            return TD_PARSE;
        if (!tp_playable_url(dash->init_url) || !tp_playable_url(dash->media_url)) return TD_PARSE;
        if (!tp_find_substr(dash->media_url, dash->media_url + sbn_len(dash->media_url), "$Number$")) return TD_PARSE;
        dash->start_num = tp_xml_attr(st, ste, "startNumber", numbuf, sizeof numbuf) ? tp_parse_uint(numbuf) : 1u;
        tl = tp_find_substr(ste, xend, "<SegmentTimeline");
        tle = tl ? tp_find_substr(tl, xend, "</SegmentTimeline>") : (const char *)0;
        if (!tl || !tle) return TD_PARSE;
        sp = tl;
        while ((sp = tp_find_substr(sp, tle, "<S ")) != (const char *)0) {
            const char *se = tp_find_substr(sp, tle, ">");
            unsigned r = 0;
            if (!se) break;
            if (tp_xml_attr(sp, se, "r", numbuf, sizeof numbuf)) r = tp_parse_uint(numbuf);
            if (r > 1000u || segs + 1u + r > 1000u) return TD_PARSE;
            segs += 1u + r;
            sp = se + 1;
        }
        if (!segs) return TD_PARSE;
        dash->seg_count = segs;
    }
    if (info) {
        info->sample_rate = tp_num(p, end, "sampleRate");
        if (!info->sample_rate) info->sample_rate = dash->sample_rate;
        info->bit_depth = (unsigned short)tp_num(p, end, "bitDepth");
        tp_text(info->quality, sizeof info->quality, p, end, "audioQuality");
        td_str_copy(info->codec, sizeof info->codec, dash->codec);
    }
    return TD_OK;
}

static unsigned tp_be32(const unsigned char *b) {
    return ((unsigned)b[0] << 24) | ((unsigned)b[1] << 16) | ((unsigned)b[2] << 8) | (unsigned)b[3];
}

static int tp_4cc(const unsigned char *b, const char *cc) {
    return b[0] == (unsigned char)cc[0] && b[1] == (unsigned char)cc[1] && b[2] == (unsigned char)cc[2] &&
           b[3] == (unsigned char)cc[3];
}

static int tp_find_box(const unsigned char *buf, unsigned len, const char *cc, unsigned *poff, unsigned *plen) {
    unsigned off = 0;
    while (off + 8u <= len) {
        unsigned sz = tp_be32(buf + off), hdr = 8u;
        if (sz == 1u) {
            if (off + 16u > len) return 0;
            if (tp_be32(buf + off + 8u) != 0) return 0;
            sz = tp_be32(buf + off + 12u);
            hdr = 16u;
        } else if (sz == 0u) {
            sz = len - off;
        }
        if (sz < hdr || off + sz > len) return 0;
        if (tp_4cc(buf + off + 4u, cc)) {
            *poff = off + hdr;
            *plen = sz - hdr;
            return 1;
        }
        off += sz;
    }
    return 0;
}

int tdp_mp4_dfla(const unsigned char *buf, unsigned len, unsigned char *out, unsigned out_cap) {
    static const char *const path[6] = {"moov", "trak", "mdia", "minf", "stbl", "stsd"};
    const unsigned char *cur = buf;
    unsigned cur_len = len, off = 0, blen = 0, i, pos = 0, last_hdr = 0;
    if (!buf || !len || !out || out_cap < 46u) return -1;
    for (i = 0; i < 6; ++i) {
        if (!tp_find_box(cur, cur_len, path[i], &off, &blen)) return -1;
        cur += off;
        cur_len = blen;
    }
    /* stsd FullBox: 4-byte version/flags + 4-byte entry_count */
    if (cur_len < 8u) return -1;
    cur += 8u, cur_len -= 8u;
    if (!tp_find_box(cur, cur_len, "fLaC", &off, &blen)) return -1;
    /* AudioSampleEntry fixed header: 28 bytes before child boxes */
    if (blen < 28u) return -1;
    cur += off + 28u, cur_len = blen - 28u;
    if (!tp_find_box(cur, cur_len, "dfLa", &off, &blen)) return -1;
    /* dfLa FullBox: 4-byte version/flags followed by raw FLAC metadata blocks */
    if (blen < 42u) return -1;
    cur += off + 4u, cur_len = blen - 4u;
    /* First block must be STREAMINFO (type 0, length 34). */
    if ((cur[0] & 0x7fu) != 0u) return -1;
    if ((((unsigned)cur[1] << 16) | ((unsigned)cur[2] << 8) | (unsigned)cur[3]) != 34u) return -1;
    if (4u + cur_len > out_cap) return -1;
    out[0] = 'f', out[1] = 'L', out[2] = 'a', out[3] = 'C';
    /* Walk metadata blocks and ensure only the last one has the is-last bit (0x80). */
    while (pos + 4u <= cur_len) {
        unsigned mlen = ((unsigned)cur[pos + 1] << 16) | ((unsigned)cur[pos + 2] << 8) | (unsigned)cur[pos + 3];
        if (pos + 4u + mlen > cur_len) return -1;
        last_hdr = 4u + pos;
        for (i = 0; i < 4u + mlen; ++i) out[4u + pos + i] = cur[pos + i];
        out[last_hdr] &= 0x7fu;
        pos += 4u + mlen;
        if (cur[last_hdr - 4u] & 0x80u) break;
    }
    if (!pos) return -1;
    out[last_hdr] |= 0x80u;
    return (int)(4u + pos);
}

int tdp_mp4_mdat(const unsigned char *buf, unsigned len, unsigned *off_out, unsigned *sz_out) {
    if (!buf || !len || !off_out || !sz_out) return 0;
    return tp_find_box(buf, len, "mdat", off_out, sz_out);
}

int tdp_flac_info(const unsigned char *buf, unsigned len, td_stream_info_t *out) {
    unsigned rate, bits;
    if (!buf || len < 26u || !out) return 0;
    tp_zero(out, sizeof *out);
    if (!tp_4cc(buf, "fLaC") || (buf[4] & 0x7fu) != 0u) return 0;
    if ((((unsigned)buf[5] << 16) | ((unsigned)buf[6] << 8) | (unsigned)buf[7]) != 34u) return 0;
    rate = ((unsigned)buf[18] << 12) | ((unsigned)buf[19] << 4) | (unsigned)(buf[20] >> 4);
    bits = ((((unsigned)buf[20] & 1u) << 4) | (unsigned)(buf[21] >> 4)) + 1u;
    if (!rate || bits < 8u || bits > 32u) return 0;
    out->sample_rate = rate;
    out->bit_depth = (unsigned short)bits;
    td_str_copy(out->codec, sizeof out->codec, "FLAC");
    td_str_copy(out->quality, sizeof out->quality, (bits > 16u || rate > 48000u) ? "HI_RES_LOSSLESS" : "LOSSLESS");
    return 1;
}

int tdp_audio_header_ok(const unsigned char *buf, unsigned len, int is_flac) {
    td_stream_info_t info;
    if (!buf) return 0;
    if (is_flac) return tdp_flac_info(buf, len, &info);
    /* MP4/M4A must begin with an ISO BMFF ftyp box of reasonable size. */
    if (len < 12u || !tp_4cc(buf + 4u, "ftyp")) return 0;
    {
        unsigned sz = tp_be32(buf);
        return sz >= 12u && sz <= 512u;
    }
}

/* Copy bio/review prose stripping [wimpLink ...] / [/wimpLink] tags and <br> breaks. */
static int tp_clean_prose(const char *in, char *out, unsigned cap) {
    unsigned o = 0;
    if (!in || !out || !cap) return 0;
    while (*in && o + 1 < cap) {
        if (*in == '[') {
            if (sbn_prefix(in, "[wimpLink") || sbn_prefix(in, "[/wimpLink")) {
                while (*in && *in != ']') ++in;
                if (*in == ']') ++in;
                continue;
            }
        }
        if (*in == '<' && (sbn_prefix(in, "<br>") || sbn_prefix(in, "<br/>") || sbn_prefix(in, "<br />"))) {
            while (*in && *in != '>') ++in;
            if (*in == '>') ++in;
            if (o + 1 < cap) out[o++] = '\n';
            continue;
        }
        if (*in == '\r') {
            ++in;
            continue;
        }
        out[o++] = *in++;
    }
    while (o > 0 && (out[o - 1] == ' ' || out[o - 1] == '\t' || out[o - 1] == '\n')) --o;
    out[o] = 0;
    return (int)o;
}

int tdp_bio_text(const char *json, unsigned n, char *text_out, unsigned text_cap, char *src_out, unsigned src_cap) {
    const char *p, *end;
    char raw[4096];
    if (text_out && text_cap) text_out[0] = 0;
    if (src_out && src_cap) src_out[0] = 0;
    if (!json || !n || !text_out || text_cap < 2) return -1;
    end = json + n;
    p = sbn_ws(json, end);
    if (!p || p >= end || *p != '{' || !sbn_skip(p, end)) return -1;
    if (src_out && src_cap) tp_text(src_out, src_cap, p, end, "source");
    raw[0] = 0;
    if (sbn_member_lines(p, end, "text", raw, sizeof raw) != 1 || !raw[0])
        (void)sbn_member_lines(p, end, "summary", raw, sizeof raw);
    if (!raw[0]) return 0;
    return tp_clean_prose(raw, text_out, text_cap);
}

int tdp_credits(const char *json, unsigned n, td_credit_t *out, int max) {
    const char *p, *end;
    int got = 0;
    if (!json || !n || !out || max <= 0) return -1;
    end = json + n;
    p = sbn_ws(json, end);
    if (!p || p >= end || *p != '[' || !sbn_skip(p, end)) return -1;
    p = sbn_ws(p + 1, end);
    while (p && p < end && *p != ']') {
        const char *next = sbn_skip(p, end);
        if (!next) return -1;
        if (*p == '{') {
            char role[48];
            const char *arr = (const char *)0;
            tp_text(role, sizeof role, p, next, "type");
            if (role[0] && sbn_array_member(p, next, "contributors", &arr) == 1) {
                int slot = -1, i;
                const char *cp = sbn_ws(arr, next);
                for (i = 0; i < got; ++i)
                    if (tp_ci_eq(out[i].role, role)) {
                        slot = i;
                        break;
                    }
                if (slot < 0 && got < max) {
                    slot = got++;
                    tp_zero(&out[slot], sizeof out[slot]);
                    td_str_copy(out[slot].role, sizeof out[slot].role, role);
                }
                while (slot >= 0 && cp && cp < next && *cp != ']') {
                    const char *cn = sbn_skip(cp, next);
                    if (!cn) break;
                    if (*cp == '{') {
                        char cname[96];
                        tp_text(cname, sizeof cname, cp, cn, "name");
                        if (cname[0]) {
                            unsigned cur = sbn_len(out[slot].names), add = sbn_len(cname);
                            if (cur == 0) {
                                td_str_copy(out[slot].names, sizeof out[slot].names, cname);
                            } else if (cur + 2u + add < sizeof out[slot].names) {
                                out[slot].names[cur++] = ',';
                                out[slot].names[cur++] = ' ';
                                td_str_copy(out[slot].names + cur, sizeof out[slot].names - cur, cname);
                            }
                        }
                    }
                    cp = sbn_ws(cn, next);
                    if (cp && cp < next && *cp == ',') cp = sbn_ws(cp + 1, next);
                }
                if (slot >= 0 && !out[slot].names[0] && slot == got - 1) --got;
            }
        }
        p = sbn_ws(next, end);
        if (p && p < end && *p == ',') p = sbn_ws(p + 1, end);
    }
    return got;
}

int tdp_lyrics(const char *json, unsigned n, char *out) {
    static const char *const key[2] = {"subtitles", "lyrics"}; /* timed, plain */
    const char *p, *end = json + n;
    int i, k;
    if (!json || !n) return 0;
    p = sbn_ws(json, end);
    if (!p || p >= end || *p != '{' || !sbn_skip(p, end)) return 0;
    for (i = 0; i < 2; ++i) {
        if (sbn_member_lines(p, end, key[i], out, n + 1) != 1) continue;
        for (k = 0; out[k] == ' ' || out[k] == '\n' || out[k] == '\r' || out[k] == '\t'; ++k) {
        }
        if (out[k]) return (int)sbn_len(out);
    }
    return 0;
}

/* Appends " (version)" (Live, Remix...) unless the title says it already or it only tells explicit from clean; a title
 * with no room for the whole suffix keeps none, so no UTF-8 sequence is ever cut. */
static void tp_add_version(char *title, unsigned cap, const char *obj, const char *end) {
    char ver[64];
    unsigned i, tl, vl;
    tp_text(ver, sizeof ver, obj, end, "version");
    if (!ver[0] || tp_ci_eq(ver, "explicit") || tp_ci_eq(ver, "clean") || tp_ci_has(title, ver)) return;
    tl = sbn_len(title), vl = sbn_len(ver);
    if (tl + 3 + vl >= cap) return;
    title[tl++] = ' ', title[tl++] = '(';
    for (i = 0; i < vl; ++i) title[tl++] = ver[i];
    title[tl++] = ')';
    title[tl] = 0;
}

/* A list wrapper says "track" or "video" beside "item", a video object its own kind ("Music Video"). */
static int tp_is_video(const char *obj, const char *end) {
    char type[32];
    tp_text(type, sizeof type, obj, end, "type");
    return tp_ci_has(type, "video");
}

/* What a list wraps an entry in: "item" in v1, "data" in v2. NULL: nothing. */
static const char *tp_inner(const char *obj, const char *end) {
    const char *in = sbn_object(obj, end, "item");
    return in ? in : sbn_object(obj, end, "data");
}

static int tp_parse_track(const char *obj, const char *end, td_track_t *t) {
    const char *inner = tp_inner(obj, end), *al;
    if (tp_is_video(obj, end) || (inner && tp_is_video(inner, end))) return 0;
    if (inner) obj = inner;
    tp_zero(t, sizeof *t);
    if (!tp_id(t->id, sizeof t->id, obj, end, "id")) return 0;
    tp_text(t->title, sizeof t->title, obj, end, "title");
    if (!t->title[0]) return 0;
    tp_add_version(t->title, sizeof t->title, obj, end);
    tp_artist_ref(obj, end, t->artist, sizeof t->artist, t->artist_id, sizeof t->artist_id);
    al = sbn_object(obj, end, "album");
    if (al) {
        tp_id(t->album_id, sizeof t->album_id, al, end, "id");
        tp_text(t->album, sizeof t->album, al, end, "title");
        tp_text(t->cover, sizeof t->cover, al, end, "cover");
        t->year = tp_year(al, end, "releaseDate"); /* (the track's streamStartDate is not a release date) */
    }
    t->seconds = tp_num(obj, end, "duration");
    t->track = (unsigned short)tp_num(obj, end, "trackNumber");
    t->disc = (unsigned short)tp_num(obj, end, "volumeNumber");
    t->explicit_flag = (unsigned char)sbn_bool(obj, end, "explicit");
    t->hires = tp_hires(obj, end);
    return 1;
}

static int tp_parse_album(const char *obj, const char *end, td_album_t *a) {
    const char *inner = tp_inner(obj, end);
    if (inner) obj = inner;
    tp_zero(a, sizeof *a);
    if (!tp_id(a->id, sizeof a->id, obj, end, "id")) return 0;
    tp_text(a->title, sizeof a->title, obj, end, "title");
    if (!a->title[0]) return 0;
    tp_add_version(a->title, sizeof a->title, obj, end);
    tp_artist_ref(obj, end, a->artist, sizeof a->artist, a->artist_id, sizeof a->artist_id);
    tp_text(a->cover, sizeof a->cover, obj, end, "cover");
    a->tracks = tp_num(obj, end, "numberOfTracks");
    a->seconds = tp_num(obj, end, "duration");
    a->year = tp_year(obj, end, "releaseDate");
    a->hires = tp_hires(obj, end);
    a->flags = tp_album_flags(obj, end, a->hires);
    return 1;
}

static int tp_parse_artist(const char *obj, const char *end, td_artist_t *a) {
    const char *inner = tp_inner(obj, end);
    if (inner) obj = inner;
    tp_zero(a, sizeof *a);
    if (!tp_id(a->id, sizeof a->id, obj, end, "id")) return 0;
    tp_text(a->name, sizeof a->name, obj, end, "name");
    if (!a->name[0]) return 0;
    tp_text(a->picture, sizeof a->picture, obj, end, "picture");
    return 1;
}

int tdp_artist_picture(const char *json, unsigned n, char *out, unsigned cap) {
    const char *p, *end;
    td_artist_t a;
    if (out && cap) out[0] = 0;
    if (!json || !n || !out || !cap) return 0;
    end = json + n;
    p = sbn_ws(json, end);
    if (!p || p >= end || *p != '{' || !sbn_skip(p, end)) return 0;
    if (!tp_parse_artist(p, end, &a) || !a.picture[0]) return 0;
    td_str_copy(out, cap, a.picture);
    return 1;
}

static int tp_parse_playlist(const char *obj, const char *end, td_playlist_t *pl) {
    const char *inner = sbn_object(obj, end, "playlist"), *cr;
    if (!inner) inner = tp_inner(obj, end);
    if (inner) obj = inner;
    tp_zero(pl, sizeof *pl);
    if (!tp_id(pl->id, sizeof pl->id, obj, end, "uuid")) return 0;
    tp_text(pl->title, sizeof pl->title, obj, end, "title");
    if (!pl->title[0]) return 0;
    cr = sbn_object(obj, end, "creator");
    if (cr) {
        tp_text(pl->creator, sizeof pl->creator, cr, end, "name");
        pl->creator_id = tp_num(cr, end, "id");
    }
    tp_text(pl->cover, sizeof pl->cover, obj, end, "squareImage");
    if (!pl->cover[0]) tp_text(pl->cover, sizeof pl->cover, obj, end, "image");
    pl->tracks = tp_num(obj, end, "numberOfTracks");
    pl->seconds = tp_num(obj, end, "duration");
    return 1;
}

static int tp_items_arr(const char *obj, const char *end, const char **arr, int *total) {
    if (total) *total = (int)tp_num(obj, end, "totalNumberOfItems");
    return sbn_array_member(obj, end, "items", arr);
}

typedef int (*tp_elem_fn)(const char *obj, const char *end, void *slot);

static int tp_parse_track_v(const char *obj, const char *end, void *slot) {
    return tp_parse_track(obj, end, (td_track_t *)slot);
}
static int tp_parse_album_v(const char *obj, const char *end, void *slot) {
    return tp_parse_album(obj, end, (td_album_t *)slot);
}
static int tp_parse_artist_v(const char *obj, const char *end, void *slot) {
    return tp_parse_artist(obj, end, (td_artist_t *)slot);
}
static int tp_parse_playlist_v(const char *obj, const char *end, void *slot) {
    return tp_parse_playlist(obj, end, (td_playlist_t *)slot);
}

static int tp_walk_items(const char *obj, const char *end, void *out, unsigned elem_sz, int max, tp_elem_fn fn,
                         int *total, int *consumed, int *idx_out) {
    const char *arr = (const char *)0, *p;
    int got = 0, raw = 0;
    if (consumed) *consumed = 0;
    if (tp_items_arr(obj, end, &arr, total) != 1) return -1;
    p = sbn_ws(arr, end);
    while (p && p < end && *p != ']') {
        const char *next = sbn_skip(p, end);
        if (!next) return -1;
        ++raw;
        if (*p == '{' && got < max && fn(p, next, (char *)out + (unsigned)got * elem_sz)) {
            if (idx_out) idx_out[got] = raw - 1;
            ++got;
        }
        p = sbn_ws(next, end);
        if (p && p < end && *p == ',') p = sbn_ws(p + 1, end);
    }
    if (consumed) *consumed = raw;
    return got;
}

static int tp_parse_page(const char *json, unsigned n, void *out, unsigned elem_sz, int max, tp_elem_fn fn, int *total,
                         int *consumed, int *idx_out) {
    const char *p, *end;
    if (total) *total = 0;
    if (consumed) *consumed = 0;
    if (!json || !n || !out || max <= 0) return -1;
    end = json + n;
    p = sbn_ws(json, end);
    if (!p || p >= end || *p != '{' || !sbn_skip(p, end)) return -1;
    return tp_walk_items(p, end, out, elem_sz, max, fn, total, consumed, idx_out);
}

int tdp_tracks_page(const char *json, unsigned n, td_track_t *out, int max, int *total, int *consumed) {
    return tp_parse_page(json, n, out, sizeof *out, max, tp_parse_track_v, total, consumed, (int *)0);
}
int tdp_tracks_page_idx(const char *json, unsigned n, td_track_t *out, int *idx_out, int max, int *total,
                        int *consumed) {
    return tp_parse_page(json, n, out, sizeof *out, max, tp_parse_track_v, total, consumed, idx_out);
}
int tdp_albums_page(const char *json, unsigned n, td_album_t *out, int max, int *total, int *consumed) {
    return tp_parse_page(json, n, out, sizeof *out, max, tp_parse_album_v, total, consumed, (int *)0);
}
int tdp_artists_page(const char *json, unsigned n, td_artist_t *out, int max, int *total, int *consumed) {
    return tp_parse_page(json, n, out, sizeof *out, max, tp_parse_artist_v, total, consumed, (int *)0);
}
int tdp_playlists_page(const char *json, unsigned n, td_playlist_t *out, int max, int *total, int *consumed) {
    return tp_parse_page(json, n, out, sizeof *out, max, tp_parse_playlist_v, total, consumed, (int *)0);
}

int tdp_playlist_one(const char *json, unsigned n, td_playlist_t *out) {
    const char *p, *end;
    if (!json || !n || !out) return 0;
    end = json + n;
    p = sbn_ws(json, end);
    if (!p || p >= end || *p != '{' || !sbn_skip(p, end)) return 0;
    return tp_parse_playlist(p, end, out);
}

/* Convert "https://resources.tidal.com/images/a1b2/c3d4/.../320x320.jpg" to dashed UUID "a1b2-c3d4-...". */
static int tp_url_to_uuid(const char *url, char *out, unsigned cap) {
    static const char pre[] = "https://resources.tidal.com/images/";
    unsigned i = 0, o = 0, plen = sbn_len(pre);
    const char *p, *slash = (const char *)0;
    if (!url || !sbn_prefix(url, pre) || !cap) return 0;
    p = url + plen;
    for (i = 0; p[i]; ++i)
        if (p[i] == '/') slash = p + i;
    if (!slash || slash <= p) return 0;
    while (p < slash && o + 1 < cap) {
        char c = *p++;
        int hex = (c >= '0' && c <= '9') || (c >= 'a' && c <= 'f') || (c >= 'A' && c <= 'F');
        if (!hex && c != '/') return 0;
        out[o++] = c == '/' ? '-' : c;
    }
    out[o] = 0;
    return o >= 16u;
}

/* A mix has its cover drawn by the server: "https://images.tidal.com/0/<what is on it>?token=<by size>", nothing to build
 * from an id. Its cover id is a hash of the part before the token, and tdapi keeps the address (td_image_note). */
static int tp_url_to_image_id(const char *url, char *out, unsigned cap) {
    static const char hex[] = "0123456789abcdef";
    unsigned h = FNV_SEED, i;
    if (!sbn_prefix(url, "https://images.tidal.com/") || cap < 11u) return 0;
    for (i = 0; url[i] && url[i] != '?'; ++i) h = (h ^ (unsigned char)url[i]) * FNV_PRIME;
    out[0] = TD_IMAGE_ID, out[1] = '-';
    for (i = 0; i < 8u; ++i) out[2 + i] = hex[(h >> (28u - 4u * i)) & 15u];
    out[10] = 0;
    td_image_note(out, url);
    return 1;
}

static void tp_mix_cover(const char *obj, const char *end, char *out, unsigned cap) {
    static const char *const sizes[3] = {"SMALL", "MEDIUM", "LARGE"}; /* 320, 640, 1500 px */
    const char *imgs = sbn_object(obj, end, "images"), *gr;
    char url[TD_IMAGE_URL];
    int k;
    out[0] = 0;
    if (!imgs) {
        gr = sbn_object(obj, end, "graphic");
        if (gr) imgs = sbn_object(gr, end, "images");
    }
    if (imgs) {
        for (k = 0; k < 3 && !out[0]; ++k) {
            const char *sz = sbn_object(imgs, end, sizes[k]);
            if (sz) {
                tp_text(url, sizeof url, sz, end, "url");
                if (url[0] && !tp_url_to_uuid(url, out, cap)) tp_url_to_image_id(url, out, cap);
            }
        }
    }
    if (!out[0] && sbn_array_member(obj, end, "mixImages", &gr) == 1) { /* v2: the smallest first */
        gr = sbn_ws(gr, end);
        if (gr && gr < end && *gr == '{') {
            tp_text(url, sizeof url, gr, end, "url");
            if (url[0] && !tp_url_to_uuid(url, out, cap)) tp_url_to_image_id(url, out, cap);
        }
    }
    if (!out[0]) {
        tp_text(url, sizeof url, obj, end, "cover");
        if (url[0]) {
            if (!tp_url_to_uuid(url, out, cap)) td_str_copy(out, cap, url);
        }
    }
}

static int tp_is_video_mix(const char *obj, const char *end) {
    char t[32];
    tp_text(t, sizeof t, obj, end, "type");
    if (t[0] && tp_ci_has(t, "VIDEO")) return 1;
    tp_text(t, sizeof t, obj, end, "mixType");
    if (t[0] && tp_ci_has(t, "VIDEO")) return 1;
    return 0;
}

/* v2's texts of a mix are {"text", "color"}. */
static void tp_text_info(char *dst, unsigned cap, const char *obj, const char *end, const char *key) {
    const char *t = sbn_object(obj, end, key);
    dst[0] = 0;
    if (t) tp_text(dst, cap, t, end, "text");
}

static int tp_parse_mix_item(const char *obj, const char *end, td_playlist_t *pl) {
    const char *inner = tp_inner(obj, end);
    if (tp_is_video_mix(obj, end)) return 0;
    if (inner) {
        obj = inner;
        if (tp_is_video_mix(obj, end)) return 0;
    }
    tp_zero(pl, sizeof *pl);
    if (!tp_id(pl->id, sizeof pl->id, obj, end, "id")) return 0;
    tp_text(pl->title, sizeof pl->title, obj, end, "title");
    if (!pl->title[0]) tp_text_info(pl->title, sizeof pl->title, obj, end, "titleTextInfo");
    if (!pl->title[0]) return 0;
    tp_text(pl->creator, sizeof pl->creator, obj, end, "subTitle");
    if (!pl->creator[0]) tp_text_info(pl->creator, sizeof pl->creator, obj, end, "subtitleTextInfo");
    if (!pl->creator[0]) tp_text(pl->creator, sizeof pl->creator, obj, end, "description");
    tp_mix_cover(obj, end, pl->cover, sizeof pl->cover);
    return 1;
}

static void tp_mix_collect_arr(const char *arr, const char *end, td_playlist_t *out, int max, int *got) {
    const char *p = sbn_ws(arr, end);
    while (p && p < end && *p != ']' && *got < max) {
        const char *next = sbn_skip(p, end);
        if (!next) break;
        if (*p == '{') {
            td_playlist_t m;
            if (tp_parse_mix_item(p, next, &m)) {
                int dup = 0, i;
                for (i = 0; i < *got; ++i)
                    if (sbn_eq(out[i].id, sbn_len(out[i].id), m.id)) {
                        dup = 1;
                        break;
                    }
                if (!dup) out[(*got)++] = m;
            }
        }
        p = sbn_ws(next, end);
        if (p && p < end && *p == ',') p = sbn_ws(p + 1, end);
    }
}

int tdp_mixes_page(const char *json, unsigned n, td_playlist_t *out, int max) {
    const char *p, *end, *rows = (const char *)0, *items = (const char *)0;
    int got = 0;
    if (!json || !n || !out || max <= 0) return -1;
    end = json + n;
    p = sbn_ws(json, end);
    if (!p || p >= end || *p != '{' || !sbn_skip(p, end)) return -1;
    if (sbn_array_member(p, end, "items", &items) == 1) {
        tp_mix_collect_arr(items, end, out, max, &got);
        return got;
    }
    if (sbn_array_member(p, end, "rows", &rows) != 1) return -1;
    {
        const char *rp = sbn_ws(rows, end);
        while (rp && rp < end && *rp != ']' && got < max) {
            const char *rnext = sbn_skip(rp, end);
            const char *mods = (const char *)0;
            if (!rnext) break;
            if (*rp == '{' && sbn_array_member(rp, rnext, "modules", &mods) == 1) {
                const char *mp = sbn_ws(mods, rnext);
                while (mp && mp < rnext && *mp != ']' && got < max) {
                    const char *mnext = sbn_skip(mp, rnext);
                    if (!mnext) break;
                    if (*mp == '{') {
                        const char *pl = sbn_object(mp, mnext, "pagedList");
                        if (pl && sbn_array_member(pl, mnext, "items", &items) == 1)
                            tp_mix_collect_arr(items, mnext, out, max, &got);
                        else if (sbn_array_member(mp, mnext, "items", &items) == 1)
                            tp_mix_collect_arr(items, mnext, out, max, &got);
                    }
                    mp = sbn_ws(mnext, rnext);
                    if (mp && mp < rnext && *mp == ',') mp = sbn_ws(mp + 1, rnext);
                }
            }
            rp = sbn_ws(rnext, end);
            if (rp && rp < end && *rp == ',') rp = sbn_ws(rp + 1, end);
        }
    }
    return got;
}

/* The next entry of an array after `next`, NULL at its end. */
static const char *tp_after(const char *next, const char *end) {
    const char *p = sbn_ws(next, end);
    if (!p || p >= end || *p != ',') return (const char *)0;
    p = sbn_ws(p + 1, end);
    return p && p < end && *p != ']' ? p : (const char *)0;
}

static const char *tp_first(const char *arr, const char *end) {
    const char *p = sbn_ws(arr, end);
    return p && p < end && *p != ']' ? p : (const char *)0;
}

static int tp_is(const char *s, const char *word) { return sbn_eq(s, sbn_len(s), word); }

enum { TP_NONE = -1, TP_TRACK = 100 };

/* TD_REC_* or TP_TRACK of a word that says what an entry or a v1 module holds; TP_NONE: nothing this client shows. */
static int tp_feed_kind(const char *t) {
    if (tp_is(t, "ALBUM") || tp_is(t, "ALBUM_LIST")) return TD_REC_ALBUM;
    if (tp_is(t, "PLAYLIST") || tp_is(t, "PLAYLIST_LIST")) return TD_REC_PLAYLIST;
    if (tp_is(t, "ARTIST") || tp_is(t, "ARTIST_LIST")) return TD_REC_ARTIST;
    if (tp_is(t, "MIX") || tp_is(t, "MIX_LIST")) return TD_REC_MIX;
    if (tp_is(t, "TRACK") || tp_is(t, "TRACK_LIST")) return TP_TRACK;
    if (sbn_prefix(t, "PAGE_LINKS")) return TD_REC_LINK;
    return TP_NONE;
}

/* An entry as a cover on a shelf; its TD_REC_*, -1 none. A single track among other things stands for its album. */
static int tp_feed_item(const char *obj, const char *end, int kind, td_album_t *a) {
    tp_zero(a, sizeof *a);
    if (kind == TD_REC_ALBUM) {
        if (!tp_parse_album(obj, end, a)) return -1;
    } else if (kind == TP_TRACK) {
        td_track_t t;
        if (!tp_parse_track(obj, end, &t) || !t.album_id[0]) return -1;
        td_str_copy(a->id, sizeof a->id, t.album_id), td_str_copy(a->title, sizeof a->title, t.album);
        td_str_copy(a->artist, sizeof a->artist, t.artist), td_str_copy(a->artist_id, sizeof a->artist_id, t.artist_id);
        td_str_copy(a->cover, sizeof a->cover, t.cover);
        a->year = t.year, a->hires = t.hires;
        return TD_REC_ALBUM;
    } else if (kind == TD_REC_ARTIST) {
        td_artist_t x;
        if (!tp_parse_artist(obj, end, &x)) return -1;
        td_str_copy(a->id, sizeof a->id, x.id), td_str_copy(a->title, sizeof a->title, x.name);
        td_str_copy(a->cover, sizeof a->cover, x.picture);
        if (!a->cover[0]) { /* v2 leaves out the photo of many artists that have one */
            a->cover[0] = TD_PHOTO_ID, a->cover[1] = '-';
            td_str_copy(a->cover + 2, sizeof a->cover - 2, x.id);
        }
    } else if (kind == TD_REC_LINK) {
        tp_text(a->title, sizeof a->title, obj, end, "title");
        tp_text(a->artist, sizeof a->artist, obj, end, "apiPath");
        if (!a->title[0] || !a->artist[0] || sbn_len(a->artist) >= TD_PATH) return -1;
    } else {
        td_playlist_t p;
        if (!(kind == TD_REC_MIX ? tp_parse_mix_item(obj, end, &p) : tp_parse_playlist(obj, end, &p))) return -1;
        td_str_copy(a->id, sizeof a->id, p.id), td_str_copy(a->title, sizeof a->title, p.title);
        td_str_copy(a->artist, sizeof a->artist, p.creator), td_str_copy(a->cover, sizeof a->cover, p.cover);
        a->tracks = p.tracks;
    }
    return kind;
}

/* kind: what every entry is, or TP_NONE when each says so itself. */
static int tp_entry_kind(const char *p, const char *next, int kind) {
    char type[32];
    if (kind != TP_NONE) return kind;
    tp_text(type, sizeof type, p, next, "type");
    return tp_feed_kind(type);
}

/* The entries of a group, from arr on, to the end of the feed. g->n 0: nothing in it can be shown. */
static void tp_feed_entries(td_feed_t *f, td_group_t *g, const char *arr, const char *end, int kind) {
    const char *p, *next;
    int songs = 0, others = 0, max, j;
    for (p = tp_first(arr, end); p && (next = sbn_skip(p, end)) != (const char *)0; p = tp_after(next, end)) {
        int k = tp_entry_kind(p, next, kind);
        if (k == TP_TRACK)
            ++songs;
        else if (k != TP_NONE)
            ++others;
    }
    if (songs && !others && g->look != TD_FG_TILES) g->look = TD_FG_TRACKS;
    if (kind == TD_REC_LINK) g->look = TD_FG_LINKS;
    max = g->look == TD_FG_LINKS ? TD_LINKS_MAX : TD_GROUP_MAX;
    g->first = (short)(g->look == TD_FG_TRACKS ? f->tracks : f->items), g->n = 0;
    for (p = tp_first(arr, end); p && g->n < max && (next = sbn_skip(p, end)) != (const char *)0;
         p = tp_after(next, end)) {
        int k = tp_entry_kind(p, next, kind);
        if (*p != '{' || k == TP_NONE) continue;
        if (g->look == TD_FG_TRACKS) {
            if (f->tracks < f->track_cap && tp_parse_track(p, next, &f->track[f->tracks])) ++f->tracks, ++g->n;
            continue;
        }
        if (f->items >= f->item_cap || (k = tp_feed_item(p, next, k, &f->item[f->items])) < 0) continue;
        for (j = g->first; j < f->items; ++j) /* (the album of a second track) */
            if (f->kind[j] == k && k != TD_REC_LINK && tp_is(f->item[j].id, f->item[f->items].id)) break;
        if (j < f->items) continue;
        g->kinds |= (unsigned char)(1u << k);
        f->kind[f->items] = (unsigned char)k;
        ++f->items, ++g->n;
    }
}

/* Where all of a group is: pre is "v2/" or "". Only what one list page can show has one. */
static void tp_feed_more(td_group_t *g, const char *pre, const char *path) {
    unsigned n = sbn_len(pre), i;
    int one = g->look == TD_FG_TRACKS ||
              (g->look == TD_FG_SHELF &&
               (g->kinds == 1u << TD_REC_ALBUM || g->kinds == 1u << TD_REC_PLAYLIST || g->kinds == 1u << TD_REC_MIX));
    if (!one || !path[0] || n + sbn_len(path) >= sizeof g->more) return;
    td_str_copy(g->more, sizeof g->more, pre);
    for (i = 0; path[i]; ++i) g->more[n + i] = path[i];
    g->more[n + i] = 0;
}

static td_group_t *tp_feed_group(td_feed_t *f, const char *obj, const char *end) {
    td_group_t *g;
    if (f->groups >= f->group_cap) return (td_group_t *)0;
    g = &f->group[f->groups];
    tp_zero(g, sizeof *g);
    tp_text(g->title, sizeof g->title, obj, end, "title");
    return g;
}

/* v2: {"type", "title", "header", "viewAll", "items": [{"type", "data"}]}. */
static void tp_feed_v2(td_feed_t *f, const char *obj, const char *end) {
    td_group_t *g = tp_feed_group(f, obj, end);
    const char *items = (const char *)0, *head;
    char t[TD_PATH];
    if (!g || sbn_array_member(obj, end, "items", &items) != 1) return;
    tp_text(t, sizeof t, obj, end, "type");
    if (tp_is(t, "SHORTCUT_LIST")) g->look = TD_FG_TILES;
    tp_feed_entries(f, g, items, end, TP_NONE);
    if (!g->n) return;
    head = sbn_object(obj, end, "header");
    if (head) { /* the album, artist or mix it goes on from */
        const char *hend = sbn_skip(head, end);
        td_album_t about;
        int k;
        if (hend && (k = tp_entry_kind(head, hend, TP_NONE)) != TP_NONE && tp_feed_item(head, hend, k, &about) >= 0) {
            td_str_copy(g->about, sizeof g->about, about.title);
            td_str_copy(g->about_cover, sizeof g->about_cover, about.cover);
        }
    }
    if (sbn_member_truncate(obj, end, "viewAll", t, sizeof t) > 0 && sbn_len(t) + 1 < sizeof t)
        tp_feed_more(g, "v2/", t);
    ++f->groups;
}

/* v1: {"type", "title", "pagedList": {"items", "totalNumberOfItems", "dataApiPath"}}. */
static void tp_feed_v1(td_feed_t *f, const char *obj, const char *end) {
    const char *pl = sbn_object(obj, end, "pagedList"), *items = (const char *)0;
    td_group_t *g;
    char t[TD_PATH];
    int kind;
    tp_text(t, sizeof t, obj, end, "type");
    kind = tp_feed_kind(t);
    if ((kind == TP_NONE && !tp_is(t, "MIXED_TYPES_LIST")) || !pl) return;
    if (sbn_array_member(pl, end, "items", &items) != 1 || !(g = tp_feed_group(f, obj, end))) return;
    tp_feed_entries(f, g, items, end, kind);
    if (!g->n) return;
    if ((int)tp_num(pl, end, "totalNumberOfItems") > g->n) {
        tp_text(t, sizeof t, pl, end, "dataApiPath");
        tp_feed_more(g, "", t);
    }
    ++f->groups;
}

int tdp_feed(const char *json, unsigned n, td_feed_t *f, char *cursor, unsigned cap) {
    const char *p, *end, *arr = (const char *)0, *page, *next, *mods;
    if (cursor && cap) cursor[0] = 0;
    if (!json || !n || !f) return TD_PARSE;
    end = json + n;
    p = sbn_ws(json, end);
    if (!p || p >= end || *p != '{' || !sbn_skip(p, end)) return TD_PARSE;
    if (sbn_array_member(p, end, "rows", &arr) == 1) {
        for (p = tp_first(arr, end); p && (next = sbn_skip(p, end)) != (const char *)0; p = tp_after(next, end)) {
            const char *m, *mnext;
            if (*p != '{' || sbn_array_member(p, next, "modules", &mods) != 1) continue;
            for (m = tp_first(mods, next); m && (mnext = sbn_skip(m, next)) != (const char *)0;
                 m = tp_after(mnext, next))
                if (*m == '{') tp_feed_v1(f, m, mnext);
        }
        return TD_OK;
    }
    if (sbn_array_member(p, end, "items", &arr) != 1) return TD_PARSE;
    page = sbn_object(p, end, "page");
    if (page && cursor && cap && sbn_member_truncate(page, end, "cursor", cursor, cap) <= 0) cursor[0] = 0;
    for (p = tp_first(arr, end); p && (next = sbn_skip(p, end)) != (const char *)0; p = tp_after(next, end))
        if (*p == '{') tp_feed_v2(f, p, next);
    return TD_OK;
}

static int tp_ci_cmp(const char *a, const char *b) {
    while (*a && *b) {
        int ca = sbn_ascii_lower((unsigned char)*a++), cb = sbn_ascii_lower((unsigned char)*b++);
        if (ca != cb) return ca - cb;
    }
    return (unsigned char)*a - (unsigned char)*b;
}

/* Genres: root is a JSON array of {"name", "path", "image"}, sorted A-Z. Rejects non-array error objects cleanly. */
int tdp_genres(const char *json, unsigned n, td_genre_t *out, int max) {
    const char *p, *end;
    int got = 0, i, j;
    if (!json || !n || !out || max <= 0) return -1;
    end = json + n;
    p = sbn_ws(json, end);
    if (!p || p >= end || *p != '[' || !sbn_skip(p, end)) return -1;
    p = sbn_ws(p + 1, end);
    while (p && p < end && *p != ']') {
        const char *next = sbn_skip(p, end);
        if (!next) return -1;
        if (*p == '{' && got < max) {
            td_genre_t g;
            tp_zero(&g, sizeof g);
            tp_text(g.name, sizeof g.name, p, next, "name");
            tp_text(g.path, sizeof g.path, p, next, "path");
            tp_text(g.image, sizeof g.image, p, next, "image");
            if (g.name[0] && g.path[0]) out[got++] = g;
        }
        p = sbn_ws(next, end);
        if (p && p < end && *p == ',') p = sbn_ws(p + 1, end);
    }
    for (i = 1; i < got; ++i) {
        td_genre_t cur = out[i];
        for (j = i; j > 0 && tp_ci_cmp(out[j - 1].name, cur.name) > 0; --j) out[j] = out[j - 1];
        out[j] = cur;
    }
    return got;
}

int tdp_fav_ids_of(const char *json, unsigned n, const char *key, char (*out)[TD_ID], int max) {
    const char *p, *end, *arr = (const char *)0;
    int got = 0, r;
    if (!json || !n || !key || !key[0] || !out || max <= 0) return -1;
    end = json + n;
    p = sbn_ws(json, end);
    if (!p || p >= end || *p != '{' || !sbn_skip(p, end)) return -1;
    r = sbn_array_member(p, end, key, &arr);
    if (r == 0) return -2;
    if (r != 1) return -1;
    p = sbn_ws(arr, end);
    while (p && p < end && *p != ']') {
        const char *next = sbn_skip(p, end);
        if (!next) return -1;
        if (got < max) {
            unsigned k = 0;
            if (*p == '"') {
                if (sbn_string(p, next, out[got], TD_ID) && out[got][0]) ++got;
            } else if (tp_digit(*p)) {
                const char *q = p;
                while (q < next && tp_digit(*q) && k + 1 < TD_ID) out[got][k++] = *q++;
                out[got][k] = 0;
                if (k > 0) ++got;
            }
        }
        p = sbn_ws(next, end);
        if (p && p < end && *p == ',') p = sbn_ws(p + 1, end);
    }
    return got;
}

int tdp_fav_ids(const char *json, unsigned n, char (*out)[TD_ID], int max) {
    /* An error object can arrive with HTTP 200: only a real TRACK array may replace the cached stars. */
    int r = tdp_fav_ids_of(json, n, "TRACK", out, max);
    return r < 0 ? -1 : r;
}

int tdp_search(const char *json, unsigned n, td_tracks_t *tracks, int max_t, td_albums_t *albums, int max_a,
               td_artists_t *artists, int max_ar, td_playlists_t *playlists, int max_p) {
    const char *p, *end, *sub;
    if (!json || !n) return TD_PARSE;
    end = json + n;
    p = sbn_ws(json, end);
    if (!p || p >= end || *p != '{' || !sbn_skip(p, end)) return TD_PARSE;
    if (tracks && tracks->v && max_t > 0) {
        sub = sbn_object(p, end, "tracks");
        tracks->n = sub ? tp_walk_items(sub, end, tracks->v, sizeof *tracks->v, max_t, tp_parse_track_v, (int *)0,
                                        (int *)0, (int *)0)
                        : 0;
        if (tracks->n < 0) tracks->n = 0;
    }
    if (albums && albums->v && max_a > 0) {
        sub = sbn_object(p, end, "albums");
        albums->n = sub ? tp_walk_items(sub, end, albums->v, sizeof *albums->v, max_a, tp_parse_album_v, (int *)0,
                                        (int *)0, (int *)0)
                        : 0;
        if (albums->n < 0) albums->n = 0;
    }
    if (artists && artists->v && max_ar > 0) {
        sub = sbn_object(p, end, "artists");
        artists->n = sub ? tp_walk_items(sub, end, artists->v, sizeof *artists->v, max_ar, tp_parse_artist_v, (int *)0,
                                         (int *)0, (int *)0)
                         : 0;
        if (artists->n < 0) artists->n = 0;
    }
    if (playlists && playlists->v && max_p > 0) {
        sub = sbn_object(p, end, "playlists");
        playlists->n = sub ? tp_walk_items(sub, end, playlists->v, sizeof *playlists->v, max_p, tp_parse_playlist_v,
                                           (int *)0, (int *)0, (int *)0)
                           : 0;
        if (playlists->n < 0) playlists->n = 0;
    }
    return TD_OK;
}
