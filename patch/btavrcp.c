/* M1+ Music Bluetooth AVRCP metadata: a read-only BlueZ MPRIS player over the system D-Bus (docs/modules/btavrcp.md).
 *
 * Copyright (c) 2026 Xin. MIT licence (see LICENSE).
 *
 * Stock V2.3 sends track metadata from demo (sendBtHeadsetPlayInfo 0x4d3774) through libbtctl to bluetoothd's g_track_meta,
 * and fires AVRCP EVENT_TRACK_CHANGED, but bluetoothd's Control channel PDU 0x20 (GetElementAttributes, 0x39454) and
 * GetPlayStatus (0x37324) still read only from BlueZ's registered MediaPlayer (session->target->player); Shanling placed its
 * g_track_meta handler under PDU 0x20 in browsing_handlers (0x13346c), which is unreachable on the Control channel. With no
 * player registered, cars querying Control GetElementAttributes receive empty strings.
 *
 * Stock bluetoothd keeps org.bluez.Media1.RegisterPlayer (0x2d814) and /etc/dbus-1/system.d/bluetooth.conf already permits
 * org.mpris.MediaPlayer2.Player. We speak the minimal little-endian D-Bus wire protocol directly over
 * /var/run/dbus/system_bus_socket using demo's existing socket/connect/send/recv/select imports (zero new imports, zero edits
 * to bluetoothd):
 *   - Register /org/m1plus/player on /org/bluez/hci0 with CanControl/CanPlay/CanPause/CanGoNext/CanGoPrevious all false so
 *     BlueZ's handle_panel_passthrough falls straight through to stock uinput button handling.
 *   - Ordering: btavrcp_play_info (hook 55, sendBtHeadsetPlayInfo) emits PropertiesChanged(Metadata) and waits for a
 *     Peer.Ping barrier on org.bluez before calling stock's trampoline, so BlueZ holds the new metadata and fires
 *     EVENT_TRACK_CHANGED before Shanling's path runs. btavrcp_play_status (hook 56, sendBtHeadsetPlayStatus) runs stock first
 *     (GetPlayStatus reads g_play_status from Shanling's path) and then updates PlaybackStatus so BlueZ's position timer
 *     starts or freezes in step.
 *   - btavrcp_tick (from bp_capacity, 1 s) connects and registers while Bluetooth is on, refreshes metadata on initial link
 *     establishment (stock only sends status on connect), detects seeks (|delta| >= BA_SEEK_THRESH s -> Seeked signal),
 *     tracks org.bluez restarts via NameOwnerChanged / Release, and closes the socket when Bluetooth is off, the receiver
 *     page is active, or /mnt/mmc/m1plus-off is present.
 *   - Both hooks are statically boot-reachable: while BT_FLAG or BT_LINKSTATUS is 0 (always at boot) they fall straight
 *     through to stock with no I/O.
 */
#include "offsets.inc"
#include "stock.h"
#include "home.h"
#include "wifictl.h"
#include "btavrcp.h"
#include "entries.h"

extern int stock_btplayinfo_trampoline(void);
extern int stock_btplaystatus_trampoline(void);

struct ba_sun {
    unsigned short family;
    char path[108];
};

struct ba_snap {
    int status; /* BA_ST_* */
    int pos_s; /* current playback position, seconds */
    int dur_s; /* track duration, seconds (0 unknown) */
    int track_num; /* 1-based track number (0 unknown) */
    char title[BA_STR_MAX];
    char artist[BA_STR_MAX];
    char album[BA_STR_MAX];
};

struct ba_wbuf {
    unsigned char *b;
    unsigned n;
    unsigned cap;
    int err;
};

/* Non-zero while the D-Bus socket is open or a link is tracked (guards the fast path in bp_capacity). */
int btavrcp_live __attribute__((section(".scratch")));

/* Zero-initialized MIPS glibc pthread_mutex_t (24 bytes; 32 bytes aligned). */
static unsigned ba_mutex[8] __attribute__((section(".scratch"), aligned(8)));

static struct {
    int fd; /* -1 when disconnected; 0 is uninitialized -> tracked via open flag */
    int open; /* 1 when fd holds an active socket */
    int registered; /* 1 after RegisterPlayer succeeded and before Release / org.bluez restart */
    int linked; /* last seen (BT_LINKSTATUS && BT_SHOWCODING > 0) */
    int pending_info; /* 1 after link-up until stock metadata refresh runs after registration */
    unsigned serial; /* next D-Bus message serial (>= 1) */
    long last_tick; /* time() of last btavrcp_tick */
    long pos_wall; /* time() when pos_base was anchored */
    int pos_base; /* position (seconds) anchored at pos_wall */
    struct ba_snap sent; /* last state pushed to BlueZ */
    unsigned char tx[BA_BUF_MAX];
    unsigned char rx[BA_BUF_MAX];
    unsigned rx_len;
} ba __attribute__((section(".scratch"), aligned(8)));

/* --- Little-endian D-Bus wire encoder --- */

