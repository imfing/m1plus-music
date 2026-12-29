# Wi-Fi supplicant and Wi-Fi page

**Sources:** `assets/wpa/` (config, `start.S`, `shim.c`), `tools/mod_wpa.py`, `patch/wifictl.c` (control socket,
`wf_split`), `patch/lvwifi.c` + `patch/lvgl/lvcard.c` + `patch/lvkb.c` (pages), `patch/wifipage.c` (entry, hub
hook).

Stock starts hostap `wpa_supplicant` 2.9 from `/usr/bin/wifi_connect.sh`, built with only EAP-WSC, no SAE and no
OWE, so Enterprise, WPA3-only and Enhanced Open networks cannot join. We ship hostap 2.12 beside it, change only
that script, and replace Settings > Wi-Fi with our page speaking to the supplicant over its control socket. The
stock binaries and page stay as the fallback. Hook 21 sends the All System Settings Wi-Fi row to our page
([payload](payload.md)).

## Stock facts relied on

- The player kills the supplicant by name (`killall -9 wpa_supplicant`) and starts it through the script at every
  connect: our binary must be named `wpa_supplicant` and keep state in files, not the process.
- The script exits 0 without `/mnt/data/wpa_supplicant.conf`, else brings up `wlan0` with that config
  (`update_config=1`, control socket `/var/run/wpa_supplicant`).
- Stock reads `key_mgmt=`, `wep_key0=`, `auth_alg=` from the config for its saved list and joins any scan flag
  containing `WPA` as PSK. It sends `SET_NETWORK ssid "%s"` raw while `SCAN_RESULTS` printf-escapes non-ASCII,
  so a name with a typographic apostrophe joins wrongly there.
- The driver (RTL8733BS) has the cfg80211 external-auth hooks SAE needs.
- Stock's `wpa_cli` speaks the same protocol, so `wpa_cli` and `libwpa_client.so` stay byte-identical.

## What ships

- `/usr/lib/m1plus/wpa_supplicant` (hostap 2.12) and the script (stock pinned by SHA-256) with the start lines
  replaced.
- `/mnt/data/m1plus/wifi-networks` at run time: saved networks stock 2.9 cannot read.

The build config is in `assets/wpa/`. Left out include WEP and stdout debugging (`-d` prints nothing; size).

### Start-up choice

The script runs ours when `/mnt/mmc/m1plus-off` is absent, the file is executable and `ours -v` exits 0, else
stock's with the same arguments. It chooses at each connect. It also falls back to stock if ours exits non-zero
at start (for example a saved WEP network, which our build rejects).

