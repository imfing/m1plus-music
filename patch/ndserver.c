/* M1+ Music Subsonic Server & Sign In entries (docs/modules/subsonic.md).
 *
 * Copyright (c) 2026 Xin. MIT licence (see LICENSE).
 *
 * UI lives in patch/lvndsrv.c (LVGL). This file keeps nd_sync_now and the page openers.
 */
#include "offsets.inc"
#include "stock.h"
#include "common.h"
#include "home.h"
#include "i18n.h"
#include "sbapi.h"
#include "sbsrc.h"
#include "lvndsrv.h"

void nd_sync_now(void) {
    int rc;
    if (!sba_configured()) {
        pod_toast(TR("Add a server first"));
        return;
    }
    rc = sba_guard();
    if (rc != SBA_OK) {
        pod_toast(sbs_request_message(rc, 0));
        return;
    }
    rc = sba_sync();
    if (rc != SBA_OK) pod_toast(sbs_request_message(rc, 0));
}

int nd_server_open(void) { return lvndsrv_open(); }

int nd_signin_open(void) { return lvndlogin_open(); }