static unsigned ba_u32(const unsigned char *p) {
    return (unsigned)p[0] | ((unsigned)p[1] << 8) | ((unsigned)p[2] << 16) | ((unsigned)p[3] << 24);
}

static void ba_put_u32_at(unsigned char *p, unsigned v) {
    p[0] = (unsigned char)(v & 0xffu);
    p[1] = (unsigned char)((v >> 8) & 0xffu);
    p[2] = (unsigned char)((v >> 16) & 0xffu);
    p[3] = (unsigned char)((v >> 24) & 0xffu);
}

static void bw_init(struct ba_wbuf *w, unsigned char *b, unsigned cap) {
    w->b = b;
    w->n = 0;
    w->cap = cap;
    w->err = 0;
}

static void bw_pad(struct ba_wbuf *w, unsigned align) {
    unsigned rem = w->n & (align - 1);
    if (!rem || w->err) return;
    rem = align - rem;
    if (w->n + rem > w->cap) {
        w->err = 1;
        return;
    }
    memset(w->b + w->n, 0, rem);
    w->n += rem;
}

static void bw_bytes(struct ba_wbuf *w, const void *src, unsigned len) {
    if (w->err) return;
    if (len > w->cap - w->n) {
        w->err = 1;
        return;
    }
    if (len) memcpy(w->b + w->n, src, len);
    w->n += len;
}

static void bw_u8(struct ba_wbuf *w, unsigned char v) {
    if (w->err || w->n >= w->cap) {
        w->err = 1;
        return;
    }
    w->b[w->n++] = v;
}

static void bw_u32(struct ba_wbuf *w, unsigned v) {
    bw_pad(w, 4);
    if (w->err || w->n + 4 > w->cap) {
        w->err = 1;
        return;
    }
    ba_put_u32_at(w->b + w->n, v);
    w->n += 4;
}

static void bw_i64(struct ba_wbuf *w, long long v) {
    unsigned long long u = (unsigned long long)v;
    bw_pad(w, 8);
    if (w->err || w->n + 8 > w->cap) {
        w->err = 1;
        return;
    }
    ba_put_u32_at(w->b + w->n, (unsigned)(u & 0xffffffffu));
    ba_put_u32_at(w->b + w->n + 4, (unsigned)(u >> 32));
    w->n += 8;
}

static void bw_str(struct ba_wbuf *w, const char *s) {
    unsigned len = s ? (unsigned)strlen(s) : 0;
    bw_u32(w, len);
    bw_bytes(w, s ? s : "", len);
    bw_u8(w, 0);
}

static void bw_sig(struct ba_wbuf *w, const char *sig) {
    unsigned len = (unsigned)strlen(sig);
    bw_u8(w, (unsigned char)len);
    bw_bytes(w, sig, len);
    bw_u8(w, 0);
}

/* Header field (yv): 8-byte aligned struct of code + 1-char variant signature + value. */
static void bw_hdr_str(struct ba_wbuf *w, unsigned char code, char sigc, const char *s) {
    char sig[2];
    sig[0] = sigc;
    sig[1] = 0;
    bw_pad(w, 8);
    bw_u8(w, code);
    bw_sig(w, sig);
    if (sigc == 'g')
        bw_sig(w, s);
    else
        bw_str(w, s);
}

static void bw_hdr_u32(struct ba_wbuf *w, unsigned char code, unsigned v) {
    bw_pad(w, 8);
    bw_u8(w, code);
    bw_sig(w, "u");
    bw_u32(w, v);
}

/* Begin a D-Bus message header; returns the assigned serial and stores body_start in *body_off. */
static unsigned bw_msg_begin(struct ba_wbuf *w, unsigned char type, unsigned char flags, const char *dest,
                             const char *path, const char *iface, const char *member, const char *sig,
                             unsigned reply_serial, unsigned *body_off) {
    unsigned serial = ++ba.serial;
    if (!serial) serial = ++ba.serial;
    bw_init(w, ba.tx, sizeof ba.tx);
    bw_u8(w, 'l'); /* little-endian */
    bw_u8(w, type);
    bw_u8(w, flags);
    bw_u8(w, 1); /* protocol version 1 */
    bw_u32(w, 0); /* body length placeholder [4..7] */
    bw_u32(w, serial); /* serial [8..11] */
    bw_u32(w, 0); /* header fields array length placeholder [12..15] */
    if (path) bw_hdr_str(w, 1, 'o', path);
    if (iface) bw_hdr_str(w, 2, 's', iface);
    if (member) bw_hdr_str(w, 3, 's', member);
    if (reply_serial) bw_hdr_u32(w, 5, reply_serial);
    if (dest) bw_hdr_str(w, 6, 's', dest);
    if (sig && sig[0]) bw_hdr_str(w, 8, 'g', sig);
    if (!w->err) ba_put_u32_at(w->b + 12, w->n - 16);
    bw_pad(w, 8);
    *body_off = w->n;
    return serial;
}

static void bw_msg_end(struct ba_wbuf *w, unsigned body_off) {
    if (!w->err) ba_put_u32_at(w->b + 4, w->n - body_off);
}

