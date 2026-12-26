/* M1+ Music Settings > Network Services and Wi-Fi Transfer (docs/modules/wifi-transfer.md): the state behind our two pages.
 *
 * AirPlay and DLNA are stock's own switches, the bytes airplayflag and dlnaflag (the Control Center tiles flip the same two): the toggles call stock's airplay_switch and dlna_switch, which flip the byte and
 * write the settings ini, and nothing else, as stock's page does (its click handlers, 0x4a94e4 and 0x4a9574, test nothing before the call). The service itself follows the byte within the network-status
 * timer's second. Turning one on without Wi-Fi says why nothing starts, as the tiles do.
 *
 * Wi-Fi Transfer repeats stock's systemset/wifitransport_page (init 0x4b20c4, tools/pod_pins.py NETSERVICE_PINS): it binds the key filter and the close handler, then stop_player and
 * switch_wifitransport(1), which runs thttpd and sets the byte wifitransport_flag. Every way the window goes (Back, Home, the window destroyed) calls switch_wifitransport(0), as stock's close handler does;
 * the Now Playing button also stops it (stock leaves it running under the player), and the page starts it again when it is back in front. Nothing is saved.
 *
 * The Show QR Code pill swaps the hero for the address as a QR code (patch/qr.c) of the same height, so nothing else moves; every open starts with the hero. */
#include "offsets.inc"
#include "stock.h"
#include "i18n.h"
#include "home.h"
#include "common.h"
#include "entries.h"

#define airplay_flag (*(volatile unsigned char *)AIRPLAY_FLAG)
#define dlna_flag (*(volatile unsigned char *)DLNA_FLAG)

int ns_airplay(void) { return airplay_flag != 0; }

int ns_dlna(void) { return dlna_flag != 0; }

static int ns_after(int on) {
    if (on && networkGetConnectStatus() <= 0) pod_toast(TR("Connect to Wi-Fi first"));
    return on;
}

int ns_airplay_toggle(void) {
    airplay_switch();
    return ns_after(ns_airplay());
}

int ns_dlna_toggle(void) {
    dlna_switch();
    return ns_after(ns_dlna());
}

/* The Wi-Fi Transfer row: stock asks networkGetConnectStatus (0x4a96a8) and opens its page on a nonzero answer, a dialog otherwise (0x4a9604). Ours opens the page when the status is above 0 and else toasts. 1: open it. */
int ns_transfer_ok(void) {
    if (networkGetConnectStatus() > 0) return 1;
    pod_toast(TR("Connect to Wi-Fi first"));
    return 0;
}

/* The address the page shows: "<ip>:8888" (stock's init, 0x4b21f4, prints "http://%s:8888"; the page's big card leaves the scheme out), or "-" with no address (Wi-Fi gone while the page is open). */
void wt_url_text(char *buf, unsigned n) {
    char ip[32];
    memset(ip, 0, sizeof ip);
    if (networkGetConnectStatus() > 0) networkGetIPAddr(0, ip);
    if (ip[0])
        snprintf(buf, n, "%s:8888", ip);
    else
        snprintf(buf, n, "-");
}
