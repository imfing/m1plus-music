/* Bluetooth AVRCP metadata: read-only BlueZ MPRIS player over the system D-Bus (docs/modules/btavrcp.md). */
#pragma once

#define BA_DBUS_SOCK "/var/run/dbus/system_bus_socket"
#define BA_PLAYER_PATH "/org/m1plus/player"
#define BA_ADAPTER_PATH "/org/bluez/hci0"
#define BA_IDENTITY "Shanling M1 Plus"

#define BA_AF_UNIX 1
#define BA_SOCK_STREAM 2 /* MIPS Linux: SOCK_DGRAM is 1, SOCK_STREAM is 2 */
#define BA_SOCK_NONBLOCK 0x80 /* MIPS Linux: SOCK_NONBLOCK == O_NONBLOCK == 0200 */
#define BA_SOCK_CLOEXEC 0x80000
#define BA_MSG_NOSIGNAL 0x4000

#define BA_EINTR 4 /* MIPS Linux errno values */
#define BA_EAGAIN 11
#define BA_EISCONN 133
#define BA_EINPROGRESS 150

#define BA_ST_STOPPED 0
#define BA_ST_PLAYING 1
#define BA_ST_PAUSED 2

#define BA_STR_MAX 256 /* title / artist / album UTF-8 cap (NUL included) */
#define BA_BUF_MAX 2048 /* D-Bus wire frame buffer */
#define BA_TIMEOUT_US 100000 /* 100 ms overall monotonic deadline per D-Bus operation */
#define BA_SEEK_THRESH 3 /* seconds of drift before emitting Seeked */

#define BA_ID3_ALBUM 0x404 /* playsong_id3info offsets (docs/modules/addresses.md) */
#define BA_ID3_ARTIST 0x504
#define BA_ID3_TITLE 0x684

extern int btavrcp_live;
void btavrcp_tick(int killed);