/* Begin an array of elements with alignment elem_align (4 for 's', 8 for '{sv}'). */
static void bw_arr_begin(struct ba_wbuf *w, unsigned elem_align, unsigned *len_pos, unsigned *data_pos) {
    bw_pad(w, 4);
    *len_pos = w->n;
    bw_u32(w, 0);
    bw_pad(w, elem_align); /* D-Bus spec: pad to element alignment even if the array is empty */
    *data_pos = w->n;
}

static void bw_arr_end(struct ba_wbuf *w, unsigned len_pos, unsigned data_pos) {
    if (!w->err) ba_put_u32_at(w->b + len_pos, w->n - data_pos);
}

static void bw_dict_str(struct ba_wbuf *w, const char *k, const char *v) {
    bw_pad(w, 8);
    bw_str(w, k);
    bw_sig(w, "s");
    bw_str(w, v);
}

static void bw_dict_bool(struct ba_wbuf *w, const char *k, int v) {
    bw_pad(w, 8);
    bw_str(w, k);
    bw_sig(w, "b");
    bw_u32(w, v ? 1u : 0u);
}

static void bw_dict_i32(struct ba_wbuf *w, const char *k, int v) {
    bw_pad(w, 8);
    bw_str(w, k);
    bw_sig(w, "i");
    bw_u32(w, (unsigned)v);
}

static void bw_dict_i64(struct ba_wbuf *w, const char *k, long long v) {
    bw_pad(w, 8);
    bw_str(w, k);
    bw_sig(w, "x");
    bw_i64(w, v);
}

static void bw_dict_str1_arr(struct ba_wbuf *w, const char *k, const char *v) {
    unsigned lp, dp;
    bw_pad(w, 8);
    bw_str(w, k);
    bw_sig(w, "as");
    bw_arr_begin(w, 4, &lp, &dp);
    bw_str(w, v);
    bw_arr_end(w, lp, dp);
}

static void bw_dict_metadata(struct ba_wbuf *w, const struct ba_snap *s) {
    unsigned lp, dp;
    bw_pad(w, 8);
    bw_str(w, "Metadata");
    bw_sig(w, "a{sv}");
    bw_arr_begin(w, 8, &lp, &dp);
    bw_dict_str(w, "xesam:title", s->title);
    bw_dict_str1_arr(w, "xesam:artist", s->artist);
    bw_dict_str(w, "xesam:album", s->album);
    /* Always send mpris:length (0 clears BlueZ's cached duration; GetPlayStatus reports 0xffffffff). */
    bw_dict_i64(w, "mpris:length", s->dur_s > 0 ? (long long)s->dur_s * 1000000LL : 0LL);
    if (s->track_num > 0) bw_dict_i32(w, "xesam:trackNumber", s->track_num);
    bw_arr_end(w, lp, dp);
}

/* --- Non-blocking transport helpers with shared monotonic deadline --- */

static long long ba_mono_us(void) {
    struct {
        long sec, nsec;
    } ts;
    if (clock_gettime(1 /* CLOCK_MONOTONIC */, &ts) != 0) return -1;
    return (long long)ts.sec * 1000000LL + ts.nsec / 1000;
}

static long long ba_deadline(void) {
    long long now = ba_mono_us();
    return now >= 0 ? now + BA_TIMEOUT_US : -1;
}

/* Remaining microseconds until deadline dl (0 = non-blocking poll, <0 = expired/error). */
static int ba_rem_us(long long dl) {
    long long now, rem;
    if (dl == 0) return 0;
    if (dl < 0) return -1;
    now = ba_mono_us();
    if (now < 0 || now >= dl) return -1;
    rem = dl - now;
    return rem > BA_TIMEOUT_US ? BA_TIMEOUT_US : (int)rem;
}

static void ba_disconnect(void) {
    if (ba.open) close(ba.fd);
    ba.open = 0;
    ba.fd = -1;
    ba.registered = 0;
    ba.rx_len = 0;
    btavrcp_live = ba.linked != 0;
}

/* Wait until fd is readable (want_write == 0) or writable (want_write != 0) within deadline dl.
 * Returns 1 ready, 0 nothing ready on non-blocking poll (dl == 0), -1 deadline expired or error. */
static int ba_wait_fd(int fd, int want_write, long long dl) {
    int tries;
    if (fd < 0 || fd >= 1024) return -1;
    for (tries = 0; tries < 16; tries++) {
        unsigned fds[32];
        int tv[2], rem = ba_rem_us(dl), r;
        if (rem < 0) return -1;
        memset(fds, 0, sizeof fds);
        fds[fd >> 5] |= 1u << (fd & 31);
        tv[0] = rem / 1000000;
        tv[1] = rem % 1000000;
        r = select(fd + 1, want_write ? (void *)0 : fds, want_write ? fds : (void *)0, (void *)0, tv);
        if (r > 0) return 1;
        if (r == 0) return dl == 0 ? 0 : -1;
        if (*__errno_location() != BA_EINTR) return -1;
    }
    return -1;
}

