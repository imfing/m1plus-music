/* M1+ Music Audiobooks, LibriVox formatting helpers for patch/lvbooks.c and patch/bkpage.c
 * (docs/modules/audiobooks.md "LibriVox").
 *
 * Copyright (c) 2026 Xin. MIT licence (see LICENSE).
 */
#include "bkpage.h"
#include "i18n.h"
#include "podcasts.h"
#include "pcjson.h"
#include "pcnet.h"

const char *bf_word(int code) {
    switch (code) {
    case PN_NOWIFI:
        return TR("No Wi-Fi");
    case PN_NOCLOCK:
        return TR("Set the date first");
    case PN_NOCERT:
        return TR("Certificates missing");
    case PN_CERT:
        return TR("Certificate problem");
    case PN_NET:
        return TR("Can't connect");
    case PN_GONE:
    case PN_HTTP:
    case PN_NOTFEED:
    case PN_NOTAUDIO:
        return TR("Server error");
    case PN_STORAGE:
    case PN_CARDFULL:
        return TR("Storage unavailable");
    case PN_NOBOOK:
        return TR("Not available");
    case PN_QFULL:
        return TR("Queue is full");
    default:
        return TR("Not enough memory");
    }
}

static unsigned bf_kb(unsigned bytes) { return bytes / 1024 + (bytes % 1024 ? 1 : 0); }

/* "19m · 9 MB" of one part (parts 0), or the whole book (parts is its count, 1 or more) with its number of parts first when there are several: the pieces that are known. */
void bf_line(char *out, unsigned size, unsigned parts, unsigned secs, unsigned bytes) {
    char t[48];
    out[0] = 0;
    if (parts > 1) {
        pc_fmt(t, sizeof t, TR("%d parts"), parts);
        bk_cat(out, size, t);
    }
    if (secs) {
        pc_len_text(t, sizeof t, secs);
        if (out[0])
            bk_dot(out, size, t);
        else
            bk_cat(out, size, t);
    }
    if (bytes) {
        bk_kb_text(t, sizeof t, bf_kb(bytes));
        if (out[0])
            bk_dot(out, size, t);
        else
            bk_cat(out, size, t);
    }
}