With the kill switch the hub row opens stock's page too. That is the **only route for WEP**. Our page asks the
running supplicant `GET_CAPABILITY key_mgmt` (stock's may be running after a fallback); then Open, WPA/WPA2,
saved networks and hidden WPA2 work, WPA2/WPA3 joins as WPA2, and WPA3-only or Enhanced Open answers "This
network isn't supported".

- **Rescan after start.** A supplicant whose first scan joins nothing never scans again (seen on the device), so
  a background watcher asks for a `scan` a few times while the state is `DISCONNECTED` or `INACTIVE`, stopping at
  `COMPLETED`, when the supplicant is gone, or after 60 s.
- **Start log** `/tmp/m1plus-wifi.log` (RAM, rotated): interface state, supplicant chosen, exit code, rescans. A
  Card Script reads it.
- **Configuration files.** Stock 2.9 rejects a whole config holding `SAE` / `WPA-EAP` / `OWE` keys, so those
  never go into the real `/mnt/data/wpa_supplicant.conf`. With ours the script writes `/tmp/m1plus-wpa.conf`
  (real config, blank line, `wifi-networks`) and starts on it; `SAVE_CONFIG` writes that copy and the page
  splits it back. With stock the copy is removed and `wifi-networks` is never read.

## The Wi-Fi page

Settings > Wi-Fi opens `lvwifi_open` (via `pd_open_page`; sub-views list, info, password, Other, security),
stock's `systemset/wifi_page` only when it cannot open. A long press on the Control Center Wi-Fi tile opens the
same page ([pulldown](pulldown.md)). Stock's page is always opened afresh, never restacked: its init does the
scan. The hub hook runs on a tap only and is not on the boot path.

The list: the switch and the current network; **My Networks** (saved, in range then out of range);
**Networks** by signal and **Other...**. A row has a check or join spinner, name, lock, signal fan and info
glyph. Off shows the switch alone.

**Behaviour** (`lvwi_work`; a control call answers at once, a missing supplicant after at most 1.5 s):

- On / off goes through stock's `wifi_switch(1)`. On with Bluetooth on shows the
  [coexistence warning](bluetooth.md#wi-fi-and-bluetooth-together). Wi-Fi switched elsewhere is followed.
- The list merges `SCAN_RESULTS` (one row per SSID, strongest flags, hidden left out) with `LIST_NETWORKS`.
  Signal levels use stock's thresholds. It scans on open and periodically while nothing is joining; no manual
  refresh.
- With the screen dark and no join under way it does nothing and ticks slowly (`POD_DARK_MS`).
- `wf_unescape` decodes printf escapes; `SET_NETWORK ssid` sends hex, so any name joins.
- **Security** from the scan flags (`wf_security`):

  | Flags | Security | Needs | Commands |
  |---|---|---|---|
  | `[ESS]` | Open | either | `key_mgmt NONE` |
  | `RSN-OWE` | Enhanced Open | ours | `key_mgmt OWE`, `ieee80211w 2` |
  | `[WEP]` | WEP | not offered | toast |
  | `WPA..-PSK` | WPA/WPA2 | either | `psk`, `key_mgmt WPA-PSK` |
  | `PSK+SAE` | WPA2/WPA3 | either | ours: `psk`, `key_mgmt WPA-PSK SAE`, `ieee80211w 1`; stock: as WPA2 |
  | `SAE` | WPA3 | ours | `sae_password`, `key_mgmt SAE`, `ieee80211w 2` |
  | `EAP` | Enterprise | not supported | toast |

  A saved network of any security joins without asking.
- **A new network:** `ADD_NETWORK`, the `SET_NETWORK` lines, `priority` = minutes since the epoch (the last
  chosen wins), `ENABLE_NETWORK`, `SAVE_CONFIG` + split, `SELECT_NETWORK`. A refused step removes the half-made
  network. Passwords (`wf_pass_ok`): WPA2 8..63 printable ASCII or 64 hex digits (raw PSK); WPA3 1..127
  printable ASCII.
- **Auto-Join is kept across a select.** hostap's `SELECT_NETWORK` disables all other networks in memory and a
  later save would persist that. So the page notes the Auto-Join-off ids first and afterwards sends
  `ENABLE_NETWORK all` and re-disables those (`lvwi_snap_off`, `lvwi_reenable`; ids below `WF_OFF_IDS`). A
  failed select may then fall back to another saved network.
- **Failure:** `[TEMP-DISABLED]` (wrong password) or not up in 20 s toasts once. Tapping an Auto-Join-off
  network enables it again. Tapping the connected row asks "Disconnect Now?".
- Stock's network monitor sees the supplicant's state and starts DHCP; the page writes none of its words.

**Files.** After a save, `wf_split` writes the blocks stock can read (only stock's keys, `key_mgmt` `NONE` or
`WPA-PSK`) and all lines outside blocks to `wpa_supplicant.conf`, the rest to `wifi-networks`
(`home_write_atomic`, ours first). A config of 12 KB or more is not split. Deleting `wifi-networks` forgets those
networks only.

**List limits:** `WF_MAX` networks (connected, saved, then strongest unsaved) and `LVWI_KNOWN` saved. A connected
or saved network missing from a scan stays. Joining an already saved name adds a second entry. Enterprise and
captive portals are not supported.

### The info page

Title is the network's name. Saved: **Forget This Network** (confirm, `REMOVE_NETWORK` + save + split), info,
**Auto-Join**. Not saved: info and **Join**. Info shows Security (one label for every EAP network), and IP and
Router (from `/proc/net/route`) while connected.

- Auto-Join does `ENABLE_NETWORK` / `DISABLE_NETWORK`, save + split. `disabled` is a stock key, so it stays with
  its block. hostap disconnects when the current network is disabled; the page does not work around that.
- It refreshes with each poll, goes back to the list when Wi-Fi turns off, and pauses taps and polls under a
  confirm dialog.

### The password page

A secured unsaved network opens our page with the embedded [keyboard](keyboard.md) (`KB_PASSWORD`, masked with
an eye toggle). The action key is Join, dimmed until `wf_pass_ok`.

- The typed password is never written to a file by the page, never logged and not kept in a recent list; it is
  wiped on pop, leave and end (`lvwi_wipe_secrets`).
- A wrong password for a join from this page **removes** the network (from both files) and reopens the page with
  "Incorrect password". A saved network that fails only toasts and stays saved.

### The Other Network flow

**Join Wi-Fi Network**: Name, Security (None, WPA2/WPA3 default, WPA3) and Password, one keyboard following the
focused field (the name keeps spaces literally). Join sets `scan_ssid 1`. Hidden open and WPA2 networks stay in
the real config; WPA2/WPA3 and WPA3 go to `wifi-networks`. WPA3 on stock's supplicant is refused with a toast.
A failure removes the network and, for a password, reopens the form with the other fields kept.

## Build

`tools/mod_wpa.py --fetch` ([workflow](../workflow.md)) downloads SHA-256-pinned inputs into `work/cache/wpa/dl`
(hostap source and Debian mipsel packages, of which only headers are extracted; nothing executed). The normal
build never touches the network.

- Cross-compiled with Homebrew clang against the stock `.so` files; Debian's crt files are legacy-NaN, which lld
  refuses to mix, so `assets/wpa/start.S` and `shim.c` replace them.
- `verify()` fails the build unless ELF type and flags match stock's, the interpreter is NaN2008, the stack is
  not executable, `_IO_stdin_used` is exported, and every import exists in the stock libraries at glibc <= 2.28.
- Rootfs headroom is small, which is why debug output is compiled out.
- The binary cannot run on the host, so the start-up `-v` check is the safety net.