static int ba_send_all(const void *buf, unsigned len, long long dl) {
    const unsigned char *p = (const unsigned char *)buf;
    unsigned off = 0;
    int tries;
    if (!ba.open) return -1;
    for (tries = 0; off < len && tries < 64; tries++) {
        int n = send(ba.fd, p + off, len - off, BA_MSG_NOSIGNAL);
        if (n > 0) {
            off += (unsigned)n;
            continue;
        }
        if (n < 0) {
            int e = *__errno_location();
            if (e == BA_EINTR) {
                if (dl != 0 && ba_rem_us(dl) <= 0) break;
                continue;
            }
            if (e == BA_EAGAIN) {
                if (dl == 0 || ba_wait_fd(ba.fd, 1, dl) != 1) break;
                continue;
            }
        }
        break;
    }
    if (off == len) return 0;
    ba_disconnect();
    return -1;
}

/* Pull more bytes into ba.rx (dl == 0 for non-blocking poll). Returns >0 bytes added, 0 nothing ready (dl == 0), -1 closed/timeout/err. */
static int ba_fill_rx(long long dl) {
    int tries;
    if (!ba.open || ba.rx_len >= sizeof ba.rx) return -1;
    for (tries = 0; tries < 64; tries++) {
        int r = ba_wait_fd(ba.fd, 0, dl), n;
        if (r <= 0) {
            if (dl != 0) ba_disconnect();
            return r;
        }
        n = recv(ba.fd, ba.rx + ba.rx_len, sizeof ba.rx - ba.rx_len, 0);
        if (n > 0) {
            ba.rx_len += (unsigned)n;
            return n;
        }
        if (n < 0) {
            int e = *__errno_location();
            if (e == BA_EINTR || e == BA_EAGAIN) {
                if (dl == 0) return 0;
                continue;
            }
        }
        ba_disconnect();
        return -1;
    }
    if (dl != 0) ba_disconnect();
    return -1;
}

/* --- Minimal incoming D-Bus message inspection --- */

struct ba_inmsg {
    unsigned char type;
    unsigned char flags;
    unsigned serial;
    unsigned reply_serial;
    unsigned hdr_len;
    unsigned body_len;
    char member[32];
    char sender[64];
    char arg0[64];
};

static void ba_copy_cstr(char *dst, unsigned cap, const unsigned char *src, unsigned n) {
    if (n >= cap) n = cap - 1;
    if (n) memcpy(dst, src, n);
    dst[n] = 0;
}

static int ba_parse_inmsg(const unsigned char *m, unsigned len, struct ba_inmsg *out) {
    unsigned flen, pos, end;
    memset(out, 0, sizeof *out);
    if (len < 16 || m[0] != 'l' || m[3] != 1) return -1;
    out->type = m[1];
    out->flags = m[2];
    out->body_len = ba_u32(m + 4);
    out->serial = ba_u32(m + 8);
    flen = ba_u32(m + 12);
    if (flen > len - 16) return -1;
    pos = 16;
    end = 16 + flen;
    while (pos < end) {
        unsigned char code, slen, sc;
        pos = (pos + 7u) & ~7u;
        if (pos + 3 > end) break;
        code = m[pos++];
        slen = m[pos++];
        if (slen == 0 || pos + slen + 1 > end) return -1;
        sc = m[pos];
        pos += (unsigned)slen + 1;
        if (sc == 's' || sc == 'o') {
            unsigned n;
            pos = (pos + 3u) & ~3u;
            if (pos + 4 > end) return -1;
            n = ba_u32(m + pos);
            pos += 4;
            if (pos + n + 1 > end) return -1;
            if (code == 3)
                ba_copy_cstr(out->member, sizeof out->member, m + pos, n);
            else if (code == 7)
                ba_copy_cstr(out->sender, sizeof out->sender, m + pos, n);
            pos += n + 1;
        } else if (sc == 'g') {
            unsigned n;
            if (pos + 1 > end) return -1;
            n = m[pos++];
            if (pos + n + 1 > end) return -1;
            pos += n + 1;
        } else if (sc == 'u') {
            pos = (pos + 3u) & ~3u;
            if (pos + 4 > end) return -1;
            if (code == 5) out->reply_serial = ba_u32(m + pos);
            pos += 4;
        } else
            return -1;
    }
    out->hdr_len = (end + 7u) & ~7u;
    if (out->hdr_len + out->body_len > len) return -1;
    if (out->body_len >= 5) {
        unsigned n = ba_u32(m + out->hdr_len);
        if (4 + n + 1 <= out->body_len && m[out->hdr_len + 4 + n] == 0)
            ba_copy_cstr(out->arg0, sizeof out->arg0, m + out->hdr_len + 4, n);
    }
    return 0;
}

static void ba_reply_empty(const struct ba_inmsg *in, long long dl) {
    struct ba_wbuf w;
    unsigned bo;
    if ((in->flags & 1) || !in->serial) return;
    bw_msg_begin(&w, 2 /* METHOD_RETURN */, 1 /* NO_REPLY_EXPECTED */, in->sender[0] ? in->sender : (void *)0,
                 (void *)0, (void *)0, (void *)0, (void *)0, in->serial, &bo);
    bw_msg_end(&w, bo);
    if (!w.err) ba_send_all(w.b, w.n, dl);
}

static void ba_handle_unsolicited(const struct ba_inmsg *in, long long dl) {
    if (in->type == 4 /* SIGNAL */ && strcmp(in->member, "NameOwnerChanged") == 0) {
        if (strcmp(in->arg0, "org.bluez") == 0) ba.registered = 0;
    } else if (in->type == 1 /* METHOD_CALL */) {
        if (strcmp(in->member, "Release") == 0) ba.registered = 0;
        ba_reply_empty(in, dl);
    }
}

/* Read one complete message from ba.rx within deadline dl (0 = non-blocking poll). Returns 1 got msg, 0 none ready, -1 error/timeout. */
static int ba_next_msg(long long dl, struct ba_inmsg *out) {
    for (;;) {
        if (ba.rx_len >= 16) {
            unsigned flen, hlen, blen, total;
            if (ba.rx[0] != 'l' || ba.rx[3] != 1) {
                ba_disconnect();
                return -1;
            }
            blen = ba_u32(ba.rx + 4);
            flen = ba_u32(ba.rx + 12);
            hlen = (16u + flen + 7u) & ~7u;
            total = hlen + blen;
            if (total > sizeof ba.rx || total < hlen) {
                ba_disconnect();
                return -1;
            }
            if (ba.rx_len >= total) {
                int rc = ba_parse_inmsg(ba.rx, total, out);
                unsigned rem = ba.rx_len - total;
                if (rem) memmove(ba.rx, ba.rx + total, rem);
                ba.rx_len = rem;
                if (rc != 0) {
                    ba_disconnect();
                    return -1;
                }
                return 1;
            }
        }
        int n = ba_fill_rx(dl);
        if (n <= 0) return n;
    }
}

/* Drain any already-buffered / ready messages without blocking. */
static void ba_drain(void) {
    int i;
    if (!ba.open) return;
    for (i = 0; i < 8 && ba.open; i++) {
        struct ba_inmsg in;
        int r = ba_next_msg(0, &in);
        if (r <= 0) break;
        ba_handle_unsolicited(&in, 0);
    }
}

/* Wait for METHOD_RETURN (returns 1) or ERROR (returns 0) matching serial within deadline dl; -1 on transport error / expiry. */
static int ba_wait_reply(unsigned want_serial, long long dl) {
    int i;
    for (i = 0; i < 16 && ba.open; i++) {
        struct ba_inmsg in;
        int r = ba_next_msg(dl, &in);
        if (r <= 0) {
            if (r == 0) ba_disconnect();
            return -1;
        }
        if ((in.type == 2 || in.type == 3) && in.reply_serial == want_serial) return in.type == 2 ? 1 : 0;
        ba_handle_unsolicited(&in, dl);
    }
    ba_disconnect();
    return -1;
}

/* --- D-Bus session lifecycle --- */

static int ba_connect(long long dl) {
    struct ba_sun sa;
    struct ba_wbuf w;
    unsigned bo, ser;
    int fd;
    if (ba.open) return 0;
    fd = socket(BA_AF_UNIX, BA_SOCK_STREAM | BA_SOCK_CLOEXEC | BA_SOCK_NONBLOCK, 0);
    if (fd < 0 || fd >= 1024) {
        if (fd >= 0) close(fd);
        return -1;
    }
    memset(&sa, 0, sizeof sa);
    sa.family = BA_AF_UNIX;
    memcpy(sa.path, BA_DBUS_SOCK, sizeof BA_DBUS_SOCK);
    if (connect(fd, &sa, 2 + sizeof BA_DBUS_SOCK) != 0) {
        if (*__errno_location() != BA_EINPROGRESS || ba_wait_fd(fd, 1, dl) != 1 ||
            (connect(fd, &sa, 2 + sizeof BA_DBUS_SOCK) != 0 && *__errno_location() != BA_EISCONN)) {
            close(fd);
            return -1;
        }
    }
    ba.fd = fd;
    ba.open = 1;
    ba.registered = 0;
    ba.rx_len = 0;
    btavrcp_live = 1;
    /* SASL EXTERNAL auth for UID 0 (root = "0" -> hex "30") preceded by mandatory NUL byte. */
    if (ba_send_all("\0AUTH EXTERNAL 30\r\n", sizeof "\0AUTH EXTERNAL 30\r\n" - 1, dl) != 0) return -1;
    for (;;) {
        unsigned i;
        for (i = 0; i + 1 < ba.rx_len; i++) {
            if (ba.rx[i] == '\r' && ba.rx[i + 1] == '\n') {
                int ok = ba.rx_len >= 3 && ba.rx[0] == 'O' && ba.rx[1] == 'K' && ba.rx[2] == ' ';
                unsigned used = i + 2, rem = ba.rx_len - used;
                if (rem) memmove(ba.rx, ba.rx + used, rem);
                ba.rx_len = rem;
                if (!ok) {
                    ba_disconnect();
                    return -1;
                }
                goto auth_ok;
            }
        }
        if (ba_fill_rx(dl) <= 0) {
            ba_disconnect();
            return -1;
        }
    }
auth_ok:
    if (ba_send_all("BEGIN\r\n", 7, dl) != 0) return -1;
    ser = bw_msg_begin(&w, 1, 0, "org.freedesktop.DBus", "/org/freedesktop/DBus", "org.freedesktop.DBus", "Hello",
                       (void *)0, 0, &bo);
    bw_msg_end(&w, bo);
    if (w.err || ba_send_all(w.b, w.n, dl) != 0 || ba_wait_reply(ser, dl) != 1) {
        ba_disconnect();
        return -1;
    }
    ser = bw_msg_begin(&w, 1, 0, "org.freedesktop.DBus", "/org/freedesktop/DBus", "org.freedesktop.DBus", "AddMatch",
                       "s", 0, &bo);
    bw_str(&w, "type='signal',sender='org.freedesktop.DBus',interface='org.freedesktop.DBus',"
               "member='NameOwnerChanged',arg0='org.bluez'");
    bw_msg_end(&w, bo);
    if (w.err || ba_send_all(w.b, w.n, dl) != 0 || ba_wait_reply(ser, dl) != 1) {
        ba_disconnect();
        return -1;
    }
    return 0;
}

static const char *ba_status_str(int st) {
    return st == BA_ST_PLAYING ? "Playing" : st == BA_ST_PAUSED ? "Paused" : "Stopped";
}

/* Copy a stock string into a D-Bus-safe UTF-8 buffer (never invalid UTF-8, never control chars). */
static void ba_copy_utf8(char *dst, unsigned cap, const char *src) {
    if (!src || !src[0]) {
        dst[0] = 0;
        return;
    }
    wf_utf8((const unsigned char *)src, (unsigned)strlen(src), dst, cap);
}

static int ba_read_status(void) {
    int st = mclGetPlayStatus();
    if (st == 2) return BA_ST_PLAYING;
    if (st == 3) return BA_ST_PAUSED;
    return BA_ST_STOPPED;
}

static void ba_read_snap(struct ba_snap *s) {
    const char *info = (const char *)PLAYSONG_ID3INFO;
    void *q, *rec = (void *)0;
    int play_pos, pos_s = 0, len_s = 0;
    unsigned qn;
    memset(s, 0, sizeof *s);
    s->status = ba_read_status();
    if (s->status == BA_ST_STOPPED) return;
    play_pos = mclGetPlayPos();
    q = *(void **)PLAY_QUEUE;
    qn = q ? deque_size(q) : 0;
    if (play_pos >= 0 && (unsigned)play_pos < qn) rec = deque_at(q, (unsigned)play_pos);
    if (get_playtimeandlength(&pos_s, &len_s) == 1) {
        s->pos_s = pos_s > 0 ? pos_s : 0;
        s->dur_s = len_s > 0 ? len_s : 0;
    }
    if (info[BA_ID3_TITLE])
        ba_copy_utf8(s->title, sizeof s->title, info + BA_ID3_TITLE);
    else if (rec)
        ba_copy_utf8(s->title, sizeof s->title, *(const char **)((char *)rec + REC_NAME));
    ba_copy_utf8(s->artist, sizeof s->artist, info + BA_ID3_ARTIST);
    ba_copy_utf8(s->album, sizeof s->album, info + BA_ID3_ALBUM);
    if (rec && *(int *)((char *)rec + REC_TRACK) > 0)
        s->track_num = *(int *)((char *)rec + REC_TRACK);
    else if (play_pos >= 0)
        s->track_num = play_pos + 1;
}

static int ba_meta_diff(const struct ba_snap *a, const struct ba_snap *b) {
    return a->dur_s != b->dur_s || a->track_num != b->track_num || strcmp(a->title, b->title) != 0 ||
           strcmp(a->artist, b->artist) != 0 || strcmp(a->album, b->album) != 0;
}

static int ba_send_register(const struct ba_snap *s, long long dl) {
    struct ba_wbuf w;
    unsigned bo, lp, dp, ser;
    ser = bw_msg_begin(&w, 1, 0, "org.bluez", BA_ADAPTER_PATH, "org.bluez.Media1", "RegisterPlayer", "oa{sv}", 0, &bo);
    bw_str(&w, BA_PLAYER_PATH);
    bw_arr_begin(&w, 8, &lp, &dp);
    bw_dict_bool(&w, "CanControl", 0);
    bw_dict_bool(&w, "CanPlay", 0);
    bw_dict_bool(&w, "CanPause", 0);
    bw_dict_bool(&w, "CanGoNext", 0);
    bw_dict_bool(&w, "CanGoPrevious", 0);
    bw_dict_str(&w, "Identity", BA_IDENTITY);
    bw_dict_str(&w, "PlaybackStatus", ba_status_str(s->status));
    /* Metadata resets BlueZ's position to 0, so Position must follow it. */
    bw_dict_metadata(&w, s);
    bw_dict_i64(&w, "Position", (long long)s->pos_s * 1000000LL);
    bw_arr_end(&w, lp, dp);
    bw_msg_end(&w, bo);
    if (w.err || ba_send_all(w.b, w.n, dl) != 0) return -1;
    return ba_wait_reply(ser, dl);
}

static int ba_send_props(const struct ba_snap *s, int send_meta, int send_status, long long dl) {
    struct ba_wbuf w;
    unsigned bo, lp, dp, ilp, idp;
    if (!send_meta && !send_status) return 0;
    bw_msg_begin(&w, 4 /* SIGNAL */, 0, (void *)0, BA_PLAYER_PATH, "org.freedesktop.DBus.Properties",
                 "PropertiesChanged", "sa{sv}as", 0, &bo);
    bw_str(&w, "org.mpris.MediaPlayer2.Player");
    bw_arr_begin(&w, 8, &lp, &dp);
    if (send_status) bw_dict_str(&w, "PlaybackStatus", ba_status_str(s->status));
    if (send_meta) bw_dict_metadata(&w, s);
    bw_arr_end(&w, lp, dp);
    bw_arr_begin(&w, 4, &ilp, &idp); /* invalidated_properties = [] */
    bw_arr_end(&w, ilp, idp);
    bw_msg_end(&w, bo);
    if (w.err) return -1;
    return ba_send_all(w.b, w.n, dl);
}

static int ba_send_seeked(int pos_s, long long dl) {
    struct ba_wbuf w;
    unsigned bo;
    bw_msg_begin(&w, 4 /* SIGNAL */, 0, (void *)0, BA_PLAYER_PATH, "org.mpris.MediaPlayer2.Player", "Seeked", "x", 0,
                 &bo);
    bw_i64(&w, (long long)pos_s * 1000000LL);
    bw_msg_end(&w, bo);
    if (w.err) return -1;
    return ba_send_all(w.b, w.n, dl);
}

/* Synchronous barrier to org.bluez: ensures bluetoothd processed earlier signals on this connection (and is still alive). */
static int ba_ping_bluez(long long dl) {
    struct ba_wbuf w;
    unsigned bo, ser;
    int r;
    ser = bw_msg_begin(&w, 1, 0, "org.bluez", "/", "org.freedesktop.DBus.Peer", "Ping", (void *)0, 0, &bo);
    bw_msg_end(&w, bo);
    if (w.err || ba_send_all(w.b, w.n, dl) != 0) return -1;
    r = ba_wait_reply(ser, dl);
    if (r == 0) ba_disconnect(); /* disconnect so BlueZ drops any existing player before we re-register */
    return r;
}

/* Ensure the player is registered with bluetoothd. Sets *fresh = 1 when RegisterPlayer just ran. */
static int ba_ensure_registered(const struct ba_snap *s, long now, long long dl, int *fresh) {
    int r;
    *fresh = 0;
    if (ba.registered) return 1;
    if (!ba.open && ba_connect(dl) != 0) return 0;
    r = ba_send_register(s, dl);
    if (r == 1) {
        ba.registered = 1;
        ba.sent = *s;
        ba.pos_base = s->pos_s;
        ba.pos_wall = now;
        *fresh = 1;
        return 1;
    }
    return 0;
}

static int ba_bt_ready(void) {
    return *(volatile unsigned char *)BT_FLAG != 0 && *(volatile int *)BT_INITSTATUS == 0 &&
           *(volatile int *)BT_RECV_PAGE != 2;
}

static int ba_bt_linked(void) {
    return *(volatile unsigned char *)BT_LINKSTATUS != 0 && *(volatile int *)BT_SHOWCODING > 0;
}

/* Estimated position BlueZ currently holds (seconds). */
static int ba_expected_pos(long now) {
    if (ba.sent.status != BA_ST_PLAYING) return ba.pos_base;
    long dt = now - ba.pos_wall;
    if (dt < 0) dt = 0;
    return ba.pos_base + (int)dt;
}

static void ba_check_seek(const struct ba_snap *s, long now, long long dl) {
    int exp = ba_expected_pos(now);
    int diff = s->pos_s - exp;
    if (diff >= BA_SEEK_THRESH || diff <= -BA_SEEK_THRESH) {
        if (ba_send_seeked(s->pos_s, dl) == 0) {
            ba.pos_base = s->pos_s;
            ba.pos_wall = now;
        }
    }
}

/* Push a status transition, emitting Seeked after PlaybackStatus if position drifted (e.g. seek while paused then resume). */
static void ba_push_status(const struct ba_snap *s, long now, long long dl) {
    int exp = ba_expected_pos(now);
    int diff = s->pos_s - exp;
    int drifted = s->status != BA_ST_STOPPED && (diff >= BA_SEEK_THRESH || diff <= -BA_SEEK_THRESH);
    if (ba_send_props(s, 0, 1, dl) != 0) return;
    ba.sent.status = s->status;
    if (drifted && ba_send_seeked(s->pos_s, dl) == 0) {
        ba.pos_base = s->pos_s;
        ba.pos_wall = now;
    } else {
        ba.pos_base = s->status == BA_ST_STOPPED ? 0 : exp;
        ba.pos_wall = now;
    }
}

/* Push metadata + barrier under lock (shared by hook 55 and tick). */
static void ba_push_meta(const struct ba_snap *s, long now, int send_pos_if_nonzero, long long dl) {
    int fresh = 0, send_status;
    if (!ba_ensure_registered(s, now, dl, &fresh)) return;
    if (fresh) return; /* RegisterPlayer already carried Metadata, PlaybackStatus and Position */
    send_status = s->status != ba.sent.status;
    if (ba_send_props(s, 1, send_status, dl) != 0) return;
    if (send_pos_if_nonzero && s->pos_s > 0 && ba_send_seeked(s->pos_s, dl) != 0) return;
    if (ba_ping_bluez(dl) == 1) {
        ba.sent = *s;
        ba.pos_base = s->pos_s;
        ba.pos_wall = now;
    }
}

/* Hook 55: sendBtHeadsetPlayInfo (0x4d3774). Updates BlueZ MPRIS metadata + barrier BEFORE stock runs. */
int btavrcp_play_info(void) {
    struct ba_snap s;
    long now;
    long long dl;
    if (!ba_bt_ready() || !ba_bt_linked() || access(KILL_SD, F_OK) == 0) return stock_btplayinfo_trampoline();
    ba_read_snap(&s);
    now = time((long *)0);
    dl = ba_deadline();
    pthread_mutex_lock(ba_mutex);
    ba_drain();
    if (!ba.registered || ba_meta_diff(&s, &ba.sent) || s.pos_s < BA_SEEK_THRESH) {
        ba_push_meta(&s, now, 1, dl);
    } else if (s.status != ba.sent.status) {
        /* Same track resumed mid-song (play_pause_music): update status (+ Seeked if drifted) without TRACK_CHANGED. */
        ba_push_status(&s, now, dl);
    } else if (s.status != BA_ST_STOPPED) {
        ba_check_seek(&s, now, dl);
    }
    if (ba.registered) ba.pending_info = 0; /* stock_btplayinfo_trampoline runs right below */
    pthread_mutex_unlock(ba_mutex);
    return stock_btplayinfo_trampoline();
}

/* Hook 56: sendBtHeadsetPlayStatus (0x4d36f8). Runs stock first (GetPlayStatus reads g_play_status), then updates MPRIS. */
int btavrcp_play_status(void) {
    int r = stock_btplaystatus_trampoline();
    struct ba_snap s;
    long now;
    long long dl;
    if (!ba_bt_ready() || !ba_bt_linked() || access(KILL_SD, F_OK) == 0) return r;
    ba_read_snap(&s);
    now = time((long *)0);
    dl = ba_deadline();
    pthread_mutex_lock(ba_mutex);
    ba_drain();
    int fresh = 0;
    if (ba_ensure_registered(&s, now, dl, &fresh) && !fresh && s.status != ba.sent.status) ba_push_status(&s, now, dl);
    pthread_mutex_unlock(ba_mutex);
    return r;
}

/* 1 s status bar tick (called from bp_capacity in patch/battery.c). */
void btavrcp_tick(int killed) {
    long now;
    long long dl;
    int linked, call_stock_info = 0;
    struct ba_snap s;
    if (killed || !ba_bt_ready()) {
        if (ba.open || ba.linked) {
            pthread_mutex_lock(ba_mutex);
            ba.linked = 0;
            ba.pending_info = 0;
            ba_disconnect();
            pthread_mutex_unlock(ba_mutex);
        }
        return;
    }
    now = time((long *)0);
    if (now == ba.last_tick) return;
    ba.last_tick = now;
    ba_read_snap(&s);
    linked = ba_bt_linked();
    dl = ba_deadline();
    pthread_mutex_lock(ba_mutex);
    ba_drain();
    if (linked && !ba.linked)
        ba.pending_info = 1;
    else if (!linked)
        ba.pending_info = 0;
    ba.linked = linked;
    btavrcp_live = ba.open || ba.linked;
    int fresh = 0;
    if (!ba_ensure_registered(&s, now, dl, &fresh)) {
        pthread_mutex_unlock(ba_mutex);
        return;
    }
    if (ba.pending_info) {
        ba.pending_info = 0;
        if (s.status != BA_ST_STOPPED) call_stock_info = 1;
    }
    if (!fresh) {
        if (ba_meta_diff(&s, &ba.sent)) {
            ba_push_meta(&s, now, 1, dl);
        } else if (s.status != ba.sent.status) {
            ba_push_status(&s, now, dl);
        } else if (linked && s.status != BA_ST_STOPPED) {
            ba_check_seek(&s, now, dl);
        }
    }
    pthread_mutex_unlock(ba_mutex);
    /* Stock only sends play status on connect; refresh g_track_meta too when a link comes up while playing/paused. */
    if (call_stock_info) stock_btplayinfo_trampoline();
}
